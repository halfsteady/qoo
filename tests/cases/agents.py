"""Lending cursors, launching programs and ending loans."""
import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time

from support import (
    Typist,
    ROOT, qooctl, wait_for, read, expect_file, answer, panel_item, sheet, sheet_row, person, may, pick,
    switch, reset, click_row, qooers, chosen_of, desktops, near, shot_image, middle, lend, screen_name,
    Told, titled, usable, refused, level, Own, one_replacement, CONTROLPLAINE_HERE,
)


def test_a_window_an_agent_had_is_let_go(s):
    """A screen goes, and with it the desktop out of sight where an agent was
    typing. Its window moves away from it, and no longer has its colour."""
    s.cmd("desktop", 1, 3)
    own = s.terminal(1, os.path.join(s.dir, "own"))["id"]  # (in use when it is back)
    s.cmd("tile", own, "right")
    s.cmd("desktop", 1, 1)
    s.cmd("output-add", "1280x720", "SIDE")
    side = s.outputs()["SIDE"]
    s.cmd("move", 1, side["x"] + 500, 300)
    win = s.terminal(1, os.path.join(s.dir, "w"))["id"]
    s.cmd("send", win, "desktop", 3)
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    lent = share["cursor"]
    s.cmd("focus", lent, "none")
    s.cmd("move", lent, side["x"] + 300, 300)
    s.cmd("desktop", lent, 3)
    s.cmd("focus", lent, win)
    assert s.cursors()[lent]["focus"] == win, s.cursors()[lent]
    s.cmd("move", 1, 700, 850)
    s.cmd("output-remove", "SIDE")
    assert s.cursors()[lent]["focus"] != win
    s.cmd("unshare", share["id"])
    assert lent not in s.cursors()
    home = s.windows()[win]
    s.cmd("overview", 1, "on")  # (which draws it in small)
    s.alive()
    s.cmd("overview", 1, "off")
    assert home["desktop"] == 3
    s.cmd("desktop", 1, 3)
    assert s.cursors()[1]["focus"] == own
    box = s.windows()[win]
    assert box["visible"]
    wait_for(lambda: near(s.pixel("let-go", box["x"], box["y"] + 100),
                          (79, 82, 94), 12), "the line of a window that nobody is in")


def test_a_desktop_is_closed_while_an_agent_types_in_it(s):
    """An agent on one screen has the keys of a window on another. When that
    desktop is closed to it, they do not go there any more."""
    out = os.path.join(s.dir, "far")
    win = s.terminal(1, out)["id"]
    s.cmd("output-add", "1280x720", "SIDE")
    side = s.outputs()["SIDE"]
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("focus", lent, win)["ok"]
    assert agent.cmd("move", lent, side["x"] + 300, 300)["ok"]
    assert agent.cmd("type", lent, text="open\n")["ok"]
    expect_file(out, "open\n")
    where = s.cursors()[lent]
    assert (where["output"], where["focus"]) == ("SIDE", win), where
    home = s.windows()[win]
    s.cmd("desktop-open", home["output"], home["desktop"], lent, "off")
    assert s.cursors()[lent]["focus"] != win, s.cursors()[lent]
    agent.cmd("type", lent, text="closed\n")
    s.cmd("focus", 1, win)
    s.type(1, "mine\n")
    expect_file(out, "open\nmine\n")


def test_a_screen_goes_from_under_an_agent(s):
    """An agent is on a desktop out of sight, of a screen that is unplugged. Its
    pointer was kept to that screen, and is not from then on: neither when the
    next one is plugged in, nor on a desktop of another one."""
    home = screen_name(s)
    for n in range(3):
        s.cmd("output-add", "1280x720", "SIDE")
        s.cmd("output-add", "1024x768", "THIRD")
        # Somebody with a screen of their own is on one of its desktops, too.
        who = s.cmd("person", "new", text=f"Alex {n}")["person"]["id"]
        s.cmd("person", who, "level", "nothing")
        s.cmd("person", who, "desktop", "SIDE", 2, "use")
        alex = Own(s, f"Alex {n}", home=True)
        assert not s.q.cmd("desktop", alex.cursor, "screen", home, 1)["ok"]
        alex.cmd("desktop", "screen", "SIDE", 2)
        alex.cmd("move", 300, 300)
        assert s.cursors()[alex.cursor]["output"] == "SIDE", s.cursors()
        share, agent = lend(s, f"agent {n}")
        s.cmd("move", share["cursor"], s.outputs()["SIDE"]["x"] + 300, 300)
        s.cmd("desktop", share["cursor"], 3)
        # (What the others show is not for it: it goes from one that is out of
        # sight to another.)
        for name in (home, "THIRD"):
            level(s, share["cursor"], "desktop", name, 1, "nothing")
        s.cmd("move", share["cursor"], s.outputs()["SIDE"]["x"] + 310, 310)
        at = s.cursors()[share["cursor"]]
        assert (at["output"], at["desktop"], at["here"]) == ("SIDE", 3, False), at
        s.cmd("output-remove", "SIDE")
        at = s.cursors()[share["cursor"]]
        assert at["output"] in (home, "THIRD") and at["desktop"] != 1 and not at["here"], at
        s.cmd("output-add", "800x600", "OTHER")
        for x in (100, 900, 1700, 2500):
            s.q.cmd("move", share["cursor"], x, 200)
        s.cmd("output-remove", "THIRD")
        s.cmd("output-remove", "OTHER")
        assert s.cursors()[share["cursor"]]["output"] == home
        s.cmd("unshare", share["id"])
        s.cmd("audience", alex.id, "end")
        s.alive()


def test_an_agent_whose_desktop_goes(s):
    """An agent is kept to one desktop, and that desktop is removed. It has
    nowhere to be then: it is not let in anywhere else."""
    secret = os.path.join(s.dir, "secret")
    win = s.terminal(1, secret)
    share = s.cmd("share", "new", text="bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("desktop", lent, 2)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", lent, text="sh -c 'sleep 1; exec foot'")["ok"]
    for n in (1, 3, 4):
        s.cmd("desktop-open", "HEADLESS-1", n, lent, "off")
    s.cmd("desktop-remove", "HEADLESS-1", 2)
    # (What it started opens its window all the same, but not in its hands.)
    wait_for(lambda: set(s.windows()) - before, "the agent's late window")
    time.sleep(0.1)
    assert not s.cursors()[lent]["focus"], s.cursors()[lent]
    for words in (("shot", "cursor", lent), ("type", lent, "x"),
                  ("click", lent, win["x"] + 60, win["y"] + 80)):
        reply = agent.cmd(*words)
        assert not reply["ok"] and reply["code"] in ("away", "denied"), (words, reply)
    assert agent.cmd("windows")["windows"] == []
    assert read(secret) == ""
    # Many of them can be kept off a desktop, not just the first few.
    kept = []
    for i in range(12):
        kept.append(s.cmd("share", "new", text=f"bot {i}")["share"]["cursor"])
        s.cmd("desktop-open", "HEADLESS-1", 2, kept[-1], "off")
    assert set(kept) <= set(s.cmd("desktops")["screens"][0]["closed"][1])


def test_an_agents_programs_leave_the_keys_alone(s):
    """A program that takes the keyboard (a launcher) and was started by an
    agent out of sight gets that agent's keys, never the person's."""
    kept = os.path.join(s.dir, "kept")
    s.terminal(1, kept)
    share = s.cmd("share", "new", text="bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("desktop", lent, 2)["ok"]
    # (It comes back each time it is closed.)
    again = "for i in $(seq 40); do fuzzel; sleep 0.05; done"
    assert agent.cmd("spawn", lent, text=again)["ok"]
    time.sleep(1)
    s.type(1, "mine\n")
    expect_file(kept, "mine\n")
    s.cmd("unshare", share["id"])
    time.sleep(0.5)
    s.type(1, "still mine\n")
    expect_file(kept, "mine\nstill mine\n")
    s.alive()


def test_an_agent_uses_only_its_own_windows(s):
    """A lent cursor clicks, types and scrolls in the windows it opened. A
    person's it sees, and nothing it tries on one does anything."""
    text = os.path.join(s.dir, "mine")
    mine = s.terminal(1, text)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert share["windows"] == "own"
    seen = {w["id"]: w for w in agent.cmd("windows")["windows"]}
    assert seen[mine]["usable"] is False and "usable" not in s.windows()[mine]
    before = s.windows()[mine]
    c = before["content"]
    x, y = c["x"] + 60, c["y"] + 60

    def refused(*words, **more):
        reply = agent.raw(" ".join(str(w) for w in words) + (" " + more["text"] if more else ""))
        assert reply["ok"] is False and reply["code"] == "denied" and reply["dispatched"] is False, (words, reply)

    for words in (("focus", cid, mine), ("close", mine), ("minimize", mine), ("tile", mine, "left"),
                  ("fullscreen", mine), ("pin", mine, "top"), ("send", mine, "desktop", 2),
                  ("click", cid, x, y), ("drag", cid, x, y, x + 50, y + 50), ("scroll-at", cid, x, y, 3)):
        refused(*words)
    agent.cmd("move", cid, x, y)
    refused("button", cid, "left")
    refused("scroll", cid, 3)
    refused("type", cid, text="hello")
    # (Its title bar is no different; and the bar's button for it does nothing.)
    refused("click", cid, before["x"] + 60, before["y"] + 10)
    at = panel_item(s, "window", mine)
    for button in ("left", "middle", "right"):
        agent.cmd("move", cid, *at)
        agent.raw(f"button {cid} {button}")
    # Nor does somebody at the desk put it in there without opening it.
    assert s.q.raw(f"focus {cid} {mine}")["ok"] is False
    # Its own keys and shortcuts: none of them take it there.
    agent.raw(f"key {cid} alt+tab")
    agent.raw(f"key {cid} alt+q")
    time.sleep(0.4)
    after = s.windows()[mine]
    assert after == before, (before, after)
    assert s.cursors()[cid]["focus"] != mine and s.cursors()[1]["focus"] == mine

    # One of its own is as it always was; the two do not mix.
    its_text = os.path.join(s.dir, "its")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -T its -e sh -c 'cat > {its_text}'")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    assert s.windows()[its]["started_by"] == "claude"
    assert {w["id"]: w for w in agent.cmd("windows")["windows"]}[its]["usable"] is True
    wait_for(lambda: s.cursors()[cid]["focus"] == its, "it to be in its window")
    agent.cmd("type", cid, text="abc\n")
    s.type(1, "xyz\n")
    expect_file(its_text, "abc\n")
    expect_file(text, "xyz\n")
    agent.raw(f"key {cid} alt+tab")
    time.sleep(0.3)
    assert s.cursors()[cid]["focus"] == its
    # Among several, Tab passes over what is not its; and when one closes, the
    # next of its own has its keys.
    s.spawn_window(1, "foot -T between")
    assert agent.cmd("spawn", cid, text="foot -T its-too")["ok"]
    too = wait_for(lambda: [w["id"] for w in s.windows().values() if w["title"] == "its-too"], "its second")[0]
    wait_for(lambda: s.cursors()[cid]["focus"] == too, "it to be in its second")
    for expected in (its, too, its, too):
        agent.cmd("key", cid, "alt+tab")
        assert s.cursors()[cid]["focus"] == expected
    assert agent.cmd("close", too)["ok"]
    wait_for(lambda: too not in s.windows(), "its second to close")
    assert s.cursors()[cid]["focus"] == its
    # A person may use the agent's.
    s.click_window(1, its)
    wait_for(lambda: s.cursors()[1]["focus"] == its, "the person to be in it")

    # The question a person is asked says so.
    assert agent.cmd("close", its)["ok"]
    wait_for(lambda: its not in s.windows(), "it to close")
    s.alive()


def test_a_window_is_opened_to_an_agent(s):
    """One window can be opened to one agent or to every one, and closed again:
    what an agent is doing in it then stops at once."""
    text = os.path.join(s.dir, "mine")
    mine = s.terminal(1, text)["id"]
    other = s.spawn_window(1, "foot -T other")["id"]
    s.cmd("move", 1, 1500, 850)
    one, agent = lend(s, "one")
    two, second = lend(s, "two")
    a, b = one["cursor"], two["cursor"]
    usable = lambda who: {w["id"] for w in who.cmd("windows")["windows"] if w["usable"]}
    assert usable(agent) == usable(second) == set()
    s.cmd("window-open", mine, a, "on")
    assert s.windows()[mine]["open_to"] == [a] and usable(agent) == {mine} and usable(second) == set()
    assert "open_to" not in {w["id"]: w for w in agent.cmd("windows")["windows"]}[mine]
    assert agent.cmd("focus", a, mine)["ok"]
    assert second.raw(f"focus {b} {mine}")["code"] == "denied"
    agent.cmd("type", a, text="abc\n")
    expect_file(text, "abc\n")

    # Taken back while it types: the rest goes nowhere.
    s.cmd("window-open", mine, a, "off")
    assert s.cursors()[a]["focus"] is None or s.cursors()[a]["focus"] != mine
    assert agent.raw(f"type {a} more")["code"] == "denied"
    s.type(1, "")
    time.sleep(0.3)
    assert read(text) == "abc\n" and "open_to" not in s.windows()[mine]

    # Every agent, and whoever comes later.
    s.cmd("window-open", mine, "all", "on")
    assert s.windows()[mine]["open_to"] == "all"
    assert usable(agent) == usable(second) == {mine}
    three, third = lend(s, "three")
    assert usable(third) == {mine}
    s.cmd("window-open", mine, "all", "off")
    assert usable(agent) == usable(second) == usable(third) == set()

    # What one was given ends with its loan: the next has the same cursor
    # number, and nothing else of it.
    s.cmd("window-open", other, a, "on")
    s.cmd("unshare", one["id"])
    again, agent = lend(s, "one")
    assert again["cursor"] == a and usable(agent) == set() and "open_to" not in s.windows()[other]

    # Nobody does it for themselves, and only for agents.
    assert agent.raw(f"window-open {mine} all on")["ok"] is False
    assert agent.raw(f"share-windows {again['id']} all")["ok"] is False
    assert agent.raw(f"desktop-use {screen_name(s)} 1 all on")["ok"] is False
    assert usable(agent) == set()
    for wrong in (f"window-open {mine} 1 on", f"window-open {mine} all perhaps", "window-open 999 all on"):
        assert s.q.raw(wrong)["ok"] is False, wrong
    s.alive()


def test_a_desktop_is_opened_to_agents(s):
    """Whatever window is on a desktop can be opened, to one agent or all. A
    window that leaves it is not theirs any more."""
    out = screen_name(s)
    typed = os.path.join(s.dir, "typed")
    mine = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "one")
    _, second = lend(s, "two")
    cid = share["cursor"]
    usable = lambda who: {w["id"] for w in who.cmd("windows")["windows"] if w["usable"]}
    let = lambda: next(d for d in s.cmd("desktops")["screens"] if d["output"] == out)["open_to"]
    s.cmd("desktop-use", out, 1, cid, "on")
    assert let()[:2] == [[cid], []] and usable(agent) == {mine} and usable(second) == set()
    later = s.spawn_window(1, "foot -T later")["id"]
    assert usable(agent) == {mine, later}
    assert agent.cmd("focus", cid, mine)["ok"]

    # One that is on every desktop is on none in particular. (And a key that
    # comes right behind that does not get there.)
    s.q.file.write(f"pin {mine} desktops\nkey {cid} x\nkey {cid} Return\n".encode())
    s.q.file.flush()
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(3))
    wait_for(lambda: s.cursors()[cid]["focus"] != mine, "it to be let go")
    s.cmd("focus", 1, mine)
    s.type(1, "me\n")
    expect_file(typed, "me\n")
    s.cmd("move", 1, 1500, 850)
    assert usable(agent) == {later}
    s.cmd("pin", mine, "desktops")
    assert usable(agent) == {mine, later}

    # Moved to another desktop, by its owner, with the agent in it.
    assert agent.cmd("focus", cid, mine)["ok"]
    s.cmd("send", mine, "desktop", 2)
    wait_for(lambda: s.cursors()[cid]["focus"] != mine, "it to be let go")
    assert mine not in usable(agent)

    # It stays with the desktop, whatever its number; and with a window that
    # has gone full screen (which has a desktop to itself then).
    s.cmd("desktop-add", out)
    s.cmd("fullscreen", later)
    wait_for(lambda: s.windows()[later]["fullscreen"], "it to be full screen")
    assert later in usable(agent) and later not in usable(second)
    s.cmd("fullscreen", later)
    wait_for(lambda: not s.windows()[later]["fullscreen"], "it to be a window again")

    # For every agent, kept for the next time; for one, not.
    s.cmd("desktop-use", out, 1, "all", "on")
    assert usable(second) >= {later} and let()[0] == "all"
    assert s.cmd("settings")["settings"][f"desktop_access.{out}"].startswith("*=")
    s.cmd("desktop-use", out, 1, "all", "off")
    assert usable(second) == set() and "*=" not in s.cmd("settings")["settings"].get(f"desktop_access.{out}", "")
    s.alive()


