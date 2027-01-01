"""How things move: how long that takes, what is seen on the way, how somebody has less of
it, and that it ends as it would have without."""
import glob
import os
import time

from support import (
    wait_for, near, settled, overview, put, Told, frame_of, sheet, sheet_row, press, click_row,
    same, shot_image, right_click,
)

GREY, PINK = (128, 128, 128), (255, 0, 170)


def picture(s, label):
    """What is on the screen right now, half-way or not."""
    from PIL import Image
    with Image.open(s.screenshot(label)) as image:
        return image.convert("RGB")


def plain_desktop(s):
    from PIL import Image
    path = os.path.join(s.dir, "grey.png")
    Image.new("RGB", (1600, 900), GREY).save(path)
    s.cmd("set", "wallpaper", text=path)
    s.cmd("move", 1, 1590, 890)
    settled(s)


def spans(image, colour, box, by=30):
    """The columns and lines within `box` that have something of that colour."""
    x, y, width, height = box
    part = image.crop((x, y, x + width, y + height)).load()
    at = [(i, k) for i in range(width) for k in range(height) if near(part[i, k], colour, by)]
    return (sorted({x + i for i, _ in at}), sorted({y + k for _, k in at}))


def how_long(s, *words):
    """How long the screen moves after that."""
    began = time.monotonic()
    s.cmd(*words)
    assert overview(s)["moving"], words
    settled(s)
    return time.monotonic() - began


def test_how_fast_things_move(s):
    """Settings, Appearance: faster, slower, less or none of it, and it counts at once."""
    s.cmd("sheet", 1, "settings", "appearance")
    assert sheet_row(s, "animations")["pick"] == "Normal" and not sheet_row(s, "motion")["on"]
    assert overview(s)["movement"] == "full"
    took = {}
    for name, word in (("Fast", "fast"), ("Relaxed", "relaxed"), ("Normal", "on")):
        press(s, "animations", name)
        assert s.cmd("settings")["settings"]["animations"] == word
        settled(s)
        took[name] = min(how_long(s, "desktop", 1, to) for to in (2, 1, 2, 1))
    assert took["Fast"] < took["Normal"] < took["Relaxed"], took
    assert took["Fast"] < 4 * 0.24 * 0.8 and took["Relaxed"] > 4 * 0.24 * 1.4, took
    click_row(s, "motion")
    assert s.cmd("settings")["settings"]["motion"] == "less" and overview(s)["movement"] == "less"
    press(s, "animations", "Off")
    assert overview(s)["movement"] == "none"
    s.cmd("desktop", 1, 2)
    assert not overview(s)["moving"]
    s.cmd("desktop", 1, 1)
    press(s, "animations", "Normal")
    click_row(s, "motion")
    assert overview(s)["movement"] == "full"
    s.alive()


test_how_fast_things_move.env = {"QOO_ANIMATIONS": None, "QOO_TEST_SLOWER": "4"}


