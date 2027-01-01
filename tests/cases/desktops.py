"""Desktops, displays, the overview and swiping."""
import json
import os
import re
import subprocess
import time

from support import (
    qooctl, wait_for, read, expect_file, answer, panel_item, sheet, sheet_row, person, pick, reset,
    click_row, right_click, desktop_names, desktops, desktops_of, near, shot_pixel, shot_image, overview,
    settled, middle, look, lend, screen_name, Told, level, mine_rows, Own, where,
)


def test_last_ordinary_desktop(s):
    """A full-screen window is no substitute for the last ordinary desktop."""
    out = screen_name(s)
    while len(desktop_names(s)) > 1:
        s.cmd("desktop-remove", out, 2)
    w = s.spawn_window(1, "foot sleep 60")["id"]
    s.cmd("fullscreen", w, "on")
    assert s.windows()[w]["desktop"] == 2
    s.cmd("desktop", 1, 1)
    s.cmd("sheet", 1, "desktop", out, 1)
    assert not sheet_row(s, "remove")["enabled"]
    s.cmd("sheet", 1, "settings", "desktops")
    assert "tail" not in sheet_row(s, f"desk-{out}-1")
    assert not s.q.cmd("desktop-remove", out, 1)["ok"]
    s.cmd("sheet", 1, "desktop", out, 2)
    assert sheet_row(s, "remove")["enabled"]
    click_row(s, "remove")
    wait_for(lambda: len(desktop_names(s)) == 1, "leaving full screen")
    assert s.windows()[w]["desktop"] == 1


def test_desktop_directions(s):
    """In My view, point to previews and Apps. The overview and map belong at Main."""
    alex = Own(s, "Alex", "390x844")
    s.cmd("person", alex.who, "admin", "on")
    kim = Own(s, "Kim", "1366x768")
    s.cmd("person", kim.who, "admin", "on")
    for cursor in (1, alex.cursor, kim.cursor):
        s.cmd("sheet", cursor, "settings", "desktops")
        text = " ".join(row["label"] for row in sheet(s, cursor)["rows"])
        assert "Alt+0" in text
        assert ("Alt+Ctrl+Up" in text) == (cursor == 1)
        assert ("Map on the main screen" in text and "Apps" in text) == (cursor != 1)
        assert ("preview" in text) == (cursor == kim.cursor)
        assert ("Tap the current desktop" in text) == (cursor == alex.cursor)


def test_virtual_screens_at_startup(s):
    """The wildcard applies to both additional screens as well as the first one."""
    outputs = sorted(s.outputs().values(), key=lambda out: out["x"])
    assert all(out["virtual"] for out in outputs)
    assert sorted((out["width"], out["height"], out["scale"]) for out in outputs) == [
        (640, 360, 2), (800, 450, 2), (960, 540, 2)], outputs
    assert outputs[0]["x"] == 0
    assert all(a["x"] + a["width"] == b["x"] for a, b in zip(outputs, outputs[1:])), outputs


test_virtual_screens_at_startup.config = "virtual_screens = 1280x720 1920x1080\noutput * scale 2\n"
test_virtual_screens_at_startup.env = {"QOO_VIRTUAL_SCREENS": None}


def test_two_screens(s):
    """Two screens: each cursor's things appear on the screen it is on, the
    lock covers both, and switching one off strands nothing."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    outs = s.outputs()
    assert sorted(outs) == ["HEADLESS-1", "HEADLESS-2"], outs
    L, R = sorted(outs, key=lambda name: outs[name]["x"])  # by position
    left, right = outs[L], outs[R]
    assert (left["x"], right["x"], right["width"]) == (0, 1600, 1600), outs
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 2400, 400)
    win_a = s.terminal(1, a)
    win_b = s.terminal(two, b)
    assert s.windows()[win_a["id"]]["x"] < 1600 <= s.windows()[win_b["id"]]["x"]
    time.sleep(0.5)

    # Maximize fills the screen the window is on.
    s.cmd("tile", win_b["id"], "max")
    box = wait_for(lambda: (w := s.windows()[win_b["id"]])["width"] == 1600 and w, "maximize")
    assert (box["x"], box["y"]) == (1600, 34), box
    s.cmd("tile", win_b["id"], "none")

    # A notification shows on its cursor's screen.
    mine = s.cmd("notify", 1, text="left")["id"]
    theirs = s.cmd("notify", two, text="right")["id"]
    notes = {n["id"]: n for n in s.notifications()}
    assert notes[mine]["output"] == L and notes[mine]["x"] < 1600, notes
    assert notes[theirs]["output"] == R and notes[theirs]["x"] > 1600, notes

    # The lock covers both screens.
    s.cmd("lock")
    from PIL import Image
    with Image.open(s.screenshot("locked")) as image:
        assert image.size == (3200, 900), image.size
        pixels = image.convert("RGB")
        for x in (60, 1500, 1700, 3100):
            r, g, blue = pixels.getpixel((x, 850))
            assert max(r, g, blue) < 40, (x, (r, g, blue))  # dark everywhere
    s.type(two, "pw\n")
    assert s.cmd("locked")["locked"] is False

    # Switch the right-hand screen off: its window and cursor come over,
    # and its notification moves to the screen that is left.
    s.cmd("output", R, "off")
    outs = s.outputs()
    assert outs[R]["enabled"] is False and outs[L]["enabled"], outs
    box = wait_for(lambda: (w := s.windows()[win_b["id"]])["x"] < 1600 - 60 and w,
                   "the stranded window to come back")
    assert s.cursors()[two]["x"] < 1600, s.cursors()
    notes = {n["id"]: n for n in s.notifications()}
    assert notes[theirs]["output"] == L and notes[theirs]["visible"], notes
    assert s.q.cmd("output", L, "off")["ok"] is False  # the last one stays on
    s.type(two, "still here\n")
    expect_file(b, "still here\n")
    with Image.open(s.screenshot("one-off")) as image:
        assert image.size == (1600, 900), image.size

    # And on again, to the left this time.
    s.cmd("output", R, "on", "pos", "-1600", "0")
    outs = s.outputs()
    assert outs[R]["enabled"] and outs[R]["x"] == -1600, outs
    with Image.open(s.screenshot("both-again")) as image:
        assert image.size == (3200, 900), image.size
    s.cmd("move", 1, -800, 450)
    assert s.cursors()[1]["x"] == -800
    s.type(1, "one\n")
    expect_file(a, "one\n")
    s.alive()


test_two_screens.env = {"WLR_HEADLESS_OUTPUTS": "2", "QOO_LOCK_PASSWORD": "pw"}


def files_equal(a, b, below=40):
    """Are two screenshots the same picture, under the panel (whose clock ticks)?"""
    from PIL import Image, ImageChops
    with Image.open(a) as one, Image.open(b) as two:
        box = (0, below, one.width, one.height)
        return ImageChops.difference(one.convert("RGB").crop(box),
                                     two.convert("RGB").crop(box)).getbbox() is None


def test_a_program_works_out_of_sight(s):
    """A program with a cursor of its own works on a desktop nobody is
    looking at, in a real app: menus open where its pointer is, its pointer
    stays its own, a full-screen window takes it along and not the screen, a
    screen that changes is followed, another screen's desktops are its to
    use as well, and when the loan ends its windows are where they were."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    a = os.path.join(s.dir, "a.txt")
    s.cmd("move", 1, 400, 300)
    mine = s.terminal(1, a)["id"]
    time.sleep(0.3)

    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code

    def window(which):
        return [w for w in agent.cmd("windows")["windows"] if w["id"] == which][0]

    assert agent.cmd("desktop", cid, 2)["ok"]
    assert desktops_of(s, "background") == [2] and desktops_of(s, "current") == 1
    assert agent.cmd("move", cid, 700, 450)["ok"]
    seen = s.screenshot("before")
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="dbus-run-session -- mousepad")["ok"]
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    time.sleep(1.0)
    assert s.windows()[editor]["desktop"] == 2 and not s.windows()[editor]["visible"]
    assert window(editor)["visible"] and desktops_of(s, "current") == 1
    assert agent.cmd("type", cid, text="typed out of sight")["ok"]
    time.sleep(0.5)
    # The app hides its pointer while it is typed into. This one stays: it
    # is the only sign of where the program is.
    me = agent.cmd("me")["cursor"]
    assert me["shape"] not in ("app", None) and me["focus"] == editor, me
    content = window(editor)["content"]
    typed = shot_image(agent.cmd("shot", "window", editor))
    # A menu of the app's opens under its pointer, in its picture.
    assert agent.cmd("click", cid, content["x"] + 25, content["y"] + 14)["ok"]
    time.sleep(0.6)
    opened = shot_image(agent.cmd("shot", "cursor", cid))
    assert agent.cmd("key", cid, "Escape")["ok"]
    time.sleep(0.4)
    closed = shot_image(agent.cmd("shot", "cursor", cid))
    under = (content["x"] + 5, content["y"] + 35, content["x"] + 150, content["y"] + 220)
    assert ImageChops.difference(opened.crop(under), closed.crop(under)).getbbox(), "no menu"
    assert typed.size == (window(editor)["width"], window(editor)["height"])
    # While I typed where I am, and saw none of it.
    assert files_equal(seen, s.screenshot("after"))
    s.type(1, "mine\n")
    expect_file(a, "mine\n")
    assert s.cursors()[1]["focus"] == mine

    # Stopped, it is stopped there too; let go on, it goes on. A refusal
    # says whether anything had been done: nothing, for one made at the
    # outset; something, for a drag stopped half way.
    box = window(editor)
    agent.file.write(f"drag {cid} {box['x'] + 300} {box['y'] + 12} {box['x'] + 400} {box['y'] + 62}\n".encode())
    agent.file.flush()
    time.sleep(0.05)
    s.cmd("share-pause", share["id"], "on")
    reply = json.loads(agent.file.readline())
    assert refused(reply, "paused") and reply["dispatched"] is True, reply
    reply = agent.cmd("type", cid, text="no")
    assert refused(reply, "paused") and reply["dispatched"] is False, reply
    s.cmd("share-pause", share["id"], "off")
    assert agent.cmd("type", cid, text=" and on")["ok"]

    # Full screen: the window gets a desktop to itself and its cursor goes
    # with it. Mine stays where it is.
    assert agent.cmd("fullscreen", editor, "on")["ok"]
    wait_for(lambda: (window(editor)["width"], window(editor)["height"]) == (1600, 900), "full screen")
    screen = [d for d in s.cmd("desktops")["screens"] if d["output"] == out][0]
    assert screen["current"] == 1 and screen["made_for"] == [0, 0, editor, 0, 0], screen
    assert screen["background"] == [3] and s.cursors()[cid]["desktop"] == 3, screen
    assert agent.cmd("panel")["items"] == []  # (covered, as it would be on the screen)
    full = agent.cmd("shot", "cursor", cid)
    assert full["width"] == 1600 and shot_pixel(full, 800, 5) != s.pixel("panel", 800, 5)
    assert agent.cmd("type", cid, text=" in full")["ok"]
    assert agent.cmd("fullscreen", editor, "off")["ok"]
    wait_for(lambda: window(editor)["width"] < 1600, "a window again")
    screen = [d for d in s.cmd("desktops")["screens"] if d["output"] == out][0]
    assert screen["current"] == 1 and screen["made_for"] == [0, 0, 0, 0], screen
    assert screen["background"] == [2] and s.cursors()[cid]["desktop"] == 2, screen
    assert s.cursors()[cid]["focus"] == editor and agent.cmd("panel")["items"]

    # The screen changes: the desktop out of sight is still as big as it.
    s.cmd("output", out, "mode", "1280x720")
    small = agent.cmd("shot", "cursor", cid)
    assert (small["width"], small["height"]) == (1280, 720), small
    s.cmd("output", out, "scale", 2)
    dense = agent.cmd("shot", "cursor", cid)
    assert (dense["width"], dense["height"], dense["scale"]) == (1280, 720, 2), dense
    s.cmd("output", out, "mode", "1600x900", "scale", 1)
    assert agent.cmd("shot", "cursor", cid)["width"] == 1600

    # Another screen: its desktops are its to go about in the same way, and
    # mine there are not turned.
    other = s.cmd("output-add", "1280x720")["name"]  # to the right, from x=1600
    assert other == "HEADLESS-2"  # (what is kept out of sight does not use up names)
    assert agent.cmd("desktop", cid, 1)["ok"] and s.cursors()[cid]["here"]
    assert agent.cmd("move", cid, 1600 + 300, 300)["ok"]
    assert s.cursors()[cid]["output"] == other
    assert agent.cmd("desktop", cid, 3)["ok"]
    assert desktops_of(s, "background", other) == [3] and desktops_of(s, "current", other) == 1
    b = os.path.join(s.dir, "b.txt")
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {b}'")["ok"]
    term = wait_for(lambda: set(s.windows()) - before, "its terminal").pop()
    time.sleep(0.4)
    assert (s.windows()[term]["output"], s.windows()[term]["desktop"]) == (other, 3)
    assert agent.cmd("type", cid, text="over here\n")["ok"]
    expect_file(b, "over here\n")
    there = agent.cmd("shot", "cursor", cid)
    assert (there["output"], there["x"], there["width"]) == (other, 1600, 1280), there
    assert agent.cmd("move", cid, 100, 100)["ok"]  # (out of sight it stays on its screen)
    assert s.cursors()[cid]["output"] == other and s.cursors()[cid]["x"] == 1600
    # That screen goes: so does the loan's place on it; the window moves to
    # the screen that is left, and the program is there, on what it shows.
    s.cmd("output-remove", other)
    assert desktops_of(s, "background") == [] and s.cursors()[cid]["here"]
    assert s.windows()[term]["output"] == out

    # The loan ends while it is out of sight: what it opened is still there.
    assert agent.cmd("focus", cid, editor)["ok"]
    assert desktops_of(s, "background") == [2]
    s.cmd("unshare", share["id"])
    assert desktops_of(s, "background") == [] and cid not in s.cursors()
    assert s.windows()[editor]["desktop"] == 2 and not s.windows()[editor]["visible"]
    s.cmd("key", 1, "ctrl+alt+2")
    assert s.windows()[editor]["visible"]
    s.cmd("focus", 1, editor)
    s.type(1, ", then by me")
    time.sleep(0.3)
    s.screenshot("mine-now")
    s.alive()


