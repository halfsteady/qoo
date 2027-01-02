"""Settings, appearance, key bindings and the Lend page."""
import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time

from support import (
    ROOT, qooctl, wait_for, read, expect_file, sheet, sheet_row, person, press, may, pick, row_in_view,
    click_row, qooers, chosen_of, desktop_names, desktops, desktops_of, near, Reopening, middle,
    infinite, screen_name, no_admin, Own, homes, one_replacement, Session, lend, plugged, answer,
    CONTROLPLAINE_HERE,
)


def test_a_click_is_for_the_row_that_was_there(s):
    """A click saves what was being typed in a field. That can bring a line or take one away, and
    the click is still for what was under the pointer, not for what has come there."""
    from PIL import Image
    pictures = os.path.join(s.dir, "Pictures")
    os.makedirs(pictures)
    for name in ("one", "two", "three", "four", "five"):
        Image.new("RGB", (64, 36), (90, 90, 90)).save(os.path.join(pictures, f"{name}.png"))
    now = lambda: s.cmd("settings")["settings"]["wallpaper"]
    said = lambda: next((r for r in sheet(s)["rows"] if "could not read" in r["label"]), None)
    at = lambda row: (row["x"] + row["width"] // 2, row["y"] + row["height"] // 2)

    def typed(path):
        click_row(s, "wallpaper")
        s.cmd("key", 1, "ctrl+a")
        s.type(1, path)

    def click(row):
        s.cmd("move", 1, *at(row))
        s.cmd("button", 1, "left")
    s.cmd("sheet", 1, "settings", "appearance")
    rows = {r["label"]: r["id"] for r in sheet(s)["rows"] if r["id"].startswith("picture-")}
    assert len(rows) == 5, rows
    # A file that is not there: a line says so, and all below it moves down.
    for name in ("two.png", "five.png", "one.png"):
        typed("~/Pictures/none.png")
        row = row_in_view(s, rows[name])
        assert row["visible"] and not said(), row
        click(row)
        assert now().endswith(f"/Pictures/{name}"), (name, now())
    # It is there again: the line goes, and all below it moves up.
    for name in ("two.png", "five.png"):
        typed("~/Pictures/none.png\n")
        assert said() and now() == "~/Pictures/none.png", now()
        typed("~/Pictures/four.png")
        click(row_in_view(s, rows[name]))
        assert not said() and now().endswith(f"/Pictures/{name}"), (name, now())
    # What they clicked has gone: then it was for nothing else.
    typed("~/Pictures/none.png\n")
    typed("~/Pictures/four.png")
    line = said()
    s.cmd("move", 1, line["x"] + 60, line["y"] + line["height"] - 6)
    s.cmd("button", 1, "left")
    assert not said() and now() == "~/Pictures/four.png", now()
    s.alive()


def test_settings_remove_keys(s):
    """Reach Remove from a field, and leave it without removing anything."""
    key = lambda name: s.cmd("key", 1, name)

    def focus(page, name):
        s.cmd("sheet", 1, "settings", page)
        for _ in range(len(sheet(s)["rows"])):
            key("Tab")
            now = sheet(s)
            row = now["rows"][now["selected"]]
            if row["id"] == name:
                assert row["visible"] and not row["tail"]["at"], row
                return
        raise AssertionError(name)

    desk = "desk-HEADLESS-1-2"
    focus("desktops", desk)
    s.type(1, "Work")
    key("Delete")
    assert len(desktop_names(s)) == 4 and sheet_row(s, desk)["value"] == "Work"
    for leave in ("Left", "Escape"):
        key("Right")
        assert sheet_row(s, desk)["tail"]["at"]
        key(leave)
        assert not sheet_row(s, desk)["tail"]["at"]
    key("Right")
    key("Tab")
    key("Up")
    assert not sheet_row(s, desk)["tail"]["at"]
    key("Return")
    assert desktop_names(s) == ["", "Work", "", ""]
    key("Right")
    s.type(1, "s")
    key("Return")
    assert desktop_names(s) == ["", "Works", "", ""]
    key("Right")
    key("Return")
    assert desktop_names(s) == ["", "", ""]
    assert not sheet_row(s, desk)["tail"]["at"]
    key("Return")
    assert len(desktop_names(s)) == 3

    focus("agents", "install-2")
    key("Right")
    assert sheet_row(s, "install-2")["tail"]["at"]
    click_row(s, "install-2")
    assert not sheet_row(s, "install-2")["tail"]["at"]
    key("End")  # the click put the caret inside the address
    key("Right")
    path = s.env["QOO_SETTINGS"]
    with one_replacement(path):
        key("Return")
    assert s.cmd("settings")["settings"]["installs"] == "1"
    kept = read(path).splitlines()
    assert "installs = 1" in kept and "install.1 = Here|http://127.0.0.1:1||" in kept, kept
    assert not any(line.startswith("install.2") for line in kept), kept


test_settings_remove_keys.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_compose_label_width(s):
    """The right modifier names need their ends, especially Cmd beside Ctrl."""
    sam = Own(s, "Sam", "820x1180", touch=True)
    s.cmd("person", sam.who, "admin", "on")
    for keys, width in (("mac", 820), ("qoo", 884)):
        s.cmd("person", sam.who, "shortcuts", keys)
        s.cmd("audience", sam.id, "size", f"{width}x1104+touch")
        sam.cmd("sheet", "settings", "input")
        row = sheet_row(s, "compose", sam.cursor)
        cells = {c["name"]: c for c in row["cells"]}
        assert all(min(c["height"], c["width"]) >= 40 for c in cells.values())
        for label, need in (("Right Option", 82), ("Right Cmd", 70)) if keys == "mac" else (("Right Super", 78),):
            assert cells[label]["width"] >= need, cells
        assert cells["Off"]["x"] >= row["x"] + 150  # leave room for the label and example
        sam.cmd("sheet", "close")


def test_touch_sheet_sizes(s):
    """A tablet keeps the wide Settings page and leaves room to tap, even after a resize."""
    sam = Own(s, "Sam", "820x1114@2", home=True, touch=True)
    c = sam.cursor
    s.cmd("person", sam.who, "admin", "on")
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    s.cmd("desktop-infinite", f"home:{sam.who}", 1, "off")
    window = s.spawn_window(c, "foot -T Notebook -w 300x180")["id"]

    def check():
        now = sheet(s, c)
        for tab in now.get("pages", []):
            assert min(tab["width"], tab["height"]) >= 40, tab
        for row in now["rows"]:
            if row["kind"] in ("choice", "field", "item", "snap"):
                assert row["height"] >= 40, row
            for box in row.get("cells", []) + ([row["tail"]] if "tail" in row else []):
                assert min(box["width"], box["height"]) >= 40, box
                for at, size in (("x", "width"), ("y", "height")):
                    assert row[at] <= box[at] <= row[at] + row[size] - box[size], row
        return now

    sam.cmd("sheet", "settings", "general")
    tablet = check()
    mod = sheet_row(s, "mod", c)
    assert all(p["x"] + p["width"] <= mod["x"] for p in tablet["pages"])
    assert mod["cells"][0]["x"] > mod["x"] + 150, mod  # choices beside the label
    # Same size and density, now with a mouse. Keep the unfinished field through both changes.
    click_row(s, "terminal", c)
    s.type(c, "foot")
    s.cmd("audience", sam.id, "size", "820x1114@2")
    assert sheet(s, c)["pages"][0]["height"] == 32
    assert sheet_row(s, "mod", c)["cells"][0]["height"] == 24
    s.cmd("audience", sam.id, "size", "820x1114@2+touch")
    check()
    assert sheet_row(s, "terminal", c)["value"] == "foot"
    sam.cmd("key", "Escape")
    sam.cmd("sheet", "person", robin)
    check()
    level = sheet_row(s, "level", c)
    assert level["cells"][0]["y"] >= level["y"] + 40, level  # below the label and its hint

    for size in ("820x1114@2+touch", "390x844@2", "390x320@2", "750x330@2"):
        s.cmd("audience", sam.id, "size", size)
        sam.cmd("sheet", "settings", "general")
        check()
        sam.cmd("sheet", "window", window)
        check()
        snaps = sheet_row(s, "snap", c)["cells"]
        assert len({cell["y"] for cell in snaps}) == 2, snaps
        sam.cmd("sheet", "running")
        check()
        assert "tail" in sheet_row(s, f"window-{window}", c)


def test_setting_label_stays_with_control(s):
    """The keyboard leaves room for the name of the field or choice being used."""
    sam = Own(s, "Sam", "390x750", home=True, touch=True)
    s.cmd("person", sam.who, "admin", "on")
    c = sam.cursor
    sam.cmd("sheet", "settings", "desktops")
    desk = "desk-HEADLESS-1-1"
    click_row(s, desk, c)
    s.type(c, "Studio")
    for width in (390, 320, 750):
        for height in (240, 260, 299, 300, 330):
            s.cmd("audience", sam.id, "size", f"{width}x{height}+touch")
            row = sheet_row(s, desk, c)
            assert row["visible"] and row["value"] == "Studio", (width, height, row)

    s.cmd("audience", sam.id, "size", "390x240+touch")
    sam.cmd("sheet", "settings", "general")
    tabs = sheet(s, c)["pages"]
    assert len(tabs) == 8 and all(p["height"] >= 40 for p in tabs)
    first = sheet_row(s, "shortcuts", c)
    sam.cmd("click", first["x"] + 25, first["y"] + 12)  # only the label is in view
    assert sheet_row(s, "shortcuts", c)["visible"]
    for key in ("Tab", "Up"):
        sam.cmd("key", key)
        now = sheet(s, c)
        assert now["selected"] >= 0 and now["rows"][now["selected"]]["visible"], now["selected"]
    assert sheet_row(s, "shortcuts", c)["visible"]
    sam.cmd("scroll-at", first["x"] + 25, first["y"] + 12, -12)
    sam.cmd("click", *middle(next(p for p in tabs if p["id"] == "desktops")))
    assert sheet(s, c)["page"] == "desktops"


def test_settings_paging(s):
    """After paging with the keyboard the selection is still in sight."""
    alex = Own(s, "Alex", "390x844")
    s.cmd("person", alex.who, "admin", "on")
    c = alex.cursor
    s.cmd("sheet", c, "settings", "general")
    s.cmd("key", c, "Down")
    for key in ("Page_Down", "Page_Down", "Page_Up", "Page_Up"):
        s.cmd("key", c, key)
        now = sheet(s, c)
        assert now["selected"] >= 0, key
        row = now["rows"][now["selected"]]
        assert row["visible"], (key, row)

    # A wheel can also leave a switch or a Remove button out of sight.
    # Enter must not activate one, even with the pointer in the margin.
    def scroll_away():
        box = sheet(s, c)
        alex.cmd("scroll-at", box["x"] + box["width"] - 8, box["y"] + box["height"] // 2, 24)

    alex.cmd("sheet", "settings", "desktops")
    alex.cmd("move", *middle(sheet_row(s, "all-infinite", c)))
    assert sheet(s, c)["selected"] >= 0
    scroll_away()
    assert not sheet_row(s, "all-infinite", c)["visible"]
    alex.cmd("key", "Return")
    assert infinite(s) is None

    alex.cmd("sheet", "settings", "desktops")
    desk = "desk-HEADLESS-1-1"
    click_row(s, desk, c)
    s.type(c, "Work")
    alex.cmd("key", "Right")
    assert sheet_row(s, desk, c)["tail"]["at"]
    scroll_away()
    assert not sheet_row(s, desk, c)["visible"] and not sheet_row(s, desk, c)["tail"]["at"]
    alex.cmd("key", "Right")
    assert sheet_row(s, desk, c)["visible"] and sheet_row(s, desk, c)["tail"]["at"]
    scroll_away()
    alex.cmd("key", "Return")
    assert desktop_names(s) == ["Work", "", "", ""]

    # Only help text fits at the bottom of this page. When the switch
    # comes back into view it should have the keyboard again.
    s.cmd("audience", alex.id, "size", "390x480")
    s.cmd("sheet", c, "settings", "windows")
    s.cmd("key", c, "Down")
    s.cmd("key", c, "Page_Down")
    assert sheet(s, c)["selected"] < 0 and not sheet_row(s, "fullscreen", c)["visible"]
    s.cmd("key", c, "Page_Up")
    now = sheet(s, c)
    assert now["selected"] >= 0 and now["rows"][now["selected"]]["id"] == "fullscreen"


def test_settings_page(s):
    """Settings: a page drawn by qoo, for the cursor that opened it. What is
    chosen takes effect at once and is kept for next time."""
    adapter = os.path.join(s.dir, "adapter")
    said = os.path.join(s.dir, "adapter.txt")
    with open(adapter, "w") as f:
        f.write(f"""#!/bin/sh
# Like the real one: with no task it lists them and waits for a number; it
# runs until it is told to stop or its input ends.
task=
case " $* " in *' -task '*) task=given ;; esac
if [ -z "$task" ]; then
    echo 'Choose a task on http://127.0.0.1:1' >&2
    echo '  1  demo/main' >&2
    echo '  2  other/side' >&2
    printf 'Task number (Enter to cancel) ' >&2
    read n || {{ echo no task selected >&2; exit 1; }}
    [ "$n" = stop ] && exit 0
    echo >&2
    echo "$n" > {said}.number
fi
echo "$QOO_SOCKET" > {said}.sock
printf '%s\\n' "$@" > {said}
echo waiting for the desk >&2
while read line; do
    [ "$line" = stop ] && {{ echo stop > {said}.end; exit 0; }}
done
echo eof > {said}.end
""")
    os.chmod(adapter, 0o755)

    def settings():
        return s.cmd("settings")["settings"]

    def page(name):
        box = next(p for p in sheet(s)["pages"] if p["id"] == name)
        s.cmd("move", 1, box["x"] + box["width"] // 2, box["y"] + box["height"] // 2)
        s.cmd("button", 1, "left")
        assert sheet(s)["page"] == name
        time.sleep(0.2)
        s.screenshot(f"settings-{name}")

    # It is in the launcher like an app.
    s.cmd("launcher", 1, "open")
    s.type(1, "settings\n")
    page_now = sheet(s)
    assert page_now["kind"] == "settings" and page_now["page"] == "general", page_now
    assert [p["id"] for p in page_now["pages"]] == \
        ["general", "appearance", "screens", "input", "desktops", "windows", "qooers", "about"]
    assert page_now["width"] == 880 and 0 < page_now["x"] and \
        page_now["x"] + page_now["width"] < 1600

    # General: a box is typed into and Enter keeps it.
    click_row(s, "terminal")
    s.type(1, "foot -T from-settings\n")
    wait_for(lambda: settings().get("terminal") == "foot -T from-settings", "the terminal to be kept")
    assert sheet_row(s, "terminal")["value"] == "foot -T from-settings"
    # The key for shortcuts, and when to lock: each shows all that it can be.
    assert sheet_row(s, "mod")["pick"] == "Alt"
    press(s, "mod", "Super")
    assert settings()["mod"] == "super" and sheet_row(s, "mod")["pick"] == "Super"
    press(s, "mod", "Alt")
    assert settings()["mod"] == "alt"
    assert sheet_row(s, "lock_after")["pick"] == "Never"
    press(s, "lock_after", "1 hour")
    assert settings()["lock_after"] == "60" and sheet_row(s, "lock_after")["pick"] == "1 hour"
    s.cmd("set", "lock_after", "7")
    s.cmd("sheet", 1, "settings", "general")
    assert sheet_row(s, "lock_after")["pick"] == "" and sheet_row(s, "lock_after")["value"] == "After 7 minutes"
    press(s, "lock_after", "Never")
    assert settings()["lock_after"] == "0"
    s.cmd("key", 1, "Escape")
    assert not s.cursors()[1]["launcher"]
    before = set(s.windows())
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - before, "a terminal from the new setting")
    win = new.pop()
    wait_for(lambda: s.windows()[win]["title"] == "from-settings", "the terminal that was asked for")

    # Mod+comma opens it too; the pages are down the side.
    s.cmd("key", 1, "alt+comma")
    assert sheet(s)["kind"] == "settings"
    page("desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "Work")
    s.cmd("key", 1, "Down")  # (moving on keeps what was typed, like Enter)
    wait_for(lambda: desktop_names(s) == ["", "Work", "", ""], "desktop 2 to be called Work")
    click_row(s, "add-HEADLESS-1")
    wait_for(lambda: len(desktop_names(s)) == 5, "a fifth desktop")
    click_row(s, "desk-HEADLESS-1-5", part="tail")
    wait_for(lambda: desktop_names(s) == ["", "Work", "", ""], "the fifth desktop to go")

    page("windows")
    assert sheet_row(s, "fullscreen")["on"] is True
    click_row(s, "fullscreen")
    assert sheet_row(s, "fullscreen")["on"] is False and settings()["fullscreen"] == "window"
    click_row(s, "fullscreen")
    assert settings()["fullscreen"] == "desktop"

    # Qooers: that is an app of its own. The rest about one of them is a menu:
    # a name, a colour, one fewer.
    def more(who):
        s.cmd("sheet", 1, "person", who)
        assert sheet(s)["kind"] == "menu"
    page("qooers")
    click_row(s, "qooers")
    me = person(s, 1)
    assert sheet(s)["kind"] == "qooers" and "you" in sheet_row(s, f"person-{me}")["value"]
    more(me)
    click_row(s, "rename")
    s.cmd("key", 1, "BackSpace")
    s.type(1, "Ann\n")
    wait_for(lambda: s.cursors()[1]["name"] == "Ann", "qooer 1 to be called Ann")
    was = s.cursors()[1]["color"]
    more(me)
    click_row(s, "colour")
    wait_for(lambda: s.cursors()[1]["color"] != was, "a new colour for qooer 1")
    assert settings()["qooer.1"] == "Ann|" + s.cursors()[1]["color"]
    assert "remove" not in [r["id"] for r in sheet(s)["rows"]]  # (nobody removes themselves)
    qooers(s, "new")
    click_row(s, "add")
    wait_for(lambda: len(s.cursors()) == 2, "a second qooer")
    more(person(s, max(s.cursors())))
    click_row(s, "remove")
    wait_for(lambda: len(s.cursors()) == 1, "the second qooer to go")

    # An agent is one of them. It can be paused and ended from here.
    lent = s.cmd("share", "new", "bot @ Studio")["share"]["cursor"]
    qooers(s, person(s, lent))
    row = sheet_row(s, f"person-{person(s, lent)}")
    assert row["label"] == "bot" and chosen_of(s, "level-") == may("own") and "from Studio" in row["value"], row
    more(person(s, lent))
    click_row(s, "pause")
    assert s.cursors()[lent]["shared"]["paused"] is True and sheet_row(s, "pause")["on"] is True
    click_row(s, "end")
    wait_for(lambda: lent not in s.cursors(), "the loan to end")

    # Agents: a Controlplaine install is added once, and asked for its tasks
    # whenever the desktop is to be lent.
    s.cmd("set", "agent.command", text=adapter)
    here = socket.create_server(("127.0.0.1", 0))
    address = f"http://127.0.0.1:{here.getsockname()[1]}"
    s.cmd("set", "agent.local", text=address)
    qooers(s)
    click_row(s, "lend")

    def ids():
        return [r["id"] for r in sheet(s)["rows"]]

    first = sheet_row(s, "install-1")  # (the one on this machine is there to start with)
    assert (first["label"], first["value"]) == ("This machine", address), first
    here.close()
    click_row(s, "new-name")
    s.type(1, "Studio")
    s.cmd("key", 1, "Tab")
    s.type(1, "studio, upstairs\n")  # (not an address: nothing is added)
    click_row(s, "add-install")
    assert "install-2" not in ids() and sheet_row(s, "new-server")["value"] == "studio, upstairs"
    click_row(s, "new-server")
    s.cmd("key", 1, "ctrl+a")
    s.type(1, "https://cp.example/\n")
    click_row(s, "add-install")
    second = sheet_row(s, "install-2")  # (added although nothing answers there to say who it is)
    assert (second["label"], second["value"]) == ("Studio", "https://cp.example"), second
    assert settings()["install.2"] == "Studio|https://cp.example||" and settings()["installs"] == "2"
    assert "did not answer" in sheet_row(s, "note")["label"]
    assert sheet_row(s, "new-name")["value"] == "" and sheet_row(s, "new-server")["value"] == ""

    # Lending: the install's adapter is started, lists its tasks and waits.
    # What is lent is said on the same page, and it is a step of its own.
    click_row(s, "lend-2")
    tasks = lambda: [r["label"] for r in sheet(s)["rows"] if r["id"].startswith("task-")]
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks the install has")
    assert sheet_row(s, "lend-may")["pick"] == "see+open" and sheet_row(s, "lend-desktop")["pick"] == "All of them"
    assert not sheet_row(s, "lend-go")["enabled"]
    assert "Every terminal" in sheet_row(s, "lend-summary")["label"]
    click_row(s, "task-2")
    s.screenshot("lend")
    assert sheet_row(s, "task-2")["on"] and sheet_row(s, "lend-go")["label"] == "Lend to other/side"
    rows = sheet(s)["rows"]
    assert [r["id"] for r in rows[-2:]] == ["lend-summary", "lend-go"]
    words = rows[-2]["label"]
    assert "Every terminal in other/side" in words and "open its own apps" in words, words
    assert "all desktops on all screens" in words and "run as you" in words, words
    assert not os.path.exists(said)  # (nothing is lent by choosing)
    # To look only: another adapter, started for that. The choice of a task
    # stands. All this is for this loan, and only kept if that is asked for.
    before = settings()
    pick(s, "lend-may", "see")
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks again")
    assert sheet_row(s, "task-2")["on"] and sheet_row(s, "lend-may")["pick"] == "see"
    words = sheet_row(s, "lend-summary")["label"]
    assert "can look at windows" in words and "Programs" not in words, words
    press(s, "lend-may", "see")  # (with neither there would be nothing for it)
    assert sheet_row(s, "lend-may")["pick"] == "nothing+open"
    row = sheet_row(s, "lend-may")
    assert not next(c for c in row["cells"] if c["name"] == "open")["enabled"] and "See" in row["value"]
    press(s, "lend-may", "open")
    assert sheet_row(s, "lend-may")["pick"] == "nothing+open"
    pick(s, "lend-may", "all")
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks once more")
    assert "control windows, and open its own apps" in sheet_row(s, "lend-summary")["label"]
    assert settings() == before
    config = s.env.get("XDG_CONFIG_HOME") or os.path.join(s.dir, ".config")
    path = os.path.join(config, "qoo", "settings")
    with one_replacement(path):
        click_row(s, "lend-keep")
    kept = read(path).splitlines()
    assert "agent.control = on" in kept and "agent.windows = all" in kept, kept
    assert settings()["agent.control"] == "on" and settings()["agent.windows"] == "all"
    assert not sheet_row(s, "lend-keep")["enabled"] and "Saved" in sheet_row(s, "lend-keep")["label"]
    s.cmd("set", "agent.windows")
    s.cmd("set", "agent.screen", "BROWSER")
    click_row(s, "back")
    click_row(s, "back")
    click_row(s, "lend")  # (from the start, it is as it usually is)
    click_row(s, "lend-2")
    wait_for(tasks, "the tasks for that screen")
    assert sheet_row(s, "lend-screen")["pick"] == "HEADLESS-1"
    assert settings()["agent.screen"] == "BROWSER"
    assert "no such screen" in s.q.cmd("share", "ask", "screen=BROWSER", "agent")["error"]
    click_row(s, "back")
    wait_for(lambda: "lend-2" in ids(), "the installs again")
    click_row(s, "lend-2")
    wait_for(tasks, "the tasks once more")
    click_row(s, "task-2")
    assert "all desktops on HEADLESS-1" in sheet_row(s, "lend-summary")["label"]
    assert not os.path.exists(said)
    click_row(s, "lend-go")
    expect_file(said + ".number", "2\n")  # (told on its input, not started again)
    expect_file(said, "-server\nhttps://cp.example\n-screen\nHEADLESS-1\n-control\n")
    assert read(said + ".sock").strip() == s.env["QOO_SOCKET"]
    assert settings()["install.2"] == "Studio|https://cp.example|other/side|"
    # Then it is the list again, with what the adapter says for as long as
    # nobody has come of it.
    row = wait_for(lambda: (lambda r: r if "waiting for the desk" in r["value"] else None)(sheet_row(s, "loan-2")),
                   "the page to show what the adapter says")
    assert row["label"] == "other/side  ·  Studio" and sheet_row(s, "drop-2")["label"] == "End it", row

    # Each install has its own: another can be asked meanwhile, and put down.
    click_row(s, "lend")
    assert not sheet_row(s, "lend-2")["enabled"]
    click_row(s, "lend-1")
    wait_for(tasks, "the other install's tasks")
    click_row(s, "back")
    wait_for(lambda: "lend-1" in ids() and not tasks(), "the other install put down")
    click_row(s, "back")
    assert sheet_row(s, "drop-2")["label"] == "End it"
    time.sleep(0.5)
    if os.path.exists(said + ".end"):
        os.remove(said + ".end")
    click_row(s, "drop-2")
    expect_file(said + ".end", "stop\n")
    assert "loan-2" not in ids()

    # Next time the install is asked afresh, and the task it was lent to
    # last is chosen already. The adapter runs for as long as qoo keeps
    # its input open, not just until it has started.
    os.remove(said + ".end")
    os.remove(said + ".number")
    click_row(s, "lend")
    click_row(s, "lend-2")
    wait_for(tasks, "its tasks again")
    assert sheet_row(s, "task-2")["value"] == "last time" and sheet_row(s, "task-2")["on"]
    click_row(s, "task-1")
    click_row(s, "lend-go")
    expect_file(said + ".number", "1\n")
    time.sleep(1.0)
    assert sheet_row(s, "drop-2")["label"] == "End it" and not os.path.exists(said + ".end")
    click_row(s, "lend")

    # Taking an install away stops what it was doing.
    click_row(s, "install-2", part="tail")
    wait_for(lambda: "install-2" not in ids(), "the install to go")
    expect_file(said + ".end", "stop\n")
    assert settings()["installs"] == "1" and "install.2" not in settings()

    # An install says who it is when it is added, and the Controlplaine on
    # this machine can be asked which ones it knows.
    def site(port, cpi, name, peers=()):
        root = os.path.join(s.dir, f"site-{port}")
        os.makedirs(os.path.join(root, "api", "federation"))
        with open(os.path.join(root, "api", "health"), "w") as f:
            json.dump({"ok": True, "installation": {"name": name, "icon": "bolt"},
                       "installation_id": cpi, "owner_features": ["send_v1", "qoo_v1"]}, f)
        with open(os.path.join(root, "api", "federation", "peers"), "w") as f:
            json.dump({"peers": [{"installation_id": c, "alias": a, "created_at": "x",
                                  "origin": f"http://127.0.0.1:{p}"} for a, c, p in peers]}, f)
        s.helpers.append(subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
             "--directory", root], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    site(8471, "cpi_here", "Here", [("Faraway", "cpi_far", 8472), ("Impostor", "cpi_other", 8472)])
    site(8472, "cpi_far", "Far Away Studio")
    time.sleep(0.5)
    s.cmd("set", "agent.local", text="http://127.0.0.1:8471")
    assert "suggest-1" not in ids()  # (nothing is asked until the person asks)
    click_row(s, "find")
    wait_for(lambda: [(r["label"], r["value"]) for r in sheet(s)["rows"] if r["id"].startswith("suggest-")] ==
             [("Add Faraway", "http://127.0.0.1:8472"), ("Add Impostor", "http://127.0.0.1:8472")],
             "the installs this machine's Controlplaine knows")
    # One that is not who the local Controlplaine says it is stays out.
    click_row(s, "suggest-2")
    wait_for(lambda: "not the install" in sheet_row(s, "note")["label"], "the impostor to be refused")
    assert "install-2" not in ids()
    click_row(s, "suggest-1")
    wait_for(lambda: "install-2" in ids(), "the install that was found")
    found = sheet_row(s, "install-2")
    assert (found["label"], found["value"]) == ("Faraway", "http://127.0.0.1:8472"), found
    assert settings()["install.2"] == "Faraway|http://127.0.0.1:8472||cpi_far"
    assert "suggest-1" not in ids()  # (it is in the list now; no need to offer it)
    # Typed with no name, it gets the name the install gives itself.
    click_row(s, "install-2", part="tail")
    wait_for(lambda: "install-2" not in ids(), "it to go again")
    click_row(s, "new-server")
    s.type(1, "http://127.0.0.1:8472\n")
    click_row(s, "add-install")
    wait_for(lambda: "install-2" in ids(), "the install typed in")
    assert sheet_row(s, "install-2")["label"] == "Far Away Studio"
    # Unencrypted is for this machine only.
    click_row(s, "new-server")
    s.type(1, "http://cp.example\n")
    click_row(s, "add-install")
    assert "Not added" in sheet_row(s, "note")["label"] and "install-3" not in ids()

    # About opens at the first changes, with the headings from this version.
    page("about")
    headers = [r["label"] for r in sheet(s)["rows"] if r["kind"] == "header"]
    assert headers[0].startswith("qoo ") and "What’s new" in headers[0], headers
    assert any(row["label"].startswith("•") for row in sheet(s)["rows"])
    assert sheet_row(s, "all-changes")["visible"] and "earlier" in ids()
    click_row(s, "earlier")
    assert "earlier" not in ids()
    assert any(r["label"].startswith("0.1.0") for r in sheet(s)["rows"])

    # Left and Right turn the pages; a second cursor has its own.
    s.cmd("key", 1, "Right")
    assert sheet(s)["page"] == "general"
    other = s.new_cursor()
    assert s.cmd("sheet", other, "settings", "windows")["open"]
    assert sheet(s, other)["page"] == "windows" and sheet(s)["page"] == "general"
    s.cmd("key", other, "Escape")
    assert sheet(s, other) is None and sheet(s)["kind"] == "settings"
    s.cmd("key", 1, "Escape")

    # All of it is in one file, to be read next time.
    assert not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout
    kept = read(path)
    assert "terminal = foot -T from-settings\n" in kept and "qooer.1 = Ann|" in kept and \
        "desktops.HEADLESS-1 = |Work||\n" in kept, kept
    s.alive()


test_settings_page.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_all_changes_in_about(s):
    """All of this version and every earlier one can be read, in order, without
    making a sheet as tall as the entire change log. No admin rights needed."""
    no_admin(s, 1)
    s.cmd("launcher", 1, "open")
    s.type(1, "what's new\n")
    assert sheet(s)["page"] == "about"
    entries = []
    headings = []
    for index in ("all-changes", "earlier"):
        click_row(s, index)
        outline = [r for r in sheet(s)["rows"] if r["id"] != "highlights"]
        headings.extend(r["label"] for r in outline)
        sections = [r for r in outline if r["kind"] == "item"]
        click_row(s, sections[0]["id"])
        seen = []
        visited = set()
        while True:
            rows = sheet(s)["rows"]
            first = next(r["label"] for r in rows if r["kind"] == "text")
            assert first not in visited, "Next returned to the same part"
            visited.add(first)
            assert rows[0]["visible"] and rows[0]["id"] == "sections"
            assert len(rows) < 32, len(rows)
            if not any(r["id"] == "previous" for r in rows):
                seen.extend(r["label"] for r in rows if r["kind"] == "header")
            entries.extend(r["label"] for r in rows if r["kind"] == "text")
            if rows[-1]["id"] != "next":
                break
            # Up from no selection wraps to the last button, including off-screen.
            s.cmd("key", 1, "Up")
            assert sheet_row(s, "next")["visible"]
            s.cmd("key", 1, "Return")
        assert seen == [r["label"] for r in sections]
        click_row(s, "sections")
        click_row(s, "highlights")

    source = read(os.path.join(ROOT, "CHANGELOG.md")).replace("*", "").replace("`", "").splitlines()
    assert headings == [line.lstrip("# ") for line in source if line.startswith("##")]
    # Compare all the words, including subitems and the ends of long paragraphs.
    expected = [line.replace("  - ", "    ◦  ", 1) if line.startswith("  - ") else
                line.replace("- ", "•  ", 1) if line.startswith("- ") else line
                for line in source if line and not line.startswith("#")]
    assert entries == expected, "each bullet must wrap as a single paragraph"
    s.alive()


def test_appearance(s):
    """Settings → Appearance: the background (a style, or a picture found in
    the usual places or typed), the clock, the size of the pointers."""
    from PIL import Image
    pictures = os.path.join(s.dir, "Pictures")
    os.makedirs(pictures)
    Image.new("RGB", (320, 180), (200, 40, 40)).save(os.path.join(pictures, "red.png"))
    Image.new("RGB", (4000, 2400), (40, 60, 200)).save(os.path.join(pictures, "blue.jpg"), quality=95)
    with open(os.path.join(pictures, "notes.jpg"), "w") as f:
        f.write("not a picture at all\n")
    with open(os.path.join(pictures, "words.txt"), "w") as f:
        f.write("nor this\n")
    settings = lambda: s.cmd("settings")["settings"]
    spot = 800, 600
    dusk = s.pixel("dusk", *spot)

    s.cmd("sheet", 1, "settings", "appearance")
    page = sheet(s)
    assert page["page"] == "appearance", page
    styles = [r["id"] for r in page["rows"] if r["id"].startswith("backdrop-")]
    assert styles[:3] == ["backdrop-dusk", "backdrop-ocean", "backdrop-forest"] and len(styles) == 8
    assert sheet_row(s, "backdrop-dusk")["on"] and not sheet_row(s, "backdrop-forest")["on"]
    # The pictures that are pictures, by what is in them and not their names.
    found = {r["label"]: r["id"] for r in page["rows"] if r["id"].startswith("picture-")}
    assert sorted(found) == ["blue.jpg", "red.png"], found

    # A style: at once, behind the page, and kept.
    click_row(s, "backdrop-forest")
    assert settings()["backdrop"] == "forest" and sheet_row(s, "backdrop-forest")["on"]
    assert not sheet_row(s, "backdrop-dusk")["on"]
    forest = s.pixel("forest", 60, 600)  # (beside the page)
    r, g, b = forest
    assert g > r and g > b, forest
    click_row(s, "backdrop-mist")
    assert min(s.pixel("mist", 60, 600)) > 120

    # A picture from the list: a JPEG far bigger than the screen...
    click_row(s, found["blue.jpg"])
    assert settings()["wallpaper"].endswith("/Pictures/blue.jpg")
    assert near(s.pixel("blue", 60, 600), (40, 60, 200), by=12)
    assert sheet_row(s, found["blue.jpg"])["on"] and not sheet_row(s, "backdrop-mist")["on"]
    # ...a PNG...
    click_row(s, found["red.png"])
    assert near(s.pixel("red", 60, 600), (200, 40, 40), by=4)
    # ...and one typed, with ~ for home.
    click_row(s, "wallpaper")
    s.cmd("key", 1, "ctrl+a")  # (the click is somewhere inside the path)
    s.type(1, "~/Pictures/blue.jpg\n")
    wait_for(lambda: near(s.pixel("typed", 60, 600), (40, 60, 200), by=12), "the typed picture")
    assert settings()["wallpaper"] == "~/Pictures/blue.jpg"
    # A file that is no picture: the style shows, and the page says why.
    click_row(s, "wallpaper")
    s.cmd("key", 1, "ctrl+a")  # (the click is somewhere inside the path)
    s.type(1, "~/Pictures/notes.jpg\n")
    wait_for(lambda: min(s.pixel("unreadable", 60, 600)) > 120, "the style to show instead")
    assert any("could not read" in r["label"] for r in sheet(s)["rows"])
    assert sheet_row(s, "backdrop-mist")["on"]
    # Choosing a style puts the picture away.
    click_row(s, "backdrop-dusk")
    assert settings()["wallpaper"] == "" and settings()["backdrop"] == "dusk"
    assert sheet_row(s, "wallpaper")["value"] == ""
    s.cmd("key", 1, "Escape")
    assert s.pixel("dusk-again", *spot) == dusk

    # The clock: 12 hours, no date.
    clock = lambda: next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    wide = clock()["width"]
    s.cmd("sheet", 1, "settings", "appearance")
    assert sheet_row(s, "clock")["pick"] == "0 to 23" and sheet_row(s, "clock_date")["on"]
    click_row(s, "clock_date")
    assert settings()["clock_date"] == "off" and not sheet_row(s, "clock_date")["on"]
    wait_for(lambda: clock()["width"] < wide - 40, "the date to go from the bar")
    short = clock()["width"]
    press(s, "clock", "am and pm")
    assert settings()["clock"] == "12" and sheet_row(s, "clock")["pick"] == "am and pm"
    wait_for(lambda: clock()["width"] > short + 8, "am or pm in the bar")
    s.screenshot("twelve")
    press(s, "clock", "0 to 23")
    click_row(s, "clock_date")
    # (Kept as chosen, not forgotten: the config file may say otherwise.)
    assert settings()["clock"] == "24" and settings()["clock_date"] == "on"
    wait_for(lambda: clock()["width"] == wide, "the clock as it was")

    # Pointers: bigger at once.
    assert sheet_row(s, "cursor_size")["pick"] == "Ordinary"
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 500, 500)
    tag = 500 + 28 + 3, 500 + 52 + 7  # where its name tag is at twice the size
    assert not near(s.pixel("small", *tag), (66, 153, 255))
    s.cmd("sheet", 1, "settings", "appearance")
    press(s, "cursor_size", "Larger")
    assert settings()["cursor_size"] == "48" and sheet_row(s, "cursor_size")["pick"] == "Larger"
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 500, 500)
    assert near(s.pixel("big", *tag), (66, 153, 255))
    s.alive()


def test_settings_are_read_at_start(s):
    """What Settings kept last time is how qoo starts: under the environment,
    over the config file."""
    assert desktop_names(s) == ["Front", "", "Back"]
    assert s.cursors()[1]["name"] == "Zed" and s.cursors()[1]["color"] == "#102030"
    assert s.cmd("settings")["settings"]["terminal"] == "foot -T kept"
    # Colours, who is kept off which desktop, the background, the clock.
    assert desktops_of(s, "colors") == [None, "#34c28a", None]
    assert desktops_of(s, "closed") == [[], [], [7]]  # (cursor 1 is an admin's, who is off none)
    assert s.q.cmd("desktop", 1, 3)["ok"] and s.cmd("desktop", 1, 1)["ok"]
    r, g, b = s.pixel("ember", 300, 800)
    assert r > g and r > b, (r, g, b)
    clock = next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    assert 50 < clock["width"] < 90, clock  # (no date; am or pm, from the config file)
    before = set(s.windows())
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - before, "a terminal")
    win = new.pop()
    wait_for(lambda: s.windows()[win]["title"] == "kept", "the terminal Settings chose")
    # (fullscreen = window was kept: no desktop is made for a full-screen window)
    s.cmd("fullscreen", win, "on")
    wait_for(lambda: s.windows()[win]["fullscreen"], "full screen")
    assert len(desktop_names(s)) == 3
    s.alive()


