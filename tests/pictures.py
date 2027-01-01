#!/usr/bin/env python3
"""Make the README pictures in the dev container after ./dev build.

    python3 tests/pictures.py docs
    python3 tests/pictures.py tests/out/proofs desktop menus

Each name is a file stem. Use a new session per picture, including two
virtual screens for 'screens'. The clock shows the time of the run.
"""
import argparse
from pathlib import Path
import shlex
import time

from PIL import Image, ImageDraw

import run
from support import (
    Session, look, panel_item, person, right_click, screen_name, settled, sheet,
    shot_image, wait_for,
)


def terminal(s, cursor, title, lines, x, y, w, h):
    # No shell prompt or output from the build machine in a picture.
    command = f"printf '%s' {shlex.quote(lines)}; exec cat"
    win = s.spawn_window(cursor, "foot -o cursor.blink=no -o pad=16x14 -f monospace:size=13 "
                         f"-w {w}x{h - 32} -T {shlex.quote(title)} -e sh -c {shlex.quote(command)}")["id"]
    s.cmd("place", win, x, y)
    return win


def desktop(s):
    robin = s.cmd("share", "new", "apart=off", "Robin")["share"]["cursor"]
    terminal(s, 1, "Notes", "A desktop for two\n\n"
             "I can keep writing here while Robin works\nin the other window.\n\n"
             "Next up\n  • Check the first page\n  • Choose a cover\n", 32, 78, 688, 528)
    terminal(s, robin, "Proofs", "$ make proofs\n\n"
             "  ✓  Front cover\n  ✓  Contents\n  ✓  Chapter one\n  ✓  Chapter two\n\n"
             "Four pages ready.\n\n$ ", 742, 215, 669, 555)
    s.cmd("move", robin, 1080, 523)
    s.cmd("move", 1, 285, 705)
    s.cmd("launcher", 1, "open")
    s.type(1, "te")
    menu = sheet(s)
    s.cmd("move", 1, menu["x"] + 310, menu["first_row_y"] + 105)


def menus(s):
    robin = s.new_cursor("Robin")
    s.cmd("desktop-name", screen_name(s), 2, text="Sketches")
    terminal(s, 1, "Notes", "Front cover\n\n  Try a warmer blue.", 14, 49, 785, 817)
    win = terminal(s, robin, "Proofs", "$ make covers\n\n  3 covers ready.\n", 800, 172, 777, 705)
    right_click(s, 1, *panel_item(s, "desktop", 2))
    right_click(s, robin, s.windows()[win]["x"] + 164, s.windows()[win]["content"]["y"] - 12)
    for cursor in (1, robin):
        menu = sheet(s, cursor)
        s.cmd("move", cursor, menu["x"] + 150, menu["y"] + 116)


def appearance(s):
    s.cmd("sheet", 1, "settings", "appearance")
    s.cmd("move", 1, 730, 353)


def screens(s):
    left, right = sorted(s.outputs(), key=lambda name: s.outputs()[name]["x"])
    robin = s.new_cursor("Robin")
    s.cmd("move", 1, 436, 392)
    s.cmd("move", robin, 1830, 351)
    s.cmd("desktop", robin, 3)
    terminal(s, 1, "Outline", "A guide to the garden\n\n  1   The first shoots\n  2   In bloom\n"
             "  3   Collecting seeds\n", 176, 134, 713, 385)
    terminal(s, robin, "Index", "Plants\n\n  Clover .......... 12\n"
             "  Lavender ........ 18\n  Marigolds ....... 24\n  Sage ............ 30\n", 1574, 202, 663, 403)
    assert s.outputs()[left]["desktop"] == 1 and s.outputs()[right]["desktop"] == 3
    return pair(picture(s, left), picture(s, right))


def pair(left, right, gap=0):
    image = Image.new("RGB", (left.width + right.width + gap, left.height), "white")
    image.paste(left)
    image.paste(right, (left.width + gap, 0))
    return image


