"""Starting and stopping shares, shared cursors and logs."""
import contextlib
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import urllib.request

from support import (
    ROOT, qooctl, wait_for, Vnc, read, expect_file, answer, panel_item, sheet, person, qooers, screen_name, desktops_of,
    shot_pixel, shot_image, ask_as, take, lend, Browser, Own, tailscale, certificate, Serving, Wire, Session,
)


def test_remote_viewers_use_the_shell(s):
    """Two remote viewers work the desktop with mouse and keyboard only,
    the way someone in a browser would: panel, launcher, title bar buttons."""
    one = s.vnc_server(5914, "-t")
    two = Vnc(5914)
    one.pointer(400, 400)
    two.pointer(1100, 500)
    c1, c2 = sorted(wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "two cursors"))

    # Viewer one: Apps button, search, Enter.
    one.click(*panel_item(s, "apps"))
    wait_for(lambda: s.cursors()[c1]["launcher"], "viewer one's launcher")
    assert not s.cursors()[c2]["launcher"]
    one.type("mousep")
    wait_for(lambda: s.cmd("launcher", c1)["launcher"]["query"] == "mousep", "the query")
    before = set(s.windows())
    one.type("\n")
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    assert s.cursors()[c1]["focus"] == editor and s.cursors()[c2]["focus"] is None

    # Viewer two: right-click the desktop, pick the terminal with the mouse.
    two.pointer(1300, 800)
    two.pointer(1300, 800, 4)
    two.pointer(1300, 800, 0)
    state = wait_for(lambda: s.cmd("launcher", c2)["launcher"], "viewer two's launcher")
    row = state["results"].index("Terminal")
    before = set(s.windows())
    two.click(state["x"] + 120, state["first_row_y"] + row * state["row_height"] + 20)
    term = wait_for(lambda: set(s.windows()) - before, "the terminal").pop()
    assert s.cursors()[c2]["focus"] == term and s.cursors()[c1]["focus"] == editor
    time.sleep(0.8)

    # Each types into their own window; viewer two then maximizes theirs.
    out = os.path.join(s.dir, "typed.txt")
    two.type(f"echo from-two > {out}\n")
    one.type("from one")
    expect_file(out, "from-two\n")
    w = s.windows()[term]
    two.click(w["x"] + w["width"] - 3 - 45, w["y"] + 3 + 13)
    wait_for(lambda: s.windows()[term]["tile"] == "maximized", "the terminal to maximize")
    assert s.cursors()[c1]["focus"] == editor
    time.sleep(0.3)
    s.screenshot("remote")

    # Viewer one's editor is now buried; its panel button brings it back up
    # (rather than minimizing it, as it would if it were already in front).
    one.click(*panel_item(s, "window", editor))
    wait_for(lambda: list(s.windows())[0] == editor, "the editor to come to the front")
    assert s.windows()[editor]["focused_by"] == [c1]
    assert not s.windows()[editor]["minimized"]
    one.type(" and back")
    assert s.cursors()[c2]["focus"] == term
    s.alive()


def focused(s, window, cursor):
    wait_for(lambda: s.windows()[window]["focused_by"] == [cursor], f"window {window} to get focus from {cursor}")
    return window


def test_a_running_app_opens_a_window_for_whoever_asked(s):
    """Many apps are one program however often they are started: start one a
    second time and the one already running opens the window. That window is
    the doing of whoever started it the second time, not of whoever is using
    the app: it opens where they are, and is theirs to type in."""
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "mousepad")["id"]
    focused(s, mine, 1)
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]

    # A program on a desktop out of sight starts the editor I have open.
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="mousepad --opening-mode=window")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert s.cursors()[1]["focus"] == mine and desktops_of(s, "current") == 1
    assert not windows[its]["visible"]  # (nothing came up in front of me)
    assert [w["id"] for w in agent.cmd("windows")["windows"] if w["visible"]] == [its]

    # A window I open in it myself is still mine, there and then...
    before = set(s.windows())
    s.cmd("key", 1, "ctrl+shift+n")
    new = wait_for(lambda: set(s.windows()) - before, "my new window").pop()
    focused(s, new, 1)
    assert (s.windows()[new]["desktop"], s.windows()[new]["focused_by"]) == (1, [1])
    # ...and someone else at the desk who starts it gets one of their own.
    two = s.new_cursor("guest")
    s.cmd("move", two, 1200, 600)
    before = set(s.windows())
    s.cmd("spawn", two, text="mousepad --opening-mode=window")
    theirs = wait_for(lambda: set(s.windows()) - before, "the guest's window").pop()
    focused(s, theirs, two)
    assert s.windows()[theirs]["focused_by"] == [two] and s.cursors()[1]["focus"] == new
    # Kept off a desktop, the program is told so in a way it can act on.
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "off")
    reply = agent.cmd("desktop", cid, 3)
    assert (reply["ok"], reply["code"], reply["dispatched"]) == (False, "denied", False), reply
    s.alive()


test_a_running_app_opens_a_window_for_whoever_asked.dbus = True


def test_picking_a_running_app_opens_another_window(s):
    """Picked from a launcher, an app that is already running opens a window
    for whoever picked it, where they are. Left to itself it might add a tab
    to a window someone else has, on a desktop the picker cannot see."""
    def pick(cursor, name):
        before = set(s.windows())
        s.cmd("launcher", cursor, "open")
        s.type(cursor, name)
        assert s.cmd("launcher", cursor)["launcher"]["results"][0].lower().startswith(name)
        s.cmd("key", cursor, "Return")
        new = wait_for(lambda: set(s.windows()) - before, f"a window from picking {name}")
        return focused(s, new.pop(), cursor)

    # An app of this test's own: it says how in its desktop file.
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps)
    with open(os.path.join(apps, "scribble.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nExec=foot -a scribble -T %c sleep 60 %U\n"
                "Name=Scribble's Notes\nActions=about;new-window;\n\n"
                "[Desktop Action about]\nName=About\nExec=foot -a scribble -T about sleep 60\n\n"
                "[Desktop Action new-window]\nName=New Window\n"
                "Exec=foot -a scribble -T another-%c sleep 60\n")
    s.cmd("move", 1, 400, 300)
    one = pick(1, "scribble")
    two = pick(1, "scribble")
    assert [s.windows()[w]["title"] for w in (one, two)] == ["Scribble's Notes", "another-Scribble's Notes"], s.windows()

    # Mousepad says nothing, and by itself would add a tab; qoo knows how to ask.
    mine = pick(1, "mousepad")
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]
    before = set(s.windows())
    assert agent.cmd("launcher", cid, "open")["ok"]
    assert agent.cmd("type", cid, text="mousepad")["ok"]
    assert agent.cmd("key", cid, "Return")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "the program's window").pop()
    focused(s, its, cid)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert s.cursors()[1]["focus"] == mine and desktops_of(s, "current") == 1

    # And I, on my desktop, picking the app the program now has open too.
    again = pick(1, "mousepad")
    windows = s.windows()
    assert (windows[again]["desktop"], windows[again]["focused_by"]) == (1, [1]), windows[again]
    assert windows[its]["focused_by"] == [cid]

    # (That one is in my editor: it is open to the program because it started
    # it, which can be taken back. Nothing else of mine is.)
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    assert windows[its]["open_to"] == [cid] and usable() == {its}
    s.cmd("window-open", its, cid, "off")
    assert usable() == set()
    s.alive()


test_picking_a_running_app_opens_another_window.dbus = True


def test_picking_an_app_an_agent_has_running(s):
    """The other way about: an agent has the editor open, and I pick it. The
    window is mine, where I am, though it comes from the agent's program."""
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    s.cmd("move", 1, 400, 300)
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="mousepad")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    focused(s, its, cid)
    before = set(s.windows())
    s.cmd("launcher", 1, "open")
    s.type(1, "mousepad\n")
    mine = wait_for(lambda: set(s.windows()) - before, "my window").pop()
    focused(s, mine, 1)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[mine]["desktop"], windows[mine]["focused_by"]) == (1, [1]), windows[mine]
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert windows[mine]["started_by"] == "helper"  # (whose program it is, it says)
    assert {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]} == {its}
    assert agent.raw(f"focus {cid} {mine}")["code"] == "denied"
    s.alive()


test_picking_an_app_an_agent_has_running.dbus = True


