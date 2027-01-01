"""Window placement, controls, activation and dialogs."""
import contextlib
import json
import os
import select
import tempfile
import time

from support import (
    qooctl, wait_for, read, expect_file, inside, panel_item, sheet, sheet_row, person, pick, click_row,
    right_click, desktop_names, frame_of, panel_windows, arrange_and_carry, drawing_and_palette,
    desktops, near, shot_image, Reopening, put, settled, look, lend, screen_name, Told, titled, usable,
    refused, level, Own, tap, in_picture, own_bar, wait_for_home_size, running, stopped, shared_start,
)


def test_new_windows_at_an_edge(s):
    """At the bottom right the usual cascade would put every window in the same place."""
    area = s.outputs()["HEADLESS-1"]["usable"]
    right, bottom = area["x"] + area["width"], area["y"] + area["height"]
    s.cmd("move", 1, right - 1, bottom - 1)
    app = Told(s, 1)
    ids = [app.new(f"SSD-{i}") for i in range(7)]
    windows = s.windows()
    s.screenshot("stack")
    places = {(windows[i]["x"], windows[i]["y"]) for i in ids}
    assert len(places) == len(ids), places
    for i in ids:
        w = windows[i]
        assert area["x"] <= w["x"] <= right - w["width"], w
        assert area["y"] <= w["y"] <= bottom - w["height"], w
    assert s.cursors()[1]["focus"] == ids[-1]
    s.alive()


def test_opens_as_it_asks(s):
    """An app that was maximized when it was closed asks for that before its window is
    there. It gets it, and has its own size when it is restored. One that is to start in
    the panel is there, and nobody's keys go to it. An infinite desktop has nothing to
    fill, so what opens there is as large as it is."""
    area = s.outputs()["HEADLESS-1"]["usable"]
    s.cmd("move", 1, 800, 450)
    app = Told(s, 1)
    box = lambda i: {k: s.windows()[i][k] for k in ("x", "y", "width", "height")}

    window = app.new("SSD-large", "first=max", "size=640x400")
    wait_for(lambda: box(window) == {k: area[k] for k in box(window)}, "it to fill the screen")
    w = s.windows()[window]
    assert w["tile"] == "maximized" and w["focused_by"] == [1], w
    s.cmd("tile", window, "none")
    wait_for(lambda: s.windows()[window]["content"]["width"] == 640 and
             s.windows()[window]["content"]["height"] == 400, "its own size")
    assert s.windows()[window]["tile"] == "none"

    # In the panel, and the keys are where they were.
    small = app.new("SSD-small", "first=min")
    w = s.windows()[small]
    assert w["minimized"] and not w["visible"] and not w["focused_by"], w
    assert s.cursors()[1]["focus"] == window
    s.cmd("move", 1, *panel_item(s, "window", small))
    s.cmd("button", 1, "left")
    assert s.cursors()[1]["focus"] == small and not s.windows()[small]["minimized"]

    # (A real one.)
    foot = s.spawn_window(1, "foot --maximized sh -c 'sleep 1000'")["id"]
    wait_for(lambda: s.windows()[foot]["tile"] == "maximized" and
             box(foot)["width"] == area["width"], "a terminal to open maximized")

    s.cmd("desktop-infinite", "HEADLESS-1", 2, "on")
    s.cmd("desktop", 1, 2)
    free = app.new("SSD-free", "first=max", "size=640x400")
    time.sleep(0.3)
    w = s.windows()[free]
    assert w["tile"] == "none" and (w["content"]["width"], w["content"]["height"]) == (640, 400), w
    s.alive()


def test_an_app_knows_how_much_room_there_is(s):
    """Before its window is there an app hears how large that can be, on the screen where
    it will be. So one that would like more opens a window that fits, frame and all, and
    is not made smaller afterwards. It hears of it again when that is something else."""
    area = s.outputs()["HEADLESS-1"]["usable"]
    other = s.cmd("output-add", "1024x600")["name"]
    small = s.outputs()[other]["usable"]
    s.cmd("move", 1, 800, 450)
    app = Told(s, 1)
    said = lambda *kinds: [line for line in app.said() if line.split()[0] in kinds]
    inner = lambda a: (a["width"] - 6, a["height"] - 34)
    huge = app.new("SSD-huge", "size=4000x3000x")
    time.sleep(0.3)
    w, h = inner(area)
    # (And then what it has: the keys. It never hears of another size.)
    assert said("most", "size")[:2] == [f"most SSD-huge {w} {h}", "size SSD-huge 0 0"], said("most", "size")
    assert said("most") == [f"most SSD-huge {w} {h}"]
    assert all(line == "size SSD-huge 0 0" for line in said("size")), said("size")
    box = s.windows()[huge]
    assert {k: box[k] for k in area} == area, box

    # A plain one has no title bar: there is that much more.
    app.new("plain")
    assert said("most")[-1] == f"most plain {w} {area['height'] - 6}", said("most")

    # On the smaller screen, and what a window there asks from anywhere.
    s.cmd("move", 1, 2000, 300)
    there = app.new("SSD-there", "size=4000x3000x")
    w, h = inner(small)
    assert said("most")[-1] == f"most SSD-there {w} {h}", said("most")
    box = s.windows()[there]
    assert box["output"] == other and {k: box[k] for k in small} == small, box
    s.cmd("move", 1, 800, 450)
    app.new("SSD-asks", "SSD-there")
    assert said("most")[-1] == f"most SSD-asks {w} {h}", said("most")

    app.listen()
    s.cmd("send", there, "screen", "HEADLESS-1")
    wait_for(lambda: app.heard("most") == ["most SSD-there %d %d" % inner(area)], "it to hear of the other one")
    s.alive()


def comes_out(app, name, *words):
    """Have a menu come out, or somewhere else: its place in the window, and its size."""
    app.do(*words)
    return [int(n) for n in wait_for(lambda: app.heard("popup"), f"{name}")[-1].split()[2:]]


def test_a_menu_stays_in_sight(s):
    """It comes out where the app wants it, or as near to that as there is room, on the
    screen that place is on. The same when the app has it somewhere else, or larger,
    while it is there. A shadow that the app draws around its window is no part of that."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    notes = app.new("SSD-notes", "size=500x400")
    put(s, notes, 1090, 480)
    at = lambda window=notes: s.windows()[window]["content"]
    edge = lambda m: (at()["x"] + m[0] + m[2], at()["y"] + m[1] + m[3])
    assert comes_out(app, "a menu", "menu", "pop", "SSD-notes", "at=20,30", "size=100x80") == [21, 31, 100, 80]
    s.screenshot("free")
    # It has grown, as a list does while somebody types: then it moves up.
    long = comes_out(app, "a longer one", "menu-to", "pop", 7, 450, 300, 200, 420)
    assert app.heard("repositioned") == ["repositioned pop 7"]
    assert long[2:] == [200, 420] and edge(long) == (1600, 900), (long, at())
    s.screenshot("moved")
    app.do("hide", "pop")

    # The app draws a shadow of 30 points itself.
    app.do("geometry", "SSD-notes", 30, 30, 440, 340)
    wait_for(lambda: at()["width"] == 440, "the window to be less than its surface")
    corner = comes_out(app, "a menu at the edge", "menu", "far", "SSD-notes", "at=430,330", "size=200x300")
    assert edge(corner) == (1600, 900), (corner, at())
    app.do("hide", "far")

    # Half of the window is on the next screen, which is not as high.
    s.cmd("output-add", "1024x600")
    put(s, notes, 1400, 250)
    beside = comes_out(app, "a menu there", "menu", "next", "SSD-notes", "at=350,280", "size=300x200")
    assert beside[0] == 351 and edge(beside)[1] == 600, (beside, at())

    # The same for what comes out of another program's bar, at the foot of the screen.
    s.cmd("move", 1, 700, 450)
    app.do("panel", "bar", "top")
    up = comes_out(app, "a menu of the bar", "menu", "tray", "bar", "at=20,150", "size=100x120")
    assert up == [21, 80, 100, 120], up
    up = comes_out(app, "a longer one", "menu-to", "tray", 8, 20, 150, 100, 420)
    assert up == [21, -220, 100, 420], up
    s.alive()


def test_a_menu_closes_under_the_pointer(s):
    """Escape, say, and the hand keeps still. What is under the pointer now hears that it is
    there, and where, and the wheel turns that. Somebody else's pointer, resting in the same
    app, has no part in it."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    page, other = app.new("SSD-page", "size=500x400"), Told(s, 1, "other")
    back = other.new("SSD-back", "size=500x400")
    s.cmd("place", page, 200, 200)
    s.cmd("place", back, 740, 200)
    c = s.windows()[page]["content"]
    two = s.cmd("cursor-new", "two")["cursor"]["id"]
    s.cmd("move", two, c["x"] + 400, c["y"] + 350)

    def goes(menu, how, place, under, said, spot):
        s.cmd("move", 1, c["x"] + 300, c["y"] + 300)
        app.listen()
        s.cmd("move", 1, *place)
        s.cmd("move-rel", 1, 1, 0)
        wait_for(lambda: app.heard("enter")[-1:] == [f"enter {menu}"], f"the pointer in {menu}")
        said.listen()
        app.do(how, menu)
        heard = said.heard("leave", "enter", "came")
        assert heard == ([f"leave {menu}"] if said is app else []) + [f"enter {under}", f"came {under} {spot[0]} {spot[1]}"], (how, heard)
        said.listen()
        s.cmd("scroll", 1, 1)
        wait_for(lambda: said.heard("scroll") == [f"scroll {under}"], "the wheel")

    inside = (c["x"] + 60, c["y"] + 70)
    for how in ("hide", "shut"):
        app.do("menu", how + "-1", "SSD-page", "at=20,30", "size=100x80")
        goes(how + "-1", how, inside, "SSD-page", app, (61, 70))
    # One that has all the keys.
    s.cmd("click", 1, *inside)
    app.do("menu", "keys", "SSD-page")
    goes("keys", "shut", (c["x"] + 40, c["y"] + 40), "SSD-page", app, (41, 40))
    # One of a menu, and then that.
    app.do("menu", "first", "SSD-page", "at=20,30", "size=100x80")
    app.do("menu", "second", "first", "at=20,20", "size=100x80")
    goes("second", "shut", inside, "first", app, (40, 39))
    goes("first", "shut", inside, "SSD-page", app, (61, 70))
    # It hangs out over another app.
    b = s.windows()[back]["content"]
    app.do("menu", "wide", "SSD-page", "at=450,30", "size=300x80")
    at = (b["x"] + 40, c["y"] + 60)
    goes("wide", "shut", at, "SSD-back", other, (41, at[1] - b["y"]))
    # What comes out of another program's bar.
    app.do("panel", "bar", "top")
    bar = s.cmd("layers")["layers"][0]
    app.do("menu", "tray", "bar", "at=20,150", "size=100x120")
    goes("tray", "shut", (bar["x"] + 60, bar["y"] + 100), "bar", app, (61, 100))

    # A button is still down on it: that comes up nowhere else.
    s.cmd("move", 1, *inside)
    app.do("menu", "held", "SSD-page", "at=20,30", "size=100x80")
    s.cmd("move-rel", 1, 1, 0)
    app.listen()
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: app.heard("button") == ["button held down"], "the button in the menu")
    app.do("shut", "held")
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: app.heard("enter") == ["enter SSD-page"], "the pointer in the window")
    assert not app.heard("button"), app.heard("button")
    s.alive()


def test_a_menu_on_a_screen_of_ones_own(s):
    """There is as much room for it there as that screen has, not the monitor. On an
    infinite desktop it is by its window, however far away that is."""
    alex = Own(s, "Alex", "1000x600", home=True)
    s.cmd("desktop-infinite", f"home:{alex.who}", 1, "off")
    wait_for_home_size(s, alex.who, 1000, 600)
    app = Told(s, alex.cursor)
    page = app.new("SSD-page", "size=900x500")
    w = s.windows()[page]["content"]
    menu = comes_out(app, "a menu", "menu", "pop", "SSD-page", "at=850,450", "size=200x300")
    assert w["x"] + menu[0] + menu[2] == 1000 and w["y"] + menu[1] + menu[3] == 600, (menu, w)

    kim = Own(s, "Kim", "1000x700")
    s.cmd("desktop-infinite", "HEADLESS-1", 2, "on")
    kim.cmd("desktop", 2)
    look(s, kim.cursor, "pan", 5000, 3000)
    app = Told(s, kim.cursor)
    far = app.new("SSD-far", "size=360x300")
    w = s.windows()[far]["content"]
    menu = comes_out(app, "a menu", "menu", "pop", "SSD-far", "at=20,30", "size=200x100")
    assert menu == [21, 31, 200, 100], (menu, w)
    s.alive()


def inner(s, window):
    """How large what its app draws is, on an ordinary desktop."""
    w = s.windows()[window]["content"]
    return w["width"], w["height"]


