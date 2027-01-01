"""Audiences and guests at a shared desktop."""
import json
import os
import re
import struct
import subprocess
import time

from support import (
    qooctl, wait_for, Vnc, read, expect_file, panel_item, sheet, sheet_row, person, press, pick, reset,
    click_row, right_click, shot_image, put, seen_by, steady, Guest, Wire, Told, titled,
    own_bar,
)


def test_an_audience_sees_what_it_is_shown(s):
    """A picture of a desktop for somebody else: windows are hidden from them,
    boxes, or shown. What is hidden leaves no trace: the picture and what is
    said about it are the same, byte for byte, as when it is not there."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e sh -c 'echo shared; cat'")["id"]
    put(s, a, 100, 100)
    s.cmd("move", 1, 700, 800)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    told, blank = steady(s, bea)
    assert told["windows"] == [] and told["there"] is True
    s.cmd("audience", bea, "window", a, "shown")
    told, alone = steady(s, bea)
    assert [w["title"] for w in told["windows"]] == ["list"] and alone != blank
    assert (told["windows"][0]["x"], told["windows"][0]["y"], told["windows"][0]["id"]) == (100, 100, 1)

    # A window nobody spoke of: over the shared one, far off, and always drawing.
    b = s.spawn_window(1, "foot -T secret -W 40x10 -e sh -c 'while :; do date +%N; sleep 0.02; done'")["id"]
    put(s, b, 150, 130)
    c = s.spawn_window(1, "foot -T far -W 40x10 -e cat")["id"]
    put(s, c, 1000, 500)
    s.click_window(1, a, 5, 5)  # (whose keys go where is seen on the windows)
    s.cmd("move", 1, 700, 800)
    assert steady(s, bea) == (told, alone)
    s.cmd("audience", bea, "view", "fit")
    fitted = steady(s, bea)
    assert "secret" not in json.dumps(fitted[0]) and len(fitted[0]["windows"]) == 1
    s.cmd("close", c)
    s.cmd("close", b)
    wait_for(lambda: list(s.windows()) == [a], "them to close")
    s.cmd("audience", bea, "view", "home")
    assert steady(s, bea) == (told, alone)
    s.cmd("audience", bea, "view", "fit")
    assert steady(s, bea) == fitted
    s.cmd("audience", bea, "view", "home")

    # The next one it is shown has the number after the last it knew: no gap.
    d = s.spawn_window(1, "foot -T second -W 40x10 -e cat")["id"]
    put(s, d, 800, 400)
    s.cmd("audience", bea, "window", d, "shown")
    told = seen_by(s, bea)[0]
    assert [(w["id"], w["title"]) for w in told["windows"]] == [(2, "second"), (1, "list")]

    # A box says where, and nothing about what: two windows of one size, one
    # after the other, are the same to look at.
    s.cmd("audience", bea, "window", d, "box")
    s.click_window(1, a, 5, 5)
    s.cmd("move", 1, 700, 800)
    told, box = steady(s, bea)
    front = [w for w in told["windows"] if "box" in w]
    assert [sorted(w) for w in front] == [["box", "height", "width", "x", "y"]], told
    picture = shot_image({"ok": True, "png": box})
    assert picture.getpixel((820, 410)) == picture.getpixel((900, 480)) == (51, 56, 69), told
    s.cmd("close", d)
    wait_for(lambda: list(s.windows()) == [a], "it to close")
    e = s.spawn_window(1, "foot -T other -W 40x10 -e sh -c 'echo something else; cat'")["id"]
    put(s, e, 800, 400)
    s.cmd("audience", bea, "window", e, "box")
    s.click_window(1, a, 5, 5)
    s.cmd("move", 1, 700, 800)
    assert steady(s, bea) == (told, box)

    # Taken away, it is not in the very next picture.
    s.cmd("audience", bea, "window", a, "hidden")
    s.cmd("audience", bea, "window", e, "hidden")
    assert seen_by(s, bea)[1] == blank

    # New windows can be boxes from the start, or shown; and the screen being
    # locked is the end of all of it for as long.
    s.cmd("audience", bea, "window", "others", "box")
    f = s.spawn_window(1, "foot -T new -e cat")["id"]
    assert [w for w in seen_by(s, bea)[0]["windows"] if "title" in w or "id" in w] == []
    assert len(seen_by(s, bea)[0]["windows"]) == 1
    s.cmd("audience", bea, "window", f, "shown")
    s.cmd("audience", bea, "window", a, "shown")
    assert len(seen_by(s, bea)[0]["windows"]) == 2
    s.cmd("lock")
    locked = s.cmd("audience", bea, "see")
    assert locked["windows"] == [] and locked["there"] is False
    s.alive()


def test_an_audience_goes_its_own_way(s):
    """What somebody else sees of a desktop goes on while the screen shows
    another, moves its view, or has something in front; and it comes to an
    end with the desktop, or when it is told to."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T clock -W 50x12 -e sh -c 'while :; do date +%N; sleep 0.05; done'")["id"]
    put(s, a, 200, 150)
    aud = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]["id"]
    s.cmd("audience", aud, "window", a, "shown")

    def runs():
        # See it advance twice so that a final pending frame isn't enough.
        frames = {s.cmd("shot", "audience", aud)["png"]}

        def advancing():
            frames.add(s.cmd("shot", "audience", aud)["png"])
            return len(frames) >= 3

        return wait_for(advancing, "the clock to keep advancing", timeout=0.4)
    place = s.cmd("audience", aud, "see")["windows"]
    assert runs()

    # The people at the screen look elsewhere on it, and from further off.
    def at_rest():
        wait_for(lambda: not s.cmd("view", 1)["moving"], "their view to come to rest", timeout=0.5)

    s.cmd("view", 1, "pan", 700, -300)
    wait_for(lambda: s.windows()[a]["x"] != 200, "their view to move")
    at_rest()
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()
    s.cmd("view", 1, "zoom", 0.5)
    at_rest()
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()
    s.cmd("view", 1, "reset")
    s.cmd("view", 1, "to", a)
    at_rest()

    # Something covers it there; the screen turns to another desktop.
    cover = s.spawn_window(1, "foot -T cover -e cat")["id"]
    s.cmd("tile", cover, "full")
    time.sleep(0.4)
    assert [w["title"] for w in s.cmd("audience", aud, "see")["windows"]] == ["clock"] and runs()
    s.cmd("close", cover)
    s.cmd("desktop", 1, 2)
    time.sleep(0.4)
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()

    # Their own view of it: where they like, how near they like.
    s.cmd("audience", aud, "view", 400, 300, 2)
    near = s.cmd("audience", aud, "see")
    assert near["zoom"] == 2 and near["windows"][0]["width"] == 2 * place[0]["width"]
    assert near["windows"][0]["x"] == 800 + (200 - 400) * 2 and runs()
    s.cmd("audience", aud, "view", "home")

    # Put away, it is not there; back, it is.
    s.cmd("minimize", a)
    wait_for(lambda: not s.cmd("audience", aud, "see")["windows"], "it to go")
    s.cmd("focus", 1, a)
    wait_for(lambda: s.cmd("audience", aud, "see")["windows"] == place, "it to be back")

    # Another desktop goes in before it, and it is still the same one.
    s.cmd("desktop-add", "HEADLESS-1")
    s.cmd("desktop", 1, 2)
    s.cmd("desktop-remove", "HEADLESS-1", 2)
    assert s.cmd("audiences")["audiences"][0]["desktop"] == 1
    # A program with a lent cursor has no business with any of this.
    share = s.cmd("share", "new", "agent")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    for words in (("audiences",), ("audience", aud, "see"), ("shot", "audience", aud),
                  ("audience", "new", "HEADLESS-1", 1), ("audience", aud, "end"),
                  ("audience", aud, "window", a, "shown")):
        assert agent.cmd(*words)["code"] == "denied", words
    for words in (("audience",), ("audience", 99, "see"), ("audience", aud, "window", 99, "shown"),
                  ("audience", aud, "window", a, "seen"), ("audience", aud, "view", 1, 2),
                  ("audience", aud, "view", "nan", 2, 1), ("audience", "new", "HEADLESS-9", 1),
                  ("audience", "new", "HEADLESS-1", 0), ("shot", "audience", 99)):
        assert s.q.cmd(*words)["ok"] is False, words

    # The desktop goes, and a second one with its screen: nothing to see.
    s.cmd("output-add", "1280x720")
    other = s.cmd("audience", "new", "HEADLESS-2", 1, "Jo")["audience"]["id"]
    s.cmd("audience", other, "window", "others", "shown")
    s.cmd("output-remove", "HEADLESS-2")
    assert s.cmd("audience", other, "see")["there"] is False
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    gone = s.cmd("audience", aud, "see")
    assert gone["there"] is False and gone["windows"] == []
    assert s.cmd("shot", "audience", aud)["png"]
    s.cmd("audience", other, "end")
    assert [x["id"] for x in s.cmd("audiences")["audiences"]] == [aud]
    s.cmd("audience", aud, "end")
    assert s.cmd("audiences")["audiences"] == []
    s.alive()


