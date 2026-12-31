"""Apps by category, the terminal that qoo opens, icons that are drawings, and the computer's own switch."""
import contextlib
import os
import shutil
import subprocess
import tempfile
import time

from support import (
    ROOT, Own, Session, click_row, lend, no_admin, person, pick, read, sheet, sheet_row, shot_image, wait_for,
)

ONLY_OURS = {"XDG_DATA_DIRS": "/nowhere"}  # (none of what is installed here)


def entry(s, id, name=None, categories="", more="", program="true"):
    """An app of this session's own."""
    folder = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, id + ".desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name or id}\nExec={program}\n" +
                (f"Categories={categories}\n" if categories else "") + more)


def some_apps(s):
    for id, categories in (("Browser", "Network;WebBrowser;"), ("Mailer", "GTK;Office;Email;Network;"),
                           ("Sheets", "Office;Spreadsheet;"), ("Shop", "Network;FileTransfer;Game;"),
                           ("Files", "System;FileTools;FileManager;"), ("Editor", "GTK;TextEditor;"),
                           ("Calc", "Utility;Calculator;"), ("Paint", "Graphics;2DGraphics;"),
                           ("Script", ""), ("Odd", "X-Nobody-Knows;")):
        entry(s, id.lower(), id, categories)
    entry(s, "top", "Top", "System;Monitor;", "Terminal=true\n")
    entry(s, "notes", "Notes", more="X-Qoo-Mac=studio\n")


def menu(s, cursor=1, *words):
    return s.cmd("launcher", cursor, *words)["launcher"]


def start(s, cursor, name):
    menu(s, cursor, "open")
    s.type(cursor, name)
    assert menu(s, cursor)["results"][0] == name, menu(s, cursor)
    s.cmd("key", cursor, "Return")
    assert menu(s, cursor) is None


# ---- the terminal ------------------------------------------------------------

@contextlib.contextmanager
def with_terminals(name, *programs, lists=None, env=None, settings=None):
    """A qoo on a machine that has just these terminals. Each says how it was started, and is foot."""
    tools = tempfile.mkdtemp(prefix="qoo-terminals-")
    config = os.path.join(tools, "config")
    os.makedirs(config)
    log = os.path.join(tools, "log")
    for program in programs:
        install(tools, program)
    os.symlink(shutil.which("grim"), tools + "/grim")  # (for the pictures)
    if lists:
        with open(os.path.join(config, "xdg-terminals.list"), "w") as f:
            f.write(lists)
    s = Session(name, env={**ONLY_OURS, "PATH": tools, "XDG_CONFIG_HOME": config, "QOO_TERMINAL": None,
                           "DISPLAY": None, **(env or {})}, settings=settings)
    s.tools = tools
    s.started = lambda: read(log).splitlines()
    try:
        yield s
        s.alive()
    finally:
        s.close()
        shutil.rmtree(tools)


def install(tools, program):
    path = os.path.join(tools, program)
    with open(path, "w") as f:
        f.write(f'#!/bin/sh\necho "{program} $*|$PWD" >> {tools}/log\n'
                f'exec /usr/bin/foot --app-id fake-{program} /usr/bin/cat\n')
    os.chmod(path, 0o755)


def opened(s, how):
    """What was started by that. (It has opened its window.)"""
    before, windows = len(s.started()), set(s.windows())
    how()
    wait_for(lambda: len(s.started()) > before, "a terminal")
    wait_for(lambda: set(s.windows()) - windows, "its window")
    return s.started()[-1]


