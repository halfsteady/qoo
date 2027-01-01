#!/usr/bin/env python3
"""Console startup checks in the dev image. Run after building qoo.
The display is headless. Docker, loginctl, the tty and Tailscale are stand-ins.
Only the page fetch, gate, door and compositor use real local sockets.
"""
import contextlib
import http.client
import json
import os
from pathlib import Path
import pty
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
CLOCK = time.monotonic
DOCKER = r'''#!/bin/sh
set -eu
cd "$BOX"
echo "$*" >> docker.calls
case "$1" in
info) if test -f offline; then touch failed; exit 1; fi ;;
image) test ! -f offline || exit 1; echo 2 ;;
ps)
    if test -e stalled; then sleep 8; fi
    test -e container || exit 0
    case "$*" in
        *--format*) echo "qoo-share-$WAYLAND_DISPLAY-5902" ;;
        *) echo fixture ;;
    esac ;;
inspect)
    case "$*" in
        *Running*) test -f container && echo true ;;
        *PortBindings*) echo '127.0.0.1:5902 ' ;;
    esac ;;
network) exit 0 ;;
run)
    if test -e fail-once; then rm fail-once; exit 1; fi
    if test -e container; then exit 1; fi
    : >container
    for arg do
        case $arg in
            LISTEN=*) LISTEN=${arg#LISTEN=} ;;
            QOO_SCREEN_SESSION=*|QOO_RESTARTED_FROM=*) export "$arg" ;;
        esac
    done
    python3 -B scripts/qoo-door $LISTEN --main HEADLESS-1 --novnc "$BOX/novnc" --wayvnc true >door.log 2>&1 </dev/null &
    echo $! >door.pid ;;
exec)
    test -S "$XDG_RUNTIME_DIR/qoo-gate-$WAYLAND_DISPLAY-5902/door" ;;
rm)
    if test -e removing; then rm removing; exit 1; fi
    if test -e door.pid; then
        kill "$(cat door.pid)" 2>/dev/null || true
        rm -f door.pid
    fi
    rm -f container ;;
esac
'''
TAILSCALE = r'''#!/bin/sh
if [ "$1" = ip ]; then echo ip >>"$BOX/queries"; cat "$BOX/ip"; else echo '{"Self":{"DNSName":""}}'; fi
'''
SESSION = r'''#!/bin/sh
case "$1" in
list-sessions) echo "42 1000 $(id -un) seat0 tty1" ;;
show-session) echo yes ;;
esac
'''


def wait(check, why, seconds=6):
    until = CLOCK() + seconds
    while CLOCK() < until:
        if check():
            return
        time.sleep(.02)
    raise AssertionError(why)


def write(path, data, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)
    if executable:
        path.chmod(0o755)


class Status(socketserver.StreamRequestHandler):
    def handle(self):
        self.rfile.readline()
        while self.rfile.readline().strip():
            pass
        ip = (self.server.box / "ip").read_text().strip()
        body = json.dumps({"BackendState": "Running" if ip else "Starting",
                           "Self": {"UserID": 1, "TailscaleIPs": [ip] if ip else []}})
        self.wfile.write(b"HTTP/1.0 200 OK\r\n\r\n" + body.encode())


def page(ip="127.0.0.2"):
    try:
        with socket.create_connection((ip, 6082), timeout=.4) as conn:
            conn.sendall(b"GET / HTTP/1.1\r\nHost: localhost:6082\r\nConnection: close\r\n\r\n")
            return b" 200 " in conn.recv(256)
    except OSError:
        return False


def released():
    for host in ("127.0.0.1", "127.0.0.2", "127.0.0.3"):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, 6082))
            except OSError:
                return False
    return True


def command(path, words):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(1)
        conn.connect(str(path))
        conn.sendall(words.encode() + b"\n")
        return json.loads(conn.makefile().readline())