def test_an_audience_is_watched_live(s):
    """Each audience has a door of its own: whoever comes in there finds one
    screen, theirs, and nothing else of qoo, and is shown out at the end."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T secret -W 50x12 -e cat")["id"]
    put(s, b, 700, 300)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    kai = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    s.cmd("audience", bea["id"], "window", a, "shown")
    s.cmd("audience", kai["id"], "window", b, "shown")
    assert os.stat(bea["socket"]).st_mode & 0o777 == 0o600

    def finds(display):
        out = subprocess.run(["wayland-info"], env=dict(s.env, WAYLAND_DISPLAY=display),
                             check=True, timeout=20, capture_output=True, text=True).stdout
        return (sorted(re.findall(r"^interface: '(\w+)'", out, re.M)),
                re.findall(r"^\s+name: ([\w-]+)\s*$", out, re.M))
    everything, names = finds(s.env["WAYLAND_DISPLAY"])
    assert "wl_seat" in everything and names == ["HEADLESS-1", "seat0"], names
    for one in (bea, kai):
        assert finds(one["socket"]) == ([
            "ext_image_copy_capture_manager_v1", "ext_output_image_capture_source_manager_v1",
            "wl_output", "wl_shm", "zwlr_screencopy_manager_v1"], ["desktop"])
    app = subprocess.run(["foot", "-e", "true"], env=dict(s.env, WAYLAND_DISPLAY=bea["socket"]),
                         timeout=20, capture_output=True, text=True)
    assert app.returncode != 0 and len(s.windows()) == 2  # (it is no place for a program)

    def watch(one, port):
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port}"), "127.0.0.1", str(port)],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        return proc, Vnc(port)
    cursors = set(s.cursors())
    bea_vnc, bea_sees = watch(bea, 5971)
    kai_vnc, kai_sees = watch(kai, 5972)
    list_at, secret_at = (300, 200), (900, 400)

    def pixels(viewer):
        pixel, pointers = viewer.frame()
        assert not pointers, "a pointer came with it"
        return pixel(*list_at), pixel(*secret_at)
    dark = pixels(bea_sees)[0]
    assert pixels(kai_sees)[1] == dark and pixels(bea_sees)[1] != dark and pixels(kai_sees)[0] != dark
    assert set(s.cursors()) == cursors  # (nobody there has a cursor)
    assert [x["watching"] for x in s.cmd("audiences")["audiences"]] == [1, 1]
    s.cmd("audience", bea["id"], "window", b, "box")
    wait_for(lambda: pixels(bea_sees)[1] == (51, 56, 69), "the box to be there")
    s.cmd("audience", bea["id"], "window", a, "hidden")
    wait_for(lambda: pixels(bea_sees)[0] != dark, "the list to go")
    assert pixels(kai_sees)[1] == dark

    s.cmd("audience", bea["id"], "end")
    wait_for(lambda: bea_vnc.poll() is not None, "Bea's viewer to be shown out")
    assert not os.path.exists(bea["socket"]) and kai_vnc.poll() is None
    assert pixels(kai_sees)[1] == dark
    s.cmd("desktop", 1, 2)
    assert finds(s.env["WAYLAND_DISPLAY"])[1] == ["HEADLESS-1", "seat0"]
    s.cmd("lock")
    wait_for(lambda: pixels(kai_sees)[1] != dark, "it to go dark")
    s.alive()


def test_an_audience_keeps_running(s):
    """What is watched goes on by itself, with nobody asking qoo about it:
    behind another window, on a desktop that is not showing, and when
    somebody else who was watching has gone."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    blink = "while :; do printf \"\\033[41m\\033[2J\"; sleep 0.3; printf \"\\033[42m\\033[2J\"; sleep 0.3; done"
    a = s.spawn_window(1, f"foot -T blink -W 50x12 -e sh -c '{blink}'")["id"]
    put(s, a, 100, 100)
    seen = []
    for port in (5973, 5974):
        one = s.cmd("audience", "new", "HEADLESS-1", 1, str(port))["audience"]
        s.cmd("audience", one["id"], "window", a, "shown")
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port}"), "127.0.0.1", str(port)],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        seen.append((one["id"], Vnc(port)))

    def blinks(viewer):
        """Both of its colours are seen, and so on: it is not one old picture."""
        colours = []
        for _ in range(60):
            red, green, _blue = viewer.frame()[0](300, 200)
            colour = "red" if red > green else "green"
            if not colours or colours[-1] != colour:
                colours.append(colour)
            if len(colours) == 4:
                return True
            time.sleep(0.05)
        return False
    assert all(blinks(viewer) for _, viewer in seen)
    cover = s.spawn_window(1, "foot -T cover -e cat")["id"]
    s.cmd("tile", cover, "full")
    assert all(blinks(viewer) for _, viewer in seen), "it stopped behind a window"
    s.cmd("desktop", 1, 2)
    assert all(blinks(viewer) for _, viewer in seen), "it stopped with its desktop out of sight"
    s.cmd("audience", seen[0][0], "end")
    assert blinks(seen[1][1]), "it stopped when somebody else had gone"
    s.alive()


def test_a_number_is_of_one_window_only(s):
    """Those who watch have numbers of their own for the windows. One that is closed is
    forgotten, the others keep theirs, and no later one is taken for it."""
    s.cmd("move", 1, 500, 400)
    opened = lambda name: s.spawn_window(1, f"foot -T {name} -W 20x5 -e cat")["id"]
    made = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    s.cmd("audience", made, "window", "others", "shown")
    numbers = lambda: {w["title"]: w["id"] for w in s.cmd("audience", made, "see")["windows"]}
    ids = {name: opened(name) for name in ("one", "two", "three")}
    before = wait_for(lambda: len(numbers()) == 3 and numbers(), "all of them to be seen")
    given = set(before.values())
    assert len(given) == 3
    for n in range(4):
        s.cmd("close", ids["one"] if n == 0 else ids[f"new{n - 1}"])
        ids[f"new{n}"] = opened(f"new{n}")
        now = wait_for(lambda: len(numbers()) == 3 and f"new{n}" in numbers() and numbers(), "the new one to be seen")
        assert now[f"new{n}"] not in given and all(now[name] == before[name] for name in ("two", "three")), (before, now)
        given.add(now[f"new{n}"])
        s.cmd("minimize", ids["two"])  # (that is not the end of it)
        assert "focus CURSOR" in s.q.raw(f"minimize {ids['two']} off")["error"]
        s.cmd("focus", 1, ids["two"])
    s.alive()