test_settings_are_read_at_start.config = (
    "terminal = foot -T config\ndesktops = 6\nbackdrop = forest\nclock = 12\n")
test_settings_are_read_at_start.settings = (
    "desktops.HEADLESS-1 = Front||Back\nqooer.1 = Zed|#102030\n"
    "desktop_colors.HEADLESS-1 = |#34c28a|\ndesktop_closed.HEADLESS-1 = ||1,7\n"
    "backdrop = ember\nclock_date = off\n"
    "terminal = foot -T kept\nfullscreen = window\n")


def test_layer_shell_clients(s):
    """Other people's desktop pieces work: a wallpaper program, a bar that
    reserves space, and a launcher that takes one cursor's keyboard only."""
    a, b, picked = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "picked.txt"))
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)

    # A wallpaper program paints the desktop behind everything.
    s.cmd("spawn", 1, text="swaybg -c '#224466'")
    wait_for(lambda: [l for l in s.layers() if l["layer"] == "background" and l["mapped"]],
             "swaybg's surface")
    wait_for(lambda: s.pixel("wallpaper", 30, 880) == (0x22, 0x44, 0x66),
             "the desktop to show swaybg's colour")
    # qoo's own panel is still on top of it, and windows are in front.
    assert s.pixel("wallpaper", 30, 10) != (0x22, 0x44, 0x66)

    # A bar along the bottom reserves its strip: windows keep out of it.
    usable = s.outputs()["HEADLESS-1"]["usable"]
    assert (usable["y"], usable["height"]) == (34, 866), usable
    config = os.path.join(s.dir, "waybar.json")
    with open(config, "w") as f:
        json.dump({"layer": "top", "position": "bottom", "height": 30,
                   "modules-left": ["custom/label"], "modules-center": ["wlr/taskbar"],
                   "modules-right": ["clock"],
                   "custom/label": {"format": "a third-party bar"},
                   "clock": {"tooltip-format": "the time, from a bar's popup"},
                   "wlr/taskbar": {"format": "{title}", "on-click": "activate"}}, f)
    style = os.path.join(s.dir, "waybar.css")
    with open(style, "w") as f:
        f.write("* { font-family: sans-serif; font-size: 12px; }\n"
                "window#waybar { background: #a03060; color: white; }\n"
                "#taskbar button { min-width: 120px; padding: 0; margin: 0; }\n"
                "tooltip { background: #101010; } tooltip label { color: white; }\n")
    s.cmd("spawn", 1, text=f"waybar -c {config} -s {style}")
    bar = wait_for(lambda: [l for l in s.layers() if l["namespace"] == "waybar" and l["mapped"]],
                   "waybar", timeout=20)[0]
    assert bar["y"] + bar["height"] == 900 and bar["exclusive_zone"] > 0, bar
    usable = wait_for(lambda: (u := s.outputs()["HEADLESS-1"]["usable"])["height"] < 866 and u,
                      "the bar to reserve space")
    assert usable["y"] + usable["height"] == bar["y"], (usable, bar)
    s.cmd("tile", win_a["id"], "max")
    win = wait_for(lambda: (w := s.windows()[win_a["id"]])["height"] == usable["height"] and w,
                   "the maximized window to stop at the bar")
    assert win["y"] + win["height"] == bar["y"], win
    wait_for(lambda: s.pixel("bar", 300, 890) == (0xa0, 0x30, 0x60), "the bar to be drawn")
    s.cmd("tile", win_a["id"], "none")

    # The bar's taskbar lists qoo's windows. Clicking one focuses it for
    # the cursor that clicked, and for nobody else.
    time.sleep(0.5)
    chosen = set()
    for x in (740, 860):  # the two buttons, either side of the middle
        s.cmd("move", two, x, 885)
        s.cmd("button", two, "left")
        wait_for(lambda: s.cursors()[two]["focus"] not in chosen, f"a click at {x} to focus a window")
        chosen.add(s.cursors()[two]["focus"])
        assert s.cursors()[1]["focus"] == win_a["id"]
    assert chosen == {win_a["id"], win_b["id"]}, chosen
    s.screenshot("taskbar")
    s.click_window(two, win_b["id"])
    assert s.cursors()[two]["focus"] == win_b["id"]

    # The bar's own popups (here the clock's tooltip) open and close.
    def bar_popups():
        return [l for l in s.layers() if l["namespace"] == "waybar"][0]["popups"]
    assert bar_popups() == 0
    for x in (1570, 1574, 1578, 1582):
        s.cmd("move", two, x, 886)
        time.sleep(0.1)
    wait_for(lambda: bar_popups() == 1, "the clock's tooltip", timeout=6)
    s.screenshot("tooltip")
    s.cmd("move", two, 1100, 500)
    wait_for(lambda: bar_popups() == 0, "the tooltip to close", timeout=6)
    s.alive()

    # A launcher from another project asks for the keyboard. It gets the
    # keyboard of the cursor that started it; the other cursor keeps typing
    # into its own window.
    s.type(1, "before ")
    s.cmd("spawn", two, text=f"sh -c 'printf \"alpha\\nbeta\\ngamma\\n\" | fuzzel --dmenu > {picked}'")
    menu = wait_for(lambda: [l for l in s.layers() if l["keyboard"] == "exclusive" and l["mapped"]],
                    "fuzzel")[0]
    assert menu["typing"] == [two], menu
    time.sleep(0.3)
    s.type(two, "gam")
    s.type(1, "during ")
    s.screenshot("fuzzel")
    s.type(two, "\n")
    expect_file(picked, "gamma\n")
    wait_for(lambda: not [l for l in s.layers() if l["keyboard"] == "exclusive"], "fuzzel to go")
    # Its keyboard is back in its own window.
    s.type(two, "back\n")
    s.type(1, "after\n")
    expect_file(a, "before during after\n")
    expect_file(b, "back\n")
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] == win_b["id"]
    s.alive()


