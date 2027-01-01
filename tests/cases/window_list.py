"""The button of the list of windows, what its rows say, Fit and Undo fit."""
import contextlib
import json
import os
import time

from support import (Own, Session, Told, click_row, lend, person, screen_name, sheet, sheet_row, tap, titled,
                     wait_for)


def entry(s, name, app_id):
    """An app that is installed, as Apps and the list of windows know it."""
    folder = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, app_id + ".desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={app_id}\n")


def button(one, kind, which=None):
    """That button of their bar."""
    return wait_for(lambda: next((i for i in one.cmd("panel")["items"]
                                  if i["kind"] == kind and which in (None, i["id"])), None), f"{kind} in the bar")


def says(one, kind, words):
    wait_for(lambda: button(one, kind)["says"] == words, f"the bar to say {words!r}")


def rows(s, one):
    """What the list says of each window: its app, its own title (None: that says no more), how it is."""
    tap(one, "windows")
    told = {r["id"]: (r["label"], r.get("title"), r["value"]) for r in sheet(s, one.cursor)["rows"]}
    s.cmd("sheet", one.cursor, "close")
    return told


def ink(one, item, arrow=0):
    """Where the words of a button begin and end, in points from its sides. (Without the arrow after them.)"""
    d = one.dense = one.now()["dense"]
    part = one.picture().convert("L").crop((item["x"] * d, 12 * d, (item["x"] + item["width"] - arrow) * d,
                                            (item["height"] - 12) * d))
    box = part.point(lambda v: 255 if v > 150 else 0).getbbox()
    return box[0] / d, (part.width - box[2]) / d, (box[2] - box[0]) / d


def test_window_list_names(s):
    """A row says what the app is called in Apps, and under it the window's own title. That is
    never changed, but the app's name at the end of it is not said twice."""
    entry(s, "Notebook", "org.example.notebook")
    alex = Own(s, "Alex", "390x844@2", home=True, touch=True)
    c = alex.cursor
    app = Told(s, c, app_id="org.example.notebook")
    titles = {
        "*Untitled 1 - Notebook": "*Untitled 1", "Plans — Notebook": "Plans", "Plans – Notebook": "Plans",
        "*a - b - Notebook": "*a - b", "Notebook - Notebook": "Notebook", "Café.txt - notebook": "Café.txt",
        "Notebook": None, "notebook": None, "*Notebook": "*Notebook", "Notebook - Plans": "Notebook - Plans",
        "My Notebook": "My Notebook", "Plans: Notebook": "Plans: Notebook", "Plans -Notebook": "Plans -Notebook",
        "Plans - Notebook 2": "Plans - Notebook 2", " - Notebook": " - Notebook",
        "Plans - Notebook - draft": "Plans - Notebook - draft",
    }
    w = app.new("start")
    for title, under in titles.items():
        if title[0] == " ":  # (a word of a command does not begin with a space)
            title = "_" + title[1:]
        app.do("call", "start", title.replace(" ", "_"))
        titled(s, title.replace("_", " "))
        assert rows(s, alex) == {f"window-{w}": ("Notebook", under, "Active")}, title
    # A title may be longer than any row: both its ends are kept, and so is how the window is.
    long = "*" + "é" * 200 + "end - Notebook"
    app.do("call", "start", long.replace(" ", "_"))
    titled(s, long)
    assert rows(s, alex)[f"window-{w}"] == ("Notebook", long[:-len(" - Notebook")], "Active")
    # An app that is not in Apps goes by its id. Terminal is what Apps calls the one it opens.
    other = Told(s, c, app_id="org.example.thing").new("mine")
    term = s.spawn_window(c, "foot")["id"]
    told = rows(s, alex)
    assert told[f"window-{other}"] == ("Thing", "mine", "")
    assert told[f"window-{term}"] == ("Terminal", "foot", "Active"), told
    listed = s.cmd("launcher", c, "open")["launcher"]["results"]
    assert "Terminal" in listed and "Foot" not in listed, listed
    s.cmd("launcher", c, "close")
    # A real editor, with something that is not saved.
    s.cmd("spawn", c, text="mousepad --disable-server")
    pad = titled(s, "Untitled 1 - Mousepad")["id"]
    alex.cmd("focus", pad)
    s.cmd("type", c, text="milk")
    titled(s, "*Untitled 1 - Mousepad")
    assert rows(s, alex)[f"window-{pad}"] == ("Mousepad", "*Untitled 1", "Active")
    s.alive()


def test_window_list_other_terminal(s):
    """Where Terminal opens another program, that one is called Terminal and foot by its own name."""
    path = os.path.join(s.dir, "bin", "kitty")
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(path, 0o755)
    alex = Own(s, "Alex", "390x844", home=True)
    s.cmd("set", "terminal", path)
    foot = s.spawn_window(alex.cursor, "foot -T notes")["id"]
    kitty = Told(s, alex.cursor, app_id="kitty").new("work")
    want = {f"window-{foot}": ("Foot", "notes", ""), f"window-{kitty}": ("Terminal", "work", "Active")}
    assert rows(s, alex) == want
    s.cmd("set", "terminal", "foot")
    told = rows(s, alex)
    assert [told[k][0] for k in want] == ["Terminal", "Kitty"], told


