"""Notifications, banners and questions that need an answer."""
import json
import os
import re
import subprocess
import time

from support import (
    wait_for, read, expect_file, answer, panel_item, sheet, sheet_row, person, click_row, right_click,
    recent_dot, near, shot_pixel, shot_image, Wire, middle, lend, screen_name, Told, refused, level, Own,
    tap, where, app_banner, settled,
)


def test_notifications(s):
    """qoo is the notification service: notify-send works, and a notification
    carries the cursor of the program that sent it."""
    a, clicked = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "clicked.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    assert s.cmd("notifications")["service"] is True
    info = s.run("gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                 "--object-path", "/org/freedesktop/Notifications",
                 "--method", "org.freedesktop.Notifications.GetServerInformation")
    assert "'qoo'" in info, info

    # Sent by a program cursor 2 started: it is cursor 2's.
    s.cmd("spawn", two, text="notify-send -a Builder 'Build finished' 'All <b>21</b> tests passed &amp; pushed'")
    note = wait_for(lambda: s.notifications(), "the notification")[0]
    assert note["cursor"] == two and note["app"] == "Builder", note
    assert note["summary"] == "Build finished", note
    assert note["body"] == "All 21 tests passed & pushed", note  # markup shown as text
    assert note["visible"] and note["x"] + note["width"] <= 1600 and note["y"] >= 34, note

    # Typed in cursor 1's terminal: it is cursor 1's.
    s.type(1, "")  # (the terminal runs cat; use a second terminal with a shell)
    shell = s.spawn_window(1, "foot")
    time.sleep(0.5)
    s.type(1, "notify-send -t 0 'From the terminal'\n")
    wait_for(lambda: len(s.notifications()) == 2, "the second notification")
    mine = [n for n in s.notifications() if n["summary"] == "From the terminal"][0]
    assert mine["cursor"] == 1, mine
    assert mine["y"] > note["y"], (mine, note)  # stacked under the first
    s.screenshot("stacked")

    # A click puts one away, and does not disturb anyone's focus.
    s.cmd("move", two, mine["x"] + 100, mine["y"] + 20)
    s.cmd("button", two, "left")
    wait_for(lambda: [n["id"] for n in s.notifications()] == [note["id"]], "the click to dismiss it")
    assert s.cursors()[1]["focus"] == shell["id"]

    # Through the control socket, and expiry.
    s.cmd("dismiss", note["id"])
    reply = s.cmd("notify", two, text="From an agent\nwith a body")
    listed = s.notifications()
    assert [n["id"] for n in listed] == [reply["id"]] and listed[0]["body"] == "with a body", listed
    s.cmd("dismiss", reply["id"])
    s.cmd("spawn", 1, text="notify-send -t 400 'Brief'")
    wait_for(lambda: s.notifications(), "the brief notification")
    wait_for(lambda: not s.notifications(), "it to expire", timeout=5)

    # A second bus (the one a container of apps has) can be joined too.
    other = os.path.join(s.runtime, "other-bus")
    s.helpers.append(subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", f"--address=unix:path={other}"],
        env=s.env, stdout=s.log, stderr=subprocess.STDOUT))
    wait_for(lambda: os.path.exists(other), "the second bus")
    s.cmd("notify-bus", text=other)
    assert s.cmd("notifications")["buses"] == 2
    subprocess.run(["notify-send", "From the other bus"], check=True, timeout=10,
                   env={**s.env, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={other}"})
    far = wait_for(lambda: s.notifications(), "a notification from the second bus")[0]
    assert far["summary"] == "From the other bus" and far["cursor"] is None, far
    s.cmd("dismiss", far["id"])
    assert s.q.cmd("notify-bus", text="/nonexistent/bus")["ok"] is False

    # An app that wants to hear about the click gets told.
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -A default=Open \"Click me\" > {clicked}'")
    button = wait_for(lambda: s.notifications(), "the clickable notification")[0]
    s.cmd("move", 1, button["x"] + 50, button["y"] + 20)
    s.cmd("button", 1, "left")
    expect_file(clicked, "default\n")
    s.alive()


test_notifications.dbus = True


def notice_reply(app, dismissed=False):
    """The sender hears the token for its own id immediately before default."""
    sent, = app.heard("sent")
    number = sent.split()[1]
    closed = f"NotificationClosed {number}"
    wait_for(lambda: closed in app.heard("NotificationClosed"), "the reply to the sender", timeout=2)
    signals = app.heard("ActivationToken", "ActionInvoked", "NotificationClosed")
    if dismissed:
        assert signals == [closed], signals
        return
    assert len(signals) == 3 and signals[1:] == [f"ActionInvoked {number} default", closed], signals
    assert signals[0].startswith(f"ActivationToken {number} "), signals
    return signals[0].split()[2]


def open_card(s, app, name="", button="left"):
    app.do("notice", name)
    card, = s.notifications()
    s.cmd("move", 1, card["x"] + 60, card["y"] + 20)
    s.cmd("button", 1, button)
    return notice_reply(app, button != "left")


def test_notice_open_on_monitor(s):
    """With just one window, visit it even if the app never asks. Only once."""
    app = Told(s, 1)
    mail = app.new("Mail")
    s.cmd("desktop", 1, 2)
    open_card(s, app, button="right")
    assert s.cursors()[1]["desktop"] == 2
    token = open_card(s, app)
    assert s.cursors()[1]["focus"] == mail
    s.cmd("desktop", 1, 2)
    app.do("activate", "Mail", token)
    assert s.cursors()[1]["desktop"] == 2


def test_notice_open_after_sender_leaves(s):
    """A helper leaves the bus while its one window stays open."""
    alex = Own(s, "Alex", "390x844", home=True)
    for cursor in (alex.cursor, 1):
        app = Told(s, cursor)
        mail = app.new("Letters" if cursor == alex.cursor else "Inbox")
        s.cmd("desktop", cursor, 2)
        app.do("notice")
        app.do("leave-bus")
        if cursor == alex.cursor:
            alex.cmd("click", 180, 72)
        else:
            card, = s.notifications()
            s.cmd("click", 1, card["x"] + 60, card["y"] + 20)
        assert s.cursors()[cursor]["focus"] == mail, (cursor, s.cursors())


def test_notice_open_on_two_screens(s):
    """Follow the app's choice to the other screen and restore only that window."""
    outputs = s.outputs()
    left, right = sorted(outputs, key=lambda name: outputs[name]["x"])
    s.cmd("move", 1, 400, 300)
    app = Told(s, 1)
    mail, diary = app.new("Mail"), app.new("Diary")
    s.cmd("send", mail, "screen", right)
    s.cmd("send", mail, "desktop", 2)
    s.cmd("minimize", mail)
    assert s.windows()[mail]["minimized"] and s.cursors()[1]["output"] == left
    token = open_card(s, app, "Mail")
    wait_for(lambda: s.cursors()[1]["focus"] == mail, "Mail on the other screen")
    at = s.cursors()[1]
    assert (at["output"], at["desktop"]) == (right, 2) and not s.windows()[mail]["minimized"]
    app.do("activate", "Diary", token)
    assert s.cursors()[1]["focus"] == mail and s.windows()[diary]["output"] == left


test_notice_open_on_two_screens.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_notice_open_at_home(s):
    """The banner on a phone opens the right one inside Home."""
    alex = Own(s, "Alex", "390x844", home=True)
    app = Told(s, alex.cursor)
    mail, diary = app.new("Mail"), app.new("Diary")
    for name, window in (("Mail", mail), ("Diary", diary)):
        alex.cmd("desktop", 2)
        before = app_banner(alex.picture())
        app.do("notice", name)
        wait_for(lambda: app_banner(alex.picture()) != before, "the banner on the phone")
        assert not s.notifications()
        alex.cmd("click", 180, 72)
        notice_reply(app)
        wait_for(lambda: s.cursors()[alex.cursor]["focus"] == window, f"{name} at Home")
        assert where(s, alex) == (alex.who, 1) and s.cursors()[1]["focus"] is None


def test_notice_open_from_list(s):
    """It is the reader who goes, with the access they have when the app replies."""
    app = Told(s, 1)
    mail = app.new("Mail")
    diary = app.new("Diary")
    s.cmd("focus", 1, diary)
    alex = Own(s, "Alex")
    for access in ("nothing", "see", "use"):
        level(s, alex.cursor, "window", mail, "use")
        alex.cmd("desktop", 2)
        app.do("notice")
        tap(alex, "clock")
        assert "Mail" in sheet_row(s, "notice-1", alex.cursor)["label"]
        click_row(s, "notice-1", alex.cursor)
        token = notice_reply(app)
        if sheet(s, alex.cursor):
            alex.cmd("sheet", "close")
        assert alex.desktop() == 2
        level(s, alex.cursor, "window", mail, access)
        app.do("activate", "Mail", token)
        assert alex.desktop() == (2 if access == "nothing" else 1)
        assert (s.cursors()[alex.cursor]["focus"] == mail) == (access == "use")
        assert s.cursors()[1]["focus"] == diary


def test_notice_open_only_original_windows(s):
    """Neither another program with the same app id nor a new opening can use it."""
    app, other = Told(s, 1), Told(s, 1)
    app.new("Mail")
    app.new("Diary")
    other.new("Other")
    s.cmd("desktop", 1, 2)
    token = open_card(s, app)
    s.cmd("lock")
    app.do("activate", "Mail", token)
    s.type(1, "open sesame\n")
    assert s.cursors()[1]["desktop"] == 2
    other.do("activate", "Other", open_card(s, app))
    assert s.cursors()[1]["desktop"] == 2
    token = open_card(s, app)
    app.do("hide", "Mail")
    s.cmd("desktop", 1, 1)
    app.do("show", "Mail")
    wait_for(lambda: any(w["title"] == "Mail" for w in s.windows().values()), "Mail to reopen")
    s.cmd("desktop", 1, 2)
    app.do("activate", "Mail", token)
    assert s.cursors()[1]["desktop"] == 2 and s.cursors()[1]["focus"] is None


test_notice_open_only_original_windows.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_notice_open_too_late(s):
    app = Told(s, 1)
    app.new("Mail")
    app.new("Diary")
    s.cmd("desktop", 1, 2)
    token = open_card(s, app)
    time.sleep(5.2)
    app.do("activate", "Mail", token)
    assert s.cursors()[1]["desktop"] == 2


for test in (test_notice_open_on_monitor, test_notice_open_after_sender_leaves,
             test_notice_open_on_two_screens, test_notice_open_at_home,
             test_notice_open_from_list, test_notice_open_only_original_windows, test_notice_open_too_late):
    test.dbus = True


def test_recent_notifications(s):
    """What each could see then and still may, also at 320 pixels."""
    alex = Own(s, "Alex", "320x600")
    share, watcher = lend(s, "windows=all", "watcher", how="new-view")
    s.cmd("move", 1, 400, 300)

    def recent(cursor=1):
        if cursor == 1:
            s.cmd("click", 1, *panel_item(s, "clock"))
        else:
            alex.cmd("click", *alex.item("desktops", alex.desktop()))
            click_row(s, "notices", cursor)
        page = sheet(s, cursor)
        assert page["title"] == "Notifications", page
        if cursor != 1:
            assert 0 <= page["x"] <= 320 - page["width"], page
        return [r["label"] for r in page["rows"] if r["id"].startswith("notice-")]

    def masked():
        page = sheet(s)
        x, y, w, h = (page[k] for k in ("x", "y", "width", "height"))
        image = shot_image(watcher.cmd("shot", "cursor", share["cursor"])).convert("RGB")
        return (x, y, w, h), image

    assert not recent()
    empty, before = masked()
    s.cmd("sheet", 1, "close")
    for i in range(22):
        s.cmd("dismiss", s.cmd("notify", 1, text=f"Build {i}")["id"])
    expected = [f"Build {i}" for i in range(21, 1, -1)]
    assert recent() == expected
    full, after = masked()
    x, y, w, h = full
    assert empty[:3] == full[:3] and empty[3] < h, (empty, full)
    # The card fits its contents, but a watcher sees the same full patch both times.
    box = (x + 4, y + 4, x + w - 4, y + h - 4)
    assert len(before.crop(box).getcolors(2) or []) == 1
    assert before.crop(box).tobytes() == after.crop(box).tobytes()
    assert not sheet_row(s, "notice-1")["enabled"]
    assert re.search(r"\d{1,2}:\d\d", sheet_row(s, "notice-1")["value"])
    s.cmd("sheet", 1, "close")
    assert not recent(alex.cursor)
    alex.cmd("sheet", "close")
    alex.item("clock")
    assert not recent_dot(s, alex)
    mine = s.cmd("notify", alex.cursor, text="For Alex\nOn the phone")["id"]
    wait_for(lambda: recent_dot(s, alex), "a dot on Alex's own clock")
    # Give the main cursor unread mail too, then wait for its bar to redraw.
    s.cmd("dismiss", s.cmd("notify", 1, text="On the desk")["id"])
    expected = ["On the desk", *expected[:-1]]
    w = s.spawn_window(1, "foot -T redraw -w 700x420")["id"]
    panel_item(s, "window", w)
    main = next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    shot = watcher.cmd("shot", "cursor", share["cursor"])
    assert not near(shot_pixel(shot, main["x"] + main["width"] - 5, 4), (235, 238, 243), 12)
    s.cmd("unshare", share["id"])
    s.cmd("focus", alex.cursor, w)
    alex.item("near", w)
    assert not any(i["kind"] == "clock" for i in s.cmd("panel", alex.cursor)["items"])
    wait_for(lambda: recent_dot(s, alex), "a dot at top left of Desktops while Fit is showing")
    alex.cmd("desktop", 2)
    assert recent(alex.cursor) == ["For Alex\nOn the phone"]
    wait_for(lambda: not recent_dot(s, alex), "opening the list to clear the dot")
    assert not sheet_row(s, "notice-1", alex.cursor)["enabled"]
    click_row(s, "clear", alex.cursor)
    assert not any(n["id"] == mine for n in s.notifications())
    s.cmd("dismiss", mine)
    assert not recent(alex.cursor)
    alex.cmd("sheet", "close")
    loan = s.cmd("share", 1, "helper")["share"]
    assert not recent()
    s.cmd("sheet", 1, "close")
    s.cmd("unshare", loan["id"])
    assert recent() == expected
    s.cmd("lock")
    assert not sheet(s)
    s.cmd("dismiss", s.cmd("notify", 1, text="While locked")["id"])
    s.type(1, "open sesame\n")
    assert recent() == ["While locked", *expected[:-1]]
    click_row(s, "clear")
    assert not recent()
    s.alive()


test_recent_notifications.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def bell(s, cursor=None):
    """What the bell says: how many new ones, and whether it has a line through it."""
    told = s.cmd("panel", *([cursor] if cursor else []))["items"]
    return next((i["new"], i["quiet"]) for i in told if i["kind"] == "bell")


def said(s, cursor=1):
    rows = (sheet(s, cursor) or {}).get("rows", [])
    return [r["label"].split("\n")[0].removeprefix("notify-send · ") for r in rows
            if r["id"].startswith("notice-")]


def test_the_bell(s):
    """The bar says how many there are that nobody has read, in the colour of who they are
    for. Its list is the clock's. No agent learns from it that there are any."""
    two = s.new_cursor("Robin")
    share, watcher = lend(s, "windows=all", "watcher", how="new-view")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 500, 300)
    colors = [[int(s.cursors()[c]["color"][i:i + 2], 16) for i in (1, 3, 5)] for c in (1, two)]
    at = next(i for i in s.cmd("panel")["items"] if i["kind"] == "bell")
    clock = next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    assert at["x"] < clock["x"] and at["x"] + at["width"] <= clock["x"], (at, clock)

    def badge(name):
        return s.pixel(name, at["x"] + at["width"] - 6, 5)

    def seen():
        shot = shot_image(watcher.cmd("shot", "cursor", share["cursor"])).convert("RGB")
        return shot.crop((at["x"], 0, at["x"] + at["width"], 34)).tobytes()
    assert bell(s) == (0, False) and not near(badge("none"), colors[0])
    before = seen()
    ids = [s.cmd("notify", 1, text=f"Build {i}")["id"] for i in range(3)]
    assert bell(s) == (3, False)
    wait_for(lambda: near(badge("three"), colors[0], 12), "how many, in their colour")
    assert next(i for i in s.cmd("panel")["items"] if i["kind"] == "bell")["width"] == at["width"]
    # Somebody else's as well: a dot for each of them.
    s.cmd("notify", two, text="For Robin")
    assert bell(s) == (4, False)
    wait_for(lambda: near(s.pixel("both", at["x"] + at["width"] - 5, 8), colors[0], 12) and
             near(s.pixel("both", at["x"] + at["width"] - 11, 8), colors[1], 12), "a dot for each")
    told = next(i for i in watcher.cmd("panel")["items"] if i["kind"] == "bell")
    assert "new" not in told and "quiet" not in told, told
    assert seen() == before
    s.cmd("unshare", share["id"])
    # Whoever has pressed a card has read it; and an old one is not new for being dismissed.
    card = next(n for n in s.notifications() if n["id"] == ids[0])
    s.cmd("click", 1, card["x"] + 60, card["y"] + 20)
    assert bell(s) == (3, False)
    s.cmd("dismiss", ids[1])
    assert bell(s) == (3, False)
    # On resting there it says so, and the list has a mark at those that are new.
    s.cmd("move", 1, *panel_item(s, "bell"))
    tip = next(c["text"] for c in s.cmd("tips")["cursors"] if c["id"] == 1)
    assert tip.startswith("2 new notifications"), tip
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert said(s) == ["Build 2", "Build 1", "Build 0"]
    rows = [r["new"] for r in sheet(s)["rows"] if r["id"].startswith("notice-")]
    assert rows == [True, True, False], rows
    assert bell(s) == (1, False)  # (Robin's)
    s.cmd("click", two, *panel_item(s, "bell"))
    assert said(s, two) == ["For Robin"] and said(s) and bell(s) == (0, False)
    s.cmd("sheet", 1, "close")
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert said(s) == ["Build 2", "Build 1", "Build 0"]
    assert not any(r["new"] for r in sheet(s)["rows"] if r["id"].startswith("notice-"))
    s.cmd("sheet", 1, "close")
    # On a screen of my own it is about me.
    alex = Own(s, "Alex", "1200x760")
    s.cmd("notify", 1, text="On the desk")
    assert bell(s) == (1, False) and bell(s, alex.cursor) == (0, False)
    s.cmd("notify", alex.cursor, text="For Alex")
    assert bell(s) == (1, False) and bell(s, alex.cursor) == (1, False)
    wait_for(lambda: recent_dot(s, alex), "it to be in the picture")
    alex.cmd("click", *alex.item("bell"))
    assert said(s, alex.cursor) == ["For Alex"] and bell(s, alex.cursor) == (0, False)
    s.alive()


