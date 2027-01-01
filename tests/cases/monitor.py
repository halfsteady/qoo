"""What a monitor is given, and the pointer that it draws itself. (tests/card.c is the card.)"""
import glob
import os
import time

from pulse import Pulse
from support import (
    wait_for, Image_open, Session, Told, Typist, read, near, shot_image, card, look, middle, press, stopped,
)


def shown(q):
    """What the monitor has shown so far: (is it the same picture as before?, what is new)."""
    lines = [line.split() for line in read(q.env["TOLD"]).splitlines()]
    return [(line[0] == "again", *map(int, line[1].split("x"))) for line in lines
            if line[0] in ("again", "other")]


def after(q, do, what="the monitor to show it"):
    before = len(shown(q))
    do()
    return wait_for(lambda: shown(q)[before:], what)


def until_the_clock_rests(seconds):
    """The one in the bar is something new to show, just after each minute: not within that time."""
    left = 60 - time.time() % 60
    if left < seconds:
        time.sleep(left + 0.3)


def hand(q, *words):
    with open(q.env["HAND"], "w") as f:
        f.write(" ".join(map(str, words)) + "\n")


def bare(q):
    """What the monitor has, without the pointer that it lays over it."""
    from PIL import Image
    path = os.path.join(q.dir, "bare")
    if os.path.exists(path):
        os.unlink(path)
    hand(q, "save", path)
    wait_for(lambda: os.path.exists(path), "what the monitor has")
    output = q.outputs()["HEADLESS-1"]["mode"]
    with open(path, "rb") as f:
        return Image.frombytes("RGB", (output["width"], output["height"]), f.read(), "raw", "BGRX")


def test_only_what_is_new_goes_to_the_card(s):
    """The card is given what is new in a picture, and has all of it then. (qoo looks itself
    each time, with QOO_CHECK_PICTURES, and gives up if it is not so.) The host of a virtual
    machine is told what is new only while it has one and the same picture to look at."""
    for name, env in (("card", {"DRIVER": "other"}), ("host", {"DRIVER": "virtio_gpu"}),
                      ("blobs", {"DRIVER": "virtio_gpu", "BLOBS": "1"})):
        q = Session(f"{s.name}-{name}", env=card(
            QOO_CHECK_PICTURES="1", QOO_HW_CURSOR="0", QOO_ANIMATIONS="on", **env))
        try:
            window = q.spawn_window(1, "foot -w 300x200")["id"]
            time.sleep(0.5)
            began = len(shown(q))
            for x in (100, 400, 700):
                after(q, lambda: q.cmd("place", window, x, 200))
            after(q, lambda: q.type(1, "abc"))
            q.cmd("move", 1, 1200, 700)
            time.sleep(0.8)  # (a window it came from lights up no more)
            small = after(q, lambda: q.cmd("move", 1, 1210, 705))
            assert all(w < 200 and h < 100 for _, w, h in small), small
            for what in ("launcher", "overview"):
                for on in (("open", "close") if what == "launcher" else ("on", "off")):
                    after(q, lambda: q.cmd(what, 1, on))
                    time.sleep(0.4)
            q.cmd("desktop", 1, 2)
            q.cmd("desktop", 1, 1)
            q.screenshot("card")
            q.cmd("shot", "screen", "HEADLESS-1")
            told = shown(q)[began:]
            again = sum(one[0] for one in told)
            assert len(told) > 20 and again == (len(told) if name == "host" else 0), (name, told)
            # Another size: what the card had is of no use.
            for mode in ("1200x800", "1600x900"):
                after(q, lambda: q.cmd("output", "HEADLESS-1", "mode", mode))
                for x in (120, 420):
                    after(q, lambda: q.cmd("place", window, x, 220))
            made = [line for line in read(q.env["TOLD"]).splitlines() if line.startswith("made")]
            gone = read(q.env["TOLD"]).splitlines().count("gone")
            assert len(made) - gone <= 4, (made, gone)
            q.alive()
        finally:
            q.close()


def arrows(image, color, x, y):
    """How much of a pointer in this colour there is at (x, y)."""
    around = image.crop((x - 4, y - 4, x + 20, y + 26))
    return sum(n for n, got in around.getcolors(9999) if near(got, color))


