"""Clipboard ownership, pasting and transfers."""
import json
import os
import re
import signal
import subprocess
import time

from support import (
    qooctl, wait_for, read, expect_file, inside, sheet, Reopening, ask_as, take, at_once, lend,
    screen_name, Told, titled, refused, no_admin, level, Own, watched,
)


def test_each_cursor_has_its_own_clipboard(s):
    """Copy and paste work between apps, and each cursor carries its own
    clipboard: what one copies never replaces what the other copied."""
    a, b, c = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "c.txt"))
    two = s.new_cursor()
    s.cmd("move", 1, 380, 230)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1150, 230)
    win_b = s.terminal(two, b)
    s.cmd("move", 1, 700, 650)
    win_c = s.terminal(1, c)
    time.sleep(0.5)

    def copy_first_word(cursor, window):
        content = s.windows()[window["id"]]["content"]
        s.cmd("move", cursor, content["x"] + 12, content["y"] + 8)
        s.cmd("button", cursor, "left")
        s.cmd("button", cursor, "left")  # double click selects the word
        s.cmd("key", cursor, "ctrl+shift+c")

    def paste(cursor, window):
        s.click_window(cursor, window["id"], 300, 200)
        s.cmd("key", cursor, "ctrl+shift+v")
        s.type(cursor, "\n")

    s.click_window(1, win_a["id"], 300, 200)
    s.type(1, "alpha\n")
    s.type(two, "bravo\n")
    expect_file(a, "alpha\n")
    expect_file(b, "bravo\n")
    copy_first_word(1, win_a)
    copy_first_word(two, win_b)
    time.sleep(0.2)

    paste(1, win_c)                      # cursor 1's clipboard, in another app
    expect_file(c, "alpha\n")
    paste(two, win_c)                    # same app, other cursor: its own clipboard
    expect_file(c, "alpha\nbravo\n")
    paste(1, win_c)                      # and cursor 1 still has what it copied
    expect_file(c, "alpha\nbravo\nalpha\n")
    s.alive()


def test_two_people_copy_in_one_app(s):
    """An app that has copied something pastes that by itself, whatever it is offered. Who
    types there next pastes their own all the same, and the first one's stays as it was."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 1150, 620)
    path = os.path.join(s.dir, "n.txt")
    open(path, "w").write("x\n")
    w = s.spawn_window(1, "mousepad --disable-server " + path)["id"]
    time.sleep(0.8)

    def write(cursor, *keys):
        s.click_window(cursor, w, 300, 200)
        for key in keys:
            time.sleep(0.05)
            s.cmd("key", cursor, key)

    def has(cursor, words):
        reply = s.q.cmd("clip", cursor)
        assert (reply["text"] == words) if words else not reply["ok"], (cursor, words, reply)

    def text(words):
        time.sleep(0.6)  # (it is still at the paste; and two clicks are not to be a double one)
        write(1, "ctrl+s")
        try:
            wait_for(lambda: open(path).read().strip() == words, "it to be saved")
        except AssertionError:
            raise AssertionError(f"{open(path).read()!r}, not {words!r}")

    for mine, theirs in (("alpha", "bravo"), ("gamma", "")):  # (new words, so that we wait for these)
        s.cmd("clip", two, "set", text=theirs)
        write(1, "ctrl+a")
        s.type(1, mine)
        write(1, "ctrl+a", "ctrl+c")
        wait_for(lambda: s.q.cmd("clip", 1).get("text") == mine, "it to be copied")
        s.cmd("move", two, *inside(s, w, 200, 150))
        write(two, "ctrl+End", "ctrl+v")
        text(mine + theirs)
        has(1, mine)
        has(two, theirs)
        write(1, "ctrl+End", "ctrl+v")  # and back: the first one's own again
        text(mine + theirs + mine)
        s.cmd("move", two, 1150, 620)
    s.alive()


def test_primary(s):
    """Pre-reading, handoff, a late answer to a release, and loss of access."""
    two = s.new_cursor("Alex")
    no_admin(s, 1)
    s.cmd("move", 1, 320, 300)
    left = Told(s, 1)
    a = left.new("first")
    s.cmd("move", two, 1250, 600)
    right = Told(s, two)
    b = right.new("second")

    def middle(c, app, w, expected):
        app.listen()
        s.cmd("move", c, *inside(s, w, 50, 60))
        s.cmd("button", c, "middle")
        wait_for(lambda: app.heard("middle"), "a middle press")
        assert app.heard("middle") == ["middle " + expected], app.heard("middle")

    s.cmd("clip", 1, "set", text="ordinary")
    s.click_window(1, a)
    left.do("remember", "first")
    s.cmd("focus", two, a)
    s.cmd("key", two, "b")
    left.do("selected", "first", "alpha")  # cursor 1's release, before Alex typed
    s.cmd("move", two, *inside(s, a, 55, 65))
    wait_for(lambda: left.heard("sending-primary"), "a held copy")
    s.cmd("key", two, "d")
    assert not left.heard("cancel-primary")
    middle(two, left, a, "nothing")
    assert left.heard("cancel-primary") == ["cancel-primary alpha"]
    middle(1, right, b, "alpha")
    s.click_window(two, b)
    right.do("select", "second", "bravo")
    middle(two, left, a, "bravo")
    middle(1, left, a, "alpha")
    assert s.cmd("clip", 1)["text"] == "ordinary"

    # A new selection also takes over a native highlight. Keep the first
    # one for its owner. Reading a different cursor's clipboard is unrelated.
    s.click_window(1, a)
    left.do("select", "first", "before")
    s.cmd("focus", two, a)
    s.cmd("key", two, "z")
    time.sleep(0.2)
    left.do("select", "first", "after")
    assert "cancel-primary before" in left.heard("cancel-primary")
    middle(1, right, b, "before")
    middle(two, right, b, "after")
    right.do("paste", "second")
    assert right.heard("pasted") == ["pasted nothing"]
    s.cmd("focus", 1, b)
    s.cmd("key", 1, "ctrl+v")
    right.do("paste", "second")
    assert right.heard("pasted") == ["pasted ordinary"]

    # The serial of an earlier clear cannot remove the new selection.
    s.click_window(1, a)
    left.do("remember", "first")
    s.cmd("key", 1, "j")
    left.do("select", "first", "new")
    left.do("selected", "first")
    middle(1, right, b, "new")
    level(s, 1, "window", a, "nothing")
    middle(1, right, b, "nothing")
    assert s.cmd("clip", 1)["text"] == "ordinary"
    level(s, 1, "window", a, "all")
    middle(1, right, b, "nothing")
    s.cmd("lock")
    s.type(1, "open sesame\n")
    middle(two, right, b, "nothing")
    s.alive()


test_primary.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_an_agents_program_and_what_is_selected(s):
    """What a person has selected reaches an agent's program when they press the middle
    button in it, and by nothing else that they or the agent do."""
    s.cmd("move", 1, 320, 300)
    mine = Told(s, 1)
    m = mine.new("mine")
    s.click_window(1, m)
    mine.do("select", "mine", "secret")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 1250, 600)
    its = Told(s, cid, "its", agent)
    w = its.new("its")

    def middle(cursor, app, window, by=s):
        app.listen()
        by.cmd("move", cursor, *inside(s, window, 50, 60))
        by.cmd("button", cursor, "middle")
        wait_for(lambda: app.heard("middle"), "a middle press")
        return app.heard("middle")[0].split(" ", 1)[1]

    # They look in, click and type there.
    its.listen()
    s.cmd("move", 1, *inside(s, w, 60, 60))
    s.cmd("button", 1, "left")
    s.cmd("key", 1, "a")
    wait_for(lambda: s.cursors()[1]["focus"] == w, "the person to be in it")
    time.sleep(0.3)
    assert "primary offered" not in its.heard("primary"), its.heard("primary")
    # The agent presses the button: it has selected nothing.
    assert middle(cid, its, w, agent) == "nothing"
    assert "primary offered" not in its.heard("primary") and not mine.heard("sending-primary")
    # They do.
    assert middle(1, its, w) == "secret"
    # That was for this once: the agent, right after, has none of it.
    assert middle(cid, its, w, agent) == "nothing"
    # What the agent selects is its own, and theirs is still theirs.
    its.do("select", "its", "agents")
    assert middle(cid, its, w, agent) == "agents"
    assert middle(1, mine, m) == "secret"
    s.alive()


def test_middle_click_in_terminals(s):
    """Two real native selections. Pasting one leaves the other available."""
    two = s.new_cursor()
    files = [os.path.join(s.dir, name) for name in ("first.txt", "second.txt", "out.txt")]
    ids = []
    for c, x, y, path in zip((1, two, 1), (380, 1150, 700), (230, 230, 650), files):
        s.cmd("move", c, x, y)
        ids.append(s.terminal(c, path)["id"])
    time.sleep(0.5)
    for c, w, text, path in zip((1, two), ids, ("alpha", "bravo"), files):
        s.click_window(c, w, 300, 200)
        s.type(c, text + "\n")
        expect_file(path, text + "\n")
        time.sleep(0.1)
        s.cmd("move", c, *inside(s, w, 12, 8))
        s.cmd("button", c, "left")
        s.cmd("button", c, "left")
    expected = ""
    for c, text in ((1, "alpha"), (two, "bravo"), (1, "alpha")):
        s.cmd("move", c, *inside(s, ids[2], 300, 200))
        s.cmd("button", c, "middle")
        time.sleep(0.2)
        s.type(c, "\n")
        expected += text + "\n"
        expect_file(files[2], expected)


def test_middle_click_in_one_editor(s):
    """The app's cached selection must yield on a middle press by somebody else."""
    two = s.new_cursor()
    s.cmd("move", 1, 390, 300)
    path = os.path.join(s.dir, "edit.txt")
    open(path, "w").write("alpha")
    # (GNOME has had it switched off since 50: this editor has settings of its own.)
    kept = os.path.join(s.dir, "gtk", "glib-2.0", "settings")
    os.makedirs(kept)
    with open(os.path.join(kept, "keyfile"), "w") as f:
        f.write("[org/gnome/desktop/interface]\ngtk-enable-primary-paste=true\n")
    w = s.spawn_window(1, f"env GSETTINGS_BACKEND=keyfile XDG_CONFIG_HOME={s.dir}/gtk mousepad --disable-server {path}")["id"]
    s.cmd("move", two, 1250, 600)
    source = Told(s, two)
    b = source.new("from")
    s.click_window(two, b)
    source.do("select", "from", "bravo")
    time.sleep(0.8)
    s.click_window(1, w, 200, 150)
    s.cmd("key", 1, "ctrl+a")
    time.sleep(0.2)
    s.cmd("move", two, *inside(s, w, 200, 150))
    time.sleep(0.3)
    s.cmd("button", two, "middle")
    time.sleep(0.6)
    s.cmd("key", two, "ctrl+s")
    wait_for(lambda: open(path).read().strip() == "alphabravo", "only Alex's primary pasted")
    s.cmd("move", 1, *inside(s, b, 50, 50))
    source.listen()
    s.cmd("button", 1, "middle")
    wait_for(lambda: "middle alpha" in source.heard("middle"), "the editor selection held for cursor 1")
    s.alive()


