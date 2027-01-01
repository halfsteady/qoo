"""The panel, menus, lists, Apps and shortcuts."""
import contextlib
import json
import os
import re
import signal
import struct
import subprocess
import time
import urllib.parse
import urllib.request

from support import (
    wait_for, Vnc, read, expect_file, panel_item, sheet, sheet_row, person, CAN, pick, row_in_view,
    click_row, right_click, desktop_names, desktops, shot_pixel, shot_image, steady, Guest, overview,
    infinite, lend, screen_name, Told, titled, refused, no_admin, level, Browser, Own, tap, where,
    view_of, the_door, started_by, items, find_rows, find_shortcuts, shortcut_keys, watched,
)


def test_panel(s):
    """The panel acts for whichever cursor clicks it."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 350)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 550)
    win_b = s.terminal(two, b)["id"]
    kinds = [i["kind"] for i in wait_for(
        lambda: len(s.cmd("panel")["items"]) >= 6 and s.cmd("panel")["items"], "the panel")]
    assert kinds.count("window") == 2 and kinds.count("cursor") == 2, kinds
    assert "apps" in kinds and "clock" in kinds

    # Windows open below the panel, never under it.
    height = s.cmd("panel")["height"]
    assert all(w["y"] >= height for w in s.windows().values())

    # Cursor 2 clicks window A's button: A gets cursor 2's focus as well.
    # Cursor 1 is not disturbed.
    s.cmd("move", two, *panel_item(s, "window", win_a))
    s.cmd("button", two, "left")
    assert s.cursors()[two]["focus"] == win_a
    assert s.cursors()[1]["focus"] == win_a
    assert sorted(s.windows()[win_a]["focused_by"]) == [1, two]
    # Two cursors are in A now, so clicking its button again must not hide it.
    s.cmd("button", two, "left")
    assert not s.windows()[win_a]["minimized"]

    # Back to B. Clicking the button of the window only I am in hides it...
    s.cmd("move", two, *panel_item(s, "window", win_b))
    s.cmd("button", two, "left")
    assert s.cursors()[two]["focus"] == win_b
    s.cmd("button", two, "left")
    assert s.windows()[win_b]["minimized"]
    assert s.cursors()[two]["focus"] is None  # A is cursor 1's; not taken over
    s.type(1, "one keeps typing\n")
    expect_file(a, "one keeps typing\n")
    time.sleep(0.3)
    s.screenshot("minimized")

    # ...and clicking it once more brings it back, focused for me only.
    s.cmd("button", two, "left")
    assert not s.windows()[win_b]["minimized"]
    assert s.cursors()[two]["focus"] == win_b
    assert s.cursors()[1]["focus"] == win_a
    s.type(two, "two is back\n")
    expect_file(b, "two is back\n")

    # "Apps" opens the launcher of the cursor that clicked it.
    s.cmd("move", two, *panel_item(s, "apps"))
    s.cmd("button", two, "left")
    assert s.cursors()[two]["launcher"] and not s.cursors()[1]["launcher"]
    s.cmd("button", two, "left")
    assert not s.cursors()[two]["launcher"]
    s.alive()


def test_launcher_belongs_to_one_cursor(s):
    """A cursor's launcher takes that cursor's keys and nobody else's."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 400, 350)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 550)
    win_b = s.terminal(two, b)["id"]
    s.type(1, "before\n")
    expect_file(a, "before\n")

    s.cmd("key", 1, "alt+space")
    assert s.cursors()[1]["launcher"]
    s.type(1, "mousep")
    s.type(two, "two types while one searches\n")
    expect_file(b, "two types while one searches\n")
    state = s.cmd("launcher", 1)["launcher"]
    assert state["query"] == "mousep", state
    assert state["results"][0] == "Mousepad", state
    assert read(a) == "before\n", "the launcher's keys leaked into the terminal"
    assert s.cursors()[1]["focus"] == win_a  # focus is kept for afterwards

    # Cursor 2 opens its own at the same time; Escape closes only that one.
    s.cmd("key", two, "alt+space")
    s.type(two, "thu")
    assert s.cmd("launcher", two)["launcher"]["results"][0].startswith("Thunar")
    assert s.cmd("launcher", 1)["launcher"]["query"] == "mousep"
    time.sleep(0.3)
    s.screenshot("two-launchers")
    s.cmd("key", two, "Escape")
    assert not s.cursors()[two]["launcher"] and s.cursors()[1]["launcher"]
    s.type(two, "and again\n")
    expect_file(b, "two types while one searches\nand again\n")

    # Another cursor cannot click through or operate my launcher.
    mine = s.cmd("launcher", 1)["launcher"]
    s.cmd("move", two, mine["x"] + 100, mine["first_row_y"] + 10)
    assert s.q.raw(f"button {two} left")["code"] == "busy"
    assert s.cursors()[1]["launcher"] and s.cursors()[two]["focus"] == win_b

    # Enter starts the app, and its window is cursor 1's alone.
    before = set(s.windows())
    s.cmd("key", 1, "Return")
    assert not s.cursors()[1]["launcher"]
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    assert s.cursors()[1]["focus"] == editor
    assert s.cursors()[two]["focus"] == win_b

    # Choosing with the mouse: right-click the desktop, click a row.
    s.cmd("move", two, 60, 860)
    s.cmd("button", two, "right")
    s.type(two, "foot")
    state = s.cmd("launcher", two)["launcher"]
    row = state["results"].index("Foot")
    before = set(s.windows())
    s.cmd("move", two, state["x"] + 100,
          state["first_row_y"] + row * state["row_height"] + 10)
    s.cmd("button", two, "left")
    term = wait_for(lambda: set(s.windows()) - before, "a terminal from the launcher").pop()
    assert s.cursors()[two]["focus"] == term
    assert s.cursors()[1]["focus"] == editor

    # Anything that matches no app is run as a command.
    marker = os.path.join(s.dir, "ran")
    s.cmd("launcher", 1, "open")
    s.type(1, f"touch {marker}")
    assert s.cmd("launcher", 1)["launcher"]["results"] == []
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(marker), "the typed command to run")

    # A cursor that goes away takes its launcher with it.
    three = s.new_cursor()
    s.cmd("launcher", three, "open")
    s.type(three, "abc")
    s.cmd("cursor-remove", three)
    assert three not in s.cursors()
    s.type(1, "x")
    s.alive()


def test_desktop_menu(s):
    """Right-clicking a desktop in the panel gives its menu: go there, name
    it, add one after it, take it away. Each screen keeps its own row, and
    the names are remembered."""
    out = "HEADLESS-1"
    f = os.path.join(s.dir, "a.txt")
    assert desktop_names(s) == ["", "", "", ""]

    right_click(s, 1, *panel_item(s, "desktop", 2))
    menu = sheet(s)
    assert menu["kind"] == "menu" and menu["title"] == "Desktop 2", menu
    assert [r["id"] for r in menu["rows"] if r["kind"] == "item"] == \
        ["go", "rename", "colour", "infinite", "add", "remove", "share", "settings"], menu
    assert [r["id"] for r in menu["rows"] if r["kind"] == "choice"] == ["who-everyone"], menu  # (nobody else is here)
    area = s.outputs()[out]["usable"]
    assert menu["y"] >= area["y"] and menu["x"] >= 0 and \
        menu["y"] + menu["height"] <= area["y"] + area["height"], menu
    assert s.cursors()[1]["launcher"]

    # Rename: a one-line question; Enter keeps it.
    click_row(s, "rename")
    assert sheet(s)["kind"] == "prompt"
    s.type(1, "Mail\n")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", ""], "desktop 2 to be called Mail")
    assert not s.cursors()[1]["launcher"]
    wide = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktop" and i["id"] == 2)
    narrow = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktop" and i["id"] == 1)
    assert wide["width"] > narrow["width"], (wide, narrow)

    # Go there from the menu; the row for where I am is switched off.
    right_click(s, 1, *panel_item(s, "desktop", 2))
    assert sheet(s)["title"].startswith("Mail")
    s.screenshot("menu")
    click_row(s, "go")
    assert desktops(s)[out][0] == 2
    right_click(s, 1, *panel_item(s, "desktop", 2))
    assert sheet_row(s, "go")["enabled"] is False

    # A new one after it, which I am taken to.
    click_row(s, "add")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", "", ""], "a fifth desktop")
    assert desktops(s)[out][0] == 3

    # Taking away the one I am on: its window and I go to the one before.
    win = s.terminal(1, f)["id"]
    assert desktops(s)[out][1][2] == [win]
    right_click(s, 1, *panel_item(s, "desktop", 3))
    click_row(s, "remove")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", ""], "the new desktop to go")
    current, windows = desktops(s)[out]
    assert current == 2 and windows[1] == [win], (current, windows)
    s.type(1, "still here\n")
    expect_file(f, "still here\n")

    # Escape, or a click somewhere else, puts a menu away.
    right_click(s, 1, *panel_item(s, "desktop", 1))
    s.cmd("key", 1, "Escape")
    assert not s.cursors()[1]["launcher"]
    right_click(s, 1, *panel_item(s, "desktop", 1))
    s.cmd("move", 1, 1200, 700)
    s.cmd("button", 1, "left")
    assert not s.cursors()[1]["launcher"] and desktop_names(s) == ["", "Mail", "", ""]

    # The keyboard works a menu too: down to "rename", Enter.
    right_click(s, 1, *panel_item(s, "desktop", 4))
    for key in ("Down", "Down", "Return"):
        s.cmd("key", 1, key)
    assert sheet(s)["kind"] == "prompt"
    s.type(1, "Music\n")
    wait_for(lambda: desktop_names(s) == ["", "Mail", "", "Music"], "desktop 4 to be called Music")

    # The same from the control socket.
    assert s.cmd("desktop-add", out, text="Late")["desktop"] == 5
    s.cmd("desktop-name", out, 1, text="Home")
    assert desktop_names(s) == ["Home", "Mail", "", "Music", "Late"]
    s.cmd("desktop-remove", out, 5)
    s.cmd("desktop-name", out, 4)
    assert desktop_names(s) == ["Home", "Mail", "", ""]
    assert s.q.cmd("desktop-remove", out, 9)["ok"] is False
    assert s.cmd("settings")["settings"]["desktops." + out] == "Home|Mail||"

    # A screen that was set up before comes back as it was.
    s.cmd("set", "desktops.HEADLESS-2", text="Left|Right")
    name = s.cmd("output-add", "1280x720")["name"]
    assert name == "HEADLESS-2" and desktop_names(s, name) == ["Left", "Right"]
    assert desktop_names(s) == ["Home", "Mail", "", ""]  # (each screen its own)
    s.cmd("output-remove", name)

    # A screen keeps one desktop.
    for _ in range(3):
        s.cmd("desktop-remove", out, 1)
    assert desktop_names(s) == [""] and s.q.cmd("desktop-remove", out, 1)["ok"] is False
    assert win in s.windows() and desktops(s)[out] == (1, [[win]])

    # The bar has a menu of its own, and a lent cursor gets none of these.
    assert s.cmd("sheet", 1, "panel", out)["open"]
    assert [r["id"] for r in sheet(s)["rows"] if r["kind"] == "item"][:6] == \
        ["apps", "mine", "running", "notices", "add", "settings"]
    click_row(s, "add")
    wait_for(lambda: len(desktop_names(s)) == 2, "a desktop from the bar's menu")
    lent = s.cmd("share", "new", "bot")["share"]["cursor"]
    assert s.cmd("sheet", lent, "desktop", out, 1)["open"] is False
    assert s.cmd("sheet", lent, "settings")["open"] is False
    s.screenshot("desktop-menu")
    s.alive()


def test_taskbar_window_actions(s):
    """Waybar minimizes, restores and closes the selected window, leaving the other alone."""
    s.cmd("move", 1, 400, 350)
    one, two = [s.spawn_window(1, f"foot -T {title} sleep 60")["id"] for title in ("One", "Two")]
    config = os.path.join(s.dir, "waybar.json")
    with open(config, "w") as f:
        json.dump({"layer": "top", "position": "bottom", "height": 30,
                   "modules-center": ["wlr/taskbar"],
                   "wlr/taskbar": {"format": "{title}", "on-click": "activate",
                                   "on-click-middle": "minimize", "on-click-right": "close"}}, f)
    style = os.path.join(s.dir, "waybar.css")
    with open(style, "w") as f:
        f.write("#taskbar button { min-width: 120px; padding: 0; margin: 0; }\n")
    s.cmd("spawn", 1, text=f"waybar -c {config} -s {style}")
    wait_for(lambda: any(l["namespace"] == "waybar" and l["mapped"] for l in s.layers()),
             "the taskbar", timeout=20)
    time.sleep(0.5)
    s.cmd("move", 1, 740, 885)
    s.cmd("button", 1, "left")
    time.sleep(0.2)
    chosen = s.cursors()[1]["focus"]
    other, = {one, two} - {chosen}
    s.cmd("button", 1, "middle")
    wait_for(lambda: s.windows()[chosen]["minimized"], "minimized from the taskbar")
    assert not s.windows()[other]["minimized"]
    s.cmd("button", 1, "left")
    wait_for(lambda: not s.windows()[chosen]["minimized"] and s.cursors()[1]["focus"] == chosen,
             "restored from the taskbar")
    s.cmd("button", 1, "right")
    wait_for(lambda: chosen not in s.windows(), "closed from the taskbar")
    assert set(s.windows()) == {other} and not s.windows()[other]["minimized"]


test_taskbar_window_actions.dbus = True


def test_a_search_in_somebody_elses_picture(s):
    """A second cursor sees neither the query nor how many rows came back."""
    s.cmd("move", 1, 600, 350)
    share, agent = lend(s, "helper")
    c = share["cursor"]
    agent.cmd("move", c, 1500, 780)
    menu = s.cmd("launcher", 1, "open")["launcher"]
    x, y = menu["x"] + 25, menu["y"]
    first, last = y + 21, y + menu["height"] - 15
    grey = (51, 56, 69)

    def check():
        image = agent.cmd("shot", "cursor", c)
        assert shot_pixel(image, x, first) == shot_pixel(image, x, last) == grey

    check()
    s.type(1, "zzznothingmatches")
    assert y + s.cmd("launcher", 1)["launcher"]["height"] < last
    check()
    # Nor do they learn it from where they can press.
    for at in (first, last):
        reply = agent.raw(f"click {c} {x} {at}")
        assert refused(reply, "busy") and not reply["dispatched"], (at, reply)
    s.cmd("launcher", 1, "close")
    assert shot_pixel(agent.cmd("shot", "cursor", c), x, first) != grey
    # One on a screen of somebody's own is not in this picture, and nothing is covered for it.
    alex = Own(s, "Alex", "1000x700")
    menu = s.cmd("launcher", alex.cursor, "open")["launcher"]
    image = agent.cmd("shot", "cursor", c)
    assert shot_pixel(image, menu["x"] + 25, menu["y"] + 21) != grey, menu
    s.alive()


def test_private_sheets(s):
    """Private menus, settings and text prompts stay covered in the
    other viewer's picture. The regular desktop menu can still be shared."""
    out = screen_name(s)
    share, viewer = lend(s, "windows=all", "review")
    c = share["cursor"]
    viewer.cmd("move", c, 50, 800)
    s.cmd("move", 1, 700, 400)

    def covered():
        page = sheet(s)
        x, y = page["x"] + 20, page["y"] + 20
        return shot_pixel(viewer.cmd("shot", "cursor", c), x, y) == (51, 56, 69)

    results = []
    for what in (("person", person(s, 1)), ("settings", "desktops"), ("desktop", out, 1)):
        s.cmd("sheet", 1, *what)
        results.append(covered())
        if what[0] == "person":
            click_row(s, "rename")
            assert sheet(s)["kind"] == "prompt"
            results.append(covered())
        s.cmd("sheet", 1, "close")
    assert results == [True, True, True, False], results

    # A scaled opaque window behind the sheet cannot replace the cover.
    app = Told(s, 1)
    app.new("paper")
    app.do("opaque", "paper")
    s.cmd("desktop-infinite", out, 1, "on")
    s.cmd("view", 1, "zoom", 0.7)
    s.cmd("sheet", 1, "settings", "desktops")
    assert covered()


