"""The Screens page of Settings: resolution, scale and rotation, and what is kept of them.
(That a screen follows the window of a virtual machine needs such a machine, and is not here.)"""
import os
import time

from support import (
    wait_for, sheet, sheet_row, press, row_in_view, click_row, no_admin, person, Own,
)

OUT = "HEADLESS-1"


def screen(s, name=OUT):
    out = s.outputs()[name]
    return out["mode"]["width"], out["mode"]["height"], out["scale"], out["transform"]


def kept(s, name=OUT):
    return s.cmd("settings")["settings"].get(f"output.{name}")


def asked(s, cursor=1, name=OUT):
    """What it says beside "Keep it", or None if nothing is asked."""
    return next((r["value"] for r in (sheet(s, cursor) or {"rows": []})["rows"]
                 if r["id"] == f"keep-{name}"), None)


def selected(s, cursor=1):
    page = sheet(s, cursor)
    return page["rows"][page["selected"]]["id"] if page["selected"] >= 0 else None


def test_screens_page(s):
    """A resolution, a scale or a rotation is there at once, and goes back by itself unless
    somebody says that it is right. Then it is kept."""
    s.cmd("sheet", 1, "settings", "general")
    click_row(s, "size")
    page = sheet(s)
    assert page["page"] == "screens", page["page"]
    assert sheet_row(s, f"size-{OUT}")["value"] == "1600×900"
    scale = sheet_row(s, f"scale-{OUT}")
    assert (scale["pick"], scale["value"]) == ("100%", "Looks like 1600×900"), scale
    assert asked(s) is None and kept(s) is None
    s.screenshot("page")

    # It says what a scale comes to before that is chosen, and not one that leaves no room.
    cell = next(c for c in scale["cells"] if c["name"] == "150%")
    s.cmd("move", 1, cell["x"] + 5, cell["y"] + 5)
    assert not next(c for c in scale["cells"] if c["name"] == "300%")["enabled"], scale

    # Chosen: the page stays, and asks. The pointer is where the hand is.
    press(s, f"scale-{OUT}", "150%")
    was, now = cell["x"] + cell["width"] // 2, s.cursors()[1]
    assert abs(now["x"] - was / 1.5) < 2, (was, now)
    assert screen(s) == (1600, 900, 1.5, "normal") and kept(s) is None
    assert asked(s) == "It goes back by itself in 10 s", asked(s)
    assert sheet_row(s, f"scale-{OUT}")["value"] == "Looks like 1066×600"
    s.screenshot("asks")
    wait_for(lambda: asked(s) == "It goes back by itself in 8 s", "the seconds to count down")
    press(s, f"keep-{OUT}", "Keep it")
    assert asked(s) is None and screen(s)[2] == 1.5 and kept(s) == "scale 1.5", kept(s)
    with open(os.path.join(s.dir, ".config", "qoo", "settings")) as f:
        assert f"output.{OUT} = scale 1.5" in f.read().splitlines()

    # "Go back", and nobody saying anything.
    press(s, f"turn-{OUT}", "90°")
    assert screen(s) == (1600, 900, 1.5, "90"), screen(s)
    press(s, f"keep-{OUT}", "Go back")
    assert screen(s) == (1600, 900, 1.5, "normal") and asked(s) is None
    press(s, f"scale-{OUT}", "100%")
    assert screen(s)[2] == 1
    began = time.time()
    wait_for(lambda: screen(s)[2] == 1.5, "it to go back by itself", timeout=15)
    assert time.time() - began > 8 and asked(s) is None
    assert kept(s) == "scale 1.5" and sheet(s)["page"] == "screens"

    # Nobody is there to say it any more: Escape, or another page.
    def other_page():
        box = next(p for p in sheet(s)["pages"] if p["id"] == "about")
        s.cmd("click", 1, box["x"] + 20, box["y"] + 10)

    for leave in (lambda: s.cmd("key", 1, "Escape"), other_page,
                  lambda: s.cmd("launcher", 1, "close")):
        s.cmd("sheet", 1, "settings", "screens")
        press(s, f"scale-{OUT}", "100%")
        assert screen(s)[2] == 1
        leave()
        wait_for(lambda: screen(s)[2] == 1.5, "it to go back", timeout=3)
    assert kept(s) == "scale 1.5"

    # A second change while it asks about the first: both of them are kept, or neither.
    s.cmd("sheet", 1, "settings", "screens")
    press(s, f"scale-{OUT}", "125%")
    press(s, f"turn-{OUT}", "180°")
    press(s, f"keep-{OUT}", "Go back")
    assert screen(s) == (1600, 900, 1.5, "normal")
    press(s, f"scale-{OUT}", "100%")
    press(s, f"turn-{OUT}", "180°")
    press(s, f"keep-{OUT}", "Keep it")
    assert screen(s) == (1600, 900, 1, "180") and kept(s) == "scale 1 transform 180", kept(s)

    # Said by a command meanwhile: that is how it is to be, and nothing goes back.
    press(s, f"scale-{OUT}", "125%")
    s.cmd("output", OUT, "scale", "1.75")
    assert asked(s) is None or wait_for(lambda: asked(s) is None, "the question to go", timeout=3)
    time.sleep(1.2)
    assert screen(s)[2] == 1.75 and kept(s) == "scale 1 transform 180"
    # So for a program that sets screens.
    s.cmd("output", OUT, "scale", "1", "transform", "normal")
    press(s, f"scale-{OUT}", "125%")
    s.run("wlr-randr", "--output", OUT, "--scale", "1.5")
    time.sleep(1.2)
    assert screen(s)[2] == 1.5
    s.alive()