def test_copy_then_close_the_editor(s):
    """Only one cursor ever goes into the editor. Paste in a terminal after it exits."""
    path, out = (os.path.join(s.dir, name) for name in ("source.txt", "pasted"))
    with open(path, "w") as f:
        f.write("afterwards")
    s.cmd("move", 1, 380, 320)
    w = s.spawn_window(1, f"mousepad --disable-server {path}")["id"]
    time.sleep(0.8)
    s.click_window(1, w, 200, 150)
    s.cmd("key", 1, "ctrl+a")
    s.cmd("key", 1, "ctrl+c")
    # Do not read the clipboard here. No paste or change of hands starts the save.
    time.sleep(0.4)
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "the editor to close")
    dest = s.terminal(1, out)
    wait_for(lambda: os.path.exists(out), "the terminal")
    s.click_window(1, dest["id"], 100, 100)
    s.cmd("key", 1, "ctrl+shift+v")
    time.sleep(0.2)
    s.type(1, "\n")
    wait_for(lambda: read(out).strip() == "afterwards", "a real paste")
    s.alive()


def test_keep_copy_when_the_writer_exits(s):
    """Explicit copy. The writer supplies all bytes and exits before the keeper can read."""
    s.cmd("move", 1, 350, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "complete", "text/plain,UTF8_STRING", "once")
    wait_for(lambda: app.heard("asked-for"), "the keeper to request text")
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        time.sleep(0.5)
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    wait_for(lambda: w not in s.windows(), "the writer to exit")
    got = s.q.cmd("clip", 1)
    assert got == {"ok": True, "text": "complete"}, got
    target = Told(s, 1)
    dest = target.new("to")
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    offered = set(target.said())
    assert {"offered text/plain", "offered UTF8_STRING"} <= offered, offered
    for kind in ("text/plain", "UTF8_STRING"):
        target.do("paste", "to", kind)
        assert target.heard("pasted") == ["pasted complete"], kind
    s.alive()


