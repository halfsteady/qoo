"""Mouse and keyboard: how a mouse is set, what the keys write, and how fast they repeat.
(There is no libinput without a screen of its own: which of its switches a device has is
pretended here by what that is called, and that they work needs a real one.)"""
import os
import time

from PIL import Image

from support import (
    wait_for, sheet, sheet_row, press, row_in_view, click_row, no_admin, person, panel_item, plugged, expect_file,
    screen_name, titled, Own, Session, Told, Typist, Wire,
)

LOCAL = {"QOO_TEST_LOCAL_INPUT": "1", "XKB_DEFAULT_LAYOUT": None, "XKB_DEFAULT_OPTIONS": None}
MOUSE = ["speed", "acceleration", "natural", "left", "middle", "scroll"]
TOUCHPAD = ["speed", "acceleration", "natural", "left", "tap", "click", "typing", "scroll"]


def device(s, name):
    return next((d for d in s.cmd("devices")["devices"] if d["called"].endswith(name)), None)


def kept(s):
    return s.cmd("settings")["settings"]


def mice(s):
    return sorted(v for k, v in kept(s).items() if k.startswith("mouse."))


def refused(s, *words):
    return s.q.cmd(*words).get("error")


def page(s, cursor=1, name="input"):
    s.cmd("sheet", cursor, "settings", name)
    now = sheet(s, cursor)
    return {r["id"]: r for r in now["rows"] if r["id"]} if now["page"] == name else None


def selected(s, cursor=1):
    now = sheet(s, cursor)
    return now["rows"][now["selected"]]["id"] if now["selected"] >= 0 else None


class Keys(Typist):
    """A keyboard at this machine: it says which keys go down, and no more than that."""

    CODES = {**Typist.CODES, "caps": 58}

    def __init__(self, s, name="Plain Keyboard", port=7, maker=0x46d):
        self.s, self.name, self.held = s, name, []
        where = f"{os.path.basename(s.env['HOME'])[-8:]}-{port}"
        Wire.__init__(self, os.path.join(s.runtime, "wayland-0"), f"qoo-plug:3:{maker:x}:1:{where}:{name}")
        self.keyboard()
        assert self.sync()

    def mods(self):
        pass

    def now(self):
        return device(self.s, self.name)


