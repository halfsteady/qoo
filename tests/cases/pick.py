"""Pictures that people take: what they choose, where it goes, and what is in it."""
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import time

from support import (
    ROOT, answer, wait_for, find_rows, Session, Own, Told, Image_open, expect_file, in_picture,
    lend, near, person, put, qooctl, red_terminal, screen_name, settled, shot_image, shot_pixel, titled, RED, tap, sheet, click_row,
)


COVERED = (0x33, 0x38, 0x45)  # what somebody sees of what is not for them


def files(s):
    return sorted(glob.glob(f"{s.dir}/Pictures/*.png"))


def note(s, summary):
    """What qoo said when it was done."""
    return wait_for(lambda: next((n for n in s.notifications() if n["summary"] == summary), None), summary)


def pasted(s, cursor, app, title, name):
    """What is on that cursor's clipboard, as an app gets it that they type in."""
    w = titled(s, title)
    s.cmd("focus", cursor, w["id"])
    path = f"{s.dir}/{name}"
    app.do("save", title, "image/png", path)
    size = int(app.heard("saved")[0].split()[1])
    return Image_open(path) if size else None


def drag(s, cursor, a, b, look=None):
    s.cmd("move", cursor, *a)
    s.cmd("button", cursor, "left", "down")
    s.cmd("move", cursor, *b)
    if look:
        look()
    s.cmd("button", cursor, "left", "up")


def test_screenshot_icon(s):
    """A camera at each scale, even without a theme providing any icons."""
    for scale in (1, 1.5, 2):
        s.cmd("output", screen_name(s), "scale", scale)
        menu = find_rows(s, 1, "screenshot")
        assert menu["results"][0] == "Take a screenshot…"
        s.cmd("move", 1, 4, 4)
        image = shot_image(s.cmd("shot", "screen", screen_name(s)))
        x = menu["x"] + 32
        y = menu["first_row_y"] + menu["row_height"] // 2

        def lilac(dx, dy):
            return near(image.getpixel((round((x + dx) * scale), round((y + dy) * scale))), (201, 156, 255))

        assert lilac(-9, 1) and lilac(0, 1) and lilac(9, 1), scale
        assert not lilac(-5, 1) and not lilac(5, 1), scale  # the ring around the lens
        s.cmd("launcher", 1, "close")


test_screenshot_icon.env = {"XDG_DATA_DIRS": "/nowhere"}


