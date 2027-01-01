"""Home desktops, invitations and visits."""
import json
import os
import re
import subprocess
import time

from support import (
    wait_for, read, panel_item, sheet, sheet_row, person, press, pick, row_in_view, click_row,
    desktop_names, recent_dot, near, shot_pixel, shot_image, Reopening, delayed_scribble, settled,
    start_carry, ICON, drag_picture, has_icon, drop_carried, look, place, lend, screen_name, Told,
    titled, refused, level, mine_rows, Own, Desk, homes, home_size, wait_for_home_size, tap, ids, where,
    at_desk_pick, at_desk_visit, app_banner, view_of,
)


def test_home_cards_at_the_monitor(s):
    """A seat joining a shared monitor changes the home windows that
    can be named or pictured there. Private admin screens are independent."""
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    app = Told(s, alex.cursor)
    paper = app.new("notebook")
    app.do("spot", "notebook", 0, 0, 300, 200, "22cc22")
    s.cmd("move", 1, 1500, 850)
    s.cmd("sheet", 1, "mine", "all")
    card = mine_rows(s, 1)[f"card-{paper}"]

    def green():
        pixel = shot_pixel(s.cmd("shot", "screen", screen_name(s)),
                           card["x"] + card["width"] // 2, card["y"] + 70)
        return near(pixel, (34, 204, 34), 8)

    wait_for(green, "the live card")
    pat = s.new_cursor("Pat")
    level(s, pat, "admin", "off")
    wait_for(lambda: not mine_rows(s, 1, "card-") and not green(), "the private card to go", timeout=2)
    for cursor in (1, sam.cursor):
        for what in (("mine", "all"), ("qooers", alex.who), ("person", alex.who)):
            s.cmd("sheet", cursor, *what)
            assert ("notebook" in json.dumps(sheet(s, cursor))) == (cursor == sam.cursor), what
            s.cmd("sheet", cursor, "close")
    level(s, pat, "desktop", f"home:{alex.who}", 1, "see")
    s.cmd("sheet", 1, "mine", "all")
    assert f"card-{paper}" in mine_rows(s, 1)
    level(s, pat, "window", paper, "box")
    wait_for(lambda: not mine_rows(s, 1, "card-"), "the window limit to apply", timeout=2)
    level(s, pat, "admin", "on")
    wait_for(lambda: f"card-{paper}" in mine_rows(s, 1), "all admins again", timeout=2)


def test_homes_first_visit(s):
    """The first visit starts at home. Turning a desktop, joining twice and
    coming back leave the other screens where they are."""
    s.cmd("desktop", 1, 2)
    s.new_cursor("Pat")
    s.cmd("share", "new", "Helper")
    s.cmd("audience", "new", "HEADLESS-1", 2, "Bea")
    assert not homes(s)
    alex = Own(s, "Alex", home=True)
    assert alex.told["home"] == alex.who and alex.told["output"] is None
    assert s.cursors()[alex.cursor]["home"] == alex.who
    assert list(homes(s)) == [alex.who] and not s.q.cmd("desktop", 1, "home")["ok"]
    assert [o["name"] for o in s.cmd("outputs")["outputs"]] == ["HEADLESS-1"]
    [screen] = s.cmd("desktops")["screens"]
    assert screen["current"] == 2 and len(screen["names"]) == 4

    again = s.cmd("audience", "new", "screen=800x600", "Alex")
    assert again["joined"] and again["audience"]["id"] == alex.id and again["audience"]["home"] == alex.who
    alex.cmd("desktop", 3)
    assert alex.now()["output"] == "HEADLESS-1" and alex.desktop() == 3
    s.cmd("audience", alex.id, "end")
    back = Own(s, "Alex", home=True)
    assert back.who == alex.who and back.told["output"] == "HEADLESS-1" and back.desktop() == 3
    back.cmd("desktop", "home")
    assert back.now()["home"] == alex.who and s.cursors()[1]["desktop"] == 2
    s.cmd("audience", back.id, "end")
    assert Own(s, "Alex", home=True).told["home"] == alex.who


def test_homes_already_known(s):
    """A person known before this version can visit home and starts where they used to."""
    s.cmd("desktop", 1, 2)
    alex = Own(s, "Alex", home=True)
    assert alex.told["output"] == "HEADLESS-1" and alex.desktop() == 2
    assert set(homes(s, alex.cursor)) == {alex.who}
    alex.cmd("desktop", "home")
    assert alex.now()["home"] == alex.who


test_homes_already_known.settings = "person.1=Alex|all|#102030\n"


def test_homes_lending(s):
    """A cursor lent in a home works there for the whole loan. No home
    turns up on the list of monitors or in a public agent's pictures."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    public = s.spawn_window(1, "foot -T public -w 360x240 -e cat")["id"]
    mine = s.spawn_window(alex.cursor, "foot -T mine -w 360x240 -e cat")["id"]
    other = s.spawn_window(kim.cursor, "foot -T other -w 360x240 -e cat")["id"]
    here = f"home:{alex.who}"
    assert not s.q.cmd("share", 1, f"screen={here}")["ok"]
    assert not s.q.cmd("share", "new", "screen=home:0")["ok"]
    assert not s.q.cmd("shot", "screen", here)["ok"]
    share, agent = lend(s, f"screen={here}", "windows=all", "Helper")
    cid = share["cursor"]
    assert share["screen"] is None and share["home"] == alex.who
    me = agent.cmd("me")
    assert me["cursor"]["live"] and me["cursor"]["home"] == alex.who
    assert me["screen"] is None and "HOME-" not in str(me)
    assert agent.cmd("outputs")["outputs"] == []
    assert agent.cmd("desktops")["screens"] == []
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [mine]
    for kind, which in (("cursor", cid), ("window", mine)):
        shot = agent.cmd("shot", kind, which)
        assert shot["png"] and shot["output"] is None and shot["home"] == alex.who
        assert "HOME-" not in shot["frame"]
    for args in (("shot", "screen", "HEADLESS-1"), ("shot", "window", public),
                 ("shot", "window", other), ("focus", cid, other), ("desktop", cid, 1),
                 ("desktop", cid, "home", kim.who), ("send", mine, "screen", "HEADLESS-1"),
                 ("send", mine, "home", kim.who)):
        assert not agent.cmd(*args)["ok"], args
    for to in ("any", "HEADLESS-1"):
        assert not s.q.cmd("share-screen", share["id"], to)["ok"]

    # Dragging the title never carries it onto the monitor at those coordinates.
    assert agent.cmd("spawn", cid, text="foot -T helper -w 380x240 -e cat")["ok"]
    w = titled(s, "helper")
    assert w["home"] == alex.who and w["output"] is None
    assert agent.cmd("drag", cid, w["x"] + 60, w["y"] + 10, 160, 140)["ok"]
    moved = s.windows()[w["id"]]
    assert (moved["x"], moved["y"], moved["home"]) == (100, 130, alex.who)

    # Even an invitation to everybody does not send ordinary agents there.
    level(s, "everyone", "desktop", here, 1, "all")
    desk, ordinary = lend(s, "windows=all", "Desk")
    assert [w["id"] for w in ordinary.cmd("windows")["windows"]] == [public]
    assert not ordinary.cmd("shot", "window", mine)["ok"]
    assert not ordinary.cmd("desktop", desk["cursor"], "home", alex.who)["ok"]
    assert not ordinary.cmd("send", public, "home", alex.who)["ok"]
    assert not ordinary.cmd("send", public, "screen", here)["ok"]
    assert ordinary.cmd("shot", "screen", "HEADLESS-1")["png"]

    s.cmd("audience", alex.id, "end")
    assert agent.cmd("shot", "cursor", cid)["home"] == alex.who
    s.cmd("person", alex.who, "forget")
    assert agent.cmd("me")["code"] == "ended"
    assert cid not in s.cursors() and ordinary.cmd("me")["ok"]
    s.alive()


def test_homes_full_and_pinned(s):
    """Pins belong to this home, and full screen makes a row only there."""
    one = Own(s, "Alex", "1600x900", home=True)
    pin = s.spawn_window(one.cursor, "foot -T pinned -w 340x220 -e cat")["id"]
    s.cmd("pin", pin, "desktops", "on")
    assert one.spot("pinned")
    one.cmd("desktop", 1)
    assert not one.see()["windows"] and not s.windows()[pin]["visible"]
    one.cmd("desktop", "home")
    assert one.spot("pinned")
    full = s.spawn_window(one.cursor, "foot -T full -w 420x240 -e cat")["id"]
    public = s.cmd("desktops")
    for _ in range(2):
        one.cmd("key", "alt+shift+f")
        wait_for(lambda: s.windows()[full]["fullscreen"], "full screen at home")
        assert one.desktop() == 2 and s.windows()[full]["home"] == one.who
        assert s.cmd("desktops") == public and one.spot("full")
        one.cmd("key", "alt+shift+f")
        wait_for(lambda: one.desktop() == 1, "back to the ordinary row")
        assert one.spot("pinned") and one.spot("full")
    s.cmd("send", full, "screen", "HEADLESS-1")
    assert "home" not in s.windows()[full] and s.windows()[full]["visible"]
    assert not any(w.get("title") == "full" for w in one.see()["windows"])
    s.cmd("send", full, "screen", f"home:{one.who}")
    assert s.windows()[full]["home"] == one.who and one.spot("full")
    s.alive()


def test_homes_size_owner(s):
    """Only the owner's screen sizes the home. A visitor stays and sees it change."""
    alex = Own(s, "Alex", "1280x760", home=True)
    study = f"home:{alex.who}"
    s.cmd("desktop-infinite", study, 1, "off")
    wait_for_home_size(s, alex.who, 1280, 760)
    paper = Told(s, alex.cursor)
    w = paper.new("paper")
    s.cmd("place", w, 180, 160)
    kim = Own(s, "Kim", "1100x640", home=True)
    level(s, kim.cursor, "desktop", study, 1, "see")
    kim.cmd("desktop", "home", alex.who)
    s.cmd("audience", kim.id, "size", "1440x900")
    time.sleep(0.5)
    assert home_size(s, alex.who) == (1280, 760)
    assert kim.spot("paper")
    s.cmd("audience", alex.id, "size", "1920x1080")
    wait_for_home_size(s, alex.who, 1920, 1080)
    assert alex.see()["zoom"] == 1 and kim.see()["zoom"] == 0.75
    assert kim.now()["home"] == alex.who
    paper.do("spot", "paper", 0, 0, 300, 200, "336699", "frame")
    assert kim.pixel(*kim.spot("paper", 100, 100)) == (0x33, 0x66, 0x99)
    s.cmd("audience", alex.id, "end")
    assert kim.spot("paper")
    back = Own(s, "Alex", "1152x720", home=True)
    assert back.now()["home"] == alex.who
    wait_for_home_size(s, alex.who, 1152, 720)
    assert kim.now()["home"] == alex.who and kim.spot("paper")
    back.cmd("desktop", 1)
    s.cmd("audience", back.id, "size", "1366x768")
    back.cmd("desktop", "home")
    wait_for_home_size(s, alex.who, 1366, 768)
    assert back.see()["zoom"] == 1 and kim.spot("paper")


def test_homes_size_restart(s):
    """A phone keeps the usual size, or the one last used on a larger screen."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", "390x750@3", home=True)
        assert home_size(q, alex.who) == (1600, 900)
        q.cmd("audience", alex.id, "size", "1440x800")
        wait_for_home_size(q, alex.who, 1440, 800)
        q.cmd("audience", alex.id, "size", "390x750@3")
        time.sleep(0.5)
        assert home_size(q, alex.who) == (1440, 800)
    with home.session("again") as q:
        who = person(q, "Alex")
        assert home_size(q, who) == (1440, 800)
        phone = Own(q, "Alex", "390x750@3", home=True)
        assert phone.now()["home"] == who and home_size(q, who) == (1440, 800)


def test_homes_size_windows(s):
    """A resize fits the tiles, keeps ordinary windows reachable and respects a move."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    top = s.cmd("panel")["height"]
    app = Told(s, alex.cursor)
    floating, moved, tile, full = (app.new(name) for name in ("paper", "moved", "tile", "full"))
    s.cmd("place", floating, 1550, 800)
    s.cmd("place", moved, 1450, 750)
    s.cmd("tile", tile, "right")

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    original = box(floating)
    for width, height in ((1280, 760), (1366, 768), (1920, 1080)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        wait_for_home_size(s, alex.who, width, height)
        wait_for(lambda: box(tile) == (width // 2, top, width // 2, height - top), "right half")
        x, y, w, h = box(floating)
        assert x < width and top <= y < height and (w, h) == original[2:]
        if width == 1280:
            s.cmd("place", moved, 120, 150)
    assert box(floating) == original and place(s, moved) == (120, 150)
    s.cmd("tile", tile, "max")
    s.cmd("fullscreen", full, "on")
    for width, height in ((1280, 760), (1920, 1080)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        wait_for_home_size(s, alex.who, width, height)
        area = (0, top, width, height - top)
        wait_for(lambda: box(full) == box(tile) == area, "full and maximized below the bar")
        assert alex.see()["zoom"] == 1
    s.cmd("fullscreen", full, "off")
    assert box(floating) == original


def test_homes_size_page(s):
    """A page moves temporarily and returns to its original saved position."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    mark = s.cmd("widget-page", text=f"by={alex.cursor}\npage=study\nwidth=400\nheight=300\n")["mark"]
    w = s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T StudyPage -w 400x300 -e cat")["id"]
    s.cmd("place", w, 1450, 720)
    kept = s.windows()[w]["kept"]
    s.cmd("audience", alex.id, "size", "1280x760")
    wait_for_home_size(s, alex.who, 1280, 760)
    assert place(s, w)[0] < 1280
    s.cmd("audience", alex.id, "size", "1920x1080")
    wait_for_home_size(s, alex.who, 1920, 1080)
    assert place(s, w) == (1450, 720) and s.windows()[w]["kept"] == kept


def test_homes_size_infinite(s):
    """A smaller view of an infinite home leaves distant windows and tiles alone."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    s.cmd("desktop-infinite", f"home:{alex.who}", 1, "on")
    app = Told(s, alex.cursor)
    a, b = app.new("paper"), app.new("tile")
    s.cmd("place", a, 1680, 900)
    s.cmd("tile", b, "right")
    wait_for(lambda: s.windows()[b]["width"] == 960, "tile on the plane")
    before = place(s, a), place(s, b)
    for width, height in ((1280, 760), (1920, 1080)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        wait_for_home_size(s, alex.who, width, height)
        assert (place(s, a), place(s, b)) == before and s.windows()[b]["width"] == 960


def test_homes_size_pixels(s):
    """On a 1920x1080 screen each app pixel fills one pixel of the picture."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    s.cmd("desktop-infinite", f"home:{alex.who}", 1, "off")
    wait_for_home_size(s, alex.who, 1920, 1080)
    app = Told(s, alex.cursor)
    w = app.new("paper")
    s.cmd("place", w, 250, 200)
    alex.cmd("move", 1700, 960)
    app.do("spot", "paper", 60, 60, 9, 9, "000000", "frame")
    app.do("spot", "paper", 64, 64, 1, 1, "ffffff", "frame")
    c = s.windows()[w]["content"]
    x, y = c["x"] + 64, c["y"] + 64
    picture = alex.picture()
    assert picture.size == (1920, 1080) and alex.see()["zoom"] == 1
    assert picture.getpixel((x, y)) == (255, 255, 255)
    assert picture.crop((x - 4, y - 4, x + 5, y + 5)).getbbox() == (4, 4, 5, 5)


def wait_for_app_scale(app, scale, *surfaces):
    """Both Wayland preferences, the second in units of 1/120."""
    def preferred():
        latest = {}
        for line in app.heard("scale", "fractional"):
            kind, name, value = line.split()
            latest[kind, name] = int(value)
        return all(latest.get(("scale", name)) == scale and
                   latest.get(("fractional", name)) == 120 * scale for name in surfaces)

    wait_for(preferred, f"{surfaces} to be asked to draw at {scale}×")


def test_homes_app_scale(s):
    """The sharpest screen looking at a home sets the scale of the whole window."""
    alex = Own(s, "Alex", "1100x640@2", home=True)
    home = f"home:{alex.who}"
    s.cmd("desktop-infinite", home, 1, "off")
    wait_for_home_size(s, alex.who, 1100, 640)
    app = Told(s, alex.cursor)
    app.new("paper")
    wait_for_app_scale(app, 2, "paper")

    # New surfaces need the preference even after the window has settled.
    app.do("part", "page", "paper", 100, 60, 80, 40, "ffffff")
    wait_for_app_scale(app, 2, "page")
    alex.cmd("click", *alex.spot("paper"))
    app.do("menu", "menu", "paper")
    wait_for_app_scale(app, 2, "menu")

    kim = Own(s, "Kim", "1100x640@3", home=True)
    level(s, kim.cursor, "desktop", home, 1, "see")
    app.listen()
    kim.cmd("desktop", "home", alex.who)
    s.cmd("audience", kim.id, "size", "1100x640@2")
    time.sleep(0.45)
    assert not app.heard("scale", "fractional")
    s.cmd("audience", kim.id, "size", "1100x640@3")
    wait_for_app_scale(app, 3, "paper", "page", "menu")

    app.listen()
    s.cmd("audience", kim.id, "end")
    s.cmd("audience", alex.id, "end")
    time.sleep(0.5)
    assert not app.heard("scale", "fractional"), app.heard("scale", "fractional")
    wait_for_app_scale(app, 1, "paper", "page")


def test_app_scale_coordinates(s):
    """A 1× picture and a click keep their places when another viewer needs more detail."""
    alex = Own(s, "Alex", "1100x640", home=True)
    home = f"home:{alex.who}"
    s.cmd("desktop-infinite", home, 1, "off")
    wait_for_home_size(s, alex.who, 1100, 640)
    app = Told(s, alex.cursor)
    w = app.new("letter")
    app.do("spot", "letter", 64, 64, 1, 1, "ffffff", "frame")
    before = s.windows()[w]["content"]
    x, y = before["x"] + 64, before["y"] + 64

    def check():
        assert s.windows()[w]["content"] == before
        alex.cmd("move", 20, 620)
        picture = alex.picture()
        assert picture.size == (1100, 640) and picture.getpixel((x, y)) == (255, 255, 255)
        app.listen()
        alex.cmd("click", x, y)
        wait_for(lambda: "at letter 64 64" in app.heard("at"), "a click at the white pixel")
        return picture.crop((x - 5, y - 5, x + 6, y + 6)).tobytes()

    original = check()
    kim = Own(s, "Kim", "1100x640@2", home=True)
    level(s, kim.cursor, "desktop", home, 1, "see")
    level(s, kim.cursor, "window", w, "box")
    kim.cmd("desktop", "home", alex.who)
    time.sleep(0.55)
    assert not app.heard("scale", "fractional")
    level(s, kim.cursor, "window", w, "see")
    wait_for_app_scale(app, 2, "letter")
    assert check() == original


def test_app_scale_terminal(s):
    """A phone joining does not change the terminal's grid."""
    alex = Own(s, "Alex", "1100x640", home=True)
    window = s.spawn_window(alex.cursor, "foot -w 350x590 -e cat")["id"]
    content = lambda: s.windows()[window]["content"]
    # (It opens higher than there is room for, and is told so at once.)
    wait_for(lambda: content()["y"] + content()["height"] <= 640, "it to fit on that screen")
    before = content()
    s.cmd("audience", alex.id, "size", "1100x640@3")
    time.sleep(0.65)
    assert content() == before


def test_hidden_desktop_app_scale(s):
    """When the monitor turns to the desktop its own scale takes precedence."""
    alex = Own(s, "Alex", "1600x900@2")
    alex.cmd("desktop", 2)
    app = Told(s, alex.cursor)
    app.new("letter")
    wait_for_app_scale(app, 2, "letter")
    app.listen()
    s.cmd("desktop", 1, 2)
    wait_for_app_scale(app, 1, "letter")
    app.listen()
    time.sleep(0.6)
    assert not app.heard("scale", "fractional"), app.heard("scale", "fractional")


def test_homes_change_of_screen(s):
    """Only physical outputs come and go. A visitor can resize, lock and
    disconnect while on somebody else's desktop."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    s.cmd("person", kim.who, "admin", "on")
    kim.cmd("desktop", "home", alex.who)
    w = s.spawn_window(alex.cursor, "foot -T study -w 300x180 -e cat")["id"]
    assert kim.spot("study")
    assert not s.q.cmd("output-add", "1280x720", "HOME-test")["ok"]
    dock = s.cmd("output-add", "1280x720", "DOCK")["name"]
    assert "HOME-" not in s.run("wlr-randr")
    for size in ("390x750", "1280x720"):
        s.cmd("audience", kim.id, "size", size)
        assert kim.spot("study") and kim.now()["home"] == alex.who
    s.cmd("output-remove", dock)
    assert kim.spot("study") and s.windows()[w]["home"] == alex.who
    s.cmd("lock")
    for one in (alex, kim):
        assert not one.see()["windows"] and not one.see()["there"]
    s.type(1, "open sesame\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    assert kim.spot("study")
    s.cmd("audience", kim.id, "end")
    kim = Own(s, "Kim", home=True)
    assert kim.now()["home"] == alex.who and kim.spot("study")
    s.cmd("person", kim.who, "admin", "off")
    assert kim.now().get("home") != alex.who
    assert not any(w.get("title") == "study" for w in kim.see()["windows"])
    assert not s.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
    assert alex.spot("study") and s.windows()[w]["home"] == alex.who
    s.alive()


test_homes_change_of_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_homes_sleep(s):
    """A sleeping monitor does not stop an app at home."""
    one = Own(s, "Alex", "1600x900", home=True)
    app = Told(s, one.cursor)
    app.new("paper")
    one.cmd("move", 1300, 750)
    wait_for(lambda: s.outputs()["HEADLESS-1"].get("sleeping"), "the monitor to sleep")
    app.do("frames", "paper", "993366", 20)
    wait_for(lambda: len(app.heard("painted")) == 20, "frames at home")
    assert one.pixel(*one.spot("paper", 60, 60)) == (0x99, 0x33, 0x66)
    assert s.outputs()["HEADLESS-1"]["sleeping"]


test_homes_sleep.env = {"QOO_TEST_SLEEP_MS": "800"}
test_homes_sleep.settings = "sleep_after=5\n"


def test_homes_twenty(s):
    """Twenty homes, three pictures, still just one monitor."""
    assert len(homes(s)) == 20
    people = [Own(s, f"Person{i}", "800x600", home=True) for i in range(1, 4)]
    for one in people:
        one.cmd("desktop", "home")
        assert one.now()["home"] == one.who and one.picture().size == (800, 600)
        assert list(homes(s, one.cursor)) == [one.who]
    assert list(s.outputs()) == ["HEADLESS-1"] and len(homes(s)) == 20
    for one in people:
        s.cmd("audience", one.id, "end")
    assert len(homes(s)) == 20
    s.alive()


test_homes_twenty.settings = "".join(f"person.{i}=Person{i}|all|#123456\n" for i in range(1, 21))


def test_homes_notifications(s):
    """A message sent at home stays off the monitors, including after a
    move, a new monitor or a disconnected cursor. The owner keeps a copy."""
    alex = Own(s, "Alex", home=True)
    here = f"home:{alex.who}"
    desk, public = lend(s, "windows=all", "Desk")
    loan, helper = lend(s, f"screen={here}", "windows=all", "Helper")

    def corner(agent, share):
        shot = agent.cmd("shot", "cursor", share["cursor"])
        return shot_image(shot).crop((1260, 45, 1580, 105)).tobytes()

    before = corner(public, desk)
    mine = s.cmd("notify", alex.cursor, text="Private")
    s.cmd("notify", loan["cursor"], text="For helper")
    assert not s.notifications() and corner(public, desk) == before
    for agent in (public, helper):
        assert not agent.cmd("notifications")["ok"] and not agent.cmd("notices")["ok"]

    # A live banner at the desk does not appear in the home's shadow.
    home_before = corner(helper, loan)
    shared = s.cmd("notify", 1, text="At the desk")["id"]
    assert [n["id"] for n in s.notifications()] == [shared]
    assert corner(helper, loan) == home_before
    s.cmd("dismiss", shared)
    alex.cmd("desktop", 1)
    alex.cmd("click", *alex.item("clock"))
    rows = [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["id"].startswith("notice-")]
    assert rows == ["Private"], rows
    alex.cmd("sheet", "close")
    s.cmd("audience", alex.id, "end")
    s.cmd("unshare", loan["id"])
    s.cmd("output-add", "1280x720")
    assert not s.notifications()
    s.cmd("dismiss", mine["id"])


def test_homes_notices_from_apps(s):
    """An app still in a home sends its messages there after the sender
    leaves. Losing access closes the list and hides its earlier text."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    app = Told(s, alex.cursor)
    app.new("Workshop")
    here = f"home:{alex.who}"
    level(s, kim.cursor, "desktop", here, 1, "see")
    alex.cmd("desktop", 1)
    app.do("notify", "Workshop", "InWorkshop")
    wait_for(lambda: recent_dot(s, kim), "a private notice for Kim")
    assert not s.notifications()
    kim.cmd("click", *kim.item("clock"))
    assert "InWorkshop" in sheet_row(s, "notice-1", kim.cursor)["label"]
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    wait_for(lambda: not sheet(s, kim.cursor), "the revoked notice to close")
    kim.cmd("click", *kim.item("clock"))
    assert "InWorkshop" not in json.dumps(sheet(s, kim.cursor))
    assert not s.notifications()
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "InWorkshop" not in json.dumps(sheet(s))


test_homes_notices_from_apps.dbus = True


def test_homes_archive(s):
    """After Forget an admin can still recover the window. Nobody inherits it."""
    alex, sam, kim = (Own(s, name, home=True) for name in ("Alex", "Sam", "Kim"))
    s.cmd("person", sam.who, "admin", "on")
    s.cmd("person", "everyone", "desktop", f"home:{alex.who}", 1, "all")
    w = s.spawn_window(alex.cursor, "foot -T retained -w 300x180 -e cat")["id"]
    kim.cmd("desktop", "home", alex.who)
    assert kim.spot("retained")
    s.cmd("audience", alex.id, "end")
    s.cmd("person", alex.who, "forget")
    archived = homes(s, sam.cursor)[0]["archive"]
    assert s.windows()[w]["archive"] == archived and s.windows()[w]["home"] == 0
    assert not kim.see()["windows"] and not homes(s, kim.cursor).get(0)
    new = Own(s, "Alex", home=True)
    assert not new.see()["windows"] and new.who != alex.who
    for one in (new, kim):
        assert not s.q.cmd("desktop", one.cursor, "home", f"archive:{archived}")["ok"]
    sam.cmd("desktop", "home", f"archive:{archived}")
    assert sam.spot("retained") and sam.now()["archive"] == archived
    s.cmd("send", w, "screen", "HEADLESS-1")
    assert s.windows()[w]["visible"] and s.windows()[w]["output"] == "HEADLESS-1"


def test_homes_slow_start(s):
    """The first window belongs to the home it was launched in, even
    if its owner has already moved back to the monitor or disconnected."""
    one = Own(s, "Alex", home=True)
    app = Told(s, one.cursor)
    one.cmd("desktop", 1)
    w = app.new("waiting")
    assert s.windows()[w]["home"] == one.who and not s.windows()[w]["visible"]
    assert one.now()["output"] == "HEADLESS-1"
    one.cmd("desktop", "home")
    assert one.spot("waiting")
    second = Told(s, one.cursor)
    s.cmd("audience", one.id, "end")
    w = second.new("late")
    assert s.windows()[w]["home"] == one.who and not s.windows()[w]["visible"]
    assert Own(s, "Alex", home=True).spot("late")


def test_homes_foreign(s):
    """An external taskbar only receives handles for public windows."""
    one = Own(s, "Alex", home=True)
    w = s.spawn_window(one.cursor, "foot -T HomeOnly -w 300x180 -e cat")["id"]
    s.spawn_window(1, "foot -T PublicTitle -w 300x180 -e cat")
    config, log = (os.path.join(s.dir, name) for name in ("taskbar.json", "protocol.log"))
    with open(config, "w") as f:
        json.dump({"position": "bottom", "modules-center": ["wlr/taskbar"],
                   "wlr/taskbar": {"all-outputs": True, "format": "{title}"}}, f)
    s.cmd("spawn", 1, text=f"WAYLAND_DEBUG=client waybar -c {config} 2>{log}")

    def events():
        return [l for l in read(log).splitlines() if "zwlr_foreign_toplevel_handle_v1" in l]

    wait_for(lambda: any("PublicTitle" in l for l in events()), "a public handle", timeout=15)
    assert not any("HomeOnly" in l for l in events())
    s.cmd("send", w, "screen", "HEADLESS-1")
    wait_for(lambda: any("HomeOnly" in l for l in events()), "a newly published handle")
    s.cmd("send", w, "screen", f"home:{one.who}")
    wait_for(lambda: any(".closed(" in l for l in events()), "the handle to close")


test_homes_foreign.dbus = True


def test_homes_invited_people_stay(s):
    """Making room for new names keeps the home and its invitations together."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    place = f"home:{alex.who}"
    s.cmd("desktop-name", place, 1, text="Study")
    s.cmd("desktop-open", place, 1, kim.cursor, "on")
    kim.cmd("desktop", "home", alex.who)
    for one in (alex, kim):
        s.cmd("audience", one.id, "end")
    for n in range(68):
        s.cmd("person", "new", text=f"New {n}")
    assert person(s, "Alex") == alex.who and person(s, "Kim") == kim.who
    assert Own(s, "Kim", home=True).now()["home"] == alex.who
    assert homes(s)[alex.who]["name"] == "Study"


def test_homes_limit_leaving(s):
    """A window sent out before restart keeps its limit on the monitor."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        alex = Own(q, "Alex", home=True)
        w = home.launch(q, "notebook", alex.cursor)
        level(q, "everyone", "window", w, "see")
        q.cmd("send", w, "screen", "HEADLESS-1")
    with home.session("again") as q:
        kim = Own(q, "Kim")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["output"] == "HEADLESS-1" and w["access"]["everyone"] == "see", w
        assert refused(q.q.cmd("click", kim.cursor, *kim.spot("NOTEBOOK_MARKER")))


def test_homes_limit_arriving(s):
    """A limit follows an app into a closed home, through restart and back out."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        w = home.launch(q, "notebook", alex.cursor)
        level(q, kim.cursor, "window", w, "nothing")
        q.cmd("person", alex.who, "sends", "open")
        q.cmd("send", w, "screen", f"home:{alex.who}")
    with home.session("again") as q:
        home.offer(q, 0)
        kim, alex = Own(q, "Kim"), Own(q, "Alex", home=True)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["home"] == alex.who and w["access"]["people"] == {str(kim.who): "nothing"}, w
        q.cmd("send", w["id"], "screen", "HEADLESS-1")
        assert not kim.see()["windows"]
        level(q, kim.cursor, "window", w["id"], "default")
        assert kim.spot("NOTEBOOK_MARKER")


def test_homes_limit_after_revoke(s):
    """Withdrawing an invitation preserves the window limit, but not a grant."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = (Own(q, name, home=True) for name in ("Alex", "Kim"))
        study = f"home:{alex.who}"
        level(q, kim.cursor, "desktop", study, 1, "all")
        kim.cmd("desktop", "home", alex.who)
        w = home.launch(q, "notebook", alex.cursor)
        level(q, "everyone", "window", w, "see")
        level(q, kim.cursor, "window", w, "all")
        kim.cmd("click", *kim.spot("NOTEBOOK_MARKER"))
        level(q, kim.cursor, "desktop", study, 1, "nothing")
        assert not kim.see()["windows"]
    with home.session("again") as q:
        alex, kim = (Own(q, name, home=True) for name in ("Alex", "Kim"))
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["access"] == {"everyone": "see", "people": {}}, w
        assert refused(q.q.cmd("desktop", kim.cursor, "home", alex.who))
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "all")
        kim.cmd("desktop", "home", alex.who)
        assert refused(q.q.cmd("click", kim.cursor, *kim.spot("NOTEBOOK_MARKER")))


def test_homes_unwatched(s):
    """A home holds frame callbacks until somebody looks at it again."""
    alex = Own(s, "Alex", home=True)
    app = Told(s, alex.cursor)
    app.new("paper")
    alex.cmd("desktop", 1)
    clock = Told(s, 1)
    clock.new("clock")
    app.do("frames", "paper", "993366", 12)
    clock.do("frames", "clock", "336699", 20)
    wait_for(lambda: len(clock.heard("painted")) == 20, "frames on the monitor")
    assert not app.heard("painted")
    alex.cmd("desktop", "home")
    wait_for(lambda: len(app.heard("painted")) == 12, "frames to resume at home")


def test_homes_move_offer(s):
    """An explicit move updates the offer immediately in both directions."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "notebook", alex.cursor)
        place = f"home:{alex.who}"
        q.cmd("send", w, "screen", place)
        private = home.env["QOO_SETTINGS"] + ".homes"
        assert "notebook" in read(private) and "notebook" not in read(home.state)
        q.cmd("send", w, "screen", "HEADLESS-1")
        assert "notebook" not in read(private) and "notebook" in read(home.state)
        q.cmd("send", w, "screen", place)
        assert "notebook" in read(private) and "notebook" not in read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        alex = Own(q, "Alex")
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        assert titled(q, "NOTEBOOK_MARKER")["home"] == alex.who


def test_homes_backdrop(s):
    """The built-in style goes with this home and no other screen."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = (Own(q, name, "1600x900", home=True) for name in ("Alex", "Kim"))
        study = f"home:{alex.who}"
        level(q, kim.cursor, "desktop", study, 1, "see")
        before = alex.pixel(160, 360)
        assert not q.q.cmd("home-backdrop", study, "absent")["ok"]
        q.cmd("home-backdrop", study, "mist")
        after = alex.pixel(160, 360)
        assert after != before and kim.pixel(160, 360) == before
        assert homes(q)[alex.who]["backdrop"] == "mist"
        kim.cmd("desktop", "home", alex.who)
        assert kim.pixel(160, 360) == after
        kim.cmd("desktop", 1)
        assert kim.pixel(160, 360) == before
        assert "mist" not in read(home.env["QOO_SETTINGS"])
    with home.session("again") as q:
        alex = Own(q, "Alex", "1600x900", home=True)
        assert alex.pixel(160, 360) == after
        q.cmd("home-backdrop", f"home:{alex.who}")
        assert alex.pixel(160, 360) == before


def test_homes_admitted_later(s):
    """Waiting, admission, a first visit and being kept out can span restarts."""
    home = Reopening(s)
    with home.session("pending") as q:
        q.cmd("person", "signed", "ts:9", "alex@example.com", "Alex")
        assert not homes(q)
    with home.session("admit") as q:
        who = person(q, "Alex")
        assert not homes(q)
        q.cmd("person", who, "enter", "on")
        assert not homes(q)
    with home.session("first") as q:
        who = person(q, "Alex")
        assert not homes(q)
        a = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert a["home"] == who
        q.cmd("desktop-name", f"home:{who}", 1, text="Studio")
        q.cmd("person", who, "enter", "off")
        assert a["cursor"] not in q.cursors()
    with home.session("again") as q:
        who = person(q, "Alex")
        assert not q.q.cmd("audience", "new", f"person={who}", "screen=800x600")["ok"]
        q.cmd("person", who, "enter", "on")
        a = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert a["home"] == who and homes(q)[who]["name"] == "Studio"


def test_homes_invitation_after_forget(s):
    """An invitation is for one enrollment. A new Kim cannot use the old Kim's place."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "all")
        kim.cmd("desktop", "home", alex.who)
        q.cmd("cursor-name", alex.cursor, text="Alex Two")
        q.cmd("audience", kim.id, "end")
        q.cmd("person", kim.who, "forget")
    with home.session("again") as q:
        alex = Own(q, "Alex Two", home=True)
        kim = Own(q, "Kim", home=True)
        assert set(homes(q, kim.cursor)) == {kim.who}
        assert not q.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
        w = q.spawn_window(alex.cursor, "foot -T private -w 340x220 -e cat")["id"]
        level(q, kim.cursor, "window", w, "all")
        assert not q.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
        assert not kim.see()["windows"]


def test_homes_switches(s):
    """After restart Kim can move and Sam can close. Neither can type."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim, sam = (Own(q, name, home=True) for name in ("Alex", "Kim", "Sam"))
        study = f"home:{alex.who}"
        level(q, "everyone", "desktop", study, 1, "see+move")
        level(q, sam.cursor, "desktop", study, 1, "see+close")
        q.cmd("cursor-name", alex.cursor, text="Alex Two")
        q.cmd("cursor-name", sam.cursor, text="Sam Two")
    with home.session("again") as q:
        alex, kim, sam = (Own(q, name, "1600x900", home=True) for name in ("Alex Two", "Kim", "Sam Two"))
        w = q.spawn_window(alex.cursor, "foot -T paper -w 400x250 -e cat")["id"]
        q.cmd("place", w, 300, 200)
        for one in (kim, sam):
            one.cmd("desktop", "home", alex.who)
            assert not q.q.cmd("click", one.cursor, *one.spot("paper", 100, 100))["ok"]
        for one in (sam, kim):
            x, y = one.spot("paper", 100, 12)
            q.q.cmd("drag", one.cursor, x, y, x + 60, y + 40)
            assert place(q, w) == ((300, 200) if one is sam else (360, 240))
        denied = q.q.cmd("click", kim.cursor, *kim.spot("paper", -18, 14))
        assert denied["code"] == "denied" and w in q.windows()
        sam.cmd("click", *sam.spot("paper", -18, 14))
        wait_for(lambda: w not in q.windows(), "Sam to close the window")


def test_homes_reopen_full_and_pinned(s):
    """Reopening a pin and a full-screen window recreates no public row or offer."""
    home = Reopening(s)
    with home.session("first") as q:
        one = Own(q, "Alex", home=True)
        pin = home.launch(q, "notebook", one.cursor)
        q.cmd("pin", pin, "desktops", "on")
        full = home.launch(q, "scribble", one.cursor)
        q.cmd("fullscreen", full, "on")
        assert q.windows()[full]["desktop"] == 2
    assert not read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        one = Own(q, "Alex", home=True)
        home.offer(q, 2, one.cursor)
        home.back(q, one.cursor)
        pin = titled(q, "NOTEBOOK_MARKER")
        other = titled(q, "SCRIBBLE_MARKER")
        assert pin["every_desktop"] and pin["home"] == other["home"] == one.who
        assert other["desktop"] == 1 and not other["fullscreen"]
        one.cmd("desktop", 1)
        assert not one.see()["windows"]


def test_homes_atomic_save(s):
    """An open reader keeps the old snapshot. Restart after a crash gets the new one."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"] + ".homes"
    with home.session("first", crash=True) as q:
        alex = Own(q, "Alex", home=True)
        study = f"home:{alex.who}"
        q.cmd("desktop-name", study, 1, text="First")
        with open(path) as old:
            q.cmd("desktop-name", study, 1, text="Second")
            assert os.fstat(old.fileno()).st_ino != os.stat(path).st_ino
            assert "First" in old.read() and "Second" in read(path)
            assert os.stat(path).st_mode & 0o777 == 0o600
    with home.session("again", QOO_TEST_HOMES_MS="250", LC_ALL="C") as q:
        who = person(q, "Alex")
        assert homes(q)[who]["name"] == "Second"
        # A direct write fails, then the path is writable again. No other
        # change or orderly shutdown should be needed to put it right.
        os.rename(path, path + ".old")
        os.mkdir(path)
        def rename(name):
            q.cmd("desktop-name", f"home:{who}", 1, text=name)

        rename("Third")
        assert not q.notifications()
        time.sleep(.3)
        rename("Fourth")
        rename("Fifth")
        assert read(q.log.name).count("Could not save homes") == 1
        notes = q.notifications()
        assert [n["summary"] for n in notes] == ["Changes to Homes are not being saved"], notes
        assert notes[0]["body"].lower() == "is a directory", notes
        os.rmdir(path)
        os.rename(path + ".old", path)
        wait_for(lambda: "Fifth" in read(path), "the failed write to be retried", 9)
        rename("Sixth")  # also collects the result of the background retry
        assert read(q.log.name).count("Homes are being saved again") == 1


def test_homes_single_writer(s):
    """While the private store is locked, a second session cannot read or replace it."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"] + ".homes"
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-name", f"home:{alex.who}", 1, text="First")
        good = read(path)
        with home.session("second") as other:
            second = Own(other, "Alex", home=True)
            assert not homes(other)[second.who]["name"]
            other.cmd("desktop-name", f"home:{second.who}", 1, text="Temporary")
        assert read(path) == good
    with home.session("again") as q:
        assert homes(q)[person(q, "Alex")]["name"] == "First"


def test_homes_reserved_records(s):
    """Old public files cannot supply a view or an offer for a reserved connector."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 300, -170)
        home.launch(q, "scribble")
    for path in (home.views, home.state):
        text = read(path)
        assert "HEADLESS-1" in text
        with open(path, "w") as f:
            f.write(text.replace("HEADLESS-1", "HOME-0000000000000001"))
    with home.session("again") as q:
        home.offer(q, 0)
        assert look(q, 1)["x"] == 0
        one = Own(q, "Alex", home=True)
        home.offer(q, 0, one.cursor)
        assert not q.windows()
    assert "HOME-" not in read(home.state) + read(home.views)


def test_homes_widget_page(s):
    """A marked page requested from home arrives on that desktop from its first map."""
    alex, kim = (Own(s, name, home=True) for name in ("Alex", "Kim"))
    mark = s.cmd("widget-page", text=f"by={alex.cursor}\nnear=1\npage=study\nwidth=400\nheight=300\n")["mark"]
    w = s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T StudyPage -w 400x300 -e cat")
    assert w.get("widget") and w["page"] == "study" and w["opened_by"] == alex.who, w
    assert w["output"] is None and w["home"] == alex.who, w
    assert s.cmd("widget-page", "came")["window"] == w["id"]
    assert alex.spot("StudyPage") and not kim.see()["windows"]
    assert not any(w["id"] in row for row in s.cmd("desktops")["screens"][0]["windows"])
    assert not s.q.cmd("shot", "screen", f"home:{alex.who}")["ok"]
    alex.cmd("desktop", 1)
    assert not alex.see()["windows"]
    alex.cmd("desktop", "home")
    assert alex.spot("StudyPage")


def bar(s, one, *kinds):
    """The buttons of those kinds in somebody's bar: kind, number, and whose it is."""
    return [(i["kind"], i["id"], i.get("person")) for i in s.cmd("panel", one.cursor)["items"]
            if i["kind"] in kinds]


def test_homes_in_the_bar(s):
    """Home comes first in the bar, one press away and back. The homes of others are behind
    one button, for those who may go there. The main screen has only that, for an admin."""
    places = ("home", "desktop", "desktops", "homes")
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    four = [("desktop", n, None) for n in (1, 2, 3, 4)]
    assert bar(s, alex, *places) == [("home", 1, alex.who), *four]
    assert bar(s, sam, *places) == [("home", 1, sam.who), *four, ("homes", 0, None)]
    assert {i["kind"] for i in s.cmd("panel", 1)["items"]} & {"home", "homes"} == {"homes"}
    tap(alex, "desktop", 2)
    assert where(s, alex) == (None, 2) and bar(s, alex, *places) == [("home", 1, alex.who), *four]
    tap(alex, "home", 1)
    assert where(s, alex) == (alex.who, 1)

    # An admin has all of them, by name; and then the button says whose it is.
    s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")
    tap(sam, "homes")
    told = {r["id"]: (r["label"], r.get("value")) for r in sheet(s, sam.cursor)["rows"] if r["id"]}
    assert told == {f"home-of-{alex.who}": ("Alex", "1 window"), f"home-of-{kim.who}": ("Kim", "No windows")}, told
    click_row(s, f"home-of-{alex.who}", sam.cursor)
    assert where(s, sam) == (alex.who, 1)
    assert bar(s, sam, *places) == [("home", 1, sam.who), *four, ("homes", 1, alex.who)]
    tap(sam, "homes", 1)  # (the list again)
    click_row(s, f"home-of-{kim.who}", sam.cursor)
    assert where(s, sam) == (kim.who, 1)
    tap(sam, "desktop", 3)
    assert where(s, sam) == (None, 3)

    # Somebody else has the button once they were let in, and loses it with that.
    assert not bar(s, kim, "homes")
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
    assert bar(s, kim, "homes") == [("homes", 0, None)]
    tap(kim, "homes")
    assert ids(s, kim) == [f"home-of-{alex.who}"]
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "default")
    assert not bar(s, kim, "homes")
    wait_for(lambda: not sheet(s, kim.cursor) or not ids(s, kim), "nothing to choose in a list of nothing")
    assert where(s, kim) == (kim.who, 1)
    s.alive()


def test_home_with_only_a_widget(s):
    """A visitor with one visible widget should not be told the desktop is empty."""
    owner, visitor = [Own(s, name, home=True) for name in ("Alex", "testing")]
    widget = Told(s, owner.cursor).new("Clock")
    s.cmd("widget", widget, "on")
    level(s, visitor.cursor, "desktop", f"home:{owner.who}", 1, "see")

    def count():
        tap(visitor, "homes")
        value = sheet_row(s, f"home-of-{owner.who}", visitor.cursor)["value"]
        visitor.cmd("sheet", "close")
        return value
    assert count() == "1 widget  ·  look only"
    admin = Own(s, "Jo", home=True)
    level(s, admin.cursor, "admin", "on")
    admin.cmd("desktop", "home", owner.who)
    admin.cmd("move", *admin.item("homes", 1))
    tip = next(t["text"] for t in s.cmd("tips")["cursors"] if t["id"] == admin.cursor)
    assert "1 widget" in tip and "name it" not in tip, tip
    level(s, visitor.cursor, "window", widget, "nothing")
    assert count() == "No windows  ·  look only"


def test_others_menu_width(s):
    """Long names have room beside their details, or the details go underneath."""
    name = "Team 01 communications and operations"
    team = Own(s, name, home=True)
    for size, width in (("1280x800", 420), ("390x844", 374)):
        visitor = Own(s, "Sam" if width == 420 else "Kim", size, home=True)
        level(s, visitor.cursor, "desktop", f"home:{team.who}", 1, "see")
        if width == 420:
            tap(visitor, "homes")
        else:
            tap(visitor, "desktops", 1)
            click_row(s, "homes", visitor.cursor)
        menu = sheet(s, visitor.cursor)
        assert menu["width"] == width and menu["x"] >= 0, menu
        row = sheet_row(s, f"home-of-{team.who}", visitor.cursor)
        assert row["label"] == name and row["height"] > 40 and row["visible"], row
        click_row(s, row["id"], visitor.cursor)
        assert where(s, visitor) == (team.who, 1)


def test_find_others(s):
    """The search follows the list one may visit. An empty result never opens a desktop."""
    kim = Own(s, "Kim", "390x844", home=True)
    who = [person(s, f"Team {i:02d}") for i in range(1, 11)]
    share = lambda i, allow: level(s, kim.cursor, "desktop", f"home:{who[i]}", 1, "see" if allow else "default")
    for i in range(9):
        share(i, True)
    tap(kim, "desktops", 1)
    click_row(s, "homes", kim.cursor)
    assert "find" not in ids(s, kim)
    share(9, True)
    wait_for(lambda: "find" in ids(s, kim), "the tenth desktop")
    s.type(kim.cursor, "team 09")
    assert ids(s, kim) == ["find", f"home-of-{who[8]}"]
    share(8, False)
    wait_for(lambda: ids(s, kim) == ["find"], "no matches after sharing ends")
    kim.cmd("key", "Return")
    assert where(s, kim) == (kim.who, 1)
    kim.cmd("key", "Escape")
    assert "find" not in ids(s, kim) and len(ids(s, kim)) == 9
    share(8, True)
    click_row(s, "find", kim.cursor)
    s.type(kim.cursor, "10")
    click_row(s, "find", kim.cursor, "tail")
    assert len(ids(s, kim)) == 11
    s.type(kim.cursor, "09")
    kim.cmd("key", "Return")
    assert where(s, kim) == (who[8], 1)


test_find_others.settings = "".join(f"person.{i}=Team {i:02d}|all|#336699\n" for i in range(1, 11))


def test_home_menu_names(s):
    """An existing destination says why Go is unavailable. Another person's
    long name leaves room for the full description of their desktop."""
    name = "Alexandra Chen-Henderson Rodriguez"
    alex = Own(s, name, "390x844", home=True)
    tap(alex, "desktops", 1)
    click_row(s, "this", alex.cursor)
    here = sheet_row(s, "go", alex.cursor)
    assert not here["enabled"] and here["label"] == "You’re here", here
    s.cmd("sheet", 1, "person", alex.who)
    assert f"{name}’s own desktop" in sheet_row(s, "go")["label"]


def test_homes_menu(s):
    """How a home is, is for its owner and admins to say, in its menu; a visitor can only go
    there. Nobody can remove one, or make a second."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    home = lambda: homes(s)[alex.who]
    everything = {"rename", "colour", "infinite", "background"}
    tap(alex, "home", 1, "right")
    told = set(ids(s, alex))
    assert told == everything | {"who-everyone", f"who-{kim.who}"}, told
    assert sheet(s, alex.cursor)["title"] == "Your own desktop"
    pick(s, f"who-{kim.who}", "see", alex.cursor)
    assert set(homes(s, kim.cursor)) == {alex.who, kim.who}
    click_row(s, "background", alex.cursor)
    first = home()["backdrop"]
    assert first
    click_row(s, "background", alex.cursor)
    assert home()["backdrop"] not in (None, first)
    click_row(s, "infinite", alex.cursor)
    assert home()["infinite"]
    tap(alex, "home", 1, "right")
    click_row(s, "rename", alex.cursor)
    s.cmd("type", alex.cursor, text="Study")
    s.cmd("key", alex.cursor, "Return")
    assert home()["name"] == "Study"

    # A visitor: nothing to change, and what it is called is not for them.
    kim.cmd("desktop", "home", alex.who)
    tap(kim, "homes", 1, "right")
    page = sheet(s, kim.cursor)
    assert not set(ids(s, kim)) & (everything | {"add", "remove", "who-everyone"}), page
    assert page["title"] == "Alex’s own desktop" and "Study" not in json.dumps(page)
    s.cmd("key", kim.cursor, "Escape")

    # An admin has it all but the name, which they do not get to read; and nothing of it once
    # they are none, even with the menu open.
    s.cmd("person", kim.who, "admin", "on")
    tap(kim, "homes", 1, "right")
    everything.remove("rename")
    assert everything | {"who-everyone"} <= set(ids(s, kim))
    assert not {"rename", "add", "remove"} & set(ids(s, kim))
    s.cmd("person", kim.who, "admin", "off")
    if "infinite" in ids(s, kim):
        click_row(s, "infinite", kim.cursor)
    assert home()["infinite"] and home()["name"] == "Study"
    tap(kim, "homes", 1, "right")
    assert not set(ids(s, kim)) & everything
    s.cmd("key", kim.cursor, "Escape")

    # Or once nobody is there any more whose it is.
    s.cmd("person", kim.who, "admin", "on")
    s.cmd("audience", alex.id, "end")
    tap(kim, "homes", 1, "right")
    was = home()
    assert "colour" in ids(s, kim)
    s.cmd("person", alex.who, "forget")
    wait_for(lambda: not sheet(s, kim.cursor), "the menu of a home that is nobody's to go")
    tap(kim, "homes", 1, "right")
    assert not set(ids(s, kim)) & (everything | {"who-everyone"}), was
    s.alive()


def test_homes_carry(s):
    """A window goes home and back from its menu, or along with Mod+Ctrl+Shift. That is for
    whoever opened it, whoever's home it is on, and admins: others would lose it."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    s.cmd("person", alex.who, "sends", "open")  # (what others do with it there is told below)
    place = lambda n=w: (s.windows()[n].get("home"), s.windows()[n]["desktop"])

    def menu(one, n=w):
        s.cmd("sheet", one.cursor, "window", n)
        if "move" in ids(s, one):
            click_row(s, "move", one.cursor)
        return {i for i in ids(s, one) if i.startswith(("send-", "out-"))}
    assert place() == (alex.who, 1) and menu(alex) == {"out-1", "out-2", "out-3", "out-4"}
    click_row(s, "out-2", alex.cursor)
    assert place() == (None, 2) and where(s, alex) == (alex.who, 1), "it goes alone"
    alex.cmd("desktop", 2)
    assert "send-home" in menu(alex)
    s.cmd("sheet", alex.cursor, "close")

    # Not somebody else's window, by the menu or by the keys.
    kim.cmd("desktop", 2)
    kim.cmd("click", *kim.spot("notebook"))
    assert s.cursors()[kim.cursor]["focus"] == w
    assert {"send-1", "send-3"} <= menu(kim) and "send-home" not in menu(kim)
    s.cmd("sheet", kim.cursor, "close")
    s.cmd("key", kim.cursor, "alt+ctrl+shift+0")
    assert place() == (None, 2) and where(s, kim) == (None, 2)
    s.cmd("key", kim.cursor, "alt+ctrl+0")
    assert where(s, kim) == (kim.who, 1)

    # Their own: along the row and straight there, with the window or without.
    keys = lambda *names: [s.cmd("key", alex.cursor, "alt+ctrl+" + n) for n in names]
    alex.cmd("click", *alex.spot("notebook"))
    keys("shift+0")
    assert place() == where(s, alex) == (alex.who, 1) and s.cursors()[alex.cursor]["focus"] == w
    keys("Left")
    assert where(s, alex) == (alex.who, 1)
    keys("Right")
    assert where(s, alex) == (None, 1) and place() == (alex.who, 1)
    level(s, alex.cursor, "desktop", screen_name(s), 1, "nothing")
    keys("0", "shift+Right")  # (past the one that is not for them)
    assert place() == where(s, alex) == (None, 2)
    keys("shift+Left")
    assert place() == where(s, alex) == (alex.who, 1)
    keys("3")
    assert where(s, alex) == (None, 3)

    # What a visitor has opened there can be put out by whoever lives there. The visitor
    # takes nothing of theirs along.
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "all")
    kim.cmd("desktop", "home", alex.who)
    v = s.spawn_window(kim.cursor, "foot -T letters -w 300x200 -e cat")["id"]
    assert place(v) == (alex.who, 1) and not menu(kim, w)
    assert {"send-home", "out-2"} <= menu(kim, v)
    s.cmd("sheet", kim.cursor, "close")
    alex.cmd("desktop", "home")
    menu(alex, v)
    click_row(s, "out-3", alex.cursor)
    assert place(v) == (None, 3) and place() == (alex.who, 1)
    # Alex cannot share Kim's window. Go to it takes the whole row.
    alex.cmd("click", 1200 - 100, 145)
    assert where(s, alex) == (None, 3) and not sheet(s, alex.cursor)
    s.alive()


def test_after_a_move_on_a_phone(s):
    """Only the mover can go or share from the card, even after turning the phone."""
    alex = Own(s, "Alex", "390x778@3", home=True)
    kim = Own(s, "Kim", home=True)
    s.cmd("person", kim.who, "admin", "on")
    kim.cmd("desktop", "home", alex.who)
    s.cmd("desktop-name", screen_name(s), 2, text="Project")
    app = Told(s, alex.cursor)
    w = app.new("diary")
    blue = (69, 125, 237)
    shown = lambda width: near(alex.pixel(width - 60, 145), blue, 5)

    def move():
        s.cmd("sheet", alex.cursor, "window", w)
        click_row(s, "move", alex.cursor)
        click_row(s, "out-2", alex.cursor)
        assert where(s, alex) == (alex.who, 1) and s.windows()[w]["desktop"] == 2

    move()
    assert shown(390) and not recent_dot(s, alex) and not s.notifications()
    assert not near(kim.pixel(1200 - 60, 145), blue, 5)
    monitor = shot_image(s.cmd("shot", "screen", screen_name(s)))
    assert not near(monitor.getpixel((monitor.width - 60, 145)), blue, 5)
    s.cmd("audience", alex.id, "size", "844x324@3")
    assert shown(844)
    alex.cmd("click", 844 - 100, 145)
    assert sheet(s, alex.cursor)["window"] == w and "share-back" in mine_rows(s, alex.cursor)
    assert where(s, alex) == (alex.who, 1)
    s.cmd("sheet", alex.cursor, "close")
    assert not shown(844)

    alex.cmd("desktop", 2)
    alex.cmd("click", *alex.spot("diary"))
    s.cmd("key", alex.cursor, "alt+ctrl+shift+0")
    move()
    assert shown(844)
    s.cmd("audience", alex.id, "size", "390x778@3")
    assert shown(390)
    alex.cmd("click", 390 - 275, 145)
    assert where(s, alex) == (None, 2) and s.cursors()[alex.cursor]["focus"] == w
    alex.cmd("desktop", "home")
    assert not shown(390)


def test_after_a_move_goes_away(s):
    """A private move card can be dismissed and never outlives its window or destination."""
    alex = Own(s, "Alex", home=True)
    app = Told(s, alex.cursor)
    shown = lambda: near(alex.pixel(1200 - 60, 145), (69, 125, 237), 5)

    def move(name):
        w = app.new(name)
        s.cmd("sheet", alex.cursor, "window", w)
        click_row(s, "move", alex.cursor)
        click_row(s, "out-2", alex.cursor)
        assert shown()
        return w

    move("one")
    alex.cmd("click", 1200 - 36, 66)
    assert not shown() and where(s, alex) == (alex.who, 1)
    s.cmd("send", move("two"), "desktop", 3)
    wait_for(lambda: not shown(), "the old destination to go", timeout=2)
    move("three")
    app.do("hide", "three")
    wait_for(lambda: not shown(), "the closed window's card to go", timeout=2)
    move("four")
    wait_for(lambda: not shown(), "the card to time out", timeout=13, interval=0.4)
    alex.cmd("click", *alex.item("clock"))
    assert sheet(s, alex.cursor)["title"] == "Notifications"
    assert not any(r["id"].startswith("notice-") for r in sheet(s, alex.cursor)["rows"])


def test_homes_a_grey_box_first(s):
    """What somebody moves out of their Home is a grey box to others until they share it, by
    the menu, by the keys and from Mine. Home again it is as it was; and it can be set."""
    alex = Own(s, "Alex", home=True)
    kim, robin = Own(s, "Kim", home=True), Own(s, "Robin", home=True)
    app = Told(s, alex.cursor)
    w = app.new("diary")
    for one in (kim, robin):
        one.cmd("desktop", 2)
        one.cmd("move", 5, 700)
    blue = (51, 102, 153)
    seen = lambda one: blue in {p[1] for p in one.picture().getcolors(1 << 24)}
    names = lambda one: [n.get("title") for n in one.see()["windows"]]
    said = lambda: s.windows()[w].get("shared")
    told = lambda: [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["kind"] == "text"]
    box = {"everyone": "box", "people": {}}

    # By its menu, which says so.
    s.cmd("sheet", alex.cursor, "window", w)
    click_row(s, "move", alex.cursor)
    assert "People there see a grey box until you share this window." in told(), told()
    click_row(s, "out-2", alex.cursor)
    assert said() == box and s.windows()[w]["desktop"] == 2
    for one in (kim, robin):
        assert not seen(one) and names(one) == [None], names(one)
        assert "diary" not in json.dumps(one.cmd("panel")) and "diary" not in json.dumps(one.cmd("desktops"))
    alex.cmd("desktop", 2)
    assert seen(alex) and names(alex) == ["diary"]

    # Home again it is as before, and out with the keys it is a box again.
    alex.cmd("click", *alex.spot("diary"))
    keys = lambda name: s.cmd("key", alex.cursor, "alt+ctrl+shift+" + name)
    keys("0")
    assert s.windows()[w]["home"] == alex.who and said() is None
    keys("2")
    assert where(s, alex) == (None, 2) and said() == box and not seen(kim)

    # One person may see it: that is said now, and stays when it goes home and out again.
    s.cmd("sheet", alex.cursor, "mine")
    assert mine_rows(s, alex.cursor)[f"card-{w}"]["value"] == "Everyone sees a grey box"
    click_row(s, "share", alex.cursor)
    page = mine_rows(s, alex.cursor)
    assert "stop" not in page and page["share-back"]["label"] == "Share with everyone", page
    click_row(s, f"let-{kim.who}", alex.cursor)
    click_row(s, "pick-see", alex.cursor)
    wait_for(lambda: seen(kim), "Kim to see it")
    assert not seen(robin) and names(robin) == [None]
    s.cmd("sheet", alex.cursor, "close")
    keys("0")
    keys("2")
    assert seen(kim) and not seen(robin)

    # With everybody, in one press.
    level(s, kim.cursor, "shared", w, "default")
    level(s, "everyone", "shared", w, "default")
    keys("0")
    keys("2")
    assert said() == box
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, "share", alex.cursor)
    click_row(s, "share-back", alex.cursor)
    assert said() is None and seen(kim) and seen(robin)
    assert "stop" in mine_rows(s, alex.cursor)

    # Whoever wants it otherwise says so once.
    click_row(s, "tab-gives", alex.cursor)
    assert mine_rows(s, alex.cursor)["sends-box"]["on"] is True
    click_row(s, "sends-box", alex.cursor)
    assert mine_rows(s, alex.cursor)["sends-box"]["on"] is False
    s.cmd("sheet", alex.cursor, "close")
    keys("0")
    assert not seen(kim)
    s.cmd("sheet", alex.cursor, "window", w)
    click_row(s, "move", alex.cursor)
    assert "People there may see or use this window as soon as you move it." in told(), told()
    s.cmd("sheet", alex.cursor, "close")
    keys("2")
    assert said() is None and seen(kim) and seen(robin)
    s.alive()


def test_homes_grey_box_and_dialogs(s):
    """A dialog is shared with the window it belongs to, so neither of them shows anything by
    going out first, or by staying out when the other is home again."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    app = Told(s, alex.cursor)
    w = app.new("diary")
    d = app.new("asks", "diary")
    kim.cmd("desktop", 1)
    out = lambda n: s.cmd("send", n, "screen", screen_name(s))
    home = lambda n: s.cmd("send", n, "screen", f"home:{alex.who}")
    seen = lambda: sorted(str(n.get("title")) for n in kim.see()["windows"])
    assert seen() == []
    s.cmd("sheet", alex.cursor, "window", d)
    click_row(s, "move", alex.cursor)
    assert any("a grey box until" in r["label"] for r in sheet(s, alex.cursor)["rows"])
    s.cmd("sheet", alex.cursor, "close")
    out(d)
    assert seen() == ["None"]
    out(w)
    assert seen() == ["None", "None"]
    home(w)
    assert seen() == ["None"], "its dialog is still there"
    app.do("child", "asks", "-")
    assert seen() == ["None"], "nor does that show it when it is let go"
    app.do("child", "asks", "diary")
    home(d)
    assert seen() == [] and not any(x.get("shared") for x in s.windows().values())

    # And when the dialog is closed out there, its window at home is as before.
    out(d)
    assert s.windows()[w]["shared"]["everyone"] == "box"
    app.do("hide", "asks")
    wait_for(lambda: not s.windows()[w].get("shared"), "the window at home to be as it was")
    d = app.new("again", "diary")

    # What is shared stays shared, and what belongs to it comes along so.
    out(w)
    level(s, "everyone", "shared", w, "default")
    out(d)
    assert seen() == ["again", "diary"]
    s.alive()


def test_homes_grey_box_and_older_windows(s):
    """What was open keeps what it had when somebody changes what they open: nobody has said
    anything of it by that. And what is said of one person is not said of the others."""
    alex, kim, robin = [Own(s, name, home=True) for name in ("Alex", "Kim", "Robin")]
    app = Told(s, alex.cursor)
    out = lambda n: s.cmd("send", n, "screen", screen_name(s))
    back = lambda n: s.cmd("send", n, "screen", f"home:{alex.who}")
    shared = lambda n: s.windows()[n].get("shared")
    seen = lambda one: sorted(str(n.get("title")) for n in one.see()["windows"])
    gives = lambda *how: s.cmd("person", alex.who, "gives", "everyone", *how)
    for one in (kim, robin):
        one.cmd("desktop", 1)
    w = app.new("older")
    gives("see")
    out(w)
    assert shared(w)["everyone"] == "box" and seen(kim) == ["None"]
    gives("nothing")  # (and once more while it is away)
    back(w)
    assert shared(w) is None, "it has what it had, not what is opened today"
    out(w)
    assert shared(w)["everyone"] == "box"
    back(w)

    # What they had said of everybody goes with it. Setting all that is open is not that.
    level(s, "everyone", "shared", w, "see")
    out(w)
    assert shared(w)["everyone"] == "see" and seen(kim) == ["older"]
    back(w)
    gives("default")
    s.cmd("person", alex.who, "gives", "now")
    out(w)
    assert shared(w)["everyone"] == "box"
    back(w)

    # And what they had said of one person.
    level(s, kim.cursor, "shared", w, "see")
    out(w)
    assert shared(w) == {"everyone": "box", "people": {str(kim.who): "see"}}
    assert seen(kim) == ["older"] and seen(robin) == ["None"]
    back(w)
    assert shared(w)["people"] == {str(kim.who): "see"} and shared(w)["everyone"] in (None, "default"), shared(w)

    # The menu and the card say that there is more to it than what most people have.
    def told(n):
        s.cmd("sheet", alex.cursor, "window", n)
        click_row(s, "move", alex.cursor)
        words = [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["kind"] == "text"]
        s.cmd("sheet", alex.cursor, "close")
        return words
    box = "People there see a grey box until you share this window."
    assert told(w) == [box + " Some people have settings of their own."], told(w)
    assert told(app.new("plain")) == [box], told(w)

    # Whom they share all with is no word about this one, but what they keep from somebody is.
    level(s, kim.cursor, "shared", w, "default")
    s.cmd("person", alex.who, "gives", kim.who, "all")
    s.cmd("person", alex.who, "gives", robin.who, "nothing")
    v = app.new("newer")
    out(v)
    assert seen(kim) == ["None"] and seen(robin) == [], (seen(kim), seen(robin))

    # Who shares with one person only has that back in one press as well.
    s.cmd("person", alex.who, "gives", robin.who, "default")
    for usual, marked in (("nothing", "let-0"), ("box", "set-0-box")):
        gives(usual)
        x = app.new("kims-" + usual)
        out(x)
        assert shared(x) == {"everyone": usual, "people": {}}, shared(x)
        s.cmd("sheet", alex.cursor, "mine", x)
        page = mine_rows(s, alex.cursor)
        assert page[marked]["on"] and page[marked]["value"] == usual, page
        assert page["share-back"]["label"] == "Share as usual"
        click_row(s, "share-back", alex.cursor)
        assert shared(x) == {"everyone": usual, "people": {str(kim.who): "all"}}, shared(x)
        s.cmd("sheet", alex.cursor, "close")
    s.alive()


def test_homes_grey_box_reopened(s):
    """What was shared with everybody before a restart is so after it, though it starts at
    Home; and what was a grey box is still one."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        alex = Own(q, "Alex", home=True)
        w = home.launch(q, "notebook", alex.cursor)
        assert q.windows()[w]["home"] == alex.who
        q.cmd("send", w, "screen", "HEADLESS-1")
        assert q.windows()[w]["shared"]["everyone"] == "box"
        level(q, "everyone", "shared", w, "default")
        alex.cmd("desktop", "home")
    with home.session("again", crash=True) as q:
        kim, alex = Own(q, "Kim"), Own(q, "Alex", home=True)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["output"] == "HEADLESS-1" and not w.get("shared") and kim.spot("NOTEBOOK_MARKER")
        q.cmd("send", w["id"], "screen", f"home:{alex.who}")
        q.cmd("person", alex.who, "gives", "everyone", "see")  # (it is older than that)
    with home.session("older", crash=True) as q:
        kim, alex = Own(q, "Kim"), Own(q, "Alex", home=True)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["home"] == alex.who and not w.get("shared"), w
        q.cmd("person", alex.who, "gives", "everyone", "default")
        q.cmd("send", w["id"], "screen", "HEADLESS-1")
        assert q.windows()[w["id"]]["shared"]["everyone"] == "box"
    with home.session("more") as q:
        kim, alex = Own(q, "Kim"), Own(q, "Alex", home=True)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["output"] == "HEADLESS-1" and w["shared"]["everyone"] == "box", w
        q.cmd("send", w["id"], "screen", f"home:{alex.who}")
        assert not q.windows()[w["id"]].get("shared"), "at Home it is as it was, in another run too"
        q.cmd("send", w["id"], "screen", "HEADLESS-1")
        assert [n.get("title") for n in kim.see()["windows"]] == [None]
        q.cmd("sheet", alex.cursor, "mine")
        click_row(q, "share", alex.cursor)
        click_row(q, "share-back", alex.cursor)
        assert kim.spot("NOTEBOOK_MARKER")


def test_homes_grey_box_is_kept(s):
    """Who wants no grey box first is known in another run, also by another name; and nobody
    who keeps what they open to themselves shows more by it."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        sends = lambda who: next(p for p in q.cmd("people")["people"] if p["id"] == who)["sends"]
        assert sends(alex.who) == sends(kim.who) == "box"
        q.cmd("person", alex.who, "sends", "open")
        q.cmd("person", kim.who, "gives", "everyone", "nothing")
        w = q.spawn_window(kim.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
        q.cmd("send", w, "screen", "HEADLESS-1")
        alex.cmd("desktop", q.windows()[w]["desktop"])
        assert q.windows()[w]["shared"]["everyone"] == "nothing" and not alex.see()["windows"]
        q.cmd("cursor-name", alex.cursor, text="Alexis")
    with home.session("again") as q:
        them = {p["name"]: p["sends"] for p in q.cmd("people")["people"]}
        assert them["Alexis"] == "open" and them["Kim"] == "box", them


def test_homes_shared_with_somebody(s):
    """Whoever is let into a home hears of it on their own screen, once, and can go there from
    that; a visitor's menu says what they may do and has the way back."""
    alex, kim, sam = [Own(s, n, home=True) for n in ("Alex", "Kim", "Sam")]
    here = f"home:{alex.who}"
    notes = lambda one: [(r["id"], r["label"].split("\n")[0]) for r in sheet(s, one.cursor)["rows"]
        if r["id"].startswith("notice-")]

    def told(one):
        one.cmd("click", *one.item("clock"))
        rows = notes(one)
        one.cmd("sheet", "close")
        return [label for _, label in rows]
    tap(alex, "home", 1, "right")
    page = sheet(s, alex.cursor)["rows"]
    assert any("Only you and admins" in r["label"] for r in page), page
    assert next(r for r in page if r["id"] == "who-everyone")["value"] == "not shared"
    pick(s, f"who-{kim.who}", "see", alex.cursor)
    assert not any("Only you and admins" in r["label"] for r in sheet(s, alex.cursor)["rows"])
    pick(s, f"who-{kim.who}", "use", alex.cursor)  # (more than before is no news)
    alex.cmd("sheet", "close")
    want = "Alex shares their desktop with you"
    assert told(kim) == [want] and not told(sam) and not told(alex) and not s.notifications()

    # Taken back it is nowhere to be read, and then there is one again and not two.
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    assert not told(kim)
    level(s, "everyone", "desktop", here, 1, "see")
    assert told(sam) == [want]
    level(s, kim.cursor, "desktop", here, 1, "see")
    assert told(kim) == [want]

    # It is the way there, and the menu there the way back.
    kim.cmd("click", *kim.item("clock"))
    click_row(s, notes(kim)[0][0], kim.cursor)
    assert where(s, kim) == (alex.who, 1)
    tap(kim, "homes", 1, "right")
    rows = sheet(s, kim.cursor)["rows"]
    assert any(r["label"] == "Shared with you  ·  Look only" for r in rows), rows
    assert not [r for r in rows if r["id"] == "go"]
    click_row(s, "back", kim.cursor)
    assert where(s, kim) == (kim.who, 1)
    tap(kim, "homes", 0)
    row = next(r for r in sheet(s, kim.cursor)["rows"] if r["id"] == f"home-of-{alex.who}")
    assert row["value"] == "No windows  ·  look only", row
    kim.cmd("sheet", "close")

    # They hear of it also if they may do hardly anything there; and it is the way there.
    level(s, "everyone", "desktop", here, 1, "nothing")
    for little, words in (("box", "No windows  ·  a grey box"), ("open", "No windows")):
        level(s, kim.cursor, "desktop", here, 1, "nothing")
        assert not told(kim)
        level(s, kim.cursor, "desktop", here, 1, little)
        assert told(kim) == [want], little
        tap(kim, "homes", 0)
        assert sheet_row(s, f"home-of-{alex.who}", kim.cursor)["value"] == words
        kim.cmd("sheet", "close")
    kim.cmd("click", *kim.item("clock"))
    click_row(s, notes(kim)[0][0], kim.cursor)
    assert where(s, kim) == (alex.who, 1)
    kim.cmd("desktop", "home")
    level(s, "everyone", "desktop", here, 1, "see")
    level(s, kim.cursor, "desktop", here, 1, "see")

    # A menu that is about it does not outlive that.
    alex.cmd("desktop", "home")
    s.cmd("sheet", kim.cursor, "person", alex.who)
    assert "go" in ids(s, kim)
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    wait_for(lambda: not sheet(s, kim.cursor), "the menu to go with it")
    s.cmd("sheet", kim.cursor, "person", alex.who)
    assert not {"go", "home"} & set(ids(s, kim))
    kim.cmd("sheet", "close")
    level(s, kim.cursor, "desktop", here, 1, "see")

    # Nobody hears of it at the main screen, and an admin could go there anyway.
    s.cmd("person", sam.who, "admin", "on")
    level(s, "everyone", "desktop", here, 1, "nothing")
    level(s, "everyone", "desktop", here, 1, "see")
    assert not s.notifications() and told(sam) in ([], [want])
    s.alive()


def test_home_invitation_on_a_phone(s):
    """The private card visits in one press. Changing the switches replaces its details."""
    owner = Own(s, "Alex", home=True)
    visitor = Own(s, "testing", "390x844", home=True)
    other = Own(s, "Jo", home=True)
    tap(owner, "home", 1, "right")
    row = f"who-{visitor.who}"
    press(s, row, "see", owner.cursor)
    assert recent_dot(s, visitor) and not recent_dot(s, other) and not s.notifications()
    visitor.cmd("click", 190, 80)
    assert where(s, visitor) == (owner.who, 1)
    press(s, row, "open", owner.cursor)
    tap(visitor, "clock")
    assert "See, Open apps" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    visitor.cmd("sheet", "close")
    press(s, row, "see", owner.cursor)
    tap(visitor, "clock")
    assert "\nOpen apps" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    visitor.cmd("sheet", "close")
    press(s, row, "type", owner.cursor)
    tap(visitor, "clock")
    assert "Click & type" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    assert "notice-2" not in ids(s, visitor)
    visitor.cmd("sheet", "close")
    pick(s, row, "nothing", owner.cursor)
    assert where(s, visitor)[0] != owner.who
    tap(visitor, "clock")
    last = sheet_row(s, "notice-1", visitor.cursor)
    assert "Desktop sharing ended" in last["label"] and not last["enabled"], last
    assert "Alex" not in json.dumps(sheet(s, visitor.cursor))
    assert not recent_dot(s, other) and not s.notifications()


def test_home_invitation_behind_welcome(s):
    """An invitation waits behind Welcome back and outlives its banner and a lock."""
    home = Reopening(s)
    with home.session("first") as q:
        visitor = Own(q, "Kim", home=True)
        home.launch(q, "notebook", visitor.cursor)
    with home.session("back", asks=True, QOO_LOCK_PASSWORD="open sesame") as q:
        owner, visitor, other = [Own(q, name, home=True) for name in ("Alex", "Kim", "Jo")]
        c = visitor.cursor
        banner = lambda: app_banner(visitor.picture())
        empty = banner()
        visitor.cmd("move", 80, 500)
        assert sheet(q, c)["title"] == "Welcome back, Kim"
        behind = banner()
        tap(owner, "home", 1, "right")
        press(q, f"who-{visitor.who}", "see", owner.cursor)
        assert recent_dot(q, visitor) and not recent_dot(q, other) and not q.notifications()
        assert home.card(q, c) and banner() == behind
        time.sleep(6.5)  # The six-second banner expires behind the question.
        assert home.card(q, c) and banner() == behind
        pick(q, "answer", "Not now", c)
        assert not sheet(q, c) and not q.windows() and banner() == empty
        assert recent_dot(q, visitor) and where(q, visitor) == (visitor.who, 1)

        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        q.type(1, "open sesame\n")
        assert not q.cmd("locked")["locked"]
        assert banner() == empty and recent_dot(q, visitor)
        assert not recent_dot(q, other) and not q.notifications()
        tap(visitor, "clock")
        note = sheet_row(q, "notice-1", c)
        assert note["enabled"] and "Alex" in note["label"] and "Look only" in note["label"], note
        click_row(q, "notice-1", c)
        assert where(q, visitor) == (owner.who, 1) and not recent_dot(q, visitor)


def test_homes_on_a_phone(s):
    """In a narrow bar the one button is of where they are, with home first in its list."""
    alex = Own(s, "Alex", "390x760", home=True)
    kim = Own(s, "Kim", home=True)
    s.cmd("person", alex.who, "admin", "on")
    places = ("home", "desktop", "desktops", "homes")
    assert bar(s, alex, *places) == [("desktops", 1, alex.who)]
    tap(alex, "desktops", 1)
    rows = ids(s, alex)
    assert rows[:3] == ["home-1", "homes", "desktop-1"], rows
    click_row(s, "desktop-3", alex.cursor)
    assert where(s, alex) == (None, 3) and bar(s, alex, *places) == [("desktops", 3, None)]
    tap(alex, "desktops", 3)
    click_row(s, "homes", alex.cursor)
    click_row(s, f"home-of-{kim.who}", alex.cursor)
    assert where(s, alex) == (kim.who, 1) and bar(s, alex, *places) == [("desktops", 1, kim.who)]
    tap(alex, "desktops", 1)
    rows = ids(s, alex)
    assert rows[:3] == ["home-1", "visit-1", "desktop-1"], rows
    click_row(s, "this", alex.cursor)
    assert sheet(s, alex.cursor)["title"] == "Kim’s own desktop"
    s.cmd("key", alex.cursor, "Escape")
    tap(alex, "desktops", 1)
    click_row(s, "home-1", alex.cursor)
    assert where(s, alex) == (alex.who, 1)
    s.alive()


def test_share_from_an_admins_home(s):
    """An admin starts from a private window. A visitor needs desktop access first."""
    owner, visitor = [Own(s, name, home=True) for name in ("Owner", "testing")]
    level(s, owner.cursor, "admin", "on")
    c = owner.cursor
    w = Told(s, c).new("Notebook")
    s.cmd("sheet", c, "window", w)
    assert f"who-{visitor.who}" not in ids(s, owner)
    click_row(s, "share", c)
    assert {"move", "home-who"} <= mine_rows(s, c).keys()
    click_row(s, "home-who", c)
    pick(s, f"who-{visitor.who}", "see", c)
    owner.cmd("sheet", "close")
    s.cmd("sheet", c, "window", w)
    click_row(s, "share", c)
    assert mine_rows(s, c)[f"let-{visitor.who}"]["value"] == "see"


def test_homes_in_mine(s):
    """Mine has what is at home first. Sharing one of those starts with who may come there;
    then it can still be kept from them, or from one of them."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    robin = Own(s, "Robin", home=True)
    out = s.spawn_window(1, "foot -T public -w 300x200 -e cat")["id"]
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    assert out != w
    s.cmd("sheet", alex.cursor, "mine")
    page = sheet(s, alex.cursor)
    assert [r["label"] for r in page["rows"] if r["kind"] == "header"] == ["Home  ·  1"]
    assert mine_rows(s, alex.cursor)[f"card-{w}"]["value"] == "You and admins"
    click_row(s, "share", alex.cursor)
    assert not {"stop", "share-back", "let-0"} & set(mine_rows(s, alex.cursor))
    click_row(s, "home-who", alex.cursor)
    pick(s, f"who-{kim.who}", "use", alex.cursor)
    s.cmd("key", alex.cursor, "Escape")

    kim.cmd("desktop", "home", alex.who)
    seen = lambda: any(n.get("title") == "notebook" for n in kim.see()["windows"])
    assert seen()
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, "share", alex.cursor)
    page = mine_rows(s, alex.cursor)
    assert f"let-{kim.who}" in page and f"let-{robin.who}" not in page and "let-0" not in page, page
    click_row(s, "stop", alex.cursor)
    assert not seen()
    time.sleep(0.6) # (a second tap on that one does not share it again)
    click_row(s, "share-back", alex.cursor)
    assert seen() and "shared" not in s.windows()[w], s.windows()[w]
    # (For everybody who may come there it is as with any other.)
    level(s, "everyone", "desktop", f"home:{alex.who}", 1, "see")
    page = mine_rows(s, alex.cursor)
    assert {"let-0", f"let-{robin.who}"} <= set(page), page
    s.alive()


def test_homes_stay_unnamed(s):
    """What somebody calls their home, and what qoo calls it itself, is in nobody else's bar,
    menus or lists, also not for an admin. What is open there an admin finds on the main
    screen as well, as long as all who are at that are admins."""
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    s.cmd("desktop-name", f"home:{alex.who}", 1, text="Hideaway")
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    said = {}

    def look(who, what, *words):
        s.cmd("sheet", who, *words)
        said[f"{who}: {what}"] = json.dumps([sheet(s, who), s.cmd("panel", who)], ensure_ascii=False)
        s.cmd("sheet", who, "close")
    for who in (1, sam.cursor):
        look(who, "qooers", "qooers", alex.who)
        look(who, "person", "person", alex.who)
        look(who, "mine", "mine")
    s.cmd("person", sam.who, "admin", "on")
    sam.cmd("desktop", "home", alex.who)
    look(sam.cursor, "window", "window", w)
    look(sam.cursor, "qooers there", "qooers", sam.who)
    look(sam.cursor, "person there", "person", sam.who)
    tap(sam, "homes", 1)
    said["list"] = json.dumps(sheet(s, sam.cursor), ensure_ascii=False)
    s.cmd("sheet", sam.cursor, "close")
    tap(sam, "homes", 1, "right")
    said["menu"] = json.dumps(sheet(s, sam.cursor), ensure_ascii=False)
    s.cmd("sheet", sam.cursor, "close")
    s.cmd("launcher", sam.cursor, "open")
    s.type(sam.cursor, "notebook")
    said["apps"] = json.dumps(sheet(s, sam.cursor), ensure_ascii=False)
    for what, text in said.items():
        assert "Hideaway" not in text and "HOME-" not in text, (what, text)
    assert "Alex’s own desktop" in said["apps"], said["apps"]
    for who in (1, sam.cursor):
        assert "notebook" in said[f"{who}: qooers"] and "notebook" in said[f"{who}: person"], said
    s.cmd("sheet", 1, "mine")
    click_row(s, "tab-all")
    assert "notebook" in json.dumps(sheet(s))
    s.cmd("sheet", 1, "close")

    def found(who=1):
        s.cmd("launcher", who, "open")
        s.type(who, "notebook")
        windows = [(w["title"], w["desktop"]) for w in sheet(s, who)["windows"]]
        s.cmd("launcher", who, "close")
        return windows
    assert found() == [("notebook", "Alex’s own desktop")]
    pat = s.new_cursor("Pat")
    s.cmd("person", person(s, pat), "admin", "off")
    assert found() == [] == found(pat), "somebody who may not go there can read this screen"
    s.alive()


def visiting_gestures(s, how):
    """Only the visitor's picture moves. The keys and horizontal swipe take the same route."""
    owner = Own(s, "Alex", home=True)
    home = f"home:{owner.who}"
    s.cmd("desktop-infinite", home, 1, "on")
    w = s.spawn_window(owner.cursor, "foot -T Letter -w 240x160 -e cat")["id"]
    original = place(s, w)
    if how == "monitor":
        one = Desk(s)
        at_desk_visit(s, one, owner.who)
        inside = one.visit()["id"]
        here = lambda: one.whose()
    else:
        one = Own(s, "Kim", home=True)
        if how == "admin":
            s.cmd("person", one.who, "admin", "on")
        else:
            level(s, one.cursor, "desktop", home, 1, how)
        one.cmd("desktop", "home", owner.who)
        inside = one.cursor
        here = lambda: where(s, one)[0]
    start = look(s, owner.cursor)
    one.cmd("move", 180, 170)
    # Touch and trackpad pinches in a browser arrive as Ctrl plus a wheel step.
    one.cmd("key", "ctrl", "down")
    one.cmd("scroll", -1)
    one.cmd("key", "ctrl", "up")
    was = look(s, inside)["zoom"]
    assert was > 1 and look(s, owner.cursor) == start
    one.cmd("pinch", "begin")
    one.cmd("pinch", "by", .8)
    one.cmd("pinch", "by", 1.25, 12, -4)
    one.cmd("pinch", "end")
    assert abs(look(s, inside)["zoom"] - was * 1.25) < .01
    assert look(s, owner.cursor) == start

    def swipe(dx, dy=0, end="end", fingers=3):
        one.cmd("swipe", "begin", fingers)
        one.cmd("swipe", "by", dx, dy)
        one.cmd("swipe", end)

    swipe(-260, end="cancel")
    swipe(-260, fingers=2)
    swipe(0, -220)
    assert here() == owner.who
    swipe(-260)
    assert here() is None and where(s, one)[1] == 1
    if how != "monitor":
        one.cmd("desktop", "home", owner.who)
        swipe(260)
        assert here() == one.who
        # An end meant for a previous visit cannot take the new picture along.
        one.cmd("desktop", "home", owner.who)
        one.cmd("swipe", "begin")
        one.cmd("swipe", "by", -260, 0)
        one.cmd("desktop", "home")
        one.cmd("swipe", "end")
        assert here() == one.who
    assert look(s, owner.cursor) == start and where(s, owner) == (owner.who, 1)
    assert place(s, w) == original and s.windows()[w]["home"] == owner.who


def test_gestures_visiting_at_the_monitor(s):
    visiting_gestures(s, "monitor")


def test_gestures_visiting_as_admin(s):
    visiting_gestures(s, "admin")


def test_gestures_visiting_to_use(s):
    visiting_gestures(s, "use")


def test_gestures_visiting_to_see(s):
    visiting_gestures(s, "see")
    share, agent = lend(s, "only looking", how="new-view")
    for command in ("swipe", "pinch"):
        assert refused(agent.cmd(command, share["cursor"], "begin"))


def test_visit_from_the_main_screen(s):
    """An admin at the monitor goes to somebody's own desktop there, works in it, and comes
    back: by the bar, by a key, and from its menu."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    out, desk = screen_name(s), Desk(s)
    typed = os.path.join(s.dir, "typed")
    w = s.spawn_window(alex.cursor, f"foot -T notebook -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    v = s.spawn_window(kim.cursor, "foot -T letters -w 420x300 -e cat")["id"]
    mine = s.spawn_window(1, "foot -T mine -w 420x300 -e cat")["id"]
    screens = lambda: s.cmd("desktops")["screens"][0]
    assert s.cursors()[1]["focus"] == mine and desk.visit() is None
    ours = {c["color"] for c in [s.cursors()[1]]}

    at_desk_visit(s, desk, alex.who)
    inside = desk.visit()
    assert (inside["name"], inside["home"], {inside["color"]}) == (s.cursors()[1]["name"], alex.who, ours)
    assert screens()["visit"] == [screens()["current"], alex.who] and screens()["made_for"][-1] == 0
    assert s.cursors()[1]["focus"] is None and s.windows()[mine]["desktop"] == 1
    assert where(s, alex) == (alex.who, 1) and s.cursors()[alex.cursor]["focus"] == w
    assert len(s.cmd("outputs")["outputs"]) == 1

    # Click, type, move: it is their window, and it is seen on their own screen too.
    desk.cmd("move", *desk.spot("notebook"))
    wait_for(lambda: s.cursors()[1]["shape"] == s.cursors()[inside["id"]]["shape"] == "text", "the app's own pointer")
    desk.cmd("button", "left")
    assert s.cursors()[inside["id"]]["focus"] == w
    s.type(1, "from the desk")
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(typed) and open(typed).read() == "from the desk\n", "what was typed")
    was = s.windows()[w]
    x, y = desk.spot("notebook", 200, 14)
    desk.cmd("move", x, y)
    desk.cmd("button", "left", "down")
    desk.cmd("move", x + 120, y - 90)
    desk.cmd("button", "left", "up")
    now = s.windows()[w]
    assert now["x"] > was["x"] + 60 and now["y"] < was["y"] - 40 and now["home"] == alex.who, (was, now)
    assert s.pixel("visit", *desk.spot("notebook", 200, 150)) == (0x24, 0x24, 0x24)

    # What is opened there is there.
    desk.cmd("move", 20, 880)
    desk.cmd("button", "right")
    assert sheet(s, inside["id"]) and not sheet(s)
    s.cmd("key", 1, "Escape")
    assert not sheet(s, inside["id"])
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - {w, v, mine}, "a terminal").pop()
    assert (s.windows()[new]["home"], s.windows()[new]["desktop"]) == (alex.who, 1)
    s.cmd("close", new)

    # And back. (The bar has the desktops for all as well.)
    tap(desk, "desktop", 2)
    wait_for(lambda: desk.visit() is None, "the desktops for all")
    assert screens()["current"] == 2 and len(screens()["names"]) == 4 and "visit" not in screens()
    wait_for(lambda: len(s.cmd("audiences")["audiences"]) == 2, "that picture to go")
    at_desk_visit(s, desk, kim.who)
    at_desk_visit(s, desk, alex.who)  # (from one to the other)
    s.cmd("key", 1, "alt+ctrl+1")
    assert desk.visit() is None and screens()["current"] == 1
    assert s.cursors()[1]["focus"] == mine, "their window is as they left it"
    at_desk_visit(s, desk, alex.who)
    tap(desk, "homes", 1, "right")
    at_desk_pick(s, desk, "back")
    assert desk.visit() is None and screens()["current"] == 1
    # By name, too: where they are.
    tap(desk, "cursor", kim.cursor)
    assert desk.whose() == kim.who
    s.cmd("desktop", 1, "next")
    assert desk.visit() is None and screens()["current"] == 2
    assert s.outputs()[out]["enabled"] and s.cursors()[1]["color"] in ours
    s.alive()


def test_visit_found(s):
    """What is open on somebody's own desktop is found from the main screen: by its name in
    Apps, in *Mine*, and on their page in *Qooers*."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    s.cmd("launcher", 1, "open")
    s.type(1, "noteb")
    s.cmd("key", 1, "Return")
    assert desk.whose() == alex.who and desk.visit()["focus"] == w and not sheet(s)
    s.cmd("key", 1, "alt+ctrl+1")
    s.cmd("sheet", 1, "mine")
    click_row(s, "tab-all")
    click_row(s, f"card-{w}")
    click_row(s, "go")
    wait_for(lambda: desk.whose() == alex.who and desk.visit()["focus"] == w, "it by way of Mine")
    s.cmd("key", 1, "alt+ctrl+1")
    s.cmd("sheet", 1, "qooers", alex.who)
    click_row(s, "go")
    wait_for(lambda: desk.whose() == alex.who, "it by way of Qooers")
    s.cmd("key", 1, "alt+ctrl+1")
    alex.cmd("desktop", 3)
    s.cmd("sheet", 1, "qooers", alex.who)
    click_row(s, "home")
    wait_for(lambda: desk.whose() == alex.who, "their home while they are elsewhere")
    # Out of there with a window, and in with it again, by the keys.
    desk.cmd("click", *desk.spot("notebook"))
    s.cmd("key", 1, "alt+ctrl+shift+2")
    assert desk.visit() is None and s.windows()[w]["desktop"] == 2 and "home" not in s.windows()[w]
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[1]["focus"] == w
    s.alive()


def test_visit_two_at_the_desk(s):
    """Two admins at one monitor share what is on it. Whoever used the mouse last has it in
    hand, what one holds the other does not take, and what they copied stays apart."""
    alex = Own(s, "Alex", home=True)
    pat = s.new_cursor("Pat")
    one, two = Desk(s), Desk(s, pat)
    w = s.spawn_window(alex.cursor, "foot -T paper -w 420x300 -e cat")["id"]
    at_desk_visit(s, one, alex.who)
    inside = one.visit()["id"]
    two.cmd("move", 700, 500)
    assert two.visit() and two.visit()["id"] == inside
    at = lambda: (s.cursors()[inside]["own"]["x"], s.cursors()[inside]["own"]["y"])
    assert at() == (700, 500)
    s.cmd("move", 1, 640, 300)
    assert at() == (640, 300)

    # The one drags, the other only moves their own pointer meanwhile.
    was = s.windows()[w]
    x, y = one.spot("paper", 100, 14)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x + 40, y + 40)
    two.cmd("move", 60, 800)
    two.cmd("button", "left")
    s.cmd("move", 1, x + 100, y + 60)
    s.cmd("button", 1, "left", "up")
    now = s.windows()[w]
    assert abs(now["x"] - was["x"]) > 50 and s.cursors()[inside]["focus"] == w, (was, now)

    # Each has their own clipboard there.
    s.cmd("clip", 1, "set", text="the first")
    s.cmd("clip", pat, "set", text="the second")
    typed = os.path.join(s.dir, "pasted")
    s.cmd("close", w)
    t = s.spawn_window(alex.cursor, f"foot -T notes -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    for who, desk in ((1, one), (pat, two), (1, one)):
        desk.cmd("click", *desk.spot("notes"))
        assert s.cursors()[inside]["focus"] == t
        s.cmd("key", who, "ctrl+shift+v")
        s.cmd("key", who, "Return")
        time.sleep(0.2)
    wait_for(lambda: open(typed).read() == "the first\nthe second\nthe first\n", "what each of them had copied")

    # Either may turn it back, for both; and the first who goes takes it along.
    s.cmd("key", pat, "alt+ctrl+3")
    assert one.visit() is None and two.visit() is None
    at_desk_visit(s, two, alex.who)
    s.cmd("move", 1, 500, 500)
    assert one.whose() == alex.who
    s.cmd("cursor-remove", pat)
    wait_for(lambda: one.visit() is None, "the desktops for all")
    assert len(s.cmd("desktops")["screens"][0]["names"]) == 4
    s.alive()


def test_visit_clipboard(s):
    """What is copied in somebody's own desktop at the monitor is there afterwards, and what
    was copied before can be pasted there."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    typed = os.path.join(s.dir, "typed")
    s.spawn_window(alex.cursor, f"foot -T notes -w 420x300 -e sh -c 'echo treasure; cat > {typed}'")
    s.cmd("clip", 1, "set", text="brought along")
    at_desk_visit(s, desk, alex.who)
    desk.cmd("click", *desk.spot("notes"))
    s.cmd("key", 1, "ctrl+shift+v")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(typed).read() == "brought along\n", "the paste")
    x, y = desk.spot("notes", 20, 44)  # (on its first line, below the title bar)
    desk.cmd("click", x, y, "left", 2)
    s.cmd("key", 1, "ctrl+shift+c")
    # (Asked for while it is being replaced, the one from before is gone.)
    wait_for(lambda: s.q.cmd("clip", 1).get("text") == "treasure", "what was copied")
    s.cmd("key", 1, "alt+ctrl+1")
    assert desk.visit() is None
    assert s.cmd("clip", 1)["text"] == "treasure"
    assert s.q.cmd("clip", alex.cursor).get("text") != "treasure"
    s.alive()


def test_visit_leaves_others_alone(s):
    """Meanwhile the desktop that the monitor showed goes on: an agent there works on and has
    pictures of that. Nobody but an admin gets to see what is on the monitor."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim")
    desk, out = Desk(s), screen_name(s)
    s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    typed = os.path.join(s.dir, "typed")
    a = s.terminal(cid, typed)["id"]
    notes = os.path.join(s.dir, "notes")
    pinned = s.terminal(1, notes)["id"]
    s.cmd("pin", pinned, "desktops", "on")
    kim.cmd("desktop", 1)
    at_desk_visit(s, desk, alex.who)
    assert s.cursors()[cid]["desktop"] == 1 and where(s, kim) == (None, 1)
    agent.cmd("focus", cid, a)
    agent.raw(f"type {cid} still here\\n")
    wait_for(lambda: open(typed).read() == "still here\n", "what the agent typed")
    seen = lambda who: {w.get("title") for w in who.cmd("windows")["windows"]}
    assert "notebook" not in seen(agent)
    from PIL import Image
    import base64, io
    dark = Image.open(io.BytesIO(base64.b64decode(agent.cmd("shot", "cursor", cid)["png"])))
    assert dark.size == (1600, 900)
    agent.cmd("desktop", cid, 2)
    assert f"{out}.d2-" in agent.cmd("shot", "screen", out)["frame"], "it is given the one that it is on"
    assert not agent.raw(f"desktop {cid} home {alex.who}")["ok"]
    assert "visit" not in agent.cmd("desktops")["screens"][0]
    assert "Alex" not in json.dumps(agent.cmd("desktops"), ensure_ascii=False)
    count = s.cmd("desktops")["screens"][0]["current"]
    assert not s.q.cmd("desktop", kim.cursor, count)["ok"], "that one is not for them"
    assert not bar(s, kim, "homes") and len(bar(s, kim, "desktop")) == 4

    # New windows and desktops are those of the monitor itself.
    v = s.spawn_window(cid, "foot -T new -w 300x200 -e cat")["id"]
    assert s.windows()[v]["desktop"] == 2
    s.cmd("desktop-add", out)
    now = s.cmd("desktops")["screens"][0]
    assert (len(now["names"]), now["current"], now["visit"]) == (6, 6, [6, alex.who]), now
    s.cmd("desktop-remove", out, 1)
    assert desk.whose() == alex.who and s.cmd("desktops")["screens"][0]["visit"] == [5, alex.who]
    # (What is on every desktop has none of their keys while it is behind that.)
    assert s.cursors()[desk.visit()["id"]]["focus"] != pinned
    s.cmd("key", 1, "z")
    desk.cmd("move", 40, 800)
    desk.cmd("button", "left")
    s.cmd("key", 1, "z")
    s.cmd("key", 1, "Return")
    time.sleep(0.3)
    assert open(notes).read() == ""
    s.cmd("key", 1, "alt+w")
    s.cmd("overview", 1, "on")
    assert not s.cmd("overview")["screens"][0]["open"] and desk.whose() == alex.who
    s.alive()


