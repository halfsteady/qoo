"""The page on which one window is shared: first the people who are here, one press each."""
import time

from support import (
    Desk, Own, Told, click_row, level, lend, may, mine_rows, near, put, screen_name, sheet, switch, wait_for,
)

BLUE = (51, 102, 153)  # (what fills a window of tests/client.c)
LEVELS = {"box": "box", "see": "see", "type": "use"}  # what each button says, and sets
SIZES = ("320x640@2", "360x780@2", "390x844@2", "844x390@2", "820x720@2", "1440x900")


def shared(s, w):
    return s.windows()[w].get("shared", {"everyone": None, "people": {}})


def marked(s, one, who):
    """What holds for somebody, or for all others (0), as the page says it: the button that is marked."""
    return [i.split("-", 2)[2] if i.startswith("set-") else "more" for i, r in mine_rows(s, one.cursor).items()
            if r["on"] and (i == f"let-{who}" or i.startswith(f"set-{who}-"))]


def status(s, one, who):
    return mine_rows(s, one.cursor)[f"status-{who}"]["label"]


def has(app, one, title, spot):
    """What somebody really has of a window: is what is in it in their picture, and does it hear
    their click at that spot, and their key?"""
    sees = near(one.pixel(spot[0] + 50, spot[1] + 30), BLUE, 12)
    app.listen()
    app.s.q.cmd("click", one.cursor, *spot)
    app.s.q.cmd("key", one.cursor, "a")
    time.sleep(0.2)
    return sees, {line.split()[0] for line in app.heard("button", "key") if line.split()[1] == title}


def alike(a, b, apart=0):
    """Do two things on the page lie over each other?"""
    return a["x"] < b["x"] + b["width"] - apart and b["x"] < a["x"] + a["width"] - apart and \
        a["y"] < b["y"] + b["height"] - apart and b["y"] < a["y"] + a["height"] - apart


def words(s, one):
    return " ".join(r["label"] + " " + r["value"] for r in sheet(s, one.cursor)["rows"])


