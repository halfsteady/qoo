"""Accounts, names, invitations and the Qooers app."""
import json
import os
import re
import time

from support import (
    qooctl, wait_for, Session, read, panel_item, sheet, sheet_row, person, press, CAN, may, pick, switch,
    row_in_view, click_row, qooers, chosen_of, desktops_of, shot_image, Reopening, one_replacement, put,
    Guest, Wire, Image_open, lend, screen_name, usable, refused, level, shared_start, Own, Told, ids,
    find_rows, CONTROLPLAINE_HERE,
)


def test_what_is_said_of_whom(s):
    """For everyone, or one by one; for a window, a desktop or everywhere. The
    nearest counts, and what is said of one before what is said of all."""
    out = screen_name(s)
    a = s.spawn_window(1, "foot -T a")["id"]
    s.cmd("move", 1, 1500, 850)
    share, one = lend(s, "windows=all", "one")
    other, two = lend(s, "windows=all", "two")
    first, second = share["cursor"], other["cursor"]
    can = lambda: (a in usable(one), a in usable(two))
    assert can() == (True, True)
    level(s, "everyone", "desktop", out, 1, "see")
    assert can() == (False, False)
    level(s, first, "desktop", out, 1, "use")
    assert can() == (True, False)
    level(s, "everyone", "window", a, "all")
    assert can() == (True, True)
    level(s, second, "window", a, "see")
    assert can() == (True, False)
    level(s, "everyone", "desktop", out, 1, "default")
    level(s, first, "desktop", out, 1, "default")
    level(s, "everyone", "window", a, "default")
    level(s, second, "window", a, "default")
    level(s, second, "level", "box")
    assert can() == (True, False)
    # One who was let look is not let more by it; and what is open to everyone is
    # not open to a guest from elsewhere, to whom each window is opened by itself.
    looks = s.cmd("share", "new-view", "three")["share"]
    three = qooctl.Qoo(s.env["QOO_SOCKET"])
    three.raw("as " + looks["token"])
    level(s, looks["cursor"], "level", "all")
    level(s, "everyone", "window", a, "all")
    assert [w["id"] for w in three.cmd("windows")["windows"]] == [a] and a not in usable(three)
    kim = s.cmd("audience", "new", "input=on", out, 1, "Kim")["audience"]["id"]
    assert not s.cmd("audience", kim, "see")["windows"]
    s.cmd("audience", kim, "window", a, "shown")
    assert len(s.cmd("audience", kim, "see")["windows"]) == 1
    s.cmd("audience", kim, "end")
    level(s, "everyone", "window", a, "default")
    # A person at the main screen is an admin, whom none of that is about.
    level(s, "everyone", "window", a, "see")
    s.cmd("focus", 1, a)
    assert s.cursors()[1]["focus"] == a and can() == (False, False)
    for words in (("0", "level", "all"), ("99", "level", "all"), ("everyone", "level", "all"), ("everyone",),
                  (person(s, first), "level", "some"), (person(s, first), "level", "default"),
                  (person(s, first), "admin", "on"), (person(s, 1), "admin", "off"), (person(s, first), "forget"),
                  (person(s, first), "window", 999, "see"), (person(s, first), "desktop", out, 9, "see"),
                  (person(s, first), "desktop", "nowhere", 1, "see"), (person(s, first), "opens", "perhaps")):
        assert s.q.cmd("person", *words)["ok"] is False, words
    # None of this is for a program to say.
    assert refused(one.cmd("person", person(s, first), "level", "all"), "denied")
    assert one.cmd("people")["ok"] is False
    s.alive()


def test_who_is_here_on_a_phone(s):
    """A viewer has no cursor. Only your own row opens a menu, with a tap
    anywhere in it or by going there with the keys."""
    alex = Own(s, "Alex", "390x844", home=True)
    s.cmd("audience", "new", "input=off", screen_name(s), 1, "Robin")
    c = alex.cursor
    for keys in (False, True):
        alex.cmd("sheet", "qooers")
        people = [r for r in sheet(s, c)["rows"] if r["id"].startswith("person-")]
        viewer = next(r for r in people if r["label"] == "Robin")
        assert viewer["value"] == "Look only", viewer
        assert [r["id"] for r in people if r["enabled"]] == [f"person-{alex.who}"]
        if keys:
            alex.cmd("key", "Tab")
            alex.cmd("key", "Return")
        else:
            click_row(s, f"person-{alex.who}", c)
        assert {"rename", "colour"} <= set(ids(s, alex))
        alex.cmd("key", "Escape")


def test_somebody_who_is_no_admin(s):
    """A second person at the main screen is held to what was said of them: with
    the mouse, in the menus, in the settings and with the keys."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T mine")["id"]
    box = s.windows()[a]
    two = s.new_cursor("Alex")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "level", "use")
    title = box["x"] + 100, box["y"] + 12
    s.cmd("click", two, box["x"] + 60, box["y"] + 90)
    assert s.cursors()[two]["focus"] == a
    s.q.cmd("drag", two, *title, title[0] + 100, title[1] + 80)
    s.cmd("key", two, "alt", "down")  # (with that held, a window is carried by any part of it)
    s.q.cmd("drag", two, box["x"] + 90, box["y"] + 90, box["x"] + 190, box["y"] + 150)
    s.cmd("key", two, "alt", "up")
    for chord in ("alt+q", "alt+m", "alt+f", "alt+Left"):
        s.cmd("key", two, chord)
    s.cmd("move", two, *title)
    assert "not move" in s.q.cmd("button", two, "right")["error"]
    time.sleep(0.2)
    now = s.windows()[a]
    assert (now["x"], now["y"], now["width"], now["minimized"]) == (box["x"], box["y"], box["width"], False), now
    assert not s.cursors()[two]["launcher"]
    # Settings: who is here, and nothing to say about them but their own name.
    s.cmd("sheet", two, "settings", "general")
    page = sheet(s, two)
    # (What their own keyboard does is theirs to say.)
    assert page["page"] == "qooers" and [r["id"] for r in page["rows"] if r.get("cells")] == ["shortcuts"], page
    assert "tail" in sheet_row(s, f"person-{who}", two) and "tail" not in sheet_row(s, f"person-{person(s, 1)}", two)
    click_row(s, f"person-{who}", two, part="tail")
    assert {r["id"] for r in sheet(s, two)["rows"] if r["kind"] == "item"} == {"rename", "colour", "settings"}
    s.cmd("sheet", two, "close")
    # The one who may says how much, in that one's menu.
    s.cmd("sheet", 1, "person", who)
    s.screenshot("person")
    pick(s, "level", "see")
    wait_for(lambda: s.cursors()[two]["focus"] is None, "it to be put out of the window")
    s.q.cmd("click", two, box["x"] + 60, box["y"] + 90)
    before = set(s.windows())
    s.cmd("key", two, "alt+Return")
    s.cmd("key", two, "alt+space")
    s.cmd("sheet", 1, "person", who)
    time.sleep(0.3)
    assert s.cursors()[two]["focus"] is None and set(s.windows()) == before
    # (What there is to search is what they see. Nothing is started from there.)
    s.type(two, "foot")
    menu = sheet(s, two)
    assert menu["query"] == "foot" and not menu["results"] and menu["run_row"] == -1, menu
    s.cmd("key", two, "Return")
    time.sleep(0.3)
    assert s.cursors()[two]["focus"] is None and set(s.windows()) == before
    s.cmd("launcher", two, "close")
    pick(s, "level", "all")
    s.cmd("drag", two, *title, title[0] + 100, title[1] + 80)
    wait_for(lambda: (s.windows()[a]["x"], s.windows()[a]["y"]) == (box["x"] + 100, box["y"] + 80), "it to be moved")
    s.alive()


def test_nobody_is_stuck_on_a_closed_desktop(s):
    """Kept off the desktop they are on, somebody at the main screen goes to
    another; where others stay, they have the bar to leave by."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T mine")["id"]
    box = s.windows()[a]
    two = s.new_cursor("Alex")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("move", two, 900, 600)
    s.cmd("person", who, "desktop", out, 1, "nothing")
    assert s.cmd("desktops")["screens"][0]["current"] == 1  # (the other one is on it still)
    # Nothing on it is theirs to touch...
    s.q.cmd("click", two, box["x"] + 60, box["y"] + 90)
    assert s.cursors()[two]["focus"] is None
    # ...and the way out is.
    s.cmd("click", two, *panel_item(s, "desktop", 2))
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[two]["here"]
    s.cmd("click", two, *panel_item(s, "desktop", 1))
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    s.cmd("person", who, "desktop", out, 1, "default")
    # Alone there: the screen turns. (There is an admin somewhere else.)
    s.cmd("person", Own(s, "Robin").who, "admin", "on")
    s.cmd("person", person(s, 1), "admin", "off")
    for cursor in (1, two):
        s.cmd("desktop", cursor, 2)
    s.cmd("cursor-remove", two)
    s.cmd("person", person(s, 1), "desktop", out, 2, "nothing")
    wait_for(lambda: s.cmd("desktops")["screens"][0]["current"] != 2, "the screen to turn")
    assert s.cursors()[1]["here"]
    # Never the last one they have.
    for d in (3, 4):
        s.cmd("person", person(s, 1), "desktop", out, d, "nothing")
    assert s.q.cmd("person", person(s, 1), "desktop", out, 1, "nothing")["ok"] is False
    s.alive()


def test_an_admin_is_not_limited(s):
    """An admin may do everything. Nothing can be said that takes any of it away, and
    what was said of them before they were one sleeps until they are none again."""
    out = screen_name(s)
    a = s.spawn_window(1, "foot -T mine")["id"]
    alex = Own(s, "Alex")
    kept = lambda: s.cmd("person", alex.who, "admin", "off")
    closed = lambda: [alex.cursor in ones for ones in desktops_of(s, "closed")]
    s.cmd("person", alex.who, "admin", "on")
    for words in (("desktop", out, 2, "nothing"), ("desktop", out, 2, "use"), ("window", a, "see")):
        told = s.q.cmd("person", alex.who, *words)
        assert told["ok"] is False and "admin" in told["error"], told
    assert "admin" in s.q.cmd("desktop-open", out, 2, alex.cursor, "off")["error"]
    # Nor is there anything about it in the menus: what is said there is for the others.
    s.cmd("sheet", 1, "person", alex.who)
    rows = {r["id"] for r in sheet(s)["rows"]}
    assert "admin" in rows and not [r for r in rows if r.startswith(("desk-", "win-", "only", "level", "opens"))], rows
    for about in (("window", a), ("desktop", out, 1)):
        s.cmd("sheet", 1, *about)
        rows = sheet(s)["rows"]
        assert [r["id"] for r in rows if r["id"].startswith("who-")] == ["who-everyone"], rows
        assert [r for r in rows if r["label"].startswith("Admins may do everything")], rows
    s.cmd("sheet", 1, "close")
    # What is said of everybody is not said of them, either.
    s.cmd("person", "everyone", "window", a, "nothing")
    assert [w["title"] for w in alex.see()["windows"]] == ["mine"]
    s.cmd("person", "everyone", "window", a, "default")
    # No admin, they are held to what is said of them; and that is there still
    # when they have been one for a while.
    kept()
    s.cmd("person", alex.who, "desktop", out, 2, "nothing")
    s.cmd("person", alex.who, "window", a, "box")
    assert closed() == [False, True, False, False] and alex.see()["windows"][0].get("box")
    s.cmd("person", alex.who, "admin", "on")
    assert closed() == [False] * 4 and alex.see()["windows"][0]["title"] == "mine"
    s.cmd("desktop", alex.cursor, 2)
    assert alex.desktop() == 2
    kept()
    assert closed() == [False, True, False, False] and alex.desktop() != 2
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("person", alex.who, "desktop", out, 2, "default")  # (to take it back is no limit)
    kept()
    assert closed() == [False] * 4
    # Kept to one desktop, and an admin: they may go anywhere.
    s.cmd("desktop", alex.cursor, 3)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    assert closed() == [True, True, False, True]
    click_row(s, "admin")
    assert closed() == [False] * 4 and not [r for r in sheet(s)["rows"] if r["id"] in ("only", "all")]
    s.cmd("desktop", alex.cursor, 1)
    assert alex.desktop() == 1
    # A guest is shown one thing, and is never an admin.
    s.cmd("sheet", 1, "close")
    guest = Guest(s)
    assert "guest" in s.q.cmd("person", person(s, guest.cursor), "admin", "on")["error"]
    s.alive()


def test_what_sleeps_is_not_told(s):
    """What was said of somebody who is an admin by now is not in a window's title, nor
    does it keep the window from being found; and it is both once they are none."""
    s.cmd("move", 1, 450, 350)
    w = s.spawn_window(1, "foot -T casebook sleep 600")["id"]
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    box = s.windows()[w]
    s.cmd("move", 1, 1500, 800)

    def title(name):
        s.cmd("focus", 1, w)
        return Image_open(s.screenshot(name)).crop((box["x"], box["y"],
            box["x"] + box["width"], box["y"] + 26)).tobytes()

    def found():
        s.cmd("send", w, "desktop", 2)
        rows = [r["title"] for r in find_rows(s, 1, "caseb")["windows"]]
        s.cmd("launcher", 1, "close")
        s.cmd("send", w, "desktop", 1)
        return rows
    plain = title("plain")
    assert found() == ["casebook"] and title("back") == plain
    s.cmd("person", alex.who, "window", w, "see")
    said = title("said")
    assert said != plain, "nothing in the title"
    assert found() == []
    for _ in range(2):
        s.cmd("person", alex.who, "admin", "on")
        assert title("asleep") == plain and found() == ["casebook"]
        for _ in range(2):  # (made anew for another reason, it is the same)
            s.cmd("pin", w, "top")
        assert title("anew") == plain
        s.cmd("person", alex.who, "admin", "off")
        assert title("again") == said and found() == []
    s.alive()


