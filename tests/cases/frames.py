"""Who draws a window's title bar, and what is on it either way."""
import os
import time

from support import (
    wait_for, sheet, sheet_row, near, shot_image, settled, lend, put, Told, Own, inside, frame_of, right_click,
    in_picture, level, steady, own_bar,
)

BLUE, ORANGE = (66, 153, 255), (255, 150, 64)


def two_people(s):
    """The first cursor in one colour, and Ann in another."""
    two = s.new_cursor("Ann")
    s.cmd("cursor-color", 1, "#4299ff")
    s.cmd("cursor-color", two, "#ff9640")
    return two


def bar_of(s, window):
    """How much there is above what the app draws."""
    w = s.windows()[window]
    return w["content"]["y"] - w["y"]


def tab(s, window, dx=12, dy=-8):
    """A place on the tab above a window that draws its own title bar."""
    w = s.windows()[window]
    return w["x"] + dx, w["y"] + dy


def colours(s, label, box):
    from PIL import Image
    with Image.open(s.screenshot(label)) as image:
        return {c for _, c in image.convert("RGB").crop(box).getcolors(1 << 20)}


def test_who_draws_the_title_bar(s):
    """An app says over one of two protocols who is to draw its title bar. It is qoo, unless
    the app wants to do it itself: then there is only the app's."""
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    assert "bars qoo" in app.said(), app.said()
    for title, who in (("SSD-any", "qoo"), ("SSD-OWN-bar", "own"), ("KDE-any", "qoo"),
                       ("KDE-OWN-bar", "own")):
        window = app.new(title)
        assert app.heard("bar")[-1] == f"bar {title} {who}", (title, app.heard("bar"))
        assert bar_of(s, window) == (31 if who == "qoo" else 3), (title, s.windows()[window])
    # One that never spoke of it draws its own.
    assert bar_of(s, app.new("silent")) == 3
    s.screenshot("all")

    # It may think again, at any time. What it draws stays as large as it was.
    for title in ("SSD-any", "KDE-any"):
        window = next(i for i, w in s.windows().items() if w["title"] == title)
        size = s.windows()[window]["content"]
        for who, height in (("own", 3), ("qoo", 31)):
            app.do("decorate", title, who)
            wait_for(lambda: bar_of(s, window) == height, f"{title}: {who}")
            assert app.heard("bar") == [f"bar {title} {who}"], app.heard("bar")
            now = s.windows()[window]["content"]
            assert (now["width"], now["height"]) == (size["width"], size["height"]), (size, now)
        # A window that fills the screen goes on doing that, with or without.
        s.cmd("tile", window, "max")
        full = wait_for(lambda: s.windows()[window]["width"] == 1600 and frame_of(s.windows()[window]),
                        "it to fill the screen")
        for who, height in (("own", 3), ("qoo", 31)):
            app.do("decorate", title, who)
            wait_for(lambda: bar_of(s, window) == height, f"{title}, over the whole screen: {who}")
            assert frame_of(s.windows()[window]) == full, (who, full, s.windows()[window])
        s.cmd("tile", window, "none")
    s.alive()


def test_the_buttons_an_app_is_told_of(s):
    """An app that draws its own title bar is told which buttons make sense there."""
    app = Told(s, 1)
    window = app.new("SSD-OWN-bar")
    told = app.heard("buttons")
    assert sorted(told[-1].split()[2:]) == ["fullscreen", "maximize", "menu", "minimize"], app.said()
    app.listen()
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")  # (where there is nothing to fill)
    told = wait_for(lambda: app.heard("buttons"), "it to be told")
    assert sorted(told[-1].split()[2:]) == ["fullscreen", "menu", "minimize"], told
    app.listen()
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    told = wait_for(lambda: app.heard("buttons"), "it to be told again")
    assert "maximize" in told[-1].split(), told
    assert window in s.windows()
    s.alive()