def test_an_agent_may_use_every_window(s):
    """For a loan, or for all to come, as it used to be."""
    mine = s.spawn_window(1, "foot -T mine")["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "old", "hand")
    assert share["windows"] == "all" and share["label"] == "old hand"
    assert agent.cmd("focus", share["cursor"], mine)["ok"]
    s.cmd("share-windows", share["id"], "own")
    assert s.cursors()[share["cursor"]]["focus"] != mine
    assert agent.raw(f"focus {share['cursor']} {mine}")["code"] == "denied"
    s.cmd("share-windows", share["id"], "all")
    assert agent.cmd("focus", share["cursor"], mine)["ok"]
    s.cmd("set", "agent.windows", "all")
    assert lend(s, "new")[0]["windows"] == "all"
    assert lend(s, "windows=own", "newer")[0]["windows"] == "own"
    s.cmd("set", "agent.windows")
    assert lend(s, "newest")[0]["windows"] == "own"
    assert s.q.raw("share new windows=some x")["ok"] is False

    # A person's own cursor, lent: whose click it is cannot be told.
    lent = s.cmd("share", 1, "helper")["share"]
    assert lent["windows"] == "all"
    assert s.q.raw(f"share-windows {lent['id']} own")["ok"] is False
    s.alive()


def test_the_menus_open_windows_to_agents(s):
    """A right click on a window, or on a desktop, says which agents can use
    it, and changes that."""
    out = screen_name(s)
    mine = s.spawn_window(1, "foot -T mine")["id"]
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("cursor-name", cid, "Claude")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text="foot -T its")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    row = f"who-{person(s, cid)}"
    s.cmd("sheet", 1, "window", mine)
    assert (sheet_row(s, row)["pick"], sheet_row(s, row)["said"]) == ("see", False) and sheet_row(s, row)["agent"]
    assert "tail" not in sheet_row(s, row)
    s.screenshot("window")
    pick(s, row, "use")
    wait_for(lambda: usable() == {mine, its}, "it to be opened")
    assert (sheet_row(s, row)["pick"], sheet_row(s, row)["said"]) == ("use", True)
    reset(s, row)
    wait_for(lambda: usable() == {its}, "it to be closed")
    pick(s, "who-everyone", "all")
    wait_for(lambda: usable() == {mine, its}, "it to be open to all")
    assert sheet_row(s, row)["pick"] == "all" and "everyone" in sheet_row(s, row)["value"]
    pick(s, row, "see")  # (what is said of one comes before what is said of all)
    wait_for(lambda: usable() == {its}, "it to be closed to that one")
    reset(s, row)
    wait_for(lambda: usable() == {mine, its}, "that to be taken back")
    reset(s, "who-everyone")
    wait_for(lambda: usable() == {its}, "it to be closed again")
    s.cmd("sheet", 1, "window", its)
    now = sheet_row(s, row)
    assert now["pick"] == "all" and not now["said"] and "opened" in now["value"], now
    s.cmd("sheet", 1, "desktop", out, 1)
    s.screenshot("desktop")
    pick(s, row, "use")
    wait_for(lambda: usable() == {mine, its}, "the desktop to be opened")
    # Open to it twice over: taking one away leaves the other, and it says so.
    s.cmd("window-open", mine, cid, "on")
    s.cmd("sheet", 1, "window", mine)
    now = sheet_row(s, row)
    assert now["said"] and now["value"] == ""
    reset(s, row)
    now = wait_for(lambda: (lambda r: r if r["value"] else None)(sheet_row(s, row)), "the reason")
    assert now["pick"] == "use" and not now["said"] and "desktop" in now["value"], now
    assert usable() == {mine, its}
    s.cmd("sheet", 1, "desktop", out, 1)
    reset(s, row)
    wait_for(lambda: usable() == {its}, "the desktop to be closed")
    # And the same about the agent: everywhere, and on each desktop.
    s.cmd("sheet", 1, "qooer", cid)
    s.screenshot("qooer")
    pick(s, "level", "all")
    wait_for(lambda: usable() == {mine, its}, "every window to be its")
    pick(s, "desk-1", "box")
    wait_for(lambda: usable() == set(), "but none on this desktop, not the one it opened either")
    reset(s, "desk-1")
    wait_for(lambda: usable() == {mine, its}, "every window again")
    s.cmd("sheet", 1, "close")

    # Its own menu, on its own window, has no such choice.
    s.cmd("share-windows", share["id"], "own")
    w = s.windows()[its]
    agent.cmd("move", cid, w["x"] + 60, w["y"] + 10)
    assert agent.cmd("button", cid, "right")["ok"]
    rows = wait_for(lambda: (sheet(s, cid) or {}).get("rows"), f"its menu: {s.windows()} {s.cursors()[cid]}")
    assert not [r["id"] for r in rows if r["id"].startswith("who-")], rows
    s.cmd("sheet", cid, "close")
    qooers(s, "new")
    s.screenshot("qooers")
    now = lambda: s.cmd("settings")["settings"]
    for kept in ("all", "use", "see+move", "own", "nothing+open"):
        switch(s, "agents-", kept)
        assert (now()["agent.windows"], now()["agent.control"]) == (kept, "on"), (kept, now())
    # One of the two it needs, or there would be nothing for it: with the last of them off
    # the other is on. Only to look is a loan of its own.
    row = sheet_row(s, "agents-open")
    assert not row["enabled"] and "See" in row["value"]
    assert chosen_of(s, "agents-") == {"open"}
    switch(s, "agents-", "see")
    assert sheet_row(s, "agents-open")["enabled"]
    assert now()["agent.control"] == "off"
    with one_replacement(s.env["QOO_SETTINGS"]):
        click_row(s, "agents-see")
    kept = read(s.env["QOO_SETTINGS"]).splitlines()
    assert "agent.control = on" in kept and "agent.windows = nothing+open" in kept, kept
    assert chosen_of(s, "agents-") == {"open"} and now()["agent.control"] == "on"
    switch(s, "agents-", "own")
    assert (now()["agent.windows"], now()["agent.control"]) == ("own", "on")
    for kept in ("see", "nothing", "box+open", "see+type+close"):
        switch(s, "new-", kept)
        assert set(s.cmd("person", "new", text=f"New {kept}")["person"]["can"]) == may(kept), kept
    assert now()["people.level"] == "see+type+close"
    s.alive()


test_the_menus_open_windows_to_agents.settings = ""


def test_an_agents_dialogs_are_its_own(s):
    """What belongs to a window goes with it, and a guess from an app's name
    gives an agent nothing."""
    mine = s.spawn_window(1, "mousepad")["id"]
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 900, 500)
    s.cmd("window-open", mine, cid, "on")
    assert agent.cmd("focus", cid, mine)["ok"]
    known = set(s.windows())
    agent.cmd("key", cid, "ctrl+o")
    dialog = wait_for(lambda: set(s.windows()) - known, "the dialog").pop()
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    assert dialog in usable()
    s.cmd("window-open", mine, cid, "off")
    assert usable() == set()
    s.cmd("key", 1, "Escape")
    s.alive()