def test_who_is_no_admin_is_none_the_next_time(s):
    """Somebody with a mouse of their own at the main screen is no admin, and off a
    desktop. So it is after a restart. The first one there always is an admin."""
    home, out = Reopening(s), screen_name(s)
    admin = lambda q, c: next(p for p in q.cmd("people")["people"] if p["id"] == person(q, c))["admin"]
    with home.session("first") as q:
        two = q.new_cursor("two")
        q.cmd("person", person(q, two), "admin", "off")
        q.cmd("person", person(q, two), "desktop", out, 2, "nothing")
        three = q.new_cursor("three")
        q.cmd("person", person(q, three), "admin", "off")
    with open(home.env["QOO_SETTINGS"]) as f:
        text = f.read()
    with open(home.env["QOO_SETTINGS"], "w") as f:
        f.write(text.replace("|c:2=nothing", "c:1=nothing|c:2=nothing"))
    with home.session("again") as q:
        two, three = q.new_cursor("two"), q.new_cursor("three")
        assert [admin(q, c) for c in (1, two, three)] == [True, False, False]
        # (What was said of an admin, while that could be done, does not count.)
        assert desktops_of(q, "closed") == [[], [two], [], []] and q.cmd("desktops")["screens"][0]["current"] == 1
        q.cmd("person", person(q, three), "admin", "on")
        # Taken away on purpose: who has that number next is somebody else.
        q.cmd("cursor-remove", two)
        assert admin(q, q.new_cursor("another"))
    # Before that was kept, there was only what was said of them.
    with open(home.env["QOO_SETTINGS"], "w") as f:
        f.write("".join(line for line in text.splitlines(True) if not line.startswith("seat.")))
    with home.session("older") as q:
        assert [admin(q, q.new_cursor(name)) for name in ("two", "three")] == [False, True]


def test_the_main_screen_has_one_name(s):
    """Whoever is at the main screen is a number until they are given a name. Where that
    screen is its owner's alone it is called what it is, wherever that is read."""
    me, robin = person(s, 1), Own(s, "Robin")
    s.cmd("person", robin.who, "admin", "off")  # (who has the list in Settings; an admin has the app)
    pill = lambda: next(i for i in s.cmd("panel")["items"] if i["kind"] == "cursor" and i["id"] == 1)

    def names():
        s.cmd("sheet", 1, "person", me)
        menu = sheet(s)["title"].split("  ")[0]
        s.cmd("sheet", 1, "close")
        s.cmd("sheet", robin.cursor, "settings", "qooers")
        page = sheet_row(s, f"person-{me}", robin.cursor)["label"]
        s.cmd("sheet", robin.cursor, "close")
        s.cmd("move", 1, 700, 500)
        s.cmd("move", 1, *panel_item(s, "cursor", 1))
        tip = wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)["text"], "the note")
        return menu, page, tip.split("\n")[0].removesuffix(" (you)")
    assert names() == ("1",) * 3
    narrow = pill()["width"]
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    assert names() == ("Main screen",) * 3 and pill()["width"] > narrow + 40
    s.screenshot("named")
    assert qooers(s, me)[f"person-{me}"]["label"] == "Main screen"
    s.cmd("sheet", 1, "close")
    s.cmd("cursor-name", 1, "Desk")
    assert names() == ("Desk",) * 3
    s.alive()


def test_nobody_is_left_behind_by_what_is_said_of_them(s):
    """What somebody may do in general is less from now on, and one desktop is
    open to them all the same: that is where they are then. So it is for those
    with a screen of their own, for agents and for the main screen."""
    out = screen_name(s)
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    for who, cursor in ((alex.who, alex.cursor), (person(s, share["cursor"]), share["cursor"])):
        s.cmd("desktop", cursor, 3)
        s.cmd("person", who, "desktop", out, 2, "use")
        assert s.cursors()[cursor]["desktop"] == 3
        s.cmd("person", who, "level", "nothing")
        assert s.cursors()[cursor]["desktop"] == 2, s.cursors()[cursor]
        assert s.q.cmd("desktop", cursor, 3)["ok"] is False or s.cursors()[cursor]["desktop"] == 2
    # Somebody who is no admin any more is held to it from then on.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("desktop", alex.cursor, 4)
    assert alex.desktop() == 4
    s.cmd("person", alex.who, "admin", "off")
    assert alex.desktop() == 2
    # The main screen turns, if all who are at it are kept off what it shows.
    robin = Own(s, "Robin")
    s.cmd("person", robin.who, "admin", "on")
    me = person(s, 1)
    s.cmd("person", me, "admin", "off")
    s.cmd("person", me, "desktop", out, 2, "see")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("person", me, "level", "nothing")
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    s.alive()


def test_somebody_shows_themselves_out(s):
    """By their own hand, in their own menu and with their own mouse: which is
    being listened to just then. Or their cursor is removed by its number."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    for how in ("menu", "bar"):
        wire = Wire(alex.now()["socket"])
        wire.mouse()
        if how == "menu":
            s.cmd("sheet", alex.cursor, "qooer", alex.cursor)
            row = sheet_row(s, "end", alex.cursor)
            at, button = (row["x"] + row["width"] // 2, row["y"] + row["height"] // 2), 0x110
        else:
            at, button = alex.item("cursor", alex.cursor), 0x112
        # (All of it at once, and more after it.)
        wire.move(*at, 1200, 760)
        for state in (1, 0):
            wire.say(wire.pointer, 2, "III", 1, button, state)
            wire.say(wire.pointer, 4)
        try:
            for i in range(20):
                wire.move(300 + i, 300, 1200, 760)
            wire.sync()
        except OSError:
            pass  # (hung up on)
        s.alive()
        if how == "menu":
            wait_for(lambda: not s.cmd("audiences")["audiences"], "the screen to be gone")
            assert list(s.cursors()) == [1]
            alex = Own(s, "Alex")
    s.cmd("audiences")
    if not alex.now():
        alex = Own(s, "Alex")
    s.cmd("cursor-remove", alex.cursor)
    assert not s.cmd("audiences")["audiences"] and list(s.cursors()) == [1]
    again = Own(s, "Alex")
    assert again.who == alex.who and again.picture()
    s.alive()


def test_people_after_a_missing_row(s):
    """A gap or a broken line does not end the list. Saving compacts it,
    so an old copy at the far end cannot bring somebody back."""
    known = lambda q: {p["name"]: p for p in q.cmd("people")["people"] if p["known"]}
    assert set(known(s)) == {"Alex", "Sam", "Robin"}
    s.cmd("person", known(s)["Alex"]["id"], "level", "box")
    saved = read(s.env["QOO_SETTINGS"])
    assert saved.count("person.") == 3 and "person.65" not in saved
    again = Session("people-after-gap", settings=saved)
    try:
        levels = {name: p["level"] for name, p in known(again).items()}
        assert levels == {"Alex": "box", "Sam": "see", "Robin": "nothing"}, levels
    finally:
        again.close()


test_people_after_a_missing_row.settings = (
    "person.1=Alex|all|#102030\nperson.2=broken\nperson.3=Sam|see|#324567\n"
    "person.65=Robin|nothing|#987654\n")


def test_people_without_a_level(s):
    """Only the old name and colour together meant full access."""
    def check(q):
        people = {p["name"]: p for p in q.cmd("people")["people"] if p["known"]}
        assert people["Robin"]["level"] == "all"
        for name in ("Empty", "Short", "Extra", "Unknown", "Partial", "Missing"):
            assert set(people[name]["can"]) == may("see"), people[name]
        assert people["Robin"]["color"] == "#abcdef"
    check(s)
    s.cmd("person", "new", "Kim")
    again = Session("people-no-level", settings=read(s.env["QOO_SETTINGS"]))
    try:
        check(again)
    finally:
        again.close()


test_people_without_a_level.settings = (
    "person.1=Robin|#aBcDeF\nperson.2=Empty||\nperson.3=Short|#abc\n"
    "person.4=Extra|#123456|opens\nperson.5=Unknown|#12g456\n"
    "person.6=Partial|all?|#123456\nperson.7=Missing||#123456|opens\n")


def test_people_are_written_together(s):
    """One change in a list of people replaces the settings file just once."""
    people = [s.cmd("person", "new", text=f"Desk {n}")["person"] for n in range(6)]
    path = s.env["QOO_SETTINGS"]
    with one_replacement(path):
        s.cmd("person", people[2]["id"], "level", "see")
    saved = read(path)
    assert saved.count("person.") == len(people) and "Desk 2|see|" in saved
    s.alive()


test_people_are_written_together.settings = ""


def test_qooers_says_when_a_list_is_full(s):
    """A seat and a saved person can need separate rows. When the last
    row goes, the next change is explained, and can be retried."""
    other = s.new_cursor("Extra")
    who = person(s, other)
    s.cmd("person", who, "admin", "off")
    window = s.spawn_window(other, "foot -T Notes cat")["id"]
    out = screen_name(s)
    for n in range(64):
        saved = s.cmd("person", "new", text=f"Desk {n}")["person"]["id"]
        s.cmd("person", saved, "desktop", out, 2, "see")
        s.cmd("person", saved, "window", window, "see")

    def try_both():
        qooers(s, who)
        for row in ("desk-2", f"win-{window}"):
            click_row(s, row)
            click_row(s, "pick-close")
            s.cmd("key", 1, "Escape")
        s.cmd("sheet", 1, "close")

    try_both()
    notices = [n["body"] for n in s.notifications() if n["summary"] == "That was not done"]
    for what in ("window", "desktop"):
        assert any(what in notice and "full" in notice for notice in notices), notices
    assert str(who) not in s.windows()[window]["access"]["people"]
    s.cmd("person", saved, "forget")
    try_both()
    assert s.windows()[window]["access"]["people"][str(who)] == "use+move"
    assert f"c:{other}=use" in s.cmd("settings")["settings"]["desktop_access." + out]
    s.alive()


def test_many_named_accounts(s):
    """The last account still has its own rights after removing one in
    the middle, filling that place and starting again."""
    s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
    accounts = [s.cmd("person", "named", text=f"Desk {n}")["person"] for n in range(1, 64)]
    last = accounts[-1]
    out = screen_name(s)
    for account in accounts:
        s.cmd("person", account["id"], "desktop", out, 2, "see")
    assert "Too many" in s.q.cmd("person", "named", "Extra")["error"]
    assert s.cmd("person", "named", text=last["name"])["person"]["account"] == last["account"]
    removed = accounts[30]
    s.cmd("person", removed["id"], "forget")
    extra = s.cmd("person", "named", "Extra")["person"]
    s.cmd("person", extra["id"], "desktop", out, 2, "box")
    saved = read(s.env["QOO_SETTINGS"])
    assert removed["account"] not in saved
    again = Session("many-named", settings=saved)
    try:
        kept = {p["name"]: p["account"] for p in again.cmd("people")["people"] if p["named"]}
        assert len(kept) == 63 and removed["name"] not in kept
        assert kept[last["name"]] == last["account"] and kept["Extra"] == extra["account"]
        rights = again.cmd("settings")["settings"]["desktop_access." + out]
        assert f"n:{last['name']}=see" in rights and "n:Extra=box" in rights
    finally:
        again.close()


test_many_named_accounts.settings = ""


def test_first_owner_at_capacity(s):
    """A full list of people with individual settings still has room for
    the machine's first owner, without forgetting somebody to make space."""
    known = lambda q: {p["name"]: p for p in q.cmd("people")["people"] if p["known"]}
    before = known(s)
    assert len(before) == 64
    assert "name" in s.q.cmd("person", "new", text=" | ")["error"]
    assert "Too many" in s.q.cmd("person", "new", text="Extra")["error"]
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    assert owner["owner"] and owner["admin"]
    assert known(s).keys() == before.keys() | {"Owner"}
    assert "Too many" in s.q.cmd("person", "named", "Extra")["error"]
    assert "cannot be used" in s.q.cmd("person", "named", text=" | ")["error"]
    saved = read(s.env["QOO_SETTINGS"])
    again = Session("owner-at-capacity", settings=saved)
    try:
        assert known(again).keys() == known(s).keys()
        assert known(again)["Owner"]["owner"]
        assert all(known(again)[name]["level"] == "see" for name in before)
    finally:
        again.close()


test_first_owner_at_capacity.settings = "".join(
    f"person.{n}=Desk {n}|see|#778899\n" for n in range(1, 65))