def test_screenshot_from_apps(s):
    """Search, choose and capture the place where Apps was. Even someone who may
    open no apps can copy a picture, but an agent cannot take one."""
    action = "Take a screenshot…"
    put(s, red_terminal(s, 1, "600x400"), 200, 100)
    s.cmd("move", 1, 500, 250)
    menu = s.cmd("launcher", 1, "open")["launcher"]
    assert action not in menu["results"] and action not in [t["name"] for t in menu["tiles"]]
    s.type(1, "screenshot")
    menu = sheet(s)
    assert menu["results"][0] == action, menu
    at = (menu["x"] + menu["width"] // 2, menu["first_row_y"] + menu["row_height"] // 2)
    s.cmd("click", 1, *at)
    assert sheet(s) is None and s.cursors()[1]["shape"] == "crosshair"
    s.cmd("key", 1, "Return")
    note(s, "Screenshot saved and copied")
    path, = files(s)
    assert near(Image_open(path).getpixel(at), RED), "Apps is in the picture"

    ann = s.new_cursor("Ann")
    s.cmd("person", person(s, ann), "admin", "off")
    s.cmd("person", person(s, ann), "opens", "off")
    assert action in find_rows(s, ann, "screenshot")["results"]
    s.cmd("key", ann, "Return")
    assert sheet(s, ann) is None
    s.cmd("key", ann, "Return")
    assert note(s, "Screenshot copied")["cursor"] == ann and files(s) == [path]

    share, agent = lend(s, "apart=off", "helper")
    assert action not in find_rows(s, share["cursor"], "screenshot", agent)["results"]
    s.alive()


test_screenshot_from_apps.env = {"XDG_DATA_DIRS": "/nowhere"}


def test_a_picture_of_an_area(s):
    """They drag over what they want: it is on their clipboard and in Pictures, without
    pointers and names, and with nothing of what was there to choose with."""
    red = red_terminal(s, 1, "600x400")
    w = s.windows()[red]
    other = s.new_cursor("Ann")
    s.cmd("move", other, w["x"] + 150, w["y"] + 150)
    app = Told(s, 1)
    app.new("paste")
    s.cmd("focus", 1, red)
    s.cmd("move", 1, w["x"] + 100, w["y"] + 100)
    s.cmd("key", 1, "alt+shift+s")
    a, b = (w["x"] + 100, w["y"] + 100), (w["x"] + 300, w["y"] + 220)

    s.screenshot("to-choose")

    def looked():
        s.screenshot("choosing")
        assert s.cursors()[1]["shape"] == "crosshair", "the app has it look like something else"
        assert not near(s.pixel("choosing", w["x"] + 40, w["y"] + 60), RED), "the rest is as light as before"
        assert near(s.pixel("choosing", w["x"] + 260, w["y"] + 180), RED), "what they chose is dark"
    drag(s, 1, a, b, looked)
    said = note(s, "Screenshot saved and copied")
    assert said["cursor"] == 1 and len(files(s)) == 1, said
    folder = "" if shutil.which("xdg-open", path=s.env["PATH"]) else "Pictures/"
    assert said["body"] == folder + os.path.basename(files(s)[0]), said
    image = Image_open(files(s)[0])
    assert image.size == (200, 120), image.size
    assert {near(c, RED) for _, c in image.getcolors(100000)} == {True}, "there is something else in it"
    got = pasted(s, 1, app, "paste", "area.png")
    assert got and got.tobytes() == image.tobytes()
    # What there was to choose with is gone, and the pointer is the app's again.
    s.cmd("move", 1, w["x"] + 60, w["y"] + 90)
    wait_for(lambda: s.cursors()[1]["shape"] == "text", "the app's own pointer")
    s.screenshot("chosen")
    assert near(s.pixel("chosen", w["x"] + 40, w["y"] + 60), RED), "it is still dark"
    s.alive()


def test_a_picture_of_a_window_or_the_screen(s):
    """A click is for the window there, the desktop for all of the screen, and so are Enter and Shift+Print."""
    red = red_terminal(s, 1, "600x400")
    w = s.windows()[red]
    under = s.new_cursor("Ann")
    s.cmd("move", 1, w["x"] + 300, w["y"] + 200)
    s.cmd("key", 1, "Print")
    s.cmd("button", 1, "left", "down")
    s.cmd("button", 1, "left", "up")
    note(s, "Screenshot saved and copied")
    first, = files(s)
    image = Image_open(first)
    assert image.size == (w["width"], w["height"]), (image.size, w)
    x, y = w["x"], w["y"]
    assert near(image.getpixel((300, 200)), RED) and near(image.getpixel((302, 206)), RED), "a pointer is in it"

    s.cmd("move", 1, w["x"] + 300, w["y"] + 200)
    s.cmd("move", under, w["x"] + 200, w["y"] + 200)
    for how in ("Enter", "click", "shift+Print"):
        had = files(s)
        if how == "shift+Print":
            s.cmd("key", 1, how)
        else:
            s.cmd("key", 1, "Print")
            if how == "Enter":
                s.cmd("key", 1, "Return")
            else:
                s.cmd("move", 1, 5, 895)
                s.cmd("button", 1, "left", "down")
                s.cmd("button", 1, "left", "up")
        new, = wait_for(lambda: set(files(s)) - set(had), f"the picture ({how})")
        wait_for(lambda: os.path.getsize(new) > 1000, "all of it")
        image = Image_open(new)
        assert image.size == (1600, 900), (how, image.size)
        for dx in (300, 200):
            assert near(image.getpixel((x + dx + 2, y + 206)), RED), f"a pointer is in it ({how})"
            assert near(image.getpixel((x + dx + 20, y + 234)), RED), f"a name is in it ({how})"
    s.alive()


def test_choosing_no_picture(s):
    """Escape, a second press of the key or the other button: nothing comes of it, and what
    they did until then was for no app."""
    app = Told(s, 1)
    window = app.new("SSD-mine")
    red = red_terminal(s, 1)
    put(s, red, 200, 200)
    put(s, window, 1000, 500)
    w = s.windows()[red]
    s.cmd("focus", 1, window)
    s.cmd("move", 1, w["x"] + 100, w["y"] + 100)
    app.listen()
    for how in ("Escape", "Print", "right"):
        s.cmd("key", 1, "Print")
        s.cmd("key", 1, "x")
        s.cmd("scroll", 1, 3)
        s.cmd("button", 1, "left", "down")
        s.cmd("move", 1, w["x"] + 200, w["y"] + 160)
        if how == "right":
            s.cmd("button", 1, how, "down")
            s.cmd("button", 1, how, "up")
        else:
            s.cmd("key", 1, how)
        s.cmd("button", 1, "left", "up")
        assert s.cursors()[1]["focus"] == window, how
        assert s.windows()[red]["x"] == w["x"], how
    time.sleep(0.3)
    assert not app.heard("key"), app.heard("key")
    assert not files(s) and not s.notifications()
    s.cmd("key", 1, "x")
    wait_for(lambda: app.heard("key"), "a key for the app again")
    s.click_window(1, red)
    assert s.cursors()[1]["focus"] == red
    # It is over with the screen it was on, too.
    other = s.cmd("output-add", "900x600", "SIDE")["name"]
    s.cmd("move", 1, 1600 + 300, 300)
    s.cmd("key", 1, "Print")
    s.screenshot("side")
    s.cmd("output-remove", other)
    s.cmd("focus", 1, window)
    s.cmd("key", 1, "y")
    wait_for(lambda: len(app.heard("key")) >= 2, "another key for the app")
    assert not files(s)
    s.alive()


def test_two_people_choose_at_once(s):
    """Each has their own part lit and gets that, on their own clipboard."""
    red = red_terminal(s, 1, "600x400")
    two = s.new_cursor("Ann")
    app = Told(s, 1)
    app.new("one")
    app.new("two")
    w = s.windows()[red]
    s.cmd("focus", two, red)
    s.cmd("focus", 1, red)
    a = (w["x"] + 50, w["y"] + 60)
    b = (w["x"] + 350, w["y"] + 60)
    for cursor, at in ((1, a), (two, b)):
        s.cmd("move", cursor, *at)
        s.cmd("key", cursor, "Print")
        s.cmd("button", cursor, "left", "down")
        s.cmd("move", cursor, at[0] + 100 + cursor * 10, at[1] + 100)
    s.screenshot("both")
    for x, y in (a, b):
        assert near(s.pixel("both", x + 50, y + 50), RED), "it is dark"
    assert not near(s.pixel("both", w["x"] + 250, w["y"] + 100), RED), "between them it is light"
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: len(files(s)) == 1, "the first picture")
    s.screenshot("one")
    assert near(s.pixel("one", b[0] + 50, b[1] + 50), RED)
    assert not near(s.pixel("one", a[0] + 50, a[1] + 50), RED), "the other is still choosing"
    s.cmd("button", two, "left", "up")
    wait_for(lambda: len(files(s)) == 2 and len(s.notifications()) == 2, "the second picture")
    s.screenshot("none")
    assert near(s.pixel("none", w["x"] + 250, w["y"] + 100), RED), "it is still dark"
    for cursor, title in ((1, "one"), (two, "two")):
        got = pasted(s, cursor, app, title, f"{title}.png")
        assert got and got.size == (100 + cursor * 10, 100), (cursor, got and got.size)
        assert {near(c, RED) for _, c in got.getcolors(100000)} == {True}
    assert {n["cursor"] for n in s.notifications()} == {1, two}
    s.alive()