def test_desktops(s):
    """A screen has several desktops. Putting one away takes its windows out
    of reach; every cursor gets its own window back when it returns. A cursor
    is on one desktop: when another turns the screen away it stays behind,
    out of sight, until it uses its mouse or keyboard."""
    a, b, c = (os.path.join(s.dir, f"{n}.txt") for n in "abc")
    two = s.new_cursor("guest")
    assert s.cmd("desktops")["count"] == 4 and desktops(s) == {"HEADLESS-1": (1, [[], [], [], []])}
    s.cmd("move", 1, 400, 350)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 550)
    win_b = s.terminal(two, b)["id"]
    time.sleep(0.5)
    s.type(1, "one\n")
    s.type(two, "two\n")
    expect_file(a, "one\n")
    expect_file(b, "two\n")
    box = s.windows()[win_a]
    spot = box["x"] + box["width"] - 80, box["y"] + box["height"] - 40  # inside window A
    shown = s.pixel("first", *spot)

    # Cursor 1 goes to the next desktop. It is empty: both windows are out of
    # sight and out of reach, and nothing typed lands anywhere.
    s.cmd("key", 1, "ctrl+alt+Right")
    assert desktops(s)["HEADLESS-1"] == (2, [[win_a, win_b], [], [], []])
    windows, cursors = s.windows(), s.cursors()
    assert not windows[win_a]["visible"] and not windows[win_b]["visible"], windows
    assert cursors[1]["focus"] is None and cursors[two]["focus"] is None, cursors
    # The other cursor did not ask to go: it is still on desktop 1, and is
    # not drawn on this one.
    assert (cursors[1]["desktop"], cursors[1]["here"]) == (2, True), cursors
    assert (cursors[two]["desktop"], cursors[two]["here"]) == (1, False), cursors
    assert desktops_of(s, "qooers") == [[two], [1], [], []]
    wait_for(lambda: s.pixel("second", *spot) != shown, "the other desktop to show")
    tag = 1100 + 14 + 3, 550 + 26 + 7  # on its name tag, were it drawn
    assert not near(s.pixel("gone", *tag), (255, 148, 41))
    # It moves its mouse: it comes over to what the screen is showing.
    s.cmd("move", two, 1100, 560)
    cursors = s.cursors()
    assert (cursors[two]["desktop"], cursors[two]["here"]) == (2, True), cursors
    assert near(s.pixel("came", 1100 + 14 + 3, 560 + 26 + 7), (255, 148, 41))
    s.cmd("button", two, "left")  # where window B was
    s.type(two, "lost\n")
    assert [i for i in s.cmd("panel")["items"] if i["kind"] == "window"] == []

    # A window opened here belongs here.
    win_c = s.terminal(1, c)["id"]
    assert s.windows()[win_c]["desktop"] == 2 and s.cursors()[1]["focus"] == win_c
    s.type(1, "three\n")
    expect_file(c, "three\n")

    # The other cursor clicks "1" in the panel, and is back in the window
    # it was in. Cursor 1 did nothing, so it is still on desktop 2 with its
    # window there...
    x, y = panel_item(s, "desktop", 1)
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert desktops(s)["HEADLESS-1"] == (1, [[win_a, win_b], [win_c], [], []])
    cursors = s.cursors()
    assert cursors[two]["focus"] == win_b and cursors[two]["here"], cursors
    assert (cursors[1]["desktop"], cursors[1]["here"], cursors[1]["focus"]) == (2, False, None), cursors
    assert not s.windows()[win_c]["visible"]
    # ...until it types: then it is here, in the window it had here.
    s.type(1, "back\n")
    assert s.cursors()[1]["focus"] == win_a and s.cursors()[1]["here"]
    s.type(two, "again\n")
    expect_file(a, "one\nback\n")
    expect_file(b, "two\nagain\n")  # ("lost" went nowhere)
    wait_for(lambda: len([i for i in s.cmd("panel")["items"] if i["kind"] == "window"]) == 2,
             "the panel to list this desktop's two windows")

    # With Shift, the window I am in comes along.
    s.cmd("key", 1, "ctrl+alt+shift+3")
    assert desktops(s)["HEADLESS-1"] == (3, [[win_b], [win_c], [win_a], []])
    assert s.windows()[win_a]["visible"] and s.cursors()[1]["focus"] == win_a
    assert s.cursors()[two]["focus"] is None
    s.type(1, "moved\n")
    expect_file(a, "one\nback\nmoved\n")

    # A window can be sent away without following it...
    s.cmd("send", win_a, "desktop", 4)
    assert desktops(s)["HEADLESS-1"] == (3, [[win_b], [win_c], [], [win_a]])
    assert not s.windows()[win_a]["visible"] and s.cursors()[1]["focus"] is None
    # ...and focusing a window that is put away brings its desktop up.
    s.cmd("focus", two, win_b)
    assert desktops(s)["HEADLESS-1"][0] == 1 and s.cursors()[two]["focus"] == win_b
    s.type(two, "found\n")
    expect_file(b, "two\nagain\nfound\n")

    # There is no desktop 0 or 5, and a window can close while put away.
    assert s.q.cmd("desktop", 1, "prev")["ok"] is False
    assert s.q.cmd("desktop", 1, 5)["ok"] is False
    s.cmd("close", win_c)
    wait_for(lambda: win_c not in s.windows(), "the hidden window to close")
    s.cmd("desktop", 1, 4)
    assert s.cursors()[1]["focus"] == win_a  # the one free window there
    s.screenshot("fourth")
    s.alive()