def test_mouse_settings(s):
    """Each mouse is set by itself, and offers what it has. That is kept with it: for the next
    time it is plugged in, and for the next qoo."""
    pad = plugged(s, "Plain Touchpad", 1)
    mouse = plugged(s, "Plain Mouse", 2)
    tablet = plugged(s, "QEMU QEMU USB Tablet", 3, maker=0x627)
    far = Wire(os.path.join(s.runtime, "wayland-0"))
    far.mouse()
    far.sync()
    at = lambda name: device(s, name)["settings"]
    assert list(at("Touchpad")) == TOUCHPAD and list(at("Mouse")) == MOUSE, (at("Touchpad"), at("Mouse"))
    # As it comes: a touchpad scrolls as on a Mac and a tap is a click, and a mouse is as
    # libinput has it.
    assert at("Touchpad")["natural"] and at("Touchpad")["tap"] and device(s, "Touchpad")["touchpad"]
    assert at("Mouse") == {"speed": 0, "acceleration": True, "natural": False, "left": False,
                           "middle": False, "scroll": 1}, at("Mouse")
    assert "speed" not in at("Tablet") and not mice(s)
    others = [d for d in s.cmd("devices")["devices"] if d["kind"] == "pointer" and d["settings"] is None]
    assert others and "elsewhere" not in str(others)

    # By a command: all that it says, or nothing.
    pad_id, mouse_id = device(s, "Touchpad")["id"], device(s, "Mouse")["id"]
    s.cmd("device", mouse_id, "natural", "on", "speed", "0.5")
    assert (at("Mouse")["natural"], at("Mouse")["speed"]) == (True, 0.5) and not at("Mouse")["left"]
    for wrong in (("speed", "2"), ("natural", "perhaps"), ("tap", "on"), ("colour", "red"),
                  ("left", "on", "speed", "nan"), ("speed",)):
        assert refused(s, "device", mouse_id, *wrong), wrong
    assert not at("Mouse")["left"] and refused(s, "device", 999, "left", "on")
    assert "another computer" in refused(s, "device", others[0]["id"], "left", "on")
    assert len(mice(s)) == 1 and mice(s)[0].endswith("|speed 0.5 natural on"), mice(s)

    # On the page: each that is here, and behind it what there is to set.
    rows = page(s)
    assert {f"mouse-{pad_id}", f"mouse-{mouse_id}"} <= set(rows) and \
        f"mouse-{others[0]['id']}" not in rows, list(rows)
    s.screenshot("page")
    click_row(s, f"mouse-{pad_id}")
    inner = [r["id"] for r in sheet(s)["rows"] if r["id"]]
    assert sorted(inner) == sorted(["input-back", *TOUCHPAD]), inner
    assert selected(s) == "speed"
    s.screenshot("touchpad")
    assert sheet_row(s, "natural")["on"] and sheet_row(s, "speed")["pick"] == "Normal"
    click_row(s, "natural")
    # (At libinput's own slowest, -1, a mouse without acceleration does not move any more.)
    press(s, "speed", "Slowest")
    assert at("Touchpad")["speed"] == -0.6
    press(s, "speed", "Slow")
    press(s, "click", "Two fingers")
    press(s, "scroll", "Fast")
    assert (at("Touchpad")["natural"], at("Touchpad")["speed"], at("Touchpad")["click"],
            at("Touchpad")["scroll"]) == (False, -0.3, "fingers", 2), at("Touchpad")
    assert sheet_row(s, "speed")["pick"] == "Slow" and not sheet_row(s, "natural")["on"]
    s.cmd("device", pad_id, "speed", "0.35")
    page(s)
    click_row(s, f"mouse-{pad_id}")
    assert (sheet_row(s, "speed")["pick"], sheet_row(s, "speed")["value"]) == ("", "0.35 now")
    # Escape goes back to where it was opened, and then closes it.
    s.cmd("key", 1, "Escape")
    assert selected(s) == f"mouse-{pad_id}", selected(s)
    s.cmd("key", 1, "Return")
    # It is unplugged while it is open: there is nothing left to set.
    pad.line.close()
    wait_for(lambda: sheet_row(s, "caps"), "the page of all of them")
    assert f"mouse-{pad_id}" not in {r["id"] for r in sheet(s)["rows"]}

    # Back again, it is as it was set.
    pad = plugged(s, "Plain Touchpad", 1)
    assert at("Touchpad")["speed"] == 0.35 and not at("Touchpad")["natural"] and at("Touchpad")["tap"]
    # And with the next qoo; what one knew before there was any of this is still known.
    lines = [f"{k} = {v}" for k, v in kept(s).items() if k.startswith("mouse.")]
    assert len(lines) == 2, lines
    s.settings_were = "\n".join([*lines, "mouse.9 = 4|046d:0009 Old Mouse|usb-9"]) + "\n"
    # Forgotten: it is as it comes.
    page(s)
    click_row(s, f"mouse-{device(s, 'Touchpad')['id']}")
    click_row(s, "mouse-forget")
    assert at("Touchpad")["natural"] and at("Touchpad")["speed"] == 0 and len(mice(s)) == 1, mice(s)
    s.cmd("device", mouse_id, "natural", "default", "speed", "default")
    assert not mice(s), mice(s)
    s.alive()

    pad.line.close()
    assert mouse.sync()
    q = Session("mouse-settings-again", env=LOCAL, settings=s.settings_were)
    try:
        q.env["HOME"] = s.env["HOME"]  # (the same places to plug in)
        again = plugged(q, "Plain Touchpad", 1)
        assert device(q, "Touchpad")["settings"]["speed"] == 0.35
        assert mice(q) == sorted(line.split(" = ")[1] for line in s.settings_were.splitlines()), mice(q)
        assert again.sync()
        q.alive()
    finally:
        q.close()


test_mouse_settings.env = LOCAL


def test_scroll_speed(s):
    """How far a turn of the wheel goes is that mouse's own."""
    app = Told(s, 1)
    app.new("one")
    window = s.windows()[titled(s, "one")["id"]]["content"]
    mouse = plugged(s, "Plain Mouse", 1)

    def turned(value=15):
        app.listen()
        mouse.say(mouse.pointer, 3, "IIi", 1, 0, value * 256)
        mouse.say(mouse.pointer, 4)
        assert mouse.sync()
        return int(wait_for(lambda: app.heard("turned"), "it to scroll")[0].split()[1])

    mouse.move(window["x"] + 30, window["y"] + 30)
    assert mouse.sync() and turned() == 15
    s.cmd("device", device(s, "Mouse")["id"], "scroll", "2")
    assert turned() == 30 and turned(-15) == -30
    s.cmd("device", device(s, "Mouse")["id"], "scroll", "0.5")
    assert turned(20) == 10
    # Not of anybody else's.
    other = plugged(s, "Other Mouse", 2)
    assert device(s, "Other Mouse")["settings"]["scroll"] == 1 and other.sync()
    s.alive()


