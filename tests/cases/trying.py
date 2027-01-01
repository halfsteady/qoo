"""Try your keys and mouse, in Settings: which keys arrive, what they are for, and from which
device; and that it is nobody else's to see."""
import time

from PIL import Image

from support import (
    wait_for, sheet, sheet_row, click_row, no_admin, person, plugged, lend, screen_name, shot_image, at_desk_visit,
    Desk, Own, Told, Typist,
)
from cases.cliplink import press
from cases.handoff import (
    ALT, CTRL, ESCAPE, HELD_ALT, HELD_CTRL, HELD_SUPER, HERE, KEY_A, KEY_U, OFFERED, RETURN, SUPER, AtTheSwitch, Shower,
    arm, hands_on, hold, quiet, rests, returns, typed,
)
from cases.inputs import LOCAL, Keys, page, selected

LIST = "Not in the list of qoo’s shortcuts"
NOT_NOW = "  ·  not possible just now"
TO_THE_MAC = "Readies “Use on this Mac” in a Mac’s window"
WINDOW = "Plugged in by the window that shows this machine"
BROWSER = "From a program connected to qoo, like a browser"


def trying(s, cursor=1):
    """Open it, by the row on the page."""
    page(s, cursor)
    click_row(s, "trying", cursor)
    return told(s, cursor)


def told(s, cursor=1):
    """What it says: of each row the name, and what is under that. None: it is not open."""
    rows = {r["id"]: (r["label"], r["value"]) for r in (sheet(s, cursor) or {}).get("rows", [])}
    return {k[4:]: v for k, v in rows.items() if k.startswith("try-")} or None


def app_hears(app, *lines):
    wait_for(lambda: app.heard("struck") == list(lines), f"the app to hear {lines} and not {app.heard('struck')}")


def test_trying_keys(s):
    """Each key by the name that qoo's own shortcuts have for it, what it is for, and which
    keyboard it came from. It does nothing else, and Escape goes back."""
    keys = Keys(s)
    keys.tap("shift")
    app = Told(s, 1)
    window = app.new("notes")
    s.cmd("focus", 1, window)
    assert trying(s) == {
        "key": ("Press a key", "One, or several together"), "held": ("Nothing is held down", ""),
        "keyboard": ("Which keyboard it is", "Comes here with the first key"),
        "moved": ("Move the mouse", "To see which one it is"),
        "pressed": ("Click here", "To see which one that is")}, told(s)
    s.screenshot("first")
    keys.tap("a")
    assert selected(s) is None, selected(s)  # (Enter is one of the keys to try)
    assert told(s)["key"] == ("A", LIST) and told(s)["held"][0] == "Nothing is held down", told(s)
    assert told(s)["keyboard"] == ("Typed on Plain Keyboard", "Plugged in to this machine"), told(s)
    # One after the other, as they go down, and as they come up.
    keys.down("ctrl")
    assert told(s)["key"] == ("Ctrl", "Press a key with it") and told(s)["held"][0] == "Held down: Ctrl"
    keys.down("super", "u")
    assert told(s)["key"] == ("Super+Ctrl+U", LIST), told(s)
    assert told(s)["held"][0] == "Held down: Ctrl, Super, U", told(s)
    s.screenshot("chord")
    keys.up("u", "super")
    assert told(s)["key"][0] == "Super+Ctrl+U" and told(s)["held"][0] == "Held down: Ctrl", told(s)
    keys.up("ctrl")
    assert told(s)["held"][0] == "Nothing is held down"
    # What is one of qoo's own: the names are those of the list in Apps, and so are the keys.
    does = {
        "super+q": ("Super+Q", "Close window"), "super+space": ("Super+Space", "Search windows and apps"),
        "super+comma": ("Super+,", "Open Settings"), "super+left": ("Super+Left", "Snap to half the screen"),
        "super+tab": ("Super+Tab", "Switch windows" + NOT_NOW), "alt+tab": ("Alt+Tab", "Switch windows" + NOT_NOW),
        "super+ctrl+right": ("Super+Ctrl+Right", "Switch desktops"),
        "super+ctrl+2": ("Super+Ctrl+2", "Go to a numbered desktop"),
        "super+shift+f": ("Super+Shift+F", "Toggle full screen"), "super+p": ("Super+P", "Toggle always on top"),
        "super+equal": ("Super+=", "Zoom in or out" + NOT_NOW), "shift+a": ("Shift+A", LIST),
        "super+2": ("Super+2", "Move keyboard to another cursor" + NOT_NOW),
        "ctrl+alt+super+k": ("Ctrl+Alt+Super+K", LIST), "pagedown": ("Page Down", LIST), "caps": ("Caps Lock", LIST),
    }
    for chord, says in does.items():
        keys.tap(chord)
        assert told(s) and told(s)["key"] == says, (chord, says, told(s))
    keys.tap("caps")
    # None of it was done: the page is open, the window is as it was, and nobody has a new one.
    now = s.windows()
    assert list(now) == [window] and now[window]["tile"] == "none" and not now[window]["fullscreen"], now
    assert list(s.cursors()) == [1] and not app.heard("struck")
    # A program that presses them, and a keyboard somewhere else.
    s.cmd("key", 1, "super+q")
    assert told(s)["key"] == ("Super+Q", "Close window") and told(s)["keyboard"] == (
        "Typed on a program’s keyboard", "It told qoo to press that"), told(s)
    assert window in s.windows()
    far = Typist(s, x=100, y=800)
    far.tap("b")
    assert far.cursor == 1 and told(s)["keyboard"] == ("Typed on a program’s keyboard", BROWSER), told(s)
    # Escape, and nothing of that is left.
    keys.tap("esc")
    assert told(s) is None and selected(s) == "trying", sheet(s)
    click_row(s, "trying")
    assert told(s)["key"][0] == "Press a key" and told(s)["keyboard"][0] == "Which keyboard it is", told(s)
    # It does so with a key that is stuck, too.
    keys.down("ctrl", "k")
    keys.tap("esc")
    assert told(s) is None and sheet(s)["page"] == "input"
    keys.up("k", "ctrl")
    keys.tap("esc")
    assert sheet(s) is None
    s.alive()


