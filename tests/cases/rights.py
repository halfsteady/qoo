"""Access to desktops and windows, permissions and Mine."""
import asyncio
import json
import os
import time
import types

from support import (
    script, wait_for, read, expect_file, panel_item, sheet, sheet_row, person, press, may, pick, switch,
    reset, click_row, qooers, chosen_of, near, shot_pixel, shot_image, put, Wire, overview, settled,
    middle, RED, red_terminal, lend, screen_name, Told, usable, refused, level, mine_rows, Own, tap,
    where, app_banner,
)


def test_window_permissions_stay_under_the_keys(s):
    """Changing permissions checks what is under every pointer. A pointer
    that has not moved must not choose what the next Enter will do."""
    admin = Own(s, "Admin", "390x844")
    s.cmd("person", admin.who, "admin", "on")
    alex = Own(s, "Alex")
    w = s.spawn_window(alex.cursor, "foot -T report")["id"]
    c = admin.cursor
    s.cmd("sheet", c, "window", w)
    full = sheet_row(s, "fullscreen", c)
    admin.cmd("move", full["x"] + 50, full["y"] + 20)

    def selected():
        menu = sheet(s, c)
        return menu["rows"][menu["selected"]]["id"] if menu["selected"] >= 0 else None

    target = f"who-{alex.who}"
    for _ in range(30):
        if selected() == target:
            break
        admin.cmd("key", "Down")
    assert selected() == target
    admin.cmd("key", "Right")
    admin.cmd("key", "Return")
    assert sheet_row(s, target, c)["said"] and selected() == target, selected()
    admin.cmd("key", "Return")
    assert selected() == target and sheet_row(s, target, c)["cells"][0]["on"]


def test_everyone_switches_show_their_start(s):
    """With different permissions below, each switch for Everyone still shows
    which way pressing it will go. Reset brings those starting values back."""
    alex = Own(s, "Alex")
    kim = Own(s, "Kim")
    s.cmd("person", kim.who, "level", "see")
    w = s.spawn_window(1, "foot -T notes")["id"]

    def chosen():
        return {c["name"] for c in sheet_row(s, "who-everyone")["cells"] if c["on"]}

    for which, args in (("window", [w]), ("desktop", [screen_name(s), 1])):
        s.cmd("sheet", 1, which, *args)
        row = sheet_row(s, "who-everyone")
        assert not row["said"] and row["value"] and "tail" not in row
        usual = may("use+move", window=which == "window")
        assert chosen() == usual, row
        press(s, "who-everyone", "move")
        assert chosen() == usual - {"move"} and sheet_row(s, "who-everyone")["said"]
        reset(s, "who-everyone")
        assert chosen() == usual and not sheet_row(s, "who-everyone")["said"]
        assert sheet_row(s, f"who-{kim.who}")["pick"] == "see"
        assert sheet_row(s, f"who-{alex.who}")["pick"] != "see"


def test_what_is_taken_back_is_left_as_it_is(s):
    """An agent is stopped halfway: a click it had begun is not finished, and
    a window it was resizing is not left waiting for more."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    mine = app.new("mine")
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]

    def press():
        s.cmd("window-open", mine, cid, "on")
        c = s.windows()[mine]["content"]
        agent.cmd("move", cid, c["x"] + 30, c["y"] + 30)
        agent.cmd("button", cid, "left", "down")
        wait_for(lambda: "button mine down" in app.said(), "the press")
        time.sleep(0.1)
        app.listen()

    def not_clicked(what):
        wait_for(lambda: app.heard("leave"), "it to be out")
        time.sleep(0.2)
        assert app.heard("leave", "button")[0] == "leave mine", (what, app.heard("leave", "button"))
        assert "button mine up" not in app.heard("button"), what

    press()
    s.cmd("window-open", mine, cid, "off")
    not_clicked("the window")
    press()
    s.cmd("share-pause", share["id"], "on")
    not_clicked("a pause")
    s.cmd("share-pause", share["id"], "off")
    press()
    s.cmd("unshare", share["id"])
    not_clicked("the end of the loan")

    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", mine, cid, "on")
    w = s.windows()[mine]
    x, y = w["x"] + w["width"] - 1, w["y"] + w["height"] - 1
    app.listen()
    agent.cmd("move", cid, x, y)
    agent.cmd("button", cid, "left", "down")
    agent.cmd("move", cid, x + 60, y + 60)
    wait_for(lambda: [line for line in app.heard("size") if line.endswith("resizing")], "the resizing")
    s.cmd("window-open", mine, cid, "off")
    wait_for(lambda: not app.heard("size")[-1].endswith("resizing"), "it to be over")
    s.alive()


def test_a_right_is_for_where_a_person_put_it(s):
    """A window that is only on a desktop because its own screen has gone is
    not open with it. And a menu stays about the desktop it was opened for."""
    left, right = sorted(s.outputs(), key=lambda name: s.outputs()[name]["x"])
    s.cmd("move", 1, 2400, 400)
    app = Told(s, 1)
    mine = app.new("mine")
    assert s.windows()[mine]["output"] == right
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("desktop-use", left, 1, "all", "on")
    s.cmd("output", right, "off")
    wait_for(lambda: s.windows()[mine]["output"] == left, "it to move over")
    assert usable(agent) == set()
    s.cmd("output", right, "on")
    wait_for(lambda: s.windows()[mine]["output"] == right, "it to go back")
    assert usable(agent) == set()
    s.cmd("send", mine, "screen", left)
    assert usable(agent) == {mine}
    # (Closing it to one does not close it to all, and the answer says so.)
    assert s.cmd("window-open", mine, cid, "off")["usable_by"] == [cid]

    # The menu for desktop 3; and then there is one more before it.
    s.cmd("sheet", 1, "desktop", left, 3)
    row = next(c for c in sheet_row(s, f"who-{person(s, cid)}")["cells"] if c["name"] == "type")
    s.cmd("desktop-add", left, 1)
    s.cmd("click", 1, row["x"] + 20, row["y"] + 5)
    open_to = lambda: next(d["open_to"] for d in s.cmd("desktops")["screens"] if d["output"] == left)
    wait_for(lambda: open_to()[3] == [cid], "that one to be open")
    assert open_to() == ["all", [], [], [cid], []], open_to()
    s.cmd("desktop-remove", left, 4)
    time.sleep(0.2)
    assert open_to() == ["all", [], [], []], open_to()
    s.alive()


test_a_right_is_for_where_a_person_put_it.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_everybody_may_do_everything(s):
    """As it comes: whoever joins, and an agent that is lent a cursor, may use,
    move and close every window, until somebody says otherwise."""
    typed = os.path.join(s.dir, "typed")
    mine = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert (share["level"], share["windows"]) == ("use", "all"), share
    assert set(share["can"]) == may("use+move"), share
    assert agent.cmd("focus", cid, mine)["ok"] and agent.cmd("type", cid, text="hello\n")["ok"]
    expect_file(typed, "hello\n")
    was = s.windows()[mine]
    assert agent.cmd("drag", cid, was["x"] + 100, was["y"] + 10, was["x"] + 150, was["y"] + 40)["ok"]
    assert (s.windows()[mine]["x"], s.windows()[mine]["y"]) == (was["x"] + 50, was["y"] + 30)
    known = s.cmd("person", "new", text="Alex Moreau")["person"]
    assert (known["level"], known["admin"], known["here"]) == ("use", False, False), known
    qooers(s, "new")
    assert chosen_of(s, "new-") == chosen_of(s, "agents-") == may("use+move")
    # To close what others have opened is the one thing that somebody has to say.
    reply = agent.cmd("close", mine)
    assert refused(reply) and "close" in reply["error"], reply
    click_row(s, "agents-close")
    assert s.cmd("settings")["settings"]["agent.windows"] == "all"
    s.cmd("sheet", 1, "close")
    s.cmd("person", share["person"], "level", "all")
    assert agent.cmd("close", mine)["ok"]
    wait_for(lambda: mine not in s.windows(), "it to be closed")
    s.alive()


test_everybody_may_do_everything.env = {"QOO_AGENT_WINDOWS": None}


def test_what_somebody_shares(s):
    """Whoever has opened a window says what others may do with it, all of them or one by name.
    That only takes away: from what they may do there anyway, and an admin's word on the window
    counts before it."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    share, agent = lend(s, "windows=all", "claude")
    typed = os.path.join(s.dir, "typed")
    w = s.spawn_window(alex.cursor, f"foot -T diary sh -c 'cat > {typed}'")["id"]
    assert s.windows()[w]["opened_by"] == alex.who and "shared" not in s.windows()[w]

    def seen(who):
        there = [n for n in who.see()["windows"] if n.get("title") == "diary" or n.get("box")]
        if not there or there[0].get("box"):
            return "box" if there else "nothing"
        return "use" if s.q.cmd("click", who.cursor, *who.spot("diary"))["ok"] else "see"
    told = lambda: next((set(n.get("can", ["box"])) for n in agent.cmd("windows")["windows"] if n["id"] == w), set())
    assert (seen(alex), seen(kim), told()) == ("use", "use", may("all", True)), (seen(alex), seen(kim), told())

    shared = lambda who, level: s.cmd("person", who, "shared", w, level)
    shared("everyone", "see")
    assert s.windows()[w]["shared"] == {"everyone": "see", "people": {}}
    assert (seen(alex), seen(kim), told()) == ("use", "see", {"see"})
    s.cmd("type", alex.cursor, text="mine\n")
    expect_file(typed, "mine\n")
    assert s.cmd("click", 1, s.windows()[w]["x"] + 40, s.windows()[w]["y"] + 60)["ok"], "an admin may do everything"
    shared(kim.who, "use")
    assert (seen(kim), told()) == ("use", {"see"})
    shared("everyone", "nothing")
    assert (seen(alex), seen(kim), told()) == ("use", "use", set())
    shared(kim.who, "default")
    assert (seen(alex), seen(kim), told()) == ("use", "nothing", set())
    shared("everyone", "box")
    assert (seen(alex), seen(kim)) == ("use", "box")

    # An admin's word on this window counts before it: for one of them, and for all.
    level(s, kim.cursor, "window", w, "use")
    assert (seen(kim), told()) == ("use", {"box"})
    level(s, kim.cursor, "window", w, "default")
    level(s, "everyone", "window", w, "see")
    assert (seen(alex), seen(kim), told()) == ("use", "see", {"see"})
    level(s, "everyone", "window", w, "default")
    assert (seen(kim), told()) == ("box", {"box"})

    # And nobody gets more of it than what they may do there.
    shared("everyone", "all")
    level(s, kim.cursor, "level", "see")
    level(s, share["cursor"], "desktop", screen_name(s), 1, "box")
    assert (seen(kim), told()) == ("see", {"box"})
    shared(kim.who, "all")
    assert seen(kim) == "see"
    level(s, kim.cursor, "level", "use")
    assert seen(kim) == "use"
    # (But that whoever may type in it may also move it, or close it, is for them to say.)
    def menu():
        s.cmd("sheet", kim.cursor, "window", w)
        return {r["id"] for r in sheet(s, kim.cursor)["rows"] if r["kind"] == "item" and r["enabled"]}
    assert {"minimize", "close"} <= menu()
    shared(kim.who, "use+move")
    assert menu() & {"minimize", "close"} == {"minimize"}
    shared(kim.who, "default")
    shared("everyone", "default")
    assert not menu() & {"minimize", "close"}
    s.cmd("sheet", kim.cursor, "close")
    # (Of the one whose it is there is nothing to say.)
    shared(alex.who, "nothing")
    assert seen(alex) == "use" and "shared" not in s.windows()[w]
    s.alive()


