#!/usr/bin/env python3
"""Everything that comes and goes, many times over: what of it is left behind?

    python3 -B tests/growth.py [--rounds N] [--animations] [--list] [WHAT ...]

in the dev image. Each activity is done a while first, so that what is kept on purpose (fonts,
icons, the last few of something) is there. Then qoo is asked what there is ("qooctl stats"), the
activity is repeated N times, and it is asked again: windows, scene nodes, pictures, Wayland
objects, open files and connections have to be as many as before, and memory in use may not go on
growing: a table that fills up does so once, and what is lost is lost in the second half of the
rounds as it is in the first. It says so for each, and ends with 1 if one of them did not.

A leak check (ASAN_OPTIONS=detect_leaks=1 with the sanitizer build, see README.md here) finds what
nothing points to any more. This finds what something still does.

soak.py and long-day.py look at the same from outside, by the memory of the process.
long-life.py also follows the widgets hub, the door and the gate through each round.
"""
import argparse
import contextlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import run
import soak
from pulse import Pulse
from support import Own, Session, Told, Typist, Wire, lend, panel_item, plugged, screen_name

# What has to be as many as before; and how many bytes for each round are no growth.
SAME = ("nodes", "clients", "objects", "files", "windows", "cursors", "audiences", "connections")
BYTES = 24
AT_LEAST = 6000
# What has gone is let go of after so many seconds. (A program that was started may say for half a
# minute which start it comes of.)
LATER = {**dict.fromkeys(("windows", "clipboard", "screens", "people", "own", "guests", "mice", "desktops",
                          "plugging"), 5.2), "spawning": 31}


def tell(app, *words):
    """As Told.do, at once: a thousand rounds have no time to spare."""
    with open(app.log) as log:
        log.seek(0, 2)
        with open(app.fifo, "w") as f:
            f.write(" ".join(str(w) for w in words) + "\n")
        soak.until(lambda: log.readline().startswith(f"did {words[0]}"))