def test_visit_only_for_admins(s):
    """Somebody at the main screen who is no admin has no such button, and does nothing to a
    home that an admin has put there. Alone, they have the monitor back."""
    alex = Own(s, "Alex", home=True)
    pat = s.new_cursor("Pat")
    s.cmd("person", person(s, pat), "admin", "off")
    desk, other = Desk(s), Desk(s, pat)
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    assert not s.q.cmd("desktop", pat, "home", alex.who)["ok"] and desk.visit() is None
    tap(other, "homes")
    assert not sheet(s, pat), "the button is there for the admin, and does nothing for others"
    at_desk_visit(s, desk, alex.who)
    was = s.cursors()[desk.visit()["id"]]["own"]
    other.cmd("move", *desk.spot("notebook"))
    s.q.cmd("button", pat, "left")
    s.cmd("key", pat, "x")
    now = s.cursors()[desk.visit()["id"]]
    assert now["own"] == was and now["focus"] != w and s.cursors()[pat]["focus"] is None
    assert s.cursors()[pat]["shape"] == "not-allowed", s.cursors()[pat]
    # No admin any more: it is not for them either.
    s.cmd("key", pat, "alt+ctrl+2")
    assert desk.visit() is None and s.cmd("desktops")["screens"][0]["current"] == 2
    s.cmd("person", person(s, pat), "admin", "on")
    at_desk_visit(s, other, alex.who)
    s.cmd("person", person(s, pat), "admin", "off")
    wait_for(lambda: desk.visit() is None and "visit" not in s.cmd("desktops")["screens"][0], "the desktops for all")
    assert len(s.cmd("desktops")["screens"][0]["names"]) == 4
    wait_for(lambda: len(s.cmd("audiences")["audiences"]) == 1, "that picture to go")
    s.alive()