@contextlib.contextmanager
def machine():
    with tempfile.TemporaryDirectory(prefix="screen-") as folder:
        box = Path(folder)
        runtime = box / "run"
        runtime.mkdir(mode=0o700)
        for name in ("hw.sh", "qoo-share", "qoo-gate", "qoo-door", "qoo_log.py"):
            (box / "scripts").mkdir(exist_ok=True)
            shutil.copy(ROOT / "scripts" / name, box / "scripts" / name)
        login = box / "scripts/qoo-at-login"
        shutil.copy(ROOT / "scripts/qoo-at-login", login)
        login.chmod(0o755)
        shutil.copy(ROOT / "dev", box / "dev")
        (box / "collaboration").symlink_to(ROOT / "collaboration")
        (box / "dist/bin").mkdir(parents=True)
        (box / "dist/bin/qoo").symlink_to(ROOT / "build/qoo")
        (box / "dist/bin/qooctl").symlink_to(ROOT / "tools/qooctl")
        (box / "dist/etc/fonts").mkdir(parents=True)
        (box / "dist/etc/fonts/fonts.conf").symlink_to("/etc/fonts/fonts.conf")
        write(box / "novnc/core/rfb.js", "")
        write(box / "ip", "127.0.0.2\n")
        os.mkfifo(box / "changes")
        write(box / "bin/ip", '#!/bin/sh\n[ "$*" = "monitor address" ] || exit 1\n'
              'touch "$BOX/monitor"\nexec cat "$BOX/changes"\n', True)
        for name, data in (("docker", DOCKER), ("tailscale", TAILSCALE), ("loginctl", SESSION),
                           ("dbus-update-activation-environment", "#!/bin/sh\nexit 0"),
                           ("systemctl", "#!/bin/sh\nexit 0")):
            write(box / "bin" / name, data, True)
        env = dict(HOME=folder, BOX=folder, XDG_RUNTIME_DIR=str(runtime),
                   PATH=f"{box}/bin:/usr/bin:/bin", QOO_REPO=folder,
                   WLR_BACKENDS="headless", WLR_HEADLESS_OUTPUTS="1", QOO_MOD="super",
                   QOO_TAILSCALED=str(runtime / "pretend.sock"))
        with socketserver.UnixStreamServer(env["QOO_TAILSCALED"], Status) as ts:
            ts.box = box
            threading.Thread(target=ts.serve_forever, args=(.05,), daemon=True).start()
            try:
                yield box, runtime, env, login
            finally:
                ts.shutdown()


def reused_socket(box, runtime, env, login):
    """A late retry belongs to the old compositor, even if its name is reused."""
    path = runtime / "qoo-wayland-0.sock"
    write(box / "bin/qooctl", """#!/bin/sh
echo '{"outputs":[{"name":"Screen","enabled":true,"virtual":false}]}'
""", True)
    write(box / "scripts/qoo-share", '#!/bin/sh\necho attempt >> "$BOX/tries"\nexit 1\n', True)
    with socket.socket(socket.AF_UNIX) as old, socket.socket(socket.AF_UNIX) as new:
        old.bind(str(path))
        with subprocess.Popen([login, "share"], env={**env, "QOO_SOCKET": str(path),
                                                      "WAYLAND_DISPLAY": "wayland-0"}) as worker:
            try:
                wait(lambda: (box / "tries").exists(), "first attempt")
                path.unlink()
                new.bind(str(path))
                try:
                    worker.wait(4)
                except subprocess.TimeoutExpired:
                    pass
                assert (box / "tries").read_text().splitlines() == ["attempt"]
                assert worker.poll() is not None
            finally:
                if worker.poll() is None:
                    worker.terminate()


