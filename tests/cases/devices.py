"""Which mouse is whose, and showing somebody out."""
import contextlib
import os
import time

from support import (
    wait_for, Session, read, answer, panel_item, sheet, sheet_row, person, click_row, qooers, right_click,
    frame_of, Wire, plugged, lend, Own, Guest,
)

LOCAL = {"QOO_TEST_LOCAL_INPUT": "1"}
VM = 0x627  # (whoever QEMU says it is from)


def spots(s):
    return {n: (c["x"], c["y"]) for n, c in s.cursors().items()}


def asked(s):
    return [n for n in s.notifications() if n.get("buttons")]


def kept(s):
    return {k: v for k, v in s.cmd("settings")["settings"].items() if k.startswith("mouse.")}


def driven(s):
    """What moves whom: the names of the devices each cursor has."""
    names = {}
    for device in s.cmd("devices")["devices"]:
        names.setdefault(device["cursor"], []).append(device["id"])
    return names


def test_a_virtual_machines_mice(s):
    """The window that shows a virtual machine is a tablet and a mouse to it, and changes from
    one to the other by itself. That is one person, with one pointer; and the tablet is where
    the hand is, however many screens there are."""
    tablet = plugged(s, "QEMU QEMU USB Tablet", 1, maker=VM)
    mouse = plugged(s, "QEMU QEMU USB Mouse", 2, maker=VM)
    keys = plugged(s, "QEMU QEMU USB Keyboard", 3, maker=VM, keys=True)
    tablet.move(400, 300)
    assert tablet.sync() and spots(s) == {1: (400, 300)}
    mouse.nudge(30, 10)
    assert mouse.sync() and spots(s) == {1: (430, 310)}, spots(s)
    keys.key(30, 1), keys.key(30, 0)
    assert keys.sync()
    tablet.move(800, 450)
    assert tablet.sync() and spots(s) == {1: (800, 450)}, spots(s)
    assert len(driven(s)[1]) == 3 and not asked(s) and not kept(s), driven(s)
    # The program that shares the clipboard with the host has one more tablet.
    more = plugged(s, "spice vdagent tablet", 4, bus=0, maker=0)
    more.move(500, 400)
    assert more.sync() and spots(s) == {1: (500, 400)}, spots(s)
    # One more screen, to look at from elsewhere: the tablet does not reach over to it.
    s.cmd("output-add", "1600x900", "AWAY")
    for x in (0, 800, 1599):
        tablet.move(x, 450)
        assert tablet.sync() and spots(s) == {1: (x, 450)}, spots(s)
    mouse.nudge(500, 0)  # (a mouse does)
    assert mouse.sync() and spots(s) == {1: (2099, 450)}, spots(s)
    s.cmd("output-remove", "AWAY")
    tablet.move(700, 450)
    assert tablet.sync() and spots(s) == {1: (700, 450)}, spots(s)
    # A real mouse, plugged in besides, is another matter.
    other = plugged(s, "Plain Mouse", 5)
    other.nudge(10, 0)
    assert other.sync() and list(s.cursors()) == [1, 2] and len(asked(s)) == 1
    for wire in (tablet, mouse, keys, more, other):
        wire.line.close()
    s.alive()


test_a_virtual_machines_mice.env = LOCAL


def test_two_mice_two_people(s):
    """A second mouse is a second pointer, and that is said: with the name of the mouse, and a
    way to have it move the first one. What is answered is known the next time."""
    saved = os.path.join(s.dir, ".config/qoo/settings")
    one, two = plugged(s, "Plain Mouse", 1), plugged(s, "Second Mouse", 2)
    one.nudge(-100, 0)
    assert one.sync() and not asked(s)
    two.nudge(10, 0)
    assert two.sync() and list(s.cursors()) == [1, 2]
    card, = asked(s)
    assert "Second Mouse" in card["body"] and "pointer of its own now: 2" in card["body"], card
    assert [b["text"] for b in card["buttons"]] == ["Somebody else’s", "It is mine"], card
    s.screenshot("asked")
    answer(s, 1, card, "refuse")
    assert not asked(s) and list(s.cursors()) == [1, 2] and len(kept(s)) == 2, kept(s)
    one.line.close(), two.line.close()

    def again(name, yours=False):
        with contextlib.closing(Session(f"{s.name}-{name}", env={**LOCAL, "HOME": s.dir})) as q:
            one, two = plugged(q, "Plain Mouse", 1), plugged(q, "Second Mouse", 2)
            two.nudge(10, 0)  # (in the other order)
            one.nudge(10, 0)
            assert two.sync() and one.sync()
            assert not asked(q) and list(q.cursors()) == ([1] if yours else [1, 2]), q.cursors()
            if not yours:
                q.cmd("attach", next(d["id"] for d in q.cmd("devices")["devices"] if d["cursor"] == 2), 1)
                assert list(q.cursors()) == [1] and len({v.split("|")[0] for v in kept(q).values()}) == 1, kept(q)
            one.line.close(), two.line.close()
            q.alive()
    again("known")
    again("moved", yours=True)
    assert "mouse.1 = " in read(saved)


