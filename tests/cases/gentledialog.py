"""Close requests for local windows with tools or on the desktop."""

from cases.gentle import FAST, note, press, status
from support import Told, wait_for


def test_gentle_nonmodal(s):
    """An open Find panel goes with its document and does not prevent a close."""
    app = Told(s, 1, "org.example.Ink")
    app.new("Letter")
    app.new("Find", "Letter")
    s.cmd("quit", "restart")
    wait_for(lambda: app.heard("close"), "the document to be asked to close")
    assert app.heard("close") == ["close Letter"]
    assert status(s)["windows"] == ["Ink"]
    assert note(s)["title"] == "Waiting for Ink to close"
    app.do("drop", "Find")
    app.do("drop", "Letter")
    assert s.proc.wait(timeout=3) == 85


test_gentle_nonmodal.env = FAST


def test_gentle_widget(s):
    """A window placed by hand can decline the close and keep its place."""
    app = Told(s, 1, "org.example.Ink")
    w = app.new("Letter")
    s.cmd("widget", w, "on")
    terminal = Told(s, 1, "foot")
    s.cmd("widget", terminal.new("Log"), "on")
    before = s.windows()[w]
    s.cmd("quit", "restart")
    wait_for(lambda: app.heard("close"), "the widget to be asked to close")
    assert app.heard("close") == ["close Letter"]
    assert status(s)["windows"] == ["Ink"]
    press(s, "Not now")
    assert not terminal.heard("close")
    after = s.windows()[w]
    assert after["widget"] and (after["x"], after["y"]) == (before["x"], before["y"])
    s.cmd("quit", "restart")
    wait_for(lambda: len(app.heard("close")) == 2, "the second attempt")
    app.do("drop", "Letter")
    assert s.proc.wait(timeout=3) == 85
    assert terminal.heard("close") == ["close Log"]


test_gentle_widget.env = FAST
