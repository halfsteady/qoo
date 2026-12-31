"""Dragging, dropping and carrying windows across desktops."""
import os
import signal
import threading
import time

from support import (
    wait_for, inside, panel_item, sheet, sheet_row, near, shot_pixel, shot_image, Guest, start_carry,
    ICON, drag_picture, has_icon, drop_carried, look, lend, screen_name, Told, no_admin, level, Own,
)


def drag_pair(s):
    s.cmd("move", 1, 300, 300)
    src = Told(s, 1, "sender")
    a = src.new("from")
    s.cmd("move", 1, 1200, 300)
    dst = Told(s, 1, "receiver")
    b = dst.new("to")
    dst.do("drops", "to", "read")
    return src, a, dst, b


def drag_over(s, src, a, dst, b, expect=True, cursor=1, at=None):
    """Wait for the source to start, and when appropriate for COPY negotiation."""
    at = at or (lambda w: inside(s, w, 80, 80))
    wa, wb = s.windows()[a], s.windows()[b]
    start_carry(s, src, wa["title"], at(a), cursor)
    dst.listen()
    s.cmd("move", cursor, *at(b))
    wait_for(lambda: src.heard("out"), "leaving the origin")
    if expect:
        wait_for(lambda: dst.heard("ready-copy"), "the target to negotiate COPY")
        assert dst.heard("over") == ["over " + wb["title"]]
        assert not dst.heard("button", "enter")
    else:
        time.sleep(0.15)
        assert not dst.heard("over", "ready-copy"), dst.said()
SECOND_ICON = (29, 239, 177)


def test_drag_icon_follows_and_is_private(s):
    """An icon can show its source's text even over a fully visible window."""
    src, a, dst, b = drag_pair(s)
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "watcher")
    cid = share["cursor"]
    s.cmd("move", cid, 1550, 850)
    alex = Own(s, "Alex", "1200x760")
    alex.cmd("move", 30, 700)
    src.do("icon", "from", "f11bc5")
    drag_over(s, src, a, dst, b)
    start = inside(s, b, 80, 80)
    drag_picture(s, start)
    x, y = inside(s, b, 175, 125)
    s.cmd("move", 1, x, y)
    drag_picture(s, start, showing=False)
    drag_picture(s, (x, y))
    # An input-bearing child outside the root travels with it.
    src.do("part", "extra", "drag-icon", 88, 0, 18, 24, "1defb1")
    grey = (0x33, 0x38, 0x45)

    def check(first, second):
        for kind, which in (("cursor", cid), ("window", b)):
            shot = agent.cmd("shot", kind, which)
            assert near(shot_pixel(shot, x + 56, y + 5), first, 3)
            assert near(shot_pixel(shot, x + 90, y + 5), second, 3)
            assert not near(shot_pixel(shot, x + 73, y + 5), grey, 3)

    check(ICON, SECOND_ICON)
    assert has_icon(alex.picture())
    for access in ("box", "nothing", "see"):
        level(s, cid, "window", a, access)
        level(s, "Alex", "window", a, access)
        if access == "see":
            check(ICON, SECOND_ICON)
        else:
            check(grey, grey)
        assert has_icon(alex.picture()) == (access == "see")
        drag_picture(s, (x, y))
    # The root covers the pointer. The child covers it too. Neither is a target.
    src.do("part", "at-tip", "drag-icon", 0, 0, 20, 20, "1defb1")
    s.cmd("move", 1, x + 1, y)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("finished"), "the real drop through the icon")
    assert dst.heard("received") == ["received carried"]
    drag_picture(s, (x + 1, y), showing=False)
    assert not has_icon(alex.picture())
    s.alive()


def test_drag_icon_over_an_agents_work(s):
    """Something is carried across the window an agent works in. As with a pointer that
    passes, its picture stays good, its click lands, and nothing changed by it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1, "sender")
    a = app.new("from")
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    agent.cmd("move", cid, 1100, 300)
    its = Told(s, cid, "agent", agent)
    w = its.new("its")
    agent.cmd("focus", cid, w)
    agent.cmd("move", cid, *inside(s, w, 20, 180))  # (it would be over what is carried)
    s.cmd("click", 1, *inside(s, a, 80, 80))  # (that window comes to the front by it)
    app.do("icon", "from", "f11bc5")
    time.sleep(0.4)
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    drag_over(s, app, a, its, w, expect=False)
    x, y = inside(s, w, 80, 80)
    drag_picture(s, (x, y))
    its.listen()
    done = agent.raw(f"guard frame={frame} after 300 click {cid} {x + 30} {y + 5}")
    assert done["ok"] and done["after"]["state"] == "unchanged", done
    wait_for(lambda: its.heard("button") == ["button its down", "button its up"], "its click")
    # And while it is still on its way there.
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    stop = threading.Event()

    def carry():
        for i in range(200):
            if stop.wait(0.01):
                return
            s.cmd("move", 1, x - i % 40, y + i % 20)
    going = threading.Thread(target=carry)
    going.start()
    try:
        done = agent.raw(f"guard frame={frame} after 300 key {cid} a")
        assert done["ok"] and done["after"]["state"] == "unchanged", done
    finally:
        stop.set()
        going.join()
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: app.heard("cancelled"), "it to be let go of")
    s.alive()


def test_drag_icon_on_a_scaled_plane(s):
    """Scale belongs to the output. Desktop zoom never changes the icon's logical size."""
    s.cmd("move", 1, 200, 220)
    src = Told(s, 1)
    a = src.new("from")
    s.cmd("move", 1, 600, 220)
    dst = Told(s, 1)
    b = dst.new("to")
    for zoom in (1, 0.5):
        if zoom != 1:
            s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
            s.cmd("view", 1, "zoom", zoom)
            wait_for(lambda: abs(s.windows()[a]["scale"] - zoom) < 0.01, "the desk to shrink")
        src.do("icon", "from", "f11bc5")
        drag_over(s, src, a, dst, b)
        pos = inside(s, b, 80, 80)
        drag_picture(s, pos)
        src.do("no-icon", "drag-icon")
        drag_picture(s, pos, showing=False)
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: src.heard("finished"), "dropping after the icon surface has gone")
    s.alive()