test_what_somebody_shares.env = {"QOO_AGENT_WINDOWS": None}


def test_mine_is_what_somebody_has_open(s):
    """Whoever is here finds all that they have opened, on every desktop, and who else may use
    it; goes there, has it come, or closes it. Admins have what is everybody's as well."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    desk = s.spawn_window(1, "foot -T desk -w 420x300 -e cat")["id"]
    put(s, desk, 1000, 100)
    notes = s.spawn_window(alex.cursor, "foot -T notes -w 420x300 -e cat")["id"]
    put(s, notes, 60, 100)
    plans = s.spawn_window(alex.cursor, "foot -T plans -w 420x300 -e cat")["id"]
    put(s, plans, 520, 100)
    s.cmd("send", plans, "desktop", 3)
    kims = s.spawn_window(kim.cursor, "foot -T kims -w 420x300 -e cat")["id"]
    put(s, kims, 60, 460)
    s.cmd("person", "everyone", "shared", plans, "nothing")
    alex.cmd("move", 1100, 700)
    alex.cmd("launcher", "open")
    tile = next(t for t in sheet(s, alex.cursor)["tiles"] if t["name"] == "Mine")
    alex.cmd("click", tile["x"] + tile["width"] // 2, tile["y"] + tile["height"] // 2)
    rows = lambda prefix="", who=alex: mine_rows(s, who.cursor, prefix)
    cards = lambda who=alex: {r["label"]: r["value"] for r in rows("card-", who).values()}
    assert cards() == {"notes": "Everyone uses it", "plans": "You and admins"}, cards()
    assert "tab-all" not in rows() and [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["kind"] == "header"] == \
        ["Desktop 1  ·  1", "Desktop 3  ·  1"], sheet(s, alex.cursor)
    s.cmd("person", kim.who, "shared", plans, "see")
    assert wait_for(lambda: cards()["plans"] == "Kim and you" and cards(), "Kim to be on it", timeout=4)
    s.cmd("person", "everyone", "shared", notes, "see")
    s.cmd("person", kim.who, "shared", notes, "use")
    wait_for(lambda: cards()["notes"] == "Everyone looks, Kim uses it", "that to be said", timeout=4)

    # With keys: from one to the next, and there with Enter.
    chosen = lambda: next(int(r["id"][5:]) for r in rows("card-").values() if r["on"])
    assert chosen() == notes
    alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    assert chosen() == plans and rows()["chosen"]["label"] == "plans", rows()
    alex.cmd("key", "Return")
    wait_for(lambda: sheet(s, alex.cursor) is None and s.cursors()[alex.cursor]["focus"] == plans, "them to be there")

    # It comes to where they are.
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, f"card-{notes}", alex.cursor)
    click_row(s, "bring", alex.cursor)
    wait_for(lambda: s.windows()[notes]["desktop"] == 3 and s.cursors()[alex.cursor]["focus"] == notes, "it to come")
    s.cmd("minimize", plans)
    s.cmd("sheet", alex.cursor, "mine")
    assert "bring" not in rows()
    # Twice is there: also what was put away.
    x, y = (lambda r: (r["x"] + 60, r["y"] + 60))(rows()[f"card-{plans}"])
    alex.cmd("click", x, y)
    assert sheet(s, alex.cursor) and chosen() == plans
    alex.cmd("click", x, y)
    wait_for(lambda: not s.windows()[plans]["minimized"] and sheet(s, alex.cursor) is None, "it to be back")
    # Closed from there; and what closes by itself goes from there.
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, f"card-{plans}", alex.cursor)
    click_row(s, "close-it", alex.cursor)
    wait_for(lambda: list(cards()) == ["notes"], "it to be closed", timeout=4)
    s.cmd("close", notes)
    wait_for(lambda: not cards(), "nothing to be left", timeout=4)
    assert any("Nothing of yours is open" in r["value"] for r in sheet(s, alex.cursor)["rows"]), sheet(s, alex.cursor)
    alex.cmd("key", "Escape")
    assert sheet(s, alex.cursor) is None

    # An admin has them all, by whose they are, and their own first.
    s.cmd("sheet", 1, "mine")
    assert list(mine_rows(s, 1, "card-")) == [f"card-{desk}"]
    click_row(s, "tab-all")
    told = mine_rows(s, 1)
    assert [i for i in told if i.startswith("card-")] == [f"card-{desk}", f"card-{kims}"], told
    level(s, "everyone", "window", desk, "nothing")
    wait_for(lambda: mine_rows(s, 1)[f"card-{desk}"]["value"] == "Admins only", "the admin exception")
    click_row(s, f"card-{kims}")
    click_row(s, "share")
    assert sheet(s)["window"] == kims and mine_rows(s, 1)["share-title"]["label"] == "Who may use kims", sheet(s)
    click_row(s, "set-0-see")
    assert "shared" not in s.windows()[kims] and s.windows()[kims]["access"]["everyone"] != "unsaid", s.windows()[kims]
    s.cmd("person", 1, "admin", "on")
    # Somebody else has nothing of theirs there, by no way.
    s.cmd("sheet", kim.cursor, "mine", "all")
    assert sheet(s, kim.cursor)["page"] == "open" and list(cards(kim)) == ["kims"]
    s.cmd("sheet", kim.cursor, "mine", desk)
    assert sheet(s, kim.cursor)["window"] == 0 and "share-title" not in rows(who=kim)
    # An agent has no such page.
    share, agent = lend(s, "windows=all", "claude")
    s.cmd("sheet", share["cursor"], "mine")
    assert sheet(s, share["cursor"]) is None
    s.alive()


def test_share_with_switches(s):
    """Whoever has opened it says with switches what others may do with it: all of them, or
    one. What an admin has said of it is not for them to change."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = s.spawn_window(alex.cursor, "foot -T diary -w 420x300 -e cat")["id"]
    put(s, w, 60, 100)
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    shared = lambda: s.windows()[w].get("shared", {"everyone": None, "people": {}})
    s.cmd("sheet", alex.cursor, "window", w)
    click_row(s, "share", alex.cursor)
    assert sheet(s, alex.cursor)["window"] == w
    ons = lambda: may(rows()["let-0"]["value"], window=True)
    assert ons() == {"see", "move", "type"} and f"let-{alex.who}" not in rows(), rows()
    click_row(s, "let-0", alex.cursor)
    assert rows()["pick-title"]["label"] == "Everyone else and diary" and "pick-undo" not in rows(), rows()
    click_row(s, "pick-type", alex.cursor)
    assert shared()["everyone"] == "see+move" and ons() == {"see", "move"}, shared()
    click_row(s, "pick-see", alex.cursor) # (which takes along what needs it)
    assert ons() == set() and shared()["everyone"] == "nothing", shared()
    alex.cmd("key", "Escape")
    chip = lambda: rows()[f"let-{kim.who}"]
    says = lambda: rows()[f"status-{kim.who}"]["label"]
    assert chip()["value"] == "nothing" and not chip()["said"] and says() == "Here now · as everyone", rows()
    click_row(s, f"let-{kim.who}", alex.cursor)
    click_row(s, "pick-type", alex.cursor)
    click_row(s, "pick-close", alex.cursor)
    assert shared() == {"everyone": "nothing", "people": {str(kim.who): "use+close"}}, shared()
    alex.cmd("key", "Escape")
    assert chip()["said"] and chip()["label"] == "Type, close  ›" and says() == "Here now · own setting", rows()

    # An admin lets Kim only look there: then that is all there is to give.
    level(s, kim.cursor, "level", "see")
    alex.cmd("key", "Escape")
    s.cmd("sheet", alex.cursor, "mine", w)
    click_row(s, f"let-{kim.who}", alex.cursor)
    offs = lambda: {i for i, r in rows("pick-").items() if not r["enabled"]}
    assert {"pick-move", "pick-type", "pick-close"} <= offs() and "pick-see" not in offs(), rows("pick-")
    level(s, kim.cursor, "level", "use")
    wait_for(lambda: "pick-type" not in offs(), "it to be theirs to give", timeout=4)
    click_row(s, "pick-undo", alex.cursor)
    assert shared()["people"] == {} and not chip()["said"], shared()

    # What an admin says of this window counts, and is not theirs to change.
    level(s, "everyone", "window", w, "see")
    wait_for(lambda: not rows("set-") and not rows()["let-0"]["enabled"], "that to be so", timeout=4)
    assert "stop" not in rows() and "share-back" not in rows() and not chip()["enabled"], rows()
    assert any("Only an admin can change" in r["value"] for r in sheet(s, alex.cursor)["rows"])
    before = shared()
    row = rows()["let-0"]
    alex.cmd("click", row["x"] + 20, row["y"] + 20)
    assert shared() == before
    level(s, "everyone", "window", w, "default")

    # All of it at once, both ways.
    wait_for(lambda: "share-back" in rows(), "it to be theirs again", timeout=4)
    time.sleep(0.6) # (what has only just come under a pointer is not pressed)
    click_row(s, "share-back", alex.cursor)
    assert ons() == {"see", "move", "type"}, shared()
    s.cmd("person", kim.who, "shared", w, "see")
    time.sleep(0.6) # (nor is the other way round done by a second tap)
    click_row(s, "stop", alex.cursor)
    assert shared() == {"everyone": "nothing", "people": {}} and "stop" not in rows(), shared()
    # Escape goes to all of them, if they came from there.
    alex.cmd("key", "Escape")
    assert sheet(s, alex.cursor) is None
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, "share", alex.cursor)
    alex.cmd("key", "Escape")
    assert f"card-{w}" in rows()
    # It closes while they are at it.
    click_row(s, "share", alex.cursor)
    click_row(s, f"let-{kim.who}", alex.cursor)
    s.cmd("close", w)
    wait_for(lambda: sheet(s, alex.cursor)["window"] == 0 and not rows("pick-"), "the page to say so", timeout=4)
    alex.cmd("key", "Escape") # (there is nothing to go back to)
    assert sheet(s, alex.cursor) is None
    s.alive()


def test_mine_fixed_sharing_on_a_phone(s):
    """A disabled row on a small screen still explains who controls it."""
    alex = Own(s, "Alex", "390x844")
    kim = Own(s, "Kim")
    window = Told(s, alex.cursor).new("Notes")
    level(s, kim.cursor, "window", window, "see")
    s.cmd("sheet", alex.cursor, "mine", window)
    rows = lambda: mine_rows(s, alex.cursor)
    row = f"let-{kim.who}"
    assert not rows()[row]["enabled"] and rows()[row]["label"] == "View only"
    assert any(r["label"] == "Set by an admin" for r in sheet(s, alex.cursor)["rows"])
    level(s, kim.cursor, "window", window, "default")
    wait_for(lambda: rows()[row]["enabled"], "the row to be available")
    assert not any(r["label"] == "Set by an admin" for r in sheet(s, alex.cursor)["rows"])
    assert rows()[row]["height"] >= 38
    time.sleep(0.6) # (what has only just come there is not pressed)
    click_row(s, row, alex.cursor)
    assert rows()["pick-undo"]["height"] >= 38


