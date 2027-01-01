"""How windows look: their edges, their corners, the shadow around them, and the settings
for that."""
import itertools
import os
import time

from support import (
    Session, wait_for, near, shot_image, settled, put, Told, Own, frame_of, titled, right_click, sheet,
    same, stopped,
)

BLUE, ORANGE, GREY = (66, 153, 255), (255, 150, 64), (128, 128, 128)
LINE = (79, 82, 94)  # (around a window that nobody is in)


def picture(s, label):
    from PIL import Image
    settled(s)
    with Image.open(s.screenshot(label)) as image:
        return image.convert("RGB")


def plain_desktop(s):
    """One colour behind the windows, and the pointer out of the way."""
    from PIL import Image
    path = os.path.join(s.dir, "grey.png")
    Image.new("RGB", (1600, 900), (128, 128, 128)).save(path)
    s.cmd("set", "wallpaper", text=path)
    s.cmd("cursor-color", 1, "#4299ff")
    s.cmd("move", 1, 1590, 890)


def stands(s, window, x, y):
    w = s.windows()[window]
    s.cmd("focus", 1, window)
    if w["content"]["y"] - w["y"] > 3:
        put(s, window, x, y)
    else:  # (by the tab above it: it draws its own title bar)
        s.cmd("drag", 1, w["x"] + 20, w["y"] - 8, x + 20, y - 8)
        wait_for(lambda: frame_of(s.windows()[window])[:2] == (x, y), "it to be there")
    s.cmd("move", 1, 1590, 890)
    return s.windows()[window]


