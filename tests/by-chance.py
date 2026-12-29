#!/usr/bin/env python3
"""People at one qoo who do anything, in any order. Outside the ordinary suite.

Run python3 -B tests/by-chance.py [--seeds 1-40] [--steps 60] [--jobs 3] in the dev
image, best with QOO_BIN set to a build with sanitizers. A seed always gives the same
steps. A run that fails is cut down to the fewest that still do, and printed so that
--replay takes them.

After each step, what each of them is shown and what they reach is held against what
was said of them. The rules for that are written down here a second time, on purpose
(see World.level), and shorter than in src/access.c.
"""
import argparse
import base64
import io
import json
import multiprocessing
import os
import random
import re
import shutil
import signal
import sys
import tempfile
import time
import traceback

import run

TOKEN = re.compile(r"tok\d+x")
WORDS = {"default": None, "nothing": set(), "box": {"box"}, "see": {"box", "see"},
         "use": {"box", "see", "type", "open"}, "all": {"box", "see", "move", "type", "close", "open"},
         "move": {"box", "see", "move"}, "type": {"box", "see", "type"},
         "close": {"box", "see", "close"}, "open": {"open"}}
ALL = WORDS["all"]
LEVELS = ["nothing", "box", "see", "see+move", "use", "use+move", "all", "default", "open", "see+open"]


class Stray(Exception):
    """It waits for a screen that is gone: what was said there counts, and is not told."""


class Wrong(Exception):
    """What must hold did not. (The first word says which it was.)"""


def words(level):
    """The switches a level such as use+move has on, or None if nothing was said."""
    parts = [WORDS[w] for w in level.split("+")]
    return None if parts == [None] else set().union(*parts)


def of_window(level):
    return level | {"open"} if "type" in level else level - {"open"}


def can(person):
    """What is on for them in general. (Who sees a window has more than its box.)"""
    return set(person["can"]) | ({"box"} if "see" in person["can"] else set())


class Unsure(set):
    """Whatever they do with it is fine."""

    def __contains__(self, one):
        return True

    def __eq__(self, other):
        return True


class App:
    """A program with one window, in a colour that is nowhere else."""

    def __init__(self, world, by, number, agent=None):
        self.s, self.title, self.number = world.s, f"tok{number}x", number
        self.colour = (201 + number % 53, 3 + number * 13 % 47, 101 + number * 29 % 131)
        self.told = run.Told(world.s, by, app_id=f"app{number}", agent=agent)
        self.say("new", self.title)
        self.say("frames", self.title, "%02x%02x%02x" % self.colour, 1)

    def say(self, *what):
        at = len(self.told.said())
        with open(self.told.fifo, "w") as f:
            f.write(" ".join(str(w) for w in what) + "\n")
        run.wait_for(lambda: f"did {what[0]}" in self.told.said()[at:], f"it to do {what}", interval=.003)

    def heard(self):
        return [line for line in self.told.said() if line.split()[0] in ("key", "button")]

    def held(self):
        """Is a button down in it? (Who goes with one down takes the pointer away first:
        that ends it, and is no click.)"""
        down = 0
        for line in self.told.said():
            what = line.split()
            down = 0 if what[0] == "leave" else down + (what[-1] == "down") - (what[-1] == "up") \
                if what[0] == "button" else down
        return down > 0