def test_a_picture_has_only_what_they_may_see(s):
    """A window that is not for them is a grey box in it. An agent has no such keys."""
    red = red_terminal(s, 1, "600x400")
    w = s.windows()[red]
    ann = s.new_cursor("Ann")
    who = person(s, ann)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "window", red, "nothing")
    s.cmd("move", ann, w["x"] + 300, w["y"] + 200)
    s.cmd("key", ann, "shift+Print")
    note(s, "Screenshot saved and copied")
    image = Image_open(files(s)[0])
    assert not near(image.getpixel((w["x"] + 300, w["y"] + 200)), RED), "she has what she may not see"
    # Nor is it for an agent, however it asks.
    share, agent = lend(s, "apart=off", "claude")
    lent = share["cursor"]
    for key in ("Print", "shift+Print", "alt+shift+s"):
        s.cmd("key", lent, key)
    said = s.q.cmd("screenshot", lent, "whole")
    assert not said["ok"] and "shot" in said["error"], said
    said = agent.cmd("screenshot", 1, "whole")
    assert not said["ok"], said
    time.sleep(0.4)
    assert len(files(s)) == 1 and len(s.notifications()) == 1
    s.alive()


def test_a_picture_is_for_who_took_it(s):
    """What was taken is shown in small for a while. In the pictures of somebody who may not see
    what is on it that is grey, like the window itself. Who took it has it, and so has an admin."""
    red = red_terminal(s, 1, "600x400")
    share, agent = lend(s, "apart=off", "claude")
    ann = s.new_cursor("Ann")
    for cursor in (ann, share["cursor"]):
        s.cmd("person", person(s, cursor), "admin", "off")
    s.cmd("person", person(s, share["cursor"]), "window", red, "nothing")
    name = screen_name(s)

    def small(by, n):
        return shot_pixel(by("shot", "screen", name), n["x"] + 40, n["y"] + 40)
    w = s.windows()[red]
    s.cmd("move", ann, w["x"] + 300, w["y"] + 200)
    for cursor in (1, ann):
        s.cmd("screenshot", cursor, "window", red)
        n = note(s, "Screenshot saved and copied")
        assert near(small(s.cmd, n), RED), "it is not where this test looks"
        assert small(agent.cmd, n) == COVERED, "an agent has it that may not see the window"
        # Also when the window has gone, and when it is for everybody by then.
        s.cmd("minimize", red)
        assert small(agent.cmd, n) == COVERED
        s.cmd("focus", 1, red)
        s.cmd("dismiss", n["id"])
        assert not s.notifications()
    s.alive()


