"""Apps by category, the terminal that qoo opens, icons that are drawings, and the computer's own switch."""
import contextlib
import os
import shutil
import subprocess
import tempfile
import time

from support import (
    ROOT, Own, Session, click_row, lend, no_admin, person, pick, read, sheet, sheet_row, shot_image, wait_for,
)

ONLY_OURS = {"XDG_DATA_DIRS": "/nowhere"}  # (none of what is installed here)


def entry(s, id, name=None, categories="", more="", program="true"):
    """An app of this session's own."""
    folder = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, id + ".desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name or id}\nExec={program}\n" +
                (f"Categories={categories}\n" if categories else "") + more)


def some_apps(s):
    for id, categories in (("Browser", "Network;WebBrowser;"), ("Mailer", "GTK;Office;Email;Network;"),
                           ("Sheets", "Office;Spreadsheet;"), ("Shop", "Network;FileTransfer;Game;"),
                           ("Files", "System;FileTools;FileManager;"), ("Editor", "GTK;TextEditor;"),
                           ("Calc", "Utility;Calculator;"), ("Paint", "Graphics;2DGraphics;"),
                           ("Script", ""), ("Odd", "X-Nobody-Knows;")):
        entry(s, id.lower(), id, categories)
    entry(s, "top", "Top", "System;Monitor;", "Terminal=true\n")
    entry(s, "notes", "Notes", more="X-Qoo-Mac=studio\n")


def menu(s, cursor=1, *words):
    return s.cmd("launcher", cursor, *words)["launcher"]


def start(s, cursor, name):
    menu(s, cursor, "open")
    s.type(cursor, name)
    assert menu(s, cursor)["results"][0] == name, menu(s, cursor)
    s.cmd("key", cursor, "Return")
    assert menu(s, cursor) is None