class World:
    def __init__(self, name):
        self.home = tempfile.mkdtemp(prefix="chance-")  # (it outlasts a session)
        self.name, self.env = name, {"QOO_AGENT_WINDOWS": None, "QOO_LOCK_PASSWORD": "pw", "QOO_IDLE_LOCK": "0",
                                     "HOME": self.home, "QOO_SETTINGS": os.path.join(self.home, "settings"),
                                     # (No other apps: one that shows a picture of the screen would be seen.)
                                     "XDG_DATA_DIRS": os.path.join(self.home, "none")}
        self.s = run.Session(name, env=self.env)
        self.apps, self.made, self.held = {}, 0, {}
        self.own, self.agents, self.most = {}, [], 0
        self.parent, self.strays, self.guest = {}, set(), None  # (a title: its window's)
        # (A screen that nothing is known of takes over what is kept of the only other one.)
        self.s.cmd("desktop-name", "HEADLESS-1", 1, text="First")
        self.s.cmd("move", 1, 700, 400)
        for name, size in (("Alex", "900x600"), ("Kim", "390x700")):
            self.own[name] = run.Own(self.s, name, size)
        self.lend()
        for by in (1, self.own["Alex"].cursor):
            self.open(by)

    # -- what there is ----------------------------------------------------------
    def lend(self):
        self.agents.append(run.lend(self.s, "Helper"))

    def open(self, by, agent=None):
        self.made += 1
        app = App(self, by, self.made, agent)
        found = next((w for w in self.s.windows().values() if w["title"] == app.title), None)
        if found:
            self.apps[found["id"]] = app

    def now(self):
        """Everything there is to know, in one go."""
        ask = lambda *what: self.s.cmd(*what)
        self.windows = {w["id"]: w for w in ask("windows")["windows"]}
        self.people = {p["id"]: p for p in ask("people")["people"]}
        self.cursors = {c["id"]: c for c in ask("cursors")["cursors"]}
        self.screens = {d["output"]: d for d in ask("desktops")["screens"]}
        self.homes = {h["person"]: h for h in ask("homes")["homes"]}
        self.audiences = {a["id"]: a for a in ask("audiences")["audiences"]}
        self.locked = ask("locked")["locked"]
        self.outside = {a["person"] for a in self.audiences.values() if not a["own"]}
        self.titles = {w["title"]: w for w in self.windows.values()}
        self.of_cursor = {p["cursor"]: p for p in self.people.values() if p["cursor"]}
        # (Whoever is at the main screen and visits somebody has another one for that.)
        self.of_cursor.update({a["cursor"]: self.people[a["person"]]
                               for a in self.audiences.values() if a["cursor"]})

    def said(self, access, who):
        """What was said of them there, or of everybody."""
        access = access or {"everyone": "default", "people": {}}
        return words(access["people"].get(str(who), "default")), words(access["everyone"])

    def around(self, p, w):
        """What they may do where that window is."""
        most, usual = words(p["most"]), can(p)
        if p["kept"] is not None and not w.get("home") and not w["every_desktop"] and w["output"] in self.screens:
            made = self.screens[w["output"]]["made_for"]
            if w["desktop"] - sum(map(bool, made[:w["desktop"]])) not in p["kept"].get(w["output"], []):
                return set()
        if w.get("home"):
            if p["id"] in self.outside:
                return set()
            if w["home"] == p["id"]:
                return ALL
            if p["agent"]:
                return set()
            home = self.homes.get(w["home"])
            mine, everyone = self.said(home and home["access"], p["id"])
        elif w["every_desktop"] or w["output"] not in self.screens:
            mine = everyone = None
        else:
            screen, at = self.screens[w["output"]], w["desktop"] - 1
            while at > 0 and screen["made_for"][at]:
                at -= 1
            mine, everyone = self.said(screen["access"][at], p["id"])
        everyone = self.for_all(p, everyone)
        level = mine if mine is not None else everyone if everyone is not None else usual
        return level & most

    def for_all(self, p, everyone):
        """A guest from outside is never let do more by what is said of everybody."""
        if everyone is None or p["id"] not in self.outside or not everyone - can(p):
            return everyone
        return everyone & can(p) if can(p) - everyone else None

    def level(self, p, w):
        """What they may do with that window, by what was said."""
        try:
            return self.exactly(p, w)
        except Stray:
            return Unsure(ALL)

    def exactly(self, p, w):
        most = words(p["most"])
        if p["admin"]:
            return ALL & most
        if w["id"] in self.strays:
            raise Stray
        around = self.around(p, w)
        if w.get("home") and not around:
            return set()
        bound, for_all, at = ALL, None, w
        while at:  # (a dialog, and then the window it belongs to)
            mine, everyone = self.said(at.get("access"), p["id"])
            of = self.titles.get(self.parent.get(at["title"]))
            if mine is None and at.get("opened_by") == p["id"] and "open" in self.around(p, at):
                there = self.exactly(p, of) if of else ALL
                if "type" not in there:
                    return of_window(there & bound)
                mine = ALL
            if mine is not None and (at is w or p["id"] not in self.outside):
                return of_window(mine & bound & most)
            bound = bound & (ALL if mine is None else mine)
            for_all = self.for_all(p, everyone) if for_all is None else for_all
            whole, at = at, of
        if for_all is not None:
            return of_window(for_all & bound & most)
        mine, everyone = self.said(whole.get("shared"), p["id"])
        lets = mine if mine is not None else everyone
        if lets is not None and whole.get("opened_by") != p["id"]:
            could = around | {"move", "close"} if "type" in around else around
            around = could & of_window(lets) & most
        return of_window(around & bound)

    def rights(self):
        """What everybody may do with each window, and which state of their view it is."""
        self.now()
        return ({(p["id"], n): self.level(p, w) for p in self.people.values()
                 for n, w in self.windows.items() if n not in self.strays},
                {n: a["revision"] for n, a in self.audiences.items()})

    # -- what has to hold ---------------------------------------------------------
    def afresh(self, before):
        """Whoever may do less than before has a new view: what is on its way to them is of the old one."""
        (had, was), (has, now) = before, self.rights()
        for n in was.keys() & now.keys():
            p = self.audiences[n]["person"]
            less = [w for (who, w), level in had.items() if who == p and level - has.get((who, w), level)]
            if less and now[n] <= was[n]:
                raise Wrong(f"afresh: {self.people[p]['name']} may do less with {less}, in the same view")

    def tokens(self, p, where, told, admin_too=False):
        """No title in there of a window that they may not see."""
        for title in set(TOKEN.findall(json.dumps(told))):
            w = self.titles.get(title)
            if self.locked or (w and "see" not in self.level(p, w)):
                raise Wrong(f"told {where}: {p['name']} reads {title}" + (" (locked)" if self.locked else ""))

    def check(self, pictures=False):
        """(An app that was closed by hand goes in its own time, maybe between two of our
        questions: what is not there, or too much, is asked for twice.)"""
        try:
            self.look(pictures)
        except Wrong as wrong:
            if str(wrong).split(":")[0] not in ("missing", "boxes", "bar"):
                raise
            time.sleep(.1)
            self.look(pictures)

    def memory(self):
        """The most that qoo has had of it so far."""
        try:
            self.most = int(re.search(r"VmHWM:\s+(\d+)", run.read(f"/proc/{self.s.proc.pid}/status"))[1]) // 1024
        except (OSError, TypeError):
            pass

    def obey(self):
        """An app that was asked to close does so, as nearly all of them do."""
        windows = self.s.windows()
        for n, app in list(self.apps.items()):
            if n in windows and any(line.startswith("close tok") for line in app.told.said()):
                os.kill(windows[n]["pid"], signal.SIGTERM)
                goes(self, n)

    def look(self, pictures):
        self.s.alive()
        self.memory()
        self.obey()
        self.now()
        for c in self.cursors.values():
            p, w = self.of_cursor.get(c["id"]), self.windows.get(c["focus"])
            if not p:
                raise Wrong(f"nobody: {c} is of nobody")
            if w and "type" not in self.level(p, w):
                raise Wrong(f"focus: {p['name']} has {w['title']} without a right to")
            if w and w["minimized"]:
                raise Wrong(f"focus-minimized: {p['name']} has {w['title']}, which is minimized")
        for c, p in self.of_cursor.items():
            if p["agent"] or (p["admin"] and not self.locked):
                continue
            self.tokens(p, "menu", self.s.cmd("launcher", c))
            if "own" in self.cursors.get(c, {}):
                panel = self.s.cmd("panel", c)
                self.tokens(p, "bar", panel)
                for item in panel["items"]:
                    w = self.windows.get(item["id"]) if item["kind"] == "window" else None
                    if w and not self.level(p, w):
                        raise Wrong(f"bar: {p['name']} has a button for {w['title']}")
        for a in self.audiences.values():
            self.seen(a, pictures)
        for share, agent in self.agents:
            p = self.of_cursor.get(share["cursor"])
            told = agent.cmd("windows")
            if p and told.get("ok"):
                self.tokens(p, "agent", told)
        for name, w in self.titles.items():
            if not w.get("home") and w["output"] in self.screens and \
                    not 1 <= w["desktop"] <= len(self.screens[w["output"]]["names"]):
                raise Wrong(f"nowhere: {name} is on desktop {w['desktop']}")
        self.buttons()
        for c in self.cursors:
            text = self.s.q.cmd("clip", c).get("text") or ""
            if text.startswith("copied by ") and text != f"copied by {self.of_cursor[c]['id']}":
                raise Wrong(f"clipboard: {self.of_cursor[c]['name']} has what was {text}")

    def seen(self, a, pictures):
        p, told = self.people[a["person"]], self.s.cmd("audience", a["id"], "see")
        self.tokens(p, "picture", told)
        if self.locked and (told["there"] or told["windows"]):
            raise Wrong(f"locked: {p['name']} is told of {len(told['windows'])} windows")
        there = {w["title"] for w in told["windows"] if w.get("title")}
        boxes = sum(w.get("box", False) for w in told["windows"])
        here = [w for w in self.windows.values() if (a["output"] or a.get("home")) and not self.locked and
                not w["minimized"] and (w["output"], w.get("home")) == (a["output"], a.get("home")) and
                (w["desktop"] == a["desktop"] or w["every_desktop"])]
        for w in here:
            if w["id"] in self.strays or not a["own"] or (w["every_desktop"] and self.endless(a)):
                continue  # (what is pinned over an infinite desktop makes way for a window looked at up close)
            if "see" in self.level(p, w) and TOKEN.match(w["title"]) and w["title"] not in there:
                raise Wrong(f"missing: {p['name']} does not have {w['title']} on desktop {a['desktop']}")
        if a["own"] and boxes > sum(self.level(p, w) == {"box"} for w in here):
            raise Wrong(f"boxes: {p['name']} has {boxes} grey boxes")
        if pictures:
            self.picture(p, a, told)

    def endless(self, a):
        """Is that an infinite desktop?"""
        home, screen = self.homes.get(a.get("home")), self.screens.get(a["output"])
        return bool(home and home["infinite"]) or bool(screen and screen["infinite"][a["desktop"] - 1])

    def picture(self, p, a, told):
        from PIL import Image
        shot = self.s.q.cmd("shot", "audience", a["id"])
        if not shot.get("ok"):
            return
        image = Image.open(io.BytesIO(base64.b64decode(shot["png"]))).convert("RGB")
        colours = {c for _, c in image.getcolors(1 << 24)}
        for number, app in self.apps.items():
            w = self.windows.get(number)
            if w and app.colour in colours and (self.locked or "see" not in self.level(p, w)):
                raise Wrong(f"picture: {p['name']} sees {app.title}" + (" (locked)" if self.locked else ""))

    def buttons(self):
        """No button stays down in an app with nobody who holds it."""
        if self.held:
            return
        down = lambda: next((app for app in self.apps.values() if app.held()), None)
        end = time.monotonic() + 1
        while down() and time.monotonic() < end:
            time.sleep(.01)
        app = down()
        if app and app.title in self.titles:
            raise Wrong(f"held: a button stays down in {app.title}")

    def press(self, cursor, do):
        """Something that somebody does by hand: it only gets where they may."""
        self.now()
        p = self.of_cursor.get(cursor)
        was = {n: len(app.heard()) for n, app in self.apps.items()}
        before = {w["title"]: self.level(p, w) for w in self.windows.values()} if p else {}
        locked = self.locked
        do()
        time.sleep(.012)
        for n, app in self.apps.items():
            new = [line for line in app.heard()[was[n]:] if line.endswith("down")]
            for line in new if p else ():
                if locked or "type" not in before.get(line.split()[1], ALL):
                    raise Wrong(f"reached: {p['name']} got to one: {line}" + (" (locked)" if locked else ""))

    # -- at the end -----------------------------------------------------------------
    def empty(self):
        s = self.s
        if s.cmd("locked")["locked"]:
            unlock(self)
        for share, agent in self.agents:
            s.q.cmd("unshare", share["id"])
        for a in s.cmd("audiences")["audiences"]:
            s.cmd("audience", a["id"], "end")
        for w in list(s.windows().values()):
            try:
                os.kill(w["pid"], signal.SIGKILL)
            except ProcessLookupError:
                pass
        end = time.monotonic() + 5
        while time.monotonic() < end and (s.windows() or list(s.cursors()) != [1]):
            time.sleep(.02)
        if s.windows() or list(s.cursors()) != [1]:
            raise Wrong(f"left: {len(s.windows())} windows and cursors {list(s.cursors())} at the end")

    def kept(self):
        """What is to be the same after a restart, with people by their names."""
        s, self.windows = self.s, {}
        self.now()
        names = {str(p["id"]): p["name"] for p in self.people.values() if p["known"] or p["id"] == 1}
        by = lambda access: access and (access["everyone"], {names[n]: x for n, x in sorted(access["people"].items())
                                                             if n in names})
        desk = self.screens["HEADLESS-1"]
        return {"people": {p["name"]: (p["admin"] and bool(p["account"]), p["can"], by(p["gives"]), p["kept"])
                           for p in self.people.values() if p["known"]},
                "desktops": [(desk["names"][d], bool(desk["infinite"][d]), by(desk["access"][d]))
                             for d in range(len(desk["names"]))],
                "homes": {names[str(h["person"])]: (h["name"], h["infinite"], by(h["access"]))
                          for h in self.homes.values() if str(h["person"]) in names},
                "settings": s.cmd("settings")["settings"]}

    def again(self):
        """Another run of qoo knows what this one did."""
        before = self.kept()
        if "HEADLESS-1" not in self.screens:
            return
        self.s.close()
        self.s = run.Session(self.name + "-again", env=self.env)
        after = self.kept()
        for what in before:
            if before[what] != after[what]:
                raise Wrong(f"kept: {what} were {json.dumps(before[what])} and are {json.dumps(after[what])}")

    def close(self):
        self.s.close()
        shutil.rmtree(self.home, ignore_errors=True)
        log = run.read(os.path.join(run.OUT, self.name + ".log")) + run.read(self.s.log.name)
        found = re.search(r"ERROR: AddressSanitizer[^\n]*|[^\n]*runtime error[^\n]*", log)
        if found:
            raise Wrong("sanitizer: " + found[0])


