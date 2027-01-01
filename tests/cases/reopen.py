"""What comes back after restarting qoo."""
import contextlib
import json
import os
import signal
import time

from support import (
    wait_for, Session, read, panel_item, sheet, sheet_row, person, pick, reset, row_in_view, click_row,
    qooers, desktop_names, frame_of, panel_windows, arrange_and_carry, drawing_and_palette, desktops_of,
    shot_image, Reopening, one_replacement, delayed_scribble, put, Guest, settled, infinite, look, place,
    lend, screen_name, Told, titled, refused, level, mine_rows, shared_start, Own, view_of, watched,
)


def test_reopen_after_arranging(s):
    """Notes put away, a drawing and its palette on a second, infinite desktop.
    Going back and forth and restarting both preserve the arrangement."""
    home = Reopening(s)
    env = {**home.env, "QOO_CAN_RESTART": "1"}
    with contextlib.closing(Session(s.name + "-before", env=env)) as q:
        q.cmd("move", 1, 500, 400)
        notes = home.launch(q, "notebook")
        put(q, notes, 230, 180)
        notes_frame = frame_of(q.windows()[notes])
        arrange_and_carry(q, notes)
        q.cmd("key", 1, "alt+m")
        assert q.windows()[notes]["minimized"] and not q.cursors()[1]["focus"]

        view, frames = drawing_and_palette(q, home)
        q.cmd("key", 1, "alt+shift+e")
        click_row(q, "restart")
        assert q.proc.wait(timeout=5) == 85

    with home.session("after") as q:
        assert desktop_names(q)[1] == "Sketches" and infinite(q, 2) == view
        home.offer(q, 3)
        home.back(q)
        notes, sketch, palette = [titled(q, title + "_MARKER")["id"]
                                  for title in ("NOTEBOOK", "SCRIBBLE", "COLOURS")]
        assert q.windows()[notes]["minimized"] and q.windows()[notes]["desktop"] == 1
        q.cmd("desktop", 1, 2)
        settled(q)
        assert look(q) == view and set(panel_windows(q)) == {sketch, palette}
        assert [frame_of(q.windows()[win]) for win in (sketch, palette)] == frames, q.windows()
        q.cmd("desktop", 1, 1)
        settled(q)
        q.cmd("click", 1, *panel_item(q, "window", notes))
        wait_for(lambda: frame_of(q.windows()[notes]) == notes_frame, "the original notes")
        assert q.cursors()[1]["focus"] == notes and not q.windows()[notes]["minimized"]
        home.offer(q, 0)


def rename_saved_screen(home, old, new):
    """Simulate another connector between runs without changing the files' modes."""
    for path in (home.env["QOO_SETTINGS"], home.views, home.state):
        text = read(path)
        if old in text:
            with open(path, "w") as f:
                f.write(text.replace(old, new))


def test_reopen_screen_round_trip(s):
    """A new monitor takes a copy. Going back restores the original and both offers once."""
    home, out = Reopening(s), "HEADLESS-1"
    with home.session("browser") as q:
        q.cmd("desktop-name", out, 1, "Work")
        q.cmd("desktop-color", out, 1, "#34c28a")
        q.cmd("desktop-infinite", out, 1, "on")
        home.launch(q, "scribble")
        q.cmd("send", home.launch(q, "notebook"), "desktop", 2)
        alex = Own(q, "Alex")
        level(q, alex.cursor, "desktop", out, 2, "nothing")
        main = look(q, 1, "pan", 310, -80)
        own = look(q, alex.cursor, "pan", -230, 60)
    rename_saved_screen(home, out, "BROWSER")
    with home.session("monitor") as q:
        assert desktops_of(q, "names")[0] == "Work" and desktops_of(q, "colors")[0] == "#34c28a"
        alex = Own(q, "Alex")
        assert infinite(q) == main and view_of(q, alex) == own
        assert desktops_of(q, "access")[1]["people"][str(alex.who)] == "nothing"
        home.offer(q, 2)
        q.cmd("key", 1, "Return")
        click_row(q, "window-1")
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        q.cmd("desktop-name", out, 1, "Monitor")
        assert look(q, 1, "pan", 140, 0) != main
        assert look(q, alex.cursor, "pan", 0, 140) != own
    rows = [line.split("|") for line in read(home.state).splitlines()]
    assert sorted((row[1], row[-1]) for row in rows) == [("BROWSER", "notebook"), (out, "scribble")], rows
    rename_saved_screen(home, out, "MONITOR")
    rename_saved_screen(home, "BROWSER", out)
    with home.session("back") as q:
        assert desktops_of(q, "names")[0] == "Work" and infinite(q) == main
        assert view_of(q, Own(q, "Alex")) == own
        home.offer(q, 2)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        assert titled(q, "NOTEBOOK_MARKER")["desktop"] == 2
        assert len(q.windows()) == 2
        home.offer(q, 0)


def test_limits_while_a_screen_is_away(s):
    """A window that waits for its screen is for whom it was there, not for whom the desktop it is on now is."""
    q, out = s, screen_name(s)
    dock = q.cmd("output-add", "1280x720", "DOCK")["name"]
    robin, alex, kim = [Own(q, name, "1600x900") for name in ("Robin", "Alex", "Kim")]
    level(q, robin.cursor, "desktop", dock, 1, "see")
    level(q, alex.cursor, "desktop", dock, 1, "nothing")
    level(q, kim.cursor, "desktop", out, 1, "see")
    q.cmd("move", 1, 1700, 300)
    w = q.spawn_window(1, "foot -T bluebell -w 500x300 cat")["id"]
    assert q.windows()[w]["output"] == dock, q.windows()

    def seen(who):
        there = [n for n in who.see()["windows"] if n["title"] == "bluebell"]
        return there and ("use" if q.q.cmd("click", who.cursor, *who.spot("bluebell"))["ok"] else "see")
    for turn in range(2):
        q.cmd("output-remove", dock)
        wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
        assert (seen(robin), seen(alex), seen(kim)) == ("see", [], "use"), (turn, seen(robin), seen(alex), seen(kim))
        assert "access" not in q.windows()[w], q.windows()[w]
        q.cmd("output-add", "1280x720", dock)
        wait_for(lambda: q.windows()[w]["output"] == dock, "it to go home")
    # Put somewhere on purpose, it is for whom that is.
    q.cmd("output-remove", dock)
    wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
    q.cmd("send", w, "desktop", 2)
    for who in (robin, alex, kim):
        who.cmd("desktop", 2)
        assert seen(who) == "use", who
    # Whoever is kept to one desktop does not get what waits there for another.
    q.cmd("send", w, "desktop", 1)
    q.cmd("output-add", "1280x720", dock)
    q.cmd("send", w, "screen", dock)
    q.cmd("move", 1, 400, 300)
    kim.cmd("desktop", 1)
    q.cmd("sheet", 1, "person", kim.who)
    click_row(q, "only")
    assert q.cmd("settings")["settings"]["kept"] == f"n:Kim={out}:1"
    q.cmd("output-remove", dock)
    wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
    assert not seen(kim), q.windows()[w]


def may_click(q, cursor, w):
    """May they use that window, wherever it is? (With a cursor at the main screen, which reaches every one.)"""
    w = q.windows()[w]
    told = q.q.cmd("click", cursor, w["x"] + 40, w["y"] + 60)
    assert told["ok"] or refused(told, "denied"), told
    return told["ok"]


def test_limits_of_a_screen_that_is_off(s):
    """What is said of a desktop while its screen is switched off counts at once for what waits for it,
    and one that is put in or taken away there leaves each window with its own."""
    q, out = s, screen_name(s)
    dock = q.cmd("output-add", "1280x720", "DOCK")["name"]
    two = q.new_cursor("two")
    level(q, two, "admin", "off")
    q.cmd("move", 1, 1700, 300)
    w = q.spawn_window(1, "foot -T bluebell -w 500x300 cat")["id"]
    assert q.windows()[w]["output"] == dock, q.windows()
    may = lambda: may_click(q, two, w)
    assert may()
    def switch(to, where):
        q.cmd("output", dock, to)
        wait_for(lambda: q.windows()[w]["output"] == where, f"it to be on {where}")
    switch("off", out)
    assert may()
    level(q, two, "desktop", dock, 1, "nothing")
    assert not may()
    level(q, two, "desktop", dock, 1, "default")
    assert may()
    level(q, two, "desktop", dock, 1, "nothing")
    q.cmd("desktop-add", dock, 0)
    assert not may()
    switch("on", dock)
    assert q.windows()[w]["desktop"] == 2 and not may(), q.windows()[w]
    switch("off", out)
    q.cmd("desktop-remove", dock, 1)
    assert not may()
    switch("on", dock)
    assert q.windows()[w]["desktop"] == 1 and not may(), q.windows()[w]
    # The one it belongs to goes: it is on the one that is there then, and under the rules of that.
    switch("off", out)
    q.cmd("desktop-remove", dock, 1)
    assert may()
    switch("on", dock)
    assert may() and q.windows()[w]["desktop"] == 1, q.windows()[w]


def test_reopen_what_waited(s):
    """Quit while its screen is away, it comes again as one that belongs there: with what was said of
    that desktop, and on it, if the screen is back."""
    home, out = Reopening(s), "HEADLESS-1"
    two_may = lambda q, name: may_click(q, q.new_cursor("two"), titled(q, name + "_MARKER")["id"])
    with home.session("first") as q:
        q.cmd("desktop-name", out, 1, "Desk")  # (both have settings of their own)
        dock = q.cmd("output-add", "1280x720", "DOCK")["name"]
        two = q.new_cursor("two")
        level(q, two, "admin", "off")
        level(q, two, "desktop", dock, 1, "nothing")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "screen", dock)
        assert not may_click(q, two, w)
        q.cmd("output-remove", dock)
        wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
        assert not may_click(q, two, w)
    with home.session("away") as q:
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["output"] == out
        assert not two_may(q, "SCRIBBLE"), q.windows()
        # And one that was on every desktop is under the rules of none.
        q.cmd("output-add", "1280x720", dock)
        w = home.launch(q, "notebook")
        q.cmd("send", w, "screen", dock)
        q.cmd("pin", w, "desktops", "on")
        assert two_may(q, "NOTEBOOK")
    with home.session("pinned") as q:
        home.offer(q, 2)
        home.back(q)
        w, other = titled(q, "NOTEBOOK_MARKER"), titled(q, "SCRIBBLE_MARKER")
        q.cmd("focus", 1, other["id"])  # (they lie on top of each other)
        assert not two_may(q, "SCRIBBLE"), q.windows()  # (still)
        q.cmd("focus", 1, w["id"])
        assert w["output"] == out and "access" not in w, w
        assert two_may(q, "NOTEBOOK")


def test_reopen_freed_while_away(s):
    """A window freed from its tile while the screen is away goes back to its floating place."""
    home, dock = Reopening(s), "DOCK"
    with home.session("first") as q:
        q.cmd("desktop-name", "HEADLESS-1", 1, "Desk")
        q.cmd("output-add", "1280x720", dock)
        x = q.outputs()[dock]["x"]
        w = home.launch(q, "scribble")
        q.cmd("send", w, "screen", dock)
        put(q, w, x + 260, 120)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 640, "the right half")
        q.cmd("output", dock, "off")
        q.cmd("tile", w, "none")
        wait_for(lambda: place(q, w) == (260, 120), "the window to be free")
        settled(q)
    with home.session("away") as q:
        home.offer(q, 1)  # Leave the offer for when the screen is back.
    with home.session("back") as q:
        q.cmd("output-add", "1280x720", dock)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (q.outputs()[dock]["x"] + 260, 120), q.windows()[w]


