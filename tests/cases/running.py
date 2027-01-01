"""What is running here: the list in the bar, and qooctl running."""
import ctypes
import json
import os
import struct
import time

from support import (
    Session, wait_for, panel_item, sheet, sheet_row, person, click_row, right_click, row_in_view, lend,
    middle, refused, Own, shot_image, items, Told, running, stopped,
)


def machine(root, busy=100, idle=900, battery=None, charging=False, network=True):
    """A machine of the test's own: what it says of itself, in a folder."""
    def put(path, text):
        os.makedirs(os.path.dirname(root + path), exist_ok=True)
        with open(root + path, "w") as f:
            f.write(text + "\n")
    put("/proc/stat", f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 {busy} 0 0 {idle} 0 0 0 0 0 0")
    put("/proc/meminfo", "MemTotal:       16777216 kB\nMemFree:          100000 kB\n"
        "MemAvailable:   12582912 kB")
    put("/sys/class/net/lo/carrier", "1")
    put("/sys/class/net/eth0/carrier", "1" if network else "0")
    # (A mouse has a battery too. It is not what the machine runs on.)
    put("/sys/class/power_supply/mouse/type", "Battery")
    put("/sys/class/power_supply/mouse/scope", "Device")
    put("/sys/class/power_supply/mouse/capacity", "20")
    if battery is not None:
        put("/sys/class/power_supply/BAT0/type", "Battery")
        put("/sys/class/power_supply/BAT0/capacity", str(battery))
        put("/sys/class/power_supply/BAT0/status", "Charging" if charging else "Discharging")


def on_machine(s, name, **about):
    """Another qoo, on such a machine."""
    root = os.path.join(s.dir, "machine")
    machine(root, **about)
    return Session(name, env={"QOO_MACHINE_ROOT": root}), root


def shown(s, cursor=1):
    """The list as it reads: [(heading, [(row, what it is called, what is said of it)])]."""
    told, parts = sheet(s, cursor), []
    assert told and told["title"] == "Running", told
    for row in told["rows"]:
        if row["kind"] == "header":
            parts.append((row["label"], []))
        elif row["kind"] == "separator":
            break
        elif row["kind"] == "item":
            parts[-1][1].append((row["id"], row["label"], row["value"]))
    return parts


def test_what_is_running(s):
    """Every window by its desktop, the widgets, agents and people, and a line for the
    machine. A click goes there and a cross closes; two can each have it open."""
    s.cmd("move", 1, 400, 300)
    s.cmd("cursor-name", 1, "Kim")
    a = s.spawn_window(1, "foot -T letter")["id"]
    b = s.spawn_window(1, "foot -T notes")["id"]
    s.cmd("minimize", b)
    s.cmd("desktop", 1, 3)
    c = s.spawn_window(1, "foot -T photos")["id"]
    d = s.spawn_window(1, "foot -T weather")["id"]
    s.cmd("widget", d, "on")
    s.cmd("desktop-name", "HEADLESS-1", 3, "Pictures")
    s.cmd("desktop", 1, 2)
    two = s.new_cursor("Robin")
    share, agent = lend(s, "helper")
    agent.cmd("doing", share["cursor"], "working", text="Reading the notes")
    s.cmd("click", 1, *panel_item(s, "running"))
    robin, helper = person(s, two), person(s, share["cursor"])
    assert shown(s) == [
        ("Desktop 1", [(f"window-{a}", "letter", ""), (f"window-{b}", "notes", "minimized")]),
        ("Pictures", [(f"window-{c}", "photos", "")]),
        ("Widgets", [(f"widget-{d}", "weather", "Pictures")]),
        ("Agents", [(f"person-{helper}", "helper", "Desktop 2  ·  Reading the notes")]),
        ("People", [(f"person-{robin}", "Robin", "Desktop 2  ·  admin")])], shown(s)
    # The same for a program, and what is said of one who asks is there as well.
    told = s.cmd("running")
    assert [(w["id"], w["where"], w["state"]) for w in told["windows"]] == [(a, "Desktop 1", ""),
        (b, "Desktop 1", "minimized"), (c, "Pictures", "")], told
    assert [w["id"] for w in told["widgets"]] == [d]
    assert [(x["name"], x["about"]) for x in told["agents"]] == [("helper", "Desktop 2  ·  Reading the notes")]
    assert {x["person"] for x in told["people"]} == {robin, person(s, 1)} and told == s.cmd("running", 1)

    # Somebody else has theirs, which says whose each is. It keeps up with what there is.
    s.cmd("click", two, *panel_item(s, "running"))
    assert shown(s, two)[:2] == [
        ("Desktop 1", [(f"window-{a}", "letter", "Kim"), (f"window-{b}", "notes", "minimized")]),
        ("Pictures", [(f"window-{c}", "photos", "Kim")])], shown(s, two)
    assert dict(shown(s, two))["People"] == [(f"person-{person(s, 1)}", "Kim", "Desktop 2  ·  admin")]
    assert shown(s)
    s.cmd("send", c, "desktop", 1)
    wait_for(lambda: [h for h, _ in shown(s)][:2] == ["Desktop 1", "Widgets"], "it to move there")
    agent.cmd("doing", share["cursor"], "working", text="Writing an answer")
    wait_for(lambda: "Writing" in sheet_row(s, f"person-{helper}")["value"], "what it does now")
    s.cmd("sheet", two, "close")
    # A cross closes one, with the list still there; another press at that place is for nothing.
    x, y = middle(sheet_row(s, f"window-{a}")["tail"])
    s.cmd("click", 1, x, y)
    s.cmd("click", 1, x, y)
    wait_for(lambda: a not in s.windows(), "it to close")
    wait_for(lambda: shown(s)[0] == ("Desktop 1", [(f"window-{b}", "notes", "minimized"),
                                                   (f"window-{c}", "photos", "")]), "the list to say so")
    # And a click goes to one, wherever and however it is.
    click_row(s, f"window-{b}")
    assert not sheet(s) and s.cursors()[1]["focus"] == b and not s.windows()[b]["minimized"]
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("sheet", 1, "running")
    click_row(s, f"widget-{d}")
    assert not sheet(s) and s.cmd("desktops")["screens"][0]["current"] == 3
    # With the keys: down to it, and Delete is its cross.
    s.cmd("sheet", 1, "running")
    s.cmd("key", 1, "Down")
    told = sheet(s)
    assert told["rows"][told["selected"]]["id"] == f"window-{b}", told
    s.cmd("key", 1, "Down")
    s.cmd("key", 1, "Delete")
    wait_for(lambda: set(s.windows()) == {b, d}, "the other to close")
    s.cmd("key", 1, "Escape")
    assert not sheet(s)
    # What there is to say of somebody is where it always was.
    s.cmd("sheet", 1, "running")
    click_row(s, f"person-{robin}")
    assert sheet(s)["title"] == "Robin"
    s.cmd("sheet", 1, "running")
    click_row(s, "mine")
    assert sheet(s)["kind"] == "mine"
    s.alive()


def test_an_app_that_hangs_in_what_is_running(s):
    """The list says of it that it does not respond. Its cross asks whether to force it to
    quit, in place of the list, and says how much goes with it."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    one, two = app.new("SSD-one"), app.new("SSD-two")
    Told(s, 1, "other").new("SSD-other")
    pid = s.windows()[one]["pid"]
    with stopped(pid):
        s.cmd("focus", 1, one)
        wait_for(lambda: not s.windows()[one]["responding"], "it to be missed")
        s.cmd("move", 1, *panel_item(s, "window", two))
        tip = wait_for(lambda: s.cmd("tips")["cursors"][0]["text"], "what its button in the bar says")
        assert tip.startswith("SSD-two\nNot responding"), tip
        s.cmd("move", 1, 500, 300)
        s.cmd("sheet", 1, "running")
        assert [(label, value) for _, label, value in shown(s)[0][1]] == [
            ("SSD-one", "not responding"), ("SSD-two", "not responding"), ("SSD-other", "")], shown(s)
        assert {w["id"]: w["state"] for w in s.cmd("running")["windows"]}[two] == "not responding"
        s.screenshot("list")
        s.cmd("click", 1, *middle(sheet_row(s, f"window-{two}")["tail"]))
        asks = sheet(s)
        assert asks["title"] == "Told is not responding" and "both windows" in asks["rows"][0]["label"], asks
        time.sleep(0.6)
        click_row(s, "wait")
        assert not sheet(s) and running(pid)
        s.cmd("sheet", 1, "running")
        s.cmd("click", 1, *middle(sheet_row(s, f"window-{two}")["tail"]))
        time.sleep(0.6)
        click_row(s, "force-quit")
        wait_for(lambda: [w["title"] for w in s.windows().values()] == ["SSD-other"], "its windows to go")
        wait_for(lambda: not running(pid), "it to quit")
    s.alive()


test_an_app_that_hangs_in_what_is_running.env = {"QOO_NOT_RESPONDING_MS": "600"}


def test_running_is_for_who_asks(s):
    """Nobody learns from it what they do not see elsewhere: not of a window that is closed
    to them, nor what others have started; and an agent finds itself and no one else."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T letter")["id"]
    b = s.spawn_window(1, "foot -T salaries")["id"]
    s.cmd("spawn", 1, text="exec sleep 600")
    alex = Own(s, "Alex", "1200x760")
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "window", a, "see")
    s.cmd("person", alex.who, "window", b, "nothing")
    s.cmd("spawn", alex.cursor, text="foot -T mine")
    mine = wait_for(lambda: [w for w, x in s.windows().items() if x["title"] == "mine"], "a window of Alex's")[0]
    s.cmd("spawn", alex.cursor, text="exec tail -f /dev/null")
    share, agent = lend(s, "helper")
    agent.cmd("spawn", share["cursor"], text="foot -T work")
    work = wait_for(lambda: [w for w, x in s.windows().items() if x["title"] == "work"], "the agent's window")[0]
    s.cmd("person", person(s, share["cursor"]), "window", b, "nothing")
    names = lambda told: {p: [x.get("title") or x["name"] for x in told[p]] for p in
                          ("windows", "agents", "people", "background")}

    def all_of_it():
        t = names(s.cmd("running", 1))
        return sorted(t["background"]) == ["sleep", "tail"] and t

    everything = wait_for(all_of_it, "sleep and tail to be running")
    assert everything["windows"] == ["letter", "salaries", "mine", "work"], everything

    alex.cmd("click", *alex.item("running"))
    text = json.dumps(sheet(s, alex.cursor))
    assert "salaries" not in text and "sleep" not in text and "tail" in text, text
    row = sheet_row(s, f"window-{a}", alex.cursor)
    assert row["value"] == "view only" and "tail" not in row, row
    assert "tail" in sheet_row(s, f"window-{mine}", alex.cursor)
    told = s.cmd("running", alex.cursor)
    assert "salaries" not in names(told)["windows"] and names(told)["background"] == ["tail"], told
    assert "opened_by" not in next(w for w in told["windows"] if w["id"] == a), told
    # They may not say anything of others from there. When it is closed to them it goes.
    assert not sheet_row(s, f"person-{person(s, 1)}", alex.cursor)["enabled"]
    s.cmd("person", alex.who, "window", a, "nothing")
    wait_for(lambda: "letter" not in json.dumps(sheet(s, alex.cursor)), "it to go from the list")

    told = agent.cmd("running")
    assert [(w["title"], w["state"]) for w in told["windows"]] == [("letter", "view only"),
        ("mine", "view only"), ("work", "")] and names(told)["agents"] == ["helper"], told
    assert not told["people"] and not told["background"] and agent.cmd("running", share["cursor"]) == told
    assert all(refused(agent.raw(f"running {c}")) for c in (1, alex.cursor, "Alex"))
    # Nor do they see it in a picture of the screen, when somebody has it open.
    where = lambda: shot_image(agent.cmd("shot", "cursor", share["cursor"])).convert("RGB")
    s.cmd("sheet", 1, "running")
    box = sheet(s)
    inside = (box["x"] + 4, box["y"] + 4, box["x"] + box["width"] - 4, box["y"] + box["height"] - 4)
    assert len(where().crop(inside).getcolors(4) or []) == 1
    s.alive()


