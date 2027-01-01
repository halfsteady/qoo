#!/usr/bin/env python3
"""Rehearse an upgrade and its undo on made-up data in one disposable home.

In the offline dev image, python3 -B tests/version-change.py OLD NEW
Both folders contain dist and dist-widgets. Reports go in tests/out/version-*.
Use --wait-for-mouse to let the question expire before the second restart.
The two bundles must be able to run the same apps. Only NEW needs the bell,
Running, window sizes and keyboard and mouse settings.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import tempfile

from PIL import Image

import version_minimal
from support import (ROOT, Session, Reopening, click_row, panel_item, desktop_names, homes, infinite,
                     may, settled, sheet, shot_image, titled, wait_for)

OUT = Path(ROOT, "tests/out")
SCREEN = "HEADLESS-1"
LEVELS = ("nothing", "box", "see", "own", "use", "all")
KINDS = ("note", "note", "clock", "agents")
NOTES = ("Blue sky\nLine two", "Zürich ☀")
APPS = ("ledger", "journal", "privatepad")


@contextlib.contextmanager
def boot(folder, home, phase):
    dist = folder / "dist"
    widgets = folder / "dist-widgets"
    # Match scripts/hw.sh --headless. Keep a private session bus and runtime
    # per boot. Only the synthetic home (including XDG state) outlasts it.
    env = dict(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_DATA_HOME=str(home / ".local/share"), XDG_STATE_HOME=str(home / ".local/state"),
               XDG_DATA_DIRS=str(dist / "share"), XDG_CONFIG_DIRS=str(home / "empty"),
               LIBINPUT_QUIRKS_DIR=str(dist / "share/libinput"), FONTCONFIG_FILE=str(dist / "etc/fonts/fonts.conf"),
               PATH=f"{dist}/bin:{widgets}/bin:{home}/bin", QOO_FOOT=f"foot -c {dist}/etc/foot.ini",
               QOO_CAN_RESTART="1", QOO_AUTOSTART_APPS="off", QOO_WIDGETS_LID="off",
               QOO_TEST_LOCAL_INPUT="1", PULSE_SERVER=f"unix:{home}/absent", SHELL="/bin/sh",
               QOO_MOD=None, QOO_AGENT_WINDOWS=None)
    for binary in (dist / "bin/qoo", widgets / "bin/qoo-widget"):
        print(phase, binary.name, hashlib.sha256(binary.read_bytes()).hexdigest(), flush=True)
    os.environ["QOO_BIN"] = str(dist / "bin/qoo")
    with contextlib.closing(Session("version-" + phase, env=env, dbus=True)) as s:
        yield s
        s.alive()
        # The old bundle may predate the distinction between asking and quitting at once.
        if s.q.cmd("quit", "status")["ok"]:
            s.cmd("quit", "restart", "now")
        else:
            s.cmd("quit", "restart")
        assert s.proc.wait(timeout=10) == 85
        wait_for(lambda: not (Path(s.runtime) / "qoo-widgets/wayland-0.sock").exists(), "widgets to exit")


def widgets(s, *args):
    return json.loads(s.run("qoo-widgets", *args))


def people(s):
    return {p["name"]: p for p in s.cmd("people")["people"] if p.get("account")}


def seed(s, home):
    s.cmd("move", 1, 500, 400)
    s.cmd("person", "signed", "owner", "ts:1", "owner@example.invalid", "Owner")
    for n, level in enumerate(LEVELS):
        if n % 2:
            p = s.cmd("person", "named", text=level.title())["person"]
        else:
            p = s.cmd("person", "signed", f"ts:{n+2}", f"{level}@example.invalid", level.title())["person"]
            s.cmd("person", p["id"], "enter", "on")
        s.cmd("person", p["id"], "level", "see+open" if level == "own" else level)
        s.cmd("person", p["id"], "desktop", SCREEN, 2, ("all", "use", "see", "box", "nothing", "see")[n])
    s.cmd("desktop-name", SCREEN, 1, text="Commons")
    s.cmd("desktop-name", SCREEN, 2, text="Maps")
    s.cmd("desktop-infinite", SCREEN, 2, "on")
    wallpaper = home / "sky.png"
    Image.new("RGB", (1600, 900), (30, 80, 120)).save(wallpaper)
    s.cmd("set", "wallpaper", text=str(wallpaper))
    s.cmd("set", "clock", "12")
    s.cmd("set", "mod", "alt")
    ids = [widgets(s, "add", k)["id"] for k in KINDS]
    for i, note in zip(ids, NOTES):
        widgets(s, "put", i, "text", json.dumps(note))
    print("Widgets", ids)
    w = Reopening.launch(s, "ledger")
    s.cmd("tile", w, "left")
    w = Reopening.launch(s, "journal")
    s.cmd("pin", w, "desktops", "on")
    s.cmd("notify", 1, text="Delivery\nNotebook received")
    assert any(n["summary"] == "Delivery" for n in s.notifications())
    return ids


def connect(s, first):
    people_now = people(s)
    visitors = {}
    for level in (*LEVELS, "owner"):
        who = people_now[level.title()]["id"]
        a = s.cmd("audience", "new", f"person={who}", "screen=390x844")["audience"]
        visitors[level] = a
        if first:
            s.cmd("desktop-name", f"home:{who}", 1, text=level.title() + " study")
        assert homes(s)[who]["name"] == level.title() + " study", homes(s)
    return visitors


def share(s, visitors):
    a = visitors["all"]
    w = Reopening.launch(s, "privatepad", a["cursor"])
    s.cmd("person", "everyone", "shared", w, "nothing")
    s.cmd("person", visitors["see"]["person"], "shared", w, "see")
    s.cmd("person", visitors["see"]["person"], "desktop", f"home:{a['person']}", 1, "see")


def restore(s, cursor, count):
    s.cmd("move", cursor, 120, 120)
    card = Reopening.card(s, cursor)
    print("First use", cursor, card)
    assert card and sum(map(len, card[0].values())) == count, card
    if cursor == 1:
        s.screenshot("welcome")
    s.cmd("launcher", cursor, "close")
    s.cmd("move", cursor, 220, 220)
    assert not Reopening.card(s, cursor)
    Reopening.offer(s, count, cursor)
    Reopening.back(s, cursor)


def check(s, home, ids, visitors):
    def on_desktop():
        return {w["app_id"] for w in s.windows().values()
                if w.get("widget") and w["desktop"] == 1 and w["output"] == SCREEN}
    wait_for(lambda: on_desktop() == {"qoo.widget." + i for i in ids}, "four widget windows", timeout=15)
    rows = widgets(s, "list")["widgets"]
    assert {r["id"]: r["from"] for r in rows} == dict(zip(ids, KINDS)), rows
    assert all(not r["state"] for r in rows)
    for i, note in zip(ids, NOTES):
        assert widgets(s, "read", i)["store"]["text"] == note
    assert desktop_names(s)[:2] == ["Commons", "Maps"] and infinite(s, 2) is not None
    settings = s.cmd("settings")["settings"]
    assert settings["wallpaper"] == str(home / "sky.png") and settings["mod"] == "alt" and settings["clock"] == "12"
    assert titled(s, "LEDGER_MARKER")["tile"] == "left"
    assert titled(s, "JOURNAL_MARKER")["every_desktop"]
    private = titled(s, "PRIVATEPAD_MARKER")
    assert private["home"] == private["opened_by"] == visitors["all"]["person"]
    assert private["shared"] == {"everyone": "nothing", "people": {str(visitors["see"]["person"]): "see"}}
    result = {}
    for name, p in people(s).items():
        result[name] = {k: p[k] for k in ("account", "login", "admin", "owner", "entry", "opens", "can", "level")}
    for level, a in visitors.items():
        if level != "owner":
            assert set(result[level.title()]["can"]) == may(level), result
        else:
            assert result["Owner"]["owner"] and result["Owner"]["admin"]
        maps = s.q.cmd("desktop", a["cursor"], 2)
        assert maps["ok"] or maps.get("code") == "denied", maps
        assert maps["ok"] == (level != "use"), maps
        result[level + "-maps"] = maps["ok"]
        s.cmd("desktop", a["cursor"], "home")
        entered = s.q.cmd("desktop", a["cursor"], 1)
        assert entered["ok"] or entered.get("code") == "denied", entered
        assert entered["ok"] == (level != "nothing"), entered
        result[level + "-access"] = entered["ok"]
        settled(s)
        view = s.cmd("audience", a["id"], "see")
        result[level] = sorted(w.get("title", "box") for w in view["windows"] if not w.get("widget"))
        phone = shot_image(s.cmd("shot", "audience", a["id"]))
        assert phone.size == (390, 844)
        phone.save(OUT / f"{s.name}-{level}.png")
        if entered["ok"]:
            s.cmd("desktop", a["cursor"], "home")
    assert not result["nothing"] and result["box"] and set(result["box"]) == {"box"}, result
    for level in LEVELS[2:]:
        assert {"LEDGER_MARKER", "JOURNAL_MARKER"} <= set(result[level]), result
    assert not s.q.cmd("desktop", visitors["use"]["cursor"], "home", private["home"])["ok"]
    v = visitors["see"]
    s.cmd("desktop", v["cursor"], "home", private["home"])
    assert any(w.get("title") == "PRIVATEPAD_MARKER" for w in s.cmd("audience", v["id"], "see")["windows"])
    shot_image(s.cmd("shot", "audience", v["id"])).save(OUT / f"{s.name}-invited.png")
    s.cmd("desktop", v["cursor"], "home")
    image = shot_image(s.cmd("shot", "screen", SCREEN))
    image.save(OUT / f"{s.name}-desktop.png")
    assert image.getpixel((1590, 890)) == (30, 80, 120), image.getpixel((1590, 890))
    print("Checked", len(visitors), "personal screens and the shared desktop")
    (OUT / f"{s.name}-rights.json").write_text(json.dumps(result, indent=2))
    return result


def newer(s, visitors, wait):
    s.cmd("person", visitors["all"]["person"], "layouts", "de,gr")
    s.cmd("set", "keyboard_layout", "us,de")
    assert not next(i for i in s.cmd("panel")["items"] if i["kind"] == "bell")["quiet"]
    w = s.spawn_window(1, "foot -a exercise -T Exercise sleep 60")["id"]
    s.cmd("tile", w, "maximized")
    settled(s)
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "exercise to close")
    errors = version_minimal.check(s, wait)
    s.cmd("click", 1, *panel_item(s, "bell"))
    click_row(s, "quiet", 1)
    assert next(r for r in sheet(s)["rows"] if r["id"] == "quiet")["on"]
    s.cmd("launcher", 1, "close")
    return errors


def run(old, new, home, wait):
    for bundle in (old, new):
        for relative in ("dist/bin/qoo", "dist/bin/foot", "dist-widgets/bin/qoo-widget", "dist-widgets/bin/qoo-widgets"):
            if not os.access(bundle / relative, os.X_OK):
                raise SystemExit(f"Missing program {bundle / relative}")
    # No other terminal, xdg-open, systemd user session or desktop services.
    (home / "bin").mkdir()
    for prog in ("python3", "sh", "sleep", "dbus-daemon", "dirname", "cat", "mkdir", "env", "date"):
        (home / "bin" / prog).symlink_to("/usr/bin/" + prog)
    apps = home / ".local/share/applications"
    apps.mkdir(parents=True)
    for app in APPS:
        (apps / f"{app}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={app}\nExec=foot -a {app} -T {app.upper()}_MARKER sleep 300\n")
    for phase, folder in (("old", old), ("new", new), ("undo", old)):
        first = phase == "old"
        with boot(folder, home, phase) as s:
            if first:
                ids = seed(s, home)
            else:
                assert not any(n["summary"] == "Delivery" for n in s.notifications())
                restore(s, 1, 2)
            visitors = connect(s, first)
            if first:
                share(s, visitors)
            else:
                restore(s, visitors["all"]["cursor"], 1)
            current = check(s, home, ids, visitors)
            if first:
                expected = current
            else:
                assert current == expected, (current, expected)
            if phase == "new":
                errors = newer(s, visitors, wait)
            if phase == "undo":
                # Make the old writer save again, even if no desktop changed.
                s.cmd("set", "clock", "24")
                s.cmd("set", "clock", "12")
        saved = home / ".config/qoo"
        lines = set((saved / "settings").read_text().splitlines())
        if first:
            original = lines
        else:
            assert original <= lines, original - lines
            size_file = saved / "settings.sizes"
            sizes = size_file.read_text() if size_file.exists() else ""
            if phase == "new":
                assert "exercise|" in sizes and any(line.startswith("mouse.") for line in lines)
                assert {"keyboard_layout = us,de", "person_layouts = n:All=de,gr"} <= lines
                written = lines
            else:
                print("New settings removed by the old writer", sorted(written - lines))
                print("Window sizes file after undo", sizes.strip())
        for path in saved.glob("settings*"):
            (OUT / f"version-{phase}-{path.name}").write_bytes(path.read_bytes())

    assert not errors, errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--wait-for-mouse", action="store_true", help="wait two minutes for the mouse question")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="change-") as tmp:
        os.environ.clear()
        os.environ.update(PATH="/usr/bin:/bin", LANG="C.UTF-8", HOME=tmp)
        run(args.old.resolve(), args.new.resolve(), Path(tmp), args.wait_for_mouse)
    print("PASS old → new → old")
