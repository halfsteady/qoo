"""Single-line editing in Settings, prompts and searches."""
from contextlib import closing
from pathlib import Path

from support import (
    Own, Session, Typist, click_row, desktop_names, ids, level, middle, person, screen_name, sheet, sheet_row, tap, where, wait_for,
)


def test_field_settings(s):
    """Click into the command, drag back to that spot and replace just the selected suffix."""
    command = "foot -T " + "m" * 20
    s.cmd("set", "terminal", text=command)
    s.cmd("sheet", 1, "settings", "general")
    click_row(s, "terminal")
    row = sheet_row(s, "terminal")
    at = row["caret"]
    assert 0 < at == row["anchor"] < len(command), row

    x, y = middle(row)
    s.cmd("move", 1, row["x"] + row["width"] - 30, y)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "up")
    row = sheet_row(s, "terminal")
    assert (row["caret"], row["anchor"]) == (at, len(command)), row
    s.type(1, "ail")
    changed = command[:at] + "ail"
    assert sheet_row(s, "terminal")["value"] == changed
    assert s.cmd("settings")["settings"]["terminal"] == command
    s.cmd("key", 1, "Tab")
    assert s.cmd("settings")["settings"]["terminal"] == changed
    now = sheet(s)
    assert now["selected"] >= 0 and now["rows"][now["selected"]]["id"] != "terminal"


def test_field_install(s):
    """Right moves through the address before it can reach Remove."""
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "install-2")
    for key in ("End", "Left", "Left", "Right", "Delete"):
        s.cmd("key", 1, key)
    row = sheet_row(s, "install-2")
    assert not row["tail"]["at"] and row["value"] == "https://studio.exampl", row
    s.type(1, "e\n")
    assert s.cmd("settings")["settings"]["install.2"] == "Studio|https://studio.example||"
    s.cmd("key", 1, "Right")
    assert sheet_row(s, "install-2")["tail"]["at"]
    s.cmd("key", 1, "Return")
    assert s.cmd("settings")["settings"]["installs"] == "1"


test_field_install.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.examplx||\n")


def test_field_rename(s):
    """Select one multibyte character in a prefilled prompt and keep the text on both sides."""
    out = screen_name(s)
    s.cmd("desktop-name", out, 2, text="Cafés")
    s.cmd("sheet", 1, "desktop", out, 2)
    click_row(s, "rename")
    s.cmd("key", 1, "Left")
    s.cmd("key", 1, "shift+Left")
    row = sheet_row(s, "text")
    assert (row["caret"], row["anchor"]) == (3, 5), row
    s.type(1, "e\n")
    assert desktop_names(s)[1] == "Cafes" and not sheet(s)


def test_field_homes(s):
    """Editing a search with no matches brings back a destination that Enter can visit."""
    kim = Own(s, "Kim", "390x844", home=True)
    teams = [person(s, f"Team {i:02d}") for i in range(1, 11)]
    for who in teams:
        level(s, kim.cursor, "desktop", f"home:{who}", 1, "see")
    tap(kim, "desktops", 1)
    click_row(s, "homes", kim.cursor)
    s.type(kim.cursor, "team 9")
    assert ids(s, kim) == ["find"]
    kim.cmd("key", "Left")
    s.type(kim.cursor, "0")
    row = sheet_row(s, "find", kim.cursor)
    assert (row["value"], row["caret"], row["anchor"]) == ("team 09", 6, 6), row
    assert ids(s, kim) == ["find", f"home-of-{teams[8]}"]
    kim.cmd("key", "Return")
    assert where(s, kim) == (teams[8], 1)


test_field_homes.settings = "".join(f"person.{i}=Team {i:02d}|all|#336699\n" for i in range(1, 11))


def test_field_layout(s):
    """Rebuilding the layout list between Delete and typing preserves the insertion point."""
    s.cmd("sheet", 1, "settings", "input")
    click_row(s, "layout-add")
    s.type(1, "gxee")
    for key in ("Home", "Right", "Delete"):
        s.cmd("key", 1, key)
    row = sheet_row(s, "find")
    assert (row["value"], row["caret"], row["anchor"]) == ("gee", 1, 1), row
    s.type(1, "r")
    assert sheet_row(s, "find")["value"] == "gree"
    s.cmd("key", 1, "Return")
    assert sheet_row(s, "layout-2")["label"] == "Greek"


def test_field_paste_one_line_in_settings(s):
    """A pasted newline or tab neither commits the command nor leaves the field."""
    s.cmd("sheet", 1, "settings", "general")
    click_row(s, "terminal")
    before = s.cmd("settings")["settings"].get("terminal")
    s.type(1, "old")
    s.cmd("key", 1, "ctrl+a")
    s.cmd("clip", 1, "set", text="\n\nfoot\n-T\tcafé\u2028\n")
    s.cmd("key", 1, "ctrl+v")
    command = "foot -T café"
    wait_for(lambda: sheet_row(s, "terminal")["value"] == command, "a single line")
    assert s.cmd("settings")["settings"].get("terminal") == before
    s.cmd("key", 1, "Return")
    assert s.cmd("settings")["settings"]["terminal"] == command
    s.alive()


def test_field_try_layout(s):
    me = Typist(s, layout="gr")
    c = me.cursor
    s.cmd("sheet", c, "settings", "input")
    click_row(s, "try", c)
    me.tap("a")
    me.tap("shift+a")
    assert sheet_row(s, "try", c)["value"] == "αΑ"
    me.tap("left")
    s.cmd("clip", c, "set", text="β")
    me.tap("ctrl+v")
    wait_for(lambda: sheet_row(s, "try", c)["value"] == "αβΑ", "pasting with the Greek layout")


def test_field_bad_values(s):
    """A setting with invalid bytes gets a readable draft. Moving the caret saves nothing."""
    path = Path(s.dir) / "broken.settings"
    raw = b"terminal=foot \xff-T Caf\xc3\xa9\xe2\x82\ndesktops.HEADLESS-1=A\xffB|Other||\n"
    path.write_bytes(raw)
    with closing(Session("field_bad", env={"QOO_SETTINGS": str(path)})) as q:
        for page, name, value in (("general", "terminal", "foot -T Café"),
                                  ("desktops", "desk-HEADLESS-1-1", "AB")):
            q.cmd("sheet", 1, "settings", page)
            click_row(q, name)
            q.cmd("key", 1, "Home")
            q.cmd("key", 1, "Right")
            row = sheet_row(q, name)
            assert (row["value"], row["caret"]) == (value, 1), row
            q.cmd("key", 1, "End")
            assert sheet_row(q, name)["caret"] == len(value.encode())
            q.cmd("key", 1, "Tab")
            q.cmd("key", 1, "Escape")
            q.alive()
    assert path.read_bytes() == raw