test_running_is_for_who_asks.env = {"QOO_AGENT_APART": "off"}


def test_running_with_many_windows(s):
    """However many there are, it stays on the screen, and what is chosen is in sight."""
    s.cmd("move", 1, 400, 300)
    ids = []
    for n in range(24):
        s.cmd("desktop", 1, 1 + n % 4)
        name = f"number {n}" + " with a name that goes on for longer than there is any room for" * (n % 5 == 0)
        ids.append(s.spawn_window(1, f"foot -T '{name}' -w 300x200")["id"])
    alex = Own(s, "Alex", "390x750@2")
    s.cmd("person", alex.who, "admin", "on")
    for cursor, w, h in ((1, 1600, 900), (alex.cursor, 390, 750)):
        s.cmd("sheet", cursor, "running")
        told = sheet(s, cursor)
        assert 0 <= told["x"] and told["x"] + told["width"] <= w and 34 <= told["y"] and \
            told["y"] + told["height"] <= h, told
        assert [r["id"] for r in told["rows"] if r["id"].startswith("window-")] == \
            [f"window-{i}" for d in range(4) for i in ids[d::4]]
        for _ in range(23):
            s.cmd("key", cursor, "Down")
        told = sheet(s, cursor)
        row = told["rows"][told["selected"]]
        assert row["visible"], row
        assert row_in_view(s, "qooers", cursor)["visible"]
        s.cmd("sheet", cursor, "close")
    s.alive()