def test_a_window_on_its_way(s):
    """One that is made as large as the screen gets there with what is in it as sharp as it
    was: nothing of that is stretched. And whoever changes their mind half-way sees it turn
    around where it is."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    app.do("opaque", "SSD-one")
    app.do("spot", "SSD-one", 40, 40, 30, 30, "ff00aa")
    s.cmd("focus", 1, window)
    settled(s)
    put(s, window, 600, 350)
    s.cmd("move", 1, 1590, 890)
    settled(s)
    was = frame_of(s.windows()[window])
    at = s.windows()[window]["content"]
    rest = picture(s, "rest")
    whole = (0, 40, 1600, 850)
    assert spans(rest, PINK, whole) == (list(range(at["x"] + 40, at["x"] + 70)), list(range(at["y"] + 40, at["y"] + 70)))

    s.cmd("tile", window, "max")
    time.sleep(0.5)
    half = picture(s, "half")
    assert overview(s)["moving"]
    across, down = spans(half, PINK, whole, 12)
    assert len(across) == len(down) == 30 and across[0] < at["x"] + 40 and down[0] < at["y"] + 40, (across, down)
    assert half.getpixel((20, 880)) == GREY or near(half.getpixel((20, 880)), GREY, 40)
    # Back again, from where it is: it has never been at (0, 0).
    s.cmd("tile", window, "none")
    turned = spans(picture(s, "turned"), PINK, whole, 12)[0]
    assert len(turned) == 30 and turned[0] <= at["x"] + 40, turned
    settled(s)
    assert frame_of(s.windows()[window]) == was
    assert same(picture(s, "back"), rest)

    # Put away: it gets smaller on its way up, as wide as it is high in proportion. Taken
    # out half-way, it comes back from there.
    s.cmd("minimize", window)
    time.sleep(0.5)
    away = picture(s, "away")
    assert overview(s)["moving"] and away.getpixel((was[0] + 5, was[1] + was[3] - 5)) == GREY
    across, down = spans(away, PINK, (0, 32, 1600, 850), 60)
    assert across and abs(len(across) - len(down)) <= 1 and len(across) < 30, (across, down)
    s.cmd("focus", 1, window)
    s.cmd("move", 1, 1590, 890)
    again = picture(s, "again")
    assert overview(s)["moving"] and again.getpixel((was[0] + 5, was[1] + was[3] - 5)) == GREY
    settled(s)
    assert same(picture(s, "out"), rest)
    s.alive()


test_a_window_on_its_way.env = {"QOO_ANIMATIONS": "on", "QOO_TEST_SLOWER": "8"}


def test_less_motion(s):
    """With less of it nothing goes across the screen: a window comes and goes in its place,
    and one desktop takes the place of the other."""
    plain_desktop(s)
    app = Told(s, 1)
    window = app.new("SSD-one")
    app.do("opaque", "SSD-one")
    s.cmd("focus", 1, window)
    settled(s)
    put(s, window, 600, 350)
    s.cmd("move", 1, 1590, 890)
    s.cmd("set", "shadows", "off")
    settled(s)
    x, y, width, height = frame_of(s.windows()[window])
    rest = picture(s, "rest")
    inside = x + width // 2, y + height - 20

    def beside(image):
        """Is there nothing but the desktop around it?"""
        image.paste(GREY, (x, y, x + width, y + height))
        return image.crop((0, 40, 1600, 860)).getcolors(4) == [(1600 * 820, GREY)]
    ways = ("minimize", window), ("focus", 1, window), ("desktop", 1, 2), ("desktop", 1, 1)
    for words in ways:
        s.cmd(*words)
        s.cmd("move", 1, 1590, 890)
        time.sleep(0.25)
        half = picture(s, words[0])
        assert overview(s)["moving"], words
        there = half.getpixel(inside)
        assert there not in (GREY, rest.getpixel(inside)), (words, there)
        assert beside(half), words
        settled(s)
    assert same(picture(s, "after"), rest)
    s.alive()


test_less_motion.env = {"QOO_ANIMATIONS": "on", "QOO_MOTION": "less", "QOO_TEST_SLOWER": "8"}


def test_what_is_said_of_a_window_comes_last(s):
    """In the view of everything, the line about the chosen window and its name come when it
    is as good as there: until then windows pass over each other."""
    plain_desktop(s)
    window = Told(s, 1).new("SSD-one")
    s.cmd("focus", 1, window)
    settled(s)
    put(s, window, 500, 300)
    s.cmd("move", 1, 1590, 890)
    settled(s)

    def look(label):
        """Where its own line is, and whether there is another one outside of that, three points
        wide and as far from it. (Both are blue, as who is in it.)"""
        image = picture(s, label)
        row = [image.getpixel((x, 500)) for x in range(1600)]
        blue = [b - r > 15 for r, _, b in row]
        starts = [x for x in range(1, 1600) if blue[x] and not blue[x - 1]]
        own = next(x for x in starts if near(row[x + 2], (17, 17, 23), 12))  # (the dark one inside it)
        return own, own - 6 in starts
    began, lined = look("rest")
    assert not lined
    s.cmd("overview", 1, "on")
    seen = []
    while overview(s)["moving"]:
        seen.append(look("way"))
    ends, lined = look("there")
    assert lined and abs(ends - began) > 60, (began, ends)
    far = [((own - began) / (ends - began), lined) for own, lined in seen]
    early = [lined for way, lined in far if 0.55 < way < 0.88]
    assert early and not any(early), far
    s.alive()


test_what_is_said_of_a_window_comes_last.env = {"QOO_ANIMATIONS": "on", "QOO_TEST_SLOWER": "12"}


def test_a_screen_that_does_not_keep_up(s):
    """If its pictures come too late there is less movement on it, and then none, for a
    while. Whoever says how they want it has it like that again."""
    how = lambda: overview(s)["movement"]
    assert how() == "full"
    seen = [how()]
    for i in range(12):
        s.cmd("desktop", 1, 2 - i % 2)
        settled(s)
        if how() != seen[-1]:
            seen.append(how())
    assert seen == ["full", "less", "none"], seen
    s.cmd("desktop", 1, 2)
    assert not overview(s)["moving"]
    s.cmd("desktop", 1, 1)
    s.cmd("set", "animations", "on")
    assert how() == "full"
    s.alive()


test_a_screen_that_does_not_keep_up.env = {"QOO_ANIMATIONS": "on", "QOO_LATE_MS": "1"}


def test_a_picture_of_what_has_come_to_rest(s):
    """Whoever takes a picture while somebody's window goes has nothing of that in it: it is
    closed, and only still seen to go."""
    from PIL import Image
    plain_desktop(s)
    ann = s.new_cursor("Ann")
    s.cmd("move", ann, 1590, 60)
    window = s.spawn_window(1, "foot -W 60x20 -e cat")
    settled(s)
    x, y, width, height = (s.windows()[window["id"]][k] for k in ("x", "y", "width", "height"))
    s.cmd("move", 1, 1590, 890)
    s.cmd("close", window["id"])
    wait_for(lambda: window["id"] not in s.windows(), "it to be closed")
    assert overview(s)["moving"]
    s.cmd("key", ann, "shift+Print")
    files = lambda: glob.glob(f"{s.dir}/Pictures/*.png")
    path, = wait_for(files, "the picture")
    wait_for(lambda: any(n["summary"] == "Screenshot saved and copied" for n in s.notifications()), "all of it")
    with Image.open(path) as image:
        part = image.convert("RGB").crop((x, y, x + width, y + height))
    assert part.getcolors(4) == [(width * height, GREY)], "there is something of it"
    s.alive()


test_a_picture_of_what_has_come_to_rest.env = {"QOO_ANIMATIONS": "on", "QOO_TEST_SLOWER": "8"}


def test_menus_and_notes_come_and_go(s):
    """A menu fades out where it was, and is not there for whoever clicks meanwhile. A
    notification comes in from the side, and one that takes its place moves up. After that
    everything is where it would be without."""
    plain_desktop(s)
    empty = picture(s, "empty")
    right_click(s, 1, 700, 500)
    menu = wait_for(lambda: sheet(s, 1), "the menu")
    s.cmd("move", 1, 1590, 890)
    settled(s)
    full = picture(s, "menu")
    spot = menu["x"] + menu["width"] - 6, menu["y"] + menu["height"] // 2
    s.cmd("key", 1, "Escape")
    assert not sheet(s, 1) and overview(s)["moving"]
    going = picture(s, "going").getpixel(spot)
    assert going not in (GREY, full.getpixel(spot)), going
    # (It has gone, for a click.)
    right_click(s, 1, *spot)
    other = wait_for(lambda: sheet(s, 1), "a menu of the desktop")
    assert (other["x"], other["y"]) != (menu["x"], menu["y"])
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 1590, 890)
    settled(s)
    assert same(picture(s, "gone"), empty)

    notes = lambda: s.cmd("notifications")["notifications"]
    s.cmd("notify", 1, text="One")
    first = wait_for(lambda: [n for n in notes() if n["visible"]], "the first")[0]
    on_its_way = picture(s, "coming")
    settled(s)
    there = picture(s, "there")
    at = first["x"] + 3, first["y"] + first["height"] // 2
    assert on_its_way.getpixel(at) != there.getpixel(at)
    s.cmd("notify", 1, text="Two")
    wait_for(lambda: len(notes()) == 2, "the second")
    settled(s)
    boxes = [(n["x"], n["y"], n["width"], n["height"]) for n in notes()]
    both = picture(s, "both")
    for x, y, width, height in boxes:
        assert both.getpixel((x + width // 2, y + height - 6)) != GREY and both.getpixel((x + width // 2, y - 1)) != both.getpixel((x + width // 2, y + 3))
    # It does not come from the screen beside that one.
    for n in notes():
        s.cmd("dismiss", n["id"])
    s.cmd("output-add", "1600x900", "SIDE")
    one = "HEADLESS-1" if s.outputs()["SIDE"]["x"] else "SIDE"
    edge = s.outputs()[one]["x"]
    s.cmd("move", 1, edge + 800, 890)
    settled(s)
    beside = next(name for name in s.outputs() if name != one)
    s.cmd("notify", 1, text="Three")
    for i in range(4):
        left = shot_image(s.cmd("shot", "screen", beside)).convert("RGB").crop((0, 36, 60, 300))
        assert [c for _, c in left.getcolors(9999)] == [GREY], i
    assert notes()[0]["output"] == one and picture(s, "beside")
    s.alive()


test_menus_and_notes_come_and_go.env = {"QOO_ANIMATIONS": "on", "QOO_TEST_SLOWER": "6"}
