"""Cursors, focus, keyboard input and pointer routing."""
import json
import os
import signal
import struct
import subprocess
import sys
import threading
import time

from support import (
    qooctl, wait_for, Vnc, read, expect_file, near, Wire, Typist, overview, settled, middle, look, lend, Told,
    refused, Own, wait_for_home_size, watched,
)


def test_starts(s):
    """The compositor starts with exactly one cursor and no windows."""
    cursors = s.cursors()
    assert list(cursors) == [1], cursors
    assert s.windows() == {}


def test_two_cursors_two_focuses(s):
    """The headline: two cursors type into two terminals, interleaved, and
    neither one's keystrokes ever land in the other's window."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("agent")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 1150, 520)
    win_a = s.terminal(1, a)
    win_b = s.terminal(two, b)

    # Each new window took the focus of the cursor that launched it, only.
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] == win_b["id"]
    assert s.windows()[win_a["id"]]["focused_by"] == [1]
    assert s.windows()[win_b["id"]]["focused_by"] == [two]
    time.sleep(0.5)  # let the shells start

    # Interleave the typing character by character.
    text_a, text_b = "the quick brown fox", "JUMPS OVER 42 lazy dogs!"
    for i in range(max(len(text_a), len(text_b))):
        if i < len(text_a):
            s.type(1, text_a[i])
        if i < len(text_b):
            s.type(two, text_b[i])
    s.type(1, "\n")
    s.type(two, "\n")
    expect_file(a, text_a + "\n")
    expect_file(b, text_b + "\n")
    s.screenshot("typing")
    s.alive()


def test_click_does_not_steal_focus(s):
    """One cursor clicking around (on the desktop, on other windows) must not
    move any other cursor's focus."""
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 350, 250)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 300)
    win_b = s.terminal(two, b)
    s.cmd("move", two, 1000, 700)
    win_c = s.terminal(two, c)
    time.sleep(0.5)
    assert s.cursors()[two]["focus"] == win_c["id"]

    s.type(1, "one")
    # Cursor 2 clicks the empty desktop, then window B, then window C.
    s.cmd("move", two, 20, 880)
    s.cmd("button", two, "left")
    assert s.cursors()[1]["focus"] == win_a["id"]
    s.type(1, " two")
    s.click_window(two, win_b["id"])
    assert s.cursors()[two]["focus"] == win_b["id"]
    assert s.cursors()[1]["focus"] == win_a["id"]
    s.type(two, "bee\n")
    s.type(1, " three")
    s.click_window(two, win_c["id"])
    s.type(two, "sea\n")
    s.type(1, "\n")

    expect_file(a, "one two three\n")
    expect_file(b, "bee\n")
    expect_file(c, "sea\n")
    s.screenshot("clicks")
    s.alive()


def test_two_cursors_one_window(s):
    """Two cursors focused on the same window share it; the app sees one
    keyboard, and the window shows both as focused."""
    a = os.path.join(s.dir, "a.txt")
    two = s.new_cursor()
    win = s.terminal(1, a)
    time.sleep(0.5)
    s.click_window(two, win["id"])
    assert sorted(s.windows()[win["id"]]["focused_by"]) == [1, two]
    s.type(1, "ab")
    s.type(two, "cd")
    s.type(1, "ef\n")
    expect_file(a, "abcdef\n")
    s.screenshot("shared")
    s.alive()


def test_close_returns_focus(s):
    """Closing a window leaves the other cursor's focus alone."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)
    s.type(two, "bye\n")
    s.cmd("key", two, "ctrl+d")  # end of input: cat exits, terminal closes
    wait_for(lambda: win_b["id"] not in s.windows(), "window B to close")
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] is None
    s.type(1, "still here\n")
    expect_file(a, "still here\n")
    expect_file(b, "bye\n")
    s.alive()


def test_vnc_viewers_get_their_own_cursor(s):
    """Two remote-desktop servers attached to one compositor: each one's
    viewer drives its own cursor with its own focus."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    one = s.vnc_server(5911)
    two = s.vnc_server(5912)
    assert (one.width, one.height) == (1600, 900), (one.width, one.height)

    # Devices bind on first use: the first viewer to move gets cursor 1,
    # the second gets a new cursor.
    one.pointer(300, 300)
    two.pointer(1200, 600)
    cursors = wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "a second cursor")
    c1, c2 = sorted(cursors)
    assert (cursors[c1]["x"], cursors[c1]["y"]) == (300, 300), cursors
    assert (cursors[c2]["x"], cursors[c2]["y"]) == (1200, 600), cursors

    win_a = s.terminal(c1, a)
    win_b = s.terminal(c2, b)
    time.sleep(0.5)
    ca, cb = win_a["content"], win_b["content"]
    one.click(ca["x"] + 50, ca["y"] + 50)
    two.click(cb["x"] + 50, cb["y"] + 50)
    for chunk_a, chunk_b in (("Hello ", "Second "), ("from ", "viewer, "), ("viewer 1\n", "own focus\n")):
        one.type(chunk_a)
        two.type(chunk_b)
    expect_file(a, "Hello from viewer 1\n")
    expect_file(b, "Second viewer, own focus\n")

    # Both keyboards followed their pointer onto the same cursor.
    devices = s.cmd("devices")["devices"]
    by_cursor = {}
    for d in devices:
        by_cursor.setdefault(d["cursor"], set()).add(d["kind"])
    assert by_cursor == {c1: {"pointer", "keyboard"}, c2: {"pointer", "keyboard"}}, devices
    s.screenshot("vnc")

    # A viewer that disconnects takes its cursor with it.
    two.close()
    s.helpers[1].terminate()
    wait_for(lambda: len(s.cursors()) == 1, "the second cursor to go away")
    s.alive()