def test_mine_after_an_app_arrives(s):
    """Mac windows can arrive before the launcher entry that names the app."""
    editor = Told(s, 1, "org.example.Writer")
    first = editor.new("Untitled")
    second = editor.new("Field")
    other = Told(s, 1, "org.example.Other")
    for i in range(8):
        other.new(f"Other-{i}")

    def find():
        s.cmd("sheet", 1, "mine")
        s.type(1, "Field")
        found = set(mine_rows(s, 1, "card-"))
        s.cmd("sheet", 1, "close")
        return found

    assert find() == {f"card-{second}"}
    folder = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "qoo-mac.example.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Field Notes\nExec=true\nStartupWMClass=org.example.Writer\n")
    s.cmd("launcher", 1, "open")
    s.type(1, "Field Notes")
    assert "Field Notes" in sheet(s)["results"]
    s.cmd("launcher", 1, "close")
    assert find() == {f"card-{first}", f"card-{second}"}


def test_mine_with_many_windows(s):
    """There is a field to find one, the keys go through them all, and on the smallest screen
    there is one in sight, too."""
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "900x500")
    ids = []
    for i in range(12):
        ids.append(s.spawn_window(alex.cursor, f"foot -T win-{i} -w 320x220 -e cat")["id"])
        if i % 3:
            s.cmd("send", ids[-1], "desktop", 1 + i % 3)
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    chosen = lambda: [int(i[5:]) for i, r in rows("card-").items() if r["on"]]
    s.cmd("sheet", alex.cursor, "mine")
    assert len(rows("card-")) == 12 and "find" in rows() and "kind-all" not in rows()
    order = [int(i[5:]) for i in rows("card-")]
    assert chosen() == order[:1]
    # What is typed is what is looked for, and stays so.
    s.type(alex.cursor, "win-1")
    wait_for(lambda: len(rows("card-")) == 3, "those three")
    time.sleep(1.7)
    assert len(rows("card-")) == 3 and rows()["find"]["label"] == "win-1" and chosen() == [int(list(rows("card-"))[0][5:])]
    alex.cmd("key", "Escape")
    assert len(rows("card-")) == 12
    # Down goes through all rows of them, in sight, before it goes to what is under them.
    seen = []
    for _ in range(40):
        alex.cmd("key", "Down")
        at = sheet(s, alex.cursor)["at"]
        if not at.startswith("card-"):
            if at in ("go", "share", "bring", "close-it"):
                break
            continue
        assert rows()[at]["visible"] and chosen() == [int(at[5:])], (at, chosen())
        seen.append(at)
    assert int(seen[-1][5:]) in order[-4:] and len(seen) >= 3, seen
    for key in ("Prior", "Next", "Next", "Prior"):
        alex.cmd("key", key)
        at = sheet(s, alex.cursor)["at"]
        assert at.startswith("card-") and chosen() == [int(at[5:])], (key, at, chosen())
    alex.cmd("key", "Escape")
    # With nothing done first, Enter is for the one that is chosen.
    s.cmd("focus", alex.cursor, ids[4])
    s.cmd("sheet", alex.cursor, "mine")
    alex.cmd("key", "Return")
    wait_for(lambda: sheet(s, alex.cursor) is None and s.cursors()[alex.cursor]["focus"] == order[0], "them to be there")
    # A phone on its side, and a small one.
    for size in ("390x240", "320x600", "320x240"):
        s.cmd("audience", alex.id, "size", size)
        s.cmd("sheet", alex.cursor, "mine")
        page = sheet(s, alex.cursor)
        told = rows()
        first = told[f"card-{order[0]}"]
        assert first["visible"], (size, first)
        for r in page["rows"]:
            if r["kind"] in ("button", "shot", "field", "tab"):
                assert r["x"] >= page["x"] and r["x"] + r["width"] <= page["x"] + page["width"], (size, r)
        alex.cmd("key", "Next")
        at = sheet(s, alex.cursor)["at"]
        assert at.startswith("card-") and rows()[at]["y"] < page["y"] + page["height"], (size, at)
        alex.cmd("key", "Escape")
    s.alive()


def test_mine_lets_go_of_what_is_closed_to_them(s):
    """The page on which somebody shares a window has its title. When an admin closes the
    window to them, or the desktop it is on, that page goes, and with it what it says of it."""
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    app = Told(s, alex.cursor)
    w = app.new("diary")
    read_there = lambda: json.dumps(sheet(s, alex.cursor))
    for words in (("window", w, "nothing"), ("window", w, "box"), ("desktop", "HEADLESS-1", 1, "nothing")):
        alex.cmd("sheet", "mine", w)
        assert "Share diary" in read_there()
        level(s, alex.cursor, *words)
        app.do("call", "diary", "in_private")
        wait_for(lambda: s.windows()[w]["title"] == "in private", "its new title")
        assert "diary" not in read_there() and "in private" not in read_there(), (words, read_there())
        alex.cmd("sheet", "mine", w)
        assert "in private" not in read_there(), (words, read_there())
        level(s, alex.cursor, *words[:-1], "default")
        app.do("call", "diary", "diary")
        wait_for(lambda: s.windows()[w]["title"] == "diary", "its old title")
        alex.cmd("desktop", 1)
    alex.cmd("sheet", "mine", w)
    assert "Share diary" in read_there()
    s.alive()


def test_mine_while_people_go(s):
    """Somebody is renamed or forgotten while it is said what they may do; and whoever has the
    page open goes, with all of it."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = s.spawn_window(alex.cursor, "foot -T diary -w 420x300 -e cat")["id"]
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    s.cmd("person", kim.who, "shared", w, "see")
    s.cmd("person", alex.who, "gives", kim.who, "nothing")
    s.cmd("sheet", alex.cursor, "mine", w)
    click_row(s, f"let-{kim.who}", alex.cursor)
    s.cmd("cursor-name", kim.cursor, text="Kimberly")
    wait_for(lambda: rows()["pick-title"]["label"].startswith("Kimberly and"), "the new name", timeout=4)
    s.cmd("audience", kim.id, "end")
    wait_for(lambda: all(p["cursor"] is None for p in s.cmd("people")["people"] if p["id"] == kim.who), "them to have gone")
    s.cmd("person", kim.who, "forget")
    wait_for(lambda: not rows("pick-") and f"let-{kim.who}" not in rows(), "them to be off the page", timeout=4)
    again = Own(s, "Kimberly")
    wait_for(lambda: f"let-{again.who}" in rows(), "somebody of that name", timeout=4)
    assert not rows("pick-") and not rows()[f"let-{again.who}"]["said"], rows()
    assert not s.windows()[w].get("shared", {"people": {}})["people"], s.windows()[w]
    assert not next(p.get("gives") for p in s.cmd("people")["people"] if p["id"] == alex.who), "nothing is said of them"
    s.cmd("sheet", alex.cursor, "mine")
    time.sleep(0.4)
    s.cmd("audience", alex.id, "end")
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "it to go")
    time.sleep(0.5)
    s.alive()


def test_mine_with_a_guest_who_may_only_look(s):
    """A window may be for everyone to type in, but never a guest who may only look."""
    alex = Own(s, "Alex")
    s.cmd("audience", "new", "input=off", screen_name(s), 1, "Robin")
    guest = next(p["id"] for p in s.cmd("people")["people"] if p["name"] == "Robin")
    s.cmd("sheet", alex.cursor, "mine", "gives")
    rows = lambda: mine_rows(s, alex.cursor)
    assert rows()["all-type"]["on"] and rows()[f"let-{guest}"]["value"] == "see"
    click_row(s, f"let-{guest}", alex.cursor)
    assert rows()["pick-see"]["on"]
    for action in ("type", "move", "close"):
        switch = rows()[f"pick-{action}"]
        assert not switch["on"] and not switch["enabled"], switch
    click_row(s, "pick-see", alex.cursor)
    assert not rows()["pick-see"]["on"]
    click_row(s, "pick-undo", alex.cursor)
    assert rows()[f"let-{guest}"]["value"] == "see"


def test_apply_over_window_exceptions(s):
    """One warning covers only the windows whose own settings would change.
    Escape and the default button both keep those settings intact."""
    alex = Own(s, "Alex", "390x844")
    kim = Own(s, "Kim")
    one, two, plain = [s.spawn_window(alex.cursor, f"foot -T {title} -w 300x220 -e cat")["id"]
                       for title in ("one", "two", "plain")]
    s.cmd("person", alex.who, "gives", "everyone", "box")
    s.cmd("person", kim.who, "shared", one, "see")
    s.cmd("person", alex.who, "window", plain, "see")
    s.cmd("sheet", alex.cursor, "mine", "gives")
    click = lambda name: click_row(s, name, alex.cursor)
    page = lambda: sheet(s, alex.cursor)
    for key in ("Escape", "Return"):
        click("give-now")
        assert "1 window" in json.dumps(page()), page()
        alex.cmd("key", key)
        assert not mine_rows(s, alex.cursor, "confirm")
        assert s.windows()[one]["shared"]["people"] == {str(kim.who): "see"}
        assert "shared" not in s.windows()[plain]
    click("give-now")
    s.cmd("person", kim.who, "shared", two, "see")
    click("confirm")
    assert "2 windows" in json.dumps(page()), page()
    assert s.windows()[one]["shared"]["people"] == {str(kim.who): "see"}
    click("confirm")
    for w in (one, two, plain):
        assert s.windows()[w]["shared"] == {"everyone": "box", "people": {}}
    click("give-now")
    assert not mine_rows(s, alex.cursor, "confirm")


def test_what_i_open_from_now_on(s):
    """What somebody opens is for others as they say it is, from then on; and for what is
    open already when they want that."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    one = s.spawn_window(alex.cursor, "foot -T one -w 420x300 -e cat")["id"]
    put(s, one, 60, 100)
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    gives = lambda: next(p.get("gives") for p in s.cmd("people")["people"] if p["id"] == alex.who)
    s.cmd("sheet", alex.cursor, "mine", "gives")
    assert {i[4:] for i, r in rows("all-").items() if r["on"]} == {"see", "move", "type"} and gives() is None, gives()
    click_row(s, "all-see", alex.cursor)
    click_row(s, f"let-{kim.who}", alex.cursor)
    click_row(s, "pick-see", alex.cursor)
    alex.cmd("key", "Escape")
    assert gives() == {"everyone": "nothing", "people": {str(kim.who): "see"}}, gives()
    assert "shared" not in s.windows()[one]
    alex.cmd("key", "Escape")
    two = s.spawn_window(alex.cursor, "foot -T two -w 420x300 -e cat")["id"]
    assert s.windows()[two]["shared"] == gives(), s.windows()[two]
    s.cmd("sheet", alex.cursor, "mine", "gives")
    click_row(s, "give-now", alex.cursor)
    assert s.windows()[one]["shared"] == gives(), s.windows()[one]
    done = lambda: any(r["value"].startswith("Done") for r in sheet(s, alex.cursor)["rows"])
    assert done()
    click_row(s, "all-see", alex.cursor)
    assert not done()
    assert s.windows()[one]["shared"] != gives()
    s.alive()