def test_screen_sizes(s):
    """The resolutions are a list of their own, with a box for one that is not in it."""
    key = lambda name: s.cmd("key", 1, name)
    s.cmd("sheet", 1, "settings", "screens")
    click_row(s, f"size-{OUT}")
    rows = {r["id"]: r for r in sheet(s)["rows"]}
    assert selected(s) == "size-1600x900" and rows["size-1600x900"]["on"], selected(s)
    assert "size-auto" not in rows  # (it asks for none by itself)
    assert rows["size-1440x900"]["value"] == "16:10" and not rows["size-1440x900"]["on"]
    widths = [int(i.split("-")[1].split("x")[0]) for i in rows if "x" in i and i != "size-typed"]
    assert widths == sorted(widths, reverse=True) and len(widths) > 10, widths
    s.screenshot("sizes")
    # Escape and Left go back to the page, and only then is it closed.
    for back in ("Escape", "Left"):
        key(back)
        assert sheet_row(s, f"scale-{OUT}") and selected(s) == f"size-{OUT}", selected(s)
        key("Return")
        assert selected(s) == "size-1600x900"

    click_row(s, "size-1280x800")
    assert screen(s)[:2] == (1280, 800) and asked(s), asked(s)
    # The keys are at the question, and Enter alone answers nothing.
    assert selected(s) == f"keep-{OUT}"
    key("Return")
    assert asked(s) and kept(s) is None
    key("Right")
    key("Return")
    assert asked(s) is None and kept(s) == "mode 1280x800" and selected(s) == f"size-{OUT}"

    # Typed: what is no size changes nothing and is there to be put right.
    def typed(text):
        click_row(s, "size-typed")
        s.type(1, text)

    key("Return")
    for wrong in ("wide", "1440", "100x100", "9000x900", "1440x900x60"):
        typed(wrong + "\n")
        assert screen(s)[:2] == (1280, 800) and sheet_row(s, "size-typed")["value"] == wrong
        rows = sheet(s)["rows"]
        said = rows[[r["id"] for r in rows].index("size-typed") + 1]
        assert "two numbers" in said["label"] and said["visible"], said
        click_row(s, "size-typed")
        for _ in wrong:
            key("BackSpace")
    # Left half typed it does nothing either.
    typed("1444x90")
    key("Up")
    time.sleep(1.8)
    assert screen(s)[:2] == (1280, 800) and sheet_row(s, "size-typed")["value"] == "1444x90"
    click_row(s, "size-typed")
    for _ in "1444x90":
        key("BackSpace")
    for text, size in (("1366x768", (1366, 768)), ("1111 × 777", (1111, 777)), ("1000 by 700", (1000, 700))):
        if not any(r["id"] == "size-typed" for r in sheet(s)["rows"]):
            click_row(s, f"size-{OUT}")
        typed(text + "\n")
        assert screen(s)[:2] == size and asked(s), (text, screen(s))
        press(s, f"keep-{OUT}", "Keep it")
        assert kept(s) == "mode %dx%d" % size, (text, kept(s))
    # One that is not on the list is on it while it is what the screen has.
    click_row(s, f"size-{OUT}")
    assert sheet_row(s, "size-1000x700")["on"]
    s.alive()