def test_qooers_stay_on_their_desktop(s):
    """A cursor lent to a program is on one desktop, and it is the program
    that says which. When the person turns the screen to another, the one
    the program is on is kept going out of sight: its cursor is not drawn on
    the screen, and it goes on working there, with pictures of what it is
    doing. It can be kept to particular desktops, desktops have colours, and
    pointing at a qooer in the panel shows where it is."""
    sock = s.env["QOO_SOCKET"]
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    share = s.cmd("share", "new", "work/task @ somewhere.example")["share"]
    cid = share["cursor"]
    assert s.cursors()[cid]["name"] == "work/task"  # (short, for the screen)
    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + share["token"])["ok"]

    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code

    assert agent.cmd("move", cid, 500, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {a}'")["ok"]
    win_a = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    time.sleep(0.4)
    assert agent.cmd("type", cid, text="one\n")["ok"]
    expect_file(a, "one\n")
    tag = 500 + 14 + 3, 400 + 26 + 7  # on its name tag
    orange = (255, 148, 41)
    assert near(s.pixel("there", *tag), orange)

    # I go to desktop 2. The agent is still on 1, which is kept going out of
    # sight: it is gone from my screen, and carries on working there.
    s.cmd("move", 1, 1000, 500)
    s.cmd("key", 1, "ctrl+alt+2")
    me = agent.cmd("me")["cursor"]
    assert (me["desktop"], me["here"], me["live"], me["focus"]) == (1, False, True, win_a), me
    assert desktops_of(s, "qooers") == [[cid], [1], [], []]
    assert desktops_of(s, "background") == [1]
    assert not near(s.pixel("away", *tag), orange)
    assert agent.cmd("type", cid, text="two\n")["ok"]
    expect_file(a, "one\ntwo\n")
    # It sees its own desktop: its pointer and name, its window, its panel.
    shot = agent.cmd("shot", "cursor", cid)
    assert shot["width"] == 1600 and ".d1-" in shot["frame"], shot["frame"]
    assert re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", shot["frame"]), shot["frame"]
    assert near(shot_pixel(shot, *tag), orange)
    box = agent.cmd("windows")["windows"][0]
    assert box["id"] == win_a and box["visible"] and not s.windows()[win_a]["visible"]
    inside = box["x"] + box["width"] - 80, box["y"] + box["height"] - 40
    assert shot_pixel(shot, *inside) != s.pixel("mine", *inside)  # (wallpaper, for me)
    assert shot_pixel(agent.cmd("shot", "window", win_a), *inside) == shot_pixel(shot, *inside)
    items = agent.cmd("panel")["items"]
    assert [i["id"] for i in items if i["kind"] == "window"] == [win_a], items
    # Meanwhile I work on mine, and neither of us is in the other's way.
    win_b = s.terminal(1, b)["id"]
    time.sleep(0.3)
    s.type(1, "mine\n")
    assert agent.cmd("type", cid, text="three\n")["ok"]
    expect_file(b, "mine\n")
    expect_file(a, "one\ntwo\nthree\n")
    assert s.cursors()[1]["focus"] == win_b and s.cursors()[cid]["focus"] == win_a
    # What it opens is on its desktop, and its pointer finds things there.
    c = os.path.join(s.dir, "c.txt")
    before = set(s.windows())
    assert agent.cmd("move", cid, 900, 600)["ok"]
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {c}'")["ok"]
    win_c = wait_for(lambda: set(s.windows()) - before, "its second window").pop()
    time.sleep(0.4)
    assert desktops_of(s, "windows") == [[win_a, win_c], [win_b], [], []]
    assert s.cursors()[cid]["focus"] == win_c and s.cursors()[1]["focus"] == win_b
    assert agent.cmd("type", cid, text="new\n")["ok"]
    expect_file(c, "new\n")
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 30, box["y"] + 60)["ok"]
    assert s.cursors()[cid]["focus"] == win_a
    # What I do on my screen does not make its picture out of date...
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    right_click(s, 1, 1300, 800)
    s.cmd("key", 1, "Escape")
    assert agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 30, box["y"] + 60)["ok"]
    # ...what changes on its desktop does: a window it drags by the title.
    assert agent.cmd("drag", cid, box["x"] + 200, box["y"] + 12, box["x"] + 260, box["y"] + 52)["ok"]
    moved = [w for w in agent.cmd("windows")["windows"] if w["id"] == win_a][0]
    assert (moved["x"], moved["y"]) == (box["x"] + 60, box["y"] + 40), (box, moved)
    stale = agent.cmd("guard", f"frame={frame}", "click", cid, 600, 400)
    assert refused(stale, "stale_ref") and stale["dispatched"] is False, stale
    # Its launcher opens there, not on my screen.
    mine = s.screenshot("before-launcher")
    assert agent.cmd("launcher", cid, "open")["ok"]
    menu = agent.cmd("launcher", cid)["launcher"]
    assert files_equal(mine, s.screenshot("after-launcher"))
    edge = menu["x"] + 4, menu["y"] + menu["height"] // 2
    with_it = shot_pixel(agent.cmd("shot", "cursor", cid), *edge)
    assert agent.cmd("launcher", cid, "close")["ok"]
    assert shot_pixel(agent.cmd("shot", "cursor", cid), *edge) != with_it
    # Someone at the desk moving it does not bring it over either.
    s.cmd("move", cid, 700, 500)
    assert s.cursors()[cid]["here"] is False and not near(s.pixel("still", 717, 533), orange)
    # In the panel it is faint, with where it is; pointing at it there says more.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    tip = lambda: [t for t in s.cmd("tips")["cursors"] if t["id"] == 1][0]
    wait_for(lambda: tip()["showing"], "the note about it")
    assert tip()["on"] == {"kind": "cursor", "id": cid}
    assert "lent to work/task @ somewhere.example" in tip()["text"], tip()
    assert "On desktop 1, out of sight: it carries on there" in tip()["text"], tip()
    s.screenshot("pointing")
    s.cmd("move", 1, 1000, 500)
    assert tip()["on"] is None and not tip()["showing"]

    # It goes to another desktop by itself. My screen is not turned.
    assert agent.cmd("desktop", cid, 3)["ok"]
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    me = agent.cmd("me")["cursor"]
    assert (me["desktop"], me["live"], me["focus"]) == (3, True, None), me
    assert desktops_of(s, "background") == [3] and desktops_of(s, "qooers") == [[], [1], [cid], []]
    assert [w["id"] for w in agent.cmd("windows")["windows"] if w["visible"]] == []
    # Back again, it is in the window it had there; and with "take" the
    # window it is in goes along.
    assert agent.cmd("desktop", cid, "prev")["ok"] is not False
    assert agent.cmd("desktop", cid, 1)["ok"]
    assert s.cursors()[cid]["focus"] == win_a
    assert agent.cmd("desktop", cid, 3, "take")["ok"]
    assert desktops_of(s, "windows") == [[win_c], [win_b], [win_a], []]
    assert s.cursors()[cid]["focus"] == win_a and s.cursors()[cid]["desktop"] == 3
    assert agent.cmd("type", cid, text="four\n")["ok"]
    expect_file(a, "one\ntwo\nthree\nfour\n")
    # Asking for a window that is elsewhere takes it (alone) to where that is.
    assert agent.cmd("focus", cid, win_c)["ok"]
    assert s.cursors()[cid]["desktop"] == 1 and s.cmd("desktops")["screens"][0]["current"] == 2
    assert agent.cmd("type", cid, text="again\n")["ok"]
    expect_file(c, "new\nagain\n")
    # When it comes to the desktop I am on, it is there on my screen...
    assert agent.cmd("desktop", cid, 2)["ok"]
    assert agent.cmd("move", cid, 500, 400)["ok"]
    me = agent.cmd("me")["cursor"]
    assert (me["desktop"], me["here"], me["live"]) == (2, True, True), me
    assert desktops_of(s, "background") == [] and near(s.pixel("joined", *tag), orange)
    assert ".d" not in agent.cmd("shot", "cursor", cid)["frame"]
    # ...and when I turn to the one it is on, I find it and its work there.
    assert agent.cmd("desktop", cid, 1)["ok"] and agent.cmd("focus", cid, win_c)["ok"]
    assert desktops_of(s, "background") == [1]
    s.cmd("key", 1, "ctrl+alt+1")
    cursors = s.cursors()
    assert cursors[cid]["here"] and cursors[cid]["focus"] == win_c, cursors
    assert desktops_of(s, "background") == [] and desktops_of(s, "qooers") == [[1, cid], [], [], []]
    assert near(s.pixel("found", *tag), orange) and s.windows()[win_c]["visible"]

    # A drag that I turn the screen away under goes on to its end.
    spot = [w for w in s.cmd("windows")["windows"] if w["id"] == win_c][0]
    agent.file.write(f"drag {cid} {spot['x'] + 200} {spot['y'] + 12} {spot['x'] + 300} {spot['y'] + 62}\n".encode())
    agent.file.flush()
    time.sleep(0.05)
    s.cmd("key", 1, "ctrl+alt+2")
    reply = json.loads(agent.file.readline())
    assert reply["ok"], reply
    after = [w for w in agent.cmd("windows")["windows"] if w["id"] == win_c][0]
    assert (after["x"], after["y"]) == (spot["x"] + 100, spot["y"] + 50), (spot, after)
    assert s.cursors()[cid]["here"] is False and s.cursors()[cid]["live"]
    s.cmd("key", 1, "ctrl+alt+1")
    s.cmd("move", 1, 1000, 500)
    # Pointing at it now puts a ring round its pointer.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    ring = lambda: [t for t in s.cmd("tips")["cursors"] if t["id"] == cid][0]["ring"]
    assert ring()
    s.screenshot("ringed")
    s.cmd("move", 1, 1000, 500)
    assert not ring()

    # Kept to desktop 1: right-click its name in the panel and say so.
    right_click(s, 1, x, y)
    rows = {r["id"]: r for r in sheet(s)["rows"]}
    assert [(rows[f"desk-{n}"]["pick"], rows[f"desk-{n}"]["said"]) for n in (1, 2, 3, 4)] == [("see+open", False)] * 4, rows
    assert "all" not in rows
    pick(s, "desk-3", "nothing")
    assert desktops_of(s, "closed") == [[], [], [cid], []]
    click_row(s, "only")
    assert desktops_of(s, "closed") == [[], [cid], [cid], [cid]]
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)] == ["see+open", "nothing", "nothing", "nothing"]
    s.cmd("key", 1, "Escape")
    assert s.q.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")["ok"] is False  # (its last one)
    # Other desktops are not there for it: their windows, going to them,
    # sending things to them.
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win_c]
    assert sorted(w["id"] for w in s.cmd("windows")["windows"]) == sorted([win_a, win_b, win_c])
    assert agent.cmd("desktops")["screens"][0]["windows"] == [[win_c], [], [], []]
    assert agent.cmd("desktop", cid, 2)["ok"] is False
    assert refused(agent.cmd("focus", cid, win_b), "denied")
    assert refused(agent.cmd("send", win_c, "desktop", 2), "denied")
    assert refused(agent.cmd("pin", win_c, "desktops", "on"), "denied")
    # A new desktop is not open to it either, and removing one keeps the rest.
    assert s.cmd("desktop-add", "HEADLESS-1")["desktop"] == 5
    assert desktops_of(s, "closed") == [[], [cid], [cid], [cid], [cid]]
    s.cmd("desktop-remove", "HEADLESS-1", 4)
    assert desktops_of(s, "closed") == [[], [cid], [cid], [cid]]
    # When I leave it carries on, on the one desktop it has.
    s.cmd("key", 1, "ctrl+alt+2")
    assert agent.cmd("type", cid, text="kept\n")["ok"]
    expect_file(c, "new\nagain\nkept\n")
    assert agent.cmd("desktop", cid, 2)["ok"] is False
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[cid]["desktop"] == 1
    # Kept off the desktop it is on, it moves to one it may use: the one
    # showing, if that is one. Its window stays behind, and is its again
    # when it may go back.
    click = lambda row: (right_click(s, 1, *panel_item(s, "cursor", cid)), click_row(s, row))
    click("all")
    s.cmd("key", 1, "Escape")
    # (As was said before; and one that is off any is not let onto a new one.)
    assert desktops_of(s, "closed") == [[], [], [cid], [cid]]
    s.cmd("desktop-open", "HEADLESS-1", 4, cid, "on")
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "on")
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")
    cursors = s.cursors()
    assert (cursors[cid]["desktop"], cursors[cid]["here"], cursors[cid]["focus"]) == (2, True, None), cursors
    assert desktops_of(s, "background") == []
    assert agent.cmd("desktop", cid, 1)["ok"] is False
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "on")
    assert agent.cmd("desktop", cid, 1)["ok"]
    assert s.cursors()[cid]["focus"] == win_c and desktops_of(s, "background") == [1]
    # A desktop is kept going only while a program is on it. One that is
    # taken away from under it leaves it on the next; a share that ends
    # leaves its windows where they were.
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    cursors = s.cursors()
    assert [sorted(d) for d in desktops_of(s, "windows")] == [sorted([win_b, win_c]), [win_a], []]
    assert cursors[cid]["here"] and desktops_of(s, "background") == []
    s.cmd("desktop-add", "HEADLESS-1")
    assert agent.cmd("desktop", cid, 2)["ok"] and desktops_of(s, "background") == [2]
    s.cmd("desktop-add", "HEADLESS-1", 1)  # (one put in before it: it is on 3 now)
    assert desktops_of(s, "background") == [3] and s.cursors()[cid]["desktop"] == 3
    assert agent.cmd("type", cid, text="five\n")["ok"]
    expect_file(a, "one\ntwo\nthree\nfour\nfive\n")
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    assert desktops_of(s, "background") == [2]
    s.cmd("key", 1, "ctrl+alt+1")

    # A desktop's colour: from its menu, kept, and drawn on its place in the bar.
    x, y = panel_item(s, "desktop", 2)
    plain = s.pixel("plain", x - 9, y + 9)
    right_click(s, 1, x, y)
    assert sheet_row(s, "colour")["value"] == "none"
    click_row(s, "colour")
    assert desktops_of(s, "colors") == [None, "#4c8dff", None, None]
    click_row(s, "colour")
    assert desktops_of(s, "colors") == [None, "#34c28a", None, None]
    # ...and who can use it, there too.
    row = f"who-{person(s, cid)}"
    pick(s, row, "nothing")
    assert desktops_of(s, "closed") == [[], [cid], [], []]
    assert sheet_row(s, row)["pick"] == "nothing"
    s.cmd("key", 1, "Escape")
    tinted = s.pixel("tinted", x - 9, y + 9)
    assert tinted != plain and tinted[1] > tinted[0] and tinted[1] > tinted[2], (plain, tinted)
    saved = s.cmd("settings")["settings"]
    assert saved["desktop_colors.HEADLESS-1"] == "|#34c28a||"
    assert "desktop_closed.HEADLESS-1" not in saved  # (one made to be lent: not kept)
    assert s.cmd("desktop-color", "HEADLESS-1", 2, "none")["ok"]
    assert desktops_of(s, "colors") == [None] * 4

    # Lent "to the desktop that is showing": the share is kept to it from
    # the start, and the question says so.
    s.cmd("unshare", share["id"])
    assert desktops_of(s, "closed") == [[], [], [], []]
    s.cmd("set", "agent.desktop", text="on")
    s.cmd("share", "ask", "Bridge")
    question = lambda: [n for n in s.notifications() if n["summary"] == "Lend a cursor to an agent?"]
    note = wait_for(question, "the question")[0]
    assert "Only the desktop showing now" in note["body"], note
    answer(s, 1, note)
    lent = s.cmd("share", "asked")["request"]["share"]["cursor"]
    assert desktops_of(s, "closed") == [[], [lent], [lent], [lent]]

    # A person's qooer can be kept to desktops as well, and that is remembered.
    two = s.new_cursor("guest")
    s.cmd("person", person(s, two), "admin", "off")
    s.cmd("desktop-open", "HEADLESS-1", 2, two, "off")
    kept = lambda: s.cmd("settings")["settings"].get("desktop_access.HEADLESS-1")
    assert kept() == f"|c:{two}=nothing||"
    s.cmd("move", two, 300, 300)
    s.cmd("key", two, "ctrl+alt+2")  # its keys do not take the screen there
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    assert s.q.cmd("desktop", two, 2)["ok"] is False
    # From its menu: what was said is taken back; a click keeps it to the
    # desktop it is on, and another lets it onto them all again.
    s.cmd("sheet", 1, "qooer", two)
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)] == ["all", "nothing", "all", "all"]
    assert "all" not in [r["id"] for r in sheet(s)["rows"]]
    reset(s, "desk-2")
    assert kept() is None
    click_row(s, "only")
    click_row(s, "all")
    assert kept() is None and "all" not in [r["id"] for r in sheet(s)["rows"]]
    click_row(s, "only")
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)] == ["all"] + ["nothing"] * 3
    assert kept() is None and s.cmd("settings")["settings"]["kept"] == f"c:{two}=HEADLESS-1:1"
    s.cmd("key", 1, "Escape")
    # I go to desktop 2: it stays, and moving its mouse does not bring it. (Its
    # pointer is there to be seen, for the bar, and touches nothing else.)
    s.cmd("key", 1, "ctrl+alt+2")
    s.cmd("move", two, 320, 320)
    cursors = s.cursors()
    assert (cursors[two]["desktop"], cursors[two]["here"]) == (1, False), cursors
    assert near(s.pixel("kept", 320 + 14 + 3, 320 + 26 + 7), (52, 199, 89))
    s.cmd("key", 1, "ctrl+alt+1")
    assert s.cursors()[two]["here"]
    # When a qooer goes, so does what was said about it, and the ring it
    # had put round another by pointing at it.
    s.cmd("move", two, *panel_item(s, "cursor", lent))
    tips = lambda: {t["id"]: t for t in s.cmd("tips")["cursors"]}
    wait_for(lambda: tips()[two]["showing"], "its note")
    assert tips()[lent]["ring"]
    s.cmd("cursor-remove", two)
    assert not tips()[lent]["ring"]
    assert desktops_of(s, "closed") == [[], [lent], [lent], [lent]] and kept() is None
    assert "kept" not in s.cmd("settings")["settings"]
    assert s.new_cursor("another") and desktops_of(s, "closed") == [[], [lent], [lent], [lent]]
    s.alive()