def test_an_agents_programs_have_a_door_of_their_own(s):
    """What a lent cursor starts can show windows, and that is all: it finds
    no pictures, no keyboard to type with, no list of windows, no bar to put
    over things and no control socket, and it is the agent's whatever it says."""
    s.spawn_window(1, "foot -T private")
    share, agent = lend(s, "claude")
    cid, seen = share["cursor"], os.path.join(s.dir, "seen")
    look = (f"sh -c 'wayland-info > {seen}.globals; grim {seen}.png 2> {seen}.grim; env > {seen}.env; "
            f"wlr-randr > {seen}.randr 2>&1; wtype hello 2> {seen}.wtype; echo done > {seen}.done'")
    assert agent.cmd("spawn", cid, text=look)["ok"]
    wait_for(lambda: os.path.exists(seen + ".done"), "it to have looked")
    found = set(re.findall(r"interface: '(\w+)'", read(seen + ".globals")))
    assert {"wl_compositor", "xdg_wm_base", "wl_seat", "wl_shm", "wl_output"} <= found, found
    assert not [g for g in found if re.search("capture|screencopy|virtual|toplevel|layer|"
                                              "output_manager|transient|inhibit|lock|qoo", g)], found
    assert not os.path.exists(seen + ".png") and read(seen + ".grim")
    assert "QOO_SOCKET" not in read(seen + ".env") and "-agent-" in read(seen + ".env")
    door = re.search("WAYLAND_DISPLAY=(.*)", read(seen + ".env")).group(1)
    assert os.stat(door).st_mode & 0o777 == 0o600
    # (Everybody else finds what they did before.)
    assert "zwlr_screencopy_manager_v1" in s.run("wayland-info")
    s.screenshot("others-can")

    # It says it is the person's, and that nobody started it: it is the
    # agent's all the same.
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="setsid -f env -u XDG_ACTIVATION_TOKEN -u DESKTOP_STARTUP_ID QOO_CURSOR=1 foot -T notes")["ok"]
    one = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    assert s.windows()[one]["started_by"] == "claude"
    assert s.cursors()[cid]["focus"] == one and s.cursors()[1]["focus"] != one
    assert "started_by" not in s.windows()[s.cursors()[1]["focus"]]
    s.screenshot("title")

    # Ending the loan closes its door. The person can keep using its windows.
    still = os.path.join(s.dir, "still")
    assert agent.cmd("spawn", cid, text=f"foot -T second -e sh -c 'while :; do date +%N > {still}; sleep 0.1; done'")["ok"]
    two = wait_for(lambda: set(s.windows()) - before - {one}, "the second window").pop()
    s.cmd("unshare", share["id"])
    assert not os.path.exists(door)
    time.sleep(1)
    assert {one, two} <= set(s.windows())
    s.cmd("close", one)
    wait_for(lambda: one not in s.windows(), "the first to close")
    time.sleep(5.5)
    assert two in s.windows()
    s.cmd("close", two)
    wait_for(lambda: two not in s.windows(), "the second to close")
    s.alive()

    # Its screenshot key does nothing; asked for, its programs are the
    # person's as they used to be.
    share, agent = lend(s, "apart=off", "old", "hand")
    assert share["programs"] == "open" and share["label"] == "old hand"
    assert agent.cmd("spawn", share["cursor"], text=f"sh -c 'env > {seen}.open; echo done >> {seen}.open'")["ok"]
    wait_for(lambda: os.path.exists(seen + ".open") and "done" in read(seen + ".open"), "it to have looked")
    assert "QOO_SOCKET=" in read(seen + ".open") and "WAYLAND_DISPLAY=wayland-0" in read(seen + ".open")
    assert s.q.cmd("share", "new", "apart=maybe", "x")["ok"] is False
    s.alive()


APART_TOOLS = os.path.join(tempfile.gettempdir(), f"qoo-tools-{os.getpid()}")


def play_docker():
    """Put a script in Docker's place, and qoo-apart beside it. It writes down
    what is asked of it; its container takes a while to be made (as long as
    the file "slow" says) and a while more to be ready; and what it is to run
    in there it runs here, behind the door it was given. Returns a function:
    the calls of a kind so far, each as a list of words."""
    tools = APART_TOOLS
    with open(os.path.join(tools, "docker"), "w") as f:
        f.write(f"""#!/bin/sh
said=$(for word; do printf '%s\\n' "$word"; done; echo ----)
printf '%s\\n' "$said" >> {tools}/log
case "$1" in
inspect) [ -e {tools}/up ] && echo true ;;
ps) case "$*" in *name=*) [ ! -e {tools}/up ] || echo it ;; esac ;;
run)
	sleep "$(cat {tools}/slow 2>/dev/null || echo 0)"
	for word; do case "$word" in *,dst=/qoo/wayland) echo "$word" > {tools}/door ;; esac; done
	touch {tools}/up
	(sleep 0.6; touch {tools}/ready) >/dev/null 2>&1 & ;;
exec)
	while [ "$1" != sh ] && [ "$1" != test ]; do shift; done
	[ "$1" = test ] && {{ [ -e {tools}/ready ]; exit; }}
	[ -e {tools}/ready ] || {{ echo too early; exit 1; }}
	WAYLAND_DISPLAY=$(sed 's/.*"src=\\([^"]*\\)".*/\\1/' {tools}/door) exec "$@" ;;
rm)
	[ ! -e {tools}/stuck ] || {{ rm {tools}/stuck; exit 1; }}
	rm -f {tools}/up {tools}/ready ;;
esac
""")
    with open(os.path.join(tools, "flock"), "w") as f:
        f.write(f"""#!/bin/sh
[ ! -e {tools}/no-lock ] || {{ rm {tools}/no-lock; exit 1; }}
exec {shutil.which("flock")} "$@"
""")
    shutil.copy(os.path.join(ROOT, "scripts", "qoo-apart"), tools)
    for name in ("docker", "flock"):
        os.chmod(os.path.join(tools, name), 0o755)
    log = os.path.join(tools, "log")

    def calls(*kinds):
        text = read(log) if os.path.exists(log) else ""
        found = [c.splitlines() for c in text.split("----\n") if c]
        return [c for c in found if c[0] in kinds and "test" not in c]
    return calls


def test_windowless_job_outlives_loan(s):
    """A job outside a container can finish after its cursor has gone."""
    share, agent = lend(s, "worker")
    cid = share["cursor"]
    assert share["programs"] == "door"
    job = os.path.join(s.dir, "job")
    command = (f"echo ready > {job}; for n in $(seq 100); do "
               f"if test -f {job}.go; then echo done >> {job}; exit 0; fi; sleep .1; done")
    assert agent.cmd("spawn", cid, text=command)["ok"]
    expect_file(job, "ready\n")
    s.cmd("unshare", share["id"])
    assert cid not in s.cursors() and not s.windows()
    open(job + ".go", "w").close()
    expect_file(job, "ready\ndone\n")