def test_screens_are_kept(s):
    """What was kept in Settings comes over the config file, word by word, and holds for a screen
    that comes back."""
    assert screen(s) == (1280, 720, 1.5, "normal"), screen(s)
    assert screen(s, "HEADLESS-2") == (1440, 900, 1, "90"), screen(s, "HEADLESS-2")
    # One word that cannot be does not take the others with it.
    s.cmd("output-add", "800x600", "Desk")
    assert screen(s, "Desk") == (800, 600, 1.25, "normal"), screen(s, "Desk")
    s.cmd("sheet", 1, "settings", "screens")
    press(s, "scale-Desk", "100%")
    press(s, "keep-Desk", "Keep it")
    assert kept(s, "Desk") == "mode banana scale 1"
    s.cmd("output-remove", "Desk")
    s.cmd("output-add", "800x600", "Desk")
    assert screen(s, "Desk") == (800, 600, 1, "normal")
    # From a script: at once, and only if it can be. Forgotten, the config file counts again.
    s.cmd("set", f"output.{OUT}", text="mode 1024x768 scale 1")
    assert screen(s) == (1024, 768, 1, "normal")
    for wrong in ("mode banana", "scale 40", "wobble"):
        assert not s.q.cmd("set", f"output.{OUT}", text=wrong)["ok"]
    assert kept(s) == "mode 1024x768 scale 1" and screen(s) == (1024, 768, 1, "normal")
    s.cmd("set", f"output.{OUT}")
    assert screen(s)[2] == 2 and kept(s) is None, screen(s)
    # This one has no size of its own to follow.
    assert not s.q.cmd("output", OUT, "mode", "auto")["ok"]
    assert not s.outputs()[OUT]["automatic"] and s.outputs()[OUT]["any_size"]
    s.alive()


test_screens_are_kept.config = (
    f"output {OUT} mode 1280x720 scale 2\nvirtual_screens = 1920x1080\n")
test_screens_are_kept.settings = (
    f"output.{OUT} = scale 1.5\noutput.HEADLESS-2 = mode 1440x900 transform 90\n"
    "output.Desk = mode banana scale 1.25\n")


def test_who_sets_screens(s):
    """Whoever may not change screens has no controls for them, and a screen of one's own says
    that it goes by the browser."""
    robin = s.new_cursor("Robin")
    no_admin(s, robin)
    s.cmd("sheet", robin, "settings", "screens")
    assert sheet(s, robin)["page"] == "qooers" and \
        "screens" not in [p["id"] for p in sheet(s, robin)["pages"]]
    s.cmd("launcher", robin, "close")

    alex = Own(s, "Alex")
    s.cmd("sheet", alex.cursor, "settings", "screens")
    page = sheet(s, alex.cursor)
    assert page["page"] == "screens" and "browser" in " ".join(r["label"] for r in page["rows"])
    assert {r["kind"] for r in page["rows"]} == {"header", "text"}, page["rows"]
    alex.picture().save(s.screenshot("own"))
    # The keys it speaks of are those that they have.
    for style, held in (("mac", "Ctrl+Cmd"), ("default", "Alt")):
        s.cmd("person", alex.who, "shortcuts", style)
        s.cmd("sheet", alex.cursor, "settings", "screens")
        said = " ".join(r["label"] for r in sheet(s, alex.cursor)["rows"])
        assert f"Use {held} and the wheel" in said, said
    # An admin there still sees to those of the computer.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", alex.cursor, "settings", "screens")
    press(s, f"scale-{OUT}", "125%", alex.cursor)
    assert screen(s)[2] == 1.25
    # Another admin who has the page open can answer.
    s.cmd("sheet", 1, "settings", "screens")
    press(s, f"keep-{OUT}", "Keep it")
    assert kept(s) == "scale 1.25" and asked(s, alex.cursor) is None or \
        wait_for(lambda: asked(s, alex.cursor) is None, "the question to go there, too")
    # Whoever was asked is no admin any more, or gone: it goes back.
    press(s, f"scale-{OUT}", "100%", alex.cursor)
    assert screen(s)[2] == 1
    s.cmd("person", alex.who, "admin", "off")
    wait_for(lambda: screen(s)[2] == 1.25, "it to go back", timeout=3)
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", alex.cursor, "settings", "screens")
    press(s, f"scale-{OUT}", "100%", alex.cursor)
    s.cmd("audience", alex.id, "end")
    wait_for(lambda: screen(s)[2] == 1.25, "it to go back", timeout=3)
    # Nobody can answer while it is locked.
    press(s, f"scale-{OUT}", "100%")
    s.cmd("lock")
    wait_for(lambda: screen(s)[2] == 1.25, "it to go back", timeout=3)
    s.alive()