test_scroll_speed.env = LOCAL


def test_key_repeat(s):
    """A key that is held comes as often as somebody has said, in apps and in what is qoo's own,
    from the next time that it is held."""
    app = Told(s, 1)
    app.new("one")
    keys = Keys(s)
    app.do("keys", "-")
    keys.tap("a")
    told = lambda: [line for line in app.said() if line.startswith("repeats")][-1]
    wait_for(lambda: told() == "repeats 30 400", "the app to hear how often, as it comes")
    page(s)
    assert (sheet_row(s, "delay")["pick"], sheet_row(s, "repeat")["pick"]) == ("0.4 s", "Fast")
    press(s, "repeat", "Medium")
    press(s, "delay", "0.2 s")
    assert (kept(s)["keyboard_repeat"], kept(s)["keyboard_delay"]) == ("20", "200")
    wait_for(lambda: told() == "repeats 20 200", "the app to hear of it")
    # What a program types on, for somebody elsewhere, is as it was: that repeats there.
    far = Typist(s, 60, 800)
    assert [d["repeat"] for d in s.cmd("devices")["devices"] if d["kind"] == "keyboard"] == [20, 25]
    far.line.close()

    def written(seconds):
        """How many letters come of it, in the field that is there to try it in."""
        page(s)
        click_row(s, "try")
        keys.down("a")
        time.sleep(seconds)
        keys.up("a")
        return len(sheet_row(s, "try")["value"])

    slow = written(1.2)
    assert 8 <= slow <= 22, slow  # (20 would be all of them)
    s.cmd("set", "keyboard_repeat", "80")
    fast = written(1.2)
    assert fast > slow * 1.5, (slow, fast)
    assert sheet_row(s, "repeat")["value"] == "80 a second" and sheet_row(s, "repeat")["pick"] == ""
    s.cmd("key", 1, "Escape")
    page(s)
    press(s, "repeat", "Off")
    assert written(0.7) == 1 and kept(s)["keyboard_repeat"] == "off"
    s.cmd("launcher", 1, "close")
    keys.tap("a")
    wait_for(lambda: told() == "repeats 0 200", "the app to hear of it")
    for wrong in (("keyboard_repeat", "often"), ("keyboard_repeat", "1000"), ("keyboard_delay", "0"),
                  ("keyboard_delay", "soon")):
        assert refused(s, "set", *wrong), wrong
    s.alive()


test_key_repeat.env = LOCAL


def writes(s, keys, path):
    """What comes of the key that has a Y on it, in a terminal."""
    keys.tap("y")
    keys.tap("enter")
    try:
        return wait_for(lambda: open(path).read().splitlines()[writes.seen:], "a line in the terminal")[0]
    finally:
        writes.seen += 1


def test_layouts_reach_every_keyboard(s):
    """More layouts are there at once, on what is plugged in, on what is plugged in later, and
    on what a program types with. Which one a keyboard is at is its own affair."""
    path = os.path.join(s.dir, "letters")
    writes.seen = 0
    s.cmd("move", 1, 400, 350)
    s.terminal(1, path)
    time.sleep(0.5)
    one = Keys(s, "One Keyboard", 1)
    assert writes(s, one, path) == "y"
    # Changing how fast a key repeats leaves Caps Lock on.
    one.tap("caps")
    for key, value in (("keyboard_repeat", "20"), ("keyboard_delay", "200")):
        s.cmd("set", key, value)
        assert writes(s, one, path) == "Y", key
    one.tap("caps")
    # What does not exist is refused, and changes nothing.
    for wrong in (("keyboard_layout", "xx"), ("keyboard_layout", "us,../../x"), ("keyboard_variant", "nonsense")):
        assert refused(s, "set", *wrong), wrong
    assert one.now()["layouts"] == ["us"] and "keyboard_layout" not in kept(s)

    s.cmd("set", "keyboard_layout", "us,de,gr")
    assert (one.now()["layouts"], one.now()["layout"]) == (["us", "de", "gr"], "us")
    assert writes(s, one, path) == "y"
    one.tap("alt+shift+space")
    assert one.now()["layout"] == "de" and writes(s, one, path) == "z"
    one.tap("alt+shift+space")
    assert writes(s, one, path) == "υ"
    # Another keyboard is at the first one, and so is what a program types.
    two = Keys(s, "Two Keyboard", 2)
    assert (two.now()["layouts"], two.now()["layout"]) == (["us", "de", "gr"], "us")
    assert writes(s, two, path) == "y" and writes(s, one, path) == "υ"
    s.cmd("key", 1, "y"), s.cmd("key", 1, "Return")
    writes.seen += 1
    s.type(1, "yγz\n")  # (each letter with the layout that has it)
    expect_file(path, "y\nY\nY\ny\nz\nυ\ny\nυ\ny\nyγz\n")
    writes.seen += 1
    assert writes(s, one, path) == "υ" and one.now()["layout"] == "gr"
    # Others are chosen: it stays at the one it was at if that is there still.
    s.cmd("set", "keyboard_layout", "gr,us")
    assert (one.now()["layout"], two.now()["layout"]) == ("gr", "us")
    assert writes(s, one, path) == "υ" and writes(s, two, path) == "y"
    s.cmd("device", one.now()["id"], "layout", "next")
    assert writes(s, one, path) == "y"
    for name, then in (("gr", "gr"), ("2", "us"), ("next", "gr")):
        s.cmd("device", one.now()["id"], "layout", name)
        assert one.now()["layout"] == then, name
    assert refused(s, "device", one.now()["id"], "layout", "de")
    # With only one, the keys for the next are the app's again.
    s.cmd("set", "keyboard_layout", "de")
    app = Told(s, 1)
    app.new("one")
    app.do("keys", "-")
    one.tap("alt+shift+space")
    wait_for(lambda: any(line.split()[2] == "57" for line in app.heard("struck")), "the space bar")
    s.alive()