def test_an_app_opens_as_large_as_it_was(s):
    """A window that was made larger, or filled the screen, comes back like that: where
    it is asked for, not where it was. An app with a size of its own in mind has that,
    and what comes beside a window, asks something or is an agent's is no matter here."""
    kept = os.path.join(s.dir, ".config", "qoo", "settings.sizes")
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)

    def opens(name, *more, size, tile="none", to=app, restored=False):
        window = to.new(name, *more)
        if restored:
            wait_for(lambda: (*inner(s, window), s.windows()[window]["tile"]) == (*size, tile),
                     f"{name} to come back at {size}, {tile}")
        else:
            time.sleep(0.4)  # no saved size should arrive after the window opens
        assert (*inner(s, window), s.windows()[window]["tile"]) == (*size, tile), s.windows()[window]
        return window
    # Nobody has done anything to it: there is nothing to keep.
    opens("SSD-a", size=(300, 200))
    app.do("hide", "SSD-a")
    b = opens("SSD-b", size=(300, 200))
    w = s.windows()[b]
    corner = w["x"] + w["width"] - 1, w["y"] + w["height"] - 1
    s.cmd("drag", 1, *corner, corner[0] + 220, corner[1] + 160)
    wait_for(lambda: inner(s, b) == (520, 360), "it to be larger")
    # Another one beside it is as large as its app wants. And so is a dialog.
    opens("SSD-c", size=(300, 200))
    app.do("hide", "SSD-c")
    opens("SSD-asks", "SSD-b", size=(300, 200))
    app.do("hide", "SSD-asks")
    app.do("hide", "SSD-b")
    s.cmd("move", 1, 1100, 500)
    d = opens("SSD-d", size=(520, 360), restored=True)
    w = s.windows()[d]
    assert abs(middle_of(w)[0] - 1100) < 170 and abs(middle_of(w)[1] - 500) < 170, w
    s.screenshot("again")
    # It has asked for another size by itself, as an app does that remembers it.
    app.do("hide", "SSD-d")
    opens("SSD-e", "size=640x300", size=(640, 300))
    app.do("hide", "SSD-e")

    # It fills the screen, and comes back like that; and can go back to its own size.
    f = opens("SSD-f", size=(520, 360), restored=True)
    s.cmd("tile", f, "maximized")
    wait_for(lambda: inner(s, f)[0] == 1594, "it to fill the screen")
    app.do("hide", "SSD-f")
    area = s.outputs()["HEADLESS-1"]["usable"]
    whole = area["width"] - 6, area["height"] - 34
    g = opens("SSD-g", size=whole, tile="maximized", restored=True)
    s.cmd("tile", g, "none")
    wait_for(lambda: inner(s, g) == (520, 360), "its own size")
    s.cmd("tile", g, "maximized")
    app.do("hide", "SSD-g")
    # There is nothing to fill on an infinite desktop. (Nor is anything learnt from that.)
    s.cmd("desktop-infinite", "HEADLESS-1", 2, "on")
    s.cmd("desktop", 1, 2)
    opens("SSD-h", size=(520, 360), restored=True)
    app.do("hide", "SSD-h")
    s.cmd("desktop", 1, 1)
    opens("SSD-i", size=whole, tile="maximized", restored=True)

    # What an agent opens is no matter of anybody's.
    share, agent = lend(s, "claude")
    its = Told(s, share["cursor"], agent=agent)
    j = opens("SSD-j", size=(300, 200), to=its)
    its.do("size", "SSD-j", 700, 500)
    its.do("hide", "SSD-j")
    app.do("hide", "SSD-i")
    s.cmd("unshare", share["id"])

    # A smaller screen: no larger than that.
    k = opens("SSD-k", size=whole, tile="maximized", restored=True)
    s.cmd("tile", k, "none")
    wait_for(lambda: inner(s, k) == (520, 360), "its own size")
    app.do("size", "SSD-k", 1400, 700)
    app.do("hide", "SSD-k")
    s.cmd("output-add", "1024x600")
    s.cmd("move", 1, 2000, 300)
    small = s.outputs()["HEADLESS-2"]["usable"]
    opens("SSD-l", size=(1018, small["height"] - 34), restored=True)
    app.do("hide", "SSD-l")

    # It is kept beside the settings, for the next time; and not if that is turned off.
    s.cmd("move", 1, 500, 400)
    wait_for(lambda: os.path.exists(kept), "the sizes to be saved")
    assert os.stat(kept).st_mode & 0o777 == 0o600
    wait_for(lambda: read(kept) == "300 200 1400 700 0 told|c:1\n", "what is kept to be right")
    s.cmd("set", "window_sizes", "off")
    assert not os.path.exists(kept)
    m = opens("SSD-m", size=(300, 200))
    app.do("size", "SSD-m", 700, 500)
    app.do("hide", "SSD-m")
    s.cmd("set", "window_sizes", "on")
    opens("SSD-n", size=(300, 200))
    s.alive()


def test_a_wide_window_on_a_phone(s):
    """A phone on a shared desktop keeps the monitor size for the next wide screen."""
    who = s.cmd("person", "signed", "ts:7", "alex@example.org", "Alex")["person"]["id"]
    s.cmd("person", who, "enter", "on")
    s.cmd("person", who, "level", "all")
    view = shared_start(s, s.cmd("audience", "new", f"person={who}", "screen=1280x800"))
    app = Told(s, view["cursor"])
    wide = app.new("SSD-Document")
    s.cmd("tile", wide, "maximized")
    wait_for(lambda: inner(s, wide)[0] == 1594, "a maximized window")
    app.do("hide", "SSD-Document")
    for size in ("390x844", "844x390", "1280x800"):
        s.cmd("audience", view["id"], "size", size)
        app = Told(s, view["cursor"])
        name = "SSD-Notes-" + size
        w = app.new(name)
        if size == "1280x800":
            wait_for(lambda: s.windows()[w]["tile"] == "maximized", "the saved size on a wide screen")
        else:
            assert s.windows()[w]["tile"] == "none", (size, s.windows()[w])
            s.cmd("view", view["cursor"], "back")
        app.do("hide", name)


def test_sizes_outlast_a_restart(s):
    """They are there the next time, by person, also of what was still open. What comes
    back by itself is where and as large as it was. A file that is no good is left aside."""
    home = Reopening(s)
    kept = home.env["QOO_SETTINGS"] + ".sizes"

    def larger(q, window, by=140):
        w = q.windows()[window]
        corner = w["x"] + w["width"] - 1, w["y"] + w["height"] - 1
        was = inner(q, window)
        q.cmd("drag", 1, *corner, corner[0] + by, corner[1] + 60)
        wait_for(lambda: inner(q, window)[0] > was[0] + by - 30, "it to be larger")
        return inner(q, window)
    with home.session("first") as q:
        own = q.spawn_window(1, "foot -a pad sh -c 'sleep 1000'")
        natural = inner(q, own["id"])
        size = larger(q, own["id"])
        q.cmd("close", own["id"])
        wait_for(lambda: not q.windows(), "it to close")
        # One more, still open at the end, with a size it was started with.
        again = q.spawn_window(1, "foot -a pad sh -c 'sleep 1000'")["id"]
        wait_for(lambda: inner(q, again) == size, "it to be as it was")
        size = larger(q, again, 200)
        said = q.spawn_window(1, "foot -a pad -w 400x300 sh -c 'sleep 1000'")["id"]
        time.sleep(0.5)
        assert inner(q, said)[0] <= 400, q.windows()[said]
        q.cmd("close", said)
        wait_for(lambda: said not in q.windows(), "it to close")
    assert read(kept) == "%d %d %d %d 0 pad|c:1\n" % (*natural, *size), read(kept)
    with home.session("second", asks=True) as q:
        q.cmd("move", 1, 400, 300)
        one = q.spawn_window(1, "foot -a pad sh -c 'sleep 1000'")["id"]
        wait_for(lambda: inner(q, one) == size, "the size from before the restart")
        # Somebody else has not made it larger.
        two = q.new_cursor("Robin")
        q.cmd("move", two, 900, 500)
        theirs = q.spawn_window(two, "foot -a pad sh -c 'sleep 1000'")["id"]
        time.sleep(0.5)
        assert inner(q, theirs) == natural, q.windows()[theirs]
    for text in ("300 200 no\n", "300 200 1 1 0 pad\n", "0 0 0 0 0 pad|c:1\n", "x" * 60000):
        with open(kept, "w") as f:
            f.write(text)
        with home.session("third") as q:
            q.cmd("move", 1, 400, 300)
            one = q.spawn_window(1, "foot -a pad sh -c 'sleep 1000'")["id"]
            time.sleep(0.5)
            assert inner(q, one) == natural, (text[:40], q.windows()[one])


def middle_of(w):
    return w["x"] + w["width"] / 2, w["y"] + w["height"] / 2


def on_it(dialog, parent):
    """Is the one in the middle of the other?"""
    (ax, ay), (bx, by) = middle_of(dialog), middle_of(parent)
    return abs(ax - bx) <= 1 and abs(ay - by) <= 1


def test_reach_the_bottom_of_a_tall_window(s):
    """A Print dialog whose minimum is higher than the room below the bar.
    Pull it up to reach the buttons, and back by the part of the title left."""
    out = screen_name(s)
    s.cmd("output", out, "scale", 1.5)
    area = s.outputs()[out]["usable"]
    assert (area["y"], area["height"]) == (34, 566), area
    app = Told(s, 1)
    app.new("SSD-letter")
    win = app.new("SSD-print", "SSD-letter", "size=868x551", "first=fixed")
    box = lambda: s.windows()[win]
    assert (box()["y"], box()["height"]) == (34, 585), box()

    def lift():
        x = box()["x"] + 125
        s.cmd("move", 1, x, 56)
        s.cmd("button", 1, "left", "down")
        s.cmd("move", 1, x, 35)
        assert box()["y"] == 15, box()

    lift()
    s.cmd("button", 1, "left", "up")
    assert box()["y"] + box()["height"] == 600
    app.listen()
    s.cmd("click", 1, box()["x"] + 240, 592)
    wait_for(lambda: "button SSD-print down" in app.heard("button"), "the button at the foot")
    s.cmd("drag", 1, box()["x"] + 210, 41, box()["x"] + 210, 60)
    assert box()["y"] == 34
    lift()
    s.cmd("button", 1, "left", "up")
    s.cmd("set", "title_bars", "compact")
    assert box()["y"] == 19, box()
    s.cmd("set", "title_bars", "regular")
    s.cmd("output", out, "scale", 1)
    assert box()["y"] == 34, box()


test_reach_the_bottom_of_a_tall_window.env = {"QOO_HEADLESS_SIZE": "1440x900"}


def test_how_far_a_window_can_be_pulled_up(s):
    """A point to spare, a point short, and one much taller than the screen."""
    out = screen_name(s)
    s.cmd("output", out, "scale", 1.5)
    app = Told(s, 1)
    for height, top in ((531, 34), (533, 33), (724, 15)):
        name = f"SSD-{height}"
        win = app.new(name, f"size=450x{height}", "first=fixed")
        x = s.windows()[win]["x"] + 110
        s.cmd("move", 1, x, 57)
        s.cmd("button", 1, "left", "down")
        s.cmd("move", 1, x, 35)
        assert s.windows()[win]["y"] == top, s.windows()[win]
        if height == 724:
            # Changing scale with the button held waits until the drop.
            s.cmd("output", out, "scale", 1)
            assert s.windows()[win]["y"] == top
        s.cmd("button", 1, "left", "up")
        assert s.windows()[win]["y"] == (34 if height == 724 else top)
        if height == 533:
            # The same if picked up again but not yet moved.
            s.cmd("move", 1, x + 75, 50)
            s.cmd("button", 1, "left", "down")
            s.cmd("output", out, "scale", 1)
            assert s.windows()[win]["y"] == top
            s.cmd("button", 1, "left", "up")
            assert s.windows()[win]["y"] == 34
            s.cmd("output", out, "scale", 1.5)
        app.do("hide", name)


test_how_far_a_window_can_be_pulled_up.env = {"QOO_HEADLESS_SIZE": "1440x900"}


def test_a_dialog_is_on_its_window(s):
    """What a window asks is in the middle of that window, on its screen and desktop,
    wherever the pointer is by then. Its keys are for who works in that window: who has
    gone on to something else keeps typing there."""
    area = s.outputs()["HEADLESS-1"]["usable"]
    s.cmd("move", 1, 400, 400)
    app = Told(s, 1)
    letter = app.new("SSD-letter", "size=500x400")
    put(s, letter, 100, 120)
    s.cmd("focus", 1, letter)
    s.cmd("move", 1, 1500, 850)
    w = lambda i: s.windows()[i]
    first = app.new("SSD-first", "SSD-letter", "size=240x120")
    assert on_it(w(first), w(letter)), (w(first), w(letter))
    assert w(first)["focused_by"] == [1]
    s.screenshot("dialog")
    # Another one is not exactly over that, and one as large as the window leaves its edge.
    second = app.new("SSD-second", "SSD-letter", "size=240x120")
    assert (w(second)["x"], w(second)["y"]) == (w(first)["x"] + 28, w(first)["y"] + 28), w(second)
    app.do("hide", "SSD-second")
    app.do("hide", "SSD-first")

    # By the edge of the screen it is all there, and never larger than that.
    put(s, letter, area["width"] - 120, area["y"] + area["height"] - 100)
    s.cmd("focus", 1, letter)
    edge = app.new("SSD-edge", "SSD-letter", "size=640x480")
    e = w(edge)
    assert (e["x"] + e["width"], e["y"] + e["height"]) == \
        (area["x"] + area["width"], area["y"] + area["height"]), e
    app.do("hide", "SSD-edge")
    s.cmd("focus", 1, letter)
    huge = app.new("SSD-huge", "SSD-letter", "size=2400x1800")
    wait_for(lambda: (w(huge)["width"], w(huge)["height"]) == (area["width"], area["height"]),
             "it to be no larger than the screen")
    app.do("hide", "SSD-huge")

    # They have gone on to another screen, and type there.
    other = s.cmd("output-add", "1280x720")["name"]
    s.cmd("move", 1, 2200, 300)
    b = s.spawn_window(1, "foot -T notes sh -c 'sleep 1000'")["id"]
    assert w(b)["output"] == other and s.cursors()[1]["focus"] == b
    late = app.new("SSD-late", "SSD-letter", "size=240x120")
    assert w(late)["output"] == w(letter)["output"] == "HEADLESS-1", w(late)
    assert s.cursors()[1]["focus"] == b and not w(late)["focused_by"]
    app.do("hide", "SSD-late")

    # The same on another desktop, which does not come up for it.
    s.cmd("move", 1, 700, 850)
    s.cmd("desktop", 1, 3)
    c = s.spawn_window(1, "foot -T more sh -c 'sleep 1000'")["id"]
    late = app.new("SSD-late", "SSD-letter", "size=240x120")
    assert w(late)["desktop"] == 1 and not w(late)["visible"], w(late)
    assert s.outputs()["HEADLESS-1"]["desktop"] == 3 and s.cursors()[1]["focus"] == c
    s.cmd("desktop", 1, 1)

    # A window that is on every desktop has what it asks there too.
    s.cmd("pin", letter, "desktops")
    s.cmd("focus", 1, letter)
    every = app.new("SSD-every", "SSD-letter", "size=240x120")
    s.cmd("desktop", 1, 2)
    assert w(every)["visible"] and w(letter)["visible"]
    s.cmd("pin", letter, "desktops", "off")
    s.alive()


