#!/usr/bin/env python3
"""One headless qoo, many arrivals and departures. Outside the ordinary suite.

Run python3 -B tests/soak.py [rounds] [workload ...] in the dev image.
Samples follow the first quarter and the last round of each workload
after a warmup. Compare within a workload and across the whole run.
Use "200 mixed" to repeat the whole sequence 200 times in order.
Use "8 mixed --check-offers" to trace the persistent test client's clipboard.
RSS, private and proportional shared memory are in KiB for qoo alone.
The last three columns count allocated file space in KiB, including the
session's own runtime directory. One timerfd can serve many timers.
"""
import argparse
import io
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time

import run


def until(ready):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        value = ready()
        if value:
            return value
        time.sleep(.002)
    raise TimeoutError("no reply from the test app")


def resources(s):
    s.alive()
    proc = Path("/proc", str(s.proc.pid))
    mem = {line.split(":")[0]: int(line.split()[1])
           for line in (proc / "smaps_rollup").read_text().splitlines()[1:]}
    files = list((proc / "fd").iterdir())
    timers = watches = 0
    for fd in files:
        try:
            what = os.readlink(fd)
            timers += what == "anon_inode:[timerfd]"
            if what == "anon_inode:[eventpoll]":
                watches += (proc / "fdinfo" / fd.name).read_text().count("tfd:")
        except FileNotFoundError:
            pass
    return proc, mem, len(files), timers, watches


def usage(s):
    proc, mem, fds, timers, watches = resources(s)
    children = sum(len(p.read_text().split()) for p in proc.glob("task/*/children"))

    def storage(folder):
        return sum(p.lstat().st_blocks for p in Path(folder).rglob("*") if p.is_file()) // 2

    return (mem["Rss"], mem["Private_Dirty"] + mem["Private_Clean"], mem["Pss_Shmem"],
            fds, timers, watches, children, storage("/dev/shm"), storage("/run"),
            storage(s.runtime))


def workloads(s, check_offers=False):
    """Activities shared with long-day.py and long-life.py, the baseline window and the two soak probes."""
    from PIL import Image
    output = run.screen_name(s)
    s.cmd("move", 1, 300, 250)
    trace = Path(s.dir, "client.trace")

    def traced(command):
        s.cmd("spawn", 1, text=f"env WAYLAND_DEBUG=client {command} 2>{shlex.quote(str(trace))}")

    app = run.Told(s, 1, start=traced if check_offers else None)
    base = app.new("page")
    width = s.outputs()[output]["width"]

    def frames():
        s.cmd("focus", 1, base)
        # Start after the first callback. The same window and headless
        # refresh rate give a like-for-like wall time per presented frame.
        with open(app.log) as log:
            log.seek(0, 2)
            with open(app.fifo, "w") as fifo:
                fifo.write("frames page 336699 31\n")
            for i in range(31):
                while not until(log.readline).startswith("painted page"):
                    pass
                if not i:
                    start = time.monotonic()
        return (time.monotonic() - start) * 1000 / 30

    def windows(i):
        with tempfile.TemporaryDirectory(dir=s.dir) as folder:
            pipe, log = Path(folder, "fifo"), Path(folder, "log")
            child = subprocess.Popen([app.program, pipe, log], env=s.env, stderr=s.log)
            try:
                until(lambda: "ready" in run.read(log))
                pipe.write_text("new paper\n")
                win = until(lambda: next((k for k, w in s.windows().items()
                                          if w["title"] == "paper"), None))
                s.cmd("send", win, "desktop", 2)
                s.cmd("desktop", 1, 2)
                s.cmd("fullscreen", win, "on")
                until(lambda: s.windows()[win]["content"]["width"] == width)
                s.cmd("fullscreen", win, "off")
                s.cmd("send", win, "desktop", 1)
                s.cmd("desktop", 1, 1)
                s.cmd("close", win)
                until(lambda: "close paper" in run.read(log))
            finally:
                child.terminate()
                child.wait(timeout=5)
            until(lambda: win not in s.windows())

    def own(i):
        person = run.Own(s, "Alex", "640x480")
        person.cmd("move", 160, 120)
        s.cmd("audience", person.id, "size", "390x600")
        assert person.now()["width"] == 390
        s.cmd("audience", person.id, "end")

    def guests(i):
        a = s.cmd("audience", "new", "input=on", output, 1, "Bea")["audience"]
        s.cmd("audience", a["id"], "window", base, "use")
        wire = run.Wire(a["socket"])
        wire.mouse()
        wire.keyboard()
        w = next(w for w in s.cmd("audience", a["id"], "see")["windows"] if w.get("use"))
        wire.move(round(w["x"] + 60), round(w["y"] + 60), a["width"], a["height"])
        wire.button(1)
        wire.button(0)
        ok = wire.sync()
        wire.line.close()
        assert ok, wire.errors
        s.cmd("audience", a["id"], "end")

    def agents(i):
        share, agent = run.lend(s, "helper")
        cid = share["cursor"]
        for args in (("desktop", cid, 2), ("move", cid, 200, 160)):
            answer = agent.cmd(*args)
            assert answer["ok"], answer
        s.cmd("unshare", share["id"])
        agent.file.close()
        agent.sock.close()

    def menus(i):
        s.cmd("launcher", 1, "open")
        s.type(1, "term")
        s.cmd("launcher", 1, "close")
        for words in (("desktop", output, 1), ("qooers",), ("settings", "general")):
            reply = s.cmd("sheet", 1, *words)
            assert reply["open"]
            s.cmd("sheet", 1, "close")

    def notifications(i):
        note = s.cmd("notify", 1, text=f"Build {i}\nReady")
        s.cmd("dismiss", note["id"])

    def zoom(i):
        s.cmd("desktop-infinite", output, 1, "on")
        s.cmd("view", 1, "zoom", .5)
        s.cmd("view", 1, "pan", 50, 20)
        s.cmd("view", 1, "zoom", 1.25)
        s.cmd("desktop-infinite", output, 1, "off")

    png = io.BytesIO()
    Image.frombytes("RGB", (512, 384), os.urandom(512 * 384 * 3)).save(png, "PNG")
    samples = [("text/plain", b"x" * (512 * 1024)), ("image/png", png.getvalue())]

    def clipboard(i):
        for mime, payload in samples:
            subprocess.run(["wl-copy", "-t", mime], input=payload, env=s.env,
                           stdout=subprocess.DEVNULL, stderr=s.log, timeout=5, check=True)
            got = subprocess.run(["wl-paste", "-n", "-t", mime], env=s.env,
                                 stdout=subprocess.PIPE, stderr=s.log, timeout=5, check=True)
            assert got.stdout == payload, (mime, len(got.stdout))
        s.cmd("clip", 1, "set", text="done")

    def shots(i):
        for target in (("window", base), ("screen", output)):
            picture = s.cmd("shot", *target)
            assert picture["png"]

    tasks = [windows, own, guests, agents, menus, notifications, zoom, clipboard, shots]

    return tasks, base, frames, trace