def test_shared_cursor(s):
    """A cursor lent to a program: its connection can be that cursor and
    nothing else, and the person at the desk can stop it."""
    sock = s.env["QOO_SOCKET"]
    share = s.cmd("share", "new", "claude")["share"]
    cid, secret = share["cursor"], share["token"]
    assert len(secret) == 40 and s.cursors()[cid]["name"] == "claude"
    assert s.cursors()[cid]["shared"] == {"id": share["id"], "cursor": cid, "access": "act",
                                          "paused": False, "revision": 1, "screen": None,
                                          "label": "claude", "windows": "own", "programs": "door",
                                          "person": person(s, cid), "level": "see", "can": ["see", "open"]}
    assert "token" not in json.dumps(s.cmd("shares")) and "token" not in json.dumps(s.cmd("cursors"))
    assert s.q.cmd("share", cid, "again")["ok"] is False  # one share per cursor

    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + secret)["ok"]
    assert agent.cmd("me")["cursor"]["id"] == cid

    # It works as itself: opens a terminal, types, looks at the screen.
    a = os.path.join(s.dir, "a.txt")
    assert agent.cmd("move", cid, 500, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {a}'")["ok"]
    win = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    assert s.windows()[win]["focused_by"] == [cid]
    time.sleep(0.4)
    assert agent.cmd("type", cid, text="hello\n")["ok"]
    expect_file(a, "hello\n")
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win]
    shot = agent.cmd("shot", "cursor", cid)
    assert shot["ok"] and len(shot["png"]) > 1000 and shot["width"] == 1600
    assert agent.cmd("shot", "window", win)["ok"]

    # It cannot be anyone else, or run qoo.
    for words in (("move", 1, 5, 5), ("type", 1, "x"), ("key", 1, "a"), ("spawn", 1, "foot"),
                  ("shot", "cursor", 1), ("quit",), ("quit", "restart"), ("quit", "status"),
                  ("quit", "now"), ("quit", "restart", "now"), ("lock",), ("cursors",), ("cursor-new", "x"),
                  ("cursor-remove", 1), ("output-add",), ("output", "HEADLESS-1", "scale", 2),
                  ("share", "new", "more"), ("shares",), ("unshare", share["id"]),
                  ("share-pause", share["id"], "off"), ("notify", "x"), ("shape", cid, "text"),
                  ("shot", "cursor", cid, os.path.join(s.dir, "stolen.png")),
                  ("as", "x")):
        reply = agent.cmd(*words)
        assert reply["ok"] is False, (words, str(reply)[:200])
    assert "png" in agent.cmd("shot", "cursor", cid, " ")  # (no file name: no file)
    assert agent.raw("as " + secret)["ok"]  # (the "as x" above lost it nothing it had)
    assert not os.path.exists(os.path.join(s.dir, "stolen.png")) and not os.path.exists(" ")
    assert s.cursors()[1]["x"] != 5
    # Nor with the keys that quit and lock.
    assert agent.cmd("key", cid, "alt+shift+e")["ok"] and agent.cmd("key", cid, "alt+l")["ok"]
    s.alive()
    assert s.cmd("locked")["locked"] is False

    # "As it was when I looked": a picture names the arrangement it shows,
    # and an action guarded by that name is refused once things have moved.
    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "move", cid, 520, 420)["ok"]
    assert agent.cmd("shot", "cursor", cid)["frame"] == frame  # (pointers moving is no change)
    assert agent.cmd("type", cid, text="typing changes nothing either\n")["ok"]
    assert agent.cmd("guard", f"frame={frame}", "button", cid, "left")["ok"]
    mine = s.windows()[win]
    other = s.terminal(1, os.path.join(s.dir, "other.txt"))["id"]  # a window appears
    reply = agent.cmd("guard", f"frame={frame}", "move", cid, 600, 400)
    assert refused(reply, "stale_ref") and s.cursors()[cid]["x"] == 520, reply
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "move", cid, 530, 420)["ok"]
    size = lambda: (s.windows()[win]["width"], s.windows()[win]["height"])
    before = size()
    s.cmd("tile", mine["id"], "left")  # a window moves
    wait_for(lambda: s.windows()[win]["x"] == 0 and size() != before, "the window to tile")
    assert refused(agent.cmd("guard", f"frame={frame}", "button", cid, "left"), "stale_ref")
    s.cmd("tile", mine["id"], "none")
    wait_for(lambda: size() == before, "it to be as it was")  # (it takes its time for that)
    assert refused(agent.cmd("guard", "frame=F00000000-HEADLESS-1-0", "move", cid, 1, 1), "stale_ref")

    # The same for typing: guarded by where its keys went when it looked.
    me = agent.cmd("me")
    key = me["focus_ref"]
    assert me["cursor"]["focus"] == win and me["launcher"] is False and len(me["epoch"]) == 8
    assert agent.cmd("guard", f"focus={key}", "type", cid, text="guarded\n")["ok"]
    expect_file(a, "hello\ntyping changes nothing either\nguarded\n")
    offered = agent.cmd("launcher", cid, "open")["launcher"]["results"]  # its keys now go to its launcher
    assert "Terminal" in offered and "Quit qoo" not in offered and "Lock screen" not in offered, offered
    assert "Quit qoo" in [t["name"] for t in s.cmd("launcher", 1, "open")["launcher"]["tiles"]]
    s.cmd("launcher", 1, "close")
    assert refused(agent.cmd("guard", f"focus={key}", "type", cid, text="rm -rf\n"), "stale_ref")
    assert agent.cmd("me")["launcher"] is True
    assert agent.cmd("launcher", cid, "close")["launcher"] is None
    assert agent.cmd("launcher", 1, "open")["ok"] is False and s.q.cmd("launcher", 1, "close")["ok"]
    key = agent.cmd("me")["focus_ref"]
    told = agent.cmd("guard", f"frame={agent.cmd('shot', 'cursor', cid)['frame']}", f"focus={key}",
                     "type", cid, text="both\n")
    assert told["ok"], told
    # Its window closes under it; its keys fall to the other window, and a
    # guarded line meant for the first is not typed there.
    s.cmd("window-open", other, cid, "on")
    assert agent.cmd("focus", cid, other)["ok"] and agent.cmd("focus", cid, win)["ok"]
    key = agent.cmd("me")["focus_ref"]
    agent.cmd("close", win)
    wait_for(lambda: win not in s.windows(), "the agent's window to close")
    assert s.cursors()[cid]["focus"] != win
    assert refused(agent.cmd("guard", f"focus={key}", "type", cid, text="for my own window\n"), "stale_ref")
    time.sleep(0.3)
    assert open(os.path.join(s.dir, "other.txt")).read() == ""
    s.cmd("close", other)
    wait_for(lambda: not s.windows(), "the windows to close")
    win = wait_for(lambda: agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat >> {a}'")["ok"] and
                   wait_for(lambda: list(s.windows()), "a new window"), "the agent's new window")[0]
    time.sleep(0.4)
    with open(a, "w"):
        pass
    agent.cmd("type", cid, text="hello\n")
    expect_file(a, "hello\n")
    assert refused(agent.cmd("quit"), "denied") and refused(agent.cmd("move", 1, 5, 5), "denied")

    # Going somewhere and acting there is one step, so nothing can move in
    # between and no button is left held: click, drag, scroll-at.
    box = s.windows()[win]
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    reply = agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 200, box["y"] + 200, "left", 2)
    assert reply["ok"] and (reply["x"], reply["y"]) == (box["x"] + 200, box["y"] + 200), reply
    assert agent.cmd("guard", f"frame={frame}", "scroll-at", cid, box["x"] + 100, box["y"] + 100, 2)["ok"]
    assert agent.cmd("type", cid, text="clicked\n")["ok"]
    expect_file(a, "hello\nclicked\n")
    # A drag by its title bar moves the window (and so the picture is old).
    reply = agent.cmd("guard", f"frame={frame}", "drag", cid, box["x"] + 150, box["y"] + 12,
                      box["x"] + 250, box["y"] + 72)
    assert reply["ok"], reply
    wait_for(lambda: s.windows()[win]["x"] == box["x"] + 100, "the drag to move the window")
    assert s.windows()[win]["y"] == box["y"] + 60
    assert refused(agent.cmd("guard", f"frame={frame}", "click", cid, 5, 5), "stale_ref")
    agent.cmd("move", cid, box["x"] + 300, box["y"] + 200)  # the button is up again
    time.sleep(0.2)
    assert s.windows()[win]["x"] == box["x"] + 100
    # A program that goes away with a button held does not leave it held.
    box = s.windows()[win]
    gone = qooctl.Qoo(sock)
    assert gone.raw("as " + secret)["ok"]
    gone.cmd("move", cid, box["x"] + 150, box["y"] + 12)
    gone.cmd("button", cid, "left", "down")
    gone.sock.close()
    gone.file.close()
    time.sleep(0.2)
    agent.cmd("move", cid, box["x"] + 300, box["y"] + 200)
    time.sleep(0.2)
    assert s.windows()[win]["x"] == box["x"], (s.windows()[win], box)
    agent.cmd("click", cid, box["x"] + 200, box["y"] + 200)

    # The bridge can have qoo ask whoever is at the desk, on the desktop.
    asked = s.cmd("share", "ask", "Controlplaine")["request"]
    assert asked["state"] == "pending" and s.q.cmd("share", "ask", "another")["ok"] is False
    question = lambda: [n for n in s.notifications() if n["summary"] == "Lend a cursor to an agent?"]
    note = wait_for(question, "the question")[0]
    assert "Controlplaine" in note["body"], note
    s.screenshot("asking")
    # A click that was already on its way when it came up is not an answer...
    allow = {b["id"]: b for b in note["buttons"]}["allow"]
    s.cmd("click", 1, allow["x"] + 20, allow["y"] + 10)
    assert s.cmd("share", "asked")["request"] == asked and question()
    # ...nor is a lent cursor's, nor one that is on neither button.
    answer(s, cid, note, conn=agent)
    s.cmd("click", 1, note["x"] + 30, note["y"] + 20)
    assert s.cmd("share", "asked")["request"] == asked and question()
    answer(s, 1, note)
    said = s.cmd("share", "asked")["request"]
    assert said["id"] == asked["id"] and said["state"] == "allowed" and not question(), said
    assert said["share"]["label"] == "Controlplaine" and len(said["share"]["token"]) == 40
    assert s.cursors()[said["share"]["cursor"]]["name"] == "Controlplaine"
    s.cmd("unshare", said["share"]["id"])
    assert "share" not in s.cmd("share", "asked")["request"]
    # Refuse, or a right click, says no; so does letting it lapse. It counts
    # with a launcher of one's own open, too: Settings is, when lending.
    s.cmd("share", "ask", "Nobody")
    s.cmd("sheet", 1, "settings", "agents")
    answer(s, 1, wait_for(question, "a question to refuse")[0], "refuse")
    assert s.cmd("share", "asked")["request"]["state"] == "denied" and not question()
    s.cmd("key", 1, "Escape")
    again = s.cmd("share", "ask", "Someone")["request"]
    assert again["id"] == asked["id"] + 2
    note = wait_for(question, "the second question")[0]
    time.sleep(0.6)
    s.cmd("move", 1, note["x"] + 30, note["y"] + 20)
    s.cmd("button", 1, "right")
    said = s.cmd("share", "asked")["request"]
    assert said["state"] == "denied" and "share" not in said and not question(), said
    assert len(s.cmd("shares")["shares"]) == 1
    # The question lasts no longer than the connection that asked it: a
    # bridge that has gone cannot be handed a cursor by a late click.
    bridge = qooctl.Qoo(sock)
    assert bridge.cmd("share", "ask", "Gone")["request"]["state"] == "pending"
    wait_for(question, "the third question")
    bridge.sock.close()
    bridge.file.close()
    wait_for(lambda: not question(), "the question to be withdrawn")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"
    # ...nor keep one that was allowed before it heard so.
    bridge = qooctl.Qoo(sock)
    bridge.cmd("share", "ask", "Gone")
    answer(s, 1, wait_for(question, "the fourth question")[0])
    assert len(s.cmd("shares")["shares"]) == 2
    bridge.sock.close()
    bridge.file.close()
    wait_for(lambda: len(s.cmd("shares")["shares"]) == 1, "the unheard share to be undone")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"

    # A share to watch only: pictures and lists, and no hands.
    asked = s.cmd("share", "ask-view", "Watcher")["request"]
    assert asked["access"] == "view" and asked["state"] == "pending"
    watching = lambda: [n for n in s.notifications() if n["summary"] == "Let an agent watch this desktop?"]
    note = wait_for(watching, "the question about watching")[0]
    assert note["id"] == asked["notification"] and "cannot click or type" in note["body"], note
    s.screenshot("asking-to-watch")
    answer(s, 1, note)
    seen = s.cmd("share", "asked")["request"]["share"]
    assert seen["access"] == "view" and s.cursors()[seen["cursor"]]["shared"]["access"] == "view"
    watcher = qooctl.Qoo(sock)
    assert watcher.raw("as " + seen["token"])["share"]["access"] == "view"
    wid = seen["cursor"]
    assert watcher.cmd("me")["cursor"]["id"] == wid and watcher.cmd("windows")["ok"]
    assert watcher.cmd("shot", "cursor", wid)["png"] and watcher.cmd("shot", "window", win)["png"]
    was = s.cursors()[wid]
    for words in (("move", wid, 5, 5), ("click", wid, 5, 5), ("key", wid, "Return"),
                  ("focus", wid, win), ("close", win), ("tile", win, "left"),
                  ("launcher", wid, "open"), ("desktop", wid, 2), ("shot", "cursor", cid)):
        assert refused(watcher.cmd(*words), "denied"), words
    assert refused(watcher.cmd("type", wid, text="x"), "denied")
    assert refused(watcher.cmd("spawn", wid, text="foot"), "denied")
    assert s.cursors()[wid] == was and win in s.windows()
    # A program can tie its share to its connection, so that a crash does
    # not leave a cursor behind. Others on the same share are not tied.
    other = qooctl.Qoo(sock)
    assert other.raw("as " + seen["token"])["ok"] and other.cmd("me")["bound"] is False
    other.sock.close()
    other.file.close()
    time.sleep(0.2)
    assert watcher.cmd("me")["ok"] and watcher.cmd("bind") == {"ok": True, "bound": True}
    assert watcher.cmd("me")["bound"] is True and refused(watcher.cmd("bind", "x"), "denied")
    watcher.sock.close()
    watcher.file.close()
    wait_for(lambda: wid not in s.cursors(), "the bound share to end with its connection")
    assert len(s.cmd("shares")["shares"]) == 1
    s.cmd("move", 1, 300, 300)

    # No mouse or keyboard is ever attached to a cursor made for a program:
    # not a new device looking for a home, and not by the keys that send
    # one's keyboard to cursor N.
    viewer = s.vnc_server(5941)
    viewer.pointer(900, 700)
    human = wait_for(lambda: [d for d in s.cmd("devices")["devices"] if d["cursor"]], "the viewer's devices")
    assert all(d["cursor"] not in (cid,) for d in human), human
    for sym, down in ((0xFFE9, 1), (ord(str(cid)), 1), (ord(str(cid)), 0), (0xFFE9, 0)):  # Alt+N
        viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
        time.sleep(0.05)
    time.sleep(0.3)
    devices = s.cmd("devices")["devices"]
    assert devices and all(d["cursor"] != cid for d in devices), devices
    assert s.q.cmd("attach", devices[0]["id"], cid)["ok"] is False
    viewer.close()
    s.helpers[-1].terminate()
    wait_for(lambda: len(s.cursors()) == 2, "the viewer's cursor to go")

    # A wrong secret gets a connection nothing, then or afterwards.
    stranger = qooctl.Qoo(sock)
    assert stranger.raw("as " + "0" * 40)["ok"] is False
    assert stranger.cmd("cursors")["ok"] is False and stranger.cmd("quit")["ok"] is False
    # qooctl takes the secret from the environment.
    run = lambda *words: json.loads(subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "qooctl"), *words],
        env={**s.env, "QOO_SHARE": secret}, capture_output=True, text=True).stdout)
    assert run("me")["cursor"]["id"] == cid and run("quit")["ok"] is False

    # The person at the desk clicks its pill in the panel: it stops...
    before = agent.cmd("me")
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert before["paused"] is False and before["locked"] is False and before["revision"] == 1
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left")
    assert s.cmd("shares")["shares"][0]["paused"] is True
    me = agent.cmd("me")  # (which it can still ask)
    assert me["ok"] and me["paused"] is True and me["revision"] == 2, me
    reply = agent.cmd("type", cid, text="while paused\n")
    assert reply["ok"] is False and reply["code"] == "paused", reply
    assert agent.cmd("shot", "cursor", cid)["ok"] is False
    s.screenshot("paused")
    # ...and carries on when clicked again. It cannot click that for itself.
    s.cmd("button", 1, "left")
    assert s.cmd("shares")["shares"][0]["paused"] is False
    # What it saw before the pause no longer counts, though nothing moved.
    me = agent.cmd("me")
    assert me["paused"] is False and me["revision"] == 3 and me["focus_ref"] != before["focus_ref"]
    assert refused(agent.cmd("guard", f"frame={frame}", "move", cid, 3, 3), "stale_ref")
    assert refused(agent.cmd("guard", f"focus={before['focus_ref']}", "type", cid, text="x"), "stale_ref")
    assert agent.cmd("guard", f"focus={me['focus_ref']}", "move", cid, x, y)["ok"]
    assert agent.cmd("button", cid, "left")["ok"]
    assert agent.cmd("button", cid, "middle")["ok"]
    assert s.cmd("shares")["shares"] == [{"id": share["id"], "cursor": cid, "access": "act",
                                          "paused": False, "revision": 3, "screen": None,
                                          "label": "claude", "windows": "own", "programs": "door",
                                          "person": person(s, cid), "level": "see", "can": ["see", "open"]}]
    assert agent.cmd("move", cid, 500, 400)["ok"] and agent.cmd("button", cid, "left")["ok"]
    assert agent.cmd("type", cid, text="again\n")["ok"]
    expect_file(a, "hello\nclicked\nagain\n")

    # Nothing gets through a locked screen.
    s.cmd("lock")
    reply = agent.cmd("shot", "cursor", cid)
    assert reply["ok"] is False and reply["code"] == "locked", reply
    assert agent.cmd("type", cid, text="pw\n")["ok"] is False
    assert agent.cmd("me")["locked"] is True and s.q.cmd("share", "ask", "x")["ok"] is False
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False and agent.cmd("me")["ok"]

    # A middle click on the pill ends the loan; its cursor goes with it.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "middle")
    assert s.cmd("shares")["shares"] == [] and cid not in s.cursors()
    reply = agent.cmd("me")
    assert reply["ok"] is False and reply["code"] == "ended", reply
    assert qooctl.Qoo(sock).raw("as " + secret)["ok"] is False
    # An existing cursor can be lent as well; ending that leaves the cursor.
    two = s.new_cursor("guest")
    lent = s.cmd("share", two, "a helper")["share"]
    assert lent["label"] == "a helper" and lent["cursor"] == two
    s.cmd("unshare", lent["id"])
    assert two in s.cursors() and s.cursors()[two]["shared"] is None
    s.alive()