test_drag_icon_on_a_scaled_plane.config = "output * scale 2\n"


def test_drag_icon_in_a_private_view(s):
    s.cmd("move", 1, 700, 350)
    app = Told(s, 1)
    app.new("mine")
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "850x600@2")
    app.do("icon", "mine", "f11bc5")
    app.do("carry", "mine")
    x, y = alex.spot("mine", 100, 100)
    alex.cmd("move", x, y)
    alex.cmd("button", "left", "down")
    wait_for(lambda: app.heard("button"), "the press on Alex's screen")
    alex.cmd("move", 400, 300)
    wait_for(lambda: near(alex.pixel(460, 305), ICON, 3), "the icon at Alex's pointer")
    assert not near(alex.pixel(468, 305), ICON, 3)
    alex.cmd("move", *alex.item("desktop", 2))
    wait_for(lambda: alex.desktop() == 2, "the desktop on the private screen to turn")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    alex.cmd("move", 400, 300)
    wait_for(lambda: near(alex.pixel(460, 305), ICON, 3), "the icon to follow to desktop two")
    assert alex.desktop() == 2 and not app.heard("cancelled", "dropped")
    alex.cmd("key", "Escape")
    alex.cmd("button", "left", "up")
    wait_for(lambda: app.heard("cancelled"), "Escape on the second desktop")
    assert not has_icon(alex.picture())
    alex.cmd("desktop", 1)
    assert not has_icon(alex.picture())
    s.alive()


def test_drag_icon_for_a_guest(s):
    s.cmd("move", 1, 650, 350)
    app = Told(s, 1)
    w = app.new("mine")
    s.cmd("move", 1, 1500, 850)
    guest = Guest(s)
    guest.may(w)
    view = lambda: shot_image(s.cmd("shot", "audience", guest.id))
    app.do("icon", "mine", "f11bc5")
    app.do("carry", "mine")
    x, y = guest.spot("mine", 100, 100)
    guest.viewer.pointer(x, y)
    guest.viewer.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "the guest's press")
    guest.viewer.pointer(700, 450, 1)
    wait_for(lambda: near(view().getpixel((760, 455)), ICON, 3), "the guest's own icon")
    guest.may(w, "box")
    wait_for(lambda: not has_icon(view()), "no icon of a window shown as a box")
    guest.viewer.pointer(700, 450)
    s.alive()


def test_drag_icon_cursor_removed(s):
    src, a, dst, b = drag_pair(s)
    s.cmd("move", 1, 1500, 850)
    s.cmd("focus", 1, "none")
    two = s.new_cursor("Alex")
    src.do("icon", "from", "f11bc5")
    drag_over(s, src, a, dst, b, cursor=two)
    pos = inside(s, b, 80, 80)
    drag_picture(s, pos)
    s.cmd("cursor-remove", two)
    wait_for(lambda: src.heard("cancelled"), "the cursor to go")
    drag_picture(s, pos, showing=False)
    s.alive()


def test_drag_icon_on_a_background_desktop(s):
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    agent.cmd("move", cid, 500, 300)
    app = Told(s, cid, agent=agent)
    a = app.new("mine")
    app.do("icon", "mine", "f11bc5")
    app.do("carry", "mine")
    x, y = inside(s, a, 80, 80)
    agent.cmd("move", cid, x, y)
    agent.cmd("button", cid, "left", "down")
    wait_for(lambda: app.heard("button"), "the press on the other desktop")
    agent.cmd("move", cid, 800, 450)
    shot = lambda: agent.cmd("shot", "cursor", cid)
    wait_for(lambda: near(shot_pixel(shot(), 860, 455), ICON, 3), "the icon in the background")
    assert not has_icon(shot_image(s.cmd("shot", "screen", "HEADLESS-1")))
    agent.cmd("button", cid, "left", "up")
    wait_for(lambda: app.heard("cancelled"), "the drag to end over the wallpaper")
    assert not has_icon(shot_image(shot()))
    s.alive()