test_trying_keys.env = {**LOCAL, "QOO_MOD": "super"}


def test_trying_a_macs_keys(s):
    """With a Mac's shortcuts it is the names on that keyboard, and what they are for there."""
    keys = Keys(s, "QEMU QEMU USB Keyboard", maker=0x627)
    keys.tap("shift")
    s.cmd("person", person(s, 1), "shortcuts", "mac")
    app = Told(s, 1)
    window = app.new("notes")
    s.cmd("focus", 1, window)
    trying(s)
    for chord, says in {
            "ctrl+super+u": ("Ctrl+Cmd+U", TO_THE_MAC + NOT_NOW), "super+q": ("Cmd+Q", "Close window"),
            "super+space": ("Cmd+Space", "Search windows and apps"),
            "ctrl+super+left": ("Ctrl+Cmd+Left", "Snap to half the screen"),
            "ctrl+super+up": ("Ctrl+Cmd+Up", "Maximize or restore"),
            "ctrl+right": ("Ctrl+Right", "Switch desktops"), "ctrl+alt+right": ("Ctrl+Option+Right", "Switch desktops"),
            "super+shift+4": ("Cmd+Shift+4", "Take a screenshot"), "super+c": ("Cmd+C", LIST),
            "ctrl+super+q": ("Ctrl+Cmd+Q", "Lock screen"), "alt": ("Option", "Press a key with it")}.items():
        keys.tap(chord)
        assert told(s) and told(s)["key"] == says, (chord, says, told(s))
    assert told(s)["keyboard"] == ("Typed on QEMU USB Keyboard", WINDOW), told(s)
    assert not s.cmd("locked")["locked"] and window in s.windows() and not app.heard("struck")
    s.screenshot("mac")
    # A program has the others, and nothing is said of what they would be on a Mac.
    s.cmd("key", 1, "super+q")
    assert told(s)["key"] == ("Alt+Q", "") or told(s)["key"] == ("Super+Q", ""), told(s)
    s.alive()