def test_a_shadow_around_a_window(s):
    """A window lies above what is behind it: there is a shadow around it, darker around one
    that somebody is in. Not where it ends at the edge of the screen, nor if they are
    turned off; and it is not a part of the window."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    w = stands(s, window, 500, 300)
    x, y, width, height = frame_of(w)
    below, beside, far = (x + width // 2, y + height + 6), (x - 6, y + height // 2), (x + width // 2, y + height + 80)
    dark = lambda image, at: 128 - image.getpixel(at)[1]
    seen = picture(s, "somebody")
    assert dark(seen, below) > dark(seen, beside) > 8 and dark(seen, far) == 0, (
        dark(seen, below), dark(seen, beside), dark(seen, far))
    # What is behind can be clicked on there, as if it were not.
    right_click(s, 1, *below)
    assert "results" in wait_for(lambda: sheet(s, 1), "Apps, as anywhere on the desktop")
    s.cmd("key", 1, "Escape")
    wait_for(lambda: not sheet(s, 1), "it to close")
    s.cmd("focus", 1, "none")
    s.cmd("move", 1, 1590, 890)
    nobody = picture(s, "nobody")
    assert 4 < dark(nobody, below) < dark(seen, below), (dark(nobody, below), dark(seen, below))

    # A picture of the window has none of it.
    alone = shot_image(s.cmd("shot", "window", window))
    assert alone.size == (width, height), alone.size

    s.cmd("focus", 1, window)
    s.cmd("set", "shadows", "off")
    off = picture(s, "off")
    assert dark(off, below) == dark(off, beside) == 0
    s.cmd("set", "shadows", "on")
    assert same(picture(s, "on"), seen)

    # One that fills half of the screen has one on the side where there is something else.
    s.cmd("tile", window, "left")
    wait_for(lambda: s.windows()[window]["width"] == 800, "it to fill the left half")
    half = picture(s, "half")
    assert dark(half, (806, 450)) > 8
    s.cmd("tile", window, "max")
    wait_for(lambda: s.windows()[window]["width"] == 1600, "it to fill the screen")
    s.cmd("tile", window, "none")
    wait_for(lambda: frame_of(s.windows()[window]) == (x, y, width, height), "it as it was")
    assert same(picture(s, "again"), seen)
    s.alive()


def screen(s, output):
    """All of one screen, point for point."""
    settled(s)
    return shot_image(s.cmd("shot", "screen", output)).convert("RGB")


def colours(image, box):
    return {c for _, c in image.crop(box).getcolors(99999)}


def test_no_line_between_a_window_and_its_shadow(s):
    """From the line around a window outwards its shadow only gets lighter, whatever the scale
    of the screen and wherever the window is: what is behind does not show between the two."""
    plain_desktop(s)
    window = Told(s, 1).new("SSD-one")
    s.cmd("focus", 1, window)
    s.cmd("move", 1, 5, 330)
    for scale in (1, 1.1, 1.25, 1.33, 1.5, 1.67, 1.75, 1.8, 2, 2.25, 2.5):
        s.cmd("output", "HEADLESS-1", "scale", scale)
        real = s.outputs()["HEADLESS-1"]["scale"]
        for i in range(12):
            s.cmd("place", window, 120 + i * 3 % 13, 100 + i * 5 % 11)
            left, top, width, height = frame_of(s.windows()[window])
            image = screen(s, "HEADLESS-1")
            x, y, right, bottom = (int(v * real + 0.5) for v in (left, top, left + width, top + height))
            r = int(14 * real)
            for side, near_it, next_to_that in (
                    ("left", (x - 1, y + r, x, bottom - r), (x - 2, y + r, x - 1, bottom - r)),
                    ("right", (right, y + r, right + 1, bottom - r), (right + 1, y + r, right + 2, bottom - r)),
                    ("top", (x + r, y - 1, right - r, y), (x + r, y - 2, right - r, y - 1)),
                    ("bottom", (x + r, bottom, right - r, bottom + 1), (x + r, bottom + 1, right - r, bottom + 2))):
                a, b = (list(image.crop(box).getdata(1)) for box in (near_it, next_to_that))
                lighter = [k for k in range(len(a)) if a[k] > b[k] + 3]
                assert not lighter, (scale, (left, top), side, len(lighter), len(a), a[lighter[0]], b[lighter[0]])
    s.alive()


def walk(image, box, dense, top):
    """Along each side of what is at `box`, close to it and further out, its shadow only gets darker
    to the middle of that side, and only lighter from there on. Where it does not: (side, how far
    out, where, the values around there). There is none above `top`."""
    x, y, right, bottom = (round(v) * dense for v in (box[0], box[1], box[0] + box[2], box[1] + box[3]))
    image, out, wrong = image.getchannel(0), 24 * dense, []
    first, last = max(y - out, round(top * dense)), min(bottom + out, image.height)
    for off in range(1, 20 * dense):
        for side, line, start, middle in (
                ("left", (x - off, first, x - off + 1, last), first, (y + bottom) // 2),
                ("right", (right + off - 1, first, right + off, last), first, (y + bottom) // 2),
                ("top", (x - out, y - off, right + out, y - off + 1), x - out, (x + right) // 2),
                ("bottom", (x - out, bottom + off - 1, right + out, bottom + off), x - out, (x + right) // 2)):
            if side == "top" and y - off < first:
                continue
            values = list(image.crop(line).getdata())
            for i in range(1, len(values)):
                step = values[i] - values[i - 1]
                if step > 0 if start + i <= middle else step < 0:
                    wrong.append((side, off, start + i, values[max(i - 3, 0):i + 3]))
    return wrong


def test_no_seam_in_a_shadow(s):
    """A shadow is laid down in pieces, and where two of them meet there is nothing to be seen of
    that: around a window and around a menu, however many points there are to one, on a monitor as
    on a screen of somebody's own, and there whatever the zoom."""
    from PIL import Image
    light = os.path.join(s.dir, "light.png")
    Image.new("RGB", (1000, 700), (250, 249, 245)).save(light)

    def session(dense):
        q = Session(f"{s.name}-q", env={"QOO_ANIMATIONS": "off",
                                        "QOO_HEADLESS_SIZE": f"{1000 * dense}x{700 * dense}"})
        q.cmd("output", "HEADLESS-1", "scale", dense)
        q.cmd("set", "wallpaper", text=light)
        wins = [q.spawn_window(1, f"foot -o cursor.blink=no -o resize-delay-ms=0 -w 420x200 -T {name} -e cat")["id"]
                for name in ("one", "two")]
        for window, y in zip(wins, (90, 410)):
            q.cmd("place", window, 520, y)
        return q, wins

    def look(q, cursor, image, windows, dense, where):
        top = q.cmd("panel")["height"]
        menu = sheet(q, cursor)
        for what, box in windows + ([("menu", [menu[k] for k in ("x", "y", "width", "height")])] if menu else []):
            wrong = walk(image, box, dense, top)
            assert not wrong, (where, dense, what, len(wrong), wrong[0])

    q, wins = session(1)
    try:
        alex = Own(q, "Alex", "1000x700")
        q.cmd("move", 1, 20, 660)
        for size, alex.dense in itertools.product(
                ("1000x700", "790x553", "1111x777", "1300x910", "1500x1050"), (1, 2, 3)):
            q.cmd("audience", alex.id, "size", f"{size}@{alex.dense}")
            alone = size != "1000x700"  # (a menu is never at another zoom)
            if not alone:
                right_click(q, alex.cursor, *alex.item("desktop", 1))
            alex.cmd("move", 60, 540)
            settled(q)
            time.sleep(.3)
            told = alex.see()
            assert alone == (abs(told["zoom"] - 1) > .1), told
            look(q, alex.cursor, alex.picture(), [(w["title"], [w[k] for k in ("x", "y", "width", "height")])
                                                  for w in told["windows"]], alex.dense, f"own screen {size}")
            q.cmd("sheet", alex.cursor, "close")
    finally:
        q.close()
    for dense in (1, 2, 3):
        q, wins = session(dense)
        try:
            button = next(i for i in q.cmd("panel")["items"] if i["kind"] == "desktop" and i["id"] == 1)
            right_click(q, 1, button["x"] + 8, button["y"] + 12)
            q.cmd("move", 1, 20, 660)
            settled(q)
            time.sleep(.3)
            look(q, 1, screen(q, "HEADLESS-1"), [(str(w), frame_of(q.windows()[w])) for w in wins], dense, "monitor")
        finally:
            q.close()