def test_the_terminal_there_is(s):
    """Where nobody has chosen one, the best that is installed is opened, each told in its own way."""
    key = lambda q: lambda: q.cmd("key", 1, "alt+Return")
    with with_terminals("terminals", "foot", "alacritty", "xterm") as q:
        entry(q, "top", "Top", "System;", "Terminal=true\n", program="top -d 1")
        assert opened(q, key(q)) == f"alacritty |{q.dir}"
        assert opened(q, lambda: start(q, 1, "Top")) == f"alacritty -e top -d 1|{q.dir}"
        # One that is installed while it runs counts from then on. It is given a process for each window.
        install(q.tools, "ghostty")
        assert opened(q, key(q)) == f"ghostty --gtk-single-instance=false|{q.dir}"
        assert opened(q, lambda: start(q, 1, "Top")) == f"ghostty --gtk-single-instance=false -e top -d 1|{q.dir}"
        assert opened(q, lambda: q.cmd("spawn", 1, text="ghostty -e sh -c 'a; b'")).startswith(
            "ghostty --gtk-single-instance=false -e sh -c a; b|"), q.started()
        q.cmd("spawn", 1, text="ghostty +list-fonts")
        wait_for(lambda: q.started()[-1].startswith("ghostty +list-fonts|"), "it as it was said")
        # Chosen, with something said to it already.
        q.cmd("set", "terminal", text="ghostty --gtk-single-instance=true --title=x")
        assert opened(q, key(q)) == f"ghostty --gtk-single-instance=true --title=x|{q.dir}"
        q.cmd("set", "terminal", "nothing-like-it")
        assert opened(q, key(q)).startswith("ghostty --gtk-single-instance=false|"), q.started()
        q.cmd("set", "terminal", "foot")
        assert opened(q, key(q)) == f"foot |{q.dir}"
        assert opened(q, lambda: start(q, 1, "Top")) == f"foot -e top -d 1|{q.dir}"
    # What is written down for every desktop comes before that, and a script can say how foot starts.
    with with_terminals("listed", "ghostty", "foot", "kitty", lists="# mine\norg.gone.Terminal.desktop\nfoot.desktop\nkitty.desktop\n",
                        env={"QOO_FOOT": "foot -c /some/foot.ini"}) as q:
        assert opened(q, key(q)) == f"foot -c /some/foot.ini|{q.dir}"
        entry(q, "top", "Top", "System;", "Terminal=true\n", program="top")
        assert opened(q, lambda: start(q, 1, "Top")) == f"foot -c /some/foot.ini -e top|{q.dir}"
        q.cmd("set", "terminal", "kitty")
        assert opened(q, lambda: start(q, 1, "Top")) == f"kitty -- top|{q.dir}"


def test_no_terminal_at_all(s):
    """Without one, that is said. It was a key that did nothing."""
    with with_terminals("no-terminal") as q:
        entry(q, "top", "Top", "System;", "Terminal=true\n", program="top")
        q.cmd("key", 1, "alt+Return")
        note = wait_for(lambda: q.notifications(), "a word about it")[0]
        assert note["summary"] == "There is no terminal here", note
        start(q, 1, "Top")
        assert q.windows() == {}
        q.cmd("key", 1, "alt+comma")
        assert "terminal_app" not in [r["id"] for r in sheet(q)["rows"]]


def test_choose_a_terminal(s):
    """Settings has the terminals there are, and says so if the one that was chosen has gone."""
    with with_terminals("choose", "foot", "kitty", settings="terminal = ghostty\n") as q:
        q.cmd("move", 1, 700, 300)
        q.cmd("key", 1, "alt+comma")
        row = sheet_row(q, "terminal_app")
        assert [c["name"] for c in row["cells"]] == ["kitty", "Foot"] and row["pick"] == "kitty", row
        assert "ghostty is not installed. Using kitty" in row["value"], row
        q.screenshot("gone")
        pick(q, "terminal_app", "Foot")
        wait_for(lambda: q.cmd("settings")["settings"]["terminal"] == "foot", "it to be kept")
        assert "not installed" not in sheet_row(q, "terminal_app")["value"], sheet_row(q, "terminal_app")
        q.screenshot("chosen")
        q.cmd("key", 1, "Escape")
        assert opened(q, lambda: q.cmd("key", 1, "alt+Return")).startswith("foot |"), q.started()


def test_a_terminal_of_two_people(s):
    """What somebody runs in their window is theirs, also if one process has everybody's windows."""
    two = s.new_cursor("Alex")
    s.cmd("move", 1, 300, 300)
    s.cmd("move", two, 1200, 400)
    s.cmd("spawn", 1, text="exec foot --server")  # (as where /bin/sh is bash: it is the program itself that was started)
    wait_for(lambda: [f for f in os.listdir(s.runtime) if f.startswith("foot-")], "the one process")
    windows = {}
    for cursor in (1, two):
        before = set(s.windows())
        s.cmd("spawn", cursor, text="footclient --no-wait")
        windows[cursor] = wait_for(lambda: set(s.windows()) - before, "their window").pop()
    owner = lambda w: s.windows()[w]["opened_by"]
    assert owner(windows[1]) == person(s, 1) and owner(windows[two]) == person(s, two), s.windows()
    for cursor in (two, 1):
        before = set(s.windows())
        s.click_window(cursor, windows[cursor])
        s.type(cursor, "env -u XDG_ACTIVATION_TOKEN foot -T typed &\n")
        new = wait_for(lambda: set(s.windows()) - before, "what they typed").pop()
        assert owner(new) == person(s, cursor), (cursor, s.windows()[new])