def test_marks_on_an_app_with_its_own_bar(s):
    """Who is in a window is on it, also if the app draws the title bar: on a tab above it,
    or at its top edge where there is no room for one."""
    two = two_people(s)
    s.cmd("move", 1, 700, 400)
    app = Told(s, 1)
    window = app.new("SSD-OWN-bar")
    other = app.new("SSD-any")
    s.cmd("focus", 1, window)
    s.cmd("move", 1, 1500, 850)
    s.cmd("move", two, 1450, 850)

    def above(label):
        w = s.windows()[window]
        return colours(s, label, (w["x"], w["y"] - 22, w["x"] + 60, w["y"]))
    seen = above("one")
    assert BLUE in seen and ORANGE not in seen, "the mark of whoever is in it"
    s.cmd("focus", two, window)
    seen = above("two")
    assert BLUE in seen and ORANGE in seen, "both marks"
    s.cmd("focus", 1, other)
    seen = above("the-other")
    assert BLUE not in seen and ORANGE in seen, "only who is still in it"
    w = s.windows()[other]  # (and the same marks are in the bar qoo draws)
    assert BLUE in colours(s, "bar", (w["x"] + 5, w["y"] + 5, w["x"] + 30, w["y"] + 27))

    # The tab is a part of the frame: the window is moved by it, and has its menu there.
    x, y = tab(s, window)
    before = s.windows()[window]
    s.cmd("drag", two, x, y, x + 90, y + 50)
    settled(s)
    after = s.windows()[window]
    assert (after["x"], after["y"]) == (before["x"] + 90, before["y"] + 50), (before, after)
    right_click(s, two, *tab(s, window))
    assert wait_for(lambda: sheet(s, two), "its menu")["title"] == "SSD-OWN-bar", sheet(s, two)
    s.cmd("sheet", two, "close")

    # What else is said of it is there too, with nobody in it.
    s.cmd("pin", window, "top", "on")
    s.cmd("focus", two, other)
    s.cmd("move", two, 1450, 850)
    settled(s)
    seen = above("pinned")
    assert ORANGE not in seen and any(min(c) > 150 for c in seen), "On top"
    s.cmd("pin", window, "top", "off")
    s.cmd("focus", two, window)

    # Over the whole screen there is nothing above it: they are at its very top. And in
    # full screen there is only the app.
    s.cmd("tile", window, "max")
    settled(s)
    top = s.windows()[window]["y"]
    seen = colours(s, "max", (6, top + 4, 60, top + 8))
    assert ORANGE in seen, seen
    assert ORANGE not in colours(s, "max-below", (6, top + 12, 60, top + 30))
    s.cmd("fullscreen", window, "on")
    settled(s)
    assert ORANGE not in colours(s, "full", (6, 0, 60, 30))
    s.cmd("fullscreen", window, "off")
    s.cmd("tile", window, "none")
    settled(s)
    assert ORANGE in above("again")
    s.alive()


def test_marks_after_a_window_has_moved(s):
    """While a window glides to its place a copy of it is drawn. Whoever leaves it meanwhile
    and comes back is marked on it as before."""
    two_people(s)
    s.cmd("move", 1, 700, 400)
    app = Told(s, 1)
    window, other = app.new("SSD-OWN-bar"), app.new("SSD-any")
    for i, after in enumerate((0, 0.02, 0.05, 0.08, 0.12)):
        s.cmd("focus", 1, window)
        s.cmd("tile", window, "left" if i % 2 == 0 else "right")
        time.sleep(after)
        s.cmd("focus", 1, other)
        settled(s)
        time.sleep(0.3)
        s.cmd("focus", 1, window)
        s.cmd("move", 1, 1500, 850)
        time.sleep(0.3)
        w = s.windows()[window]
        assert BLUE in colours(s, f"after-{i}", (w["x"] + 8, w["y"] + 4, w["x"] + 30, w["y"] + 8)), after
    s.alive()


test_marks_after_a_window_has_moved.env = {"QOO_ANIMATIONS": "on"}


def test_marks_are_not_shown_to_a_guest(s):
    """Whoever gets a picture of one window is not told who is in it."""
    two = two_people(s)
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 700, 400)
    app = Told(s, 1)
    window = app.new("SSD-OWN-bar")
    s.cmd("focus", two, window)
    s.cmd("move", 1, 1500, 850)
    s.cmd("move", two, 1450, 850)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    s.cmd("audience", bea, "window", window, "shown")
    told, png = steady(s, bea)
    assert len(told["windows"]) == 1, told
    image = shot_image({"ok": True, "png": png})
    assert not {BLUE, ORANGE} & {c for _, c in image.getcolors(1 << 20)}
    s.alive()


