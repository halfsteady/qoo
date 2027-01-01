"""Editing Apps searches, shortcuts and commands."""
from support import Told, Typist, lend, sheet, wait_for


def test_field_in_apps(s):
    s.cmd("launcher", 1, "open")
    s.type(1, "echo two words")
    for key in ("ctrl+Left", "ctrl+shift+Left"):
        s.cmd("key", 1, key)
    assert search(s) == ("echo two words", 5, 9)
    s.type(1, "three ")
    assert sheet(s)["runs"] and search(s) == ("echo three words", 11, 11)
    s.cmd("key", 1, "ctrl+Delete")
    assert search(s) == ("echo three ", 11, 11)
    s.cmd("key", 1, "ctrl+u")
    box = sheet(s)
    s.cmd("click", 1, box["x"] + box["width"] - 45, box["y"] + 26)
    s.type(1, "look")
    s.cmd("key", 1, "Left")
    s.cmd("key", 1, "BackSpace")
    s.type(1, "c")
    assert search(s) == ("lock", 3, 3)
    assert "Lock screen" in [row["action"] for row in sheet(s)["shortcuts"]]


def test_field_clicks(s):
    s.cmd("launcher", 1, "open")
    s.type(1, "hello world")
    box = sheet(s)
    x, y = box["x"] + 30, box["y"]
    s.cmd("click", 1, x, y + 3)
    assert 0 < search(s)[1] < 5, search(s)
    s.cmd("click", 1, x, y + 3)
    assert search(s) == ("hello world", 5, 0), search(s)
    s.cmd("click", 1, x + 100, y + 49)
    assert search(s) == ("hello world", 11, 11), search(s)


def test_field_whole_letters(s):
    s.cmd("launcher", 1, "open")
    for letter in ("e\u0301", "👩‍💻", "🇨🇦", "שׁ"):
        s.type(1, "a" + letter + "b")
        s.cmd("key", 1, "Left")
        s.cmd("key", 1, "shift+Left")
        assert search(s) == ("a" + letter + "b", 1, 1 + len(letter.encode())), search(s)
        s.cmd("key", 1, "Delete")
        assert search(s) == ("ab", 1, 1)
        s.cmd("key", 1, "ctrl+u")
    s.cmd("clip", 1, "set", text="m" * 253 + "e\u0301")
    s.cmd("key", 1, "ctrl+v")
    wait_for(lambda: search(s)[0], "the long line")
    assert search(s) == ("m" * 253, 253, 253)
    s.cmd("key", 1, "Home")
    box = sheet(s)
    x, y = box["x"] + 18, box["y"] + 26
    s.cmd("drag", 1, x, y, x + 80, y)
    _, caret, anchor = search(s)
    assert anchor == 0 and 2 < caret < 10, (anchor, caret)
    s.cmd("key", 1, "End")
    s.cmd("click", 1, x + 15, y)
    assert 193 < search(s)[1] < 253, search(s)


def test_field_mac(s):
    me = Typist(s)
    s.cmd("launcher", me.cursor, "open")
    s.type(me.cursor, "first last")
    me.tap("super+left")
    me.tap("alt+shift+right")
    assert search(s, me.cursor) == ("first last", 5, 0)
    me.tap("super+x")
    me.tap("super+right")
    me.tap("super+v")
    wait_for(lambda: search(s, me.cursor) == (" lastfirst", 10, 10), "Command-V")


test_field_mac.env = {"QOO_SHORTCUTS": "mac"}


def test_field_on_a_lent_cursor(s):
    loan, agent = lend(s, "windows=own", "Robin")
    c = loan["cursor"]
    s.cmd("clip", c, "set", text="outside")
    assert not agent.cmd("clip", c)["ok"]
    assert agent.cmd("launcher", c, "open")["ok"]
    assert agent.cmd("key", c, "ctrl+v")["ok"]
    assert agent.cmd("launcher", c)["launcher"]["query"] == ""
    assert agent.cmd("clip", c, "set", text="mine")["ok"]
    assert agent.cmd("key", c, "ctrl+v")["ok"]
    wait_for(lambda: search(s, c) == ("mine", 4, 4), "the agent's own text")
    assert agent.cmd("key", c, "ctrl+shift+Left")["ok"]
    assert agent.cmd("key", c, "ctrl+x")["ok"]
    assert agent.cmd("clip", c)["text"] == "mine"


def search(s, cursor=1):
    box = sheet(s, cursor)
    return box["query"], box["caret"], box["anchor"]


def open_search(s):
    s.cmd("launcher", 1, "open")
    s.type(1, "axb")
    s.cmd("key", 1, "Left")
    s.cmd("key", 1, "shift+Left")
    assert search(s) == ("axb", 1, 2)


def slow_paste(s):
    writer = Told(s, 1)
    window = writer.new("from")
    writer.do("slowly", "from")
    s.cmd("focus", 1, window)
    s.cmd("key", 1, "a")  # Ctrl+C would start a separate read to keep the copy.
    writer.do("copy", "from", "caf")
    open_search(s)
    writer.listen()
    s.cmd("key", 1, "ctrl+v")
    wait_for(lambda: writer.heard("sending"), "the first part of the paste")
    assert search(s) == ("axb", 1, 2)
    return writer


def test_field_paste_while_another_cursor_edits(s):
    """The other cursor can copy, cut and paste before the first paste finishes."""
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1250, 650)
    s.cmd("move", 1, 350, 300)
    writer = slow_paste(s)

    s.cmd("launcher", two, "open")
    s.type(two, "red")
    s.cmd("key", two, "shift+Left")
    s.cmd("key", two, "ctrl+c")
    assert s.cmd("clip", two)["text"] == "d"
    assert search(s, two) == ("red", 2, 3)
    s.cmd("key", two, "ctrl+a")
    s.cmd("key", two, "ctrl+x")
    assert s.cmd("clip", two)["text"] == "red"
    assert search(s, two) == ("", 0, 0)
    s.cmd("key", two, "ctrl+v")
    wait_for(lambda: search(s, two) == ("red", 3, 3), "Alex's paste")
    assert search(s) == ("axb", 1, 2)

    writer.do("rest", "from", "é")
    end = len("acafé".encode())
    wait_for(lambda: search(s) == ("acaféb", end, end), "the whole paste in place of x")
    assert search(s, two) == ("red", 3, 3)
    s.alive()


def test_field_paste_after_reopening_apps(s):
    """Even the same selection in the same query belongs to a new search."""
    writer = slow_paste(s)
    s.cmd("key", 1, "Escape")
    assert sheet(s) is None
    open_search(s)
    writer.do("rest", "from", "é")
    assert search(s) == ("axb", 1, 2)
    s.alive()


def test_field_paste_after_typing(s):
    writer = slow_paste(s)
    s.type(1, "Z")
    writer.do("rest", "from", "é")
    assert search(s) == ("aZb", 2, 2)
    s.alive()
