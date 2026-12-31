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
    """Super and a number sends the keyboard to that pointer, and makes it if there is none.
    Whoever did not mean that is told what has happened, and can put it back."""
    mouse, keys = plugged(s, "Plain Mouse", 1), plugged(s, "Plain Keyboard", 2, keys=True)
    mouse.nudge(-20, 0)
    assert mouse.sync()

    def two():
        keys.say(keys.keys, 2, "IIII", 8, 0, 0, 0)  # Mod1
        keys.key(3, 1), keys.key(3, 0)
        keys.say(keys.keys, 2, "IIII", 0, 0, 0, 0)
        assert keys.sync() and list(s.cursors()) == [1, 2]
        card, = asked(s)
        assert "keyboard" in card["summary"] and [b["text"] for b in card["buttons"]] == [
            "Leave it so", "Put it back"], card
        return card
    answer(s, 1, two())
    wait_for(lambda: list(s.cursors()) == [1], "the pointer to go again")
    assert len(driven(s)[1]) == 2 and not asked(s)
    answer(s, 1, two(), "refuse")
    assert list(s.cursors()) == [1, 2] and not asked(s)
    keys.line.close(), mouse.line.close()
    s.alive()


test_a_shortcut_makes_a_pointer.env = LOCAL
