"""Screenshots, scaling and sending changed areas."""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

from support import (
    ROOT, wait_for, Vnc, Session, expect_file, panel_item, sheet_row, desktops_of, near, shot_pixel,
    shot_image, put, Guest, settled, look, RED, red_terminal, at_once, lend, screen_name, Told, titled,
    refused, level, Browser, Own, Wire, in_picture, watched, until_the_clock_rests,
)


def test_screenshot_shortcuts(s):
    """Both screenshot keys run the chosen command once, for the cursor that asked."""
    path = os.path.join(s.dir, "captures")
    two = s.new_cursor("second")
    s.cmd("move", 1, 350, 300)
    s.cmd("move", two, 950, 300)
    s.cmd("key", 1, "Print")
    expect_file(path, "1\n")
    s.cmd("key", two, "alt+shift+s")
    expect_file(path, f"1\n{two}\n")
    s.cmd("launcher", two, "open")
    s.type(two, "screen capture")
    s.cmd("key", two, "Return")
    expect_file(path, f"1\n{two}\n{two}\n")
    s.alive()


test_screenshot_shortcuts.config = 'screenshot = echo "$QOO_CURSOR" >> {dir}/captures\n'
test_screenshot_shortcuts.env = {"QOO_SCREENSHOT": None}


def test_screenshots_in_one_second(s):
    """Two pictures during the same second must leave two different files, menus and all."""
    s.cmd("move", 1, 350, 300)
    pictures = os.path.join(s.dir, "Pictures")
    for tries in range(5):
        first = s.cmd("screenshot", 1, "whole")["path"]
        with open(first, "rb") as f:
            original = f.read()
        s.cmd("launcher", 1, "open")
        settled(s)
        second = s.cmd("screenshot", 1, "whole")["path"]
        with open(first, "rb") as f:
            assert f.read() == original and original.startswith(b"\x89PNG")
        assert first != second and s.cursors()[1]["launcher"], "the menu that was to be in it has gone"
        with open(second, "rb") as f:
            assert f.read() != original
        assert len(os.listdir(pictures)) == 2 * tries + 2
        s.cmd("launcher", 1, "close")
        if second[:-4].split(" (")[0] == first[:-4].split(" (")[0]:
            break  # (the first of them may have a number too, from the try before)
    else:
        raise AssertionError(f"never two in one second: {os.listdir(pictures)}")


def test_pictures(s):
    """The control socket hands out pictures of a screen or a window."""
    import base64, io
    from PIL import Image
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    time.sleep(0.4)
    s.cmd("move", 1, 100, 800)

    # A whole screen, into a file. It matches what a capture program sees.
    path = os.path.join(s.dir, "screen.png")
    shot = s.cmd("shot", "screen", "HEADLESS-1", path)
    assert (shot["x"], shot["y"], shot["width"], shot["height"], shot["scale"]) == \
        (0, 0, 1600, 900, 1), shot
    with Image.open(path) as mine, Image.open(s.screenshot("grim")) as theirs:
        assert mine.size == (1600, 900)
        a, b = mine.convert("RGB"), theirs.convert("RGB")
        for spot in ((20, 12), (win["x"] + 30, win["y"] + 12), (800, 450), (104, 808), (1500, 880)):
            assert a.getpixel(spot) == b.getpixel(spot), (spot, a.getpixel(spot), b.getpixel(spot))

    # It is current: what was typed a moment ago is in it.
    c = win["content"]
    before = s.cmd("shot", "window", win["id"])
    s.type(1, "XXXXXXXXXXXXXXXXXXXX")
    time.sleep(0.3)
    after = s.cmd("shot", "window", win["id"])
    assert (after["x"], after["y"], after["width"], after["height"]) == \
        (win["x"], win["y"], win["width"], win["height"]), (after, win)
    assert after["png"] != before["png"]
    with Image.open(io.BytesIO(base64.b64decode(after["png"]))) as image:
        assert image.size == (win["width"], win["height"])
        # (the window's own corner, not the desktop's)
        whole = Image.open(path).convert("RGB")
        assert image.convert("RGB").getpixel((40, 12)) == whole.getpixel((win["x"] + 40, win["y"] + 12))

    # The screen a cursor is on; a window that is put away has no picture.
    assert s.cmd("shot", "cursor", 1, os.path.join(s.dir, "c.png"))["output"] == "HEADLESS-1"
    s.cmd("minimize", win["id"])
    assert s.q.cmd("shot", "window", win["id"])["ok"] is False
    assert s.q.cmd("shot", "screen", "NOPE")["ok"] is False
    s.alive()