def test_screens_have_their_own_desktops(s):
    """Two screens, two people: each flips through desktops without moving
    anything on the other's screen, and windows can change screens."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    outs = s.outputs()
    L, R = sorted(outs, key=lambda name: outs[name]["x"])
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 2400, 400)
    win_a = s.terminal(1, a)["id"]
    win_b = s.terminal(two, b)["id"]
    time.sleep(0.5)
    windows = s.windows()
    assert windows[win_a]["output"] == L and windows[win_b]["output"] == R, windows

    # The left screen goes to desktop 2; the right one is untouched.
    s.cmd("key", 1, "ctrl+alt+2")
    assert desktops(s) == {L: (2, [[win_a], [], [], []]), R: (1, [[win_b], [], [], []])}
    assert s.cursors()[two]["focus"] == win_b and s.windows()[win_b]["visible"]
    s.type(two, "undisturbed\n")
    expect_file(b, "undisturbed\n")
    # Each screen's panel has its own row of desktops.
    x, y = panel_item(s, "desktop", 3, output=R)
    assert x > 1600
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert desktops(s)[L][0] == 2 and desktops(s)[R][0] == 3
    s.cmd("desktop", 1, 1)
    s.cmd("desktop", two, 1)
    assert s.cursors()[1]["focus"] == win_a and s.cursors()[two]["focus"] == win_b

    # Send my window to the screen on the right: it lands on the desktop
    # that screen is showing, and I keep typing in it.
    s.cmd("desktop", two, 2)
    s.cmd("key", 1, "alt+shift+Right")
    window = s.windows()[win_a]
    assert window["output"] == R and window["x"] >= 1600 and window["desktop"] == 2, window
    assert window["visible"] and s.cursors()[1]["focus"] == win_a
    s.type(1, "over here\n")
    expect_file(a, "over here\n")
    # A maximized window fills whichever screen it is sent to.
    s.cmd("tile", win_a, "max")
    wait_for(lambda: s.windows()[win_a]["width"] == 1600, "maximize")
    s.cmd("key", 1, "alt+shift+Left")
    window = wait_for(lambda: (w := s.windows()[win_a])["x"] == 0 and w, "the window to cross")
    assert (window["output"], window["width"], window["tile"]) == (L, 1600, "maximized"), window
    s.cmd("tile", win_a, "none")
    s.cmd("desktop", two, 1)

    # Dragged across by its title bar, a window changes screens too.
    window = s.windows()[win_b]
    x, y = window["x"] + window["width"] // 2, window["y"] + 12
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left", "down")
    for step in range(1, 9):
        s.cmd("move", two, x - step * 250, y + 20)
    s.cmd("button", two, "left", "up")
    assert s.windows()[win_b]["output"] == L and s.windows()[win_b]["x"] < 1600
    s.cmd("send", win_b, "screen", R)
    assert s.windows()[win_b]["output"] == R and s.windows()[win_b]["x"] >= 1600

    # Screens can be rearranged; windows stay on their own screen.
    before = s.windows()[win_b]
    s.cmd("output", R, "pos", 0, 900)  # below, instead of to the right
    after = s.windows()[win_b]
    assert (after["x"], after["y"]) == (before["x"] - 1600, before["y"] + 900), (before, after)
    assert after["output"] == R
    s.screenshot("stacked")
    s.cmd("output", R, "pos", 1600, 0)
    s.alive()


test_screens_have_their_own_desktops.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_virtual_screens(s):
    """A screen with no monitor behind it can be added, viewed remotely by
    someone whose pointer stays on it, and taken away again."""
    a = os.path.join(s.dir, "a.txt")
    name = s.cmd("output-add", "1280x720")["name"]
    outs = s.outputs()
    assert sorted(outs) == ["HEADLESS-1", name], outs
    extra = outs[name]
    assert (extra["x"], extra["width"], extra["height"], extra["virtual"]) == \
        (1600, 1280, 720, True), extra
    assert outs["HEADLESS-1"]["virtual"]  # (in a test, every screen is)
    assert s.q.cmd("output-add", "10x10")["ok"] is False

    # A viewer of that screen sees it alone, and its pointer is on it.
    viewer = s.vnc_server(5921, "-o", name)
    assert (viewer.width, viewer.height) == (1280, 720), (viewer.width, viewer.height)
    viewer.pointer(100, 200)
    cursor = wait_for(lambda: [c for c in s.cursors().values() if c["output"] == name],
                      "the viewer's cursor on its screen")[0]
    assert (cursor["x"], cursor["y"]) == (1700, 200), cursor
    viewer.pointer(1279, 719)
    cursor = s.cursors()[cursor["id"]]
    assert (cursor["x"], cursor["y"]) == (1600 + 1279, 719), cursor

    # What it opens is on its screen, with that screen's own desktops.
    win = s.terminal(cursor["id"], a)["id"]
    assert s.windows()[win]["output"] == name
    time.sleep(0.4)
    c = s.windows()[win]["content"]
    viewer.click(c["x"] - 1600 + 40, c["y"] + 40)
    viewer.type("remote\n")
    expect_file(a, "remote\n")
    s.cmd("desktop", cursor["id"], 2)
    assert desktops(s) == {"HEADLESS-1": (1, [[], [], [], []]), name: (2, [[win], [], [], []])}
    s.cmd("desktop", cursor["id"], 1)

    # Take the screen away: its window moves to the one that is left.
    s.cmd("output-remove", name)
    assert sorted(s.outputs()) == ["HEADLESS-1"]
    window = wait_for(lambda: (w := s.windows()[win])["output"] == "HEADLESS-1" and w,
                      "the window to move")
    assert window["visible"] and window["x"] < 1600, window
    assert s.q.cmd("output-remove", "HEADLESS-1")["ok"] is False  # the last one
    again = s.cmd("output-add")["name"]
    assert (s.outputs()[again]["width"], s.outputs()[again]["height"]) == (1920, 1080)
    s.alive()


def test_overview(s):
    """All the desktops of a screen at once: a small picture of each, and the
    windows of the one showing side by side. Keys, clicks and drags find the
    way about; what is typed meanwhile reaches no app; and a program with a
    lent cursor goes on working, but gets no picture of it."""
    files = [os.path.join(s.dir, f"{n}.txt") for n in "abc"]
    a, b, c = [s.terminal(1, f)["id"] for f in files]
    s.cmd("send", c, "desktop", 3)
    s.cmd("move", 1, 1500, 850)
    s.cmd("key", 1, "ctrl+alt+Up")
    view = overview(s)
    assert view["open"] and view["desktop"] == 1 and len(view["desktops"]) == 4, view
    # The windows of this desktop, none over another, all on the screen and
    # none under the row of desktops.
    boxes = {w["id"]: w for w in view["windows"]}
    assert set(boxes) == {a, b}, view
    low = view["desktops"][0]["y"] + view["desktops"][0]["height"]
    one, two = boxes[a], boxes[b]
    for box in (one, two):
        assert 0 <= box["x"] and box["x"] + box["width"] <= 1600, box
        assert low < box["y"] and box["y"] + box["height"] <= 900, box
    assert one["x"] + one["width"] <= two["x"] or two["x"] + two["width"] <= one["x"] or \
        one["y"] + one["height"] <= two["y"] or two["y"] + two["height"] <= one["y"], view
    # The app the cursor was in gets none of the keys now.
    s.type(1, "lost")
    # The arrows go through the desktops.
    s.cmd("key", 1, "Right")
    s.cmd("key", 1, "Right")
    view = overview(s)
    assert view["open"] and view["desktop"] == 3 and [w["id"] for w in view["windows"]] == [c]
    s.cmd("key", 1, "Home")
    assert overview(s)["desktop"] == 1
    # Click a window: that is the one, and the view closes.
    settled(s)
    s.cmd("click", 1, *middle({w["id"]: w for w in overview(s)["windows"]}[a]))
    assert not overview(s)["open"] and s.cursors()[1]["focus"] == a
    s.type(1, "kept\n")
    expect_file(files[0], "kept\n")
    assert read(files[1]) == ""

    # Drag a window onto another desktop; and onto the plus, which makes one.
    view = overview(s, 1, "on")
    settled(s)
    box = {w["id"]: w for w in view["windows"]}[a]
    s.cmd("drag", 1, *middle(box), *middle(view["desktops"][1]))
    assert s.windows()[a]["desktop"] == 2 and overview(s)["open"], s.windows()[a]
    view = overview(s)
    box = {w["id"]: w for w in view["windows"]}[b]
    s.cmd("drag", 1, *middle(box), *middle(view["new"]))
    view = overview(s)
    assert len(view["desktops"]) == 5 and s.windows()[b]["desktop"] == 5, view
    assert view["windows"] == []
    # Dropped on nothing, it stays where it was.
    s.cmd("key", 1, "2")
    view = overview(s)
    settled(s)
    s.cmd("drag", 1, *middle(view["windows"][0]), 1590, 890)
    assert s.windows()[a]["desktop"] == 2 and overview(s)["open"]
    # The cross on the one pointed at takes a desktop away.
    box = view["desktops"][3]
    s.cmd("move", 1, *middle(box))
    s.cmd("click", 1, box["x"] + 2, box["y"] + 2)
    view = overview(s)
    assert len(view["desktops"]) == 4 and s.windows()[b]["desktop"] == 4, view
    # Click a desktop to go to it.
    s.cmd("click", 1, *middle(view["desktops"][3]))
    view = overview(s)
    assert not view["open"] and view["desktop"] == 4

    # A program at work on this screen: its clicks and keys go to the windows,
    # as ever, but it does not get to see the other desktops.
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    lent = share["cursor"]
    s.cmd("overview", 1, "on")
    content = s.windows()[b]["content"]
    assert agent.cmd("click", lent, content["x"] + 40, content["y"] + 40)["ok"]
    assert agent.cmd("type", lent, text="working\n")["ok"]
    expect_file(files[1], "working\n")
    assert overview(s)["open"]
    reply = agent.cmd("shot", "cursor", lent)
    assert not reply["ok"] and reply["code"] == "away" and reply["dispatched"] is False, reply
    for words in (("overview", 1, "off"), ("overview",), ("swipe", lent, "begin")):
        reply = agent.cmd(*words)
        assert not reply["ok"] and reply["code"] == "denied", reply
    assert not s.q.cmd("overview", lent, "on")["ok"]
    s.cmd("key", 1, "Escape")
    assert not overview(s)["open"]
    assert agent.cmd("shot", "cursor", lent)["ok"]

    # The button in the panel opens and closes it. Locking the screen ends it.
    x, y = panel_item(s, "overview")
    s.cmd("click", 1, x, y)
    assert overview(s)["open"]
    s.cmd("click", 1, x, y)
    assert not overview(s)["open"]
    s.cmd("key", 1, "alt+w")
    assert overview(s)["open"]
    s.cmd("lock")
    assert not overview(s)["open"]
    s.alive()


test_overview.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_two_people_in_the_overview(s):
    """What one of them carries goes where that one lets go of it, whatever the other
    points at. And Enter is for a window that is there."""
    a, b = [s.terminal(1, os.path.join(s.dir, f"{n}.txt"))["id"] for n in "ab"]
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    s.cmd("move", 1, 1500, 850)
    s.cmd("move", two, 20, 850)  # (what somebody points at is what Enter is for)
    s.cmd("focus", 1, a)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    assert view["selected"] == a, view
    box = {w["id"]: w for w in view["windows"]}[a]
    s.cmd("move", 1, *middle(box))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["desktops"][1]))
    s.cmd("move", two, *middle(view["desktops"][2]))
    s.cmd("move", two, *middle(view["new"]))
    s.cmd("button", 1, "left", "up")
    assert s.windows()[a]["desktop"] == 2 and len(overview(s)["desktops"]) == 4, s.windows()[a]
    settled(s)
    wait_for(lambda: overview(s)["selected"] == b, "Enter to be for the one that is left")
    # The last one goes too, and the pointer stays where it is: nothing is picked.
    view = overview(s)
    s.cmd("drag", 1, *middle({w["id"]: w for w in view["windows"]}[b]), *middle(overview(s)["desktops"][2]))
    assert s.windows()[b]["desktop"] == 3 and not overview(s)["windows"]
    s.cmd("key", 1, "Return")
    assert overview(s)["desktop"] == 1 and s.cmd("desktops")["screens"][0]["current"] == 1
    s.alive()


def test_the_overview_with_somebody_elsewhere(s):
    """It closes by itself when a program waits to see the screen again. Whoever has a
    screen of their own waits for nothing."""
    s.cmd("move", 1, 500, 300)
    s.terminal(1, os.path.join(s.dir, "a.txt"))
    alex = Own(s, "Alex", "800x600")
    overview(s, 1, "on")
    time.sleep(2.2)
    assert overview(s)["open"] and alex.now()
    share, agent = lend(s, "claude")
    s.cmd("move", 1, 510, 310)
    wait_for(lambda: not overview(s)["open"], "it to close", timeout=5)
    s.alive()


test_the_overview_with_somebody_elsewhere.env = {"QOO_OVERVIEW_IDLE_MS": "1000"}


def test_the_button_of_the_overview(s):
    """It is lit for as long as all desktops are to be seen, however that came."""
    s.cmd("move", 1, 700, 500)
    x, y = panel_item(s, "overview")
    settled(s)
    # (Something of what is behind the bar shows through, and that is dimmed meanwhile.)
    shown = lambda: sum(shot_pixel(s.cmd("shot", "screen", screen_name(s)), x - 9, y))
    plain = shown()
    for what in ("on", "off"):
        s.cmd("overview", 1, what)
        wait_for(lambda: (shown() > plain + 45) == (what == "on"), f"the button with the overview {what}", 3)


def test_overview_and_screens(s):
    """The view of all desktops belongs to one screen, and goes with it."""
    s.terminal(1, os.path.join(s.dir, "a.txt"))
    s.cmd("overview", 1, "on")
    first, second = s.cmd("overview")["screens"]
    assert first["open"] and not second["open"]
    s.cmd("output", "HEADLESS-1", "scale", 1.5)
    s.cmd("move", 1, 400, 300)
    s.cmd("overview", 1, "on")
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -200, 0)
    s.cmd("output-remove", "HEADLESS-1")
    s.cmd("swipe", 1, "by", -10, 0)
    s.cmd("swipe", 1, "end")
    s.alive()
    screens = s.cmd("overview")["screens"]
    assert [x["output"] for x in screens] == ["HEADLESS-2"], screens
    assert screens[0]["desktop"] == 1 and not screens[0]["open"], screens
    # With the preview of a desktop up, too.
    s.cmd("output-add", "800x600")
    x, y = panel_item(s, "desktop", 2)
    s.cmd("move", 1, x, y)
    wait_for(lambda: s.cmd("tips")["cursors"][0]["showing"], "the note about it")
    s.cmd("output-remove", "HEADLESS-2")
    time.sleep(0.3)
    s.alive()


test_overview_and_screens.env = {"WLR_HEADLESS_OUTPUTS": "2", "QOO_ANIMATIONS": "on"}


def test_who_is_swiping_and_where(s):
    """One pair of hands on a screen. Crossing its edge lets go, even if
    the fingers do not move again before they are lifted."""
    two = s.new_cursor("Robin")
    for who in (1, two):
        s.cmd("move", who, 400, 300)
    overview(s, 1, "on")
    settled(s)

    def hold(who):
        s.cmd("swipe", who, "begin")
        s.cmd("swipe", who, "by", -200, 0)
        assert overview(s)["at"] == 1.5

    hold(1)
    s.cmd("swipe", two, "begin")
    s.cmd("swipe", two, "by", -300, 0)
    s.cmd("swipe", two, "end")
    assert overview(s)["desktop"] == 1 and overview(s)["at"] == 1.5
    for back in (False, True):
        s.cmd("move", 1, 1900, 300)
        if back:
            s.cmd("move", 1, 400, 300)
        s.cmd("swipe", 1, "end")
        settled(s)
        assert all(v["desktop"] == v["at"] == 1 for v in s.cmd("overview")["screens"])
        if not back:
            s.cmd("move", 1, 400, 300)
            hold(1)
    hold(two)
    s.cmd("cursor-remove", two)
    settled(s)
    assert overview(s)["at"] == 1
    hold(1)
    s.cmd("output", "HEADLESS-1", "transform", 90)
    s.cmd("swipe", 1, "end")
    assert all(v["desktop"] == 1 for v in s.cmd("overview")["screens"])


test_who_is_swiping_and_where.env = test_overview_and_screens.env


def test_overview_scroll_by_two(s):
    """Half a turn each leaves the desktop where it was."""
    two = s.new_cursor("Robin")
    for who in (1, two):
        s.cmd("move", who, 400, 300)
    overview(s, 1, "on")
    settled(s)
    for who in (1, two, 1):
        for _ in range(4):
            s.cmd("scroll", who, 0.5)
        if who == two:
            assert overview(s)["desktop"] == 1
    assert overview(s)["desktop"] == 2


def test_a_window_halfway_across(s):
    """Press where the card will be when it comes back."""
    s.terminal(1, os.path.join(s.dir, "a.txt"))
    two = s.new_cursor("Robin")
    overview(s, 1, "on")
    settled(s)
    w = overview(s)["windows"][0]
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -200, 0)
    assert overview(s)["at"] == 1.5
    x, y = w["x"] + 3 * w["width"] // 4, middle(w)[1]
    s.cmd("click", two, x, y)
    assert overview(s)["open"]
    s.cmd("swipe", 1, "cancel")
    settled(s)
    s.cmd("click", two, x, y)
    assert not overview(s)["open"]


test_a_window_halfway_across.env = {"QOO_ANIMATIONS": "on"}


def test_swiping(s):
    """Three fingers on a touchpad: sideways to the next desktop, which
    follows them; up for all desktops, down to close that again. Not far
    enough, or nowhere to go, and it goes back."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]

    def swipe(dx, dy, steps=6, fingers=3, end="end"):
        s.cmd("swipe", 1, "begin", fingers)
        for _ in range(steps):
            s.cmd("swipe", 1, "by", dx / steps, dy / steps)
        time.sleep(0.12)  # (held still: how far it is decides, not how fast)
        s.cmd("swipe", 1, end)
        settled(s)
        return overview(s)

    assert swipe(-250, 10)["desktop"] == 2
    assert swipe(-60, 0)["desktop"] == 2
    assert swipe(-250, 0, end="cancel")["desktop"] == 2
    assert swipe(250, 0)["desktop"] == 1
    assert swipe(300, 0)["desktop"] == 1  # (there is none before the first)
    assert swipe(-300, 0, fingers=2)["desktop"] == 1
    assert swipe(0, -30)["open"] is False
    assert swipe(4, -150)["open"] is True
    view = swipe(-250, 0)
    assert view["open"] and view["desktop"] == 2 and view["at"] == 2, view
    assert swipe(0, 30)["open"] is True
    assert swipe(0, 150)["open"] is False
    # In the middle of it the screen is between the two.
    swipe(250, 0)
    box = s.windows()[a]
    spot = box["x"] + box["width"] - 60, box["y"] + box["height"] - 30
    window, before = s.pixel("rest", *spot), s.pixel("beside", spot[0] - 200 - box["width"], spot[1])
    assert window != before
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -200, 0)  # (half-way: 800 to the left)
    assert s.pixel("half", *spot) != window
    assert s.windows()[a]["visible"]
    s.cmd("swipe", 1, "cancel")
    settled(s)
    assert s.pixel("back", *spot) == window
    s.alive()