def test_an_audience_is_told_what_it_sees(s):
    """What is said of a place is where it is in the picture, at any size;
    who is in which window does not show; and the views somebody asked for go
    when that program does."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    still = "sh -c 'printf \"\\033[?25l\"; cat'"  # (no caret: that is the app's to show)
    a = s.spawn_window(1, f"foot -T list -W 50x12 -e {still}")["id"]
    put(s, a, 101, 103)
    b = s.spawn_window(1, "foot -T secret -W 41x11 -e cat")["id"]
    put(s, b, 801, 407)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    face, edge = (51, 56, 69), (107, 115, 133)
    for sight in ("box", "shown"):
        s.cmd("audience", bea["id"], "window", a, sight)
        for zoom in (1, 0.5, 0.37, 0.05, 1.3):
            s.cmd("audience", bea["id"], "view", 500, 300, zoom)
            told, png = seen_by(s, bea["id"])
            w, = told["windows"]
            image = shot_image({"ok": True, "png": png}).convert("RGB")
            left, top = w["x"], w["y"]
            right, bottom = left + w["width"] - 1, top + w["height"] - 1
            for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                if 0 <= x < 1600 and 0 <= y < 900:
                    assert image.getpixel((x, y)) == edge, (sight, zoom, w, x, y, image.getpixel((x, y)))
            for x, y in ((left - 1, top), (right + 1, top), (left, bottom + 1), (left, top - 1)):
                if 0 <= x < 1600 and 0 <= y < 900:
                    assert image.getpixel((x, y)) not in (edge, face), (sight, zoom, w, x, y)

    # An app with a title bar of its own gets none from qoo, here either.
    c = s.spawn_window(1, own_bar(s))["id"]
    time.sleep(1)
    s.cmd("audience", bea["id"], "window", a, "hidden")
    s.cmd("audience", bea["id"], "view", "home")
    s.cmd("move", 1, 700, 850)
    blank = steady(s, bea["id"])[1]
    s.cmd("audience", bea["id"], "window", c, "shown")
    told, png = steady(s, bea["id"])
    w, = told["windows"]
    without, image = (shot_image({"ok": True, "png": p}).convert("RGB") for p in (blank, png))
    for part in ((0, 0, 1600, w["y"]), (0, w["y"] + w["height"], 1600, 900), (0, 0, w["x"], 900)):
        # (The app's own shadow falls there: that only makes it darker.)
        lighter = [n - o for n, o in zip(image.crop(part).tobytes(), without.crop(part).tobytes())]
        assert max(lighter) <= 3, ("something beside it", part, w, max(lighter))
    s.cmd("audience", bea["id"], "window", c, "hidden")
    s.cmd("close", c)
    wait_for(lambda: c not in s.windows(), "it to close")
    s.cmd("audience", bea["id"], "window", a, "shown")

    s.cmd("focus", 1, a)
    s.cmd("move", 1, 700, 850)
    before = steady(s, bea["id"])
    s.cmd("focus", 1, b)
    assert s.cursors()[1]["focus"] == b
    assert steady(s, bea["id"]) == before
    two = s.new_cursor("guest")
    s.cmd("focus", two, a)
    s.cmd("move", two, 720, 850)
    assert steady(s, bea["id"]) == before

    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    kept = keeper.cmd("audience", "new-bound", "HEADLESS-1", 1, "Kai")["audience"]
    assert kept["bound"] is True and bea["bound"] is False
    assert len(s.cmd("audiences")["audiences"]) == 2 and os.path.exists(kept["socket"])
    keeper.sock.close()
    del keeper
    wait_for(lambda: [x["id"] for x in s.cmd("audiences")["audiences"]] == [bea["id"]], "Kai's to go")
    assert not os.path.exists(kept["socket"])
    # No number, and no door, is ever somebody else's.
    s.cmd("audience", bea["id"], "end")
    third = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    assert third["id"] == 3 and third["socket"] not in (bea["socket"], kept["socket"])
    s.alive()


def test_a_strict_audience_starts_afresh(s):
    """When they are to see less, whoever watches a strict one is shown out at
    once, and comes in again by another door, to what is left. What was taken
    away in between stays away."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T notes -W 50x12 -e cat")["id"]
    put(s, b, 700, 300)
    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    bea = keeper.cmd("audience", "new-strict", "HEADLESS-1", 1, "Bea")["audience"]
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    assert bea["strict"] and bea["bound"] and not plain["strict"]

    def now(who=bea["id"]):
        return next(x for x in s.cmd("audiences")["audiences"] if x["id"] == who)
    port = [5980]

    def watch(one):
        port[0] += 1
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port[0]}"), "127.0.0.1", str(port[0])],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        return proc, Vnc(port[0])
    proc, viewer = watch(bea)
    kai, _ = watch(plain)
    background = viewer.frame()[0](300, 200)
    # More to see: they stay, and see it.
    for window in (a, b):
        s.cmd("audience", bea["id"], "window", window, "shown")
        s.cmd("audience", plain["id"], "window", window, "shown")
    wait_for(lambda: viewer.frame()[0](300, 200) != background, "the list")
    assert proc.poll() is None and now()["socket"] == bea["socket"]

    # Less, by a command and from the menu (all of it, to nothing).
    doors = [bea["socket"]]
    for take in (lambda: s.cmd("audience", bea["id"], "window", a, "box"),
                 lambda: (s.cmd("sheet", 1, "window", b), pick(s, f"who-{person(s, 'Bea')}", "nothing"))):
        take()
        wait_for(lambda: proc.poll() is not None, "them to be shown out")
        fresh = now()
        assert not os.path.exists(doors[-1]) and fresh["socket"] not in doors and fresh["watching"] == 0
        assert os.stat(fresh["socket"]).st_mode & 0o777 == 0o600
        doors.append(fresh["socket"])
        proc, viewer = watch(fresh)
        assert viewer.frame()[0](300, 200) == (51, 56, 69)
    s.cmd("sheet", 1, "close")
    assert now()["windows"] == {str(a): "box", str(b): "hidden"}
    assert viewer.frame()[0](900, 400) != (36, 36, 36)
    assert kai.poll() is None and now(plain["id"])["socket"] == plain["socket"]
    # The desktop goes: out, and what there is by the next door is dark.
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    wait_for(lambda: proc.poll() is not None, "them to be shown out")
    assert now()["output"] is None and now()["socket"] not in doors
    keeper.sock.close()
    del keeper
    wait_for(lambda: [x["name"] for x in s.cmd("audiences")["audiences"]] == ["Kai"], "it to end")
    s.alive()


