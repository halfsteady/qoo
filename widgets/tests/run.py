#!/usr/bin/env python3
"""Tests of the widgets, in a headless qoo.

    python3 widgets/tests/run.py [NAME…]    (in the image that widgets/Dockerfile makes)

They use the session of qoo's own tests (tests/run.py). What is made on request is made by
fake-maker, which gives the answers a test has put ready.
"""
import codecs
import json
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run as qoo_tests  # noqa: E402
from cases.pictures import OwnPage  # noqa: E402
from run import Own, pick, mine_rows, sheet, sheet_row, click_row  # noqa: E402

OUT = os.environ.get("OUT", "/out")
FROM = os.environ.get("QOO_WIDGETS_FROM") or os.path.join(ROOT, "widgets") # (or a bundle's bin)
qoo_tests.OUT = OUT


def wait_for(there, what, timeout=6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = there()
        if found:
            return found
        time.sleep(0.03)
    raise AssertionError(f"timed out waiting for {what() if callable(what) else what}")

BAR = 31 + 50 # the title bar of the gallery, and what is over what is in it
ON = (210, 58) # those on the desktops, in it

# Says what is done in it, and by whom: `store` is what the tests look at.
HEARS = """
export const widget = {name: "Hears", size: [300, 260], settings: {big: {label: "Big", value: false}}};
export default function Hears() {
  const [heard, setHeard] = useStore("heard", []);
  const [text, setText] = useStore("text", "");
  const note = (what) => setHeard((was) => [...was.slice(-300), what]);
  return <Col p={16} gap={8}>
    <Box h={40} bg="fill" r={8} onClick={(e) => note(["click", e.by.name, Math.round(e.x), e.by.agent])}><Text>Press</Text></Box>
    <Box h={80} bg="fill" r={8} onDrag={(e) => note(["drag", e.by.name, e.phase, Math.round(e.dx), !!e.cancelled])} />
    <Input value={text} placeholder="Type" onChange={setText} onSubmit={(t, e) => note(["enter", t])} />
    <Text>{"heard " + heard.length}</Text>
  </Col>;
}
"""


class Session:
    """A qoo with a hub beside it."""

    def __init__(self, name, **kw):
        self.name, self.how = name, kw
        os.environ["PATH"] = f"{FROM}:" + os.environ["PATH"].replace(f"{FROM}:", "") # (as it is installed)
        self.s = qoo_tests.Session(name, **kw)
        self.dir = self.s.dir
        self.answers = os.path.join(self.dir, "answers")
        os.makedirs(self.answers, exist_ok=True)
        self.env = {**self.s.env, "QOO_WIDGETS_MAKER": f"{HERE}/fake-maker", "QOO_FAKE_ANSWERS": self.answers, "QOO_FAKE_PACE": "0.02",
                    "QOO_WIDGETS_DATA": f"{self.dir}/data", "QOO_WIDGET_LOG": "1", "QOO_WIDGETS_WATCH": "1"}
        self.log = os.path.join(OUT, f"hub-{name}.log")
        open(self.log, "w").close()
        self.hub = None
        self.serve()

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind:
            print(open(self.log).read()[-3000:])
        self.stop()
        self.s.cmd("quit", "now")

    def serve(self, *how):
        self.hub = subprocess.Popen([f"{FROM}/qoo-widgets", "serve", *how], env=self.env, stderr=open(self.log, "a"))
        if not how:
            wait_for(self.answers_now, "the hub")

    def answers_now(self):
        """(Not by the command, which starts one itself when none answers: if that one is the faster,
        ours ends, and what the other says goes to another file.)"""
        try:
            return self.call(op="list").get("ok")
        except (OSError, ValueError):
            return False

    def stop(self):
        if self.hub.poll() is None:
            self.run("quit")
            self.hub.wait(6)

    def again(self):
        """qoo ends, and what runs them with it; both start anew, with what was kept."""
        self.s.cmd("quit", "now")
        self.hub.wait(6)
        self.s.proc.wait(6)
        self.s = qoo_tests.Session(f"{self.name}-again", **{**self.how, "env": {**(self.how.get("env") or {}), "HOME": self.dir}})
        self.env.update({k: self.s.env[k] for k in ("XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "QOO_SOCKET")})
        self.serve()

    def run(self, *words):
        r = subprocess.run([f"{FROM}/qoo-widgets", *map(str, words)], env=self.env, capture_output=True, text=True)
        assert r.stdout.startswith("{"), r.stdout + r.stderr
        return json.loads(r.stdout)

    def call(self, **m):
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(os.path.join(self.env["XDG_RUNTIME_DIR"], "qoo-widgets", f"{self.env['WAYLAND_DISPLAY']}.sock"))
            s.sendall(json.dumps(m).encode() + b"\n")
            return json.loads(s.makefile().readline())

    def cmd(self, *words, **kw):
        return self.s.cmd(*words, **kw)

    def shot(self, name):
        return self.cmd("shot", "screen", "HEADLESS-1", f"{OUT}/{name}.png")

    def source(self, text, id=None):
        path = os.path.join(self.dir, "one.jsx")
        with open(path, "w") as f:
            f.write(text)
        r = self.run("try", path, *([id] if id else []))
        assert r["ok"], r
        return r["id"]

    def kept(self, id):
        """A widget that is there to stay, and its window."""
        self.run("keep", id)
        self.run("do", id, "done")
        return self.window(id)

    def window(self, id):
        """(`raw`: what tests/raw.py shows.)"""
        def there():
            return next((w for w in self.cmd("windows")["windows"] if w["app_id"] == f"qoo.widget.{id}"), None)
        return wait_for(there, f"the window of widget {id}")

    def window_of(self, app):
        return next((w for w in self.cmd("windows")["windows"] if w["app_id"] == app), None)

    def about(self, id):
        path = f"{self.dir}/data/on/{id}/"
        with open(path + ("home.json" if os.path.exists(path + "home.json") else "about.json")) as f:
            return json.load(f)

    def files(self, id):
        return sorted(f for f in os.listdir(f"{self.dir}/data/on/{id}") if f in ("about.json", "home.json"))

    def data(self, id):
        try:
            with open(f"{self.dir}/data/on/{id}/data.json") as f:
                return json.load(f)
        except OSError:
            return {}

    def heard(self, id, what=None):
        return [h for h in self.data(id).get("heard", []) if what in (None, h[0])]

    def at(self, window, x, y):
        w = next(w for w in self.cmd("windows")["windows"] if w["id"] == window["id"])
        return w["x"] + x, w["y"] + y


def test_apart():
    """No frame, below the windows, and in none of the places where windows are listed."""
    with Session("apart") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        assert w["widget"] and (w["width"], w["height"]) == (300, 260), w
        assert all(w[k] == w["content"][k] for k in ("x", "y", "width", "height")), w
        assert "Hears" not in json.dumps(q.cmd("panel")), "it is in the bar"
        term = q.s.terminal(1, f"{q.dir}/typed")
        q.cmd("place", term["id"], w["x"] - 40, w["y"] - 60)
        front = [x["id"] for x in q.cmd("windows")["windows"]]
        assert front == [term["id"], w["id"]], front
        # Clicked where the window does not cover it, it does not come above that.
        q.cmd("place", term["id"], w["x"] + 100, w["y"] + 60)
        q.cmd("move", 1, *q.at(w, 40, 30))
        q.cmd("button", 1, "left")
        assert wait_for(lambda: q.heard(id, "click"), "the click")[0][3] is False
        assert [x["id"] for x in q.cmd("windows")["windows"]] == [term["id"], w["id"]]
        assert q.s.cursors()[1]["focus"] == w["id"], q.s.cursors()[1]
        q.shot("apart")
        # A new one is above them for as long as nobody has made up their mind.
        new = q.source(HEARS.replace("Hears", "Second"))
        n = q.window(new)
        assert n["on_top"], n
        q.shot("trial")
        n = q.kept(new)
        wait_for(lambda: not q.window(new)["on_top"], "it to go below")
        gap = max(w["x"] - (n["x"] + n["width"]), n["x"] - (w["x"] + w["width"]), w["y"] - (n["y"] + 260), n["y"] - (w["y"] + w["height"]))
        assert gap >= 16, ("it is over the other", w, n)
        # Things that are done with windows and not with these.
        q.cmd("minimize", w["id"])
        q.cmd("tile", w["id"], "left")
        q.cmd("fullscreen", w["id"])
        now = q.window(id)
        assert all(now[k] == w[k] for k in ("x", "y", "width", "height")) and not now["minimized"] and not now["fullscreen"], now


def test_two_people():
    with Session("people") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        two = q.s.new_cursor("Alex") if hasattr(q.s, "new_cursor") else q.cmd("cursor-new", "Alex")["cursor"]["id"]
        # Both press at once, each their own.
        q.cmd("move", 1, *q.at(w, 60, 90))
        q.cmd("move", two, *q.at(w, 100, 100))
        q.cmd("button", 1, "left", "down")
        q.cmd("button", two, "left", "down")
        q.cmd("move", 1, *q.at(w, 90, 90))
        q.cmd("move", two, *q.at(w, 150, 100))
        q.cmd("button", 1, "left", "up")
        q.cmd("move", two, *q.at(w, 170, 100))
        q.cmd("button", two, "left", "up")
        drags = wait_for(lambda: (d := q.heard(id, "drag")) and sum(x[2] == "end" for x in d) == 2 and d, "both to have let go")
        ends = {x[1]: x[3] for x in drags if x[2] == "end"}
        assert ends["Alex"] == 70 and sorted(ends.values()) == [30, 70], drags
        # And type in the same line, each at a place of their own.
        for who, x in ((1, 40), (two, 260)):
            q.cmd("move", who, *q.at(w, x, 162))
            q.cmd("button", who, "left")
        q.cmd("type", 1, text="mid")
        wait_for(lambda: q.data(id).get("text") == "mid", "what one typed")
        q.cmd("move", two, *q.at(w, 200, 162))
        q.cmd("button", two, "left")
        q.cmd("key", 1, "Home")
        for a, b in zip("one ", " two"):
            q.cmd("type", 1, text=a)
            q.cmd("type", two, text=b)
        wait_for(lambda: q.data(id).get("text") == "one mid two", lambda: f"both at once: {q.data(id)}")
        q.shot("people")
        # One goes in the middle of something: that ends, and is no click.
        q.cmd("move", two, *q.at(w, 60, 90))
        q.cmd("button", two, "left", "down")
        q.cmd("move", two, *q.at(w, 80, 90))
        q.cmd("cursor-remove", two)
        wait_for(lambda: q.heard(id, "drag")[-1][1:] == ["Alex", "end", 20, True], lambda: f"what was taken away: {q.heard(id)[-3:]}")


def test_a_macs_shortcuts():
    """Somebody with a Mac's shortcuts has them in a widget too: Command is no letter there."""
    with Session("mac") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        me = qoo_tests.Typist(q.s, *q.at(w, 40, 162))
        q.cmd("person", me.cursor, "shortcuts", "mac")
        q.cmd("button", me.cursor, "left")
        is_now = lambda text: wait_for(lambda: q.data(id).get("text", "") == text, lambda: f"{text!r}: {q.data(id)}")
        for keys, text in (("a b space c d", "ab cd"), ("super+left x", "xab cd"), ("super+right y", "xab cdy"),
                           ("alt+backspace z", "xab z"), ("alt+left alt+left w", "wxab z"), ("super+a super+c", "wxab z"),
                           ("super+right super+v", "wxab zwxab z"), ("super+backspace", ""), ("super+v", "wxab z"),
                           ("super+shift+left super+x", ""), ("super+k super+d e", "e")):
            for key in keys.split():
                me.tap(key)
            is_now(text)


def test_carried():
    """Taken hold of where nothing else is, it is moved; at its corner it is made larger; and
    it is there again another time."""
    with Session("carried") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        x, y = q.at(w, 200, 230)
        q.cmd("move", 1, x, y)
        q.cmd("button", 1, "left", "down")
        time.sleep(0.2)
        q.cmd("move", 1, x - 200, y + 100)
        q.cmd("button", 1, "left", "up")
        now = q.window(id)
        assert (now["x"], now["y"]) == (w["x"] - 200, w["y"] + 100), (w, now)
        x, y = q.at(w, 296, 256)
        q.cmd("move", 1, x, y)
        q.cmd("button", 1, "left", "down")
        time.sleep(0.2)
        q.cmd("move", 1, x + 60, y + 40)
        q.cmd("button", 1, "left", "up")
        wait_for(lambda: (q.window(id)["width"], q.window(id)["height"]) == (360, 300), lambda: f"its size: {q.window(id)}")
        wait_for(lambda: q.about(id).get("size") == [360, 300], "that to be kept")
        now = q.window(id)
        wait_for(lambda: f"x={now['x']}\n" in q.about(id)["kept"] and f"y={now['y']}\n" in q.about(id)["kept"], "where it is to be kept")
        q.stop()
        wait_for(lambda: not q.cmd("windows")["windows"], "it to go")
        q.serve("--kept")
        again = q.window(id)
        assert all(again[k] == now[k] for k in ("x", "y", "width", "height", "desktop")), (now, again)
        assert q.s.cursors()[1]["focus"] != again["id"], "one that comes back asks for nobody's attention"


def test_while_others_send_files():
    """Files on their way from one program to another count for all that somebody runs. With a few hundred of those,
    from a browser say, a widget still comes, and stays. (As root nothing of that counts.)"""
    with Session("files") as q, open("/dev/null") as one:
        pairs = [socket.socketpair() for _ in range(3)]
        try:
            for a, _ in pairs:
                socket.send_fds(a, [b"x"], [one.fileno()] * 100)
            ids = [q.call(op="add", id=kind, by=1)["id"] for kind in ("note", "clock")]
            for id in ids:
                q.window(id)
            time.sleep(1)
        finally:
            for pair in pairs:
                for end in pair:
                    end.close()
        with open(q.log) as log:
            said = log.read()
        assert "by itself" not in said and "its line to qoo" not in said, said


def test_last_move():
    """Taking a widget away before the usual save must keep its final position."""
    with Session("last_move") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        wait_for(lambda: "x=" in q.about(id).get("kept", ""), "initial position")
        q.cmd("place", w["id"], 137, 211)
        assert q.call(op="do", id=id, what="remove", by=1)["ok"]
        assert q.run("back", id)["ok"]
        restored = q.window(id)
        assert (restored["x"], restored["y"]) == (137, 211), restored


def test_compositor_first():
    """A new compositor may immediately reuse the socket name and the widget data."""
    q = Session("compositor_first")
    try:
        ids = [q.call(op="add", id=kind, by=1)["id"] for kind in ("clock", "note")]
        for id in ids:
            q.window(id)
        q.cmd("quit", "now")
        assert q.s.proc.wait(3) == 0
        env = {k: v for k, v in q.env.items() if k not in ("WAYLAND_DISPLAY", "QOO_SOCKET")}
        q.s.proc = subprocess.Popen(q.s.proc.args, env=env, stdout=q.s.log, stderr=q.s.log)
        wait_for(lambda: os.path.exists(q.env["QOO_SOCKET"]), "replacement compositor")
        q.s.q = qoo_tests.qooctl.Qoo(q.env["QOO_SOCKET"])
        assert q.hub.wait(3) == 0
        for id in ids:
            q.window(id)
        shown = sorted(w["app_id"] for w in q.cmd("windows")["windows"] if w["widget"])
        assert shown == sorted("qoo.widget." + id for id in ids), shown
        assert q.call(op="quit")["ok"]
    finally:
        q.stop()
        q.s.close()


def test_unplug():
    """A second screen goes away and comes back while the widget stays in use."""
    with Session("unplug") as q:
        q.cmd("output-add", "2400x1080", "DOCK")
        id = q.call(op="add", id="note", by=1, place={"output": "DOCK", "desktop": 1,
                  "x": 1900, "y": 300})["id"]
        original = q.window(id)
        q.cmd("output-remove", "DOCK")
        moved = q.window(id)
        assert moved["output"] == "HEADLESS-1" and 0 <= moved["x"] < 1600, moved
        q.cmd("output-add", "2400x1080", "DOCK")
        again = q.window(id)
        assert (again["output"], again["x"], again["y"]) == ("DOCK", original["x"], original["y"])


def test_unplugged():
    """Its screen is not there when it starts: it is where it can be reached, and goes home later."""
    with Session("unplugged") as q:
        q.cmd("output-add", "2400x1080", "DOCK")
        id = q.call(op="add", id="note", by=1, place={"output": "DOCK", "desktop": 1, "x": 1900, "y": 960})["id"]
        original = q.window(id)
        kept = wait_for(lambda: (k := q.about(id).get("kept", "")) and "near" not in k and k, "where it is")
        q.stop()
        q.cmd("output-remove", "DOCK")
        q.serve()
        here = q.window(id)
        assert here["output"] == "HEADLESS-1" and here["x"] + 80 <= 1600 and here["y"] + 20 <= 900, here
        time.sleep(0.8)
        assert q.about(id)["kept"] == kept, (kept, q.about(id)["kept"])
        q.cmd("output-add", "2400x1080", "DOCK")
        again = wait_for(lambda: (w := q.window(id))["output"] == "DOCK" and w, "it to go home")
        assert (again["x"], again["y"]) == (original["x"], original["y"]), (original, again)
        # A screen that is smaller now, and one that was put half under the panel: that stays.
        for x, y, to in ((1400, 10, (1400, 10)), (5000, 300, (1520, 300))):
            q.stop()
            about = {**q.about(id), "kept": f"output=HEADLESS-1\ndesktop=1\nx={x}\ny={y}\n"}
            with open(f"{q.dir}/data/on/{id}/about.json", "w") as f:
                json.dump(about, f)
            q.serve()
            now = q.window(id)
            assert (now["x"], now["y"]) == to, now


def test_on_every():
    """On every desktop, it is on the glass: an infinite one can go where it likes under it."""
    with Session("on_every") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        id = q.source(HEARS)
        w = q.kept(id)
        q.cmd("place", w["id"], 650, 300)
        q.cmd("pin", w["id"], "desktops", "on")
        was = wait_for(lambda: "every=1" in (k := q.about(id)["kept"]) and k, lambda: q.about(id))
        at = q.window(id)
        note = q.window(q.call(op="add", id="note", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 200, "y": 500})["id"])
        q.cmd("move", 1, 1300, 700)
        q.cmd("scroll", 1, 30)
        wait_for(lambda: q.window(note["app_id"].rpartition(".")[2])["y"] != note["y"], "the desktop to move")
        time.sleep(0.8)
        now = q.window(id)
        assert (now["x"], now["y"]) == (at["x"], at["y"]), (at, now)
        assert q.about(id)["kept"] == was, (was, q.about(id)["kept"])
        q.stop()
        q.serve()
        now = q.window(id)
        assert (now["x"], now["y"]) == (at["x"], at["y"]), (at, now)


def test_hub_killed():
    """What runs them is stopped from outside: they go too, and it comes back by itself, but not for ever."""
    with Session("hub_killed") as q:
        ids = [q.call(op="add", id=kind, by=1)["id"] for kind in ("clock", "note")]
        before = {id: q.window(id)["pid"] for id in ids}
        widgets = lambda: [w for w in q.cmd("windows")["windows"] if w["widget"]]
        shown = lambda: sorted(w["app_id"] for w in widgets())
        q.hub.kill()
        q.hub.wait()
        wait_for(lambda: not shown(), lambda: f"them to go: {shown()}")
        wait_for(lambda: not any(os.path.exists(f"/proc/{pid}") for pid in before.values()),
                 "the orphaned widget processes to be reaped")
        q.hub = subprocess.Popen([f"{FROM}/qoo-widgets", "start", "--kept"], env=q.env, stderr=open(q.log, "a"))
        its = lambda: [int(p) for p in open(f"/proc/{q.hub.pid}/task/{q.hub.pid}/children").read().split()]
        both = sorted(f"qoo.widget.{id}" for id in ids)

        def kill_hub():
            wait_for(lambda: shown() == both, "both to be there")
            old = {w["pid"] for w in widgets()}
            os.kill(its()[0], 9)
            # Their replacements may be there already when we look again.
            wait_for(lambda: not any(w["pid"] in old for w in widgets()), "the old widgets to go")

        kill_hub()
        wait_for(lambda: shown() == both, "both to be there again")
        time.sleep(0.5)
        assert shown() == both, shown()
        for _ in range(2): # (the third time in a row is the last)
            kill_hub()
        assert q.hub.wait(4) == 137
        assert not shown()
        # After a time that went well that begins anew.
        q.hub = subprocess.Popen([f"{FROM}/qoo-widgets", "start", "--kept"], env={**q.env, "QOO_WIDGETS_STEADY": "0"}, stderr=open(q.log, "a"))
        for _ in range(4):
            kill_hub()
        wait_for(lambda: shown() == both, "both to be there")


def test_hub_fails():
    """It ends by an error of its own: it comes back from that too, but not for ever, and not beside another one."""
    with Session("hub_fails") as q:
        id = q.call(op="add", id="note", by=1)["id"]
        q.window(id)
        q.stop()
        path = os.path.join(q.env["XDG_RUNTIME_DIR"], "qoo-widgets", f"{q.env['WAYLAND_DISPLAY']}.sock")
        start = [f"{FROM}/qoo-widgets", "start", "--kept"]
        failed = lambda: open(q.log).read().count("IsADirectoryError:")
        os.mkdir(path) # (so that it cannot listen there)
        q.hub = subprocess.Popen(start, env=q.env, stderr=open(q.log, "a"))
        wait_for(failed, "it to fail")
        os.rmdir(path)
        q.window(id)
        two = subprocess.run(start, env=q.env, capture_output=True, text=True, timeout=5)
        assert two.returncode == 3 and two.stderr.count("there is one running already") == 1, two
        q.stop()
        assert q.hub.returncode == 0, q.hub.returncode
        before = failed()
        os.mkdir(path)
        q.hub = subprocess.Popen(start, env=q.env, stderr=open(q.log, "a"))
        assert q.hub.wait(8) == 1 and failed() == before + 3, (q.hub.returncode, before, failed())
        os.rmdir(path)


def test_one_is_damaged():
    """What is kept of one cannot be read: the others are there all the same, and nothing of it is thrown away."""
    with Session("damaged") as q:
        ids = [q.call(op="add", id="note", by=1)["id"] for _ in range(8)]
        for id in ids:
            q.window(id)
        q.stop()
        good, empty, cut, other, short, bare, data, odd = ids
        on = lambda id, *names: os.path.join(q.dir, "data", "on", id, *names)
        def put(id, name, text):
            with open(on(id, name), "w") as f:
                f.write(text)
        put(empty, "about.json", "")
        put(cut, "about.json", '{"name": "No')
        put(other, "about.json", "[1, 2]")
        put(short, "about.json", '{"version": 1}') # (as an older or a newer one of us could write it)
        put(bare, "about.json", json.dumps({**q.about(bare), "from": None}))
        os.unlink(on(bare, "versions", "1.jsx"))
        put(data, "data.json", '{"text": ')
        put(odd, "data.json", "[]")
        for name in ("making.json", "history.jsonl"):
            with open(os.path.join(q.dir, "data", name), "w") as f:
                f.write("[7]\n")
        q.serve()
        there = {good, short, data, odd}
        for id in there:
            q.window(id)
        listed = {w["id"] for w in q.run("list")["widgets"]}
        assert listed == there, (listed, there, ids)
        for id in (empty, cut, other):
            assert os.path.exists(on(id, "versions", "1.jsx")) and os.path.exists(on(id, "about.json")), id
        assert os.path.exists(on(bare, "about.json"))
        assert open(q.log).read().count("stays on the disk as it is") == 4
        assert q.call(op="do", id=short, what="duplicate", by=1)["ok"]
        wait_for(lambda: len(q.run("list")["widgets"]) == len(there) + 1, "a copy of it")


def test_removed():
    with Session("removed") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        q.cmd("close", w["id"])
        wait_for(lambda: not q.cmd("windows")["windows"], "it to go")
        assert not q.run("list")["widgets"]
        assert q.run("back", id)["ok"]
        q.window(id)
        # One that does not listen is made to go.
        w = q.window(id)
        pid = w["pid"]
        os.kill(pid, 19)
        q.cmd("close", w["id"])
        wait_for(lambda: not q.cmd("windows")["windows"], "one that is stuck to go", timeout=6)
        os.kill(pid, 18)


def test_removed_for_a_week():
    """Even without restarting, only widgets removed over a week ago expire."""
    with Session("removed-week") as q:
        def remove():
            id = q.call(op="add", id="note", by=1)["id"]
            q.window(id)
            assert q.call(op="do", id=id, what="remove", by=1)["ok"]
            return id

        old, recent = remove(), remove()
        for id, days in ((old, 8), (recent, 6)):
            when = time.time() - days * 86400
            os.utime(f"{q.dir}/data/gone/{id}", (when, when))
        new = remove()
        gone = set(os.listdir(f"{q.dir}/data/gone"))
        assert gone == {recent, new}, gone
        assert q.run("back", recent)["ok"]
        q.window(recent)


def test_removed_early():
    """One that is taken away while it is still being started: its process does not stay."""
    import asyncio
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub
    sleeps = os.path.join(tempfile.mkdtemp(), "sleeps")
    with open(sleeps, "w") as f:
        f.write("#!/bin/sh\nexec sleep 20\n")
    os.chmod(sleeps, 0o755)
    os.environ["QOO_WIDGET_BIN"] = sleeps

    class Waits:
        lid = []

        async def door(self, kept): # (qoo has been asked for the way in: that is when it goes)
            one.gone = True
            await one.stop()
            return None, None
    one = hub.Runner(Waits(), [])

    async def both():
        await one.start()
        left = one.process.returncode is None
        if left:
            one.process.kill()
        await one.process.wait()
        assert not left, "its process is still there"
    asyncio.run(both())


def test_infinite():
    """On an infinite desktop it goes along, and the wheel over it is for the desktop."""
    with Session("infinite") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        id = q.source(HEARS)
        w = q.kept(id)
        wait_for(lambda: "kept" in q.about(id) and "x=" in q.about(id)["kept"], "where it is")
        was = q.about(id)["kept"]
        q.cmd("move", 1, *q.at(w, 150, 230))
        q.cmd("scroll", 1, 3)
        now = wait_for(lambda: (n := q.window(id)) and n["y"] != w["y"] and n, "the desktop to scroll")
        time.sleep(0.8)
        assert q.about(id)["kept"] == was, (was, q.about(id)["kept"], now)
        # Nearer by it is drawn finer.
        q.shot("infinite")


def test_rights():
    """Who may not use it is not in it, whatever they were doing."""
    with Session("rights") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        alex = q.s.new_cursor("Alex")
        q.cmd("move", alex, *q.at(w, 60, 90))
        q.cmd("button", alex, "left", "down")
        q.cmd("move", alex, *q.at(w, 80, 90))
        wait_for(lambda: q.heard(id, "drag"), "the drag")
        # (Its menu, by the right button.)
        q.cmd("move", 1, *q.at(w, 150, 235))
        q.cmd("button", 1, "right")
        rows = [r["id"] for r in wait_for(lambda: sheet(q.s), "its menu")["rows"]]
        assert "do-change" in rows and "do-settings" in rows and "remove" in rows, rows
        assert not {"minimize", "close", "fullscreen"} & set(rows), rows
        q.shot("menu")
        q.cmd("key", 1, "Escape")
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == alex)
        q.cmd("person", person, "admin", "off")
        assert len(q.heard(id, "drag")) == 2, "it was theirs until then"
        q.cmd("person", person, "window", w["id"], "see")
        wait_for(lambda: q.heard(id, "drag")[-1][2:] == ["end", 20, True], lambda: q.heard(id)[-3:])
        n = len(q.heard(id))
        q.cmd("move", alex, *q.at(w, 60, 30))
        for words in (("up",), ()):
            try:
                q.cmd("button", alex, "left", *words)
            except AssertionError as e: # (qoo refuses it, too)
                assert "not this qooer's to use" in str(e), e
        time.sleep(0.3)
        assert len(q.heard(id)) == n, q.heard(id)[-3:]
        # That is said of it another time too.
        wait_for(lambda: "limits=" in q.about(id)["kept"], lambda: q.about(id)["kept"])


def test_rights_stay():
    """What somebody may not do with one, they may not when it comes again: however soon that was, and
    wherever it is until its own screen is back."""
    with Session("rights_stay") as q:
        robin = qoo_tests.Own(q.s, "Robin", "1600x900")
        may = lambda what, *to: q.cmd("person", robin.who, what, *to)
        def tried(id):
            there = [n for n in robin.see()["windows"] if n["title"] == q.window(id)["title"]]
            return there and ("use" if q.s.q.cmd("click", robin.cursor, *robin.spot(there[0]["title"]))["ok"] else "see")
        id = q.call(op="add", id="note", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 300, "y": 200})["id"]
        w = q.window(id)["id"]
        wait_for(lambda: "near" not in q.about(id).get("kept", "near"), "where it is")
        assert tried(id) == "use"
        may("window", w, "nothing")
        q.stop() # (at once)
        q.serve()
        q.window(id)
        assert not tried(id), q.about(id)
        q.run("remove", id)
        # And what was said of the desktop it belongs to.
        q.cmd("output-add", "1280x720", "DOCK")
        may("desktop", "DOCK", 1, "see")
        id = q.call(op="add", id="note", by=1, place={"output": "DOCK", "desktop": 1, "x": 300, "y": 200})["id"]
        robin.cmd("widgets", "visit", q.window(id)["id"])
        assert tried(id) == "see"
        q.stop()
        q.cmd("output-remove", "DOCK")
        q.serve()
        assert q.window(id)["output"] == "HEADLESS-1"
        robin.cmd("widgets", "visit", q.window(id)["id"])
        assert tried(id) == "see", q.about(id)
        time.sleep(0.6)
        assert "limits=" not in q.about(id)["kept"], q.about(id) # (that is said of the desktop, and not of this one)


class Shared:
    """A widget of Alex's, whom it was shared with, and what each of them can do with it."""

    def __init__(self, q, kind="note"):
        self.q = q
        self.come()
        self.id = q.call(op="add", id=kind, by=self.alex.cursor, place={"output": "HEADLESS-1", "desktop": 1, "x": 300, "y": 200})["id"]
        q.window(self.id)
        wait_for(lambda: "near" not in q.about(self.id).get("kept", "near"), "where it is")

    def come(self):
        self.alex, self.kim, self.robin = (Own(self.q.s, name) for name in ("Alex", "Kim", "Robin"))

    def say(self, who, level):
        self.q.cmd("person", who if who == "everyone" else who.who, "shared", self.q.window(self.id)["id"], level)

    def may(self):
        """What Alex, Kim and Robin may, and nobody else is asked."""
        title = self.q.window(self.id)["title"]

        def one(who):
            there = [w for w in who.see()["windows"] if w.get("title") == title]
            return there and ("use" if self.q.s.q.cmd("click", who.cursor, *who.spot(title))["ok"] else "see") or "nothing"
        return one(self.alex), one(self.kim), one(self.robin)

    def with_kim_only(self, when):
        w = self.q.window(self.id)
        assert w["opened_by"] == self.alex.who and "access" not in w, (when, w)
        assert w.get("shared") == {"everyone": "nothing", "people": {str(self.kim.who): "use"}}, (when, w)
        assert self.may() == ("use", "use", "nothing"), (when, self.may())


def test_shared_stays():
    """Whom somebody shared theirs with, and nobody else, has it however it comes again: changed,
    fallen over, put back, after an error of what runs it, and when qoo starts anew."""
    with Session("shared_stays") as q:
        it = Shared(q)
        id = it.id
        assert it.may() == ("use", "use", "use")
        it.say("everyone", "nothing")
        it.say(it.kim, "use")
        it.with_kim_only("at first")
        q.stop() # (at once)
        q.serve()
        it.with_kim_only("started again")
        first = q.window(id)["pid"]
        os.kill(first, 9)
        wait_for(lambda: q.window(id)["pid"] != first, "it to come again")
        it.with_kim_only("fallen over")
        q.call(op="do", id=id, what="remove", by=it.alex.cursor)
        wait_for(lambda: not q.cmd("windows")["windows"], "it to go")
        q.call(op="back", id=id, by=1) # (by somebody else: it is still Alex's)
        q.window(id)
        it.with_kim_only("put back")
        q.source(HEARS, id)
        q.kept(id)
        wait_for(lambda: q.window(id)["title"] == "Hears", "it to be another")
        it.with_kim_only("changed")
        q.hub.kill()
        q.hub.wait()
        wait_for(lambda: not q.cmd("windows")["windows"], "it to go")
        q.serve()
        it.with_kim_only("after an error")
        q.again()
        it.come()
        it.with_kim_only("in another run of qoo")

        # It is still theirs to change, and what they say of all that they open is not of this one.
        it.say("everyone", "see")
        it.say(it.kim, "default")
        assert it.may() == ("use", "see", "see")
        it.say("everyone", "default")
        q.cmd("person", it.alex.who, "gives", "everyone", "nothing")
        assert it.may() == ("use", "use", "use")
        q.stop()
        q.serve()
        assert "shared" not in q.window(id) and it.may() == ("use", "use", "use"), q.window(id)
        other = q.window(q.call(op="add", id="note", by=it.alex.cursor)["id"])
        assert other["shared"] == {"everyone": "nothing", "people": {}}, other


def test_shared_is_damaged():
    """What cannot be read of whom one is shared with gives it to nobody; it is still its owner's,
    who can say again what it is, and an admin's."""
    with Session("shared_damaged") as q:
        it = Shared(q)
        path = os.path.join(q.dir, "data", "on", it.id, "about.json")
        for said, kim, robin in (
                ("what", "nothing", "nothing"),
                ("*=wat", "nothing", "nothing"),
                ("*=use,n:Kim=se", "nothing", "nothing"),
                ("n:Kim,*=use", "nothing", "nothing"),
                ("*=nothing,n:Kim=see,n:Robin=", "see", "nothing"),
                ("*=see,n:Somebody=use", "see", "see")): # (they are not known any more: that is no damage)
            q.stop()
            about = q.about(it.id)
            assert re.search(r"^shared=", about["kept"], re.M), about
            about["kept"] = re.sub(r"(?m)^shared=.*$", f"shared={said}", about["kept"])
            with open(path, "w") as f:
                json.dump(about, f)
            q.serve()
            w = q.window(it.id)
            assert it.may() == ("use", kim, robin), (said, it.may(), w)
            assert w["opened_by"] == it.alex.who and q.cmd("click", 1, w["x"] + 60, w["y"] + 60)["ok"], (said, w)
        it.say("everyone", "nothing")
        it.say(it.kim, "use")
        it.with_kim_only("said again")


def test_mine_has_widgets():
    """What somebody has open, in Mine: widgets and windows each by themselves; one is gone to, brought and
    taken away from there."""
    with Session("mine") as q:
        alex = Own(q.s, "Alex", "1600x900")
        ids = [q.call(op="add", id=kind, by=alex.cursor, place={"output": "HEADLESS-1", "desktop": d, "x": 60, "y": 80})["id"]
               for kind, d in (("clock", 1), ("todo", 3))]
        clock, todo = (q.window(id)["id"] for id in ids)
        term = q.s.spawn_window(alex.cursor, "foot -T plans -w 420x300 -e cat")["id"]
        q.window(q.call(op="add", id="note", by=1)["id"]) # (somebody else's)
        rows = lambda prefix="": mine_rows(q.s, alex.cursor, prefix)
        cards = lambda: {int(i[5:]) for i in rows("card-")}
        alex.cmd("sheet", "mine")
        chips = {i: r["label"].split() for i, r in rows("kind-").items()}
        assert chips == {"kind-all": ["All", "3"], "kind-apps": ["Apps", "1"], "kind-widgets": ["Widgets", "2"]}, chips
        assert cards() == {clock, todo, term}, rows()
        click_row(q.s, "kind-apps", alex.cursor)
        assert cards() == {term}, rows()
        click_row(q.s, "kind-widgets", alex.cursor)
        assert cards() == {clock, todo}, rows()

        # There: it is above the windows, as from the list of widgets.
        click_row(q.s, f"card-{todo}", alex.cursor)
        click_row(q.s, "go", alex.cursor)
        wait_for(lambda: alex.desktop() == 3 and sheet(q.s, alex.cursor) is None, "them to be there")
        assert q.window(ids[1])["on_top"] and q.window(ids[1])["desktop"] == 3, q.window(ids[1])
        # Here: about where they point.
        alex.cmd("sheet", "mine")
        click_row(q.s, "kind-widgets", alex.cursor)
        click_row(q.s, f"card-{todo}", alex.cursor)
        assert "bring" not in rows(), rows()
        click_row(q.s, f"card-{clock}", alex.cursor)
        click_row(q.s, "bring", alex.cursor)
        wait_for(lambda: q.window(ids[0])["desktop"] == 3 and sheet(q.s, alex.cursor) is None, "it to come")
        wait_for(lambda: "desktop=3" in q.about(ids[0])["kept"], "that to be kept")
        # Away, and that one alone.
        alex.cmd("sheet", "mine")
        click_row(q.s, f"card-{clock}", alex.cursor)
        click_row(q.s, "close-it", alex.cursor)
        wait_for(lambda: cards() == {todo, term}, rows)
        wait_for(lambda: ids[0] not in [w["id"] for w in q.run("list")["widgets"]], "it to be taken away")
        # (Who took it away is known: so it is theirs to put back.)
        wait_for(lambda: [h.get("who") for h in q.run("history")["history"] if h["what"] == "removed"] == ["Alex"], lambda: q.run("history"))
        assert q.call(op="back", id=ids[0], by=alex.cursor)["ok"]
        assert q.window(ids[0])["opened_by"] == alex.who and q.window(ids[0])["desktop"] == 3
        wait_for(lambda: len(cards()) == 3, "it to be there again")


def test_from_its_menu():
    with Session("menu") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        q.cmd("sheet", 1, "window", w["id"])
        q.shot("menu2")
        click_row(q.s, "do-settings")
        wait_for(lambda: q.run("list")["widgets"][0]["state"] == "settings", "its settings")
        wait_for(lambda: q.window(id)["height"] > w["height"], "room for them")
        time.sleep(0.2)
        q.shot("settings")
        q.run("do", id, "done")
        wait_for(lambda: q.window(id)["height"] == w["height"], "that to go")
        q.cmd("sheet", 1, "window", w["id"])
        click_row(q.s, "every-desktop")
        wait_for(lambda: "every=1" in q.about(id)["kept"], "that to be kept")
        q.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
        rows = {r["id"]: r for r in sheet(q.s)["rows"]}
        assert f"widget-{w['id']}" in rows and "widget-add" in rows, list(rows)
        q.shot("desktop-menu")
        click_row(q.s, f"widget-{w['id']}")
        click_row(q.s, "remove")
        wait_for(lambda: q.window_of(f"qoo.widget.{id}") is None, "it to go")


def test_any_window():
    """An ordinary window can lie on the desktop too, and be one again."""
    with Session("any") as q:
        typed = f"{q.dir}/typed"
        term = q.s.terminal(1, typed)
        q.cmd("widget", term["id"], "on")
        now = q.s.windows()[term["id"]]
        assert now["widget"] and now["width"] == now["content"]["width"], (term, now)
        assert not [i for i in json.loads(json.dumps(q.cmd("panel")).lower()).get("windows", []) if i], q.cmd("panel")
        q.s.click_window(1, term["id"])
        q.cmd("type", 1, text="still a terminal")
        q.cmd("key", 1, "Return")
        wait_for(lambda: "still a terminal" in open(typed).read(), "what was typed")
        q.cmd("widget", term["id"], "off")
        now = q.s.windows()[term["id"]]
        assert not now.get("widget") and now["width"] > now["content"]["width"], (term, now)


def test_room():
    """New ones come to their size after they are there: none is over another, or over the edge."""
    with Session("room") as q:
        place = {"output": "HEADLESS-1", "desktop": 1, "x": 700, "y": 500}
        screen = q.cmd("outputs")["outputs"][0]
        for i in range(4):
            with open(f"{q.answers}/{i + 1}", "w") as f:
                f.write(HEARS.replace("300, 260", f"{300 + 60 * i}, {200 + 40 * i}"))
        for i in range(4):
            q.call(op="ask", text=f"number {i}", place=place)
        wait_for(lambda: all(w["state"] == "trial" for w in q.run("list")["widgets"]), lambda: q.run("list"), timeout=12)
        time.sleep(0.4)
        q.shot("room")
        all_ = [q.window(w["id"]) for w in q.run("list")["widgets"]]
        assert len(all_) == 4
        for a in all_:
            assert a["x"] >= 0 and a["x"] + a["width"] <= screen["width"] and a["y"] + a["height"] <= screen["height"], (a, screen)
            for b in all_:
                assert a is b or a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"] or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"], (a, b)
        # Once it was put somewhere it stays there, whatever becomes of its size.
        one = all_[0]
        q.cmd("place", one["id"], 40, 60)
        q.run("keep", q.run("list")["widgets"][0]["id"])
        time.sleep(0.4)
        now = next(w for w in q.cmd("windows")["windows"] if w["id"] == one["id"])
        assert (now["x"], now["y"]) == (40, 60), now


def test_nowhere_free():
    """Where no place is free a new one hides as little of the others as it can: never one of them altogether, nor what its top says."""
    with Session("nowhere_free", env={"QOO_HEADLESS_SIZE": "1920x1080"}) as q:
        place = {"output": "HEADLESS-1", "desktop": 1, "x": 300, "y": 300}
        for i in range(6):
            q.call(op="try", source=HEARS.replace("300, 260", "480, 560"), by=1, place=place)
            wait_for(lambda: len(q.run("list")["widgets"]) == i + 1 and all(w["state"] == "trial" for w in q.run("list")["widgets"]), lambda: q.run("list"))
            time.sleep(0.4)
        q.shot("nowhere_free")
        all_ = [q.window(w["id"]) for w in q.run("list")["widgets"]]
        assert len({(a["x"], a["y"]) for a in all_}) == 6, all_
        for n, a in enumerate(all_): # (the later ones are above it)
            assert a["x"] >= 0 and a["x"] + a["width"] <= 1920 and a["y"] + a["height"] <= 1080, a
            seen = [x for x in range(a["x"] + 4, a["x"] + a["width"], 8) if not any(b["x"] <= x < b["x"] + b["width"] and b["y"] <= a["y"] + 20 < b["y"] + b["height"] for b in all_[n + 1:])]
            assert len(seen) * 8 > a["width"] / 2, (n, len(seen) * 8, [(b["x"], b["y"]) for b in all_])


def test_links():
    """A part of a text that can be pressed by itself, and the rest of it that cannot."""
    with Session("links") as q:
        id = q.source("""
export const widget = {name: "Links", size: [300, 200]};
export default function Links() {
  const [heard, setHeard] = useStore("heard", []);
  const note = (what) => (e) => setHeard((was) => [...was, [what, e.by.name]]);
  return <Col p={0} gap={0}><Text size={20} lineHeight={1.5}>{"one\\n"}<Text onClick={note("two")}>two two two</Text>{"\\n"}<Text onClick={note("three")}>three three</Text></Text></Col>;
}
""")
        w = q.kept(id)
        for y in (15, 45, 75):
            q.cmd("move", 1, *q.at(w, 25, y))
            q.cmd("button", 1, "left", "click")
        wait_for(lambda: len(q.heard(id)) == 2, lambda: f"two of them to be pressed: {q.heard(id)}")
        assert [h[0] for h in q.heard(id)] == ["two", "three"], q.heard(id)


def test_page():
    """A page in a browser: laid on the desktop, there again after a restart, gone when closed."""
    os.environ["QOO_WIDGETS_BROWSER"] = f"{HERE}/fake-browser"
    with Session("page") as q:
        id = q.source("""
export const widget = {name: "Site", size: [300, 200]};
export default () => <Col><Button h={200} onClick={() => asPage("example.com/a?b=c")}>Go</Button></Col>;
""")
        w = q.kept(id)
        q.cmd("place", w["id"], 420, 260)
        wait_for(lambda: "x=420" in q.about(id).get("kept", ""), "where it is")
        q.cmd("move", 1, *q.at(w, 150, 100))
        q.cmd("button", 1, "left", "click")

        def page():
            return next((w for w in q.cmd("windows")["windows"] if w["app_id"].startswith("chrome-") and w.get("widget")), None)
        p = wait_for(page, lambda: f"the page: {q.cmd('windows')}")
        assert "https://example.com/a?b=c" in p["title"], p
        assert (p["x"], p["y"]) == (420, 260), p
        q.cmd("place", p["id"], 300, 200)
        q.cmd("send", p["id"], "desktop", 2)
        kept = wait_for(lambda: "desktop=2" in q.about(id)["kept"] and "x=300" in q.about(id)["kept"] and q.about(id)["kept"], lambda: f"that it was moved: {q.about(id)}", timeout=8)
        q.stop()
        wait_for(lambda: not q.cmd("windows")["windows"], "it to go with the hub")
        q.serve()
        p = wait_for(page, "it to come back")
        assert p["desktop"] == 2 and p["kept"] == kept, (p, kept)
        q.cmd("close", p["id"])
        wait_for(lambda: not q.run("list")["widgets"], "it to be forgotten", timeout=8)


def test_page_shared():
    """What is said of a page counts too when it is taken away, or what runs them fails, right after; and
    then it is not there twice."""
    os.environ["QOO_WIDGETS_BROWSER"] = f"{HERE}/fake-browser"
    with Session("page_shared") as q:
        alex, kim = Own(q.s, "Alex"), Own(q.s, "Kim")
        id = q.source("""
export const widget = {name: "Site", size: [300, 200]};
export default () => <Col><Button h={200} onClick={() => asPage("example.com/")}>Go</Button></Col>;
""")
        w = q.kept(id)
        q.cmd("move", 1, *q.at(w, 150, 100))
        q.cmd("button", 1, "left", "click")
        pages = lambda: [w for w in q.cmd("windows")["windows"] if w["app_id"].startswith("chrome-") and w.get("widget")]
        wait_for(pages, "the page")
        wait_for(lambda: q.about(id)["page"].get("shown"), "it to be known")
        sees = lambda who: [w["title"] for w in who.see()["windows"]]
        say = lambda who, level: q.cmd("person", who, "shared", pages()[0]["id"], level)
        say("everyone", "nothing")
        q.call(op="do", id=id, what="remove", by=1)
        wait_for(lambda: not pages(), "it to go")
        q.call(op="back", id=id, by=1)
        wait_for(pages, "it to come back")
        assert pages()[0].get("shared") == {"everyone": "nothing", "people": {}} and not sees(kim), pages()
        wait_for(lambda: q.about(id)["kept"] == pages()[0]["kept"], "that to be known", timeout=5)

        q.hub.kill() # (the browser is not its child: the page stays)
        q.hub.wait()
        it = pages()[0]["id"]
        say(kim.who, "see")
        q.serve()
        wait_for(lambda: q.about(id)["kept"] == pages()[0]["kept"], "that to be known", timeout=5)
        time.sleep(1)
        assert [w["id"] for w in pages()] == [it] and len(sees(kim)) == 1, (it, pages())
        assert pages()[0]["shared"] == {"everyone": "nothing", "people": {str(kim.who): "see"}}, pages()


def test_page_unseen():
    """A page that is not for somebody is not seen by them as it opens either: qoo lays it down before it is
    shown, the first time and when it comes again. What runs them is held here until it is there."""
    os.environ["QOO_WIDGETS_BROWSER"] = f"{HERE}/fake-browser"
    with Session("page_unseen") as q:
        alex, kim = Own(q.s, "Alex"), Own(q.s, "Kim")
        q.cmd("person", alex.who, "gives", "everyone", "nothing")
        id = q.call(op="add", id="note", by=alex.cursor, place={"output": "HEADLESS-1", "desktop": 1, "x": 300, "y": 200})["id"]
        q.window(id)
        wait_for(lambda: "near" not in q.about(id).get("kept", "near"), "where it is")
        q.stop()
        about, told, go = f"{q.dir}/data/on/{id}/about.json", f"{q.dir}/data/browser/told", f"{q.dir}/go"
        q.env["QOO_FAKE_BROWSER_WAITS"] = go
        browsers = lambda: [w for w in q.cmd("windows")["windows"] if w["app_id"].startswith("chrome-")]
        titles = lambda who: [w["title"] for w in who.see()["windows"] if "https" in w["title"]]
        known = lambda w: f"{id} (page https://example.com/): window {w}\n" in open(q.log).read()

        def comes(held=None, **more):
            for path in (told, go):
                os.path.exists(path) and os.unlink(path)
            is_ = {**q.about(id), **more}
            with open(about, "w") as f:
                json.dump(is_, f)
            q.serve()
            wait_for(lambda: os.path.exists(told), "the browser")
            os.kill(q.hub.pid, 19)
            try:
                open(go, "w").close()
                w = wait_for(browsers, "its window")[0]
                assert w.get("widget") and w["opened_by"] == alex.who, w
                assert w["shared"] == {"everyone": "nothing", "people": {}} and 380 < w["width"] < 420, w
                assert not titles(kim) and titles(alex) == ["https://example.com/"], (titles(kim), titles(alex))
                if held:
                    return held(w["id"])
            finally:
                q.hub.send_signal(18) # (nothing, if it is there no more)
            wait_for(lambda: known(w["id"]), "that to be known")
            assert [n["id"] for n in browsers()] == [w["id"]] and not titles(kim), browsers()
            return w
        site = {"url": "https://example.com/"}
        w = comes(page=site, size=[400, 300], kept=f"near=1\nby={alex.cursor}\nwidth=400\nheight=300\n") # (as one that Alex has just asked for)
        wait_for(lambda: "owner=n:Alex" in q.about(id)["kept"], lambda: q.about(id))
        q.cmd("place", w["id"], 420, 260)
        q.stop()
        wait_for(lambda: not browsers(), "it to go")
        w = comes()
        assert (w["x"], w["y"]) == (420, 260), w
        q.stop()
        wait_for(lambda: not browsers(), "it to go")
        # What runs them fails before it has seen that one: then it is found by the next.
        w = comes(held=lambda w: q.hub.kill() or q.hub.wait() and w)
        q.serve()
        wait_for(lambda: known(w), "that to be known")
        time.sleep(0.5)
        assert [n["id"] for n in browsers()] == [w] and not titles(kim), browsers()
        # An ordinary window of a browser of ours, when no page is awaited, is one.
        mark = q.cmd("widget-page", text="near=1")["mark"]
        q.cmd("widget-page")
        n = q.s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T other cat")
        assert not n.get("widget"), n
        # And so is any other while one is.
        q.cmd("widget-page", text="near=1")
        assert not q.s.spawn_window(1, "env QOO_WIDGET_PAGE=no foot -T more cat").get("widget")
        assert q.s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T page cat").get("widget")
        assert not q.s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T popup cat").get("widget")
        # One that is taken away before it has come is not left there.
        q.stop()
        os.unlink(go)
        os.unlink(told)
        q.serve()
        wait_for(lambda: os.path.exists(told), "the browser")
        q.call(op="do", id=id, what="remove", by=alex.cursor)
        open(go, "w").close()
        time.sleep(1)
        wait_for(lambda: not browsers(), browsers)
        # One that is closed before it was seen by what runs them is gone, as any that is closed.
        assert q.call(op="back", id=id, by=alex.cursor).get("ok"), q.run("list")
        wait_for(lambda: os.path.exists(about) and browsers(), "it to be back")
        wait_for(lambda: "owner=n:Alex" in q.about(id)["kept"], lambda: q.about(id))
        q.stop()
        wait_for(lambda: not browsers(), "it to go")
        comes(held=lambda w: q.cmd("close", w) and wait_for(lambda: not browsers(), "it to close"))
        wait_for(lambda: not q.run("list")["widgets"], lambda: f"it to be forgotten: {q.run('list')}", timeout=8)


class Homes:
    """Alex and Kim, each on the desktop of their own; and what of it is on others."""

    def __init__(self, q):
        self.q = q
        self.come()

    def come(self):
        self.alex, self.kim = Own(self.q.s, "Alex", home=True), Own(self.q.s, "Kim", home=True)

    def at_home(self, id, who):
        w = self.q.window(id)
        assert w["home"] == who.who and w["output"] is None and w["widget"], w
        wait_for(lambda: self.q.files(id) == ["home.json"], lambda: self.q.files(id), timeout=0.5)
        return w

    def kept(self, id):
        """The place that is kept, once it is."""
        wait_for(lambda: "near" not in self.q.about(id).get("kept", "near") and self.q.about(id)["kept"] == self.q.window(id)["kept"], lambda: (self.q.about(id), self.q.window(id)))
        return dict(line.split("=", 1) for line in self.q.about(id)["kept"].splitlines())

    def titles(self, who):
        return [w.get("title") for w in who.see()["windows"]]


def test_home():
    """A widget on the desktop of somebody's own is there and nowhere else, also after a restart. What is kept
    of it is under a name that an older one of us does not look for, and nothing of it is said in the settings."""
    with Session("home") as q:
        h = Homes(q)
        alex, kim = h.alex, h.kim
        # From the menu of that desktop (which says it by the number of the person), and for whoever is there.
        q.run("open", alex.cursor, f"home:{alex.who}", 1, 400, 300)
        g = wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None), "the gallery")
        assert g["home"] == alex.who, g
        note = q.call(op="add", id="note", by=alex.cursor, place={"home": f"person:{alex.who}", "x": 300, "y": 200})["id"]
        w = h.at_home(note, alex) # (the other one makes room for it, as it is there already)
        clock = q.call(op="add", id="clock", by=alex.cursor)["id"]
        h.at_home(clock, alex)
        assert (w["x"], w["y"]) == (300, 200), w
        kept = h.kept(note)
        assert re.fullmatch("[0-9a-f]{16}", kept["home"]) and not {"output", "desktop"} & set(kept), kept
        assert h.kept(clock)["home"] == kept["home"] and h.titles(alex).count("Sticky note") == 1, (h.kept(clock), h.titles(alex))
        # Nobody else has it, and it is in none of the lists of the others.
        found = lambda who: {w["title"]: (w["where"], w["here"]) for w in q.cmd("widgets", who.cursor)["widgets"]}
        assert found(alex) == {"Sticky note": ("Your own desktop", True), "Clock": ("Your own desktop", True)}, found(alex)
        assert not found(kim) and not h.titles(kim), (found(kim), h.titles(kim))
        assert not any(q.cmd("desktops")["screens"][0]["windows"]), q.cmd("desktops")
        # Whoever is let in there has it too, and it is not called theirs.
        q.cmd("person", kim.who, "desktop", f"home:{alex.who}", 1, "use")
        assert found(kim)["Sticky note"] == ("Alex’s own desktop", False), found(kim)
        q.cmd("person", kim.who, "desktop", f"home:{alex.who}", 1, "nothing")
        # One that is asked for by somebody for a desktop that is closed to them is where they are.
        other = q.call(op="add", id="todo", by=kim.cursor, place={"home": f"person:{alex.who}", "x": 5, "y": 5})["id"]
        h.at_home(other, kim)
        assert h.kept(other)["home"] != kept["home"] and h.titles(kim) == ["To-do"], h.kept(other)
        nowhere = q.call(op="add", id="todo", by=kim.cursor, place={"home": "person:999", "x": 5, "y": 5})["id"]
        h.at_home(nowhere, kim)
        # `list`, which is printed, says that it is one, and not which.
        place = next(w["place"] for w in q.run("list")["widgets"] if w["id"] == note)
        assert place["home"] is True, place
        q.call(op="do", id=note, what="duplicate", by=alex.cursor)
        wait_for(lambda: {"Sticky note", "Sticky note 2"} <= set(h.titles(alex)), lambda: h.titles(alex))
        q.cmd("place", w["id"], 520, 340)
        wait_for(lambda: "x=520" in q.about(note)["kept"], lambda: q.about(note))
        time.sleep(0.6)

        q.again()
        h.come()
        # Alex's three can all be back before either of Kim's two.
        for widget in (clock, other, nowhere):
            q.window(widget)
        w = h.at_home(note, h.alex)
        assert (w["x"], w["y"]) == (520, 340) and w["opened_by"] == h.alex.who, w
        assert h.kept(note)["home"] == kept["home"], h.kept(note)
        wait_for(lambda: len(h.titles(h.alex)) == 3, lambda: h.titles(h.alex))
        assert sorted(h.titles(h.kim)) == ["To-do", "To-do"], h.titles(h.kim)
        assert not any(q.cmd("desktops")["screens"][0]["windows"]), q.cmd("desktops")
        for folder, _, files in os.walk(q.dir):
            for f in files:
                if "/data/" not in folder + "/" and not f.endswith(".homes"):
                    with open(os.path.join(folder, f), "rb") as said:
                        assert kept["home"].encode() not in said.read().lower(), f"{folder}/{f}"
        assert os.stat(f"{q.dir}/data").st_mode & 0o77 == 0 and os.stat(f"{q.dir}/data/on/{note}/home.json").st_mode & 0o77 == 0


def test_home_moves():
    """Between such a desktop and one for all, and back; pinned, too. As soon as it is there that is kept: qoo
    can end at any time."""
    with Session("home_moves") as q:
        h = Homes(q)
        id = q.call(op="add", id="note", by=1, place={"output": "HEADLESS-1", "desktop": 2, "x": 300, "y": 200})["id"]
        w = q.window(id)["id"]
        assert h.kept(id)["output"] == "HEADLESS-1" and q.files(id) == ["about.json"]
        time.sleep(0.6)
        for _ in range(2):
            q.cmd("send", w, "screen", f"home:{h.alex.who}")
            wait_for(lambda: q.files(id) == ["home.json"] and "home=" in q.about(id)["kept"], lambda: q.about(id), timeout=0.4)
            assert not any(q.cmd("desktops")["screens"][0]["windows"]) and h.titles(h.alex) == ["Sticky note"], h.titles(h.alex)
            q.cmd("send", w, "screen", "HEADLESS-1")
            wait_for(lambda: q.files(id) == ["about.json"] and "output=HEADLESS-1" in q.about(id)["kept"], lambda: q.about(id), timeout=0.4)
            assert "home=" not in q.about(id)["kept"] and not h.titles(h.alex), q.about(id)
        # Brought there by whoever is there, on top, and on every desktop: it is on theirs alone.
        q.cmd("widgets", h.alex.cursor, "bring", w)
        h.at_home(id, h.alex)
        q.cmd("pin", w, "desktops", "on")
        q.cmd("widgets", h.alex.cursor, "visit", w)
        wait_for(lambda: "every=1" in q.about(id)["kept"], lambda: q.about(id))
        assert not h.titles(h.kim) and h.titles(h.alex) == ["Sticky note"]
        q.again()
        h.come()
        w = h.at_home(id, h.alex)
        assert w["every_desktop"] and not h.titles(h.kim) and h.titles(h.alex) == ["Sticky note"], (w, h.titles(h.kim))
        assert not any(q.cmd("desktops")["screens"][0]["windows"]), q.cmd("desktops")
        # Taken away from there, it is not in what an older one lists either; and it comes back there.
        q.call(op="do", id=id, what="remove", by=h.alex.cursor)
        gone = f"{q.dir}/data/gone/{id}"
        wait_for(lambda: os.path.isdir(gone), "it to be taken away")
        assert "home.json" in os.listdir(gone) and "about.json" not in os.listdir(gone), os.listdir(gone)
        q.call(op="back", id=id, by=h.alex.cursor)
        h.at_home(id, h.alex)


def test_home_bring_back():
    """The owner brings a widget out of their home from Mine, then back in. Its data travels with it."""
    with Session("home_bring_back") as q:
        h = Homes(q)
        alex = h.alex
        id = q.call(op="try", source=HEARS, by=alex.cursor)["id"]
        w = q.kept(id)["id"]
        h.at_home(id, alex)
        alex.cmd("click", *alex.spot("Hears", 150, 36))
        first = wait_for(lambda: q.heard(id, "click"), "Alex's click")
        alex.cmd("desktop", 2)
        alex.cmd("sheet", "mine")
        click_row(q.s, f"card-{w}", alex.cursor)
        click_row(q.s, "bring", alex.cursor)
        wait_for(lambda: q.files(id) == ["about.json"], lambda: q.files(id))
        assert h.kept(id)["desktop"] == "2" and h.titles(alex) == ["Hears"], q.window(id)
        # Others see a grey box until it is shared, also in another run; at home it is as it was.
        assert q.window(id)["shared"]["everyone"] == "box" and h.kept(id)["boxed"] == "1", h.kept(id)
        h.kim.cmd("desktop", 2)
        assert h.titles(h.kim) == [None], h.titles(h.kim)
        q.again()
        h.come()
        alex = h.alex
        w = wait_for(lambda: q.window(id), "the widget in another run")["id"]
        h.kim.cmd("desktop", 2)
        wait_for(lambda: h.titles(h.kim) == [None], lambda: h.titles(h.kim))
        alex.cmd("desktop", "home", alex.who)
        alex.cmd("widgets", "bring", w)
        h.at_home(id, alex)
        assert "home" in h.kept(id) and "boxed" not in h.kept(id), q.about(id)
        assert not q.window(id).get("shared"), q.window(id)
        q.again()
        h.come()
        w = h.at_home(id, h.alex)
        assert w["opened_by"] == h.alex.who and h.titles(h.alex) == ["Hears"], w
        h.alex.cmd("click", *h.alex.spot("Hears", 150, 36))
        wait_for(lambda: len(q.heard(id, "click")) == 2, lambda: q.heard(id))
        assert [x[1] for x in q.heard(id, "click")] == ["Alex", "Alex"], q.heard(id)
        assert q.heard(id, "click")[:1] == first, q.heard(id)


def test_home_quit():
    """Quit as soon as a widget goes home and sharing stops on another. Neither comes back in public."""
    with Session("home_quit") as q:
        h = Homes(q)
        alex = h.alex
        place = {"output": "HEADLESS-1", "desktop": 2, "x": 300, "y": 200}
        note, clock = [q.call(op="add", id=kind, by=alex.cursor, place=place)["id"] for kind in ("note", "clock")]
        for id in (note, clock):
            assert h.kept(id)["desktop"] == "2", q.about(id)
        q.cmd("person", "everyone", "shared", q.window(clock)["id"], "nothing")
        alex.cmd("widgets", "bring", q.window(note)["id"])
        q.again()
        h.come()
        assert h.at_home(note, h.alex)["opened_by"] == h.alex.who
        assert q.window(clock)["shared"]["everyone"] == "nothing", q.window(clock)
        assert h.titles(h.alex) == ["Sticky note"]
        h.kim.cmd("desktop", 2)
        assert not h.titles(h.kim) and not h.kim.cmd("widgets")["widgets"]


def test_home_sharing():
    """Whoever is invited to the home also needs a share of the widget, even after a restart."""
    with Session("home_sharing") as q:
        h = Homes(q)
        alex, kim = h.alex, h.kim
        robin = Own(q.s, "Robin", home=True)
        id = q.call(op="try", source=HEARS, by=alex.cursor)["id"]
        w = q.kept(id)["id"]
        h.at_home(id, alex)
        alex.cmd("sheet", "mine", w)
        rows = mine_rows(q.s, alex.cursor)
        assert "home-who" in rows and "stop" not in rows, rows
        click_row(q.s, "home-who", alex.cursor)
        for one in (kim, robin):
            pick(q.s, f"who-{one.who}", "use", alex.cursor)
            one.cmd("desktop", "home", alex.who)
        alex.cmd("sheet", "close")
        alex.cmd("sheet", "mine", w)
        click_row(q.s, "stop", alex.cursor)
        click_row(q.s, f"let-{kim.who}", alex.cursor)
        click_row(q.s, "pick-see", alex.cursor)
        assert not h.titles(robin) and not robin.cmd("widgets")["widgets"]
        assert not q.s.q.cmd("click", kim.cursor, *kim.spot("Hears", 150, 36))["ok"]
        click_row(q.s, "pick-type", alex.cursor)
        alex.cmd("sheet", "close")
        kim.cmd("click", *kim.spot("Hears", 150, 36))
        wait_for(lambda: q.heard(id, "click"), "Kim's click")
        assert [x[1] for x in q.heard(id, "click")] == ["Kim"], q.heard(id)
        assert h.kept(id)["shared"] == "*=nothing,n:Kim=use", q.about(id)
        q.again()
        h.come()
        alex, kim = h.alex, h.kim
        robin = Own(q.s, "Robin", home=True)
        w = h.at_home(id, alex)
        kim.cmd("widgets", "visit", w["id"])
        kim.cmd("click", *kim.spot("Hears", 150, 36))
        wait_for(lambda: len(q.heard(id, "click")) == 2, lambda: q.heard(id))
        robin.cmd("desktop", "home", alex.who)
        assert not h.titles(robin) and not robin.cmd("widgets")["widgets"]
        q.cmd("person", kim.who, "desktop", f"home:{alex.who}", 1, "nothing")
        assert not h.titles(kim) and not kim.cmd("widgets")["widgets"]
        assert h.titles(alex) == ["Hears"]
        # Sharing the source gives away none of the stored clicks or the home and its guests.
        with open(f"{q.dir}/data/on/{id}/versions/1.jsx") as f:
            source = f.read()
        q.call(op="do", id=id, what="share-copy", by=alex.cursor)
        wait_for(lambda: q.cmd("clip", alex.cursor).get("text") == source, "the source on Alex's clipboard")
        q.call(op="do", id=id, what="share-file", by=alex.cursor)
        with open(f"{q.dir}/Downloads/hears.widget.jsx") as f:
            assert f.read() == source


def test_home_forgotten():
    """When somebody is forgotten, their widgets wait where they are, for admins only: whoever was let in there is
    not any more, and somebody new who is called the same has nothing of it. After a restart, too."""
    with Session("home_forgotten") as q:
        h = Homes(q)
        id = q.call(op="add", id="note", by=h.alex.cursor)["id"]
        w = h.at_home(id, h.alex)
        kept = h.kept(id)["home"]
        q.cmd("person", "everyone", "desktop", f"home:{h.alex.who}", 1, "all")
        q.cmd("person", h.kim.who, "window", w["id"], "use")
        found = lambda who: {n["title"]: n["where"] for n in q.cmd("widgets", who.cursor)["widgets"]}

        def admin():
            sam = Own(q.s, "Sam")
            q.cmd("person", sam.who, "admin", "on")
            return sam
        sam = admin()
        assert found(h.kim) == found(sam) == {"Sticky note": "Alex’s own desktop"}, (found(h.kim), found(sam))
        q.cmd("audience", h.alex.id, "end")
        q.cmd("person", h.alex.who, "forget")

        def waits():
            new = Own(q.s, "Alex", home=True)
            n = q.window(id) # (after a restart it may take a moment)
            for who in (new, h.kim):
                assert not h.titles(who) and not found(who), (h.titles(who), found(who))
            assert found(sam) == {"Sticky note": "A desktop left behind"}, found(sam)
            assert [n["where"] for n in q.cmd("widgets", 1)["widgets"]] == ["A desktop left behind"], "that is an admin's screen"
            assert n["home"] == 0 and n["archive"] and q.files(id) == ["home.json"], n
            assert h.kept(id)["home"] == kept and not any(q.cmd("desktops")["screens"][0]["windows"]), h.kept(id)
            return n["id"]
        waits()
        time.sleep(0.6)
        q.again()
        h.kim = Own(q.s, "Kim", home=True)
        sam = admin()
        w = waits()
        # An admin can have it.
        assert not q.s.q.cmd("widgets", h.kim.cursor, "bring", w)["ok"]
        q.cmd("widgets", sam.cursor, "bring", w)
        wait_for(lambda: q.files(id) == ["about.json"] and "output=HEADLESS-1" in q.about(id)["kept"], lambda: q.about(id))


def test_home_unknown():
    """One whose place cannot be read is kept back: not guessed, and not lost. An admin finds it in the list, and has
    it put where they are; who may do what with it stays as it was."""
    with Session("home_unknown") as q:
        h = Homes(q)
        ids = [q.call(op="add", id=kind, by=h.alex.cursor)["id"] for kind in ("note", "clock")]
        id, other = ids
        w = h.at_home(id, h.alex)
        q.cmd("person", "everyone", "shared", w["id"], "nothing")
        q.cmd("person", h.kim.who, "window", w["id"], "nothing") # (as it is there; but it may go to where others are)
        wait_for(lambda: "limits=" in q.about(id)["kept"], lambda: q.about(id))
        h.kept(id), h.kept(other)
        q.stop()
        for one, is_ in ((id, "0123456789abcdeg"), (other, "")):
            about = q.about(one)
            about["kept"] = re.sub("home=.*", "home=" + is_, about["kept"])
            with open(f"{q.dir}/data/on/{one}/home.json", "w") as f:
                json.dump(about, f)
        q.serve()
        wait_for(lambda: sorted(q.run("list")["held"]) == sorted(ids), lambda: q.run("list"))
        assert not q.run("list")["widgets"] and not q.cmd("windows")["windows"], q.cmd("windows")
        assert q.files(id) == ["home.json"] and "is kept back" in open(q.log).read()
        gallery = gallery_of(q, h.kim.cursor)
        press = lambda who, x, y: (q.cmd("move", who, gallery["x"] + x, gallery["y"] + y), q.cmd("button", who, "left", "click"))
        q.cmd("close", gallery["id"])
        wait_for(lambda: not q.cmd("windows")["windows"], "that to close")
        gallery = gallery_of(q)
        press(1, *ON)
        gallery_shows(q, gallery, "Put it here", lambda image: image.crop((image.width - 106, 205, image.width - 45, 225)).getextrema()[0][1] > 115)
        q.shot("home-held")
        press(1, gallery["width"] - 88, 214)
        w = wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"].startswith("qoo.widget.")), None), "one of them")
        assert w["output"] == "HEADLESS-1" and len(q.run("list")["held"]) == 1, (w, q.run("list"))
        rest = q.run("list")["held"]
        came = next(i for i in ids if i not in rest)
        wait_for(lambda: q.files(came) == ["about.json"], lambda: q.files(came))
        assert w["opened_by"] == h.alex.who, w
        if came == id:
            assert w["access"]["people"] == {str(h.kim.who): "nothing"} and w["shared"]["everyone"] == "nothing", w


def test_home_says_nothing():
    """What is open on the desktop of one is not told to a widget on that of another; and what a widget on one has to
    say is for whoever may find it there."""
    with Session("home_says_nothing") as q:
        h = Homes(q)
        h.sam = Own(q.s, "Sam", home=True)
        q.cmd("spawn", h.kim.cursor, text="foot -T Kims cat")
        q.cmd("spawn", h.alex.cursor, text="foot -T Mine -w 300x200 cat")
        wait_for(lambda: len(q.cmd("windows")["windows"]) == 2, "two windows")
        source = """
export const widget = {name: "Tells", size: [300, 200]};
export default function Tells() {
  const { people, desktops, windows } = useQoo();
  const [seen, setSeen] = useStore("seen", null);
  useEffect(() => { if (people.length) setSeen({ people: people.map((p) => [p.name, p.desktop]), desktops: desktops.map((d) => [d.index, d.name, d.windows, d.here]), windows: windows.map((w) => w.title) }); }, [people, desktops, windows]);
  return <Col><Button h={100} onClick={() => notify("Secret", "of mine")}>Say it</Button><Button h={100} onClick={() => goTo({ desktop: 1 })}>Go</Button></Col>;
}
"""
        with open(f"{q.dir}/tells.jsx", "w") as f:
            f.write(source)
        id = q.call(op="try", source=source, by=h.alex.cursor)["id"]
        w = h.at_home(id, h.alex)
        q.run("keep", id)
        q.run("do", id, "done")
        seen = lambda: q.data(id).get("seen") or {}
        wait_for(lambda: seen().get("windows") == ["Mine"], lambda: (seen(), q.cmd("windows")))
        assert dict(seen()["people"]) == {"1": None, "Alex": 1, "Kim": None, "Sam": None}, seen()
        assert "HOME-" not in json.dumps(q.cmd("people")), q.cmd("people")
        assert [d[:2] for d in seen()["desktops"]] == [[1, "Alex’s own"]] and seen()["desktops"][0][3] is True, seen()
        q.cmd("person", h.sam.who, "desktop", f"home:{h.alex.who}", 1, "see")
        press = lambda y: h.alex.cmd("click", *h.alex.spot("Tells", 100, y))
        room = next(o for o in q.cmd("homes")["homes"] if o["person"] == h.alex.who)
        q.cmd("place", w["id"], room["width"] - 310, room["height"] - 210) # (from under the other window)
        press(50)
        for who in (h.alex, h.sam):
            wait_for(lambda: qoo_tests.recent_dot(q.s, who), lambda: (who.who, q.cmd("audience", who.id, "see"), q.window(id), q.cmd("panel", who.cursor)))
        assert not q.s.notifications() and not qoo_tests.recent_dot(q.s, h.kim)
        h.kim.cmd("click", *h.kim.item("clock"))
        assert "Secret" not in json.dumps(sheet(q.s, h.kim.cursor))
        h.sam.cmd("click", *h.sam.item("clock"))
        assert "Tells: Secret" in json.dumps(sheet(q.s, h.sam.cursor)), sheet(q.s, h.sam.cursor)
        # There is one desktop there, and they are on it.
        press(150)
        time.sleep(0.3)
        assert h.alex.now()["home"] == h.alex.who, h.alex.now()
        # On a desktop for all it says that to all, as ever.
        q.cmd("send", w["id"], "screen", "HEADLESS-1")
        wait_for(lambda: len(seen().get("desktops", [])) == 4 and not seen()["windows"], seen)
        time.sleep(10)
        q.cmd("move", 1, *q.at(q.window(id), 100, 50))
        q.cmd("button", 1, "left", "click")
        wait_for(lambda: any(n["summary"] == "Tells: Secret" for n in q.s.notifications()), q.s.notifications)


def test_home_unnamed():
    """What an admin has in the lists of the gallery can be on a screen for all: a widget on somebody's own desktop
    is there, and neither its name nor what was asked for. Whoever it is about has it as it is."""
    import asyncio
    from types import SimpleNamespace
    with Session("home_unnamed") as q:
        h = Homes(q)
        ids = [q.call(op="add", id="todo", by=by, place=place)["id"] for by, place in ((h.alex.cursor, None), (1, {"output": "HEADLESS-1", "desktop": 1, "x": 9, "y": 9}))]
        h.at_home(ids[0], h.alex)
        for id in ids:
            q.window(id), h.kept(id)
            q.call(op="do", id=id, what="remove", by=h.alex.cursor if id == ids[0] else 1)
            wait_for(lambda: os.path.isdir(f"{q.dir}/data/gone/{id}"), "it to be taken away")
        q.stop()
        os.environ["QOO_WIDGETS_DATA"] = f"{q.dir}/data"
        sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
        from hub import hub, history
        told = []

        async def people():
            return [{"id": 1, "cursor": 1, "admin": True, "name": "1"}, {"id": 2, "cursor": 2, "admin": True, "name": "Alex"}]

        async def cmd(*a, **kw):
            return {"widgets": []}

        async def may_have_made(by):
            return True
        past = history.History()
        n = past.add("made", id=ids[0], name="Budget", text="what I owe to whom", why="no", model="m", effort="low")
        past.more(n, who="Alex")
        its = SimpleNamespace(soon=lambda work: work.close(), people=people, widgets={}, held={"abc123": None}, took={ids[0]: 2}, took_by={}, drawing={}, history=past, built_in="/nowhere", qoo=SimpleNamespace(cmd=cmd), in_folder=hub.Hub.in_folder,
                              is_theirs=lambda id, who: hub.Hub.is_theirs(its, id, who), may_have_made=may_have_made, maker=SimpleNamespace(told=lambda *a: None, looked=0))

        async def lists(person):
            g = hub.Gallery(its, person, person, None)
            g.send = lambda line: told.append(json.loads(line[1:]))
            for view in ("on", "history"):
                g.view = view
                await g.fill()
            return told[-2], told[-1]
        on, was = asyncio.run(lists(1))
        assert {w["id"]: w["name"] for w in on["gone"]} == {ids[0]: "A widget of somebody’s own", ids[1]: "To-do"}, on
        assert [w["id"] for w in on["held"]] == ["abc123"] and "abc123" not in on["held"][0]["name"], on
        text = json.dumps(was, ensure_ascii=False)
        assert "Budget" not in text and "owe" not in text and '"no"' not in text and "own desktop" in text, was
        assert [a["name"] for a in was["history"] if a["id"] == ids[1]] == ["To-do"] * 2, was
        on, was = asyncio.run(lists(2))
        assert {w["name"] for w in on["gone"]} == {"To-do"} and "Budget" in json.dumps(was) and "owe" in json.dumps(was), (on, was)


def test_home_page():
    """A page in a browser on the desktop of somebody's own is laid there as it comes, and comes back there."""
    os.environ["QOO_WIDGETS_BROWSER"] = f"{HERE}/fake-browser"
    with Session("home_page") as q:
        h = Homes(q)
        id = q.call(op="add", id="note", by=h.alex.cursor)["id"]
        h.at_home(id, h.alex)
        h.kept(id)
        q.stop()
        path, go = f"{q.dir}/data/on/{id}/home.json", f"{q.dir}/go"
        about = {**q.about(id), "page": {"url": "https://example.com/"}, "size": [400, 300]}
        about["kept"] += "width=400\nheight=300\n"
        with open(path, "w") as f:
            json.dump(about, f)
        browsers = lambda: [w for w in q.cmd("windows")["windows"] if w["app_id"].startswith("chrome-")]
        q.env["QOO_FAKE_BROWSER_WAITS"] = go
        q.serve()
        wait_for(lambda: os.path.exists(f"{q.dir}/data/browser/told"), "the browser")
        os.kill(q.hub.pid, 19) # (what is seen of it now is qoo's doing alone)
        open(go, "w").close()
        w = wait_for(browsers, "its window")[0]
        assert w["home"] == h.alex.who and w["widget"] and not h.titles(h.kim) and h.titles(h.alex) == ["https://example.com/"], w
        os.kill(q.hub.pid, 18)
        q.cmd("place", w["id"], 420, 260)
        wait_for(lambda: "x=420" in q.about(id)["kept"], lambda: q.about(id))
        assert "home=" in q.about(id)["kept"]
        q.cmd("place", w["id"], 450, 280) # quit before the hub asks where the page is again
        q.again()
        h.come()
        w = wait_for(browsers, "it to come back")[0]
        assert (w["home"], w["x"], w["y"]) == (h.alex.who, 450, 280) and not h.titles(h.kim), w
        # On a desktop for all, and what runs them hears of that.
        q.cmd("send", w["id"], "screen", "HEADLESS-1")
        wait_for(lambda: q.files(id) == ["about.json"] and "output=HEADLESS-1" in q.about(id)["kept"], lambda: q.about(id))
        # Its desktop cannot be told any more: no browser is started for it.
        q.stop()
        wait_for(lambda: not browsers(), "it to go")
        about = {**q.about(id), "kept": "home=nobody\nx=1\ny=1\nwidth=400\nheight=300\n"}
        os.unlink(f"{q.dir}/data/on/{id}/about.json")
        with open(path, "w") as f:
            json.dump(about, f)
        os.unlink(f"{q.dir}/data/browser/told")
        q.serve()
        wait_for(lambda: q.run("list")["held"] == [id], lambda: q.run("list"))
        time.sleep(0.3)
        assert not os.path.exists(f"{q.dir}/data/browser/told") and not browsers()


def test_half_asked():
    """Somebody who asks qoo for something and is gone before the answer: the next one has the
    answer to their own question, and nothing is asked twice because it takes long."""
    import asyncio
    sys.path.insert(0, os.path.join(ROOT, "widgets", "hub"))
    import qoo
    asked = []

    async def answers(reader, writer):
        while line := (await reader.readline()).decode().strip():
            asked.append(line)
            await asyncio.sleep(6 if line == "slow" else 0.2)
            try:
                writer.write(json.dumps({"ok": True, "to": line}).encode() + b"\n")
            except OSError:
                return

    async def all_of_it():
        os.environ["QOO_SOCKET"] = os.path.join(OUT, f"half-{os.getpid()}.sock")
        server = await asyncio.start_unix_server(answers, os.environ["QOO_SOCKET"])
        there = qoo.Qoo()
        for wait in (0, 0.05, 0.1):
            gone = asyncio.ensure_future(there.cmd("first"))
            await asyncio.sleep(wait)
            gone.cancel()
            assert (await there.cmd("second"))["to"] == "second"
        assert not (await there.cmd("slow"))["ok"] and asked.count("slow") == 1, asked
        assert (await there.cmd("third"))["to"] == "third"
        server.close()
    asyncio.run(all_of_it())


def test_fast():
    """Keys and presses that come faster than it is drawn: each finds what the one before it did."""
    with Session("fast") as q:
        id = q.source("""
export const widget = {name: "Hears", size: [300, 260]};
export default function Hears() {
  const [heard, setHeard] = useStore("heard", []);
  const [text, setText] = useState(""), [n, setN] = useState(0);
  return <Col p={16} gap={8}>
    <Box h={40} bg="fill" onClick={() => { setN(n + 1); setHeard([...heard, ["n", n + 1]]); }}><Text>{n}</Text></Box>
    <Input value={text} placeholder="Type" onChange={setText} onSubmit={() => { setHeard([...heard, ["said", text]]); setText(""); }} />
  </Col>;
}
""")
        w = q.kept(id)
        q.cmd("move", 1, *q.at(w, 150, 36))
        for _ in range(12):
            q.cmd("button", 1, "left")
        wait_for(lambda: len(q.heard(id, "n")) == 12, lambda: q.heard(id))
        assert [h[1] for h in q.heard(id, "n")] == list(range(1, 13)), q.heard(id)
        q.cmd("click", 1, *q.at(w, 100, 82))
        for i in range(8):
            q.cmd("type", 1, text=f"number {i}")
            q.cmd("key", 1, "Return")
        wait_for(lambda: len(q.heard(id, "said")) == 8, lambda: q.heard(id))
        assert [h[1] for h in q.heard(id, "said")] == [f"number {i}" for i in range(8)], q.heard(id)


def use_library(called, names):
    """Those that are for several people, used by two at the same time: each does what it is there for."""
    with Session(called) as q:
        other = q.s.new_cursor("Kim") if hasattr(q.s, "new_cursor") else q.cmd("cursor-new", "Kim")["cursor"]["id"]
        both = 1, other
        at = {}
        for k, name in enumerate(names):
            q.cmd("desktop", 1, 1 + k // 3)
            id = q.call(op="add", id=name, by=1, place={"output": "HEADLESS-1", "desktop": 1 + k // 3, "x": 20 + 420 * (k % 3), "y": 60})["id"]
            wait_for(lambda: q.window(id), name)
            at[name] = id
        time.sleep(0.5)

        def go(name):
            q.cmd("desktop", 1, 1 + names.index(name) // 3)
            q.cmd("desktop", other, 1 + names.index(name) // 3)
            return q.window(at[name])

        def press(who, w, x, y):
            q.cmd("click", who, *q.at(w, x, y))

        def together(*words): # letter by letter, in turns
            for i in range(max(map(len, words))):
                for who, word in zip(both, words):
                    if word[i:i + 1]:
                        q.cmd("type", who, text=word[i])

        def store(name, key, right):
            wait_for(lambda: right(q.data(at[name]).get(key)), lambda: (name, q.data(at[name])))

        if "draw" in names:
            w = go("draw")
            for who, y in zip(both, (90, 170)):
                q.cmd("move", who, *q.at(w, 60, y))
                q.cmd("button", who, "left", "down")
            for x in range(80, 300, 20): # (over the words in the middle, too)
                for who, y in zip(both, (90, 170)):
                    q.cmd("move", who, *q.at(w, x, y))
            for who in both:
                q.cmd("button", who, "left", "up")
            store("draw", "strokes", lambda all: all and len(all) == 2 and all[0]["by"] != all[1]["by"] and len(all[0]["p"]) > 10)
            assert q.window(at["draw"])["x"] == w["x"], "it was carried"

        for name, y, key, text in (("todo", 327, "items", "text"), ("poll", 265, "options", "text"), ("habits", 215, "habits", "name"), ("score", 245, "players", "name"),
                                   ("calendar", 407, "days", None)):
            if name not in names:
                continue
            w = go(name)
            for who in both:
                press(who, w, 110, y)
            together("first one", "second")
            time.sleep(0.15)
            q.shot("each-" + name)
            for who in both:
                q.cmd("key", who, "Return")
            if text:
                store(name, key, lambda all: all and sorted(x[text] for x in all)[-2:] == ["first one", "second"])
            else:
                store(name, key, lambda days: days and sorted(x["text"] for x in next(iter(days.values()))) == ["first one", "second"])
        if "board" in names:
            w = go("board")
            press(1, w, 173, 32)
            time.sleep(0.2)
            q.cmd("type", 1, text="a card")
            q.cmd("key", 1, "Return")
            store("board", "cards", lambda all: all and [c["text"] for c in all] == ["a card"])

        for name, x, y in (("note", 100, 60), ("shapes", None, None), ("textpad", 100, 60)):
            if name not in names:
                continue
            w = go(name)
            x, y = x or w["width"] // 2, y or w["height"] // 2
            press(1, w, x, y)
            press(other, w, x, y)
            together("one ", "two ")
            wait_for(lambda: "one " in str(q.data(at[name])) and "two " in str(q.data(at[name])), lambda: (name, q.data(at[name])))
        if "html" in names:
            w = go("html")
            press(1, w, 200, 150)
            q.cmd("type", 1, text="<h1>Hello</h1><p>there</p>")
            press(1, w, w["width"] - 45, w["height"] - 34)
            store("html", "page", lambda page: page and page["html"].startswith("<h1>"))
        for n in range((len(names) + 2) // 3):
            q.cmd("desktop", 1, n + 1)
            time.sleep(0.4)
            q.shot(f"{called}-{n + 1}")


def test_icons():
    """Every icon that our own windows show is one there is. (One that is not is a circle.)"""
    import glob
    import re
    names = set()
    for path in glob.glob(f"{FROM}/js/*.jsx") + glob.glob(f"{FROM}/../share/qoo-widgets/*.jsx"):
        with open(path) as f:
            for one in re.findall(r'<Icon name=("[^"]*"|\{[^}]*\})|\bicon=("[^"]*"|\{[^}]*\})|\bicon: ("[^"]*")', f.read()):
                names.update(re.findall(r'(?<!=== )"([a-z0-9-]+)"', "".join(one)))
    names |= {"app-window", "panel-top", "house", "globe"} # (js/question.jsx has them in a table)
    assert len(names) > 15, names
    with Session("icons") as q:
        check = lambda names: q.call(op="check", source='export const widget = {name: "Icons", size: [400, 400]};\nexport default () => <Col>%s</Col>;' % "".join(f'<Icon name="{n}" size={{8}} />' for n in names))
        r = check(sorted(names))
        assert not r["report"]["error"] and not [w for w in r["report"]["warnings"] if "icon" in w], r["report"]
        assert [w for w in check(["no-such-icon-as-this"])["report"]["warnings"] if "icon" in w], "it would not say so"


def test_library_sides():
    """Even at three quarters there is room to clear the drawing, add a point and see the fork count."""
    with Session("library_sides") as q:
        files = {w["id"]: w["file"] for w in q.call(op="library")["widgets"] if not w["mine"]}
        for name in ("draw", "score", "repo"):
            with open(files[name]) as f:
                r = q.call(op="check", source=f.read(), sample=True)["report"]
            assert not r["error"] and not r["sides"], (name, r)


def test_library_keeps():
    """Each example arrives from outside, changes the picture and can be edited here."""
    with Session("library_keeps") as q:
        _, well, _, _ = an_agent(q, "windows=all", "Finch")
        for name in ("todo", "board", "poll", "note", "textpad", "score", "countdown", "links", "habits", "calendar", "world", "shapes"):
            q.cmd("move", 1, 1400, 800)
            widget = well("library", id=name)["widget"]
            examples = {k: info["example"] for k, info in widget["keeps"].items() if info["about"].strip()}
            assert examples and len(examples) == len(widget["keeps"]), name
            id = well("add", id=name)["widget"]["id"]
            w = q.window(id)

            def picture():
                return q.cmd("shot", "window", w["id"])["png"]

            def put():
                before = picture()
                well("put", id=id, store=examples)
                wait_for(lambda: picture() != before, lambda: (name, "new contents"))
                stored = well("read", id=id)["store"]
                assert all(stored.get(k) == v for k, v in examples.items()), name
                assert not next(x for x in well("list")["widgets"] if x["id"] == id)["error"], name

            def click(x, y):
                q.cmd("click", 1, *q.at(w, x, y))

            def saved(key):
                def changed():
                    store = well("read", id=id)["store"]
                    return store if key in store and store[key] != examples[key] else None
                return wait_for(changed, lambda: (name, key, "a change"))[key]

            put()
            q.shot("filled-" + name)
            if name == "todo":
                click(27, 61)
                items = saved("items")
                assert items[0]["done"]["by"] and items[1] == examples["items"][1], items
                examples = {"items": [{"text": 17}, {"text": "Second"}]}
                put()
                click(27, 61)
                first, second = saved("items")
                assert first["done"] and first["text"] == "17" and "done" not in second
            elif name == "board":
                q.cmd("drag", 1, *q.at(w, 80, 74), *q.at(w, 470, 74))
                assert {c["id"]: c["col"] for c in saved("cards")} == {1: 2, 2: 1}
            elif name == "poll":
                click(85, 72)
                assert len(saved("options")[0]["votes"]) == 2
            elif name == "note":
                q.cmd("move", 1, *q.at(w, 80, 80))
                time.sleep(0.1)
                click(24, 198)
                assert saved("paper") == 0
            elif name == "textpad":
                click(28, 23)
                assert saved("at") == examples["pages"][0]["id"]
            elif name == "score":
                click(239, 75)
                assert saved("players")[0]["n"] == examples["players"][0]["n"] + 1
            elif name == "links":
                click(291, 29)
                click(51, 80)
                assert saved("links") == examples["links"][1:]
            elif name == "habits":
                click(292, 62)
                assert saved("habits")[0]["days"]
            elif name == "calendar":
                click(110, 407)
                q.cmd("type", 1, text="Tea")
                q.cmd("key", 1, "Return")
                day = next(iter(examples["days"]))
                assert [e["text"] for e in saved("days")[day]] == [e["text"] for e in examples["days"][day]] + ["Tea"]
            elif name == "world":
                click(289, 31)
                q.cmd("type", 1, text="Toronto")
                q.cmd("key", 1, "Return")
                assert saved("places")[-1] == ["Toronto", "America/Toronto"]
            elif name == "shapes":
                click(100, 60)
                q.cmd("type", 1, text="!")
                assert "!" in saved("text")
            well("remove", id=id)


def test_agent_list():
    """When the second agent asks a question, the first row takes us to its desktop."""
    with Session("agent_list") as q:
        id = q.call(op="add", id="agents", by=1)["id"]
        w = q.window(id)
        q.cmd("move", 1, 1400, 800)

        pine, _, _, _ = an_agent(q, "windows=all", "Pine")
        q.cmd("move", pine["cursor"], 100, 750)
        share, _, _, raw = an_agent(q, "windows=all", "Willow")
        q.cmd("desktop", share["cursor"], 2)
        assert raw(f"doing {share['cursor']} waiting <Choose a plan> " + "a" * 104)["ok"]
        # The waiting badge in the header distinguishes this update from either arrival.
        def waiting():
            image = qoo_tests.shot_image(q.cmd("shot", "window", w["id"]))
            r, g, b = image.getpixel((270, 27))[:3]
            return r > 200 and g > 130 and b < 140
        wait_for(waiting, "the waiting badge")
        q.shot("agent-list")
        q.cmd("click", 1, *q.at(w, 100, 80))
        wait_for(lambda: q.s.cursors()[1]["desktop"] == 2, "the desktop of the agent waiting")


def test_library():
    use_library("library", ["draw", "todo", "poll", "board", "score", "habits"])


def test_library_more():
    use_library("library_more", ["note", "shapes", "textpad", "html", "calendar"])


def test_gallery_twice():
    """Two opens by one cursor during startup share one gallery."""
    with Session("gallery_twice") as q:
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(os.path.join(q.s.runtime, "qoo-widgets", "wayland-0.sock"))
            client.sendall(b'{"op":"open","by":1}\n' * 2)
            answers = client.makefile()
            assert all(json.loads(answers.readline())["ok"] for _ in range(2))
        galleries = lambda: [w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"]
        wait_for(galleries, "the gallery to open")
        time.sleep(0.4)
        assert len(galleries()) == 1, galleries()
        other = q.s.new_cursor("Kim")
        assert q.call(op="open", by=other)["ok"]
        wait_for(lambda: len(galleries()) == 2, "one gallery each")
        q.stop()
        wait_for(lambda: not galleries(), "both galleries to close")


def gallery_shows(q, w, what, ready):
    """The window can already take input while the hub is still preparing the page."""
    wait_for(lambda: ready(qoo_tests.shot_image(q.cmd("shot", "window", w["id"]))), what)


def library_shown(q, w):
    # The coloured margin of the first card appears with the list, before its thumbnail arrives.
    x = 22 if w["width"] < 600 else 32
    y = 395 if w["width"] < 600 else 355 # (there the kinds take two lines)
    gallery_shows(q, w, "the first library card", lambda image: image.getpixel((x, y))[2] > 75)


def gallery_of(q, cursor=1):
    """The window of the one they opened, with places in it: (x, y) as it draws them."""
    q.call(op="open", by=cursor)
    w = wait_for(lambda: (w := q.window_of("qoo.widgets")) and not w["minimized"] and w, "the gallery")
    if w["output"]:
        # On a phone it first maps at desktop size, then fits the screen.
        width = q.s.outputs()[w["output"]]["width"]
        w = wait_for(lambda: (n := q.s.windows()[w["id"]])["width"] <= width and n, "the gallery to fit")
        library_shown(q, w)
    return w


def test_widget_sides():
    """Even inside a Scroll the whole row must fit. Re-render at three quarters, and ask the fake maker to fix it."""
    head = 'export const widget = {name: "Dice", size: [320, 160]};\nexport default function Dice({width}) { return '
    row = '<Row gap={8}><Button w={96}>Yes</Button><Button w={96}>Normal</Button><Button w={96}>No</Button></Row>'
    source = head + '<Scroll>' + row + '</Scroll>; }'
    fixed = source.replace('<Row gap', '<Row wrap={width < 304} gap')
    with Session("widget-sides") as q:
        def check(jsx):
            r = q.call(op="check", source=jsx)["report"]
            assert not r["error"] and not r["warnings"], r
            return r

        r = check(source)
        assert len(r["sides"]) == 1 and "240 × 120" in r["sides"][0] and "right" in r["sides"][0], r
        assert r["sides"][0] in r["layout"] and r["widget"]["size"] == [320, 160], r
        assert not check(fixed)["sides"]
        # All three button backgrounds fit. The middle label does not, even at opening size.
        r = check(head + '<Col><Choice w={184} options={["Yes", "Normal mode", "No"]} /></Col>; }')
        assert len(r["sides"]) == 2 and all("label" in line and "needs" in line for line in r["sides"]), r
        assert "320 × 160" in r["sides"][0] and "240 × 120" in r["sides"][1], r
        r = check(head + '<Col><Button w={82}><Row><Text lines={1}>A very long custom label</Text></Row></Button></Col>; }')
        assert any("label" in line for line in r["sides"]), r
        r = check(head + '<Col><Box w={140} h={40} clip><Button left={-10} w={100}>Yes</Button></Box></Col>; }')
        assert len(r["sides"]) == 2 and all("left" in line for line in r["sides"]), r
        r = check(head + '<Col><Canvas w={400} h={40} draw={() => {}} /></Col>; }')
        assert len(r["sides"]) == 2 and all("Canvas" in line for line in r["sides"]), r
        # A clickable list row can extend its hit area beyond what is painted.
        r = check(head + '<Scroll><Row px={8} mx={-8} onClick={() => {}}><Checkbox /><Text>Ready</Text></Row></Scroll>; }')
        assert not r["sides"], r
        # Cropped decoration, hidden controls, an ellipsized title and vertical overflow are intentional.
        r = check(head + """<Scroll><Box clip h={60}><Canvas w={500} draw={() => {}} /></Box><Button opacity={0} w={500}>Away</Button>
          <Text w={50} lines={1}>This title is meant to be short</Text><Box h={200} /><Button>OK</Button></Scroll>; }""")
        assert not r["sides"], r

        def ask(first, repair):
            put(f"{q.answers}/{first}", source)
            put(f"{q.answers}/{first + 1}", repair)
            id = q.call(op="ask", text="a dice widget")["id"]
            wait_for(lambda: one_of(q, id)["state"] == "trial", lambda: q.run("list"), timeout=12)
            return q.call(op="source", id=id)["source"].strip()

        assert ask(1, fixed) == fixed
        prompt = open(q.answers + "/asked2").read()
        assert "240 × 120" in prompt and "right" in prompt and "Row wrap" in prompt, prompt
        assert ask(3, head + "missing(); }") == source
        assert not os.path.exists(q.answers + "/asked5")


def test_failed_widget_checks():
    """A missing renderer must not pin a check or prevent retrying the same preview."""
    import asyncio
    import tempfile
    from unittest.mock import patch
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub

    async def run(folder):
        h = hub.Hub()
        h.built_in, h.few = folder, asyncio.Semaphore(1)
        source = "export default () => null"
        with open(os.path.join(folder, "clock.jsx"), "w") as f:
            f.write(source)
        try:
            with patch.object(hub.Runner, "start", side_effect=FileNotFoundError) as start:
                for _ in range(2):
                    try:
                        await h.command({"op": "check", "source": source})
                    except FileNotFoundError:
                        pass
                    try:
                        await h.preview("clock")
                    except FileNotFoundError:
                        pass
                assert not h.checks and not h.previews, (len(h.checks), len(h.previews))
                assert start.await_count == 4
        finally:
            h.threads.shutdown()

    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, HOME=folder,
            XDG_RUNTIME_DIR=folder, XDG_CACHE_HOME=folder, QOO_WIDGET_BIN=sys.executable,
            QOO_WIDGETS_DATA=folder, QOO_SOCKET=os.path.join(folder, "none")):
        asyncio.run(run(folder))


def test_gallery_removed():
    """A gallery refresh need only read the last twelve removals its owner may see."""
    import asyncio
    import tempfile
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub, library

    async def run():
        who = {"id": 1, "cursor": 1, "admin": True}
        h = SimpleNamespace(widgets={}, held={}, took={}, took_by={}, is_theirs=lambda id, who: hub.Hub.is_theirs(h, id, who), people=AsyncMock(return_value=[who]),
                            qoo=SimpleNamespace(cmd=AsyncMock(return_value={})),
                            may_have_made=AsyncMock(return_value=True), maker=SimpleNamespace(told=lambda *a: None, looked=0))
        g = hub.Gallery(h, 1, 1, None)
        g.view = "on"
        for _ in range(24):
            library.Kept.new({"trial": {"base": None}}).remove()
        page = library.Kept.new({"page": {"url": "https://example.org"}})
        page.remove()
        await g.put()
        assert [r["id"] for r in g.told["gone"]] == [page.id]
        with patch.object(library, "read_json", wraps=library.read_json) as read, \
                patch.object(os, "listdir", wraps=os.listdir) as scan:
            await g.put()
            assert [r["id"] for r in g.told["gone"]] == [page.id]
            assert read.call_count == 1, read.call_count
            scan.assert_not_called()
        library.Kept.back(page.id)
        await g.put()
        assert not g.told["gone"]
        for n in range(24):
            kept = library.Kept.new({"version": 1, "name": str(n)})
            kept.remove()
            os.utime(os.path.join(library.home(), "gone", kept.id), (n + 1, n + 1))
            if not n:
                first = kept.id
                h.took[first] = 1
        with patch.object(library, "read_json", wraps=library.read_json) as read:
            await g.put()
            assert [r["name"] for r in g.told["gone"]] == [str(i) for i in range(23, 11, -1)]
            read.reset_mock()
            with patch.object(os, "listdir", wraps=os.listdir) as scan:
                await g.put()
                assert read.call_count <= 12, read.call_count
                scan.assert_not_called()
        # A damaged entry must leave room for the next one, and reappear once repaired.
        path = os.path.join(library.home(), "gone", kept.id, "about.json")
        saved = library.read(path)
        library.write(path, "{")
        await g.put()
        assert [r["name"] for r in g.told["gone"]] == [str(i) for i in range(22, 10, -1)]
        library.write(path, saved)
        await g.put()
        assert g.told["gone"][0]["id"] == kept.id
        who["admin"] = False
        await g.put()
        assert [r["id"] for r in g.told["gone"]] == [first]
        library.Kept.back(first)
        await g.put()
        assert not g.told["gone"]
        who["admin"] = True
        await g.put()
        kept = library.Kept.new({"version": 1, "name": "Latest", "kept": "home=person:2"})
        kept.remove()
        await g.put()
        assert g.told["gone"][0]["id"] == kept.id
        assert g.told["gone"][0]["icon"] == "lock"

    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, QOO_WIDGETS_DATA=folder):
        asyncio.run(run())


def test_pasted_ports():
    """A bad address must not stop a pasted page from opening, even on a second start."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import page
    places = ["https://good:65535", "https://bad:65536", "wss://again", "http://bad:99999"]
    assert page.named(" ".join(places)) == places[::2]
    assert page.only(places)[1] == "--proxy-bypass-list=<-loopback>;good:65535;again:443"


def test_feed_errors():
    """One answer for every request, even if what came cannot be read."""
    import asyncio
    from types import SimpleNamespace
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import feed, hub

    async def run():
        async def fetch(data, *args):
            if not data:
                raise RuntimeError("unexpected failure")
            return feed.parse(data)
        replies = []
        r = hub.Runner(SimpleNamespace(fetch=fetch), [])
        r.tell = lambda **m: replies.append(m)
        for data in (b'{}', b'{"items":null}', b'{"items":{}}', b''):
            r.fetching["news"] = True
            await r.keep_fetching("news", data, "feed", 0, False)
            assert not r.fetching and len(replies) == 1
            answer = replies.pop()
            assert answer["op"] == "fetched" and answer["key"] == "news" and answer["error"]
            if data:
                assert answer["error"] == "that feed cannot be read"
        data = b'''{"title":false,"items":[123,{"title":[1],"summary":"Yesterday","date_published":1,
                   "url":{},"external_url":"https://example.org"},null,{"title":"<b>Today</b>"}]}'''
        await r.keep_fetching("news", data, "feed", 0, False)
        assert len(replies) == 1
        feed_data = replies[0]["data"]
        yesterday, today = feed_data["items"]
        assert feed_data["title"] == "" and today["title"] == "Today"
        assert yesterday["title"] == "Yesterday" and yesterday["date"] is None
        assert yesterday["link"] == "https://example.org"
    asyncio.run(run())


def test_store_size():
    """Only the entry that changed needs measuring."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub

    async def run():
        big = "x" * 100000
        kept = SimpleNamespace(id="test", data={"old": big}, about={})
        w = hub.Widget(None, kept)
        for key, value in (("new", "hi"), ("new", ["🌙", 1]), ("old", None), ("new", None), ("absent", None), ('a"b', {"é": True})):
            with patch("json.dumps", wraps=json.dumps) as dumps:
                w.stored(key, value, 0)
                assert all(big not in str(call.args[0]) for call in dumps.call_args_list)
            assert w.store_size == len(json.dumps(kept.data))
        w.saving.cancel()
    asyncio.run(run())


def test_gallery_pictures():
    """The limit is on outstanding requests, including local thumbnails."""
    import asyncio
    from types import SimpleNamespace
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub

    async def run():
        pending = []
        gallery = hub.Gallery(SimpleNamespace(soon=pending.append), 1, 1, None)
        for i in range(301):
            await gallery.said(1, {"op": "image", "url": f"now:{i}"})
        assert len(pending) == 300
        await asyncio.gather(*pending)
        assert gallery.pictures == 0
        pending.clear()
        await gallery.said(1, {"op": "image", "url": "now:another"})
        assert len(pending) == 1
        await pending[0]
        # Preview of a pasted widget, requested when its Image node is present.
        gallery.brought = {"url": "brought:one", "picture": b"picture"}
        sent = []
        gallery.send = lambda line, data: sent.append((line, data))
        await gallery.image("brought:one")
        await gallery.image("brought:other")
        assert sent == [("I 7 brought:one", b"picture"), ("I 0 brought:other", b"")]
    asyncio.run(run())


def test_image_lifetime():
    """Two copies share a request. A late reply cannot bring back an unused image,
    and a static widget waits longer after each failure."""
    with Session("image_lifetime") as q:
        path = os.path.join(q.dir, "pictures.jsx")
        with open(path, "w") as f:
            f.write("""
export const widget = {name: "Pictures", size: [200, 100]};
export default function Pictures({settings}) {
  const url = settings.url || "one";
  return <Row><Image src={url} size={80} /><Image src={settings.extra || url} size={80} /></Row>;
}
""")
        binary = q.env.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
        if os.path.isdir(f"{FROM}/js"):
            q.env["QOO_WIDGETS_JS"] = f"{FROM}/js"
        q.env["QOO_TEST_IMAGE_SECOND_MS"] = "1"
        q.shot("image-lifetime")
        with open(f"{OUT}/image-lifetime.png", "rb") as f:
            picture = f.read()
        ours, theirs = socket.socketpair()
        with ours, theirs, ours.makefile() as replies:
            child = subprocess.Popen([binary, "--hub", str(theirs.fileno()), path], pass_fds=[theirs.fileno()], env=q.env)
            theirs.close()

            def request():
                for line in replies:
                    if line.startswith("w 0 "):
                        m = json.loads(line[4:])
                        if m["op"] == "image":
                            return m
                raise AssertionError("the widget stopped")
            try:
                ours.settimeout(5)
                assert request()["url"] == "one"
                ours.sendall(b'{"op":"settings","value":{"url":"two"}}\n')
                assert request()["url"] == "two"
                ours.sendall(b'I 0 one\n{"op":"settings","value":{"url":"one"}}\n')
                assert request()["url"] == "one"
                def fail(wait):
                    then = time.monotonic()
                    ours.sendall(b"I 0 one\n")
                    retry = request()
                    elapsed = (time.monotonic() - then) * 1000
                    assert retry["url"] == "one" and retry["fresh"], retry
                    assert wait - 1 <= elapsed < wait + 1000, (wait, elapsed)

                for wait in (10, 60, 600, 3600, 3600):
                    fail(wait)
                ours.sendall(f"I {len(picture)} one\n".encode() + picture)
                ours.sendall(b'{"op":"settings","value":{"extra":"data:image/png;base64,AA=="}}\n')
                assert request()["url"] == "data:image/png;base64,AA=="
                ours.sendall(b"I 1 data:image/png;base64,AA==\nx")
                time.sleep(.2)
                # Neither a working picture nor broken inline data should be requested again.
                ours.sendall(b'{"op":"settings","value":{"extra":"next"}}\n')
                assert request()["url"] == "next"
                fail(10)  # failure after a success starts over
            finally:
                child.terminate()
                child.wait(3)


def test_animation_rests():
    """Frame callbacks wait for the screen. Ordinary timers keep working."""
    with Session("animation-rests", env={"QOO_TEST_SLEEP_MS": "600"}) as q:
        w = q.kept(q.source("""
export const widget = {name: "Frames", size: [300, 210]};
export default function Frames() {
  useInterval(() => console.log("timer"), 80);
  useEffect(() => {
    function step() {
      console.log("frame");
      requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
    cancelAnimationFrame(requestAnimationFrame(() => console.log("cancelled")));
  }, []);
  return <Text>Unchanged picture</Text>;
}
"""))
        q.cmd("place", w["id"], 200, 180)

        def counts():
            with open(q.log) as f:
                log = f.read()
            assert "widget: cancelled" not in log
            return log.count("widget: frame"), log.count("widget: timer")

        def running():
            before, _ = counts()
            wait_for(lambda: counts()[0] >= before + 4, "frames again")

        def resting():
            time.sleep(.25)
            frames, timers = counts()
            wait_for(lambda: counts()[1] >= timers + 4, "ordinary timers")
            assert counts()[0] == frames, (frames, counts())

        running()
        cover = q.s.spawn_window(1, "foot -w 660x500 -e cat")["id"]
        q.cmd("place", cover, 100, 100)
        resting()
        q.cmd("minimize", cover)
        running()
        q.cmd("desktop", 1, 2)
        resting()
        q.cmd("desktop", 1, 1)
        running()
        q.cmd("set", "sleep_after", 5)
        wait_for(lambda: q.s.outputs()["HEADLESS-1"].get("sleeping"), "monitor asleep")
        resting()
        q.cmd("set", "sleep_after", 0)
        running()


def test_clock_rests():
    """A hidden useNow clock wakes every five seconds and no more, then reads the current time."""
    with Session("clock-rests") as q:
        w = q.kept(q.source("""
export const widget = {name: "Ticks", size: [300, 210]};
export default function Ticks() {
  const t = +useNow("second");
  console.log("tick", t);
  return <Text>{t}</Text>;
}
"""))

        def ticks():
            with open(q.log) as f:
                return [int(t) for t in re.findall(r"widget: tick (\d+)", f.read())]

        def sleeps():
            with open(f"/proc/{w['pid']}/status") as f:
                return int(re.search(r"\nvoluntary_ctxt_switches:\s*(\d+)", f.read())[1])

        before = len(ticks())
        wait_for(lambda: len(ticks()) > before, "the clock to tick")
        q.cmd("desktop", 1, 2)
        time.sleep(2.4)  # one outstanding frame and the next tick
        hidden, start = len(ticks()), sleeps()
        time.sleep(2.3)
        assert len(ticks()) <= hidden + 1
        assert sleeps() - start <= 4, "the hidden clock kept waking every second"
        hidden = len(ticks())
        back = int(time.time() * 1000)
        q.cmd("desktop", 1, 1)
        wait_for(lambda: len(ticks()) >= hidden + 2, "the clock to resume and tick again")
        first, second = ticks()[hidden:hidden + 2]
        assert back <= first < second, (back, first, second)


def test_an_alarm_out_of_sight():
    """What is due in a widget happens as well when nobody sees it. What a canvas shows is drawn once somebody does."""
    with Session("alarm") as q:
        said = lambda: [n["summary"] for n in q.cmd("notifications")["notifications"]]
        focus = library_source("focus").replace('useStore("end", null)', 'useStore("end", SOON)')
        assert "SOON" in focus
        q.kept(q.source("const SOON = Date.now() + 4000;\n" + focus))
        q.kept(q.source("""
export const widget = {name: "Eggs", size: [200, 120]};
export default function Eggs() {
  const [left, setLeft] = useState(3);
  useInterval(() => setLeft((n) => n - 1), left > 0 ? 1000 : null);
  useEffect(() => { if (!left) notify("The eggs are ready"); }, [left]);
  const draw = useCallback((c) => { console.log("drawn", left); c.fillRect(0, 0, 10 * left, 10); }, [left]);
  return <Col><Text>{left}</Text><Canvas h={20} draw={draw} /></Col>;
}
"""))
        q.cmd("desktop", 1, 2)
        wait_for(lambda: any("The eggs are ready" in n for n in said()), lambda: said(), 20)
        wait_for(lambda: any("Time for a rest" in n for n in said()), lambda: said(), 20)
        assert len(said()) == 2, said()
        drawn = lambda: re.findall(r"widget: drawn (\d)", open(q.log).read())
        assert "0" not in drawn(), drawn()
        q.cmd("desktop", 1, 1)
        wait_for(lambda: drawn()[-1] == "0", drawn)


def test_gallery_rests():
    """Count actual list and picture requests across minimize, restore and close."""
    with Session("gallery_rests") as q:
        q.stop()
        # Trace the real hub in its own process, without adding test messages to it.
        trace = """
import asyncio
from hub import hub
def count(cls, method):
    original = getattr(cls, method)
    async def called(self, *args, **kwargs):
        print(method, flush=True)
        return await original(self, *args, **kwargs)
    setattr(cls, method, called)
count(hub.Gallery, "look")
count(hub.Widget, "picture")
asyncio.run(hub.Hub().serve())
"""
        calls = os.path.join(q.dir, "calls")
        with open(calls, "w") as out, open(q.log, "a") as log:
            q.hub = subprocess.Popen([sys.executable, "-B", "-c", trace], env=q.env,
                                     cwd=os.path.dirname(os.path.realpath(f"{FROM}/qoo-widgets")),
                                     stdout=out, stderr=log)
        wait_for(lambda: q.run("list").get("ok"), "the traced hub")
        def counts():
            with open(calls) as f:
                lines = f.read().splitlines()
            return lines.count("look"), lines.count("picture")

        q.window(q.call(op="add", id="note", by=1)["id"])
        gallery = gallery_of(q)
        q.cmd("click", 1, gallery["x"] + ON[0], gallery["y"] + ON[1])
        wait_for(lambda: counts()[1], "a thumbnail")
        q.cmd("minimize", gallery["id"])
        wait_for(lambda: q.s.windows()[gallery["id"]]["minimized"], "minimized")
        time.sleep(.4)
        before = counts()
        time.sleep(5)
        assert counts() == before, (before, counts())
        q.cmd("focus", 1, gallery["id"])
        wait_for(lambda: counts()[1] > before[1], "new thumbnails after restore", timeout=7)
        assert counts()[0] > before[0]
        q.cmd("close", gallery["id"])
        wait_for(lambda: gallery["id"] not in q.s.windows(), "closed")
        before = counts()
        time.sleep(2)
        assert counts() == before, (before, counts())


def test_gallery_phone():
    """The last category and the choices in Settings fit even with a personal library."""
    with Session("gallery_phone", env={"QOO_HEADLESS_SIZE": "390x844"}) as q:
        first = q.source(HEARS)
        q.kept(first)
        q.call(op="do", id=first, what="save")  # one more category, Yours
        w = gallery_of(q)
        assert w["width"] <= 390, w

        def press(x, y):
            q.cmd("click", 1, w["x"] + x, w["y"] + y)

        press(330, 58)  # Settings
        gallery_shows(q, w, "the selected model", lambda image: image.getpixel((46, 308))[2] > 60)
        q.shot("gallery-phone-settings")
        press(228, 382)  # second model
        wait_for(lambda: q.run("settings")["settings"]["model"] == "claude-opus-5-6", "Opus")
        press(40, 58)  # Add
        library_shown(q, w)
        press(49, 326)  # Numbers, in a second row
        gallery_shows(q, w, "Numbers selected", lambda image: image.getpixel((22, 326))[2] > 75)
        q.shot("gallery-phone-numbers")
        press(230, 434)
        added = wait_for(lambda: next((w for w in q.run("list")["widgets"] if w["id"] != first), None), "a new widget")
        assert added["name"] == "This computer", added


def test_too_much_stays_scrolled():
    """What does not fit can be scrolled to, and it stays where it is when something in it changes."""
    long = HEARS.replace("300, 260", "220, 120").replace("""    <Box h={40} bg="fill" r={8} onClick={(e) => note(["click", e.by.name, Math.round(e.x), e.by.agent])}><Text>Press</Text></Box>
""", """    {Array.from({length: 14}, (_, i) => <Box key={i} minH={40} bg="fill" r={8} onClick={() => note(["row", i])}><Text>{"Row " + i}</Text></Box>)}
""")
    with Session("too_much") as q:
        id = q.source(long)
        w = q.kept(id)
        rows = lambda: [h[1] for h in q.heard(id, "row")]
        q.cmd("click", 1, *q.at(w, 100, 90))
        wait_for(lambda: rows() == [1], rows)
        q.cmd("scroll", 1, 20)
        time.sleep(0.5)
        q.cmd("click", 1, *q.at(w, 100, 90))
        wait_for(lambda: len(rows()) == 2, rows)
        down = rows()[1]
        assert down > 3, rows()
        time.sleep(0.3)
        q.shot("too-much")
        q.cmd("click", 1, *q.at(w, 100, 90))
        wait_for(lambda: len(rows()) == 3, rows)
        assert rows()[2] == down, rows()


def test_gallery_sideways():
    """On a phone's side the widgets have most of the page, and all of it moves: what one looks for does not stay in the way."""
    with Session("gallery_sideways", env={"QOO_HEADLESS_SIZE": "844x390"}) as q:
        q.call(op="open", by=1)
        w = wait_for(lambda: (w := q.window_of("qoo.widgets")) and w["height"] <= 360 and w, lambda: q.window_of("qoo.widgets"))
        card = lambda y: lambda image: image.getpixel((32, y))[2] > 75
        gallery_shows(q, w, "the first row of them", lambda image: card(215)(image) and card(310)(image))
        q.shot("gallery-sideways")
        q.cmd("move", 1, w["x"] + 400, w["y"] + 250)
        for _ in range(4):
            q.cmd("scroll", 1, 1)
        gallery_shows(q, w, "them right below the pages", lambda image: card(95)(image))
        q.shot("gallery-sideways-down")


def test_gallery_window():
    """It is a window like any other: moved by its title bar and closed there, by whoever has it."""
    with Session("gallery_window") as q:
        there = lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None)
        for who in (1, q.s.new_cursor("Kim")):
            w = gallery_of(q, who)
            q.cmd("move", who, w["x"] + 300, w["y"] + 16)
            q.cmd("button", who, "left", "down")
            q.cmd("move", who, w["x"] + 260, w["y"] + 56)
            q.cmd("move", who, w["x"] + 180, w["y"] + 86)
            q.cmd("button", who, "left", "up")
            wait_for(lambda: (there()["x"], there()["y"]) == (w["x"] - 120, w["y"] + 70), lambda: (there(), w))
            w = there()
            q.shot(f"gallery_window{who}")
            q.cmd("move", who, w["x"] + w["width"] - 18, w["y"] + 16)
            q.cmd("button", who, "left", "click")
            wait_for(lambda: not there(), "it to be closed")
        # Put away, or left on another desktop, it is there again when it is asked for.
        w = gallery_of(q)
        q.cmd("minimize", w["id"])
        wait_for(lambda: there()["minimized"], there)
        gallery_of(q)
        wait_for(lambda: not there()["minimized"], there)
        q.cmd("send", w["id"], "desktop", 2)
        q.run("open", 1, "HEADLESS-1", 1)
        wait_for(lambda: there()["desktop"] == 1 and q.s.cursors()[1]["focus"] == w["id"], lambda: (there(), q.s.cursors()[1]))
        assert there()["id"] == w["id"], there()
        # A widget has none of that.
        id = q.call(op="add", id="clock", by=1)["id"]
        n = q.window(id)
        assert n["widget"] and n["on_top"] is False, n


def said_in_gallery(after, before, what, **given):
    """What that is, with the functions of the page of the widgets between those two lines. `given`: what else it goes by."""
    with open(f"{HERE}/../js/gallery.jsx") as f:
        code = f.read().split(after)[1].split(before)[0]
    given = "".join(f"const {k} = {json.dumps(v)};\n" for k, v in given.items())
    with tempfile.NamedTemporaryFile("w", suffix=".jsx") as f:
        f.write('export const widget = {name: "Said", size: [100, 100]};\nexport default function S() { return <Text>s</Text>; }\n//' + code + "\n" + given + f"console.log('said ' + JSON.stringify({what}));")
        f.flush()
        own = os.environ.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
        r = subprocess.run([own, "--check", f.name], capture_output=True, text=True, env={"QOO_WIDGETS_JS": f"{HERE}/../js", **os.environ, "QOO_WIDGET_LOG": "1"})
    said = re.search("said (.*)", r.stderr)
    assert r.returncode == 0 and said, (r.stdout[-600:], r.stderr[-600:])
    return json.loads(said[1])


def test_search():
    """What is typed in the page of the widgets finds by all of its words, however short; a whole sentence finds what is nearest to it."""
    with open(f"{HERE}/../js/gallery.jsx") as f:
        code = f.read().split("// ---- finding one by what somebody types")[1].split("\n// ----\n")[0]
    names = ["Clock", "To-do", "Weather", "Currencies", "World clocks", "\u6771\u4eac", "Sitzung am Donnerstag mit allen A", "Sitzung am Donnerstag mit allen B", "\u00dcbersicht", "Caf\u00e9 \u00e0 midi", "Budget"]
    about = {"Clock": "The time, on a face you choose.", "Weather": "The sky now, the hours to come and the week, for any place.", "Currencies": "What one is worth in the others, with the exchange rate of today.", "World clocks": "What time it is where the others are."}
    def found(text, sentence=True, names=names):
        return said_in_gallery("// ---- finding one by what somebody types", "\n// ----\n", "search(all, text, { more: (w) => [w.about, w.by], sentence }).map((w) => w.name)", text=text, sentence=sentence,
                               all=[{"name": n, "about": about.get(n), "by": "Kim" if n == "Budget" else None} for n in names])
    for text, want in ((" ", names), ("\u6771\u4eac", names[5:6]), ("\u6771", names[5:6]), ("sitzung b", names[7:8]), ("Sitzung", names[6:8]), ("c", ["Clock", "Currencies", "World clocks", "Caf\u00e9 \u00e0 midi", "Weather"]),
                       ("ubersicht", names[8:9]), ("\u00fcber", names[8:9]), ("cafe midi", names[9:10]), ("clock", ["Clock", "World clocks"]), ("time", ["Clock", "World clocks"]), ("kim", ["Budget"]), ("to-do", ["To-do"]),
                       ("the exchange rate cad to eur", ["Currencies"]), ("World clocks for my team", ["World clocks"]), ("a whiteboard", [])):
        assert found(text) == want, (text, found(text), want)
    assert found("world clocks for my team", sentence=False) == [], "where no new one can be asked for it is only a search"
    # The one that is called that first, then those that have it in their name as it is, then those with all of the words, and then the rest.
    many = ["Time for clocks", "World clock", "Weather", "Clock", "My budget clock", "Budget"]
    for text, want in (("clock", ["Clock", "Time for clocks", "World clock", "My budget clock"]), ("CLOCK ", ["Clock", "Time for clocks", "World clock", "My budget clock"]), ("budget", ["Budget", "My budget clock"]),
                       ("clock budget", ["My budget clock"]), ("budget clock", ["My budget clock"]), ("clock my", ["My budget clock"]), ("kim", ["Budget"]), ("time", ["Time for clocks", "Clock"])):
        assert found(text, names=many) == want, (text, found(text, names=many), want)
    assert found("my clock", names=["A clock of my own", "Say my clock"]) == ["Say my clock", "A clock of my own"]
    assert found("todo") == ["To-do"] and found("to do") == ["To-do"], "nobody minds how that is written"


def test_pictures_soon():
    """The pictures in the list are there soon: none waits for an answer to what it has not asked. One that does something later is waited for."""
    import asyncio
    import tempfile
    from unittest.mock import patch
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub

    async def run(folder):
        h = hub.Hub()
        h.built_in, h.few = folder, asyncio.Semaphore(1) # (one after the other)
        for n in range(8):
            with open(os.path.join(folder, f"w{n}.jsx"), "w") as f:
                f.write(f"export default () => <Text>{n}</Text>")
        try:
            start = time.time()
            for n in range(8):
                assert (await h.preview(f"w{n}"))[:4] == b"\x89PNG", n
            took = time.time() - start
            assert took < 3, f"eight pictures took {took:.1f} s"
            # As large as they are shown, at two points for each: all of them are in the memory of the gallery.
            for name, size, most in (("tall", [480, 600], [288, 360]), ("wide", [800, 300], [600, 225]), ("little", [200, 100], [400, 200]), ("none", [0, 0], None)):
                with open(os.path.join(folder, name + ".jsx"), "w") as f:
                    f.write(f"export const widget = {{name: 'It', size: [{size[0]}, {size[1]}]}}; export default () => <Text>It</Text>")
                picture = await h.preview(name)
                is_ = [int.from_bytes(picture[at:at + 4], "big") for at in (16, 20)]
                assert most is None or is_ == most, (name, is_)
            late = "export default () => { useEffect(() => { const id = setTimeout(() => { throw new Error('later'); }, 250); return () => clearTimeout(id); }, []); return null; }"
            said = await h.command({"op": "check", "source": late})
            assert "later" in json.dumps(said), said
        finally:
            h.threads.shutdown()

    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, HOME=folder,
            XDG_RUNTIME_DIR=folder, XDG_CACHE_HOME=folder,
            QOO_WIDGETS_DATA=folder, QOO_SOCKET=os.path.join(folder, "none")):
        asyncio.run(run(folder))


def test_found():
    """Those on the desktops: in a list, gone to, brought, taken away and put back; and in Apps."""
    with Session("found") as q:
        place = lambda d, x=60, y=80: {"output": "HEADLESS-1", "desktop": d, "x": x, "y": y}
        clock = q.call(op="add", id="clock", by=1, place=place(1))["id"]
        todo = q.call(op="add", id="todo", by=1, place=place(3))["id"]
        clock_w, todo_w = q.window(clock), q.window(todo)
        found = lambda who=1: {w["window"]: w for w in q.cmd("widgets", who)["widgets"]}
        assert {w["title"]: (w["where"], w["here"], w["all"]) for w in found().values()} == \
            {"Clock": ("Desktop 1", True, True), "To-do": ("Desktop 3", False, True)}, found()
        kim = q.s.new_cursor("Kim")
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == kim)
        q.cmd("person", person, "admin", "off")

        # From the list: it is above the windows when it is gone to, until they turn to something else.
        top = lambda w: next(n for n in q.cmd("windows")["windows"] if n["id"] == w["id"])["on_top"]
        q.cmd("desktop", 1, 1)
        gallery = gallery_of(q)
        press = lambda x, y, who=1: (q.cmd("move", who, gallery["x"] + x, gallery["y"] + y), q.cmd("button", who, "left", "click"))
        press(*ON)
        time.sleep(1.2)
        q.shot("found")
        q.cmd("type", 1, text="desktop 3")
        time.sleep(0.3)
        q.shot("found-one")
        q.cmd("key", 1, "Return")
        wait_for(lambda: found()[todo_w["id"]]["here"], "their going there")
        wait_for(lambda: top(todo_w), "it to be above")
        wait_for(lambda: not any(w["app_id"] == "qoo.widgets" for w in q.cmd("windows")["windows"]), "the gallery to go")
        assert "top=1" not in q.about(todo)["kept"], q.about(todo)
        time.sleep(4.6)
        assert top(todo_w), "gone while they were at it"
        q.cmd("move", 1, 1200, 700)
        q.cmd("button", 1, "left", "click") # (on the desktop)
        wait_for(lambda: not top(todo_w), "it to be where it was", timeout=1)

        # Brought: it is on the desktop they are on, near where they point.
        r = q.cmd("widgets", 1, "bring", clock_w["id"])
        assert r["ok"] and found()[clock_w["id"]]["here"] and found()[clock_w["id"]]["where"] == "Desktop 3", (r, found())
        n = q.window(clock)
        wait_for(lambda: not top(clock_w), "that one to be where it was")
        assert abs(n["x"] + n["width"] / 2 - 1200) < 60 and abs(n["y"] + n["height"] / 2 - 700) < 90, n

        # What somebody may not see is not there for them, and what is not theirs to move stays.
        q.cmd("person", person, "window", todo_w["id"], "nothing")
        assert todo_w["id"] not in found(kim) and not q.s.q.cmd("widgets", kim, "visit", todo_w["id"])["ok"], found(kim)
        q.cmd("person", person, "window", todo_w["id"], "see")
        assert found(kim)[todo_w["id"]]["all"] is False and not q.s.q.cmd("widgets", kim, "bring", todo_w["id"])["ok"], found(kim)

        # Taken away from the list, and put back from there.
        q.call(op="do", id=clock, what="remove", by=1)
        wait_for(lambda: len(found()) == 1, found)
        assert [w["name"] for w in q.run("list")["widgets"]] == ["To-do"]
        q.call(op="back", id=clock, by=1)
        wait_for(lambda: len(found()) == 2, found)


def test_found_is_for_one():
    """The list goes by what whoever opened it may see: nobody else has it on their screen."""
    with Session("found_for_one", env={"QOO_WIDGETS_AWAY": "2"}) as q:
        place = lambda d, x=60, y=80: {"output": "HEADLESS-1", "desktop": d, "x": x, "y": y}
        clock = q.window(q.call(op="add", id="clock", by=1, place=place(1))["id"])
        note = q.window(q.call(op="add", id="note", by=1, place=place(2))["id"])
        alex, robin = qoo_tests.Own(q.s, "Alex"), qoo_tests.Own(q.s, "Robin")
        q.cmd("person", robin.who, "desktop", "HEADLESS-1", 2, "nothing")
        galleries = lambda: {w["opened_by"]: w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"}
        sees = lambda who: [w.get("title") for w in who.see()["windows"]]
        found = lambda who: {w["window"] for w in q.cmd("widgets", who.cursor)["widgets"]}
        assert found(alex) == {clock["id"], note["id"]} and found(robin) == {clock["id"]}, (found(alex), found(robin))
        for who in (alex, robin):
            who.cmd("desktop", 1)
            q.call(op="open", by=who.cursor)
            wait_for(lambda: who.who in galleries(), galleries)
        time.sleep(0.6)
        for who in (alex, robin):
            assert sees(who).count("Widgets") == 1 and any(t and "Clock" in t for t in sees(who)), sees(who)
        titles = {w["title"] for w in galleries().values()}
        assert titles == {"Widgets"}, titles
        # Even a gallery waiting for a frame must notice its owner leaving.
        robin.cmd("click", *robin.spot("Widgets", *ON))
        q.cmd("minimize", galleries()[robin.who]["id"])
        q.cmd("audience", robin.id, "end")
        wait_for(lambda: list(galleries()) == [alex.who], galleries, timeout=8) # (nobody else could close it)

        # What somebody took away is theirs to put back, and not the next one's who has their number.
        for who in (alex,):
            q.cmd("person", who.who, "level", "all")
        q.call(op="do", id=q.run("list")["widgets"][0]["id"], what="remove", by=alex.cursor)
        number = alex.cursor
        q.cmd("audience", alex.id, "end")
        wait_for(lambda: not galleries(), galleries, timeout=8)
        kim = qoo_tests.Own(q.s, "Kim")
        assert kim.cursor == number, (kim.cursor, number)
        q.call(op="open", by=kim.cursor)
        g = wait_for(lambda: galleries().get(kim.who), galleries)
        time.sleep(0.6)
        kim.cmd("move", *kim.spot("Widgets", *ON))
        kim.cmd("button", "left", "click")
        time.sleep(1)
        q.cmd("shot", "audience", kim.id, f"{OUT}/found-kim.png")
        # (Under what is on Desktop 2 it would say what was taken away.)
        below = kim.picture().crop((290, 445, 890, 635))
        assert len(set(below.getdata())) < 6, "what somebody else took away is there"
        assert len(q.run("list")["widgets"]) == 1 and g["desktop"] == 1, g


def test_pin_on_an_own_screen():
    """Click, type, carry, open its menu and visit a pin without changing desktops."""
    with Session("own_pin") as q:
        id = q.source(HEARS)
        w = q.kept(id)["id"]
        q.cmd("pin", w, "desktops", "on")
        alex = qoo_tests.Own(q.s, "Alex", "1600x900")
        alex.cmd("desktop", 2)
        alex.cmd("click", *alex.spot("Hears", 150, 36))
        assert wait_for(lambda: q.heard(id, "click"), "the press")[0][1] == "Alex"
        assert alex.desktop() == 2
        alex.cmd("click", *alex.spot("Hears", 100, 165))
        q.cmd("type", alex.cursor, text="hello")
        wait_for(lambda: q.data(id).get("text") == "hello", lambda: q.data(id))
        assert alex.desktop() == 2 and q.s.cursors()[alex.cursor]["focus"] == w
        x, y = alex.spot("Hears", 150, 235)
        alex.cmd("drag", x, y, x + 60, y - 30)
        assert alex.desktop() == 2 and alex.spot("Hears", 150, 235) == (x + 60, y - 30)
        qoo_tests.right_click(q.s, alex.cursor, x + 60, y - 30)
        assert qoo_tests.sheet_row(q.s, "do-settings", alex.cursor) and alex.desktop() == 2
        alex.cmd("key", "Escape")
        alex.cmd("widgets", "visit", w)
        assert q.window(id)["on_top"] and alex.desktop() == 2
        assert qoo_tests.desktops_of(q.s, "current") == 1


def test_on_every_desktop():
    """One that is on every desktop is where everybody is; brought, it is where they point on the glass."""
    with Session("on_every_desktop") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = q.window(q.call(op="add", id="clock", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 60, "y": 80})["id"])
        q.cmd("pin", w["id"], "desktops", "on")
        alex = qoo_tests.Own(q.s, "Alex")
        alex.cmd("desktop", 3)
        wait_for(lambda: any("Clock" in (t.get("title") or "") for t in alex.see()["windows"]), alex.see)
        assert q.cmd("widgets", alex.cursor)["widgets"][0]["here"] is True, q.cmd("widgets", alex.cursor)
        q.cmd("view", 1, "pan", -3000, 2000)
        time.sleep(0.6)
        q.cmd("move", 1, 1100, 600)
        q.cmd("widgets", 1, "bring", w["id"])
        n = q.window(next(i["id"] for i in q.run("list")["widgets"]))
        assert abs(n["x"] + n["width"] / 2 - 1100) < 60 and abs(n["y"] + n["height"] / 2 - 600) < 90, n
        # And by somebody with a screen of their own, who looks at a far corner of that desktop.
        alex.cmd("desktop", 1)
        alex.cmd("view", "pan", 4000, -2500)
        time.sleep(0.6)
        alex.cmd("move", 700, 420)
        alex.cmd("widgets", "bring", w["id"])
        time.sleep(0.6)
        its = next(t for t in alex.see()["windows"] if "Clock" in (t.get("title") or ""))
        assert abs(its["x"] + its["width"] / 2 - 700) < 90 and abs(its["y"] + its["height"] / 2 - 420) < 120, its


def test_on_the_glass():
    """One that is on every desktop, before an infinite one: the screen is its place, however near or far that desktop is."""
    with Session("on_the_glass") as q:
        own = q.env.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
        said = os.path.join(q.dir, "said")
        with open(f"{q.dir}/aloud", "w") as f: # (what qoo tells each of them)
            f.write(f'#!/bin/sh\nexec env WAYLAND_DEBUG=client "{own}" "$@" 2>"{said}-$QOO_WIDGET_ID"\n')
        os.chmod(f"{q.dir}/aloud", 0o755)
        q.stop()
        q.env["QOO_WIDGET_BIN"] = f"{q.dir}/aloud"
        q.serve()
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        id = q.source(HEARS)
        w = q.kept(id)
        lying = q.call(op="add", id="note", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 100, "y": 120})["id"]
        q.window(lying)
        q.cmd("pin", w["id"], "desktops", "on")
        wait_for(lambda: "every=1" in q.about(id)["kept"], "it to be on every desktop")

        # It is drawn as fine as the screen is, and not as fine as what lies on the desktop.
        fine = lambda id: [int(n) for n in re.findall(r"qoo_widget_v1[#@]\d+\.scale\((\d+)\)", open(f"{said}-{id}").read())]
        q.cmd("view", 1, "zoom", 2)
        wait_for(lambda: fine(lying)[-1:] == [240], lambda: (fine(lying), fine(id)))
        time.sleep(0.6)
        assert max(fine(id)) == 120, fine(id)

        # Brought to a corner, it is all there.
        for zoom in (2, 1):
            q.cmd("view", 1, "zoom", zoom)
            q.cmd("move", 1, 1590, 890)
            q.cmd("widgets", 1, "bring", w["id"])
            time.sleep(0.3)
            n = q.window(id)
            assert n["x"] + n["width"] <= 1600 and n["y"] + n["height"] <= 900, (zoom, n)

        # It needs more room at the edge: it moves in for that long.
        q.cmd("place", w["id"], 300, 900 - w["height"] - 6)
        was = q.window(id)
        q.call(op="do", id=id, what="share")
        now = wait_for(lambda: (n := q.window(id))["height"] > was["height"] and n["y"] < was["y"] and n, lambda: f"it to move up: {q.window(id)}, {was}")
        assert now["y"] + now["height"] <= 900, now
        q.call(op="do", id=id, what="done")
        wait_for(lambda: (q.window(id)["x"], q.window(id)["y"]) == (was["x"], was["y"]), lambda: (q.window(id), was))


def test_what_was_changed_stays():
    """A copy of one that was changed is still that after a restart; one taken away while it was tried is still to be decided on."""
    with Session("changed_stays") as q:
        with open(q.answers + "/1", "w") as f:
            f.write(HEARS)
        first = q.call(op="add", id="clock", by=1)["id"]
        q.window(first)
        q.call(op="do", id=first, what="ask", by=1, args={"text": "make it hear"})
        wait_for(lambda: chrome(q, first) == "trial", lambda: q.run("list"), timeout=12)
        # An earlier one is looked at, and it is back to the new one: that is what is kept.
        q.call(op="do", id=first, what="version", args={"version": 1})
        entry = lambda: next(h for h in q.run("history")["history"] if h.get("text") == "make it hear")
        assert entry()["end"] == "undone", entry()
        q.call(op="do", id=first, what="version", args={"version": 2})
        q.run("keep", first)
        q.call(op="do", id=first, what="duplicate", by=1)
        two = wait_for(lambda: next((w["id"] for w in q.run("list")["widgets"] if w["id"] != first), None), "the copy")
        path = os.path.join(q.dir, "mine.jsx")
        with open(path, "w") as f:
            f.write(HEARS)
        third = q.call(op="add", id="note", by=1)["id"]
        assert q.run("try", path, third)["ok"]
        q.run("keep", third)
        ours = q.call(op="add", id="note", by=1)["id"]

        # On trial, taken away and put back: it asks again whether it is to stay.
        fourth = q.source(HEARS)
        q.call(op="do", id=fourth, what="remove", by=1)
        wait_for(lambda: all(w["id"] != fourth for w in q.run("list")["widgets"]), "it to go")
        q.call(op="back", id=fourth, by=1)
        wait_for(lambda: chrome(q, fourth) == "trial", lambda: q.run("list"))

        with open(f"{q.dir}/data/on/{ours}/versions/1.jsx", "a") as f: # (as an older one of ours was)
            f.write("// as it was\n")
        q.stop()
        q.serve()
        for widget in (first, two, third, ours, fourth):
            q.window(widget)
        source = lambda id: q.call(op="source", id=id)["source"].strip()
        for id in (first, two, third):
            assert source(id) == HEARS.strip(), (id, source(id)[:200])
        assert "as it was" not in source(ours), "ours is not as it is made now"


def test_taken_away_twice():
    """Two who take one away at the same moment take it away once, and it can still come back."""
    import threading
    with Session("taken_twice") as q:
        id = q.call(op="add", id="note", by=1)["id"]
        q.window(id)
        all_ = [threading.Thread(target=lambda: q.call(op="do", id=id, what="remove", by=1)) for _ in range(6)]
        for t in all_:
            t.start()
        for t in all_:
            t.join()
        wait_for(lambda: os.path.isdir(f"{q.dir}/data/gone/{id}") and not os.path.isdir(f"{q.dir}/data/on/{id}"), lambda: os.listdir(f"{q.dir}/data"))
        time.sleep(0.5)
        assert q.call(op="back", id=id, by=1)["ok"] and q.window(id), q.run("list")
        assert [h["what"] for h in q.run("history")["history"]] == ["back", "removed", "added"], q.run("history")


def test_maker_interruptions():
    """A partial stream cannot become a widget. What went wrong is said in plain words, and what
    has to be set up first is told apart from what may come right the next time."""
    import asyncio
    import tempfile
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import maker

    async def run(work):
        os.environ.update(QOO_WIDGETS_DATA=work, QOO_WIDGETS_MAKER=f"{HERE}/fake-maker", QOO_FAKE_ANSWERS=work)
        m = maker.Maker("")
        for i, (failure, hint) in enumerate([("interrupted", "interrupted"), ("signed-out", "sign in"), ("refused", "/login"),
                                              ("offline", "connection"), ("no line", "connection"), ("limit", "resets 3pm (europe/oslo)."), ("busy", "very busy"),
                                              ("silent", "before it said anything"), ("slow", "too long")], 1):
            with open(f"{work}/{i}", "w") as f:
                f.write(HEARS)
            os.environ.update(QOO_FAKE_FAILURE=failure, QOO_FAKE_PACE="5" if failure == "slow" else "0.01")
            try:
                await m.ask("A test", timeout=0.5 if failure == "slow" else 5)
            except maker.Failed as e:
                assert hint in str(e).lower() and "{" not in str(e), (failure, str(e))
                assert isinstance(e, maker.Unset) == (failure in ("signed-out", "refused")), (failure, repr(e))
            else:
                raise AssertionError(failure)
        m.program = f"{work}/missing"
        await m.warm()
        assert not m.ready
        said = maker.plainly('API Error: 400 {"type":"error","error":{"type":"invalid_request_error","message":"prompt is \\"too\\" long"}}', 400)
        assert said == 'The model could not do that: prompt is "too" long', said

    with tempfile.TemporaryDirectory() as work:
        asyncio.run(run(work))


def put(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def one_of(q, id):
    return next(w for w in q.run("list")["widgets"] if w["id"] == id)


def press_right(q, id, who=1):
    """The button at the right in what is below a widget."""
    time.sleep(0.3) # (it is there)
    w = q.window(id)
    q.cmd("click", who, *q.at(w, w["width"] - 50, w["height"] - 20))


BREAKS = """
export const widget = {name: "Breaks", size: [300, 200]};
export default function Breaks() { const [n, setN] = useStore("n", 0); if (n) nothing.at.all; return <Text>{n}</Text>; }
"""


def test_not_set_up():
    """Without `claude` nobody can write down a wish that nothing will come of. All else works, and once it is
    there and signed in, whatever is open offers it, without anything being started again."""
    with Session("not-set-up") as q:
        q.stop()
        del q.env["QOO_WIDGETS_MAKER"] # (there is no `claude` in this image)
        q.serve()
        asked = lambda: [f for f in os.listdir(q.answers) if f.startswith("asked")]
        gallery = gallery_of(q)
        q.cmd("place", gallery["id"], 700, 60)
        gallery = q.window_of("qoo.widgets")
        q.cmd("type", 1, text="something that hears")
        q.cmd("key", 1, "Return")
        time.sleep(0.4)
        assert q.window_of("qoo.widgets") and not q.run("list")["widgets"]
        q.shot("not-set-up")
        r = q.run("ask", "something that hears")
        assert not r["ok"] and "not installed" in r["error"] and not q.run("list")["widgets"], r
        # What comes with it does not need it: one is added, moved, set and taken away.
        clock = q.call(op="add", id="clock", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 30, "y": 60})["id"]
        w = q.window(clock)
        q.call(op="do", id=clock, what="settings", by=1)
        assert chrome(q, clock) == "settings", q.run("list")
        q.call(op="do", id=clock, what="set", by=1, args={"key": "face", "value": "digital"})
        assert q.about(clock)["settings"]["face"] == "digital"
        share, well, no, raw = an_agent(q, "windows=all", "Robin")
        todo = well("add", id="todo")["widget"]["id"] # (an agent writes them itself)
        q.call(op="do", id=todo, what="remove", by=1)
        assert [w["id"] for w in q.run("list")["widgets"]] == [clock], q.run("list")
        # To have it changed: it says what that takes, and has no place to write in.
        q.call(op="do", id=clock, what="change", by=1)
        one = one_of(q, clock)
        assert one["state"] == "ask" and "not installed" in one["needs"] and "terminal" in one["needs"], one
        q.shot("not-set-up-change")
        r = q.call(op="do", id=clock, what="ask", by=1, args={"text": "give me more style"})
        assert not r["ok"] and "not installed" in r["error"] and chrome(q, clock) == "ask", r
        press_right(q, clock) # Check again
        wait_for(lambda: one_of(q, clock)["needs"].startswith("Not yet."), lambda: one_of(q, clock))
        # Who cannot set it up is told who can, and nothing of a terminal.
        kim = q.s.new_cursor("Kim")
        q.cmd("person", next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == kim), "admin", "off")
        q.call(op="do", id=clock, what="change", by=kim)
        assert "admin" in one_of(q, clock)["needs"] and "terminal" not in one_of(q, clock)["needs"], one_of(q, clock)
        q.call(op="do", id=clock, what="change", by=1)
        # One that stops working says what it takes to have it repaired.
        broken = q.source(BREAKS)
        q.kept(broken)
        q.run("put", broken, "n", "1")
        wait_for(lambda: chrome(q, broken) == "broken" and one_of(q, broken)["needs"], lambda: one_of(q, broken))
        assert "terminal" not in one_of(q, broken)["needs"] and "nothing" in one_of(q, broken)["why"], one_of(q, broken)

        # It is installed, where its installer puts it: then it is to be signed in.
        put(q.answers + "/signed-out")
        os.makedirs(q.dir + "/.local/bin")
        os.symlink(f"{HERE}/fake-maker", q.dir + "/.local/bin/claude")
        press_right(q, clock)
        wait_for(lambda: "not signed in" in (one_of(q, clock)["needs"] or ""), lambda: one_of(q, clock))
        assert not asked(), asked()
        # And signed in. It is looked at in one place, and all of them know.
        os.unlink(q.answers + "/signed-out")
        put(q.answers + "/1", HEARS)
        press_right(q, clock)
        wait_for(lambda: one_of(q, clock)["state"] == "ask" and not one_of(q, clock)["needs"], lambda: one_of(q, clock))
        wait_for(lambda: not one_of(q, broken)["needs"], lambda: one_of(q, broken))
        q.shot("not-set-up-any-more")
        before = {w["id"] for w in q.run("list")["widgets"]}
        q.cmd("click", 1, gallery["x"] + 300, gallery["y"] + 162) # (what was written there is still there)
        q.cmd("key", 1, "Return")
        id = wait_for(lambda: {w["id"] for w in q.run("list")["widgets"]} - before, "one to be made").pop()
        wait_for(lambda: chrome(q, id) == "trial", lambda: q.run("list"), timeout=12)
        assert open(q.answers + "/asked1").read().startswith("They want a new widget: something that hears"), asked()
        # It is not asked for it all the time.
        looked = os.path.getsize(q.answers + "/looked")
        for _ in range(5):
            q.call(op="do", id=clock, what="change", by=1)
        assert os.path.getsize(q.answers + "/looked") <= looked + 1


def test_not_let_in():
    """`claude` says that it is signed in, and is sent away all the same: that is found out once, and not by
    everybody again. Once somebody has signed in anew it goes on."""
    with Session("not-let-in") as q:
        asked = lambda: len([f for f in os.listdir(q.answers) if f.startswith("asked")])
        id = q.source(HEARS)
        q.kept(id)
        put(q.answers + "/failure", "refused")
        q.call(op="do", id=id, what="change", by=1)
        assert not one_of(q, id)["needs"], one_of(q, id)
        q.call(op="do", id=id, what="ask", by=1, args={"text": "give me more style"})
        one = one_of(q, id)
        assert one["state"] == "failed" and "/login" in one["needs"] and asked() == 1, (one, asked())
        q.shot("not-let-in")
        for what in ("again", "ask", "check"):
            time.sleep(2.1) # (it looks again each time: nothing has changed)
            q.call(op="do", id=id, what=what, by=1, args={"text": "give me more style"})
            assert one_of(q, id)["needs"], (what, one_of(q, id))
        assert not q.run("ask", "one more")["ok"] and asked() == 1, asked()
        assert "/login" in q.run("settings")["needs"], q.run("settings")
        # Somebody signs in: what they had written is still there to be asked for.
        os.unlink(q.answers + "/failure")
        put(q.answers + "/.credentials.json", "{}")
        put(q.answers + "/2", "<<<<<<< FIND\n<Text>Press</Text>\n=======\n<Text>Push</Text>\n>>>>>>>")
        q.call(op="do", id=id, what="check", by=1)
        assert chrome(q, id) == "ask" and not one_of(q, id)["needs"], one_of(q, id)
        w = q.window(id)
        q.cmd("click", 1, *q.at(w, w["width"] - 60, w["height"] - 20)) # Change it
        wait_for(lambda: chrome(q, id) == "trial", lambda: q.run("list"), timeout=8)
        assert "Push" in q.call(op="source", id=id)["source"] and "give me more style" in open(q.answers + "/asked2").read()
        q.run("keep", id)
        # A key that is not right: another one is all that helps.
        settings = lambda key: subprocess.run([f"{FROM}/qoo-widgets", "settings", "key=-"], env=q.env, input=key, capture_output=True, text=True, check=True)
        settings("a-pretend-key-that-is-bad-cdef")
        q.call(op="do", id=id, what="ask", by=1, args={"text": "again"})
        assert "API key" in one_of(q, id)["needs"] and asked() == 3, one_of(q, id)
        q.call(op="do", id=id, what="set-up", by=1)
        assert wait_for(lambda: q.window_of("qoo.widgets"), "the settings") and chrome(q, id) is None
        q.call(op="do", id=id, what="change", by=1)
        settings("good-pretend-key-0123456789-WXYZ")
        assert chrome(q, id) == "ask" and not one_of(q, id)["needs"], one_of(q, id)


def test_try_again():
    """What has nothing to do with how it is set up can be tried again. And to leave it at that takes away nothing of
    what is there: a change that was on trial stays on trial."""
    with Session("try-again") as q:
        id = q.source(HEARS) # (it is on trial)
        for failure, words in (("offline", "internet connection"), ("limit", "resets 3pm"), ("busy", "Try again")):
            put(q.answers + "/failure", failure)
            q.call(op="do", id=id, what="ask", by=1, args={"text": "give me more style"})
            one = one_of(q, id)
            assert one["state"] == "failed" and not one["needs"] and words in one["why"], one
        q.shot("try-again")
        os.unlink(q.answers + "/failure")
        w = q.window(id)
        q.cmd("click", 1, *q.at(w, 40, w["height"] - 20)) # Leave it
        wait_for(lambda: chrome(q, id) == "trial", lambda: q.run("list"))
        put(q.answers + "/failure", "offline")
        q.call(op="do", id=id, what="ask", by=1, args={"text": "give me more style"})
        os.unlink(q.answers + "/failure")
        put(q.answers + "/5", "<<<<<<< FIND\n<Text>Press</Text>\n=======\n<Text>Push</Text>\n>>>>>>>")
        press_right(q, id) # Try again
        wait_for(lambda: "Push" in q.call(op="source", id=id)["source"], lambda: q.run("list"), timeout=8)


def test_gallery_offline():
    """An unreachable link gives a useful error without guessing it was a page."""
    import asyncio
    from unittest.mock import AsyncMock, Mock
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub, net

    gallery = Mock()
    gallery.hub.in_a_thread = AsyncMock(side_effect=net.Unreachable("offline"))
    gallery.fill = AsyncMock()
    asyncio.run(hub.Gallery.bring(gallery, "https://example.invalid/clock"))
    assert "connection" in gallery.fill.call_args.kwargs["trouble"]
    assert not gallery.page and not gallery.brought


def test_gallery_without_maker():
    """Submitting a description without a maker leaves the gallery open.
    Pasting an existing widget still works with the same button."""
    with Session("without-maker") as q:
        q.stop()
        q.env["QOO_WIDGETS_MAKER"] = f"{q.dir}/missing"
        q.serve()
        g = gallery_of(q)
        q.cmd("type", 1, text="a little clock")
        q.cmd("key", 1, "Return")
        time.sleep(0.3)
        assert any(w["id"] == g["id"] for w in q.cmd("windows")["windows"])
        assert not q.run("list")["widgets"]
        q.shot("without-maker")
        q.cmd("key", 1, "ctrl+a")
        q.cmd("type", 1, text='export default () => <Text>Ready</Text>')
        click = lambda x, y: q.cmd("click", 1, g["x"] + x, g["y"] + y)
        click(g["width"] - 80, BAR + 80)

        def preview():
            """The blue of "Add it". Until then there is a card of the library in that place."""
            r, _, b = q.s.pixel("without-maker-import", g["x"] + 460, g["y"] + BAR + 405)
            return b > 200 and b - r > 80
        wait_for(preview, "what was pasted to be shown")
        click(420, BAR + 405)  # Add it
        w = wait_for(lambda: q.run("list")["widgets"], "the pasted widget")[0]
        assert "Ready" in q.call(op="source", id=w["id"])["source"]
        assert not os.path.exists(q.answers + "/asked1")


def test_one_that_waits():
    """Of those that wait to be asked there is one, however often it is called for, and none that was started as things were."""
    import asyncio
    import tempfile
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    with tempfile.TemporaryDirectory() as work:
        os.environ.update(QOO_WIDGETS_DATA=work, QOO_WIDGETS_MAKER=f"{HERE}/fake-maker", QOO_FAKE_ANSWERS=work)
        from hub import maker

        async def run():
            m, started, begin = maker.Maker(""), [], asyncio.create_subprocess_exec

            async def start(*words, **how):
                process = await begin(*words, **how)
                started.append(process)
                await asyncio.sleep(0.1) # (what else happens meanwhile)
                return process
            asyncio.create_subprocess_exec = start
            alive = lambda: [p for p in started if p.returncode is None]
            await asyncio.gather(m.warm(), m.warm(), m.warm())
            assert len(started) == 1 and m.ready is started[0], started
            m.settle(effort="medium")
            going = asyncio.ensure_future(m.warm())
            await asyncio.sleep(0.05)
            m.set_key("good-pretend-key-0123456789")
            await going
            await asyncio.sleep(0.5)
            assert not m.ready and not alive(), (m.ready, alive())
            await m.warm()
            assert m.ready and len(alive()) == 1, alive()
            m.let_go()
            await alive()[0].wait()
        asyncio.run(run())


def test_history_numbers():
    """What is forgotten leaves no number behind for another to be given."""
    with Session("history_numbers") as q:
        for n in (1, 2):
            with open(f"{q.answers}/{n}", "w") as f:
                f.write(HEARS)
        one = q.call(op="ask", text="the first", by=1)["id"]
        wait_for(lambda: chrome(q, one) == "trial", lambda: q.run("list"), timeout=12)
        was = q.run("history")["history"][0]["n"]
        gallery = gallery_of(q)
        def press(x, y):
            q.cmd("click", 1, gallery["x"] + x, gallery["y"] + y)

        press(gallery["width"] - 190, 58) # History
        gallery_shows(q, gallery, "Clear…", lambda image:
                      image.crop((image.width - 86, 103, image.width - 26, 121)).getextrema()[0][1] > 115)
        press(gallery["width"] - 58, 111) # Clear…
        gallery_shows(q, gallery, "the question whether that is meant", lambda image: image.crop((100, 212, 170, 232)).getextrema()[0][1] > 180)
        q.shot("history-clear")
        press(gallery["width"] - 58, 111) # (once more in the same place is no yes)
        time.sleep(0.3)
        assert q.run("history")["history"]
        press(250, 222) # (the widget on trial lies over the rest of it)
        wait_for(lambda: not q.run("history")["history"], lambda: q.run("history"))
        q.stop()
        q.serve()
        q.window(one)
        two = q.call(op="ask", text="the second", by=1)["id"]
        wait_for(lambda: chrome(q, two) == "trial", lambda: q.run("list"), timeout=12)
        q.run("keep", one)
        now = q.run("history")["history"]
        assert len(now) == 1 and now[0]["n"] > was and now[0]["end"] == "trial", now


def test_visits():
    """Two people can be looking at different widgets, or at the same one."""
    with Session("visits", env={"QOO_LOCK_PASSWORD": "open sesame"}) as q:
        a, b = [q.window(q.call(op="add", id=name, by=1)["id"])["id"] for name in ("note", "clock")]
        two = q.s.new_cursor("Kim")
        top = lambda: {w["id"] for w in q.s.windows().values() if w["on_top"]}
        q.cmd("widgets", 1, "visit", a)
        q.cmd("widgets", two, "visit", b)
        assert top() == {a, b}, top()
        q.cmd("widgets", two, "visit", a)
        assert top() == {a}, top()
        q.cmd("click", 1, 1500, 800)
        assert top() == {a}, top()
        q.cmd("cursor-remove", two)
        assert not top(), top()
        q.cmd("widgets", 1, "visit", b)
        q.cmd("lock")
        assert not top(), top()
        q.cmd("type", 1, text="open sesame\n")
        wait_for(lambda: not q.cmd("locked")["locked"], "unlock")
        assert not top(), top()
        q.cmd("pin", b, "top", "on")
        q.cmd("widgets", 1, "visit", b)
        q.cmd("click", 1, 1500, 800)
        assert top() == {b}, top()


def test_visit_ends():
    """Losing a screen or turning a widget back into a window ends a temporary raise."""
    with Session("visit_ends") as q:
        q.cmd("output-add", "1200x800", "DOCK")
        place = {"output": "DOCK", "desktop": 1, "x": 100, "y": 100}
        n = q.call(op="add", id="note", by=1, place=place)["id"]
        w = q.window(n)["id"]
        q.cmd("widgets", 1, "visit", w)
        assert q.window(n)["on_top"]
        q.cmd("output-remove", "DOCK")
        wait_for(lambda: not q.window(n)["on_top"], "the visit to end on unplug", timeout=1)
        q.cmd("widgets", 1, "visit", w)
        q.cmd("close", w)
        wait_for(lambda: w not in q.s.windows(), "the visited widget to close")
        term = q.s.spawn_window(1, "foot -w 300x200")["id"]
        q.cmd("widget", term, "on")
        q.cmd("widgets", 1, "visit", term)
        assert q.s.windows()[term]["on_top"]
        q.cmd("widget", term, "off")
        assert not q.s.windows()[term]["on_top"]


def test_bring_from_another_screen():
    """Bring overrides the return to an unplugged screen, even on the fallback desktop."""
    with Session("bring_screens") as q:
        q.cmd("output-add", "1200x800", "DOCK")
        n = q.call(op="add", id="note", by=1)["id"]
        w = q.window(n)["id"]
        q.cmd("move", 1, 2130, 390)
        q.cmd("widgets", 1, "bring", w)
        assert q.window(n)["output"] == "DOCK", q.window(n)
        q.cmd("output-remove", "DOCK")
        q.cmd("move", 1, 450, 350)
        q.cmd("widgets", 1, "bring", w)
        at = q.window(n)
        q.cmd("output-add", "1200x800", "DOCK")
        assert at["output"] == q.window(n)["output"] == "HEADLESS-1", q.window(n)
        alex = qoo_tests.Own(q.s, "Alex", "1100x760")
        alex.cmd("desktop", 2)
        alex.cmd("move", 460, 350)
        q.cmd("widgets", alex.cursor, "bring", w)
        assert q.window(n)["desktop"] == 2 and alex.see()["windows"], q.window(n)


def test_bring_pinned():
    """A pinned widget stays under the pointer however far the desktop has been panned."""
    with Session("bring_pinned") as q:
        n = q.call(op="add", id="note", by=1)["id"]
        w = q.window(n)["id"]
        q.cmd("pin", w, "desktops", "on")
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = qoo_tests.Own(q.s, "Alex", "1600x900")
        qoo_tests.look(q.s, alex.cursor, "pan", 4300, 800)
        alex.cmd("move", 600, 360)
        q.cmd("widgets", alex.cursor, "bring", w)
        note, = alex.see()["windows"]
        assert abs(note["x"] + note["width"] / 2 - 600) < 3, note
        assert abs(note["y"] + note["height"] / 2 - 360) < 3, note


def test_found_screen_names():
    """The list groups widgets by location, even with the same desktop on two screens."""
    with Session("found_screen_names") as q:
        q.cmd("output-add", "1200x800", "DOCK")
        for screen in ("HEADLESS-1", "DOCK"):
            place = {"output": screen, "desktop": 1, "x": 120, "y": 120}
            q.window(q.call(op="add", id="note", by=1, place=place)["id"])
        for x, other in ((500, "DOCK"), (2100, "HEADLESS-1")):
            q.cmd("move", 1, x, 400)
            places = {w["here"]: w["where"] for w in q.cmd("widgets", 1)["widgets"]}
            assert places[True] == "Desktop 1" and other in places[False], places


def test_found_far_away():
    """On an infinite desktop: what is gone to is looked at, and what is brought comes to where they are looking."""
    with Session("found_far") as q:
        for d in (1, 2):
            q.cmd("desktop-infinite", "HEADLESS-1", d, "on")
        id = q.call(op="add", id="todo", by=1, place={"output": "HEADLESS-1", "desktop": 2, "x": 5200, "y": -3100})["id"]
        w = q.window(id)
        q.cmd("move", 1, 800, 450)
        found = lambda: q.cmd("widgets", 1)["widgets"][0]
        assert (found()["desktop"], found()["here"]) == (2, False), found()
        q.cmd("widgets", 1, "visit", w["id"])
        time.sleep(0.8)
        q.shot("found_far")
        in_view = lambda: (lambda n: (n["desktop"], n["in_view"], n["visible"]))(q.window(id))
        assert in_view() == (2, True, True), q.window(id)
        q.cmd("desktop", 1, 1)
        q.cmd("view", 1, "pan", -9000, 4000)
        time.sleep(0.6)
        q.cmd("widgets", 1, "bring", w["id"])
        n = q.window(id)
        assert in_view() == (1, True, True) and abs(n["x"] + n["width"] / 2 - 800) < 40 and abs(n["y"] + n["height"] / 2 - 450) < 40, n
        q.shot("found_brought")


def test_settings():
    """What makes widgets, how, and with whose account; and what was asked for: for admins alone."""
    key = "good-pretend-key-0123456789-WXYZ"
    with Session("settings") as q:
        for n in (1, 2, 3):
            with open(f"{q.answers}/{n}", "w") as f:
                f.write(HEARS)
        started = lambda n: json.load(open(f"{q.answers}/started{n}"))
        after = lambda args, name: args[args.index(name) + 1]
        one = q.call(op="ask", text="something that hears", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 30, "y": 60})["id"]
        wait_for(lambda: chrome(q, one) == "trial", lambda: q.run("list"), timeout=12)
        assert (after(started(1)["args"], "--model"), after(started(1)["args"], "--effort"), started(1)["key"]) == ("claude-sonnet-5-6", "low", None), started(1)
        q.run("keep", one)

        # On the page: a key is put in, and is told to nobody.
        gallery = gallery_of(q)
        def press(x, y, who=1):
            q.cmd("click", who, gallery["x"] + x, gallery["y"] + y)

        def open_settings():
            press(gallery["width"] - 80, 58)
            gallery_shows(q, gallery, "the account choices", lambda image: image.getpixel((320, 116))[0] > 40)

        open_settings()
        press(700, 118) # an API key
        gallery_shows(q, gallery, "the key field", lambda image: image.getpixel((385, 152))[0] > 35)
        press(480, 158)
        q.cmd("type", 1, text=key)
        gallery_shows(q, gallery, "Use it enabled", lambda image: image.getpixel((780, 156))[2] > 200)
        q.shot("settings-key")
        q.cmd("key", 1, "ctrl+a")
        q.cmd("key", 1, "ctrl+c")
        time.sleep(0.2)
        assert key not in str(q.s.q.cmd("clip", 1)), "it can be copied out"
        q.cmd("key", 1, "Return")
        file = f"{q.dir}/data/key"
        wait_for(lambda: os.path.exists(file), "the key")
        assert os.stat(file).st_mode & 0o777 == 0o600 and open(file).read().strip() == key
        gallery_shows(q, gallery, "the key accepted", lambda image: image.getpixel((780, 156))[2] < 200)
        q.shot("settings-key-in")
        press(700, 260) # Opus
        wait_for(lambda: q.call(op="settings")["settings"]["model"] == "claude-opus-5-6", "Opus")
        press(418, 388) # medium
        wait_for(lambda: q.call(op="settings")["settings"]["effort"] == "medium", "medium effort")
        q.shot("settings")
        now = q.run("settings")
        assert (now["settings"]["model"], now["settings"]["effort"], now["settings"]["account"], now["settings"]["key"]) == ("claude-opus-5-6", "medium", "key", "…WXYZ"), now
        assert key not in str(now) and "example.com" not in str(now) and now["signed_in"] == {"signed": True, "how": "claude.ai", "plan": "team"}, now
        q.call(op="do", id=one, what="ask", by=1, args={"text": "and now with a key"})
        wait_for(lambda: chrome(q, one) == "trial", lambda: q.run("list"), timeout=12)
        ran = wait_for(lambda: next((s for s in map(started, (2, 3)) if s["key"]), None), "one with the key")
        assert ran["key"] == key and after(ran["args"], "--model") == "claude-opus-5-6" and after(ran["args"], "--effort") == "medium", ran["args"]
        q.call(op="do", id=one, what="dismiss", by=1)

        # What was asked for, and what became of it.
        said = wait_for(lambda: (h := q.run("history")) and h["history"][-1].get("who") and h, "who it was")
        first, second = [a for a in reversed(said["history"]) if "model" in a]
        assert (first["what"], first["text"], first["end"], first["effort"], first["cost"], first["out"], first["account"]) == ("made", "something that hears", "kept", "low", 0.0125, 700, "claude"), first
        assert (second["what"], second["end"], second["effort"], second["account"]) == ("changed", "dismissed", "medium", "key"), second
        assert said["sums"]["asked"] == 2 and said["sums"]["kept"] == 1, said["sums"]
        q.stop()
        for folder, _, files in os.walk(f"{q.dir}/data"):
            for name in files:
                assert name == "key" or key.encode() not in open(os.path.join(folder, name), "rb").read(), f"the key is in {name}"
        assert key not in open(q.log).read() and key[-4:] not in open(q.log).read(), "the key is in the log"
        q.serve() # (and it is as it was set)
        q.window(one)
        assert q.run("settings")["settings"]["model"] == "claude-opus-5-6" and len(q.run("history")["history"]) == len(said["history"])

        # One that is not accepted is said to be that; and it can be taken out.
        r = subprocess.run([f"{FROM}/qoo-widgets", "settings", "key=-"], env=q.env, input="a-pretend-key-that-is-bad-cdef\n", capture_output=True, text=True)
        assert json.loads(r.stdout)["settings"]["key"] == "…cdef", r
        q.call(op="ask", text="with a bad key", by=1)
        last = wait_for(lambda: (h := q.run("history")["history"][0]).get("end") == "failed" and h, lambda: q.run("history")["history"][:2], timeout=12)
        assert "API key" in last["why"], last
        q.call(op="do", id=last["id"], what="dismiss", by=1)
        assert q.run("settings", "key=")["settings"] == {"model": "claude-opus-5-6", "effort": "medium", "account": "claude", "key": None, "there": True}
        assert not os.path.exists(file) and not q.run("settings", "effort=enormous")["ok"]

        # Whoever is no admin has neither, however they come to it.
        kim = q.s.new_cursor("Kim")
        q.cmd("person", next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == kim), "admin", "off")
        for w in [w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"]:
            q.cmd("close", w["id"])
        wait_for(lambda: not any(w["app_id"] == "qoo.widgets" for w in q.cmd("windows")["windows"]), "the gallery to close")
        gallery = gallery_of(q)
        open_settings()
        q.shot("settings-kim")
        press(70, 58) # Add one
        library_shown(q, gallery)
        q.cmd("move", kim, gallery["x"] + gallery["width"] - 80, gallery["y"] + 58)
        refused = q.s.q.cmd("button", kim, "left", "click")
        assert refused.get("code") == "denied" and q.s.cursors()[kim]["focus"] != gallery["id"], refused # (it is not theirs to press in)
        q.cmd("person", next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == kim), "window", gallery["id"], "all")
        press(gallery["width"] - 80, 58, kim) # (let in by name: is refused all the same, and the page stays what it was)
        def refused_by_hub(words):
            wait_for(lambda: any(words in n["body"] for n in q.cmd("notifications")["notifications"]), words)

        refused_by_hub("not for everybody")
        time.sleep(0.4)
        library_shown(q, gallery)
        q.shot("settings-refused")
        open_settings()
        press(538, 339, kim) # Kim presses in the window of an admin: high
        refused_by_hub("not yours to decide")
        time.sleep(0.5)
        assert q.run("settings")["settings"]["effort"] == "medium", q.run("settings")
        press(538, 339)
        wait_for(lambda: q.run("settings")["settings"]["effort"] == "high", lambda: q.run("settings"))


def test_gallery_keyboard():
    """Add a widget with the keyboard and leave no maker files behind."""
    import tempfile
    with tempfile.TemporaryDirectory() as work, Session("gallery_keyboard", env={"TMPDIR": work}) as q:
        with open(q.answers + "/1", "w") as f:
            f.write(HEARS)
        q.cmd("key", 1, "alt+space")
        q.cmd("type", 1, text="widgets")
        q.cmd("key", 1, "Return")
        wait_for(lambda: any(w["app_id"] == "qoo.widgets" for w in q.cmd("windows")["windows"]), "gallery")
        q.cmd("type", 1, text="a test widget")
        q.cmd("key", 1, "Return")
        id = wait_for(lambda: q.run("list")["widgets"], "new widget")[0]["id"]
        wait_for(lambda: q.window(id)["title"] == "Hears", "widget ready")
        q.stop()
        assert not any(name.startswith("qoo-widgets-") for name in os.listdir(work)), os.listdir(work)


def test_board_drag():
    """The card follows one drag across both column boundaries, in either direction."""
    with Session("board_drag") as q:
        id = q.call(op="add", id="board", by=1)["id"]
        w = q.window(id)
        other = q.s.new_cursor("Kim")
        q.cmd("click", 1, *q.at(w, 173, 32))
        q.cmd("type", 1, text="Check the doors")
        q.cmd("key", 1, "Return")

        def in_column(col):
            wait_for(lambda: [c["col"] for c in q.data(id).get("cards", [])] == [col], lambda: q.data(id))

        in_column(0)
        for who, start, end, col in ((1, 80, 470, 2), (other, 470, 80, 0)):
            q.cmd("move", who, *q.at(w, start, 74))
            q.cmd("button", who, "left", "down")
            q.cmd("move", who, *q.at(w, 275, 74))
            time.sleep(0.2) # let it draw while passing through the middle column
            q.cmd("move", who, *q.at(w, end, 74))
            q.cmd("button", who, "left", "up")
            in_column(col)
        # The cross on it is not taken for the card.
        q.cmd("move", 1, *q.at(w, 60, 74))
        time.sleep(0.2)
        q.cmd("click", 1, *q.at(w, 169, 74))
        wait_for(lambda: q.data(id).get("cards") == [], lambda: q.data(id))


def test_textpad_remove():
    """Only the person who asked to remove a page can confirm it, on that page."""
    with Session("textpad_remove") as q:
        id = q.call(op="add", id="textpad", by=1)["id"]
        w = q.window(id)
        other = q.s.new_cursor("Kim")
        plus, trash = q.at(w, 356, 23), q.at(w, 356, 379)
        pages = lambda: [p["text"] for p in q.data(id).get("pages", [])]
        q.cmd("click", 1, *q.at(w, 80, 90))
        q.cmd("type", 1, text="One")
        q.cmd("click", 1, *plus)
        q.cmd("type", 1, text="Two")
        wait_for(lambda: pages() == ["One", "Two"], pages)
        q.cmd("click", 1, *trash)
        q.cmd("click", 1, *q.at(w, 28, 23))
        q.cmd("click", 1, *trash)
        wait_for(lambda: q.data(id).get("at") == "first" or len(pages()) < 2, lambda: q.data(id))
        assert pages() == ["One", "Two"], pages()
        q.cmd("click", other, *trash)
        q.cmd("click", other, *plus)
        wait_for(lambda: "" in pages(), pages)
        assert pages() == ["One", "Two", ""], pages()
        q.cmd("click", other, *q.at(w, 28, 23))
        q.cmd("click", other, *trash)
        q.cmd("click", other, *trash)
        wait_for(lambda: pages() == ["Two", ""], pages)


def test_agents():
    """An agent works in a widget as itself, where its share lets it; what widgets are run with is not for it."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("qooctl", os.path.join(ROOT, "tools", "qooctl"))
    qooctl = importlib.util.module_from_spec(importlib.util.spec_from_loader("qooctl", loader))
    loader.exec_module(qooctl)
    with Session("agents") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        q.cmd("place", w["id"], 300, 200)

        def lent(*how):
            share = q.cmd("share", "new", *how)["share"]
            agent = qooctl.Qoo(q.env["QOO_SOCKET"])
            assert agent.raw("as " + share["token"])["ok"]
            return share, agent
        share, agent = lent("windows=all", "Robin")
        cid = share["cursor"]
        seen = next(x for x in agent.cmd("windows")["windows"] if x["id"] == w["id"])
        assert seen["widget"] and "kept" not in seen, seen
        assert agent.raw(f"click {cid} 450 236")["ok"]
        press = wait_for(lambda: q.heard(id, "click"), "its press")[0]
        assert press[3] is True and "Robin" in press[1], press
        for line in ("widget-door", "widget-page", "widget-page near=1", f"widget {w['id']} off", f"widget {w['id']} on", f"widget {w['id']} choose remove"):
            assert agent.raw(line)["ok"] is False, line
        assert q.cmd("windows")["windows"][0]["widget"]
        # What it puts somewhere stays on the screen it is on.
        for x, y in ((5000, 200), (-100000, -100000), (300, 2000)):
            assert agent.raw(f"place {w['id']} {x} {y}")["ok"] is False, (x, y)
        assert agent.raw(f"place {w['id']} 300 200")["ok"] and q.window(id)["x"] == 300
        # Its share ends while it holds something there: that is taken from it, not let go.
        agent.raw(f"move {cid} 400 300")
        assert agent.raw(f"button {cid} left down")["ok"]
        agent.raw(f"move {cid} 440 300")
        wait_for(lambda: [h for h in q.heard(id, "drag") if h[2] == "move"], lambda: f"it to drag: {q.heard(id)}")
        q.cmd("unshare", share["id"])
        last = wait_for(lambda: (d := q.heard(id, "drag")) and d[-1][2] == "end" and d[-1], lambda: f"the end of it: {q.heard(id)}")
        assert last[4] is True, last
        # One that may only see it presses nothing.
        share, agent = lent("windows=all", "Kim")
        q.cmd("person", next(p["id"] for p in q.cmd("people")["people"] if p["name"] == "Kim"), "window", w["id"], "see")
        before = len(q.heard(id))
        agent.raw(f"click {share['cursor']} 450 236")
        time.sleep(1.2)
        assert len(q.heard(id)) == before, q.heard(id)[before:]


ASKS = """
export const widget = {name: "Ship it?", about: "Asks something.", icon: "rocket", size: [300, 200], settings: {what: {label: "What", value: "the page"}}};
export default function Ask({ settings }) {
  const [answer, setAnswer] = useStore("answer", null);
  const [steps] = useStore("steps", []);
  return <Col p={16} gap={8}>
    <Text>{"Ship " + settings.what + "?"}</Text>
    <Box h={40} bg="fill" r={8} onClick={(e) => setAnswer({ yes: true, by: e.by.name, agent: e.by.agent })}><Text>Yes</Text></Box>
    {steps.map((s, i) => <Text key={i}>{s.text}</Text>)}
    <Text>{answer ? "Answered by " + answer.by : "Nobody has said yet"}</Text>
  </Col>;
}
"""


def an_agent(q, *how):
    """Lent a cursor; what it says to the program that runs the widgets, and to qoo."""
    share = q.cmd("share", "new", *how)["share"]

    def ask(op, **m):
        return q.call(**{"as": share["token"], "op": op, **m})

    def well(op, **m):
        r = ask(op, **m)
        assert r["ok"], r
        return r

    def no(code, op, **m):
        r = ask(op, **m)
        assert not r["ok"] and r["code"] == code, (code, r)
        return r["error"]

    def raw(line):
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(q.env["QOO_SOCKET"])
            f = s.makefile("rw")
            for one in ("as " + share["token"], line):
                f.write(one + "\n")
                f.flush()
                said = json.loads(f.readline())
            return said
    return share, well, no, raw


def test_agents_add():
    """An agent puts a widget on the desktop, fills it in, and hears what a person does in it. Its
    own it may change and take away, as long as its loan lasts."""
    with Session("agents-add") as q:
        share, well, no, raw = an_agent(q, "windows=all", "Robin @ there")
        way = raw(f"widget-way {share['cursor']}")
        assert way["adds"] and way["path"].endswith(f"/qoo-widgets/{q.env['WAYLAND_DISPLAY']}.sock") and way["place"] == {"output": "HEADLESS-1", "desktop": 1}, way
        names = {w["id"]: w for w in well("library")["widgets"]}
        assert names["todo"]["about"] and "file" not in names["todo"], names["todo"]
        assert "settings" in well("library", id="clock")["widget"]
        assert "useStore" in well("api")["text"]
        # One from the library.
        todo = well("add", id="todo")["widget"]
        w = q.window(todo["id"])
        assert todo["window"] == w["id"] and todo["yours"] and todo["from"] == "todo" and not todo["error"] and w["desktop"] == 1, (todo, w)
        well("put", id=todo["id"], store={"items": [{"id": "a", "text": "Water the plants", "done": False}]})
        wait_for(lambda: q.data(todo["id"]).get("items", [{}])[0].get("text") == "Water the plants", "it to be kept")
        # One of its own. What does not run is not shown.
        assert "nothing" in no("broken", "new", source=ASKS.replace('"Ship "', "nothing.at.all")), "it says why"
        assert len(q.run("list")["widgets"]) == 1
        assert not well("check", source="export default 1")["well"] and well("check", source=ASKS)["well"]
        one = well("new", source=ASKS, settings={"what": "it"}, store={"steps": [{"text": "Tests pass"}]})["widget"]
        id, w = one["id"], q.window(one["id"])
        assert one["name"] == w["title"] == "Ship it?", (one, w)
        assert {x["id"] for x in well("list")["widgets"]} == {todo["id"], id}
        q.shot("agents-add")
        # A person answers: it hears that, and does not have to ask all the time.
        now = well("read", id=id)
        assert now["store"]["steps"] and "answer" not in now["store"] and now["settings"] == {"what": "it"}, now
        begun = time.monotonic()
        assert well("read", id=id, changes=now["changes"], wait=0.5)["changes"] == now["changes"] and time.monotonic() - begun >= 0.5
        heard = {}
        waits = threading.Thread(target=lambda: heard.update(well("read", id=id, changes=now["changes"], wait=20)))
        waits.start()
        time.sleep(0.3)
        q.cmd("click", 1, *q.at(q.window(id), 100, 60))
        waits.join(6)
        assert heard.get("store", {}).get("answer", {}).get("yes") and heard["store"]["answer"]["agent"] is False, heard
        # Two at the same thing: whoever looked before that is told.
        no("stale", "put", id=id, store={"answer": None}, was={"answer": None})
        well("put", id=id, store={"answer": None}, was={"answer": heard["store"]["answer"]})
        wait_for(lambda: "answer" not in q.data(id), "it to be taken out")
        wait_for(lambda: well("list")["widgets"] and not next(x for x in well("list")["widgets"] if x["id"] == id)["error"], "it to go on")
        q.cmd("click", 1, *q.at(q.window(id), 100, 60))
        wait_for(lambda: q.data(id).get("answer"), "an answer after that")
        # Another version of it; the one before is kept.
        no("broken", "change", id=id, source=ASKS + "\nthrow new Error('no')")
        changed = well("change", id=id, source=ASKS.replace("Ship it?", "Ship it now?"), what="A clearer name")["widget"]
        assert changed["version"] == 2 and q.data(id)["answer"]["yes"], changed
        wait_for(lambda: q.window(id)["title"] == "Ship it now?", "its new name")
        assert "now?" in well("source", id=id)["source"]
        # The program that runs the widgets starts anew: they are still its own.
        q.hub.terminate()
        q.hub.wait(10)
        q.serve()
        q.window(todo["id"])
        q.window(id)
        wait_for(lambda: [(x["yours"], sorted(x["can"])) for x in well("list")["widgets"]] == [(True, ["close", "move", "see", "type"])] * 2, lambda: f"to know its own: {well('list')}")
        # Its share ends, and the widgets stay. The next has the same name, and may do with them what qoo says, no more.
        q.cmd("unshare", share["id"])
        no("ended", "list")
        assert {x["id"] for x in q.run("list")["widgets"]} == {todo["id"], id}
        for how, may in (("own", ()), ("use", ("read", "put"))):
            later, well2, no2, _ = an_agent(q, f"windows={how}", "Robin @ there")
            assert [x["yours"] for x in well2("list")["widgets"]] == [False, False]
            for op, more in (("read", {}), ("put", {"store": {"items": []}}), ("change", {"source": ASKS}), ("remove", {}), ("source", {})):
                well2(op, id=todo["id"], **more) if op in may else no2("denied", op, id=todo["id"], **more)
            q.cmd("unshare", later["id"])
        share, well, no, raw = an_agent(q, "windows=all", "Kim")
        well("remove", id=id)
        assert {x["id"] for x in q.run("list")["widgets"]} == {todo["id"]}
        assert q.run("back", id)["ok"], "what it took away can be brought back"
        # And after everything has been started anew they are there, and nobody's in particular.
        q.again()
        q.window(todo["id"])
        q.window(id)
        wait_for(lambda: len(q.run("list")["widgets"]) == 2, "them to be back")
        share, well, no, raw = an_agent(q, "windows=own", "Robin @ there")
        wait_for(lambda: [(x["yours"], x["can"]) for x in well("list")["widgets"]] == [(False, ["see"])] * 2, lambda: f"them to be there: {well('list')}")
        assert q.run("history")["history"], "what was done is in the history"


def test_agents_kept_out():
    """What an agent may not do in qoo it does not get done with widgets either, and what a widget
    of its own may have is for a person to say."""
    with Session("agents-out", env={"QOO_LOCK_PASSWORD": "open sesame"}) as q:
        mine = q.source(HEARS)
        q.kept(mine)
        share, well, no, raw = an_agent(q, "windows=own", "Robin")
        # One that may only see: it adds its own (as it opens apps), and leaves the others alone.
        for op, more in (("read", {}), ("put", {"store": {"text": "x"}}), ("change", {"source": ASKS}), ("remove", {}), ("source", {})):
            no("denied", op, id=mine, **more)
        for op in ("ask", "do", "quit", "settings", "history", "try", "open", "back", "command", "for_agent", "", None):
            no("unknown", op, id=mine)
        no("none", "read", id="nothere"), no("none", "add", id="../../etc/passwd"), no("none", "add", id="mine/x")
        no("bad", "new"), no("bad", "new", source=7), no("bad", "new", source="x" * (300 << 10)), no("bad", "add", id="todo", store=[1])
        # Nor does it harm the others with something odd: the same program goes on, and what is kept can be read.
        note = well("add", id="note")["widget"]["id"]
        with socket.socket(socket.AF_UNIX) as c:
            c.settimeout(20)
            c.connect(os.path.join(q.env["XDG_RUNTIME_DIR"], "qoo-widgets", f"{q.env['WAYLAND_DISPLAY']}.sock"))
            f = c.makefile("rw")
            start = '{"as": "%s", "id": "%s", "op": ' % (share["token"], note)
            for odd in ('"read", "wait": NaN}', '"read", "wait": "soon"}', '"read", "wait": -1}', '"read", "wait": [1]}', '"put", "store": {"a": NaN}}',
                        '"put", "store": {"a": 1e999}}', '"put", "settings": {"a": -Infinity}}', '"put", "store": {"": 1}}',
                        '"put", "store": {"a": %s1%s}}' % ("[" * 100000, "]" * 100000),
                        '"put", "settings": {"a": %s1%s}}' % ('{"b":[' * 65, ']}' * 65),
                        '"put", "store": {"a": "%s"}}' % ("x" * (1 << 20)), '"put"}', '"new", "source": "\\ud800"}', '"add", "id": "note", "settings": 5}', '[]}', '{"a": 1}}', '"read"', "[]", "5", ""):
                f.write((odd if odd in ("[]", "5", "") else start + odd) + "\n")
                f.flush()
                said = json.loads(f.readline())
                assert not said["ok"] and said["code"] in ("bad", "unknown"), (odd[:60], said)
        assert well("read", id=note)["store"] == {}
        well("put", id=note, store={"text": "\ud800 \u202e fine"})
        assert well("read", id=note)["store"]["text"].endswith("fine")
        # So much of it as it can take: a part, a page, or a word that it is longer. What has been done it hears of anyway.
        well("put", id=note, store={"long": "x" * 5000})
        assert set(well("read", id=note, keys=["text", "no"])["store"]) == {"text"}
        r = q.call(**{"as": share["token"], "op": "read", "id": note, "most": 2000})
        assert r["code"] == "too_large" and r["size"] > 5000 and r["keys"]["long"] == 5002 and "store" not in r, r
        r = q.call(**{"as": share["token"], "op": "put", "id": note, "store": {"long": 1}, "was": {"long": 2}, "most": 2000})
        assert r["code"] == "stale" and r["cut"] and "store" not in r, r
        whole, parts, at = well("api")["text"], [], 0
        while at is not None:
            page = well("api", **{"from": at, "chars": 3000})
            parts.append(page["text"])
            at = page["next"]
        assert "".join(parts) == whole and len(parts) == -(-len(whole) // 3000) and page["size"] == len(whole)
        short = well("new", source=ASKS, most=250)
        assert short["cut"] and "report" not in short and well("source", id=short["widget"]["id"], chars=20)["next"] == 20
        well("remove", id=short["widget"]["id"])
        for odd in ({"most": True}, {"most": -1}, {"keys": "text"}, {"keys": [1]}):
            no("bad", "read", id=note, **odd)
        # While it waits for an answer there it is paused, the screen is locked, it may not see the widget any more,
        # or somebody takes that away: it hears so at once, and not when the time is over.
        now, me = well("read", id=note)["changes"], next(p["id"] for p in q.cmd("people")["people"] if p["name"] == "Robin")
        assert well("read", id=note, changes=now, wait=0.2) == {"ok": True, "changes": now, "unchanged": True}

        def ends(code, how, back=lambda: None):
            heard = []
            waits = threading.Thread(target=lambda: heard.append((ask("read", id=note, wait=40, changes=now), time.monotonic())))
            waits.start()
            time.sleep(0.3)
            assert not heard, heard
            since = time.monotonic()
            how()
            waits.join(20)
            assert heard and heard[0][0].get("code") == code and heard[0][1] - since < 6, (code, since, heard)
            back()

        def unlock():
            q.cmd("type", 1, text="open sesame")
            q.cmd("key", 1, "Return")
            wait_for(lambda: not q.cmd("locked")["locked"], "unlock")

        ask = lambda op, **m: q.call(**{"as": share["token"], "op": op, **m})
        window = q.window(note)["id"]
        ends("paused", lambda: q.cmd("share-pause", share["id"], "on"), lambda: q.cmd("share-pause", share["id"], "off"))
        ends("locked", lambda: q.cmd("lock"), unlock)
        ends("none", lambda: q.cmd("person", me, "window", window, "box"), lambda: q.cmd("person", me, "window", window, "default"))
        ends("none", lambda: q.run("remove", note))
        other, well2, _, _ = an_agent(q, "windows=all", "Kim")
        share, robins, note = other, share, well2("add", id="note")["widget"]["id"]
        now = well2("read", id=note)["changes"]
        ends("ended", lambda: q.cmd("unshare", other["id"]))
        share = robins
        q.run("remove", note)
        # Not while it is paused, or the screen is locked; and not with a secret that is none.
        q.cmd("share-pause", share["id"], "on")
        no("paused", "add", id="clock"), no("paused", "list")
        q.cmd("share-pause", share["id"], "off")
        q.cmd("lock")
        no("locked", "add", id="clock")
        q.cmd("type", 1, text="open sesame")
        q.cmd("key", 1, "Return")
        wait_for(lambda: not q.cmd("locked")["locked"], "unlock")
        for secret in ("0" * 40, "x", None, 5, share["token"] + "\nquit"):
            assert q.call(**{"as": secret, "op": "list"})["code"] == "ended"
        q.s.alive()
        # Where it may not open anything, it adds nothing.
        person = next(p["id"] for p in q.cmd("people")["people"] if p["name"] == "Robin")
        q.cmd("person", person, "level", "see")
        assert not raw(f"widget-way {share['cursor']}")["adds"]
        no("denied", "add", id="clock"), no("denied", "new", source=ASKS)
        view = q.cmd("share", "new-view", "Looks")["share"]
        assert q.call(**{"as": view["token"], "op": "list"})["ok"] is False
        q.cmd("unshare", view["id"])
        q.cmd("person", person, "level", "see+open")
        # Somebody says what it may do with one that it made: then that counts.
        its = well("add", id="note")["widget"]
        well("put", id=its["id"], store={"text": "mine"})
        q.cmd("person", person, "window", its["window"], "see")
        for op, more in (("read", {}), ("put", {"store": {"text": "x"}}), ("change", {"source": ASKS}), ("remove", {}), ("source", {})):
            no("denied", op, id=its["id"], **more)
        wait_for(lambda: q.data(its["id"]).get("text") == "mine", "what it had put there")
        q.run("remove", its["id"])
        # What it does not see is not there for it.
        q.cmd("person", person, "window", q.window(mine)["id"], "box")
        assert not [x for x in well("list")["widgets"] if x["id"] == mine]
        no("none", "read", id=mine)
        # An address: a person is asked, and its own yes does not count.
        reads = ASKS.replace("const [steps]", 'const got = useFetch("https://example.com/x"); const [steps]')
        one = well("new", source=reads)["widget"]
        asked = wait_for(lambda: next(x for x in q.run("list")["widgets"] if x["id"] == one["id"])["asks"], "it to ask")
        assert asked[0]["hosts"] == ["example.com"], asked
        question = wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["title"] == "A question"), None), "the question")
        time.sleep(1)
        q.shot("agents-question")
        at = (question["x"] + question["width"] - 60, question["y"] + question["height"] - 34)
        q.cmd("person", person, "level", "all")
        assert raw(f"click {share['cursor']} {at[0]} {at[1]}")["ok"]
        time.sleep(0.8)
        still = next(x for x in q.run("list")["widgets"] if x["id"] == one["id"])
        assert still["asks"] and "example.com" not in still["hosts"], still
        q.cmd("click", 1, *at)
        wait_for(lambda: not next(x for x in q.run("list")["widgets"] if x["id"] == one["id"])["asks"], "a person's yes to count")
        # Eight of its own, and no more.
        for _ in range(7):
            well("add", id="note")
        assert len(q.run("list")["widgets"]) == 9 and "8 widgets" in no("full", "add", id="note")
        q.s.alive()


def test_agents_led_astray():
    """A widget that an agent wrote is no way for it to where it may not go, or to what it may not use.
    (What it presses there is done by us, who may do everything.)"""
    with Session("agents-astray") as q:
        term = q.s.terminal(1, f"{q.dir}/typed")
        q.cmd("place", term["id"], 60, 80)
        share, well, no, raw = an_agent(q, "windows=own", "Robin")
        cid, me = share["cursor"], lambda: next(p for p in q.cmd("people")["people"] if p.get("cursor") == share["cursor"])
        q.cmd("person", me()["id"], "desktop", "HEADLESS-1", 2, "nothing")
        goes = """
export const widget = {name: "Goes", size: [300, 200], settings: {}};
export default function Goes() {
  const [did, setDid] = useStore("did", 0);
  return <Col p={16} gap={8}>
    <Box h={40} bg="fill" onClick={() => { goTo({ window: %d }); setDid((n) => n + 1); }}><Text>Window</Text></Box>
    <Box h={40} bg="fill" onClick={() => { goTo({ desktop: 2 }); setDid((n) => n + 1); }}><Text>Desktop</Text></Box>
    <Box h={40} bg="fill" onClick={() => { goTo({ desktop: 3 }); setDid((n) => n + 1); }}><Text>Open to it</Text></Box>
  </Col>;
}
""" % term["id"]
        one = well("new", source=goes)["widget"]
        q.cmd("place", one["window"], 900, 600)
        for n, y in enumerate((36, 84), 1):
            said = raw(f"click {cid} {900 + 100} {600 + y}")
            assert said["ok"], said
            wait_for(lambda: q.data(one["id"]).get("did") == n, "the press")
        time.sleep(0.5)
        assert me()["desktop"] == 1 and q.s.cursors()[cid]["focus"] != term["id"], me()
        raw(f"type {cid} rm\\n")
        time.sleep(0.3)
        assert not qoo_tests.read(f"{q.dir}/typed").strip(), "it typed in what is not its own"
        assert raw(f"click {cid} 1000 732")["ok"]
        wait_for(lambda: me()["desktop"] == 3, "it to go where it may")


def test_agents_at_home():
    """Lent on a desktop of somebody's own, an agent adds its widgets there and sees no others; lent
    elsewhere, it sees none of those."""
    with Session("agents-home") as q:
        alex = qoo_tests.Own(q.s, "Alex", "1600x900", home=True)
        out = q.run("add", "clock")["id"]
        share, well, no, raw = an_agent(q, f"screen=home:{alex.who}", "windows=all", "Robin")
        assert raw(f"widget-way {share['cursor']}")["place"] == {"home": f"person:{alex.who}"}
        note = well("add", id="note", store={"text": "At home"})["widget"]
        w = q.window(note["id"])
        assert w.get("home") == alex.who and w["output"] is None, w
        assert [x["id"] for x in well("list")["widgets"]] == [note["id"]]
        no("none", "read", id=out)
        wait_for(lambda: q.files(note["id"]) == ["home.json"], "it to be kept as one that is private")
        _, well2, no2, _ = an_agent(q, "windows=all", "Kim")
        assert [x["id"] for x in well2("list")["widgets"]] == [out]
        no2("none", "read", id=note["id"])


def test_agents_seen():
    """A widget knows what an agent says it is doing, where that is for whoever reads it there."""
    with Session("agents-seen") as q:
        share, well, no, raw = an_agent(q, "windows=all", "Robin @ there")
        source = """
export const widget = {name: "Sees", size: [300, 200], settings: {}};
export default function Sees() {
  const { people } = useQoo();
  const [seen, setSeen] = useStore("seen", null);
  const now = JSON.stringify(people.filter((p) => p.agent));
  useEffect(() => setSeen(now), [now]);
  return <Text>{now}</Text>;
}
"""
        id = q.source(source)
        q.kept(id)
        seen = lambda: (json.loads(q.data(id).get("seen") or "[]") or [{}])[0]
        wait_for(lambda: seen().get("name") == "Robin", seen)
        assert seen()["doing"] is None and seen()["paused"] is False
        assert raw(f"doing {share['cursor']} waiting May I ship it?")["ok"]
        wait_for(lambda: (seen().get("doing") or {}).get("state") == "waiting", seen)
        doing = seen()["doing"]
        assert doing["text"] == "May I ship it?" and abs(doing["since"] / 1000 - time.time()) < 20, doing
        q.cmd("share-pause", share["id"], "on")
        assert raw(f"doing {share['cursor']} idle")["ok"], "it can say that also when it is paused"
        wait_for(lambda: seen().get("paused") and seen()["doing"] == {**seen()["doing"], "state": "idle", "text": ""}, seen)
        q.cmd("share-pause", share["id"], "off")
        # It goes where not everybody may go: what it does there is not told here.
        q.cmd("desktop", share["cursor"], 2)
        raw(f"doing {share['cursor']} working On something quiet")
        wait_for(lambda: (seen().get("doing") or {}).get("text") == "On something quiet", seen)
        alex = q.cmd("cursor-new", "Alex")["cursor"]["id"]
        alex = next(p["id"] for p in q.cmd("people")["people"] if p.get("cursor") == alex)
        q.cmd("person", alex, "admin", "off")
        q.cmd("person", alex, "desktop", "HEADLESS-1", 2, "nothing")
        wait_for(lambda: seen().get("name") == "Robin" and seen()["doing"] is None, seen)


def test_own_screens():
    """Each at a screen of their own: what is asked for there comes up there, and all can use it at once."""
    with Session("own") as q:
        alex, robin = qoo_tests.Own(q.s, "Alex", "1600x900"), qoo_tests.Own(q.s, "Robin", "800x600")
        alex.cmd("click", *alex.item("desktop", 2))
        assert alex.desktop() == 2 and robin.desktop() == 1
        # The place to ask, for Alex alone, by the right button; what is made comes where that was.
        with open(q.answers + "/1", "w") as f:
            f.write(HEARS)
        alex.cmd("move", 1000, 500)
        q.cmd("button", alex.cursor, "right")
        list_ = wait_for(lambda: sheet(q.s, alex.cursor), "the list of apps")
        tile = next(t for t in list_["tiles"] if t["name"] == "Widgets")
        alex.cmd("click", tile["x"] + tile["width"] // 2, tile["y"] + 20)
        wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None), "the gallery")
        assert q.s.cursors()[alex.cursor]["focus"], "nobody can type in it"
        q.cmd("type", alex.cursor, text="something")
        q.cmd("key", alex.cursor, "Return")
        w = wait_for(lambda: q.run("list")["widgets"], "one to be made")[0]
        wait_for(lambda: chrome(q, w["id"]) == "trial", lambda: q.run("list"), timeout=8)
        wait_for(lambda: q.window(w["id"])["title"] == "Hears", lambda: q.window(w["id"]))
        n = q.window(w["id"])
        seen = [x["title"] for x in alex.see()["windows"]]
        assert n["desktop"] == 2 and "Hears" in seen and "Hears" not in [x["title"] for x in robin.see()["windows"]], (n, seen)
        assert abs(n["x"] + n["width"] / 2 - 1000) < 400 and abs(n["y"] + n["height"] / 2 - 500) < 300, n
        q.run("keep", w["id"])
        q.run("do", w["id"], "done")
        robin.cmd("click", *robin.item("desktop", 2))
        for one in (alex, robin, alex):
            one.cmd("click", *one.spot("Hears", 150, 36))
        wait_for(lambda: len(q.heard(w["id"], "click")) == 3, lambda: q.heard(w["id"]))
        assert [h[1] for h in q.heard(w["id"], "click")] == ["Alex", "Robin", "Alex"], q.heard(w["id"])
        assert all(abs(h[2] - 134) <= 1 for h in q.heard(w["id"], "click")), q.heard(w["id"])
        # Both type at the same time, each where they are.
        for one in (alex, robin):
            one.cmd("click", *one.spot("Hears", 100, 165))
        q.cmd("type", alex.cursor, text="from alex")
        q.cmd("type", robin.cursor, text="and robin ")
        wait_for(lambda: len(q.data(w["id"]).get("text", "")) == 19, lambda: q.data(w["id"]))
        # Taken by the empty part of it and carried, on a screen half as large.
        was = q.window(w["id"])
        robin.cmd("drag", *robin.spot("Hears", 150, 235), *robin.spot("Hears", 350, 135))
        now = q.window(w["id"])
        assert abs(now["x"] - was["x"] - 200) < 14 and abs(now["y"] - was["y"] + 100) < 14, (was, now)


def chrome(q, id):
    return next(w for w in q.run("list")["widgets"] if w["id"] == id)["state"]


def test_changes():
    """Changes one after the other: undone, put back, kept; earlier ones are there again; what was put in it stays."""
    with Session("changes") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        q.cmd("move", 1, *q.at(w, 150, 35))
        q.cmd("button", 1, "left", "click")
        wait_for(lambda: q.heard(id, "click"), "a press")

        def change(n, answer):
            with open(f"{q.answers}/{n}", "w") as f:
                f.write(answer)
            q.call(op="do", id=id, what="ask", args={"text": f"change {n}"})
            wait_for(lambda: chrome(q, id) in ("trial", "failed"), lambda: q.run("list"), timeout=8)
        source = lambda: q.call(op="source", id=id)["source"]
        change(1, "<<<<<<< FIND\n    <Box h={40}\n=======\n    <Box h={44}\n>>>>>>>")
        assert "h={44}" in source() and {**q.about(id)["trial"], "asked": 0} == {"base": 1, "before": None, "asked": 0}, q.about(id)
        change(2, "<<<<<<< FIND\n<Text>Press</Text>\n=======\n<Text>Push</Text>\n>>>>>>>")
        assert "Push" in source() and "h={44}" in source() and q.about(id)["version"] == 3
        ends = lambda: {h["text"]: h["end"] for h in q.run("history")["history"] if h.get("text", "").startswith("change")}
        q.call(op="do", id=id, what="version", args={"version": 2}) # (an earlier one is looked at, and back)
        q.call(op="do", id=id, what="undo")
        assert "Push" in source() and ends() == {"change 1": "trial", "change 2": "trial"}, ends()
        q.call(op="do", id=id, what="version", args={"version": 2})
        q.call(op="do", id=id, what="version", args={"version": 3})
        q.call(op="do", id=id, what="undo")
        assert "Press" in source() and "h={44}" in source() and chrome(q, id) == "trial"
        q.call(op="do", id=id, what="dismiss") # as it was when it was kept
        assert "h={40}" in source() and chrome(q, id) is None and not q.about(id)["trial"], q.about(id)
        # What does not run is put right, or never comes on the screen.
        change(3, "<<<<<<< FIND\n<Text>Press</Text>\n=======\n<Text>{nothing.there}</Text>\n>>>>>>>")
        assert chrome(q, id) == "failed" and "h={40}" in source(), (q.run("list"), source())
        q.call(op="do", id=id, what="dismiss")
        long_ = "\n".join(f"// {i} what is written here is long, and has \\t and \\\\ and é in it" for i in range(400))
        q.call(op="try", id=id, source=source() + long_)
        q.call(op="do", id=id, what="share-copy", by=1)
        wait_for(lambda: q.cmd("clip", 1).get("text") == source(), "all of a long one on the clipboard")
        assert len(source()) > 25000
        q.call(op="do", id=id, what="dismiss")
        with open(f"{q.answers}/6", "w") as f:
            f.write("<<<<<<< FIND\n{nothing.there}\n=======\nPut right\n>>>>>>>")
        change(5, "<<<<<<< FIND\n<Text>Press</Text>\n=======\n<Text>{nothing.there}</Text>\n>>>>>>>")
        assert "Put right" in source() and chrome(q, id) == "trial", source()
        q.call(op="do", id=id, what="keep")
        q.call(op="do", id=id, what="version", args={"version": 2})
        assert "h={44}" in source() and chrome(q, id) == "trial"
        q.call(op="do", id=id, what="keep")
        q.call(op="do", id=id, what="done")
        assert len(q.heard(id, "click")) == 1 and "h={44}" in source()
        # Kept for another time, and given away: what it is, and nothing that is in it.
        q.call(op="do", id=id, what="save")
        mine = [w for w in q.call(op="library")["widgets"] if w["mine"]]
        assert len(mine) == 1 and mine[0]["name"] == "Hears", mine
        assert not [f for f in os.listdir(os.path.dirname(mine[0]["file"])) if "data" in f], os.listdir(os.path.dirname(mine[0]["file"]))
        q.call(op="do", id=id, what="share-copy", by=1)
        time.sleep(0.2)
        assert q.cmd("clip", 1).get("text") == source(), q.cmd("clip", 1)
        # Pasted by somebody else, it is looked at before it is there.
        q.run("open", 1, "HEADLESS-1", 1, 300, 300)
        wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None), "the gallery")
        q.cmd("key", 1, "ctrl+v")
        q.cmd("key", 1, "Return")
        time.sleep(1)
        q.shot("brought")
        assert len(q.run("list")["widgets"]) == 1


def question(q, w=None):
    """The window that asks whether a widget may have something."""
    return next((x for x in q.cmd("windows")["windows"] if x["app_id"] == "qoo.widget.question"), None)


def answer(q, yes, by=1):
    # (It has to stay for long enough to be read. It goes, and comes again, when the widget is put elsewhere.)
    place = lambda: {k: w[k] for w in [question(q)] if w for k in ("id", "x", "y", "width", "height")}
    for _ in range(6):
        w = wait_for(place, "a question")
        time.sleep(1.2)
        if place() == w:
            break
    q.cmd("move", by, w["x"] + w["width"] - (45 if yes else 105), w["y"] + w["height"] - 26)
    q.cmd("button", by, "left", "click")


def asks(q, id):
    return [a["name"] for w in q.run("list")["widgets"] if w["id"] == id for a in w["asks"]]


READS = """
export const widget = {name: "Reads", size: [300, 200]};
export default function Reads() {
  const { data, error } = useFetch("http://127.0.0.1:%d/secret", { every: 60 });
  const [heard, setHeard] = useStore("heard", []);
  useEffect(() => { if (data || error) setHeard([["got", data?.n ?? error]]); }, [data, error]);
  return <Col p={16}><Text>{data ? data.n : error}</Text></Col>;
}
"""


def test_from_elsewhere():
    """One that somebody shared asks before it reads anything; none reads from the network at home."""
    import http.server
    import threading

    class Page(http.server.BaseHTTPRequestHandler):
        asked = []

        def do_GET(self):
            Page.asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"n": 7}')

        def log_message(self, *_): pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with Session("elsewhere") as q:
        id = q.source(READS % server.server_port)
        w = q.kept(id)
        wait_for(lambda: q.heard(id), "that it was refused")
        assert "not been allowed" in q.heard(id)[0][1] and not Page.asked, (q.heard(id), Page.asked)
        wait_for(lambda: question(q), lambda: q.run("list"))
        time.sleep(0.3)
        q.shot("question")
        # It is under the widget, goes where that goes, and is no part of it: another process.
        a = question(q)
        q.cmd("sheet", 1, "mine")
        assert [i for i in mine_rows(q.s, 1) if i.startswith("card-")] == [f"card-{w['id']}"], sheet(q.s) # (nor something that somebody has open)
        q.cmd("sheet", 1, "close")
        assert a["pid"] != w["pid"] and a["widget"] and a["y"] >= w["y"] + w["height"] and a["x"] == w["x"], (w, a)
        q.cmd("place", w["id"], 200, 500)
        wait_for(lambda: (a := question(q)) and a["x"] < 500 and (a["y"] >= 700 or a["x"] >= 500 or a["y"] <= 500 - a["height"]), lambda: question(q))
        # Who may only use the widget does not decide that.
        alex = q.s.new_cursor("Alex")
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == alex)
        q.cmd("person", person, "admin", "off")
        q.cmd("person", person, "window", w["id"], "use")
        wait_for(lambda: "limits=" in q.about(id)["kept"], lambda: q.about(id))
        q.cmd("place", w["id"], 240, 300)
        wait_for(lambda: (a := question(q)) and "limits=" in a["kept"] and a, lambda: question(q))
        time.sleep(0.3)
        answer(q, True, alex)
        time.sleep(0.5)
        assert asks(q, id) and not Page.asked, "somebody answered who may not"
        assert any("yours to decide" in n["summary"] for n in q.cmd("notifications")["notifications"]), q.cmd("notifications")
        answer(q, True)
        wait_for(lambda: q.heard(id) == [["got", 7]], lambda: q.heard(id))
        wait_for(lambda: not question(q), "the question to go")
        assert Page.asked == ["/secret"] and q.about(id)["home"] == ["127.0.0.1"], (Page.asked, q.about(id))


def test_sent_on():
    """An address that sends one on to another. What is there is for a widget that may ask both;
    that one has just had it is no way to it for another that may ask only the first."""
    import http.server
    import threading

    class Page(http.server.BaseHTTPRequestHandler):
        asked = []

        def do_GET(self):
            Page.asked.append((self.headers["Host"].split(":")[0], self.path))
            self.send_response(200 if self.path == "/there" else 302)
            if self.path != "/there":
                self.send_header("Location", f"http://localhost:{self.server.server_port}/there")
            self.end_headers()
            self.wfile.write(b'{"n": 7}' if self.path == "/there" else b"")

        def log_message(self, *_): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with Session("sent-on") as q:
        def reader():
            id = q.source(READS % server.server_port)
            q.kept(id)
            wait_for(lambda: asks(q, id) == ["host 127.0.0.1"] and question(q), lambda: q.about(id))
            time.sleep(0.5)
            answer(q, True)
            # (Not before it has been sent on does it know of the other.)
            wait_for(lambda: asks(q, id) == ["host localhost"], lambda: (q.heard(id), q.about(id)))
            time.sleep(0.5)
            return id
        one = reader()
        answer(q, True)
        wait_for(lambda: q.heard(one) == [["got", 7]], lambda: q.heard(one))
        two = reader()
        assert ["got", 7] not in q.heard(two), q.heard(two)
        answer(q, True)
        wait_for(lambda: q.heard(two) == [["got", 7]], lambda: q.heard(two))


KNOWS = """
export const widget = {name: "Knows", size: [300, 200]};
export default function Knows() {
  const { people, desktops, windows } = useQoo();
  const [seen, setSeen] = useStore("seen", null), [got, setGot] = useStore("got", []);
  const { error } = useFetch(windows.length ? "https://" + windows[0].title.toLowerCase().replace(/[^a-z]/g, "") + ".example.org/" : null, { every: 10 });
  useEffect(() => { if (people.length) setSeen({ people: people.map((p) => p.name), desktops: desktops.map((d) => [d.index, d.name, d.windows, d.here]), windows: windows.map((w) => w.title) }); }, [people, desktops, windows]);
  useEffect(() => { if (error) setGot((g) => [...g, error]); }, [error]);
  return <Text>{windows.length}</Text>;
}
"""


def test_knows():
    """What is open here, and who is here: told to one made here, asked for one that is not; and
    what is kept from somebody is told to none. With it, each address is asked for."""
    with Session("knows") as q:
        term = q.s.terminal(1, f"{q.dir}/typed")
        title = q.s.windows()[term["id"]]["title"]
        q.cmd("place", term["id"], 1100, 560) # (one that is covered does nothing)
        id = q.source(KNOWS)
        w = q.kept(id)
        seen = lambda: q.data(id).get("seen") or {}
        wait_for(lambda: seen().get("windows") == [title], lambda: (seen(), title))
        assert [d[0] for d in seen()["desktops"]] == [1, 2, 3, 4] and [d[3] for d in seen()["desktops"]] == [True, False, False, False], seen()
        # Its address was asked for, and before anybody was asked to look that name up.
        wait_for(lambda: q.data(id).get("got"), "an answer")
        assert "not been allowed" in q.data(id)["got"][0], q.data(id)
        assert q.about(id)["qoo"] is True and not q.about(id)["agreed"], q.about(id)
        name = asks(q, id)
        assert len(name) == 1 and name[0].endswith(".example.org"), name
        time.sleep(0.4)
        q.shot("knows")
        answer(q, False)
        wait_for(lambda: not question(q) and not asks(q, id), "that to be over")
        assert q.about(id)["refused"], q.about(id)
        # Somebody who may not see a window could read it here: it is not told any more. Nor who went.
        alex = q.s.new_cursor("Alex")
        wait_for(lambda: "Alex" in seen()["people"], seen)
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == alex)
        q.cmd("person", person, "admin", "off")
        q.cmd("person", person, "window", term["id"], "box")
        wait_for(lambda: seen()["windows"] == [], seen)
        q.cmd("person", person, "desktop", "HEADLESS-1", 2, "nothing")
        wait_for(lambda: [d[0] for d in seen()["desktops"]] == [1, 3, 4], seen)
        q.cmd("cursor-remove", alex)
        wait_for(lambda: "Alex" not in seen()["people"], seen)
        # One from somewhere else is told nothing before a yes, and it is said before it is added.
        with open(f"{q.dir}/other", "w") as f:
            f.write(KNOWS)
        q.run("remove", id)
        r = q.call(op="check", source=KNOWS)
        assert r["report"]["qoo"] is True, r
        q.run("open", 1, "HEADLESS-1", 1, 300, 300)
        wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None), "the gallery")
        time.sleep(0.3)
        q.cmd("clip", 1, "set", text=KNOWS)
        q.cmd("key", 1, "ctrl+v")
        time.sleep(0.5)
        q.cmd("key", 1, "Return")
        time.sleep(1.5)
        q.shot("brought")
        gallery = next(w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets")
        q.cmd("move", 1, gallery["x"] + 440, gallery["y"] + 397 + BAR)
        q.cmd("button", 1, "left", "click")
        id = wait_for(lambda: q.run("list")["widgets"], "it to be added")[0]["id"]
        assert q.about(id)["shared"] and q.about(id)["qoo"] is True and not q.about(id)["agreed"], q.about(id) # (its address is none that is known here)
        # (One of which that was not said: it is asked for, and told nothing until then.)
        about = {k: v for k, v in q.about(id).items() if k != "qoo"}
        q.stop()
        with open(f"{q.dir}/data/on/{id}/about.json", "w") as f:
            json.dump(about, f)
        os.unlink(f"{q.dir}/data/on/{id}/data.json") if os.path.exists(f"{q.dir}/data/on/{id}/data.json") else None
        q.serve()
        q.window(id)
        wait_for(lambda: asks(q, id) == ["qoo"], lambda: q.run("list"))
        wait_for(lambda: question(q), "a question")
        time.sleep(1)
        assert not q.data(id).get("seen"), q.data(id)
        q.shot("asks-qoo")
        answer(q, True)
        wait_for(lambda: "people" in (q.data(id).get("seen") or {}), lambda: q.data(id))


def test_page_asks():
    """HTML as a real page: only what it names is before it, and what is at home is asked for."""
    os.environ["QOO_WIDGETS_BROWSER"] = f"{HERE}/fake-browser"
    with Session("page-asks") as q:
        go = lambda html: q.source("""
export const widget = {name: "Shows", size: [300, 200]};
export default () => <Col><Button h={200} onClick={() => asPage(%s)}>Go</Button></Col>;
""" % json.dumps(html))

        def press(id):
            w = q.kept(id)
            q.cmd("move", 1, *q.at(w, 150, 100))
            q.cmd("button", 1, "left", "click")
        shown = lambda id: q.about(id).get("page")
        file = lambda id: open(f"{q.dir}/data/on/{id}/page.html").read()
        id = go('<p>Hello <a href="https://elsewhere.example/">there</a><script>fetch("//10.0.0.1/")</script>')
        press(id)
        wait_for(lambda: shown(id), "the page")
        told = lambda id: open(f"{q.dir}/data/on/{id}/browser/told").read().split("\n") # (what the browser was started with)
        wait_for(lambda: os.path.exists(f"{q.dir}/data/on/{id}/browser/told"), "a browser of its own")
        assert "--proxy-server=http://127.0.0.1:9" in told(id) and "--proxy-bypass-list=<-loopback>" in told(id), told(id)
        assert "default-src 'none'" in file(id) and "example" not in file(id).split("<title>")[0] and "10.0.0" not in file(id).split("<title>")[0], file(id)
        id = go('<img src="http://127.0.0.1:8080/x.png"><script src="https://cdn.example/a.js"></script>')
        press(id)
        wait_for(lambda: asks(q, id) == ["page"], lambda: q.run("list"))
        a = next(w for w in q.run("list")["widgets"] if w["id"] == id)["asks"][0]
        assert a["home"] == ["127.0.0.1"] and a["hosts"] == ["127.0.0.1", "cdn.example"], a
        assert not shown(id)
        time.sleep(0.3)
        q.shot("page-asks")
        answer(q, True)
        wait_for(lambda: shown(id), "the page, then")
        assert "img-src data: blob: http://127.0.0.1:8080 https://cdn.example;" in file(id), file(id)
        wait_for(lambda: os.path.exists(f"{q.dir}/data/on/{id}/browser/told"), "its browser")
        assert "--proxy-bypass-list=<-loopback>;127.0.0.1:8080;cdn.example:443" in told(id), told(id)


def test_broken_out():
    """A widget's process that is no longer ours, at the hub: it gets nothing by saying that somebody allowed it."""
    real = os.environ.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
    os.makedirs(OUT, exist_ok=True)
    os.environ["QOO_WIDGET_BIN"] = os.path.join(OUT, "broken-widget")
    with open(os.environ["QOO_WIDGET_BIN"], "w") as f: # (it is given nothing of what is around it)
        f.write(f'#!/bin/sh\nQOO_WIDGET_REAL="{real}" exec python3 "{HERE}/raw.py" "$@"\n')
    os.chmod(f.name, 0o755)
    with Session("broken") as q:
        id = q.source(HEARS)
        w = q.window(id="raw")
        q.run("keep", id)
        q.run("do", id, "done")
        with_ = q.about(id)
        q.call(op="do", id=id, what="set", args={"key": "a", "value": 1})
        about = q.about(id)
        about["shared"] = True
        q.stop()
        with open(f"{q.dir}/data/on/{id}/about.json", "w") as f: # (as one that somebody shared)
            json.dump(about, f)
        q.serve()
        wait_for(lambda: asks(q, id) == ["host evil.example"], lambda: q.run("list"))
        w = q.window(id="raw")
        n = len(q.run("list")["widgets"])
        q.cmd("move", 1, *q.at(w, 100, 100))
        q.cmd("button", 1, "left", "click")
        wait_for(lambda: q.data(id).get("pressed"), "that it was pressed")
        time.sleep(1)
        now = q.about(id)
        assert not now["agreed"] and not now.get("home") and asks(q, id) == ["host evil.example"], (now, asks(q, id))
        # (To duplicate it is for it to ask: once for a press, and not two hundred times.)
        assert len(q.run("list")["widgets"]) == n + 1, q.run("list")
        q.run("remove", next(w["id"] for w in q.run("list")["widgets"] if w["id"] != id))
        answer(q, True) # (somebody can, in the window that is ours)
        wait_for(lambda: q.about(id)["agreed"] == ["evil.example"], lambda: q.about(id))


def test_why_it_ended():
    """One that ends without having been told to leaves a number that says why: that is in the log, and nothing else is."""
    own = os.environ.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
    with Session("why") as q:
        door = q.cmd("widget-door")["path"]

        def starts(ticket=None):
            ours, theirs = socket.socketpair()
            kept = "ticket=" + (ticket or q.cmd("widget-door", text="near=1\n")["ticket"])
            env = {**os.environ, **q.env, "WAYLAND_DISPLAY": door, "QOO_WIDGET_ID": "why", "QOO_WIDGET_KEPT": kept, "QOO_WIDGETS_JS": os.path.join(FROM, "js")}
            process = subprocess.Popen([own, "--hub", str(theirs.fileno()), "--size", "200x100"], env=env, pass_fds=[theirs.fileno()], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            theirs.close()
            return process, ours

        def there():
            process, ours = starts()
            shows = b'export const widget = {name: "Why"}; export default () => <Text>Here</Text>;'
            ours.sendall(b'S{"store": {}, "settings": {}}\nL %d\n%s' % (len(shows), shows))
            wait_for(lambda: any(w["app_id"] == "qoo.widget.why" for w in q.cmd("windows")["windows"]), lambda: (process.poll(), process.poll() is not None and process.stderr.read(), q.cmd("windows")["windows"]))
            return process, ours
        process, ours = there() # told to go
        ours.sendall(b"Q\n")
        assert (process.wait(10), process.stderr.read()) == (0, "")
        process, ours = there() # left alone by the hub
        ours.close()
        assert (process.wait(10), process.stderr.read()) == (6, "")
        process, ours = starts("0" * 32) # shown out by qoo
        said = process.communicate(timeout=10)[1]
        assert process.returncode == 5 and "qoo has shown it out: qoo_widget" in said, (process.returncode, said)


def test_broken_out_in_qoo():
    """The same at qoo: one surface, of a size, a widget and nothing else; and gone when it is told to go."""
    sys.path.insert(0, HERE)
    from raw import Raw, Gone
    with Session("raw") as q:
        door = q.cmd("widget-door")["path"]
        ticket = lambda kept: "ticket=" + q.cmd("widget-door", text=kept)["ticket"]
        its = lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widget.raw"), None)
        gone = lambda: wait_for(lambda: not its(), its, timeout=5)

        come = lambda said="near=1\n", **kw: Raw(door, ticket(said), **kw)

        def refused(what, come=come):
            try:
                r = come()
                what(r)
                why = r.gone(2)
            except Gone as e:
                why = [x[1] for x in e.args[0] if x[0] == "error"]
            assert why, "that was let through"
            gone()
            return why[0]
        # Without a ticket it does not come in, nor with one that is not good, nor a second time.
        nothing, once = lambda r: None, ticket("near=1\n")
        assert "has a ticket" in refused(nothing, lambda: Raw(door))
        assert "not good" in refused(nothing, lambda: Raw(door, "x=10\ny=20"))
        assert "not good" in refused(nothing, lambda: Raw(door, "ticket=" + "0" * 32))
        r = Raw(door, once)
        wait_for(its, "it")
        assert "not good" in refused(nothing, lambda: Raw(door, once)) if r.s.close() is None and gone() else 0
        assert "not good" in refused(nothing, lambda: come(before=lambda r: r.said(r.widget, 1, "s", "x=10\ny=20")))
        # What somebody may not do with it stays so, also when it closes its window and shows it again.
        alex = q.s.new_cursor("Alex")
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == alex)
        q.cmd("person", person, "admin", "off")
        r = come("x=10\ny=20\n")
        w = wait_for(its, "it")
        assert w["widget"] and not w["on_top"] and (w["x"], w["y"]) == (10, 20), w
        q.cmd("person", person, "window", w["id"], "see")
        limits = [l for l in its()["kept"].split("\n") if l.startswith("limits=")]
        assert limits, its()
        r.said(r.surface, 1, "uii", 0, 0, 0)
        r.said(r.surface, 6, "")
        gone()
        r.take(0.2)
        r.heard = [e for e in r.heard if e[0] != "xdg"]
        r.said(r.toplevel, 3, "s", "qoo.widget.raw")
        r.said(r.surface, 6, "")
        r.draw((300, 200), r.wait(lambda: r.event("xdg", 0)))
        assert limits[0] in wait_for(its, lambda: f"it again: {[e for e in r.heard if e[0] != 'wl_shm']}")["kept"].split("\n"), its()
        w = its()
        # Nor go over the whole screen, whatever it asks.
        r.said(r.toplevel, 11, "u", 0)
        r.said(r.toplevel, 9, "")
        time.sleep(0.2)
        w = its()
        assert not w["fullscreen"] and w["tile"] == "none" and w["width"] == 300, w
        # Above, once whoever runs it says so: but not nearly as large as the screen.
        q.cmd("widget", w["id"], "above", "on")
        assert its()["on_top"]
        r.draw((300, 620))
        wait_for(lambda: not its()["on_top"], its)
        r.draw((300, 200))
        wait_for(lambda: its()["on_top"], its)
        q.cmd("widget", w["id"], "above", "off")
        assert not its()["on_top"]
        r.s.close()
        gone()
        r = Raw(door, ticket("above=1\nx=40\ny=40\n"))
        assert wait_for(its, "it")["on_top"] and "\ntop=1" not in its()["kept"] and "above" not in its()["kept"] and its()["x"] == 40, its()
        r.s.close()
        gone()
        r = Raw(door, ticket("kind=window\nby=1\n"), before=lambda r: r.said(r.toplevel, 11, "u", 0))
        w = wait_for(its, "it")
        assert not w.get("widget") and not w["fullscreen"], w
        r.s.close()
        gone()
        # One surface; a picture of a size; and no window that is no widget.
        assert "one surface" in refused(lambda r: r.said(r.compositor, 0, "u", r.new("second")))
        assert "large" in refused(lambda r: r.draw((5000, 20)))
        assert "large" in refused(lambda r: r.draw((4096, 4097)))
        r = come()
        assert "wl_subcompositor" not in r.globals
        r.s.close()
        gone()
        # `remove`, and what it can do about it.
        for how in ("nothing", "no widget any more", "another"):
            r = come()
            w = wait_for(its, "it")
            began = time.monotonic()
            q.cmd("close", w["id"])
            assert r.wait(lambda: r.event("widget", 9)), "it was not told"
            if how == "no widget any more":
                r.said(r.widget, 0, "")
                assert "still there" in r.gone(1)[0]
            elif how == "another":
                for o in (r.toplevel, r.xdg):
                    if o == r.toplevel:
                        r.said(r.surface, 1, "uii", 0, 0, 0)
                        r.said(r.surface, 6, "")
                        r.said(r.widget, 0, "")
                    r.said(o, 0, "")
                r.said(r.surface, 0, "")
                gone()
                try:
                    r.show(ticket("near=1\n"))
                    why = r.gone(1)
                except Gone as e:
                    why = [x[1] for x in e.args[0] if x[0] == "error"]
                assert why and "one window" in why[0], why
            else:
                assert r.gone(5) is not None, "it stays"
            assert time.monotonic() - began < 4.5
            gone()
        # What somebody has copied is read when they paste, and not because they pressed something.
        r = come()
        w = wait_for(its, "it")
        q.cmd("clip", 1, "set", text="a secret")
        q.cmd("move", 1, w["x"] + 50, w["y"] + 50)
        q.cmd("button", 1, "left", "click")
        q.cmd("key", 1, "a")
        r.wait(lambda: r.event("widget", 7))
        r.said(r.widget, 9, "u", 1)
        r.take(0.3)
        r.take(0.3)
        assert not r.event("widget", 10), "it read what was copied"
        r.said(r.widget, 6, "s", "look=Have a look")
        r.take(0.2)
        q.cmd("sheet", 1, "window", w["id"])
        click_row(q.s, "do-look")
        r.wait(lambda: r.event("widget", 9))
        r.said(r.widget, 9, "u", 1)
        r.take(0.3)
        assert not r.event("widget", 10), "it read what was copied, for something chosen from its menu"
        q.cmd("move", 1, w["x"] + 50, w["y"] + 50)
        q.cmd("button", 1, "left", "click")
        r.take(0.2)
        r.heard = [e for e in r.heard if e[:2] != ("widget", 7)]
        q.cmd("key", 1, "ctrl+v")
        r.wait(lambda: r.event("widget", 7))
        r.said(r.widget, 9, "u", 1)
        r.wait(lambda: r.event("widget", 10))
        assert os.pread(r.fds[-1], 100, 0) == b"a secret"
        r.said(r.widget, 9, "u", 1)
        r.take(0.3)
        assert not r.event("widget", 10), "it read it a second time"


def test_read_first():
    """A yes counts once the question could be read: not the second half of a double click, nor one of many
    presses in something else. And what is asked can be read, whatever the widget is called."""
    with Session("read") as q:
        with_ = lambda name, hosts: q.source("""
export const widget = {name: "%s", size: [300, 200]};
export default () => { %s; return <Text>a</Text>; }
""" % (name, "; ".join(f'useFetch("http://{h}/")' for h in hosts)))
        id = with_("Asks", ["127.0.0.1", "127.0.0.2", "127.0.0.3"])
        q.kept(id)
        wait_for(lambda: len(asks(q, id)) == 3, lambda: asks(q, id))
        def under():
            """What was under the widget has gone, and it is where that was."""
            w, its = question(q), q.window(id)
            return w if w and w["y"] == its["y"] + its["height"] + 16 else None
        w = wait_for(under, lambda: (question(q), q.window(id)))
        q.cmd("move", 1, w["x"] + w["width"] - 45, w["y"] + w["height"] - 26)
        # Somebody who goes on pressing says nothing with that, however long.
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            q.cmd("button", 1, "left", "click")
            time.sleep(0.15)
        assert len(asks(q, id)) == 3, asks(q, id)
        q.shot("too-soon")
        time.sleep(1.2)
        q.shot("read")
        for _ in range(2):
            q.cmd("button", 1, "left", "click")
            time.sleep(0.08)
        time.sleep(0.5)
        assert len(asks(q, id)) == 2, asks(q, id)
        assert len(q.about(id)["home"]) == 1, q.about(id)
        q.run("remove", id)
        # A name that would push it out of sight, or turn it around.
        id = with_("Clock \\u202e\u202e" + "very " * 200 + "long", ["a" * 60 + "." + "b" * 60 + ".evil.example"])
        q.kept(id)
        about = {**q.about(id), "shared": True}
        q.stop()
        with open(f"{q.dir}/data/on/{id}/about.json", "w") as f:
            json.dump(about, f)
        q.serve()
        q.window(id)
        assert len(q.about(id)["name"]) <= 40 and "\u202e" not in q.about(id)["name"], q.about(id)
        w = wait_for(lambda: question(q), "a question")
        time.sleep(0.3)
        q.shot("long")


def test_no_room():
    """There are so many widgets and no more, and somebody is told."""
    os.environ["QOO_WIDGETS_MOST"] = "2"
    with Session("room") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        q.run("add", "clock")
        r = q.call(op="add", id="todo", by=1)
        assert not r["ok"] and "take one away" in r["error"], r
        q.cmd("sheet", 1, "window", w["id"])
        click_row(q.s, "do-duplicate")
        wait_for(lambda: any("no room" in n["summary"] for n in q.cmd("notifications")["notifications"]), lambda: q.cmd("notifications"))
        assert len(q.run("list")["widgets"]) == 2


def test_which_computer():
    """What one learns of this computer: nothing while it is looked at, and never its name if it was shared."""
    import socket as sockets
    source = """
export const widget = {name: "Computer", size: [300, 200]};
export default function Computer() { const s = useSystem(), [host, setHost] = useStore("host", null); useEffect(() => { if (s) setHost(s.host); }, [s?.host]); if (s && s.host !== "This computer" && %s) throw new Error("it knows"); return <Text>{s?.host}</Text>; }
"""
    with Session("computer") as q:
        r = q.call(op="check", source=source % "true")
        assert r["ok"], r
        id = q.source(source % "false")
        q.kept(id)
        wait_for(lambda: q.data(id).get("host") == sockets.gethostname(), lambda: q.data(id))
        about = {**q.about(id), "shared": True}
        q.stop()
        with open(f"{q.dir}/data/on/{id}/about.json", "w") as f:
            json.dump(about, f)
        q.serve()
        q.window(id)
        wait_for(lambda: q.data(id).get("host") == "This computer", lambda: q.data(id))


def test_in_time():
    """While something moves all the time, where it is is told now and then; and what a widget has to say
    to everybody comes one at a time, under its name."""
    with Session("time") as q:
        id = q.source("""
export const widget = {name: "Shouts", size: [300, 200]};
export default function Shouts() { useEffect(() => { for (let i = 0; i < 20; i++) notify("qoo: number " + i, "Your screen is locked"); }, []); return <Text>a</Text>; }
""")
        w = q.kept(id)
        said = [n["summary"] for n in q.cmd("notifications")["notifications"]]
        assert len(said) == 1 and said[0].startswith("Shouts: qoo: number"), said
        time.sleep(0.6)
        before, end, moved = q.about(id)["kept"], time.monotonic() + 3, False
        while time.monotonic() < end and not moved:
            for x in range(100, 140, 10):
                q.cmd("place", w["id"], x, 300)
                time.sleep(0.05)
            moved = q.about(id)["kept"] != before
        assert moved, "it was not told in 3 seconds"


def test_too_much():
    """One that the kernel stops, for want of memory, is started three times and no more, and says why;
    another version of it runs."""
    with Session("much") as q:
        source = """
export const widget = {name: "Starts", size: [300, 200]};
export default function Starts() { const [n, setN] = useStore("starts", 0); useEffect(() => setN((n) => n + 1), []); return <Text>{n}</Text>; }
"""
        id = q.source(source)
        q.kept(id)
        first = q.data(id).get("starts", 0)
        for n in range(3):
            wait_for(lambda: q.data(id).get("starts") == max(first, 1) + n, lambda: (n, q.data(id)))
            os.kill(q.window(id)["pid"], 9)
            time.sleep(0.2)
        wait_for(lambda: chrome(q, id) == "broken", lambda: q.run("list"))
        assert "memory" in q.run("list")["widgets"][0]["why"], q.run("list")
        pid = q.window(id)["pid"]
        time.sleep(2)
        assert q.data(id)["starts"] == max(first, 1) + 2 and q.window(id)["pid"] == pid, q.data(id)
        q.shot("too-much")
        r = q.call(op="try", id=id, source=source.replace("{n}<", "{n} times<"))
        assert r["ok"], r
        wait_for(lambda: q.data(id)["starts"] == max(first, 1) + 3, lambda: q.data(id))


def test_who_may_ask():
    """Having something made can be for admins only: it is on the account of whoever runs qoo."""
    with Session("who") as q:
        id = q.source(HEARS)
        q.kept(id)
        alex = q.s.new_cursor("Alex")
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == alex)
        q.cmd("person", person, "admin", "off")
        with open(q.answers + "/1", "w") as f:
            f.write(HEARS.replace("Press", "Push"))
        q.cmd("set", "widgets_ask", "admins")
        q.call(op="do", id=id, what="ask", by=alex, args={"text": "another word"})
        assert chrome(q, id) == "said" and not os.path.exists(q.answers + "/asked1"), q.run("list")
        q.cmd("set", "widgets_ask", "everybody")
        q.call(op="do", id=id, what="ask", by=alex, args={"text": "another word"})
        assert chrome(q, id) == "trial", q.run("list")


def test_asked_for():
    """The gallery, a request, the trial, a change, and what is kept of it."""
    with Session("asked") as q:
        with open(q.answers + "/1", "w") as f:
            f.write(HEARS)
        q.run("open", 1, "HEADLESS-1", 1, 300, 300)
        gallery = wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None), "the gallery")
        assert q.s.cursors()[1]["focus"] == gallery["id"] and not gallery.get("widget"), gallery
        q.cmd("type", 1, text="something that hears") # (at once, as people do)
        q.cmd("key", 1, "Return")
        w = wait_for(lambda: q.run("list")["widgets"], "one to be made")[0]
        wait_for(lambda: q.run("list")["widgets"][0]["state"] == "trial", lambda: q.run("list"), timeout=12)
        q.shot("asked")
        n = q.window(w["id"])
        assert n["on_top"] and q.about(w["id"])["trial"], (n, q.about(w["id"]))


def test_trial_touch():
    """A trial leaves the widget usable, with 44-point buttons only for somebody using touch."""
    for size, touch in (("750x390@3", True), ("820x1180", True), ("820x1180", False)):
        points = size.split("@")[0]
        width, height = map(int, points.split("x"))
        with Session("trial-touch", env={"QOO_HEADLESS_SIZE": points}) as q:
            alex = Own(q.s, "Alex", size, touch=touch)
            alex.cmd("move", width // 2, height // 2)
            put(q.answers + "/1", HEARS.replace("300, 260", "344, 178").replace("h={80}", "h={20}"))
            id = q.call(op="ask", text="Something to press", by=alex.cursor)["id"]
            wait_for(lambda: chrome(q, id) == "trial", lambda: q.run("list"), timeout=12)
            wait_for(lambda: q.window(id)["title"] == "Hears", "the trial")
            def fits(below):
                w = wait_for(lambda: (w := q.window(id))["height"] == 178 + below and w, lambda: q.window(id))
                assert w["width"] == 344 and w["y"] >= 34 and w["y"] + w["height"] <= height, w

            def click(x, y):
                alex.cmd("click", *alex.spot("Hears", x, y))

            fits(64 if touch else 52)
            click(40, 30)
            wait_for(lambda: q.heard(id, "click"), "the widget itself")
            # Near the top of Change, the bottom of Back and the bottom of Keep it.
            click(132, -49 if touch else -22)
            fits(116 if touch else 100)
            click(35, -8 if touch else -22)
            fits(64 if touch else 52)
            click(45, -8 if touch else -22)
            wait_for(lambda: chrome(q, id) == "kept", lambda: q.run("list"))


def test_moves_under_the_pointer():
    """One that needs more room moves up, and what is pressed then is what is under the pointer by now."""
    with Session("under") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        q.cmd("place", w["id"], 300, 900 - w["height"] - 6)
        w = q.window(id)
        q.cmd("move", 1, *q.at(w, 150, 35))
        q.cmd("button", 1, "left", "click")
        wait_for(lambda: len(q.heard(id, "click")) == 1, "a press")
        q.call(op="do", id=id, what="share")
        up = w["y"] - wait_for(lambda: (n := q.window(id))["y"] < w["y"] and n, "it to move up")["y"]
        assert 40 < up < 105, up # (what is there now is what can be drawn on)
        time.sleep(0.3)
        q.cmd("button", 1, "left", "down")
        wait_for(lambda: q.heard(id, "drag"), lambda: (up, q.heard(id)))
        q.cmd("button", 1, "left", "up")
        assert len(q.heard(id, "click")) == 1
        q.shot("aside")
        q.call(op="do", id=id, what="done") # and it is where it was put
        wait_for(lambda: (q.window(id)["x"], q.window(id)["y"]) == (w["x"], w["y"]), lambda: (q.window(id), w))
        q.call(op="do", id=id, what="share")
        wait_for(lambda: q.window(id)["y"] < w["y"], "it to move up again")
        q.cmd("place", w["id"], 500, 300) # (put somewhere else, it stays there)
        q.call(op="do", id=id, what="done")
        wait_for(lambda: q.window(id)["height"] == w["height"], "that to go")
        time.sleep(0.2)
        assert (q.window(id)["x"], q.window(id)["y"]) == (500, 300), q.window(id)


def test_locked():
    """While the screen is locked nothing comes to a widget; and one is not typed in by coming to its desktop."""
    with Session("locked", env={"QOO_LOCK_PASSWORD": "open sesame"}) as q:
        id = q.source(HEARS)
        w = q.kept(id)
        text = lambda: q.data(id).get("text", "")
        two = q.s.new_cursor("Alex")
        q.cmd("move", two, *q.at(w, 60, 90))
        q.cmd("button", two, "left", "down")
        q.cmd("move", two, *q.at(w, 80, 90))
        q.cmd("move", 1, *q.at(w, 60, 162))
        q.cmd("button", 1, "left", "click")
        q.cmd("type", 1, text="before")
        wait_for(lambda: text() == "before", text)
        q.cmd("lock")
        wait_for(lambda: q.heard(id, "drag")[-1][2:] == ["end", 20, True], lambda: q.heard(id, "drag"))
        q.cmd("button", two, "left", "up") # (they let go while it is locked: that is no press later on)
        q.cmd("type", 1, text="open sesame")
        q.cmd("key", 1, "Return")
        wait_for(lambda: not q.cmd("locked")["locked"], "it to be open")
        q.cmd("type", 1, text=" after")
        wait_for(lambda: text() == "before after", text)
        assert not q.heard(id, "enter"), q.heard(id)
        # Who is no administrator adds one from a desktop's menu, like anybody.
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == two)
        q.cmd("person", person, "admin", "off")
        q.cmd("sheet", two, "desktop", "HEADLESS-1", 2)
        q.shot("add")
        click_row(q.s, "widget-add", two)
        wait_for(lambda: next((w for w in q.cmd("windows")["windows"] if w["app_id"] == "qoo.widgets"), None), "the gallery")
        q.cmd("key", two, "Escape")
        # Nobody types in one because it is all there is on the desktop they came to.
        q.cmd("send", w["id"], "desktop", 3)
        q.cmd("move", 1, 20, 500)
        q.cmd("desktop", 1, 3)
        time.sleep(0.3)
        assert q.s.cursors()[1]["focus"] != w["id"], q.s.cursors()[1]


def test_net():
    """What comes from out there: too much of it, too slowly, or from somewhere else than it said."""
    import gzip
    import http.server
    import threading
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import net

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path == "/much":
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            if self.path == "/much":
                self.wfile.write(gzip.compress(bytes(400 << 20), 1))
            for _ in range(100 if self.path == "/slow" else 0):
                self.wfile.write(b"a")
                self.wfile.flush()
                time.sleep(0.4)

        def log_message(self, *_): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    server.daemon_threads, server.handle_error = True, lambda *_: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{server.server_port}"
    # Whether a name may be asked for is known before it is looked up.
    import socket as sockets
    looked, was = [], sockets.getaddrinfo
    sockets.getaddrinfo = lambda *a, **kw: looked.append(a[0]) or was(*a, **kw)
    try:
        net.fetch("http://words.example.org/", lambda host, home: home is not None)
        raise AssertionError("it was fetched")
    except net.NotAllowed as e:
        assert not looked and e.host == "words.example.org" and not e.at_home, looked
    finally:
        sockets.getaddrinfo = was
    assert all(map(net.named_home, ("localhost", "nas", "printer.local", "10.0.0.1", "::1", ".".join(("100", "100", "1", "1"))))) and not net.named_home("example.org")

    def refused(what, **kw):
        began = time.monotonic()
        try:
            net.fetch(at + what, lambda host, home: True, **kw)
        except net.Refused as e:
            return str(e), time.monotonic() - began
        raise AssertionError(what)
    assert "large" in refused("/much")[0]
    why, took = refused("/slow", timeout=1)
    assert took < 6, (why, took)
    try:
        net.fetch(at, lambda host, home: not home)
        raise AssertionError("that is at home")
    except net.NotAllowed as e:
        assert e.host == "127.0.0.1" and e.at_home
    # A name that meant something out there a moment ago, and is said to be out there still.
    was, net.addresses = net.addresses, lambda host, port: (was(host, port)[0], False)
    assert "OSError" in refused("/")[0]
    net.addresses = was


def test_goes_on():
    """What was put in it is there after a change, a change put back, an earlier version and a quick end."""
    with Session("goeson") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        click = lambda: q.cmd("button", 1, "left", "click")
        q.cmd("move", 1, *q.at(w, 150, 35))
        click()
        wait_for(lambda: len(q.heard(id, "click")) == 1, "a press")
        with open(f"{q.answers}/1", "w") as f:
            f.write("<<<<<<< FIND\n    <Box h={40}\n=======\n    <Box h={44}\n>>>>>>>")
        q.call(op="do", id=id, what="ask", args={"text": "change"})
        wait_for(lambda: chrome(q, id) == "trial", lambda: q.run("list"), timeout=8)
        click()
        wait_for(lambda: len(q.heard(id, "click")) == 2, lambda: q.heard(id, "click"))
        click() # (and put back before it has said that)
        q.call(op="do", id=id, what="dismiss")
        time.sleep(0.4)
        click()
        wait_for(lambda: len(q.heard(id, "click")) == 4, lambda: q.heard(id, "click"))
        q.call(op="do", id=id, what="version", args={"version": 2})
        time.sleep(0.3)
        click()
        wait_for(lambda: len(q.heard(id, "click")) == 5, lambda: q.heard(id, "click"))
        assert {k: q.about(id)["trial"][k] for k in ("base", "before")} == {"base": 1, "before": None}, q.about(id)["trial"]
        q.call(op="do", id=id, what="keep")
        click() # (and at once it ends)
        q.call(op="quit")
        q.hub.wait(5)
        with open(os.path.join(q.dir, "data", "on", id, "data.json")) as f:
            assert len([h for h in json.load(f)["heard"] if h[0] == "click"]) == 6


def test_busy_widget():
    """A busy widget gets time on the processor to answer, even under heavy load."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import Mock
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import hub

    async def run():
        w = hub.Widget(None, SimpleNamespace(id="busy", about={}, data={}))
        w.process, w.send = Mock(), Mock()

        def sample(runnable=True, spent=0.25):
            w.watch(w.spent + spent, runnable, 1)

        for _ in range(6):
            sample(False)  # sleeps between short jobs
            sample(spent=0)  # ready but given no processor time
        w.send.assert_not_called()
        for _ in range(3):
            sample()
            w.send.assert_not_called()
            sample()
            w.send.assert_called_once_with("P")
            sample()
            sample()
            await w.reported({"op": "pong"})
            w.send.reset_mock()
        for _ in range(10):
            sample(spent=0.05)
        w.send.assert_called_once_with("P")
        w.process.kill.assert_not_called()
        await w.reported({"op": "pong"})
        w.send.reset_mock()

        # Going to sleep cancels even a nearly expired ping.
        for _ in range(4):
            sample(spent=1)
        sample(False)
        w.send.assert_called_once_with("P")
        w.send.reset_mock()
        sample()
        sample()
        w.send.assert_called_once_with("P")
        for _ in range(9):
            sample()
        w.process.kill.assert_not_called()  # 2.25 processor seconds since the ping
        sample()
        w.process.kill.assert_called_once_with()
        assert w.resting and "end" in w.resting

    asyncio.run(run())


def test_stands_firm():
    """What a widget's script can try: lines of its own, never coming to an end, odd numbers, much of everything."""
    with Session("firm") as q:
        head = 'export const widget = {name: "%s", size: [300, 200]};\n'
        forged = head % "Forges" + """
JSON.stringify = () => 'x\\nw 1 {"op":"store","key":"forged","value":1}\\nw 1 {"op":"open","url":"https://example.org"}';
notify("a");
export default function A() { const [n, setN] = useStore("own", 0); useEffect(() => setN(1), []); return <Text font="toString" size={NaN} weight={1e99}>a</Text>; }
"""
        id = q.source(forged)
        wait_for(lambda: q.call(op="source", id=id)["data"].get("own") == 1, lambda: q.call(op="source", id=id))
        assert "forged" not in q.call(op="source", id=id)["data"]
        assert not [w for w in q.cmd("windows")["windows"] if not str(w["app_id"]).startswith("qoo.widget")]
        # Its data is more than a program can be given on its command line; and half a letter is kept.
        much = head % "Much" + """
export default function A() { const [d, set] = useStore("d", null); useEffect(() => { if (!d) set("x".repeat(400000) + "\\u{1F600}".slice(0, 1)); }, []); return <Text>{d ? d.length : 0}</Text>; }
"""
        id = q.source(much)
        path = os.path.join(q.dir, "data", "on", id, "data.json")
        wait_for(lambda: os.path.exists(path) and os.path.getsize(path) > 400000, "that to be kept")
        r = q.call(op="try", id=id, source=much + "// again")
        assert r["ok"], r
        # The name of an icon that is no text at all: it is said where that is.
        r = q.call(op="try", id=id, source=head % "Icon" + """
export default function A() { return <Game of={useGame({open: true})} back={(c, g) => g.icon(c, Symbol("x"), 50, 50, 20, "white")} />; }
""")
        assert not r["ok"] and "symbol" in r["error"] and "widget.jsx:3" in r["error"], r
        # A picture that would take minutes; a script that never ends where nobody looks for it.
        slow = head % "Slow" + """
export default function A() {
  const [n, set] = useState(0);
  useEffect(() => { setTimeout(() => set(1), 1500); }, []);
  return <Canvas w={300} h={200} draw={(c) => { if (n) { c.globalAlpha = 0.01; for (let i = 0; i < 200000; i++) c.fillRect(0, 0, 300, 200); } }} />;
}
"""
        id = q.source(slow)
        wait_for(lambda: chrome(q, id) == "broken", lambda: q.run("list"), timeout=25)
        assert "end" in next(w for w in q.run("list")["widgets"] if w["id"] == id)["why"]
        q.kept(id)
        stuck = head % "Stuck" + """
export default function A() { useEffect(() => { setInterval(() => {}, 1000); setTimeout(() => { Math.min = () => { for (;;); }; }, 1200); }, []); return <Text>a</Text>; }
"""
        id = q.source(stuck)
        q.kept(id)
        wait_for(lambda: chrome(q, id) == "broken", lambda: q.run("list"), timeout=12)
        # Sizes and numbers that are none.
        for size in ("[1e9, NaN]", "[-5, 0]", "['a', {}]", "{}"):
            r = q.call(op="try", source='export const widget = {name: "Odd", size: %s, settings: 3};\nexport default () => <Col gap={NaN} w={-1e30}><Text lines={1e30}>a</Text><Canvas w={1e9} h={-3} draw={(c) => { c.font = "1e30px x"; c.fillText("a", 0, 0); c.setLineDash([1e-30, NaN]); c.stroke(); }} /></Col>;' % size)
            assert r["ok"] or r["error"], r
        assert len(q.run("list")["widgets"]) >= 4 and q.hub.poll() is None


def hub_alone(run, people, **env):
    """The program that runs the widgets, by itself: `run(hub, h)` with qoo's part of it said here (`people`: who is there)."""
    import asyncio
    import tempfile
    from unittest.mock import AsyncMock, patch
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"QOO_WIDGETS_DATA": folder + "/data", "XDG_RUNTIME_DIR": folder, "QOO_SOCKET": folder + "/none", "QOO_WIDGETS_MAKER": f"{HERE}/fake-maker",
                                                                          "QOO_FAKE_ANSWERS": folder, "HOME": folder, "PATH": f"{FROM}:{os.environ['PATH']}", **env}):
        from hub import hub

        async def all_():
            h = hub.Hub()
            h.qoo.cmd = AsyncMock(side_effect=lambda what, *_, **__: {"ok": True, "people": people} if what == "people" else {"ok": True})
            h.hear_of = lambda g: None
            await run(hub, h)
        asyncio.run(all_())


def somebody(n, name=None, **more):
    return {"id": n, "cursor": n, "name": name or str(n), **({"known": True} if name else {}), "here": True, **more}


def page_of_one(q, id):
    """"Name and picture…" in its menu; gives how to press something on that page."""
    q.cmd("sheet", 1, "window", q.window(id)["id"])
    click_row(q.s, "do-name")
    w = wait_for(lambda: q.window_of("qoo.widgets"), "the page")
    gallery_shows(q, w, "its name", lambda image: image.crop((390, 160, 830, 195)).convert("L").getextrema()[1] > 200)

    def press(x, y):
        at = q.window_of("qoo.widgets")
        q.cmd("click", 1, at["x"] + x, at["y"] + y)
    return press


def test_own_name():
    """What somebody called it stays, whatever becomes of its file: changed, another version, another time, copied."""
    with Session("own_name") as q:
        id = q.source(HEARS)
        q.kept(id)
        title = lambda: q.window(id)["title"]
        is_called = lambda what: wait_for(lambda: title() == what, lambda: title())
        assert q.run("name", id, "Doorbell")["ok"]
        is_called("Doorbell")
        q.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
        assert "Doorbell" in [r.get("label") for r in sheet(q.s)["rows"]], sheet(q.s)["rows"]
        q.cmd("key", 1, "Escape")
        put(q.answers + "/1", HEARS.replace('"Hears"', '"Hears more"'))
        q.call(op="do", id=id, what="ask", by=1, args={"text": "hear more"})
        wait_for(lambda: chrome(q, id) == "trial", lambda: q.run("list"), timeout=12)
        is_called("Doorbell")
        q.kept(id)
        about = q.about(id)
        assert about["version"] == 2 and about["name"] == "Doorbell" and about["own"] == {"name": "Doorbell"}, about
        q.call(op="do", id=id, what="version", args={"version": 1})
        wait_for(lambda: q.about(id)["version"] == 1, lambda: q.about(id))
        is_called("Doorbell")
        q.stop()
        q.serve("--kept")
        is_called("Doorbell")
        q.call(op="do", id=id, what="remove")
        wait_for(lambda: not q.run("list")["widgets"], "it to go")
        assert q.run("back", id)["ok"]
        is_called("Doorbell")
        # And nothing of its own: as its file says, as ever.
        q.run("name", id)
        is_called("Hears")
        assert not q.about(id)["own"], q.about(id)


def test_named_on_its_page():
    """Its page opens from its menu. All the letters count, however fast they come; a new icon is found by what it is like."""
    with Session("its_page") as q:
        id = q.source(HEARS)
        q.kept(id)
        press = page_of_one(q, id)
        q.cmd("key", 1, "ctrl+a")
        q.cmd("type", 1, text="The bell of the house next door")
        wait_for(lambda: q.window(id)["title"] == "The bell of the house next door", lambda: q.about(id))
        press(500, 270)
        q.cmd("type", 1, text="It rings.")
        wait_for(lambda: q.about(id)["own"].get("about") == "It rings.", lambda: q.about(id))
        press(600, 377)
        time.sleep(0.5)
        q.cmd("type", 1, text="bell")
        time.sleep(0.5)
        q.shot("its-icons")
        press(403, 245)
        wait_for(lambda: "bell" in q.about(id).get("icon", ""), lambda: q.about(id))
        assert q.about(id)["own"]["icon"] == q.about(id)["icon"], q.about(id)
        # Cleared, it has what its file says.
        press(500, 177)
        q.cmd("key", 1, "ctrl+a")
        q.cmd("key", 1, "BackSpace")
        wait_for(lambda: q.window(id)["title"] == "Hears", lambda: q.about(id))
        # Who may use it, and no more, has no page for it; nor can they call a copy something, in the line under it.
        q.cmd("close", q.window_of("qoo.widgets")["id"])
        wait_for(lambda: not q.window_of("qoo.widgets"), "the page to close")
        kim = q.s.new_cursor("Kim")
        person = next(p["id"] for p in q.cmd("people")["people"] if p["cursor"] == kim)
        q.cmd("person", person, "admin", "off")
        q.call(op="do", id=id, what="duplicate", by=1)
        copy = wait_for(lambda: next((w["id"] for w in q.run("list")["widgets"] if w["id"] != id), None), "the copy")
        wait_for(lambda: chrome(q, copy) == "copy" and q.window(copy)["height"] > 260, lambda: q.run("list"))
        q.cmd("person", person, "window", q.window(copy)["id"], "use")
        q.cmd("sheet", kim, "window", q.window(copy)["id"])
        rows = (sheet(q.s, kim) or {}).get("rows", [])
        assert not any(r["id"].startswith("do-") and r["enabled"] for r in rows), rows
        q.cmd("key", kim, "Escape")
        for who, title in ((kim, "Hears 2"), (1, "Ours")):
            w = q.window(copy)
            q.cmd("click", who, *q.at(w, 200, w["height"] - 20))
            q.cmd("key", who, "ctrl+a")
            q.cmd("type", who, text="Ours")
            time.sleep(1)
            assert q.window(copy)["title"] == title, (who, q.about(copy))

    async def run(hub, h):
        names = [n.split() for n in h.icons()]
        assert len(names) > 1000 and len({n for some in names for n in some}) == sum(map(len, names))
        assert next(n for n in names if "house" in n) == next(n for n in names if "home" in n), "the same drawing twice"
    hub_alone(run, [])


def test_close_on_a_phone():
    """A whole desktop is small on a phone. What somebody there adds, copies or goes to comes up close, and so
    does what they are asked; then they have before them what they had. Nobody else's picture moves."""
    with Session("phone", env={"QOO_HEADLESS_SIZE": "1600x900"}) as q:
        alex = Own(q.s, "Alex", "390x780", touch=True)
        q.cmd("person", alex.who, "level", "all")
        robin = Own(q.s, "Robin", "1200x800")
        others = robin.see()["zoom"]
        near = lambda: q.cmd("view", alex.cursor)["near"]
        place = {"output": "HEADLESS-1", "desktop": 1, "x": 200, "y": 120}
        add = lambda source, **more: q.call(op="try", source=source, by=alex.cursor, place=place, **more)["id"]

        def close(window, title):
            """It is before them, all of it, and no smaller than it is."""
            w = wait_for(lambda: near() == window()["id"] and window(), lambda: (near(), window()))
            time.sleep(0.5)
            x, y = alex.spot(title, 0, 0)
            zoom = alex.see()["zoom"]
            assert near() == w["id"] and zoom >= 0.7 and x >= -1 and y >= 44 and y + w["height"] * zoom <= 781, (near(), w, x, y, zoom)
        # The list of them is as large as the phone, whichever way that is held.
        q.call(op="open", by=alex.cursor)
        gallery = lambda: q.window_of("qoo.widgets")
        for width, height in ((390, 780), (780, 390), (390, 780)):
            q.cmd("audience", alex.id, "size", f"{width}x{height}+touch")
            wait_for(lambda: (w := gallery()) and (w["width"], w["height"]) == (width, height - 44), gallery)
            time.sleep(0.3)
            assert near() == gallery()["id"] and alex.see()["zoom"] == 1, (near(), gallery(), alex.see()["zoom"])
            assert alex.spot("Widgets", 0, 0) == (0, 44), alex.spot("Widgets", 0, 0)
        q.cmd("close", gallery()["id"])
        wait_for(lambda: near() == 0, near)

        id = add(HEARS)
        close(lambda: q.window(id), "Hears")
        # Undo fit: the whole desktop, and that is how it stays while nothing is asked for.
        q.cmd("view", alex.cursor, "back")
        q.kept(id)
        time.sleep(0.6)
        assert near() == 0
        # They press it, as small as it is: and the bar has the way to it.
        fits = lambda: [i for i in q.cmd("panel", alex.cursor)["items"] if i["kind"] == "near"]
        q.cmd("focus", alex.cursor, "none")
        wait_for(lambda: not fits(), fits)
        alex.cmd("click", *alex.spot("Hears", 100, 100))
        wait_for(lambda: [(i["id"], i["says"]) for i in fits()] == [(q.window(id)["id"], "Fit")], fits)
        alex.cmd("click", *alex.item("near", q.window(id)["id"]))
        close(lambda: q.window(id), "Hears")

        # A copy is there instead of the one it was made from.
        q.cmd("view", alex.cursor, "near", q.window(id)["id"])
        q.call(op="do", id=id, what="duplicate", by=alex.cursor)
        copy = wait_for(lambda: next((w["id"] for w in q.run("list")["widgets"] if w["id"] != id), None), "the copy")
        close(lambda: q.window(copy), "Hears 2")

        # One is taken away: the way back is up close, and then the one that came back is.
        q.call(op="do", id=copy, what="remove", by=alex.cursor)
        close(lambda: question(q) or {"id": -1}, "Taken away")
        alex.cmd("click", *alex.spot("Taken away", 245, 31))
        close(lambda: q.window(copy), "Hears 2")
        # Or, if they leave it at that, the whole desktop.
        q.call(op="do", id=copy, what="remove", by=alex.cursor)
        close(lambda: question(q) or {"id": -1}, "Taken away")
        alex.cmd("click", *alex.spot("Taken away", 320, 31))
        wait_for(lambda: near() == 0 and not question(q), lambda: (near(), question(q)))

        # A question that it asks, and when that is answered the widget again.
        reads = add(READS % 9)
        close(lambda: question(q) or {"id": -1}, "A question")
        time.sleep(0.8)
        w = question(q)
        alex.cmd("click", *alex.spot("A question", w["width"] - 105, w["height"] - 26))
        wait_for(lambda: not asks(q, reads), "the answer")
        close(lambda: q.window(reads), "Reads")

        # What they read or write up close stays, whatever is added; one that is gone to is what they want.
        foot = q.s.spawn_window(alex.cursor, "foot -T letter -w 500x400 sleep 1000")["id"]
        q.cmd("view", alex.cursor, "near", foot)
        last = add(HEARS.replace('name: "Hears"', 'name: "Last"'))
        q.kept(last)
        time.sleep(0.6)
        assert near() == foot, (near(), foot)
        q.cmd("view", alex.cursor, "back")
        assert q.cmd("widgets", alex.cursor, "visit", q.window(last)["id"])["ok"]
        close(lambda: q.window(last), "Last")
        # And nothing that somebody else adds, or nobody, comes before them.
        q.cmd("view", alex.cursor, "back")
        for by in (robin.cursor, 1, None):
            q.kept(q.call(op="add", id="clock", by=by, place=place)["id"])
        time.sleep(0.6)
        assert near() == 0 and q.cmd("view", robin.cursor)["near"] == 0 and robin.see()["zoom"] == others


def test_named_by_touch():
    """On a phone "…" has room for a finger: beside it the whole card adds the widget. So has what brings one back."""
    with Session("by_touch", env={"QOO_HEADLESS_SIZE": "390x780"}) as q:
        alex = Own(q.s, "Alex", "390x780@2", touch=True)
        q.cmd("person", alex.who, "level", "all")
        id = q.call(op="try", source=HEARS.replace('name: "Hears"', 'name: "Hears", about: "What it hears is written down."'), by=alex.cursor, place={"output": "HEADLESS-1", "desktop": 1, "x": 16, "y": 60})["id"]
        q.kept(id)
        q.call(op="do", id=id, what="save", by=alex.cursor)
        q.call(op="do", id=id, what="done")
        q.call(op="open", by=alex.cursor)
        w = wait_for(lambda: (w := q.window_of("qoo.widgets")) and w["width"] <= 390 and w, "the gallery to fit")
        picture = lambda: qoo_tests.shot_image(q.cmd("shot", "window", w["id"])).resize((w["width"], w["height"])).convert("L")
        click = lambda x, y, title="Widgets": alex.cmd("click", *alex.spot(title, x, y))
        library_shown(q, w)
        click(75, 280) # Yours
        time.sleep(2)
        click(343 + 14, 538 - 16)
        wait_for(lambda: picture().crop((52, 425, 112, 443)).getextrema()[1] > 200, "the page") # ("Your own...": its picture comes later)
        time.sleep(0.6)
        q.cmd("shot", "audience", alex.id, f"{OUT}/touch-page.png")
        assert q.window_of("qoo.widgets") and len(q.run("list")["widgets"]) == 1, "it was added"
        q.cmd("close", w["id"])
        q.call(op="do", id=id, what="remove", by=alex.cursor)
        wait_for(lambda: q.window_of("qoo.widget.question"), "the way back")
        time.sleep(0.5)
        q.cmd("shot", "audience", alex.id, f"{OUT}/touch-undo.png")
        click(245, 31 - 19, "Taken away")
        wait_for(lambda: q.run("list")["widgets"], "it to come back")


def pictures_in(folder):
    """Pictures as somebody has them: {name: path}."""
    from PIL import Image
    os.makedirs(folder, exist_ok=True)
    there = {}
    for name, size, colour, more in (("wide.png", (1600, 800), "#e07a5f", {}), ("phone.jpg", (400, 200), "#3d405b", {"exif": 6}), ("other.jpg", (400, 200), "#3d405b", {"exif": 8}), ("small.webp", (64, 64), "#81b29a", {})):
        im = Image.new("RGB", size, colour)
        im.paste("white", (0, 0, size[0] // 4, size[1])) # (its left)
        if "exif" in more:
            more = {"exif": Image.Exif(), "way": more["exif"]}
            more["exif"][0x0112] = more.pop("way") # (held upright: what is left in it is the top, or the bottom)
        im.save(os.path.join(folder, name), **more)
        there[name] = os.path.join(folder, name)
    return there


def test_own_picture():
    """One's own picture stands for it in the lists: read by nobody but the process that draws it, as it was held."""
    import io
    from PIL import Image
    with Session("own_picture") as q:
        id = q.source(HEARS)
        q.kept(id)
        there, path = pictures_in(os.path.join(q.dir, "some")), os.path.join(q.dir, "data", "on", id, "picture.png")
        for name, size in (("wide.png", (720, 360)), ("phone.jpg", (200, 400)), ("small.webp", (64, 64))):
            assert q.run("picture", id, there[name])["ok"], name
            at, im = q.about(id)["picture"], Image.open(path)
            assert at["kind"] == "own" and im.size == (at["w"], at["h"]) == size, (name, at, im.size)
        for name, white in (("other.jpg", 380), ("phone.jpg", 20)):
            q.run("picture", id, there[name])
            im = Image.open(path).convert("L")
            assert [y for y in (20, 200, 380) if im.getpixel((100, y)) > 240] == [white] and im.size == (200, 400), ("it lies on its side", name, im.size)
        # Nothing in it but the picture: not where it was taken, either.
        assert b"Exif" not in open(path, "rb").read() and not Image.open(path).info.get("exif")
        was = open(path, "rb").read()
        for what, data in (("words", b"hello"), ("broken", open(there["wide.png"], "rb").read()[:60] + b"\0" * 500), ("svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
                           ("huge", b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\1\0\0\0\1\0\0\x08\x06\0\0\0")):
            with open(os.path.join(q.dir, what), "wb") as f:
                f.write(data)
            said = q.run("picture", id, os.path.join(q.dir, what))
            assert not said["ok"] and "picture" in said["error"], (what, said)
            assert open(path, "rb").read() == was, what
        # A copy has it too, and so has what is saved.
        q.call(op="do", id=id, what="duplicate", by=1)
        copy = wait_for(lambda: next((w["id"] for w in q.run("list")["widgets"] if w["id"] != id), None), "the copy")
        q.call(op="do", id=id, what="save", by=1)
        for other in (f"{q.dir}/data/on/{copy}/picture.png", f"{q.dir}/data/mine/hears/picture.png"):
            wait_for(lambda: os.path.exists(other) and open(other, "rb").read() == was, other)
        assert q.run("picture", id)["ok"] and not os.path.exists(path) and "picture" not in q.about(id)


def test_picture_from_here():
    """An admin chooses among the newest in Pictures and Downloads, on its page. Nobody else gets at a file of this computer."""
    with Session("from_here") as q:
        pictures_in(os.path.join(q.env["HOME"], "Pictures"))
        os.symlink("/etc/hostname", os.path.join(q.env["HOME"], "Pictures", "link.png"))
        id = q.source(HEARS)
        q.kept(id)
        press = page_of_one(q, id)
        press(90, 418)
        time.sleep(2)
        q.shot("from-here")
        press(460, 340)
        picture = wait_for(lambda: q.about(id).get("picture"), lambda: q.about(id))
        assert picture["kind"] == "own", picture

    async def run(hub, h):
        path = os.path.join(os.environ["HOME"], "mine.png")
        with open(path, "wb") as f:
            f.write(b"\x89PNG")
        assert await h.picture_from(path, 1, {}) == b"\x89PNG"
        for by, said in ((2, path), (2, "~/mine.png"), (2, "file://" + path), (3, path), (1, "/dev/zero"), (1, "ftp://example.org/a.png"), (2, "file:abc"), (1, "http://127.0.0.1:1/a.png"), (2, "http://localhost/a.png")):
            try:
                await h.picture_from(said, by, {})
            except ValueError:
                continue
            raise AssertionError((by, said))
        # And the list of them is not given to anybody else either.
        for by, some in ((1, True), (2, False), (3, False)):
            g = hub.Gallery(h, by, by, None)
            g.send = lambda line, data=b"": None
            from hub import library
            kept = library.Kept.new({"version": 1, "name": "One"})
            g.theirs = lambda by, id: asyncio_done((kept, None))
            os.makedirs(os.path.join(os.environ["HOME"], "Pictures"), exist_ok=True)
            with open(os.path.join(os.environ["HOME"], "Pictures", "a.png"), "wb") as f:
                f.write(b"\x89PNG")
            await g.change("pictures", by, {"id": kept.id})
            assert bool(g.files) == some, (by, g.files)
    hub_alone(run, [somebody(1, admin=True), somebody(2, "Kim"), somebody(3, "Helper", admin=True, agent=True)])


async def asyncio_done(what):
    return what


def copies(q, by, colour):
    """Somebody copies a picture. (In their own qoo it is put together from pieces, and read in pieces.)"""
    import base64
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (310, 200), colour).save(buf, "PNG", compress_level=0)
    for i in range(0, len(buf.getvalue()), 12000):
        assert q.cmd("clip", by, "png-more", base64.b64encode(buf.getvalue()[i:i + 12000]).decode())["ok"]
    assert q.cmd("clip", by, "png-set", len(buf.getvalue()))["ok"]


def own_page(q, id):
    """"Your own…" on its page: (how to press something there, whether the button to use what was copied is there, whether it says what is wrong)."""
    press = page_of_one(q, id)
    press(90, 418)
    image = lambda: qoo_tests.shot_image(q.cmd("shot", "window", q.window_of("qoo.widgets")["id"])).convert("RGB")

    def button():
        r, g, b = image().getpixel((420, 185))
        return b > 180 and b > r + 60
    line = lambda: image().crop((385, 262, 830, 290)).tobytes()
    return press, button, lambda: any(r > 190 and b < 130 for r, b in (lambda all_: zip(all_[::3], all_[2::3]))(line()))


def test_use_copied():
    """What whoever presses it has copied becomes the picture: theirs and nobody else's, and nothing of it is read before."""
    from PIL import Image
    with Session("use_copied", env={"QOO_LOCK_PASSWORD": "open sesame"}) as q:
        id = q.source(HEARS)
        q.kept(id)
        path, kim = os.path.join(q.dir, "data", "on", id, "picture.png"), q.s.new_cursor("Kim")

        def is_now(colour):
            want = tuple(bytes.fromhex(colour[1:]))
            wait_for(lambda: os.path.exists(path) and max(abs(a - b) for a, b in zip(Image.open(path).convert("RGB").getpixel((60, 60)), want)) < 4, lambda: (colour, q.about(id).get("picture")))
        none = lambda: "picture" not in q.about(id) and not os.path.exists(path)
        app = qoo_tests.Told(q.s, 1)
        window = app.new("app")

        def in_an_app(*how):
            q.cmd("focus", 1, window)
            q.cmd("key", 1, "a")
            app.do("copy", "app", *how)
            q.cmd("minimize", window)
            app.listen()

        # Somebody else has one: that is not theirs, who have the page open.
        copies(q, kim, "#e07a5f")
        press, button, wrong = own_page(q, id)
        time.sleep(2)
        q.shot("copied-none")
        assert not button()
        press(600, 195)
        time.sleep(0.5)
        assert none() and not wrong()
        # What an app says is a picture is asked for when they press, and is looked at then.
        in_an_app("words", "text/plain,image/png")
        wait_for(button, "the button")
        time.sleep(2)
        assert not app.heard("asked-for"), "it was read before they pressed"
        press(600, 195)
        wait_for(wrong, "why not")
        q.shot("copied-no-picture")
        assert app.heard("asked-for") == ["asked-for image/png"] and none()
        in_an_app(8 * 1024 * 1024 + 1, "image/png", "many")
        press(90, 374) # (what was wrong is not said for ever)
        time.sleep(0.3)
        press(90, 418)
        wait_for(lambda: button() and not wrong(), "the button")
        press(600, 195)
        wait_for(wrong, "why not")
        q.shot("copied-too-large")
        assert none()
        # It is locked while the app takes its time: what comes then is for nobody. The page is not left waiting.
        app.do("slowly", "app")
        in_an_app("half", "image/png")
        press(90, 374)
        time.sleep(0.3)
        press(90, 418)
        wait_for(lambda: button() and not wrong(), "the button")
        press(600, 195)
        wait_for(lambda: app.heard("sending"), "the app to send it")
        q.cmd("lock")
        app.do("rest", "app", "late")
        q.cmd("type", 1, text="open sesame\n")
        wait_for(lambda: not q.cmd("locked")["locked"], "it to be open")
        copies(q, 1, "#81b29a")
        q.shot("copied-locked")
        wait_for(wrong, "why not")
        assert none()
        wait_for(button, "the button")
        press(600, 195)
        is_now("#81b29a")
        # Somebody else presses it on that page: then it is what they have.
        time.sleep(0.5)
        press(90, 418)
        wait_for(button, "the button")
        at = q.window_of("qoo.widgets")
        q.cmd("click", kim, at["x"] + 600, at["y"] + 195)
        is_now("#e07a5f")
        # The keys that paste do the same, for whoever presses them.
        time.sleep(0.5)
        press(90, 418)
        wait_for(button, "the button")
        q.cmd("key", 1, "ctrl+v")
        is_now("#81b29a")


def test_use_copied_who_may():
    """Everybody may use what is on their own clipboard, and no agent; why one cannot be used is said in plain words."""
    import asyncio
    import base64
    from unittest.mock import patch

    async def run(hub, h):
        from hub import library
        kept = library.Kept.new({"version": 0, "name": "Notes"})
        kept.add_version(HEARS)
        w = h.widgets[kept.id] = hub.Widget(h, kept)
        await h.save(w, 2, {})
        people_, there, asked, took = h.qoo.cmd, {2: b"Ana's" * 9, 4: None}, [], []

        async def cmd(line, *words, **how):
            if words[0] != "clip":
                return await people_(*words)
            _, by, what = words
            asked.append((line, by, what))
            await asyncio.sleep(0.01)
            if what == "formats":
                return {"ok": True, "png": bool(there.get(by)), "text": False}
            if isinstance(there[by], str):
                return {"ok": False, "error": there[by]}
            assert how["patience"] > 15, "qoo waits for the app for that long"
            at = 0 if what == "png-read" else line.at
            line.at = at + 20
            return {"ok": True, "size": 45, "data": base64.b64encode(there[by][at:line.at]).decode(), "more": line.at < 45}
        h.qoo.cmd = lambda *words, **how: cmd(h.qoo, *words, **how)
        h.own_picture = lambda kept, data: asyncio_done(took.append(data))
        with patch.object(hub.qoo.Qoo, "cmd", cmd):
            for by, has in ((2, True), (4, False), (3, None)):
                g = hub.Gallery(h, by, by, None)
                told = []
                g.send = lambda line, data=b"": told.append(json.loads(line[1:])) if line[0] == "B" else None
                await g.show("one", w.saved)
                one = told[-1]
                assert ("one" in one) == (by != 4) and one.get("copied") == (has if by != 4 else None), (by, one)
                assert await h.has_copied(by) is has, by
            # Nothing but what there is was asked for; on a line of its own each time, from its start to its end.
            assert {what for _, _, what in asked} == {"formats"} and not [by for _, by, _ in asked if by == 3], asked
            asked.clear()
            g = hub.Gallery(h, 2, 2, None)
            g.send = lambda line, data=b"": None
            g.view, g.one = "one", w.saved
            await asyncio.gather(*(g.pressed(2, {"op": "own-picture", "id": w.saved, "from": "copied"}) for _ in range(2))) # (pressed twice: once is enough)
            assert took == [b"Ana's" * 9] and g.more.get("took") and "taking" not in g.more, (took, g.more)
            own = [(line, what) for line, by, what in asked if line is not h.qoo]
            assert [what for _, what in own] == ["formats", "png-read", "png-next", "png-next"] and len({line for line, _ in own}) == 1, own
            for by, has, why in ((3, b"x" * 45, "Only a person"), (None, b"x" * 45, "Only a person"), (4, None, "There is no picture on your clipboard"), (2, "that picture is too large", "8 MB"),
                                 (2, "incomplete or invalid PNG picture", "no picture that can be shown"), (2, "the app it was copied in does not answer", "The app"), (2, "there is no PNG on that clipboard", "Try it again")):
                there[by] = has
                try:
                    await h.picture_from("copied", by, {})
                except ValueError as e:
                    assert why in str(e), (by, has, e)
                    continue
                raise AssertionError((by, has))
            await g.pressed(2, {"op": "own-picture", "id": w.saved, "from": "copied"})
            assert "Try it again" in g.more["trouble"] and "taking" not in g.more and len(took) == 1, g.more
    hub_alone(run, [somebody(1, admin=True), somebody(2, "Ana"), somebody(3, "Helper", admin=True, agent=True), somebody(4, "Kim")])


def test_use_copied_older():
    """A qoo that cannot say what is on a clipboard: then there is no button, and nothing that says to copy something."""
    import threading
    with Session("use_copied_older") as q:
        there, older = q.env["QOO_SOCKET"], os.path.join(q.dir, "older.sock")
        door = socket.socket(socket.AF_UNIX)
        door.bind(older)
        door.listen()

        def line(one):
            other = socket.socket(socket.AF_UNIX)
            other.connect(there)
            threading.Thread(target=lambda: [one.sendall(said) for said in iter(lambda: other.recv(1 << 16), b"")], daemon=True).start()
            for said in one.makefile("rb"):
                if said.split()[0] == b"clip":
                    one.sendall(b'{"ok":false,"error":"usage: clip CURSOR | clip CURSOR set|more TEXT"}\n')
                else:
                    other.sendall(said)
            other.shutdown(socket.SHUT_RDWR)

        def lines():
            while True:
                threading.Thread(target=line, args=(door.accept()[0],), daemon=True).start()
        threading.Thread(target=lines, daemon=True).start()
        id = q.source(HEARS)
        q.kept(id)
        copies(q, 1, "#81b29a")
        q.stop()
        q.env["QOO_SOCKET"] = older
        q.serve()
        wait_for(lambda: q.window(id), "the widget")
        _, button, _ = own_page(q, id)
        time.sleep(2)
        q.shot("copied-older")
        # The field for an address is in first place, as it was before.
        field = qoo_tests.shot_image(q.cmd("shot", "window", q.window_of("qoo.widgets")["id"])).convert("RGB")
        assert not button() and 30 < field.getpixel((420, 185))[0] < 60 and field.getpixel((420, 185)) != field.getpixel((420, 420)), (field.getpixel((420, 185)), field.getpixel((420, 420)))


def test_asked_picture():
    """A picture is drawn for it by the maker, put right if it does not work, and kept; that is in the history. Whoever may have
    nothing made has none drawn either."""
    still = 'export const widget = { name: "P", size: [320, 200], look: "clear" };\nexport default () => <Box w={320} h={200} bg="#e07a5f" />;\n'
    with Session("asked_picture", env={"QOO_FAKE_PACE": "0.3"}) as q:
        id = q.source(HEARS)
        q.kept(id)
        press = page_of_one(q, id)
        put(q.answers + "/1", still.replace("Box w", "Boxx w"))
        put(q.answers + "/2", still)
        press(270, 418)
        time.sleep(0.6)
        q.cmd("type", 1, text="A red bell")
        q.cmd("key", 1, "ctrl+Return")
        time.sleep(0.3)
        if not q.run("history")["history"][0]["what"] == "pictured":
            press(790, 357)
        picture = wait_for(lambda: q.about(id).get("picture"), lambda: q.run("history"), timeout=12)
        assert picture["kind"] == "asked" and picture["text"] == "A red bell" and (picture["w"], picture["h"]) == (640, 400), picture
        asked = open(q.answers + "/asked1").read()
        assert "A red bell" in asked and "Hears" in asked and "one still drawing" in asked.replace("\n", " "), asked[-900:]
        was = wait_for(lambda: (h := q.run("history")["history"][0])["end"] == "kept" and h, lambda: q.run("history"))
        assert was["what"] == "pictured" and was["text"] == "A red bell" and was["times"] == 2 and was["who"] == "1", was
        assert q.about(id)["version"] == 1, "it is the widget that was changed"

    async def run(hub, h):
        from hub import library
        kept = library.Kept.new({"version": 1, "name": "One"})
        drawn = []
        h.draw = lambda *a: drawn.append(a)
        h.maker.look = lambda *a, **kw: asyncio_done(None)
        h.qoo.cmd.side_effect = lambda what, *a, **__: {"ok": True, "people": people} if what == "people" else {"ok": True, "value": "admins"}
        for by in (2, 1):
            h.may_have_made = lambda by: asyncio_done(by == 1)
            g = hub.Gallery(h, by, by, None)
            g.send = lambda line, data=b"": None
            g.theirs = lambda by, id: asyncio_done((kept, None))
            await g.change("ask-picture", by, {"id": kept.id, "text": "x"})
            assert len(drawn) == (by == 1), (by, drawn)
    people = [somebody(1, admin=True), somebody(2, "Kim")]
    hub_alone(run, people)


def test_copies_told_apart():
    """A copy has a name of its own from the start, and can be given another right there. Saved under a name that is there
    already, it is asked which: in its place, or beside it."""
    with Session("copies") as q:
        saved = lambda: {w["name"]: w for w in q.run("library")["widgets"] if w["mine"]}
        id = q.source(HEARS)
        q.kept(id)
        q.cmd("sheet", 1, "window", q.window(id)["id"])
        click_row(q.s, "do-duplicate")
        copy = wait_for(lambda: next((w["id"] for w in q.run("list")["widgets"] if w["id"] != id), None), "the copy")
        wait_for(lambda: q.window(copy)["title"] == "Hears 2" and chrome(q, copy) == "copy", lambda: q.run("list"))
        time.sleep(0.5)
        w = q.window(copy)
        assert w["height"] > 260, w
        q.shot("copied")
        q.cmd("click", 1, *q.at(w, 200, w["height"] - 20))
        q.cmd("key", 1, "ctrl+a")
        q.cmd("type", 1, text="Hears for Kim")
        q.cmd("key", 1, "Return")
        wait_for(lambda: q.window(copy)["title"] == "Hears for Kim", lambda: q.about(copy))
        wait_for(lambda: chrome(q, copy) is None and q.window(copy)["height"] == 260, lambda: (chrome(q, copy), q.window(copy)))
        assert q.window(id)["title"] == "Hears", q.about(id)
        q.call(op="do", id=id, what="duplicate", by=1)
        third = wait_for(lambda: next((w["id"] for w in q.run("list")["widgets"] if w["id"] not in (id, copy)), None), "another")
        wait_for(lambda: q.window(third)["title"] == "Hears 2", lambda: q.about(third))
        # The same again is no question; something else under that name is one.
        for _ in range(2):
            q.call(op="do", id=id, what="save", by=1)
            wait_for(lambda: list(saved()) == ["Hears"] and chrome(q, id) == "saved", lambda: (saved(), chrome(q, id)))
        q.source(HEARS.replace("Press", "Ring"), id)
        q.kept(id)
        q.call(op="do", id=id, what="save", by=1)
        wait_for(lambda: chrome(q, id) == "same", lambda: q.run("list"))
        time.sleep(0.4)
        q.shot("same-name")
        assert len(saved()) == 1 and "Ring" not in open(saved()["Hears"]["file"]).read()
        q.call(op="do", id=id, what="save", by=1, args={"as": "Hears 2"})
        wait_for(lambda: set(saved()) == {"Hears", "Hears 2"} and q.window(id)["title"] == "Hears 2", lambda: (saved(), q.about(id)))
        assert "Ring" in open(saved()["Hears 2"]["file"]).read() and "Ring" not in open(saved()["Hears"]["file"]).read()
        q.run("name", id)
        q.call(op="do", id=id, what="save", by=1, args={"replace": True})
        wait_for(lambda: "Ring" in open(saved()["Hears"]["file"]).read(), saved)
        off = f"{q.dir}/data/off"
        assert len(saved()) == 2 and [open(f"{off}/{d}/widget.jsx").read() for d in os.listdir(off)] == [HEARS], "the one before is not kept"


def test_whose_it_is():
    """Everybody can add what was saved; called something else, or taken off, it is by whoever saved it, or by admins."""
    async def run(hub, h):
        from hub import library
        people[:] = [somebody(1, admin=True), somebody(2, "Ana"), somebody(3, "Kim"), somebody(4)]
        ids = {}
        for by, name in ((2, "Notes"), (3, "Tally"), (4, "Guest"), (None, "Older")):
            kept = library.Kept.new({"version": 0, "name": name})
            kept.add_version(HEARS.replace("Hears", name))
            w = hub.Widget(h, kept)
            h.widgets[kept.id] = w
            await h.save(w, by or 0, {})
            ids[name] = w.saved
        assert {n: library.Saved(i.removeprefix("mine/")).by for n, i in ids.items()} == {"Notes": {"key": "n:Ana", "name": "Ana"}, "Tally": {"key": "n:Kim", "name": "Kim"}, "Guest": {"key": "c:4", "name": "4"}, "Older": {}}
        galleries = {}
        for by in (1, 2, 3, 4):
            g = galleries[by] = hub.Gallery(h, by, by, None)
            g.told_ = []
            g.send = lambda line, data=b"", g=g: g.told_.append(json.loads(line[1:])) if line[0] == "B" else None
            await g.fill()
            cards = {w["name"]: w for w in g.told_[-1]["widgets"] if w["mine"]}
            own = {1: None, 2: "Notes", 3: "Tally", 4: "Guest"}[by]
            assert set(cards) == set(ids), (by, cards)
            assert {n for n, c in cards.items() if c["may"]} == (set(ids) if by == 1 else {own}), (by, cards)
            assert cards["Notes"]["by"] == (None if by == 2 else "Ana") and cards["Older"]["by"] is None, (by, cards)
        # Who else tries it gets nowhere, whatever their window says.
        kim = galleries[3]
        for m in ({"op": "one"}, {"op": "call", "name": "Mine now"}, {"op": "picture"}, {"op": "own-picture", "from": "https://example.org/a.png"}, {"op": "ask-picture"}, {"op": "forget"}):
            await kim.pressed(3, {**m, "id": ids["Notes"]})
            assert "not yours" in (kim.told_[-1].get("trouble") or ""), (m, kim.told_[-1])
        assert library.Saved("notes").name == "Notes" and library.saved("off") == []
        # A name that somebody else has used is not theirs to take.
        kept = library.Kept.new({"version": 0})
        kept.add_version(HEARS.replace("Hears", "Notes").replace("Press", "Ring"))
        w = h.widgets[kept.id] = hub.Widget(h, kept)
        same = await h.save(w, 3, {"replace": True})
        assert same and not same["may"] and same["by"] == "Ana" and same["free"] == "Notes 2", same
        assert "Ring" not in library.Saved("notes").source()
        # An admin has another put in its place: it is still hers, who began it.
        assert await h.save(w, 1, {"replace": True}) is None
        assert "Ring" in library.Saved("notes").source() and library.Saved("notes").by["key"] == "n:Ana"
        # Taken off the list by her, it is for her to put back, and for no other; and then under a name that is free.
        ana = galleries[2]
        await ana.pressed(2, {"op": "call", "id": ids["Notes"], "name": "Ana’s notes"})
        await ana.pressed(2, {"op": "forget", "id": ids["Notes"]})
        assert ana.told_[-1]["undo"]["text"] == "“Ana’s notes” is off the list", ana.told_[-1]
        off = next(o["id"] for o in ana.told_[-1]["off"] if o["name"] == "Ana’s notes")
        await kim.show("add")
        assert not kim.told_[-1]["off"], kim.told_[-1]["off"]
        await kim.pressed(3, {"op": "list-again", "id": off})
        assert len(library.saved()) == 3
        # She is called something else by now: it goes along. And when nobody is that any more, it is for admins.
        people[1]["name"] = "Anna"
        await h.people()
        await ana.pressed(2, {"op": "undo"})
        assert {w.name: w.by for w in library.saved()}["Ana’s notes"] == {"key": "n:Anna", "name": "Anna"}, [w.about for w in library.saved()]
        del people[1]
        await h.people()
        left = next(w for w in library.saved() if w.name == "Ana’s notes")
        assert "key" not in left.by and h.may(left, people[0]) and not h.may(left, people[1]), left.by
    people = []
    hub_alone(run, people)


def test_taken_away_by_mistake():
    """Taken away on its page, it is asked first, in words; two quick presses are no yes; and it comes back with one."""
    with Session("by_mistake", env={"QOO_WIDGETS_STAYS": "4"}) as q:
        id = q.source(HEARS)
        q.kept(id)
        there = lambda: [w["id"] for w in q.run("list")["widgets"]]
        press = page_of_one(q, id)
        press(450, 520)
        press(690, 545)
        time.sleep(0.6)
        assert there() == [id], "nobody can have read it yet"
        press(690, 545)
        wait_for(lambda: not there(), "it to be taken away")
        assert not q.window_of("qoo.widget.question"), "it is asked in two places"
        time.sleep(0.5)
        q.shot("taken-away")
        press(770, 155)
        wait_for(lambda: there() == [id], "it to come back")
        # From its own menu, and with what was in it: where it was there is a small window for a moment.
        q.cmd("close", q.window_of("qoo.widgets")["id"])
        wait_for(lambda: not q.window_of("qoo.widgets"), "the page to close")
        w = q.window(id)
        q.cmd("click", 1, *q.at(w, 60, 30))
        wait_for(lambda: q.heard(id, "click"), "the press")
        q.cmd("sheet", 1, "window", w["id"])
        click_row(q.s, "remove")
        undo = wait_for(lambda: q.window_of("qoo.widget.question"), "the way back")
        assert abs(undo["x"] + undo["width"] // 2 - w["x"] - w["width"] // 2) < 40 and abs(undo["y"] + 31 - w["y"] - w["height"] // 2) < 40, (undo, w)
        q.shot("undo-window")
        # That is not one of the widgets: it is in no list.
        assert not q.cmd("widgets", 1)["widgets"], q.cmd("widgets", 1)
        q.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
        assert not any(r["id"].startswith("widget-") and r["id"] != "widget-add" for r in sheet(q.s)["rows"]), sheet(q.s)["rows"]
        q.cmd("key", 1, "Escape")
        q.cmd("click", 1, undo["x"] + 265, undo["y"] + 31)
        wait_for(lambda: there() == [id], "it to come back from there")
        assert q.heard(id, "click") and (q.window(id)["x"], q.window(id)["y"]) == (w["x"], w["y"]), q.window(id)
        wait_for(lambda: not q.window_of("qoo.widget.question"), "that window to go")
        # It does not stay for long; and where nobody pressed anything there is none.
        q.call(op="do", id=id, what="remove", by=1)
        wait_for(lambda: q.window_of("qoo.widget.question"), "the way back")
        wait_for(lambda: not q.window_of("qoo.widget.question"), "that to go by itself", timeout=8)
        q.run("back", id)
        q.window(id)
        q.run("remove", id)
        wait_for(lambda: not there(), "it to go")
        time.sleep(0.6)
        assert not q.window_of("qoo.widget.question")
        # What was on trial, and was dismissed, comes back to be tried.
        new = q.source(HEARS)
        q.window(new)
        q.call(op="do", id=new, what="dismiss", by=1)
        undo = wait_for(lambda: q.window_of("qoo.widget.question"), "the way back")
        time.sleep(0.4)
        q.cmd("click", 1, undo["x"] + 265, undo["y"] + 31)
        wait_for(lambda: there() == [new] and chrome(q, new) == "trial", lambda: q.run("list"))


def test_off_the_list():
    """A saved one that was taken off is kept for a week, and put back from the list, or from the history."""
    with Session("off_the_list") as q:
        id = q.source(HEARS)
        q.kept(id)
        saved = lambda: [w["name"] for w in q.run("library")["widgets"] if w["mine"]]
        q.cmd("place", q.window(id)["id"], 20, 60)
        q.call(op="do", id=id, what="save", by=1)
        wait_for(saved, "it to be saved")
        w = gallery_of(q)
        def press(x, y):
            q.cmd("click", 1, w["x"] + x, w["y"] + y)
        press(437, 264) # Yours
        time.sleep(1)
        q.shot("yours")
        # What was the bin there opens its page, and takes nothing away.
        press(269, 473)
        gallery_shows(q, w, "its page", lambda image: image.crop((390, 160, 830, 195)).convert("L").getextrema()[1] > 200)
        assert saved() == ["Hears"]
        press(450, 520)
        time.sleep(0.6)
        q.shot("off-sure")
        press(690, 545)
        wait_for(lambda: not saved(), "it to be off the list")
        assert [x["id"] for x in q.run("list")["widgets"]] == [id], "that on the desktop is still there"
        press(690, 61) # History
        time.sleep(1)
        q.shot("off-history")
        press(780, 185)
        wait_for(lambda: saved() == ["Hears"], "it to be on the list again")
        assert not os.listdir(f"{q.dir}/data/off")
    async def run(hub, h):
        from hub import library
        kept = library.Kept.new({"version": 0})
        kept.add_version(HEARS)
        names = []
        for age in (8, 6):
            new, _ = library.save_mine(kept, by={"key": "c:1", "name": "1"})
            names.append(new.off("c:1"))
            at = time.time() - age * 86400
            os.utime(os.path.join(library.home(), "off", names[-1]), (at, at))
        library.expire_removed()
        assert os.listdir(os.path.join(library.home(), "off")) == names[1:], "how long they are kept"
        # Another of that name came meanwhile: nothing takes the place of anything.
        library.save_mine(kept)
        back = library.saved("off")[0].back()
        assert sorted(w.name for w in library.saved()) == ["Hears", "Hears 2"] and back.name == "Hears 2", [w.about for w in library.saved()]
    hub_alone(run, [somebody(1, admin=True)])


def test_given_with_its_name():
    """The file that is given to somebody says what it is called here; one that is written in some other way is given as it is."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
    from hub import library
    about = {"own": {"name": 'Ana\'s "bell" {1}', "about": "Rings: twice, and {again}", "icon": "bell"}}
    for source in (HEARS, HEARS.replace('name: "Hears"', "name: 'He\\'rs', about: 'name: \"x\"', icon: \"ear\""), HEARS.replace("{name:", "{ /* what it is } */ size: [1, 2], // {\n name:").replace("settings: {", "other: {name: \"inner\"}, settings: {")):
        new = library.dressed(source, about)
        says = library.meta(new)
        assert {k: says[k] for k in ("name", "about", "icon")} == about["own"], new[:400]
        assert new.split("export default")[1] == source.split("export default")[1]
        assert 'other: {name: "inner"}' in new or "inner" not in source
    for source in (HEARS.replace('name: "Hears"', "name: CALLED"), HEARS.replace("{name:", "{other: {name: \"inner\"}, name:"), HEARS.replace("export const widget = {", "export const widget = make({")):
        assert library.dressed(source, about) == source, library.dressed(source, about)[:300]
    assert library.dressed(HEARS, {}) == HEARS
    with Session("given") as q:
        id = q.source(HEARS)
        q.kept(id)
        q.run("name", id, "Doorbell")
        q.call(op="do", id=id, what="share", by=1)
        q.call(op="do", id=id, what="share-file", by=1)
        given = wait_for(lambda: [os.path.join(d, f) for d, _, fs in os.walk(q.env["HOME"]) if "/data" not in d for f in fs if f.endswith(".jsx") and "one.jsx" not in f], "the file")
        assert library.meta(open(given[0]).read())["name"] == "Doorbell" and "doorbell" in given[0], given
        again = q.source(open(given[0]).read())
        wait_for(lambda: q.window(again)["title"] == "Doorbell", lambda: q.about(again))


def test_read_by_older_and_newer():
    """What was saved before there were names and pictures is as it was; and what is written now has all that an older one reads."""
    async def run(hub, h):
        from hub import library
        mine, on = (os.path.join(library.home(), *p) for p in (("mine", "old"), ("on", "abc234")))
        for path, name, about in ((mine, "widget.jsx", {"settings": {"big": True}, "hosts": [], "agreed": []}), (on, "versions/1.jsx", {"version": 1, "name": "Hears", "icon": "ear", "settings": {}, "hosts": [], "agreed": [], "asks": []})):
            os.makedirs(os.path.dirname(os.path.join(path, name)))
            put(os.path.join(path, name), HEARS)
            put(os.path.join(path, "about.json"), json.dumps(about))
        old, = library.saved()
        assert old.name == "Hears" and not old.by and h.may(old, people[0]) and not h.may(old, people[1]) and old.told()["settings"] == {"big": True}, old.told()
        kept = library.Kept("abc234")
        assert kept.name == "Hears" and not library.given(kept.about) and not kept.picture() and library.last_asked(kept.about) is None
        # (It reads name and icon there, and what the file says of one that was saved.)
        kept.call(name="Doorbell", icon="bell")
        about = library.read_json(os.path.join(on, "about.json"), {})
        assert about["name"] == "Doorbell" and about["icon"] == "bell" and {"version", "settings", "hosts", "agreed", "asks"} <= set(about), about
        kept.add_version(HEARS.replace("Hears", "Other"))
        assert library.read_json(os.path.join(on, "about.json"), {})["name"] == "Doorbell"
        # Somebody has written nonsense there: then it is as if there were nothing.
        for own, picture in (([1], 3), ({"name": 7, "icon": ["x"]}, {"kind": "own"}), (None, {"kind": "own", "w": "x", "h": 1, "at": 1})):
            kept.about.update(own=own, picture=picture)
            assert library.given(kept.about) == {} and kept.picture() is None, (own, picture)
    people = [somebody(1, admin=True), somebody(2, "Kim")]
    hub_alone(run, people)


def test_named_at_home():
    """One on a desktop of somebody's own: what they called it, and what they asked for there, is for nobody else."""
    with Session("named_at_home") as q:
        h = Homes(q)
        id = q.call(op="add", id="todo", by=h.alex.cursor)["id"]
        h.at_home(id, h.alex)
        h.kept(id)
        q.run("name", id, "What I owe to whom")
        wait_for(lambda: h.titles(h.alex) == ["What I owe to whom"], lambda: h.titles(h.alex))
        wait_for(lambda: q.files(id) == ["home.json"], lambda: q.files(id))
        assert "owe" not in json.dumps(q.cmd("widgets", h.kim.cursor)), q.cmd("widgets", h.kim.cursor)
        kim = q.call(op="add", id="todo", by=h.kim.cursor)["id"]
        h.at_home(kim, h.kim)
        h.kept(kim)
        q.run("name", kim, "What I owe to whom")
        q.call(op="do", id=kim, what="duplicate")
        # (What somebody else calls theirs is not told by a number behind the name either.)
        wait_for(lambda: sorted(h.titles(h.kim)) == ["What I owe to whom", "What I owe to whom 2"], lambda: h.titles(h.kim))
        q.call(op="do", id=id, what="duplicate")
        wait_for(lambda: sorted(h.titles(h.alex)) == ["What I owe to whom", "What I owe to whom 2"], lambda: h.titles(h.alex))
        os.environ["QOO_WIDGETS_DATA"] = f"{q.dir}/data"
        sys.path.insert(0, os.path.dirname(os.path.realpath(os.path.join(FROM, "qoo-widgets"))))
        from hub import library
        kept = library.Kept(id)
        kept.about["asks"] = [{"version": 2, "text": "add what I owe to Kim", "by": "Alex", "at": 1}]
        kept.about["version"] = 2
        put(os.path.join(kept.dir, "versions", "2.jsx"), kept.source(1))
        new, _ = library.save_mine(kept)
        assert "last" not in new.about and "Kim" not in json.dumps(new.about), new.about


HELD = """
export const widget = {name: "Held", size: [300, 200]};
const KEYS = ["a", "d", "x", " ", "ArrowLeft", "ArrowUp"];
export default function Held() {
  const [now, setNow] = useStore("now", {});
  const [who, setWho] = useStore("who", []);
  const [all, setAll] = useState({});
  const held = useHeld();
  useKeys((key, e) => { if (!all[e.by.id]) setAll((was) => ({...was, [e.by.id]: e.by})); });
  const is = Object.fromEntries(Object.values(all).map((by) => [by.name, KEYS.filter((k) => held(k, by)).join("+")]));
  const any = KEYS.filter((k) => held(k)).join("+"), text = JSON.stringify([is, any]);
  useEffect(() => setNow({...is, any}), [text]);
  return <Col p={16} gap={8}><Box h={60} bg="fill" onClick={(e) => setWho((was) => [...was, [e.by.name, e.by.id, e.by.who]])}><Text>{text}</Text></Box><Input placeholder="Type" /></Col>;
}
"""


def test_keys_held():
    """What each of them holds down, and that none of it stays so when they cannot hold it any more."""
    with Session("held", env={"QOO_LOCK_PASSWORD": "open sesame"}) as q:
        id = q.source(HELD)
        w = q.kept(id)
        one, two = qoo_tests.Typist(q.s, *q.at(w, 40, 40)), qoo_tests.Typist(q.s, *q.at(w, 60, 40))
        name = {t: q.s.cursors()[t.cursor]["name"] for t in (one, two)}
        says = lambda **kw: wait_for(lambda: all(q.data(id).get("now", {}).get(k) == v for k, v in kw.items()), lambda: f"{kw}: {q.data(id)}")
        is_ = lambda t, keys: says(**{name[t]: keys})
        for t in (one, two):
            q.cmd("button", t.cursor, "left")
        # Two at a time, and another person's at the same time; they come up in any order.
        one.down("a")
        is_(one, "a")
        one.down("left")
        two.down("d")
        is_(one, "a+ArrowLeft")
        is_(two, "d")
        says(any="a+d+ArrowLeft")
        time.sleep(0.8) # (and stay so, whatever is repeated meanwhile)
        is_(one, "a+ArrowLeft")
        one.up("a")
        is_(one, "ArrowLeft")
        one.up("left")
        two.up("d")
        is_(one, "")
        says(any="")
        # The same key, whether Shift is down or not, when it goes down or when it comes up.
        one.down("shift", "a")
        is_(one, "a")
        one.up("shift")
        is_(one, "a")
        one.up("a")
        is_(one, "")
        # What they type goes elsewhere now.
        one.down("a")
        is_(one, "a")
        q.cmd("focus", one.cursor, "none")
        is_(one, "")
        one.up("a")
        q.cmd("click", one.cursor, *q.at(w, 40, 40))
        one.down("a")
        is_(one, "a")
        q.cmd("launcher", one.cursor, "open") # (Apps: that is where their keys go now, also with the finger still on this one)
        is_(one, "")
        one.up("a")
        q.cmd("launcher", one.cursor, "close")
        q.cmd("click", one.cursor, *q.at(w, 40, 40))
        # The screen is locked; who may not use it any more; the keyboard is pulled out; they are gone.
        one.down("a", "left")
        is_(one, "a+ArrowLeft")
        q.cmd("lock")
        is_(one, "")
        one.up("a", "left")
        q.cmd("type", 1, text="open sesame")
        q.cmd("key", 1, "Return")
        wait_for(lambda: not q.cmd("locked")["locked"], "it to be open")
        for t in (one, two):
            q.cmd("click", t.cursor, *q.at(w, 40, 40))
        one.down("a")
        is_(one, "a")
        one.line.close()
        is_(one, "")
        two.down("d", "up")
        is_(two, "d+ArrowUp")
        q.cmd("cursor-remove", two.cursor)
        says(any="")


def test_who_comes_back():
    """Somebody who goes and comes back is the same, whatever number they have then, and nobody else is."""
    with Session("back") as q:
        id = q.source(HELD)
        w = q.kept(id)
        def press(one):
            n = len(q.data(id).get("who", []))
            one.cmd("click", *one.spot("Held", 40, 40)) if isinstance(one, qoo_tests.Own) else q.cmd("click", one, *q.at(w, 40, 40))
            return wait_for(lambda: q.data(id).get("who", [])[n:], "a press")[0]
        ana = qoo_tests.Own(q.s, "Ana", "900x700")
        kim = qoo_tests.Own(q.s, "Kim", "900x700")
        first, other, desk = press(ana), press(kim), press(1)
        assert len({first[2], other[2], desk[2]}) == 3 and all(re.fullmatch("[0-9a-f]{16}", x[2]) for x in (first, other, desk)), (first, other, desk)
        q.cmd("audience", ana.id, "end")
        wait_for(lambda: not ana.now(), "them to be gone")
        robin = press(qoo_tests.Own(q.s, "Robin", "900x700")) # (who may get the number that is free now)
        again = press(qoo_tests.Own(q.s, "Ana", "900x700"))
        assert again[2] == first[2] and robin[2] not in (first[2], other[2], desk[2]), (first, again, robin)
        # And the one at the machine, when qoo starts anew.
        q.again()
        w = q.window(id)
        assert press(1)[2] == desk[2], q.data(id)


LAYERS = """
export const widget = {name: "Layers", size: [300, 260]};
export default function Layers() {
  const at = useRef({n: 0, to: null}), [done, setDone] = useStore("done", 0), [more, setMore] = useState(false);
  useFrame(done ? null : (dt) => { at.current.n++; at.current.to = pointers().map((p) => [p.by.name, Math.round(p.x), Math.round(p.y), p.down]); if (at.current.n === 40) setDone(at.current.to); }, 60);
  return <Box>
    <Box bg={["#224466", "#663355"]} />
    <Col p={14} gap={8}><Text weight="bold">Under it</Text><Box w={120} h={30} radius={8} bg="accent/40" onClick={() => setMore(!more)}><Text>{more ? "More" : "Less"}</Text></Box></Col>
    <Canvas LIVE draw={(c, {w, h, x, y}) => { const k = at.current.n * 4; c.fillStyle = "#ffcc33/80"; c.beginPath(); c.arc(20 + k, 60 + k, 30, 0, 7); c.fill(); c.fillStyle = "white"; c.fillRect(w - 40, h - 40, 40, 40); c.fillText(x + " " + y, 200, 30); }} />
    <Row left={60} top={150} w={160} h={60} radius={12} bg="surface" opacity={0.7} align="center" justify="center"><Text>Over it</Text></Row>
    <Canvas LIVE draw={(c) => { c.strokeStyle = "good"; c.lineWidth = 3; c.beginPath(); c.moveTo(10, 250); c.lineTo(10 + at.current.n * 5, 170); c.stroke(); }} />
  </Box>;
}
"""


def test_live_layers():
    """What is drawn by itself over a picture of the rest looks as if all of it was drawn: at the corners, over it and under it,
    and when what is under it changes."""
    from PIL import Image, ImageChops
    looks = {}
    for live in ("live", ""):
        with Session("layers" + live, env={"QOO_HEADLESS_SIZE": "800x600"}) as q:
            source = LAYERS.replace("LIVE", live)
            if not live: # (as it is in the end: otherwise each picture would need a new state)
                source = source.replace("useRef({n: 0", "useRef({n: 40").replace('useStore("done", 0)', 'useStore("done", 1)')
            id = q.source(source)
            w = q.kept(id)
            q.cmd("place", w["id"], 200, 180)
            w = wait_for(lambda: (w := q.window(id)) and (w["content"]["width"], w["content"]["height"]) == (300, 260) and w, "it to have opened")
            if live:
                q.cmd("move", 1, *q.at(w, 70, 60))
                assert wait_for(lambda: q.data(id).get("done"), "forty pictures") == [["1", 70, 60, False]], q.data(id)
            shots = []
            for step in ("there", "over", "pressed"):
                q.cmd("move", 1, *((5, 5) if step == "there" else q.at(w, 70, 60)))
                if step == "pressed":
                    q.cmd("button", 1, "left")
                    q.cmd("move", 1, 5, 5)
                time.sleep(0.4)
                q.shot(f"layers-{live or 'all'}-{step}")
                c = w["content"]
                shots.append(Image.open(f"{OUT}/layers-{live or 'all'}-{step}.png").convert("RGB").crop((c["x"] - 4, c["y"] - 4, c["x"] + c["width"] + 4, c["y"] + c["height"] + 4)))
            looks[live] = shots
    for a, b in zip(looks["live"], looks[""]):
        most = max(x[1] for x in ImageChops.difference(a, b).getextrema())
        assert a.size == b.size and most <= 2, most
    assert ImageChops.difference(looks["live"][0], looks["live"][2]).getbbox(), "a press changed nothing"


def library_source(name):
    with open(f"{HERE}/../library/{name}.jsx") as f:
        return f.read()


class Played:
    """A game with several people at it, which says what it knows."""

    TOLD = """
function useTold(g, more) {
  const [, set] = useStore("told", null);
  const now = {phase: g.phase, round: g.round, time: Math.ceil(g.time), turn: g.turn?.name ?? null, points: g.points, ...more?.(g),
    players: g.players.map((p) => ({name: p.name, color: p.color, seat: p.seat, points: p.points, bot: p.bot, agent: p.agent, away: p.away, out: p.out}))};
  const text = JSON.stringify(now);
  useEffect(() => set(JSON.parse(text)), [text]);
}
"""

    def __init__(self, q, source, more="null", often=False):
        """(`often`: also while nothing is to be seen but what moves by itself.)"""
        assert source.count("return <Game") == 1
        again = "const [, again] = useState(0); useInterval(() => again((n) => n + 1), 150); " if often else ""
        self.q, self.id = q, q.source(source.replace("return <Game", f"{again}useTold(game, {more}); return <Game") + self.TOLD)
        q.kept(self.id)
        size = [int(x) for x in re.search(r"size: \[(\d+), (\d+)\]", source).groups()]
        self.w = wait_for(lambda: (w := q.window(self.id)) and [w["content"]["width"], w["content"]["height"]] == size and w, lambda: q.window(self.id)) # (it opens)
        self.title = self.w["title"]

    def __getattr__(self, key):
        now = self.q.data(self.id).get("told") or {}
        if key not in ("phase", "round", "time", "turn", "points", "players", "board"):
            raise AttributeError(key)
        return now.get(key)

    def names(self, **which):
        return [p["name"] for p in self.players or [] if all(p[k] == v for k, v in which.items())]

    def one(self, name):
        return next((p for p in self.players or [] if p["name"] == name), None)

    def spot(self, who, x, y):
        return who.spot(self.title, x, y) if isinstance(who, Own) else self.q.at(self.w, x, y)

    def move(self, who, x, y):
        self.q.cmd("move", getattr(who, "cursor", who), *self.spot(who, x, y))

    def press(self, who, x=150, y=300):
        self.move(who, x, y)
        self.q.cmd("button", getattr(who, "cursor", who), "left")

    def alone(self, who):
        """They come in, wait for nobody and press the button: they play the computer."""
        cursor, size = getattr(who, "cursor", who), self.w["content"]
        self.press(who)
        time.sleep(1) # (a press right after the first is none)
        def button():
            for y in range(size["height"] - 20, size["height"] // 2, -14):
                self.move(who, size["width"] // 2, y)
                time.sleep(0.06)
                if self.q.s.cursors()[cursor]["shape"] == "pointer":
                    return True
        wait_for(button, "a button to play the computer")
        self.q.cmd("button", cursor, "left")

    def until(self, what, why, timeout=12):
        return wait_for(what, lambda: f"{why}: {self.q.data(self.id)}", timeout=timeout)

    def picture(self):
        """It alone, without the pointers, in its own points."""
        size = self.w["content"]
        return qoo_tests.shot_image(self.q.cmd("shot", "window", self.w["id"])).resize((size["width"], size["height"]))


class Heard(Played):
    """The same, heard at once: what is kept is written down a second later, which is too late to say that nothing has happened."""

    TOLD = """
function useTold(g, more) {
  const now = {phase: g.phase, round: g.round, turn: g.turn?.name ?? null, points: g.points, ...more?.(g),
    players: g.players.map((p) => ({name: p.name, seat: p.seat, points: p.points, bot: p.bot, away: p.away}))};
  const text = JSON.stringify(now);
  useEffect(() => console.log("heard " + text), [text]);
}
"""

    def now(self):
        with open(self.q.log) as f:
            lines = [x for x in f.read().split("\n")[:-1] if x.startswith("widget: heard ")]
        return json.loads(lines[-1].split("heard ", 1)[1]) if lines else {}

    def __getattr__(self, key):
        if key not in ("phase", "round", "turn", "points", "players", "board"):
            raise AttributeError(key)
        return self.now().get(key)

    def until(self, what, why, timeout=12):
        return wait_for(what, lambda: f"{why}: {self.now()}", timeout=timeout)

    def stays(self, why):
        """Nothing comes of what was done just now."""
        was = self.now()
        time.sleep(0.5)
        now = self.now()
        assert now == was, (why, was, now)

    def won(self, **by):
        """So often, each of them. (That is written down.)"""
        got = lambda: {x["name"]: x["won"] for x in self.q.data(self.id).get("standings", {"by": {}})["by"].values()}
        wait_for(lambda: got() == by, lambda: f"{by} to have won: {got()}")


def player_page(q):
    """A bound screen looking at the widget on the shared desktop."""
    page = OwnPage(q.s, "Ana")
    page.cmd("desktop", 1)
    return page


def test_page_draft():
    """The caret leaves, but the field keeps what only Ana had begun to write."""
    with Session("page-draft") as q:
        id = q.source(HEARS.replace("value={text} ", "")) # the field's own text, not the store's
        w = q.kept(id)
        ana = player_page(q)
        field = ana.spot(w["title"], 240, 162)
        ana.cmd("click", *field)
        q.cmd("type", ana.cursor, text="We could")
        wait_for(lambda: q.data(id).get("text") == "We could", "the first words")
        def line():
            return qoo_tests.shot_image(q.cmd("shot", "window", w["id"])).resize((300, 260)).crop((24, 154, 180, 181)).tobytes()
        typing = line()
        ana.visibility("away")
        time.sleep(4.5)
        assert line() == typing, "the caret went away early"
        wait_for(lambda: line() != typing, "the caret to leave the field", timeout=2)
        ana.visibility("front") # no click to give the field its focus again
        q.cmd("type", ana.cursor, text=" go")
        ana.cmd("key", "Return")
        assert wait_for(lambda: q.heard(id, "enter"), "the whole sentence") == [["enter", "We could go"]]


def test_page_held():
    """A page hidden with an arrow down comes back without it, with no key-up from the viewer."""
    with Session("page-held") as q:
        id = q.source(HELD)
        w = q.kept(id)
        ana = player_page(q)
        ana.cmd("click", *ana.spot(w["title"], 40, 40))
        ana.cmd("key", "Left", "down")
        held = lambda: q.data(id).get("now", {}).get("Ana")
        wait_for(lambda: held() == "ArrowLeft", "Ana to hold the arrow")
        ana.visibility("away")
        wait_for(lambda: held() == "", "the arrow to be released", timeout=8)
        ana.visibility("front")
        ana.cmd("key", "d", "down")
        wait_for(lambda: held() == "d", lambda: f"only the new key held: {q.data(id)}")


def test_page_drag():
    """The last viewer disconnects in a drag. The widget sees one cancelled end."""
    with Session("page-drag") as q:
        id = q.source(HEARS)
        w = q.kept(id)
        ana = player_page(q)
        ana.cmd("move", *ana.spot(w["title"], 60, 90))
        ana.cmd("button", "left", "down")
        ana.cmd("move", *ana.spot(w["title"], 100, 90))
        wait_for(lambda: q.heard(id, "drag"), "Ana to drag")
        ana.viewer.line.close()
        ends = lambda: [d for d in q.heard(id, "drag") if d[2] == "end"]
        wait_for(ends, "the abandoned drag to end", timeout=8)
        assert [d[4] for d in ends()] == [True], ends()


def page_round(q, two=False):
    """A timed round for one or a turn for Ana with Kim waiting."""
    source = """
export const widget = {name: "Round", size: [480, 420]};
export default function Round() {
  const game = useGame({RULES, press(g, p) { p.points++; }});
  return <Game of={game} draw={() => {}} />;
}
""".replace("RULES", "players: 2, turns: true" if two else "players: 1, time: 60, step() {}")
    g = Heard(q, source, """(g) => ({board: {paused: g.$.paused, time: g.time, notice: g.$.gap?.p.name ?? null,
        colors: g.players.map(p => p.color)}})""", often=not two)
    ana = player_page(q)
    g.press(ana)
    if two:
        g.press(q.s.new_cursor("Kim"))
    g.until(lambda: g.phase == "play", "the round to begin")
    g.press(ana)
    g.until(lambda: g.one("Ana")["points"] == 1, "a point for Ana")
    return g, ana


def leave_and_return(g, ana, two):
    players, colors = g.players, g.board["colors"]
    assert g.names() == (["Ana", "Kim"] if two else ["Ana"]), players
    ana.visibility("away")
    time.sleep(2)
    assert g.players == players and not g.board["paused"] and not g.board["notice"], g.now()
    ana.visibility("front")
    # A second absence has its own five seconds, even if the first timer would expire midway.
    ana.visibility("away")
    time.sleep(4.5)
    assert g.players == players and not g.board["paused"] and not g.board["notice"], g.now()
    g.until(lambda: g.names(away=True) == ["Ana"], "Ana alone to be away", timeout=2)
    if two:
        assert g.turn == "Ana" and g.board["notice"] == "Ana", g.now()
    else:
        g.until(lambda: g.board["paused"], "the round to pause", timeout=1)
        stopped = g.board["time"]
        assert 0 < stopped < 60, stopped
        time.sleep(1)
        assert g.board["time"] == stopped, g.now()
    ana.visibility("front")
    g.until(lambda: g.players == players, "the same places and points without another player", timeout=1)
    assert g.board["colors"] == colors and g.round == 1 and not g.board["notice"], g.now()
    if not two:
        assert g.board["time"] == stopped, g.now()
        g.press(ana)
        g.until(lambda: g.board["time"] < stopped, "play to resume")


def test_page_round_one():
    with Session("page-round-one") as q:
        g, ana = page_round(q)
        q.cmd("desktop", 1, 2) # nobody else is watching, so only one frame a second
        leave_and_return(g, ana, two=False)


def test_page_round_two():
    with Session("page-round-two") as q:
        leave_and_return(*page_round(q, two=True), two=True)


def test_page_second_device():
    """One viewer hidden for longer than five seconds, with another still in front."""
    with Session("page-second-device") as q:
        g, ana = page_round(q, two=True)
        second = qoo_tests.Wire(ana.told["socket"])
        q.cmd("audience", ana.id, "viewer", ana.name, "away")
        assert not ana.now()["sleeping"]
        time.sleep(5.5)
        assert g.names(away=False) == ["Ana", "Kim"] and not g.board["notice"], g.now()
        second.line.close()
        wait_for(lambda: ana.now()["sleeping"], "the last viewer to go")
        g.until(lambda: g.names(away=True) == ["Ana"], "Ana to be away without either viewer", timeout=7)
        ana.visibility("front")
        g.until(lambda: g.names(away=False) == ["Ana", "Kim"], "both back", timeout=1)


def api_game():
    """The one that API.md shows."""
    with open(f"{HERE}/../API.md") as f:
        text = f.read()
    return re.search(r"## Games.*?```jsx\n(.*?)```", text, re.S).group(1)


def test_game():
    """The game in API.md: coming in with a press, the computer's, points, somebody in the middle of it, going and
    coming back, the end, and who has won how often."""
    with Session("game") as q:
        stars = api_game()
        g = Played(q, stars.replace("time: 90", "time: 24").replace("- p.y) < 22", "- p.y) < (p.bot ? 22 : 60)")) # (and it is not left to chance)
        g.until(lambda: g.phase == "lobby" and len(g.players) == 3, "before anybody is in")
        ana, kim = Own(q.s, "Ana", "1000x800"), Own(q.s, "Kim", "1000x800")
        g.press(ana)
        time.sleep(0.4)
        assert g.phase == "lobby", "it began at the first press"
        g.press(kim)
        time.sleep(0.2)
        g.press(ana)
        g.until(lambda: g.phase == "play", "the second press begins it", timeout=6)
        assert g.names(bot=False) == ["Ana", "Kim"] and len(g.names(bot=True)) == 1 and g.round == 1, g.players
        g.until(lambda: max(p["points"] for p in g.players if p["bot"]) > 0, "a point for the computer")
        # Who points at them gets some.
        def about():
            for i in range(6):
                g.move(ana, 60 + (i * 97) % 380, 100 + (i * 161) % 400)
                time.sleep(0.4)
            return g.one("Ana")["points"] > 0
        g.until(about, "points for Ana")
        # A third one comes in, where the computer was.
        g.press(1, 200, 200)
        g.until(lambda: len(g.players) == 3 and not g.names(bot=True), "a third one")
        assert len({p["color"] for p in g.players}) == 3, g.players
        # One goes, and comes back with another number: it is theirs again.
        had = g.one("Ana")["points"]
        q.cmd("audience", ana.id, "end")
        g.until(lambda: g.one("Ana")["away"], "Ana to be away")
        ana = Own(q.s, "Ana", "1000x800")
        g.move(ana, 200, 300)
        g.until(lambda: not g.one("Ana")["away"] and g.one("Ana")["points"] >= had, "Ana to be back")
        assert len(g.players) == 3
        # The time is over.
        g.until(lambda: g.phase == "lobby", "the end", timeout=30)
        most = max(p["points"] for p in g.players)
        best = [p["name"] for p in g.players if p["points"] == most]
        by = {x["name"]: (x["won"], x["played"]) for x in q.data(g.id)["standings"]["by"].values()}
        assert by == {p["name"]: (int(p["name"] in best), 1) for p in g.players}, (by, g.players)
        time.sleep(1.6)
        g.press(kim)
        time.sleep(0.2)
        g.press(kim)
        g.until(lambda: g.phase == "play" and g.round == 2, "the next round")
        assert g.names(bot=False) == ["Kim"] and all(p["points"] < 5 for p in g.players), g.players


def frames(q, id):
    """How much of a processor a widget takes, in seconds so far."""
    with open(f"/proc/{q.window(id)['pid']}/stat") as f:
        v = f.read().rpartition(")")[2].split()
    return (int(v[11]) + int(v[12])) / os.sysconf("SC_CLK_TCK")


def test_game_rests():
    """It costs nothing while nobody plays, nobody can see it or nobody is there any more."""
    with Session("game-rests") as q:
        g = Played(q, api_game().replace("step(g, dt) {", "step(g, dt) { console.log('step');"))
        steps = lambda: open(q.log).read().count("widget: step")
        g.until(lambda: g.phase == "lobby", "before anybody is in")
        time.sleep(0.3)
        was = frames(q, g.id)
        time.sleep(1.5)
        assert steps() == 0 and frames(q, g.id) - was < 0.03, (steps(), frames(q, g.id) - was)
        kim = q.s.new_cursor("Kim")
        g.press(kim)
        g.press(kim)
        g.until(lambda: g.phase == "play", "it to begin")
        g.until(lambda: steps() > 20, "it to move")
        q.cmd("desktop", 1, 2)
        q.cmd("desktop", kim, 2)
        time.sleep(0.4)
        was = steps()
        time.sleep(0.8)
        assert steps() <= was + 1, "it goes on where nobody sees it"
        q.cmd("desktop", 1, 1)
        q.cmd("desktop", kim, 1)
        g.until(lambda: steps() > was + 20, "it to go on")
        q.cmd("cursor-remove", kim)
        g.until(lambda: g.names(away=True) == ["Kim"], "Kim to be away")
        time.sleep(5)
        was = steps()
        time.sleep(0.8)
        assert steps() == was, "it goes on with nobody there"
        g.press(1)
        g.until(lambda: steps() > was + 20, "a press to wake it")


SHARED = """
export const widget = {name: "Shared", size: [480, 420]};
export default function Shared() {
  const game = useGame({players: [1, 8], open: true, together: true, start(g) { g.found = []; }});
  const find = (i) => (e) => { const p = game.by(e); if (!p || game.found.includes(i)) return; game.found.push(i); p.points++; game.points += 10; if (game.found.length === 4) game.end("All found"); };
  return <Game of={game} how="Find all four."><Row p={20} gap={10}>{[0, 1, 2, 3].map((i) => <Box w={60} h={60} bg={game.found.includes(i) ? "good" : "raised"} onClick={find(i)}><Text>{i}</Text></Box>)}</Row></Game>;
}
"""


def test_game_together():
    """Something that all do together, made of elements: whoever presses takes part, nobody waits, it is kept, and the best is remembered."""
    with Session("game-together") as q:
        g = Played(q, SHARED, "(g) => ({board: g.found})")
        at = lambda i: (20 + 70 * i + 30, 46 + 50)
        g.until(lambda: g.phase == "play" and g.players == [], "it to be open")
        kim = q.s.new_cursor("Kim")
        g.press(1, *at(0))
        g.press(kim, *at(2))
        g.until(lambda: g.board == [0, 2] and g.names() == ["1", "Kim"] and g.points == 20, "one of each")
        time.sleep(1)
        q.again()
        g.w = q.window(g.id)
        g.press(1, *at(1))
        g.until(lambda: g.board == [0, 2, 1] and g.names(away=True) == ["Kim"] and len(g.players) == 2, "it to go on")
        g.press(1, *at(3))
        g.until(lambda: g.phase == "lobby", "the end")
        best = wait_for(lambda: q.data(g.id).get("best"), "the best")
        assert best == {"points": 40, "names": ["1", "Kim"]}, best
        time.sleep(1.7)
        g.press(1, 240, 300)
        g.until(lambda: g.phase == "play" and g.board == [] and g.names() == ["1"], "it to be there anew")


SEATS = """
export const widget = {name: "Seats", size: [480, 420]};
export default function Seats({settings}) {
  const game = useGame({players: [2, 3], start(g) { g.log = []; }, step(g, dt) {
      for (const p of g.players) if (p.way.x || p.way.y) { const s = p.name + " " + p.way.x + " " + p.way.y; if (!g.log.includes(s)) { g.log.push(s); p.points++; } }
    },
    press(g, p, x, y, e) { g.log.push(`${p.name} ${Math.round(x / g.w * 100)} ${Math.round(y / g.h * 100)} ${e.button}`); if (e.button === 2) g.out(p); },
    way(g, p, x, y) { g.log.push(`${p.name} goes ${x} ${y}`); } });
  return <Game of={game} how="Press." draw={(c, g) => g.players.forEach((p) => g.name(c, p, g.w / 2, 60 + p.seat * 40))} />;
}
"""


def test_game_seats():
    """Who is in and in what colour; all places taken; what each of them does with a finger and with keys; the last one left."""
    with Session("game-seats") as q:
        g = Played(q, SEATS, "(g) => ({board: g.log})")
        people = {n: q.s.new_cursor(n) for n in ("Ana", "Robin", "Sam")}
        color = lambda c: q.s.cursors()[c]["color"]
        while "Kim" not in people: # (the colours begin again after some: one has Ana's)
            c = q.s.new_cursor("Kim")
            if color(c) == color(people["Ana"]):
                people["Kim"] = c
            else:
                q.cmd("move", c, 5, 5)
        g.press(people["Ana"])
        time.sleep(0.2)
        g.press(people["Ana"]) # (alone it does not begin)
        time.sleep(1)
        assert g.phase == "lobby", "one person alone"
        g.press(people["Kim"])
        g.press(people["Robin"]) # (now all places are taken: it begins)
        g.until(lambda: g.phase in ("ready", "play"), "it to begin", timeout=4)
        g.press(people["Sam"])
        g.until(lambda: g.phase == "play", "it to begin")
        assert g.names() == ["Ana", "Kim", "Robin"] and g.names(bot=True) == [], g.players
        colors = [g.one(n)["color"] for n in ("Ana", "Kim", "Robin")]
        assert colors[0] == color(people["Ana"]) and colors[2] == color(people["Robin"]) and len(set(colors)) == 3, colors
        # A press on the field is theirs alone, wherever it is (the line with the names is 46 high).
        w, h = 480, 420 - 46
        g.press(people["Kim"], 120, 46 + h * 0.5)
        g.until(lambda: "Kim 25 50 0" in g.board, "a press")
        assert not any(x.startswith("Sam") for x in g.board), g.board
        # A finger that slides is a way to go, and keys are, too; the arrows are seen for as long as they are held.
        me = qoo_tests.Typist(q.s, *q.at(g.w, 240, 200))
        q.cmd("drag", people["Ana"], *q.at(g.w, 100, 200), *q.at(g.w, 160, 204))
        g.until(lambda: "Ana goes 1 0" in g.board and "Ana goes 0 1" not in g.board, "a slide")
        q.cmd("key", people["Robin"], "Up", "down")
        g.until(lambda: "Robin goes 0 -1" in g.board and "Robin 0 -1" in g.board, "an arrow")
        q.cmd("key", people["Robin"], "Up", "up")
        # Two are out: the last one has won.
        for n in ("Ana", "Robin"):
            g.move(people[n], 200, 200)
            q.cmd("button", people[n], "right")
        g.until(lambda: g.phase == "lobby", "the end")
        by = {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()}
        assert by == {"Ana": 0, "Kim": 1, "Robin": 0}, by
        assert me


NAMED = """
export const widget = {name: "Named", size: [480, 420]};
export default function Named() {
  const game = useGame({players: [2, 4], start() {}, step() {}, press(g, p, x, y, e) {
      if (e.button === 2) { if (x < g.w / 2) g.end(p); else setBroken(true); } } });
  const [broken, setBroken] = useState(false);
  if (broken) throw new Error("that was it");
  return <Game of={game} how="Press." draw={(c, g) => g.players.forEach((p) => g.name(c, p, g.w * 0.8, 20 + p.seat * 30))} />;
}
"""


def test_game_names():
    """Whose name stands in the field does not have it beside their pointer as well: not for an agent, for who only watches or
    has another colour there, nor anywhere else or after the round."""
    from PIL import Image
    with Session("game-names") as q:
        g = Played(q, NAMED)
        share, _, _, raw = an_agent(q, "windows=all", "Finch")
        color = lambda c: q.s.cursors()[c]["color"]
        ana = q.s.new_cursor("Ana")
        kim = None
        while kim is None: # (the colours begin again after some: one has Ana's)
            c = q.s.new_cursor("Kim")
            kim = c if color(c) == color(ana) else None
            q.cmd("move", c, 5, 5)
        sam, own = q.s.new_cursor("Sam"), Own(q.s, "Robin", "1000x800")
        at = {}
        def put(who, x, y):
            at[who] = (x, y)
            if who == share["cursor"]:
                x, y = q.at(g.w, x, y)
                assert raw(f"move {who} {round(x)} {round(y)}")["ok"]
            else:
                g.move(who, x, y)
        def tag(who, where=None):
            """Is their name there, in their colour, below and to the right of where they point?"""
            if where:
                picture, (x, y) = where.picture(), where.spot(g.title, *at[who])
            else:
                q.shot("game-names")
                picture = Image.open(f"{OUT}/game-names.png").convert("RGB")
                x, y = (q.s.cursors()[who][k] for k in "xy")
            want = [int(color(who)[i:i + 2], 16) for i in (1, 3, 5)]
            return max(abs(a - b) for a, b in zip(picture.getpixel((round(x) + 17, round(y) + 36)), want)) < 16
        tags = lambda where=None: "".join("FAKS"[i] if tag(who, where) else "-" for i, who in enumerate((share["cursor"], ana, kim, sam)))
        for who, x, y in ((share["cursor"], 40, 80), (ana, 40, 160), (kim, 40, 240), (sam, 40, 320)):
            put(who, x, y)
        g.until(lambda: tags() == "FAKS", "a name beside each pointer before it begins")
        x, y = q.at(g.w, 40, 80)
        assert raw(f"click {share['cursor']} {round(x)} {round(y)}")["ok"]
        for who in (ana, kim):
            g.press(who, *at[who])
            time.sleep(0.2)
        g.press(ana, *at[ana])
        g.until(lambda: g.phase == "play" and g.names() == ["Finch", "Ana", "Kim"], "the three of them to play")
        assert g.one("Ana")["color"] == color(ana) and g.one("Kim")["color"] != color(kim), g.players
        g.until(lambda: tags() == "F-KS", "only Ana's to be gone")
        assert wait_for(lambda: tags(own) == "F-KS", lambda: tags(own)), "on the screen of somebody else"
        # Beside the widget it is there, and back in it it is gone again.
        put(ana, -60, 160)
        g.until(lambda: tag(ana), "Ana's name outside of it")
        put(ana, 60, 160)
        g.until(lambda: not tag(ana), "it to be gone again")
        # After the round.
        q.cmd("button", ana, "right")
        g.until(lambda: g.phase == "lobby", "the end")
        g.until(lambda: tag(ana) and tag(ana, own), "Ana's name after the round")
        # If the widget goes wrong, or ends.
        def again():
            time.sleep(1.6)
            for who in (ana, kim):
                g.press(who, *at[who])
                time.sleep(0.2)
            g.press(ana, *at[ana])
            g.until(lambda: g.phase == "play" and not tag(ana), "the next round")
        again()
        put(ana, 300, 160)
        g.until(lambda: not tag(ana), "it to be gone there, too")
        q.cmd("button", ana, "right")
        g.until(lambda: tag(ana), "Ana's name over what went wrong")
        g = Played(q, NAMED)
        put(ana, 40, 160)
        put(kim, 40, 240)
        again()
        q.run("remove", g.id)
        g.until(lambda: tag(ana), "Ana's name where the widget was")


WAITS = """
export const widget = {name: "Waits", size: [480, 420]};
export default function Waits() {
  const game = useGame({players: [2, 8], start(g) { g.log = []; }, step() {}, join(g, p) { [p.x, p.y] = g.free(); g.log.push(p.name); },
    press(g, p, x, y, e) { if (e.button === 2) g.end(g.players[0]); else { p.points += 7; if (x > g.w / 2) g.out(p, 3); } } });
  return <Game of={game} how="Press." />;
}
"""


def test_game_out_for_a_while():
    """Somebody is out for some seconds: the line with everybody in it counts them, and still says that they lead."""
    from PIL import Image
    with Session("game-out") as q:
        g = Played(q, WAITS, "(g) => ({board: {log: g.log, rest: g.players.map((p) => Math.ceil(p.backIn))}})")
        kim = q.s.new_cursor("Kim")
        g.press(1, 100, 300)
        g.press(kim, 100, 380)
        g.press(1, 100, 300)
        g.until(lambda: g.phase == "play", "it to begin")
        def line(name):
            """How much of their colour is in that line, and of the crown's."""
            q.shot(f"game-out-{name}")
            (x, y), want = q.at(g.w, 0, 0), [int(g.one("1")["color"][i:i + 2], 16) for i in (1, 3, 5)]
            picture = Image.open(f"{OUT}/game-out-{name}.png").convert("RGB").crop((round(x), round(y), round(x) + 480, round(y) + 43))
            like = lambda want: sum(n for n, p in picture.getcolors(1 << 20) if max(abs(a - b) for a, b in zip(p, want)) < 24)
            return like(want), like([255, 210, 63])
        full, crown = line("in")
        assert full > 150 and not crown, (full, crown)
        g.press(1, 400, 300)
        g.until(lambda: g.one("1")["out"] and g.board["rest"] == [3, 0], "1 to be out")
        empty, crown = line("out")
        assert empty < full / 3 and crown > 25, (full, empty, crown)
        assert g.phase == "play", "it ended, with one of two out for a moment"
        g.press(1, 100, 300) # (nothing)
        g.until(lambda: g.board["rest"] == [1, 0], "the seconds")
        g.until(lambda: not g.one("1")["out"] and g.board["log"] == ["1", "Kim", "1"], "1 to come in anew")
        assert g.one("1")["points"] == 7 and line("back")[0] > 150, (g.players, line("back"))


def test_game_ranks():
    """All of them are in the ranking, also in a small widget; the line with everybody in it ends where the widget does; and
    nobody begins where somebody points."""
    from PIL import Image, ImageChops
    for w, h in ((480, 420), (360, 480), (300, 346), (234, 300)):
        with Session(f"game-ranks-{w}") as q:
            g = Played(q, WAITS.replace("[480, 420]", f"[{w}, {h}]").replace("join(g, p) { ", "join(g, p) { g.at = pointers().map((q) => [q.x / WIDE, (q.y - 46) / HIGH]); ").replace("WIDE", str(w)).replace("HIGH", str(h - 46)),
                       "(g) => ({board: g.players.map((p) => [p.x / g.w, p.y / g.h])})")
            people = [1] + [q.s.new_cursor(n) for n in ("Ana", "Kim", "Robin", "Alex", "Sam", "Bea", "Kai")]
            for who in people:
                g.press(who, w * 0.45, h * 0.55)
            g.until(lambda: g.phase == "play" and len(g.players) == 8, "all of them to play")
            near = min(math.hypot((x - 0.45) * w, (y - (h * 0.55 - 46) / (h - 46)) * (h - 46)) for x, y in g.board)
            assert near > 0.16 * w, (near, g.board)
            colors = [p["color"] for p in g.players]
            def dots(name, box):
                """How much of each one's colour is to be seen there."""
                q.shot(name)
                x, y = q.at(g.w, 0, 0)
                picture = Image.open(f"{OUT}/{name}.png").convert("RGB").crop((round(x) + box[0], round(y) + box[1], round(x) + box[2], round(y) + box[3]))
                seen = picture.getcolors(1 << 20)
                return [sum(n for n, p in seen if max(abs(a - int(c[i:i + 2], 16)) for a, i in zip(p, (1, 3, 5))) < 20) for c in colors]
            there = dots(f"game-ranks-{w}-line", (0, 0, w - 8, 43))
            assert min(there) > 0.7 * max(there) > 50, ("somebody is not in the line, or only half", there)
            # (All have the same points: so it is the first letter that makes one look different from the next.)
            x, y = (round(v) for v in q.at(g.w, 0, 0))
            picture, marks = Image.open(f"{OUT}/game-ranks-{w}-line.png").convert("RGB").crop((x, y, x + w, y + 43)), []
            for c in colors:
                like = picture.convert("RGB").point([255 if abs(v - int(c[i:i + 2], 16)) < 40 else 0 for i in (1, 3, 5) for v in range(256)]).convert("L").point(lambda v: 255 if v > 250 else 0)
                marks.append(like.crop(like.getbbox()))
            letters = [p["name"][0] for p in g.players]
            differ = lambda a, b: a.size != b.size or sum(n for n, v in ImageChops.difference(a, b).getcolors() if v) > 5
            for i, k in ((i, k) for i in range(8) for k in range(i)):
                assert letters[i] == letters[k] or differ(marks[i], marks[k]), ("no letter to tell them apart by", w, letters[i], letters[k])
            for i, who in enumerate(people): # (each has other points)
                for _ in range(i % 3 + 1):
                    g.press(who, w * 0.3, h * 0.5)
            for who in people:
                q.cmd("move", who, 5, 5)
            time.sleep(0.2)
            g.move(1, w * 0.3, h * 0.97)
            q.cmd("button", 1, "right")
            g.until(lambda: g.phase == "lobby", "the end")
            time.sleep(4.5) # (and nothing flies any more)
            there = dots(f"game-ranks-{w}-end", (0, 47, w, h))
            assert min(there) >= 24, ("somebody is not in the ranking", there)


def test_game_hold():
    """Somebody who keeps their finger where it is for a while: what they do then begins when they let go."""
    source = """
export const widget = {name: "Hold", size: [480, 420]};
export default function Hold() {
  const game = useGame({players: [1, 2], turns: true, start(g) { g.log = []; }, press(g) { g.since = g.now; }, release(g) { g.log.push(g.now - g.since); } });
  return <Game of={game} how="Press." draw={(c, g) => g.name(c, g.turn, g.w / 2, 60)} />;
}
"""
    with Session("game-hold") as q:
        g = Played(q, source, "(g) => ({board: g.log})")
        g.press(1)
        g.press(1)
        g.until(lambda: g.phase == "play", "it to begin")
        g.move(1, 150, 300)
        q.cmd("button", 1, "left", "down")
        time.sleep(0.8)
        q.cmd("button", 1, "left", "up")
        g.until(lambda: g.board and g.board[0] >= 750, "the time it was held")


def test_game_away():
    """Turns with somebody away: nobody goes on for them at once, and once they are back the computer does not wait either."""
    source = """
export const widget = {name: "Turns", size: [480, 420]};
export default function Turns() {
  const go = (g, p) => { g.log.push(p.name); g.next(); };
  const game = useGame({players: [3, 3], bots: true, turns: true, start(g) { g.log = []; }, press: go, bot: go});
  return <Game of={game} how="Press." draw={(c, g) => g.name(c, g.turn, g.w / 2, 60)} />;
}
"""
    with Session("game-away") as q:
        g = Played(q, source, "(g) => ({board: g.log})")
        ana, kim = Own(q.s, "Ana", "1000x800"), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim):
            g.press(one)
            time.sleep(0.2)
        g.press(ana)
        g.until(lambda: g.phase == "play", "it to begin")
        bot = g.names(bot=True)[0]
        time.sleep(0.5)
        g.press(ana)
        g.until(lambda: g.board == ["Ana"] and g.turn == "Kim", "Ana's")
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        time.sleep(2)
        assert g.board == ["Ana"], g.board
        kim = Own(q.s, "Kim", "1000x800")
        g.move(kim, 200, 300)
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        g.press(kim)
        g.until(lambda: g.board == ["Ana", "Kim", bot] and g.turn == "Ana", "the computer's", timeout=4)


def test_game_waits_for_somebody():
    """Whose turn it is can have gone. Two who wait for that see how long it takes until the computer goes on for them; one
    alone is asked. So it stays until they are back, also when qoo starts anew."""
    source = lambda name, n: """
export const widget = {name: "NAME", size: [440, 420]};
export default function Turns() {
  const go = (g, p) => { g.log.push(p.name); g.next(); };
  const game = useGame({players: [N, N], bots: true, turns: true, start(g) { g.log = []; }, press: go, bot: go});
  return <Game of={game} how="Press." draw={(c, g) => { console.log("NAME draws"); g.name(c, g.turn, g.w / 2, 60); }} />;
}
""".replace("NAME", name).replace("N, N", f"{n}, {n}")
    # (What is told draws it anew, too: so the seconds in fives.)
    told = "(g) => ({board: {log: g.log, auto: g.players.filter((p) => p.auto).map((p) => p.name), gap: g.$.gap && [g.$.gap.p.name, Math.ceil(g.$.gap.left / 5) * 5, g.$.gap.ask], said: g.$.hint?.first ? g.$.hint.text : undefined}})"
    with Session("game-waits") as q:
        three, two = (Played(q, source(name, n), told) for name, n in (("Three", 3), ("Two", 2)))
        q.cmd("place", two.w["id"], 30, 60)
        q.cmd("place", three.w["id"], 1000, 60) # (nobody is in the middle of the screen, where a pointer begins)
        bea, ana, kim = (q.s.new_cursor(n) for n in ("Bea", "Ana", "Kim"))
        for g, people in ((three, (bea, ana, kim)), (two, (bea, ana))):
            for who in people:
                g.press(who, 200, 300)
                time.sleep(0.2)
            g.until(lambda: g.phase == "play" and g.turn == "Bea", "to begin with who came first")
        draws = lambda: [open(q.log).read().count(f"{name} draws") for name in ("Three", "Two")]
        button = lambda who=ana: two.press(who, 300, 22) # (in the line above the field)
        q.cmd("cursor-remove", bea)
        gone = time.time()
        time.sleep(0.3)
        button() # (that was for the field)
        two.until(lambda: two.board["gap"] == ["Bea", 0, True], "to be asked")
        three.until(lambda: three.board["gap"] == ["Bea", 25, False], "its seconds")
        # Only these are drawn, and nothing where nobody sees it.
        time.sleep(1.5)
        was, since = draws(), time.time()
        time.sleep(4)
        now = draws()
        assert now[1] == was[1] and 2 <= now[0] - was[0] <= time.time() - since + 2, (was, now)
        for who in (1, ana, kim):
            q.cmd("desktop", who, 2)
        time.sleep(1.2)
        was = draws()
        time.sleep(3)
        assert sum(draws()) - sum(was) == 0, (was, draws())
        for who in (1, ana, kim):
            q.cmd("desktop", who, 1)
        three.until(lambda: three.board["auto"] == ["Bea"], "the computer to go on for Bea", timeout=30)
        assert time.time() - gone > 23, time.time() - gone
        three.until(lambda: three.board["log"] == ["Bea"] and three.turn == "Ana", "what it does")
        time.sleep(3)
        assert two.board == {"log": [], "auto": [], "gap": ["Bea", 0, True]} and two.turn == "Bea", two.board
        # Somebody wants it to, and it stays so. (Who only watches does not, and learns who can.)
        button(kim)
        two.until(lambda: two.board.get("said") == "Ana can choose that.\nPress below to play for Bea", "who can say so")
        two.until(lambda: not two.board.get("said"), "the question to be there again", timeout=4)
        assert two.board["auto"] == [] and two.turn == "Bea", two.board
        button()
        two.until(lambda: two.board["log"] == ["Bea"] and two.board["auto"] == ["Bea"] and two.turn == "Ana", "the computer to go on")
        two.press(ana, 200, 200)
        two.until(lambda: two.board["log"] == ["Bea", "Ana", "Bea"] and two.turn == "Ana", "it to go on with that", timeout=4)
        # With three of them the next one goes: now only one is left, who is asked as well.
        three.press(ana, 200, 200)
        three.until(lambda: three.turn == "Kim", "Ana's turn to be over")
        q.cmd("cursor-remove", kim)
        three.until(lambda: three.board["gap"] == ["Kim", 0, True] and three.board["auto"] == ["Bea"], "to be asked about Kim")
        # qoo starts anew: both are as they were.
        q.again()
        for g in (three, two):
            g.w = q.window(g.id)
        bea, ana = q.s.new_cursor("Bea"), q.s.new_cursor("Ana") # (Bea points at neither for now)
        two.press(ana, 200, 200) # (that is hers)
        two.until(lambda: two.board["auto"] == ["Bea"] and two.board["log"] == ["Bea", "Ana", "Bea", "Ana", "Bea"], "the computer still to play for Bea")
        three.move(ana, 200, 200)
        three.until(lambda: three.board["gap"] == ["Kim", 0, True] and three.board["auto"] == ["Bea"], "to be asked about Kim again")
        # Who is back goes on from there.
        two.move(bea, 200, 200)
        two.until(lambda: two.board["auto"] == [] and not two.one("Bea")["away"], "Bea to be back")
        two.press(ana, 200, 200)
        two.until(lambda: two.turn == "Bea", "Ana's turn to be over")
        time.sleep(2)
        assert two.board["log"][5:] == ["Ana"] and two.board["gap"] is None, "the computer goes on for who is there"
        two.press(bea, 200, 200)
        two.until(lambda: two.board["log"][5:] == ["Ana", "Bea"], "Bea's own")


def test_within_the_clip():
    """What moves behind a clip is painted again only as far as the clip lets it through; what comes after the clip, all of it."""
    source = """
export const widget = {name: "Clip", size: [400, 300]};
export default function Clip() {
  const n = useRef(0);
  const draw = useCallback((c) => {
    const x = 20 + (n.current++ % 20) * 4;
    c.save(); c.beginPath(); c.rect(x, 100, 40, 40); c.clip();
    c.fillStyle = "#3366ff"; c.fillRect(0, 0, 400, 300);
    c.fillStyle = "#ff8800"; c.fill("M0 0L400 0L400 120L0 120Z");
    c.fillStyle = "white"; c.fillText("Something long that goes on and on and on", 0, 110);
    c.restore();
    if (n.current > 30 && n.current % 2) c.fillRect(350, 250, 10, 10);
  }, []);
  useFrame(() => {}, 10);
  return <Canvas live draw={draw} />;
}
"""
    with Session("within_the_clip") as q:
        own = q.env.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
        said = os.path.join(q.dir, "said")
        with open(f"{q.dir}/aloud", "w") as f:
            f.write(f'#!/bin/sh\nexec env WAYLAND_DEBUG=client "{own}" "$@" 2>"{said}-$QOO_WIDGET_ID"\n')
        os.chmod(f"{q.dir}/aloud", 0o755)
        q.stop()
        q.env["QOO_WIDGET_BIN"] = f"{q.dir}/aloud"
        q.serve()
        id = q.source(source)
        sizes = lambda: [(int(w), int(h)) for w, h in re.findall(r"damage_buffer\(-?\d+, -?\d+, (\d+), (\d+)\)", open(f"{said}-{id}").read())]
        few = lambda: [s for s in sizes() if s[0] < 130 and s[1] < 56] # (from the last place of it to the first is the most)
        wait_for(lambda: len(few()) > 15, lambda: f"only a little of it to be painted: {sizes()}")
        wait_for(lambda: len([s for s in sizes() if s[0] > 200 and s[1] > 100]) > 8, lambda: f"what is beside the clip, too: {sizes()}")


def test_game_field_is_free():
    """What there is to say while they play is above the field and never on it: who is back, what to do, that somebody is away;
    and it is gone after a moment."""
    from PIL import Image, ImageChops
    source = lambda name, how: """
export const widget = {name: "NAME", size: [360, 420]};
export default function Free() {
  const game = useGame({HOW, start() {}, press() {}});
  return <Game of={game} how="Do what there is to do." draw={(c, g) => { c.fillStyle = "#203040"; c.fillRect(0, 0, g.w, g.h); }} />;
}
""".replace("NAME", name).replace("HOW", how)
    with Session("game-free") as q:
        def look(g, name):
            """The line above, and the lower part of the field (above that there is the colour of whose turn it is)."""
            q.shot(f"game-free-{name}")
            x, y = (round(v) for v in q.at(g.w, 0, 0))
            picture = Image.open(f"{OUT}/game-free-{name}.png").convert("RGB")
            return picture.crop((x + 2, y + 2, x + 300, y + 42)), picture.crop((x + 16, y + 160, x + 344, y + 404))
        plain = lambda field: len(field.getcolors(1 << 20)) == 1
        same = lambda a, b: ImageChops.difference(a, b).getbbox() is None
        # A puzzle for all: what to do, as long as nobody is at it.
        g = Played(q, source("Puzzle", "players: [1, 8], open: true"))
        g.until(lambda: g.phase == "play", "it to be there")
        q.cmd("move", 1, 5, 5)
        time.sleep(0.5)
        how, field = look(g, "how")
        assert plain(field), "what to do lies over the field"
        g.press(1, 180, 300)
        g.until(lambda: g.names() == ["1"], "1 to be in it")
        q.cmd("move", 1, 5, 5)
        time.sleep(0.5)
        line, field = look(g, "one")
        assert plain(field) and not same(how, line), "the line says the same"
        q.run("remove", g.id)
        # With turns: back again, and away.
        g = Played(q, source("Turns", "players: [3, 3], turns: true, bot() {}"))
        people = {n: q.s.new_cursor(n) for n in ("Ana", "Kim", "Robin")}
        for who in people.values():
            g.press(who, 180, 100)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.turn == "Ana", "to begin")
        for who in people.values():
            q.cmd("move", who, 5, 5)
        time.sleep(0.5)
        before, field = look(g, "before")
        assert plain(field)
        q.cmd("cursor-remove", people["Kim"])
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        kim = q.s.new_cursor("Kim")
        g.move(kim, 180, 60)
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        back, field = look(g, "back")
        assert plain(field) and not same(before, back), "that Kim is back"
        q.cmd("move", kim, 5, 5)
        wait_for(lambda: same(before, look(g, "after")[0]), "everybody in the line again", timeout=5)
        q.cmd("cursor-remove", people["Ana"])
        g.until(lambda: g.one("Ana")["away"], "Ana to be away")
        time.sleep(0.5)
        away, field = look(g, "away")
        assert plain(field) and not same(before, away), "that Ana is away"


def test_game_turns():
    """Four in a row: turns, the computer, somebody who takes its place, a game that goes on when qoo starts anew."""
    with Session("game-turns") as q:
        g = Played(q, library_source("fourinarow"), "(g) => ({board: g.board})")
        k = (460 - 24) / 460
        col = lambda c: 12 + (13 + (c + 0.5) * 62) * k
        count = lambda: sum(v >= 0 for v in g.board or [])
        def drop(who, c):
            n = count()
            g.press(who, col(c), 300)
            g.until(lambda: count() > n, f"a piece in {c}")
            time.sleep(0.9)
        def after(board, c, who):
            r = next((r for r in range(5, -1, -1) if board[r * 7 + c] < 0), None)
            return None if r is None else board[:r * 7 + c] + [who] + board[r * 7 + c + 1:]
        def four(b, who):
            return any(all(0 <= r + i * dr < 6 and 0 <= c + i * dc < 7 and b[(r + i * dr) * 7 + c + i * dc] == who for i in range(4))
                       for r in range(6) for c in range(7) for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)))
        # One alone: it waits for a second one, also if the same one presses again. For the computer there is a button.
        g.press(1)
        time.sleep(1)
        g.press(1)
        g.press(1, 230, 380)
        time.sleep(1)
        assert g.phase == "lobby", "it does not wait for a second one"
        g.press(1, 230, 421)
        # That one does not let three become four.
        g.until(lambda: g.phase == "play" and g.turn == "1", "to begin with the one who came first")
        bot = g.names(bot=True)[0]
        for n in range(1, 4):
            drop(1, 0 if g.board[14] < 0 else 1)
            g.until(lambda: count() == 2 * n and g.turn == "1", "its answer")
            time.sleep(0.6)
            assert not any(b and four(b, 0) for b in (after(g.board, c, 0) for c in range(7))), g.board
        # Kim sits down where the computer was. What is not their turn does nothing.
        kim = q.s.new_cursor("Kim")
        g.press(kim, col(3), 300)
        g.until(lambda: g.names() == ["1", "Kim"] and not g.names(bot=True), f"Kim in place of {bot}")
        g.press(kim, col(3), 300)
        time.sleep(0.8)
        assert count() == 6 and g.turn == "1", (count(), g.turn)
        # (A finger comes down on one column and slides to another: that is the one.)
        q.cmd("move", 1, *q.at(g.w, col(1), 300))
        q.cmd("button", 1, "left", "down")
        q.cmd("move", 1, *q.at(g.w, col(5), 300))
        time.sleep(0.3)
        assert count() == 6, g.board
        q.cmd("button", 1, "left", "up")
        g.until(lambda: count() == 7 and g.board[35 + 5] == 0 or g.board[28 + 5] == 0, "a piece where it was let go")
        time.sleep(0.9)
        assert g.turn == "Kim"
        # qoo starts anew: it goes on, and each has their own place again.
        before = g.board
        q.again()
        g.w = q.window(g.id)
        g.until(lambda: g.phase == "play" and g.board == before and g.turn == "Kim", "the same game")
        g.press(1, col(5), 300) # (not theirs)
        g.until(lambda: not g.one("1")["away"] and g.one("Kim")["away"], "the one at the machine to be back")
        assert q.s.new_cursor("Kim") == kim
        drop(kim, 5)
        assert g.turn == "1" and len(g.players) == 2, g.players
        # By the keys as well.
        drop(1, 5)
        g.move(kim, col(6), 300)
        q.cmd("button", kim, "right")
        n = count()
        for key in ("Left", "Left", "Down"):
            q.cmd("key", kim, key)
        g.until(lambda: count() == n + 1 and g.turn == "1", "a piece by the keys")
        # On to four of them, by the shortest way there is from here.
        def way(b, who, left):
            for c in range(7) if left else ():
                b2 = after(b, c, who)
                if b2 and four(b2, who):
                    if who == 0:
                        return [c]
                elif b2 and (rest := way(b2, 1 - who, left - 1)) is not None:
                    return [c, *rest]
        moves = next(m for m in (way(g.board, 0, n) for n in (1, 3, 5, 7)) if m)
        for i, c in enumerate(moves[:-1]):
            drop((1, kim)[i % 2], c)
        g.press(1, col(moves[-1]), 300)
        g.until(lambda: g.phase == "lobby", "the end")
        data = q.data(g.id)
        assert data.get("game") is None and {x["name"]: x["won"] for x in data["standings"]["by"].values()} == {"1": 1, "Kim": 0}, data


def test_game_agent():
    """An agent sits down like everybody else, is shown as one, and plays in its turn."""
    with Session("game-agent") as q:
        g = Played(q, library_source("fourinarow"), "(g) => ({board: g.board})")
        k = (460 - 24) / 460
        col = lambda c: 12 + (13 + (c + 0.5) * 62) * k
        count = lambda: sum(v >= 0 for v in g.board or [])
        share, _, _, raw = an_agent(q, "windows=all", "Finch")
        def click(c):
            x, y = q.at(g.w, col(c), 300)
            return raw(f"click {share['cursor']} {round(x)} {round(y)}")
        g.press(1)
        time.sleep(0.2)
        r = click(4)
        assert r["ok"], r
        g.until(lambda: g.phase == "play" and g.turn == "1", "it to begin with the two of them")
        finch = g.players[1]
        assert finch["name"] == "Finch" and finch["agent"] and not finch["bot"] and not g.one("1")["agent"], g.players
        click(4) # (not its turn)
        time.sleep(0.8)
        assert count() == 0, g.board
        g.press(1, col(3), 300)
        g.until(lambda: count() == 1 and g.turn == "Finch", "a piece")
        time.sleep(0.9)
        click(4)
        g.until(lambda: count() == 2 and g.board[35 + 4] == 1 and g.turn == "1", "the agent's")
        time.sleep(0.9)
        q.shot("game-agent")


def test_game_snakes():
    """Snakes, in a small widget, with four people: each one's goes where they point, with a finger and with keys; one runs into
    another and is there again; somebody in the middle of it and somebody who goes away and comes back; who has won is kept."""
    with Session("game-snakes") as q:
        source = library_source("snakes").replace("size: [480, 560]", "size: [360, 480]").replace("value: 2 }", "value: 0.8 }").replace("value: 5 }", "value: 3 }")
        source = source.replace("  const game = useGame({", "  const [, again] = useState(0);\n  useInterval(() => again((n) => n + 1), 100);\n  const game = useGame({")
        g = Played(q, source, "(g) => ({board: Object.fromEntries(g.players.map((p) => [p.name, [p.x / g.w, p.y / g.h, p.out, p.body?.length ?? 0, p.points]]))})")
        ana, kim = Own(q.s, "Ana", "1000x800"), Own(q.s, "Kim", "1000x800")
        place = lambda x, y: (360 * x, 46 + 434 * y) # (a part of the field; the line with the names is 46 high)
        def near(name, x, y):
            at = (g.board or {}).get(name)
            return at and not at[2] and math.hypot((at[0] - x) * 360, (at[1] - y) * 434) < 60
        for one in (ana, kim):
            g.press(one, *place(0.5, 0.5))
            time.sleep(0.2)
        g.press(ana, *place(0.1, 0.1))
        g.until(lambda: g.phase == "play" and len(g.players) == 3, "it to begin with one of the computer's")
        bot = g.names(bot=True)[0]
        g.until(lambda: g.one(bot)["points"] > 0, "the computer's to eat")
        # A third one in the middle of it: the computer's goes (and is in nobody's way from here on).
        g.press(1, *place(0.5, 0.2))
        g.until(lambda: len(g.players) == 3 and not g.names(bot=True), "a third one in place of the computer")
        # To where they point: Ana with a mouse, Kim with a finger that stays down.
        g.move(kim, *place(0.9, 0.9))
        q.cmd("button", kim.cursor, "left", "down")
        g.until(lambda: near("Ana", 0.1, 0.1), "Ana's in one corner")
        g.until(lambda: near("Kim", 0.9, 0.9), "Kim's in another")
        g.move(ana, *place(0.1, 0.9))
        g.move(kim, *place(0.9, 0.1))
        g.until(lambda: near("Ana", 0.1, 0.9), "Ana's in the next one")
        g.until(lambda: near("Kim", 0.9, 0.1), "Kim's in the next one")
        q.cmd("button", kim.cursor, "left", "up")
        # And a fourth one.
        robin = q.s.new_cursor("Robin")
        g.press(robin, *place(0.5, 0.5))
        g.until(lambda: sorted(g.names()) == ["1", "Ana", "Kim", "Robin"], "a fourth one")
        assert len({p["color"] for p in g.players}) == 4, g.players
        # With the keys, for as long as they are held (half way up, where nobody else is).
        g.until(lambda: near("Robin", 0.5, 0.5), "Robin's to be there")
        q.cmd("key", robin, "Left", "down")
        g.until(lambda: g.board["Robin"][0] < 0.06, "Robin's at the left")
        q.cmd("key", robin, "Left", "up")
        g.move(robin, *place(0.9, 0.5)) # (and straight up, wherever the pointer is)
        q.cmd("key", robin, "Up", "down")
        g.until(lambda: g.board["Robin"][1] < 0.1, "Robin's at the top")
        assert g.board["Robin"][0] < 0.35, g.board
        q.cmd("key", robin, "Up", "up")
        # All to one place: one of them runs into another, who gets ten for it.
        for who in (ana.cursor, kim.cursor, 1, robin):
            g.move(ana if who == ana.cursor else kim if who == kim.cursor else who, *place(0.5, 0.5))
        was = {}
        def crash():
            now = g.board
            fell = [n for n in now if now[n][2] and n in was and not was[n][2]]
            got = [n for n in now if n in was and now[n][4] >= was[n][4] + 10]
            was.update(now)
            return next((one for one in fell if set(got) - {one}), None)
        fell = g.until(crash, "one to run into another, who gets ten for it")
        g.until(lambda: not g.board[fell][2] and g.board[fell][3] > 0, f"{fell} to be there again", timeout=4)
        # One goes away: theirs creeps on, and is theirs again.
        q.cmd("audience", ana.id, "end")
        g.until(lambda: g.one("Ana")["away"], "Ana to be away")
        had = g.one("Ana")["points"]
        time.sleep(1.5)
        at = g.board["Ana"]
        time.sleep(0.5)
        assert g.board["Ana"][:2] != at[:2] or at[2], "it lies there"
        ana = Own(q.s, "Ana", "1000x800")
        g.move(ana, *place(0.1, 0.5))
        g.until(lambda: not g.one("Ana")["away"] and g.one("Ana")["points"] >= had, "Ana to be back")
        g.until(lambda: near("Ana", 0.1, 0.5), "Ana's to go where Ana points again")
        # The time is over; and who has won is still known when qoo has started anew.
        g.until(lambda: g.phase == "lobby", "the end", timeout=50)
        most = max(p["points"] for p in g.players)
        best = {p["name"]: int(p["points"] == most) for p in g.players}
        won = lambda: {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()}
        assert won() == best and len(best) == 4, (won(), g.players)
        time.sleep(1)
        q.again()
        assert won() == best, won()


def test_game_dots():
    """Dots and boxes: the nearest free line is taken when the finger is lifted; who closes a box goes on; somebody who is away and comes back; the end."""
    n, field = 3, 3 * 80 + 2 * 38
    ends = [(c, r, c + 1, r) for r in range(n + 1) for c in range(n)] + [(c, r, c, r + 1) for r in range(n) for c in range(n + 1)]
    down = len(ends) // 2
    sides = [(r * n + c, (r + 1) * n + c, down + r * (n + 1) + c, down + r * (n + 1) + c + 1) for r in range(n) for c in range(n)]
    with Session("game-dots") as q:
        source = library_source("dots").replace("value: 5", f"value: {n}").replace("function draw(c, g) {", "function draw(c, g) { console.log('offer ' + JSON.stringify(shown(g)));")
        assert "'offer '" in source
        g = Heard(q, source, "(g) => ({board: {lines: g.lines, boxes: g.boxes, color: g.turn?.color}})")
        k = min((460 - 24) / field, (530 - 46 - 24) / field)
        def at(e, dx=0, dy=0): # (the middle of a line, in the widget)
            a, b, c, d = ends[e]
            return 230 + ((a + c) * 40 + 38 + dx - field / 2) * k, 46 + (530 - 46) / 2 + ((b + d) * 40 + 38 + dy - field / 2) * k
        ana, kim = Own(q.s, "Ana", "1000x800", touch=True), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim, ana):
            g.press(one)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.turn == "Ana" and g.names() == ["Ana", "Kim"], "it to begin with the one who came first")
        lines, boxes, points, turn = [-1] * len(ends), [-1] * len(sides), [0, 0], 0
        def same():
            return g.board["lines"] == lines and g.board["boxes"] == boxes and [p["points"] for p in g.players] == points
        def take(who, e, by): # (the rules, once more)
            nonlocal turn
            g.press(who, *at(e, *by))
            lines[e] = turn
            closed = [b for b, s in enumerate(sides) if e in s and all(lines[i] >= 0 for i in s)]
            for b in closed:
                boxes[b] = turn
                points[turn] += 1
            turn = turn if closed else 1 - turn
            if -1 in boxes:
                g.until(lambda: same() and g.turn == ("Ana", "Kim")[turn], f"line {e}: {lines} {boxes} {points} {turn}")
        def offered(held=None):
            with open(q.log) as f:
                now = json.loads([x for x in f.read().split("\n")[:-1] if x.startswith("widget: offer ")][-1][14:])
            return now if held is None else now == {"e": held[0], "held": held[1]}
        def drawn(e): # (how much of a line across is in the colour of whose turn it is, and not only dashed)
            image, y, color = g.picture(), round(at(e)[1]), [int(g.board["color"][i:i + 2], 16) for i in (1, 3, 5)]
            dots = [image.getpixel((round(at(e, dx)[0]), y)) for dx in range(-26, 27)]
            return sum(sum(abs(a - b) for a, b in zip(dot, color)) < 120 for dot in dots) / len(dots)
        # Before somebody has pointed at it nothing is shown to them, not even where they pressed to begin.
        time.sleep(0.3)
        assert offered() is None, offered()
        # Then the nearest free line is there, dashed: it is an offer. Under a finger it is as it would be.
        g.move(ana, *at(0, 0, 14))
        wait_for(lambda: offered((0, False)), offered)
        assert 0.15 < drawn(0) < 0.8, drawn(0)
        q.cmd("button", ana.cursor, "left", "down")
        wait_for(lambda: offered((0, True)), offered)
        wait_for(lambda: drawn(0) > 0.95, lambda: drawn(0))
        # It slides on, and what it is at when it is lifted is taken; not before.
        g.move(ana, *at(4, -9, 12))
        g.stays("it is taken before the finger is lifted")
        q.cmd("button", ana.cursor, "left", "up")
        lines[4], turn = 0, 1
        g.until(lambda: same() and g.turn == "Kim", "the line where it was lifted")
        time.sleep(0.3)
        assert offered() is None, ("Kim has not pointed at it", offered())
        # Not hers any more, and what is taken is not taken again: the nearest free one is.
        g.press(ana, *at(8))
        g.stays("it is not her turn")
        g.press(kim, *at(4, 20, 3))
        g.until(lambda: sum(v == 1 for v in g.board["lines"]) == 1, "the nearest free line")
        e = g.board["lines"].index(1)
        a, b, c, d = ends[e]
        assert e in (down + 5, down + 6, down + 9, down + 10, 1, 7), ends[e]
        lines[e], turn = 1, 0
        # Ana goes and comes back: the lines are there, and it is still her turn.
        q.cmd("audience", ana.id, "end")
        g.until(lambda: g.one("Ana")["away"], "Ana to be away")
        ana = Own(q.s, "Ana", "1000x800", touch=True)
        g.move(ana, 200, 300)
        g.until(lambda: not g.one("Ana")["away"] and same() and g.turn == "Ana", "Ana to be back")
        # On to the end: Kim takes what there is, Ana gives it away.
        q.shot("game-dots")
        while -1 in boxes:
            sizes = lambda e: [sum(lines[i] >= 0 for i in s) for s in sides if e in s]
            left = [e for e, v in enumerate(lines) if v < 0]
            e = sorted(left, key=lambda e: (-max(sizes(e)) if turn else max(sizes(e)) == 3, max(sizes(e)) != 2, e))[0]
            take((ana, kim)[turn], e, (11, -9))
        g.until(lambda: g.phase == "lobby", "the end")
        assert points[1] > points[0], points
        g.won(Ana=0, Kim=1)
        assert [p["points"] for p in g.players] == points, g.players
        # The same one alone, against the computer: it takes what is given to it, all of it and at once.
        time.sleep(1.7)
        g.alone(ana)
        g.until(lambda: g.phase == "play" and len(g.names(bot=True)) == 1, "the computer")
        while sum(p["points"] for p in g.players) < 2:
            g.until(lambda: g.turn == "Ana" or sum(p["points"] for p in g.players) > 1, "its turn to be over", timeout=6)
            now = g.board["lines"]
            count = [sum(now[i] >= 0 for i in s) for s in sides]
            e = sorted((e for e, v in enumerate(now) if v < 0), key=lambda e: -max(count[b] if count[b] < 3 else -1 for b, s in enumerate(sides) if e in s))[0]
            g.press(ana, *at(e))
            g.until(lambda: g.board["lines"] != now, "her line")
        assert g.one(g.names(bot=True)[0])["points"] > 0, g.players
    told = alone(library_source("dots"))
    assert all(sum(x["points"]) == 25 for x in told) and {x["count"] for x in told} == {2, 3, 4}, told
    for seat in (0, 1):
        assert 2 <= sum(seat in x["won"] for x in told) < 18, (seat, told)
    # It knows about chains: against one that only takes what is there, it wins more often than not.
    plain = library_source("dots").replace("line(g, p, choose(g));", "g.sly = !p.seat; line(g, p, choose(g));")
    told = alone(plain, 30, people=2)
    assert sum(0 in x["won"] for x in told) >= 19, [x["won"] for x in told]


def test_game_chess():
    """Chess: two people, by finger and by pressing twice; castling, in passing, a knight for a pawn, a move taken back, qoo that
    starts anew, somebody who is away, mate, and the other colour the next time."""
    start = "6k1/P1p2ppp/8/6P1/4B3/8/8/3QK2R w K - 0 1" # (all of it can come up in a few moves)
    with Session("game-chess") as q:
        source = re.sub(r'START = "[^"]*"', f'START = "{start}"', library_source("chess"))
        g = Heard(q, source, "(g) => ({board: {now: g.past[g.past.length - 1], moves: g.list.map((m) => m.text), choice: !!g.choice, ask: g.ask?.what ?? null, white: g.players[g.white]?.name, said: said?.text ?? null, over: g.over?.text ?? null}})")
        k, turned = min((470 - 24) / 480, (590 - 70) / 594), False
        def at(x, y):
            return 235 + (x - 240) * k, 46 + 272 + (y - 297) * k
        def square(name):
            c, r = "abcdefgh".index(name[0]), 8 - int(name[1])
            return at(((7 - c if turned else c) + 0.5) * 60, 44 + ((7 - r if turned else r) + 0.5) * 60)
        def tap(who, *names):
            for name in names:
                g.press(who, *square(name))
                time.sleep(0.1)
        def said(*moves):
            g.until(lambda: g.board["moves"] == list(moves), f"{moves}")
        menu, back, yes, no = (410, 553), (235, 318 - 78), (403, 553), (307, 553)
        def white(y): # (how much there is to read there, over the middle)
            return sum(min(dot) > 225 for dot in g.picture().crop((165, y - 10, 305, y + 10)).getdata())
        ana, kim = Own(q.s, "Ana", "1000x800", touch=True), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim):
            g.press(one)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.turn == "Ana", "it to begin: all places are taken")
        # A finger carries the king to where it cannot go, and it is back; then two squares, and the rook comes, too.
        for to in ("e3", "g1"):
            g.move(ana, *square("e1"))
            q.cmd("button", ana.cursor, "left", "down")
            g.move(ana, *square(to))
            g.stays("it is still in her hand")
            q.cmd("button", ana.cursor, "left", "up")
            if to == "e3":
                g.stays("the king cannot go there")
        said("O-O")
        assert g.board["now"] == "6k1/P1p2ppp/8/6P1/4B3/8/8/3Q1RK1 b - - 1 1", g.board
        # Not hers any more. Kim's pawn goes two, and is taken in passing.
        tap(ana, "d1", "d7")
        g.stays("it is not her turn")
        tap(kim, "h7", "h5")
        said("O-O", "h5")
        assert " w - h6 " in g.board["now"], g.board
        tap(ana, "g5", "h6")
        said("O-O", "h5", "gxh6")
        assert g.board["now"].startswith("6k1/P1p2pp1/7P/8/"), g.board
        tap(kim, "g8", "h8")
        said("O-O", "h5", "gxh6", "Kh8")
        # Kim would like that back: nobody but Ana can say so. It is as it was, and Kim does it again.
        g.press(kim, *menu)
        time.sleep(0.3)
        g.press(kim, *back)
        g.until(lambda: g.board["ask"] == "back", "the question")
        q.shot("game-chess-ask")
        g.press(kim, *yes)
        g.stays("the one who asks cannot say yes")
        g.press(ana, *yes)
        g.until(lambda: g.board["moves"] == ["O-O", "h5", "gxh6"] and g.turn == "Kim" and g.board["ask"] is None, "it to be taken back")
        tap(kim, "g8", "h8")
        said("O-O", "h5", "gxh6", "Kh8")
        # Ana asks for hers, and Kim does not want that.
        g.press(ana, *menu)
        time.sleep(0.3)
        g.press(ana, *back)
        g.until(lambda: g.board["ask"] == "back", "the question")
        assert g.board["said"] is None, g.board
        g.press(kim, *no)
        # She is told, for three seconds. It is in nobody's way.
        g.until(lambda: g.board["ask"] is None and g.board["said"] == "Kim would rather leave it as it is", "a no", timeout=2)
        since = time.monotonic()
        assert len(g.board["moves"]) == 4 and g.turn == "Ana" and white(553) > 100, (g.board, white(553))
        q.shot("game-chess-no")
        g.until(lambda: g.board["said"] is None, "that to go again", timeout=5)
        assert 2 < time.monotonic() - since < 4.5, time.monotonic() - since
        # A pawn on the last row: it is asked what it becomes. Somewhere else: nothing, and it is asked again.
        tap(ana, "a7", "a8")
        g.until(lambda: g.board["choice"], "the choice")
        q.shot("game-chess-choice")
        g.press(ana, *at(240, 500))
        g.until(lambda: not g.board["choice"], "no choice")
        assert len(g.board["moves"]) == 4, g.board
        tap(ana, "a7", "a8")
        g.until(lambda: g.board["choice"], "the choice")
        # qoo starts anew in the middle of that, and each of them comes back.
        q.again()
        g.w = q.window(g.id)
        g.until(lambda: g.phase == "play" and g.turn == "Ana" and g.board["choice"], "the same game")
        ana, kim = Own(q.s, "Ana", "1000x800", touch=True), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim):
            g.move(one, 200, 60)
        g.until(lambda: g.names(away=False) == ["Ana", "Kim"], "both to be back")
        g.press(ana, *at(240 + 156, 284))
        said("O-O", "h5", "gxh6", "Kh8", "a8=N")
        assert g.board["now"].startswith("N6k/2p2pp1/7P/"), g.board
        tap(kim, "c7", "c6")
        g.until(lambda: g.turn == "Ana", "Kim's")
        tap(ana, "d1", "d8")
        said("O-O", "h5", "gxh6", "Kh8", "a8=N", "c6", "Qd8#")
        g.until(lambda: g.phase == "lobby", "the end")
        g.won(Ana=1, Kim=0)
        # What it was can be read above who has won.
        assert g.board["over"] == "Checkmate", g.board
        time.sleep(3.2) # (what rains down is gone)
        assert white(174) > 100, white(174)
        q.shot("game-chess-mate")
        # The next time Kim has white. Ana is at the bottom again: the board is turned.
        for one in (ana, kim):
            g.press(one)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.turn == "Kim" and g.board["white"] == "Kim", "the other colour")
        turned = True
        tap(kim, "e1", "g1")
        said("O-O")
        q.shot("game-chess-turned")
        # Ana gives up.
        g.press(ana, *menu)
        time.sleep(0.3)
        g.press(ana, 235, 318 + 78)
        g.until(lambda: g.phase == "lobby" and g.board["over"] == "Ana gave up", "the end")
        g.won(Ana=1, Kim=1)
        # Alone, against the computer: it answers soon, and does not mind if a move is taken back.
        time.sleep(1.6)
        turned = False
        g.alone(ana)
        g.until(lambda: g.phase == "play" and g.names(bot=True), "the computer")
        tap(ana, "e1", "g1")
        g.until(lambda: len(g.board["moves"]) == 2 and g.turn == "Ana", "its answer", timeout=3)
        g.press(ana, *menu)
        time.sleep(0.3)
        g.press(ana, 235, 318 - 39) # (there is no draw to offer)
        g.until(lambda: g.board["moves"] == [] and g.turn == "Ana", "hers and its own to be taken back")


def test_game_chess_phone():
    """What is no move is large enough on a phone held sideways. Beside the board, if there is room, it is there in words; to give up
    takes two presses. A draw: who asks is told no, also if the other one just goes on; it stays while who asks moves."""
    more = "(g) => ({board: {moves: g.list.map((m) => m.text), ask: g.ask?.what ?? null, said: said?.text ?? null, over: g.over?.text ?? null}})"
    source = library_source("chess")
    with Session("game-chess-phone") as q:
        known = source.replace("by((p) => setMenu(", "by((p) => (console.log('menu'), setMenu)(")
        assert known != source
        g = Heard(q, known, more)
        ana, kim = Own(q.s, "Ana", "844x390", touch=True), Own(q.s, "Kim", "390x844", touch=True)
        for one in (ana, kim):
            one.cmd("view", "near", g.w["id"]) # (Fit to my screen)
            time.sleep(0.3)
            g.press(one)
        g.until(lambda: g.phase == "play", "it to begin")
        assert ana.see()["zoom"] < 0.6, ana.see()
        x, y = g.spot(ana, 410, 553)
        menus = lambda: open(q.log).read().count("widget: menu\n")
        for n, (dx, dy) in enumerate(((-19, -19), (19, -19), (-19, 19), (19, 19))):
            q.cmd("click", ana.cursor, x + dx, y + dy)
            wait_for(lambda: menus() == n + 1, lambda: f"a press {dx}, {dy} beside the middle of it")
            time.sleep(0.2)
            q.cmd("click", ana.cursor, x + dx, y + dy) # (away with it)
            time.sleep(0.2)
    with Session("game-chess-beside") as q:
        g = Heard(q, re.sub(r"size: \[\d+, \d+\]", "size: [900, 500]", source, count=1), more)
        k = (500 - 70) / 594
        square = lambda name: (450 + (("abcdefgh".index(name[0]) + 0.5) * 60 - 240) * k, 46 + 227 + (44 + (8.5 - int(name[1])) * 60 - 297) * k)
        bottom = 46 + 227 + (44 + 480 - 297) * k
        back, draw, give = ((740, bottom - 29 - 67 * i) for i in (2, 1, 0))
        ana, kim = Own(q.s, "Ana", "1000x800"), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim):
            g.press(one)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.turn == "Ana", "it to begin")
        def go(who, a, b, n):
            for name in (a, b):
                g.press(who, *square(name))
                time.sleep(0.1)
            g.until(lambda: len(g.board["moves"]) == n, f"{a} {b}")
        g.press(ana, *draw)
        g.until(lambda: g.board["ask"] == "draw", "the offer")
        go(ana, "e2", "e4", 1)
        assert g.board["ask"] == "draw" and g.board["said"] is None, g.board
        q.shot("game-chess-beside")
        go(kim, "a7", "a6", 2)
        g.until(lambda: g.board["ask"] is None and g.board["said"] == "Kim would rather play on", "Kim to have said no", timeout=1)
        g.press(kim, *back)
        g.until(lambda: g.board["ask"] == "back", "the question")
        go(ana, "d2", "d4", 3)
        g.until(lambda: g.board["ask"] is None and g.board["said"] == "Ana would rather leave it as it is", "Ana to have said no", timeout=1)
        # Once is not enough, and neither is once each.
        g.press(ana, *give)
        time.sleep(0.2)
        g.press(kim, *give)
        g.stays("nobody has given up yet")
        g.press(kim, *give)
        g.until(lambda: g.phase == "lobby" and g.board["over"] == "Kim gave up", "the end")
        g.won(Ana=1, Kim=0)


def test_game_chess_rules():
    """All moves there are, counted; how they are written; each of the ways to end; the computer against itself, and what it sees."""
    source = library_source("chess").replace("export default function Chess(", "function Chess(")
    counts = [["rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 4, 197281], ["r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 3, 97862],
              ["8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 4, 43238], ["r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", 3, 9467],
              ["rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", 3, 62379],
              ["r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1", 3, 13744]]
    told = told_by(source, """
const COUNTS = %s, sums = COUNTS.map(() => 0);
const jobs = COUNTS.flatMap(([text, deep], i) => legal(read(text)).map((m) => ({ i, m, deep })));
function count(pos, deep) { let n = 0; for (const m of moves(pos)) { if (make(pos, m)) n += deep > 1 ? count(pos, deep - 1) : 1; undo(pos); } return n; }
export default function Counted() {
  const [n, setN] = useState(0);
  useEffect(() => {
    for (const since = Date.now(); jobs.length && Date.now() - since < 600;) {
      const j = jobs.shift(), pos = read(COUNTS[j.i][0]), was = JSON.stringify(pos);
      make(pos, j.m); sums[j.i] += count(pos, j.deep - 1); undo(pos);
      if (JSON.stringify(pos) !== was) tell("not as it was");
    }
    if (jobs.length) setN(n + 1); else tell(sums);
  }, [n]);
  return null;
}""" % json.dumps(counts))
    assert told == [[n for _, _, n in counts]], told
    told = told_by(source, """
const move = (pos, name) => legal(pos).find((m) => called(pos, m) === name);
const played = (text, names) => { const pos = read(text), past = [write(pos)]; for (const name of names) { const m = move(pos, name); if (m === undefined) return "no " + name; make(pos, m); past.push(write(pos)); } return [over(pos, past), past[past.length - 1]]; };
const knights = ["Nf3", "Nf6", "Ng1", "Ng8"];
function best(text, seed) { Math.random = () => (seed = (seed * 16807) %% 2147483647) / 2147483647; const pos = read(text), steps = think(read(text), [text], LEVELS.Well()); let at, most = 0; do { const was = looked; at = steps.next(); most = Math.max(most, looked - was); } while (!at.done); return [called(pos, at.value), most]; }
export default function Ends() {
  useEffect(() => {
    tell(played(%s, ["f3", "e5", "g4", "Qh4#"])[0]);
    tell(played("7k/5Q2/8/6K1/8/8/8/8 w - - 0 1", ["Kg6"])[0]);
    tell(played(%s, [...knights, ...knights])[0]);
    tell(played(%s, [...knights, "Nf3", "Nf6"])[0]);
    tell(played("7k/8/8/8/8/8/R7/K7 w - - 98 90", ["Ra3", "Kg7"])[0]);
    tell(played("7k/8/8/8/8/8/R7/K7 w - - 98 90", ["Ra3"])[0]);
    tell(played("7k/8/8/8/8/2n5/1P6/K7 w - - 0 1", ["bxc3"])[0]);
    tell(played("7k/8/8/8/8/2n5/1N6/K7 b - - 0 1", ["Na4", "Nxa4"])[0]);
    tell(played("7k/8/5b2/8/8/2p5/1P6/K1B5 w - - 0 1", ["bxc3", "Bxc3+"])[0]);
    tell(played("7k/8/8/3b4/8/8/8/K1B5 w - - 0 1", ["Bb2+"])[0]);
    const names = (text, which) => legal(read(text)).map((m) => called(read(text), m)).filter((n) => which.test(n)).sort();
    tell(["r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1", "4k3/8/8/8/8/8/3p4/R3K2R w KQ - 0 1", "4k3/8/8/8/8/8/6p1/R3K2R w KQ - 0 1", "1r2k3/8/8/8/8/8/8/R3K2R w Q - 0 1"].map((t) => names(t, /^O/)));
    tell([names("6k1/8/8/8/8/8/1R3R2/4K3 w - - 0 1", /^R.?d2/), names("6k1/8/8/8/R7/8/8/R3K3 w - - 0 1", /^R.?a2/)]);
    tell([best("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", 3), best("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", 5), best("rnb1kbnr/pppp1ppp/8/4p3/4P2q/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", 7)]);
  }, []);
  return null;
}""" % ((json.dumps(counts[0][0]),) * 3))
    less, same = "A draw: too little is left to win", "A draw: the same position three times"
    assert told[:10] == ["mate", "A draw: no move is left", same, None, "A draw: fifty moves with nothing taken", None, None, less, less, None], told
    assert told[10:12] == [[["O-O", "O-O-O"], [], ["O-O-O"], ["O-O-O"]], [["Rbd2", "Rfd2"], ["R1a2", "R4a2"]]], told[10:12]
    assert [m for m, _ in told[12]] == ["Ra8#", "Qxf7#", "Nxh4"] and max(n for _, n in told[12]) < 4000, told[12]
    told = alone(library_source("chess"), 20, people=2, more="(g) => ({moves: g.list.length, how: g.won_[0], mate: g.over.mate})")
    for seat in (0, 1):
        assert sum(x["won"] == [seat] for x in told) >= 3, (seat, told)
    assert all(x["moves"] > 8 and (x["mate"] >= 0 or x["how"].startswith("A draw: ")) for x in told), told


def test_game_fireflies():
    """A race with a die: what goes by itself, what one chooses by finger, caught and not caught, a six, somebody who is away,
    qoo that starts anew, all home; and the computer, quick, and against itself."""
    source = library_source("fireflies")
    with Session("game-fireflies") as q:
        known = (source.replace("1 + Math.floor(Math.random() * 6)", "(DICE.shift() ?? 1 + Math.floor(Math.random() * 6))")
                 .replace("p.lights = [1, ...Array(LIGHTS - 1).fill(0)];", "{ p.lights = g.round > 1 ? [1, ...Array(LIGHTS - 1).fill(0)] : [[0, 10, 25, 25], [0, 2, 25, 25]][p.seat]; p.points = p.lights.filter((n) => n === HOME).length; }")
                 + "\nconst DICE = [4, 6, 4, 2, 1, 6, 5, 1, 6, 6, 6, 6, 1, 1];\n")
        assert known.count("DICE.shift()") == 1 and "[0, 10, 25, 25]" in known
        known = known.replace("function draw(c, g) {", "function draw(c, g) { console.log('says ' + (sign(g)?.text ?? ''));")
        g = Heard(q, known, """(g) => ({board: {step: g.step, die: g.die?.n, lights: g.players.map((p) => p.lights), flower: LEAVES[15], sign: [lantern(1)[1] + 37, SIGN - 14, SIGN + 14, DIE - 30],
            can: choices(g, g.turn).map((c) => [c.n, ...(c.n ? spot(g, g.turn, c.i, c.n) : grass(corner(g, g.turn)))])}})""")
        k = min((460 - 24) / 480, (560 - 70) / 550)
        at = lambda x, y: (230 + (x - 240) * k, 46 + 257 + (y - 275) * k)
        where = lambda n: at(*next(c[1:] for c in g.board["can"] if c[0] == n))
        ana, kim = Own(q.s, "Ana", "1000x800", touch=True), Own(q.s, "Kim", "1000x800")
        def throw(who, n, *can):
            g.press(who, *at(240, 275))
            g.until(lambda: g.board["step"] != "roll" and g.board["die"] == n, f"a {n}", timeout=2)
            if can:
                g.until(lambda: sorted(c[0] for c in g.board["can"]) == list(can), f"{can} to choose from")
                time.sleep(0.65) # (it comes to rest)
        def now(turn, *lights):
            g.until(lambda: g.turn == turn and g.board["step"] == "roll" and g.board["lights"] == list(lights), f"{turn}: {lights}", timeout=4)
        def says(text, timeout=1):
            told = lambda: [x for x in open(q.log).read().split("\n")[:-1] if x.startswith("widget: says ")][-1][13:]
            wait_for(lambda: told() == text, lambda: f"{text}: {told()}", timeout=timeout)
        def ring(): # (a light on that flower is in a ring of gold)
            red, green, blue = g.picture().getpixel(tuple(round(v) for v in at(g.board["flower"][0], g.board["flower"][1] - 29)))
            return red > 210 and green > 170 and blue < 160
        for one in (ana, kim, ana):
            g.press(one)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.turn == "Ana", "it to begin")
        g.press(kim, *at(240, 275))
        g.stays("it is not their turn")
        says("Press to throw")
        assert sorted(g.board["sign"]) == g.board["sign"], ("what is said goes across the lanterns, or the die", g.board["sign"])
        throw(ana, 4, 0, 10)
        g.press(ana, *at(240, 275))
        g.stays("nobody is there")
        says("Tap a light")
        assert not ring()
        q.shot("game-fireflies")
        g.press(ana, *where(10))
        now("Kim", [0, 14, 25, 25], [0, 0, 25, 25]) # (Kim’s was there: caught)
        says("Ana caught Kim")
        says("Press to throw", timeout=3)
        # With nothing to choose it goes by itself. After a six it is theirs again.
        throw(kim, 6)
        now("Kim", [0, 14, 25, 25], [0, 6, 25, 25])
        says("Six: once more")
        throw(kim, 4, 0, 6)
        # Kim goes and comes back, puts a finger on one of them, and thinks better of it.
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        kim = Own(q.s, "Kim", "1000x800", touch=True)
        g.move(kim, *at(240, 275))
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        g.move(kim, *where(6))
        q.cmd("button", kim.cursor, "left", "down")
        g.move(kim, *where(0))
        g.stays("the finger is still down")
        q.cmd("button", kim.cursor, "left", "up")
        now("Ana", [0, 14, 25, 25], [4, 6, 25, 25])
        # On a flower nobody is caught, and one can see that. (Kim’s is on it now.)
        time.sleep(0.2)
        assert ring()
        throw(ana, 2, 0, 14)
        g.press(ana, *where(14))
        now("Kim", [0, 16, 25, 25], [4, 6, 25, 25])
        says("Flowers are safe")
        # qoo starts anew while Kim chooses: the die lies as it lay.
        throw(kim, 1, 4, 6)
        q.again()
        g.w = q.window(g.id)
        g.until(lambda: g.phase == "play" and g.turn == "Kim" and g.board["die"] == 1 and len(g.board["can"]) == 2 and g.one("Kim")["away"], "the same game")
        ana, kim = Own(q.s, "Ana", "1000x800", touch=True), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim):
            g.move(one, *at(240, 275))
        g.until(lambda: not g.names(away=True), "both to be back")
        g.press(kim, *where(6))
        now("Ana", [0, 16, 25, 25], [4, 7, 25, 25])
        # On to the end. (The same numbers again, since it has begun anew.) Who comes past the last leaf is home, whatever is left of it.
        for who, n, can, take, lights in ((ana, 4, (0, 16), 16, ([0, 20, 25, 25], [4, 7, 25, 25])), (kim, 6, (4, 7), 7, ([0, 20, 25, 25], [4, 13, 25, 25])),
                                          (kim, 4, (4, 13), 13, ([0, 20, 25, 25], [4, 17, 25, 25])), (ana, 2, (0, 20), 20, ([0, 22, 25, 25], [4, 17, 25, 25])),
                                          (kim, 1, (4, 17), 4, ([0, 22, 25, 25], [5, 17, 25, 25])), (ana, 6, (0, 22), 22, ([0, 25, 25, 25], [5, 17, 25, 25])),
                                          (ana, 5, (), None, ([5, 25, 25, 25], [5, 0, 25, 25])), (kim, 1, (0, 5), 5, ([5, 25, 25, 25], [6, 0, 25, 25])),
                                          (ana, 6, (), None, ([11, 25, 25, 25], [6, 0, 25, 25])), (ana, 6, (), None, ([17, 25, 25, 25], [6, 0, 25, 25])),
                                          (ana, 6, (), None, ([23, 25, 25, 25], [6, 0, 25, 25]))):
            throw(who, n, *can)
            if can:
                g.press(who, *where(take))
            now("Ana" if (who is ana) == (n == 6) else "Kim", *lights)
        assert g.one("Ana")["points"] == 3 and g.one("Kim")["points"] == 2, g.players
        throw(ana, 6)
        g.until(lambda: g.phase == "lobby", "all home")
        g.won(Ana=1, Kim=0)
        # The same one against the computer: that is done in a moment.
        time.sleep(1.6)
        g.alone(ana)
        g.until(lambda: g.phase == "play" and g.turn == "Ana" and g.names(bot=True), "the computer")
        # (It begins this time, and has had its one.) One of each is out already, so there is something to choose at once: also with
        # a one, that brings another one to the same leaf.
        assert g.board["lights"][0] == [1, 0, 0, 0] and sum(g.board["lights"][1]) == 2, g.board
        throw(ana, 1, 0, 1)
        g.press(ana, *where(0))
        g.until(lambda: sorted(g.board["lights"][0]) == [0, 0, 1, 1], "two on one leaf")
        g.until(lambda: g.turn == "Ana" and sum(g.board["lights"][1]) > 2, "its turn to be over", timeout=6)
    more = "(g) => ({lights: g.players.map((p) => p.lights), throws: g.throws})"
    counted = source.replace("  g.step = \"go\";\n", "  g.step = \"go\"; g.throws = (g.throws ?? 0) + 1;\n")
    assert counted != source
    # (Every flight that there is to choose goes ahead, and there is always one.)
    counted, was = counted.replace("function pick(g, p, all) {", "function pick(g, p, all) { if (!all.length || all.some((c) => !(c.n < HOME && c.to > c.n && c.to <= HOME))) throw new Error('nothing comes of it');"), counted
    assert counted != was
    told = alone(counted, 30, more=more)
    for x in told:
        assert x["points"][x["won"][0]] == 4 and sorted(x["points"])[-2] < 4 and all(0 <= n <= 25 for l in x["lights"] for n in l), x
    for n, most in ((2, 110), (3, 180), (4, 250)): # (nobody should sit at it for ever)
        long = [x["throws"] for x in told if x["count"] == n]
        assert len(long) == 10 and sum(long) / 10 < most, (n, long)
    told = alone(counted, 30, people=2, more=more)
    assert all(8 <= sum(x["won"] == [seat] for x in told) <= 22 for seat in (0, 1)), told
    # It does not play by chance: against one that does it wins nearly always.
    told = alone(source.replace("go(g, p, pick(g, p, all))", "go(g, p, p.seat ? all[Math.floor(Math.random() * all.length)] : pick(g, p, all))"), 30, people=2)
    assert sum(x["won"] == [0] for x in told) >= 22, [x["won"] for x in told]


def told_by(source, js):
    """What a widget without a window says (`tell(…)`), once it has done what `js` says."""
    path = os.path.join(tempfile.mkdtemp(), "alone.jsx")
    with open(path, "w") as f:
        f.write(source + "\nconst tell = (what) => console.log(`told ${JSON.stringify(what)}`);\n" + js)
    own = os.environ.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
    js = {"QOO_WIDGETS_JS": f"{FROM}/js"} if os.path.isdir(f"{FROM}/js") else {}
    r = subprocess.run([own, "--check", path], capture_output=True, text=True, env={**os.environ, "QOO_WIDGET_LOG": "1", **js})
    assert r.returncode == 0, (r.stdout[-600:], r.stderr[-600:])
    return [json.loads(x.split("told ", 1)[1]) for x in r.stderr.splitlines() if x.startswith("widget: told ")]


ALONE = """
/* The computer against itself: the rules as they are, without a window and with a clock of its own. */
function useGame(rules) {
  const [n, setN] = useState(0), all = useRef(null);
  all.current ??= itsRounds(rules);
  useEffect(() => { const since = Date.now(); let step; do step = all.current.next(); while (!step.done && Date.now() - since < 900); if (!step.done) setN(n + 1); }, [n]);
  return {};
}
let its = null;
const setTimeout = (fn, ms) => its.later(ms, fn);
function* itsRounds(rules) { for (let n = 1; n <= ROUNDS; n++) yield* itsRound(rules, n); }
function* itsRound(rules, n) {
  let seed = n * 7919 + FROM;
  Math.random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const waits = [], [w, h] = typeof rules.field === "function" ? rules.field(460, 480) : rules.field, count = PEOPLE ?? 2 + (n % (rules.players[1] - 1));
  const g = (its = { phase: "play", w, h, round: n, now: 1000, clock: 0, time: 0, points: 0, turn: null, animate() {}, repaint() {}, burst() {}, float() {},
    later(ms, fn) { waits.push({ at: g.now + ms, fn }); },
    next(p) { const all = g.players.length, at = g.players.indexOf(g.turn); g.turn = p ?? Array.from({ length: all }, (_, i) => g.players[(at + 1 + i) % all]).find((q) => !q.out) ?? g.turn; },
    end(won) { g.phase = "over"; g.won_ = [].concat(won ?? []).map((p) => p.seat ?? p); } });
  g.players = Array.from({ length: count }, (_, i) => ({ id: 0, who: "", name: "ABCD"[i], color: "#4299ff", ink: "#000000", seat: i, points: 0, bot: true, agent: false, away: false, out: false, at: { x: w / 2, y: h / 2 }, down: false, way: { x: 0, y: 0 } }));
  const ours = [...Object.keys(g), "won_"];
  rules.start(g);
  g.turn ??= g.players[(n - 1) % count];
  let steps = 0;
  for (; g.phase === "play"; steps++) {
    if (steps > 6000) throw new Error(`round ${n} does not end`);
    /* (What is on it has to be plain: that is how it is kept until tomorrow.) */
    if (steps % 16 === 0) { const own = Object.fromEntries(Object.entries(g).filter(([k, v]) => !ours.includes(k) && v !== undefined)), plain = JSON.stringify(own); if (!alike(own, JSON.parse(plain))) throw new Error("not plain: " + plain.slice(0, 300)); }
    if (waits.length) { const next = waits.reduce((a, b) => (b.at < a.at ? b : a)); waits.splice(waits.indexOf(next), 1); g.now = Math.max(g.now, next.at); next.fn(); } else { g.now += 650; rules.bot(g, g.turn, 0); }
    yield;
  }
  tell({ n, count, won: g.won_, points: g.players.map((p) => p.points), steps, seconds: Math.round(g.now / 1000), ...(MORE)(g) });
}
const alike = (a, b) => (typeof a !== "object" || a === null ? Object.is(a, b) : typeof b === "object" && b !== null && Object.keys(a).length === Object.keys(b).length && Object.keys(a).every((k) => alike(a[k], b[k])));
function Game() { return null; }
"""


def alone(source, rounds=20, people=None, more="() => ({})", seed=0):
    """What came of so many rounds that the computer plays against itself, each from a seed of its own."""
    told = told_by(source, ALONE.replace("ROUNDS", str(rounds)).replace("PEOPLE", str(people or "null")).replace("FROM", str(seed)).replace("MORE", more))
    assert len(told) == rounds, told[-3:]
    return told


def test_game_quits():
    """Somebody does not want to go on where others can come in at any time: nobody is left without anyone to play with."""
    source = """
export const widget = {name: "Quits", size: [480, 420]};
export default function Quits() {
  const game = useGame({players: [2, 4], BOT join(g, p) { p.joined = true; }, step(g, dt) {}});
  return <Game of={game} how="Press." draw={(c, g) => g.players.forEach((p) => g.name(c, p, g.w / 2, 60 + p.seat * 40))} />;
}
"""
    for bot in ("bots: true, bot(g, p) {}, ", ""):
        with Session("game-quits") as q:
            g = Played(q, source.replace("BOT ", bot), "(g) => ({board: g.players.filter((p) => p.joined).length})")
            ana, kim = q.s.new_cursor("Ana"), q.s.new_cursor("Kim")
            for one in (ana, kim, ana):
                g.press(one)
                time.sleep(0.2)
            g.until(lambda: g.phase == "play" and g.names(bot=False) == ["Ana", "Kim"], "both to play")
            for _ in range(2): # (twice: that is meant)
                g.press(kim, 110, 22)
                time.sleep(0.2)
            if bot:
                g.until(lambda: g.names(bot=False) == ["Ana"] and len(g.names(bot=True)) == 1 and g.board == 2, "the computer in Kim's place")
                assert g.phase == "play"
            else:
                g.until(lambda: g.phase == "lobby", "the end")
                assert {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()} == {"Ana": 1, "Kim": 0}, q.data(g.id)


def test_game_letters():
    """Where a letter says whose something is, two who begin with the same one have the first that differs as well."""
    r = kit_alone(library_source("ring"), """sit(g, 4);
      const all = (...names) => { names.forEach((n, i) => { g.players[i].name = n; }); return g.players.map(g.sign); };
      return [all("Alex", "Kim", " ana", "Émile"), all("Alex", "Alexa", "Ana", "Kim"), all("Jo", "Jo", "J", "jan"), all("Kim", "Kim Lee", "", "Ana")];""", '{"others": 2}')
    assert r == [["Al", "K", "An", "É"], ["Al", "Aa", "An", "K"], ["Jo", "Jo", "J", "Ja"], ["Ki", "Kl", "?", "A"]], r


def test_game_same_name():
    """Two with the same name are told apart, wherever the game says it: as they come in, later, renamed, gone and back."""
    r = kit_alone(library_source("ring"), """const { around } = ALONE, of = () => g.players.filter((p) => !p.bot).map((p) => p.name).join(), by = (id, name, who = "w" + id) => ({ id, name, who, color: "#4299ff" }), all = [];
      const { ear } = g.$, tell = (p) => { around.set(p.id, p); ear.known(p); };
      sit(g, 3);
      all.push(of());
      tell(by(2, "Ana", "w1")); all.push(of(), g.players.map(g.sign).slice(0, 2).join());
      tell(by(3, "ana", "w2")); all.push(of());
      tell(by(2, "Ana", "w1")); all.push(of());
      around.delete(1); ear.gone(1); tell(by(9, "Ana", "w0")); all.push(of());
      tell(by(2, "Kim", "w1")); all.push(of());
      return all;""", '{"others": 2}')
    assert r == ["Ana,Kim,Robin", "Ana,Ana 2,Robin", "An,A2", "Ana,Ana 2,ana 3", "Ana,Ana 2,ana 3", "Ana,Ana 2,ana 3", "Ana,Kim,ana 3"], r


def test_game_results_in_sight():
    """Who is in the results has no name beside their pointer for as long as it takes to read them. Who only watches has."""
    r = kit_alone(library_source("ring"), """const { around, inside } = ALONE, on = {}, all = [];
      inside.native.named = (id, yes) => { on[id] = yes; };
      inside.native.pointers = () => [...around.values()].map((by) => ({ by, x: 0, y: 0 }));
      sit(g, 2);
      for (const p of g.players) if (!p.bot) around.get(p.id).color = p.color;
      around.set(7, { id: 7, name: "Sam", who: "w7", color: "#4299ff" });
      const now = (ms) => { ALONE.on(ms); g.$.names(); all.push([1, 2, 7].map((id) => (on[id] ? "-" : "N")).join("")); };
      now(0);
      g.players[0].points = 3; g.end(g.players[0]);
      const later = (ms) => { ALONE.on(ms); all.push([1, 2, 7].map((id) => (on[id] ? "-" : "N")).join("")); }; // (nobody has done anything)
      now(10); now(7800); later(300);
      sit(g, 2);
      g.end(); // (nobody has points: there is only who has won)
      now(10); now(2900); later(200);
      return all;""", '{"others": 2}')
    assert r == ["NNN", "--N", "--N", "NNN", "--N", "--N", "NNN"], r


def test_game_who_is_told():
    """What is said in a game with turns is true then: a place can be taken once it is not kept any more, and of two with the same name it says which one."""
    r = kit_alone(library_source("fourinarow"), """const { around } = ALONE, all = [], e = g.$, by = (id, name) => ({ id, name, who: "w" + (id - 1), color: "#4299ff" });
      const press = (id) => e.drag({ phase: "start", by: around.get(id), x: 200, y: 200, dx: 0, dy: 0, button: 0 }), said = () => { all.push(e.hint?.text ?? ""); ALONE.on(2600); };
      sit(g, 2);
      around.set(2, by(2, "Ana")); e.ear.known(around.get(2));
      around.set(3, by(3, "Sam"));
      const [first, second] = g.turn.id === 1 ? [1, 2] : [2, 1];
      press(second); said();
      around.delete(first); e.ear.gone(first); ALONE.on(1000);
      e.goOn({ by: around.get(3) }); said();
      ALONE.on(2600); e.goOn({ by: around.get(3) }); said();
      press(3); said();
      return all;""", "{}")
    assert r == ["It is Ana’s turn, not Ana 2’s", "Ana 2 can choose that.", "Ana 2 can choose that.\nPress below to play for Ana", "Sam goes on for Ana"], r


KIT_ALONE = """
const ALONE = (() => {
  let t = 1000, ids = 0, timers = [], one = null;
  const around = new Map(), parts = {};
  return { around,
    inside: { around, ears: new Set(), holding: new Map(), hook: (make) => (one ??= make()), meta: () => widget, sample: () => null, still: () => false,
      native: { now: () => t, dirty() {}, redraw() {}, pointers: () => [], icon: () => "" },
      part: (key, first) => (parts[key] ??= { value: first, set(v) { this.value = v; } }),
      later(fn, ms = 0) { timers.push({ id: ++ids, fn, at: t + ms }); return ids; },
      never(id) { timers = timers.filter((x) => x.id !== id); } },
    on(ms) { t += ms; for (const x of timers.filter((x) => x.at <= t)) { timers = timers.filter((y) => y !== x); x.fn(); } } };
})();
(KIT)(ALONE.inside);
/* So many people sit down and it begins. on(hands) is one picture further: where hands(g, p, dt) puts p.at, they point.
   (on(hands, 0.05): where pictures come slowly.) */
function sit(g, people = 1, seed = 1) {
  Math.random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const e = g.$, every = 1 / (e.rules.fps ?? 30), { around } = ALONE, press = (by) => e.drag({ phase: "start", by, x: 200, y: 200, dx: 0, dy: 0, button: 0 });
  around.clear();
  for (let i = 0; i < people; i++) around.set(i + 1, { id: i + 1, who: "w" + i, name: ["Ana", "Kim", "Robin", "Alex", "Sam", "Jo", "Mika", "Noa"][i], color: "#4299ff" });
  ALONE.on(2000);
  for (const by of around.values()) press(by);
  if (g.phase === "lobby") press(around.get(1));
  const on = (hands, dt = every) => {
    ALONE.on(dt * 1000);
    if (e.paused) press(around.get(1)); // (their real pointers never move)
    if (g.phase === "play" && hands) for (const p of g.players) if (!p.bot && !p.out) hands(g, p, dt);
    e.frame(dt);
  };
  while (g.phase !== "play") on();
  return { e, dt: every, on };
}
/* A whole round, in which the computer plays for them if `hands` do not. */
function* round(g, { people, seed, hands = g.$.rules.bot, watch, longest = 400 }) {
  const { e, dt, on } = sit(g, people, seed);
  for (let n = 1; n * dt < longest; n++) {
    on(hands);
    watch?.(g, n * dt);
    if (g.phase === "lobby") return { won: e.outcome.won.map((p) => p.seat), seconds: Math.round(n * dt), points: g.players.map((p) => p.points) };
    if (n % 100 === 0) yield;
  }
  throw new Error("it does not end: " + JSON.stringify(g.players.map((p) => [p.name, p.points, p.x, p.y])));
}
function Alone({ g }) {
  const all = useRef(null), [n, go] = useState(0);
  all.current ??= (function* () { SCRIPT })();
  useEffect(() => { // (a little at a time: what takes long is taken for stuck)
    for (const until = Date.now() + 700; Date.now() < until;) { const r = all.current.next(); if (r.done) return console.log("ALONE " + JSON.stringify(r.value)); }
    go(n + 1);
  }, [n]);
  return <Text>{n}</Text>;
}
"""


def kit_alone(source, script, settings="{}"):
    """A game without a window, in the kit that all of them have but with a clock of its own, so that an
    evening takes a second. `script` is what happens (`g`: what its rules know), and what it returns comes back."""
    with open(f"{HERE}/../js/game.jsx") as f:
        kit = f.read().strip()
    assert source.count("return <Game") == 1
    whole = source.replace("return <Game", "return <Alone g={game} />; <Game") + KIT_ALONE.replace("(KIT)", f"({kit})").replace("SCRIPT", script)
    with tempfile.NamedTemporaryFile("w", suffix=".jsx") as f:
        f.write(whole)
        f.flush()
        own = os.environ.get("QOO_WIDGET_BIN") or next(p for p in (f"{FROM}/build/qoo-widget", f"{FROM}/qoo-widget") if os.path.exists(p))
        r = subprocess.run([own, "--check", "--settings", settings, f.name], capture_output=True, text=True,
                           env={**os.environ, "QOO_WIDGET_LOG": "1", "QOO_WIDGETS_JS": f"{HERE}/../js"}, timeout=120)
    said = re.search("ALONE (.*)", r.stderr)
    assert r.returncode == 0 and said, (r.returncode, r.stdout[-1500:], r.stderr[-1500:])
    return json.loads(said[1])


def test_game_airhockey():
    """Air hockey: a hand hits whatever it is moved through, as hard as it is moved; nothing stays in a corner, no puck gets
    into a hand or jumps, also between two that hold it; each side can win. Then two, a third one in the middle of it, somebody who goes and comes back, a finger, and the end."""
    source = library_source("airhockey")
    # How near the pucks have come to a hand (1: they touch), and how much further than they can fly and were pushed they got in a picture.
    watch = """const last = new Map(), seen = { near: 9, jump: -9 }, check = (g, dt = 1 / 60) => {
        for (const b of g.pucks) {
          const was = g.table === last.table && last.get(b);
          let push = 0;
          for (const p of g.players) {
            const d = Math.hypot(b.x - p.x, b.y - p.y) / BOTH;
            seen.near = Math.min(seen.near, d);
            if (d < 1.9) push = Math.max(push, Math.hypot(p.mx ?? 0, p.my ?? 0));
          }
          if (was) seen.jump = Math.max(seen.jump, Math.hypot(b.x - was[0], b.y - was[1]) - FASTEST * dt - push);
          last.set(b, [b.x, b.y]);
        }
        last.table = g.table;
      };
      """
    r = kit_alone(source, """
      const { on } = sit(g, 2), p = g.players[0], t = g.table, x0 = t.cx, y0 = t.cy + t.hh * 0.5, r = { through: 0, missed: 0, held: 0, hard: [], over: 0 };
      const put = (x, y, hx, hy, vx = 0, vy = 0) => {
        for (const o of g.players) o.points = 0;
        g.pucks = [];
        g.calm = 0;
        serve(g);
        Object.assign(p, { x: hx, y: hy, vx: 0, vy: 0 });
        return Object.assign(g.pucks[0], { x, y, vx, vy, wait: 0 });
      };
      const go = (x, y, dt) => on((g, q) => { q.at = q === p ? { x, y } : { x: t.cx, y: 0 }; }, dt);
      for (let i = 0; i < 300; i++) { // as fast as can be, from everywhere, while it lies there or flies
        const a = Math.random() * 7, c = Math.cos(a), s = Math.sin(a), far = 60 + Math.random() * 90, off = (Math.random() - 0.5) * 60, v = i % 2 ? 1400 : 0;
        const b = put(x0, y0, x0 - c * far - s * off, y0 - s * far + c * off, (Math.random() - 0.5) * v, (Math.random() - 0.5) * v);
        let least = 1e9;
        for (let k = 0; k < 16 && g.pucks.includes(b); k++) { go(x0 + c * 300, y0 + s * 300, i % 3 ? 0.05 : undefined); least = Math.min(least, Math.hypot(b.x - p.x, b.y - p.y)); }
        if (least < BOTH - 3) r.through++;
        if (!v && !b.by) r.missed++;
      }
      yield;
      for (const [dx, dy] of [[1, 1], [-1, 1], [0.6, 1], [1, 0.5], [-1, 0.3]]) { // held against the edge
        const x = x0 + dx * (t.hw - 30), y = t.cy + dy * (t.hh - 30), b = put(x, y, x - dx * 80, y - dy * 80);
        let n = 0;
        while (n < 600 && g.pucks.includes(b) && Math.hypot(b.x - x, b.y - y) < 90) { n++; go(x + dx * 60, y + dy * 60); }
        r.held = Math.max(r.held, n / 60);
      }
      for (const fast of [100, 400, 1400]) {
        const b = put(x0, y0, x0, y0 + 90);
        let most = 0;
        for (let k = 0, y = y0 + 90; k < 90 && b.y > t.cy; k++) { y = Math.max(y - fast / 60, y0 - 60); go(x0, y); most = Math.max(most, Math.hypot(b.vx, b.vy)); }
        r.hard.push(Math.round(most));
      }
      for (let k = 0; k < 60; k++) go(x0, 0);
      r.over = t.cy - p.y;
      const far = put(x0, t.cy, x0, t.cy + 200); // (where nobody moves it)
      for (let k = 0; k < 200; k++) go(x0, t.cy + 200);
      r.moved = Math.hypot(far.x - x0, far.y - t.cy);
      return r;""")
    assert r["through"] == 0 and r["missed"] == 0 and r["held"] < 1, r
    assert 100 < r["hard"][0] < 260 and 350 < r["hard"][1] < 650 and r["hard"][1] + 60 < r["hard"][2] <= 760, r
    assert r["over"] < -30 and r["moved"] > 20, r
    for people, where in ((2, "[i % 2 ? 1 : -1, 0]"), (4, "[i % 2 ? 1 : -1, i % 4 > 1 ? 1 : -1]")): # two of them hold it: with two at a long side, with four in a corner
        r = kit_alone(source, watch + """const { on } = sit(g, PEOPLE), t = g.table, two = t.two, held = [];
          for (let i = 0; i < 60; i++) {
            const [a, b] = WHERE, x = t.cx + a * (two ? t.hw - PUCK : t.hw * 0.75), y = t.cy + b * t.hh * 0.75, dt = i % 3 ? 1 / 60 : 0.05;
            g.pucks = [];
            g.calm = 0;
            serve(g);
            const one = Object.assign(g.pucks[0], { x: x - a * 20, y: y - b * 20, vx: 0, vy: 0, wait: 0 });
            for (const p of g.players) { p.points = 0; [p.x, p.y] = home(place(g, p), 60); }
            const away = (p) => Math.hypot(place(g, p).x - x, place(g, p).y - y), both = [...g.players].sort((p, q) => away(p) - away(q)).slice(0, 2);
            const to = both.map(() => [(Math.random() - 0.5) * 50, (Math.random() - 0.5) * 50]);
            let n = 0;
            for (let k = 0; k * dt < 3; k++) {
              on((g, p) => { const j = both.indexOf(p), [hx, hy] = home(place(g, p)); p.at = j < 0 ? { x: hx, y: hy } : i % 4 > 2 ? { x: one.x + to[j][0], y: one.y + to[j][1] } : { x: x + to[j][0], y: y + to[j][1] }; }, dt);
              check(g, dt);
              if (g.pucks.includes(one) && Math.hypot(one.x - x, one.y - y) < 90) n++;
            }
            held.push(n * dt);
            if (i % 10 === 0) yield;
          }
          return { ...seen, mean: held.reduce((a, v) => a + v, 0) / held.length };""".replace("PEOPLE", str(people)).replace("WHERE", where))
        assert r["near"] > 0.8 and r["jump"] < 1 and r["mean"] < 2, (people, r)
    r = kit_alone(source, """const { on } = sit(g, 2), { cx, cy } = g.table; // a new one while both hands, and their pointers, are in the middle
      for (let k = 0; k < 90; k++) on((g, p) => { p.at = { x: cx, y: cy }; g.pucks = []; });
      serve(g);
      const [b] = g.pucks, was = [b.x, b.y], free = Math.min(...g.players.map((p) => Math.hypot(p.x - b.x, p.y - b.y))) - BOTH;
      for (let k = 0; k < 40; k++) on((g, p) => { p.at = { x: b.x, y: b.y }; }); // (and nobody gets into it while it waits)
      return { free, off: Math.hypot(b.x - cx, b.y - cy), still: b.x === was[0] && b.y === was[1], near: Math.min(...g.players.map((p) => Math.hypot(p.x - b.x, p.y - b.y))) / BOTH };""")
    assert r["free"] > 5 and r["off"] < 170 and r["still"] and r["near"] > 0.99, r
    for people in (2, 3, 4):
        rounds = kit_alone(source, watch + """const all = [];
          for (let i = 0; i < 20; i++) {
            let calm = 0, longest = 0, out = 0;
            Object.assign(seen, { near: 9, jump: -9 });
            last.clear();
            all.push({...yield* round(g, { people: PEOPLE, seed: 50 + i, watch(g) {
              const { cx, cy, hw, hh } = g.table;
              check(g);
              if (g.pucks.some((b) => Math.abs(b.x - cx) > hw + 30 || Math.abs(b.y - cy) > hh + 30)) out++;
              calm = g.pucks.some((b) => b.wait > 0 || Math.hypot(b.vx, b.vy) > 60) ? 0 : calm + 1 / 60;
              longest = Math.max(longest, calm);
            } }), ...seen, longest, out, table: g.table.two });
          }
          return all;""".replace("PEOPLE", str(people)))
        assert {w for x in rounds for w in x["won"]} == set(range(people)), rounds
        assert all(20 < x["seconds"] < 300 and max(x["points"]) >= 5 and x["longest"] < 4 and x["near"] > 0.8 and x["jump"] < 1 and not x["out"] and x["table"] == (people == 2) for x in rounds), rounds

    # They play for a while, and then nobody does anything any more: what is on its way then does not roll about, but goes into a goal.
    for people in (2, 4):
        r = kit_alone(source, """let longest = 0, goals = 0;
          for (let i = 0; i < 16; i++) {
            const { on } = sit(g, PEOPLE, 100 + i * 37), since = new Map();
            for (let k = 0; k < 200 + i * 40; k++) { for (const p of g.players) p.points = 0; on(think); }
            for (let k = 0; k < 60 * 20; k++) {
              for (const p of g.players) p.points = 0;
              const were = g.pucks;
              on((g, p) => { [p.at.x, p.at.y] = home(place(g, p), 200); p.at.x += place(g, p).tx * 200; p.at.y += place(g, p).ty * 200; }); // (out of the way)
              goals += were.filter((b) => !g.pucks.includes(b)).length;
              for (const b of g.pucks) {
                const met = b.wait > 0 || g.players.some((p) => Math.hypot(p.x - b.x, p.y - b.y) < BOTH + 1);
                since.set(b, met ? 0 : (since.get(b) ?? 0) + 1 / 60);
                longest = Math.max(longest, since.get(b));
              }
              if (k % 300 === 0) yield;
            }
          }
          return { longest, goals };""".replace("PEOPLE", str(people)))
        assert r["longest"] < 5 and r["goals"] > 16 * 4, (people, r)
    straight = source.replace('value: 5 }', 'value: 9 }').replace("(Math.random() - 0.5) * 0.9", "0").replace("* 130, vy", "* 300, vy").replace("* 130, wait", "* 300, wait")
    with Session("game-airhockey") as q:
        g = Played(q, straight, "(g) => ({board: {two: g.table.two, clock: Math.round(g.clock), at: Object.fromEntries(g.players.map((p) => [p.name, [Math.round(p.x / g.w * 20), Math.round(p.y / g.h * 20)]]))}})", often=True)
        ana, kim = Own(q.s, "Ana", "1000x800"), Own(q.s, "Kim", "1000x800")
        for one in (ana, kim):
            g.press(one)
            time.sleep(0.2)
        g.press(ana)
        g.until(lambda: g.phase == "play" and g.names() == ["Ana", "Kim"] and g.board["two"], "a table for two")
        g.move(kim, 240, 110) # (both stand in their goals)
        g.move(ana, 240, 500)
        near = lambda who, x, y: who in g.board["at"] and abs(g.board["at"][who][0] - x) <= 1 and abs(g.board["at"][who][1] - y) <= 1
        g.until(lambda: near("Ana", 10, 17) and near("Kim", 10, 3), "the hands to go where they point")
        g.move(ana, 100, 90)
        g.until(lambda: g.board["at"]["Ana"][1] == 11, "a hand to stay in its part")
        g.move(ana, 240, 500)
        # A finger: it comes down, slides and goes.
        for what, x in (("down", 100), (None, 300), ("up", 300)):
            q.cmd("move", kim.cursor, *g.spot(kim, x, 130))
            if what:
                q.cmd("button", kim.cursor, "left", what)
        g.until(lambda: near("Kim", 12, 4), "a hand to be where the finger was")
        # Somebody else comes in: now each has a side.
        robin = q.s.new_cursor("Robin")
        g.press(robin, 60, 300)
        g.until(lambda: not g.board["two"] and g.names() == ["Ana", "Kim", "Robin"], "a table with a place for Robin")
        # One goes: the computer's hand, and their points, until they are back.
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        had = g.one("Kim")["points"]
        seen = set()
        g.until(lambda: seen.add(tuple(g.board["at"]["Kim"])) or len(seen) > 2, "the computer to go on for Kim")
        kim = Own(q.s, "Kim", "1000x800")
        g.move(kim, 420, 90)
        g.until(lambda: not g.one("Kim")["away"] and g.one("Kim")["points"] >= had, "Kim to be back")
        # Robin has had enough, and Ana and Kim let everything in: every puck is a point, and nine of them are enough.
        for _ in range(2):
            g.press(robin, 205, 22)
            time.sleep(0.2)
        g.until(lambda: g.names() == ["Ana", "Kim"] and g.board["two"], "a table for two again")
        g.move(ana, 30, 320)
        began = g.board["clock"] # (theirs: where pictures come slowly it is slower than ours)
        # (A hand moves a little: after a minute in which nobody does, a game waits for them, and so does its clock.)
        g.until(lambda: g.move(ana, 30, 320 + int(time.time()) % 3) or g.phase == "lobby" or g.board["clock"] - began > 45, "the end", timeout=300)
        assert g.phase == "lobby", (began, g.board, g.points, g.players)
        most = max(p["points"] for p in g.players)
        assert most == 9 and {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()} == {p["name"]: int(p["points"] == 9) for p in g.players}, g.players


def test_game_paint():
    """Painting the floor: what one walks around is filled, unless there is a gap or somebody is in it; another colour is
    harder to get over; what lies about is good for a while. Then people who come, go, come back and win."""
    source = library_source("paint")
    r = kit_alone(source, """
      const { on } = sit(g, 2), [p, o] = g.players, r = {}, tile = (g.w / g.cols) * (g.h / g.rows);
      const has = (q) => Math.round(g.floor.reduce((a, v) => a + (v === q.seat), 0) * tile);
      const clean = (x, y, all = FREE) => {
        g.floor.fill(all);
        g.stale.fill(1);
        g.finds = [];
        g.next = 1e9;
        g.time = 60;
        for (const [q, a, b] of [[p, 300, 300], [o, x, y]]) { q.x = q.at.x = a; q.y = q.at.y = b; q.dir = q.vx = q.vy = q.wide = q.fast = 0; }
      };
      const walk = (...way) => { // straight from corner to corner: says how long that took
        let n = 0;
        for (const [x, y] of way) while (Math.hypot(p.x - x, p.y - y) > 9 && n++ < 900) on((g, q) => { if (q === p) q.at = { x, y }; });
        for (let k = 0; k < 15; k++) on();
        return n / 60;
      };
      const ring = [[420, 300], [420, 420], [300, 420], [300, 290]];
      clean(40, 40);
      walk(...ring.slice(0, 3), [300, 360]);
      r.open = has(p);
      walk(ring[3]);
      r.closed = has(p);
      clean(360, 360); // (the other one stands in the middle of it)
      walk(...ring);
      r.guarded = has(p);
      clean(40, 40, o.seat);
      r.slow = walk([500, 300]);
      r.over = has(p);
      walk([500, 420], [300, 420], [300, 300]);
      r.taken = has(p);
      clean(40, 40, p.seat);
      r.quick = walk([500, 300]);
      clean(40, 40);
      r.bare = walk([500, 300]);
      r.line = has(p);
      for (const what of Object.keys(FINDS)) {
        clean(40, 40);
        g.finds = [{ x: 330, y: 300, what, since: 0 }];
        r[what] = [walk([500, 300]), has(p)];
        r[what].push(g.finds.length);
      }
      count(g);
      r.points = [p.points, Math.round(has(p) / (g.w * g.h) * 100)];
      return r;""", '{"others": 1}')
    assert r["closed"] > r["open"] + 5000 and r["guarded"] < r["closed"] - 5000, r
    assert r["over"] < r["line"] * 0.8 and r["taken"] > 24000, r
    assert r["quick"] < r["bare"] * 0.95 < r["slow"] * 0.85, r
    assert r["wide"][1] > r["line"] * 1.5 and r["fast"][0] < r["bare"] * 0.8 and r["splash"][1] > r["line"] + 8000 and not any(r[k][2] for k in ("wide", "fast", "splash")), r
    assert r["points"][0] == r["points"][1], r
    for people, others in ((1, 4), (2, 1), (5, 1), (8, 1)):
        rounds = kit_alone(source, """const all = [];
          for (let i = 0; i < ROUNDS; i++) {
            let least = 1e9;
            const r = yield* round(g, { people: PEOPLE, seed: 31 + i, watch: (g) => { for (const p of g.players) least = Math.min(least, p.x, p.y, g.w - p.x, g.h - p.y); } });
            all.push({ ...r, least, sum: r.points.reduce((a, v) => a + v, 0) });
          }
          return all;""".replace("PEOPLE", str(people)).replace("ROUNDS", str(12 + 4 * max(people, others))), json.dumps({"others": others}))
        assert {w for x in rounds for w in x["won"]} == set(range(max(people, others))), (people, [x["won"] for x in rounds])
        assert all(74 <= x["seconds"] <= 77 and min(x["points"]) > 0 and 60 < x["sum"] <= 104 and x["least"] >= 12 for x in rounds), rounds

    short = re.sub(r"(seconds: .*?value: )75", r"\g<1>32", source)
    with Session("game-paint") as q:
        g = Played(q, short, "(g) => ({board: Object.fromEntries(g.players.map((p) => [p.name, [Math.round(p.x / g.w * 20), Math.round(p.y / g.h * 20)]]))})", often=True)
        kim = Own(q.s, "Kim", "1000x800")
        ana = q.s.new_cursor("Ana")
        for one in (ana, kim, ana):
            g.press(one, 240, 300)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.names(bot=False) == ["Ana", "Kim"] and len(g.players) == 4, "two of them and two of the computer's")
        near = lambda who, x, y: abs(g.board[who][0] - x) <= 1 and abs(g.board[who][1] - y) <= 1
        # With a finger only: where it is when it has come down, and where it slides to.
        q.cmd("move", kim.cursor, *g.spot(kim, 60, 90))
        q.cmd("button", kim.cursor, "left", "down")
        g.until(lambda: near("Kim", 2, 2), "Kim to walk to the finger")
        q.cmd("move", kim.cursor, *g.spot(kim, 420, 90))
        g.until(lambda: near("Kim", 17, 2), "Kim to follow it")
        q.cmd("button", kim.cursor, "left", "up")
        # Somebody comes in where the computer was, with what that one had.
        robin, had = q.s.new_cursor("Robin"), {p["seat"]: p["points"] for p in g.players if p["bot"]}
        g.press(robin, 240, 300)
        g.until(lambda: "Robin" in g.names(bot=False) and len(g.players) == 4, "Robin to come in")
        assert g.one("Robin")["points"] >= had[g.one("Robin")["seat"]] - 4 > 0, (had, g.players)
        # Kim goes: the computer walks for them, and what is theirs stays theirs.
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        seen = set()
        g.until(lambda: seen.add(tuple(g.board["Kim"])) or len(seen) > 4, "the computer to walk for Kim")
        kim = Own(q.s, "Kim", "1000x800")
        g.move(kim, 420, 500)
        g.until(lambda: not g.one("Kim")["away"] and g.one("Kim")["points"] > 0 and near("Kim", 17, 18), "Kim to be back")
        g.until(lambda: g.phase == "lobby", "the end", timeout=40)
        most = max(p["points"] for p in g.players)
        assert {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()} == {p["name"]: int(p["points"] == most) for p in g.players if not p["bot"]}, g.players


def test_game_ring():
    """Out of the ring: a press thrusts towards the pointer and has to load again; whoever is hit flies, and is out past the
    edge; those who are still in get a point, and who did it one more; the floor falls. Then people who come, go and win."""
    source = library_source("ring")
    r = kit_alone(source, """
      const { on } = sit(g, 3), [p, o, x] = g.players, r = {};
      const put = (...at) => {
        g.size = g.full;
        g.falls = 1e9;
        g.over = 0;
        g.players.forEach((q, i) => { const [a, b] = at[i] ?? [0, 0]; stand(g, q, 0); q.fell = at[i] ? 0 : 1e9; q.x = q.at.x = g.cx + a; q.y = q.at.y = g.cy + b; q.points = 0; });
      };
      const fast = (q) => Math.round(Math.hypot(q.vx, q.vy));
      put([-150, 0], [100, 200]);
      p.at.x += 260;
      for (let k = 0; k < 40; k++) on();
      r.rolls = fast(p);
      thrust(g, p);
      r.thrust = fast(p);
      for (let k = 0; k < 12; k++) on();
      const was = p.load;
      thrust(g, p);
      r.again = p.load === was;
      for (let k = 0; k < 90; k++) on();
      r.loaded = p.load;
      put([-90, 0], [0, 0]); // from behind, at somebody who stands still
      p.at.x = g.cx + 30;
      thrust(g, p);
      for (let k = 0; k < 20; k++) on();
      r.passed = [fast(o), fast(p), Math.round(o.x - g.cx)];
      put([g.full - 90, 0], [g.full - 30, 0], [0, -100]); // and one at the edge
      p.at.x = g.cx + g.full + 60;
      o.at.x = g.cx;
      thrust(g, p);
      r.edge = [];
      for (let k = 0; k < 120 && !o.fell; k++) { on(); p.at.x = p.x - 40; if (!o.fell && Math.hypot(o.x - g.cx, o.y - g.cy) > g.size) r.edge.push(Math.hypot(o.x - g.cx, o.y - g.cy) - g.size); }
      r.fell = !!o.fell;
      r.points = g.players.map((q) => q.points);
      put([0, 0], [0, 100]);
      const size = g.size;
      g.falls = 0.5;
      for (let k = 0; k < 40; k++) on();
      r.less = size - g.size;
      // A finger that is held, or slides, only steers; a tap does it when it is let go. Who points about without a press does it at once.
      const by = { id: 1, who: "w0", name: "Ana", color: "#4299ff" }, e = g.$, finger = (phase, x, y, button = 0) => e.drag({ phase, by, x, y, dx: 0, dy: 0, button });
      const wait = (n, each) => { for (let k = 0; k < n; k++) on((g, q) => { if (q === p) each?.(k); }); }, does = (fn) => { p.load = 0; fn(); return p.load > 0; };
      put([0, 0], [0, 150]);
      g.falls = 1e9;
      finger("start", 300, 120);
      finger("end", 300, 120);
      wait(50);
      r.finger = [does(() => { finger("start", 300, 120); wait(30); finger("end", 300, 120); }), does(() => { wait(12); finger("start", 100, 120); wait(3); finger("end", 200, 160); }),
        does(() => { wait(12); finger("start", 300, 300); wait(1); p.held = p.load; wait(4); finger("end", 302, 300); }), p.held,
        does(() => { wait(12); finger("start", 300, 300, 2); wait(4); finger("end", 300, 300, 2); })]; // (so a finger that has rested arrives)
      r.mouse = does(() => { wait(20, (k) => { p.at.x = 200 + k * 3; }); finger("start", 240, 300); });
      finger("end", 240, 300);
      return r;""", '{"others": 2, "rounds": 1}')
    # Who is out first of four or more does not watch for long: the floor goes soon, with the same sign. Of three it goes as ever.
    for people in (3, 4, 8):
        seen = kit_alone(source, """const { on } = sit(g, PEOPLE), [p] = g.players, far = (i) => (i / (PEOPLE - 1)) * 6.283;
          const still = (g, q) => { const i = g.players.indexOf(q); q.at = i ? { x: g.cx + Math.cos(far(i)) * 78, y: g.cy + Math.sin(far(i)) * 78 } : { x: g.cx, y: -900 }; }; // (one walks off, and the others do nothing)
          g.players.forEach((q, i) => { if (i) { q.x = g.cx + Math.cos(far(i)) * 78; q.y = g.cy + Math.sin(far(i)) * 78; } });
          let first = 0, least = 9, was = [], told = 0;
          while (!g.over && g.t < 90) {
            on(still);
            if (p.fell && !first) first = g.t;
            if (was[0] > g.size) least = Math.min(least, told); // (for how long one saw that just this would fall)
            if (was[0] !== g.size || was[1] !== g.band) told = 0;
            if (g.falls < WARN) told += 1 / 60;
            was = [g.size, g.band];
          }
          return { watched: g.t - first, haste: g.haste, least };""".replace("PEOPLE", str(people)), '{"others": 2, "rounds": 1}')
        assert seen["haste"] == (people > 3) and (seen["watched"] < 10.6 if people > 3 else seen["watched"] > 14) and seen["least"] > 1.5, (people, seen)
    assert 120 < r["rolls"] < 170 and r["thrust"] > 300 and r["again"] and r["loaded"] == 0, r
    assert r["finger"] == [False, False, True, 0, False] and r["mouse"], r
    assert r["passed"][0] > 2 * r["passed"][1] and r["passed"][2] > 30, r
    assert r["fell"] and r["points"] == [2, 0, 1] and r["less"] == 32, r
    for people, others in ((1, 2), (2, 2), (5, 2), (8, 2)):
        rounds = kit_alone(source, """const all = [];
          for (let i = 0; i < ROUNDS; i++) {
            let longest = 0;
            all.push({ ...yield* round(g, { people: PEOPLE, seed: 90 + i, watch: (g) => { longest = Math.max(longest, g.t); } }), longest, game: g.game });
          }
          return all;""".replace("PEOPLE", str(people)).replace("ROUNDS", str(10 + 5 * max(people, others))), json.dumps({"others": others}))
        many = max(people, others)
        assert {w for x in rounds for w in x["won"]} == set(range(many)), (people, [x["won"] for x in rounds])
        # (In each of five rounds all but one fall. For the first there is a point for everybody else, and so on.)
        most = 5 * (many * (many - 1) // 2 + many - 1)
        assert all(x["seconds"] < 220 and x["longest"] < 50 and x["game"] == 5 and most * 0.7 < sum(x["points"]) <= most for x in rounds), rounds

    with Session("game-ring") as q:
        g = Played(q, re.sub(r"(rounds: .*?value: )5", r"\g<1>2", source), """(g) => ({board: {game: g.game, size: Math.round(g.size), on: g.players.filter((p) => !p.fell).map((p) => p.name), load: Object.fromEntries(g.players.map((p) => [p.name, p.load > 0])),
            at: Object.fromEntries(g.players.map((p) => [p.name, [Math.round(p.x / g.w * 20), Math.round(p.y / g.h * 20)]]))}})""", often=True)
        kim = Own(q.s, "Kim", "1000x800")
        ana = q.s.new_cursor("Ana")
        for one in (ana, kim, ana):
            g.press(one, 240, 303)
            time.sleep(0.2)
        g.until(lambda: g.phase == "play" and g.names(bot=False) == ["Ana", "Kim"] and len(g.players) == 4, "two of them and two of the computer's")
        # A finger that is held only steers, and a tap is a thrust.
        q.cmd("move", kim.cursor, *g.spot(kim, 240, 303))
        q.cmd("button", kim.cursor, "left", "down")
        time.sleep(0.6)
        q.cmd("button", kim.cursor, "left", "up")
        time.sleep(0.3)
        assert not g.board["load"]["Kim"], g.board
        q.cmd("move", kim.cursor, *g.spot(kim, 250, 330))
        q.cmd("button", kim.cursor, "left")
        g.until(lambda: g.board["load"]["Kim"], "a thrust")
        # Robin comes in, in place of one of the computer's: that is for the next round.
        robin = q.s.new_cursor("Robin")
        time.sleep(2)
        g.press(robin, 240, 303)
        g.until(lambda: "Robin" in g.names() and len(g.players) == 4, "Robin to be in")
        assert g.board["game"] > 1 or "Robin" not in g.board["on"], g.board
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        kim = Own(q.s, "Kim", "1000x800")
        g.move(kim, 240, 303)
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        g.until(lambda: g.board["game"] == 2 and g.phase == "play" and set(g.names()) == set(g.board["on"]), "the second round, with all of them", timeout=60)
        # Ana walks off by herself: nobody else has to do anything for that.
        g.move(ana, 20, 540)
        g.until(lambda: "Ana" not in g.board["on"], "Ana to be out")
        g.until(lambda: g.phase == "lobby", "the end", timeout=60)
        most = max(p["points"] for p in g.players)
        assert most > 0 and {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()} == {p["name"]: int(p["points"] == most) for p in g.players if not p["bot"]}, g.players


def test_game_trails():
    """Light trails: whoever touches a line is out and the line goes with them; a gap lets one through, a hop gets one over;
    a pointer that rests makes nobody go round in circles, and the walls do no harm. Then people who come, go and win."""
    source = library_source("trails")
    r = kit_alone(source, """
      const { on } = sit(g, 3), [p, o, x] = g.players, r = {};
      const put = (q, a, b, dir) => { stand(g, q, 0); Object.assign(q, { x: a, y: b, dir }); q.at.x = a + Math.cos(dir) * 900; q.at.y = b + Math.sin(dir) * 900; };
      const fresh = () => { lay(g); g.lines = []; for (const q of g.players) q.points = 0; put(x, 30, 20, 0); put(o, 400, 100, Math.PI / 2); put(p, 100, 20, 0); };
      const run = (seconds, each) => { for (let t = 0; t < seconds; t += 1 / 60) { on(); each?.(t); } };
      const state = () => [!!p.fell, !!o.fell, !!x.fell, g.players.map((q) => q.points).join()];
      fresh(); // right through the line of another one
      put(p, 100, 300, 0);
      run(2.6);
      r.through = [...state(), !!p.line.gone, Math.round(p.x)];
      fresh(); // (that one goes down: a line from 270 to 520, then a gap to 578)
      put(p, 30, 60, 0);
      run(3.7);
      r.line = [!!touches(g, x, 400, 400, 7), !!touches(g, x, 400, 549, 7)];
      put(p, 200, 549, 0);
      run(1.8);
      r.gap = [!!p.fell, p.x > 415];
      for (const [name, off] of [["beside", 10], ["on", 4]]) {
        fresh();
        run(3.7);
        put(p, 400 - off, 285, Math.PI / 2);
        run(1.2);
        r[name] = !!p.fell;
      }
      fresh(); // over it, which leaves a gap in one's own, and has to load again
      run(3.7);
      put(p, 120, 400, 0);
      p.load = 0;
      let pressed = 0;
      run(2.6, () => { if (p.x > 368 && !pressed++) hop(g, p); if (pressed && !(p.air > 0)) { hop(g, p); r.twice ||= p.air > 0; } });
      const mine = g.dots.flat().filter((d) => d.line === p.line).map((d) => d.x);
      r.hop = [!!p.fell, p.x > 415, mine.some((a) => a > 320 && a < 366), mine.some((a) => a > 376 && a < 424)];
      fresh(); // onto a line and along it: that is good for getting across, not for riding
      run(3.7);
      put(p, 400, 285, Math.PI / 2);
      p.load = 0;
      hop(g, p);
      let air = 0, high = 1;
      run(1.2, (t) => { if (p.air > 0 && !p.fell) { air += 1 / 60; if (t > 0.15) high = Math.min(high, p.high); } });
      r.along = [!!p.fell, air > 0.7 && air < 0.9, high > 0.8];
      fresh(); // one's own is a line like any other
      put(p, 200, 300, 0);
      p.far = 170;
      const way = [[330, 300], [330, 420], [240, 420], [240, 200]];
      run(4.5, () => { if (Math.hypot(way[0][0] - p.x, way[0][1] - p.y) < 24 && way.length > 1) way.shift(); [p.at.x, p.at.y] = way[0]; });
      r.own = [...state(), Math.abs(p.y - 300) < 30];
      fresh(); // both at once
      put(p, 40, 300, 0);
      put(o, g.w - 40, 300, Math.PI);
      run(2.2);
      r.both = state();
      fresh(); // a pointer that rests: there, and then straight on
      put(p, 120, 200, 0);
      Object.assign(p.at, { x: 240, y: 260 });
      let near = 1e9, turned = 0, was = null, tight = 0, last = p.dir;
      run(2.4, () => { near = Math.min(near, Math.hypot(p.x - 240, p.y - 260)); tight = Math.max(tight, Math.abs(turn(p.dir - last)) * 60); last = p.dir; if (p.met) { was ??= p.dir; turned = Math.max(turned, Math.abs(turn(p.dir - was))); } });
      r.rests = [near < 21, was !== null, turned < 0.01, tight < SPEED / BEND + 0.01];
      fresh();
      put(p, 200, 300, 0);
      let round = 0;
      last = 0;
      run(1.6, () => { Object.assign(p.at, { x: p.x - Math.sin(p.dir) * 32, y: p.y + Math.cos(p.dir) * 32 }); round += Math.abs(turn(p.dir - last)); last = p.dir; }); // (and one that is too near to get at)
      r.round = round < 1;
      fresh(); // straight at the wall: along it
      put(p, 300, 90, -Math.PI / 2);
      run(1.6);
      r.wall = [!!p.fell, Math.round(p.y), Math.abs(p.x - 300) > 60];
      // A finger that is held, or slides, only steers; a tap does it when it is let go. Who points about without a press does it at once.
      const by = { id: 1, who: "w0", name: "Ana", color: "#4299ff" }, e = g.$, finger = (phase, x, y, button = 0) => e.drag({ phase, by, x, y, dx: 0, dy: 0, button });
      const wait = (n, each) => { for (let k = 0; k < n; k++) on((g, q) => { if (q === p) each?.(k); }); }, does = (fn) => { p.load = 0; fn(); return p.load > 0; };
      fresh();
      put(p, 100, 560, 0);
      g.t = -99;
      finger("start", 300, 120);
      finger("end", 300, 120);
      wait(50);
      r.finger = [does(() => { finger("start", 300, 120); wait(30); finger("end", 300, 120); }), does(() => { wait(12); finger("start", 100, 120); wait(3); finger("end", 200, 160); }),
        does(() => { wait(12); finger("start", 300, 300); wait(1); p.held = p.load; wait(4); finger("end", 302, 300); }), p.held,
        does(() => { wait(12); finger("start", 300, 300, 2); wait(4); finger("end", 300, 300, 2); })]; // (so a finger that has rested arrives)
      r.mouse = does(() => { wait(20, (k) => { p.at.x = 200 + k * 3; }); finger("start", 240, 300); });
      finger("end", 240, 300);
      return r;""", '{"others": 2, "rounds": 1}')
    assert r["through"][:5] == [True, False, False, "0,2,1", True] and r["through"][5] < 410, r
    assert r["line"] == [True, False] and r["gap"] == [False, True], r
    assert r["wall"] == [False, 13, True], r
    assert not r["beside"] and r["on"], r
    assert r["hop"] == [False, True, True, False] and not r.get("twice"), r
    assert r["finger"] == [False, False, True, 0, False] and r["mouse"], r
    assert r["along"] == [True] * 3, r
    assert r["own"] == [True, False, False, "0,1,1", True], r
    assert r["both"] == [True, True, False, "1,1,2"], r
    assert r["rests"] == [True] * 4 and r["round"], r
    for people, others in ((1, 2), (2, 2), (4, 2), (6, 2)):
        many = max(people, others)
        rounds = kit_alone(source, """const all = [];
          for (let i = 0; i < ROUNDS; i++) {
            let longest = 0, out = 0, air = 0;
            all.push({ ...yield* round(g, { people: PEOPLE, seed: 50 + i, watch: (g) => { longest = Math.max(longest, g.t); for (const p of g.players) { p.flown = p.air > 0 && !p.fell && !g.over ? (p.flown ?? 0) + 1 / 60 : 0; air = Math.max(air, p.flown); } for (const p of g.players) if (!p.fell && !(p.x > 9 && p.y > 9 && p.x < g.w - 9 && p.y < g.h - 9)) out++; } }), longest, out, air, game: g.game });
          }
          return all;""".replace("PEOPLE", str(people)).replace("ROUNDS", str(10 + 4 * many)), json.dumps({"others": others}))
        assert {w for x in rounds for w in x["won"]} == set(range(many)), (people, [x["won"] for x in rounds])
        assert all(x["seconds"] < 240 and x["longest"] < 60 and 0.45 < x["air"] < 0.9 and not x["out"] and x["game"] == 5 and sum(x["points"]) > 0 for x in rounds), rounds

    says = "function aims(c, g) {\n"
    assert source.count(says) == 1
    tells = source.replace(says, says + '  if (g.phase === "ready") for (const p of riding(g)) console.log(`aims ${p.name} ${Math.round((aimed(g, p).x / g.w) * 480)} ${Math.round(46 + (aimed(g, p).y / g.h) * 514)}`);\n')
    with Session("game-trails") as q:
        g = Played(q, re.sub(r"(rounds: .*?value: )5", r"\g<1>2", tells), """(g) => ({board: {game: g.game, on: g.players.filter((p) => !p.fell).map((p) => p.name), load: Object.fromEntries(g.players.map((p) => [p.name, p.load])), 
            at: Object.fromEntries(g.players.map((p) => [p.name, [p.x / g.w, p.y / g.h, Math.cos(p.dir), Math.sin(p.dir)]]))}})""", often=True)
        kim = Own(q.s, "Kim", "1000x800")
        ana = q.s.new_cursor("Ana")
        for one in (ana, kim, ana):
            g.press(one, 240, 303)
            time.sleep(0.2)
        g.until(lambda: g.phase != "lobby" and g.names(bot=False) == ["Ana", "Kim"] and len(g.players) == 4, "two of them and two of the computer's")
        # In the countdown a dotted line goes to where each of them points, at once and not with the next number.
        def drawn():
            with open(q.log) as f:
                return [(int(x), int(y)) for x, y in re.findall(r"widget: aims Kim (-?\d+) (-?\d+)", f.read())]
        wait_for(drawn, "the countdown")
        time.sleep(0.5) # (until nothing else has it drawn)
        before = len(drawn())
        for i in range(21):
            g.move(kim, 100 + i * 10, 200)
            time.sleep(0.05)
        went = set(drawn()[before:])
        went = [x for x, y in went if 98 < x < 302 and abs(y - 200) < 3]
        assert len(went) > 12, went
        g.until(lambda: g.phase == "play", "it to begin")
        # A tap is a hop. A finger that is held only steers: they turn to where it is.
        q.cmd("move", kim.cursor, *g.spot(kim, 40, 70))
        q.cmd("button", kim.cursor, "left")
        g.until(lambda: g.board["load"]["Kim"] > 2, "a hop")
        q.cmd("move", kim.cursor, *g.spot(kim, 20, 60))
        q.cmd("button", kim.cursor, "left", "down")
        g.until(lambda: "Kim" not in g.board["on"] or g.board["at"]["Kim"][0] < 0.35 or g.board["at"]["Kim"][2] < -0.3, "Kim to turn to the finger")
        q.cmd("button", kim.cursor, "left", "up")
        robin = q.s.new_cursor("Robin")
        g.press(robin, 240, 303)
        g.until(lambda: "Robin" in g.names() and len(g.players) == 4, "Robin to be in")
        assert g.board["game"] > 1 or "Robin" not in g.board["on"], g.board
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        kim = Own(q.s, "Kim", "1000x800")
        g.move(kim, 240, 303)
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        g.until(lambda: g.board["game"] == 2 and g.phase == "play" and set(g.names()) == set(g.board["on"]), "the second round, with all of them", timeout=60)
        g.until(lambda: g.phase == "lobby", "the end", timeout=80)
        most = max(p["points"] for p in g.players)
        assert most > 0 and {x["name"]: x["won"] for x in q.data(g.id)["standings"]["by"].values()} == {p["name"]: int(p["points"] == most) for p in g.players if not p["bot"]}, g.players


def test_game_picture():
    """The picture of a game in the library is that of one in the middle of it, also where something happens only after a while."""
    source = """
export const widget = {name: "Later", size: [300, 300], sample: {players: [{name: "Ana"}, {name: "Kim"}], run: 5}};
export default function Later() {
  const game = useGame({players: [2, 2], bots: true, turns: true, start(g) { g.log = []; }, bot(g, p) { g.later(900, () => { g.log.push(p.name); g.next(); }); }});
  return <Game of={game} how="Wait." draw={(c, g) => console.log(g.log.join("+"))} />;
}
"""
    with tempfile.TemporaryDirectory() as dir:
        with open(f"{dir}/later.jsx", "w") as f:
            f.write(source)
        r = subprocess.run([os.environ.get("QOO_WIDGET_BIN", f"{ROOT}/widgets/build/qoo-widget"), "--check", "--sample", f"{dir}/later.jsx"],
                           env={**os.environ, "QOO_WIDGETS_JS": f"{HERE}/../js", "QOO_WIDGET_LOG": "1"}, capture_output=True, text=True, timeout=30)
    assert "widget: Ana+Kim+Ana+Kim+Ana" in r.stderr and not json.loads(r.stdout)["error"], (r.stdout, r.stderr)


BY_ITSELF = """
function useByItself(g, seed, most, tell) {
  const [n, set] = useState(0), e = g.$, { rules } = e;
  if (!n) {
    let k = seed * 7919 + 17;
    Math.random = () => { k = (k * 48271) % 2147483647; return k / 2147483647; };
    for (let i = 0; i < 5; i++) Math.random();
    g.later = (ms, fn) => { g.now += ms; fn(); };
    g.round = seed;
    e.stop();
    g.phase = "play";
  }
  let steps = n;
  for (; steps < n + 600 && g.phase === "play"; steps++) {
    g.now += 1000 / 30;
    if (rules.turns) rules.bot(g, g.turn, 0);
    else for (const p of g.players) if (!p.out) rules.bot(g, p, 1 / 30);
    rules.step?.(g, 1 / 30);
  }
  const over = g.phase !== "play" || steps >= most * 30;
  useEffect(() => { if (over) console.log("by itself " + JSON.stringify({over: g.phase !== "play", seconds: Math.round(steps / 30), points: g.points, text: e.outcome?.text, won: (e.outcome?.won ?? []).map((p) => p.seat), each: g.players.map((p) => p.points), ...tell?.(g)})); else set(steps); }, [steps]);
}
"""


def by_itself(name, rounds=20, most=900, tell="null", settings={}, changes=()):
    """The computer plays a game with itself, without a window and as quickly as it goes, always the
    same way for the same number. Any mistake in it, and one that does not end, is said by name."""
    source = library_source(name)
    for a, b in changes:
        assert a in source, a
        source = source.replace(a, b)
    assert source.count("return <Game") == 1
    said, running = [], []
    with tempfile.TemporaryDirectory() as dir:
        for seed in range(1, rounds + 1):
            with open(f"{dir}/{seed}.jsx", "w") as f:
                f.write(source.replace("return <Game", f"useByItself(game, {seed}, {most}, {tell}); return <Game") + BY_ITSELF)
        for seed in range(1, rounds + 1):
            running.append(subprocess.Popen([os.environ.get("QOO_WIDGET_BIN", f"{ROOT}/widgets/build/qoo-widget"), "--check", "--settings", json.dumps(settings), f"{dir}/{seed}.jsx"],
                                            env={**os.environ, "QOO_WIDGETS_JS": f"{HERE}/../js", "QOO_WIDGET_LOG": "1"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            if len(running) == 3 or seed == rounds: # (a few at a time)
                for one in running:
                    out, err = one.communicate(timeout=60)
                    found = re.search(r"by itself (.*)", err)
                    assert found and not json.loads(out)["error"], f"round {len(said) + 1}: {out[:600]} {err[-600:]}"
                    said.append(json.loads(found.group(1)))
                    assert said[-1]["over"], f"round {len(said)} does not end: {said[-1]}"
                running = []
    return said


def test_game_nightwatch():
    """Night watch: who shoots what, lights that go out, who is out comes back after the wave, what is caught helps all,
    the computer flies for who goes away, the end of a night and the next one, and how hard it is."""
    waves = """WAVES.splice(0, 8,
      ["one", (g) => { g.players[1] && (g.players[1].safe = 5); come(g, 0, "beetle", {from: 0.2, hp: 1, in: 300}); }],
      ["through", (g) => come(g, 0, "beetle", {from: 0.5, hp: 1, in: 400})],
      ["out", (g) => { g.players[1].shield = 1; come(g, 0, "beetle", {from: 0.8, hp: 90, in: 300}); }],
      ["gift", (g) => { g.out(g.players[1]); g.players[0].shield = 1; come(g, 0, "beetle", {from: 0.5, hp: 90, in: 300}); g.gifts.push({kind: "shield", x: g.w * 0.8, y: 200, t: 0}); }],
      LAST);
export default function"""
    both = """["all out", (g) => { for (const p of g.players) { p.shield = 1; come(g, 3, "beetle", {from: 0.2 + 0.6 * p.seat, hp: 90, in: 300}); } }]"""
    more = "(g) => ({board: {wave: g.wave, lit: g.lit.filter((on) => on).length, at: Object.fromEntries(g.players.map((p) => [p.name, [Math.round(p.x / g.w * 480), Math.round(p.y / g.h * 534), p.shield, p.out]]))}})"
    source = library_source("nightwatch").replace("fps: 60", "fps: 30")
    with Session("game-nightwatch") as q:
        g = Played(q, source.replace("export default function", waves.replace("LAST", both)), more)
        kim = Own(q.s, "Kim", "1000x800")
        g.press(1)
        time.sleep(0.2)
        g.press(kim)
        g.press(1)
        g.until(lambda: g.phase == "play" and g.names() == ["1", "Kim"], "the two of them")
        # A ship is a little over the pointer, where a finger does not cover it.
        g.press(1, 96, 500)
        g.press(kim, 384, 500)
        def named(): # (who it is stands over the ship, as long as nothing can touch it)
            image, (x, y, *_) = qoo_tests.shot_image(q.cmd("shot", "window", g.w["id"])), g.board["at"]["Kim"]
            return sum(image.getpixel((round(x + dx), round(y + 46 - 37)))[:3] == image.getpixel((round(x), round(y + 46 - 11)))[:3] for dx in (-14, 14))
        wait_for(lambda: named() == 2, "the name over the ship")
        time.sleep(1)
        g.press(1, 96, 500)
        x, y, *_ = g.until(lambda: g.board["at"]["1"][0] < 130 and g.board["at"]["1"], "the ship to be there")
        assert abs(x - 96) < 8 and 30 < 500 - 46 - y < 80, (x, y)
        wait_for(lambda: named() == 0, "nothing over the ship, when one has to look there")
        g.until(lambda: g.one("1")["points"] == 40, "what has come over the first one's ship")
        assert g.one("Kim")["points"] == 0 and g.board["lit"] == 10, g.board
        # Nobody is where the next one comes: a light goes out.
        g.until(lambda: g.board["lit"] == 9 and g.board["wave"] == 2, "a light to go out")
        # Kim is hit, and is there again once the others are through with it.
        g.until(lambda: g.one("Kim")["out"] and g.board["wave"] == 3, "Kim to be out")
        g.until(lambda: not g.one("Kim")["out"], "Kim to be back")
        assert g.board["at"]["Kim"][2] == 2, g.board
        # Out again, but still able to catch something for both of them.
        g.until(lambda: g.one("Kim")["out"] and g.board["wave"] == 4, "Kim to be out again")
        g.until(lambda: g.one("Kim")["out"] and g.one("Kim")["points"] == 25 and g.board["at"]["1"][2] == 2, "a shield for the other one")
        # One goes: the computer flies on with that ship. And is back.
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        kim = Own(q.s, "Kim", "1000x800")
        g.move(kim, 384, 480)
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        g.until(lambda: g.phase == "lobby", "the end, with all of them out", timeout=25)
        data = wait_for(lambda: (d := q.data(g.id)).get("best") and d.get("nights") and d, "the best")
        assert data["best"]["points"] == g.points and set(data["best"]["names"]) == {"1", "Kim"} and data["nights"]["night"] == 1, data
    with Session("game-nightwatch-2") as q: # (one alone, with the computer's, makes it to the morning)
        g = Played(q, source.replace("export default function", waves[:waves.index('["through"')] + ");\nexport default function"), more)
        g.press(1)
        time.sleep(0.2)
        g.press(1)
        g.until(lambda: g.phase == "play" and len(g.names(bot=True)) == 1, "the computer's ship")
        g.until(lambda: g.phase == "lobby", "the morning", timeout=25)
        assert g.points >= 40 + 100 + 500, g.points
        assert wait_for(lambda: q.data(g.id).get("nights"), "the next night")["night"] == 2
    # And all of the night, by the computer: two make it mostly in the first, and not any more in the fifth.
    tell = "(g) => ({wave: g.wave, lit: g.lit.filter((on) => on).length, lost: g.losses ?? 0})"
    lost = [("  g.lit[best] = false;\n", "  g.lit[best] = false;\n  g.losses = (g.losses ?? 0) + 1;\n")]
    first = by_itself("nightwatch", tell=tell, changes=lost)
    second = by_itself("nightwatch", tell=tell, changes=[*lost, ("nights.night : 1", "nights.night : 2")])
    fifth = by_itself("nightwatch", tell=tell, rounds=12, changes=[("nights.night : 1", "nights.night : 5")])
    won = lambda all: sum(r["text"].startswith("Morning") for r in all) / len(all)
    assert won(first) >= 0.7 and won(second) <= won(first) - 0.15 and won(fifth) <= 0.4, (first, second, fifth)
    assert sum(r["lost"] for r in first) >= 1.2 * len(first), f"the lights are in no danger: {first}"
    assert all(20 < r["seconds"] < 300 for r in first) and all(min(r["each"]) > 0 for r in first), first


def test_game_pairs():
    """Pairs: two that match are theirs and they go on, two that do not are turned back and it is the next one's turn; a finger that
    slides; a game that goes on when qoo starts anew; the end; boards for few and for many; the computer does not know it all."""
    more = """(g) => ({board: {cards: g.cards, open: g.open.map((o) => o.i), cols: g.cols,
      spots: g.cards.map((_, i) => place(g, i).map((v, k) => Math.round(v * g.$.view.k + (k ? g.$.view.y + 46 : g.$.view.x))))}})"""
    with Session("game-pairs") as q:
        g = Played(q, library_source("pairs"), more)
        kim = Own(q.s, "Kim", "1000x800")
        who = {"1": 1, "Kim": kim}
        g.press(1)
        time.sleep(0.2)
        g.press(kim)
        time.sleep(0.2)
        g.press(1)
        g.until(lambda: g.phase == "play" and g.names() == ["1", "Kim"] and g.turn == "1", "the two of them")
        assert len(g.board["cards"]) == 20 and sorted(c["what"] for c in g.board["cards"])[::2] == sorted({c["what"] for c in g.board["cards"]}), g.board
        left = lambda: [i for i, c in enumerate(g.board["cards"]) if c["by"] < 0]
        same = lambda i: next(k for k in left() if k != i and g.board["cards"][k]["what"] == g.board["cards"][i]["what"])
        def turn(name, i):
            g.press(who[name], *g.board["spots"][i])
            g.until(lambda: i in g.board["open"] or g.board["cards"][i]["by"] >= 0, f"card {i} to be turned over")
        # Two that do not match: they are turned back after a while, and it is Kim's turn.
        a = left()[0]
        b = next(i for i in left() if i not in (a, same(a)))
        turn("1", a)
        g.press(1, *g.board["spots"][a])
        g.press(kim, *g.board["spots"][b]) # (neither the same again nor somebody else is the second one)
        time.sleep(0.5)
        assert g.board["open"] == [a] and g.turn == "1", g.board["open"]
        turn("1", b)
        time.sleep(0.8)
        assert g.board["open"] == [a, b] and g.turn == "1", "there was no time to look at them"
        g.until(lambda: g.turn == "Kim" and g.board["open"] == [], "them to be turned back")
        # Two that match: a point, and it is still Kim's turn.
        turn("Kim", a)
        turn("Kim", same(a))
        g.until(lambda: g.one("Kim")["points"] == 1 and g.board["open"] == [], "a pair")
        assert g.turn == "Kim" and [c["by"] for c in g.board["cards"]].count(1) == 2 and len(left()) == 18, g.board
        # A finger comes down on one and slides to another.
        c, d = left()[:2]
        x, y = kim.spot(g.title, *g.board["spots"][c])
        kim.cmd("move", x, y)
        kim.cmd("button", "left", "down")
        kim.cmd("move", *kim.spot(g.title, *g.board["spots"][d]))
        time.sleep(0.2)
        assert g.board["open"] == [], g.board["open"]
        kim.cmd("button", "left", "up")
        g.until(lambda: g.board["open"] == [d], "the one where it was let go")
        # It goes on when qoo starts anew, and Kim has the place again.
        time.sleep(0.5)
        before = g.board["cards"]
        q.again()
        g.w = q.window(g.id)
        g.until(lambda: g.phase == "play" and g.board["cards"] == before and g.board["open"] == [d] and g.turn == "Kim", "the same game")
        kim = who["Kim"] = Own(q.s, "Kim", "1000x800")
        g.move(kim, 200, 300)
        g.until(lambda: not g.one("Kim")["away"], "Kim to be back")
        e = next(i for i in left() if i not in (d, same(d)))
        turn("Kim", e)
        g.until(lambda: g.turn == "1", "the next turn")
        # And all the others, one after the other.
        while len(left()) > 2:
            i = left()[0]
            k, n = same(i), len(left())
            turn("1", i)
            turn("1", k)
            g.until(lambda: len(left()) == n - 2 and g.board["open"] == [], "a pair")
            assert g.turn == "1"
        i, k = left()
        turn("1", i)
        turn("1", k)
        g.until(lambda: g.phase == "lobby", "the end")
        assert {x["name"]: x["won"] for x in wait_for(lambda: q.data(g.id).get("standings"), "who has won")["by"].values()} == {"1": 1, "Kim": 0}
    with Session("game-pairs-2") as q: # (one alone plays with the computer)
        g = Played(q, library_source("pairs"), more)
        g.alone(1)
        bot = g.until(lambda: g.phase == "play" and g.names(bot=True), "the computer")[0]
        cards = g.board["cards"]
        a = 0
        b = next(i for i in range(1, 20) if cards[i]["what"] != cards[a]["what"])
        for i in (a, b):
            g.press(1, *g.board["spots"][i])
            time.sleep(0.4)
        g.until(lambda: g.turn == bot and len(g.board["open"]) == 1, "the computer's first")
        g.until(lambda: g.turn == "1" or g.one(bot)["points"], "its second")
    # By itself: each of them wins some, and it does not find them all at once.
    for n, cards in ((2, 20), (4, 30), (6, 42)):
        rounds = by_itself("pairs", tell="(g) => ({cards: g.cards.length, seats: [...new Set(g.cards.map((c) => c.by))].length})", changes=[("bots: settings.computer ? 2 : 0", f"bots: {n}")])
        assert all(r["cards"] == cards and sum(r["each"]) == cards / 2 and r["won"] is not None for r in rounds), rounds[:3]
        assert len({s for r in rounds for s in r["won"]}) >= min(n, 4), [r["won"] for r in rounds]
        assert all(max(r["each"]) < cards / 2 for r in rounds), [r["each"] for r in rounds]


def test_game_minefield():
    """Minefield: the first press is no mine and opens some, flags of who set them, with a finger that stays and with the switch, opening
    around a number, who hits a mine sits out for a while and the others go on, going and coming back, a restart, and the end."""
    more = """(g) => ({board: {cols: g.cols, rows: g.rows, open: g.open, near: g.near, mine: g.mine, flag: g.flag.map((f) => f?.letter ?? null), boom: g.boom.map((f) => f?.letter ?? null),
      left: g.left, hits: g.hits, many: g.many, fair: g.fair, cell: CELL * g.$.view.k, x: g.$.view.x, y: g.$.view.y + 46, w: g.$.view.k * g.w, flagging: g.players.filter((p) => p.flagging).map((p) => p.name)}})"""
    source = library_source("minefield").replace("DIZZY = 6000", "DIZZY = 3000")
    with Session("game-minefield") as q:
        g = Played(q, source, more)
        kim = Own(q.s, "Kim", "1000x800", touch=True)
        g.until(lambda: g.phase == "play" and g.board["left"] > 0, "a field")
        def spot(i):
            b = g.board
            return b["x"] + (i % b["cols"] + 0.5) * b["cell"], b["y"] + (i // b["cols"] + 0.5) * b["cell"]
        def near(i):
            n, x, y = g.board["cols"], i % g.board["cols"], i // g.board["cols"]
            return [b * n + a for b in range(y - 1, y + 2) for a in range(x - 1, x + 2) if (a, b) != (x, y) and 0 <= a < n and 0 <= b < g.board["rows"]]
        cells = lambda what: [i for i in range(len(g.board["open"])) if what(i)]
        shut = lambda i: not g.board["open"][i] and not g.board["flag"][i] and not g.board["boom"][i]
        def hold(who, i, seconds=0.6):
            g.move(who, *spot(i))
            who.cmd("button", "left", "down")
            time.sleep(seconds)
            who.cmd("button", "left", "up")
        g.press(1, *spot(30))
        g.until(lambda: g.names() == ["1"] and g.board["open"][30], "the first press")
        b = g.board
        assert b["near"][30] == 0 and sum(b["mine"]) == b["many"] and all(b["open"][i] for i in near(30)) and not b["hits"], b
        assert all(b["near"][i] == sum(b["mine"][k] for k in near(i)) for i in cells(lambda i: True))
        # Flags: with the right button, and with a finger that stays. What has one does not open.
        edge = cells(lambda i: b["mine"][i] and any(b["open"][k] for k in near(i)))
        first, second = edge[0], edge[-1]
        g.move(1, *spot(first))
        g.move(kim, *spot(first))
        q.cmd("button", 1, "right")
        q.cmd("button", kim.cursor, "right") # (at the same moment: it does not take the other one's away)
        g.until(lambda: g.board["flag"][first] == "1", "a flag")
        time.sleep(0.5)
        assert g.board["flag"][first] == "1", "two at once took it away"
        hold(kim, second)
        g.until(lambda: g.board["flag"][second] == "K", "Kim's flag")
        g.press(kim, *spot(first))
        time.sleep(0.3)
        assert g.board["flag"][first] == "1" and not g.board["boom"][first] and g.board["left"] == b["left"], "what has a flag has been opened"
        # The switch is each one's own.
        g.press(kim, b["x"] + b["w"] - 31 * b["cell"] / 40, spot(0)[1] + (b["rows"] - 0.5) * b["cell"] + 24 * b["cell"] / 40)
        g.until(lambda: g.board["flagging"] == ["Kim"], "Kim's switch")
        third = next(i for i in cells(lambda i: b["mine"][i]) if shut(i))
        g.press(kim, *spot(third))
        g.until(lambda: g.board["flag"][third] == "K", "a flag with a short press")
        safe = next(i for i in cells(lambda i: not b["mine"][i]) if shut(i))
        g.press(1, *spot(safe))
        g.until(lambda: g.board["open"][safe], "the other one still opens")
        g.press(kim, b["x"] + b["w"] - 93 * b["cell"] / 40, spot(0)[1] + (b["rows"] - 0.5) * b["cell"] + 24 * b["cell"] / 40)
        g.until(lambda: g.board["flagging"] == [], "Kim's switch back")
        # Around a number: only when all of its flags are there.
        mines_of = lambda i: [k for k in near(i) if g.board["mine"][k]]
        number = next(i for i in cells(lambda i: g.board["open"][i] and g.board["near"][i]) if any(shut(k) and not g.board["mine"][k] for k in near(i)) and any(shut(k) for k in mines_of(i)))
        g.press(1, *spot(number))
        time.sleep(0.3)
        rest = [k for k in near(number) if shut(k) and not g.board["mine"][k]]
        assert rest, "it opened without the flags"
        for k in mines_of(number):
            if shut(k):
                g.move(1, *spot(k))
                q.cmd("button", 1, "right")
                g.until(lambda: g.board["flag"][k] == "1", "a flag there")
        g.press(1, *spot(number))
        g.until(lambda: all(g.board["open"][k] for k in rest), "what is around the number")
        assert not g.board["hits"]
        # Kim hits one: out for a while, and the others are not.
        bad = next(i for i in cells(lambda i: g.board["mine"][i]) if shut(i))
        g.press(kim, *spot(bad))
        g.until(lambda: g.board["boom"][bad] == "K" and g.board["hits"] == 1, "a mine")
        at = time.monotonic()
        one, other = [i for i in cells(lambda i: not g.board["mine"][i] and g.board["near"][i]) if shut(i)][:2] # (each opens only itself)
        hold(kim, one)
        g.press(kim, *spot(one))
        g.press(1, *spot(other))
        g.until(lambda: g.board["open"][other], "the other one goes on")
        assert not g.board["flag"][one] and not g.board["open"][one] and g.phase == "play", "Kim was not out"
        time.sleep(max(0, at + 3.2 - time.monotonic()))
        one = next(i for i in cells(lambda i: not g.board["mine"][i]) if shut(i))
        g.press(kim, *spot(one))
        g.until(lambda: g.board["open"][one], "Kim is back at it")
        # Kim goes and comes back, with what they had. And all of it is still there when qoo starts anew.
        had = g.one("Kim")["points"]
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        before = g.board
        q.again()
        g.w = q.window(g.id)
        kim = Own(q.s, "Kim", "1000x800", touch=True)
        g.move(kim, *spot(30))
        g.until(lambda: not g.one("Kim")["away"] and g.one("Kim")["points"] == had, "Kim to be back")
        assert all(g.board[k] == before[k] for k in ("open", "flag", "boom", "mine", "left", "hits")), g.board
        # And the rest of it.
        for _ in range(200):
            todo = [i for i in cells(lambda i: not g.board["mine"][i]) if shut(i)]
            if not todo or g.phase != "play":
                break
            left = g.board["left"]
            g.press((1, kim)[_ % 2], *spot(todo[0]))
            g.until(lambda: g.board["left"] < left, "the next one")
        g.until(lambda: g.phase == "lobby", "the end")
        # A press begins a new one, and the same press does not open any.
        time.sleep(2)
        g.press(1, *spot(30))
        g.until(lambda: g.phase == "play" and g.board["hits"] == 0 and not any(g.board["boom"]), "a new field")
    # Slips, and two who are at the same one, where it is known what lies where: a mine in every third cell of every third row.
    laid = """function lay(g, first) {
  g.mine = g.open.map((_, i) => +(i % g.cols % 3 === 1 && Math.floor(i / g.cols) % 3 === 1));
  g.near = g.mine.map((_, i) => touching(g)[i].reduce((a, k) => a + g.mine[k], 0));
  return;"""
    with Session("game-minefield-2") as q:
        g = Played(q, source.replace("function lay(g, first) {", laid).replace("HOLD = 380", "HOLD = 900"), more)
        kim = Own(q.s, "Kim", "1000x800", touch=True)
        g.until(lambda: g.phase == "play" and g.board["left"] > 0, "a field")
        at = lambda x, y: y * g.board["cols"] + x
        def spot(x, y, dx=0):
            b = g.board
            return b["x"] + (x + 0.5) * b["cell"] + dx, b["y"] + (y + 0.5) * b["cell"]
        def slip(x, y, dx, to, wait=0.0):
            g.move(kim, *spot(x, y, dx))
            kim.cmd("button", "left", "down")
            time.sleep(0.06)
            g.move(kim, *spot(x, y, to))
            time.sleep(0.06 + wait)
            kim.cmd("button", "left", "up")
        half = g.board["cell"] / 2
        g.press(1, *spot(0, 0))
        g.press(kim, *spot(11, 0))
        g.until(lambda: g.board["open"][at(0, 0)] and g.board["open"][at(11, 0)] and sum(g.board["open"]) == 2, "one each")
        # A finger that stays, but slides over the border to a mine: a flag where it came down, and nothing opens.
        slip(3, 1, half - 3, half + 7, 1.1)
        g.until(lambda: g.board["flag"][at(3, 1)] == "K", "a flag where it came down")
        # A short press that slides as far opens where it came down.
        slip(3, 4, half - 3, half + 7)
        g.until(lambda: g.board["open"][at(3, 4)], "what was pressed")
        assert not g.board["hits"] and sum(g.board["open"]) == 3, g.board
        # Further away it is taken back, short or long.
        slip(6, 4, 0, 2 * half)
        slip(6, 7, 0, 2 * half, 1.1)
        g.press(kim, *spot(0, 3))
        g.until(lambda: g.board["open"][at(0, 3)], "the next one")
        assert not g.board["hits"] and sum(g.board["open"]) == 4 and sum(f is not None for f in g.board["flag"]) == 1, g.board
        # One sets two flags, and right after that another one the first of them: it stays.
        g.move(kim, *spot(1, 1))
        g.move(1, *spot(1, 1))
        q.cmd("button", 1, "right")
        g.move(1, *spot(1, 4))
        q.cmd("button", 1, "right")
        time.sleep(0.1)
        q.cmd("button", kim.cursor, "right")
        g.move(kim, *spot(7, 7))
        q.cmd("button", kim.cursor, "right")
        g.until(lambda: g.board["flag"][at(7, 7)] == "K" and g.board["flag"][at(1, 4)] == "1", "the last flag")
        assert g.board["flag"][at(1, 1)] == "1", "the second one took it away"
        # Two who open the same number at once: the second does not open what is around it. Nor does a flag that was set meanwhile go.
        g.move(1, *spot(2, 3))
        g.move(kim, *spot(2, 3))
        q.cmd("button", 1, "left", "down")
        kim.cmd("button", "left", "down")
        time.sleep(0.1)
        q.cmd("button", 1, "left", "up")
        time.sleep(0.1)
        kim.cmd("button", "left", "up")
        g.press(kim, *spot(9, 9))
        g.until(lambda: g.board["open"][at(9, 9)], "the next one")
        assert g.board["open"][at(2, 3)] and sum(g.board["open"]) == 6, [i for i, o in enumerate(g.board["open"]) if o]
        # A press that begins on the number does, and it may take its time.
        slip(2, 3, 0, 1, 1.1)
        g.until(lambda: all(g.board["open"][at(x, y)] for x, y in ((1, 2), (2, 2), (3, 2), (1, 3), (3, 3), (2, 4), (3, 4))), "all around it")
        assert not g.board["hits"] and g.board["flag"][at(1, 4)] == "1", g.board
    # By itself: whoever only opens what can be known never hits one, if it says that it is fair; and most fields are.
    tell = "(g) => ({hits: g.hits, fair: g.fair, left: g.left, many: g.many})"
    for share, most in (("Few", 0.9), ("Some", 0.8), ("Many", 0.3)):
        rounds = by_itself("minefield", tell=tell, settings={"mines": share}, changes=[("open: true,", "bots: 3,")])
        assert all(r["left"] == 0 and r["text"].startswith("All clear") for r in rounds), rounds
        assert sum(r["fair"] for r in rounds) >= most * len(rounds), (share, [r["fair"] for r in rounds])
        assert not any(r["hits"] for r in rounds if r["fair"]), rounds
        assert all(min(r["each"]) > 0 for r in rounds), [r["each"] for r in rounds]


def test_game_wordsearch():
    """Word search: lines at the same time, backwards, a little too short, and with two presses; what is no word and what somebody has;
    a letter lights up after a while; going and coming back, a restart, the end; and no word in it that is not kind."""
    more = """(g) => ({board: {cols: g.cols, rows: g.rows, letters: g.letters.join(""), words: g.words.map((w) => ({...w, by: w.by?.name ?? null})), hint: g.hint, subject: g.subject, said: Object.fromEntries(g.players.filter((p) => p.down && p.from >= 0).map((p) => [p.name, said(g, line(g, p.from, p.at.x, p.at.y))])),
      cell: CELL * g.$.view.k, x: g.$.view.x + PAD * g.$.view.k, y: g.$.view.y + 46 + PAD * g.$.view.k}})"""
    source = library_source("wordsearch")
    with Session("game-wordsearch") as q:
        g = Played(q, source, more)
        kim = Own(q.s, "Kim", "1000x800", touch=True)
        g.until(lambda: g.phase == "play" and g.board["words"], "the letters")
        def spot(i, more=0):
            b = g.board
            return b["x"] + (i % b["cols"] + 0.5) * b["cell"], b["y"] + (i // b["cols"] + 0.5) * b["cell"]
        def button(who, which):
            q.cmd("button", getattr(who, "cursor", who), "left", which)
        def line(who, a, b, hold=False):
            g.move(who, *spot(a))
            button(who, "down")
            g.move(who, *spot(b))
            if not hold:
                button(who, "up")
        word = lambda text: next(w for w in g.board["words"] if w["text"] == text)
        left = lambda: [w for w in g.board["words"] if not w["by"]]
        # The words of the list are large (a phone shows all of it at little more than half the size), and end above what is said at the bottom.
        def listed():
            image, rows, n = qoo_tests.shot_image(q.cmd("shot", "window", g.w["id"])), [], 0
            for y in range(round(g.board["y"] + g.board["rows"] * g.board["cell"]), g.w["height"]):
                ink = any(image.getpixel((x, y))[:3] == (0x4a, 0x46, 0x58) for x in range(20, g.w["width"] - 20))
                if ink and not n:
                    rows.append([y, y])
                n = ink
                if ink:
                    rows[-1][1] = y
            return [(a, b) for a, b in rows if b - a > 5]
        rows = wait_for(listed, "the list")
        assert len(rows) in (2, 3) and all(b - a >= 13 for a, b in rows), rows
        assert rows[-1][1] < g.w["height"] - 14 - 33, rows
        a, b, c, d = left()[:4]
        # Two at the same time, one of them from the last letter to the first.
        line(1, a["from"], a["to"], hold=True)
        line(kim, b["to"], b["from"], hold=True)
        g.until(lambda: g.board["said"] == {"1": a["text"], "Kim": b["text"]}, "both of them the right way round")
        button(1, "up")
        button(kim, "up")
        g.until(lambda: word(a["text"])["by"] == "1" and word(b["text"])["by"] == "Kim", "a word each")
        assert g.one("1")["points"] == g.one("Kim")["points"] == 1, g.players
        # Its marker stays there: beside the second letter, it is no longer the colour of paper.
        n = len(a["text"]) - 1
        x, y = spot(a["from"] + (a["to"] - a["from"]) // n)
        q.cmd("move", 1, 20, 20)
        q.cmd("move", kim.cursor, 20, 20)
        time.sleep(0.8)
        near = qoo_tests.shot_image(q.cmd("shot", "window", g.w["id"])).getpixel((round(x + 10), round(y + 3)))[:3]
        assert max(near) - min(near) > 50, near
        # One that somebody has, and one that is none.
        line(1, b["from"], b["to"])
        line(1, *((0, 2) if not any({w["from"], w["to"]} <= {0, 1, 2, 3} for w in left()) else (g.board["cols"] * (g.board["rows"] - 1), g.board["cols"] * (g.board["rows"] - 1) + 2)))
        time.sleep(0.4)
        assert word(b["text"])["by"] == "Kim" and g.one("1")["points"] == 1 and len(left()) == len(g.board["words"]) - 2, g.board["words"]
        # One letter too few, as a finger does, is good enough.
        n = len(c["text"]) - 1
        line(kim, c["from"], c["from"] + (c["to"] - c["from"]) // n * (n - 1))
        g.until(lambda: word(c["text"])["by"] == "Kim" and word(c["text"])["to"] == c["to"], "a line that is a little too short")
        # And so are two presses, on the first and the last letter.
        g.press(1, *spot(d["from"]))
        time.sleep(0.2)
        g.press(1, *spot(d["to"]))
        g.until(lambda: word(d["text"])["by"] == "1", "two presses")
        # Kim goes and comes back, and all of it is still there when qoo starts anew.
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"], "Kim to be away")
        before = g.board
        q.again()
        g.w = q.window(g.id)
        kim = Own(q.s, "Kim", "1000x800", touch=True)
        g.move(kim, *spot(0))
        g.until(lambda: (k := g.one("Kim")) and not k["away"] and k["points"] == 2, "Kim to be back")
        assert g.board["letters"] == before["letters"] and g.board["words"] == before["words"], g.board
        for w in left():
            line(kim, w["from"], w["to"])
            g.until(lambda: word(w["text"])["by"] == "Kim", w["text"])
        g.until(lambda: g.phase == "lobby", "the end")
        # A press begins another one, about something else.
        time.sleep(2)
        g.press(1, *spot(0))
        g.until(lambda: g.phase == "play" and len(left()) == len(g.board["words"]) and g.board["subject"] != before["subject"], "other words")
    with Session("game-wordsearch-2") as q: # (a letter lights up when nobody finds anything)
        g = Played(q, source.replace("HELP = 50000", "HELP = 1500"), more)
        g.press(1, 200, 300)
        g.until(lambda: g.names() == ["1"], "somebody")
        time.sleep(1.8)
        g.press(1, 240, 300) # (that it says so)
        g.until(lambda: g.board["hint"] >= 0, "a letter to light up")
        assert g.board["hint"] in [w["from"] for w in g.board["words"]], g.board
    # What is in the letters: every word where it should be, and none that is not kind, in any direction.
    bad = [codecs.decode(w, "rot13").upper() for w in re.search(r'const NOT = "([^"]*)"', source).group(1).split()]
    lists = re.findall(r'^  "([^"]+)": "([A-Z ]+)",$', source, re.M)
    assert len(bad) > 40 and len(lists) > 8
    for subject, words in lists:
        words = words.split()
        assert len(words) == len(set(words)) > 25 and all(4 <= len(w) <= 8 for w in words), subject
        assert not [w for w in words for n in bad if n in w or n in w[::-1]], subject
    for ways in ("Across and down", "Aslant, too", "Backwards, too"):
        for r in by_itself("wordsearch", tell="(g) => ({letters: g.letters.join(''), cols: g.cols, rows: g.rows, words: g.words})", settings={"ways": ways}, changes=[("open: true,", "bots: 3,")]):
            cols, rows, letters = r["cols"], r["rows"], r["letters"]
            assert len(letters) == cols * rows and re.fullmatch("[A-Z]+", letters) and len(r["words"]) >= 7, r
            for w in r["words"]:
                n = len(w["text"]) - 1
                x, y, dx, dy = w["from"] % cols, w["from"] // cols, w["to"] % cols - w["from"] % cols, w["to"] // cols - w["from"] // cols
                there = "".join(letters[(y + dy // n * k) * cols + x + dx // n * k] for k in range(n + 1))
                assert there == w["text"] or there[::-1] == w["text"], (there, w)
                assert ways != "Across and down" or not (dx and dy), w
            lines = ["".join(letters[y * cols + x] for y in range(rows) for x in range(cols) if of(x, y) == k)
                     for of in (lambda x, y: x, lambda x, y: y, lambda x, y: x - y, lambda x, y: x + y) for k in range(-rows, cols + rows)]
            assert not [n for n in bad for line in lines if n in line or n in line[::-1]], r
            assert sum(r["each"]) == len(r["words"]) and r["text"].startswith("All"), r


def test_game_jigsaw_finished():
    """The last piece is not lost if qoo starts anew while everybody looks at the picture: it is still done, and then it ends."""
    source = library_source("jigsaw").replace('value: "As it fits"', 'value: "24"')
    for a, b in (("if (g.fixed.length < c.n) return;", "if (!g.fixed.length) return;"), ("g.later(5000", "g.later(4000")):
        source = source.replace(a, b)
    with Session("game-jigsaw-finished") as q:
        g = Heard(q, source, """(g) => ({board: {done: g.done, fixed: g.fixed, text: g.$.outcome?.text ?? null, k: g.$.view.k, x: g.$.view.x, y: g.$.view.y + 46, fx: g.fx, fy: g.fy,
          one: g.loose.filter((b) => under(g, b.x + W / g.cols * (b.pieces[0] % g.cols + 0.5), b.y + H / g.rows * (Math.floor(b.pieces[0] / g.cols) + 0.5)) === b)[0]}})""")
        g.until(lambda: g.phase == "play" and g.board["one"], "the pieces")
        b = g.board
        i, x, y = b["one"]["pieces"][0], b["one"]["x"], b["one"]["y"]
        at = lambda x, y: (b["x"] + (x + 80 * (i % 6 + 0.5)) * b["k"], b["y"] + (y + 90 * (i // 6 + 0.5)) * b["k"])
        g.move(1, *at(x, y))
        q.cmd("button", 1, "left", "down")
        time.sleep(0.2)
        g.move(1, *at(b["fx"], b["fy"]))
        time.sleep(0.1)
        q.cmd("button", 1, "left", "up")
        g.until(lambda: g.board["done"], "the last piece")
        time.sleep(0.6)
        assert g.phase == "play", "it has ended already"
        q.again()
        g.w = q.window(g.id)
        g.until(lambda: g.board["done"] and g.board["fixed"] == [i] and g.phase == "play", "it to be done still")
        g.until(lambda: g.phase == "lobby" and g.board["text"].startswith("1 pieces"), "the end")


def test_game_no_move_after_the_end():
    """The computer is not asked for a move once the end is being shown, though it was its turn and it was about to be asked again."""
    source = """
export const widget = {name: "Ends", size: [480, 420]};
export default function Ends() {
  const game = useGame({players: [2, 2], bots: 1, turns: true, start(g) { g.asked = []; }, bot(g) { g.asked.push(!!g.over); }});
  return <Game of={game} how="Play" />;
}
"""
    r = kit_alone(source, """
      sit(g, 1);
      g.later(0, () => { if (!g.turn.bot) g.next(); });
      for (let k = 0; k < 400 && !g.asked.length; k++) ALONE.on(50);
      const asked = g.asked.length; // (it thinks, and is to be asked again meanwhile; then it has made the last move)
      g.over = true;
      g.later(1400, () => g.end(g.players[0]));
      for (let k = 0; k < 24; k++) ALONE.on(50);
      const before = [...g.asked], phase = g.phase;
      for (let k = 0; k < 12; k++) ALONE.on(50);
      return { asked, before, phase, after: g.phase };""")
    assert r["asked"] == 1 and r["before"] == [False] and (r["phase"], r["after"]) == ("play", "lobby"), r


def test_game_jigsaw():
    """A jigsaw: a piece clicks into the frame and to another one and then moves with it, several are held at once but none by two, what is
    right stays, what is wrong does not click, going, a restart, the last piece; and the pieces of every cut fill the picture."""
    more = """(g) => ({board: {fx: g.fx, fy: g.fy, cols: g.cols, rows: g.rows, picture: g.picture, fixed: g.fixed, k: g.$.view.k, x: g.$.view.x, y: g.$.view.y + 46, w: g.w, h: g.h,
      held: Object.fromEntries(g.players.filter((p) => p.hold && p.down).map((p) => [p.name, p.hold.id])),
      loose: g.loose.map((b) => ({...b, grab: b.pieces.flatMap((i) => [[0.5, 0.5], [0.3, 0.4], [0.7, 0.4], [0.3, 0.7], [0.7, 0.7]].map(([u, v]) => [b.x + (i % g.cols + u) * W / g.cols, b.y + (Math.floor(i / g.cols) + v) * H / g.rows])).find(([x, y]) => x > 4 && y > 4 && x < g.w - 4 && y < g.h - 4 && under(g, x, y) === b)}))}})"""
    source = library_source("jigsaw").replace('value: "As it fits"', 'value: "24"').replace("g.later(5000", "g.later(700")
    around = "{ const k = spots.length; best = k < 10 ? [0, k % 2 ? 712 : 60, 45 + (k >> 1) * 114] : [0, 160 + ((k - 10) % 7) * 75, k < 17 ? 45 : 503]; } spots.push("
    assert source.count("spots.push(") == 1
    source = source.replace("spots.push(", around) # (all of them around the frame, and it is not left to chance what lies where)
    with Session("game-jigsaw") as q:
        g = Played(q, source, more)
        kim = Own(q.s, "Kim", "1100x900", touch=True)
        g.until(lambda: g.phase == "play" and len(g.board["loose"]) == 24, "the pieces")
        def move(who, x, y):
            b = g.board
            g.move(who, b["x"] + x * b["k"], b["y"] + y * b["k"])
        button = lambda who, which: q.cmd("button", getattr(who, "cursor", who), "left", which)
        of = lambda i: next((b for b in g.board["loose"] if i in b["pieces"]), None)
        name = lambda who: "Kim" if who is kim else "1"
        def take(who, i):
            b = of(i)
            move(who, *b["grab"])
            button(who, "down")
            g.until(lambda: g.board["held"].get(name(who)) == b["id"], f"{i} to be held")
            return b
        def bring(who, i, x, y): # so that the corner of the whole picture would be there
            b = take(who, i)
            move(who, b["grab"][0] + x - b["x"], b["grab"][1] + y - b["y"])
            time.sleep(0.05)
            button(who, "up")
            g.until(lambda: name(who) not in g.board["held"], "it to be put down")
        fx, fy, cols, w, h = g.board["fx"], g.board["fy"], g.board["cols"], 480 / g.board["cols"], 360 / g.board["rows"]
        free = lambda: [i for b in g.board["loose"] if b.get("grab") for i in b["pieces"]] # (that nothing lies over)
        beside = lambda i, k: (abs(i - k) == 1 and i // cols == k // cols) or abs(i - k) == cols
        # Into the frame, not quite where it belongs: it clicks, and nobody takes it out again.
        a = free()[0]
        bring(1, a, fx + 6, fy - 5)
        g.until(lambda: g.board["fixed"] == [a] and g.one("1")["points"] == 1, "the first piece")
        move(1, fx + (a % cols + 0.5) * w, fy + (a // cols + 0.5) * h)
        over = [b for b in g.board["loose"] if abs(b["x"] - fx) < 60 and abs(b["y"] - fy) < 60]
        button(1, "down")
        time.sleep(0.3)
        assert over or not g.board["held"], g.board["held"]
        button(1, "up")
        # Two at the same time, and nobody takes what another one holds.
        b, c = [i for i in free() if not beside(i, a)][:2]
        at = take(1, b)
        take(kim, c)
        assert g.board["held"] == {"1": b, "Kim": c}, g.board["held"]
        button(kim, "up")
        g.until(lambda: list(g.board["held"]) == ["1"], "Kim's to be put down")
        move(kim, *at["grab"])
        button(kim, "down")
        time.sleep(0.2)
        button(1, "up")
        time.sleep(0.1)
        move(kim, at["grab"][0] + (90 if at["grab"][0] < 390 else -90), at["grab"][1])
        time.sleep(0.1)
        button(kim, "up")
        take(kim, c) # (what is told from now on is newer than that)
        assert g.board["held"] == {"Kim": c} and (of(b)["x"], of(b)["y"]) == (at["x"], at["y"]), ("two had the same one", of(b), at)
        button(kim, "up")
        g.until(lambda: not g.board["held"] and g.one("Kim")["points"] == 0, "both of them free")
        # Where it does not belong it stays, and does not click.
        n, points = len(g.board["fixed"]), g.one("1")["points"]
        bring(1, b, fx + w, fy)
        g.until(lambda: abs(of(b)["x"] - fx - w) < 2, "it to lie there")
        assert len(g.board["fixed"]) == n and g.one("1")["points"] == points and of(b)["pieces"] == [b], g.board
        # And one that does not touch it stays by itself, though it lies as far from it as it should.
        o = next(i for i in free() if i not in (a, b) and not beside(i, b))
        bring(1, o, fx + w + 3, fy + 2)
        g.until(lambda: abs(of(o)["x"] - fx - w - 3) < 2, "the other one to lie there")
        assert of(o)["pieces"] == [o] and of(b)["pieces"] == [b] and g.one("1")["points"] == points, g.board
        # Two that belong together, but not where they belong: from then on they move as one.
        d = next(i for i in free() if of(i)["pieces"] == [i] and i not in (b, o) and any(beside(i, k) and i < k and k not in (b, o) for k in free()))
        e = next(k for k in free() if beside(d, k) and d < k and k not in (b, o))
        bring(kim, d, fx + (0.5 - d % cols) * w, fy + (0.5 - d // cols) * h)
        was = of(d)
        bring(kim, e, was["x"] + 5, was["y"] + 5)
        g.until(lambda: of(d)["pieces"] == sorted([d, e]) and g.one("Kim")["points"] == 1, "the two to click")
        assert (of(d)["x"], of(d)["y"]) == (was["x"], was["y"]), (of(d), was)
        bring(1, e, was["x"] + 150, was["y"] + 100)
        g.until(lambda: of(d)["pieces"] == sorted([d, e]) and abs(of(d)["x"] - was["x"] - 150) < 2 and abs(of(d)["y"] - was["y"] - 100) < 2, "both of them to move")
        # Somebody goes with one in the hand: it is put down. And all of it is still there when qoo starts anew.
        f = next(i for i in free() if len(of(i)["pieces"]) == 1)
        take(kim, f)
        q.cmd("audience", kim.id, "end")
        g.until(lambda: g.one("Kim")["away"] and not g.board["held"], "it to be put down")
        before = g.board
        time.sleep(0.5)
        q.again()
        g.w = q.window(g.id)
        kim = Own(q.s, "Kim", "1100x900", touch=True)
        move(kim, 10, 10)
        g.until(lambda: (k := g.one("Kim")) and not k["away"] and k["points"] == 1, "Kim to be back")
        assert all(g.board[k] == before[k] for k in ("picture", "fixed", "loose")), (g.board, before)
        # All the others.
        for turn in range(30):
            if not free() or g.phase != "play":
                break
            n, i = len(g.board["fixed"]), free()[0]
            bring((1, kim)[turn % 2], i, fx, fy)
            g.until(lambda: len(g.board["fixed"]) > n or g.phase != "play", "the next one")
        g.until(lambda: g.phase == "lobby" and len(g.board["fixed"]) == 24, "the end")
        time.sleep(2)
        g.press(1)
        g.until(lambda: g.phase == "play" and len(g.board["loose"]) == 24 and g.board["picture"] != before["picture"], "another picture")
    # By itself, all sizes: it is done in the end, and the pieces leave no gap and do not lie on each other.
    tell = """(g) => { const c = cutIs(g), all = Array.from({length: c.n}, (_, i) => i), s = c.shape(all), two = c.shape([0, 1, c.cols]);
      const area = (i) => Math.abs(c.polygon(i).reduce((sum, [x, y], k, p) => { const [u, v] = p[(k + 1) % p.length]; return sum + (x * v - u * y) / 2; }, 0));
      return {n: c.n, fixed: g.fixed.length, area: all.reduce((sum, i) => sum + area(i), 0), loops: s.loops.length, around: s.loops[0].length, inner: s.inner.length, box: s.box, few: [two.loops.length, two.loops[0].length, two.inner.length], picture: g.picture}; }"""
    for n, (cols, rows) in ((24, (6, 4)), (48, (8, 6)), (96, (12, 8))):
        for r in by_itself("jigsaw", rounds=20 if n == 48 else 6, tell=tell, settings={"pieces": str(n)}, changes=[("open: true,", "bots: 3,")]):
            assert r["n"] == r["fixed"] == n and r["text"].startswith(f"{n} pieces") and min(r["each"]) > 0, r
            assert abs(r["area"] - 480 * 360) < 60 and r["loops"] == 1 and r["around"] == 2 * (cols + rows) and r["inner"] == cols * (rows - 1) + rows * (cols - 1) and r["box"] == [0, 0, 480, 360], r
            assert r["few"] == [1, 8, 2], r


def test_when_it_was():
    """What is in the lists of what was done says the day, and the time as the clock in the bar has it."""
    import datetime
    today = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    at = lambda days, h, m: today - datetime.timedelta(days=days) + datetime.timedelta(hours=h, minutes=m)
    times = [at(0, 0, 0), at(1, 14, 38), at(2, 9, 5), at(6, 12, 15), at(400, 15, 15)]
    said = lambda twelve: said_in_gallery("// The day, and the time as", "\nconst since", "times.map((t) => [day(t), when(t, twelve)])", times=[int(t.timestamp()) for t in times], twelve=twelve)
    long, short = (lambda t: f"{t:%A} {t.day} {t:%B}"), (lambda t: f"{t:%a} {t.day} {t:%b}")
    assert said(False) == [["Today", "Today 00:00"], ["Yesterday", "Yesterday 14:38"], [long(times[2]), short(times[2]) + ", 09:05"], [long(times[3]), short(times[3]) + ", 12:15"],
                           [f"{long(times[4])} {times[4].year}", f"{short(times[4])} {times[4].year}, 15:15"]], said(False)
    assert [w for _, w in said(True)][:4] == ["Today 12:00 AM", "Yesterday 2:38 PM", short(times[2]) + ", 9:05 AM", short(times[3]) + ", 12:15 PM"], said(True)


def test_cut_in_the_middle():
    """A name that is too long is cut there, so two that differ at their end are told apart; and nothing in it looks like a space that is none."""
    rows = [*[(f'cut="{how}" lines={{1}}', "m" * 40 + end, 180) for how in ("middle", "end") for end in "AB"], *[('cut="middle"', "n" * 60, 180 + i) for i in range(9)]]
    source = 'export const widget = {name: "Cut", size: [300, 440]};\nexport default function Cut() { return <Col align="start" p={16}>' + "".join(f'<Box h={{30}} w={{{w}}} bg="#101010"><Text color="white" {how}>{text}</Text></Box>' for how, text, w in rows) + "</Col>; }"
    with Session("cut") as q:
        path = f"{OUT}/cut.png"
        r = q.call(op="check", source=source, shot=path)
        assert r["ok"] and not r["report"]["warnings"], r
        r = q.call(op="check", source=source.replace('"middle"', '"centre"'))
        assert any("middle or end" in w for w in r["report"]["warnings"]), r
    from PIL import Image
    image = Image.open(path).convert("L").point(lambda v: 255 if v > 110 else 0)
    k = image.width / 300
    row = lambda i: image.crop((round(16 * k), round((17 + 30 * i) * k), round(196 * k), round((45 + 30 * i) * k)))
    assert row(0).tobytes() != row(1).tobytes() and row(2).tobytes() == row(3).tobytes(), path
    for i in range(4, 13):
        inked = [x for x in range(row(i).width) if row(i).crop((x, 0, x + 1, row(i).height)).getextrema()[1]]
        wide = max(b - a for a, b in zip(inked, inked[1:]))
        assert len(inked) > 60 and wide <= 5 * k, (i, wide, path)


def test_draw_short():
    """A stroke of one movement, as a finger makes it that goes only a little way, is a line from where it began. A tap is a dot."""
    from PIL import Image
    with Session("draw-short") as q:
        id = q.call(op="add", id="draw", by=1, place={"output": "HEADLESS-1", "desktop": 1, "x": 40, "y": 60})["id"]
        w = wait_for(lambda: q.window(id), "the drawing")
        q.cmd("move", 1, *q.at(w, 90, 90))
        q.cmd("button", 1, "left", "down")
        q.cmd("move", 1, *q.at(w, 118, 90))
        q.cmd("button", 1, "left", "up")
        q.cmd("click", 1, *q.at(w, 90, 130))
        q.cmd("move", 1, *q.at(w, 200, 200))
        made = wait_for(lambda: (all := q.data(id).get("strokes")) and len(all) == 2 and all, lambda: q.data(id))
        assert [len(s["p"]) for s in made] == [4, 2], made
        time.sleep(0.3)
        q.shot("draw-short")
        picture = Image.open(f"{OUT}/draw-short.png").convert("L")
        def wide(y): # (how much of that row is drawn on)
            row = picture.crop((*q.at(w, 80, y), q.at(w, 130, y)[0], q.at(w, 80, y)[1] + 1))
            return sum(v > 90 for v in row.tobytes())
        assert 27 <= wide(90) <= 36 and 1 <= wide(130) <= 8, (wide(90), wide(130))


def test_text_that_grows():
    """A size that is new in each picture is one of a few, so that the fonts that are kept do not become many. The usual ones are as they were asked for."""
    source = """
export const widget = {name: "Grows", size: [300, 200]};
export default function Grows() { return <Canvas w={300} h={200} draw={draw} />; }
function draw(c) {
  const wide = (size) => { c.font = `600 ${size}px sans`; return c.measureText("As wide as this is").width; };
  const sizes = (from, to) => { const all = new Set(); for (let i = 0; i < 400; i++) all.add(wide(from + (to - from) * i / 400)); return all.size; };
  console.log("sizes " + JSON.stringify({grows: sizes(8, 32), some: sizes(11, 12), one: [9, 11.5, 14, 22, 30].map((n) => wide(n) === wide(n * 1.004)), small: sizes(1, 2)}));
}
"""
    with Session("text-that-grows") as q:
        q.source(source)
        said = wait_for(lambda: re.search(r"widget: sizes (.*)", open(q.log).read()), "what it says")
        said = json.loads(said[1])
    assert said == {"grows": 65, "some": 5, "one": [True] * 5, "small": 33}, said


def test_long_names():
    """Two names that differ at their end only are told apart on a phone: on the desktops, on the page of one, among those to add, in the history and when they have gone."""
    seen = {}
    for letter in "AB":
        with Session("long_names" + letter, env={"QOO_HEADLESS_SIZE": "390x844"}) as q:
            id = q.call(op="add", id="note", by=1)["id"]
            q.window(id)
            q.run("name", id, "Besprechungsunterlagen f\u00fcr die Sitzung " + letter)
            w = gallery_of(q)
            press = lambda x, y: q.cmd("click", 1, w["x"] + x, w["y"] + y)

            def see(what, *box):
                time.sleep(0.9)
                image = qoo_tests.shot_image(q.cmd("shot", "window", w["id"]))
                image.save(f"{OUT}/long-{letter}-{what}.png")
                seen.setdefault(what, []).append(image.crop(box).convert("L").point(lambda v: 255 if v > 150 else 0))
            press(112, 58) # On the desktops
            see("on", 50, 318, 325, 338)
            press(347, 335) # …
            see("page", 20, 515, 370, 570)
            q.call(op="do", id=id, what="save", by=1)
            press(40, 58) # Add
            # (There is no "Yours" before the page knows of the first that was saved: until then "Everyday" is in that place, and longer.)
            gallery_shows(q, w, "Yours", lambda image: image.crop((57, 283, 90, 298)).getextrema()[0][1] > 110 > image.crop((92, 283, 105, 298)).getextrema()[0][1])
            press(70, 290) # Yours
            see("add", 50, 529, 330, 549)
            press(266, 58) # History
            see("history", 50, 220, 370, 240)
            q.call(op="do", id=id, what="remove", by=1)
            press(112, 58)
            see("gone", 48, 214, 262, 232)
    for what, (a, b) in seen.items():
        assert a.getextrema()[1], what
        assert a.tobytes() != b.tobytes(), what


def test_from_the_top():
    """A list is where it was scrolled to, until what it is of is something else."""
    rows = """export const widget = {name: "Rows", size: [220, 120]};
export default function Rows() {
  const [heard, set] = useStore("heard", []);
  return <Scroll flex={1} from={heard.length > 2 ? "others" : "these"}>{Array.from({length: 14}, (_, i) => <Box key={i} minH={40} bg="fill" onClick={() => set((h) => [...h, i])}><Text>{"Row " + i}</Text></Box>)}</Scroll>;
}
"""
    with Session("from_the_top") as q:
        id = q.source(rows)
        w = q.kept(id)
        heard = lambda: q.data(id).get("heard", [])
        def press(n):
            q.cmd("click", 1, *q.at(w, 100, 90))
            wait_for(lambda: len(heard()) == n, heard)
            time.sleep(0.3)
        press(1)
        q.cmd("scroll", 1, 20)
        time.sleep(0.5)
        press(2)
        press(3)
        press(4)
        first, down, same, top = heard()
        assert down > first + 2 and same == down and top == first, heard()


def test_lists_begin_at_their_top():
    """Another search or another category begins at the top of the list, wherever somebody was in the one before."""
    with Session("lists_top") as q:
        for n in range(8):
            q.window(q.call(op="add", id="score", by=1, place={"output": "HEADLESS-1", "desktop": 2, "x": 40 + 60 * n, "y": 60})["id"])
        first = next(w["name"] for w in q.run("library")["widgets"] if w.get("kind") == "Numbers")
        w = gallery_of(q)
        def scrolled(to):
            q.cmd("move", 1, w["x"] + 430, w["y"] + 500)
            time.sleep(0.3)
            q.cmd("scroll", 1, to)
            time.sleep(0.5)
        part = lambda *box: qoo_tests.shot_image(q.cmd("shot", "window", w["id"])).crop(box).tobytes()
        q.cmd("click", 1, w["x"] + ON[0], w["y"] + ON[1])
        time.sleep(1)
        place = lambda: part(27, 146, 120, 166) # what the desktop is called, over those on it
        top = place()
        scrolled(9000)
        assert place() != top
        q.cmd("type", 1, text="score")
        wait_for(lambda: place() == top, "the top of what was found")
        q.cmd("click", 1, w["x"] + 70, w["y"] + 58) # Add one
        library_shown(q, w)
        scrolled(9000)
        q.cmd("click", 1, w["x"] + 800, w["y"] + 264) # Numbers
        time.sleep(0.5)
        q.cmd("click", 1, w["x"] + 158, w["y"] + 370)
        came = lambda: [w["name"] for w in q.run("list")["widgets"]]
        wait_for(lambda: first in came(), lambda: (first, came()))
    with Session("lists_top_low", env={"QOO_HEADLESS_SIZE": "844x390"}) as q:
        q.call(op="open", by=1)
        w = wait_for(lambda: (w := q.window_of("qoo.widgets")) and w["height"] <= 360 and w, lambda: q.window_of("qoo.widgets"))
        gallery_shows(q, w, "the first row of them", lambda image: image.getpixel((32, 215))[2] > 75)
        def typed(text):
            q.cmd("type", 1, text=text)
            time.sleep(0.5)
            return qoo_tests.shot_image(q.cmd("shot", "window", w["id"])).crop((710, 85, 800, 125)).tobytes() # Make it
        top = typed("c")
        q.cmd("move", 1, w["x"] + 400, w["y"] + 250)
        q.cmd("scroll", 1, 30)
        time.sleep(0.5)
        assert typed("l") == top


def gallery_part(script):
    """A widget that shows something of the gallery by itself, with what it is told (`hub`: what it asks for)."""
    with open(os.path.join(FROM, "js", "gallery.jsx")) as f:
        page = re.sub(r"^export const widget = .*$", "", f.read(), flags=re.M).replace("export default function Gallery", "function Gallery")
    return page + "\nconst Field = Input;" + script


def test_bar_stays():
    """What is over the history stays in its place when the history arrives: a press that is on its way then is for what was there."""
    with Session("bar_stays") as q:
        id = q.source(gallery_part("""
const hub = () => {};
const THERE = { history: [{ n: 1, at: 1767000000, what: "added", who: "Robin", name: "Lantern", id: "x" }], sums: {} };
export const widget = { name: "Early", size: [860, 400] };
export default function Early() {
  const [now, setNow] = useState({});
  return <Col flex={1}><Box h={40} bg="accent" onClick={() => setNow(THERE)} /><Past now={now} width={812} /></Col>;
}
"""))
        w = q.kept(id)
        def switch():
            q.cmd("move", 1, *q.at(w, 300, 20))
            time.sleep(0.5)
            image = qoo_tests.shot_image(q.cmd("shot", "window", w["id"]))
            image.save(f"{OUT}/bar-stays.png")
            return image.crop((500, 44, 780, 82)), image.crop((790, 44, 856, 82)).getextrema()[0][1]
        q.cmd("click", 1, *q.at(w, 820, 60)) # (Clear…, which there is nothing for yet)
        before, grey = switch()
        q.cmd("click", 1, *q.at(w, 300, 20)) # (now it arrives)
        after, lit = switch()
        assert before.getextrema()[0][1] > 150 and before.tobytes() == after.tobytes(), "it moved"
        assert grey + 40 < lit, (grey, lit)


def test_enter_waits():
    """Enter before the page knows what there is: it waits for that, and does not ask for what is there already."""
    with Session("enter_waits") as q:
        id = q.source(gallery_part("""
let heard = () => {};
const hub = (m) => heard(m.op + " " + (m.id ?? m.text));
const THERE = { widgets: [{ id: "weather", name: "Weather", icon: "cloud", kind: "Everyday", size: [300, 200] }], maker: true };
export const widget = { name: "Early", size: [860, 600] };
export default function Early() {
  const [now, setNow] = useState({ widgets: [], waiting: true }), [, setHeard] = useStore("heard", []), [at, set] = useState({});
  heard = (what) => setHeard((was) => [...was, what]);
  return <Col flex={1}><Box h={40} bg="accent" onClick={() => setNow(THERE)} /><Add now={now} width={812} at={{ ...at, set }} /></Col>;
}
"""))
        w = q.kept(id)
        def typed(text):
            q.cmd("click", 1, *q.at(w, 300, 120))
            time.sleep(0.4)
            q.cmd("type", 1, text=text)
            q.cmd("key", 1, "Return")
            time.sleep(0.6)
        typed("weather")
        assert not q.heard(id), q.heard(id)
        q.cmd("click", 1, *q.at(w, 300, 20)) # (now it is known)
        wait_for(lambda: q.heard(id) == ["add weather"], lambda: q.heard(id))
        typed(" in my garden")
        wait_for(lambda: q.heard(id) == ["add weather", "ask weather in my garden"], lambda: q.heard(id))


def test_press_stays():
    """Somebody goes to another page of it while something about the one before is still on its way: they stay there, with what
    they type. And Enter with nothing typed goes nowhere."""
    with Session("press_stays") as q:
        id = q.source(gallery_part("""
let heard = () => {};
const hub = (m) => heard(m.op + " " + (m.view ?? m.window ?? m.text));
const ADD = { view: "add", widgets: [] }, W = (name, window) => ({ id: name, name, window, icon: "cloud", where: "Voyages", size: [300, 200], all: true });
const TOLD = [ADD, { ...ADD, count: 2 }, { ...ADD, view: "on", on: [W("Clock", 7), W("To-do", 8)], gone: [], held: [] }];
export const widget = { name: "Early", size: [860, 600] };
export default function Early() {
  const [n, setN] = useState(0), [, setHeard] = useStore("heard", []);
  heard = (what) => setHeard((was) => [...was, what]);
  return <Col flex={1}><Box h={40} bg="accent" onClick={() => setN(n + 1)} /><Gallery settings={{ now: TOLD[n] }} width={860} height={560} /></Col>;
}
"""))
        w = q.kept(id)
        press = lambda x, y: q.cmd("click", 1, *q.at(w, x, y))
        press(200, 69) # On the desktops
        wait_for(lambda: q.heard(id) == ["view on"], lambda: q.heard(id))
        press(300, 20) # (something late about the one before)
        time.sleep(0.3)
        press(300, 120)
        q.cmd("type", 1, text="to-do")
        press(300, 20) # (now it is there)
        time.sleep(0.3)
        press(300, 120)
        q.cmd("key", 1, "Return")
        wait_for(lambda: q.heard(id) == ["view on", "go 8"], lambda: q.heard(id))
        q.cmd("key", 1, "ctrl+a")
        q.cmd("key", 1, "BackSpace")
        q.cmd("key", 1, "Return")
        time.sleep(0.5)
        assert q.heard(id) == ["view on", "go 8"], q.heard(id)


def test_enter_adds():
    """What is there by that name already is added with Enter, and not made again; "Make it" makes one."""
    with Session("enter_adds") as q:
        put(q.answers + "/1", HEARS)
        put(q.answers + "/2", HEARS)
        came = lambda: [w["from"] or w["name"] for w in q.run("list")["widgets"]]
        def typed(text, n, press=None):
            w = gallery_of(q)
            if press:
                q.cmd("click", 1, w["x"] + press[0], w["y"] + press[1])
                time.sleep(0.3)
                q.cmd("click", 1, w["x"] + 200, w["y"] + 166)
            q.cmd("type", 1, text=text)
            time.sleep(0.5)
            q.cmd("shot", "window", w["id"], f"{OUT}/enter-{n}.png")
            return w
        typed("TODO", 1)
        q.cmd("key", 1, "Return")
        wait_for(lambda: came() == ["todo"], came)
        typed("clock", 2, (800, 264)) # (among the numbers there is none)
        q.cmd("key", 1, "Return")
        wait_for(lambda: sorted(came()) == ["clock", "todo"], came)
        assert not os.path.exists(q.answers + "/asked1"), "a new one was asked for"
        w = typed("clock", 3)
        q.cmd("click", 1, w["x"] + 770, w["y"] + 166) # Make it
        wait_for(lambda: os.path.exists(q.answers + "/asked1"), "a new one")
        wait_for(lambda: len(came()) == 3, came)
        typed("clocks", 4)
        q.cmd("key", 1, "Return")
        wait_for(lambda: os.path.exists(q.answers + "/asked2"), "one that is called something else")
        wait_for(lambda: len(came()) == 4, came)
        # Where none can be made, it can still be added.
        q.stop()
        q.env["QOO_WIDGETS_MAKER"] = f"{q.dir}/missing"
        q.serve()
        typed("score", 5)
        q.cmd("key", 1, "Return")
        wait_for(lambda: "score" in came(), came)


def test_taken_away_found():
    """Somebody looks for one that was taken away: it comes first, before others that are on a desktop called like that, and Enter does not go to one of those."""
    with Session("taken_away_found") as q:
        place = lambda d, y: {"output": "HEADLESS-1", "desktop": d, "x": 20, "y": y} # (beside that window)
        q.cmd("desktop-name", "HEADLESS-1", 2, text="Voyages")
        ids = [q.call(op="add", id=what, by=1, place=place(d, y))["id"] for what, d, y in (("note", 1, 60), ("score", 1, 480), ("clock", 2, 60), ("todo", 2, 480))]
        for id, name in zip(ids, ("Voyage", "Quartier", "Clock", "To-do")):
            q.window(id)
            q.run("name", id, name)
        for id in ids[:2]:
            q.call(op="do", id=id, what="remove", by=1)
        there = lambda: [w["name"] for w in q.run("list")["widgets"]]
        wait_for(lambda: there() == ["Clock", "To-do"], there)
        here = lambda: q.s.cursors()[1]["desktop"]
        q.cmd("desktop", 1, 1)
        w = gallery_of(q)
        press = lambda x, y: q.cmd("click", 1, w["x"] + x, w["y"] + y)
        def look_for(text):
            press(120, 111)
            q.cmd("key", 1, "ctrl+a")
            q.cmd("type", 1, text=text)
            time.sleep(0.6)
            q.cmd("shot", "window", w["id"], f"{OUT}/taken-{text}.png")
        press(*ON)
        gallery_shows(q, w, "those on the desktops", lambda image: image.getpixel((32, 180))[2] > 75)
        look_for("voyage")
        q.cmd("key", 1, "Return")
        time.sleep(0.6)
        assert here() == 1 and q.window_of("qoo.widgets"), "Enter went to another one"
        press(780, 195) # Put it back
        wait_for(lambda: "Voyage" in there(), there)
        # Nothing at all is called that, but one that was taken away: nothing says that there is none.
        look_for("quartier")
        press(780, 195)
        wait_for(lambda: "Quartier" in there(), there)
        # It is there again: that is where Enter goes, and not to those on the desktop.
        q.cmd("send", q.window(ids[0])["id"], "desktop", 3)
        time.sleep(2)
        look_for("voyage")
        q.cmd("key", 1, "Return")
        wait_for(lambda: here() == 3, here)
        q.cmd("desktop", 1, 1)
        w = gallery_of(q)
        press(*ON)
        time.sleep(0.6)
        look_for("voyage")
        press(158, 230) # the first of them
        wait_for(lambda: here() == 3, here)


def test_desktops_told():
    """What the desktops are called is told as far as somebody may know it."""
    with Session("desktops_told") as q:
        for d, name in ((1, "Studio"), (2, "Secrets")):
            q.cmd("desktop-name", "HEADLESS-1", d, text=name)
        q.cmd("output-add", "1200x800", "DOCK")
        alex, robin = qoo_tests.Own(q.s, "Alex"), qoo_tests.Own(q.s, "Robin")
        q.cmd("person", robin.who, "desktop", "HEADLESS-1", 2, "nothing")
        def told(cursor):
            return {(d.get("output") or "home", d.get("desktop")): d["where"] for d in q.cmd("widgets", cursor)["desktops"]}
        for who in (alex, robin):
            who.cmd("desktop", 1)
        all_ = told(1)
        assert all_["HEADLESS-1", 1] == "Studio" and all_["HEADLESS-1", 2] == "Secrets" and "DOCK" in all_["DOCK", 1], all_
        assert told(alex.cursor)["HEADLESS-1", 2] == "Secrets" and told(alex.cursor)["home", None] == "Your own desktop", told(alex.cursor)
        its = told(robin.cursor)
        assert ("HEADLESS-1", 2) not in its and its["HEADLESS-1", 1] == "Studio" and its["home", None] == "Your own desktop", its
        # They go by what is kept of a widget that is on one.
        id = q.call(op="add", id="note", by=1, place={"output": "HEADLESS-1", "desktop": 2, "x": 60, "y": 80})["id"]
        q.window(id)
        kept = dict(line.split("=", 1) for line in wait_for(lambda: q.about(id).get("kept"), "its place").splitlines())
        assert all_[kept["output"], int(kept["desktop"])] == "Secrets", kept


def test_told_apart_when_gone():
    """Two that were taken away can have one name: so each says where it was, who took it and when; to whoever may know."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    people = [somebody(1, "Ana", admin=True), somebody(2, "Kim"), {"id": 3, "cursor": 3, "name": "Pine", "agent": True, "here": True}]
    names = [{"output": "S", "desktop": 1, "where": "Studio"}, {"output": "S", "desktop": 2, "where": "Secrets"}, {"home": "00000000000000ab", "where": "Ana’s own desktop"}]
    may, clock = {1: 3, 2: 1, 3: 1}, {}

    async def run(hub, h):
        from hub import library
        plain = h.qoo.cmd.side_effect
        h.qoo.cmd.side_effect = lambda what, *a, **k: {"ok": True, "widgets": [], "desktops": names[:may[a[0]]]} if what == "widgets" else {"ok": True, "settings": clock} if what == "settings" else plain(what, *a, **k)
        async def take(by, kept):
            new = library.Kept.new({"version": 1, "name": "Budget", "kept": kept})
            w = h.widgets[new.id] = SimpleNamespace(id=new.id, kept=new, about=new.about, end=AsyncMock())
            await h.take(w, by)
            return new.id
        taken = [await take(by, kept) for by, kept in ((1, "output=S\ndesktop=1\n"), (2, "output=S\ndesktop=1\n"), (2, "output=S\ndesktop=2\n"), (3, "output=S\ndesktop=2\nevery=1\n"), (1, "output=S\ndesktop=9\n"), (2, "home=00000000000000ab\n"))]
        async def listed(who):
            g = hub.Gallery(h, who, who, None)
            g.view, g.send = "on", lambda line: None
            await g.put()
            return {w["id"]: (w["name"], w.get("where"), w.get("by")) for w in g.told["gone"]}, g.told
        rows, told = await listed(1)
        assert [rows[id] for id in taken] == [("Budget", "Studio", "you"), ("Budget", "Studio", "Kim"), ("Budget", "Secrets", "Kim"), ("Budget", "On every desktop", "Pine"), ("Budget", None, "you"), ("A widget of somebody’s own", None, None)], rows
        assert all(w["at"] and not {"kept", "took", "taker"} & set(w) for w in told["gone"]) and "twelve" not in told, told
        rows, _ = await listed(2)
        assert [rows.get(id) for id in taken] == [None, ("Budget", "Studio", "you"), ("Budget", None, "you"), None, None, ("Budget", None, "you")], rows
        rows, _ = await listed(3) # (who is known for no longer than they are here)
        assert rows == {taken[3]: ("Budget", "On every desktop", "you")}, rows
        # Who that was goes by what they are called now; and it goes when it is put back.
        people[1]["name"] = "Kim Bell"
        clock["clock"] = "12"
        people.pop(2)
        rows, told = await listed(1)
        assert [rows[id][2] for id in taken[1:4]] == ["Kim Bell", "Kim Bell", "Pine"] and told["twelve"], rows
        back = library.Kept.back(taken[1])
        assert "took" not in back.about and "taker" not in back.about, back.about
        # The same of those that were taken off the list.
        for by, why in ((people[0], None), (people[1], "replaced"), ({"name": "Pine"}, None)):
            kept = library.Kept.new({"version": 0})
            kept.add_version(HEARS)
            library.save_mine(kept, by={"key": "n:Ana", "name": "Ana"})[0].off(hub.key_of(by), why, by["name"])
        g = hub.Gallery(h, 1, 1, None)
        g.send = lambda line: None
        await g.fill()
        assert sorted((w["by"], w["why"]) for w in g.told["off"] if w["why"]) == [("Kim Bell", "replaced")] and sorted(w["by"] for w in g.told["off"]) == ["Kim Bell", "Pine", "you"], g.told["off"]
    hub_alone(run, people)


def test_newest_first():
    """Of those that were saved, the one saved last comes first. And of what was done, those that are not sent are counted."""
    async def run(hub, h):
        from hub import library
        for name, at in (("Apples", 100), ("Zebras", 300), ("Maps", 200), ("Older", None)):
            kept = library.Kept.new({"version": 0})
            kept.add_version(HEARS)
            new, _ = library.save_mine(kept, name)
            new.about["saved"] = at
            new.save()
        g = hub.Gallery(h, 1, 1, None)
        g.send = lambda line: None
        await g.fill()
        assert [w["name"] for w in g.told["widgets"] if w.get("mine")] == ["Zebras", "Maps", "Apples", "Older"], g.told["widgets"]
        for n in range(203):
            h.history.add("shared", name=str(n))
        g.view = "history"
        await g.put()
        assert g.told["older"] == 3 and len(g.told["history"]) == 200 and g.told["history"][0]["name"] == "202", g.told["older"]
    hub_alone(run, [somebody(1, "Ana", admin=True)])


def test_history_searched():
    """What was done is found by its name, by who it was and by what it was; the numbers are with what was asked for; and a list is where it was until it is of something else."""
    with Session("history_searched") as q:
        q.cmd("desktop", 1, 1)
        id = q.call(op="add", id="note", by=1, place={"output": "HEADLESS-1", "desktop": 2, "x": 60, "y": 80})["id"]
        q.window(id)
        q.stop()
        now = int(time.time())
        said = [{"n": n, "at": now - (240 - n) * 1800, "what": "shared", "who": "Robin", "name": f"Lantern {n}", "id": "x"} for n in range(1, 231)]
        said[99].update(what="added", who="Kim", name="Lantern", id=id)
        put(f"{q.dir}/data/history.jsonl", "".join(json.dumps(a) + "\n" for a in said))
        q.serve()
        w = gallery_of(q)
        press = lambda x, y: q.cmd("click", 1, w["x"] + x, w["y"] + y)
        def look(name):
            time.sleep(0.5)
            image = qoo_tests.shot_image(q.cmd("shot", "window", w["id"]))
            image.save(f"{OUT}/searched-{name}.png")
            return image
        tile = lambda image: image.getpixel((33, 180))[0] - image.getpixel((12, 180))[0] > 6
        press(w["width"] - 190, 58) # History
        gallery_shows(q, w, "what was done", lambda image: image.crop((60, 165, 300, 215)).getextrema()[0][1] > 180)
        assert not tile(look("all"))
        press(716, 111) # Asked for
        assert tile(look("asked"))
        press(608, 111) # Everything
        q.cmd("move", 1, w["x"] + 300, w["y"] + 420)
        time.sleep(0.3)
        q.cmd("scroll", 1, 9000)
        older = lambda image: image.crop((205, 440, 222, 660)).getextrema()[1][1] > 90 # (what it says at the end is longer than a day and than any other line)
        assert older(look("end")), "nothing says that there are older ones"
        q.call(op="add", id="clock", by=1, place={"output": "HEADLESS-1", "desktop": 3, "x": 60, "y": 80})
        time.sleep(2.2)
        q.cmd("scroll", 1, 12) # (it is at the top of the list, so the end went down by that much)
        assert older(look("more")), "it went to another place by itself"
        press(300, 111)
        q.cmd("type", 1, text="robin")
        assert not older(look("another")), "it is not at its top"
        q.cmd("key", 1, "ctrl+a")
        q.cmd("type", 1, text="kim added")
        look("found")
        press(300, 185)
        look("open")
        press(780, 222) # Go to it
        wait_for(lambda: q.s.cursors()[1]["desktop"] == 2, lambda: q.s.cursors()[1])


def main():
    """Each in a process of its own, a few at the same time."""
    os.makedirs(OUT, exist_ok=True)
    tests = {n[5:]: f for n, f in globals().items() if n.startswith("test_")}
    part, parts = int(os.environ.get("PART", 1)), int(os.environ.get("PARTS", 1)) # (on several machines, a share each)
    wanted = sys.argv[1:] or list(tests)[part - 1::parts]
    if len(wanted) == 1:
        try:
            tests[wanted[0]]()
        except Exception:
            import traceback
            traceback.print_exc()
            return 1
        return 0
    began, waiting, running, failed = time.monotonic(), list(wanted), {}, []
    while waiting or running:
        while waiting and len(running) < int(os.environ.get("JOBS", 4)):
            name = waiting.pop(0)
            log = open(os.path.join(OUT, f"test-{name}.txt"), "w+")
            running[name] = subprocess.Popen([sys.executable, __file__, name], stdout=log, stderr=log), log, time.monotonic()
        time.sleep(0.05)
        for name, (process, log, at) in list(running.items()):
            if process.poll() is None:
                continue
            del running[name]
            print(f"{'FAIL' if process.returncode else 'ok  '}  {name} ({time.monotonic() - at:.1f} s)", flush=True)
            if process.returncode:
                failed.append(name)
                log.seek(0)
                print(log.read(), flush=True)
    print(f"{len(wanted) - len(failed)} of {len(wanted)} in {time.monotonic() - began:.0f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