def test_window_list_rows(s):
    """A tap on a row goes to the window, and Actions opens its menu. Each row says how its window
    is. What somebody may not see is not in the list, nor in how many there are."""
    entry(s, "Notebook", "notebook")
    alex = Own(s, "Alex", "390x844@2", touch=True)
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "off")
    app = Told(s, 1, app_id="notebook")
    ids = [app.new(name) for name in ("one", "two", "three", "secret")]
    s.cmd("person", alex.who, "window", ids[2], "see")
    s.cmd("person", alex.who, "window", ids[3], "box")
    alex.cmd("focus", ids[0])
    s.cmd("minimize", ids[1])
    says(alex, "windows", "3 windows")
    tap(alex, "windows")
    told = sheet(s, c)
    assert [(r["id"], r["label"], r["title"], r["value"], r["enabled"], r.get("tail", {}).get("label"))
            for r in told["rows"]] == [
        (f"window-{ids[2]}", "Notebook", "three", "View only", False, None),
        (f"window-{ids[1]}", "Notebook", "two", "Minimized", True, "Actions"),
        (f"window-{ids[0]}", "Notebook", "one", "Active", True, "Actions")], told
    assert told["rows"][told["selected"]]["title"] == "one"
    assert "secret" not in json.dumps([told, alex.cmd("panel")])
    for row in told["rows"]:
        assert row["visible"] and row["height"] >= 44, row
        if row["enabled"]:
            assert row["tail"]["height"] >= 40 and row["tail"]["width"] >= 44, row
    click_row(s, f"window-{ids[1]}", c, "tail")
    assert sheet(s, c)["title"] == "two" and s.cursors()[c]["focus"] == ids[0]
    s.cmd("sheet", c, "close")
    tap(alex, "windows")
    row = sheet_row(s, f"window-{ids[1]}", c)
    alex.cmd("click", row["x"] + 60, row["y"] + row["height"] - 6)  # (on its second line)
    assert not sheet(s, c) and s.cursors()[c]["focus"] == ids[1] and not s.windows()[ids[1]]["minimized"]
    told = rows(s, alex)
    assert (told[f"window-{ids[0]}"][2], told[f"window-{ids[1]}"][2]) == ("", "Active"), told
    # It says so while it is open, too.
    tap(alex, "windows")
    app.do("call", "one", "*one_-_Notebook")
    wait_for(lambda: sheet_row(s, f"window-{ids[0]}", c)["title"] == "*one", "the new title")
    s.cmd("focus", c, ids[0])
    s.cmd("sheet", c, "close")
    # With all but one out of sight for them, the bar calls that by its title, and no other.
    s.cmd("person", alex.who, "window", ids[1], "box")
    s.cmd("person", alex.who, "window", ids[2], "nothing")
    says(alex, "windows", "*one - Notebook")
    s.alive()


