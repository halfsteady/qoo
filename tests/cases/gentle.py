"""Give each app a chance to finish before ending the session."""
import contextlib
import os
import time

from support import (
    Own, Reopening, Session, Told, click_row, delayed_scribble, frame_of, level, put,
    read, settled, titled, wait_for,
)


FAST = {"QOO_EXIT_GRACE_MS": "80", "QOO_CAN_RESTART": "1"}


def status(q):
    return q.cmd("quit", "status")["quit"]


def test_gentle_two_restarts(s):
    """A process that keeps running after its last window closes never holds up a restart."""
    home = Reopening(s)
    env = {**home.env, **FAST}
    for i in range(3):
        with contextlib.closing(Session(f"{s.name}-{i}", env=env)) as q:
            app = delayed_scribble(home, q, 1, count=int(i > 0))
            w = app.new("SSD-Letter")
            if i == 0:
                put(q, w, 270, 240)
                q.cmd("send", w, "desktop", 2)
                settled(q)
                before = frame_of(q.windows()[w])
                owner = q.windows()[w]["opened_by"]
            if i > 0:
                settled(q)
                win = q.windows()[w]
                assert win["desktop"] == 2 and win["opened_by"] == owner, win
                assert frame_of(win) == before and len(q.windows()) == 1, win
            if i == 2:
                home.offer(q, 0)
                break
            assert q.cmd("quit", "restart")["quit"]["state"] == "waiting"
            wait_for(lambda: app.heard("close"), "one request")
            assert "scribble" in read(home.state)
            app.do("hide", "SSD-Letter")
            assert q.proc.wait(timeout=3) == 85
            assert app.said().count("close SSD-Letter") == 1


def test_gentle_snapshot(s):
    """Even the 4-second save tick and shutdown must leave the pre-close layout intact."""
    home = Reopening(s)
    with contextlib.closing(Session(s.name + "-before", env={**home.env, **FAST})) as q:
        book = home.launch(q, "notebook")
        q.cmd("send", book, "desktop", 2)
        app = delayed_scribble(home, q, 1, count=0)
        app.new("Long")
        q.cmd("quit", "restart")
        saved = read(home.state)
        assert "notebook" in saved and "scribble" in saved, saved
        wait_for(lambda: book not in q.windows(), "the notes to close")
        q.cmd("desktop", 1, 2)
        time.sleep(4.2)
        assert read(home.state) == saved
        app.do("hide", "Long")
        assert q.proc.wait(timeout=3) == 85
        assert read(home.state) == saved


def test_gentle_timeout(s):
    """Activity in the window extends the wait. Moving the pointer doesn't."""
    app = Told(s, 1, "org.example.Ink")
    w = app.new("Letter")
    s.cmd("quit", "restart")
    time.sleep(0.7)
    s.cmd("key", 1, "x")
    time.sleep(0.7)
    assert status(s)["state"] == "waiting"
    s.click_window(1, w)
    time.sleep(0.7)
    assert status(s)["state"] == "waiting"
    s.cmd("quit", "restart")
    for i in range(7):
        s.cmd("move", 1, 100 + i, 120)
        time.sleep(0.08)
    wait_for(lambda: status(s)["state"] == "cancelled", "no renewal from motion", timeout=0.3)
    assert status(s) == {"state": "cancelled", "reason": "timeout", "windows": ["Ink"]}, status(s)
    assert app.heard("close") == ["close Letter"]
    app.new("Other")
    assert status(s)["windows"] == ["Ink"]


test_gentle_timeout.env = {**FAST, "QOO_EXIT_TIMEOUT_MS": "1100"}


def test_gentle_failed_snapshot(s):
    """If the file cannot be replaced, nobody has been told to close yet."""
    home = Reopening(s)
    with home.session("failure", **FAST) as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("Letter")
        os.mkdir(home.state + ".new")
        assert not q.q.cmd("quit", "restart")["ok"]
        assert status(q)["state"] == "cancelled" and not app.heard("close")
        os.rmdir(home.state + ".new")
        assert q.cmd("quit", "restart")["quit"]["state"] == "waiting"
        wait_for(lambda: app.heard("close"), "the retry")
        assert app.heard("close") == ["close Letter"]