test_who_sets_screens.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_screens_on_a_phone(s):
    """The page and its list where there is little room, upright and sideways."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    for size in ("390x750", "750x330"):
        width, height = map(int, size.split("x"))
        s.cmd("audience", alex.id, "size", size)
        s.cmd("sheet", alex.cursor, "settings", "screens")
        alex.picture().save(s.screenshot(f"page-{size}"))
        press(s, f"scale-{OUT}", "125%", alex.cursor)
        assert screen(s)[2] == 1.25
        row = row_in_view(s, f"keep-{OUT}", alex.cursor)
        assert row["value"].startswith("It goes back"), row
        alex.picture().save(s.screenshot(f"asks-{size}"))
        press(s, f"keep-{OUT}", "Go back", alex.cursor)
        assert screen(s)[2] == 1
        click_row(s, f"size-{OUT}", alex.cursor)
        page = sheet(s, alex.cursor)
        assert page["rows"][page["selected"]]["visible"]
        alex.picture().save(s.screenshot(f"sizes-{size}"))
        for row in page["rows"]:
            assert row["x"] >= page["x"] and row["x"] + row["width"] <= page["x"] + page["width"] <= width, row
        s.cmd("launcher", alex.cursor, "close")
    # The computer's own screen can be that small, too.
    s.cmd("output", OUT, "mode", "720x450")
    s.cmd("sheet", 1, "settings", "screens")
    s.screenshot("small")
    s.alive()


def test_watching_a_screen_change(s):
    """Whoever looks at the screen from elsewhere is told of its new size, and sees all of it."""
    viewer = s.vnc_server(5931)
    viewer.follow()
    assert (viewer.width, viewer.height) == (1600, 900)
    s.cmd("sheet", 1, "settings", "screens")
    click_row(s, f"size-{OUT}")
    click_row(s, "size-1280x800")
    s.cmd("move", 1, 640, 790)

    def there():
        viewer.follow()
        return (viewer.width, viewer.height) == (1280, 800)
    wait_for(there, "the viewer to have the new size")
    at = (795 * 1280 + 1270) * 4  # (its last corner)
    assert any(viewer.seen[at:at + 3]), "a corner of the picture was never sent"
    press(s, f"keep-{OUT}", "Go back")
    wait_for(lambda: viewer.follow() is not None and viewer.width == 1600, "and the old one")
    viewer.close()
    s.alive()


def test_screens_side_by_side(s):
    """A screen that gets larger or smaller takes those along that somebody put beside it."""
    s.cmd("output-add", "1000x700")
    s.cmd("output", OUT, "pos", "0", "0")
    s.cmd("output", "HEADLESS-2", "pos", "1600", "0")
    s.cmd("move", 1, 700, 400)
    s.cmd("sheet", 1, "settings", "screens")
    press(s, f"scale-{OUT}", "125%")
    outs = s.outputs()
    assert (outs[OUT]["width"], outs["HEADLESS-2"]["x"]) == (1280, 1280), outs
    press(s, f"keep-{OUT}", "Go back")
    outs = s.outputs()
    assert (outs[OUT]["width"], outs["HEADLESS-2"]["x"]) == (1600, 1600), outs
    # One that was switched off has nothing to set, but for that.
    s.cmd("output", "HEADLESS-2", "off")
    time.sleep(1.6)
    row = sheet_row(s, "on-HEADLESS-2")
    assert not any(r["id"] == "scale-HEADLESS-2" for r in sheet(s)["rows"]), row
    click_row(s, "on-HEADLESS-2")
    assert s.outputs()["HEADLESS-2"]["enabled"] and sheet_row(s, "scale-HEADLESS-2")
    row_in_view(s, "turn-HEADLESS-2")
    s.screenshot("two")
    assert person(s, 1)
    s.alive()