def test_window_list_button(s):
    """A single window is called by its title in the bar. Of several it says how many there are.
    The list of a narrow monitor, and that of a wide bar, look like the one on a phone."""
    alex = Own(s, "Alex", "390x844@2", home=True, touch=True)
    c = alex.cursor
    assert "windows" not in [i["kind"] for i in alex.cmd("panel")["items"]]
    app = Told(s, c)
    ids = [app.new("first")]
    says(alex, "windows", "first")
    for n in (2, 3):
        ids.append(app.new(f"number-{n}"))
        says(alex, "windows", f"{n} windows")
    alex.cmd("focus", "none")
    says(alex, "windows", "3 windows")
    for n in (2, 3):
        app.do("drop", f"number-{n}")
    wait_for(lambda: len(s.windows()) == 1, "the others to close")
    alex.cmd("focus", "none")
    says(alex, "windows", "1 window")
    alex.cmd("focus", ids[0])
    says(alex, "windows", "first")

    out = screen_name(s)
    term = [s.spawn_window(1, f"foot -T 'number {n}' -w 300x200")["id"] for n in range(5)]
    s.cmd("output", out, "mode", "500x700")
    bar = lambda by=s: next(i for i in by.cmd("panel")["items"] if i["kind"] == "windows" and i["output"] == out)
    assert bar()["says"] == "5 windows", bar()
    share, agent = lend(s, "claude")  # (one that may not see them is not told how many there are)
    assert "says" not in bar(agent), bar(agent)
    s.cmd("unshare", share["id"])
    for mode, narrow in (("500x700", True), ("700x500", False)):
        s.cmd("output", out, "mode", mode)
        wait_for(lambda: bar()["says"].endswith("windows") == narrow, f"the button at {mode}")
        b = bar()
        s.cmd("click", 1, b["x"] + b["width"] // 2, b["y"] + b["height"] // 2)
        told = sheet(s)["rows"]
        assert [(r["label"], r["title"]) for r in told] == [("Terminal", f"number {n}") for n in range(4, -1, -1)]
        assert all(r["tail"]["label"] == "Actions" and r["height"] >= 44 for r in told), told
        s.cmd("sheet", 1, "close")
    assert [r["id"] for r in told] == [f"window-{w}" for w in reversed(term)]
    s.alive()


@contextlib.contextmanager
def larger_text(by):
    """qoo where all text is that much larger than it asks for."""
    path = os.path.join("/tmp", f"larger-{os.getpid()}.conf")
    with open(path, "w") as f:
        f.write(f"""<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>
<include>/etc/fonts/fonts.conf</include><match target="pattern"><edit name="pixelsize" mode="assign">
<times><name>pixelsize</name><double>{by}</double></times></edit></match></fontconfig>""")
    s = Session("larger-text", env={"FONTCONFIG_FILE": path})
    try:
        yield s
    finally:
        s.proc.terminate()
        s.proc.wait()
        os.unlink(path)


def room_in_the_bar(s, larger=False):
    """Whatever the width and the desktop's name, nothing lies on something else, the words are all
    there, and Fit and Undo fit are one spot."""
    alex = Own(s, "Alex", "844x390@2", home=True, touch=True)
    c = alex.cursor
    out = screen_name(s)

    def three():
        app = Told(s, c)
        return [app.new(name + str(len(s.windows()))) for name in ("one", "two", "three")][-1]
    w = three()

    def bar():
        time.sleep(0.15)  # (the bar is drawn once all else is done)
        told = alex.cmd("panel")["items"]
        boxes = sorted((i["x"], i["x"] + i["width"], i["kind"]) for i in told)
        assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:])), boxes
        assert boxes[0][0] >= 0 and boxes[-1][1] <= width, (width, boxes)
        assert all(b - a >= 40 for a, b, _ in boxes), boxes
        return {i["kind"]: i for i in told}
    whole, said = {}, {}
    for where in ("Home", "1", "Quarterly planning", "infinite", "infinite planning"):
        if where == "1":
            alex.cmd("desktop", 1)
            w = three()
        if where != "Home":
            s.cmd("desktop-name", out, 1, where if "planning" in where else "")
            s.cmd("desktop-infinite", out, 1, "on" if "infinite" in where else "off")
        for width, height in ((844, 390), (390, 844), (360, 740), (320, 640)):
            s.cmd("audience", alex.id, "size", f"{width}x{height}@2")
            alex.cmd("view", "back")
            fit = bar()
            x, y = alex.item("near", w)
            assert fit["near"]["says"] == "Fit"
            alex.cmd("click", x, y)
            undo = bar()
            assert undo["near"]["says"] == "Undo fit" and alex.cmd("view")["near"] == w
            assert {k: (i["x"], i["width"]) for k, i in fit.items()} == \
                {k: (i["x"], i["width"]) for k, i in undo.items()}, (where, width)
            # No word is cut short or reaches the side of its button.
            for kind, arrow in (("near", 0), ("windows", 16)):
                left, right, wide = ink(alex, undo[kind], arrow)
                words = undo[kind]["says"]
                assert left >= 4 and right >= (4 if kind == "near" else 1), (where, width, kind, left, right)
                if words != "3":  # (that one may have a sign before it)
                    assert abs(wide - whole.setdefault(words, wide)) <= 1, (where, width, words, wide, whole)
            said[where, width] = undo["windows"]["says"]
            alex.cmd("click", x, y)
            assert not alex.cmd("view")["near"] and bar()["near"]["says"] == "Fit", (where, width)
    assert all(words in ("3 windows", "3") for words in said.values()), said
    assert all(said[where, width] == "3 windows" for where in ("Home", "1", "Quarterly planning")
               for width in (844, 390)), said
    if not larger:  # The name of the desktop gives way first, and then the word.
        assert said["Home", 320] == said["1", 320] == said["Quarterly planning", 360] == "3 windows", said
        assert said["Quarterly planning", 320] == said["infinite planning", 320] == "3", said
    s.alive()
    return whole["Undo fit"]


def test_room_for_undo_fit(s):
    room_in_the_bar(s)


def test_room_for_undo_fit_in_larger_text(s):
    alex = Own(s, "Alex", "390x844@2", touch=True)
    w = Told(s, alex.cursor).new("one")
    alex.cmd("view", "near", w)
    says(alex, "near", "Undo fit")
    usual = ink(alex, button(alex, "near"))[2]
    with larger_text(1.25) as larger:
        assert room_in_the_bar(larger, True) > 1.2 * usual