def test_a_program_at_the_door_says_anything(s):
    """What is at a guest's door, or in the session with a keyboard of its own,
    can say things that make no sense. It is hung up on, or they are not heard.
    Nobody else notices, and least of all does qoo end."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1200, 400)
    private = app.new("private")
    front = os.path.join(s.runtime, "wayland-0")
    made = s.cmd("audience", "new", "input=on", "HEADLESS-1", 1, "Bea")["audience"]
    s.cmd("audience", made["id"], "window", a, "use")

    for path in (front, made["socket"]):
        # A keymap in less memory than it says, of nonsense, of nothing, endless.
        for keymap, size in ((b"", 4096), (b"xkb_keymap {", 1 << 20), (b"/" * 4096, 4096), (b"x", 0),
                             (b"x", 0xffffffff)):
            wire = Wire(path)
            wire.keyboard(keymap, size)
            assert not wire.sync() and "keymap" in wire.errors[0], (path, size, wire.errors)
        # Keys before there is one.
        wire = Wire(path)
        wire.keyboard(None)
        wire.key(30, 1)
        assert not wire.sync() and "keymap" in wire.errors[0]
    s.alive()
    wait_for(lambda: list(s.cursors()) == [1], "all of them to be gone")

    # Wheels of two kinds in one go: over an app, at either door.
    wire = Wire(made["socket"])
    wire.mouse()
    wire.keyboard()
    w = next(w for w in s.cmd("audience", made["id"], "see")["windows"] if w.get("use"))
    at = round(w["x"] + 100), round(w["y"] + 100)
    wire.move(*at)
    assert wire.sync()
    app.listen()
    wire.wheels(0, 1)
    wire.wheels(2, 0)
    assert wire.sync()
    wait_for(lambda: app.heard("scroll") == ["scroll mine"] * 4, "the wheels")
    other = Wire(front)
    other.mouse()
    other.move(1200, 400)
    other.wheels(0, 1)
    assert other.sync()
    s.alive()

    # Keys that are neither up nor down (a button is up or down), and keys let go of that
    # were not down.
    s.cmd("move", 1, 1500, 850)
    app.listen()
    wire.button(7)
    wire.button(0)
    wire.button(0)
    assert wire.sync()
    wait_for(lambda: len(app.heard("button")) >= 2, "the button press and release")
    time.sleep(0.2)
    assert app.heard("button") == ["button mine down", "button mine up"], app.heard("button")
    app.listen()
    for state in (2, 0, 1, 2, 0, 0, 77):
        wire.key(30, state)
    assert wire.sync()
    wait_for(lambda: len(app.heard("key")) >= 2, "the key press and release")
    time.sleep(0.2)
    assert app.heard("key") == ["key mine down", "key mine up"], app.heard("key")
    # A menu of another window of that app hears none of it.
    s.click_window(1, private)
    app.do("menu", "pop", "private")
    app.listen()
    for state in (0, 1, 0, 2, 0):
        wire.key(30, state)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("key") == [], app.heard("key")
    s.cmd("key", 1, "a")
    wait_for(lambda: app.heard("key"), "the person's own key")
    s.alive()


def test_a_guests_keys_are_let_go_of(s):
    """A guest holds a key in a window that a person is in too. Taken away, it
    does not go on and on there as if it were the person's."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    at = (s.windows()[a]["x"] + 200, s.windows()[a]["y"] + 150)
    bea = Guest(s)
    bea.may(a)

    def key(down, sym=ord("x")):
        bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
    # Both type there, by turns: nothing of this is heard of.
    s.cmd("click", 1, *at)
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    app.listen()
    for _ in range(3):
        bea.viewer.type("b")
        s.type(1, "p")
        time.sleep(0.1)
    wait_for(lambda: len(app.heard("key")) == 12, "all of the keys")
    assert app.heard("typing", "nottyping") == [], app.heard("typing", "nottyping")

    def taken(how):
        bea.click("mine")
        app.listen()
        key(1)
        wait_for(lambda: app.heard("key") == ["key mine down"], "the key")
        how()
        wait_for(lambda: app.heard("nottyping", "typing", "key") == ["key mine down", "nottyping mine", "typing mine"],
                 f"it to be let go of ({app.heard('nottyping', 'typing', 'key')})")
        assert 1 in s.windows()[a]["focused_by"]
        app.listen()
        s.type(1, "p")
        wait_for(lambda: app.heard("key") == ["key mine down", "key mine up"], "the person's own")
    share = bea.now()["guest"]["share"]
    taken(lambda: s.cmd("share-pause", share, "on"))
    key(0)
    s.cmd("share-pause", share, "off")
    taken(lambda: bea.may(a, "shown"))
    key(0)
    bea.may(a)
    taken(bea.viewer.close)
    bea.server.terminate()
    bea.come()
    taken(lambda: s.cmd("audience", bea.id, "end"))
    s.alive()


def test_a_guest_pastes_what_is_theirs(s):
    """What a person has copied in one app and could paste in another is not
    there for a guest's click in that other one, though they were in it all
    along. And the other way about."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    at = (s.windows()[a]["x"] + 200, s.windows()[a]["y"] + 150)
    s.cmd("move", 1, 1200, 400)
    vault = Told(s, 1, app_id="vault")
    b = vault.new("vault")
    bea = Guest(s)
    bea.may(a)

    def pasted(by=app, what="mine"):
        time.sleep(0.2)
        by.do("paste", what)
        return by.heard("pasted")[0]
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    s.click_window(1, b)
    vault.do("copy", "vault", "PASSWORD")
    s.cmd("click", 1, *at)
    said = pasted()
    assert said == "pasted PASSWORD", said  # (they may)
    bea.click("mine")
    assert pasted() == "pasted nothing"
    # A button that is down already while the person comes by, and then let go
    # of: that is what presses "Paste" in a menu.
    s.cmd("click", 1, *at)
    assert pasted() == "pasted PASSWORD"
    bea.viewer.pointer(*bea.spot("mine"), 4)
    assert pasted() == "pasted nothing"
    s.type(1, "p")
    assert pasted() == "pasted PASSWORD"
    bea.viewer.pointer(*bea.spot("mine"), 0)
    assert pasted() == "pasted nothing"
    app.do("copy", "mine", "theirs")
    s.cmd("move", 1, 800, 700)
    third = Told(s, 1, app_id="third")
    c = third.new("third")
    bea.may(c)
    at = (s.windows()[c]["x"] + 200, s.windows()[c]["y"] + 150)
    for _ in range(2):
        bea.click("third")
        assert pasted(third, "third") == "pasted theirs"
        s.cmd("click", 1, *at)
        assert pasted(third, "third") == "pasted PASSWORD"
    s.alive()


def test_a_guest_fills_no_screen(s):
    """A window does not fill the screen because of a guest: not a while after
    what they did, nor when a person is busy in the same app, nor as it opens."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1200, 400)
    b = app.new("other")
    bea = Guest(s)
    bea.may(a)

    def asks():
        app.do("full", "mine")
        time.sleep(0.2)
        full = s.windows()[a]["fullscreen"]
        if full:
            s.cmd("fullscreen", a)
            wait_for(lambda: not s.windows()[a]["fullscreen"], "it to be a window again")
        return full
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    time.sleep(2.3)
    assert not asks()
    s.click_window(1, b)
    bea.viewer.type("f")
    time.sleep(0.1)
    assert not asks()
    # (A person's doing does it.)
    s.click_window(1, b)
    assert asks()
    app.do("next", "mine", "click", "FULLnew")
    bea.click("mine")
    new = titled(s, "FULLnew")
    time.sleep(0.2)
    assert not s.windows()[new["id"]]["fullscreen"] and s.outputs()["HEADLESS-1"]["desktop"] == 1
    s.click_window(1, b)
    app.do("new", "FULLmine")
    wait_for(lambda: s.windows()[titled(s, "FULLmine")["id"]]["fullscreen"], "a person's")
    s.alive()


test_a_guest_fills_no_screen.config = "fullscreen = window\n"