def test_clipboard_at_restart(s):
    """An active clipboard read may not delay shutdown or reappear in a new session."""
    home = Reopening(s)
    with home.session("first") as q:
        app = Told(q, 1)
        w = app.new("from")
        q.cmd("focus", 1, w)
        q.cmd("key", 1, "ctrl+c")
        app.do("copy", "from", "complete", "text/plain,text/html", "stall-html")
        wait_for(lambda: app.heard("stalled") == ["stalled text/html"], "HTML pending")
    assert q.proc.returncode == 0, q.proc.returncode
    with home.session("again") as q:
        got = q.q.cmd("clip", 1)
        assert got["ok"] is False, got
        q.cmd("clip", 1, "set", text="fresh")
        assert q.cmd("clip", 1)["text"] == "fresh"


def test_copy_outlives_its_source(s):
    """Keep the last copy, with its formats, even in a target already typing."""
    s.cmd("move", 1, 1100, 500)
    other = Told(s, 1)
    dest = other.new("to")
    s.cmd("move", 1, 320, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("copy", "from", "incidental")
    assert not app.heard("asked-for")
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "old")
    wait_for(lambda: app.heard("asked-for"), "the first copy")
    assert "let-go old" not in app.heard("let-go")
    s.click_window(1, w, 80, 80)
    app.do("copy", "from", "last", "text/plain,text/html,PRIVATE,application/pdf,image/png,"
           "text/uri-list,x-special/gnome-copied-files,text/html,UTF8_STRING")
    wait_for(lambda: "asked-for x-special/gnome-copied-files" in app.heard("asked-for"), "file lists")
    assert app.heard("asked-for") == ["asked-for UTF8_STRING", "asked-for text/html",
                                     "asked-for text/uri-list", "asked-for x-special/gnome-copied-files"]
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    assert "let-go last" not in app.heard("let-go")
    os.kill(s.windows()[w]["pid"], signal.SIGTERM)
    wait_for(lambda: w not in s.windows(), "the source to exit")
    other.do("env", "WAYLAND_DISPLAY")  # dispatch the replacement offer
    for kind, value in (("text/plain", "last"), ("text/html", "html last"), ("PRIVATE", "nothing"),
                        ("application/pdf", "nothing"), ("image/png", "nothing"),
                        ("text/uri-list", "last"), ("x-special/gnome-copied-files", "last")):
        other.do("paste", "to", kind)
        assert other.heard("pasted") == ["pasted " + value]
    s.cmd("clip", 1, "set", text="")
    assert not s.q.cmd("clip", 1)["ok"]
    s.alive()


def test_not_everything_is_read_of_each_copy(s):
    """Of each copy only what is most used, in case the app goes. The rest when somebody
    else comes there, and nothing twice."""
    s.cmd("move", 1, 350, 300)
    app = Told(s, 1)
    w = app.new("from")
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1500, 800)
    s.cmd("focus", 1, w)

    def asked(kinds, words="words"):
        s.cmd("key", 1, "ctrl+c")
        app.do("copy", "from", words, kinds)
        time.sleep(0.4)
        return [line.split()[1] for line in app.heard("asked-for")]

    assert asked("image/png,application/x-doc,image/svg") == ["image/png"]
    assert asked("application/x-doc,image/svg") == []
    # The process ID tells LibreOffice to paste its own most recent copy.
    # Keep the document formats, never this claim of ownership.
    marker = "application/x-libreoffice-internal-id-123"
    assert asked(f"text/html,image/png,{marker},application/x-doc,text/plain") == ["text/plain", "text/html"]
    app.listen()
    s.cmd("move", two, *inside(s, w, 60, 60))
    wait_for(lambda: "asked-for application/x-doc" in app.heard("asked-for"), "the rest of it")
    assert [line.split()[1] for line in app.heard("asked-for")] == ["image/png", "application/x-doc"]
    # They type there: it is held, and the first has all of it once the app has gone.
    s.cmd("button", two, "left")
    s.cmd("key", two, "a")
    wait_for(lambda: "let-go words" in app.heard("let-go"), "the app to be told")
    s.cmd("move", 1, 1100, 500)
    other = Told(s, 1)
    b = other.new("to")
    s.click_window(1, b)
    other.do("paste", "to", marker)
    assert other.heard("pasted") == ["pasted nothing"]
    for kind in ("text/plain", "application/x-doc", "text/html"):
        other.do("paste", "to", kind)
        assert len(other.heard("pasted")) == 1 and "words" in other.heard("pasted")[0], (kind, other.heard("pasted"))
    s.alive()


def test_copy_while_the_first_never_answers(s):
    """An app that does not say what it has copied holds up neither a paste nor the next
    copy. If it goes in the middle, what had been read by then is there and nothing half."""
    s.cmd("move", 1, 1100, 500)
    target = Told(s, 1)
    dest = target.new("to")
    s.cmd("move", 1, 320, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    start = time.monotonic()
    app.do("copy", "from", "native", "text/plain,text/html", "stall")
    wait_for(lambda: app.heard("stalled"), "the unanswered request")
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    target.do("paste", "to")
    assert target.heard("pasted") == ["pasted native"]
    assert "asked-for text/html" not in app.heard("asked-for")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "replacement")
    wait_for(lambda: app.heard("asked-for"), "the replacement to be read")
    app.do("rest", "from", "-late")
    assert app.heard("nobody") == ["nobody reads"]
    assert time.monotonic() - start < 2.5  # shorter than KEEP_MS
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "next", "text/plain,text/html", "stall-html")
    wait_for(lambda: app.heard("stalled") == ["stalled text/html"], "text done, HTML pending")
    os.kill(s.windows()[w]["pid"], signal.SIGTERM)
    wait_for(lambda: w not in s.windows(), "the writer to go away during the transfer")
    assert s.cmd("clip", 1)["text"] == "next"
    s.cmd("focus", 1, dest)
    s.cmd("key", 1, "a")
    target.do("paste", "to", "text/html")
    assert target.heard("pasted") == ["pasted nothing"]
    s.alive()