def test_drag_to_another_app(s):
    """Use real data devices. Check both button lists again after leaving each grab."""
    src, a, dst, b = drag_pair(s)
    s.cmd("clip", 1, "set", text="ordinary")
    for how in ("read", "refuse", "escape", "leave", "twice"):
        dst.do("drops", "to", how)
        drag_over(s, src, a, dst, b)
        if how == "escape":
            s.cmd("key", 1, "Escape")
            wait_for(lambda: src.heard("cancelled"), "Escape before release")
        if how == "leave":
            s.cmd("move", 1, 800, 850)
            wait_for(lambda: dst.heard("out"), "leaving the destination")
            assert not src.heard("cancelled", "finished")
        s.cmd("button", 1, "left", "up")
        if how in ("read", "twice"):
            wait_for(lambda: src.heard("finished"), "finish after the transfer")
            assert src.heard("performed", "finished", "cancelled") == ["performed", "finished"]
            assert dst.heard("dropped", "received") == ["dropped to", "received carried"]
        else:
            wait_for(lambda: src.heard("cancelled"), "the refused drag to end")
            assert not dst.heard("dropped", "received") and not src.heard("performed", "finished")
        assert not dst.heard("button")
        assert src.heard("button") == ["button from down"]
        assert s.cmd("clip", 1)["text"] == "ordinary"
        for app, w, name in ((dst, b, "to"), (src, a, "from")):
            app.listen()
            s.cmd("click", 1, *inside(s, w, 80, 80))
            wait_for(lambda: app.heard("button") == [f"button {name} down", f"button {name} up"],
                     f"an ordinary click on {name}")
    # And straight back, with no pointer in the first app since.
    src.do("drops", "from", "read")
    for one, w, other, x in ((src, a, dst, b), (dst, b, src, a)):
        drag_over(s, one, w, other, x)
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: one.heard("finished"), "it to be dropped")
        assert other.heard("received") == ["received carried"]
    s.alive()


def test_drag_on_other_screens(s):
    """On an infinite desktop, further away and nearer; and by two people at once, each on
    a screen of their own, on another desktop than the main screen shows."""
    src, a, dst, b = drag_pair(s)

    def dropped(one, other, cursor=1):
        s.cmd("button", cursor, "left", "up")
        wait_for(lambda: one.heard("finished"), "it to be dropped")
        assert other.heard("received") == ["received carried"] and not other.heard("button")

    # Each with a pair of apps, side by side on the second desktop.
    people = []
    for name, y in (("Alex", 200), ("Robin", 520)):
        one = Own(s, name)
        one.cmd("click", *one.item("desktop", 2))
        wait_for(lambda: one.desktop() == 2, "them to be there")
        apps = []
        for app, x in (("from", 250), ("to", 900)):
            one.cmd("move", x, y)
            told = Told(s, one.cursor, f"{app}-{name}")
            apps += [told, told.new(f"{app}-{name}")]
        apps[2].do("drops", f"to-{name}", "read")
        people.append((one, apps))
    for one, apps in people:
        titles = {w: s.windows()[w]["title"] for w in apps[1::2]}
        drag_over(s, *apps, cursor=one.cursor, at=lambda w: one.spot(titles[w], 80, 80))
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    for one, apps in people:
        dropped(apps[0], apps[2], one.cursor)
    # The main screen meanwhile, from further away and from nearer.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    for zoom in (0.5, 1.4):
        s.cmd("view", 1, "zoom", zoom, 750, 400)
        assert look(s)["zoom"] == zoom
        drag_over(s, src, a, dst, b, at=lambda w: inside(s, w, round(80 * zoom), round(80 * zoom)))
        dropped(src, dst)
    s.alive()


def test_drag_over_window_buttons(s):
    """The sender covers the receiver. A pass over a button is not a choice."""
    no_admin(s, 1)
    src, a, dst, b = drag_pair(s)
    for w in (b, a):
        s.cmd("tile", w, "max")
        wait_for(lambda: s.windows()[w]["width"] == 1600, "the window to fill the screen")
    s.cmd("focus", 1, a)
    start_carry(s, src, "from", inside(s, a, 100, 100))
    x, y = panel_item(s, "window", b)
    bar = s.cmd("panel")["height"]
    colour = bytes.fromhex(s.cursors()[1]["color"][1:])

    def marked():
        shot = s.cmd("shot", "screen", "HEADLESS-1")
        return near(shot_pixel(shot, x - 15, bar - 2), tuple(colour), 3)

    s.cmd("move", 1, x, y)
    time.sleep(0.08)
    assert marked()
    s.cmd("move", 1, 800, 400)
    time.sleep(0.55)
    assert not marked()
    assert s.cursors()[1]["focus"] == a and not dst.heard("over")
    # Rights are checked again while waiting. The bar stays in the same place.
    s.cmd("move", 1, x, y)
    level(s, 1, "window", b, "see")
    time.sleep(0.65)
    assert s.cursors()[1]["focus"] == a
    s.cmd("move", 1, *panel_item(s, "window", a))
    level(s, 1, "window", b, "all")
    time.sleep(0.65)
    assert not s.windows()[a]["minimized"]
    began = time.monotonic()
    s.cmd("move", 1, *panel_item(s, "window", b))
    wait_for(lambda: s.cursors()[1]["focus"] == b, "the covered window to come forward")
    assert time.monotonic() - began >= 0.40
    assert not dst.heard("over", "button", "dropped")
    drop_carried(s, src, dst, (800, 400))
    s.alive()


def test_drag_desktop_removed_under_pointer(s):
    """A different desktop taking the hovered number gets a new half second."""
    src, a, dst, b = drag_pair(s)
    out = screen_name(s)
    s.cmd("send", b, "desktop", 3)
    start_carry(s, src, "from", inside(s, a, 80, 80))
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    time.sleep(0.25)
    began = time.monotonic()
    s.cmd("desktop-remove", out, 2)
    assert s.windows()[b]["desktop"] == 2
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    wait_for(lambda: s.cursors()[1]["desktop"] == 2, "the replacement desktop", 2)
    assert time.monotonic() - began >= 0.40
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    click_after_drag(s, dst, b, "to")
    s.alive()