def test_apps_by_category(s):
    """Beside the list are the categories there are. Keys and pointers choose one, each cursor for itself."""
    some_apps(s)
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 500, 200)
    s.cmd("move", two, 1100, 400)
    told = menu(s, 1, "open")
    names = [c["name"] for c in told["categories"]]
    assert names == ["All apps", "Internet", "Utilities", "Office", "Graphics", "Games", "On a Mac", "Other",
                     "In a terminal"], names
    assert told["category"] == "All apps" and told["results"] == [
        "Browser", "Calc", "Editor", "Files", "Terminal", "Mailer", "Sheets", "Paint", "Shop", "Notes", "Odd",
        "Script", "Top"], told["results"]
    assert [(c["name"], c["row"]) for c in told["sections"]] == [
        ("Internet", 0), ("Utilities", 1), ("Office", 5), ("Graphics", 7), ("Games", 8), ("On a Mac", 9),
        ("Other", 10), ("In a terminal", 12)], told["sections"]
    whole = told["height"]

    # With keys. The list of one begins at its first, and Apps stays as high as it is.
    s.cmd("key", 1, "Down")
    s.cmd("key", 1, "Right")
    s.cmd("key", 1, "Right")
    told = menu(s)
    assert (told["category"], told["results"], told["selected"], told["tile"], told["height"]) == (
        "Utilities", ["Calc", "Editor", "Files", "Terminal"], 0, -1, whole), told
    assert told["sections"] == [], told
    s.cmd("key", 1, "Left")
    s.cmd("key", 1, "Left")
    s.cmd("key", 1, "Left")
    assert menu(s)["category"] == "In a terminal" and menu(s)["results"] == ["Top"], menu(s)  # (round)
    s.cmd("key", 1, "Up")  # (to qoo's own, where the same keys go along them)
    tile = menu(s)["tile"]
    s.cmd("key", 1, "Right")
    assert tile >= 0 and menu(s)["tile"] != tile and menu(s)["category"] == "In a terminal", menu(s)
    s.cmd("key", 1, "Down")

    # With a pointer. Being over one chooses nothing.
    other = menu(s, two, "open")
    assert other["category"] == "All apps", other
    office = next(c for c in other["categories"] if c["name"] == "Office")
    s.cmd("move", two, office["x"] + 20, office["y"] + office["height"] // 2)
    assert menu(s, two)["category"] == "All apps" and menu(s, two)["selected"] == 0, menu(s, two)
    s.screenshot("two")
    s.cmd("button", two, "left")
    assert menu(s, two)["results"] == ["Mailer", "Sheets"] and menu(s)["category"] == "In a terminal"
    s.cmd("move", two, other["x"] + other["width"] - 60, other["first_row_y"] + other["row_height"] + 10)
    assert menu(s, two)["selected"] == 1, menu(s, two)
    # (Below the last one is nothing.)
    s.cmd("move", two, other["x"] + other["width"] - 60, other["first_row_y"] + 4 * other["row_height"] + 10)
    s.cmd("button", two, "left")
    assert menu(s, two)["selected"] == 1, menu(s, two)

    # What is typed is looked for in all of them; then the one that was chosen is back.
    s.type(two, "brow")
    assert menu(s, two)["results"][0] == "Browser" and menu(s, two)["categories"] == [], menu(s, two)
    s.cmd("key", two, "ctrl+u")
    assert menu(s, two)["category"] == "Office" and menu(s, two)["results"] == ["Mailer", "Sheets"], menu(s, two)
    s.cmd("key", two, "Escape")
    assert menu(s, two, "open")["category"] == "All apps"


test_apps_by_category.env = ONLY_OURS


def test_categories_where_there_is_room(s):
    """A few apps are one list. So are many where the names would not fit beside them; on a phone they do."""
    entry(s, "one", "One", "Network;")
    entry(s, "two", "Two", "Office;")
    told = menu(s, 1, "open")
    assert told["categories"] == [] and len(told["results"]) == 3, told
    s.cmd("key", 1, "Right")
    assert menu(s)["results"] == told["results"], menu(s)
    s.cmd("key", 1, "Escape")
    some_apps(s)
    phone = Own(s, "Alex", "390x750")
    told = phone.cmd("launcher", "open")["launcher"]
    assert len(told["categories"]) == 9 and all(c["height"] >= 20 for c in told["categories"]), told
    last = told["categories"][-1]
    assert last["y"] + last["height"] <= told["y"] + told["height"], told
    phone.cmd("key", "Right")
    phone.cmd("key", "Right")
    assert sheet(s, phone.cursor)["category"] == "Utilities"
    s.cmd("audience", phone.id, "size", "750x300")  # (it is turned: all of them again)
    told = wait_for(lambda: not sheet(s, phone.cursor)["categories"] and sheet(s, phone.cursor), "the list")
    assert len(told["results"]) >= 14 and told["category"] == "", told


test_categories_where_there_is_room.env = ONLY_OURS


def test_pages_of_settings_in_apps(s):
    """Typing what a page of Settings is called, or what is on it, goes straight to that page: for whoever
    may open it, on the screen of who typed."""
    entry(s, "backgrounds", "Background Tool")
    pages = (("screens", "Screens", "screens"), ("resolution", "Screens", "screens"),
             ("display", "Screens", "screens"), ("moni", "Screens", "screens"),
             ("mouse and keyboard", "Mouse and keyboard", "input"), ("mouse", "Mouse and keyboard", "input"),
             ("TRACKPAD", "Mouse and keyboard", "input"), ("touchpad", "Mouse and keyboard", "input"),
             ("natural scrolling", "Mouse and keyboard", "input"),
             ("wallpaper", "Appearance", "appearance"), ("background", "Appearance", "appearance"),
             ("shadows", "Appearance", "appearance"), ("title bars", "Appearance", "appearance"),
             ("reduce motion", "Appearance", "appearance"),
             ("general", "General", "general"), ("snapping", "Windows", "windows"),
             ("default terminal", "General", "general"), ("startup", "General", "general"),
             ("start with qoo", "General", "general"), ("mac", "General", "general"),
             ("keyboard layout", "Mouse and keyboard", "input"), ("layout", "Mouse and keyboard", "input"),
             ("mouse speed", "Mouse and keyboard", "input"), ("repeat", "Mouse and keyboard", "input"),
             ("input", "Mouse and keyboard", "input"), ("window size", "Windows", "windows"),
             ("infinite desktops", "Desktops", "desktops"))
    pages += tuple((words, "About qoo", "about") for words in
                   ("about", "new", "what's new", "what’s new", "changes", "changelog", "version"))
    # Qooers has its own app. Every other tab needs at least one search that opens it.
    s.cmd("sheet", 1, "settings", "general")
    assert {p["id"] for p in sheet(s)["pages"]} == {page for _, _, page in pages} | {"qooers"}
    for words, name, page in pages:
        s.cmd("sheet", 1, "close")
        menu(s, 1, "open")
        s.type(1, words)
        assert menu(s)["results"][0] == name, (words, menu(s)["results"])
        s.cmd("key", 1, "Return")
        assert sheet(s)["kind"] == "settings" and sheet(s)["page"] == page, words
    s.cmd("sheet", 1, "close")

    # They are not listed, and take no place from what somebody means more: the start of an app's name, the
    # keys there are, all the desktops at once, and Settings as it opens.
    listed = menu(s, 1, "open")
    assert not {"Screens", "Appearance", "About qoo"} & set(listed["results"]), listed["results"]
    assert "Screens" not in [t["name"] for t in listed["tiles"]]
    s.cmd("launcher", 1, "close")
    menu(s, 1, "open")
    s.type(1, "sc")
    assert "Screens" not in menu(s)["results"], menu(s)["results"]  # (two letters are in too much)
    s.type(1, "r")
    assert menu(s)["results"][0] == "Screens", menu(s)["results"]
    for words, first in (("back", "Background Tool"), ("keyboard", "Shortcuts"), ("shortcuts", "Shortcuts"),
                         ("desktops", "Desktops"), ("settings", "Settings")):
        s.cmd("sheet", 1, "close")
        menu(s, 1, "open")
        s.type(1, words)
        found = menu(s)["results"]
        assert found[0] == first, (words, found)
        if words == "keyboard":
            assert found[1] == "Mouse and keyboard", found
            s.screenshot("keyboard")
        elif words == "desktops":
            assert found[:2] == ["Desktops", "Desktops"], found  # (all of them; and the page)
            s.screenshot("desktops")
    s.cmd("key", 1, "Return")
    assert sheet(s)["page"] == "general"
    s.cmd("sheet", 1, "close")

    # A real app with the same name or prefix stays in front of a matching page.
    entry(s, "mousepad", "Mousepad")
    entry(s, "layout", "Layout")
    for words, first in (("mouse", "Mousepad"), ("layout", "Layout")):
        menu(s, 1, "open")
        s.type(1, words)
        assert menu(s)["results"][:2] == [first, "Mouse and keyboard"], menu(s)
        s.cmd("launcher", 1, "close")

    # On a phone it opens there, and at the machine nothing does. Who is no admin is offered what is for them.
    phone = Own(s, "Alex", "360x640")
    no_admin(s, phone.cursor)
    phone.cmd("launcher", "open")
    s.type(phone.cursor, "resolution")
    assert menu(s, phone.cursor)["results"][0] == "Screens"
    phone.picture().save(s.screenshot("phone"))
    phone.cmd("key", "Return")
    assert sheet(s, phone.cursor)["page"] == "screens" and not sheet(s, 1)
    phone.cmd("sheet", "close")
    for words in ("wallpaper", "snapping", "general"):
        phone.cmd("launcher", "open")
        s.type(phone.cursor, words)
        assert not {"Appearance", "Windows", "General"} & set(menu(s, phone.cursor)["results"]), words
        phone.cmd("launcher", "close")

    # An admin no more, since the list was opened: the page is not theirs either.
    two = s.new_cursor("Robin")
    menu(s, two, "open")
    s.type(two, "wallpaper")
    assert menu(s, two)["results"][0] == "Appearance"
    no_admin(s, two)
    s.cmd("key", two, "Return")
    assert (sheet(s, two) or {}).get("page") != "appearance"
    s.cmd("sheet", two, "close")

    # An agent has no Settings, and so none of its pages.
    share, agent = lend(s, "helper")
    lent = share["cursor"]
    agent.raw(f"launcher {lent} open")
    s.type(lent, "resolution")
    assert "Screens" not in menu(s, lent)["results"]


test_pages_of_settings_in_apps.env = ONLY_OURS


def test_apps_that_are_not_for_here(s):
    """What belongs to another desktop is not in Apps. Parts of an app are, for who looks for them by name."""
    for id, more in (("gnomes", "OnlyShowIn=GNOME;XFCE;\n"), ("ours", "OnlyShowIn=GNOME;QOO;\n"),
                     ("family", "OnlyShowIn=wlroots;\n"), ("not-ours", "NotShowIn=KDE;qoo;\n"),
                     ("not-theirs", "NotShowIn=GNOME;\n"), ("hidden", "Hidden=true\n"),
                     ("nodisplay", "NoDisplay=true\n"), ("missing", "TryExec=/nowhere/missing\n")):
        entry(s, id, more=more)
    entry(s, "", "No desktop ID")
    entry(s, "org.example.thunar", "File Manager", "System;FileManager;")
    for id, name in (("thunar-bulk-rename", "Bulk Rename"), ("thunar-settings", "File Manager Settings"),
                     ("footclient", "Foot Client"), ("foot-server", "Foot Server"), ("foot", "Foot"),
                     ("thunarbolt", "Bolt")):
        entry(s, id, name)
    found = menu(s, 1, "open")["results"]
    assert sorted(found) == ["Bolt", "File Manager", "Terminal", "family", "not-theirs", "ours"], found
    for typed, name in (("bulk", "Bulk Rename"), ("foot cl", "Foot Client"), ("foot", "Foot")):
        s.type(1, typed)
        assert name in menu(s)["results"], (typed, menu(s)["results"])
        s.cmd("key", 1, "ctrl+u")
    for typed in ("gnomes", "not-ours", "hidden", "nodisplay", "missing"):
        s.type(1, typed)
        assert typed not in menu(s)["results"], (typed, menu(s)["results"])
        s.cmd("key", 1, "ctrl+u")
    # (What it starts is told the same.)
    s.cmd("key", 1, "Escape")
    out = os.path.join(s.dir, "desktop")
    s.cmd("spawn", 1, text=f"echo $XDG_CURRENT_DESKTOP > {out}")
    wait_for(lambda: read(out).strip() == "qoo:wlroots", "the name of the desktop")


test_apps_that_are_not_for_here.env = {**ONLY_OURS, "QOO_TERMINAL": "foot", "XDG_CURRENT_DESKTOP": None}


def often(s, cursor):
    told = menu(s, cursor, "open")
    s.cmd("launcher", cursor, "close")
    first = [c for c in told["sections"] if c["name"] == "Often used"]
    end = next((c["row"] for c in told["sections"] if c["name"] != "Often used"), 0)
    return told["results"][:end] if first else []


def test_often_used_apps(s):
    """What somebody starts most is first in their Apps, and in nobody else's. It can be turned off."""
    some_apps(s)
    kept = os.path.join(s.dir, ".config", "qoo", "settings.often")
    two = s.new_cursor("Alex")
    assert often(s, 1) == []
    for name in ("Paint", "Calc", "Sheets", "Calc", "Browser", "Calc", "Sheets", "Mailer"):
        start(s, 1, name)
    assert often(s, 1)[:2] == ["Calc", "Sheets"] and len(often(s, 1)) == 4, often(s, 1)
    assert often(s, two) == []
    start(s, two, "Paint")
    assert often(s, two) == ["Paint"] and "Calc" in often(s, 1)
    assert os.stat(kept).st_mode & 0o777 == 0o600 and "|calc|" in read(kept), read(kept)
    menu(s, 1, "open")
    s.screenshot("often")
    s.cmd("key", 1, "Return")  # (Enter in an Apps just opened: the first of them)
    assert "|calc|4000|" in read(kept), read(kept)

    # What an agent starts is not anybody's habit.
    before = read(kept)
    share, agent = lend(s, "all")
    agent.cmd("launcher", share["cursor"], "open")
    agent.cmd("type", share["cursor"], text="Paint")
    agent.cmd("key", share["cursor"], "Return")
    time.sleep(0.2)
    assert read(kept) == before, read(kept)

    # Whoever has that cursor next is somebody else.
    assert f"c:{two}|paint|" in read(kept), read(kept)
    s.cmd("cursor-remove", two)
    assert f"c:{two}|" not in read(kept) and "|calc|" in read(kept), read(kept)

    # An app that has gone is not in it. Off, and it is forgotten.
    os.unlink(os.path.join(s.dir, ".local", "share", "applications", "calc.desktop"))
    assert often(s, 1)[0] == "Sheets", often(s, 1)
    s.cmd("move", 1, 700, 300)
    s.cmd("key", 1, "alt+comma")
    assert sheet_row(s, "often")["on"], sheet_row(s, "often")
    click_row(s, "often")
    wait_for(lambda: not os.path.exists(kept), "it to be forgotten")
    s.cmd("key", 1, "Escape")
    start(s, 1, "Paint")
    assert often(s, 1) == [] and not os.path.exists(kept)


test_often_used_apps.env = ONLY_OURS


def test_very_often_used_apps(s):
    """Another start at the limit must not cost an app its place after a restart."""
    some_apps(s)
    settings = os.path.join(s.dir, "settings")
    env = {**ONLY_OURS, "HOME": s.dir, "QOO_SETTINGS": settings}
    today = int(time.time() // 86400)
    with open(settings + ".often", "w") as f:
        # One day ahead is allowed. Crossing midnight must not lower the score before the start.
        f.write(f"c:1|calc|999500|{today + 1}\nc:1|sheets|1000500|{today - 14}\n")
    with contextlib.closing(Session("often-before", env=env)) as q:
        start(q, 1, "Calc")
    with contextlib.closing(Session("often-after", env=env)) as q:
        names = often(q, 1)
        assert names == ["Calc", "Sheets"], names
    saved = read(settings + ".often")
    assert "|calc|999999|" in saved and "|sheets|999999|" in saved, saved


# ---- the terminal ------------------------------------------------------------

@contextlib.contextmanager
def with_terminals(name, *programs, lists=None, env=None, settings=None, starts=None):
    """A qoo on a machine that has just these terminals. Each says how it was started, and is foot."""
    tools = tempfile.mkdtemp(prefix="qoo-terminals-")
    config = os.path.join(tools, "config")
    os.makedirs(config)
    log = os.path.join(tools, "log")
    for program in programs:
        install(tools, program)
    os.symlink(shutil.which("grim"), tools + "/grim")  # (for the pictures)
    if lists:
        with open(os.path.join(config, "xdg-terminals.list"), "w") as f:
            f.write(lists)
    for id, text in (starts or {}).items():
        os.makedirs(os.path.join(config, "autostart"), exist_ok=True)
        with open(os.path.join(config, "autostart", id + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={id}\n{text}\n")
    s = Session(name, env={**ONLY_OURS, "PATH": tools, "XDG_CONFIG_HOME": config, "QOO_TERMINAL": None,
                           "DISPLAY": None, **(env or {})}, settings=settings)
    s.tools = tools
    s.started = lambda: read(log).splitlines()
    try:
        yield s
        s.alive()
    finally:
        s.close()
        shutil.rmtree(tools)


def test_what_starts_in_a_terminal(s):
    """A program that starts with qoo and needs a terminal has the one there is, told in its own
    way. Without any that is said, and what needs none starts all the same."""
    top = {"top": "Exec=top -d 1\nTerminal=true"}
    for terminal, says in (("foot", "foot -e sh -c top -d 1"), ("kitty", "kitty -- sh -c top -d 1"),
                           ("ghostty", "ghostty --gtk-single-instance=false -e sh -c top -d 1")):
        with with_terminals(f"starts-{terminal}", terminal, starts=top) as q:
            wait_for(q.started, "the terminal")
            assert q.started() == [f"{says}|{q.dir}"], q.started()
    with with_terminals("starts-none", starts={**top, "plain": "Exec=/usr/bin/touch plain"}) as q:
        wait_for(lambda: os.path.exists(f"{q.dir}/plain"), "what needs none")
        said = wait_for(q.notifications, "qoo to say so")
        assert [n["summary"] for n in said] == ["There is no terminal here"], said


def install(tools, program):
    path = os.path.join(tools, program)
    with open(path, "w") as f:
        f.write(f'#!/bin/sh\necho "{program} $*|$PWD" >> {tools}/log\n'
                f'exec /usr/bin/foot --app-id fake-{program} /usr/bin/cat\n')
    os.chmod(path, 0o755)


def opened(s, how):
    """What was started by that. (It has opened its window.)"""
    before, windows = len(s.started()), set(s.windows())
    how()
    wait_for(lambda: len(s.started()) > before, "a terminal")
    wait_for(lambda: set(s.windows()) - windows, "its window")
    return s.started()[-1]


def test_the_terminal_there_is(s):
    """Where nobody has chosen one, the best that is installed is opened, each told in its own way."""
    key = lambda q: lambda: q.cmd("key", 1, "alt+Return")
    with with_terminals("terminals", "foot", "alacritty", "xterm") as q:
        entry(q, "top", "Top", "System;", "Terminal=true\n", program="top -d 1")
        assert opened(q, key(q)) == f"alacritty |{q.dir}"
        assert opened(q, lambda: start(q, 1, "Top")) == f"alacritty -e top -d 1|{q.dir}"
        # One that is installed while it runs counts from then on. It is given a process for each window.
        install(q.tools, "ghostty")
        assert opened(q, key(q)) == f"ghostty --gtk-single-instance=false|{q.dir}"
        assert opened(q, lambda: start(q, 1, "Top")) == f"ghostty --gtk-single-instance=false -e top -d 1|{q.dir}"
        assert opened(q, lambda: q.cmd("spawn", 1, text="ghostty -e sh -c 'a; b'")).startswith(
            "ghostty --gtk-single-instance=false -e sh -c a; b|"), q.started()
        q.cmd("spawn", 1, text="ghostty +list-fonts")
        wait_for(lambda: q.started()[-1].startswith("ghostty +list-fonts|"), "it as it was said")
        # Chosen, with something said to it already.
        q.cmd("set", "terminal", text="ghostty --gtk-single-instance=true --title=x")
        assert opened(q, key(q)) == f"ghostty --gtk-single-instance=true --title=x|{q.dir}"
        q.cmd("set", "terminal", "nothing-like-it")
        assert opened(q, key(q)).startswith("ghostty --gtk-single-instance=false|"), q.started()
        q.cmd("set", "terminal", "foot")
        assert opened(q, key(q)) == f"foot |{q.dir}"
        assert opened(q, lambda: start(q, 1, "Top")) == f"foot -e top -d 1|{q.dir}"
    # What is written down for every desktop comes before that, and a script can say how foot starts.
    with with_terminals("listed", "ghostty", "foot", "kitty", lists="# mine\norg.gone.Terminal.desktop\nfoot.desktop\nkitty.desktop\n",
                        env={"QOO_FOOT": "foot -c /some/foot.ini"}) as q:
        assert opened(q, key(q)) == f"foot -c /some/foot.ini|{q.dir}"
        entry(q, "top", "Top", "System;", "Terminal=true\n", program="top")
        assert opened(q, lambda: start(q, 1, "Top")) == f"foot -c /some/foot.ini -e top|{q.dir}"
        q.cmd("set", "terminal", "kitty")
        assert opened(q, lambda: start(q, 1, "Top")) == f"kitty -- top|{q.dir}"


def test_no_terminal_at_all(s):
    """Without one, that is said. It was a key that did nothing."""
    with with_terminals("no-terminal") as q:
        entry(q, "top", "Top", "System;", "Terminal=true\n", program="top")
        q.cmd("key", 1, "alt+Return")
        note = wait_for(lambda: q.notifications(), "a word about it")[0]
        assert note["summary"] == "There is no terminal here", note
        start(q, 1, "Top")
        assert q.windows() == {}
        q.cmd("key", 1, "alt+comma")
        assert "terminal_app" not in [r["id"] for r in sheet(q)["rows"]]


def test_choose_a_terminal(s):
    """Settings has the terminals there are, and says so if the one that was chosen has gone."""
    with with_terminals("choose", "foot", "kitty", settings="terminal = ghostty\n") as q:
        q.cmd("move", 1, 700, 300)
        q.cmd("key", 1, "alt+comma")
        row = sheet_row(q, "terminal_app")
        assert [c["name"] for c in row["cells"]] == ["kitty", "Foot"] and row["pick"] == "kitty", row
        assert "ghostty is not installed. Using kitty" in row["value"], row
        q.screenshot("gone")
        # A refresh keeps the choices in place. Opening General again finds new programs.
        install(q.tools, "ghostty")
        click_row(q, "often")
        assert [c["name"] for c in sheet_row(q, "terminal_app")["cells"]] == ["kitty", "Foot"]
        assert sheet_row(q, "terminal_app")["pick"] == "kitty"
        q.cmd("key", 1, "Right")
        q.cmd("key", 1, "Left")
        assert sheet_row(q, "terminal_app")["pick"] == "Ghostty"
        pick(q, "terminal_app", "Foot")
        wait_for(lambda: q.cmd("settings")["settings"]["terminal"] == "foot", "it to be kept")
        assert "not installed" not in sheet_row(q, "terminal_app")["value"], sheet_row(q, "terminal_app")
        q.screenshot("chosen")
        q.cmd("key", 1, "Escape")
        assert opened(q, lambda: q.cmd("key", 1, "alt+Return")).startswith("foot |"), q.started()


def test_a_terminal_of_two_people(s):
    """What somebody runs in their window is theirs, also if one process has everybody's windows."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 300)
    s.cmd("move", two, 1200, 400)
    s.cmd("spawn", 1, text="exec foot --server")  # (as where /bin/sh is bash: it is the program itself that was started)
    wait_for(lambda: [f for f in os.listdir(s.runtime) if f.startswith("foot-")], "the one process")
    windows = {}
    for cursor in (1, two):
        before = set(s.windows())
        s.cmd("spawn", cursor, text="footclient --no-wait")
        windows[cursor] = wait_for(lambda: set(s.windows()) - before, "their window").pop()
    owner = lambda w: s.windows()[w]["opened_by"]
    assert owner(windows[1]) == person(s, 1) and owner(windows[two]) == person(s, two), s.windows()
    for cursor in (two, 1):
        before = set(s.windows())
        s.click_window(cursor, windows[cursor])
        s.type(cursor, "env -u XDG_ACTIVATION_TOKEN foot -T typed &\n")
        new = wait_for(lambda: set(s.windows()) - before, "what they typed").pop()
        assert owner(new) == person(s, cursor), (cursor, s.windows()[new])


# ---- icons -------------------------------------------------------------------

DRAWING = ('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">'
           '<rect width="48" height="48" fill="#ff0000"/></svg>')
STAND_IN = """#!/usr/bin/python3
import sys, time
from PIL import Image
a = sys.argv
open(a[0] + ".log", "a").write(a[-1] + "\\n")
if "slow" in a[-1]:
    time.sleep(60)
if "broken" not in a[-1]:
    Image.new("RGBA", (128, 128), (255, 0, 0, 255)).save(a[a.index("-o") + 1], "PNG")
"""


def drawings(s, *names):
    icons = os.path.join(s.dir, ".local", "share", "icons", "hicolor", "scalable", "apps")
    os.makedirs(icons, exist_ok=True)
    for name in names:
        with open(os.path.join(icons, name + ".svg"), "w") as f:
            f.write(DRAWING)
        entry(s, name, name.capitalize(), "Network;", f"Icon={name}\n")
    return icons


def is_red(s, name, cursor=1):
    told = menu(s, cursor)
    row = told["results"].index(name)
    x = next((c["x"] + c["width"] + 4 for c in told.get("categories", [])), told["x"]) + 32
    y = told["first_row_y"] + row * told["row_height"] + 10
    s.cmd("move", cursor, told["x"] + told["width"] - 40, told["y"] + 20)
    r, g, b = s.pixel("icon", x, y)[:3]
    return r > 230 and g < 40 and b < 40


def test_icons_that_are_drawings(s):
    """An app whose icon is an SVG has it in Apps. Something else draws it, once, and nobody waits for that."""
    tools = tempfile.mkdtemp(prefix="qoo-tools-")
    tool = os.path.join(tools, "rsvg-convert")
    with open(tool, "w") as f:
        f.write(STAND_IN)
    os.chmod(tool, 0o755)
    env = {**ONLY_OURS, "PATH": tools + ":" + os.environ["PATH"], "XDG_CACHE_HOME": tools + "/cache"}
    try:
        for again in (False, True):
            q = Session("drawn", env=env)
            try:
                icons = drawings(q, "aaa", "broken", "slow")
                path = os.path.join(icons, "aaa.svg")
                entry(q, "aab", "By path", "Network;", f"Icon={path}\n")
                entry(q, "aac", "By URI", "Network;", f"Icon=file://{path}\n")
                menu(q, 1, "open")
                if again:  # (HOME is another one: that is another file)
                    assert len(read(tool + ".log").splitlines()) >= 3
                for name in ("Aaa", "By path", "By URI"):
                    wait_for(lambda: is_red(q, name), f"the icon of {name}")
                wait_for(lambda: os.path.join(icons, "slow.svg") in read(tool + ".log"), "the last request")
                assert read(tool + ".log").splitlines().count(path) == 1, "the same file was drawn twice"
                assert not is_red(q, "Broken") and not is_red(q, "Slow")
                asked = len(read(tool + ".log").splitlines())
                q.cmd("key", 1, "Escape")
                menu(q, 1, "open")
                assert is_red(q, "Aaa") and len(read(tool + ".log").splitlines()) == asked, "drawn again"
                q.alive()
            finally:
                q.close()
        made = os.listdir(tools + "/cache/qoo/icons")
        assert len([m for m in made if m.endswith(".png")]) == 2 and len(made) == 2, made  # (nothing half done)
    finally:
        shutil.rmtree(tools)


def test_icons_without_the_tool(s):
    """Where nothing can draw them, the app has a letter, as one without an icon does."""
    tools = tempfile.mkdtemp(prefix="qoo-tools-")
    os.symlink(shutil.which("grim"), tools + "/grim")
    with contextlib.closing(Session("letters", env={**ONLY_OURS, "PATH": tools})) as q:
        drawings(q, "aaa")
        menu(q, 1, "open")
        time.sleep(0.3)
        assert not is_red(q, "Aaa")
        q.alive()
    if not shutil.which("rsvg-convert"):
        return  # (the rest is with the real one)
    with contextlib.closing(Session("really", env=ONLY_OURS)) as q:
        drawings(q, "aaa")
        menu(q, 1, "open")
        wait_for(lambda: is_red(q, "Aaa"), "the icon, by the real one")


# ---- switching it off ----------------------------------------------------------

class Logind:
    """A stand-in for logind (tests/logind.c) on a bus of its own. It switches nothing off."""

    def __init__(self, **answers):
        self.dir = tempfile.mkdtemp(prefix="qoo-logind-")
        self.address = f"unix:path={self.dir}/bus"
        flags = subprocess.run(["pkg-config", "--cflags", "--libs", "libsystemd"], capture_output=True, text=True,
                               check=True).stdout.split()
        subprocess.run(["cc", "-Wall", "-D_GNU_SOURCE", "-o", self.dir + "/logind",
                        os.path.join(ROOT, "tests", "logind.c"), *flags], check=True)
        self.say(**answers)
        self.bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address={self.address}"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(lambda: os.path.exists(self.dir + "/bus"), "the bus")
        self.proc = subprocess.Popen([self.dir + "/logind", self.address, self.dir], stdout=subprocess.PIPE, text=True)
        assert self.proc.stdout.readline() == "ready\n"

    def say(self, **answers):
        with open(self.dir + "/answers.new", "w") as f:
            f.writelines(f"{method} {word}\n" for method, word in answers.items())
        os.rename(self.dir + "/answers.new", self.dir + "/answers")

    def asked(self):
        return read(self.dir + "/asked").splitlines()

    def close(self):
        for proc in (self.proc, self.bus):
            proc.terminate()
            proc.wait()
        shutil.rmtree(self.dir)


CAN = {"CanPowerOff": "yes", "CanReboot": "yes", "PowerOff": "yes", "Reboot": "yes"}


@contextlib.contextmanager
def with_logind(name, env=None, **answers):
    logind = Logind(**answers)
    q = Session(name, env={**ONLY_OURS, "QOO_TEST_POWER": logind.address, **(env or {})})
    try:
        yield q, logind
    finally:
        q.close()
        logind.close()


def quit_rows(s, cursor=1):
    menu(s, cursor, "open")
    s.type(cursor, "quit")
    s.cmd("key", cursor, "Return")
    told = sheet(s, cursor)
    return [r["id"] for r in told["rows"] if r["id"]] if told and told["kind"] == "menu" else None


def offered(s, *rows):
    """Quit, once it offers just these. (logind answers when it does: open it until then.)"""
    def look():
        if quit_rows(s) == list(rows):
            return True
        s.cmd("key", 1, "Escape")
    wait_for(look, f"{rows} in Quit")


def chosen(s, cursor=1):
    told = sheet(s, cursor)
    return told["rows"][told["selected"]]["id"]


def test_shut_down(s):
    """Quit has the computer's own switch below it. It asks first, and logind does it."""
    with with_logind("shut-down", **CAN) as (q, logind):
        offered(q, "quit", "shut-down", "reboot", "stay")
        assert chosen(q) == "quit", sheet(q)  # (Enter means what it always did)
        q.screenshot("quit")
        q.cmd("key", 1, "Escape")
        # By its name in Apps, by the words people have for it. It is no program of that name that starts.
        for typed, name, row in (("shut", "Shut down", "shut-down"), ("poweroff", "Shut down", "shut-down"),
                                 ("power off", "Shut down", "shut-down"), ("reboot", "Restart the computer", "reboot"),
                                 ("restart the", "Restart the computer", "reboot")):
            menu(q, 1, "open")
            q.type(1, typed)
            assert menu(q)["results"][0] == name, (typed, menu(q)["results"])
            q.cmd("key", 1, "Return")
            assert chosen(q) == row and logind.asked() == [], (typed, sheet(q))
            q.cmd("key", 1, "Escape")
        entry(q, "powertop", "Powertop", "System;")
        menu(q, 1, "open")
        q.type(1, "power")  # (which is as much the beginning of something else)
        assert menu(q)["results"][:2] == ["Powertop", "Shut down"], menu(q)["results"]
        q.cmd("key", 1, "Escape")
        told = menu(q, 1, "open")
        listed = told["results"] + [t["name"] for t in told["tiles"]]
        assert "Shut down" not in listed and "Restart the computer" not in listed, listed
        q.cmd("key", 1, "Escape")
        # The number of windows is said.
        q.spawn_window(1, "foot")
        q.cmd("key", 1, "alt+shift+e")
        assert "One window will close for everyone." in [r["label"] for r in sheet(q)["rows"]], sheet(q)
        assert chosen(q) == "quit"
        click_row(q, "shut-down")
        assert q.proc.wait(timeout=5) == 0
        assert logind.asked() == ["PowerOff plain"], logind.asked()
    with with_logind("reboot", env={"QOO_CAN_RESTART": "1"}, **CAN) as (q, logind):
        offered(q, "restart", "quit", "shut-down", "reboot", "stay")
        assert chosen(q) == "quit", sheet(q)
        click_row(q, "reboot")
        assert q.proc.wait(timeout=5) == 0  # (not 85, which would have qoo itself start again)
        assert logind.asked() == ["Reboot plain"], logind.asked()


def test_shut_down_is_refused(s):
    """If logind says no after all, qoo goes on and says why. What it does not allow is not offered."""
    with with_logind("refused", **{**CAN, "PowerOff": "no", "CanReboot": "challenge"}) as (q, logind):
        offered(q, "quit", "shut-down", "stay")
        click_row(q, "shut-down")
        note = wait_for(lambda: q.notifications(), "why not")[0]
        assert note["summary"] == "This computer was not shut down" and "being installed" in note["body"], note
        q.alive()
        logind.say(**{**CAN, "CanPowerOff": "no", "CanReboot": "no"})
        menu(q, 1, "open")  # (it is asked again, each time)
        q.cmd("key", 1, "Escape")
        q.spawn_window(1, "foot")
        offered(q, "quit", "stay")
        logind.say(**CAN)
        q.cmd("key", 1, "Escape")
        offered(q, "quit", "shut-down", "reboot", "stay")
        logind.proc.terminate()  # (and one that has gone is asked in vain)
        logind.proc.wait()
        q.cmd("key", 1, "Escape")
        offered(q, "quit", "stay")


def test_who_may_shut_down(s):
    """Only who may quit qoo, and no agent by any way there is."""
    with with_logind("who", env={"QOO_LOCK_PASSWORD": "x"}, **CAN) as (q, logind):
        offered(q, "quit", "shut-down", "reboot", "stay")
        q.cmd("key", 1, "Escape")
        two = q.new_cursor("Alex")
        q.cmd("person", person(q, two), "admin", "off")
        share, agent = lend(q, "all")
        for who, conn in ((two, q.q), (share["cursor"], agent)):
            for typed in ("shut down", "reboot", "restart the"):
                conn.cmd("launcher", who, "open")
                conn.cmd("type", who, text=typed)
                found = q.cmd("launcher", who)["launcher"]["results"]
                assert "Shut down" not in found and "Restart the computer" not in found, (who, found)
                conn.cmd("key", who, "Escape")
            conn.cmd("key", who, "alt+shift+e")
            assert q.cmd("launcher", who)["launcher"] is None, q.cmd("launcher", who)
        # An agent on the sheet that a person has open.
        quit_rows(q)
        row = next(r for r in sheet(q)["rows"] if r["id"] == "shut-down")
        agent.cmd("move", share["cursor"], row["x"] + row["width"] // 2, row["y"] + row["height"] // 2)
        agent.cmd("button", share["cursor"], "left")
        agent.cmd("key", 1, "Return")
        # Somebody who is no admin any more by the time they press.
        no_admin(q, 1)
        q.cmd("move", 1, row["x"] + row["width"] // 2, row["y"] + row["height"] // 2)
        q.cmd("button", 1, "left")
        time.sleep(0.3)
        assert logind.asked() == [], logind.asked()
        q.alive()
        # Nor over the lock screen.
        q.cmd("lock")
        q.cmd("key", 1, "alt+shift+e")
        assert q.cmd("launcher", 1)["launcher"] is None and not q.q.cmd("launcher", 1, "open").get("launcher")


def test_no_switch_without_logind(s):
    """With no logind to ask, or one that cannot be reached, Quit is as it was."""
    s.spawn_window(1, "foot")
    assert quit_rows(s) == ["quit", "stay"], sheet(s)
    s.cmd("key", 1, "Escape")
    menu(s, 1, "open")
    s.type(1, "shut down")
    assert "Shut down" not in menu(s)["results"], menu(s)
    s.cmd("key", 1, "Escape")


test_no_switch_without_logind.env = {"QOO_TEST_POWER": "unix:path=/nowhere/bus"}


def test_gentle_power(s):
    """logind isn't asked until the last window goes. Refusal leaves an offer, not a duplicate."""
    from support import Reopening, Told
    from cases.gentle import press, status
    home = Reopening(s)
    env = {**home.env, "QOO_EXIT_GRACE_MS": "100"}
    with with_logind("waiting", env=env, **{**CAN, "PowerOff": "no"}) as (q, logind):
        app = Told(q, 1)
        app.new("Hold")
        book = home.launch(q, "notebook")
        offered(q, "quit", "shut-down", "reboot", "stay")
        click_row(q, "shut-down")
        wait_for(lambda: book not in q.windows(), "the notebook to finish")
        assert logind.asked() == []
        press(q, "Not now")
        assert logind.asked() == []
        home.offer(q, 1)
        home.back(q)
        wait_for(lambda: len(q.windows()) == 2, "the notes again")
        offered(q, "quit", "shut-down", "reboot", "stay")
        click_row(q, "shut-down")
        wait_for(lambda: len(q.windows()) == 1, "the notes to finish")
        assert logind.asked() == []
        app.do("hide", "Hold")
        wait_for(lambda: status(q)["state"] == "cancelled", "the refusal")
        assert logind.asked() == ["PowerOff plain"]
        assert not q.windows()
        home.offer(q, 1)
        q.cmd("key", 1, "Escape")
        offered(q, "quit", "shut-down", "reboot", "stay")
        click_row(q, "reboot")
        assert q.proc.wait(timeout=5) == 0 and logind.asked() == ["PowerOff plain", "Reboot plain"]