def test_people_are_known_by_name(s):
    """What was said of somebody is so the next time; a name is one line, and
    whoever is forgotten is somebody new."""
    who = {p["name"]: p for p in s.cmd("people")["people"]}
    assert set(who) == {"1", "Alex", "Robin"}, who
    assert (who["Alex"]["level"], who["Alex"]["color"], who["Alex"]["known"]) == ("see", "#102030", True)
    assert who["Robin"]["level"] == "all" and not who["Robin"]["here"]
    settings = lambda: s.cmd("settings")["settings"]
    odd = s.cmd("person", "new", text="  Sam | the, \"first\"=  \u202e\ufeff")["person"]
    assert odd["name"] == "Sam the first" and settings()["person.3"].startswith("Sam the first|use+move|#")
    assert s.cmd("person", "new", text="Alex")["person"]["id"] == who["Alex"]["id"]
    s.cmd("person", odd["id"], "level", "box")
    s.cmd("person", who["Alex"]["id"], "desktop", screen_name(s), 2, "nothing")
    assert settings()["person.3"].startswith("Sam the first|box|")
    assert settings()["desktop_access." + screen_name(s)] == "*=see|n:Alex=nothing||"
    qooers(s, odd["id"])
    assert chosen_of(s, "level-") == {"box"}
    click_row(s, f"person-{who['Alex']['id']}")
    click_row(s, "forget")
    click_row(s, "confirm")
    assert "Alex" not in {p["name"] for p in s.cmd("people")["people"]}
    assert settings()["person.1"].startswith("Robin|") and "person.3" not in settings()
    assert settings()["desktop_access." + screen_name(s)] == "*=see|||"
    assert set(s.cmd("person", "new", text="Alex")["person"]["can"]) == may("use+move")
    assert s.q.cmd("person", "new", text=" | ")["ok"] is False
    for n in range(72):
        s.q.cmd("person", "new", text=f"Number {n}")
    assert len([p for p in s.cmd("people")["people"] if p["known"]]) == 64
    # One more: whoever has been gone longest is forgotten for it, if nobody
    # ever said anything about them.
    known = lambda: [p["name"] for p in s.cmd("people")["people"] if p["known"]]
    was = known()
    s.cmd("person", "new", text="One more")
    assert len(known()) == 64 and "One more" in known() and "Robin" not in known(), (was, known())
    # (Not the next two: one may only see boxes, one is kept off a desktop.)
    oldest = [p for p in s.cmd("people")["people"] if p["known"] and p["name"] != "Sam the first"][:2]
    s.cmd("person", oldest[0]["id"], "desktop", screen_name(s), 2, "nothing")
    s.cmd("person", "new", text="And one")
    assert len(known()) == 64 and {"And one", "Sam the first", oldest[0]["name"]} <= set(known()), known()
    assert oldest[1]["name"] not in known()
    for p in s.cmd("people")["people"]:
        if p["known"]:
            s.cmd("person", p["id"], "level", "see")
    assert s.q.cmd("person", "new", text="Too many")["ok"] is False and "Too many" not in known()
    s.alive()


test_people_are_known_by_name.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=*=see|||\n"
    "person.1=Alex|see|#102030\nperson.2=Robin|#102030\n")


def test_removing_a_place_forgets_its_name_and_colour(s):
    """Whoever is given the number next is somebody else."""
    two = s.new_cursor()
    before = s.cursors()[two]
    s.cmd("cursor-name", two, "Bench")
    s.cmd("cursor-color", two, "#123456")
    assert s.cmd("settings")["settings"][f"qooer.{two}"] == "Bench|#123456"
    s.cmd("cursor-remove", two)

    def check(q):
        assert q.new_cursor() == two
        now = q.cursors()[two]
        assert (now["name"], now["color"]) == (before["name"], before["color"]), now
        settings = q.cmd("settings")["settings"]
        assert f"qooer.{two}" not in settings and settings["qooer.3"] == "Desk|#102030"

    check(s)
    again = Session("removed-name", settings=read(s.env["QOO_SETTINGS"]))
    try:
        check(again)
    finally:
        again.close()


test_removing_a_place_forgets_its_name_and_colour.settings = "qooer.3=Desk|#102030\n"


def test_cursor_removed_while_a_monitor_is_away(s):
    """Removing a seat also removes its exceptions on unplugged monitors.
    A new mouse with the same number starts fresh."""
    def admin(q, cursor):
        who = person(q, cursor)
        return next(p["admin"] for p in q.cmd("people")["people"] if p["id"] == who)

    two = s.new_cursor("Second")
    assert two == 2 and not admin(s, two)
    s.cmd("cursor-remove", two)

    def check(q):
        settings = q.cmd("settings")["settings"]
        assert settings["desktop_access.HDMI-A-1"] == "n:c:2=see,c:20=box||*=see|", settings
        assert "desktop_access.DP-1" not in settings
        assert "desktop_access.HEADLESS-1" not in settings
        assert settings["desktop_closed.DP-2"] == "|20||12", settings
        assert "desktop_closed.DP-3" not in settings
        another = q.new_cursor("Another")
        assert another == two and admin(q, another)

    check(s)
    again = Session("removed-seat", settings=read(s.env["QOO_SETTINGS"]))
    try:
        check(again)
    finally:
        again.close()


test_cursor_removed_while_a_monitor_is_away.settings = (
    "person.1=c:2|see|#123456\ndesktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=|c:2=nothing||\n"
    "desktop_access.HDMI-A-1=n:c:2=see,c:2=use,c:20=box|c:2=see|*=see,c:2=nothing|\n"
    "desktop_access.DP-1=||c:2=see|\n"
    "desktop_closed.DP-2=2|2,20,2||12,2\ndesktop_closed.DP-3=||2|\n")


def test_what_was_closed_before_is_closed(s):
    """Settings from before there were people: a cursor that was kept off a
    desktop still is."""
    two = s.new_cursor("two")
    assert desktops_of(s, "closed") == [[], [two], [], []]
    s.cmd("person", person(s, two), "desktop", screen_name(s), 3, "nothing")
    settings = s.cmd("settings")["settings"]
    assert settings["desktop_access.HEADLESS-1"] == "|c:2=nothing|c:2=nothing|" and \
        "desktop_closed.HEADLESS-1" not in settings, settings
    s.alive()


test_what_was_closed_before_is_closed.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_closed.HEADLESS-1=|2||\nqooer.2=two|#34c759\n")


def test_who_signed_in_is_known_again(s):
    """After a restart they are who they were, by their account. A line that was
    damaged makes nobody an admin."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert [(n, people[n]["admin"], people[n]["entry"], people[n]["login"], people[n]["opens"]) for n in
            ("Sam", "Alex", "Kim", "Robin", "Jo", "Twin")] == [
        ("Sam", True, "in", "me@example.com", True), ("Alex", False, "in", "alex@example.com", True),
        ("Kim", False, "out", "kim@example.com", True), ("Robin", False, "in", None, True),
        ("Jo", False, "asked", "jo@example.com", True), ("Twin", False, "in", None, True)], people
    # (What a file from before says of them is what it said then, close and all.)
    assert set(people["Robin"]["can"]) == may("all") and set(people["Alex"]["can"]) == may("own"), people
    # Whose machine it is stays known: that is one person, who is let in and an admin.
    assert [n for n in people if people[n]["owner"]] == ["Sam"], people
    assert not s.q.cmd("person", people["Sam"]["id"], "admin", "off")["ok"]
    s.cmd("cursor-color", Own(s, "Robin").cursor, "#123456")  # (it is written anew)
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Alex|see+open|#102030|account=ts:8|login=alex@example.com" in lines and \
        "Kim|all|#102030|account=ts:9|login=kim@example.com|out" in lines, lines
    assert s.cmd("person", "signed", "ts:8", "alex@new.example", "Whoever")["person"]["name"] == "Alex"
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Alex|see+open|#102030|account=ts:8|login=alex@new.example" in lines, lines
    s.alive()


test_who_signed_in_is_known_again.settings = (
    "person.1=Sam|all|#102030|account=ts:7|login=me@example.com|admin|owner\n"
    "person.2=Alex|see|#102030|login=alex@example.com|account=ts:8|opens|owner\n"
    "person.3=Kim|all|#102030|admin|owner|account=ts:9|login=kim@example.com|out\nperson.4=Robin|all|#102030|admin|login=me@example.com\n"
    "person.5=Jo|all|#102030|asked|account=ts:10|login=jo@example.com\n"
    "person.6=Twin|all|#102030|account=ts:7|login=me@example.com|admin\n")


def test_which_windows_a_named_account_opened(s):
    """The main screen, the owner's own screen and a named one each open
    a window. The named account keeps its windows when it comes back."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]["id"]
    work = s.cmd("person", "named", "Studio")["person"]["id"]

    def join(who):
        return shared_start(s, s.cmd("audience", "new", f"person={who}", "screen=1000x700"))

    own, studio = join(owner), join(work)
    main = person(s, 1)
    assert len({main, owner, work}) == 3
    windows = {}
    for who, cursor in ((main, 1), (owner, own["cursor"]), (work, studio["cursor"])):
        windows[who] = s.spawn_window(cursor, f"foot -T Window{who} cat")["id"]
    s.cmd("audience", studio["id"], "end")
    again = join(work)
    assert person(s, again["cursor"]) == work
    assert {w["opened_by"]: w["id"] for w in s.windows().values()} == windows
    owner_cursor = own["cursor"]
    rows = qooers(s, work, owner_cursor)
    assert "theirs" in rows[f"win-{windows[work]}"]["label"]
    assert all(f"win-{windows[who]}" not in rows for who in (owner, main))
    s.cmd("person", work, "window", windows[owner], "see")
    s.cmd("person", work, "window", windows[main], "see")
    assert "you opened it" in sheet_row(s, f"title-{windows[owner]}", owner_cursor)["value"]
    assert "Main screen opened it" in sheet_row(s, f"title-{windows[main]}", owner_cursor)["value"]
    s.alive()


def test_renaming_a_named_account_with_exceptions(s):
    """A named account keeps its desktop and window settings when renamed
    before and during a visit. Clearing the name leaves it as it was."""
    s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
    work = s.cmd("person", "named", "Work")["person"]
    who, out = work["id"], screen_name(s)
    win = s.spawn_window(1, "foot -T Document cat")["id"]
    s.cmd("person", who, "desktop", out, 2, "nothing")
    s.cmd("person", who, "window", win, "box")

    def rename(name, addition):
        qooers(s, who)
        click_row(s, "rename")
        if addition:
            s.type(1, addition + "\n")
        else:
            for _ in name:
                s.cmd("key", 1, "BackSpace")
            s.cmd("key", 1, "Return")
        saved = next(p for p in s.cmd("people")["people"] if p["id"] == who)
        assert (saved["name"], saved["account"]) == (name + addition, work["account"]), saved
        settings = s.cmd("settings")["settings"]
        assert settings["desktop_access." + out] == f"|n:{name + addition}=nothing||"
        assert s.windows()[win]["access"]["people"][str(who)] == "box"
        s.cmd("sheet", 1, "close")

    rename("Work", "")
    rename("Work", " one")
    screen = s.cmd("audience", "new", f"person={who}", "screen=1000x700")["audience"]
    rename("Work one", " more")
    rename("Work one more", "")
    assert s.cursors()[screen["cursor"]]["name"] == "Work one more"
    s.cmd("audience", screen["id"], "end")
    s.cmd("person", who, "forget")
    assert "desktop_access." + out not in s.cmd("settings")["settings"]
    assert str(who) not in s.windows()[win].get("access", {}).get("people", {})
    s.alive()