test_shared_cursor.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_share_kept_to_one_screen(s):
    """A share can be kept to one screen. Its cursor cannot leave that screen,
    and what is on the others is not its to see, click or type in."""
    sock = s.env["QOO_SOCKET"]
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    own = s.cmd("output-add", "1280x720")["name"]  # to the right, from x=1600
    s.cmd("move", 1, 500, 400)
    mine = s.terminal(1, a)["id"]
    time.sleep(0.3)

    def refused(reply, code="denied"):
        return reply["ok"] is False and reply["code"] == code

    assert s.q.cmd("share", "new", "screen=NOWHERE", "agent")["ok"] is False
    assert s.q.cmd("share", 1, f"screen={own}", "me")["ok"] is False  # (not a cursor with a mouse)
    assert s.cursors()[1]["shared"] is None
    share = s.cmd("share", "new", f"screen={own}", "agent")["share"]
    cid = share["cursor"]
    assert share["screen"] == own and share["label"] == "agent", share
    assert s.cursors()[cid]["output"] == own and s.cursors()[cid]["shared"]["screen"] == own
    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + share["token"])["share"]["screen"] == own
    assert agent.cmd("me")["screen"] == own

    # It is told about its own screen and nothing else.
    assert [o["name"] for o in agent.cmd("outputs")["outputs"]] == [own]
    assert agent.cmd("windows")["windows"] == []
    assert [d["output"] for d in agent.cmd("desktops")["screens"]] == [own]
    assert {i["output"] for i in agent.cmd("panel")["items"]} == {own}
    assert agent.cmd("shot", "screen", own)["png"] and agent.cmd("shot", "cursor", cid)["png"]
    assert refused(agent.cmd("shot", "screen", "HEADLESS-1"))
    assert refused(agent.cmd("shot", "window", mine))

    # It cannot go to the other screen, or handle a window there.
    for words in (("move", cid, 500, 400), ("click", cid, 500, 400),
                  ("drag", cid, 1700, 300, 500, 400), ("scroll-at", cid, 500, 400, 1),
                  ("focus", cid, mine), ("close", mine), ("minimize", mine),
                  ("tile", mine, "left"), ("fullscreen", mine), ("send", mine, "desktop", 2)):
        assert refused(agent.cmd(*words)), words
    assert agent.cmd("move", cid, 1650, 300)["ok"]
    assert agent.cmd("move-rel", cid, -500, 0)["ok"]
    assert (s.cursors()[cid]["x"], s.cursors()[cid]["output"]) == (1600, own), s.cursors()[cid]
    w = s.windows()[mine]
    assert not w["minimized"] and w["tile"] == "none" and w["focused_by"] == [1]

    # What it opens is on its screen, and its to use.
    assert agent.cmd("move", cid, 2200, 350)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {b}'")["ok"]
    win = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    assert s.windows()[win]["output"] == own
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win]
    assert agent.cmd("type", cid, text="kept in\n")["ok"]
    expect_file(b, "kept in\n")

    # It cannot send that window off its screen, by command or by key.
    assert refused(agent.cmd("send", win, "screen", "HEADLESS-1"))
    assert agent.cmd("key", cid, "alt+shift+Left")["ok"]
    time.sleep(0.2)
    assert s.windows()[win]["output"] == own

    # If someone at the desk takes the window to another screen, the share's
    # keys stop going to it.
    s.cmd("send", win, "screen", "HEADLESS-1")
    assert s.windows()[win]["output"] == "HEADLESS-1"
    assert s.cursors()[cid]["focus"] is None and cid not in s.windows()[win]["focused_by"]
    assert refused(agent.cmd("type", cid, text="gone\n"))  # (it is in no window)
    assert refused(agent.cmd("focus", cid, win)) and agent.cmd("windows")["windows"] == []
    time.sleep(0.3)
    assert read(b) == "kept in\n"

    # A window of another screen that hangs over onto its own is still not
    # its to click or type in.
    w = s.windows()[mine]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1500, 300)
    s.cmd("button", 1, "left", "up")
    w = s.windows()[mine]
    assert w["output"] == "HEADLESS-1" and w["x"] + w["width"] > 1700, w
    assert agent.cmd("click", cid, 1660, w["y"] + 120)["ok"]
    assert s.cursors()[cid]["focus"] is None and s.windows()[mine]["focused_by"] == [1]
    assert refused(agent.cmd("type", cid, text="not mine\n"))
    time.sleep(0.3)
    assert read(a) == ""
    # Nor to look at: in its pictures there is a grey place, and beside it what it may see.
    grey, over, beside = (0x33, 0x38, 0x45), (1680, w["y"] + 120), (2700, 600)
    desk = s.cmd("shot", "screen", own)
    assert shot_pixel(desk, *over) != grey
    for what in (("screen", own), ("cursor", cid)):
        shot = agent.cmd("shot", *what)
        assert shot_pixel(shot, *over) == grey and shot_pixel(shot, *beside) == shot_pixel(desk, *beside), what

    # Whoever is at the desk can let it go anywhere, or keep it in again.
    revision = agent.cmd("me")["revision"]
    s.cmd("share-screen", share["id"], "any")
    assert s.cursors()[cid]["shared"]["screen"] is None and agent.cmd("me")["screen"] is None
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) != grey
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")  # (that window's desktop)
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) == grey
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "on")
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) != grey
    revision = agent.cmd("me")["revision"] - 1
    assert agent.cmd("move", cid, 500, 400)["ok"] and s.cursors()[cid]["output"] == "HEADLESS-1"
    assert len(agent.cmd("outputs")["outputs"]) == 2
    s.cmd("share-screen", share["id"], own)
    assert s.cursors()[cid]["output"] == own and agent.cmd("me")["revision"] == revision + 2
    assert refused(agent.cmd("move", cid, 500, 400))
    assert s.q.cmd("share-screen", share["id"], "NOWHERE")["ok"] is False

    # Asking for one says which screen, and the answer keeps to it.
    asked = s.cmd("share", "ask", f"screen={own}", "Helper")["request"]
    assert asked["screen"] == own and asked["state"] == "pending"
    note = wait_for(lambda: [n for n in s.notifications()
                             if n["summary"] == "Lend a cursor to an agent?"], "the question")[0]
    assert f"Only screen {own}" in note["body"], note
    s.screenshot("asking-for-one-screen")
    answer(s, 1, note)
    helper = s.cmd("share", "asked")["request"]["share"]
    assert helper["screen"] == own and s.cursors()[helper["cursor"]]["output"] == own

    # The screen goes away: the shares kept to it end, and are not let loose
    # on the screens that are left.
    s.cmd("output-remove", own)
    wait_for(lambda: s.cmd("shares")["shares"] == [], "the shares to end with their screen")
    assert cid not in s.cursors() and helper["cursor"] not in s.cursors()
    assert refused(agent.cmd("me"), "ended")
    s.alive()


# ---- robustness: what a program sends, or an app does, must not hurt anyone


def test_control_socket_takes_anything(s):
    """Nonsense, half a line, or not reading the answers: nothing anybody
    sends on the control socket stops the desktop."""
    # Numbers that are not numbers are refused, and nothing is done.
    before = s.cursors()[1]
    for line in ("move 1 nan nan", "move 1 inf 5", "move 1 1e300 -1e300", "move 1 5", "scroll 1 nan",
                 "click 1 nan 4", "drag 1 5 5 nan inf", "scroll-at 1 5 5 x",
                 "output HEADLESS-1 scale nan", "output HEADLESS-1 pos 2147483647 0",
                 "output HEADLESS-1 mode 800x600@nan"):
        assert s.q.raw(line)["ok"] is False, line
    after = s.cursors()[1]
    assert (after["x"], after["y"]) == (before["x"], before["y"]), (before, after)

    # A name that is cut off is not cut in the middle of a letter, and what
    # is not text at all does not break the answer.
    s.q.file.write(b"cursor-name 1 a" + "\u00e9".encode() * 30 + b"\n")
    s.q.file.flush()
    assert json.loads(s.q.file.readline())["ok"]
    assert s.cursors()[1]["name"] == "a" + "\u00e9" * 19
    s.q.file.write(b"cursor-name 1 x\xff\xfey\n")
    s.q.file.flush()
    assert json.loads(s.q.file.readline())["ok"] and s.cursors()[1]["name"] == "xy"

    # A program that asks for a lot and reads none of it waits by itself.
    deaf = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deaf.connect(s.env["QOO_SOCKET"])
    deaf.sendall(b"shot screen HEADLESS-1\n" * 60)
    slowest = 0
    for _ in range(40):
        began = time.time()
        s.cmd("cursors")
        slowest = max(slowest, time.time() - began)
        time.sleep(0.01)
    assert slowest < 0.1, f"the desktop stood still for {slowest:.2f} s"
    # ...and when it does read, every answer is there, whole and in order.
    answers = deaf.makefile("rb")
    for _ in range(60):
        reply = json.loads(answers.readline())
        assert reply["ok"] and len(reply["png"]) > 1000
    deaf.sendall(b"locked\n")
    assert json.loads(answers.readline())["ok"]
    deaf.sendall(b"shot screen HEADLESS-1\n" * 5)
    answers.close()
    deaf.close()  # (gone in the middle of a picture)

    # One that says something and leaves at once is still heard.
    brief = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    brief.connect(s.env["QOO_SOCKET"])
    brief.sendall(b"cursor-name 1 heard\n")
    brief.close()
    wait_for(lambda: s.cursors()[1]["name"] == "heard", "the last words to be acted on")
    # A line with no end is cut off, not kept.
    endless = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    endless.connect(s.env["QOO_SOCKET"])
    endless.settimeout(5)
    try:
        for _ in range(100):
            endless.sendall(b"x" * 65536)
        assert endless.recv(1) == b""
    except (BrokenPipeError, ConnectionResetError):
        pass
    assert oct(os.stat(s.env["QOO_SOCKET"]).st_mode & 0o777) == "0o600"
    # qooctl does not let the rest of an argument be a second command.
    s.run(sys.executable, os.path.join(ROOT, "tools", "qooctl"), "cursor-name", "1", "Bob\nquit")
    assert s.cursors()[1]["name"].startswith("Bob")
    s.alive()


