"""A store left alone at startup must not prevent a graceful exit."""
import contextlib
import fcntl
import os

from cases.gentle import FAST, status
from support import Own, Reopening, Session, Told, click_row, delayed_scribble, read, wait_for


def test_gentle_temporary_homes(s):
    """Restart from the menu saves shared windows and leaves an unreadable Home alone."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"] + ".homes"
    with open(path, "w") as f:
        f.write("qoo-homes 2\n")
    os.chmod(path, 0o600)
    with contextlib.closing(Session(s.name + "-restart", env={**home.env, **FAST})) as q:
        assert any(n["summary"] == "Homes could not be read" for n in q.notifications())
        alex = Own(q, "Alex", home=True)
        home.launch(q, "notebook", alex.cursor)
        app = delayed_scribble(home, q, 1, count=0)
        app.new("Letter")
        q.cmd("key", 1, "alt+shift+e")
        click_row(q, "restart")
        assert status(q)["state"] == "waiting", status(q)
        wait_for(lambda: app.heard("close"), "the restart to ask the app to close")
        app.do("hide", "Letter")
        assert q.proc.wait(timeout=5) == 85
    assert read(path) == "qoo-homes 2\n"
    assert "scribble" in read(home.state) and "notebook" not in read(home.state)


def test_gentle_reopen_locked(s):
    """The session without the lock can still quit from the menu."""
    home = Reopening(s)
    with open(home.state + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with contextlib.closing(Session(s.name + "-quit", env={**home.env, **FAST})) as q:
            app = delayed_scribble(home, q, 1, count=0)
            app.new("Letter")
            q.cmd("key", 1, "alt+shift+e")
            click_row(q, "quit")
            assert status(q)["state"] == "waiting", status(q)
            wait_for(lambda: app.heard("close"), "the quit request")
            app.do("hide", "Letter")
            assert q.proc.wait(timeout=5) == 0
        assert not os.path.exists(home.state)


def test_gentle_failed_homes(s):
    """Even without the reopen lock, a failed Home write must be retried before closing."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"] + ".homes"
    with open(home.state + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with home.session("failure", **FAST) as q:
            alex = Own(q, "Alex", home=True)
            app = Told(q, 1)
            app.new("Letter")
            os.rename(path, path + ".old")
            os.mkdir(path)
            q.cmd("desktop-name", f"home:{alex.who}", 1, text="Study")
            assert not q.q.cmd("quit")["ok"]
            assert status(q)["state"] == "cancelled" and not app.heard("close")
            os.rmdir(path)
            os.rename(path + ".old", path)
            assert q.cmd("quit")["quit"]["state"] == "waiting"
            assert "Study" in read(path)
            wait_for(lambda: app.heard("close"), "the retry")
            assert app.heard("close") == ["close Letter"]