def test_a_shadow_stays_on_its_screen(s):
    """What is on one screen casts no shadow onto the one beside it. It has one there if it is
    there itself."""
    plain_desktop(s)
    s.cmd("output-add", "1600x900", "SIDE")
    one, two = ("HEADLESS-1", "SIDE") if s.outputs()["SIDE"]["x"] else ("SIDE", "HEADLESS-1")
    edge = s.outputs()[two]["x"]
    window = Told(s, 1).new("SSD-one")
    free = lambda name: colours(screen(s, name), (0, 36, 1600, 900)) == {GREY}
    for name, at, away in ((two, edge + 5, edge + 900), (one, edge - 5, edge - 900)):
        s.cmd("send", window, "screen", name)
        s.cmd("focus", 1, window)
        s.cmd("move", 1, away, 890)
        other = one if name == two else two
        w = s.windows()[window]
        s.cmd("place", window, at if name == two else at - w["width"], 300)
        assert free(other), f"beside {name}, near its edge"
        x, y, width, height = frame_of(s.windows()[window])
        seen = screen(s, name)
        assert seen.getpixel((x - s.outputs()[name]["x"] + width // 2, y + height + 6))[0] < 110, "it has none at all"
        s.cmd("tile", window, "left" if name == two else "right")
        wait_for(lambda: s.windows()[window]["width"] == 800, "it to fill a half")
        assert free(other), f"beside {name}, in the half at its edge"
        seen = screen(s, name)
        assert seen.getpixel((806 if name == two else 793, 450))[0] < 118, "none on the other half"
        s.cmd("tile", window, "none")
        wait_for(lambda: s.windows()[window]["width"] < 800, "it as it was")
    # Over the edge, it is on both.
    s.cmd("place", window, edge - 100, 300)
    x, y, width, height = frame_of(s.windows()[window])
    for name, at in ((one, 1600 - 50), (two, 50)):
        assert screen(s, name).getpixel((at, y + height + 6))[0] < 110, f"none on {name}"
    s.cmd("place", window, edge - 900, 300)
    assert free(two)
    # And so it is with what comes up over them, at the right of a screen.
    s.cmd("move", 1, edge - 900, 890)
    s.cmd("notify", 1, text="One")
    note = wait_for(lambda: [n for n in s.notifications() if n["visible"]], "a note")[0]
    assert note["output"] == one, note
    assert free(two), "beside a note"
    s.alive()


def test_nothing_is_left_of_a_note(s):
    """A card on the monitor that is taken back, as what it says is for one screen only from now
    on, takes its shadow along."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    s.cmd("place", window, 100, 200)
    around = (1100, 36, 1590, 260)
    assert colours(picture(s, "before"), around) == {GREY}
    app.do("tell", "self:told", "public")
    wait_for(lambda: any(n["visible"] for n in s.notifications()), "the card")
    assert len(colours(picture(s, "card"), around)) > 20
    alex = Own(s, "Alex", home=True)
    s.cmd("send", window, "screen", f"home:{alex.who}")
    app.do("tell", "self:told", "private")
    wait_for(lambda: not any(n["visible"] for n in s.notifications()), "the card to go")
    left = colours(picture(s, "after"), around)
    assert left == {GREY}, f"{len(left)} shades of something"
    s.alive()


def test_round_corners(s):
    """The corners of a window are round, and what is behind shows there. They are not
    where it fills a part of the screen, or where that is how somebody wants it."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    s.cmd("set", "shadows", "off")
    x, y, width, height = frame_of(stands(s, window, 500, 300))
    corners = [(x, y), (x + width - 1, y), (x, y + height - 1), (x + width - 1, y + height - 1)]
    middles = [(x + width // 2, y), (x + width // 2, y + height - 1), (x, y + 100), (x + width - 1, y + 100)]
    seen = lambda label, places: [picture(s, label).getpixel(at) for at in places]
    assert seen("round", corners) == [(128, 128, 128)] * 4
    assert seen("round", middles) == [BLUE] * 4
    # (What is outside the line there is not the window's, and what is inside it is.)
    s.cmd("click", 1, x + 1, y + 1)
    s.cmd("move", 1, 1590, 890)
    inside = lambda label, by: picture(s, label).getpixel((x + by, y + by))
    assert inside("round", 3) == BLUE or near(inside("round", 3), BLUE, 60), inside("round", 3)

    s.cmd("set", "corners", "slight")
    assert seen("slight", corners) == [(128, 128, 128)] * 4
    assert near(inside("slight", 2), BLUE, 60), inside("slight", 2)
    s.cmd("set", "corners", "square")
    assert seen("square", corners + middles) == [BLUE] * 8
    s.cmd("set", "corners", "round")
    s.cmd("tile", window, "left")
    wait_for(lambda: s.windows()[window]["width"] == 800, "it to fill the left half")
    left = s.windows()[window]
    assert seen("half", [(left["x"], left["y"]), (left["x"] + 799, left["y"]),
                         (left["x"] + 799, left["y"] + left["height"] - 1)]) == [BLUE] * 3
    s.alive()


def test_an_apps_own_round_corners(s):
    """An app that draws its own title bar has corners of its own. The line around it goes
    along them, however round they are: nothing of the desktop is between the two."""
    plain_desktop(s)
    s.cmd("set", "shadows", "off")
    app = Told(s, 1)
    window = app.new("SSD-OWN-bar")
    for radius in (8, 12, 15, 24):
        app.do("round", "SSD-OWN-bar", radius)
        app.do("hide", "SSD-OWN-bar")
        app.do("show", "SSD-OWN-bar")
        app.do("round", "SSD-OWN-bar", radius)
        window = titled(s, "SSD-OWN-bar")["id"]
        s.cmd("focus", 1, window)
        x, y, width, height = frame_of(stands(s, window, 500, 300))
        image = picture(s, f"round-{radius}")
        for right, bottom in ((True, False), (False, True), (True, True)):
            # From the corner inwards: the desktop, the line, what is within it, and the app.
            way = [image.getpixel((x + width - 1 - i if right else x + i, y + height - 1 - i if bottom else y + i))
                   for i in range(24)]
            first = next(i for i, c in enumerate(way) if near(c, BLUE, 70))
            assert way[0] == (128, 128, 128) and first >= 1, (radius, right, bottom, way)
            grey = [i for i, c in enumerate(way) if near(c, (128, 128, 128), 12)]
            assert grey and max(grey) < first, (radius, right, bottom, way)
    s.alive()


def test_a_low_window_with_corners_of_its_own(s):
    """What is behind an app's own round corners does not reach beyond its window, however low
    or narrow that is."""
    plain_desktop(s)
    s.cmd("set", "shadows", "off")
    app = Told(s, 1)
    app.new("SSD-OWN-bar")
    for width, height in ((160, 15), (160, 20), (160, 28), (160, 40), (90, 60)):
        app.do("round", "SSD-OWN-bar", 4)
        app.do("size", "SSD-OWN-bar", width, height)
        window = titled(s, "SSD-OWN-bar")["id"]
        s.cmd("focus", 1, window)
        s.cmd("place", window, 300, 300)
        app.do("round", "SSD-OWN-bar", 4)
        x, y, w, h = frame_of(s.windows()[window])
        image = picture(s, f"low-{height}")
        for side, box in (("below", (x - 9, y + h, x + w + 9, y + h + 50)), ("left", (x - 9, y, x, y + h)),
                          ("right", (x + w, y - 40, x + w + 9, y + h)), ("above", (x + w - 45, y - 40, x + w, y))):
            assert colours(image, box) == {GREY}, (width, height, side)
        if h >= 21:  # (as round as the app's)
            assert image.getpixel((x, y + h - 1)) == GREY == image.getpixel((x + w - 1, y + h - 1)), (width, height)
    s.alive()


def test_how_high_a_title_bar_is(s):
    """Title bars are lower or higher for whoever wants that. What is in a window stays as
    large as it is; one that fills the screen goes on doing that."""
    plain_desktop(s)
    app = Told(s, 1)
    floating = app.new("SSD-one")
    stands(s, floating, 500, 300)
    whole = app.new("SSD-two")
    s.cmd("tile", whole, "max")
    wait_for(lambda: s.windows()[whole]["width"] == 1600, "it to fill the screen")
    was, full = s.windows()[floating]["content"], frame_of(s.windows()[whole])
    inside = s.windows()[whole]["content"]["height"]
    bar = lambda w: w["content"]["y"] - w["y"] - 3
    for word, height in (("compact", 24), ("large", 34), ("regular", 28)):
        s.cmd("set", "title_bars", word)
        now = wait_for(lambda: bar(s.windows()[floating]) == height and s.windows(), f"{word} ones")
        assert (now[floating]["content"]["width"], now[floating]["content"]["height"]) == (
            was["width"], was["height"]), (word, now[floating])
        wait_for(lambda: frame_of(s.windows()[whole]) == full and
                 s.windows()[whole]["content"]["height"] == inside + 28 - height, f"it to fill the screen, {word}")
        # Its buttons are in the middle of it.
        s.cmd("focus", 1, floating)
        s.cmd("pin", floating, "top", "on")
        w = s.windows()[floating]
        image = picture(s, word)
        lit = [dy for dy in range(4, height + 2) if any(
            near(image.getpixel((w["x"] + w["width"] - 3 - 15 + dx, w["y"] + dy)), (240, 240, 245), 60)
            for dx in range(-5, 6))]
        assert abs((lit[0] + lit[-1]) / 2 - (3 + (height - 1) / 2)) <= 1, (word, lit)
    s.alive()


def test_title_bars_while_it_fills_the_screen(s):
    """A window that fills a part of the screen, or all of it, while title bars get higher or
    lower is as large as it was once it floats again. So is one whose screen was away then."""
    window = Told(s, 1).new("SSD-one")
    s.cmd("place", window, 300, 200)
    content = lambda: s.windows()[window]["content"]
    size = lambda: (content()["width"], content()["height"])
    was = size()
    bar = lambda word: s.cmd("set", "title_bars", word)

    def fills(how):
        if how == "fullscreen":
            s.cmd("fullscreen", window, "on")
        else:
            s.cmd("tile", window, how)
        wait_for(lambda: size()[1] > was[1] + 100, f"it to be larger: {how}")

    def floats(how):
        for words in (("fullscreen", window, "off"), ("tile", window, "none")):
            s.cmd(*words)
        wait_for(lambda: size()[0] == was[0], f"it to float again: {how}")
        assert size() == was, (how, size(), was)

    for how in ("max", "left", "fullscreen"):
        for words in (("large",), ("compact",), ("regular",), ("compact", "large", "regular", "large")):
            fills(how)
            for word in words:
                bar(word)
            floats((how, words))
    fills("left")
    fills("fullscreen")
    bar("compact")
    floats("both")
    s.cmd("output-add", "1280x800", "SIDE")
    s.cmd("send", window, "screen", "SIDE")
    fills("left")
    s.cmd("output-remove", "SIDE")
    bar("large")
    s.cmd("output-add", "1280x800", "SIDE")
    wait_for(lambda: s.windows()[window]["output"] == "SIDE", "it to be back there")
    bar("regular")
    floats("its screen is back")
    s.alive()


def test_title_buttons_at_the_left(s):
    """The buttons of a title bar can be at its left end, as on a Mac: first the one that
    closes it. The name comes after them."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    w = stands(s, window, 500, 300)
    right = [w["x"] + w["width"] - 3 - i * 30 - 15 for i in range(3)]
    left = [w["x"] + 3 + i * 30 + 15 for i in range(3)]
    s.cmd("set", "title_buttons", "left")
    # (At the right there is only the bar now, which moves the window.)
    s.cmd("click", 1, right[0], w["y"] + 17)
    assert window in s.windows()
    s.cmd("click", 1, left[2], w["y"] + 17)
    wait_for(lambda: s.windows()[window]["tile"] == "maximized", "it to fill the screen")
    s.cmd("tile", window, "none")
    wait_for(lambda: frame_of(s.windows()[window]) == frame_of(w), "it as it was")
    s.cmd("click", 1, left[1], w["y"] + 17)
    wait_for(lambda: s.windows()[window]["minimized"], "it to be out of the way")
    s.cmd("focus", 1, window)
    wait_for(lambda: not s.windows()[window]["minimized"], "it to be back")
    # On an infinite desktop there is nothing to fill: there are two of them.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("click", 1, left[2], w["y"] + 17)
    settled(s)
    assert s.windows()[window]["tile"] in ("none", None, "")
    s.cmd("move", 1, 1590, 890)
    line = picture(s, "two").crop((left[2] - 6, w["y"] + 17, left[2] + 14, w["y"] + 18))
    assert BLUE in [c for _, c in line.getcolors()], "the name did not move up"
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    settled(s)
    w = s.windows()[window]
    s.cmd("click", 1, w["x"] + 3 + 15, w["y"] + 17)
    wait_for(lambda: app.heard("close"), "it to be asked to close")
    s.alive()


def test_how_strong_a_colour_is(s):
    """The line in somebody's colour is as thick as they like it. And two people who are in
    one window share it: each has a part of it."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    x, y, width, height = frame_of(stands(s, window, 500, 300))
    thick = lambda image: next(i for i in range(8) if image.getpixel((x + i, y + 100)) != BLUE)
    for word, most in (("subtle", 1), ("strong", 3), ("regular", 2)):
        s.cmd("set", "accent", word)
        assert thick(picture(s, word)) == most, word
    two = s.new_cursor("Ann")
    s.cmd("cursor-color", two, "#ff9640")
    s.cmd("focus", two, window)
    s.cmd("move", two, 1550, 890)
    both = picture(s, "both")
    assert both.getpixel((x, y + 100)) == BLUE and both.getpixel((x + width - 1, y + 100)) == ORANGE
    assert both.getpixel((x + width // 4, y)) == BLUE and both.getpixel((x + 3 * width // 4, y)) == ORANGE
    s.cmd("cursor-remove", two)
    s.cmd("focus", 1, "none")
    nobody = picture(s, "nobody")
    assert near(nobody.getpixel((x, y + 100)), LINE, 6) and not near(nobody.getpixel((x + 1, y + 100)), LINE, 6)
    s.alive()


def test_a_window_that_hangs_is_dimmed_evenly(s):
    """What a window shows is dimmed while its app hangs, and the line around it is not: not at
    the corners either, whoever has been in it since. If the app has round corners of its own,
    it is as round as those."""
    plain_desktop(s)
    s.cmd("set", "shadows", "off")
    two = s.new_cursor("Ann")
    s.cmd("cursor-color", two, "#ff9640")
    s.cmd("move", two, 1500, 850)
    app = Told(s, 1)
    app.new("SSD-one")
    app.new("SSD-OWN-bar")
    app.do("round", "SSD-OWN-bar", 15)
    app.do("hide", "SSD-OWN-bar")
    app.do("show", "SSD-OWN-bar")
    app.do("round", "SSD-OWN-bar", 15)
    for name, x in (("SSD-one", 200), ("SSD-OWN-bar", 700)):
        s.cmd("place", titled(s, name)["id"], x, 300)

    def corners(image, frame):
        """At each: how much of it is all line, and how much is all desktop."""
        x, y, width, height = frame
        found = []
        for at in ((x, y), (x + width - 20, y), (x, y + height - 20), (x + width - 20, y + height - 20)):
            inside = list(image.crop((*at, at[0] + 20, at[1] + 20)).getdata())
            found.append((sum(near(c, BLUE, 3) for c in inside), inside.count(GREY)))
        return found

    for name in ("SSD-one", "SSD-OWN-bar"):
        window = titled(s, name)["id"]
        s.cmd("focus", 1, window)
        frame, inside = frame_of(s.windows()[window]), s.windows()[window]["content"]
        middle = inside["x"] + 40, inside["y"] + 40
        image = picture(s, f"{name}-before")
        whole, clear = corners(image, frame), image.getpixel(middle)
        assert all(line > 20 for line, _ in whole[2:]), whole
        with stopped(s.windows()[window]["pid"]):
            s.cmd("focus", 1, "none")
            s.cmd("focus", 1, window)
            wait_for(lambda: not s.windows()[window]["responding"], "it to be missed")
            image = picture(s, f"{name}-hangs")
            assert sum(image.getpixel(middle)) < sum(clear) - 60, (name, clear, image.getpixel(middle))
            assert corners(image, frame)[2:] == whole[2:], name
            for corner in ((0, 0), (0, 1), (1, 0), (1, 1)):  # (all of what the app shows)
                at = [inside[k] + (inside[size] - 1 - 7 if far else 7)
                      for k, size, far in zip("xy", ("width", "height"), corner)]
                assert image.getpixel(tuple(at)) == image.getpixel(middle), (name, corner)
            s.cmd("focus", 1, "none")
            s.cmd("focus", two, window)
            s.cmd("focus", two, "none")
            s.cmd("focus", 1, window)
            assert corners(picture(s, f"{name}-again"), frame)[2:] == whole[2:], f"{name}: dimmed there"
        wait_for(lambda: s.windows()[window]["responding"], "it to be back")
        assert corners(picture(s, f"{name}-back"), frame)[2:] == whole[2:], name
    s.alive()


def test_letters_in_one_colour(s):
    """What qoo writes has no red or blue edges: each point of it is the colour of the ground,
    that of the letters, or something between those. Also with more pixels than points."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-Willitwave")
    for scale in (1, 2):
        s.cmd("output", "HEADLESS-1", "scale", scale)
        w = wait_for(lambda: s.windows()[window], "it")
        s.cmd("focus", 1, "none")
        s.cmd("move", 1, 700, 440)
        image = picture(s, f"letters-{scale}")
        x, y = (w["x"] + 8) * scale, (w["y"] + 6) * scale
        part = image.crop((x, y, x + 120 * scale, y + 20 * scale))
        ground, colours = part.getpixel((0, 0)), {c for _, c in part.getcolors(9999)}
        letters = max(colours, key=sum)
        assert sum(letters) > sum(ground) + 200, (scale, ground, letters)
        for c in colours:
            much = (sum(c) - sum(ground)) / (sum(letters) - sum(ground))
            assert near(c, [g + (l - g) * much for g, l in zip(ground, letters)], 6), (scale, c, ground, letters)
    s.alive()


def test_where_a_window_would_go(s):
    """Carried to an edge, a window is shown the place it would have there: a line in the
    colour of whoever carries it, with a little of that colour in it. It is a bit within
    that place, and is gone when they turn back."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    w = stands(s, window, 500, 300)
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 900, 500)
    beside = picture(s, "carried")
    assert beside.getpixel((1500, 700)) == (128, 128, 128)
    s.cmd("move", 1, 1599, 500)
    shown = picture(s, "shown")
    top = s.cmd("panel")["height"]
    assert shown.getpixel((1200, 899 - 6)) == BLUE and shown.getpixel((800 + 6, 700)) == BLUE
    assert shown.getpixel((1200, 899 - 2)) == (128, 128, 128) == shown.getpixel((790, 850))
    inside = shown.getpixel((1000, 850))
    assert inside[0] < 128 < inside[2] and not near(inside, BLUE, 40), inside
    assert shown.getpixel((800 + 7, top + 7)) == (128, 128, 128), "its corner is not round"
    s.cmd("move", 1, 900, 500)
    assert same(picture(s, "back"), beside)
    s.cmd("move", 1, 1599, 500)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: frame_of(s.windows()[window])[2] == 800, "it to fill the right half")
    s.cmd("move", 1, 100, 890)
    assert picture(s, "there").getpixel((100, 600)) == (128, 128, 128)
    s.alive()


def test_background_of_a_turned_phone(s):
    """A phone that is turned and turned back has its background at once: the picture is
    not read again. (A file that is new as well, but says it is not, would show if it was.)"""
    from PIL import Image
    path = os.path.join(s.dir, "held.png")

    def paint(colour):
        was = os.stat(path).st_mtime_ns if os.path.exists(path) else None
        Image.new("RGB", (640, 640), colour).save(path)
        if was:
            os.utime(path, ns=(was, was))

    paint((200, 30, 30))
    s.cmd("set", "wallpaper", text=path)
    Told(s, 1).new("SSD-one") # (alone, the background would be the whole picture, and held on to as that)
    phone = Own(s, "Ann", "600x600")
    seen = lambda: phone.pixel(5, 470)
    s.cmd("audience", phone.id, "size", "480x800")
    wait_for(lambda: near(seen(), (200, 30, 30)), "the picture on it")
    paint((30, 30, 200))
    s.cmd("audience", phone.id, "size", "800x480")
    wait_for(lambda: phone.picture().size == (800, 480), "the new size")
    assert near(seen(), (200, 30, 30)), "reuse the decoded picture at a new size"
    s.cmd("audience", phone.id, "size", "480x800")
    wait_for(lambda: phone.picture().size == (480, 800) and near(seen(), (200, 30, 30)),
             "the one it had that way round")
    s.cmd("audience", phone.id, "size", "800x480")
    wait_for(lambda: phone.picture().size == (800, 480) and near(seen(), (200, 30, 30)), "and the other one")
    # A real change at the same path replaces both the source and scaled pictures.
    changed = os.stat(path).st_mtime_ns + 2_000_000_000
    os.utime(path, ns=(changed, changed))
    for size in ("480x800", "800x480"):
        s.cmd("audience", phone.id, "size", size)
        wait_for(lambda: near(seen(), (30, 30, 200)), "the new file")
    # Resizing uses the decoded original. The screen keeps its own picture after that goes.
    held = lambda: s.cmd("stats")["wallpaper"]["bytes"]
    assert held() == 640 * 640 * 4
    wait_for(lambda: held() == 0, "the decoded wallpaper to go")
    assert near(seen(), (30, 30, 200))
    paint((30, 200, 30))
    s.cmd("audience", phone.id, "size", "820x480")
    wait_for(lambda: near(seen(), (30, 200, 30)), "the file to be read again at the next size")


test_background_of_a_turned_phone.env = {"QOO_TEST_WALLPAPER_MS": "1500"}


def test_no_shadow_on_the_bar(s):
    """What comes up right under the bar hangs from that: its shadow is on the windows and the
    desktop, and the bar is as it would be without any."""
    from PIL import ImageChops
    plain_desktop(s)
    button = next(i for i in s.cmd("panel")["items"] if i["kind"] == "desktop" and i["id"] == 2)

    def seen(label):
        """All but the clock, at the right end of the bar; and that without the bar."""
        image = picture(s, label)
        return image.crop((0, 0, 1450, 34)), image.crop((0, 36, 1600, 900))

    def as_without(name):
        bar, rest = seen(name)
        s.cmd("set", "shadows", "off")
        bar_without, rest_without = seen(name + "-without")
        s.cmd("set", "shadows", "on")
        assert not ImageChops.difference(bar, bar_without).getbbox(), name
        assert ImageChops.difference(rest, rest_without).getbbox(), (name, "it has none at all")
    s.cmd("move", 1, button["x"] + 8, button["y"] + 12)
    wait_for(lambda: s.cmd("tips")["cursors"][0]["showing"], "the tip")
    as_without("tip")
    s.cmd("move", 1, 800, 600)
    s.cmd("notify", 1, text="One")
    wait_for(lambda: any(n["visible"] for n in s.cmd("notifications")["notifications"]), "a note")
    as_without("note")
    s.alive()


def test_the_look_from_the_start(s):
    """What was chosen is so from the first window on."""
    s.cmd("cursor-color", 1, "#4299ff")
    s.cmd("move", 1, 1590, 890)
    app = Told(s, 1)
    window = app.new("SSD-one")
    w = s.windows()[window]
    assert w["content"]["y"] - w["y"] == 3 + 24
    image = picture(s, "first")
    assert image.getpixel((w["x"], w["y"])) == image.getpixel((w["x"] + 2, w["y"] + 2)) == BLUE
    s.alive()


test_the_look_from_the_start.env = {"QOO_TITLE_BARS": "compact", "QOO_CORNERS": "square", "QOO_ACCENT": "strong"}
