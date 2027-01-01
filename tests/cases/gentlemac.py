"""Graceful exit with a simulated Mac viewer in a headless session."""

from support import Told, wait_for


def test_quit_leaves_mac_windows_open(s):
    """Only the viewer forwards a close to another computer, even with identical names."""
    app_id = "com.apple.TextEdit"
    viewer = Told(s, 1, app_id, hands=True)
    window = viewer.new("Document")
    s.cmd("focus", 1, window)
    wait_for(lambda: viewer.heard("hands"), "the viewer to receive qoo-hands events")
    local = Told(s, 1, app_id)
    local.do("new", "Document")
    wait_for(lambda: len(s.windows()) == 2, "both windows")
    assert all(w["title"] == "Document" and w["app_id"] == app_id for w in s.windows().values())

    status = s.cmd("quit")["quit"]
    assert status["state"] == "waiting" and len(status["windows"]) == 1, status
    wait_for(lambda: local.heard("close"), "the local app to be asked to close")
    assert local.heard("close") == ["close Document"]
    assert window in s.windows() and "gone" not in viewer.said()
    local.do("drop", "Document")

    # The viewer keeps its window mapped until qoo disconnects it.
    assert s.proc.wait(timeout=5) == 0
    wait_for(lambda: "gone" in viewer.said(), "the viewer to notice the disconnect")
    assert not viewer.heard("close"), viewer.said()