def test_a_dialog_on_an_infinite_desktop(s):
    """There it is by its window too, out of sight or not, and as large as it is however
    far away that is looked at from."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    letter = app.new("SSD-letter", "size=500x400")
    b = s.spawn_window(1, "foot -T notes sh -c 'sleep 1000'")["id"]
    w = lambda i: s.windows()[i]
    s.cmd("place", letter, 5000, 3000)
    s.cmd("focus", 1, b)
    view = look(s)
    late = app.new("SSD-late", "SSD-letter", "size=240x120")
    assert on_it(w(late), w(letter)), (w(late), w(letter))
    assert s.cursors()[1]["focus"] == b and look(s) == view
    # Who works in that window goes to it.
    app.do("hide", "SSD-late")
    s.cmd("focus", 1, letter)
    look(s, 1, "zoom", 0.4)
    asks = app.new("SSD-asks", "SSD-letter", "size=900x500")
    assert on_it(w(asks), w(letter)) and w(asks)["content"]["width"] == 360, w(asks)
    assert s.cursors()[1]["focus"] == asks
    s.alive()


def test_a_question_comes_first(s):
    """An app can say of a dialog that it has to be answered before anything else is done
    in its window. A click in that window leads to it then, and nowhere else. The frame
    is qoo's: that works as ever. Whoever may not use the dialog is not led there."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    letter = app.new("SSD-letter", "size=500x400")
    asks = app.new("SSD-asks", "SSD-letter", "size=240x120")
    sure = app.new("SSD-sure", "SSD-asks", "size=160x60")
    focus = lambda cursor=1: s.cursors()[cursor]["focus"]
    heard = lambda: app.heard("button")

    def click(cursor=1, window=letter, *, blocked=False):
        s.cmd("focus", 1, letter)
        app.listen()
        s.cmd("move", cursor, *inside(s, window, 20, 60))
        s.cmd("button", cursor, "left")
        if blocked:
            time.sleep(0.2)
        else:
            wait_for(lambda: len(heard()) >= 2, "the click to reach the window")
    click()
    assert focus() == letter and heard() == ["button SSD-letter down", "button SSD-letter up"], heard()
    app.do("modal", "SSD-asks")
    b = s.spawn_window(1, "foot -T over -w 700x600 sh -c 'sleep 1000'")["id"]
    put(s, b, 700, 100)
    click(blocked=True)
    assert focus() == asks and not heard(), (focus(), heard())
    front = [w["id"] for w in s.cmd("windows")["windows"]]
    assert abs(front.index(asks) - front.index(letter)) < 3 > abs(front.index(sure) - front.index(letter)), front
    app.do("modal", "SSD-sure")
    click(blocked=True)
    assert focus() == sure and not heard()

    # By its title bar the window is moved all the same.
    was = s.windows()[letter]
    s.cmd("drag", 1, was["x"] + 60, was["y"] + 10, was["x"] + 90, was["y"] + 30)
    now = s.windows()[letter]
    assert (now["x"], now["y"]) == (was["x"] + 30, was["y"] + 20), now

    # Out of sight, it is in nobody's way.
    s.cmd("minimize", asks)
    click()
    assert focus() == letter and len(heard()) == 2
    s.cmd("focus", 1, asks)
    two = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    level(s, two, "admin", "off")
    level(s, two, "window", asks, "see")
    click(two)
    assert focus(two) == letter and len(heard()) == 2
    level(s, two, "window", asks, "use")
    click(two, blocked=True)
    assert focus(two) == sure and not heard() and focus() == letter
    app.do("modal", "SSD-asks", "off")
    click()
    assert focus() == letter and len(heard()) == 2
    s.alive()


def test_move_window_with_two_cursors(s):
    """Two cursors drag two different windows at the same time."""
    two = s.new_cursor()
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, os.path.join(s.dir, "a.txt"))
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, os.path.join(s.dir, "b.txt"))
    time.sleep(0.3)

    def titlebar(w):
        return w["x"] + w["width"] // 2, w["y"] + 12

    ax, ay = titlebar(win_a)
    bx, by = titlebar(win_b)
    s.cmd("move", 1, ax, ay)
    s.cmd("move", two, bx, by)
    s.cmd("button", 1, "left", "down")
    s.cmd("button", two, "left", "down")
    for step in range(1, 6):
        s.cmd("move", 1, ax - step * 20, ay + step * 10)
        s.cmd("move", two, bx + step * 15, by - step * 12)
    s.cmd("button", 1, "left", "up")
    s.cmd("button", two, "left", "up")
    after = s.windows()
    assert after[win_a["id"]]["x"] == win_a["x"] - 100, (win_a, after[win_a["id"]])
    assert after[win_a["id"]]["y"] == win_a["y"] + 50
    assert after[win_b["id"]]["x"] == win_b["x"] + 75
    assert after[win_b["id"]]["y"] == win_b["y"] - 60
    s.screenshot("moved")
    s.alive()