test_layer_shell_clients.dbus = True  # (waybar wants a session bus)


def test_display_settings(s):
    """Screens can be resized, scaled and rotated: through qooctl, and by
    display-settings programs that speak wlr-output-management."""
    a = os.path.join(s.dir, "a.txt")
    win = s.terminal(1, a)
    s.cmd("tile", win["id"], "max")
    wait_for(lambda: s.windows()[win["id"]]["width"] == 1600, "maximize")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (1600, 900, 1), out

    # A new resolution: the panel and the maximized window follow.
    s.cmd("output", "HEADLESS-1", "mode", "1280x720")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"]) == (1280, 720), out
    wait_for(lambda: s.windows()[win["id"]]["width"] == 1280, "the window to follow")
    assert s.windows()[win["id"]]["height"] == 720 - 34
    from PIL import Image
    with Image.open(s.screenshot("720p")) as image:
        assert image.size == (1280, 720), image.size

    # HiDPI: at scale 2 the desktop is half as many points across, and the
    # screen still has all its pixels.
    s.cmd("output", "HEADLESS-1", "mode", "1600x900", "scale", "2")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (800, 450, 2), out
    wait_for(lambda: s.windows()[win["id"]]["width"] == 800, "the window to follow")
    clock = wait_for(lambda: [i for i in s.cmd("panel")["items"] if i["kind"] == "clock"
                              and 700 < i["x"] + i["width"] <= 800], "the panel to follow")
    with Image.open(s.screenshot("hidpi")) as image:
        assert image.size == (1600, 900), image.size
    time.sleep(0.3)
    s.type(1, "sharp\n")
    expect_file(a, "sharp\n")

    # A display-settings program sees the same thing and can change it.
    listing = s.run("wlr-randr")
    assert "HEADLESS-1" in listing and "Scale: 2.0" in listing, listing
    s.run("wlr-randr", "--output", "HEADLESS-1", "--scale", "1.5", "--transform", "90")
    out = s.outputs()["HEADLESS-1"]
    assert (out["scale"], out["transform"]) == (1.5, "90"), out
    assert (out["width"], out["height"]) == (600, 1066), out
    s.run("wlr-randr", "--output", "HEADLESS-1", "--scale", "1", "--transform", "normal")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (1600, 900, 1), out

    # Nonsense is refused and changes nothing.
    for bad in (["mode", "banana"], ["scale", "40"], ["off"], ["wobble"]):
        reply = s.q.cmd("output", "HEADLESS-1", *bad)
        assert not reply["ok"], (bad, reply)
    assert s.q.cmd("output", "NOPE-1", "scale", "2")["ok"] is False
    assert s.outputs()["HEADLESS-1"]["width"] == 1600
    s.alive()


