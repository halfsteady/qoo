"""The hub: it runs the widgets of one qoo and does for them what they cannot.

A widget's process speaks to it over a pair of sockets it was started with, a line at a
time (see src/window.c): `w` what the widget's own script says, with who was doing
something in it at that moment; `c` what somebody pressed on the chrome around it, which no
widget can say; `r` how it is doing."""
import asyncio
import base64
import concurrent.futures
import datetime
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time
import urllib.parse

from . import feed, history, library, maker, net, page, pictures, qoo, system

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = 40 # (chars of a request that are shown)

# What the process of a widget may ask for as somebody who pressed something around it. What it
# wants to be allowed is not among them: that is asked by a process of its own (see Question).
AROUND = {"keep", "undo", "done", "dismiss", "stop", "change", "back", "ask", "again", "fix", "settings", "set", "save", "share", "share-copy", "share-file",
          "versions", "version", "check", "set-up", "again-size", "duplicate", "remove", "closed", "call", "name", "name-saved"}
FREE = {"done", "set", "closed", "remove"} # (and these without anybody: they are about itself)
MOST = int(os.environ.get("QOO_WIDGETS_MOST") or 60) # widgets, in all
MOST_OF_AN_AGENT = min(8, MOST) # of one agent
ALL_OF_IT = {"move", "type", "close"} # what somebody may do who may have a widget changed
# How much one of them may use: a normal one is at 20 MB, all it draws in is less than 150.
LID = ("--slice=qoo-widgets", "-p", "MemoryMax=512M", "-p", "MemorySwapMax=0", "-p", "TasksMax=32")
# And how much this here may, whatever they send it. What it starts that is no widget of anybody's
# (a browser, the maker) is not in with that.
OWN_LID = ("-p", "MemoryMax=1G", "-p", "MemorySwapMax=0")
SCOPE = ("systemd-run", "--user", "--scope", "--quiet", "--collect", "--no-ask-password")
# To one that is only being tried out of sight qoo looks like this, whatever is open.
SOMEWHERE = {"people": [{"name": "Sam", "color": "#6b9eff", "here": True, "agent": False, "desktop": 1}, {"name": "Robin", "color": "#3ccf91", "here": True, "agent": False, "desktop": 2},
                        {"name": "Builder", "color": "#d99bff", "here": True, "agent": True, "desktop": 1, "paused": False, "doing": {"state": "working", "text": "Running the tests", "since": 1000 * int(time.time() - 260)}}],
             "desktops": [{"name": "Work", "index": 1, "windows": 2, "showing": True, "here": True}, {"name": "2", "index": 2, "windows": 0, "showing": False, "here": False}],
             "windows": [{"id": 1, "title": "Notes", "app": "editor", "desktop": 1}, {"id": 2, "title": "Mail", "app": "mail", "desktop": 1}]}
SOME = {"cpu": 0.34, "cores": [0.2, 0.6, 0.35, 0.8], "memory": {"used": 13.2e9, "total": 33.5e9}, "disk": {"used": 611e9, "total": 1000e9}, "net": {"down": 5.4e6, "up": 7.2e5},
        "load": 2.1, "battery": {"level": 0.82, "charging": True}, "temperature": 54, "uptime": 273600, "host": "This computer"}


STAYS = float(os.environ.get("QOO_WIDGETS_STAYS") or 10) # seconds, that a widget can be put back where it was with one press
AWAY = float(os.environ.get("QOO_WIDGETS_AWAY") or 60) # seconds, until the list of widgets of somebody who has left is closed
TOO_MUCH = "The system stopped it, three times: most likely it takes more memory than a widget may have"


async def lid():
    """What is put before a program, for the kernel to stop it if it takes too much. What it can
    say of itself (src/sandbox.c) does not count all there is. Nothing where there is no systemd."""
    if not shutil.which("systemd-run") or os.environ.get("QOO_WIDGETS_LID") == "off":
        return []
    words = [*SCOPE, *LID, "--"]
    quiet = {k: asyncio.subprocess.DEVNULL for k in ("stdin", "stdout", "stderr")}
    try: # (and one on all of them together)
        p = await asyncio.create_subprocess_exec("systemctl", "--user", "set-property", "--runtime", "qoo-widgets.slice", "MemoryMax=25%", **quiet)
        await asyncio.wait_for(p.wait(), 3)
        p = await asyncio.create_subprocess_exec(*words, "true", **quiet)
        return words if await asyncio.wait_for(p.wait(), 3) == 0 else []
    except (OSError, asyncio.TimeoutError):
        return []