def restart_windows(path, home):
    """Drive the real login loop, including two restarts before anyone answers."""
    import run as t

    class Screen(t.Session):
        def __init__(self):
            self.q = t.qooctl.Qoo(str(path))

    def restart():
        old = path.stat()
        start = CLOCK()
        q.cmd("quit", "restart", "now")
        q.q.file.close()
        q.q.sock.close()

        def ready():
            try:
                new = path.stat()
                return ((new.st_ino, new.st_mtime_ns) != (old.st_ino, old.st_mtime_ns)
                        and command(path, "outputs")["ok"])
            except (OSError, ValueError):
                return False

        wait(ready, "next display")
        q.q = t.qooctl.Qoo(str(path))
        return start

    def people(first=False):
        q.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
        sam = q.cmd("person", "signed", "ts:8", "sam@example.invalid", "Sam")["person"]["id"]
        if first:
            q.cmd("person", sam, "enter", "on")
            q.cmd("person", sam, "level", "all")
            q.cmd("person", "named", "Studio")
        return [q.cmd("audience", "new", f"person={p}", "screen=900x680")["audience"]
                for p in (sam, t.person(q, "Studio"))]

    def places():
        return {w["title"]: (w["desktop"], w["x"], w["y"], w["width"], w["height"],
                             w["every_desktop"], w["fullscreen"])
                for w in q.windows().values()}

    q = Screen()
    wait(page, "first page")
    sam, studio = people(True)
    for name in ("cider", "graphs", "dates"):
        home.entry(name, name.upper() + "_MARKER")
    q.cmd("desktop-infinite", "HEADLESS-1", 2, "on")
    pin = home.launch(q, "notebook")
    t.put(q, pin, 174, 132)
    q.cmd("pin", pin, "desktops", "on")
    private = home.launch(q, "scribble")
    q.cmd("person", sam["person"], "window", private, "nothing")
    q.cmd("desktop", sam["cursor"], 2)
    t.look(q, sam["cursor"], "pan", 370, 230)
    home.launch(q, "colours", sam["cursor"])
    home.launch(q, "graphs", sam["cursor"])
    q.cmd("desktop", studio["cursor"], 1) # (from their own, where only they would see it on the card)
    home.launch(q, "dates", studio["cursor"])
    full = home.launch(q, "cider", studio["cursor"])
    before = places()
    q.cmd("fullscreen", full, "on")
    t.settled(q)
    assert q.windows()[full]["fullscreen"]

    restart()
    for _ in range(2):
        start = restart()
        q.cmd("move", 1, 302, 302)
        assert home.card(q)[1] == ["Not now", "Only mine (2)", "Open everything (6)"]
        print("restart to question after motion", round(CLOCK() - start, 3), flush=True)
        wait(page, "page after restart")
        sam, studio = people()
        for who, desk, names in ((sam, 2, ["colours", "graphs"]), (studio, 1, ["cider", "dates"])):
            c = who["cursor"]
            q.cmd("move", c, 300, 300)
            assert home.card(q, c)[0] == {f"Desktop {desk}": [(name, "You") for name in names]}
    time.sleep(.6)
    t.pick(q, "answer", "Only mine (2)")
    for who in (sam, studio):
        t.pick(q, "answer", "Open all (2)", who["cursor"])
    wait(lambda: len(q.windows()) == 6, "all six windows")
    t.settled(q)
    assert places() == before, places()  # full screen returns in its original frame
    for w in q.windows().values():
        owner = (sam["person"] if w["app_id"] in ("colours", "graphs") else
                 studio["person"] if w["app_id"] in ("cider", "dates") else t.person(q, 1))
        assert w["opened_by"] == owner, w
    q.cmd("desktop", sam["cursor"], 1)
    titles = [w.get("title") for w in q.cmd("audience", sam["id"], "see")["windows"]]
    assert "NOTEBOOK_MARKER" in titles and "SCRIBBLE_MARKER" not in titles, titles
    for wid in q.windows():
        q.cmd("close", wid)
    wait(lambda: not q.windows(), "closed")
    restart()
    for c in (1, *(a["cursor"] for a in people())):
        q.cmd("move", c, 300, 300)
        assert not t.sheet(q, c), t.sheet(q, c)
        home.offer(q, 0, c)
    q.q.file.close()
    q.q.sock.close()


class At:
    """What can be seen of sharing by the programs of this machine itself."""
    def __init__(self, box, runtime):
        self.box, self.path = box, runtime / "qoo-wayland-0.sock"
        (box / "bin/docker").unlink()
        for name in ("qoo-share", "qoo-door", "qoo-gate", "qoo_log.py", "qoo-at-login"):
            (box / "dist/bin" / name).symlink_to(box / "scripts" / name)
            (box / "scripts" / name).chmod(0o755)

    def told(self, words="address"):
        try:
            return command(self.path, words)
        except (OSError, ValueError):
            return {}

    def asked(self):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.2", 6082, timeout=3)) as conn:
            conn.request("GET", "/api/here", headers={"Host": "localhost:6082"})
            return json.loads(conn.getresponse().read())

    def there(self):
        return page() and self.told().get("address") == "http://127.0.0.2:6082/"

    def programs(self):
        """Each that is at work for this machine, and its words."""
        for pid in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):
                line = (Path("/proc") / pid / "cmdline").read_bytes().decode().split("\0")
                if len(line) > 3 and str(self.box) in " ".join(line):
                    yield int(pid), line

    def loops(self):
        """Those that are at it. (Each has others of itself for a moment, as bash does for what is in $( ).)"""
        found = {}
        for pid, line in self.programs():
            if line[1].endswith("qoo-at-login") and line[2] == "share":
                with contextlib.suppress(OSError):
                    found[str(pid)] = (Path("/proc") / str(pid) / "stat").read_text().rpartition(")")[2].split()[1]
        return [pid for pid, parent in found.items() if parent not in found]