def test_config_file(s):
    """Settings come from the config file: screens, autostart, idle lock."""
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (640, 400, 2), out
    assert out["usable"]["y"] == 0 and s.cmd("panel")["items"] == [], out  # panel = off
    assert s.cmd("desktops")["count"] == 2
    # The autostart program is running, as cursor 1.
    win = wait_for(lambda: list(s.windows().values()), "the autostart window")[0]
    assert win["focused_by"] == [1], win
    time.sleep(0.5)
    s.type(1, "started\n")
    expect_file(os.path.join(s.dir, "auto.txt"), "started\n")
    # After a few seconds with no input the screen locks itself.
    assert s.cmd("locked")["after_seconds"] == 3
    wait_for(lambda: s.cmd("locked")["locked"], "the idle lock", timeout=20)
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False
    s.alive()


test_config_file.env = {"QOO_LOCK_PASSWORD": "pw"}
test_config_file.config = """
# a comment
output HEADLESS-1 mode 1280x800 scale 2   # trailing comment
lock_after = 0.05
panel = off
desktops = 2
autostart = foot -e sh -c 'cat > {dir}/auto.txt'
no_such_setting = 1
"""


def test_settings_page_is_careful(s):
    """Nothing done on the settings page loses what was typed, or a desktop,
    or takes qoo down with it."""
    settings = lambda: s.cmd("settings")["settings"]
    # The desktop I am looking at is removed while I am kept off the one its
    # windows go to: the page goes with it (and qoo does not).
    robin = s.new_cursor("Robin")
    s.cmd("person", person(s, 1), "admin", "off")
    s.cmd("desktop-open", "HEADLESS-1", 1, 1, "off")
    s.cmd("desktop", 1, 2)
    s.cmd("sheet", 1, "settings", "general")
    s.cmd("sheet", robin, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2", robin, part="tail")
    s.alive()
    s.cmd("person", person(s, 1), "admin", "on")
    s.cmd("cursor-remove", robin)
    s.cmd("desktop", 1, 1)
    s.cmd("launcher", 1, "close")
    # Delete, in a box, is not "remove this desktop".
    count = len(desktop_names(s))
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "Wrok")
    s.cmd("key", 1, "Delete")
    assert len(desktop_names(s)) == count
    # A click somewhere else keeps what was typed; Escape does not.
    s.cmd("click", 1, 5, 880)
    assert desktop_names(s)[1] == "Wrok" and s.cmd("launcher", 1)["launcher"] is None
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "!")
    s.cmd("key", 1, "Escape")
    assert desktop_names(s)[1] == "Wrok"
    # Plain http is for this machine, by address and not by likeness.
    s.cmd("sheet", 1, "settings", "agents")
    for url in ("http://127.example.com", "http://127.0.0.1.evil.example", "http://10.0.0.1"):
        click_row(s, "new-server")
        s.cmd("key", 1, "ctrl+a")
        s.type(1, url + "\n")
        click_row(s, "add-install")
        assert "Not added" in sheet_row(s, "note")["label"], url
    s.cmd("key", 1, "Escape")
    # A setting is one line of the file, whatever is in it, and has a name.
    s.cmd("set", "terminal", text="foot -T x\nmod = super")
    with open(os.path.join(s.dir, ".config", "qoo", "settings")) as f:
        lines = f.read().splitlines()
    assert "terminal = foot -T x mod = super" in lines and not [l for l in lines if l.startswith("mod")], lines
    assert s.q.cmd("set", "termnial", "kitty")["ok"] is False
    # It stays where it was opened when the pointer goes to another screen.
    s.cmd("output-add", "900x600")
    s.cmd("move", 1, 400, 300)
    s.cmd("sheet", 1, "settings", "general")
    was = {k: sheet(s)[k] for k in ("x", "y", "width", "height")}
    s.cmd("move", 1, 1700, 300)
    time.sleep(1.8)
    assert {k: sheet(s)[k] for k in was} == was
    s.alive()