test_trying_a_macs_keys.env = {**LOCAL, "QOO_LOCK_PASSWORD": "pw"}


def test_trying_the_mouse(s):
    """Which one moves the pointer, and which one clicks: around a virtual machine those can be
    two. And what each is: plugged in, made by a program here, or by one at qoo's door."""
    spice = plugged(s, "qoo SPICE pointer", 1, maker=0x716f, made=True)
    tablet = plugged(s, "QEMU QEMU USB Tablet", 2, maker=0x627)
    for wire in (tablet, spice):
        wire.move(300, 300)
        assert wire.sync()
    assert list(s.cursors()) == [1], s.cursors()
    trying(s)
    now = sheet(s)
    row = next(r for r in now["rows"] if r["id"] == "try-pressed")
    at = row["x"] + 40, row["y"] + 10
    spice.move(*at)
    assert spice.sync()
    program = "Made by a program here, for the window that shows this machine"
    assert told(s)["moved"] == ("Moved by qoo SPICE pointer", program), told(s)
    assert told(s)["pressed"][0] == "Click here"
    tablet.button(1), tablet.button(0)
    assert tablet.sync()
    assert told(s)["moved"][0] == "Moved by qoo SPICE pointer", told(s)
    assert told(s)["pressed"] == ("Left button of QEMU USB Tablet", WINDOW), told(s)
    s.screenshot("two")
    spice.button(1, 1), spice.button(0, 1)
    assert spice.sync() and told(s)["pressed"] == ("Right button of qoo SPICE pointer", program), told(s)
    spice.button(1, 7), spice.button(0, 7)
    assert spice.sync() and told(s)["pressed"][0] == "Button 8 of qoo SPICE pointer", told(s)
    # The same button of another one.
    tablet.button(1, 7), tablet.button(0, 7)
    assert tablet.sync() and told(s)["pressed"][0] == "Button 8 of QEMU USB Tablet", told(s)
    # Somebody else has one as well: that is not what this is about.
    far = Typist(s, *at)
    far.button(1, 1), far.button(0, 1)
    assert far.sync() and far.cursor == 2 and told(s)["moved"][0] == "Moved by qoo SPICE pointer", told(s)
    assert told(s)["pressed"][0] == "Button 8 of QEMU USB Tablet", told(s)
    # It is unplugged, and what it was called stays to be read.
    tablet.line.close()
    time.sleep(0.3)
    assert told(s)["pressed"][0] == "Button 8 of QEMU USB Tablet", told(s)
    # The mouse goes on doing what it does: a click on the way back leads there.
    back = next(r for r in sheet(s)["rows"] if r["id"] == "input-back")
    spice.move(back["x"] + 30, back["y"] + 12)
    spice.button(1), spice.button(0)
    assert spice.sync() and told(s) is None and selected(s) == "trying", sheet(s)
    spice.line.close()
    s.alive()


test_trying_the_mouse.env = LOCAL


def test_where_a_device_is_from(s):
    """Each way in has words of its own."""
    trying(s)
    for port, (words, how) in enumerate({
            "Plugged in to this machine": {}, "Connected to this machine by Bluetooth": {"bus": 5},
            "Part of this machine": {"bus": 0x11}, "Made by a program on this machine": {"made": True}}.items()):
        keys = plugged(s, f"Keyboard {port}", port + 1, keys=True, **how)
        keys.key(30, 1), keys.key(30, 0)
        assert keys.sync() and told(s)["keyboard"] == (f"Typed on Keyboard {port}", words), (words, told(s))
    # (Those of Bluetooth come by way of a program as well, and nobody would say that it made them.)
    keys = plugged(s, "Keyboard 9", 9, keys=True, bus=5, made=True)
    keys.key(30, 1), keys.key(30, 0)
    assert keys.sync() and told(s)["keyboard"][1] == "Connected to this machine by Bluetooth", told(s)
    s.alive()


test_where_a_device_is_from.env = LOCAL