test_swiping.env = {"QOO_ANIMATIONS": "on"}


def test_animations(s):
    """What moves is a copy: the window itself is where it is going from the
    start, for clicks and for programs, and a picture taken for a program is
    never of something half-way. Settings can switch it all off."""
    kept = os.path.join(s.dir, "a.txt")
    a = s.terminal(1, kept)["id"]
    # A picture asked for while the screen turns waits until it has turned.
    settled(s)
    from PIL import Image

    def shot():
        path = os.path.join(s.dir, "x.png")
        s.cmd("shot", "screen", "HEADLESS-1", path)
        with Image.open(path) as image:
            return image.convert("RGB")
    s.cmd("move", 1, 1500, 850)
    still = shot()
    box = s.windows()[a]
    spots = [(box["x"] + 20 + 60 * i, box["y"] + 200) for i in range(9)]
    s.cmd("desktop", 1, 2)
    assert overview(s)["moving"]
    away = shot()
    s.cmd("desktop", 1, 1)
    assert overview(s)["moving"]
    back = shot()
    assert not overview(s)["moving"]
    assert [back.getpixel(p) for p in spots] == [still.getpixel(p) for p in spots]
    assert all(away.getpixel(p) != still.getpixel(p) for p in spots)

    # Maximized: it has its new size at once, and takes a click there.
    s.cmd("tile", a, "max")
    assert overview(s)["moving"]
    wait_for(lambda: s.windows()[a]["width"] == 1600, "the window to fill the screen")
    s.cmd("click", 1, 1500, 800)
    s.type(1, "there\n")
    expect_file(kept, "there\n")
    # Minimized, brought back, full screen and closed, each before the last
    # has come to rest.
    for _ in range(3):
        s.cmd("minimize", a)
        s.cmd("focus", 1, a)
        s.cmd("fullscreen", a, "on")
        s.cmd("fullscreen", a, "off")
    s.cmd("close", a)
    s.cmd("desktop", 1, 2)
    wait_for(lambda: a not in s.windows(), "the window to close")
    settled(s)
    # Everything is drawn again as it should be: nothing left over.
    s.cmd("desktop", 1, 1)
    b = s.terminal(1, os.path.join(s.dir, "b.txt"))
    settled(s)
    c = b["content"]
    inside = s.pixel("opened", c["x"] + c["width"] - 30, c["y"] + c["height"] - 30)
    assert near(inside, still.getpixel(spots[4])), inside

    # Off.
    s.cmd("set", "animations", "off")
    s.cmd("desktop", 1, 2)
    assert not overview(s)["moving"]
    s.cmd("overview", 1, "on")
    assert overview(s)["open"] and not overview(s)["moving"]
    s.cmd("overview", 1, "off")
    s.cmd("set", "animations", "on")
    s.cmd("desktop", 1, 1)
    assert overview(s)["moving"]
    settled(s)
    # A fully opaque app still fades when its copy is tucked away.
    app = Told(s, 1)
    front = app.new("front")
    app.do("opaque", "front")
    settled(s)
    c = s.windows()[front]["content"]
    point = c["x"] + 40, c["y"] + 60
    blue = (51, 102, 153)
    assert shot().getpixel(point) == blue
    s.cmd("minimize", front)
    assert overview(s)["moving"]
    assert shot().getpixel(point) != blue
    s.cmd("focus", 1, front)
    assert shot().getpixel(point) == blue
    s.alive()