def test_drag_source_exits_over_bar(s):
    """Closing the sender during hover cancels the switch and frees the pointer."""
    src, a, dst, b = drag_pair(s)
    pid = s.windows()[a]["pid"]
    start_carry(s, src, "from", inside(s, a, 80, 80))
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    os.kill(pid, signal.SIGTERM)
    wait_for(lambda: a not in s.windows(), "the sender to close")
    time.sleep(0.6)
    assert s.cursors()[1]["desktop"] == 1
    s.cmd("button", 1, "left", "up")
    assert not dst.heard("dropped", "received")
    click_after_drag(s, dst, b, "to")
    s.alive()


def test_drag_through_the_desktop_bar(s):
    src, a, dst, b = drag_pair(s)
    s.cmd("send", b, "desktop", 2)
    share, agent = lend(s, "windows=all", "watcher")
    cid = share["cursor"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    s.cmd("move", cid, 1550, 850)
    s.cmd("focus", cid, "none")
    level(s, cid, "window", a, "box")
    no_admin(s, 1)
    level(s, 1, "desktop", "HEADLESS-1", 3, "nothing")
    src.do("icon", "from", "f11bc5")
    start_carry(s, src, "from", inside(s, a, 80, 80))
    here = lambda: s.cmd("desktops")["screens"][0]["current"]
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    time.sleep(0.15)
    s.cmd("move", 1, *panel_item(s, "desktop", 3))
    time.sleep(0.65)
    assert here() == 1
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    wait_for(lambda: here() == 2, "the second desktop to come up")
    assert s.windows()[a]["desktop"] == 1 and not s.windows()[a]["visible"]
    s.cmd("move", 1, 700, 600)
    drag_picture(s, (700, 600))
    shot = agent.cmd("shot", "cursor", cid)
    assert near(shot_pixel(shot, 760, 605), (0x33, 0x38, 0x45), 3)
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    drag_picture(s, inside(s, b, 80, 80), showing=False)
    s.alive()


def click_after_drag(s, app, w, name):
    app.listen()
    s.cmd("click", 1, *inside(s, w, 80, 80))
    wait_for(lambda: app.heard("button") == [f"button {name} down", f"button {name} up"],
             f"an ordinary click on {name}")


def test_drag_by_desktop_keys(s):
    """Leave a negotiated target. The same grab and offer can reach a different one."""
    src, a, old, b = drag_pair(s)
    s.cmd("move", 1, 650, 650)
    dst = Told(s, 1)
    c = dst.new("there")
    dst.do("drops", "there", "read")
    s.cmd("send", c, "desktop", 2)
    drag_over(s, src, a, old, b)
    s.cmd("key", 1, "ctrl+alt+Right")
    wait_for(lambda: old.heard("out"), "leaving the old target")
    assert s.cursors()[1]["desktop"] == 2 and s.windows()[a]["desktop"] == 1
    drop_carried(s, src, dst, inside(s, c, 80, 80))
    assert not old.heard("dropped", "received")
    click_after_drag(s, dst, c, "there")
    s.cmd("desktop", 1, 1)
    click_after_drag(s, old, b, "to")
    click_after_drag(s, src, a, "from")
    # The source client stays alive but unmaps its window on the other desktop.
    start_carry(s, src, "from", inside(s, a, 80, 80))
    s.cmd("key", 1, "ctrl+alt+2")
    s.cmd("move", 1, *panel_item(s, "desktop", 1))
    src.do("hide", "from")
    wait_for(lambda: src.heard("cancelled"), "unmapping the hidden origin to cancel")
    s.cmd("button", 1, "left", "up")
    time.sleep(0.6)
    assert s.cursors()[1]["desktop"] == 2
    s.alive()


def test_drag_on_a_screen_of_ones_own(s):
    src, a, dst, b = drag_pair(s)
    s.cmd("minimize", b)
    s.cmd("send", b, "desktop", 2)
    assert s.windows()[a]["desktop"] == 1 and s.windows()[b]["minimized"]
    s.cmd("move", 1, 1500, 850)
    s.cmd("focus", 1, "none")
    alex = Own(s, "Alex", "390x750")
    src.do("icon", "from", "f11bc5")
    start_carry(s, src, "from", alex.spot("from", 80, 80), alex.cursor)

    def choose(button, number, name):
        alex.cmd("move", *alex.item(button, number))
        row = sheet_row(s, name, alex.cursor)
        alex.cmd("move", row["x"] + 20, row["y"] + row["height"] // 2)
        wait_for(lambda: not sheet(s, alex.cursor), f"choosing {name} by resting on it")

    choose("desktops", 1, "desktop-2")
    assert alex.desktop() == 2 and s.cmd("desktops")["screens"][0]["current"] == 1
    alex.cmd("move", 150, 450)
    wait_for(lambda: near(alex.pixel(210, 455), ICON, 3), "the icon on Alex's new desktop")
    assert not has_icon(shot_image(s.cmd("shot", "screen", "HEADLESS-1")))
    choose("windows", 0, f"window-{b}")
    assert not s.windows()[b]["minimized"] and s.cursors()[alex.cursor]["focus"] == b
    drop_carried(s, src, dst, alex.spot("to", 80, 80), alex.cursor)
    assert not has_icon(alex.picture())
    s.alive()


def test_drag_starts_over_the_bar(s):
    """The app starts its drag after the pointer has already reached the button."""
    src, a, dst, b = drag_pair(s)
    s.cmd("send", b, "desktop", 2)
    s.cmd("move", 1, *inside(s, a, 80, 80))
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: src.heard("button"), "the initiating press")
    s.cmd("move", 1, *panel_item(s, "desktop", 2))
    src.do("carry-now", "from")
    wait_for(lambda: s.cursors()[1]["desktop"] == 2, "a drag starting over a button", 2)
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    s.alive()


def test_drag_over_a_covered_button(s):
    src, a, dst, b = drag_pair(s)
    cover = Told(s, 1, "overlay")
    cover.do("panel", "bar", "overlay")
    start_carry(s, src, "from", inside(s, a, 80, 80))
    x, y = panel_item(s, "desktop", 2)
    s.cmd("move", 1, x, y)
    cover.do("cover-bar", "bar")
    layer = next(w for w in s.layers() if w["namespace"] == "bar")
    assert layer["x"] <= x < layer["x"] + layer["width"] and layer["y"] <= y
    time.sleep(0.6)
    assert s.cursors()[1]["desktop"] == 1
    drop_carried(s, src, dst, inside(s, b, 80, 80))
    s.alive()


def test_drag_scrolling_a_list(s):
    """Scrolling away from a desktop and back gives it a fresh half second."""
    s.cmd("move", 1, 400, 350)
    src = Told(s, 1)
    src.new("from")
    s.cmd("move", 1, 1550, 850)
    alex = Own(s, "Alex", "390x240")
    start_carry(s, src, "from", alex.spot("from", 80, 80), alex.cursor)
    alex.cmd("move", *alex.item("desktops", 1))
    row = sheet_row(s, "desktop-2", alex.cursor)
    alex.cmd("move", row["x"] + 20, row["y"] + row["height"] // 2)
    time.sleep(0.23)
    alex.cmd("scroll", 1)
    assert sheet_row(s, "desktop-2", alex.cursor)["y"] != row["y"]
    began = time.monotonic()
    alex.cmd("scroll", -1)
    assert sheet_row(s, "desktop-2", alex.cursor)["y"] == row["y"]
    wait_for(lambda: alex.desktop() == 2, "the row to be chosen", 2)
    assert time.monotonic() - began >= 0.40
    alex.cmd("key", "Escape")
    alex.cmd("button", "left", "up")
    wait_for(lambda: src.heard("cancelled"), "the original drag to end")
    s.alive()


def test_drag_released_on_the_bar(s):
    src, a, dst, b = drag_pair(s)
    for escape in (False, True):
        start_carry(s, src, "from", inside(s, a, 80, 80))
        s.cmd("move", 1, *panel_item(s, "desktop", 2))
        if escape:
            s.cmd("key", 1, "Escape")
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: src.heard("cancelled"), "the drag to end over the bar")
        time.sleep(0.6)
        assert s.cursors()[1]["desktop"] == 1 and not src.heard("performed")
        assert not dst.heard("dropped", "received")
    s.cmd("move", 1, 1500, 850)
    s.cmd("focus", 1, "none")
    two = s.new_cursor("Robin")
    start_carry(s, src, "from", inside(s, a, 80, 80), two)
    s.cmd("move", two, *panel_item(s, "desktop", 2))
    s.cmd("cursor-remove", two)
    wait_for(lambda: src.heard("cancelled"), "the carrier to go")
    time.sleep(0.6)
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.alive()


def test_the_keyboard_after_a_drag(s):
    """What somebody types goes elsewhere while they drag. wlroots tells an app nothing of
    that in the middle of a drag: it has to hear of it when that is over, or it goes on
    looking as if it were the one that is typed in."""
    src, a, dst, b = drag_pair(s)
    for end in ("drop", "escape", "over nothing"):
        s.cmd("focus", 1, a)
        wait_for(lambda: s.cursors()[1]["focus"] == a, "the first to be typed in")
        time.sleep(0.2)
        drag_over(s, src, a, dst, b)
        s.cmd("focus", 1, b)
        wait_for(lambda: dst.heard("typing"), "the other to be typed in")
        seen = len(dst.heard("ready-copy"))
        s.cmd("move", 1, *inside(s, b, 90, 80))
        if end == "drop":
            wait_for(lambda: len(dst.heard("ready-copy")) > seen, "the target")
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: src.heard("finished"), "it to be dropped")
        else:
            if end == "escape":
                s.cmd("key", 1, "Escape")
            else:
                s.cmd("move", 1, 800, 850)
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: src.heard("cancelled"), "it to be let go of")
        wait_for(lambda: src.heard("typing", "nottyping")[-1:] == ["nottyping from"],
                 f"the first to hear that it is not typed in, after {end}: {src.said()[-12:]}")
        s.cmd("key", 1, "x")
        wait_for(lambda: dst.heard("key"), "the letter in the other")
        assert dst.heard("typing", "nottyping")[-1:] == ["typing to"] and not src.heard("key"), dst.said()
        # And the other way about: it hears of it when it is typed in again.
        src.listen()
        s.cmd("focus", 1, a)
        wait_for(lambda: src.heard("typing") == ["typing from"], "the first to hear that it is typed in")
    s.alive()


