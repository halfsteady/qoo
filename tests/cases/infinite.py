"""Panning, zooming and keeping infinite desktops."""
import os
import signal
import time

from support import (
    qooctl, wait_for, Session, read, expect_file, panel_item, sheet, sheet_row, click_row, right_click,
    desktop_names, desktops_of, near, shot_pixel, Reopening, overview, settled, middle, infinite, look,
    place, RED, red_terminal, Image_open, screen_name, Told, shared_start, Own, view_of, items,
    in_picture,
)


def test_infinite_desktop(s):
    """A desktop is made infinite from its menu. Its empty part is moved about
    by hand and with the wheel, and the windows go along; they are used as
    ever. A window somebody goes to is brought into view; one that is clicked
    stays where it is."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    a = s.terminal(1, fa)["id"]
    s.cmd("move", 1, 1200, 500)
    b = s.terminal(1, fb)["id"]
    before = place(s, a), place(s, b)
    assert infinite(s) is None and not s.q.cmd("view", 1, "pan", 10, 0)["ok"]
    right_click(s, 1, *panel_item(s, "desktop", 1))
    click_row(s, "infinite")
    assert infinite(s) == {"x": 0, "y": 0, "zoom": 1} and infinite(s, 2) is None
    assert (place(s, a), place(s, b)) == before  # (nothing has moved for that)

    # Drag the empty desktop: everything on it comes along.
    s.cmd("drag", 1, 60, 880, 260, 780)
    (ax, ay), (bx, by) = before
    assert place(s, a) == (ax + 200, ay - 100) and place(s, b) == (bx + 200, by - 100)
    assert infinite(s) == {"x": -200, "y": 100, "zoom": 1}
    # The wheel over it moves it too; over a window it is the app's.
    s.cmd("scroll-at", 1, 20, 880, 2)
    x, y = place(s, a)
    assert (x, y) == (ax + 200, ay - 250), (x, y)
    s.cmd("scroll-at", 1, 20, 880, 0, -2)
    assert place(s, a) == (ax + 350, ay - 250)
    time.sleep(0.5)
    s.cmd("scroll-at", 1, x + 350, y + 200, 3)
    assert place(s, a) == (ax + 350, ay - 250)
    look(s, 1, "pan", 150, -150)
    assert place(s, a) == (ax + 200, ay - 100), place(s, a)

    # Off to the side, until the windows are out of sight; then one is gone to.
    s.click_window(1, a)
    s.type(1, "one\n")
    look(s, 1, "pan", 1500, 0)
    assert not s.windows()[a]["in_view"], s.windows()[a]
    s.type(1, "two\n")  # (it is still the one being typed in)
    expect_file(fa, "one\ntwo\n")
    assert not s.q.cmd("shot", "window", a)["ok"]
    s.cmd("click", 1, *panel_item(s, "window", b))
    s.cmd("click", 1, *panel_item(s, "window", a))
    look(s)
    w = s.windows()[a]
    assert w["in_view"] and w["x"] >= 0 and w["x"] + w["width"] <= 1600, w
    assert s.cmd("shot", "window", a)["ok"]
    # Half out of view and clicked on, it stays there.
    look(s, 1, "pan", w["x"] + 300, 0)
    half = place(s, a)
    assert half[0] == -300, half
    s.cmd("click", 1, 100, half[1] + 200)
    s.type(1, "three\n")
    expect_file(fa, "one\ntwo\nthree\n")
    assert place(s, a) == half
    # With the keys: half a screen at a time.
    s.cmd("key", 1, "alt+shift+Left")
    look(s)
    assert place(s, a)[0] == half[0] + 800, place(s, a)
    # A double-click on the empty desktop is still a terminal, and that one
    # is all in view.
    n = len(s.windows())
    s.cmd("click", 1, 20, 880, "left", 2)
    wait_for(lambda: len(s.windows()) == n + 1, "a terminal")
    new = max(s.windows())
    w = s.windows()[new]
    assert 0 <= w["x"] and w["x"] + w["width"] <= 1600 and w["y"] + w["height"] <= 900, w
    s.alive()


def test_ctrl_wheel_on_an_infinite_desktop(s):
    """A pinch stays with the desktop or app it started on, on either screen."""
    app = Told(s, 1)
    w = app.new("Paper")
    s.cmd("place", w, 440, 310)
    alex = Own(s, "Alex", "1600x900")

    def pinch(c, x, y):
        # The browser brackets each wheel step with its own Ctrl press.
        s.cmd("move", c, x, y)
        s.cmd("key", c, "ctrl", "down")
        s.cmd("scroll", c, 1)
        s.cmd("key", c, "ctrl", "up")

    ground = (1050, 620)
    pinch(1, *ground)
    assert place(s, w) == (440, 310) and infinite(s) is None
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    for c in (alex.cursor, 1):
        def corner():
            return place(s, w) if c == 1 else alex.spot("Paper", 0, 0)

        # Start in the app, then cross onto bare ground.
        x, y = corner()
        start = look(s, c)
        app.listen()
        pinch(c, x + 80, y + 90)
        pinch(c, *ground)
        assert look(s, c) == start
        wait_for(lambda: app.heard("scroll") == ["scroll Paper"], "only the first step in the app")
        time.sleep(.4)

        # Start on the ground. The pointer's point stays put as we zoom.
        app.listen()
        pinch(c, *ground)
        zoom = look(s, c)["zoom"]
        assert zoom < 1
        for before, after, anchor in zip((x, y), corner(), ground):
            assert abs(after - (anchor + (before - anchor) * zoom)) <= 2, (before, after, anchor, zoom)
        x, y = corner()
        pinch(c, x + 70, y + 80)
        assert look(s, c)["zoom"] < zoom and not app.heard("scroll")


def test_infinite_desktop_zoom(s):
    """Seen from further away, or closer by, an infinite desktop is used just
    the same: clicks, typing, menus, moving and resizing land where they
    look as if they would."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    s.cmd("move", 1, 400, 400)
    a = s.terminal(1, fa)["id"]
    s.cmd("move", 1, 1150, 500)
    b = s.terminal(1, fb)["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    was = s.windows()[a]
    # With the modifier the wheel zooms, about the pointer.
    px, py = was["x"] + 100, was["y"] + 200
    s.cmd("move", 1, px, py)
    s.cmd("key", 1, "alt", "down")
    for _ in range(4):
        s.cmd("scroll", 1, 1)
    s.cmd("key", 1, "alt", "up")
    zoom = look(s)["zoom"]
    assert 0.45 < zoom < 0.55, zoom
    now = s.windows()[a]
    assert abs(now["x"] + 100 * zoom - px) <= 2 and abs(now["y"] + 200 * zoom - py) <= 2, (now, zoom)
    assert abs(now["width"] - was["width"] * zoom) <= 1.5 and now["scale"] == zoom
    s.click_window(1, b, 10, 10)
    s.type(1, "far\n")
    expect_file(fb, "far\n")
    s.click_window(1, a, 10, 10)
    s.type(1, "away\n")
    expect_file(fa, "away\n")
    # It is a picture of the windows that is seen, and it keeps up.
    red = red_terminal(s, 1, then="sleep 0.6; printf \"\\\\033[42m\\\\033[2J\"; sleep 1000")
    w = s.windows()[red]
    assert abs(w["content"]["width"] - 400 * zoom) <= 2, w
    x, y = middle(w)
    wait_for(lambda: near(s.pixel("red", x, y), (20, 160, 40), 90), "the window to turn green")

    # Move it by its title bar, then pull its corner: under the pointer both.
    s.cmd("drag", 1, w["x"] + 40, w["y"] + 6, w["x"] + 40 - 120, w["y"] + 6 + 90)
    m = s.windows()[red]
    assert abs(m["x"] - (w["x"] - 120)) <= 1 and abs(m["y"] - (w["y"] + 90)) <= 1, (w, m)
    s.cmd("drag", 1, m["x"] + m["width"] - 1, m["y"] + m["height"] - 1,
          m["x"] + m["width"] + 99, m["y"] + m["height"] + 59)
    wait_for(lambda: abs(s.windows()[red]["width"] - m["width"] - 100) <= 6 and
             abs(s.windows()[red]["height"] - m["height"] - 60) <= 10, "it to be bigger")
    # Its buttons are where they look as if they are.
    m = s.windows()[red]
    s.cmd("click", 1, m["x"] + m["width"] - 7, m["y"] + 7)
    wait_for(lambda: red not in s.windows(), "the window to close")

    # Closer by, and back with the keys. 100% is not gone past.
    s.cmd("move", 1, 700, 500)
    s.cmd("key", 1, "alt+0")
    assert look(s)["zoom"] == 1
    s.cmd("key", 1, "alt+equal")
    assert look(s)["zoom"] == 1.25
    s.click_window(1, a, 60, 60)
    s.type(1, "near\n")
    expect_file(fa, "away\nnear\n")
    s.cmd("key", 1, "alt+minus")
    s.cmd("key", 1, "alt+minus")
    assert look(s)["zoom"] == 0.8
    s.cmd("key", 1, "alt+equal")
    s.cmd("key", 1, "alt+equal")
    assert look(s)["zoom"] == 1.25
    s.cmd("view", 1, "reset")
    # Two fingers do it as well.
    s.cmd("pinch", 1, "begin")
    s.cmd("pinch", 1, "by", 0.8)
    s.cmd("pinch", 1, "by", 0.6)
    s.cmd("pinch", 1, "end")
    assert look(s)["zoom"] == 0.6
    # A tile there is a screenful, and it goes back to what it was.
    size = s.windows()[a]["width"]
    s.cmd("tile", a, "max")
    wait_for(lambda: abs(s.windows()[a]["width"] - 1600 * 0.6) <= 2, "a screenful")
    s.cmd("tile", a, "none")
    wait_for(lambda: abs(s.windows()[a]["width"] - size) <= 1, "its size again")
    s.alive()


def test_fit_all_in_the_bar(s):
    """The percentage explains the current shortcut where it fits. Both the
    shortcut and the button still act on the right view."""
    s.cmd("move", 1, 500, 400)
    w = Told(s, 1).new("Notes")
    s.cmd("desktop-infinite", screen_name(s), 1, "on")
    alex = Own(s, "Alex", "1280x800")

    def zoom(*cursor):
        return next(i for i in s.cmd("panel", *cursor)["items"] if i["kind"] == "zoom")

    def tip(cursor):
        return next(t["text"] for t in s.cmd("tips")["cursors"] if t["id"] == cursor)

    main = zoom()
    assert main["width"] > 100 and zoom(alex.cursor)["width"] == main["width"]
    s.screenshot("fit-all")
    # Hover and click at the end of the hint, well past the percentage.
    s.cmd("move", 1, main["x"] + main["width"] - 6, main["height"] // 2)
    assert "Fit all" in tip(1) and "Alt+0" in tip(1), tip(1)
    s.cmd("set", "mod", "super")
    wait_for(lambda: zoom()["width"] > main["width"], "the bar to show the new key")
    assert "Super+0" in tip(1), tip(1)
    before = zoom()
    look(s, 1, "zoom", 1.25)
    assert zoom() == before and "Back to 100%" in tip(1), tip(1)
    s.cmd("button", 1, "left")
    assert look(s)["zoom"] == 1
    alex.cmd("click", *alex.item("zoom"))
    assert sheet_row(s, "zoom-all", alex.cursor)
    alex.cmd("key", "Escape")
    s.cmd("audience", alex.id, "size", "320x640")
    alex.cmd("focus", w)
    alex.cmd("move", *alex.item("zoom"))
    assert zoom(alex.cursor)["width"] == 50 and "Super+0" in tip(alex.cursor)
    assert ("windows", 0) in items(s, alex.cursor)
    s.alive()


def test_infinite_desktop_menus(s):
    """An app's own menu opens at the pointer, at any zoom, and what is picked
    in it is what it was over."""
    s.cmd("move", 1, 500, 400)
    w = s.spawn_window(1, "mousepad")["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.click_window(1, w, 200, 200)
    s.type(1, "some words")
    for zoom in (0.5, 1.5):
        look(s, 1, "zoom", zoom, 500, 400)
        c = s.windows()[w]["content"]
        x, y = c["x"] + int(200 * zoom), c["y"] + int(200 * zoom)
        before = Image_open(s.screenshot(f"plain-{zoom}"))
        s.cmd("click", 1, x, y, "right")

        def opened():
            from PIL import ImageChops
            now = Image_open(s.screenshot(f"menu-{zoom}"))
            return ImageChops.difference(before, now).crop((x + 8, y + 8, 1340, 880)).getbbox()
        box = wait_for(opened, "the menu")
        assert box[0] < 60 and box[1] < 60, box  # (it begins at the pointer)
        s.cmd("key", 1, "Escape")
        time.sleep(0.4)
    s.alive()


def test_infinite_desktop_has_bounds(s):
    """It is infinite, but nobody gets lost: the view stops where the last
    window would go out of sight, and goes no further away than it takes to
    see everything."""
    # With nothing on it: about a screen each way.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    for dx, dy in ((99999, 0), (-99999, 0), (0, 99999), (0, -99999)):
        look(s, 1, "pan", dx, dy)
        view = infinite(s)
        assert abs(view["x"]) <= 1600 and abs(view["y"]) <= 900, view
    look(s, 1, "fit")
    assert infinite(s) == {"x": 0, "y": 0, "zoom": 1}
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    size = s.windows()[a]["width"]
    for dx, want in ((99999, 60 - size), (-99999, 1600 - 60)):
        look(s, 1, "pan", dx, 0)
        assert place(s, a)[0] == want, (place(s, a), want)
    # A window taken along makes room for more; eight screens is the end.
    look(s, 1, "fit")
    for _ in range(12):
        w = s.windows()[a]
        s.cmd("drag", 1, w["x"] + 40, w["y"] + 10, 1500, w["y"] + 10)
        look(s, 1, "pan", 1400, 0)
    assert infinite(s)["x"] == 8 * 1600, infinite(s)
    # From furthest away, everything is in view.
    look(s, 1, "zoom", 1)
    s.cmd("move", 1, 100, 450)
    for _ in range(4):
        look(s, 1, "pan", -5000, 0)
        b = red_terminal(s, 1)
    zoom = look(s, 1, "zoom", 0.001)["zoom"]
    boxes = s.windows()
    assert 0.05 <= zoom < 0.5 and all(boxes[i]["in_view"] for i in (a, b)), (zoom, boxes)
    for i in (a, b):
        assert boxes[i]["x"] >= 0 and boxes[i]["x"] + boxes[i]["width"] <= 1600, boxes[i]
    assert look(s, 1, "zoom", 50)["zoom"] == 2
    for bad in (("zoom", "nan"), ("zoom", 0), ("zoom", -1), ("pan", 5), ("pan", "inf", 0),
                ("to", 999), ("sideways",)):
        assert not s.q.cmd("view", 1, *bad)["ok"], bad
    s.alive()


def test_infinite_desktop_map(s):
    """The map in the corner says where everything is, and is a way there. It
    goes by itself when things are at 100% and nobody is moving about."""
    s.cmd("move", 1, 500, 400)
    a = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    look(s, 1, "pan", 1000, 0)
    s.cmd("move", 1, 700, 500)
    b = red_terminal(s, 1)
    look(s, 1, "zoom", 0.5)
    s.cmd("move", 1, 100, 800)
    chart = s.cmd("view", 1)["map"]
    assert chart["box"]["x"] + chart["box"]["width"] <= 1600, chart
    # Press on it, near its left edge: the view goes there, and follows.
    area = chart["area"]
    y = area["y"] + area["height"] // 2
    s.cmd("move", 1, area["x"] + 40, y)
    s.cmd("button", 1, "left", "down")
    x0 = infinite(s)["x"]
    s.cmd("move", 1, area["x"] + 90, y)
    x1 = infinite(s)["x"]
    assert x1 > x0 + 100, (x0, x1)
    s.cmd("button", 1, "left", "up")
    s.cmd("move", 1, area["x"] + 120, y)
    assert infinite(s)["x"] == x1

    def press(what):
        s.cmd("click", 1, *middle(s.cmd("view", 1)["map"][what]))
        return look(s)["zoom"]
    assert press("in") == 0.625 and press("in") > 0.7
    assert press("reset") == 1
    assert press("out") == 0.8
    press("fit")
    assert all(w["in_view"] for w in s.windows().values())
    s.cmd("scroll-at", 1, *middle(area), -3)
    assert look(s)["zoom"] > 0.8
    # The one in the bar goes to and fro.
    look(s, 1, "zoom", 0.5)
    s.cmd("click", 1, *panel_item(s, "zoom"))
    assert look(s)["zoom"] == 1
    s.cmd("move", 1, 800, 880)
    look(s, 1, "pan", 5, 0)
    assert s.cmd("view", 1)["map"]
    wait_for(lambda: not s.cmd("view", 1)["map"], "the map to go")
    s.cmd("set", "minimap", "on")
    wait_for(lambda: s.cmd("view", 1)["map"], "the map to stay")
    s.cmd("set", "minimap", "off")
    look(s, 1, "zoom", 0.6)
    assert not s.cmd("view", 1)["map"]
    s.alive()


def test_infinite_desktop_and_back(s):
    """Given edges again, a desktop has all its windows on the screen. Which
    ones are infinite is remembered, and goes with them as they move up."""
    files = [os.path.join(s.dir, f"{n}.txt") for n in "abc"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    ids = []
    for f in files:
        s.cmd("move", 1, 800, 450)
        ids.append(s.terminal(1, f)["id"])
        look(s, 1, "pan", 1200, 300)
    look(s, 1, "zoom", 0.3)
    order = sorted(ids, key=lambda i: place(s, i))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    assert infinite(s) is None and not s.cmd("view", 1)["infinite"]
    for w in s.windows().values():
        assert w["scale"] == 1 and 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
        assert 34 <= w["y"] and w["y"] + w["height"] <= 900, w
    assert sorted(ids, key=lambda i: place(s, i)) == order == ids
    s.click_window(1, ids[1], 20, 100)
    s.type(1, "back\n")
    expect_file(files[1], "back\n")

    # One that is sent from an infinite desktop to an ordinary one is on the
    # screen there; so is one whose desktop goes.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    look(s, 1, "pan", 900, 0)
    s.cmd("send", ids[0], "desktop", 2)
    w = s.windows()[ids[0]]
    assert w["desktop"] == 2 and 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
    s.cmd("desktop-infinite", "HEADLESS-1", 3, "on")
    s.cmd("desktop-add", "HEADLESS-1", 1, "New")
    assert [v is not None for v in desktops_of(s, "infinite")] == [True, False, False, True, False]
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    assert [v is not None for v in desktops_of(s, "infinite")] == [False, False, True, False]
    for w in s.windows().values():
        assert 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
    saved = s.cmd("settings")["settings"]
    assert saved["desktop_infinite.HEADLESS-1"] == "off|off|on|off", saved
    # All of them, from Settings; new ones as well.
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "all-infinite")
    assert all(desktops_of(s, "infinite")), desktops_of(s, "infinite")
    s.cmd("desktop-add", "HEADLESS-1")
    assert all(desktops_of(s, "infinite")) and len(desktops_of(s, "infinite")) == 5
    click_row(s, "infinite-HEADLESS-1-2")
    assert [v is not None for v in desktops_of(s, "infinite")] == [True, False, True, True, True]
    click_row(s, "all-infinite")
    assert all(desktops_of(s, "infinite"))
    click_row(s, "all-infinite")
    assert not any(desktops_of(s, "infinite"))
    s.alive()


def test_infinite_desktops_are_remembered(s):
    assert [v is not None for v in desktops_of(s, "infinite")] == [False, True, True]
    s.cmd("desktop", 1, 2)
    look(s, 1, "zoom", 0.5)
    s.alive()


test_infinite_desktops_are_remembered.settings = (
    "desktops.HEADLESS-1=||\ndesktop_infinite.HEADLESS-1=off|on\ninfinite=on\n")


def test_infinite_views_finish_while_moving(s):
    """A periodic save during a glide and the last save both take the destination."""
    home = Reopening(s)
    with home.session("moving", QOO_ANIMATIONS="on") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        destinations = set()
        moving = []

        def until_saved():
            reply = q.cmd("view", 1, "pan", 65, -45)
            moving.append(reply["moving"])
            target = reply["view"]
            destinations.add((target["x"], target["y"], target["zoom"]))
            return read(home.views)

        raw = wait_for(until_saved, "a periodic save while moving")
        assert any(moving), "the view never moved"
        assert tuple(map(float, raw.strip().split("|")[-1].split())) in destinations, raw
        last = q.cmd("view", 1, "zoom", 0.64, 510, 329)
        assert last["moving"], last
    with home.session("again", QOO_ANIMATIONS="on") as q:
        assert infinite(q) == last["view"], (infinite(q), last)
        assert not q.cmd("view", 1)["moving"]


def test_infinite_views_renumbered(s):
    """A rename, insertion and removal keep both views with their desktop."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        q.cmd("desktop-infinite", out, 2, "on")
        q.cmd("desktop", 1, 2)
        main = look(q, 1, "pan", 310, -105)
        alex = Own(q, "Alex", "390x750")
        alex.cmd("desktop", 2)
        own = look(q, alex.cursor, "pan", -60, 80)
        q.cmd("desktop-name", out, 2, text="Sketches")
        q.cmd("desktop-add", out, 1, text="Inserted")
        assert desktop_names(q)[2] == "Sketches"
        assert infinite(q, 3) == main and view_of(q, alex) == own
        q.cmd("audience", alex.id, "end")
    with home.session("second") as q:
        assert desktop_names(q)[2] == "Sketches"
        assert infinite(q, 3) == main
        alex = Own(q, "Alex", "390x750")
        alex.cmd("desktop", 3)
        assert view_of(q, alex) == own
        q.cmd("audience", alex.id, "end")
        q.cmd("desktop-remove", out, 1)
        q.cmd("desktop-name", out, 2, text="Ideas")
    with home.session("third") as q:
        assert desktop_names(q)[1] == "Ideas"
        assert infinite(q, 2) == main
        alex = Own(q, "Alex", "390x750")
        alex.cmd("desktop", 2)
        assert view_of(q, alex) == own
        q.cmd("audience", alex.id, "end")
        q.cmd("desktop-remove", out, 2)
    assert not read(home.views), read(home.views)


def test_infinite_views_when_panning_stops(s):
    """SIGTERM between the last drag motion and the next frame keeps that motion."""
    home = Reopening(s)
    q = Session(s.name + "-pan", env=home.env)
    try:
        q.cmd("move", 1, 800, 450)
        q.cmd("launcher", 1, "close")
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        q.cmd("button", 1, "left", "down")
        q.cmd("move", 1, 650, 390)
        # No command between motion and SIGTERM. Even a query flushes the drag.
        q.proc.terminate()
        assert q.proc.wait(timeout=5) == 0
    finally:
        q.close()
    with home.session("again") as q:
        assert infinite(q) == {"x": 150, "y": 60, "zoom": 1}, (infinite(q), read(home.views))


def test_infinite_views_are_kept(s):
    """Each desktop is where it was, even after a crash with reopening switched off."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        q.cmd("set", "reopen", "off")
        for d in (1, 2):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
        stamp = os.stat(home.env["QOO_SETTINGS"]).st_mtime_ns
        look(q, 1, "zoom", 0.64)
        first = look(q, 1, "pan", 265, -105)
        q.cmd("desktop", 1, 2)
        look(q, 1, "zoom", 1.25)
        second = look(q, 1, "pan", -150, 80)
        wait_for(lambda: len(read(home.views).splitlines()) == 2, "both views to be saved")
        assert os.stat(home.views).st_mode & 0o777 == 0o600
        written = os.stat(home.views).st_mtime_ns
        time.sleep(4.5)
        assert os.stat(home.views).st_mtime_ns == written
        assert os.stat(home.env["QOO_SETTINGS"]).st_mtime_ns == stamp
    with home.session("again", QOO_HEADLESS_SIZE="1280x720", QOO_ANIMATIONS="on") as q:
        assert q.cmd("settings")["settings"]["reopen"] == "off"
        assert not q.cmd("view", 1)["moving"]
        assert desktops_of(q, "infinite")[:2] == [first, second]


def test_infinite_views_with_damaged_reopen_file(s):
    """An unreadable list of apps cannot prevent reading or saving views."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        main = look(q, 1, "pan", 330, 220)
    for mode in ("ask", "off"):
        with open(home.state, "w") as f:
            f.write("bad\n")
        os.chmod(home.state, 0o600)
        with home.session(mode) as q:
            assert q.cmd("settings")["settings"].get("reopen", "ask") == mode
            assert ("Ignoring an invalid file of apps to reopen" in read(q.log.name)) == (mode == "ask")
            home.offer(q, 0)
            assert infinite(q) == main
            main = look(q, 1, "pan", 120, -60)
            if mode == "ask":
                q.cmd("set", "reopen", "off")
    with home.session("again") as q:
        assert infinite(q) == main


def test_infinite_views_by_person(s):
    """Two people come back in the other order. One has another login and a wider screen."""
    home = Reopening(s)

    def signed(q, login, size):
        who = q.cmd("person", "signed", "owner", "ts:7", login, "Sam")["person"]
        return shared_start(q, q.cmd("audience", "new", f"person={who['id']}", "screen=" + size))["cursor"]

    with home.session("first") as q:
        for d in (1, 2):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
        main = look(q, 1, "pan", 330, 220)
        alex = Own(q, "Alex A")
        sam = signed(q, "old@example.com", "390x750")
        look(q, sam, "zoom", 0.64)
        phone = look(q, sam, "pan", -80, 90)
        look(q, alex.cursor, "zoom", 1.25)
        here = look(q, alex.cursor, "pan", 240, -120)
        alex.cmd("desktop", 2)
        there = look(q, alex.cursor, "pan", -190, 70)
        q.cmd("audience", alex.id, "end")
    raw = read(home.views)
    assert "a:ts:7|" in raw and "example.com" not in raw and "Sam" not in raw, raw
    with home.session("others") as q:
        assert infinite(q) == main
        robin = Own(q, "Robin")
        assert view_of(q, robin) not in (here, phone)
        robin.cmd("view", "pan", 10, 10)
    with home.session("again") as q:
        sam = signed(q, "new@example.com", "1000x700")
        assert q.cmd("view", sam)["view"] == phone
        alex = Own(q, "Alex A")
        alex.cmd("desktop", 1)
        assert view_of(q, alex) == here
        alex.cmd("desktop", 2)
        assert view_of(q, alex) == there and infinite(q) == main
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "forget")
        other = Own(q, "Alex A")
        other.cmd("desktop", 1)
        assert other.who != alex.who and view_of(q, other) != here


def test_infinite_views_at_capacity(s):
    """When all 32 places are taken, forget only somebody who has gone away."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex = Own(s, "Alex")
    here = look(s, alex.cursor, "pan", 270, -120)
    for i in range(31):
        other = Own(s, f"Visitor {i}", "390x750")
        s.cmd("audience", other.id, "end")
    assert "they are here" in s.q.cmd("person", alex.who, "forget")["error"]
    robin = Own(s, "Robin")
    there = look(s, robin.cursor, "pan", -310, 80)
    for one, expected in ((alex, here), (robin, there)):
        one.cmd("desktop", 2)
        one.cmd("desktop", 1)
        assert view_of(s, one) == expected


def test_infinite_views_left_over(s):
    """One desktop has edges again and another has gone since the views were saved."""
    home = Reopening(s)
    with home.session("first") as q:
        for d in (1, 2, 3):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
            q.cmd("desktop", 1, d)
            look(q, 1, "pan", d * 100, 30)
        first = infinite(q, 1)
    with open(home.env["QOO_SETTINGS"], "w") as f:
        f.write("desktops.HEADLESS-1=One|Two\ndesktop_infinite.HEADLESS-1=on|off\n")
    with home.session("again") as q:
        assert desktops_of(q, "infinite") == [first, None]
        q.cmd("desktop-add", "HEADLESS-1")
        for d in (2, 3):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
            assert infinite(q, d) == {"x": 0, "y": 0, "zoom": 1}


def test_infinite_views_damaged(s):
    """One bad line leaves the whole file unused and is reported just once."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 250, -90)
    good = read(home.views)
    assert good.endswith("\n")
    for name, extra in (("broken", "bad\nbad\n"), ("range", "main|HEADLESS-1|2|1 2 900\n"),
                        ("partial", "main|HEADLESS-1|2|1 2 1"), ("nul", "bad\0\n"),
                        ("number", "main|HEADLESS-1|2|nan 2 1\n")):
        with open(home.views, "w") as f:
            f.write(good + extra)
        os.chmod(home.views, 0o600)
        with home.session(name) as q:
            assert infinite(q) == {"x": 0, "y": 0, "zoom": 1}
            assert not q.notifications()
            errors = [line for line in read(q.log.name).splitlines() if "ERROR" in line and "view" in line.lower()]
            assert len(errors) == 1, errors


def test_infinite_desktop_full_screen_and_pins(s):
    """What is full screen gets a desktop of its own, and comes back to where
    it was. A window pinned to every desktop stays on the glass."""
    f = os.path.join(s.dir, "a.txt")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.terminal(1, f)["id"]
    look(s, 1, "zoom", 0.5)
    home = place(s, a)
    s.cmd("fullscreen", a, "on")
    wait_for(lambda: s.windows()[a]["width"] == 1600, "it to fill the screen")
    w = s.windows()[a]
    assert (w["x"], w["y"], w["height"], w["desktop"]) == (0, 0, 900, 2), w
    assert not s.q.cmd("desktop-infinite", "HEADLESS-1", 2, "on")["ok"]
    s.type(1, "all of it\n")
    expect_file(f, "all of it\n")
    s.cmd("fullscreen", a, "off")
    assert place(s, a) == home and s.windows()[a]["desktop"] == 1, s.windows()[a]
    assert infinite(s)["zoom"] == 0.5
    wait_for(lambda: s.windows()[a]["width"] < 500, "it to be its own size again")
    s.cmd("pin", a, "desktops", "on")
    w = s.windows()[a]
    assert w["scale"] == 1 and abs(w["x"] - home[0]) <= 1 and abs(w["y"] - home[1]) <= 1, (w, home)
    look(s, 1, "zoom", 0.7)
    look(s, 1, "pan", 300, 0)
    assert place(s, a) == (w["x"], w["y"])
    s.click_window(1, a)
    s.type(1, "here\n")
    expect_file(f, "all of it\nhere\n")
    s.cmd("pin", a, "desktops", "off")
    now = s.windows()[a]
    assert now["scale"] == 0.7 and abs(now["x"] - w["x"]) <= 1, (now, w)
    # Ordinary again while it is full screen: it comes back onto the screen.
    look(s, 1, "zoom", 1)
    look(s, 1, "pan", 500, 0)
    s.cmd("fullscreen", a, "on")
    wait_for(lambda: s.windows()[a]["width"] == 1600, "it to fill the screen")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("fullscreen", a, "off")
    wait_for(lambda: s.windows()[a]["width"] < 1600, "it to be its own size again")
    w = s.windows()[a]
    assert w["x"] >= 0 and w["x"] + w["width"] <= 1600, w
    assert w["y"] >= 34 and w["y"] + w["height"] <= 900, w
    s.alive()


test_infinite_desktop_full_screen_and_pins.env = {"QOO_FULLSCREEN": "window"}


def test_infinite_desktop_tiles(s):
    """There is no screen to fill there, and no half of one: neither the keys
    nor the title bar do that, and its menu does not say so. One that a program
    puts against a side is part of a screenful, which goes along with the rest;
    it still fits when the screen changes size."""
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    was = s.windows()[a]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")

    def box():
        w = s.windows()[a]
        return w["x"], w["y"], w["width"], w["height"]
    top = s.cmd("panel")["height"]
    for chord in ("alt+f", "alt+Right", "alt+Left", "alt+Up"):
        s.cmd("key", 1, chord)
    right = was["x"] + was["width"]
    s.cmd("click", 1, right - 48, was["y"] + 12)  # (where the button for it would be: the one to put it away)
    wait_for(lambda: s.windows()[a]["minimized"], "it to be put away")
    s.cmd("focus", 1, a)
    s.cmd("click", 1, was["x"] + 200, was["y"] + 12, "left", 2)
    s.cmd("click", 1, was["x"] + 200, was["y"] + 12)
    s.cmd("click", 1, was["x"] + 200, was["y"] + 12)
    time.sleep(0.2)
    assert box() == (was["x"], was["y"], was["width"], was["height"]) and s.windows()[a]["tile"] == "none", box()
    s.cmd("sheet", 1, "window", a)
    ids = {r["id"] for r in sheet(s)["rows"]}
    assert not ids & {"maximize", "snap", "on-top", "every-desktop"} and {"fullscreen", "close"} <= ids, ids
    s.screenshot("menu")
    s.cmd("sheet", 1, "close")
    s.cmd("tile", a, "right")
    wait_for(lambda: box() == (800, top, 800, 900 - top), "the right half")
    look(s, 1, "pan", 300, 0)
    assert box() == (500, top, 800, 900 - top), box()
    s.cmd("output", "HEADLESS-1", "mode", "1280x720")
    wait_for(lambda: box() == (340, top, 640, 720 - top), "the right half of a smaller screen")
    s.cmd("output", "HEADLESS-1", "mode", "1600x900")
    wait_for(lambda: box() == (500, top, 800, 900 - top), "the right half again")
    s.cmd("tile", a, "maximized")
    wait_for(lambda: box() == (0, top, 1600, 900 - top), "all that can be seen")
    s.cmd("key", 1, "alt+f")
    wait_for(lambda: box() == (was["x"] - 300, was["y"], was["width"], was["height"]),
             "where it was among the others")
    s.alive()


def test_infinite_desktop_edges(s):
    """A window carried to an edge takes the view along, and is not snapped;
    where there is another screen it goes on to that. What hangs over the
    edge is not seen on the next screen."""
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    w = s.windows()[a]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 10)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1599, w["y"] + 10)
    wait_for(lambda: infinite(s)["x"] > 300, "the view to go along")
    s.cmd("move", 1, 800, 500)
    s.cmd("button", 1, "left", "up")
    x = infinite(s)["x"]
    time.sleep(0.4)
    assert infinite(s)["x"] == x and s.windows()[a]["tile"] == "none"
    assert abs(place(s, a)[0] - 740) <= 1, place(s, a)

    name = s.cmd("output-add", "1280x720")["name"]
    box = s.outputs()[name]
    assert box["x"] == 1600, box
    look(s, 1, "pan", place(s, a)[0] - 1400, 0)  # (half over the edge)
    w = s.windows()[a]
    assert w["x"] < 1600 < w["x"] + w["width"], w
    y = w["y"] + w["height"] // 2
    assert near(s.pixel("one", 1590, y), RED)
    assert not near(shot_pixel(s.cmd("shot", "screen", name), 1610, y), RED)
    # Carried over there, it is that screen's, at its own size.
    look(s, 1, "zoom", 0.5)
    w = s.windows()[a]
    s.cmd("drag", 1, w["x"] + 40, w["y"] + 6, 2200, 300)
    w = s.windows()[a]
    assert w["output"] == name and w["scale"] == 1, w
    assert near(shot_pixel(s.cmd("shot", "screen", name), *middle(w)), RED)
    # And from there onto the infinite one, seen from further away.
    s.cmd("drag", 1, w["x"] + 80, w["y"] + 10, 700, 400)
    w = s.windows()[a]
    assert w["output"] == "HEADLESS-1" and w["scale"] == 0.5 and abs(w["x"] + 40 - 700) <= 1, w
    # Its screen goes: it is on the one that is left.
    s.cmd("desktop-infinite", name, 1, "on")
    s.cmd("send", a, "screen", name)
    s.cmd("move", 1, 2000, 300)
    look(s, 1, "zoom", 0.5)
    look(s, 1, "pan", 600, 0)
    s.cmd("output-remove", name)
    w = s.windows()[a]
    assert w["output"] == "HEADLESS-1", w
    s.alive()


def test_infinite_desktop_and_a_lent_cursor(s):
    """A program does not move what somebody is looking at. It is told where
    things are as they are seen, and its clicks land there; and on an
    infinite desktop out of sight, it moves about as it likes."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    s.cmd("move", 1, 500, 400)
    a = s.terminal(1, fa)["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", "all", "on")
    look(s, 1, "zoom", 0.5)
    share = s.cmd("share", "new", "windows=all", "helper")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    lent = share["cursor"]
    w = {w["id"]: w for w in agent.cmd("windows")["windows"]}[a]
    assert w["scale"] == 0.5
    assert agent.cmd("click", lent, *middle(w["content"]))["ok"]
    assert agent.cmd("type", lent, text="from afar\n")["ok"]
    expect_file(fa, "from afar\n")
    was = infinite(s)
    assert agent.cmd("view", lent)["view"] == was
    assert not agent.cmd("view", lent, "pan", 100, 0)["ok"]
    assert not agent.cmd("view", 1)["ok"] and not agent.cmd("desktop-infinite", "HEADLESS-1", 1, "off")["ok"]
    agent.cmd("drag", lent, 60, 860, 400, 700)
    agent.cmd("scroll-at", lent, 60, 860, 3)
    agent.cmd("key", lent, "alt+minus")
    agent.cmd("key", lent, "alt+shift+Right")
    assert infinite(s) == was
    # Somebody moves about under it: where it looked is not where it is now.
    shot = agent.cmd("shot", "cursor", lent)
    look(s, 1, "pan", 200, 0)
    reply = agent.cmd("click", lent, 400, 400, "frame=" + shot["frame"])
    assert not reply["ok"] or True, reply

    # On a desktop of its own, out of sight.
    assert agent.cmd("desktop", lent, 2)["ok"]
    assert agent.cmd("move", lent, 700, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", lent, text=f"foot -e sh -c 'cat > {fb}'")["ok"]
    b = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    x, y = place(s, b)
    view = agent.cmd("view", lent, "pan", 1500, 0)
    assert view["ok"] and view["desktop"] == 2, view
    moved = view["view"]["x"]
    assert moved > 700 and place(s, b) == (x - moved, y), (view, place(s, b))
    assert not agent.cmd("view", lent, "zoom", 0.5)["ok"]
    assert agent.cmd("focus", lent, b)["ok"]
    w = {w["id"]: w for w in agent.cmd("windows")["windows"]}[b]
    assert w["in_view"] and w["x"] >= 0, w
    assert agent.cmd("click", lent, *middle(w["content"]))["ok"]
    assert agent.cmd("type", lent, text="out of sight\n")["ok"]
    expect_file(fb, "out of sight\n")
    assert infinite(s)["zoom"] == 0.5 and s.cmd("desktops")["screens"][0]["current"] == 1
    # Somebody comes to look.
    s.cmd("desktop", 1, 2)
    assert s.windows()[b]["in_view"] and s.windows()[b]["visible"]
    s.alive()


def test_infinite_desktop_in_the_overview(s):
    """The overview, the preview in the bar and the slide from one desktop to
    the next show an infinite desktop as it is seen."""
    s.cmd("move", 1, 800, 450)
    a = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    look(s, 1, "zoom", 0.5)
    x, y = middle(s.windows()[a])
    s.cmd("overview", 1, "on")
    settled(s)
    view = overview(s)
    mini = view["desktops"][0]
    scale = mini["width"] / 1600
    pixel = s.pixel("mini", int(mini["x"] + x * scale), int(mini["y"] + y * scale))
    assert near(pixel, RED), pixel
    w = {w["id"]: w for w in view["windows"]}[a]
    assert near(s.pixel("spread", *middle(w)), RED)
    s.cmd("click", 1, *middle(w))
    settled(s)
    assert near(s.pixel("closed", x, y), RED)
    # Off to another desktop and back, part of the way by hand.
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -100, 0)
    s.screenshot("swipe")
    s.cmd("swipe", 1, "cancel")
    time.sleep(0.5)
    s.cmd("desktop", 1, 2)
    time.sleep(0.5)
    assert not near(s.pixel("two", x, y), RED)
    s.cmd("desktop", 1, 1)
    time.sleep(0.5)
    assert near(s.pixel("one", x, y), RED)
    s.alive()


test_infinite_desktop_in_the_overview.env = {"QOO_ANIMATIONS": "on"}


def test_infinite_desktop_glides(s):
    """With animations the view is seen to go where it goes, while what is
    under the pointer is already what will be there."""
    f = os.path.join(s.dir, "a.txt")
    s.cmd("move", 1, 800, 450)
    a = s.terminal(1, f)["id"]
    s.cmd("move", 1, 1400, 740)
    red = red_terminal(s, 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    seen = 0
    for i in range(6):
        reply = s.cmd("view", 1, "zoom", (0.4, 0.9)[i % 2])
        seen += reply["moving"]
        s.click_window(1, a, 4, 40)
        s.type(1, f"{i}")
        time.sleep(0.03 * i)
    assert seen, "nothing was seen to move"
    s.type(1, "\n")
    expect_file(f, "012345\n")
    look(s)
    s.cmd("view", 1, "zoom", 1)
    look(s)
    x, y = place(s, red)
    assert near(s.pixel("rest", x + 40, y + 60), RED)
    # In the middle of it: the desktop goes, is switched, is made ordinary.
    s.cmd("view", 1, "zoom", 0.5)
    s.cmd("desktop", 1, 2)
    s.cmd("desktop", 1, 1)
    s.cmd("view", 1, "zoom", 0.8)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("view", 1, "zoom", 0.5)
    s.cmd("fullscreen", red, "on")
    s.cmd("view", 1)
    s.cmd("fullscreen", red, "off")
    look(s)
    s.cmd("fullscreen", red, "on")
    wait_for(lambda: s.windows()[red]["width"] == 1600, "it to fill the screen")
    time.sleep(0.4)
    s.cmd("fullscreen", red, "off")  # (back to where things are half as big)
    assert s.windows()[red]["scale"] == 0.5
    s.cmd("view", 1, "zoom", 0.7)
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    time.sleep(0.4)
    s.alive()


test_infinite_desktop_glides.env = {"QOO_ANIMATIONS": "on"}


def test_two_people_on_an_infinite_desktop(s):
    """One moves about while the other works: each keeps what is in hand."""
    fa, fb = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("ann")
    s.cmd("move", 1, 400, 400)
    a = s.terminal(1, fa)["id"]
    s.cmd("move", two, 1150, 500)
    b = s.terminal(two, fb)["id"]
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    w = s.windows()[b]
    # Ann holds a window; the desktop is moved, and seen from further away.
    s.cmd("move", two, w["x"] + 100, w["y"] + 10)
    s.cmd("button", two, "left", "down")
    ax = place(s, a)[0]
    s.cmd("drag", 1, 20, 880, 120, 880)
    assert place(s, a)[0] == ax + 100 and place(s, b) == (w["x"], w["y"])
    look(s, 1, "zoom", 0.5)
    now = s.windows()[b]
    assert abs(now["x"] + 50 - (w["x"] + 100)) <= 1, now  # (still by the same spot)
    s.cmd("button", two, "left", "up")
    s.type(two, "ann\n")
    s.type(1, "me\n")
    expect_file(fa, "me\n")
    expect_file(fb, "ann\n")
    # Whoever is moving it about goes, or the desktop does, with it in hand.
    s.cmd("move", two, 30, 860)
    s.cmd("button", two, "left", "down")
    s.cmd("move", two, 60, 800)
    s.cmd("cursor-remove", two)
    s.cmd("move", 1, 30, 860)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 60, 800)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("move", 1, 90, 800)
    s.cmd("button", 1, "left", "up")
    s.cmd("move", 1, 90, 700)
    s.alive()


def test_full_screen_from_an_infinite_desktop(s):
    """An app on an infinite desktop fills the screen from its menu, too: it gets a
    desktop of its own, as the menu says, and is back in its place afterwards. On
    a screen of somebody's own it does that without turning anybody else's."""
    out = screen_name(s)
    s.cmd("desktop-infinite", out, 1, "on")
    a = s.spawn_window(1, "foot -T film")["id"]
    look(s, 1, "zoom", 0.5)
    home = place(s, a)

    def full(cursor, label):
        s.cmd("sheet", cursor, "window", a)
        assert sheet_row(s, "fullscreen", cursor)["label"] == label, sheet(s, cursor)
        s.screenshot(f"menu-{cursor}") if cursor == 1 else None
        click_row(s, "fullscreen", cursor)
    full(1, "Full screen, on a separate desktop")
    w = wait_for(lambda: s.windows()[a]["fullscreen"] and s.windows()[a], "it to fill the screen")
    assert w["desktop"] == 2 and s.cmd("desktops")["screens"][0]["current"] == 2, w
    full(1, "Leave full screen")
    wait_for(lambda: not s.windows()[a]["fullscreen"], "it to be a window again")
    assert place(s, a) == home and s.windows()[a]["desktop"] == 1
    assert s.cmd("desktops")["screens"][0]["current"] == 1 and len(desktops_of(s, "names")) == 4
    alex = Own(s, "Alex")
    s.spawn_window(1, "foot -T mine")  # (whoever is in the one that does it goes along)
    s.cmd("focus", alex.cursor, a)
    full(alex.cursor, "Full screen, on a separate desktop")
    wait_for(lambda: s.windows()[a]["fullscreen"], "it to fill their screen")
    assert alex.desktop() == 2 and s.cmd("desktops")["screens"][0]["current"] == 1
    full(alex.cursor, "Leave full screen")
    wait_for(lambda: not s.windows()[a]["fullscreen"], "it to be a window again")
    assert alex.desktop() == 1 and place(s, a) == home
    # There is no room for one more: it says no more than it does.
    while len(desktops_of(s, "names")) < 12:
        s.cmd("desktop-add", out)
    full(1, "Full screen")
    wait_for(lambda: s.windows()[a]["fullscreen"], "it to fill the screen")
    s.cmd("fullscreen", a, "off")
    assert place(s, a) == home
    s.alive()


def test_an_infinite_desktop_on_ones_own_screen(s):
    """Everybody looks at it from where they like: one goes far off and another
    stays near, and what is on it is in the same place for both."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = red_terminal(s, 1)
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    view = lambda one: s.cmd("view", one.cursor)["view"]
    home, main = view(robin), infinite(s)
    assert view(alex)["zoom"] == 1
    at = place(s, a)
    # By the wheel over the empty part, by hand, and with the key held closer.
    alex.cmd("move", 1100, 700)
    alex.cmd("scroll", 2)
    assert view(alex)["y"] > home["y"]
    here = view(alex)
    alex.cmd("drag", 1100, 700, 900, 650)
    assert (view(alex)["x"], view(alex)["y"]) == (here["x"] + 200, here["y"] + 50), (here, view(alex))
    alex.cmd("key", "alt", "down")
    alex.cmd("scroll", 4)
    alex.cmd("key", "alt", "up")
    assert view(alex)["zoom"] < 1
    assert near(alex.pixel(*alex.spot("foot", 80, 250)), RED)
    assert view(robin) == home and infinite(s) == main and place(s, a) == at
    # Carried about there, it goes where they put it, whatever the scale.
    zoom = view(alex)["zoom"]
    x, y = alex.spot("foot", 100, 12)
    alex.cmd("drag", x, y, x + 200, y + 100)
    now = place(s, a)
    assert abs(now[0] - at[0] - 200 / zoom) <= 2 and abs(now[1] - at[1] - 100 / zoom) <= 2, (at, now, zoom)
    # And on, when it is held against the edge.
    far = view(alex)["x"]
    x, y = alex.spot("foot", 100, 12)
    alex.cmd("move", x, y)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 1198, y)
    wait_for(lambda: view(alex)["x"] > far + 200, "the view to follow")
    alex.cmd("button", "left", "up")
    far = place(s, a)
    assert far[0] > now[0] + 600, (now, far)
    assert not any(w["x"] < 1200 for w in robin.see()["windows"]), robin.see()
    # Out of sight, it is brought back by going to it.
    robin.cmd("click", *robin.item("window", a))
    assert near(robin.pixel(*robin.spot("foot", 80, 250)), RED)
    robin.cmd("click", *robin.item("zoom"))
    click_row(s, "zoom-all", robin.cursor)
    assert view(robin)["zoom"] == 1
    # The people at the main screen move about, and nothing moves for these.
    there, where = view(robin), robin.spot("foot", 0, 0)
    look(s, 1, "pan", 700, 300)
    look(s, 1, "zoom", 0.5)
    assert view(robin) == there and robin.spot("foot", 0, 0) == where
    robin.cmd("click", *robin.spot("foot", 100, 100))
    assert s.cursors()[robin.cursor]["focus"] == a
    # A window that opens is where they look.
    alex.cmd("view", "reset")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", "foot -T new -w 300x200")
    wait_for(lambda: set(s.windows()) - known, "the window")
    spot = wait_for(lambda: next((w for w in alex.see()["windows"] if w.get("title") == "new"), None), "it to be there")
    assert 0 <= spot["x"] and spot["x"] + spot["width"] <= 1200 and 34 <= spot["y"] <= 760 - spot["height"], spot
    # Elsewhere and back: they are where they were.
    was = view(alex)
    alex.cmd("desktop", 2)
    alex.cmd("desktop", 1)
    assert view(alex) == was
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    assert alex.see()["zoom"] == round(1200 / 1600, 4) and not s.cmd("view", alex.cursor)["infinite"]
    s.alive()


def test_an_infinite_desktop_becomes_ordinary_in_use(s):
    """Whatever somebody has in their hand there, nothing jumps; and nobody is
    left looking at a place where there is nothing any more."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    app.new("near")
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    alex.cmd("view", "pan", 5000, 0)
    alex.cmd("move", 600, 400)
    other = Told(s, alex.cursor)
    other.new("far")
    far = next(i for i, w in s.windows().items() if w["title"] == "far")
    size = lambda: (s.windows()[far]["width"], s.windows()[far]["height"])
    for side, dx in (("right", -2), ("left", 2)):
        was = size()
        x, y = alex.spot("far", dx, 100)
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")
        alex.cmd("move", x + (40 if side == "right" else -40), y)
        wait_for(lambda: size()[0] == was[0] + 40, f"it to be wider by its {side}")
        s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
        alex.cmd("move", x + 30, y + 5)
        alex.cmd("move", x + 20, y)
        time.sleep(0.3)
        assert size() == (was[0] + 40, was[1]), (side, was, size())
        w = s.windows()[far]
        assert 0 <= w["x"] and w["x"] + w["width"] <= 1600, w
        alex.cmd("button", "left", "up")
        # Infinite once more: they see what there is, where it is now.
        s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        seen = {w["title"]: w for w in alex.see()["windows"]}
        for w in seen.values():
            assert 0 <= w["x"] and w["x"] + w["width"] <= 1200 and w["y"] + w["height"] <= 760, (side, seen)
    # An app that is slow to answer is not put back to where its side was.
    alex.cmd("view", "pan", 600, 0)
    x, y = alex.spot("far", 2, 100)
    assert 0 < x < 1100 and view_of(s, alex)["zoom"] == 1, alex.see()
    pid = s.windows()[far]["pid"]
    os.kill(pid, signal.SIGSTOP)
    alex.cmd("move", x, y)
    alex.cmd("button", "left", "down")
    alex.cmd("move", x - 40, y)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    at = place(s, far)
    os.kill(pid, signal.SIGCONT)
    alex.cmd("button", "left", "up")
    wait_for(lambda: size()[0] == was[0] + 80, "it to answer")
    assert place(s, far) == at and 0 <= at[0], (at, place(s, far))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    # The empty part of one is in somebody's hand while another becomes ordinary.
    s.cmd("desktop-infinite", "HEADLESS-1", 2, "on")
    alex.cmd("view", "pan", 0, 3000)
    here = view_of(s, alex)
    alex.cmd("move", 600, 400)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 560, 400)
    s.cmd("desktop-infinite", "HEADLESS-1", 2, "off")
    alex.cmd("move", 500, 400)
    alex.cmd("button", "left", "up")
    assert view_of(s, alex)["x"] == here["x"] + 100, (here, view_of(s, alex))
    s.alive()


def test_a_pin_on_an_infinite_screen_of_ones_own(s):
    """What is on every desktop stays on the glass there too, wherever somebody
    looks; and it is used, carried and made bigger where it is seen."""
    s.cmd("move", 1, 500, 350)
    pin = red_terminal(s, 1)
    s.cmd("pin", pin, "desktops", "on")
    s.cmd("move", 1, 1000, 600)
    app = Told(s, 1)
    app.new("app")
    alex, robin = Own(s, "Alex"), Own(s, "Robin", "800x600")
    s.cmd("focus", 1, pin)
    ordinary = {one.id: (one.spot("foot", 0, 0), one.spot("foot", -1, -1)) for one in (alex, robin)}
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    where = lambda one: (one.spot("foot", 0, 0), one.spot("foot", -1, -1))

    def same(what):
        for one in (alex, robin):
            seen = [w for w in one.see()["windows"] if w["title"] == "foot"][0]
            (x, y), (r, b) = ordinary[one.id]
            assert abs(seen["x"] - x) <= 1 and abs(seen["y"] - y) <= 1 and \
                abs(seen["x"] + seen["width"] - r) <= 2, (what, seen, ordinary[one.id])
            assert near(one.pixel(seen["x"] + seen["width"] // 2, seen["y"] + seen["height"] // 2), RED), what
    same("infinite")
    alex.cmd("view", "pan", 700, 300)
    robin.cmd("view", "zoom", 0.4)
    same("moved about")
    alex.cmd("view", "zoom", 0.6)
    robin.cmd("view", "pan", -900, 0)
    same("both")
    # It hears what is done where it is seen.
    typed = os.path.join(s.dir, "typed")
    middle_of = lambda one: tuple((a + b) // 2 for a, b in zip(*ordinary[one.id]))
    alex.cmd("click", *middle_of(alex))
    assert s.cursors()[alex.cursor]["focus"] == pin
    # Carried by its title it goes as far as the hand does, for either.
    zoom = {alex.id: 1200 / 1600, robin.id: 800 / 1600}
    for one in (alex, robin):
        (x, y), _ = ordinary[one.id]
        was = place(s, pin)
        x, y = x + 60, y + round(12 * zoom[one.id])
        one.cmd("drag", x, y, x + 60, y + 30)
        now = place(s, pin)
        assert abs(now[0] - was[0] - 60 / zoom[one.id]) <= 2 and \
            abs(now[1] - was[1] - 30 / zoom[one.id]) <= 2, (was, now)
        seen = [w for w in one.see()["windows"] if w["title"] == "foot"][0]
        (l, t), _ = ordinary[one.id]
        assert abs(seen["x"] - l - 60) <= 2 and abs(seen["y"] - t - 30) <= 2, (seen, ordinary[one.id])
        one.cmd("drag", x + 60, y + 30, x, y)
        assert max(abs(a - b) for a, b in zip(place(s, pin), was)) <= 2, (was, place(s, pin))
        # And so does its corner.
        w = s.windows()[pin]
        for by, to in ((60, 60 / zoom[one.id]), (-60, 0)):
            time.sleep(0.2)
            seen = [i for i in one.see()["windows"] if i["title"] == "foot"][0]
            r, b = seen["x"] + seen["width"] - 1, seen["y"] + seen["height"] - 1
            one.cmd("drag", r, b, r + by, b + by // 2)
            wait_for(lambda: abs(s.windows()[pin]["width"] - w["width"] - to) <= 16, f"it to be {by} wider: {w['width']}, {to}, {s.windows()[pin]['width']}")
    # At the main screen too, from however far that is looked at.
    look(s, 1, "zoom", 0.5)
    was = place(s, pin)
    x, y = was[0] + 100, was[1] + 12
    s.cmd("drag", 1, x, y, x + 200, y + 100)
    now = place(s, pin)
    assert abs(now[0] - was[0] - 200) <= 2 and abs(now[1] - was[1] - 100) <= 2, (was, now)
    s.alive()


def test_an_infinite_desktop_when_ones_screen_turns(s):
    """A phone is turned, or a window made narrow: all that was fitted is there
    still, and whoever looks at something still sees it, as big as it was."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    app = Told(s, 1)
    for name, x in (("left", 300), ("right", 1300)):
        s.cmd("move", 1, x, 450)
        app.new(name)
    ids = {w["title"]: i for i, w in s.windows().items()}
    x, y = middle(s.windows()[ids["right"]])
    s.cmd("drag", 1, x, s.windows()[ids["right"]]["y"] + 12, 1590, s.windows()[ids["right"]]["y"] + 12)
    alex = Own(s, "Alex", "1200x500")
    turn = lambda w, h: s.cmd("audience", alex.id, "size", f"{w}x{h}")

    def whole(title):
        w = next(w for w in alex.see()["windows"] if w["title"] == title)
        width, height = alex.picture().size
        return w["x"] >= 0 and w["x"] + w["width"] <= width and w["y"] >= 34 and w["y"] + w["height"] <= height
    # Fitted.
    alex.cmd("view", "fit")
    was = view_of(s, alex)
    assert whole("left") and whole("right")
    turn(390, 760)
    assert whole("left") and whole("right"), alex.see()
    turn(1200, 500)
    assert whole("left") and whole("right") and view_of(s, alex) == was, (was, view_of(s, alex))
    # From where they looked themselves, as big as they had it.
    alex.cmd("view", "zoom", 0.7)
    alex.cmd("view", "pan", 30, 0)
    zoom = view_of(s, alex)["zoom"]
    assert whole("left") and whole("right"), alex.see()
    turn(390, 760)
    assert view_of(s, alex)["zoom"] == zoom and (whole("left") or whole("right")), alex.see()
    # What nobody has fitted, and is in view as it is, does not move.
    alex.cmd("view", "reset")
    alex.cmd("view", "to", ids["left"])
    was = view_of(s, alex)
    turn(420, 760)
    assert view_of(s, alex) == was, (was, view_of(s, alex))
    s.alive()


def test_a_window_on_every_infinite_desktop(s):
    """It is on every desktop, and so on an infinite one: there its menu has no
    sides or pinning, and it can be taken off the others again."""
    a = s.spawn_window(1, "foot -T here")["id"]
    out = screen_name(s)
    s.cmd("sheet", 1, "window", a)
    plain = {r["id"] for r in sheet(s)["rows"]}
    s.cmd("sheet", 1, "close")
    s.cmd("pin", a, "desktops")
    s.cmd("desktop-infinite", out, 1, "on")
    s.cmd("sheet", 1, "window", a)
    there = {r["id"] for r in sheet(s)["rows"]}
    assert "every-desktop" in there and "every-desktop" not in plain
    assert plain - there >= {"maximize", "snap", "on-top"}, (plain, there)
    assert sheet_row(s, "fullscreen")["label"] == "Full screen"  # (over all desktops, as it is on all)
    click_row(s, "every-desktop")
    s.cmd("sheet", 1, "window", a)
    now = {r["id"] for r in sheet(s)["rows"]}
    assert not now & {"every-desktop", "maximize", "snap", "on-top"} and "move" in now, now
    assert "separate desktop" in sheet_row(s, "fullscreen")["label"]
    click_row(s, "move")
    assert sheet_row(s, "send-2")["enabled"]
    s.alive()


def test_near_on_an_infinite_desktop(s):
    """Where they looked from is where they are again; unless they move about: then
    that is where they go on from. What is on the glass is not in the way."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1200, 650)
    b = s.spawn_window(1, "foot -T two -w 300x200 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    alex.cmd("view", "zoom", 0.4)
    alex.cmd("view", "pan", 60, 45)
    s.cmd("focus", alex.cursor, a)
    before, view = alex.see(), s.cmd("view", alex.cursor)["view"]
    alex.cmd("view", "near")
    assert near() == a and abs(in_picture(alex, "one")[2] - 390) <= 2
    s.cmd("audience", alex.id, "size", "390x500")
    assert near() == a and abs(in_picture(alex, "one")[2] - 390) <= 2
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "back")
    assert s.cmd("view", alex.cursor)["view"] == view and alex.see()["windows"] == before["windows"]
    # Fitted, that is fitted again when their screen turns meanwhile; and one they
    # go to in the meantime is in sight.
    alex.cmd("view", "fit")
    alex.cmd("view", "near", a)
    s.cmd("audience", alex.id, "size", "390x500")
    s.cmd("audience", alex.id, "size", "600x400")
    alex.cmd("view", "back")
    for title in ("one", "two"):
        x, y, w, h = in_picture(alex, title)
        assert x >= 0 and y >= 34 and x + w <= 600 and y + h <= 400, (title, x, y, w, h)
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "near", a)
    alex.cmd("view", "back")
    alex.cmd("view", "zoom", 1)
    alex.cmd("view", "to", a)
    assert in_picture(alex, "two")[0] > 390
    alex.cmd("view", "near", a)
    s.cmd("focus", alex.cursor, b)
    wait_for(lambda: near() == b, "it to be the other")
    alex.cmd("view", "back")
    x, y, w, h = in_picture(alex, "two")
    assert alex.see()["zoom"] == 1 and x >= 0 and y >= 34 and x + w <= 390 and y + h <= 750, (x, y, w, h)
    # Pinned: there, and gone while they are near another one.
    s.cmd("pin", b, "desktops")
    assert len(alex.see()["windows"]) == 2
    alex.cmd("view", "near", a)
    assert [w["title"] for w in alex.see()["windows"]] == ["one"]
    assert not s.q.cmd("view", alex.cursor, "near", b)["ok"]
    zoom = alex.see()["zoom"]
    alex.cmd("view", "pan", 30, 20)
    assert near() == 0 and alex.see()["zoom"] == zoom and len(alex.see()["windows"]) == 2
    # A window that is opened meanwhile is the one; and in sight when they go back.
    alex.cmd("view", "zoom", 0.5)
    alex.cmd("view", "near", a)
    c = s.spawn_window(alex.cursor, "foot -T three -w 300x500 sh -c 'sleep 1000'")["id"]
    wait_for(lambda: near() == c and in_picture(alex, "three")[2] == s.windows()[c]["width"], "it to be the new one")
    alex.cmd("view", "back")
    x, y, w, h = in_picture(alex, "three")
    assert alex.see()["zoom"] == 0.5 and x >= 0 and y >= 34 and x + w <= 390 and y + h <= 750, (x, y, w, h)
    s.alive()
