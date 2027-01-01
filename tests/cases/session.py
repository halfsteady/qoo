"""What a login is to a desktop: the words programs go by, what starts with it, and
what the session bus and systemd are told."""
import os
import subprocess
import time

from support import ROOT, Session, Told, lend, titled, wait_for, read, sheet, click_row


NAMES = {"XDG_CURRENT_DESKTOP": "qoo:wlroots", "XDG_SESSION_DESKTOP": "qoo", "XDG_SESSION_TYPE": "wayland"}


def environment(s, cursor, name):
    """What a program that this cursor starts is given."""
    said = os.path.join(s.dir, name)
    s.cmd("spawn", cursor, text=f"env > {said}.new; mv {said}.new {said}")
    wait_for(lambda: read(said), "what it was given")
    return dict(line.split("=", 1) for line in read(said).splitlines() if "=" in line)


def test_what_programs_are_told(s):
    """An app goes by which desktop it is on, and whether that is Wayland. (qoo is
    started from a console, whose own words for it are others.)"""
    agent = s.cmd("cursor-new", "Robin")["cursor"]["id"]
    for cursor in (1, agent):
        env = environment(s, cursor, f"env-{cursor}")
        assert {name: env.get(name) for name in NAMES} == NAMES, env
        assert env["WAYLAND_DISPLAY"] == "wayland-0" and "DISPLAY" not in env, env
        assert env["QOO_CURSOR"] == str(cursor), env


test_what_programs_are_told.env = {"XDG_SESSION_TYPE": "tty", "XDG_CURRENT_DESKTOP": "other", "DISPLAY": ":7"}


def entries(folder, **files):
    """Desktop files of that name in folder/autostart. Each says so in a file when it
    is run; `more` goes into it as it is."""
    os.makedirs(f"{folder}/autostart", exist_ok=True)
    for name, more in files.items():
        name = name.replace("_", "-")
        lines = {"Type": "Application", "Name": f"The {name}", "Exec": f"sh -c 'echo ran >> {folder}/{name}'"}
        lines.update(more)
        with open(f"{folder}/autostart/{name}.desktop", "w") as f:
            f.write("[Desktop Entry]\n" + "".join(f"{k}={v}\n" for k, v in lines.items() if v is not None))


def ran(*folders):
    """How often each of them has run."""
    return {f"{os.path.basename(folder)}/{name}": read(f"{folder}/{name}").count("ran")
            for folder in folders for name in os.listdir(folder) if os.path.isfile(f"{folder}/{name}")}


def test_what_starts_with_qoo(s):
    """~/.config/autostart and /etc/xdg/autostart: what is for this desktop, once, and
    the person's own file before the system's of that name."""
    mine, system = f"{s.dir}/mine", f"{s.dir}/system"
    entries(system,
            plain={}, both={}, switched_off={}, hidden_here={}, not_there={"TryExec": "no-such-program"},
            wrong_case={"OnlyShowIn": "QOO;"},
            other_desktop={"OnlyShowIn": "GNOME;KDE;"}, this_desktop={"OnlyShowIn": "GNOME;qoo;"},
            kind_of_desktop={"OnlyShowIn": "wlroots;"}, not_here={"NotShowIn": "qoo;"},
            not_elsewhere={"NotShowIn": "GNOME;"}, hidden={"Hidden": "true"},
            disabled={"X-GNOME-Autostart-enabled": "false"}, a_link={"Type": "Link"},
            a_step={"X-GNOME-Autostart-Phase": "Initialization"}, spice_vdagent={}, picom={},
            in_a_place={"Path": system, "Exec": f"sh -c 'pwd > {system}/place; echo ran >> {system}/in-a-place' %U"},
            named={"Name": "My app's name", "Exec": f"echo ran %c %% %U > {system}/named"},
            by_a_file={"AutostartCondition": "if-exists there"}, by_none={"AutostartCondition": "if-exists nowhere"},
            by_no_file={"AutostartCondition": "unless-exists nowhere"},
            by_a_setting={"AutostartCondition": "GSettings org.example on"})
    entries(mine, both={}, hidden_here={"Hidden": "true"}, picom={}, spice_vdagent={})
    with open(f"{mine}/there", "w"):
        pass
    want = {"mine/both", "mine/picom", "mine/there", "system/place", "system/named",
            *(f"system/{n}" for n in ("plain", "this-desktop", "kind-of-desktop", "not-elsewhere", "in-a-place",
                                      "by-a-file", "by-no-file"))}
    q = Session("what_starts_with_qoo-2", env={"XDG_CONFIG_HOME": mine, "XDG_CONFIG_DIRS": system},
                settings="autostart.switched-off = off\n")
    try:
        wait_for(lambda: set(ran(mine, system)) >= want, "what is to start")
        time.sleep(0.5)
        seen = ran(mine, system)
        assert set(seen) == want and all(n == 1 for k, n in seen.items() if k not in ("mine/there", "system/place")), seen
        assert read(f"{system}/place") == system + "\n"
        assert read(f"{system}/named") == "ran My app's name %\n"
        # Settings has them, with a switch each. That is for the next time.
        listed = {a["id"]: a for a in q.cmd("autostart")["apps"]}
        assert len(listed) == 11 and listed["switched-off"]["on"] is False, listed
        assert {k for k, a in listed.items() if not a["on"]} == {"switched-off"}, listed
        q.cmd("sheet", 1, "settings", "general")
        rows = {r["label"]: r for r in sheet(q)["rows"]}
        assert rows["The plain"]["on"] and not rows["The switched-off"]["on"], rows
        entries(mine, recent={})
        for label in ("The plain", "The switched-off"):
            click_row(q, rows[label]["id"])
        assert q.cmd("settings")["settings"] == {"autostart.plain": "off"}
        rows = {r["label"]: r for r in sheet(q)["rows"]}
        assert not rows["The plain"]["on"] and rows["The switched-off"]["on"], rows
        assert "The recent" not in rows
        q.cmd("key", 1, "Escape")
        q.cmd("sheet", 1, "settings", "general")
        assert "The recent" in {r["label"] for r in sheet(q)["rows"]}
        assert ran(mine, system) == seen
        q.alive()
    finally:
        q.close()


