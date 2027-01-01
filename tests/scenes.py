#!/usr/bin/env python3
"""The same scenes as pictures, to see whether a change draws them as they were.

    python3 -B tests/scenes.py OUT [--size WxH@SCALE ...] [--against DIR] [--within N] [SCENE ...]

in the dev image. Each scene is put on the screen and its picture saved as OUT/SIZE-SCENE.png.
With --against (what an earlier run left, of another version or with another renderer) it says for
each how many points differ, and by how much at most; and it ends with 1 if any does by more than
N of 255 (0 if not said: the very same). OUT then also has NAME-differs.png, white where it does.

QOO_BIN is the qoo to look at, and WLR_RENDERER what it draws with (what really did is said at the
end: without a graphics card that works it is the processor). Nothing moves, and the clock of
the bar is painted over: a scene is the same each time.
"""
import argparse
import base64
import io
import os
from pathlib import Path
import sys
import time

import run
from support import Session, Typist, settled, wait_for


def scenes(s, w, h):
    here = lambda: next(iter(s.outputs()))
    at = lambda x, y: s.cmd("move", 1, int(x), int(y))

    def windows(n=3):
        for i in range(n):
            text = f"printf '\\033[4{i % 7 + 1}m  %s  \\033[0m\\n' one two three; ls /usr/share | head -20; exec cat"
            win = s.spawn_window(1, f"foot -o cursor.blink=no -T window-{i} -w {w // 3}x{h // 3} -e sh -c \"{text}\"")["id"]
            s.cmd("place", win, 40 + i % 4 * w // 5, 70 + (i // 4 * h // 4) + i % 4 * 30, w // 3, h // 3)
        s.cmd("focus", 1, win)
        at(w // 2, h - 90)
        return win

    def empty():
        at(w // 2, h // 2)

    def some():
        windows()

    def many():
        windows(12)

    def held():
        win = windows()
        c = s.windows()[win]["content"]
        at(c["x"] + 90, c["y"] - 12)
        s.cmd("button", 1, "left", "down")
        at(c["x"] + 130, c["y"] + 40)

    def buttons():
        win = windows()
        c = s.windows()[win]["content"]
        at(c["x"] + c["width"] - 12, c["y"] - 12)

    def people():
        windows()
        for name, x in (("Bea", .3), ("Mo", .6)):
            s.cmd("move", s.new_cursor(name), int(w * x), h // 2)

    def overview():
        windows(5)
        s.cmd("overview", 1, "on")

    def infinite(zoom):
        windows(7)
        s.cmd("desktop-infinite", here(), 1, "on")
        s.cmd("view", 1, "pan", 60, 40)
        s.cmd("view", 1, "zoom", zoom)

    def infinite_whole():
        infinite(1)

    def infinite_small():
        infinite(.6)

    def infinite_large():
        infinite(1.4)

    def switcher():
        windows(5)
        me = Typist(s, 60, 500)
        me.down("alt")
        me.tap("tab")
        time.sleep(.4)
        me.tap("tab")
        s.kept = me

    def apps():
        s.cmd("launcher", 1, "open")
        s.cmd("key", 1, "Down")

    def found():
        s.cmd("launcher", 1, "open")
        s.type(1, "se")

    def sheet(*words):
        windows(2)
        s.cmd("sheet", 1, *words)

    def menu():
        windows(2)
        at(w // 2, h // 2)
        s.cmd("click", 1, w - 60, h - 160, "right")

    def notices():
        windows(2)
        for i in range(3):
            s.cmd("notify", 1, text=f"Build {i}\nReady in a moment")

    pages = ("general", "appearance", "windows", "desktops", "agents", "screens", "qooers", "mouse")
    made = {f.__name__: f for f in (empty, some, many, held, buttons, people, overview, infinite_whole, infinite_small,
                                    infinite_large, switcher, apps, found, menu, notices)}
    made.update({f"settings_{p}": (lambda p=p: sheet("settings", p)) for p in pages})
    made.update({f"sheet_{p}": (lambda p=p: sheet(p)) for p in ("sound", "notifications", "mine", "qooers")})
    return made


def quiet(s, scale):
    """The picture, once nothing changes any more."""
    from PIL import Image, ImageDraw
    settled(s)
    was = None
    for _ in range(40):
        now = s.cmd("shot", "screen", next(iter(s.outputs())))["png"]
        if now == was:
            break
        was = now
        time.sleep(.15)
    image = Image.open(io.BytesIO(base64.b64decode(now))).convert("RGB")
    for item in s.cmd("panel")["items"]:
        if item["kind"] == "clock":
            x, y = (int(item[k] * scale) - 2 for k in ("x", "y"))
            ImageDraw.Draw(image).rectangle((x, y, x + int(item["width"] * scale) + 4,
                                             y + int(item["height"] * scale) + 4), fill="black")
    return image


def compare(new, old, out, within):
    from PIL import Image, ImageChops
    a, b = Image.open(new).convert("RGB"), Image.open(old).convert("RGB")
    if a.size != b.size:
        return f"is {a.size}, and was {b.size}", True
    most = ImageChops.difference(a, b)
    bands = most.split()
    most = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
    worst = most.getextrema()[1]
    if not worst:
        return "the same", False
    over = most.point(lambda v: 255 if v > within else 0)
    points = over.histogram()[255]
    if worst > within:
        over.save(out)
    return f"{sum(most.histogram()[1:])} points differ, by {worst} at most, {points} by more than {within}: {over.getbbox()}", \
        worst > within


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    parser.add_argument("--size", nargs="+", default=["1280x800", "1920x1200@1.5", "2560x1600@2"])
    parser.add_argument("--against")
    parser.add_argument("--within", type=int, default=0)
    parser.add_argument("scene", nargs="*")
    args = parser.parse_args()
    os.makedirs(run.OUT, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    wrong, drew = [], set()
    names = list(scenes(None, 1, 1))
    if not set(args.scene) <= set(names):
        parser.error("one of " + " ".join(names))
    for size in args.size:
        points, scale = size.split("@") if "@" in size else (size, "1")
        for name in args.scene or names:
            s = Session("scenes", env={"QOO_HEADLESS_SIZE": points, "QOO_ANIMATIONS": "off",
                                         "WLR_RENDERER": os.environ.get("WLR_RENDERER", "pixman")}, config="fullscreen = window\n")
            try:
                out = next(iter(s.outputs()))
                s.cmd("output", out, "scale", scale)
                box = s.outputs()[out]
                scenes(s, box["width"], box["height"])[name]()
                picture = Path(args.out, f"{size}-{name}.png")
                quiet(s, float(scale)).save(picture)
                drew.add(s.cmd("stats")["drawn_by"])
                s.alive()
            finally:
                s.close()
            if args.against:
                said, bad = compare(picture, Path(args.against, picture.name),
                                    Path(args.out, picture.stem + "-differs.png"), args.within)
                wrong += [picture.stem] if bad else []
                print(f"{'DIFFERS' if bad else 'ok     '} {picture.stem}: {said}", flush=True)
            else:
                print(picture.stem, flush=True)
    print("drawn by the", " and the ".join(drew))
    print(f"{len(wrong)} differ: {' '.join(wrong)}" if wrong else "all as they were" if args.against else "saved")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