test_two_mice_two_people.env = LOCAL


def test_a_second_mouse_that_is_mine(s):
    """"It is mine": the pointer goes, and its mouse, its keyboard and what was opened with it
    are those of the one that stays. Also when that is said with the pointer that goes."""
    for name, by in (("Second", "the first"), ("Third", "itself")):
        one = plugged(s, "Plain Mouse", 1)
        two, keys = plugged(s, f"{name} Mouse", 2), plugged(s, f"{name} Keyboard", 3, keys=True)
        one.nudge(-20, 0)
        assert one.sync()
        two.nudge(10, 0)
        assert two.sync()
        keys.key(30, 1), keys.key(30, 0)
        assert keys.sync() and len(driven(s)[2]) == 2, driven(s)
        window = s.spawn_window(2, "foot -T theirs")["id"]
        s.cmd("key", 2, "a")  # (a program types as that one, too: that goes with it)
        me, them = person(s, 1), s.windows()[window]["opened_by"]
        assert me != them
        card, = asked(s)
        time.sleep(0.6)
        yes = {b["id"]: b for b in card["buttons"]}["allow"]
        hand = two if by == "itself" else one
        hand.move(yes["x"] + 10, yes["y"] + 10)
        hand.button(1), hand.button(0)
        assert hand.sync()
        wait_for(lambda: list(s.cursors()) == [1], "the second pointer to go")
        assert not asked(s) and s.windows()[window]["opened_by"] == me and len(driven(s)[1]) == 3
        s.cmd("move", 1, 300, 300)
        two.nudge(10, 0)
        one.nudge(0, 10)
        assert two.sync() and one.sync() and spots(s) == {1: (310, 310)}, spots(s)
        s.alive()
        for wire in (one, two, keys):
            wire.line.close()
        s.cmd("close", window)
        wait_for(lambda: not s.windows(), "the window to go")


test_a_second_mouse_that_is_mine.env = LOCAL


def test_a_mouse_comes_back(s):
    """Unplugged and plugged in again, or gone for a moment with all others, as when another
    terminal is in front: each moves what it did, wherever it is plugged in, and nobody has lost
    the window they were in. After a while without one, a second pointer goes."""
    one, two = plugged(s, "Plain Mouse", 1), plugged(s, "Second Mouse", 2)
    keys = plugged(s, "Plain Keyboard", 3, keys=True)
    one.nudge(-20, 0)
    assert one.sync()
    two.nudge(10, 0)
    assert two.sync()
    keys.key(30, 1), keys.key(30, 0)
    assert keys.sync() and len(driven(s)[2]) == 2
    window = s.spawn_window(2, "foot")["id"]
    s.cmd("clip", 2, "set", text="kept")
    for wire in (one, two, keys):
        wire.line.close()
    wait_for(lambda: not s.cmd("devices")["devices"], "them all to go")
    assert list(s.cursors()) == [1, 2]
    # In another order, and the same model in another port.
    keys, two, one = plugged(s, "Plain Keyboard", 3, keys=True), plugged(s, "Second Mouse", 7), plugged(s, "Plain Mouse", 1)
    assert len(driven(s)[2]) == 2 and len(driven(s)[1]) == 1, driven(s)
    assert s.cursors()[2]["focus"] == window and s.cmd("clip", 2)["text"] == "kept"
    was = spots(s)
    two.nudge(5, 0)
    assert two.sync() and spots(s) == {1: was[1], 2: (was[2][0] + 5, was[2][1])}, (was, spots(s))
    assert len(asked(s)) == 1  # (still the same question)
    # The pointer waits for its mouse, and then goes. The first one stays.
    two.line.close(), keys.line.close(), one.line.close()
    wait_for(lambda: list(s.cursors()) == [1], "the second pointer to go", timeout=8)
    assert not asked(s)
    # Two of one kind are told apart by where they are plugged in.
    a, b = plugged(s, "Twin", 4), plugged(s, "Twin", 5)
    a.nudge(1, 0)
    assert a.sync()
    b.nudge(1, 0)
    assert b.sync() and list(s.cursors()) == [1, 2]
    first = driven(s)[1]
    a.line.close(), b.line.close()
    wait_for(lambda: not s.cmd("devices")["devices"], "both to go")
    b, a = plugged(s, "Twin", 5), plugged(s, "Twin", 4)
    was = spots(s)
    a.nudge(3, 0)
    assert a.sync() and spots(s)[1][0] == was[1][0] + 3 and spots(s)[2] == was[2], (first, driven(s))
    a.line.close(), b.line.close()
    s.alive()