def test_what_is_not_saved(s):
    """Clear, replacement and withdrawal during a read. Nothing hinted is requested."""
    s.cmd("move", 1, 350, 300)
    app = Told(s, 1)
    w = app.new("from")
    s.cmd("focus", 1, w)
    empty = lambda: not s.q.cmd("clip", 1)["ok"]
    s.cmd("key", 1, "ctrl+c")
    app.do("remember", "from")
    app.do("later", "from", "first")
    wait_for(lambda: app.heard("asked-for"), "the app to be asked")
    app.do("later", "from")
    assert empty()
    for replace in (True, False):
        app.do("slowly", "from")
        s.cmd("key", 1, "ctrl+c")
        app.do("copy", "from", "half")
        wait_for(lambda: app.heard("sending"), "a read in progress")
        if replace:
            s.cmd("clip", 1, "set", text="instead")
        else:
            app.do("withdraw", "from")
        app.do("rest", "from", "-late")
        assert app.heard("nobody") == ["nobody reads"]
        if replace:
            assert s.cmd("clip", 1)["text"] == "instead"
        else:
            assert empty()
    app.do("quickly", "from")
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1500, 800)
    s.cmd("clip", two, "set", text="other")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "ctrl+c")
    app.do("copy", "from", "marked", "text/plain,x-kde-passwordManagerHint")
    s.cmd("move", two, *inside(s, w, 60, 60))
    time.sleep(0.2)
    assert not app.heard("asked-for", "let-go")
    s.cmd("button", two, "left")
    wait_for(lambda: "let-go marked" in app.heard("let-go"), "the native copy to be dropped")
    assert not app.heard("asked-for") and empty()
    app.do("paste", "from")
    assert app.heard("pasted") == ["pasted other"]
    s.alive()


def test_no_extra_read_through_a_door(s):
    """A person's copy in an agent's app and the agent's in an ordinary app."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    w = app.new("ordinary")
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 1200, 500)
    its = Told(s, cid, "its", agent)
    a = its.new("its")
    # Each cursor leaves its own app before the other goes there.
    s.cmd("move", cid, 1550, 850)
    s.cmd("move", 1, 50, 850)
    s.cmd("focus", 1, a)
    assert agent.cmd("focus", cid, w)["ok"]
    s.cmd("key", 1, "ctrl+c")
    its.do("copy", "its", "person")
    assert agent.cmd("key", cid, "ctrl+c")["ok"]
    app.do("copy", "ordinary", "agent")
    assert not its.heard("asked-for") and not app.heard("asked-for")
    assert s.cmd("clip", 1)["text"] == "person"
    assert agent.cmd("clip", cid)["text"] == "agent"
    s.alive()


def test_what_is_held_of_a_copy(s):
    """When somebody else types in the same app, qoo takes over the native copy.
    Before that happens the app remains its owner."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 200)
    app, other = Told(s, 1), Told(s, two)
    w, o = app.new("shared"), other.new("other")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("copy", "shared", "alpha", "text/plain,text/html,PRIVATE")
    has = lambda c: s.q.cmd("clip", c).get("text")
    assert has(1) == "alpha"
    # Their own coming and going is nothing to the app, nor is somebody passing over it.
    s.cmd("move", two, *inside(s, w, 60, 60))
    s.cmd("focus", 1, o)
    s.cmd("focus", 1, w)
    time.sleep(0.2)
    assert not app.heard("let-go")
    s.cmd("click", two, *inside(s, w, 60, 60))
    wait_for(lambda: app.heard("let-go") == ["let-go alpha"], "the app to be told")
    app.do("paste", "shared")
    assert app.heard("pasted") == ["pasted nothing"] and not has(two)
    # Its first owner pastes it here and elsewhere, as text and as what else it was.
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "b")
    app.do("paste", "shared")
    assert app.heard("pasted") == ["pasted alpha"]
    os.kill(s.windows()[w]["pid"], signal.SIGTERM)
    wait_for(lambda: w not in s.windows(), "the app to be gone")
    s.cmd("focus", 1, o)
    s.cmd("key", 1, "b")
    other.do("paste", "other", "text/html")
    assert other.heard("pasted") == ["pasted html alpha"]
    other.do("paste", "other", "PRIVATE")
    assert other.heard("pasted") == ["pasted nothing"]
    assert has(1) == "alpha"
    s.alive()


def test_a_copy_that_cannot_be_held(s):
    """An app that does not hand out what it has copied keeps it. Nobody waits for that."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    w = app.new("shared")
    s.cmd("focus", 1, w)
    app.do("slowly", "shared")
    s.cmd("key", 1, "a")
    app.do("copy", "shared", "half")
    s.cmd("clip", two, "set", text="mine")
    app.listen()
    s.cmd("move", two, *inside(s, w, 60, 60))
    wait_for(lambda: app.heard("sending"), "it to be asked before they do anything there")
    s.cmd("button", two, "left")
    s.cmd("key", two, "b")
    time.sleep(3.3)
    assert not app.heard("let-go") and s.cmd("clip", two)["text"] == "mine"
    # Copied again, in one go, it is held.
    app.do("rest", "shared", "-whole")
    app.do("quickly", "shared")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("copy", "shared", "more")
    s.cmd("click", two, *inside(s, w, 60, 60))
    wait_for(lambda: "let-go more" in app.heard("let-go"), "it to be held")
    assert s.cmd("clip", 1)["text"] == "more" and s.cmd("clip", two)["text"] == "mine"
    s.alive()


def test_the_app_copies_later(s):
    """An app takes its time. What it copies goes to the one who asked for it, not to
    whoever has clicked or typed there since."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    w = app.new("shared")
    has = lambda c: s.q.cmd("clip", c).get("text")

    def asked(cursor, how="key"):
        """The app hears of it, and has not done it yet."""
        if how == "key":
            s.cmd("focus", cursor, w)
            s.cmd("key", cursor, "a")
        else:
            s.cmd("click", cursor, *inside(s, w, 60, 60))
        app.do("remember", "shared")

    def pasted():
        app.do("paste", "shared")
        return app.heard("pasted")[-1].split(" ", 1)[1]

    # With a key and with a click; and whether or not the other one has something too.
    for theirs in (None, "theirs"):
        if theirs:
            s.cmd("clip", two, "set", text=theirs)
        for how in ("key", "click"):
            asked(1, how)
            s.cmd("click", two, *inside(s, w, 60, 60))
            app.do("later", "shared", "alpha-" + how)
            assert (has(1), has(two)) == ("alpha-" + how, theirs)
            assert pasted() == (theirs or "nothing")  # (it is Alex who is there)
    # More can come of the same key; also that it is to be empty.
    app.do("later", "shared", "beta")
    assert has(1) == "beta"
    app.do("later", "shared")
    assert (has(1), has(two)) == (None, "theirs")
    # What they have copied since is newer, and that there is to be nothing is so too.
    for newer in ("newer", ""):
        asked(1)
        s.cmd("click", two, *inside(s, w, 60, 60))
        s.cmd("clip", 1, "set", text=newer)
        app.do("later", "shared", "old")
        assert (has(1), has(two)) == (newer or None, "theirs")
        wait_for(lambda: "let-go old" in app.heard("let-go"), "the app to know")
        assert pasted() == "theirs"
    # They have gone, and the next one has got their number.
    asked(two)
    s.cmd("focus", 1, w)
    s.cmd("cursor-remove", two)
    assert s.new_cursor("Robin") == two
    app.do("later", "shared", "gone")
    assert (has(1), has(two)) == (None, None)
    no_admin(s, two)
    # They may not use it any more.
    asked(two)
    level(s, two, "window", w, "see")
    app.do("later", "shared", "taken")
    assert (has(1), has(two)) == (None, None)
    level(s, two, "window", w, "use")
    app.do("later", "shared", "given")
    assert (has(1), has(two)) == (None, "given")
    s.alive()