def test_a_picture_while_the_desktops_are_held(s):
    """Somebody has three fingers on the desktops, which are pulled aside: what is not for who
    takes a picture then is not in it."""
    red = red_terminal(s, 1, "600x400")
    ann = s.new_cursor("Ann")
    who = person(s, ann)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "window", red, "nothing")
    w = s.windows()[red]
    s.cmd("move", ann, w["x"] + 300, w["y"] + 200)
    settled(s)
    s.cmd("swipe", 1, "begin")
    s.cmd("swipe", 1, "by", -150, 0)
    assert any(near(c, RED) for _, c in Image_open(s.screenshot("held")).getcolors(1 << 20)), "nothing is held"
    s.cmd("key", ann, "shift+Print")
    note(s, "Screenshot saved and copied")
    assert not any(near(c, RED) for _, c in Image_open(files(s)[0]).getcolors(1 << 20)), "she has what she may not see"
    s.cmd("swipe", 1, "end")
    s.alive()


test_a_picture_while_the_desktops_are_held.env = {"QOO_ANIMATIONS": "on"}


def test_a_picture_without_a_viewer(s):
    """On a minimal installation the banner says where the picture is, without trying xdg-open."""
    s.cmd("move", 1, 100, 100)
    path = s.cmd("screenshot", 1, "area", 20, 80, 32, 24)["path"]
    n = note(s, "Screenshot saved and copied")
    assert n["body"] == "Pictures/" + os.path.basename(path) and files(s) == [path], n
    s.cmd("click", 1, n["x"] + 100, n["y"] + 20)
    assert not s.notifications()
    s.alive()


test_a_picture_without_a_viewer.env = {"PATH": "/nowhere"}