test_a_mouse_comes_back.env = {**LOCAL, "QOO_LINGER_MS": "3000"}


def test_somebody_else_has_my_place(s):
    """The one who comes first has the first pointer. Whoever had it, and is known to be
    another person, gets one of their own when they are back."""
    one, two = plugged(s, "Plain Mouse", 1), plugged(s, "Second Mouse", 2)
    one.nudge(-20, 0)
    assert one.sync()
    two.nudge(10, 0)
    assert two.sync()
    answer(s, 1, asked(s)[0], "refuse")
    one.line.close(), two.line.close()
    wait_for(lambda: list(s.cursors()) == [1], "the second pointer to go")
    two = plugged(s, "Second Mouse", 2)
    two.nudge(10, 0)
    assert two.sync() and list(s.cursors()) == [1]
    one = plugged(s, "Plain Mouse", 1)
    one.nudge(10, 0)
    assert one.sync() and list(s.cursors()) == [1, 2] and not asked(s)
    one.line.close(), two.line.close()
    s.alive()


test_somebody_else_has_my_place.env = {**LOCAL, "QOO_LINGER_MS": "200"}


def test_a_shortcut_makes_a_pointer(s):
    """Ctrl, Alt, Super and a number send the keyboard to that pointer, and make it if there is
    none; with Shift the mouse. Whoever did not mean that is told what has happened, once, and
    can put it back."""
    mouse, keys = plugged(s, "Plain Mouse", 1), plugged(s, "Plain Keyboard", 2, keys=True)
    mouse.nudge(-20, 0)
    assert mouse.sync()

    def two(shift=0):
        keys.say(keys.keys, 2, "IIII", 4 | 8 | 64 | shift, 0, 0, 0)  # Control, Mod1, Mod4
        keys.key(3, 1), keys.key(3, 0)
        keys.say(keys.keys, 2, "IIII", 0, 0, 0, 0)
        assert keys.sync() and list(s.cursors()) == [1, 2]
        card, = s.notifications()
        assert [b["text"] for b in card["buttons"]] == ["Leave it so", "Put it back"], card
        s.screenshot("mouse" if shift else "keyboard")
        return card

    def back():
        wait_for(lambda: list(s.cursors()) == [1], "the pointer to go again")
        assert len(driven(s)[1]) == 2 and not asked(s)
    card = two()
    assert "keyboard" in card["summary"] and "Press Alt+1 to send it back." in card["body"], card
    answer(s, 1, card)
    back()
    # (That takes a keyboard at the pointer that has the mouse, and there is none.)
    card = two(shift=1)
    assert "mouse" in card["summary"] and "Press" not in card["body"], card
    answer(s, 1, card)
    back()
    answer(s, 1, two(), "refuse")
    assert list(s.cursors()) == [1, 2] and not asked(s)
    keys.line.close(), mouse.line.close()
    s.alive()


test_a_shortcut_makes_a_pointer.env = LOCAL