def test_reopen_panned_while_away(s):
    """Where the windows were on the missing desktop, even if it is seen from elsewhere now."""
    home, dock = Reopening(s), "DOCK"
    with home.session("first") as q:
        q.cmd("desktop-name", "HEADLESS-1", 1, "Desk")
        q.cmd("output-add", "1280x720", dock)
        q.cmd("desktop-infinite", dock, 1, "on")
        x = q.outputs()[dock]["x"]
        for name, left in (("scribble", 260), ("colours", 420), ("notebook", 340)):
            q.cmd("move", 1, 400, 300)
            w = home.launch(q, name)
            q.cmd("send", w, "screen", dock)
            put(q, w, x + left, 120)
        q.cmd("move", 1, x + 600, 300)
        anchor = look(q, 1, "pan", 120, 40)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 640, "the right half")
        last = look(q, 1, "pan", 850, 90)
        assert place(q, w)[0] < x
        q.cmd("output-remove", dock)
        # A window first tiled here has no old tile anchor.
        q.cmd("tile", titled(q, "COLOURS_MARKER")["id"], "left")
    with home.session("away") as q:
        home.offer(q, 3)
    with home.session("back") as q:
        q.cmd("output-add", "1280x720", dock)
        x = q.outputs()[dock]["x"]
        q.cmd("move", 1, x + 500, 300)
        now = look(q, 1, "pan", -100, 75)
        q.cmd("move", 1, 400, 300)
        home.offer(q, 3)
        home.back(q)
        a, b, c = [titled(q, name + "_MARKER")["id"] for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
        wait_for(lambda: all(q.windows()[w]["width"] == 640 for w in (b, c)), "the tiles to come back")
        left, top = x - now["x"], -now["y"]
        assert place(q, a) == (left + 260, top + 120), q.windows()[a]
        panel = q.cmd("panel")["height"]
        assert place(q, b) == (left + anchor["x"] + 640, top + anchor["y"] + panel), q.windows()[b]
        assert place(q, c) == (left + last["x"], top + last["y"] + panel), q.windows()[c]
        q.cmd("tile", b, "none")
        assert place(q, b) == (left + 340, top + 120), q.windows()[b]
        q.cmd("tile", c, "none")
        assert place(q, c) == (left + 420, top + 120), q.windows()[c]


def test_return_to_a_panned_desktop(s):
    """Also without a restart, returning uses the floating place and the tile's own anchor."""
    dock = s.cmd("output-add", "1280x720", "DOCK")["name"]
    x = s.outputs()[dock]["x"]
    s.cmd("desktop-infinite", dock, 1, "on")
    s.cmd("move", 1, x + 400, 300)
    w = s.spawn_window(1, "foot -W 36x10 -e cat")["id"]
    put(s, w, x + 260, 120)
    s.cmd("tile", w, "right")
    wait_for(lambda: s.windows()[w]["width"] == 640, "the right half")
    look(s, 1, "pan", 850, 90)
    s.cmd("output-remove", dock)
    s.cmd("output-add", "1280x720", dock)
    x = s.outputs()[dock]["x"]
    s.cmd("move", 1, x + 400, 300)
    now = look(s)
    assert place(s, w) == (x + 640 - now["x"], s.cmd("panel")["height"] - now["y"]), s.windows()[w]
    s.cmd("output", dock, "off")
    s.cmd("tile", w, "none")
    s.cmd("output", dock, "on")
    assert place(s, w) == (s.outputs()[dock]["x"] + 260 - now["x"], 120 - now["y"]), s.windows()[w]
    s.cmd("move", 1, s.outputs()[dock]["x"] + 400, 300)
    look(s, 1, "pan", 850, 90)
    s.cmd("output", dock, "off")
    s.cmd("tile", w, "left")
    s.cmd("output", dock, "on")
    x = s.outputs()[dock]["x"]
    assert place(s, w) == (x, s.cmd("panel")["height"]), s.windows()[w]
    s.cmd("tile", w, "none")
    assert place(s, w) == (x + 260 - now["x"] - 850, 120 - now["y"] - 90), s.windows()[w]


def test_reopen_old_waiting_tile(s):
    """A tile saved while its screen was missing used to have no desktop coordinates."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    with open(home.state, "w") as f:
        f.write("c:1|HEADLESS-1|1|260 120 540 380 3 0|scribble\n")
    os.chmod(home.state, 0o600)
    with home.session("back") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] == 800, "the right half")
        q.cmd("tile", w, "none")
        assert place(q, w) == (260, 120), q.windows()[w]


def test_reopen_what_is_shared(s):
    """What somebody has said of their windows is so for them again when these are opened again,
    and they can still change it. So it is if somebody else has them opened again."""
    home = Reopening(s)
    for turn in ("theirs", "an admin's"):
        with home.session("old " + turn[:2]) as q:
            alex, kim = Own(q, "Alex" + turn[:2]), Own(q, "Kim" + turn[:2])
            for name in ("scribble", "notebook", "colours"):
                w = home.launch(q, name, alex.cursor)
                if name == "scribble":
                    q.cmd("person", "everyone", "shared", w, "nothing")
                    q.cmd("person", kim.who, "shared", w, "see+move")
                q.cmd("person", alex.who, "gives", "everyone", "box" if name == "notebook" else "see")
        with home.session("new " + turn[:2]) as q:
            alex, kim = Own(q, "Alex" + turn[:2]), Own(q, "Kim" + turn[:2])
            by = alex.cursor if turn == "theirs" else 1
            home.offer(q, 3, by)
            home.back(q, by)
            a, b, c = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
            assert {w["opened_by"] for w in (a, b, c)} == {alex.who}, (a, b, c)
            assert a["shared"] == {"everyone": "nothing", "people": {str(kim.who): "see+move"}}, a
            assert b["shared"]["everyone"] == "see" and c["shared"]["everyone"] == "box", (b, c)
            assert not [w for w in (a, b, c) if "access" in w], (a, b, c)
            sees = lambda: {w.get("title", "a box") for w in kim.see()["windows"]}
            assert sees() == {"SCRIBBLE_MARKER", "NOTEBOOK_MARKER", "a box"}
            q.cmd("person", "everyone", "shared", a["id"], "default")
            q.cmd("person", kim.who, "shared", a["id"], "default")
            q.cmd("close", b["id"])
            q.cmd("close", c["id"])
            wait_for(lambda: len(q.windows()) == 1, "the others to go")
            assert q.q.cmd("click", kim.cursor, *kim.spot("SCRIBBLE_MARKER"))["ok"]
            q.cmd("close", a["id"])
            wait_for(lambda: not q.windows(), "them to go")
            time.sleep(0.6)
        os.path.exists(home.state) and os.unlink(home.state)


def test_sharing_is_written_together(s):
    """Apply to open windows and Stop sharing each save the full result once.
    Only the windows picked from Apps are remembered."""
    home = Reopening(s)
    with home.session("sharing") as q:
        q.spawn_window(1, "foot -T temporary cat")
        a = home.launch(q, "scribble")
        home.launch(q, "notebook")
        q.spawn_window(1, "foot -T another cat")
        me = person(q, 1)
        q.cmd("person", me, "gives", "everyone", "box")
        with one_replacement(home.state):
            assert q.cmd("person", me, "gives", "now")["windows"] == 4
        assert read(home.state).count("|~box:*") == 2

        for name in ("Robin", "Kim"):
            who = q.cmd("person", "new", text=name)["person"]["id"]
            q.cmd("person", who, "shared", a, "see")
        assert read(home.state).count("|~see:n:") == 2
        q.cmd("sheet", 1, "mine", a)
        row_in_view(q, "stop")
        with one_replacement(home.state):
            click_row(q, "stop")
        assert q.windows()[a]["shared"] == {"everyone": "nothing", "people": {}}
        saved = read(home.state)
        assert "|~nothing:*" in saved and "|~box:*" in saved and "|~see:n:" not in saved, saved


def test_reopen_what_an_admin_shares(s):
    """An admin lets just one person use a window of theirs, on the page or in the window's
    menu: that person has it after a restart too, and nobody else."""
    home = Reopening(s)
    with home.session("old") as q:
        kim, robin = Own(q, "Kim"), Own(q, "Robin")
        a, b = home.launch(q, "scribble"), home.launch(q, "notebook")
        q.cmd("place", a, 60, 60)
        q.cmd("place", b, 700, 450) # (so that neither lies over the other)
        q.cmd("sheet", 1, "mine", a)
        click_row(q, "stop", 1)
        click_row(q, f"let-{kim.who}", 1)
        for can in ("see", "type"):
            click_row(q, f"pick-{can}", 1)
        assert mine_rows(q, 1, "let-")[f"let-{kim.who}"]["said"], mine_rows(q, 1)
        q.cmd("sheet", 1, "close")
        q.cmd("sheet", 1, "window", b)
        pick(q, "who-everyone", "nothing")
        pick(q, f"who-{kim.who}", "see")
        assert sheet_row(q, f"who-{kim.who}")["said"] and sheet_row(q, "who-everyone")["said"]
        assert not sheet_row(q, f"who-{robin.who}")["said"]
        q.cmd("sheet", 1, "close")
        for w, level in ((a, "use"), (b, "see")):
            now = q.windows()[w]
            assert "access" not in now and now["shared"] == {"everyone": "nothing", "people": {str(kim.who): level}}, now
        sees = lambda who: {w["title"] for w in who.see()["windows"]}
        assert sees(kim) == {"SCRIBBLE_MARKER", "NOTEBOOK_MARKER"} and not sees(robin)
    with home.session("new") as q:
        kim, robin = Own(q, "Kim"), Own(q, "Robin")
        home.offer(q, 2)
        home.back(q)
        now = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK")]
        assert sees(kim) == {"SCRIBBLE_MARKER", "NOTEBOOK_MARKER"} and not sees(robin), (now, kim.see(), read(home.state))
        assert q.q.cmd("click", kim.cursor, *kim.spot("SCRIBBLE_MARKER"))["ok"]


def test_an_admin_shares_more_than_there(s):
    """Where all others see boxes only, an admin can still let them use one window of
    their own there; and what they had said of one person stays so when it is for everyone."""
    kim, robin = Own(s, "Kim"), Own(s, "Robin")
    w = s.spawn_window(1, "foot -T paper -e cat")["id"]
    s.cmd("person", "everyone", "desktop", screen_name(s), 1, "box")
    sees = lambda who: [x.get("title", "a box") for x in who.see()["windows"]]
    row = lambda who: sheet_row(s, f"who-{who.who}")
    s.cmd("sheet", 1, "window", w)
    assert sees(kim) == sees(robin) == ["a box"]
    pick(s, f"who-{robin.who}", "nothing")
    assert row(robin)["said"] and not sees(robin)
    pick(s, "who-everyone", "see")
    wait_for(lambda: sees(kim) == ["paper"], "them to see it")
    assert not sees(robin) and row(robin)["said"] and not row(kim)["said"], sheet(s)
    pick(s, f"who-{kim.who}", "use")
    assert s.windows()[w]["access"]["people"][str(kim.who)] == "use", s.windows()[w]
    reset(s, f"who-{kim.who}")
    assert row(kim)["pick"] == "see" and not row(kim)["said"]
    reset(s, "who-everyone")
    reset(s, f"who-{robin.who}")
    now = s.windows()[w]
    assert "access" not in now and "shared" not in now and sees(kim) == ["a box"], now
    # As it is on a desktop that is open, nothing has to be said as an admin.
    s.cmd("person", "everyone", "desktop", screen_name(s), 1, "default")
    pick(s, "who-everyone", "see")
    now = s.windows()[w]
    assert "access" not in now and now["shared"]["everyone"] == "see" and sees(robin) == ["paper"], now
    # An admin says it of what others have opened as before.
    theirs = s.spawn_window(kim.cursor, "foot -T kims -e cat")["id"]
    s.cmd("sheet", 1, "window", theirs)
    pick(s, f"who-{robin.who}", "nothing")
    now = s.windows()[theirs]
    assert now["access"]["people"] == {str(robin.who): "nothing"} and "shared" not in now, now
    s.alive()


def test_reopen_what_is_shared_damaged(s):
    """What they had kept to themselves is not everybody's because it cannot be read any more."""
    home = Reopening(s)
    with home.session("old") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        for name in ("scribble", "notebook", "colours"):
            w = home.launch(q, name, alex.cursor)
            q.cmd("person", "everyone", "shared", w, "nothing" if name == "scribble" else "see")
            if name == "colours":
                q.cmd("person", kim.who, "shared", w, "see+move")
    saved = read(home.state)
    assert "|~nothing:*" in saved and saved.count("|~see:*") == 2 and "|~see+move:n:Kim" in saved, saved
    with open(home.state, "w") as f:
        f.write(saved.replace("|~nothing:*", "|~nothin:*").replace("|~see:*\n", "|~see\n")
            .replace("|~see+move:n:Kim", "|~see+mo:n:Kim"))
    with home.session("new") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        home.offer(q, 3, alex.cursor)
        home.back(q, alex.cursor)
        a, b, c = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
        assert a["shared"] == b["shared"] == {"everyone": "nothing", "people": {}}, (a, b)
        assert c["shared"] == {"everyone": "see", "people": {str(kim.who): "nothing"}}, c
        assert not kim.see()["windows"] and len(alex.see()["windows"]) == 3


def test_reopen_screen_limits(s):
    """Two desktops fall onto one, but their windows keep different limits."""
    home, out = Reopening(s), "HEADLESS-1"
    with home.session("old") as q:
        two = q.new_cursor("two")
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        level(q, two, "admin", "off")
        level(q, two, "desktop", out, 2, "nothing")
        q.cmd("person", alex, "desktop", out, 3, "box")
        level(q, "everyone", "desktop", out, 4, "see")
        for desk, app in enumerate(("scribble", "notebook", "colours"), 2):
            w = home.launch(q, app)
            q.cmd("send", w, "desktop", desk)
        q.cmd("person", alex, "window", w, "nothing")
    rename_saved_screen(home, out, "ABSENT")
    with open(home.env["QOO_SETTINGS"], "a") as f:
        f.write("desktops.HEADLESS-1=Front|Back\n")
    with home.session("new") as q:
        assert desktops_of(q, "names") == ["Front", "Back"]
        seat = str(person(q, q.new_cursor("two")))
        alex = str(person(q, "Alex"))
        home.offer(q, 3)
        home.back(q)
        a, b, c = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
        assert [w["desktop"] for w in (a, b, c)] == [2, 1, 1], q.windows()
        assert a["access"]["people"][seat] == "nothing", a
        assert b["access"]["people"][alex] == "box", b
        assert c["access"]["everyone"] == "see" and c["access"]["people"][alex] == "nothing", c
        seen, = Own(q, "Alex").see()["windows"]
        assert seen.get("box"), seen


def test_reopen_limits_of_long_names(s):
    """The longest name there can be, with the longest word for what they may do: all of it is kept."""
    home, name = Reopening(s), "Alexandra Constantina of the long names"
    assert len(name) == 39
    with home.session("old") as q:
        two = q.new_cursor("two")
        level(q, two, "admin", "off")
        long = q.cmd("person", "new", text=name)["person"]
        assert long["name"] == name
        w = home.launch(q, "scribble")
        q.cmd("person", long["id"], "window", w, "see+move+close")
    assert f"see+move+close:n:{name}" in read(home.state), read(home.state)
    with home.session("new") as q:
        long = str(person(q, name))
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["access"]["people"][long] == "see+move+close"


def test_reopen_screen_overrides(s):
    """An open destination cannot grant what the person's own rules kept closed."""
    home, out = Reopening(s), "HEADLESS-1"
    with home.session("old") as q:
        for name in ("Robin", "Alex", "Kim"):
            q.cmd("person", "new", text=name)
        q.cmd("person", person(q, "Robin"), "level", "nothing")
        q.cmd("person", person(q, "Kim"), "desktop", out, 2, "see")
        q.cmd("send", home.launch(q, "scribble"), "desktop", 2)
    rename_saved_screen(home, out, "OLD")
    with open(home.env["QOO_SETTINGS"], "a") as f:
        f.write("desktops.HEADLESS-1=Front\n"
                "desktop_access.HEADLESS-1=n:Robin=use,n:Kim=box\n"
                "kept=n:Alex=HEADLESS-1:1\n")
    with home.session("new") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["desktop"] == 1, w
        assert w["access"]["people"] == {str(person(q, n)): "nothing" for n in ("Robin", "Alex")}, w
        for name in ("Robin", "Alex"):
            assert not Own(q, name).see()["windows"]
        assert Own(q, "Kim").see()["windows"][0].get("box")


def test_reopen_screen_usual(s):
    """A manual launch and its siblings must not turn a person's usual level into a limit."""
    home = Reopening(s)
    with home.session("old") as q:
        q.cmd("set", "people.level", "use")
        robin = q.cmd("person", "new", text="Robin")["person"]
        assert robin["level"] == "use"
        home.launch(q, "notebook")
        home.launch(q, "scribble")
    rename_saved_screen(home, "HEADLESS-1", "OLD")
    with open(home.env["QOO_SETTINGS"], "a") as f:
        f.write("desktops.HEADLESS-1=Front|Back\n")
    with home.session("new") as q:
        home.offer(q, 2)
        manual = home.launch(q, "notebook")
        assert "access" not in q.windows()[manual], q.windows()
        app = delayed_scribble(home, q, 1, app_id="scribble")
        app.new("first")
        app.new("sibling")
        assert all("access" not in w for w in q.windows().values()), q.windows()
        home.offer(q, 0)


def test_reopen_screen_old_access(s):
    """An unreadable rule holds the offer back. Older seat numbers still work."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "notebook")
    rename_saved_screen(home, "HEADLESS-1", "OLD")
    for name, rule in (("bad", "desktop_access.OLD=broken"),
                       ("unknown", "desktop_access.OLD=n:Whoever=all"),
                       ("legacy", "desktop_closed.OLD=2")):
        with open(home.env["QOO_SETTINGS"], "w") as f:
            f.write("desktops.HEADLESS-1=Front|Back\n" + rule + "\n")
        with home.session(name) as q:
            if name == "bad":
                home.offer(q, 0)
                continue
            home.offer(q, 1)
            if name == "unknown":
                continue  # The rule concerns nobody here. Keep the offer for the next run.
            home.back(q)
            w = titled(q, "NOTEBOOK_MARKER")
            seat = str(person(q, q.new_cursor("two")))
            assert w["access"]["people"][seat] == "nothing", w


def test_reopen_screen_names(s):
    """Exact names win in either discovery order. Ambiguous replacements start fresh."""
    home = Reopening(s)
    settings = home.env["QOO_SETTINGS"]
    with open(settings, "w") as f:
        f.write("desktops.HEADLESS-2=Two\ndesktops.HEADLESS-1=One\n")
    with home.session("both", WLR_HEADLESS_OUTPUTS="2") as q:
        assert desktops_of(q, "names") == ["One"]
        assert desktops_of(q, "names", "HEADLESS-2") == ["Two"]
    with home.session("one") as q:
        assert desktops_of(q, "names") == ["One"]
    rename_saved_screen(home, "HEADLESS-1", "OLD")
    with home.session("neither") as q:
        assert desktops_of(q, "names") == [""] * 4
    with open(settings, "w") as f:
        f.write("desktops.OLD=Work\n")
    with home.session("two-new", WLR_HEADLESS_OUTPUTS="2") as q:
        assert all(desktops_of(q, "names", name) == [""] * 4 for name in q.outputs())


def test_reopen_apps(s):
    """Only launcher entries survive. Ask for them as they are today, where they were."""
    home = Reopening(s)
    home.entry("scribble", "FIRST", app_id="another-id")
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("tile", w, "left")
        q.cmd("send", w, "desktop", 2)
        other = home.launch(q, "notebook")
        put(q, other, 185, 125)
        q.cmd("pin", other, "top", "on")
        q.spawn_window(1, "foot -a outsider -T SPAWN_MARKER sleep 60")
        q.cmd("launcher", 1, "open")
        q.type(1, "foot -a command -T RUN_MARKER sleep 60")
        q.cmd("key", 1, "Return")
        titled(q, "RUN_MARKER")
        share, agent = lend(q, "helper")
        cid = share["cursor"]
        assert agent.cmd("launcher", cid, "open")["ok"]
        assert agent.cmd("type", cid, text="colours")["ok"]
        assert agent.cmd("key", cid, "Return")["ok"]
        titled(q, "COLOURS_MARKER")
    raw = read(home.state)
    assert os.stat(home.state).st_mode & 0o777 == 0o600
    assert sorted(line.split("|")[-1] for line in raw.splitlines()) == ["notebook", "scribble"], raw
    assert all(x not in raw for x in ("MARKER", "another-id", "sleep", "foot", "outsider", "command", "colours")), raw

    # An interrupted write may have left a partial temporary file.
    with open(home.state + ".new", "w") as f:
        f.write(raw[:20])
    home.entry("scribble", "TODAY")
    with home.session("second", QOO_HEADLESS_SIZE="1400x850") as q:
        assert not q.windows() and not q.notifications() and not sheet(q)
        home.offer(q, 2)
        home.back(q)
        w = titled(q, "TODAY")["id"]
        other = titled(q, "NOTEBOOK_MARKER")["id"]
        # A hidden terminal draws its new size when the desktop comes into view.
        assert q.cursors()[1]["desktop"] == 1 and q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 2)
        wait_for(lambda: q.windows()[w]["width"] == 700, "half of the new screen")
        windows = q.windows()
        assert set(windows) == {w, other}, windows
        assert (windows[w]["desktop"], windows[w]["tile"]) == (2, "left"), windows
        b = windows[other]
        assert (b["x"], b["y"], b["on_top"]) == (185, 125, True), b
        home.offer(q, 0)


def test_reopen_on_an_infinite_desktop(s):
    """The desktop holds the window still, even when the person goes elsewhere."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 1270, 210)
        look(q, 1, "zoom", 0.64)
        before = look(q, 1, "pan", 315, 125)
        was = place(q, w)
        assert was != (1270, 210)
    with home.session("same") as q:
        assert infinite(q) == before
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == was and infinite(q) == before
    with home.session("moved") as q:
        def start(command):
            with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={command}\n")
            home.offer(q, 1)
            home.back(q)

        app = Told(q, 1, start=start)
        look(q, 1, "zoom", 1)
        now = look(q, 1, "pan", -2000, 0)
        w = app.new("later")
        app.do("activate", "later", app.token())
        assert place(q, w) == (1270 - now["x"], 210 - now["y"]), q.windows()[w]
        assert infinite(q) == now and not q.windows()[w]["in_view"]
        assert q.cursors()[1]["focus"] != w


def test_reopen_on_an_infinite_desktop_of_ones_own(s):
    """Their screen can move independently of the windows and of the main view."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex", "1600x900")
        w = home.launch(q, "notebook", alex.cursor)
        put(q, w, 1110, 290)
        look(q, 1, "pan", 320, -90)
        theirs = look(q, alex.cursor, "pan", 420, -70)
    with home.session("again") as q:
        alex = Own(q, "Alex", "390x750")
        assert view_of(q, alex) == theirs
        here = look(q, alex.cursor, "pan", -1800, 0)
        main = look(q, 1, "pan", -190, 230)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")["id"]
        assert place(q, w) == (1110 - main["x"], 290 - main["y"])
        assert view_of(q, alex) == here and infinite(q) == main


def test_reopen_everything_on_an_infinite_desktop(s):
    """An admin brings back another person's window. Each keeps their own view."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex")
        w = home.launch(q, "notebook", alex.cursor)
        put(q, w, 1110, 290)
        robin = Own(q, "Robin")
        w = home.launch(q, "scribble", robin.cursor)
        put(q, w, 150, 130)
        look(q, 1, "pan", 320, -90)
        look(q, alex.cursor, "zoom", 0.64)
        theirs = look(q, alex.cursor, "pan", 420, -70)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "admin", "on")
        alex = Own(q, "Alex")
        assert view_of(q, alex) == theirs
        main = look(q, 1, "pan", -190, 230)
        look(q, robin.cursor, "zoom", 1.25)
        here = look(q, robin.cursor, "pan", -2300, 110)
        home.offer(q, 2, robin.cursor)
        robin.cmd("key", "Return")
        assert home.card(q, robin.cursor)[0] == {"Desktop 1": [("scribble", "You"), ("notebook", "Alex")]}
        click_row(q, "window-1", robin.cursor)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        settled(q)
        assert place(q, w) == (150 - main["x"], 130 - main["y"])
        assert view_of(q, robin) == here and view_of(q, alex) == theirs and infinite(q) == main
        assert home.card(q, robin.cursor)[0] == {"Desktop 1": [("scribble", "Opened"), ("notebook", "Alex")]}
        pick(q, "answer", "Open everything (1)", robin.cursor)
        w = titled(q, "NOTEBOOK_MARKER")["id"]
        assert not sheet(q, robin.cursor)
        assert q.windows()[w]["opened_by"] == alex.who
        assert place(q, w) == (1110 - main["x"], 290 - main["y"])
        assert view_of(q, robin) == here and view_of(q, alex) == theirs and infinite(q) == main