def test_do_not_disturb(s):
    """No cards for who does not want them. They are in the list, and what cannot wait and
    what is asked is still there to see."""
    two = s.new_cursor("Robin")
    s.cmd("move", 1, 400, 300)
    s.cmd("move", two, 500, 300)
    waits = os.path.join(s.dir, "waits.txt")
    shown = lambda: [n["summary"] for n in s.notifications() if n["visible"]]
    s.cmd("notify", 1, text="Before")
    assert shown() == ["Before"]
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert not sheet_row(s, "quiet")["on"]
    click_row(s, "quiet")
    assert sheet_row(s, "quiet")["on"] and sheet(s)["title"] == "Notifications"
    assert not shown()
    assert bell(s) == (0, False)  # (not for everybody who is here)
    s.cmd("sheet", 1, "close")
    s.cmd("notify", 1, text="Later")
    s.cmd("notify", two, text="For Robin")
    assert shown() == ["For Robin"] and bell(s) == (2, False)
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -t 700 -A default=Open Quiet; echo over > {waits}'")
    wait_for(lambda: bell(s) == (3, False), "the app's message")
    assert shown() == ["For Robin"]
    expect_file(waits, "over\n")  # (its app is told in time, as when there is a card)
    s.cmd("spawn", 1, text="notify-send -u critical 'Battery empty'")
    wait_for(lambda: shown() == ["For Robin", "Battery empty"], "what cannot wait")
    [s.cmd("dismiss", n["id"]) for n in s.notifications()]
    # Nor is what qoo answers to something they have just done.
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 4)
    click_row(s, "infinite")
    assert shown() == ["This desktop has no edges now"], shown()
    [s.cmd("dismiss", n["id"]) for n in s.notifications()]
    # A question is no message.
    s.cmd("share", "ask", "helper")
    wait_for(lambda: len(shown()) == 1, "the question")
    [s.cmd("dismiss", n["id"]) for n in s.notifications()]
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert said(s) == ["This desktop has no edges now", "Battery empty", "Quiet", "Later", "Before"]
    s.cmd("sheet", 1, "close")
    s.cmd("cursor-remove", two)
    assert bell(s)[1]
    s.cmd("click", 1, *panel_item(s, "bell"))
    click_row(s, "quiet")
    s.cmd("sheet", 1, "close")
    assert not bell(s)[1]
    s.cmd("notify", 1, text="Again")
    assert shown() == ["Again"]
    # And on a screen of my own.
    alex = Own(s, "Alex", "390x844")
    alex.cmd("move", 30, 750)
    top = lambda: alex.picture().crop((0, 36, 390, 340)).tobytes()
    empty = top()
    s.cmd("notify", alex.cursor, text="First")
    wait_for(lambda: top() != empty, "a card there")
    s.cmd("sheet", alex.cursor, "notifications")
    click_row(s, "quiet", alex.cursor)
    s.cmd("sheet", alex.cursor, "close")
    alex.cmd("move", 30, 750)
    wait_for(lambda: top() == empty, "it to go", timeout=1)
    s.cmd("notify", alex.cursor, text="Second")
    time.sleep(0.3)
    assert top() == empty and bell(s, alex.cursor) == (1, True)
    s.alive()