def test_a_key_let_go_of_in_a_drag(s):
    """Ctrl is held when they begin to drag, and not when they are through. The next letter
    is a letter; and one that was down is not down for ever. If nothing was, the app is
    not told anything."""
    src, a, dst, b = drag_pair(s)
    s.cmd("focus", 1, a)
    for w in (b, a):  # (to another app; and within one)
        for key in ("ctrl", "a", None):
            src.listen()
            if key:
                s.cmd("key", 1, key, "down")
                wait_for(lambda: src.heard("held" if key == "ctrl" else "key"), "it to be down")
            start_carry(s, src, "from", inside(s, a, 80, 80))
            s.cmd("move", 1, *inside(s, w, 120, 80))
            if key:
                s.cmd("key", 1, key, "up")
            s.cmd("move", 1, 800, 850)
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: src.heard("cancelled"), "it to be let go of")
            time.sleep(0.2)
            told = src.heard("typing", "nottyping", "held", "key")
            assert told[-3:] == ["nottyping from", "typing from", "held 0"] if key else not told, (key, told)
            src.listen()
            s.cmd("key", 1, "b")
            wait_for(lambda: src.heard("key", "held") == ["key from down", "key from up"], "the letter by itself")
    s.alive()


def test_a_drop_and_what_opens(s):
    """Somebody else was the last to click in the app it is dropped on. The window it
    opens for that is of whoever dropped it there."""
    src, a, dst, b = drag_pair(s)
    two = s.new_cursor("Alex")
    s.cmd("click", two, *inside(s, b, 60, 60))
    s.cmd("focus", two, "none")
    s.cmd("move", two, 800, 850)
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("finished"), "it to be dropped")
    c = dst.new("opened")
    wait_for(lambda: s.cursors()[1]["focus"] == c, "it to be theirs")
    assert s.cursors()[two]["focus"] != c
    s.alive()