def test_the_menu_an_app_asks_for(s):
    """A right-click on a title bar that the app draws: the app asks for the window's menu,
    and whoever clicked has it. Not somebody who may not do anything with the window."""
    two = two_people(s)
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    window = app.new("SSD-OWN-bar")
    for cursor in (1, two):
        x, y = inside(s, window, 80, 12)
        app.listen()
        right_click(s, cursor, x, y)
        wait_for(lambda: app.heard("button"), "the press")
        app.do("window-menu", "SSD-OWN-bar")
        menu = wait_for(lambda: sheet(s, cursor), "the menu of the window")
        assert menu["title"] == "SSD-OWN-bar", menu
        assert sheet_row(s, "close", cursor)
        assert not sheet(s, two if cursor == 1 else 1), "the other has it as well"
        s.cmd("sheet", cursor, "close")
        wait_for(lambda: not sheet(s, cursor), "it to close")
    # Not out of the blue: somebody has to have done something there just now.
    time.sleep(2.2)
    app.do("window-menu", "SSD-OWN-bar")
    time.sleep(0.3)
    assert not sheet(s, 1) and not sheet(s, two)

    # An agent that may only look at it, and type in it, gets nothing from it.
    share, agent = lend(s, "claude")
    level(s, share["cursor"], "window", window, "use")
    app.listen()
    agent.cmd("move", share["cursor"], *inside(s, window, 80, 12))
    agent.cmd("button", share["cursor"], "right")
    wait_for(lambda: app.heard("button"), "the press")
    app.do("window-menu", "SSD-OWN-bar")
    time.sleep(0.3)
    assert not sheet(s, share["cursor"])
    s.alive()


def test_title_buttons(s):
    """A button of the title bar lights up under a pointer, and does what it is for when it
    is let go of there: not when the pointer went elsewhere first."""
    two = two_people(s)
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    window = app.new("SSD-any")
    w = s.windows()[window]
    close, most = ((w["x"] + w["width"] - 3 - back, w["y"] + 16) for back in (15, 45))
    s.cmd("move", 1, 1500, 850)

    def colour(label, at):  # (above the glyph, and clear of the pointer)
        return s.pixel(label, at[0] - 9, at[1] - 7)
    plain = colour("plain", close)
    s.cmd("move", 1, *close)
    over = wait_for(lambda: colour("over", close) != plain and colour("over", close), "it to light up")
    assert over[0] > over[1] + 60, over
    assert colour("over-2", most) == plain
    s.cmd("move", 1, 1500, 850)
    wait_for(lambda: colour("off", close) == plain, "it to be as it was")

    # Pressed, and let go of elsewhere: nothing. The other's press is their own.
    s.cmd("move", 1, *close)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", two, *most)
    s.cmd("button", two, "left")
    settled(s)
    assert s.windows()[window]["tile"] == "maximized", s.windows()[window]
    s.cmd("tile", window, "none")
    settled(s)
    s.cmd("move", 1, close[0], close[1] + 100)
    s.cmd("button", 1, "left", "up")
    s.cmd("move", two, 1450, 850)
    time.sleep(0.2)
    app.listen()
    assert window in s.windows() and s.windows()[window]["tile"] == "none"
    assert not app.heard("close")

    # Pressed and let go of there: that is a click.
    s.cmd("move", 1, *close)
    s.cmd("button", 1, "left", "down")
    time.sleep(0.2)
    assert window in s.windows(), "it went on the press"
    s.cmd("button", 1, "left", "up")
    wait_for(lambda: app.heard("close") or window not in s.windows(), "it to be asked to close")
    s.alive()


def test_a_long_title_keeps_both_ends(s):
    """What tells two windows of an app apart may be at the end of a title."""
    s.cmd("move", 1, 600, 400)
    text = "a-file-with-quite-a-long-name-somewhere-in-a-folder-" * 2
    ids = [s.spawn_window(1, f"foot -T {text}{end} -W 60x10 -e cat")["id"] for end in ("first", "other")]
    s.cmd("move", 1, 1500, 850)

    def ends(window):
        from PIL import Image
        for other in ids:
            s.cmd("focus", 1, other)  # (it is in front then)
            put(s, other, *((200, 200) if other == window else (900, 600)))
        s.cmd("focus", 1, window)
        s.cmd("move", 1, 1500, 850)
        settled(s)
        w = s.windows()[window]
        with Image.open(s.screenshot(f"title-{window}")) as image:
            line = image.convert("RGB").crop((w["x"] + 34, w["y"] + 6, w["x"] + w["width"] - 100, w["y"] + 26))
        return line.crop((0, 0, 100, 20)).tobytes(), line.crop((line.width - 60, 0, line.width, 20)).tobytes()
    (start, end), (start_2, end_2) = (ends(window) for window in ids)
    assert start == start_2 and end != end_2, (start == start_2, end == end_2)
    s.alive()


