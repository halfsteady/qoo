"""What drawing costs, and that nothing is left behind by what comes and goes ("qooctl stats").
tests/speed.py and tests/growth.py measure the same at length."""
import os
import random
import tempfile
import time

from pulse import Pulse
from support import (
    until_the_clock_rests, Own, Session, Told, card, lend, looks, overview, refused, right_click, settled, shot_pixel, titled,
    wait_for,
)


def of_screen(s, name=None):
    told = s.cmd("stats")
    return next(x for x in told["screens"] if name in (None, x["name"]))


def test_no_picture_when_nothing_changes(s):
    """With windows there, somebody in one, and nothing going on, no picture is drawn. (But for
    the clock's, once a minute.)"""
    for i in range(2):
        s.spawn_window(1, "foot -o cursor.blink=no -w 300x200 -e cat")
    settled(s)
    time.sleep(1)
    for _ in range(3):
        time.sleep(max(0, 1 - time.time() % 60))  # (that of this minute is drawn just after it began)
        minute, before = time.time() // 60, of_screen(s)
        time.sleep(1.5)
        after = of_screen(s)
        if minute == time.time() // 60:
            break
    assert after["pictures"] == before["pictures"], (before, after)
    s.type(1, "a")
    wait_for(lambda: of_screen(s)["pictures"] > after["pictures"], "the letter to be drawn")
    time.sleep(.3)
    now = of_screen(s)
    drawn = now["pictures"] - after["pictures"]
    assert drawn <= 2, f"{drawn} pictures for one letter"
    # (Of the line it is in, and not of the window.)
    assert now["points"] - after["points"] < 300 * 60, (now, after)


def test_the_map_is_drawn_once_for_a_picture(s):
    """An infinite desktop that is pushed about many times before the next picture is due has its
    map drawn for that picture, and not for every step."""
    s.spawn_window(1, "foot -w 300x200 -e cat")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("view", 1, "zoom", .8)
    settled(s)
    time.sleep(.5)
    until_the_clock_rests(3)
    made, pictures = s.cmd("stats")["drawn"]["made"], of_screen(s)["pictures"]
    for i in range(200):
        s.cmd("view", 1, "pan", 3 if i < 100 else -3, 1)
    time.sleep(.2)
    told = s.cmd("stats")
    made, pictures = told["drawn"]["made"] - made, told["screens"][0]["pictures"] - pictures
    assert 0 < made <= pictures + 3 < 150, (made, pictures)


def lean(**env):
    """(The sanitizer keeps 256 MB of what was let go of. That is a lot of memory where there are
    many pictures, one after the other.)"""
    return {**env, "ASAN_OPTIONS": os.environ.get("ASAN_OPTIONS", "") + ":quarantine_size_mb=32"}


def beside(q, n):
    """So many windows, none over another."""
    wins = []
    for i in range(n):
        wins.append(q.spawn_window(1, f"foot -o cursor.blink=no -o resize-delay-ms=0 -T window-{i} "
                                      "-w 320x240 -e cat")["id"])
        q.cmd("place", wins[-1], 60 + i * 400, 300)
    settled(q)
    time.sleep(.5)
    return wins


def test_what_going_to_another_window_costs(s):
    """Somebody who goes to another window changes some thirty things about the frame of each of the
    two. What can be seen of everything there is is worked out again a few times for that, and not
    for each; and of the bar no more is drawn again than the entries of those two."""
    env, looked = looks(QOO_HEADLESS_SIZE="3840x1000")
    q = Session(f"{s.name}-q", env=env)
    try:
        wins, n = beside(q, 6), 30

        def cost(do):
            points, before = of_screen(q)["points"], looked()
            for i in range(n):
                do(i)
                time.sleep(.03)
            time.sleep(.3)
            return (looked() - before) / n, (of_screen(q)["points"] - points) / n
        often, points = cost(lambda i: q.cmd("focus", 1, wins[i % 6]))
        print(f"for a focus change: {often:.1f} times, {points / 1e3:.0f} k points")
        step, _ = cost(lambda i: q.cmd("place", wins[2], 860 + i, 320))
        print(f"for a step: {step:.1f} times")
        c = q.windows()[wins[5]]["content"]
        x, y = c["x"] + c["width"] + 1, c["y"] + c["height"] + 1
        q.cmd("move", 1, x, y)
        q.cmd("button", 1, "left", "down")
        size, _ = cost(lambda i: q.cmd("move", 1, x + 4 * i, y + 3 * i))
        q.cmd("button", 1, "left", "up")
        assert q.windows()[wins[5]]["content"]["width"] > c["width"] + 80, (c, q.windows()[wins[5]])
        print(f"for another size: {size:.1f} times")
        assert often <= 12, often
        assert step <= 1.5, step
        assert size <= 12, size
        assert points < 2 * 372 * 316, points  # (the two windows with their shadows; the bar is 138 k)
    finally:
        q.close()