def work(s):
    # In the dev image these are native Wayland apps. Give each one a
    # little work from the same imaginary book.
    home = Path(s.dir)
    (home / "Garden.txt").write_text("A guide to the garden\n\n"
                                    "Part one   ·   The first shoots\n\n"
                                    "Plant the peas in two rows.\nLeave a path between them.\n")
    cover = Image.new("RGB", (620, 422), "#e3f0dc")
    pen = ImageDraw.Draw(cover)
    for x, y, color in ((152, 180, "#ed9667"), (310, 102, "#9083bf"), (468, 201, "#f0b547")):
        pen.line((x, y, x, cover.height), "#407650", 10)
        pen.ellipse((x, y + 88, x + 63, y + 117), "#639568")
        for dx, dy in ((-32, 0), (32, 0), (0, -32), (0, 32)):
            pen.ellipse((x + dx - 31, y + dy - 31, x + dx + 31, y + dy + 31), color)
        pen.ellipse((x - 19, y - 19, x + 19, y + 19), "#624039")
    cover.save(home / "Flowers.png")
    before = set(s.windows())
    for app, x, y in (("mousepad ~/Garden.txt", 69, 104), ("ristretto ~/Flowers.png", 767, 222),
                      ("galculator", 1110, 93)):
        win = s.spawn_window(1, app)["id"]
        s.cmd("place", win, x, y)
        if app.startswith("ristretto"):
            # The dev image has no thumbnail service. Dismiss the notice
            # before another program can take its place.
            dialog = wait_for(lambda: next((i for i, w in s.windows().items()
                                             if w.get("parent") == win), None), "thumbnail notice")
            s.cmd("close", dialog)
            wait_for(lambda: dialog not in s.windows(), "notice to close")
    terminal(s, 1, "Proofs", "$ make index\n\n" + "\n".join(
        f"  {name:<16} {page:>2}" for page, name in enumerate(
            ("Clover", "Lavender", "Marigolds", "Sage"), 12)) + "\n\nIndex ready.\n", 359, 358, 603, 446)
    settled(s)
    assert len(set(s.windows()) - before) == 4


def overview(s):
    for desk, title in ((2, "Sketches"), (3, "Index")):
        s.cmd("desktop-name", screen_name(s), desk, text=title)
        s.cmd("desktop", 1, desk)
        terminal(s, 1, title, title + "\n\nA guide to the garden\n", 165, 112, 780, 614)
    s.cmd("desktop", 1, 1)
    work(s)
    s.cmd("overview", 1, "on")
    s.cmd("move", 1, 1020, 574)


def infinite(s):
    work(s)
    s.cmd("desktop-infinite", screen_name(s), 1, "on")
    robin = s.new_cursor("Robin")
    terminal(s, robin, "Checklist", "To do\n\n  ✓  First draft\n  ✓  Index\n"
             "  •  Check the plant names\n  •  Choose the cover\n", 442, 225, 823, 556)
    terminal(s, 1, "Print", "$ make book\n\n  Garden.pdf    36 pages\n", 748, 257, 756, 557)
    s.cmd("move", 1, 800, 450)
    look(s, 1, "zoom", .5)
    spots = ((80, 112), (595, 89), (1190, 141), (135, 503), (632, 483), (1120, 462))
    for win, (x, y) in zip(sorted(s.windows()), spots, strict=True):
        s.cmd("place", win, x, y)
    s.cmd("move", robin, 863, 656)
    s.cmd("move", 1, 326, 308)


def people(s):
    out = screen_name(s)
    s.cmd("desktop-name", out, 1, "Main")
    s.cmd("desktop-name", out, 2, "Workshop")
    s.cmd("person", "new", text="Kim")
    cursor = s.new_cursor("Robin")
    robin = person(s, cursor)
    notes = terminal(s, cursor, "Notes", "$ cat notes.txt\nReview the first draft", 100, 120, 660, 540)
    build = terminal(s, 1, "Build", "$ make test", 820, 120, 660, 540)
    s.cmd("tile", notes, "left")
    s.cmd("tile", build, "right")
    s.cmd("person", robin, "admin", "off")
    s.cmd("person", robin, "level", "see+open")
    s.cmd("person", robin, "desktop", out, 2, "use")
    s.cmd("person", robin, "desktop", out, 4, "nothing")
    s.cmd("person", robin, "window", build, "box")
    s.cmd("move", cursor, 112, 350)
    s.cmd("move", 1, 1390, 630)
    s.cmd("sheet", 1, "qooers", robin)


def agent_desktop(s):
    out = screen_name(s)
    s.cmd("desktop-name", out, 1, "Mail")
    s.cmd("desktop-name", out, 2, "Agent")
    s.cmd("desktop", 1, 2)
    agent = s.cmd("share", "new", "apart=off", "Helper")["share"]["cursor"]
    for desktop in (1, 3, 4):
        s.cmd("desktop-open", out, desktop, agent, "off")
    return agent


def qooers(s):
    agent = agent_desktop(s)
    terminal(s, agent, "Build", "$ make test", 198, 186, 702, 526)
    s.cmd("move", agent, 640, 470)
    s.cmd("move", 1, *panel_item(s, "cursor", agent))
    wait_for(lambda: any(t["id"] == 1 and t["showing"] for t in s.cmd("tips")["cursors"]),
             "the agent's tooltip")


def background(s):
    agent = agent_desktop(s)
    terminal(s, agent, "Build", "$ make test", 125, 72, 608, 344)
    s.cmd("move", agent, 450, 225)
    s.cmd("desktop", 1, 1)
    terminal(s, 1, "Letters", "$ cat draft.txt\nHi Kim,\n\nThe first draft is ready.", 64, 60, 608, 344)
    s.cmd("move", 1, 250, 250)
    picture(s)  # Wait for both terminals to paint before reading the two views.
    return pair(shot_image(s.cmd("shot", "cursor", 1)), shot_image(s.cmd("shot", "cursor", agent)), 24)