def test_reopen_infinite_tile(s):
    """Keep both the tile and the window's place when pulled free."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 300, 200)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 800, "the right half")
        look(q, 1, "pan", 200, 0)
    with home.session("again") as q:
        now = look(q, 1, "pan", -100, 0)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] == 800, "the tile to come back")
        assert place(q, w) == (800 - now["x"], q.cmd("panel")["height"])
        q.cmd("tile", w, "none")
        assert place(q, w) == (300 - now["x"], 200)


def test_reopen_newer_tiles(s):
    """The whole of the top, and a third, come back as those too."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 300, 200)
        q.cmd("tile", w, "top")
        q.cmd("tile", home.launch(q, "notebook"), "right-third")
        time.sleep(0.3)
    with home.session("again") as q:
        home.offer(q, 2)
        home.back(q)
        tiles = lambda: {w["title"]: w["tile"] for w in q.windows().values()}
        wait_for(lambda: tiles() == {"SCRIBBLE_MARKER": "top", "NOTEBOOK_MARKER": "right-third"},
                 "them to come back in their places")
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        q.cmd("tile", w, "none")
        assert place(q, w) == (300, 200)


def test_reopen_infinite_tile_picture(s):
    """A tile far from the other window looks just like one floating in the same place."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        height = 900 - q.cmd("panel")["height"]

    def card(name, box):
        with open(home.state, "w") as f:
            f.write("c:1|HEADLESS-1|1|120 120 540 380 0 8|notebook\n")
            f.write(f"c:1|HEADLESS-1|1|{box}|scribble\n")
        os.chmod(home.state, 0o600)
        with home.session(name) as q:
            home.offer(q, 2)
            q.cmd("key", 1, "Return")
            assert home.card(q)
            menu = sheet(q)
            x, y = menu["x"], menu["y"]
            return shot_image(q.cmd("shot", "screen", screen_name(q))).crop(
                (x, y, x + menu["width"], y + menu["height"])).tobytes()

    # The right half of a screenful starting at (4000, 2000).
    tile = card("tile", "150 130 510 360 3 8|4000 2000")
    assert tile == card("same", f"4800 2000 800 {height} 0 8")
    assert tile != card("near", "150 130 510 360 3 8|0 0")


def test_reopen_infinite_fullscreen(s):
    """A window put on its own desktop still belongs where it came from."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 245, 170)
        q.cmd("fullscreen", w, "on")
        assert q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 1)
        moved = look(q, 1, "pan", 270, 80)
        assert moved["x"] == 270
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (245 - moved["x"], 170 - moved["y"])