def test_named_accounts_are_kept(s):
    """What was made is there after a restart, with its rights, and is nobody's to sign in to."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert [(n, people[n]["named"], people[n]["entry"], people[n]["admin"], people[n]["level"]) for n in
            ("Sam", "Work", "Films")] == [("Sam", False, "in", True, "all"), ("Work", True, "in", False, "see"),
                                          ("Films", True, "in", True, "all")], people
    refused = lambda *words, **more: s.q.cmd(*words, **more).get("error", "")
    assert "usage" in refused("person", "signed", "qoo:0123456789abcdef", "me@example.com", "Me")
    assert "usage" in refused("person", "signed", "owner", "qoo:0123456789abcdef", "me@example.com", "Me")
    assert s.cmd("person", "named", text="Work")["person"]["id"] == people["Work"]["id"]
    new = s.cmd("person", "named", text="Über uns")["person"]
    assert re.fullmatch("qoo:[0-9a-f]{16}", new["account"]) and new["account"] != people["Work"]["account"], new
    for name, why in (("Sam", "called that already"), ("", "cannot be used"), ("a|b", "cannot be used"), (40 * "x", "cannot be used")):
        assert why in refused("person", "named", text=name), name
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Work|see+open|#102030|account=qoo:0123456789abcdef" in lines, lines
    assert [line for line in lines if line.startswith("Über uns|use+move|")][0].endswith("|account=" + new["account"]), lines
    s.cmd("person", people["Work"]["id"], "forget")
    assert not any("0123456789abcdef" in v for v in s.cmd("settings")["settings"].values())
    s.alive()


test_named_accounts_are_kept.settings = (
    "person.1=Sam|all|#102030|account=ts:7|login=me@example.com|admin|owner\n"
    "person.2=Work|see|#102030|opens|account=qoo:0123456789abcdef|out\n"
    "person.3=Films|all|#102030|account=qoo:fedcba9876543210|admin\n")


def test_named_accounts_need_an_owner(s):
    """Where nobody signs in there is nobody whose they could be."""
    told = s.q.cmd("person", "named", text="Work")
    assert not told["ok"] and "whoever this machine belongs to" in told["error"], told
    assert "new-named" not in qooers(s)
    s.alive()


def test_the_qooers_app(s):
    """Everybody is in one place, for admins: who wants to come in, who is here, and
    what each of them may do in general, on a desktop and with a window."""
    out = screen_name(s)
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    sam = signed("owner", "ts:7", "sam@example.com", "Sam")
    robin = signed("ts:8", "robin@example.com", "Robin")["id"]
    kim = signed("ts:9", "kim@example.com", "Kim")["id"]
    # It is in Apps, for one, and behind Admin in the bar of the main screen.
    s.cmd("launcher", 1, "open")
    s.type(1, "qooers\n")
    wait_for(lambda: (sheet(s) or {}).get("kind") == "qooers", "it to open from Apps")
    s.cmd("key", 1, "Escape")
    assert not sheet(s)
    s.cmd("click", 1, *panel_item(s, "admin"))
    told = ids()
    assert {f"in-{robin}", f"out-{robin}", f"in-{kim}", "invite", "lend"} <= set(told), told
    assert told[f"person-{robin}"]["value"] == "robin@example.com" and not told[f"person-{robin}"]["enabled"], told
    # Let in, and what they may do is next. Kept out, they are not asked about again.
    click_row(s, f"in-{robin}")
    assert people()["Robin"]["entry"] == "in" and sheet(s)["person"] == robin and not ids().get(f"in-{robin}")
    click_row(s, f"out-{kim}")
    assert people()["Kim"]["entry"] == "out" and "not let in" in ids()[f"person-{kim}"]["value"]
    # In general: any of six, and each stays where it is. Whoever may not even look can
    # still open apps of their own.
    assert chosen_of(s, "level-") == may("use+move")
    where = {name: (ids()[f"level-{name}"]["x"], ids()[f"level-{name}"]["y"]) for name in CAN}
    for name in ("nothing", "box", "nothing+open", "box+open", "see", "own", "see+move", "see+type", "see+close",
                 "use+close", "all"):
        switch(s, "level-", name)
        assert set(people()["Robin"]["can"]) == may(name), (name, people()["Robin"])
        assert where == {n: (ids()[f"level-{n}"]["x"], ids()[f"level-{n}"]["y"]) for n in CAN}
    # What needs to be seen goes with it, and brings it along. A box is in place of it.
    click_row(s, "level-box")
    assert chosen_of(s, "level-") == {"open", "box"}
    click_row(s, "level-see")
    assert chosen_of(s, "level-") == {"open", "see"}
    click_row(s, "level-see")
    assert chosen_of(s, "level-") == {"open"}
    click_row(s, "level-type")
    assert chosen_of(s, "level-") == {"see", "type", "open"}
    switch(s, "level-", "see")
    # On a desktop: from its picture or the word under it. Escape and a click beside the list
    # change nothing.
    chips = lambda: [(ids()[f"desk-{n}"]["label"], ids()[f"desk-{n}"]["said"]) for n in (1, 2, 3, 4)]
    why = lambda n: ids()[f"why-{n}"]["label"]
    level_on = lambda n: s.cmd("settings")["settings"].get(f"desktop_access.{out}", "").split("|")[n - 1:n]
    assert chips() == [("Look only", False)] * 4 and why(1) == "as above", chips()
    click_row(s, "desk-2")
    assert ids()["pick-undo"]["on"] and ids()["pick-undo"]["label"] == "As in general: Look only", ids()
    s.cmd("key", 1, "Escape")
    assert sheet(s) and "pick-undo" not in ids()
    click_row(s, "pic-2")
    page = sheet(s)
    s.cmd("click", 1, page["x"] + 300, page["y"] + 20)
    assert "pick-undo" not in ids() and chips()[1] == ("Look only", False)
    click_row(s, "pic-2")
    switch(s, "pick-", "use")  # (they stay, for the next one)
    s.cmd("key", 1, "Escape")
    assert "pick-see" not in ids() and chips()[1] == ("Type", True) and "=use" in level_on(2)[0], (chips(), level_on(2))
    assert (why(1), why(2)) == ("as above", "set here")
    # (Beside long words there is no room to say it: then it is left out, not cut off.)
    s.cmd("person", robin, "level", "see+open")
    wait_for(lambda: chips()[0][0] == "Look, own apps", "the longer words")
    assert "why-1" not in ids() and why(2) == "set here", ids()
    s.cmd("person", robin, "level", "see")
    wait_for(lambda: why(1) == "as above", "the shorter ones")
    # What is said of everybody there is what follows, once nothing is said of them.
    s.cmd("person", "everyone", "desktop", out, 2, "box")
    click_row(s, "desk-2")
    assert chosen_of(s, "pick-") == may("use") and ids()["pick-undo"]["label"] == "As for everybody else there: Grey box", ids()
    click_row(s, "pick-undo")
    wait_for(lambda: "=use" not in level_on(2)[0], "it to be taken back")
    assert chips()[1] == ("Grey box", False) and why(2) == "as for all", (chips(), why(2))
    s.cmd("person", "everyone", "desktop", out, 2, "default")
    # Off all of them but one: not off that one, too.
    for n in (1, 2, 3):
        click_row(s, f"desk-{n}")
        click_row(s, "pick-see")
        s.cmd("key", 1, "Escape")
    click_row(s, "desk-4")
    click_row(s, "pick-see")
    assert ids()["pick-see"]["on"] and ids()["pick-undo"]["on"]
    s.cmd("key", 1, "Escape")
    assert chips()[3] == ("Look only", False) and [n for n in s.notifications() if "last desktop" in n["body"]], chips()
    for n in (1, 2, 3):
        click_row(s, f"desk-{n}")
        click_row(s, "pick-undo")
    # The table has the same, for everybody at once, and what is said of whoever is not in it.
    click_row(s, "tab-table")
    told = ids()
    assert told[f"cell-{robin}-0"]["label"] == "Look only" and told[f"cell-{robin}-2"]["label"] == "Look only", told
    assert told["cell-0-0"]["enabled"] and f"row-{kim}" not in told, told
    # (An admin has one square for all of it, which says so and is not to be pressed.)
    assert [(r["label"], r["enabled"]) for i, r in told.items() if i.startswith(f"cell-{sam['id']}")] == \
        [("Everything", False)], told
    click_row(s, f"cell-{robin}-3")
    switch(s, "pick-", "all")
    s.cmd("key", 1, "Escape")
    assert ids()[f"cell-{robin}-3"]["label"] == "Everything" and ids()[f"cell-{robin}-3"]["said"]
    click_row(s, f"cell-{robin}-0")
    assert "pick-undo" not in ids()  # (in general something is always said)
    click_row(s, "pick-open")
    s.cmd("key", 1, "Escape")
    assert people()["Robin"]["opens"] and ids()[f"cell-{robin}-1"]["label"] == "Look, own apps"
    click_row(s, "cell-0-4")
    switch(s, "pick-", "see")
    s.cmd("key", 1, "Escape")
    assert ids()["cell-0-4"]["said"] and level_on(4)[0].startswith("*=see"), level_on(4)
    click_row(s, "cell-0-0")
    click_row(s, "pick-move")
    s.cmd("key", 1, "Escape")
    assert s.cmd("settings")["settings"]["people.level"] == "use" and ids()["cell-0-1"]["label"] == "Type"
    click_row(s, f"row-{robin}")  # (a name goes to their page)
    assert (sheet(s)["page"], sheet(s)["person"]) == ("people", robin)
    # An admin may do everything, so there is nothing to choose; the owner stays one.
    click_row(s, "admin")
    assert people()["Robin"]["admin"]
    assert not [i for i in ids() if i.startswith(("level-", "desk-", "pic-", "win-"))], ids()
    click_row(s, "admin")
    assert not people()["Robin"]["admin"] and "level-see" in ids()
    click_row(s, f"person-{sam['id']}") if f"person-{sam['id']}" in ids() else s.cmd("sheet", 1, "qooers", sam["id"])
    assert not {"admin", "door", "forget", "level-see"} & set(ids()), ids()
    # Shown out, and forgotten.
    click_row(s, f"person-{robin}")
    assert ids()["door"]["label"] == "Keep out"
    click_row(s, "door")
    assert people()["Robin"]["entry"] == "out" and ids()["door"]["label"] == "Let in"
    click_row(s, "forget")
    click_row(s, "confirm")
    assert "Robin" not in people() and sheet(s)["person"] != robin
    s.alive()


def test_qooers_open_warning(s):
    """An admin sees whose files and sign-ins are shared before allowing Open."""
    alex = Own(s, "Alex", "390x750@2", home=True, touch=True)
    s.cmd("person", alex.who, "admin", "on")
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    qooers(s, robin, alex.cursor)
    row = row_in_view(s, "level-open", alex.cursor)
    assert row["visible"] and row["enabled"], row
    assert row["value"] == "They run as you, with your files and sign-ins", row


def test_qooers_on_touch_tablets(s):
    """Mine and Qooers keep their wide layout, with the same targets as on a phone."""
    alex = Own(s, "Alex", "820x1180", home=True, touch=True)
    s.cmd("person", alex.who, "admin", "on")
    app = Told(s, alex.cursor)
    app.new("Notes")
    for size, touch in (("820x1180+touch", True), ("884x1104+touch", True), ("884x1104", False)):
        s.cmd("audience", alex.id, "size", size)
        for page, buttons in (("qooers", ("invite", "lend")), ("mine", ("go", "share", "close-it"))):
            alex.cmd("sheet", page)
            menu = sheet(s, alex.cursor)
            rows = {r["id"]: r for r in menu["rows"]}
            assert not menu["alone"]
            assert rows["close"]["width"] == rows["close"]["height"] == (44 if touch else 34), size
            for button in buttons:
                row = rows[button]
                assert row["visible"] and row["height"] == (42 if touch else 32), (size, row)

    # Without the panel, a change of input can leave the area exactly as it was.
    for page in ("mine", "qooers"):
        alex.cmd("sheet", page)
        for suffix, height in (("+touch", 44), ("", 34)):
            s.cmd("audience", alex.id, "size", "884x1104" + suffix)
            assert sheet_row(s, "close", alex.cursor)["height"] == height


test_qooers_on_touch_tablets.config = "panel = off\n"


def test_qooers_initials(s):
    """The letter stands out on dark and light circles, even after somebody has left."""
    alex = Own(s, "Alex", "390x750@2")
    s.cmd("person", alex.who, "admin", "on")
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    alex.cmd("move", 370, 720)
    rows = qooers(s, cursor=alex.cursor)

    def luminance(rgb):
        def linear(v):
            c = v / 255
            return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
        return sum(linear(v) * w for v, w in zip(rgb, (.2126, .7152, .0722)))

    def check(who):
        r = rows[f"person-{who}"]
        x, y = 2 * (r["x"] + 25), 2 * r["y"] + r["height"]
        im = alex.picture()
        # The most common colour inside the circle is the fill. Sample the solid strokes too.
        pixels = im.crop((x - 20, y - 20, x + 20, y + 20)).getcolors(1600)
        fill = luminance(max(pixels)[1])
        ink = [luminance(rgb) for count, rgb in pixels if count >= 5]
        assert max((max(ink) + .05) / (fill + .05), (fill + .05) / (min(ink) + .05)) >= 4.5, who

    check(robin)
    for colour in ("#123456", "#fee883"):
        s.cmd("cursor-color", alex.cursor, colour)
        check(alex.who)


def test_qooers_table_explains_the_order(s):
    """The order of the settings stays in view, even on the last row."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    for n in range(24):
        s.cmd("person", "new", text=f"Desk {n}")
    for c in (1, alex.cursor):
        qooers(s, "table", c)

        def rule():
            rows = sheet(s, c)["rows"]
            assert not any("follow from the first column" in r["value"] for r in rows)
            return next(r for r in rows if "Window settings come first" in r["value"])

        text = rule()
        assert text["value"] == "Window settings come first, then desktop settings, then general ones."
        assert text["visible"] and text["height"] <= (22 if c == 1 else 40), text
        assert text["y"] + text["height"] <= sheet_row(s, "column-0", c)["y"]
        for _ in range(8):
            s.cmd("key", c, "Page_Down")
        assert sheet_row(s, "row-0", c)["visible"]
        assert rule()["visible"] and rule()["y"] == text["y"]