def test_a_guests_film_does_not_keep_it_open(s):
    """The screen locks itself behind a film that a guest has started, and not
    behind one of a person's."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)
    bea.may(a)
    bea.click("mine")
    app.do("awake", "mine")
    wait_for(lambda: s.cmd("locked")["locked"], "it to lock", timeout=20)
    s.type(1, "pw\n")
    s.click_window(1, a)
    app.do("awake", "mine")
    time.sleep(11)  # (it looks every 5 seconds)
    assert not s.cmd("locked")["locked"]
    s.alive()


test_a_guests_film_does_not_keep_it_open.env = {"QOO_LOCK_PASSWORD": "pw", "QOO_LOCK_AFTER": "0.05"}


def test_a_guests_screen_goes(s):
    """The screen a guest is on is switched off, unplugged, or put where another
    is, with a window on it that fills it: qoo goes on answering."""
    s.q.sock.settimeout(10)
    for i, how in enumerate(("off", "remove", "pos")):
        name = s.cmd("output-add", "1280x720")["name"]
        box = s.outputs()[name]
        s.cmd("move", 1, box["x"] + 400, 300)
        film = s.spawn_window(1, f"foot -T film{i} -W 50x12 -e cat")["id"]
        assert s.windows()[film]["output"] == name
        made = s.cmd("audience", "new-strict", "input=on", name, 1, "Bea")["audience"]
        s.cmd("audience", made["id"], "window", film, "use")
        wire = Wire(made["socket"])
        wire.mouse()
        wire.keyboard()
        wire.move(200, 200, 1280, 720)
        assert wire.sync()
        s.cmd("fullscreen", film)
        wait_for(lambda: s.windows()[film]["fullscreen"], "it to fill the screen")
        if how == "pos":
            s.cmd("output", name, "pos", 0, 0)
            assert next(x for x in s.cmd("audiences")["audiences"] if x["id"] == made["id"])["output"] == name
            wire.move(300, 300, 1280, 720)
            assert wire.sync()
        else:
            s.cmd(*(("output-remove", name) if how == "remove" else ("output", name, "off")))
            now = next(x for x in s.cmd("audiences")["audiences"] if x["id"] == made["id"])
            assert now["output"] is None and now["guest"] is None, now
        s.cmd("audience", made["id"], "end")
        assert list(s.cursors()) == [1]
        s.alive()


def test_a_guest_changes_nothing_at_the_desk(s):
    """That a guest is there makes no difference to the person at the desk: a
    program's window is still for them, the bar stays away from what fills
    their screen, and their mouse is theirs."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    bea = Guest(s)
    bea.may(a)
    # A program from elsewhere opens a window: it is for the only one there is.
    helper = subprocess.Popen(["foot", "-T", "elsewhere", "-e", "cat"], env=dict(s.env), stdout=s.log,
                              stderr=subprocess.STDOUT)
    s.helpers.append(helper)
    window = titled(s, "elsewhere")
    wait_for(lambda: s.cursors()[1]["focus"] == window["id"], "it to be the person's")

    # The last of those at the desk stays, and so does what they have.
    front = Wire(os.path.join(s.runtime, "wayland-0"))
    front.mouse()
    front.move(700, 500)
    assert front.sync()
    assert len(s.cursors()[1]["devices"]) == 1
    assert s.q.cmd("cursor-remove", 1)["ok"] is False
    second = s.new_cursor("second")
    s.cmd("cursor-remove", 1)
    front.move(300, 200)
    assert front.sync()
    now = s.cursors()
    assert set(now) == {second, bea.cursor} and (now[second]["x"], now[second]["y"]) == (300, 200), now

    # The guest pushes against the top edge of a window that fills the screen.
    s.cmd("focus", second, window["id"])
    s.cmd("fullscreen", window["id"])
    wait_for(lambda: s.windows()[window["id"]]["fullscreen"], "it to fill the screen")
    s.cmd("move", second, 800, 500)
    time.sleep(0.5)
    before = s.pixel("before", 20, 10)
    bea.viewer.pointer(800, 0)
    time.sleep(0.2)
    s.cmd("move", second, 810, 510)
    time.sleep(0.5)
    assert s.pixel("after", 20, 10) == before
    s.cmd("move", second, 800, 0)  # (a person's does it)
    wait_for(lambda: s.pixel("bar", 20, 10) != before, "the bar")

    # A window that its app takes away and shows again has just opened.
    s.cmd("move", second, 800, 500)
    s.cmd("fullscreen", window["id"])
    app.do("hide", "mine")
    wait_for(lambda: a not in s.windows(), "it to go")
    with open(app.fifo, "w") as fifo:
        fifo.write("show mine\n")
    wait_for(lambda: a in s.windows(), "it to be back")
    assert s.cmd("audience", bea.id, "see")["windows"] == [] and str(a) not in bea.now()["windows"]
    s.alive()


test_a_guest_changes_nothing_at_the_desk.config = "fullscreen = window\n"


def test_a_guest_and_a_dialog(s):
    """A dialog of a window that a guest may use is a window of its own: they see of it
    what was said of all the others, and it is not theirs to use before that is said."""
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    main = app.new("letter")
    guest = Guest(s, "Robin")
    guest.may(main)
    sees = lambda: {w.get("title", "a box"): w for w in s.cmd("audience", guest.id, "see")["windows"]}
    for others in ("hidden", "box", "shown"):
        s.cmd("audience", guest.id, "window", "others", others)
        name = f"dialog-{others}"
        dialog = app.new(name, "letter")
        time.sleep(0.3)
        assert set(sees()) == {"letter"} | {"hidden": set(), "box": {"a box"}, "shown": {name}}[others], (others, sees())
        # They click where it is, and type: nothing of that gets there.
        w, letter, told = s.windows()[dialog], s.windows()[main], s.cmd("audience", guest.id, "see")
        there = guest.spot("letter", w["x"] - letter["x"] + 40, w["y"] - letter["y"] + 60)
        app.listen()
        guest.viewer.click(*there)
        guest.viewer.type("x")
        time.sleep(0.4)
        assert s.cursors()[guest.cursor]["focus"] != dialog and not [
            line for line in app.heard("button", "key") if name in line], (others, app.heard("button", "key"))
        if others == "shown":
            guest.may(dialog)
            guest.click(name)
            wait_for(lambda: s.cursors()[guest.cursor]["focus"] == dialog, "them to be in it")
        app.do("hide", name)
        wait_for(lambda: dialog not in s.windows(), "it to go")
    # But of a window that is not there for them, neither is a dialog.
    s.cmd("audience", guest.id, "window", main, "hidden")
    dialog = app.new("last", "letter")
    time.sleep(0.3)
    assert not sees(), sees()
    guest.may(dialog, "shown")
    assert set(sees()) == {"last"}
    s.alive()