def test_pictures_at_scale(s):
    """On a scaled screen a picture has every pixel, and says how to get
    from its pixels back to places on the desktop."""
    from PIL import Image
    path = os.path.join(s.dir, "screen.png")
    shot = s.cmd("shot", "screen", "HEADLESS-1", path)
    assert (shot["width"], shot["height"], shot["scale"]) == (1600, 900, 2), shot
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    time.sleep(0.5)
    win = s.windows()[win["id"]]
    assert win["y"] + win["height"] <= 450, win  # (it opened at a size that fits)
    # Drag it half way off the bottom of the screen.
    s.cmd("move", 1, win["x"] + 60, win["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, win["x"] + 60, win["y"] + 14 + 200)
    s.cmd("button", 1, "left", "up")
    win = s.windows()[win["id"]]
    assert win["y"] + win["height"] > 450, win
    shot = s.cmd("shot", "window", win["id"], path)
    assert (shot["x"], shot["y"]) == (win["x"], win["y"]), (shot, win)
    with Image.open(path) as image:
        # (only the part of the window that is on the 800x450 screen)
        assert image.size == (shot["width"], shot["height"]) == \
            (win["width"] * 2, (450 - win["y"]) * 2), (image.size, shot, win)
    s.alive()


test_pictures_at_scale.config = "output * scale 2\n"


def test_names_in_somebody_elses_picture(s):
    """What a desktop that is closed to an agent is called is nowhere in its pictures: not
    in the bar, beside a pointer, or in a menu that somebody has open. Nor is what a
    window on it is called. With nothing closed, nothing is covered but the bell: how many
    messages somebody has is not for an agent, nor whether there are any."""
    from PIL import ImageChops
    out = screen_name(s)
    s.cmd("move", 1, 700, 500)
    app = Told(s, 1)
    there = app.new("NONO")
    s.cmd("send", there, "desktop", 2)
    share, agent = lend(s, "windows=all", "claude")
    c = share["cursor"]
    agent.cmd("move", c, 420, 560)
    same = lambda one, two: not ImageChops.difference(one, two).getbbox()
    whole = lambda: shot_image(s.cmd("shot", "screen", out))

    def called(name):
        s.cmd("desktop-name", out, 2, name)
        app.do("call", "NONO", name)
        titled(s, name)

    def told(what, show, hide=lambda: None):
        """The agent's picture with one name and with the other, and that these are in it."""
        seen, real = [], []
        for name in ("NONO", "ONON"):  # (as wide as each other)
            called(name)
            show()
            seen.append(agent.cmd("shot", "cursor", c))
            real.append(whole())
            hide()
        assert not same(*real), what
        if not seen[0]["ok"]:  # (while somebody looks at it in small there is none)
            assert all(r["code"] == "away" for r in seen), (what, seen)
            return False
        one, two = map(shot_image, seen)
        assert same(one.crop((0, 34, *one.size)), two.crop((0, 34, *two.size))) and \
            same(one.crop((0, 0, one.width // 2, 34)), two.crop((0, 0, one.width // 2, 34))), what
        return True
    closed = lambda: s.cmd("sheet", 1, "close")
    called("NONO")
    s.cmd("move", 1, 700, 500)
    settled(s)
    until_the_clock_rests(2)
    theirs, all_of_it = shot_image(agent.cmd("shot", "cursor", c)), whole()
    bell = next(i for i in s.cmd("panel")["items"] if i["kind"] == "bell")
    at = (bell["x"], bell["y"], bell["x"] + bell["width"], bell["y"] + bell["height"])
    assert len(set(theirs.crop(at).getdata())) == 1 < len(set(all_of_it.crop(at).getdata()))
    all_of_it.paste(theirs.crop(at), at)
    assert same(theirs, all_of_it)  # (the rest of it is theirs to see)
    s.cmd("desktop-open", out, 2, c, "off")
    assert told("the bar", lambda: None)
    assert told("a menu", lambda: s.cmd("sheet", 1, "desktop", out, 2), closed)

    def point():
        s.cmd("move", 1, *panel_item(s, "desktop", 2))
        wait_for(lambda: any(t["id"] == 1 and t["showing"] and t["on"] == {"kind": "desktop", "id": 2}
                             for t in s.cmd("tips")["cursors"]), "the note about desktop 2")

    told("beside the pointer", point, lambda: s.cmd("move", 1, 700, 500))
    grey = (51, 56, 69)

    def covered(row_id):
        row = sheet_row(s, row_id)
        return shot_pixel(agent.cmd("shot", "cursor", c), row["x"] + 6, row["y"] + 6) == grey
    # The menu of a window that is theirs to use, but not there: and once they may go there.
    level(s, c, "window", there, "use")
    s.cmd("sheet", 1, "window", there)
    assert covered("close")
    s.cmd("desktop-open", out, 2, c, "on")
    assert not covered("close")
    closed()
    s.cmd("desktop-open", out, 2, c, "off")
    # On a small screen there is a list of them.
    s.cmd("send", there, "desktop", 3)
    s.cmd("output", out, "mode", "500x600")
    listed = lambda: s.cmd("click", 1, *panel_item(s, "desktops", 1))
    assert told("the list of them", listed, closed)
    # Nor how many windows there are, of which they do not know them all.
    s.cmd("desktop-open", out, 2, c, "on")
    listed()
    assert not covered("desktop-3")
    level(s, c, "window", there, "nothing")
    assert covered("desktop-3")
    s.alive()


def test_pictures_of_a_turned_screen(s):
    """On a screen that is turned, a picture is the way up it is seen."""
    import base64, io
    from PIL import Image
    s.cmd("output", "HEADLESS-1", "transform", 90)
    size = s.outputs()["HEADLESS-1"]
    win = s.spawn_window(1, "foot")
    time.sleep(0.5)
    win = s.windows()[win["id"]]
    path = s.screenshot("turned")
    shot = s.cmd("shot", "screen", "HEADLESS-1")
    part = s.cmd("shot", "window", win["id"])
    with Image.open(path) as theirs, Image.open(io.BytesIO(base64.b64decode(shot["png"]))) as mine, \
            Image.open(io.BytesIO(base64.b64decode(part["png"]))) as window:
        theirs, mine, window = (i.convert("RGB") for i in (theirs, mine, window))
        assert mine.size == (size["width"], size["height"]) == (900, 1600), (mine.size, size)
        assert window.size == (win["width"], win["height"])
        for spot in ((20, 12), (win["x"] + 30, win["y"] + 12), (450, 1500), (880, 20)):
            assert mine.getpixel(spot) == theirs.getpixel(spot), spot
        assert window.getpixel((30, 12)) == mine.getpixel((win["x"] + 30, win["y"] + 12))
    s.alive()


def test_a_picture_is_of_one_screen(s):
    """What comes, goes and moves on another screen, or in a list where nobody can see it,
    makes no picture old: an agent that acts by what it saw is not sent to look again and
    again for nothing. What does change there does."""
    from PIL import ImageChops
    a, b = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]  # (from x=1600)
    s.cmd("move", 1, 1900, 200)
    app = Told(s, 1)
    window = app.new("on-b")
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    mine = Told(s, cid, agent=agent)
    agent.cmd("move", cid, 300, 200)
    here = mine.new("on-a")
    w = s.windows()[here]
    assert w["output"] == a and s.windows()[window]["output"] == b, s.windows()
    spot = w["x"] + 100, w["y"] + 100
    look = lambda screen: agent.cmd("shot", "screen", screen)
    good = lambda frame: agent.raw(f"guard frame={frame} scroll-at {cid} {spot[0]} {spot[1]} 0")
    body = lambda shot: shot_image(shot).crop((0, 40, 1280, 720))

    def on_b(what, *steps):
        """Pictures of B are old by that, one after the other; and those of A are not."""
        for n, step in enumerate(steps):
            time.sleep(0.4)
            s.cmd("move", 1, 2500, 650)
            first, other = look(a), look(b)
            step()
            time.sleep(0.3)
            assert good(first["frame"])["ok"], (what, n)
            told = agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0")
            assert refused(told, "stale_ref") and told["about"] == "frame", (what, n, told)
            assert ImageChops.difference(body(other), body(look(b))).getbbox(), (what, n)
        agent.cmd("move", cid, *spot)

    on_b("a launcher", lambda: s.cmd("launcher", 1, "open"), lambda: s.cmd("launcher", 1, "close"))
    # What somebody types into theirs is not in it, and makes none of it old.
    s.cmd("launcher", 1, "open")
    time.sleep(0.4)
    other, menu = look(b), s.cmd("launcher", 1)["launcher"]
    s.cmd("type", 1, "zzzz no such")
    time.sleep(0.3)
    assert s.cmd("launcher", 1)["launcher"]["height"] < menu["height"]
    assert not ImageChops.difference(body(other), body(look(b))).getbbox()
    told = agent.raw(f"guard frame={other['frame']} scroll-at {cid} {menu['x'] - 60} {menu['y']} 0")
    assert told["ok"], (menu, told)
    s.cmd("launcher", 1, "close")
    on_b("settings", lambda: s.cmd("sheet", 1, "settings"), lambda: s.cmd("sheet", 1, "close"))
    x, y = s.windows()[window]["x"], s.windows()[window]["y"]
    term = s.terminal(1, os.path.join(s.dir, "x"))["id"]
    t = s.windows()[term]
    assert t["output"] == b, t
    on_b("a window", lambda: s.cmd("drag", 1, t["x"] + 60, t["y"] + 14, t["x"] + 120, t["y"] + 60),
         lambda: s.cmd("minimize", term), lambda: s.cmd("focus", 1, term), lambda: s.cmd("send", term, "desktop", 2),
         lambda: s.cmd("send", term, "desktop", 1), lambda: app.do("hide", "on-b"), lambda: app.new("another"))
    on_b("a panel", lambda: app.do("panel", "bar", "overlay"), lambda: app.do("size", "bar", 300, 200))
    # What goes on where nobody looks is in no picture: not of that screen either.
    for app_, name, where in ((app, "another", b), (mine, "on-a", a)):
        out_of = titled(s, name)["id"]
        s.cmd("send", out_of, "desktop", 3)
        time.sleep(0.4)
        frame = look(where)["frame"]
        app_.do("size", name, 250, 190)
        wait_for(lambda: s.windows()[out_of]["width"] < 270, "it to be smaller")
        x, y = (2500, 650) if where == b else spot
        assert agent.raw(f"guard frame={frame} scroll-at {cid} {x} {y} 0")["ok"], name
        s.cmd("send", out_of, "desktop", 1)
        time.sleep(0.4)
        told = agent.raw(f"guard frame={frame} scroll-at {cid} {x} {y} 0")
        assert refused(told, "stale_ref"), (name, told)
    # Also of one that was over the edge, and on both.
    edge = mine.new("edge")
    mine.do("size", "edge", 1000, 200)
    e = s.windows()[edge]
    s.cmd("key", 1, "alt", "down")
    s.cmd("drag", 1, e["x"] + 60, e["y"] + 60, 760, 460)
    s.cmd("key", 1, "alt", "up")
    e = s.windows()[edge]
    assert e["output"] == a and e["x"] + e["width"] > 1610, e
    assert agent.cmd("desktop", cid, 2)["ok"]
    s.cmd("send", edge, "desktop", 2)
    time.sleep(0.3)
    assert agent.cmd("desktop", cid, 1)["ok"]
    agent.cmd("move", cid, *spot)
    time.sleep(0.4)
    first, other = look(a), look(b)
    mine.do("size", "edge", 260, 200)
    wait_for(lambda: s.windows()[edge]["width"] < 280, "it to be smaller")
    assert good(first["frame"])["ok"], "of its own"
    assert agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0")["ok"], "of the next"
    agent.cmd("move", cid, *spot)
    # From here to there, both are others.
    first, other = look(a), look(b)
    s.cmd("send", term, "screen", a)
    time.sleep(0.4)
    assert refused(good(first["frame"]), "stale_ref")
    assert refused(agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0"), "stale_ref")
    # Its own menu, that was not there when it looked at the other screen: a click would only
    # put that away.
    s.cmd("minimize", term)
    time.sleep(0.4)
    first = look(a)
    agent.cmd("move", cid, 2500, 600)
    agent.cmd("launcher", cid, "open")
    told = agent.raw(f"guard frame={first['frame']} click {cid} {spot[0]} {spot[1]}")
    assert refused(told, "stale_ref") and told["about"] == "frame" and agent.cmd("me")["launcher"], told
    agent.cmd("launcher", cid, "close")
    s.alive()


def test_a_part_of_a_picture(s):
    """A picture of one window is that part of the picture of the screen, whichever way the
    screen is turned and however big things are on it; also with something in front of it
    that is not for whoever asks."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    s.cmd("move", 1, 20, 880)
    under, over = (s.terminal(1, os.path.join(s.dir, name))["id"] for name in ("under", "over"))
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    level(s, cid, "window", over, "box")
    for turned in ("normal", 90, 180, 270, "flipped", "flipped-90", "flipped-180", "flipped-270"):
        for scale in (1, 1.5):
            s.cmd("output", out, "transform", turned)
            s.cmd("output", out, "scale", scale)
            # (One reaches out of the other to the right and below, and then to the left and above.)
            low, high = (120, 180), (20, 80)
            for window, (x, y) in ((over, low if scale == 1 else high), (under, high if scale == 1 else low)):
                s.cmd("focus", 1, window)
                put(s, window, x, y)
            s.cmd("focus", 1, over)
            time.sleep(0.4)
            whole, part = agent.cmd("shot", "screen", out), agent.cmd("shot", "window", under)
            all_of_it, piece = shot_image(whole), shot_image(part)
            assert abs(whole["scale"] - scale) < 0.01 and piece.size == (part["width"], part["height"]), (turned, scale)
            x, y = (int((part[k] - whole[k]) * whole["scale"]) for k in "xy")
            same = all_of_it.crop((x, y, x + piece.width, y + piece.height))
            assert not ImageChops.difference(piece, same).getbbox(), (turned, scale)
            grey = sum(n for n, color in piece.getcolors(1 << 20) if color == (0x33, 0x38, 0x45))
            assert 0.1 < grey / (piece.width * piece.height) < 0.95, (turned, scale, grey)
    s.alive()


def test_a_desktop_paints_between_pictures(s):
    """An app out of sight gets its next frame even if nobody has asked for
    a picture. Each picture shows what it has drawn since the last one."""
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    agent.cmd("move", cid, 600, 400)
    app = Told(s, cid, agent=agent)
    w = app.new("film")
    agent.cmd("move", cid, 1400, 800)

    def play(client, title):
        # Drawing again as soon as the compositor allows must not turn into
        # a busy loop. This output runs at 60 Hz.
        start = time.monotonic()
        client.do("frames", title, "993366", 60)
        wait_for(lambda: len(client.heard("painted")) >= 60, "60 frames out of sight")
        elapsed = time.monotonic() - start
        assert elapsed >= 0.8, elapsed
        time.sleep(1)
        assert len(client.heard("painted")) == 60

    play(app, "film")
    picture = lambda: shot_image(agent.cmd("shot", "window", w))
    assert picture().getpixel((60, 60)) == (0x99, 0x33, 0x66)
    app.do("spot", "film", 40, 40, 40, 40, "abcdef")
    app.do("spot", "film", 120, 40, 40, 40, "102030", "frame")
    now = picture()
    assert now.getpixel((60, 60)) == (0xab, 0xcd, 0xef)
    assert now.getpixel((140, 60)) == (0x10, 0x20, 0x30)
    assert now.getpixel((220, 60)) == (0x99, 0x33, 0x66)
    # The same clock for a screen of somebody's own without a viewer.
    alex = Own(s, "Alex")
    alex.cmd("desktop", 3)
    other = Told(s, alex.cursor)
    other.new("short")
    play(other, "short")
    assert desktops_of(s, "current") == 1


class OwnPage(Own):
    """The connection and visibility messages of one page, without a VNC server."""

    def __init__(self, s, name):
        super().__init__(s, name, home=True, bound=True)
        self.name = "qoo-viewer-" + os.urandom(12).hex()
        self.viewer = Wire(self.told["socket"], self.name)

    def visibility(self, state):
        self.s.cmd("audience", self.id, "viewer", self.name, state)
        assert self.now()["sleeping"] == (state == "away")


class Film(Told):
    """Always one pending request. Only a callback can advance the film."""

    def __init__(self, s, page):
        super().__init__(s, page.cursor)
        self.window = self.new("film")
        self.do("frames", "film", "993366", 2000, "paced")

    def full_speed(self, why):
        self.listen()
        wait_for(lambda: len(self.heard("painted")) >= 4, f"frames {why}", .35, interval=.01)
        wait_for(lambda: len(self.heard("painted")) >= 36, f"full speed {why}", .9)
        # 35 intervals at 60 Hz. Leave room for load, but catch 30 Hz and busy loops.
        times = self.times()
        assert 400 <= (times[35] - times[0]) % (1 << 32) <= 850, (why, times)

    def times(self):
        return [int(line.split()[2]) for line in self.heard("painted")]

    def waiting(self):
        time.sleep(.1)  # Let the last callback arrive.
        self.listen()
        time.sleep(.3)
        assert len(self.heard("painted")) <= 1, self.times()

    def quiet(self):
        time.sleep(.1)
        self.listen()
        time.sleep(2.5)
        times = self.times()
        assert 2 <= len(times) <= 3, times
        assert all(800 <= (b - a) % (1 << 32) <= 1250 for a, b in zip(times, times[1:])), times


def test_frames_on_a_hidden_screen(s):
    """A single page goes away and comes back. A new viewer also resumes a waiting app."""
    alex = OwnPage(s, "Alex")
    film = Film(s, alex)
    time.sleep(1.1)
    film.full_speed("before hiding")
    alex.visibility("away")
    film.quiet()
    alex.visibility("front")
    film.full_speed("on return")
    alex.visibility("away")
    film.waiting()
    viewer = Wire(alex.told["socket"])
    film.full_speed("with a new viewer")
    viewer.line.close()
    wait_for(lambda: alex.now()["sleeping"], "the new viewer to leave")
    film.waiting()


def test_frames_on_two_hidden_screens(s):
    """A visitor keeps the desktop running. Two sleeping pages share one tick.
    A loan keeps it running even while both pages are away."""
    alex = OwnPage(s, "Alex")
    film = Film(s, alex)
    kim = OwnPage(s, "Kim")
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
    kim.cmd("desktop", "home", alex.who)
    assert kim.spot("film")
    alex.visibility("away")
    time.sleep(1.1)
    film.full_speed("while Kim watches")
    kim.visibility("away")
    film.quiet()
    share, agent = lend(s, f"screen=home:{alex.who}", "windows=all", "Helper")
    assert agent.cmd("me")["cursor"]["live"]
    time.sleep(1.1)
    film.full_speed("during a loan")
    s.cmd("unshare", share["id"])
    film.waiting()


def test_resize_on_a_hidden_screen(s):
    """An app that needs a frame to answer a configure can resize between ticks."""
    alex = OwnPage(s, "Alex")
    film = Film(s, alex)
    alex.visibility("away")
    film.waiting()
    film.listen()
    wait_for(lambda: film.heard("painted"), "the slow tick just before resizing", 1.5, interval=.01)
    s.cmd("tile", film.window, "right")
    half = alex.told["width"] // 2
    wait_for(lambda: s.windows()[film.window]["width"] == half, "the new size", .4, interval=.01)
    assert film.heard("size")
    film.full_speed("after resizing")


def test_activity_on_a_hidden_screen(s):
    """A shot, input or a new window gives a sleeping desktop time to update."""
    alex = OwnPage(s, "Alex")
    film = Film(s, alex)
    alex.visibility("away")
    for what, act in (
        ("a shot", lambda: s.cmd("shot", "window", film.window)),
        ("a shot of the page", lambda: s.cmd("shot", "audience", alex.id)),
        ("a click", lambda: alex.cmd("click", *alex.spot("film"))),
        ("a key", lambda: alex.cmd("key", "a")),
        ("a new window", lambda: film.new("other", "size=120x90")),
    ):
        film.waiting()
        act()
        film.full_speed("after " + what)
        time.sleep(.65)  # Let the second at full speed expire before the next action.
        if what == "a shot":
            times = film.times()
            assert sum(700 <= (t - times[0]) % (1 << 32) < 1000 for t in times) >= 5, times


def test_a_picture_of_a_desktop_by_itself(s):
    """Two agents work on desktops out of sight, and a person on the screen. What one of
    them does makes nobody else's picture out of date, unless something comes to be
    there, or goes from there."""
    s.cmd("move", 1, 300, 300)
    s.cmd("desktop-name", "HEADLESS-1", 4, text="Far away")  # (wider than a number, in the bar)
    (one, first), (two, second) = lend(s, "one"), lend(s, "two")
    at = {first: one["cursor"], second: two["cursor"]}
    for desktop, agent in ((2, first), (3, second)):
        agent.cmd("desktop", at[agent], desktop)
        agent.cmd("move", at[agent], 900, 500)

    def opened(agent, cursor, title):
        before = set(s.windows())
        assert agent.cmd("spawn", cursor, text=f"foot -T {title} -W 30x8 -e cat")["ok"]
        new = wait_for(lambda: set(s.windows()) - before, title).pop()
        time.sleep(0.3)
        return new
    look = lambda agent: agent.cmd("shot", "cursor", at[agent])["frame"]
    press = lambda agent, frame, y: agent.raw(f"guard frame={frame} click {at[agent]} {1300 if y > 30 else 2} {y}")
    good = lambda agent, frame: press(agent, frame, 700)["ok"]
    bar = lambda agent, frame: press(agent, frame, 14)["ok"]  # (beside the first button)
    a = opened(first, at[first], "a")
    opened(second, at[second], "aside")
    frame = look(first)
    assert ".d2-" in frame, frame
    # The other one opens its launcher and a window, moves that and closes it; and so
    # does the person.
    for agent, cursor in ((second, at[second]), (s, 1)):
        agent.cmd("launcher", cursor, "open")
        agent.cmd("launcher", cursor, "close")
        w = opened(agent, cursor, "w")
        agent.cmd("tile", w, "left")
        agent.cmd("minimize", w)
        agent.cmd("focus", cursor, w)
        agent.cmd("close", w)
        wait_for(lambda: w not in s.windows(), "it to be closed")
        time.sleep(0.2)
        assert good(first, frame) and bar(first, frame), (agent is s, frame, look(first))
    # Something comes to it, from another one out of sight and from the screen; and goes.
    for agent, cursor in ((second, at[second]), (s, 1)):
        w = opened(agent, cursor, "w")
        frame, theirs = look(first), look(second)
        s.cmd("send", w, "desktop", 2)
        assert not good(first, frame) and good(second, theirs) == (agent is s)
        frame, theirs = look(first), look(second)
        s.cmd("send", w, "desktop", 3)
        assert not good(first, frame) and not good(second, theirs)
        s.cmd("close", w)
        wait_for(lambda: w not in s.windows(), "it to be closed")
    # Its own, as ever.
    for change in (lambda: first.cmd("tile", a, "left"), lambda: first.cmd("minimize", a),
                   lambda: first.cmd("focus", at[first], a), lambda: first.cmd("launcher", at[first], "open")):
        time.sleep(0.4)  # (until its program has done what it was last asked)
        frame = look(first)
        assert good(first, frame)
        frame = look(first)
        change()
        assert not good(first, frame), frame
    first.cmd("launcher", at[first], "close")
    # And on the screen, to somebody who is there: nothing of the others' is. (That one
    # of them is elsewhere for a while is only said in the bar.)
    three, third = lend(s, "three")
    at[third] = three["cursor"]
    third.cmd("move", at[third], 1300, 700)
    time.sleep(0.4)
    seen, frame = look(third), look(first)
    assert ".d" not in seen, seen
    w = opened(second, at[second], "w")
    second.cmd("tile", w, "right")
    second.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "it to be closed")
    time.sleep(0.2)
    assert good(third, seen) and bar(third, seen) and good(first, frame), (seen, look(third), frame, look(first))
    second.cmd("desktop", at[second], 4)
    time.sleep(0.2)
    assert good(third, seen) and good(first, frame), (seen, look(third), frame, look(first))
    told = press(third, seen, 14)
    assert refused(told, "stale_ref") and not told["dispatched"] and "in the bar" in told["error"], told
    second.cmd("desktop", at[second], 3)
    # What there is to press in the bar is somewhere else, or is something else: a
    # window that nobody sees goes from one to the other, a desktop has a longer name.
    # That is nothing to a click on anything else.
    b, c = opened(first, at[first], "b"), opened(second, at[second], "c")
    first.cmd("minimize", a)
    time.sleep(0.4)
    seen, frame, theirs = look(third), look(first), look(second)
    s.cmd("send", a, "desktop", 3)
    time.sleep(0.2)
    assert [bar(third, seen), bar(first, frame), bar(second, theirs)] == [True, False, False]
    told = first.raw(f"guard frame={frame} drag {at[first]} 1300 700 2 14")  # (nor is it let go of there)
    assert refused(told, "stale_ref") and "in the bar" in told["error"], told
    assert good(third, seen) and good(first, frame) and good(second, theirs)
    s.cmd("send", a, "desktop", 2)
    for change, same in ((lambda: s.cmd("cursor-color", 1, "#123456"), True),  # (how it looks is another matter)
                         (lambda: s.cmd("desktop-name", "HEADLESS-1", 1, text="A name that is longer"), False),
                         (lambda: s.cmd("desktop-add", "HEADLESS-1"), False),
                         (lambda: s.cmd("desktop", 1, 4), False), (lambda: s.cmd("desktop", 1, 1), False)):
        time.sleep(0.4)
        frame = look(first)
        change()
        time.sleep(0.4)
        assert good(first, frame) and bar(first, frame) == same, (frame, look(first))
    # The numbers are not used again: not for one that is put away, and is back.
    first.cmd("desktop", at[first], 4)
    frame = look(first)
    first.cmd("desktop", at[first], 5)  # (nothing is on either)
    first.cmd("desktop", at[first], 4)
    assert not good(first, frame) and good(first, look(first))
    # Its screen is as big as it was no more, with nothing on it that has to move.
    frame = look(first)
    s.cmd("output", "HEADLESS-1", "scale", 1.25)
    time.sleep(0.3)
    assert not good(first, frame)
    s.alive()


def test_a_picture_from_a_moment_ago(s):
    """What an agent presses is what was in its picture, also when that has changed in the
    same moment, on the screen beside it, or because its pointer came there."""
    s.cmd("move", 1, 700, 500)
    out = "HEADLESS-1"
    for n, name in ((2, "Work"), (3, "Work")):
        s.cmd("desktop-name", out, n, text=name)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    look = lambda: agent.cmd("shot", "cursor", cid)["frame"]
    stale = lambda told, about, begun=False: refused(told, "stale_ref") and (told["about"], told["dispatched"]) == (about, begun)
    where = lambda: s.cursors()[cid].get("desktop", 1)

    def button(kind, number):
        time.sleep(0.3)
        it = next(i for i in s.cmd("panel")["items"] if (i["kind"], i["id"]) == (kind, number))
        return f"{it['x'] + it['width'] // 2} {it['y'] + it['height'] // 2}"

    # The desktops get other numbers before anything is drawn of that; or they do, and
    # it looks as it did.
    at = button("desktop", 2)
    frame = look()
    told = at_once(s, share, f"desktop-add {out} 1 Inserted", f"guard frame={frame} click {cid} {at}")
    assert stale(told, "bar"), told
    s.cmd("desktop-remove", out, 2)
    at = button("desktop", 2)
    frame = look()
    told = at_once(s, share, f"desktop-remove {out} 2", f"desktop-add {out} 2 Work",
                   f"guard frame={frame} click {cid} {at}")
    assert stale(told, "bar"), told
    assert button("desktop", 2) == at
    # A window that is put away goes to another desktop, and its button to another bar.
    app = Told(s, 1)
    w = app.new("away")
    s.cmd("minimize", w)
    at = button("window", w)
    frame = look()
    told = at_once(s, share, f"send {w} desktop 2", f"guard frame={frame} click {cid} {at}")
    assert refused(told, "stale_ref") and s.windows()[w]["minimized"], told

    # The bar comes out from the edge as the pointer gets there: it was not in the picture.
    full = app.new("full")
    s.cmd("window-open", full, cid, "on")
    s.cmd("fullscreen", full, "on")
    time.sleep(0.4)
    assert agent.cmd("desktop", cid, s.windows()[full]["desktop"])["ok"]
    agent.cmd("move", cid, 700, 400)
    time.sleep(0.3)
    frame = look()
    told = agent.raw(f"guard frame={frame} click {cid} 20 0")
    assert stale(told, "frame", True) and not agent.cmd("me")["launcher"], told
    frame = look()
    assert agent.raw(f"guard frame={frame} click {cid} 20 10")["ok"] and agent.cmd("me")["launcher"]
    agent.cmd("launcher", cid, "close")
    frame = look()  # (to go away from there is not to be taken for something new)
    assert agent.raw(f"guard frame={frame} click {cid} 700 400")["ok"]
    s.cmd("fullscreen", full, "off")

    # A picture is good for its own screen. What is over the edge of one is on the other.
    second = s.cmd("output-add", "800x600")["name"]
    box = next(o for o in s.cmd("outputs")["outputs"] if o["name"] == second)
    x, y = box["x"] + 400, box["y"] + 300
    s.cmd("desktop", 1, 1)
    agent.cmd("desktop", cid, 1)
    time.sleep(0.4)
    shot = lambda name: agent.cmd("shot", "screen", name)["frame"]
    first, other = shot(out), shot(second)
    told = agent.raw(f"guard frame={first} click {cid} {x} {y}")
    assert stale(told, "frame") and "another screen" in told["error"], told
    assert agent.raw(f"guard frame={other} click {cid} {x} {y}")["ok"]
    agent.cmd("move", cid, 700, 400)
    s.cmd("move", 1, 700, 500)
    over = s.terminal(1, os.path.join(s.dir, "over.txt"))["id"]
    w = s.windows()[over]
    s.cmd("drag", 1, w["x"] + 60, w["y"] + 10, box["x"] - 60, 300)
    w = s.windows()[over]
    assert w["output"] == out and w["x"] < box["x"] < w["x"] + w["width"], (w, box)
    time.sleep(0.4)
    other = shot(second)
    s.cmd("close", over)
    wait_for(lambda: over not in s.windows(), "it to be closed")
    assert stale(agent.raw(f"guard frame={other} click {cid} {x} {y}"), "frame")

    # And where its keys go is said together with the name for that.
    agent.cmd("focus", cid, "none")
    assert agent.cmd("me")["keys_to"] == "nothing"
    mine = Told(s, cid, agent=agent).new("mine")
    me = agent.cmd("me")
    assert (me["keys_to"], me["cursor"]["focus"]) == ("window", mine), me
    agent.cmd("launcher", cid, "open")
    assert agent.cmd("me")["keys_to"] == "launcher"
    assert stale(agent.raw(f"guard focus={me['focus_ref']} type {cid} x"), "focus")
    s.alive()


def test_view_to_nothing(s):
    """The view goes to no window that this cursor is not to know of."""
    w = s.spawn_window(1, "foot -T secret -w 420x300 -e cat")["id"]
    s.cmd("desktop-infinite", screen_name(s), 2, "on")
    s.cmd("send", w, "desktop", 2)
    share, agent = lend(s, "windows=all", "Helper")
    cid = share["cursor"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    reply = agent.cmd("view", cid, "to", w)
    assert reply["ok"], reply
    level(s, cid, "window", w, "nothing")
    assert not agent.cmd("view", cid, "to", w)["ok"]


def steepest(picture, box):
    """The most that two points side by side in there differ by: in a picture that has
    been made larger, it takes several to get from one colour to the other."""
    x, y, w, h = [int(n) for n in box]
    grey = picture.convert("L")
    return max(abs(grey.getpixel((i, j)) - grey.getpixel((i + 1, j)))
               for j in range(y, y + h) for i in range(x, x + w - 1))


def test_titles_are_as_sharp_as_the_screen(s):
    """On a sharp screen of somebody's own, what qoo draws at a window and what follows
    a pointer has as many points as that screen. Everywhere else it is as it was."""
    s.cmd("move", 1, 700, 450)
    names = os.path.join(s.dir, "names")
    os.mkfifo(names)
    # (Whoever reads may open it again before whoever wrote has closed it, and find nothing.)
    a = s.spawn_window(1, f"foot -T Notes -w 460x260 sh -c 'while [ -p {names} ]; do read n < {names} && printf \"\\033]2;%s\\007\" \"$n\"; done'")["id"]

    def call(name):
        with open(names, "w") as f:
            f.write(name + "\n")
        wait_for(lambda: s.windows()[a]["title"] == name, "its title to change")
    kim = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    w = s.windows()[a]
    s.cmd("move", 1, 1580, 880)
    s.cmd("move", kim, w["x"] + 60, w["y"] + 80)
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    alex.cmd("move", 200, 700)
    wait_for(lambda: in_picture(alex, "Notes")[2] > 350, "Notes up close", timeout=0.8)
    x, y, w, h = in_picture(alex, "Notes")
    zoom = w / s.windows()[a]["width"]
    assert w > 350 and 0.75 < zoom < 1, (x, y, w, h)
    px, py = x + 60 * zoom, y + 80 * zoom
    parts = {"title": (x + 8, y + 6, 90, 24 * zoom), "buttons": (x + w - 100 * zoom, y + 6, 90 * zoom, 22 * zoom),
             "name": (px + 18, py + 29, 26, 10), "pointer": (px - 1, py - 1, 14, 18), "own": (194, 690, 16, 24)}

    def sharp(dense):
        s.cmd("audience", alex.id, "size", f"390x750@{dense}")

        def resized():
            seen = alex.picture()
            if seen.size == (390 * dense, 750 * dense):
                return seen
        seen = wait_for(resized, f"a picture at {dense}x", timeout=0.8)
        assert seen.size == (390 * dense, 750 * dense)
        return seen, {n: steepest(seen, [v * dense for v in box]) for n, box in parts.items()}
    from PIL import Image, ImageChops

    def main():
        settled(s)
        with Image.open(s.screenshot("titles")) as image:
            return image.convert("RGB").crop((0, 34, *image.size))  # (without the clock)
    before = main()
    plain, once = sharp(1)
    assert min(once.values()) > 60, once
    for dense in (3, 2):
        _, fine = sharp(dense)
        assert all(fine[n] > once[n] * 0.7 for n in parts), (dense, once, fine)
    s.cmd("audience", alex.id, "size", "390x750@3")
    # It follows what the title is, and is not there twice.
    call("WWWWWWWW")
    time.sleep(0.5)
    seen = alex.picture()
    box = [v * 3 for v in parts["title"]]
    assert steepest(seen, box) > once["title"] * 0.7
    call("Notes")
    again, _ = sharp(1)
    assert again.tobytes() == plain.tobytes()
    differs = ImageChops.difference(main(), before).getbbox()
    assert not differs, differs
    s.alive()


def test_as_sharp_as_there_is_memory_for(s):
    """Somebody whose screen is sharp comes in all the same when there is not the
    memory for a picture like that: it is as sharp as there is."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "2"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    now = lambda: [(x["width"], x["height"], x["dense"]) for x in s.cmd("audiences")["audiences"]]
    # (A letter where the name would be is the name: what is said of the size is not.)
    alex = Browser(port, "screen=own&name=SIZE&width=430&height=850&scale=3").viewer()
    assert now() == [(430, 850, 2)] and (alex.width, alex.height) == (860, 1700), now()
    assert s.cmd("audiences")["audiences"][0]["name"] == "SIZE"
    alex.s.send(1, b"size 390x700@3")
    wait_for(lambda: now() == [(390, 700, 3)], "one there is room for")
    # Somebody else comes, and there is less; and when they are gone, there is more.
    alex.s.send(1, b"size 400x700")
    wait_for(lambda: now() == [(400, 700, 1)], "a small one")
    kim = Own(s, "Kim", "1000x700")
    first = lambda: next((x["width"], x["dense"]) for x in s.cmd("audiences")["audiences"] if x["name"] == "SIZE")
    alex.s.send(1, b"size 401x700@3")
    wait_for(lambda: first() in ((401, 1), (401, 2)), "one that is less sharp")
    s.cmd("audience", kim.id, "end")
    time.sleep(0.2)
    alex.s.send(1, b"size 401x700@3")
    wait_for(lambda: first() == (401, 3), "a sharp one")
    alex.s.send(1, b"size 1440x800@2")
    wait_for(lambda: now() == [(1440, 800, 1)], "one that is only large")
    for size in ("715827883x240@3", "99999999999x240", "320x2147483647@3", "7681x240", "2561x240@3", "320x1441@3",
                 "4294967616x240", "320x240@", "320x240@2x", "x240", "320x240x2"):
        assert not s.q.cmd("audience", "new", f"screen={size}", "Much")["ok"], size
    refused = Browser(port, "screen=own&name=Robin&width=1440&height=800&scale=x")
    assert "How big" in refused.reason()
    alex.close()
    s.alive()


# Start on the public desktop so the budget measures the viewer without a home shadow.
test_as_sharp_as_there_is_memory_for.settings = "person.1=SIZE|all|#102030\nperson.2=Kim|all|#405060\n"
test_as_sharp_as_there_is_memory_for.env = {"QOO_PICTURE_MEMORY": "66"}


def test_pictures_that_were_thrown_away(s):
    """A screen gets another size, or ends: the pictures it had are gone, and
    nothing of qoo's goes on pointing at them. (That is seen where memory is
    watched. Here, that all of it still works, whatever is where they were.)"""
    s.cmd("move", 1, 400, 300)
    red_terminal(s, 1)
    for n in range(12):
        size = ("1200x760", "800x600", "1200x760", "900x500")[n % 4]
        alex = Own(s, "Alex", size)
        for other in ("640x480", size):
            s.cmd("audience", alex.id, "size", other)
            time.sleep(0.02)
        s.cmd("output", "HEADLESS-1", "mode", ("1600x900", "1280x720")[n % 2])
        assert near(alex.pixel(*alex.spot("foot", 80, 250)), RED), n
        s.cmd("audience", alex.id, "end")
    s.alive()


def test_only_what_is_new_is_sent(s, dense=1):
    """On a screen of somebody's own a letter that is typed is sent as that, and not
    as the whole window anew. And whatever happens there, what a viewer has put
    together from all of it is what there is to see."""
    from PIL import Image, ImageChops
    import random
    from run import OUT
    chance = random.Random(int(os.environ.get("QOO_TEST_SEED", 4)))
    alex = Own(s, "Alex", f"1000x700@{dense}")
    # What is behind an app that can be seen through all at once is there.
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    app.new("app")
    s.cmd("move", 1, 1500, 850)
    wait_for(lambda: near(alex.pixel(*alex.spot("app", 150, 120)), (0x33, 0x66, 0x99)), "it to be drawn")
    app.do("clear", "app")
    assert max(alex.pixel(*alex.spot("app", 150, 120))) > 30, alex.pixel(*alex.spot("app", 150, 120))
    os.kill(next(w["pid"] for w in s.windows().values()), signal.SIGTERM)
    wait_for(lambda: not s.windows(), "it to go")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-R", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    s.cmd("move", 1, 700, 420)
    big = s.cmd("spawn", 1, text="foot -o cursor.blink=no -W 110x32 sh -c 'stty -echo; cat'") and \
        wait_for(lambda: next(iter(s.windows().values()), None), "the window")
    s.cmd("move", 1, 1500, 850)
    alex.cmd("move", 20, 690)
    s.cmd("focus", 1, big["id"])
    time.sleep(0.5)
    viewer = Vnc(Guest.port)
    viewer.follow()

    def same(what):
        # (Not counting the bar, whose clock goes on; it is sent in rows of 64.)
        area = viewer.follow(below=64 * dense) / dense ** 2
        for _ in range(2):  # (or has it gone on just now? What is wrong stays wrong.)
            got = Image.frombuffer("RGB", (1000 * dense, 700 * dense), bytes(viewer.seen), "raw", "BGRX", 0, 1)
            off = ImageChops.difference(got, alex.picture()).point(lambda v: 255 if v > 2 else 0).getbbox()
            if not off:
                break
            viewer.follow()
        if off:
            got.save(os.path.join(OUT, "sent.png"))
            alex.picture().save(os.path.join(OUT, "there.png"))
        assert not off, (what, off)
        return area

    same("at first")
    for zoom in (None, 0.5, 0.83, 1.25):
        if zoom:
            alex.cmd("view", "zoom", zoom)
            same(f"zoom {zoom}")
        window = next(w for w in alex.see()["windows"])
        room = min(window["width"], 1000) * min(window["height"], 700)
        s.cmd("type", 1, text="a line\n")
        area = same(f"a line at {zoom}")
        assert 0 < area < room / 5, (zoom, area, room)
    # Drawn several times between two pictures; as sharp again, though no bigger;
    # and so that it can be seen through.
    s.cmd("move", 1, 1250, 500)
    app = Told(s, 1)
    app.new("app")
    window = next(w for w in s.windows().values() if w["title"] == "app")
    for zoom in (1, 0.7):
        alex.cmd("view", "zoom", zoom)
        alex.cmd("view", "to", window["id"])
        app.do("sharp", "app")
        same("sharp")
        assert near(alex.pixel(*alex.spot("app", -40, 100)), (0x99, 0x66, 0x33))
        for n in (1, 3, 7, 8, 9, 12, 30):
            app.do("show", "app")
            app.do("dots", "app", 1, 1)
            same("one dot")
            app.do("dots", "app", 2, n)
            same(f"{n} dots more at {zoom}")
        app.do("clear", "app")
        same("seen through")
        assert not near(alex.pixel(*alex.spot("app", 150, 150)), (0x33, 0x66, 0x99))
    os.kill(window["pid"], signal.SIGTERM)
    wait_for(lambda: len(s.windows()) == 1, "it to go")
    # Others come over it, and go; it is moved, and drawn in all the while.
    s.cmd("move", 1, 900, 500)
    small = s.spawn_window(1, "foot -o cursor.blink=no -W 40x10 sh -c 'stty -echo; cat'")["id"]
    for step in range(24 // dense):
        what = chance.choice(("type", "type", "move", "size", "view", "scroll", "two"))
        window = chance.choice((big["id"], small))
        s.cmd("focus", 1, window)
        if what == "type":
            s.cmd("type", 1, text=chance.choice(("x", "word ", "a whole line\n", "\n\n")))
        elif what in ("move", "size"):
            w = s.windows()[window]
            at = (w["x"] + 70, w["y"] + 12) if what == "move" else (w["x"] + w["width"] - 1, w["y"] + w["height"] - 1)
            if 0 < at[0] < 1600 and 40 < at[1] < 900:
                s.cmd("drag", 1, *at, chance.randrange(300, 1300), chance.randrange(200, 700))
            s.cmd("move", 1, 1500, 850)
        elif what == "view":
            alex.cmd("view", "zoom", chance.choice((0.4, 0.77, 1, 1.5)))
        elif what == "scroll":
            s.cmd("type", 1, text="\n".join(str(n) for n in range(30)) + "\n")
        elif what == "two":
            for one in (big["id"], small):
                s.cmd("focus", 1, one)
                s.cmd("type", 1, text="both ")
        same(f"step {step}: {what} {window}")
    viewer.close()
    s.alive()


def test_a_sharp_screen_too_gets_only_what_is_new(s):
    """The same with two points of the picture to each of their screen, each way."""
    test_only_what_is_new_is_sent(s, 2)


def test_copies_of_what_comes_and_goes(s):
    """Screens of people's own, and an infinite desktop from further away, show copies
    of the windows. Whatever an app does with the parts of its window, a copy is
    what the window is; and at the edge as well, where it is cut between two points."""
    from PIL import Image, ImageChops
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    under = Told(s, 1)
    under.new("under")
    s.cmd("move", 1, 640, 430)
    over = Told(s, 1)
    over.new("over")
    over.do("spot", "over", 0, 0, 300, 200, "ffffff")
    ids = {w["title"]: i for i, w in s.windows().items()}
    alex = Own(s, "Alex", "1000x700")
    s.cmd("move", 1, 1500, 850)
    alex.cmd("move", 990, 690)

    def colour(title, x, y):
        """Of that place in the app, on both."""
        w = s.windows()[ids[title]]
        c, z = w["content"], w["scale"]
        w = next(w for w in alex.see()["windows"] if w["title"] == title)
        far = alex.see()["zoom"]
        inset = (w["width"] / far - c["width"] / z) / 2, w["height"] / far - c["height"] / z
        side = (inset[0], inset[1] - inset[0])
        return s.pixel("main", int(c["x"] + x * z), int(c["y"] + y * z)), \
            alex.pixel(int(w["x"] + (side[0] + x) * far), int(w["y"] + (side[1] + y) * far))

    def shows(title, x, y, rgb, what):
        rgb = tuple(bytes.fromhex(rgb))
        try:
            wait_for(lambda: all(near(p, rgb, 6) for p in colour(title, x, y)), what, timeout=2)
        except AssertionError:
            raise AssertionError((what, rgb, colour(title, x, y))) from None

    shows("under", 20, 20, "336699", "the one below")
    shows("over", 20, 20, "ffffff", "the one above")
    # The same part, still in ARGB, stops declaring itself opaque and then starts again.
    under.do("part", "part", "under", 79, 39, 181, 121, "aa2222")
    under.do("opaque", "part")
    for zoom in (1, 0.7):
        look(s, 1, "zoom", zoom)
        alex.cmd("view", "zoom", zoom)
        shows("under", 110, 70, "aa2222", f"opaque at {zoom}")
        under.do("clear", "part")
        shows("under", 110, 70, "336699", f"seen through at {zoom}")
        under.do("opaque", "part")
        shows("under", 110, 70, "aa2222", f"opaque again at {zoom}")
    # An empty region is as good as none. A larger one covers the whole part.
    under.do("clear", "part", "empty")
    shows("under", 90, 50, "336699", "an empty region")
    under.do("opaque", "part", "oversized")
    shows("under", 90, 50, "aa2222", "a region reaching beyond it")
    shows("under", 73, 50, "336699", "outside the part but inside that region")
    # Enlarged, its rim fades into what is behind it, never into nothing (which is dark).
    def rim(zoom):
        return [p[:3] for step in range(-4, 5) for p in colour("under", 79 + step / zoom, 50)]

    under.do("opaque", "part")
    for zoom in (1.5, 2):
        for view in (lambda *words: look(s, 1, *words), lambda *words: alex.cmd("view", *words)):
            view("to", ids["under"])
            view("zoom", zoom)
        shows("under", 90, 50, "aa2222", f"enlarged {zoom} times")
        shows("under", 73, 50, "336699", f"beside it, enlarged {zoom} times")
        edge = rim(zoom)
        assert min(map(sum, edge)) >= sum(bytes.fromhex("aa2222")) - 6, (zoom, edge)
    # XRGB covers what is behind it, right up to its last pixel.
    under.do("plain", "part")
    colours = {(51, 102, 153), (170, 34, 34)}
    assert set(rim(2)) == colours
    # Also at 100% on a phone with three pixels per point.
    look(s, 1, "reset")
    s.cmd("audience", alex.id, "size", "600x360@3")
    alex.cmd("view", "to", ids["under"])
    alex.cmd("view", "zoom", 1)
    x, y = alex.spot("under", 79 + 3, 50 + 24)
    phone = alex.picture()
    assert phone.size == (1800, 1080)
    edge = [phone.getpixel((3 * x + dx, 3 * y)) for dx in range(-15, 16)]
    assert set(edge) == colours, edge
    s.cmd("audience", alex.id, "size", "1000x700")
    alex.cmd("view", "reset")
    # At an odd offset and a fractional zoom, the corner shows through even
    # though the opaque region reaches all four sides. Also with a larger buffer.
    for viewport in (False, True):
        if viewport:
            under.do("viewport", "part")
            under.do("opaque", "part")
            shows("under", 90, 50, "aa2222", "a whole buffer fitted to the part")
        under.do("opaque", "part", "partial")
        for zoom in (0.5, 0.9, 0.7):
            look(s, 1, "zoom", zoom)
            alex.cmd("view", "zoom", zoom)
            how = f"zoom={zoom}, viewport={viewport}"
            shows("under", 90, 50, "336699", f"the clear corner, {how}")
            shows("under", 110, 70, "aa2222", f"beside the corner, {how}")
    # Another part takes its place at once, and goes, while nothing else
    # in the window is drawn; and what is above stays above.
    for n in range(12):
        rgb = f"{40 + n * 16:02x}aa{200 - n * 16:02x}"
        shows("under", 110, 70, "aa2222" if not n else rgb_was, f"part {n}")
        shows("over", 20, 20, "ffffff", f"what is above it {n}")
        under.do("swap", "part", rgb)
        rgb_was = rgb
    time.sleep(1.2)  # (until nothing is going on any more)
    under.do("gone", "part")
    shows("under", 110, 70, "336699", "after it has gone")
    shows("over", 20, 20, "ffffff", "what is above it, then")
    # Cut off at the edge, at any scale: what is drawn in the last of what is seen.
    os.kill(s.windows()[ids["under"]]["pid"], signal.SIGTERM)
    wait_for(lambda: len(s.windows()) == 1, "it to go")
    # (Not in the bar, where the clock goes on.)
    below = lambda: alex.picture().crop((0, 40, 1000, 700))
    look_at = lambda: next(w for w in alex.see()["windows"] if w["title"] == "over")
    for zoom, side in ((1.3, "right"), (1.3, "left"), (0.57, "right")):
        alex.cmd("view", "reset")
        alex.cmd("view", "to", ids["over"])
        alex.cmd("view", "zoom", zoom)
        alex.cmd("view", "pan", look_at()["x"] + (-820 if side == "right" else 150), 0)
        for step in range(2):
            alex.cmd("view", "pan", -1, 0)
            x = look_at()["x"]
            edge = int((1000 - x if side == "right" else -x) / zoom - 3)  # (less the frame)
            over.do("plain", "over")
            for n in range(-1, 2):
                # (A few pictures with little in them: after one that is new all over,
                # what is painted next is so too.)
                for k in range(5):
                    over.do("spot", "over", 150, 90 + k, 4, 1, f"{(edge * 5 + n * 40) % 255:02x}0000", "frame")
                over.do("spot", "over", edge + n, 0, 1, 200, ("ffff00", "00ffff")[n % 2], "frame")
                got = below()
                alex.cmd("view", "pan", 0, 30)  # (and so this is)
                alex.cmd("view", "pan", 0, -30)
                off = ImageChops.difference(got, below()).point(lambda v: 255 if v > 2 else 0).getbbox()
                assert not off, (zoom, side, x, edge + n, off)
    # And on a screen with twice as many points, close by: where what is seen of it
    # ends late within a point of the app.
    s.cmd("output", "HEADLESS-1", "scale", 2)
    for zoom in (1.87, 1.94):
        look(s, 1, "reset")
        look(s, 1, "to", ids["over"])
        s.cmd("move", 1, 30, 430)
        look(s, 1, "zoom", zoom)
        look(s, 1, "pan", s.windows()[ids["over"]]["x"] - 690, 0)
        w = s.windows()[ids["over"]]
        c = w["content"]
        edge, row = int((800 - c["x"]) / w["scale"]), 2 * (c["y"] + c["height"] // 2)

        def end():
            with Image.open(s.screenshot("end")) as image:
                return [image.convert("RGB").getpixel((x, row)) for x in range(1590, 1600)]
        assert 0 < edge < 100, (zoom, w)
        over.do("plain", "over")
        for n in (-1, 0):
            for k in range(5):
                over.do("spot", "over", 6, 90 + k, 4, 1, f"{(edge * 5 + n * 40) % 255:02x}0000", "frame")
            over.do("spot", "over", edge + n, 0, 1, 200, ("ffff00", "00ffff")[n % 2], "frame")
            got = end()
            look(s, 1, "pan", 0, 30)
            look(s, 1, "pan", 0, -30)
            assert got == end(), (zoom, edge + n, got, end())
    s.alive()


def test_how_many_there_are_is_not_told(s):
    """A window that is not there for somebody makes no difference in their bar: not in how
    many are listed or counted, nor at the name of its desktop."""
    from PIL import ImageChops
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    phone, wide = Own(s, "Ben", "390x700"), Own(s, "Ana", "1000x700")
    for n in range(9):
        app.new(f"w{n}")
    for one in (phone, wide):
        one.cmd("move", 200, 650)

    def bar(one):
        """(Without the clock.)"""
        time.sleep(0.3)
        p = one.picture()
        return p.crop((0, 0, p.width - (150 if one is wide else 60), 36 * one.dense))

    def told(one):
        return [(i["kind"], i["id"], i["x"], i["width"]) for i in s.cmd("panel", one.cursor)["items"] if i["kind"] != "clock"]
    before = {one: (bar(one), told(one), len(one.see()["windows"])) for one in (phone, wide)}
    assert any(i[0] == "windows" for i in before[phone][1]) and any(i[0] == "windows" for i in before[wide][1]), before
    hidden, other = app.new("hidden"), app.new("elsewhere")
    s.cmd("send", other, "desktop", 2)
    for w in (hidden, other):
        s.cmd("person", "everyone", "window", w, "nothing")
    for one in (phone, wide):
        picture, items, count = before[one]
        assert told(one) == items and len(one.see()["windows"]) == count
        assert not ImageChops.difference(picture, bar(one)).getbbox(), one.told
        s.cmd("person", one.who, "window", hidden, "see")  # (and this is how it would be)
        assert len(one.see()["windows"]) == count + 1
        assert ImageChops.difference(picture, bar(one)).getbbox(), "one more is not counted"
    s.alive()


def test_two_viewers_miss_nothing(s):
    """Only what is new goes to a viewer. Two of them at one screen, one of which comes
    later and is slow, have the same picture in the end as somebody who asks for all
    of it; and so they do when the screen has had another size."""
    import random
    from PIL import Image, ImageChops
    dice = random.Random(7)
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1000, 500)
    app.new("two")
    ids = {w["title"]: n for n, w in s.windows().items()}
    alex = Own(s, "Alex", "500x400")

    def same(viewer, what):
        viewer.follow(quiet=0.5)
        less = (0, 34 * alex.now()["dense"], viewer.width, viewer.height)  # (without the clock)
        seen = Image.frombytes("RGB", (viewer.width, viewer.height), bytes(viewer.seen), "raw", "BGRX")
        differs = ImageChops.difference(seen.crop(less), alex.picture().crop(less)).getbbox()
        assert not differs, (what, differs)
    for size, times in (("500x400", 60), ("390x500@2", 40)):
        s.cmd("audience", alex.id, "size", size)
        time.sleep(0.4)
        first, second = watched(s, alex), None
        for n in range(times):
            what = dice.randrange(6)
            if what < 3:
                alex.cmd("move", dice.randrange(390), dice.randrange(40, 400))
            elif what < 5:
                app.do("spot", dice.choice(["one", "two"]), dice.randrange(200), dice.randrange(150),
                       dice.randrange(1, 60), dice.randrange(1, 40), "%06x" % dice.randrange(1 << 24), "frame")
            else:
                s.cmd("focus", 1, ids[dice.choice(["one", "two"])])
            if n == times // 3:
                second = watched(s, alex)
            if n % 4 == 0:
                first.follow(quiet=0.02)
        alex.cmd("move", 5, 395)
        for viewer in (first, second):
            same(viewer, (size, viewer is first))
        app.do("plain", "one")
        app.do("plain", "two")
        # One small thing at a time: each buffer there is has missed the one before.
        for n in range(8):
            app.do("spot", "one", 20 * n, 30, 9, 9, "ffffff", "frame")
            first.follow(quiet=0.06)
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "small"))
            if size == "500x400":
                viewer.close()
    # Both go on looking while it gets smaller, larger and sharper; each time with
    # something new at the side of it that they have not been sent.
    for size in ("330x260@2", "660x520", "500x400@2", "501x401", "390x500@2"):
        w, h, dense = (int(n) for n in re.fullmatch(r"(\d+)x(\d+)@?(\d?)", size + ("" if "@" in size else "@1")).groups())
        now = alex.now()
        # (Both in one go: what is under the pointer is on neither side of the change.)
        s.q.sock.sendall(f"move {alex.cursor} {now['width'] - 20} {now['height'] - 20}\n"
                         f"audience {alex.id} size {size}\n".encode())
        assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2)), size
        for viewer in (first, second):
            same(viewer, (size, viewer is first))
            assert (viewer.width, viewer.height) == (w * dense, h * dense), (size, viewer.width, viewer.height)
        alex.cmd("move", 5, 200)
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "after"))
        app.do("spot", "two", 0, 0, 300, 200, "%06x" % dice.randrange(1 << 24), "frame")
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "and an app"))
    s.alive()