def pair(s):
    """Two people at one machine: the second has a mouse, a keyboard and a window."""
    one, two = plugged(s, "Plain Mouse", 1), plugged(s, "Second Mouse", 2)
    keys = plugged(s, "Second Keyboard", 3, keys=True)
    one.nudge(-200, 0)
    assert one.sync()
    two.nudge(10, 0)
    assert two.sync()
    keys.key(30, 1), keys.key(30, 0)
    assert keys.sync() and list(s.cursors()) == [1, 2] and len(driven(s)[2]) == 2, driven(s)
    return one, two, keys, s.spawn_window(2, "foot -T theirs")["id"]


def test_remove_somebody_from_the_bar(s):
    """A right click on somebody's name in the bar has a way to remove them. What moves them is
    at this machine, so it moves whoever did that; it is not back with the next movement."""
    one, two, keys, window = pair(s)
    answer(s, 1, asked(s)[0], "refuse")  # (said to be somebody else: that is no longer so)
    me = person(s, 1)
    pill = panel_item(s, "cursor", 2)
    right_click(s, 1, *pill)
    row = sheet_row(s, "remove")
    assert row["label"] == "Remove" and row["enabled"], row
    assert "gives you their mouse, keyboard and windows" in str(sheet(s)["rows"]), sheet(s)
    s.screenshot("menu")
    # They are in the middle of something: a window in their hand, and Apps open.
    box = frame_of(s.windows()[window])
    two.move(box[0] + 100, box[1] + 10)
    two.button(1)
    two.move(box[0] + 140, box[1] + 40)
    assert two.sync()
    s.cmd("launcher", 2, "open")
    click_row(s, "remove")
    assert list(s.cursors()) == [1] and len(driven(s)[1]) == 3, driven(s)
    assert s.windows()[window]["opened_by"] == me and not asked(s)
    note, = [n for n in s.notifications() if "removed" in n["summary"]]
    assert note["summary"] == "2 was removed", note
    two.button(0)
    s.cmd("move", 1, 300, 300)
    two.nudge(10, 0), one.nudge(0, 10)
    assert two.sync() and one.sync() and spots(s) == {1: (310, 310)}, spots(s)
    s.cmd("focus", 1, window)
    keys.key(30, 1), keys.key(30, 0)
    assert keys.sync() and list(s.cursors()) == [1]
    # Nor when it is plugged in again; and nobody removes themselves.
    two.line.close()
    two = plugged(s, "Second Mouse", 2)
    two.nudge(10, 0)
    assert two.sync() and list(s.cursors()) == [1] and not asked(s)
    s.cmd("click", 1, *panel_item(s, "cursor", 1))  # (a click will do, where there is nothing else for it)
    assert sheet(s)["kind"] == "menu" and "remove" not in [r["id"] for r in sheet(s)["rows"]]
    for wire in (one, two, keys):
        wire.line.close()
    s.alive()


test_remove_somebody_from_the_bar.env = LOCAL


def test_the_first_one_can_be_removed(s):
    """Whoever it is that stays, somebody is at this machine whatever is unplugged."""
    one, two, keys, _ = pair(s)
    who = person(s, 1)
    s.cmd("sheet", 2, "person", who)
    # Only by an admin, and as things are when it is pressed.
    row = sheet_row(s, "remove", 2)
    s.cmd("person", person(s, 2), "admin", "off")
    s.q.cmd("click", 2, row["x"] + 10, row["y"] + 10)
    assert list(s.cursors()) == [1, 2]
    s.cmd("sheet", 2, "person", who)
    assert not {"remove", "end"} & {r["id"] for r in sheet(s, 2)["rows"]}
    s.cmd("person", person(s, 2), "admin", "on")
    s.cmd("sheet", 2, "person", who)
    click_row(s, "remove", 2)
    assert list(s.cursors()) == [2] and len(driven(s)[2]) == 3
    one.nudge(5, 5)
    assert one.sync() and list(s.cursors()) == [2]
    for wire in (one, two, keys):
        wire.line.close()
    wait_for(lambda: not s.cmd("devices")["devices"], "them all to go")
    time.sleep(0.5)
    assert list(s.cursors()) == [2]
    no = s.q.cmd("cursor-remove", 2)
    assert not no["ok"] and "last" in no["error"], no
    s.alive()