test_layouts_reach_every_keyboard.env = LOCAL


def test_layouts_are_kept(s):
    """What is chosen comes before the config file, and what the environment says before both. A
    layout that is not there leaves a keyboard that types."""
    env = {**LOCAL, "XKB_DEFAULT_LAYOUT": None}
    keys = Keys(s)
    assert keys.now()["layouts"] == ["us", "fr"], keys.now()
    page(s)
    click_row(s, "layout-2", part="tail")
    assert keys.now()["layouts"] == ["us"]
    press(s, "caps", "Escape")
    # (What the page does not know of stays as it is.)
    assert kept(s)["keyboard_options"] == "altwin:menu_win,caps:escape", kept(s)
    settings = "".join(f"{k} = {v}\n" for k, v in kept(s).items())
    config = "keyboard_layout = de\nkeyboard_options = caps:none\n"
    for more, layouts, caps in (({}, ["us"], "Escape"),
                                ({"XKB_DEFAULT_LAYOUT": "gr,us"}, ["gr", "us"], "Escape"),
                                ({"XKB_DEFAULT_LAYOUT": "nowhere"}, ["us"], "Escape"),
                                ({"XKB_DEFAULT_LAYOUT": "us", "XKB_DEFAULT_VARIANT": "nowhere"}, ["us"], "Escape")):
        q = Session("layouts-are-kept-again", env={**env, **more}, config=config, settings=settings)
        try:
            again = Keys(q)
            assert again.now()["layouts"] == layouts, (more, again.now())
            page(q)
            assert sheet_row(q, "caps")["pick"] == caps, sheet_row(q, "caps")
            q.alive()
        finally:
            q.close()


test_layouts_are_kept.env = LOCAL
test_layouts_are_kept.config = "keyboard_layout = us,fr\nkeyboard_options = altwin:menu_win\n"


def test_shortcuts_with_a_greek_keyboard(s):
    """With letters that are not ours, Ctrl or Command and a key is the shortcut that an American
    keyboard has there: qoo's own, and those of an app, which is told of a layout that has it."""
    said = os.path.join(s.dir, "said")
    keys = Keys(s)
    app = Told(s, 1)
    app.new("one")
    app.do("keys", "-")
    keys.tap("a")
    wait_for(lambda: len(app.heard("struck")) >= 2, "the first key")
    app.listen()
    keys.tap("ctrl+c")
    wait_for(lambda: len(app.heard("struck")) >= 4, "the keys")
    assert app.heard("layout") == ["layout 1", "layout 0"], app.said()  # (ours, behind it; and back)
    assert app.heard("struck")[1] == "struck one 46 down 4", app.heard("struck")
    # Alt alone opens a menu by its own letter: that is Greek, in a Greek app.
    app.listen()
    keys.tap("alt+e")
    wait_for(lambda: len(app.heard("struck")) >= 4, "those keys")
    assert not app.heard("layout"), app.heard("layout")

    for style, copy, close in (("qoo", None, "alt+q"), ("mac", "super+c", "super+w")):
        s.cmd("person", person(s, 1), "shortcuts", style)
        for name in (said, said + ".end"):
            if os.path.exists(name):
                os.unlink(name)
        window = s.spawn_window(1, f"""foot -T real sh -c 'trap "echo ended > {said}.end" INT; cat > {said}; sleep 1000'""")["id"]
        wait_for(lambda: s.cursors()[1]["focus"] == window, "it to be in the terminal")
        time.sleep(0.5)
        keys.tap("a")
        keys.tap("enter")
        expect_file(said, "α\n")
        app.do("copy", "one", "copied", "text/plain,UTF8_STRING")
        if copy:  # (nothing is selected there: it is not to end what runs, as Ctrl+C would)
            keys.tap(copy)
            keys.tap("a")
            keys.tap("enter")
            expect_file(said, "α\nα\n")
            assert not os.path.exists(said + ".end")
        keys.tap("ctrl+c")
        wait_for(lambda: os.path.exists(said + ".end"), f"Ctrl+C to end it ({style})")
        keys.tap(close)
        wait_for(lambda: window not in s.windows(), f"{close} to close it, in Greek")
    s.alive()