def test_desktop_menu_widget_visibility(s):
    """The menu follows the visibility of all the widgets it lists."""
    out = screen_name(s)
    widget = s.spawn_window(1, "foot -T clock -e cat")["id"]
    s.cmd("widget", widget, "on")
    share, viewer = lend(s, "windows=all", "review")
    c = share["cursor"]
    viewer.cmd("move", c, 50, 800)
    s.cmd("move", 1, 700, 400)
    s.cmd("sheet", 1, "desktop", out, 1)

    def covered():
        row = sheet_row(s, f"widget-{widget}")
        return shot_pixel(viewer.cmd("shot", "cursor", c), row["x"] + 8, row["y"] + 8) == (51, 56, 69)

    assert not covered()
    level(s, c, "window", widget, "box")
    assert covered()
    level(s, c, "window", widget, "see")
    assert not covered()


def test_only_the_desktops_in_the_list_count(s):
    """The list stays readable if both cursors are kept off the absent desktop."""
    out = screen_name(s)
    s.cmd("move", 1, 300, 300)
    s.cmd("output", out, "mode", "500x640")
    s.cmd("desktop-name", out, 2, "Payroll")
    share, agent = lend(s, "windows=all", "reader")
    c = share["cursor"]
    s.new_cursor("Robin")  # (somebody has to be an admin)
    s.cmd("person", person(s, 1), "admin", "off")
    s.cmd("desktop-open", out, 2, c, "off")
    s.cmd("desktop-open", out, 2, 1, "off")
    s.cmd("click", 1, *panel_item(s, "desktops", 1))
    grey = (51, 56, 69)

    def covered(row):
        picture = agent.cmd("shot", "cursor", c)
        return shot_pixel(picture, row["x"] + 15, row["y"] + 10) == grey

    assert "Payroll" not in json.dumps(sheet(s))
    assert not covered(sheet_row(s, "desktop-1"))
    s.cmd("desktop-open", out, 2, 1, "on")
    assert covered(sheet_row(s, "desktop-2"))
    s.cmd("desktop-open", out, 2, c, "on")
    assert not covered(sheet_row(s, "desktop-2"))
    s.cmd("sheet", 1, "close")
    s.cmd("person", person(s, 1), "admin", "on")

    # The menu can hang where the pointer is, for a different output.
    s.cmd("output-add", "800x600", "SIDE")
    s.cmd("desktop-name", "SIDE", 2, "Elsewhere")
    limited, fenced = lend(s, "windows=all", f"screen={out}", "limited")
    s.cmd("move", 1, 120, 180)
    s.cmd("sheet", 1, "desktop", "SIDE", 2)
    go = sheet_row(s, "go")
    assert not covered(go)
    shot = fenced.cmd("shot", "cursor", limited["cursor"])
    assert shot_pixel(shot, go["x"] + 15, go["y"] + 10) == grey


def test_a_press_on_somebody_elses_launcher(s):
    """Nothing happens where somebody else has a launcher or a menu open. Whoever clicks
    there is told so, and is where they were."""
    s.cmd("move", 1, 500, 400)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("move", cid, 1500, 100)
    s.cmd("launcher", 1, "open")
    menu = s.cmd("launcher", 1)["launcher"]
    x, y = menu["x"] + menu["width"] // 2, menu["y"] + menu["height"] // 2
    where = lambda: (s.cursors()[cid]["x"], s.cursors()[cid]["y"])
    was = where()

    def tried():
        return [agent.raw(f"guard frame={agent.cmd('shot', 'cursor', cid)['frame']} {words}") for words in (
            f"click {cid} {x} {y}", f"drag {cid} {x + 90} {y} {x + 140} {y + 20}", f"scroll-at {cid} {x} {y} 1")]
    for reply in tried():
        assert not reply["ok"] and reply["code"] == "busy" and not reply["dispatched"], reply
    assert where() == was and s.cmd("launcher", 1)["launcher"]
    s.cmd("launcher", 1, "close")
    time.sleep(0.3)
    told = tried()
    assert all(reply["ok"] for reply in told) and where() != was, told
    s.alive()


def test_tile_selection_when_the_keyboard_opens(s):
    """The same action stays selected whether it fits as a tile or a row."""
    alex = Own(s, "Alex", "390x750")
    alex.cmd("click", *alex.item("apps"))
    menu = lambda: sheet(s, alex.cursor)
    settings = next(i for i, tile in enumerate(menu()["tiles"]) if tile["name"] == "Settings")
    alex.cmd("key", "Up")
    for _ in range(settings):
        alex.cmd("key", "Right")
    assert menu()["tile"] == settings, menu()
    for _ in range(2):
        s.cmd("audience", alex.id, "size", "390x240")
        short = menu()
        assert not short["tiles"] and short["results"][short["selected"]] == "Settings", short
        s.cmd("audience", alex.id, "size", "390x750")
        assert menu()["tile"] == settings, menu()
    alex.cmd("key", "Return")
    assert menu()["kind"] == "settings", menu()


def test_tile_on_a_phone(s):
    """Empty space never activates a different app. A tap activates the tile under it."""
    alex = Own(s, "Alex", "320x600")
    phone = watched(s, alex)
    alex.cmd("click", *alex.item("apps"))
    menu = lambda: sheet(s, alex.cursor)
    tile = next(t for t in menu()["tiles"] if t["name"] == "Settings")
    x, y = tile["x"] + tile["width"] // 2, tile["y"] + tile["height"] // 2
    alex.cmd("move", x, y)
    picked = menu()["tile"]
    assert picked >= 0
    alex.cmd("click", menu()["x"] + 30, menu()["y"] + 20)
    assert menu()["tile"] == picked, menu()
    phone.pointer(x, y, 1)
    phone.pointer(x, y, 0)
    wait_for(lambda: (menu() or {}).get("kind") == "settings", "a tap on Settings")
    phone.close()