def test_visit_ends(s):
    """It is over when that home goes, when its picture is ended, and with qoo; and it goes on
    through a lock, a change of size and whatever its owner does."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    desk, out = Desk(s), screen_name(s)
    screen = lambda: s.cmd("desktops")["screens"][0]
    over = lambda: desk.visit() is None and "visit" not in screen() and len(screen()["names"]) == 4
    at_desk_visit(s, desk, alex.who)
    s.cmd("output", out, "mode", "1280x720")
    picture = lambda: next(a for a in s.cmd("audiences")["audiences"] if a["on_monitor"])
    wait_for(lambda: (picture()["width"], picture()["height"]) == (1280, 720), "a picture as large as the monitor")
    s.cmd("output", out, "mode", "1600x900", "scale", 2)
    wait_for(lambda: (picture()["width"], picture()["height"], picture()["dense"]) == (800, 450, 2), "a sharper one")
    s.cmd("output", out, "mode", "1600x900", "scale", 1)
    wait_for(lambda: picture()["width"] == 1600, "the first size")
    s.cmd("audience", alex.id, "end")
    assert desk.whose() == alex.who, "whether they are there or not"
    s.cmd("audience", desk.visit()["own"]["audience"], "end")
    assert over()
    at_desk_visit(s, desk, alex.who)
    assert not s.q.cmd("desktop-remove", out, 5)["ok"] and desk.whose() == alex.who
    s.cmd("desktop", 1, 1)
    assert over()

    # Whose it is was forgotten: an admin who is there stays, as on a screen of their own, and
    # when they leave there is nothing left to go to.
    at_desk_visit(s, desk, alex.who)
    s.cmd("person", alex.who, "forget")
    assert desk.visit() and desk.whose() not in (alex.who, kim.who)
    s.cmd("key", 1, "alt+ctrl+1")
    assert over()
    tap(desk, "homes")
    assert ids(s, desk) == [f"home-of-{kim.who}"]
    s.cmd("launcher", 1, "close")

    # From a home with a button down, a menu open, and a window that is full screen there.
    w = s.spawn_window(kim.cursor, "foot -T letters -w 420x300 -e cat")["id"]
    at_desk_visit(s, desk, kim.who)
    desk.cmd("move", *desk.spot("letters", 200, 14))
    desk.cmd("button", "left", "down")
    s.cmd("key", 1, "alt+ctrl+2")
    assert over()
    desk.cmd("button", "left", "up")
    desk.cmd("move", 800, 500)
    desk.cmd("button", "right")
    assert sheet(s), "their own buttons work"
    s.cmd("launcher", 1, "close")
    at_desk_visit(s, desk, kim.who)
    desk.cmd("click", *desk.spot("letters"))
    s.cmd("key", 1, "alt+shift+f")
    wait_for(lambda: s.cursors()[desk.visit()["id"]]["desktop"] == 2, "it on a desktop of its own there")
    assert desk.whose() == kim.who
    s.cmd("close", w)
    wait_for(lambda: s.cursors()[desk.visit()["id"]]["desktop"] == 1, "the one before it")
    s.cmd("person", kim.who, "level", "see")
    s.cmd("cursor-name", desk.visit()["id"], text="Desk")
    s.cmd("cursor-color", 1, "#123456")
    now = desk.visit()
    assert (now["name"], now["color"]) == ("Desk", "#123456") == (s.cursors()[1]["name"], s.cursors()[1]["color"])
    s.alive()


def test_visit_locked(s):
    """A lock covers somebody's own desktop on the monitor like all else there. The password is
    typed there, and afterwards it is on the monitor as before."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    typed = os.path.join(s.dir, "typed")
    w = s.spawn_window(alex.cursor, f"foot -T notebook -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    at_desk_visit(s, desk, alex.who)
    desk.cmd("click", *desk.spot("notebook"))
    spot = desk.spot("notebook", 200, 150)
    before = s.pixel("open", *spot)
    s.cmd("key", 1, "alt+l")
    assert s.cmd("locked")["locked"] and s.pixel("locked", *spot) != before
    s.type(1, "open")
    assert s.cmd("locked")["entered"] == 4
    desk.cmd("move", spot[0], spot[1] + 60)
    s.q.cmd("button", 1, "left")
    s.cmd("key", 1, "Escape")
    s.type(1, "open sesame\n")
    assert not s.cmd("locked")["locked"] and desk.whose() == alex.who
    wait_for(lambda: s.pixel("after", *spot) == before, "the picture of it again")
    assert desk.visit()["focus"] == w
    s.type(1, "and on")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(typed).read() == "and on\n", "what was typed after it, and only that")
    s.alive()