test_shortcuts_with_a_greek_keyboard.env = {**LOCAL, "XKB_DEFAULT_LAYOUT": "gr"}


def test_copy_with_a_greek_keyboard(s):
    """Command+C copies in Greek, too: what is selected in one terminal is typed in the other."""
    keys = Keys(s)
    # (What an app has copied for Ctrl+C is asked for at once, in case the app is closed then.)
    app = Told(s, 1)
    window = app.new("from")
    s.cmd("focus", 1, window)
    keys.tap("ctrl+c")
    app.do("copy", "from", "complete", "text/plain,UTF8_STRING", "once")
    wait_for(lambda: window not in s.windows(), "that app to hand it over and end")
    assert s.q.cmd("clip", 1) == {"ok": True, "text": "complete"}
    s.cmd("person", person(s, 1), "shortcuts", "mac")
    said = os.path.join(s.dir, "said")
    first = s.spawn_window(1, "foot -T first sh -c 'printf copyme; sleep 1000'")
    time.sleep(0.6)
    box = s.windows()[first["id"]]["content"]
    for _ in range(2):  # (a double click takes the word)
        s.cmd("click", 1, box["x"] + 12, box["y"] + 10)
    keys.tap("super+c")
    time.sleep(0.2)
    s.spawn_window(1, f"foot -T second sh -c 'cat > {said}'")
    time.sleep(0.6)
    keys.tap("super+v")
    keys.tap("enter")
    expect_file(said, "copyme\n")
    s.alive()


test_copy_with_a_greek_keyboard.env = {**LOCAL, "XKB_DEFAULT_LAYOUT": "gr"}


def sign(s, cursor=None):
    items = s.cmd("panel", *([cursor] if cursor else []))["items"]
    return next((i for i in items if i["kind"] == "layout"), None)


def drawn(s, label):
    """What the sign looks like, and not only what it is said to be."""
    at = sign(s)
    with Image.open(s.screenshot(label)) as image:
        return image.convert("RGB").crop((at["x"], at["y"], at["x"] + at["width"], at["y"] + at["height"])).tobytes()


def test_layout_sign(s):
    """With more than one layout the bar says which one somebody types with. A click is the next
    one, of their own keyboard."""
    keys = Keys(s, "One Keyboard", 1)
    keys.tap("shift")
    assert sign(s) is None
    s.cmd("set", "keyboard_layout", "us,gr")
    wait_for(lambda: sign(s), "the sign")
    assert sign(s)["says"] == "US" and not sign(s)["differ"]
    american = drawn(s, "one")
    keys.tap("alt+shift+space")
    assert sign(s)["says"] == "GR" and keys.now()["layout"] == "gr"
    wait_for(lambda: drawn(s, "greek") != american, "it to look different")
    at = panel_item(s, "layout")
    s.cmd("move", 1, *at)
    time.sleep(0.7)
    s.screenshot("tip")
    s.cmd("click", 1, *at)
    assert sign(s)["says"] == "US" and keys.now()["layout"] == "us"
    # Somebody else beside them, with their own mouse and keys: it goes by who typed last.
    two = s.new_cursor("Two")
    more = Keys(s, "Two Keyboard", 2)
    more.tap("shift")
    s.cmd("attach", more.now()["id"], two)
    more.tap("alt+shift+space")
    assert more.now()["layout"] == "gr" and keys.now()["layout"] == "us"
    assert sign(s)["says"] == "GR" and sign(s)["differ"], sign(s)
    s.screenshot("two")
    keys.tap("shift")
    wait_for(lambda: sign(s)["says"] == "US", "it to go by the other one")
    s.cmd("click", two, *at)
    assert (keys.now()["layout"], more.now()["layout"]) == ("us", "us") and not sign(s)["differ"]
    # Two of one country have numbers, and the right button leads to the page.
    s.cmd("set", "keyboard_variant", ",polytonic")
    s.cmd("set", "keyboard_layout", "gr,gr")
    assert keys.now()["layouts"] == ["gr", "gr(polytonic)"] and sign(s)["says"] in ("GR1", "GR2")
    s.cmd("move", 1, *panel_item(s, "layout"))
    s.cmd("button", 1, "right")
    assert sheet(s)["page"] == "input"
    s.cmd("launcher", 1, "close")
    # An agent has no keyboard, and turns nobody's.
    lent = s.cmd("share", "new", "bot")["share"]["cursor"]
    was = keys.now()["layout"], more.now()["layout"]
    s.cmd("click", lent, *panel_item(s, "layout"))
    assert (keys.now()["layout"], more.now()["layout"]) == was
    # On a narrow bar it is in the list of desktops.
    s.cmd("output", screen_name(s), "mode", "600x500")
    wait_for(lambda: sign(s) is None, "the bar to be a narrow one")
    s.cmd("click", 1, *panel_item(s, "desktops", 1))
    row = sheet_row(s, "layout")
    before = row["value"]
    s.screenshot("list")
    click_row(s, "layout")
    wait_for(lambda: sheet_row(s, "layout")["value"] != before, "the next one")
    s.alive()