def test_what_the_shadow_of_a_menu_costs(s):
    """It comes, fades and goes as one thing, and not piece by piece: with a shadow, what can be seen
    of everything is worked out only a few times more for a menu than without."""
    often = {}
    for shadows in ("off", "on"):
        env, looked = looks(QOO_SHADOWS=shadows, QOO_ANIMATIONS="on")
        q = Session(f"{s.name}-q", env=env)
        try:
            at = next((i["x"] + 8, i["y"] + 12) for i in q.cmd("panel")["items"]
                      if (i["kind"], i["id"]) == ("desktop", 2))
            settled(q)
            time.sleep(.5)
            before, pictures = looked(), of_screen(q)["pictures"]
            for _ in range(10):
                right_click(q, 1, *at)
                time.sleep(.3)
                q.cmd("sheet", 1, "close")
                time.sleep(.4)
            often[shadows] = (looked() - before) / 10
            print(f"{shadows}: {often[shadows]:.1f} times, {(of_screen(q)['pictures'] - pictures) / 10:.1f} pictures")
        finally:
            q.close()
    assert often["on"] < 4 * often["off"], often  # (piece by piece it was more than six times as often)


def test_what_a_mouse_carries_goes_along_once_for_a_picture(s):
    """A mouse can say where it is a thousand times a second. The window it carries is put there for
    the next picture, and not each time: where everything is goes by the last of them, also for
    whoever asks before that picture, and where it is let go is where it stays."""
    env, looked = looks()
    monitor = card(DRIVER="virtio_gpu", TOLD="", QOO_ANIMATIONS="off")
    q = Session(f"{s.name}-q", env={**env, **monitor, "LD_PRELOAD": f"{env['LD_PRELOAD']} {monitor['LD_PRELOAD']}"})
    width, height = (q.outputs()["HEADLESS-1"][k] for k in ("width", "height"))

    def mouse(*does):
        """Where it goes, and whether its button is down from then on: all of it at once."""
        with open(q.env["HAND"], "w") as f:
            f.write("".join(f"button 0 {do:d}\n" if isinstance(do, bool) else
                            f"move 0 {(do[0] + .1) / width} {(do[1] + .1) / height}\n" for do in does))
    at = lambda: tuple(round(q.cursors()[1][k]) for k in ("x", "y"))

    def far():
        now = q.windows()[window]["content"]
        return now["x"] - c["x"], now["y"] - c["y"]
    try:
        window = q.spawn_window(1, "foot -o cursor.blink=no -w 300x200 -e cat")["id"]
        q.cmd("place", window, 200, 200)
        c = q.windows()[window]["content"]
        x, y = c["x"] + 120, c["y"] - 12
        mouse((x, y), True, (x + 10, y))
        wait_for(lambda: far() == (10, 0), "the window to be carried")
        time.sleep(.3)
        steps = [(x + 10 + i, y + i // 2) for i in range(1, 241)]
        pictures, before = of_screen(q)["pictures"], looked()
        for i in range(0, 240, 40):
            mouse(*steps[i:i + 40])
            time.sleep(.05)
        wait_for(lambda: at() == steps[-1], "the mouse to be at the end")
        assert far() == (250, 120), far()
        time.sleep(.2)
        often, pictures = looked() - before, of_screen(q)["pictures"] - pictures
        print(f"for 240 steps: {often} times, {pictures} pictures")
        assert pictures > 2 and often < 120, (often, pictures)
        # Let go, and away, before there is a picture of any of it.
        mouse((x + 30, y + 5), False, (x + 90, y + 90))
        wait_for(lambda: at() == (x + 90, y + 90), "the mouse to go on without it")
        assert far() == (30, 5), far()
        # And at the edge it has half of the screen, as it was to have there.
        mouse((x + 30, y + 5), True, (x + 20, y + 5), (0, 400), False, (x + 90, y + 90))
        wait_for(lambda: q.windows()[window]["content"]["height"] > height * .8, "it to be at the side")
        now = q.windows()[window]["content"]
        assert now["x"] < 20 and abs(now["width"] - width / 2) < 20, now
    finally:
        q.close()


def test_the_bar_after_going_to_another_window(s):
    """What is drawn again of a bar for that comes to what all of it would, drawn anew: with several
    people, windows that are put away, more of them than have an entry, and on screens of their own,
    one as narrow as a phone and one with a higher bar, for fingers. (qoo draws both, with
    QOO_CHECK_PICTURES, and gives up if they are not the same.)"""
    chance = random.Random(4)
    for scale in (1, 1.25, 1.5, 2):
        q = Session(f"{s.name}-q", env=lean(QOO_HEADLESS_SIZE=f"{int(1200 * scale)}x{int(700 * scale)}",
                                            QOO_CHECK_PICTURES="1"))
        try:
            q.cmd("output", "HEADLESS-1", "scale", str(scale))
            people = [1, q.new_cursor("Bea"), q.new_cursor("Mo"),
                      Own(q, "Alex", f"1100x640@{round(scale)}").cursor, Own(q, "Robin", "390x750@2").cursor,
                      Own(q, "Kim", "1100x700@2", touch=True).cursor]
            wins = []
            for many in (4, 14):
                while len(wins) < many:
                    wins.append(q.spawn_window(1, f"foot -T window-{len(wins)} -w 200x120 -e cat")["id"])
                q.cmd("minimize", wins[1])
                for i in range(25):
                    q.cmd("focus", chance.choice(people), chance.choice(wins[:1] + wins[2:]))
                    if i % 8 == 0:
                        q.cmd("move", chance.choice(people), chance.randrange(1200), 10)
                    time.sleep(.01)
                settled(q)
            if scale == 1:  # (who goes to another monitor is no longer on the desktop of this one)
                q.cmd("output-add", "800x600")
                for x in (1600, 300, 1600):
                    q.cmd("move", 1, x, 300)
                    for window in (wins[0], wins[2]):
                        q.cmd("focus", 1, window)
                        time.sleep(.05)
            assert q.cmd("stats")["ok"]
        finally:
            q.close()
    # The button for all desktops is lit as long as they are to be seen.
    q = Session(f"{s.name}-q", env=lean(QOO_HEADLESS_SIZE="1200x700", QOO_CHECK_PICTURES="1"))
    try:
        bea = q.new_cursor("Bea")
        wins = [q.spawn_window(1, "foot -w 200x120 -e cat")["id"] for _ in range(3)]
        q.cmd("move", bea, 600, 500)
        q.cmd("focus", bea, wins[1])
        overview(q, 1, "on")
        settled(q)
        time.sleep(.3)
        q.cmd("focus", bea, wins[0])
        time.sleep(.2)
        assert overview(q)["open"]
    finally:
        q.close()


def test_a_screen_that_cannot_keep_up(s):
    """qoo knows when its pictures come too late for something to move across a screen."""
    q = Session(f"{s.name}-card", env=card(DRIVER="virtio_gpu", TOLD="", QOO_ANIMATIONS="on"))
    try:
        window = q.spawn_window(1, "foot -w 300x200 -e cat")["id"]
        for x in range(100, 200, 10):
            q.cmd("place", window, x, 200)
            time.sleep(.02)
        assert not of_screen(q)["slow"], of_screen(q)
        open(q.env["SLOW"], "w").close()

        def go():
            q.cmd("place", window, 200 + int(time.monotonic() * 100) % 100, 200)
            return of_screen(q)["slow"]
        wait_for(go, "it to be seen that the screen is slow")
    finally:
        q.close()


def test_a_lent_cursor_hears_no_stats(s):
    share, agent = lend(s, "curious")
    assert refused(agent.cmd("stats")), agent.cmd("stats")


def test_nothing_is_left_behind(s):
    """What comes and goes takes all of itself along: windows, menus, people, agents, desktops,
    screens. (tests/growth.py does each of them hundreds of times, and all the others.)"""
    import growth
    with tempfile.TemporaryDirectory(prefix="qoo-sound-") as folder:
        sound = Pulse(folder)
        q = Session(f"{s.name}-q", env={"QOO_HEADLESS_SIZE": "1024x640", "QOO_LOCK_PASSWORD": "pw",
                                        "QOO_TEST_LOCAL_INPUT": "1", **sound.env}, config="fullscreen = window\n")
        try:
            q.cmd("move", 1, 300, 300)
            for task in growth.activities(q, sound):
                if task.__name__ in ("windows", "own", "guests", "agents", "menus", "notifications", "dialogs",
                                     "pointers", "mice", "desktops", "screens", "sheets", "people"):
                    a, b, bad, _ = growth.left_behind(q, task, 4, 4)
                    if bad:  # (what has gone for good is let go of 5 s later)
                        time.sleep(5.3)
                        b = growth.now(q)
                        bad = [k for k in growth.SAME if a[k] < b[k]]
                    assert not bad, (task.__name__, bad, a, b)
        finally:
            q.close()
            sound.close()


def test_drawn_by_several_cores(s):
    """A picture drawn in strips by several cores is, point for point, what wlroots' own painter
    makes of it: windows, see-through things, live copies, larger and smaller, at any scale, and on
    a screen that is turned."""
    import scenes
    from PIL import ImageChops
    for size, scale, turned, names in (
            ("1920x1200", 1.5, "normal", ("people", "infinite_small", "infinite_large", "notices")),
            ("2560x1600", 2, "normal", ("overview", "infinite_whole", "menu")),
            ("1600x1000", 1, "90", ("overview",)), ("1600x1000", 1.25, "flipped-270", ("infinite_small",))):
        for name in names:
            made = []
            for env in ({"QOO_PAINT": "wlroots"}, {"QOO_CORES": "4"}, {"QOO_CORES": "1"}):
                q = Session(f"{s.name}-q", env={"QOO_HEADLESS_SIZE": size, "QOO_ANIMATIONS": "off", **env},
                            config="fullscreen = window\n")
                try:
                    q.cmd("output", "HEADLESS-1", "scale", str(scale), "transform", turned)
                    box = q.outputs()["HEADLESS-1"]
                    scenes.scenes(q, box["width"], box["height"])[name]()
                    made.append(scenes.quiet(q, scale))
                finally:
                    q.close()
            for other in made[1:]:
                assert not ImageChops.difference(made[0], other).getbbox(), (size, turned, name)


def test_the_last_background_is_not_kept(s):
    """A screen that changes its size gets another background, as large as all of it, and the one
    it had goes. (The window of a virtual machine is one that is often pulled larger and smaller.)"""
    out = "HEADLESS-1"
    held = lambda: s.cmd("stats")["drawn"]["bytes"]
    s.cmd("overview", 1, "on")
    settled(s)
    s.cmd("overview", 1, "off")
    settled(s)
    before = held()
    for how in (("mode", "1500x850"), ("scale", "2"), ("mode", "1400x800"), ("scale", "1"), ("mode", "1600x900")):
        s.cmd("output", out, *how)
        s.cmd("shot", "screen", out)
    s.cmd("overview", 1, "on")
    settled(s)
    s.cmd("overview", 1, "off")
    settled(s)
    wait_for(lambda: held() < before + 1600 * 900 * 4 / 2, f"the others to go: {held()} and {before}")


def test_refused_pictures_are_counted(s):
    """How often a monitor would not have a picture, how long it was until it had the next, and how
    soon after the one before it was asked."""
    from cases.lock import refusing_monitor
    busy, _, env = refusing_monitor(s.dir)
    q = Session(f"{s.name}-q", env=env)
    try:
        window = q.spawn_window(1, "foot -o cursor.blink=no -w 300x200 -e cat")["id"]
        settled(q)
        first = of_screen(q)
        assert first["refused"]["n"] == first["refused"]["taken"] == 0, first
        for i in range(2):
            open(busy, "w").close()
            q.cmd("place", window, 100 + i * 50, 100)
            wait_for(lambda: of_screen(q)["refused"]["n"] >= 3 * (i + 1), "it to refuse some")
            time.sleep(0.05)
            os.unlink(busy)
            wait_for(lambda: of_screen(q)["refused"]["taken"] == i + 1, "it to have the next")
            settled(q)
        last = of_screen(q)
        told = last["refused"]
        assert 0 < told["least_ms"] <= told["most_ms"] < 2000, told
        assert abs(told["least_ms"] + told["most_ms"] - told["ms"]) < 0.01, told
        assert sum(told["up_to_ms"].values()) == 2 and not told["up_to_ms"]["2.5"], told
        asked = last["after_flip"]
        assert sum(asked["refused"].values()) == told["n"], last
        assert 0 < sum(asked["taken"].values()) <= last["pictures"], last
    finally:
        q.close()


def test_without_a_graphics_card(s):
    """Told to draw with a graphics card where there is none, qoo draws with the processor, and
    does not leave the screen dark."""
    q = Session(f"{s.name}-q", env={"QOO_HEADLESS_SIZE": "800x600", "WLR_RENDERER": "gles2",
                                    "WLR_RENDER_DRM_DEVICE": "/dev/null"})
    try:
        shot = q.cmd("shot", "screen", "HEADLESS-1")
        assert shot_pixel(shot, 400, 300) != (0, 0, 0)
        assert "gles2 does not work here" in open(q.log.name).read()
        assert q.cmd("stats")["drawn_by"] == "processor"
    finally:
        q.close()


def test_a_window_whose_memory_goes(s):
    """A program that takes the memory of its picture away before it is drawn does not take qoo
    along, whichever core was drawing it."""
    q = Session(f"{s.name}-q", env={"QOO_HEADLESS_SIZE": "1600x900", "QOO_CORES": "4"})
    try:
        app = Told(q, 1)
        app.new("large", "size=1400x700")
        c = titled(q, "large")["content"]
        spot = c["x"] + 700, c["y"] + 600
        color = lambda: shot_pixel(q.cmd("shot", "screen", "HEADLESS-1"), *spot)
        whole = color()
        assert whole != (0, 0, 0), whole
        for _ in range(5):
            app.do("torn", "large")
            assert color() == (0, 0, 0), color()
        app.do("plain", "large")
        assert color() == whole, color()
    finally:
        q.close()