def test_tiles_with_many_apps(s):
    """A long list of installed apps cannot crowd qoo's own actions out of Apps."""
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps, exist_ok=True)
    for i in range(260):
        with open(os.path.join(apps, f"app-{i}.desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName=Example {i}\nExec=true\n")
    menu = s.cmd("launcher", 1, "open")["launcher"]
    assert "Settings" in [t["name"] for t in menu["tiles"]], menu["tiles"]
    alex = Own(s, "Alex", "390x240")
    short = alex.cmd("launcher", "open")["launcher"]
    assert not short["tiles"]
    alex.cmd("key", "End")
    assert sheet(s, alex.cursor)["selected"] > 240
    s.cmd("audience", alex.id, "size", "390x750")
    assert sheet(s, alex.cursor)["tile"] >= 0


def test_qoos_own_apps_are_one_press_away(s):
    """Settings, Qooers and the rest of qoo itself are over the list of apps until something is typed."""
    menu = lambda who=1: s.cmd("launcher", who)["launcher"]
    names = lambda told: [t["name"] for t in told["tiles"]]
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 700, 300)
    told = s.cmd("launcher", 1, "open")["launcher"]
    own = names(told)
    assert [n for n in own if n not in ("Widgets", "Lock screen")] == ["Desktops", "Mine", "Qooers", "Settings", "Quit qoo"], own
    assert not set(own) & set(told["results"]) and told["tile"] == -1 and told["selected"] == 0, told
    assert told["y"] < told["tiles"][0]["y"] and told["tiles"][0]["y"] + told["tiles"][0]["height"] <= told["first_row_y"], told
    s.screenshot("own-apps")

    # With keys: they are one row, before the first and after the last.
    last = len(told["results"]) - 1
    for key, tile, row in (("Up", 0, 0), ("Right", 1, 0), ("Left", 0, 0), ("Left", len(own) - 1, 0), ("Right", 0, 0), ("Down", -1, 0),
                           ("Up", 0, 0), ("Up", -1, last), ("Down", 0, last), ("Down", -1, 0), ("Down", -1, 1)):
        s.cmd("key", 1, key)
        assert (menu()["tile"], menu()["selected"]) == (tile, row), (key, menu())
    s.cmd("key", 1, "End")
    assert (menu()["tile"], menu()["selected"]) == (-1, last), menu()

    # What is typed is searched for in all there is, and they come back when it is gone.
    s.type(1, "settin")
    told = menu()
    assert told["tiles"] == [] and told["results"][0] == "Settings" and told["selected"] == 0, told
    s.cmd("key", 1, "ctrl+u")
    assert names(menu()) == own, menu()

    # With the pointer: a row, one of them, and what each does.
    def over(name):
        t = next(t for t in menu()["tiles"] if t["name"] == name)
        s.cmd("move", 1, t["x"] + t["width"] // 2, t["y"] + t["height"] // 2)
        return own.index(name)
    s.cmd("move", 1, menu()["x"] + 200, menu()["first_row_y"] + menu()["row_height"] + 10)
    assert (menu()["tile"], menu()["selected"]) == (-1, 1), menu()
    assert menu()["tile"] == over("Qooers") or menu()["tile"] == own.index("Qooers"), menu()
    s.cmd("button", 1, "left")
    assert menu()["kind"] == "qooers", menu()
    for name, kind, title in (("Settings", "settings", None), ("Quit qoo", "menu", "Quit qoo?")):
        s.cmd("key", 1, "Escape")
        while menu():
            s.cmd("key", 1, "Escape")
        if name == "Quit qoo":
            s.spawn_window(1, "foot") # (so that it asks)
        s.cmd("launcher", 1, "open")
        over(name)
        s.cmd("button", 1, "left")
        assert menu()["kind"] == kind and title in (None, menu()["title"]), menu()
    s.cmd("key", 1, "Escape")
    s.cmd("launcher", 1, "open")
    over("Desktops")
    s.cmd("button", 1, "left")
    screen = lambda: s.cmd("overview")["screens"][0]
    assert menu() is None and screen()["open"], (menu(), screen())
    s.cmd("overview", 1, "off")

    # A press beside them all changes nothing of what is lit, which is what Enter starts.
    s.cmd("launcher", 1, "open")
    over("Settings")
    s.cmd("move", 1, menu()["x"] + 60, menu()["y"] + 20)
    s.cmd("button", 1, "left")
    assert menu()["tile"] == own.index("Settings"), menu()
    s.cmd("key", 1, "Return")
    assert menu()["kind"] == "settings", menu()
    s.cmd("key", 1, "Escape")
    while menu():
        s.cmd("key", 1, "Escape")

    # An agent has none of them; and somebody who has no say here cannot end it from there.
    share = s.cmd("share", "new", "helper")["share"]
    told = s.cmd("launcher", share["cursor"], "open")["launcher"]
    assert told["tiles"] == [] and not set(own) & set(told["results"]), told
    s.cmd("person", person(s, two), "admin", "off")
    s.cmd("launcher", two, "open")
    assert "Settings" in names(menu(two)) and "Quit qoo" not in names(menu(two)), menu(two)
    s.cmd("launcher", two, "close")


def test_shortcuts_in_apps(s):
    """A reference only. The keys it gives bring the focused window along."""
    s.cmd("move", 1, 650, 320)
    w = s.spawn_window(1, "foot")["id"]
    # Even the complete word stays editable, including in a longer search.
    found = find_rows(s, 1, "shortcuts")
    assert found["query"] == "shortcuts" and found["results"][0] == "Shortcuts", found
    s.type(1, " for work")
    assert sheet(s)["query"] == "shortcuts for work"
    s.cmd("key", 1, "ctrl+u")
    s.cmd("click", 1, found["x"] + found["width"] - 45, found["y"] + 26)
    assert shortcut_keys(sheet(s))
    s.cmd("key", 1, "BackSpace")
    assert sheet(s)["tiles"]
    menu = find_shortcuts(s, 1, "short")
    keys = shortcut_keys(menu)
    assert keys["Show all desktops"] == "Alt+W" and "Go home" not in keys
    assert keys["Maximize or restore"] == "Alt+F" and "Move the view" not in keys
    assert keys["Lock screen"] == "Alt+L" and keys["Quit qoo"] == "Alt+Shift+E"
    s.screenshot("shortcuts")
    s.cmd("key", 1, "End")
    assert sheet(s)["selected"] == len(keys) - 1
    s.type(1, "shift BRING")
    bring = "Bring this window with me"
    assert shortcut_keys(sheet(s)) == {bring: "Alt+Ctrl+Shift+1…9"}
    s.cmd("click", 1, menu["x"] + 40, menu["first_row_y"] + 14)
    s.cmd("key", 1, "Return")
    assert shortcut_keys(sheet(s)) and s.windows()[w]["desktop"] == 1
    s.cmd("key", 1, "ctrl+u")
    s.type(1, "echo hello\n")
    assert shortcut_keys(sheet(s)) == {}
    s.cmd("key", 1, "Escape")
    # Exercise the chords the list actually supplied against the keyboard handler.
    # The IPC key name "W" would add Shift to the chord.
    def press(action):
        s.cmd("key", 1, keys[action].lower())

    press("Show all desktops")
    assert overview(s)["open"]
    s.cmd("key", 1, "Escape")
    for action, field, value in (("Maximize or restore", "tile", "maximized"),
                                 ("Toggle always on top", "on_top", True),
                                 ("Toggle full screen", "fullscreen", True)):
        before = s.windows()[w][field]
        press(action)
        assert s.windows()[w][field] == value, action
        press(action)
        assert s.windows()[w][field] == before, action
    # The steps of a snap, each with the first of its two keys. (No thirds: it is not wide.)
    third = "From a half, snap to a third"
    for action, tile in (("Snap to half the screen", "left"), ("From a half, snap to a quarter", "top-left"),
                         ("From a quarter, snap to the top or bottom", "top")):
        s.cmd("key", 1, keys[action].split(" / ")[0])
        assert s.windows()[w]["tile"] == tile, action
    s.cmd("tile", w, "none")
    assert third not in keys
    s.cmd("key", 1, keys[bring].replace("1…9", "2"))
    assert s.windows()[w]["desktop"] == s.cursors()[1]["desktop"] == 2

    s.cmd("desktop-infinite", screen_name(s), 2, "on")
    keys = shortcut_keys(find_shortcuts(s, 1, "keys"))
    assert keys["Move the view"] == "Alt+Shift+Arrow" and "Maximize or restore" not in keys
    share, agent = lend(s, "helper")
    keys = shortcut_keys(find_shortcuts(s, share["cursor"], "shortcuts", agent))
    assert not {"Open Settings", "Quit qoo", "Lock screen", "Take a screenshot"} & keys.keys()

    s.cmd("output-add", "2560x1080")
    s.cmd("send", w, "screen", "HEADLESS-2")
    wide = s.outputs()["HEADLESS-2"]["usable"]
    s.cmd("move", 1, wide["x"] + 900, 500)
    s.cmd("focus", 1, w)
    chord = shortcut_keys(find_shortcuts(s, 1, "shortcuts"))[third]
    s.screenshot("wide")
    s.cmd("key", 1, "Escape")
    for tile in ("left", "left-third"):
        s.cmd("key", 1, chord.split(" / ")[0])
        assert s.windows()[w]["tile"] == tile, tile


test_shortcuts_in_apps.env = {"QOO_LOCK_PASSWORD": "test"}


def test_shortcuts_on_my_screen(s):
    """Shortcuts on a phone follow the configured modifier and this person's access."""
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps, exist_ok=True)
    with open(os.path.join(apps, "keyboard.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Keyboard Settings\nExec=true\n")
    alex = Own(s, "Alex", "320x600")
    no_admin(s, alex.cursor)
    w = s.spawn_window(1, "foot")["id"]
    level(s, alex.cursor, "window", w, "type")
    alex.cmd("focus", w)
    menu = alex.cmd("launcher", "open")["launcher"]
    alex.cmd("click", menu["x"] + menu["width"] - 45, menu["y"] + 26)
    assert sheet(s, alex.cursor)["tiles"]  # no Shortcuts button at this width
    keys = shortcut_keys(find_shortcuts(s, alex.cursor, "keyboard"))
    assert keys["Go home"] == "Super+Ctrl+0" and keys["Take a screenshot"] == "Super+Shift+S"
    assert not {"Show all desktops", "Quit qoo", "Lock screen",
                "Bring this window with me", "Close window", "Minimize window"} & keys.keys()
    # The bottom of the Apps button is part of the same touch target.
    menu = sheet(s, alex.cursor)
    alex.cmd("click", menu["x"] + menu["width"] - 45, menu["y"] + 46)
    assert sheet(s, alex.cursor)["tiles"]
    find_shortcuts(s, alex.cursor, "keyboard")
    alex.cmd("key", "End")
    s.cmd("audience", alex.id, "size", "320x240")
    menu = sheet(s, alex.cursor)
    assert menu["selected"] == len(keys) - 1 and menu["y"] + menu["height"] <= 240
    alex.cmd("key", "Escape")
    # Even without Open apps, one can still read the reference.
    level(s, alex.cursor, "opens", "off")
    assert "Open a terminal" not in shortcut_keys(find_shortcuts(s, alex.cursor, "keys"))
    alex.cmd("key", "Escape")
    alex.cmd("key", keys["Go home"])
    assert alex.now()["home"] == alex.who and s.cursors()[1]["desktop"] == 1


test_shortcuts_on_my_screen.env = {"QOO_MOD": "super", "QOO_LOCK_PASSWORD": "test"}


def test_launcher_runs_commands(s):
    """What is typed can always be run as a command, says so when it cannot,
    and quitting asks first."""
    launcher = lambda: s.cmd("launcher", 1)["launcher"]

    def look_for(text):
        s.cmd("key", 1, "ctrl+u")
        s.type(1, text)
        return launcher()
    s.cmd("launcher", 1, "open")
    assert launcher()["run_row"] == -1
    # The name of a program, and no app's: that comes first.
    found = look_for("top")
    assert found["run_row"] == 0 and found["runs"] and "Lock screen" not in found["results"], found
    # The name of an app: the app does. (There is no program of that name, and
    # with an app to start there is no need to say so.)
    found = look_for("settings")
    assert found["results"][0] == "Settings" and found["run_row"] == -1, found
    assert not found["runs"]
    # No such program: Enter leaves it there to be put right.
    found = look_for("firefxo --help")
    assert found["results"] == [] and found["run_row"] == 0 and not found["runs"], found
    s.cmd("key", 1, "Return")
    assert launcher() and launcher()["query"] == "firefxo --help"
    s.screenshot("no-such-program")
    out = os.path.join(s.dir, "ran")
    look_for(f"echo hello > {out}")
    s.cmd("key", 1, "Return")
    expect_file(out, "hello\n")
    assert launcher() is None

    # Moving about: the wheel does not leave Enter on a row out of sight.
    s.cmd("launcher", 1, "open")
    s.cmd("key", 1, "End")
    last = launcher()["selected"]
    assert last > 0
    s.cmd("key", 1, "Home")
    assert launcher()["selected"] == 0
    s.cmd("key", 1, "Escape")

    # Quitting with something open asks. Staying is as easy.
    s.spawn_window(1, "foot")
    s.cmd("launcher", 1, "open")
    look_for("quit")
    s.cmd("key", 1, "Return")
    question = launcher()
    assert question["title"] == "Quit qoo?" and "One window" in question["rows"][0]["label"], question
    s.screenshot("quit")
    s.cmd("key", 1, "Escape")
    s.cmd("key", 1, "alt+shift+e")
    assert launcher()["title"] == "Quit qoo?"
    click_row(s, "stay")
    assert launcher() is None
    s.alive()
    s.cmd("key", 1, "alt+shift+e")
    s.cmd("key", 1, "Return")
    assert s.proc.wait(timeout=5) == 0


def test_a_launcher_comes_into_sight(s):
    """It was opened on a desktop out of sight, and somebody goes there; or the other way
    round. A picture is old by its going if it was in that picture, and only then."""
    from PIL import ImageChops
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    s.cmd("move", 1, 1500, 700)
    look = lambda: s.cmd("shot", "screen", "HEADLESS-1")
    of = lambda shot: shot["frame"].split("-")[3]  # (what is where; and not its bar)
    same = lambda one, two: not ImageChops.difference(*(shot_image(x).crop((0, 60, 1300, 640)) for x in (one, two))).getbbox()
    assert agent.cmd("desktop", cid, 2)["ok"]
    agent.cmd("move", cid, 600, 300)
    empty = look()
    s.cmd("launcher", cid, "open")
    time.sleep(0.3)
    assert of(empty) == of(look()) and same(empty, look())
    s.cmd("desktop", 1, 2)
    time.sleep(0.4)
    there = look()
    assert not same(empty, there)
    s.cmd("launcher", cid, "close")
    time.sleep(0.3)
    assert not same(there, look())
    assert of(there) != of(look())
    # It is opened in sight, and goes out of it with the desktop.
    s.cmd("launcher", cid, "open")
    time.sleep(0.3)
    s.cmd("desktop", 1, 1)
    time.sleep(0.4)
    empty = look()
    s.cmd("launcher", cid, "close")
    time.sleep(0.3)
    assert of(empty) == of(look()) and same(empty, look())
    s.alive()


def test_a_list_changes_where_nobody_sees_it(s):
    """A row that is out of sight in a long list can be called something else as often as it
    likes: what is in sight does what it did. So does one in sight, whatever it is called."""
    out = s.cmd("output-add", "800x300")["name"]
    s.cmd("move", 1, 1800, 150)
    share, agent = lend(s, "windows=all", f"screen={out}", "claude")
    cid = share["cursor"]
    app = Told(s, cid, agent=agent)
    for n in range(20):
        app.new(f"w{n}")
    s.cmd("minimize", titled(s, "w0")["id"])
    x, y = next((i["x"] + i["width"] // 2, i["y"] + i["height"] // 2) for i in agent.cmd("panel")["items"] if i["kind"] == "windows")
    agent.cmd("click", cid, x, y)
    rows = lambda: [r for r in sheet(s, cid)["rows"] if r["id"].startswith("window-")]
    seen = [r for r in rows() if r["visible"]]
    away = [r for r in rows() if not r["visible"]]
    assert len(seen) > 3 and len(away) > 3, rows()
    look = lambda: agent.cmd("shot", "cursor", cid)["frame"]
    point = lambda r: (r["x"] + 60, r["y"] + r["height"] // 2)
    for r, row in ((away[-1], "one that is out of sight"), (seen[1], "one that is in sight")):
        for n in range(3):
            frame = look()
            app.do("call", r["title"], f"{r['title']}_{n}")  # (that is what it is called to us)
            titled(s, f"{r['title']} {n}")
            told = agent.raw(f"guard frame={frame} scroll-at {cid} {point(seen[0])[0]} {point(seen[0])[1]} 0")
            assert told["ok"], (row, n, told)
    # Nor when one goes that is out of sight in the list, and everywhere else.
    assert rows()[-1]["value"] == "Minimized" and not rows()[-1]["visible"], rows()[-1]
    frame, n = look(), len(rows())
    app.do("hide", "w0")
    wait_for(lambda: len(rows()) == n - 1, "the list to be shorter")
    told = agent.raw(f"guard frame={frame} scroll-at {cid} {point(seen[0])[0]} {point(seen[0])[1]} 0")
    assert told["ok"], (frame, look(), told)
    # But not when it is scrolled: then there is another in that place.
    frame = look()
    agent.cmd("scroll-at", cid, *point(seen[0]), 2)
    told = agent.raw(f"guard frame={frame} click {cid} {point(seen[0])[0]} {point(seen[0])[1]}")
    assert refused(told, "stale_ref") and "menu" in told["error"], told
    # The one that was in the picture is the one there is.
    frame, target = look(), next(r for r in rows() if r["visible"])
    app.do("call", target["title"].split(" ")[0], "at_last")
    titled(s, "at last")
    told = agent.raw(f"guard frame={frame} click {cid} {point(target)[0]} {point(target)[1]}")
    assert told["ok"] and s.cursors()[cid]["focus"] == int(target["id"].split("-")[1]), (told, target)
    s.alive()


def test_a_bar_under_a_pointer_that_rests(s):
    """What a pointer is on, what the note about that says, and what a desktop is called
    after the window that fills it, are as things are; also when nobody moves."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    s.cmd("move", 1, 700, 600)
    nameless, app = Told(s, 1, "''"), Told(s, 1)
    film, note = nameless.new("film"), app.new("note")
    call = lambda window, title: (nameless if window == film else app).do(
        "call", "film" if window == film else "note", title.replace(" ", "_"))
    assert s.windows()[film]["app_id"] == ""
    wide = Own(s, "Ana", "1200x700")
    wide.cmd("move", 600, 600)
    s.cmd("fullscreen", film)
    s.cmd("desktop", 1, 1)
    looks = {"main": lambda: shot_image(s.cmd("shot", "screen", out)), "ana": wide.picture}

    def bars():
        time.sleep(0.3)
        return {who: look().crop((0, 0, 1000 if who == "main" else 900, 36)) for who, look in looks.items()}
    differ = lambda one, other: {who for who in one if ImageChops.difference(one[who], other[who]).getbbox()}
    # A desktop that a window without an app's name fills is called what that is called.
    was = bars()
    call(film, "a film with a name that is longer")
    now = bars()
    assert differ(was, now) == {"main", "ana"}, differ(was, now)
    s.cmd("desktop-name", out, 1, text="One")
    s.cmd("desktop-name", out, 1)
    assert not differ(now, bars()), "they are not what they would be"

    for who, cursor in (("main", 1), ("ana", wide.cursor)):
        tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == cursor)
        items = lambda: s.cmd("panel", cursor)["items"] if who == "ana" else s.cmd("panel")["items"]
        find = lambda kind, which: next(i for i in items() if (i["kind"], i["id"]) == (kind, which))
        middle = lambda i: (i["x"] + i["width"] // 2, i["y"] + i["height"] // 2)

        def under(title=None):
            wait_for(lambda: (title is None or title in tip()["text"]) and not overview(s)["moving"],
                     "the note to finish changing", timeout=0.6)
            return looks[who]().crop((0, 36, 1200, 160))

        away = lambda: s.cmd("move", cursor, 600, 600)
        # The note about a window that is called something else by now.
        for title in (f"for {who}", f"for {who}, and a good deal longer than it was before that"):
            s.cmd("move", cursor, *middle(find("window", note)))
            wait_for(lambda: tip()["showing"], "the note")
            before = under()
            call(note, title)
            after = under(title)
            assert title in tip()["text"] and tip()["showing"], tip()
            assert ImageChops.difference(before, after).getbbox(), (who, title)
            away()
            time.sleep(0.5)
            s.cmd("move", cursor, *middle(find("window", note)))
            wait_for(lambda: tip()["showing"], "the note")
            assert not ImageChops.difference(after, under()).getbbox(), (who, title)
            away()
        # Somebody comes, and is where another was: it is they who are pointed at.
        x, y = middle(find("cursor", 1))
        s.cmd("move", cursor, x, y)
        wait_for(lambda: tip()["showing"] and tip()["on"] == {"kind": "cursor", "id": 1}, "the note about them")
        new = s.new_cursor("Somebody new")
        there = lambda: next(({"kind": i["kind"], "id": i["id"]} for i in items() if i["x"] <= x < i["x"] + i["width"]), None)
        assert there() and there() != {"kind": "cursor", "id": 1}, (who, items())
        wait_for(lambda: tip()["on"] == there() and tip()["showing"], f"it to be known in the picture of {who}")
        s.cmd("cursor-remove", new)
        wait_for(lambda: tip()["on"] == {"kind": "cursor", "id": 1} == there(), "them to be there again")
        away()
    s.alive()


def test_a_bar_where_another_screen_was(s):
    """A screen is switched off, and another is put where it was: the bar there is that of
    the one that is on, to look at and to click in."""
    from PIL import ImageChops
    left, right = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]
    s.cmd("desktop-name", left, 1, text="On the left")
    s.cmd("desktop-name", right, 1, text="On the right")
    for off, on in ((left, right), (right, left)):
        s.cmd("output", off, "off")
        s.cmd("output", on, "pos", 0, 0)
        s.cmd("move", 1, 600, 500)
        time.sleep(0.4)
        picture = shot_image(s.cmd("shot", "screen", on)).crop((0, 0, 700, 36))
        assert {i["output"] for i in s.cmd("panel")["items"]} == {on}
        x, y = panel_item(s, "desktop", 2)
        s.cmd("move", 1, x, y)
        wait_for(lambda: s.cmd("tips")["cursors"][0]["on"] == {"kind": "desktop", "id": 2}, "it to be pointed at")
        s.cmd("click", 1, x, y)
        assert [d["current"] for d in s.cmd("desktops")["screens"] if d["output"] == on] == [2]
        s.cmd("desktop", 1, 1)
        s.cmd("move", 1, 600, 500)
        time.sleep(0.4)
        again = shot_image(s.cmd("shot", "screen", on)).crop((0, 0, 700, 36))
        assert not ImageChops.difference(picture, again).getbbox()
        s.cmd("output", off, "on", "pos", 1600, 0)
    s.alive()


def test_touch_bar(s):
    """A mouse can join or leave without a resize. Only the one view changes."""
    from PIL import ImageChops
    share, agent = lend(s, "Lent")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    mouse = Own(s, "Mouse", "1200x760", home=True)
    sam = Own(s, "Sam", "1200x760", home=True)
    for one in (mouse, sam):
        one.cmd("move", 200, 500)
    app = Told(s, sam.cursor)
    floating = app.new("Paper")
    s.cmd("place", floating, 125, 34)
    window = app.new("Notes")
    s.cmd("tile", window, "max")

    def fitted(top):
        w = s.windows()[window]
        return w["y"] == top and w["height"] == 760 - top and w["width"] == 1200

    def pictures():
        time.sleep(.35)
        # Leave out the clock at the right of the bar.
        return [p.crop((0, 0, p.width - 180, 50)) for p in (
            shot_image(s.cmd("shot", "screen", screen_name(s))), mouse.picture(),
            shot_image(agent.cmd("shot", "cursor", cid)), sam.picture())]

    def check(width):
        bar = sam.cmd("panel")
        assert bar["height"] == 44 and bar["items"], bar
        end = 0
        for item in sorted(bar["items"], key=lambda i: i["x"]):
            assert item["height"] == 44 and item["width"] >= 40, item
            assert end <= item["x"] and item["x"] + item["width"] <= width, bar
            end = item["x"] + item["width"]

    wait_for(lambda: fitted(34), "the maximized window below the mouse bar")
    original = s.windows()[floating]
    assert original["y"] == 34
    before = pictures()
    s.cmd("audience", sam.id, "size", "1200x760+touch")
    wait_for(lambda: fitted(44), "the same window below the touch bar")
    moved = s.windows()[floating]
    assert moved["y"] == 44 and all(moved[k] == original[k] for k in ("x", "width", "height"))
    check(1200)
    after = pictures()
    assert [bool(ImageChops.difference(a, b).getbbox()) for a, b in zip(before, after)] == [False] * 3 + [True]
    assert s.cmd("panel")["height"] == agent.cmd("panel")["height"] == mouse.cmd("panel")["height"] == 34
    s.cmd("fullscreen", window, "on")
    s.cmd("audience", sam.id, "size", "1200x760")
    wait_for(lambda: fitted(34), "the full window after plugging in a mouse")
    assert s.windows()[floating]["y"] == 34
    s.cmd("audience", sam.id, "size", "1200x760+touch")
    wait_for(lambda: fitted(44), "the full window after unplugging it")
    s.cmd("fullscreen", window, "off")
    app.do("drop", "Paper")
    s.cmd("audience", sam.id, "size", "820x1114+touch")
    for count in (4, 9):
        if count == 9:
            for _ in range(5):
                s.cmd("desktop-add", screen_name(s))
        check(820)
        items = sam.cmd("panel")["items"]
        kinds = [i["kind"] for i in items]
        assert kinds.count("desktop") == (4 if count == 4 else 0), items
        assert ("desktops" in kinds) == (count == 9), items
        assert any(i["kind"] == "window" and i["width"] >= 140 for i in items), items
    for size in ("640x800+touch", "390x778", "844x324", "320x640"):
        s.cmd("audience", sam.id, "size", size)
        check(int(size.split("x")[0]))
    # Below the former bar, but still on Apps.
    sam.cmd("click", sam.item("apps")[0], 41)
    assert sam.cmd("launcher")["launcher"]["y"] >= 44


def test_a_bar_that_is_drawn_again(s):
    """When a window is called something else, or a pointer is on a button, the bars that
    say so are drawn again, and no others: each is what it would be if all of them were."""
    from PIL import ImageChops
    out, bar = "HEADLESS-1", 34  # (right below it is the shadow of what hangs from it)
    calls = os.path.join(s.dir, "calls")

    def named(cursor, by=None):
        before = set(s.windows())
        (by or s).cmd("spawn", cursor, text=f"foot -e sh -c 'while :; do read t < {calls}.{len(before)} && printf \"\\033]0;%s\\007\" \"$t\"; done'")
        os.mkfifo(f"{calls}.{len(before)}")
        w = wait_for(lambda: set(s.windows()) - before, "the window").pop()

        def call(title):
            with open(f"{calls}.{len(before)}", "w") as f:
                f.write(title + "\n")
            titled(s, title)
        return w, call

    s.cmd("move", 1, 800, 600)
    here, call_here = named(1)
    wide, phone = Own(s, "Ana", "1200x700"), Own(s, "Ben", "390x700")
    for n, one in ((3, wide), (4, phone)):  # (each on a desktop of their own: nobody's pointer is in the way)
        one.cmd("desktop", n)
        one.cmd("move", 100, 500)
    hers, call_hers = named(wide.cursor)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    there, call_there = named(cid, agent)
    agent.cmd("move", cid, 700, 500)
    time.sleep(0.5)

    def bars():
        """What the four of them look like, without the clock."""
        time.sleep(0.25)
        pictures = {"main": shot_image(s.cmd("shot", "screen", out)), "ana": wide.picture(), "ben": phone.picture(),
                    "agent": shot_image(agent.cmd("shot", "cursor", cid))}
        return {who: p.crop((0, 0, p.width - (150 if p.width > 500 else 60), bar)) for who, p in pictures.items()}

    def differ(one, other):
        return {who for who in one if ImageChops.difference(one[who], other[who]).getbbox()}

    def after(what, *others):
        """Those bars are others than before, and all are as if they had been drawn now."""
        nonlocal was
        now = bars()
        assert differ(was, now) == set(others), (what, differ(was, now))
        s.cmd("desktop-name", out, 4, text="Four")
        s.cmd("desktop-name", out, 4)
        assert not differ(now, bars()), (what, differ(now, bars()))
        was = now

    was = bars()
    call_here("another name")
    after("a name here", "main")
    call_hers("what Ana calls it")
    after("a name where Ana is", "ana")
    call_there("a name of its own")
    after("a name on the desktop of the agent", "agent")
    button = lambda kind, number: next(i for i in s.cmd("panel")["items"] if (i["kind"], i["id"]) == (kind, number))
    box = button("window", here)
    s.cmd("move", 1, box["x"] + 20, box["y"] + 14)
    after("on a button of the main one", "main")
    wide.cmd("move", *wide.item("window", hers))
    after("on one of their own", "ana")
    wide.cmd("move", *wide.item("apps", 0))
    after("on the next", "ana")
    wide.cmd("move", 100, 500)
    after("off it", "ana")
    phone.cmd("move", *phone.item("apps", 0))
    after("on a phone", "ben")
    phone.cmd("move", 100, 500)
    after("off it again", "ben")
    # A pointer on somebody's name: a ring at the desktop they are on, in every bar.
    box = button("cursor", cid)
    s.cmd("move", 1, box["x"] + 20, box["y"] + 14)
    after("on somebody's name", "main", "ana", "agent")
    s.cmd("move", 1, 800, 600)
    after("and off it", "main", "ana", "agent")
    s.alive()


def test_minimized_window_in_the_bar(s):
    """A minimized window keeps its button, with a visible mark and a hint
    only for someone who can restore it."""
    s.cmd("move", 1, 600, 400)
    w = Told(s, 1).new("Notes")
    x, y = panel_item(s, "window", w)
    box = next(i for i in s.cmd("panel")["items"] if i["kind"] == "window")

    def marked():
        image = shot_image(s.cmd("shot", "screen", screen_name(s)))
        right = box["x"] + box["width"]
        return all(min(image.getpixel((right - i, y + 4))) > 190 for i in range(10, 17))

    def tip(cursor):
        return next(t for t in s.cmd("tips")["cursors"] if t["id"] == cursor)

    assert not marked()
    s.cmd("minimize", w)
    wait_for(marked, "the low dash on the button")
    # The mark stays bright, but both the icon and title remain dim.
    image = shot_image(s.cmd("shot", "screen", screen_name(s))).convert("RGB")
    for left, right in ((6, 24), (30, 82)):
        part = image.crop((box["x"] + left, y - 9, box["x"] + right, y + 9))
        assert max(high for low, high in part.getextrema()) < 190
    assert panel_item(s, "window", w) == (x, y)
    s.cmd("move", 1, x, y)
    wait_for(lambda: tip(1)["showing"], "the note on the button")
    assert "Restore" in tip(1)["text"] and "Notes" in tip(1)["text"]
    s.screenshot("restore")
    s.cmd("button", 1, "left")
    assert not s.windows()[w]["minimized"] and s.cursors()[1]["focus"] == w
    wait_for(lambda: not marked() and "Restore" not in tip(1)["text"], "the mark and hint to go")

    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "window", w, "see")
    s.cmd("minimize", w)
    alex.cmd("move", *alex.item("window", w))
    assert "Minimized" in tip(alex.cursor)["text"] and "Restore" not in tip(alex.cursor)["text"]
    s.cmd("person", alex.who, "window", w, "see+move")
    wait_for(lambda: "Restore" in tip(alex.cursor)["text"], "permission to bring it back")
    s.cmd("person", alex.who, "window", w, "nothing")
    wait_for(lambda: ("window", w) not in items(s, alex.cursor), "the private button to go")
    assert "Notes" not in tip(alex.cursor)["text"] and "Restore" not in tip(alex.cursor)["text"]
    s.alive()


def test_panel_app_letters(s):
    """The letter and colour come from the app name, including before installation."""
    s.cmd("move", 1, 600, 400)
    ids = [Told(s, 1, app).new(f"Letter-{i}") for i, app in enumerate(
        ("org.example.Sketchpad", "Sketchpad", "com.example.Writer"))]
    panel_item(s, "window", ids[-1])
    boxes = {i["id"]: i for i in s.cmd("panel")["items"] if i["kind"] == "window"}
    picture = shot_image(s.cmd("shot", "screen", "HEADLESS-1"))

    def tile(window):
        b = boxes[window]
        x, y = b["x"] + 15, b["y"] + b["height"] // 2
        return picture.crop((x - 6, y - 6, x + 6, y + 6)).tobytes()

    assert tile(ids[0]) == tile(ids[1]) != tile(ids[2])


def test_panel_after_an_app_arrives(s):
    """A resting bar learns a late icon without somebody opening Apps."""
    from PIL import Image
    s.cmd("move", 1, 600, 400)
    alex = Own(s, "Alex", "390x844", home=True)
    window = Told(s, 1, "org.example.Writer").new("Untitled")
    Told(s, alex.cursor, "org.example.Writer").new("Other")
    panel_item(s, "window", window)
    alex.item("windows")
    colour = (249, 3, 217)

    def has_icon(image):
        bar = image.crop((0, 0, image.width, 90))
        return any(rgb == colour for count, rgb in bar.getcolors(bar.width * bar.height))

    main = lambda: shot_image(s.cmd("shot", "screen", "HEADLESS-1"))
    assert not has_icon(main()) and not has_icon(alex.picture())
    icon = os.path.join(s.dir, "icon.png")
    Image.new("RGB", (32, 32), colour).save(icon)
    folder = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "qoo-mac.example.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Field Notes\nExec=true\n"
                f"StartupWMClass=org.example.Writer\nIcon={icon}\n")
    wait_for(lambda: has_icon(main()) and has_icon(alex.picture()), "both bars to learn the icon", 4)


def test_large_icons(s):
    """An icon can be as large as an app likes. It is kept as large as it is drawn."""
    from PIL import Image
    icons = os.path.join(s.dir, "icons")
    os.makedirs(icons)
    big = Image.new("RGBA", (2048, 2048), (200, 30, 60, 255))
    big.paste((20, 60, 220, 255), (0, 0, 1024, 2048))
    big.save(os.path.join(icons, "0.png"))
    rss = lambda: int(re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{s.proc.pid}/status"))[1]) // 1024
    note = lambda n, ms=300: s.cmd("spawn", 1, text=f"notify-send -t {ms} -i '{icons}/{n}.png' 'icon {n}'")
    seen = lambda n: next((x for x in s.notifications() if x["summary"] == f"icon {n}"), None)
    for n in range(1, 25):
        os.symlink("0.png", os.path.join(icons, f"{n}.png"))
    note(0, 3000)
    there = wait_for(lambda: seen(0), "it")
    time.sleep(0.3)
    shot = Image.open(s.screenshot("large-icon")).convert("RGB")
    colors = [shot.getpixel((x, there["y"] + there["height"] // 2)) for x in range(there["x"], there["x"] + 60)]
    assert (20, 60, 220) in colors and (200, 30, 60) in colors, colors
    before = rss()
    for n in range(1, 25):
        note(n)
        wait_for(lambda: seen(n), f"number {n}")
    if "asan" not in read(f"/proc/{s.proc.pid}/maps"):  # (that build keeps what was freed, to see who uses it)
        assert rss() - before < 60, (before, rss())  # (or else it is 16 MB for each)
    s.alive()


test_large_icons.dbus = True


def test_back_where_there_is_no_room(s):
    """As many are here as there may be, and the line of one of them is dead: that one comes
    back all the same, in place of the old one, and nobody else does by that. And whoever
    only asks who is here is not kept for ever, if qoo does not answer."""
    door, port = the_door(s, "--stay", "30", "--most", "2", "--slow", "2")
    come = lambda name, more="": Browser(port, f"screen=own&name={name}&width=600&height=400{more}")

    def key(one):
        one.send(1, b"here 1")
        while (said := one.message())[0] != 1:
            pass
        return json.loads(said[1])["key"]
    alex, sam = come("Alex"), come("Sam")
    alex.viewer()
    sam.viewer()
    was = key(alex)
    assert "too many" in come("Kim").reason() and "too many" in come("Alex", "&again=" + "0" * 24).reason()
    again = come("Alex", "&again=" + was)
    again.viewer()
    wait_for(lambda: len(started_by(door)) == 2, "the old line to be done with")
    assert key(again) != was and "too many" in come("Alex", "&again=" + was).reason()
    was, sams = key(again), key(sam)
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        # (One for one: the second that says so finds the place taken, and another has their own.)
        alexes = [come("Alex", "&again=" + was) for _ in range(2)]
        back = come("Sam", "&again=" + sams)
        assert "too many" in alexes[1].reason() and "too long" in alexes[0].reason(), [one.why for one in alexes]
        assert "too long" in back.reason() and "too many" in come("Kim").reason(), back.why
        began = time.monotonic()
        with contextlib.suppress(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=8).read()
            raise AssertionError("it answered")
        assert 1 < time.monotonic() - began < 5
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    come("Alex", "&again=" + was).viewer()
    assert json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=8))["ok"]
    s.alive()


def test_sliding_a_list(s):
    """A swipe through a list never chooses anything, even at its end or back where it began."""
    alex = Own(s, "Alex", "390x320")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "on")

    def down(x, y):
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")

    def up():
        alex.cmd("button", "left", "up")

    alex.cmd("launcher", "open")
    apps = lambda: alex.cmd("launcher")["launcher"]
    menu = apps()
    x, y = menu["x"] + 48, menu["first_row_y"] + 20
    down(x, y)
    assert apps()
    alex.cmd("move", x, y - 90)
    up()
    assert apps()["selected"] >= 2 and not s.windows()
    down(x, y)
    alex.cmd("move", x + 25, y)
    alex.cmd("move", x, y)
    up()
    assert apps() and not s.windows()
    # The choice changes under a stationary finger.
    down(x, y)
    s.type(c, "foot")
    up()
    assert apps() and not s.windows()
    menu = apps()
    y = menu["first_row_y"] + menu["results"].index("Foot") * menu["row_height"] + 20
    down(x, y)
    alex.cmd("move", x + 1, y + 2)
    assert apps() and not s.windows()
    up()
    w = wait_for(lambda: next(iter(s.windows()), None), "one launch at release")
    assert not s.cursors()[c]["launcher"]

    def slide(*what):
        alex.cmd("sheet", *what)
        rows = lambda: sheet(s, c)["rows"]
        row = next(r for r in rows() if r["id"] and r["visible"] and r["enabled"] and r["y"] > 110)
        x, y = row["x"] + 15, row["y"] + row["height"] // 2
        down(x, y)
        alex.cmd("move", x, y - 48)
        up()
        assert sheet_row(s, row["id"], c)["y"] < row["y"], row

    slide("window", w)
    assert s.windows()[w]["tile"] == "none"
    slide("settings", "general")
    for i in range(10):
        s.cmd("person", "new", text=f"Guest {i}")
    slide("qooers")
    assert sheet(s, c)["kind"] == "qooers"
    s.alive()


def test_menu_label_width(s):
    """The whole full-screen command, and the longest desktop name where there is room."""
    sam = Own(s, "Sam", "1512x860@2", home=True)
    s.cmd("person", sam.who, "admin", "on")
    win = s.spawn_window(sam.cursor, "foot -T Studio -w 400x250")["id"]
    sam.cmd("sheet", "window", win)
    full = sheet_row(s, "fullscreen", sam.cursor)
    assert full["label"] == "Full screen, on a separate desktop"
    assert full["width"] - 24 > 232, full  # at 232 points the end is lost
    sam.cmd("sheet", "close")
    name = "W" * 31
    s.cmd("desktop-name", screen_name(s), 2, name)
    s.cmd("audience", sam.id, "size", "750x390@2+touch")
    tap(sam, "desktops", 1)
    row = sheet_row(s, "desktop-2", sam.cursor)
    menu = sheet(s, sam.cursor)
    assert name in row["label"] and menu["width"] <= 750 - 16, menu
    assert row["width"] >= 31 * 13 + 24 or row["height"] > 40, row


def test_permission_label_width(s):
    """All six labels fit the buttons, even on a 320-point screen."""
    sam = Own(s, "Sam", "390x750", touch=True)
    s.cmd("person", sam.who, "admin", "on")
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    for width in (390, 320):
        s.cmd("audience", sam.id, "size", f"{width}x750+touch")
        for menu, row_id in ((("person", robin), "desk-1"),
                             (("desktop", screen_name(s), 1), "who-everyone")):
            sam.cmd("sheet", *menu)
            row = sheet_row(s, row_id, sam.cursor)
            cells = row["cells"]
            assert tuple(c["name"] for c in cells) == CAN
            assert all(min(c["width"], c["height"]) >= 40 for c in cells)
            assert cells[-1]["width"] >= 60, cells  # Grey box with room on both sides
            assert cells[-1]["x"] + cells[-1]["width"] <= row["x"] + row["width"]


def test_menu_whole_rows(s):
    """No partial command at the bottom when opening. Follow the keys to the end."""
    sam = Own(s, "Sam", "750x390@3", home=True, touch=True)
    s.cmd("person", sam.who, "admin", "on")
    for panel in (False, True):
        if panel:
            sam.cmd("sheet", "panel", screen_name(s))
        else:
            tap(sam, "desktops", 1)
        menu = sheet(s, sam.cursor)
        bottom = menu["y"] + menu["height"] - 8
        assert any(not r["visible"] for r in menu["rows"]), menu
        assert all(r["visible"] or r["y"] >= bottom for r in menu["rows"]), menu
        for key in ("Down", "Up"):
            for _ in menu["rows"]:
                sam.cmd("key", key)
                now = sheet(s, sam.cursor)
                assert now["selected"] >= 0 and now["rows"][now["selected"]]["visible"], now
        sam.cmd("sheet", "close")


test_menu_whole_rows.env = {"QOO_LOCK_PASSWORD": "test"}


def test_sheets_on_a_phone(s):
    """A fingertip fits the choices on either side of a turn. Even the last one is reachable."""
    out = screen_name(s)
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    alex = Own(s, "Alex", "390x750")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("desktop-name", out, 2, "Project sketches and reference")
    w = s.spawn_window(1, "foot -T Notebook")["id"]

    def check():
        m = sheet(s, c)
        assert 0 <= m["x"] <= width - m["width"] and 34 <= m["y"] <= height - m["height"]
        for tab in m.get("pages", []):
            assert tab["height"] >= 36 and tab["y"] + tab["height"] <= m["y"] + m["height"], tab
        for row in m["rows"]:
            if row["kind"] in ("choice", "field", "item", "snap"):
                assert row["height"] >= 40, row
            cells = row.get("cells", [])
            for box in cells + ([row["tail"]] if "tail" in row else []):
                assert box["width"] >= 36 and box["height"] >= 40, box
                for key, length in (("x", "width"), ("y", "height")):
                    assert row[key] <= box[key] <= row[key] + row[length] - box[length], row
            # (Many of them are in two lines.)
            assert all(a["x"] + a["width"] <= b["x"] or a["y"] + a["height"] <= b["y"]
                       for a, b in zip(cells, cells[1:])), row
        return m

    def last():
        m = check()
        alex.cmd("move", m["x"] + m["width"] - 8, m["y"] + m["height"] - 26)
        alex.cmd("scroll", 100)
        end = sheet(s, c)["rows"][-1]
        assert end["y"] + end["height"] <= m["y"] + m["height"], end

    for width, height in ((390, 750), (750, 330)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        for page in ("general", "appearance", "screens", "desktops", "windows", "about"):
            s.cmd("sheet", c, "settings", page)
            last()
        s.cmd("sheet", c, "settings", "qooers")
        check()
        click_row(s, "lend", c)
        last()
        s.cmd("sheet", c, "person", robin)
        check()
        assert "cells" not in sheet_row(s, "level", c)
        click_row(s, "level", c)
        m = check()
        assert [r["id"][11:] for r in m["rows"] if r["id"].startswith("permission-")] == ["back", *CAN]
        for _ in range(6):
            alex.cmd("key", "Down")
            m = sheet(s, c)
            assert m["rows"][m["selected"]]["visible"]
        # One switch after another: the page stays, and the keys where they are.
        for on in (False, True):
            click_row(s, "permission-move", c)
            m = sheet(s, c)
            assert m["rows"][m["selected"]]["id"] == "permission-move" and sheet_row(s, "permission-move", c)["on"] == on
        alex.cmd("key", "Escape")
        row = row_in_view(s, "desk-2", c)
        assert row["label"] == "Project sketches and reference"
        cell = next(cell for cell in row["cells"] if cell["name"] == "see")
        alex.cmd("click", cell["x"] + 2, cell["y"] + 2)
        # Off on the first turn and on again on the second: said, both times.
        now = sheet_row(s, "desk-2", c)
        assert now["said"] and now["cells"][0]["on"] == (width == 750) and "tail" in now, now
        s.cmd("sheet", c, "desktop", out, 1)
        last()
        s.cmd("sheet", c, "window", w)
        check()
        snap = row_in_view(s, "snap", c)["cells"][1]
        alex.cmd("click", snap["x"] + 2, snap["y"] + 2)
        assert s.windows()[w]["tile"] == "right"
        s.cmd("tile", w, "none")


def test_question_buttons_on_a_phone(s):
    """A question can change height even though its width stays the same."""
    out = screen_name(s)
    s.cmd("share", "ask", "Helper")
    for size, button_h in (("1600x900", 30), ("750x330", 40), ("390x750", 40)):
        s.cmd("output", out, "mode", size)
        note = next(n for n in s.notifications() if n.get("buttons"))
        assert note["visible"] and all(b["height"] == button_h for b in note["buttons"]), note
    time.sleep(0.6)
    no = note["buttons"][0]
    s.cmd("click", 1, no["x"] + 10, no["y"] + 2)
    assert s.cmd("share", "asked")["request"]["state"] == "denied"


def test_the_bar_says_if_there_are_apps(s):
    """Somebody new is at a desktop with nothing on it: the button they need says what it
    is, on a phone too. If they may open nothing there it says that, and for as long as
    it is so."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "off")

    def button():
        """How wide it is, and how bright what is on it."""
        time.sleep(0.3)
        it = next(i for i in s.cmd("panel", alex.cursor)["items"] if i["kind"] == "apps")
        assert it["x"] + it["width"] <= alex.item("desktops", 1)[0]
        part = alex.picture().convert("L").crop((it["x"], 4, it["x"] + it["width"], it["height"] - 4))
        return it["width"], part.getextrema()[1]
    alex.cmd("move", 300, 600)
    named, bright = button()
    s.cmd("person", alex.who, "level", "see")
    off, dim = button()
    assert 60 < named < off < 110 and bright > 210 and dim < 190, (named, bright, off, dim)
    alex.cmd("click", *alex.item("apps"))
    assert not s.cursors()[alex.cursor]["launcher"]
    alex.cmd("move", 300, 600)
    s.cmd("person", alex.who, "opens", "on")  # (what they open themselves they may use)
    assert button() == (named, bright)
    alex.cmd("click", *alex.item("apps"))
    assert s.cursors()[alex.cursor]["launcher"]
    alex.cmd("key", "Escape")
    s.cmd("person", alex.who, "level", "all")
    s.spawn_window(1, "foot -T one -W 30x8")
    small, _ = button()
    assert small == 40, small  # the label goes, leaving the full tap target
    s.cmd("audience", alex.id, "size", "600x320")
    assert button()[0] == named
    s.alive()


def test_a_full_window_list(s):
    """A hidden window takes no place, and the one they are in keeps its place."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "500x700")
    first = Told(s, 1).new("first")
    robin = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    s.cmd("person", person(s, robin), "admin", "off")
    s.cmd("focus", robin, first)
    # A different program opens the rest for another cursor.
    app = Told(s, 1)
    with open(app.fifo, "w") as f:
        f.writelines(f"new next-{i}\n" for i in range(160))
    wait_for(lambda: len(s.windows()) == 161, "all the windows")
    last = max(s.windows())
    assert s.cursors()[robin]["focus"] == first, s.cursors()[robin]["focus"]
    for hidden in (False, True):
        if hidden:
            s.cmd("person", person(s, robin), "window", last, "nothing")
        s.cmd("click", robin, *panel_item(s, "windows", 0, out))
        told = sheet(s, robin)
        ids = [r["id"] for r in told["rows"]]
        assert len(ids) == 160 and (f"window-{last}" in ids) != hidden
        assert told["selected"] >= 0 and ids[told["selected"]] == f"window-{first}"
        s.cmd("sheet", robin, "close")
    s.alive()


def test_a_bar_with_little_room(s):
    """On a phone there is no room for a button for each window and desktop: there
    is a list of them, in which all are, and a menu for the window they are in.
    With a little more room, only what has no button is in a list."""
    out = screen_name(s)
    for n, name in enumerate(("Main", "Workshop", "Mail", "Payroll"), 1):
        s.cmd("desktop-name", out, n, name)
    ids = []
    for n in range(7):
        s.cmd("move", 1, 300 + 150 * n, 300 + 40 * n)
        ids.append(s.spawn_window(1, f"foot -T 'number {n}' -w 400x300")["id"])
    s.cmd("minimize", ids[5])
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "window", ids[1], "nothing")
    s.cmd("person", alex.who, "window", ids[2], "see")
    s.cmd("person", alex.who, "desktop", out, 4, "nothing")
    assert items(s, alex.cursor) == [("apps", 0), ("desktops", 1), ("clock", 0), ("bell", 0),
        ("windows", 0)]

    def inside(told, w=390, h=750):
        assert told["x"] >= 0 and told["x"] + told["width"] <= w and told["y"] >= 34 and \
            told["y"] + told["height"] <= h, told
        assert all(r["height"] >= 40 for r in told["rows"] if r["kind"] == "item"), told
        return told

    def click(row_id, tail=False):
        row = sheet_row(s, row_id, alex.cursor)
        row = row["tail"] if tail else row
        alex.cmd("click", row["x"] + 20, row["y"] + row["height"] // 2)
    # All of them, the last one first, and not what is not for them to see.
    alex.cmd("click", *alex.item("windows"))
    told = inside(sheet(s, alex.cursor))
    assert [r["id"] for r in told["rows"]] == [f"window-{ids[n]}" for n in (6, 5, 4, 3, 2, 0)], told
    assert [(r["label"], r["title"]) for r in told["rows"]] == \
        [("Terminal", f"number {n}") for n in (6, 5, 4, 3, 2, 0)], told
    assert [(r["value"], r["enabled"], "tail" in r) for r in told["rows"]] == [("", True, True),
        ("Minimized", True, True), ("", True, True), ("", True, True), ("View only", False, False),
        ("", True, True)], told
    click(f"window-{ids[2]}")  # (that does nothing)
    assert sheet(s, alex.cursor) and not s.cursors()[alex.cursor]["focus"]
    # One that was put away comes back, in front, and is the one they are in.
    click(f"window-{ids[5]}")
    assert not sheet(s, alex.cursor) and s.cursors()[alex.cursor]["focus"] == ids[5]
    assert not s.windows()[ids[5]]["minimized"]
    assert items(s, alex.cursor)[2:] == [("near", ids[5]), ("menu", ids[5]), ("windows", 0)]
    # Its menu; and that of another one, from the list.
    alex.cmd("click", *alex.item("menu", ids[5]))
    assert inside(sheet(s, alex.cursor))["title"] == "number 5"
    s.cmd("sheet", alex.cursor, "close")
    alex.cmd("click", *alex.item("windows"))
    told = sheet(s, alex.cursor)
    assert told["rows"][told["selected"]]["id"] == f"window-{ids[5]}", told
    click(f"window-{ids[6]}", tail=True)
    assert inside(sheet(s, alex.cursor))["title"] == "number 6"
    s.cmd("sheet", alex.cursor, "close")
    # What they may no longer do is no longer offered.
    alex.cmd("click", *alex.item("windows"))
    assert "tail" in sheet_row(s, f"window-{ids[6]}", alex.cursor)
    s.cmd("person", alex.who, "window", ids[6], "see")
    row = wait_for(lambda: (lambda r: not r["enabled"] and r)(sheet_row(s, f"window-{ids[6]}", alex.cursor)), "it to say so")
    assert row["value"] == "View only" and "tail" not in row, row
    click(f"window-{ids[6]}")
    assert s.cursors()[alex.cursor]["focus"] == ids[5] and sheet(s, alex.cursor)
    s.cmd("sheet", alex.cursor, "close")
    # And one that is no longer for them to see does not stay there with its name.
    for opened in ("list", "menu"):
        s.cmd("person", alex.who, "window", ids[6], "all")
        s.cmd("sheet", alex.cursor, "close")
        alex.cmd("click", *alex.item("windows"))
        click(f"window-{ids[6]}", tail=True) if opened == "menu" else None
        assert sheet(s, alex.cursor)["title"] == ("number 6" if opened == "menu" else "")
        s.cmd("person", alex.who, "window", ids[4], "see")  # (that is another's business)
        assert sheet(s, alex.cursor), opened
        s.cmd("person", alex.who, "window", ids[6], "nothing")
        wait_for(lambda: not sheet(s, alex.cursor), f"the {opened} to close")
    s.cmd("person", alex.who, "window", ids[6], "see")
    # The desktops: the ones that are for them.
    alex.cmd("click", *alex.item("desktops", 1))
    told = inside(sheet(s, alex.cursor))
    assert [(r["id"], r["label"], r["value"]) for r in told["rows"] if r["id"]] == [
        ("home-1", "Home", "No windows"), ("desktop-1", "Main", "6 windows"), ("desktop-2", "Workshop", "No windows"),
        ("desktop-3", "Mail", "No windows"), ("this", "This desktop and people…", ""),
        ("notices", "Notifications…", ""), ("running", "Running…", ""),
        ("screenshot", "Take a screenshot…", "")], told
    assert "Payroll" not in json.dumps(told) and told["rows"][told["selected"]]["id"] == "desktop-1"
    s.cmd("key", alex.cursor, "Down")
    s.cmd("key", alex.cursor, "Return")
    assert alex.desktop() == 2 and not sheet(s, alex.cursor)
    assert items(s, alex.cursor) == [("apps", 0), ("desktops", 2), ("clock", 0), ("bell", 0)]
    alex.cmd("click", *alex.item("desktops", 2))
    click("this")
    assert "Workshop" in sheet(s, alex.cursor)["title"]
    s.cmd("sheet", alex.cursor, "close")
    # An admin can make one more there.
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("click", *alex.item("desktops", 2))
    click("add")
    assert alex.desktop() == 5 == len(s.cmd("desktops")["screens"][0]["names"])
    s.cmd("person", alex.who, "admin", "off")
    # With more room, as many as fit have a button. The list has all of them.
    alex.cmd("desktop", 1)
    s.cmd("audience", alex.id, "size", "700x500")
    kinds = [k for k, _ in items(s, alex.cursor)]
    shown = [i for k, i in items(s, alex.cursor) if k == "window"]
    assert kinds.count("desktop") == 4 and "windows" in kinds and shown == ids[:len(shown)] and len(shown) < 7, kinds
    boxes = sorted((i["x"], i["x"] + i["width"]) for i in alex.cmd("panel")["items"])
    assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])) and boxes[-1][1] <= 700, boxes
    alex.cmd("click", *alex.item("windows"))
    assert len(sheet(s, alex.cursor)["rows"]) == 6  # (what was said of a window stays)
    s.cmd("sheet", alex.cursor, "close")
    s.cmd("audience", alex.id, "size", "1500x800")
    assert not [k for k, _ in items(s, alex.cursor) if k in ("windows", "desktops", "menu")]
    # Names that would take the bar are in a list, and then the windows have room.
    for n in range(1, 6):
        s.cmd("desktop-name", out, n, f"A desktop with a name {n}")
    s.cmd("audience", alex.id, "size", "800x600")
    assert ("desktops", 1) in items(s, alex.cursor) and "window" in [k for k, _ in items(s, alex.cursor)]
    s.alive()


def test_move_and_share_on_a_phone(s):
    """Share and Move are visible without scrolling, even with the phone on its side."""
    alex = Own(s, "Alex", "844x324@3", home=True)
    c = alex.cursor
    w = Told(s, c).new("Notes")
    s.cmd("desktop-name", screen_name(s), 1, "Project")
    button = next(i for i in alex.cmd("panel")["items"] if i["kind"] == "menu")
    assert button["width"] >= 40 and button["height"] == 44, button
    tap(alex, "menu", w)

    def first():
        m = sheet(s, c)
        actions = [r for r in m["rows"] if r["id"]]
        assert [r["id"] for r in actions[:3]] == ["near", "share", "move"], actions
        for r in actions[:3]:
            assert r["visible"] and r["y"] + r["height"] <= m["y"] + m["height"], r

    first()
    click_row(s, "move", c)
    rows = sheet(s, c)["rows"]
    assert any("see a grey box" in r["label"] and r["visible"] for r in rows)
    assert sheet_row(s, "out-1", c)["label"] == "Project"
    assert all(sheet_row(s, f"out-{d}", c)["visible"] for d in range(1, 5))
    s.cmd("audience", alex.id, "size", "390x778@3")
    assert sheet_row(s, "out-1", c)["visible"]
    alex.cmd("key", "Escape")
    first()
    click_row(s, "move", c)
    click_row(s, "back", c)
    first()
    click_row(s, "move", c)
    click_row(s, "out-1", c)
    assert s.windows()[w]["output"] == screen_name(s) and s.windows()[w]["desktop"] == 1


def test_the_bar_on_a_phone_turned_sideways(s):
    """Fit stays beside the window either way up. The desktop list still leads
    to the other desktops and to who is here, even on a very short screen."""
    alex = Own(s, "Alex", "412x849", home=True)
    c = alex.cursor
    w = s.spawn_window(c, "foot -T Notes -w 720x520 sleep 100")["id"]
    alex.cmd("view", "back")
    compact = [("apps", 0), ("desktops", 1), ("near", w), ("menu", w), ("windows", 0)]
    assert items(s, c) == compact

    # The same width with more than 400 points below the bar gets the full strip.
    s.cmd("audience", alex.id, "size", "915x435")
    assert {"home", "desktop", "cursor", "clock"} <= {kind for kind, _ in items(s, c)}
    for size in ("915x434", "915x346"):
        s.cmd("audience", alex.id, "size", size)
        assert items(s, c) == compact, size

    tap(alex, "near", w)
    for size in ("412x849", "915x346"):
        s.cmd("audience", alex.id, "size", size)
        assert alex.cmd("view")["near"] == w and items(s, c) == compact, size
    tap(alex, "near", w)
    assert not alex.cmd("view")["near"]

    # Undo fit lasts until a new launch. Only the short screen opens in Fit.
    s.cmd("audience", alex.id, "size", "915x435")
    wide = Told(s, c).new("Wide")
    assert not alex.cmd("view")["near"]
    s.cmd("audience", alex.id, "size", "915x346")
    assert not alex.cmd("view")["near"]
    small = Told(s, c).new("Small")
    assert alex.cmd("view")["near"] == small
    tap(alex, "near", small)
    alex.cmd("focus", wide)
    assert not alex.cmd("view")["near"]

    tap(alex, "desktops", 1)
    menu = sheet(s, c)
    assert 0 <= menu["x"] <= 915 - menu["width"] and 34 <= menu["y"] <= 346 - menu["height"], menu
    assert row_in_view(s, "running", c)["visible"]  # Scroll to the last row if necessary.
    assert sheet_row(s, "people", c)["label"] == "Who is here…"
    click_row(s, "people", c)
    assert row_in_view(s, f"person-{alex.who}", c)["visible"]
    s.cmd("sheet", c, "close")
    assert where(s, alex) == (alex.who, 1)
    tap(alex, "desktops", 1)
    click_row(s, "desktop-4", c)
    assert where(s, alex) == (None, 4)
    tap(alex, "desktops", 4)
    click_row(s, "this", c)
    click_row(s, "settings", c)
    assert row_in_view(s, f"person-{alex.who}", c)["visible"]


def test_a_main_screen_with_little_room(s):
    """The lists are on the main screen too, if it is a phone's: also for one who
    is at a desktop that is closed to them, and wants another. A program that
    takes pictures does not get names from them that are not for it."""
    out = screen_name(s)
    s.cmd("move", 1, 700, 300)
    a = s.spawn_window(1, "foot -T letter")["id"]
    b = s.spawn_window(1, "foot -T salaries")["id"]
    s.cmd("output", out, "mode", "500x900")
    assert [k for k, _ in items(s)] == ["apps", "desktops", "clock", "bell", "windows"], items(s)

    def press(kind):
        i = next(i for i in s.cmd("panel")["items"] if i["kind"] == kind)
        s.cmd("click", 1, i["x"] + i["width"] // 2, i["y"] + 15)
    press("windows")
    told = sheet(s)
    assert [r["id"] for r in told["rows"]] == [f"window-{b}", f"window-{a}"], told
    # (What a program may see of it: all, or nothing of the list.)
    share, agent = lend(s, "windows=all", "claude", "view")
    spot = told["x"] + 60, told["y"] + 20
    area = lambda: shot_image(agent.cmd("shot", "cursor", share["cursor"])).convert("RGB").crop(
        (told["x"] + 20, told["y"] + 8, told["x"] + 200, told["y"] + told["height"] - 8)).getcolors(9999)
    assert len(area()) > 5
    s.cmd("person", person(s, share["cursor"]), "window", b, "nothing")
    press("windows") if not sheet(s) else None
    assert sheet(s) and len(area()) == 1, area()
    s.cmd("unshare", share["id"])
    s.cmd("sheet", 1, "close")
    # Nor does it find them in a list of its own.
    share, agent = lend(s, "windows=all", "claude")
    s.cmd("person", person(s, share["cursor"]), "window", b, "nothing")
    i = next(i for i in agent.cmd("panel")["items"] if i["kind"] == "windows")
    agent.cmd("click", share["cursor"], i["x"] + 20, i["y"] + 15)
    told = sheet(s, share["cursor"])
    assert [r["title"] for r in told["rows"]] == ["letter"], told
    s.cmd("unshare", share["id"])
    s.cmd("focus", 1, a)
    assert s.cursors()[1]["focus"] == a
    # At a desktop that is closed to them there is still a way to another.
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    s.cmd("person", person(s, 1), "admin", "off")
    s.cmd("desktop-open", out, 2, 1, "off")
    s.cmd("desktop", two, 2)
    current = lambda: s.cmd("desktops")["screens"][0]["current"]
    assert current() == 2
    for wanted in (False, True):
        press("desktops")
        assert [r["id"] for r in sheet(s)["rows"] if r["id"].startswith("desktop")] == \
            ["desktop-1", "desktop-3", "desktop-4"], sheet(s)
        row = sheet_row(s, "desktop-3")
        s.cmd("click", 1, *((row["x"] + 20, row["y"] + 15) if wanted else (250, 800)))
        assert not sheet(s) and current() == (3 if wanted else 2)
    s.alive()


def test_a_bar_has_a_way_to_everything(s):
    """However wide a screen is, whatever its desktops are called and whatever the
    clock says: nothing in the bar lies on something else, and there is a way to
    each window and each desktop, if only by a list."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    ids = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(3)]
    alex, sam = Own(s, "Alex", "390x750"), Own(s, "Sam", "390x750") # (one is in a window, one in none)
    s.cmd("focus", alex.cursor, ids[1])
    s.cmd("person", alex.who, "admin", "on")
    for name in ("Robin", "Somebody with a long name", "Kim"):
        s.cmd("cursor-new", name)

    def fits(width, cursor, what):
        told = s.cmd("panel", cursor)["items"] if cursor != 1 else s.cmd("panel")["items"]
        boxes = sorted((i["x"], i["x"] + i["width"], i["kind"]) for i in told)
        assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])), (what, width, boxes)
        assert boxes[0][0] >= 0 and boxes[-1][1] <= width, (what, width, boxes)
        kinds = [i["kind"] for i in told]
        assert "windows" in kinds or kinds.count("window") == 3, (what, width, boxes)
        assert "desktops" in kinds or kinds.count("desktop") == 4, (what, width, boxes)
        assert all(i["width"] >= 24 for i in told if i["kind"] != "clock"), (what, width, boxes)
        assert all(i["width"] >= 44 for i in told if i["kind"] == "windows"), (what, width, boxes)
        if width < 640:
            assert ("menu" in kinds) == ("near" in kinds) == (cursor == alex.cursor), (what, width, boxes)
            assert "clock" not in kinds or "near" not in kinds, (what, width, boxes)
        else:
            assert "clock" in kinds and "cursor" in kinds and "bell" in kinds, (what, width, boxes)
            assert ("running" in kinds) == (width >= 800), (what, width, boxes)
        return kinds
    timed = {}
    for clock in ("24", "12"):
        s.cmd("set", "clock", clock)
        for names, called in (((), ""), ((1,), "Downloads"), ((1,), "Quarterly planning"), ((1, 2), "Quarterly planning"),
                              ((1, 2, 3, 4), "Quarterly planning")):
            for n in range(1, 5):
                s.cmd("desktop-name", out, n, called if n in names else "")
            for infinite in ("off", "on"):
                s.cmd("desktop-infinite", out, 1, infinite)
                for width in (320, 337, 360, 390, 430, 520, 639, 640, 660, 700, 768, 820, 900, 1024):
                    s.cmd("audience", alex.id, "size", f"{width}x500")
                    fits(width, alex.cursor, (clock, names, called, infinite, "own"))
                    if width < 640:
                        s.cmd("audience", sam.id, "size", f"{width}x500")
                        kinds = fits(width, sam.cursor, (clock, names, called, infinite, "own, in none"))
                        timed[clock, called[:1], infinite, width] = "clock" in kinds
                    if width in (520, 640, 700, 820):
                        s.cmd("output", out, "mode", f"{width}x500")
                        fits(width, 1, (clock, names, infinite, "main"))
    assert all(timed.values()), timed
    # (The time goes only where a name would have no room. In a window that is on
    # every desktop there is no "Fit" on an infinite one, but its menu.)
    s.cmd("pin", ids[1], "desktops")
    for width, there in ((320, False), (430, True)):
        s.cmd("audience", alex.id, "size", f"{width}x500")
        told = s.cmd("panel", alex.cursor)["items"]
        boxes = sorted((i["x"], i["x"] + i["width"]) for i in told)
        kinds = [i["kind"] for i in told]
        assert "menu" in kinds and "near" not in kinds and ("clock" in kinds) == there, (width, kinds)
        assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])), (width, boxes)
    s.alive()