def test_ways_to_what_is_running(s):
    """From the bar, its menu, and Apps under each of the names it could have. A phone has it
    among the desktops. (And so are the notifications.)"""
    s.cmd("move", 1, 400, 300)
    s.cmd("click", 1, *panel_item(s, "running"))
    assert sheet(s)["title"] == "Running"
    s.cmd("sheet", 1, "panel", "HEADLESS-1")
    click_row(s, "running")
    assert sheet(s)["title"] == "Running"
    s.cmd("sheet", 1, "panel", "HEADLESS-1")
    click_row(s, "notices")
    assert sheet(s)["title"] == "Notifications"
    s.cmd("sheet", 1, "close")
    for words, title in (("running", "Running"), ("tasks", "Running"), ("activity", "Running"),
                         ("task man", "Running"), ("notif", "Notifications")):
        s.cmd("launcher", 1, "open")
        s.type(1, words)
        told = s.cmd("launcher", 1)["launcher"]
        assert told["results"][0] == title, (words, told)
        s.cmd("key", 1, "Return")
        assert sheet(s)["title"] == title, words
        s.cmd("sheet", 1, "close")
    # (It is found, and not one more thing to look past.)
    s.cmd("launcher", 1, "open")
    told = json.dumps(s.cmd("launcher", 1)["launcher"])
    assert "Running" not in told and "Notifications" not in told, told
    s.cmd("launcher", 1, "close")
    alex = Own(s, "Alex", "390x750")
    assert "running" not in [k for k, _ in items(s, alex.cursor)]
    alex.cmd("click", *alex.item("desktops", 1))
    click_row(s, "running", alex.cursor)
    assert sheet(s, alex.cursor)["title"] == "Running"
    s.alive()