# -- what they do -------------------------------------------------------------------
# Each takes the world and its own chance, and finds something to do as things are.
# Whatever qoo says no to is a fine answer.

def some(r, things):
    things = list(things)
    return r.choice(things) if things else None


def window(w, r):
    w.now()
    return some(r, [n for n in w.windows if n in w.apps])


def hand(w, r):
    """Somebody with hands: more often one with a screen of their own."""
    w.now()
    own = [c for c, x in w.cursors.items() if "own" in x]
    return some(r, own * 2 + [1])


def person(w, r):
    w.now()
    return some(r, [p for p in w.people.values() if not p["admin"]])


def place(w, r):
    w.now()
    homes = [(f"home:{h}", 1) for h in w.homes]
    desks = [(o, d + 1) for o, x in w.screens.items() for d in range(len(x["names"]))]
    return some(r, desks + homes)


def opens(w, r):
    if len(w.apps) > 24 or len(w.s.windows()) > 7 or w.s.cmd("locked")["locked"]:
        return
    c = hand(w, r)
    p, at = w.of_cursor[c], w.cursors[c]
    where = {"home": at.get("home"), "output": at["output"], "desktop": at["desktop"], "every_desktop": False}
    may = p["admin"] or "open" in w.around(p, where)
    reply = w.s.q.cmd("spawn", c, text="true")
    if may != reply["ok"]:
        raise Wrong(f"opens: {p['name']} {'is refused' if may else 'may open apps'} on {where}")
    if may:
        w.open(c)