def test_qooers_keys_after_a_change(s):
    """Keys stay with the person just admitted or declined and with the
    desktop arrows at the ends of the permissions table."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x844")["audience"]["cursor"]

    def reach(name):
        for _ in range(30):
            if sheet(s, c)["at"] == name:
                return
            s.cmd("key", c, "Tab")
        raise AssertionError(name)

    def press_and_check(name, expected):
        reach(name)
        s.cmd("key", c, "Return")
        assert sheet(s, c)["at"] == expected and sheet_row(s, expected, c)["visible"], sheet(s, c)["at"]

    for c in (1, phone):
        for decision in ("in", "out"):
            who = s.cmd("person", "signed", f"ts:{c}-{decision}", f"{c}-{decision}@example.invalid", "Jess")["person"]
            qooers(s, cursor=c)
            press_and_check(f"{decision}-{who['id']}", f"person-{who['id']}")
    qooers(s, "table", phone)
    assert not sheet_row(s, "before", phone)["enabled"]
    press_and_check("after", "before")
    assert not sheet_row(s, "after", phone)["enabled"]
    press_and_check("before", "after")


def test_qooers_new_is_always_in_reach(s):
    """The owner can start a new account at either end of a long list."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    for n in range(40):
        s.cmd("person", "named", text=f"Studio {n}")
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    for c in (1, phone):
        first = qooers(s, cursor=c)["new-named"]
        assert first["visible"] and first["enabled"], first
        s.cmd("move", c, first["x"] + 4, sheet(s, c)["y"] + 200)
        s.cmd("scroll", c, 100)
        last = sheet_row(s, "new-named", c)
        assert last["visible"] and last["y"] == first["y"]
        for name in ("invite", "lend"):
            other = sheet_row(s, name, c)
            assert other["visible"] and other["x"] >= last["x"] + last["width"]
        click_row(s, "new-named", c)
        s.type(c, "Draft")
        assert sheet_row(s, "make-name", c)["label"] == "Draft"
        s.cmd("key", c, "Escape")
        assert sheet_row(s, "new-named", c)["visible"]


def test_qooers_find_people(s):
    """A search belongs to the list. Names being edited and the choice of a
    level have their own keys, and a short list needs no search field."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    one = s.cmd("person", "named", text="North Studio")["person"]["id"]
    two = s.cmd("person", "named", text="South Studio")["person"]["id"]
    for tab in ("people", "table"):
        assert "find" not in qooers(s, tab, phone)
    s.cmd("person", "named", text="Zoé")
    for n in range(35):
        s.cmd("person", "named", text=f"Desk {n}")
    s.cmd("audience", "new", f"person={two}", "screen=640x480")
    for c in (1, phone):
        key = lambda k: s.cmd("key", c, k)
        rows = lambda: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
        names = lambda prefix: {r["label"] for i, r in rows().items() if i.startswith(prefix)}
        qooers(s, cursor=c)
        assert "find" in rows() and rows()["find"]["visible"]
        if c == phone:
            click_row(s, "find", c)
        s.type(c, "OÉ")
        assert names("person-") == {"Zoé"}
        key("BackSpace")
        assert "North Studio" in names("person-")
        key("Escape")
        s.type(c, "TH st")
        assert names("person-") == {"North Studio", "South Studio"}
        s.type(c, "x")
        assert not names("person-") and rows()["no-match"]["visible"]
        assert "level-see" not in rows() and "door" not in rows()
        key("BackSpace")
        assert len(names("person-")) == 2
        key("Escape")
        assert len(names("person-")) >= 40
        s.type(c, "nort")
        key("Return")
        assert sheet(s, c)["person"] == one and "level-see" in rows()
        click_row(s, "rename", c)
        s.type(c, " Draft")
        assert rows()["name"]["label"] == "North Studio Draft"
        key("Escape")
        if c == phone:
            click_row(s, "back", c)
        assert names("person-") == {"North Studio"}
        click_row(s, "clear-find", c)
        click_row(s, "tab-table", c)
        click_row(s, "find", c)
        s.type(c, "outh")
        assert names("row-") == {"South Studio"}
        click_row(s, f"cell-{two}-1", c)
        s.type(c, "x")
        key("Escape")
        assert "pick-title" not in rows() and names("row-") == {"South Studio"}
        key("Escape")
        assert "row-0" in rows() and len(names("row-")) >= 40
        key("Escape")
        assert not sheet(s, c)
    s.alive()


def test_long_names_in_qooers(s):
    """The end of a name still distinguishes two accounts or desktops. The
    choice of permissions spells out which person and which desktop."""
    out = screen_name(s)
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    who = s.cmd("person", "named", text="W" * 37 + "01")["person"]["id"]
    for i in (1, 2):
        s.cmd("desktop-name", out, i, text=f"Project sketches and notes {i}")
    own = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]
    for c in (1, own["cursor"]):
        def field():
            r = sheet_row(s, "name", c)
            assert r["visible"]
            im = shot_image(s.cmd("shot", "screen", out) if c == 1 else s.cmd("shot", "audience", own["id"]))
            x, y = r["x"], r["y"]
            return im.crop((x, y, x + r["width"], y + r["height"])).tobytes()

        qooers(s, who, c)
        click_row(s, "rename", c)
        before = field()
        s.cmd("key", c, "BackSpace")
        s.type(c, "2")
        assert field() != before
        s.cmd("key", c, "Escape")
        click_row(s, "tab-table", c)
        header = sheet_row(s, "column-1", c)
        assert header["visible"] and header["height"] > 22 and header["label"].endswith("notes 1"), header
        click_row(s, f"cell-{who}-1", c)
        title = sheet_row(s, "pick-title", c)
        assert title["visible"] and title["height"] > 22 and title["label"].endswith(header["label"]), title
        switch(s, "pick-", "see", c)
        s.cmd("key", c, "Escape")
        assert sheet_row(s, f"cell-{who}-1", c)["label"] == "Look only"
    s.alive()


def test_keys_in_a_long_list_of_accounts(s):
    """Paging moves through the focused list. After editing or switching pages
    a key still works on the person one can see."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    people = [s.cmd("person", "named", text=f"Production reference and design team {i:02d}")["person"]["id"]
              for i in range(1, 41)]
    for who in people[:3]:
        s.cmd("audience", "new", f"person={who}", "screen=640x480")
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    for c in (1, phone):
        key = lambda name: s.cmd("key", c, name)
        row = lambda name: sheet_row(s, name, c)
        at = lambda: sheet(s, c)["at"]

        def reach(name):
            for _ in range(80):
                if at() == name:
                    assert row(name)["visible"]
                    return
                key("Tab")
            raise AssertionError((name, at()))

        s.cmd("sheet", c, "settings", "qooers")
        click_row(s, "qooers", c)
        first = f"person-{people[0]}"
        reach(first)
        key("Page_Down")
        assert not row(first)["visible"] and at().startswith("person-") and row(at())["visible"]
        key("Down")
        assert not row(first)["visible"] and row(at())["visible"]
        key("Page_Up")
        assert row(first)["visible"]
        who = people[-4]
        target = f"person-{who}"
        reach(target)
        key("Return")
        reach("rename")
        key("Return")
        key("Escape")
        assert at() == "rename" and row("rename")["visible"]
        if c == phone:
            key("Escape")
            assert at() == target and row(target)["visible"]
            key("Down")
            assert at() == f"person-{people[-3]}"
            key("Up")
        else:
            reach(target)
        # The same person is now in the group at the top.
        arrived = s.cmd("audience", "new", f"person={who}", "screen=640x480")["audience"]
        assert at() == target and row(target)["visible"], (c, at(), row(target))
        s.cmd("audience", arrived["id"], "end")
        click_row(s, "tab-table", c)
        key("Page_Down")
        assert at().startswith("row-") and row(at())["visible"]
        key("Down")
        assert not row(f"row-{people[0]}")["visible"]
        for _ in range(7):
            key("Page_Down")
        table = f"row-{who}"
        assert row(table)["visible"]
        click_row(s, table, c)
        click_row(s, "tab-table", c)
        assert row(table)["visible"]
        click_row(s, table, c)
        reach("forget")
        key("Return")
        assert at() == "cancel" and row("confirm")["visible"]
        key("Tab")
        assert at() == "confirm"
        key("Return")
        assert all(p["id"] != who for p in s.cmd("people")["people"])
        people.remove(who)
    s.alive()