def test_a_share_cannot_get_round_its_limits(s):
    """What a share is kept from it does not get by writing the command
    another way, by looking at the screen, or through a menu."""
    s.cmd("output-add", "1280x720")
    share = s.cmd("share", "new", "screen=HEADLESS-2", "agent")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    before = set(s.windows())
    agent.cmd("spawn", cid, text="foot")
    own = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    assert s.windows()[own]["output"] == "HEADLESS-2"
    for line in (f"send {own} screen HEADLESS-1", f"send {own}\tx screen HEADLESS-1",
                 f"send  {own}  screen  HEADLESS-1", f"send {own} screen\tHEADLESS-1",
                 "shot screen HEADLESS-1", "shot  screen  HEADLESS-1", f"move {cid} 5 5",
                 f"drag {cid} 1700 300 5 5", f"scroll-at {cid} 5 5 1"):
        assert agent.raw(line)["ok"] is False, line
    assert s.windows()[own]["output"] == "HEADLESS-2"
    s.cmd("unshare", share["id"])

    # Kept off the desktop that is showing: no window list, no picture and
    # no bar of it, and its window titles are not in the list of desktops.
    share = s.cmd("share", "new", "agent")["share"]
    cid = share["cursor"]
    s.cmd("move", cid, 1700, 300)
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "foot -T secret")
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert mine["id"] not in [w["id"] for w in agent.cmd("windows")["windows"]]
    assert agent.cmd("shot", "screen", "HEADLESS-1")["code"] == "denied"
    assert not [i for i in agent.cmd("panel")["items"] if i["output"] == "HEADLESS-1"]
    assert "secret" not in json.dumps([agent.cmd("panel"), agent.cmd("desktops"), agent.cmd("windows")])
    s.cmd("unshare", share["id"])

    # The menu of a window's title bar offers it only what the share allows,
    # and goes by how things are when a row is pressed.
    share = s.cmd("share", "new", "windows=all", "screen=HEADLESS-1", "agent")["share"]
    cid = share["cursor"]
    s.cmd("desktop-open", "HEADLESS-1", 2, cid, "off")
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    bar = mine["x"] + 60, mine["y"] + 12
    assert agent.cmd("click", cid, *bar, "right")["ok"]
    def choose(name):
        row = next(r for r in sheet(s, cid)["rows"] if r["id"] == name)
        assert agent.cmd("click", cid, row["x"] + 40, row["y"] + 10)["ok"]
        return {r["id"]: r for r in sheet(s, cid)["rows"]}

    rows = choose("move")
    assert "send-2" not in rows and "send-3" in rows and "screen-HEADLESS-2" not in rows, list(rows)
    rows = choose("back")
    assert "every-desktop" not in rows and rows["close"]["enabled"]
    s.cmd("send", mine["id"], "screen", "HEADLESS-2")
    agent.cmd("click", cid, rows["close"]["x"] + 40, rows["close"]["y"] + 10)
    time.sleep(0.4)
    assert mine["id"] in s.windows()
    s.cmd("unshare", share["id"])

    # What a person has open when they lend their own cursor is not lent.
    s.cmd("sheet", 1, "settings", "general")
    share = s.cmd("share", 1, "agent")["share"]
    assert not s.cursors()[1]["launcher"]
    s.cmd("unshare", share["id"])
    s.alive()


def shot_of(share):
    return f"shot cursor {share['cursor']}"


def fill(s, share):
    """How many answers to `me` a connection holds that nobody reads."""
    conn, held = ask_as(s, share), 0

    def waiting():
        return struct.unpack("i", fcntl.ioctl(conn, termios.FIONREAD, b"\0" * 4))[0]
    while True:
        before = waiting()
        conn.sendall(b"me\n")
        try:
            wait_for(lambda: waiting() > before, "one more", timeout=0.5, interval=0.001)
        except AssertionError:
            conn.close()
            return held
        held += 1


def test_a_picture_stops_with_its_share(s):
    """A picture takes a while to make and a while to send. If the share is
    stopped, or shut out of something, meanwhile, the program does not get it,
    nor the rest of one it has begun to read; and it is told why."""
    noise = "foot -W 300x90 -e sh -c 'head -c 60000 /dev/urandom | base64 -w 0; cat'"
    s.spawn_window(1, noise)
    time.sleep(0.5)

    def unlock():
        s.type(1, "open sesame\n")
        assert s.cmd("locked")["locked"] is False

    def change(what, share):
        if what == "ended":
            s.cmd("unshare", share["id"])
        elif what in ("paused", "resumed"):
            s.cmd("share-pause", share["id"], "on")
            if what == "resumed":
                s.cmd("share-pause", share["id"], "off")
        elif what == "closed":
            s.cmd("desktop-open", "HEADLESS-1", 1, share["cursor"], "off")
        elif what == "kept":
            s.cmd("share-screen", share["id"], "HEADLESS-1")
        elif what in ("locked", "unlocked"):
            s.cmd("lock")
            if what == "unlocked":
                unlock()

    first = s.cmd("share", "new", "first")["share"]
    conn = ask_as(s, first, shot_of(first))
    line = take(conn)
    reply, whole = json.loads(line), len(line)
    assert reply["ok"] is True and shot_image(reply).size == (1600, 900)
    assert whole > 1_000_000, whole  # (more than a connection holds)
    conn.close()

    for what in ("ended", "paused", "resumed", "closed", "kept", "locked", "unlocked"):
        for read in (0, 1, whole // 2):  # (while it is made; begun; half read)
            share = s.cmd("share", "new", what)["share"]
            conn = ask_as(s, share, shot_of(share))
            line = take(conn, read)
            change(what, share)
            line += take(conn)
            reply = json.loads(line)
            codes = [what if what in ("ended", "paused", "locked") else "stale_ref"]
            # (It may have been stopped there and then, before that was over.)
            codes += {"resumed": ["paused"], "unlocked": ["locked"]}.get(what, [])
            assert reply["ok"] is False and reply["code"] in codes, (what, read, line[-300:])
            assert reply["dispatched"] is False and reply["error"], line[-300:]
            assert len(line) < read + whole / 2, (what, read, len(line))
            # The connection goes on, and answers what is asked next.
            conn.sendall((shot_of(share) + "\n").encode())
            again = json.loads(take(conn))
            assert again["ok"] is (what not in ("ended", "paused", "locked")), (what, str(again)[:200])
            conn.close()
            if what == "locked":
                unlock()
            if what != "ended":
                s.cmd("unshare", share["id"])

    # When the last of the picture has gone out, it has gone out.
    share = s.cmd("share", "new", "late")["share"]
    conn = ask_as(s, share, shot_of(share))
    line = take(conn, whole - 2000)
    time.sleep(0.3)
    change("ended", share)
    assert json.loads(line + take(conn))["ok"] is True
    conn.close()

    # Nothing of it had: the connection was full of answers nobody read. What
    # is no picture cannot be cut short, and the connection ends instead.
    for words, what in (("shot", "paused"), ("shot", None), ("windows", "paused"), ("windows", None)):
        share = s.cmd("share", "new", "full")["share"]
        held = fill(s, share)
        assert held > 20, held
        conn = ask_as(s, share, *["me"] * held, shot_of(share) if words == "shot" else words)
        time.sleep(1)
        change(what, share)
        lines = conn.makefile("rb")
        assert all(json.loads(lines.readline())["cursor"] for _ in range(held))
        line = lines.readline()
        if what is None:
            assert json.loads(line)["ok"] is True
        elif words == "shot":
            reply = json.loads(line)
            assert reply["code"] == "paused" and not reply.get("png"), line[-300:]
        else:
            assert line == b"", line
        conn.close()
        s.cmd("unshare", share["id"])

    # A drag is not gone on with either after a pause, short as it may be.
    share = s.cmd("share", "new", "windows=all", "drag")["share"]
    conn = ask_as(s, share, f"drag {share['cursor']} 700 600 900 700")
    time.sleep(0.05)
    # (In one go: the drag does not come to its next step in between.)
    s.q.sock.sendall("".join(f"share-pause {share['id']} {how}\n" for how in ("on", "off")).encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2))
    reply = json.loads(take(conn))
    assert reply["code"] == "stale_ref" and reply["dispatched"] is True, reply
    conn.close()
    s.alive()


test_a_picture_stops_with_its_share.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_a_program_that_does_not_read_is_let_go(s):
    """An answer nobody takes is not kept for ever, and one that is taken
    slowly is not cut off."""
    s.spawn_window(1, "foot -W 300x90 -e sh -c 'head -c 60000 /dev/urandom | base64 -w 0; cat'")
    time.sleep(0.5)
    share = s.cmd("share", "new", "sleeper")["share"]
    sleeper, slow = ask_as(s, share, shot_of(share)), ask_as(s, share, shot_of(share))
    line, began = b"", time.monotonic()
    while time.monotonic() - began < 12:
        line += take(slow, 80_000)
        time.sleep(1)
    assert json.loads(line + take(slow))["ok"] is True
    got = take(sleeper)
    assert got and not got.endswith(b"\n"), len(got)
    # (Its share has not ended: it did not say that it should with it.)
    assert [x["id"] for x in s.cmd("shares")["shares"]] == [share["id"]]
    s.alive()


def test_an_old_apps_list_locks_nothing(s):
    """Lock screen is for an admin when it is picked, not when the list was opened."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("launcher", "open")
    s.type(alex.cursor, "Lock screen")
    assert sheet(s, alex.cursor)["results"][0] == "Lock screen", sheet(s, alex.cursor)
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("key", alex.cursor, "Return")
    assert s.cmd("locked")["locked"] is False


test_an_old_apps_list_locks_nothing.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_demo_screen_addresses(s):
    """Check both ends of each demo screen with stand-ins for the build and viewers."""
    top = tempfile.mkdtemp(dir=s.dir)
    os.mkdir(top + "/scripts")
    for name in ("cat", "chmod", "dirname", "grep", "head", "id", "mkdir", "python3", "seq", "tail"):
        os.symlink(shutil.which(name), top + "/" + name)

    def tool(name, body):
        path = top + "/" + name
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)

    tool("dev", 'test "$1" = build')
    tool("sleep", ":")
    tool("tailscale", """case "$1" in
ip) echo "$ADDRESS" ;;
status) echo '{"Self":{"HostName":"here"}}' ;;
esac""")
    tool("docker", """case "$1" in
