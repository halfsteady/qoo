#!/usr/bin/env python3
"""Repeated work on one session, including the widgets hub and a loopback gate and door.
    python3 -Bu tests/long-life.py [--rounds 45] [--skip visitor widgets]

Run in qoo-widgets-dev after building qoo and the widgets. As in long-day.py,
one window stays. Here a real note is moved and removed, and the visitor
leaves through the gate and the door every round. The identity service is a
local fixture. Like soak.py, use only in a disposable headless test container.

One JSON record per round, then one after the idle period. Compare later rounds
after caches fill up. Pss and private memory in KiB, heap in bytes. Times in ms
for the qooctl command, the median of 15 requests on an existing connection,
and drawing and committing one frame. Compare frames with equal point counts.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import runpy
from statistics import median
from time import monotonic, sleep

import run
import soak
from support import Browser, ROOT, screen_name, sheet, started_by, wait_for


def resources(process):
    assert process.poll() is None
    proc = Path("/proc", str(process.pid))
    mem = {line.split(":")[0]: int(line.split()[1])
           for line in (proc / "smaps_rollup").read_text().splitlines()[1:]}
    return dict(pss=mem["Pss"], private=mem["Private_Dirty"] + mem["Private_Clean"],
                files=len(list((proc / "fd").iterdir())), threads=len(list((proc / "task").iterdir())),
                children=sum(len(p.read_text().split()) for p in proc.glob("task/*/children")))


def measure(q, args):
    s = q.s
    out = screen_name(s)
    jobs, base, _, _ = soak.workloads(s)
    ip = "127.0.0.2"
    port, _, door, gate, _ = run.door_with_a_sign_in(s, {ip: run.machine(ip, 7, "sam@example.invalid", "Sam")})
    procs = dict(qoo=s.proc, hub=q.hub, door=door, gate=gate)
    started = monotonic()

    def visitor(i):
        with closing(Browser(port, "screen=own&width=800&height=600", come_from=ip)) as web:
            assert web.status == 101, web.head
            view = web.viewer()
            assert (view.width, view.height) == (800, 600)
            view.pointer(280, 160)
            pixel, _ = view.frame()
            assert any(pixel(400, 300)), "blank viewer picture"

    def desktops(i):
        d = s.cmd("desktop-add", out, text="Project")["desktop"]
        s.cmd("desktop", 1, d)
        s.cmd("desktop-infinite", out, d, "on")
        w = s.spawn_window(1, "foot -w 320x240 -e cat")["id"]
        s.cmd("view", 1, "zoom", .75)
        s.cmd("view", 1, "pan", 120, 80)
        s.cmd("close", w)
        soak.until(lambda: w not in s.windows())
        s.cmd("desktop", 1, 1)
        s.cmd("desktop-remove", out, d)

    def overview(i):
        s.cmd("tile", base, "left")
        s.cmd("overview", 1, "on")
        s.cmd("overview", 1, "off")
        s.cmd("tile", base, "none")

    def widgets(i):
        key = q.call(op="add", id="note", by=1)["id"]
        w = q.window(key)["id"]
        s.cmd("place", w, 74, 120)
        moved = s.windows()[w]
        assert (moved["x"], moved["y"]) == (74, 120), moved
        assert q.call(op="do", what="remove", id=key, by=1)["ok"]
        soak.until(lambda: w not in s.windows())

    common = {job.__name__: job for job in jobs}
    work = [visitor, common["windows"], common["menus"], overview, common["notifications"],
            common["clipboard"], desktops, widgets]
    unknown = set(args.skip) - {job.__name__ for job in work}
    if unknown:
        raise ValueError(unknown)

    def screen():
        return next(x for x in s.cmd("stats")["screens"] if x["name"] == out)

    def frame():
        # One move and back. Report compositor time, excluding IPC and refresh waits.
        for _ in range(4):
            before = screen()
            s.cmd("place", base, 120, 105)

            def painted():
                now = screen()
                return now["pictures"] > before["pictures"] and now

            after = soak.until(painted)
            s.cmd("place", base, 100, 105)
            soak.until(lambda: screen()["pictures"] > after["pictures"])
            if after["pictures"] == before["pictures"] + 1 and after["points"] > before["points"]:
                return round(after["ms"] - before["ms"], 3), after["points"] - before["points"]
        raise RuntimeError("could not isolate one frame")

    def sample(i):
        assert list(s.windows()) == [base] and not s.notifications() and not sheet(s)
        assert set(s.cursors()) == {1}
        start = monotonic()
        reply = s.run(os.path.join(ROOT, "tools", "qooctl"), "windows")
        cli = (monotonic() - start) * 1000
        assert [w["id"] for w in json.loads(reply)["windows"]] == [base]
        times = []
        for _ in range(15):
            start = monotonic()
            s.windows()
            times.append((monotonic() - start) * 1000)
        ms, points = frame()
        stats = s.cmd("stats")
        row = dict(round=i, seconds=round(monotonic() - started, 2), cli_ms=round(cli, 3),
                   windows_ms=round(median(times), 4),
                   frame_ms=ms, points=points, buffers=stats["kinds"].get("wl_buffer", 0),
                   pictures=stats["pictures"]["n"], drawn=stats["drawn"]["n"],
                   people=len(s.cmd("people")["people"]))
        row.update({k: stats[k] for k in ("nodes", "clients", "objects", "connections", "heap")})
        row.update({name: resources(p) for name, p in procs.items()})
        print(json.dumps(row), flush=True)

    for i in range(1, args.rounds + 1):
        for job in work:
            if job.__name__ not in args.skip:
                job(i)
        wait_for(lambda: not started_by(door) and not s.cmd("audiences")["audiences"], "visitor to leave")
        s.cmd("focus", 1, base)
        s.cmd("place", base, 100, 105)
        sleep(.15)
        sample(i)
    if args.idle:
        sleep(args.idle)
        sample("settled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=45)
    parser.add_argument("--idle", type=float, default=6)
    parser.add_argument("--skip", nargs="+", default=[],
                        help="omit visitor, windows, menus, overview, notifications, clipboard, desktops or widgets")
    args = parser.parse_args()
    if args.rounds < 1 or args.idle < 0:
        parser.error("expected at least one round and a non-negative idle time")
    os.environ.setdefault("OUT", run.OUT)
    widgets = runpy.run_path(os.path.join(ROOT, "widgets", "tests", "run.py"))
    Path(run.OUT).mkdir(exist_ok=True, parents=True)
    q = widgets["Session"]("long-life", env={"QOO_HEADLESS_SIZE": "1024x640"},
                           config="fullscreen = window\n", settings="")
    try:
        measure(q, args)
    finally:
        try:
            q.stop()
        finally:
            q.s.close()