test_the_first_one_can_be_removed.env = {**LOCAL, "QOO_LINGER_MS": "200"}


def test_remove_somebody_in_qooers(s):
    """Their page says which mouse and keyboard they have, and removes them. Mine has those I
    was given so, and can give each a pointer of its own again."""
    one, two, keys, window = pair(s)
    mine, theirs = person(s, 1), person(s, 2)
    page = qooers(s, theirs)
    names = [r["label"] for i, r in page.items() if i.startswith("device-")]
    assert names == ["Mouse  ·  Second Mouse", "Keyboard  ·  Second Keyboard"], names
    assert page["door"]["label"] == "Remove" and "more" not in page and not any(i.startswith("alone-") for i in page)
    assert any("gives you their mouse" in r["value"] for r in sheet(s)["rows"]), sheet(s)
    s.screenshot("page")
    # An admin elsewhere has no use for a mouse here: it says who will have it.
    s.cmd("cursor-name", 1, text="Robin")
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    qooers(s, theirs, cursor=alex.cursor)
    assert any("gives their mouse, keyboard and windows to Robin." in r["value"] for r in sheet(s, alex.cursor)["rows"]), sheet(s, alex.cursor)
    s.cmd("audience", alex.id, "end")
    s.cmd("cursor-name", 1, text="1")
    click_row(s, "door")
    wait_for(lambda: list(s.cursors()) == [1], "them to go")
    page = qooers(s, mine)
    assert "door" not in page and len([i for i in page if i.startswith("device-")]) == 3, page
    s.screenshot("mine")
    second = next(i for i, r in page.items() if r["label"] == "Mouse  ·  Second Mouse")
    click_row(s, second.replace("device", "alone"))
    assert list(s.cursors()) == [1, 2] and sheet(s)["person"] == person(s, 2) and not asked(s)
    was = spots(s)
    two.nudge(7, 0)
    assert two.sync() and spots(s)[2][0] == was[2][0] + 7 and spots(s)[1] == was[1]
    # On a phone's screen too.
    s.cmd("output", "HEADLESS-1", "mode", "390x750")
    page = qooers(s, person(s, 2))
    assert page["door"]["x"] + page["door"]["width"] <= 390
    s.screenshot("phone")
    s.cmd("key", 1, "Escape")
    s.cmd("sheet", 1, "person", person(s, 2))
    sheet_row(s, "remove")
    s.screenshot("phone-menu")
    for wire in (one, two, keys):
        wire.line.close()
    s.alive()


test_remove_somebody_in_qooers.env = LOCAL


def test_who_is_shown_out_and_how(s):
    """One word for each: a loan ends, somebody elsewhere is shown out, somebody here is
    removed. The bar and Qooers say the same, and do it."""
    def both(who):
        """What the menu and the page call it. (The page stays.)"""
        s.cmd("sheet", 1, "person", who)
        row = next(r for r in sheet(s)["rows"] if r["id"] in ("end", "remove"))
        s.cmd("key", 1, "Escape")
        door = qooers(s, who)["door"]
        assert door["label"] == row["label"], (door, row)
        return row["label"]
    share, _ = lend(s, "helper")
    assert both(person(s, share["cursor"])) == "End the loan"
    click_row(s, "door")
    wait_for(lambda: share["cursor"] not in s.cursors(), "the loan to end")
    alex = Own(s, "Alex")
    assert both(alex.who) == "Show out" and any("same address" in r["value"] for r in sheet(s)["rows"])
    click_row(s, "door")
    wait_for(lambda: not alex.now(), "their screen to go")
    bea = Guest(s)
    s.cmd("move", 1, 800, 300)
    who = person(s, bea.cursor)
    assert both(who) == "Show out"
    s.cmd("sheet", 1, "person", who)
    assert "their link stops working" in str(sheet(s)["rows"]), sheet(s)
    click_row(s, "end")
    wait_for(lambda: bea.cursor not in s.cursors(), "the guest to go")
    # By their account: they do not come back by themselves.
    kim = s.cmd("person", "signed", "ts:9", "kim@example.com", "Kim")["person"]["id"]
    s.cmd("person", kim, "enter", "on")
    assert both(kim) == "Keep out"
    s.cmd("sheet", 1, "person", kim)
    click_row(s, "end")
    entry = lambda: next(p for p in s.cmd("people")["people"] if p["id"] == kim)["entry"]
    assert entry() == "out" and qooers(s, kim)["door"]["label"] == "Let in"
    s.cmd("sheet", 1, "person", kim)
    assert "end" not in [r["id"] for r in sheet(s)["rows"]]
    click_row(s, "enter")
    assert entry() == "in"
    s.cmd("key", 1, "Escape")
    # At the main screen from elsewhere: what shows it to them is hung up on.
    viewer = Wire(os.path.join(s.runtime, "wayland-0"), "qoo-viewer-" + os.path.basename(s.dir).encode().hex()[-24:])
    here = Wire(os.path.join(s.runtime, "wayland-0"))
    here.mouse(), viewer.mouse(), viewer.keyboard()
    here.move(300, 300)
    assert here.sync()
    viewer.move(900, 500)
    assert viewer.sync() and list(s.cursors()) == [1, 2]
    assert both(person(s, 2)) == "Show out"
    click_row(s, "door")
    wait_for(lambda: list(s.cursors()) == [1], "them to go")
    with contextlib.suppress(OSError):
        assert not viewer.sync()
    here.move(320, 300)
    assert here.sync() and spots(s) == {1: (320, 300)}
    here.line.close()
    s.alive()


