"""What drawing costs, and that nothing is left behind by what comes and goes ("qooctl stats").
tests/speed.py and tests/growth.py measure the same at length."""
import os
import tempfile
import time

from pulse import Pulse
from support import Session, card, lend, refused, settled, wait_for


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
        before, minute = of_screen(s), time.localtime().tm_min
        time.sleep(1.5)
        after = of_screen(s)
        if minute == time.localtime().tm_min:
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
    made, pictures = s.cmd("stats")["drawn"]["made"], of_screen(s)["pictures"]
    for i in range(200):
        s.cmd("view", 1, "pan", 3 if i < 100 else -3, 1)
    time.sleep(.2)
    told = s.cmd("stats")
    made, pictures = told["drawn"]["made"] - made, told["screens"][0]["pictures"] - pictures
    assert 0 < made <= pictures + 3 < 150, (made, pictures)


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