def exercise(s, rounds, names, check_offers):
    tasks, base, frames, trace = workloads(s, check_offers)

    def mixed(i):
        for task in tasks:
            task(i)

    chosen = {f.__name__: f for f in [*tasks, mixed]}
    cases = [chosen[name] for name in names] if names else tasks

    def sample(name, n):
        time.sleep(.15)
        assert list(s.windows()) == [base] and list(s.cursors()) == [1]
        assert not s.cmd("audiences")["audiences"] and not s.notifications()
        assert not run.sheet(s) and not s.cmd("view", 1)["infinite"]
        print(f"{name:14} {n:4}", *(f"{x:7}" for x in usage(s)), flush=True)

    for case in cases:
        for i in range(5):
            case(i)
    print("workload      round     rss private   shmem     fds timerfd   epoll    kids /dev/shm   /run runtime")
    first = frames()
    sample("start", 0)
    for case in cases:
        for i in range(1, rounds + 1):
            case(i)
            if i in (max(1, rounds // 4), rounds):
                sample(case.__name__, i)
    last = frames()
    sample("end", rounds)
    # wlroots retires removed globals on a five-second timer.
    time.sleep(6)
    sample("settled", rounds)
    print(f"Frame interval {first:.2f} -> {last:.2f} ms")
    if check_offers:
        # The test app may own its current selection. Each older offer
        # would still occupy a Wayland resource in the compositor.
        given = released = 0
        with trace.open(errors="replace") as log:
            for line in log:
                given += ".data_offer(new id wl_data_offer" in line
                released += "wl_data_offer" in line and ".destroy(" in line
        print(f"Clipboard offers received {given}, released {released}")
        assert given > 1 and 0 <= given - released <= 1


if __name__ == "__main__":
    names = "windows own guests agents menus notifications zoom clipboard shots mixed".split()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rounds", nargs="?", type=int, default=200)
    parser.add_argument("workloads", nargs="*", help="choose from " + ", ".join(names))
    parser.add_argument("--check-offers", action="store_true", help="trace clipboard offer lifetimes")
    args = parser.parse_args()
    if args.check_offers and args.workloads and not {"mixed", "clipboard"}.intersection(args.workloads):
        parser.error("--check-offers requires the clipboard or mixed workload")
    if args.rounds < 1 or not set(args.workloads) <= set(names):
        parser.error("expected a positive round count and optional workload names")
    os.makedirs(run.OUT, exist_ok=True)
    session = run.Session("soak", env={"QOO_HEADLESS_SIZE": "1024x640"},
                          config="fullscreen = window\n")
    try:
        start = time.monotonic()
        exercise(session, args.rounds, args.workloads, args.check_offers)
        print(f"Total {time.monotonic() - start:.1f} seconds")
    finally:
        session.close()