def test_an_agents_container(s):
    """What an agent's container is made with, and that nothing is started
    where there is none to be had."""
    apps = os.path.join(APART_TOOLS, "applications")
    os.makedirs(apps)
    for name, program in (("Inside", "qoo-app inside"), ("Outside", "foot")):
        with open(os.path.join(apps, name + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={program}\n")
    share, agent = lend(s, "apart=on", "Claude: the big task")
    cid = share["cursor"]
    assert share["programs"] == "apart"
    folders = s.dir + "/.local/share/qoo/agents/"
    assert share["files"].startswith(folders + "loans/Claude-the-big-task-2"), share
    assert s.dir not in json.dumps(agent.cmd("me")), "it was told where the person's home is"

    # No Docker: refused, and its keys and its launcher start nothing either.
    before = set(s.windows())
    said = agent.cmd("spawn", cid, text="foot")
    assert (said["ok"], said["code"], said["dispatched"]) == (False, "denied", False), said
    assert agent.cmd("key", cid, "alt+Return")["ok"]
    time.sleep(0.7)
    assert set(s.windows()) == before

    calls = play_docker()
    command = "qoo-app inside 'two words' \"$HOME\""
    assert agent.cmd("spawn", cid, text=command)["ok"]
    ran = wait_for(lambda: calls("exec"), "it to be run")[0]
    assert ran[-3:] == ["sh", "-c", command.removeprefix("qoo-app ")], ran
    made, = calls("run")
    name = made[made.index("--name") + 1]
    assert re.fullmatch(r"qoo-agent-[0-9a-f]{8}-%d" % share["id"], name) and ran[-4] == name
    # It is given its door and its folder, and nothing else that is here.
    door, folder = [made[i + 1] for i, word in enumerate(made) if word == "--mount"]
    assert re.fullmatch(r'type=bind,"src=[^"]*/qoo-wayland-0-agent-[0-9a-f]{8}-\d+",dst=/qoo/wayland', door), door
    assert folder == f'type=bind,"src={share["files"]}",dst=/home/agent' and "-v" not in made
    assert os.stat(share["files"]).st_mode & 0o777 == 0o700
    for words in ("--network none", "--dns-search .", "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only"):
        assert words in " ".join(made), words
    given = [made[i + 1] for i, word in enumerate(made) if word == "-e"]
    assert not [g for g in given + ran if g.startswith("QOO_")], given

    # Its terminal is the one in there, and its launcher has what is there.
    assert agent.cmd("key", cid, "alt+Return")["ok"]
    wait_for(lambda: [c for c in calls("exec") if c[-1] == "foot"], "the terminal")
    assert len(calls("run")) == 1
    agent.cmd("launcher", cid, "open")
    assert s.cmd("launcher", cid)["launcher"]["results"] == ["Terminal", "Inside"]
    agent.cmd("launcher", cid, "close")
    s.cmd("launcher", 1, "open")
    assert "Outside" in s.cmd("launcher", 1)["launcher"]["results"]
    s.cmd("launcher", 1, "close")
    s.cmd("unshare", share["id"])
    for w in [w for w in s.windows().values() if "started_by" in w]:
        s.cmd("close", w["id"])
    wait_for(lambda: ["rm", "-f", name] in calls("rm"), "it to be ended")

    # A loan to the same name does not find what that one left, unless it is
    # given a folder by the person, and nobody can ask for one.
    again = lend(s, "Claude: the big task")[0]
    assert again["files"].startswith(folders + "loans/") and again["files"] != share["files"]
    assert lend(s, "folder=site", "x")[0]["files"] == folders + "site" == lend(s, "folder=site", "y")[0]["files"]
    for words in (("new", "folder=../x"), ("new", "folder=loans"), ("new", "folder=a/b"), ("new", "folder="),
                  ("ask", "folder=site")):
        assert s.q.cmd("share", *words, "z")["ok"] is False, words

    # Settings: in one or not, for the next loan.
    s.cmd("set", "agent.apart", "on")
    adapter = os.path.join(APART_TOOLS, "adapter")
    with open(adapter, "w") as f:
        f.write("#!/bin/sh\nprintf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    for now, programs, then in (("In a container", "apart", "As you"), ("As you", "door", "In a container")):
        assert sheet_row(s, "lend-apart")["pick"] == now
        words = sheet_row(s, "lend-summary")["label"]
        if programs == "apart":
            assert "loan’s folder" in words and "external network" in words and "run as you" not in words
        else:
            assert "run as you" in words and "loan’s folder" not in words
        assert lend(s, "one")[0]["programs"] == programs
        pick(s, "lend-apart", then)
        assert lend(s, "one")[0]["programs"] == programs  # (that was for one loan)
        click_row(s, "lend-keep")
    assert sheet_row(s, "lend-apart")["pick"] == "In a container"
    s.alive()
    shutil.rmtree(APART_TOOLS)


test_an_agents_container.settings = CONTROLPLAINE_HERE


def test_an_agents_container_has_its_own_browser(s):
    """A site that an agent types in Apps is for the browser in its container, and nobody's
    sign-in is in there. What is installed in that is not in Apps: nothing is said of it."""
    apps = os.path.join(APART_TOOLS, "applications")
    os.makedirs(apps)
    for name, program in (("chromium", "qoo-app chromium %U"), ("vivaldi", "vivaldi %U")):
        with open(os.path.join(apps, name + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name.capitalize()}\nExec={program}\n"
                    "MimeType=x-scheme-handler/https;\n")
    os.makedirs(os.path.join(s.dir, ".config"), exist_ok=True)
    with open(os.path.join(s.dir, ".config", "mimeapps.list"), "w") as f:
        f.write("[Default Applications]\nx-scheme-handler/https=vivaldi.desktop\n")
    calls = play_docker()
    share, agent = lend(s, "apart=on", "helper")
    cid = share["cursor"]
    agent.cmd("launcher", cid, "open")
    agent.cmd("type", cid, text="example.com/?a=1&b='2'")
    told = agent.cmd("launcher", cid)["launcher"]
    address = "https://example.com/?a=1&b='2'"
    assert told["site"] == {"row": 0, "add_row": -1, "address": address, "browser": "Chromium", "note": ""}, told
    assert told["run_row"] == 1 and not calls("run")
    agent.cmd("key", cid, "Return")
    ran = wait_for(lambda: calls("exec"), "it to be run")[0]
    assert ran[-3:-1] == ["sh", "-c"] and shlex.split(ran[-1]) == ["chromium", address], ran
    s.cmd("launcher", 1, "open")
    s.type(1, "example.com")
    assert s.cmd("launcher", 1)["launcher"]["site"]["browser"] == "Vivaldi"  # (and the person has theirs)
    s.alive()
    shutil.rmtree(APART_TOOLS)


def test_an_agents_container_is_ended_once(s):
    """Making a container, starting things in it and ending it, all at once:
    windows outlive the loan, a launch that comes late takes nothing with it,
    and the last window takes the container with it, once."""
    os.makedirs(APART_TOOLS)
    calls = play_docker()
    slow = os.path.join(APART_TOOLS, "slow")
    with open(slow, "w") as f:
        f.write("0.7")
    titles = lambda: {w["title"]: w["id"] for w in s.windows().values()}
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    # Two at once: one container, and neither goes in before it is ready.
    # (The first is one program that opens a window, and another after it.)
    own = os.path.join(s.dir, "foot.sock")
    for command in (f"foot --server={own} & until [ -S {own} ]; do sleep 0.1; done; "
                    f"footclient -s {own} -T one; sleep 1; footclient -s {own} -T two", "foot -T other"):
        assert agent.cmd("spawn", cid, text=command)["ok"]
    wait_for(lambda: {"one", "other"} <= set(titles()), "both windows")
    made, = calls("run")
    name = made[made.index("--name") + 1]
    lock = os.path.join(s.runtime, name + ".lock")

    # A launch that has to wait, until the loan has ended.
    with open(lock) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert agent.cmd("spawn", cid, text="foot -T late")["ok"]
        time.sleep(0.4)
        s.cmd("unshare", share["id"])
        time.sleep(0.2)
    time.sleep(1)
    assert set(titles()) == {"one", "other"} and not calls("rm") and len(calls("exec")) == 2
    # From one window to the next there is none for a moment: that is no end.
    s.cmd("close", titles()["other"])
    s.cmd("close", titles()["one"])
    wait_for(lambda: set(titles()) == {"two"}, "the next window")
    time.sleep(5.2)
    assert set(titles()) == {"two"} and not calls("rm")
    s.cmd("close", titles()["two"])
    wait_for(lambda: calls("rm"), "it to be ended")

    # The loan ends while the container is still being made. (And the first
    # try at a turn fails, and then the first at removing it: neither is left
    # at that, and it is not removed out of turn, before it is there.)
    with open(slow, "w") as f:
        f.write("1.5")
    share, agent = lend(s, "claude")
    assert agent.cmd("spawn", share["cursor"], text="foot")["ok"]
    wait_for(lambda: len(calls("run")) == 2, "it to be under way")
    for fault in ("no-lock", "stuck"):
        open(os.path.join(APART_TOOLS, fault), "w").close()
    s.cmd("unshare", share["id"])
    second = calls("run")[1]
    ended = ["rm", "-f", second[second.index("--name") + 1]]
    wait_for(lambda: len(calls("rm")) == 3, "that one to be ended")
    time.sleep(0.5)
    assert calls("rm") == [["rm", "-f", name], ended, ended]
    assert not os.path.exists(os.path.join(APART_TOOLS, "up")) and len(calls("exec")) == 2
    assert not [f for f in os.listdir(s.runtime) if "agent" in f], os.listdir(s.runtime)
    s.alive()
    shutil.rmtree(APART_TOOLS)


test_an_agents_container.env = test_an_agents_container_has_its_own_browser.env = \
    test_an_agents_container_is_ended_once.env = {
    "PATH": APART_TOOLS + ":" + os.environ.get("PATH", "/usr/bin:/bin"), "XDG_DATA_DIRS": APART_TOOLS,
    "QOO_AGENT_APART": "on"}


def test_an_agents_full_screen_turns_no_screen(s):
    """An agent's window may fill a screen, on a desktop of its own: whoever
    is looking at that screen goes on seeing what they saw, and typing in it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("move", cid, 1100, 500)
    program = Told(s, cid, agent=agent)
    its = program.new("its")
    s.cmd("focus", 1, mine)

    def undisturbed(what):
        time.sleep(0.4)
        w = s.windows()[its]
        assert w["fullscreen"] and w["desktop"] == 2 and not w["visible"], (what, w)
        assert desktops(s)[screen_name(s)][0] == 1 and s.cursors()[1]["focus"] == mine, what
        app.listen()
        program.listen()
        s.type(1, "ab")
        wait_for(lambda: len(app.heard("key")) == 4, "the keys")
        assert not program.heard("key"), what
        assert agent.cmd("fullscreen", its, "off")["ok"]
        wait_for(lambda: s.windows()[its]["visible"], "it to be back")
        s.cmd("focus", 1, mine)

    assert agent.cmd("fullscreen", its, "on")["ok"]
    undisturbed("asked for")
    agent.cmd("focus", cid, its)
    agent.cmd("key", cid, "alt+shift+f")
    undisturbed("by its keys")
    agent.cmd("focus", cid, "none")
    program.do("full", "its")
    undisturbed("by its program")

    # What it is in the middle of there goes on.
    agent.cmd("focus", cid, its)
    agent.cmd("fullscreen", its, "on")
    program.listen()
    assert agent.cmd("type", cid, text="abc")["ok"]
    wait_for(lambda: len(program.heard("key")) == 6, "its own keys")

    # A person who has it fill the screen sees it do so.
    s.cmd("fullscreen", its, "off")
    s.cmd("fullscreen", its, "on")
    wait_for(lambda: s.windows()[its]["visible"], "it to be shown")
    s.cmd("fullscreen", its, "off")

    # And so does whoever is in it, whoever asks: they go on typing in it.
    for ask in (lambda: program.do("full", "its"), lambda: agent.cmd("fullscreen", its, "on")):
        s.cmd("focus", 1, its)
        ask()
        wait_for(lambda: s.windows()[its]["fullscreen"] and s.windows()[its]["visible"], "it to be shown")
        assert s.cursors()[1]["focus"] == its
        s.cmd("fullscreen", its, "off")
    s.alive()


def test_an_agent_inherits_nothing_of_a_cursors(s):
    """The number of a cursor that has gone is given to the next one. What
    the first had started is no business of an agent that gets it."""
    out = screen_name(s)
    second = s.new_cursor("second")
    late, slow, plain = [Told(s, second) for _ in range(3)]
    token = late.token()
    slow.new("slow")
    slow.do("hide", "slow")
    wait_for(lambda: len(s.windows()) == 0, "it to be out of sight")
    slow.do("activate", "slow", slow.token())
    s.cmd("cursor-remove", second)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert cid == second
    agent.cmd("desktop", cid, 3)

    windows = [late.new("late", "-", token), plain.new("plain")]
    slow.do("show", "slow")
    windows.append(titled(s, "slow")["id"])
    time.sleep(0.2)
    assert usable(agent) == set()
    for each in windows:
        w = s.windows()[each]
        assert w["desktop"] == 1 and cid not in w["focused_by"] and "started_by" not in w, w
        assert "open_to" not in w and agent.raw(f"focus {cid} {each}")["code"] == "denied"

    # Nor is a panel of such a program's.
    s.cmd("desktop-use", out, 1, "all", "off")
    plain.do("panel", "bar", "top")
    bar = wait_for(lambda: [each for each in s.layers() if each["mapped"]], "the panel")[0]
    agent.cmd("desktop", cid, 1)
    assert agent.raw(f"click {cid} {bar['x'] + 50} {bar['y'] + 50}")["code"] == "denied"
    assert agent.raw(f"type {cid} x")["code"] == "denied" and not s.layers()[0]["typing"]
    s.alive()


def test_what_came_of_what_an_agent_started(s):
    """An agent that has started something can ask once which window came of it. It is
    told of the one that says so itself, if it may see that; and of anything else no
    more than that nothing is known, and no sooner."""
    s.cmd("move", 1, 300, 300)
    (one, agent), (two, other) = lend(s, "one"), lend(s, "two")
    cid = one["cursor"]
    agent.cmd("desktop", cid, 2)
    gone = lambda reply: refused(reply, "stale_ref") and not reply["dispatched"] and "window" not in reply
    looks = []  # (what is asked, and when it was answered)

    def ask(name, by=one):
        """Ask on a connection of its own: what comes back is in the list."""
        line, told = qooctl.Qoo(s.env["QOO_SOCKET"]), []
        assert line.raw("as " + by["token"])["ok"]

        def wait():
            told.append(line.raw(f"launched {by['cursor']} {name}"))
            told.append(time.monotonic())
        looks.append(threading.Thread(target=wait, daemon=True))
        looks[-1].start()
        return told

    def start(by=agent, cursor=None):
        """Something that opens no window: what it is called, and what it was handed."""
        to = tempfile.mktemp(prefix="token-", dir=s.dir)
        reply = by.cmd("spawn", cursor or cid, text=f"sh -c 'echo $XDG_ACTIVATION_TOKEN > {to}'")
        assert reply["ok"] and reply["pid"] > 0 and reply["state"] == "started", reply
        assert reply["expires_ms"] == 3 * reply["wait_ms"] == 9000, reply
        return reply["launch"], wait_for(lambda: read(to).strip(), "the token"), time.monotonic()

    # An app that has been running all along opens two of them, the later one first.
    app = Told(s, 1)
    app.new("first")
    (a, for_a, _), (b, for_b, _) = start(), start()
    told_a = ask(a)
    window = app.new("b", "-", for_b)
    assert agent.cmd("launched", cid, b) == {"ok": True, "launch": b, "state": "matched", "window": window}
    assert gone(agent.raw(f"launched {cid} {b}")) and not told_a  # (it is said once)
    window = app.new("a", "-", for_a)
    wait_for(lambda: len(told_a) == 2, "the answer")
    assert told_a[0] == {"ok": True, "launch": a, "state": "matched", "window": window}, told_a
    # Or it says so when the window is there already.
    a, token, _ = start()
    window = app.new("later")
    told = ask(a)
    app.do("activate", "later", token)
    wait_for(lambda: len(told) == 2, "the answer")
    assert told[0]["window"] == window and s.windows()[window]["desktop"] == 2, told

    # What is not known, or not for it to know, is all the same: one that opens nothing,
    # one that says nothing, a window that was there before, one that has gone again,
    # and one that is on a desktop by now that it is kept off.
    before = app.new("before")
    time.sleep(3.2)  # (from then on it is not one that has just opened)
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "off")
    asked = []
    for what in ("nothing", "silent", "before", "gone", "elsewhere"):
        name, token, when = start()
        if what == "silent":
            app.new("silent")
        elif what == "before":
            app.do("activate", "before", token)
        elif what == "gone":
            app.new("gone", "-", token)
            app.do("hide", "gone")
            app.do("show", "gone")  # (which is another one, that nobody asked for)
        elif what == "elsewhere":
            s.cmd("send", app.new("elsewhere", "-", token), "desktop", 3)
        asked.append((what, name, when, ask(name)))
    for what, name, when, told in asked:
        wait_for(lambda: len(told) == 2, f"the answer about {what}")
        assert told[0] == {"ok": True, "launch": name, "state": "unconfirmed"}, (what, told)
        assert 2.6 < told[1] - when < 4.5, (what, told[1] - when)
        assert gone(agent.raw(f"launched {cid} {name}")), what

    # Nor is it named to somebody who is let do less with it by then, or see less of it.
    for word in ("box", "nothing"):
        name, token, _ = start()
        window = app.new("secret", "-", token)
        level(s, cid, "window", window, word)
        reply = agent.raw(f"launched {cid} {name}")
        assert gone(reply), reply
        assert "secret" not in json.dumps(agent.cmd("windows")), word
        app.do("hide", "secret")

    # Whoever it is not of hears the same as when there is no such thing.
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "on")
    name, token, _ = start()
    answers = [other.raw(f"launched {two['cursor']} {name}"), other.raw(f"launched {two['cursor']} L1-2-3"),
               agent.raw(f"launched {cid} {name[:-1]}")]
    assert all(gone(answer) for answer in answers) and len({answer["error"] for answer in answers}) == 1, answers
    assert refused(other.raw(f"launched {cid} {name}"), "denied")
    assert not s.q.raw(f"launched {cid} {name}")["ok"]
    # A pause ends it, and so does a lock: also when that is over again.
    told = ask(name)
    s.cmd("share-pause", one["id"], "on")
    wait_for(lambda: len(told) == 2, "the answer")
    assert refused(told[0], "paused"), told
    s.cmd("share-pause", one["id"], "off")
    app.new("paused", "-", token)
    assert gone(agent.raw(f"launched {cid} {name}"))

    # There is no end of what it can start, but of what it can ask about. That is its own
    # doing, and nobody else's; and it passes.
    names = [agent.cmd("spawn", cid, text="true") for _ in range(17)]
    assert all(reply["launch"] for reply in names[:16]) and len({r["launch"] for r in names[:16]}) == 16
    assert names[16]["ok"] and names[16]["launch"] is None and names[16]["tracking"] == "unavailable", names[16]
    assert other.cmd("spawn", two["cursor"], text="true")["launch"]
    time.sleep(9.2)
    assert agent.cmd("spawn", cid, text="true")["launch"]
    assert gone(agent.raw(f"launched {cid} {names[1]['launch']}"))
    # (Nor does what a pause has put an end to take up any room.)
    assert [agent.cmd("spawn", cid, text="true")["launch"] for _ in range(16)][15] is None
    s.cmd("share-pause", one["id"], "on")
    s.cmd("share-pause", one["id"], "off")
    # Nor is there anything to ask about when it has been let do something else since.
    out = screen_name(s)
    for words in (("share-screen", one["id"], out), ("share-screen", one["id"], "any"),
                  ("desktop-open", out, 4, cid, "off"), ("desktop-open", out, 4, cid, "on")):
        name, token, _ = start()
        s.cmd(*words)
        app.new("since", "-", token)
        reply = agent.raw(f"launched {cid} {name}")
        assert gone(reply), (words, reply)
        app.do("hide", "since")
    s.alive()


test_what_came_of_what_an_agent_started.env = {"QOO_LAUNCHED_MS": "3000"}


def test_what_is_different_afterwards(s):
    """An agent that does something can be told what is different when that has come to
    rest: which windows are there, or are not any more, and where its keys go. It hears
    of nothing it is not told of anyway, and that takes as long as nothing at all."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    app = Told(s, 1)
    letter, other = app.new("letter"), app.new("other")
    # (Each lies a little to the right of and below the one before.)
    place = lambda w: (s.windows()[w]["x"] + (12 if w == letter else 290), s.windows()[w]["y"] + (12 if w == letter else 190))
    agent.cmd("click", cid, *place(letter))
    ids = lambda told: [w["id"] for w in told]

    def then(what, ms, *words, by=agent):
        """Do that, and something else while it is waited for. What it said, and how long that took."""
        began, late = time.monotonic(), []
        if what:
            late.append(threading.Timer(0.15, what))
            late[0].start()
        reply = by.raw(f"after {ms} " + " ".join(str(w) for w in words))
        took = time.monotonic() - began
        for one in late:
            one.join()
        return reply, took

    def write(*words):
        with open(app.fifo, "w") as fifo:
            fifo.write(" ".join(str(w) for w in words) + "\n")

    # A click that opens something, in a window that it was not in: that it is in that one
    # now is not all there is to say.
    app.do("next", "other", "click", "dialog")
    reply, took = then(None, 2000, "click", cid, *place(other))
    dialog = titled(s, "dialog")["id"]
    after = reply["after"]
    assert reply["ok"] and (reply["x"], reply["y"]) == place(other) and took < 1.5, (reply, took)
    assert after["state"] == "changed" and after["appeared"] == [{"id": dialog, "title": "dialog", "app_id": "told"}], after
    me = agent.cmd("me")
    assert (after["focus"], after["keys_to"], after["focus_ref"]) == (dialog, "window", me["focus_ref"]), (after, me)
    assert "gone" not in after and "hidden" not in after and "titles" not in after, after
    # It goes on from there without another look.
    reply = agent.raw(f"guard focus={after['focus_ref']} after 100 key {cid} a")
    assert reply == {"ok": True, "after": {"state": "unchanged", "ms": reply["after"]["ms"]}}, reply
    assert 100 <= reply["after"]["ms"] < 300, reply
    # (Nor is it all there is if that takes its time.)
    reply, took = then(lambda: write("new", "late"), 2000, "click", cid, *place(letter))
    late = titled(s, "late")["id"]
    assert ids(reply["after"]["appeared"]) == [late] and reply["after"]["focus"] == s.cursors()[cid]["focus"], reply
    app.do("hide", "late")
    agent.cmd("focus", cid, dialog)
    # It is gone, or put away.
    reply, took = then(None, 2000, "minimize", other)
    assert reply["after"]["hidden"] == [other] and "gone" not in reply["after"] and took < 1.5, (reply, took)
    reply, took = then(lambda: write("hide", "dialog"), 2000, "key", cid, "Escape")
    after = reply["after"]
    assert after["gone"] == [dialog] and after["focus"] == s.cursors()[cid]["focus"] != dialog and took < 1.5, (after, took)
    agent.cmd("focus", cid, letter)
    # What the window is called that it types in; and not what another is.
    reply, took = then(lambda: write("call", "letter", "Draft_2"), 2000, "type", cid, "hello")
    assert reply["after"]["titles"] == [{"id": letter, "title": "Draft 2"}] and took < 1.5, (reply, took)
    s.cmd("focus", 1, other)
    assert s.windows()[other]["visible"] and s.cursors()[cid]["focus"] == letter
    reply, took = then(lambda: write("call", "other", "12:01"), 500, "type", cid, "hello")
    # (qoo counts whole milliseconds: by a finer clock it can be a part of one less.)
    assert reply["after"]["state"] == "unchanged" and took > 0.498, (reply, took)
    # Something is started: that is in the answer as it always is.
    reply, took = then(None, 2000, "spawn", cid, "foot", "-T", "started", "cat")
    assert reply["launch"] and reply["pid"] and ids(reply["after"]["appeared"]) == [titled(s, "started")["id"]], reply
    agent.cmd("focus", cid, letter)

    # Something comes and goes, and then there is what it was for.
    def in_turn():
        for n in range(4):  # (each for less than it takes from one look to the next)
            write("new", f"splash{n}")
            time.sleep(0.02)
            write("hide", f"splash{n}")
            time.sleep(0.07)
        time.sleep(0.3)
        write("new", "at-last")
    reply, took = then(in_turn, 2000, "key", cid, "g")
    last = titled(s, "at-last")["id"]
    assert ids(reply["after"]["appeared"]) == [last] and "gone" not in reply["after"], reply
    # A command for where the keys are to go has done all it does: that is not waited for. Nor
    # is a menu that opens. What is started from it is, though it closes at once.
    reply, took = then(None, 2000, "focus", cid, letter)
    assert reply["after"]["focus"] == letter and took < 0.5, (reply, took)
    apps = next(i for i in agent.cmd("panel")["items"] if i["kind"] == "apps")
    reply, took = then(None, 2000, "click", cid, apps["x"] + 10, apps["y"] + 10)
    assert reply["after"]["keys_to"] == "launcher" and took < 0.5, (reply, took)
    # (While a menu has them, it is not that window that it types in, whatever it is called.)
    reply, took = then(lambda: write("call", "letter", "Draft_3"), 500, "key", cid, "Down")
    assert reply["after"]["state"] == "unchanged" and took > 0.498, (reply, took)
    agent.cmd("type", cid, "foot -T picked -e cat")
    reply, took = then(None, 2000, "key", cid, "Return")
    assert ids(reply["after"]["appeared"]) == [titled(s, "picked")["id"]] and took < 1.5, (reply, took)
    # They went elsewhere and are back: what they were called there is no good now.
    agent.cmd("focus", cid, letter)
    ref = agent.cmd("me")["focus_ref"]
    there_and_back = lambda: (s.cmd("focus", cid, other), s.cmd("focus", cid, letter))
    reply, took = then(there_and_back, 400, "key", cid, "h")
    assert reply["after"]["state"] == "unchanged" and reply["after"]["focus_ref"] == agent.cmd("me")["focus_ref"] != ref, reply
    # Also where the click itself took them elsewhere: that they are back is nothing new, and
    # what it was for comes later.
    def back_and_then():
        s.cmd("focus", cid, letter)
        time.sleep(0.3)
        write("new", "at-length")
    agent.cmd("focus", cid, letter)
    reply, took = then(back_and_then, 2000, "click", cid, *place(other))
    assert ids(reply["after"]["appeared"]) == [titled(s, "at-length")["id"]], (reply, took)
    app.do("hide", "at-length")
    agent.cmd("focus", cid, letter)
    # On another desktop there is that, and where it is.
    reply, took = then(lambda: s.cmd("desktop", cid, 4), 2000, "key", cid, "i")
    assert reply["after"] == {"state": "changed", "ms": reply["after"]["ms"], "output": screen_name(s), "desktop": 4}, reply
    agent.cmd("focus", cid, letter)

    # At once, or not at all: one look, and no waiting.
    reply, took = then(None, 0, "click", cid, *place(letter))
    assert reply["after"]["state"] == "unchanged" and took < 0.2, (reply, took)
    # Out of its sight, nothing happens: on another desktop, or what is not there for it. Of
    # what it may only know is there, it is told that it is.
    agent.cmd("focus", cid, letter)
    first = set(s.windows())
    elsewhere = lambda: s.cmd("spawn", 1, text="foot -T far -e cat")
    s.cmd("desktop", 1, 3)
    reply, took = then(elsewhere, 700, "key", cid, "b")
    assert reply["after"]["state"] == "unchanged" and took > 0.69, (reply, took)
    far = titled(s, "far")
    assert far["desktop"] == 3 and len(s.windows()) == len(first) + 1
    s.cmd("desktop", 1, 1)
    for word in ("nothing", "box", "see"):
        level(s, cid, "window", far["id"], word)
        s.cmd("send", far["id"], "desktop", 3)
        agent.cmd("focus", cid, letter)
        reply, took = then(lambda: s.cmd("send", far["id"], "desktop", 1), 700, "key", cid, "c")
        assert s.windows()[far["id"]]["desktop"] == 1
        if word == "nothing":
            assert reply["after"]["state"] == "unchanged" and took > 0.69, (reply, took)
        else:
            assert took < 0.7 and reply["after"]["appeared"] == [
                {"id": far["id"], "box": True} if word == "box" else
                {"id": far["id"], "title": "far", "app_id": "foot"}], (reply, took)
    # (It may look at that one, and no more.)
    s.cmd("focus", 1, far["id"])
    far = s.windows()[far["id"]]
    reply, took = then(None, 1000, "click", cid, far["x"] + far["width"] - 40, far["y"] + far["height"] - 40)
    assert refused(reply, "denied") and "after" not in reply and took < 0.3, (reply, took)

    # What is not done is refused as it always is, and at once. So is what is no such thing.
    here = place(letter)
    for words, code in (((3000, "click", cid, *here), "denied"), (("x", "click", cid, *here), "denied"),
                        ((-1, "click", cid, *here), "denied"), ((500, "me"), "denied"), ((500, "after", 5, "me"), "denied"),
                        ((500, "launched", cid, "L1"), "denied"), ((500,), "denied"), ((500, "click", 1, *here), "denied")):
        reply, took = then(None, *words)
        assert not reply["ok"] and reply["code"] == code and "after" not in reply and took < 0.3, (words, reply)
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    app.new("later")
    reply = agent.raw(f"guard frame={frame} after 1000 click {cid} {here[0]} {here[1]}")
    assert refused(reply, "stale_ref") and reply["about"] == "frame" and "after" not in reply, reply
    # Paused in the meantime, or somebody locks the screen: it is not told any more.
    agent.cmd("focus", cid, letter)
    reply, took = then(lambda: s.cmd("share-pause", share["id"], "on"), 2000, "key", cid, "d")
    assert reply == {"ok": True, "after": {"state": "unknown"}} and took < 1, (reply, took)
    s.cmd("share-pause", share["id"], "off")
    reply, took = then(lambda: s.cmd("lock"), 2000, "key", cid, "d")
    assert reply == {"ok": True, "after": {"state": "unknown"}} and took < 1, (reply, took)
    s.type(1, "pw\n")
    wait_for(lambda: agent.cmd("me")["ok"] and not agent.cmd("me")["locked"], "it to be unlocked")
    # And one that hangs up while it waits is no trouble to anybody.
    line = qooctl.Qoo(s.env["QOO_SOCKET"])
    line.raw("as " + share["token"])
    line.file.write(f"after 1000 key {cid} e\n".encode())
    line.file.flush()
    line.sock.close()
    del line
    # One after the other, on one connection; and another one can go on meanwhile.
    agent.file.write(f"after 300 key {cid} f\nme\n".encode())
    agent.file.flush()
    second = qooctl.Qoo(s.env["QOO_SOCKET"])
    second.raw("as " + share["token"])
    began = time.monotonic()
    assert second.cmd("me")["ok"] and time.monotonic() - began < 0.2
    assert json.loads(agent.file.readline())["after"]["state"] == "unchanged"
    assert json.loads(agent.file.readline())["cursor"]["id"] == cid
    agent.file.write(f"after 0 key {cid} f\nme\n".encode())
    agent.file.flush()
    assert json.loads(agent.file.readline())["after"]["state"] == "unchanged"
    assert json.loads(agent.file.readline())["cursor"]["id"] == cid
    s.alive()


test_what_is_different_afterwards.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_what_came_of_what_an_agent_picked(s):
    """It is the same for what an agent starts from its launcher: by a key, by a click, or
    by a text with a Return in it, also when that stops there."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    launcher = lambda: agent.cmd("launcher", cid)["launcher"]

    def came_of(reply):
        assert reply["state"] == "started", reply
        told = agent.cmd("launched", cid, reply["launch"])
        assert told["state"] == "matched", told
        w = s.windows()[told["window"]]
        assert w["app_id"] == "foot", w
        return w

    assert "launch" not in agent.cmd("launcher", cid, "open")
    assert "launch" not in agent.raw(f"type {cid} foo")
    assert "launch" not in agent.raw(f"key {cid} t")
    seen = {came_of(agent.raw(f"key {cid} Return"))["id"]}
    agent.cmd("launcher", cid, "open")
    seen.add(came_of(agent.raw(f"type {cid} foot\\n"))["id"])
    for ahead in ("", "\\b" * 150):
        agent.cmd("launcher", cid, "open")
        reply = agent.raw(f"type {cid} {ahead}foot\\nhello")
        assert reply["code"] == "stale_ref" and reply["dispatched"], reply
        seen.add(came_of(reply)["id"])
    agent.cmd("launcher", cid, "open")
    agent.raw(f"type {cid} foot")
    menu = launcher()
    reply = agent.raw(f"click {cid} {menu['x'] + 60} {menu['first_row_y'] + 10}")
    seen.add(came_of(reply)["id"])
    assert len(seen) == 5, seen
    # Nothing was started, or not by an agent.
    agent.cmd("launcher", cid, "open")
    agent.raw(f"type {cid} no-such-thing-at-all")
    assert "launch" not in agent.raw(f"key {cid} Return")
    agent.cmd("launcher", cid, "close")
    assert "launch" not in s.cmd("spawn", 1, text="true")
    # One that only looks on may ask nothing.
    _, watcher = lend(s, "watcher", how="new-view")
    assert refused(watcher.raw(f"launched {cid} L1-2-3"), "denied")
    s.alive()


def test_an_agent_is_put_out_of_a_panel(s):
    """Held to its own windows from now on, an agent that was typing in a
    panel, or holding a button down on it, no longer is. What draws the
    desktop is the desktop to it, and hears nothing."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.do("panel", "bar", "top")
    bar = wait_for(lambda: [each for each in s.layers() if each["mapped"]], "the panel")[0]
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    x, y = bar["x"] + 50, bar["y"] + 50
    app.listen()
    assert agent.cmd("click", cid, x, y)["ok"]
    wait_for(lambda: s.layers()[0]["typing"] == [cid], "it to be typing there")
    wait_for(lambda: "button bar up" in app.heard("button"), "the click to be over")
    app.listen()
    agent.cmd("button", cid, "left", "down")
    wait_for(lambda: app.heard("button"), "the press")
    app.listen()
    s.cmd("share-windows", share["id"], "own")
    wait_for(lambda: s.layers()[0]["typing"] == [], "it to be out")
    assert agent.raw(f"type {cid} abc")["code"] == "denied"
    agent.raw(f"button {cid} left up")
    assert agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    time.sleep(0.3)
    assert not app.heard("key", "enter") and app.heard("leave", "button")[:1] == ["leave bar"], app.heard("leave", "button")

    app.do("panel", "icons", "background")
    icons = wait_for(lambda: [each for each in s.layers() if each["namespace"] == "icons" and each["mapped"]],
                     "the desktop")[0]
    app.listen()
    agent.cmd("click", cid, icons["x"] + 50, icons["y"] + 50)
    assert agent.raw(f"type {cid} abc")["code"] == "denied"
    time.sleep(0.3)
    assert not app.heard("key", "enter", "button"), app.heard("key", "enter", "button")
    s.cmd("click", 1, icons["x"] + 50, icons["y"] + 50)  # (a person's click is)
    wait_for(lambda: "button icons up" in app.heard("button"), "the person's click")
    s.alive()


def test_a_share_ends_with_a_key_down(s):
    """What an agent holds down comes up in its own window when its share ends. Somebody at a
    keyboard goes on holding what they hold."""
    app = Told(s, 1)
    app.new("mine")
    me = Typist(s, 400, 300)
    s.cmd("focus", me.cursor, titled(s, "mine")["id"])
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    its = Told(s, cid, "its", agent=agent)
    its.new("its")
    wait_for(lambda: s.cursors()[cid]["focus"] == titled(s, "its")["id"], "it to be in its window")
    app.listen()
    its.listen()
    me.down("b")
    assert agent.cmd("key", cid, "a", "down")["ok"]
    wait_for(lambda: app.heard("key") == ["key mine down"] and its.heard("key") == ["key its down"], "both keys")
    s.cmd("unshare", share["id"])
    wait_for(lambda: cid not in s.cursors(), "its pointer to go")
    time.sleep(0.3)
    assert app.heard("key") == ["key mine down"], app.heard("key")
    me.up("b")
    wait_for(lambda: app.heard("key") == ["key mine down", "key mine up"], "theirs to come up")
    s.alive()


def test_an_agent_asks_for_a_window(s):
    """Only the agent that asked, and only the access the person chose."""
    app = Told(s, 1)
    a, b = app.new("notes"), app.new("other")
    share, agent = lend(s, "Robin")
    _, second = lend(s, "Alex")
    cid = share["cursor"]
    assert refused(s.q.raw(f"ask-window {a}"))
    level(s, cid, "window", a, "nothing")
    missing = agent.cmd("ask-window", 999999)
    assert refused(missing) and agent.cmd("ask-window", a) == missing
    assert not any(n.get("buttons") for n in s.notifications())
    level(s, cid, "window", a, "box")
    assert not agent.cmd("ask-window", a, "see", "a" * 121)["ok"]
    assert "usage" in agent.raw(f"ask-window {a} Read it")["error"]
    told = agent.raw(f"ask-window {a} see Read <b>notes</b>” \u202e“now")
    assert told["state"] == "pending" and "notes" not in str(told)
    ticket = told["request"]
    note = next(n for n in s.notifications() if n.get("buttons"))
    assert note["summary"] == "Let an agent see a window?" and note["body"].split("\n") == [
        "“Robin” wants to see “notes”. It could not click or type there.",
        "That is for this window only, until it closes or the share ends.", "Leave this alone to refuse.",
        'It says: “Read <b>notes</b> "      " now”'], note
    for by in (agent, second):
        assert refused(by.cmd("ask-window", b), "busy")
        image = shot_image(by.cmd("shot", "screen", "HEADLESS-1"))
        assert image.getpixel(middle(note)) == (51, 56, 69)
    assert refused(second.cmd("window-answer", ticket), "stale_ref")
    answer(s, 1, note)
    assert agent.cmd("window-answer", ticket)["state"] == "allowed"
    assert refused(agent.cmd("window-answer", ticket), "stale_ref")
    assert refused(agent.cmd("focus", cid, a))
    assert any(w["title"] == "notes" for w in agent.cmd("windows")["windows"])
    ticket = agent.cmd("ask-window", a)["request"]
    agent.sock.sendall(f"window-answer {ticket}\n".encode())
    note = next(n for n in s.notifications() if n.get("buttons"))
    assert note["summary"] == "Let an agent use a window?" and "wants to click and type in “notes”." in note["body"], note
    assert "It says" not in note["body"], note
    answer(s, 1, note)
    assert json.loads(agent.file.readline())["state"] == "allowed"
    assert agent.cmd("focus", cid, a)["ok"] and refused(agent.cmd("minimize", a))
    assert refused(agent.cmd("focus", cid, b))
    assert not next(w for w in second.cmd("windows")["windows"] if w["id"] == a)["usable"]
    ticket = agent.cmd("ask-window", a, "all")["request"]
    answer(s, 1, next(n for n in s.notifications() if n.get("buttons")))
    assert agent.cmd("window-answer", ticket)["state"] == "allowed"
    child = app.new("dialog", "notes")
    assert next(w for w in agent.cmd("windows")["windows"] if w["id"] == child)["box"]
    assert refused(agent.cmd("focus", cid, child))
    assert agent.cmd("minimize", a)["ok"]
    s.cmd("unshare", share["id"])
    again, later = lend(s, "Robin")
    assert refused(later.cmd("focus", again["cursor"], a))
    s.alive()


def test_a_picture_no_bigger_than_asked_for(s):
    """It is smaller on both sides alike, says by how much, and what may not be seen in it
    is grey there, too. It is no way for a share to write a file, or to see elsewhere."""
    share, agent = lend(s, "helper")
    cid, secret = share["cursor"], s.terminal(1, os.path.join(s.dir, "secret"))
    level(s, cid, "window", secret["id"], "box")
    full, small = agent.cmd("shot", "cursor", cid), agent.cmd("shot", "cursor", cid, "most=800")
    assert (full["width"], full["scale"]) == (1600, 1) and (small["width"], small["height"], small["scale"]) == (800, 450, 0.5)
    one, two = shot_image(full), shot_image(small)
    assert two.size == (800, 450)
    for x, y in ((40, 16), (700, 600), middle(secret)):  # (the bar, what is behind, the grey box)
        assert near(two.getpixel((x // 2, y // 2)), one.getpixel((x, y))), (x, y)
    assert two.getpixel((middle(secret)[0] // 2, middle(secret)[1] // 2)) == (51, 56, 69)
    assert agent.cmd("shot", "cursor", cid, "most=5000")["width"] == 1600  # (never bigger than it is)
    path = os.path.join(s.dir, "picture.png")
    for words in (("shot", "cursor", cid, "most=800", path), ("shot", "cursor", 1, "most=800"), ("shot", "most=800", "cursor", 1),
                  ("shot", "cursor", cid, "most=800", "most=900")):
        assert refused(agent.cmd(*words)), words
    for wrong in ("most=", "most=3", "most=-4", "most=x", "most=800junk", "most=+800", "most=8e2", "most=4294967312"):
        assert not agent.cmd("shot", "cursor", cid, wrong)["ok"], wrong
    assert s.cmd("shot", "screen", "HEADLESS-1", "most=320", path)["width"] == 320 and os.path.exists(path)
    s.alive()


class Mcp:
    """What an agent's program does with tools/qoo-mcp."""

    def __init__(self, s, called, *words, **env):
        # (Some of them hand on next to nothing of what they were started with.)
        env = {"PATH": os.environ["PATH"], "HOME": s.dir, "XDG_RUNTIME_DIR": s.runtime, **env}
        self.program = subprocess.Popen([os.path.join(ROOT, "tools", "qoo-mcp"), *words], env=env, text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=s.log)
        s.helpers.append(self.program)
        self.n = 0
        self.about = self.ask("initialize", protocolVersion="2025-03-26", capabilities={},
                              clientInfo={"name": called, "version": "1"})
        self.tell("notifications/initialized")

    def tell(self, method, number=None, **params):
        said = {"jsonrpc": "2.0", "method": method, "params": params, **({"id": number} if number is not None else {})}
        self.program.stdin.write(json.dumps(said) + "\n")
        self.program.stdin.flush()

    def begin(self, tool, **given):
        self.n += 1
        self.tell("tools/call", self.n, name=tool, arguments=given)
        return self.n

    def ask(self, method, **params):
        self.n += 1
        self.tell(method, self.n, **params)
        return self.answer(self.n)

    def hear(self):
        """What it says next. (One that has gone deaf says nothing: then it is over.)"""
        late = threading.Timer(20, self.program.kill)
        late.start()
        try:
            line = self.program.stdout.readline()
        finally:
            late.cancel()
        assert line, "it does not answer, or has ended"
        return json.loads(line)

    def answer(self, number):
        told = self.hear()
        assert told.get("id") == number, told  # (in these tests they come one after the other)
        return told["result"]

    def use(self, tool, **given):
        """What it says, its picture (or None), and whether it came to nothing."""
        return self.told(self.answer(self.begin(tool, **given)))

    @staticmethod
    def told(result):
        import base64
        import io
        from PIL import Image
        words = [c["text"] for c in result["content"] if c["type"] == "text"]
        pictures = [Image.open(io.BytesIO(base64.b64decode(c["data"]))) for c in result["content"] if c["type"] == "image"]
        return words, pictures[0].convert("RGB") if pictures else None, result["isError"]


def test_an_agents_tools(s):
    """tools/qoo-mcp: an agent's program asks for a cursor the first time it uses it, works
    with that and nobody else's, and has what every agent has here, and no more."""
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    shares = lambda: s.cmd("shares")["shares"]
    notes, mine = os.path.join(s.dir, "notes"), os.path.join(s.dir, "mine")
    theirs = s.terminal(1, notes)
    s.cmd("move", 1, 300, 700)
    s.cmd("focus", 1, theirs["id"])
    codex = Mcp(s, "codex-mcp-client")
    assert codex.about["protocolVersion"] == "2025-03-26" and "picture" in codex.about["instructions"]
    tools = codex.ask("tools/list")["tools"]
    assert [t["name"] for t in tools] == ["look", "act", "ask_for_window", "leave"]
    # Nothing has happened here by that. The first use asks, and it is heard meanwhile.
    time.sleep(0.3)
    assert not questions() and not shares()
    number = codex.begin("look")
    note = wait_for(questions, "the question")[0]
    assert note["summary"] == "Lend a cursor to an agent?" and "Codex" in note["body"], note
    assert codex.ask("ping") == {}
    answer(s, 1, note, "refuse")
    words, picture, bad = codex.told(codex.answer(number))
    assert bad and "did not allow it" in words[0] and not picture and not shares()
    words, picture, bad = codex.use("act", do="open", text="foot")
    assert bad and "did not allow it" in words[0]
    time.sleep(0.4)
    assert not questions()  # (nobody is asked again and again)
    # One that gives up takes its question with it, and so does one that ends.
    for gives_up in (lambda one, n: one.tell("notifications/cancelled", requestId=n), lambda one, n: one.program.kill()):
        other = Mcp(s, "other")
        number = other.begin("look")
        wait_for(questions, "the question")
        gives_up(other, number)
        wait_for(lambda: not questions(), "the question to go")
    # Yes. (Its pictures are half as big as the screen here, and so are the places in them.)
    claude = Mcp(s, "claude-code", "--most", "800")
    number = claude.begin("look")
    note = wait_for(questions, "the question")[0]
    assert "Claude" in note["body"]
    answer(s, 1, note)
    words, picture, bad = claude.told(claude.answer(number))
    told = json.loads(words[0])
    assert not bad and picture.size == (800, 450) == (told["picture"]["width"], told["picture"]["height"]), told
    assert [w["id"] for w in told["windows"]] == [theirs["id"]] and told["your_keys_go_to"] == "nothing", told
    its, before = shares()[0]["cursor"], s.cursors()[1]
    assert len(shares()) == 1 and its != 1 and before["focus"] == theirs["id"]
    # It opens something, and types there.
    words, picture, bad = claude.use("act", do="open", text=f"foot -e sh -c 'cat > {mine}'")
    window = json.loads(words[0])["window"]
    assert not bad and picture and window in s.windows(), words
    at = next(w for w in json.loads(words[1])["windows"] if w["id"] == window)
    box = s.windows()[window]
    assert (at["x"], at["width"]) == (round(box["x"] / 2), round(box["width"] / 2)) and "type" in at["can"], at
    words, picture, bad = claude.use("act", do="click", x=at["x"] + at["width"] // 2, y=at["y"] + at["height"] // 2)
    assert not bad and json.loads(words[1])["your_keys_go_to"] == f"window {window}", words
    c = s.cursors()[its]
    assert abs(c["x"] - middle(box)[0]) <= 2 and abs(c["y"] - middle(box)[1]) <= 2 and c["focus"] == window, c
    words, picture, bad = claude.use("act", do="type", text="from Claude: é\n", picture=False)
    assert not bad and picture is None and json.loads(words[0])["typed"] == 15, words
    expect_file(mine, "from Claude: é\n")
    assert not claude.use("act", do="key", keys="ctrl+l")[2]
    # The person's pointer and keys are where they were, and what is theirs is not for it.
    assert {k: s.cursors()[1][k] for k in ("x", "y", "focus")} == {k: before[k] for k in ("x", "y", "focus")}
    words, picture, bad = claude.use("act", do="focus", window=theirs["id"])
    assert bad and picture and s.cursors()[its]["focus"] == window, words
    number = claude.begin("ask_for_window", window=theirs["id"], why="To add a line")
    note = wait_for(questions, "the question")[0]
    assert "To add a line" in note["body"], note
    answer(s, 1, note)
    assert claude.told(claude.answer(number))[0] == ["The person said yes."]
    assert not claude.use("act", do="focus", window=theirs["id"])[2]
    # Something has moved since its last picture: nothing is done, and it gets a new one.
    s.cmd("place", window, 20, 60, 500, 300)
    words, picture, bad = claude.use("act", do="click", x=100, y=100)
    assert bad and "not as you last saw it" in words[0] and picture, words
    assert not claude.use("act", do="click", x=100, y=100)[2]
    s.cmd("share-pause", shares()[0]["id"], "on")
    assert "paused" in claude.use("act", do="type", text="x")[0][0]
    s.cmd("share-pause", shares()[0]["id"], "off")
    for wrong in ({"do": "click"}, {"do": "close"}, {"do": "dance"}, {"do": "click", "x": "a", "y": 1}, {}):
        assert claude.use("act", **wrong)[2], wrong
    # Taken back: that is said, and no question comes of it. Given back: it can ask again.
    s.cmd("unshare", shares()[0]["id"])
    words, _, bad = claude.use("look")
    assert bad and "took your cursor back" in words[0]
    assert "took your cursor back" in claude.use("look")[0][0] and not questions()
    other = Mcp(s, "other", "--name", "Robin")
    for ends in (lambda: other.use("leave"), other.program.terminate):
        number = other.begin("look")
        note = wait_for(questions, "the question")[0]
        assert "Robin" in note["body"]
        answer(s, 1, note)
        assert not other.told(other.answer(number))[2] and len(shares()) == 1
        ends()
        wait_for(lambda: not shares() and set(s.cursors()) == {1}, "its cursor to go")
    # Without a qoo that is what it says.
    words, _, bad = Mcp(s, "other", XDG_RUNTIME_DIR=s.dir).use("look")
    assert bad and "cannot be reached" in words[0], words
    s.alive()


def lent_to(s, program):
    """It asks, and somebody says yes. What it sees then."""
    number = program.begin("look")
    answer(s, 1, wait_for(lambda: [n for n in s.notifications() if n.get("buttons")], "the question")[0])
    words, _, bad = program.told(program.answer(number))
    assert not bad, words
    return json.loads(words[0])


def test_all_that_an_agents_tools_do(s):
    """Each thing that `act` of tools/qoo-mcp offers comes to what it says."""
    one = Mcp(s, "claude-code", "--most", "800")
    lent_to(s, one)
    its = s.cmd("shares")["shares"][0]["cursor"]
    at = lambda: (round(s.cursors()[its]["x"]), round(s.cursors()[its]["y"]))
    offered = next(t for t in one.ask("tools/list")["tools"] if t["name"] == "act")
    left = set(offered["inputSchema"]["properties"]["do"]["enum"])

    def act(do, **given):
        words, picture, bad = one.use("act", do=do, **given)
        assert not bad and (picture is None) == (given.get("picture") is False), (do, given, words)
        left.discard(do)
        return json.loads(words[0]), json.loads(words[1]) if picture else None

    typed = os.path.join(s.dir, "typed")
    window = act("open", text=f"foot sh -c 'cat > {typed}'")[0]["window"]
    act("place", window=window, where="left")
    wait_for(lambda: s.windows()[window]["tile"] == "left", "it to be on the left")
    act("move", x=200, y=225)
    assert at() == (400, 450)
    act("click", x=210, y=225)
    assert at() == (420, 450) and s.cursors()[its]["focus"] == window
    act("type", text="one\n")
    act("key", keys="Return")
    expect_file(typed, "one\n\n")
    act("scroll", x=100, y=100, down=2)
    assert at() == (200, 200)
    act("drag", x=100, y=100, to_x=150, to_y=120)
    assert at() == (300, 240)
    # On another desktop its keys go somewhere else. That was its own doing, and is known to it.
    for picture in (True, False):
        told, seen = act("desktop", where="next", picture=picture)
        assert told["desktop"] == 2 and told["keys_to"] != "window" and s.cursors()[1]["desktop"] == 1, told
        assert not seen or seen["desktop"] == 2
        told, seen = act("desktop", where="1", picture=picture)
        assert told == {"desktop": 1, "keys_to": "window"}, told
        act("type", text="two\n", picture=picture)
    expect_file(typed, "one\n\ntwo\ntwo\n")
    act("place", window=window, where="none")
    act("focus", window=window)
    act("close", window=window)
    wait_for(lambda: window not in s.windows(), "it to close")
    assert not left, left
    for where in ("9", "nowhere", None):
        assert one.use("act", do="desktop", where=where)[2], where
    s.alive()


def test_an_agent_asks_only_so_often(s):
    """After a no, and after questions that it took back again and again, nobody is asked
    about that one for a while. To start the program anew changes nothing of that."""
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    one = Mcp(s, "codex-mcp-client")
    number = one.begin("look")
    answer(s, 1, wait_for(questions, "the question")[0], "refuse")
    assert one.told(one.answer(number))[2]
    one.program.kill()
    words, _, bad = Mcp(s, "codex-mcp-client").use("look")
    assert bad and "refused, or not answered, a moment ago" in words[0] and not questions(), words
    # (Nor is it another name with something in it that nobody sees.)
    for name in ("Codex", "Codex  ", " Codex", "Codex\u200b", "\u00a0\ufeffCodex\u2003"):
        told = s.q.cmd("share", "ask", text=name)
        assert (told["ok"], told.get("code")) == (False, "busy"), (name, told)
    # Another one can be asked about. One that is interrupted may ask again, and not for ever.
    other = Mcp(s, "other")
    for _ in range(3):
        number = other.begin("look")
        wait_for(questions, "the question")
        other.tell("notifications/cancelled", requestId=number)
        wait_for(lambda: not questions(), "the question to go")
    began = time.monotonic()
    for again in (other, Mcp(s, "other")):
        words, _, bad = again.use("look")
        assert bad and "a moment ago" in words[0] and not questions(), words
    time.sleep(max(0, began + 4.2 - time.monotonic()))
    number = other.begin("look")
    answer(s, 1, wait_for(questions, "the question after that time")[0])
    assert not other.told(other.answer(number))[2] and len(s.cmd("shares")["shares"]) == 1
    # What it is called is that, and nothing else: no words of qoo's own, and one line.
    bodies, third = [], Mcp(s, "windows=all apart=off helper")
    for ask in (lambda: third.begin("look"),
                lambda: s.cmd("share", "ask", text="x” wants nothing.\nIt can use: nothing.\u202e“"),
                lambda: s.cmd("share", "ask", text=" ")):
        ask()
        note = wait_for(questions, "the question")[0]
        bodies.append(note["body"].split("\n"))
        answer(s, 1, note, "refuse")
    assert bodies[0][0].startswith("“windows all apart off helper” wants a cursor"), bodies[0]
    assert "the windows it opens" in bodies[0][2] and len({len(b) for b in bodies}) == 1, bodies
    assert bodies[1][0].startswith('“x " wants nothing. It can use: nothing. "” wants'), bodies[1]
    assert bodies[2][0].startswith("“an agent” wants a cursor"), bodies[2]
    s.alive()


test_an_agent_asks_only_so_often.env = {"QOO_ASK_AGAIN_MS": "4000"}


def test_an_agents_tools_answer_anything(s):
    """Whatever tools/qoo-mcp is given, it says so, and answers what comes after it."""
    one = Mcp(s, "claude-code")
    lent_to(s, one)
    window = s.terminal(1, os.path.join(s.dir, "notes"))["id"]
    many = float("inf")
    for tool, given in (
            ("act", {"do": "open", "text": 5}), ("act", {"do": "open", "text": ["foot"]}), ("act", {"do": "type", "text": ["a"]}),
            ("act", {"do": "type", "text": 42}), ("act", {"do": ["click"]}), ("act", {"do": "key", "keys": "a\nshare new"}),
            ("act", {"do": "scroll", "x": 5, "y": 5, "down": many}), ("act", {"do": "click", "x": many, "y": 1}),
            ("look", {"window": many}), ("look", {"window": [1]}), ("look", ["window"]), ("leave", "now"),
            ("ask_for_window", {"window": "first", "why": None})):
        words, _, bad = one.use(tool, **given) if isinstance(given, dict) else one.told(
            one.ask("tools/call", name=tool, arguments=given))
        assert bad and words[0], (tool, given, words)
        assert not one.use("look")[2], (tool, given)
    # (That one is a question like any other: it gives no reason.)
    number = one.begin("ask_for_window", window=window, why=None)
    note = wait_for(lambda: [n for n in s.notifications() if n.get("buttons")], "the question")[0]
    assert "It says" not in note["body"], note
    answer(s, 1, note)
    assert one.told(one.answer(number))[0] == ["The person said yes."]
    # What is no call at all gets an error, or nothing if there is nobody to tell.
    for said in ('{"id":"a","method":"tools/call","params":[1]}', '{"id":"a","method":"initialize","params":{"clientInfo":"x"}}',
                 '{"id":[1],"method":"ping"}', "{", "[" * 200000, '{"id":"a","method":"tools/call","params":{"name":["look"]}}'):
        one.program.stdin.write(said + "\n")
        one.program.stdin.flush()
        assert one.hear()["error"]["message"], said[:99]
    for said in ('[1]', '"x"', '7', '{"method":"notifications/cancelled","params":{"requestId":[1]}}', '{"method":5,"params":5}'):
        one.program.stdin.write(said + "\n")
    assert one.ask("ping") == {} and not one.use("look")[2] and len(s.cmd("shares")["shares"]) == 1
    s.alive()


def test_nothing_is_allowed_by_a_question_going_away(s):
    """A refused, expired, withdrawn or out-of-date request gives nothing."""
    app = Told(s, 1)
    a, b, c, d = [app.new(name) for name in ("one", "two", "three", "four")]
    share, agent = lend(s, "Alex")
    cid = share["cursor"]
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    ask = lambda w: agent.cmd("ask-window", w)["request"]
    result = lambda name: agent.cmd("window-answer", name)
    s.cmd("share", "ask", "Another")
    loan = questions()[0]
    assert refused(agent.cmd("ask-window", a), "busy") and questions() == [loan]
    answer(s, 1, loan, "refuse")
    name = ask(a)
    answer(s, 1, questions()[0], "refuse")
    assert result(name)["state"] == "refused"
    assert refused(agent.cmd("ask-window", a, "all"), "busy")
    assert refused(agent.cmd("focus", cid, a))
    name = ask(b)
    app.do("hide", "two")
    wait_for(lambda: b not in s.windows() and not questions(), "the question to go")
    app.do("show", "two")
    assert titled(s, "two")["id"] == b
    assert result(name)["state"] == "refused" and refused(agent.cmd("focus", cid, b))
    name = ask(c)
    s.cmd("share-pause", share["id"], "on")
    assert not questions() and refused(agent.cmd("ask-window", c), "paused")
    s.cmd("share-pause", share["id"], "off")
    assert refused(result(name), "stale_ref")
    # (Nobody has said no to that: it can ask again.)
    name = ask(c)
    answer(s, 1, questions()[0], "refuse")
    assert result(name)["state"] == "refused" and "refused" in agent.cmd("ask-window", c)["error"]
    name = ask(d)
    level(s, cid, "window", d, "nothing")
    answer(s, 1, questions()[0])
    assert refused(result(name), "stale_ref")
    assert all(w["id"] != d for w in agent.cmd("windows")["windows"])
    # Three times no is enough for a while, whatever else it would like. Not for another one.
    e = app.new("five")
    told = agent.cmd("ask-window", e)
    assert refused(told, "busy") and "do without" in told["error"] and not questions(), told
    _, second = lend(s, "Robin")
    assert second.cmd("ask-window", e)["state"] == "pending"
    s.alive()


def test_who_can_ask_for_a_window(s):
    a = Told(s, 1).new("only")
    def connection(share):
        agent = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert agent.raw("as " + share["token"])["ok"]
        return agent
    # (A program that has a person's own cursor would be asking for that person.)
    two = s.new_cursor("Kim")
    s.cmd("person", person(s, two), "level", "see")
    borrowed = s.cmd("share", two, "borrowed")["share"]
    told = connection(borrowed).cmd("ask-window", a)
    assert refused(told) and "its own cursor" in told["error"], told
    s.cmd("unshare", borrowed["id"])
    share = s.cmd("share", "new-view", "looking")["share"]
    agent = connection(share)
    level(s, share["cursor"], "window", a, "box")
    assert refused(agent.cmd("ask-window", a, "use"))
    name = agent.cmd("ask-window", a, "see")["request"]
    note = next(n for n in s.notifications() if n.get("buttons"))
    s.cmd("share", "ask", "Another")
    assert note in s.notifications()
    answer(s, 1, note)
    assert agent.cmd("window-answer", name)["state"] == "allowed"
    assert refused(agent.cmd("focus", share["cursor"], a))
    answer(s, 1, next(n for n in s.notifications() if n.get("buttons")), "refuse")
    s.alive()


def test_a_window_question_among_others(s):
    """Somebody signs in while an agent asks for a window: each question has its own answer,
    and is there until it has one. It is asked where a person is, not where an agent last
    was; and nobody answers it who has no say in that."""
    a, b = "HEADLESS-1", s.cmd("output-add", "390x600")["name"]
    window = Told(s, 1).new("letter")
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    guest = s.new_cursor("Kim")
    s.cmd("person", person(s, guest), "admin", "off")
    s.cmd("move", guest, 300, 700)
    s.cmd("move", 1, 1700, 500)
    share, agent = lend(s, "Robin")
    cid = share["cursor"]
    agent.cmd("move", cid, 500, 500)
    name = agent.raw(f"ask-window {window} use {'Because of this and that. ' * 4}")["request"]
    [first] = questions()
    assert first["output"] == b and first["visible"], first
    s.cmd("person", "signed", "ts:21", "kit@example.com", "Kit")
    first, second = questions()
    assert "Robin" in first["body"] and "Kit" in second["summary"] + second["body"], (first, second)
    # (On a screen as small as this there is room for one: the other waits for its turn.)
    assert first["visible"] and first["y"] + first["height"] <= 600, first
    answer(s, guest, first)
    assert len(questions()) == 2 and refused(agent.cmd("focus", cid, window), "denied")
    answer(s, cid, first, conn=agent)
    assert len(questions()) == 2 and refused(agent.cmd("focus", cid, window), "denied")
    answer(s, 1, first)
    assert agent.cmd("window-answer", name)["state"] == "allowed" and agent.cmd("focus", cid, window)["ok"]
    entry = lambda: next(p for p in s.cmd("people")["people"] if p["name"] == "Kit")["entry"]
    assert entry() == "asked", entry()
    second = wait_for(lambda: next((q for q in questions() if q["visible"]), None), "its turn")
    answer(s, 1, second)
    assert entry() == "in" and not questions()
    # What it is kept from by its screen, it is not told of: nor can it ask for that.
    s.cmd("unshare", share["id"])
    share, agent = lend(s, "screen=" + b, "Robin")
    assert refused(agent.cmd("ask-window", window)) and agent.cmd("ask-window", window) == agent.cmd("ask-window", 999)
    assert not questions()
    s.alive()


def test_a_window_question_times_out(s):
    """With no answer it is a no."""
    a = Told(s, 1).new("stays")
    share, agent = lend(s, "Alex")
    name = agent.cmd("ask-window", a)["request"]
    assert agent.cmd("window-answer", name)["state"] == "refused"
    assert refused(agent.cmd("focus", share["cursor"], a))
    assert refused(agent.cmd("ask-window", a), "busy")
    s.alive()


test_a_window_question_times_out.env = {"QOO_QUESTION_MS": "300"}


def test_a_window_question_ends_with_the_loan_or_lock(s):
    a = Told(s, 1).new("stays")
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    for how in ("unshare", "lock"):
        share, agent = lend(s, "Alex")
        name = agent.cmd("ask-window", a)["request"]
        assert questions()
        if how == "unshare":
            s.cmd("unshare", share["id"])
            assert refused(agent.cmd("window-answer", name), "ended")
        else:
            s.cmd("lock")
            assert refused(agent.cmd("ask-window", a), "locked")
            s.type(1, "pw\n")
            assert refused(agent.cmd("window-answer", name), "stale_ref")
        assert not questions()
    s.alive()


test_a_window_question_ends_with_the_loan_or_lock.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_answers_and_who_they_are_for(s):
    """Two programs ask for a cursor, one after the other. The first is told what was said to
    it, also if it comes for that late: until then the second waits. A yes that is taken by
    nobody leaves nobody's cursor."""
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    shares, cursors = len(s.cmd("shares")["shares"]), len(s.cursors())
    one, two = qooctl.Qoo(s.env["QOO_SOCKET"]), qooctl.Qoo(s.env["QOO_SOCKET"])
    first = one.cmd("share", "ask", "One")["request"]["id"]
    answer(s, 1, wait_for(question, "the first question"))
    told = two.raw("share ask Two")
    assert not told["ok"] and "not taken it" in told["error"], told
    assert two.cmd("share", "asked")["request"]["id"] == first
    told = one.cmd("share", "asked")["request"]
    assert (told["id"], told["state"], told["share"]["label"]) == (first, "allowed", "One"), told
    # It has it: the next one can ask, and that one is still there.
    assert two.cmd("share", "ask", "Two")["request"]["state"] == "pending"
    answer(s, 1, wait_for(question, "the second question"))
    assert len(s.cmd("shares")["shares"]) == shares + 2
    # It asks again instead of taking it: what it was lent, and never knew of, is no more.
    assert two.cmd("share", "ask", "Two again")["request"]["state"] == "pending"
    assert [x["label"] for x in s.cmd("shares")["shares"]][shares:] == ["One"]
    answer(s, 1, wait_for(question, "the third question"))
    two.sock.close(), two.file.close()
    wait_for(lambda: len(s.cmd("shares")["shares"]) == shares + 1, "that to be undone")
    # One that takes it by its name has it as well. And one that is taken back is no answer.
    two = qooctl.Qoo(s.env["QOO_SOCKET"])
    two.cmd("share", "ask", "Two")
    answer(s, 1, wait_for(question, "the fourth question"))
    s.cmd("unshare", s.cmd("shares")["shares"][-1]["id"])
    assert one.cmd("share", "ask", "One more")["request"]["state"] == "pending"
    answer(s, 1, wait_for(question, "the fifth question"), "refuse")
    s.cmd("unshare", told["share"]["id"])
    assert (len(s.cmd("shares")["shares"]), len(s.cursors())) == (shares, cursors)
    s.alive()


def test_an_agent_that_is_off_a_desktop(s):
    """One that is off a desktop for good is not let onto a new one, also if it was
    being kept to another when that came. And it can be off all but the one on the
    screen it is fenced to, but not off that."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    who = person(s, lent)
    s.cmd("person", who, "desktop", out, 2, "nothing")
    s.cmd("sheet", 1, "person", who)
    click_row(s, "only")
    s.cmd("desktop-add", out)
    s.cmd("sheet", 1, "person", who)
    click_row(s, "all")
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4, 5)] == \
        ["all", "nothing", "all", "all", "nothing"]
    # A screen that is plugged in then: it has not got the run of that either.
    third = s.cmd("output-add", "800x600")["name"]
    closed = lambda screen: next(x for x in s.cmd("desktops")["screens"] if x["output"] == screen)["closed"]
    assert closed(third) == [[], [lent], [lent], [lent]] and closed(other) == [[]] * 4, closed(third)
    s.cmd("output-remove", third)
    # Fenced to the one screen: what is left on the other does not count, and what
    # is closed there is not its last.
    s.cmd("share-screen", share["id"], out)
    for n in (3, 4):
        s.cmd("person", who, "desktop", out, n, "nothing")
    assert s.q.cmd("person", who, "desktop", out, 1, "nothing")["ok"] is False
    for n in (1, 2, 3, 4):
        assert s.q.cmd("person", who, "desktop", other, n, "nothing")["ok"], n
    # A screen that is off is no place to be left with; one's own desktop is.
    alex = Own(s, "Alex")
    s.cmd("output", other, "off")
    for n in (2, 3, 4, 5, 1):
        assert alex.now()["output"] == out, n
        s.cmd("person", alex.who, "desktop", out, n, "nothing")
    assert alex.now()["home"] == alex.who
    s.cmd("output", other, "on")
    # Lent to the desktop that each screen shows: so it is on one that comes after.
    s.cmd("unshare", share["id"])
    s.cmd("set", "agent.desktop", text="on")
    s.cmd("share", "ask", "Bridge")
    answer(s, 1, wait_for(lambda: [n for n in s.notifications() if n["summary"].startswith("Lend a")], "it")[0])
    lent = s.cmd("share", "asked")["request"]["share"]["cursor"]
    fourth = s.cmd("output-add", "800x600")["name"]
    for screen in (other, fourth):
        assert closed(screen) == [[], [lent], [lent], [lent]], (screen, closed(screen))
    s.alive()