test_layout_sign.env = LOCAL


def test_choosing_layouts(s):
    """A layout is found by its country or language, and the options are one of each kind."""
    keys = Keys(s)
    keys.tap("shift")
    key = lambda name: s.cmd("key", 1, name)
    options = lambda: kept(s).get("keyboard_options", "")
    rows = page(s)
    assert "switch" not in rows and rows["layout-1"]["label"] == "English (US)", rows["layout-1"]
    click_row(s, "layout-add")
    now = sheet(s)
    assert selected(s) == "find" and len(now["rows"]) > 40 and "more" in now["rows"][-1]["label"]
    names = [r["label"] for r in now["rows"] if r["id"].startswith("add-")]
    assert names == sorted(names, key=str.lower) and "Albanian" in names[:3], names[:5]
    s.screenshot("list")
    s.type(1, "gree")
    found = [r for r in sheet(s)["rows"] if r["id"].startswith("add-")]
    assert found[0]["id"] == "add-gr" and any(r["id"] == "add-gr(polytonic)" for r in found), found
    s.screenshot("found")
    s.type(1, "zzz")
    assert not [r for r in sheet(s)["rows"] if r["id"].startswith("add-")]
    # Escape takes back what was typed, and only then the list.
    key("Escape")
    assert sheet_row(s, "find")["value"] == "" and sheet(s)["page"] == "input"
    s.type(1, "gree\n")
    assert keys.now()["layouts"] == ["us", "gr"] and sheet_row(s, "layout-2")["label"] == "Greek"
    assert kept(s)["keyboard_layout"] == "us,gr", kept(s)
    s.screenshot("two")
    click_row(s, "layout-add")
    s.type(1, "gree")
    assert not sheet_row(s, "add-gr")["enabled"]
    click_row(s, "add-gr(polytonic)")
    assert keys.now()["layouts"] == ["us", "gr", "gr(polytonic)"]
    assert (kept(s)["keyboard_layout"], kept(s)["keyboard_variant"]) == ("us,gr,gr", ",,polytonic")
    # The one in use is marked, and a click is to use another.
    assert sheet_row(s, "layout-1")["on"] and not sheet_row(s, "layout-2")["on"]
    click_row(s, "layout-2")
    assert keys.now()["layout"] == "gr" and sheet_row(s, "layout-2")["on"]
    click_row(s, "layout-3", part="tail")
    assert keys.now()["layouts"] == ["us", "gr"] and keys.now()["layout"] == "gr"
    assert kept(s)["keyboard_variant"] == "", kept(s)

    # One option of each kind, and Caps Lock does one thing.
    press(s, "switch", "Ctrl+Space")
    press(s, "compose", "Right Alt")
    press(s, "caps", "Ctrl")
    assert options() == "grp:ctrl_space_toggle,compose:ralt,ctrl:nocaps", options()
    keys.tap("ctrl+space")
    assert keys.now()["layout"] == "us"
    press(s, "switch", "Caps Lock")
    assert options() == "compose:ralt,grp:caps_toggle", options()
    assert sheet_row(s, "caps")["pick"] == "" and "next layout" in sheet_row(s, "caps")["value"]
    keys.key(58, 1), keys.key(58, 0), keys.sync()
    assert keys.now()["layout"] == "gr"
    press(s, "caps", "Off")
    assert options() == "compose:ralt,caps:none"
    press(s, "compose", "Off")
    press(s, "caps", "Caps Lock")
    assert options() == "", options()
    # The words are those of their keyboard.
    s.cmd("person", person(s, 1), "shortcuts", "mac")
    page(s)
    assert [c["name"] for c in sheet_row(s, "compose")["cells"]][1:3] == ["Right Option", "Right Cmd"]
    assert "Ctrl+Cmd+Shift+Space" in " ".join(r["label"] for r in sheet(s)["rows"])
    s.screenshot("mac")
    keys.tap("ctrl+super+shift+space")
    assert keys.now()["layout"] == "us"
    keys.tap("ctrl+alt+space")
    assert keys.now()["layout"] == "gr"
    # Once is once, also where that has the other keys in it that were chosen.
    press(s, "switch", "Ctrl+Space")
    for chord in ("ctrl+alt+space", "ctrl+space", "ctrl+super+shift+space"):
        was = keys.now()["layout"]
        keys.tap(chord)
        assert keys.now()["layout"] != was, chord
    s.cmd("person", person(s, 1), "shortcuts", "qoo")
    page(s)
    press(s, "switch", "Alt+Shift")
    for chord in ("alt+shift", "alt+shift+space"):
        was = keys.now()["layout"]
        keys.tap(chord)
        assert keys.now()["layout"] != was, chord
    # With no layout of ours among them, there is one more behind them, and it is never the next.
    s.cmd("set", "keyboard_layout", "gr,ru")
    now = [keys.now()["layout"]]
    for _ in range(4):
        keys.tap("alt+shift")
        now.append(keys.now()["layout"])
        assert keys.now()["writes"] == {"gr": "Greek", "ru": "Russian"}[now[-1]], keys.now()
    assert now in (["gr", "ru"] * 2 + ["gr"], ["ru", "gr"] * 2 + ["ru"]), now
    s.alive()