def test_a_drop_and_either_app_gone(s):
    """The app under it is killed; or it is, or the one it comes from, or it never says it
    has what it was given, once that was dropped. The other goes on, and so does qoo."""
    def end(w):
        os.kill(s.windows()[w]["pid"], signal.SIGKILL)
        wait_for(lambda: w not in s.windows(), "it to be gone")

    def again(app, name, x):
        s.cmd("move", 1, x, 300)
        app = Told(s, 1, app)
        return app, app.new(name)

    src, a, dst, b = drag_pair(s)
    src.do("icon", "from", "f11bc5")
    pos = inside(s, b, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_picture(s, pos)
    end(b)
    drag_picture(s, pos)
    s.cmd("move", 1, 800, 800)
    assert not src.heard("cancelled", "performed")  # (it is in their hand yet)
    drag_picture(s, (800, 800))
    s.cmd("button", 1, "left", "up")
    drag_picture(s, (800, 800), showing=False)
    wait_for(lambda: src.heard("cancelled"), "nothing to drop it on")
    click_after_drag(s, src, a, "from")

    dst, b = again("second", "to", 1200)
    dst.do("drops", "to", "keep")
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("performed") and dst.heard("dropped"), "the drop")
    assert not src.heard("cancelled", "finished")
    end(b)
    wait_for(lambda: src.heard("cancelled"), "it to be told that nobody took it")
    click_after_drag(s, src, a, "from")

    dst, b = again("third", "to", 1200)
    dst.do("drops", "to", "keep")
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: dst.heard("dropped"), "the drop")
    time.sleep(0.5)
    assert not src.heard("cancelled")
    wait_for(lambda: src.heard("cancelled"), "it to be given up")
    dst.do("finish", "to")  # late, and no matter
    click_after_drag(s, dst, b, "to")

    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("performed") and dst.heard("dropped"), "the drop")
    end(a)
    dst.do("finish", "to")
    click_after_drag(s, dst, b, "to")
    s.alive()


test_a_drop_and_either_app_gone.env = {"QOO_DROP_MS": "1500"}