def test_lending_is_an_admin_page(s):
    """The shortcut to lending follows the same rule as Settings. Somebody
    who is not an admin gets Who is here, without inactive loan controls."""
    alex = Own(s, "Alex", "390x844")
    c = alex.cursor

    def rows():
        return {r["id"] for r in sheet(s, c)["rows"] if r["id"]}

    s.cmd("sheet", c, "settings", "qooers")
    usual = rows()
    assert usual and "lend" not in usual
    s.cmd("sheet", c, "settings", "agents")
    assert rows() == usual
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", c, "settings", "agents")
    assert "lend-1" in rows()
    s.cmd("person", alex.who, "admin", "off")
    wait_for(lambda: not sheet(s, c) or rows() == usual, "lending to go")


test_lending_is_an_admin_page.settings = CONTROLPLAINE_HERE


def lends_by_the_page(s):
    """An adapter that says to qoo what it finds in a file, and what lends by the page with it
    and returns what it was told. (A line "once PATH" waits until there is that.)"""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write(f"""#!{sys.executable}
import json, os, socket, sys, time
print("Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) ", end="", flush=True)
if not sys.stdin.readline().strip().isdigit():
    sys.exit(1)
line = socket.socket(socket.AF_UNIX)
line.connect(os.environ["QOO_SOCKET"])
wire = line.makefile("rw")
def cmd(text):
    wire.write(text + "\\n"); wire.flush()
    return json.loads(wire.readline())
how = open({s.dir + '/how'!r}).read()
for text in how.splitlines():
    while text.startswith("once ") and not os.path.exists(text[5:]):
        time.sleep(0.05)
    if text.startswith("once "):
        continue
    reply = cmd(text)
    print(json.dumps(reply), file=open({s.dir + '/reply'!r}, "a"), flush=True)
print("\\nlent", flush=True)
while not os.path.exists({s.dir + '/leave'!r}):
    time.sleep(0.05)
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)

    def ask(*how, first=None):
        for name in ("how", "reply"):
            with open(os.path.join(s.dir, name), "w") as f:
                f.write("\n".join(how) + "\n" if name == "how" else "")
        s.cmd("sheet", 1, "settings", "agents")
        click_row(s, "lend-1")
        click_row(s, "task-1")
        if first:
            first()
        click_row(s, "lend-go")
        told = lambda: [json.loads(line) for line in read(os.path.join(s.dir, "reply")).splitlines()]
        wait_for(lambda: len(told()) == len([line for line in how if not line.startswith("once ")]), "its questions")
        return told()
    return adapter, ask


def test_lending_says_yes_once(s):
    """Pressing Lend, beside what is lent, is the answer to the question the
    adapter then asks: that one, for just that, and no other."""
    adapter, told = lends_by_the_page(s)
    ask = lambda *how: [reply.get("request", {}) for reply in told(*how)]

    def over():
        for share in s.cmd("shares")["shares"]:
            s.cmd("unshare", share["id"])
        for n in s.notifications():
            s.cmd("dismiss", n["id"])
        for row in qooers(s):
            if row.startswith("drop-"):
                click_row(s, row)
        wait_for(lambda: not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout, "it to end")
        s.cmd("sheet", 1, "close")
    asked, first, again = ask("share ask demo/main @ Studio", "share asked", "share ask another")
    # (Whoever asks waits for the answer, also where it has been given: adapters rely on that.)
    assert asked["state"] == "pending" and "share" not in asked and "notification" not in asked, asked
    assert first["id"] == asked["id"] and first["state"] == "allowed" and first["share"]["level"] == "use" and first["share"]["token"], first
    assert again["state"] == "pending" and len(s.notifications()) == 1, again
    # It is in the list as itself, with where it came from.
    row = qooers(s)[f"person-{person(s, first['share']['cursor'])}"]
    assert row["label"] == "demo/main" and "from Studio" in row["value"], row
    coming = lambda: [r for r in sheet(s)["rows"] if r["id"].startswith(("loan-", "drop-"))]
    assert not coming()
    s.screenshot("lent")
    # Ended, it is not one that failed to come: it is ending, and then there is nothing of it.
    s.cmd("unshare", first["share"]["id"])
    wait_for(lambda: any("ending" in (r["value"] + r["label"]) for r in coming()), "it to be ending")
    with open(os.path.join(s.dir, "leave"), "w"):
        pass
    wait_for(lambda: not coming(), "nothing of it to be left")
    os.unlink(os.path.join(s.dir, "leave"))
    over()
    # One that leaves without having come for the answer leaves nobody's cursor behind.
    cursors = len(s.cursors())
    with open(os.path.join(s.dir, "leave"), "w"):
        pass
    asked = ask("share ask demo/main @ Studio")[0]
    assert asked["state"] == "pending" and not s.notifications(), asked
    wait_for(lambda: not s.cmd("shares")["shares"] and len(s.cursors()) == cursors, "that to be undone")
    os.unlink(os.path.join(s.dir, "leave"))
    over()
    # Something else than what the page said is a question like any other.
    s.cmd("set", "agent.windows", "own")
    for how in ("share ask windows=all demo", "share ask-view demo", "share ask apart=on demo"):
        reply = ask(how)[0]
        assert reply["state"] == "pending" and not s.cmd("shares")["shares"], (how, reply)
        over()
    # And so is one from somebody else while the page is open.
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    assert qooctl.Qoo(s.env["QOO_SOCKET"]).cmd("share", "ask", "other")["request"]["state"] == "pending"
    s.cmd("sheet", 1, "close")
    s.alive()


test_lending_says_yes_once.settings = CONTROLPLAINE_HERE
test_lending_says_yes_once.env = {"QOO_AGENT_WINDOWS": None}


def test_a_yes_on_the_page_after_a_no(s):
    """Whoever lends by the page has said yes, whatever they said to that one a moment ago:
    also where a script has started the adapter, and where it has to ask twice, because
    somebody else's question was in the way."""
    adapter, lend_it = lends_by_the_page(s)
    script, leave = os.path.join(s.dir, "script"), os.path.join(s.dir, "leave")
    with open(script, "w") as f:
        f.write(f"#!/bin/sh\n'{adapter}' \"$@\"\nexit $?\n")
    os.chmod(script, 0o755)
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]

    def no():
        line = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert line.cmd("share", "ask", "demo/main")["ok"]
        answer(s, 1, wait_for(questions, "the question")[0], "refuse")
        assert line.cmd("share", "ask", "demo/main")["code"] == "busy"

    def came(asked, got):
        """It has its cursor, and is in the list as itself: nothing of it is still to come."""
        assert asked["ok"] and got["request"]["state"] == "allowed" and not questions(), (asked, got)
        assert [share["label"] for share in s.cmd("shares")["shares"]] == ["demo/main"]
        assert not [row for row in qooers(s) if row.startswith(("loan-", "drop-"))]
        s.cmd("unshare", got["request"]["share"]["id"])
        open(leave, "w").close()
        wait_for(lambda: not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout, "it to end")
        os.unlink(leave)
        s.cmd("sheet", 1, "close")

    s.cmd("set", "agent.command", text=script)
    no()
    came(*lend_it("share ask demo/main", "share asked"))
    # Somebody else's question is open at that moment. It is told so, and may come back.
    s.cmd("set", "agent.command", text=adapter)
    no()
    free, other = os.path.join(s.dir, "free"), qooctl.Qoo(s.env["QOO_SOCKET"])
    def begin():
        assert other.cmd("share", "ask", "other")["ok"]
        threading.Thread(target=lambda: (wait_for(lambda: "already waiting" in read(os.path.join(s.dir, "reply")), "it to be told"),
                                         other.sock.close(), other.file.close(), time.sleep(0.3), open(free, "w").close())).start()
    busy, *then = lend_it("share ask demo/main", "once " + free, "share ask demo/main", "share asked", first=begin)
    assert not busy["ok"] and "another request" in busy["error"], busy
    came(*then)
    s.alive()


test_a_yes_on_the_page_after_a_no.settings = CONTROLPLAINE_HERE
test_a_yes_on_the_page_after_a_no.env = {"QOO_AGENT_WINDOWS": None}