test_choosing_layouts.env = LOCAL


def test_who_sets_the_keyboard(s):
    """What is plugged into this machine is an admin's to set. Who types on another computer
    says what is on the keys there, and nothing else."""
    keys = Keys(s)
    keys.tap("shift")
    mouse = plugged(s, "Plain Mouse", 2)
    robin = s.new_cursor("Robin")
    no_admin(s, robin)
    s.cmd("sheet", robin, "settings", "input")
    assert sheet(s, robin)["page"] == "qooers" and \
        "input" not in [p["id"] for p in sheet(s, robin)["pages"]]
    s.cmd("launcher", robin, "close")

    alex = Own(s, "Alex")
    rows = page(s, alex.cursor)
    assert set(rows) == {"trying", "mine-add"}, list(rows)
    path = os.path.join(s.dir, "alex")
    window = s.spawn_window(alex.cursor, f"foot -T alexs sh -c 'cat > {path}'")
    s.cmd("launcher", alex.cursor, "close")
    typist = Typist(s, own=alex)
    s.cmd("focus", alex.cursor, window["id"])
    time.sleep(0.5)
    typist.tap("y")
    typist.tap("enter")
    expect_file(path, "y\n")  # (the American keyboard that their viewer takes it for)
    page(s, alex.cursor)
    click_row(s, "mine-add", alex.cursor)
    s.type(alex.cursor, "german\n")
    assert next(p for p in s.cmd("people")["people"] if p["id"] == alex.who)["layouts"] == "de"
    alex.picture().save(s.screenshot("own"))
    s.cmd("launcher", alex.cursor, "close")
    typist.tap("y")
    typist.tap("shift+y")
    typist.tap("enter")
    expect_file(path, "y\nzZ\n")
    assert keys.now()["layouts"] == ["us"] and "keyboard_layout" not in kept(s)
    # Two of them: their own bar says which, and the monitor's says nothing.
    s.cmd("person", alex.who, "layouts", "de,gr")
    wait_for(lambda: sign(s, alex.cursor), "the sign in their own bar")
    assert sign(s, alex.cursor)["says"] == "DE" and sign(s) is None
    typist.tap("alt+shift+space")
    assert sign(s, alex.cursor)["says"] == "GR"
    typist.tap("y")
    typist.tap("enter")
    expect_file(path, "y\nzZ\nυ\n")
    assert refused(s, "person", alex.who, "layouts", "nowhere")
    # For the next time, too.
    assert "=de,gr" in kept(s).get("person_layouts", ""), kept(s)
    s.cmd("person", alex.who, "shortcuts", "mac")
    settings = "".join(f"{k} = {v}\n" for k, v in kept(s).items())
    again = Session("own-keyboard-again", settings=settings)
    try:
        saved = next(p for p in again.cmd("people")["people"] if p["name"] == "Alex")
        assert (saved["layouts"], saved["shortcuts"]) == ("de,gr", "mac"), saved
    finally:
        again.close()
    s.cmd("person", alex.who, "shortcuts", "default")
    assert "shortcut_styles" not in kept(s) and "=de,gr" in kept(s)["person_layouts"]
    # As their viewer has it, again.
    s.cmd("person", alex.who, "layouts", "default")
    typist.tap("y")
    typist.tap("enter")
    expect_file(path, "y\nzZ\nυ\ny\n")
    wait_for(lambda: sign(s, alex.cursor) is None, "that sign to go")
    assert "person_layouts" not in kept(s)
    # An admin elsewhere has both.
    s.cmd("person", alex.who, "admin", "on")
    rows = page(s, alex.cursor)
    assert {"mine-add", "layout-1", "caps", f"mouse-{device(s, 'Mouse')['id']}"} <= set(rows), list(rows)
    assert mouse.sync()
    s.alive()