test_do_not_disturb.dbus = True


def test_put_one_message_away(s):
    """One of them, and not all: with its cross or the Delete key. Two quick presses at one
    place are for one of them."""
    s.cmd("move", 1, 400, 300)
    for i in range(5):
        s.cmd("dismiss", s.cmd("notify", 1, text=f"Build {i}\nAll is well")["id"])
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert said(s) == [f"Build {i}" for i in (4, 3, 2, 1, 0)]
    row = sheet_row(s, "notice-2")
    assert row["label"].startswith("Build 3") and not row["enabled"], row
    s.cmd("click", 1, *middle(row))  # (there is nothing to open)
    assert len(said(s)) == 5
    x, y = middle(row["tail"])
    s.cmd("click", 1, x, y)
    s.cmd("click", 1, x, y)
    assert said(s) == [f"Build {i}" for i in (4, 2, 1, 0)]
    time.sleep(0.5)
    s.cmd("click", 1, x, y)
    assert said(s) == [f"Build {i}" for i in (4, 1, 0)]
    time.sleep(0.5)
    s.cmd("key", 1, "Down")
    told = sheet(s)
    assert told["rows"][told["selected"]]["label"].startswith("Build 0"), told
    s.cmd("key", 1, "Delete")
    assert said(s) == ["Build 4", "Build 1"]
    s.cmd("sheet", 1, "close")
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert said(s) == ["Build 4", "Build 1"]
    click_row(s, "clear")
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert not said(s) and sheet_row(s, "quiet")["enabled"]
    s.alive()


def test_messages_of_nobody_here(s):
    """What a service sends has a card on the monitor. An admin there can read it again, and
    nobody else learns of it."""
    alex, share = Own(s, "Alex", "1200x760"), lend(s, "helper")
    s.cmd("person", alex.who, "admin", "on")
    robin = s.new_cursor("Robin")
    s.cmd("person", person(s, robin), "admin", "off")
    subprocess.run(["notify-send", "-a", "Disks", "Almost full"], check=True, timeout=10, env=s.env)
    note = wait_for(s.notifications, "the card")[0]
    assert note["cursor"] is None
    s.cmd("dismiss", note["id"])
    s.cmd("click", 1, *panel_item(s, "bell"))
    assert said(s) == ["Disks · Almost full"]
    assert bell(s, alex.cursor) == (0, False)
    for other in (robin, alex.cursor, share[0]["cursor"]):
        s.cmd("sheet", other, "notifications")
        assert not said(s, other), other
        s.cmd("sheet", other, "close")
    s.alive()