def test_an_agent_and_a_late_copy(s):
    """What comes late for a person is not an agent's, and does not cost it its own. In an
    agent's program what a person did there counts for a little while."""
    s.cmd("move", 1, 1200, 600)
    mine = Told(s, 1, "mine").new("mine")
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    w = app.new("shared")
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    has = lambda c: s.q.cmd("clip", c).get("text")
    s.cmd("focus", 1, w)
    s.cmd("key", 1, "a")
    app.do("remember", "shared")
    agent.cmd("focus", cid, w)
    agent.cmd("key", cid, "ctrl+c")
    app.do("later", "shared", "person")
    assert (has(1), has(cid)) == ("person", None)
    app.do("copy", "shared", "agent")
    assert agent.cmd("clip", cid)["text"] == "agent" and has(1) == "person"
    # In flight when somebody else comes to type there: whoever reads it gets all of it.
    s.cmd("move", 1, 1000, 850)
    s.cmd("move", 1, *inside(s, w, 60, 60))
    time.sleep(0.3)
    app.do("slowly", "shared")
    app.listen()
    agent.sock.sendall(f"clip {cid}\n".encode())
    wait_for(lambda: app.heard("sending"), "it to be on its way")
    s.cmd("button", 1, "left")
    wait_for(lambda: "let-go agent" in app.heard("let-go"), "it to be held")
    app.do("rest", "shared", "-whole")
    answer = json.loads(agent.file.readline())
    assert answer.get("text") == "agent-whole", answer
    # Its own program.
    its = Told(s, cid, "its", agent=agent)
    w = its.new("its")
    for late, text in ((0, "soon"), (5.3, "poison")):
        s.cmd("focus", 1, w)
        s.cmd("key", 1, "a")
        its.do("remember", "its")
        s.cmd("focus", 1, mine)
        time.sleep(late)
        its.do("later", "its", text)
        assert has(1) == "soon", has(1)
    s.alive()


def test_a_terminal_copies_when_it_is_done(s):
    """The program in a terminal is at it for a while before it copies something, and an app
    goes on when whoever asked for it has gone to another window."""
    s.cmd("move", 1, 300, 200)
    s.cmd("clip", 1, "set", text="before")
    w = s.spawn_window(1, "foot sh -c 'read x; sleep 6; printf \"\\033]52;c;bGF0ZQ==\\007\"; sleep 60'")["id"]
    s.cmd("focus", 1, w)
    time.sleep(0.4)
    s.cmd("key", 1, "Return")
    time.sleep(5.2)
    assert s.cmd("clip", 1)["text"] == "before"
    wait_for(lambda: s.cmd("clip", 1)["text"] == "late", "it to be copied")
    app = Told(s, 1)
    s.cmd("focus", 1, app.new("editor"))
    s.cmd("key", 1, "a")
    app.do("remember", "editor")
    s.cmd("focus", 1, w)
    app.do("later", "editor", "ready")
    assert s.cmd("clip", 1)["text"] == "ready"
    s.cmd("key", 1, "a")
    app.do("later", "editor", "again")
    assert s.cmd("clip", 1)["text"] == "again"
    s.alive()


def test_a_person_pastes_into_an_agents_program(s):
    """What a person has copied does not reach an agent's program by their
    clicking on its window, only by their pasting there."""
    s.cmd("move", 1, 300, 200)
    s.spawn_window(1, "foot -T mine")
    subprocess.run(["wl-copy", "first"], env=s.env, check=True, timeout=10)
    typed, told = os.path.join(s.dir, "typed"), os.path.join(s.dir, "told")
    s.cmd("key", 1, "ctrl+shift+v")
    s.cmd("spawn", 1, text="wl-copy secret")
    wait_for(lambda: s.run("wl-paste", "-n") == "secret", "it to be copied")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 1100, 500)
    assert agent.cmd("spawn", cid, text=f"env WAYLAND_DEBUG=client foot -T its -e sh -c 'cat > {typed}' 2> {told}")["ok"]
    its = titled(s, "its")["id"]  # (wl-copy opens one too, for a moment)
    offers = lambda: len(re.findall(r"wl_data_device#\d+\.selection\(wl_data_offer", read(told)))
    s.click_window(1, its)
    wait_for(lambda: s.cursors()[1]["focus"] == its, "the person to be in it")
    s.type(1, "hello ")
    time.sleep(0.4)
    assert offers() == 0, "it was told what the person had copied"
    s.cmd("key", 1, "ctrl+shift+v")
    wait_for(lambda: offers() == 1, "it to be offered")
    s.type(1, "\n")
    expect_file(typed, "hello secret\n")
    s.alive()