def test_two_who_look_by_one_program(s):
    """One program can show the screen to several (qoo-share). One of them is shown out: the
    others go on, and nothing that one does counts until they connect again."""
    path = os.path.join(s.runtime, "wayland-0")
    line = Wire(path)
    line.mouse()
    first = line.pointer
    line.move(300, 300)
    assert line.sync()
    # (Each of its viewers has a seat of its own.)
    seats = line.bind("ext_transient_seat_manager_v1", 1)
    made = line.id()
    line.say(seats, 0, "I", made)
    assert line.sync()
    seat = line.bind("wl_seat", 1)
    manager, second = line.bind("zwlr_virtual_pointer_manager_v1", 2), line.id()
    line.say(manager, 0, "II", seat, second)
    line.pointer = second
    line.move(900, 500)
    assert line.sync() and list(s.cursors()) == [1, 2], s.cursors()
    s.cmd("sheet", 1, "person", person(s, 2))
    assert sheet_row(s, "end")["label"] == "Show out"
    click_row(s, "end")
    assert list(s.cursors()) == [1]
    line.move(700, 500)
    assert line.sync() and list(s.cursors()) == [1]
    line.pointer = first
    line.move(320, 300)
    assert line.sync() and spots(s) == {1: (320, 300)}
    line.line.close()
    s.alive()


def test_there_is_always_an_admin(s):
    """Nobody is removed who is the last to say what others may do, or the last one here."""
    two = s.new_cursor("Alex")
    s.cmd("person", person(s, 1), "admin", "off")
    no = s.q.cmd("cursor-remove", two)
    assert not no["ok"] and "one admin" in no["error"] and two in s.cursors(), no
    s.cmd("person", person(s, 1), "admin", "on")
    s.cmd("cursor-remove", two)
    # An agent's is nobody's to fall back on.
    share, _ = lend(s, "helper")
    no = s.q.cmd("cursor-remove", 1)
    assert not no["ok"] and "last" in no["error"], no
    other = s.new_cursor("Bea")
    assert other > share["cursor"]
    wire = Wire(os.path.join(s.runtime, "wayland-0"))
    wire.mouse()
    wire.move(300, 300)
    assert wire.sync()
    s.cmd("cursor-remove", 1)
    wire.move(500, 300)
    assert wire.sync() and spots(s)[other] == (500, 300) and set(s.cursors()) == {share["cursor"], other}, spots(s)
    wire.line.close()
    # From a screen of their own: the only one at the machine is not theirs to remove.
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", alex.cursor, "person", person(s, other))
    row = sheet_row(s, "remove", alex.cursor)
    assert not row["enabled"] and "only pointer at this machine" in str(sheet(s, alex.cursor)["rows"]), row
    s.alive()