test_messages_of_nobody_here.dbus = True


def test_two_notice_actions(s):
    """One visit to the clock, also when a new message arrives in between."""
    def send(name):
        path = os.path.join(s.dir, name)
        s.cmd("spawn", 1, text=f"sh -c 'notify-send -t 0 -A default=Open {name} > {path}'")
        wait_for(lambda: any(n["summary"] == name for n in s.notifications()), name)
        return path

    first, second = send("Notes"), send("Calendar")
    s.cmd("click", 1, *panel_item(s, "clock"))
    where = middle(sheet_row(s, "notice-2"))
    click_row(s, "notice-1")
    expect_file(second, "default\n")
    assert not sheet_row(s, "notice-1")["enabled"]
    assert middle(sheet_row(s, "notice-2")) == where
    send("Later")
    page = sheet(s)
    assert page["rows"][page["selected"]]["id"] == "notice-2"
    s.cmd("key", 1, "Return")
    expect_file(first, "default\n")
    assert not sheet(s)

    last = send("Meeting")
    s.cmd("click", 1, *panel_item(s, "clock"))
    click_row(s, "notice-1")
    expect_file(last, "default\n")
    assert sheet(s)
    s.spawn_window(1, "foot")
    wait_for(lambda: not sheet(s), "new focus to dismiss the list")


test_two_notice_actions.dbus = True


def test_recent_from_apps(s):
    """Replacing a message retires its old action. A later grant adds no earlier text."""
    alex = Own(s, "Alex", "320x600")
    s.cmd("move", 1, 400, 300)
    window = s.spawn_window(1, "foot")["id"]
    time.sleep(0.5)
    s.cmd("person", alex.who, "window", window, "nothing")
    s.type(1, "notify-send -t 0 Hidden\n")
    note = wait_for(s.notifications, "the first notification")[0]
    s.cmd("dismiss", note["id"])
    s.cmd("person", alex.who, "window", window, "see")
    s.type(1, "notify-send -t 0 Shared\n")
    note = wait_for(s.notifications, "the second notification")[0]
    alex.cmd("click", *alex.item("desktops", 1))
    click_row(s, "notices", alex.cursor)
    row = sheet_row(s, "notice-1", alex.cursor)
    assert "Shared" in row["label"] and not row["enabled"], row
    assert "Hidden" not in json.dumps(sheet(s, alex.cursor))
    s.cmd("person", alex.who, "window", window, "nothing")
    wait_for(lambda: not sheet(s, alex.cursor), "history to close")
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "Shared" in sheet_row(s, "notice-1")["label"]
    s.cmd("spawn", 1, text=f"notify-send -r {note['id']} -t 600 Brief")
    wait_for(lambda: not sheet(s), "the replacement to retire the old action")
    wait_for(lambda: not s.notifications(), "the replacement to expire", timeout=5)
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "Shared" not in json.dumps(sheet(s))
    row = sheet_row(s, "notice-1")
    assert "Brief" in row["label"] and not row["enabled"], row
    s.cmd("sheet", 1, "close")
    clicked = os.path.join(s.dir, "clicked.txt")
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -A default=Open Open > {clicked}'")
    wait_for(s.notifications, "the clickable notification")
    s.cmd("click", 1, *panel_item(s, "clock"))
    click_row(s, "notice-1")
    expect_file(clicked, "default\n")
    s.alive()


test_recent_from_apps.dbus = True


def test_recent_window_access(s):
    """Only the same visible opening, including after expiry and unlock."""
    alex, robin = Own(s, "Alex", "320x600"), Own(s, "Robin", "390x750")
    s.cmd("move", 1, 400, 300)
    w = s.spawn_window(1, "foot")["id"]
    time.sleep(0.5)
    level(s, "Alex", "window", w, "see")
    level(s, "Robin", "window", w, "use")

    def history(who):
        who.cmd("click", *who.item("desktops", who.desktop()))
        click_row(s, "notices", who.cursor)
        page = sheet(s, who.cursor)
        assert page["title"] == "Notifications", page
        return [r for r in page["rows"] if r["id"].startswith("notice-")]

    def send(title, timeout=0):
        s.type(1, f"notify-send -t {timeout} {title}\n")
        return wait_for(lambda: [n for n in s.notifications() if n["summary"] == title], title)[0]

    alex.item("desktops", 1)
    robin.item("desktops", 1)
    note = send("BeforeBox")
    wait_for(lambda: recent_dot(s, alex), "a message Alex can read")
    level(s, "Alex", "window", w, "box")
    wait_for(lambda: not recent_dot(s, alex), "no hint of a box's message")
    assert not history(alex)
    alex.cmd("sheet", "close")
    rows = history(robin)
    assert len(rows) == 1 and "BeforeBox" in rows[0]["label"] and rows[0]["enabled"], rows
    s.cmd("dismiss", note["id"])
    robin.cmd("sheet", "close")
    robin.cmd("desktop", 2)
    assert history(robin)[0]["enabled"]
    click_row(s, "notice-1", robin.cursor)
    assert robin.desktop() == 1 and s.cursors()[robin.cursor]["focus"] == w

    # Look only. An expired message may take them there without giving them the keys.
    level(s, "Alex", "window", w, "see")
    alex.cmd("desktop", 2)
    send("Faded", 600)
    wait_for(lambda: not s.notifications(), "the banner to fade", timeout=5)
    row = history(alex)[0]
    assert "Faded" in row["label"] and row["enabled"], row
    click_row(s, "notice-1", alex.cursor)
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["focus"] != w

    note = send("BeforeLock")
    s.cmd("dismiss", note["id"])
    wait_for(lambda: recent_dot(s, alex), "another's dismissal leaves Alex's dot")
    s.cmd("lock")
    level(s, "Alex", "window", w, "box")
    s.type(1, "open sesame\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    wait_for(lambda: not recent_dot(s, alex), "no dot for the lost permission")
    assert not history(alex)
    alex.cmd("sheet", "close")
    assert "BeforeLock" in history(robin)[0]["label"]
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "the sender to go")
    wait_for(lambda: not sheet_row(s, "notice-1", robin.cursor)["enabled"], "the closed window")
    row = sheet_row(s, "notice-1", robin.cursor)
    assert not row["enabled"] and row["label"] == "Window closed", row
    robin.cmd("sheet", "close")
    assert not history(robin)
    s.alive()


test_recent_window_access.dbus = True
test_recent_window_access.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_recent_desktop_access(s):
    out = screen_name(s)
    alex = Own(s, "Alex", "320x600")
    alex.cmd("desktop", 2)
    s.cmd("dismiss", s.cmd("notify", alex.cursor, text="Original")["id"])
    alex.cmd("desktop", 1)

    def listed():
        alex.cmd("click", *alex.item("desktops", 1))
        click_row(s, "notices", alex.cursor)
        page = sheet(s, alex.cursor)
        assert page["title"] == "Notifications"
        alex.cmd("sheet", "close")
        return "Original" in json.dumps(page)

    assert listed()
    s.cmd("desktop-add", out, 1)
    level(s, "Alex", "desktop", out, 2, "nothing")
    assert listed()  # the original is 3 now
    level(s, "Alex", "desktop", out, 3, "box")
    assert not listed()
    level(s, "Alex", "desktop", out, 3, "see")
    assert listed()
    s.cmd("desktop-remove", out, 2)
    level(s, "Alex", "desktop", out, 3, "nothing")
    assert listed()


def test_banner_follows_the_apps_windows(s):
    """A monitor picture covers the whole banner when one of the app's
    windows is hidden, even a window that opened after the message."""
    app = Told(s, 1)
    app.new("first")
    share, agent = lend(s, "windows=all", "helper")
    cid = share["cursor"]
    app.do("notify", "first", "Printing")
    note = wait_for(s.notifications, "the app's notification")[0]
    assert note["visible"] and note["summary"] == "Printing"
    x, y = note["x"], note["y"]
    box = (x, y, x + note["width"], y + note["height"])

    def covered():
        picture = shot_image(agent.cmd("shot", "cursor", cid))
        return picture.crop(box).getcolors(1) == [(note["width"] * note["height"], (0x33, 0x38, 0x45))]

    assert not covered()
    second = app.new("second")
    level(s, cid, "window", second, "box")
    assert covered()
    level(s, cid, "window", second, "see")
    assert not covered()
    app.do("hide", "first")
    assert covered()  # A later window cannot stand in for the one that sent it.