rm) exit 0 ;;
run) printf '%s\\n' "$@" > "$FAKE/args" ;;
ps) echo qoo-demo ;;
*) exit 1 ;;
esac""")
    tool("dbus-run-session", 'echo "$QOO_VIRTUAL_SCREENS" > "$FAKE/screens"')
    for name in ("wayvnc", "websockify"):
        tool(name, f'echo "$*" >> "$FAKE/{name}"')
    shutil.copy(os.path.join(ROOT, "scripts", "demo.sh"), top + "/scripts")
    inner = read(os.path.join(ROOT, "scripts", "demo-session.sh"))
    inner = inner.replace("/tmp/home", top + "/home").replace("/tmp/run", top + "/run")
    inner = inner.replace("/src/tools:", "")
    for n, address in ((1, ""), (2, "100.64.0.5")):
        fake = tempfile.mkdtemp(dir=top)
        env = {"PATH": top, "FAKE": fake, "ADDRESS": address}
        subprocess.run(["/bin/sh", top + "/scripts/demo.sh", *([] if n == 1 else ["2"])],
                       env=env, check=True, timeout=10, capture_output=True)
        args = read(fake + "/args").splitlines()
        ports = [v for k, v in zip(args, args[1:]) if k == "-p"]
        assert sorted(ports) == sorted(f"{host}:{port}:{port}" for host in ("127.0.0.1", address) if host
                                       for i in range(n) for port in (5900 + i, 6080 + i)), args
        assert f"QOO_DEMO_SCREENS={n}" in args and args[-1] == "/src/scripts/demo-session.sh"
        env.update(v.split("=", 1) for k, v in zip(args, args[1:]) if k == "-e")
        subprocess.run(["/bin/sh", "-c", inner], env=env, check=True, timeout=10, capture_output=True)
        assert read(fake + "/screens").split() == [env["QOO_HEADLESS_SIZE"]] * (n - 1)

        def calls(name):
            return sorted(line.split() for line in read(fake + "/" + name).splitlines())
        wait_for(lambda: len(calls("wayvnc")) == len(calls("websockify")) == n, "all demo viewers")
        assert sorted((a[a.index("-o") + 1], a[-1]) for a in calls("wayvnc")) == [
            (f"HEADLESS-{i + 1}", str(5900 + i)) for i in range(n)]
        assert [a[-2:] for a in calls("websockify")] == [
            [str(6080 + i), f"127.0.0.1:{5900 + i}"] for i in range(n)]
        assert all("--auth-plugin qoo_origin.OwnPage" in " ".join(a) for a in calls("websockify"))
        assert all(("here" in a) == bool(address) for a in calls("websockify"))


def only_its_own_page(port, *names):
    """A browser says which page wants to connect, and where to."""
    def answer(host, origin):
        page = Browser(port, "", Host=host, Origin=origin)
        page.line.close()
        return page.status
    for name in ("127.0.0.1", "localhost", "[::1]", *names):
        assert answer(f"{name}:{port}", f"http://{name}:{port}") == 101, name
    assert answer("localhost:8080", "http://localhost:8080") == 101, "a tunnel has a port of its own"
    for host, origin in (
            (f"127.0.0.1:{port}", "http://evil.example"),
            (f"127.0.0.1:{port}", f"http://evil.example:{port}"),
            (f"evil.example:{port}", f"http://evil.example:{port}"),  # (a name that leads here)
            (f"localhost:{port}", "http://localhost:3000"),
            (f"localhost:{port}", "http://localhost"),
            (f"127.0.0.1:{port}", "null"),
            (f"127.0.0.1:{port}", f"file://127.0.0.1:{port}"),
            (f"127.0.0.1:{port}", "http://[")):
        assert answer(host, origin) == 403, (host, origin)
    assert answer(f"127.0.0.1:{port}", None) == 403


def test_share_for_its_own_page(s):
    """Without the door there is no password either. So what a browser says of the page that
    wants to connect counts: one from elsewhere, open at this machine, may not."""
    at = Serving(s)
    path = at.run + "/qoo-wayland-7.sock"
    open(path, "w").close()
    at.says("status", json.dumps({"Self": {"DNSName": "desk.example.invalid."}}))
    good, said = at.do("qoo-share", "--port", str(at.port), "--tailnet", "HEADLESS-1", WAYLAND_DISPLAY="wayland-7",
                       QOO_SOCKET=path, PATH=f"{at.top}/dist/bin:{at.env['PATH']}")
    assert good, said
    # What the container would have run, here.
    args, _, runs = at.told("run").partition(" sh -c ")
    assert f"{at.top}/scripts/qoo_origin.py:/qoo/qoo_origin.py:ro" in args, args
    names = args.partition(" NAMES=")[2].partition(" -e ")[0]
    tool = at.top + "/tools/wayvnc"
    with open(tool, "w") as f:
        f.write("#!/bin/sh\nexec sleep 100\n")
    os.chmod(tool, 0o755)
    with socket.create_server(("127.0.0.1", 0)) as vnc:
        port = at.port + 180
        runs = runs.replace("PYTHONPATH=/qoo ", f"PYTHONPATH={at.top}/scripts ").replace(" 6080 ", f" 127.0.0.1:{port} ") \
            .replace("127.0.0.1:5900", f"127.0.0.1:{vnc.getsockname()[1]}")
        viewer = subprocess.Popen(["sh", "-c", runs], env={**at.env, "NAMES": names, "SCREEN": "HEADLESS-1"},
                                  start_new_session=True)
        try:
            wait_for(lambda: not at.free(port), "websockify")
            only_its_own_page(port, "here", "desk", "desk.example.invalid", "Desk.Example.Invalid")
        finally:
            os.killpg(viewer.pid, signal.SIGKILL)
            viewer.wait()
    # And on a machine without Docker, where it runs by itself.
    share = lambda *words: subprocess.run(["sh", ROOT + "/scripts/qoo-share", *words], check=True, timeout=40, stdout=subprocess.DEVNULL,
                                          env={**s.env, "PATH": f"{ROOT}/tools:{os.environ['PATH']}"})
    port = next(p for p in range(26000, 27000, 7) if all(Serving.free(p + n) for n in (0, 180)))
    share("--port", str(port), "HEADLESS-1")
    only_its_own_page(port + 180, socket.gethostname())
    share("stop")
    assert Serving.free(port + 180)
    s.alive()


def test_share_launchers(s):
    """Early arrivals, overlapping launches and stops at known steps."""
    for program in ("app-start", "gate-ends", "share-start"):
        subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tests", program + ".py")],
                       check=True, timeout=60)
    s.alive()


def test_sharing_by_https(s):
    """A certificate is requested only if chosen. At login, the address can be
    there before the name. A stop while waiting must leave no invitation."""
    name = "qoo.example.invalid"
    pairs = {name: certificate(s, name, 1)[0]}
    at = Serving(s, pairs)
    path = at.run + "/qoo-wayland-7.sock"
    open(path, "w").close()
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": path, "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    url = f"{name}:{at.port + 180}/"
    status = json.dumps({"Self": {"DNSName": name + "."}, "CurrentTailnet": {"MagicDNSEnabled": True}})
    at.says("status", status)

    def share(*options, **env):
        return at.do("qoo-share", "--port", str(at.port), "--door", "--tailnet", *options, "HEADLESS-1", **display, **env)

    def stop():
        assert at.do("qoo-share", "stop", **display)[0]
        wait_for(lambda: at.left() == ([], [], [], []), "the gate to end")

    try:
        # A blocked hard link must leave the active log and the invitation intact.
        kept = at.run + "/qoo-last-gate.log"
        os.mkdir(kept)
        good, said = share(QOO_SECURE="0")
        assert good and at.told("said").strip() == "http://" + url, said
        assert said.count("cannot keep the gate log") == 1
        os.rmdir(kept)
        assert not any("/cert/" in line for line in at.asked.said)
        stop()
        # No log at all. Neither opening the gate nor choosing HTTPS depends on it.
        os.makedirs(f"{at.run}/qoo-gate-wayland-7-{at.port}/log")
        good, said = share("--secure")
        assert good and at.told("said").strip() == "https://" + url, said
        assert said.count("continuing without the gate log") == 1
        stop()
        # Tailscale has its address, but a name only the second time it is asked.
        session = subprocess.check_output(["stat", "-c", "%i.%.9Y", path], text=True).strip()
        open(f"{at.run}/qoo-share-wayland-7-{session}.login", "w").close()
        with open(at.top + "/tools/tailscale", "w") as f:
            f.write('#!/bin/sh\nif [ "$1" = ip ]; then cat "$FAKE/address"; '
                    'elif [ -e "$FAKE/wait" ]; then rm "$FAKE/wait"; echo "{}"; else cat "$FAKE/status"; fi\n')
        at.says("wait")
        good, said = share(QOO_SECURE="1", QOO_LOGIN_SESSION=session)
        assert good and "https://" + url in said and at.told("said").strip() == "https://" + url, said
        stop()
        assert at.told("said").strip() == "none"
        pairs.clear()
        good, said = share("--secure")
        assert good and "no certificate" in said and at.told("said").strip() == "http://" + url, said
        stop()

        pending, resume = threading.Event(), threading.Event()
        answer = at.asked.answer

        def late(request):
            if "/cert/" in request:
                pending.set()
                resume.wait(10)
            return answer(request)

        at.asked.answer = late
        result = []
        sharing = threading.Thread(target=lambda: result.append(share("--secure")))
        sharing.start()
        try:
            assert pending.wait(5)
            wait_for(lambda: at.left()[0], "the viewer")
            stop()
        finally:
            resume.set()
            sharing.join(10)
        assert result and not result[0][0] and at.told("said").strip() == "none", result
    finally:
        stop()
    s.alive()


def test_browser_door_log(s):
    """The browser door runs alone, without the host's log helper. Keep the
    call stack when opening a screen fails, but nothing from the request."""
    program = """
import asyncio, runpy, sys
door = runpy.run_path(sys.argv[1])

async def interrupted(self, web, said, visitor, asked):
    raise RuntimeError("dummy-message " + asked["name"])

door["Door"].let_in = interrupted
asyncio.run(door["run"](door["options"](["--listen", "127.0.0.1:0"])))
"""
    path = os.path.join(ROOT, "scripts", "qoo-door")
    with tempfile.TemporaryFile("w+", dir=s.dir) as log:
        server = subprocess.Popen([sys.executable, "-B", "-c", program, path], env=s.env,
                                  stdout=subprocess.PIPE, stderr=log, text=True)
        s.helpers.append(server)
        port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
        with contextlib.closing(Browser(port, "screen=own&name=dummy-name", Cookie="dummy-cookie")) as page:
            assert page.reason() == "Something went wrong here." and page.code == 1011
        server.terminate()
        assert server.wait(5) == 0
        log.seek(0)
        text = log.read()
    assert re.search(r"qoo-door:\d+ come_in\n<string>:\d+ interrupted\nRuntimeError", text), text
    assert "dummy-" not in text


def test_agents_say_what_they_do(s):
    """What an agent says of itself is read in Qooers, over its name in the bar and in `people`;
    but not by somebody who may not see the desktop it is on."""
    share, agent = lend(s, "windows=all", "Robin @ there")
    cid = share["cursor"]
    def robin():
        return next(p for p in s.cmd("people")["people"] if p.get("cursor") == cid)
    row = lambda cursor=1: qooers(s, robin()["id"], cursor)["about"]["label"]

    def tip():
        s.cmd("sheet", 1, "close") # (no notes over the bar while Qooers is open)
        s.cmd("move", 1, 700, 500)
        s.cmd("move", 1, *panel_item(s, "cursor", cid))
        note = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)
        return wait_for(lambda: note()["showing"] and note()["text"], "the note over its name")

    assert robin()["doing"] is None and robin()["paused"] is False
    assert "It says" not in tip()
    assert agent.cmd("doing", cid, "working", text="Running the tests")["ok"]
    since = robin()["doing"]["since"]
    assert robin()["doing"] == {"state": "working", "text": "Running the tests", "since": since} and abs(since - time.time()) < 20
    assert "It says: Running the tests" in tip()
    assert "Running the tests" in row()
    # The same again is nothing new; the state alone will do, and words are one line, of so many characters.
    time.sleep(1.1)
    assert agent.cmd("doing", cid, "working", text="Running the tests")["ok"] and robin()["doing"]["since"] == since
    assert agent.cmd("doing", cid, "waiting", text="May I\nmerge\tit?")["ok"]
    assert robin()["doing"]["text"] == "May I merge it?" and robin()["doing"]["since"] > since
    assert "waits: May I merge it?" in row() and "\nIt waits: May I merge it?" in tip()
    assert agent.cmd("doing", cid, "idle")["ok"] and "nothing to do now" in row()
    assert agent.cmd("doing", cid, "working", text="ä" * 400)["ok"] and robin()["doing"]["text"] == "ä" * 63
    # Each speaks for itself, and in these words only.
    for words in ((cid, "sleeping"), (1, "working"), (cid + 7, "idle"), ("", "idle")):
        assert not agent.cmd("doing", *words)["ok"], words
    assert not s.q.cmd("doing", 1, "working")["ok"], "a person's own cursor is no agent's"
    # Paused, and with the screen locked, it can still say that it has stopped.
    s.cmd("share-pause", share["id"], "on")
    assert agent.cmd("doing", cid, "idle")["ok"] and robin()["doing"]["state"] == "idle" and robin()["paused"]
    assert "paused" in row()
    s.cmd("share-pause", share["id"], "off")
    # Somebody who may not go there does not read it. (An admin reads everything.)
    alex = Own(s, "Alex")
    s.cmd("desktop", cid, 2)
    agent.cmd("doing", cid, "working", text="On the secret plans")
    def theirs():
        s.cmd("sheet", alex.cursor, "qooers")
        return next(r for r in sheet(s, alex.cursor)["rows"] if r["id"] == f"person-{robin()['id']}")["value"]
    assert "On the secret plans" in theirs()
    s.cmd("person", alex.who, "desktop", screen_name(s), 2, "nothing")
    assert "secret" not in theirs() and "On the secret plans" in row()
    # Nothing any more; and it goes with the loan.
    assert agent.cmd("doing", cid)["ok"] and robin()["doing"] is None
    s.alive()


def test_share_logs(s):
    """A full log retains the start and recent output even at an abrupt exit.
    The helper can fill its pipe without waiting for the door to read it."""
    program = r"""
import asyncio, io, os, runpy, sys
import qoo_log

class Short(io.BytesIO):
    def write(self, data):
        return super().write(data[:7])

def trouble():
    raise ValueError("Cookie: dummy-cookie\n/mac/pair?dummy-code\x1b")