def test_share_page_sets_what_the_switches_set(s):
    """Each button, for somebody and for everyone: the same is kept as by the switches, and the
    same is so for whoever it is about, in their picture and for their hands."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    app = Told(s, alex.cursor)
    one, two = app.new("SSD-one", "size=300x200"), app.new("SSD-two", "size=300x200")
    put(s, two, 460, 80)
    put(s, one, 60, 80)
    spots = {title: kim.spot(title) for title in ("SSD-one", "SSD-two")}  # (a grey box has no title)
    theirs = lambda: [has(app, kim, title, spot) for title, spot in spots.items()]
    assert theirs() == [(True, {"button", "key"})] * 2, theirs()
    for who in (kim.who, 0):
        for name in ("box", "see", "type", "box", "type", "see"):
            alex.cmd("sheet", "mine", one)
            click_row(s, f"set-{who}-{name}", alex.cursor)
            assert marked(s, alex, who) == [name], (who, name, mine_rows(s, alex.cursor, "set-"))
            alex.cmd("sheet", "mine", two)
            click_row(s, f"let-{who}", alex.cursor)
            switch(s, "pick-", LEVELS[name], alex.cursor)
            alex.cmd("key", "Escape")
            assert marked(s, alex, who) == [name]
            assert shared(s, one) == shared(s, two), (who, name, shared(s, one), shared(s, two))
            alex.cmd("sheet", "close")
            want = name != "box", {"button", "key"} if name == "type" else set()
            assert theirs() == [want] * 2, (who, name, theirs())
        for w in (one, two):  # (so that what is for everyone is for Kim)
            s.cmd("person", kim.who, "shared", w, "default")
    # Kim does not get to move it with that, nor to close it.
    alex.cmd("sheet", "mine", one)
    click_row(s, "set-0-type", alex.cursor)
    alex.cmd("sheet", "close")
    x, y = kim.spot("SSD-one", 60, 10)
    s.q.cmd("drag", kim.cursor, x, y, x + 100, y + 100)
    assert (s.windows()[one]["x"], s.windows()[one]["y"]) == (60, 80), s.windows()[one]
    for more, closes in (("", False), ("+close", True)):
        s.cmd("person", "everyone", "shared", one, "use" + more)
        app.listen()
        s.q.cmd("click", kim.cursor, *kim.spot("SSD-one", -16, 14))  # (its cross)
        time.sleep(0.2)
        assert bool(app.heard("close")) == closes, more
    s.alive()


def test_share_page_changes_nothing_by_itself(s):
    """Opening it, the switches, and each way out leave all as it is; what holds and is none of
    the three has its own name, marked, in the place of More."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = Told(s, alex.cursor).new("diary")
    cases = ((None, "more", "All but close  ›"), ("nothing", "more", "Nothing  ›"), ("box", "box", "More  ›"),
             ("see", "see", "More  ›"), ("use", "type", "More  ›"), ("see+move", "more", None),
             ("use+close", "more", "Type, close  ›"), ("all", "more", None))
    for size in ("1200x760", "390x844@2+touch", "320x640@2+touch"):
        s.cmd("audience", alex.id, "size", size)
        for said, mark, label in cases if size == "390x844@2+touch" else cases[:1] + cases[5:7]:
            s.cmd("person", kim.who, "shared", w, said or "default")
            s.cmd("person", "everyone", "shared", w, said or "default")
            before = shared(s, w), s.cmd("people")["people"][-1].get("gives")
            for leave in ("done", "close", "back", "Escape"):
                alex.cmd("sheet", "mine", w)
                row = mine_rows(s, alex.cursor)[f"let-{kim.who}"]
                few = f"set-{kim.who}-see" not in mine_rows(s, alex.cursor)
                assert few == size.startswith("320"), (size, row)
                if not few:
                    assert marked(s, alex, kim.who) == [mark] and row["who"] == kim.who, (said, row)
                    assert label in (None, row["label"]), (said, row)
                if leave in ("done", "Escape"):
                    for who in (kim.who, 0):
                        click_row(s, f"let-{who}", alex.cursor)
                        rows = mine_rows(s, alex.cursor)
                        assert ("more" in rows) == (few or (not who and size != "1200x760")), (size, who)
                        if "more" in rows:
                            on = [i for i, r in rows.items() if i.startswith(f"set-{who}-") and r["on"]]
                            assert on == [f"set-{who}-{mark}"] * (mark != "more"), (size, said, on)
                            click_row(s, "more", alex.cursor)
                        on = {i[5:] for i, r in mine_rows(s, alex.cursor, "pick-").items()
                              if r["on"] and r["kind"] == "switch"}
                        assert on == may(said or "use+move", window=True), (size, said, who, on)
                        alex.cmd("key", "Escape")
                        assert not mine_rows(s, alex.cursor, "pick-")
                        time.sleep(0.55 if "touch" in size else 0)
                if leave == "Escape":
                    alex.cmd("key", "Escape")
                else:
                    click_row(s, leave, alex.cursor)
                left = sheet(s, alex.cursor)
                assert left is None or (leave == "back" and f"card-{w}" in mine_rows(s, alex.cursor)), (leave, left)
                alex.cmd("sheet", "close")
                assert (shared(s, w), s.cmd("people")["people"][-1].get("gives")) == before, (size, said, leave)
    s.alive()


