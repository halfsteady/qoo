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


def note(q, cursor=1):
    return wait_for(lambda: q.cursors()[cursor].get("exit_note"), "the note about closing")


def press(q, label, cursor=1):
    buttons = note(q, cursor)["buttons"]
    b = next((b for b in buttons if b["label"] == label), None)
    assert b, buttons
    q.cmd("click", cursor, b["x"] + b["width"] // 2, b["y"] + b["height"] // 2)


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


def test_gentle_not_now(s):
    """Offer what actually closed, once, and only if reopening is enabled."""
    home = Reopening(s)
    for mode in ("off", "ask"):
        with home.session(mode, **FAST) as q:
            q.cmd("set", "reopen", mode)
            book = home.launch(q, "notebook")
            q.cmd("send", book, "desktop", 2)
            app = delayed_scribble(home, q, 1, count=0)
            letter = app.new("Draft")
            q.cmd("key", 1, "alt+shift+e")
            click_row(q, "restart")
            wait_for(lambda: book not in q.windows(), "the notebook to go")
            press(q, "Not now")
            assert status(q)["reason"] == "not now"
            assert set(q.windows()) == {letter}
            if mode == "off":
                home.offer(q, 0)
            else:
                home.offer(q, 1)
                home.back(q)
                assert titled(q, "NOTEBOOK_MARKER")["desktop"] == 2
                home.offer(q, 0)
                assert len(q.windows()) == 2


def test_gentle_question(s):
    """Leave an existing question open and show it to the person who asked."""
    app = Told(s, 1, "org.example.Ink")
    w = app.new("Letter")
    dialog = app.new("Save", "Letter")
    s.cmd("desktop", 1, 2)
    s.cmd("quit", "restart")
    wait_for(lambda: s.cursors()[1]["focus"] == dialog, "the question to come forward")
    assert not app.heard("close")
    assert note(s)["title"] == "Waiting for Ink to close"
    s.cmd("desktop", 1, 2)
    wait_for(lambda: any(b["label"] == "Show" for b in note(s)["buttons"]), "Show")
    press(s, "Show")
    wait_for(lambda: s.cursors()[1]["focus"] == dialog, "the question again")
    app.do("drop", "Save")
    assert w in s.windows()
    press(s, "Restart anyway…")
    press(s, "Restart anyway")
    assert status(s)["state"] == "waiting"
    time.sleep(0.6)
    press(s, "Restart anyway")
    assert s.proc.wait(timeout=5) == 85


test_gentle_question.env = FAST


def test_gentle_private(s):
    """Another person gets only Show. Locking cancels even a pending confirmation."""
    alex = Own(s, "Alex", "390x844", home=True, touch=True)
    level(s, alex.cursor, "admin", "off")
    level(s, s.new_cursor("Kim"), "admin", "off")
    app = Told(s, alex.cursor, "org.example.Private")
    app.new("Letter")
    s.cmd("quit", "restart")
    alex.see()
    card = note(s, alex.cursor)
    assert card["width"] == 390 and card["title"] == "Qoo is about to restart.", card
    assert [(b["label"], b["height"]) for b in card["buttons"]] == [("Show", 44)], card
    assert "another person" in note(s)["title"] and status(s)["windows"] == ["another person"]
    press(s, "Restart anyway…")
    s.cmd("lock")
    assert status(s)["reason"] == "locked"
    assert not s.cursors()[1].get("exit_note")
    s.alive()


test_gentle_private.env = {**FAST, "QOO_LOCK_PASSWORD": "test"}