def test_what_starts_with_qoo_can_be_off(s):
    mine = f"{s.dir}/mine"
    entries(mine, plain={})
    q = Session("what_starts_with_qoo-off", env={"XDG_CONFIG_HOME": mine, "XDG_CONFIG_DIRS": f"{s.dir}/none"},
                config="autostart_apps = off\nautostart = touch {dir}/named\n")
    try:
        wait_for(lambda: os.path.exists(f"{q.dir}/named"), "what the config file starts")
        time.sleep(0.6)
        assert not ran(mine), ran(mine)
        q.cmd("sheet", 1, "settings", "general")
        assert "The plain" not in {r["label"] for r in sheet(q)["rows"]}
    finally:
        q.close()


def test_what_is_still_running_is_not_started_again(s):
    """A program without a window goes on when qoo starts again."""
    mine, here = f"{s.dir}/mine", f"{s.dir}/run-of-both"
    os.makedirs(here, mode=0o700)
    stays = f"{s.dir}/stays"
    with open(stays, "w") as f:
        f.write(f"#!/bin/sh\necho ran >> {mine}/stays\nwhile [ -d {mine} ]; do sleep 0.5; done\n")
    os.chmod(stays, 0o755)
    # (The other one has ended, and only something it has started is still there.)
    entries(mine, stays={"Exec": stays}, goes={"Exec": f"sh -c 'echo ran >> {mine}/goes; sleep 20 & exit'"})
    for times in (1, 2):
        q = Session(f"still_running-{times}", env={"XDG_CONFIG_HOME": mine, "XDG_CONFIG_DIRS": f"{s.dir}/none",
                                                   "XDG_RUNTIME_DIR": here})
        try:
            wait_for(lambda: ran(mine).get("mine/goes") == times, "what is to start")
            time.sleep(0.4)
            assert ran(mine) == {"mine/stays": 1, "mine/goes": times}, ran(mine)
        finally:
            q.close()


SYSTEMCTL = r"""#!/bin/sh
# systemd's manager of a login, as far as scripts/session.sh knows it
shift; cd "$THERE"; echo "$*" >> asked
case "$1" in
show-environment) cat env ;;
unset-environment) shift; for name; do grep -v "^$name=" own > own.new; mv own.new own; done ;;
set-environment) shift; for pair; do grep -v "^${pair%%=*}=" own > own.new; echo "$pair" >> own.new; mv own.new own; done ;;
is-active) grep -qx "$3" active || exit 3 ;;
start) echo "$2" >> active; echo graphical-session.target >> active ;;
stop) grep -vx -e "$2" -e graphical-session.target active > active.new; mv active.new active ;;
esac
# (What was set since goes before what the login came with.)
{ cat own; while IFS= read -r line; do grep -q "^${line%%=*}=" own || printf '%s\n' "$line"; done < login; } > env.new; mv env.new env
"""
TELL = r"""#!/bin/sh
cd "$THERE"
[ "$1" != --systemd ] || shift
for name; do
	case $name in *=*) pair=$name name=${name%%=*} ;; *) pair=$name=$(printenv "$name") ;; esac
	grep -v "^$name=" bus > bus.new; echo "$pair" >> bus.new; mv bus.new bus
	systemctl --user set-environment "$pair" # (the bus hands on what it is told)
done
"""