def test_reopen_infinite_near(s):
    """A phone already looking at one window stays on that window."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex", "390x750")
        home.launch(q, "notebook", alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex", "390x750")
        w = q.spawn_window(alex.cursor, "foot -T nearby sleep 60")["id"]
        alex.cmd("view", "near", w)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        titled(q, "NOTEBOOK_MARKER")
        settled(q)
        assert q.cmd("view", alex.cursor)["near"] == w


def test_reopen_desktop_inserted(s):
    """An inserted desktop takes the number, but not the apps, of the one after it."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-name", screen_name(q), 2, "Work")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        home.offer(q, 1)
        q.cmd("key", 1, "Return")
        assert "Work" in home.card(q)[0]
        q.cmd("desktop-add", screen_name(q), 1, "Break")
        assert desktop_names(q)[:3] == ["", "Break", "Work"]
        q.cmd("desktop-name", screen_name(q), 3, "Sketches")
        q.cmd("key", 1, "Return")
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 3


def test_reopen_desktop_removed(s):
    """A removed desktop takes its pending windows to the same neighbour as live ones."""
    home = Reopening(s)
    with home.session("first") as q:
        for i, name in enumerate(("scribble", "colours"), 2):
            w = home.launch(q, name)
            q.cmd("send", w, "desktop", i)
    with home.session("again") as q:
        q.cmd("desktop-remove", screen_name(q), 2)
        home.offer(q, 2)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        assert titled(q, "COLOURS_MARKER")["desktop"] == 2


def test_reopen_now_infinite(s):
    """An ordinary window stays at its place when its desktop becomes infinite."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 150, 175)
    with home.session("again") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        main = look(q, 1, "pan", 320, 90)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (150 - main["x"], 175 - main["y"]), (main, place(q, w))
        assert infinite(q) == main


def test_reopen_now_ordinary(s):
    """The saved window fits a smaller screen when its desktop loses its infinite space."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 1270, 210)
        look(q, 1, "pan", 420, 130)
    with home.session("again", QOO_HEADLESS_SIZE="800x600") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "off")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] <= 800, "resized")
        a = q.windows()[w]
        assert 0 <= a["x"] <= 800 - a["width"] and 34 <= a["y"] <= 600 - a["height"], a


def test_reopen_ordinary_after_pan(s):
    """A window already in view stays there when the desktop becomes ordinary."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 510, 260)
        look(q, 1, "pan", 300, 80)
    with home.session("again") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "off")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (210, 180), place(q, w)


def test_reopen_remove_beside_fullscreen(s):
    """A full-screen desktop takes neither live windows nor offers from its neighbour."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        w = home.launch(q, "colours")
        q.cmd("fullscreen", w, "on")
        assert q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 3)
        live = home.launch(q, "notebook")
        q.cmd("desktop-remove", screen_name(q), 3)
        home.offer(q, 1)
        home.back(q)
        back = titled(q, "SCRIBBLE_MARKER")
        assert back["desktop"] == q.windows()[live]["desktop"] == 1


def test_reopen_unanswered_after_insert(s):
    """Inserting a desktop while an offer waits keeps the app on its original desktop."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        q.cmd("desktop-name", out, 2, text="Notes")
        q.cmd("desktop-infinite", out, 2, "on")
        q.cmd("desktop", 1, 2)
        w = home.launch(q, "scribble")
        assert q.windows()[w]["desktop"] == 2
        expected = look(q, 1, "pan", 265, -105)
        was = place(q, w)
    with home.session("insert") as q:
        q.cmd("desktop-add", out, 1, text="Other")
        assert infinite(q, 3) == expected
    with home.session("again") as q:
        assert desktop_names(q)[2] == "Notes" and infinite(q, 3) == expected
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert q.windows()[w]["desktop"] == 3 and place(q, w) == was, (q.windows()[w], read(home.state))


def test_reopen_infinite_old_file(s):
    """Flag 4 used the position on screen, with the pan already taken off."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 300, 0)
    with open(home.state, "w") as f:
        f.write("c:1|HEADLESS-1|1|-150 180 540 380 0 4|scribble\n")
    os.chmod(home.state, 0o600)
    with home.session("again") as q:
        assert infinite(q)["x"] == 300
        look(q, 1, "pan", 100, 50)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (-250, 130)


def reopen_before_activation(s, wrapper):
    """Some apps ask for focus only once their window has appeared."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("direct") as q:
        def reopen(command):
            with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={wrapper}{command}\n")
            home.offer(q, 1)
            home.back(q)

        app = Told(q, 1, start=reopen)
        w = app.new("later")
        assert q.windows()[w]["desktop"] == 2 and q.cursors()[1]["desktop"] == 1
        app.do("activate", "later", app.token())
        assert q.windows()[w]["desktop"] == 2 and q.cursors()[1]["desktop"] == 1


def test_reopen_late_activation(s):
    reopen_before_activation(s, "")


def test_reopen_wrapped_app(s):
    """Like qoo-app, a wrapper can start the app outside the launcher's process tree."""
    reopen_before_activation(s, "setsid -f ")


def test_reopen_nested_wrapper(s):
    """A launcher may pass the token along through two waiting processes."""
    reopen_before_activation(s, "setsid -f -w setsid -f -w ")


def after_splash(s, overlap):
    home = Reopening(s)

    def editor(q, count):
        app = delayed_scribble(home, q, 1, count)
        app.new("Startup", "first=fixed")
        if overlap:
            w = app.new("Editor")
        else:
            time.sleep(.2)
        app.do("hide", "Startup")
        return w if overlap else app.new("Editor", "-", app.token())

    env = {**home.env, "QOO_CAN_RESTART": "1"}
    with contextlib.closing(Session(s.name + "-before", env=env)) as q:
        w = editor(q, 0)
        q.cmd("tile", w, "maximized")
        q.cmd("send", w, "desktop", 2)
        level(q, "everyone", "window", w, "nothing")
        q.cmd("quit", "restart", "now")
        assert q.proc.wait(timeout=5) == 85
    with home.session("after") as q:
        w = editor(q, 1)
        assert list(q.windows()) == [w] and q.cursors()[1]["desktop"] == 1
        assert q.windows()[w]["desktop"] == 2 and q.windows()[w]["tile"] == "maximized"
        assert q.windows()[w]["access"]["everyone"] == "nothing"
        home.offer(q, 0)
    assert len(read(home.state).splitlines()) == 1


def test_reopen_after_splash(s):
    after_splash(s, False)


def test_reopen_overlapping_splash(s):
    after_splash(s, True)


def test_reopen_real_first_window(s):
    """A fixed window can be a real one. An extra window has no place of its own."""
    home = Reopening(s)
    for action in ("close", "type", "both"):
        with home.session(action) as q:
            app = delayed_scribble(home, q, 1, 0)
            first = app.new("First", "first=fixed")
            if action == "close":
                q.cmd("close", first)
            elif action == "type":
                q.type(1, "abc")
            if action != "both":
                app.do("hide", "First")
            q.cmd("send", app.new("Second"), "desktop", 2)
        rows = read(home.state).splitlines()
        assert len(rows) == 1 and rows[0].split("|")[2] == "1", rows
        with home.session(action + "-forget") as q:
            q.cmd("set", "reopen", "off")
            q.cmd("set", "reopen", "ask")


def test_reopen_tags(s):
    """One launch, in reverse order. A reused number can restore a position
    for a different document, once, even when none of the titles match."""
    home = Reopening(s)
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        first = app.new("Draft", "tag=one")
        second = app.new("Notes", "tag=two")
        q.cmd("send", first, "desktop", 2)
        q.cmd("place", second, 240, 170)
        q.cmd("send", second, "desktop", 3)
    assert len(read(home.state).splitlines()) == 1
    assert "Draft" not in read(home.state + ".places")
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1)
        other = app.new("Letter", "tag=two")
        first = app.new("Invoice", "tag=one")
        duplicate = app.new("Another", "tag=two")
        unknown = app.new("Untitled", "tag=three")
        windows = q.windows()
        assert windows[other]["desktop"] == 3 and place(q, other) == (240, 170), windows
        assert windows[first]["desktop"] == 2
        assert windows[duplicate]["desktop"] == windows[unknown]["desktop"] == 1
        home.offer(q, 0)


def test_reopen_tags_first_closed(s):
    """The first window of a launch may close while others stay open."""
    home = Reopening(s)
    with home.session("first", QOO_REOPEN_GONE_MS="0") as q:
        app = delayed_scribble(home, q, 1, count=0)
        first = app.new("First", "tag=one")
        q.cmd("send", app.new("Second", "tag=two"), "desktop", 2)
        app.do("hide", "First")
        wait_for(lambda: first not in q.windows(), "the first window to go")
        q.cmd("send", app.new("Last", "tag=three"), "desktop", 3)
    assert len(read(home.state).splitlines()) == 1 and "\tone\n" not in read(home.state + ".places")
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1)
        last = app.new("Last", "tag=three")
        second = app.new("Second", "tag=two")
        assert q.windows()[last]["desktop"] == 3 and q.windows()[second]["desktop"] == 2


def test_reopen_tags_own(s):
    """A matching string in another program cannot take the place, even
    from the same person's cursor or with the same app id."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor, count=0, app_id="scribble")
        app.new("Front", "tag=one")
        q.cmd("send", app.new("Back", "tag=two"), "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor, app_id="scribble")
        app.new("Front", "tag=one")
        sam = Own(q, "Sam")
        for viewer in (sam, alex):
            impostor = Told(q, viewer.cursor, "scribble")
            window = impostor.new("Other" + str(viewer.who), "tag=two")
            w = q.windows()[window]
            assert w["desktop"] == 1 and w["opened_by"] == viewer.who, w
        window = app.new("Back", "tag=two")
        w = q.windows()[window]
        assert w["desktop"] == 2 and w["opened_by"] == alex.who, w


def test_reopen_tags_home(s):
    """Two windows at Home keep their own corners. Forgetting their
    opener removes their tags immediately, before anyone rejoins."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        app = delayed_scribble(home, q, alex.cursor, count=0)
        q.cmd("place", app.new("Left", "tag=west"), 120, 140)
        q.cmd("place", app.new("Right", "tag=east"), 650, 320)
    assert not read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        alex = Own(q, "Alex", home=True)
        app = delayed_scribble(home, q, alex.cursor)
        right = app.new("Right", "tag=east")
        left = app.new("Left", "tag=west")
        assert place(q, left) == (120, 140) and place(q, right) == (650, 320), q.windows()
        for w in q.windows().values():
            assert w["home"] == w["opened_by"] == alex.who and w["output"] is None, w
    with home.session("forget") as q:
        assert "\twest\n" in read(path) and "\teast\n" in read(path)
        q.cmd("person", person(q, "Alex"), "forget")
        assert "\twest\n" not in read(path) and "\teast\n" not in read(path)
        home.offer(q, 0, Own(q, "Alex", home=True).cursor)