def test_trying_is_for_ones_own_eyes(s):
    """It is about the hands of whoever opened it. Nobody else's page has it, no picture for
    another has it, and nobody with a cursor on loan can look at what somebody types."""
    keys, robin = Typist(s, 100, 800), Typist(s, 1500, 800)
    other = robin.cursor
    assert (keys.cursor, other) == (1, 2)
    trying(s)
    keys.tap("super+ctrl+x")
    mine = told(s)
    # Somebody else's keys are for them, and what is on this page stays as it was.
    app = Told(s, other)
    window = app.new("robins")
    s.cmd("focus", other, window)
    app.do("keys", "-")
    robin.tap("k")
    app_hears(app, "struck robins 37 down 0", "struck robins 37 up 0")
    assert told(s) == mine, told(s)
    # They have it open as well: each has their own.
    trying(s, other)
    assert told(s, other)["key"][0] == "Press a key", told(s, other)
    robin.tap("j")
    keys.tap("h")
    assert told(s, other)["key"][0] == "J" and told(s)["key"][0] == "H", (told(s), told(s, other))
    s.cmd("launcher", other, "close")
    keys.tap("g")
    assert told(s)["key"][0] == "G" and sheet(s, other) is None
    app.listen()
    robin.tap("k")
    app_hears(app, "struck robins 37 down 0", "struck robins 37 up 0")

    # Another admin may look at Settings, and has a grey patch where this is.
    s.cmd("person", person(s, other), "admin", "on")
    now = sheet(s)
    patch = (now["x"] + 20, now["y"] + 60, now["x"] + now["width"] - 20, now["y"] + now["height"] - 20)

    def colours(path):
        with Image.open(path) as picture:
            return len(picture.convert("RGB").crop(patch).getcolors(1 << 20))
    theirs = lambda cursor: colours(s.cmd("screenshot", cursor, "whole")["path"])
    assert theirs(other) == 1 and theirs(1) > 20, (theirs(other), theirs(1))
    assert colours(s.screenshot("mine")) > 20
    # So has an agent, which cannot open one either, nor ask for this one.
    share, agent = lend(s, "windows=all", "Helper")
    cursor = share["cursor"]
    seen = shot_image(agent.cmd("shot", "screen", screen_name(s))).crop(patch)
    assert len(seen.getcolors(1 << 20)) == 1
    keys.tap("esc")
    assert theirs(other) > 20  # (the rest of Settings is an admin's to see, as it was)
    assert not agent.raw(f"sheet {cursor} settings input")["ok"]
    assert not agent.raw("launcher 1")["ok"]
    s.cmd("sheet", cursor, "settings", "input")
    assert told(s, cursor) is None and "trying" not in str(sheet(s, cursor))

    # Lent to a program while it is open: it does not go along.
    trying(s)
    keys.tap("f")
    share, agent = lend(s, "helper", how=1)
    assert sheet(s) is None
    s.cmd("sheet", 1, "settings", "input")
    assert sheet(s) is None
    s.cmd("unshare", share["id"])
    s.alive()


test_trying_is_for_ones_own_eyes.env = LOCAL


def test_trying_is_not_for_programs(s):
    """The control socket says that the page is open, and of no key what it was."""
    trying(s)
    far = Typist(s, 100, 800)
    far.tap("ctrl+alt+u")
    now = sheet(s)
    rows = [r for r in now["rows"] if r["id"].startswith("try-")]
    assert len(rows) == 5 and all(r["label"] == r["value"] == "" for r in rows), rows
    for word in ("Ctrl", "Typed on", "Moved by"):
        assert word not in str(now), now
    s.screenshot("seen")  # (the page itself has it)
    s.alive()


test_trying_is_not_for_programs.env = {"QOO_TEST_LOCAL_INPUT": None}