# ---- icons -------------------------------------------------------------------

DRAWING = ('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">'
           '<rect width="48" height="48" fill="#ff0000"/></svg>')
STAND_IN = """#!/usr/bin/python3
import sys, time
from PIL import Image
a = sys.argv
open(a[0] + ".log", "a").write(a[-1] + "\\n")
if "slow" in a[-1]:
    time.sleep(60)
if "broken" not in a[-1]:
    Image.new("RGBA", (128, 128), (255, 0, 0, 255)).save(a[a.index("-o") + 1], "PNG")
"""


def drawings(s, *names):
    icons = os.path.join(s.dir, ".local", "share", "icons", "hicolor", "scalable", "apps")
    os.makedirs(icons, exist_ok=True)
    for name in names:
        with open(os.path.join(icons, name + ".svg"), "w") as f:
            f.write(DRAWING)
        entry(s, name, name.capitalize(), "Network;", f"Icon={name}\n")


def is_red(s, name, cursor=1):
    told = menu(s, cursor)
    row = told["results"].index(name)
    x = next((c["x"] + c["width"] + 4 for c in told.get("categories", [])), told["x"]) + 32
    y = told["first_row_y"] + row * told["row_height"] + 10
    s.cmd("move", cursor, told["x"] + told["width"] - 40, told["y"] + 20)
    r, g, b = s.pixel("icon", x, y)[:3]
    return r > 230 and g < 40 and b < 40


def test_icons_that_are_drawings(s):
    """An app whose icon is an SVG has it in Apps. Something else draws it, once, and nobody waits for that."""
    tools = tempfile.mkdtemp(prefix="qoo-tools-")
    tool = os.path.join(tools, "rsvg-convert")
    with open(tool, "w") as f:
        f.write(STAND_IN)
    os.chmod(tool, 0o755)
    env = {**ONLY_OURS, "PATH": tools + ":" + os.environ["PATH"], "XDG_CACHE_HOME": tools + "/cache"}
    try:
        for again in (False, True):
            q = Session("drawn", env=env)
            try:
                drawings(q, "aaa", "broken", "slow")
                menu(q, 1, "open")
                if again:  # (HOME is another one: that is another file)
                    assert len(read(tool + ".log").splitlines()) >= 3
                wait_for(lambda: is_red(q, "Aaa"), "the icon")
                assert not is_red(q, "Broken") and not is_red(q, "Slow")
                asked = len(read(tool + ".log").splitlines())
                q.cmd("key", 1, "Escape")
                menu(q, 1, "open")
                assert is_red(q, "Aaa") and len(read(tool + ".log").splitlines()) == asked, "drawn again"
                q.alive()
            finally:
                q.close()
        made = os.listdir(tools + "/cache/qoo/icons")
        assert len([m for m in made if m.endswith(".png")]) == 2 and len(made) == 2, made  # (nothing half done)
    finally:
        shutil.rmtree(tools)


def test_icons_without_the_tool(s):
    """Where nothing can draw them, the app has a letter, as one without an icon does."""
    tools = tempfile.mkdtemp(prefix="qoo-tools-")
    os.symlink(shutil.which("grim"), tools + "/grim")
    with contextlib.closing(Session("letters", env={**ONLY_OURS, "PATH": tools})) as q:
        drawings(q, "aaa")
        menu(q, 1, "open")
        time.sleep(0.3)
        assert not is_red(q, "Aaa")
        q.alive()
    if not shutil.which("rsvg-convert"):
        return  # (the rest is with the real one)
    with contextlib.closing(Session("really", env=ONLY_OURS)) as q:
        drawings(q, "aaa")
        menu(q, 1, "open")
        wait_for(lambda: is_red(q, "Aaa"), "the icon, by the real one")


# ---- switching it off ----------------------------------------------------------