def test_reopen_tags_visibility(s):
    """A desktop that became more open while the app was starting
    cannot be chosen by a tag."""
    home = Reopening(s)
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("Front", "tag=one")
        q.cmd("send", app.new("Back", "tag=two"), "desktop", 2)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        app = delayed_scribble(home, q, 1)
        level(q, robin.cursor, "desktop", screen_name(q), 1, "nothing")
        app.new("Front", "tag=one")
        second = app.new("Back", "tag=two")
        assert q.windows()[second]["desktop"] == 1, q.windows()
        robin.cmd("desktop", 2)
        assert not robin.see()["windows"]


def test_reopen_tags_sharing(s):
    """What an admin kept back of the first window is so for all of its launch, and a
    companion undoes none of it, even if its number comes back first."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor, count=0)
        front = app.new("Front", "tag=one")
        back = app.new("Back", "tag=two")
        q.cmd("send", back, "desktop", 2)
        q.cmd("person", kim.who, "shared", back, "use")
        q.cmd("person", kim.who, "window", front, "nothing")
        assert "|nothing:n:Kim" in read(home.state)
        assert "\ttwo\n" in read(home.state + ".places")
    with home.session("again") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor)
        back = app.new("New", "tag=two")
        app.new("Another", "tag=one")
        assert q.windows()[back]["desktop"] == 2
        for w in q.windows().values():
            assert w["access"]["people"] == {str(kim.who): "nothing"}, w
        kim.cmd("desktop", 2)
        assert not kim.see()["windows"]
        q.cmd("set", "reopen", "off")
        assert not os.path.exists(home.state + ".places")


def test_reopen_tags_shared_one(s):
    """What was shared was one window. Those beside it stay as private as they were,
    whichever comes first, and also one that nobody knows."""
    home = Reopening(s)
    for turn, order in (("first", ("Note", "Letter")), ("again", ("Note", "Letter")), ("last", ("Letter", "Note"))):
        with home.session(turn) as q:
            alex, kim = Own(q, "Alex"), Own(q, "Kim")
            q.cmd("person", alex.who, "gives", "everyone", "nothing")
            app = delayed_scribble(home, q, alex.cursor, count=int(turn != "first"))
            windows = {title: app.new(title, "tag=" + title) for title in order}
            if turn == "first":
                q.cmd("person", kim.who, "shared", windows["Note"], "use")
            seen = lambda: [w["title"] for w in kim.see()["windows"]]
            assert seen() == ["Note"], (turn, seen(), read(home.state))
            app.new("Unknown", "tag=other")
            assert seen() == ["Note"], (turn, seen(), read(home.state))
            app.do("hide", "Unknown")


def test_reopen_tags_kept_back(s):
    """What was kept from somebody of a second window still is after a restart, and from
    the first moment. What was given of it is not: the number may be another document's."""
    home = Reopening(s)
    for turn, order in (("first", "abcde"), ("again", "edcba"), ("last", "caebd")):
        with home.session(turn) as q:
            alex, kim, sam = Own(q, "Alex"), Own(q, "Kim"), Own(q, "Sam")
            app = delayed_scribble(home, q, alex.cursor, count=int(turn != "first"))
            at = {which: app.new(which, "tag=" + which) for which in order}
            if turn == "first":
                q.cmd("person", "everyone", "shared", at["b"], "nothing")  # only Alex
                q.cmd("person", kim.who, "shared", at["c"], "nothing")
                q.cmd("person", sam.who, "window", at["d"], "see")
                q.cmd("person", kim.who, "shared", at["e"], "all")
            sees = lambda who: {w["title"] for w in who.see()["windows"]}
            assert sees(alex) == set("abcde"), (turn, sees(alex))
            assert sees(kim) == set("ade"), (turn, sees(kim), read(home.state + ".places"))
            assert sees(sam) == set("acde"), (turn, sees(sam), read(home.state + ".places"))
            now = {w["title"]: w for w in q.windows().values()}
            assert now["d"]["access"]["people"] == {str(sam.who): "see"}, (turn, now["d"])
            assert all("access" not in now[w] for w in "abce"), (turn, now)
            given = now["e"].get("shared", {"people": {}})["people"].get(str(kim.who), "")
            assert (given == "all") == (turn == "first"), (turn, now["e"])


def test_reopen_tags_kept_back_unread(s):
    """If it cannot be made out what was kept back, it is only for whoever opened it."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor, count=0)
        app.new("a", "tag=a")
        q.cmd("person", kim.who, "shared", app.new("b", "tag=b"), "see")
    assert "|~see:n:Kim\tb\n" in read(path), read(path)
    data = read(path).replace("~see:n:Kim", "~sew:n:Kim")
    with open(path, "w") as f:
        f.write(data)
    with home.session("again") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor)
        app.new("b", "tag=b")
        app.new("a", "tag=a")
        assert [w["title"] for w in kim.see()["windows"]] == ["a"], q.windows()


def test_reopen_tags_into_home(s):
    """An own screen may put a companion back in its opener's private Home."""
    home = Reopening(s)
    for turn in ("first", "again"):
        with home.session(turn) as q:
            alex = Own(q, "Alex", home=True)
            alex.cmd("desktop", 1)
            app = delayed_scribble(home, q, alex.cursor, count=int(turn == "again"))
            app.new("Public", "tag=one")
            back = app.new("Private", "tag=two")
            if turn == "first":
                q.cmd("send", back, "screen", f"home:{alex.who}")
            assert q.windows()[back]["home"] == alex.who, q.windows()


def test_reopen_tags_protocol(s):
    """Only the first pre-map call can supply a hint, within 128 printable bytes."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("First", "tag=one", "tag=ignored")
        app.new("Longest", "tag=" + "a" * 128)
        app.new("Longer", "tag=" + "b" * 129, "tag=replaced")
        app.new("Unicode", "tag=café")
        app.new("Empty", "tag=", "tag=also-ignored")
        app.new("Late")
        app.do("tag", "Late", "late")
        app.new("Dialog", "First", "tag=child")
    assert os.stat(path).st_mode & 0o777 == 0o600
    version, *lines = read(path).splitlines()
    assert version == "v1" and sorted(row.rsplit("\t", 1)[-1] for row in lines) == ["a" * 128, "one"], lines


def test_reopen_tags_record(s):
    """An entire offer for somebody else is still just printable tag text."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("First", "tag=one")
        q.cmd("send", app.new("Second", "tag=two"), "desktop", 3)
    record = "c:2|HEADLESS-1|2|30 90 310 220 0 0|notebook|~use:c:1"
    data = read(path).replace("\tone\n", f"\t{record}\n")
    with open(path, "w") as f:
        f.write(data)
    with home.session("waiting") as q:
        home.offer(q, 1)
    assert read(path) == data and record not in read(home.state)
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1)
        second = app.new("Second", "tag=two")
        w = q.windows()[second]
        assert w["desktop"] == 3 and "shared" not in w, w


def test_reopen_tags_damaged(s):
    """Missing, newer and partly valid companions leave the old offer usable."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        q.cmd("send", app.new("First", "tag=one"), "desktop", 2)
        q.cmd("send", app.new("Second", "tag=two"), "desktop", 3)
    good, places = read(home.state), read(path)
    assert "\ttwo\n" in places
    for case, contents in (("partial", places + "broken\n"), ("newer", "v2" + places[2:]), ("old", None)):
        with open(home.state, "w") as f:
            f.write(good)
        if contents is None:
            if os.path.exists(path):
                os.unlink(path)
        else:
            with open(path, "w") as f:
                f.write(contents)
            os.chmod(path, 0o600)
        with home.session(case) as q:
            app = delayed_scribble(home, q, 1)
            second = app.new("Second", "tag=two")
            assert q.windows()[second]["desktop"] == 2, (case, q.windows())
            home.offer(q, 0)


def test_reopen_tags_limit(s):
    """Even the last unanswered primary takes precedence over a second window."""
    home = Reopening(s)
    with open(home.state, "w") as f:
        for i in range(63):
            f.write(f"c:1|HEADLESS-1|1|20 80 300 200 0 0|waiting-{i}\n")
    os.chmod(home.state, 0o600)
    with home.session("full") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("First", "tag=one")
        app.new("Second", "tag=two")
    lines = read(home.state).splitlines()
    assert len(lines) == 64 and {line.split("|")[4] for line in lines} == (
        {"scribble"} | {f"waiting-{i}" for i in range(63)}), lines
    assert len(read(home.state + ".places").splitlines()[1:]) <= 1


def test_reopen_interrupted_launch(s):
    """A restart before the app shows anything leaves its place for another try."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    before = read(home.state)
    with home.session("waiting") as q:
        delayed_scribble(home, q, 1)
        assert not q.windows()
        home.offer(q, 0)  # the request is already in progress
    assert read(home.state) == before
    home.entry("scribble", "BACK")
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "BACK")["desktop"] == 2


def test_reopen_after_timeout(s):
    """A missed launch can be tried again from Apps. A late window gets no place."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    before = read(home.state)
    with home.session("waiting") as q:
        app = delayed_scribble(home, q, 1, app_id="scribble")
        home.offer(q, 0)
        time.sleep(30.1)  # lifetime of the launch and its token
        assert read(home.state) == before
        q.cmd("move", 1, 500, 300)
        assert not sheet(q)
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        w = app.new("late")
        assert q.windows()[w]["desktop"] == 1
        home.entry("scribble", "RETRY")
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "RETRY")["desktop"] == 2
        home.offer(q, 0)


def test_reopen_closed_to_starter(s):
    """An app that opens elsewhere counts once, where it actually opened."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "nothing")
        wid = app.new("elsewhere")
        assert q.windows()[wid]["desktop"] == 1
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "default")
        home.offer(q, 0, alex.cursor)
    lines = read(home.state).splitlines()
    assert len(lines) == 1 and lines[0].split("|")[2] == "1", lines


def test_reopen_admin_leaves(s):
    """An admin reopening another person's app may leave before it shows up."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        sam = Own(q, "Sam")
        q.cmd("person", sam.who, "admin", "on")
        app = delayed_scribble(home, q, sam.cursor)
        q.cmd("audience", sam.id, "end")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] == alex.who and w["desktop"] == 2, w
        assert not w["focused_by"] and "open_to" not in w, w
        home.offer(q, 0)


def test_reopen_after_leaving(s):
    """The person who asked a slow app to start leaves before it opens a window."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
        q.cmd("person", "everyone", "window", w, "nothing")
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        wid = app.new("afterwards")
        assert q.windows()[wid]["access"]["everyone"] == "nothing"
        w = q.windows()[wid]
        assert not w["focused_by"] and q.cursors()[1]["desktop"] == 1
        assert (w["opened_by"], w["desktop"]) == (alex.who, 2), w
        home.offer(q, 0)
    with home.session("third") as q:
        home.offer(q, 1, Own(q, "Alex").cursor)