def test_text_from_outside(s):
    """Text can be put on a cursor's clipboard and read from it, whoever else
    copies meanwhile; however long it is, and whatever an app does with it."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor()
    s.cmd("move", 1, 380, 230)
    win_a = s.terminal(1, a)["id"]
    s.cmd("move", two, 1150, 230)
    win_b = s.terminal(two, b)["id"]
    clip = lambda cursor: s.q.cmd("clip", cursor)

    def paste(cursor, window):
        s.click_window(cursor, window, 300, 200)
        s.cmd("key", cursor, "ctrl+shift+v")
        s.type(cursor, "\n")

    assert not clip(1)["ok"] and "no text" in clip(1)["error"]
    words = "Grüße, ñandú: 5 € für 中文 🙂 \\n \"q\" | ,="
    s.cmd("clip", 1, "set", text=words)
    s.cmd("clip", two, "set", text="two")
    assert clip(1)["text"] == words and clip(two)["text"] == "two"
    paste(1, win_a)
    expect_file(a, words + "\n")
    paste(two, win_b)
    expect_file(b, "two\n")
    # What is copied in an app comes out; and the other's is as it was.
    content = s.windows()[win_b]["content"]
    s.cmd("move", two, content["x"] + 12, content["y"] + 8)
    s.cmd("button", two, "left")
    s.cmd("button", two, "left")
    s.cmd("clip", two, "set", text="")
    assert not clip(two)["ok"]
    s.cmd("key", two, "ctrl+shift+c")
    wait_for(lambda: clip(two).get("text") == "two", "what was copied")
    assert clip(1)["text"] == words
    # Much of it, in pieces, there and back: more than fits into a pipe. And too much.
    long = "".join(f"line {n} äö\n" for n in range(40000))
    for n in range(0, len(long), 4000):
        s.cmd("clip", 1, "more", text=long[n:n + 4000])
    assert clip(1)["text"] == words  # (not before it is all there)
    s.cmd("clip", 1, "set", text="end")
    assert clip(1)["text"] == long + "end"
    fits = next(n for n in range(140) if not s.q.cmd("clip", 1, "more", text="x" * 8000)["ok"])
    assert fits == 1024 * 1024 // 8000, fits
    s.cmd("clip", 1, "set", text="x")
    # An app that has something and does not hand it over: not for ever, and
    # nobody else waits for it. One that asks and does not read is let go.
    files = lambda: len(os.listdir(f"/proc/{s.proc.pid}/fd"))
    app = s.windows()[win_b]["pid"]
    paste(two, win_b)
    s.cmd("move", two, content["x"] + 12, content["y"] + 8)
    s.cmd("button", two, "left")
    s.cmd("button", two, "left")
    s.cmd("key", two, "ctrl+shift+c")
    wait_for(lambda: clip(two)["ok"], "something copied")
    before = files()
    os.kill(app, signal.SIGSTOP)
    late = qooctl.Qoo(s.env["QOO_SOCKET"])
    late.sock.sendall(f"clip {two}\n".encode())
    began = time.monotonic()
    assert clip(1)["text"] == "x" and time.monotonic() - began < 1
    told = json.loads(late.file.readline())
    assert not told["ok"] and "does not answer" in told["error"] and time.monotonic() - began < 9, told
    os.kill(app, signal.SIGCONT)
    late.file.close(), late.sock.close()
    receiver = Told(s, two)
    receiver.new("reader")
    for _ in range(60):
        s.cmd("clip", two, "more", text="y" * 7500)
    s.cmd("clip", two, "set", text="y")
    before = files()
    receiver.do("take", "reader")
    assert receiver.heard("taking") == ["taking 1"] and files() > before
    receiver.do("waiting", "reader")
    assert receiver.heard("pipe") == ["pipe 1 open"]
    wait_for(lambda: files() <= before, "it to be let go", timeout=12)
    receiver.do("waiting", "reader")
    assert receiver.heard("pipe") == ["pipe 1 closed"]
    # An agent cannot touch either of these clipboards.
    share, agent = lend(s, "windows=all", "claude")
    assert refused(agent.cmd("clip", 1)) and refused(agent.cmd("clip", two, "set", text="x"))
    for wrong in ("clip 99", "clip audience=99", "clip 1 what", "type audience=99 x", "clip audience=x set y"):
        assert not s.q.raw(wrong)["ok"], wrong
    s.alive()


def test_an_agents_clipboard(s):
    """Only its own dedicated cursor. Chunks remain private to the connection."""
    share, agent = lend(s, "windows=own", "Robin")
    cid = share["cursor"]
    ask = lambda *args, **kw: agent.cmd("clip", cid, *args, **kw)
    missing = {"ok": False, "error": "there is no text on that clipboard"}
    assert ask() == missing
    s.cmd("clip", cid, "set", text="from-outside")
    assert ask() == missing
    assert s.cmd("clip", cid)["text"] == "from-outside"
    for other in ("audience=1", "1", f"{cid}x"):
        for tail in ("", " more x", " set x"):
            assert refused(agent.raw(f"clip {other}{tail}"))
    assert refused(agent.raw(f"guard focus=old clip {cid} set x"), "stale_ref")
    assert ask("more", text="line one\n")["ok"] and ask() == missing
    # On the same loan, another connection can make its own offer meanwhile.
    assert at_once(s, share, f"clip {cid} set interim")["ok"]
    assert ask()["text"] == "interim"
    assert ask("set", text="δ 🙂")["ok"]
    assert ask()["text"] == "line one\nδ 🙂"
    record = {"reads": 2, "writes": 2, "last": "read"}
    assert s.cursors()[cid]["shared"]["clipboard"] == record
    s.cmd("sheet", 1, "qooer", cid)
    summary = json.dumps(sheet(s), ensure_ascii=False)
    assert "taken from its clipboard: 2×, put there: 2×" in summary and "line one" not in summary
    s.cmd("sheet", 1, "close")
    assert ask("set", text="")["ok"] and ask() == missing

    # Changing who a connection speaks for discards its draft.
    assert at_once(s, share, f"clip {cid} more local", f"clip {cid} set agent")["ok"]
    assert ask()["text"] == "agent"
    for change in ("pause", "lock"):
        assert ask("more", text="before")["ok"]
        if change == "pause":
            s.cmd("share-pause", share["id"], "on")
            assert refused(ask(), "paused")
            s.cmd("share-pause", share["id"], "off")
        else:
            s.cmd("lock")
            assert refused(ask(), "locked")
            s.type(1, "pw\n")
        assert refused(ask("set", text="after"), "stale_ref")
        assert ask()["text"] == "agent"
    part = "a" * 8000
    for _ in range(131):
        assert ask("more", text=part)["ok"]
    assert ask("set", text="b" * 576)["ok"]
    assert ask()["text"] == part * 131 + "b" * 576
    for _ in range(131):
        assert ask("more", text=part)["ok"]
    assert "too much" in ask("set", text="b" * 577)["error"]
    assert ask()["text"] == part * 131 + "b" * 576

    # Once the first bytes were sent, replacing the selection also stops
    # what has yet to leave the compositor. A partial JSON line is unusable.
    conn = ask_as(s, share, f"clip {cid}")
    assert take(conn, 1) == b"{"
    assert ask("set", text="changed")["ok"]
    left = take(conn)
    assert b"\n" not in left and len(left) < len(part) * 131
    conn.close()

    two = s.new_cursor("Kim")
    s.cmd("clip", two, "set", text="mine")
    for which in (two, "new-view"):
        limited = s.cmd("share", which, "watch")["share"]
        for tail in ("", " more x", " set x"):
            assert refused(at_once(s, limited, f"clip {limited['cursor']}{tail}"))
        s.cmd("unshare", limited["id"])
    # Somebody's own cursor that is lent has their clipboard, and theirs alone.
    theirs = s.cmd("share", two, "act")["share"]
    for tail in ("", " more x", " set x"):
        assert refused(at_once(s, theirs, f"clip {two}{tail}"))
    s.cmd("unshare", theirs["id"])
    assert s.cmd("clip", two)["text"] == "mine"
    s.alive()


test_an_agents_clipboard.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_what_an_agent_copied(s):
    """The source remains the window it came from, even after focus moves."""
    app = Told(s, 1)
    a = app.new("first")
    second = Told(s, 1)
    b = second.new("second")
    share, agent = lend(s, "windows=use", "Robin")
    cid = share["cursor"]
    clip = lambda: agent.cmd("clip", cid)
    missing = clip()
    assert not missing["ok"] and "no text" in missing["error"]
    assert agent.cmd("focus", cid, a)["ok"]
    assert agent.cmd("clip", cid, "set", text="from-agent")["ok"]
    app.do("env", "WAYLAND_DISPLAY")  # (dispatch the new offer before asking for it)
    app.do("paste", "first")
    assert app.heard("pasted") == ["pasted from-agent"]
    assert agent.cmd("key", cid, "a")["ok"]
    app.do("copy", "first", "from-first")
    assert clip()["text"] == "from-first"
    assert agent.cmd("focus", cid, b)["ok"]
    assert clip()["text"] == "from-first"
    assert agent.cmd("clip", cid, "more", text="before")["ok"]
    level(s, cid, "window", a, "see")
    assert clip() == missing
    assert refused(agent.cmd("clip", cid, "set", text="after"), "stale_ref")
    assert s.cmd("clip", cid)["text"] == "from-first"
    level(s, cid, "window", a, "use")
    app.do("hide", "first")
    wait_for(lambda: a not in s.windows(), "the source to unmap")
    app.do("show", "first")
    titled(s, "first")
    assert clip() == missing
    assert agent.cmd("focus", cid, b)["ok"]
    # A command at the desk is not attributed to the loan.
    s.cmd("key", cid, "a")
    second.do("copy", "second", "at-desk")
    assert s.cmd("clip", cid)["text"] == "at-desk" and clip() == missing
    # The app has two windows: it may have been copied in either, so it takes both.
    c = second.new("third")
    assert agent.cmd("focus", cid, b)["ok"]
    assert agent.cmd("key", cid, "a")["ok"]
    second.do("copy", "second", "uncertain")
    assert s.cmd("clip", cid)["text"] == clip()["text"] == "uncertain"
    level(s, cid, "window", c, "see")
    assert s.cmd("clip", cid)["text"] == "uncertain" and clip() == missing
    # Open to it, but on a desktop that is not.
    level(s, cid, "window", c, "use")
    assert clip()["text"] == "uncertain"
    s.cmd("send", c, "desktop", 2)
    assert clip()["text"] == "uncertain"
    s.cmd("desktop-open", screen_name(s), 2, cid, "off")
    assert clip() == missing
    s.cmd("desktop-open", screen_name(s), 2, cid, "on")
    assert clip()["text"] == "uncertain"
    # One that is gone may have been it.
    second.do("hide", "third")
    wait_for(lambda: c not in s.windows(), "it to go")
    assert s.cmd("clip", cid)["text"] == "uncertain" and clip() == missing
    s.alive()


def test_an_agents_copy_in_flight(s):
    """The app has written some bytes. Check again after the last byte."""
    app = Told(s, 1)
    window = app.new("writer")
    app.do("slowly", "writer")
    for change in ("pause", "less", "replace", "lock", "end"):
        share, agent = lend(s, "windows=use", "Robin")
        cid = share["cursor"]
        assert agent.cmd("focus", cid, window)["ok"]
        assert agent.cmd("key", cid, "a")["ok"]
        app.do("copy", "writer", "half")
        app.listen()
        agent.sock.sendall(f"clip {cid}\n".encode())
        wait_for(lambda: app.heard("sending"), "the first half to be on its way")
        if change == "pause":
            s.cmd("share-pause", share["id"], "on")
            s.cmd("share-pause", share["id"], "off")
        elif change == "less":
            level(s, cid, "window", window, "see")
        elif change == "lock":
            s.cmd("lock")
            s.type(1, "pw\n")
        elif change == "replace":
            assert at_once(s, share, f"clip {cid} set new")["ok"]
        else:
            s.cmd("unshare", share["id"])
        app.do("rest", "writer", "-whole")
        answer = json.loads(agent.file.readline())
        assert answer == {"ok": False, "error": "there is no text on that clipboard"}, answer
        if change != "end":
            s.cmd("unshare", share["id"])
        agent.file.close()
        agent.sock.close()
    s.alive()


test_an_agents_copy_in_flight.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_clipboard_drafts_are_bounded(s):
    """An idle loan cannot leave an unlimited number of partly built texts."""
    share, agent = lend(s, "Robin")
    cid = share["cursor"]
    part = "a" * 8000
    writers = []
    for _ in range(8):
        writer = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert writer.raw("as " + share["token"])["ok"]
        writers.append(writer)
        for _ in range(66):  # over 512 KiB, so capacity has doubled to 1 MiB
            assert writer.cmd("clip", cid, "more", text=part)["ok"]
    assert "too much" in agent.cmd("clip", cid, "more", text=part)["error"]
    s.cmd("share-pause", share["id"], "on")
    s.cmd("share-pause", share["id"], "off")
    assert agent.cmd("clip", cid, "set", text="fresh")["ok"]
    for writer in writers:
        assert refused(writer.cmd("clip", cid, "set", text="tail"), "stale_ref")
        writer.file.close()
        writer.sock.close()
    assert agent.cmd("clip", cid)["text"] == "fresh"
    s.alive()


def test_text_at_the_end_of_a_pipe(s):
    """What the app offered, to its last byte, even when it exits at once."""
    app = Told(s, 1)
    app.new("writer")

    def copied(words, how):
        s.cmd("key", 1, "a")
        app.do("copy", "writer", words, "text/plain;charset=UTF-8", how)
        return s.q.cmd("clip", 1)
    assert copied("plain", "nul") == {"ok": True, "text": "plain"}
    assert copied("half", "inside") == {"ok": False, "error": "this is not text"}
    one = 1024 * 1024
    assert copied(str(one), "many")["text"] == "x" * one
    assert "too much" in copied(str(one + 1), "many")["error"]
    # It has written, and has gone, before a byte of it is read.
    s.cmd("key", 1, "a")
    app.do("copy", "writer", "complete", "text/plain", "once")
    line = qooctl.Qoo(s.env["QOO_SOCKET"])
    line.sock.sendall(b"clip 1\n")
    time.sleep(0.15)
    os.kill(s.proc.pid, signal.SIGSTOP)
    time.sleep(0.5)
    os.kill(s.proc.pid, signal.SIGCONT)
    assert json.loads(line.file.readline()) == {"ok": True, "text": "complete"}
    line.file.close(), line.sock.close()
    wait_for(lambda: not s.windows(), "the app to exit")
    assert not s.q.cmd("clip", 1)["ok"]
    s.alive()


def test_text_that_keeps_coming(s):
    """The total time still runs out when another byte keeps coming."""
    app = Told(s, 1)
    app.new("writer")
    s.cmd("key", 1, "a")
    app.do("copy", "writer", "first", "text/plain", "drip")
    start = time.monotonic()
    answer = s.q.cmd("clip", 1)
    assert not answer["ok"] and "does not answer" in answer["error"], answer
    assert 0.4 < time.monotonic() - start < 2
    s.alive()


test_text_that_keeps_coming.env = {"QOO_CLIP_MS": "600"}


def pastes(s, count):
    """So many different texts of a MiB each, pasted at two cursors by turns, of which nobody
    reads any yet: for each of them its program, and what that calls it."""
    two = s.new_cursor()
    left, right, begun = Told(s, 1), Told(s, two), []
    left.new("left")
    right.new("right")
    for n in range(count):
        who, app, title = (two, right, "right") if n % 2 else (1, left, "left")
        piece = chr(65 + n) * 8000
        for _ in range(1024 * 1024 // 8000):
            s.cmd("clip", who, "more", text=piece)
        s.cmd("clip", who, "set", text=piece[:1024 * 1024 % 8000])
        app.do("take", title)
        assert app.heard("taking") == [f"taking {n // 2 + 1}"]
        begun.append((app, title, n // 2 + 1))
    return begun


def pasted(begun, n, *all_):
    """How much of that one comes now: a piece, or the rest of it."""
    app, title, which = begun[n]
    app.do("drink", title, which, *all_)
    return int(app.heard("drank")[0].split()[1])


def test_many_pastes_at_once(s):
    """Nine at the same time: each has all of it."""
    begun = pastes(s, 9)
    assert [pasted(begun, n, "all") for n in range(9)] == [1024 * 1024] * 9
    s.alive()


def test_too_many_pastes_at_once(s):
    """If that would be too much to keep, the one ends of which nobody has taken any for longest."""
    begun = pastes(s, 3)
    time.sleep(0.1)
    assert pasted(begun, 0) == 4096  # (so the second one it is)
    app, title, _ = begun[1]
    s.cmd("clip", 1, "set", text="D" * 8000)
    begun[0][0].do("take", "left")
    app.do("waiting", title)
    assert app.heard("pipe") == ["pipe 1 closed"]
    assert pasted(begun, 0, "all") == 1024 * 1024 - 4096 and pasted(begun, 2, "all") == 1024 * 1024
    s.alive()


test_too_many_pastes_at_once.env = {"QOO_CLIP_MB": "3"}


def test_text_that_is_cut_short(s):
    """Withdrawing an offer with its pipe still open ends the read, as does
    going away or pausing the share."""
    alex = Own(s, "Alex")
    share = alex.now()["guest"]["share"]
    app = Told(s, alex.cursor)
    app.new("app")
    app.do("slowly", "app")
    s.cmd("key", alex.cursor, "a")  # (an app may copy only after something was done in it)
    files = lambda: len(os.listdir(f"/proc/{s.proc.pid}/fd"))

    def ask():
        """Somebody asks what is on it; and the app has given half."""
        line = qooctl.Qoo(s.env["QOO_SOCKET"])
        app.listen()
        line.sock.sendall(f"clip audience={alex.id}\n".encode())
        wait_for(lambda: app.heard("sending"), "it to be asked")
        return line

    told = lambda line: json.loads(line.file.readline())
    app.do("copy", "app", "half")
    before = files()
    line = ask()
    app.do("rest", "app", "-whole")
    assert told(line) == {"ok": True, "text": "half-whole"}
    line.file.close(), line.sock.close()
    # Whoever asked is gone: nothing of it stays.
    line = ask()
    line.file.close(), line.sock.close()
    wait_for(lambda: files() <= before, "it to be let go")
    app.do("rest", "app", "-late")
    assert "nobody reads" in app.said()
    # Something else is copied, or they are paused, before it is all there.
    line = ask()
    s.cmd("key", alex.cursor, "a")
    app.do("copy", "app", "other")
    answer = told(line)
    assert not answer["ok"] and "not there any more" in answer["error"], answer
    app.do("rest", "app", "-whole")
    assert "nobody reads" in app.said()
    line = ask()
    s.cmd("share-pause", share, "on")
    app.do("rest", "app", "-whole")
    answer = told(line)
    assert not answer["ok"] and "nothing they do counts" in answer["error"], answer
    s.cmd("share-pause", share, "off")
    # Withdrawal while the writer is still there is a failure. Process
    # death alone may close the pipe first, the same as an ordinary EOF.
    line = ask()
    start = time.monotonic()
    app.do("withdraw", "app")
    answer = told(line)
    assert not answer["ok"] and "not there any more" in answer["error"], answer
    assert time.monotonic() - start < 2
    app.do("rest", "app", "-late")
    assert "nobody reads" in app.heard("nobody")
    # Typing stops with a pause, and does not go on after it.
    typed = os.path.join(s.dir, "typed.txt")
    s.terminal(alex.cursor, typed)
    words = ("x" * 63 + "\n") * 150
    line.sock.sendall(f"type audience={alex.id} {qooctl.escape(words)}\n".encode())
    s.cmd("share-pause", share, "on")
    answer = told(line)
    assert not answer["ok"] and answer["code"] == "paused", answer
    s.cmd("share-pause", share, "off")
    time.sleep(0.5)
    size = len(read(typed))
    assert size < len(words) // 2, size
    s.alive()


def test_a_copy_starts_in_its_place(s):
    """Replacing a window's picture at the bottom right should send nothing
    of the top left, where a new copy's pieces start before they are placed."""
    from PIL import Image, ImageChops
    alex = Own(s, "Alex", "1600x900")
    s.cmd("move", 1, 1200, 650)
    app = Told(s, 1)
    app.new("paper")
    app.do("size", "paper", 400, 300)
    s.cmd("move", 1, 1500, 800)
    viewer = watched(s, alex)
    for change in ("sharp", "clear", "plain"):
        app.do(change, "paper")
        assert viewer.follow(below=64)
        # The clock can change, and updates can be rounded to 64-pixel blocks.
        assert not any(x < 256 and y < 192 and y + h > 64
                       for x, y, w, h in viewer.rectangles), viewer.rectangles
        seen = Image.frombytes("RGB", (viewer.width, viewer.height), bytes(viewer.seen), "raw", "BGRX")
        box = (0, 34, viewer.width, viewer.height)
        assert not ImageChops.difference(seen.crop(box), alex.picture().crop(box)).getbbox(), change
    viewer.close()
    s.alive()