def test_settings_unread(s):
    """Settings that are there but cannot be opened are not written over, and nobody has
    more for it: those who come wait for an admin at the main screen."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"]
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        os.chmod(path, 0o664)
        q.cmd("person", alex.who, "level", "see")
        assert os.stat(path).st_mode & 0o777 == 0o600
        q.cmd("desktop-name", f"home:{alex.who}", 1, text="Study")
    assert os.stat(path).st_mode & 0o777 == 0o600
    good, homes_file = read(path), read(path + ".homes")
    assert "Alex" in good and "Study" in homes_file
    os.chmod(path, 0)
    with home.session("shut") as q:
        assert [n["summary"] for n in q.notifications()] == ["Your settings could not be read"]
        alex = Own(q, "Alex", home=True)
        assert not q.q.cmd("desktop", alex.cursor, 1)["ok"], "a shared desktop"
        q.cmd("set", "clock", "12")
        q.cmd("person", alex.who, "level", "use")
        q.cmd("desktop", alex.cursor, 1)
    os.chmod(path, 0o600)
    assert read(path) == good and read(path + ".homes") == homes_file
    with home.session("again") as q:
        alex = Own(q, "Alex", home=True)
        assert homes(q)[alex.who]["name"] == "Study"
    with open(path, "wb") as f:
        f.write(b"people.level = all\n\0")
    with home.session("damaged") as q:
        assert [n["summary"] for n in q.notifications()] == ["Your settings could not be read"]
        alex = Own(q, "Alex", home=True)
        assert not q.q.cmd("desktop", alex.cursor, 1)["ok"]
    with open(path, "rb") as f:
        assert f.read() == b"people.level = all\n\0"
    # A directory opens for reading, but the first read fails.
    os.rename(path, path + ".kept")
    os.mkdir(path)
    with home.session("directory") as q:
        assert [n["summary"] for n in q.notifications()] == ["Your settings could not be read"]


def test_mac_choice(s):
    """Only admins see the switch. The running share is separate from the next one."""
    url = "https://desk.example:6082/"

    def row(*options):
        s.cmd("address", url, *options)
        s.cmd("sheet", 1, "settings", "qooers")
        return sheet_row(s, "macs")

    assert row()["value"] == "Needs sign-in"
    # A share script from before the switch reports only the address and sign-in.
    assert not row("signin")["enabled"]
    for state in ("missing", "failed", "fixed-on", "fixed-off"):
        assert not row("signin", "macs-" + state)["enabled"]
    assert row("signin", "macs-on")["on"]
    click_row(s, "macs")
    changed = sheet_row(s, "macs")
    assert not changed["on"] and changed["value"] == "On now · Off next time", changed
    assert "macs = off\n" in read(s.env["QOO_SETTINGS"])
    assert row("signin", "macs-off")["value"] == "Off now"
    click_row(s, "macs")
    assert sheet_row(s, "macs")["value"] == "Off now · On next time"
    saved = read(s.env["QOO_SETTINGS"])
    assert "macs = on\n" in saved and saved.count("\nmacs = ") == 1

    alex = Own(s, "Alex", "390x844")
    no_admin(s, alex.cursor)
    alex.cmd("sheet", "settings", "qooers")
    assert not any(r["id"] == "macs" for r in sheet(s, alex.cursor)["rows"])
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("sheet", "settings", "qooers")
    box = sheet_row(s, "macs", alex.cursor)
    assert box["visible"] and box["on"]
    s.cmd("person", alex.who, "admin", "off")
    saved = read(s.env["QOO_SETTINGS"])
    alex.cmd("click", *middle(box))
    assert read(s.env["QOO_SETTINGS"]) == saved and "macs = on\n" in saved


test_mac_choice.settings = "# Nothing chosen yet\n"


def joining_programs(s):
    """What the switch for joining starts, in place of the real ones: the environment for a qoo
    that finds them, and what has been started so far."""
    tools, log = os.path.join(s.dir, "tools"), os.path.join(s.dir, "log")
    os.mkdir(tools)
    for name in ("qoo-at-login", "qoo-share"):
        with open(f"{tools}/{name}", "w") as f:
            f.write(f'#!/bin/sh\necho "{name} $*" >> {log}\n[ ! -e {tools}/slow ] || {{ sleep 0.6; echo "{name} done" >> {log}; }}\n')
        os.chmod(f"{tools}/{name}", 0o755)
    env = {"PATH": tools + ":" + os.environ["PATH"], "QOO_SETTINGS": os.path.join(s.dir, "kept"), "QOO_TEST_LOCAL_INPUT": "1"}
    return tools, env, lambda: read(log).splitlines() if os.path.exists(log) else []


def test_joining_from_a_browser(s):
    """The switch for it starts and stops what lets people in, says how that goes, and is
    for an admin at the machine. Nothing is started that nobody has asked for."""
    rows = lambda q, cursor=1: {r["id"]: r for r in sheet(q, cursor)["rows"] if r["id"]}
    lines = lambda q, cursor=1: " ".join(r["label"] for r in sheet(q, cursor)["rows"])
    s.cmd("sheet", 1, "settings", "qooers")
    assert "joining" not in rows(s)  # (without the programs for it there is nothing to switch)
    tools, env, ran = joining_programs(s)
    url = "http://desk.example:6082/"
    with contextlib.closing(Session("joining_from_a_browser-2", env=env)) as q:
        q.cmd("sheet", 1, "settings", "qooers")
        row = sheet_row(q, "joining")
        assert row["enabled"] and not row["on"] and row["value"] == "Off" and "sign in with Tailscale" in lines(q)
        assert "It stays on after a restart." in lines(q)
        time.sleep(0.3)
        assert ran() == [] and "why" not in q.cmd("address")
        click_row(q, "joining")
        wait_for(lambda: ran() == ["qoo-at-login share"], "it to be started")
        assert sheet_row(q, "joining")["on"] and sheet_row(q, "joining")["value"] == "Not yet" and "Starting" in lines(q)
        # Why not, and then where: by whoever was started.
        why = ("Tailscale is not signed in on this machine. Run 'sudo tailscale up' in a terminal. "
               "The address appears here once that is done.")
        assert q.cmd("address", "failed", why) == {"ok": True, "address": "", "signin": False, "why": why}
        wait_for(lambda: why in lines(q), "the reason")
        q.screenshot("not-yet")
        q.cmd("sheet", 1, "qooers")
        click_row(q, "invite")
        assert {"closed", "joining"} <= set(rows(q)) and not {"step-1", "address"} & set(rows(q))
        assert rows(q)["joining"]["label"] == "Turn it off"
        assert "why" not in q.cmd("address", url, "signin")
        wait_for(lambda: rows(q).get("address", {}).get("value") == url, "the address")
        assert {"step-1", "step-2", "step-3"} <= set(rows(q)) and "closed" not in rows(q)
        q.cmd("sheet", 1, "settings", "qooers")
        assert sheet_row(q, "joining")["value"] == "On" and url in lines(q)
        assert "To send it, choose Invite… in Qooers." in lines(q)
        q.screenshot("on")
        # It may be out of reach for a while. What was said of it counts again after that.
        gone = "Tailscale is not connected just now."
        assert q.cmd("address", "failed", gone) == {"ok": True, "address": url, "signin": True, "why": gone}
        wait_for(lambda: gone in lines(q), "that it is gone")
        assert sheet_row(q, "joining")["value"] == "Not now" and sheet_row(q, "joining")["on"]
        q.cmd("sheet", 1, "qooers")
        click_row(q, "invite")
        assert "closed" in rows(q) and "address" not in rows(q)
        q.screenshot("not-now")
        assert q.cmd("address", "failed") == {"ok": True, "address": url, "signin": True}
        wait_for(lambda: rows(q).get("address", {}).get("value") == url, "the address again")
        q.cmd("sheet", 1, "settings", "qooers")
        assert sheet_row(q, "joining")["value"] == "On"
        # Somebody who is here by a browser would shut themselves out; others do not see it.
        alex = Own(q, "Alex", "390x844", touch=True)
        q.cmd("person", alex.who, "admin", "on")
        alex.cmd("sheet", "settings", "qooers")
        box = sheet_row(q, "joining", alex.cursor)
        assert not box["enabled"] and box["value"] == "Change this at the machine" and box["height"] >= 40, box
        alex.cmd("click", *middle(box))
        alex.picture().save(q.screenshot("phone"))
        alex.cmd("sheet", "qooers")
        click_row(q, "invite", alex.cursor)
        assert rows(q, alex.cursor)["address"]["value"] == url
        no_admin(q, alex.cursor)
        alex.cmd("sheet", "settings", "qooers")
        assert "joining" not in rows(q, alex.cursor) and url not in lines(q, alex.cursor)
        # So would somebody who looks at the main screen from elsewhere, also as an admin there.
        mouse = plugged(q, "A mouse")
        mouse.move(300, 300)
        wait_for(lambda: q.cursors()[1]["x"] == 300, "the mouse at the machine")
        before = set(q.cursors())
        afar = q.vnc_server(5917)
        afar.pointer(1200, 700)
        theirs = (wait_for(lambda: set(q.cursors()) - before, "a cursor of their own")).pop()
        q.cmd("sheet", theirs, "settings", "qooers")
        box = sheet_row(q, "joining", theirs)
        assert not box["enabled"] and box["value"] == "Change this at the machine", box
        afar.click(*middle(box))
        q.cmd("sheet", theirs, "qooers")
        click_row(q, "invite", theirs)
        assert rows(q, theirs)["address"]["value"] == url
        q.cmd("sheet", 1, "settings", "qooers")
        assert sheet_row(q, "joining")["enabled"] and ran() == ["qoo-at-login share"]
        q.cmd("cursor-remove", theirs)
        share, agent = lend(q, "helper")
        for words in (("set", "joining", "off"), ("address", "failed", "x")):
            assert not agent.cmd(*words)["ok"], words
        assert ran() == ["qoo-at-login share"]
        # Off. What was said of it before is not said any more.
        click_row(q, "joining")
        click_row(q, "confirm")
        wait_for(lambda: ran()[1:] == ["qoo-share stop"], "it to be stopped")
        q.cmd("address", "none")
        assert "joining = off\n" in read(env["QOO_SETTINGS"]) and "why" not in q.cmd("address")
        wait_for(lambda: sheet_row(q, "joining")["value"] == "Off", "it to be off")
        # The other way to it: where somebody is invited.
        q.cmd("sheet", 1, "qooers")
        click_row(q, "invite")
        assert rows(q)["joining"]["label"] == "Turn on joining from a browser" and "step-1" not in rows(q)
        q.screenshot("invite")
        q.cmd("sheet", alex.cursor, "close")
        q.cmd("person", alex.who, "admin", "on")
        alex.cmd("sheet", "qooers")
        click_row(q, "invite", alex.cursor)
        assert "closed" in rows(q, alex.cursor) and "joining" not in rows(q, alex.cursor)
        click_row(q, "joining")
        wait_for(lambda: ran()[2:] == ["qoo-at-login share"], "it to be started again")
        # What somebody else has begun is stopped by it, too, and that is remembered.
        q.cmd("address", url, "signin")
        q.cmd("set", "joining", "off")
        wait_for(lambda: ran()[3:] == ["qoo-share stop"], "it to be stopped again")
        q.cmd("set", "joining", "on")
        wait_for(lambda: q.cmd("address")["address"] == url, "what is there to stay")
    with contextlib.closing(Session("joining_from_a_browser-3", env=env)) as q:
        wait_for(lambda: ran()[4:] == ["qoo-at-login share"], "it to be started with qoo")
        # Changed again before that was done: what stops is not in the way of what starts
        # after it, and what was about to start does not.
        open(tools + "/slow", "w").close()
        for how in ("off", "on", "off", "on"):
            q.cmd("set", "joining", how)
        wait_for(lambda: ran()[5:] == ["qoo-share stop", "qoo-share done", "qoo-at-login share"], "them to take turns")
        q.cmd("set", "joining", "off")
        wait_for(lambda: ran()[8:] == ["qoo-share stop", "qoo-share done"], "it to be stopped")
        assert "why" not in q.cmd("address")
        q.cmd("set", "joining", "on")
    with contextlib.closing(Session("joining_from_a_browser-4", env={**env, "PATH": os.environ["PATH"]})) as q:
        assert "not installed" in q.cmd("address")["why"]
    s.alive()


def test_ending_sharing(s):
    """Only an explicit second choice sends people away, in Settings as in Invite."""
    _, env, ran = joining_programs(s)
    starts, stops = "qoo-at-login share", "qoo-share stop"
    for invite in (False, True):
        # On a short screen the question can fit neither above nor below the button.
        size = "844x245" if invite else "1440x900"
        with contextlib.closing(Session(f"ending_sharing-{invite}", env={**env, "QOO_HEADLESS_SIZE": size})) as q:
            def page(cursor=1):
                if invite:
                    q.cmd("sheet", cursor, "qooers")
                    click_row(q, "invite", cursor)
                else:
                    q.cmd("sheet", cursor, "settings", "qooers")

            def start():
                before = len(ran())
                q.cmd("set", "joining", "on")
                wait_for(lambda: ran()[before:] == [starts], "joining to start")
                q.cmd("address", "failed", "Tailscale is not connected just now.")
                page()
                return ran()

            def says():
                now = sheet(q)
                return now["title"] + " " + " ".join(r["label"] + r["value"] for r in now["rows"])

            def asking():
                return any(r["id"] == "confirm" for r in (sheet(q) or {}).get("rows", []))

            before = start()
            click_row(q, "joining")
            wait_for(lambda: ran() == before + [stops], "stop without asking when nobody is here")
            alex, kim = [Own(q, name, "390x844", home=True) for name in ("Alex", "Kim")]
            before = start()
            q.cmd("person", alex.who, "admin", "on")
            page(alex.cursor)
            assert not any(r["id"] == "joining" and r["enabled"] for r in sheet(q, alex.cursor)["rows"])
            warning = says()
            for how in ("Return", "cancel", "again"):
                point = middle(row_in_view(q, "joining"))
                click_row(q, "joining")
                assert asking() and "End sharing for everyone?" in says() and "Alex and Kim have to leave." in says(), says()
                now = sheet(q)
                assert (now["at"] if invite else now["rows"][now["selected"]]["id"]) == "cancel"
                assert sheet_row(q, "cancel")["label"] == "Keep sharing"
                assert sheet_row(q, "confirm")["label"] == "End sharing"
                if how == "Return":
                    q.cmd("key", 1, "Return")
                elif how == "cancel":
                    click_row(q, "cancel")
                else:
                    q.cmd("click", 1, *point)
                    page()
                assert not asking() and ran() == before and "joining = on\n" in read(env["QOO_SETTINGS"])

            assert "Turning it off ends sharing for everyone here." in warning
            click_row(q, "joining")
            for guest in (alex, kim):
                q.cmd("audience", guest.id, "end")
            wait_for(lambda: not asking(), "the last one to leave")
            assert ran() == before
            for name in ("Alex", "Kim", "Jo", "Bo"):
                Own(q, name, "390x844", home=True)
            # The address may still be there until the sharing program finishes stopping.
            q.cmd("address", "http://desk.example:6082/", "signin")
            q.cmd("address", "failed", "Tailscale is not connected just now.")
            page()
            click_row(q, "joining")
            assert "Alex, Kim and 2 others have to leave." in says(), says()
            q.cmd("set", "joining", "off")
            wait_for(lambda: not asking() and ran() == before + [stops], "stop elsewhere while asking")

            q.cmd("address", "none")
            before = start()
            click_row(q, "joining")
            click_row(q, "confirm")
            wait_for(lambda: not asking() and ran() == before + [stops], "stop after confirmation")


def test_who_turns_joining_off_at_a_shared_cursor(s):
    """Somebody at the machine and somebody who looks at its screen from elsewhere can have the
    same cursor. Then it is for whoever acts, each time, by the mouse as by the keys."""
    _, env, _ = joining_programs(s)
    afar_only = "Change this at the machine"
    def press(keys, *codes):
        for code in codes:
            keys.key(code, 1), keys.key(code, 0)
        keys.sync()
    for n, how in enumerate(("viewer first", "keyboard first", "mouse")):
        shared = {"QOO_POINTERS": "shared"} if how == "mouse" else {}
        with contextlib.closing(Session(f"who_turns_joining_off_at_a_shared_cursor-{n + 2}", env={**env, **shared})) as q:
            row = lambda: sheet_row(q, "joining")
            on = lambda: "joining = on\n" in read(env["QOO_SETTINGS"])
            def at_it(hand, about):
                """That hand does something, and then the switch is there for it."""
                hand()
                wait_for(lambda: row()["enabled"] and row()["value"] == "On", f"{about} ({how}) to be let")
            def turned_away(about):
                wait_for(lambda: row()["value"] == afar_only, f"{about} ({how}) to be told")
                assert on() and row()["on"] and not row()["enabled"], (how, about, row())
            q.cmd("set", "joining", "on")
            q.cmd("address", "http://desk.example:6082/", "signin")
            if how == "keyboard first":
                keys = plugged(q, "Keys", port=2, keys=True)
                press(keys, 42)
            afar = q.vnc_server(5917)
            afar.pointer(700, 500)
            wait_for(lambda: (q.cursors()[1]["x"], q.cursors()[1]["y"]) == (700, 500), "the viewer to have the first cursor")
            if how != "keyboard first":
                keys = plugged(q, "Keys", port=2, keys=True)
                press(keys, 42)
            q.cmd("sheet", 1, "settings", "qooers")
            at_it(lambda: press(keys, 42), "the keyboard")
            assert len(q.cursors()) == 1
            afar.click(*middle(row()))
            turned_away("the viewer's click")
            # By the keys, with the switch chosen by the one at the machine.
            def choose():
                press(keys, 42)
                wait_for(lambda: row()["enabled"], "the switch to be there again")
                for _ in range(12):
                    if sheet(q)["rows"][sheet(q)["selected"]]["id"] == "joining":
                        return
                    press(keys, 108)
                raise AssertionError("the switch cannot be reached")
            choose()
            afar.type("\n")
            turned_away("the viewer's key")
            if how == "mouse":
                # Also where the mouse that moved last is the one at the machine.
                mouse = plugged(q, "A mouse")
                at_it(lambda: mouse.move(*middle(row())), "the mouse")
                assert len(q.cursors()) == 1
                afar.type("\n")
                turned_away("the viewer's key after the mouse")
                # Where people are invited, too.
                q.cmd("address", "failed", "Not just now.")
                q.cmd("sheet", 1, "qooers")
                mouse.move(300, 300)
                click_row(q, "invite")
                there = lambda: {r["id"]: r for r in sheet(q)["rows"]}.get("joining")
                mouse.move(310, 300)
                box = wait_for(there, "the button for it")
                afar.click(*middle(box))
                wait_for(lambda: not there(), "the button to go")
                assert on()
                q.cmd("sheet", 1, "settings", "qooers")
                mouse.move(300, 300)
                wait_for(lambda: row()["enabled"], "the switch to be there for the mouse")
                mouse.move(*middle(row()))
                mouse.button(1), mouse.button(0)
            else:
                choose()
                press(keys, 28)
            # The viewer shares this cursor, too. Only the hand at the machine may confirm.
            confirm = sheet_row(q, "confirm")
            assert on()
            if how == "mouse":
                afar.click(*middle(confirm))
                turned_away("the viewer's confirmation")
                mouse.move(*middle(row()))
                wait_for(lambda: row()["enabled"], "the switch to be there again")
                mouse.button(1), mouse.button(0)
                mouse.move(*middle(sheet_row(q, "confirm")))
                mouse.button(1), mouse.button(0)
            else:
                press(keys, 108, 28)
            wait_for(lambda: not on(), f"whoever is at the machine to turn it off ({how})")
            q.alive()


def test_broken_mac_choice(s):
    """An unrelated save cannot restore the legacy default after a malformed choice."""
    s.cmd("set", "mod", "alt")
    assert "macs = off\n" in read(s.env["QOO_SETTINGS"])


test_broken_mac_choice.settings = "macs\n"


def test_two_active_installs(s):
    """A loan can fail after binding. End one, lend again, and quit with two in use."""
    adapter = os.path.join(s.dir, "adapter")
    events = adapter + ".log"
    with open(adapter, "w") as f:
        f.write(f"""#!{sys.executable}