def test_trying_keeps_out_of_the_way(s):
    """Before, after and for everybody else an app has its keys as ever, also those that are down
    when it opens or closes. And it is over when the page is left, in whatever way."""
    keys = Keys(s)
    keys.tap("shift")
    app = Told(s, 1)
    window = app.new("notes")
    s.cmd("focus", 1, window)
    app.do("keys", "-")
    keys.tap("a")
    app_hears(app, "struck notes 30 down 0", "struck notes 30 up 0")
    trying(s)
    app.listen()
    keys.tap("ctrl+c")
    keys.down("k")
    s.cmd("launcher", 1, "close")
    keys.up("k")
    keys.tap("b")
    app_hears(app, "struck notes 48 down 0", "struck notes 48 up 0")  # (and no K that only comes up)
    for way in (lambda: s.cmd("sheet", 1, "settings", "general"), lambda: click_page(s, "windows"),
                lambda: no_longer_theirs(s)):
        trying(s)
        keys.tap("d")
        assert told(s)["key"][0] == "D"
        way()
        assert told(s) is None, sheet(s)
        keys.tap("esc")
        assert sheet(s) is None, sheet(s)  # (the keys are for Settings again)
    app.listen()
    keys.tap("alt+b")
    # (The Escape that closed Settings is down yet as the app has its keys again.)
    wait_for(lambda: [l.split()[2:4] for l in app.heard("struck") if l.split()[2] != "1"] == [
        ["56", "down"], ["48", "down"], ["48", "up"], ["56", "up"]], "the app to hear Alt+B")
    s.alive()