def test_the_monitors_own_pointer(s):
    """In a virtual machine the pointer of its own mouse lies over the picture, so it can move
    without a new one. Whoever looks from elsewhere sees it all the same, and once."""
    q = Session(f"{s.name}-host", env=card(DRIVER="virtio_gpu", QOO_CHECK_PICTURES="1"))
    color = tuple(int(q.cursors()[1]["color"][i:i + 2], 16) for i in (1, 3, 5))
    whose = lambda: q.outputs()["HEADLESS-1"]["hardware_pointer"]
    width, height = 1600, 900

    def go(x, y):
        hand(q, "move", 0, (x + 0.1) / width, (y + 0.1) / height)
        at = lambda: tuple(int(q.cursors()[1][axis]) for axis in "xy")
        wait_for(lambda: at() == (x, y), f"it to be at {x}, {y}")
    try:
        assert whose() == 0
        go(500, 500)
        wait_for(lambda: whose() == 1, "the monitor to have it")
        until_the_clock_rests(3)
        go(505, 500)
        time.sleep(0.3)
        # It moves, and nothing is drawn: its name is out of the way.
        before = len(shown(q))
        for i in range(12):
            go(510 + 10 * i, 500 + 5 * i)
            time.sleep(0.03)
        assert shown(q)[before:] == []
        x, y = 620, 555
        over = [line for line in read(q.env["TOLD"]).splitlines() if line.startswith("over")]
        assert len(over) >= 12 and over[-1] == f"over {x - 4},{y - 3}", over  # (its hot spot)
        assert arrows(bare(q), color, x, y) == 0
        # Once it rests its name is there again.
        time.sleep(1)
        named = shown(q)[before:]
        assert len(named) <= 2 and named[-1][1] > 10, named
        # A picture that qoo takes has it, and leaves everything as it is.
        mine = shot_image(q.cmd("shot", "screen", "HEADLESS-1"))
        assert arrows(mine, color, x, y) > 60 and whose() == 1
        # One that another program takes has it, in the same place.
        from PIL import Image, ImageChops
        with Image.open(q.screenshot("theirs")) as theirs:
            differ = ImageChops.difference(theirs.convert("RGB"), mine)
            assert max(high for _, high in differ.crop((x - 40, y - 40, x + 60, y + 60)).getextrema()) <= 2
        assert whose() == 0 and arrows(bare(q), color, x, y) > 60  # (it is drawn meanwhile)
        time.sleep(1.1)
        go(x + 1, y)
        wait_for(lambda: whose() == 1, "the monitor to have it again")
        assert arrows(bare(q), color, x, y) == 0
        # Put somewhere by something else than its mouse, until that moves again.
        q.cmd("move", 1, 400, 600)
        wait_for(lambda: whose() == 0 and arrows(bare(q), color, 400, 600) > 60, "it to be drawn where it was put")
        go(x, y)
        wait_for(lambda: whose() == 1, "the monitor to have it with its mouse")
        # Somebody who watches all the time.
        viewer = q.vnc_server(5941)
        wait_for(lambda: whose() == 0, "it to be drawn for them")
        for at in ((700, 400), (900, 450)):
            go(*at)
            time.sleep(0.4)
            pixel, pointers = viewer.frame()
            seen = sum(near(pixel(at[0] + i, at[1] + j), color) for i in range(-4, 20) for j in range(-4, 26))
            assert seen > 60 and all(size == (0, 0) for size in pointers), (seen, pointers)
        viewer.close()
        q.helpers[-1].terminate()
        q.helpers.pop().wait()
        time.sleep(1.1)
        go(800, 500)
        wait_for(lambda: whose() == 1, "the monitor to have it once they are gone")
        # A picture of the window it is over has it too.
        w = q.spawn_window(1, "foot -w 400x300")
        go(w["x"] + 200, w["y"] + 150)
        time.sleep(0.5)
        part = q.cmd("shot", "window", w["id"])
        beam = arrows(shot_image(part), color, w["x"] + 200 - part["x"], w["y"] + 150 - part["y"])
        assert beam > 5 and arrows(bare(q), color, w["x"] + 200, w["y"] + 150) == 0, beam
        q.cmd("close", w["id"])
        go(800, 500)
        # Another one is drawn, as ever, and moves by itself.
        two = q.new_cursor("two")
        q.cmd("move", two, 300, 650)
        other = tuple(int(q.cursors()[two]["color"][i:i + 2], 16) for i in (1, 3, 5))
        wait_for(lambda: arrows(bare(q), other, 300, 650) > 60, "the other to be drawn")
        assert whose() == 1
        # An image that is too large for the card is drawn; a smaller one is not.
        q.cmd("set", "cursor_size", 72)
        go(801, 500)
        wait_for(lambda: whose() == 0 and arrows(bare(q), color, 801, 500) > 60, "a large one to be drawn")
        q.cmd("set", "cursor_size", 24)
        time.sleep(0.2)
        go(803, 500)
        wait_for(lambda: whose() == 1, "the small one to be the monitor's")
        # Another mode, and a screen that stands on its side.
        for words in (("scale", 2), ("scale", 1), ("transform", 90), ("transform", "normal")):
            q.cmd("output", "HEADLESS-1", *words)
            o = q.outputs()["HEADLESS-1"]
            width, height = o["width"], o["height"]
            time.sleep(0.3)
            assert whose() == 0, words  # (where it was is not where the hand is, until that moves)
            go(320, 310)
            go(300, 310)
            wait_for(lambda: whose() == 1, f"it to be the monitor's after {words}")
            time.sleep(0.8)  # (its name is back)
            mine = shot_image(q.cmd("shot", "screen", "HEADLESS-1"))
            scale = mine.size[0] // width
            with Image.open(q.screenshot("turned")) as theirs:
                differ = ImageChops.difference(theirs.convert("RGB").resize(mine.size), mine)
                box = [scale * n for n in (290, 300, 330, 340)]
                assert max(high for _, high in differ.crop(box).getextrema()) <= 3, words
            time.sleep(1.1)
        q.alive()
    finally:
        q.close()
    # A card that will not hear of the pointer alone is given the same picture once more.
    width, height = 1600, 900
    q = Session(f"{s.name}-stuck", env=card(DRIVER="virtio_gpu", STUCK="1"))
    try:
        go(500, 500)
        wait_for(lambda: whose() == 1, "the monitor to have it")
        until_the_clock_rests(2)
        go(505, 500)
        time.sleep(0.3)
        before = len(shown(q))
        for i in range(12):
            go(510 + 10 * i, 500 + 5 * i)
            time.sleep(0.03)
        assert len(shown(q)) > before + 5 and set(shown(q)[before:]) == {(True, 1, 1)}, shown(q)[before:]
    finally:
        q.close()
    # Whoever does not want it has it in the picture, and so has a card of another kind.
    for name, env in (("off", {"DRIVER": "virtio_gpu", "QOO_HW_CURSOR": "0"}), ("card", {"DRIVER": "other"})):
        q = Session(f"{s.name}-{name}", env=card(**env))
        try:
            go(500, 500)
            time.sleep(0.3)
            assert "hardware_pointer" not in q.outputs()["HEADLESS-1"]
            assert arrows(bare(q), color, 500, 500) > 60
        finally:
            q.close()