async def exercise():
    qoo_log.start()
    with open("/dev/full", "wb", buffering=0) as full:
        qoo_log.Log(full).write("no space\n")
    short = Short()
    log = qoo_log.Log(short)
    log.write("first\n")
    short.seek(qoo_log.MOST - 21)
    short.write(b"\n")
    log.write("\nunfinished")
    log.write("-across-the-cut")
    assert short.getvalue().startswith(b"first\n")
    assert short.getvalue().endswith(b"unfinished-across-the-cut")
    assert len(short.getvalue()) < qoo_log.MOST
    print("first line")
    for i in range(1200):
        print("é" * 1000, i)
    print("recent line")
    print("too long " + "界" * 5000, end="")
    print("lost part")
    errors = runpy.run_path("qoo-door")["menu_errors"]
    with errors() as fd:
        assert not os.get_blocking(fd)
        os.write(fd, b"qoo-mac: a name\033[31m\r\x00\n")
        try:
            while True:
                os.write(fd, b"x" * 4096)
        except BlockingIOError:
            pass
    print()
    try:
        trouble()
    except Exception as error:
        asyncio.get_running_loop().call_exception_handler(
            {"exception": error, "message": "dummy-token", "request": "dummy-invitation"})
    print("last line", file=sys.stderr)
    os._exit(42)