def test_one_vnc_server_many_viewers(s):
    """One remote-desktop server in transient-seat mode: every viewer that
    connects gets a cursor of its own, and loses it on disconnect."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    one = s.vnc_server(5913, "-t")
    two = Vnc(5913)
    one.pointer(300, 300)
    two.pointer(1200, 600)
    cursors = wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "a second cursor")
    c1, c2 = sorted(cursors)
    win_a = s.terminal(c1, a)
    win_b = s.terminal(c2, b)
    time.sleep(0.5)
    ca, cb = win_a["content"], win_b["content"]
    one.click(ca["x"] + 50, ca["y"] + 50)
    two.click(cb["x"] + 50, cb["y"] + 50)
    for chunk_a, chunk_b in (("left ", "right "), ("hand\n", "hand\n")):
        one.type(chunk_a)
        two.type(chunk_b)
    expect_file(a, "left hand\n")
    expect_file(b, "right hand\n")

    two.close()
    wait_for(lambda: len(s.cursors()) == 1, "the second cursor to go away")
    # The first viewer still gets pictures after the second leaves. Let
    # wayvnc finish that change before it has to set up another seat.
    one.frame()
    three = Vnc(5913)
    three.frame()
    three.pointer(900, 200)
    wait_for(lambda: len(s.cursors()) == 2, "a cursor for the new viewer")
    s.alive()


def test_bindings_act_for_their_own_cursor(s):
    """Compositor shortcuts apply to the cursor whose keyboard pressed them."""
    two = s.new_cursor()
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 1100, 500)
    before = set(s.windows())
    s.cmd("key", two, "alt+Return")  # open a terminal: for cursor 2 only
    new = wait_for(lambda: set(s.windows()) - before, "cursor 2's terminal")
    win_b = new.pop()
    assert s.cursors()[two]["focus"] == win_b
    assert s.cursors()[1]["focus"] is None

    s.cmd("key", 1, "alt+Return")
    win_a = wait_for(lambda: set(s.windows()) - before - {win_b}, "cursor 1's terminal").pop()
    assert s.cursors()[1]["focus"] == win_a
    assert s.cursors()[two]["focus"] == win_b

    # Double-clicking the empty desktop also opens a terminal, for that cursor.
    known = set(s.windows())
    s.cmd("move", two, 60, 840)
    s.cmd("button", two, "left")
    s.cmd("button", two, "left")
    extra = wait_for(lambda: set(s.windows()) - known, "a terminal from the double click").pop()
    assert s.cursors()[two]["focus"] == extra
    assert s.cursors()[1]["focus"] == win_a
    s.cmd("close", extra)
    wait_for(lambda: extra not in s.windows(), "that terminal to close")
    s.cmd("focus", two, win_b)

    # Alt+Tab moves only the presser's focus, preferring free windows.
    s.cmd("key", 1, "alt+Tab")
    assert s.cursors()[1]["focus"] == win_b
    assert s.cursors()[two]["focus"] == win_b
    s.cmd("key", 1, "alt+Tab")
    assert s.cursors()[1]["focus"] == win_a

    # Alt+F maximizes, Alt+Q closes: the presser's window, nobody else's.
    s.cmd("key", two, "alt+f")
    wait_for(lambda: s.windows()[win_b]["width"] == 1600, "window B to maximize")
    s.cmd("key", two, "alt+f")
    wait_for(lambda: s.windows()[win_b]["width"] < 1600, "window B to restore")
    s.cmd("key", two, "alt+q")
    wait_for(lambda: win_b not in s.windows(), "window B to close")
    assert win_a in s.windows()
    assert s.cursors()[1]["focus"] == win_a
    s.alive()


def test_a_shared_pointer_moves_alone(s):
    """Alt+Shift+2 moves the last mouse used, even with two mice on one cursor."""
    first, last = (Wire(os.path.join(s.runtime, "wayland-0")) for _ in range(2))
    try:
        for device, x in ((first, 300), (last, 900)):
            device.mouse()
            device.keyboard()
            device.move(x, 350)
            device.key(30, 1)
            device.key(30, 0)
            assert device.sync()
            assert list(s.cursors()) == [1] and s.cursors()[1]["x"] == x
        two = s.new_cursor("second")
        assert two == 2
        # The first keyboard and the last mouse belong to different devices.
        first.say(first.keys, 2, "IIII", 8 | 1, 0, 0, 0)  # Mod1 and Shift
        first.key(3, 1)  # 2
        first.key(3, 0)
        first.say(first.keys, 2, "IIII", 0, 0, 0, 0)
        assert first.sync()
        first.move(400, 350)
        assert first.sync()
        last.move(1200, 350)
        assert last.sync()
        assert (s.cursors()[1]["x"], s.cursors()[two]["x"]) == (400, 1200), s.cursors()
        keys = [d["cursor"] for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard"]
        assert keys == [1, 1], keys
    finally:
        first.line.close()
        last.line.close()


test_a_shared_pointer_moves_alone.config = "pointers = shared\n"
test_a_shared_pointer_moves_alone.env = {"QOO_POINTERS": None}


def test_move_a_keyboard_between_cursors(s):
    """Alt+<number> sends the keyboard that pressed it to that cursor, and
    the control socket can reassign any device."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    one = s.vnc_server(5914)
    two = s.vnc_server(5915)
    one.pointer(300, 300)
    two.pointer(1200, 600)
    wait_for(lambda: len(s.cursors()) == 2, "a second cursor")
    win_a = s.terminal(1, a)
    win_b = s.terminal(2, b)
    time.sleep(0.5)
    one.type("mine\n")
    expect_file(a, "mine\n")

    def chord(vnc, modifier, key):
        for sym, down in ((modifier, 1), (key, 1), (key, 0), (modifier, 0)):
            vnc.s.sendall(struct.pack("!BBxxI", 4, down, sym))
            time.sleep(0.03)

    chord(one, 0xFFE9, ord("2"))  # Alt+2: my keyboard now drives cursor 2
    one.type("borrowed\n")
    expect_file(b, "borrowed\n")
    assert read(a) == "mine\n"
    keyboards = {d["id"]: d for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard"}
    first_keyboard = min(keyboards)
    assert keyboards[first_keyboard]["cursor"] == 2, keyboards

    # Hand it back over the control socket.
    s.cmd("attach", first_keyboard, 1)
    one.type("back home\n")
    expect_file(a, "mine\nback home\n")
    two.type("unaffected\n")
    expect_file(b, "borrowed\nunaffected\n")
    s.alive()


def test_a_digit_makes_no_cursor(s):
    """Alt+<number> is for sending a keyboard to somebody who is there. With nobody of that
    number the app has the key, and only a chord that nobody presses by accident makes one."""
    typist = Typist(s)
    said = lambda: [(n["summary"], n["body"]) for n in s.notifications()]
    has = lambda kind: [d["cursor"] for d in s.cmd("devices")["devices"] if d["kind"] == kind][0]
    app = Told(s, 1)
    app.new("app")
    app.do("keys", "-")
    app.listen()
    typist.tap("alt+2")
    typist.tap("alt+shift+2")
    typist.tap("alt+1")  # (nor is there anything to send to where it is)
    wait_for(lambda: len([l for l in app.heard("struck") if l.split()[2] == "3"]) == 4, "the app to have Alt+2")
    wait_for(lambda: "struck app 2 up 8" in app.heard("struck"), "the app to have Alt+1")
    assert list(s.cursors()) == [1] and not said(), (s.cursors(), said())

    def listed():
        """Which of the shortcuts in Apps are about that."""
        cursor = has("keyboard")
        typist.tap("alt+space")
        for key in (*"short", "enter"):
            typist.tap(key)
        rows = s.cmd("launcher", cursor)["launcher"]["shortcuts"]
        s.cmd("launcher", cursor, "close")
        return [(row["action"], row["keys"]) for row in rows if "another cursor" in row["action"]]

    assert not listed()

    # Meant: a cursor of its own for this keyboard, and one card on how to undo it.
    typist.tap("ctrl+alt+super+2")
    assert list(s.cursors()) == [1, 2] and (has("keyboard"), has("pointer")) == (2, 1)
    assert said() == [("The keyboard has moved", "A shortcut has sent it to a new pointer: 2. "
                       "What you type goes there now. Press Alt+1 to send it back.")], said()
    assert listed() == [("Move keyboard to another cursor", "Alt+1…9")]
    typist.tap("alt+1")
    wait_for(lambda: list(s.cursors()) == [1], "the cursor that nobody has any more to go")
    assert has("keyboard") == 1
    assert said() == [("This keyboard now types for cursor 1", "Press Ctrl+Alt+Super+2 to send it back.")], said()

    # With Shift it is the mouse.
    typist.tap("ctrl+alt+super+shift+2")
    assert (has("keyboard"), has("pointer")) == (1, 2)
    assert ("The mouse has moved", "A shortcut has sent it to a new pointer: 2. The other one "
            "stays where it is.") in said(), said()
    s.screenshot("told")

    # Somebody who looks on from elsewhere has a cursor as well, and it stays theirs.
    guest = Own(s, "Alex", "800x600")
    typist.tap(f"alt+{guest.cursor}")
    typist.tap(f"ctrl+alt+super+{guest.cursor}")
    assert has("keyboard") == 1


def test_title_press(s):
    """A title press is not a drag, even on a window that would come free."""
    for own in (False, True):
        view = Own(s, "Alex", "1280x800", home=True) if own else None
        if own:
            wait_for_home_size(s, view.who, 1280, 800)
        cursor = view.cursor if own else 1
        title = "tablet" if own else "main"
        window = s.spawn_window(cursor, f"foot -T {title} -w 600x400 sleep 100")["id"]

        def frame():
            w = s.windows()[window]
            return w["tile"], w["x"], w["y"], w["width"], w["height"]

        def point(x, y):
            return view.spot(title, x, y) if own else (frame()[1] + x, frame()[2] + y)

        def drag(at, dx, dy):
            before = frame()
            s.cmd("move", cursor, *at)
            s.cmd("button", cursor, "left", "down")
            assert frame() == before, (title, before, frame())
            s.cmd("move", cursor, at[0] + dx, at[1] + dy)
            s.cmd("button", cursor, "left", "up")

        floating = frame()[3:]
        for tile, state in (("max", "maximized"), ("left", "left")):
            s.cmd("tile", window, tile)
            width = (1280 if own else 1600) // (2 if tile == "left" else 1)
            wait_for(lambda: frame()[0] == state and frame()[3] == width, state)
            before = frame()
            s.cmd("click", cursor, *point(100, 14))
            assert frame() == before, (title, before, frame())
            drag(point(150, 14), 2, 1)
            assert frame() == before, (title, before, frame())
            at = point(before[3] // 2, 14)
            drag(at, 80, 120)
            wait_for(lambda: frame()[0] == "none" and frame()[3:] == floating, "a real drag")
            x, y = point(floating[0] // 2, 14)
            assert abs(x - at[0] - 80) <= 1 and abs(y - at[1] - 120) <= 1, (at, frame())

        for state in ("maximized", "none"):
            at = point(90, 14)
            for _ in range(2):
                s.cmd("click", cursor, *at)
            wait_for(lambda: frame()[0] == state, f"double click to {state}")
    s.alive()


def test_keyboard_layout_switch(s):
    """The same physical key types a different letter when the configured group changes."""
    path = os.path.join(s.dir, "letters")
    s.cmd("move", 1, 400, 350)
    s.terminal(1, path)
    time.sleep(0.5)
    for expected in ("y\n", "y\nz\n", "y\nz\ny\n"):
        if expected != "y\n":
            s.cmd("key", 1, "alt+shift")
        s.cmd("key", 1, "y")
        s.cmd("key", 1, "Return")
        expect_file(path, expected)


test_keyboard_layout_switch.config = "keyboard_layout = us,de\nkeyboard_options = grp:alt_shift_toggle\n"
test_keyboard_layout_switch.env = {"XKB_DEFAULT_LAYOUT": None, "XKB_DEFAULT_OPTIONS": None}


def test_shortcuts_on_other_alphabets(s):
    """A shortcut is found by its key also where that writes a letter of another alphabet:
    as the keyboard's other layout has it, or else as an American one does."""
    w = s.spawn_window(1, "foot")["id"]
    here = lambda: s.windows()[w]
    # Greek has a semicolon where the Q is, so it is not enough to look at one key.
    for layout, group in (("ru", 0), ("gr", 0), ("il", 0), ("fr+ru:2", 1), ("us", 0)):
        typist = Typist(s, layout=layout, group=group)
        s.cmd("focus", typist.cursor, w)
        typist.tap("alt+f")
        wait_for(lambda: here()["tile"] == "maximized", f"Alt+F on {layout}")
        typist.tap("alt+f")
        wait_for(lambda: here()["tile"] == "none", f"Alt+F again on {layout}")
        if layout != "us":  # (its own letters do not become shortcuts)
            continue
        typist.tap("alt+comma")
        assert s.cmd("launcher", typist.cursor)["launcher"]["kind"] == "settings"
        typist.tap("esc")
        typist.line.close()
    # The French layout after a Russian one: its A is where the Q is on others.
    typist = Typist(s, layout="ru+fr:2")
    s.cmd("focus", typist.cursor, w)
    typist.tap("alt+q")
    time.sleep(0.3)
    assert w in s.windows()
    # And its digits are there with Shift only.
    french = Typist(s, layout="fr")
    french.tap("alt+ctrl+2")
    assert s.cursors()[french.cursor]["desktop"] == 2
    french.tap("alt+ctrl+1")
    assert s.cursors()[french.cursor]["desktop"] == 1
    greek = Typist(s, layout="gr")
    s.cmd("focus", greek.cursor, w)
    greek.tap("alt+q")
    wait_for(lambda: w not in s.windows(), "Alt+Q in Greek")


def test_pointer_images(s):
    """qoo draws the pointers itself, in each cursor's colour: the shape an
    app asks for, and its own over window edges and while dragging."""
    def shape(cursor=1):
        return s.cursors()[cursor]["shape"]

    def colour(cursor):
        return tuple(int(s.cursors()[cursor]["color"][i:i + 2], 16) for i in (1, 3, 5))

    s.cmd("move", 1, 300, 600)
    assert shape() == "default"
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    c = win["content"]
    s.cmd("move", 1, c["x"] + 200, c["y"] + 100)
    wait_for(lambda: shape() == "text", "the terminal's text pointer")
    # In the cursor's own colour, not a theme's black or white.
    stem = s.pixel("text", c["x"] + 200, c["y"] + 100)
    assert max(abs(a - b) for a, b in zip(stem, colour(1))) < 64, (stem, colour(1))  # (a thin line)

    # Window edges and corners say which way they resize.
    right, bottom = win["x"] + win["width"] - 1, win["y"] + win["height"] - 1
    middle = win["y"] + win["height"] // 2
    s.cmd("move", 1, right, middle)
    assert shape() == "ew-resize"
    s.cmd("move", 1, win["x"] + win["width"] // 2, bottom)
    assert shape() == "ns-resize"
    s.cmd("move", 1, right, bottom)
    assert shape() == "nwse-resize"
    s.cmd("move", 1, win["x"], bottom)
    assert shape() == "nesw-resize"
    # The shape holds for the whole drag, wherever the pointer goes.
    s.cmd("move", 1, right, middle)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, right + 60, middle + 40)
    assert shape() == "ew-resize"
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: s.windows()[win["id"]]["width"] > win["width"] + 40, "the window to grow")
    wait_for(lambda: shape() == "default", "the pointer's own shape again")  # (it grows in steps)
    s.cmd("move", 1, win["x"] + 200, win["y"] + 12)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, win["x"] + 230, win["y"] + 40)
    assert shape() == "grabbing"
    s.cmd("button", 1, "left", "up")
    assert shape() == "default"

    # Programs that paint their own pointer are handed a theme of the same
    # drawings; each file holds several sizes, and old names point at new.
    theme = os.path.join(s.runtime, "qoo-cursors", "qoo", "cursors")
    with open(os.path.join(theme, "pointer"), "rb") as f:
        magic, _, _, count = struct.unpack("<4sIII", f.read(16))
        sizes = [struct.unpack("<III", f.read(12))[1] for _ in range(count)]
    assert magic == b"Xcur" and sizes == [24, 36, 48, 72], (magic, sizes)
    assert os.readlink(os.path.join(theme, "hand2")) == "pointer"
    probe = subprocess.run([sys.executable, "-c", """
import ctypes, os, sys
lib = ctypes.CDLL("libXcursor.so.1")
class Image(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint) for n in "version size width height xhot yhot delay".split()]
lib.XcursorLibraryLoadImage.restype = ctypes.POINTER(Image)
for name, size in (("left_ptr", 24), ("xterm", 48), ("sb_h_double_arrow", 24)):
    image = lib.XcursorLibraryLoadImage(name.encode(), os.environ["XCURSOR_THEME"].encode(), size)
    print(name, image.contents.width, image.contents.xhot, image.contents.yhot)
"""], env={**s.env, "XCURSOR_THEME": "qoo", "XCURSOR_PATH": os.path.join(s.runtime, "qoo-cursors")},
        capture_output=True, text=True)
    assert probe.stdout.split("\n")[:3] == [
        "left_ptr 32 4 3", "xterm 64 32 32", "sb_h_double_arrow 32 16 16"], probe

    # A remote viewer sees every cursor in the picture it is sent, and is
    # not handed a pointer image to draw for itself.
    two = s.new_cursor("guest")
    s.cmd("move", 1, 200, 700)
    s.cmd("move", two, 500, 700)
    viewer = s.vnc_server(5931)
    time.sleep(0.5)
    pixel, pointers = viewer.frame()
    assert pointers == [] or all(size == (0, 0) for size in pointers), pointers
    for cursor, x in ((1, 200), (two, 500)):
        body = pixel(x + 3, 700 + 9)  # inside the arrow
        assert max(abs(a - b) for a, b in zip(body, colour(cursor))) < 12, (cursor, body)
    s.screenshot("pointers")
    s.alive()


def test_typing_text(s):
    """Any text can be typed: a lot of it, and letters no keyboard here has."""
    a = os.path.join(s.dir, "a.txt")
    s.terminal(1, a)
    time.sleep(0.5)
    plain = "caf\u00e9 \u2014 \u201chi\u201d \u20ac5 \u4f60\u597d \U0001f600 A~z\n"
    s.type(1, plain)
    expect_file(a, plain)
    # (More different ones than there are keys for, so in several goes.)
    many = "".join(chr(c) for c in range(0x3b1, 0x3ca)) + "".join(chr(c) for c in range(0x430, 0x450)) + "\n"
    s.type(1, many)
    expect_file(a, plain + many)
    long = ("abcdefghij" * 30 + "\n") * 40
    s.type(1, long)
    expect_file(a, plain + many + long)
    s.type(1, "and on\n")
    expect_file(a, plain + many + long + "and on\n")
    # The desktop goes on meanwhile, and the text stops if its window goes.
    two = s.new_cursor()
    s.cmd("move", two, 1200, 700)
    b = os.path.join(s.dir, "b.txt")
    win = s.terminal(two, b)
    time.sleep(0.5)
    other = qooctl.Qoo(s.env["QOO_SOCKET"])
    other.file.write(f"type {two} ".encode() + ("abcdefghij" * 30 + "\\n").encode() * 45 + b"\n")
    other.file.flush()
    time.sleep(0.1)
    s.cmd("focus", two, "none")
    reply = json.loads(other.file.readline())
    assert reply["ok"] is False and reply["code"] == "stale_ref" and reply["dispatched"], reply
    assert 0 < len(read(b)) < 301 * 45 and win["id"] in s.windows()
    s.alive()


def test_typed_for_where_it_began(s):
    """A text for the launcher that has a Return in it starts an app. What comes after
    that is not for the window behind it: it stops there, and says how far it came."""
    a = os.path.join(s.dir, "a.txt")
    s.cmd("move", 1, 500, 400)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -T editor -e sh -c 'cat > {a}'")["ok"]
    editor = wait_for(lambda: set(s.windows()) - before, "its editor").pop()
    time.sleep(0.4)
    # (Also when it is so long that it goes in several stretches.)
    for ahead, n in (("", 5), ("\\b" * 150, 155)):
        agent.cmd("focus", cid, editor)
        assert agent.cmd("launcher", cid, "open")["ok"]
        ref, before = agent.cmd("me")["focus_ref"], set(s.windows())
        reply = agent.raw(f"guard focus={ref} type {cid} {ahead}foot\\nh\u00e9llo")
        assert not reply["ok"] and (reply["code"], reply["dispatched"], reply["typed"]) == ("stale_ref", True, n), reply
        wait_for(lambda: set(s.windows()) - before, "the app")
        time.sleep(0.3)
        assert read(a) == "", read(a)
    # With nothing after it, all of it was typed.
    assert agent.cmd("launcher", cid, "open")["ok"] and agent.raw(f"type {cid} foot\\n")["ok"]
    agent.cmd("focus", cid, editor)
    assert agent.raw(f"type {cid} h\u00e9llo\\n")["ok"]
    expect_file(a, "h\u00e9llo\n")
    s.alive()


def test_nothing_is_left_held(s):
    """A program that goes, or is paused, with a key down or a button held
    leaves neither behind."""
    a = os.path.join(s.dir, "a.txt")
    win = s.terminal(1, a)
    time.sleep(0.5)
    share = s.cmd("share", "new", "windows=all", "helper")["share"]
    cid = share["cursor"]
    s.cmd("focus", cid, win["id"])

    def connect():
        agent = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert agent.raw("as " + share["token"])["ok"]
        return agent
    agent = connect()
    assert agent.cmd("key", cid, "ctrl", "down")["ok"]
    agent.file.close()
    agent.sock.close()
    time.sleep(0.2)
    s.type(cid, "one\n")
    expect_file(a, "one\n")
    agent = connect()
    assert agent.cmd("key", cid, "ctrl", "down")["ok"]
    # Its launcher is in nobody's way either, once it is paused.
    assert agent.cmd("launcher", cid, "open")["ok"]
    s.cmd("share-pause", share["id"], "on")
    assert s.cursors()[cid]["launcher"] is None or not s.cursors()[cid]["launcher"]
    s.cmd("share-pause", share["id"], "off")
    s.type(cid, "two\n")
    expect_file(a, "one\ntwo\n")
    s.alive()


def test_a_click_is_for_what_was_there(s):
    """What an agent presses is what was in its picture: not another row of its launcher,
    nor what was behind that, nor something that came over the edge of another screen."""
    s.cmd("move", 1, 20, 880)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    look = lambda *what: agent.cmd("shot", *(what or ("cursor", cid)))["frame"]
    stale = lambda told, about: refused(told, "stale_ref") and (told["about"], told["dispatched"]) == (about, False)

    # Another connection of the same share changes what is typed: the row runs something else.
    app = Told(s, cid, agent=agent)
    behind = app.new("FULLbehind")
    agent.cmd("launcher", cid, "open")
    menu = agent.cmd("launcher", cid)["launcher"]
    assert len(menu["results"]) > 1, menu
    row = menu["x"] + 60, menu["first_row_y"] + menu["row_height"] // 2
    frame = look()
    agent.cmd("move", cid, row[0], row[1] + menu["row_height"])
    assert agent.cmd("launcher", cid)["launcher"]["selected"] == 1
    assert agent.raw(f"guard frame={frame} scroll-at {cid} {row[0]} {row[1]} 0")["ok"], "it was only pointed at"
    agent.cmd("type", cid, "true one")
    row = menu["x"] + 60, agent.cmd("launcher", cid)["launcher"]["first_row_y"] + menu["row_height"] // 2
    frame = look()
    for _ in "one":
        s.cmd("key", cid, "BackSpace")
    s.cmd("type", cid, "two")
    assert agent.cmd("launcher", cid)["launcher"]["query"] == "true two"
    told = agent.raw(f"guard frame={frame} click {cid} {row[0]} {row[1]}")
    assert stale(told, "frame") and "menu" in told["error"] and "launch" not in told, told
    # Two presses: the first one starts it, and there is nothing there for the second.
    app.listen()
    frame = look()
    told = agent.raw(f"guard frame={frame} click {cid} {row[0]} {row[1]} left 2")
    assert told["ok"] and told["pressed"] == 1 and told["launch"], told
    assert not agent.cmd("me")["launcher"]
    time.sleep(0.2)
    assert not app.heard("button"), app.heard("button")
    told = agent.cmd("click", cid, *row, "left", 2)
    assert told["ok"] and "pressed" not in told, told
    wait_for(lambda: len(app.heard("button")) == 4, "both presses")

    s.cmd("fullscreen", behind, "off")
    wait_for(lambda: not s.windows()[behind]["fullscreen"], "it to be a window again")

    # A panel of another program goes to another edge, over what was free there.
    bars = Told(s, 1, "bars")
    bars.do("panel", "bar", "overlay")

    def panel():
        return next((layer for layer in s.layers() if layer["namespace"] == "bar" and layer["mapped"]), None)

    wait_for(panel, "the panel to appear")
    frame = look()
    assert agent.raw(f"guard frame={frame} move {cid} 800 500")["ok"]
    bars.do("edge", "bar", "top")
    wait_for(lambda: (bar := panel()) and bar["y"] <= 60, "the panel to move to the top")
    assert stale(agent.raw(f"guard frame={frame} click {cid} 800 60"), "frame")
    frame = look()
    bars.do("size", "bar", 400, 300)
    assert stale(agent.raw(f"guard frame={frame} click {cid} 800 280"), "frame")

    # A window grows by itself, onto the screen beside its own.
    second = s.cmd("output-add", "800x600")["name"]
    box = next(o for o in s.cmd("outputs")["outputs"] if o["name"] == second)
    other = Told(s, 1)
    s.cmd("move", 1, 100, 120)
    grows = other.new("grows")
    w = s.windows()[grows]
    assert w["x"] + w["width"] <= box["x"] and w["y"] + 100 < box["height"], w
    time.sleep(0.4)
    frame = look("screen", second)
    assert agent.raw(f"guard frame={frame} scroll-at {cid} {box['x'] + 100} {w['y'] + 100} 1")["ok"]
    other.do("size", "grows", box["x"] - w["x"] + 200, 400)
    wait_for(lambda: (win := s.windows()[grows])["x"] + win["width"] > box["x"] + 100,
             "the window to reach the click on the other screen")
    told = agent.raw(f"guard frame={frame} click {cid} {box['x'] + 100} {w['y'] + 100}")
    assert stale(told, "frame") and "not arranged" in told["error"], told

    # On a desktop out of sight as well, only what was in the picture is pressed, and the
    # bar of another screen was not.
    agent.cmd("move", cid, 700, 500)
    agent.cmd("desktop", cid, 3)
    time.sleep(0.4)
    frame = look()
    for at in ((box["x"] + 100, 300), (box["x"] + 100, 10), (700, -5)):
        told = agent.raw(f"guard frame={frame} click {cid} {at[0]} {at[1]}")
        assert stale(told, "frame") and "another screen" in told["error"], (at, told)
    told = agent.raw(f"guard frame={frame} drag {cid} 700 500 {box['x'] + 100} 10")
    assert stale(told, "frame"), told
    assert agent.raw(f"guard frame={frame} click {cid} 700 500")["ok"]
    s.alive()


def test_who_is_shown_a_pointer(s):
    """Somebody who moves is seen by themselves and by those on the same desktop, without a hitch. For
    whoever is on another one nothing is drawn; and where they were they are gone."""
    ana = Own(s, "Ana", "800x500")
    ana.cmd("move", 700, 400)
    viewer = watched(s, ana)
    share, agent = lend(s, "claude")
    cid = share["cursor"]

    def moves(who):
        """How many pictures come of a second of that."""
        viewer.follow()
        before = viewer.updates

        def move():
            for n in range(40):
                s.cmd("move", who, 200 + 5 * n, 200)
                time.sleep(0.025)
        mover = threading.Thread(target=move)
        mover.start()
        while mover.is_alive():
            viewer.follow(quiet=0.1)
        viewer.follow()
        return viewer.updates - before
    agent.cmd("desktop", cid, 2)
    time.sleep(0.4)
    viewer.follow()
    alone = ana.picture()
    assert moves(cid) <= 3, viewer.updates
    agent.cmd("desktop", cid, 1)
    came = moves(cid)
    assert came > 15, came
    came = moves(ana.cursor)
    assert came > 15, f"{came} of their own"
    ana.cmd("move", 700, 400)
    assert differs_below(alone, ana.picture()), "their pointer is not there"
    agent.cmd("desktop", cid, 2)
    time.sleep(0.05)
    assert not differs_below(alone, ana.picture()), "it is there still"
    s.alive()


def differs_below(one, other, bar=36):
    """Are two pictures different, under the bar?"""
    from PIL import ImageChops
    under = lambda p: p.crop((0, bar * p.width // 800, p.width, p.height))
    return ImageChops.difference(under(one), under(other)).getbbox()


def test_what_is_in_a_hand_that_is_gone(s):
    """Somebody carries a window about the overview, and is not there any more, or has
    to let go: it stays where it was, and is in nobody else's hand."""
    a, b = [s.terminal(1, os.path.join(s.dir, f"{n}.txt"))["id"] for n in "ab"]
    s.cmd("move", 1, 1500, 850)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    at = lambda n: middle({w["id"]: w for w in overview(s)["windows"]}[n])

    def carried(cursor, conn):
        conn.cmd("move", cursor, *at(a))
        conn.cmd("button", cursor, "left", "down")
        conn.cmd("move", cursor, *middle(view["desktops"][1]))
    # Their cursor is gone, and the next is known by the same number.
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    carried(two, s)
    s.cmd("cursor-remove", two)
    settled(s)
    again = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    assert again == two
    s.cmd("move", two, *middle(view["desktops"][2]))
    s.cmd("move", two, *middle(view["new"]))
    s.cmd("button", two, "left", "up")
    assert s.windows()[a]["desktop"] == 1 and len(overview(s)["desktops"]) == 4, s.windows()[a]
    # A program carries it for them, and ends halfway: that is not letting go
    # somewhere.
    other = qooctl.Qoo(s.env["QOO_SOCKET"])
    from_, to = at(a), middle(view["desktops"][1])
    other.sock.sendall(f"drag {two} {from_[0]} {from_[1]} {to[0]} {to[1]}\n".encode())
    wait_for(lambda: s.cursors()[two]["y"] < 300, "it to be on the way")
    other.sock.close()
    other.file.close()
    time.sleep(0.3)
    assert s.windows()[a]["desktop"] == 1, s.windows()[a]
    settled(s)
    # And somebody else can carry it now.
    s.cmd("drag", 1, *at(a), *middle(view["desktops"][3]))
    assert s.windows()[a]["desktop"] == 4, overview(s)
    # Another sends it to another screen, while they have it in their hand.
    settled(s)
    other = s.cmd("output-add", "1280x720")["name"]
    overview(s, 1, "on") if not overview(s)["open"] else None
    settled(s)
    view = overview(s)
    s.cmd("move", 1, *at(b))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["desktops"][2]))
    s.cmd("send", b, "screen", other)
    where = s.windows()[b]["output"], s.windows()[b]["desktop"]
    assert where[0] == other, where
    s.cmd("button", 1, "left", "up")
    assert (s.windows()[b]["output"], s.windows()[b]["desktop"]) == where, s.windows()[b]
    # Or to another desktop of this one, while they press or carry.
    for carry in (True, False):
        s.cmd("send", a, "screen", view["output"])
        s.cmd("send", a, "desktop", 1) if s.windows()[a]["desktop"] != 1 else None
        s.cmd("desktop", 1, 1)
        overview(s, 1, "on") if not overview(s)["open"] else None
        settled(s)
        s.cmd("move", 1, *at(a))
        s.cmd("button", 1, "left", "down")
        if carry:
            s.cmd("move", 1, *middle(view["desktops"][2]))
        s.cmd("send", a, "desktop", 2)
        s.cmd("button", 1, "left", "up")
        settled(s)
        now = s.cmd("desktops")["screens"][0]
        assert s.windows()[a]["desktop"] == 2 and now["current"] == 1, (carry, s.windows()[a], now)
    s.alive()


def test_a_screen_goes_from_under_a_pointer(s):
    """Pointers rest on the panel of a screen that is unplugged: whatever they
    were about to be told of there is gone. (Also where it lay over another
    screen, so that the pointers stay where they are.)"""
    s.helpers.append(subprocess.Popen(["swaybg", "-c", "#334455"], env=s.env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    s.cmd("cursor-new", "two")
    home = s.cmd("outputs")["outputs"][0]["name"]
    for pause, over in ((0, False), (0.7, False), (0, True), (0.2, True), (0.7, True)):
        s.cmd("output-add", "1280x720", "SIDE")
        side = s.outputs()["SIDE"]
        wait_for(lambda: any(l["output"] == "SIDE" and l["mapped"] for l in s.layers()),
                 "a background on the new screen")
        if over:
            for name in ("SIDE", home):  # (placed by hand, they do not make room)
                s.cmd("output", name, "pos", 0, 0)
            side = s.outputs()["SIDE"]
            assert (side["x"], s.outputs()[home]["x"]) == (0, 0), s.outputs()
        for cursor in s.cursors():
            s.cmd("move", cursor, side["x"] + 108, 16)
        time.sleep(pause)
        s.cmd("output-remove", "SIDE")
        time.sleep(0.6)
        x = s.outputs()[home]["x"]
        for cursor in s.cursors():
            s.cmd("move", cursor, x + 108 + cursor, 16)
        s.alive()


def test_keys_stay_out_of_another_windows_menu(s):
    """While a menu is open an app sends it every key. An agent that is in
    another window of that app does not type into it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    open_to_it = app.new("a")
    s.cmd("move", 1, 1000, 500)
    mine = app.new("b")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", open_to_it, cid, "on")
    agent.cmd("focus", cid, open_to_it)
    s.click_window(1, mine)
    s.type(1, "q")
    app.do("menu", "menu", "b")
    time.sleep(0.2)
    app.listen()
    reply = agent.raw(f"type {cid} xyz")
    assert not reply["ok"] and reply["code"] == "busy" and not reply["dispatched"], reply
    for combo in ("Return", "ctrl+a"):  # (nor is it told that all is well)
        reply = agent.raw(f"key {cid} {combo}")
        assert not reply["ok"] and reply["code"] == "busy" and not reply["dispatched"], (combo, reply)
    assert agent.raw(f"key {cid} ctrl")["ok"]
    # (One that is held down is not held after that: they were told that it is not.)
    assert agent.raw(f"key {cid} shift down")["ok"]
    assert agent.raw(f"key {cid} ctrl+a down")["code"] == "busy"
    assert agent.raw(f"key {cid} Return+ctrl")["code"] == "busy"
    time.sleep(0.3)
    assert not app.heard("key"), app.heard("key")
    s.type(1, "q")  # (the person's own do go to it)
    wait_for(lambda: len(app.heard("key")) == 2, "the person's key")

    # The menu goes: the agent is heard again, where it is.
    s.cmd("click", 1, 1500, 850)
    wait_for(lambda: app.heard("done"), "the menu to go")
    app.listen()
    assert agent.cmd("key", cid, "x")["ok"]
    wait_for(lambda: app.heard("key") == ["key a down", "key a up"], "the agent's key")
    assert app.heard("held") and set(app.heard("held")) == {"held 1"}, app.heard("held")  # (Shift, and not Ctrl)
    assert agent.cmd("key", cid, "shift", "up")["ok"]
    wait_for(lambda: app.heard("held")[-1] == "held 0", "it to let go")
    s.alive()


def test_keys_to_a_panel(s):
    """A program's panel borrows the keyboard until the panel goes away."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    w = app.new("letter")
    panel = Told(s, 1)
    panel.do("panel", "bar", "top")
    bar = wait_for(lambda: [layer for layer in s.layers() if layer["mapped"]], "the panel")[0]
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    assert agent.cmd("focus", cid, w)["ok"]
    before = agent.cmd("me")
    assert before["keys_to"] == "window" and before["cursor"]["focus"] == w, before

    def key_to(app, title):
        app.listen()
        assert agent.cmd("key", cid, "a")["ok"]
        wait_for(lambda: app.heard("key") == [f"key {title} down", f"key {title} up"], f"a key in {title}")

    assert agent.cmd("click", cid, bar["x"] + 50, bar["y"] + 50)["ok"]
    during = agent.cmd("me")
    assert during["keys_to"] == "panel" and during["focus_ref"] != before["focus_ref"], during
    key_to(panel, "bar")
    os.kill(bar["pid"], signal.SIGTERM)
    wait_for(lambda: not s.layers(), "the panel to close")
    after = agent.cmd("me")
    assert after["keys_to"] == "window" and after["cursor"]["focus"] == w, after
    assert after["focus_ref"] not in (before["focus_ref"], during["focus_ref"]), after
    key_to(app, "letter")


def test_no_key_goes_out_of_sight(s):
    """When the window somebody types in is closed, their keys go on to another
    one only if they can see it."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    typed = os.path.join(s.dir, "far.txt")
    s.cmd("move", 1, 500, 350)
    far = s.terminal(1, typed)["id"]
    alex = Own(s, "Alex")
    # On a screen of one's own, some screens away from it. (Nobody goes further
    # than something of what is there stays in view: so, by way of others.)
    alex.cmd("move", 600, 400)
    for name in ("stone 1", "stone 2", "one", "two"):
        if name != "two":
            alex.cmd("view", "pan", 5000, 0)
        alex.cmd("spawn", f"foot -T '{name}' -w 300x200 sleep 1000")
        wait_for(lambda: any(w["title"] == name for w in s.windows().values()), "the window")
    one, two = (next(i for i, w in s.windows().items() if w["title"] == name) for name in ("one", "two"))
    s.cmd("focus", 1, "none")
    alex.cmd("focus", two)
    alex.cmd("view", "pan", 300, 0)  # (from the last of the others, at the edge)
    s.cmd("close", two)
    wait_for(lambda: two not in s.windows(), "it to go")
    assert s.cursors()[alex.cursor]["focus"] == one, s.cursors()[alex.cursor]  # (that one they see)
    s.cmd("close", one)
    wait_for(lambda: one not in s.windows(), "it to go")
    assert not s.cursors()[alex.cursor]["focus"], s.cursors()[alex.cursor]
    alex.cmd("type", "unseen")
    # And at the main screen.
    look(s, 1, "pan", 5000, 0)
    s.cmd("move", 1, 800, 450)
    assert not s.windows()[far]["in_view"], s.windows()[far]
    for stone in [i for i, w in s.windows().items() if w["title"].startswith("stone") and w["in_view"]]:
        s.cmd("close", stone)
        wait_for(lambda: stone not in s.windows(), "it to go")
    near_by = s.spawn_window(1, "foot -T near -w 300x200 sleep 1000")["id"]
    s.cmd("focus", 1, near_by)
    s.cmd("close", near_by)
    wait_for(lambda: near_by not in s.windows(), "it to go")
    assert not s.cursors()[1]["focus"], s.cursors()[1]
    s.type(1, "unseen")
    # Seen again, it is as ever: and it has heard nothing.
    s.cmd("focus", 1, far)
    s.type(1, "seen\n")
    expect_file(typed, "seen\n")
    s.alive()


def test_a_pointer_hidden_in_fullscreen(s):
    """When an app hides a pointer, the name goes with it only in full screen.
    On a screen of one's own the arrow itself goes too."""
    from PIL import Image
    for own in (None, Own(s, "Alex", "1000x700", home=True)):
        cursor = own.cursor if own else 1
        app = Told(s, cursor)
        w = app.new("film" if own else "movie")
        title = s.windows()[w]["title"]
        color = tuple(int(s.cursors()[cursor]["color"][i:i + 2], 16) for i in (1, 3, 5))

        def seen():
            image = own.picture() if own else Image.open(s.screenshot("film")).convert("RGB")
            around = image.crop((x, y, x + 48, y + 48))
            return sum(n for n, got in around.getcolors(9999) if near(got, color)) > 50

        for action in ("window", "shortcut", "close"):
            full = action != "window"
            s.cmd("fullscreen", w, "on" if full else "off")
            wait_for(lambda: s.windows()[w]["fullscreen"] == full, "fullscreen")
            s.cmd("focus", cursor, w)
            place = s.windows()[w]["content"]
            x, y = own.spot(title, 100, 100) if own else (place["x"] + 100, place["y"] + 100)
            s.cmd("move", cursor, x, y)
            wait_for(lambda: "enter " + title in app.said(), "the pointer to enter")
            app.do("hide-pointer", title)
            wait_for(lambda: s.cursors()[cursor]["shape"] == "app", "the app's request")
            wait_for(lambda: seen() != full, "the pointer or name to follow fullscreen")
            if full:
                # The app closes, or we leave full screen, without moving the pointer.
                if action == "shortcut":
                    s.cmd("key", cursor, "alt+shift+f")
                    wait_for(lambda: not s.windows()[w]["fullscreen"], "back in a window")
                else:
                    app.do("drop", title)
                wait_for(seen, "the pointer or name back without moving")


def test_a_pointer_that_an_app_hides(s):
    """An app hides somebody's pointer while they type in it. That is for them: others
    see where they are, also when qoo draws its pointers anew meanwhile."""
    s.cmd("move", 1, 500, 400)
    editor = s.spawn_window(1, "mousepad")
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("move", 5, 690)
    s.cmd("move", 1, editor["x"] + editor["width"] // 2, editor["y"] + editor["height"] // 2)
    color = tuple(int(s.cursors()[1]["color"][i:i + 2], 16) for i in (1, 3, 5))

    def arrow():
        told = next(w for w in alex.see()["windows"] if w["id"] == editor["id"])
        x, y = (round(told[at] + told[size] / 2) for at, size in (("x", "width"), ("y", "height")))
        around = alex.picture().convert("RGB").crop((x - 4, y - 4, x + 16, y + 22))
        return sum(n for n, got in around.getcolors(9999) if near(got, color))
    wait_for(lambda: s.type(1, "a") or time.sleep(0.2) or s.cursors()[1]["shape"] == "app", "the app to hide it")
    seen = wait_for(lambda: arrow() > 60 and arrow(), "the others to see an arrow")
    for _ in range(2):
        s.cmd("set", "cursor_size", 24)
        time.sleep(0.3)
    assert s.cursors()[1]["shape"] == "app" and abs(arrow() - seen) < 10, (seen, arrow(), s.cursors()[1]["shape"])
    s.alive()


def test_the_keys_go_to_what_is_in_front(s):
    """A window that is pinned on top, and on every desktop, comes to where a dialog of it
    is, or that comes to it: whoever has no window then is given the dialog to type in,
    and not what is behind it."""
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    ids = {name: app.new(name, *more) for name, *more in (("one",), ("asks", "one"), ("other",))}
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    typing = lambda: next((name for name, n in ids.items() if n == s.cursors()[1]["focus"]), None)
    s.cmd("pin", ids["one"], "top")
    s.cmd("pin", ids["one"], "desktops")
    s.cmd("send", ids["asks"], "desktop", 2)
    s.cmd("focus", 1, ids["other"])
    time.sleep(0.2)
    assert order()[0] == "one" and typing() == "other", (order(), typing())
    s.cmd("desktop", 1, 2)
    for _ in range(2):  # (at once, and when all is done)
        assert (order()[:2], typing()) == (["asks", "one"], "asks"), (order(), typing())
        time.sleep(0.2)
    # The other way about, and what they were in goes in the same moment.
    s.cmd("desktop", 1, 1)
    s.cmd("focus", 1, ids["other"])
    time.sleep(0.2)
    assert order()[0] == "one" and typing() == "other", (order(), typing())
    lines = f"send {ids['asks']} desktop 1\nminimize {ids['other']}\n"
    s.q.sock.sendall(lines.encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2))
    for _ in range(2):
        assert (order()[:2], typing()) == (["asks", "one"], "asks"), (order(), typing())
        time.sleep(0.2)
    s.alive()