def test_what_became_of_a_picture(first):
    """A click on the notification opens it. A program at the desk can ask for one, and hears
    which file it is."""
    with open(f"{first.dir}/xdg-open", "w") as f:
        f.write('#!/bin/sh\necho "$1" >> "$HOME/opened"\n')
    os.chmod(f"{first.dir}/xdg-open", 0o755)
    s = Session("what_became_of_a_picture-2", env={"PATH": first.dir + ":" + os.environ["PATH"]})
    try:
        became_of(s)
    finally:
        s.close()


def became_of(s):
    red = red_terminal(s, 1, "600x400")
    w = s.windows()[red]
    s.cmd("move", 1, w["x"] + 100, w["y"] + 100)
    said = s.cmd("screenshot", 1, "window", red)
    assert (said["width"], said["height"]) == (w["width"], w["height"]) and [said["path"]] == files(s), said
    n = note(s, "Screenshot saved and copied")
    s.screenshot("said")
    s.cmd("move", 1, n["x"] + 200, n["y"] + 20)
    s.cmd("button", 1, "left", "down")
    s.cmd("button", 1, "left", "up")
    expect_file(f"{s.dir}/opened", said["path"] + "\n")
    assert not s.notifications()

    said = s.cmd("screenshot", 1, "area", 10, 100, 64, 48)
    assert (said["width"], said["height"]) == (64, 48), said
    assert not s.q.cmd("screenshot", 1, "area", 5000, 100, 64, 48)["ok"]
    assert not s.q.cmd("screenshot", 1, "window", 999)["ok"]
    assert not s.q.cmd("screenshot", 1, "something")["ok"]
    # Asked to choose, they may. (The answer waits for them.)
    for key, ok in (("Escape", False), ("Return", True)):
        asks = qooctl.Qoo(s.env["QOO_SOCKET"])
        asks.file.write(b"screenshot 1 choose\n")
        asks.file.flush()
        time.sleep(0.3)
        s.cmd("key", 1, key)
        reply = json.loads(asks.file.readline())
        assert reply["ok"] is ok, reply
        assert ok or reply["error"] == "cancelled", reply
        asks.sock.close()
    # Whoever asked and goes takes that along.
    asks = qooctl.Qoo(s.env["QOO_SOCKET"])
    asks.file.write(b"screenshot 1 choose\n")
    asks.file.flush()
    time.sleep(0.3)
    asks.file.close()
    asks.sock.close()
    time.sleep(0.3)
    s.screenshot("over")
    assert near(s.pixel("over", w["x"] + 300, w["y"] + 200), RED), "they are still to choose"
    s.alive()


def test_a_picture_without_a_keyboard(s):
    """Reach the area picker with a finger or mouse, also with no right to open files."""
    alex = Own(s, "Alex", "390x844")
    c = alex.cursor
    app = Told(s, c)
    app.new("Canvas")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "opens", "off")
    for i, size in enumerate(("390x844", "844x390", "1280x800")):
        s.cmd("audience", alex.id, "size", size)
        if i < 2:
            tap(alex, "desktops", 1)
        else:
            alex.cmd("move", 540, 14)
            alex.cmd("button", "right")
        assert any(r["id"] == "screenshot" for r in sheet(s, c)["rows"]), size
        click_row(s, "screenshot", c)
        assert sheet(s, c) is None
        drag(s, c, (65, 130), (215 + i, 210))
        def received():
            picture = pasted(s, c, app, "Canvas", f"chosen-{i}.png")
            return picture and picture.size == (150 + i, 80)
        wait_for(received, f"the chosen area at {size}")
        assert not files(s)