def under_a_lid(argv):
    """This program over again, as one that the kernel stops if it takes too much: what widgets say
    and keep comes in here. It goes on as it is where that cannot be."""
    if os.environ.pop("QOO_WIDGETS_SETTLED", None) or not shutil.which("systemd-run") or os.environ.get("QOO_WIDGETS_LID") == "off":
        return
    words = [*SCOPE, *OWN_LID, "--"]
    try:
        if subprocess.run([*words, "true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3).returncode == 0:
            os.execvpe(words[0], [*words, sys.executable, *argv], {**os.environ, "QOO_WIDGETS_SETTLED": "1"})
    except (OSError, subprocess.TimeoutExpired):
        pass


class Full(Exception):
    """There is no room for one more."""


class No(Exception):
    """What an agent wanted cannot be: why, and a word for that."""

    def __init__(self, why, code="denied", **more):
        super().__init__(why)
        self.said = {"ok": False, "error": why, "code": code, **more}


class Away(Exception):
    """The desktop it belongs on is not there."""


def log(*words):
    print(time.strftime("%H:%M:%S"), *words, file=sys.stderr, flush=True)


def runtime():
    return os.environ.get("QOO_WIDGET_BIN") or next(
        (p for p in (os.path.join(HERE, "build", "qoo-widget"), os.path.join(HERE, "..", "..", "bin", "qoo-widget")) if os.path.exists(p)), "qoo-widget")


def socket_path():
    return os.environ.get("QOO_WIDGETS_SOCKET") or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "qoo-widgets", f"{os.environ.get('WAYLAND_DISPLAY', 'wayland-0')}.sock")


def where(kept):
    """What qoo said of where a widget is (see `kept` in protocol/qoo-widget-v1.xml)."""
    said = dict(line.split("=", 1) for line in (kept or "").splitlines() if "=" in line)
    return {**said, **{k: int(said[k]) for k in ("desktop", "x", "y") if re.fullmatch(r"-?\d+", said.get(k, ""))}}


def key_of(who):
    """What somebody is called where things are kept, as qoo has it (qoo_person_key in src/access.c). None:
    they are known for no longer than they are here."""
    if who.get("known"):
        return "n:" + who["name"]
    return f"c:{who['cursor']}" if who.get("cursor") and not any(who.get(k) for k in ("agent", "audience", "share")) else None


def named(key, people, otherwise=None):
    """What somebody is called now, of whom that was kept."""
    who = next((p for p in people if key and key_of(p) == key), None)
    return who["name"] if who else key[2:] if str(key).startswith("n:") else otherwise


def words(said):
    return "".join(f"{k}={v}\n" for k, v in said.items() if v is not None and "\n" not in str(v))


def cpu(pid):
    """Seconds of processor time and whether it is running or ready to run."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            fields = f.read().rpartition(")")[2].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"), fields[0] == "R"
    except (OSError, IndexError, ValueError):
        return 0, False


class Runner:
    """A process that draws one widget (or an app of ours), and the line to it."""

    def __init__(self, hub, args, env=None):
        self.hub, self.args, self.env = hub, args, env or {}
        self.process = self.to = None
        self.listens = set() # to "system", "qoo"
        self.fetching = {}   # what it wants to be kept up to date: key → task
        self.turns = asyncio.Semaphore(6) # (how much is fetched for it at a time)
        self.pictures = 0
        self.spent = self.hot = 0
        self.raised = self.lifting = self.going = self.gone = False
        self.notice = self.noticed = None
        self.odd = 0 # how often it asked for what is not for it to ask
        self.writing = {} # who is giving it a name, and since when that is certain
        self.show_to = None # the cursor of who wants to see it now: at a phone it comes up close, once

    async def start(self):
        self.to, self.going, self.odd = None, False, 0
        ours, theirs = socket.socketpair()
        # Only what it needs: it is somebody's program.
        keep = {k: v for k, v in os.environ.items() if k in (
            "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "HOME", "LANG", "LC_ALL", "TZ", "PATH", "QOO_WIDGETS_JS", "QOO_WIDGETS_SHARE", "QOO_WIDGET_LOG",
            "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "FONTCONFIG_FILE")}
        if os.path.isdir(os.path.join(HERE, "js")): # (not in a bundle: those are with the rest)
            keep.setdefault("QOO_WIDGETS_JS", os.path.join(HERE, "js"))
        env = dict(self.env)
        if "--check" not in self.args:
            self.raised = self.is_above() # (as it is told; that can change while it starts)
            show, self.show_to = self.show_to, None
            door, ticket = await self.hub.door((env.get("QOO_WIDGET_KEPT") or "near=1\n") + ("above=1\n" if self.raised else "") + (f"show={show}\n" if show else ""))
            if not door and "home" in where(env.get("QOO_WIDGET_KEPT")): # (see `fits`: without that it would be an ordinary window, for everybody)
                raise Away
            if door: # (whose it is and who may use it is between qoo and us)
                keep["WAYLAND_DISPLAY"], env["QOO_WIDGET_KEPT"] = door, f"ticket={ticket}"
        try:
            self.process = await asyncio.create_subprocess_exec(
                *self.hub.lid, runtime(), "--hub", str(theirs.fileno()), *self.args, env={**keep, **env}, pass_fds=[theirs.fileno()],
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE if "--check" in self.args else asyncio.subprocess.DEVNULL)
        finally:
            theirs.close()
        self.spent = self.hot = 0
        self.come, self.to = await asyncio.open_connection(sock=ours, limit=1 << 23)
        self.reading = asyncio.ensure_future(self.read())
        if self.gone: # (taken away meanwhile: then there was no process yet to be ended)
            await self.stop()

    def send(self, line, more=b""):
        if self.to and not self.to.is_closing():
            self.to.write(line.encode() + b"\n" + more)

    def tell(self, **what):
        self.send(json.dumps(what))

    async def read(self):
        try:
            async for line in self.come:
                kind, _, rest = line.decode("utf-8", "replace").rstrip("\n").partition(" ")
                try:
                    if kind == "w":
                        by, _, rest = rest.partition(" ")
                        await self.said(int(by), json.loads(rest))
                    elif kind == "c":
                        by, _, rest = rest.partition(" ")
                        m = json.loads(rest)
                        if m.get("op") in ("image", "store", "fetch", "system", "qoo", "open"): # (our own apps ask for things too)
                            await self.said(int(by), m)
                        else:
                            await self.really_pressed(int(by), m)
                    elif kind == "r":
                        await self.reported(json.loads(rest))
                except Exception as e: # (whatever it says, or whatever comes of it: the next line counts)
                    self.wonder(f"did not understand {rest[:120] if '"key"' not in rest else '(something with a key)'!r} ({e!r})")
        except (OSError, ValueError):
            pass
        self.stop_all()

    def stop_all(self):
        self.listens.clear()
        for task in self.fetching.values():
            task.cancel()
        self.fetching.clear()

    async def really(self, by, all_=False):
        """Has that person just done something in it? The process says so, and it runs somebody's
        program: qoo knows. (Under another compositor nobody does.) `all_`: and may they do more
        than use it?"""
        if not self.process:
            return True
        r = await self.hub.qoo.cmd("widget-acted", self.process.pid, by)
        if all_ and r.get("acted") and not r.get("all", True):
            await self.hub.qoo.cmd("notify", by, text="That is not yours to decide\nYou may use this widget, and not change it.")
            return False
        return r.get("acted", not os.path.exists(qoo.path())) # (no answer, where there is qoo: no)

    around = AROUND # what somebody can press in it that is for us

    async def really_pressed(self, by, m):
        op = m.get("op")
        if op == "chosen": # from its menu, which is qoo's
            op = m.get("what")
        if op not in self.around:
            return self.wonder(f"{str(op)[:40]!r} is not for it to ask")
        m = {**m, "op": op}
        if op in ("done", "set"):
            return await self.pressed(by, m)
        if op in FREE: # (it goes: that is said once)
            if self.going:
                return
            self.going = True
        elif op == "call" and by and time.monotonic() - self.writing.get(by, -99) < 10:
            pass # (a name comes letter by letter, and faster than we can ask about each)
        elif not await self.really(by, all_=True):
            return self.wonder(f"nobody pressed {op}")
        elif op == "call":
            self.writing[by] = time.monotonic()
        # (What comes of it can take a while, and something else is pressed meanwhile. But one press
        # is good for one of these, so there are never more of them than somebody pressed.)
        self.hub.soon(self.do(by, m))

    async def do(self, by, m):
        try:
            await self.pressed(by, m)
        except Full as e:
            await self.hub.qoo.cmd("notify", by, text=f"There is no room for one more\n{e}")

    def wonder(self, what):
        """Now and then that is a press that was slow to come. All the time it is no accident."""
        self.odd += 1
        if self.odd <= 30:
            log(f"{self}: {what}")
        elif self.odd == 300 and self.process and self.process.returncode is None:
            log(f"{self}: is stopped, for asking for so much that is not for it to ask")
            self.resting = "It asked all the time for what is not for it to ask"
            self.process.kill()

    resting = None

    def is_above(self):
        return False

    async def window(self):
        """Its window, as qoo has it."""
        for w in (await self.hub.qoo.cmd("windows")).get("windows", []):
            if self.process and w.get("pid") == self.process.pid:
                return w
        return None

    async def lift(self):
        """Above the windows while somebody makes up their mind about it, and down again after."""
        if self.lifting:
            return
        self.lifting = True
        try:
            for _ in range(40):
                if self.raised == self.is_above():
                    return
                w, on = await self.window(), self.is_above()
                if w:
                    await self.hub.qoo.cmd("widget", w["id"], "above", "on" if on else "off")
                    self.raised = on
                else: # (it is only just coming)
                    await asyncio.sleep(0.05)
        finally:
            self.lifting = False

    # what a widget's own script may ask for

    async def said(self, by, m):
        op = m.get("op")
        if op == "store":
            self.stored(str(m["key"])[:200], m.get("value"), by)
        elif op == "fetch":
            key = str(m["key"])
            every = float(m.get("every") or 0)
            if key in self.fetching and not m.get("fresh"):
                return
            if len(self.fetching) > 40:
                return self.tell(op="fetched", key=key, error="that is too many addresses for one widget")
            if key in self.fetching:
                self.fetching.pop(key).cancel()
            self.fetching[key] = asyncio.ensure_future(self.keep_fetching(key, str(m["url"]), str(m.get("as")), max(every, 10) if every > 0 else 0, m.get("fresh")))
        elif op == "image":
            url = str(m["url"])
            if self.pictures < 300 and all(" " <= c < "\x7f" or c > "\x9f" and not "\ud800" <= c <= "\udfff" for c in url):
                self.pictures += 1
                self.hub.soon(self.requested_image(url, m.get("fresh", False)))
        elif op == "system" or op == "qoo" and self.may_know():
            self.listens.add(op)
            self.hub.listen(self, op)
        elif op in ("open", "page", "goto") and not (by and await self.really(by)):
            pass # (only for somebody who has just pressed something)
        elif op == "open":
            url = str(m["url"])
            if urllib.parse.urlsplit(url).scheme in ("http", "https", "mailto") and self.may_open(url):
                await self.hub.qoo.cmd("spawn", by, text="xdg-open " + shlex.quote(url))
        elif op == "page": # (what it shows, as a browser shows it, in its place)
            await self.as_page(by, str(m["what"])[:4 << 20])
        elif op == "notify":
            self.notify(str(m.get("title")).replace("\n", " ")[:80], str(m.get("text") or "")[:300])
        elif op == "goto":
            if m.get("desktop") is not None:
                if "home" not in (await self.window() or {}): # (there is only the one, and they are there)
                    await self.hub.qoo.cmd("desktop", by, int(m["desktop"]))
            elif m.get("window") is not None:
                await self.hub.qoo.cmd("focus", by, int(m["window"]))

    def allowed(self, host, at_home):
        """(`at_home` None: may that name be looked up at all? See net.fetch.)"""
        return not at_home

    def may_know(self):
        """...what is open here, and who there is?"""
        return True

    def may_open(self, url):
        return True

    def notify(self, title, text):
        """One at a time, and not all the time; and under its own name, so that it cannot be taken
        for qoo's or somebody's."""
        self.notice = (title, text) # (of several the last one counts)
        if not self.noticed:
            self.noticed = self.hub.soon(self.keep_notifying())

    async def keep_notifying(self):
        while self.notice:
            (title, text), self.notice = self.notice, None
            w = await self.window() or {}
            to = f"window:{w['id']}" if "home" in w else 0 # (on somebody's own desktop: for those who may find it there)
            await self.hub.qoo.cmd("notify", to, text=f"{str((getattr(self, 'about', None) or {}).get('name') or 'A widget')[:40]}: {title}\n{text}")
            await asyncio.sleep(10)
        self.noticed = None

    async def keep_fetching(self, key, url, how, every, fresh):
        while True:
            try:
                async with self.turns:
                    data = await self.hub.fetch(url, how, every, self.allowed, fresh)
                self.tell(op="fetched", key=key, data=data)
            except net.NotAllowed as e:
                self.wants(e.host, e.at_home)
                self.tell(op="fetched", key=key, error=f"{e.host} has not been allowed")
            except (net.Refused, ValueError) as e:
                self.tell(op="fetched", key=key, error=str(e)[:200])
            except Exception as e: # (a reader can fail in other ways too)
                log(f"{self}: fetch failed ({type(e).__name__})")
                self.tell(op="fetched", key=key, error="what came could not be read")
            if not every:
                self.fetching.pop(key, None)
                return
            await asyncio.sleep(every)
            fresh = False

    async def requested_image(self, url, fresh):
        # The gallery also answers requests itself. A periodic refresh
        # calls image directly, without consuming a request slot.
        try:
            await self.image(url, fresh)
        finally:
            self.pictures -= 1

    async def image(self, url, fresh=False):
        try:
            if url.startswith("data:image/"):
                data = base64.b64decode(url.partition(",")[2])
            else:
                async with self.turns:
                    data = await self.hub.fetch(url, "bytes", 3600, self.allowed, fresh)
        except (net.Refused, net.NotAllowed, ValueError):
            data = b""
        self.send(f"I {len(data)} {url}", data)

    async def as_page(self, by, what): pass
    def wants(self, host, at_home): pass
    def stored(self, key, value, by): pass
    async def pressed(self, by, m): pass
    async def reported(self, m): pass

    async def stop(self):
        self.stop_all()
        self.send("Q")
        if self.process:
            try:
                await asyncio.wait_for(self.process.wait(), 1.5)
            except asyncio.TimeoutError:
                self.process.kill()
                await self.process.wait()
            if getattr(self, "reading", None): # (with what it said last)
                await asyncio.wait({self.reading}, timeout=1)
        if self.to:
            self.to.close()


class Check(Runner):
    """Runs one for a moment, out of sight, to see whether it works."""

    def __init__(self, hub, source, about, data, allowed=None, sample=False, scale=2):
        self.file = os.path.join(hub.scratch, f"check-{os.getpid()}-{id(self)}.jsx")
        self.shot = self.file[:-4] + ".png"
        library.write(self.file, source)
        self.hosts = set()
        self.may = allowed
        self.begins = json.dumps({"store": data, "settings": about.get("settings", {}), "still": True, "sample": sample})
        super().__init__(hub, ["--check", "--shot", self.shot, "--scale", str(scale), self.file])

    async def said(self, by, m): # (nobody is there who could press anything)
        if m.get("op") == "qoo": # (what is really open is for one that is there, and may know)
            self.knows = True
            self.tell(op="qoo", data=SOMEWHERE)
        elif m.get("op") == "system": # (and how this computer is doing, too)
            self.tell(op="system", data=SOME)
        elif m.get("op") in ("fetch", "image"):
            await super().said(0, m)

    knows = False

    def allowed(self, host, at_home):
        if at_home is False: # (one in the network at home is never agreed to on the way: it is asked for)
            self.hosts.add(host)
        return self.may(host, at_home) if self.may else not at_home

    async def run(self):
        try:
            await self.start()
            self.send("S" + self.begins)
            report = json.loads(await asyncio.wait_for(self.out(), 12))
            if not isinstance(report, dict) or not {"error", "warnings", "layout", "needs"} <= set(report):
                raise ValueError("that is no report")
        except (asyncio.TimeoutError, ValueError):
            report = {"error": "the system stopped it: most likely it takes more memory than a widget may have" if self.process.returncode == -9 else "it does not come to an end, or it stopped on the way", "warnings": [], "layout": []}
        finally:
            await self.stop()
            picture = library.read(self.shot, 32 << 20)
            for path in (self.shot, self.file):
                if os.path.exists(path):
                    os.unlink(path)
        if picture:
            report["picture"] = picture
        report["hosts"], report["qoo"] = sorted(self.hosts), self.knows
        return report

    async def out(self):
        all_ = b""
        while part := await self.process.stdout.read(65536):
            all_ += part
            if len(all_) > 4 << 20:
                raise ValueError("too much")
        await self.process.wait()
        return all_


class Shown(Check):
    """Somebody's picture, drawn in a box of its own: what comes out is one of ours."""

    def __init__(self, hub, data, size, most, cut=None):
        source, self.size = pictures.drawn(size, most, cut)
        self.data = data
        super().__init__(hub, source, {}, {}, allowed=lambda host, at_home: False)

    async def image(self, url, fresh=False):
        self.send(f"I {len(self.data)} {url}", self.data)


class Widget(Runner):
    """One on a desktop."""

    def __init__(self, hub, kept):
        self.kept = kept
        self.id = kept.id
        # In json.dumps, the two braces of each extra entry cost as much as the ", " between entries.
        self.store_sizes = {k: len(json.dumps({k: v})) for k, v in kept.data.items()}
        self.store_bytes = sum(self.store_sizes.values())
        self.busy = None    # being made or changed
        self.asked = None   # what for
        self.chrome = None
        self.fell = []
        self.saving = None
        self.asks_for = {} # what it wants to be allowed: name → what there is to say of that
        self.question = None
        self.asker = None # who had it added or changed last
        self.failing = False
        self.resting = None # why it is not run any more, until it is another
        self.gone = self.looking = self.shown = False
        self.changes, self.changed = 0, asyncio.Event() # (what is in it: how often, and once more)
        super().__init__(hub, [], {"QOO_WIDGET_ID": kept.id})

    def __str__(self):
        return f"{self.id} ({self.kept.about.get('name', 'new')})"

    @property
    def about(self):
        return self.kept.about

    @property
    def agent(self):
        """What the agent is called that added it, if one did."""
        label = (self.about.get("agent") or {}).get("label")
        return label and library.plain(label.partition(" @ ")[0])

    async def run(self):
        while not self.gone and await self.hub.fits(self):
            size = self.about.get("size")
            self.env["QOO_WIDGET_TITLE"] = self.about.get("name", "Widget")
            self.env["QOO_WIDGET_KEPT"] = self.about.get("kept") or ""
            self.args = ["--size", f"{size[0]}x{size[1]}"] if size else []
            try:
                await self.start()
            except Away: # (it has gone just now)
                await asyncio.sleep(0.2)
                continue
            self.send("S" + json.dumps({"store": self.kept.data, "settings": self.about["settings"]}))
            self.titled()
            source = self.kept.source()
            if self.resting:
                self.broken(self.resting)
            else:
                if source:
                    self.load(source)
                self.show(self.chrome)
            await self.process.wait()
            self.stop_all()
            self.shown = False
            if self.gone:
                return
            # It fell over. Again, but three times and no more. (Killed, and not by us: that is the kernel, see `lid`.)
            killed = self.process.returncode == -9
            self.fell = [t for t in self.fell if time.monotonic() - t < 60] + [time.monotonic()]
            log(f"{self}: stopped by itself ({self.process.returncode})")
            if len(self.fell) >= 3:
                if self.resting:
                    return log(f"{self}: left alone now")
                self.resting = TOO_MUCH if killed else "It stopped by itself, three times"
                self.fell = []
            await asyncio.sleep(0.5 * len(self.fell))

    snap = None

    async def picture(self, width, height):
        """What there is to be seen of it now."""
        if not self.shown:
            return b""
        if not self.snap: # (one does for all who want it)
            self.snap = asyncio.get_running_loop().create_future()
            self.send(f"V {width} {height}")
        snap = self.snap
        try:
            return await asyncio.wait_for(asyncio.shield(snap), 4)
        except asyncio.TimeoutError:
            return b""
        finally:
            if self.snap is snap:
                self.snap = None

    def load(self, source, other=True):
        self.stop_all() # (what the one before it wanted; this one asks for itself)
        if other and self.asks_for:
            self.asks_for.clear()
            self.ask()
        self.resting, self.failing = None, False
        source = source.encode()
        self.send(f"L {len(source)}", source)
        self.offer()

    def titled(self):
        """What its window is called, whatever its file says."""
        self.send("N " + library.given(self.about).get("name", ""))

    def broken(self, why):
        self.trouble, self.failing, self.for_admin = why, True, None
        self.show(None)

    def is_above(self):
        """While somebody is busy with it, it is where they can see it. (`aside`: they are at the settings, for its sake.)"""
        return (self.chrome or {}).get("state") not in (None, "broken") and not self.chrome.get("aside")

    def show(self, chrome):
        """What is around it now: None for nothing."""
        if chrome is None and (self.resting or self.failing):
            why, needs = (self.trouble or "").split("\n")[0], self.hub.maker.told("Fixing it", self.for_admin)
            wide = 320 if needs else 260
            chrome = {"state": "broken", "why": why, "needs": needs, "below": self.over(wide, (why, 2 if needs else 4), (needs["text"] if needs else "", 6)), "wide": wide}
            if (self.chrome or {}).get("state") != "broken":
                self.hub.soon(self.hub.maker.look()) # (can that be done? see look_again)
        # One strip is seen by everyone. Size it for the person who asked for the trial.
        if self.touch and chrome and not chrome.get("needs") and chrome["state"] in ("trial", "ask", "changing", "kept", "copy", "same", "saved"):
            rows = {"ask": 2, "same": 3}.get(chrome["state"], 1)
            chrome = {**chrome, "tap": 44, "below": 8 + 2 * 6 + rows * 44 + (rows - 1) * 8}
        self.chrome = chrome
        if not self.to: # (it is shown when it has started)
            return
        self.send("B" + json.dumps(chrome))
        if self.raised != self.is_above():
            self.hub.soon(self.lift())
            if self.question:
                self.hub.soon(self.question.lift())

    def offer(self):
        """What there is for it in the menu that qoo shows."""
        items = ["change=Change it…", "name=Name and picture…"]
        if self.fields():
            items.append("settings=Settings…")
        if len(self.about["asks"]) > 1 or self.about["version"] > 1:
            items.append("versions=Earlier versions…")
        items += ["duplicate=Duplicate", "save=Save to my widgets", "share=Give a copy…"]
        items = "\n".join(items).encode()
        self.send(f"M {len(items)}", items)

    # its data

    @property
    def store_size(self):
        return self.store_bytes or 2 # {}

    def stored(self, key, value, by):
        size = len(json.dumps({key: value})) if value is not None else 0
        self.store_bytes += size - self.store_sizes.pop(key, 0)
        self.changes += 1
        self.changed.set()
        self.changed = asyncio.Event()
        if value is None:
            self.kept.data.pop(key, None)
        else:
            self.kept.data[key] = value
            self.store_sizes[key] = size
        if self.store_size > 8 << 20:
            log(f"{self}: too much to keep")
            if not self.chrome:
                self.show({"state": "said", "text": "It is full: what is added now is not kept", "bad": True, "below": 52, "wide": 300})
            return
        if not self.saving:
            self.saving = asyncio.get_running_loop().call_later(0.8, self.save_data)

    def put(self, values):
        """From outside: it is told, as if somebody had done it there."""
        anew = False
        for key, value in values.items():
            self.stored(key, value, 0)
            if value is None:
                anew = True # (what it begins with, only it knows)
            else:
                self.tell(op="store", key=key, value=value)
        if anew:
            self.send("S" + json.dumps({"store": self.kept.data, "settings": self.about["settings"]}))
            self.load(self.kept.source(), other=False)

    def save_data(self):
        if self.saving:
            self.saving.cancel()
        self.saving = None
        try:
            self.kept.save_data()
        except OSError as e: # (a full disk can have room again)
            log(f"{self}: cannot be kept now ({e})")
            if not self.gone:
                self.saving = asyncio.get_running_loop().call_later(20, self.save_data)

    @property
    def careful(self):
        """One that was made here, for whoever asked, may look things up. What came from somebody
        else asks for each address it did not say it needs; and so does what an agent has written
        or put something in (`told`), and any that knows what is open here, and who there is: with
        an address it can tell that to somebody."""
        return bool(self.about.get("shared") or self.about.get("told") or self.about.get("qoo"))

    def tell_careful(self):
        """An agent puts something in: from now on it asks. (Where it has been, it may go on going.)"""
        if not self.about.get("told"):
            if not self.careful:
                self.about["agreed"] = sorted({*self.about.get("agreed", []), *self.about["hosts"]})
            self.about["told"] = True
            self.kept.save()

    def allowed(self, host, at_home):
        """What is in the network at home is a thing of its own: a name that is out on the
        internet today can be made to mean something in here tomorrow."""
        home, agreed = host in self.about.get("home", []), host in self.about.get("agreed", [])
        if at_home:
            return home
        if self.careful:
            return agreed or home and at_home is None
        if host in self.about.get("refused", []):
            return False
        if at_home is False:
            self.hub.loop.call_soon_threadsafe(self.note_host, host) # (it can be a thread that asks)
        return True

    def may_know(self):
        """(Once it knew, what it kept can be about that: it stays one that is careful.)"""
        if self.about.get("qoo") is None:
            if self.about.get("shared") or self.about.get("told"):
                self.wish("qoo", what="qoo")
                return False
            self.about["qoo"] = True
            self.kept.save()
        return self.about["qoo"]

    def may_open(self, url):
        if not self.about.get("qoo") or url.startswith("mailto:"):
            return True
        host = net.host_of(url)
        if not self.allowed(host, None):
            self.wants(host, net.named_home(host))
            return False
        return True

    def note_host(self, host):
        if host not in self.about["hosts"]:
            self.about["hosts"].append(host)
            self.kept.save()

    def wants(self, host, at_home):
        if host not in self.about.get("refused", []):
            self.wish("host " + host, what="host", hosts=[host], home=[host] if at_home else [])

    # what it has to be allowed first: somebody is asked, by a window beside it that is ours

    def wish(self, name, **what):
        if name not in self.asks_for or name == "page":
            self.asks_for[name] = what
            self.ask()

    def ask(self):
        if self.question:
            self.question.put()
        elif self.asks_for and self.shown and not self.gone and not self.busy:
            self.question = Question(self)
            self.hub.soon(self.question.run())

    async def answered(self, name, yes, by=None):
        asked = self.asks_for.pop(name, None)
        if not asked:
            return
        about = self.about
        if yes:
            for host in asked.get("hosts", []):
                for where_ in ("hosts", "agreed") + (("home",) if host in asked["home"] else ()):
                    if host not in about.setdefault(where_, []):
                        about[where_].append(host)
            if asked["what"] == "qoo":
                about["qoo"] = True
        elif asked["what"] == "qoo":
            about["qoo"] = False
        elif asked["what"] == "host":
            about.setdefault("refused", []).extend(asked["hosts"])
        self.kept.save()
        self.note("allowed" if yes else "refused", by, text={"qoo": "to know what is open here"}.get(asked["what"]) or ", ".join(net.shown(h) for h in asked.get("hosts", [])) or "to show a page")
        self.ask()
        if yes and asked["what"] == "page":
            await self.as_page(asked["by"], asked["page"], agreed=True)
        elif yes:
            self.load(self.kept.source(), other=False)

    def note(self, what, by, **said):
        """Into the history. (Who that is, is asked for: it need not wait for that.)"""
        self.hub.note(what, by, id=self.id, name=self.about.get("name"), **said)

    # being made

    def words_now(self, text):
        now = datetime.datetime.now().astimezone()
        zone = os.path.realpath("/etc/localtime").partition("zoneinfo/")[2] or os.environ.get("TZ") or now.tzname()
        return f"{text}\n\n(Today is {now:%A %-d %B %Y}; the time zone here is {zone}.)"

    async def make(self, text, by, what=None):
        """`text` is what they want: a new widget, or a change to this one."""
        if self.busy:
            return
        source = self.kept.source()
        self.asked = text
        self.asked_n = self.hub.history.add(what or ("changed" if source else "made"), who=by, id=self.id, name=self.about.get("name") if source else None, text=text,
                                            model=self.hub.maker.called(), effort=self.hub.maker.effort, account=self.hub.maker.account, end="making")
        self.busy = asyncio.ensure_future(self.making(text, by, source))
        try:
            await self.busy
        except asyncio.CancelledError:
            self.hub.history.more(self.asked_n, end="stopped")
        finally:
            self.busy = None
            self.ask()

    async def making(self, text, by, source):
        began = time.monotonic()
        shown = {"state": "changing" if source else "making", "text": text, "step": "Thinking", "lines": 0}
        if source:
            shown.update(below=52, wide=300)
        self.show(shown)
        last, took = [0.0], {}

        def spent(more, times):
            for k, v in more.items():
                if k != "first":
                    took[k] = round(took.get(k, 0) + v, 5)
            took.setdefault("first", more.get("first"))
            self.hub.history.more(self.asked_n, **took, times=times)

        def progress(answer):
            if time.monotonic() - last[0] > 0.15:
                last[0] = time.monotonic()
                self.show({**shown, "step": "Writing", "lines": answer.count("\n") + 1})
        try:
            if source:
                asked = [f"- {a['text']}" for a in self.about["asks"][-6:]]
                words = f"The file:\n\n{source}\n\n" + ("What was asked for so far:\n" + "\n".join(asked) + "\n\n" if asked else "") + f"The change they want now: {text}"
            else:
                words = f"They want a new widget: {text}"
            answer, more = await self.hub.maker.ask(self.words_now(words), progress)
            spent(more, 1)
            new = maker.apply(source, answer) if source else maker.clean(answer)
            fallback = None
            for attempt in range(3):
                self.show({**shown, "step": "Trying it out" if not attempt else "Putting it right", "lines": new.count("\n")})
                report = await Check(self.hub, new, self.about, self.kept.data, allowed=self.allowed).run()
                problem = report["error"]
                if fallback:
                    if problem: # a repair to the layout should never lose a working widget
                        new, report = fallback
                    break
                if not problem:
                    if not report.get("sides") or attempt == 2:
                        break
                    fallback = new, report # try once to fit it, within the same two repairs
                    problem = "\n".join(report["sides"]) + (
                        "\nKeep every button and its whole label visible at both sizes. Count padding and gaps. "
                        "When width is short, put buttons in a <Row wrap> or a <Col> instead of a single row. "
                        "Scroll only scrolls vertically.")
                elif attempt == 2:
                    raise maker.Failed("It did not work, and two repairs did not help. Try again, or say it another way.", problem)
                else:
                    problem += "\n" + "\n".join(report["warnings"])
                log(f"{self}: {problem.splitlines()[0]}")
                try:
                    answer, more = await self.hub.maker.ask(f"The file:\n\n{new}\n\nIt was to be: {text}\n\nWhen it ran, this went wrong:\n{problem}")
                    spent(more, attempt + 2)
                    new = maker.apply(new, answer)
                except (maker.Failed, OSError):
                    if not fallback:
                        raise
                    new, report = fallback
                    break
            if "it is higher than its place" in " ".join(report["layout"]):
                new = grown(new, report["needs"])
        except (maker.Failed, OSError) as e:
            log(f"{self}: {e} {getattr(e, 'detail', '')}")
            why = str(e) if isinstance(e, maker.Failed) else f"It could not be saved: {e.strerror or e}."
            self.hub.history.more(self.asked_n, end="failed", why=why, waited=round(time.monotonic() - began, 1))
            return self.failed(None if isinstance(e, maker.Unset) else why)
        # (Several changes in a row: `base` is what was kept, `before` what it was a moment ago.)
        trial = self.about.get("trial")
        self.about["trial"] = {"base": trial["base"] if trial else self.about["version"] or None, "before": self.about["version"] if trial and source else None,
                               "asked": [*(trial or {}).get("asked", []), self.asked_n]}
        for host in report["hosts"]:
            if host not in self.about["hosts"] and not self.careful and not report["qoo"]:
                self.about["hosts"].append(host)
        self.about.pop("refused", None) # (it is another one: what it needs is asked again)
        self.kept.add_version(new, text, by)
        if not source:
            self.about.pop("size", None)
        self.kept.save()
        self.load(new)
        self.trial()
        self.hub.history.more(self.asked_n, end="trial", name=self.about["name"], waited=round(time.monotonic() - began, 1))
        log(f"{self}: made in {time.monotonic() - began:.1f} s ({text[:SAMPLE]!r}); layout: {report['layout']} warnings: {report['warnings']}")

    asked_n = None

    # what can be in the way of that (see `look` in maker.py)

    for_admin = None # is whoever asked last one? (None: nobody in particular has asked)

    touch = False

    def requested_by(self, who):
        self.asker = who.get("id") or self.asker
        self.for_admin = who.get("admin", False)
        self.touch = who.get("touch", False)

    def asking(self, first="", again=False):
        """The place to say what should be different; or what it takes before anybody can."""
        needs = self.hub.maker.told("Changing a widget", self.for_admin, again)
        self.show({"state": "ask", "trial": bool(self.about.get("trial")), "change": True, "first": first, "needs": needs, "why": needs and needs["text"],
                   "below": self.high(needs["text"]) if needs else 100, "wide": 320})

    def failed(self, why, again=False):
        """What came of asking. (`why` None: it cannot be asked, as things are.)"""
        new = not self.kept.source()
        self.why, needs = why, self.hub.maker.told("Making this widget" if new else "Changing a widget", self.for_admin, again)
        text = needs["text"] if needs else why or "It is set up now. Try again."
        self.show({"state": "failed", "text": self.asked, "why": text, "needs": needs, "new": new, "aside": bool(needs and (self.chrome or {}).get("aside")),
                   "below": self.over(320, (text, 6)) if new else self.high(text), "wide": 320})

    def lines(self, text, wide, most=6):
        """How many lines of small text that is (near enough), and how high the widget is by itself."""
        size = self.about.get("size") or library.meta(self.kept.source() or "")["size"]
        return min(most, len(textwrap.wrap(text, int((max(wide, size[0]) - 48) / 6.3)))), size[1]

    def high(self, text):
        """How much room below it a few lines take, with something to press under them."""
        return 64 + 15 * self.lines(text, 320)[0]

    def over(self, wide, *texts):
        """How much a card that covers it is higher than itself, if it is a small one."""
        lines = [self.lines(text, wide, most) for text, most in texts if text]
        return max(0, 100 + sum(15 * n + 10 for n, _ in lines) - lines[0][1]) if lines else 0

    def look_again(self, again=False):
        """What is in the way is another thing now, or nothing any more."""
        now = self.chrome or {}
        if now.get("state") == "failed":
            self.failed(self.why, again)
        elif now.get("state") == "broken":
            self.show(None)
        elif now.get("state") == "ask" and now["needs"]: # (else somebody is writing in it)
            self.asking(now["first"], again)

    why = None

    def decided(self, end, last=False):
        """What became of what was asked for since something was last kept."""
        asked = (self.about.get("trial") or {}).get("asked", [])
        for n in asked[-1:] if last else asked:
            self.hub.history.more(n, end=end)

    def trial(self):
        trial = self.about["trial"]
        self.show({"state": "trial", "change": trial["base"] is not None, "undo": bool(trial.get("before")), "hosts": self.about["hosts"], "below": 52,
                   "wide": 300 + (44 if trial.get("before") else 0) + (28 if self.about["hosts"] else 0)})

    # what is pressed around it

    async def pressed(self, by, m):
        op = m.get("op")
        trial = self.about.get("trial")
        if op in ("ask", "again", "fix", "change"):
            if not await self.hub.may_have_made(by):
                self.show({"state": "said", "text": "Only an admin can have that made here", "bad": True, "below": 52, "wide": 300})
                return self.chrome["text"]
            self.requested_by(await self.hub.requester(by))
            if await self.hub.maker.look() and op != "change" and not self.busy: # (nobody is to wait for what cannot be)
                if op == "ask":
                    self.asking(str(m.get("text", "")).strip()[:2000])
                else:
                    self.look_again()
                return self.hub.maker.told("Changing a widget", self.for_admin)["text"]
        if op == "keep":
            self.decided("kept")
            self.about["trial"] = None
            self.kept.save()
            self.show({"state": "kept", "below": 52, "wide": 300})
        elif op == "undo" and trial and trial.get("before"):
            if not trial.pop("chosen", False): # (from an earlier one, it is back to what was asked for)
                self.decided("undone", last=True)
                trial["asked"] = trial.get("asked", [])[:-1]
            self.about["version"], trial["before"] = trial["before"], None
            if self.about["version"] == trial["base"]:
                self.about["trial"] = None
            self.kept.save()
            self.load(self.kept.source())
            self.trial() if self.about["trial"] else self.show(None)
        elif op == "done":
            self.show(None)
        elif op == "dismiss":
            if self.busy:
                self.busy.cancel()
            self.decided("dismissed")
            if trial and trial["base"] is not None: # as it was before the change
                self.about["version"], self.about["trial"] = trial["base"], None
                self.kept.save()
                self.load(self.kept.source())
                self.show(None)
            elif self.kept.source() and not trial:
                self.show(None)
            else:
                await self.hub.take(self, by, "dismissed")
        elif op == "stop":
            if self.busy:
                self.busy.cancel()
            if not self.kept.source():
                await self.hub.remove(self)
            elif trial:
                self.trial()
            else:
                self.show(None)
        elif op == "change":
            self.hub.soon(self.hub.maker.warm())
            self.asking()
        elif op == "check": # (they say that it is set up now)
            self.requested_by(await self.hub.requester(by))
            await self.hub.maker.look(fresh=True, patience=9)
            self.look_again(again=True)
        elif op == "set-up" and await self.hub.is_admin(by):
            if (self.chrome or {}).get("state") == "failed" and self.chrome["new"]: # (there is nothing else of it yet)
                self.show({**self.chrome, "aside": True})
            elif not self.failing:
                self.trial() if trial else self.show(None)
            await self.hub.gallery(by, None, "settings")
        elif op == "back": # from asking, to what there was
            self.trial() if trial else self.show(None)
        elif op == "ask":
            text = str(m.get("text", "")).strip()[:2000]
            if text:
                await self.make(text, await self.hub.name_of(by))
        elif op == "again":
            if self.asked:
                await self.make(self.asked, await self.hub.name_of(by))
        elif op == "fix":
            await self.make("It stopped working: put it right. This went wrong:\n" + str(self.trouble or ""), await self.hub.name_of(by), "repaired")
        elif op == "settings":
            fields = self.fields()
            self.show({"state": "settings", "fields": fields, "values": self.about["settings"], "below": 62 + sum(74 if f["type"] == "text" and f.get("many") else 58 for f in fields), "wide": 300})
        elif op == "set":
            self.about["settings"][str(m["key"])] = m["value"]
            self.kept.save()
            self.tell(op="settings", value={m["key"]: m["value"]})
        elif op == "call":
            self.hub.call(self, name=m.get("name"))
        elif op == "name":
            await self.hub.gallery(by, None, "one", self.id)
        elif op == "name-saved" and self.saved:
            self.show(None)
            await self.hub.gallery(by, None, "one", self.saved)
        elif op == "save":
            if said := await self.hub.save(self, by, m):
                return self.show({"state": "same", **said, "below": 122, "wide": 320})
            self.show({"state": "saved", "below": 52, "wide": 300})
        elif op == "share":
            self.show({"state": "share", "name": self.about["name"], "below": 76, "wide": 320})
        elif op == "share-copy":
            await self.hub.qoo.copy(by, await self.hub.to_give(self))
            self.note("shared", by, text="copied")
            self.show({"state": "said", "text": "Copied. Paste it wherever you like.", "below": 52, "wide": 300})
        elif op == "share-file":
            source = await self.hub.to_give(self)
            to = library.unused(os.path.join(os.path.expanduser("~/Downloads"), library.slug(self.about["name"])), ".widget.jsx", source)
            library.write(to, source)
            self.note("shared", by, text="as a file")
            self.show({"state": "said", "text": f"In Downloads: {os.path.basename(to)}", "below": 52, "wide": 300})
        elif op == "versions":
            self.show({"state": "versions", "now": self.about["version"], "asks": self.about["asks"][-8:][::-1],
                       "below": 62 + 40 * min(8, len(self.about["asks"])), "wide": 320})
        elif op == "version":
            wanted, now = int(m["version"]), self.about["version"]
            if self.kept.source(wanted):
                base = trial["base"] if trial else now # (what was kept is what it goes back to)
                asked = (trial or {}).get("asked", [])
                if wanted == base:
                    self.decided("undone")
                self.about["trial"] = {"base": base, "before": now if trial and wanted != now else None, "asked": asked, "chosen": True} if wanted != base else None
                self.about["version"] = wanted
                self.kept.save()
                self.load(self.kept.source())
                self.trial() if self.about["trial"] else self.show(None)
        elif op == "again-size":
            self.about.pop("size", None)
            self.kept.save()
            await self.restart()
        elif op == "duplicate":
            copy = await self.hub.duplicate(self, by)
            copy.requested_by(await self.hub.requester(by))
            copy.show({"state": "copy", "name": copy.kept.name, "below": 52, "wide": 320})
        elif op == "remove":
            await self.hub.take(self, by, "removed")
        elif op in ("allow", "refuse"): # (from outside: its own process cannot, see AROUND)
            await self.answered(str(m.get("name") or next(iter(self.asks_for), "")), op == "allow", by)
        elif op == "closed":
            await self.hub.remove(self)

    saved = None # what it was saved as last

    def fields(self):
        """What can be set, from what it said of itself when it ran."""
        fields = []
        says = getattr(self, "says", None)
        settings = says.get("settings") if isinstance(says, dict) else None
        for key, s in (settings.items() if isinstance(settings, dict) else ()):
            s = s if isinstance(s, dict) else {"value": s}
            value = s.get("value", s.get("default"))
            kind = s.get("type") or ("boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "choice" if s.get("options") else "text")
            fields.append({"key": key, "label": s.get("label") or key, "type": kind, "value": value, "options": s.get("options"), "min": s.get("min"), "max": s.get("max"), "step": s.get("step")})
        return fields

    def watch(self, spent, runnable, every):
        # Under load it can spend much less than a core and still be
        # ready to run at every sample. It must also have made progress.
        used, self.spent = spent - self.spent, spent
        if not runnable and used < 0.8 * every:
            self.hot = 0
            return
        if used <= 0:
            return
        self.hot += 1
        if self.hot == 2:
            self.pinged = spent
            self.send("P")
        # Allow three busy intervals of processor time after the ping,
        # however long the scheduler takes to give them to this widget.
        elif self.hot > 2 and spent >= self.pinged + 2.4 * every:
            log(f"{self}: does not come to an end")
            self.resting = "It never came to an end with what it was doing"
            self.process.kill()

    trouble = None

    async def reported(self, m):
        op, report = m.get("op"), m.get("report") or {}
        if report.get("widget") and report["widget"] != getattr(self, "says", None):
            self.says = report["widget"]
            self.offer()
        if op == "shown":
            self.shown = True
            self.hub.soon(self.lift())
            self.ask()
        if op == "failed":
            self.trouble, self.failing, self.for_admin = report.get("error"), True, None
            log(f"{self}: {self.trouble}")
            if not self.busy:
                self.show(None)
        elif op == "pong":
            self.hot = 0
        elif op == "picture":
            if self.snap and not self.snap.done():
                self.snap.set_result(base64.b64decode(str(m.get("data"))[:8 << 20]))
        elif op in ("well", "loaded") and not report.get("error") and not self.resting:
            self.failing = False
            if not self.chrome or self.chrome.get("state") != "broken":
                return
            self.trial() if self.about.get("trial") else self.show(None)
        elif op == "kept":
            if not self.looking: # (it knows that there is something new; what it is qoo tells us)
                self.looking = True
                asyncio.ensure_future(self.look())
        elif op == "size":
            if not m.get("own"):
                self.about["size"] = [m["w"], m["h"]]
                self.kept.save()

    async def look(self, final=False):
        if not final:
            await asyncio.sleep(0.1)
            self.looking = False
        if final and self.hub.qoo.ended:
            w = self.hub.last_widgets.get(self.process.pid) if self.process else None
        else:
            w = await self.window()
        if w and w.get("kept") and w["kept"] != self.about.get("kept") and (final or not self.gone):
            self.about["kept"] = w["kept"]
            self.kept.save()
            if self.question and self.question.beside not in (None, self.question.place(w)):
                self.question.send("Q") # (it comes again where the widget is now)

    async def restart(self):
        self.fell = []
        self.send("Q")

    async def as_page(self, by, what, agreed=False):
        """It gives its place to the page itself: once what that reads from has been agreed to,
        where it takes that. A browser has everything before it, the network at home too."""
        if self.busy or self.about.get("trial"):
            return
        if not page.browser():
            return self.show({"state": "said", "text": "There is no browser here that can do that", "bad": True, "below": 52, "wide": 300})
        url = page.address(what)
        places = [url] if url else page.named(what)
        hosts, home = list(dict.fromkeys(net.host_of(p.replace("ws", "http", 1) if p.startswith("ws") else p) for p in places)), []
        for host in hosts:
            if self.allowed(host, None):
                try:
                    if (await self.hub.in_a_thread(net.addresses, host, 443))[1]:
                        home.append(host)
                except net.Refused:
                    pass # (then there is nothing to be had from it either)
            elif net.named_home(host):
                home.append(host)
        if self.careful and not agreed or not all(self.allowed(h, h in home) for h in hosts):
            return self.wish("page", what="page", hosts=hosts, home=home, page=what, by=by, address=bool(url))
        w = await self.window()
        if w:
            self.about["size"] = [w["width"], w["height"]]
        await self.hub.to_page(self, what, places)

    async def end(self):
        self.gone = True
        await self.look(final=True)
        if self.question:
            self.question.gone = True
            await self.question.stop()
        if self.noticed:
            self.noticed.cancel()
        if self.busy:
            self.busy.cancel()
        await self.stop()
        if self.saving: # (what was in it when it went)
            self.save_data()
        self.changed.set() # (whoever waits for something in it need not wait any longer)


class Question(Runner):
    """Whether a widget may have something. Whoever wants the answer is not the one who asks: this
    is a small window beside it, with a script of ours in a process of its own, for whoever may do
    everything with that widget."""
    around = {"answer", "closed"}

    def __init__(self, widget):
        self.widget = widget
        super().__init__(widget.hub, ["--app", "question"], {"QOO_WIDGET_ID": "question", "QOO_WIDGET_TITLE": "A question"})

    def __str__(self):
        return f"question of {self.widget}"

    def is_above(self):
        return self.widget.is_above()

    beside = None # where it was put

    def place(self, w):
        """Under the widget, and of the same people: what may be done with it is as it is there."""
        at = where(w.get("kept"))
        return words({**at, "x": at.get("x", 0), "y": at.get("y", 0) + round(w["height"] / (w.get("scale") or 1)) + 16, "top": None, "near": 1})

    async def run(self):
        while self.widget.asks_for and not self.widget.gone:
            w = await self.widget.window()
            if w:
                self.beside = self.env["QOO_WIDGET_KEPT"] = self.place(w)
            self.asked, self.height = None, 0
            self.show_to = await self.hub.cursor_of(self.widget.asker)
            self.put() # (to nobody yet: how high it has to be)
            await self.start()
            self.put()
            await self.process.wait()
            await asyncio.sleep(0.2)
        self.widget.question = None
        self.widget.ask() # (something may have come meanwhile)

    def put(self):
        """What there is to be asked now."""
        name = next(iter(self.widget.asks_for), None)
        if name is None:
            return self.send("Q")
        asked, about = self.widget.asks_for[name], self.widget.about
        home = [net.shown(h) for h in asked.get("home", [])]
        now = {"name": name, "widget": library.plain(about.get("name", "A widget")), "what": asked["what"], "knows": bool(about.get("qoo")), "address": bool(asked.get("address")), "home": home, "agent": self.widget.agent,
               "places": [net.shown(h) for h in sorted(asked.get("hosts") or (about.get("agreed", []) if asked["what"] == "qoo" else []), key=lambda h: net.shown(h) not in home)]}
        if not self.height:
            self.height = self.high(now)
            self.args = ["--app", "question", "--size", f"360x{self.height}"]
        if self.high(now) != self.height:
            return self.send("Q") # (it comes again, as large as it has to be for this one)
        if now != self.asked:
            self.asked, self.since = now, time.monotonic()
        self.send("B" + json.dumps(now))

    asked, since, height = None, 0, 0

    @staticmethod
    def high(now):
        return 124 + 19 * min(len(now["places"]), 4)

    async def reported(self, m):
        if m.get("op") == "shown":
            self.since = time.monotonic()

    async def said(self, by, m): pass

    async def pressed(self, by, m):
        name = next(iter(self.widget.asks_for), None)
        if m["op"] == "closed":
            await self.widget.answered(name, False)
        elif m.get("name") == name: # (and not one that came in its place just now)
            if m.get("yes") is True and time.monotonic() - self.since < 0.7:
                return log(f"{self}: that yes came before it could be read")
            if m.get("yes") is True and await self.hub.is_lent(by): # (it may be its own widget that asks)
                await self.hub.qoo.cmd("notify", by, text="That is for a person to say\nAn agent cannot allow what a widget asks for.")
                return log(f"{self}: an agent said yes, which does not count")
            await self.widget.answered(name, m.get("yes") is True, by)


class Undone(Runner):
    """What is left for a moment where a widget was that somebody took away: it may not have been
    meant. (A small window like a Question, for the same people.)"""
    around = {"undo", "closed"}

    def __init__(self, hub, w, window, name):
        at, scale = where(window["kept"]), window.get("scale") or 1
        x = at.get("x", 0) + round(window["width"] / scale - 340) // 2
        self.id, self.name = w.id, name
        super().__init__(hub, ["--app", "undone", "--size", "340x62"], {"QOO_WIDGET_ID": "question", "QOO_WIDGET_TITLE": "Taken away",
                                                                         "QOO_WIDGET_KEPT": words({**at, "x": x, "y": at.get("y", 0) + round(window["height"] / scale - 62) // 2, "top": None, "near": 1})})

    def __str__(self):
        return f"undo of {self.id}"

    def is_above(self):
        return True

    async def run(self):
        try:
            await self.start()
            self.send("B" + json.dumps({"name": self.name, "tap": self.touch}))
            await asyncio.wait_for(self.process.wait(), STAYS)
        except (Away, asyncio.TimeoutError):
            pass
        finally:
            await self.stop()
            self.hub.undone.discard(self)

    touch = False

    async def said(self, by, m): pass

    async def pressed(self, by, m):
        self.send("Q")
        if m["op"] == "undo":
            self.hub.bring_back(self.id, by)


class Page:
    """One that is a page in a browser. It has nothing to say to us, and we nothing to it:
    we start it, lay it where it goes, and write down where it is."""
    busy = chrome = process = agent = None
    soon_gone = False

    def __init__(self, hub, kept):
        self.hub, self.kept, self.id, self.about = hub, kept, kept.id, kept.about
        self.window, self.gone, self.listens = None, False, frozenset()
        self.show_to = None

    def __str__(self):
        return f"{self.id} (page {self.about['page'].get('url') or 'pasted'})"

    def load(self, source): pass
    def trial(self): pass

    def titled(self): pass # (that is for the page to say)

    async def pressed(self, by, m):
        if m.get("op") == "remove":
            await self.hub.take(self, by, "removed")
        elif m.get("op") == "closed":
            await self.hub.remove(self)

    async def windows(self):
        return {w["id"]: w for w in (await self.hub.qoo.cmd("windows")).get("windows", [])}

    async def run(self):
        size = self.about.get("size") or [720, 520]
        url = self.about["page"].get("url")
        profile, places = os.path.join(library.home(), "browser"), None
        if not url: # (what somebody pasted has a browser of its own, which reaches what it may and nothing else)
            url, profile, places = "file://" + urllib.parse.quote(os.path.join(self.kept.dir, "page.html")), os.path.join(self.kept.dir, "browser"), self.about["page"].get("places", [])
        if not page.browser():
            return log(f"{self}: there is no browser for it")
        if not await self.hub.fits(self):
            return
        for w in (await self.windows()).values(): # (it is still there, from before we were started again)
            if w.get("widget") and w.get("page") == self.id:
                self.window = w["id"]
        if not self.window and not await self.start(url, size, profile, places):
            if self.soon_gone:
                await self.hub.remove(self)
            return
        self.about["page"]["shown"] = True
        self.kept.save()
        self.look((await self.windows()).get(self.window))
        log(f"{self}: window {self.window}")
        await self.follow()

    async def start(self, url, size, profile, places):
        async with self.hub.browsing: # (which window is whose can only be told one at a time)
            before, kept = await self.windows(), (self.about.get("kept") or f"width={size[0]}\nheight={size[1]}").strip() + f"\npage={self.id}\n"
            # (qoo knows of it before it comes, and lays it there, for whom it is, before anybody sees it.)
            r = await self.hub.qoo.cmd("widget-page", text=kept + (f"show={self.show_to}\n" if self.show_to else ""))
            if "home" in where(kept) and not r.get("home"): # (that has gone since it was asked for)
                return False
            mark = r.get("mark", "")
            await page.start(url, size, profile, {**os.environ, "QOO_WIDGET_PAGE": mark}, places, [*SCOPE, "--"] if self.hub.lid else [])
            for _ in range(200):
                await asyncio.sleep(0.1)
                came = (await self.hub.qoo.cmd("widget-page", "came")).get("window")
                if came or self.hub.qoo.ended:
                    break
                # (An older qoo; or one that could not tell whose window that is.)
                new = [id for id, w in (await self.windows()).items() if id not in before and not w.get("widget") and str(w.get("app_id")).startswith(("chrome-", "chromium", "msedge-", "brave-", "vivaldi-", "lmnop"))]
                if new:
                    break
            else:
                await self.hub.qoo.cmd("widget-page")
                log(f"{self}: no window came")
                if not self.about["page"].get("shown"): # (it never worked: it is not there to be tried for ever)
                    await self.hub.qoo.cmd("notify", 0, text="The page did not open\nThe browser that was to show it did not come.")
                    self.soon_gone = True
                return False
            if self.hub.qoo.ended:
                return False
            window = came or new[0]
            if self.gone: # (it was taken away before it had come)
                await self.hub.qoo.cmd("close", window)
                return False
            self.window = window # (if somebody has closed it meanwhile: see follow)
            if not came:
                await self.hub.qoo.cmd("widget-page")
                await self.hub.qoo.cmd("widget", self.window, "on", text=kept)
        return True

    async def follow(self):
        while not self.gone: # where it is, and whether it is there
            await asyncio.sleep(2)
            all_ = await self.windows()
            w = all_.get(self.window)
            if self.gone or not all_ and not os.path.exists(qoo.path()):
                return
            if not w or not w.get("widget"): # closed, or it is an ordinary window now
                if (await self.hub.qoo.cmd("locked")).get("ok") is not False:
                    self.window = None
                    await self.hub.remove(self)
                return
            self.look(w)

    def look(self, w):
        """Where it is, and who may do what with it."""
        if w and w.get("kept") and w["kept"] != self.about.get("kept"):
            self.about["kept"], self.about["size"] = w["kept"], [w["width"], w["height"]]
            self.kept.save()

    async def end(self):
        self.gone = True
        if self.window:
            if self.hub.qoo.ended:
                self.look(self.hub.last_pages.get(self.window))
            else:
                self.look((await self.windows()).get(self.window))
                await self.hub.qoo.cmd("close", self.window)


def grown(source, needs):
    """The same, as high as it turned out to be."""
    m = re.search(r"\bsize:\s*\[\s*(\d+)\s*,\s*(\d+)\s*\]", source)
    if not m or needs > 1.7 * int(m.group(2)):
        return source
    return source[:m.start(2)] + str(int(needs + 0.99)) + source[m.end(2):]


class Gallery(Runner):
    """Where widgets are found, and asked for: an app of ours, one for each who opens it. Here are
    also those that are on the desktops, as far as whoever opened it can find them; and for admins
    how widgets are made, and what was asked for."""

    def __init__(self, hub, by, person, place, view="add"):
        self.by, self.person, self.place = by, person, place # (`by`: the number of the cursor they have now)
        self.view, self.more, self.told, self.ready = view, {}, None, []
        self.frame = asyncio.Event()
        self.removed = library.Removed()
        self.saved = [] # those that were saved here, by whoever it was
        self.one = self.undone = None # the one whose page is open; what can be undone with one press
        self.called = {} # (who, which one) → what they have just called it
        self.files = {} # what the pictures on this computer that it shows are called here → where they are
        self.on, self.sent = {}, set() # what the list of those on the desktops says; which pictures it has
        self.desktops, self.people = {}, [] # what the desktops are called that they may know of; who there is
        self.left = None # since when they are not here
        # (What it lists is what they may see, and not what others on their desktop may: so nobody
        # else has it on their screen, but for admins.)
        super().__init__(hub, ["--app", "gallery"], {"QOO_WIDGET_ID": "gallery", "QOO_WIDGET_TITLE": "Widgets", "QOO_WIDGET_KEPT": words({"by": by, "kind": "window", "limits": "*=nothing"})})

    def __str__(self):
        return "gallery"

    around = {"ask", "add", "add-link", "add-page", "forget", "closed", "view", "go", "bring", "take", "put-back", "put-here", "check",
              "one", "call", "picture", "own-picture", "pictures", "ask-picture", "stop-picture", "save", "duplicate", "list-again", "undo"}
    for_admins = {"making", "key", "who-may-ask", "try-out", "forget-history"}
    around |= for_admins

    async def run(self):
        following = watching = None
        try:
            self.hub.soon(self.hub.maker.look()) # (it is known by the time there is something to be seen)
            await self.start()
            self.told, self.has_icons = None, False # (what it was told before that, it has not heard)
            await self.show(self.view, self.one)
            following = self.hub.soon(self.follow())
            watching = self.hub.soon(self.watch_owner())
            await self.process.wait()
        finally:
            if watching:
                watching.cancel()
            if following:
                following.cancel()
            self.stop_all()
            if self.hub.galleries.get(self.person) is self:
                self.hub.galleries.pop(self.person)

    has_icons = False

    async def get_ready(self):
        """Somebody is about to ask for one: can they?"""
        if not await self.hub.maker.look():
            await self.hub.maker.warm()
        await self.put()

    async def fill(self, **more):
        """What is said once is said until something else happens."""
        self.more = more
        self.ready = [{k: v for k, v in w.items() if k != "file"} for w in library.library(self.hub.built_in) if not w["mine"]]
        self.saved = sorted(library.saved(), key=lambda w: w.about.get("saved") or 0, reverse=True)
        await self.put()

    async def here(self):
        """Whoever opened it, as they are now; None: they have left. (Their number may be somebody
        else's by then.)"""
        who = next((p for p in await self.hub.people() if p["id"] == self.person and p.get("cursor")), None)
        if who:
            self.by, self.left = who["cursor"], None
        else:
            self.left = self.left or time.monotonic()
        return who

    async def put(self):
        view, who = self.view, await self.here()
        if not who:
            return
        admin = bool(who.get("admin"))
        may, count = await self.hub.may_have_made(self.by), len(await self.look())
        # (What it takes before one can be made; nothing is said of that until it is known.)
        needs = self.hub.maker.told("Making new widgets", admin, bool(self.more.get("again"))) if may else {"text": "Only admins can have new widgets made here."}
        now = {"state": "gallery", "view": view, "admin": admin, "needs": needs, "maker": not needs and (self.hub.maker.looked is not None or None), "count": count,
               "widgets": [*self.ready, *(self.card(w, who) for w in self.saved)], **self.more}
        if who.get("touch"):
            now["tap"] = True
        if self.undone and time.monotonic() - self.undone["since"] < 30:
            now["undo"] = {k: self.undone[k] for k in ("n", "text")}
        if view in ("add", "on", "history") and ((await self.hub.qoo.cmd("settings")).get("settings") or {}).get("clock", os.environ.get("QOO_CLOCK")) == "12":
            now["twelve"] = True
        if view == "add":
            now["off"] = [{"id": w.slug, **{k: w.called()[k] for k in ("name", "icon")}, "why": w.about["off"].get("why"), "by": self.taker(who, w.about["off"].get("key"), w.about["off"].get("name")),
                           "at": int(os.stat(w.dir).st_mtime)} for w in self.hub.off_the_list(who)]
        if view == "one":
            now["one"] = await self.about_one(who)
            if not now["one"] and (await self.hub.qoo.cmd("locked")).get("locked"): # (then none is found, and nobody sees this)
                return
            if not now["one"]: # (somebody took it away meanwhile)
                self.view, self.one = "add" if str(self.one).startswith("mine/") else "on", None
                return await self.fill(trouble="It is not there any more")
            now["copied"] = await self.hub.has_copied(self.by)
        if view == "on":
            now["on"] = list(self.on.values())
            private = {"name": "A widget of somebody’s own", "icon": "lock"} # (others may be looking at this, too)

            def mine(id):
                return self.hub.is_theirs(id, who)

            now["gone"] = [{**{k: row[k] for k in ("id", "name", "icon", "at")}, **(private if library.own(row["id"]) and not mine(row["id"]) else
                            {"where": self.where_was(row["kept"]), "by": "you" if mine(row["id"]) else self.taker(who, row["took"], row["taker"])})}
                           for row in self.removed.recent(admin, mine)]
            now["held"] = [{"id": id, **private} for id in self.hub.held] if admin else []
        elif view == "history" and admin:
            history = self.still(self.hub.history.told(who.get("name")))
            now.update(history=history, older=len(self.hub.history.all) - len(history), sums=self.hub.history.sums(), there={f["id"]: f["window"] for f in self.on.values() if f["id"]})
        elif view == "settings" and admin:
            now.update(making=self.hub.maker.describe(), only_admins=await self.hub.only_admins())
        if view == self.view and now != self.told: # (and nobody has gone on to something else meanwhile)
            self.told = now
            self.send("B" + json.dumps(now))

    def where_was(self, kept):
        """What the desktop is called that it was on, and comes back to; if whoever reads this may know."""
        said = where(kept)
        return "On every desktop" if said.get("every") else self.desktops.get(said.get("home") or (said.get("output"), said.get("desktop")))

    def taker(self, who, key, name):
        return "you" if key and key == key_of(who) else named(key, self.people, name)

    def card(self, w, who):
        """One that was saved, in the list of those that can be added."""
        yours, called = self.hub.yours(w, who), w.called()
        return {"id": w.id, "mine": True, **{k: called.get(k) for k in ("name", "about", "icon", "size")}, "yours": yours, "may": yours or bool(who.get("admin")), "by": None if yours else w.by.get("name"),
                "at": w.about.get("saved"), "last": w.about.get("last"), "described": "about" in library.given(w.about), "picture": self.face(w.id, w)}

    @staticmethod
    def face(id, w):
        """The picture that it was given, if it was. (What it was drawn or chosen for fills its place; how it looked at some time does not.)"""
        p = w.picture()
        return p and {"url": f"pic:{id}:{p['at']}", "fill": p["kind"] != "now", **{k: p.get(k) for k in ("kind", "w", "h", "text")}, "at": p["at"] // 1000}

    async def about_one(self, who):
        """What there is to say of the one whose page is open, if it is there and theirs to change."""
        id, drawing = self.one, self.hub.drawing.get(self.one)
        if str(id).startswith("mine/"):
            w = next((w for w in library.saved() if w.id == id), None)
            if not w or not self.hub.may(w, who):
                return None
            others = [o.name for o in self.saved if o.id != id]
            used = sum(bool(f["id"]) and self.hub.widgets[f["id"]].about.get("from") == id for f in self.on.values() if f["id"] in self.hub.widgets)
            one = {**self.card(w, who), "saved": True, "used": used}
        else:
            w, f = self.hub.widgets.get(id), next((f for f in self.on.values() if f["id"] == id), None)
            if not w or not f or not f["all"]:
                return None
            others = [o["name"] for o in self.on.values() if o["id"] != id]
            one = {**f, "saved": False, "page": isinstance(w, Page), "takes": f["shown"], "same": None if isinstance(w, Page) else self.hub.same(w, who)}
            w = w.kept
        says = w.says()
        return {**one, "own": library.given(w.about), "says": {k: says.get(k) for k in ("name", "about", "icon")}, "size": w.about.get("size") or says.get("size"), "twin": one["name"] in others, "drawing": drawing and {"step": drawing["step"]}}

    def still(self, history):
        """What was taken away or off the list, and can still be put back, says so: the last time that it was."""
        gone, off, told = set(self.hub.in_folder("gone")), set(self.hub.in_folder("off")), []
        for a in history:
            where, id = ("gone", a.get("id")) if a["what"] == "removed" else ("off", a.get("off"))
            among = gone if where == "gone" else off
            told.append({**a, "undo": "put-back" if where == "gone" else "list-again"} if id in among else a)
            among.discard(id)
        return told

    async def theirs(self, by, id):
        """(how it is kept, and the widget itself if it is on a desktop), if it is for whoever pressed to change."""
        if str(id).startswith("mine/"):
            w = next((w for w in library.saved() if w.id == id), None)
            return (w, None) if w and self.hub.may(w, await self.hub.requester(by)) else (None, None)
        w, f = self.hub.widgets.get(str(id)), next((f for f in (await self.look()).values() if f["id"] == id), None)
        if w and f and any(g["window"] == f["window"] and g["all"] for g in (await self.hub.qoo.cmd("widgets", by)).get("widgets", [])):
            return w.kept, w
        return None, None

    async def look(self):
        """Those on the desktops that whoever opened this can find, by qoo's rules (as in Apps). It
        is on their screen, where others may be looking too: qoo thinks of that."""
        ours = {w.process.pid: w for w in self.hub.widgets.values() if w.process}
        pages = {w.window: w for w in self.hub.widgets.values() if isinstance(w, Page) and w.window}
        found = []
        people = self.people = await self.hub.people()
        there = await self.hub.qoo.cmd("widgets", self.by)
        self.desktops = {d.get("home") or (d["output"], d["desktop"]): d["where"] for d in there.get("desktops", [])}
        for f in there.get("widgets", []):
            w = pages.get(f["window"]) or ours.get(f["pid"])
            state = (getattr(w, "chrome", None) or {}).get("state")
            found.append({"window": f["window"], "id": w and w.id, "name": library.plain(w.about.get("name") or f["title"]) if w else library.plain(f["title"]), "icon": w.about.get("icon", "square") if isinstance(w, Widget) else w and library.given(w.about).get("icon") or "globe",
                          "where": f["where"], "desktop": f["desktop"], "here": f["here"], "all": f["all"], "agent": w and w.agent, "shown": isinstance(w, Widget) and w.shown, "size": (w.about.get("size") if w else None),
                          **(self.what_of(w, people) if w else {}),
                          "state": "making" if state in ("making", "changing") else "trial" if w and w.about.get("trial") else "broken" if state in ("broken", "failed") else None})
        found.sort(key=lambda f: (not f["here"], f["desktop"], f["name"].lower()))
        self.on = {f["window"]: f for f in found}
        return self.on

    def what_of(self, w, people):
        """What tells one on a desktop from another of the same name."""
        owner, asked = where(w.about.get("kept")).get("owner") or "", w.about.get("asks") or []
        me = next((p for p in people if p["id"] == self.person), None)
        name = asked[-1].get("by") if asked else named(owner, people)
        return {"about": library.given(w.about).get("about"), "last": library.last_asked(w.about), "picture": self.face(w.id, w.kept), "changed": len(asked) > 0,
                "by": name if not me or name != me["name"] else None, "at": asked[-1]["at"] if asked else w.about.get("made")}

    async def reported(self, m):
        if m.get("op") == "frame":
            self.frame.set()

    async def watch_owner(self):
        """Even a hidden gallery must close when its owner has gone."""
        while True:
            await asyncio.sleep(3)
            await self.here()
            if self.left and time.monotonic() - self.left > AWAY:
                return self.send("Q")

    async def follow(self):
        """Wait for a frame before asking for lists and pictures. A minimized
        gallery sleeps here until it can show the result again."""
        turn = 0
        while True:
            await asyncio.sleep(1.5)
            if self.view not in ("on", "history", "one"):
                continue
            self.frame.clear()
            self.send("F")
            await self.frame.wait()
            turn += 1
            if self.view in ("on", "history", "one"):
                await self.put()
            if self.view in ("on", "one") and turn % 3 == 0 and not self.left:
                await self.again()

    async def again(self):
        """Those it has, again: they are of what is there now."""
        for url in list(self.sent):
            if any(f["id"] == url[4:] for f in self.on.values()):
                await self.image(url)
            else:
                self.sent.discard(url)

    async def image(self, url, fresh=False):
        if url.startswith("brought:"):
            data = self.brought["picture"] if self.brought and self.brought["url"] == url else b""
            return self.send(f"I {len(data)} {url}", data)
        if url.startswith("preview:"): # (a picture of one, made when it is first wanted)
            data = await self.hub.preview(url[8:])
            return self.send(f"I {len(data)} {url}", data)
        if url.startswith("pic:"): # (one that it was given)
            id = url[4:].rpartition(":")[0]
            w = next((w for w in self.saved if w.id == id), None) if id.startswith("mine/") else self.hub.widgets[id].kept if any(f["id"] == id for f in self.on.values()) and id in self.hub.widgets else None
            data = w and library.read(os.path.join(w.dir, "picture.png"), pictures.MOST) or b""
            return self.send(f"I {len(data)} {url}", data)
        if url.startswith("file:"): # (one of whoever runs qoo: see `pictures`)
            data = await self.hub.small(self.files[url]) if url in self.files else b""
            if not data and self.files.pop(url, None) and "pictures" in self.more: # (it only looked like one)
                self.more["pictures"] = [p for p in self.more["pictures"] if p["url"] != url]
                return await self.put()
            return self.send(f"I {len(data)} {url}", data)
        if url.startswith("now:"): # (one that is on a desktop, as it looks at this moment)
            f = next((f for f in self.on.values() if f["id"] == url[4:] and f["shown"]), None)
            w = self.hub.widgets.get(url[4:]) if f else None
            data = await w.picture(*((720, 560) if self.view == "one" else (480, 280))) if w else b""
            self.sent.add(url)
            return self.send(f"I {len(data)} {url}", data)
        await super().image(url, fresh)

    async def show(self, view, one=None):
        self.view, self.one = view, one or self.one
        if view == "one":
            await self.look()
            if not self.has_icons: # (there are some two thousand: once is enough)
                self.has_icons = bool(self.to)
                self.tell(op="settings", value={"icons": self.hub.icons()})
        await self.fill()
        if view == "add":
            self.hub.soon(self.get_ready())
        elif view == "on":
            self.hub.soon(self.again())
        elif view == "settings":
            self.hub.soon(self.who_is_it())

    async def who_is_it(self, again=False):
        """(`again`: they say that it is set up now.)"""
        lacks = await self.hub.maker.look(fresh=True, patience=9)
        self.more["again"] = bool(again and lacks)
        if self.view == "settings":
            self.more["signed_in"] = self.hub.maker.signed
        await self.put()

    async def try_out(self):
        try:
            tried = {"well": True, "seconds": round(await self.hub.maker.try_out(), 1)}
        except maker.Failed as e:
            tried = {"well": False, "why": str(e)}
        if self.more.pop("trying", None): # (or something else was set meanwhile, and this is not of that)
            self.more["tried"] = tried
            await self.put()

    async def set_how(self, by, m):
        """The settings, for admins: whoever pressed it, and not only whoever opened this."""
        op, maker_ = m["op"], self.hub.maker
        said = {k: v for k, v in self.more.items() if k == "signed_in"}
        try:
            if op == "making":
                what = {k: str(m[k]) for k in ("model", "effort", "account") if k in m}
                maker_.settle(**what)
                self.hub.note("settings", by, text=", ".join({"model": f"the model is {maker_.called()}", "effort": f"effort is {maker_.effort}", "account": "with the API key" if maker_.account == "key" else "with the account that claude is signed in to"}[k] for k in what))
            elif op == "key":
                maker_.set_key(m.get("value") or "")
                self.hub.note("settings", by, text="an API key was put in" if maker_.key() else "the API key was taken out")
            elif op == "who-may-ask":
                await self.hub.qoo.cmd("set", "widgets_ask", "admins" if m.get("value") == "admins" else "everybody")
                self.hub.note("settings", by, text="only admins may ask for widgets" if m.get("value") == "admins" else "everybody may ask for widgets")
            elif op == "forget-history":
                self.hub.history.clear()
            elif op == "try-out" and not self.more.get("trying"):
                said["trying"] = True
                self.hub.soon(self.try_out())
            else:
                return
        except ValueError as e:
            said["trouble"] = str(e)
        except OSError as e:
            said["trouble"] = f"It could not be kept ({e.strerror})"
        await self.fill(**said)

    async def pressed(self, by, m):
        op = m.get("op")
        if op in self.for_admins:
            if not await self.hub.is_admin(by):
                return await self.hub.qoo.cmd("notify", by, text="That is for admins\nHow widgets are made is not yours to decide.")
            await self.set_how(by, m)
        elif op == "one":
            kept, _ = await self.theirs(by, m.get("id"))
            if not kept:
                return await self.fill(trouble="That one is not yours to change")
            await self.show("one", str(m["id"]))
        elif op in self.of_one:
            await self.change(op, by, m)
        elif op == "undo" and self.undone:
            undone, self.undone = self.undone, None
            await self.pressed(by, {"op": undone["op"], "id": undone["id"]})
        elif op == "view" and m.get("view") in ("add", "on", "history", "settings"):
            if m["view"] in ("history", "settings") and not await self.hub.is_admin(by):
                self.told = None # (it has turned to that page already)
                await self.put()
                return await self.hub.qoo.cmd("notify", by, text="That is for admins\nWhat was asked for here is not for everybody.")
            await self.show(m["view"])
        elif op in ("go", "bring"):
            r = await self.hub.qoo.cmd("widgets", by, "visit" if op == "go" else "bring", int(m["window"]))
            if r.get("ok"):
                return self.send("Q")
            await self.fill(trouble="It is not there any more, or not yours to have here")
        elif op == "take":
            _, w = await self.theirs(by, str(m.get("id")))
            if not w:
                return await self.fill(trouble="That one is not yours to take away")
            await self.hub.take(w, by)
            self.can_undo("put-back", w.id, f"“{library.plain(w.about.get('name'))}” was taken away")
            await self.show("on")
        elif op == "put-back":
            if self.hub.is_theirs(str(m["id"]), await self.hub.requester(by)) or await self.hub.is_admin(by):
                self.hub.bring_back(str(m["id"]), by)
            await self.fill()
        elif op == "list-again":
            if w := next((w for w in self.hub.off_the_list(await self.hub.requester(by), None) if w.slug == m.get("id")), None):
                was, back = w.name, w.back()
                self.hub.note("listed", by, name=back.name)
                return await self.fill(said=f"There is another “{was}” now, so this one is called “{back.name}”" if back.name != was else None)
            await self.fill()
        elif op == "put-here" and await self.hub.is_admin(by):
            await self.hub.put_here(str(m["id"]), self.place, by)
            await self.fill()
        elif op == "ask" and str(m.get("text", "")).strip():
            text = str(m["text"]).strip()[:2000]
            if re.fullmatch(r"https?://\S+", text) or "export default" in text:
                return await self.bring(text)
            if not await self.hub.may_have_made(by):
                return await self.fill(trouble="Only an admin can have widgets made here")
            if await self.hub.maker.look(): # (what it takes is said there)
                return await self.fill()
            self.send("Q")
            await self.hub.ask(text, by, self.place)
        elif op == "add":
            self.send("Q")
            await self.hub.add(m["id"], self.place, by=by)
        elif op == "add-link" and self.brought:
            self.send("Q")
            await self.hub.add_source(self.brought["source"], self.place, {"from": "link", "shared": True, "link": self.brought.get("link"), "hosts": self.brought["hosts"], "agreed": self.brought["hosts"],
                                                                              **({"qoo": True} if self.brought["qoo"] else {})}, by=by)
        elif op == "add-page" and self.page:
            self.send("Q")
            await self.hub.add_page(self.page, self.place, by)
        elif op == "check":
            await self.who_is_it(again=True)
        elif op == "forget":
            w, _ = await self.theirs(by, str(m.get("id"))) if str(m.get("id")).startswith("mine/") else (None, None)
            if not w:
                return await self.fill(trouble="That one is not yours to take off the list")
            name = w.name
            who = await self.hub.requester(by)
            off = w.off(key_of(who), name=who.get("name"))
            self.hub.note("forgotten", by, name=name, off=off)
            self.can_undo("list-again", off, f"“{name}” is off the list")
            await self.show("add")
        elif op == "closed":
            self.send("Q")

    def can_undo(self, op, id, text):
        self.undone = {"n": (self.undone or {"n": 0})["n"] + 1, "op": op, "id": id, "text": text, "since": time.monotonic()}

    of_one = {"call", "picture", "own-picture", "pictures", "ask-picture", "stop-picture", "save", "duplicate"}

    async def change(self, op, by, m):
        """Something about the one whose page is open."""
        id = str(m.get("id"))
        if op == "call":
            self.called.setdefault((by, id), {}).update({k: str(m[k] or "") for k in ("name", "about", "icon") if k in m})
        kept, w = await self.theirs(by, id)
        if not kept:
            return await self.fill(trouble="That one is not yours to change")
        if op == "call":
            if not (said := self.called.pop((by, id), None)): # (with a letter that came later)
                return
            self.hub.call(w or kept, **said)
            self.saved = [kept if s.id == id else s for s in self.saved]
            await self.put()
            self.hub.tell_others(self)
        elif op == "picture":
            if m.get("how") == "now":
                data = await w.picture(pictures.SIZE, pictures.SIZE) if w else b""
                if not (size := pictures.size(data)):
                    return await self.fill(trouble="It cannot be seen just now. Try again in a moment.")
                kept.give(data, kind="now", w=size[0], h=size[1])
            else:
                kept.give(None)
            await self.fill()
            self.hub.tell_others(self)
        elif op == "pictures": # (what is in the folders of whoever runs qoo is for admins, themselves)
            if not await self.hub.is_admin(by) or await self.hub.is_lent(by):
                return await self.fill()
            found = await self.hub.in_a_thread(pictures.newest, [os.path.expanduser("~/Pictures"), os.path.expanduser("~/Downloads")])
            self.files = {f"file:{hashlib.sha256(f'{path} {at}'.encode('utf-8', 'replace')).hexdigest()[:16]}": path for path, at in found}
            await self.fill(pictures=[{"url": url, "name": library.plain(os.path.basename(path), 60)} for url, path in self.files.items()])
        elif op == "own-picture":
            if "taking" in self.more: # (they pressed twice, or hold the keys down)
                return
            said = {k: v for k, v in self.more.items() if k == "pictures"}
            await self.fill(**said, taking=True)
            try:
                await self.hub.own_picture(kept, await self.hub.picture_from(str(m.get("from", "")), by, self.files))
            except (ValueError, net.Refused, net.NotAllowed) as e:
                return await self.fill(**said, trouble=str(e), of="own")
            finally:
                self.more.pop("taking", None)
            await self.fill(took=time.time_ns())
            self.hub.tell_others(self)
        elif op == "ask-picture":
            if not await self.hub.may_have_made(by):
                return await self.fill(trouble="Only an admin can have pictures drawn here", of="asked")
            if await self.hub.maker.look() or id in self.hub.drawing:
                return await self.fill()
            self.hub.draw(id, kept, str(m.get("text", "")).strip()[:500], await self.hub.name_of(by))
            await self.fill()
        elif op == "stop-picture":
            if id in self.hub.drawing:
                self.hub.drawing[id]["task"].cancel()
        elif op == "save" and isinstance(w, Widget):
            if await self.hub.save(w, by, m):
                return await self.fill() # (what is in the way of it is on the page)
            await self.fill(said=f"“{library.plain(w.about['name'])}” is among those that can be added")
        elif op == "duplicate" and isinstance(w, Widget):
            copy = await self.hub.duplicate(w)
            for _ in range(60): # (it has a page once it is there to be seen)
                if copy.gone or copy.shown and any(f["id"] == copy.id for f in (await self.look()).values()):
                    break
                await asyncio.sleep(0.05)
            await self.show("one", copy.id)
            self.more["said"] = "This is the copy. What is it called?"
            await self.put()

    brought = page = None

    async def bring(self, text):
        """One that somebody shared: looked at before it is added."""
        self.brought = self.page = None
        link, asked = None, text
        try:
            if "export default" not in text:
                link = raw_link(text)
                data, kind = await self.hub.in_a_thread(net.fetch, link, lambda host, home: not home, 512 * 1024)
                text = net.text_of(data, kind)
            if "export default" not in text:
                raise ValueError("there is no widget at that address")
            report = await Check(self.hub, text, {}, {}).run()
            if report["error"]:
                raise ValueError("it does not run: " + report["error"].split("\n")[0])
        except net.Unreachable:
            return await self.fill(trouble="Couldn’t open this link. Check the address and your connection, then try again.")
        except (net.Refused, net.NotAllowed, ValueError) as e:
            self.page = page.address(asked) if link else None
            if self.page: # (then it is the page itself they mean)
                if not page.browser():
                    return await self.fill(trouble="That is a page, not a widget, and there is no browser here (Chromium or one like it) to show it")
                return await self.fill(page={"url": self.page, "host": net.host_of(self.page)})
            return await self.fill(trouble=str(e)[:200])
        url = "brought:" + hashlib.sha256(text.encode()).hexdigest()[:12]
        self.brought = {"source": text, "link": link, "hosts": report["hosts"], "qoo": report["qoo"], "url": url, "picture": report.get("picture", b"")}
        await self.fill(brought={**library.meta(text), "hosts": report["hosts"], "qoo": report["qoo"], "picture": url, "link": link})


# What is asked for when a widget is to have a picture.
PICTURE = """They want a picture that stands for a widget in a list of many, and not a widget: one still drawing,
in a complete new file with `size: [320, 200]` and `look: "clear"`. Fill all of it, to its edges, with a background of its
own (no card, no frame, no rounded corners). One thing that says what the widget is for, large and simple, in a few colours
that go well together: shapes in a Canvas, or Boxes and Icons. No text, or one short word at most. It is shown small, about
260 points wide: nothing fine. Nothing that moves, nothing to press, no useStore, no useFetch, no settings, no Image."""


def read_picture(path):
    """(One that nobody else decides what it is: an ordinary file, and not too large.)"""
    return library.read(path, pictures.MOST) if os.path.isfile(path) else None


def raw_link(url):
    """The file itself, where the address is that of a page around it."""
    m = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/blob/(.+)", url)
    if m:
        return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(r"https://gist\.github\.com/([^/]+/[0-9a-f]+)/?", url)
    if m:
        return f"https://gist.githubusercontent.com/{m.group(1)}/raw"
    return url


class Hub:
    def __init__(self):
        self.qoo = qoo.Qoo()
        self.widgets, self.galleries = {}, {}
        self.last_widgets, self.last_pages = {}, {}
        self.built_in = os.path.join(HERE, "library")
        with open(os.path.join(HERE, "API.md")) as f:
            self.maker = maker.Maker(f.read(), log)
        self.maker.changed = self.maker_changed
        self.history = history.History(log)
        self.took = {} # id → the person who took it away, since this has been running
        self.took_by = library.who_took() # id → their key, if they are known for longer
        self.keys = {} # person → their key
        self.whose = {} # id of one that was saved → the person, if they are not
        self.undone = set()
        self.drawing = {} # id of one that a picture is being drawn for → {step, task}
        self.held = {} # id → one that is kept back (see fits)
        self.scratch = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "qoo-widgets")
        os.makedirs(self.scratch, mode=0o700, exist_ok=True)
        self.tasks = set()
        self.cache = {} # url → (when, what, how much, where it went for it)
        self.threads = concurrent.futures.ThreadPoolExecutor(24) # (for what waits for others)
        self.fetches = {}
        self.loops = {}
        self.latest = {}
        self.previews = {}
        self.thumbs = asyncio.Semaphore(5)
        self.lid = []

    def soon(self, work):
        task = asyncio.ensure_future(work)
        self.tasks.add(task)

        def done(t):
            self.tasks.discard(t)
            if not t.cancelled() and t.exception():
                log("trouble:", repr(t.exception()))
        task.add_done_callback(done)
        return task

    def maker_changed(self):
        """Widgets can be made now, or cannot any more: wherever somebody has that before them, it says so."""
        for w in self.widgets.values():
            if isinstance(w, Widget):
                w.look_again()
        for g in self.galleries.values():
            self.soon(g.put())

    def in_a_thread(self, what, *args):
        return asyncio.get_running_loop().run_in_executor(self.threads, what, *args)

    # what widgets share: one fetch of an address does for all who want it

    async def fetch(self, url, how, every, allowed, fresh=False):
        host = net.host_of(url)
        if not allowed(host, None):
            raise net.NotAllowed(host, net.named_home(host))
        found = await self.in_a_thread(net.addresses, host, 443)
        if not allowed(host, found[1]):
            raise net.NotAllowed(host, found[1])
        key = (url, how)
        got = self.cache.get(key)
        if got and not fresh and time.monotonic() - got[0] < max(every * 0.9, 8) and all(allowed(*place) for place in got[3]):
            return got[1]
        first = key not in self.fetches
        if first:
            self.fetches[key] = asyncio.ensure_future(self.fetch_now(url, how, allowed))
            self.fetches[key].add_done_callback(lambda t: (self.fetches.pop(key, None), t.cancelled() or t.exception()))
        try:
            what, size, way = await asyncio.shield(self.fetches[key])
        except net.NotAllowed:
            if first:
                raise
            way = None
        # It may have been sent on to an address that was agreed to for another widget, and not for
        # this one (or the other way round): then this one goes by itself, as far as it may.
        if not first and (way is None or not all(allowed(*place) for place in way)):
            return (await self.fetch_now(url, how, allowed))[0]
        now = time.monotonic()
        self.cache.pop(key, None) # (so that the oldest is the first)
        self.cache[key] = (now, what, size, way)
        while len(self.cache) > 300 or sum(c[2] for c in self.cache.values()) > 32 << 20 or now - next(iter(self.cache.values()))[0] > 7200:
            self.cache.pop(next(iter(self.cache)))
        return what

    async def fetch_now(self, url, how, allowed):
        """(what came, how much that is, and the places it went to for it, as `allowed` is asked)"""
        way = []

        def asked(host, at_home):
            way.append((host, at_home))
            return allowed(host, at_home)
        accept = {"json": "application/json, */*;q=0.5", "feed": "application/rss+xml, application/atom+xml, application/xml, */*;q=0.5"}.get(how, "*/*")
        data, kind = await self.in_a_thread(net.fetch, url, asked, net.MOST, 15, accept)
        if how == "json":
            try:
                return json.loads(data), 4 * len(data), way # (as it is kept it is larger)
            except (ValueError, RecursionError):
                raise ValueError("what came is no JSON") from None
        if how == "feed":
            return await self.in_a_thread(feed.parse, data, url), len(data) // 4, way
        return (data if how == "bytes" else net.text_of(data, kind)), len(data), way

    def listen(self, runner, what):
        if what in self.latest:
            runner.tell(op=what, data=self.for_whom(runner, what))
        if what not in self.loops:
            self.loops[what] = self.soon(self.keep_telling(what))

    async def keep_telling(self, what):
        """For as long as somebody listens."""
        sampler = system.System() if what == "system" else None
        await asyncio.sleep(0.3)
        while True:
            who = [r for r in self.runners() if what in r.listens]
            if not who:
                self.loops.pop(what, None)
                self.latest.pop(what, None)
                return
            before = self.latest.get(what)
            self.latest[what] = sampler.sample() if sampler else await self.look_at_qoo()
            if self.latest[what] != before:
                for r in who:
                    r.tell(op=what, data=self.for_whom(r, what))
            await asyncio.sleep(2 if sampler else 3)

    checks = ()

    def runners(self):
        return [*self.widgets.values(), *self.galleries.values(), *self.checks]

    async def look_at_qoo(self):
        people, desktops, windows = [await self.qoo.cmd(c) for c in ("people", "desktops", "windows")]
        return {"people": people.get("people", []), "screens": desktops.get("screens", []), "windows": windows.get("windows", [])}

    def for_whom(self, runner, what):
        """A widget can be seen by everybody who may see its desktop: of others it only says
        that they are there, not what is on them. And what is kept from somebody, or was opened to
        somebody, by name, it does not say at all: whoever reads it here may be the one."""
        all_ = self.latest[what]
        if what == "system": # (one that somebody shared, or an agent made, does not need to know which computer this is)
            about = getattr(runner, "about", {})
            return {**all_, "host": SOME["host"]} if about.get("shared") or about.get("told") else all_
        its = next((w for w in all_["windows"] if runner.process and w.get("pid") == runner.process.pid), {})
        spot = lambda of: (of.get("output"), of.get("home"), of.get("archive")) # (a desktop of somebody's own is on no screen)
        screen, on, there = its.get("output"), its.get("desktop"), spot(its)
        desktops = []
        if "home" in its and "access" not in its:
            whose = next((p.get("name") for p in all_["people"] if p.get("id") == its["home"]), None)
            desktops.append({"name": f"{whose}’s own" if whose else "Here", "index": on, "windows": sum(spot(w) == there and w.get("desktop") == on for w in all_["windows"]), "showing": True, "here": True})
        if "access" not in its: # (or people read it who may not look at what is around it)
            for s in all_["screens"]:
                for i, name in enumerate(s["names"]) if s["output"] == screen else ():
                    said = s["access"][i]
                    if i + 1 == on or said["everyone"] == "default" and not said["people"] and not s["closed"][i]:
                        desktops.append({"name": not s["made_for"][i] and name or str(i + 1), "index": i + 1, "windows": len(s["windows"][i]), "showing": s["current"] == i + 1, "here": i + 1 == on})
        windows = [{"id": w["id"], "title": w.get("title"), "app": w.get("app_id"), "desktop": on} for w in all_["windows"]
                   if desktops and spot(w) == there and w.get("desktop") == on and not w.get("widget") and "access" not in w]
        people = []
        for p in all_["people"]:
            if not p.get("here"):
                continue
            with_it = bool(its) and spot(p) == there
            one = {"name": p.get("name"), "color": p.get("color"), "here": True, "agent": bool(p.get("agent")), "desktop": p.get("desktop") if with_it else None}
            if one["agent"]: # (what it does can be about what is on its desktop: only if that is for whoever reads it here)
                doing = p.get("doing") if p.get("desktop_open") or with_it and "home" in its else None
                one.update(paused=bool(p.get("paused")), doing=doing and {**doing, "since": 1000 * doing["since"]})
            people.append(one)
        return {"people": people, "desktops": desktops, "windows": windows}

    async def people(self):
        people = (await self.qoo.cmd("people")).get("people", [])
        if people:
            self.follow_names(people)
        return people

    # whose something is, for longer than they are here

    def follow_names(self, people):
        """Somebody can be called something else from now on, or be forgotten: what was theirs goes along."""
        now = {p["id"]: key_of(p) for p in people}
        for id, was in list(self.keys.items()):
            key = now.get(id)
            if was and was != key and (key or was[0] == "n"): # (one at the main screen is the one with that cursor, whenever there is one)
                self.keys.pop(id)
                library.known_as(was, key, next((p["name"] for p in people if p["id"] == id), None))
                self.took_by = {i: key if k == was else k for i, k in self.took_by.items() if key or k != was}
        self.keys.update({id: key for id, key in now.items() if key})

    def is_theirs(self, id, who):
        """Did they take it away?"""
        key = key_of(who)
        return bool(who) and (self.took.get(id) == who.get("id") or key is not None and self.took_by.get(id) == key)

    def yours(self, w, who):
        """Did they save it? (If nobody knows who did, that is for admins.)"""
        if key := w.by.get("key"):
            return key == key_of(who)
        return self.whose[w.id] == who.get("id") if w.id in self.whose else bool(who.get("admin"))

    def may(self, w, who):
        return bool(who.get("admin")) or self.yours(w, who)

    def off_the_list(self, who, most=12):
        """Those that were taken off the list and can be put on it again by whoever that is."""
        key, all_ = key_of(who), [w for w in library.saved("off") if isinstance(w.about.get("off"), dict)]
        mine = [w for w in all_ if who.get("admin") or key and key in (w.about["off"].get("key"), w.by.get("key"))]
        return sorted(mine, key=lambda w: -os.stat(w.dir).st_mtime)[:most]

    @staticmethod
    def in_folder(name):
        try:
            return os.listdir(os.path.join(library.home(), name))
        except OSError:
            return []

    # what they are called, and how they look in the lists

    def call(self, w, **said):
        """(`w`: one on a desktop, or as it is kept.)"""
        (w if isinstance(w, library.Named) else w.kept).call(**said)
        if not isinstance(w, library.Named):
            w.titled()

    def tell_others(self, but=None):
        """Another list may have it on it, too."""
        for g in self.galleries.values():
            if g is not but and g.view in ("add", "on", "one"):
                self.soon(g.fill(**g.more))

    def near(self, w):
        """What others are called, as far as whoever sees this one can know."""
        home = where(w.about.get("kept")).get("home")
        return [o.about.get("name") or "" for o in self.widgets.values() if where(o.about.get("kept")).get("home") in (None, home)]

    def same(self, w, who, name=None):
        """Is there one of that name among those that were saved? Then what there is to say of it, for whoever saves another."""
        name, all_ = name or w.kept.name, library.saved()
        there = next((s for s in all_ if s.name.casefold() == name.casefold()), None)
        if not there or there.source() == w.kept.source() and self.may(there, who):
            return None
        return {"id": there.id, "name": there.name, "may": self.may(there, who), "by": None if self.yours(there, who) else there.by.get("name"), "free": library.free(name, [s.name for s in all_])}

    async def save(self, w, by, m):
        """Among those that can be added again. What is in the way of that, if something is (see `same`)."""
        who, name = await self.requester(by), None
        if str(m.get("as") or "").strip():
            name = library.plain(m["as"])
        same = self.same(w, who, name)
        if same and not (m.get("replace") and same["may"]):
            if by:
                return same
            name = same["free"] # (there is nobody to be asked)
        called = (name or w.kept.name).casefold()
        over = next((s for s in library.saved() if s.name.casefold() == called), None)
        key, off = key_of(who), None
        whose = over.by if over and over.by else {**({"key": key} if key else {}), **({"name": who["name"]} if who.get("name") else {})}
        new, off = library.save_mine(w.kept, name, whose, over, key, who.get("name"))
        if not key and who.get("id") and not over:
            self.whose[new.id] = who["id"]
        if name and by:
            self.call(w, name=name) # (it is that one now)
        w.saved = new.id
        w.note("saved", by, **({"off": off, "text": "in the place of the one before"} if off else {}))
        self.tell_others()
        return None

    async def to_give(self, w):
        """Its file, for somebody else: with the name, the description and the icon that it was given here, if it still runs like that."""
        source = w.kept.source()
        new = library.dressed(source, w.about)
        if new != source:
            report = await Check(self, new, w.about, {}).run()
            says = report.get("widget") or {}
            if report["error"] or any(says.get(k) != v for k, v in library.given(w.about).items()):
                return source
        return new

    _icons = None

    def icons(self):
        """What the icons are called that there are: one that has several names, with all of them in one line."""
        if self._icons is None:
            bin = os.path.realpath(shutil.which(runtime()) or runtime())
            places = [os.environ.get("QOO_WIDGETS_SHARE"), os.path.join(os.path.dirname(bin), "..", "share", "qoo-widgets"), "/opt/qoo-widgets/share"]
            text = next((t for t in (library.read(os.path.join(p, "icons.txt")) for p in places if p) if t), "")
            drawn = {}
            for name, _, lines in (line.partition("\t") for line in text.splitlines()):
                if lines:
                    drawn.setdefault(lines, []).append(name)
            self._icons = [" ".join(names) for names in drawn.values()]
        return self._icons

    async def picture_from(self, said, by, files):
        """The bytes of a picture that somebody chose: one of `files`, what they copied, or from an address. (By the path it has here: that is for admins.)"""
        if said == "copied":
            return await self.copied(by)
        path = files.get(said)
        if not path and (said.startswith(("/", "~/", "file://"))):
            if not await self.is_admin(by) or await self.is_lent(by):
                raise ValueError("Only an admin can take a picture from this computer")
            path = os.path.expanduser(urllib.parse.unquote(said.removeprefix("file://")))
        if path:
            data = await self.in_a_thread(read_picture, path)
            if data is None:
                raise ValueError("It cannot be read, or it is larger than 24 MB")
            return data
        if not re.fullmatch(r"https?://\S+", said):
            raise ValueError("That is no address. It begins with https://")
        try:
            return (await self.in_a_thread(net.fetch, said, lambda host, at_home: not at_home, net.MOST, 15, "image/png, image/jpeg, image/webp, image/*;q=0.5"))[0]
        except net.NotAllowed:
            raise ValueError("That is an address in the network at home, which widgets do not reach by themselves") from None
        except net.Unreachable:
            raise ValueError("There was no answer from there. Check the address and the connection.") from None

    async def has_copied(self, by):
        """Is there a picture on that one's clipboard? (None: it is an agent's, or qoo does not say.) Nothing of it is read for this."""
        return None if await self.is_lent(by) else (await self.qoo.cmd("clip", by, "formats")).get("png")

    not_copied = {"that picture is too large": "That picture is too large: 8 MB, at most", "incomplete or invalid PNG picture": "That is no picture that can be shown",
                  "the app it was copied in does not answer": "The app it was copied in does not answer", "too many pictures being read": "Other pictures are on their way. Try again in a moment."}

    async def copied(self, by):
        """The picture on the clipboard of whoever pressed. It comes in pieces, on a line of its own: whatever else is asked on one gives up the rest."""
        if not by or await self.is_lent(by):
            raise ValueError("Only a person can use what they copied")
        line, data, what = qoo.Qoo(), bytearray(), "png-read"
        try:
            if (await line.cmd("clip", by, "formats")).get("png") is False:
                raise ValueError("There is no picture on your clipboard")
            while what:
                r = await line.cmd("clip", by, what, patience=20) # (qoo waits for the app, for 15 seconds at most)
                if not r.get("ok"):
                    raise ValueError(self.not_copied.get(r.get("error"), "It could not be read to its end. Try it again."))
                data += base64.b64decode(r["data"])
                what = r["more"] and "png-next"
            return bytes(data)
        finally:
            line.drop()

    async def drawn(self, data, most, cut=None):
        """That picture, drawn by a process of its own and as large as it is wanted: (data, size), or None if it cannot be."""
        size = pictures.size(data)
        if not size or min(size) < 1:
            return None
        shown = Shown(self, data, size, most, cut)
        report = await shown.run()
        if report["error"] or not report.get("picture"):
            return None
        if (empty := self.empty.get(shown.size)) is None: # (so it looks if there is nothing in it that can be drawn)
            empty = self.empty[shown.size] = (await Shown(self, b"", size, most, cut).run()).get("picture")
            while len(self.empty) > 50:
                self.empty.pop(next(iter(self.empty)))
        return None if report["picture"] == empty else (report["picture"], pictures.size(report["picture"]))

    empty = {}

    async def own_picture(self, kept, data, **said):
        """`data`: whatever somebody says is a picture. It is never looked into here."""
        size = pictures.size(data)
        if size and max(size) > pictures.LARGEST and data[:2] != b"\xff\xd8":
            raise ValueError(f"That picture is too large: {pictures.LARGEST} points to a side, at most")
        async with self.few:
            came = await self.drawn(data, pictures.SIZE)
        if not came:
            raise ValueError("That is no picture that can be shown. " + pictures.ALL_KINDS + ".")
        kept.give(came[0], **{"kind": "own", **said}, w=came[1][0], h=came[1][1])

    async def small(self, path):
        """One of the pictures on this computer, as small as it is in a list."""
        data = await self.in_a_thread(read_picture, path)
        async with self.thumbs:
            came = data and await self.drawn(data, 400, (200, 128))
        return came[0] if came else b""

    def draw(self, id, kept, text, name):
        """Has a picture drawn for that one. (It goes on if nobody waits for it; what came of it is in the history.)"""
        n = self.history.add("pictured", who=name, id=None if id.startswith("mine/") else id, name=kept.name, text=text or "From its name and what it is for",
                             model=self.maker.called(), effort=self.maker.effort, account=self.maker.account, end="making")
        now = self.drawing[id] = {"step": "Thinking"}

        async def work():
            began, took, trouble = time.monotonic(), {}, None
            try:
                source = await self.drawing_of(kept, text, now, lambda more, times: (took.update({k: round(took.get(k, 0) + v, 5) for k, v in more.items() if k != "first"}), self.history.more(n, **took, times=times)))
                there = next((w for w in library.saved() if w.id == id), None) if id.startswith("mine/") else self.widgets[id].kept if id in self.widgets else None
                if there:
                    there.give(source, kind="asked", w=640, h=400, text=text)
                self.history.more(n, end="kept" if there else "dismissed", waited=round(time.monotonic() - began, 1))
            except (maker.Failed, OSError) as e:
                log(f"picture for {id}: {e} {getattr(e, 'detail', '')}")
                trouble = str(e) if isinstance(e, maker.Failed) else f"It could not be saved: {e.strerror or e}."
                self.history.more(n, end="failed", why=trouble, waited=round(time.monotonic() - began, 1))
            except asyncio.CancelledError:
                self.history.more(n, end="stopped")
            finally:
                self.drawing.pop(id, None)
            for g in self.galleries.values():
                if g.view == "one" and g.one == id:
                    self.soon(g.fill(**({"trouble": trouble, "of": "asked"} if trouble else {"drawn": n})))
        now["task"] = self.soon(work())

    async def drawing_of(self, kept, text, now, spent):
        says = {**kept.says(), **library.given(kept.about)}
        words = PICTURE + f"\n\nThe widget is called: {says['name']}\nWhat it is: {says.get('about') or library.last_asked(kept.about) or 'nobody has said'}" + (f"\nWhat they want to see: {text}" if text else "")

        def step(what):
            now["step"] = what
            for g in self.galleries.values():
                if g.view == "one":
                    self.soon(g.put())
        begun = []
        answer, more = await self.maker.ask(words, lambda said: begun or (begun.append(1), step("Drawing")))
        spent(more, 1)
        source = maker.clean(answer)
        for attempt in range(3):
            step("Looking at it" if not attempt else "Putting it right")
            async with self.few:
                report = await Check(self, source, {}, {}, allowed=lambda host, at_home: False).run()
            problem = report["error"] or (None if library.meta(source)["size"] == [320, 200] else "its size has to be [320, 200]")
            if not problem:
                return report["picture"]
            if attempt == 2:
                break
            answer, more = await self.maker.ask(f"The file:\n\n{source}\n\nIt was to be this: {words}\n\nWhen it ran, this went wrong:\n{problem}")
            spent(more, attempt + 2)
            source = maker.apply(source, answer)
        raise maker.Failed("It did not work, and two repairs did not help. Try again, or say it another way.", problem)

    async def person(self, by):
        """Whose cursor that is. (The number of a cursor is the next one's when somebody has left.)"""
        return next((p["id"] for p in await self.people() if by and p.get("cursor") == by), None)

    async def cursor_of(self, person):
        """The one they have by now, if they are here."""
        return next((p.get("cursor") for p in await self.people() if p["id"] == person), None) if person else None

    async def requester(self, by):
        """(By nobody: that is from the control socket.)"""
        if not by:
            return {"admin": True}
        return next((p for p in await self.people() if p.get("cursor") == by), {})

    async def is_admin(self, by):
        return (await self.requester(by)).get("admin", False)

    async def is_lent(self, by):
        """Is that the cursor of an agent, or a person's that was lent to one? (Somebody with a screen
        of their own has a share too, but is the one it is for.)"""
        return any(p.get("cursor") == by and (p.get("agent") or p.get("share") and not p.get("audience")) for p in await self.people())

    def note(self, what, by, **said):
        n = self.history.add(what, **said)

        async def who():
            self.history.more(n, who=await self.name_of(by))
        if by:
            self.soon(who())

    async def may_have_made(self, by):
        """What is made on request is made with the account of whoever runs qoo: that can be for
        admins only (the setting widgets_ask)."""
        return not await self.only_admins() or await self.is_admin(by)

    async def only_admins(self):
        return ((await self.qoo.cmd("settings")).get("settings") or {}).get("widgets_ask") == "admins"

    async def name_of(self, by):
        for c in (await self.qoo.cmd("cursors")).get("cursors", []):
            if c.get("id") == by:
                return c.get("name")
        return None

    async def preview(self, id):
        for w in library.library(self.built_in):
            if w["id"] != id:
                continue
            source = library.read(w["file"])
            # (Sharp on a card and on its own page, and no larger: the gallery has all of them in memory.)
            scale = min(2, 600 / max(w["size"][0], 1), 360 / max(w["size"][1], 1))
            key = hashlib.sha256(f"{source}{os.stat(runtime()).st_mtime} {scale}".encode()).hexdigest()[:16]
            path = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "qoo-widgets", key + ".png")
            if not os.path.exists(path):
                if key not in self.previews:
                    async def make():
                        async with self.few:
                            report = await Check(self, source, {"settings": w.get("settings", {})}, {}, sample=True, scale=scale).run()
                        if report.get("picture") and not report["error"]:
                            library.write(path, report["picture"])
                    self.previews[key] = asyncio.ensure_future(make())
                task = self.previews[key]
                try:
                    await task
                finally:
                    # Other waiters may already have retried a failed preview.
                    if self.previews.get(key) is task:
                        del self.previews[key]
            try:
                with open(path, "rb") as f:
                    return f.read()
            except OSError:
                return b""
        return b""

    # widgets coming and going

    def run(self, kept, show_to=None):
        w = self.widgets[kept.id] = (Page if kept.about.get("page") else Widget)(self, kept)
        w.show_to = show_to
        self.soon(w.run())
        return w

    async def to_page(self, w, what, places):
        url = page.address(what)
        if not url:
            library.write(os.path.join(w.kept.dir, "page.html"), page.wrap(what, places))
        self.widgets.pop(w.id, None)
        await w.end()
        w.about["page"] = {"url": url, **({} if url else {"places": places})}
        w.kept.save()
        self.run(w.kept)

    def room(self):
        if len(self.widgets) >= MOST:
            raise Full(f"There are {len(self.widgets)} widgets: take one away first.")

    async def add_page(self, url, place, by):
        """A page by itself, for which there never was a widget."""
        self.room()
        name = net.host_of(url).removeprefix("www.")
        w = self.run(library.Kept.new({"name": name, "kept": await self.at(place, by) + "width=720\nheight=520\n", "trial": None, "page": {"url": url}, "size": [720, 520]}), by)
        self.note("added", by, id=w.id, name=name, text="a page")

    async def ask(self, text, by, place=None):
        self.room()
        kept = library.Kept.new({"name": "New widget", "kept": await self.at(place, by), "trial": {"base": None}})
        who = await self.requester(by)
        name = await self.name_of(by) if by else None
        w = self.run(kept, by)
        w.requested_by(who)
        self.soon(w.make(text, name))
        return w

    async def at(self, place, by):
        """Where a new one goes: about there, or else near whoever asks for it. If that is a desktop
        of somebody's own, it is kept by what qoo calls that, before anything is written."""
        near = {"near": 1, "by": by or None}
        for said in ({k: place[k] for k in ("output", "desktop", "home", "x", "y") if k in place} if place else {}, {}):
            home = (await self.qoo.cmd("widget-door", text=words({**said, **near}))).get("home")
            if home:
                return words({"home": home, **({k: said[k] for k in ("x", "y") if k in said} if "home" in said else {}), **near})
            if "home" not in said: # (else it has gone, or is closed to them: then where they are)
                return words({**said, **near})

    async def fits(self, w):
        """Is the desktop there that it belongs on? One of somebody's own may be known to nobody any
        more, or qoo is an older one that knows of none. Then it is not shown in another place, but
        kept back; an admin finds it in the list of those on the desktops."""
        if "home" not in where(w.about.get("kept")):
            return True
        if (await self.qoo.cmd("widget-door", text=w.about["kept"])).get("home"):
            return True
        if self.widgets.get(w.id) is w and not self.qoo.ended:
            self.widgets.pop(w.id)
            self.held[w.id] = w.kept
            w.gone = True
            log(f"{w}: is kept back, as the desktop it belongs on is not known here")
        return False

    async def put_here(self, id, place, by):
        """One that was kept back, on a desktop there is. Whose it is, and who may do what with it, stays as it was."""
        self.room()
        if not (kept := self.held.get(id)):
            return
        said = where(kept.about["kept"])
        kept.about["kept"] = words({k: said[k] for k in ("width", "height", "owner", "limits", "shared") if k in said}) + await self.at(place, by)
        if self.held.pop(id, None):
            kept.save()
            self.note("back", by, id=id, name=kept.about.get("name"))
            self.run(kept, by)

    async def add(self, id, place=None, settings=None, by=None, **more):
        for w in library.library(self.built_in):
            if w["id"] == id:
                return await self.add_source(library.read(w["file"]), place, by=by, about={
                    "from": id, "settings": {**w.get("settings", {}), **(settings or {})}, **{k: w[k] for k in ("hosts", "home", "agreed", "qoo", "shared", "told", "own", "last") if w.get(k)}, **more},
                    like=library.Saved(id[5:]) if w["mine"] else None)
        raise KeyError(id)

    async def add_source(self, source, place=None, about=None, trial=False, by=None, like=None):
        """(`like`: one that was saved, which it is a copy of.)"""
        self.room()
        about = dict(about or {})
        store = about.pop("store", None)
        kept = library.Kept.new({"kept": await self.at(place, by), "trial": {"base": None} if trial else None, **about})
        if store:
            kept.data = store
            kept.save_data()
        kept.add_version(source)
        if like:
            kept.taken_over(like)
        # No await between scheduling the window and setting trial chrome. The
        # first frame needs the requester's button sizes and the above flag.
        who = await self.requester(by)
        w = self.run(kept, None if kept.about.get("agent") else by) # (what an agent adds is not put before anybody)
        w.asker = who.get("id")
        self.note("added", by, id=w.id, name=kept.about["name"], text="from a link" if kept.about.get("shared") else "by an agent" if kept.about.get("agent") else "to try" if trial else None)
        if trial:
            w.requested_by(who)
            w.trial()
        return w

    async def duplicate(self, w, show_to=None):
        self.room()
        at = {**where(w.about.get("kept")), "near": 1}
        about = {k: v for k, v in json.loads(json.dumps(w.about)).items() if k not in ("asks", "version", "trial", "made", "picture")}
        about["own"] = {**library.given(w.about), "name": library.free(w.kept.name, self.near(w))}
        if last := library.last_asked(w.about):
            about["last"] = last
        kept = library.Kept.new({**about, "kept": words(at), "trial": None, **({"changed": True} if w.about["asks"] else {})})
        kept.data = json.loads(json.dumps(w.kept.data))
        kept.save_data()
        kept.add_version(w.kept.source())
        if (w.kept.picture() or {}).get("kind") in ("own", "asked"): # (how the other one looked at some time is not how this one does)
            kept.taken_over(w.kept)
        return self.run(kept, show_to)

    async def take(self, w, by, where_it_was=None):
        """Somebody takes it away. (It can come back for a week. `where_it_was`: "removed" or "dismissed"
        there, and not in a list; then it can be put back from that place for a moment.)"""
        who = await self.requester(by)
        window = None
        if where_it_was and who.get("id") and w.kept.source() and not await self.is_lent(by):
            window = await w.window() if isinstance(w, Widget) else None
        if self.widgets.get(w.id) is not w: # (somebody else did, or they pressed twice)
            return
        self.took[w.id], name = who.get("id"), w.about.get("name")
        if key := key_of(who):
            self.took_by[w.id] = key
        if where_it_was != "dismissed":
            self.note("removed", by, id=w.id, name=name)
        await self.remove(w, key, who.get("name"))
        if window and window.get("kept"):
            undone = Undone(self, w, window, library.plain(name))
            undone.touch, undone.show_to = bool(who.get("touch")), by
            self.undone.add(undone)
            self.soon(undone.run())

    def bring_back(self, id, by):
        self.room()
        kept = library.Kept.back(id)
        if not kept:
            return None
        self.took.pop(id, None), self.took_by.pop(id, None)
        for undone in self.undone:
            if undone.id == id:
                undone.send("Q")
        self.note("back", by, id=id, name=kept.about.get("name"))
        w = self.run(kept, by)
        if kept.about.get("trial"):
            w.trial()
        return w

    async def remove(self, w, key=None, name=None):
        if self.widgets.get(w.id) is not w:
            return
        if isinstance(w, Widget):
            w.decided("dismissed") # (what was on trial)
        self.widgets.pop(w.id, None)
        await w.end()
        w.kept.remove(key, name)
        for id in library.expire_removed():
            self.took.pop(id, None), self.took_by.pop(id, None)

    async def gallery(self, by, place, view=None, one=None):
        person = await self.person(by)
        if not person:
            return
        current = self.galleries.get(person)
        if current and (not current.process or current.process.returncode is None):
            current.by, current.place = by, place
            if view:
                await current.show(view, one)
            elif current.view == "add": # (it may be long ago that they opened it)
                self.soon(current.get_ready())
            if current.process:
                for w in (await self.qoo.cmd("windows")).get("windows", []):
                    if w.get("pid") == current.process.pid:
                        if place and place.get("home"):
                            if place["home"] != f"person:{w.get('home')}":
                                await self.qoo.cmd("send", w["id"], "screen", place["home"].replace("person", "home"))
                        elif place and place.get("desktop") and (w.get("output"), w.get("desktop")) != (place.get("output"), place["desktop"]):
                            await self.qoo.cmd("send", w["id"], "screen", place["output"]) # (it was left somewhere else)
                            await self.qoo.cmd("send", w["id"], "desktop", place["desktop"])
                        return await self.qoo.cmd("focus", by, w["id"])
            return # the window is still opening
        g = self.galleries[person] = Gallery(self, by, person, place, view or "add")
        g.one = one
        self.soon(g.run())

    # from outside: qoo-widgets, qoo's menu, agents

    async def command(self, m):
        op, id = m.get("op"), m.get("id")
        w = self.widgets.get(id) if id else None
        if id and op not in ("add", "back") and not w and not (op in ("name", "picture") and str(id).startswith("mine/")):
            return {"ok": False, "error": f"there is no widget {id}"}
        if op == "list":
            return {"ok": True, "held": list(self.held), "widgets": [{"id": w.id, "name": w.about.get("name"), "from": w.about.get("from"), "place": {k: v if k != "home" else True for k, v in where(w.about.get("kept")).items()},
                                             "version": w.about["version"], "trial": bool(w.about.get("trial")), "busy": bool(w.busy),
                                             "state": (w.chrome or {}).get("state"), "why": (w.chrome or {}).get("why"), "needs": ((w.chrome or {}).get("needs") or {}).get("text"), "hosts": w.about["hosts"],
                                             "asks": [{"name": n, **{k: v for k, v in a.items() if k != "page"}} for n, a in getattr(w, "asks_for", {}).items()]} for w in self.widgets.values()]}
        if op == "library":
            return {"ok": True, "widgets": library.library(self.built_in)}
        if op == "open":
            await self.gallery(int(m.get("by") or 1), m.get("place"))
        elif op == "ask":
            if await self.maker.look():
                return {"ok": False, "error": self.maker.told("Making a widget", await self.is_admin(m.get("by")))["text"]}
            w = await self.ask(str(m["text"]), m.get("by"), m.get("place"))
            return {"ok": True, "id": w.id}
        elif op == "add":
            try:
                w = await self.add(id, m.get("place"), m.get("settings"), m.get("by"))
            except KeyError:
                return {"ok": False, "error": f"there is no {id} in the library"}
            return {"ok": True, "id": w.id}
        elif op == "try":
            report = await Check(self, m["source"], w.about if w else {}, w.kept.data if w else {}, allowed=w.allowed if w else None).run()
            report.pop("picture", None)
            if report["error"]:
                return {"ok": False, "error": report["error"], "report": report}
            if w:
                w.requested_by(await self.requester(m.get("by")))
                w.about["trial"], w.about["changed"] = w.about.get("trial") or {"base": w.about["version"]}, True
                w.kept.add_version(m["source"], m.get("text"), m.get("name"))
                w.load(m["source"])
                w.trial()
            else:
                w = await self.add_source(m["source"], m.get("place"), {"hosts": report["hosts"]}, trial=True, by=m.get("by"))
            return {"ok": True, "id": w.id, "report": report}
        elif op == "check":
            check = Check(self, m["source"], {}, m.get("data") or {}, sample=bool(m.get("sample")))
            self.checks = (*self.checks, check)
            try:
                report = await check.run()
            finally:
                self.checks = tuple(c for c in self.checks if c is not check)
            if report.get("picture") and m.get("shot"):
                library.write(m["shot"], report["picture"])
            report.pop("picture", None)
            return {"ok": not report["error"], "report": report}
        elif op == "source":
            return {"ok": True, "source": w.kept.source(), "data": w.kept.data, "about": w.about}
        elif op == "read":
            return {"ok": True, "store": w.kept.data, "settings": w.about["settings"], "changes": getattr(w, "changes", 0)}
        elif op == "put":
            if not isinstance(w, Widget):
                return {"ok": False, "error": "that is a page, with nothing to put in"}
            w.put(self.values_of(m, "store"))
        elif op in ("name", "picture"): # (also for what brings a picture from somewhere else: see the README)
            kept = w.kept if w else next((s for s in library.saved() if s.id == id), None)
            if not kept:
                return {"ok": False, "error": f"there is no {id} among those that were saved"}
            if op == "name":
                self.call(w or kept, **{k: str(m[k]) for k in ("name", "about", "icon") if k in m})
            elif m.get("data"):
                try:
                    await self.own_picture(kept, base64.b64decode(str(m["data"])))
                except ValueError as e:
                    return {"ok": False, "error": str(e)}
            else:
                kept.give(None)
            self.tell_others()
        elif op == "back":
            if not self.bring_back(id, m.get("by")):
                return {"ok": False, "error": f"there is no {id} that was taken away"}
        elif op == "history":
            return {"ok": True, "sums": self.history.sums(), "history": self.history.last(int(m.get("most") or 50))}
        elif op == "settings":
            if "key" in m:
                self.maker.set_key(m["key"])
            if said := {k: str(m[k]) for k in ("model", "effort", "account") if k in m}:
                self.maker.settle(**said)
            needs = await self.maker.look(fresh=True, patience=9) and self.maker.told("Making widgets", True)
            return {"ok": True, "settings": {k: v for k, v in self.maker.describe().items() if k not in ("models", "efforts")}, "signed_in": self.maker.signed, "needs": needs["text"] if needs else None}
        elif op == "do": # as if somebody had pressed it
            if no := await w.pressed(int(m.get("by") or 0), {**m.get("args", {}), "op": m["what"]}):
                return {"ok": False, "error": no}
        elif op == "quit":
            self.over.set()
        else:
            return {"ok": False, "error": f"no such thing as {op}"}
        return {"ok": True}

    # an agent that was lent a cursor

    LENT = {"library", "api", "list", "check", "add", "new", "change", "read", "put", "source", "remove"}

    async def for_agent(self, m):
        """It says which it is by the secret of its share, and that is only asked of qoo: who it is,
        what it may do with each widget, and whether it may add one where it is now. So a share that
        is paused, or has ended, does nothing here either."""
        op, q = m.get("op"), qoo.Lent(m.get("as"))
        if op not in self.LENT:
            raise No(f"{str(op)[:40]!r} is not something an agent can ask for", "unknown")
        most = self.number_of(m, "most", 1 << 23, 1 << 23)
        try:
            return self.cut_to(op, {"ok": True, **await getattr(self, "agent_" + op)(m, await self.agent(q), q)}, most)
        except No as e:
            e.said = self.cut_to(None, e.said, most)
            raise
        except qoo.Refused as e:
            raise No(str(e), "ended") from None
        finally:
            q.close()

    @staticmethod
    def number_of(m, key, usual, most):
        said = usual if m.get(key) is None else m[key]
        if isinstance(said, bool) or not isinstance(said, (int, float)) or not said >= 0: # (NaN is not, either)
            raise No(f"{key}: a number, from 0", "bad")
        return min(said, most)

    @staticmethod
    def cut_to(op, answer, most):
        """No longer than it can take (`most`, in bytes). What was only asked for is refused then; of what
        has been done, or was refused, the longer parts are left out, as it has to hear of that."""
        size = len(json.dumps(answer))
        if size <= most:
            return answer
        if op in ("library", "api", "list", "read", "source"):
            sizes = {k[:200]: len(json.dumps(v)) for k, v in list(answer.get("store", {}).items())[:50]}
            raise No("that is longer than you can take", "too_large", size=size, **({"keys": sizes} if sizes else {}))
        return {**{k: v for k, v in answer.items() if k not in ("report", "store")}, "cut": True}

    def page_of(self, m, text):
        """A long text, or a part of it: from which character on, and how many."""
        at, chars = int(self.number_of(m, "from", 0, len(text))), int(self.number_of(m, "chars", len(text), len(text)))
        end = min(at + chars, len(text))
        return {"text": text[at:end], "from": at, "size": len(text), "next": end if end < len(text) else None}

    async def agent(self, q):
        """Who that is, and how things stand for it."""
        seen = await q.cmd("windows")
        if not seen.get("ok"):
            raise No(seen.get("error") or "not now", seen.get("code") or "denied")
        way = await q.cmd("widget-way", q.share["cursor"])
        if not way.get("ok"):
            raise No(way.get("error") or "not now", way.get("code") or "denied")
        return {"by": q.share["cursor"], "label": q.share["label"], "loan": hashlib.sha256(q.secret.encode()).hexdigest()[:16], "adds": way["adds"], "place": way.get("place"),
                "sees": {w["id"]: w for w in seen["windows"] if w.get("widget") and not w.get("box")}}

    def is_its(self, w, who):
        """One that came of the same loan. (Not of another with the same name: anybody can be called that.)"""
        return (w.about.get("agent") or {}).get("loan") == who["loan"]

    async def agents(self, m, who, right):
        """The one it means, if it sees it, and may do that: as qoo says, which counts it among what
        the agent opened if it did, unless somebody has said otherwise about it."""
        w = self.widgets.get(str(m.get("id")))
        window = await w.window() if isinstance(w, Widget) else None
        seen = who["sees"].get((window or {}).get("id"))
        if not seen:
            raise No(f"there is no widget {str(m.get('id'))[:20]} that this share can see", "none")
        if not set(right) <= set(seen["can"]):
            raise No("this share may not do that with this widget", "denied")
        return w

    def may_add(self, who):
        if not who["adds"]:
            raise No("this share may not open anything where it is now", "denied")
        self.room()
        its = [w.id for w in self.widgets.values() if isinstance(w, Widget) and self.is_its(w, who)]
        if len(its) >= MOST_OF_AN_AGENT:
            raise No(f"you have {len(its)} widgets here: change one of them, or take one away", "full", widgets=its)

    def source_of(self, m):
        source = m.get("source")
        if not isinstance(source, str) or not source.strip():
            raise No("source: the text of the file", "bad")
        if len(source.encode()) > 256 << 10:
            raise No("that is too long for a widget: 256 kB at most", "bad")
        return source

    @staticmethod
    def values_of(m, key):
        said = m.get(key)
        if said is None:
            return {}
        if not isinstance(said, dict) or not all(isinstance(k, str) and 0 < len(k) <= 200 for k in said):
            raise No(f"{key}: an object, with a value for each name", "bad")
        # How far the JSON library can go depends on the process stack.
        levels = [iter(said.values())]
        while levels:
            for value in levels[-1]:
                if isinstance(value, (dict, list)):
                    if len(levels) > 128:
                        raise No(f"{key}: at most 128 levels in a value", "bad")
                    levels.append(iter(value.values() if isinstance(value, dict) else value))
                    break
            else:
                levels.pop()
        try:
            size = len(json.dumps(said, allow_nan=False)) # (NaN and Infinity are nothing that a widget could read)
        except (ValueError, RecursionError):
            raise No(f"{key}: that is not what JSON can hold", "bad") from None
        if size > 1 << 20:
            raise No(f"{key}: that is more than 1 MB at once", "bad")
        return said

    async def runs(self, source, w=None, data=None, settings=None):
        """Is it a widget? (Looked at as nobody's: it goes nowhere on the way that nobody agreed to.)"""
        async with self.few:
            report = await Check(self, source, {"settings": {**(w.about["settings"] if w else {}), **(settings or {})}}, {**(w.kept.data if w else {}), **(data or {})},
                                 allowed=w.allowed if w else lambda host, at_home: False).run()
        report.pop("picture", None)
        return {k: report.get(k) for k in ("error", "warnings", "hosts", "layout", "widget") if report.get(k)}

    async def about_it(self, w, who, seen=None):
        """What an agent is told of one."""
        window = await w.window() or {}
        seen = seen or who["sees"].get(window.get("id")) or {}
        return {"id": w.id, "window": window.get("id"), "name": w.about.get("name"), "from": w.about.get("from"), "yours": self.is_its(w, who), "can": seen.get("can"),
                **{k: window.get(k) for k in ("x", "y", "width", "height", "desktop")}, "version": w.about["version"], "changes": w.changes,
                "error": (w.trouble or w.resting) if w.failing or w.resting else None,
                "asks": [host for a in w.asks_for.values() for host in a.get("hosts", [])] + ["what is open here" for a in w.asks_for.values() if a["what"] == "qoo"]}

    async def put_down(self, w, who):
        """It is there, and qoo has a window of it: only then is there something to say of it."""
        for _ in range(100):
            if w.gone or w.shown and await w.window():
                break
            await asyncio.sleep(0.05)
        said = await self.about_it(w, who)
        return {"widget": {**said, "can": said["can"] or ["see", "move", "type", "close"]}}

    async def agent_library(self, m, who, q):
        ours = [w for w in library.library(self.built_in) if not w["mine"]]
        if m.get("id") is None:
            return {"widgets": [{k: w.get(k) for k in ("id", "name", "about", "kind", "size")} for w in ours]}
        w = next((w for w in ours if w["id"] == m["id"]), None)
        if not w:
            raise No(f"there is no {str(m['id'])[:40]} in the library", "none")
        says = (await self.runs(library.read(w["file"]))).get("widget") or {}
        return {"widget": {**{k: w.get(k) for k in ("id", "name", "about", "kind", "size")}, **{k: says.get(k) for k in ("settings", "keeps")}}}

    async def agent_api(self, m, who, q):
        return self.page_of(m, library.read(os.path.join(HERE, "API.md")) or library.read(os.path.join(HERE, "..", "API.md")) or "")

    async def agent_list(self, m, who, q):
        there = []
        for w in list(self.widgets.values()):
            window = await w.window() if isinstance(w, Widget) else None
            if window and window["id"] in who["sees"]:
                there.append(await self.about_it(w, who))
        return {"widgets": there, "adds": who["adds"]}

    async def agent_check(self, m, who, q):
        report = await self.runs(self.source_of(m), data=self.values_of(m, "store"), settings=self.values_of(m, "settings"))
        return {"well": not report.get("error"), "report": report}

    async def agent_add(self, m, who, q):
        self.may_add(who)
        if not any(w["id"] == m.get("id") and not w["mine"] for w in library.library(self.built_in)):
            raise No(f"there is no {str(m.get('id'))[:40]} in the library", "none")
        store, settings = self.values_of(m, "store"), self.values_of(m, "settings")
        w = await self.add(m["id"], who["place"], settings, who["by"], agent=self.maker_of(who), **({"told": True} if store or settings else {}), store=store)
        return await self.put_down(w, who)

    async def agent_new(self, m, who, q):
        self.may_add(who)
        source, store, settings = self.source_of(m), self.values_of(m, "store"), self.values_of(m, "settings")
        report = await self.runs(source, data=store, settings=settings)
        if report.get("error"):
            raise No(report["error"], "broken", report=report)
        who = await self.agent(q) # (that took a moment: is it still so?)
        self.may_add(who)
        w = await self.add_source(source, who["place"], {"settings": settings, "agent": self.maker_of(who), "told": True, "store": store}, by=who["by"])
        return {**await self.put_down(w, who), "report": report}

    async def agent_change(self, m, who, q):
        w, source = await self.agents(m, who, ALL_OF_IT), self.source_of(m)
        if w.busy or w.about.get("trial"):
            raise No("somebody is having it changed just now", "busy")
        report = await self.runs(source, w)
        if report.get("error"):
            raise No(report["error"], "broken", report=report)
        who = await self.agent(q)
        w = await self.agents(m, who, ALL_OF_IT)
        if w.busy or w.about.get("trial"):
            raise No("somebody is having it changed just now", "busy")
        w.tell_careful()
        w.about["changed"] = True
        w.kept.add_version(source, str(m.get("what") or "Changed by an agent")[:200], who["label"])
        w.load(source)
        self.note("changed", who["by"], id=w.id, name=w.about.get("name"), text="by an agent")
        return {**await self.put_down(w, who), "report": report}

    async def agent_read(self, m, who, q):
        w, keys, before = await self.agents(m, who, {"type"}), m.get("keys"), m.get("changes")
        if keys is not None and not (isinstance(keys, list) and all(isinstance(k, str) for k in keys)):
            raise No("keys: a list of names", "bad")
        until = time.monotonic() + self.number_of(m, "wait", 0, 60)
        while before == w.changes and time.monotonic() < until: # (until somebody does something in it)
            try:
                await asyncio.wait_for(w.changed.wait(), min(1, until - time.monotonic()))
            except asyncio.TimeoutError:
                pass
            # Paused, ended, locked, or no longer its to see: then it does not wait for the rest of it.
            w = await self.agents(m, await self.agent(q), {"type"})
        if before == w.changes:
            return {"changes": w.changes, "unchanged": True}
        return {"store": {k: v for k, v in w.kept.data.items() if keys is None or k in keys}, "settings": w.about["settings"], "changes": w.changes}

    async def agent_put(self, m, who, q):
        w, values, settings = await self.agents(m, who, {"type"}), self.values_of(m, "store"), self.values_of(m, "settings")
        if not values and not settings:
            raise No("store or settings: what is to be put in", "bad")
        for key, was in self.values_of(m, "was").items():
            if w.kept.data.get(key) != was: # (somebody has been at it since it looked)
                raise No(f"{key} is not as it was: look again", "stale", store={key: w.kept.data.get(key)}, changes=w.changes)
        if sum(len(json.dumps(v)) for v in values.values()) + w.store_size > 7 << 20:
            raise No("there is no room for that in this widget", "full")
        w.tell_careful()
        if settings:
            w.about["settings"].update(settings)
            w.kept.save()
            w.tell(op="settings", value=settings)
        if values:
            w.put(values)
        return {"changes": w.changes}

    async def agent_source(self, m, who, q):
        w = await self.agents(m, who, ALL_OF_IT)
        page = self.page_of(m, w.kept.source())
        return {"source": page.pop("text"), **page, "version": w.about["version"]}

    async def agent_remove(self, m, who, q):
        await self.take(await self.agents(m, who, ALL_OF_IT), who["by"])
        return {}

    @staticmethod
    def maker_of(who):
        return {"label": who["label"], "loan": who["loan"], "at": int(time.time())}

    async def client(self, come, to):
        try:
            async for line in come:
                try:
                    m = json.loads(line)
                    if not isinstance(m, dict):
                        raise ValueError("a line is an object")
                    answer = await (self.for_agent(m) if "as" in m else self.command(m))
                except No as e:
                    answer = e.said
                except Full as e:
                    answer = {"ok": False, "error": str(e)}
                except (ValueError, KeyError, TypeError, RecursionError) as e:
                    answer = {"ok": False, "error": repr(e)[:300], "code": "bad"}
                to.write(json.dumps(answer).encode() + b"\n")
                await to.drain()
        except (OSError, ValueError):
            pass
        finally:
            to.close()

    async def door(self, kept):
        """Where widgets come in to qoo, and a ticket for one with what is known of where it goes.
        (None: this is another compositor, or an older qoo.)"""
        r = await self.qoo.cmd("widget-door", text=kept or "near=1\n")
        return r.get("path"), r.get("ticket")

    async def serve(self, only_kept=False):
        path = socket_path()
        if only_kept and not library.all_kept():
            return 0
        only = open(path + ".lock", "w") # (two would write over each other what is kept)
        for _ in range(60):
            try:
                fcntl.flock(only, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError: # there is one already, or it is about to end
                try:
                    _, to = await asyncio.open_unix_connection(path)
                    to.close()
                    log("there is one running already")
                    return 3 # (see AGAIN in qoo-widgets)
                except OSError:
                    await asyncio.sleep(0.1)
        else:
            log("there is one that does not answer")
            return 1
        if os.path.exists(path):
            os.unlink(path)
        self.over, self.loop = asyncio.Event(), asyncio.get_running_loop()
        self.few, self.browsing = asyncio.Semaphore(3), asyncio.Lock()
        self.lid = await lid()
        self.maker.before = [*SCOPE, "-p", "MemoryMax=2G", "--"] if self.lid else []
        old = os.umask(0o177)
        server = await asyncio.start_unix_server(self.client, path, limit=1 << 23)
        os.umask(old)
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            asyncio.get_running_loop().add_signal_handler(s, self.over.set)
        ours = {w["id"]: w["file"] for w in library.library(self.built_in) if not w["mine"]}
        if os.path.isdir(library.home()): # (what somebody writes in one is for nobody else on this machine)
            os.chmod(library.home(), 0o700)
        for kept in library.all_kept():
            try:
                self.again(kept, ours)
            except Exception as e: # (the others are to come all the same)
                self.widgets.pop(kept.id, None)
                log(f"{kept.id}: cannot be shown, and stays on the disk as it is ({e!r})")
        log(f"{len(self.widgets)} widgets; listening on {path}")
        self.soon(self.end_with_qoo())
        self.soon(self.watch())
        await self.over.wait()
        server.close()
        if self.maker.ready:
            maker.stop(self.maker.ready)
        await asyncio.gather(*[w.end() for w in self.widgets.values()], *[g.stop() for g in self.galleries.values()])
        if os.path.exists(path):
            os.unlink(path)
        return 0

    def again(self, kept, ours):
        """One that was there before. (`ours`: the files of those we made.)"""
        about = kept.about
        if "home" in where(about.get("kept")): # (whose number that was, if qoo has ended since: it may be another's now)
            about["kept"] = words({k: v for k, v in where(about["kept"]).items() if k != "by"})
        if about.get("trial") and not kept.source() and not about.get("page"): # it was still being made
            return kept.remove()
        if about.get("from") in ours and not about["asks"] and not about.get("changed"): # as we made it: the way it is made now
            source = library.read(ours[about["from"]])
            if source != kept.source():
                library.write(os.path.join(kept.dir, "versions", f"{about['version']}.jsx"), source)
        if not kept.source() and not about.get("page"):
            raise ValueError("there is nothing to show")
        w = self.run(kept)
        if about.get("trial"):
            w.trial()

    async def watch(self):
        """One that does nothing but compute, and does not hear us any more, is stopped. (A script
        is, by itself; a picture of a hundred thousand strokes is not.)"""
        every = float(os.environ.get("QOO_WIDGETS_WATCH") or 5)
        while True:
            await asyncio.sleep(every)
            for w in self.widgets.values():
                if not w.process or w.process.returncode is not None:
                    continue
                w.watch(*cpu(w.process.pid), every)

    async def end_with_qoo(self):
        """A replacement can have the same socket name. Stay with this connection."""
        for _ in range(3):
            try:
                reader, writer = await asyncio.open_unix_connection(qoo.path(), limit=1 << 24)
            except OSError:
                # The command line can also start the hub before qoo is up.
                await asyncio.sleep(4)
                continue
            try:
                # An older qoo just answers once. A newer one also tells us the final
                # places at shutdown, when we can no longer ask for the windows.
                writer.write(b"widget-door final\n")
                await writer.drain()
                async for line in reader:
                    for w in json.loads(line).get("widgets", []):
                        self.last_widgets[w["pid"]] = self.last_pages[w["id"]] = w
            except (OSError, ValueError):
                pass
            finally:
                writer.close()
            break
        self.qoo.ended = True
        self.over.set()