test_who_sets_the_keyboard.env = LOCAL


def test_layout_while_locked(s):
    """A password can need another layout than the one in use."""
    keys = Keys(s)
    keys.tap("alt+shift+space")
    assert keys.now()["layout"] == "gr"
    s.cmd("lock")
    s.screenshot("greek")
    for name in ("p", "w", "enter"):
        keys.tap(name)
    time.sleep(0.2)
    assert s.cmd("locked")["locked"]
    keys.tap("alt+shift+space")
    assert keys.now()["layout"] == "us" and s.cmd("locked")["entered"] == 0
    s.screenshot("american")
    for name in ("p", "w", "enter"):
        keys.tap(name)
    wait_for(lambda: not s.cmd("locked")["locked"], "it to open")
    s.alive()


test_layout_while_locked.env = {**LOCAL, "XKB_DEFAULT_LAYOUT": "us,gr", "QOO_LOCK_PASSWORD": "pw"}


def test_settings_have_room_for_all_pages(s):
    """There are eight of them, on a monitor and on a phone however it is held."""
    keys, pad = Keys(s), plugged(s, "Plain Touchpad", 1)
    keys.tap("shift")
    s.cmd("set", "keyboard_layout", "us,gr")
    for style in ("qoo", "mac"):
        s.cmd("person", person(s, 1), "shortcuts", style)
        for size in ("1600x900", "390x750", "750x330", "390x320", "640x330"):
            s.cmd("output", screen_name(s), "mode", size)
            page(s)
            now = sheet(s)
            assert len(now["pages"]) == 8
            names = [p["id"] for p in now["pages"]]
            assert names.index("input") == names.index("screens") + 1, names
            for i, p in enumerate(now["pages"]):
                assert p["height"] >= (32 if size == "1600x900" else 36), (size, p)  # (a finger)
                assert now["x"] <= p["x"] and p["x"] + p["width"] <= now["x"] + now["width"], (size, p)
                assert now["y"] <= p["y"] and p["y"] + p["height"] <= now["y"] + now["height"], (size, p)
                assert all(p["x"] + p["width"] <= o["x"] or o["x"] + o["width"] <= p["x"] or
                           p["y"] + p["height"] <= o["y"] or o["y"] + o["height"] <= p["y"]
                           for o in now["pages"][i + 1:]), (size, p)
            assert [r for r in now["rows"] if r["visible"]], size
            s.screenshot(f"{style}-{size}")
            row_in_view(s, "caps")
            s.screenshot(f"{style}-{size}-keys")
            row_in_view(s, "try")
            s.screenshot(f"{style}-{size}-end")
            click_row(s, f"mouse-{device(s, 'Touchpad')['id']}")
            s.screenshot(f"{style}-{size}-touchpad")
            for name in ("natural", "click", "left"):  # (by the keys: all of it comes into sight)
                for _ in range(12):
                    if selected(s) == name:
                        break
                    s.cmd("key", 1, "Down")
                assert sheet_row(s, name)["visible"], (size, name, selected(s))
            s.screenshot(f"{style}-{size}-touchpad-end")
            s.cmd("launcher", 1, "close")
    s.cmd("output", screen_name(s), "mode", "1600x1000", "scale", "2")
    page(s)
    s.screenshot("scale-2")
    assert pad.sync()
    s.alive()


test_settings_have_room_for_all_pages.env = LOCAL