def test_the_next_frame_is_not_before_its_time(s):
    """While only the pointer moves that the monitor draws there are no pictures, and with a picture
    comes the time for the next one. An app that waits for its turn, and what is about to move,
    get it no sooner for that. The pointer does not wait."""
    q = Session(f"{s.name}-host", env=card(DRIVER="virtio_gpu", QOO_ANIMATIONS="on"))
    told = lambda: q.cmd("stats")["screens"][0]
    over = lambda: sum(line.startswith("over") for line in read(q.env["TOLD"]).splitlines())
    try:
        app = Told(q, 1)
        app.new("one")
        hand(q, "move", 0, 0.7, 0.7)
        wait_for(lambda: q.outputs()["HEADLESS-1"]["hardware_pointer"] == 1, "the monitor to have it")
        time.sleep(1)  # (its name is back)
        # An app with nothing new, sixty times in a row: that is a second.
        began, before = time.monotonic(), told()
        app.do("frames", "one", "336699", 60, "idle")
        painted = lambda: read(app.log).count("painted one")
        moved = over()
        for i in range(20):
            hand(q, "move", 0, 0.7 + i / 1000, 0.7)
            time.sleep(0.01)
        assert over() - moved >= 15, "the pointer waits too"
        wait_for(lambda: painted() >= 60, "the app to have had its turns", 5)
        took, after = time.monotonic() - began, told()
        assert 0.7 < took < 2, f"60 turns in {took:.2f} s"
        assert after["due"] - before["due"] < 400, (before, after)
        # One desktop after the other comes in, and stands still for a moment at the end.
        before, began = told(), time.monotonic()
        for i in range(6):
            q.cmd("desktop", 1, 2 - i % 2)
            time.sleep(0.4)
        took, after = time.monotonic() - began, told()
        assert after["due"] - before["due"] < took * 250, (took, before, after)
        assert after["pointers"] - before["pointers"] < 20, (before, after)
    finally:
        q.close()


