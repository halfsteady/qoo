#!/usr/bin/env python3
"""Exercise a single qoo repeatedly. Run python3 -Bu tests/long-day.py in the dev image with wayvnc.

Use --skip to leave out activities, e.g. --skip door clipboard. Each row
samples the compositor alone after the same work, with the same one window
and one private screen left. For the widgets hub, door and gate as well,
run long-life.py in qoo-widgets-dev. Compare round 5 with round 30. The settled row
allows six seconds for retired Wayland globals to expire. Private memory
includes clean file mappings that other processes may also use. The dirty
column helps separate those effects. Settings are in bytes. Times include
IPC and decoding the JSON (median of 15 listings and three 1024×640 PNGs).
Use --idle SECONDS to sample the same process again without sending it any
requests. CPU time counts all its threads and excludes its children.
One timerfd can serve many timers. For an allocator comparison,
repeat with MALLOC_ARENA_MAX=1 MALLOC_TRIM_THRESHOLD_=65536 on glibc.
"""
import argparse
from contextlib import closing, suppress
from pathlib import Path
from statistics import median
from time import clock_gettime_ns, monotonic, sleep

import run
import soak
from support import Browser, Own, Session, click_row, screen_name, sheet, started_by, the_door, wait_for, where


def elapsed(fn, count):
    times = []
    for _ in range(count):
        start = monotonic()
        fn()
        times.append((monotonic() - start) * 1000)
    return median(times)