def test_share_page_as_everyone_again(s):
    """Where it comes from is said below the name, and it goes back to that as it does today."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = Told(s, alex.cursor).new("diary")
    for size in ("1200x760", "390x844@2+touch", "320x640@2+touch"):
        s.cmd("audience", alex.id, "size", size)
        alex.cmd("sheet", "mine", w)
        few = size.startswith("320")
        assert status(s, alex, kim.who).endswith("as everyone") and status(s, alex, 0) == "Default for this window"
        if few:
            click_row(s, f"let-{kim.who}", alex.cursor)
            assert mine_rows(s, alex.cursor)["pick-undo"]["on"]
        click_row(s, f"set-{kim.who}-see", alex.cursor)
        assert shared(s, w)["people"] == {str(kim.who): "see"} and not mine_rows(s, alex.cursor, "pick-")
        row = mine_rows(s, alex.cursor)[f"let-{kim.who}"]
        assert row["said"] and status(s, alex, kim.who).endswith("own setting"), (size, row)
        time.sleep(0.55)
        click_row(s, f"let-{kim.who}", alex.cursor)
        undo = mine_rows(s, alex.cursor)["pick-undo"]
        assert undo["label"] == "Use the default for this window" and not undo["on"], undo
        click_row(s, "pick-undo", alex.cursor)
        assert shared(s, w)["people"] == {} and status(s, alex, kim.who).endswith("as everyone"), shared(s, w)
        # What is as for everyone follows that; what was said of somebody does not.
        s.cmd("person", "everyone", "shared", w, "box")
        wait_for(lambda: mine_rows(s, alex.cursor)[f"let-{kim.who}"]["value"] == "box" or
                 marked(s, alex, kim.who) == ["box"], "it to follow")
        s.cmd("person", "everyone", "shared", w, "default")
        alex.cmd("sheet", "close")
    s.alive()


def test_share_page_for_who_cannot_be_given_it(s):
    """An admin has all of it, without buttons. What an agent or somebody who is limited cannot
    have is there, grey, with the reason; and who may not share the window has no buttons at all."""
    alex, kim, ada = Own(s, "Alex"), Own(s, "Kim"), Own(s, "Ada")
    w = Told(s, alex.cursor).new("diary")
    s.cmd("person", ada.who, "admin", "on")
    share, _ = lend(s, "windows=all", "claude")
    agent = next(p["id"] for p in s.cmd("people")["people"] if p["cursor"] == share["cursor"])
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    alex.cmd("sheet", "mine", w)
    assert status(s, alex, ada.who) == "Admin · can do everything"
    assert not rows(f"set-{ada.who}-") and f"let-{ada.who}" not in rows(), rows()
    assert rows()[f"status-{kim.who}"]["y"] < rows()[f"status-{ada.who}"]["y"] < rows()["status-0"]["y"]
    assert status(s, alex, agent).startswith("Agent · ")
    click_row(s, f"set-{agent}-see", alex.cursor)
    assert shared(s, w)["people"] == {str(agent): "see"}
    # A guest has what an admin lets them have, whatever is for everyone: and that is nothing yet.
    s.cmd("audience", "new", "input=off", screen_name(s), 1, "Robin")
    guest = next(p["id"] for p in s.cmd("people")["people"] if p["name"] == "Robin")
    button = wait_for(lambda: rows().get(f"set-{guest}-type"), "the guest on the page", timeout=4)
    assert not button["enabled"] and button["value"], button
    assert rows()[f"let-{guest}"]["label"] == "Nothing  ›" and status(s, alex, guest).lower().endswith("as invited"), rows()
    time.sleep(0.55)  # (what has only just come there is not pressed)
    click_row(s, f"let-{guest}", alex.cursor)
    for name in ("see", "type"):
        one, other = rows()[f"set-{guest}-{name}"], rows()[f"pick-{name}"]
        assert not one["enabled"] and not other["enabled"] and one["value"] == other["value"], (one, other)
    alex.cmd("key", "Escape")
    # An admin lets both only look.
    for cursor in (share["cursor"], kim.cursor):
        level(s, cursor, "level", "see")
    for who in (agent, kim.who):
        wait_for(lambda: not rows()[f"set-{who}-type"]["enabled"], "that to be shut", timeout=4)
        button = rows()[f"set-{who}-type"]
        assert button["value"] in ("An admin does not let them", "This agent can look only"), button
        before = shared(s, w)
        time.sleep(0.55)
        alex.cmd("click", button["x"] + button["width"] // 2, button["y"] + button["height"] // 2)
        assert shared(s, w) == before and not rows("pick-"), shared(s, w)
        click_row(s, f"set-{who}-box", alex.cursor)
        assert shared(s, w)["people"][str(who)] == "box"
    # Kim becomes an admin with the switches open.
    click_row(s, f"let-{kim.who}", alex.cursor)
    s.cmd("person", kim.who, "admin", "on")
    wait_for(lambda: f"let-{kim.who}" not in rows() and not rows("pick-"), "them to be an admin there", timeout=4)
    s.cmd("person", kim.who, "admin", "off")
    # It is not for Kim to share; and not any more for Alex what an admin has settled.
    kim.cmd("sheet", "mine", w)
    told = sheet(s, kim.cursor)
    assert not told or not [r for r in told["rows"] if r["id"].startswith(("set-", "let-", "stop"))], told
    level(s, "everyone", "window", w, "see")
    wait_for(lambda: not rows("set-") and not [r for r in rows("let-").values() if r["enabled"]], "it to be settled", timeout=4)
    assert rows()["let-0"]["label"] == "View only" and "done" in rows() and "stop" not in rows(), rows()
    s.alive()


def test_share_page_with_nobody_here(s):
    """It begins with everyone else then. Who is not here now comes below that."""
    alex = Desk(s)
    w = Told(s, alex.cursor).new("diary")
    alex.cmd("sheet", "mine", w)
    assert "Nobody else is here now." in words(s, alex) and "Been here" not in words(s, alex), words(s, alex)
    assert marked(s, alex, 0) == ["more"] and "done" in mine_rows(s, alex.cursor)
    kim = Own(s, "Kim")
    wait_for(lambda: f"set-{kim.who}-see" in mine_rows(s, alex.cursor), "Kim on the page", timeout=4)
    assert "Nobody else is here now." not in words(s, alex)
    time.sleep(0.55)
    click_row(s, f"set-{kim.who}-see", alex.cursor)
    s.cmd("audience", kim.id, "end")
    wait_for(lambda: status(s, alex, kim.who) == "Not here now · own setting", "Kim to go", timeout=4)
    alex.cmd("sheet", "close")
    alex.cmd("sheet", "mine", w)
    rows = mine_rows(s, alex.cursor)
    assert "Nobody else is here now." in words(s, alex) and "Been here" in words(s, alex), words(s, alex)
    assert status(s, alex, kim.who) == "Own setting" and rows[f"status-{kim.who}"]["y"] > rows["status-0"]["y"], rows
    click_row(s, f"set-{kim.who}-box", alex.cursor)
    assert shared(s, w)["people"] == {str(kim.who): "box"}
    s.alive()


def test_share_page_while_people_come_and_go(s):
    """Nothing that is pressed is ever for another one than was under the finger: who goes keeps
    the place, who comes is put below, and just then no press counts."""
    alex, kim, robin = Own(s, "Alex", "390x844@2", touch=True), Own(s, "Kim"), Own(s, "Robin")
    w = Told(s, alex.cursor).new("diary")
    rows = lambda: mine_rows(s, alex.cursor)
    alex.cmd("sheet", "mine", w)
    middle = lambda r: (r["x"] + r["width"] // 2, r["y"] + r["height"] // 2)
    at = {i: middle(r) for i, r in rows().items()}
    target = f"set-{robin.who}-box"
    alex.cmd("move", *at[target])
    alex.cmd("button", "left", "down")
    s.cmd("audience", kim.id, "end")  # (Kim is above)
    wait_for(lambda: status(s, alex, kim.who).startswith("Not here now"), "Kim to go", timeout=4)
    assert middle(rows()[target]) == at[target] and middle(rows()["let-0"]) == at["let-0"]
    alex.cmd("button", "left", "up")
    assert set(shared(s, w)["people"]) <= {str(robin.who)}, shared(s, w)
    s.cmd("person", robin.who, "shared", w, "default")
    # Lee comes where Everyone else was. With the finger down already, and just before it.
    alex.cmd("move", *at["let-0"])
    alex.cmd("button", "left", "down")
    lee = Own(s, "Lee")
    wait_for(lambda: f"let-{lee.who}" in rows(), "Lee on the page", timeout=4)
    alex.cmd("button", "left", "up")
    alex.cmd("click", *at["let-0"])
    at_lee = rows()[f"set-{lee.who}-type"]
    alex.cmd("click", *middle(at_lee))
    assert middle(rows()[target]) == at[target] and rows()["let-0"]["y"] > at_lee["y"]
    assert shared(s, w) == {"everyone": None, "people": {}} and not mine_rows(s, alex.cursor, "pick-"), shared(s, w)
    time.sleep(0.55)
    alex.cmd("click", *middle(rows()[f"set-{lee.who}-type"]))
    assert shared(s, w)["people"] == {str(lee.who): "use"}, shared(s, w)
    # Kim is back in the place they had.
    again = Own(s, "Kim")
    if again.who == kim.who:
        wait_for(lambda: status(s, alex, kim.who).startswith("Here now"), "Kim again", timeout=4)
        assert middle(rows()[f"set-{kim.who}-see"]) == at[f"set-{kim.who}-see"]
    s.alive()


def test_share_page_and_a_second_tap(s):
    """A second tap in the same place is never for what the first has put there."""
    alex, kim = Own(s, "Alex", "390x844@2", touch=True), Own(s, "Kim")
    w = Told(s, alex.cursor).new("diary")
    rows = lambda: mine_rows(s, alex.cursor)

    def twice(name):
        row = rows()[name]
        where = row["x"] + row["width"] // 2, row["y"] + row["height"] // 2
        alex.cmd("click", *where)
        alex.cmd("click", *where)
        time.sleep(0.55)
    alex.cmd("sheet", "mine", w)
    click_row(s, "let-0", alex.cursor)
    time.sleep(0.55)
    assert "more" in rows() and shared(s, w)["everyone"] is None, rows()
    twice("more")
    assert "pick-close" in rows() and shared(s, w)["everyone"] is None, shared(s, w)
    alex.cmd("key", "Escape")
    for name in ("set-0-box", "set-0-see", "set-0-type"):
        click_row(s, "let-0", alex.cursor)
        time.sleep(0.55)
        twice(name)
        assert shared(s, w) == {"everyone": LEVELS[name[6:]], "people": {}} and not mine_rows(s, alex.cursor, "pick-")
    twice("stop")
    assert shared(s, w)["everyone"] == "nothing" and "share-back" in rows(), shared(s, w)
    twice(f"set-{kim.who}-see")
    assert shared(s, w)["people"] == {str(kim.who): "see"}
    s.alive()


def test_share_page_at_home(s):
    """On a desktop of somebody's own it says who may come there first; what is set here is only
    for them."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    app = Told(s, alex.cursor)
    w = app.new("diary")
    assert s.windows()[w]["home"] == alex.who
    alex.cmd("sheet", "mine", w)
    rows = lambda: mine_rows(s, alex.cursor)
    assert "This desktop is private." in words(s, alex) and {"home-who", "done"} <= set(rows()), rows()
    assert not [i for i in rows() if i.startswith(("set-", "let-"))], rows()
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "use")
    wait_for(lambda: f"set-{kim.who}-see" in rows(), "Kim on the page", timeout=4)
    assert "These settings apply to people with access to" in words(s, alex) and "home-who" in rows()
    assert "let-0" not in rows(), "nobody else comes there"
    time.sleep(0.55)
    kim.cmd("desktop", "home", alex.who)
    for name in ("see", "type", "box"):
        click_row(s, f"set-{kim.who}-{name}", alex.cursor)
        assert shared(s, w)["people"] == {str(kim.who): LEVELS[name]} and marked(s, alex, kim.who) == [name]
        spot = kim.spot("diary") if name == "see" else spot
        assert has(app, kim, "diary", spot) == (name != "box", {"button", "key"} if name == "type" else set()), name
    level(s, "everyone", "desktop", f"home:{alex.who}", 1, "see")
    wait_for(lambda: "let-0" in rows(), "the others", timeout=4)
    s.alive()