def test_mine_has_live_pictures(s):
    """The picture of a window on its card is as the window is now, on whichever desktop; and it
    is on nobody else's picture, nor there for whoever may not see it any more."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    s.cmd("person", person(s, 1), "admin", "on")
    paint = os.path.join(s.dir, "paint")
    os.mkfifo(paint)
    w = s.spawn_window(alex.cursor, f"foot -T paper -w 420x300 sh -c 'while :; do cat {paint}; done'")["id"]
    put(s, w, 60, 100)
    s.cmd("send", w, "desktop", 4)

    def color(which):
        with open(paint, "w") as f:
            f.write(f"\033[{which}m\033[2J\033[H")

    def middle(who, card):
        x, y = card["x"] + card["width"] // 2, card["y"] + 70
        picture = shot_image(s.cmd("shot", "audience", who.id) if who else s.cmd("shot", "screen", screen_name(s)))
        return picture.convert("RGB").getpixel((x, y))
    red, green = (lambda c: c[0] > 90 and c[1] < 60), (lambda c: c[1] > 90 and c[0] < 90)
    s.cmd("sheet", alex.cursor, "mine")
    card = mine_rows(s, alex.cursor)[f"card-{w}"]
    color("41")
    wait_for(lambda: red(middle(alex, card)), "it to be red on the card", timeout=5)
    color("42")
    wait_for(lambda: green(middle(alex, card)), "it to be green on the card", timeout=5)
    # Under the switches that come up there is none.
    click_row(s, "share", alex.cursor)
    time.sleep(0.4)
    assert not green(middle(alex, card))
    alex.cmd("key", "Escape")
    wait_for(lambda: green(middle(alex, card)), "it to be there again", timeout=5)
    # An admin takes it from them: then there is nothing of it on their page.
    level(s, alex.cursor, "window", w, "nothing")
    wait_for(lambda: not mine_rows(s, alex.cursor, "card-") and not green(middle(alex, card)), "it to be gone", timeout=5)
    level(s, alex.cursor, "window", w, "default")

    # On the main screen, whoever has a picture of it has none of this.
    s.cmd("sheet", 1, "mine", "all")
    card = mine_rows(s, 1)[f"card-{w}"]
    wait_for(lambda: green(middle(None, card)), "it to be on the main screen", timeout=5)
    share, agent = lend(s, "windows=all", "claude")
    seen = shot_image(agent.cmd("shot", "screen", screen_name(s))).convert("RGB")
    assert not green(seen.getpixel((card["x"] + card["width"] // 2, card["y"] + 70)))
    s.alive()


def test_a_dialog_is_shared_with_its_window(s):
    """A dialog is for whom its window is, also one that came of what they did in it while they
    still could."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    app = Told(s, alex.cursor)
    letter = app.new("letter")
    titles = lambda who: {w.get("title", "a box") for w in who.see()["windows"]}
    assert s.windows()[letter]["opened_by"] == alex.who and titles(kim) == {"letter"}
    s.cmd("click", kim.cursor, *kim.spot("letter"))
    theirs = app.new("theirs", "letter")
    wait_for(lambda: titles(kim) == {"letter", "theirs"}, "a dialog")
    for level_, sees in (("nothing", set()), ("box", {"a box"}), ("see", {"letter", "theirs"})):
        s.cmd("person", "everyone", "shared", letter, level_)
        assert titles(kim) == sees and titles(alex) == {"letter", "theirs"}, (level_, titles(kim))
        assert not s.q.cmd("focus", kim.cursor, theirs)["ok"] or s.cursors()[kim.cursor]["focus"] != theirs
    s.cmd("person", "everyone", "shared", letter, "default")
    # So it is with what an admin says.
    level(s, kim.cursor, "window", letter, "nothing")
    assert titles(kim) == set() and titles(alex) == {"letter", "theirs"}
    level(s, kim.cursor, "window", letter, "use")
    s.cmd("click", kim.cursor, *kim.spot("theirs"))
    assert s.cursors()[kim.cursor]["focus"] == theirs
    s.alive()


def test_what_somebody_opens_is_shared_so(s):
    """Each says for themselves what others may do with all that they open from then on, and it
    is kept. What is open already stays as it is, until they say otherwise."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    gives = lambda who, *words: s.cmd("person", who.who, "gives", *words)
    mine = lambda who: next(p for p in s.cmd("people")["people"] if p["id"] == who.who)["gives"]
    kept = lambda: s.cmd("settings")["settings"].get("gives")
    titles = lambda who: {w.get("title", "a box") for w in who.see()["windows"]}

    def opened(who, title, x):
        w = s.spawn_window(who.cursor, f"foot -T {title} -w 500x300 cat")["id"]
        put(s, w, x, 150)
        return w
    first = opened(alex, "first", 20)
    assert mine(alex) is None and kept() is None
    gives(alex, "everyone", "nothing")
    assert mine(alex) == {"everyone": "nothing", "people": {}} and kept() == "n:Alex=*=nothing"
    second = opened(alex, "second", 540)
    opened(kim, "third", 1060)
    assert titles(kim) == {"first", "third"} and titles(alex) == {"first", "second", "third"}
    gives(alex, kim.who, "see")
    assert kept() == "n:Alex=*=nothing,n:Kim=see"
    assert titles(kim) == {"first", "third"}
    assert gives(alex, "now")["windows"] == 2
    assert titles(kim) == {"first", "second", "third"}
    assert s.windows()[first]["shared"] == s.windows()[second]["shared"] == {
        "everyone": "nothing", "people": {str(kim.who): "see"}}
    assert not s.q.cmd("click", kim.cursor, *kim.spot("second"))["ok"]
    # It goes with their name, and with whoever is forgotten.
    s.cmd("cursor-name", kim.cursor, text="Kim Two")
    assert kept() == "n:Alex=*=nothing,n:Kim Two=see"
    s.cmd("audience", kim.id, "end")
    s.cmd("person", kim.who, "forget")
    assert kept() == "n:Alex=*=nothing" and s.windows()[first]["shared"]["people"] == {}
    # What they have open when they go for good is no more open than it was.
    s.cmd("audience", alex.id, "end")
    s.cmd("person", alex.who, "forget")
    assert kept() is None and "opened_by" not in s.windows()[second]
    robin = Own(s, "Robin")
    assert titles(robin) == {"third"}
    s.alive()


def test_unreadable_desktop_permissions(s):
    """A damaged row closes just that desktop, including after saving another
    row. No named permissions from either side of the error survive."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    for who in (alex, kim):
        assert not s.q.cmd("desktop", who.cursor, 2)["ok"]
        assert not s.q.cmd("desktop", who.cursor, 3)["ok"]
        who.cmd("desktop", 4)
    s.cmd("desktop", 1, 2)  # (an admin is still free to put things right)
    s.cmd("person", alex.who, "desktop", screen_name(s), 1, "see")
    assert s.cmd("settings")["settings"]["desktop_access.HEADLESS-1"] == \
        "n:Alex=see|*=nothing|*=nothing|*=see,n:Kim=use"


test_unreadable_desktop_permissions.settings = (
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\n"
    "desktop_access.HEADLESS-1=|*=see,n:Alex=all,n:Kim=bad|*=bad,n:Kim=use|*=see,n:Kim=use\n")


def test_incomplete_sharing_defaults(s):
    """A name with its sharing instructions missing is a limit. It still
    applies to new windows and survives an unrelated edit."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = s.spawn_window(alex.cursor, "foot -T private -w 500x300 cat")["id"]
    assert s.windows()[w].get("shared") == {"everyone": "nothing", "people": {}}
    assert "private" not in {item.get("title") for item in kim.see()["windows"]}
    s.cmd("person", kim.who, "gives", "everyone", "box")
    assert s.cmd("settings")["settings"]["gives"] == "n:Alex=*=nothing|n:Kim=*=box|n:Sam=*=see"


test_incomplete_sharing_defaults.settings = (
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Sam|all|#102030\n"
    "gives=n:Alex|n:Gone|n:Sam=*=see\n")


def test_what_is_shared_that_cannot_be_read(s):
    """What was kept of it and is damaged gives nobody anything, and says nothing of the others."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert people["Alex"]["gives"]["everyone"] == "nothing"
    assert people["Kim"]["gives"] == {"everyone": "see", "people": {str(people["Alex"]["id"]): "use"}}
    assert people["Robin"]["gives"] is None
    s.cmd("person", people["Robin"]["id"], "gives", "everyone", "see")
    assert s.cmd("settings")["settings"]["gives"] == \
        "n:Alex=*=nothing|n:Kim=*=see,n:Alex=use|n:Robin=*=see"
    s.alive()


test_what_is_shared_that_cannot_be_read.settings = (
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Robin|all|#102030\n"
    "gives=n:Alex=*=what|n:Kim=*=see,n:Alex=use,n:Nobody=see|n:Gone=*=see\n")


def test_each_thing_by_itself(s):
    """To move a window, to type in it and to close it are three things. Each of them can
    be said without the others, of somebody at a screen of their own and of an agent."""
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    for by, who in ((s.q, alex.cursor), (agent, share["cursor"])):
        for word in ("move", "type", "close"):
            typed = os.path.join(s.dir, f"{word}-{who}")
            window = s.spawn_window(1, f"foot -T paper sh -c 'cat > {typed}'")["id"]
            put(s, window, 300, 200)
            s.cmd("move", 1, 1500, 850)
            level(s, who, "window", window, "see+" + word)
            box = lambda: s.windows().get(window)
            where = box()

            def at(dx, dy):
                if by is s.q:
                    return alex.spot("paper", dx, dy)
                return where["x"] + dx + (where["width"] if dx < 0 else 0), where["y"] + dy
            told = [w for w in by.cmd("windows")["windows"] if w["id"] == window][0]
            if by is agent:
                assert told["can"] == ["see", word] and told["level"] == ("use" if word == "type" else "see"), told
                assert told["usable"] == (word == "type"), told
            # In it.
            reply = by.cmd("click", who, *at(100, 100))
            assert reply["ok"] == (word == "type"), (word, reply)
            assert word == "type" or "may not click" in reply["error"], (word, reply)
            by.cmd("type", who, text="here\n")
            if word == "type":
                expect_file(typed, "here\n")
            else:
                assert s.cursors()[who]["focus"] is None and not read(typed), word
            # With its frame, and from the keyboard.
            reply = by.cmd("drag", who, *at(100, 10), *at(160, 50))
            if word == "move":
                wait_for(lambda: box()["x"] > where["x"] + 20, f"it to be moved: {who} {reply}")
                where = box()
                # By any place of it, as they cannot click in it: also an app that draws its
                # own title can be moved then.
                by.cmd("drag", who, *at(150, 200), *at(210, 240))
                wait_for(lambda: box()["x"] > where["x"] + 20, "it to be moved by what is in it")
                where = box()
            else:
                time.sleep(0.1)
                assert (box()["x"], box()["y"]) == (where["x"], where["y"]), word
            if by is agent:
                reply = by.cmd("tile", window, "left")
                assert reply["ok"] == (word == "move"), (word, reply)
                assert word == "move" or "not move" in reply["error"], (word, reply)
                by.cmd("tile", window, "none")
                where = box()
            by.cmd("key", who, "alt+q")
            by.cmd("key", who, "alt+m")
            time.sleep(0.1)
            assert box() and not box()["minimized"], word
            # Its button, and its menu.
            s.cmd("sheet", who, "window", window)
            rows = [r["id"] for r in (sheet(s, who) or {"rows": []})["rows"] if r.get("enabled")]
            assert ("close" in rows, "minimize" in rows) == (word == "close", word == "move"), (word, rows)
            s.cmd("sheet", who, "close")
            by.cmd("click", who, *at(-18, 14))
            if word == "close":
                wait_for(lambda: box() is None, "it to be closed")
            else:
                time.sleep(0.1)
                assert box(), word
                s.cmd("close", window)
                wait_for(lambda: box() is None, "it to go")
    s.alive()