def activities(s, sound):
    tasks, base, _, _ = soak.workloads(s)
    out = screen_name(s)
    app = Told(s, 1, "growth")
    me = Typist(s, 60, 500)
    ids = lambda: {w["title"]: k for k, w in s.windows().items()}
    there = lambda title: soak.until(lambda: ids().get(title))
    gone = lambda title: soak.until(lambda: title not in ids())
    size = s.outputs()[out]["mode"]

    @contextlib.contextmanager
    def window(name, *more):
        tell(app, "new", name, *more)
        yield there(name)
        tell(app, "drop", name)
        gone(name)

    def arranging(i):
        with window("one") as w:
            for how in ("left", "top-right", "max", "none"):
                s.cmd("tile", w, how)
            for what in ("top", "desktops"):
                s.cmd("pin", w, what, "on")
                s.cmd("pin", w, what, "off")
            s.cmd("minimize", w)
            s.cmd("focus", 1, w)
            s.cmd("place", w, 120, 90, 420, 300)
            tell(app, "call", "one", f"called_{i}")
            tell(app, "call", "one", "one")
            s.cmd("fullscreen", w, "on")
            s.cmd("fullscreen", w, "off")

    def by_hand(i):
        with window("carried") as w:
            c = s.windows()[w]["content"]
            s.cmd("drag", 1, c["x"] + 60, c["y"] - 12, c["x"] + 160, c["y"] + 40)
            c = s.windows()[w]["content"]
            s.cmd("drag", 1, c["x"] + c["width"] + 2, c["y"] + c["height"] + 2,
                  c["x"] + c["width"] + 40, c["y"] + c["height"] + 30)

    def menus_of_apps(i):
        with window("page2") as w:
            tell(app, "menu", "menu", "page2", "at=20,20", "size=120x90")
            tell(app, "menu", "sub", "menu", "at=40,20", "size=90x60")
            tell(app, "drop", "sub")
            tell(app, "drop", "menu")
            tell(app, "part", "bit", "page2", 10, 10, 40, 40, "ff8800")
            tell(app, "swap", "bit", "0088ff")
            tell(app, "drop", "bit")

    def dialogs(i):
        with window("parent") as w:
            tell(app, "new", "child", "parent")
            there("child")
            tell(app, "modal", "child")
            s.cmd("minimize", w)
            s.cmd("focus", 1, w)
            tell(app, "drop", "child")
            gone("child")

    def panels(i):
        tell(app, "panel", "strip", "top")
        soak.until(lambda: s.layers())
        tell(app, "drop", "strip")
        soak.until(lambda: not s.layers())

    def drawing(i):
        with window("lively"):
            tell(app, "frames", "lively", "336699", 6)
            tell(app, "sharp", "lively")
            tell(app, "clear", "lively")
            tell(app, "opaque", "lively")

    def pointers(i):
        c = s.new_cursor(f"guest {i % 7}")
        s.cmd("move", c, 200 + i % 90, 200)
        s.cmd("click", c, 260, 220)
        s.cmd("cursor-color", c, "#ff8800")
        s.cmd("cursor-name", c, "Bea")
        s.cmd("cursor-remove", c)

    def mice(i):
        wire = Wire(os.path.join(s.runtime, "wayland-0"))
        wire.mouse()
        wire.keyboard()
        wire.move(300, 300, size["width"], size["height"])
        wire.button(1)
        wire.button(0)
        assert wire.sync()
        wire.line.close()
        soak.until(lambda: len(s.cursors()) == 1)

    def screens(i):
        name = s.cmd("output-add", "800x600", "beside")["name"]
        s.cmd("move", 1, size["width"] + 200, 200)
        with window("there"):
            s.cmd("output", name, "scale", 2)
            s.cmd("output", name, "mode", "1000x700", "scale", 1)
            s.cmd("output", name, "transform", 90)
            time.sleep(.03)
            s.cmd("output-remove", name)
        s.cmd("move", 1, 300, 300)

    def sizes(i):
        for how in (("mode", "1280x800"), ("scale", 1.5), ("scale", 2), ("scale", 1),
                    ("mode", f"{size['width']}x{size['height']}")):
            s.cmd("output", out, *how)
            time.sleep(.02)

    def desktops(i):
        d = s.cmd("desktop-add", out, text="Project")["desktop"]
        s.cmd("desktop", 1, d)
        s.cmd("desktop-infinite", out, d, "on")
        with window("far"):
            soak.until(lambda: s.q.cmd("view", 1, "zoom", 1).get("ok"))  # (it may be on its way still)
            for z in (.75, .4, 1.5):
                s.cmd("view", 1, "zoom", z)
                s.cmd("view", 1, "pan", 120, 80)
                time.sleep(.02)
            s.cmd("pinch", 1, "begin")
            s.cmd("pinch", 1, "by", .8)
            s.cmd("pinch", 1, "end")
            s.cmd("overview", 1, "on")
            time.sleep(.02)
            s.cmd("overview", 1, "off")
        s.cmd("desktop-infinite", out, d, "off")
        s.cmd("swipe", 1, "begin")
        s.cmd("swipe", 1, "by", 200, 0)
        s.cmd("swipe", 1, "end")
        s.cmd("desktop", 1, 1)
        s.cmd("desktop-remove", out, d)

    def switching(i):
        with window("other"):
            me.tap("alt+tab")
            me.down("alt")
            me.tap("tab")
            time.sleep(.25)  # (it shows only if it is held)
            me.tap("tab")
            me.tap("esc")
            me.up("alt")

    def sheets(i):
        for words in (*(("settings", p) for p in ("general", "appearance", "windows", "desktops", "agents",
                                                  "screens", "qooers", "mouse")),
                      ("qooers", "table"), ("qooers",), ("mine",), ("desktop", out, 1), ("window", base),
                      ("panel", out), ("running",), ("sound",), ("notifications",), ("qooer", 1)):
            s.cmd("sheet", 1, *words)
            s.cmd("launcher", 1)
        s.cmd("sheet", 1, "close")

    def finding(i):
        s.cmd("launcher", 1, "open")
        s.type(1, ("foot", "calc", "set", "4*7", "zzz")[i % 5])
        for key in ("Down", "Down", "Up", "BackSpace", "Tab"):
            s.cmd("key", 1, key)
        s.cmd("launcher", 1, "close")

    def bar(i):
        for kind in ("launcher", "clock", "desktop"):
            for x in [x for x in s.cmd("panel")["items"] if x["kind"] == kind][:2]:
                s.cmd("move", 1, x["x"] + 4, x["y"] + 4)
        s.cmd("tips")
        s.cmd("move", 1, 300, 300)

    def pictures(i):
        for words in (("whole",), ("window", base), ("area", 10, 100, 64, 48)):
            assert s.cmd("screenshot", 1, *words)
        for note in s.notifications():
            s.cmd("dismiss", note["id"])
        for f in Path(s.dir, "Pictures").glob("**/*.png"):
            f.unlink()

    def copying(i):
        s.cmd("clip", 1, "set", text="x" * 12000)
        assert len(s.cmd("clip", 1)["text"]) == 12000
        s.cmd("clip", 1, "set", text="done")

    def dragging(i):
        with window("from") as a:
            s.cmd("place", a, 40, 60, 300, 200)
            with window("to") as b:
                s.cmd("place", b, 480, 60, 300, 200)
                tell(app, "carry", "from")
                spot = lambda w: (w["content"]["x"] + 80, w["content"]["y"] + 80)
                was = s.windows()
                s.cmd("move", 1, *spot(was[a]))
                s.cmd("button", 1, "left", "down")
                s.cmd("move", 1, spot(was[a])[0] + 30, spot(was[a])[1])
                time.sleep(.02)
                s.cmd("move", 1, *spot(was[b]))
                time.sleep(.02)
                s.cmd("button", 1, "left", "up")
                time.sleep(.02)

    def locking(i):
        s.cmd("lock")
        s.type(1, "no")
        s.cmd("key", 1, "Escape")
        s.type(1, "pw\n")
        soak.until(lambda: not s.cmd("locked")["locked"])

    def programs(i):
        q = run.qooctl.Qoo(os.path.join(s.runtime, "qoo-wayland-0.sock"))
        q.cmd("windows")
        q.cmd("nonsense")
        q.file.close()
        q.sock.close()
        share, agent = lend(s, "passing")
        agent.cmd("me")
        agent.cmd("shot")
        agent.file.close()
        agent.sock.close()
        s.cmd("unshare", share["id"])

    def spawning(i):
        s.cmd("spawn", 1, text="true")

    def hearing(i):
        if not i % 4:
            old = list(sound.clients)
            for client in old:
                with contextlib.suppress(OSError):
                    client.shutdown(socket.SHUT_RDWR)
            soak.until(lambda: sound.clients and not set(old) & set(sound.clients))
            soak.until(lambda: s.q.cmd("mute", "off").get("ok"))
        s.cmd("volume", 30 + i % 40)
        s.cmd("sheet", 1, "sound")
        s.cmd("mute", "toggle")
        s.cmd("sheet", 1, "close")
        s.cmd("mute", "off")

    def widget_windows(i):
        s.cmd("widget", base, "on")
        s.cmd("widget", base, "off")
        s.cmd("focus", 1, base)

    def people(i):
        kim = Own(s, "Kim", "390x778@2", home=True)
        kim.cmd("desktop", "home")
        s.cmd("audience", kim.id, "size", "844x324@2")
        assert s.cmd("shot", "audience", kim.id)["png"]
        with window("hers") as w:
            s.cmd("send", w, "screen", f"home:{kim.who}")
            s.cmd("send", w, "screen", out)
        kim.cmd("sheet", kim.cursor, "mine")
        kim.cmd("sheet", kim.cursor, "close")
        s.cmd("audience", kim.id, "end")

    def plugging(i):
        wire = plugged(s, "Mouse", 1 + i % 3)
        wire.nudge(20, 5)
        assert wire.sync()
        wire.line.close()

    more = [arranging, by_hand, menus_of_apps, dialogs, panels, drawing, pointers, mice, screens, sizes, desktops,
            switching, sheets, finding, bar, pictures, copying, dragging, locking, programs, spawning, hearing,
            widget_windows, people, plugging]
    return [*tasks, *more]