def test_gtk_app(s):
    """A GTK app (client-side decorations, menus) works alongside a terminal
    driven by another cursor."""
    a = os.path.join(s.dir, "a.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 500, 350)
    editor = s.spawn_window(1, "dbus-run-session -- " + own_bar(s))
    s.cmd("move", two, 1200, 600)
    term = s.terminal(two, a)
    time.sleep(1.0)
    assert s.cursors()[1]["focus"] == editor["id"]
    s.type(1, "typed into a GTK editor by cursor 1")
    s.type(two, "meanwhile\n")
    expect_file(a, "meanwhile\n")
    time.sleep(0.5)
    s.screenshot("editor")

    # Open the editor's menu with cursor 1 while cursor 2 keeps typing.
    content = s.windows()[editor["id"]]["content"]
    assert content["y"] - s.windows()[editor["id"]]["y"] == 3, "qoo's title bar as well"
    s.cmd("move", 1, content["x"] + 25, content["y"] + 46)
    s.cmd("button", 1, "left")
    time.sleep(0.5)
    s.type(two, "still mine\n")
    expect_file(a, "meanwhile\nstill mine\n")
    s.screenshot("menu")
    s.cmd("key", 1, "Escape")
    assert s.cursors()[two]["focus"] == term["id"]
    assert s.cursors()[1]["focus"] == editor["id"]

    # A drag by the title bar the app draws itself moves the window, by as
    # far as the pointer went: the app asks for the move only once it sees
    # the pointer travel with the button held, so the drag takes a moment.
    time.sleep(0.3)
    box = s.windows()[editor["id"]]
    grip = (box["content"]["x"] + box["content"]["width"] // 2, box["content"]["y"] + 14)
    began = time.time()
    reply = s.cmd("drag", 1, grip[0], grip[1], grip[0] + 260, grip[1] + 120)
    assert reply["ok"] and (reply["x"], reply["y"]) == (grip[0] + 260, grip[1] + 120), reply
    assert time.time() - began > 0.15
    moved = s.windows()[editor["id"]]  # (it has moved by the time the drag answers)
    assert (moved["x"], moved["y"]) == (box["x"] + 260, box["y"] + 120), (box, moved)
    assert (moved["width"], moved["height"]) == (box["width"], box["height"])
    assert s.cursors()[1]["shape"] != "grabbing"  # the button is up again
    s.cmd("move", 1, grip[0] + 300, grip[1] + 300)
    time.sleep(0.2)
    assert s.windows()[editor["id"]]["x"] == box["x"] + 260
    # The other cursor carried on through it.
    s.type(two, "and still\n")
    expect_file(a, "meanwhile\nstill mine\nand still\n")
    s.alive()


def test_window_controls(s):
    """Title bar buttons, half-screen tiling and minimize."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1150, 600)
    win_b = s.terminal(two, b)["id"]
    top = s.cmd("panel")["height"]
    time.sleep(0.3)

    def button(window, index):  # 0 = close, 1 = maximize, 2 = minimize
        w = s.windows()[window]
        return w["x"] + w["width"] - 3 - 15 - 30 * index, w["y"] + 3 + 13

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    floating = box(win_a)
    s.cmd("move", 1, *button(win_a, 1))
    s.cmd("button", 1, "left")
    wait_for(lambda: box(win_a) == (0, top, 1600, 900 - top), "window A to fill the screen")
    assert s.windows()[win_a]["tile"] == "maximized"
    s.cmd("move", 1, *button(win_a, 1))
    s.cmd("button", 1, "left")
    wait_for(lambda: box(win_a) == floating, "window A to restore")

    # Mod+Left / Mod+Right put a window on one half; pressing again restores.
    s.cmd("key", 1, "alt+Left")
    wait_for(lambda: box(win_a) == (0, top, 800, 900 - top), "window A on the left half")
    s.cmd("key", two, "alt+Right")
    wait_for(lambda: box(win_b) == (800, top, 800, 900 - top), "window B on the right half")
    s.type(1, "left\n")
    s.type(two, "right\n")
    expect_file(a, "left\n")
    expect_file(b, "right\n")
    time.sleep(0.3)
    s.screenshot("halves")
    s.cmd("key", two, "alt+Right")
    wait_for(lambda: s.windows()[win_b]["tile"] == "none", "window B to float again")

    # Dragging a tiled window by its title bar pulls it free at its old size.
    s.cmd("move", 1, 400, top + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 600, top + 200)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A back to its floating size")
    assert s.windows()[win_a]["tile"] == "none"
    w = s.windows()[win_a]
    assert w["x"] < 600 < w["x"] + w["width"] and w["y"] == top + 200 - 14, w

    # A window cannot be dragged up underneath the panel; letting go of it
    # at the top of the screen maximizes it.
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, w["x"] + 60, 2)
    assert s.windows()[win_a]["y"] == top
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a) == (0, top, 1600, 900 - top), "window A to maximize at the top")
    s.cmd("move", 1, 800, top + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 700, 400)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A to float again")

    # Dropping a window against a screen edge tiles it there.
    w = s.windows()[win_a]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 700, 500)
    s.cmd("move", 1, 1599, 500)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a) == (800, top, 800, 900 - top), "window A to snap right")
    s.cmd("move", 1, 1200, top + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 900, 400)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A to float after the snap")

    # Double-clicking the title bar maximizes.
    w = s.windows()[win_a]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left")
    s.cmd("button", 1, "left")
    wait_for(lambda: s.windows()[win_a]["tile"] == "maximized" and
             box(win_a)[2] == 1600, "double-click to maximize")
    s.cmd("key", 1, "alt+Down")
    wait_for(lambda: s.windows()[win_a]["tile"] == "none", "Mod+Down to restore")

    # Minimize hides A; cursor 2's work in B is untouched, and its focus is
    # not handed to anyone.
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A to settle")
    s.cmd("move", 1, *button(win_a, 2))
    s.cmd("button", 1, "left")
    assert s.windows()[win_a]["minimized"]
    assert s.cursors()[1]["focus"] is None
    assert s.cursors()[two]["focus"] == win_b
    s.type(two, "still right\n")
    expect_file(b, "right\nstill right\n")
    s.cmd("focus", 1, win_a)  # focusing a minimized window restores it
    assert not s.windows()[win_a]["minimized"]
    s.type(1, "restored\n")
    expect_file(a, "left\nrestored\n")

    # Close button.
    s.cmd("move", 1, *button(win_a, 0))
    s.cmd("button", 1, "left")
    wait_for(lambda: win_a not in s.windows(), "window A to close")
    assert s.cursors()[two]["focus"] == win_b
    s.alive()

    # A window that asks for more room than the screen has gets the screen.
    s.cmd("move", 1, 800, 450)
    big = s.spawn_window(1, "foot --window-size-pixels=2400x1400")["id"]
    def fits():  # (a terminal rounds its size down to whole characters)
        x, y, w, h = box(big)
        return x >= 0 and y >= top and x + w <= 1600 and y + h <= 900 and \
            w > 1500 and h > 800
    wait_for(fits, "the big window cut to fit")
    assert s.windows()[big]["tile"] == "none"


def test_full_screen(s):
    """A window can take the whole screen: no frame around it and no panel
    above it, until another window comes to the front."""
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 600)
    win_b = s.terminal(two, b)["id"]
    top = s.cmd("panel")["height"]
    time.sleep(0.3)

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def panel_shown():
        return bool(s.cmd("panel")["items"])

    floating = box(win_a)
    panel_colour = s.pixel("fs-before", 800, 4)
    assert panel_shown() and not s.windows()[win_a]["fullscreen"]

    # Mod+Shift+F, for the window that cursor is in.
    s.cmd("key", 1, "alt+shift+f")
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A to take the whole screen")
    w = s.windows()[win_a]
    assert w["fullscreen"] and w["content"] == {"x": 0, "y": 0, "width": 1600, "height": 900}, w
    assert not panel_shown()
    wait_for(lambda: s.pixel("fs-on", 800, 4) != panel_colour, "the panel to be gone")
    window_colour = s.pixel("fs-on", 800, 4)
    assert not s.windows()[win_b]["fullscreen"]

    # Everybody still types where they were, the other window being behind.
    s.type(1, "whole screen\n")
    s.type(two, "behind\n")
    expect_file(a, "whole screen\n")
    expect_file(b, "behind\n")

    # Where the panel was is the window now: a click there goes to it, and
    # the window cannot be dragged, resized or tiled out of the screen.
    s.cmd("move", two, 20, 10)
    s.cmd("button", two, "left")
    assert s.cursors()[two]["focus"] == win_a and not s.cursors()[two]["launcher"]
    s.cmd("tile", win_a, "left")
    s.cmd("move", 1, 800, 1)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 600, 300)
    s.cmd("button", 1, "left", "up")
    assert box(win_a) == (0, 0, 1600, 900) and s.windows()[win_a]["tile"] == "none"

    # Another window coming to the front brings the panel back. The first
    # one is still as big as the screen, behind it.
    s.cmd("focus", two, win_b)
    wait_for(panel_shown, "the panel to come back")
    wait_for(lambda: s.pixel("fs-behind", 800, 4) != window_colour, "the panel drawn again")
    assert box(win_a) == (0, 0, 1600, 900) and s.windows()[win_a]["fullscreen"]
    s.cmd("focus", 1, win_a)
    wait_for(lambda: not panel_shown(), "the panel to step aside again")

    # Out again: the same place and size as before.
    assert s.cmd("fullscreen", win_a, "off")["fullscreen"] is False
    wait_for(lambda: box(win_a) == floating, "window A back where it was")
    assert panel_shown()
    wait_for(lambda: s.pixel("fs-off", 800, 4) == panel_colour, "the panel as it was")

    # A tiled window goes back into its tile.
    s.cmd("tile", win_a, "left")
    wait_for(lambda: box(win_a) == (0, top, 800, 900 - top), "window A on the left half")
    assert s.cmd("fullscreen", win_a)["fullscreen"] is True
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A full screen from a tile")
    s.cmd("fullscreen", win_a)
    wait_for(lambda: box(win_a) == (0, top, 800, 900 - top), "window A back on the left half")
    assert s.windows()[win_a]["tile"] == "left"

    # Putting it away, or switching desktops, brings the panel back too.
    s.cmd("fullscreen", win_a, "on")
    wait_for(lambda: not panel_shown(), "the panel to step aside")
    s.cmd("minimize", win_a)
    wait_for(panel_shown, "the panel back with the window minimized")
    s.cmd("focus", 1, win_a)
    wait_for(lambda: not panel_shown(), "the panel gone with the window back")
    s.cmd("desktop", 1, 2)
    assert panel_shown()
    s.cmd("desktop", 1, 1)
    assert not panel_shown()

    # On another screen it fills that one, and only that screen's panel goes.
    name = s.cmd("output-add", "1280x720")["name"]
    s.cmd("send", win_a, "screen", name)
    wait_for(lambda: box(win_a) == (1600, 0, 1280, 720), "window A to fill the other screen")
    shown = {i["output"] for i in s.cmd("panel")["items"]}
    assert shown == {"HEADLESS-1"}, shown
    s.cmd("output-remove", name)
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A to fill the screen that is left")

    # Closing it gives the panel back.
    s.cmd("close", win_a)
    wait_for(lambda: win_a not in s.windows(), "window A to close")
    assert panel_shown()

    # An app can ask for it itself, from the start.
    win_c = s.spawn_window(1, f"foot --fullscreen -e sh -c 'cat > {c}'")["id"]
    wait_for(lambda: box(win_c) == (0, 0, 1600, 900), "a window that opens full screen")
    assert s.windows()[win_c]["fullscreen"] and not panel_shown()
    s.type(1, "asked\n")
    expect_file(c, "asked\n")
    time.sleep(0.3)
    s.screenshot("full-screen")
    s.alive()


test_full_screen.config = "fullscreen = window\n"


def responding(s):
    return {w["title"]: w["responding"] for w in s.windows().values()}


def test_an_app_that_hangs(s):
    """An app that somebody is at, and that no longer answers, is seen to be like that.
    When it does answer all of that is over, and the clicks it was given meanwhile are not
    done after all. What closes it asks whether to force it to quit."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    one = app.new("SSD-one", "size=500x300")
    app.new("plain", "size=300x200")
    s.cmd("move", 1, 1200, 600)
    Told(s, 1, "other").new("SSD-other", "size=300x200")
    pid = s.windows()[one]["pid"]
    s.cmd("place", one, 100, 100)
    s.cmd("place", titled(s, "plain")["id"], 100, 500)
    fine = {"SSD-one": True, "plain": True, "SSD-other": True}
    hangs = {**fine, "SSD-one": False, "plain": False}
    middle = lambda: middle_of(s.windows()[one])
    app.listen()
    with stopped(pid):
        time.sleep(1)
        assert responding(s) == fine  # (nobody has wanted anything of it)
        s.cmd("click", 1, *middle())
        assert responding(s) == fine
        wait_for(lambda: responding(s) == hangs, "it to be missed")
        s.screenshot("hangs")
        # The window can be put somewhere else, by any part of it. A click there says why
        # nothing happens.
        x, y = middle()
        s.cmd("drag", 1, x, y, x + 60, y + 40)
        assert (s.windows()[one]["x"], s.windows()[one]["y"]) == (160, 140), s.windows()[one]
        s.cmd("move", 1, *middle())
        assert s.q.raw("button 1 left")["code"] == "busy"  # (a program that asks for it hears that)
        s.cmd("button", 1, "left", "down")
        s.cmd("button", 1, "left", "up")
        tip = s.cmd("tips")["cursors"][0]
        assert tip["showing"] and tip["text"].startswith("This app is not responding"), tip
        s.cmd("key", 1, "k")
    wait_for(lambda: responding(s) == fine, "it to be back")
    wait_for(lambda: "key SSD-one up" in app.heard("key"), "it to hear what was typed")
    clicked = ["button SSD-one down", "button SSD-one up"]
    assert app.heard("button") == clicked, app.heard("button")  # (the one before)
    app.listen()
    s.cmd("click", 1, *middle())
    wait_for(lambda: app.heard("button") == clicked, "it to take clicks again")

    # It is asked to close. If it does not hear that, the next time it is a question; and
    # the keys start from what does no harm. That goes when the app is back.
    app.listen()
    with stopped(pid):
        s.cmd("key", 1, "alt+q")
        assert sheet(s) is None
        wait_for(lambda: responding(s) == hangs, "it to be missed again")
        s.cmd("key", 1, "alt+q")
        asks = sheet(s)
        assert asks["title"] == "Told is not responding", asks
        assert [r["label"] for r in asks["rows"]] == [
            "Force quit closes both windows of Told. What was not saved is lost.",
            "Force quit", "Wait"] and asks["selected"] == 2, asks
        s.screenshot("question")
        time.sleep(0.6)
        s.cmd("key", 1, "Return")
        assert sheet(s) is None and responding(s) == hangs
        s.cmd("key", 1, "alt+q")
        assert sheet(s)
    wait_for(lambda: sheet(s) is None, "the question to go with what it was about")
    assert responding(s) == fine and app.heard("close") == ["close SSD-one"], app.heard("close")

    # This window is away when its app answers. Its veil must be gone when it comes back.
    app.do("pings", "off")
    s.cmd("click", 1, *middle())
    wait_for(lambda: responding(s) == hangs, "the unanswered ping")
    app.do("hide", "plain")
    app.do("pings", "on")
    wait_for(lambda: responding(s)["SSD-one"], "the app to answer")
    app.do("show", "plain")
    plain = titled(s, "plain")["id"]
    s.cmd("place", plain, 100, 500)
    settled(s)
    inside = s.windows()[plain]["content"]
    assert near(s.pixel("back", inside["x"] + 40, inside["y"] + 40), (51, 102, 153))
    s.alive()


test_an_app_that_hangs.env = {"QOO_NOT_RESPONDING_MS": "600"}


def test_hanging_is_seen_in_copies(s):
    """On an infinite desktop that is not at 100%, and on a screen of somebody's own, what
    is seen are copies: they are dimmed as well, and are as before when it is back."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    w = app.new("SSD-notes", "size=500x360")
    look(s, 1, "zoom", 0.6)
    kim = Own(s, "Kim", "390x700")
    screen = lambda: shot_image(s.cmd("shot", "screen", "HEADLESS-1"))

    def shades():
        """How bright what the app shows is, a little beside its middle."""
        x, y = middle_of(s.windows()[w])
        kx, ky, kw, kh = in_picture(kim, "SSD-notes")
        picture = kim.picture()
        scale = picture.width / 390
        return (sum(screen().getpixel((int(x) - 60, int(y) - 40))),
                sum(picture.getpixel((int((kx + kw * 0.3) * scale), int((ky + kh * 0.7) * scale)))))
    before = wait_for(lambda: (lambda now: now if min(now) > 300 else None)(shades()), "both to show it")
    with stopped(s.windows()[w]["pid"]):
        s.cmd("click", 1, *middle_of(s.windows()[w]))
        wait_for(lambda: not s.windows()[w]["responding"], "it to be missed")
        wait_for(lambda: all(now < was * 0.7 for now, was in zip(shades(), before)), "both to be dimmed")
        x, y, wide, high = in_picture(kim, "SSD-notes")
        kim.cmd("move", x + wide // 2, y + high // 2)
        assert refused(s.q.raw(f"button {kim.cursor} left"), "busy")
    wait_for(lambda: s.windows()[w]["responding"], "it to be back")
    wait_for(lambda: shades() == before, "both to be as before")
    s.alive()


test_hanging_is_seen_in_copies.env = {"QOO_NOT_RESPONDING_MS": "600"}


def test_an_app_is_forced_to_quit(s):
    """By its close button, or its menu. All of its windows go, and nobody else's. The second
    click of two on the button is no answer."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    one = app.new("SSD-one", "size=500x300")
    app.new("SSD-two", "size=300x200")
    app.new("plain", "size=200x100")
    s.cmd("move", 1, 1200, 600)
    third = Told(s, 1, "other").new("SSD-other", "size=300x200")
    s.cmd("focus", 1, one)
    w = s.windows()[one]
    with stopped(w["pid"]):
        s.cmd("click", 1, *middle_of(w))
        wait_for(lambda: not responding(s)["SSD-two"], "it to be missed")
        right_click(s, 1, w["x"] + 80, w["y"] + 14)
        assert "close" not in {r["id"] for r in sheet(s)["rows"]}
        assert sheet_row(s, "force-quit")["label"] == "Force quit…"
        s.screenshot("menu")
        click_row(s, "force-quit")
        asks = sheet(s)
        assert asks["title"] == "Told is not responding", asks
        assert asks["rows"][0]["label"].startswith("Force quit closes all 3 windows of Told."), asks
        time.sleep(0.6)
        click_row(s, "wait")
        assert sheet(s) is None and running(w["pid"])

        s.cmd("click", 1, w["x"] + w["width"] - 18, w["y"] + 14)
        click_row(s, "force-quit")
        assert sheet(s)["title"] == "Told is not responding" and running(w["pid"])
        time.sleep(0.6)
        click_row(s, "force-quit")
        wait_for(lambda: set(s.windows()) == {third}, "its windows to go")
        assert not running(w["pid"]) and sheet(s) is None
    assert responding(s) == {"SSD-other": True}
    s.alive()


test_an_app_is_forced_to_quit.env = {"QOO_NOT_RESPONDING_MS": "600"}


def test_an_app_that_cannot_be_stopped_is_let_go(s):
    """The program that connected is gone and a child of it has gone on: that is nobody whom
    we can stop. Its windows go all the same."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1, "told leaves")
    one = app.new("SSD-one", "size=500x300")
    s.cmd("move", 1, 1200, 600)
    other = Told(s, 1, "other").new("SSD-other", "size=300x200")
    s.cmd("focus", 1, one)
    child = int(next(line for line in app.said() if line.startswith("pid ")).split()[1])
    assert child != s.windows()[one]["pid"] and running(child)
    with stopped(child):
        s.cmd("click", 1, *middle_of(s.windows()[one]))
        wait_for(lambda: not responding(s)["SSD-one"], "it to be missed")
        s.cmd("key", 1, "alt+q")
        time.sleep(0.6)
        click_row(s, "force-quit")
        wait_for(lambda: set(s.windows()) == {other}, "its window to go")
        assert running(child)
    wait_for(lambda: not running(child), "it to see that it was let go of")
    assert responding(s) == {"SSD-other": True}
    s.alive()


test_an_app_that_cannot_be_stopped_is_let_go.env = {"QOO_NOT_RESPONDING_MS": "600"}


def test_who_may_force_an_app_to_quit(s):
    """It takes all the windows of the app: so whoever may not close one of them may not do
    it. Nor may an agent, whatever windows it may use."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    one, two = app.new("SSD-one", "size=500x300"), app.new("SSD-two", "size=300x200")
    kim = s.new_cursor("Kim")
    level(s, kim, "admin", "off")
    level(s, kim, "window", two, "see")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    w = s.windows()[one]
    close = w["x"] + w["width"] - 18, w["y"] + 14
    s.cmd("focus", 1, one)
    with stopped(w["pid"]):
        s.cmd("click", 1, *middle_of(w))
        wait_for(lambda: not responding(s)["SSD-one"], "it to be missed")
        s.cmd("click", kim, *close)
        asks = sheet(s, kim)
        assert [r["id"] for r in asks["rows"] if r["id"]] == ["wait"], asks
        assert "cannot be forced to quit from here" in asks["rows"][0]["label"], asks
        s.cmd("key", kim, "Escape")
        # An agent hears why its click would do nothing, and its close is no more than that.
        reply = agent.raw(f"click {lent} %d %d" % middle_of(w))
        assert refused(reply, "busy") and "not responding" in reply["error"], reply
        assert next(x for x in agent.cmd("windows")["windows"] if x["id"] == one)["responding"] is False
        agent.cmd("close", one)
        agent.cmd("click", lent, *close)
        assert sheet(s, lent) is None and running(w["pid"])
        agent.cmd("click", lent, w["x"] + 80, w["y"] + 14, "right")
        rows = {r["id"] for r in sheet(s, lent)["rows"]}
        assert "close" in rows and "force-quit" not in rows, rows
        agent.cmd("key", lent, "Escape")
        # Kim may close both now.
        level(s, kim, "window", two, "default")
        time.sleep(0.5)
        s.cmd("click", kim, *close)
        assert "force-quit" in {r["id"] for r in sheet(s, kim)["rows"]}, sheet(s, kim)
        time.sleep(0.6)
        # ... and while the question is there, no more.
        level(s, kim, "window", two, "see")
        if sheet(s, kim):
            click_row(s, "force-quit", kim)
        time.sleep(0.3)
        assert running(w["pid"]) and one in s.windows()
    wait_for(lambda: responding(s) == {"SSD-one": True, "SSD-two": True}, "it to be back")
    s.alive()


test_who_may_force_an_app_to_quit.env = {"QOO_NOT_RESPONDING_MS": "600"}


def test_top_bottom_and_thirds(s):
    """All of the top or bottom, with the key that gave a quarter; and on a wide screen
    thirds, with the key that gave a half. Pulled away it is as large as it was before."""
    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def steps(window, *all_of_them):
        for key, tile, want in all_of_them:
            s.cmd("key", 1, key)
            wait_for(lambda: s.windows()[window]["tile"] == tile, f"{key} to give {tile}")
            if want:
                wait_for(lambda: box(window) == want, f"it to be the {tile}")

    def snaps(window):
        w = s.windows()[window]
        right_click(s, 1, w["x"] + 80, (w["y"] + w["content"]["y"]) // 2)
        return sheet_row(s, "snap")["cells"]
    s.cmd("move", 1, 700, 400)
    app = Told(s, 1)
    window = app.new("SSD-notes", "size=500x300")
    floating = box(window)
    top = s.cmd("panel")["height"]
    half = (900 - top) // 2
    upper, lower = (0, top, 1600, half), (0, top + half, 1600, 900 - top - half)
    steps(window, ("alt+Left", "left", None), ("alt+Up", "top-left", None),
          ("alt+Up", "top", upper), ("alt+Right", "top-right", None), ("alt+Up", "top", upper),
          ("alt+Up", "maximized", None), ("alt+Down", "none", floating),
          ("alt+Right", "right", None), ("alt+Down", "bottom-right", None),
          ("alt+Down", "bottom", lower), ("alt+Left", "bottom-left", None),
          ("alt+Down", "bottom", lower), ("alt+Down", "none", floating),
          # No thirds on this screen: they would be narrow.
          ("alt+Left", "left", None), ("alt+Left", "none", floating))

    # From the menu, and pulled away.
    cells = {c["tile"]: c for c in snaps(window)}
    assert list(cells) == ["left", "right", "top", "bottom", "maximized", "top-left", "top-right",
                           "bottom-left", "bottom-right"], cells
    menu = sheet(s)
    assert len({c["y"] for c in cells.values()}) == 1 and all(
        menu["x"] <= c["x"] and c["x"] + c["width"] <= menu["x"] + menu["width"] for c in cells.values()), menu
    s.screenshot("menu")
    cell = cells["bottom"]
    s.cmd("click", 1, cell["x"] + cell["width"] // 2, cell["y"] + cell["height"] // 2)
    wait_for(lambda: box(window) == lower, "the bottom half")
    s.cmd("drag", 1, 400, lower[1] + 14, 500, 300)
    wait_for(lambda: box(window)[2:] == floating[2:], "it to be as large as it was")
    assert s.windows()[window]["tile"] == "none"

    # A wide screen.
    s.cmd("output-add", "2560x1080")
    wide = s.outputs()["HEADLESS-2"]["usable"]
    x, y, w, h = (wide[k] for k in ("x", "y", "width", "height"))
    s.cmd("send", window, "screen", "HEADLESS-2")
    s.cmd("focus", 1, window)
    s.cmd("move", 1, x + 1200, 500)
    floating = box(window)
    first, second, third = (x, y, 853, h), (x + 853, y, 853, h), (x + 1706, y, 854, h)
    steps(window, ("alt+Left", "left", (x, y, 1280, h)), ("alt+Left", "left-third", first),
          ("alt+Right", "middle-third", second), ("alt+Right", "right-third", third),
          ("alt+Right", "none", floating),
          ("alt+Right", "right", None), ("alt+Right", "right-third", third),
          ("alt+Left", "middle-third", second), ("alt+Left", "left-third", first),
          ("alt+Left", "none", floating))
    cells = {c["tile"]: c for c in snaps(window)}
    assert len(cells) == 12 and len({c["y"] for c in cells.values()}) == 2, cells
    s.screenshot("menu-wide")
    cell = cells["middle-third"]
    s.cmd("click", 1, cell["x"] + cell["width"] // 2, cell["y"] + cell["height"] // 2)
    wait_for(lambda: box(window) == second, "the middle third")
    s.cmd("tile", window, "right-third")
    wait_for(lambda: box(window) == third, "the right third")
    s.alive()


def test_snap_and_pin(s):
    """Windows snap to quarters as well as halves, and can be pinned: on top
    of the others, or to every desktop. All of it is in the menu a right
    click on a title bar gives."""
    a, b = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 600)
    win_b = s.terminal(two, b)["id"]
    top = s.cmd("panel")["height"]
    half_h = (900 - top) // 2
    time.sleep(0.3)

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def title(window):
        w = s.windows()[window]
        return w["x"] + 80, (w["y"] + w["content"]["y"]) // 2

    quarters = {
        "top-left": (0, top, 800, half_h),
        "top-right": (800, top, 800, half_h),
        "bottom-left": (0, top + half_h, 800, 900 - top - half_h),
        "bottom-right": (800, top + half_h, 800, 900 - top - half_h),
    }
    floating = box(win_a)

    # The keys: a half, then Up and Down for its quarters, and across.
    steps = [("alt+Left", "left"), ("alt+Up", "top-left"), ("alt+Right", "top-right"),
             ("alt+Down", "right"), ("alt+Down", "bottom-right"), ("alt+Left", "bottom-left"),
             ("alt+Up", "left")]
    for key, tile in steps:
        s.cmd("key", 1, key)
        wait_for(lambda: s.windows()[win_a]["tile"] == tile, f"{key} to give {tile}")
        if tile in quarters:
            wait_for(lambda: box(win_a) == quarters[tile], f"window A in the {tile} quarter")
    s.cmd("key", 1, "alt+Left")
    wait_for(lambda: box(win_a) == floating, "window A floating again, where it was")

    # Dragged into a corner it takes that quarter; out again it is as it was.
    x, y = title(win_a)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1599, 899)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: box(win_a) == quarters["bottom-right"], "a window dropped in a corner")
    assert s.windows()[win_a]["tile"] == "bottom-right"
    s.cmd("tile", win_a, "none")
    wait_for(lambda: s.windows()[win_a]["tile"] == "none", "window A floating")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A its own size again")
    x, y, w, h = box(win_a)  # (not where it was let go, half off the screen)
    assert x + w <= 1600 and y + h <= 900, box(win_a)

    # The menu: every snap is one click.
    right_click(s, 1, *title(win_a))
    menu = sheet(s)
    assert menu["kind"] == "menu" and \
        {"maximize", "fullscreen", "snap", "on-top", "minimize", "close"} <= \
        {r["id"] for r in menu["rows"]} and "every-desktop" not in {r["id"] for r in menu["rows"]}, menu
    s.screenshot("window-menu")
    cells = {c["tile"]: c for c in sheet_row(s, "snap")["cells"]}
    assert set(cells) == set(quarters) | {"left", "right", "top", "bottom", "maximized"}
    cell = cells["top-right"]
    s.cmd("move", 1, cell["x"] + cell["width"] // 2, cell["y"] + cell["height"] // 2)
    s.cmd("button", 1, "left")
    wait_for(lambda: box(win_a) == quarters["top-right"], "the menu to snap window A")
    assert not s.cursors()[1]["launcher"]
    s.cmd("tile", win_a, "none")
    wait_for(lambda: box(win_a)[2:] == floating[2:], "window A its own size again")

    # On top: it stays above a window somebody else brings forward.
    s.cmd("focus", 1, win_a)
    s.cmd("key", 1, "alt+p")
    assert s.windows()[win_a]["on_top"] is True
    s.cmd("focus", two, win_b)
    assert list(s.windows()) == [win_a, win_b]
    s.type(two, "under\n")
    expect_file(b, "under\n")  # (focus is not the same thing as being in front)
    right_click(s, two, *title(win_b))
    assert sheet_row(s, "on-top", two)["on"] is False
    s.cmd("key", two, "Escape")
    right_click(s, 1, *title(win_a))
    assert sheet_row(s, "on-top")["on"] is True
    click_row(s, "on-top")
    assert s.windows()[win_a]["on_top"] is False
    s.cmd("focus", two, win_b)
    s.cmd("click", two, *title(win_b))
    assert list(s.windows()) == [win_b, win_a]
    assert s.cmd("pin", win_a, "top", "on")["on_top"] is True
    assert list(s.windows()) == [win_a, win_b]
    s.cmd("pin", win_a, "top", "off")

    # On every desktop, which a program can ask for: it is there whichever one
    # its screen shows, and its menu, or the keys, take that back.
    s.cmd("focus", 1, win_a)
    s.cmd("pin", win_a, "desktops", "on")
    assert s.windows()[win_a]["every_desktop"] is True
    s.cmd("desktop", two, 3)
    current, windows = desktops(s)["HEADLESS-1"]
    assert current == 3 and windows[2] == [win_a] and windows[0] == [win_b], windows
    assert s.windows()[win_a]["visible"] and not s.windows()[win_b]["visible"]
    s.type(1, "everywhere\n")
    expect_file(a, "everywhere\n")
    s.cmd("key", 1, "alt+shift+p")
    s.cmd("desktop", two, 1)
    assert desktops(s)["HEADLESS-1"][1][2] == [win_a]  # it stayed where it was let go

    # The window's button in the panel has the same menu.
    right_click(s, two, *panel_item(s, "window", win_b))
    click_row(s, "move", two)
    assert sheet(s, two)["title"] and sheet_row(s, "send-2", two)["enabled"]
    click_row(s, "send-2", two)
    assert desktops(s)["HEADLESS-1"][1][1] == [win_b]
    s.screenshot("snap-and-pin")
    s.alive()


def test_arrange_then_full_screen(s):
    """Take a window away and back, then watch a film on each kind of desktop."""
    out = screen_name(s)
    for desktop, name in enumerate(("Writing", "Sketches", "Mail"), 1):
        s.cmd("desktop-name", out, desktop, text=name)
    names = desktop_names(s)
    for desktop in (1, 2):
        s.cmd("desktop", 1, desktop)
        settled(s)
        if desktop == 2:
            s.cmd("desktop-infinite", out, 2, "on")
        win = s.spawn_window(1, "foot -T Film -w 480x320 -e cat")["id"]
        if desktop == 1:
            arrange_and_carry(s, win)
        else:
            look(s, 1, "zoom", 0.5)
            look(s, 1, "pan", 80, -40)
        view, frame = look(s), frame_of(s.windows()[win])
        s.cmd("key", 1, "alt+shift+f")
        wait_for(lambda: frame_of(s.windows()[win]) == (0, 0, 1600, 900), "the whole screen")
        assert s.cursors()[1]["focus"] == win and not s.cmd("panel")["items"]
        made = desktop_names(s)
        assert made[desktop] and made[:desktop] + made[desktop + 1:] == names, made
        s.cmd("key", 1, "alt+shift+f")
        wait_for(lambda: frame_of(s.windows()[win]) == frame, "the film back in place")
        assert look(s) == view and s.cursors()[1]["focus"] == win and panel_windows(s) == [win]
        assert desktop_names(s) == names and desktops(s)[out][0] == desktop
        s.cmd("key", 1, "alt+q")
        wait_for(lambda: not s.windows(), "the film to close")
        assert desktop_names(s) == names and not s.cursors()[1]["focus"] and not panel_windows(s)


def windows_in_turn(s, phone=None):
    """Both bars keep opening order while Tab goes from window to window."""
    cursor = phone.cursor if phone else 1
    places = {}

    def check(focus, away=None):
        windows = s.windows()
        assert s.cursors()[cursor]["focus"] == focus, (focus, windows)
        assert {k: frame_of(w) for k, w in windows.items()} == places
        assert [k for k, w in windows.items() if w["minimized"]] == ([] if away is None else [away])
        if phone:
            tap(phone, "windows")
            rows = sheet(s, cursor)["rows"]
            assert [r["id"] for r in rows] == [f"window-{w}" for w in reversed(places)], rows
            assert [r["id"] for r in rows if r["value"] == "Minimized"] == (
                [f"window-{away}"] if away else [])
            phone.cmd("key", "Escape")
            assert not sheet(s, cursor) and s.cursors()[cursor]["focus"] == focus
        else:
            assert panel_windows(s) == list(places)

    def new(title, away=None):
        w = s.spawn_window(cursor, f"foot -T {title} -w 320x200 -e cat")
        places[w["id"]] = frame_of(w)
        check(w["id"], away)
        return w["id"]

    def turn(target, away=None):
        s.cmd("key", cursor, "alt", "down")
        s.cmd("key", cursor, "Tab")
        now = wait_for(lambda: s.cmd("launcher", cursor)["launcher"], "the switcher")
        for _ in range(([w["id"] for w in now["windows"]].index(target) - now["selected"]) % len(now["windows"])):
            s.cmd("key", cursor, "Tab")
        s.cmd("key", cursor, "alt", "up")
        check(target, away)

    a, b, c, d, e = [new(title) for title in "ABCDE"]
    for target in (a, b, c, d, e):
        turn(target)
    s.cmd("close", c)
    wait_for(lambda: c not in s.windows(), "C to close")
    del places[c]
    check(e)
    s.cmd("key", cursor, "alt+m")
    check(d, e)
    f = new("F", e)
    if phone:
        for width, height in ((844, 390), (390, 844)):
            s.cmd("audience", phone.id, "size", f"{width}x{height}")
            check(f, e)
            x, y, w, h = in_picture(phone, "F")
            assert x < width and x + w > 0 and 34 <= y < height, (x, y, w, h)
    for target in (a, b, d, f):
        turn(target, e)
    if phone:
        tap(phone, "windows")
        click_row(s, f"window-{e}", cursor)
    else:
        s.cmd("click", cursor, *panel_item(s, "window", e))
    check(e)


def test_windows_in_turn(s):
    windows_in_turn(s)


def test_windows_in_turn_on_a_phone(s):
    windows_in_turn(s, Own(s, "Pip", "390x844", home=True))


def test_fit_then_go_back(s):
    """Fit a drawing, add a palette, go elsewhere and come back to both."""
    home = Reopening(s)
    with home.session("drawing") as q:
        drawing_and_palette(q, home)


def test_full_screen_desktop(s):
    """As on a Mac: a full-screen window gets a desktop to itself, next to
    the one it was on, and that desktop goes when it leaves full screen. The
    panel comes back while a pointer is pushed against the top edge."""
    out = "HEADLESS-1"
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 500, 400)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1100, 600)
    win_b = s.terminal(two, b)["id"]
    time.sleep(0.3)

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    def panel_shown():
        return bool(s.cmd("panel")["items"])

    def screen():
        return next(d for d in s.cmd("desktops")["screens"] if d["output"] == out)

    floating = box(win_a)
    s.cmd("key", 1, "alt+shift+f")
    wait_for(lambda: box(win_a) == (0, 0, 1600, 900), "window A to take the whole screen")
    d = screen()
    assert d["current"] == 2 and d["windows"] == [[win_b], [win_a], [], [], []], d
    assert d["made_for"] == [0, win_a, 0, 0, 0] and d["names"][1], d
    assert not panel_shown()
    # The other person was taken along with the screen; their window is where it was.
    s.type(1, "alone\n")
    expect_file(a, "alone\n")

    # The top edge: the panel is back for as long as a pointer stays on it.
    s.cmd("move", two, 700, 0)
    wait_for(panel_shown, "the panel at the top edge")
    labels = [i for i in s.cmd("panel")["items"] if i["kind"] == "desktop"]
    assert len(labels) == 5 and labels[1]["width"] > labels[0]["width"], labels
    s.cmd("move", two, 700, 14)
    assert panel_shown()
    x, y = panel_item(s, "desktop", 1)
    s.cmd("move", two, x, y)
    s.cmd("button", two, "left")
    assert screen()["current"] == 1 and panel_shown()
    s.type(two, "back home\n")
    expect_file(b, "back home\n")
    s.cmd("desktop", two, 2)
    s.cmd("move", two, 700, 300)
    wait_for(lambda: not panel_shown(), "the panel to step aside again")

    # Its desktop cannot be taken away from under it, only left.
    assert s.q.cmd("desktop-remove", out, 2)["ok"] is False
    right_click(s, two, 700, 0)
    s.cmd("sheet", two, "desktop", out, 2)
    assert sheet_row(s, "remove", two)["label"] == "Leave full screen"
    click_row(s, "remove", two)
    wait_for(lambda: box(win_a) == floating, "window A back where it was")
    d = screen()
    assert d["current"] == 1 and sorted(d["windows"][0]) == [win_a, win_b] and \
        d["made_for"] == [0, 0, 0, 0], d
    assert panel_shown()

    # From desktop 3, it comes back to desktop 3.
    s.cmd("send", win_a, "desktop", 3)
    s.cmd("desktop", 1, 3)
    s.cmd("focus", 1, win_a)
    s.cmd("fullscreen", win_a, "on")
    wait_for(lambda: screen()["made_for"] == [0, 0, 0, win_a, 0], "a desktop after the third")
    assert screen()["current"] == 4
    s.cmd("fullscreen", win_a, "off")
    wait_for(lambda: len(screen()["names"]) == 4, "that desktop to go")
    d = screen()
    assert d["current"] == 3 and d["windows"][2] == [win_a], d

    # Closing the app takes its desktop with it.
    s.cmd("fullscreen", win_a, "on")
    wait_for(lambda: len(screen()["names"]) == 5, "a desktop for window A")
    s.cmd("close", win_a)
    wait_for(lambda: win_a not in s.windows(), "window A to close")
    wait_for(lambda: len(screen()["names"]) == 5 - 1, "its desktop to go with it")
    assert screen()["current"] == 3 and panel_shown()

    # An app that opens full screen gets one from the start.
    s.cmd("desktop", 1, 1)
    win_c = s.spawn_window(1, f"foot --fullscreen -e sh -c 'cat > {c}'")["id"]
    wait_for(lambda: box(win_c) == (0, 0, 1600, 900), "a window that opens full screen")
    wait_for(lambda: screen()["made_for"] == [0, win_c, 0, 0, 0], "its own desktop")
    assert screen()["current"] == 2 and screen()["windows"][0] == [win_b]
    s.type(1, "asked\n")
    expect_file(c, "asked\n")

    # Only ordinary desktops are remembered.
    assert "desktops." + out not in s.cmd("settings")["settings"] or \
        s.cmd("settings")["settings"]["desktops." + out] == "|||"

    # Switched off in Settings, it covers the desktop it is on instead.
    s.cmd("fullscreen", win_c, "off")
    wait_for(lambda: len(screen()["names"]) == 4, "four desktops again")
    s.cmd("set", "fullscreen", "window")
    s.cmd("fullscreen", win_c, "on")
    wait_for(lambda: box(win_c) == (0, 0, 1600, 900), "window C full screen in place")
    assert len(screen()["names"]) == 4 and screen()["current"] == 1
    time.sleep(0.3)
    s.screenshot("full-screen-desktop")
    s.alive()


def test_resize_keeps_the_other_sides(s):
    """Pulled by its top left corner, a window's bottom right one stays put,
    also when the app will not get as small as it is asked to."""
    win = s.spawn_window(1, "foot")
    time.sleep(0.4)
    win = s.windows()[win["id"]]
    right, bottom = win["x"] + win["width"], win["y"] + win["height"]
    s.cmd("move", 1, win["x"] + 1, win["y"] + 1)
    s.cmd("button", 1, "left", "down")
    for step in range(12):
        s.cmd("move", 1, win["x"] + 1 + step * 9, win["y"] + 1 + step * 7)
        now = s.windows()[win["id"]]
        assert (now["x"] + now["width"], now["y"] + now["height"]) == (right, bottom), (step, now)
        time.sleep(0.02)
    s.cmd("move", 1, right + 200, bottom + 200)
    time.sleep(0.3)
    s.cmd("button", 1, "left", "up")
    time.sleep(0.3)
    now = s.windows()[win["id"]]
    assert (now["x"] + now["width"], now["y"] + now["height"]) == (right, bottom), now
    assert now["width"] < win["width"] and now["height"] < win["height"]
    s.alive()


def test_in_front_over_the_edge(s):
    """Two windows of two screens, one of them over the edge of its own: which of them is
    in front there is seen on the other one."""
    from PIL import ImageChops
    a, b = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]
    s.cmd("move", 1, 1900, 300)
    right = s.spawn_window(1, "foot -w 400x200 -T right sleep 1000")["id"]
    s.cmd("move", 1, 400, 300)
    left = s.spawn_window(1, "foot -w 400x200 -T left sleep 1000")["id"]
    alone = s.spawn_window(1, "foot -w 400x200 -T alone sleep 1000")["id"]
    put(s, alone, 100, 550)
    put(s, right, 1610, 150)
    put(s, left, 1400, 200)
    w = s.windows()
    assert w[left]["output"] == a and w[left]["x"] + w[left]["width"] > 1640 and w[right]["output"] == b, w
    s.cmd("move", 1, 700, 800)
    look = lambda: s.cmd("shot", "screen", b)
    body = lambda shot: shot_image(shot).crop((0, 40, 1280, 720))
    of = lambda shot: shot["frame"].split("-")[3]  # (what is where; and not its bar)
    for front in (right, left, right):
        before = look()
        s.cmd("focus", 1, front)
        time.sleep(0.4)
        after = look()
        assert ImageChops.difference(body(before), body(after)).getbbox(), front
        assert of(before) != of(after), (before["frame"], after["frame"])
    for other in (right, alone):  # (it is already; and what is beside them makes no difference)
        s.cmd("focus", 1, other)
        assert of(look()) == of(after), other