asyncio.run(exercise())
"""
    with tempfile.TemporaryFile("w+b", dir=s.dir) as log:
        done = subprocess.run([sys.executable, "-B", "-c", program], cwd=os.path.join(ROOT, "scripts"),
                              stdout=log, stderr=subprocess.STDOUT, timeout=10)
        assert done.returncode == 42
        assert log.tell() <= 1024 * 1024
        log.seek(0)
        text = log.read().decode()
    assert text.startswith("first line\n") and text.endswith("last line\n")
    assert text.count("is left out") == 1 and "recent line" in text
    assert re.search(r"<string>:\d+ exercise\n<string>:\d+ trouble\nValueError", text) and "dummy-" not in text
    assert "qoo-mac: a name" in text and "lost part" not in text
    assert all(len(line.encode()) <= 4096 and (not line or line.isprintable()) for line in text.split("\n"))


def test_sharing_with_macs(s):
    """Macs have a door of their own, outside of the container. It is there when it is asked
    for, or written down, and ends with the sharing. Without qoo-mac the rest goes on."""
    name = "qoo.example.invalid"
    at = Serving(s, {name: certificate(s, name, 1)[0]})
    path = s.env.get("QOO_SOCKET") or os.path.join(s.runtime, "qoo-wayland-0.sock")
    home = at.top + "/config"
    os.makedirs(home + "/qoo")
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": path, "XDG_CONFIG_HOME": home,
               "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    at.says("status", json.dumps({"Self": {"DNSName": name + "."}, "CurrentTailnet": {"MagicDNSEnabled": True}}))
    shutil.copy(os.path.join(ROOT, "collaboration", "door", "page", "mac.html"), at.top + "/collaboration/door/page")
    for one in ("mac.js", "mac.css"):
        open(f"{at.top}/collaboration/door/page/{one}", "w").close()

    def share(*options, **env):
        good, said = at.do("qoo-share", "--port", str(at.port), "--door", "--tailnet", *options, "HEADLESS-1", **display, **env)
        assert good, said
        return said, "--macs-beside" in at.told("run")

    def asks(path, headers=""):
        with socket.create_connection(("127.0.0.1", at.port + 180), 10) as line:
            line.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}\r\n{headers}\r\n".encode())
            try:
                return line.makefile("rb").read()
            except ConnectionResetError:
                return b""  # (there is nobody behind it)

    def doors():
        found = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):  # (one that has just ended)
                if at.top + "/scripts/qoo-door" in read(f"/proc/{pid}/cmdline"):
                    found.append(pid)
        return found

    said, told = share("--macs")
    assert "there is no qoo-mac here" in said and not told and not doors(), said
    os.makedirs(at.top + "/dist-mac/bin")
    viewer = at.top + "/dist-mac/bin/qoo-mac"
    with open(viewer, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(viewer, 0o755)
    said, told = share()
    assert "Your Macs" not in said and not told and not doors() and asks("/mac") == b"", said
    said, told = share("--macs")
    assert f"Your Macs:   https://{name}:{at.port + 180}/mac" in said and told and len(doors()) == 1, said
    logs = [at.run + "/qoo-last-" + part + ".log" for part in ("gate", "macs")]
    for log, active in zip(logs, ("log", "macs.log")):
        assert os.stat(log).st_mode & 0o777 == 0o600
        assert os.path.samefile(log, f"{at.run}/qoo-gate-wayland-7-{at.port}/{active}")
    # (Tailscale does not know who this is. What is not for Macs goes to the other
    # door, which is in the container, and that is only said to be there.)
    for one in ("/mac", "/mac.js", "/api/macs", "/mac/v1", "/mac/pair"):
        assert b" 403 " in asks(one).split(b"\r\n")[0], one
    for one in ("/", "/mac/other", "/macs", "/page.css"):
        assert asks(one) == b"", one
    headers = ("Cookie: dummy-cookie\r\nAuthorization: Bearer dummy-token\r\n"
               "X-Pair: dummy-code\r\nX-Invitation: dummy-invitation\r\n")
    assert b" 403 " in asks("/mac/pair", headers)
    assert not asks("/dummy-path", headers)
    assert all("dummy-" not in read(log) for log in logs)
    # Shared again, the door before it ends, and the new one has the list.
    with open(home + "/qoo/share", "w") as f:
        f.write("# always\nmacs\n")
    before = doors()
    with contextlib.ExitStack() as stack:
        old = [stack.enter_context(open(log)) for log in logs]
        said, told = share()
        for previous, log in zip(old, logs):
            assert not os.path.samefile(previous.fileno(), log)
    assert told and "https://" in said
    wait_for(lambda: len(doors()) == 1 and doors() != before, "the door before to end")
    said, told = share(QOO_MACS="0")
    assert not told and "http://" in said

    # The switch can close just the Mac door, without taking HTTPS or pairings with it.
    other = home + "/qoo/settings"
    paired = home + "/qoo/macs.json"
    with open(paired, "w") as f:
        f.write("{}\n")
    for line in ("macs = off", "macs", "macs = perhaps", "macs = off\nmacs = on"):
        with open(other, "w") as f:
            f.write(line + "\n")
        said, told = share()
        assert not told and "https://" in said and "Your Macs" not in said, said
        assert at.told("qooctl.log").splitlines()[-1].endswith(" signin macs-off")
    assert share(QOO_MACS="1")[1]
    assert share("--macs", QOO_MACS="0")[1]
    assert read(paired) == "{}\n"
    os.unlink(home + "/qoo/share")
    with open(other, "w") as f:
        f.write("macs = on\n")
    assert not share(QOO_MACS="0")[1]
    assert not share(QOO_SETTINGS=other + ".absent")[1]
    said, told = share()
    assert told and "https://" in said
    assert at.told("qooctl.log").splitlines()[-1].endswith(" signin macs-on")
    # It ends as well when the next one's file is there before it has looked again.
    on = f"{at.run}/qoo-gate-wayland-7-{at.port}/on"
    open(on + ".next", "w").close()
    os.replace(on + ".next", on)
    wait_for(lambda: not doors(), "the door to see that this is another file")
    share()
    assert at.do("qoo-share", "stop", **display)[0]
    wait_for(lambda: not doors() and at.left() == ([], [], [], []), "all of it to end")
    # Both helpers start but the container fails. Their private logs survive undo.
    at.says("no-run")
    good, said = at.do("qoo-share", "--port", str(at.port), "--door", "--tailnet", "--macs",
                       "HEADLESS-1", **display)
    assert not good and "could not start the viewer" in said, said
    wait_for(lambda: not doors() and at.left() == ([], [], [], []), "failed share to be cleared")
    assert "qoo-gate: http:" in read(logs[0]) and "qoo-door:" in read(logs[1])
    s.alive()


def test_serving_a_session(s):
    """./dev host and qoo-share: whatever is missing is said while what runs goes on
    running, sign-in is off only for one who says so, and what came to nothing
    leaves nothing behind."""
    at = Serving(s)
    pid = lambda: open(at.run + "/qoo-host.pid").read().strip()
    name, net, gate = f"qoo-share-wayland-7-{at.port}", "qoo-share-wayland-7-net", f"qoo-gate-wayland-7-{at.port}"
    there = ([name], [net], [gate], ["hw.sh", "qoo-gate"])
    nothing = ([], [], [], [])
    at.do("host.sh", "stop")
    # A stale PID now belongs to another process group. It must neither keep
    # the console from starting nor be told to stop.
    os.mkdir(at.fake + "/scripts")
    open(at.fake + "/scripts/hw.sh", "w").close()

    def console():
        return subprocess.run(["bash", os.path.join(ROOT, "scripts", "qoo-at-login")],
                              env={**at.env, "QOO_REPO": at.fake}, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=5).returncode

    with subprocess.Popen(["sleep", "60"], start_new_session=True) as other:
        try:
            with open(at.run + "/qoo-host.pid", "w") as f:
                print(other.pid, file=f)
            login = console()
            good, said = at.do("host.sh", "stop")
            assert good and "not running" in said and other.poll() is None, said
            assert login == 0 and not os.path.exists(at.run + "/qoo-host.pid")
        finally:
            other.terminate()
    # Nothing of what it takes: it is said, and nothing is begun.
    at.says("no-docker")
    good, said = at.do("host.sh")
    assert not good and "Docker does not answer" in said and "Nothing was started" in said and not at.told("hw.log"), said
    os.unlink(at.fake + "/no-docker")
    for word in ("offf", "nope", "signin"):
        good, said = at.do("host.sh", QOO_HOST_SIGNIN=word)
        assert not good and word in said and not at.told("hw.log"), said
    # However one says yes, people sign in; also when it is started from inside
    # another qoo, whose socket is none of its business.
    good, said = at.do("host.sh", QOO_HOST_SIGNIN="yes")
    assert good and "NO SIGN-IN" not in said and "You are an admin" in said and at.left() == there, (said, at.left())
    assert console() == 2  # A real host still takes precedence at login.
    ran = at.told("run")
    assert f"-p 127.0.0.1:{at.port}:5900" in ran and "127.0.0.2:" not in ran and f"--network {net}" in ran, ran
    assert f"QOO_SOCKET={at.run}/qoo-wayland-7.sock" in ran and "/another/one" not in ran + at.told("qooctl.log"), ran
    # qoo is told where others can come in: by a name, if they find it by that.
    assert f" address http://127.0.0.2:{at.port + 180}/ signin macs-missing\n" in at.told("qooctl.log"), at.told("qooctl.log")
    published = len(at.told("qooctl.log"))
    # What is missing for a new one leaves the one there is alone.
    first, index = pid(), at.top + "/collaboration/door/page/index.html"

    def dead():
        """(A socket that nobody listens at any more.)"""
        with socket.socket(socket.AF_UNIX) as one:
            one.bind(at.run + "/ts")

    def otherwise(status):
        """(One that answers, and is of no use.)"""
        return lambda: os.rename(at.run + "/ts", at.run + "/away") or tailscale(at.run + "/ts", {}, status=status)
    back = lambda: os.rename(at.run + "/away", at.run + "/ts")
    script = at.top + "/collaboration/door/page/page.js"
    for what, undo, word in (
            (otherwise({}), back, "Tailscale does not answer"), (otherwise({"Self": {}}), back, "Tailscale does not answer"),
            (otherwise({"BackendState": "NeedsLogin", "Self": {"UserID": 7, "TailscaleIPs": []}}), back,
             "Tailscale is not connected"),
            (lambda: os.unlink(script), lambda: open(script, "w").close(), "not all of it: there is no "),
            (lambda: at.says("address"), lambda: at.says("address", "127.0.0.2"), "Tailscale has no address"),
            (lambda: os.rename(at.run + "/ts", at.run + "/away"), lambda: os.rename(at.run + "/away", at.run + "/ts"),
             "Tailscale does not run"),
            (lambda: os.rename(at.run + "/ts", at.run + "/away") or dead(), lambda: os.rename(at.run + "/away", at.run + "/ts"),
             "nobody could be let in: qoo-gate: Tailscale does not answer"),
            (lambda: at.says("address", "192.0.2.77"), lambda: at.says("address", "127.0.0.2"),
             "does not have the address 192.0.2.77"),
            (lambda: at.says("no-image"), lambda: os.unlink(at.fake + "/no-image"), "there is no image qoo-dev"),
            (lambda: at.says("old-image"), lambda: os.unlink(at.fake + "/old-image"), "from before this version"),
            (lambda: os.unlink(index), lambda: open(index, "w").close(), "qoo-door is not here"),
            (lambda: at.says("no-docker"), lambda: os.unlink(at.fake + "/no-docker"), "Docker")):
        what()
        good, said = at.do("host.sh")
        assert not good and word in said and "goes on as it was" in said, said
        assert pid() == first and at.left() == there, at.left()
        undo()
    # Nor does it end for ports that somebody else has: others than its own, or its own
    # after its viewer has stopped.
    for n in (0, 180):
        with socket.create_server(("127.0.0.1", at.port + 1 + n)):
            good, said = at.do("host.sh", QOO_HOST_PORT=str(at.port + 1))
        assert not good and f"port {at.port + 1 + n} of 127.0.0.1 cannot be had" in said, said
        assert "goes on as it was" in said and pid() == first and at.left() == there, (said, at.left())
    # Nor for one that it does not have itself, and the next one is to have: a VNC port on
    # the tailnet, or an address that this machine has there now.
    for address, more in (("127.0.0.2", {"QOO_HOST_SIGNIN": "off"}), ("127.0.0.3", {})):
        at.says("address", address)
        with socket.create_server((address, at.port + (0 if more else 180))):
            good, said = at.do("host.sh", **more)
        assert not good and f" of {address} cannot be had" in said and "goes on as it was" in said, said
        assert pid() == first and at.left() == there, (said, at.left())
    at.says("address", "127.0.0.2")
    at.says("stopped")
    with socket.create_server(("127.0.0.1", at.port)):
        good, said = at.do("host.sh")
    assert not good and "cannot be had" in said and pid() == first and at.left() == there, (said, at.left())
    assert " address " not in at.told("qooctl.log")[published:]
    # What it still has itself is no other program's: the gate goes on without its viewer.
    os.unlink(f"{at.fake}/containers/{name}")
    good, said = at.do("host.sh")
    assert good and pid() != first and at.left() == there, (said, at.left())
    first = pid()
    os.unlink(at.fake + "/stopped")
    # Started again, it is another one, at the same ports.
    for magic, called in ((False, "127.0.0.2"), (True, "here.tail.example")):
        at.says("status", json.dumps({"Self": {"DNSName": "here.tail.example."}, "CurrentTailnet": {"MagicDNSEnabled": magic}}))
        first = pid()
        before = len(at.told("qooctl.log"))
        good, said = at.do("host.sh")
        assert good and pid() != first and at.left() == there, (said, at.left())
        updates = at.told("qooctl.log")[before:]
        urls = [line.split(" address ")[1] for line in updates.splitlines() if " address http" in line]
        assert urls == [f"http://{called}:{at.port + 180}/ signin macs-missing"], updates
        assert "--name here.tail.example --name here " in at.told("run")
    os.unlink(at.fake + "/status")
    # A screen at another port changes nothing about that; and once it has ended, nobody can come there.
    here = f"http://here.tail.example:{at.port + 180}/\n"
    assert at.told("said") == here
    assert at.do("host.sh", "stop")[0]
    assert at.told("said") == "none\n", at.told("qooctl.log")
    assert at.told("qooctl.log").splitlines()[-1].endswith(" quit now")
    wait_for(lambda: at.left() == nothing, "all of it to end")
    # Without a sign-in, that is what it says.
    good, said = at.do("host.sh", QOO_HOST_SIGNIN="off")
    assert good and "NO SIGN-IN" in said and f"-p 127.0.0.2:{at.port}:5900" in at.told("run"), said
    at.do("host.sh", "stop")
    # A port that somebody has.
    for n in (0, 180):
        with socket.create_server(("127.0.0.1", at.port + n)):
            good, said = at.do("host.sh")
        assert not good and f"port {at.port + n} of 127.0.0.1 cannot be had" in said and at.left() == nothing, (said, at.left())
    # It takes too long: then it does not come after all, with nobody to stop it.
    at.says("slow", "2.5")
    good, said = at.do("host.sh", QOO_HOST_WAIT="1")
    assert not good and "failed to start" in said and at.left() == nothing, (said, at.left())
    time.sleep(2.6)
    assert at.left() == nothing and not os.path.exists(at.run + "/up"), at.left()
    at.says("slow", "0")
    # One that says it runs, and does not answer, is not there; and one that does not
    # when it is to end is ended.
    at.says("hangs")
    began = time.monotonic()
    good, said = at.do("host.sh", QOO_HOST_WAIT="6")
    assert not good and "failed to start on this machine:" in said and at.left() == nothing, (said, at.left())
    assert time.monotonic() - began < 25  # (by the clock, and not six times as long as it takes to ask)
    os.unlink(at.fake + "/hangs")
    assert at.do("host.sh")[0]
    at.says("hangs")
    good, said = at.do("host.sh", QOO_HOST_WAIT="1")
    assert not good and "(the one that ran before is stopped):" in said and at.left() == nothing, (said, at.left())
    os.unlink(at.fake + "/hangs")
    # The viewer does not start: qoo runs, how to go on is said, the rest is gone.
    at.says("no-run")
    good, said = at.do("host.sh")
    assert not good and "nobody can come to it" in said and at.left() == ([], [], [], ["hw.sh"]), (said, at.left())
    os.unlink(at.fake + "/no-run")
    at.says("no-gate")
    good, said = at.do("host.sh")
    assert not good and "nobody can be let in any more" in said and at.left() == ([], [], [], ["hw.sh"]), (said, at.left())
    os.unlink(at.fake + "/no-gate")
    # A screen that is made to be shared, and shared again as it is, and otherwise.
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": "", "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    share = lambda *words: at.do("qoo-share", "--port", str(at.port), *words, **display)
    removed = lambda: at.told("qooctl.log").count("output-remove HEADLESS-9")
    before = removed()
    good, said = share("--door", "--tailnet")
    assert good and "added virtual screen HEADLESS-9" in said and at.left() == there, (said, at.left())
    good, said = share("--door", "--tailnet", "HEADLESS-9")
    assert good and removed() == before and at.left() == there, (said, at.left())
    good, said = share("--door", "--tailnet", "HEADLESS-1")
    assert good and removed() == before + 1 and at.left() == there, (said, at.left())
    assert at.told("said").endswith(f":{at.port + 180}/\n")
    good, said = share("HEADLESS-1")
    assert at.told("said") == "none\n"
    assert good and removed() == before + 1 and at.left() == ([name], [net], [], ["hw.sh"]), (said, at.left())
    assert at.do("qoo-share", "stop", **display)[0] and at.left() == ([], [], [], ["hw.sh"]), at.left()
    # Its viewer has ended by itself: the screen that was made for it still goes, with the
    # last of it or for the next one. But not one of that name of a later qoo.
    ended = lambda: os.unlink(f"{at.fake}/containers/{name}")
    notes = lambda: [n for n in os.listdir(at.run) if n.endswith(".screen")]
    assert share()[0] and notes() == [name + ".screen"] and removed() == before + 1
    ended()
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 2 and not notes()
    assert share()[0]
    ended()
    assert share("HEADLESS-1")[0] and removed() == before + 3 and not notes()
    assert share()[0]
    at.says("no-run")
    good, said = share("HEADLESS-9")  # (it was there before this one, and stays)
    assert not good and removed() == before + 3 and notes() == [name + ".screen"], said
    good, said = share()
    assert not good and removed() == before + 5 and not notes(), said  # (that one, and the new one)
    os.unlink(at.fake + "/no-run")
    assert share()[0]
    # Also if it comes to nothing before there is a viewer; and if qoo does not say
    # whether it is gone.
    with socket.socket() as other:
        other.bind(("127.0.0.1", at.port))
        good, said = share("HEADLESS-9")
        assert not good and "cannot be had" in said and notes() == [name + ".screen"], said
    assert removed() == before + 5
    at.says("not-now")
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 6 and notes()
    os.unlink(at.fake + "/not-now")
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 7 and not notes()
    before += 2
    # It is not to be taken away just now: it is known until it is, whatever comes to nothing.
    screens, noted = lambda: sorted(os.listdir(at.fake + "/screens")), lambda: sorted(
        line.split()[0] for n in notes() for line in open(f"{at.run}/{n}"))
    assert share()[0] and screens() == noted() == ["HEADLESS-9"]
    at.says("stays")
    assert share()[0] and screens() == noted() == ["HEADLESS-8", "HEADLESS-9"]
    at.says("no-run")
    assert not share()[0] and screens() == noted() == ["HEADLESS-7", "HEADLESS-8", "HEADLESS-9"]
    os.unlink(at.fake + "/stays")
    assert not share("HEADLESS-8")[0] and screens() == noted() == ["HEADLESS-8"]
    os.unlink(at.fake + "/no-run")
    assert share("HEADLESS-8")[0] and screens() == noted() == ["HEADLESS-8"]
    assert at.do("qoo-share", "stop", **display)[0] and screens() == noted() == []
    before = removed() - 5
    assert share()[0]
    os.replace(at.run + "/qoo-wayland-7.sock", at.run + "/away")
    open(at.run + "/qoo-wayland-7.sock", "w").close()
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 5 and not notes()
    assert at.do("host.sh", "stop")[0] and at.left() == nothing, at.left()
    good, said = at.do("qoo-share", "--help", WAYLAND_DISPLAY="")
    assert good and "qoo-share stop" in said and "set -e" not in said and "WAYLAND" not in said, said


def by_the_gate(at, query, port, **who):
    """A browser as qoo-gate passes it on to the door, which says first who that is."""
    line = socket.socket(socket.AF_UNIX)
    line.settimeout(10)
    line.connect(at + "/door")
    line.sendall(json.dumps({"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True, **who}).encode() + b"\n")
    return Browser(port, query, line=line)


def test_sharing_without_docker(s):
    """On a machine without Docker the same programs run as they are installed there:
    somebody who signs in comes to the screen with a cursor of their own, nobody comes
    by the tailnet without that, and a stop leaves nothing."""
    assert not shutil.which("docker")
    tools = os.path.join(s.dir, "tools")
    os.mkdir(tools)
    with open(tools + "/tailscale", "w") as f:
        f.write('#!/bin/sh\n[ "$1" = ip ] && echo 127.0.0.2 || echo "{}"\n')
    os.chmod(tools + "/tailscale", 0o755)
    asked = os.path.join(s.dir, "tailscaled")
    tailscale(asked, {})
    port = next(p for p in range(25000, 26000, 7) if all(Serving.free(p + n) for n in (0, 180)))
    env = {**s.env, "PATH": f"{tools}:{ROOT}/tools:{os.environ['PATH']}", "QOO_TAILSCALED": asked}
    name = f"qoo-share-wayland-0-{port}"
    viewer, gate = f"{s.runtime}/{name}.viewer", f"{s.runtime}/qoo-gate-wayland-0-{port}"

    def share(*words, **more):
        done = subprocess.run(["sh", os.path.join(ROOT, "scripts", "qoo-share"), *words], env={**env, **more},
                              capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
        return done.returncode == 0, done.stdout + done.stderr

    def group(leader):
        """What is left of it. (Nobody waits for what has ended in this container.)"""
        found = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):
                state, _, its = read(f"/proc/{pid}/stat").rpartition(")")[2].split()[:3]
                if int(its) == leader and state != "Z":
                    found.append(int(pid))
        return found
    leads = lambda: int(read(viewer))
    notes = lambda: [n for n in os.listdir(s.runtime) if n.startswith((name, "qoo-gate-"))]
    port_is = ("--port", str(port))
    # Passwordless is for this machine alone.
    for words in (("--tailnet",), ("--door", "--tailnet", "--no-signin")):
        good, said = share(*port_is, *words, "HEADLESS-1")
        assert not good and "who does not sign in" in said and not notes(), said
    # What is not installed is said, with how to get it.
    few = os.path.join(s.dir, "few")
    os.mkdir(few)
    for tool in ("sh", "sed", "id", "stat", "dirname", "readlink", "rm", "flock", "python3", "cat", "awk", "tr", "tail"):
        os.symlink(shutil.which(tool), f"{few}/{tool}")
    good, said = share(*port_is, "--door", "--tailnet", "HEADLESS-1", PATH=few)
    assert not good and "wayvnc is not installed" in said and "apt install" in said and not notes(), said
    # With a sign-in there is the gate, the door behind it, and no VNC port for anybody.
    good, said = share(*port_is, "--door", "--tailnet", "HEADLESS-1")
    assert good and f"http://127.0.0.2:{port + 180}/" in said and "VNC" not in said, said
    assert Serving.free(port) and not Serving.free(port + 180)
    assert s.cmd("address")["address"] == f"http://127.0.0.2:{port + 180}/" and os.path.exists(gate + "/door.log")
    term = s.terminal(1, os.path.join(s.dir, "typed"))
    # (Whoever is at this machine has the first mouse.)
    here = Wire(os.path.join(s.runtime, "wayland-0"))
    here.mouse()
    here.move(77, 88)
    at = lambda one: (round(s.cursors()[one]["x"]), round(s.cursors()[one]["y"]))
    wait_for(lambda: at(1) == (77, 88), "the first mouse")
    before = s.cursors()
    browser = by_the_gate(gate, "screen=main", port)
    sam = browser.viewer()
    window = s.windows()[term["id"]]["content"]
    x, y = window["x"] + 30, window["y"] + 30
    sam.pointer(x, y)
    theirs = wait_for(lambda: set(s.cursors()) - set(before), "a cursor of their own").pop()
    wait_for(lambda: all(abs(a - b) <= 1 for a, b in zip(at(theirs), (x, y))), "it to follow them")
    sam.click(x, y)
    wait_for(lambda: s.cursors()[theirs]["focus"] == term["id"], "them to be in the window")
    sam.type("hello from afar\n")
    expect_file(os.path.join(s.dir, "typed"), "hello from afar\n")
    assert at(1) == (77, 88) and len(s.cursors()) == len(before) + 1
    # Shared again, it is another one, and whoever was there is told.
    first = leads()
    assert share(*port_is, "--door", "--tailnet", "HEADLESS-1")[0] and leads() != first and not group(first)
    browser.close()
    # A stop ends it for whoever is there, and nothing is left, not even the address.
    browser, first = by_the_gate(gate, "screen=main", port), leads()
    browser.viewer()
    good, said = share("stop")
    assert good and not group(first) and not notes() and not s.cmd("address").get("address"), (said, notes())
    with contextlib.suppress(ConnectionError):
        browser.reason()
    assert Serving.free(port + 180)
    # It ended by itself (with the gate), or was killed: the next one starts all the same.
    assert share(*port_is, "--door", "--tailnet", "HEADLESS-1")[0]
    first = leads()
    os.unlink(gate + "/on")
    wait_for(lambda: not group(first), "the door to go with its gate")
    assert share(*port_is, "--door", "--tailnet", "HEADLESS-1")[0]
    first = leads()
    os.killpg(first, signal.SIGKILL)
    assert share(*port_is, "--door", "--tailnet", "HEADLESS-1")[0] and leads() != first
    # One of them is killed while somebody is there: the rest goes with it, or with a stop.
    runs = lambda: subprocess.run(["sh", os.path.join(ROOT, "scripts", "qoo-share"), "--runs", str(port)], env=env).returncode
    for which in ("the door", "the one that leads them"):
        assert share(*port_is, "--door", "--tailnet", "HEADLESS-1")[0] and runs() == 0
        first = leads()
        browser = by_the_gate(gate, "screen=main", port)
        browser.viewer()
        lines = {pid: read(f"/proc/{pid}/cmdline") for pid in group(first)}
        assert any("wayvnc" in line for line in lines.values()), lines
        os.kill(next(pid for pid, line in lines.items() if line.startswith("python3")) if which == "the door" else first, signal.SIGKILL)
        if which == "the door":
            wait_for(lambda: not group(first), "what it had started to go with it")
            assert runs() == 3
        assert share("stop")[0] and not group(first) and not notes(), (which, group(first))
        with contextlib.suppress(ConnectionError):
            browser.reason()
    assert share(*port_is, "--door", "--tailnet", "HEADLESS-1")[0]
    os.kill(int(read(gate + "/pid")), signal.SIGKILL)
    assert runs() == 3
    # Its number is another program's by now: that one is left alone.
    assert share("stop")[0]
    with subprocess.Popen(["sleep", "60"], start_new_session=True) as other:
        with open(viewer, "w") as f:
            print(other.pid, file=f)
        good, said = share("stop")
        assert good and other.poll() is None and not notes(), said
        other.terminate()
    # Without people: VNC and a page with it, from here only; also a screen of its own.
    good, said = share(*port_is)
    assert good and f"localhost:{port}" in said and "HEADLESS-2" in s.outputs(), said
    plain = Vnc(port)
    assert (plain.width, plain.height) == (1920, 1080)
    with urllib.request.urlopen(f"http://127.0.0.1:{port + 180}/vnc.html", timeout=5) as page:
        assert b"noVNC" in page.read()
    first = leads()
    assert share("stop")[0] and not group(first) and not notes() and "HEADLESS-2" not in s.outputs()
    good, said = share(*port_is, "--door", "HEADLESS-1")
    assert good and not Serving.free(port), said
    with urllib.request.urlopen(f"http://127.0.0.1:{port + 180}/", timeout=5) as page:
        assert b"page.js" in page.read()
    first = leads()
    assert not any("wayvnc" in read(f"/proc/{pid}/cmdline") for pid in group(first)), "a server for nobody"
    plain = Vnc(port)
    plain.frame()
    assert any("wayvnc" in read(f"/proc/{pid}/cmdline") for pid in group(first))
    # A screen that is not there.
    for how in (), ("--door",):
        good, said = share(*port_is, *how, "HEADLESS-7")
        assert not good and "did not start" in said and not notes(), (how, said)
    s.alive()


class Joined(Session):
    """A qoo that people can join by a browser from its start on, without Docker."""
    def __init__(self, s, name):
        tools, asked = os.path.join(s.dir, "tools"), os.path.join(s.dir, "tailscaled")
        os.mkdir(tools)
        with open(tools + "/tailscale", "w") as f:
            f.write('#!/bin/sh\n[ "$1" = ip ] && echo 127.0.0.2 || echo "{}"\n')
        os.chmod(tools + "/tailscale", 0o755)
        tailscale(asked, {})
        self.port = next(p for p in range(26000, 27000, 7) if all(Serving.free(p + n) for n in (0, 180)))
        Session.__init__(self, name, settings="joining = on\n", env={
            "PATH": f"{tools}:{ROOT}/scripts:{ROOT}/tools:{os.environ['PATH']}", "QOO_TAILSCALED": asked,
            "QOO_REPO": ROOT, "QOO_AT_LOGIN_PORT": str(self.port)})
        self.gate = f"{self.runtime}/qoo-gate-wayland-0-{self.port}"
        self.url = f"http://127.0.0.2:{self.port + 180}/"
        wait_for(lambda: self.cmd("address").get("address") == self.url, "people to be able to join", 20)

    def programs(self):
        """What is at work for it."""
        found = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):
                if self.runtime in read(f"/proc/{pid}/environ") and "State:\tZ" not in read(f"/proc/{pid}/status"):
                    found.append((int(pid), read(f"/proc/{pid}/cmdline").replace("\0", " ")))
        return found

    def close(self):
        # (It shares for as long as it runs, and a moment longer.)
        with contextlib.suppress(Exception):
            self.cmd("set", "joining", "off")
            wait_for(lambda: not os.path.exists(self.gate), "the end of sharing")
        Session.close(self)


def test_a_qoo_within_a_qoo_is_not_joined(s):
    """It is started in a terminal of one that people can join, with the same settings."""
    q = Joined(s, "outer")
    inner = None
    try:
        env = {name: value for name, value in q.env.items() if name not in ("XDG_RUNTIME_DIR", "WAYLAND_DISPLAY")}
        assert env["QOO_SOCKET"] and "joining = on" in read(env["QOO_SETTINGS"])
        inner = Session("inner", env=env)
        time.sleep(2)
        assert not inner.cmd("address")["address"] and "why" not in inner.cmd("address"), inner.cmd("address")
        assert not [n for n in os.listdir(inner.runtime) if n.startswith("qoo-share")]
        assert q.cmd("address")["address"] == q.url
    finally:
        if inner:
            inner.close()
        q.close()


def test_off_means_that_nobody_can_come_in(s):
    """Also by what somebody has begun by hand, at another port; and Settings say so."""
    q = Joined(s, "off")
    try:
        other = next(p for p in range(27000, 28000, 7) if all(Serving.free(p + n) for n in (0, 180)))
        done = subprocess.run(["sh", ROOT + "/scripts/qoo-share", "--port", str(other), "HEADLESS-1"], env=q.env,
                              capture_output=True, text=True, timeout=40)
        assert done.returncode == 0 and not Serving.free(other), done.stderr
        q.cmd("sheet", 1, "settings", "qooers")
        assert any("Turning it off ends sharing for everyone here." in row["label"] for row in sheet(q)["rows"]), sheet(q)
        q.cmd("set", "joining", "off")
        wait_for(lambda: Serving.free(other) and Serving.free(other + 180) and not os.path.exists(q.gate), "the end of both", 20)
        wait_for(lambda: not q.cmd("address")["address"], "no address")
    finally:
        q.close()


def test_a_killed_qoo_is_shared_no_more(s):
    """Nobody can tidy up after itself when it is killed. What it had started sees to that."""
    q = Joined(s, "killed")
    try:
        assert os.path.exists(q.gate) and any("qoo-gate" in line for _, line in q.programs()), q.programs()
        q.proc.kill()
        q.proc.wait(5)
        with contextlib.suppress(AssertionError):
            wait_for(lambda: not q.programs(), "the end of what it had started", 15)
        assert not q.programs() and not os.path.exists(q.gate) and Serving.free(q.port + 180), q.programs()
    finally:
        for pid, _ in q.programs():
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        Session.close(q)


def test_sharing_by_what_came_with_it(s):
    """An installed one has nothing to do with a checkout that lies around at home."""
    tried = os.path.join(s.dir, "tried")
    places = {"installed": f"{s.dir}/opt/qoo/bin", "checkout": f"{s.dir}/Code/qoo/scripts"}
    for name, place in places.items():
        os.makedirs(place)
        with open(place + "/qoo-share", "w") as f:
            f.write(f"echo {name} >> {tried}\nexit 1\n")
    open(places["checkout"] + "/hw.sh", "w").close()
    shutil.copy(os.path.join(ROOT, "scripts", "qoo-at-login"), places["installed"])
    os.mkdir(os.path.join(s.dir, "tools"))
    with open(s.dir + "/tools/tailscale", "w") as f:
        f.write("#!/bin/sh\necho 127.0.0.2\n")
    os.chmod(s.dir + "/tools/tailscale", 0o755)
    for more, which in (({}, "installed"), ({"QOO_REPO": f"{s.dir}/Code/qoo"}, "checkout")):
        env = {**s.env, **more, "PATH": f"{s.dir}/tools:{ROOT}/tools:{os.environ['PATH']}"}
        share = subprocess.Popen(["bash", places["installed"] + "/qoo-at-login", "share"], env=env, stdout=s.log, stderr=s.log)
        try:
            wait_for(lambda: os.path.exists(tried), "it to try")
            assert set(read(tried).split()) == {which}, read(tried)
        finally:
            share.terminate()
            share.wait(10)
        os.unlink(tried)


def test_a_log_with_little_room(s):
    """However little it may be, what is kept has room: it is not cut again and again."""
    from run import OUT
    path = os.path.join(OUT, f"{s.name}.log")
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 90000; echo; echo that is one")
    wait_for(lambda: "that is one" in read(path), "it to be said")
    time.sleep(0.4)
    assert os.path.getsize(path) > 90000 and "is left out" not in read(path)
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 90000; echo; echo that is two")
    wait_for(lambda: "that is two" in read(path) and "is left out" in read(path), "it to be cut")
    size = os.path.getsize(path)
    time.sleep(0.5)
    assert os.path.getsize(path) >= size > 60000 and read(path).count("is left out") == 1


test_a_log_with_little_room.env = {"QOO_LOG_MOST": "1000", "QOO_LOG_MS": "100"}


def test_a_log_that_grows(s):
    """What the programs say goes into qoo's log, which is in memory. If that gets to be
    too much, there is its beginning and its end; and whoever writes there goes on."""
    from run import OUT
    path = os.path.join(OUT, f"{s.name}.log")
    said = lambda: read(path)
    s.cmd("spawn", 1, text="n=0; while sleep 0.05; do n=$((n+1)); echo tick $n.; done")
    wait_for(lambda: "tick 3." in said(), "it to say something")
    begin = said()[:200]
    done = os.path.join(s.dir, "written")
    s.cmd("spawn", 1, text=f"yes 'all is as it was' | head -c 6000000 && touch {done}")
    # It may have been cut once while the program was still writing.
    wait_for(lambda: os.path.exists(done) and "is left out" in said() and os.path.getsize(path) < 100000,
             "the program to finish and the log to be cut")
    s.cmd("spawn", 1, text="echo that is all")  # (what is said just while it is cut may be lost)
    text = wait_for(lambda: "that is all" in said() and said(), "what is said after that")
    assert text.startswith(begin) and "qoo running: WAYLAND_DISPLAY=wayland-0" in text and "\0" not in text
    assert text.count("is left out") == 1 and text.index("is left out") < text.index("that is all"), text[-300:]
    last = int(re.findall(r"tick (\d+)\.", text)[-1])
    wait_for(lambda: f"tick {last + 5}." in said(), "the other to go on")
    size = os.path.getsize(path)
    time.sleep(0.6)  # (it is not cut again for nothing)
    assert os.path.getsize(path) > size and said().count("is left out") == 1
    s.alive()


test_a_log_that_grows.env = {"QOO_LOG_MOST": "200000", "QOO_LOG_MS": "150"}