def now(s):
    """What there is, once nothing changes any more."""
    was = None
    for _ in range(40):
        told = s.cmd("stats")
        told.pop("screens")
        look = {k: told[k] for k in SAME}, told["pictures"], told["drawn"], told["heap"]
        if look == was:
            break
        was = look
        time.sleep(.2)
    return told


def memory(s):
    return {line.split(":")[0]: int(line.split()[1])
            for line in Path("/proc", str(s.proc.pid), "smaps_rollup").read_text().splitlines()[1:]}


def left_behind(s, task, rounds, warm, later=0):
    """What there was before so many rounds of it and after: (then, now, what grew, the memory of
    each half of them)."""
    for i in range(warm):
        task(i)
    time.sleep(later)
    a = b = now(s)
    heap, half = [a["heap"]], max(1, rounds // 2)
    for _ in range(2):
        for i in range(half):
            task(i)
        time.sleep(later)
        b = now(s)
        heap.append(b["heap"])
    each = [(heap[1] - heap[0]) / half, (heap[2] - heap[1]) / half]
    bad = [k for k in SAME if a[k] != b[k]]
    bad += [k for k in ("pictures", "drawn") if a[k]["n"] < b[k]["n"]]
    if min(each) > BYTES and min(each) * half > AT_LEAST:
        bad.append("heap")
    return a, b, bad, each


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rounds", type=int, default=300)
    parser.add_argument("--animations", action="store_true", help="with everything that moves moving")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("what", nargs="*")
    args = parser.parse_args()
    os.makedirs(run.OUT, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qoo-sound-") as folder:
        sound = Pulse(folder)
        s = Session("growth", env={"QOO_HEADLESS_SIZE": "1024x640", "QOO_LOCK_PASSWORD": "pw",
                                   "QOO_TEST_LOCAL_INPUT": "1", **sound.env,
                                   # (What malloc keeps at hand for the next time counts as in use.)
                                   "GLIBC_TUNABLES": "glibc.malloc.tcache_count=0",
                                   "QOO_ANIMATIONS": "on" if args.animations else "off"},
                    config="fullscreen = window\n")
        grew = []
        try:
            s.cmd("move", 1, 300, 300)
            every = {t.__name__: t for t in activities(s, sound)}
            if args.list:
                print(*every)
                return 0
            assert set(args.what) <= set(every), f"one of {' '.join(every)}"
            print(f"{'':15} rounds  {'heap/round':>14} {'nodes':>11} {'objects':>11} {'files':>9} "
                  f"{'pictures':>13} {'drawn KB':>13} {'RSS KB':>15}  ms/round")
            for name in args.what or every:
                rss, began, warm = memory(s)["Rss"], time.monotonic(), max(12, args.rounds // 4)
                a, b, bad, each = left_behind(s, every[name], args.rounds, warm, LATER.get(name, 0))
                took = (time.monotonic() - began) * 1000 / (args.rounds + warm)
                grew += [name] if bad else []
                pair = lambda k: f"{a[k]}>{b[k]}"
                print(f"{name:15} {args.rounds:6}  {each[0]:7.0f} {each[1]:6.0f} {pair('nodes'):>11} {pair('objects'):>11} "
                      f"{pair('files'):>9} {a['pictures']['n']:>6}>{b['pictures']['n']:<6} "
                      f"{a['drawn']['bytes'] // 1024:>6}>{b['drawn']['bytes'] // 1024:<6} "
                      f"{rss:>7}>{memory(s)['Rss']:<7}  {took:.0f}{'   GREW: ' + ' '.join(bad) if bad else ''}",
                      flush=True)
                kinds = {k: (a["kinds"].get(k, 0), n) for k, n in b["kinds"].items() if n > a["kinds"].get(k, 0)}
                if kinds:
                    print(f"{'':15} more of:", *(f"{k} {x}>{y}" for k, (x, y) in kinds.items()))
            s.alive()
        finally:
            s.close()
            with contextlib.suppress(OSError):
                sound.close()
    print("what grew:", *grew) if grew else print("nothing grew")
    return 1 if grew else 0


if __name__ == "__main__":
    sys.exit(main())
