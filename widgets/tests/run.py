#!/usr/bin/env python3
"""Tests of the widgets, in a headless qoo.

    python3 widgets/tests/run.py [NAME…]    (in the image that widgets/Dockerfile makes)

They use the session of qoo's own tests (tests/run.py). What is made on request is made by
fake-maker, which gives the answers a test has put ready.
"""
import json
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
    gallery_shows(q, w, "the first library card", lambda image: image.getpixel((x, 355))[2] > 75)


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
    """A hidden useNow clock sleeps after one pending render, then reads the current time."""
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
        assert len(ticks()) == hidden
        assert sleeps() - start <= 1, "the hidden clock kept waking every second"
        back = int(time.time() * 1000)
        q.cmd("desktop", 1, 1)
        wait_for(lambda: len(ticks()) >= hidden + 2, "the clock to resume and tick again")
        first, second = ticks()[hidden:hidden + 2]
        assert back <= first < second, (back, first, second)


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
        press(337, 285)  # Numbers
        gallery_shows(q, w, "Numbers selected", lambda image: image.getpixel((309, 285))[2] > 75)
        q.shot("gallery-phone-numbers")
        press(230, 405)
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
        click(343 + 14, 502 - 16)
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
        press(504, 264) # Yours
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
            see("add", 50, 495, 330, 515)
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