def test_drag_text_between_editors(s):
    """Two real ones. GTK says once more that it takes it when it already has it."""
    paths = [os.path.join(s.dir, name) for name in ("one.txt", "two.txt")]
    ids = []
    for path, text, x in zip(paths, ("alphabet", ""), (390, 1200)):
        with open(path, "w") as f:
            f.write(text)
        s.cmd("move", 1, x, 300)
        ids.append(s.spawn_window(1, f"mousepad --disable-server {path}")["id"])
    a, b = ids
    time.sleep(0.8)
    s.click_window(1, a, 200, 200)
    s.cmd("key", 1, "ctrl+a")
    time.sleep(0.3)
    x, y = inside(s, a, 30, 41)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "down")
    for i in range(12):
        s.cmd("move", 1, x + 3 * i, y + i)
        time.sleep(0.02)
    tx, ty = inside(s, b, 200, 220)
    for i in range(1, 11):
        s.cmd("move", 1, x + (tx - x) * i // 10, y + (ty - y) * i // 10)
        time.sleep(0.03)
    time.sleep(0.3)
    s.cmd("button", 1, "left", "up")
    time.sleep(0.5)
    s.cmd("focus", 1, b)
    s.cmd("key", 1, "ctrl+s")
    wait_for(lambda: open(paths[1]).read().strip() == "alphabet", "it to be in the other")
    assert open(paths[0]).read() == "alphabet" and "*" not in s.windows()[a]["title"]
    s.alive()


def two_drag_pairs(s):
    src, a, dst, b = drag_pair(s)
    two = s.new_cursor("Alex")
    s.cmd("move", two, 300, 650)
    other = Told(s, two)
    c = other.new("also")
    s.cmd("move", two, 1200, 650)
    last = Told(s, two)
    d = last.new("last")
    last.do("drops", "last", "read")
    return (src, a, dst, b), (other, c, last, d), two


def test_two_drags_when_the_screen_turns(s):
    """Only the person who turns the screen takes their drag along."""
    first, second, two = two_drag_pairs(s)
    src, _, old, b = first
    other, _, last, d = second
    s.cmd("move", two, 1550, 850)
    s.cmd("move", 1, 700, 600)
    new = Told(s, 1)
    w = new.new("there")
    s.cmd("tile", w, "bottom-right")
    wait_for(lambda: s.windows()[w]["width"] == 800, "the new target to fill the corner")
    new.do("drops", "there", "read")
    s.cmd("send", w, "desktop", 2)
    for closed in (False, True):
        # When kept off the next desktop Alex still has a pointer for its bar.
        if closed:
            no_admin(s, two)
            level(s, two, "desktop", "HEADLESS-1", 2, "nothing")
        src.do("icon", "from", "f11bc5")
        other.do("icon", "also", "1defb1")
        drag_over(s, *first)
        drag_over(s, *second, cursor=two)
        mine, pos = inside(s, b, 80, 80), inside(s, d, 80, 80)
        drag_picture(s, pos, SECOND_ICON)
        new.listen()
        s.cmd("key", 1, "ctrl+alt+2")
        wait_for(lambda: other.heard("cancelled") and old.heard("out") and last.heard("out"),
                 "both targets to be left and only Alex's drag cancelled")
        assert not src.heard("cancelled", "performed") and not other.heard("performed")
        assert not old.heard("dropped", "received") and not last.heard("dropped", "received")
        here = s.cursors()
        assert here[1]["desktop"] == 2 and here[two]["desktop"] == 1 and not here[two]["here"]
        target = s.windows()[w]["content"]
        assert target["x"] <= pos[0] < target["x"] + target["width"]
        assert target["y"] <= pos[1] < target["y"] + target["height"]
        drag_picture(s, pos, SECOND_ICON, showing=False)
        # An ordinary cursor can join the new desktop by moving, with the
        # button still down. The release must not drop into the window there.
        s.cmd("move", two, *pos)
        assert s.cursors()[two]["here"] == (not closed)
        s.cmd("button", two, "left", "up")
        s.cmd("move", two, 50, 850)
        if not closed:
            s.cmd("focus", two, "none")
        assert not new.heard("over", "dropped", "received", "button"), new.said()
        drag_picture(s, mine)
        drop_carried(s, src, new, pos)
        assert new.heard("over") == ["over there"]
        s.cmd("desktop", 1, 1)
    s.alive()


def test_two_drags_at_once(s):
    first_pair, second_pair, two = two_drag_pairs(s)
    src, a, dst, b = first_pair
    other, c, last, d = second_pair
    src.do("icon", "from", "f11bc5")
    other.do("icon", "also", "1defb1")
    first, second = inside(s, b, 80, 80), inside(s, d, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_over(s, other, c, last, d, cursor=two)
    drag_picture(s, first)
    drag_picture(s, second, SECOND_ICON)
    s.cmd("key", 1, "Escape")
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("cancelled"), "only the first to let go")
    assert not last.heard("out") and not dst.heard("dropped")
    drag_picture(s, first, showing=False)
    drag_picture(s, second, SECOND_ICON)
    s.cmd("button", two, "left", "up")
    wait_for(lambda: other.heard("finished"), "Alex to drop")
    assert last.heard("received") == ["received carried"]
    drag_picture(s, second, SECOND_ICON, showing=False)
    s.alive()


def test_drag_loses_its_source(s):
    src, a, dst, b = drag_pair(s)
    src.do("icon", "from", "f11bc5")
    pos = inside(s, b, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_picture(s, pos)
    os.kill(s.windows()[a]["pid"], signal.SIGTERM)
    wait_for(lambda: a not in s.windows() and dst.heard("out"), "the source to disappear")
    drag_picture(s, pos, showing=False)
    s.cmd("button", 1, "left", "up")
    s.cmd("click", 1, *inside(s, b, 80, 80))
    wait_for(lambda: dst.heard("button") == ["button to down", "button to up"], "the next click")
    assert not dst.heard("dropped", "received")
    s.alive()


def test_drag_and_lock(s):
    src, a, dst, b = drag_pair(s)
    src.do("icon", "from", "f11bc5")
    pos = inside(s, b, 80, 80)
    drag_over(s, src, a, dst, b)
    drag_picture(s, pos)
    s.cmd("lock")
    wait_for(lambda: src.heard("cancelled") and dst.heard("out"), "lock to end both grabs")
    s.cmd("button", 1, "left", "up")
    s.type(1, "open sesame\n")
    drag_picture(s, pos, showing=False)
    s.cmd("click", 1, *inside(s, b, 80, 80))
    wait_for(lambda: dst.heard("button") == ["button to down", "button to up"], "after unlock")
    assert not dst.heard("dropped", "received")
    s.alive()


test_drag_and_lock.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_drag_needs_both_apps(s):
    src, a, dst, b = drag_pair(s)

    def refused(source, w, target, other):
        drag_over(s, source, w, target, other, False)
        s.cmd("button", 1, "left", "up")
        wait_for(lambda: source.heard("cancelled"), "nowhere to drop")
        assert not target.heard("over", "dropped", "received")

    no_admin(s, 1)
    level(s, 1, "window", b, "see")
    refused(src, a, dst, b)
    level(s, 1, "window", b, "all")
    # As with pasting, another window of the app that is not theirs is no matter.
    s.cmd("move", 1, 1200, 700)
    level(s, 1, "window", dst.new("other"), "see")
    drag_over(s, src, a, dst, b)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("finished"), "it to be dropped")
    assert dst.heard("received") == ["received carried"]
    # Whoever types there while they carry something does type there.
    drag_over(s, src, a, dst, b)
    s.cmd("focus", 1, b)
    s.cmd("key", 1, "x")
    wait_for(lambda: dst.heard("key"), "the letter to arrive")
    s.cmd("move", 1, 800, 850)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("cancelled"), "it to be let go of")
    s.cmd("focus", 1, a)
    two = s.new_cursor("Alex")
    s.cmd("move", two, 1550, 850)
    s.cmd("focus", two, b)
    refused(src, a, dst, b)
    s.cmd("focus", two, "none")
    s.cmd("move", two, *inside(s, b, 50, 50))
    refused(src, a, dst, b)
    s.cmd("move", two, 1550, 850)
    drag_over(s, src, a, dst, b)
    s.cmd("focus", two, b)
    s.cmd("key", two, "a")
    wait_for(lambda: dst.heard("out") and dst.heard("key"), "Alex to get the keyboard")
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: src.heard("cancelled"), "the target is busy")
    assert not dst.heard("dropped")
    s.cmd("cursor-remove", two)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 750, 680)
    its = Told(s, cid, "agent", agent)
    c = its.new("its")
    s.cmd("focus", cid, "none")
    s.cmd("move", cid, 1550, 850)
    refused(src, a, its, c)
    refused(its, c, dst, b)
    s.alive()