def test_share_page_with_the_keys(s):
    """The arrows begin at what holds for the first one, go through the buttons, and Enter
    presses; Escape goes one step back at a time."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = Told(s, alex.cursor).new("diary")
    s.cmd("person", kim.who, "shared", w, "see")
    alex.cmd("sheet", "mine", w)
    at = lambda: sheet(s, alex.cursor)["at"]
    alex.cmd("key", "Down")
    assert at() == f"set-{kim.who}-see", at()
    alex.cmd("key", "Right")
    assert at() == f"set-{kim.who}-type", at()
    alex.cmd("key", "Return")
    assert shared(s, w)["people"] == {str(kim.who): "use"} and at() == f"set-{kim.who}-type"
    alex.cmd("key", "Right")
    assert at() == f"let-{kim.who}"
    alex.cmd("key", "Return")
    assert "pick-type" in mine_rows(s, alex.cursor)
    alex.cmd("key", "Escape")
    assert at() == f"let-{kim.who}" and not mine_rows(s, alex.cursor, "pick-")
    for key, want in (("Left", f"set-{kim.who}-type"), ("Left", f"set-{kim.who}-see"), ("Left", f"set-{kim.who}-box"),
                      ("Down", "set-0-box"), ("Return", "set-0-box")):
        alex.cmd("key", key)
        assert at() == want, (key, at(), want)
    assert shared(s, w) == {"everyone": "box", "people": {str(kim.who): "use"}}, shared(s, w)
    for _ in range(6):
        if at() != "done":
            alex.cmd("key", "Down")
    assert at() in ("done", "stop", "share-back"), at()
    if at() != "done":
        alex.cmd("key", "Right")
    assert at() == "done", at()
    alex.cmd("key", "Return")
    assert sheet(s, alex.cursor) is None
    # By finger, or on a narrow screen: the choices come up, and go when one is made.
    s.cmd("audience", alex.id, "size", "390x844@2+touch")
    alex.cmd("sheet", "mine", w)
    click_row(s, "let-0", alex.cursor)
    alex.cmd("key", "Down")
    assert at() == "set-0-box", at()
    alex.cmd("key", "Down")
    alex.cmd("key", "Return")
    assert shared(s, w)["everyone"] == "see" and at() == "let-0", (shared(s, w), at())
    s.alive()


def check_layout(s, alex, size):
    page = sheet(s, alex.cursor)
    rows = [r for r in page["rows"] if r["width"] and r["kind"] not in ("line", "plate", "text", "header")]
    left, right = page["x"], page["x"] + page["width"]
    for r in rows:
        assert left <= r["x"] and r["x"] + r["width"] <= right, (size, r, left, right)
        if r["kind"] in ("choice", "button") and r["enabled"] and r["id"] != "home-who":
            assert r["height"] >= (44 if "touch" in size else 30), (size, r)
    shown = [r for r in rows if r["visible"] and r["id"]]
    for i, a in enumerate(shown):
        for b in shown[i + 1:]:
            assert not alike(a, b), (size, a, b)


def test_share_page_fits(s):
    """On small and large screens, with one, three and eight people: all of it is within the page
    and apart, and the first one's buttons are in sight at once, also on a phone on its side."""
    alex = Own(s, "Alex")
    app = Told(s, alex.cursor)
    w = app.new("long")
    app.do("call", "long", "A_rather_long_name_of_what_is_in_there.txt")
    people = []
    for many in (1, 3, 8):
        while len(people) < many:
            people.append(Own(s, ("Kim", "Robin", "Maximiliane of the Mountains")[len(people) % 3] +
                              str(len(people)), "320x240"))
        s.cmd("person", people[-1].who, "shared", w, "use+close")
        for size in SIZES:
            size += "" if size == "1440x900" else "+touch"
            s.cmd("audience", alex.id, "size", size)
            alex.cmd("sheet", "mine", w)
            check_layout(s, alex, size)
            rows, who = mine_rows(s, alex.cursor), people[0].who
            first = [r for i, r in rows.items() if r["who"] == who and r["kind"] == "choice"]
            page = sheet(s, alex.cursor)
            assert len(first) == (1 if size.startswith("320") else 4), (size, first)
            for r in first + [rows["done"]]:
                assert r["visible"] and r["y"] >= page["y"] and r["y"] + r["height"] <= page["y"] + page["height"], (size, r)
            for p in people:
                assert f"let-{p.who}" in rows, (size, p.who)
            if "touch" in size:
                click_row(s, "let-0", alex.cursor)
                told = mine_rows(s, alex.cursor)
                for name in ("set-0-box", "set-0-see", "set-0-type", "more"):
                    assert told[name]["visible"] and told[name]["height"] >= 44, (size, told[name])
            alex.cmd("sheet", "close")
    s.alive()