def switched(box, runtime, env, changes):
    """The switch in Settings, on a machine without Docker, where ./dev hw runs qoo. Sharing
    begins when Tailscale has an address, ends with the switch, and begins again at once."""
    write(box / "ip", "")
    write(box / ".config/qoo/settings", "joining = on\n")
    at = At(box, runtime)
    path, told, asked, loops, programs, there = at.path, at.told, at.asked, at.loops, at.programs, at.there
    with (box / "console").open("w") as console:
        process = subprocess.Popen(["sh", "dev", "hw"], env=env, cwd=box, stdin=subprocess.DEVNULL,
                                   stdout=console, stderr=console, start_new_session=True)
    try:
        wait(lambda: "sudo tailscale up" in told().get("why", ""), "what is missing is not said", 8)
        assert told()["why"].endswith("The address appears here once that is done.")
        assert told()["address"] == "" and not page()
        # What else is in the way is said as it is.
        write(box / "ip", "192.0.2.1\n")
        os.write(changes, b"address changed\n")
        wait(lambda: "192.0.2.1" in told().get("why", ""), "why it cannot be shared is not said", 15)
        assert told()["why"].startswith("Nobody could be let in") and told()["address"] == ""
        write(box / "ip", "127.0.0.2\n")
        os.write(changes, b"address changed\n")
        wait(there, "no page after the sign-in", 10)
        assert "why" not in told() and told()["signin"] and len(loops()) == 1
        # Nobody has come by Tailscale here, so nobody is let in.
        assert asked()["you"] is None and "restartedFrom" not in asked()
        # Off, on, and off and on again before anything has noticed.
        for _ in range(2):
            assert told("set joining off")["ok"]
            wait(lambda: not page() and not told()["address"], "sharing goes on")
            wait(lambda: not list(runtime.glob("*.viewer")) and not list(runtime.glob("qoo-gate-*")), "something is left")
            assert "why" not in told()
            assert told("set joining on")["ok"]
            wait(there, "no page after switching it on again", 10)
            wait(lambda: len(loops()) == 1, "more than one is at it", 3)
        # And all of that at once: the last word counts.
        for how in ("off", "on", "off", "on"):
            assert told("set joining " + how)["ok"]
        wait(lambda: not there(), "it goes on as it was")
        wait(there, "no page after going to and fro", 15)
        wait(lambda: len(loops()) == 1, "more than one is at it", 3)
        # One of what it takes is killed. That is seen, and all of it begins again.
        for one in ("qoo-door", "qoo-gate"):
            before = next(runtime.glob("*.viewer")).read_text()
            os.kill(next(pid for pid, line in programs() if line[0] == "python3" and line[2].endswith(one)), 9)
            wait(lambda: not page(), "the page is there without " + one)
            wait(lambda: there() and next(runtime.glob("*.viewer")).read_text() != before, "no page after the end of " + one, 20)
            wait(lambda: len([line for _, line in programs() if line[0] == "python3"]) == 2, "something of before is left")
        # One that ends by itself, soon after each start: that is said for as long as it is so,
        # also while there is an address again.
        door = box / "scripts/qoo-door"
        real = door.read_text()
        write(door, f"""import runpy, signal, sys
signal.alarm(3)
sys.argv[0] = {str(box / 'scripts/real-door')!r}
runpy.run_path(sys.argv[0], run_name="__main__")
""", True)
        write(box / "scripts/real-door", real, True)
        ends = lambda: "ended soon after it started" in told().get("why", "") and "qoo-last-" in told()["why"]
        os.kill(next(pid for pid, line in programs() if line[0] == "python3" and line[2].endswith("qoo-door")), 9)
        wait(lambda: not page(), "the page is there without the door")
        # (Killed soon after it began, it is one such already. Once it stays, it is not said any more.)
        wait(lambda: ends() and told()["address"], "that it ends each time is not said", 40)
        wait(lambda: not told().get("address"), "it is not seen to have ended", 20)
        wait(lambda: told().get("address"), "it is not begun again", 20)
        wait(ends, "that it ends each time is not said any more", 1)
        write(door, real, True)
        wait(lambda: not told().get("address"), "it is not seen to have ended", 20)
        wait(lambda: there() and "why" not in told(), "it goes on saying that it ends", 40)
        # Stopped by hand, that is how it stays, and it says so.
        share = {**env, "QOO_SOCKET": str(path), "WAYLAND_DISPLAY": "wayland-0", "PATH": f"{box}/dist/bin:{env['PATH']}"}
        subprocess.run([box / "scripts/qoo-share", "stop"], env=share, timeout=15, check=True, stdout=subprocess.DEVNULL)
        os.write(changes, b"something else\n")  # (or it notices within a minute)
        wait(lambda: "It was stopped" in told().get("why", ""), "it does not say that it was stopped", 12)
        assert not page() and told("set joining on")["ok"]
        wait(there, "no page after switching it on again", 10)
        # A second one that is started for the same session (at login, say) leaves it alone.
        viewer = next(runtime.glob("*.viewer")).read_text()
        again = {**env, "QOO_SOCKET": str(path), "WAYLAND_DISPLAY": "wayland-0", "PATH": f"{box}/dist/bin:{env['PATH']}"}
        assert subprocess.run([box / "scripts/qoo-at-login", "share"], env=again, timeout=5).returncode == 0
        assert next(runtime.glob("*.viewer")).read_text() == viewer and there()
        # A restart of qoo: it comes back by itself, and pages are told what it follows.
        assert told("quit restart")["ok"]
        wait(lambda: not told(), "the end of the first")
        wait(there, "no page after the restart", 12)
        assert len(asked()["restartedFrom"]) == 36
        # Turned off, it stays off, also for what would share the screen at login.
        assert told("set joining off")["ok"]
        wait(lambda: not page(), "sharing goes on")
        again["QOO_JOINING"] = "off"
        assert subprocess.run([box / "scripts/qoo-at-login", "share"], env=again, timeout=5).returncode == 0 and not page()
        assert told("quit restart")["ok"]
        wait(lambda: not told(), "the end of the second")
        wait(told, "the third")
        time.sleep(1.5)
        assert not page() and not told()["address"] and "why" not in told()
    except Exception:
        for f in (box / "console", runtime / "qoo-console-share.log", *runtime.glob("qoo-last-*")):
            print(f.name, f.read_text()[-1500:] if f.is_file() else "", flush=True)
        raise
    finally:
        told("quit")
        try:
            process.wait(4)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, 15)
            process.wait(3)
        wait(released, "the gate kept the port", 4)
        for pid in loops():
            os.kill(int(pid), 15)