def opened(path):
    """How often a file has been opened since the last time this was asked. (And closed: two
    of the same in a row are told as one.)"""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK)
    assert fd >= 0 and libc.inotify_add_watch(fd, path.encode(), 0x20 | 0x18) >= 0  # (IN_OPEN, IN_CLOSE)

    def count():
        try:
            told = os.read(fd, 65536)
        except BlockingIOError:
            return 0
        return sum(mask & 0x20 != 0 for _, mask, _, _ in struct.iter_unpack("iIII", told))
    return count


def test_the_machine_is_left_alone(s):
    """How busy it is comes of two looks at it. With the list closed nobody looks, and with
    two of them open it is looked at as often as with one."""
    q, root = on_machine(s, "machine", battery=55, charging=True, network=True)
    try:
        two = q.new_cursor()
        looks = opened(root + "/proc/stat")
        time.sleep(2)
        assert looks() == 0
        told = q.cmd("running")["machine"]
        assert told == {"cpu": None, "memory": {"used": 4 * 2 ** 30, "total": 16 * 2 ** 30},
                        "battery": {"level": 55, "charging": True}, "network": True}, told
        machine(root, busy=400, idle=1600, battery=55, charging=True, network=False)
        time.sleep(0.6)
        told = q.cmd("running")["machine"]
        assert told["cpu"] == 0.3 and told["network"] is False, told
        assert looks() == 3  # (once to write it)
        for cursor in (1, two):
            q.cmd("sheet", cursor, "running")
        row = sheet_row(q, "machine")
        assert row["value"] == "Processor 30%  ·  Memory 4.0 of 16.0 GB  ·  Battery 55%, charging  ·  Network off", row
        machine(root, busy=1300, idle=1700, battery=54)
        wait_for(lambda: "Processor 90%" in sheet_row(q, "machine", two)["value"], "it to be looked at again")
        looks()
        time.sleep(4.2)
        assert 1 <= looks() <= 3
        for cursor in (1, two):
            q.cmd("sheet", cursor, "close")
        time.sleep(0.2)
        looks()
        time.sleep(2.5)
        assert looks() == 0
        q.alive()
    finally:
        q.close()