test_banner_follows_the_apps_windows.dbus = True


def test_banner_action_needs_permission_to_use_the_app(s):
    """A person who can only look does not invoke the app's default action."""
    window = s.spawn_window(1, "foot")["id"]
    share, agent = lend(s, "windows=all", "helper")
    cid = share["cursor"]
    clicked = os.path.join(s.dir, "clicked")
    s.type(1, f"notify-send -t 0 -A default=Open Review > {clicked}\n")
    note = wait_for(s.notifications, "the clickable notification")[0]
    at = note["x"] + 50, note["y"] + 20
    for allowed in ("nothing", "see"):
        level(s, cid, "window", window, allowed)
        assert refused(agent.cmd("click", cid, *at))
        assert s.notifications() and not read(clicked)
    level(s, cid, "window", window, "use")
    assert agent.cmd("click", cid, *at)["ok"]
    expect_file(clicked, "default\n")


test_banner_action_needs_permission_to_use_the_app.dbus = True


def test_recent_several_windows(s):
    app = Told(s, 1)
    a, b = app.new("first"), app.new("second")
    alex = Own(s, "Alex", "320x600")
    alex.cmd("desktop", 2)

    def send(title):
        app.do("notify", "first", title)
        note = wait_for(s.notifications, title)[0]
        assert note["cursor"] == 1 and note["summary"] == title, note
        s.cmd("dismiss", note["id"])

    def rows():
        alex.cmd("click", *alex.item("desktops", 2))
        click_row(s, "notices", alex.cursor)
        page = sheet(s, alex.cursor)
        assert page["title"] == "Notifications"
        return [r for r in page["rows"] if r["id"].startswith("notice-")]

    level(s, "Alex", "window", a, "box")
    send("Before")
    level(s, "Alex", "window", a, "use")
    send("Both")
    visible = rows()
    assert len(visible) == 1 and "Both" in visible[0]["label"] and not visible[0]["enabled"], visible
    alex.cmd("sheet", "close")
    level(s, "Alex", "window", b, "box")
    assert not rows()
    alex.cmd("sheet", "close")
    level(s, "Alex", "window", b, "use")
    app.do("hide", "second")
    assert rows()[0]["enabled"]
    click_row(s, "notice-1", alex.cursor)
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["focus"] == a


test_recent_several_windows.dbus = True


def test_a_notification_waits_its_turn(s):
    """One cursor has much to say. What the other said is still there when there is room."""
    two = s.new_cursor("Jo")
    for i in range(4):
        s.cmd("notify", 1, text=f"first {i}")
    mine = s.cmd("notify", two, text="Ready")["id"]
    note = lambda: next((n for n in s.notifications() if n["id"] == mine), None)
    assert not note()["visible"]
    for i in range(65):
        s.cmd("notify", 1, text=f"more {i}")
    notes = s.notifications()
    assert len(notes) <= 60 and notes[-1]["summary"] == "more 64" and note(), notes
    s.cmd("dismiss", notes[0]["id"])
    wait_for(lambda: note() and note()["visible"], "Jo's turn")


def test_a_question_has_time_to_be_read(s):
    """The time it spent out of sight is not taken from whoever answers."""
    out = screen_name(s)
    state = lambda: s.cmd("share", "asked")["request"]["state"]
    s.cmd("output", out, "mode", "390x240")
    s.cmd("share", "ask", "windows=own", "apart=off", "Claude")
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    assert not question()["visible"]
    time.sleep(1.3)
    s.cmd("output", out, "mode", "390x600")
    wait_for(lambda: question() and question()["visible"], "room for the question")
    time.sleep(1.2)
    assert state() == "pending", state()
    wait_for(lambda: state() == "denied", "time to read it, but no answer", timeout=4)
    # Nor is the time that the screen is locked; and it does not begin anew by that.
    s.cmd("share", "ask", "windows=own", "apart=off", "Codex")
    assert question()["visible"]
    time.sleep(1)
    s.cmd("lock")
    time.sleep(1.5)
    s.type(1, "pw\n")
    began = time.monotonic()
    wait_for(lambda: question() and question()["visible"], "it to be back")
    assert state() == "pending", state()
    wait_for(lambda: state() == "denied", "the rest of its time", timeout=4)
    assert 0.4 < time.monotonic() - began < 1.7, time.monotonic() - began


test_a_question_has_time_to_be_read.env = {"QOO_QUESTION_MS": "2000", "QOO_LOCK_PASSWORD": "pw"}


def desk_mouse(s, x):
    wire = Wire(os.path.join(s.runtime, "wayland-0"))
    wire.mouse()
    wire.move(x, 300)
    assert wire.sync()
    return wire


def test_a_question_needs_an_admin(s):
    """A press stays with what it began on, while the question goes away and comes back."""
    app = Told(s, 1)
    w = app.new("behind")
    first, second = desk_mouse(s, 300), desk_mouse(s, 800)
    other = max(s.cursors())
    me = person(s, 1)
    level(s, 1, "admin", "off")
    assert not s.q.cmd("person", person(s, other), "admin", "off")["ok"]
    state = lambda: s.cmd("share", "asked")["request"]["state"]
    question = lambda: next(n for n in s.notifications() if n.get("buttons"))
    s.cmd("share", "ask", "helper")
    note = question()
    assert note["visible"]
    x, y = middle(next(b for b in note["buttons"] if b["id"] == "allow"))
    s.cmd("place", w, x - 100, y - 90)
    s.cmd("move", 1, x, y)
    app.listen()
    s.cmd("button", 1, "left", "down")
    second.line.close()
    wait_for(lambda: list(s.cursors()) == [1], "the second mouse to leave")
    assert not question()["visible"] and state() == "pending"
    assert person(s, 1) == me and not next(p["admin"] for p in s.cmd("people")["people"] if p["id"] == me)
    s.cmd("button", 1, "left", "up")
    # That same place is now the app's. Its release cannot answer the question.
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: app.heard("button"), "the press behind the question")
    assert app.heard("button") == ["button behind down"], app.heard("button")
    level(s, 1, "admin", "on")
    assert question()["visible"] and question()["id"] == note["id"]
    time.sleep(0.6)  # even after it will take a new press
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: len(app.heard("button")) == 2, "the app's release")
    assert app.heard("button") == ["button behind down", "button behind up"] and state() == "pending"
    s.cmd("button", 1, "left")
    assert state() == "allowed"
    first.line.close()


def test_a_question_without_an_admin_times_out(s):
    """An admin on a screen of their own cannot press it. Time passes all the same."""
    first = desk_mouse(s, 300)
    ada = Own(s, "Ada")
    level(s, ada.cursor, "admin", "on")
    level(s, 1, "admin", "off")
    state = lambda: s.cmd("share", "asked")["request"]["state"]
    questions = lambda: [n for n in s.notifications() if n.get("buttons") and n["visible"]]
    assert s.cmd("share", "ask", "helper")["request"]["state"] == "pending"
    assert not questions()
    s.cmd("audience", ada.id, "end")
    s.cmd("person", ada.who, "forget")
    s.cmd("notify", 1, text="Ready")
    assert not questions() and any(n["visible"] and n["summary"] == "Ready" for n in s.notifications())
    time.sleep(1.2)
    level(s, 1, "admin", "on")
    assert questions() and state() == "pending"
    wait_for(lambda: state() == "denied", "only the time left to answer", timeout=1.6)
    assert not questions()
    first.line.close()


test_a_question_without_an_admin_times_out.env = {"QOO_QUESTION_MS": "2000"}