def click_page(s, name):
    tab = next(p for p in sheet(s)["pages"] if p["id"] == name)
    s.cmd("click", 1, tab["x"] + tab["width"] // 2, tab["y"] + tab["height"] // 2)


def no_longer_theirs(s):
    no_admin(s, 1)
    wait_for(lambda: told(s) is None, "the page to go")


test_trying_keeps_out_of_the_way.env = LOCAL


def test_trying_and_text_fields(s):
    """A field that somebody was in has none of it: not what is typed here, nor what edits, copies and pastes there, nor
    a paste that is still on its way, nor a key that is held since before. And then it has its keys again."""
    me = Typist(s, 100, 800)
    assert me.cursor == 1
    clip = lambda cursor=1: s.cmd("clip", cursor).get("text")
    field = lambda: sheet_row(s, "try")
    page(s)
    click_row(s, "try")
    for chord in "a", "b", "left", "ctrl+a", "ctrl+c":
        me.tap(chord)
    assert (field()["value"], field()["caret"], field()["anchor"]) == ("ab", 2, 0), field()
    assert clip() == "ab"
    click_row(s, "trying")
    assert told(s)["key"][0] == "Press a key" and "caret" not in str(sheet(s)), sheet(s)
    for chord, name in {"ctrl+a": "Ctrl+A", "ctrl+x": "Ctrl+X", "ctrl+v": "Ctrl+V", "super+v": "Super+V", "c": "C",
                        "backspace": "Backspace", "left": "Left", "shift+home": "Shift+Home", "delete": "Delete",
                        "ctrl+u": "Ctrl+U", "down": "Down", "tab": "Tab", "enter": "Enter"}.items():
        me.tap(chord)
        assert told(s) and told(s)["key"][0] == name, (chord, told(s))
        assert sheet(s)["selected"] == -1 and "caret" not in str(sheet(s)), (chord, sheet(s))
    s.type(1, "q")  # (what a program types is no different)
    assert told(s)["key"][0] == "Q" and clip() == "ab", told(s)
    me.tap("enter")
    # Somebody else searches meanwhile.
    far = Typist(s, 1500, 800)
    s.cmd("launcher", far.cursor, "open")
    for chord in "r", "e", "d", "ctrl+a", "ctrl+c", "left", "x":
        far.tap(chord)
    there = sheet(s, far.cursor)
    assert (there["query"], there["caret"]) == ("xred", 1) and clip(far.cursor) == "red", there
    assert told(s)["key"][0] == "Enter" and clip() == "ab", told(s)
    s.cmd("launcher", far.cursor, "close")
    # Back there the keys are for that again; and so they are in Apps.
    me.tap("esc")
    assert told(s) is None and selected(s) == "trying", sheet(s)
    click_row(s, "try")
    for chord in "ctrl+a", "c", "d", "ctrl+a", "ctrl+x", "ctrl+v":
        me.tap(chord)
    wait_for(lambda: field()["value"] == "cd", "the paste")
    assert clip() == "cd"
    me.tap("esc")
    s.cmd("launcher", 1, "open")
    for chord in "l", "k", "left", "o":
        me.tap(chord)
    assert sheet(s)["query"] == "lok", sheet(s)
    # A key that is down as this opens: it would go on, and Left would lead back.
    for name in "left", "backspace":
        page(s)
        click_row(s, "try")
        me.tap("a")
        me.down(name)
        click_row(s, "trying")
        assert told(s)["key"][0] == "Press a key" and told(s)["held"][0] == f"Held down: {name.capitalize()}", told(s)
        time.sleep(0.8)
        assert told(s) and told(s)["key"][0] == "Press a key", (name, sheet(s))
        me.up(name)
        assert told(s)["held"][0] == "Nothing is held down", told(s)
    # What is to be pasted comes once this is open.
    s.cmd("launcher", 1, "close")
    writer = Told(s, 1)
    window = writer.new("from")
    writer.do("slowly", "from")
    s.cmd("focus", 1, window)
    me.tap("b")
    writer.do("copy", "from", "caf")
    page(s)
    click_row(s, "try")
    writer.listen()
    me.tap("ctrl+v")
    wait_for(lambda: writer.heard("sending"), "the first part of the paste")
    click_row(s, "trying")
    writer.do("rest", "from", "é")
    time.sleep(0.3)
    assert told(s)["key"][0] == "Press a key" and "caf" not in str(sheet(s)), sheet(s)
    me.tap("esc")
    assert selected(s) == "trying" and field()["value"] == "", sheet(s)
    s.alive()


test_trying_and_text_fields.env = LOCAL


def test_trying_ends_with_the_lock(s):
    """A password is not for it, whatever a program opens meanwhile."""
    keys = Keys(s)
    keys.tap("shift")
    trying(s)
    keys.tap("x")
    s.cmd("lock")
    assert told(s) is None, told(s)
    s.q.cmd("sheet", 1, "settings", "input")
    row = next((r for r in (sheet(s) or {}).get("rows", []) if r["id"] == "trying"), None)
    if row:
        s.q.cmd("click", 1, row["x"] + 30, row["y"] + 12)
    assert told(s) is None, told(s)
    for name in ("p", "w", "enter"):
        keys.tap(name)
        assert told(s) is None, told(s)
    wait_for(lambda: not s.cmd("locked")["locked"], "it to open")
    s.alive()


test_trying_ends_with_the_lock.env = {**LOCAL, "QOO_LOCK_PASSWORD": "pw"}


def test_trying_in_a_home(s):
    """Somebody at the monitor is in a home that is shown there: their keys and their mouse are for
    what is open in that, and so they are for this."""
    alex, desk = Own(s, "Alex", home=True), Desk(s)
    keys, mouse = Keys(s), plugged(s, "Plain Mouse", 2)
    mouse.move(800, 860), keys.tap("shift")
    assert mouse.sync() and list(s.cursors())[0] == 1
    at_desk_visit(s, desk, alex.who)
    inside = desk.visit()["id"]
    assert inside != 1
    page(s, inside)
    click_row(s, "trying", inside)
    keys.tap("alt+q")
    mouse.move(800, 870)
    assert mouse.sync()
    now = told(s, inside)
    assert now["key"] == ("Alt+Q", "Close window" + NOT_NOW) and \
        now["keyboard"] == ("Typed on Plain Keyboard", "Plugged in to this machine") and \
        now["moved"] == ("Moved by Plain Mouse", "Plugged in to this machine"), now
    assert told(s) is None
    s.screenshot("home")
    keys.tap("esc")
    assert told(s, inside) is None
    s.alive()


test_trying_in_a_home.env = LOCAL


def test_trying_from_afar(s):
    """Somebody on a screen of their own, and no admin: theirs is there as well, on a phone too,
    with names that are long."""
    alex = Own(s, "Alex", "390x780@2", touch=True)
    typist = Typist(s, own=alex, x=200, y=300)
    rows = page(s, alex.cursor)
    assert set(rows) == {"trying", "mine-add"}, list(rows)
    assert trying(s, alex.cursor)["key"][0] == "Press a key"
    alex.picture().save(s.screenshot("first"))
    typist.tap("alt+q")
    typist.move(200, 560, 390, 780), typist.button(1), typist.button(0)
    assert typist.sync()
    now = told(s, alex.cursor)
    assert now["key"] == ("Alt+Q", "Close window" + NOT_NOW), now
    assert now["keyboard"] == ("Typed on a program’s keyboard", BROWSER) and \
        now["pressed"] == ("Left button of a program’s mouse", BROWSER), now
    assert all(r["visible"] for r in sheet(s, alex.cursor)["rows"]), sheet(s, alex.cursor)
    alex.picture().save(s.screenshot("phone"))
    typist.tap("esc")
    assert told(s, alex.cursor) is None and selected(s, alex.cursor) == "trying"
    s.cmd("launcher", alex.cursor, "close")

    # The main screen, as small as a phone.
    long = Keys(s, "Extraordinarily Long Wireless Receiver Consumer Control 2")
    mouse = plugged(s, "Extraordinarily Long Wireless Receiver Mouse Number 2", 3, made=True)
    mouse.move(200, 400), long.tap("shift")
    assert mouse.sync()
    cursor, = {d["cursor"] for d in s.cmd("devices")["devices"] if d["called"].startswith("Extra")}
    for size in ("390x750", "1600x900"):
        s.cmd("output", screen_name(s), "mode", size)
        trying(s, cursor)
        long.tap("ctrl+alt+super+shift+pagedown")
        row = next(r for r in sheet(s, cursor)["rows"] if r["id"] == "try-pressed")
        mouse.move(row["x"] + 90, row["y"] + 15, *map(int, size.split("x")))
        mouse.button(1), mouse.button(0)
        assert mouse.sync()
        now = told(s, cursor)
        assert now["key"][0] == "Ctrl+Alt+Super+Shift+Page Down", now
        assert now["keyboard"][0].endswith("Consumer Control 2") and \
            now["moved"][0].endswith("Mouse Number 2") and now["pressed"][0].startswith("Left button of Extra"), now
        s.screenshot(size)
        assert all(r["visible"] for r in sheet(s, cursor)["rows"]), sheet(s, cursor)
        long.tap("alt+u")  # (of what there is to say about a key, this takes the most room)
        assert told(s, cursor)["key"] == ("Alt+U", TO_THE_MAC + NOT_NOW), told(s, cursor)
        s.screenshot(f"{size}-mac")
        s.cmd("launcher", cursor, "close")
    s.alive()


test_trying_from_afar.env = LOCAL


def test_trying_the_key_for_the_mac(s):
    """Here, the key that has a Mac's window wait for Return only says that it does, and no Return is for that window:
    also if this opens, or goes, between the two."""
    tablet, keys = hands_on(s)
    app = Shower(s)
    film = app.film()
    s.cmd("place", film, 300, 200)
    app.do("keys", "-")
    returns(s, app, keys, film)
    nothing = ("Nothing is held down", "")

    def leave():
        press(keys, ESCAPE)
        press(keys, ESCAPE)
        assert sheet(s) is None, sheet(s)

    def unheard():
        """Neither the Mac nor the app has any of it."""
        quiet(app)
        keys = {line.split()[2] for line in app.heard("struck")}
        assert not keys & {str(RETURN), str(KEY_U)}, app.heard("struck")

    def ordinary():
        """The next Return is the app's."""
        rests(s, app, film)
        app.listen()
        press(keys, RETURN)
        wait_for(lambda: len(typed(app)) == 2, "an ordinary Return")
        quiet(app)
    # It is pressed here: with that window behind this, it would do something there.
    s.cmd("focus", 1, film)
    trying(s)
    app.listen()
    arm(keys)
    assert told(s)["key"] == ("Alt+U", TO_THE_MAC), told(s)
    press(keys, RETURN)
    assert told(s)["key"][0] == "Enter" and told(s)["held"] == nothing, told(s)
    arm(keys)
    leave()
    unheard()
    ordinary()
    # It was pressed before this opens.
    for down in False, True:
        rests(s, app, film)
        arm(keys)
        app.listen()
        if down:
            keys.key(RETURN, 1)
            assert keys.sync()
        trying(s)
        assert told(s)["key"][0] == "Press a key", told(s)
        if down:
            assert told(s)["held"] == ("Held down: Enter", ""), told(s)
            keys.key(RETURN, 0)
            assert keys.sync() and told(s)["held"] == nothing, told(s)
            assert told(s)["key"][0] == "Press a key", told(s)
        else:
            press(keys, RETURN)
            assert told(s)["key"][0] == "Enter", told(s)
        leave()
        unheard()
        ordinary()
    # It was pressed in here, or a Return was, and is down yet once this has gone: that is nothing pressed there.
    for down in KEY_U, RETURN:
        trying(s)
        if down == KEY_U:
            keys.key(ALT, 1)
            hold(keys, HELD_ALT)
        keys.key(down, 1)
        assert keys.sync()
        s.cmd("sheet", 1, "close")
        rests(s, app, film)
        app.listen()
        if down == RETURN:
            arm(keys)
        keys.key(down, 0)
        if down == KEY_U:
            keys.key(ALT, 0)
            hold(keys, 0)
        assert keys.sync()
        quiet(app)
        assert not typed(app), app.heard("struck")
        if down == KEY_U:
            ordinary()
    returns(s, app, keys, film)
    # With a Mac's shortcuts it is on Ctrl+Cmd+U.
    s.cmd("person", person(s, 1), "shortcuts", "mac")
    trying(s)
    for key in CTRL, SUPER:
        keys.key(key, 1)
    hold(keys, HELD_CTRL | HELD_SUPER)
    press(keys, KEY_U)
    assert told(s)["key"] == ("Ctrl+Cmd+U", TO_THE_MAC), told(s)
    assert told(s)["keyboard"] == ("Typed on QEMU USB Keyboard", WINDOW), told(s)
    s.screenshot("mac")
    for key in SUPER, CTRL:
        keys.key(key, 0)
    hold(keys, 0)
    leave()
    s.cmd("person", person(s, 1), "shortcuts", "qoo")
    # There is nothing to press on that window, or they are at another.
    app.do("state", "film", 0)
    trying(s)
    arm(keys)
    assert told(s)["key"] == ("Alt+U", TO_THE_MAC + NOT_NOW), told(s)
    leave()
    app.do("state", "film", OFFERED)
    returns(s, app, keys, film)
    s.alive()


test_trying_the_key_for_the_mac.env = HERE


def test_trying_is_no_hand_at_the_mac(s):
    """A key that a program presses in here is one that it pressed in Settings, and so is a click: what takes a hand at
    the Mac for all of it is not to be had any more."""
    at = AtTheSwitch(s)

    def point(x, y):
        at.tablet.move(x, y)
        at.hand_clicks()

    def to(name):
        tab = next(p for p in sheet(s)["pages"] if p["id"] == name)
        point(tab["x"] + 20, tab["y"] + 10)
        assert sheet(s)["page"] == name, sheet(s)

    def tries():
        to("input")
        row = next(r for r in sheet(s)["rows"] if r["id"] == "trying")
        point(row["x"] + 30, row["y"] + 12)
        press(at.keys, KEY_A)
        assert told(s)["key"][0] == "A", told(s)

    def goes_on():
        if told(s):
            press(at.keys, ESCAPE)
        assert told(s) is None and selected(s) == "trying", sheet(s)
        to("general")
        at.hand_goes()
        at.hand_returns()

    at.by_hand()
    tries()
    goes_on()
    at.yes("the keyboard to do it, after that page as well")
    for does in (lambda: s.cmd("key", 1, "b"), lambda: s.cmd("key", 1, "Escape"), lambda: s.cmd("button", 1, "left")):
        at.no(at.by_hand, tries, does, goes_on)
    s.alive()


test_trying_is_no_hand_at_the_mac.env = HERE