def pieces(s):
    config = Path(s.dir, "waybar.json")
    style = Path(s.dir, "waybar.css")
    config.write_text("""{
        "layer": "top", "position": "bottom", "height": 32,
        "modules-left": ["custom/label"], "modules-center": ["wlr/taskbar"],
        "modules-right": ["clock"],
        "custom/label": {"format": "Waybar"},
        "wlr/taskbar": {"format": "{title}", "on-click": "activate"}
    }""")
    style.write_text("""
        * { font-family: sans-serif; font-size: 13px; }
        window#waybar { background: #141823; color: #ebeff7; }
        #custom-label, #clock { padding: 0 14px; }
        #taskbar button { background: #2b3140; color: #ebeff7; min-width: 128px; padding: 0; }
    """)
    s.cmd("spawn", 1, text=f"waybar -c {config} -s {style}")
    wait_for(lambda: any(l["namespace"] == "waybar" and l["mapped"] for l in s.layers()), "Waybar")

    robin = s.new_cursor("Robin")
    tea = "notify-send -t 0 -a Kitchen 'Tea is ready' 'Meet by the kettle.'"
    mode = s.outputs()[screen_name(s)]["mode"]
    lines = f"""$ {tea}

$ qooctl outputs | jq '.outputs[0].mode'
{{
  "width": {mode["width"]},
  "height": {mode["height"]},
  "refresh": {mode["refresh"]:g}
}}
$ """
    terminal(s, 1, "Terminal", lines, 66, 107, 690, 450)
    display = s.spawn_window(robin, "wdisplays")
    s.cmd("place", display["id"], 1360 - display["width"], 758 - display["height"])
    s.cmd("move", 1, 508, 362)
    s.cmd("move", robin, 1110, 520)
    s.cmd("spawn", 1, text=tea)
    wait_for(lambda: any(n["cursor"] == 1 for n in s.notifications()), "Alex's notification")
    s.cmd("spawn", robin, text="notify-send -t 0 -a Builder 'Build finished' 'All 21 tests passed.'")
    wait_for(lambda: any(n["cursor"] == robin for n in s.notifications()), "Robin's notification")


def pointers(s):
    shapes = (
        "default pointer text grab grabbing move "
        "ew-resize ns-resize nwse-resize nesw-resize col-resize row-resize "
        "crosshair cell wait progress not-allowed help "
        "context-menu copy alias zoom-in zoom-out vertical-text"
    ).split()
    s.cmd("cursor-name", 1, "default")
    for i, shape in enumerate(shapes):
        label = shape.removesuffix("-resize").removeprefix("context-").removesuffix("-text")
        cursor = s.new_cursor(label) if i else 1
        s.cmd("move", cursor, 32 + 120 * (i % 6), 30 + 85 * (i // 6))
        s.cmd("shape", cursor, shape)


def picture(s, output=None):
    settled(s)
    name = output or screen_name(s)
    previous = None
    for _ in range(24):
        time.sleep(.12)
        shot = s.cmd("shot", "screen", name)
        if shot["png"] == previous:
            return shot_image(shot)
        previous = shot["png"]
    raise AssertionError("the picture did not settle")


def main():
    scenes = {f.__name__: f for f in (desktop, appearance, overview, infinite, screens, menus,
                                      people, qooers, background, pieces, pointers)}
    sizes = dict(desktop="1440x810", background="800x450", pieces="1440x810",
                 pointers="1440x680", screens="1200x700")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("names", nargs="*", help=", ".join(scenes))
    args = parser.parse_args()
    if not set(args.names) <= scenes.keys():
        parser.error("choose from " + ", ".join(scenes))
    args.out.mkdir(parents=True, exist_ok=True)
    Path(run.OUT).mkdir(parents=True, exist_ok=True)
    for name in args.names or scenes:
        env = {"QOO_HEADLESS_SIZE": sizes.get(name, "1600x900"), "QOO_ANIMATIONS": "on" if name == "appearance" else "off",
               "QOO_BACKDROP": {"appearance": "ember", "background": "ocean",
                                "qooers": "ocean"}.get(name, "dusk"),
               "WLR_HEADLESS_OUTPUTS": "2" if name == "screens" else "1",
               "GDK_BACKEND": "wayland", "GSETTINGS_BACKEND": "memory"}
        config = "fullscreen = window\n"
        if name == "pointers":
            config += "panel = off\noutput * scale 2\ncursor_size = 24\n"
        s = Session("pictures-" + name, env=env, dbus=True, config=config)
        try:
            s.cmd("cursor-name", 1, text="Alex")
            frame = scenes[name](s) or picture(s)
            s.alive()
        finally:
            s.close()
        out = args.out / (name + ".png")
        if name == "people":
            frame = frame.quantize(112)
        frame.save(out, optimize=True)
        print(out, out.stat().st_size, flush=True)


if __name__ == "__main__":
    main()
