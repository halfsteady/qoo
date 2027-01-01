"""Give each app a chance to finish before ending the session."""
import contextlib
import os
import time

from support import (
    Desk, Own, Reopening, Session, Told, click_row, delayed_scribble, frame_of, level, put,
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
    app.do("modal", "Save")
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


def test_gentle_late_dialog(s):
    """A late question is raised once. The owner can still move away from it."""
    app = Told(s, 1)
    app.new("Letter")
    s.cmd("desktop", 1, 2)
    s.cmd("quit", "restart")
    note(s)
    dialog = app.new("Save", "Letter")
    wait_for(lambda: s.cursors()[1]["focus"] == dialog, "the late question")
    s.cmd("desktop", 1, 2)
    wait_for(lambda: any(b["label"] == "Show" for b in note(s)["buttons"]), "the question out of view")
    assert s.cursors()[1]["desktop"] == 2
    assert app.said().count("close Letter") == 1 and "close Save" not in app.said()


test_gentle_late_dialog.env = FAST


def test_gentle_visit(s):
    """The admin using Show can still stop the restart on the monitor in a Home."""
    alex = Own(s, "Alex", home=True)
    app = Told(s, alex.cursor, "org.example.Ink")
    app.new("Letter")
    s.cmd("quit", "restart")
    assert "Alex: Ink" in note(s)["title"], note(s)
    press(s, "Show")
    desk = Desk(s)
    inside = wait_for(desk.visit, "the visit")
    buttons = note(s, inside["id"])["buttons"]
    button = next(b for b in buttons if b["label"] == "Not now")
    s.cmd("click", 1, button["x"] + 20, button["y"] + 12)
    assert status(s)["reason"] == "not now"


test_gentle_visit.env = FAST


def test_gentle_override(s):
    """A fifth window invalidates confirmation even though it doesn't fit on the note."""
    app = Told(s, 1)
    for i in range(4):
        app.new(f"Letter{i}")
    s.cmd("quit", "restart")
    press(s, "Restart anyway…")
    app.new("More")
    wait_for(lambda: "5 windows" in note(s)["title"], "the extra window")
    assert "close More" not in app.said()
    press(s, "Restart anyway…")
    level(s, s.new_cursor("Kim"), "admin", "on")
    level(s, 1, "admin", "off")
    wait_for(lambda: not s.cursors()[1].get("exit_note") or
             "Restart anyway" not in str(s.cursors()[1]["exit_note"]), "permission change")
    assert status(s)["state"] == "waiting"
    s.alive()


test_gentle_override.env = FAST


def test_gentle_hung(s):
    """A hung program is not killed. After cancellation it can recover."""
    app = Told(s, 1)
    win = app.new("Letter")
    app.do("pings", "off")
    s.cmd("quit", "restart")
    wait_for(lambda: not s.windows()[win]["responding"], "the unanswered ping")
    press(s, "Not now")
    app.do("pings", "on")
    wait_for(lambda: s.windows()[win]["responding"], "the late pong")
    assert app.said().count("close Letter") == 1


test_gentle_hung.env = FAST


def test_gentle_absent(s):
    """An absent person's question is theirs. Either they return or the admin decides."""
    kim = Own(s, "Kim", "390x844", home=True, touch=True)
    app = Told(s, kim.cursor, "org.example.Ink")
    win = app.new("Letter")
    s.cmd("audience", kim.id, "end")
    wait_for(lambda: kim.cursor not in s.cursors(), "Kim to leave")
    s.cmd("quit", "restart")
    card = note(s)
    assert card["title"] == "Kim’s window is open, and Kim isn’t here.", card
    assert [b["label"] for b in card["buttons"]] == ["Not now", "Restart anyway…"], card
    assert card["lines"][1] == "Qoo restarts after that.", card
    assert win in s.windows()
    kim = Own(s, "Kim", "390x844", home=True, touch=True)
    wait_for(lambda: "Kim: Ink" in note(s)["title"], "Kim to be back")
    assert [b["label"] for b in note(s, kim.cursor)["buttons"]] == ["Show"]
    press(s, "Not now")


test_gentle_absent.env = FAST


def test_gentle_lines(s):
    """The action stays visible. Labels are equally spaced with or without a Show button."""
    app = Told(s, 1, "org.example.Ink")
    app.new("First")
    s.cmd("quit")
    card = note(s)
    assert card["lines"][1] == "Qoo quits after that. It may be asking something.", card
    app.new("Second")
    app.new("Third")
    wait_for(lambda: "3 windows" in note(s)["title"], "the updated count")
    card = note(s)
    assert card["lines"][1] == "Qoo quits after that.", card
    assert card["lines"][2:] == ["Ink"] * 3
    # With all three out of sight each needs Show, but the rows must not get taller.
    s.cmd("desktop", 1, 2)
    wait_for(lambda: sum(b["label"] == "Show" for b in note(s)["buttons"]) == 3, "all three buttons")
    assert note(s)["height"] == card["height"]


test_gentle_lines.env = FAST
