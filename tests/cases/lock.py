"""Locking, monitor sleep, restarting and quitting."""
import contextlib
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import types

from support import (
    ROOT, qooctl, wait_for, Session, read, expect_file, sheet, sheet_row, person, pick, click_row,
    qooers, shot_image, card, Reopening, Wire, lend, screen_name, Told, Browser, Own, the_door, watched,
)


def test_lock_screen(s):
    """Locked means locked for every cursor: no app hears a key or a click
    until the password is typed."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)
    s.type(1, "one ")
    assert s.cmd("locked")["locked"] is False
    spot = s.windows()[win_b["id"]]["content"]
    spot = (spot["x"] + 60, spot["y"] + 400)  # inside window B, clear of the arrows
    before = s.pixel("unlocked", *spot)

    s.cmd("key", 1, "alt+l")
    state = s.cmd("locked")
    assert state["locked"] and state["available"], state
    covered = s.pixel("locked", *spot)
    assert covered != before, (spot, before, covered)  # the window is covered

    # Keys from either cursor go to the password field, not to the apps.
    s.type(two, "hunter2")
    s.type(1, "xy")
    assert s.cmd("locked")["entered"] == 9
    s.cmd("key", two, "BackSpace")
    assert s.cmd("locked")["entered"] == 8
    s.cmd("key", 1, "Escape")
    assert s.cmd("locked")["entered"] == 0
    # Clicks and shortcuts do nothing.
    s.click_window(two, win_a["id"])
    s.cmd("key", two, "alt+space")
    s.cmd("key", 1, "alt+q")
    s.cmd("move", 1, 30, 15)
    s.cmd("button", 1, "left")
    s.cmd("launcher", two, "open")  # (not even when asked through the socket)
    cursors = s.cursors()
    assert cursors[two]["focus"] == win_b["id"] and cursors[two]["launcher"] is False, cursors
    assert cursors[1]["launcher"] is False and len(s.windows()) == 2

    # A wrong password does not open it.
    s.type(two, "letmein\n")
    state = s.cmd("locked")
    assert state["locked"] and state["failed"] and state["entered"] == 0, state
    s.screenshot("wrong")

    # The right one does, from any keyboard; apps get their keyboards back.
    s.type(two, "open sesame\n")
    assert s.cmd("locked")["locked"] is False
    assert s.pixel("after", *spot) == before
    s.type(1, "two\n")
    s.type(two, "bee\n")
    expect_file(a, "one two\n")
    expect_file(b, "bee\n")
    s.alive()


test_lock_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_the_clock_of_the_lock_screen(s):
    """It goes by the same setting as the one in the bar, and changes with it."""
    assert s.cmd("locked")["clock"] == ""
    for hours, looks in (("12", r"(1[0-2]|[1-9]):[0-5]\d [AP]M"), ("24", r"([01]\d|2[0-3]):[0-5]\d")):
        s.cmd("set", "clock", hours)
        s.cmd("key", 1, "alt+l")
        told = s.cmd("locked")
        assert told["locked"] and re.fullmatch(looks, told["clock"]), told
        s.screenshot(hours)
        s.type(1, "open sesame\n")
        assert s.cmd("locked")["locked"] is False
    s.cmd("key", 1, "alt+l")
    s.cmd("set", "clock", "12")
    wait_for(lambda: s.cmd("locked")["clock"].endswith("M"), "the clock to follow")
    s.alive()


test_the_clock_of_the_lock_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_apps_cannot_stop_the_desktop(s):
    """An app that names a pipe as its icon, or an app list with a hidden
    entry, a missing program or two of the same name."""
    pipe = os.path.join(s.dir, "pipe.png")
    os.mkfifo(pipe)
    s.q.sock.settimeout(10)
    s.spawn_window(1, f"foot --app-id={pipe}")
    s.cmd("panel")
    s.cmd("set", "wallpaper", text=pipe)
    assert s.cmd("settings")["settings"]["wallpaper"] == pipe
    s.cmd("set", "wallpaper")
    system, own = os.path.join(s.dir, "system"), os.path.join(s.dir, ".local", "share")

    def app(where, name, **keys):
        os.makedirs(os.path.join(where, "applications"), exist_ok=True)
        with open(os.path.join(where, "applications", name), "w") as f:
            f.write("[Desktop Entry]\nType=Application\n" + "".join(f"{k}={v}\n" for k, v in keys.items()))
    app(own, "hidden.desktop", Name="Hidden here", Exec="true", Hidden="true")
    app(own, "renamed.desktop", Name="My name for it", Exec="true")
    app(system, "hidden.desktop", Name="Hidden here", Exec="true")
    app(system, "renamed.desktop", Name="Its own name", Exec="true")
    app(system, "one.desktop", Name="Calculator", Exec="one")
    app(system, "two.desktop", Name="Calculator", Exec="two")
    app(system, "gone.desktop", Name="Not installed", Exec="nope", TryExec="/nonexistent/nope")
    found = s.cmd("launcher", 1, "open")["launcher"]["results"]
    assert found.count("Calculator") == 2 and "My name for it" in found, found
    assert not {"Hidden here", "Its own name", "Not installed"} & set(found), found
    s.alive()


test_apps_cannot_stop_the_desktop.env = {"XDG_DATA_DIRS": "SYSTEM"}


def test_restart_qoo(s):
    """Only the person who may end the session can ask it to come back."""
    assert not s.q.cmd("quit", "restart", "later")["ok"]
    s.cmd("lock")
    assert s.cmd("locked")["locked"]
    assert not s.q.cmd("quit", "restart")["ok"]
    assert not s.q.cmd("quit", "restart", "now")["ok"]
    s.type(1, "open sesame")
    s.cmd("key", 1, "Return")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    other = s.new_cursor("Robin")
    s.cmd("person", person(s, other), "admin", "off")
    s.cmd("key", other, "alt+shift+e")
    assert not sheet(s, other)
    # Even without open windows there is a way to restart from the launcher.
    s.cmd("launcher", 1, "open")
    s.type(1, "quit")
    s.cmd("key", 1, "Return")
    rows = sheet(s)["rows"]
    assert [r["id"] for r in rows if r["id"] in ("quit", "restart")] == ["restart", "quit"]
    assert sheet_row(s, "restart")["label"] == "Restart qoo"
    click_row(s, "restart")
    assert s.proc.wait(timeout=5) == 85


test_restart_qoo.env = {"QOO_CAN_RESTART": "1", "QOO_LOCK_PASSWORD": "open sesame"}


def test_restart_with_windows(s):
    """Quitting with Enter stays Quit even with a restart row above it."""
    s.spawn_window(1, "foot")
    s.cmd("key", 1, "alt+shift+e")
    assert sheet_row(s, "restart")["enabled"]
    labels = [row["label"] for row in sheet(s)["rows"]]
    assert "One window will close for everyone." in labels, labels
    assert "Apps can ask you to save first. You can reopen them afterwards." in labels, labels
    s.screenshot("restart")
    s.cmd("key", 1, "Escape")
    s.cmd("set", "reopen", "off")
    s.cmd("key", 1, "alt+shift+e")
    labels = [row["label"] for row in sheet(s)["rows"]]
    assert all("reopen" not in label for label in labels)
    assert "Apps can ask you to save first." in labels, labels
    s.cmd("key", 1, "Return")
    assert s.proc.wait(timeout=5) == 0


test_restart_with_windows.env = {"QOO_CAN_RESTART": "1"}


def test_no_restart_without_a_launcher(s):
    assert not s.q.cmd("quit", "restart")["ok"]
    assert not s.q.cmd("quit", "restart", "now")["ok"]
    s.alive()


def test_quit_counts_what_does_not_come_back(s):
    """An app that was laid on the desktop by hand is lost when qoo ends: that is said first."""
    w = s.spawn_window(1, "foot")["id"]
    s.cmd("widget", w, "on")
    s.cmd("key", 1, "alt+shift+e")
    s.alive()
    assert "One window" in sheet(s)["rows"][0]["label"], sheet(s)
    s.cmd("key", 1, "Escape")


def test_who_locks_and_who_quits(s):
    """Whoever is at the main screen can lock it from Apps, as with the keys. Only admins can end it."""
    names = lambda who: {t["name"] for t in s.cmd("launcher", who, "open")["launcher"]["tiles"]}
    two = s.new_cursor("Alex")
    assert {"Lock screen", "Quit qoo"} <= names(two), names(two)
    s.cmd("launcher", two, "close")
    s.cmd("person", person(s, two), "admin", "off")
    assert "Lock screen" in names(two) and "Quit qoo" not in names(two), names(two)
    s.type(two, "lock")
    s.cmd("key", two, "Return")
    wait_for(lambda: s.cmd("locked")["locked"], "it to be locked")


test_who_locks_and_who_quits.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_monitor_sleep_is_a_choice(s):
    out = screen_name(s)
    sleeping = lambda: s.outputs()[out].get("sleeping", False)
    s.cmd("sheet", 1, "settings", "general")
    assert sheet_row(s, "sleep_after")["pick"] == "Off"
    time.sleep(0.6)
    assert not sleeping()
    for minutes in (30, 10, 5):
        pick(s, "sleep_after", f"{minutes} min")
        assert s.cmd("settings")["settings"]["sleep_after"] == str(minutes)
    wait_for(sleeping, "the monitor to sleep")
    pick(s, "sleep_after", "Off")
    assert not sleeping()
    s.cmd("sheet", 1, "close")
    s.cmd("move", 1, 400, 300)
    app = Told(s, 1)
    win = app.new("film")
    app.do("awake", "film")
    side = s.cmd("output-add", "900x600")["name"]
    s.cmd("set", "sleep_after", 5)
    wait_for(lambda: s.outputs()[side].get("sleeping"), "the other monitor to sleep")
    assert not sleeping()
    cover = app.new("cover")
    s.cmd("fullscreen", cover, "on")
    wait_for(sleeping, "the film to be covered")
    s.cmd("fullscreen", cover, "off")
    s.cmd("minimize", cover)
    s.cmd("set", "sleep_after", 5)
    time.sleep(0.7)
    assert not sleeping()
    s.cmd("minimize", win)
    wait_for(sleeping, "the film to be out of sight")
    s.cmd("output", side, "off")
    assert not s.outputs()[side]["enabled"] and sleeping()
    assert not s.q.cmd("output", out, "off")["ok"]
    s.cmd("set", "sleep_after", 0)
    assert not sleeping() and not s.outputs()[side]["enabled"]
    s.cmd("output", side, "on")
    s.cmd("set", "sleep_after", 5)
    wait_for(lambda: sleeping() and s.outputs()[side].get("sleeping"), "both to sleep")
    s.cmd("output-remove", side)
    assert list(s.outputs()) == [out] and sleeping()
    s.cmd("output", out, "on")
    assert not sleeping()


test_monitor_sleep_is_a_choice.config = "fullscreen = window\n"
test_monitor_sleep_is_a_choice.env = {"QOO_TEST_SLEEP_MS": "400"}


def refusing_monitor(made):
    """With the busy file present, refuse a frame and record each try."""
    busy, told = os.path.join(made, "busy"), os.path.join(made, "told")
    with open(os.path.join(made, "refuse.c"), "w") as f:
        f.write(r"""#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