test_each_thing_by_itself.env = {"QOO_AGENT_WINDOWS": None}


def test_a_window_that_is_only_to_move(s):
    """Whoever may move a window and not click in it is told so when they try. From the bar
    it comes and goes, and their keys stay in their own. What they may not do with others,
    to close one, is said there as well."""
    s.cmd("move", 1, 500, 300)
    paper = s.spawn_window(1, "foot -T paper -w 420x320 -e cat")["id"]
    put(s, paper, 700, 100)
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "1600x900")
    wire = Wire(alex.told["socket"])
    wire.mouse()

    def click(x, y, which=0, to=None):
        wire.move(x, y)
        wire.button(1, which)
        if to:
            wire.move(*to)
        wire.button(0, which)
        assert wire.sync(), wire.errors
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    said = lambda: tip()["showing"] and tip()["text"]
    focus = lambda: s.cursors()[alex.cursor]["focus"]
    box = lambda: s.windows()[paper]
    known = set(s.windows())
    alex.cmd("move", 300, 300)
    alex.cmd("spawn", "foot -T own -w 420x320 -e cat")
    own = wait_for(lambda: set(s.windows()) - known, "their own").pop()
    wait_for(lambda: focus() == own, "them to be in it")
    put(s, own, 100, 100)
    # As it comes, all but to close it.
    click(*alex.spot("paper", -18, 14))
    assert wait_for(said, "them to be told") == "You cannot close this window\nAn admin can let you"
    assert focus() == paper and box()
    click(*alex.spot("own", 100, 100))
    level(s, "Alex", "window", paper, "see+move")
    click(*alex.spot("paper", 200, 150))
    assert wait_for(said, "them to be told what they can do") == "You can only move this window\n" \
        "An admin can let you use it\nWhat you type goes to “own”", tip()
    assert focus() == own
    s.screenshot("told")
    # Carried off, there is nothing to say. Twice in the same place is not the title twice.
    x, y = alex.spot("paper", 200, 150)
    where = box()
    alex.cmd("move", 60, 700)
    wait_for(lambda: not tip()["showing"], "the note to go", timeout=8)
    click(x, y, to=(x + 80, y + 40))
    wait_for(lambda: (box()["x"], box()["y"]) == (where["x"] + 80, where["y"] + 40), "it to be moved")
    assert not tip()["showing"] and focus() == own
    click(*alex.spot("paper", 200, 150))
    click(*alex.spot("paper", 200, 150))
    assert box()["tile"] == "none" and box()["width"] == where["width"]
    # Nor is once on the title and once just under it. (Where one ends and the other begins
    # is found by what is told: the title is theirs to click.)
    bar = box()["content"]["y"] - box()["y"]
    for under in range(bar - 6, bar + 6):
        for dy in (under, under + 3):
            click(*alex.spot("paper", 200, dy))
        time.sleep(0.45)
        assert (box()["tile"] == "none") or under + 3 <= bar + 1, (under, bar)
        if box()["tile"] != "none":
            s.cmd("tile", paper, "none")
            wait_for(lambda: box()["width"] == where["width"], "it to be as it was")
    # What is taken from them while they hold it is no click, once they let go.
    wait_for(lambda: not tip()["showing"], "the note to go", timeout=8)
    wire.move(*alex.spot("paper", 200, 150))
    wire.button(1)
    assert wire.sync()
    level(s, "Alex", "window", paper, "see+close")
    level(s, "Alex", "window", paper, "see+move")
    wire.button(0)
    assert wire.sync()
    time.sleep(0.1)
    assert not tip()["showing"], tip()
    # In the bar: away, and there again in front of theirs.
    put(s, own, box()["x"] - 60, box()["y"] - 40)
    s.cmd("focus", 1, own)
    button = alex.item("window", paper)
    click(*button)
    assert not box()["minimized"] and focus() == own
    click(*button)
    wait_for(lambda: box()["minimized"], "it to be put away")
    click(*button)
    wait_for(lambda: not box()["minimized"] and focus() == own, "it to be there again")
    click(*button, which=2)
    assert "cannot close" in tip()["text"] and box()
    # To close it, and no more.
    level(s, "Alex", "window", paper, "see+close")
    where = box()
    click(*alex.spot("paper", 100, 10), to=alex.spot("paper", 200, 60))
    assert (box()["x"], box()["y"]) == (where["x"], where["y"]) and "cannot move" in tip()["text"], tip()
    click(*alex.spot("paper", 200, 150))
    assert "You can only close this window" in tip()["text"], tip()
    right = alex.spot("paper", 100, 12)
    click(*right, which=1)
    menu = wait_for(lambda: sheet(s, alex.cursor), "its menu")
    assert [r["id"] for r in menu["rows"] if r["kind"] == "item" and r["enabled"]] == ["close"], menu
    s.cmd("sheet", alex.cursor, "close")
    click(*button, which=2)
    wait_for(lambda: paper not in s.windows(), "it to be closed")
    s.alive()


def test_the_overview_asks_who_may(s):
    """All desktops at once, on a screen where somebody is who is no admin. They do with a
    window there what they may do with it elsewhere; the desktops are not theirs to add."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]
    s.cmd("move", 1, 1500, 850)
    two = s.new_cursor("Extra")
    s.cmd("person", person(s, two), "admin", "off")
    desk = lambda: s.windows()[a]["desktop"]
    count = len(overview(s)["desktops"]) or 4

    def at(what):
        if not overview(s)["open"]:
            overview(s, two, "on")
        settled(s)
        view = overview(s)
        return middle(view["new"] if what == "new" else view["desktops"][what] if isinstance(what, int) else
                      {w["id"]: w for w in view["windows"]}[a])

    def carry(to):
        s.cmd("move", two, *at("it"))
        s.cmd("button", two, "left", "down")
        s.cmd("move", two, *at(to))
        s.cmd("button", two, "left", "up")
        settled(s)
    for may_do in ("see", "see+type", "see+close"):
        level(s, two, "window", a, may_do)
        carry(2)
        assert desk() == 1, may_do
        carry("new")
        s.cmd("move", two, *at("new"))
        s.cmd("button", two, "left")
        assert desk() == 1 and len(overview(s)["desktops"]) == count, may_do
        if may_do != "see+close":
            s.cmd("move", two, *at("it"))
            s.cmd("button", two, "middle")
            time.sleep(0.2)
            assert a in s.windows(), may_do
    level(s, two, "window", a, "see+move")
    carry("new")  # (there is no such desktop, and they make none)
    assert desk() == 1 and len(overview(s)["desktops"]) == count
    carry(2)
    assert desk() == 3
    s.cmd("overview", two, "off")
    s.cmd("desktop", 1, 3)
    level(s, two, "window", a, "see+close")
    s.cmd("move", two, *at("it"))
    s.cmd("button", two, "middle")
    wait_for(lambda: a not in s.windows(), "it to be closed")
    s.alive()


def every_level():
    """Each thing there is to say, by the switches that are on then."""
    some = ("move", "type", "close", "open")
    for n in range(1 << len(some)):
        on = [word for k, word in enumerate(some) if n >> k & 1]
        yield "+".join(["see", *on])
    yield from ("nothing", "nothing+open", "box", "box+open")


def test_what_is_said_is_kept_as_it_is(s):
    """Any of the switches with any others: said of somebody, of a desktop and of a window,
    it is so, and it is written down in words that say the same when they are read."""
    window = s.spawn_window(1, "foot -T paper -e cat")["id"]
    who = s.cmd("person", "new", text="Alex")["person"]["id"]
    out = screen_name(s)
    kept = lambda: s.cmd("settings")["settings"]
    words = set()
    for said in every_level():
        s.cmd("person", who, "level", said)
        got = next(p for p in s.cmd("people")["people"] if p["id"] == who)
        assert set(got["can"]) == may(said) and got["opens"] == ("open" in may(said)), (said, got)
        word = kept()["person.1"].split("|")[1]
        assert may(word) == may(said), (said, word)
        words.add(word)
        s.q.cmd("person", who, "desktop", out, 2, "default")
        s.cmd("person", who, "level", "see")
        s.cmd("person", who, "desktop", out, 2, said)
        word = kept()["desktop_access." + out].split("|")[1].split("=")[1]
        assert may(word) == may(said), (said, word)
        s.cmd("person", who, "window", window, said)
        word = s.windows()[window]["access"]["people"][str(who)]
        # (Whoever may type in it: there is nothing to open in a window.)
        assert may(word, True) == may(said, True), (said, word)
    assert len(words) == 20 and {"nothing", "box", "see", "use", "all"} < words, words
    for wrong in ("see+", "+see", "see+see+fly", "default+see", "see move", "SEE", "see+default"):
        assert not s.q.cmd("person", who, "level", *wrong.split(" "))["ok"] or wrong == "see move", wrong
    s.alive()


def test_what_was_kept_is_read(s):
    """After a restart it is so as well; what is there from before there were switches
    says what it said then. A broken desktop row closes that desktop."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    want = {"Alex": "see+move", "Robin": "own", "Kim": "all", "Lou": "nothing+open", "Jo": "box+open",
            "Sam": "see", "Max": "see", "Pat": "use"}
    for name, level in want.items():
        assert set(people[name]["can"]) == may(level), (name, people[name])
    assert set(s.cmd("person", "new", text="Late")["person"]["can"]) == may("see+type+close")
    share = s.cmd("share", "new", "claude")["share"]
    assert set(share["can"]) == {"open"}, share
    qooers(s, people["Alex"]["id"])
    assert chosen_of(s, "level-") == {"see", "move"}
    labels = [sheet_row(s, f"desk-{n}")["label"] for n in (1, 2, 3, 4)]
    assert labels == ["Close", "Box, own apps", "Nothing", "All but close"], labels
    s.cmd("sheet", 1, "close")
    s.cmd("person", people["Alex"]["id"], "desktop", screen_name(s), 3, "nothing")
    kept = s.cmd("settings")["settings"]["desktop_access." + screen_name(s)]
    assert kept == "*=see+close|n:Alex=box+open|*=nothing,n:Alex=nothing|n:Alex=use+move", kept
    s.alive()