def test_pinching_faster_than_pictures(s):
    """A touchpad says more often how far the fingers are apart than there are pictures. It
    comes to the same as if each time had been seen to by itself."""
    q = Session(f"{s.name}-host", env=card(DRIVER="virtio_gpu"))
    try:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        q.spawn_window(1, "foot -w 300x200")
        hand(q, "move", 0, 0.6, 0.55)
        began = look(q)
        steps = [(1 - i / 60, 3, -2) for i in range(1, 31)]
        q.cmd("pinch", 1, "begin")
        for step in steps:
            q.cmd("pinch", 1, "by", *step)
        q.cmd("pinch", 1, "end")
        one_by_one = look(q)
        back = look(q, 1, "reset")
        assert look(q, 1, "pan", began["x"] - back["x"], began["y"] - back["y"]) == began
        lines = ["pinch 0 0 0 0"] + ["pinch 0 " + " ".join(map(str, step)) for step in steps]
        hand(q, "\n".join(lines))
        wait_for(lambda: look(q)["zoom"] == 0.5, "it to be half as big")
        at_once = look(q)
        assert all(abs(at_once[n] - one_by_one[n]) <= 3 for n in "xy"), (at_once, one_by_one)
        q.alive()
    finally:
        q.close()


def test_two_mice_and_one_pointer_of_the_monitors(s):
    """The monitor can draw one pointer. With two mice it is that of whoever is at work, and
    does not go to and fro while both are."""
    q = Session(f"{s.name}-host", env=card(DRIVER="virtio_gpu", QOO_CHECK_PICTURES="1"))
    whose = lambda: q.outputs()["HEADLESS-1"]["hardware_pointer"]
    try:
        hand(q, "move", 0, 0.3, 0.5)
        wait_for(lambda: whose() == 1, "the first to have it")
        had = set()
        for i in range(20):
            hand(q, "move", 0, 0.3 + i / 200, 0.5)
            hand(q, "move", 1, 0.6 + i / 200, 0.5)
            time.sleep(0.05)
            had.add(whose())
        two = max(q.cursors())
        assert had == {1} and two != 1, had
        colors = {n: tuple(int(q.cursors()[n]["color"][i:i + 2], 16) for i in (1, 3, 5)) for n in (1, two)}
        places = {n: (round(q.cursors()[n]["x"]), round(q.cursors()[n]["y"])) for n in (1, two)}
        drawn = lambda: {n for n in places if arrows(bare(q), colors[n], *places[n]) > 60}
        assert drawn() == {two}
        time.sleep(3.2)
        hand(q, "move", 1, 0.7, 0.6)
        wait_for(lambda: whose() == two, "the second to have it")
        places[two] = (round(q.cursors()[two]["x"]), round(q.cursors()[two]["y"]))
        wait_for(lambda: drawn() == {1}, "the first to be drawn")
        # Whoever has it goes.
        q.cmd("cursor-remove", two)
        wait_for(lambda: whose() == 1 and not drawn() - {two}, "the first to have it again")
        q.alive()
    finally:
        q.close()