def test_reopen_two_answers(s):
    """Both open the card. The same app is opened by hand, then both answer together."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        alex = Own(q, "Alex")
        home.launch(q, "notebook", alex.cursor)
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        home.offer(q, 3)
        q.cmd("key", 1, "Return")
        assert home.card(q)
        home.launch(q, "notebook", alex.cursor)
        assert ("notebook", "Opened") in home.card(q)[0]["Desktop 1"], sheet(q)
        home.offer(q, 1, alex.cursor)
        alex.cmd("key", "Return")
        assert home.card(q, alex.cursor)
        q.q.sock.sendall(f"key {alex.cursor} Return\nkey 1 Return\n".encode())
        assert all(json.loads(q.q.file.readline())["ok"] for _ in range(2))
        wait_for(lambda: len(q.windows()) >= 3, "both answers")
        settled(q)
        assert not sheet(q) and not sheet(q, alex.cursor)
        windows = [(w["app_id"], w["opened_by"] == alex.who, w["desktop"]) for w in q.windows().values()]
        assert sorted(windows) == [("notebook", True, 1), ("scribble", False, 1), ("scribble", True, 2)], windows
        home.offer(q, 0)


def test_reopen_two_owners(s):
    """Two people bring back the same app on different desktops. If one leaves
    with both launches pending, the late window still belongs to that person."""
    home = Reopening(s)
    with home.session("first") as q:
        for name, desk in (("Alex", 2), ("Robin", 3)):
            visitor = Own(q, name)
            window = home.launch(q, "scribble", visitor.cursor)
            q.cmd("send", window, "desktop", desk)
    with home.session("together") as q:
        robin, alex = Own(q, "Robin"), Own(q, "Alex")
        for visitor in (robin, alex):
            home.offer(q, 1, visitor.cursor)
            visitor.cmd("key", "Return")
            assert home.card(q, visitor.cursor)
        q.q.sock.sendall(f"key {robin.cursor} Return\nkey {alex.cursor} Return\n".encode())
        assert all(json.loads(q.q.file.readline())["ok"] for _ in range(2))
        wait_for(lambda: len(q.windows()) >= 2, "both windows")
        settled(q)
        windows = list(q.windows().values())
        assert len(windows) == 2 and {(w["opened_by"], w["desktop"]) for w in windows} == {
            (robin.who, 3), (alex.who, 2)}, windows
        assert not sheet(q, robin.cursor) and not sheet(q, alex.cursor)
        home.offer(q, 0)
    with home.session("leaving") as q:
        alex, robin = Own(q, "Alex"), Own(q, "Robin")
        first = delayed_scribble(home, q, alex.cursor)
        second = delayed_scribble(home, q, robin.cursor)
        q.cmd("audience", alex.id, "end")
        home.offer(q, 0)
        there = second.new("Robin's")
        late = first.new("Alex's")
        windows = q.windows()
        assert (windows[there]["opened_by"], windows[there]["desktop"]) == (robin.who, 3), windows
        assert (windows[late]["opened_by"], windows[late]["desktop"]) == (alex.who, 2), windows
        assert not windows[late]["focused_by"] and alex.cursor not in q.cursors()
        home.offer(q, 0)
    with home.session("last") as q:
        home.offer(q, 2)
        for name in ("Alex", "Robin"):
            home.offer(q, 1, Own(q, name).cursor)


def test_reopen_window_limit(s):
    """Only one of two alike windows was hidden. Its limit can still be undone in Qooers."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        first = home.launch(q, "scribble")
        second = home.launch(q, "scribble")
        q.cmd("send", second, "desktop", 2)
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        q.cmd("person", alex, "level", "box")
        q.cmd("person", alex, "window", second, "use")
        assert read(home.state) and "Robin" not in read(home.state)
        q.cmd("person", robin, "window", first, "nothing")
    saved = read(home.state)
    assert saved.count("|nothing:n:Robin") == 1 and "Alex" not in saved, saved
    with home.session("again", crash=True) as q:
        robin = Own(q, "Robin")
        home.offer(q, 2)
        home.back(q)
        wait_for(lambda: {w["desktop"] for w in q.windows().values()} == {1, 2}, "both places")
        windows = {w["desktop"]: w for w in q.windows().values()}
        assert windows[1]["access"]["people"] == {str(robin.who): "nothing"}, windows
        assert "access" not in windows[2] and not robin.see()["windows"], windows
        row = f"win-{windows[1]['id']}"
        rows = qooers(q, robin.who)
        assert rows[row]["label"] == "Nothing" and f"win-{windows[2]['id']}" not in rows, rows
        click_row(q, row)
        click_row(q, "pick-undo")
        wait_for(lambda: any(w.get("title") == "SCRIBBLE_MARKER" for w in robin.see()["windows"]),
                 "Robin to see it again")
        assert all("access" not in w for w in q.windows().values()), q.windows()
    assert read(home.state) and "Robin" not in read(home.state), read(home.state)
    with home.session("last") as q:
        home.offer(q, 2)
        home.back(q)
        wait_for(lambda: len(q.windows()) == 2, "both windows")
        assert all("access" not in w for w in q.windows().values()), q.windows()


def test_reopen_window_limit_locked(s):
    """A limit set while locked survives a crash alongside an unanswered offer."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        other = home.launch(q, "scribble")
        q.cmd("send", other, "desktop", 2)
        q.cmd("person", "new", text="Robin")
    with home.session("locked", crash=True, QOO_LOCK_PASSWORD="open sesame") as q:
        home.offer(q, 2)
        w = home.launch(q, "scribble")
        home.offer(q, 1)
        robin = person(q, "Robin")
        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        q.cmd("person", robin, "window", w, "nothing")
    with home.session("again") as q:
        home.offer(q, 2)
        home.back(q)
        wait_for(lambda: {w["desktop"] for w in q.windows().values()} == {1, 2}, "both places")
        windows = {w["desktop"]: w for w in q.windows().values()}
        assert windows[1]["access"]["people"] == {str(person(q, "Robin")): "nothing"}, windows
        assert "access" not in windows[2], windows


def test_reopen_window_limit_save_failed(s):
    """If the next save fails, an older, less restricted offer cannot come back."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        w = home.launch(q, "scribble")
        q.cmd("person", "everyone", "window", w, "see")
        assert "|see:*" in read(home.state)
        with open(home.state + ".new", "x"):
            q.cmd("person", "everyone", "window", w, "nothing")
            assert not os.path.exists(home.state)
    with home.session("again") as q:
        home.offer(q, 0)


def test_reopen_window_limit_account(s):
    """An account keeps its limit with a different login. Names cannot cross accounts."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "signed", "ts:8", "robin@example.com", "Robin")["person"]["id"]
        q.cmd("person", robin, "enter", "on")
        q.cmd("person", robin, "level", "all")
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        q.cmd("person", robin, "window", w, "box")
        q.cmd("person", alex, "window", w, "nothing")
    saved = read(home.state)
    assert "|box:a:ts:8" in saved and "Robin" not in saved and "|nothing:n:Alex" in saved, saved
    with home.session("again") as q:
        robin = q.cmd("person", "signed", "ts:8", "new@example.com", "Robin")["person"]["id"]
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["access"]["people"] == {str(robin): "box", str(person(q, "Alex")): "nothing"}, w
    with home.session("others") as q:
        for account, name in (("ts:9", "Robin"), ("ts:10", "Alex")):
            q.cmd("person", person(q, name), "forget")
            other = q.cmd("person", "signed", account, name.lower() + "@example.com", name)["person"]
            assert other["name"] == name, other
            q.cmd("person", other["id"], "enter", "on")
            q.cmd("person", other["id"], "level", "all")
        home.offer(q, 1)
        home.back(q)
        assert "access" not in titled(q, "SCRIBBLE_MARKER"), q.windows()


def test_reopen_window_limit_damaged(s):
    """Bad limits and grants do not cost a good window or its other limits."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        q.cmd("person", alex, "level", "use")
        q.cmd("person", "everyone", "window", w, "see")
        q.cmd("person", robin, "window", w, "nothing")
    saved = read(home.state)
    assert "|see:*" in saved and "|nothing:n:Robin" in saved, saved
    with open(home.state, "w") as f:
        f.write(saved.replace("|see:*", "|bad:n:Alex|all:n:Alex|use:n:Alex|see:*"))
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["access"]["everyone"] == "see", w
        assert w["access"]["people"][str(person(q, "Robin"))] == "nothing", w
        alex = Own(q, "Alex")
        seen, = alex.see()["windows"]
        assert seen["title"] == "SCRIBBLE_MARKER" and "use" not in seen, seen
        q.cmd("person", alex.who, "level", "nothing")
        assert not alex.see()["windows"]


def test_reopen_window_limit_changed(s):
    """A limit saved last time cannot give them more than they have now."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        q.cmd("person", robin, "window", w, "see")
    assert "|see:n:Robin" in read(home.state), read(home.state)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "nothing")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert not robin.see()["windows"], w
        assert robin.now()["home"] == robin.who, "with nothing shared left, they are at home"
        q.cmd("person", robin.who, "level", "all")
        robin.cmd("desktop", 1)
        seen, = robin.see()["windows"]
        assert seen["title"] == "SCRIBBLE_MARKER" and "use" not in seen, seen
        q.cmd("person", robin.who, "level", "nothing")
        assert not robin.see()["windows"], w
    with home.session("third") as q:
        robin = Own(q, "Robin", home=True)
        q.cmd("person", robin.who, "level", "all")
        robin.cmd("desktop", 1)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")
        assert w["access"]["people"][str(robin.who)] == "see", w


def test_reopen_window_limit_overlap(s):
    """The same limit for everyone and for one person still applies to that person."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("set", "people.level", "see")
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "all")
        w = home.launch(q, "scribble")
        q.cmd("person", "everyone", "window", w, "see")
        q.cmd("person", robin.who, "window", w, "see")
        assert refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")
    with home.session("again") as q:
        robin = Own(q, "Robin")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")


def test_reopen_window_limit_mixed(s):
    """One person's limit from last time does not keep a lower one for everybody off them."""
    home = Reopening(s)
    tried = lambda q, robin: q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER"))
    with home.session("first") as q:
        q.cmd("set", "people.level", "see")
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "all")
        w = home.launch(q, "scribble")
        q.cmd("person", robin.who, "window", w, "use")
    for name in ("second", "third"):
        with home.session(name) as q:
            robin = Own(q, "Robin")
            home.offer(q, 1)
            home.back(q)
            w = titled(q, "SCRIBBLE_MARKER")
            if name == "second":
                assert tried(q, robin)["ok"], w
                q.cmd("person", "everyone", "window", w["id"], "see")
            assert refused(tried(q, robin), "denied"), (name, w)
            if name == "third":  # (and the one of their own is still there under it)
                q.cmd("person", "everyone", "window", w["id"], "all")
                assert q.windows()[w["id"]]["access"]["people"][str(robin.who)] == "use", q.windows()


def test_reopen_window_limit_exception(s):
    """More than everybody has, and less than they have elsewhere, is still no more than that."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("set", "people.level", "see")
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "all")
        w = home.launch(q, "scribble")
        q.cmd("person", "everyone", "window", w, "see")
        q.cmd("person", robin.who, "window", w, "use")
    with home.session("again") as q:
        robin = Own(q, "Robin")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["access"]["people"] == {str(robin.who): "use"} and w["access"]["everyone"] == "default", w
        assert not refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")
        shut = robin.spot("SCRIBBLE_MARKER", -18, 14)
        assert refused(q.q.cmd("click", robin.cursor, *shut), "denied"), "it can be closed by who may only use it"


def test_reopen_window_limit_first_frame(s):
    """A viewer is already watching when the first window and its sibling appear."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        q.cmd("person", robin, "window", w, "nothing")
    with home.session("again") as q:
        robin = Own(q, "Robin")
        app = delayed_scribble(home, q, 1, app_id="scribble")
        viewer = watched(q, robin)

        def hidden():
            assert not robin.see()["windows"]
            assert not any(i["kind"] == "window" for i in robin.cmd("panel")["items"])

        def no_blue(pixels):
            assert b"\x99\x66\x33" not in pixels, "the program's blue surface reached Robin"

        try:
            no_blue(viewer.seen)
            for name in ("secret", "sibling"):
                with open(app.fifo, "w") as f:
                    f.write(f"new {name}\n")

                def appeared():
                    hidden()
                    return next((w for w in q.windows().values() if w["title"] == name), None)
                w = wait_for(appeared, name)
                viewer.follow(check=no_blue)
                hidden()
                assert w["access"]["people"] == {str(robin.who): "nothing"}, w
            q.cmd("person", robin.who, "window", w["id"], "default")
            wait_for(lambda: robin.see()["windows"], "the sibling to be visible")
            viewer.follow()
            assert b"\x99\x66\x33" in viewer.seen
        finally:
            viewer.close()


def test_reopen_extra_window(s):
    """Picking just one of two windows should leave the other place available."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1, 2, "scribble")
        w = app.new("first")
        assert q.windows()[w]["desktop"] == 1
        assert home.card(q)
        app.new("also")
        assert home.card(q), "the extra window from the first launch took the second offer"
        home.offer(q, 1)


def test_reopen_token_over_guess(s):
    """An app already running opens a window just before the requested one arrives."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 220, 170)
        q.cmd("send", w, "desktop", 2)
        q.cmd("person", "everyone", "window", w, "box")
    with home.session("again") as q:
        running = Told(q, 1, "scribble")
        running.new("existing")
        requested = delayed_scribble(home, q, 1)
        guess = running.new("other")
        assert q.windows()[guess]["desktop"] == 2
        assert q.windows()[guess]["access"]["everyone"] == "box"
        actual = requested.new("actual", "-", requested.token())
        assert q.windows()[actual]["desktop"] == 2, q.windows()[actual]
        assert place(q, actual) == (220, 170)
        assert q.windows()[guess]["desktop"] == 2
        for window in (guess, actual):
            assert q.windows()[window]["access"]["everyone"] == "box"
    assert read(home.state).count("|scribble|box:*\n") == 1, read(home.state)