def test_a_list_goes_on_being_of_what_there_is(s):
    """While a list is open windows come and go, and so do desktops. It says so,
    and what somebody has picked in it is still that one."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    ids = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(4)]
    alex = Own(s, "Alex", "390x750")
    rows = lambda: [r["id"] for r in (sheet(s, alex.cursor) or {"rows": []})["rows"] if r["id"]]
    picked = lambda: (lambda t: t["rows"][t["selected"]]["id"] if t["selected"] >= 0 else None)(sheet(s, alex.cursor))
    named = lambda *which: [f"window-{i}" for i in which]
    alex.cmd("click", *alex.item("windows"))
    assert rows() == named(*reversed(ids)), rows()
    s.cmd("key", alex.cursor, "Down")
    s.cmd("key", alex.cursor, "Down")
    chosen = picked()
    assert chosen in named(*ids), chosen
    gone = next(i for i in reversed(ids) if f"window-{i}" != chosen)
    s.cmd("close", gone)
    wait_for(lambda: gone not in s.windows() and f"window-{gone}" not in rows(), "it to go from the list")
    assert picked() == chosen
    late = s.spawn_window(1, "foot -T late -w 300x200")["id"]
    wait_for(lambda: rows()[:1] == named(late), "the new one to be in the list")
    assert picked() == chosen and len(rows()) == 4
    s.cmd("send", late, "desktop", 2)
    wait_for(lambda: f"window-{late}" not in rows(), "one that went to another desktop to go")
    assert alex.desktop() == 1 and picked() == chosen
    # Right is what is beside it: its menu. That closes with the window.
    s.cmd("key", alex.cursor, "Right")
    assert sheet(s, alex.cursor)["title"].startswith("number"), sheet(s, alex.cursor)
    s.cmd("close", int(chosen.split("-")[1]))
    wait_for(lambda: not sheet(s, alex.cursor), "its menu to close")
    # When there is none any more, there is no list.
    alex.cmd("click", *alex.item("windows"))
    assert rows(), sheet(s, alex.cursor)
    for i in s.windows():
        s.cmd("close", i) if i != late else None
    wait_for(lambda: not sheet(s, alex.cursor), "the empty list to close")
    # The desktops, by their names. The new one is always after the last.
    s.cmd("person", alex.who, "admin", "on")
    for n in range(1, 5):
        s.cmd("desktop-name", out, n, "ABCD"[n - 1])
    labels = lambda: [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["id"].startswith("desktop-")]
    chosen = lambda: (lambda t: t["rows"][t["selected"]]["label"])(sheet(s, alex.cursor))
    alex.cmd("click", *alex.item("desktops", 1))
    s.cmd("key", alex.cursor, "Down")
    s.cmd("key", alex.cursor, "Down")
    assert labels() == list("ABCD") and chosen() == "C"
    s.cmd("desktop-remove", out, 2)
    wait_for(lambda: labels() == list("ACD"), "B to go")
    assert chosen() == "C"
    s.cmd("desktop-remove", out, 3)
    wait_for(lambda: labels() == list("AC"), "D to go")
    s.cmd("desktop-add", out)
    wait_for(lambda: len(labels()) == 3, "a new one")
    assert chosen() == "C" and sheet_row(s, "add", alex.cursor)["enabled"]
    row = sheet_row(s, "add", alex.cursor)
    alex.cmd("click", row["x"] + 20, row["y"] + 15)
    assert alex.desktop() == 4 == len(s.cmd("desktops")["screens"][0]["names"]), alex.desktop()
    assert s.cmd("desktops")["screens"][0]["names"][:2] == ["A", "C"]
    # What is for a new one goes on being that.
    alex.cmd("click", *alex.item("desktops", 4))
    s.cmd("key", alex.cursor, "Up")
    s.cmd("key", alex.cursor, "Up")
    while picked() != "add":
        s.cmd("key", alex.cursor, "Up")
    s.cmd("desktop-remove", out, 1)
    wait_for(lambda: len(labels()) == 3, "one to go")
    assert picked() == "add"
    s.cmd("desktop-add", out)  # (and before the list can say so, Enter)
    s.cmd("key", alex.cursor, "Return")
    assert alex.desktop() == 5 == len(s.cmd("desktops")["screens"][0]["names"]), alex.desktop()
    s.alive()


def test_a_list_is_of_the_bar_it_hangs_from(s):
    """Their pointer goes to another screen while a list or a menu is open: it is of
    what it was of. And when that screen is gone, so is the menu."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "500x600")
    s.cmd("move", 1, 200, 300)
    ids = [s.spawn_window(1, f"foot -T 'here {n}' -w 200x150")["id"] for n in range(2)]
    other = s.cmd("output-add", "500x600")["name"]
    s.cmd("move", 1, 700, 300)
    there = s.spawn_window(1, "foot -T there -w 200x150")["id"]
    assert s.windows()[there]["output"] == other
    rows = lambda: [r["window"] if "window" in r else r["id"] for r in (sheet(s) or {"rows": []})["rows"]]
    s.cmd("click", 1, *panel_item(s, "windows", 0, out))
    mine = [r["id"] for r in sheet(s)["rows"]]
    assert mine == [f"window-{i}" for i in reversed(ids)], mine
    s.cmd("move", 1, 700, 400)
    s.cmd("desktop-name", other, 1, "Elsewhere")
    s.cmd("desktop-name", out, 1, "Here")
    time.sleep(0.4)
    assert [r["id"] for r in sheet(s)["rows"]] == mine
    s.cmd("sheet", 1, "close")
    s.cmd("click", 1, *panel_item(s, "desktops", 1, other), "right")
    assert sheet(s)["rows"]
    s.cmd("move", 1, 100, 400)
    s.cmd("output-remove", other)
    wait_for(lambda: not sheet(s), "the menu to close")
    # Nor is there one of a screen that is off.
    other = s.cmd("output-add", "500x600")["name"]
    for kind in ("menu", "list"):
        s.cmd("output", other, "on")
        s.cmd("move", 1, 700, 300)
        s.cmd("click", 1, *panel_item(s, "desktops", 1, other), *(["right"] if kind == "menu" else []))
        assert sheet(s)["rows"], kind
        s.cmd("move", 1, 100, 400)
        s.cmd("output", other, "off")
        wait_for(lambda: not sheet(s), f"the {kind} to close")
    # Somebody with a screen of their own, who was on that, has another before them now.
    s.cmd("output", other, "on")
    alex = Own(s, "Alex", "390x700")
    for kind in ("desktops", "windows"):
        at = alex.now()["output"]
        alex.cmd("click", *alex.item(kind, alex.desktop() if kind == "desktops" else 0))
        assert sheet(s, alex.cursor)["rows"], kind
        s.cmd("output", at, "off")
        wait_for(lambda: alex.now()["output"] not in (at, None), "them to be moved")
        wait_for(lambda: not sheet(s, alex.cursor), f"their list of {kind} to close")
        s.cmd("output", at, "on")
    s.alive()