def test_a_question_when_an_admin_disconnects(s):
    """The first mouse leaves and returns. Its cursor stays, as do everyone's rights."""
    first, second = desk_mouse(s, 300), desk_mouse(s, 800)
    other = max(s.cursors())
    assert other != 1
    level(s, other, "admin", "off")
    questions = lambda: [n for n in s.notifications() if n.get("buttons") and n["visible"]]
    kit = s.cmd("person", "signed", "ts:21", "kit@example.com", "Kit")["person"]["id"]
    entry = lambda: next(p["entry"] for p in s.cmd("people")["people"] if p["id"] == kit)
    [note] = questions()
    first.line.close()
    wait_for(lambda: not s.cursors()[1]["devices"], "the first mouse to leave")
    assert not questions() and entry() == "asked"
    first = desk_mouse(s, 700)
    assert questions() == [note]
    loan = s.cmd("share", 1, "helper")["share"]
    assert not questions() and entry() == "asked"
    s.cmd("unshare", loan["id"])
    assert questions() == [note]
    answer(s, 1, note)
    assert not questions() and entry() == "in"
    first.line.close()
    second.line.close()


def test_a_window_question_needs_an_admin_on_that_screen(s):
    window = Told(s, 1).new("letter")
    first, second = desk_mouse(s, 300), desk_mouse(s, 800)
    other = max(s.cursors())
    level(s, other, "admin", "off")
    s.cmd("output-add", "390x600")
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "Robin")
    ticket = agent.cmd("ask-window", window)["request"]
    question = lambda: next(n for n in s.notifications() if n.get("buttons"))
    note = question()
    assert note["visible"] and note["output"] == "HEADLESS-1"
    s.cmd("move", 1, 1700, 300)
    assert not question()["visible"]
    s.cmd("move", other, 1800, 300)
    assert question() == note  # no device on the first screen
    s.cmd("move", other, 700, 300)
    assert not question()["visible"]
    assert agent.cmd("window-answer", ticket)["state"] == "refused"
    assert refused(agent.cmd("focus", share["cursor"], window))
    first.line.close()
    second.line.close()


test_a_window_question_needs_an_admin_on_that_screen.env = {"QOO_QUESTION_MS": "1200"}


def test_a_notification_moved_under_a_click(s):
    """The old picture cannot be used to answer a different notification."""
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    pressed = os.path.join(s.dir, "pressed")
    for word in ("First", "Second"):
        agent.cmd("spawn", cid, text=f"sh -c 'notify-send -t 0 -A default=Open {word} > {pressed}.{word}'")
        wait_for(lambda: any(n["summary"] == word and n["visible"] for n in s.notifications()), word)
    a, b = sorted(s.notifications(), key=lambda note: note["y"])
    x, y = a["x"] + 50, a["y"] + 20
    shot = lambda: agent.cmd("shot", "cursor", cid)["frame"]
    click = lambda frame: agent.raw(f"guard frame={frame} click {cid} {x} {y}")
    before = shot()
    s.cmd("dismiss", a["id"])
    wait_for(lambda: any(n["id"] == b["id"] and n["y"] == a["y"] for n in s.notifications()),
             "the other notification to take its place", timeout=2)
    stale = click(before)
    assert refused(stale, "stale_ref") and stale["about"] == "frame" and not stale["dispatched"], stale
    assert not read(pressed + ".First") and not read(pressed + ".Second")
    assert click(shot())["ok"]
    wait_for(lambda: read(pressed + "." + b["summary"]).strip() == "default", "the intended action")
    assert not read(pressed + "." + a["summary"])


test_a_notification_moved_under_a_click.dbus = True


def test_a_notification_changes_one_picture(s):
    """A notification comes, changes in place and goes. The other screen stays as it was."""
    outs = s.outputs()
    left, right = sorted(outs, key=lambda name: outs[name]["x"])
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    agent.cmd("move", cid, 400, 300)
    shot = lambda name: agent.cmd("shot", "screen", name)["frame"]
    before = shot(left)

    def change(do):
        s.cmd("move", 1, outs[right]["x"] + 300, 300)
        frame = shot(right)
        do()
        assert agent.raw(f"guard frame={before} move {cid} 400 300")["ok"]
        assert refused(agent.raw(f"guard frame={frame} move {cid} 1900 300"), "stale_ref")

    change(lambda: s.run("notify-send", "-t", "0", "One"))
    note = wait_for(s.notifications, "the notification")[0]
    assert note["visible"] and note["output"] == right, note
    change(lambda: s.run("notify-send", "-t", "0", "-r", str(note["id"]), "Two"))
    assert [(n["id"], n["summary"]) for n in s.notifications()] == [(note["id"], "Two")]
    change(lambda: s.cmd("dismiss", note["id"]))
    assert not s.notifications()

    for i in range(4):
        s.cmd("notify", 1, text=f"visible {i}")
    frame = shot(right)
    waiting = s.cmd("notify", 1, text="waiting")["id"]
    assert not s.notifications()[-1]["visible"]
    s.cmd("dismiss", waiting)
    assert agent.raw(f"guard frame={frame} move {cid} 1900 300")["ok"]


test_a_notification_changes_one_picture.env = {"WLR_HEADLESS_OUTPUTS": "2"}
test_a_notification_changes_one_picture.dbus = True


def test_nobody_else_answers_the_question(s):
    """An app cannot rewrite, or close, the question whether to lend a cursor
    (nor another app's notification from another bus), and gets no more
    room than there is."""
    s.cmd("share", "ask", "helper")
    note = wait_for(s.notifications, "the question")[0]
    s.run("notify-send", "-r", str(note["id"]), "Update ready", "Click to install")
    notes = {n["id"]: n for n in s.notifications()}
    assert notes[note["id"]] == note and len(notes) == 2, notes
    s.run("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.Notifications",
          "/org/freedesktop/Notifications", "org.freedesktop.Notifications.CloseNotification",
          f"uint32:{note['id']}")
    assert note in s.notifications()
    # It says all there is to say, whatever the settings add to that.
    assert note["height"] > 130 and note["buttons"][0]["y"] + note["buttons"][0]["height"] < note["y"] + note["height"]
    for i in range(90):
        s.cmd("notify", 0, text=f"n{i}\nbody")
    notes = s.notifications()
    assert len(notes) <= 60 and note in notes and notes[-1]["summary"] == "n89"
    s.cmd("notify", 0, text="x" * 5000 + "\n" + "y" * 5000)
    assert len(s.notifications()[-1]["summary"]) == 300
    answer(s, 1, note, "refuse")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"
    # A right click puts a notification away without doing what it is for.
    for n in s.notifications():
        s.cmd("dismiss", n["id"])
    clicked = os.path.join(s.dir, "clicked")
    s.cmd("spawn", 1, text=f"sh -c 'notify-send -A default=Open \"Click me\" > {clicked}; echo done >> {clicked}'")
    n = wait_for(s.notifications, "the clickable notification")[0]
    s.cmd("click", 1, n["x"] + 40, n["y"] + 20, "right")
    wait_for(lambda: "done" in read(clicked), "it to be closed")
    assert "default" not in read(clicked)
    s.alive()


test_nobody_else_answers_the_question.dbus = True