def sleeping_film(s):
    page = OwnPage(s, "Alex")
    film = Film(s, page)
    time.sleep(1.1)  # opening the window let it draw at full speed for a second
    page.visibility("away")
    film.waiting()
    film.listen()
    wait_for(lambda: film.heard("painted"), "a sleeping tick", 1.5, interval=.005)
    time.sleep(.025)  # Let the next frame request reach qoo.
    film.listen()
    return page, film


def test_away_again_while_waking(s):
    page, film = sleeping_film(s)

    def tell(state):
        return s.cmd("audience", page.id, "viewer", page.name, state)

    # Put both in one write so no extra frame slips between the two.
    who = f"audience {page.id} viewer {page.name}"
    s.q.sock.sendall(f"{who} front\n{who} away\n".encode())
    front, away = (json.loads(s.q.file.readline()) for _ in range(2))
    assert front.get("waking") and away["ok"] and not away.get("waking")
    assert page.now()["sleeping"]
    time.sleep(.15)
    assert len(film.heard("painted")) == 1, film.times()
    assert tell("front").get("waking")
    wait_for(lambda: not tell("ready").get("waking"), "the new wait to end")
    film.full_speed("after a second return")


def test_lock_while_waking(s):
    page, film = sleeping_film(s)
    assert s.cmd("audience", page.id, "viewer", page.name, "front").get("waking")
    assert s.cmd("lock")["locked"]
    for state in ("ready", "away", "front"):
        assert not s.cmd("audience", page.id, "viewer", page.name, state).get("waking")
    assert not page.see()["windows"]