test_animations.env = {"QOO_ANIMATIONS": "on"}
test_animations.settings = ""


def test_desktop_preview(s):
    """Pointing at a desktop in the panel shows it in small, as it is; one
    with a full-screen window goes by the name of its app."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]
    b = s.terminal(1, os.path.join(s.dir, "b.txt"))["id"]
    s.cmd("fullscreen", b, "on")
    s.cmd("desktop", 1, 1)
    assert s.cmd("desktops")["screens"][0]["names"][1] == "Foot"
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    tip = lambda: s.cmd("tips")["cursors"][0]
    wait_for(lambda: tip()["showing"], "the note about it")
    assert "Foot" in tip()["text"] and "full screen" in tip()["text"], tip()
    # The window covers all of the small picture: two far corners are alike.
    x = panel_item(s, "desktop", 2)[0]
    left = max(6, min(x - 272 // 2, 1600 - 272 - 6)) + 8
    colour = s.pixel("full", left + 200, 30 + 5 + 8 + 100)
    assert near(s.pixel("full2", left + 20, 30 + 5 + 8 + 130), colour)
    # The next one follows at once, without the wait; it has a window that
    # covers only some of it.
    s.cmd("move", 1, *panel_item(s, "desktop", 1))
    time.sleep(0.2)
    assert tip()["showing"] and "Desktop 1" in tip()["text"], tip()
    s.alive()


def test_the_size_of_a_desktop_preview(s):
    """The pointer stays over the same desktop. Only the picture changes."""
    out = "HEADLESS-1"
    s.cmd("output", out, "mode", "1600x700")
    s.cmd("move", 1, 1100, 460)
    app = Told(s, 1)
    letter = app.new("letter")
    film = app.new("film")
    s.cmd("fullscreen", film, "on")
    s.cmd("desktop", 1, 1)
    # A distinct colour all the way to the edges, including after a resize.
    app.do("spot", "film", 0, 0, 1600, 900, "ff00aa")
    alex = Own(s, "Alex", "1600x900")
    at = alex.item("desktop", 2)
    alex.cmd("move", *at)
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    over = {"kind": "desktop", "id": 2}
    wait_for(lambda: tip()["on"] == over and tip()["showing"], "the desktop note")
    words = tip()["text"]
    assert "full screen" in words, words
    # The card has 8 points of padding on either side and 5 above it.
    left = max(6, min(at[0] - 136, 1600 - 272 - 6)) + 8
    top = s.cmd("panel", alex.cursor)["height"] + 5 + 8

    def matches(height):
        note = tip()
        if not note["showing"] or note["on"] != over or note["text"] != words:
            return False
        image = alex.picture()
        def pink(x, y):
            xy = ((left + x) * alex.dense, (top + y) * alex.dense)
            return near(image.getpixel(xy), (255, 0, 170), 12)
        across = [x for x in range(-4, 260) if pink(x, 50)]
        down = [y for y in range(-4, 148) if pink(120, y)]
        if not height:
            return not across and not down
        # Allow one blended pixel on each edge of the scaled surface.
        def spans(points, size):
            return points and abs(points[0]) <= 1 and abs(points[-1] - (size - 1)) <= 1 and \
                len(points) == points[-1] - points[0] + 1
        return spans(across, 256) and spans(down, height)

    wait_for(lambda: matches(112), "a 256 by 112 preview")
    # The bar, name, window count and words for desktop 2 stay the same.
    # A restriction on desktop 1 suppresses previews on this viewer alone.
    level(s, "Alex", "window", letter, "box")
    wait_for(lambda: matches(0), "only the words, with no picture")
    level(s, "Alex", "window", letter, "default")
    wait_for(lambda: matches(112), "the picture to return under the same pointer")
    # Grow the desktop, leaving the viewer and bar at their original size.
    # An old 112-point clip would cut off the bottom 32 points.
    s.cmd("output", out, "mode", "1600x900")
    wait_for(lambda: matches(144), "a 256 by 144 preview under the same button")
    assert alex.item("desktop", 2) == at
    s.alive()


def test_a_screen_goes_with_things_on_it(s):
    """A monitor is unplugged with a full-screen window on it, with one that
    is maximized, with one being dragged: they move to the screen that is
    left. When that monitor comes back, so do they, each to its desktop."""
    s.helpers.append(subprocess.Popen(["swaybg", "-c", "#334455"], env=s.env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    home = s.cmd("outputs")["outputs"][0]["name"]
    for how in ("fullscreen", "max", "drag"):
        s.cmd("output-add", "1280x720", "DOCK")
        dock = s.outputs()["DOCK"]
        wait_for(lambda: any(l["output"] == "DOCK" and l["mapped"] for l in s.layers()),
                 "a background on the new screen")
        s.cmd("move", 1, dock["x"] + 500, 300)
        win = s.terminal(1, os.path.join(s.dir, how))["id"]
        assert s.windows()[win]["output"] == "DOCK"
        if how == "fullscreen":
            s.cmd("fullscreen", win, "on")
        elif how == "max":
            s.cmd("tile", win, "max")
        else:
            box = s.windows()[win]
            s.cmd("move", 1, box["x"] + 100, box["y"] + 10)
            s.cmd("button", 1, "left", "down")
            s.cmd("move", 1, box["x"] + 160, box["y"] + 60)
        s.cmd("output-remove", "DOCK")
        s.alive()
        assert s.windows()[win]["output"] == home, s.windows()[win]
        s.cmd("button", 1, "left", "up")
        s.cmd("focus", 1, win)
        assert s.windows()[win]["visible"]
        s.type(1, "here\n")
        expect_file(os.path.join(s.dir, how), "here\n")
        s.cmd("close", win)
        wait_for(lambda: win not in s.windows(), "it to close")

    # Which screen, which desktop, and where on it.
    s.cmd("output-add", "1280x720", "DOCK")
    dock = s.outputs()["DOCK"]
    s.cmd("move", 1, dock["x"] + 600, 400)
    a = s.terminal(1, os.path.join(s.dir, "a"))["id"]
    b = s.terminal(1, os.path.join(s.dir, "b"))["id"]
    s.cmd("send", a, "desktop", 3)
    s.cmd("desktop", 1, 2)
    keys = ("x", "y", "width", "height", "desktop", "output")
    before = {w: {k: s.windows()[w][k] for k in keys} for w in (a, b)}
    s.cmd("output-remove", "DOCK")
    assert {s.windows()[w]["output"] for w in (a, b)} == {home}
    s.cmd("output-add", "1280x720", "DOCK")
    after = {w: {k: s.windows()[w][k] for k in keys} for w in (a, b)}
    assert after == before, (before, after)
    assert desktops(s)["DOCK"][0] == 2, desktops(s)
    s.alive()


def test_move_just_one_window(s):
    """Mine offers the selected window first, and never offers a dead end."""
    alex = Own(s, "Alex", "390x844", home=True)
    c = alex.cursor
    w = s.spawn_window(c, "foot -T notebook -w 320x250 -e cat")["id"]
    s.cmd("sheet", c, "mine", w)
    rows = mine_rows(s, c)
    assert rows["move"]["y"] < rows["home-who"]["y"] and "this window" in rows["move"]["label"]
    for d in range(1, 5):
        level(s, c, "desktop", screen_name(s), d, "nothing")
    wait_for(lambda: "move" not in mine_rows(s, c), "no destination")
    assert "home-who" in mine_rows(s, c) and "No shared desktop" in json.dumps(sheet(s, c))
    level(s, c, "desktop", screen_name(s), 2, "all")
    wait_for(lambda: "move" in mine_rows(s, c), "a new destination")
    s.alive()


def test_one_window_destinations(s):
    """Moving one private window shows only destinations, with a way back."""
    alex = Own(s, "Alex", "390x844", home=True)
    c = alex.cursor
    w = s.spawn_window(c, "foot -T notebook -w 320x250 -e cat")["id"]
    level(s, c, "desktop", screen_name(s), 1, "nothing")
    level(s, c, "desktop", screen_name(s), 2, "see")
    s.cmd("desktop-name", screen_name(s), 3, "Workshop")
    s.cmd("sheet", c, "mine", w)
    click_row(s, "move", c)
    rows = {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    assert set(rows) == {"out-2", "out-3", "out-4", "back"}, rows
    assert rows["out-2"]["value"] == "Limited control" and rows["out-3"]["label"] == "Workshop"
    click_row(s, "back", c)
    assert "move" in mine_rows(s, c) and s.windows()[w]["home"] == alex.who
    click_row(s, "move", c)
    level(s, c, "desktop", screen_name(s), 3, "nothing")
    click_row(s, "out-3", c)
    assert s.windows()[w]["home"] == alex.who
    s.alive()


def test_find_the_moved_window(s):
    """After moving just one from Mine it stays selected, and Go to it goes there."""
    alex = Own(s, "Alex", "390x600", home=True)
    c = alex.cursor
    app = Told(s, c)
    others = [app.new(f"Notes-{i}") for i in range(8)]
    w = app.new("Notebook")
    s.cmd("sheet", c, "mine", w)
    click_row(s, "move", c)
    click_row(s, "out-2", c)
    assert where(s, alex) == (alex.who, 1)
    assert all(s.windows()[i]["home"] == alex.who for i in others)
    card = mine_rows(s, c)[f"card-{w}"]
    assert card["visible"] and card["on"] and card["label"] == "Notebook", card
    assert "Desktop 2" in json.dumps(sheet(s, c))
    click_row(s, "go", c)
    assert where(s, alex) == (None, 2) and s.cursors()[c]["focus"] == w
    alex.cmd("desktop", "home")
    assert where(s, alex) == (alex.who, 1) and s.windows()[w]["desktop"] == 2
    s.alive()


def test_desktops_go_while_somebody_is_away_or_moving(s):
    """Desktops get other numbers when one goes, or comes in between: who comes
    back is where they were, and who moves about one goes on doing so."""
    names = ("one", "two", "three", "four")
    for n, name in enumerate(names, 1):
        s.cmd("desktop-name", "HEADLESS-1", n, text=name)
        s.cmd("desktop-infinite", "HEADLESS-1", n, "on")
    name_of = lambda one: desktop_names(s)[one.desktop() - 1]
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    alex.cmd("desktop", 3)
    s.cmd("audience", alex.id, "end")
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    alex = Own(s, "Alex")
    assert name_of(alex) == "three", (desktop_names(s), alex.desktop())
    s.cmd("audience", alex.id, "end")
    s.cmd("desktop-remove", "HEADLESS-1", alex.told["desktop"])  # (that one itself)
    alex = Own(s, "Alex")
    assert alex.desktop() == s.cmd("desktops")["screens"][0]["current"]
    s.cmd("desktop", 1, 2)
    for one, turn in ((robin, "own"), (None, "main")):
        for n, name in enumerate(("a", "b", "c", "d"), 1):
            if len(desktop_names(s)) < n:
                s.cmd("desktop-add", "HEADLESS-1", text=name)
            s.cmd("desktop-name", "HEADLESS-1", n, text=name)
            s.cmd("desktop-infinite", "HEADLESS-1", n, "on")
        do = one.cmd if one else (lambda what, *words: s.cmd(what, 1, *words))
        view = lambda: do("view")["view"]
        do("desktop", 3)
        do("move", 600, 400)
        was = view()
        do("button", "left", "down")
        do("move", 560, 400)
        s.cmd("desktop-remove", "HEADLESS-1", 1)
        do("move", 500, 400)
        now = wait_for(lambda: view()["x"] == was["x"] + 100 and view(), f"{turn}: it to go on")
        do("button", "left", "up")
        do("move", 400, 400)
        assert view()["x"] == now["x"]
        # The one in their hand goes: that is the end of it.
        do("desktop", 1)
        do("move", 600, 400)
        do("button", "left", "down")
        do("move", 560, 400)
        s.cmd("desktop-remove", "HEADLESS-1", 1)
        there = view()
        do("move", 500, 400)
        do("button", "left", "up")
        assert view() == there, (turn, there, view())
        s.alive()


def test_what_is_carried_in_the_overview_is_closed(s):
    """It is over the place for a new desktop: no desktop is made for it."""
    a = s.spawn_window(1, "foot -T gone sleep 1000")["id"]
    b = s.spawn_window(1, "foot -T stays sleep 1000")["id"]
    two = s.new_cursor("Robin")
    before = desktop_names(s)
    s.cmd("overview", 1, "on")
    settled(s)
    view = overview(s)
    w = {w["id"]: w for w in view["windows"]}[a]
    plus = view["new"]
    s.cmd("move", 1, *middle(w))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, middle(w)[0] + 40, middle(w)[1] - 40)
    s.cmd("move", 1, *middle(plus))
    s.cmd("close", a)
    wait_for(lambda: a not in s.windows(), "it to go")
    wait_for(lambda: [w["id"] for w in overview(s)["windows"]] == [b], "just one left")
    s.cmd("click", two, *middle(overview(s)["windows"][0]))
    assert not overview(s)["open"]
    s.cmd("button", 1, "left", "up")
    assert desktop_names(s) == before, desktop_names(s)
    s.alive()


def test_carried_while_desktops_go(s):
    """Desktops get other numbers while somebody carries a window about the overview: it
    goes where they let go of it. One that has been sent off meanwhile does not."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]
    s.cmd("move", 1, 1500, 850)
    names = ("one", "two", "three", "four")
    for n, name in enumerate(names):
        s.cmd("desktop-name", screen_name(s), n + 1, name)
    at = lambda: s.cmd("desktops")["screens"][0]["names"][s.windows()[a]["desktop"] - 1]

    def carry(to):
        if not overview(s)["open"]:
            overview(s, 1, "on")
        settled(s)
        view = overview(s)
        s.cmd("move", 1, *middle({w["id"]: w for w in view["windows"]}[a]))
        s.cmd("button", 1, "left", "down")
        s.cmd("move", 1, *middle(view["new"] if to == "new" else view["desktops"][to]))
    s.cmd("send", a, "desktop", 2)
    s.cmd("desktop", 1, 2)
    carry(3)
    s.cmd("desktop-remove", screen_name(s), 1)
    settled(s)
    s.cmd("move", 1, *middle(overview(s)["desktops"][2]))
    s.cmd("button", 1, "left", "up")
    assert at() == "four", at()
    # Sent off, and then it has the number that it was carried from.
    s.cmd("send", a, "desktop", 2)
    s.cmd("desktop", 1, 2)
    assert at() == "three"
    carry("new")
    s.cmd("send", a, "desktop", 3)
    s.cmd("desktop-remove", screen_name(s), 1)
    settled(s)
    s.cmd("move", 1, *middle(overview(s)["new"]))
    s.cmd("button", 1, "left", "up")
    assert at() == "four" and len(overview(s)["desktops"]) == 2, (at(), overview(s)["desktops"])
    s.alive()


