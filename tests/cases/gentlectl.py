"""qooctl reports the outcome of a quit, even when an app takes its time."""
import contextlib
import json
import os
import subprocess
import sys

from support import ROOT, Own, Told, lend, level, wait_for


@contextlib.contextmanager
def quitting(s, *words):
    argv = [sys.executable, os.path.join(ROOT, "tools", "qooctl"), "quit", *words]
    with subprocess.Popen(argv, env=s.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()


def result(proc, code=0):
    out, err = proc.communicate(timeout=5)
    assert proc.returncode == code and not err, (proc.args, proc.returncode, out, err)
    reply = json.loads(out)
    assert reply["ok"] == (code == 0), reply
    return reply


def status(s):
    with quitting(s, "status") as proc:
        return result(proc)["quit"]


def test_qooctl_waits_for_windows(s):
    """The script waits for our app. The agent's app gets a chance but cannot prevent restart."""
    share, agent = lend(s, "helper")
    other = Told(s, share["cursor"], agent=agent)
    other.new("job")
    app = Told(s, 1, "org.example.Drafts")
    app.new("letter")
    with quitting(s, "restart") as proc:
        wait_for(lambda: "close job" in other.said() and "close letter" in app.said(), "both close requests")
        wait_for(lambda: s.cmd("quit", "status")["quit"]["windows"] == ["Drafts"], "just our app")
        check = status(s)
        assert check["state"] == "waiting" and check["windows"] == ["Drafts"], check
        assert s.cmd("quit", "restart")["quit"]["state"] == "waiting"
        assert proc.poll() is None
        app.do("hide", "letter")
        result(proc)
    assert s.proc.wait(timeout=5) == 85
    assert app.said().count("close letter") == other.said().count("close job") == 1


test_qooctl_waits_for_windows.env = {"QOO_CAN_RESTART": "1", "QOO_EXIT_GRACE_MS": "150"}


def test_qooctl_cancelled(s):
    """A timeout names the apps the caller can see, without any document titles."""
    Told(s, 1, "org.example.Drafts").new("letter")
    Told(s, 1, "org.example.Graphs").new("budget")
    alex = Own(s, "Alex", home=True)
    Told(s, alex.cursor, "org.example.Secret").new("private")
    level(s, s.new_cursor("Pat"), "admin", "off")
    with quitting(s) as proc:
        reply = result(proc, 1)
    stopped = reply["quit"]
    assert stopped["state"] == "cancelled" and stopped["reason"] == "timeout", stopped
    assert sorted(stopped["windows"]) == ["Drafts", "Graphs", "another person"], stopped
    assert status(s) == stopped
    s.alive()


test_qooctl_cancelled.env = {"QOO_EXIT_GRACE_MS": "100", "QOO_EXIT_TIMEOUT_MS": "700"}


def test_qooctl_quit_now(s):
    """An immediate quit can end a pending restart. Both callers see success."""
    app = Told(s, 1)
    app.new("busy")
    with quitting(s, "restart") as pending:
        wait_for(lambda: "close busy" in app.said(), "the app to be asked")
        assert status(s)["state"] == "waiting" and pending.poll() is None
        with quitting(s, "now") as now:
            result(now)
        result(pending)
    assert s.proc.wait(timeout=5) == 0
    assert app.said().count("close busy") == 1


test_qooctl_quit_now.env = {"QOO_CAN_RESTART": "1"}


def test_qooctl_nothing_open(s):
    """A refused restart fails immediately. A normal quit with nothing open succeeds."""
    with quitting(s, "restart") as restart:
        result(restart, 1)
    assert status(s)["state"] == "idle"
    with quitting(s) as proc:
        result(proc)
    assert s.proc.wait(timeout=5) == 0