def test_a_list_begins_where_they_are(s):
    """A program works on a desktop that is not showing. The list of desktops in its
    bar begins at that one, and not at the one the main screen has."""
    s.cmd("output", screen_name(s), "mode", "500x600")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    items = agent.cmd("panel", cid)["items"]
    i = next(i for i in items if i["kind"] == "desktops")
    assert i["id"] == 2, items
    agent.cmd("click", cid, i["x"] + 10, i["y"] + 15)
    told = sheet(s, cid)
    assert told["rows"][told["selected"]]["id"] == "desktop-2", told
    s.alive()


def test_a_choice_stays_what_somebody_chose(s):
    """Scrolled out of sight, what is picked in a menu or in Settings is still that."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T one -w 300x200")["id"]
    alex = Own(s, "Alex", "390x240")
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("focus", alex.cursor, a)
    picked = lambda: (lambda t: t["rows"][t["selected"]]["id"] if t["selected"] >= 0 else None)(sheet(s, alex.cursor))
    s.cmd("sheet", alex.cursor, "window", a)
    while picked() != "maximize":
        s.cmd("key", alex.cursor, "Down")
    told = sheet(s, alex.cursor)
    alex.cmd("move", told["x"] + 100, told["y"] + 100)
    s.cmd("key", alex.cursor, "Up") if picked() != "maximize" else None
    while picked() != "maximize":
        s.cmd("key", alex.cursor, "Down")
    top = {r["id"]: r["y"] for r in told["rows"]}
    alex.cmd("scroll", 1)
    alex.cmd("scroll", 1)
    assert {r["id"]: r["y"] for r in sheet(s, alex.cursor)["rows"]} != top
    assert picked() == "maximize"
    s.cmd("key", alex.cursor, "Return")
    wait_for(lambda: s.windows()[a]["tile"] == "maximized", "it to be maximized")
    s.alive()


def test_a_menu_of_a_screen_that_goes(s):
    """A screen is turned off while somebody chooses what everybody may do on a desktop
    of it: that is no choice any more, and nothing is changed by it."""
    other = s.cmd("output-add", "1280x720")["name"]
    Own(s, "Alex", "800x600")
    s.cmd("move", 1, 400, 300)
    about = lambda: s.cmd("sheet", 1, "desktop", other, 1) and sheet_row(s, "who-everyone")
    assert about()["pick"] == "use+move"
    cell = next(c for c in about()["cells"] if c["name"] == "see")
    lines = [f"output {other} off", f"move 1 {cell['x'] + cell['width'] // 2} {cell['y'] + cell['height'] // 2}",
             "button 1 left down", "button 1 left up"]
    s.q.sock.sendall("".join(line + "\n" for line in lines).encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in lines)
    time.sleep(0.2)
    s.cmd("output", other, "on")
    assert about()["pick"] == "use+move" and not about()["said"], about()
    pick(s, "who-everyone", "see")  # (as it is with the screen there)
    assert about()["pick"] == "see", about()
    s.alive()


def test_what_is_picked_can_be_seen(s):
    """On a small screen a list is longer than there is room for. What Enter, or a
    click, is for is always in sight: when it is opened, when it is scrolled, and
    when the screen turns."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    ids = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(9)]
    alex = Own(s, "Alex", "390x320")

    def seen(cursor=alex.cursor):
        told = sheet(s, cursor)
        row = told["rows"][told["selected"]]
        assert told["selected"] >= 0 and row["y"] >= told["y"] and \
            row["y"] + row["height"] <= told["y"] + told["height"], told
        return row["id"]
    s.cmd("focus", alex.cursor, ids[1])
    alex.cmd("click", *alex.item("windows"))
    assert seen() == f"window-{ids[1]}"
    for key in ("Page_Up", "Page_Down", "Page_Up"):
        s.cmd("key", alex.cursor, key)
        first = seen()
    assert first != f"window-{ids[1]}"
    s.cmd("audience", alex.id, "size", "390x240")
    assert seen()
    # Others come before it: it is still that, and still in sight.
    was = seen()
    order = [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    for n in range(5):
        s.spawn_window(1, f"foot -T 'late {n}' -w 300x200")
        wait_for(lambda: len(sheet(s, alex.cursor)["rows"]) == len(order) + n + 1, "it in the list")
        assert seen() == was
    alex.cmd("move", *[(r["x"] + 30, r["y"] + 20) for r in sheet(s, alex.cursor)["rows"] if r["id"] == seen()][0])
    order = [r["y"] for r in sheet(s, alex.cursor)["rows"]]
    alex.cmd("scroll", 2)
    assert [r["y"] for r in sheet(s, alex.cursor)["rows"]] != order
    now = seen()
    s.cmd("key", alex.cursor, "Return")
    assert f"window-{s.cursors()[alex.cursor]['focus']}" == now
    # The apps: below the last row there is a frame, and not one more app.
    alex.cmd("click", *alex.item("apps"))
    told = s.cmd("launcher", alex.cursor)["launcher"]
    assert len(told["results"]) >= 4 and told["selected"] == 0, told
    before = set(s.windows())
    alex.cmd("click", told["x"] + told["width"] // 2, told["y"] + told["height"] - 3)
    told = s.cmd("launcher", alex.cursor)["launcher"]
    assert told and told["selected"] == 0 and set(s.windows()) == before, told
    s.cmd("launcher", alex.cursor, "close") if told else None
    # Somebody before a desktop that is closed to them gets to the last one, also
    # with a wheel.
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    while len(s.cmd("desktops")["screens"][0]["names"]) < 11:
        s.cmd("desktop-add", out)
    s.cmd("output", out, "mode", "500x300")
    s.cmd("person", person(s, 1), "admin", "off")
    s.cmd("desktop-open", out, 2, 1, "off")
    s.cmd("desktop", two, 2)
    i = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktops")
    s.cmd("click", 1, i["x"] + 10, i["y"] + 15)
    told = sheet(s)
    last = told["rows"][[r["id"] for r in told["rows"]].index("desktop-11")]
    assert last["y"] > told["y"] + told["height"], told
    s.cmd("move", 1, told["x"] + 60, told["y"] + 60)
    for _ in range(12):
        s.cmd("scroll", 1, 1)
    row = sheet_row(s, "desktop-11")
    assert row["y"] + row["height"] <= told["y"] + told["height"], sheet(s)
    s.cmd("click", 1, row["x"] + 20, row["y"] + 15)
    assert s.cmd("desktops")["screens"][0]["current"] == 11
    s.alive()


def test_a_pause_is_for_a_key_that_is_held_too(s):
    """Somebody at a screen of their own holds a key down in what they have open,
    and is stopped for a while: it goes no further by itself."""
    alex = Own(s, "Alex", "800x600")
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    viewer = Vnc(Guest.port)
    now = lambda: s.cmd("launcher", alex.cursor)["launcher"]
    viewer.click(*alex.item("apps"))
    wait_for(now, "the apps")
    viewer.type("x")
    viewer.s.sendall(struct.pack("!BBxxI", 4, 1, ord("e")))  # (and it stays down)
    wait_for(lambda: len(now()["query"]) > 5, "the key to repeat")
    share = s.cursors()[alex.cursor]["shared"]["id"]
    s.cmd("share-pause", share, "on")
    was = now()
    assert was and was["query"].startswith("xeeee"), was
    time.sleep(0.5)
    assert now() == was, (was["query"], now()["query"])
    viewer.s.sendall(struct.pack("!BBxxI", 4, 0, ord("e")))
    s.cmd("share-pause", share, "off")
    viewer.type("y")
    wait_for(lambda: now() and now()["query"] == was["query"] + "y", "them to go on typing")
    viewer.close()
    s.alive()


def test_what_is_open_stays_when_the_screen_turns(s):
    """Somebody looks for an app, or types a name, and turns their phone, or its
    keyboard comes up: what they had open is still there, all of it on the screen,
    with what they typed."""
    alex = Own(s, "Alex", "390x750")
    turn = lambda w, h: s.cmd("audience", alex.id, "size", f"{w}x{h}")
    now = lambda: s.cmd("launcher", alex.cursor)["launcher"]

    def inside(w, h):
        told = now()
        assert told and told["x"] >= 8 and told["x"] + told["width"] <= w - 8 and \
            told["y"] >= alex.cmd("panel")["height"] + 8 and told["y"] + told["height"] <= h - 8, (w, h, told)
        return told
    alex.cmd("click", *alex.item("apps"))
    told = inside(390, 750)
    assert told["width"] == 374, told
    # (qoo's own apps are over the list, or in it where there is no room for that.)
    own = {t["name"] for t in told["tiles"]}
    s.cmd("key", alex.cursor, "Down")
    picked = told["results"][1]
    assert {"Qooers", "Settings"} <= own and "Desktops" not in own and not own & set(told["results"]), told
    for w, h in ((390, 340), (390, 330), (390, 240), (750, 390), (390, 750)):
        turn(w, h)
        told = inside(w, h)
        assert told["results"][told["selected"]] == picked and own == {t["name"] for t in told["tiles"]} | own & set(told["results"]), (w, h, told)
        assert bool(told["tiles"]) == (h >= 338) and all(8 <= t["x"] and t["x"] + t["width"] <= w - 8 for t in told["tiles"]), (w, h, told)
    s.cmd("type", alex.cursor, "n")  # (more than four have one, and no more than there is room for)
    for _ in range(3):
        s.cmd("key", alex.cursor, "Down")
    told = now()
    assert told["query"] == "n" and told["selected"] == 3 and 3 < len(told["results"]) <= 8, told
    picked = told["results"][3]
    for w, h in ((750, 390), (390, 330), (390, 240), (1200, 800), (390, 750)):
        turn(w, h)
        told = inside(w, h)
        assert told["query"] == "n" and told["results"][told["selected"]] == picked, (w, h, told)
        rows = (told["height"] - (told["first_row_y"] - told["y"]) - 6) // told["row_height"]
        assert rows >= 1 and (rows == min(8, len(told["results"])) or h < 500), (w, h, told)
    # With room for all of them again, the first one is at the top.
    alex.cmd("move", told["x"] + 60, told["first_row_y"] + 10)
    assert now()["selected"] == 0, now()
    alex.cmd("move", told["x"] + 60, told["first_row_y"] + 3 * 44 + 10)
    # What is picked can be seen, and is what a click is on, however few there are.
    turn(390, 250)
    told = inside(390, 250)
    rows = (told["height"] - (told["first_row_y"] - told["y"]) - 6) // told["row_height"]
    assert rows == 3 and told["selected"] == 3, told
    alex.cmd("move", told["x"] + 60, told["first_row_y"] + 10)
    assert now()["selected"] == 1, now()  # (it goes on from the second)
    # (With something typed, End is for the text. Down a page at a time leads to the last.)
    s.cmd("key", alex.cursor, "End")
    assert now()["selected"] == 1 and now()["caret"] == 1, now()
    for _ in range(3):
        s.cmd("key", alex.cursor, "Next")
    assert now()["selected"] == len(told["results"]) - 1 or len(told["results"]) > 20
    for key in ("Prior", "Prior", "Prior", "Next"):
        s.cmd("key", alex.cursor, key)
    assert now()["selected"] == 3, now()
    s.cmd("launcher", alex.cursor, "close")
    # A name that is being typed.
    s.cmd("person", alex.who, "admin", "on")
    turn(390, 750)
    s.cmd("sheet", alex.cursor, "desktop", screen_name(s), 1)
    row = sheet_row(s, "rename", alex.cursor)
    alex.cmd("click", row["x"] + 20, row["y"] + 15)
    s.cmd("type", alex.cursor, "Letters")
    turn(750, 390)
    turn(390, 330)
    told = now()
    assert told["kind"] == "prompt" and told["rows"][0]["value"] == "Letters", told
    assert told["x"] >= 8 and told["x"] + told["width"] <= 382 and told["y"] + told["height"] <= 322, told
    s.cmd("key", alex.cursor, "Return")
    assert s.cmd("desktops")["screens"][0]["names"][0] == "Letters"
    # On the main screen it is the same.
    s.cmd("move", 1, 1200, 700)
    s.cmd("launcher", 1, "open")
    s.cmd("type", 1, "e")
    s.cmd("output", screen_name(s), "mode", "600x480")
    told = s.cmd("launcher", 1)["launcher"]
    assert told and told["query"] == "e" and told["x"] >= 8 and told["x"] + told["width"] <= 592 and \
        told["y"] >= 42 and told["y"] + told["height"] <= 472, told
    s.alive()


def test_find_a_window_or_start_an_app(s):
    """Enter keeps its old meaning for an app word or a leading command."""
    s.cmd("move", 1, 450, 350)
    out = screen_name(s)
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps, exist_ok=True)
    with open(os.path.join(apps, "org.example.ink.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Sketch Inkpad\n"
                "Exec=foot -a org.example.ink -T fresh sleep 60\n")
    editor = Told(s, 1, "org.example.ink")
    w = editor.new("invoice")
    editor.new("topaz")
    menu = find_rows(s, 1, "top")
    assert menu["run_row"] == menu["selected"] == 0 and menu["first_window"] > 0, menu
    assert menu["windows"][0]["title"] == "topaz"
    menu = find_rows(s, 1, "inkpad")
    assert menu["selected"] == 0 and menu["results"][0] == "Sketch Inkpad", menu
    assert menu["first_window"] > 0 and {r["title"] for r in menu["windows"]} == {"invoice", "topaz"}
    s.cmd("key", 1, "Return")
    fresh = titled(s, "fresh")["id"]
    assert fresh != w

    s.cmd("output-add", "1280x720", "SIDE")
    s.cmd("desktop-name", "SIDE", 2, "Sketches")
    s.cmd("send", w, "screen", "SIDE")
    s.cmd("send", w, "desktop", 2)
    s.cmd("minimize", w)
    before = set(s.windows())
    menu = find_rows(s, 1, "INVOICE")
    assert menu["selected"] == menu["first_window"] == 0, menu
    assert menu["windows"] == [{"title": "invoice", "app": "Sketch Inkpad",
                                "desktop": "Sketches", "minimized": True, "usable": True,
                                "gone": False}], menu
    s.cmd("key", 1, "Return")
    assert s.cursors()[1]["focus"] == w and not s.windows()[w]["minimized"]
    assert s.cursors()[1]["output"] == "SIDE" and s.cursors()[1]["desktop"] == 2
    assert set(s.windows()) == before
    menu = find_rows(s, 1, "topaz")
    assert menu["first_window"] == 0, menu
    s.cmd("click", 1, menu["x"] + 24, menu["first_row_y"] + 14)
    assert s.cursors()[1]["output"] == out and s.cursors()[1]["focus"] == titled(s, "topaz")["id"]
    share, agent = lend(s, "windows=all", f"screen={out}", "limited")
    assert not find_rows(s, share["cursor"], "invoice", agent)["windows"]
    # An app that Apps does not know, as one of a Mac may be, still has a name.
    Told(s, 1, "com.example.paintbox").new("sunset")
    menu = find_rows(s, 1, "paintbox")
    assert [(r["title"], r["app"]) for r in menu["windows"]] == [("sunset", "Paintbox")], menu


def test_find_what_can_be_said_in_public(s):
    """The main launcher, a guest's separate picture, and the control socket."""
    out = screen_name(s)
    s.cmd("move", 1, 700, 400)
    editor = Told(s, 1, "publiceditor")
    editor.new("casepublic")
    closed = editor.new("casepayroll")
    s.cmd("send", closed, "desktop", 2)
    s.cmd("desktop-name", out, 2, "Payroll")
    restricted = editor.new("caseletter")
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    level(s, "Alex", "desktop", out, 2, "nothing")
    level(s, "Alex", "window", restricted, "use")
    Told(s, alex.cursor, "theirs").new("casetheirs")  # (opened there, on a desktop of everybody's)
    guest = Guest(s)
    before = steady(s, guest.id)
    names = lambda menu: {row["title"] for row in menu["windows"]}
    # What the screen shows already can be found on it, whatever was said of it.
    assert names(find_rows(s, 1, "case")) == {"casepublic", "caseletter", "casetheirs"}
    s.cmd("send", restricted, "desktop", 3)
    menu = find_rows(s, 1, "case")
    assert names(menu) == {"casepublic", "casetheirs"}, menu
    for secret in ("caseletter", "casepayroll", "Payroll"):
        assert secret not in json.dumps(menu)
    assert steady(s, guest.id) == before
    # Nor is it if somebody whose place is there is kept from it.
    s.cmd("person", alex.who, "window", restricted, "default")
    assert names(find_rows(s, 1, "case")) == {"casepublic", "caseletter", "casetheirs"}
    kim = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    s.cmd("person", kim, "admin", "off")
    level(s, kim, "level", "box")
    assert names(find_rows(s, 1, "case")) == {"casepublic", "casetheirs"}
    level(s, kim, "level", "use")
    # And what they keep to themselves is not called by its name on a screen for all.
    theirs = titled(s, "casetheirs")["id"]
    s.cmd("send", theirs, "desktop", 3)
    assert names(find_rows(s, 1, "case")) == {"casepublic", "caseletter", "casetheirs"}
    s.cmd("person", "everyone", "shared", theirs, "see")
    assert "casetheirs" in names(find_rows(s, 1, "case"))
    for whom in ("everyone", kim):
        s.cmd("person", whom, "shared", theirs, "nothing")
        assert names(find_rows(s, 1, "case")) == {"casepublic", "caseletter"}, whom
        s.cmd("person", whom, "shared", theirs, "default")
    assert "casetheirs" in names(find_rows(s, 1, "case"))
    assert steady(s, guest.id) == before
    s.cmd("launcher", 1, "close")
    own = find_rows(s, alex.cursor, "case")["windows"]
    assert {r["title"] for r in own} == {"casepublic", "caseletter", "casetheirs"}, own
    assert steady(s, guest.id) == before


def test_find_only_what_i_can_see(s):
    """Boxes and hidden matches change no row, count, height or choice."""
    out = screen_name(s)
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1, "privatemarker")
    w = app.new("needlework")
    s.cmd("send", w, "desktop", 3)
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    level(s, "Alex", "desktop", out, 2, "nothing")
    level(s, "Alex", "window", w, "see")
    level(s, "Alex", "level", "see")
    level(s, "Alex", "opens", "off")
    alex.cmd("key", "alt+space")
    alex.cmd("type", "foot")
    limited = sheet(s, alex.cursor)
    assert limited and not limited["results"] and limited["run_row"] == -1, limited
    first = find_rows(s, alex.cursor, "needle")
    assert first["windows"] == [{"title": "needlework", "app": "Privatemarker",
                                 "desktop": "Desktop 3", "minimized": False, "usable": False,
                                 "gone": False}], first
    absent = find_rows(s, alex.cursor, "needlesecret")
    assert not absent["windows"] and absent["first_window"] == -1
    hidden = []
    for i in range(7):
        hidden.append(app.new(f"needlesecret{i}"))
        level(s, "Alex", "window", hidden[-1], "box" if i % 2 else "nothing")
    assert find_rows(s, alex.cursor, "needlesecret") == absent
    assert find_rows(s, alex.cursor, "needle") == first
    alex.cmd("key", "Return")
    assert alex.desktop() == 3 and s.cursors()[alex.cursor]["focus"] != w
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("minimize", w)
    assert not find_rows(s, alex.cursor, "needle")["windows"]
    level(s, "Alex", "window", w, "use")
    assert find_rows(s, alex.cursor, "needle")["windows"][0]["minimized"]
    alex.cmd("key", "Return")
    assert s.cursors()[alex.cursor]["focus"] == w and not s.windows()[w]["minimized"]
    for item in hidden:
        level(s, "Alex", "window", item, "see")
    assert len(find_rows(s, alex.cursor, "needle")["windows"]) == 5


def test_what_was_found_changes(s):
    """While the list is open each row stays with its window, whatever that is called by
    now and wherever it is. One that is gone, or not for them any more, says nothing, and
    Enter there does nothing: no other row gets under it."""
    out = screen_name(s)
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    target, other = app.new("statement"), app.new("statement-May")
    s.cmd("send", target, "desktop", 3)
    share, agent = lend(s, "windows=all", "helper")
    c = share["cursor"]
    rows = lambda by=s, cursor=1: [(w["title"], w["desktop"], w["gone"])
                                   for w in by.cmd("launcher", cursor)["launcher"]["windows"]]
    find_rows(s, c, "statement", agent)
    assert rows(agent, c) == [("statement-May", "Desktop 1", False), ("statement", "Desktop 3", False)]
    agent.cmd("key", c, "Down")
    s.cmd("desktop-open", out, 3, c, "off")
    assert rows(agent, c) == [("statement-May", "Desktop 1", False), ("", "", True)]
    before = s.cursors()[c]["focus"]
    agent.cmd("key", c, "Return")
    assert s.cursors()[c]["focus"] == before and s.cursors()[c]["launcher"]
    assert len(find_rows(s, c, "statement", agent)["windows"]) == 1
    s.cmd("desktop-open", out, 3, c, "on")
    find_rows(s, c, "statement", agent)
    agent.cmd("key", c, "Down")
    assert agent.cmd("key", c, "Return")["ok"]
    assert s.cursors()[c]["focus"] == target and s.cursors()[c]["desktop"] == 3
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    # It is called something else, and is on another desktop, when Enter comes.
    height = find_rows(s, 1, " statement ")["height"]
    order = [w[0] for w in rows()]
    if order[1] == "statement":
        s.cmd("key", 1, "Down")
    app.do("call", "statement", "working...")
    titled(s, "working...")
    s.cmd("send", target, "desktop", 2)
    assert ("working...", "Desktop 2", False) in rows() and len(rows()) == 2, rows()
    menu = sheet(s)
    assert menu["height"] == height and menu["windows"][menu["selected"]]["title"] == "working...", (height, menu)
    s.cmd("key", 1, "Return")
    assert s.cursors()[1]["focus"] == target and s.cursors()[1]["desktop"] == 2
    # One that is closed takes nothing with it.
    find_rows(s, 1, "statement")
    app.do("hide", "statement-May")
    wait_for(lambda: rows() == [("", "", True)], "the row to be empty")
    s.cmd("key", 1, "Return")
    assert s.cursors()[1]["launcher"] and s.cursors()[1]["focus"] == target
    s.alive()


def test_find_on_an_infinite_desktop(s):
    """An independent view moves to the match without taking anybody else along."""
    s.cmd("move", 1, 600, 400)
    out = screen_name(s)
    s.cmd("desktop-infinite", out, 1, "on")
    w = Told(s, 1).new("findme")
    alex, robin = Own(s, "Alex", "1000x700"), Own(s, "Robin")
    main, other = infinite(s), view_of(s, robin)
    alex.cmd("view", "pan", 5000, 0)
    at, left = s.windows()[w], lambda: view_of(s, alex)["x"] - 500
    assert left() > at["x"] + 100, (left(), at)  # (it goes over the edge, to the left)
    assert find_rows(s, alex.cursor, "findme")["first_window"] == 0
    alex.cmd("key", "Return")
    wait_for(lambda: left() < at["x"], "all of it to be in their view")
    assert s.cursors()[alex.cursor]["focus"] == w
    assert infinite(s) == main and view_of(s, robin) == other


def test_what_is_closed_is_not_told(s):
    """Of a desktop that is not for them, and of a window that is not there for
    them, somebody who is no admin finds no name: not in the bar, in what it says
    under the pointer, in the menus or in the settings."""
    out = screen_name(s)
    s.cmd("desktop-name", out, 2, "Payroll")
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "foot -T mine")["id"]
    other = s.spawn_window(1, "foot -T salaries -a secretapp")["id"]
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "desktop", out, 2, "nothing")
    s.cmd("person", alex.who, "window", other, "nothing")
    s.cmd("desktop", 1, 2)

    def words():
        told = [alex.cmd("panel"), alex.see()]
        for kind, n in (("cursor", 1), ("desktop", 1), ("cursor", alex.cursor)):
            alex.cmd("move", *alex.item(kind, n))

            def showing():
                tips = s.cmd("tips")
                if any(t["id"] == alex.cursor and t["on"] == {"kind": kind, "id": n}
                       and t["showing"] for t in tips["cursors"]):
                    return tips
            told.append(wait_for(showing, f"the note about {kind} {n}", timeout=0.8))
        for sheet_words in (("settings", "qooers"), ("qooers",), ("qooers", 1), ("qooers", "table"), ("qooer", 1), ("window", mine), ("desktop", out, 1)):
            if s.q.cmd("sheet", alex.cursor, *sheet_words)["ok"]:
                told.append(sheet(s, alex.cursor))
                s.cmd("sheet", alex.cursor, "close")
        return json.dumps(told)
    told = words()
    assert "another desktop" in told.lower(), told
    # (Nor does a program that acts for them find what it looks like, or who is
    # there; only that there is one.)
    s.cmd("desktop-color", out, 2, "#ff0000")
    s.cmd("desktop-infinite", out, 2, "on")
    share, agent = lend(s, "windows=all", "claude")
    s.cmd("desktop-open", out, 2, share["cursor"], "off")
    there = agent.cmd("desktops")["screens"][0]
    assert (there["colors"][1], there["infinite"][1], there["qooers"][1], there["windows"][1]) == (None, None, [], []), there
    assert there["closed"] == [[], [share["cursor"]], [], []] and 2 not in there["background"], there
    s.cmd("unshare", share["id"])
    s.cmd("desktop-infinite", out, 2, "off")
    for word in ("Payroll", "salaries", "secretapp"):
        assert word not in told, (word, told)
    # Nor do they put a window there.
    s.cmd("sheet", alex.cursor, "window", mine)
    click_row(s, "move", alex.cursor)
    assert not [r for r in sheet(s, alex.cursor)["rows"] if r["id"] == "send-2"]
    s.cmd("sheet", alex.cursor, "close")
    # A desktop made for a window that is not there for them is not there either.
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, other)
    s.cmd("fullscreen", other, "on")
    made = wait_for(lambda: s.windows()[other]["fullscreen"] and s.windows()[other]["desktop"], "it to have the screen")
    assert s.cmd("desktops")["screens"][0]["made_for"][made - 1] == other, s.cmd("desktops")
    assert ("desktop", made) not in [(i["kind"], i["id"]) for i in alex.cmd("panel")["items"]]
    s.q.cmd("desktop", alex.cursor, made)
    assert alex.desktop() != made
    # And the one who may do everything is told everything. (What was said of
    # an admin by name holds, until one of them takes it back.)
    s.cmd("person", alex.who, "admin", "on")
    now = s.cmd("desktops")["screens"][0]["names"].index("Payroll") + 1  # (one more is before it)
    s.cmd("person", alex.who, "desktop", out, now, "default")
    s.cmd("desktop", 1, now)
    told = words()
    assert "Payroll" in told, told