def test_carried_to_a_screen_with_edges(s):
    """The title of a window is out of sight on an infinite desktop. Carried to a
    screen with edges, in one go, it is to be reached there."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 450)
    a = s.spawn_window(1, "foot -T one -w 600x500 sh -c 'sleep 1000'")["id"]
    other = s.cmd("output-add", "1280x720")["name"]
    s.cmd("focus", 1, a)
    look(s, 1, "pan", 0, s.windows()[a]["y"] + 150)
    x, y, w, h = (s.windows()[a][k] for k in ("x", "y", "width", "height"))
    assert y < -50, y
    s.cmd("key", 1, "alt", "down")
    s.cmd("move", 1, x + 300, y + 300)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x + 310, y + 300)
    assert s.windows()[a]["y"] == y, s.windows()[a]
    s.cmd("move", 1, 2200, 250)
    s.cmd("button", 1, "left", "up")
    s.cmd("key", 1, "alt", "up")
    now = s.windows()[a]
    assert now["output"] == other and now["y"] >= 34, now
    # Nor does it go up there as far as it was, where there are no edges either.
    s.cmd("desktop-infinite", other, 1, "on")
    s.cmd("send", a, "screen", "HEADLESS-1")
    s.cmd("move", 1, 500, 450)
    s.cmd("focus", 1, a)
    look(s, 1, "pan", 0, s.windows()[a]["y"] + 150)
    x, y = (s.windows()[a][k] for k in ("x", "y"))
    assert y < -50, y
    s.cmd("key", 1, "alt", "down")
    s.cmd("move", 1, x + 300, y + 300)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x + 310, y + 300)
    s.cmd("move", 1, 2200, 400)
    s.cmd("move", 1, 2200, 250)
    s.cmd("button", 1, "left", "up")
    s.cmd("key", 1, "alt", "up")
    now = s.windows()[a]
    assert now["output"] == other and now["y"] >= 34, now
    s.alive()