def agent_opens(w, r):
    if len(w.s.windows()) > 7 or not w.agents or w.s.cmd("locked")["locked"]:
        return
    share, agent = w.agents[-1]
    if "open" in share["can"] and agent.cmd("spawn", share["cursor"], text="true").get("ok"):
        w.open(share["cursor"], Loud(agent))


class Loud:
    def __init__(self, q):
        self.q = q

    def cmd(self, *words, text=None):
        return self.q.cmd(*words, text=text)


def goes(w, n):
    run.wait_for(lambda: n not in w.s.windows(), f"window {n} to go", interval=.005)
    w.apps.pop(n, None)


def dialogs(w, r):
    n = window(w, r)
    if n and not w.locked and len(w.windows) < 9:
        app, w.made = w.apps[n], w.made + 1
        title = f"tok{w.made}x"
        app.say("new", title, app.title)
        w.parent[title] = app.title


def screens(w, r):
    w.now()
    more = [o for o in w.screens if o != "HEADLESS-1"]
    if more:
        w.strays |= {n for n, x in w.windows.items() if x["output"] == more[0]}
        w.s.q.cmd("output-remove", more[0])
    else:
        w.s.q.cmd("output-add", "1280x720")


def guests(w, r):
    """Somebody from outside comes, is let use something, does something, or goes."""
    w.now()
    a = w.audiences.get(w.guest and w.guest[0])
    if not a:
        a = w.s.q.cmd("audience", "new", "input=on", "HEADLESS-1", r.randrange(1, 3), "Bea").get("audience")
        w.guest = a and (a["id"], run.Wire(a["socket"]))
        if a:
            w.guest[1].mouse()
            w.guest[1].keyboard()
            w.guest[1].move(200, 200, a["width"], a["height"])
            w.guest[1].sync()
        return
    wire, how = w.guest[1], r.random()
    if how < .12:
        w.s.q.cmd("audience", a["id"], "end")
        wire.line.close()
        w.guest = None
    elif how < .2:
        w.s.q.cmd("audience", a["id"], "window", "others", r.choice(["shown", "hidden"]))
    elif how < .5:
        if n := window(w, r):
            w.s.q.cmd("audience", a["id"], "window", n, r.choice(["shown", "use", "use", "hidden", "box"]))
    else:
        told = w.s.cmd("audience", a["id"], "see")
        if told["windows"]:
            t = r.choice(told["windows"])
            by_wire(w, r, a, wire, t["x"] + t["width"] // 2, t["y"] + t["height"] // 2)


def by_wire(w, r, a, wire, x, y):
    """The way a viewer does it, with a mouse and keys of its own."""
    def do():
        wire.move(max(x, 0), max(y, 0), a["width"], a["height"])
        wire.button(1)
        if a["own"] and r.random() < .3:  # (that one hangs up with it down)
            return wire.sync()
        wire.button(0)
        wire.key(30, 1)
        if r.random() < .7:
            wire.key(30, 0)
        wire.sync()
    w.now()
    if a["cursor"] or a["guest"]:
        w.press(a["cursor"] or a["guest"]["cursor"], do)


def looks_in(w, r):
    """A second device of somebody's: it does something, and is gone, whatever it held."""
    w.now()
    a = some(r, [a for a in w.audiences.values() if a["own"] and a["socket"]])
    if a:
        told, wire = w.s.cmd("audience", a["id"], "see"), run.Wire(a["socket"])
        wire.mouse()
        wire.keyboard()
        t = some(r, told["windows"]) or {"x": 0, "y": 0, "width": 300, "height": 300}
        by_wire(w, r, a, wire, t["x"] + t["width"] // 2, t["y"] + t["height"] // 2)
        wire.line.close()


def keeps(w, r):
    """Off a desktop for now, or back onto it."""
    at = place(w, r)
    if not at[0].startswith("home:"):
        w.s.q.cmd("desktop-open", *at, hand(w, r), r.choice(["on", "off"]))


def copies(w, r):
    c = hand(w, r)
    w.s.q.cmd("clip", c, "set", text=f"copied by {w.of_cursor[c]['id']}")


def closes(w, r):
    if n := window(w, r):
        w.s.q.cmd("close", n)


def dies(w, r):
    if n := window(w, r):
        os.kill(w.windows[n]["pid"], signal.SIGKILL)
        goes(w, n)


def shapes(w, r):
    if n := window(w, r):
        w.s.q.cmd(*r.choice([("minimize", n), ("tile", n, "left"), ("tile", n, "right"), ("tile", n, "max"),
                             ("tile", n, "none"), ("fullscreen", n), ("fullscreen", n, "off"),
                             ("pin", n, "top"), ("pin", n, "desktops"),
                             ("place", n, r.randrange(-50, 1500), r.randrange(0, 800))]))


def carries(w, r):
    n, at = window(w, r), place(w, r)
    if n and at:
        if at[0].startswith("home:"):
            w.s.q.cmd("send", n, "screen", at[0])
        else:
            w.s.q.cmd("send", n, "desktop", at[1])


def turns(w, r):
    c = hand(w, r)
    if r.random() < .3 and w.homes:
        w.s.q.cmd("desktop", c, "home", *([] if r.random() < .4 else [some(r, w.homes)]))
    else:
        w.s.q.cmd("desktop", c, r.randrange(1, 6))


def desktops(w, r):
    at = place(w, r)
    if not at[0].startswith("home:"):
        w.s.q.cmd(*r.choice([("desktop-add", at[0]), ("desktop-remove", *at), ("desktop-infinite", *at, "on"),
                             ("desktop-infinite", *at, "off"), ("desktop-name", *at)]))
    elif r.random() < .5:
        w.s.q.cmd("desktop-infinite", *at, r.choice(["on", "off"]))


def views(w, r):
    c = hand(w, r)
    w.s.q.cmd("view", c, *r.choice([("zoom", .5), ("zoom", 1.6), ("pan", r.randrange(-300, 300), 90), ("home",)]))


def says_window(w, r):
    n, p, level = window(w, r), person(w, r), r.choice(LEVELS)
    if n and p:
        w.s.q.cmd("person", r.choice([p["id"], p["id"], "everyone"]), "window", n, level)


def says_shared(w, r):
    n, p, level = window(w, r), person(w, r), r.choice(LEVELS)
    if n and p:
        w.s.q.cmd("person", r.choice([p["id"], "everyone"]), "shared", n, level)


def says_desktop(w, r):
    at, p, level = place(w, r), person(w, r), r.choice(LEVELS)
    if at and p:
        w.s.q.cmd("person", r.choice([p["id"], p["id"], "everyone"]), "desktop", *at, level)


def says_person(w, r):
    if p := person(w, r):
        w.s.q.cmd("person", p["id"], "level", r.choice([x for x in LEVELS if x != "default"]))


def promotes(w, r):
    p = w.own[r.choice(sorted(w.own))]
    w.s.q.cmd("person", p.who, "admin", r.choice(["on", "off", "off"]))


def points(w, r):
    """A click, a press that is kept, a drag or a wheel, at a window or anywhere."""
    c = hand(w, r)
    x, y = r.randrange(0, 1600), r.randrange(0, 900)
    own = w.cursors[c].get("own")
    if own:
        told = w.s.cmd("audience", own["audience"], "see")
        x, y = r.randrange(told["width"]), r.randrange(told["height"])
        if told["windows"] and r.random() < .85:
            t = r.choice(told["windows"])
            x, y = t["x"] + r.randrange(max(t["width"], 1)), t["y"] + r.randrange(max(t["height"], 1))
    elif w.windows and r.random() < .85:
        t = r.choice(sorted(w.windows.values(), key=lambda t: t["id"]))
        x, y = t["x"] + r.randrange(max(t["width"], 1)), t["y"] + r.randrange(max(t["height"], 1))
    how, which = r.random(), r.choice(["left", "left", "left", "right", "middle"])
    w.press(c, lambda: w.s.q.cmd("move", c, x, y))
    if how < .5:
        w.press(c, lambda: w.s.q.cmd("button", c, which))
    elif how < .75 and c not in w.held:
        w.press(c, lambda: w.s.q.cmd("button", c, which, "down"))
        w.held[c] = which
    elif how < .9:
        w.press(c, lambda: w.s.q.cmd("scroll", c, r.choice([1, -2])))
    else:
        w.press(c, lambda: w.s.q.cmd("drag", c, x, y, x + r.randrange(-200, 200), y + r.randrange(-90, 200)))


def lets_go(w, r):
    for c, which in list(w.held.items()):
        del w.held[c]
        w.press(c, lambda: w.s.q.cmd("button", c, which, "up"))


def types(w, r):
    c = hand(w, r)
    keys = ["a", "Return", "Escape", "Tab", "Down", "alt+Tab", "alt+shift+f", "alt+m", "alt+Left", "alt+Right",
            "alt+Up", "alt+1", "alt+2", "alt+shift+2", "alt+space", "Super_L"]
    for key in r.choices(keys, k=r.randrange(1, 4)):
        w.press(c, lambda: w.s.q.cmd("key", c, key))


def opens_menu(w, r):
    c, n = hand(w, r), window(w, r)
    what = [("mine",), ("mine", "gives"), ("settings",), ("settings", "windows"), ("settings", "about")]
    if n:
        what += [("window", n), ("mine", n)] * 2
    if w.of_cursor[c]["admin"]:
        what += [("qooers",), ("qooers", "all"), ("qooers", "table"), ("desktop", "HEADLESS-1", 1)]
    w.s.q.cmd("sheet", c, *r.choice(what))


def finds(w, r):
    c = hand(w, r)
    w.s.q.cmd("launcher", c, "open")
    w.press(c, lambda: w.s.q.cmd("type", c, text="tok"))


NOT = ("quit", "restart", "logout", "leave", "sleep", "update")


def picks(w, r):
    """One of the things in whatever somebody has open, or in their bar."""
    c = hand(w, r)
    sheet = run.sheet(w.s, c)
    rows = [x for x in (sheet or {}).get("rows", []) if x.get("visible", True) and x.get("enabled", True) and
            x.get("width") and not any(n in str(x.get("id")) for n in NOT)]
    if not rows:
        rows = [i for i in w.s.cmd("panel", *([c] if "own" in w.cursors[c] else []))["items"]
                if i["kind"] not in ("quit", "power")]
    if x := some(r, rows):
        cells = [cell for cell in x.get("cells", []) if cell.get("width")]
        x = r.choice([x] + cells)
        w.s.q.cmd("move", c, x["x"] + x["width"] // 2, x["y"] + min(x["height"], 30) // 2)
        w.press(c, lambda: w.s.q.cmd("button", c, r.choice(["left"] * 5 + ["right"])))


def resizes(w, r):
    w.now()
    own = [a["id"] for a in w.audiences.values() if a["own"]]
    if own:
        w.s.q.cmd("audience", r.choice(own), "size", r.choice(["390x700", "844x390", "900x600", "1280x720@2", "700x500"]))


def comes_and_goes(w, r):
    name = r.choice(sorted(w.own))
    one = w.own[name]
    if one.now():
        w.held.pop(one.cursor, None)
        w.s.q.cmd("audience", one.id, "end")
    else:
        w.own[name] = run.Own(w.s, name, r.choice(["900x600", "390x700"]), home=True)


def agent_acts(w, r):
    if not w.agents:
        return
    share, agent = w.agents[-1]
    c, n = share["cursor"], window(w, r)
    if not n:
        return
    x, y = w.windows[n]["x"] + 60, w.windows[n]["y"] + 60
    w.press(c, lambda: agent.cmd(*r.choice([("click", c, x, y), ("focus", c, n), ("type", c, "hi"), ("key", c, "a"),
                                            ("close", n), ("minimize", n), ("drag", c, x, y - 50, x + 60, y)])))
    p, shot = w.of_cursor.get(c), agent.cmd("shot", "window", n)
    if shot.get("ok") and p and "see" not in w.level(p, w.windows[n]):
        raise Wrong(f"shot: the agent has a picture of {w.windows[n]['title']}")


def agent_changes(w, r):
    if w.agents and r.random() < .5:
        share, agent = w.agents.pop()
        w.s.q.cmd("unshare", share["id"])
        agent.file.close()
        agent.sock.close()
    elif w.agents:
        w.s.q.cmd("share-pause", w.agents[-1][0]["id"], r.choice(["on", "off"]))
    else:
        w.lend()


def tells(w, r):
    w.s.q.cmd("notify", hand(w, r), text=f"Build {r.randrange(9)}\nReady")


def locks(w, r):
    for _ in lets_go(w, r) or ():
        pass
    w.s.q.cmd("lock")
    w.check(pictures=True)
    for _ in range(r.randrange(4)):
        r.choice([points, types, picks, opens_menu, agent_acts, says_window, dies, comes_and_goes])(w, r)
        w.check()
    lets_go(w, r)
    unlock(w)


def unlock(w):
    for _ in range(3):
        w.s.q.cmd("key", 1, "Escape")
        w.s.q.cmd("type", 1, text="pw")
        w.s.q.cmd("key", 1, "Return")
        end = time.monotonic() + 3
        while time.monotonic() < end:
            if not w.s.cmd("locked")["locked"]:
                return
            time.sleep(.02)
    raise Wrong("unlock: the password does not open it")


def sets(w, r):
    w.s.q.cmd("set", *r.choice([("animations", "on"), ("animations", "off"), ("agent.windows", "own"),
                               ("agent.windows", "all"), ("people.level", "see"), ("people.level", "use+move"),
                               ("theme", "light"), ("theme", "dark"), ("scale", 1.25), ("scale", 1)]))


ACTIONS = {f: n for f, n in ((opens, 8), (agent_opens, 2), (closes, 2), (dies, 2), (shapes, 8), (carries, 6), (turns, 7),
    (desktops, 5), (views, 3), (says_window, 5), (says_shared, 4), (says_desktop, 5), (says_person, 4), (promotes, 1),
    (points, 14), (lets_go, 4), (types, 7), (opens_menu, 7), (finds, 3), (picks, 12), (resizes, 3), (comes_and_goes, 3),
    (agent_acts, 6), (agent_changes, 2), (tells, 2), (locks, 2), (sets, 1),
    (dialogs, 3), (screens, 1), (guests, 6), (looks_in, 4), (keeps, 2), (copies, 2))}
BY_NAME = {f.__name__: f for f in ACTIONS}


def plan(seed, steps):
    r = random.Random(seed)
    return [(f.__name__, r.randrange(1 << 30)) for f in r.choices(list(ACTIONS), list(ACTIONS.values()), k=steps)]


ASKS = {"windows", "people", "cursors", "desktops", "homes", "audiences", "locked", "outputs", "launched"}


def listen(world, say):
    """Print what qoo is asked to do, and what it says to that."""
    def of(q, who, plain=False):
        cmd = q.cmd

        def told(*words, text=None):
            reply = cmd(*words, text=text)
            quiet = words[0] in ASKS or words[-1] == "see" and words[0] == "audience" or words[0] == "panel" or \
                words[0] == "launcher" and len(words) == 2
            if not quiet:
                print("  ", who, *words, text or "", "->", json.dumps(reply)[:150], file=say, flush=True)
            return reply
        q.cmd = told
    of(world.s.q, "qoo")
    for _, agent in world.agents:
        of(agent, "agent")


def play(steps, name="chance", say=None):
    """Go through these steps: None, or (how far it got, what was wrong)."""
    world, at, wrong = None, -1, None

    def late(*_):
        raise TimeoutError("it stands still")
    signal.signal(signal.SIGALRM, late)
    signal.alarm(20 + len(steps) // 2)
    try:
        world = World(name)
        if say:
            listen(world, say)
        world.check()
        for at, (what, chance) in enumerate(steps):
            if say:
                print(at, what, file=say, flush=True)
            before = world.rights() if what.startswith("says_") else None
            BY_NAME[what](world, random.Random(chance))
            if before:
                world.afresh(before)
            world.check(pictures=at % 4 == 3)
        at = len(steps)
        lets_go(world, None)
        world.empty()
        world.again()
    except Wrong as error:
        wrong = str(error)
        if say:
            world.now()
            for what in ("windows", "people", "audiences", "screens", "homes"):
                for x in getattr(world, what).values():
                    print("   ", what, json.dumps(x), file=say)
            for a in world.audiences.values():
                print("    see", a["name"], json.dumps(world.s.q.cmd("audience", a["id"], "see")), file=say)
            for app in world.apps.values():
                print("    said", app.title, app.told.said()[-40:], file=say)
    except (AssertionError, StopIteration, IndexError, OSError, ValueError, KeyError, TypeError) as error:
        time.sleep(.3)
        died = world and world.s.proc.poll() is not None
        if died and world.s.proc.returncode == -signal.SIGKILL:
            died, error = False, MemoryError(f"qoo was killed, with {world.most} MB")
        mine = [f"{x.name}:{x.lineno}" for x in traceback.extract_tb(error.__traceback__) if "by-chance" in x.filename]
        wrong = ("died: " if died else "driver: ") + f"{type(error).__name__} {error} ({' '.join(mine[-3:])})"
        if say:
            traceback.print_exc(file=say)
    signal.alarm(0)
    if world:
        play.most = max(getattr(play, "most", 0), world.most)
        try:
            world.close()
        except Wrong as error:
            wrong = str(error)
    return wrong and (at, wrong)


def kind(wrong):
    return re.sub(r"\d+", "", wrong.split(":")[0] + (wrong.split(":")[1].split(" ")[1] if wrong.startswith("told") else ""))


def reduce(steps, wrong, name, tries=60):
    """The fewest steps that still end in the same way."""
    size = max(len(steps) // 2, 1)
    while tries > 0:
        i = 0
        while i < len(steps) and tries > 0:
            less = steps[:i] + steps[i + size:]
            tries -= 1
            again = play(less, name)
            if again and kind(again[1]) == kind(wrong):
                steps, wrong = less[:again[0] + 1], again[1]
            else:
                i += size
        if size == 1:
            break
        size = max(size // 2, 1)
    return steps, wrong


def one(job):
    seed, count, small = job
    name, play.most = f"chance-{seed}", 0
    steps = plan(seed, count)
    start = time.monotonic()
    found = play(steps, name)
    if not found:
        return seed, None, None, time.monotonic() - start, play.most
    steps, wrong = steps[:found[0] + 1], found[1]
    if small:
        steps, wrong = reduce(steps, wrong, name)
    return seed, wrong, steps, time.monotonic() - start, play.most


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", default="1-20")
    p.add_argument("--steps", type=int, default=60)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--whole", action="store_true", help="do not cut down what fails")
    p.add_argument("--replay", help="name:number,name:number…")
    given = p.parse_args()
    os.makedirs(run.OUT, exist_ok=True)
    if given.replay:
        steps = [(a, int(b)) for a, b in (x.split(":") for x in given.replay.split(","))]
        found = play(steps, "replay", sys.stdout)
        print(found or "all fine")
        return bool(found)
    first, last = (given.seeds + "-" + given.seeds).split("-")[:2]
    jobs = [(seed, given.steps, not given.whole) for seed in range(int(first), int(last) + 1)]
    bad = 0
    with multiprocessing.get_context("fork").Pool(given.jobs) as pool:
        for seed, wrong, steps, took, most in pool.imap_unordered(one, jobs):
            bad += bool(wrong)
            print(f"{seed}: {wrong or 'fine'} ({took:.0f} s, {most} MB)", flush=True)
            if wrong:
                print("   --replay " + ",".join(f"{a}:{b}" for a, b in steps), flush=True)
    print(f"{len(jobs) - bad} of {len(jobs)} fine")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