test_visit_locked.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_visit_full_screen_cursors(s):
    """The other mouse on this monitor is still here in a full-screen window."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    other = s.new_cursor("Pat")
    app = Told(s, alex.cursor)
    win = app.new("draft")
    at_desk_visit(s, desk, alex.who)
    desk.cmd("click", *desk.spot("draft"))
    inside = desk.visit()["id"]

    def width():
        return next(i["width"] for i in s.cmd("panel", inside)["items"]
                    if i["kind"] == "cursor" and i["id"] == other)

    s.cmd("move", other, 640, 400)
    assert s.cursors()[other]["here"]
    before = width()
    desk.cmd("key", "alt+shift+f")
    wait_for(lambda: s.windows()[win]["fullscreen"], "the home window to fill the monitor")
    s.cmd("click", other, 660, 440)
    assert desk.visit()["desktop"] != 1
    assert width() == before
    desk.cmd("key", "alt+shift+f")
    assert width() == before


def test_visit_notices(s):
    """Messages to the monitor cursor stay in its clock through a visit."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)

    def message(text):
        s.cmd("dismiss", s.cmd("notify", 1, text=text)["id"])

    def recent(cursor):
        desk.cmd("click", *desk.item("clock"))
        rows = [r["label"] for r in sheet(s, cursor)["rows"] if r["id"].startswith("notice-")]
        desk.cmd("key", "Escape")
        return rows

    message("Before")
    at_desk_visit(s, desk, alex.who)
    message("During")
    assert recent(desk.visit()["id"]) == ["During", "Before"]
    desk.cmd("key", "alt+ctrl+1")
    message("After")
    assert recent(1) == ["After", "During", "Before"]