import os, runpy, sys, time
print("Choose a task on x\\n  1  demo/main\\n  2  other/side\\nTask number (Enter to cancel) ", end="", flush=True)
task = {{"1": "demo/main", "2": "other/side"}}[input().strip()]
q = runpy.run_path({os.path.join(ROOT, "tools", "qooctl")!r})["Qoo"]()
how = "ask" if "-control" in sys.argv else "ask-view"
screen = sys.argv[sys.argv.index("-screen") + 1] if "-screen" in sys.argv else None
where = ["screen=" + screen] if screen else []
first = q.cmd("share", how, *where, task)["request"]
assert first["screen"] == screen
assert first["state"] == "pending" and "share" not in first and "notification" not in first
answer = q.cmd("share", "asked")["request"]
assert answer["id"] == first["id"] and answer["state"] == "allowed"
share = answer["share"]
assert answer["screen"] == share["screen"] == screen
assert q.cmd("as", share["token"])["ok"]
assert q.cmd("bind")["ok"]
leaving = {events + ".leave"!r}
how = ""
if os.path.exists(leaving):
    with open(leaving) as f:
        how = f.read()
with open({events!r}, "a") as f:
    print(sys.argv[sys.argv.index("-server") + 1], task, os.getpid(), share["id"], file=f)
if how:
    while os.path.exists(leaving):
        time.sleep(.02)
    if how != "close":
        control = type(q)()
        if how == "after":
            assert control.cmd("shares")["shares"]
        assert control.cmd("unshare", share["id"])["ok"]
    sys.exit("the service is away")
while q.cmd("me")["ok"]:
    time.sleep(.05)
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)

    def start(install, task, desktop=False):
        before = len(read(events).splitlines())
        s.cmd("sheet", 1, "settings", "agents")
        click_row(s, f"lend-{install}")
        click_row(s, f"task-{task}")
        if desktop:
            # The bridge expects the same screen in both replies as on its command line.
            pick(s, "lend-desktop", "Design")
            wait_for(lambda: sheet_row(s, "lend-go")["enabled"], "the task on that screen")
        if install == 2:
            pick(s, "lend-may", "see")
            wait_for(lambda: sheet_row(s, "lend-go")["enabled"], "the view-only adapter to list its tasks")
        click_row(s, "lend-go")
        wait_for(lambda: len(read(events).splitlines()) > before, "the new loan")
        url, chosen, pid, loan = read(events).splitlines()[-1].split()
        assert url == ("http://127.0.0.1:1", "https://studio.example")[install - 1]
        assert chosen == ("demo/main", "other/side")[task - 1]
        return int(pid), int(loan)

    running = lambda pid: os.path.exists(f"/proc/{pid}")
    loans = lambda: {item["id"] for item in s.cmd("shares")["shares"]}
    # The bridge asks for and binds the cursor before it connects to the service.
    # Once connected, it checks on the loan with "shares". Only its own
    # check counts. The last line it prints can be the same either way.
    for when in ("before", "close", "after"):
        with open(events + ".leave", "w") as f:
            f.write(when)
        pid, loan = start(1, 1)
        assert loans() == {loan}
        os.unlink(events + ".leave")
        wait_for(lambda: not running(pid) and not loans(), "the adapter to release its cursor")
        if when != "after":
            wait_for(lambda: any(r["id"] == "drop-1" and r["label"] == "Clear" for r in sheet(s)["rows"]),
                     "the failed loan on the page still open")
            assert sheet_row(s, "loan-1")["value"] == "Couldn’t connect to the task. Try again."
            click_row(s, "drop-1")
        assert "loan-1" not in qooers(s) and len(s.cursors()) == 1

    s.cmd("desktop-name", screen_name(s), 1, "Design")
    first, a = start(1, 1, desktop=True)
    assert s.cmd("shares")["shares"][0]["screen"] == screen_name(s)
    second, b = start(2, 2)
    assert {item["id"]: item["access"] for item in s.cmd("shares")["shares"]} == {a: "act", b: "view"}
    assert first != second and loans() == {a, b}
    s.cmd("unshare", a)
    wait_for(lambda: not running(first), "the first adapter to end")
    assert running(second) and loans() == {b}
    assert "loan-1" not in qooers(s)
    third, c = start(1, 2)
    assert running(second) and running(third) and loans() == {b, c}
    s.cmd("quit", "now")
    assert s.proc.wait(timeout=5) == 0
    wait_for(lambda: not running(second) and not running(third), "both adapters to exit")