def test_window_geometry_keeps_the_title_clear(s):
    """Neither the window nor a part of it can paint over its title. A menu can."""
    from PIL import Image
    s.cmd("move", 1, 600, 350)
    app = Told(s, 1)
    window = app.new("SSD-browser")
    s.cmd("move", 1, 1500, 850)

    def title_strip(label):
        c = s.windows()[window]["content"]
        x, y = c["x"], c["y"]
        with Image.open(s.screenshot(label)) as image:
            return image.crop((x, y - 9, x + c["width"], y)).convert("RGB")

    app.do("geometry", "SSD-browser", 16, 0, 284, 200)
    frame = s.windows()[window]
    assert frame["content"]["y"] - frame["y"] > 9, frame
    before = title_strip("before")
    # The blue surface and the white page both start nine pixels above the window.
    app.do("geometry", "SSD-browser", 16, 9, 284, 191)
    app.do("part", "page", "SSD-browser", 80, 0, 220, 30, "ffffff")
    c = s.windows()[window]["content"]
    assert (c["width"], c["height"]) == (284, 191), c
    x, y = c["x"], c["y"]
    wait_for(lambda: s.pixel("page", x + 150, y) == (255, 255, 255), "the page below the title")
    assert title_strip("title") == before, "the app painted over the title"

    # A held button must keep reporting surface coordinates, just like the press.
    app.listen()
    s.cmd("drag", 1, x + 40, y + 40, x + 68, y + 74)
    wait_for(lambda: len(app.heard("at")) == 2, "the press and release")
    assert app.heard("at") == ["at SSD-browser 56 49", "at SSD-browser 84 83"]

    # The menu straddles the top left corner. Use the part outside the frame.
    s.click_window(1, window)
    app.do("menu", "menu", "SSD-browser")
    wait_for(lambda: s.pixel("menu", x - 20, y - 12) == (51, 102, 153), "the menu outside the window")
    app.listen()
    s.cmd("click", 1, x - 20, y - 12)
    assert wait_for(lambda: app.heard("button"), "the press")[0] == "button menu down"
    s.alive()