def test_visit_panel(s):
    """The home button says how to return. A banner leaves the clock menu
    readable. A focused window has an underline even behind the count."""
    alex = Own(s, "Alex", "3384x1440", home=True)
    desk = Desk(s)
    at_desk_visit(s, desk, alex.who)
    inside = desk.visit()["id"]
    desk.cmd("move", *desk.item("homes", 1))
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == inside)
    wait_for(lambda: tip()["showing"], "the note on the home button")
    assert "numbered desktop" in tip()["text"], tip()
    banner = s.cmd("notify", 1, text="Meeting")["id"]
    desk.cmd("click", *desk.item("clock"))
    page = sheet(s, inside)
    assert page["title"] == "Notifications"
    assert page["x"] + page["width"] <= next(n["x"] for n in s.notifications() if n["id"] == banner)
    desk.cmd("key", "Escape")
    s.cmd("dismiss", banner)

    app = Told(s, alex.cursor)
    windows = [app.new(f"Draft-{n}") for n in range(24)]
    s.cmd("audience", alex.id, "end")
    desk.cmd("move", 500, 500)
    shown = [i["id"] for i in s.cmd("panel", inside)["items"] if i["kind"] == "window"]
    colour = bytes.fromhex(s.cursors()[inside]["color"][1:])

    def underlined():
        x, y = desk.item("windows")
        return near(shot_pixel(s.cmd("shot", "screen", screen_name(s)), x, y + 11), colour, 6)

    s.cmd("focus", inside, next(w for w in windows if w not in shown))
    wait_for(underlined, "a line under the count")
    s.cmd("focus", inside, shown[0])
    wait_for(lambda: not underlined(), "the line to follow focus")