def switched_at_login(box, runtime, env, login, changes):
    """The same switch, where a login has begun to share the screen already."""
    at = At(box, runtime)
    told, there = at.told, at.there
    viewer = lambda: next(runtime.glob("*.viewer")).read_text()
    write(box / "ip", "")
    with (box / "console").open("w") as console:
        process = subprocess.Popen([login], env=env, cwd=box, stdin=subprocess.DEVNULL,
                                   stdout=console, stderr=console, start_new_session=True)
    try:
        # It waits for Tailscale already, and has said so, before anybody switches it on.
        wait(lambda: (box / "queries").exists() and len((box / "queries").read_text().split()) > 2, "the login to wait", 12)
        assert "why" not in told() and told("set joining on")["ok"]
        wait(lambda: "sudo tailscale up" in told().get("why", ""), "what is missing is not said", 2)
        time.sleep(1)
        assert "sudo tailscale up" in told()["why"] and len(at.loops()) == 1, (told(), at.loops())
        write(box / "ip", "127.0.0.2\n")
        os.write(changes, b"address changed\n")
        wait(there, "no page", 12)
        # Tailscale goes for a while. That is said, and nobody is thrown out by it.
        before = viewer()
        write(box / "ip", "")
        os.write(changes, b"address changed\n")
        wait(lambda: "not connected" in told().get("why", ""), "that it is gone is not said")
        assert told()["address"] and viewer() == before and page()
        write(box / "ip", "127.0.0.2\n")
        os.write(changes, b"address changed\n")
        wait(lambda: "why" not in told(), "that it is back is not said")
        assert there() and viewer() == before
        # Whoever begins it, pages are told which session it is, and after a restart which it follows.
        first = at.asked()["session"]
        assert told("set joining off")["ok"]
        wait(lambda: not page(), "sharing goes on")
        assert told("set joining on")["ok"]
        wait(there, "no page after switching it on", 10)
        assert len(first) == 36 and at.asked()["session"] == first, at.asked()
        assert told("quit restart")["ok"]
        wait(lambda: not told(), "the end of the first")
        wait(there, "no page after the restart", 12)
        assert at.asked()["restartedFrom"] == first and at.asked()["session"] != first
    except Exception:
        for f in (box / "console", runtime / "qoo-console.log", runtime / "qoo-console-share.log"):
            print(f.name, f.read_text()[-1500:] if f.is_file() else "", flush=True)
        raise
    finally:
        told("quit")
        try:
            process.wait(4)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, 15)
            process.wait(3)
        wait(released, "the gate kept the port", 4)
        for pid in at.loops():
            os.kill(int(pid), 15)