def test_closing_window_keeps_its_clip(s):
    """A subsurface outside the geometry stays hidden while the rest fades out."""
    from PIL import Image
    # A busy machine can miss the entire 130 ms animation. Count only
    # a frame where the green page is still visible.
    for attempt in range(3):
        app = Told(s, 1)
        window = app.new("SSD-closing")
        app.do("geometry", "SSD-closing", 16, 20, 268, 180)
        app.do("part", "margin", "SSD-closing", 80, 0, 100, 18, "ff00ff")
        app.do("part", "page", "SSD-closing", 80, 60, 100, 60, "00ff00")
        s.cmd("move", 1, 1500, 850)
        settled(s)
        x, y = inside(s, window, 114, 0)
        # Told.do waits after the command. Catch the first frames of the fade.
        with open(app.fifo, "w") as fifo:
            fifo.write("hide SSD-closing\n")
        wait_for(lambda: window not in s.windows(), "the unmap", interval=0.002)
        with Image.open(s.screenshot(f"closing-{attempt}")) as image:
            image = image.convert("RGB")
            r, g, b = image.getpixel((x, y + 70))
            if g <= max(r, b) + 30:
                continue
            r, g, b = image.getpixel((x, y - 10))
            assert min(r, b) < g + 30, (r, g, b)
            return
    raise AssertionError("missed the closing window in all three captures")


test_closing_window_keeps_its_clip.env = {"QOO_ANIMATIONS": "on"}
test_closing_window_keeps_its_clip.settings = ""