def test_a_drag_that_is_broken_off(s):
    """Changing desktops leaves the target. Escape ends the original drag.
    Another button meanwhile does nothing at all."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1300, 300)
    app.new("two")
    s.cmd("move", 1, 800, 300)
    c = s.spawn_window(1, "foot -T between -w 200x200 sh -c 'sleep 100'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "1000x700")

    def carry():
        app.do("carry", "one")
        x, y = alex.spot("one", 100, 100)
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")
        wait_for(lambda: app.heard("button"), "it to be pressed")
        for step in range(40):
            alex.cmd("move", x + step % 20, y + 2)
            if app.heard("over"):
                break
            time.sleep(0.05)
        assert app.heard("over") == ["over one"], app.said()
    carry()
    alex.cmd("move", *alex.spot("two", 100, 100))
    wait_for(lambda: app.heard("over")[-1] == "over two", "it to be over the other")
    alex.cmd("key", "alt+ctrl+2")
    wait_for(lambda: "out two" in app.heard("out"), "leaving the second window")
    assert alex.desktop() == 2 and not app.heard("cancelled", "dropped"), app.said()
    alex.cmd("key", "Escape")
    alex.cmd("button", "left", "up")
    wait_for(lambda: app.heard("cancelled"), "Escape to end the drag")
    alex.cmd("desktop", 1)
    # Another button, over the desktop and somebody else's window.
    carry()
    focus = s.cursors()[alex.cursor]["focus"]
    for place in ((500, 650), alex.spot("between", 100, 100), alex.spot("between", 100, 10)):
        alex.cmd("move", *place)
        alex.cmd("button", "right", "down")
        alex.cmd("button", "right", "up")
        assert not alex.cmd("launcher")["launcher"] and not sheet(s, alex.cursor), place
        assert s.cursors()[alex.cursor]["focus"] == focus != c, place
    alex.cmd("button", "right", "down")
    alex.cmd("move", *alex.spot("two", 100, 100))
    wait_for(lambda: app.heard("over")[-1] == "over two", "it to be over the other")
    assert not app.heard("dropped", "cancelled")
    alex.cmd("button", "left", "up")
    wait_for(lambda: app.heard("finished"), f"it to be dropped: {app.said()}")
    alex.cmd("button", "right", "up")
    app.do("plain", "two")
    alex.cmd("click", *alex.spot("two", 100, 100))
    wait_for(lambda: app.heard("button") == ["button two down", "button two up"], f"an ordinary click: {app.said()}")
    s.alive()


def test_a_drag_across_a_gap(s):
    """Something is dragged from one window of an app to another, over the desktop
    between them and somebody else's window: it is still in their hand there."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1300, 300)
    app.new("two")
    s.cmd("move", 1, 800, 300)
    c = s.spawn_window(1, "foot -T between -w 200x200 sh -c 'sleep 100'")
    at = lambda title: (lambda w: (w["x"] + w["width"] // 2, w["y"] + w["height"] // 2))(
        next(w for w in s.windows().values() if w["title"] == title))
    x, y = at("one")
    for last in ("two", None):
        app.do("carry", "one")
        s.cmd("move", 1, x, y)
        s.cmd("button", 1, "left", "down")
        wait_for(lambda: app.heard("button"), "it to be pressed")
        for step in range(40):  # (it begins when the app says so, and then as they move)
            s.cmd("move", 1, x + step % 20, y + 2)
            if app.heard("over"):
                break
            time.sleep(0.05)
        assert app.heard("over") == ["over one"], app.said()
        s.cmd("move", 1, x, 850)  # over the empty desktop
        s.cmd("move", 1, x + 20, 850)
        s.cmd("move", 1, *at("between"))
        wait_for(lambda: app.heard("out"), "it to be over nothing of theirs")
        assert not app.heard("cancelled", "dropped"), app.said()
        if last:
            s.cmd("move", 1, *at("two"))
            wait_for(lambda: app.heard("over")[-1] == "over two", "it to be over the other")
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: app.heard("finished"), f"it to be dropped: {app.said()}")
            assert app.heard("dropped") == ["dropped two"] and not app.heard("cancelled")
        else:
            s.cmd("move", 1, 800, 850)  # the window in between may now take a drop
            s.cmd("button", 1, "left", "up")
            wait_for(lambda: app.heard("cancelled"), f"it to be over: {app.said()}")
            assert not app.heard("dropped")
    # And the button is up for everybody.
    s.cmd("click", 1, *at("between"))
    assert s.cursors()[1]["focus"] == c["id"]
    app.do("plain", "two")
    s.cmd("click", 1, *at("two"))
    wait_for(lambda: app.heard("button") == ["button two down", "button two up"], "an ordinary click")
    s.alive()