def run(case):
    with machine() as (box, runtime, env, login), contextlib.ExitStack() as stack:
        changes = os.open(box / "changes", os.O_RDWR | os.O_NONBLOCK)
        stack.callback(os.close, changes)

        def changed():
            write(box / "ip", "127.0.0.3\n")
            os.write(changes, b"address changed\n")

        if case == "reuse":
            return reused_socket(box, runtime, env, login)
        if case == "switch":
            return switched(box, runtime, env, changes)
        if case == "switch-login":
            return switched_at_login(box, runtime, env, login, changes)
        if case == "late-docker":
            (box / "offline").touch()
        if case in ("leftover", "removing"):
            (box / "container").touch()
        if case == "removing":
            (box / "removing").touch()
        if case == "late-address":
            write(box / "ip", "")
        if case in ("busy", "quit-busy", "stop-busy"):
            port = stack.enter_context(socket.socket())
            port.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            port.bind(("127.0.0.3" if case == "stop-busy" else "127.0.0.2", 6082))
            port.listen()
        if case in ("log", "restart-log"):
            env.update(QOO_LOG_MOST="200000", QOO_LOG_MS="100")
            write(box / "ip", "")
            write(runtime / "qoo-console.log", "old session")
        if case == "settings":
            write(box / ".config/qoo/settings", "terminal = foot -T kept\ndesktops = 4\ntermi")
        if case == "restart-windows":
            import run as t
            from types import SimpleNamespace
            home = t.Reopening(SimpleNamespace(name=case, dir=box))
            env.update({k: v for k, v in home.env.items() if v})
        if case == "swap":
            (box / "dist").rename(box / "dist.new")
            (box / "dist.old").mkdir()
        if case == "crash":
            (box / "dist/bin/qoo").unlink()
            write(box / "dist/bin/qoo", "#!/bin/sh\necho stopped-early\nexit 42\n", True)
        if case == "full-runtime":
            write(box / "bin/mktemp", '#!/bin/sh\necho "No space left on device" >&2\nexit 1\n', True)
        if case == "full":
            (runtime / "qoo-console.log").symlink_to("/dev/full")
        m, slave = pty.openpty()
        stack.callback(os.close, m)
        stack.callback(os.close, slave)
        console = stack.enter_context((box / "console").open("w"))
        began = CLOCK()
        def start(tty):
            argv = ["sh", "dev", "hw"] if case == "dev-hw" else [login]
            return subprocess.Popen(argv, env=env, cwd=box, stdin=slave if tty else subprocess.DEVNULL,
                                    stdout=console, stderr=console, start_new_session=True)

        if case == "restart-update":
            # A login from before says which session it is with words, and goes on through each
            # restart. What it starts to share the screen is the new one by then.
            now = login.read_text()
            words = now.replace("QOO_SCREEN_SESSION=$current QOO_RESTARTED_FROM=$previous \\\n\t\t", "").replace(
                """ share\" >>""", """ share '$current' '$previous'\" >>""")
            assert words.count("$previous") == 1 and "QOO_SCREEN_SESSION=$current" not in words
            write(login, words, True)
        process = start(case in ("tty", "prompt", "restart-login"))
        path = runtime / "qoo-wayland-0.sock"

        def up():
            try:
                return command(path, "outputs")["ok"]
            except (OSError, ValueError):
                return False

        def elapsed():
            return round(CLOCK() - began, 3)

        try:
            if case == "prompt":
                wait(lambda: "press a key" in (box / "console").read_text(), "cancel prompt")
                os.write(m, b" ")
                assert process.wait(2) == 2 and not up() and not page()
                return
            if case == "swap":
                time.sleep(.18)
                (box / "dist.new").rename(box / "dist")
            if case in ("crash", "full-runtime"):
                assert process.wait(4) != 0
                expected = "stopped-early" if case == "crash" else "No space left"
                assert expected in (box / "console").read_text()
                return
            wait(lambda: up() or process.poll() is not None, "screen never started", 8)
            assert up(), (box / "console").read_text()
            print("screen", elapsed(), flush=True)
            if case in ("log", "restart-log"):
                log = runtime / "qoo-console.log"
                assert "old session" not in log.read_text()
                assert command(path, "spawn 1 yes noisy | head -c 400000")["ok"]
                wait(lambda: "is left out" in log.read_text(), "console log to be trimmed", 2)
                assert command(path, "spawn 1 echo still-here")["ok"]
                wait(lambda: "still-here" in log.read_text(), "output after trimming")
                assert log.stat().st_size < 100000 and "\0" not in log.read_text()
                if case == "restart-log":
                    assert command(path, "quit restart now")["ok"]
                    wait(lambda: "still-here" not in log.read_text() and up(), "restart with a fresh log")
                    assert command(path, "spawn 1 echo after-restart")["ok"]
                    wait(lambda: "after-restart" in log.read_text(), "output in the new log")
                    fresh = log.read_text()
                    assert "noisy" not in fresh and "is left out" not in fresh and "\0" not in fresh
                return
            if case == "restart-windows":
                return restart_windows(path, home)
            if case in ("late-address", "late-docker"):
                time.sleep(.5)
                write(box / "ip", "127.0.0.2\n")
                (box / "offline").unlink(missing_ok=True)
            if case in ("dev-hw", "restart-login", "restart-update", "restart-fail", "restart-twice"):
                if case != "dev-hw":
                    wait(page, "first page")
                if case == "restart-update":
                    write(box / "new-login", now, True)
                    (box / "new-login").rename(login)
                new = box / "dist/bin/qoo"
                new.unlink()
                after = 'echo failed-restart; exit 42' if case == "restart-fail" else f'exec "{ROOT}/build/qoo" "$@"'
                write(new, '#!/bin/sh\necho attempt >> "$BOX/runs"\n' + after + '\n', True)
                began = CLOCK()
                if case == "restart-twice":
                    with socket.socket(socket.AF_UNIX) as conn:
                        conn.settimeout(2)
                        conn.connect(str(path))
                        conn.sendall(b"quit restart now\nquit restart now\nquit now\n")
                        assert json.loads(conn.makefile().readline())["ok"]
                else:
                    reply = subprocess.check_output([box / "dist/bin/qooctl", "quit", "restart"], env=env, timeout=3)
                    assert json.loads(reply)["ok"]
                wait(lambda: (box / "runs").exists() or process.poll() is not None, "reload", 2.5)
                assert (box / "runs").is_file(), "did not start the new bundle"
                if case == "restart-fail":
                    assert process.wait(3) == 1 and "failed-restart" in (box / "console").read_text()
                    assert (box / "runs").read_text().splitlines() == ["attempt"]
                    return
                wait(up, "screen after restart", 2)
                print("restart to screen", elapsed(), flush=True)
                if case != "dev-hw":
                    wait(page, "page after restart")
                    print("restart to browser", elapsed(), flush=True)
                    calls = (box / "docker.calls").read_text().splitlines()
                    launches = [line.split() for line in calls if line.startswith("run ")]
                    assert len(launches) == 2
                    first = next(arg.split("=", 1)[1] for arg in launches[0] if arg.startswith("QOO_SCREEN_SESSION="))
                    assert first and f"QOO_RESTARTED_FROM={first}" in launches[1]
                    assert f"QOO_SCREEN_SESSION={first}" not in launches[1]
                    with contextlib.closing(http.client.HTTPConnection("127.0.0.2", 6082, timeout=3)) as conn:
                        conn.request("GET", "/api/here", headers={"Host": "localhost:6082"})
                        assert json.loads(conn.getresponse().read())["restartedFrom"] == first
                    assert (box / "runs").read_text().splitlines() == ["attempt"]
                    if case == "restart-twice":
                        assert command(path, "quit now")["ok"] and process.wait(4) == 0
                return
            if case == "settings":
                assert command(path, "settings")["settings"]["terminal"] == "foot -T kept"
            if case == "quit-busy":
                wait(lambda: (box / "docker.calls").exists() and "ps -aq " in
                     (box / "docker.calls").read_text(), "share port check")
                command(path, "quit now")
                assert process.wait(4) == 0
                port.close()
                time.sleep(1)
                assert not page() and not (box / "container").exists()
                return
            if case == "busy":
                time.sleep(.7)
                port.close()
            fast = case in ("late-address", "late-docker", "removing")
            wait(page, "no page at 6082", 2.5 if fast else 10)
            print("browser", elapsed(), flush=True)
            if case == "quiet":
                time.sleep(1)
                queries = (box / "queries").read_text()
                time.sleep(5.2)
                assert (box / "queries").read_text() == queries, "polled Tailscale with no changes"
            if case in ("new-address", "retry-address"):
                if case == "retry-address":
                    wait(lambda: "is shared." in (runtime / "qoo-console-share.log").read_text(), "first share")
                    (box / "fail-once").touch()
                changed()
                wait(lambda: page("127.0.0.3"), "no page at the new address", 10)
                assert not page()
            if case == "stalled":
                (box / "stalled").touch()
                command(path, "quit now")
                assert process.wait(5) == 0
            if case in ("stop", "stop-retry", "stop-busy"):
                wait(lambda: (box / "docker.calls").read_text().count("exec ") >= 2, "the door")
                if case == "stop-busy":
                    changed()
                    wait(lambda: (box / "docker.calls").read_text().count("ps -aq ") >= 2,
                         "port check after address change", 9)
                if case == "stop-retry":
                    (box / "offline").touch()
                    changed()
                    wait(lambda: (box / "failed").exists(), "attempt after address change", 9)
                subprocess.run(["sh", box / "scripts/qoo-share", "stop"], check=True,
                               env={**env, "PATH": f"{box}/dist/bin:{env['PATH']}",
                                    "WAYLAND_DISPLAY": "wayland-0", "QOO_SOCKET": str(path)}, timeout=5)
                changed()
                (box / "offline").unlink(missing_ok=True)
                if case == "stop-busy":
                    port.close()
                time.sleep(6)
                assert not page() and not page("127.0.0.3") and up()
            if case in ("double", "restart", "restart-tty"):
                began = CLOCK()
                for _ in range(2 if case == "double" else 1):
                    try:
                        command(path, "key 1 super+shift+e")
                    except (OSError, ValueError):
                        pass
                assert process.wait(5) == 0
                if case.startswith("restart"):
                    print("previous exited", elapsed(), flush=True)
                    process = start(case == "restart-tty")
                    wait(up, "next display")
                    print("key to screen", elapsed(), flush=True)
                    wait(page, "next page", 10)
                    print("key to browser", elapsed(), flush=True)
            print("ready", elapsed(), flush=True)
        except Exception:
            for f in (box / "console", runtime / "qoo-console.log", runtime / "qoo-console-share.log",
                      box / "door.log", box / "docker.calls", runtime / "qoo-gate-wayland-0-5902/log"):
                if f.is_file() and not f.is_symlink():
                    print(f.name, f.read_text()[-750:], flush=True)
            raise
        finally:
            if process.poll() is None:
                try:
                    command(path, "quit now")
                except (OSError, ValueError):
                    pass
                try:
                    process.wait(3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, 15)
                    process.wait(3)
            wait(released, "old gate kept the port", 4)
            print("stopped", elapsed(), flush=True)


CASES = ("normal", "log", "restart-log", "tty", "prompt", "restart", "restart-tty", "double", "late-docker",
         "leftover", "removing", "busy", "quit-busy", "late-address", "new-address", "retry-address", "quiet", "stop", "stop-retry", "stop-busy", "stalled",
         "reuse", "settings", "swap", "crash", "full", "full-runtime",
         "restart-login", "restart-update", "restart-fail", "restart-twice", "restart-windows", "dev-hw", "switch", "switch-login")

if __name__ == "__main__":
    for case in sys.argv[1:] or CASES:
        if case not in CASES:
            sys.exit(f"unknown case {case}")
        print(case, flush=True)
        run(case)
        print("PASS", case, flush=True)