def test_reopen_after_forgetting(s):
    """A new person with the same name cannot inherit a launch."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "forget")
        other = Own(q, "Alex")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert other.who != alex.who
        assert w["opened_by"] not in (alex.who, other.who) and w["desktop"] == 1, w
        home.offer(q, 0, other.cursor)
    assert not read(home.state), read(home.state)


def test_reopen_shown_out(s):
    """The window of somebody shown out gets no special placement or owner."""
    home = Reopening(s)
    with home.session("first") as q:
        who = q.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
        q.cmd("person", who, "enter", "on")
        q.cmd("person", who, "level", "all")
        screen = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=1200x760"))
        w = home.launch(q, "scribble", screen["cursor"])
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        who = q.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
        screen = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=1200x760"))
        app = delayed_scribble(home, q, screen["cursor"])
        q.cmd("person", who, "enter", "off")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] != who and w["desktop"] == 1, w
    assert not read(home.state), read(home.state)


def test_reopen_desktop_closed(s):
    """The person must still be allowed on the desktop when the app arrives."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "nothing")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] != alex.who and w["desktop"] == 1, w


def test_reopen_no_focus_after_leaving(s):
    """Even on the visible desktop, a departed person's launch takes nobody's focus."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        home.launch(q, "scribble", alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        focus = q.spawn_window(1, "foot -T staying sleep 60")["id"]
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("focus", 1, focus)
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] == alex.who and not w["focused_by"], w
        assert q.cursors()[1]["focus"] == focus


def test_reopen_by_hand(s):
    """One row for all, and each window counts. Opening one oneself takes it off the list."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        home.launch(q, "scribble")
        w = home.launch(q, "notebook")
        q.cmd("person", "everyone", "window", w, "see")
    with home.session("second") as q:
        for left, name in ((3, "scribble"), (2, "notebook"), (1, "scribble")):
            home.offer(q, left)
            w = home.launch(q, name)
            if name == "notebook":
                assert q.windows()[w]["access"]["everyone"] == "see"
        home.offer(q, 0)
        assert len(q.windows()) == 3


def test_reopen_two_of_one_and_terminals(s):
    """Two windows of an app were two, each in its place; and terminals are most of what
    some people have open. (From Apps, or with the shortcut. Not one that ran a command.)"""
    home = Reopening(s)
    places = lambda q: sorted((w["app_id"], w["desktop"], w["x"], w["y"]) for w in q.windows().values())
    with home.session("first") as q:
        at = iter(((1, 150, 120), (2, 320, 180), (1, 420, 140), (3, 90, 210)))

        def put_next(w):
            desktop, x, y = next(at)
            put(q, w, x, y)
            q.cmd("send", w, "desktop", desktop)
        put_next(home.launch(q, "scribble"))
        put_next(home.launch(q, "scribble"))
        put_next(home.launch(q, "Terminal"))
        before = set(q.windows())
        q.cmd("key", 1, "alt+Return")
        put_next(wait_for(lambda: set(q.windows()) - before, "a terminal").pop())
        was = places(q)
        q.spawn_window(1, "foot sleep 60")
    assert len(read(home.state).splitlines()) == 4, read(home.state)
    with home.session("second") as q:
        home.offer(q, 4)
        home.back(q)
        wait_for(lambda: len(q.windows()) == 4, "all four")
        wait_for(lambda: places(q) == was, f"each in its place: {was}")
        assert q.cursors()[1]["desktop"] == 1


def test_reopen_windows_of_one_program(s):
    """Many apps are one program however often they are started, and it does not say which
    start a window came of. Two people have three windows of it, and get them back.
    (Started plainly when it runs, it only comes forward. That start may be the later one.)"""
    home = Reopening(s)
    own = os.path.join(s.dir, "one.sock")
    program = os.path.join(s.dir, "scribble")
    with open(program, "w") as f:
        f.write(f"""#!/bin/sh
[ "$1" = new ] || {{ sleep 0.4; [ ! -S {own} ] || exit 0; }}
(flock 9; [ -S {own} ] || {{ foot --server={own} 9>&- & until [ -S {own} ]; do sleep 0.05; done; }}) 9>{own}.lock
unset XDG_ACTIVATION_TOKEN DESKTOP_STARTUP_ID
exec footclient -s {own} -a scribble sleep 60
""")
    os.chmod(program, 0o755)
    with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={program}\n"
                f"Actions=new-window;\n\n[Desktop Action new-window]\nName=New Window\nExec={program} new\n")

    def places(q, alex):
        return sorted((w["opened_by"] == alex.who, w["desktop"], w["x"], w["y"]) for w in q.windows().values())

    with home.session("first") as q:
        alex = Own(q, "Alex A")
        for cursor, desktop, x, y in ((1, 1, 150, 120), (alex.cursor, 2, 320, 180), (1, 3, 420, 140)):
            w = home.launch(q, "scribble", cursor)
            put(q, w, x, y)
            q.cmd("send", w, "desktop", desktop)
        windows = q.windows().values()
        assert len({w["pid"] for w in windows}) == 1, windows
        assert sorted(w["opened_by"] == alex.who for w in windows) == [False, False, True], windows
        was = places(q, alex)
    assert len(read(home.state).splitlines()) == 3, read(home.state)
    if os.path.exists(own):
        os.unlink(own)
    with home.session("second") as q:
        alex = Own(q, "Alex A")
        home.offer(q, 3)
        home.back(q, mine=True)
        wait_for(lambda: len(q.windows()) == 2, "two of them")
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        wait_for(lambda: len(q.windows()) == 3, "all three")
        time.sleep(0.5)
        assert places(q, alex) == was, (was, places(q, alex))


def test_reopen_after_a_crash(s):
    """Write only changes, a few seconds apart. A crash leaves an offer one can decline."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        w = home.launch(q, "scribble")
        first = wait_for(lambda: read(home.state), "a periodic save")
        stamp = os.stat(home.state).st_mtime_ns
        time.sleep(4.5)
        assert os.stat(home.state).st_mtime_ns == stamp
        put(q, w, 150, 130)
        put(q, w, 250, 150)
        assert read(home.state) == first
        wait_for(lambda: read(home.state) != first, "the new place to be saved")
    with home.session("second") as q:
        assert not q.windows()
        menu = home.offer(q, 1)
        q.cmd("click", 1, menu["x"] + menu["width"] - 28, menu["first_row_y"] + menu["row_height"] // 2)
        assert not q.windows()
        home.offer(q, 0)
    assert not os.path.exists(home.state)
    with home.session("third") as q:
        home.offer(q, 0)


def test_reopen_when_the_apps_go_first(s):
    """When a machine is turned off, the apps may be gone before qoo hears of it. Those are
    offered. One that was closed, with qoo going on for a while, is not."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
        wait_for(lambda: "scribble" in read(home.state), "it to be saved")
        os.kill(q.windows()[w]["pid"], signal.SIGKILL)
        wait_for(lambda: not q.windows(), "it to go")
        time.sleep(4.5)  # (as long as it takes until it is looked at again)
        assert "scribble" in read(home.state)
    with home.session("second", QOO_REOPEN_GONE_MS="300") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert q.windows()[w]["desktop"] == 2
        q.cmd("close", w)
        wait_for(lambda: not q.windows(), "it to be closed")
        wait_for(lambda: not os.path.exists(home.state), "it to be forgotten")
    with home.session("third") as q:
        home.offer(q, 0)


def test_reopen_named_account(s):
    """Offers follow the named account across a restart. Removing the account
    takes its unanswered offer away, even when the name is used again."""
    home = Reopening(s)

    def arrive(q, who):
        return shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=900x680"))["cursor"]

    with home.session("first") as q:
        q.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
        work = q.cmd("person", "named", "Studio")["person"]
        home.launch(q, "scribble")
        home.launch(q, "notebook", arrive(q, work["id"]))
    key = "a:" + work["account"] + "|"
    assert key in read(home.state) and "Studio" not in read(home.state)
    with home.session("return", asks=True) as q:
        who = person(q, "Studio")
        cursor = arrive(q, who)
        q.cmd("move", cursor, 300, 300)
        wait_for(lambda: home.card(q, cursor), "the named account's question")
        assert sheet(q, cursor)["title"] == "Welcome back, Studio"
        assert home.card(q, cursor) == ({"Desktop 1": [("notebook", "You")]}, ["Not now", "Open it"])
        time.sleep(0.6)
        pick(q, "answer", "Open it", cursor)
        assert titled(q, "NOTEBOOK_MARKER")["opened_by"] == who
        home.offer(q, 0, cursor)
        home.offer(q, 1)
    with home.session("remove") as q:
        home.offer(q, 2)
        q.cmd("launcher", 1, "close")
        q.cmd("person", person(q, "Studio"), "forget")
        other = q.cmd("person", "named", "Studio")["person"]
        assert other["account"] != work["account"]
        home.offer(q, 0, arrive(q, other["id"]))
        home.offer(q, 1)
        home.back(q)
        titled(q, "SCRIBBLE_MARKER")
        assert len(q.windows()) == 1, q.windows()
    assert key not in read(home.state), read(home.state)


def test_reopen_number_as_account_name(s):
    """An account whose name is a number is still distinct from a seat."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
        who = q.cmd("person", "named", "314")["person"]["id"]
        cursor = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=900x680"))["cursor"]
        home.launch(q, "scribble")
        home.launch(q, "notebook", cursor)
    with home.session("return", asks=True) as q:
        q.cmd("move", 1, 500, 400)
        assert ("notebook", "314") in home.card(q)[0]["Desktop 1"], home.card(q)
        q.cmd("key", 1, "Escape")
        who = person(q, "314")
        cursor = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=900x680"))["cursor"]
        q.cmd("move", cursor, 300, 300)
        wait_for(lambda: home.card(q, cursor), "the numbered account's question")
        assert sheet(q, cursor)["title"] == "Welcome back, 314", sheet(q, cursor)


def test_reopen_after_somebody_is_removed(s):
    """Who is taken away from the main screen takes along what they had open: the next
    one with that number is somebody else."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        home.launch(q, "notebook", q.new_cursor())
    good = read(home.state)
    assert "\nc:2|" in "\n" + good, good
    with home.session("second") as q:
        second = q.new_cursor()
        q.cmd("person", person(q, second), "admin", "off")
        home.offer(q, 1, second)
        home.offer(q, 2)
        q.cmd("launcher", 1, "close")
        q.cmd("cursor-remove", second)
        third = q.new_cursor()
        assert third == second, q.cursors()
        q.cmd("person", person(q, third), "admin", "off")
        home.offer(q, 0, third)
        home.offer(q, 1)
    assert read(home.state) == "".join(row for row in good.splitlines(True) if row.startswith("c:1|"))


def test_reopen_somebody_forgotten(s):
    """A line about somebody nobody here knows says nothing of what others had open."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    good = read(home.state)
    with open(home.state, "w") as f:
        f.write(good + good.replace("c:1|", "n:Unknown|") + good.replace("c:1|", "a:ts:99|"))
    with home.session("second") as q:
        home.offer(q, 1)
        assert "Ignoring an invalid file" not in read(q.log.name)
    assert read(home.state) == good


def test_reopen_people(s):
    """A person can come back with another cursor and another screen. Admins can have everybody's."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        alex = Own(q, "Alex A")
        alex.cmd("desktop", 2)
        w = home.launch(q, "notebook", alex.cursor)
        home.launch(q, "scribble", alex.cursor)
        assert q.windows()[w]["opened_by"] == alex.who and q.windows()[w]["desktop"] == 2
        q.cmd("audience", alex.id, "end")
        assert w in q.windows()
    with home.session("second") as q:
        robin = Own(q, "Robin")
        home.offer(q, 0, robin.cursor)
        share, agent = lend(q, "helper")
        cid = share["cursor"]
        offered = agent.cmd("launcher", cid, "open")["launcher"]["results"]
        assert not any(row.startswith("Reopen apps (") for row in offered), offered
        assert agent.cmd("launcher", cid, "close")["ok"]
        guest = Guest(q)
        assert guest.cursor and q.cmd("launcher", guest.cursor, "open")["launcher"] is None
        q.cmd("person", robin.who, "admin", "on")
        home.offer(q, 3, robin.cursor)
        home.offer(q, 3)
        home.back(q, mine=True)
        titled(q, "SCRIBBLE_MARKER")
        home.offer(q, 2)
        alex = Own(q, "Alex A", "640x480")
        alex.cmd("desktop", 1)
        level(q, alex.cursor, "desktop", screen_name(q), 2, "nothing")
        home.offer(q, 0, alex.cursor)
        level(q, alex.cursor, "desktop", screen_name(q), 2, "default")
        home.offer(q, 2, alex.cursor)
        home.back(q, alex.cursor)
        wait_for(lambda: len(q.windows()) == 3, "the same app for each person and another for Alex")
        theirs = [w for w in q.windows().values() if w["opened_by"] == alex.who]
        assert sorted((w["title"], w["desktop"]) for w in theirs) == [
            ("NOTEBOOK_MARKER", 2), ("SCRIBBLE_MARKER", 2)], theirs