def test_a_launch_is_good_for_a_window_it_opened(s):
    """An app that is told of an agent's launch may open a window for it, which
    the agent may use for as long as a person lets it. It gets nobody's else."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 3)
    token = lambda: Told(s, cid, agent=agent).token()  # (each is a launch)
    tokens = [token(), token(), token()]
    app = Told(s, 1)
    own = app.token()

    # The first window of a person's program, and one that a person's launch
    # asked for: neither was opened for the agent.
    for title, *more in (("first",), ("asked-for", "-", own)):
        window = app.new(title, *more)
        app.do("activate", title, tokens.pop())
        time.sleep(0.2)
        w = s.windows()[window]
        assert w["desktop"] == 1 and w["visible"] and usable(agent) == set(), w
        assert s.cursors()[1]["focus"] == window and "open_to" not in w

    # One that it opens for the agent.
    window = app.new("for-it", "-", tokens.pop())
    time.sleep(0.2)
    w = s.windows()[window]
    assert usable(agent) == {window} and w["open_to"] == [cid] and "started_by" not in w, w
    reply = s.cmd("window-open", window, cid, "off")
    assert reply["usable_by"] == [] and usable(agent) == set()

    # One that was there before the launch is none that it opened; one that
    # came after may be.
    later = token()
    earlier = app.new("earlier")
    app.do("activate", "earlier", token())
    time.sleep(0.2)
    assert usable(agent) == set() and s.windows()[earlier]["desktop"] == 1
    window = app.new("later")
    app.do("activate", "later", later)
    wait_for(lambda: usable(agent) == {window}, "it to be opened")
    assert s.windows()[window]["desktop"] == 3 and s.windows()[window]["open_to"] == [cid]
    s.alive()


def launch_for_window(s, agent, cid):
    """An app may already be running. Pass it what the new launch received."""
    with tempfile.NamedTemporaryFile(dir=s.dir, delete=False) as f:
        to = f.name
    reply = agent.cmd("spawn", cid, text=f"sh -c 'echo $XDG_ACTIVATION_TOKEN > {to}'")
    return reply["launch"], wait_for(lambda: read(to).strip(), "the token")


def test_late_activation_of_a_maximized_window(s):
    """An app already running maximizes before it says who asked for its new window."""
    first = "HEADLESS-1"
    second = s.cmd("output-add", "1280x720")["name"]
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    s.cmd("move", 1, 400, 300)

    def claim(name, output, desktop, zoom=1):
        app = Told(s, 1)
        app.new("existing-" + name)
        _, token = launch_for_window(s, agent, cid)
        title = "MAX-" + name
        window = app.new(title)
        area = s.outputs()[first]["usable"]
        wait_for(lambda: (w := s.windows()[window])["tile"] == "maximized" and
                 all(w[k] == area[k] for k in area), "the window to fill the original screen")
        assert s.cursors()[1]["focus"] == window
        app.do("activate", title, token)
        wait_for(lambda: s.cursors()[cid]["focus"] == window, "the opener to have the keys")
        area = s.outputs()[output]["usable"]

        def claimed():
            return next(w for w in agent.cmd("windows")["windows"] if w["id"] == window)
        w = wait_for(lambda: (w := claimed())["width"] == area["width"] * zoom and
                     w["height"] == area["height"] * zoom and w, "one screenful where it opened")
        assert (w["output"], w["desktop"], w["tile"]) == (output, desktop, "maximized"), w
        assert w["focused_by"] == [cid] and w["visible"] and w["in_view"], w
        assert area["x"] <= w["x"] <= area["x"] + area["width"] - w["width"], w
        assert area["y"] <= w["y"] <= area["y"] + area["height"] - w["height"], w

    assert agent.cmd("move", cid, 800, 450)["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    claim("desktop", first, 2)
    assert agent.cmd("desktop", cid, 1)["ok"]
    assert agent.cmd("move", cid, 2400, 400)["ok"]
    claim("monitor", second, 1)
    s.cmd("desktop-infinite", second, 1, "on")
    s.cmd("move", 1, 2200, 400)
    look(s, 1, "zoom", 0.5)
    s.cmd("move", 1, 400, 300)
    claim("infinite", second, 1, 0.5)
    s.alive()


def test_two_wait_for_one_launch(s):
    """Each line waits its turn. One result goes to just one of two connections."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "one")
    cid = share["cursor"]
    app = Told(s, 1)
    app.new("first")
    with contextlib.ExitStack() as stack:
        lines = [qooctl.Qoo(s.env["QOO_SOCKET"]) for _ in range(2)]
        for line in lines:
            stack.callback(line.sock.close)
            stack.callback(line.file.close)
            line.sock.settimeout(5)
            assert line.raw("as " + share["token"])["ok"]
        for opens in (True, False):
            name, token = launch_for_window(s, agent, cid)
            for line in lines:
                line.sock.sendall(f"launched {cid} {name}\nme\n".encode())
            assert agent.cmd("me")["cursor"]["id"] == cid
            assert not select.select([line.sock for line in lines], [], [], 0.1)[0]
            expected = {"ok": True, "launch": name, "state": "unconfirmed"}
            if opens:
                expected.update(state="matched", window=app.new("second", "-", token))
            replies = [json.loads(line.file.readline()) for line in lines]
            assert replies.count(expected) == 1, replies
            replies.remove(expected)
            stale = replies[0]
            assert refused(stale, "stale_ref") and stale["about"] == "launch" and not stale["dispatched"], stale
            for line in lines:
                assert json.loads(line.file.readline())["cursor"]["id"] == cid


test_two_wait_for_one_launch.env = {"QOO_LAUNCHED_MS": "2000"}


def test_asking_late_about_a_launch(s):
    """The wait is measured from the start, even when nobody asked at the time."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "one")
    cid = share["cursor"]
    app = Told(s, 1)
    app.new("first")
    early, token = launch_for_window(s, agent, cid)
    window = app.new("early", "-", token)
    late, token = launch_for_window(s, agent, cid)
    empty = agent.cmd("spawn", cid, text="true")
    time.sleep(empty["wait_ms"] / 1000 + 0.2)
    app.new("late", "-", token)
    start = time.monotonic()
    assert agent.cmd("launched", cid, early) == {"ok": True, "launch": early, "state": "matched", "window": window}
    for name in (empty["launch"], late):
        assert agent.cmd("launched", cid, name) == {"ok": True, "launch": name, "state": "unconfirmed"}
    assert time.monotonic() - start < 1


test_asking_late_about_a_launch.env = {"QOO_LAUNCHED_MS": "2000"}


def test_an_apps_name_takes_no_window_from_a_person(s):
    """The next window of an app that is running goes to who has just started
    the app again: not to an agent that only says its name, nor while a person
    is doing something there."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1, app_id="org.example.Editor")
    first = app.new("first")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 3)

    def next_window(command, title, person):
        app.do("next", "first", "key", title)
        agent.cmd("spawn", cid, text=command)
        s.cmd("focus", 1, first)
        if person:
            s.cmd("key", 1, "n")
        else:
            app.do("new", title)
        window = titled(s, title)["id"]
        time.sleep(0.2)
        return window, s.windows()[window]

    window, w = next_window("true editor", "nobodys", False)
    assert usable(agent) == set() and w["desktop"] == 1, w
    for i, command in enumerate(("true editor", ": editor", "sh -c 'exit 0' editor", "editor", "env A=b editor")):
        window, w = next_window(command, f"mine{i}", True)
        assert w["desktop"] == 1 and s.cursors()[1]["focus"] == window and "open_to" not in w, (command, w)
        assert usable(agent) == set(), command
    # With nobody there it is the likely one, and can be taken back.
    time.sleep(2.2)
    window, w = next_window("env A=b editor", "its", False)
    assert usable(agent) == {window} and w["open_to"] == [cid], w
    s.cmd("window-open", window, cid, "off")
    assert usable(agent) == set()
    s.alive()


def test_a_new_window_is_for_who_asked_for_it(s):
    """Of two in one app, the one who has just clicked gets the window that
    comes of it, whoever typed last."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    shared = app.new("shared")
    s.cmd("move", 1, 1000, 500)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", shared, cid, "on")
    agent.cmd("focus", cid, shared)
    agent.cmd("type", cid, text="x")
    app.do("next", "mine", "click", "opened")
    s.click_window(1, mine)
    agent.cmd("type", cid, text="x")
    opened = titled(s, "opened")["id"]
    time.sleep(0.2)
    assert s.cursors()[1]["focus"] == opened and usable(agent) == {shared}, s.windows()[opened]

    # And the agent, by a click of its own (with the person typing there).
    time.sleep(2.1)
    s.cmd("focus", 1, mine)
    s.type(1, "x")
    app.do("next", "shared", "click", "for-it")
    c = s.windows()[shared]["content"]
    assert agent.cmd("click", cid, c["x"] + 20, c["y"] + 20)["ok"]
    window = titled(s, "for-it")["id"]
    time.sleep(0.2)
    assert usable(agent) == {shared, window} and s.windows()[window]["open_to"] == [cid]
    assert s.cursors()[1]["focus"] == mine
    s.alive()


def test_a_full_screen_window_goes_with_its_desktop(s):
    """A window on a desktop that is open to an agent fills the screen: the
    agent may use it for as long as that desktop is open to it."""
    out = screen_name(s)
    app = Told(s, 1)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("desktop-use", out, 1, cid, "on")
    s.cmd("fullscreen", mine, "on")
    assert s.windows()[mine]["desktop"] == 2 and usable(agent) == {mine}
    assert s.cmd("desktops")["screens"][0]["open_to"][:3] == [[cid], [cid], []]
    # (It is not to be opened by itself: the window is.)
    assert not s.q.raw(f"desktop-use {out} 2 all on")["ok"]
    agent.cmd("focus", cid, mine)
    s.cmd("desktop-use", out, 1, cid, "off")
    assert usable(agent) == set() and s.cursors()[cid]["focus"] is None
    assert agent.raw(f"focus {cid} {mine}")["code"] == "denied"
    app.listen()
    assert agent.raw(f"type {cid} abc")["code"] == "denied"

    # The menu of that desktop has the window's own rows.
    s.cmd("sheet", 1, "desktop", out, 2)
    row = f"who-{person(s, cid)}"
    assert sheet_row(s, row)["pick"] == "see"
    pick(s, row, "use")
    wait_for(lambda: usable(agent) == {mine}, "it to be open")
    assert s.windows()[mine]["open_to"] == [cid]
    time.sleep(0.2)
    assert not app.heard("key")
    s.alive()


def test_bring_what_fills_a_side(s):
    """A window that fills half of the screen does so where it is brought, too; not on an
    infinite desktop, which has no sides."""
    alex = Own(s, "Alex")
    out = screen_name(s)
    w = s.spawn_window(alex.cursor, "foot -T half -w 420x300 -e cat")["id"]
    put(s, w, 300, 200)
    s.cmd("tile", w, "left")
    now = lambda: s.windows()[w]
    wait_for(lambda: now()["tile"] == "left" and (now()["x"], now()["width"]) == (0, 800), "it to be on the left")
    time.sleep(0.3)
    left = {k: now()[k] for k in ("x", "y", "width", "height")}

    def bring():
        s.cmd("sheet", alex.cursor, "mine")
        click_row(s, "bring", alex.cursor)
    s.cmd("send", w, "desktop", 2)
    bring()
    wait_for(lambda: now()["desktop"] == 1, "it to come")
    time.sleep(0.2)
    assert now()["tile"] == "left" and {k: now()[k] for k in left} == left, now()
    s.cmd("send", w, "desktop", 2)
    s.cmd("desktop-infinite", out, 1, "on")
    bring()
    wait_for(lambda: now()["desktop"] == 1 and now()["tile"] == "none", "it to be a window there")
    assert s.cursors()[alex.cursor]["focus"] == w
    s.alive()


def test_a_launch_among_many(s):
    """A program that takes its time is still known for what it was started by, however many
    others have been started since."""
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    app, to = Told(s, 1), os.path.join(s.dir, "handed")
    launch = agent.cmd("spawn", cid, text=f"sh -c 'echo $XDG_ACTIVATION_TOKEN > {to}'")["launch"]
    token = wait_for(lambda: os.path.exists(to) and read(to).strip(), "the token")
    for _ in range(150):  # (qoo remembers 64)
        s.cmd("spawn", 1, text="true")
    window = app.new("late", "-", token)
    told = agent.cmd("launched", cid, launch)
    assert told["state"] == "matched" and told["window"] == window, told
    s.alive()


def test_a_thin_frame_is_beside_what_is_in_it(s):
    """In a window that is shown small, the frame is a line all the same, all the way
    round; and the first letter of every line is not behind it."""
    s.cmd("move", 1, 800, 450)
    s.spawn_window(1, "foot -T text -o cursor.blink=no -o colors.background=000000 -o colors.foreground=ffffff -W 80x24 "
                      "sh -c 'stty -echo; for i in $(seq 23); do echo █; done; sleep 100'")
    s.cmd("move", 1, 1500, 880)
    alex = Own(s, "Alex", "390x750@3")
    alex.cmd("move", 195, 700)
    for zoom in (None, 0.31, 0.29, 0.24, 0.23, 0.21, 0.19, 0.17):
        if zoom:
            s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
            alex.cmd("view", "zoom", zoom)
            alex.cmd("view", "to", next(iter(s.windows())))
        time.sleep(0.3)
        seen = alex.see()
        w = seen["windows"][0]
        picture = alex.picture().convert("RGB")
        l, t, r, b = (3 * v for v in (w["x"], w["y"], w["x"] + w["width"], w["y"] + w["height"]))
        at = lambda x, y: picture.getpixel((round(x), round(y)))
        x, y = (l + r) / 2, t + (b - t) * 0.45
        # Along the middle: the frame, which is one point of theirs, and beside it
        # all of the first column.
        row = [at(l - 6 + n, y) for n in range(40)]
        first = next(n for n, p in enumerate(row) if max(p) - min(p) > 60)
        frame = row[first + 1]
        same = lambda p: all(abs(a - b) < 50 for a, b in zip(p, frame))
        assert [same(p) for p in row[first:first + 4]] == [True] * 3 + [False], (zoom, row)
        wide = sum(min(p) for p in row[first + 3:]) / 255
        cell = s.windows()[w["id"]]["width"] / 80 * seen["zoom"] * 3
        assert abs(wide - cell) < 1.6, (zoom, wide, cell, row)
        # All the way round, with its corners.
        across = [l - 6 + first + 1, next(r + 6 - n for n in range(15) if same(at(r + 6 - n, y))) - 1]
        down = [next(t - 6 + n for n in range(15) if same(at(x, t - 6 + n))) + 1,
                next(b + 6 - n for n in range(15) if same(at(x, b + 6 - n))) - 1]
        for x in across:
            for y in down:
                assert same(at(x, y)), (zoom, across, down, x, y, at(x, y), frame)
    s.alive()


def test_a_thin_frame_at_the_edge(s):
    """A window that is as big as the screen, shown small: all of it is there, up to
    the first and the last column and line of the picture."""
    s.cmd("output", "HEADLESS-1", "mode", "2560x1600")
    s.cmd("move", 1, 1200, 800)
    a = s.spawn_window(1, "foot -T full -o cursor.blink=no -o colors.background=20a040 -o colors-dark.background=20a040 "
                          "sh -c 'printf \"\\033[?25l\"; sleep 1000'")["id"]
    s.cmd("tile", a, "maximized")
    wait_for(lambda: s.windows()[a]["width"] == 2560, "it to be as big as the screen")
    s.cmd("move", 1, 2559, 1599)
    for size in ("320x240", "800x240"):  # (as wide as the picture; and as high)
        alex = Own(s, "Alex", size)
        alex.cmd("move", 5, 5)
        time.sleep(0.5)
        picture, zoom = alex.picture(), alex.see()["zoom"]
        assert zoom < 1 / 6, zoom  # (the frame is thinner than half a point then)
        x, y, w, h = in_picture(alex, "full")
        x, y, r, b = max(x, 0), max(y, 34), min(x + w, picture.width) - 1, min(y + h, picture.height) - 1
        assert (x, r) == (0, 319) if size == "320x240" else (y, b) == (34, 239), (x, y, r, b)
        green = lambda x, y: near(picture.getpixel((x, y)), (0x20, 0xa0, 0x40), 20)
        for px, py in ((x, (y + b) // 2), (r, (y + b) // 2), ((x + r) // 2, b)):
            at_edge = px in (0, picture.width - 1) or py == picture.height - 1
            assert green(px, py) or not at_edge, (size, zoom, px, py, picture.getpixel((px, py)))
        s.cmd("audience", alex.id, "end")
    s.alive()


def test_a_dialog_stays_in_front(s):
    """What an app asks is before the window it asks it for, also when that is
    clicked, and when something else was in front of both."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    app.new("letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    app.new("asks", "letter")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    app.new("sure", "asks")
    ids = {w["title"]: n for n, w in s.windows().items()}
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    front = lambda: [t for t in order() if t in ("letter", "asks", "sure")]
    first = front()
    assert set(first) == {"letter", "asks", "sure"}
    ends = first if first[0] == "sure" else first[::-1]
    assert ends == ["sure", "asks", "letter"], first
    b = s.spawn_window(1, "foot -T over -w 600x500 sh -c 'sleep 1000'")["id"]
    s.cmd("focus", 1, ids["letter"])
    assert s.cursors()[1]["focus"] == ids["letter"] and front() == first, front()
    where = order().index("over")
    assert where == (3 if first[0] == "sure" else 0), order()
    x, y, w, h = (s.windows()[ids["asks"]][k] for k in ("x", "y", "width", "height"))
    l = s.windows()[ids["letter"]]
    s.cmd("close", ids["sure"])
    app.do("hide", "sure")
    assert l["x"] < x + 40 < l["x"] + l["width"] and l["y"] < y + 40 < l["y"] + l["height"], (l, x, y)
    s.cmd("move", 1, 40, 880)
    s.cmd("click", 1, l["x"] + 8, l["y"] + 8)
    s.cmd("move", 1, 40, 880)
    assert s.cursors()[1]["focus"] == ids["letter"]
    assert near(s.pixel("dialog", x + 40, y + 40), (0x22, 0x22, 0xcc), 6), s.pixel("dialog", x + 40, y + 40)
    # One that stays on top is above both; and it is not above that.
    s.cmd("pin", b, "top")
    s.cmd("focus", 1, ids["letter"])
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]][::1 if first[0] == "sure" else -1]
    assert order() == ["over", "asks", "letter"], order()
    # In front already, there is nothing new: what a program has seen is still so.
    frame = lambda: s.cmd("shot", "cursor", 1)["frame"]
    was = frame()
    s.cmd("focus", 1, ids["letter"])
    assert frame() == was
    s.cmd("pin", b, "top", "off")
    assert frame() != was
    for who in (ids["letter"], b):
        was = frame()
        s.cmd("focus", 1, who)
        assert frame() != was, who
    # With the window it belongs to it stays on top, and before that.
    s.cmd("pin", ids["letter"], "top")
    c = s.spawn_window(1, "foot -T third -w 700x600 sh -c 'sleep 1000'")["id"]
    for who in (c, b, ids["letter"], c, ids["asks"], ids["letter"]):
        s.cmd("focus", 1, who)
        assert order()[:2] == ["asks", "letter"], (who, order())
    s.cmd("move", 1, 40, 880)
    assert near(s.pixel("dialog", x + 40, y + 40), (0x22, 0x22, 0xcc), 6), s.pixel("dialog", x + 40, y + 40)
    app.do("plain", "asks")
    s.cmd("click", 1, x + 40, y + 40)
    wait_for(lambda: app.heard("button") == ["button asks down", "button asks up"], f"it to be pressed: {app.said()[-9:]}")
    # What opens when whoever asked for it is gone has nobody in it, and is not put
    # over what is pinned either.
    two, three = [s.cmd("cursor-new", n)["cursor"]["id"] for n in ("Robin", "Kim")]
    s.cmd("move", three, 60, 880)
    s.cmd("spawn", two, text="sleep 1; exec foot -T late -w 1590x850 sh -c 'sleep 1000'")
    time.sleep(0.3)
    s.cmd("cursor-remove", two)
    wait_for(lambda: "late" in order(), "the late one")
    late = next(w for w in s.windows().values() if w["title"] == "late")
    assert not late["focused_by"], late
    settled(s)
    assert order()[:2] == ["asks", "letter"], order()
    s.cmd("move", 1, 40, 880)
    assert near(s.pixel("dialog", x + 40, y + 40), (0x33, 0x66, 0x99), 6), s.pixel("dialog", x + 40, y + 40)
    # A new one comes before it too, and one that comes from that; and there may be
    # many of them.
    s.cmd("focus", 1, c)
    app.new("again", "letter")
    app.new("sure", "again")
    s.cmd("focus", 1, ids["letter"])
    assert order()[:4] in (["sure", "again", "asks", "letter"], ["asks", "sure", "again", "letter"]), order()
    s.cmd("pin", ids["letter"], "top", "off")
    s.cmd("focus", 1, c)
    assert order()[0] == "third" and order()[-1] in ("over", "letter"), order()
    for n in range(18):
        app.new(f"no{n}", "letter")
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, ids["letter"])
    assert order().index("letter") == 21 and order()[22] == "third", order()
    # One that is on another desktop stays where it is there: somebody is at it.
    s.cmd("send", ids["asks"], "desktop", 2)
    s.cmd("send", b, "desktop", 2)
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("desktop", 2)
    s.cmd("focus", alex.cursor, b)
    there = lambda: [w["title"] for w in alex.see()["windows"]]
    was = there()
    assert sorted(was) == ["asks", "over"]
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, ids["letter"])
    assert there() == was
    s.alive()