def test_a_guest_uses_what_they_may(s):
    """A guest clicks and types in the windows they may use, where these are
    in their own picture, whatever a screen shows there and whoever else is
    at work. Nothing else takes anything from them."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    ours, mine, text = (os.path.join(s.dir, name) for name in ("ours", "mine", "text"))
    a = s.spawn_window(1, f"foot -T list -W 50x12 -e sh -c 'cat > {ours}'")["id"]
    put(s, a, 100, 100)
    looked = s.spawn_window(1, f"foot -T look -W 40x10 -e sh -c 'cat > {text}'")["id"]
    put(s, looked, 700, 500)
    b = s.spawn_window(1, f"foot -T secret -W 50x12 -e sh -c 'cat > {mine}'")["id"]
    put(s, b, 130, 140)  # (it covers most of the list)
    everyone = s.cursors()
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    assert plain["input"] is False and plain["guest"] is None
    bea = Guest(s)
    now = bea.now()
    assert now["input"] is True and now["guest"]["paused"] is False
    cid = bea.cursor
    assert cid not in everyone and s.cursors()[cid]["name"] == "Bea"
    assert s.cursors()[cid]["shared"]["audience"] == bea.id
    bea.may(looked, "shown")
    bea.may(a)
    told = s.cmd("audience", bea.id, "see")["windows"]
    assert [(w["title"], w.get("use")) for w in told] == [("look", None), ("list", True)]

    # They type in theirs, under a window they know nothing of, while the
    # person at the desk types in that one.
    s.click_window(1, b)
    order = [w["id"] for w in s.cmd("windows")["windows"]]
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    bea.viewer.type("from b")
    s.type(1, "my own")
    bea.viewer.type("ea\n")
    s.type(1, " words\n")
    expect_file(ours, "from bea\n")
    expect_file(mine, "my own words\n")
    assert [w["id"] for w in s.cmd("windows")["windows"]] == order  # (nothing came to the front)

    # What they only see takes nothing, nor does a frame, or the desktop.
    frame = s.windows()[a]
    for at in (bea.spot("look"), bea.spot("list", 60, 10), bea.spot("list", 200, 1), (1500, 850), (1500, 10)):
        bea.viewer.click(*at)
        bea.viewer.click(*at)
    bea.viewer.pointer(*bea.spot("list", 60, 10))
    bea.viewer.pointer(*bea.spot("list", 60, 10), 1)
    bea.viewer.pointer(900, 700, 1)
    bea.viewer.pointer(900, 700, 0)
    time.sleep(0.3)
    after = s.windows()
    assert set(after) == {a, b, looked} and s.cmd("panel")["items"]
    assert (after[a]["x"], after[a]["y"], after[a]["width"]) == (frame["x"], frame["y"], frame["width"])
    assert bea.focus() == a and 1 in after[b]["focused_by"]
    # Shortcuts are the app's to hear, and not qoo's.
    s.cmd("move", 1, 1500, 850)
    for sym in (0xFF0D, ord("q"), ord("2"), 0xFF09, ord("d")):
        for down, key in ((1, 0xFFE9), (1, sym), (0, sym), (0, 0xFFE9)):  # Alt and that
            bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, key))
            time.sleep(0.02)
    time.sleep(0.3)
    assert set(s.windows()) == {a, b, looked} and s.outputs()["HEADLESS-1"]["desktop"] == 1
    assert not any(c["launcher"] for c in s.cursors().values())

    # They look from elsewhere, and the desk does: it is still where they see it.
    for zoom in (0.4, 1.6):
        s.cmd("audience", bea.id, "view", 500, 350, zoom)
        before = len(read(ours))
        bea.click("look")
        bea.click("list", 60, 100)
        bea.viewer.type(f"at {zoom}\n")
        wait_for(lambda: read(ours)[before:].endswith(f"at {zoom}\n"), f"typing at {zoom}")
    s.cmd("audience", bea.id, "view", "home")
    s.cmd("move", 1, 1300, 800)
    s.cmd("drag", 1, 1300, 800, 500, 300)
    bea.click("list")
    bea.viewer.type("moved\n")
    wait_for(lambda: read(ours).endswith("moved\n"), "typing with the desk's view moved")
    s.cmd("desktop", 1, 2)
    bea.click("list", 100, 80)
    bea.viewer.type("alone\n")
    wait_for(lambda: read(ours).endswith("alone\n"), "typing on a desktop out of sight")
    s.cmd("desktop", 1, 1)
    bea.viewer.type("back\n")
    wait_for(lambda: read(ours).endswith("back\n"), "typing when it is showing again")
    assert read(text) == "" and read(mine) == "my own words\n"

    # They leave, and their cursor with them. The next one starts afresh.
    bea.server.terminate()
    wait_for(lambda: cid not in s.cursors() and bea.now()["guest"] is None, "the cursor to go")
    assert set(s.cursors()) == set(everyone) and s.cmd("shares")["shares"] == []
    bea.come()
    assert bea.focus() is None
    s.alive()


def test_a_guest_points_at_what_they_see(s):
    """A click of a guest's arrives where it is in their picture, to the point,
    from wherever they look and wherever the desk does. What is in the way there
    is in the way, and what they may only see does not even hear a pointer."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1100, 600)
    over = s.spawn_window(1, "foot -T over -W 30x8 -e cat")["id"]
    s.cmd("move", 1, 1500, 850)
    bea = Guest(s)
    w = s.windows()[a]
    edge = (w["content"]["x"] - w["x"], w["content"]["y"] - w["y"])

    def lands(x, y, off=2):
        """Press at (x, y) of what is in the window: where the app hears it."""
        app.listen()
        bea.viewer.click(*bea.spot("mine", x + edge[0], y + edge[1]))
        said = wait_for(lambda: app.heard("at"), "the press")[0].split()
        assert said[1] == "mine" and abs(int(said[2]) - x) <= off and abs(int(said[3]) - y) <= off, (said, x, y)
    # Only to be seen: they pass over it, press, and turn the wheel.
    bea.may(a, "shown")
    app.listen()
    at = bea.spot("mine", 100, 100)
    for buttons in (0, 1, 0, 8, 0):
        bea.viewer.pointer(*at, buttons)
    time.sleep(0.3)
    assert app.heard("enter", "button", "scroll", "at", "key") == []
    # Theirs to use, it hears all of that; and they hear when it is over.
    bea.may(a)
    wait_for(lambda: app.heard("enter") == ["enter mine"], "the pointer that is there already")
    bea.viewer.pointer(*at, 8)
    bea.viewer.pointer(*at)
    wait_for(lambda: app.heard("scroll"), "the wheel")
    bea.may(a, "shown")
    wait_for(lambda: app.heard("leave") == ["leave mine"], "the pointer to go")
    bea.may(a)

    lands(20, 30)
    lands(w["content"]["width"] - 15, w["content"]["height"] - 12)
    for x, y, zoom in ((500, 400, 0.4), (450, 350, 1.7), (900, 700, 0.8)):
        s.cmd("audience", bea.id, "view", x, y, zoom)
        lands(40, 50, 4 if zoom < 1 else 2)
        lands(200, 120, 4 if zoom < 1 else 2)
    s.cmd("audience", bea.id, "view", "home")
    # The desk looks at another part of it, then from further off, then away.
    pointer = lambda: tuple(s.cursors()[bea.cursor][k] for k in ("x", "y"))
    lands(100, 100)
    c = s.windows()[a]["content"]
    assert abs(pointer()[0] - c["x"] - 100) <= 2 and abs(pointer()[1] - c["y"] - 100) <= 2, (pointer(), c)
    s.cmd("drag", 1, 1400, 300, 1250, 200)
    lands(100, 100)
    c = s.windows()[a]["content"]
    assert abs(pointer()[0] - c["x"] - 100) <= 2 and abs(pointer()[1] - c["y"] - 100) <= 2, (pointer(), c)
    s.cmd("key", 1, "alt+minus")
    s.cmd("key", 1, "alt+minus")
    time.sleep(0.5)
    small = s.windows()[a]
    assert small["scale"] < 1
    lands(100, 100)
    assert abs(pointer()[0] - small["content"]["x"] - 100 * small["scale"]) <= 3, (pointer(), small)
    s.cmd("desktop", 1, 2)
    lands(120, 60)
    s.cmd("desktop", 1, 1)
    lands(60, 120)

    # A menu of the window can be used, where it sticks out as well.
    app.do("menu", "pop", "mine")
    app.listen()
    bea.viewer.click(*bea.spot("mine", edge[0] - 20, edge[1] - 20))
    assert wait_for(lambda: app.heard("button"), "the press")[0] == "button pop down"
    app.do("hide", "pop")

    # A box in front of it is in the way, and a window they know nothing of is not.
    s.cmd("key", 1, "alt+0")
    wait_for(lambda: s.windows()[a]["scale"] == 1, "the desk to be at full size")
    at = s.windows()[a]
    s.cmd("focus", 1, over)  # (to the front)
    put(s, over, at["x"] + 20, at["y"] + 20)
    lands(100, 100)
    s.cmd("audience", bea.id, "window", over, "box")
    app.listen()
    bea.viewer.click(*bea.spot("mine", 100, 100))
    time.sleep(0.3)
    assert app.heard("enter", "button", "at") == []
    s.cmd("audience", bea.id, "window", over, "hidden")
    lands(100, 100)
    # Nor does it come to the front for them, whoever asks.
    order = [w["id"] for w in s.cmd("windows")["windows"]]
    s.cmd("focus", bea.cursor, "none")
    s.cmd("focus", bea.cursor, a)
    assert bea.focus() == a and [w["id"] for w in s.cmd("windows")["windows"]] == order
    s.alive()


