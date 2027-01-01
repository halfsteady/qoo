#!/usr/bin/env python3
"""What drawing costs: the same scenes each time, to compare one version with another.

    python3 -B tests/speed.py [--size WxH@SCALE ...] [--card virtio_gpu|other|none] [--seconds S]
                              [--save FILE] [--against FILE] [--list] [SCENE ...]

in the dev image (./dev shell), with nothing else running. For each scene, of every second:

    cpu       ms that qoo was at work (all of it, and not only drawing)
    pictures  how many there were
    each      ms that it took to draw one, and the longest
    new       of a picture, in thousands of points: what had changed (and had to be drawn again)
    card      MB that went to the graphics card
    pointer   how often only the pointer had to be moved, which the monitor draws itself
    hand      ms from what a hand did until the picture that shows it was on its way
    app       ... and from what an app drew
    woken     how often qoo was woken

A scene in which nothing changes has to have no pictures at all. The graphics card is the one of
the tests (tests/card.c): it takes pictures as a virtual machine's does (virtio_gpu, unless told
otherwise), into ordinary memory. A real one is slower to write to, and what the host does with a
picture is not in here at all: "card" says how much there is to do. And its monitor has no beat of
its own: 16 ms after a picture it wants the next. So what takes 2 ms longer makes it 53 a second
here and not 58, and on a real one there are 60 of both. The same run twice can differ by a fifth
in "cpu" and "each".

--save keeps the numbers, --against shows them beside those of another time.
"""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import run
from support import Own, Session, Typist, card, settled, wait_for

STEPS = 125  # a second: how often a mouse says that it has moved


