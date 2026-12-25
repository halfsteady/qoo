#!/usr/bin/env python3
"""In the test image run python3 -Bu tests/homes-cost.py [people ...].

Measure qoo alone, with one 1600x900 viewer on the monitor. Each row uses
a fresh profile, seeded once before timing. The first picture is a monitor
PNG from a new process. Foot windows can only be opened after qoo starts,
so the separate ready time includes opening them and returning to the
monitor. The frame probe feeds the terminals only after the idle sample.
"""
import argparse
from contextlib import closing, ExitStack
from functools import partial
import json
import os
from pathlib import Path
import re
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

import run


def cpu(proc):
    # utime + stime, excluding child processes.
    fields = (proc / "stat").read_text().split()
    return (int(fields[13]) + int(fields[14])) / os.sysconf("SC_CLK_TCK")


def idle(s, seconds):
    proc = Path("/proc", str(s.proc.pid))
    sleep(2)
    start, used = monotonic(), cpu(proc)
    sleep(seconds)
    percent = 100 * (cpu(proc) - used) / (monotonic() - start)
    memory = {line.split(":")[0]: int(line.split()[1])
              for line in (proc / "smaps_rollup").read_text().splitlines()[1:]}
    return dict(rss_kib=memory["Rss"], private_kib=memory["Private_Clean"] + memory["Private_Dirty"],
                idle_cpu_percent=round(percent, 3))


def foot(s, alex, n):
    fifo, trace = Path(s.dir, f"in{n}"), Path(s.dir, f"log{n}")
    os.mkfifo(fifo)
    cmd = f"env WAYLAND_DEBUG=client foot -T foot{n} -w 400x240 -e cat {fifo} 2>{trace}"
    w = s.spawn_window(alex.cursor, cmd)
    assert w["home"] == alex.who
    s.cmd("place", w["id"], 80 + n % 3 * 480, 90 + n // 3 * 380)
    return fifo, trace


def frames(terminals):
    # Count completed frame callbacks, not just requests. Each terminal has
    # its own Wayland connection, trace and stream of new lines.
    def count(path):
        pending = set()
        done = 0
        for line in path.read_text(errors="replace").splitlines():
            if ".frame(" in line and (m := re.search(r"wl_callback[@#](\d+)", line)):
                pending.add(m[1])
            elif (m := re.search(r"wl_callback[@#](\d+)\.done\(", line)) and m[1] in pending:
                pending.remove(m[1])
                done += 1
        return done

    before = [count(log) for _, log in terminals]
    for n in range(80):
        for stream, _ in terminals:
            stream.write(f"line {n}\n".encode())
        sleep(.025)
    sleep(.2)
    return [count(log) - old for (_, log), old in zip(terminals, before)]


def elapsed(start):
    return round((monotonic() - start) * 1000, 2)


def start_qoo(env):
    start = monotonic()
    s = run.Session("cost", env)
    try:
        assert s.cmd("shot", "screen", "HEADLESS-1")["png"]
        return s, start, elapsed(start)
    except Exception:
        s.close()
        raise


def measure(people, windows, seconds):
    result = dict(people=people, windows=windows, idle_seconds=seconds)
    with TemporaryDirectory() as folder, ExitStack() as stack:
        settings = Path(folder, "settings")
        settings.write_text("".join(f"person.{i}=Person{i}|all|#123456\n" for i in range(1, people + 1)))
        env = {"HOME": folder, "QOO_SETTINGS": str(settings)}
        with closing(run.Session("seed", env)) as s:
            assert len(run.homes(s)) == people

        # The usual 50 ms test polling would swamp the startup time.
        stack.enter_context(patch.object(run, "wait_for", partial(run.wait_for, interval=.001)))
        starts = []
        for _ in range(2):
            s, _, first = start_qoo(env)
            starts.append(first)
            s.close()
        s, start, first = start_qoo(env)
        stack.callback(s.close)
        starts.append(first)
        result["first_ms"] = median(starts)
        assert len(run.homes(s)) == people
        alex = run.Own(s, "Person1", "1600x900", home=True)
        alex.cmd("desktop", "home")
        terminals = []
        for n in range(windows):
            fifo, trace = foot(s, alex, n)
            stream = os.fdopen(os.open(fifo, os.O_RDWR | os.O_NONBLOCK), "wb", buffering=0)
            terminals.append((stack.enter_context(stream), trace))
        alex.cmd("desktop", 1)
        assert not alex.see()["windows"] and len(s.windows()) == windows
        assert s.cmd("shot", "audience", alex.id)["png"]
        result["ready_ms"] = elapsed(start)
        result.update(idle(s, seconds))

        trips = []
        for _ in range(11):
            start = monotonic()
            alex.cmd("desktop", "home")
            alex.cmd("desktop", 1)
            trips.append(elapsed(start))
        result["round_trip_ms"] = median(trips)
        pictures = []
        for _ in range(5):
            start = monotonic()
            alex.cmd("desktop", "home")
            s.cmd("shot", "audience", alex.id)
            alex.cmd("desktop", 1)
            s.cmd("shot", "audience", alex.id)
            pictures.append(elapsed(start))
        result["pictured_trip_ms"] = median(pictures)
        assert alex.now()["output"] == "HEADLESS-1"
        if terminals:
            sleep(.3)
            result["hidden"] = frames(terminals)
            alex.cmd("desktop", "home")
            sleep(.3)
            result["visible"] = frames(terminals)
            assert all(result["visible"]), result
        s.alive()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("people", type=int, nargs="*", default=[1, 10, 40])
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    os.makedirs(run.OUT, exist_ok=True)
    for windows in (0, 5):
        for people in args.people:
            print(json.dumps(measure(people, windows, args.seconds)), flush=True)