def test_the_monitors_pointer_and_what_else_there_is(s):
    """Whatever lies over the screen, and whatever puts a pointer somewhere else: that of the
    machine's own mouse is there once, on the monitor and in a picture that qoo takes, and not
    at all in one that somebody takes for themselves."""
    from PIL import ImageChops
    pulse = Pulse(s.dir)
    q = Session(f"{s.name}-host", env=card(DRIVER="virtio_gpu", QOO_CHECK_PICTURES="1", QOO_SCREENSHOT=None,
                                           **pulse.env))
    width, height = 1600, 900
    rgb = lambda n: tuple(int(q.cursors()[n]["color"][i:i + 2], 16) for i in (1, 3, 5))
    whose = lambda: q.outputs()["HEADLESS-1"]["hardware_pointer"]
    spot = lambda n: tuple(round(q.cursors()[n][axis]) for axis in "xy")
    dots = lambda n: tuple(round(place * 1600 / width) for place in spot(n))
    taken = lambda: shot_image(q.cmd("shot", "screen", "HEADLESS-1"))

    def go(x, y, n=1):
        hand(q, "move", 0, (x + 0.1) / width, (y + 0.1) / height)
        wait_for(lambda: spot(n) == (x, y), f"{n} to be at {x}, {y}")

    def added(n):
        """How much of a pointer a picture that qoo takes has there, which the monitor's has not."""
        (x, y), pictures = dots(n), (bare(q), taken())
        around = [image.convert("RGB").crop((x - 14, y - 14, x + 20, y + 26)) for image in pictures]
        return sum(max(dot) > 40 for dot in ImageChops.difference(*around).getdata())

    def over(n=1):
        """It lies over the picture, which does not have it."""
        wait_for(lambda: whose() == n, f"the monitor to have that of {n}")
        there = arrows(bare(q), rgb(n), *dots(n))  # (or a corner of its name)
        assert there < 10 and added(n) > 25 and whose() == n, (there, added(n))

    def drawn(n=1):
        """It is in the picture, and nothing lies over that where it is."""
        wait_for(lambda: whose() != n and arrows(bare(q), rgb(n), *dots(n)) > 60, f"that of {n} to be drawn")
        assert added(n) == 0
    try:
        go(500, 500)
        app, me = Told(q, 1), Typist(q, 60, 800)
        for device in [d["id"] for d in q.cmd("devices")["devices"] if d["virtual"]]:
            q.cmd("attach", device, 1)  # (another mouse is another person)
        assert list(q.cursors()) == [1]
        one, _ = app.new("one", "size=500x300"), app.new("two", "size=300x200")
        q.cmd("place", one, 900, 100)
        go(120, 700)
        over()
        # The switcher.
        me.down("alt")
        me.tap("tab")
        wait_for(lambda: (q.cmd("launcher", 1)["launcher"] or {}).get("kind") == "switcher", "the switcher")
        over()
        me.tap("esc")
        me.up("alt")
        # How loud it is, just where the pointer is.
        go(740, 800)
        wait_for(lambda: q.cmd("volume")["output"], "something to be heard by")
        q.cmd("key", 1, "XF86AudioRaiseVolume")
        over()
        level, = q.cmd("volume")["showing"]
        assert level["x"] < 740 < level["x"] + 292 and level["y"] < 800 < level["y"] + 56, level
        # Choosing what is in a picture: with the pointer. The picture is without it.
        q.cmd("key", 1, "Print")
        go(300, 600)
        over()
        q.cmd("key", 1, "Return")
        name, = wait_for(lambda: glob.glob(f"{q.dir}/Pictures/*.png"), "the picture")
        wait_for(lambda: os.path.getsize(name) > 1000, "all of it")
        assert arrows(Image_open(name).convert("RGB"), rgb(1), 300, 600) == 0
        go(320, 600)
        over()
        # An app that hangs, and is dimmed.
        with stopped(q.windows()[one]["pid"]):
            q.cmd("click", 1, *middle(q.windows()[one]))
            wait_for(lambda: not q.windows()[one]["responding"], "it to be missed")
            go(1100, 260)
            over()
        wait_for(lambda: q.windows()[one]["responding"], "it to be back")
        # The question whether another scale is right, and nobody says that it is: the pointer
        # stays where it was on the glass, and its mouse is somewhere else then.
        q.cmd("sheet", 1, "settings", "screens")
        press(q, "scale-HEADLESS-1", "125%")
        wait_for(lambda: q.outputs()["HEADLESS-1"]["scale"] == 1.25, "the other scale")
        width, height = 1280, 720
        go(80, 576)
        over()
        wait_for(lambda: q.outputs()["HEADLESS-1"]["scale"] == 1, "it to go back", timeout=20)
        width, height = 1600, 900
        assert spot(1) == (100, 720), spot(1)
        drawn()
        q.cmd("launcher", 1, "close")
        go(120, 700)
        over()
        # Its mouse is given to somebody else.
        two = q.new_cursor("two")
        q.cmd("move", two, 700, 500)
        q.cmd("attach", next(d["id"] for d in q.cmd("devices")["devices"] if d["name"] == "mouse"), two)
        drawn(1)
        go(400, 650, two)
        over(two)
        drawn(1)
        # And they are gone.
        q.cmd("cursor-remove", two)
        go(200, 650)
        over()
        q.alive()
    finally:
        q.close()
        pulse.close()