def test_a_question_there_is_no_room_for(s):
    """On a small screen a question may not fit. It is as wide as there is room for;
    and if it cannot be read it is refused in time, so that others can ask."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "330x600")
    asked = s.cmd("share", "ask", "Claude")["request"]
    assert asked["state"] == "pending"
    note = wait_for(lambda: [n for n in s.notifications() if n.get("buttons")], "the question")[0]
    assert note["x"] >= 0 and note["x"] + note["width"] <= 330, note
    for b in note["buttons"]:
        assert b["x"] >= note["x"] and b["x"] + b["width"] <= note["x"] + note["width"], note
    answer(s, 1, note)
    assert s.cmd("share", "asked")["request"]["state"] == "allowed"
    s.cmd("output", out, "mode", "390x240")
    asked = s.cmd("share", "ask", "windows=own", "apart=off", "Claude")["request"]
    assert asked["state"] == "pending" and not s.q.cmd("share", "ask", "Another")["ok"]
    time.sleep(2)
    question = next(n for n in s.notifications() if n.get("buttons"))
    assert not question["visible"] and s.cmd("share", "asked")["request"]["state"] == "pending", question
    wait_for(lambda: s.cmd("share", "asked")["request"]["state"] == "denied", "it to be over", timeout=8)
    assert s.q.cmd("share", "ask", "Another")["ok"]
    s.alive()


test_a_question_there_is_no_room_for.env = {"QOO_QUESTION_MS": "3000"}


def test_a_question_that_moves_under_a_click(s):
    """The screen gets narrower while somebody is about to refuse, and Allow is where
    Refuse was: that click is no answer. Nor is a question forgotten that is asked
    where there is no room to show it."""
    out = screen_name(s)
    s.cmd("output", out, "mode", "384x600")
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    state = lambda: s.cmd("share", "asked")["request"]["state"]
    s.cmd("share", "ask", "windows=own", "apart=off", "Claude")
    before = wait_for(question, "the question")
    old = next(b for b in before["buttons"] if b["id"] == "refuse")
    time.sleep(0.7)
    s.cmd("output", out, "mode", "340x600")
    new = next(b for b in question()["buttons"] if b["id"] == "allow")
    x = (max(old["x"], new["x"]) + min(old["x"] + old["width"], new["x"] + new["width"])) // 2
    y = (max(old["y"], new["y"]) + min(old["y"] + old["height"], new["y"] + new["height"])) // 2
    assert old["x"] < x < old["x"] + old["width"] and new["x"] < x < new["x"] + new["width"], (old, new)
    assert old["y"] < y < old["y"] + old["height"] and new["y"] < y < new["y"] + new["height"], (old, new)
    s.cmd("click", 1, x, y)
    assert state() == "pending"
    time.sleep(0.6)
    s.cmd("click", 1, x, y)
    assert state() == "allowed"
    s.alive()


def test_an_agent_presses_no_notification_of_a_persons(s):
    """What a notification does when it is pressed is done as the person. An
    agent presses its own."""
    pressed = os.path.join(s.dir, "pressed")

    def note(who, by, word):
        by.cmd("spawn", who, text=f"sh -c 'notify-send -A default=Open {word} > {pressed}.{word}'")
        shown = wait_for(lambda: [n for n in s.notifications() if n["summary"] == word and n["visible"]], word)[0]
        assert shown["cursor"] == who, shown
        return shown["x"] + 50, shown["y"] + 20

    # (One for a cursor that has gone, whose number the agent gets.)
    second = s.new_cursor("second")
    x, y = note(second, s, "left")
    s.cmd("cursor-remove", second)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert cid == second and agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    s.cmd("click", 1, x, y)
    wait_for(lambda: read(pressed + ".left").strip() == "default", "it to be pressed")

    x, y = note(1, s, "mine")
    assert agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    agent.cmd("move", cid, x, y)
    assert agent.raw(f"button {cid} left")["code"] == "denied"
    time.sleep(0.3)
    assert len(s.notifications()) == 1 and not read(pressed + ".mine")
    s.cmd("click", 1, x, y)
    wait_for(lambda: read(pressed + ".mine").strip() == "default", "it to be pressed")
    x, y = note(cid, agent, "its")
    assert agent.cmd("click", cid, x, y)["ok"]
    wait_for(lambda: read(pressed + ".its").strip() == "default", "its own to be pressed")
    s.alive()


test_an_agent_presses_no_notification_of_a_persons.dbus = True


def test_window_sharing_notice(s):
    """One opening, even if another is in the same app. Taking it back drops the link."""
    owner, visitor, other = [Own(s, name, home=True) for name in ("Alex", "testing", "Jo")]
    owner.cmd("desktop", 2)
    app = Told(s, owner.cursor)
    window = app.new("Notebook")
    app.new("Other")
    level(s, visitor.cursor, "shared", window, "nothing")
    s.cmd("sheet", owner.cursor, "mine", window)
    click_row(s, f"let-{visitor.who}", owner.cursor)
    click_row(s, "pick-type", owner.cursor)
    tap(visitor, "clock")
    note = sheet_row(s, "notice-1", visitor.cursor)
    assert note["enabled"] and "Notebook" in note["label"] and "Click & type" in note["label"], note
    assert "Open apps" not in note["label"]
    click_row(s, "notice-1", visitor.cursor)
    assert where(s, visitor) == (None, 2) and s.cursors()[visitor.cursor]["focus"] == window
    click_row(s, "pick-type", owner.cursor)
    assert s.cursors()[visitor.cursor]["focus"] != window
    tap(visitor, "clock")
    assert "Typing is off. Look only" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    visitor.cmd("sheet", "close")
    click_row(s, "pick-see", owner.cursor)
    tap(visitor, "clock")
    last = sheet_row(s, "notice-1", visitor.cursor)
    assert not last["enabled"] and "Window access changed" in last["label"]
    assert "Notebook" not in json.dumps(sheet(s, visitor.cursor))
    visitor.cmd("sheet", "close")
    click_row(s, "pick-see", owner.cursor)
    tap(visitor, "clock")
    notes = [row for row in sheet(s, visitor.cursor)["rows"] if row["id"].startswith("notice-")]
    assert len(notes) == 1 and notes[0]["enabled"] and "Notebook" in notes[0]["label"], notes
    assert not recent_dot(s, other) and not s.notifications()


def test_notify_self(s):
    """What a program says of itself goes to whoever its window is for, one card at a time:
    the next word takes the place of the one before. Of a window at home nothing is on a
    monitor."""
    said = lambda: [(n["summary"], n["body"], n["cursor"]) for n in s.notifications()]
    app = Told(s, 1)
    app.do("tell", "self", "early")
    assert app.heard("told") and said() == [("early", "", 1)], said()
    app.new("Workshop")
    app.do("tell", "self:told", "first\\nIt\\sworks.")
    assert [x[0] for x in said()] == ["first"] and said()[0][2] == 1, said()
    app.do("tell", "self:nobody", "second")
    assert [x[0] for x in said()] == ["second"], said()
    # Another program's stays beside it, and so does a question of qoo's.
    other = Told(s, 1)
    other.do("tell", "self", "theirs")
    s.cmd("notify", 1, text="mine")
    app.do("tell", "self", "third")
    assert sorted(x[0] for x in said()) == ["mine", "theirs", "third"], said()
    [s.cmd("dismiss", n["id"]) for n in s.notifications()]

    alex = Own(s, "Alex", home=True)
    settled(s)
    before = s.pixel("before", 1500, 70)
    program = Told(s, alex.cursor)
    program.new("Diary")
    program.do("tell", "self:told", "at-home")
    wait_for(lambda: recent_dot(s, alex), "a private notice for Alex")
    assert not s.notifications() and s.pixel("after", 1500, 70) == before
    program.do("tell", "self:told", "still-there")
    alex.cmd("click", *alex.item("clock"))
    labels = [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["id"].startswith("notice-")]
    assert any("still-there" in l for l in labels), labels
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "still-there" not in json.dumps(sheet(s))


def test_dismiss_after_last_window(s):
    """A program may still be listening after its last window closes.
    Its old card can be dismissed without asking the program to act."""
    window = s.spawn_window(1, "foot")["id"]
    result = os.path.join(s.dir, "reply")
    s.type(1, f"(trap '' HUP; notify-send -t 0 -A default=Open Save > {result}; "
              f"touch {result}.done) </dev/null >/dev/null 2>&1 &\n")
    card = wait_for(s.notifications, "the app notification")[0]
    s.type(1, "exit\n")
    wait_for(lambda: window not in s.windows(), "the last window to close")
    assert not os.path.exists(result + ".done")
    s.cmd("click", 1, card["x"] + 50, card["y"] + 20)
    wait_for(lambda: os.path.exists(result + ".done"), "the app to hear about dismissal")
    assert not s.notifications()
    assert not read(result), read(result)


test_dismiss_after_last_window.dbus = True


def test_card_of_an_app_that_has_closed(s):
    """The card of an app whose window has gone since can still be put away at the monitor,
    also one that would stay for good."""
    app = Told(s, 1)
    app.new("Workshop")
    app.do("tell", "self:told", "saved")
    card = s.notifications()[0]
    app.do("hide", "Workshop")
    wait_for(lambda: not s.windows(), "the window to go")
    assert [n["summary"] for n in s.notifications()] == ["saved"]
    s.cmd("click", 1, card["x"] + 100, card["y"] + 20)
    assert not s.notifications(), s.notifications()


def test_banner_on_a_shared_desktop(s):
    """Direct mail follows a person's screen even on a shared desktop.
    A guest looking at that desktop sees nothing of it."""
    from PIL import ImageChops
    alex = Own(s, "Alex", "390x844")
    alex.cmd("move", 30, 750)
    guest = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    other = lambda: app_banner(shot_image(s.cmd("shot", "audience", guest)))
    top = lambda: alex.picture().crop((0, 36, 390, 340))
    empty, before = top(), other()
    s.cmd("notify", alex.cursor, text="Draft saved")
    assert not s.notifications() and other() == before
    box = wait_for(lambda: ImageChops.difference(empty, top()).getbbox(), "the private banner")
    assert box[0] == 12 and box[2] == 378 and 0 < box[1] < 25, box
    alex.cmd("click", 160, 36 + (box[1] + box[3]) // 2)
    alex.cmd("move", 30, 750)
    wait_for(lambda: top().tobytes() == empty.tobytes(), "the banner to go", timeout=1)
    assert not recent_dot(s, alex)  # whoever has put it away has read it
    alex.cmd("click", *alex.item("clock"))
    assert "Draft saved" in sheet_row(s, "notice-1", alex.cursor)["label"]


def test_signin_banner(s):
    """Admins see a way to People on their own screen, with no second set of answers."""
    owner = s.cmd("person", "signed", "owner", "ts:1", "kit@example.invalid", "Kit")["person"]
    kit = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x844")["audience"]
    ada = Own(s, "Ada", home=True)
    sol = Own(s, "Sol", home=True)
    s.cmd("person", ada.who, "admin", "on")
    screen = lambda: app_banner(shot_image(s.cmd("shot", "audience", kit["id"])))
    baseline = screen()
    before, plain = app_banner(ada.picture()), app_banner(sol.picture())
    ask = lambda: s.cmd("person", "signed", "ts:2", "pip@example.invalid", "Pip")["person"]["id"]
    pip = ask()
    wait_for(lambda: screen() != baseline and app_banner(ada.picture()) != before, "both admins told")
    assert app_banner(sol.picture()) == plain and len(s.notifications()) == 1
    s.cmd("click", kit["cursor"], 190, 72)
    page = sheet(s, kit["cursor"])
    assert page["kind"] == "qooers" and page["page"] == "people"
    assert sheet_row(s, f"in-{pip}", kit["cursor"])["visible"] and len(s.notifications()) == 1
    s.cmd("sheet", kit["cursor"], "close")
    s.cmd("move", kit["cursor"], 30, 700)
    assert ask() == pip and screen() == baseline  # the same request
    assert app_banner(ada.picture()) != before
    s.cmd("person", pip, "enter", "on")
    wait_for(lambda: app_banner(ada.picture()) == before, "answered elsewhere")
    s.cmd("person", "signed", "ts:3", "lee@example.invalid", "Lee")
    wait_for(lambda: screen() != baseline and app_banner(ada.picture()) != before, "a new request")
    s.cmd("person", ada.who, "admin", "off")
    wait_for(lambda: app_banner(ada.picture()) == before, "no longer an admin")
    assert screen() != baseline
    s.cmd("lock")
    s.cmd("person", "signed", "ts:4", "sky@example.invalid", "Sky")
    s.type(1, "pw\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    assert screen() == baseline  # neither the old banner nor a new one from behind the lock


test_signin_banner.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_three_banners(s):
    """The fourth sender displaces the oldest card. All three expire,
    leaving just the unread dot and the entries in the clock."""
    alex = Own(s, "Alex", "390x844", home=True)
    apps = [Told(s, alex.cursor) for _ in range(4)]
    # Two independent senders have not opened windows yet.
    for i, app in enumerate(apps[2:]):
        app.new(f"Window-{i}")
    alex.cmd("move", 30, 750)
    region = lambda: alex.picture().crop((24, 44, 366, 370))
    empty = region()
    for i, app in enumerate(apps):
        app.do("tell", "self:told", f"Update-{i}")
        assert app.heard("told")
        if i == 2:
            first = region()
    after = region()
    def row(image, i):
        return image.crop((0, 10 + 64 * i, 342, 52 + 64 * i)).tobytes()
    for i in range(3):
        assert row(after, i) != row(empty, i)
        assert row(after, i) != row(first, i)  # every sender shifted up one place
    assert row(after, 3) == row(empty, 3)
    wait_for(lambda: region().tobytes() == empty.tobytes(), "the three cards to expire", timeout=8)
    assert recent_dot(s, alex)
    alex.cmd("desktop", 1)  # the clock is tucked away while a window fills the phone
    alex.cmd("click", *alex.item("clock"))
    for i in range(4):
        assert f"Update-{3 - i}" in sheet_row(s, f"notice-{i + 1}", alex.cursor)["label"]


def test_own_app_banner(s):
    """An update from one app replaces its banner. The right button puts it
    away and the left one also takes this person to the app."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    diary = Told(s, alex.cursor)
    window = diary.new("Diary")
    other = Told(s, alex.cursor).new("Notes")
    alex.cmd("focus", other)
    alex.cmd("move", 100, 500)
    focus = lambda: s.cursors()[alex.cursor]["focus"]
    assert focus() == other
    empty = alex.picture()

    def update(word, before):
        diary.do("tell", "self:told", word)
        assert diary.heard("told")

        def changed():
            image = alex.picture()
            return image if app_banner(image) != app_banner(before) else None

        return wait_for(changed, f"the top banner to show {word}", timeout=2)

    first = update("Saving", empty)
    replaced = update("Everything-saved", first)
    assert app_banner(replaced) != app_banner(empty)
    below = (1920 - 360, 112, 1920 - 20, 155)
    assert replaced.crop(below).tobytes() == empty.crop(below).tobytes()
    assert focus() == other

    point = (1920 - 200, 72)
    right_click(s, alex.cursor, *point)
    alex.cmd("move", 100, 500)
    wait_for(lambda: app_banner(alex.picture()) == app_banner(empty), "the update to go", timeout=2)
    assert focus() == other and not sheet(s, alex.cursor)
    alex.cmd("click", *alex.item("clock"))
    labels = [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["id"].startswith("notice-")]
    assert len(labels) == 1 and "Everything-saved" in labels[0], labels
    alex.cmd("sheet", "close")
    alex.cmd("move", 100, 500)
    update("New-entry", empty)
    alex.cmd("click", *point)
    alex.cmd("move", 100, 500)
    wait_for(lambda: focus() == window and app_banner(alex.picture()) == app_banner(empty),
             "Diary to have focus and the banner to go", timeout=2)