test_lock_while_waking.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_two_viewers_waking(s):
    page, film = sleeping_film(s)
    other = "qoo-viewer-" + os.urandom(12).hex()
    second = Wire(page.told["socket"], other)

    def tell(name, state):
        return s.cmd("audience", page.id, "viewer", name, state)

    tell(other, "away")
    film.waiting()
    assert tell(page.name, "front").get("waking")
    assert not tell(other, "front").get("waking")
    page.viewer.line.close()
    wait_for(lambda: page.now()["watching"] == 1, "the first viewer to leave")
    assert not page.now()["sleeping"]
    film.full_speed("for the second viewer")
    second.line.close()
    wait_for(lambda: page.now()["sleeping"], "both viewers to be gone")


def test_away_before_the_first_picture(s):
    """The keeper can hide a new viewer before the first Wayland round trip."""
    page, film = sleeping_film(s)
    name = "qoo-viewer-" + os.urandom(12).hex()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
        line.bind("\0" + name)
        line.connect(page.told["socket"])
        wait_for(lambda: page.now()["watching"] == 2, "the new viewer", interval=.001)
        assert not s.cmd("audience", page.id, "viewer", name, "away").get("waking")
        assert page.now()["sleeping"]
    wait_for(lambda: page.now()["watching"] == 1, "the new viewer to leave")
    page.visibility("front")
    film.full_speed("after the new viewer left")


def test_waking_on_a_zoomed_monitor(s):
    """Somebody else can see the app on a monitor, even when it is a scaled copy."""
    page = OwnPage(s, "Alex")
    s.cmd("person", page.who, "level", "all")
    page.cmd("desktop", 1)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("view", 1, "zoom", .8)
    film = Film(s, page)
    time.sleep(1.1)
    page.visibility("away")
    film.full_speed("on the monitor")
    assert not s.cmd("audience", page.id, "viewer", page.name, "front").get("waking")