def test_what_runs_without_a_window(s):
    """What is started with qoo is there, and what somebody has started, for as long as it
    goes on and has no window."""
    background = lambda: {x["name"]: x["about"] for x in s.cmd("running")["background"]}
    wait_for(lambda: background() == {"sleep": "starts with qoo"}, "what starts with qoo")
    two = s.new_cursor("Robin")
    s.cmd("spawn", two, text="sh -c 'tail -f /dev/null; true'")
    wait_for(lambda: background() == {"sleep": "starts with qoo", "tail": "Robin"}, "Robin's")
    s.cmd("spawn", 1, text="sh -c 'sleep 1.5; exec foot -T late'")
    s.cmd("sheet", 1, "running")
    wait_for(lambda: ("In the background" in dict(shown(s))) and
             len(dict(shown(s))["In the background"]) == 3, "one that has no window yet")
    wait_for(lambda: "Desktop 1" in dict(shown(s)) and
             len(dict(shown(s))["In the background"]) == 2, "the window that it has now", timeout=10)
    row = next(r for r in sheet(s)["rows"] if r["label"] == "tail")
    assert not row["enabled"] and row["value"] == "Robin", row
    s.alive()


test_what_runs_without_a_window.config = "autostart = sleep 600\n"


def test_a_battery_in_the_bar(s):
    """A machine that runs on one says how full it is, where the monitors are."""
    kinds = lambda of, *cursor: [k for k, _ in items(of, *cursor)]
    assert "battery" not in kinds(s)
    q, root = on_machine(s, "battery", battery=8)
    try:
        assert "battery" in kinds(q)
        at = next(i for i in q.cmd("panel")["items"] if i["kind"] == "battery")
        run = next(i for i in q.cmd("panel")["items"] if i["kind"] == "running")
        assert at["x"] + at["width"] <= run["x"], (at, run)
        red = q.pixel("low", at["x"] + 9, 17)
        assert red[0] > 180 and red[1] < 140, red
        q.cmd("click", 1, at["x"] + 20, 17)
        assert sheet(q)["title"] == "Running" and "Battery 8%" in sheet_row(q, "machine")["value"]
        alex = Own(q, "Alex", "1200x760")
        assert "running" in kinds(q, alex.cursor) and "battery" not in kinds(q, alex.cursor)
        q.alive()
    finally:
        q.close()
