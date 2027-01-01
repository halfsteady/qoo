"""Tell the requester what closed and let them choose after a failed save."""
import contextlib
import os
import time

from cases.gentle import FAST, note, press, status
from support import Reopening, Session, Told, click_row, delayed_scribble, wait_for


def notices(q):
    return [n["body"] for n in q.notifications() if n["summary"] == "Qoo was not restarted"]


def test_gentle_closed_notice(s):
    """Only the apps that actually closed count. Offer them when reopening is on."""
    home = Reopening(s)
    for mode in ("off", "ask"):
        with home.session("notice-" + mode, **FAST) as q:
            q.cmd("set", "reopen", mode)
            home.launch(q, "notebook")
            home.launch(q, "colours")
            app = Told(q, 1, "org.example.Ink")
            w = app.new("Letter")
            q.cmd("key", 1, "alt+shift+e")
            click_row(q, "restart")
            wait_for(lambda: set(q.windows()) == {w}, "both apps to close")
            press(q, "Not now")
            body = "2 apps were closed." + (" Reopen them from Apps." if mode == "ask" else "")
            assert notices(q) == [body], q.notifications()
            home.offer(q, 2 if mode == "ask" else 0)


def test_gentle_wait_notice(s):
    """No noise for a deliberate cancellation with nothing lost. Explain a timeout."""
    app = Told(s, 1, "org.example.Ink")
    app.new("private-title")
    s.cmd("quit", "restart")
    press(s, "Not now")
    assert status(s)["reason"] == "not now" and not notices(s)
    s.cmd("quit", "restart")
    wait_for(lambda: status(s)["state"] == "cancelled", "timeout")
    assert notices(s) == ["Ink was still open."], s.notifications()


test_gentle_wait_notice.env = {**FAST, "QOO_EXIT_TIMEOUT_MS": "750"}


def test_gentle_save_choice(s):
    """A menu restart can proceed without remembering places. It must still ask apps once."""
    home = Reopening(s)
    with contextlib.closing(Session(s.name + "-menu", env={**home.env, **FAST})) as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("Letter")
        os.mkdir(home.state + ".new")
        for choice in ("Not now", "Restart anyway…"):
            q.cmd("key", 1, "alt+shift+e")
            click_row(q, "restart")
            wait_for(lambda: q.cursors()[1].get("exit_note"), "a choice after the failed save", timeout=2)
            assert note(q)["title"] == "Could not save the session"
            assert "places won’t be remembered" in str(note(q)["lines"])
            assert not app.heard("close")
            press(q, choice)
        time.sleep(0.6)
        press(q, "Restart anyway")
        wait_for(lambda: app.heard("close"), "the ordinary close")
        assert app.heard("close") == ["close Letter"]
        assert note(q)["title"].startswith("Waiting for")
        app.do("hide", "Letter")
        assert q.proc.wait(timeout=3) == 85
