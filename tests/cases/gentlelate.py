"""Close replies that arrive just after an exit is cancelled."""

from cases.gentle import FAST, press
from support import Reopening, delayed_scribble, wait_for


def test_gentle_late_close(s):
    """One offer for a tagged launch whose last window closes after Not now."""
    home = Reopening(s)
    with home.session("late", **FAST) as q:
        book = home.launch(q, "notebook")
        q.cmd("close", book)
        wait_for(lambda: book not in q.windows(), "an earlier, deliberate close")

        app = delayed_scribble(home, q, 1, count=0)
        app.new("Draft", "tag=one")
        q.cmd("send", app.new("Notes", "tag=two"), "desktop", 2)
        q.cmd("quit", "restart")
        wait_for(lambda: len(app.heard("close")) == 2, "both close requests")
        app.do("hide", "Draft")
        press(q, "Not now")
        home.offer(q, 0)  # Notes is still open, and the earlier notebook stays closed.
        app.do("hide", "Notes")
        home.offer(q, 1)

        again = delayed_scribble(home, q, 1)
        draft = again.new("DraftAgain", "tag=one")
        notes = again.new("NotesAgain", "tag=two")
        assert q.windows()[draft]["desktop"] == 1 and q.windows()[notes]["desktop"] == 2
        again.do("hide", "DraftAgain")
        again.do("hide", "NotesAgain")
        home.offer(q, 0)  # This new launch received no close request.