def test_the_login_is_told(s):
    """scripts/session.sh: what the session bus and systemd start knows the screen, the
    desktop and the way to the programs, and a "graphical session" is there for the
    portals. When qoo ends it all is as it was, and what belongs to another is left alone."""
    there, runtime = f"{s.dir}/there", f"{s.dir}/there/run"
    os.makedirs(runtime)
    for name, text in (("systemctl", SYSTEMCTL), ("dbus-update-activation-environment", TELL)):
        with open(f"{there}/{name}", "w") as f:
            f.write(text)
        os.chmod(f"{there}/{name}", 0o755)
    before = "PATH=/usr/bin\nLANG=C.UTF-8\nXDG_DATA_DIRS=/usr/share\nXDG_SESSION_TYPE=tty\n"
    for name, text in (("login", before), ("env", before), ("own", ""), ("bus", ""), ("active", "")):
        with open(f"{there}/{name}", "w") as f:
            f.write(text)
    path = f"/opt/qoo/bin:{there}:{os.environ['PATH']}"
    env = {"THERE": there, "HOME": there, "XDG_RUNTIME_DIR": runtime, "PATH": path, "QOO_SOCKET": "/run/q.sock",
           "WAYLAND_DISPLAY": "wayland-7", "XDG_DATA_DIRS": "/opt/qoo/share:/usr/share", **NAMES}
    state = f"{runtime}/state"

    def run(*words, check=True, **more):
        return subprocess.run(["sh", f"{ROOT}/scripts/session.sh", *words], env={**env, **more}, check=check,
                              capture_output=True, text=True, timeout=30).returncode == 0

    def told(name):
        return dict(line.split("=", 1) for line in read(f"{there}/{name}").splitlines())

    assert not run("other", check=False)
    run("begin", state)
    want = {k: env[k] for k in ("WAYLAND_DISPLAY", "PATH", "XDG_DATA_DIRS", *NAMES)}
    assert told("bus") == want and told("env") == {**want, "LANG": "C.UTF-8"}, (told("bus"), told("env"))
    assert read(f"{there}/active").split() == ["qoo-session.target", "graphical-session.target"]
    unit = read(f"{runtime}/systemd/user/qoo-session.target")
    assert "BindsTo=graphical-session.target" in unit, unit
    # The portals that die with the screen come with it, once it is known where that is: one
    # that was asked for in vain in between would hold up every app for two minutes.
    assert "Wants=xdg-desktop-portal-gtk.service xdg-desktop-portal-wlr.service\n" in unit, unit
    asked = [line.split()[0] for line in read(f"{there}/asked").splitlines()]
    assert asked[-2:] == ["start", "try-restart"] and "set-environment" in asked, asked
    # (It would be started with that, and put one more pointer on the screen.)
    assert "=!XDG_SESSION_DESKTOP=qoo" in read(f"{runtime}/systemd/user/spice-vdagent.service.d/qoo.conf")
    assert not run("other", check=False), "its own is not another"

    # Another qoo has come since: the end of this one leaves what that one has said.
    run("begin", state + "-2", WAYLAND_DISPLAY="wayland-8")
    run("end", state, "wayland-7")
    assert told("env")["WAYLAND_DISPLAY"] == "wayland-8" and "qoo-session.target" in read(f"{there}/active")
    # Now that one ends, and with it all of this.
    run("end", state + "-2", "wayland-8")
    assert read(f"{there}/env") == before and read(f"{there}/active") == "", told("env")
    bus = told("bus")
    assert (bus["WAYLAND_DISPLAY"], bus["PATH"], bus["XDG_SESSION_TYPE"], bus["XDG_CURRENT_DESKTOP"]) == \
        ("", "/usr/bin", "tty", ""), bus
    assert sorted(os.listdir(runtime)) == ["state", "state-2", "systemd"], os.listdir(runtime)
    assert os.listdir(f"{runtime}/systemd/user") == [], os.listdir(f"{runtime}/systemd/user")

    # Another desktop of the same person: the bus is that one's.
    with open(f"{there}/active", "w") as f:
        f.write("graphical-session.target\n")
    assert run("other")