class Logind:
    """A stand-in for logind (tests/logind.c) on a bus of its own. It switches nothing off."""

    def __init__(self, **answers):
        self.dir = tempfile.mkdtemp(prefix="qoo-logind-")
        self.address = f"unix:path={self.dir}/bus"
        flags = subprocess.run(["pkg-config", "--cflags", "--libs", "libsystemd"], capture_output=True, text=True,
                               check=True).stdout.split()
        subprocess.run(["cc", "-Wall", "-D_GNU_SOURCE", "-o", self.dir + "/logind",
                        os.path.join(ROOT, "tests", "logind.c"), *flags], check=True)
        self.say(**answers)
        self.bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address={self.address}"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(lambda: os.path.exists(self.dir + "/bus"), "the bus")
        self.proc = subprocess.Popen([self.dir + "/logind", self.address, self.dir], stdout=subprocess.PIPE, text=True)
        assert self.proc.stdout.readline() == "ready\n"

    def say(self, **answers):
        with open(self.dir + "/answers.new", "w") as f:
            f.writelines(f"{method} {word}\n" for method, word in answers.items())
        os.rename(self.dir + "/answers.new", self.dir + "/answers")

    def asked(self):
        return read(self.dir + "/asked").splitlines()

    def close(self):
        for proc in (self.proc, self.bus):
            proc.terminate()
            proc.wait()
        shutil.rmtree(self.dir)


CAN = {"CanPowerOff": "yes", "CanReboot": "yes", "PowerOff": "yes", "Reboot": "yes"}


@contextlib.contextmanager
def with_logind(name, env=None, **answers):
    logind = Logind(**answers)
    q = Session(name, env={**ONLY_OURS, "QOO_TEST_POWER": logind.address, **(env or {})})
    try:
        yield q, logind
    finally:
        q.close()
        logind.close()


def quit_rows(s, cursor=1):
    menu(s, cursor, "open")
    s.type(cursor, "quit")
    s.cmd("key", cursor, "Return")
    told = sheet(s, cursor)
    return [r["id"] for r in told["rows"] if r["id"]] if told and told["kind"] == "menu" else None


def offered(s, *rows):
    """Quit, once it offers just these. (logind answers when it does: open it until then.)"""
    def look():
        if quit_rows(s) == list(rows):
            return True
        s.cmd("key", 1, "Escape")
    wait_for(look, f"{rows} in Quit")


def chosen(s, cursor=1):
    told = sheet(s, cursor)
    return told["rows"][told["selected"]]["id"]


def test_shut_down(s):
    """Quit has the computer's own switch below it. It asks first, and logind does it."""
    with with_logind("shut-down", **CAN) as (q, logind):
        offered(q, "quit", "shut-down", "reboot", "stay")
        assert chosen(q) == "quit", sheet(q)  # (Enter means what it always did)
        q.screenshot("quit")
        q.cmd("key", 1, "Escape")
        # By its name in Apps, by the words people have for it. It is no program of that name that starts.
        for typed, name, row in (("shut", "Shut down", "shut-down"), ("poweroff", "Shut down", "shut-down"),
                                 ("power off", "Shut down", "shut-down"), ("reboot", "Restart the computer", "reboot"),
                                 ("restart the", "Restart the computer", "reboot")):
            menu(q, 1, "open")
            q.type(1, typed)
            assert menu(q)["results"][0] == name, (typed, menu(q)["results"])
            q.cmd("key", 1, "Return")
            assert chosen(q) == row and logind.asked() == [], (typed, sheet(q))
            q.cmd("key", 1, "Escape")
        entry(q, "powertop", "Powertop", "System;")
        menu(q, 1, "open")
        q.type(1, "power")  # (which is as much the beginning of something else)
        assert menu(q)["results"][:2] == ["Powertop", "Shut down"], menu(q)["results"]
        q.cmd("key", 1, "Escape")
        told = menu(q, 1, "open")
        listed = told["results"] + [t["name"] for t in told["tiles"]]
        assert "Shut down" not in listed and "Restart the computer" not in listed, listed
        q.cmd("key", 1, "Escape")
        # The number of windows is said.
        q.spawn_window(1, "foot")
        q.cmd("key", 1, "alt+shift+e")
        assert "One window will close for everyone." in [r["label"] for r in sheet(q)["rows"]], sheet(q)
        assert chosen(q) == "quit"
        click_row(q, "shut-down")
        assert q.proc.wait(timeout=5) == 0
        assert logind.asked() == ["PowerOff plain"], logind.asked()
    with with_logind("reboot", env={"QOO_CAN_RESTART": "1"}, **CAN) as (q, logind):
        offered(q, "restart", "quit", "shut-down", "reboot", "stay")
        assert chosen(q) == "quit", sheet(q)
        click_row(q, "reboot")
        assert q.proc.wait(timeout=5) == 0  # (not 85, which would have qoo itself start again)
        assert logind.asked() == ["Reboot plain"], logind.asked()