def test_a_picture_on_a_screen_of_ones_own(s):
    """It is chosen in their picture, and what is on the monitor stays as it is."""
    red = red_terminal(s, 1, "600x400")
    alex = Own(s, "Alex", "1200x760@2")
    x, y, width, height = in_picture(alex, "foot")
    assert width >= 300, (x, y, width, height)
    app = Told(s, alex.cursor)
    app.new("theirs")
    alex.cmd("focus", red)
    x, y, width, height = in_picture(alex, "foot")
    alex.cmd("move", x + 60, y + 80)
    alex.cmd("key", "Print")
    alex.cmd("button", "left", "down")
    alex.cmd("move", x + 160, y + 130)
    image = alex.picture()
    image.save(f"{s.dir}/own.png")
    assert near(image.getpixel((2 * (x + 100), 2 * (y + 100))), RED)
    assert not near(image.getpixel((2 * (x + 200), 2 * (y + 170))), RED), "the rest is not dark"
    w = s.windows()[red]
    s.screenshot("monitor")
    assert near(s.pixel("monitor", w["x"] + 300, w["y"] + 200), RED), "the monitor is dark"
    alex.cmd("button", "left", "up")
    path, = wait_for(lambda: files(s), "the picture")
    wait_for(lambda: os.path.getsize(path) > 100, "all of it")
    assert not s.notifications(), "it is said on the monitor"
    image = Image_open(path)
    assert image.size == (200, 100), image.size
    assert {near(c, RED) for _, c in image.getcolors(100000)} == {True}
    got = pasted(s, alex.cursor, app, "theirs", "own-pasted.png")
    assert got and got.tobytes() == image.tobytes()
    # (Of a command that takes the monitors they have nothing.)
    assert not os.path.exists(f"{s.dir}/command")
    # Somebody who may open nothing has no files here: it is on their clipboard only.
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "opens", "off")
    alex.cmd("key", "shift+Print")
    got = wait_for(lambda: (lambda p: p and p.size == (2400, 1520) and p)(
        pasted(s, alex.cursor, app, "theirs", "own-whole.png")), "all of it, on their clipboard")
    assert files(s) == [path], files(s)
    s.alive()


test_a_picture_on_a_screen_of_ones_own.config = "screenshot = touch {dir}/command\n"
test_a_picture_on_a_screen_of_ones_own.env = {"QOO_SCREENSHOT": None}


def test_a_picture_at_scale(s):
    """Every pixel of a fine screen is in it, and it is over when the screen changes."""
    red = red_terminal(s, 1, "400x260")
    w = s.windows()[red]
    s.cmd("move", 1, w["x"] + 100, w["y"] + 100)
    s.cmd("key", 1, "Print")
    drag(s, 1, (w["x"] + 100, w["y"] + 100), (w["x"] + 200, w["y"] + 150), lambda: s.screenshot("fine"))
    note(s, "Screenshot saved and copied")
    s.screenshot("fine-said")
    image = Image_open(files(s)[0])
    assert image.size == (200, 100), image.size
    assert {near(c, RED) for _, c in image.getcolors(100000)} == {True}
    for change in (("output", screen_name(s), "scale", 1), ("lock",)):
        s.cmd("key", 1, "Print")
        s.cmd(*change)
        if change[0] == "lock":
            s.type(1, "secret")
            s.cmd("key", 1, "Return")
            wait_for(lambda: not s.cmd("locked")["locked"], "it to be open again")
        settled(s)
        s.screenshot("after")
        w = s.windows()[red]
        assert near(s.pixel("after", w["x"] + 300, w["y"] + 200), RED), f"it is dark still, after {change}"
    assert len(files(s)) == 1
    s.alive()


test_a_picture_at_scale.config = "output * scale 2\n"
test_a_picture_at_scale.env = {"QOO_LOCK_PASSWORD": "secret"}