def test_open_an_app_on_a_phone(s):
    """Only their own launch from the whole desktop fits a window for them."""
    alex = Own(s, "Alex", "390x844", home=True)
    near = lambda: alex.cmd("view")["near"]
    whole = alex.see()["zoom"]
    app = Told(s, alex.cursor)
    w = app.new("Notes")
    assert near() == w and alex.see()["zoom"] > whole
    dialog = app.new("Save", "Notes")
    wait_for(lambda: near() == dialog, "the question")
    app.do("hide", "Save")
    wait_for(lambda: near() == w, "the window that asked")
    alex.cmd("click", *alex.item("near", w))
    assert not near() and alex.see()["zoom"] == whole
    app.new("Again", "Notes")
    app.do("hide", "Again")
    alex.cmd("focus", w)
    assert not near() and alex.see()["zoom"] == whole
    # A second launch, with something else to go back to.
    other = Told(s, alex.cursor)
    second = other.new("Mail")
    assert near() == second
    other.do("hide", "Mail")
    wait_for(lambda: not near() and alex.see()["zoom"] == whole, "the whole desktop")
    # They look at the same desktop. Neither another person's launch nor
    # choosing an existing window makes it come up close.
    ben = Own(s, "Ben", "639x750")
    sam = Own(s, "Sam", "640x750")
    wide = Told(s, sam.cursor).new("Wide")
    ben.cmd("focus", wide)
    assert not sam.cmd("view")["near"] and not ben.cmd("view")["near"]
    mine = Told(s, ben.cursor).new("Narrow")
    assert ben.cmd("view")["near"] == mine and not sam.cmd("view")["near"]
    ben.cmd("view", "back")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    ben.cmd("view", "zoom", 0.5)
    Told(s, ben.cursor).new("Zoomed")
    assert not ben.cmd("view")["near"] and ben.see()["zoom"] == 0.5
    ben.cmd("view", "fit")
    ben.cmd("move", 320, 390)
    fitted = Told(s, ben.cursor).new("Fitted")
    assert ben.cmd("view")["near"] == fitted
    ben.cmd("view", "back")
    assert not ben.cmd("view")["near"]
    s.alive()