def test_reopen_asks(s):
    """Whoever comes back after a restart is asked once, and sees what was open, where and
    whose. An admin can have everything back, and what somebody else had is still theirs."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-name", screen_name(q), 1, "Main")
        q.cmd("desktop-infinite", screen_name(q), 2, "on")
        home.launch(q, "scribble")
        w = home.launch(q, "notebook")
        q.cmd("send", w, "desktop", 2)
        alex = Own(q, "Alex")
        alex.cmd("desktop", 2)
        home.launch(q, "colours", alex.cursor)

    def press(q, name, cursor=1):
        time.sleep(0.6)
        pick(q, "answer", name, cursor)

    kept = read(home.state)
    with home.session("own", asks=True) as q:
        assert not sheet(q)
        q.cmd("move", 1, 500, 400)
        assert sheet(q)["title"] == "Welcome back", sheet(q)
        assert home.card(q) == ({"Main": [("scribble", "You")], "Desktop 2": [
            ("notebook", "You"), ("colours", "Alex")]}, ["Not now", "Only mine (2)", "Open everything (3)"])
        # Enter that was on its way is not an answer; nor is a press (see below).
        q.cmd("key", 1, "Return")
        assert home.card(q) and not q.windows()
        q.cmd("key", 1, "Down")
        now = sheet(q)
        assert now["rows"][now["selected"]]["id"] == "window-1"
        q.cmd("key", 1, "space")
        assert home.card(q) and not q.windows()
        press(q, "Only mine (2)")
        wait_for(lambda: len(q.windows()) == 2, "their own two")
        settled(q)
        assert sorted((w["title"], w["desktop"]) for w in q.windows().values()) == [
            ("NOTEBOOK_MARKER", 2), ("SCRIBBLE_MARKER", 1)]
        q.cmd("move", 1, 600, 500)
        assert not sheet(q)
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        # Alex is no admin, and is asked about the one that is theirs. They come by a phone,
        # where the first thing is a tap: it goes there and presses, all at once.
        alex = Own(q, "Alex", "390x750")
        phone = watched(q, alex)
        assert not sheet(q, alex.cursor)
        phone.pointer(60, 640, 1)
        phone.pointer(60, 640, 0)
        wait_for(lambda: home.card(q, alex.cursor), "the question")
        time.sleep(0.6)
        assert sheet(q, alex.cursor)["title"] == "Welcome back, Alex"
        assert home.card(q, alex.cursor) == ({"Desktop 2": [("colours", "You")]}, ["Not now", "Open it"])
        later = sheet_row(q, "answer", alex.cursor)["cells"][0]
        for pressed in (1, 0):
            phone.pointer(later["x"] + 20, later["y"] + later["height"] // 2, pressed)
        wait_for(lambda: not sheet(q, alex.cursor), "an answer by a tap")
        phone.close()
        alex.cmd("move", 320, 300)
        assert not sheet(q, alex.cursor)
        home.offer(q, 1, alex.cursor)
    assert read(home.state) == kept
    with home.session("everything", asks=True) as q:
        q.cmd("move", 1, 20, 700)
        q.cmd("button", 1, "left")
        assert home.card(q), sheet(q)
        robin = Own(q, "Robin")
        robin.cmd("move", 300, 300)
        assert not sheet(q, robin.cursor)  # (they had nothing open)
        alex = Own(q, "Alex")
        alex.cmd("move", 300, 300)
        assert home.card(q, alex.cursor)
        # One of them alone. The card stays, with everything where it was.
        time.sleep(0.6)
        before = sheet(q)
        click_row(q, "window-2")
        w = titled(q, "NOTEBOOK_MARKER")
        settled(q)
        assert w["desktop"] == 2 and len(q.windows()) == 1, q.windows()
        assert home.card(q) == ({"Main": [("scribble", "You")], "Desktop 2": [
            ("notebook", "Opened"), ("colours", "Alex")]}, ["Not now", "Only mine (1)", "Open everything (2)"])
        assert [row["y"] for row in sheet(q)["rows"]] == [row["y"] for row in before["rows"]]
        press(q, "Open everything (2)")
        wait_for(lambda: len(q.windows()) == 3, "everything")
        settled(q)
        assert not sheet(q, alex.cursor)  # (there is nothing left to ask)
        theirs = next(w for w in q.windows().values() if w["title"] == "COLOURS_MARKER")
        assert theirs["opened_by"] == alex.who and theirs["desktop"] == 2, theirs
        home.offer(q, 0)
    assert read(home.state) == kept
    # Many of them, on a phone that is held sideways: the buttons are there all the same.
    with open(home.state, "w") as f:
        f.write("".join(f"c:1|HEADLESS-1|{desk}|{40 * n} 60 500 380 0 0|scribble\n" for desk in (1, 2, 3)
                        for n in range(6)) + kept)
    with home.session("many", asks=True) as q:
        robin = Own(q, "Robin", "700x330")
        q.cmd("person", robin.who, "admin", "on")
        robin.cmd("move", 5, 300)
        menu, last = sheet(q, robin.cursor), sheet_row(q, "window-21", robin.cursor)
        foot = sheet_row(q, "answer", robin.cursor)
        assert foot["visible"] and not last["visible"] and foot["y"] + foot["height"] <= 330, menu
        assert [cell["name"] for cell in foot["cells"]] == ["Not now", "Open all (21)"], foot
        time.sleep(0.6)
        for _ in range(21):
            robin.cmd("key", "Down")
        last = sheet_row(q, "window-21", robin.cursor)
        assert last["visible"] and last["y"] + last["height"] <= foot["y"], (last, foot)
        assert sheet_row(q, "answer", robin.cursor)["y"] == foot["y"]
        pick(q, "answer", "Not now", robin.cursor)
        assert not sheet(q, robin.cursor) and not q.windows()
    with open(home.state, "w") as f:
        f.write(kept)
    with home.session("told", asks=True) as q:
        # Somebody at the main screen may not see everything: it is not said there what others had.
        q.cmd("cursor-new")
        q.cmd("person", person(q, 2), "admin", "off")
        q.cmd("move", 1, 500, 400)
        assert home.card(q)[0] == {"Main": [("scribble", "You")], "Desktop 2": [("notebook", "You")]}
        assert any(row["label"] == "And 1 that others had open" for row in sheet(q)["rows"]), sheet(q)
    with home.session("passed", asks=True) as q:
        # An admin may pass over everything, but not for the others.
        q.cmd("move", 1, 500, 400)
        q.cmd("key", 1, "Escape")
        home.offer(q, 3)
        q.cmd("key", 1, "Delete")
        home.offer(q, 0)
        home.offer(q, 1, Own(q, "Alex").cursor)
        q.cmd("sheet", 1, "settings", "general")
        assert sheet_row(q, "reopen")["pick"] == "Ask", sheet_row(q, "reopen")
        pick(q, "reopen", "In Apps")
        assert q.cmd("settings")["settings"]["reopen"] == "apps"
    with home.session("apps", asks=True) as q:
        alex = Own(q, "Alex")
        alex.cmd("move", 300, 300)
        assert not sheet(q, alex.cursor)
        home.offer(q, 1, alex.cursor)


def test_reopen_card_follows(s):
    """The desktops change while somebody looks at what was open: the card says where
    everything is by now, and its rows stay in the order that they were in."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        for desktop, name in ((1, "Main"), (2, "Work"), (3, "Play")):
            q.cmd("desktop-name", out, desktop, name)
        for app, desktop in (("scribble", 1), ("notebook", 2), ("colours", 2), ("scribble", 3)):
            w = home.launch(q, app)
            q.cmd("send", w, "desktop", desktop)
    with home.session("again", asks=True) as q:
        q.cmd("move", 1, 500, 400)
        desks = lambda: home.card(q)[0]
        ids = lambda: [row["id"] for row in sheet(q)["rows"] if row["id"].startswith("window-")]
        assert desks() == {"Main": [("scribble", "You")], "Work": [("colours", "You"), ("notebook", "You")],
                           "Play": [("scribble", "You")]}
        order = ids()
        q.cmd("desktop-name", out, 2, "Sketches")
        assert list(desks()) == ["Main", "Sketches", "Play"], desks()
        # What has been opened goes with what else was there.
        time.sleep(0.6)
        click_row(q, "window-2")
        assert titled(q, "COLOURS_MARKER")["desktop"] == 2
        settled(q)
        q.cmd("desktop-name", out, 2, "Work")
        assert desks()["Work"] == [("colours", "Opened"), ("notebook", "You")], desks()
        # A desktop of which everything has been opened keeps the name it had, and is not
        # taken for the one that has its number now.
        click_row(q, "window-1")
        titled(q, "SCRIBBLE_MARKER")
        settled(q)
        q.cmd("desktop-remove", out, 1)
        assert desks() == {"Main": [("scribble", "Opened")], "Work": [("colours", "Opened"), ("notebook", "You")],
                           "Play": [("scribble", "You")]}, desks()
        assert ids() == order
        q.cmd("key", 1, "Escape")
        assert not sheet(q)


def test_reopen_signed_in(s):
    """The offer survives another person's session and follows the account when the login changes."""
    home = Reopening(s)

    def sign_in(q, login):
        who = q.cmd("person", "signed", "owner", "ts:7", login, "Sam")["person"]
        return shared_start(q, q.cmd("audience", "new", f"person={who['id']}", "screen=390x750"))["cursor"]

    with home.session("first") as q:
        cursor = sign_in(q, "sam@example.com")
        home.launch(q, "scribble", cursor)
    saved = read(home.state)
    assert "a:ts:7|" in saved and "example.com" not in saved and "Sam" not in saved, saved
    with home.session("another") as q:
        home.offer(q, 1)
        home.launch(q, "colours", Own(q, "Robin").cursor)
    with home.session("again") as q:
        cursor = sign_in(q, "new@example.com")
        home.offer(q, 2, cursor)
        q.cmd("key", cursor, "Delete")
        home.offer(q, 0, cursor)
        assert not q.windows()
        robin = Own(q, "Robin")
        home.offer(q, 1, robin.cursor)
        home.back(q, robin.cursor)
        titled(q, "COLOURS_MARKER")


def test_reopen_setting_and_lock(s):
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    with home.session("second", QOO_LOCK_PASSWORD="open sesame") as q:
        home.offer(q, 1)
        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        assert not sheet(q) and not q.cmd("launcher", 1, "open")["launcher"]
        q.cmd("key", 1, "Return")
        assert not q.windows() and not q.notifications()
        q.type(1, "open sesame\n")
        assert not q.cmd("locked")["locked"]
        home.offer(q, 1)
        q.cmd("key", 1, "Escape")
        q.cmd("sheet", 1, "settings", "general")
        row = sheet_row(q, "reopen")
        assert row["label"] == "Reopen apps" and row["pick"] == "Ask", row
        pick(q, "reopen", "Off")
        assert sheet_row(q, "reopen")["pick"] == "Off"
        q.cmd("sheet", 1, "close")
        home.offer(q, 0)
        home.launch(q, "notebook")
    assert not os.path.exists(home.state)
    with home.session("off") as q:
        assert q.cmd("settings")["settings"]["reopen"] == "off"
        home.offer(q, 0)
        q.cmd("set", "reopen", "on")
        home.launch(q, "colours")
    with home.session("on") as q:
        home.offer(q, 1)


def test_reopen_damaged(s):
    """Reject the whole file, even when the first line on its own would do."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    good = read(home.state)
    assert good.endswith("\n")
    for name, data, mode in (("truncated", good[:-1], 0o600),
                             ("extra", good + "bad\n", 0o600),
                             ("foreign", good.replace("c:1|", "z:1|"), 0o600),
                             ("invalid", good.replace("scribble", "../scribble"), 0o600),
                             ("large", good + "x" * 1000000, 0o600),
                             ("permissions", good, 0o644)):
        with open(home.state, "w") as f:
            f.write(data)
        os.chmod(home.state, mode)
        with home.session(name) as q:
            home.offer(q, 0)
            assert not q.windows() and not q.notifications()
            lines = [line for line in read(q.log.name).splitlines() if "reopen.c:" in line and "ERROR" in line]
            assert len(lines) == 1, lines