def test_visit_asleep(s):
    """An app keeps its pace while a monitor sleeps. A shot and the first
    frame on wake must include changes made while the monitor was off."""
    desk = Desk(s)
    alex = Own(s, "Alex", "3384x1440", home=True)
    app = Told(s, alex.cursor)
    app.new("paper")
    at_desk_visit(s, desk, alex.who)
    s.cmd("audience", alex.id, "end")
    x, y = desk.spot("paper", 55, 60)
    output = screen_name(s)
    sleeping = lambda: s.outputs()[output].get("sleeping")
    s.cmd("set", "sleep_after", 5)
    wait_for(sleeping, "the monitor to sleep")
    app.do("frames", "paper", "993366", 12)
    wait_for(lambda: len(app.heard("painted")) == 12, "frame callbacks during sleep")
    pixel = lambda: shot_pixel(s.cmd("shot", "screen", output), x, y)
    assert pixel() == (0x99, 0x33, 0x66) and sleeping()
    app.do("frames", "paper", "336699", 3)
    wait_for(lambda: len(app.heard("painted")) == 3, "another picture while asleep")
    assert sleeping()
    s.cmd("set", "sleep_after", 0)
    assert not sleeping() and pixel() == (0x33, 0x66, 0x99)
    assert desk.whose() == alex.who