def test_a_dialog_and_who_is_beside_it(s):
    """What is in front of what goes by the desktop each is on: nothing gets in front
    somewhere because of a click elsewhere. And what comes back to its window is before
    that."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    app.new("letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    app.new("asks", "letter")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    letter, asks = [next(n for n, w in s.windows().items() if w["title"] == t) for t in ("letter", "asks")]
    red, green, blue = (0xcc, 0x22, 0x22), (0x20, 0xa0, 0x40), (0x22, 0x22, 0xcc)
    x, y = (s.windows()[asks][k] + 60 for k in ("x", "y"))
    w = s.windows()[letter]
    assert w["x"] < x < w["x"] + w["width"] and w["y"] < y < w["y"] + w["height"], (w, x, y)
    s.cmd("move", 1, 1580, 880)
    front = lambda: next((n for n, c in (("letter", red), ("asks", blue), ("over", green))
                          if near(s.pixel("beside", x, y), c, 8)), None)
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    ahead = 1 if order()[0] == "asks" else -1
    assert front() == "asks", order()
    # The window is on another desktop, and its question on every one, behind something.
    s.cmd("send", letter, "desktop", 2)
    s.cmd("pin", asks, "desktops")
    b = s.spawn_window(1, "foot -T over -o colors.background=20a040 -o colors-dark.background=20a040 -w 500x400 sh -c 'sleep 1000'")["id"]
    put(s, b, x - 100, y - 100)
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", 1, b)
    settled(s)
    assert front() == "over"
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("desktop", 2)
    settled(s)
    frame = lambda: s.cmd("shot", "cursor", 1)["frame"]
    was = frame()
    s.cmd("focus", alex.cursor, letter)
    settled(s)
    assert front() == "over" and frame() == was, order()
    # (Where both are in one picture, the question is before the window all the same.)
    alex.cmd("move", 990, 690)
    at = alex.spot("asks", 60, 60)
    assert near(alex.pixel(*at), blue, 8), alex.pixel(*at)
    # It is with its window again, which has been in front meanwhile.
    s.cmd("pin", asks, "desktops", "off")
    s.cmd("send", letter, "desktop", 1)
    s.cmd("send", asks, "desktop", 2)
    s.cmd("focus", 1, letter)
    settled(s)
    assert front() == "letter", order()
    s.cmd("send", asks, "desktop", 1)
    settled(s)
    assert front() == "asks", order()
    # On top with its window, and not any more when that is put away.
    s.cmd("pin", b, "top")
    s.cmd("pin", letter, "top")
    settled(s)
    assert front() == "asks", order()
    was = frame()
    s.cmd("minimize", letter)
    settled(s)
    assert front() == "over" and frame() != was, order()
    s.alive()


def test_all_of_them_move(s):
    """A screen goes, with windows on it that are pinned on top and dialogs of theirs:
    each of them is on another one then, and back when it is there again."""
    first = screen_name(s)
    other = s.cmd("output-add", "1280x720")["name"]
    s.cmd("move", 1, 2200, 300)
    app = Told(s, 1)
    ids = {}
    for n in "abc":
        ids["one" + n] = app.new("one" + n)
        ids["asks" + n] = app.new("asks" + n, "one" + n)
    where = lambda: {w["title"]: w["output"] for w in s.windows().values()}
    order = lambda: [w["title"] for w in s.cmd("windows")["windows"]]
    assert set(where().values()) == {other}, where()
    for how in (("output", other, "off"), ("output", other, "on"), ("output-remove", other)):
        # (Each pinned one first, and what it asks after that: they are to change places
        # as soon as one of them has moved.)
        for n in "bca":
            s.cmd("pin", ids["one" + n], "top")
        s.cmd("focus", 1, ids["onea"])
        s.cmd(*how)
        now = other if how[-1] == "on" else first
        assert set(where().values()) == {now}, (how, where())
        assert all(order().index("asks" + n) < order().index("one" + n) for n in "abc"), (how, order())
        for n in "bca":
            s.cmd("pin", ids["one" + n], "top", "off")
    s.alive()


def test_a_free_window_they_may_use(s):
    """Somebody comes to a desktop where the window in front is one they may only look
    at. They are given the next one to type in, and not none."""
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    ids = {name: app.new(name) for name in ("theirs", "front")}
    for name in ids:
        s.cmd("send", ids[name], "desktop", 2)
    alex = Own(s, "Alex", "1000x700")
    level(s, alex.cursor, "window", ids["front"], "see")
    assert [w["title"] for w in s.cmd("windows")["windows"]][0] == "front"
    assert s.cursors()[alex.cursor]["focus"] is None
    alex.cmd("desktop", 2)
    assert s.cursors()[alex.cursor]["focus"] == ids["theirs"], s.cursors()[alex.cursor]
    s.alive()


def test_in_front_where_it_is_drawn(s):
    """What the list has in front is drawn in front: a window that comes back, one that
    is somebody's dialog from now on, and the dialog of a dialog that is elsewhere."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    colors = {"red": "cc2222", "blue": "2222cc", "green": "20a040"}
    for name in colors:
        app.new(name)
        app.do("spot", name, 0, 0, 400, 300, colors[name])
    ids = {w["title"]: n for n, w in s.windows().items()}
    x, y = (max(s.windows()[n][k] for n in ids.values()) + 40 for k in ("x", "y"))  # (on all of them)
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("move", 990, 690)
    s.cmd("move", 1, 1580, 880)

    def front():
        """In both pictures, and for a click."""
        settled(s)
        time.sleep(0.4)
        name_of = lambda got: next((n for n, c in colors.items() if near(got, bytes.fromhex(c), 8)), got)
        there = s.windows()[ids["red"]]
        told = next(w for w in alex.see()["windows"] if w["id"] == ids["red"])
        k = told["width"] / there["width"]
        got = {name_of(s.pixel("front", x, y)), name_of(alex.pixel(
            round(told["x"] + (x - there["x"]) * k), round(told["y"] + (y - there["y"]) * k)))}
        listed = [w["title"] for w in s.cmd("windows")["windows"] if w["desktop"] == 1 and not w["minimized"]
                  and w["title"] in colors]
        assert got == {listed[0]}, (got, listed)
        return listed[0]
    assert front() == "green"
    s.cmd("focus", 1, ids["blue"])
    assert front() == "blue"
    # (What is behind the other as it was drawn, and is the first of them again.)
    s.cmd("focus", 1, ids["green"])
    assert front() == "green"
    app.do("hide", "blue")
    s.cmd("move", 1, 500, 400)
    app.do("show", "blue")
    ids["blue"] = titled(s, "blue")["id"]
    s.cmd("move", 1, 1580, 880)
    assert front() == "blue"
    # It has a window it belongs to only now.
    s.cmd("focus", 1, ids["red"])
    assert front() == "red"
    app.do("child", "blue", "red")
    assert front() == "blue"
    # A dialog of that dialog, which is somewhere else.
    app.do("child", "green", "blue")
    assert front() == "green"
    for name in ("blue", "green"):
        s.cmd("send", ids[name], "desktop", 2)
    s.cmd("focus", 1, ids["red"])
    assert front() == "red"
    s.cmd("send", ids["green"], "desktop", 1)
    assert front() == "green"
    app.do("child", "green", "-")
    s.cmd("focus", 1, ids["red"])
    assert front() == "red"
    s.alive()


def test_the_one_they_asked_for(s):
    """The window that is brought up to them goes while they press. They are in the
    other then: if they ask for that, it is brought up too, and else they see all."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 500x250 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 500x250 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", 1, s.spawn_window(1, "foot -T mine -w 200x80 sh -c 'sleep 1000'")["id"])
    alex = Own(s, "Alex", "390x700")
    near_ = lambda: s.cmd("view", alex.cursor)["near"]
    for asked in (False, True):
        s.cmd("focus", alex.cursor, a)
        alex.cmd("view", "near", a)
        time.sleep(0.6)
        assert near_() == a
        alex.cmd("move", *alex.spot("one", 60, 60))
        alex.cmd("button", "left", "down")
        s.cmd("minimize", a)
        assert s.cursors()[alex.cursor]["focus"] == b
        if asked:
            s.cmd("focus", alex.cursor, b)
        alex.cmd("button", "left", "up")
        wait_for(lambda: near_() == (b if asked else 0), f"what they see next: {asked}", timeout=2)
        time.sleep(0.5)
        assert near_() == (b if asked else 0) and s.cursors()[alex.cursor]["focus"] == b
    s.alive()
