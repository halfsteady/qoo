#!/usr/bin/env python3
"""Tests of qoo-mac: Mac windows in a headless qoo, from a pretend Mac.

Run with ./dev mac test [NAME...]. They use the helpers of qoo's own tests.
"""
import base64
import functools
import hashlib
import http.client
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tests"))

from PIL import Image

import fakemac
import h264
import run
from cases import cliplink, handoff
from run import wait_for

run.OUT = os.path.join(HERE, "out")
BIN = os.environ.get("QOO_MAC_BIN", os.path.join(run.ROOT, "build-mac", "qoo-mac"))
BLUE, GREEN, RED, WHITE = (40, 70, 200), (60, 160, 90), (200, 60, 50), (250, 250, 250)


def start(s, *options):
    """A pretend Mac with two apps, and qoo-mac connected to it."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = getattr(s, "macs", []) + [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.app(2, "com.example.Browser", "Browser")
    connect(s, mac, *options)
    wait_for(lambda: mac.said("show") or s.viewer.poll() is not None, "qoo-mac to connect")
    assert s.viewer.poll() is None, run.read(s.mac_log)
    return mac


def connect(s, mac, *options, viewer=None):
    s.mac_log = os.path.join(run.OUT, f"{s.name}-qoo-mac.log")
    with open(s.mac_log, "w") as log:
        s.viewer = subprocess.Popen([viewer or BIN, "--socket", mac.path, *options], env=s.env,
                                    stdout=log, stderr=subprocess.STDOUT)
    s.helpers.append(s.viewer)


def opened(s, mac, id, app, **about):
    """A new window on the Mac, and the same one in qoo."""
    before = set(s.windows())
    w = mac.window(id, app, **about)
    new = wait_for(lambda: set(s.windows()) - before, f"{about.get('title')} to open")
    w.here = new.pop()
    wait_for(lambda: mac.said("shown", id), "its picture to be seen")
    return w


def content(s, w):
    c = s.windows()[w.here]["content"]
    return c["x"], c["y"], c["width"], c["height"]


def frame(s, w):
    """The colour of the frame round it. It goes up to the round corners of a window, too."""
    x, y, _, height = content(s, w)
    return s.pixel("frame", x - 2, y + height // 2)


def round_frame(s, label, w, app, behind, coarse=False):
    """The frame goes along the corners of a window, however round they are. From outside
    of it inwards there is what is behind the window, then the line and its lining, then the
    window; and what is behind it nowhere again. (Over the first corner lies the pointer.)
    `coarse`: its picture is so much smaller than the window that the corner of that is a
    blur, a little of which is seen on the other side of the line as well."""
    x, y, width, height = content(s, w)
    with Image.open(s.screenshot(label)) as shot:
        rgb = shot.convert("RGB")
    line, lining = (rgb.getpixel((x - at, y + height // 2)) for at in (3, 1))
    assert not near(line, behind, 40) and not near(line, app, 40), (line, behind, app)

    def mixed(at, *of):
        """Is it one of these, or something between them?"""
        shares = [(i / 20, k / 20) for i in range(21) for k in range(21 - i if len(of) > 2 else 1)]
        return any(near(at, [of[0][c] * i + (of[2][c] * k if k else 0) + of[1][c] * (1 - i - k) for c in range(3)], 14)
                   for i, k in shares)
    for right, bottom in (1, 1), (1, 0), (0, 1):
        way = [rgb.getpixel((x + width + 2 - i if right else x - 3 + i, y + height + 2 - i if bottom else y - 3 + i))
               for i in range(32)]
        there = min(range(16), key=lambda i: sum(abs(p - q) for p, q in zip(way[i], line)))
        assert near(way[there], line, 80), f"{label}: no line at {right, bottom}: {way}"
        for i, at in enumerate(way):
            assert mixed(at, *((line, lining, app) if i >= there else (behind, line, app) if coarse else (behind, line))), (
                f"{label}: {at} at {i} from the corner {right, bottom}, the line {line} is at {there}, its lining is {lining}: {way}")
        assert near(way[-1], app, 8), (label, way)


def near(a, b, by=4):
    return all(abs(x - y) <= by for x, y in zip(a, b))


def colour(s, label, x, y, want):
    """That pixel gets this colour, give or take what video does to it."""
    def right():
        s.last = s.pixel(label, x, y)
        return near(s.last, want)
    try:
        wait_for(right, "", 5)
    except AssertionError:
        raise AssertionError(f"{label}: ({x}, {y}) is {s.last}, not {want}")


def test_mac_windows_are_windows(s):
    """They open, have the Mac's title, size and picture, and close."""
    mac = start(s)
    assert mac.hello["version"] == (1, 0) and mac.hello["codecs"] == [1], mac.hello
    notes = opened(s, mac, 11, 1, title="Shopping", w=500, h=320, color=BLUE)
    here = s.windows()[notes.here]
    assert here["title"] == "Shopping" and here["app_id"] == "com.example.Notes", here
    x, y, w, h = content(s, notes)
    assert (w, h) == (500, 320), here
    # (Its frame has round corners, also where the window has none: those of the window are
    # under them. From three points in it is all there.)
    for px, py in ((3, 3), (w - 4, 3), (3, h - 4), (w - 4, h - 4), (w // 2, 0), (w // 2, h - 1),
                   (0, h // 2), (w - 1, h // 2)):
        colour(s, "open", x + px, y + py, BLUE)
    # The Mac window brings a title bar, so qoo's frame has none.
    assert here["height"] - h < 12, here
    mac.change(notes, title="Shopping, edited", color=RED)
    wait_for(lambda: s.windows()[notes.here]["title"] == "Shopping, edited", "the new title")
    colour(s, "changed", x + 30, y + 30, RED)
    # Closing asks the Mac; the window goes when the Mac says so.
    mac.on["close"] = lambda w, m: None
    s.cmd("close", notes.here)
    wait_for(lambda: mac.said("close", 11), "the Mac to be asked")
    time.sleep(0.2)
    assert notes.here in s.windows(), "it closed though the Mac did not say so"
    mac.gone(notes)
    wait_for(lambda: notes.here not in s.windows(), "it to go")
    assert s.viewer.poll() is None


def test_mac_every_change_is_seen(s):
    """What the Mac drew last is what is on the screen, however often and
    however fast it changes."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=300, h=200, color=WHITE)
    x, y, _, _ = content(s, w)
    for i in range(12):
        shade = (20 * i + 10, 200 - 15 * i, 60 + 12 * (i % 5))
        with mac.lock:  # a burst: most of these are never shown
            for step in range(i % 5):
                w.waiting = 0
                mac.change(w, color=(250, 0, 250))
            w.waiting = 0
            mac.change(w, color=shade)
        wait_for(lambda: not w.changed and not w.waiting, "the last picture to be seen")
        colour(s, f"change-{i % 2}", x + 9, y + 9, shade)


def test_mac_two_cursors_two_apps(s):
    """The point of it: two cursors type into two Mac apps at once, and to
    the Mac neither app ever loses its focus."""
    mac = start(s)
    agent = s.new_cursor("agent")
    a = opened(s, mac, 11, 1, title="A", w=500, h=300)
    b = opened(s, mac, 21, 2, title="B", w=500, h=300)
    s.cmd("tile", a.here, "left")
    s.cmd("tile", b.here, "right")
    wait_for(lambda: a.w == b.w and a.h > 700, "both to have their halves")
    s.click_window(1, a.here)
    s.click_window(agent, b.here)
    wait_for(lambda: mac.said("focus", 11, on=1) and mac.said("focus", 21, on=1), "both focuses")
    before = len(mac.said("focus"))
    words = {1: "thequickbrownfox", agent: "JUMPSOVERTHEDOG"}

    together = threading.Barrier(len(words), timeout=5)
    pairs = min(map(len, words.values()))

    def typing(cursor):
        q = run.qooctl.Qoo(s.env["QOO_SOCKET"])
        for i, letter in enumerate(words[cursor]):
            if i < pairs:
                together.wait()
            assert q.cmd("type", cursor, text=letter)["ok"]
    threads = [threading.Thread(target=typing, args=(c,)) for c in words]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wait_for(lambda: a.text == words[1] and b.text == words[agent], "the words", 5)
    assert len(mac.said("focus")) == before, mac.said("focus")[before:]
    order = [m["id"] for m in mac.said("key", down=1)]
    assert sum(x != y for x, y in zip(order, order[1:])) > 4, "they did not type at once"


def test_mac_is_told_who_it_is(s):
    """Everything that is done in a window goes over with whose cursor did it, and whether
    that is a person or an agent: also when one takes over from the other in one window."""
    person, agent = 1, 2
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    put(s, mac, w, 100, 100)
    x, y, _, _ = content(s, w)
    who = lambda name, **like: {(m["cursor"], m["who"]) for m in mac.said(name, 11, **like)}
    s.click_window(1, w.here)
    s.type(1, "a")
    wait_for(lambda: mac.said("key", 11, down=0), "a letter")
    for name in ("focus", "motion", "button", "key"):
        assert who(name) == {(1, person)}, (name, who(name))
    share, loan = run.lend(s, "claude")
    its = share["cursor"]
    s.cmd("window-open", w.here, its, "on")
    mac.heard.clear()
    # It clicks and types in the same window: the one before lets go of it first.
    assert loan.cmd("click", its, x + 50, y + 60)["ok"]
    assert loan.cmd("type", its, text="b")["ok"]
    wait_for(lambda: mac.said("key", 11, text="b", down=0) or mac.said("key", 11, down=0), "its letter")
    assert who("button") == who("key") == {(its, agent)}, mac.heard
    assert [(m["cursor"], m["who"], m["on"]) for m in mac.said("focus", 11)] == \
        [(1, person, 0), (its, agent, 1)], mac.said("focus", 11)
    # And back again, without another window in between.
    mac.heard.clear()
    s.click_window(1, w.here)
    s.type(1, "c")
    wait_for(lambda: mac.said("key", 11, down=0), "the next letter")
    assert who("button") == who("key") == {(1, person)}, mac.heard
    # A person's own cursor counts as an agent's for as long as one has it.
    share = s.cmd("share", "1", "codex")["share"]
    loan = run.qooctl.Qoo(s.env["QOO_SOCKET"])
    assert loan.raw("as " + share["token"])["ok"]
    mac.heard.clear()
    assert loan.cmd("click", 1, x + 50, y + 60)["ok"]
    wait_for(lambda: mac.said("button", 11, down=0), "a click by it")
    assert who("button") == {(1, agent)}, mac.heard
    s.cmd("unshare", share["id"])
    mac.heard.clear()
    s.click_window(1, w.here)
    wait_for(lambda: mac.said("button", 11, down=0), "a click by hand")
    assert who("button") == {(1, person)}, mac.heard


def test_mac_window_sizes(s):
    """qoo decides; what the Mac app cannot fill is left plain, not stretched."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300, color=GREEN)
    s.cmd("tile", w.here, "left")
    x, y, width, height = wait_for(lambda: (c := content(s, w))[3] > 700 and c, "the half")
    wait_for(lambda: (w.w, w.h) == (width, height), "the Mac window to follow")
    colour(s, "tiled", x + width - 1, y + height - 1, GREEN)
    s.cmd("tile", w.here, "none")
    wait_for(lambda: (w.w, w.h) == (500, 300) == content(s, w)[2:], "its own size again")
    # One that cannot grow that far sits in the middle.
    small = opened(s, mac, 12, 1, title="Small", w=300, h=200, color=RED, most=(600, 400))
    s.cmd("tile", small.here, "right")
    x, y, width, height = wait_for(lambda: (c := content(s, small))[3] > 700 and c, "the half")
    wait_for(lambda: (small.w, small.h) == (600, 400), "the Mac window to do what it can")
    left, top = x + (width - 600) // 2, y + (height - 400) // 2
    colour(s, "small", left + 2, top + 2, RED)
    colour(s, "small", left + 597, top + 397, RED)
    colour(s, "small", left - 4, top - 4, (30, 30, 30))
    # A click counts from where the picture is.
    s.cmd("move", 1, left + 100, top + 50)
    s.cmd("button", 1, "left")
    press = wait_for(lambda: mac.said("button", 12, down=1), "the click")[-1]
    assert (press["x"], press["y"]) == (100, 50) and press["geometry"] == small.geometry, press
    # Not tiled, it is as large as the Mac has it, and no larger.
    s.cmd("tile", small.here, "none")
    wait_for(lambda: content(s, small)[2:] == (small.w, small.h), "frame and picture to agree")


def test_mac_window_full_screen(s):
    mac = start(s)
    w = opened(s, mac, 11, 1, title="Film", w=500, h=300, color=BLUE)
    mac.ask(w, fakemac.FULLSCREEN)
    wait_for(lambda: s.windows()[w.here]["fullscreen"], "full screen")
    wait_for(lambda: (w.w, w.h) == (1600, 900), "the Mac window to fill it")
    colour(s, "full", 1599, 899, BLUE)
    mac.ask(w, fakemac.LEAVE_FULLSCREEN)
    wait_for(lambda: not s.windows()[w.here]["fullscreen"], "a window again")
    wait_for(lambda: (w.w, w.h) == (500, 300), "its old size")
    mac.ask(w, fakemac.MINIMIZE)
    wait_for(lambda: s.windows()[w.here]["minimized"], "it to be put away")


def test_mac_pointer(s):
    """Clicks, drags and the wheel arrive, in the window's own places."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    x, y, _, _ = content(s, w)
    s.cmd("drag", 1, x + 50, y + 60, x + 150, y + 90)
    wait_for(lambda: mac.said("button", 11, down=0), "the end of the drag")
    down, up = mac.said("button", 11)
    assert (down["x"], down["y"], down["button"]) == (50, 60, 0), down
    assert (up["x"], up["y"]) == (150, 90), up
    between = [m for m in mac.said("motion", 11) if down["at"] < m["at"] < up["at"]]
    assert between, "the Mac did not see the way there"
    s.cmd("button", 1, "right")
    wait_for(lambda: mac.said("button", 11, button=1, down=0), "a right click")
    s.cmd("scroll", 1, 2)
    scroll = wait_for(lambda: mac.said("scroll", 11), "the wheel")[0]
    assert scroll["dy"] > 0 and scroll["dx"] == 0 and scroll["x"] == 150, scroll
    s.cmd("move", 1, 5, 890)
    wait_for(lambda: mac.said("leave", 11), "the pointer to leave")
    # The pointer looks as the app wants it.
    mac.pointer(w.instance, 9)  # (text)
    s.cmd("move", 1, x + 50, y + 60)
    time.sleep(0.3)
    assert s.viewer.poll() is None


def test_mac_draws_its_pointer(s):
    """An app's own pointer is seen in its windows, and only there; an agent's
    stays qoo's, so that people see whose it is."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300, color=WHITE)
    other = opened(s, mac, 21, 2, title="B", w=300, h=200, color=WHITE)
    put(s, mac, w, 100, 100)
    put(s, mac, other, 900, 100)
    x, y, _, _ = content(s, w)
    s.cmd("move", 1, x + 200, y + 100)
    image = Image.new("RGBA", (40, 20), (200, 60, 50, 255))
    image.paste((40, 70, 200, 255), (20, 0, 40, 20))
    image.paste((0, 0, 0, 0), (0, 10, 40, 20))
    mac.drawn_pointer(w.instance, image, (20, 5))
    wait_for(lambda: s.cursors()[1]["shape"] == "app", "its own pointer")
    colour(s, "left", x + 190, y + 100, RED)
    colour(s, "right", x + 210, y + 100, BLUE)
    colour(s, "seen-through", x + 190, y + 108, WHITE)
    # Twice as fine, as on a Mac: the same size.
    mac.drawn_pointer(w.instance, image.resize((80, 40), 0).transpose(Image.Transpose.FLIP_LEFT_RIGHT), (40, 10), 2.0)
    colour(s, "fine-left", x + 190, y + 100, BLUE)
    colour(s, "fine-right", x + 210, y + 100, RED)
    colour(s, "fine-outside", x + 225, y + 100, WHITE)
    # Pointing with its last pixel: that is still in it when it is half the size.
    mac.drawn_pointer(w.instance, Image.new("RGBA", (16, 16), (60, 160, 90, 255)), (15, 15), 2.0)
    colour(s, "last", x + 200, y + 100, GREEN)
    # Another app has its own; and this one goes back to one with a name.
    s.click_window(1, other.here)
    wait_for(lambda: s.cursors()[1]["shape"] == "default", "an arrow")
    s.cmd("move", 1, x + 200, y + 100)
    wait_for(lambda: s.cursors()[1]["shape"] == "app", "its own pointer again")
    mac.pointer(w.instance, 9)
    wait_for(lambda: s.cursors()[1]["shape"] == "text", "one for text")
    for size in (1, 512):
        mac.drawn_pointer(w.instance, Image.new("RGBA", (size, size), (60, 160, 90, 255)), (0, 0), 1.0)
        colour(s, f"size-{size}", x + 200, y + 100, GREEN)
    agent = s.cmd("share", "new", "agent")["share"]["cursor"]
    s.cmd("move", 1, 5, 890)
    s.cmd("move", agent, x + 100, y + 200)
    time.sleep(0.3)
    assert s.cursors()[agent]["shape"] not in ("app", None), s.cursors()[agent]
    # Its windows go, and with them the pointer; the next ones have none yet.
    mac.gone(w)
    wait_for(lambda: w.here not in s.windows(), "it to go")
    w = opened(s, mac, 12, 1, title="C", w=500, h=300, color=WHITE)
    x, y, _, _ = content(s, w)
    s.cmd("focus", 1, w.here)
    s.cmd("move", 1, x + 200, y + 100)
    wait_for(lambda: s.cursors()[1]["shape"] == "default", "an arrow")


def test_mac_title_bar_drag(s):
    """Dragging a Mac title bar moves the window here, and lets go there."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    mac.on["button"] = lambda w, m: m["down"] and mac.ask(w, fakemac.MOVE, m["sequence"])
    x, y, _, _ = content(s, w)
    mac.ask(w, fakemac.MOVE)  # (one that does so: until then the viewer sees to it itself)
    time.sleep(0.2)
    s.cmd("move", 1, x + 100, y + 10)
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: mac.said("button", 11, down=0), "the Mac to be let go of")
    for step in range(1, 6):
        s.cmd("move", 1, x + 100 + 20 * step, y + 10 + 10 * step)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: content(s, w)[:2] == (x + 100, y + 50), "it to have moved")
    assert len(mac.said("button", 11)) == 2, mac.said("button", 11)
    # And the next click is an ordinary one.
    mac.on.clear()
    s.cmd("button", 1, "left")
    wait_for(lambda: len(mac.said("button", 11)) == 4, "a click after it")
    # A press that is over, or another one, moves nothing.
    last = mac.said("button", 11, down=1)[-1]["sequence"]
    mac.ask(w, fakemac.MOVE, last)
    s.cmd("move", 1, x + 150, y + 70)
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: len(mac.said("button", 11)) == 5, "one more press")
    for sequence in (0, last, last + 100):
        mac.ask(w, fakemac.MOVE, sequence)
    time.sleep(0.2)
    s.cmd("move", 1, x + 300, y + 200)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: len(mac.said("button", 11)) == 6, "its end")
    assert content(s, w)[:2] == (x + 100, y + 50), "it moved with a press that was over"
    # Nor does one that is over while another button is still down.
    s.cmd("move", 1, x + 150, y + 70)
    s.cmd("button", 1, "right", "down")
    s.cmd("button", 1, "left")
    wait_for(lambda: len(mac.said("button", 11)) == 9, "three more")
    mac.ask(w, fakemac.MOVE, mac.said("button", 11, button=0, down=1)[-1]["sequence"])
    time.sleep(0.2)
    s.cmd("move", 1, x + 300, y + 200)
    s.cmd("button", 1, "right", "up")
    wait_for(lambda: len(mac.said("button", 11)) == 10, "the last to come up")
    assert content(s, w)[:2] == (x + 100, y + 50), "it moved with the wrong button"


def test_mac_title_bar_of_a_host_that_never_asks(s):
    """The first host does not say what a title bar is. Its windows are moved by the top
    of them all the same, and the Mac hears nothing of that; of a click it does."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    x, y, _, _ = content(s, w)

    def drag(dx, dy, by=(60, 40)):
        s.cmd("move", 1, x + dx, y + dy)
        s.cmd("button", 1, "left", "down")
        for step in range(1, 5):
            time.sleep(0.02)  # (80 ms in all: a quick hand)
            s.cmd("move", 1, x + dx + by[0] * step // 4, y + dy + by[1] * step // 4)
        time.sleep(0.02)
        s.cmd("button", 1, "left", "up")

    drag(100, 10)
    wait_for(lambda: content(s, w)[:2] == (x + 60, y + 40), "it to have moved")
    assert not mac.said("button", 11), mac.said("button", 11)
    # A click there, also of a hand that shakes a little, is the Mac's. So is what follows.
    x, y = x + 60, y + 40
    drag(100, 10, (3, 2))
    wait_for(lambda: len(mac.said("button", 11)) == 2, "a click")
    press, up = mac.said("button", 11)
    assert (press["down"], up["down"], press["button"]) == (1, 0, 0) and up["sequence"] > press["sequence"]
    assert content(s, w)[:2] == (x, y), "a click moved it"
    # Below the title bar everything is the Mac's.
    drag(100, 60)
    wait_for(lambda: len(mac.said("button", 11)) == 4, "a drag in the window")
    assert content(s, w)[:2] == (x, y), "it moved by what is in it"
    # Another button while that one waits: neither moves it, and only the other is told.
    s.cmd("move", 1, x + 100, y + 10)
    s.cmd("button", 1, "left", "down")
    s.cmd("button", 1, "right", "down")
    s.cmd("move", 1, x + 160, y + 20)
    s.cmd("button", 1, "right", "up")
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: len(mac.said("button", 11)) == 6, "the right one")
    assert {b["button"] for b in mac.said("button", 11)[4:]} == {1} and content(s, w)[:2] == (x, y)
    # What the Mac knows of one app's title bars says nothing of another app's.
    o = opened(s, mac, 21, 2, title="B", w=300, h=200)
    mac.ask(o, fakemac.MOVE)
    time.sleep(0.2)
    x, y, _, _ = content(s, o)
    drag(100, 10)
    wait_for(lambda: len(mac.said("button", 21)) == 2, "the Mac to hear of it")
    assert content(s, o)[:2] == (x, y), "the viewer moved what the Mac decides on"
    mac.gone(o)
    wait_for(lambda: titles(s) == ["A"], "it to go")
    x, y, _, _ = content(s, w)
    drag(100, 10)
    wait_for(lambda: content(s, w)[:2] == (x + 60, y + 40), "the first one to move as before")
    assert len(mac.said("button", 11)) == 6, mac.said("button", 11)
    s.alive()


def test_mac_window_goes_under_the_hand(s):
    """A window closes while a key and a button are down in it: the Mac is
    told to let go of both, once, and the next window starts afresh."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    s.click_window(1, w.here)
    s.cmd("button", 1, "left", "down")
    s.cmd("key", 1, "a", "down")
    wait_for(lambda: mac.said("key", 11, down=1) and len(mac.said("button", 11)) == 3, "both")
    mac.gone(w)
    wait_for(lambda: mac.said("focus", 11, on=0) and mac.said("leave", 11), "it to let go")
    assert [m["down"] for m in mac.said("button", 11)] == [1, 0, 1, 0], mac.said("button", 11)
    s.cmd("key", 1, "a", "up")
    s.cmd("button", 1, "left", "up")
    count = len(mac.said("key"))
    time.sleep(0.8)  # (longer than it takes a key to repeat)
    assert len(mac.said("key")) == count, mac.said("key")[count:]
    b = opened(s, mac, 12, 1, title="B", w=500, h=300)
    s.click_window(1, b.here)
    s.type(1, "b")
    wait_for(lambda: b.text == "b", "the next window to work")
    assert mac.said("button", 12)[0]["down"] == 1 and mac.said("key", 12)[0]["held"] == 0


def test_mac_keys(s):
    """Letters by what they mean, Command where it was put, and repeats."""
    mac = start(s, "--command", "super")
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    s.click_window(1, w.here)
    s.type(1, "aZ!é")
    wait_for(lambda: w.text == "aZ!é", f"the letters (got {w.text!r})")
    keys = {m["text"]: m for m in mac.said("key", 11, down=1) if m["text"]}
    assert (keys["a"]["key"], keys["a"]["held"]) == (0x00, 0), keys["a"]
    assert keys["Z"]["key"] == 0x06, keys["Z"]
    assert keys["!"]["key"] == 0x12 and keys["é"]["key"] == 0xffff, keys
    assert keys["é"]["letter"] == ord("é"), keys["é"]
    mac.heard.clear()
    s.cmd("key", 1, "super+c")
    c = wait_for(lambda: mac.said("key", 11, key=0x08, down=1), "Command+C")[0]
    assert c["held"] == 8 and c["letter"] == ord("c") and not c["text"], c
    assert mac.said("key", 11, key=0x37, down=1), "Command itself did not go down"
    wait_for(lambda: mac.said("key", 11, key=0x37, down=0), "Command to come up")
    s.cmd("key", 1, "shift+z")
    z = wait_for(lambda: mac.said("key", 11, key=0x06, down=1), "Shift+Z")[0]
    assert z["held"] == 1 and z["text"] == "Z", z
    s.cmd("key", 1, "ctrl+a")
    a = wait_for(lambda: mac.said("key", 11, key=0x00, down=1), "Control+A")[0]
    assert a["held"] == 2 and a["letter"] == ord("a") and not a["text"], a
    s.cmd("key", 1, "Return")
    wait_for(lambda: mac.said("key", 11, key=0x24, down=0), "Return")
    downs, ups = ({m["key"] for m in mac.said("key", 11, down=d)} for d in (1, 0))
    assert downs == ups, f"left held: {downs - ups}"
    # "Held" is what is held besides the key itself, also with two of a kind.
    mac.heard.clear()
    for key, how in (("Shift_L", "down"), ("Shift_R", "down"), ("Shift_L", "up"), ("Shift_R", "up")):
        s.cmd("key", 1, key, how)
    wait_for(lambda: len(mac.said("key", 11)) == 4, "both Shifts")
    assert [(m["key"], m["down"], m["held"]) for m in mac.said("key", 11)] == [
        (0x38, 1, 0), (0x3c, 1, 1), (0x38, 0, 1), (0x3c, 0, 0)], mac.said("key", 11)
    # More keys than fingers: what is not counted is not sent, and none stays.
    mac.heard.clear()
    many = [*"abcdefghijklmnopqrstuvwxyz0123456789", *(f"F{i}" for i in range(1, 9))]
    for key in many:
        s.cmd("key", 1, key, "down")
    for key in many:
        s.cmd("key", 1, key, "up")
    s.cmd("key", 1, "Return")
    wait_for(lambda: mac.said("key", 11, key=0x24, down=0), "Return after them")
    time.sleep(0.8)
    left = [m["key"] for m in mac.said("key", 11, down=1, repeat=0)]
    for m in mac.said("key", 11, down=0):
        left.remove(m["key"])
    assert not left and mac.said("key", 11)[-1]["key"] == 0x24, (left, mac.said("key", 11)[-1])
    # Focus goes elsewhere: the Mac is told.
    s.cmd("focus", 1, "none")
    wait_for(lambda: mac.said("focus", 11, on=0), "the focus to go")


def shortcuts(s, cursor, style):
    who = next(p["id"] for p in s.cmd("people")["people"] if p["cursor"] == cursor)
    s.cmd("person", who, "shortcuts", style)


def test_mac_keys_of_a_macs_keyboard(s):
    """Who has a Mac's shortcuts here has Command where it is on a Mac, and the Mac's app hears of
    it as of any key: what Linux apps hear instead (Control, Home) is not for it. qoo's own stay
    qoo's. What a program types is from no Mac's keyboard: there Command is where it was put."""
    COMMAND, OPTION, CONTROL, SHIFT = 8, 4, 2, 1
    mac = start(s)
    mac.app(3, "com.google.Chrome", "Chrome")
    w = opened(s, mac, 31, 3, title="A", w=500, h=300)
    x, y, width, height = content(s, w)
    me = run.Typist(s, x + width // 2, y + height // 2)
    shortcuts(s, me.cursor, "mac")
    s.click_window(me.cursor, w.here)
    me.tap("o")
    wait_for(lambda: w.text == "o" and mac.said("key", 31, letter=ord("o"), down=0), "the first letter, and that it is up again")

    def up():
        """(What comes up late would count with what is typed next.)"""
        keys = mac.said("key", 31)
        return keys and 2 * sum(m["down"] for m in keys) == len(keys)
    wait_for(up, "its key to come up")

    def told(chord):
        mac.heard.clear()
        me.tap(chord)
        me.tap("o")
        wait_for(lambda: mac.said("key", 31, letter=ord("o"), down=0), f"what comes after {chord}")
        keys = mac.said("key", 31)[:-2]
        down, back = ([m["key"] for m in keys if m["down"] == d] for d in (1, 0))
        assert sorted(down) == sorted(back), (chord, keys)
        return [(m["key"], m["letter"], m["held"]) for m in keys if m["down"] and not 0x36 <= m["key"] <= 0x3e]
    for chord, key, letter, held in (
            ("super+c", 0x08, "c", COMMAND), ("super+shift+z", 0x06, "z", COMMAND | SHIFT), ("super+1", 0x12, "1", COMMAND),
            ("super+w", 0x0d, "w", COMMAND), ("super+left", 0x7b, None, COMMAND), ("super+alt+i", 0x22, "i", COMMAND | OPTION),
            ("alt+left", 0x7b, None, OPTION), ("alt+backspace", 0x33, None, OPTION), ("ctrl+a", 0x00, "a", CONTROL)):
        heard = told(chord)
        assert heard == [(key, ord(letter) if letter else 0, held)], (chord, heard)
    me.down("super")
    wait_for(lambda: mac.said("key", 31, key=0x37, down=1), "Command itself")
    mac.heard.clear()
    s.cmd("click", me.cursor, x + 50, y + 60)
    wait_for(lambda: mac.said("button", 31, down=1, held=COMMAND), "a click with it")
    me.up("super")
    wait_for(lambda: mac.said("key", 31, key=0x37, down=0), "it to come up")
    # Command and Space is Apps, and Space is nobody's.
    mac.heard.clear()
    me.tap("super+space")
    wait_for(lambda: s.cmd("launcher", me.cursor)["launcher"], "Apps")
    me.tap("esc")
    assert not [m for m in mac.said("key", 31) if m["key"] in (0x31, 0x35)], mac.said("key", 31)
    # And now a program, as the same cursor; then they themselves again.
    mac.heard.clear()
    s.cmd("key", me.cursor, "alt+c")
    wait_for(lambda: mac.said("key", 31, letter=ord("c"), down=1, held=COMMAND), "the program's Command+C")
    wait_for(up, "its keys to come up")
    assert told("alt+left") == [(0x7b, 0, OPTION)]
    shortcuts(s, me.cursor, "qoo")
    assert told("ctrl+c") == [(0x08, ord("c"), CONTROL)]


def test_mac_as_sharp_as_the_screen(s):
    """A picture has as many pixels as the screen it is on, also once that has another scale or
    the window goes to another. With --scale it has those that were asked for."""
    out = s.cmd("outputs")["outputs"][0]["name"]
    s.cmd("output", out, "scale", 2)
    mac = start(s)
    assert mac.hello["scale"] == 2, mac.hello
    w = opened(s, mac, 11, 1, title="A", w=400, h=240, color=BLUE)
    def sharp(scale, at=w):
        wait_for(lambda: at.scale == scale and not at.waiting and at.draw().size == tuple(
            max(16, int(v * scale + 0.5) // 2 * 2) for v in (at.w, at.h)), f"{scale} pixels for each point ({at.scale})")
        assert (at.w, at.h) == (400, 240) == content(s, at)[2:], (at.w, at.h, content(s, at))
    # (Nobody asks for what it has been told of already.)
    w.scale = mac.hello["scale"]
    assert all(m["scale"] == 2 for m in mac.said("size", 11)), mac.said("size")
    for scale in 1.5, 1, 2:
        s.cmd("output", out, "scale", scale)
        sharp(scale)
    fine = [m for m in mac.said("size", 11) if m["scale"] != 2]
    assert [m["scale"] for m in fine] == [1.5, 1], fine
    s.viewer.terminate()
    s.viewer.wait(5)
    wait_for(lambda: not s.windows(), "it to go")
    mac.heard.clear()
    connect(s, mac, "--scale", "1")
    wait_for(lambda: mac.hello["scale"] == 1 and s.windows(), "the window again")
    s.cmd("output", out, "scale", 1.5)
    time.sleep(0.5)
    assert not mac.said("size"), mac.said("size")
    s.cmd("output", out, "scale", 1)


def test_mac_shows_where_one_types(s):
    """The Mac says where the next letter goes, and a line is drawn there, over
    the picture and only in the window that has the keyboard."""
    line = 10, 122, 255
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300, color=WHITE)
    other = opened(s, mac, 12, 1, title="B", w=300, h=200, color=WHITE)
    put(s, mac, w, 100, 100)
    put(s, mac, other, 900, 100)
    x, y, _, _ = content(s, w)
    s.click_window(1, w.here)
    s.cmd("move", 1, 5, 890)
    mac.caret(w, 60.4, 40, 17)
    colour(s, "there", x + 60, y + 48, line)
    colour(s, "left-of-it", x + 57, y + 48, WHITE)
    colour(s, "right-of-it", x + 63, y + 48, WHITE)
    colour(s, "above-it", x + 60, y + 37, WHITE)
    colour(s, "below-it", x + 60, y + 59, WHITE)
    # It moves, stays where it is while the picture changes, and hides nothing.
    mac.caret(w, 200, 80, 17)
    colour(s, "moved", x + 200, y + 88, line)
    colour(s, "left-behind", x + 60, y + 48, WHITE)
    mac.change(w, color=GREEN)
    colour(s, "another-picture", x + 100, y + 48, GREEN)
    colour(s, "still-there", x + 200, y + 88, line)
    mac.heard.clear()
    s.cmd("move", 1, x + 200, y + 88)
    s.cmd("button", 1, "left")
    press = wait_for(lambda: mac.said("button", 11, down=1), "a click through it")[0]
    assert (press["x"], press["y"]) == (200, 88), press
    s.cmd("move", 1, 5, 890)
    # At the very edge it is seen whole; outside of the window it is not.
    mac.caret(w, 500, 283, 17)
    colour(s, "at-the-edge", x + 499, y + 290, line)
    mac.caret(w, 200, 290, 17)
    colour(s, "not-at-the-edge", x + 499, y + 290, GREEN)
    colour(s, "half-outside", x + 200, y + 295, GREEN)
    # The keyboard goes elsewhere and comes back.
    mac.caret(w, 200, 80, 17)
    colour(s, "again", x + 200, y + 88, line)
    s.cmd("focus", 1, other.here)
    colour(s, "no-keyboard", x + 200, y + 88, GREEN)
    s.cmd("focus", 1, w.here)
    colour(s, "keyboard", x + 200, y + 88, line)
    # In another size, told before the picture of that size is here.
    old = w.geometry
    mac.held_back = True
    s.cmd("tile", w.here, "left")
    wait_for(lambda: w.geometry > old and w.h > 700, "the Mac to have made it larger")
    x, y, _, _ = content(s, w)
    mac.caret(w, 30, 20, 17)
    time.sleep(0.3)
    assert not near(s.pixel("not-yet", x + 30, y + 28), line), "it is drawn on the old picture"
    mac.held_back = False
    mac.draw(w)
    colour(s, "with-the-picture", x + 30, y + 28, line)
    mac.caret(w)
    colour(s, "gone", x + 30, y + 28, GREEN)
    # The Mac is locked: what was there means nothing afterwards.
    mac.caret(w, 30, 20, 17)
    colour(s, "before-the-lock", x + 30, y + 28, line)
    mac.status(1)
    colour(s, "locked", x + 30, y + 28, grey(GREEN))
    with mac.lock:
        mac.status(0)
        mac.draw(w)
    colour(s, "after-the-lock", x + 30, y + 28, GREEN)
    # About a window that has gone, and one that goes with its line.
    mac.caret(w, 30, 20, 17)
    colour(s, "last", x + 30, y + 28, line)
    mac.gone(w)
    mac.caret(w, 30, 20, 17)
    wait_for(lambda: w.here not in s.windows(), "it to go")
    assert s.viewer.poll() is None, run.read(s.mac_log)


def test_mac_accents(s):
    """An accent and its letter are put together here: the Mac gets the
    result, and nothing of an accent that was given up."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    s.click_window(1, w.here)
    for key in ("dead_acute", "e", "dead_acute", "Escape", "x"):
        s.cmd("key", 1, key)
    wait_for(lambda: w.text.endswith("x"), "the letters after the accent")
    assert w.text == "éx", w.text
    assert not mac.said("key", 11, key=0x35), "the Escape was for the accent"
    # Held down, it goes on as what it was put together to be.
    w.text = ""
    s.cmd("key", 1, "dead_acute")
    s.cmd("key", 1, "e", "down")
    wait_for(lambda: len(w.text) > 3, "it to repeat")
    s.cmd("key", 1, "e", "up")
    assert set(w.text) == {"é"}, w.text


test_mac_accents.env = {"XKB_DEFAULT_LAYOUT": "us", "XKB_DEFAULT_VARIANT": "intl"}


def test_mac_menus(s):
    """A menu may reach past its window, takes the keys to the app, and goes
    when something else is clicked."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=300, h=200, color=WHITE)
    x, y, _, _ = content(s, w)
    s.click_window(1, w.here)
    wait_for(lambda: mac.said("button", 11, down=0), "the click")
    menu = mac.window(12, 1, role=fakemac.MENU, parent=11, x=250, y=150, w=160, h=220,
                      color=RED, corner=8)
    wait_for(lambda: mac.said("shown", 12), "the menu")
    assert len(s.windows()) == 1, "a menu is not a window"
    colour(s, "menu", x + 250 + 155, y + 150 + 110, RED)
    colour(s, "menu", x + 250 + 80, y + 150 + 215, RED)
    # Its corners are round: there the desktop shows, or the window below it.
    assert near(s.pixel("menu", x + 250, y + 150), WHITE), "the corner is not cut out"
    sub = mac.window(13, 1, role=fakemac.MENU, parent=12, x=150, y=20, w=100, h=80, color=GREEN)
    wait_for(lambda: mac.said("shown", 13), "the menu's menu")
    colour(s, "menu", x + 250 + 150 + 50, y + 150 + 20 + 40, GREEN)
    s.cmd("move", 1, x + 250 + 40, y + 150 + 60)
    at = wait_for(lambda: mac.said("motion", 12), "the pointer in the menu")[-1]
    assert (at["x"], at["y"]) == (40, 60), at
    s.type(1, "q")
    wait_for(lambda: mac.said("key", 11, text="q"), "the key to go to the window")
    assert not mac.said("focus", 11, on=0), "the window lost its focus to its menu"
    s.cmd("move", 1, 20, 880)
    s.cmd("button", 1, "left")
    wait_for(lambda: mac.said("dismiss"), "the menus to be put away")
    wait_for(lambda: not {12, 13} & set(mac.windows) or not mac.windows.get(12), "them to go")
    assert w.here in s.windows() and s.viewer.poll() is None


def test_mac_dialogs(s):
    """A dialog is a window that belongs to another; the parent may go first."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=500, h=300)
    d = opened(s, mac, 12, 1, title="Save", w=200, h=120, role=fakemac.DIALOG, parent=11,
               can=fakemac.CLOSE)
    assert s.windows()[d.here]["title"] == "Save"
    tip = mac.window(13, 1, role=fakemac.TOOLTIP, parent=12, x=10, y=130, w=80, h=20)
    wait_for(lambda: mac.said("shown", 13), "the tooltip")
    mac.gone(w)
    wait_for(lambda: w.here not in s.windows(), "the parent to go")
    assert d.here in s.windows()
    mac.change(d, title="Saved")  # (it goes on naming the parent it had)
    wait_for(lambda: s.windows()[d.here]["title"] == "Saved", "the dialog to live on")
    mac.gone(d)
    mac.gone(tip)
    wait_for(lambda: not s.windows(), "all to go")
    # An app without windows has no connection; a new window makes a new one.
    again = opened(s, mac, 14, 1, title="Again", w=300, h=200)
    assert again.here in s.windows() and s.viewer.poll() is None


def test_mac_hidden_windows_rest(s):
    """Two pictures on their way at most, and none for a window nobody sees:
    the Mac is told, and told again when somebody looks."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="Film", w=400, h=300, color=(100, 100, 100))
    playing = threading.Event()

    def film():
        shade = 0
        while not playing.is_set():
            shade = (shade + 3) % 200
            with mac.lock:
                w.color = (shade, 100, 100)
                mac.draw(w)
            time.sleep(0.005)
    threading.Thread(target=film, daemon=True).start()
    before = w.number
    wait_for(lambda: w.number > before + 40, "the film to play")
    assert w.most_waiting == 2, w.most_waiting
    assert not mac.said("live"), mac.said("live")
    s.cmd("desktop", 1, "2")
    wait_for(lambda: mac.said("live", 11, on=0), "the Mac to know that nobody looks", 3)
    before = w.number
    time.sleep(0.5)
    assert w.number == before, f"{w.number - before} pictures for a hidden window"
    s.cmd("desktop", 1, "1")
    wait_for(lambda: mac.said("live", 11, on=1), "the Mac to know that somebody does")
    wait_for(lambda: w.number > before + 20, "the film to go on")
    assert w.most_waiting == 2, w.most_waiting
    playing.set()
    time.sleep(0.1)
    mac.change(w, color=GREEN)
    x, y, _, _ = content(s, w)
    colour(s, "last", x + 5, y + 5, GREEN)


def test_mac_hidden_window_keeps_one_picture(s):
    """Once nobody sees the window, only its current pixels are needed. A
    lock while hidden still greys them, and the next live picture replaces them."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="Rest", w=640, h=400, color=BLUE)

    def allocated():
        size = 0
        for fd in os.scandir(f"/proc/{s.viewer.pid}/fd"):
            try:
                if os.readlink(fd.path).startswith("/memfd:qoo-mac "):
                    size += os.stat(fd.path).st_blocks * 512
            except FileNotFoundError:
                pass
        return size

    page = os.sysconf("SC_PAGE_SIZE")
    picture = ((640 * 400 * 4 + page - 1) // page) * page
    s.cmd("desktop", 1, "2")
    time.sleep(0.2)
    with mac.lock:
        mac.draw(w)
        mac.draw(w)
    wait_for(lambda: not w.live, "the window to rest", 4)
    wait_for(lambda: allocated() == picture, "the extra pixels to be returned", 3)
    mac.held_back = True
    mac.status(2)
    wait_for(lambda: "asleep" in titles(s)[0], "the Mac to sleep")
    s.cmd("desktop", 1, "1")
    wait_for(lambda: w.live, "the window to be seen")
    colour(s, "asleep", *spot(s, w), grey(BLUE))
    mac.status(0)
    mac.held_back = False
    w.color = GREEN
    mac.draw(w)
    colour(s, "awake", *spot(s, w), GREEN)


def test_mac_window_lent_to_an_agent(s):
    """An agent works in a Mac app on a desktop nobody looks at, and sees
    what it does there; the person's Mac app keeps its focus meanwhile."""
    mac = start(s)
    mine = opened(s, mac, 11, 1, title="Mine", w=400, h=300, color=WHITE)
    share = s.cmd("share", "new", "helper")["share"]
    cursor, agent = share["cursor"], run.qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    w = opened(s, mac, 21, 2, title="Agent's", w=400, h=300, color=BLUE)
    s.cmd("send", w.here, "desktop", "2")
    s.cmd("desktop-use", "HEADLESS-1", "2", str(cursor), "on")  # (it may use what is there)
    s.click_window(1, mine.here)  # (a new window that nobody asked for was mine)
    wait_for(lambda: s.cursors()[1]["focus"] == mine.here, "my focus")
    wait_for(lambda: mac.said("focus", 21, on=0), "the Mac to know")
    mac.heard.clear()
    assert agent.cmd("desktop", cursor, 2)["ok"]
    assert not s.windows()[w.here]["visible"]
    x, y, _, _ = content(s, w)
    clicked = agent.raw(f"click {cursor} {x + 50} {y + 80}")
    assert clicked["ok"], (clicked, agent.cmd("windows"))
    wait_for(lambda: mac.said("button", 21, down=0), "the agent's click")
    assert agent.cmd("type", cursor, text="out of sight")["ok"]
    wait_for(lambda: w.text == "out of sight", "the agent's words")
    mac.change(w, color=GREEN)

    def seen():
        image = run.shot_image(agent.cmd("shot", "window", w.here))
        return near(image.convert("RGB").getpixel((image.width // 2, image.height - 20)), GREEN)
    wait_for(seen, "the agent to see the change")
    s.type(1, "mine")
    wait_for(lambda: mine.text == "mine", "my words")
    assert not mac.said("focus", 11, on=0), "the agent took my focus"
    # Kept off that desktop, it types there no more.
    s.cmd("desktop-open", "HEADLESS-1", "2", str(cursor), "off")
    wait_for(lambda: mac.said("focus", 21, on=0), "the agent's focus to go")
    before = w.text
    agent.cmd("type", cursor, text="more")
    time.sleep(0.3)
    assert w.text == before, w.text


def test_mac_bad_pictures(s):
    """A picture that cannot be used is asked for again."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=400, h=300, color=BLUE)
    with mac.lock:
        mac.on["redraw"] = lambda w, m: None
        mac.picture(w, b"\0\0\0\1\x65nonsense", (400, 300))
    wait_for(lambda: mac.said("redraw", 11), "a new picture to be asked for")
    # Until it comes, what builds on the lost one is of no use. It asks once.
    for i in range(3):
        mac.picture(w, b"\0\0\0\1\x41more", (400, 300), key=0)
    time.sleep(0.3)
    assert len(mac.said("redraw", 11)) == 1, mac.said("redraw", 11)
    # One that is not of the size it says is of no use either. And if the new
    # ones are always bad, it asks more and more seldom.
    mac.on["redraw"] = lambda w, m: mac.picture(w, h264.picture(w.draw()), (800, 600))
    began = time.monotonic()
    mac.on["redraw"](w, None)
    wait_for(lambda: "cannot be shown" in run.read(s.mac_log), "it to say so", 5)
    time.sleep(max(0, began + 2.5 - time.monotonic()))
    assert 3 <= len(mac.said("redraw", 11)) <= 6, len(mac.said("redraw", 11))
    mac.on.clear()
    count = len(mac.said("redraw", 11))
    wait_for(lambda: len(mac.said("redraw", 11)) > count, "it to try again", 6)
    w.waiting = 0
    mac.change(w, color=GREEN)
    x, y, _, _ = content(s, w)
    colour(s, "after", x + 5, y + 5, GREEN)


def head(kind, size, id=1, flags=0):
    """What a message begins with."""
    return struct.pack("!IHHI", size, kind, flags, id)


def test_mac_that_talks_nonsense(s):
    """Whatever comes, qoo-mac ends with a word about it, and qoo goes on."""
    window = lambda **k: fakemac.Window(None, 9, k.pop("app", 1), **k).told()
    told = lambda **k: head(0x20, len(window(**k)), 9) + window(**k)
    bad = {
        "a huge body": head(0x20, 1 << 30),
        "an unknown kind": head(0x77, 0),
        "a short window": head(0x20, 3) + b"abc",
        "a window of no app": told(app=99),
        "another app's instance": told(app=2, instance=100),
        "another instance's parent": told(instance=101, parent=8),
        "its own parent": told() + told(parent=9),
        "its own parent from the start": told(parent=9),
        "a window that changes its instance": told() + told(instance=101),
        "a window that becomes a dialog": told() + told(role=fakemac.DIALOG),
        "parts without end": (head(0x22, 1 << 20, flags=1) + bytes(1 << 20)) * 34,
    }
    for what, data in bad.items():
        mac = start(s)
        opened(s, mac, 8, 1, title="A", w=200, h=100)
        try:
            mac.raw(data)
        except OSError:
            pass  # (it hung up on us half way)
        wait_for(lambda: s.viewer.poll() is not None, f"it to give up on {what}")
        assert s.viewer.returncode == 1, (what, s.viewer.returncode, run.read(s.mac_log))
        assert "the connection to the Mac is over" in run.read(s.mac_log), what
        if len(data) < 1000:
            wait_for(lambda: mac.said("bye", reason=2), f"it to say why, for {what}")
        mac.close()
        wait_for(lambda: not s.windows(), "its windows to go")
        s.alive()
    # Something new that says it may be skipped, is.
    mac = start(s)
    mac.raw(head(0x8123, 5) + b"hello")
    opened(s, mac, 8, 1, title="A", w=200, h=100)


def examples():
    with open(os.path.join(HERE, "wire.txt")) as f:
        for line in f:
            if not line.startswith("#"):
                who, name, data, *says = line.split(" ", 3)
                yield who, name, bytes.fromhex(data), says[0].strip() if says else ""


def test_mac_examples(s):
    """The examples both sides test with: qoo-mac takes the good messages, and
    ends at each bad one. The pretend Mac reads the viewer's as they are meant."""
    made = subprocess.run([sys.executable, os.path.join(HERE, "wire-examples.py"), "--check"],
                          capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    mac = start(s)
    for who, name, data, says in examples():
        size, kind, _, id = struct.unpack("!IHHI", data[:12])
        if who == "host" and name not in ("hello", "bye"):
            mac.raw(data)
        elif who == "viewer" and name != "hello":
            m = fakemac.parse(kind, id, data[12:])
            for field in re.findall(r'(\w+)=("[^"]*"|\S+)', says):
                want = field[1].strip('"') if field[1][0] == '"' else float(field[1])
                key = {"width": "w", "height": "h"}.get(field[0], field[0])
                assert m[key] == want, (name, field, m)
    opened(s, mac, 51, 1, title="Still here", w=300, h=200)  # (so it took them all)
    assert s.viewer.poll() is None, run.read(s.mac_log)
    assert "qoo-mac: A dialog is open on the Mac" in run.read(s.mac_log)

    def refused(name, data):
        path = os.path.join(s.runtime, name)
        mac = fakemac.FakeMac(path)
        mac.app(1, "com.example.Notes", "Notes")
        viewer = subprocess.Popen([BIN, "--socket", path], env=s.env, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, text=True)
        try:
            wait_for(lambda: mac.said("show"), "qoo-mac to connect")
            mac.raw(data)
            assert viewer.wait(5) == 1 and "makes no sense" in viewer.stderr.read() or \
                name == "body-too-large", name
            wait_for(lambda: mac.said("bye", reason=2), f"it to say why, for {name}")
        finally:
            viewer.kill()
            mac.close()
    for who, name, data, _ in examples():  # (the pretend one is as strict, as far as it goes)
        if who == "bad-viewer" and name.startswith(("place-", "handoff-")):
            size, kind, _, id = struct.unpack("!IHHI", data[:12])
            try:
                assert not fakemac.parse(kind, id, data[12:]), name
            except (AssertionError, struct.error) as e:
                assert str(e) != name, f"it took {name}"
    bad = [(name, data) for who, name, data, _ in examples() if who == "bad-host"]
    assert len(bad) > 20
    for name, data in bad:
        if name != "hello-magic":  # (only counts as the first message)
            refused(name, data)


def test_mac_one_app_twice(s):
    """An app that runs twice is two: two cursors, two focuses, two pointers."""
    mac = start(s)
    agent = s.new_cursor("agent")
    a = opened(s, mac, 11, 1, title="A", w=500, h=300, instance=5)
    b = opened(s, mac, 12, 1, title="B", w=500, h=300, instance=6)
    s.cmd("tile", a.here, "left")
    s.cmd("tile", b.here, "right")
    s.click_window(1, a.here)
    s.click_window(agent, b.here)
    wait_for(lambda: mac.said("focus", 12, on=1), "the second focus")
    before = len(mac.said("focus"))
    for one, other in zip("both", "TYPE"):
        s.type(1, one)
        s.type(agent, other)
    wait_for(lambda: (a.text, b.text) == ("both", "TYPE"), "the words")
    assert len(mac.said("focus")) == before, mac.said("focus")[before:]
    # When one ends, the other stays.
    mac.gone(a)
    wait_for(lambda: a.here not in s.windows(), "the first to go")
    s.type(agent, "!")
    wait_for(lambda: b.text == "TYPE!", "the other to go on")


def test_mac_says_why_not(s):
    """What the Mac could not do is said once, in words, and never as something
    that a terminal would act on."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=300, h=200)
    mac.answer = fakemac.NO_TURN
    s.click_window(1, w.here)
    s.type(1, "abc")
    # (Not before: once the Mac has said something itself, qoo says nothing.)
    wait_for(lambda: "did not take that" in run.read(s.mac_log), "a word about it")
    mac.notice("Open \033]0;x\007 the dialog", 11)
    said = wait_for(lambda: "the dialog" in (t := run.read(s.mac_log)) and t, "the notice")
    assert said.count("Notes did not take that. If it is in front") == 1, said
    # Where the Mac has said why itself, that is enough.
    b = opened(s, mac, 12, 1, title="B", w=300, h=200)
    mac.notice("Notes is in front on the Mac", 12)
    wait_for(lambda: "in front on the Mac" in run.read(s.mac_log), "that notice")
    s.click_window(1, b.here)
    wait_for(lambda: mac.said("button", 12, down=0), "the click")
    time.sleep(0.2)
    assert run.read(s.mac_log).count("Notes did not take that") == 1, run.read(s.mac_log)
    assert "\033" not in said and "\007" not in said, repr(said)


def test_mac_lets_one_type_later(s):
    """Typing and clicking is switched on at the Mac, and off again: that is said,
    the Mac hears where the keyboard is, and what it could not do before is said
    anew."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    mac.input = 2
    mac.app(1, "com.example.Notes", "Notes")
    connect(s, mac)
    w = opened(s, mac, 11, 1, title="A", w=300, h=200)
    mac.answer = fakemac.UNSUPPORTED
    s.click_window(1, w.here)
    s.type(1, "a")
    log = lambda: run.read(s.mac_log)
    look, cannot = "you can only look at Notes for now", "Notes did not take that. Some things"
    on, off = "you can type and click in its windows now", "was switched off at the Mac"
    wait_for(lambda: look in log(), "a word about it")
    s.type(1, "a")
    s.click_window(1, w.here)
    assert "only for looking" in log() and on not in log() and off not in log(), log()
    assert log().count(look) == 1 and cannot not in log(), log()
    mac.heard.clear()
    mac.input, mac.answer = 1, fakemac.PASSED_ON
    mac.status()
    wait_for(lambda: mac.said("focus", 11, on=1), "to hear where the keyboard is")
    mac.status()
    s.type(1, "b")
    wait_for(lambda: mac.said("key", 11, text="b"), "a letter")
    assert len(mac.said("focus")) == 1 and log().count(on) == 1 and cannot not in log(), log()
    mac.answer = fakemac.UNSUPPORTED
    s.type(1, "cd")
    wait_for(lambda: log().count(cannot) == 1, "what is so now")
    mac.input = 2
    mac.status()
    wait_for(lambda: off in log(), "a word about that")
    assert len(mac.said("focus")) == 1, mac.said("focus")
    # With the keyboard nowhere, and while the Mac is locked: nothing to say it about.
    s.cmd("focus", 1, "none")
    wait_for(lambda: mac.said("focus", 11, on=0), "the focus to go")
    mac.heard.clear()
    mac.input = 1
    mac.status(1)
    wait_for(lambda: "locked" in titles(s)[0], "the title")
    mac.status(0)
    wait_for(lambda: titles(s) == ["A"], "the title")
    assert not mac.said("focus") and s.viewer.poll() is None, mac.heard


def test_mac_app_only_for_looking(s):
    """An app that takes no input from here says so, once for each window. It does not
    send anybody to a switch at the Mac that would change nothing."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    mac.input = 2
    mac.app(1, "com.example.Terminal", "Terminal")
    connect(s, mac)
    can = fakemac.RESIZE | fakemac.CLOSE
    w = opened(s, mac, 11, 1, title="A", w=300, h=200, can=can | fakemac.ONLY_SHOWN)
    mac.answer = fakemac.UNSUPPORTED
    log = lambda: run.read(s.mac_log)
    only, switch, cannot = "Terminal can only be looked at from here", "switch on", "did not take that"
    s.click_window(1, w.here)
    s.type(1, "a")
    wait_for(lambda: only in log(), "a word about it")
    mac.input = 1
    mac.status()
    s.type(1, "b")
    s.click_window(1, w.here)
    s.type(1, "c")
    wait_for(lambda: mac.said("key", 11, text="c"), "the last letter to be asked for")
    assert log().count(only) == 1 and switch not in log() and cannot not in log(), log()
    # The app has learned it since: then it is like any other.
    mac.change(w, can=can)
    s.type(1, "d")
    wait_for(lambda: mac.said("key", 11, text="d"), "a letter")
    assert log().count(only) == 1, log()


def recorded():
    """What a real Mac's encoder made: name -> size, key picture or not, data."""
    pictures = {}
    with open(os.path.join(HERE, "videotoolbox.txt")) as f:
        for line in f:
            if not line.startswith("#"):
                name, w, h, key, data = line.split()
                pictures[name] = (int(w), int(h)), int(key), base64.b64decode(data)
    return pictures


def test_mac_real_pictures(s):
    """Pictures as a real Mac's encoder makes them, with a bar that moves."""
    mac = start(s)
    pictures = recorded()
    mac.held_back = True
    w = mac.window(11, 1, title="Bar", w=320, h=192)

    def show(name, bar):
        size, key, data = pictures[name]
        if (w.w, w.h) != size:
            mac.change(w, w=size[0], h=size[1])
        mac.picture(w, data, size, key)
        number = w.number
        wait_for(lambda: mac.said("shown", 11, number=number), f"{name} to be seen")
        w.here = next(iter(s.windows()))
        x, y, *_ = content(s, w)
        for at, light in ((bar - 4, 0), (bar + 4, 1), (bar + 27, 1), (bar + 36, 0)):
            colour(s, "bar", x + at, y + 90, (255, 255, 255) if light else (0, 0, 0))
        assert content(s, w)[2:] == size, content(s, w)
    show("first", 32)
    show("delta", 64)
    show("first", 32)
    show("redraw", 64)
    show("resize", 32)
    assert not mac.said("redraw"), "a good picture was turned down"


def test_mac_real_edges(s):
    """A real Mac's picture of a window with odd sides and round corners: sharp
    to the last column and row, and round where the window is."""
    mac = start(s)
    s.cmd("set", "shadows", "off")
    s.cmd("move", 1, 5, 5)
    opened(s, mac, 11, 1, title="Under", w=1500, h=800, color=GREEN)
    size, key, data = recorded()["edges"]
    mac.held_back = True
    w = mac.window(12, 1, title="Edges", w=603, h=505, corner=13)
    w.points = size
    mac.picture(w, data, size, key)
    wait_for(lambda: mac.said("shown", 12), "it to be seen")
    w.here = next(id for id, about in s.windows().items() if about["title"] == "Edges")
    x, y, width, height = content(s, w)
    assert (width, height) == (603, 505)
    with Image.open(s.screenshot("real-edges")) as shot:
        rgb = shot.convert("RGB")

        def light(at_x, at_y):
            return rgb.getpixel((x + at_x, y + at_y))
        for at in range(100, 500, 2):  # (lines of one pixel, white and black)
            assert min(light(at, 55)) > 190 and max(light(at + 1, 55)) < 65, at
        for last, before in (((602, 250), (601, 250)), ((300, 504), (300, 503))):
            assert min(light(*last)) > 190 and max(light(*before)) < 65, last
        for right, bottom in (1, 0), (0, 1), (1, 1):  # (over the first lies the pointer)
            # What is behind it is seen outside of its frame, and nowhere further in.
            way = [light(605 - i if right else i - 3, 507 - i if bottom else i - 3) for i in range(20)]
            there = min(range(9), key=lambda i: sum(abs(a - b) for a, b in zip(way[i], light(-3, 250))))
            assert near(way[there], light(-3, 250), 80) and near(way[0], GREEN, 25), way
            assert not any(near(at, GREEN, 60) for at in way[there + 1:]), way


def test_mac_real_colours(s):
    """A real Mac's colours arrive as the app drew them, however they came."""
    mac = start(s)
    s.cmd("move", 1, 1200, 700)
    mac.held_back = True
    w = mac.window(11, 1, title="Colours", w=384, h=256)
    for name, inside in ("colors", (384, 256)), ("padded", (383, 255)), ("nv12", (384, 256)):
        size, key, data = recorded()[name]
        mac.change(w, w=inside[0], h=inside[1])
        w.points = size
        mac.picture(w, data, size, key)
        number = w.number
        wait_for(lambda: mac.said("shown", 11, number=number), f"{name} to be seen")
        w.here = next(iter(s.windows()))
        x, y, *seen = content(s, w)
        assert tuple(seen) == inside, (name, seen)
        for i, want in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255),
                                  (255, 255, 0), (198, 134, 102), (128, 128, 128))):
            got = s.pixel(f"real-{name}", x + 64 + i % 3 * 128, y + 64 + i // 3 * 128)
            assert near(got, want, 5), (name, want, got)


def test_mac_odd_sizes(s):
    """Half points, and limits that leave no whole number between them: qoo
    would throw out a program whose least is more than its most."""
    mac = start(s)
    fixed = opened(s, mac, 11, 1, title="Fixed", w=500.5, h=300.5, least=(500.5, 300.5),
                   can=fakemac.CLOSE)
    assert content(s, fixed)[2:] in ((501, 301), (500, 300), (501, 300), (500, 301))
    tight = opened(s, mac, 12, 1, title="Tight", w=400.5, h=200.5, least=(400.2, 200.2),
                   most=(400.8, 200.8))
    opened(s, mac, 13, 2, title="Tiny", w=1, h=1, most=(0.5, 0.5))
    mac.gone(fixed)
    wait_for(lambda: fixed.here not in s.windows(), "the first to go")
    assert tight.here in s.windows() and s.viewer.poll() is None, run.read(s.mac_log)


def test_mac_fewer_pixels(s):
    """A window with more pixels than the Mac's encoder takes comes with fewer.
    It is as large as before, and so are the places in it."""
    mac = start(s)
    s.cmd("set", "shadows", "off")
    under = opened(s, mac, 10, 1, title="Under", w=1500, h=800, color=WHITE)
    w = opened(s, mac, 11, 1, title="Large", w=600, h=400, color=BLUE, corner=20)
    s.cmd("move", 1, 5, 5)  # (or the pointer is what a look finds)
    for most, tint in ((200, GREEN), (16384, RED), (90, BLUE)):
        w.most_pixels = most
        mac.change(w, color=tint)
        assert max(w.draw().size) == min(most, 600), w.draw().size
        x, y, *size = content(s, w)
        assert size == [600, 400], (most, size)
        for at in ((12, 12), (300, 200), (588, 388)):
            colour(s, f"most-{most}", x + at[0], y + at[1], tint)
        round_frame(s, f"most-{most}", w, tint, WHITE, coarse=most < 100)
        s.cmd("click", 1, x + 500, y + 300)
        up = wait_for(lambda: mac.said("button", 11, down=0), "the click")[-1]
        assert (up["x"], up["y"]) == (500, 300), (most, up)
        s.cmd("move", 1, 5, 5)
        assert not mac.said("redraw"), "a good picture was turned down"
        mac.heard.clear()
    mac.gone(w)
    wait_for(lambda: list(s.windows()) == [under.here], "it to go")


def test_mac_even_pictures(s):
    """A window with an odd side comes with a column or a row more, for the
    encoder. That is not shown, and nothing is stretched or blurred for it."""
    mac = start(s)
    s.cmd("set", "shadows", "off")
    s.cmd("move", 1, 5, 5)
    opened(s, mac, 11, 1, title="Under", w=1500, h=800, color=GREEN)
    w = opened(s, mac, 12, 1, title="Odd", w=401, h=301, color=(90,) * 3)
    w.spare = (250,) * 3  # (only brighter: neighbours share their colour)
    for width, height, corner in (401, 301, 0), (400, 301, 0), (401, 300, 0), (401, 301, 20):
        mac.change(w, w=width, h=height, corner=corner)
        assert all(v % 2 == 0 for v in w.draw().size)
        wait_for(lambda: content(s, w)[2:] == (width, height), "its new size")
        x, y, *_ = content(s, w)
        middle = width // 2 * 2 // 4 * 2  # (an even column)
        for at, want in (((width - 1, height // 2), w.color), ((width // 2, height - 1), w.color),
                         ((width - 4, height - 4), None if corner else w.color),
                         ((width, height // 2), None), ((middle, 50), (255,) * 3),
                         ((middle + 1, 50), (0,) * 3)):
            if want:
                colour(s, f"even-{width}-{height}", x + at[0], y + at[1], want)
            else:
                got = s.pixel("even", x + at[0], y + at[1])  # (or at the corner)
                assert not near(got, w.spare, 60), f"the spare column is seen: {got}"
    # The round corners are the window's, not those of the larger picture.
    with Image.open(s.screenshot("even-corners")) as shot:
        last = width - 1, height - 1  # (over the first one lies the pointer)
        for one, other in (((0, height - 1), last), ((width - 1, 0), last)):
            for i in range(24):
                pair = [shot.convert("RGB").getpixel((x + abs(at - i), y + v))
                        for at, v in (one, other)]
                assert near(*pair, 8), (one, other, i, pair)
    # At another scale too: 401 points are 601.5 pixels, and come as 602.
    w.scale = 1.5
    mac.change(w, w=401, h=301, corner=0)
    assert w.draw().size == (602, 452) and content(s, w)[2:] == (401, 301)
    x, y, *_ = content(s, w)
    colour(s, "even-scale", x + 398, y + 150, w.color)
    # Stretched, with fewer pixels than points: a copied column leaves no trace.
    old = Image.new("RGB", (302, 202), (90,) * 3)
    old.paste(BLUE, (0, 0, 301, 201))
    old.paste(BLUE, (301, 0, 302, 202))
    old.paste(BLUE, (0, 201, 302, 202))
    old.paste(RED, (281, 0, 291, 202))  # (ten pixels from the window's edge)
    w.scale = 1
    for width, height in (602, 402), (755, 333):
        def draw():
            w.points = width * 302 / 301, height * 202 / 201
            return old
        w.draw = draw
        mac.change(w, w=width, h=height)
        wait_for(lambda: content(s, w)[2:] == (width, height), "the stretched size")
        x, y, *_ = content(s, w)
        for at, down, want in (286, 1, RED), (300.5, 9, BLUE), (270, 1, BLUE):  # (not at the round corner)
            colour(s, "even-stretched", x + int(at * width / 301), y + height - down, want)
    del w.draw
    # Nonsense: all but nothing of the two pixels would be the window's.
    thin = opened(s, mac, 13, 1, title="Thin", w=1, h=40)
    thin.points = 32768, 40
    seen = len(mac.said("shown", 13))
    mac.picture(thin, h264.picture(Image.new("RGB", (2, 40), RED)), (2, 40))
    wait_for(lambda: len(mac.said("shown", 13)) > seen, "even that to be shown")
    mac.gone(thin)
    wait_for(lambda: thin.here not in s.windows(), "it to go")
    assert w.here in s.windows() and s.viewer.poll() is None, run.read(s.mac_log)


def test_mac_round_corners(s):
    """The frame goes up to round corners, however round they are, without a gap for what is
    behind the window. The plain ground is only where the picture does not fill it."""
    mac = start(s)
    s.cmd("set", "shadows", "off")
    s.cmd("move", 1, 5, 5)
    under = opened(s, mac, 11, 1, title="Under", w=1500, h=800, color=GREEN)
    w = opened(s, mac, 12, 1, title="Round", w=400, h=300, color=RED, corner=24,
               least=(400, 300), most=(400, 300))
    x, y, *_ = content(s, w)

    def corners(want, width=400, height=300):
        for at in ((1, 1), (width - 2, 1), (1, height - 2), (width - 2, height - 2)):
            colour(s, "corner", x + at[0], y + at[1], want)
    around = frame(s, w)
    assert not near(around, GREEN, 40) and not near(around, RED, 40), around
    round_frame(s, "corner", w, RED, GREEN)
    for at in ((200, 2), (2, 150), (200, 150), (12, 12)):
        colour(s, "corner", x + at[0], y + at[1], RED)
    mac.change(under, color=BLUE)  # (behind it, something goes on)
    colour(s, "behind", x + 430, y + 330, BLUE)
    mac.change(w, corner=0)
    round_frame(s, "corner-0", w, RED, BLUE)
    for corner in 10, 16, 20, 26:
        mac.change(w, corner=corner)
        wait_for(lambda: near(s.pixel(f"round-{corner}", x + 399 + 2 - (corner + 3) // 4, y + 299 + 2 - (corner + 3) // 4),
                              BLUE, 40) or corner < 16, "the frame to follow")
        time.sleep(0.6)  # (it looks again when all is still)
        round_frame(s, f"corner-{corner}", w, RED, BLUE)
    s.cmd("fullscreen", w.here)
    x, y, width, height = wait_for(lambda: content(s, w)[2] > 1000 and content(s, w), "full screen")
    corners((30, 30, 30), width, height)


def test_mac_goodbyes(s):
    """The Mac's goodbye is the end, whatever comes after it; and something
    that never says hello is not waited for without end."""
    for reason, code in ((0, 0), (4, 1)):
        mac = start(s)
        opened(s, mac, 8, 1, title="A", w=200, h=100)
        text = fakemac.string("closing time")
        mac.raw(struct.pack("!IHHIB", 1 + len(text), 0x002, 0, 0, reason) + text + b"rubbish" * 9)
        assert s.viewer.wait(5) == code, reason
        assert "closing time" in run.read(s.mac_log) and "sense" not in run.read(s.mac_log)
        mac.close()
        wait_for(lambda: not s.windows(), "its windows to go")
    silent = socket.socket(socket.AF_UNIX)
    path = os.path.join(s.runtime, "silent.sock")
    silent.bind(path)
    silent.listen()
    done = subprocess.run([BIN, "--socket", path], env=s.env, capture_output=True, text=True,
                          timeout=15)
    assert done.returncode == 1 and "nothing there speaks our language" in done.stderr, done


def test_mac_stopped_and_started_again(s):
    """With --stay, Stop at the Mac takes the windows away at once, and those of the
    next start come by themselves, whether apps were named or not."""
    s.env["QOO_MAC_LINGER"] = "1"
    for names in (), ("Notes",):
        mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
        s.macs = getattr(s, "macs", []) + [mac]
        mac.app(1, "com.example.Notes", "Notes")
        connect(s, mac, "--stay", *names)
        wait_for(lambda: mac.said("open" if names else "show"), "qoo-mac to connect")
        opened(s, mac, 8, 1, title="Before", w=200, h=100)
        text = fakemac.string("Sharing was stopped on the Mac")
        mac.raw(struct.pack("!IHHIB", 1 + len(text), 0x002, 0, 0, 0) + text)
        wait_for(lambda: not s.windows(), "its windows to go")
        mac.close()
        time.sleep(3)  # (without a window for longer than is enough)
        assert s.viewer.poll() is None, run.read(s.mac_log)
        again = fakemac.FakeMac(mac.path)
        s.macs.append(again)
        again.app(1001, "com.example.Notes", "Notes")
        again.windows[21] = fakemac.Window(again, 21, 1001, "After", w=300, h=200, color=GREEN)
        wait_for(lambda: titles(s) == ["After"], "the new ones to come", 15)
        w = again.windows[21]
        w.here = next(iter(s.windows()))
        s.type(1, "ok")
        wait_for(lambda: w.text == "ok", "the keys to go there")
        log = run.read(s.mac_log)
        assert "waiting for sharing to be started at the Mac" in log and "connected again" in log, log
        s.viewer.terminate()
        assert s.viewer.wait(5) == 0
        again.close()
        wait_for(lambda: not s.windows(), "everything to go")


def grey(colour):
    b, g, r = reversed(colour)
    return ((29 * b + 150 * g + 77 * r) // 256 // 2 + 63,) * 3


def spot(s, w):
    x, y, _, _ = content(s, w)
    return x + 30, y + 30


def titles(s):
    return sorted(w["title"] for w in s.windows().values())


def take(s, w, x, y):
    """The button is down there. Pull a little, as a hand does, until the window follows."""
    was, pulled = content(s, w), iter(range(6, 200))
    wait_for(lambda: s.cmd("move", 1, x + next(pulled), y) and content(s, w)[:2] != was[:2], "it to follow")


def put(s, mac, w, x, y):
    """Drag it there by its title bar."""
    was, before = content(s, w), len(mac.said("button", w.id))
    s.cmd("move", 1, was[0] + 20, was[1] + 10)
    s.cmd("button", 1, "left", "down")
    take(s, w, was[0] + 20, was[1] + 10)
    s.cmd("move", 1, x + 20, y + 10)
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: content(s, w)[:2] == (x, y), "it to have moved")
    assert len(mac.said("button", w.id)) == before, "the Mac heard of it"
    s.cmd("move", 1, 1590, 890)  # (the pointer has a colour too)


AWAY = " (the Mac cannot be reached)"


def test_mac_comes_back(s):
    """The line breaks: the windows stay, but grey. It is there again: they are
    the same windows, where they were, with the keys where they were."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    for id, name in enumerate(("Notes", "Browser", "Other"), 1):
        mac.app(id, f"com.example.{name}", name)
    connect(s, mac, "Notes", "Browser")
    a = opened(s, mac, 11, 1, title="Draft", w=400, h=300, color=BLUE)
    b = opened(s, mac, 12, 1, title="Draft", w=400, h=240, color=RED)
    c = opened(s, mac, 21, 2, title="News", w=500, h=300, color=GREEN)
    d = opened(s, mac, 13, 1, title="Going", w=200, h=100, color=RED)
    s.cmd("tile", c.here, "right")
    put(s, mac, d, 400, 560)
    put(s, mac, a, 60, 80)
    put(s, mac, b, 60, 420)
    wait_for(lambda: mac.said("focus", 12, on=1), "the focus")
    menu = mac.window(14, 1, title="", role=fakemac.MENU, parent=11, x=10, y=10, w=80, h=60)
    wait_for(lambda: mac.said("shown", 14), "the menu")
    time.sleep(0.3)
    before = s.windows()
    spots = {w: spot(s, w) for w in (a, b, c)}
    mac.go_away()
    wait_for(lambda: titles(s) == sorted(t + AWAY for t in ("Draft", "Draft", "News", "Going")),
             "the titles to say so")
    for w, was in ((a, BLUE), (b, RED), (c, GREEN)):
        colour(s, "away", *spots[w], grey(was))
    assert {id: w["content"] for id, w in s.windows().items()} == \
        {id: w["content"] for id, w in before.items()}, s.windows()
    s.type(1, "lost")  # (nobody is there to hear it)

    # A new start of the host. Meanwhile one was closed, one is new.
    wait_for(lambda: mac.conn is None, "the pretend Mac to notice")
    mac.windows.pop(menu.id)
    mac.windows.pop(d.id)
    mac.renumber()
    a.color, c.title, c.w = GREEN, "Old news", 420
    mac.windows[1099] = fakemac.Window(mac, 1099, 1001, "New", w=200, h=100, color=BLUE)
    mac.heard.clear()
    mac.listen()
    wait_for(lambda: "New" in titles(s), "it to be connected again", 12)
    # (The Browser's window has another title, and its number: it cannot be told
    # that this is the same one. So the old one goes, a little later.)
    wait_for(lambda: titles(s) == ["Draft", "Draft", "New", "Old news"], "the rest to go", 12)
    after = s.windows()
    for w, now in ((a, GREEN), (b, RED)):
        assert after[w.here]["content"] == before[w.here]["content"], (after[w.here], before[w.here])
        colour(s, "back", *spots[w], now)
    s.cmd("focus", 1, b.here)  # (the new window has it now, as a new window does)
    s.type(1, "here")
    wait_for(lambda: b.text == "here", "the keys to arrive")
    assert a.text == ""
    assert not mac.said("open") and sorted(m["id"] for m in mac.said("show")) == [1001, 1002]
    assert mac.viewers == 2 and s.viewer.poll() is None
    assert "connected again" in run.read(s.mac_log)


def test_mac_same_numbers(s):
    """A host that keeps its numbers makes it certain which window is which,
    whatever they are called; and a window that qoo has made larger is that
    large again."""
    mac = start(s)
    a = opened(s, mac, 11, 1, title="One", w=400, h=300, color=BLUE)
    b = opened(s, mac, 12, 1, title="Two", w=400, h=300, color=RED)
    s.cmd("tile", a.here, "left")
    wait_for(lambda: a.h > 700 and a.serial, "its new size")
    put(s, mac, b, 1000, 300)
    s.cmd("focus", 1, a.here)
    size = a.w, a.h
    for i in range(2):  # (it breaks twice)
        mac.conn.shutdown(socket.SHUT_RDWR)
        wait_for(lambda: mac.conn is None, "the pretend Mac to notice")
        with mac.lock:
            a.title, b.title = f"A{i}", f"B{i}"
            a.w, a.h, a.serial = 400, 300, 0
        wait_for(lambda: mac.viewers == 2 + i, "it to be connected again", 6)
        wait_for(lambda: titles(s) == [f"A{i}", f"B{i}"], "both to be known")
        wait_for(lambda: (a.w, a.h) == size, "the size to be asked for")
        colour(s, "a", *spot(s, a), BLUE)
        colour(s, "b", *spot(s, b), RED)
        s.type(1, "x")  # (the Mac has to be told anew who has the keys)
        wait_for(lambda: a.text == "x" * (i + 1), "the keys to arrive")
        assert mac.said("focus", 11, on=1)[-1]["at"] > mac.said("size", 11)[-1]["at"]
    assert s.windows()[a.here]["title"] == "A1" and s.windows()[b.here]["title"] == "B1"


def test_mac_stays_away(s):
    """What one can do meanwhile: ask for something (and be told that it is of
    no use), close the grey windows, and that is then all."""
    mac = mac_with_apps(s)
    s.env["QOO_MAC_LINGER"] = "2"
    connect(s, mac, "Notes")
    a = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    b = opened(s, mac, 12, 1, title="B", w=300, h=200, color=RED)
    c = opened(s, mac, 13, 1, title="C", w=300, h=200, role=fakemac.DIALOG, parent=11)
    mac.go_away()
    wait_for(lambda: titles(s) == ["A" + AWAY, "B" + AWAY, "C" + AWAY], "the titles")
    for argv in (("Browser",), ("--list",)):
        began = time.monotonic()
        done = subprocess.run([BIN, "--socket", mac.path, *argv], env=s.env,
                              capture_output=True, text=True, timeout=10)
        assert done.returncode == 1 and "cannot be reached now" in done.stderr, done
        assert time.monotonic() - began < 2, "it waited"
    s.cmd("close", a.here)
    s.cmd("close", c.here)
    wait_for(lambda: titles(s) == ["B" + AWAY], "those to go")
    time.sleep(3)
    assert s.viewer.poll() is None
    s.cmd("close", b.here)
    assert s.viewer.wait(8) == 0 and "that was all" in run.read(s.mac_log), run.read(s.mac_log)
    assert run.read(s.mac_log).count("is over") <= 3, run.read(s.mac_log)


def test_mac_line_lost_in_sleep(s):
    """Sleeping keeps the viewer waiting only while there is a connection."""
    s.env["QOO_MAC_LINGER"] = "1"
    mac = start(s, "--stay")
    w = opened(s, mac, 11, 1, title="A", w=300, h=200)
    mac.status(2)
    wait_for(lambda: "asleep" in titles(s)[0], "the Mac to sleep")
    mac.go_away()
    wait_for(lambda: "trying to reach" in run.read(s.mac_log), "the line to go")
    s.cmd("close", w.here)
    assert s.viewer.wait(5) == 0


def test_mac_is_busy(s):
    """A Mac that lets nobody in for now is tried again; but not the first time,
    and not when somebody there has pressed Stop."""
    mac = mac_with_apps(s)
    mac.refuse = "Only one viewer can connect."
    connect(s, mac, "Notes")
    assert s.viewer.wait(5) == 1 and mac.refuse in run.read(s.mac_log), run.read(s.mac_log)
    mac.refuse = None
    connect(s, mac, "Notes")
    a = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    mac.refuse = "Sharing ended."
    was = mac.viewers
    mac.raw(struct.pack("!IHHIB", 3, 0x002, 0, 0, 3) + b"\0\0")
    wait_for(lambda: titles(s) == ["A" + AWAY], "the title")
    wait_for(lambda: mac.viewers >= was + 2, "it to try twice", 8)
    mac.refuse = None
    wait_for(lambda: titles(s) == ["A"], "it to be let in", 10)
    colour(s, "back", *spot(s, a), BLUE)
    assert "Sharing ended" not in run.read(s.mac_log)
    mac.raw(struct.pack("!IHHIB", 3, 0x002, 0, 0, 0) + b"\0\0")
    assert s.viewer.wait(5) == 0


def test_mac_comes_back_through_ssh(s):
    """The same through a program: when ssh ends, another is started. The first
    ones may say what is wrong; those after them are told to be quiet."""
    mac = mac_with_apps(s)
    path, said = os.path.join(s.runtime, "bin", "ssh"), os.path.join(s.runtime, "said")
    os.mkdir(os.path.dirname(path))
    with open(path, "w") as f:
        f.write(f'''#!/usr/bin/env python3
import os, socket, sys, threading
with open({said!r}, "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
s = socket.socket(socket.AF_UNIX)
try:
    s.connect({mac.path!r})
except OSError:
    sys.exit("ssh: no way there")
def copy(read, write):
    while data := read(65536):
        write(data)
    os._exit(255)
threading.Thread(target=copy, args=(lambda n: os.read(0, n), s.sendall)).start()
copy(s.recv, lambda data: os.write(1, data))
''')
    os.chmod(path, 0o755)
    s.env["PATH"] = os.path.dirname(path) + ":" + s.env.get("PATH", os.environ["PATH"])
    s.mac_log = os.path.join(run.OUT, f"{s.name}-qoo-mac.log")
    with open(s.mac_log, "w") as log:
        s.viewer = subprocess.Popen([BIN, "me@mac", "Notes"], env=s.env, stdout=log, stderr=log)
    s.helpers.append(s.viewer)
    a = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    mac.go_away()
    wait_for(lambda: titles(s) == ["A" + AWAY], "the title")
    wait_for(lambda: len(run.read(said).splitlines()) == 5, "four more tries", 25)
    mac.listen()
    wait_for(lambda: titles(s) == ["A"], "it to be back", 20)
    colour(s, "back", *spot(s, a), BLUE)
    tries = [line.split()[0] for line in run.read(said).splitlines()]
    assert tries[:5] == ["-T", "-T", "-T", "-Tq", "-Tq"], tries
    assert all(" -- me@mac 'qoo-mac-host' --stdio" in line for line in run.read(said).splitlines())
    left = [p for p in os.listdir("/proc") if p.isdigit() and
            run.read(f"/proc/{p}/stat").partition(") ")[2].split()[1:2] == [str(s.viewer.pid)]]
    assert len(left) == 1, f"{len(left)} programs instead of one ssh"


def test_mac_locked(s):
    """The Mac is locked: that is said, and there is nothing to click on. It
    is unlocked: all goes on."""
    mac = start(s)
    a = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    b = opened(s, mac, 12, 1, title="B", w=300, h=200, color=RED, corner=20)
    put(s, mac, a, 100, 100)
    put(s, mac, b, 500, 100)
    s.click_window(1, a.here)
    wait_for(lambda: mac.said("button", 11), "a click")
    x, y, w, h = content(s, b)
    outside = s.pixel("before", x + 1, y + 1)  # (the corner is cut out)
    for session, word in ((1, "locked"), (2, "asleep")):
        mac.status(session)
        wait_for(lambda: titles(s) == [f"A (the Mac is {word})", f"B (the Mac is {word})"], "the titles")
        colour(s, word, *spot(s, a), grey(BLUE))
        colour(s, word, *spot(s, b), grey(RED))
        colour(s, word, x + 1, y + 1, outside)
        count = len(mac.said("button"))
        s.click_window(1, a.here)
        time.sleep(0.2)
        assert len(mac.said("button")) == count, "it clicked on nothing"
        with mac.lock:
            mac.status(0)
            a.color = GREEN
            mac.draw(a)
            mac.draw(b)
        wait_for(lambda: titles(s) == ["A", "B"], "the titles")
        colour(s, "again", *spot(s, a), GREEN)
        colour(s, "again", *spot(s, b), RED)
        s.click_window(1, a.here)
        wait_for(lambda: len(mac.said("button")) > count, "a click")
        a.color = BLUE
        mac.draw(a)
        colour(s, "again", *spot(s, a), BLUE)
    # Locked with a button held: the Mac is told to let go of it, once.
    s.cmd("move", 1, *spot(s, a))
    mac.heard.clear()
    s.cmd("button", 1, "left", "down")
    wait_for(lambda: mac.said("button", 11), "the press")
    mac.status(1)
    wait_for(lambda: [m["down"] for m in mac.said("button", 11)] == [1, 0], "it to be let go of")
    s.cmd("button", 1, "left", "up")
    s.cmd("move", 1, 3, 893)
    time.sleep(0.2)
    assert len(mac.said("button")) == 2, mac.said("button")
    with mac.lock:
        mac.status(0)
        mac.draw(a)
        mac.draw(b)
    wait_for(lambda: titles(s) == ["A", "B"], "the titles")
    # Locked with a letter held: it is let go of, and does not go on by itself.
    s.click_window(1, a.here)
    wait_for(lambda: s.cursors()[1]["focus"] == a.here, "the focus")
    s.cmd("key", 1, "x", "down")
    wait_for(lambda: mac.said("key", 11, repeat=1), "it to repeat")
    mac.heard.clear()
    mac.status(1)
    wait_for(lambda: mac.said("focus", 11, on=0), "the keys to be let go of")
    mac.heard.clear()
    s.cmd("key", 1, "y", "down")
    s.cmd("focus", 1, b.here)
    s.cmd("focus", 1, a.here)
    s.click_window(1, a.here)
    time.sleep(0.8)  # (longer than it takes a key to repeat)
    told = [m for m in mac.heard if m["name"] in ("key", "button", "motion", "scroll", "focus", "leave")]
    assert not told, told
    with mac.lock:
        mac.status(0)
        mac.draw(a)
        mac.draw(b)
    wait_for(lambda: mac.said("focus", 11, on=1), "the focus again")
    for key in "xy":
        s.cmd("key", 1, key, "up")
    time.sleep(0.8)
    assert not mac.said("key") and len(mac.said("focus")) == 1, mac.heard
    s.type(1, "z")
    wait_for(lambda: mac.said("key", 11, text="z"), "a letter")
    # It sleeps, and is gone; and is back, but still locked.
    mac.status(2)
    wait_for(lambda: "asleep" in titles(s)[0], "the titles")
    mac.session = 1
    mac.conn.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: titles(s) == ["A (the Mac is locked)", "B (the Mac is locked)"], "it to be back", 8)
    mac.status(0)
    wait_for(lambda: titles(s) == ["A", "B"], "the titles")


def half_picture(mac, w, color):
    """Start a picture and leave its last bytes on the way."""
    with mac.lock:
        w.color = color
        image = w.draw()
        w.number += 1
        w.waiting += 1
        body = struct.pack("!IIIBBHHffQ", w.number, w.geometry, w.serial, 1, 1, *image.size,
                           w.w, w.h, time.monotonic_ns() // 1000) + h264.picture(image, w.number)
        while len(body) > 64:
            n = min(len(body) - 64, fakemac.PART)
            part, body = body[:n], body[n:]
            mac.raw(struct.pack("!IHHI", len(part), fakemac.PICTURE, 1, w.id) + part)
        return struct.pack("!IHHI", len(body), fakemac.PICTURE, 0, w.id) + body


def test_mac_sleep_with_a_picture_on_the_way(s):
    """The last picture begun before sleep cannot light a window back up."""
    mac = start(s, "--stay")
    w = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    last = half_picture(mac, w, RED)
    mac.status(2)
    colour(s, "sleep", *spot(s, w), grey(BLUE))
    mac.raw(last)
    wait_for(lambda: not w.waiting, "the picture to be retired")
    assert near(s.pixel("late", *spot(s, w)), grey(BLUE))
    mac.status(0)
    w.color = GREEN
    mac.draw(w)
    colour(s, "awake", *spot(s, w), GREEN)


def test_mac_lost_while_coming_back(s):
    """An interrupted app list belongs only to the connection that sent it."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    hear = mac._hear

    def interrupt(message):
        if mac.viewers == 2 and message["name"] == "ping":
            mac.conn.shutdown(socket.SHUT_RDWR)
        else:
            hear(message)

    mac._hear = interrupt
    half_picture(mac, w, RED)
    mac.conn.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: mac.viewers == 2 and mac.conn is None, "the second line to go", 6)
    mac.renumber()
    wait_for(lambda: mac.viewers == 3 and 0 in mac.shown, "the third line", 10)
    apps = subprocess.run([BIN, "--socket", mac.path, "--list"], env=s.env, capture_output=True,
                          text=True, timeout=5, check=True).stdout
    assert apps.count("com.example.Notes") == 1 and apps.count("com.example.Browser") == 1, apps
    colour(s, "again", *spot(s, w), RED)
    assert titles(s) == ["A"]


def test_mac_sleep_before_the_first_window(s):
    """A named app may not have a window to show until the Mac wakes."""
    s.env["QOO_MAC_LINGER"] = "1"
    mac = mac_with_apps(s)
    mac.session = 2
    connect(s, mac, "--stay", "Notes")
    wait_for(lambda: mac.said("open"), "the app to be asked for")
    time.sleep(4)
    assert s.viewer.poll() is None, run.read(s.mac_log)
    mac.status(0)
    opened(s, mac, 11, 1, title="Morning", w=300, h=200)


def test_mac_status_after_a_break(s):
    """A change in what the Mac can do while away is mentioned once."""
    mac = start(s)
    opened(s, mac, 11, 1, title="A", w=300, h=200)
    mac.capture = 0
    mac.conn.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: mac.viewers == 2 and 0 in mac.shown, "the connection again", 8)
    assert run.read(s.mac_log).count("Screen Recording") == 1, run.read(s.mac_log)
    mac.status()
    mac.notice("still here")
    wait_for(lambda: "still here" in run.read(s.mac_log), "the next status")
    assert run.read(s.mac_log).count("Screen Recording") == 1


def test_mac_menu_goes_with_its_window(s):
    """A window closes during a picture, before its menu goes away."""
    mac = start(s)
    w = opened(s, mac, 11, 1, title="A", w=300, h=200)
    s.click_window(1, w.here)
    wait_for(lambda: mac.said("button", 11, down=0), "the click")
    menu = mac.window(12, 1, role=fakemac.MENU, parent=11, x=20, y=50, w=120, h=90)
    wait_for(lambda: mac.said("shown", 12), "the menu")
    last = half_picture(mac, w, GREEN)
    mac.gone(w)
    wait_for(lambda: not s.windows(), "the window to go")
    mac.raw(last)
    mac.gone(menu)
    mac.app_gone(1)
    mac.app(3, "com.example.Notes", "Notes")
    opened(s, mac, 21, 3, title="B", w=300, h=200)
    assert titles(s) == ["B"] and mac.viewers == 1


def test_mac_chosen_apps(s):
    """Only the apps somebody names are asked for, by name or by bundle id."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.app(2, "com.example.Browser", "Browser")
    mac.app(10, "com.example.Fake", "com.example.Mail")  # (named like another's bundle id)
    mac.app(3, "com.example.Mail", "Mail", running=0)
    mac.app(4, "com.example.Twin", "Twin")
    mac.app(5, "org.example.Twin", "Twin", running=0)
    mac.app(6, "net.example.Pair", "Pair", running=0)
    mac.app(7, "com.example.Pair", "Pair")
    connect(s, mac, "notes", "com.example.NOTES", "com.example.mail", "Twin",
            "net.example.pair", "Nonesuch")
    wait_for(lambda: "Nonesuch" in run.read(s.mac_log), "the word about Nonesuch")
    text = run.read(s.mac_log)
    assert text.count("no app called") == 1, text  # (two names for Notes are fine)
    assert "several apps called Twin" in text and "Pair" not in text, text
    assert "  com.example.Twin\n  org.example.Twin\n" in text, text
    opened(s, mac, 11, 1, title="Note", w=300, h=200)
    mail = opened(s, mac, 13, 3, title="Letters", w=300, h=200)
    assert not mac.said("show"), mac.said("show")
    assert [m["id"] for m in mac.said("open")] == [1, 3, 6], mac.said("open")

    # A Mac that sends more than it was asked for: that is not shown.
    mac.shown.add(0)
    mac.window(12, 2, title="Private", w=300, h=200)
    mac.change(mail, title="Letters!")
    wait_for(lambda: s.windows()[mail.here]["title"] == "Letters!", "what comes after it")
    assert len(s.windows()) == 2 and not mac.said("shown", 12), s.windows()
    mac.shown.discard(0)

    # Somebody quits it: it stays that way, until it is started at the Mac.
    mac.gone(mail)
    mac.app(3, "com.example.Mail", "Mail", running=0)
    wait_for(lambda: mail.here not in s.windows(), "Mail to go")
    mac.app(3, "com.example.Mail", "Mail")
    opened(s, mac, 14, 3, title="Letters again", w=300, h=200, instance=301)
    # An update takes it away and brings it back. That is no reason to start it.
    mac.app_gone(3)
    wait_for(lambda: len(s.windows()) == 1, "Mail to go once more")
    mac.windows.pop(14)
    mac.app(8, "com.example.Mail", "Mail", running=0)
    wait_for(lambda: mac.said("show", 8), "the new Mail to be asked for")
    # And the one that was not there is asked for when it is.
    mac.app(9, "com.example.Nonesuch", "Nonesuch")
    wait_for(lambda: mac.said("show", 9), "Nonesuch to be asked for")
    assert [m["id"] for m in mac.said("open")] == [1, 3, 6], mac.said("open")
    assert [m["id"] for m in mac.said("show")] == [8, 9], mac.said("show")
    assert [w["title"] for w in s.windows().values()] == ["Note"], s.windows()


def test_mac_app_list(s):
    """--list prints the apps and shows nothing; a name the Mac does not have
    is an end with a word about it."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.app(2, "com.example.browser", "a browser", running=0)
    mac.app(3, "com.example.Odd", "Odd\033]0;x\007\tone")
    mac.window(11, 1, title="Note")

    def told(*argv):
        done = subprocess.run([BIN, "--socket", mac.path, *argv], env=s.env,
                              capture_output=True, text=True, timeout=10)
        return done.returncode, done.stdout, done.stderr
    code, out, _ = told("--list")
    assert code == 0 and out == (
        "a browser\tcom.example.browser\t-\n"
        "Notes\tcom.example.Notes\trunning\n"
        "Odd ]0;x  one\tcom.example.Odd\trunning\n"), (code, out)
    assert not mac.said("show") and not mac.said("open"), mac.heard
    for mac.input, word in ((0, "Accessibility"), (2, "only for looking"), (1, "")):
        err = told("--list")[2]
        assert word in err and ("Accessibility" in err) == (mac.input == 0), (mac.input, err)
    code, out, err = told("Nonesuch")
    assert code == 1 and "no app called Nonesuch" in err and not out, (code, out, err)
    assert told("--list", "Notes")[0] == 2
    mac.apps.clear()
    mac.windows.clear()
    for argv, code in ((("--list",), 0), (("Notes",), 1)):  # (somebody there is to choose)
        got = told(*argv)
        assert got[:2] == (code, "") and "names no apps" in got[2], (argv, got)
    assert not s.windows() and not mac.said("show"), mac.heard


def mac_with_apps(s):
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.app(2, "com.example.Browser", "Browser", running=0)
    return mac


def test_mac_window_tags(s):
    """Neither a picker, a spare number nor a child identifies a lasting place."""
    s.env["WAYLAND_DEBUG"] = "client"
    mac = start(s)
    for n in (1, 0xffff0000, 0xffffffff, 11):
        opened(s, mac, n, 1, title=f"Document-{n}", w=300, h=180)
    opened(s, mac, 12, 1, title="Save", w=200, h=120, role=fakemac.DIALOG, parent=11)
    tags = [line for line in run.read(s.mac_log).splitlines() if ".set_toplevel_tag(" in line]
    assert len(tags) == 1 and '.com.example.Notes.11"' in tags[0] and "Document" not in tags[0], tags
    assert ".com.example.Notes.11" not in str(s.windows())


def test_mac_reopen_windows(s):
    reopen_windows(s, True)


def test_mac_reopen_apps(s):
    reopen_windows(s, False)


def reopen_windows(s, together):
    """One choice of Mac windows reopens two apps, each with two windows.
    Their numbers stay the same even when the titles and order change."""
    home = run.Reopening(s)
    mac = mac_with_apps(s)
    mac.app(2, "com.example.Browser", "Browser")
    mac.icons = {1: b"", 2: b""}
    places = {11: 1, 12: 2, 21: 3, 22: 4}
    for number in places:
        # The smaller one may map first, irrespective of announcement order.
        w, h = (320, 200) if number % 2 == 0 else (1280, 800)
        mac.windows[number] = fakemac.Window(mac, number, number // 10, f"Page {number}", w=w, h=h)

    q = run.Session(f"{s.name}-first", env={**home.env, "QOO_CAN_RESTART": "1"})
    try:
        subprocess.run([BIN, "--socket", mac.path, "--menu" if together else "--launcher"], env=q.env,
                       check=True, capture_output=True, timeout=10)
        wait_for(lambda: mac.conn is None, "the launcher to leave")
        if together:
            home.launch(q, "Mac windows")
        else:
            home.launch(q, "Notes")
            run.titled(q, "Page 12")
            home.launch(q, "Browser")
        for number, desk in places.items():
            w = run.titled(q, f"Page {number}")
            if desk != 1:
                q.cmd("send", w["id"], "desktop", desk)
        q.cmd("quit", "restart", "now")
        assert q.proc.wait(timeout=5) == 85
    finally:
        q.close()
    wait_for(lambda: mac.conn is None, "the first viewer to leave")

    # The other app comes first. Each pair of windows has traded titles.
    mac.windows = dict(reversed(mac.windows.items()))
    for a, b in ((11, 12), (21, 22)):
        mac.windows[a].title, mac.windows[b].title = mac.windows[b].title, mac.windows[a].title
    with home.session("again") as q:
        home.offer(q, 1 if together else 2)
        q.cmd("key", 1, "Return")
        groups, _ = home.card(q)
        names = [name for rows in groups.values() for name, _ in rows]
        expected = ["Mac windows, 4 windows"] if together else ["Browser, 2 windows", "Notes, 2 windows"]
        assert sorted(names) == expected, groups
        q.cmd("key", 1, "Return")
        wait_for(lambda: len(q.windows()) == 4, "all four windows to reopen")
        here = {w["title"]: w["desktop"] for w in q.windows().values()}
        assert here == {mac.windows[n].title: desk for n, desk in places.items()}, here
        home.offer(q, 0)
    wait_for(lambda: mac.conn is None, "the second viewer to leave")
    mac.close()


def test_mac_windows_again(s):
    """Mac windows is chosen again while all of it is here: that leads to the window that
    was typed in last. With no window open there, it says so."""
    mac = mac_with_apps(s)
    for i, app in ((11, 1), (12, 2)):
        mac.windows[i] = fakemac.Window(mac, i, app, f"W{i}", w=300, h=200, color=GREEN)
    command = f"{BIN} --notify --stay --socket {mac.path}"
    s.cmd("spawn", 1, text=command)
    wait_for(lambda: len(s.windows()) == 2, "both windows")
    here = {w["title"]: i for i, w in s.windows().items()}
    s.cmd("focus", 1, here["W11"])
    s.cmd("desktop", 1, 2)
    assert s.cursors()[1]["focus"] is None
    s.cmd("spawn", 1, text=command)
    wait_for(lambda: s.cursors()[1]["focus"] == here["W11"], "to be back in the last one")
    assert s.cursors()[1]["desktop"] == 1 and mac.viewers == 1 and len(s.windows()) == 2
    # Somebody else goes there on a screen of their own.
    alex = run.Own(s, "Alex", home=True)
    s.cmd("spawn", alex.cursor, text=command)
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == here["W11"], "Alex to be there, too")
    for w in list(mac.windows.values()):
        mac.gone(w)
    wait_for(lambda: not s.windows(), "them to go")
    time.sleep(4.2)  # (in the first seconds they may still be on their way)
    s.cmd("spawn", 1, text=command)
    said = wait_for(lambda: s.cmd("notifications")["notifications"], "a word about it")
    assert said[0]["body"].startswith("None of the apps that the Mac shares has a window open"), said


def test_mac_windows_again_after_much_at_once(s):
    """The window typed in last is that also if the keys went to and fro between two apps
    while qoo-mac was busy: each app has its own line, and they are read one by one."""
    mac = mac_with_apps(s)
    for i, app in ((11, 1), (12, 2)):
        mac.windows[i] = fakemac.Window(mac, i, app, f"W{i}", w=300, h=200, color=GREEN)
    command = f"{BIN} --notify --stay --socket {mac.path}"
    s.cmd("spawn", 1, text=f"echo $$ >{s.dir}/pid; exec {command}")
    wait_for(lambda: len(s.windows()) == 2, "both windows")
    here = {w["title"]: i for i, w in s.windows().items()}
    pid = int(run.read(f"{s.dir}/pid"))
    for title in "W11", "W12", "W11", "W12":
        other = "W12" if title == "W11" else "W11"
        time.sleep(0.2)
        os.kill(pid, signal.SIGSTOP)
        for t in title, other, title:
            s.cmd("focus", 1, here[t])
        time.sleep(0.1)
        os.kill(pid, signal.SIGCONT)
        time.sleep(0.2)
        s.cmd("desktop", 1, 2)
        s.cmd("spawn", 1, text=command)
        focus = wait_for(lambda: s.cursors()[1]["focus"], "to be back in one of them")
        assert focus == here[title], f"{title} was the last"


def test_mac_one_connection(s):
    """Who starts another app of the same Mac gets it through the qoo-mac that
    is running, and the window is theirs: on their desktop, with their keys."""
    mac = mac_with_apps(s)
    other = s.new_cursor("ann")
    ids = iter(range(11, 99))

    def bring_up(app):
        if app == 2 or not any(w.app == app for w in mac.windows.values()):
            mac.window(next(ids), app, title=f"Of {app}", w=300, h=200)
    mac.on["open"] = bring_up
    command = f"{BIN} --socket {mac.path}"
    s.cmd("spawn", 1, text=f"{command} Notes 2>{s.dir}/first")
    notes = wait_for(lambda: list(s.windows()), "Notes")[0]
    # Two more at once, by somebody else, while the first is there.
    s.cmd("move", other, 1200, 600)
    s.cmd("spawn", other, text=f"{command} Browser >{s.dir}/second 2>&1; echo $? >>{s.dir}/second")
    wait_for(lambda: len(s.windows()) == 2, "the Browser")
    browser = max(s.windows())
    wait_for(lambda: s.cursors()[other]["focus"] == browser, "it to be Ann's")
    assert s.cursors()[1]["focus"] == notes, s.cursors()
    wait_for(lambda: run.read(f"{s.dir}/second") == "0\n", "the second start to be done")
    assert mac.viewers == 1, mac.viewers
    s.type(other, "hers")
    s.type(1, "mine")
    wait_for(lambda: mac.windows[11].text == "mine" and mac.windows[12].text == "hers", "the words")
    # One that is open and brings up no other: it is gone to.
    s.cmd("spawn", other, text=f"{command} notes")
    wait_for(lambda: s.cursors()[other]["focus"] == notes, "Ann to be in Notes", 5)
    assert len(s.windows()) == 2 and mac.viewers == 1

    def told(*argv):
        done = subprocess.run([BIN, "--socket", mac.path, *argv], env=s.env,
                              capture_output=True, text=True, timeout=10)
        return done.returncode, done.stdout, done.stderr
    assert told("--list") == (0, "Browser\tcom.example.Browser\trunning\n"
                              "Notes\tcom.example.Notes\trunning\n", "")
    code, out, err = told("Nonesuch")
    assert code == 1 and not out and "no app called Nonesuch" in err, (code, out, err)
    # It is killed, and leaves its socket lying about: the next one starts anew.
    first = wait_for(lambda: [w["pid"] for w in s.windows().values()], "its process")[0]
    os.kill(first, 9)
    wait_for(lambda: not s.windows(), "its windows to go")
    mac.windows.clear()
    s.cmd("spawn", 1, text=f"{command} Notes")
    wait_for(lambda: len(s.windows()) == 1 and mac.viewers == 2, "a new one", 10)
    # Several at once make one, too.
    os.kill([w["pid"] for w in s.windows().values()][0], 15)
    wait_for(lambda: not s.windows(), "its windows to go")
    mac.windows.clear()
    starts = [subprocess.Popen([BIN, "--socket", mac.path, name], env=s.env,
                               stderr=subprocess.DEVNULL) for name in ("Notes", "Browser", "Notes")]
    s.helpers += starts
    wait_for(lambda: len(s.windows()) >= 2, "both apps", 10)
    wait_for(lambda: sum(p.poll() is None for p in starts) == 1, "the others to hand over", 10)
    assert mac.viewers == 3, mac.viewers


def test_mac_ends_by_itself(s):
    """When the last window of the apps it was started for has gone, it goes."""
    mac = mac_with_apps(s)
    s.env["QOO_MAC_LINGER"] = "2"
    connect(s, mac, "Notes")
    w = opened(s, mac, 11, 1, title="A", w=300, h=200)
    time.sleep(3.5)
    assert s.viewer.poll() is None
    mac.gone(w)
    assert s.viewer.wait(8) == 0 and "that was all" in run.read(s.mac_log), run.read(s.mac_log)
    connect(s, mac)  # (one for every app stays)
    wait_for(lambda: mac.said("show"), "it to connect")
    time.sleep(5)
    assert s.viewer.poll() is None


def test_mac_is_not_allowed_yet(s):
    """The host may not see windows: that is said, and waited for, although an
    app without windows would be the end otherwise. macOS then wants the host
    to be started anew: that is one more broken line."""
    mac = mac_with_apps(s)
    s.env["QOO_MAC_LINGER"] = "1"
    mac.capture = 0
    connect(s, mac, "Notes")
    wait_for(lambda: "Screen Recording" in run.read(s.mac_log), "the word about it")
    for mac.session in (1, 0, 0):
        mac.status()
    time.sleep(4)
    assert s.viewer.poll() is None, run.read(s.mac_log)
    assert run.read(s.mac_log).count("Screen Recording") == 1, run.read(s.mac_log)
    mac.conn.shutdown(socket.SHUT_RDWR)
    mac.capture = 1
    wait_for(lambda: mac.said("show", 1), "it to ask again", 6)
    a = opened(s, mac, 11, 1, title="A", w=300, h=200, color=BLUE)
    # It is taken away again. The window is not named then, but not gone either.
    mac.capture = 0
    mac.shown = set()
    held, mac.windows = mac.windows, {}
    mac.conn.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: mac.viewers == 3, "it to be connected again", 6)
    time.sleep(7)
    assert titles(s) == ["A" + AWAY], titles(s)
    mac.windows = held
    mac.conn.shutdown(socket.SHUT_RDWR)
    mac.capture = 1
    wait_for(lambda: titles(s) == ["A"], "it to be there again", 8)
    colour(s, "again", *spot(s, a), BLUE)


def test_mac_removing_entries_while_icons_come(s):
    """Turning off launcher entries while a refresh waits for an icon lasts."""
    mac = mac_with_apps(s)
    home = s.env["HOME"] = os.path.join(s.dir, "Home with spaces")
    s.env.pop("XDG_DATA_HOME", None)
    folder = os.path.join(home, ".local", "share", "applications")

    def told(option):
        subprocess.run([BIN, "--socket", mac.path, option], env=s.env, check=True, timeout=5)

    told("--menu")
    connect(s, mac, "--stay")
    wait_for(lambda: mac.said("icon", 2), "the automatic refresh to start", 6)
    told("--no-launcher")
    assert not os.listdir(folder)
    mac._send(fakemac.APP_ICON, 1)
    mac._send(fakemac.APP_ICON, 2)
    mac.notice("icons done")
    wait_for(lambda: "icons done" in run.read(s.mac_log), "the refresh to finish")
    assert not os.listdir(folder), os.listdir(folder)


def test_mac_unsharing_the_last_app(s):
    """After a series of changes to sharing, only Mac windows is left."""
    mac = mac_with_apps(s)
    mac.icons = {1: b"", 2: b""}
    home = s.env["XDG_DATA_HOME"] = os.path.join(s.dir, "my share")
    folder = os.path.join(home, "applications")
    subprocess.run([BIN, "--socket", mac.path, "--menu"], env=s.env, check=True, timeout=5)
    menu = os.listdir(folder)
    connect(s, mac, "--stay")
    wait_for(lambda: len(os.listdir(folder)) == 3, "both apps", 6)
    for i in range(3, 9):
        mac.app(i, "com.example.Images", "Images")
        mac.app_gone(i)
    mac.app_gone(2)
    mac.app_gone(1)
    wait_for(lambda: os.listdir(folder) == menu, "only Mac windows to remain", 5)
    assert s.viewer.poll() is None


def test_mac_launcher_recovers_from_interrupted_writes(s):
    """An interrupted write leaves neither temporary files nor an icon without an entry."""
    mac = mac_with_apps(s)
    home = os.path.join(s.dir, "my share")
    env = {**s.env, "XDG_DATA_HOME": home}
    folder = os.path.join(home, "applications")
    icons = os.path.join(home, "icons", "hicolor", "128x128", "apps")
    image = os.path.join(s.dir, "icon.png")
    Image.new("RGBA", (128, 128), (230, 40, 160, 255)).save(image)
    with open(image, "rb") as f:
        mac.icons = {1: f.read(), 2: b""}

    def told(option):
        subprocess.run([BIN, "--socket", mac.path, option], env=env, check=True, timeout=8)

    told("--launcher")
    icon, = os.listdir(icons)
    name = icon[:-4] + ".desktop"
    # Interrupted after the icon was installed and before the desktop entry was renamed.
    os.rename(os.path.join(folder, name), os.path.join(folder, name + ".qoo-new-aB1234"))
    for root, file in ((icons, icon + ".qoo-new-bC2345"), (icons, "mine.png"), (folder, "mine.desktop"),
                       (icons, icon + ".backup"), (folder, name + ".backup")):
        with open(os.path.join(root, file), "w") as f:
            f.write("mine")
    told("--no-launcher")
    assert set(os.listdir(icons)) == {"mine.png", icon + ".backup"}, os.listdir(icons)
    assert set(os.listdir(folder)) == {"mine.desktop", name + ".backup"}, os.listdir(folder)


def test_mac_launcher_when_the_disk_fills(s):
    """Fail the desktop write after a small icon fits. No orphan icon or partial entry."""
    mac = mac_with_apps(s)
    home = os.path.join(s.dir, "share")
    image = os.path.join(s.dir, "small.png")
    Image.new("RGBA", (1, 1)).save(image)
    with open(image, "rb") as f:
        mac.icons = {1: f.read(), 2: b""}

    limit = """import os, resource, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100))
os.execv(sys.argv[1], sys.argv[1:])
"""
    done = subprocess.run([sys.executable, "-c", limit, BIN, "--socket", mac.path, "--launcher", "Notes"],
                          env={**s.env, "XDG_DATA_HOME": home}, capture_output=True, text=True, timeout=8)
    assert done.returncode == 1 and "cannot write" in done.stderr, done
    assert not any(files for _, _, files in os.walk(home)), list(os.walk(home))


def test_mac_two_starts_together(s):
    """Two starts of Mac windows share one connection."""
    mac = mac_with_apps(s)
    args = [BIN, "--socket", mac.path, "--stay"]
    viewers = [subprocess.Popen(args, env=s.env) for _ in range(2)]
    s.helpers.extend(viewers)
    wait_for(lambda: mac.said("show") and any(p.poll() is not None for p in viewers), "one viewer")
    assert [p.poll() for p in viewers].count(0) == 1
    assert mac.viewers == 1 and len(mac.said("show")) == 1


def test_mac_apps_in_the_launcher(s):
    """The Mac's apps can be put in the launcher here, with their icons. What
    the Mac calls them cannot make an entry do something else."""
    mac = mac_with_apps(s)
    icon = os.path.join(s.dir, "icon.png")
    Image.new("RGBA", (128, 128), (230, 40, 160, 255)).save(icon)
    with open(icon, "rb") as f:
        mac.icons = {1: f.read(), 2: b"not a picture", 3: b"", 4: b"", 5: b""}
    mac.app(3, "com.example.Odd", "Odd\nExec=touch oops\n\\ Näme")
    mac.app(4, "../../com.example.Up", "Up")
    mac.app(5, "com.example.x\"; touch oops", "Quote")
    home = os.path.join(s.dir, "share")
    env = {**s.env, "XDG_DATA_HOME": home}

    def told(*argv, **more):
        done = subprocess.run([BIN, "--socket", mac.path, *argv], env={**env, **more},
                              capture_output=True, text=True, timeout=25)
        return done.returncode, done.stdout, done.stderr

    def entries():
        folder = os.path.join(home, "applications")
        return {name.split(".", 2)[2]: dict(line.split("=", 1) for line in
                run.read(os.path.join(folder, name)).splitlines()[1:])
                for name in os.listdir(folder)}
    code, out, err = told("--launcher")
    assert code == 0 and out == f"3 apps of {mac.path} in the launcher\n" and "2 could not" in err, (out, err)
    made = entries()
    assert sorted(made) == ["com.example.Browser.desktop", "com.example.Notes.desktop",
                            "com.example.Odd.desktop"], made
    notes = made["com.example.Notes.desktop"]
    assert notes["Name"] == "Notes" and notes["StartupWMClass"] == "com.example.Notes", notes
    assert notes["Exec"] == f'"{BIN}" "--notify" "--socket" "{mac.path}" "com.example.Notes"', notes
    assert made["com.example.Odd.desktop"]["Name"] == "OddExec=touch oops Näme", made
    assert os.listdir(f"{home}/icons/hicolor/128x128/apps") == [notes["Icon"] + ".png"]
    assert "Icon" not in made["com.example.Browser.desktop"]
    # One app only; and what the Mac no longer has goes, and nothing else does.
    with open(f"{home}/applications/mine.desktop", "w") as f:
        f.write("[Desktop Entry]\nX-Qoo-Mac=" + mac.path + "\n")
    mac.app_gone(3)
    assert told("--launcher", "Notes")[1].startswith("1 app of")
    assert len(os.listdir(f"{home}/applications")) == 4
    assert "1 no longer there" in told("-L")[1]
    assert len(os.listdir(f"{home}/applications")) == 3
    # It names none: that may be for now only, so what is there stays.
    apps, mac.apps = mac.apps, {}
    code, out, err = told("-L")
    assert code == 1 and not out and "names no apps" in err and "--no-launcher" in err, (code, out, err)
    assert len(os.listdir(f"{home}/applications")) == 3
    mac.apps = apps
    # An app that goes while its icon is awaited does not keep the others waiting.
    mac.on["icon"] = lambda app: app == 1 and mac.app_gone(2)
    began, late = time.monotonic(), mac.icons.pop(2)
    code, out, _ = told("-L")
    assert code == 0 and out.startswith("1 app of") and time.monotonic() - began < 5, out
    mac.on.clear()
    mac.icons[2] = late
    mac.app(2, "com.example.Browser", "Browser", running=0)
    assert told("-L")[1].startswith("2 apps of")
    code, out, _ = told("--no-launcher")
    assert code == 0 and out.startswith("2 apps of") and os.listdir(f"{home}/applications") == ["mine.desktop"]
    assert not os.listdir(f"{home}/icons/hicolor/128x128/apps")
    code, _, err = told("-p", "a $(touch oops)", "-L")
    assert code == 1 and "cannot have" in err, err
    assert not mac.said("show") and not mac.said("open")
    # The entries start the qoo-mac that is running, as that one was started: so
    # it is that one which has to be possible in an entry.
    odd = os.path.join(s.runtime, "a $(b)")
    connect(s, mac, "-p", odd, "Notes")
    wait_for(lambda: mac.said("open"), "it to connect")
    code, _, err = told("-L")
    assert code == 1 and "cannot have" in err and not os.listdir(
        f"{home}/icons/hicolor/128x128/apps"), err
    s.viewer.terminate()
    assert s.viewer.wait(5) == 0
    mac.heard.clear()
    # In qoo: picked from the launcher, it opens, with its icon in the bar.
    told("--launcher", XDG_DATA_HOME=s.env.get("XDG_DATA_HOME") or
         os.path.join(s.env["HOME"], ".local/share"))
    mac.on["open"] = lambda app: mac.window(11, app, title="From the launcher", w=300, h=200)
    s.cmd("key", 1, "alt+space")
    s.type(1, "notes")
    wait_for(lambda: "Notes" in str(s.cmd("launcher", 1)), "it to be found")
    s.type(1, "\n")
    w = wait_for(lambda: list(s.windows().values()), "its window", 10)[0]
    assert w["title"] == "From the launcher" and w["focused_by"] == [1], w
    item = next(i for i in s.cmd("panel")["items"] if i["kind"] == "window")
    wait_for(lambda: any(near(s.pixel("icon", item["x"] + dx, 17), (230, 40, 160), 30)
                         for dx in range(6, 26, 4)), "its icon in the bar")


PRETEND_SSH = '''#!/usr/bin/env python3
import os, socket, sys, threading
with open({said!r}, "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
s = socket.socket(socket.AF_UNIX)
try:
    s.connect({mac!r})
except OSError:
    print("qoo-mac-host: No local sharing session", file=sys.stderr)
    sys.exit({status})
def copy(read, write):
    while data := read(65536):
        write(data)
    os._exit(0)
threading.Thread(target=copy, args=(lambda n: os.read(0, n), s.sendall)).start()
copy(s.recv, lambda data: os.write(1, data))
'''


def pretend_ssh(s, mac, status=1):
    """An ssh that gets to this Mac, or exits like that if nothing is shared there.
    Returns the file that says how it was started each time."""
    path, said = os.path.join(s.runtime, "bin", "ssh"), os.path.join(s.runtime, "said")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(PRETEND_SSH.format(said=said, mac=mac, status=status))
    os.chmod(path, 0o755)
    s.env["PATH"] = os.path.dirname(path) + ":" + os.environ["PATH"]
    return said


def test_mac_entry_in_the_launcher(s):
    """One entry for the Mac, put there before it was ever reached. Picked while
    nothing is shared there, it says what to do and waits; then the windows come, and
    the apps join it in the launcher, for as long as they are shared."""
    path = os.path.join(s.runtime, "mac.sock")
    said = pretend_ssh(s, path)
    data = s.env["XDG_DATA_HOME"] = os.path.join(s.dir, "share")
    config = s.env["XDG_CONFIG_HOME"] = os.path.join(s.dir, "config")
    told = lambda *argv: subprocess.run([BIN, *argv], env=s.env, capture_output=True, text=True, timeout=10)
    names = lambda: sorted(re.search("^Name=(.*)$", run.read(os.path.join(data, "applications", f)), re.M)[1]
                           for f in os.listdir(os.path.join(data, "applications")) if f.endswith(".desktop"))
    done = told("--menu", "studio")
    assert done.returncode == 0 and "Mac windows" in done.stdout and names() == ["Mac windows"], done
    assert not os.path.exists(said), "it needs no Mac for that"
    assert told("--menu", "studio", "Notes").returncode == 2 and told("--menu", "-L", "studio").returncode == 2
    entry = run.read(os.path.join(data, "applications", os.listdir(os.path.join(data, "applications"))[0]))
    line = re.search("^Exec=(.*)$", entry, re.M)[1]
    assert line == f'"{BIN}" "--notify" "--stay" "studio"', line
    s.mac_log = os.path.join(run.OUT, f"{s.name}-qoo-mac.log")

    def pick():
        with open(s.mac_log, "w") as log:
            s.viewer = subprocess.Popen(["sh", "-c", "exec " + line], env=s.env, stdout=log, stderr=log)
        s.helpers.append(s.viewer)
    pick()
    word = wait_for(lambda: s.cmd("notifications")["notifications"], "a word")[0]
    assert "Share My Apps via SSH" in word["body"] and word["summary"] == "The Mac studio", word
    wait_for(lambda: len(run.read(said).splitlines()) == 3, "it to look again", 12)
    assert len(s.cmd("notifications")["notifications"]) == 1 and s.viewer.poll() is None
    assert not any("-F" in l.split() for l in run.read(said).splitlines())
    # Who picks it again meanwhile hears that it waits.
    done = told("studio")
    assert done.returncode == 1 and "still waiting for sharing" in done.stderr, done
    # How to get there is kept with qoo's settings, if it is.
    os.makedirs(os.path.join(config, "qoo"))
    open(os.path.join(config, "qoo", "mac.ssh"), "w").close()
    mac = mac_with_apps(s)
    icon = os.path.join(s.dir, "icon.png")
    Image.new("RGBA", (128, 128), (230, 40, 160, 255)).save(icon)
    with open(icon, "rb") as f:
        mac.icons = {1: f.read(), 2: b"", 3: b""}
    mac.windows[21] = fakemac.Window(mac, 21, 1, "Shared", w=300, h=200, color=GREEN)
    wait_for(lambda: titles(s) == ["Shared"], "its window", 15)
    assert f" -F {config}/qoo/mac.ssh -- studio " in run.read(said).splitlines()[-1], run.read(said)
    wait_for(lambda: names() == ["Browser", "Mac windows", "Notes"], f"the apps beside it: {names()}")
    mac.app(3, "com.example.Maps", "Maps")
    wait_for(lambda: names() == ["Browser", "Mac windows", "Maps", "Notes"], "one more")
    mac.app_gone(2)
    wait_for(lambda: names() == ["Mac windows", "Maps", "Notes"], "one to go")
    assert s.viewer.poll() is None and titles(s) == ["Shared"], run.read(s.mac_log)
    # (Its windows stay whatever happens to the entries.)
    done = told("--no-launcher", "studio")
    assert done.returncode == 0 and names() == [], names()
    mac.app(4, "com.example.Mail", "Mail")
    time.sleep(2.5)
    assert names() == [] and titles(s) == ["Shared"], "nobody wants them there any more"
    s.viewer.terminate()
    assert s.viewer.wait(5) == 0
    # If it is ssh that finds no way, there is nothing to wait for.
    mac.close()
    wait_for(lambda: not s.windows(), "everything to go")
    pretend_ssh(s, path, 255)
    [s.cmd("dismiss", n["id"]) for n in s.cmd("notifications")["notifications"]]
    pick()
    assert s.viewer.wait(5) == 1
    assert "cannot be reached" in wait_for(lambda: s.cmd("notifications")["notifications"], "a word")[0]["body"]


SETUP_SSH = r"""#!/bin/sh
# An ssh to a pretend Mac, whose user has $THERE as home. With a password (no key) it does what
# it is asked to there. With the key it does what the line for that key says, as sshd does.
key=yes
for word; do [ "$word" != PubkeyAuthentication=no ] || key=; last=$word; done
export HOME="$THERE"
cd
if [ -z "$key" ]; then
	echo asked >>passwords
	[ ! -e wrong-password ] || { echo "Permission denied" >&2; exit 255; }
	exec sh -c "$last"
fi
line=$(grep -v "^#" .ssh/authorized_keys 2>/dev/null | grep -aF "$(cut -d ' ' -f 2 "$KEY.pub")" | head -n 1)
[ -n "$line" ] || { echo "Permission denied (publickey)" >&2; exit 255; }
case "$line" in *command=*) ;; *) exit ;; esac # (a login, whose shell has nothing to read)
line=${line#*command=\"} line=${line%\" ssh-ed25519 *}
exec sh -c "$(printf '%s' "$line" | sed 's/\\"/"/g')"
"""


class ToTheMac:
    """What mac/this-mac.sh finds: a machine whose user has `here` as home, and a Mac with `there`."""
    THEIRS, OURS, OTHER = ("AAAAC3NzaC1lZDI1NTE5AAAAI" + end * 43 for end in "tmo")  # (keys, as ssh writes them)
    APP = "$HOME/Applications/Qoo Mac Host.app/Contents/MacOS/qoo-mac-host"

    def __init__(self, s):
        self.here, self.there, tools = (os.path.join(s.runtime, name) for name in ("here", "there", "tools"))
        for folder in self.here, self.there, tools:
            os.mkdir(folder)
        self.tool(f"{tools}/ssh", SETUP_SSH)
        self.tool(f"{tools}/ssh-keyscan", '#!/bin/sh\n[ ! -e "$THERE/off" ] || exit 0\nfor a; do :; done\n'
                                          f'echo "$a ssh-ed25519 {self.THEIRS}"\n')
        self.tool(f"{tools}/ssh-keygen", f"""#!/bin/sh
if [ "$1" = -lf ]; then echo "256 SHA256:pretend no comment (ED25519)"; exit; fi
for a; do :; done
echo secret >"$a"; echo "ssh-ed25519 {self.OURS} qoo Mac windows" >"$a.pub"
""")
        self.data, self.config = f"{self.here}/.local/share", f"{self.here}/.config/qoo"
        self.key, self.keys = f"{self.here}/.ssh/qoo-mac-window", f"{self.there}/.ssh/authorized_keys"
        self.env = {**s.env, "HOME": self.here, "THERE": self.there, "KEY": self.key, "QOO_MAC": BIN,
                    "PATH": f"{tools}:{os.environ['PATH']}", "XDG_CONFIG_HOME": f"{self.here}/.config",
                    "XDG_DATA_HOME": self.data}

    def tool(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def line(self, key=OURS, called=" qoo Mac windows", app=APP):
        """What lets that key start the host there, and nothing else."""
        return f'restrict,command="exec \\"{app}\\" --stdio" ssh-ed25519 {key}{called}'

    def setup(self, answers, *argv):
        done = subprocess.run(["sh", "mac/this-mac.sh", *argv], env=self.env, cwd=run.ROOT, input=answers,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        return done.returncode, done.stdout


def test_mac_setup(s):
    """For a qoo in a virtual machine on a Mac: one question, a look at the Mac's key and its
    password, and then the Mac's windows are an entry in Apps. What was in the Mac's own files
    stays, and once more puts nothing there twice."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    mac.app(1, "com.example.Notes", "Notes")
    way = ToTheMac(s)
    there, data, config, keys, setup, line = way.there, way.data, way.config, way.keys, way.setup, way.line()
    entry = lambda: [run.read(os.path.join(data, "applications", f)) for f in os.listdir(f"{data}/applications")
                     if "Name=Mac windows" in run.read(os.path.join(data, "applications", f))]

    # Nobody there, no name given, or not that Mac: nothing comes of it.
    open(f"{there}/off", "w").close()
    code, text = setup("alex\n")
    assert code == 1 and "_gateway does not answer" in text and "Remote Login" in text, text
    os.unlink(f"{there}/off")
    assert setup("\n")[0] == 1 and setup("alex\nno\n")[0] == 1
    assert not os.path.exists(data) and not os.path.exists(f"{there}/.ssh") and not os.path.exists(f"{config}/mac.ssh")
    # The password was wrong: it says what to do by hand.
    os.mkdir(f"{there}/.ssh")
    with open(keys, "w") as f:
        f.write("ssh-ed25519 AAAAother somebody")  # (and no end of line)
    open(f"{there}/wrong-password", "w").close()
    code, text = setup("alex\nyes\n")
    assert code == 1 and line in text and run.read(keys) == "ssh-ed25519 AAAAother somebody", text
    assert not os.path.exists(data), "an entry that gets nowhere"
    os.unlink(f"{there}/wrong-password")

    # The app is not there yet. What there was of keys is as it was, and ours once.
    for _ in range(2):
        code, text = setup("alex\nyes\n")
        assert code == 0 and "SHA256:pretend" in text and "add apps and switch them on" in text, text
        assert run.read(keys).splitlines() == ["ssh-ed25519 AAAAother somebody", line], run.read(keys)
    assert os.listdir(f"{there}/.ssh") == ["authorized_keys"], os.listdir(f"{there}/.ssh")
    ssh = run.read(f"{config}/mac.ssh")
    assert "HostName _gateway" in ssh and "User alex" in ssh and ssh.count("Host mac\n") == 1, ssh
    assert "StrictHostKeyChecking yes" in ssh and way.THEIRS in run.read(f"{config}/mac.known_hosts")
    assert len(entry()) == 1 and '"--command=super"' in entry()[0] and '"mac"' in entry()[0], entry()

    # And now it is, and shares something.
    # (It was put elsewhere, and the line for it is one that somebody has put there.)
    host = "Applications/Qoo Mac Host.app/Contents/MacOS/qoo-mac-host"
    with open(keys, "w") as f:
        f.write(line.replace("$HOME/", "/nowhere/") + "\nssh-ed25519 AAAAother somebody\n")
    way.tool(f"{there}/{host}", PRETEND_SSH.format(said=f"{there}/said", mac=mac.path, status=1))
    assert setup("", "alex@mac.example")[0] == 1, "nobody compared the key"
    code, text = setup("yes\n", "alex@mac.example")
    assert code == 0 and "It works" in text and "  Notes\n" in text, text
    assert run.read(keys).splitlines() == ["ssh-ed25519 AAAAother somebody", line], run.read(keys)
    # Once it starts something there is no password to ask for.
    asked = run.read(f"{there}/passwords")
    code, text = setup("yes\n", "alex@mac.example")
    assert code == 0 and "It works" in text and "password" not in text and run.read(f"{there}/passwords") == asked, text
    assert set(run.read(f"{there}/said").split()) == {"--stdio"}, run.read(f"{there}/said")
    assert "HostName mac.example" in run.read(f"{config}/mac.ssh")
    mac.windows[11] = fakemac.Window(mac, 11, 1, "Page", w=300, h=200, color=GREEN)
    command = re.search("^Exec=(.*)$", entry()[0], re.M)[1]
    with open(os.path.join(run.OUT, f"{s.name}-qoo-mac.log"), "w") as log:
        s.viewer = subprocess.Popen(["sh", "-c", "exec " + command], env=way.env, stdout=log, stderr=log)
    s.helpers.append(s.viewer)
    wait_for(lambda: [w["title"] for w in s.windows().values()] == ["Page"], "the Mac's window", 15)


def test_mac_setup_is_for_its_own_line(s):
    """That file at the Mac has the lines of other machines, too, and maybe what lets its owner in. Whatever this
    machine's key is, and whatever it is called, all of those are there afterwards as they were, to the byte."""
    way = ToTheMac(s)
    ours, other, line = way.OURS, way.OTHER, way.line
    # (One has a letter that is no UTF-8, and the last one no end of line.)
    others = b"\n".join([
        line(other).encode(), line("AAAAC3NzaC1lZDI1NTE5AAAAI" + "n" * 43, "", "/Applications/Host").encode(),
        f"ssh-ed25519 {other[:-1]}p somebody at home".encode(), b"",
        "ssh-rsa AAAAB3NzaC1yc2E J\xf6rg".encode("latin-1"),
        f"# ssh-ed25519 {ours} qoo Mac windows, until May".encode(), b"  # and these:",
        b'from="10.0.0.0/8",command="uptime" ecdsa-sha2-nistp256 AAAAE2VjZHNh  me ssh-ed25519 me '])
    os.makedirs(os.path.dirname(way.keys))
    os.makedirs(os.path.dirname(way.key))

    def put(path, what):
        with open(path, "wb") as f:
            f.write(what if isinstance(what, bytes) else what.encode())

    def now():
        with open(way.keys, "rb") as f:
            return f.read()

    def key(public):
        put(way.key, "secret\n")
        os.path.exists(way.key + ".pub") and os.unlink(way.key + ".pub")
        public is None or put(way.key + ".pub", public)

    asked = lambda: os.path.exists(f"{way.there}/passwords")
    for called in (" qoo Mac windows", "", " me", " me ssh-ed25519 ", " a b  ssh-ed25519 somebody", " exec",
                   " J\xf6rg's \"own\" $HOME \\", " me\nssh-ed25519 " + other + " another"):
        key(f"ssh-ed25519 {ours}{called}\n")
        mine = line(called=called.split("\n")[0].rstrip()).encode() + b"\n"
        # There is none of ours; it is there, for where the app is not; and it is there as it should be.
        for before, after in ((others, others + b"\n" + mine), (b"", mine), (None, mine),
                              (b"\n".join((line(called=" old", app="/old").encode(), others, line().encode(), b"#")),
                               others + b"\n#\n" + mine), (others + b"\n" + mine + b"#", others + b"\n" + mine + b"#")):
            put(way.keys, before) if before is not None else os.unlink(way.keys)
            code, text = way.setup("yes\n", "alex")
            assert code == 0 and "password" in text and now() == after, (called, before, now(), text)
            assert os.listdir(os.path.dirname(way.keys)) == ["authorized_keys"], os.listdir(os.path.dirname(way.keys))
    shutil.rmtree(way.config)
    shutil.rmtree(way.data)
    os.unlink(f"{way.there}/passwords")

    # That key is there for something else. The first line for it is the one that counts.
    key(f"ssh-ed25519 {ours} me\n")
    for its in (line().replace("restrict,", 'from="10.0.0.0/8",restrict,'), line().replace("exec", "nice"),
                line().replace(" --stdio", " --stdio --all"), f'command="nothing-like-it" ssh-ed25519 {ours}'):
        put(way.keys, others + b"\n" + its.encode())
        code, text = way.setup("yes\n", "alex")
        assert code == 1 and "of another kind for this same key" in text and not os.path.exists(way.data), (its, text)
        assert now() == others + b"\n" + its.encode(), (its, now())
    os.unlink(f"{way.there}/passwords")
    its = f"\nssh-ed25519 {ours} me\n".encode()  # (they come in with it: that works, and is not what this is for)
    put(way.keys, others + its)
    way.setup("yes\n", "alex")
    assert now() == others + its and not asked(), now()
    shutil.rmtree(way.config)

    # It is no such key, or not all of one, or nobody can tell: it says so before anything is done.
    put(way.keys, others)
    for public in (f"ssh-rsa AAAAB3NzaC1yc2E{'m' * 300} me\n", f"ecdsa-sha2-nistp256 AAAAE2VjZHNh{'m' * 80} me\n",
                   f"sk-ssh-ed25519@openssh.com {ours} me\n", f'from="10.0.0.0/8" ssh-ed25519 {ours} me\n',
                   f"ssh-ed25519 {ours[:25]} me\n", f"ssh-ed25519 {ours[:-1]}* me\n", "ssh-ed25519\n",
                   f"\nssh-ed25519 {ours}\n", "", None):
        key(public)
        code, text = way.setup("yes\n", "alex")
        assert code == 1 and ("is no ed25519 key" if public is not None else "ssh-keygen -y -f") in text, (public, text)
        assert now() == others and not asked() and not os.path.exists(way.config), (public, now())
    os.unlink(way.key)
    put(way.key + ".pub", f"ssh-ed25519 {ours} me\n")
    code, text = way.setup("yes\n", "alex")
    assert code == 1 and "goes with it" in text and now() == others and not asked(), text
    assert run.read(way.key + ".pub") == f"ssh-ed25519 {ours} me\n" and not os.path.exists(way.key)


def test_mac_says_it_in_qoo(s):
    """Started where nobody sees a terminal, what goes wrong is said in a
    notification; and a Mac that never stops complaining is not heard for ever."""
    there = lambda: s.cmd("notifications")["notifications"]
    said = lambda: [(n["summary"], n["body"]) for n in there()]
    clear = lambda: [s.cmd("dismiss", n["id"]) for n in there()]
    s.env["PATH"] = os.path.join(s.runtime, "bin") + ":" + s.env.get("PATH", os.environ["PATH"])
    os.mkdir(os.path.join(s.runtime, "bin"))
    with open(os.path.join(s.runtime, "bin", "ssh"), "w") as f:
        f.write("#!/bin/sh\nexit 255\n")
    os.chmod(f.name, 0o755)
    assert subprocess.run([BIN, "--notify", "me@mac", "Notes"], env=s.env, timeout=5).returncode == 1
    wait_for(lambda: said() == [("The Mac me@mac", "It cannot be reached. Is it on and awake, with "
                                 "Remote Login switched on? In a terminal this says more: qoo-mac me@mac")],
             f"the word: {said()}")
    s.screenshot("word")
    clear()
    mac = mac_with_apps(s)
    mac.input = 0
    connect(s, mac, "--notify", "Notes")
    opened(s, mac, 11, 1, title="A", w=300, h=200)
    title = "Mac windows"
    wait_for(lambda: len(said()) == 1 and "Accessibility" in said()[0][1], "a word about input")
    clear()
    mac.notice("Something \\n opened \u00e9\n" + "\u00fc" * 400)
    wait_for(lambda: said(), "the Mac's word")
    assert said()[0][0] == title and said()[0][1].startswith("Something \\n opened \u00e9 \u00fc"), said()
    clear()
    done = subprocess.run([BIN, "--socket", mac.path, "--notify", "Nonesuch"], env=s.env, timeout=5)
    wait_for(lambda: said(), "the word about Nonesuch")
    assert said()[0][1].startswith("The Mac has no app called Nonesuch") and done.returncode == 1, said()
    clear()
    assert subprocess.run([BIN, "--notify", "--socket", mac.path, "\\nowhere\nnow"], env=s.env,
                          timeout=5).returncode == 1
    wait_for(lambda: said(), "a word with odd letters")
    assert "called \\nowhere\nnow," in said()[0][1], said()
    clear()
    # What it says next takes the place of what it said before, and is not lost among it.
    mac.notice("First")
    wait_for(lambda: [x[1] for x in said()] == ["First"], "the first word")
    mac.notice("Second", 11)
    wait_for(lambda: [x[1] for x in said()] == ["Second"], "the second in its place")
    mac.answer = fakemac.NO_TURN
    s.click_window(1, next(iter(s.windows())))
    mac.notice("Third")
    wait_for(lambda: [x[1] for x in said()] == ["Third"], "the third")
    for i in range(50):
        mac.notice(f"Complaint {i}")
    wait_for(lambda: "Complaint 49" in run.read(s.mac_log), "all to be read")
    time.sleep(0.2)
    assert len(said()) == 1 and int(said()[0][1].split()[1]) < 20, said()


def test_mac_says_it_at_home(s):
    """What there is to say of windows on somebody's own desktop is said to them, not on
    the monitor."""
    alex = run.Own(s, "Alex", home=True)
    mac = mac_with_apps(s)
    mac.input = 2
    mac.windows[11] = fakemac.Window(mac, 11, 1, "Page", w=300, h=200, color=GREEN)
    s.cmd("spawn", alex.cursor, text=f"exec {BIN} --socket {mac.path} --notify Notes")
    w = wait_for(lambda: next((w for w in s.windows().values() if w["title"] == "Page"), None), "it at home")
    assert w["home"] == alex.who, w
    before = s.pixel("before", 1500, 70)
    mac.notice("A dialog is open", 11)
    wait_for(lambda: run.recent_dot(s, alex), "a word for Alex")
    assert not s.cmd("notifications")["notifications"] and s.pixel("after", 1500, 70) == before
    alex.cmd("click", *alex.item("clock"))
    rows = [r["label"] for r in run.sheet(s, alex.cursor)["rows"] if r["id"].startswith("notice-")]
    assert any("A dialog is open" in r for r in rows), rows


def test_mac_options(s):
    """It says what is wrong instead of starting."""
    def told(*argv):
        done = subprocess.run([BIN, *argv], env=s.env, capture_output=True, text=True, timeout=10)
        return done.returncode, done.stdout + done.stderr
    assert told() [0] == 2 and "usage" in told()[1]
    assert told("--help")[0] == 0 and re.match(r"qoo-mac \d", told("--version")[1])
    assert told("--scale", "9", "mac")[0] == 2 and told("--command", "tab", "mac")[0] == 2
    assert told("-oProxyCommand=true")[0] == 2 and told("--", "-oProxyCommand=true")[0] == 2
    # What runs on the Mac. Like the real one, this ssh makes one line of the
    # words after the name, for a shell in the home folder there.
    home = os.path.join(s.runtime, "home")
    odd = "Bob's $(touch oops) `touch oops`; \\"
    for name, text in (("bin/ssh", 'while [ "$1" != -- ]; do shift; done; shift\n'
                        f'echo "to [$1]" >&2; shift; cd "{home}" && exec sh -c "$*"\n'),
                       ("bin/qoo-mac-host", 'echo "found by name [$*]" >&2\n'),
                       (f"home/{odd}/host", 'echo "found by path [$*]" >&2\n')):
        path = os.path.join(s.runtime, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(path, 0o755)
    s.env["PATH"] = os.path.join(s.runtime, "bin") + ":" + s.env.get("PATH", os.environ["PATH"])
    for options, how in ((), "name"), (("-p", f"{odd}/host"), "path"), \
            (("--program", f"{home}/{odd}/host"), "path"):
        code, text = told(*options, "me@mac", "Notes")
        assert code == 1 and f"to [me@mac]\nfound by {how} [--stdio]\n" in text, text
    assert os.listdir(home) == [odd], os.listdir(home)
    code, text = told("--socket", "/nowhere")
    assert code == 1 and "cannot reach /nowhere" in text, text


def honest(test):
    """The test, and then: did qoo-mac keep to the agreement all along?"""
    @functools.wraps(test)
    def run_it(s):
        try:
            test(s)
        finally:
            wrong = [w for mac in getattr(s, "macs", []) for w in mac.wrong]
        assert not wrong, wrong
    return run_it


def copied_in_qoo(s, cursor, data, *types):
    """This cursor copies something. The one who has it is returned."""
    path = os.path.join(s.dir, f"copied-{time.monotonic_ns()}")
    with open(path, "wb") as f:
        f.write(data)
    s.cmd("spawn", cursor, text=f"sh -c 'echo $$ > {path}.pid; exec wl-copy --foreground {' '.join(types)} < {path}'")
    pid = int(wait_for(lambda: os.path.exists(path + ".pid") and run.read(path + ".pid").strip(), "wl-copy"))
    time.sleep(0.4)
    return pid


def pastes(s, mac, w, cursor=1):
    """Command+V in this window; what comes of it."""
    before = len(mac.pastes)
    s.cmd("key", cursor, "super+v")
    return wait_for(lambda: mac.pastes[before:], "it to be pasted", 6)[0]


def on_the_mac(s, mac, w, what, cursor=1):
    """The cursor goes to this window, and the Mac hears what it could paste."""
    s.click_window(cursor, w.here)
    wait_for(lambda: s.cursors()[cursor]["focus"] == w.here, "the focus")
    return wait_for(lambda: (c := mac.clips.get(w.instance)) and c["what"] == what and c,
                    f"{what} to be on the clipboard ({mac.clips.get(w.instance)})")


def test_mac_paste(s):
    """What a cursor copied in qoo can be pasted in a Mac app, and each cursor
    pastes its own. Until then the Mac knows only that there is something."""
    mac = start(s, "--command", "super")
    a = opened(s, mac, 11, 1, title="A", w=300, h=200)
    b = opened(s, mac, 21, 2, title="B", w=300, h=200)
    put(s, mac, a, 100, 100)
    put(s, mac, b, 600, 100)
    s.click_window(1, a.here)
    copied_in_qoo(s, 1, "Grüße,\nzwei Zeilen".encode())
    s.click_window(1, a.here)
    s.cmd("key", 1, "super+v")
    wait_for(lambda: mac.said("key", 11, letter=ord("v"), down=0), "a key like others")
    assert not mac.said("clip"), "it is off"
    mac.clipboard = 1
    mac.status()
    on_the_mac(s, mac, a, fakemac.TEXT)
    assert not mac.said("clip_data")
    assert pastes(s, mac, a) == "Grüße,\nzwei Zeilen" == a.text, a.text
    # The other cursor has nothing; then it has its own.
    two = s.new_cursor("agent")
    on_the_mac(s, mac, b, fakemac.NOTHING, two)
    assert pastes(s, mac, b, two) == "nothing there"
    copied_in_qoo(s, two, b"the agent's")
    on_the_mac(s, mac, b, fakemac.TEXT, two)
    assert pastes(s, mac, b, two) == "the agent's"
    assert pastes(s, mac, a) == "Grüße,\nzwei Zeilen"
    # The same window, the other cursor.
    s.cmd("focus", two, "none")
    before = mac.clips[b.instance]["serial"]
    s.click_window(1, b.here)
    wait_for(lambda: mac.clips[b.instance]["serial"] > before, "the Mac to know")
    assert pastes(s, mac, b) == "Grüße,\nzwei Zeilen"
    # The Mac may ask only when somebody pastes.
    time.sleep(2.2)
    before, count = len(mac.pastes), len(mac.said("clip_data"))
    mac.want(b.instance, mac.clips[b.instance]["serial"])
    mac.want(a.instance, 1)
    mac.want(777, 1)
    wait_for(lambda: len(mac.pastes) == before + 3, "the answers")
    assert len(mac.said("clip_data")) == count + 3
    assert mac.pastes[before:] == [1, 1, 1], mac.pastes
    # The line breaks: all of it is told anew.
    mac.conn.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: mac.viewers == 2 and mac.clips.get(b.instance), "the Mac to know again", 8)
    assert pastes(s, mac, b) == "Grüße,\nzwei Zeilen"
    # Switched off, and on.
    mac.clipboard = 0
    mac.status()
    count = len(mac.said("clip"))
    s.click_window(1, a.here)
    time.sleep(0.3)
    assert len(mac.said("clip")) == count
    mac.clipboard = 1
    mac.status()
    wait_for(lambda: len(mac.said("clip")) == count + 1, "the Mac to know")
    assert pastes(s, mac, a) == "Grüße,\nzwei Zeilen"


def test_mac_paste_nothing_wrong(s):
    """Too long, not text, or never there: the Mac gets one answer to each
    question, and never waits for anything else because of it."""
    mac = start(s, "--command", "super")
    mac.clipboard = 1
    mac.status()
    w = opened(s, mac, 11, 1, title="A", w=300, h=200)
    whole = "é" * (1 << 19)
    for data, types, came in ((whole.encode(), (), whole), (whole.encode() + b"!", (), 2),
                              (b"caf\xe9", ("--type", "text/plain"), 1), (b"", (), None)):
        copied_in_qoo(s, 1, data, *types)
        if came is None:
            continue
        on_the_mac(s, mac, w, fakemac.TEXT)
        got = pastes(s, mac, w)
        assert got == came, f"{len(data)} bytes: {got if isinstance(got, int) else len(got)}"
        w.text = ""  # (it would take the pretend Mac a while to draw)
    copied_in_qoo(s, 1, b"\x89PNG", "--type", "image/png")
    on_the_mac(s, mac, w, fakemac.NOTHING)
    # Whoever has it does not answer.
    owner = copied_in_qoo(s, 1, b"late")
    on_the_mac(s, mac, w, fakemac.TEXT)
    os.kill(owner, signal.SIGSTOP)
    try:
        before, began = len(mac.pastes), time.monotonic()
        s.cmd("key", 1, "super+v")
        wait_for(lambda: mac.said("key", 11, letter=ord("v"), down=0), "the key")
        for _ in range(6):
            mac.want(w.instance, mac.clips[w.instance]["serial"])
        s.type(1, "on")
        wait_for(lambda: w.text.endswith("on"), "it to go on", 1)
        wait_for(lambda: len(mac.pastes) == before + 7, "all the answers", 5)
        assert mac.pastes[before:] == [1] * 7 and 1.5 < time.monotonic() - began < 4, mac.pastes[before:]
        # The Mac is locked before the text has come: then it does not come.
        s.cmd("key", 1, "super+v")
        wait_for(lambda: mac.wanted.get(mac.clips[w.instance]["serial"]), "it to ask")
        time.sleep(0.2)
        mac.status(1)
        wait_for(lambda: "locked" in titles(s)[0], "the title")
    finally:
        os.kill(owner, signal.SIGCONT)
    wait_for(lambda: len(mac.pastes) == before + 8, "the answer")
    assert mac.pastes[-1] == 1, mac.pastes[-1]
    with mac.lock:
        mac.status(0)
        mac.draw(w)
    wait_for(lambda: titles(s) == ["A"], "the title")
    assert pastes(s, mac, w) == "late"
    # The line breaks while it is on its way.
    os.kill(owner, signal.SIGSTOP)
    s.cmd("key", 1, "super+v")
    wait_for(lambda: mac.wanted.get(mac.clips[w.instance]["serial"]), "it to ask")
    mac.conn.shutdown(socket.SHUT_RDWR)
    time.sleep(0.2)
    os.kill(owner, signal.SIGCONT)
    wait_for(lambda: mac.viewers == 2 and mac.clips.get(w.instance), "it to be back", 8)
    assert pastes(s, mac, w) == "late"


def test_mac_paste_only_what_was_meant(s):
    """Command+V is good for the text that was there as it was typed, once, and
    only as long as nothing has changed. The pretend Mac asks for more."""
    mac = start(s, "--command", "super")
    mac.clipboard, mac.asks = 1, False
    mac.status()
    a = opened(s, mac, 11, 1, title="A", w=300, h=200)
    b = opened(s, mac, 12, 1, title="B", w=300, h=200)
    put(s, mac, a, 100, 100)
    put(s, mac, b, 600, 100)
    assert a.instance == b.instance

    def typed(key="super+v"):
        count = len(mac.said("key", down=0))
        s.cmd("key", 1, key)
        wait_for(lambda: len(mac.said("key", down=0)) >= count + len(key.split("+")), key)

    def serial():
        return mac.clips[a.instance]["serial"]

    def asked(which=None):
        before = len(mac.pastes)
        mac.want(a.instance, which or serial())
        return wait_for(lambda: mac.pastes[before:], "the answer", 1)[0]
    copied_in_qoo(s, 1, b"first")
    on_the_mac(s, mac, a, fakemac.TEXT)
    assert asked() == 1, "nobody has typed anything"
    typed()
    assert [asked(), asked()] == ["first", 1], "once for each"
    for key in ("ctrl+super+v", "ctrl+v", "super+c", "super+b"):
        typed(key)
        assert asked() == 1, key
    typed("shift+super+v")
    assert asked() == "first", "that is one as well"
    # Something else is copied between the key and the question.
    typed()
    old = serial()
    copied_in_qoo(s, 1, b"second")
    on_the_mac(s, mac, a, fakemac.TEXT)
    wait_for(lambda: serial() > old and mac.clips[a.instance]["what"] == fakemac.TEXT, "the new text")
    assert [asked(old), asked()] == [1, 1]
    # The keys go to another window of the same app, and back.
    typed()
    s.click_window(1, b.here)
    s.click_window(1, a.here)
    wait_for(lambda: s.cursors()[1]["focus"] == a.here, "the focus")
    assert asked() == 1
    # It is switched off as it is typed, or in between.
    mac.clipboard = 0
    mac.status()
    typed()
    mac.clipboard = 1
    count = len(mac.said("clip"))
    mac.status()
    wait_for(lambda: len(mac.said("clip")) > count, "the Mac to know")
    assert asked() == 1
    typed()
    for mac.clipboard in (0, 1):
        count = len(mac.said("clip"))
        mac.status()
    wait_for(lambda: len(mac.said("clip")) > count, "the Mac to know")
    assert asked() == 1
    # The Mac is locked in between.
    typed()
    mac.status(1)
    mac.status(0)
    wait_for(lambda: mac.said("focus", 11, on=1)[-1]["at"] > mac.said("focus", 11, on=0)[-1]["at"], "the keys")
    assert asked() == 1
    typed()
    assert asked() == "second"

    # The same while the text is on its way. (Each is told at once.)
    owner = copied_in_qoo(s, 1, b"slow")
    on_the_mac(s, mac, a, fakemac.TEXT)
    def locked():
        mac.status(1)
        mac.status(0)
    def switched():
        for mac.clipboard in (0, 1):
            mac.status()
    def elsewhere():
        s.click_window(1, b.here)
    def back():
        with mac.lock:
            mac.draw(a)
            mac.draw(b)
        on_the_mac(s, mac, a, fakemac.TEXT)
    for change in (locked, switched, elsewhere):
        back()
        os.kill(owner, signal.SIGSTOP)
        try:
            typed()
            before = len(mac.pastes)
            mac.want(a.instance, serial())
            time.sleep(0.2)
            assert len(mac.pastes) == before
            change()
            wait_for(lambda: mac.pastes[before:] == [1], f"no answer after {change.__name__}", 1)
        finally:
            os.kill(owner, signal.SIGCONT)
        time.sleep(0.3)
        assert mac.pastes[before:] == [1], mac.pastes[before:]
    back()
    typed()
    assert asked() == "slow"
    # It comes too late, and the viewer is too busy to notice until both are so.
    owner = copied_in_qoo(s, 1, b"", "-t", "text/plain;charset=utf-8")
    on_the_mac(s, mac, a, fakemac.TEXT)
    typed()
    assert asked() == "", "(even nothing is something)"
    os.kill(owner, signal.SIGSTOP)
    try:
        typed()
        before = len(mac.pastes)
        mac.want(a.instance, serial())
        time.sleep(0.3)
        s.viewer.send_signal(signal.SIGSTOP)
    finally:
        os.kill(owner, signal.SIGCONT)
    time.sleep(2.0)
    s.viewer.send_signal(signal.SIGCONT)
    wait_for(lambda: mac.pastes[before:], "the answer", 1)
    assert mac.pastes[before:] == [1], mac.pastes[before:]
    # What is unlocked again hears first what could be pasted, then who types.
    mac.status(1)
    mac.clipboard = 0
    mac.status()
    count = len(mac.heard)
    mac.clipboard = 1
    mac.status(0)
    wait_for(lambda: [m["name"] for m in mac.heard[count:]
                      if m["name"] == "clip" or m.get("on") and m["name"] == "focus"] == ["clip", "focus"],
             "the clipboard before the keys")


def test_mac_late_copy(s):
    """A copy that is announced late, or twice, is nobody else's."""
    mac = start(s, "--command", "super")
    mac.clipboard = 1
    mac.status()
    a = opened(s, mac, 11, 1, title="A", w=300, h=200)
    two = s.cmd("cursor-new", "")["cursor"]["id"]
    copied_in_qoo(s, two, b"the other's")
    copied_in_qoo(s, 1, b"mine")
    on_the_mac(s, mac, a, fakemac.TEXT)
    s.cmd("key", 1, "super+c")
    wait_for(lambda: mac.said("key", 11, letter=ord("c"), down=0), "the key")
    s.cmd("focus", 1, "none")
    before = mac.clips[a.instance]["serial"]
    on_the_mac(s, mac, a, fakemac.TEXT, two)
    wait_for(lambda: mac.clips[a.instance]["serial"] > before, "the Mac to know")
    mac.copy(a, "late")
    time.sleep(0.3)
    assert mac.clips[a.instance]["what"] == fakemac.TEXT and pastes(s, mac, a, two) == "the other's"
    # One key, one copy.
    s.cmd("key", two, "super+c")
    wait_for(lambda: len(mac.said("key", 11, letter=ord("c"), down=0)) == 2, "the key")
    mac.copy(a, "asked for")
    wait_for(lambda: mac.clips[a.instance]["what"] == fakemac.THERE, "the Mac to hear of it")
    first = mac.clips[a.instance]["copy"]
    mac.copy(a, "by itself")
    time.sleep(0.3)
    assert mac.clips[a.instance]["copy"] == first and pastes(s, mac, a, two) == "no longer there"
    # Locked in between: then not at all.
    copied_in_qoo(s, two, b"newer")
    on_the_mac(s, mac, a, fakemac.TEXT, two)
    s.cmd("key", two, "super+c")
    wait_for(lambda: len(mac.said("key", 11, letter=ord("c"), down=0)) == 3, "the key")
    mac.status(1)
    mac.status(0)
    mac.copy(a, "late again")
    time.sleep(0.3)
    assert mac.clips[a.instance]["what"] == fakemac.TEXT, mac.clips
    # A number that cannot be: that is no way to talk.
    mac.want(a.instance, 0)
    wait_for(lambda: mac.said("bye", reason=2), "it to complain")


def test_mac_copy_stays_there(s):
    """What is copied in a Mac app can be pasted in all of them, as it is. In
    qoo it is only known that it is there."""
    mac = start(s, "--command", "super")
    mac.clipboard = 1
    mac.status()
    a = opened(s, mac, 11, 1, title="A", w=300, h=200)
    b = opened(s, mac, 21, 2, title="B", w=300, h=200)
    put(s, mac, a, 100, 100)
    put(s, mac, b, 600, 100)
    copied_in_qoo(s, 1, b"from qoo")
    on_the_mac(s, mac, a, fakemac.TEXT)
    # Nobody has asked for a copy, so there is none.
    mac.copy(a, "by itself")
    time.sleep(0.3)
    assert mac.clips[a.instance]["what"] == fakemac.TEXT and pastes(s, mac, a) == "from qoo"
    def copy(w, m):
        if m["down"] and m["held"] == 8 and m["letter"] == ord("c"):
            mac.copy(w, "styled")
        elif m["down"]:
            w.text += m["text"]
    mac.on["key"] = copy
    s.cmd("key", 1, "super+c")
    wait_for(lambda: mac.clips[a.instance]["what"] == fakemac.THERE, "the Mac to hear of it")
    assert pastes(s, mac, a) == "as it is" and a.text.endswith("styled"), a.text
    on_the_mac(s, mac, b, fakemac.THERE)
    assert pastes(s, mac, b) == "as it is" and b.text == "styled", b.text
    # In an app of qoo's there is nothing to paste.
    out = os.path.join(s.dir, "out.txt")
    terminal = s.terminal(1, out)
    s.cmd("key", 1, "ctrl+shift+v")
    s.type(1, "typed\n")
    run.expect_file(out, "typed\n")
    s.cmd("close", terminal["id"])
    wait_for(lambda: terminal["id"] not in s.windows(), "it to close")
    # Something else is on the Mac's pasteboard by now: that is not pasted.
    mac.board = mac.board[0] + 1, "somebody else's"
    on_the_mac(s, mac, b, fakemac.THERE)
    assert pastes(s, mac, b) == "no longer there" and b.text == "styled", b.text
    # After a new connection nobody knows of it any more.
    before = len(mac.copies)
    s.cmd("key", 1, "super+c")
    wait_for(lambda: mac.clips[b.instance]["copy"] == before + 1 == len(mac.copies), "the next copy")
    mac.conn.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: mac.viewers == 2 and mac.clips.get(b.instance), "it to be back", 8)
    assert mac.clips[b.instance]["what"] == fakemac.NOTHING, mac.clips
    copied_in_qoo(s, 1, b"again from qoo")
    on_the_mac(s, mac, b, fakemac.TEXT)
    assert pastes(s, mac, b) == "again from qoo"


def private_door(s, enabled=True, brief=False, quiet=False, viewer=BIN):
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "bydoor.py"), *([viewer] if enabled else [])],
                            env={**s.env, "BRIEF": str(int(brief)), "QUIET": str(int(quiet))}, stdout=subprocess.PIPE, stderr=s.log, text=True)
    s.helpers.append(proc)
    s.private_door = proc
    s.saved = os.path.join(s.dir, ".config", "qoo", "macs.json")
    port = int(proc.stdout.readline())
    assert proc.stdout.readline().startswith("qoo-door: ")
    return port


def page(port, path="/api/macs", source="127.0.0.1", status=200, action=None, device=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=(source, 0))
    try:
        data = None
        if action:
            headers.setdefault("Origin", f"http://127.0.0.1:{port}")
            headers.setdefault("X-Qoo-Token", page(port)["token"])
            headers["Content-Type"] = "application/json"
            data = json.dumps(dict(action=action, id=device))
        conn.request("POST" if action else "GET", path, body=data, headers=headers)
        response = conn.getresponse()
        body = response.read()
        assert response.status == status, (response.status, body[:150])
        if status == 200 and path == "/api/macs":
            assert response.getheader("Cache-Control") == "no-store"
        return json.loads(body) if response.getheader("Content-Type") == "application/json" else body
    finally:
        conn.close()


class MacLine(run.Browser):
    """The pretend host dials out. The same WebSocket framing as our browser tests."""

    def __init__(self, port, device=None, source="127.0.0.1", extra="", name="Studio"):
        self.line = socket.create_connection(("127.0.0.1", port), timeout=10, source_address=(source, 0))
        if device:
            path = "/mac/v1"
            fields = f"Qoo-Mac-ID: {device['id']}\r\nAuthorization: Bearer {device['credential']}"
        else:
            path = "/mac/pair"
            fields = "Qoo-Mac-Name: " + base64.b64encode(name.encode()).decode()
        self.line.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: Upgrade\r\n"
                           "Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
                           "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Protocol: qoo-mac-v1\r\n"
                           f"{fields}\r\n{extra}\r\n").encode())
        self.left, self.over, self.why = b"", b"", None
        while b"\r\n\r\n" not in self.left:
            data = self.line.recv(4096)
            assert data, "no upgrade reply"
            self.left += data
        head, _, self.left = self.left.partition(b"\r\n\r\n")
        self.status = int(head.split()[1])
        if self.status == 101:
            assert b"Sec-WebSocket-Protocol: qoo-mac-v1" in head
            assert b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head
            newest = re.findall(rb"\r\nQoo-Mac-App: ([^\r]*)", head)
            self.newest = newest[0].decode() if newest else None
            assert len(newest) < 2
        else:
            self.close()

    def notice(self):
        assert self.status == 101, self.status
        kind, data = self.message()
        assert kind == 1
        return json.loads(data)


    def makefile(self, mode):
        assert mode == "rb"
        return self

    def read(self, size):
        result = bytearray()
        while len(result) < size:
            part = self.recv(size - len(result))
            if not part:
                raise EOFError
            result.extend(part)
        return bytes(result)

    def sendall(self, data):
        # Deliberately split wire records independently of the frame boundaries.
        for i in range(0, len(data), 8192):
            self.send(2, data[i:i + 8192], mask=os.urandom(4))


class OutboundMac(fakemac.FakeMac):
    def listen(self):
        pass  # no listening socket at the Mac

    def start(self, port, device):
        self.web = MacLine(port, device)
        assert self.web.status == 101, self.web.status

        def serve():
            try:
                self._talk(self.web)
            except (OSError, EOFError):
                pass
            finally:
                self.web.close()
                self.conn = None
        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()

    def close(self):
        try:
            self.web.line.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.thread.join(3)
        assert not self.thread.is_alive()


def pair(port, name="Studio"):
    line = MacLine(port, name=name)
    try:
        request = line.notice()
        assert re.fullmatch("[0-9]{6}", request["code"])
        assert page(port)["pending"] == dict(request, name=name)
        state = page(port, action="approve", device=request["id"])
        assert state["pending"] is None
        grant = line.notice()
        assert grant["id"] == request["id"]
        assert dict(name=name, id=request["id"], connected=False, outdated=False) in state["macs"]
        assert grant["credential"] not in json.dumps(state)
        return grant
    finally:
        line.close()


def launch(s, device):
    entries = os.path.join(s.dir, ".local", "share", "applications")
    for file in os.listdir(entries):
        text = run.read(os.path.join(entries, file))
        if "Name=Mac windows\n" in text and device["id"] in text:
            assert "Comment=" + device["id"][-6:] in text
            command = shlex.split(re.search("^Exec=(.*)$", text, re.M)[1])
            assert command == [BIN, "--notify", "--stay", "--paired", "--socket",
                               os.path.join(s.runtime, "qoo-macs", device["id"])]
            s.viewer = subprocess.Popen(command, env=s.env, stdout=s.log, stderr=s.log)
            s.helpers.append(s.viewer)
            return
    raise AssertionError("No launcher for this Mac")


def by_door(s, port, name, before=False):
    device = pair(port, name)
    mac = OutboundMac(os.path.join(s.runtime, "qoo-macs", device["id"]))
    mac.device = device
    s.macs = getattr(s, "macs", []) + [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.icons[1] = b""  # finish the list of apps without waiting for an icon
    if before:
        launch(s, device)
        wait_for(lambda: s.cmd("notifications")["notifications"], "waiting for the Mac")
    mac.start(port, device)
    if not before:
        launch(s, device)
    wait_for(lambda: mac.said("show"), "the viewer's hello and request through the door")
    return mac


def test_mac_door_desktop(s):
    """Use the Apps menu itself on desktop 2, then click and type there."""
    port = private_door(s)
    device = pair(port, "Café")
    mac = OutboundMac(os.path.join(s.runtime, "qoo-macs", device["id"]))
    s.macs = [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.start(port, device)
    try:
        s.cmd("desktop", 1, 2)
        s.cmd("key", 1, "alt+space")
        s.type(1, "mac windows")
        wait_for(lambda: "Mac windows" in str(s.cmd("launcher", 1)), "Mac windows in Apps")
        s.type(1, "\n")
        wait_for(lambda: mac.said("show"), "the Mac to hear the viewer")
        a = opened(s, mac, 1, 1, title="Notebook", color=GREEN)
        assert run.desktops(s)["HEADLESS-1"][1][1] == [a.here]
        s.click_window(1, a.here)
        s.type(1, "Hello")
        wait_for(lambda: a.text == "Hello" and mac.said("button", 1, down=0), "the click and text")
        page(port, action="remove", device=device["id"])
        wait_for(lambda: not s.windows(), "the Mac windows to close")
    finally:
        mac.close()


def test_mac_door_capacity(s):
    port = private_door(s)
    for n in range(8):
        if n == 4:  # clear the per-minute attempt counter
            s.private_door.terminate()
            assert s.private_door.wait(timeout=5) == 0
            port = private_door(s)
        pair(port)
    assert MacLine(port).status == 409
    state = page(port)
    assert len(state["macs"]) == 8
    page(port, action="remove", device=state["macs"][0]["id"])
    pair(port)


def test_mac_door_expire(s):
    port = private_door(s, brief=True)
    line = MacLine(port)
    device = line.notice()["id"]
    assert line.reason() and line.code == 1008
    line.close()
    page(port, action="approve", device=device, status=409)
    assert not page(port)["pending"] and not os.path.exists(s.saved)



def test_mac_door_off(s):
    port = private_door(s, False)
    assert "macs" not in page(port, "/api/here")
    for path in ("/mac", "/mac.js", "/mac.css", "/mac/app", "/api/macs"):
        page(port, path, status=404)
    assert MacLine(port).status == 404
    assert not os.path.exists(s.saved)


def test_mac_door_owner(s):
    port = private_door(s)
    guest = s.cmd("person", "signed", "ts:2", "guest@example.invalid", "Guest")["person"]["id"]
    s.cmd("person", guest, "enter", "on")
    s.cmd("person", guest, "admin", "on")
    assert page(port, "/api/here", "127.0.0.2")["you"]["admin"]
    assert page(port, "/api/here")["macs"]
    assert b"make -C mac/host install" in page(port, "/mac")
    assert page(port, "/mac.js") and page(port, "/mac.css")
    for source in ("127.0.0.2", "127.0.0.3"):
        assert "macs" not in page(port, "/api/here", source)
        for path in ("/mac", "/mac.js", "/mac.css", "/api/macs"):
            page(port, path, source, 403)
        assert MacLine(port, source=source).status == 403
    assert MacLine(port, extra="Origin: http://127.0.0.1\r\n").status == 403
    page(port, Origin="https://elsewhere.invalid", status=403)
    mac = by_door(s, port, "Studio")
    try:
        assert MacLine(port, mac.device, "127.0.0.2").status == 403
        with socket.socket(socket.AF_UNIX) as other:
            other.settimeout(2)
            other.connect(mac.path)
            assert other.recv(1) == b""
        a = opened(s, mac, 1, 1, title="First", color=BLUE)
        colour(s, "first", *spot(s, a), BLUE)
    finally:
        mac.close()


def test_mac_door_app(s):
    """The app for the Mac is to be had from the page, by the owner, when it was packed with the viewer."""
    here = os.path.join(s.dir, "packed")
    os.makedirs(os.path.join(here, "bin"))
    os.makedirs(os.path.join(here, "share", "qoo-mac"))
    os.symlink(BIN, os.path.join(here, "bin", "qoo-mac"))
    app = os.path.join(here, "share", "qoo-mac", "Qoo-Mac-Host")
    port = private_door(s, viewer=os.path.join(here, "bin", "qoo-mac"))
    assert page(port)["app"] is None
    page(port, "/mac/app", status=404)
    data = os.urandom(3 << 20)
    with open(app + ".zip", "wb") as f:
        f.write(data)
    page(port, "/mac/app", status=404)  # (nobody knows what that is)
    for bad in ("", "[]", "{}", '{"least": 15, "arch": "arm64"}', "[" * 4000):
        with open(app + ".json", "w") as f:
            f.write(bad)
        assert page(port)["app"] is None, bad[:40]
    with open(app + ".json", "w") as f:
        json.dump(dict(commit="0" * 40, least="15.2", arch="arm64", signed=False), f)
    assert page(port)["app"] == dict(size=len(data), least="15.2", arch="arm64", signed=False)
    for built, known in (("2026-12-26", True), ("2026-12-26<b>", False), ("yesterday", False), (20261226, False)):
        with open(app + ".json", "w") as f:
            json.dump(dict(least="15.2", arch="arm64", built=built), f)
        assert page(port)["app"].get("built") == (built if known else None), built
    assert page(port, "/mac/app") == data
    for source in ("127.0.0.2", "127.0.0.3"):
        page(port, "/mac/app", source, 403)
    page(port, "/mac/app", status=403, **{"Sec-Fetch-Site": "cross-site"})
    page(port, "/mac/app/", status=404)


def test_mac_door_newer_app(s):
    """The door says which app it hands out, and the page which Macs have an older one."""
    here = os.path.join(s.dir, "packed")
    os.makedirs(os.path.join(here, "bin"))
    os.makedirs(os.path.join(here, "share", "qoo-mac"))
    os.symlink(BIN, os.path.join(here, "bin", "qoo-mac"))
    app = os.path.join(here, "share", "qoo-mac", "Qoo-Mac-Host")
    port = private_door(s, viewer=os.path.join(here, "bin", "qoo-mac"))
    device = pair(port)

    def told(says=None):
        line = MacLine(port, device, extra=f"Qoo-Mac-App: {says}\r\n" if says else "")
        assert line.status == 101
        mac, = page(port)["macs"]
        assert mac["connected"]
        line.close()
        wait_for(lambda: not page(port)["macs"][0]["connected"], "the end of it")
        assert page(port)["macs"][0]["outdated"] == mac["outdated"]
        return line.newest, mac["outdated"]

    a, b = "a" * 40, "b" * 40
    assert page(port)["macs"][0]["outdated"] is False
    assert told() == (None, False)  # no download here to suggest
    assert told(f"{a} 1000") == (None, False)
    with open(app + ".zip", "wb") as f:
        f.write(b"zip")
    about = dict(least="15.2", arch="arm64")
    for bad in ({}, dict(tree=a), dict(tree=a.upper(), time=2000), dict(tree=a, time="2000\r\nX: y"),
                dict(tree=a, time=-1), dict(tree=a, time=1.5), dict(tree=[a], time=2000)):
        with open(app + ".json", "w") as f:
            json.dump({**about, **bad}, f)
        assert told(f"{b} 1000") == (None, False), bad
        assert page(port)["app"]["least"] == "15.2"
    with open(app + ".json", "w") as f:
        json.dump(dict(about, tree=a, time=2000), f)
    for says, old in ((f"{a} 2000", False), (f"{a} 1000", False), (f"{b} 1999", True), (f"{b} 2001", False),
                      (None, None), ("rubbish", None), (f"{b}  1999", None), (f"{b} 1999 ", True)):
        assert told(says) == (f"{a} 2000", old), says


def test_mac_door_pending(s):
    port = private_door(s)
    line = MacLine(port)
    device = line.notice()["id"]
    assert MacLine(port).status == 409
    for fields in (dict(Origin="https://elsewhere.invalid"), {"X-Qoo-Token": "old"}, {"Sec-Fetch-Site": "cross-site"}):
        page(port, action="approve", device=device, status=403, **fields)
    page(port, source="127.0.0.2", action="approve", device=device, status=403)
    assert page(port)["pending"]["id"] == device
    page(port, action="deny", device=device)
    assert line.reason() and line.code == 1008
    line.close()
    page(port, action="approve", device=device, status=409)
    line = MacLine(port)
    device = line.notice()["id"]
    s.private_door.terminate()
    assert s.private_door.wait(timeout=5) == 0
    line.close()
    port = private_door(s)
    assert not page(port)["pending"]
    page(port, action="approve", device=device, status=409)
    assert not page(port)["macs"] and not os.path.exists(s.saved)
    pair(port)


def test_mac_door_limit(s):
    port = private_door(s)
    for _ in range(6):
        assert MacLine(port, name="\n").status == 400
    assert MacLine(port).status == 429
    for _ in range(12):
        assert MacLine(port, dict(id="absent", credential="0" * 64)).status == 403
    assert MacLine(port, dict(id="absent", credential="0" * 64)).status == 429


def test_mac_door_private(s):
    port = private_door(s)
    device = pair(port)
    saved = run.read(s.saved)
    assert device["credential"] not in saved and device["id"] in saved
    assert os.stat(s.saved).st_mode & 0o777 == 0o600
    os.chmod(s.saved, 0)
    try:
        page(port, status=503)
        assert MacLine(port, device).status == 503
    finally:
        os.chmod(s.saved, 0o600)
    line = MacLine(port)
    waiting = line.notice()["id"]
    os.chmod(os.path.dirname(s.saved), 0o500)
    try:
        page(port, action="approve", device=waiting, status=503)
        page(port, action="remove", device=device["id"], status=503)
        assert run.read(s.saved) == saved
        assert page(port)["pending"]["id"] == waiting
    finally:
        os.chmod(os.path.dirname(s.saved), 0o700)
        line.close()
    with open(s.saved, "w") as file:
        file.write("broken")
    assert MacLine(port, device).status == 503
    assert MacLine(port).status == 503
    assert run.read(s.saved) == "broken"


def test_mac_door_remove(s):
    port = private_door(s)
    mac = by_door(s, port, "Mac", before=True)
    try:
        opened(s, mac, 1, 1, title="First", color=BLUE)
        assert page(port)["macs"][0]["connected"]
        assert MacLine(port, dict(mac.device, credential="a" * 64)).status == 403
        assert not page(port, action="remove", device=mac.device["id"])["macs"]
        wait_for(lambda: not s.windows() and s.viewer.poll() is not None, "the removed Mac to close", 3)
        wait_for(lambda: getattr(mac.web, "code", None) == 4001, "the Mac to hear it was removed", 3)
        assert not os.path.exists(mac.path)
        assert MacLine(port, mac.device).status == 403
        other = pair(port, "Mac")
        assert other["id"] != mac.device["id"]
        assert MacLine(port, dict(other, credential=mac.device["credential"])).status == 403
    finally:
        mac.close()



def test_mac_door_reconnect(s):
    """A new outbound stream resumes the same window and brings fresh pixels."""
    port = private_door(s)
    mac = by_door(s, port, "studio")
    try:
        a = opened(s, mac, 1, 1, title="Draft", color=BLUE)
        colour(s, "before", *spot(s, a), BLUE)
        mac.close()
        wait_for(lambda: titles(s) == ["Draft" + AWAY], "the grey window")
        a.color = GREEN
        mac.start(port, mac.device)
        wait_for(lambda: mac.viewers == 2 and titles(s) == ["Draft"], "the Mac to reconnect")
        assert list(s.windows()) == [a.here]
        colour(s, "after", *spot(s, a), GREEN)
    finally:
        mac.close()


def test_mac_door_goodbye(s):
    """A Mac that hangs up on purpose, but without a BYE, has stopped: its windows go, and
    those of the next start come. (Its app did that at Stop.) A break leaves them grey."""
    port = private_door(s)
    mac = by_door(s, port, "studio")
    try:
        opened(s, mac, 1, 1, title="Draft", color=BLUE)
        mac.web.send(8, struct.pack(">H", 1000), mask=os.urandom(4))
        wait_for(lambda: not s.windows(), "the window to go")
        assert s.viewer.poll() is None
        said = wait_for(lambda: s.cmd("notifications")["notifications"], "a word about it")
        assert "Sharing ended on the Mac. Its windows come back" in said[-1]["body"], said
        mac.close()
        mac.start(port, mac.device)
        wait_for(lambda: mac.viewers == 2 and titles(s) == ["Draft"], "the window to come by itself", 15)
    finally:
        mac.close()
    wait_for(lambda: titles(s) == ["Draft" + AWAY], "the grey window")


def test_mac_door_stopped_while_starting(s):
    """Stop, or a lock, before the first share is under way is not the end for a viewer that
    waits for it: the next share comes by itself."""
    port = private_door(s)
    device = pair(port, "studio")
    path = os.path.join(s.runtime, "qoo-macs", device["id"])
    launch(s, device)
    wait_for(lambda: s.cmd("notifications")["notifications"], "waiting for the Mac")
    record = lambda kind, body: struct.pack("!IHHI", len(body), kind, 0, 0) + body
    hello = record(0x001, struct.pack("!IHH", fakemac.MAGIC, 1, 0) + fakemac.string("fakemac"))
    for reason in 0, 3:
        line = MacLine(port, device)
        assert line.status == 101
        assert line.recv(12)  # the viewer is there
        line.sendall(hello + record(0x002, bytes([reason]) + fakemac.string("Not now")))
        line.send(8, struct.pack("!H", 1000), mask=os.urandom(4))
        wait_for(lambda: not os.path.exists(path), "the end of that share")
        line.close()
        time.sleep(1)
        assert s.viewer.poll() is None, reason
    mac = OutboundMac(path)
    s.macs = [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.icons[1] = b""
    mac.start(port, device)
    try:
        wait_for(lambda: mac.said("show"), "the viewer to come by itself", 15)
        opened(s, mac, 1, 1, title="Draft", color=BLUE)
    finally:
        mac.close()


def test_mac_door_goodbye_said(s):
    """What the door says for the Mac comes once, whole, and never inside something else."""
    port = private_door(s, quiet=True)
    device = pair(port)
    path = os.path.join(s.runtime, "qoo-macs", device["id"])
    record = lambda kind, body: struct.pack("!IHHI", len(body), kind, 0, 7) + body
    hello, bye = record(0x001, b"who"), record(0x002, b"\0\0\0")
    why = b"Sharing ended on the Mac"
    added = struct.pack("!IHHIBH", 3 + len(why), 0x002, 0, 0, 0, len(why)) + why
    for sent, code, more in (
            (hello + record(0x022, b"x" * 100000), 1000, added),
            (hello, 1001, b""), (hello, None, b""),
            (b"", 1000, b""), (hello + bye, 1000, b""),
            (hello + record(0x022, b"x" * 30)[:-1], 1000, b""), (hello + hello[:5], 1000, b"")):
        line = MacLine(port, device)
        assert line.status == 101
        wait_for(lambda: os.path.exists(path), "the place for a viewer")
        there = socket.socket(socket.AF_UNIX)
        there.settimeout(5)
        there.connect(path)
        there.sendall(b"hello")
        assert line.recv(5) == b"hello"
        line.sendall(sent)
        if code:
            line.send(8, struct.pack("!H", code), mask=os.urandom(4))
        else:
            line.line.shutdown(socket.SHUT_RDWR)
        got = b""
        while part := there.recv(65536):
            got += part
        there.close()
        line.close()
        assert got == sent + more, (code, len(sent), got[len(sent):])
        wait_for(lambda: not os.path.exists(path), "the end of it")


def test_mac_door_replaced_during_close(s):
    """The old viewer gets one goodbye even when replacement interrupts the close reply."""
    import asyncio
    door = run.script("qoo-door")

    async def replaced(sent, expected):
        ready, attached, closing = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class Trial(door.Macs):
            def __init__(self):
                pass

            def begin(self, web, head):
                ready.set()

        class Held(door.Web):
            async def write(self, kind, data):
                if kind == self.BINARY:
                    attached.set()
                elif kind == self.CLOSE:
                    closing.set()
                    await asyncio.Future()  # the replacement cancels the bridge here

        def frame(kind, body):
            mask = os.urandom(4)
            return bytes([0x80 | kind, 0x80 | len(body)]) + mask + door.unmasked(body, mask)

        path = os.path.join(s.runtime, "closing")
        web = Held(asyncio.StreamReader(), None)
        old = asyncio.create_task(Trial().bridge(web, [], path))
        await ready.wait()
        reader, writer = await asyncio.open_unix_connection(path)
        try:
            writer.write(b"ready")
            await attached.wait()
            web.reader.feed_data(frame(web.BINARY, sent))
            assert await reader.readexactly(len(sent)) == sent
            web.reader.feed_data(frame(web.CLOSE, struct.pack("!H", 1000)))
            await closing.wait()
            old.cancel("replaced")  # as Macs.connect does before reusing this path
            await asyncio.gather(old, return_exceptions=True)
            assert old.cancelled() and not os.path.exists(path)
            assert await reader.read() == expected
        finally:
            writer.close()
            await writer.wait_closed()
            if not old.done():
                old.cancel()
                await asyncio.gather(old, return_exceptions=True)

    hello = struct.pack("!IHHI", 3, 1, 0, 0) + b"who"
    bye = struct.pack("!IHHIBH", 3, 2, 0, 0, 0, 0)
    why = b"Sharing ended on the Mac"
    added = struct.pack("!IHHIBH", 3 + len(why), 2, 0, 0, 0, len(why)) + why
    for sent, expected in ((hello, added), (hello + bye, b"")):
        asyncio.run(asyncio.wait_for(replaced(sent, expected), 3))


def test_mac_away_for_long(s):
    """Grey windows do not stand for ever for a Mac that does not come back."""
    s.env["QOO_MAC_AWAY"] = "3"
    mac = start(s, "--stay")
    opened(s, mac, 8, 1, title="Plan", w=200, h=100)
    mac.go_away()
    wait_for(lambda: titles(s) == ["Plan" + AWAY], "the grey window")
    assert s.viewer.wait(8) == 1
    wait_for(lambda: not s.windows(), "the grey window to go")
    assert "Nothing was closed at the Mac" in run.read(s.mac_log)


def test_mac_door_says_who_left(s):
    """The Mac is told whether the viewer left (1000) or the line was lost (1011)."""
    port = private_door(s, quiet=True)
    device = pair(port)

    def viewer():
        there = socket.socket(socket.AF_UNIX)
        there.connect(os.path.join(s.runtime, "qoo-macs", device["id"]))
        there.sendall(b"hello")
        return there

    line = MacLine(port, device)
    there = viewer()
    assert line.recv(5) == b"hello"
    there.close()
    line.reason()
    assert line.code == 1000
    # One that does not answer when it is asked whether it is still there.
    line = wait_for(lambda: next((one for one in [MacLine(port, device)] if one.status == 101), None), "a free place")
    there = viewer()
    heard = []
    while not heard or heard[-1][0] != 8:
        heard.append(line.message())
    assert [kind for kind, _ in heard[:2]] == [2, 9], heard
    assert struct.unpack(">H", heard[-1][1][:2])[0] == 1011, heard
    assert there.recv(1) == b""
    there.close()


def test_mac_door_comes_back(s):
    """A Mac whose line broke need not wait until the old one is found dead:
    the new line takes its place, however often it does so."""
    port = private_door(s)
    device = pair(port)
    path = os.path.join(s.runtime, "qoo-macs", device["id"])

    def viewer(line):
        there = socket.socket(socket.AF_UNIX)
        there.settimeout(5)
        wait_for(lambda: os.path.exists(path), "the place for a viewer")
        there.connect(path)
        there.sendall(b"hello")
        assert line.recv(5) == b"hello"
        return there

    line = MacLine(port, device)
    there = viewer(line)
    for _ in range(3):
        before, line = line, MacLine(port, device)
        assert line.status == 101
        assert there.recv(1) == b""
        there.close()
        assert before.reason() and before.code == 4002, before.why
        there = viewer(line)
        assert [m["connected"] for m in page(port)["macs"]] == [True]
    # With the wrong key it takes nobody's place.
    assert MacLine(port, dict(device, credential="0" * 64)).status == 403
    there.sendall(b"still")
    assert line.recv(5) == b"still"
    # Several at the same time: one of them stays, and it works. (One that is
    # overtaken before it was let in is hung up on without an answer.)
    new, ended = [], []

    def another():
        try:
            one = MacLine(port, device)
        except (OSError, EOFError, AssertionError, ValueError, IndexError):
            return ended.append(None)
        new.append(one)

    threads = [threading.Thread(target=another) for _ in range(5)]
    [t.start() for t in threads]
    [t.join(15) for t in threads]
    there.close()
    assert len(new) + len(ended) == 5 and new, (new, ended)
    left = []
    for one in new:
        assert one.status == 101
        one.settimeout(1)
        try:
            one.reason()
            assert one.code == 4002, one.why
        except TimeoutError:
            left.append(one)
    assert len(left) == 1, left
    line, = left
    line.settimeout(10)
    viewer(line).close()
    assert line.reason() == "" and line.code == 1000
    wait_for(lambda: not page(port)["macs"][0]["connected"], "the end of it")
    assert not os.path.exists(path)


def test_mac_door_restart(s):
    """The local socket returns under the same name after the door goes away."""
    port = private_door(s)
    mac = by_door(s, port, "book")
    try:
        a = opened(s, mac, 1, 1, title="Drawing", color=BLUE)
        s.private_door.terminate()
        assert s.private_door.wait(timeout=5) == 0
        wait_for(lambda: titles(s) == ["Drawing" + AWAY], "the viewer to notice")
        mac.close()
        mac.start(private_door(s), mac.device)
        wait_for(lambda: mac.viewers == 2 and titles(s) == ["Drawing"], "the new door", 15)
        assert list(s.windows()) == [a.here]
        colour(s, "again", *spot(s, a), BLUE)
    finally:
        mac.close()


def test_mac_door_two(s):
    """Identical app and window numbers on two Macs stay separate."""
    port = private_door(s)
    first = by_door(s, port, "studio")
    try:
        a = opened(s, first, 1, 1, title="Studio", w=320, h=240, color=BLUE)
        s.cmd("place", a.here, 50, 100)
        second = by_door(s, port, "studio")
        try:
            b = opened(s, second, 1, 1, title="Book", w=320, h=240, color=RED)
            s.cmd("place", b.here, 700, 100)
            one, two = first.device["id"], second.device["id"]
            assert one[-6:] != two[-6:]

            def connected():
                return {m["id"]: m["connected"] for m in page(port)["macs"]}

            def check_apps(*devices):
                entries = os.path.join(s.dir, ".local", "share", "applications")
                def listed():
                    files = [run.read(os.path.join(entries, name)) for name in os.listdir(entries)
                             if name.startswith("qoo-mac.") and name.endswith(".desktop")]
                    # (Each app says whose it is, too: they may have the same name.)
                    return len(files) == 2 * len(devices) and all(
                        sum(device in text and f"Name={app}\nComment={device[-6:]} · studio\n" in text
                            for text in files) == 1
                        for device in devices for app in ("Mac windows", "Notes"))
                wait_for(listed, "one menu and one Notes entry per Mac")
                s.cmd("key", 1, "alt+space")
                s.type(1, "mac windows")
                assert run.sheet(s)["results"].count("Mac windows") == len(devices)
                s.cmd("key", 1, "Escape")

            assert connected() == {one: True, two: True}
            check_apps(one, two)
            assert titles(s) == ["Book", "Studio"]
            colour(s, "studio", *spot(s, a), BLUE)
            colour(s, "book", *spot(s, b), RED)
            first.close()
            wait_for(lambda: titles(s) == ["Book", "Studio" + AWAY], "only one line to end")
            second.change(b, color=GREEN)
            colour(s, "book-live", *spot(s, b), GREEN)
            assert connected() == {one: False, two: True}
            s.click_window(1, b.here)
            s.type(1, "While away")
            wait_for(lambda: b.text == "While away", "the other Mac to keep typing")

            a.color = RED
            first.start(port, first.device)
            wait_for(lambda: first.viewers == 2 and titles(s) == ["Book", "Studio"], "the first Mac back", 15)
            assert connected() == {one: True, two: True}
            colour(s, "studio-back", *spot(s, a), RED)
            assert second.viewers == 1
            page(port, action="remove", device=one)
            wait_for(lambda: list(s.windows()) == [b.here], "only the first window to close")
            assert connected() == {two: True}
            check_apps(two)
            second.change(b, color=BLUE)
            colour(s, "book-only", *spot(s, b), BLUE)
            s.click_window(1, b.here)
            s.type(1, " and back")
            wait_for(lambda: b.text == "While away and back", "the surviving Mac to keep typing")
            assert second.viewers == 1 and not a.text
        finally:
            second.close()
    finally:
        first.close()


# What sign-app.sh and get-app.sh call, for a machine without any of it. A signature is a
# file in the app that says by whom, and GitHub is a folder.
TOOLS = r"""#!/usr/bin/env python3
import json, os, plistlib, shutil, sys, zipfile
name, a, box = os.path.basename(sys.argv[0]), sys.argv[1:], os.environ["BOX"]
KEY = "A" * 40
def has(what): return os.path.exists(os.path.join(box, what))
def after(what): return a[a.index(what) + 1]
def out(text): print(text); sys.exit()
def signer(app): return open(os.path.join(app, "Contents/signature")).read()
with open(os.path.join(box, "calls"), "a") as f: print(name, *a, file=f)
if name == "uname": out("Darwin")
if name == "security":
    for n, kind in enumerate(open(os.path.join(box, "identities")).read().splitlines(), 1):
        print(f'  {n}) {KEY if "ID App" in kind else "B" * 40} "{kind}: Somebody (TEAM)"')
    out("     valid identities found")
if name == "plutil":
    with open(a[-1], "rb") as f:
        d = plistlib.load(f) if a[-1].endswith(".plist") else json.load(f)
    if a[1] not in d: sys.exit(1)
    out(json.dumps(d[a[1]]).strip('"'))
if name == "ditto":
    if a[0] == "-x":
        with zipfile.ZipFile(a[2]) as z: z.extractall(a[3])
    else:
        app = a[-2]; top = os.path.dirname(app)
        with zipfile.ZipFile(a[-1], "w") as z:
            for folder, _, files in os.walk(app):
                for one in files:
                    path = os.path.join(folder, one); z.write(path, os.path.relpath(path, top))
    sys.exit()
if name == "codesign":
    if "--verify" in a: sys.exit(not signer(a[-1]) or any(x.startswith("-R") for x in a) and signer(a[-1]) != KEY)
    if has("refused"): sys.exit("User interaction is not allowed.")
    if a[-1].endswith(".app"): open(os.path.join(a[-1], "Contents/signature"), "w").write(after("--sign"))
    sys.exit()
if name == "xcrun" and a[0] == "notarytool":
    if after("--keychain-profile") != "qoo": sys.exit("No Keychain password item found for profile")
    if a[1] == "submit":
        said = open(os.path.join(box, "apple")).read()
        if said: print(json.dumps(dict(status=said, id="one")))
        sys.exit(said != "Accepted")
    out("the log" if a[1] == "log" else "{}")
if name == "xcrun":
    ticket = os.path.join(a[-1], "Contents/CodeResources")
    if a[1] == "staple": open(ticket, "w").write("ticket")
    sys.exit(not os.path.exists(ticket))
if name == "spctl": sys.exit(0)
if name == "gh":
    hub = os.path.join(box, "hub")
    if has("broken") and a[0] != "repo":  # (so often)
        left = int(open(os.path.join(box, "broken")).read())
        if left: open(os.path.join(box, "broken"), "w").write(str(left - 1)); sys.exit("TLS handshake timeout")
    if a[0] == "repo": out("some/repo")
    if a[:2] == ["run", "list"]:
        out(open(os.path.join(hub, "runs-" + (after("-b") if "-b" in a else "all"))).read().strip())
    if a[:2] == ["run", "download"]:
        shutil.copytree(os.path.join(hub, "run", a[2]), after("-D"), dirs_exist_ok=True); sys.exit()
    at = os.path.join(hub, a[2])
    if a[1] == "create":
        assert "--draft" in a; os.mkdir(at)
    if not os.path.isdir(at): sys.exit("release not found")
    if a[1] == "view": out("false" if has("out") else "true")
    if a[1] == "download": shutil.copytree(at, after("-D"), dirs_exist_ok=True)
    else:
        for one in a:
            if one.startswith("build-mac/"): shutil.copy(one, at)
    sys.exit()
sys.exit(f"{name} {a}: not known here")
"""


def signing(s):
    """A checkout with both scripts, those tools, and what GitHub built from it on main and on a branch."""
    box, repo = os.path.join(s.dir, "box"), os.path.join(s.dir, "repo")
    os.makedirs(os.path.join(box, "bin")), os.makedirs(os.path.join(repo, "mac", "host"))
    for name in ("uname", "security", "plutil", "ditto", "codesign", "xcrun", "spctl", "gh"):
        path = os.path.join(box, "bin", name)
        with open(path, "w") as f:
            f.write(TOOLS)
        os.chmod(path, 0o755)
    for name in ("sign-app.sh", "get-app.sh"):
        shutil.copy(os.path.join(HERE, "..", name), os.path.join(repo, "mac"))
    env = dict(os.environ, BOX=box, PATH=os.path.join(box, "bin") + ":" + os.environ["PATH"], TMPDIR=s.dir,
               GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")

    def do(*command, fails=False):
        p = subprocess.run(command, cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        assert (p.returncode != 0) == fails, (command, p.returncode, p.stdout, p.stderr)
        return p.stderr if fails else p.stdout

    def put(name, text):
        with open(os.path.join(box, name), "w") as f:
            f.write(text)

    with open(os.path.join(repo, "mac", "host", "main.swift"), "w") as f:
        f.write("//")
    with open(os.path.join(repo, ".gitignore"), "w") as f:
        f.write("/build-mac\n")
    do("git", "init", "-q", "-b", "main")
    do("git", "add", "."), do("git", "commit", "-qm", "one")
    commit, tree = (do("git", "rev-parse", what).strip() for what in ("HEAD", "HEAD:mac/host"))
    for run_id in ("11", "12"):
        folder = os.path.join(box, "hub", "run", run_id)
        os.makedirs(folder)
        with zipfile.ZipFile(os.path.join(folder, "Qoo-Mac-Host.zip"), "w") as z:
            z.writestr("Qoo Mac Host.app/Contents/Info.plist", plistlib.dumps({"QooSource": tree}))
            z.writestr("Qoo Mac Host.app/Contents/MacOS/qoo-mac-host", run_id)
            z.writestr("Qoo Mac Host.app/Contents/signature", "-")
        with open(os.path.join(folder, "Qoo-Mac-Host.json"), "w") as f:
            f.write(json.dumps(dict(commit=commit, sha256=digest(folder), arch="arm64", least="15.2", built="2026-12-28",
                                    signed=False, tree=tree, time=1)) + "\n")
    put("hub/runs-all", f"12:{commit}\n11:{commit}\n")
    put.main = f"11:{commit}\n"
    put("hub/runs-main", put.main)
    put("identities", "Apple Development\nDeveloper ID Application\n")
    put("apple", "Accepted")
    return box, repo, do, put, os.path.join(box, "hub", "mac-app-" + tree[:12])


def digest(folder):
    with open(os.path.join(folder, "Qoo-Mac-Host.zip"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def packed(folder):
    """What Qoo-Mac-Host.json says there, and the app's files."""
    with open(os.path.join(folder, "Qoo-Mac-Host.json")) as f:
        about = json.load(f)
    assert about["sha256"] == digest(folder), about
    with zipfile.ZipFile(os.path.join(folder, "Qoo-Mac-Host.zip")) as z:
        return about, {name.split("/Contents/")[1]: z.read(name).decode() for name in z.namelist()}


def test_mac_app_signed(s):
    """The app from main is signed, waits as a draft, and is the one to be had from then on."""
    box, repo, do, put, draft = signing(s)
    app = os.path.join(repo, "build-mac", "app")
    assert "not signed" in do("sh", "mac/get-app.sh")
    about, files = packed(app)
    assert not about["signed"] and files["MacOS/qoo-mac-host"] == "12", "the newest, from whatever branch"

    said = do("sh", "mac/sign-app.sh")
    assert "Apple has accepted it" in said and "Somebody" not in said and "TEAM" not in said, said
    about, files = packed(draft)
    assert about["signed"] is True and about["least"] == "15.2" and about["time"] == 1, about
    assert (files["MacOS/qoo-mac-host"], files["signature"], files["CodeResources"]) == ("11", "A" * 40, "ticket")
    assert packed(os.path.join(repo, "build-mac", "signed")) == (about, files)
    with open(os.path.join(box, "calls")) as f:
        calls = f.read()
    signed = [line for line in calls.splitlines() if line.startswith("codesign --force")]
    assert len(signed) == 2 and signed[0].endswith("/MacOS/qoo-mac-host") and signed[1].endswith(".app"), signed
    assert all("--options runtime --timestamp --sign" in line for line in signed), signed

    assert "signed (mac-app-" in do("sh", "mac/get-app.sh")
    assert packed(app) == (about, files)
    put("broken", "1")
    assert "signed (mac-app-" in do("sh", "mac/get-app.sh"), "a line that broke once should not matter"
    put("broken", "9")
    assert "does not say" in do("sh", "mac/get-app.sh", fails=True), "the other one instead of the signed one"
    put("broken", "2")
    do("sh", "mac/sign-app.sh")  # (Once more: the draft is replaced.)
    os.rename(os.path.join(box, "bin", "spctl"), os.path.join(box, "spctl"))
    with open(os.path.join(box, "bin", "spctl"), "w") as f:  # (The line breaks once the app is signed.)
        f.write('#!/bin/sh\necho 2 >"$BOX/broken"\n')
    os.chmod(os.path.join(box, "bin", "spctl"), 0o755)
    assert "It is a draft" in do("sh", "mac/sign-app.sh")
    os.rename(os.path.join(box, "spctl"), os.path.join(box, "bin", "spctl"))
    put("out", "")
    assert "stays as it is" in do("sh", "mac/sign-app.sh", fails=True)
    # A signed one that is not what it says is not taken.
    do("sh", "mac/get-app.sh")
    was = packed(app)
    assert was[0]["signed"] and was[1] == files
    with open(os.path.join(draft, "Qoo-Mac-Host.zip"), "ab") as f:
        f.write(b"more")
    assert "sum" in do("sh", "mac/get-app.sh", fails=True)
    assert packed(app) == was, "the one from before should have stayed"
    assert not [name for name in os.listdir(s.dir) if name.startswith("tmp.")], "something was left behind"


def test_mac_app_not_signed(s):
    """Whatever goes wrong at signing leaves no signed app and no draft."""
    box, repo, do, put, draft = signing(s)

    def fails(why, *options):
        said = do("sh", "mac/sign-app.sh", *options, fails=True)
        assert why in said, said
        assert not os.path.exists(draft) and not os.path.exists(os.path.join(repo, "build-mac", "signed"))

    put("identities", "Apple Development\n")
    fails("no Developer ID")
    put("identities", "Developer ID Application\nDeveloper ID Application\n")
    fails("qooo", "--profile", "qooo")  # (The same one in two keychains is one.)
    put("apple", "Invalid")
    fails("did not accept")
    put("apple", "")
    fails("no answer")
    put("apple", "In Progress")
    fails("no answer")
    put("apple", "Accepted")
    put("refused", "")
    fails("not allowed")
    os.unlink(os.path.join(box, "refused"))
    put("hub/runs-main", "")
    fails("not built")
    with open(os.path.join(repo, "mac", "host", "main.swift"), "a") as f:
        f.write("changed")
    fails("not committed")

    # A try needs neither a certificate nor Apple, and changes nothing.
    put("identities", ""), put("apple", "")
    one = os.path.join(box, "hub", "run", "12")
    was = packed(one)
    assert "nothing is signed" in do("sh", "mac/sign-app.sh", "--try", "--from", one)
    assert packed(one) == was and not os.path.exists(draft)
    assert not os.path.exists(os.path.join(repo, "build-mac", "signed"))

    # What is taken from a folder by hand makes no draft, even from where get-app.sh puts it.
    put("identities", "Developer ID Application\n"), put("apple", "Accepted"), put("hub/runs-main", put.main)
    do("git", "checkout", "-q", "mac/host")
    do("env", "QOO_APP=main", "sh", "mac/get-app.sh")
    do("sh", "mac/sign-app.sh", "--from", "build-mac/app")
    assert packed(os.path.join(repo, "build-mac", "signed"))[0]["signed"] and not os.path.exists(draft)


# ---- a window that is used on the Mac itself ------------------------------------------------

AT_THE_MAC = {"QOO_TEST_LOCAL_INPUT": "1"}


def at_the_mac(s, *options, viewer=None, features=fakemac.HANDOFF, on=True):
    """This machine is in a window of that Mac: its mouse and its keyboard, and qoo-mac. Is "Use windows on this Mac"
    switched on with them?"""
    tablet, keys = handoff.hands_on(s) if on else cliplink.hands(s)
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    mac.features = features
    s.macs = getattr(s, "macs", []) + [mac]
    mac.app(1, "com.example.Notes", "Notes")
    mac.app(2, "com.example.Browser", "Browser")
    connect(s, mac, *options, viewer=viewer)
    wait_for(lambda: mac.said("show") or s.viewer.poll() is not None, "qoo-mac to connect")
    assert s.viewer.poll() is None, run.read(s.mac_log)
    return mac, tablet, keys


def placed(s, mac, w):
    """The Mac knows where its window is here, and that is so."""
    def so():
        at = w.place  # (once: from one look to the next it can be nowhere)
        return at and tuple(at[k] for k in "xywh") == content(s, w) and at["geometry"] == w.geometry and at
    return wait_for(so, f"the Mac to know where {w.title} is")


def offered(s, mac, w):
    """The Mac has it for that, and it can be pressed."""
    mac.handoff(w, fakemac.AVAILABLE)
    placed(s, mac, w)
    time.sleep(0.3)


def use_it(s, mac, w, tablet):
    """Press "Use on this Mac"."""
    x, y, width, _ = content(s, w)
    before = len(mac.said("handoff", w.id))
    tablet.move(x + width // 2, y + 11)
    tablet.button(1)
    tablet.button(0)
    assert tablet.sync()
    return wait_for(lambda: mac.said("handoff", w.id)[before:], "the Mac to be asked")[0]


def after(mac, m, *names):
    """What it has been told of these since that message."""
    return [x for x in mac.heard[mac.heard.index(m) + 1:] if x["name"] in (names or INPUT)]


INPUT = ("focus", "motion", "button", "scroll", "key", "leave")


def test_mac_use_a_window_there(s):
    """Whoever is at the Mac presses "Use on this Mac" on its picture. The Mac is told where that picture is, and is
    asked once. It is told of no click. What is held is let go of before that, and from then on nothing that is
    done in it here goes there, nor later; once it is back, whoever types anew types in it."""
    mac, tablet, keys = at_the_mac(s)
    assert mac.hello["features"] == fakemac.HANDOFF and mac.agreed
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    other = opened(s, mac, 12, 1, title="Other", w=300, h=200, color=GREEN)
    s.cmd("place", w.here, 300, 200)
    s.cmd("place", other.here, 1100, 500)
    place = placed(s, mac, w)
    assert place["valid"] == 1 and place["output"] and (place["output_w"], place["output_h"],
                                                       place["output_scale"]) == (1600, 900, 1), place
    assert not mac.said("handoff")
    offered(s, mac, w)
    x, y, width, _ = content(s, w)
    # The mouse is over it and a letter is held when they ask.
    tablet.move(x + 100, y + 200)
    tablet.move(x + 110, y + 210)
    assert tablet.sync()
    wait_for(lambda: mac.said("motion", 11), "the Mac to hear of the mouse")
    s.cmd("focus", 1, w.here)
    keys.key(30, 1)
    assert keys.sync()
    wait_for(lambda: mac.said("key", 11, repeat=1), "it to repeat")
    mac.takes = None
    revision = w.revision
    m = use_it(s, mac, w, tablet)
    assert (m["cursor"], m["who"], m["x"], m["y"]) == (1, 1, width // 2, 11), m
    assert (m["revision"], m["geometry"], m["number"]) == (revision + 1, w.geometry, w.number), m
    before = mac.heard[:mac.heard.index(m)]
    assert not [b for b in before if b["name"] == "button"], "the click went there, too"
    last = {name: [b for b in before if b["name"] == name][-1:] for name in ("focus", "leave", "place")}
    assert last["focus"][0]["on"] == 0 and last["leave"] and last["place"][0]["revision"] == m["revision"], last
    # It has not answered: here it waits, for as long as that takes.
    keys.key(30, 0)
    assert keys.sync()
    s.type(1, "abc")
    s.click_window(1, w.here, 100, 200)
    s.cmd("scroll", 1, 2)
    time.sleep(0.5)
    assert not after(mac, m), after(mac, m)
    mac.handoff(w, fakemac.PENDING, m["sequence"])
    mac.handoff(w, fakemac.IN_USE, m["sequence"])
    mac.result(w, m["sequence"], fakemac.PASSED_ON)
    wait_for(lambda: s.windows()[w.here].get("on_mac"), "it to be in use there")
    s.type(1, "abc")
    s.cmd("focus", 1, other.here)
    s.cmd("focus", 1, w.here)
    s.type(1, "abc")
    time.sleep(0.3)
    assert not [x for x in after(mac, m) if x["id"] == 11], after(mac, m)
    # The other window of that app is as before.
    s.click_window(1, other.here)
    s.type(1, "x")
    wait_for(lambda: other.text == "x", "a letter in the other one")
    s.cmd("focus", 1, w.here)
    time.sleep(0.3)
    # It is back. That alone is no reason to type there.
    mac.handoff(w, fakemac.AVAILABLE)
    wait_for(lambda: not s.windows()[w.here].get("on_mac"), "it to be back")
    time.sleep(0.3)
    assert not [x for x in after(mac, m) if x["id"] == 11], after(mac, m)
    s.type(1, "z")
    wait_for(lambda: w.text.endswith("z"), "a letter")
    its = [x for x in after(mac, m, "focus", "key") if x["id"] == 11]
    assert [(x["name"], x.get("on", x.get("down"))) for x in its] == [("focus", 1), ("key", 1), ("key", 0)], its
    assert w.text.count("z") == 1 and "b" not in w.text
    # And once more, with a click in it in between.
    s.click_window(1, w.here, 100, 200)
    wait_for(lambda: mac.said("button", 11, down=0), "a click")
    again = use_it(s, mac, w, tablet)
    assert again["sequence"] > m["sequence"] and len(mac.said("handoff")) == 2, mac.said("handoff")
    # Where that was is as exact as the mouse is, half a point, too.
    s.cmd("focus", 1, other.here)
    offered(s, mac, other)
    x, y, width, _ = content(s, other)
    tablet.move(2 * (x + width // 2) + 1, 2 * (y + 11) + 1, 3200, 1800)
    tablet.button(1)
    tablet.button(0)
    assert tablet.sync()
    half = wait_for(lambda: mac.said("handoff", 12), "the Mac to be asked")[0]
    assert (half["x"], half["y"]) == (width // 2 + 0.5, 11.5), half
    assert not mac.wrong, mac.wrong


test_mac_use_a_window_there.env = AT_THE_MAC


def test_mac_where_its_window_is(s):
    """The Mac is told where its window is: when that is certain, and with the picture that is seen. It is taken
    back when it moves, has another size there, or is seen by nobody; and nothing is said while it only shows
    other pictures."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Film", w=600, h=400, color=BLUE)
    placed(s, mac, w)
    count = len(mac.said("place"))
    for i in range(30):
        mac.change(w, color=(250 - 8 * i, 10 + 8 * i, 90))
        wait_for(lambda: not w.waiting, "it to be seen", 3, interval=0.01)
    time.sleep(0.3)
    assert len(mac.said("place")) == count, mac.said("place")[count:]

    def again(what, back=lambda: None):
        before = w.revision
        what()
        wait_for(lambda: w.revision > before and not w.place, "it to be taken back")
        back()
        placed(s, mac, w)
        assert w.revision == before + 2, mac.said("place", 11)[-4:]

    again(lambda: s.cmd("place", w.here, 420, 260))
    again(lambda: s.cmd("desktop", 1, 2), lambda: s.cmd("desktop", 1, 1))
    again(lambda: mac.status(1), lambda: (mac.status(0), mac.draw(w)))  # (it is grey until there is a new one)
    # The Mac changes its size. What is seen is of before, until there is a new picture.
    mac.held_back = True
    before = w.revision
    mac.change(w, w=640)
    wait_for(lambda: w.revision > before and not w.place, "it to be taken back")
    time.sleep(0.4)
    assert w.revision == before + 1
    mac.held_back = False
    mac.draw(w)
    assert placed(s, mac, w)["w"] == 640
    # It fills half of the screen, and the Mac window cannot: the place is that of its picture.
    mac.change(w, most=(500, 300))
    s.cmd("tile", w.here, "left")
    wait_for(lambda: (w.w, w.h) == (500, 300), "the Mac window to do what it can")
    wait_for(lambda: (w.place or {}).get("w") == 500, "its place")
    x, y, width, height = content(s, w)
    assert [w.place[k] for k in "xywh"] == [x + (width - 500) // 2, y + (height - 300) // 2, 500, 300], w.place
    mac.handoff(w, fakemac.AVAILABLE)
    time.sleep(0.4)
    tablet.move(int(w.place["x"]) + 250, int(w.place["y"]) + 11)
    tablet.button(1)
    tablet.button(0)
    assert tablet.sync()
    m = wait_for(lambda: mac.said("handoff"), "the Mac to be asked")[0]
    assert (m["x"], m["y"]) == (250, 11), m
    assert not mac.wrong, mac.wrong


test_mac_where_its_window_is.env = AT_THE_MAC


def test_mac_says_no_to_that(s):
    """For each thing that can become of it there is one line; and then the window is as before. What the Mac says of
    an older request, or to none, changes nothing."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    for result, words in ((fakemac.NO_TURN, "did not bring Notes to the front"), (fakemac.OLD_PICTURE, "has just changed"),
                          (fakemac.UNSUPPORTED, "cannot be brought to the front"), (fakemac.DROPPED, "was called off")):
        mac.takes = result
        offered(s, mac, w)
        m = use_it(s, mac, w, tablet)
        wait_for(lambda: words in run.read(s.mac_log), f"a word about {words}")
        assert not s.windows()[w.here].get("on_mac")
        s.type(1, "k")
        wait_for(lambda: after(mac, m, "key"), "a letter to go there again")
    assert run.read(s.mac_log).count("Notes") == 4, run.read(s.mac_log)
    # It says so at once, and never that it waits.
    mac.takes = None
    offered(s, mac, w)
    first = use_it(s, mac, w, tablet)
    mac.result(w, first["sequence"], fakemac.UNSUPPORTED)
    mac.handoff(w, fakemac.AVAILABLE, first["sequence"])
    time.sleep(0.3)
    second = use_it(s, mac, w, tablet)
    for state in fakemac.IN_USE, fakemac.UNAVAILABLE:
        mac.handoff(w, state, first["sequence"])
    mac._send(fakemac.RESULT, w.id, struct.pack("!IB", first["sequence"], fakemac.DROPPED))
    time.sleep(0.3)
    assert not s.windows()[w.here].get("on_mac")
    s.type(1, "k")
    time.sleep(0.2)
    assert not after(mac, second), "the second one is not answered yet"
    mac.handoff(w, fakemac.PENDING, second["sequence"])
    mac.result(w, second["sequence"], fakemac.PASSED_ON)  # (first this, and then how it is)
    time.sleep(0.2)
    s.type(1, "k")
    time.sleep(0.2)
    assert not after(mac, second)
    mac.handoff(w, fakemac.IN_USE, second["sequence"])
    wait_for(lambda: s.windows()[w.here].get("on_mac"), "it to be in use there")
    # The window goes at the Mac, and something about it is still on its way.
    mac.gone(w)
    wait_for(lambda: w.here not in s.windows(), "it to go")
    mac.handoff(w, fakemac.AVAILABLE)
    mac.result(w, second["sequence"], fakemac.DROPPED)
    opened(s, mac, 13, 1, title="Still here", w=300, h=200)
    assert not mac.wrong, mac.wrong


test_mac_says_no_to_that.env = AT_THE_MAC


def says(mac, w, state, sequence=0):
    """The Mac says so, whatever the pretend one thinks of it."""
    mac._send(fakemac.HANDOFF_STATE, w.id, struct.pack("!BI", state, sequence))


def how_is(s, mac, w):
    """Is it used there, does it wait, or is it here as any other window?"""
    time.sleep(0.25)
    if s.windows()[w.here].get("on_mac"):
        return "there"
    had = len(mac.said("key", w.id))
    s.type(1, "k")
    time.sleep(0.25)
    return "here" if len(mac.said("key", w.id)) > had else "waits"


def not_offered(s, mac, w, tablet):
    """A press there is for the app, if for anybody."""
    time.sleep(0.25)
    x, y, width, _ = content(s, w)
    had = len(mac.said("handoff"))
    tablet.move(x + width // 2, y + 11)
    tablet.button(1)
    tablet.button(0)
    assert tablet.sync()
    time.sleep(0.4)
    return len(mac.said("handoff")) == had


def test_mac_what_it_says_is_about_one_request(s):
    """What the Mac says counts for the request it names, if that is the one there is. That it does not have the
    window for that counts at any time: nothing is waited for then, and what still comes of it changes nothing."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    s.cmd("focus", 1, w.here)
    NONE, OFFERED, PENDING, AWAY = range(4)
    mac.takes = None
    result = lambda m, of: mac._send(fakemac.RESULT, w.id, struct.pack("!IB", m["sequence"], of))
    # Nobody has asked: so it cannot be in use there, nor be waited for.
    for state, sequence in (PENDING, 0), (AWAY, 0), (PENDING, 77), (AWAY, 77), (OFFERED, 77):
        says(mac, w, state, sequence)
        assert how_is(s, mac, w) == "here", (state, sequence)
    assert not_offered(s, mac, w, tablet)

    # It was asked for. What the Mac said before it knew of that is no answer.
    offered(s, mac, w)
    first = use_it(s, mac, w, tablet)
    says(mac, w, OFFERED)
    says(mac, w, AWAY)
    says(mac, w, OFFERED, first["sequence"] - 1)
    says(mac, w, AWAY, first["sequence"] + 1)
    assert how_is(s, mac, w) == "waits"
    # The Mac takes it back.
    mac.handoff(w, NONE)
    assert how_is(s, mac, w) == "here"
    for state in PENDING, AWAY, OFFERED:
        says(mac, w, state, first["sequence"])
        assert how_is(s, mac, w) == "here", state
    assert not_offered(s, mac, w, tablet)

    # It has it again, and is asked again. Only now comes what became of the first one.
    offered(s, mac, w)
    second = use_it(s, mac, w, tablet)
    for state in AWAY, NONE, OFFERED:
        says(mac, w, state, first["sequence"])
    result(first, fakemac.NO_TURN)
    assert how_is(s, mac, w) == "waits" and "Notes" not in run.read(s.mac_log), run.read(s.mac_log)
    # First how it is, and then what came of it.
    mac.handoff(w, AWAY, second["sequence"])
    assert how_is(s, mac, w) == "there"
    says(mac, w, OFFERED, first["sequence"])
    result(second, fakemac.PASSED_ON)
    assert how_is(s, mac, w) == "there"
    mac.handoff(w, OFFERED, second["sequence"])
    w.asked = 0
    assert how_is(s, mac, w) == "here"
    says(mac, w, AWAY, second["sequence"])  # (it does not go there by itself)
    assert how_is(s, mac, w) == "here"

    # And the other way round. (What it said before it knew of that does not count for how it is then, either.)
    third = use_it(s, mac, w, tablet)
    says(mac, w, OFFERED)
    mac.result(w, third["sequence"], fakemac.PASSED_ON)
    assert how_is(s, mac, w) == "waits"
    mac.handoff(w, AWAY, third["sequence"])
    assert how_is(s, mac, w) == "there"
    mac.handoff(w, NONE)
    assert how_is(s, mac, w) == "here"
    says(mac, w, AWAY, third["sequence"])
    assert how_is(s, mac, w) == "here" and not_offered(s, mac, w, tablet)

    # It comes to nothing. Whether it can be asked for again is for the Mac to say.
    offered(s, mac, w)
    fourth = use_it(s, mac, w, tablet)
    mac.result(w, fourth["sequence"], fakemac.DROPPED)
    wait_for(lambda: "was called off" in run.read(s.mac_log), "a word about that")
    result(fourth, fakemac.NO_TURN)  # (there is one of those)
    assert how_is(s, mac, w) == "here" and not_offered(s, mac, w, tablet)
    mac.handoff(w, OFFERED, fourth["sequence"])
    time.sleep(0.3)
    use_it(s, mac, w, tablet)
    assert run.read(s.mac_log).count("Notes") == 1, run.read(s.mac_log)
    assert not mac.wrong, mac.wrong


test_mac_what_it_says_is_about_one_request.env = AT_THE_MAC


def test_mac_locked_while_it_was_asked(s):
    """The Mac is locked, or sleeps: then nothing of that is left. It has to have the window for that anew, and to
    be told anew where that is, with a picture that is of after that."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    for session in 1, 2:
        mac.takes = None
        offered(s, mac, w)
        m = use_it(s, mac, w, tablet)
        before = w.revision
        mac.status(session)
        wait_for(lambda: w.revision == before + 1 and not w.place, "it to be taken back")
        if session == 1:
            mac.handoff(w, fakemac.UNAVAILABLE)
            says(mac, w, fakemac.AVAILABLE)  # (from before, or for nobody)
        else:
            w.state, w.asked = fakemac.UNAVAILABLE, 0  # (it goes without saying)
        mac.status(0)
        time.sleep(0.4)
        assert w.revision == before + 1, mac.said("place", 11)[-2:]  # (what it shows is grey)
        for state in fakemac.PENDING, fakemac.IN_USE, fakemac.AVAILABLE:
            says(mac, w, state, m["sequence"])
        mac._send(fakemac.RESULT, w.id, struct.pack("!IB", m["sequence"], fakemac.PASSED_ON))
        mac.draw(w)
        placed(s, mac, w)
        assert w.revision == before + 2 and how_is(s, mac, w) == "here"
        assert not_offered(s, mac, w, tablet)
        # And from then on as ever.
        offered(s, mac, w)
        assert use_it(s, mac, w, tablet)["revision"] == before + 3
        mac.handoff(w, fakemac.UNAVAILABLE)
    assert not mac.wrong, mac.wrong


test_mac_locked_while_it_was_asked.env = AT_THE_MAC


def test_mac_nothing_goes_there_while_a_number_is_compared(s):
    """Somebody at the Mac compares a number: what was agreed before that is over, and nothing is offered until they
    have. Not even if the number is not seen here."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    number = lambda: s.cmd("outputs")["outputs"][0].get("number")
    mac.takes = None

    def compares(ends):
        mac.match("042317")
        wait_for(lambda: number() == "up", "the number")
        assert how_is(s, mac, w) == "here" and not_offered(s, mac, w, tablet)
        says(mac, w, fakemac.AVAILABLE)
        assert not_offered(s, mac, w, tablet)
        ends()
        wait_for(lambda: number() is None, "the number to go", 8)
        assert not_offered(s, mac, w, tablet), "what it said meanwhile counts after all"

    offered(s, mac, w)
    compares(lambda: mac.match(None))
    offered(s, mac, w)
    m = use_it(s, mac, w, tablet)
    compares(lambda: None)  # (nobody did, in time)
    says(mac, w, fakemac.IN_USE, m["sequence"])
    assert how_is(s, mac, w) == "here"
    offered(s, mac, w)
    use_it(s, mac, w, tablet)
    assert not mac.wrong, mac.wrong


test_mac_nothing_goes_there_while_a_number_is_compared.env = {**AT_THE_MAC, "QOO_MAC_NUMBER_MS": "4000"}


def test_mac_only_what_is_seen_there(s):
    """Where a window is the Mac is told once its picture has been on the screen there. Behind another one nobody
    sees it, even if it was seen elsewhere before."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=300, h=200, color=BLUE)
    s.cmd("place", w.here, 60, 60)
    placed(s, mac, w)
    over = opened(s, mac, 12, 1, title="Large", w=900, h=600, color=GREEN)
    s.cmd("place", over.here, 500, 100)
    placed(s, mac, over)
    before = w.revision
    s.cmd("place", w.here, 800, 300)
    s.cmd("focus", 1, over.here)
    wait_for(lambda: w.revision == before + 1 and not w.place, "it to be taken back")
    time.sleep(0.8)
    assert w.revision == before + 1, w.place
    s.cmd("place", over.here, 20, 300)  # (so that it shows)
    assert placed(s, mac, w)["revision"] == before + 2
    assert w.place["x"] == content(s, w)[0]
    assert not mac.wrong, mac.wrong


test_mac_only_what_is_seen_there.env = AT_THE_MAC


def test_mac_the_pretend_one_is_strict(s):
    """What the pretend Mac takes is what the agreement allows: no request with a place that has been taken back, and
    none while there is one, or while it has not said that it has the window for that."""
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
    s.macs = [mac]
    its = {(name, says.split("revision=")[1].split()[0], says.split("sequence=")[1].split()[0] if "sequence=" in says else ""):
           fakemac.parse(struct.unpack("!IHHI", data[:12])[1], 11, data[12:])
           for who, name, data, says in examples() if who == "viewer" and name in ("place", "handoff")}
    place, back, mouse, by_key = (its[key] for key in (("place", "6", ""), ("place", "7", ""), ("handoff", "6", "45"),
                                                       ("handoff", "6", "46")))

    def fresh(sequence, state=fakemac.AVAILABLE):
        mac.agreed, mac.sequence = True, sequence - 1
        w = mac.windows[11] = fakemac.Window(mac, 11, 1, w=500, h=320)
        w.geometry, w.revision, w.state, w.credited = 3, 5, state, {2: 3}
        mac._check(place)
        return w

    def no(m):
        try:
            mac._check(m)
        except AssertionError:
            return True
    fresh(45)
    mac._check(mouse)
    fresh(46)
    mac._check(by_key)  # (by itself: it does not take the other one to have been there)
    fresh(45)
    mac._check(back)
    assert no(mouse), "with a place that was taken back"
    fresh(45).asked = 44
    assert no(mouse), "while there is one"
    for state in fakemac.UNAVAILABLE, fakemac.PENDING, fakemac.IN_USE:
        fresh(45, state)
        assert no(mouse), state
    mac.windows.clear()


def test_mac_lost_while_a_window_is_used_there(s):
    """The line breaks: all of that is over, and nothing of it is taken up again by itself."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    offered(s, mac, w)
    use_it(s, mac, w, tablet)
    wait_for(lambda: s.windows()[w.here].get("on_mac"), "it to be in use there")
    mac.match("042317")
    number = lambda: s.cmd("outputs")["outputs"][0].get("number")
    wait_for(lambda: number() == "up", "the number")
    mac.go_away()
    wait_for(lambda: not s.windows()[w.here].get("on_mac") and number() is None, "all of it to be over")
    wait_for(lambda: mac.conn is None, "the line to be gone")
    mac.heard.clear()
    mac.listen()
    wait_for(lambda: mac.viewers == 2 and mac.said("shown", 11), "it to be back", 15)
    placed(s, mac, w)
    assert mac.said("place", 11)[0]["revision"] == 1 and not s.windows()[w.here].get("on_mac")
    assert mac.match("000000") == 1  # (they are counted anew)
    wait_for(lambda: number() == "up", "the number")
    mac.match(None)
    offered(s, mac, w)
    use_it(s, mac, w, tablet)
    assert not mac.wrong, mac.wrong


test_mac_lost_while_a_window_is_used_there.env = AT_THE_MAC


def test_mac_before_that_is_switched_on(s):
    """It is off unless somebody at the machine switches it on. The Mac is told nothing until then, and from then on
    it goes for the windows that are there already."""
    mac, tablet, keys = at_the_mac(s, on=False)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    mac.match("042317")
    s.type(1, "a")
    wait_for(lambda: w.text == "a", "a letter")
    time.sleep(0.5)
    assert mac.agreed and not mac.said("place") and "number" not in s.cmd("outputs")["outputs"][0]
    handoff.switch_on(s, keys)
    placed(s, mac, w)
    says(mac, w, fakemac.AVAILABLE)  # (somebody at the Mac still looks for that number)
    assert not_offered(s, mac, w, tablet)
    assert "number" not in s.cmd("outputs")["outputs"][0], "one that is from before came after all"
    mac.match(None)
    offered(s, mac, w)
    use_it(s, mac, w, tablet)
    assert not mac.wrong, mac.wrong


test_mac_before_that_is_switched_on.env = AT_THE_MAC


def test_mac_switched_off_while_a_window_is_used_there(s):
    """It is switched off in qoo: then it is nowhere, as far as the Mac is told, and this window is as any other."""
    mac, tablet, keys = at_the_mac(s)
    w = opened(s, mac, 11, 1, title="Shopping", w=600, h=400, color=BLUE)
    offered(s, mac, w)
    use_it(s, mac, w, tablet)
    wait_for(lambda: s.windows()[w.here].get("on_mac"), "it to be in use there")
    s.cmd("set", "mac_handoff", "off")
    wait_for(lambda: not w.place and not s.windows()[w.here].get("on_mac"), "it to be over")
    s.type(1, "k")
    wait_for(lambda: w.text == "k", "a letter")
    mac.match("042317")
    time.sleep(0.3)
    assert s.cmd("outputs")["outputs"][0].get("number") is None
    assert not mac.wrong, mac.wrong


test_mac_switched_off_while_a_window_is_used_there.env = AT_THE_MAC


def test_mac_number_to_compare(s):
    """The Mac has a number shown here, also while none of its windows is open. One that it has taken back, or whose
    time is over, never comes again; and what comes late takes away none that is newer."""
    mac, tablet, keys = at_the_mac(s)
    number = lambda: s.cmd("outputs")["outputs"][0].get("number")
    up = lambda: wait_for(lambda: number() == "up", "the number", 5)

    def none():
        time.sleep(0.3)
        assert number() is None
    assert not s.windows()
    first = mac.match("042317")
    up()
    mac.match(None, first)
    wait_for(lambda: number() is None, "it to be taken back")
    mac.match("042317", first)
    none()
    second = mac.match("111111")
    up()
    mac.match(None, first)
    time.sleep(0.3)
    assert number() == "up", "one that is older took it away"
    third = mac.match("222222")
    mac.match(None, second)
    time.sleep(0.3)
    assert number() == "up"
    mac.status(1)
    wait_for(lambda: number() is None, "it to go with the Mac that is locked")
    mac.status(0)
    none()
    mac.match(None, 9)  # (one that has not come yet)
    mac.match("333333", 9)
    none()
    mac.match("444444", 10)
    up()
    wait_for(lambda: number() is None, "its time to be over", 6)  # (QOO_MAC_NUMBER_MS)
    mac.match("444444", 10)
    none()
    said = run.read(s.mac_log) + run.read(s.log.name)
    assert not re.search("042317|111111|222222|444444|444 444", said), "it is in a log"
    assert third == 3 and not mac.wrong, mac.wrong


test_mac_number_to_compare.env = {**AT_THE_MAC, "QOO_MAC_NUMBER_MS": "3000"}


def as_ever(s, mac, w):
    """Its window is one as before there was any of that, and it hears nothing of it."""
    s.click_window(1, w.here, w.w // 2, 11)
    s.type(1, "abc")
    wait_for(lambda: w.text == "abc", "three letters")
    assert mac.said("button", w.id, down=1) and not mac.said("place") and not mac.said("handoff")
    mac.raw(head(0x8021, 5, w.id) + bytes([3, 0, 0, 0, 0]))  # (that it may skip)
    mac.raw(head(0x8022, 11) + b"\0\0\0\1\1" + b"042317")
    mac.change(w, title="Still here")
    wait_for(lambda: s.windows()[w.here]["title"] == "Still here", "another title")
    assert not s.windows()[w.here].get("on_mac") and "number" not in s.cmd("outputs")["outputs"][0]
    assert not mac.wrong, mac.wrong


def test_mac_that_knows_nothing_of_that(s):
    """An older host says nothing of it, and is told nothing. An older qoo has nothing of it: then the host hears
    what it always did. Either way these windows are as they were."""
    mac, tablet, keys = at_the_mac(s, features=0)
    assert mac.hello["features"] == fakemac.HANDOFF and not mac.agreed
    as_ever(s, mac, opened(s, mac, 11, 1, title="Old host", w=600, h=400, color=BLUE))
    s.viewer.terminate()
    s.viewer.wait(10)
    mac.close()
    s.macs.remove(mac)
    # (qoo has it for nobody who is not called that.)
    other = os.path.join(s.dir, "another")
    shutil.copy(BIN, other)
    mac = fakemac.FakeMac(os.path.join(s.runtime, "mac-2.sock"))
    s.macs.append(mac)
    mac.app(1, "com.example.Notes", "Notes")
    connect(s, mac, viewer=other)
    wait_for(lambda: mac.said("show"), "qoo-mac to connect")
    assert mac.hello["features"] is None and not mac.agreed
    as_ever(s, mac, opened(s, mac, 11, 1, title="Old qoo", w=600, h=400, color=BLUE))


test_mac_that_knows_nothing_of_that.env = AT_THE_MAC


def test_mac_that_says_hello_first(s):
    """The first Qoo Mac Host says hello as soon as somebody is there, before it reads anything; through a door,
    once it has heard from here. So nobody may wait for the other's. It knows nothing of using windows there, and
    whether that is switched on in qoo makes no difference to what it hears."""
    handoff.hands_on(s)
    s.cmd("output", s.cmd("outputs")["outputs"][0]["name"], "scale", 2)
    hellos, s.macs = [], []
    for on, first in (True, True), (True, False), (False, True):
        if not on:
            s.cmd("set", "mac_handoff", "off")
        mac = fakemac.FakeMac(os.path.join(s.runtime, "mac.sock"))
        mac.features, mac.first = 0, first
        s.macs.append(mac)
        mac.app(1, "com.example.Notes", "Notes")
        connect(s, mac)
        wait_for(lambda: mac.said("show") or s.viewer.poll() is not None, "qoo-mac to connect")
        assert s.viewer.poll() is None, run.read(s.mac_log)
        hellos.append(mac.hello)
        w = opened(s, mac, 11, 1, title="First host", w=600, h=400, color=BLUE)
        w.scale = mac.hello["scale"]
        mac.change(w)
        wait_for(lambda: mac.said("shown", w.id, number=w.number), "a sharp picture to be seen")
        as_ever(s, mac, w)
        s.viewer.terminate()
        s.viewer.wait(10)
        mac.close()
        wait_for(lambda: not s.windows(), "its window to go")
    assert hellos[0]["scale"] == 2 and hellos[0]["features"] == fakemac.HANDOFF, hellos
    assert hellos[0] == hellos[1] == hellos[2], hellos


test_mac_that_says_hello_first.env = AT_THE_MAC


TESTS = [honest(v) for k, v in list(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    run.TESTS = TESTS
    sys.exit(run.main(sys.argv))