def test_named_accounts_on_a_phone(s):
    """Coming back from the last account, or from New, keeps one's place in a long list."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    accounts = [s.cmd("person", "named", text=f"Desk {n}")["person"] for n in range(1, 21)]
    c = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    last = accounts[-1]["id"]
    row = f"person-{last}"
    key = lambda name: s.cmd("key", c, name)
    assert not qooers(s, cursor=c)[row]["visible"]
    for _ in range(32):
        if sheet(s, c)["at"] == row:
            break
        key("Tab")
    assert sheet(s, c)["at"] == row and sheet_row(s, row, c)["visible"]
    key("Return")
    assert sheet(s, c)["at"] == "level-see"
    key("Down")
    key("Return")
    assert chosen_of(s, "level-", c) == may("use")
    click_row(s, "rename", c)
    s.type(c, " notes\n")
    click_row(s, "back", c)
    edited = sheet_row(s, row, c)
    assert edited["label"] == "Desk 20 notes" and edited["visible"], edited
    click_row(s, "new-named", c)
    s.type(c, "Draft")
    key("Escape")
    assert sheet_row(s, "new-named", c)["visible"]
    assert len([p for p in s.cmd("people")["people"] if p["named"]]) == 20
    # A desktop on the next page of columns, near the bottom of the table.
    click_row(s, "tab-table", c)
    for _ in range(5):
        key("Page_Down")
    for _ in range(3):
        if not sheet_row(s, "after", c)["enabled"]:
            break
        click_row(s, "after", c)
    cell = f"cell-{last}-4"
    assert sheet_row(s, cell, c)["visible"]
    click_row(s, cell, c)
    switch(s, "pick-", "see", c)
    key("Escape")
    assert sheet_row(s, cell, c)["label"] == "Look only"
    assert not sheet_row(s, f"cell-{accounts[-2]['id']}-4", c)["said"]
    s.alive()


def test_confirm_forgetting(s):
    """Only an explicit second choice removes an account or forgets a person."""
    s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
    for name, kind, verb in (("Studio", "named", "Remove"), ("Robin", "new", "Forget")):
        who = s.cmd("person", kind, text=name)["person"]["id"]
        here = lambda: any(p["id"] == who for p in s.cmd("people")["people"])
        for page in ("qooers", "person"):
            for key in ("Escape", "Return"):
                s.cmd("sheet", 1, page, who)
                click_row(s, "forget")
                assert here()
                now = sheet(s)
                label = f"{verb} {name}"
                assert sheet_row(s, "confirm")["label"] == label
                if page == "qooers":
                    assert now["at"] == "cancel" and sheet_row(s, "pick-title")["label"] == label + "?"
                else:
                    assert now["rows"][now["selected"]]["id"] == "cancel" and now["title"] == label + "?"
                s.cmd("key", 1, key)
                assert here() and not any(r["id"] == "confirm" for r in (sheet(s) or {}).get("rows", []))
                if page == "person":
                    back = sheet(s)
                    assert back and back["rows"][back["selected"]]["id"] == "forget"
                    assert sheet_row(s, "forget")["visible"]
                    s.cmd("key", 1, "Escape")
                    assert not sheet(s)
        s.cmd("sheet", 1, "person", who)
        click_row(s, "forget")
        click_row(s, "confirm")
        assert not here()


def test_the_qooers_app_makes_accounts(s):
    """A new account by its name, and what it may do is next. It is renamed and removed there too."""
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    s.cmd("person", "new", text="Robin")
    qooers(s)
    # With the mouse and a name. Nothing is made of no name, nor of one that somebody has.
    click_row(s, "new-named")
    assert ids()["new-named"]["on"] and not ids()["make"]["enabled"] and "Only you" in json.dumps(sheet(s)), ids()
    s.type(1, "Robin")
    assert ids()["make-name"]["label"] == "Robin" and ids()["make"]["enabled"]
    click_row(s, "make")
    wait_for(lambda: any("called that already" in n["body"] for n in s.notifications()), "it to be said")
    assert ids()["make-name"]["label"] == "Robin" and not people()["Robin"]["named"]
    for _ in range(5):
        s.cmd("key", 1, "BackSpace")
    s.type(1, " Work ")
    click_row(s, "make")
    work = people()["Work"]
    assert work["named"] and sheet(s)["person"] == work["id"] and "make" not in ids(), ids()
    assert "Named account" in ids()["about"]["label"] and "door" not in ids() and chosen_of(s, "level-") == may("use+move"), ids()
    switch(s, "level-", "see")
    assert people()["Work"]["level"] == "see"
    # The list says what each may do; and of one that is there for some desktops only, for how many.
    short = lambda: ids()[f"person-{work['id']}"]["may"]
    assert short() == "Look only"
    click_row(s, "level-see")
    assert short() == "Nothing"
    for n, word in ((1, "1 desktop"), (3, "2 desktops")):
        s.cmd("person", work["id"], "desktop", screen_name(s), n, "all")
        wait_for(lambda: short() == word, word)
        s.cmd("person", "everyone", "desktop", screen_name(s), 4, "nothing")
    click_row(s, "level-see")
    # With the keys: then they are at what it may do.
    click_row(s, "new-named")
    s.type(1, "Films\n")
    assert (sheet(s)["person"], sheet(s)["at"]) == (people()["Films"]["id"], "level-see"), sheet(s)
    # Another thought: nothing is made by leaving, whichever way.
    for leave in (lambda: s.cmd("key", 1, "Escape"), lambda: click_row(s, f"person-{work['id']}"),
                  lambda: click_row(s, "new-named"), lambda: click_row(s, "invite"), lambda: click_row(s, "tab-table"),
                  lambda: s.cmd("sheet", 1, "qooers")):
        if "new-named" not in ids():
            qooers(s)
        click_row(s, "new-named")
        s.type(1, "Half")
        leave()
        assert sheet(s) and "make" not in ids() and "Half" not in people(), ids()
    # Another name, though it is not here. The rights are still that one's.
    qooers(s, work["id"])
    click_row(s, "rename")
    s.type(1, " one\n")
    assert people()["Work one"]["id"] == work["id"] and people()["Work one"]["level"] == "see", people()
    click_row(s, "rename")
    for _ in range(8):
        s.cmd("key", 1, "BackSpace")
    s.type(1, "Films\n")
    assert "Work one" in people() and people()["Films"]["id"] != work["id"]
    # In as that one it is among those who are here, and can be shown out, not kept out.
    told = s.cmd("audience", "new", f"person={work['id']}", "screen=1000x700")["audience"]
    wait_for(lambda: ids().get("door", {}).get("label") == "Show out", "it to be here")
    assert "forget" not in ids()
    s.cmd("sheet", 1, "person", work["id"])
    assert "enter" not in ids() and "Only the owner can come in" in json.dumps(sheet(s)), sheet(s)
    qooers(s, work["id"])
    click_row(s, "door")
    assert told["id"] not in [a["id"] for a in s.cmd("audiences")["audiences"]] and people()["Work one"]["entry"] == "in"
    assert ids()["forget"]["label"] == "Remove this account"
    click_row(s, "forget")
    click_row(s, "confirm")
    assert "Work one" not in people() and "has gone" in ids()["gone"]["label"]
    # On a phone it is a page of its own, with a way back.
    c = s.cmd("audience", "new", f"person={people()['Sam']['id']}", "screen=390x750")["audience"]["cursor"]
    qooers(s, cursor=c)
    click_row(s, "new-named", c)
    assert {"back", "make-name", "make"} <= set(ids(c)) and "new-named" not in ids(c)
    s.cmd("key", c, "Escape")
    assert "new-named" in ids(c)
    click_row(s, "new-named", c)
    s.type(c, "Phone\n")
    assert sheet(s, c)["person"] == people()["Phone"]["id"] and "level-see" in ids(c)
    s.alive()


def test_the_qooers_app_about_who_is_here(s):
    """Going to where they are, a name, a colour, their windows, the end of a loan or a
    visit; and it follows what happens while it is open."""
    out = screen_name(s)
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    alex = Own(s, "Alex")
    mine = s.terminal(1, os.path.join(s.dir, "mine"))["id"]
    s.cmd("sheet", 1, "qooers", alex.who)
    assert ids()["door"]["label"] == "Show out" and "go" not in ids()  # (they are on this desktop)
    s.cmd("desktop", alex.cursor, 3)
    wait_for(lambda: "go" in ids(), "it to follow them")
    # Their window is in it as theirs; mine once something is said of it.
    foot = s.spawn_window(alex.cursor, "foot -T Notes")["id"]
    wait_for(lambda: f"win-{foot}" in ids(), "their window")
    assert "theirs" in ids()[f"win-{foot}"]["label"] and "opened it" not in ids()[f"title-{foot}"]["value"], ids()
    assert ids()[f"title-{foot}"]["label"] == "Notes" and f"win-{mine}" not in ids()
    s.cmd("person", alex.who, "window", mine, "box")
    wait_for(lambda: ids().get(f"win-{mine}", {}).get("label") == "Grey box", "what was said of mine")
    click_row(s, f"win-{mine}")
    assert "pick-open" not in ids() and ids()["pick-box"]["on"]
    click_row(s, "pick-see")
    assert ids()[f"win-{mine}"]["label"] == "Look only"
    click_row(s, "pick-undo")
    wait_for(lambda: f"win-{mine}" not in ids(), "nothing to be said of it any more")
    # A name is typed where it is. Escape leaves it, one that is taken is refused.
    click_row(s, "rename")
    s.type(1, "x")
    s.cmd("key", 1, "Escape")
    assert ids()["name"]["label"] == "Alex" and sheet(s)
    click_row(s, "rename")
    for _ in "Alex":
        s.cmd("key", 1, "BackSpace")
    s.type(1, "Zoé\n")
    wait_for(lambda: s.cursors()[alex.cursor]["name"] == "Zoé", "the new name")
    assert ids()["name"]["label"] == "Zoé" and ids()[f"person-{alex.who}"]["label"] == "Zoé"
    was = s.cursors()[alex.cursor]["color"]
    click_row(s, "colour")
    assert s.cursors()[alex.cursor]["color"] != was
    # A desktop that is being asked about goes, and the ones after it have other numbers.
    click_row(s, "desk-2")
    assert "pick-undo" in ids()
    s.cmd("desktop-remove", out, 2)
    wait_for(lambda: "pick-undo" not in ids() and "desk-4" not in ids(), "the question to go")
    assert desktops_of(s, "current") == 1
    click_row(s, "go")
    wait_for(lambda: not sheet(s) and desktops_of(s, "current") == 2, "to be where they are")
    # On an infinite desktop, what they are in is brought into view.
    s.cmd("desktop-infinite", out, 1, "on")
    s.cmd("desktop", alex.cursor, 1)
    far = s.spawn_window(alex.cursor, "foot -T Far")["id"]
    s.cmd("desktop", 1, 1)
    s.cmd("view", 1, "pan", 6000, 0)
    s.cmd("desktop", 1, 2)
    s.cmd("focus", alex.cursor, far)
    s.cmd("sheet", 1, "qooers", alex.who)
    wait_for(lambda: "go" in ids(), "the way to them")
    gone = s.cmd("view", 1)
    click_row(s, "go")
    wait_for(lambda: desktops_of(s, "current") == 1 and s.cmd("view", 1)["view"]["x"] < 3000, "their window in view")
    s.cmd("desktop-infinite", out, 1, "off")
    # An agent is one of them: paused, sent on, ended.
    share, agent = lend(s, "helper @ Studio")
    who = person(s, share["cursor"])
    told = qooers(s, who)
    assert "admin" not in told and told["door"]["label"] == "End the loan" and "from Studio" in told["about"]["label"], told
    click_row(s, "pause")
    assert s.cursors()[share["cursor"]]["shared"]["paused"] is True and ids()["pause"]["label"] == "Go on"
    click_row(s, "pause")
    assert s.cursors()[share["cursor"]]["shared"]["paused"] is False
    # It and guests have no such app: they are told nothing by it.
    assert not agent.cmd("sheet", share["cursor"], "qooers")["ok"]
    click_row(s, "door")
    wait_for(lambda: share["cursor"] not in s.cursors() and f"person-{who}" not in ids(), "the loan to end")
    # One that only looks is offered no more than that.
    share, _ = lend(s, "watcher", how="new-view")
    told = qooers(s, person(s, share["cursor"]))
    assert [n for n in CAN if told[f"level-{n}"]["enabled"]] == ["see", "box"]
    assert "look only" in told["level-type"]["value"], told
    click_row(s, "level-box")
    assert chosen_of(s, "level-") == {"box"}
    # Shown out while their page is open: it is about somebody else then.
    s.cmd("sheet", 1, "qooers", alex.who)
    click_row(s, "door")
    wait_for(lambda: not alex.now(), "their screen to go")
    wait_for(lambda: sheet(s)["person"] != alex.who or "door" not in ids(), "the page to say so")
    s.alive()


def test_the_qooers_app_on_two_screens(s):
    """Desktop two on one screen is independent of desktop two on another.
    Unplugging the screen whose desktop is being edited dismisses the choice."""
    first = screen_name(s)
    side = s.cmd("output-add", "1280x720", "SIDE")["name"]
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    s.cmd("move", 1, 300, 300)
    s.cmd("sheet", 1, "settings", "qooers")
    click_row(s, "qooers")
    assert sheet(s)["kind"] == "qooers"
    click_row(s, f"person-{robin}")
    click_row(s, f"desk-{first}-2")
    switch(s, "pick-", "see")
    s.cmd("key", 1, "Escape")
    # Four desktops per screen. Page across to the second screen in the table.
    click_row(s, "tab-table")
    assert sheet_row(s, f"cell-{robin}-2")["label"] == "Look only"
    click_row(s, "after")
    assert side in sheet_row(s, "column-8")["label"]
    assert side in sheet_row(s, "column-6")["label"]
    click_row(s, f"cell-{robin}-6")
    switch(s, "pick-", "box")
    s.cmd("key", 1, "Escape")
    click_row(s, f"row-{robin}")
    assert sheet_row(s, f"desk-{first}-2")["label"] == "Look only"
    assert sheet_row(s, f"desk-{side}-2")["label"] == "Grey box"
    click_row(s, f"desk-{side}-2")
    assert sheet_row(s, "pick-box")["on"]
    s.cmd("output-remove", side)
    assert sheet_row(s, "desk-2")["label"] == "Look only"
    assert not any(r["id"].startswith("pick-") for r in sheet(s)["rows"])
    s.alive()


def test_the_qooers_app_pictures(s):
    """The same window appears in the picture as an app, a box, or nothing,
    according to what the person looking at that desktop may see."""
    out = screen_name(s)
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    window = s.spawn_window(1, "foot -T Notes")["id"]
    put(s, window, 240, 150)
    s.cmd("person", robin, "window", window, "see")
    qooers(s, robin)

    def picture(n):
        p = row_in_view(s, f"pic-{n}")
        s.cmd("move", 1, 5, 5)
        x, y = p["x"], p["y"]
        image = shot_image(s.cmd("shot", "screen", out))
        return image.crop((x, y, x + p["width"], y + p["height"])).tobytes()

    seen, empty = picture(1), picture(2)
    assert seen != empty
    for level in ("box", "nothing", "see"):
        click_row(s, f"win-{window}")
        switch(s, "pick-", level)
        s.cmd("key", 1, "Escape")
        now = picture(1)
        if level == "box":
            assert now not in (seen, empty)
        else:
            assert now == (empty if level == "nothing" else seen), level
    s.alive()


def test_admin_button_at_a_limited_place(s):
    """The same button opens different pages for two people at the monitor."""
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    two = s.new_cursor("Bench")
    s.cmd("person", person(s, two), "admin", "off")
    for cursor, page, words in [(1, "qooers", "all qooers"), (two, "settings", "who is here")]:
        x, y = panel_item(s, "admin")
        s.cmd("move", cursor, x, y)
        tip = wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == cursor)["text"], "Admin tip")
        s.cmd("click", cursor, x, y)
        assert sheet(s, cursor)["kind"] == page
        assert words in tip, tip
        s.cmd("key", cursor, "Escape")
        s.cmd("move", cursor, 250, 300)


def test_the_qooers_app_is_for_admins(s):
    """Others get to see who is here, and nothing of what an admin has open; and somebody
    who is no admin any more has it no longer."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("sheet", robin.cursor, "qooers")
    told = sheet(s, robin.cursor)
    assert told["kind"] == "settings" and {f"person-{alex.who}", f"person-{robin.who}"} <= {r["id"] for r in told["rows"]}, told
    assert not {"qooers", "lend"} & {r["id"] for r in told["rows"]}, told
    assert "admin" not in [i["kind"] for i in robin.cmd("panel")["items"]]
    s.cmd("sheet", robin.cursor, "close")
    # Nor is it in their picture.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("move", alex.cursor, 5, 755)
    time.sleep(0.4)
    before = robin.picture()
    s.cmd("sheet", alex.cursor, "qooers", robin.who)
    time.sleep(0.4)
    spot = (300, 100, 900, 600)
    assert robin.picture().crop(spot).tobytes() == before.crop(spot).tobytes()
    assert alex.picture().crop(spot).tobytes() != before.crop(spot).tobytes()
    # On the screen that everybody looks at, an agent sees that there is something, and no more.
    share, agent = lend(s, "windows=all", "helper")
    s.cmd("sheet", 1, "qooers", robin.who)
    page = sheet(s)
    middle = (page["x"] + 20, page["y"] + 60, page["x"] + page["width"] - 20, page["y"] + page["height"] - 20)
    seen = lambda: shot_image(agent.cmd("shot", "cursor", share["cursor"])).crop(middle)
    wait_for(lambda: len(seen().getcolors(9) or range(9)) == 1, "nothing of it to be there")
    s.cmd("sheet", 1, "qooers", "table")
    time.sleep(0.4)
    assert len(seen().getcolors(9)) == 1
    s.cmd("sheet", 1, "close")
    # It says what is so now, and goes when it is not theirs to see.
    row = next(r for r in sheet(s, alex.cursor)["rows"] if r["id"] == "level-see")
    s.cmd("person", alex.who, "admin", "off")
    if sheet(s, alex.cursor):
        alex.cmd("click", row["x"] + 20, row["y"] + 20)
    wait_for(lambda: (sheet(s, alex.cursor) or {}).get("kind") != "qooers", "it to close")
    assert next(p for p in s.cmd("people")["people"] if p["id"] == robin.who)["level"] == "use"
    s.alive()