test_visit_asleep.env = {"QOO_TEST_SLEEP_MS": "550"}


def test_visit_drag_icon(s):
    """The pointer on a monitor belongs to the monitor, but the icon it carries
    must still move in the picture of the home, even if nobody else is there."""
    alex = Own(s, "Alex", "1600x900", home=True)
    paper = Told(s, alex.cursor)
    paper.new("draft")
    desk = Desk(s)
    at_desk_visit(s, desk, alex.who)
    s.cmd("audience", alex.id, "end")
    paper.do("icon", "draft", "f11bc5")
    start_carry(s, paper, "draft", desk.spot("draft", 90, 90))
    for x, y in [(550, 300), (780, 550)]:
        desk.cmd("move", x, y)
        wait_for(lambda: near(shot_pixel(s.cmd("shot", "screen", "HEADLESS-1"), x + 60, y + 5), ICON, 3),
                 "the drag icon to follow the monitor pointer")
    drag_picture(s, (550, 300), showing=False)
    desk.cmd("key", "Escape")
    desk.cmd("button", "left", "up")
    wait_for(lambda: not has_icon(shot_image(s.cmd("shot", "screen", "HEADLESS-1"))), "the icon to go")


def test_visit_drag(s):
    """What is dragged from one app to another in somebody's own desktop at the monitor gets
    there. If the desktop goes meanwhile the drag is off, and the mouse is free."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    src, dst = Told(s, alex.cursor, "sender"), Told(s, alex.cursor, "receiver")
    a, b = src.new("from"), dst.new("to")
    s.cmd("place", a, 200, 200)
    s.cmd("place", b, 900, 300)
    dst.do("drops", "to", "read")
    alex.cmd("focus", a)  # (nothing is dropped where somebody else types)
    at_desk_visit(s, desk, alex.who)
    start_carry(s, src, "from", desk.spot("from", 80, 80))
    drop_carried(s, src, dst, desk.spot("to", 80, 80))
    dst.listen()
    start_carry(s, src, "from", desk.spot("from", 80, 80))
    s.cmd("key", 1, "alt+ctrl+1")
    assert desk.visit() is None
    wait_for(lambda: src.heard("cancelled"), "the drag to be off")
    s.cmd("button", 1, "left", "up")
    assert not dst.heard("dropped", "received")
    w = s.spawn_window(1, "foot -T mine -w 420x300 -e cat")["id"]
    s.cmd("focus", 1, "none")
    s.click_window(1, w)
    assert s.cursors()[1]["focus"] == w
    s.alive()


def test_visit_other_monitor(s):
    """On one of two monitors: the other is as it was, and who goes there types there."""
    alex = Own(s, "Alex", home=True)
    s.cmd("output-add", "1600x900")
    first, second = [o["name"] for o in sorted(s.cmd("outputs")["outputs"], key=lambda o: o["x"])]
    boxes = {o["name"]: o for o in s.cmd("outputs")["outputs"]}
    typed, theirs = os.path.join(s.dir, "typed"), os.path.join(s.dir, "theirs")
    s.spawn_window(alex.cursor, f"foot -T notebook -w 420x300 -e sh -c 'cat > {theirs}'")
    s.cmd("move", 1, boxes[second]["x"] + 700, 500)
    w = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 700, 500)
    desk = Desk(s)
    s.cmd("desktop", 1, "home", alex.who)
    assert desk.whose() == alex.who and desk.visit()["on_monitor"] == first
    # They still type on the other one, until they click here.
    s.type(1, "there")
    desk.cmd("click", *desk.spot("notebook"))
    s.type(1, "here")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(theirs).read() == "here\n", "what was typed here")
    s.cmd("key", 1, "a", "down")
    s.cmd("click", 1, boxes[second]["x"] + 700, 500)
    s.cmd("key", 1, "a", "up")
    assert s.cursors()[1]["focus"] == w
    s.type(1, " again")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(typed).read() == "there again\n", "what was typed there")
    assert s.cmd("cursors") and next(c for c in s.cursors().values() if c.get("on_monitor"))["home"] == alex.who
    s.cmd("output", first, "off")
    wait_for(lambda: not [c for c in s.cursors().values() if c.get("on_monitor")], "it to go with its monitor")
    s.cmd("output", first, "on")
    assert all("visit" not in one and len(one["names"]) == 4 for one in s.cmd("desktops")["screens"])
    s.alive()


def test_homes_left_behind(s):
    """When somebody is forgotten, an admin finds what they had open in the list, can go there
    and send it out; there is nothing else to do with that desktop, and then it is gone."""
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    s.cmd("audience", alex.id, "end")
    s.cmd("person", alex.who, "forget")
    tap(sam, "homes")
    [row] = [r for r in sheet(s, sam.cursor)["rows"] if r["id"].startswith("home-")]
    assert (row["label"], row["value"]) == ("Left behind", "1 window"), row
    click_row(s, row["id"], sam.cursor)
    assert bar(s, sam, "homes") == [("homes", 1, 0)]
    tap(sam, "homes", 1, "right")
    assert ids(s, sam) == ["back"], sheet(s, sam.cursor)
    s.cmd("sheet", sam.cursor, "window", w)
    click_row(s, "move", sam.cursor)
    click_row(s, "out-2", sam.cursor)
    assert s.windows()[w]["desktop"] == 2 and s.windows()[w]["output"] == screen_name(s)
    tap(sam, "home", 1)
    assert where(s, sam) == (sam.who, 1) and not bar(s, sam, "homes")
    s.alive()


def test_homes_lend_page(s):
    """An admin who lends a cursor from the menu of a home lends it for that one, by whose it
    is, and never for another when that is no choice any more."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write("#!/bin/sh\nprintf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n"
                f"echo \"$line $*\" > {s.dir}/chosen\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    tap(sam, "homes")
    click_row(s, f"home-of-{alex.who}", sam.cursor)
    tap(sam, "homes", 1, "right")
    click_row(s, "share", sam.cursor)
    click_row(s, "lend-1", sam.cursor)
    assert sheet_row(s, "lend-desktop", sam.cursor)["pick"] == "This one"
    click_row(s, "task-1", sam.cursor)
    said = sheet_row(s, "lend-summary", sam.cursor)["label"]
    assert "on Alex’s own desktop only" in said and "HOME-" not in json.dumps(sheet(s, sam.cursor)), said
    row_in_view(s, "lend-go", sam.cursor)
    click_row(s, "lend-go", sam.cursor)
    chosen = os.path.join(s.dir, "chosen")
    wait_for(lambda: read(chosen), "the task to be chosen")
    assert "-screen" not in read(chosen) and "HOME-" not in read(chosen)
    s.alive()


test_homes_lend_page.settings = "installs=1\ninstall.1=Here|http://127.0.0.1:1||\n"


def test_homes_accounts(s):
    """The machine owner's screen, a named account and an admitted login each have a home."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "me@example.com", "Sam")["person"]["id"]
    named = s.cmd("person", "named", "Studio")["person"]["id"]
    waiting = s.cmd("person", "signed", "ts:8", "kim@example.com", "Kim")["person"]["id"]
    assert not homes(s)
    assert not s.q.cmd("audience", "new", f"person={waiting}", "screen=800x600")["ok"]
    for who in (owner, named, waiting):
        if who == waiting:
            assert set(homes(s)) == {owner, named}
            s.cmd("person", waiting, "enter", "on")
        one = s.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert one["home"] == one["person"] == who, one
    assert set(homes(s)) == {owner, named, waiting}
    assert not s.cursors()[1].get("home")


def test_homes_sharing(s):
    """By default only the owner and admins visit. What they allow on the
    desktop reaches windows too, up to what the opener chose to share."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    admin = Own(s, "Sam", home=True)
    s.cmd("person", admin.who, "admin", "on")
    assert set(homes(s, admin.cursor)) == {alex.who, kim.who, admin.who}
    assert set(homes(s, kim.cursor)) == {kim.who}
    assert not s.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
    assert kim.now()["home"] == kim.who
    level(s, alex.cursor, "level", "see")
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    record = s.windows()[w]
    assert record["home"] == alex.who and record["output"] is None and record["opened_by"] == alex.who
    shown = lambda one: any(i.get("title") == "notebook" for i in one.see()["windows"])
    admin.cmd("desktop", "home", alex.who)
    assert shown(admin) and shown(alex)
    place = f"home:{alex.who}"
    level(s, kim.cursor, "desktop", place, 1, "see")
    assert set(homes(s, kim.cursor)) == {kim.who, alex.who}
    kim.cmd("desktop", "home", alex.who)
    assert shown(kim) and not s.q.cmd("click", kim.cursor, *kim.spot("notebook"))["ok"]
    level(s, kim.cursor, "desktop", place, 1, "use")
    kim.cmd("click", *kim.spot("notebook"))
    assert s.cursors()[kim.cursor]["focus"] == w
    level(s, kim.cursor, "shared", w, "nothing")
    assert not shown(kim) and shown(admin) and shown(alex)
    level(s, kim.cursor, "shared", w, "default")
    assert shown(kim)
    level(s, kim.cursor, "desktop", place, 1, "default")
    assert not shown(kim) and set(homes(s, kim.cursor)) == {kim.who}
    level(s, "everyone", "desktop", place, 1, "see")
    kim.cmd("desktop", "home", alex.who)
    assert shown(kim)
    level(s, kim.cursor, "desktop", place, 1, "nothing")
    assert not shown(kim) and not s.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]


def test_homes_kept_and_customized(s):
    """A home has its own settings and cannot be removed. Being kept to
    a public desktop also keeps its owner away from home."""
    alex = Own(s, "Alex", home=True)
    place = f"home:{alex.who}"
    s.cmd("desktop-name", place, 1, text="Study")
    s.cmd("desktop-color", place, 1, "#34c28a")
    s.cmd("desktop-infinite", place, 1, "on")
    home = homes(s, alex.cursor)[alex.who]
    assert (home["name"], home["color"], home["infinite"]) == ("Study", "#34c28a", True), home
    assert not s.q.cmd("desktop-remove", place, 1)["ok"]
    assert alex.now()["home"] == alex.who and "Study" not in desktop_names(s)
    alex.cmd("desktop", 1)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    assert not s.q.cmd("desktop", alex.cursor, "home")["ok"]
    assert alex.now()["output"] == "HEADLESS-1"
    click_row(s, "all")
    alex.cmd("desktop", "home")
    assert alex.now()["home"] == alex.who