test_two_active_installs.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_lending_without_the_adapter(s):
    """Nothing can be lent before Controlplaine's own program is here. That is said first, with
    what to do; a button that does nothing says why; and it goes on by itself."""
    adapter = os.path.join(s.dir, "controlplaine-try")
    free = socket.create_server(("127.0.0.1", 0))  # (a port where nobody answers from now on)
    local = f"http://127.0.0.1:{free.getsockname()[1]}"
    free.close()
    s.cmd("set", "agent.local", text=local)
    s.cmd("set", "agent.command", text="controlplaine-try")
    s.cmd("sheet", 1, "settings", "agents")
    ids = lambda: [r["id"] for r in sheet(s)["rows"]]
    needed = sheet_row(s, "needed")["label"]
    assert "controlplaine-try" in needed and "~/.local/bin" in needed and "Permissions" not in needed, needed
    assert {"x86_64": "amd64", "aarch64": "arm64"}.get(os.uname().machine, os.uname().machine) in needed, needed
    # There is no Controlplaine on this machine: it is not offered, and not asked for others.
    assert "no Controlplaine on this machine" in sheet_row(s, "none")["label"]
    assert not {"install-1", "find"} & set(ids()) and "installs" not in s.cmd("settings")["settings"]
    assert ids().index("needed") < ids().index("none") < ids().index("new-server")

    def add(address, paste=False):
        click_row(s, "new-server")
        s.cmd("key", 1, "ctrl+a")
        if paste:
            s.cmd("clip", 1, "set", text=address)
            s.cmd("key", 1, "ctrl+v")
            wait_for(lambda: sheet_row(s, "new-server")["value"] == address.strip(), "the address to be pasted")
            s.cmd("key", 1, "Return")
        else:
            s.type(1, address + "\n")
        click_row(s, "add-install")
        wait_for(lambda: sheet_row(s, "add-install")["label"] == "Add" and "note" in ids(), "it to be asked")
        return sheet_row(s, "note")["label"]

    # What is no address is not taken for one.
    for wrong in ("studio", "studio upstairs.example", "cp.example:", "cp.example:80a", "ftp://cp.example",
                  "me@cp.example", "https://me@cp.example", "https://", "https://cp.example other.example",
                  "https://cp.example|other.example", "https://cp.example\\other", "https://cp.example:70000", ":80",
                  "http://[::1]other.example", "https://[::1", "http://127.0.0.1.example", "http://cp.example"):
        said = add(wrong)
        assert said.startswith("Not added: ") and "install-1" not in ids(), (wrong, said)
    assert "not encrypted" in said, said
    # Pasted from the browser, it comes with the page. Typed, it comes without https://.
    tailnet = "https://a-machine-with-a-long-name.tail0123456.ts.net"
    said = add(tailnet + "/?project=a#/permissions\n", paste=True)
    assert said.startswith("Added a-machine-with") and "did not answer" in said and "Tailscale" in said, said
    said = add("cp.example:8443")
    assert said.startswith("Added cp.example:8443, but") and "Tailscale" not in said, said
    add("Https://Other.example/")
    add(local[len("http://"):] + "/")  # (this machine itself is asked without)
    assert [sheet_row(s, f"install-{n}")["value"] for n in (1, 2, 3, 4)] == [
        tailnet, "https://cp.example:8443", "https://Other.example", local]
    assert "already in the list" in add(tailnet[len("https://"):])
    assert "none" not in ids()
    row = sheet_row(s, "lend-1")
    assert not row["enabled"] and row["value"] == "needs controlplaine-try", row
    s.screenshot("lend-needs")
    # The program comes: the open page sees it by itself.
    with open(adapter, "w") as f:
        f.write("#!/bin/sh\nprintf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    os.makedirs(os.path.join(s.env["HOME"], ".local", "bin"), exist_ok=True)
    os.symlink(adapter, os.path.join(s.env["HOME"], ".local", "bin", "controlplaine-try"))
    wait_for(lambda: "needed" not in ids() and sheet_row(s, "lend-1")["enabled"], "the page to go on")
    assert sheet_row(s, "lend-1")["value"] == ""
    click_row(s, "lend-1")
    assert sheet_row(s, "task-1")["label"] == "demo/main"
    s.alive()


def test_a_page_keeps_its_place(s):
    """When something above goes by itself, what the pointer is on does not jump away from it: a
    press would be for something else, and on a small phone it would be out of sight."""
    alex = Own(s, "Alex", "360x540")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("set", "agent.command", text="controlplaine-try")
    s.cmd("sheet", c, "settings", "agents")
    assert sheet_row(s, "needed", c) and not sheet_row(s, "lend-2", c)["visible"]
    before = row_in_view(s, "lend-2", c)
    s.cmd("move", c, before["x"] + 40, before["y"] + 20)
    place = os.path.join(s.env["HOME"], ".local", "bin")
    os.makedirs(place, exist_ok=True)
    os.symlink("/bin/true", os.path.join(place, "controlplaine-try"))
    wait_for(lambda: "needed" not in [r["id"] for r in sheet(s, c)["rows"]], "the page to go on")
    now = sheet_row(s, "lend-2", c)
    assert now["visible"] and now["enabled"] and now["y"] == before["y"], (before, now)


test_a_page_keeps_its_place.settings = """installs = 2
install.1 = Studio|https://studio.example||
install.2 = Office|https://office.example||
"""

def test_lending_keeps_to_this_machine(s):
    """What is asked without encryption is asked of this machine only, also with a proxy for
    everything. And a name from elsewhere is not cut in the middle of a letter."""
    asked = []
    name = "a" + "Ж" * 40

    def answer(where, line):
        while True:
            try:
                peer, _ = line.accept()
            except OSError:
                return
            with peer:
                asked.append((where, peer.recv(4096).split(b"\r\n")[0].decode()))
                body = json.dumps({"installation_id": "cpi_" + where, "installation": {"name": name},
                                   "owner_features": ["qoo_v1"]}).encode()
                peer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(body) + body)

    with socket.create_server(("127.0.0.2", 8473)) as proxy, socket.create_server(("127.0.0.1", 0)) as here:
        for where in (("proxy", proxy), ("here", here)):
            threading.Thread(target=answer, args=where, daemon=True).start()
        s.cmd("set", "agent.local", text="http://127.0.0.1:1")
        s.cmd("sheet", 1, "settings", "agents")
        for n, (port, says) in enumerate(((here.getsockname()[1], "Added a"), (1, "Added 127.0.0.1:1, but")), 1):
            click_row(s, "new-server")
            s.type(1, f"127.0.0.1:{port}\n")
            click_row(s, "add-install")
            wait_for(lambda: any(r["id"] == f"install-{n}" for r in sheet(s)["rows"]), "it to be added")
            assert sheet_row(s, "note")["label"].startswith(says), sheet_row(s, "note")
        assert asked == [("here", "GET /api/health HTTP/1.1")], asked
        assert sheet_row(s, "install-1")["label"] == "a" + "Ж" * 23
    s.alive()


test_lending_keeps_to_this_machine.env = dict.fromkeys(("http_proxy", "ALL_PROXY", "all_proxy"), "http://127.0.0.2:8473")


def test_this_machine_is_offered_when_it_answers(s):
    """The Controlplaine on this machine is there to start with if there is one, also if it only
    came while the page was open. Once it is taken out of the list it stays out."""
    with socket.create_server(("127.0.0.1", 0)) as before:
        port = before.getsockname()[1]
    s.cmd("set", "agent.local", text=f"http://localhost:{port}")
    s.cmd("sheet", 1, "settings", "agents")
    ids = lambda: [r["id"] for r in sheet(s)["rows"]]
    assert "none" in ids() and "install-1" not in ids()
    with socket.create_server(("127.0.0.1", port)):
        wait_for(lambda: "install-1" in ids() and "find" in ids(), "the one on this machine", timeout=10)
        assert sheet_row(s, "install-1")["label"] == "This machine" and "none" not in ids()
        click_row(s, "install-1", part="tail")
        wait_for(lambda: "install-1" not in ids(), "it to go")
        s.cmd("sheet", 1, "close")
        s.cmd("sheet", 1, "settings", "agents")
        assert "install-1" not in ids() and "none in the list" in sheet_row(s, "none")["label"]
    s.alive()


def test_two_lend_at_once(s):
    """Two admins have the page for lending open. What the one was choosing is
    not the other's; and when one of them leaves, the other's goes on."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write(f"#!/bin/sh\necho $$ >> {s.dir}/started\n"
                "printf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    running = lambda: [p for p in read(os.path.join(s.dir, "started")).split() if os.path.exists(f"/proc/{p}")]
    s.cmd("desktop-name", screen_name(s), 3, "Design")
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    sheet_row(s, "task-1")
    s.cmd("sheet", alex.cursor, "settings", "agents")
    row = sheet_row(s, "lend-1", alex.cursor)
    assert not row["enabled"] and row["label"].startswith("1 is lending"), row
    click_row(s, "lend-2", alex.cursor)
    sheet_row(s, "task-1", alex.cursor)
    assert len(running()) == 2, running()
    s.cmd("sheet", alex.cursor, "close")
    wait_for(lambda: len(running()) == 1, "the other's to be put down")
    click_row(s, "task-1")
    assert sheet_row(s, "lend-go")["enabled"]
    s.cmd("sheet", 1, "close")
    wait_for(lambda: not running(), "both to be put down")
    # Asked for from a desktop, it is that one that is offered: also after the
    # other choice was looked at.
    s.cmd("sheet", 1, "desktop", screen_name(s), 3)
    click_row(s, "share")
    click_row(s, "lend-1")
    assert sheet_row(s, "lend-desktop")["pick"] == "Design"
    pick(s, "lend-desktop", "All of them")
    pick(s, "lend-desktop", "Design")
    assert sheet_row(s, "lend-desktop")["pick"] == "Design"
    click_row(s, "task-1")
    assert "on Design on " + screen_name(s) + " only" in sheet_row(s, "lend-summary")["label"]
    go = row_in_view(s, "lend-go")
    assert go["enabled"] and sheet_row(s, "lend-summary")["visible"]
    s.cmd("desktop-remove", screen_name(s), 3)
    # Even before the periodic rebuild, the old button cannot lend more widely.
    s.cmd("click", 1, go["x"] + 15, go["y"] + 15)
    wait_for(lambda: not sheet_row(s, "lend-go")["enabled"], "the choice to go away")
    assert "desktop is gone" in sheet_row(s, "lend-summary")["label"]
    assert not sheet_row(s, "lend-keep")["enabled"]
    pick(s, "lend-desktop", "All of them")
    wait_for(lambda: sheet_row(s, "lend-go")["enabled"], "the tasks once more")
    assert "all desktops" in sheet_row(s, "lend-summary")["label"]
    s.cmd("sheet", 1, "close")
    s.alive()


test_two_lend_at_once.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_defaults_give_way_to_settings(s):
    """What a start script proposes counts only where nothing was chosen."""
    def moved():
        s.cmd("key", 1, "ctrl+alt+2")
        at = desktops(s)["HEADLESS-1"][0]
        s.cmd("desktop", 1, 1)
        return at == 2
    assert moved()  # (Alt, as proposed)
    s.cmd("set", "mod", "super")
    assert not moved()
    s.cmd("set", "mod", "alt")
    assert moved()


test_defaults_give_way_to_settings.env = {"QOO_DEFAULT_MOD": "alt", "QOO_MOD": None}
test_defaults_give_way_to_settings.settings = ""


def test_input_hints_follow_the_viewer(s):
    """A finger still pinches on a tablet. The shortcut list can be found without its button."""
    sam = Own(s, "Sam", "820x1180", home=True)
    s.cmd("person", sam.who, "shortcuts", "mac")
    for size, pinch in (("820x1180", False), ("820x1180+touch", True), ("390x750+touch", True)):
        s.cmd("audience", sam.id, "size", size)
        sam.cmd("sheet", "settings", "screens")
        assert any("Pinch" in r["label"] for r in sheet(s, sam.cursor)["rows"]) == pinch
    sam.cmd("sheet", "settings", "general")
    assert any("search" in r["label"] and "keys" in r["label"] for r in sheet(s, sam.cursor)["rows"])
    sam.cmd("launcher", "close")
    sam.cmd("launcher", "open")
    s.type(sam.cursor, "keys\n")
    assert sheet(s, sam.cursor)["kind"] == "shortcuts"
    sam.cmd("launcher", "close")
    s.cmd("audience", sam.id, "size", "820x1180+touch")
    sam.cmd("launcher", "open")
    m = sheet(s, sam.cursor)
    sam.cmd("click", m["x"] + m["width"] - 55, m["y"] + 11)
    assert sheet(s, sam.cursor)["kind"] == "shortcuts"