test_what_was_kept_is_read.settings = (
    "desktop_access.HEADLESS-1=*=see+close|n:Alex=box+open|n:Alex=see+m0ve|n:Alex=use+move\n"
    "person.1=Alex|see+move|#102030\nperson.2=Robin|see|#102030|opens\nperson.3=Kim|all|#102030\n"
    "person.4=Lou|nothing+open|#102030\nperson.5=Jo|box|#102030|opens\nperson.6=Sam|see+fly|#102030\n"
    "person.7=Max|see+|#102030\nperson.8=Pat|use|#102030\n"
    "people.level=see+type+close\nagent.windows=nothing+open\n")
test_what_was_kept_is_read.env = {"QOO_AGENT_WINDOWS": None}


def test_how_much_of_a_window(s):
    """Nothing, a box, a look, typing, all of it: what each of those is, in
    what an agent is told, in the pictures it takes and in what it can do."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    front = red_terminal(s, 1)
    put(s, front, 700, 500)
    s.cmd("move", 1, 300, 200)
    mine = app.new("letter")
    app.do("opaque", "letter")
    box = s.windows()[mine]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    inside = box["x"] + 60, box["y"] + 80
    bar = panel_item(s, "window", mine)
    grey = (0x33, 0x38, 0x45)

    def told():
        return next((w for w in agent.cmd("windows")["windows"] if w["id"] == mine), None)

    def picture(*at):
        return shot_pixel(agent.cmd("shot", "cursor", cid), *at)
    shown = picture(*inside)
    assert grey not in (shown, picture(*bar)) and told()["title"] == "letter"

    # Type: in it, and not with its frame.
    level(s, cid, "window", mine, "use")
    app.listen()
    assert agent.cmd("click", cid, *inside)["ok"] and s.cursors()[cid]["focus"] == mine
    wait_for(lambda: app.heard("button"), "the click")
    for words in (("close", mine), ("minimize", mine), ("tile", mine, "left"), ("send", mine, "desktop", 2),
                  ("fullscreen", mine, "on")):
        reply = agent.cmd(*words)
        assert refused(reply, "denied") and ("close" if words[0] == "close" else "move") in reply["error"], (words, reply)
    level(s, cid, "window", front, "use")
    red = s.windows()[front]  # (this one has a frame that qoo draws)
    for words in (("drag", cid, red["x"] + 100, red["y"] + 10, red["x"] + 200, red["y"] + 90),
                  ("click", cid, red["x"] + red["width"] - 18, red["y"] + 12)):
        reply = agent.cmd(*words)
        assert refused(reply, "denied") and ("not move" if words[0] == "drag" else "not close") in reply["error"], (words, reply)
    assert s.windows()[front]["x"] == red["x"]
    agent.cmd("key", cid, "alt+q")
    agent.cmd("key", cid, "alt+m")
    agent.cmd("key", cid, "alt+shift+f")
    time.sleep(0.2)
    now = s.windows()[mine]
    assert [now[k] for k in ("x", "y", "minimized", "fullscreen", "tile")] == \
        [box[k] for k in ("x", "y", "minimized", "fullscreen", "tile")], now

    # Look: it is in the pictures, and that is all.
    level(s, cid, "window", mine, "see")
    assert s.cursors()[cid]["focus"] != mine and not told()["usable"]
    assert refused(agent.cmd("focus", cid, mine), "denied") and refused(agent.cmd("click", cid, *inside), "denied")
    agent.cmd("move", cid, 1300, 800)  # (its pointer was there)
    assert picture(*inside) == shown and picture(*bar) != grey

    # A box: where it is, and not what it is called or what is in it.
    level(s, cid, "window", mine, "box")
    seen = told()
    assert "letter" not in json.dumps(seen) and (seen["x"], seen["y"]) == (box["x"], box["y"]), seen
    assert "letter" not in json.dumps(agent.cmd("panel")) + json.dumps(agent.cmd("desktops"))
    assert picture(*inside) == picture(box["x"] + 200, box["y"] + 10) == picture(*bar) == grey
    assert agent.cmd("shot", "window", mine)["ok"] is False
    # Even a see-through window is a solid box to the agent.
    app.do("clear", "letter")
    assert s.pixel("through", *inside)[:3] != shown and picture(*inside) == grey
    app.do("opaque", "letter")
    assert s.pixel("solid", *inside)[:3] == shown and picture(*inside) == grey
    # What is over it is there to be seen, and hides nothing of itself.
    s.cmd("focus", 1, front)
    put(s, front, box["x"] + 30, box["y"] + 60)
    over = box["x"] + 200, box["y"] + 200
    wait_for(lambda: picture(*over)[0] > 120 > picture(*over)[1], "the red one over it")
    assert picture(box["x"] + 10, box["y"] + 200) == grey
    # (Its own menu says what it is called.)
    s.cmd("move", 1, 1200, 200)
    s.cmd("sheet", 1, "window", mine)
    menu = sheet(s)
    assert picture(menu["x"] + 30, menu["y"] + 20) == grey
    s.cmd("sheet", 1, "close")
    s.cmd("move", 1, *bar)
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)
    wait_for(lambda: tip()["showing"], "the note about it")
    assert picture(bar[0], 60) == grey
    s.cmd("move", 1, 1500, 850)

    # Nothing: it is not there.
    level(s, cid, "window", mine, "nothing")
    assert told() is None and picture(box["x"] + 10, box["y"] + 200) == grey
    assert "no such window" in agent.cmd("focus", cid, mine)["error"]
    # Nobody else was meant: the person sees and uses it.
    assert min(s.pixel("person", box["x"] + 10, box["y"] + 200)) >= 0 and \
        s.pixel("person", box["x"] + 10, box["y"] + 200)[:3] != grey

    # And back; what it opens itself is always its own.
    level(s, cid, "window", mine, "default")
    assert told()["usable"]
    level(s, cid, "level", "nothing")
    assert told() is None and not agent.cmd("spawn", cid, text="foot -T its")["ok"]
    level(s, cid, "level", "box")
    assert "letter" not in json.dumps(told())
    assert not agent.cmd("spawn", cid, text="foot -T its")["ok"]
    level(s, cid, "level", "see")
    assert not agent.cmd("spawn", cid, text="foot -T its")["ok"]  # (to look is to look)
    level(s, cid, "opens", "on")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text="foot -T its")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    assert usable(agent) == {its, front}  # (that one it was let use by name)
    s.alive()


def test_a_box_is_a_box_for_their_own_windows(s):
    """What somebody has opened is theirs where they may open apps. Where they may only
    look, or see a box, that goes for their own windows as well, as soon as it is said."""
    out = screen_name(s)
    grey = (0x33, 0x38, 0x45)
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", f"foot -T letter sh -c 'stty -echo; cat > {typed}'")
    letter = wait_for(lambda: set(s.windows()) - known, "the window").pop()
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == letter, "it to be theirs")
    s.type(alex.cursor, "one\n")
    wait_for(lambda: read(typed) == "one\n", "the first line")
    inside = alex.spot("letter", 150, 150)
    def pixel():
        alex.cmd("move", inside[0] + 120, inside[1] + 90)  # (their pointer has a colour too)
        return alex.pixel(*inside)
    shown = pixel()
    assert shown != grey
    said = lambda *words: s.cmd("person", alex.who, *words)
    has = lambda: s.cursors()[alex.cursor]["focus"] == letter
    try_it = lambda: s.q.cmd("click", alex.cursor, *inside) and has()

    for rung in ("box", "see"):
        said("desktop", out, 1, rung)
        assert not has() and not try_it(), rung
        s.q.cmd("type", alex.cursor, text="no\n")
        s.q.cmd("key", alex.cursor, "alt+q")
        assert (pixel() == grey) == (rung == "box"), rung
        assert ("letter" in json.dumps(alex.see()["windows"])) == (rung == "see"), alex.see()
        # It is still said whose it is, and nothing is lost of it.
        assert s.windows()[letter]["opened_by"] == alex.who and read(typed) == "one\n"
        said("desktop", out, 1, "default")
        assert try_it() and pixel() == shown, rung
    # The same for what is said in general; and for what is said of that desktop for everybody.
    said("level", "see")
    assert not try_it()
    said("desktop", out, 1, "use")
    assert try_it()  # (they may open apps here: so it is theirs, all of it)
    x = s.windows()[letter]["x"]
    alex.cmd("drag", *alex.spot("letter", 100, 10), *alex.spot("letter", 160, 10))
    wait_for(lambda: s.windows()[letter]["x"] > x + 20, "it to be moved")
    inside = alex.spot("letter", 150, 150)
    said("desktop", out, 1, "default")
    said("level", "all")
    s.cmd("person", "everyone", "desktop", out, 1, "box")
    assert not try_it() and pixel() == grey
    # "Own apps" is said of them in general, so what is said of the desktop counts
    # more, of everybody or of them; and where nothing is said of it, those are theirs.
    said("level", "see")
    said("opens", "on")
    assert not try_it() and pixel() == grey
    s.cmd("person", "everyone", "desktop", out, 1, "default")
    assert try_it() and pixel() != grey
    for rung in ("box", "see"):
        said("desktop", out, 1, rung)
        known = set(s.windows())
        assert not try_it() and not alex.s.q.cmd("spawn", alex.cursor, "foot")["ok"], rung
        assert set(s.windows()) == known
    said("desktop", out, 1, "default")
    assert try_it()
    said("opens", "off")
    assert not try_it()
    said("level", "all")
    s.cmd("person", "everyone", "desktop", out, 1, "box")
    # What is said of the window itself counts more, as ever.
    said("window", letter, "use")
    assert try_it()
    said("window", letter, "default")
    s.cmd("person", "everyone", "desktop", out, 1, "default")
    # Their page says what counts for it, and why.
    page = lambda: qooers(s, alex.who)
    word = lambda: page()[f"win-{letter}"]["label"]
    assert word() == "Everything, it is theirs"
    said("desktop", out, 1, "box")
    s.screenshot("own-box")
    assert (word(), page()["desk-1"]["label"], page()["why-1"]["label"]) == \
        ("Grey box, as its desktop", "Grey box", "set here"), page()
    click_row(s, f"win-{letter}")
    assert next(r for r in sheet(s)["rows"] if r["id"] == "pick-undo")["label"] == "As the desktop it is on"
    switch(s, "pick-", "use")
    s.cmd("key", 1, "Escape")
    assert word() == "Type" and try_it()
    said("window", letter, "default")
    said("desktop", out, 1, "default")
    s.cmd("person", "everyone", "desktop", out, 1, "see")
    assert (word(), page()["why-1"]["label"]) == ("Look only, as everybody", "as for all"), page()
    s.cmd("person", "everyone", "desktop", out, 1, "default")
    said("level", "see")
    assert word() == "Look only, as above" and page()["why-1"]["label"] == "as above", page()
    said("level", "all")
    s.cmd("sheet", 1, "close")
    # On every desktop it is on none of them: what is said in general counts.
    s.cmd("pin", letter, "desktops", "on")
    said("desktop", out, 1, "box")
    assert try_it()
    said("level", "see")
    assert not try_it()
    s.alive()


def test_what_comes_of_a_window_they_may_use(s):
    """Somebody may only look, and use one window. What that one opens is theirs as well.
    What was started before they were limited, and comes late, is not."""
    out = screen_name(s)
    s.cmd("move", 1, 500, 300)
    shared = s.spawn_window(1, "foot -T shared")["id"]
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    said = lambda *words: s.cmd("person", alex.who, *words)

    def comes(command, by="shared"):
        known = set(s.windows())
        alex.cmd("click", *alex.spot(by, 150, 150))
        s.type(alex.cursor, command + "\n")
        return known

    said("level", "see")
    said("window", shared, "use")
    known = comes("foot -T second &")
    second = wait_for(lambda: set(s.windows()) - known, "the second one").pop()
    assert s.windows()[second]["opened_by"] == alex.who
    alex.cmd("click", *alex.spot("second", 100, 100))
    assert s.cursors()[alex.cursor]["focus"] == second
    s.cmd("close", second)
    wait_for(lambda: second not in s.windows(), "it to go")
    said("window", shared, "default")
    said("level", "all")
    known = comes("(sleep 1; foot -T late) &")
    said("desktop", out, 1, "box")
    late = wait_for(lambda: set(s.windows()) - known, "the late one").pop()
    time.sleep(0.2)
    assert "late" not in json.dumps(alex.see()["windows"]), alex.see()
    for w in alex.see()["windows"]:
        s.q.cmd("click", alex.cursor, w["x"] + w["width"] // 2, w["y"] + w["height"] // 2)
        assert s.cursors()[alex.cursor]["focus"] is None, w
    assert late in s.windows()
    s.alive()


def test_shared_desktop_from_qooers(s):
    """A change on an ordinary desktop in Qooers reaches the person it is about."""
    visitor = Own(s, "testing", home=True)
    level(s, visitor.cursor, "desktop", screen_name(s), 2, "nothing")
    qooers(s, visitor.who)
    click_row(s, "desk-2")
    click_row(s, "pick-see")
    tap(visitor, "clock")
    note = sheet_row(s, "notice-1", visitor.cursor)
    assert note["enabled"] and "Look only" in note["label"], note
    click_row(s, "notice-1", visitor.cursor)
    assert where(s, visitor) == (None, 2) and not s.notifications()
    s.cmd("sheet", 1, "close")
    window = Told(s, 1).new("Notebook")
    level(s, visitor.cursor, "window", window, "see")
    assert f"win-{window}" in qooers(s, visitor.who)
    assert "personal desktop must also be shared" in json.dumps(sheet(s))


def test_desktop_invitation_follows_its_name(s):
    """The label and the destination change together, even with history open."""
    visitor = Own(s, "testing", home=True)
    out = screen_name(s)
    level(s, visitor.cursor, "desktop", out, 2, "nothing")
    # The card in the corner, which says it without anybody asking.
    card = lambda: app_banner(visitor.picture())
    empty = card()
    qooers(s, visitor.who)
    click_row(s, "desk-2")
    click_row(s, "pick-see")
    s.cmd("sheet", 1, "close")
    second = wait_for(lambda: (now := card()) != empty and now, "the card")
    s.cmd("desktop-add", out, 1)
    third = wait_for(lambda: (now := card()) not in (second, empty) and now, "the card to say Desktop 3")
    s.cmd("desktop-remove", out, 1)
    wait_for(lambda: card() == second, "the card to say Desktop 2 again")
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: card() == third, "the card to follow it once more")
    tap(visitor, "clock")

    def title():
        return sheet_row(s, "notice-1", visitor.cursor)["label"].splitlines()[0]

    def drawn():
        rows = visitor.picture()
        return rows.crop((rows.width - 420, 40, rows.width, 260)).tobytes()

    assert title() == "Desktop 3"
    before = drawn()
    s.cmd("desktop-name", out, 3, text="Workshop")
    assert title() == "Workshop"
    wait_for(lambda: drawn() != before, "the open list to say Workshop")
    s.cmd("desktop-name", out, 3)
    s.cmd("desktop-remove", out, 1)
    assert title() == "Desktop 2"
    click_row(s, "notice-1", visitor.cursor)
    assert where(s, visitor) == (None, 2)
    s.cmd("desktop-remove", out, 2)
    tap(visitor, "clock")
    assert not any(r["id"].startswith("notice-") for r in sheet(s, visitor.cursor)["rows"])


def test_share_window_default(s):
    """A named visitor can inherit more than Everyone on a personal desktop."""
    owner, visitor = [Own(s, name, home=True) for name in ("Alex", "testing")]
    c = owner.cursor
    w = Told(s, c).new("Notes")
    level(s, visitor.cursor, "desktop", f"home:{owner.who}", 1, "use")
    s.cmd("sheet", c, "mine", w)
    click_row(s, f"let-{visitor.who}", c)
    assert mine_rows(s, c)["pick-undo"]["label"] == "Use the default for this window"
    assert mine_rows(s, c)["pick-type"]["on"]
    click_row(s, "pick-type", c)
    click_row(s, "pick-undo", c)
    assert not mine_rows(s, c)[f"let-{visitor.who}"]["said"]
    click_row(s, f"let-{visitor.who}", c)
    assert mine_rows(s, c)["pick-type"]["on"]


def test_take_needs_the_right_to_move(s):
    """To take a window along to another desktop is to move it."""
    app = Told(s, 1)
    w = app.new("mine")
    share, agent = lend(s, "windows=all", "Helper")
    cid = share["cursor"]
    level(s, cid, "window", w, "see+use")
    assert agent.cmd("focus", cid, w)["ok"]
    assert refused(agent.cmd("desktop", cid, 2, "take"), "denied")
    assert s.windows()[w]["desktop"] == 1 and s.cursors()[cid]["desktop"] == 1
    assert agent.cmd("desktop", cid, 2)["ok"] and s.windows()[w]["desktop"] == 1
    assert agent.cmd("desktop", cid, 1)["ok"] and agent.cmd("focus", cid, w)["ok"]
    level(s, cid, "window", w, "see+move+use")
    assert agent.cmd("desktop", cid, 2, "take")["ok"]
    assert s.windows()[w]["desktop"] == 2 and s.cursors()[cid]["desktop"] == 2


def test_kept_to_a_desktop_and_let_go(s):
    """What was said of somebody on one desktop is so again after they were kept
    to another for a while, and also if qoo was started anew meanwhile. That
    they were not to be on one at all is so again too."""
    out = screen_name(s)
    alex = Own(s, "Alex")
    rows = lambda: [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)]
    said = lambda: s.cmd("settings")["settings"][f"desktop_access.{out}"]
    kept = lambda: s.cmd("settings")["settings"].get("kept")
    # (That is what there was when qoo was started: see the settings below.)
    s.cmd("sheet", 1, "person", alex.who)
    assert rows() == ["all", "nothing", "nothing", "nothing"]
    click_row(s, "all")
    assert rows() == ["all", "see", "nothing", "all"] and kept() is None
    assert said() == "|n:Alex=see|n:Alex=nothing|"
    # One that is simply closed to them is not something to be let go of here.
    assert "all" not in {r["id"] for r in sheet(s)["rows"]}
    click_row(s, "only")
    assert rows() == ["all", "nothing", "nothing", "nothing"]
    assert (kept(), said()) == (f"n:Alex={out}:1", "|n:Alex=see|n:Alex=nothing|"), (kept(), said())
    row = sheet_row(s, "only")  # (it is so, and is not to be done twice)
    assert row["label"].startswith("Kept to") and not row["enabled"], row
    s.cmd("desktop-add", out)  # (nor are they let onto a new one)
    s.cmd("sheet", 1, "person", alex.who)
    assert sheet_row(s, "desk-5")["pick"] == "nothing" and "for now" in sheet_row(s, "desk-5")["value"]
    told = qooers(s, alex.who)
    assert "kept there" in told[f"person-{alex.who}"]["value"], told
    chips = [told[f"desk-{n}"]["label"] for n in range(1, 6)]
    assert chips == ["Everything", "Kept off", "Kept off", "Kept off", "Kept off"], chips
    assert [told[f"why-{n}"]["label"] for n in (1, 2)] == ["as above", "for now"], told
    s.cmd("sheet", 1, "person", alex.who)
    pick(s, "desk-4", "use")  # (said meanwhile: so it is, at once, and after)
    assert rows() == ["all", "nothing", "nothing", "use"] and kept() == f"n:Alex={out}:1+4", kept()
    # What is said of one by its cursor does not undo what they may do there.
    s.cmd("desktop-open", out, 2, alex.cursor, "on")
    s.cmd("sheet", 1, "person", alex.who)
    assert rows() == ["all", "see", "nothing", "use"], rows()
    # With one put in before it, and one taken away, it is still the same ones.
    s.cmd("desktop-remove", out, 1)
    s.cmd("sheet", 1, "person", alex.who)
    assert kept() == f"n:Alex={out}:1+3" and rows() == ["see", "nothing", "use", "nothing"], (kept(), rows())
    s.cmd("desktop-add", out, 1)
    s.cmd("sheet", 1, "person", alex.who)
    assert kept() == f"n:Alex={out}:1+4" and rows() == ["see", "nothing", "nothing", "use"], (kept(), rows())
    click_row(s, "all")
    assert rows() == ["see", "all", "nothing", "use"] and kept() is None
    s.alive()


test_kept_to_a_desktop_and_let_go.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=|n:Alex=see|n:Alex=nothing|\n"
    "kept=n:Alex=HEADLESS-1:1|n:Nobody=HEADLESS-1:2|broken|n:Alex\nperson.1=Alex|all|#102030\n")


def test_kept_to_a_desktop_whatever_comes(s):
    """Kept to a desktop is off all others: also when they were not here as one
    was added, or a screen was; and let go of is let go of on all of them, also
    of a screen that is not here just then."""
    out = screen_name(s)
    other = s.cmd("output-add", "1280x720", "SIDE")["name"]
    alex = Own(s, "Alex")
    level = lambda screen, n: (s.cmd("sheet", 1, "person", alex.who), sheet_row(
        s, f"desk-{n}" if screen == out else f"desk-{screen}-{n}")["pick"])[1]
    s.cmd("person", alex.who, "desktop", other, 2, "see")
    # Only one desktop on the screen it is of: nothing is closed there yet.
    for _ in range(3):
        s.cmd("desktop-remove", out, 2)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    s.cmd("desktop-add", out)
    assert (level(out, 1), level(out, 2), level(other, 1), level(other, 2)) == \
        ("use+move", "nothing", "nothing", "nothing")
    # They go, a third screen comes, and so do they.
    s.cmd("audience", alex.id, "end")
    third = s.cmd("output-add", "800x600", "THIRD")["name"]
    alex = Own(s, "Alex")
    assert level(third, 1) == "nothing" and level(out, 2) == "nothing"
    assert alex.now()["desktop"] == 1 and s.q.cmd("desktop", alex.cursor, 2)["ok"] is False
    # Let go of while the other one is not here: so it is there too, after.
    s.cmd("output-remove", other)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    s.cmd("output-add", "1280x720", "SIDE")
    assert [level(other, n) for n in (1, 2, 3)] == ["use+move", "see", "use+move"]
    assert "all" not in {r["id"] for r in sheet(s)["rows"]}
    # The one they are kept to is taken away: they wait, and are let onto no other.
    s.cmd("person", alex.who, "desktop", other, 2, "default")
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    s.cmd("desktop-remove", out, 1)
    assert alex.now()["waiting"], alex.now()
    assert s.cmd("settings")["settings"]["kept"] == f"n:Alex={out}:0"
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert not alex.now()["waiting"], alex.now()
    s.alive()


def test_kept_by_settings_that_are_damaged(s):
    """What cannot be read of where somebody is being kept to lets them onto no
    more than what can: they wait, and are let go of like anybody else."""
    kept = {p["name"]: p["kept"] for p in s.cmd("people")["people"]}
    nowhere = {"?": []}
    assert kept == {"1": None, "Alex": nowhere, "Kim": {"HEADLESS-1": [2]}, "Robin": nowhere, "Sam": nowhere,
                    "Jo": None}, kept
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    assert alex.now()["waiting"] and not kim.now()["waiting"] and kim.now()["desktop"] == 2
    s.cmd("desktop-add", "HEADLESS-1")  # (it is written anew, and is the same when read again)
    assert "n:Alex=?:0" in s.cmd("settings")["settings"]["kept"].split("|")
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert not alex.now()["waiting"] and s.cmd("desktop", alex.cursor, 3)["ok"]
    assert "Alex" not in s.cmd("settings")["settings"]["kept"]
    s.alive()


test_kept_by_settings_that_are_damaged.settings = (
    "kept=n:Alex=HEADLESS-1|n:Kim=HEADLESS-1:1x+2+99+-3|c:2x=HEADLESS-1:1|n:Robin=|n:Sam|n:Nobody=X:1|=|\n"
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Robin|all|#102030\n"
    "person.4=Sam|all|#102030\nperson.5=Jo|all|#102030\n")


def test_kept_to_a_desktop_of_one_screen(s):
    """With two screens, whoever is kept to a desktop is off those of the other
    as well, a person like an agent; and after it on all of them again."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    s.cmd("person", alex.who, "desktop", other, 2, "nothing")
    screens = lambda who: [[row["pick"] for row in sheet(s)["rows"] if row["id"].startswith(start) and
                            row["id"].count("-") == start.count("-")]
                           for start in ("desk-", f"desk-{other}-")]
    s.cmd("sheet", 1, "person", alex.who)
    assert screens(alex) == [["use+move"] * 4, ["use+move", "nothing", "use+move", "use+move"]], screens(alex)
    click_row(s, "only")
    assert screens(alex) == [["use+move"] + ["nothing"] * 3, ["nothing"] * 4], screens(alex)
    third = s.cmd("output-add", "800x600")["name"]  # (nor on one that comes meanwhile)
    s.cmd("sheet", 1, "person", alex.who)
    assert sheet_row(s, f"desk-{third}-1")["pick"] == "nothing"
    s.cmd("output-remove", third)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert screens(alex) == [["use+move"] * 4, ["use+move", "nothing", "use+move", "use+move"]], screens(alex)
    # An agent is kept to the screen for it, and no longer than that. If it was
    # lent one screen to begin with, it is still that one.
    for screen in (None, out):
        if screen:
            s.cmd("share-screen", share["id"], screen)
        s.cmd("sheet", 1, "person", person(s, lent))
        click_row(s, "only")
        assert s.cmd("shares")["shares"][-1]["screen"] == out
        assert not agent.cmd("move", lent, 1600 + 300, 300)["ok"] or s.cursors()[lent]["output"] == out
        click_row(s, "all")
        assert s.cmd("shares")["shares"][-1]["screen"] == screen, s.cmd("shares")
    s.cmd("share-screen", share["id"], "any")
    assert agent.cmd("move", lent, 1600 + 300, 300)["ok"] and s.cursors()[lent]["output"] == other
    s.alive()