def test_homes_first_hint(s):
    """Only the owner sees the hint. It lasts across restarts until first use."""
    home = Reopening(s)

    def hint(one):
        # White letters above the middle of the picture, well away from the bar.
        one.cmd("move", 20, 90)
        image = one.picture()
        w, h = image.size
        band = image.crop((0, h // 2 - 78, w, h // 2 - 22))
        return sum(band.convert('L').histogram()[180:]) > 100

    with home.session("new") as q:
        alex = Own(q, "Alex", "390x760", home=True)
        assert hint(alex)
        kim = Own(q, "Kim", "390x760", home=True)
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
        kim.cmd("desktop", "home", alex.who)
        assert hint(alex) and not hint(kim)
    with home.session("still-new") as q:
        alex = Own(q, "Alex", home=True)
        assert hint(alex)
        alex.cmd("desktop", 1)
        assert not hint(alex)
        # A launcher app closed just before shutdown would put a welcome
        # card across the same part of the picture at the next pointer move.
        w = q.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
        q.cmd("send", w, "screen", f"home:{alex.who}")
        q.cmd("close", w)
        wait_for(lambda: not q.windows(), "the first app to close")
        alex.cmd("desktop", "home")
        assert not hint(alex)
    with home.session("used") as q:
        alex = Own(q, "Alex", "390x760", home=True)
        assert not hint(alex) and not sheet(q, alex.cursor)


def test_homes_reopen_minimized(s):
    """The card follows invitations, and both public and home windows stay put away."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
        q.cmd("minimize", home.launch(q, "notebook", alex.cursor))
        alex.cmd("desktop", 1)
        q.cmd("minimize", home.launch(q, "scribble", alex.cursor))
        alex.cmd("desktop", "home")
    with home.session("back", asks=True) as q:
        kim = Own(q, "Kim", "390x760", home=True)
        alex = Own(q, "Alex", "390x760", home=True)
        study = f"home:{alex.who}"
        alex.cmd("move", 20, 80)
        card = lambda: home.card(q, alex.cursor)[0]
        assert card() == {"Home, shared with Kim": [("notebook", "You · minimized")],
                          "Desktop 1": [("scribble", "You · minimized")]}, card()
        alex.cmd("key", "Return")
        assert not q.windows() and card()
        level(q, kim.cursor, "desktop", study, 1, "nothing")
        assert "Home" in card() and "Kim" not in str(card()), card()
        level(q, kim.cursor, "desktop", study, 1, "see")
        kim.cmd("desktop", "home", alex.who)
        assert "Home, shared with Kim" in card()
        time.sleep(0.6)
        pick(q, "answer", "Open all (2)", alex.cursor)
        wait_for(lambda: len(q.windows()) == 2, "both minimized windows")
        settled(q)
        assert all(w["minimized"] and not w["focused_by"] for w in q.windows().values()), q.windows()
        assert titled(q, "NOTEBOOK_MARKER")["home"] == alex.who
        assert not kim.see()["windows"] and not alex.see()["windows"]
        assert titled(q, "SCRIBBLE_MARKER")["output"] == "HEADLESS-1"
        alex.cmd("desktop", 1)
        assert not alex.see()["windows"]


def test_homes_reopen_visitor(s):
    """The visitor sees whose home, never its private label. The open card follows a revocation."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        place = f"home:{alex.who}"
        q.cmd("desktop-name", place, 1, text="Study")
        level(q, kim.cursor, "desktop", place, 1, "all")
        kim.cmd("desktop", "home", alex.who)
        home.launch(q, "notebook", kim.cursor)
        kim.cmd("desktop", 1)
        home.launch(q, "scribble", kim.cursor)
    with home.session("again", asks=True) as q:
        kim = Own(q, "Kim", home=True)
        kim.cmd("move", 20, 80)
        card = home.card(q, kim.cursor)
        assert "Alex’s own desktop" in card[0] and "Study" not in str(card), card
        level(q, kim.cursor, "desktop", f"home:{person(q, 'Alex')}", 1, "nothing")
        assert not home.card(q, kim.cursor)
        home.offer(q, 1, kim.cursor)
        home.back(q, kim.cursor)
        assert titled(q, "SCRIBBLE_MARKER") and len(q.windows()) == 1


def test_homes_reopen_and_views(s):
    """Only the two people at home can see the notebook. The main screen
    offers the public app, and its files have no trace of the home."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        study = f"home:{alex.who}"
        q.cmd("desktop-name", study, 1, text="Upstairs study")
        q.cmd("desktop-infinite", study, 1, "on")
        level(q, kim.cursor, "desktop", study, 1, "use")
        w = home.launch(q, "notebook", alex.cursor)
        q.cmd("person", "everyone", "shared", w, "nothing")
        q.cmd("person", kim.who, "shared", w, "see")
        look(q, alex.cursor, "zoom", 1.25)
        here = look(q, alex.cursor, "pan", 240, -120)
        q.cmd("cursor-name", kim.cursor, text="Kim Two")
        alex.cmd("desktop", 1)
        home.launch(q, "scribble", alex.cursor)
        alex.cmd("desktop", "home")
    settings = home.env["QOO_SETTINGS"]
    assert os.stat(settings + ".homes").st_mode & 0o777 == 0o600
    public = read(settings) + read(home.state) + read(home.views)
    assert "HOME-" not in public and "Upstairs study" not in public, public
    assert "notebook" not in read(home.state) and "scribble" in read(home.state)
    with home.session("again") as q:
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        kim, alex = Own(q, "Kim Two", home=True), Own(q, "Alex", home=True)
        assert alex.now()["home"] == alex.who and view_of(q, alex) == here
        home.offer(q, 2, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["home"] == w["opened_by"] == alex.who and w["output"] is None, w
        assert w["shared"] == {"everyone": "nothing", "people": {str(kim.who): "see"}}, w
        assert titled(q, "SCRIBBLE_MARKER")["output"] == "HEADLESS-1"
        kim.cmd("desktop", "home", alex.who)
        assert any(w.get("title") == "NOTEBOOK_MARKER" for w in kim.see()["windows"])
        home.offer(q, 0, alex.cursor)


def test_homes_reopen_after_leaving(s):
    """Opening the same app in public leaves its private offer alone.
    Going back to the public desktop while it starts leaves it at home."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        home.launch(q, "scribble", alex.cursor)
    assert not read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        alex = Own(q, "Alex")
        other = home.launch(q, "scribble", alex.cursor)
        assert q.windows()[other]["output"] == "HEADLESS-1"
        alex.cmd("desktop", "home")
        app = delayed_scribble(home, q, alex.cursor)
        alex.cmd("desktop", 1)
        wid = app.new("arrived")
        w = q.windows()[wid]
        assert w["home"] == alex.who and w["output"] is None, w
        assert alex.now()["output"] == "HEADLESS-1"


def test_homes_later_windows(s):
    """An app at home opens more windows after its owner has left, or while they are on a
    shared desktop: those are at home as well, and nobody at the monitor is given them."""
    typed = os.path.join(s.dir, "typed")
    mine = s.spawn_window(1, f"foot -T mine -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    alex = Own(s, "Alex", home=True)
    app = Told(s, alex.cursor)
    first = app.new("diary")
    splash = Told(s, alex.cursor)
    splash.new("splash")

    def private(w, what):
        w = s.windows()[w]
        assert w["home"] == alex.who and w["output"] is None and not w["visible"], (what, w)
        assert s.cursors()[1]["focus"] == mine, what
        assert w["opened_by"] == alex.who, (what, w)

    s.cmd("focus", 1, mine)
    time.sleep(2.2)  # (what they last did in it is no sign any more)
    alex.cmd("desktop", 1)
    private(app.new("page"), "from a shared desktop")
    s.cmd("audience", alex.id, "end")
    private(app.new("later"), "after they have left")
    private(app.new("asks", "diary"), "a dialog")
    # The first window of a program that shows another one first, too.
    splash.do("hide", "splash")
    wait_for(lambda: all(w["title"] != "splash" for w in s.windows().values()), "it to go")
    private(splash.new("main"), "after a first one that has gone")
    s.type(1, "for me")
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(typed) and read(typed) == "for me\n", "what was typed")
    again = Own(s, "Alex", home=True)
    again.cmd("desktop", "home")
    there = {w.get("title") for w in again.see()["windows"]}
    assert there >= {"diary", "page", "later", "main"}, there
    # One that is on a shared desktop opens the next one there, as ever.
    public = Told(s, 1)
    public.new("board")
    more = public.new("more")
    assert s.windows()[more]["visible"] and s.windows()[first]["home"] == alex.who


def test_visit_leaves_what_others_hold(s):
    """Somebody drags a window as another one at that monitor goes to a home: it stays on
    its desktop, and is there afterwards."""
    alex, desk = Own(s, "Alex", home=True), Desk(s)
    w = s.spawn_window(1, "foot -T held -w 420x300 -e cat")["id"]
    two = s.new_cursor("Two")
    x, y = s.windows()[w]["x"], s.windows()[w]["y"]
    s.cmd("move", two, x + 200, y + 12)
    s.cmd("button", two, "left", "down")
    s.cmd("move", two, x + 260, y + 60)
    at_desk_visit(s, desk, alex.who)
    assert s.windows()[w]["desktop"] == 1 and not s.windows()[w]["visible"], s.windows()[w]
    s.cmd("button", two, "left", "up")
    desk.cmd("desktop", 1)
    wait_for(lambda: desk.visit() is None and s.windows()[w]["visible"], "the window on its desktop")
    assert s.windows()[w]["desktop"] == 1


def test_homes_and_no_shared_desktop(s):
    """Somebody with a desktop of their own can be kept off every shared one: they are at
    home then. And whoever was let into a home can be kept off that one again."""
    out = screen_name(s)
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    alex.cmd("desktop", 2)
    count = len(s.cmd("desktops")["screens"][0]["windows"])
    for d in range(1, count + 1):
        s.cmd("person", alex.who, "desktop", out, d, "nothing")
    wait_for(lambda: alex.now()["home"] == alex.who, "Alex to be at home")
    assert s.cursors()[alex.cursor]["live"] and not s.q.cmd("desktop", alex.cursor, 1)["ok"]
    two = s.new_cursor("Two")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "desktop", f"home:{kim.who}", 1, "see")
    s.cmd("person", who, "desktop", f"home:{kim.who}", 1, "nothing")


def test_unplugged_while_visiting(s):
    """The other monitor shows somebody's own desktop as the one goes that somebody with a
    screen of their own was on: they are on a desktop that is open to them at once."""
    first = screen_name(s)
    second = s.cmd("output-add", "1280x720")["name"]
    alex, kim, desk = Own(s, "Alex", home=True), Own(s, "Kim", home=True), Desk(s)
    s.cmd("desktop", kim.cursor, "screen", first, 2)
    s.cmd("move", 1, 1900, 300)
    at_desk_visit(s, desk, alex.who)
    assert s.cursors()[1]["output"] == second and kim.now()["output"] == first
    s.cmd("output-remove", first)
    c = s.cursors()[kim.cursor]
    assert c["live"] and kim.now()["output"] == second and desk.visit(), (c, kim.now())
    shown = s.cmd("desktops")["screens"][0]
    assert not shown["made_for"][c["desktop"] - 1] and c["desktop"] != shown["current"], (c, shown)
    w = s.spawn_window(kim.cursor, "foot -T hers -w 420x300 -e cat")["id"]
    assert s.windows()[w]["desktop"] == c["desktop"] and kim.spot("hers")


def test_homes_slow_disk(s):
    """What moves at home is written without anybody waiting for the disk; what is taken
    away from somebody is there before it is said to be done."""
    home = Reopening(s)
    shim = os.path.join(s.dir, "slow")
    with open(shim + ".c", "w") as f:
        f.write(r"""
#define _GNU_SOURCE
#include <errno.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
int fsync(int fd) {
    char name[48], path[1024] = {0};
    snprintf(name, sizeof(name), "/proc/self/fd/%d", fd);
    if (readlink(name, path, sizeof(path) - 1) < 0) return 0;
    const char *fail = getenv("FAIL_SYNC");
    if (fail && !access(fail, F_OK) && strstr(path, "/settings.")) {
        errno = ENOSPC;
        return -1;
    }
    if (!fail && strstr(path, "settings.homes.")) {
        fprintf(stderr, "Homes written by %s\n", getpid() == gettid() ? "main" : "worker");
        struct timespec t = {0, 900000000};
        nanosleep(&t, 0);
    }
    return 0;
}
""")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", shim + ".so", shim + ".c"], check=True)
    asan = os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"
    path = home.env["QOO_SETTINGS"] + ".homes"
    with home.session("slow", LD_PRELOAD=shim + ".so", ASAN_OPTIONS=asan) as q:
        alex = Own(q, "Alex", "1600x900", home=True)
        start = len(read(q.log.name))
        q.cmd("audience", alex.id, "size", "1200x760")
        wait_for(lambda: "1200 760 1" in read(path), "the new size")
        w = home.launch(q, "scribble", alex.cursor)
        wait_for(lambda: "HOME-new-" not in read(path), "the first window", 8)
        writes = read(q.log.name)[start:]
        assert "Homes written by main" not in writes and writes.count("Homes written by worker") >= 2, writes
        time.sleep(5)
        was, longest = read(path), 0
        for i in range(90):
            if i % 6 == 0 and i < 60:
                q.cmd("place", w, 100 + i, 90)
            began = time.monotonic()
            q.cmd("windows")
            longest = max(longest, time.monotonic() - began)
            time.sleep(0.1)
        assert longest < 0.6, longest
        wait_for(lambda: re.search(r"HOME-\w+\|1\|154 ", read(path)), "the last place in the file", 12)
        assert read(path) != was
        q.cmd("person", "everyone", "desktop", f"home:{alex.who}", 1, "see")
        assert "|see|" in re.search("^home.*$", read(path), re.M)[0], read(path)
        q.cmd("person", "everyone", "desktop", f"home:{alex.who}", 1, "nothing")
        assert "|nothing|" in re.search("^home.*$", read(path), re.M)[0], read(path)
        q.cmd("place", w, 333, 90)
    assert re.search(r"HOME-\w+\|1\|333 ", read(path)), read(path)

    # Neither settings nor Homes should replace the last good file after a failed sync.
    settings = home.env["QOO_SETTINGS"]
    fail = os.path.join(s.dir, "fail")
    with home.session("full", LD_PRELOAD=shim + ".so", ASAN_OPTIONS=asan, FAIL_SYNC=fail) as q:
        who = person(q, "Alex")
        q.cmd("set", "clock", "12")
        before = read(settings), read(path)
        with open(fail, "w"):
            q.cmd("set", "clock", "24")
            q.cmd("desktop-name", f"home:{who}", 1, text="Later")
            assert (read(settings), read(path)) == before
            assert any(n["summary"] == "That setting was not kept" for n in q.notifications())
        os.unlink(fail)
        q.cmd("set", "clock_date", "on")
        q.cmd("desktop-name", f"home:{who}", 1, text="Back")
        assert "Back" in read(path) and "clock = 24" in read(settings)


def test_homes_unreadable(s):
    """Never interpret, overwrite or publish a home we cannot read."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-name", f"home:{alex.who}", 1, text="Study")
        home.launch(q, "scribble", alex.cursor)
    path = home.env["QOO_SETTINGS"] + ".homes"
    good = read(path)
    assert good.startswith("qoo-homes 1\n") and "Study" in good and "scribble" in good
    for name, text, mode in [("newer", good.replace("homes 1", "homes 2", 1), 0o600),
                             ("short", good[:-9], 0o600),
                             ("damaged", good.replace("Study", "Other"), 0o600),
                             ("mode", good, 0o644)]:
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)
        with home.session(name) as q:
            assert [n["summary"] for n in q.notifications()] == ["Homes could not be read"]
            home.offer(q, 0)
            alex = Own(q, "Alex", home=True)
            home.offer(q, 0, alex.cursor)
            alex.cmd("sheet", "notifications")
            assert "Homes could not be read" in json.dumps(sheet(q, alex.cursor))
            assert not homes(q)[alex.who]["name"] and not q.windows()
            q.cmd("desktop-name", f"home:{alex.who}", 1, text="Temporary")
            # Nobody is forgotten in one place and kept in the other.
            q.cmd("audience", alex.id, "end")
            refused = q.q.cmd("person", alex.who, "forget")
            assert not refused["ok"] and "cannot be read" in refused["error"], refused
            q.cmd("sheet", 1, "qooers", alex.who)
            assert "forget" not in ids(q, Desk(q)) and "cannot be read" in json.dumps(sheet(q))
        assert read(path) == text and "Alex" in read(home.env["QOO_SETTINGS"])
        assert not read(home.state) and "Study" not in read(home.env["QOO_SETTINGS"])


def test_homes_unbound(s):
    """If the profile has lost someone, not even an old invitation gets in."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        study = f"home:{alex.who}"
        q.cmd("desktop-name", study, 1, text="Study")
        q.cmd("person", "everyone", "desktop", study, 1, "all")
        kim.cmd("desktop", "home", alex.who)
        home.launch(q, "notebook", kim.cursor)
    path = home.env["QOO_SETTINGS"]
    profile = read(path).replace("= Alex|", "= Robin|")
    with open(path, "w") as f:
        f.write(profile + "\ndesktops.HOME-unknown=Study\n")
    with home.session("again") as q:
        assert homes(q)[0]["name"] == "Study"
        assert "desktops.HOME-unknown" not in q.cmd("settings")["settings"]
        for name in ("Kim", "Robin", "Alex"):
            one = Own(q, name, home=True)
            assert set(homes(q, one.cursor)) == {one.who}
            assert homes(q)[one.who]["name"] == ""
            home.offer(q, 0, one.cursor)


def test_homes_signed_again(s):
    """A remembered account keeps its renamed home. Re-admission starts fresh."""
    home = Reopening(s)
    with home.session("first") as q:
        who = q.cmd("person", "signed", "ts:7", "sam@example.com", "Sam")["person"]["id"]
        q.cmd("person", who, "enter", "on")
        screen = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        q.cmd("cursor-name", screen["cursor"], text="Sam Two")
        q.cmd("desktop-name", f"home:{who}", 1, text="Studio")
        q.cmd("desktop-color", f"home:{who}", 1, "#123456")
    with home.session("again") as q:
        who = person(q, "Sam Two")
        assert homes(q)[who]["name"] == "Studio" and homes(q)[who]["color"] == "#123456"
        q.cmd("person", who, "forget")
        who = q.cmd("person", "signed", "ts:7", "sam@example.com", "Sam Two")["person"]["id"]
        q.cmd("person", who, "enter", "on")
    with home.session("new") as q:
        who = person(q, "Sam Two")
        assert who not in homes(q)
        one = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert one["home"] == who and homes(q)[who]["name"] == ""


def test_homes_reopen_namesake(s):
    """A new person with the same name inherits neither a view nor an offer."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-infinite", f"home:{alex.who}", 1, "on")
        home.launch(q, "notebook", alex.cursor)
        here = look(q, alex.cursor, "pan", 240, -120)
    with home.session("forget") as q:
        q.cmd("person", person(q, "Alex"), "forget")
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-infinite", f"home:{alex.who}", 1, "on")
        home.offer(q, 0, alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex", home=True)
        assert alex.now()["home"] == alex.who and view_of(q, alex) != here
        home.offer(q, 0, alex.cursor)


def test_tab_at_home(s):
    """Mod+Tab switches between two windows on the phone's Home desktop."""
    phone = Own(s, "Pip", "390x844", home=True)
    app = Told(s, phone.cursor)
    first = app.new("Notes")
    second = app.new("Mail")
    assert s.cursors()[phone.cursor]["focus"] == second
    phone.cmd("key", "alt+Tab")
    assert s.cursors()[phone.cursor]["focus"] == first
    wait_for(lambda: phone.cmd("view")["near"] == first, "Notes to fit the phone")
    phone.cmd("key", "alt+Tab")
    assert s.cursors()[phone.cursor]["focus"] == second