def test_shared_home_app_banner(s):
    """A phone user invited to look can read the app's banner until access
    ends. A loan in that very home, another viewer and the monitor see none."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    app = Told(s, alex.cursor)
    app.new("Planner")
    here = f"home:{alex.who}"
    kim = Own(s, "Kim", "390x844", home=True)
    s.cmd("audience", kim.id, "end")
    s.cmd("person", kim.who, "desktop", here, 1, "see")
    kim = Own(s, "Kim", "390x844", home=True)
    jo = Own(s, "Jo", "390x844", home=True)
    loan, agent = lend(s, f"screen={here}", "windows=all", "Helper")

    def others():
        monitor = shot_image(s.cmd("shot", "screen", screen_name(s)))
        borrowed = shot_image(agent.cmd("shot", "cursor", loan["cursor"]))
        return app_banner(monitor), app_banner(borrowed), app_banner(jo.picture())

    before = others()
    phone = app_banner(kim.picture())
    own = app_banner(alex.picture())
    app.do("tell", "self:told", "Private-appointment")
    wait_for(lambda: recent_dot(s, kim), "Kim to be able to read the notice", timeout=2)
    assert not s.notifications() and others() == before
    wait_for(lambda: app_banner(kim.picture()) != phone, "the app banner on Kim's phone", timeout=2)
    wait_for(lambda: app_banner(alex.picture()) != own, "the app banner for Alex", timeout=2)
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    wait_for(lambda: app_banner(kim.picture()) == phone, "the revoked banner to disappear", timeout=2)
    assert app_banner(alex.picture()) != own and not recent_dot(s, kim)
    assert not s.notifications() and others() == before