def test_a_dialog_of_another_program(s):
    """An app names its window, and another program has its dialog belong to that (as the
    desktop's own does for choosing a file): it is there with it, for whoever has the app."""
    ann = s.new_cursor("Ann")
    s.cmd("move", 1, 300, 300)
    s.cmd("move", ann, 1000, 600)
    app = Told(s, ann)
    window = app.new("letters")
    app.do("name", "letters")
    handle = wait_for(lambda: app.heard("named"), "its name")[0].split()[2]
    # (Somebody else moved last, and nobody that qoo knows has started this program.)
    s.cmd("focus", ann, window)
    s.cmd("move", 1, 320, 300)
    desk = Told(s, 1, start=lambda command: subprocess.Popen(command.split(), env=s.env))
    desk.do("new", "which", "-", f"of={handle}", "size=200x100")
    dialog = titled(s, "which")
    assert dialog.get("parent") == window, dialog
    middle = lambda w: (w["x"] + w["width"] / 2, w["y"] + w["height"] / 2)
    assert all(abs(a - b) <= 2 for a, b in zip(middle(dialog), middle(s.windows()[window]))), (dialog, s.windows()[window])
    assert s.cursors()[ann]["focus"] == dialog["id"] and s.cursors()[1]["focus"] != dialog["id"], s.cursors()
    # One that is there already can come to belong to it.
    later = desk.new("later")
    assert "parent" not in s.windows()[later]
    desk.do("of", "later", handle)
    wait_for(lambda: s.windows()[later].get("parent") == window, "the existing window to join its parent")
    # A handle that nobody has: it is a window like any other.
    desk.do("new", "lost")
    desk.do("of", "lost", "no-such-thing")
    wait_for(lambda: desk.heard("alone"), "the unknown handle to be refused")
    assert "parent" not in titled(s, "lost")
    # The app goes, and the dialog of the other program has nothing to belong to.
    os.kill(s.windows()[window]["pid"], 9)
    wait_for(lambda: window not in s.windows(), "the app to go")
    wait_for(lambda: all("parent" not in w for w in s.windows().values()), "nobody's any more")
    s.alive()


def test_when_a_picture_was_on_the_screen(s):
    """What a player asks to keep the sound to it, also while its window is out of sight."""
    app = Told(s, 1)
    window = app.new("film")
    at = []
    for color in ("ff0000", "00ff00", "0000ff"):
        app.do("timed", "film", color)
        at.append(float(wait_for(lambda: app.heard("shown"), "it on the screen")[0].split()[2]))
    assert at == sorted(at) and 0 <= time.monotonic() - at[-1] < 5, at
    s.cmd("minimize", window)
    app.do("timed", "film", "ff0000")
    app.do("timed", "film", "00ff00")
    wait_for(lambda: "never film" in app.said(), "the word that this one was not")
    s.cmd("focus", 1, window)
    s.cmd("shot", "window", window)
    app.do("timed", "film", "0000ff")
    wait_for(lambda: app.heard("shown"), "it on the screen again")
    s.alive()


def test_when_nobody_is_here(s):
    """A chat asks to hear when nobody has done anything for a while. An agent at work, or a
    guest, is not somebody who is here."""
    share, agent = lend(s, "apart=off", "claude")
    s.cmd("move", 1, 300, 300)
    chat = Told(s, 1)
    chat.new("chat")
    chat.do("quiet", 1000)
    chat.listen()
    wait_for(lambda: chat.heard("quiet"), "nobody to be here")
    for n in range(5):
        agent.cmd("move", share["cursor"], 700 + n, 400)
        agent.cmd("key", share["cursor"], "Shift_L")
    time.sleep(0.2)
    assert not chat.heard("back"), "an agent has counted as somebody"
    for act in (("move", 1, 320, 300), ("button", 1, "left"), ("scroll", 1, 1), ("key", 1, "Shift_L")):
        chat.listen()
        s.cmd(*act)
        wait_for(lambda: chat.heard("back"), f"it to hear of {act}")
        wait_for(lambda: chat.heard("quiet"), "nobody to be here again")
    # While they keep at it nobody is away.
    chat.listen()
    s.cmd("move", 1, 330, 300)
    wait_for(lambda: chat.heard("back"), "them to be back")
    chat.listen()
    for n in range(16):
        s.cmd("move", 1, 330 + n, 300)
        time.sleep(0.1)
    assert not chat.heard("quiet", "back"), chat.heard("quiet", "back")
    s.alive()
