"""What a monitor is given. (tests/card.c is the card.)"""
import time

from support import wait_for, Session, read, card


def shown(q):
    """What the monitor has shown so far: (is it the same picture as before?, what is new)."""
    lines = [line.split() for line in read(q.env["TOLD"]).splitlines()]
    return [(line[0] == "again", *map(int, line[1].split("x"))) for line in lines
            if line[0] in ("again", "other")]


def after(q, do, what="the monitor to show it"):
    before = len(shown(q))
    do()
    return wait_for(lambda: shown(q)[before:], what)


def test_only_what_is_new_goes_to_the_card(s):
    """The card is given what is new in a picture, and has all of it then. (qoo looks itself
    each time, with QOO_CHECK_PICTURES, and gives up if it is not so.) The host of a virtual
    machine is told what is new only while it has one and the same picture to look at."""
    for name, env in (("card", {"DRIVER": "other"}), ("host", {"DRIVER": "virtio_gpu"}),
                      ("blobs", {"DRIVER": "virtio_gpu", "BLOBS": "1"})):
        q = Session(f"{s.name}-{name}", env=card(
            QOO_CHECK_PICTURES="1", QOO_ANIMATIONS="on", **env))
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