def test_a_guest_is_stopped_at_once(s):
    """What is taken from a guest they have let go of by then: a button that
    was down is no click, and no key arrives. The same when they are paused,
    sent away, or cut off."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 300, 250)
    app = Told(s, 1)
    a = app.new("mine")
    text = os.path.join(s.dir, "text")
    b = s.spawn_window(1, f"foot -T notes -W 40x10 -e sh -c 'cat > {text}'")["id"]
    put(s, b, 700, 400)
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)

    def press(title="mine"):
        """A button held on a window that opens another when it is let go."""
        app.do("next", "mine", "click", "clicked")
        bea.viewer.pointer(*bea.spot(title))
        bea.viewer.pointer(*bea.spot(title), 1)
        wait_for(lambda: s.cursors()[bea.cursor]["focus"] == a, "the press")

    def quiet():
        time.sleep(0.4)
        assert [w["title"] for w in s.windows().values() if w["title"] == "clicked"] == []
    # (That is what a click does when nothing is taken away.)
    bea.may(a)
    press()
    bea.viewer.pointer(*bea.spot("mine"))
    clicked = titled(s, "clicked")
    # And what opened is not theirs: not to see, nor to use.
    assert "open_to" not in clicked and [w["title"] for w in s.cmd("audience", bea.id, "see")["windows"]] == ["mine"]
    assert bea.focus() == a
    app.do("hide", "clicked")
    wait_for(lambda: clicked["id"] not in s.windows(), "it to go")

    for less in ("shown", "box", "hidden"):
        bea.may(a)
        press()
        at = bea.spot("mine")
        # (Both in one go: it is so by the time the first is done, and not only
        # when qoo gets round to it, with their next press in between.)
        s.q.file.write(f"audience {bea.id} window {a} {less}\ncursors\n".encode())
        s.q.file.flush()
        done, then = (json.loads(s.q.file.readline()) for _ in range(2))
        assert done["ok"] and [c["focus"] for c in then["cursors"] if c["id"] == bea.cursor] == [None], then
        bea.viewer.pointer(*at)
        quiet()
    # Paused, their pointer and keys do nothing, and their picture goes on.
    bea.may(a)
    bea.may(b)
    press()
    share = bea.now()["guest"]["share"]
    s.cmd("share-pause", share, "on")
    assert bea.now()["guest"]["paused"] is True and bea.focus() is None
    bea.viewer.pointer(*bea.spot("mine"))
    bea.click("notes")
    bea.viewer.type("paused\n")
    quiet()
    assert bea.focus() is None and read(text) == "" and bea.viewer.frame()
    # They cannot shake that off by going and coming again.
    bea.viewer.close()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    assert bea.now()["paused"] is True
    bea.server.terminate()
    bea.come()
    assert bea.now()["guest"]["paused"] is True and bea.now()["guest"]["share"] != share
    bea.click("notes")
    bea.viewer.type("again already\n")
    time.sleep(0.3)
    assert bea.focus() is None and read(text) == ""
    share = bea.now()["guest"]["share"]
    s.cmd("share-pause", share, "off")
    assert bea.now()["paused"] is False
    bea.click("notes")
    bea.viewer.type("again\n")
    expect_file(text, "again\n")
    # The window goes elsewhere, or away: their keys do not go to another.
    bea.may(a)
    s.cmd("focus", 1, "none")  # (nobody is in the other, which is theirs as well)
    s.cmd("minimize", b)
    assert bea.focus() is None
    bea.viewer.type("lost\n")
    s.cmd("minimize", b)
    time.sleep(0.2)
    assert read(text) == "again\n"
    # The line goes dead with a button down: theirs to the VNC server, or that
    # server's to qoo.
    press()
    bea.viewer.close()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    quiet()
    bea.server.kill()
    bea.come()
    press()
    bea.server.kill()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    quiet()
    # Ending the loan, from the bar, shows them out.
    bea.come()
    press()
    s.cmd("move", 1, *panel_item(s, "cursor", bea.cursor))
    s.cmd("button", 1, "middle")
    wait_for(lambda: bea.now() is None and bea.server.poll() is not None, "them to be shown out")
    quiet()
    assert s.cmd("shares")["shares"] == [] and list(s.cursors()) == [1]
    s.alive()


def test_a_strict_guest_is_shown_out(s):
    """For a strict audience, less to do is less: whoever is there is shown
    out, and comes in again to what is left."""
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    bea = Guest(s, how="new-strict", by=keeper)
    first = bea.now()
    assert first["strict"] and first["input"] and first["guest"]
    bea.may(a)
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    assert bea.server.poll() is None and bea.now()["socket"] == first["socket"]
    bea.may(a, "shown")
    wait_for(lambda: bea.server.poll() is not None, "them to be shown out")
    now = bea.now()
    assert now["guest"] is None and now["socket"] != first["socket"] and now["windows"] == {str(a): "shown"}
    bea.come()
    bea.click("list")
    assert bea.focus() is None
    # So is less of all the others, if there is one; and a lock. (More is not.)
    other = s.spawn_window(1, "foot -T other -W 50x12 -e cat")["id"]
    for word, out in (("box", False), ("shown", False), ("box", True), ("hidden", True)):
        was = bea.now()["socket"]
        s.cmd("audience", bea.id, "window", "others", word)
        if out:
            wait_for(lambda: bea.server.poll() is not None, f"them to be shown out for {word}")
            assert bea.now()["guest"] is None and bea.now()["socket"] != was
            bea.come()
        else:
            time.sleep(0.4)
            assert bea.server.poll() is None and bea.now()["socket"] == was, word
        assert len(s.cmd("audience", bea.id, "see")["windows"]) == (1 if word == "hidden" else 2), word
    was = bea.now()["socket"]
    s.cmd("lock")
    wait_for(lambda: bea.server.poll() is not None, "them to be shown out by the lock")
    assert bea.now()["guest"] is None and bea.now()["socket"] != was
    bea.come()
    assert bea.server.poll() is None and s.cmd("locked")["locked"]
    keeper.sock.close()
    del keeper, bea.by
    wait_for(lambda: s.cmd("audiences")["audiences"] == [] and list(s.cursors()) == [1], "it to end")
    s.alive()


test_a_strict_guest_is_shown_out.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_a_guest_is_nobody_at_the_desk(s):
    """A guest's mouse and keyboard move their own cursor or none: not the
    lock screen, not somebody else's cursor when theirs is gone, and they do
    not keep the screen from locking."""
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)
    bea.may(a)
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    device = s.cursors()[bea.cursor]["devices"]
    assert len(device) == 2
    for one in device:
        assert s.q.cmd("attach", one, 1)["ok"] is False
    share = bea.now()["guest"]["share"]
    s.cmd("share-windows", share, "all")
    s.cmd("share-screen", share, "HEADLESS-1")
    assert s.cursors()[bea.cursor]["shared"]["screen"] is None
    assert s.q.cmd("window-open", a, bea.cursor, "on")["ok"] is False

    # They are busy, and the screen locks itself all the same.
    deadline = time.time() + 20
    while not s.cmd("locked")["locked"] and time.time() < deadline:
        bea.viewer.pointer(*bea.spot("list", 40 + int(time.time() * 20) % 200))
        bea.viewer.type("x")
    assert s.cmd("locked")["locked"], "a guest kept it open"
    bea.viewer.type("pw\n")
    bea.viewer.click(400, 300)
    time.sleep(0.3)
    state = s.cmd("locked")
    assert state["locked"] and state["entered"] == 0 and not state["failed"], state
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click after that")

    # Their cursor is taken from them. What they have moves nothing now.
    s.cmd("move", 1, 1400, 800)
    s.cmd("cursor-remove", bea.cursor)
    before = s.cursors()
    bea.viewer.click(300, 300)
    bea.viewer.type("ls\n")
    time.sleep(0.3)
    after = s.cursors()
    assert list(after) == [1] and (after[1]["x"], after[1]["y"]) == (1400, 800), after
    assert after[1]["devices"] == before[1]["devices"] == [] and bea.now()["guest"] is None
    s.alive()


test_a_guest_is_nobody_at_the_desk.env = {"QOO_LOCK_PASSWORD": "pw", "QOO_LOCK_AFTER": "0.05"}


def test_a_guest_in_the_menus(s):
    """A guest is let use a window from its menu, and what they find at their
    door is a mouse and a keyboard, and no clipboard. A window that asks for
    more of the screen because of them does not get it."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1400, 800)
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    for words in (("window", a, "use"), ("window", "others", "use")):
        assert s.q.cmd("audience", plain["id"], *words)["ok"] is False
    bea = Guest(s)
    assert s.q.cmd("audience", bea.id, "window", "others", "use")["ok"] is False

    def finds(display):
        out = subprocess.run(["wayland-info"], env=dict(s.env, WAYLAND_DISPLAY=display),
                             check=True, timeout=20, capture_output=True, text=True).stdout
        return sorted(re.findall(r"^interface: '(\w+)'", out, re.M))
    looks = finds(plain["socket"])
    assert "wl_seat" not in looks
    assert sorted(set(finds(bea.now()["socket"])) - set(looks)) == [
        "wl_seat", "zwlr_virtual_pointer_manager_v1", "zwp_virtual_keyboard_manager_v1"]
    assert finds(bea.now()["socket"]).count("wl_seat") == 1

    # They are in the window's menu like everybody else, and get no further
    # than they may ever: one who only looks is not let click.
    row, other = f"who-{person(s, 'Bea')}", f"who-{person(s, 'Kai')}"
    s.cmd("sheet", 1, "window", a)
    can = lambda which: {c["name"] for c in sheet_row(s, which)["cells"] if c["enabled"]}
    assert can(row) == {"see", "type", "box"} and can(other) == {"see", "box"}
    assert sheet_row(s, row)["pick"] == "nothing" and not sheet_row(s, row)["said"]
    for level in ("box", "see", "use"):
        pick(s, row, level)
        wait_for(lambda: sheet_row(s, row)["pick"] == level, level)
        assert sheet_row(s, row)["said"]
        assert next(iter(bea.now()["windows"].values())) == {"see": "shown"}.get(level, level)
    press(s, row, "move")
    press(s, other, "type")
    assert sheet_row(s, row)["pick"] == "use" and sheet_row(s, other)["pick"] == "nothing"
    reset(s, row)
    wait_for(lambda: sheet_row(s, row)["pick"] == "nothing", "it to be taken back")
    assert not sheet_row(s, row)["said"]
    s.cmd("sheet", 1, "close")

    bea.may(a)
    s.screenshot("title")
    size = s.windows()[a]
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    app.do("full", "mine")
    time.sleep(0.3)
    after = s.windows()[a]
    assert not after["fullscreen"] and after["width"] == size["width"]
    # From their name in the bar they can be shown out.
    s.cmd("move", 1, *panel_item(s, "cursor", bea.cursor))
    s.cmd("button", 1, "right")
    rows = [r["id"] for r in sheet(s)["rows"]]
    assert "pause" in rows and not [r for r in rows if r.startswith(("admin", "screen", "desk-", "only"))], rows
    s.screenshot("guest-menu")
    click_row(s, "end")
    wait_for(lambda: bea.now() is None and bea.server.poll() is not None, "them to be shown out")
    s.alive()