class Stage:
    """One qoo with a monitor, two hands at its mice, and what the scenes need."""

    def __init__(self, size, kind, seconds):
        self.seconds = seconds
        points, scale = size.split("@") if "@" in size else (size, "1")
        env = {"QOO_HEADLESS_SIZE": points, "QOO_ANIMATIONS": "on", "QOO_AGENT_WINDOWS": "all",
               "WLR_RENDERER": os.environ.get("WLR_RENDERER", "pixman")}
        if kind != "none":
            env = card(DRIVER=kind, TOLD="", **env)
        self.s = Session("speed", env=env, config="fullscreen = window\n")
        self.card = kind != "none"
        self.scale = float(scale)
        self.pid = self.s.proc.pid
        self.s.cmd("output", "HEADLESS-1", "scale", scale)
        o = self.s.outputs()["HEADLESS-1"]
        self.w, self.h = o["width"], o["height"]
        self.wire = None

    def hand(self, x, y, which=0):
        """A mouse of this machine is moved there (or, with no such card, somebody's elsewhere)."""
        if self.card:
            with open(self.s.env["HAND"], "w") as f:
                f.write(f"move {which} {x / self.w:.6f} {y / self.h:.6f}\n")
        else:
            self.s.cmd("move", which + 1, int(x), int(y))

    def woken(self):
        return sum(int(line.split()[1]) for task in Path("/proc", str(self.pid), "task").iterdir()
                   for line in (task / "status").read_text().splitlines() if "ctxt_switches" in line and
                   line.startswith("voluntary"))

    def look(self):
        told = self.s.cmd("stats")
        waited = {f"{k}_{what}": told["screens"][0][k][what] for k in ("hand", "app") for what in ("n", "ms")}
        return dict(told["screens"][0], at=told["ms"], cpu=told["cpu_ms"], woken=self.woken(), **waited)

    def run(self, step=None, hz=STEPS, seconds=None):
        """Do that so many times a second: what it cost."""
        time.sleep(.7)
        seconds = seconds or self.seconds
        a, began, n = self.look(), time.monotonic(), 0
        while time.monotonic() - began < seconds:
            if step:
                step(n)
            n += 1
            time.sleep(max(0, began + (n / hz if step else seconds) - time.monotonic()))
        b = self.look()
        took = (b["at"] - a["at"]) / 1000
        d = {k: b[k] - a[k] for k in ("cpu", "pictures", "pointers", "points", "copied", "ms", "woken", "hand_n",
                                      "hand_ms", "app_n", "app_ms")}
        return {"cpu": d["cpu"] / took, "pictures": d["pictures"] / took,
                "each": d["ms"] / d["pictures"] if d["pictures"] else 0,
                "new": d["points"] / d["pictures"] / 1e3 if d["pictures"] else 0,
                "card": d["copied"] / took / 1e6, "pointer": d["pointers"] / took,
                "hand": d["hand_ms"] / d["hand_n"] if d["hand_n"] else 0,
                "app": d["app_ms"] / d["app_n"] if d["app_n"] else 0, "woken": d["woken"] / took}

    def window(self, title, x, y, w, h, does="exec cat"):
        size = f"{int(w)}x{int(h)}"
        win = self.s.spawn_window(1, f"foot -T {title} -w {size} -e sh -c 'ls -la /usr/bin | head -60; {does}'")["id"]
        self.s.cmd("place", win, int(x), int(y), int(w), int(h))
        return win

    def windows(self, n):
        """So many, all over the desktop."""
        across = math.ceil(math.sqrt(n))
        return [self.window(f"w{i}", 30 + (i % across) * self.w * .8 / across, 60 + (i // across) * self.h * .7 / across,
                            self.w * .35, self.h * .35) for i in range(n)]

    def clear(self):
        for win in list(self.s.windows()):
            self.s.cmd("close", win)
        wait_for(lambda: not self.s.windows(), "the windows to go")

    def circle(self, r=.2, which=0, x=.5, y=.5, phase=0):
        def step(n):
            a = n / 15 + phase
            self.hand(self.w * x + self.h * r * math.cos(a), self.h * y + self.h * r * math.sin(a), which)
        return step

    def held(self, win, dx, dy):
        """The button goes down on that part of a window (from the corner of its content)."""
        c = self.s.windows()[win]["content"]
        self.s.cmd("move", 1, int(c["x"] + (dx if dx >= 0 else c["width"] - dx)),
                   int(c["y"] + (dy if dy > -90 else c["height"] - dy - 100)))
        self.s.cmd("button", 1, "left", "down")


def scenes():
    def nothing(t):
        """nothing happens, with four windows open"""
        t.windows(4)
        return t.run(seconds=max(3, t.seconds))

    def pointer(t):
        """a pointer goes about over the desktop"""
        return t.run(t.circle())

    def pointer_windows(t):
        """a pointer goes about over windows, and their buttons"""
        t.windows(4)
        return t.run(t.circle(.35))

    def typing(t):
        """somebody types, 20 keys a second"""
        win = t.window("typed", 60, 80, t.w * .5, t.h * .6)
        t.s.cmd("focus", 1, win)
        return t.run(lambda n: t.s.type(1, "abcdefgh ijkl\n"[n % 14]), hz=20)

    def scrolling(t):
        """a long text goes by, in a window that fills the screen"""
        win = t.window("long", 60, 80, 600, 400, "while :; do ls -la /usr/bin | head -40; sleep .016; done")
        t.s.cmd("tile", win, "max")
        return t.run()

    def carrying(t):
        """somebody carries a window about"""
        win = t.windows(4)[-1]
        t.s.cmd("focus", 1, win)
        t.held(win, 120, -12)
        try:
            return t.run(t.circle())
        finally:
            t.s.cmd("button", 1, "left", "up")

    def sizing(t):
        """somebody pulls at the corner of a window"""
        win = t.window("pulled", 60, 80, t.w * .4, t.h * .4)
        c = t.s.windows()[win]["content"]
        t.s.cmd("move", 1, c["x"] + c["width"] + 2, c["y"] + c["height"] + 2)
        t.s.cmd("button", 1, "left", "down")
        try:
            return t.run(t.circle(.12, x=.6, y=.65))
        finally:
            t.s.cmd("button", 1, "left", "up")

    def two(t):
        """two people carry a window each"""
        a, b = t.windows(2)
        other = t.s.new_cursor("Bea")
        for c, w in ((1, a), (other, b)):
            box = t.s.windows()[w]["content"]
            t.s.cmd("move", c, box["x"] + 120, box["y"] - 12)
            t.s.cmd("button", c, "left", "down")
        left = t.circle(.15, 0, .3)

        def step(n):
            left(n)
            a = n / 12
            t.s.cmd("move", other, int(t.w * .7 + t.h * .15 * math.cos(a)), int(t.h * .5 + t.h * .15 * math.sin(a)))
        try:
            return t.run(step)
        finally:
            for c in (1, other):
                t.s.cmd("button", c, "left", "up")
            t.s.cmd("cursor-remove", other)

    def opening(t):
        """a window opens and closes, twice a second"""
        open_ = []

        def step(n):
            if n % 2 == 0:
                t.s.cmd("spawn", 1, text="foot -T short -w 500x300 -e cat")
            else:
                open_[:] = list(t.s.windows())
                for w in open_:
                    t.s.cmd("close", w)
        return t.run(step, hz=4)

    def turning(t):
        """a screen turns from one desktop to another, twice a second"""
        t.windows(4)
        return t.run(lambda n: t.s.cmd("desktop", 1, 1 + (n + 1) % 2), hz=2)

    def all_desktops(t):
        """the view of all desktops opens and closes, with 12 windows"""
        t.windows(12)
        return t.run(lambda n: t.s.cmd("overview", 1, "off" if n % 2 else "on"), hz=1.6)

    def all_desktops_pointer(t):
        """a pointer goes about in the view of all desktops"""
        t.windows(12)
        t.s.cmd("overview", 1, "on")
        settled(t.s)
        try:
            return t.run(t.circle(.35))
        finally:
            t.s.cmd("overview", 1, "off")

    def infinite(t, zoom, step):
        t.windows(16)
        t.s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        t.s.cmd("view", 1, "zoom", zoom)
        try:
            return t.run(step)
        finally:
            t.s.cmd("view", 1, "zoom", 1)
            t.s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")

    def infinite_moving(t):
        """an infinite desktop with 16 windows is pushed about"""
        return infinite(t, 1, lambda n: t.s.cmd("view", 1, "pan", 6 if n // 60 % 2 else -6, 2 if n // 40 % 2 else -2))

    def infinite_small(t):
        """the same at 60%"""
        return infinite(t, .6, lambda n: t.s.cmd("view", 1, "pan", 6 if n // 60 % 2 else -6, 2 if n // 40 % 2 else -2))

    def infinite_zooming(t):
        """the same, growing and shrinking"""
        return infinite(t, 1, lambda n: t.s.cmd("view", 1, "zoom", f"{.75 + .3 * math.sin(n / 25):.4f}"))

    def switching(t):
        """the window switcher, eight steps a second"""
        t.windows(12)
        me = Typist(t.s, 60, 500)
        me.down("alt")
        me.tap("tab")
        try:
            return t.run(lambda n: me.tap("tab"), hz=8)
        finally:
            me.tap("esc")
            me.up("alt")
            me.line.close()

    def apps(t):
        """going down the list of apps, 20 lines a second"""
        t.s.cmd("launcher", 1, "open")
        try:
            return t.run(lambda n: t.s.cmd("key", 1, "Down" if n // 25 % 2 == 0 else "Up"), hz=20)
        finally:
            t.s.cmd("launcher", 1, "close")

    def finding(t):
        """typing in Apps, 8 letters a second"""
        t.s.cmd("launcher", 1, "open")
        try:
            return t.run(lambda n: t.s.cmd("key", 1, "BackSpace") if n % 6 > 2 else t.s.type(1, "foo"[n % 6]), hz=8)
        finally:
            t.s.cmd("launcher", 1, "close")

    def notices(t):
        """notifications come and go, eight a second"""
        t.windows(4)
        def step(n):
            note = t.s.cmd("notify", 1, text=f"Build {n}\nReady in a moment")
            t.gone = getattr(t, "gone", []) + [note["id"]]
            if len(t.gone) > 3:
                t.s.cmd("dismiss", t.gone.pop(0))
        try:
            return t.run(step, hz=8)
        finally:
            for n in t.s.notifications():
                t.s.cmd("dismiss", n["id"])
            t.gone = []

    def titles(t):
        """a program changes the title of its window, 10 times a second"""
        t.windows(3)
        t.window("busy", 90, 120, t.w * .4, t.h * .4,
                 'i=0; while :; do i=$((i+1)); printf "\\033]0;working on it %s\\007" $i; sleep .1; done')
        return t.run()

    def watched(t):
        """somebody carries a window about, and somebody else watches by VNC"""
        win = t.windows(4)[-1]
        vnc = t.s.vnc_server(5977)
        vnc.follow(quiet=.3)
        import threading
        over = threading.Event()
        def watching():
            while not over.is_set():
                vnc.follow(quiet=.05)
        thread = threading.Thread(target=watching, daemon=True)
        thread.start()
        t.held(win, 120, -12)
        try:
            return t.run(t.circle())
        finally:
            t.s.cmd("button", 1, "left", "up")
            over.set()
            thread.join(5)
            vnc.close()
            t.s.helpers.pop().terminate()

    def own_screen(t):
        """somebody types, and somebody is on a screen of their own meanwhile"""
        win = t.window("typed", 60, 80, t.w * .5, t.h * .6)
        kim = Own(t.s, "Kim", "390x778@2")
        t.s.cmd("focus", 1, win)
        try:
            return t.run(lambda n: t.s.type(1, "abcdefgh ijkl\n"[n % 14]), hz=20)
        finally:
            t.s.cmd("audience", kim.id, "end")

    return [nothing, pointer, pointer_windows, typing, scrolling, carrying, sizing, two, opening, turning,
            all_desktops, all_desktops_pointer, infinite_moving, infinite_small, infinite_zooming, switching,
            apps, finding, notices, titles, watched, own_screen]


KINDS = (("cpu", 7, 1), ("pictures", 9, 1), ("each", 7, 2), ("new", 8, 1), ("card", 8, 1), ("pointer", 8, 1),
         ("hand", 6, 1), ("app", 6, 1), ("woken", 7, 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--size", nargs="+", default=["1280x800", "3456x2234@2"])
    parser.add_argument("--card", default="virtio_gpu", choices=("virtio_gpu", "other", "none"))
    parser.add_argument("--seconds", type=float, default=3)
    parser.add_argument("--save")
    parser.add_argument("--against")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("scene", nargs="*")
    args = parser.parse_args()
    every = {f.__name__: f for f in scenes()}
    if args.list:
        for name, f in every.items():
            print(f"{name:22} {f.__doc__}")
        return 0
    if not set(args.scene) <= set(every):
        parser.error("no such scene (see --list)")
    before = json.loads(Path(args.against).read_text()) if args.against else {}
    told = {}
    os.makedirs(run.OUT, exist_ok=True)
    for size in args.size:
        print(f"\n{size}, card: {args.card}, for each second" + (" (before > now)" if before else ""))
        wide = 2 if before else 1
        print(f"{'':22}" + "".join(f"{k:>{w * wide + wide - 1}}" for k, w, _ in KINDS))
        for name in args.scene or every:
            # (Each has a qoo of its own: what one leaves behind is no part of the next.)
            stage = Stage(size, args.card, args.seconds)
            try:
                time.sleep(1.2)
                got = every[name](stage)
                stage.s.alive()
            finally:
                stage.s.close()
            told[f"{size} {name}"] = got
            was = before.get(f"{size} {name}")
            print(f"{name:22}" + "".join(
                (f"{was.get(k, 0):>{w}.{p}f}>{got[k]:<{w}.{p}f}" if was else f"{got[k]:>{w * wide + wide - 1}.{p}f}")
                for k, w, p in KINDS), flush=True)
    if args.save:
        Path(args.save).write_text(json.dumps(told, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