def exercise(s, rounds, skip, idle):
    tasks, base, _, _ = soak.workloads(s)
    out = screen_name(s)
    alex = Own(s, "Alex", "800x600", home=True)
    alex.cmd("desktop", "home")
    if "door" not in skip:
        server, port = the_door(s)
    peer = s.cmd("person", "new", text="Kim")["person"]["id"]
    s.cmd("person", peer, "desktop", f"home:{alex.who}", 1, "see")

    def people(i):
        kim = Own(s, "Kim", "390x778@2", home=True)
        assert kim.who == peer
        kim.cmd("desktop", "home", alex.who)
        assert where(s, kim) == (alex.who, 1)
        s.cmd("audience", kim.id, "size", "844x324@2")
        assert kim.now()["width"] == 844
        assert s.cmd("shot", "audience", kim.id)["png"]
        s.cmd("audience", kim.id, "size", "390x778@2")
        kim.cmd("desktop", "home")
        s.cmd("audience", kim.id, "end")

    def share(i):
        c = alex.cursor
        w = s.spawn_window(c, "foot -T Notes -w 340x240 -e cat")["id"]
        assert s.windows()[w]["home"] == alex.who
        s.cmd("sheet", c, "window", w)
        click_row(s, "move", c)
        click_row(s, "out-2", c)
        assert s.windows()[w]["desktop"] == 2
        s.cmd("sheet", c, "mine", w)
        click_row(s, f"let-{peer}", c)
        click_row(s, "pick-see", c)
        s.cmd("sheet", c, "close")
        assert s.windows()[w]["shared"]["people"][str(peer)] == "see"
        s.cmd("send", w, "screen", f"home:{alex.who}")
        s.cmd("close", w)
        soak.until(lambda: w not in s.windows())

    def desktops(i):
        d = s.cmd("desktop-add", out, text="Project")["desktop"]
        s.cmd("desktop", 1, d)
        s.cmd("desktop-infinite", out, d, "on")
        s.cmd("view", 1, "zoom", .75)
        s.cmd("view", 1, "pan", 120, 80)
        s.cmd("overview", 1, "on")
        s.cmd("overview", 1, "off")
        s.cmd("desktop-infinite", out, d, "off")
        s.cmd("desktop", 1, 1)
        s.cmd("desktop-remove", out, d)

    def widgets(i):
        s.cmd("widget", base, "on")
        assert s.windows()[base]["widget"]
        assert s.cmd("shot", "window", base)["png"]
        s.cmd("widget", base, "off")
        assert not s.windows()[base].get("widget")
        s.cmd("focus", 1, base)

    def door(i):
        for _ in range(2):
            with closing(Browser(port, "screen=own&name=Alex&width=800&height=600")) as web:
                assert web.status == 101, web.head
                view = web.viewer()
                assert (view.width, view.height) == (800, 600)
                pixel, _ = view.frame()
                assert any(pixel(400, 300)), "blank viewer picture"
            wait_for(lambda: not started_by(server), "wayvnc to exit")
            assert server.poll() is None and alex.now()

    shared = {t.__name__: t for t in tasks}
    tasks = [shared[name] for name in ("windows", "menus", "notifications", "clipboard", "shots")]
    tasks.extend([people, share, desktops, widgets, door])
    unknown = set(skip) - {t.__name__ for t in tasks}
    if unknown:
        raise ValueError(f"unknown activities {unknown}")
    tasks = [t for t in tasks if t.__name__ not in skip]

    def sample(label):
        assert list(s.windows()) == [base] and not s.notifications()
        assert {a["id"] for a in s.cmd("audiences")["audiences"]} == {alex.id}
        assert set(s.cursors()) == {1, alex.cursor}
        assert not sheet(s) and not sheet(s, alex.cursor)
        windows = elapsed(s.windows, 15)
        picture = elapsed(lambda: s.cmd("shot", "screen", out), 3)
        report(label, windows, picture)

    def report(label, windows=None, picture=None):
        proc, mem, fds, timers, watches = soak.resources(s)
        children = sum(len(p.read_text().split()) for p in proc.glob("task/*/children"))
        dirty = mem["Private_Dirty"]
        private = dirty + mem["Private_Clean"]
        threads = len(list((proc / "task").iterdir()))
        # Count the saved files, excluding temporary copies during an atomic rename.
        size = 0
        for suffix in ("", ".homes", ".reopen", ".reopen.places", ".views"):
            with suppress(FileNotFoundError):
                size += Path(s.env["QOO_SETTINGS"] + suffix).stat().st_size
        times = "" if windows is None else f" {windows:10.3f} {picture:8.2f}"
        print(f"{label:>7} {private:8} {dirty:9} {fds:4} {threads:7} {timers:7} {watches:5} {children:5} "
              f"{size:8}{times}", flush=True)

    print("Activities", *(task.__name__ for task in tasks))
    print("  round priv_KiB dirty_KiB  fds threads timerfd epoll  kids    cfg_B  windows_ms  shot_ms")
    for i in range(1, rounds + 1):
        for task in tasks:
            task(i)
        sleep(.15)
        sample(i)
    sleep(6)
    sample("settled")
    if idle:
        sleep(2)  # the last capture can have work outstanding
        report("before")
        # Linux process CPU clock for another pid (CPUCLOCK_SCHED), at finer
        # resolution than the 10 ms ticks in /proc/PID/stat.
        clock = (~s.proc.pid << 3) | 2
        start = clock_gettime_ns(clock)
        sleep(idle)
        ms = (clock_gettime_ns(clock) - start) / 1e6
        report("idle")
        print(f"Idle {idle}s: {ms:.3f} ms CPU ({ms / (10 * idle):.4f}% of one core)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rounds", nargs="?", type=int, default=30)
    parser.add_argument("--skip", nargs="+", default=[],
                        help="omit windows, menus, notifications, clipboard, shots, people, share, desktops, widgets or door")
    parser.add_argument("--idle", type=int, default=0, help="seconds at rest after the last round")
    args = parser.parse_args()
    if args.idle < 0:
        parser.error("idle time cannot be negative")
    if args.rounds < 1:
        parser.error("expected at least one round")
    Path(run.OUT).mkdir(exist_ok=True)
    session = Session("long-day", env={"QOO_HEADLESS_SIZE": "1024x640"},
                      config="fullscreen = window\n", settings="")
    try:
        exercise(session, args.rounds, args.skip, args.idle)
    finally:
        session.close()