def test_an_audience_in_the_menus(s):
    """Right-click a window to choose what each of the others sees of it. The
    title says who is shown it, and a desktop's menu ends their view."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 70x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T secret -W 50x12 -e cat")["id"]
    put(s, b, 800, 300)

    def rows(window):
        s.cmd("sheet", 1, "window", window)
        found = {r["label"]: r["pick"] for r in sheet(s)["rows"] if r["id"].startswith("who-")}
        s.cmd("sheet", 1, "close")
        return found
    assert rows(a) == {"Everyone": "use+move"}  # (nobody else is here)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    kai = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]["id"]
    s.cmd("audience", "new", "HEADLESS-1", 2, "Elsewhere")
    assert rows(a) == {"Everyone": "use+move", "Bea": "nothing", "Kai": "nothing", "Elsewhere": "nothing"}, rows(a)
    row = f"who-{person(s, 'Bea')}"

    def seen(who):
        return [w.get("title", "box") for w in s.cmd("audience", who, "see")["windows"]]
    def by(window):
        return s.windows()[window]["seen_by"]
    right_click(s, 1, 400, 113)
    for value, sees, said in (("box", ["box"], ""), ("see", ["list"], "Bea"),
                              ("nothing", [], ""), ("box", ["box"], ""), ("see", ["list"], "Bea")):
        pick(s, row, value)
        wait_for(lambda: sheet_row(s, row)["pick"] == value, value)
        assert seen(bea) == sees and seen(kai) == [] and by(a) == said, (value, seen(bea), by(a))
    s.screenshot("menu")
    s.cmd("sheet", 1, "close")
    s.cmd("audience", kai, "window", a, "shown")
    assert by(a) == "Bea, Kai" and by(b) == ""
    # The bar has an eye on it, also for apps with a title bar of their own.
    def eye(window):
        x, y = panel_item(s, "window", window)
        item = next(i for i in s.cmd("panel")["items"] if i["kind"] == "window" and i["id"] == window)
        return min(s.pixel("title", item["x"] + item["width"] - 16, y)) > 150
    wait_for(lambda: eye(a), "the eye on it in the bar")
    assert not eye(b)
    # Off to another desktop, they are not shown it, and it does not say so.
    s.cmd("send", a, "desktop", 3)
    wait_for(lambda: by(a) == "", "it to be out of their sight")
    s.cmd("send", a, "desktop", 1)
    wait_for(lambda: by(a) == "Bea, Kai", "it to be back")
    # An agent is not told, and cannot choose.
    share = s.cmd("share", "new", "agent")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert all("seen_by" not in w for w in agent.cmd("windows")["windows"])
    s.cmd("sheet", share["cursor"], "window", a)
    assert not [r for r in (sheet(s, share["cursor"]) or {"rows": []})["rows"] if r["id"].startswith("who-")]
    s.cmd("sheet", share["cursor"], "close")
    # The desktop's menu: what they see of whatever nothing was said about.
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
    assert sheet_row(s, row)["pick"] == "nothing" and sheet_row(s, row)["label"] == "Bea"
    pick(s, row, "box")
    wait_for(lambda: seen(bea) == ["list", "box"], "the other to be a box")
    pick(s, row, "see")
    wait_for(lambda: seen(bea) == ["list", "secret"], "it to be shown")
    assert sheet_row(s, row)["pick"] == "see" and by(b) == "Bea"
    s.screenshot("desktop-menu")
    late = s.spawn_window(1, "foot -T late -W 20x5 -e cat")["id"]
    wait_for(lambda: "late" in seen(bea), "a later one to be shown too")
    s.cmd("close", late)
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
    pick(s, row, "nothing")
    wait_for(lambda: seen(bea) == ["list"], "only what was chosen to be left")
    assert seen(kai) == ["list"] and by(b) == ""
    # What is said of everyone is not said of those who are shown one thing.
    pick(s, "who-everyone", "all")
    time.sleep(0.2)
    assert seen(kai) == ["list"]
    s.cmd("sheet", 1, "person", person(s, "Bea"))
    click_row(s, "end")
    wait_for(lambda: [x["name"] for x in s.cmd("audiences")["audiences"]] == ["Kai", "Elsewhere"], "Bea's to end")
    assert by(a) == "Kai"
    s.alive()