def test_shut_down_is_refused(s):
    """If logind says no after all, qoo goes on and says why. What it does not allow is not offered."""
    with with_logind("refused", **{**CAN, "PowerOff": "no", "CanReboot": "challenge"}) as (q, logind):
        offered(q, "quit", "shut-down", "stay")
        click_row(q, "shut-down")
        note = wait_for(lambda: q.notifications(), "why not")[0]
        assert note["summary"] == "This computer was not shut down" and "being installed" in note["body"], note
        q.alive()
        logind.say(**{**CAN, "CanPowerOff": "no", "CanReboot": "no"})
        menu(q, 1, "open")  # (it is asked again, each time)
        q.cmd("key", 1, "Escape")
        q.spawn_window(1, "foot")
        offered(q, "quit", "stay")
        logind.say(**CAN)
        q.cmd("key", 1, "Escape")
        offered(q, "quit", "shut-down", "reboot", "stay")
        logind.proc.terminate()  # (and one that has gone is asked in vain)
        logind.proc.wait()
        q.cmd("key", 1, "Escape")
        offered(q, "quit", "stay")


def test_who_may_shut_down(s):
    """Only who may quit qoo, and no agent by any way there is."""
    with with_logind("who", env={"QOO_LOCK_PASSWORD": "x"}, **CAN) as (q, logind):
        offered(q, "quit", "shut-down", "reboot", "stay")
        q.cmd("key", 1, "Escape")
        two = q.new_cursor("Alex")
        q.cmd("person", person(q, two), "admin", "off")
        share, agent = lend(q, "all")
        for who, conn in ((two, q.q), (share["cursor"], agent)):
            for typed in ("shut down", "reboot", "restart the"):
                conn.cmd("launcher", who, "open")
                conn.cmd("type", who, text=typed)
                found = q.cmd("launcher", who)["launcher"]["results"]
                assert "Shut down" not in found and "Restart the computer" not in found, (who, found)
                conn.cmd("key", who, "Escape")
            conn.cmd("key", who, "alt+shift+e")
            assert q.cmd("launcher", who)["launcher"] is None, q.cmd("launcher", who)
        # An agent on the sheet that a person has open.
        quit_rows(q)
        row = next(r for r in sheet(q)["rows"] if r["id"] == "shut-down")
        agent.cmd("move", share["cursor"], row["x"] + row["width"] // 2, row["y"] + row["height"] // 2)
        agent.cmd("button", share["cursor"], "left")
        agent.cmd("key", 1, "Return")
        # Somebody who is no admin any more by the time they press.
        no_admin(q, 1)
        q.cmd("move", 1, row["x"] + row["width"] // 2, row["y"] + row["height"] // 2)
        q.cmd("button", 1, "left")
        time.sleep(0.3)
        assert logind.asked() == [], logind.asked()
        q.alive()
        # Nor over the lock screen.
        q.cmd("lock")
        q.cmd("key", 1, "alt+shift+e")
        assert q.cmd("launcher", 1)["launcher"] is None and not q.q.cmd("launcher", 1, "open").get("launcher")


def test_no_switch_without_logind(s):
    """With no logind to ask, or one that cannot be reached, Quit is as it was."""
    s.spawn_window(1, "foot")
    assert quit_rows(s) == ["quit", "stay"], sheet(s)
    s.cmd("key", 1, "Escape")
    menu(s, 1, "open")
    s.type(1, "shut down")
    assert "Shut down" not in menu(s)["results"], menu(s)
    s.cmd("key", 1, "Escape")


test_no_switch_without_logind.env = {"QOO_TEST_POWER": "unix:path=/nowhere/bus"}