def test_tablet_bar_makes_room_for_titles(s):
    """The window count budgets the bar. Long titles do not change those budgets."""
    alex = Own(s, "Morgan", "820x1180", home=True, touch=True)
    app = Told(s, alex.cursor)

    def widths():
        items = alex.cmd("panel")["items"]
        return {k: [i["width"] for i in items if i["kind"] == k] for k in ("window", "clock", "desktops")}

    for _ in range(5):
        s.cmd("desktop-add", screen_name(s))
    roomy = widths()
    app.new("Calendar")
    app.new("Drafts")
    app.new("Notebook")
    compact = widths()
    assert len(compact["window"]) == 3 and min(compact["window"]) >= 104, compact
    assert compact["clock"] and compact["clock"] < roomy["clock"], (roomy, compact)
    assert compact["desktops"] == [40], compact
    app.do("hide", "Drafts")
    wait_for(lambda: len(widths()["window"]) == 2, "two buttons")
    app.new("A-very-long-document-title")
    assert widths() == compact
    # Allow for different weekday and month lengths. The date returns before
    # the word Desktops, and the weekday only when both of those fit.
    stages = []
    for width in range(820, 1101, 10):
        s.cmd("audience", alex.id, "size", f"{width}x760+touch")
        bar = widths()
        stage = (bar["clock"] > compact["clock"], bar["desktops"] > [40], bar["clock"] == roomy["clock"])
        if not stages or stages[-1] != stage:
            stages.append(stage)
    assert stages == [(False, False, False), (True, False, False), (True, True, False), (True, True, True)]