def test_two_admins_check_the_same_box(s):
    """Both see the same Admin or Paused switch, or Let in. Two people
    asking for it to change the same way must have that effect once."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    robin = s.cmd("person", "signed", "ts:7", "robin@example.invalid", "Robin")["person"]["id"]
    share, _ = lend(s, "helper")
    agent = person(s, share["cursor"])

    def both(menu, who, name):
        for c in (1, alex.cursor):
            s.cmd("sheet", c, menu, who)
            row_in_view(s, name, c)
        was = sheet_row(s, name, alex.cursor)
        click_row(s, name)
        latest = sheet_row(s, name, alex.cursor)
        if (was["on"], was["label"]) == (latest["on"], latest["label"]):
            click_row(s, name, alex.cursor)  # (the same request is still offered)

    def now():
        return next(p for p in s.cmd("people")["people"] if p["id"] == robin)

    wrong = []
    for name, entry in (("end", "out"), ("enter", "in")):
        s.cmd("person", robin, "enter", "off" if entry == "in" else "on")
        for c in (1, alex.cursor):
            s.cmd("sheet", c, "person", robin)
        row_in_view(s, name, alex.cursor)
        click_row(s, name)
        assert now()["entry"] == entry
        click_row(s, name, alex.cursor)  # (nothing moves in a menu that is open)
        if now()["entry"] != entry:
            wrong.append(name)
        s.cmd("key", alex.cursor, "Escape")
    for menu in ("person", "qooers"):
        s.cmd("person", robin, "admin", "off")
        both(menu, robin, "admin")
        if not now()["admin"]:
            wrong.append((menu, "admin"))
        s.cmd("share-pause", share["id"], "off")
        both(menu, agent, "pause")
        if not s.cursors()[share["cursor"]]["shared"]["paused"]:
            wrong.append((menu, "pause"))
    assert not wrong, wrong


def test_two_admins_change_permissions(s):
    """The second click should never undo the first person's other choice.
    In particular the Everyone row may come from several people's settings."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("person", alex.who, "admin", "on")
    window = s.spawn_window(alex.cursor, "foot -T notes")["id"]
    out = screen_name(s)
    target = f"who-{robin.who}"
    wrong = []
    for menu, row in [(("person", robin.who), "level"), (("person", robin.who), "desk-2"),
                      (("desktop", out, 3), target), (("desktop", out, 4), "who-everyone"),
                      (("window", window), target), (("window", window), "who-everyone")]:
        for c in (1, alex.cursor):
            s.cmd("sheet", c, *menu)
        before = {cell["name"] for cell in row_in_view(s, row, alex.cursor)["cells"] if cell["on"]}
        press(s, row, "move")
        press(s, row, "close", alex.cursor)
        after = {cell["name"] for cell in sheet_row(s, row, alex.cursor)["cells"] if cell["on"]}
        if after != before ^ {"move", "close"}:
            wrong.append((menu[0], row, before, after))
    assert not wrong, wrong

    # A click on Reset still means Reset when the keys last chose a switch.
    for menu in (("desktop", out, 3), ("window", window)):
        s.cmd("sheet", alex.cursor, *menu)
        tail = row_in_view(s, target, alex.cursor)["tail"]
        alex.cmd("move", tail["x"] + tail["width"] // 2, tail["y"] + tail["height"] // 2)
        alex.cmd("key", "Left")
        alex.cmd("button", "left")
        assert not sheet_row(s, target, alex.cursor)["said"]


def test_two_admins_choose_the_same_permission(s):
    """Until a second Qooers page catches up, the same press should
    have the same effect. An updated page already shows the new state."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("person", alex.who, "admin", "on")
    wrong = []
    for tab, first, switch_id in [(robin.who, None, "level-move"),
                                  (robin.who, "desk-2", "pick-move"),
                                  ("new", None, "new-move"), ("new", None, "agents-move")]:
        for c in (1, alex.cursor):
            qooers(s, tab, c)
            if first:
                click_row(s, first, c)
            row_in_view(s, switch_id, c)
        was = sheet_row(s, switch_id, alex.cursor)["on"]
        click_row(s, switch_id)
        if sheet_row(s, switch_id, alex.cursor)["on"] == was:
            click_row(s, switch_id, alex.cursor)
        if sheet_row(s, switch_id, alex.cursor)["on"] == was:
            wrong.append(switch_id)
    assert not wrong, wrong


def test_two_admins_with_the_qooers_app(s):
    """What one of them has open says what the other has done, and a click in it is not
    about what was there before."""
    out = screen_name(s)
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("person", alex.who, "admin", "on")
    # Both are at Robin's name. One who has typed nothing changes nothing.
    for c in (1, alex.cursor):
        s.cmd("sheet", c, "qooers", robin.who)
        click_row(s, "rename", c)
    s.type(alex.cursor, "a\n")
    wait_for(lambda: s.cursors()[robin.cursor]["name"] == "Robina", "the new name")
    click_row(s, "tab-table")
    assert s.cursors()[robin.cursor]["name"] == "Robina"
    wait_for(lambda: ids().get(f"row-{robin.who}", {}).get("label") == "Robina", "the table to have it")
    # A question about a desktop stays, unless that one has another number now.
    s.cmd("sheet", 1, "qooers", robin.who)
    click_row(s, "desk-3")
    s.cmd("desktop-add", out)
    assert "pick-undo" in ids()
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: "pick-undo" not in ids(), "the question to go")
    # A loan that failed, and is begun anew by somebody else, is not theirs to clear.
    adapter, log = os.path.join(s.dir, "adapter"), os.path.join(s.dir, "log")
    with open(adapter, "w") as f:
        f.write(f"""#!/bin/sh
printf 'Choose a task on x\n  1  demo/main\nTask number (Enter to cancel) '
read task; echo "$task" >> {log}
echo; echo "no such luck"; exit 1
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    click_row(s, "lend-go")
    row = wait_for(lambda: (lambda r: r if r and r["label"] == "Clear" else None)(ids().get("drop-1")), "it to have failed")
    assert ids()["loan-1"]["value"] == "no such luck" and read(log) == "1\n", ids()
    s.cmd("sheet", alex.cursor, "settings", "agents")
    click_row(s, "lend-1", alex.cursor)
    s.cmd("click", 1, row["x"] + 10, row["y"] + 10)
    click_row(s, "task-1", alex.cursor)
    time.sleep(0.3)
    assert read(log) == "1\n" and sheet_row(s, "lend-go", alex.cursor)["enabled"], read(log)
    s.cmd("sheet", alex.cursor, "close")
    # And one that is done with is cleared.
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    click_row(s, "lend-go")
    wait_for(lambda: ids().get("drop-1", {}).get("label") == "Clear", "it to have failed again")
    click_row(s, "drop-1")
    assert "loan-1" not in ids()
    s.alive()


test_two_admins_with_the_qooers_app.settings = CONTROLPLAINE_HERE


def test_the_qooers_app_when_people_go(s):
    """Somebody who goes while their page is open does not make room for somebody else
    there: what was about to be pressed is not done to another."""
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]["id"]
    robin = Own(s, "Robin")
    share, _ = lend(s, "helper")
    who = person(s, share["cursor"])
    # With the keys at the end of a loan that somebody else has just ended.
    s.cmd("move", 1, 5, 890)
    s.cmd("sheet", 1, "qooers", who)
    for _ in range(40):
        if sheet(s)["at"] == "door":
            break
        s.cmd("key", 1, "Tab")
    assert sheet(s)["at"] == "door"
    s.cmd("unshare", share["id"])
    wait_for(lambda: "gone" in ids(), "the page to say so")
    assert sheet(s)["person"] == 0 and "door" not in ids() and "helper has gone" in ids()["gone"]["label"], ids()
    s.cmd("key", 1, "Return")
    assert robin.now() and "gone" in ids()
    # With the keys from a name to what they may do, and back to somebody after another page.
    for _ in range(40):
        if sheet(s)["at"] == f"person-{robin.who}":
            break
        s.cmd("key", 1, "Tab")
    s.cmd("key", 1, "Return")
    assert (sheet(s)["person"], sheet(s)["at"]) == (robin.who, "level-see")
    # Two want to come in, and the first gives up: whoever is about to let them in lets in nobody.
    signed("owner", "ts:7", "sam@example.com", "Sam")
    one, two = signed("ts:8", "alex@example.com", "Alex"), signed("ts:9", "kim@example.com", "Kim")
    row = wait_for(lambda: ids().get(f"in-{one}"), "the first of them")
    x, y = row["x"] + 10, row["y"] + 10
    s.cmd("move", 1, x, y)
    s.cmd("person", one, "forget")
    wait_for(lambda: ids().get(f"in-{two}", {}).get("y") == row["y"], "the other to be in that place")
    s.cmd("button", 1, "left")
    assert people()["Kim"]["entry"] == "asked"
    time.sleep(0.6)
    s.cmd("button", 1, "left")
    assert people()["Kim"]["entry"] == "in"
    s.alive()