static bool refused(void) {
	bool busy = !access(getenv("BUSY"), F_OK);
	FILE *told = fopen(getenv("TOLD"), "a");
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	fprintf(told, "%s %.1f\n", busy ? "refused" : "shown", now.tv_sec * 1e3 + now.tv_nsec / 1e6);
	fclose(told);
	return busy;
}
// (A monitor's picture, and one for somebody's own screen.)
#define REFUSE(name) bool name(void *output, const void *what) { \
	static bool (*real)(void *, const void *); \
	if (!real) real = dlsym(RTLD_NEXT, #name); \
	return !refused() && real(output, what); }
REFUSE(wlr_output_commit_state)
REFUSE(wlr_scene_output_commit)
""")
    library = os.path.join(made, "refuse.so")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", library, os.path.join(made, "refuse.c"), "-ldl"], check=True)

    def lines(when=False):
        with open(told) as f:
            said = [line.split() for line in f.read().splitlines()]
        return [float(at) if when else what for what, at in said]
    return busy, lines, {
        "LD_PRELOAD": library, "BUSY": busy, "TOLD": told,
        "ASAN_OPTIONS": os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"}


def test_a_picture_the_monitor_refuses(s):
    """A monitor that is busy for a moment still gets the last thing that changed."""
    busy, lines, env = refusing_monitor(s.dir)
    q = Session(s.name + "-busy", env=env)
    try:
        window = q.spawn_window(1, "foot -w 300x200")["id"]
        time.sleep(0.5)
        open(busy, "w").close()
        q.cmd("place", window, 1100, 600)
        wait_for(lambda: lines()[-1] == "refused", "the monitor to refuse")
        time.sleep(0.1)
        os.unlink(busy)
        wait_for(lambda: lines()[-1] == "shown", "what changed to be seen", timeout=2)
        # One that refuses for good is left in peace after a while...
        if time.time() % 60 > 55:
            time.sleep(60.2 - time.time() % 60)  # (the clock in the bar is something new, too)
        before = len(lines())
        open(busy, "w").close()
        q.cmd("place", window, 100, 100)
        time.sleep(3)
        tries = lines()[before:]
        assert 5 < len(tries) < 24 and set(tries) == {"refused"}, tries
        # ...the first time long before the next frame is due.
        times = lines(when=True)[before:]
        gaps = [round(b - a, 1) for a, b in zip(times, times[1:])]
        assert min(gaps) < 12, gaps
        time.sleep(1)
        assert len(lines()) == before + len(tries), lines()[before:]
        # ...and has everything when it is back.
        os.unlink(busy)
        q.cmd("place", window, 140, 100)
        wait_for(lambda: lines()[-1] == "shown", "the screen to be back", timeout=2)
        q.alive()
    finally:
        q.close()


def test_pictures_for_a_monitor(s):
    """What a monitor shows is drawn in ordinary memory, and the graphics card is given it
    whole: to read there, as for all that one can see through, takes very long. A screen
    that is on no monitor has nothing on the card."""
    env = card()
    told, full = env["TOLD"], env["FULL"]
    said = lambda: read(told).splitlines()
    shown = lambda: [line for line in said() if line in ("same", "differs", "none")]
    there = lambda: sum(line.startswith("made") for line in said()) - said().count("gone")

    def next_shown(do):
        before = len(shown())
        do()
        return wait_for(lambda: shown()[before:], "the monitor to show it")
    q = Session(s.name + "-card", env=env)
    try:
        window = q.spawn_window(1, "foot -w 300x200")["id"]
        for x in (100, 400, 700):
            next_shown(lambda: q.cmd("place", window, x, 200))
        next_shown(lambda: q.cmd("launcher", 1, "open"))
        next_shown(lambda: q.cmd("launcher", 1, "close"))
        next_shown(lambda: q.cmd("overview", 1, "on"))
        next_shown(lambda: q.cmd("overview", 1, "off"))
        # Whoever looks at it from elsewhere has the same.
        q.screenshot("card")
        q.cmd("shot", "screen", "HEADLESS-1")
        assert set(shown()) == {"same"} and "read" not in said(), said()
        assert {line for line in said() if line.startswith("made")} == {"made 1600x900"}, said()
        assert 1 <= there() <= 4, said()
        # Screens that are on no monitor.
        before = len([line for line in said() if line.startswith("made")])
        alex = Own(q, "Alex", "1000x700")
        assert alex.picture().size == (1000, 700)
        q.cmd("output-add", "900x600")
        next_shown(lambda: q.cmd("place", window, 300, 300))
        assert not [line for line in said() if line in ("made 1000x700", "made 900x600")], said()
        assert len([line for line in said() if line.startswith("made")]) <= max(before, 4), said()
        # Another size: the ones from before go.
        next_shown(lambda: q.cmd("output", "HEADLESS-1", "mode", "1200x800"))
        next_shown(lambda: q.cmd("place", window, 320, 300))
        assert "made 1200x800" in said() and there() <= 4, said()
        # No room on the card for a while.
        open(full, "w").close()
        next_shown(lambda: q.cmd("output", "HEADLESS-1", "mode", "1100x700"))
        assert shown()[-1] == "none", said()
        q.screenshot("card-full")
        os.unlink(full)
        assert next_shown(lambda: q.cmd("place", window, 340, 300))[-1] == "same", said()
        assert "differs" not in said() and "read" not in said(), said()
        q.alive()
        q.cmd("quit", "now")
        assert q.proc.wait(timeout=10) == 0
    finally:
        q.close()


def test_waking_a_monitor(s):
    """A key or button wakes without a press or a release at the app.
    The lock can still hear the first letter of the password."""
    out = screen_name(s)
    sleeping = lambda: s.outputs()[out].get("sleeping", False)
    wire = Wire(os.path.join(s.runtime, "wayland-0"))
    wire.mouse()
    wire.keyboard()
    wire.move(500, 350)
    assert wire.sync()
    app = Told(s, 1)
    win = app.new("paper")
    box = s.windows()[win]["content"]
    wire.move(box["x"] + 60, box["y"] + 60)
    assert wire.sync()
    s.cmd("set", "sleep_after", 5)
    for kind, send in (("key", lambda down: wire.key(30, down)), ("button", wire.button)):
        wait_for(sleeping, "the monitor to sleep")
        assert not s.cmd("locked")["locked"]
        app.listen()
        for i in range(2):
            send(1)
            send(0)
            assert wire.sync() and not sleeping()
            if i:
                wait_for(lambda: len(app.heard(kind)) >= 2, f"the second {kind} to reach the app")
            time.sleep(0.1)
            assert app.heard(kind) == [f"{kind} paper down", f"{kind} paper up"] * i
    wait_for(sleeping, "the monitor to sleep again")
    wire.move(450, 300)
    assert wire.sync() and not sleeping()
    s.cmd("lock")
    wait_for(sleeping, "the locked screen to sleep")
    for code in (30, 28):  # a, Return
        wire.key(code, 1)
        wire.key(code, 0)
    assert wire.sync() and not sleeping()
    wait_for(lambda: not s.cmd("locked")["locked"], "the first key to count")
    wire.line.close()


test_waking_a_monitor.env = {"QOO_TEST_SLEEP_MS": "650", "QOO_TEST_LOCAL_INPUT": "1",
                             "QOO_LOCK_PASSWORD": "a"}


def test_watching_a_sleeping_screen(s):
    """Each connection holds the main monitor until that viewer goes."""
    out = screen_name(s)
    sleeping = lambda: s.outputs()[out].get("sleeping", False)
    wait_for(sleeping, "the monitor to sleep")
    wire = Wire(os.path.join(s.runtime, "wayland-0"))
    wire.mouse()
    wire.move(200, 250)
    assert wire.sync() and sleeping()  # a virtual mouse alone cannot wake it
    wire.line.close()
    # Make the source before wayvnc can wake this output via its transient seat.
    wire = Wire(os.path.join(s.runtime, "wayland-0"), "qoo-viewer-" + os.urandom(12).hex())
    manager = wire.bind("ext_output_image_capture_source_manager_v1", 1)
    output = wire.bind("wl_output", 1)
    wire.say(manager, 0, "II", wire.id(), output)
    assert wire.sync() and sleeping(), wire.errors
    wire.line.close()
    app = Told(s, 1)
    win = app.new("page")
    box = s.windows()[win]["content"]
    spot = box["x"] + 60, box["y"] + 60
    app.do("spot", "page", 40, 40, 40, 40, "abc123")
    door, port = the_door(s)
    one = Browser(port, "screen=main")
    first = one.viewer()
    wait_for(lambda: first.frame()[0](*spot) == (0xab, 0xc1, 0x23), "the main screen")
    assert not sleeping()
    other = Browser(port, "screen=main")
    second = other.viewer()
    wait_for(lambda: second.frame()[0](*spot) == (0xab, 0xc1, 0x23), "the second viewer")
    one.close()
    time.sleep(0.8)
    assert not sleeping()
    other.close()
    wait_for(sleeping, "the last viewer to leave")
    viewer = s.vnc_server(5927, "-t", "-o", out)
    wait_for(lambda: viewer.frame()[0](*spot) == (0xab, 0xc1, 0x23), "the standalone screen")
    time.sleep(0.8)
    assert not sleeping()
    viewer.close()
    wait_for(sleeping, "the standalone viewer to leave")


test_watching_a_sleeping_screen.env = {"QOO_TEST_SLEEP_MS": "450"}
test_watching_a_sleeping_screen.settings = "sleep_after=5\n"


def test_an_own_screen_while_the_monitor_sleeps(s):
    """The same desktop is still there for an Own viewer and for a program
    asking for fresh pictures when the monitor stops displaying it."""
    out = screen_name(s)
    before = s.outputs()[out]
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    w = app.new("paper")
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "1600x900")
    alex.cmd("move", 1300, 750)
    wait_for(lambda: s.outputs()[out].get("sleeping"), "the monitor to sleep")
    now = s.outputs()[out]
    assert now["enabled"] and all(now[k] == before[k] for k in ("x", "y", "width", "height", "desktop"))
    assert s.windows()[w]["visible"]
    app.do("frames", "paper", "993366", 60)
    wait_for(lambda: len(app.heard("painted")) == 60, "60 frames on the same desktop")
    assert alex.pixel(*alex.spot("paper", 60, 60)) == (0x99, 0x33, 0x66)
    app.do("spot", "paper", 40, 40, 40, 40, "abcdef", "frame")
    assert shot_image(s.cmd("shot", "window", w)).getpixel((60, 60)) == (0xab, 0xcd, 0xef)
    assert s.outputs()[out]["sleeping"]

    s.cmd("audience", alex.id, "end")
    app.do("frames", "paper", "887766", 5)
    assert not app.heard("painted")  # no viewer, the app waits
    share, agent = lend(s, "helper")
    wait_for(lambda: len(app.heard("painted")) == 5, "an outstanding frame request")
    agent.cmd("move", 500, 350)
    movie = Told(s, share["cursor"], agent=agent)
    win = movie.new("movie")
    agent.cmd("move", 1400, 800)
    movie.do("frames", "movie", "336699", 60)
    wait_for(lambda: len(movie.heard("painted")) == 60, "60 frames for the agent")
    assert shot_image(agent.cmd("shot", "window", win)).getpixel((60, 60)) == (0x33, 0x66, 0x99)
    assert s.outputs()[out]["sleeping"]


test_an_own_screen_while_the_monitor_sleeps.env = {"QOO_TEST_SLEEP_MS": "800"}
test_an_own_screen_while_the_monitor_sleeps.settings = "sleep_after=5\n"


def test_the_only_screen_stays_on(s):
    """A program that arranges screens cannot leave none of them on."""
    ran = subprocess.run(["wlr-randr", "--output", "HEADLESS-1", "--off"], env=s.env,
                         capture_output=True, text=True, timeout=10)
    assert s.outputs()["HEADLESS-1"]["enabled"], ran
    s.cmd("output-add", "1280x720")
    subprocess.run(["wlr-randr", "--output", "HEADLESS-1", "--off"], env=s.env,
                   check=True, timeout=10)
    assert not s.outputs()["HEADLESS-1"]["enabled"]
    subprocess.run(["wlr-randr", "--output", "HEADLESS-2", "--off"], env=s.env,
                   capture_output=True, timeout=10)
    assert s.outputs()["HEADLESS-2"]["enabled"]


def test_sign_in_while_locked(s):
    """A request that could not be shown stays pending until somebody answers."""
    s.cmd("lock")
    who = s.cmd("person", "signed", "ts:18", "alex@example.com", "Alex")["person"]
    assert who["entry"] == "asked", who
    s.type(1, "pw\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    assert not s.notifications(), s.notifications()
    assert not s.q.cmd("audience", "new", f"person={who['id']}", "screen=800x600")["ok"]
    told = qooers(s)
    assert told[f"person-{who['id']}"]["value"] == "alex@example.com" and f"in-{who['id']}" in told, told
    s.cmd("sheet", 1, "close")
    s.cmd("person", who["id"], "enter", "on")
    screen = s.cmd("audience", "new", f"person={who['id']}", "screen=800x600")["audience"]
    assert screen["person"] == who["id"]


test_sign_in_while_locked.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_a_busy_view_while_locked(s):
    """A second viewer waits for a neutral picture on the same connection."""
    busy, lines, env = refusing_monitor(s.dir)
    env["QOO_LOCK_PASSWORD"] = "pw"
    with contextlib.closing(Session(s.name + "-busy", env=env)) as q:
        alex = Own(q, "Alex", "390x780")
        first = watched(q, alex)
        q.cmd("lock")
        first.follow()
        neutral = bytes(first.seen)
        q.type(alex.cursor, "p")
        first.follow()
        assert first.seen != neutral
        open(busy, "w").close()
        start = len(lines())
        release = threading.Timer(0.6, os.unlink, args=(busy,))
        release.start()
        try:
            second = watched(q, alex)
        finally:
            release.join()
        assert "refused" in lines()[start:]
        first.follow()
        assert first.seen == second.seen == neutral
        q.type(alex.cursor, "w\n")
        assert not q.cmd("locked")["locked"]


def test_lock_feedback_at_one_view(s):
    """Only a single viewer sees that they have typed or that their attempt failed."""
    alex, kim = Own(s, "Alex", "390x780"), Own(s, "Kim", "800x480")
    viewers = {who: watched(s, who) for who in (alex, kim)}
    s.cmd("lock")

    def pixels(who):
        viewer = viewers[who]
        viewer.follow(quiet=0.24)
        return bytes(viewer.seen)

    first, other = pixels(alex), pixels(kim)
    s.type(alex.cursor, "a")
    typed = pixels(alex)
    assert typed != first
    s.type(alex.cursor, "bc")
    assert pixels(alex) == typed and pixels(kim) == other
    alex.cmd("key", "Return")
    failed = pixels(alex)
    assert failed not in (first, typed) and pixels(kim) == other
    alex.cmd("key", "Escape")
    assert pixels(alex) == first

    # Mixed edits and a submission elsewhere cannot identify a single viewer.
    s.type(alex.cursor, "a")
    s.type(kim.cursor, "b")
    assert pixels(alex) == first and pixels(kim) == other
    kim.cmd("key", "Return")
    assert pixels(alex) == first and pixels(kim) == other
    s.type(alex.cursor, "x")
    s.cmd("key", 1, "Return")
    assert pixels(alex) == first and pixels(kim) == other

    # A second device joining the same picture does not inherit the first's hint.
    s.type(alex.cursor, "x")
    assert pixels(alex) == typed
    again = watched(s, alex)
    assert bytes(again.seen) == pixels(alex) == first
    alex.cmd("key", "Return")
    assert pixels(alex) == first
    s.type(kim.cursor, "x")
    assert pixels(kim) != other
    kim.cmd("key", "BackSpace")
    assert pixels(kim) == other
    s.type(kim.cursor, "pw\n")
    assert not s.cmd("locked")["locked"]


test_lock_feedback_at_one_view.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_type_unlocks_on_an_own_screen(s):
    """What somebody types by the page is the password while the screen is locked, as it is
    from their keyboard, wherever they are: also on a desktop that is closed to them. What
    was meant for a window before is not, and the other way round."""
    locked = lambda: s.cmd("locked")["locked"]
    alex, guest = Own(s, "Alex"), s.cmd("audience", "new", "input=on", "HEADLESS-1", 2, "Guest")["audience"]
    typed = os.path.join(s.dir, "typed.txt")
    s.terminal(alex.cursor, typed)
    say = lambda who, text: s.q.cmd("type", f"audience={who}", qooctl.escape(text))
    s.cmd("lock")
    no = s.q.cmd("clip", f"audience={alex.id}")
    assert "not while the screen is locked" in no["error"], no
    assert not say(guest["id"], "pw\n")["ok"] and locked()
    assert say(alex.id, "wrong\n")["ok"]
    time.sleep(0.3)
    assert locked()
    # What comes after the password is not for the window behind the lock.
    wait_for(lambda: say(alex.id, "pw\nand more") and not locked(), "unlock")
    assert "more" not in read(typed)
    s.cmd("person", alex.who, "level", "see")
    s.cmd("lock")
    assert say(alex.id, "pw\n")["ok"]
    wait_for(lambda: not locked(), "unlock by somebody who may only look")
    s.cmd("person", alex.who, "level", "all")
    # Paused, nothing of theirs is heard.
    s.cmd("share-pause", next(x["id"] for x in s.cmd("shares")["shares"] if x["cursor"] == alex.cursor), "on")
    s.cmd("lock")
    assert "nothing they do counts" in say(alex.id, "pw\n")["error"] and locked()
    s.type(1, "pw\n")
    wait_for(lambda: not locked(), "unlock at the monitor")


test_type_unlocks_on_an_own_screen.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_told_to_stop(s):
    """A machine that is turned off, or Ctrl+C where it was started: qoo ends as it does when
    somebody asks for it in the menu. A library's thread may have been there before qoo said
    that these signals are its own, and must not be given them: all of qoo dies of that."""
    for name, number in (("term", signal.SIGTERM), ("int", signal.SIGINT)):
        home = Reopening(types.SimpleNamespace(name=name, dir=tempfile.mkdtemp(prefix="told-", dir=s.dir)))
        q = Session(f"{s.name}-{name}", env=home.env)
        try:
            q.cmd("move", 1, 400, 300)
            home.launch(q, "scribble")
            assert len(os.listdir(f"/proc/{q.proc.pid}/task")) > 1, "no other thread: this says nothing"
            q.proc.send_signal(number)
            assert q.proc.wait(timeout=5) == 0
            assert "scribble" in read(home.state)
            assert not os.path.exists(q.env.get("QOO_SOCKET") or os.path.join(q.runtime, "qoo-wayland-0.sock"))
        finally:
            q.close()


def test_a_session_that_dies(s):
    """scripts/hw.sh, when qoo is killed: who says who comes in goes too, and does not keep
    the port from the next one. Those of another session are left alone."""
    top = os.path.join(s.dir, "top")
    run = os.path.join(s.dir, "there")
    for d in (top + "/scripts", top + "/dist/bin", run):
        os.makedirs(d)
    for name in ("hw.sh", "session.sh"):
        shutil.copy(os.path.join(ROOT, "scripts", name), f"{top}/scripts/{name}")
    told = os.path.join(s.dir, "docker.txt")
    for name, text in (("qoo", 'WAYLAND_DISPLAY=wayland-7 sh -c "$QOO_STARTUP"\nkill -9 $$\n'),
                       ("docker", f'echo "$@" >>{told}\n'),
                       ("dbus-update-activation-environment", "exit 0\n"), ("systemctl", "exit 1\n")):
        with open(f"{top}/dist/bin/{name}", "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(f"{top}/dist/bin/{name}", 0o755)
    for display in ("wayland-7", "wayland-77"):
        os.makedirs(f"{run}/qoo-gate-{display}-5902")
        open(f"{run}/qoo-gate-{display}-5902/on", "w").close()
    env = {**os.environ, "XDG_RUNTIME_DIR": run, "PATH": f"{top}/dist/bin:{os.environ['PATH']}"}
    done = subprocess.run(["sh", top + "/scripts/hw.sh", "--headless"], env=env, capture_output=True, text=True, timeout=20)
    assert done.returncode == 137, done
    assert os.listdir(run) == ["qoo-gate-wayland-77-5902"], os.listdir(run)
    assert "network rm qoo-share-wayland-7-net" in read(told), read(told)


def test_programs_get_ordinary_signals(s):
    """However qoo itself was started (a script starts it in the background,
    which means: ignore Ctrl+C), what is started in it is not told to."""
    said = os.path.join(s.dir, "said")
    s.cmd("spawn", 1, text=f"grep -E 'Sig(Ign|Blk)' /proc/self/status > {said}.new; mv {said}.new {said}")
    wait_for(lambda: read(said), "the answer")
    assert [int(line.split()[1], 16) & 0x7fffffff for line in read(said).splitlines()] == [0, 0], read(said)