def test_an_app_asks_for_a_picture(s):
    """As xdg-desktop-portal does it for an app: whoever is at the desk is asked, and chooses."""
    red = red_terminal(s, 1, "600x400")
    w = s.windows()[red]
    share, agent = lend(s, "apart=off", "claude")
    number = 0

    def call(what, window=""):
        nonlocal number
        number += 1
        where = f"/org/freedesktop/portal/desktop/request/1_1/t{number}"
        return where, subprocess.Popen(
            ["gdbus", "call", "--session", "--dest", "org.freedesktop.impl.portal.desktop.qoo", "--object-path",
             "/org/freedesktop/portal/desktop", "--method", f"org.freedesktop.impl.portal.Screenshot.{what}",
             where, "", window, "{}"], env=s.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def question():
        return wait_for(lambda: next((n for n in s.notifications() if n.get("buttons")), None), "the question")

    def said(app):
        return app.communicate(timeout=10)[0].strip()

    # Refused, by a person: an agent has no say in it.
    _, app = call("Screenshot")
    asked = question()
    s.screenshot("asked")
    assert asked["summary"] == "An app wants a picture of your screen", asked
    answer(s, share["cursor"], asked, conn=agent)
    time.sleep(0.2)
    assert app.poll() is None and question(), "an agent has answered"
    # (Another one has to wait: there is one question at a time.)
    assert said(call("Screenshot")[1]) == "(uint32 1, @a{sv} {})"
    answer(s, 1, asked, "refuse")
    assert said(app) == "(uint32 1, @a{sv} {})"
    # They choose a part, and it gets that. It is not among their own pictures.
    _, app = call("Screenshot")
    answer(s, 1, question())
    s.screenshot("choose")
    assert app.poll() is None
    # (A mouse is hardly ever right on a point: it is the nearest one that counts.)
    drag(s, 1, (w["x"] + 100.4, w["y"] + 100.4), (w["x"] + 180.3, w["y"] + 150.3))
    got = said(app)
    path = re.fullmatch(r"\(uint32 0, \{'uri': <'file://(.*)'>\}\)", got)
    assert path, got
    image = Image_open(path[1])
    assert image.size == (80, 50) and {near(c, RED) for _, c in image.getcolors(10000)} == {True}
    assert path[1].startswith(s.runtime) and not files(s) and not s.notifications()
    assert os.stat(path[1]).st_mode & 0o77 == 0, "others can read it"
    # A colour: one click, and no question before that.
    _, app = call("PickColor")
    wait_for(lambda: s.cursors()[1]["shape"] == "crosshair", "to be able to choose")
    s.screenshot("colour")
    assert near(s.pixel("colour", w["x"] + 40, w["y"] + 60), RED), "the colours are not as they are"
    s.cmd("move", 1, w["x"] + 300, w["y"] + 200)
    s.cmd("key", 1, "Return")
    assert app.poll() is None, "a key that was for something else has chosen"
    s.cmd("button", 1, "left")
    rgb = [round(255 * float(v)) for v in re.search(r"<\((.*)\)>", said(app))[1].split(", ")]
    assert near(rgb, RED), rgb
    assert not os.path.exists(path[1]) or len(os.listdir(s.runtime)) < 12
    # A single point covers less than a pixel.
    s.cmd("output", screen_name(s), "scale", 0.75)
    settled(s)
    _, app = call("PickColor")
    wait_for(lambda: s.cursors()[1]["shape"] == "crosshair", "to be able to choose again")
    inside = s.windows()[red]["content"]
    s.cmd("move", 1, inside["x"] + 100, inside["y"] + 100)
    s.cmd("button", 1, "left")
    got = said(app)
    color = re.search(r"<\((.*)\)>", got)
    assert color and near([round(255 * float(v)) for v in color[1].split(", ")], RED), got
    s.cmd("output", screen_name(s), "scale", 1)
    # The app takes it back: the question goes, or what they were choosing with.
    for allow in (False, True):
        where, app = call("Screenshot")
        asked = question()
        if allow:
            answer(s, 1, asked)
        s.run("gdbus", "call", "--session", "--dest", "org.freedesktop.impl.portal.desktop.qoo",
              "--object-path", where, "--method", "org.freedesktop.impl.portal.Request.Close")
        assert said(app) == "(uint32 1, @a{sv} {})"
        assert not s.notifications()
        s.cmd("move", 1, w["x"] + 300, w["y"] + 200)
        assert s.cursors()[1]["shape"] != "crosshair"
    s.alive()


test_an_app_asks_for_a_picture.dbus = True


def test_an_answer_to_a_bus_that_hangs(s):
    """The session's bus does not read any more, and there is no room for one more word to it. An
    app that asked for a picture is answered all the same, and nobody's screen waits for that."""
    from cases.sound import Player, players
    Player(s, "music", title="A song", artist="Somebody", status="Playing")
    wait_for(lambda: players(s), "what plays")
    app = subprocess.Popen(
        ["gdbus", "call", "--session", "--dest", "org.freedesktop.impl.portal.desktop.qoo", "--object-path",
         "/org/freedesktop/portal/desktop", "--method", "org.freedesktop.impl.portal.Screenshot.Screenshot",
         "/org/freedesktop/portal/desktop/request/1_1/t1", "", "", "{}"],
        env=s.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    asked = wait_for(lambda: next((n for n in s.notifications() if n.get("buttons")), None), "the question")
    bus = s.helpers[0].pid
    os.kill(bus, signal.SIGSTOP)
    try:
        for _ in range(12000):
            s.cmd("media", "play-pause")
        at = time.monotonic()
        answer(s, 1, asked, "refuse")
        assert not s.notifications()
        assert time.monotonic() - at < 3, "everybody waited for it"
    finally:
        os.kill(bus, signal.SIGCONT)
    assert app.communicate(timeout=10)[0].strip() == "(uint32 1, @a{sv} {})"
    s.alive()


test_an_answer_to_a_bus_that_hangs.dbus = True


def test_an_app_wants_to_share_a_screen(s):
    """What xdg-desktop-portal-wlr runs: it prints which screen, if they let it have one."""
    def ask():
        return subprocess.Popen([os.path.join(ROOT, "tools", "qooctl"), "ask-share"], env=s.env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def question():
        return wait_for(lambda: next((n for n in s.notifications() if n.get("buttons")), None), "the question")
    for which, says, code in (("refuse", "", 1), ("allow", f"Monitor: {screen_name(s)}\n", 0)):
        app = ask()
        asked = question()
        s.screenshot(f"share-{which}")
        answer(s, 1, asked, which)
        assert app.communicate(timeout=10)[0] == says and app.returncode == code
    # With two screens they point at the one.
    other = s.cmd("output-add", "900x600", "SIDE")["name"]
    app = ask()
    answer(s, 1, question())
    wait_for(lambda: s.cursors()[1]["shape"] == "crosshair", "to be able to choose")
    s.cmd("move", 1, 1600 + 300, 300)
    s.screenshot("which")
    # (The one they are at is lit, and has an edge.)
    s.cmd("move", 1, 1600 + 300, 320)
    s.screenshot("which-other")
    assert near(s.pixel("which-other", 1600 + 450, 1), tuple(int(s.cursors()[1]["color"][i:i + 2], 16) for i in (1, 3, 5)))
    s.cmd("button", 1, "left")
    assert app.communicate(timeout=10)[0] == f"Monitor: {other}\n"
    # It gives up: so there is nothing left to answer.
    app = ask()
    question()
    app.kill()
    app.communicate()
    wait_for(lambda: not s.notifications(), "the question to go")
    # And an agent cannot have a screen shared, or answer.
    share, agent = lend(s, "apart=off", "claude")
    assert not agent.cmd("ask-share")["ok"]
    assert not s.notifications()
    s.alive()


def test_touch_screenshot_actions(s):
    """Tap to cancel or take the entire viewer, without including the controls."""
    from PIL import ImageChops
    for w, h in ((390, 750), (750, 390), (820, 1180)):
        alex = Own(s, f"Reader {w}", f"{w}x{h}", home=True, touch=True)
        s.cmd("person", alex.who, "admin", "on")
        alex.cmd("move", 10, 100)
        y = h - 54
        before = alex.picture()
        alex.cmd("key", "Print")
        alex.cmd("click", w // 2 + 64, y)
        assert s.cursors()[alex.cursor]["shape"] != "crosshair"
        alex.cmd("key", "Print")
        alex.cmd("move", w // 2 - 64, y)
        alex.cmd("button", "left", "down")
        alex.cmd("move", w // 2 + 64, y)
        alex.cmd("button", "left", "up")
        assert s.cursors()[alex.cursor]["shape"] == "crosshair", "sliding off must not take a picture"
        assert not files(s)
        alex.cmd("click", w // 2 - 64, y)
        path, = wait_for(lambda: files(s), "whole screenshot")
        wait_for(lambda: os.path.getsize(path) > 100, "picture written")
        image = Image_open(path).convert("RGB")
        assert image.size == (w, h)
        box = (0, h - 140, w, h)
        assert ImageChops.difference(before.crop(box), image.crop(box)).getbbox() is None
        os.unlink(path)


test_touch_screenshot_actions.env = {"QOO_SCREENSHOT": None}