def test_take_hold_beside_the_frame(s):
    """A frame is thin: a person may take hold of it from just outside. A program that goes by
    a picture may not, nor does it reach across what is in front."""
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    window = app.new("SSD-OWN-bar")
    w = s.windows()[window]
    right = w["x"] + w["width"]
    share, agent = lend(s, "windows=all", "claude")
    x, y = right + 3, w["y"] + 100
    agent.cmd("drag", share["cursor"], x, y, x + 40, y)
    settled(s)
    assert s.windows()[window]["width"] == w["width"], "the agent"
    s.cmd("drag", 1, x, y, x + 40, y)
    wait_for(lambda: s.windows()[window]["width"] == w["width"] + 40, "it to be wider")
    # Seven points away it is the desktop.
    s.cmd("drag", 1, x + 44, y, x + 90, y)
    settled(s)
    assert s.windows()[window]["width"] == w["width"] + 40

    # With another window over that edge, what is clicked is that window.
    over = app.new("SSD-over")
    put(s, over, right - 60, w["y"] + 40)
    s.cmd("drag", 1, right + 43, y + 20, right + 90, y + 20)
    settled(s)
    assert s.windows()[window]["width"] == w["width"] + 40, "through the one in front"
    s.alive()


def test_an_apps_own_bar_on_a_screen_of_ones_own(s):
    """The tab above a window works on somebody's own screen as well."""
    alex = Own(s, "Alex", "1000x700")
    alex.cmd("move", 500, 350)
    app = Told(s, alex.cursor)
    window = app.new("SSD-OWN-bar")
    x, y, width, height = in_picture(alex, "SSD-OWN-bar")
    z = alex.see()["zoom"]  # (the desktop is wider than what they have)
    color = s.cursors()[alex.cursor]["color"]
    color = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    alex.cmd("move", 900, 600)
    wait_for(lambda: near(alex.pixel(round(x + 14 * z), round(y - 5 * z)), color), "the mark above it")
    about = lambda got, want: all(abs(a - b) <= 2 for a, b in zip(got, want))
    alex.cmd("drag", x + round(12 * z), y - round(8 * z), x + round(12 * z) + 60, y - round(8 * z) + 40)
    wait_for(lambda: about(in_picture(alex, "SSD-OWN-bar"), (x + 60, y + 40, width, height)),
             "it to be moved by the tab")
    # And its edge can be taken from just outside.
    x, y = in_picture(alex, "SSD-OWN-bar")[:2]
    alex.cmd("drag", x + width + 3, y + 60, x + width + 43, y + 60)
    wait_for(lambda: about(in_picture(alex, "SSD-OWN-bar"), (x, y, width + 40, height)), "it to be wider")
    assert window in s.windows()
    s.alive()


def test_gtk_apps_and_the_title_bar(s):
    """A GTK app gets qoo's title bar, and does not draw a second one. With a header bar of
    its own it keeps that, and its menu there is qoo's."""
    s.cmd("move", 1, 600, 400)
    plain = s.spawn_window(1, "mousepad --disable-server")["id"]
    wait_for(lambda: bar_of(s, plain) == 31, "qoo's bar on it")
    s.cmd("close", plain)
    own = s.spawn_window(1, own_bar(s))["id"]
    time.sleep(1)
    assert bar_of(s, own) == 3
    w = s.windows()[own]["content"]
    right_click(s, 1, w["x"] + w["width"] // 4, w["y"] + 14)
    assert "Mousepad" in wait_for(lambda: sheet(s, 1), "the menu of the window")["title"]
    s.cmd("key", 1, "Escape")
    wait_for(lambda: not sheet(s, 1), "it to close")
    # (It was told that the button is up again: it still moves by that bar.)
    before = s.windows()[own]
    at = w["x"] + w["width"] // 4, w["y"] + 14
    s.cmd("drag", 1, *at, at[0] + 80, at[1] + 40)
    wait_for(lambda: s.windows()[own]["x"] == before["x"] + 80, "it to move")
    s.alive()