def test_qooers_people_with_the_keyboard_up(s):
    """A page from Find reveals the whole matching name, clear of the field and footer."""
    alex = Own(s, "Alex", "390x750", touch=True)
    s.cmd("person", alex.who, "admin", "on")
    names = [s.cmd("person", "new", text=f"Robin{i}")["person"]["id"] for i in range(3)]
    for i in range(8):
        s.cmd("person", "new", text=f"Guest {i}")
    c = alex.cursor
    for width in (320, 390, 750):
        for height in (240, 250, 264, 265, 266, 270, 280, 300, 330):
            size = f"{width}x{height}+touch"
            s.cmd("audience", alex.id, "size", f"{width}x750+touch")
            qooers(s, "people", c)
            click_row(s, "find", c)
            s.type(c, "robin")
            s.cmd("audience", alex.id, "size", size)
            assert sheet_row(s, "find", c)["visible"], size
            seen = set()
            for i in range(len(names) + 1):
                if i:
                    alex.cmd("key", "Page_Down")
                rows = {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
                for who in names:
                    row = rows[f"person-{who}"]
                    if row["visible"]:
                        assert row["y"] >= rows["find"]["y"] + rows["find"]["height"], size
                        assert row["y"] + row["height"] <= rows["invite"]["y"], size
                        seen.add(who)
            assert seen == set(names), (size, seen)
            s.type(c, "2")
            assert sheet_row(s, "find", c)["visible"], size
            alex.cmd("key", "Down")
            assert sheet_row(s, f"person-{names[2]}", c)["visible"], size


def test_qooers_table_with_the_keyboard_up(s):
    """Each match can be seen in full with its column headings, even at keyboard heights."""
    alex = Own(s, "Alex", "390x750", touch=True)
    s.cmd("person", alex.who, "admin", "on")
    names = [s.cmd("person", "new", text=f"Zoë {i}")["person"]["id"] for i in range(3)]
    for i in range(8):
        s.cmd("person", "new", text=f"Guest {i}")
    c = alex.cursor

    def rows():
        return {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}

    for width in (320, 390, 750):
        s.cmd("audience", alex.id, "size", f"{width}x750+touch")
        qooers(s, "table", c)
        click_row(s, "find", c)
        for height in range(240, 331):
            size = f"{width}x{height}+touch"
            s.type(c, "z")
            s.cmd("audience", alex.id, "size", size)
            first = rows()
            assert first["find"]["visible"], size
            if width == 390 and height >= 313:
                assert first[f"row-{names[0]}"]["visible"], size
            seen = set()
            for i in range(len(names)):
                # Where only a single row fits below the fixed controls, a page is one name.
                page = width == 390 and height >= 313 and i > 0
                alex.cmd("key", "Page_Down" if page else "Down")
                now = rows()
                head = now["column-1"]
                assert head["visible"] and head["y"] == first["column-1"]["y"], size
                for who in names:
                    cell = now[f"cell-{who}-1"]
                    if cell["visible"] and now[f"row-{who}"]["visible"]:
                        assert cell["y"] >= head["y"] + head["height"] and cell["y"] + cell["height"] <= height - 8
                        seen.add(who)
            assert seen == set(names), (size, seen)
            if width == 390:
                assert now["find"]["visible"] == (height >= 313), size
            alex.cmd("key", "Escape")


def test_the_table_of_qooers_keeps_its_headings(s):
    """With more names than there is room for, what each column is stays in sight."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    for n in range(14):
        s.cmd("person", "new", text=f"Guest {n}")
    c = alex.cursor
    for size in ("390x750", "750x330", "1000x700"):
        s.cmd("audience", alex.id, "size", size)
        s.cmd("sheet", c, "qooers", "table")
        ids = lambda: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
        was = ids()
        for _ in range(17):  # (on a low screen a page is hardly more than one of them)
            alex.cmd("key", "Page_Down")
        now = ids()
        page = sheet(s, c)
        assert now["column-1"]["visible"] and now["column-1"]["y"] == was["column-1"]["y"] >= page["y"] + 40, size
        assert ("after" in now) == (size != "1000x700") and now.get("after", {"visible": True})["visible"], size
        assert now["cell-0-1"]["visible"] and now["cell-0-1"]["y"] > now["column-1"]["y"] and not now[f"row-{alex.who}"]["visible"], size
        # What is out of sight under them is not pressed through them.
        s.cmd("click", c, now["column-1"]["x"] + 5, now["column-1"]["y"] + 5)
        assert "pick-title" not in ids(), size


def test_invite_escape(s):
    """Escape returns to the Invite button, also with a filter on the list."""
    for i in range(12):
        s.cmd("person", "new", text=f"Person {i}")
    phone = Own(s, "Alex", "390x844")
    s.cmd("person", phone.who, "admin", "on")
    for c in (1, phone.cursor):
        for find in ("", "Person"):
            qooers(s, cursor=c)
            if find:
                s.type(c, find)
            click_row(s, "invite", c)
            assert sheet_row(s, "step-1", c)
            s.cmd("key", c, "Escape")
            back = sheet(s, c)
            assert back and back["at"] == "invite", back
            assert sheet_row(s, "invite", c)["visible"]
            if find:
                assert sheet_row(s, "find", c)["label"] == find
                s.cmd("key", c, "Escape")
            s.cmd("key", c, "Escape")
            assert not sheet(s, c)


def test_inviting_somebody(s):
    """How somebody else comes in is said in three steps, with the address if whoever
    opened that has said so: qoo itself does not know of it."""
    ids = lambda: {r["id"]: r for r in sheet(s)["rows"] if r["id"]}
    qooers(s)
    click_row(s, "invite")
    message = " ".join(r["label"] + r["value"] for r in sheet(s)["rows"])
    assert "step-1" not in ids() and "This computer does not share its screen yet." in message, message
    assert "README" in message and "Sharing" in message
    guest = Own(s, "Kim", "390x844")
    wait_for(lambda: "step-1" in ids(), "somebody here by a link")
    assert {"step-1", "step-2", "step-3"} <= set(ids()) and "address" not in ids() and "copy" not in ids()
    assert "the link you use" in ids()["step-1"]["label"]
    assert "called" in ids()["step-2"]["label"]  # (nobody signs in here)
    s.cmd("audience", guest.id, "end")
    wait_for(lambda: "step-1" not in ids(), "nobody left by a link")
    for wrong in ("ftp://desk/", "desk:6082", "javascript:alert(1)", "http://" + "x" * 250, "http://d\u202eesk/"):
        assert not s.q.cmd("address", wrong)["ok"], wrong
    assert s.cmd("address", "http://desk.example:6082/")["address"] == "http://desk.example:6082/"
    share, agent = lend(s, "helper")
    assert not agent.cmd("address")["ok"] and not agent.cmd("address", "http://elsewhere.example/")["ok"]
    assert s.cmd("address")["address"] == "http://desk.example:6082/"
    wait_for(lambda: ids().get("address", {}).get("value") == "http://desk.example:6082/", "the address")
    click_row(s, "copy")
    assert s.cmd("clip", 1)["text"] == "http://desk.example:6082/" and "Copied" in ids()["copy"]["label"]
    s.cmd("address", "http://other.example:6082/")  # (then that is not what was copied)
    wait_for(lambda: ids()["address"]["value"] == "http://other.example:6082/" and ids()["copy"]["label"] == "Copy it", "the new one")
    # (Who has signed in once does not say that they do now: whoever opened it does.)
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    s.cmd("sheet", 1, "qooers")
    click_row(s, "invite")
    assert "called" in ids()["step-2"]["label"]
    long = "https://a-machine-with-a-long-name.tail0123456.ts.net:6082/"
    assert s.cmd("address", long, "signin")["signin"] is True
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", alex.cursor, "qooers")
    click_row(s, "invite", alex.cursor)
    row = sheet_row(s, "address", alex.cursor)
    assert row["value"] == long and row["height"] > 1.5 * ids()["address"]["height"], row
    click_row(s, "copy", alex.cursor)
    assert s.cmd("clip", alex.cursor)["text"] == long
    wait_for(lambda: "Tailscale" in ids()["step-2"]["label"], "how it is now")
    assert "Tailscale" in ids()["step-2"]["label"] and "let them in" in ids()["step-3"]["label"]
    s.cmd("set", "people.new", "in")
    wait_for(lambda: "at once" in ids()["step-3"]["label"], "that nobody is asked")
    assert s.cmd("address", "none")["address"] == ""
    wait_for(lambda: not {"address", "copy"} & set(ids()), "the link to disappear from the open invitation")
    assert "step-1" in ids()
    click_row(s, "invite")
    assert "step-1" not in ids()
    s.alive()


def test_permissions_on_a_small_screen(s):
    """A phone has the list of qooers first, and somebody's page after it. What
    they may do is chosen with a finger or with the keys, also in the menu."""
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    c = alex.cursor
    of = lambda: next(p for p in s.cmd("people")["people"] if p["id"] == robin)
    level = lambda: of()["level"]
    s.cmd("sheet", c, "qooers")
    page = sheet(s, c)
    assert page["alone"] and 0 <= page["x"] and page["x"] + page["width"] <= 390 and page["y"] + page["height"] <= 750, page
    assert not [r for r in page["rows"] if r["id"].startswith("level-")]
    click_row(s, f"person-{robin}", c)
    for name in CAN:
        row = row_in_view(s, f"level-{name}", c)
        assert row["height"] >= 48 and row["width"] >= 140 and row["value"], row
    for name in ("nothing", "box", "see", "own", "use", "all"):
        switch(s, "level-", name, c)
        assert (level(), of()["opens"]) == ("see" if name == "own" else name, name in ("own", "use", "all"))
    # Back, and out: with what is on the page, or with Escape.
    click_row(s, "back", c)
    assert sheet_row(s, f"person-{robin}", c)["visible"] and "level-see" not in [r["id"] for r in sheet(s, c)["rows"]]
    click_row(s, f"person-{robin}", c)
    alex.cmd("key", "Escape")
    assert sheet_row(s, f"person-{robin}", c)["visible"]
    click_row(s, "close", c)
    wait_for(lambda: not sheet(s, c), "it to close")
    # With the keys alone.
    alex.cmd("move", 5, 745)
    s.cmd("sheet", c, "qooers")
    for _ in range(20):
        if sheet(s, c)["at"] == f"person-{robin}":
            break
        alex.cmd("key", "Tab")
    alex.cmd("key", "Return")
    assert sheet(s, c)["at"] == "level-see"
    alex.cmd("key", "Down")
    assert sheet(s, c)["at"] == "level-move" and sheet_row(s, "level-move", c)["visible"]
    alex.cmd("key", "Return")
    assert chosen_of(s, "level-", c) == may("use+close") and sheet(s, c)["at"] == "level-move"
    s.cmd("person", robin, "level", "all")
    # On a phone on its side too, and with a little more room.
    s.cmd("audience", alex.id, "size", "750x330")
    for tab in ("people", "table", "new"):
        s.cmd("sheet", c, "qooers", tab)
        page = sheet(s, c)
        assert 0 <= page["x"] and page["x"] + page["width"] <= 750 and page["y"] + page["height"] <= 330, page
        for row in page["rows"]:
            assert page["x"] <= row["x"] and row["x"] + row["width"] <= page["x"] + page["width"], row
    # Switches that need more than the screen: down to their end.
    s.cmd("sheet", c, "qooers", robin)
    click_row(s, "desk-1", c)
    page = sheet(s, c)
    alex.cmd("key", "Page_Down")
    row = sheet_row(s, "pick-box", c)
    assert row["visible"] and row["y"] + row["height"] <= page["y"] + page["height"], row
    switch(s, "pick-", "see", c)
    alex.cmd("key", "Escape")
    assert sheet_row(s, "desk-1", c)["label"] == "Look only"
    s.cmd("person", robin, "desktop", screen_name(s), 1, "default")
    s.cmd("audience", alex.id, "size", "390x750")
    s.cmd("sheet", c, "person", robin)
    menu = wait_for(lambda: (lambda m: m if m and m["title"] == "Robin" else None)(sheet(s, alex.cursor)), "their menu")
    assert "cells" not in sheet_row(s, "level", alex.cursor)
    click_row(s, "level", alex.cursor)
    click_row(s, "permission-back", alex.cursor)
    assert sheet(s, alex.cursor)["title"] == "Robin" and level() == "all"
    s.cmd("sheet", alex.cursor, "settings", "qooers")  # (and that closes without a key)
    page = sheet(s, alex.cursor)
    alex.cmd("click", page["x"] + page["width"] - 40, page["y"] + 22)
    wait_for(lambda: not sheet(s, alex.cursor), "Settings to close")
    assert menu["x"] >= 0 and menu["x"] + menu["width"] <= 390 and menu["y"] + menu["height"] <= 750, menu
    assert level() == "all"
    # An unavailable choice gives its reason, even on the smallest width.
    s.cmd("audience", alex.id, "size", "320x600")
    share, watcher = lend(s, "watcher", how="new-view")
    s.cmd("sheet", alex.cursor, "person", person(s, share["cursor"]))
    click_row(s, "level", alex.cursor)
    for action in ("move", "type", "close", "open"):
        option = sheet_row(s, f"permission-{action}", alex.cursor)
        assert not option["enabled"] and "look only" in option["value"], option
    alex.cmd("move", 5, 595)
    ids = [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    for _ in range(4):
        if sheet(s, alex.cursor)["selected"] == ids.index("permission-see"):
            break
        alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    assert sheet(s, alex.cursor)["selected"] == 0  # (past what cannot be switched: the box, and Back)
    alex.cmd("key", "Return")
    # Demotion between opening the list and choosing prevents a change.
    s.cmd("sheet", alex.cursor, "person", robin)
    click_row(s, "level", alex.cursor)
    option = row_in_view(s, "permission-see", alex.cursor)
    s.cmd("person", alex.who, "admin", "off")
    alex.cmd("click", option["x"] + 24, option["y"] + 20)
    assert level() == "all"
    s.alive()


def test_whoever_is_known_is_not_forgotten_for_another(s):
    """With as many known by name as there can be, somebody new takes the place of
    one of whom nothing was said: not of one who is off a desktop, or kept to
    one, of a screen that is not here just now."""
    names = lambda: {p["name"] for p in s.cmd("people")["people"]}
    access = s.cmd("settings")["settings"]["desktop_access.HDMI-A-1"]
    for n in range(72):
        s.cmd("person", "new", text=f"New {n}")
    assert {"Robin", "Kim"} <= names() and len([n for n in names() if n != "1"]) == 64, names()
    settings = s.cmd("settings")["settings"]
    assert settings["desktop_access.HDMI-A-1"] == access and settings["kept"] == "n:Kim=HDMI-A-1:2"
    robin = Own(s, "Robin")
    s.cmd("output-add", "1280x720", "HDMI-A-1")
    s.cmd("sheet", 1, "person", robin.who)
    assert sheet_row(s, "desk-HDMI-A-1-1")["pick"] == "nothing"
    s.alive()


test_whoever_is_known_is_not_forgotten_for_another.settings = (
    "desktop_access.HDMI-A-1=n:Robin=nothing|||\nkept=n:Kim=HDMI-A-1:2\n"
    "person.1=Robin|all|#102030\nperson.2=Kim|all|#102030\n")


def test_what_somebody_is_called(s):
    """Another colour leaves a name as it is, however long; and with another
    name they may do what they might before, now and the next time, and on a
    screen that is not here just now."""
    long = "Alexandra of the third floor in the sky"  # (39: as long as can be)
    settings = lambda: s.cmd("settings")["settings"]
    out = screen_name(s)
    for name in (long, "Guest @ Design"):
        one = Own(s, name)
        s.cmd("person", one.who, "desktop", out, 2, "nothing")
        s.cmd("cursor-color", one.cursor, "#123456")
        told = next(p for p in s.cmd("people")["people"] if p["id"] == one.who)
        assert (told["name"], told["color"], s.cursors()[one.cursor]["name"]) == (name, "#123456", name), told
        assert name in {v.split("|")[0] for k, v in settings().items() if k.startswith("person.")}, settings()
        assert f"n:{name}=nothing" in settings()[f"desktop_access.{out}"]
        s.cmd("cursor-name", one.cursor, text=name[:5] + " B")
        assert f"n:{name[:5]} B=nothing" in settings()[f"desktop_access.{out}"], settings()
        assert name not in settings()[f"desktop_access.{out}"]
    robin = Own(s, "Robin")
    s.cmd("cursor-name", robin.cursor, text="Kim")
    away = settings()["desktop_access.HDMI-A-1"]
    assert away == "n:Kim=nothing,n:Robin B=use|*=see|n:Kim=use|", away
    assert settings()["kept"] == "n:Kim=HEADLESS-1:1,HDMI-A-1:2+3"
    s.cmd("audience", robin.id, "end")
    s.cmd("sheet", 1, "person", robin.who)
    click_row(s, "forget")
    click_row(s, "confirm")
    assert settings()["desktop_access.HDMI-A-1"] == "n:Robin B=use|*=see||", settings()
    assert "kept" not in settings()
    s.alive()


test_what_somebody_is_called.settings = (
    "desktop_access.HDMI-A-1=n:Robin=nothing,n:Robin B=use|*=see|n:Robin=use|\n"
    "kept=n:Robin=HEADLESS-1:1,HDMI-A-1:2+3\n"
    "person.1=Robin|all|#102030\nperson.2=Robin B|all|#102030\n")


def test_a_name_that_can_be_kept(s):
    """People are known by their name, so it is one that is kept as it is, and is
    not that of somebody else."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    for name in ("Al,ex", "Al=ex", "Al|ex", 'Al"ex', "x" * 40, "\u00e9" * 20, "  "):
        assert s.q.cmd("audience", "new", "screen=800x600", text=name)["ok"] is False, name
    assert Own(s, "\u00e9" * 19).told["name"] == "\u00e9" * 19
    assert "somebody else" in s.q.cmd("cursor-name", alex.cursor, text="Robin")["error"]
    s.cmd("cursor-name", alex.cursor, text="Alex=all,n:Kim=all")
    names = {p["name"] for p in s.cmd("people")["people"]}
    assert "Robin" in names and not [n for n in names if set(n) & set(",=|")], names