def test_onto_a_desktop_of_another_screen(s):
    """The one desktop that is left to somebody is on another screen: that is
    where they are then, whether it is showing there or not. And with a screen of
    their own they can go to where somebody else is, wherever that may be."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    where = lambda cursor: (s.cursors()[cursor]["output"], s.cursors()[cursor]["desktop"])
    for cursor in (alex.cursor, lent):
        for showing in (1, 2):
            assert where(cursor)[0] == out
            who = person(s, cursor)
            s.cmd("person", who, "desktop", other, 1, "use")
            s.cmd("move", 1, 1600 + 300, 300)
            s.cmd("desktop", 1, showing)
            s.cmd("person", who, "level", "nothing")
            assert where(cursor) == (other, 1), (cursor, showing, s.cursors()[cursor])
            if cursor == alex.cursor:
                told = alex.now()
                assert (told["output"], told["desktop"], told["waiting"]) == (other, 1, False), told
            # And back.
            s.cmd("person", who, "desktop", out, 3, "use")
            s.cmd("person", who, "desktop", other, 1, "nothing")
            assert where(cursor) == (out, 3), s.cursors()[cursor]
            s.cmd("person", who, "level", "all")
            for screen, desktop in ((out, 3), (other, 1)):
                s.cmd("person", who, "desktop", screen, desktop, "default")
    # In the menu of somebody at another desktop: to where they are.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("move", 1, 1600 + 300, 300)
    s.cmd("desktop", 1, 2)
    s.cmd("sheet", alex.cursor, "qooer", 1)
    click_row(s, "go", alex.cursor)
    assert where(alex.cursor) == (other, 2) and s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("sheet", alex.cursor, "qooer", 1)
    assert "go" not in {r["id"] for r in sheet(s, alex.cursor)["rows"]}
    s.cmd("sheet", alex.cursor, "close")
    # And by a press of their name; not if they are there, or may not go. Nobody else moves.
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)["text"]
    s.cmd("desktop", 1, 3)
    alex.cmd("move", *alex.item("cursor", 1))
    assert "Click to go there" in tip()
    alex.cmd("click", *alex.item("cursor", 1))
    assert where(alex.cursor) == (other, 3) == where(1) and "Click to go" not in tip()
    alex.cmd("click", *alex.item("cursor", 1))
    assert where(alex.cursor) == (other, 3)
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "desktop", other, 2, "nothing")
    s.cmd("desktop", 1, 2)
    alex.cmd("move", 600, 400)
    if ("cursor", 1) in {(i["kind"], i["id"]) for i in s.cmd("panel", alex.cursor)["items"]}:
        alex.cmd("click", *alex.item("cursor", 1))
        assert "Click to go" not in tip()
    assert where(alex.cursor) == (other, 3) and where(1) == (other, 2)
    # An agent: to where it is, but an admin stops it with that.
    paused = lambda: next(x["paused"] for x in s.cmd("shares")["shares"] if x["cursor"] == lent)
    s.cmd("person", person(s, lent), "desktop", out, 3, "use")
    s.cmd("person", person(s, lent), "level", "nothing")
    assert where(lent) == (out, 3)
    alex.cmd("click", *alex.item("cursor", lent))
    assert where(alex.cursor) == (out, 3) and not paused()
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("click", *alex.item("desktop", 1))
    alex.cmd("click", *alex.item("cursor", lent))
    assert where(alex.cursor) == (out, 1) and paused()
    s.alive()


def test_each_gets_their_own_answer(s):
    """scripts/qoo-door has one line to qoo for everybody. Somebody goes while
    theirs is being answered: the next one does not get that answer. And one who
    has stopped reading does not hold up the watch over whether they are there."""
    door = script("qoo-door")
    door.PING, door.SILENT = 0.1, 0.5
    path = os.path.join(s.dir, "door-test.sock")

    async def slow(reader, writer):
        while line := await reader.readline():
            await asyncio.sleep(0.05)
            writer.write(json.dumps({"to": line.decode().strip()}).encode() + b"\n")

    async def run():
        server = await asyncio.start_unix_server(slow, path)
        qoo = door.Qoo()
        await qoo.open(path)
        for n in range(5):
            gone = asyncio.ensure_future(qoo.cmd("first", n))
            await asyncio.sleep(0.01 * n)
            gone.cancel()
            assert (await qoo.cmd("second", n))["to"] == f"second {n}"

        # Who left, came back and has just left again has all the time there is:
        # the end of the first time does not count.
        screen = door.Screen({"id": 7, "socket": "", "width": 800, "height": 600, "dense": 1})
        here = types.SimpleNamespace(turn=asyncio.Lock(), screens={3: screen}, qoo=qoo)
        screen.left = 2
        await door.Door.gone(here, 3, screen, 1)
        assert here.screens == {3: screen}
        await door.Door.gone(here, 3, screen, 2)
        assert not here.screens

        # (A browser that never reads: much has been sent to it already.)
        async def deaf(reader, writer):
            await asyncio.sleep(30)
        other = await asyncio.start_unix_server(deaf, path + "2")
        reader, writer = await asyncio.open_unix_connection(path + "2")
        writer.write(bytes(4 * 1024 * 1024))
        await asyncio.wait_for(door.Door.watch(door.Web(reader, writer)), 5)
        writer.transport.abort()
        other.close()
        server.close()
    asyncio.run(run())


def test_waiting_for_a_desktop(s):
    """Nothing is open to somebody with a screen of their own: they are told so,
    see nothing and nobody, and it is there again as soon as something is. That
    goes for somebody who comes in like that, too."""
    out = screen_name(s)
    s.cmd("move", 1, 800, 450)
    red = red_terminal(s, 1)
    alex = Own(s, "Alex", "1600x900")
    spot = alex.spot("foot", 80, 250)
    assert near(alex.pixel(*spot), RED)
    s.cmd("person", alex.who, "window", red, "use")  # (nor what is open to them on one that is not)
    s.cmd("person", alex.who, "level", "nothing")
    dark = alex.pixel(*spot)
    assert not near(dark, RED) and not alex.see()["windows"]
    said = lambda one: len(set(one.picture().crop((400, 380, 1200, 520)).getdata()))
    assert said(alex) > 8  # (words are there)
    assert not [i for i in alex.cmd("panel")["items"] if i["kind"] in ("desktop", "window")]
    assert s.q.cmd("click", alex.cursor, *spot)["ok"] in (True, False)
    assert s.cursors()[alex.cursor]["focus"] is None
    # Locked, it says that; and then this again.
    s.cmd("audience", alex.id, "size", "700x500")
    s.cmd("audience", alex.id, "size", "1600x900")
    assert said(alex) > 8
    robin = Own(s, "Alex")  # (the same person, who comes back)
    assert robin.id == alex.id
    for n in range(1, 5):
        s.cmd("person", "everyone", "desktop", out, n, "nothing")
    kim = Own(s, "Kim", "1600x900")
    assert said(kim) > 8 and not kim.see()["windows"]
    assert s.q.cmd("spawn", kim.cursor, text="foot")["ok"] is False
    s.cmd("person", kim.who, "desktop", out, 1, "use")
    wait_for(lambda: near(kim.pixel(*spot), RED), "it to be there for one")
    assert not near(alex.pixel(*spot), RED)
    s.cmd("person", alex.who, "desktop", out, 2, "use")
    assert alex.desktop() == 2 and kim.desktop() == 1
    assert red in s.windows()
    s.alive()


# Both are kept to a monitor. Anybody else would still have an open desktop at home.
test_waiting_for_a_desktop.settings = ("person.1=Kim|all|#123456\nperson.2=Alex|all|#654321\n"
                                       "kept=n:Kim=HEADLESS-1:1|n:Alex=HEADLESS-1:1\n")
