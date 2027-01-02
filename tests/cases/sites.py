"""The address of a site, typed in Apps: what is one, which browser opens it, and how to add it."""
import os
import shutil
import tempfile

from support import Own, lend, level, middle, sheet, sheet_row, wait_for

TOOLS = os.path.join(tempfile.gettempdir(), f"qoo-sites-{os.getpid()}")
OPENS = "x-scheme-handler/http;x-scheme-handler/https;"


class Computer:
    """One with just what a test installs on it. A browser here writes down what it is given."""

    def __init__(self, s, *browsers, tools=("xdg-desktop-menu", "xdg-icon-resource")):
        self.s = s
        self.apps, self.config = (os.path.join(s.dir, name) for name in (".local/share/applications", ".config"))
        shutil.rmtree(TOOLS, ignore_errors=True)
        for path in (TOOLS, self.apps, self.config):
            os.makedirs(path, exist_ok=True)
        for name in ("sh", "foot"):
            os.symlink(shutil.which(name), os.path.join(TOOLS, name))
        for name in tools:
            self.program(name, "")
        for name in browsers:
            self.browser(name)

    def program(self, name, does):
        path = os.path.join(TOOLS, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + does)
        os.chmod(path, 0o755)

    def browser(self, name, words="%U", called=None, more=""):
        log = os.path.join(TOOLS, "opened-" + name)
        self.program(name, f"{{ printf '%s\\n' \"$@\"; echo ----; }} >> {log}\n"
                           f"[ ! -e {TOOLS}/window ] || exec foot -a {name} -T {name}\n")
        self.app(name, called or name.capitalize(), f"{name} {words}", OPENS, more)

    def app(self, name, called, command, opens="", more=""):
        with open(os.path.join(self.apps, name + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={called}\nExec={command}\nMimeType={opens}\n{more}")

    def default(self, ids, where="mimeapps.list"):
        with open(os.path.join(self.config, where), "w") as f:
            f.write(f"[Added Associations]\nx-scheme-handler/https=wrong.desktop;\n\n"
                    f"[Default Applications]\nx-scheme-handler/https={ids}\n")

    def opened(self, name="chromium"):
        """What that browser was started with, each time."""
        try:
            with open(os.path.join(TOOLS, "opened-" + name)) as f:
                return [words.split("\n")[:-1] for words in f.read().split("----\n")[:-1]]
        except FileNotFoundError:
            return []

    def done(self):
        self.s.alive()
        shutil.rmtree(TOOLS)


def on_it(test):
    """(Nothing that the machine of the tests has installed is seen.)"""
    test.env = {"PATH": TOOLS, "XDG_DATA_DIRS": TOOLS + "/none", "XDG_CONFIG_DIRS": TOOLS + "/none",
                "XDG_CURRENT_DESKTOP": None, "XDG_CONFIG_HOME": None, "XDG_DATA_HOME": None}
    return test


def search(s, text, cursor=1):
    """Apps, opened anew, with that typed."""
    s.cmd("launcher", cursor, "close")
    s.cmd("launcher", cursor, "open")
    s.type(cursor, text)
    return sheet(s, cursor)


def press(s, row, cursor=1):
    told = sheet(s, cursor)
    s.cmd("click", cursor, told["x"] + 90, told["first_row_y"] + told["row_height"] * row + 22)


@on_it
def test_what_is_the_address_of_a_site(s):
    """Names, numbers and whole addresses are, and the row has what will be opened. Commands,
    files with a path, other kinds of address and passwords are not."""
    it = Computer(s, "chromium")
    s.cmd("launcher", 1, "open")

    def address(text):
        s.cmd("key", 1, "ctrl+u")
        s.type(1, text)
        told = sheet(s)
        assert told["query"] == text, told
        return (told["site"] or {}).get("address")

    for text in ("mail.example.com", "example.com/", "EXAMPLE.com:8443/a/b?x=1&y=2#end", "a-b.example.co.uk",
                 "example.com?q=it's", "пример.рф", "bücher.example/straße", "例え.テスト", "xn--e1afmkfd.xn--p1ai",
                 "192.0.2.20", "192.0.2.20:8080/x", "[2001:db8::1]:8080/", "example.com.", "example.com/a@b:c"):
        assert address(text) == "https://" + text, (text, address(text))
    for text in ("localhost", "localhost:3000/x", "app.localhost:3000", "127.0.0.1:8080", "127.1.2.3", "[::1]:9000"):
        assert address(text) == "http://" + text, (text, address(text))
    for text in ("http://example.com", "https://localhost:3000", "http://printer/", "https://intranet:8443/a",
                 "https://example.com/$(date)`x`;&|'\"<>!"):
        assert address(text) == text, (text, address(text))
    assert address("HTTPS://Example.com/A") == "https://Example.com/A"
    assert address("  example.com ") == "https://example.com"
    for text in ("firefox", "foot -T example.com", "example.com and more", "1.2.3", "3.14", "999.1.1.1", "e.g", "a..b.com",
                 ".config", "./run.sh", "../example.com", "/etc/hosts.conf", "~/notes.txt", "-x.com", "x-.com", "example.c0m",
                 "example.com:", "example.com:0", "example.com:70000", "example.com:80a", "example.com\\@evil.example",
                 "user@example.com", "alex:secret@example.com", "https://alex:secret@example.com/", "https://alex@example.com",
                 "file:///etc/passwd", "file:x.com", "javascript:alert(1)", "javascript:1", "data:text/html,x.com", "chrome://settings",
                 "lmnop://settings", "about:blank", "view-source:https://example.com", "ftp://example.com", "mailto:a@example.com",
                 "https:", "https://", "https:///x", "http:example.com", "https://a b.com", "[::1", "[1.2.3.4]", "[zz]", "https://[]/",
                 "example.com/\u202egpj", "exam\u00adple.com", "a|b.com", "$(x).com", "x" * 64 + ".com", "x=1.com"):
        assert address(text) is None, (text, address(text))
    # As long as the field lets it be; and a file's name is one too, for want of anything better.
    longest = "example.com/" + "x" * 243
    assert address(longest) == "https://" + longest and address("notes.txt") == "https://notes.txt"
    assert not it.opened() and not s.windows()
    it.done()


@on_it
def test_a_site_comes_after_what_matches(s):
    """What is open and what is installed is first. A program with that very name is one, and an
    address is no command: then there is only the browser."""
    it = Computer(s, "chromium")
    it.app("wiki", "wiki.example.org", "foot -T wiki")
    s.cmd("spawn", 1, text="foot -T 'About wiki.example.org'")
    wait_for(s.windows, "the window")
    told = search(s, "wiki.example.org")
    assert (told["results"], told["first_window"], told["site"]["row"], told["site"]["add_row"]) == (["wiki.example.org"], 1, 2, 3), told
    assert told["run_row"] == -1 and told["selected"] == 0
    told = search(s, "example.org")
    assert (told["first_window"], told["site"]["row"]) == (0, 2), told
    told = search(s, "https://other.example/?a=1&b=2")
    assert (told["site"]["row"], told["site"]["add_row"], told["run_row"], told["results"]) == (0, 1, -1, []), told
    it.program("backup.sh", f"echo ran > {TOOLS}/ran")
    told = search(s, "backup.sh")
    assert (told["run_row"], told["runs"], told["site"]["row"]) == (0, True, 1), told
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(TOOLS + "/ran"), "the program")
    told = search(s, "no-such-thing")
    assert told["site"] is None and (told["run_row"], told["runs"]) == (0, False)
    assert not it.opened()
    it.done()


@on_it
def test_a_site_opens_in_the_browser(s):
    """It is one argument, whatever is in it, where the browser wants it. Until then nothing
    is started. If it is running they get a window of their own."""
    it = Computer(s)
    it.browser("chromium", "--name=%c --at %U --last", "Chromium Web Browser")
    hard = "https://example.com/it's/$HOME/`id`/$(id);id&id|id/\"q\"/%20/%U/é/*?a=~&b=#!x"
    told = search(s, hard)
    assert told["site"]["browser"] == "Chromium" and told["site"]["note"] == ""
    s.cmd("key", 1, "Down")
    s.cmd("key", 1, "Return")  # (how to add it)
    s.cmd("key", 1, "Left")
    s.cmd("key", 1, "Return")  # (and back)
    told = sheet(s)
    assert (told["query"], told["selected"]) == (hard, 1) and not it.opened() and not s.windows(), told
    s.cmd("key", 1, "Up")
    s.cmd("key", 1, "Return")
    wait_for(it.opened, "the browser")
    assert it.opened() == [["--name=Chromium Web Browser", "--at", hard, "--last"]] and sheet(s) is None

    # The window is theirs, as one of any app is.
    open(TOOLS + "/window", "w").close()
    kim = Own(s, "Kim", home=True)
    search(s, "example.com", kim.cursor)
    press(s, 0, kim.cursor)
    wait_for(s.windows, "its window")
    (window,) = s.windows().values()
    assert window["opened_by"] == kim.who and kim.now()["home"] == kim.who, window
    search(s, hard)
    s.cmd("key", 1, "Return")
    wait_for(lambda: len(it.opened()) == 3, "another window")
    assert it.opened()[2] == ["--name=Chromium Web Browser", "--at", "--last", "--new-window", hard]
    it.done()


@on_it
def test_which_browser_opens_a_site(s):
    """The one that is the default, or else the first that there is: one that can make apps of
    sites, if any can. None is started to find that out, and none is no browser."""
    it = Computer(s)
    told = search(s, "example.com")
    assert told["site"] == {"row": 0, "add_row": -1, "address": "https://example.com", "browser": "", "note": ""}
    s.cmd("key", 1, "Return")
    assert sheet(s)["query"] == "example.com"  # (the row says so, and does nothing)

    def browser():
        site = search(s, "example.com")["site"]
        return site["browser"], site["add_row"] >= 0

    # Only Firefox: it opens it, and there is nothing to be told about adding it.
    it.browser("firefox", "%u", more="Actions=new-window;\n\n[Desktop Action new-window]\nName=New\nExec=firefox --new-window %u\n")
    assert browser() == ("Firefox", False)
    s.cmd("key", 1, "Return")
    wait_for(lambda: it.opened("firefox"), "Firefox")
    it.browser("vivaldi", "")  # (it has no place for an address: that is the last of its words)
    it.app("aa-mail", "Aa mail", "chromium-mail %U")
    assert browser() == ("Vivaldi", True)
    s.cmd("key", 1, "Return")
    wait_for(lambda: it.opened("vivaldi"), "Vivaldi")
    assert it.opened("firefox") == it.opened("vivaldi") == [["https://example.com"]]
    it.browser("odd", "--say '%u is it' %f")
    it.default("gone.desktop;odd.desktop;vivaldi.desktop;")
    assert browser() == ("Odd", False)
    s.cmd("key", 1, "Return")
    wait_for(lambda: it.opened("odd"), "the default")
    assert it.opened("odd") == [["--say", " is it", "https://example.com"]]
    it.default("firefox.desktop", "qoo-mimeapps.list")  # (what is said of qoo comes before it)
    assert browser() == ("Firefox", False)
    it.done()


@on_it
def test_how_to_add_a_site(s):
    """The page has the site, the browser, the words of its menu and whose sign-in it is. Back
    leads to what was typed. Keys, a pointer and a finger all do it, and a phone has room for it."""
    it = Computer(s, "chromium")
    search(s, "mail.example.com/inbox")
    press(s, 1)
    page = sheet(s)
    rows = {row["id"]: row for row in page["rows"]}
    assert page["title"] == "Add a site to Apps", page
    assert (rows["site"]["label"], rows["site"]["value"]) == ("mail.example.com/inbox", "Chromium")
    assert "“Cast, save, and share”" in rows["install"]["label"] and "“Install page as app…”" in rows["install"]["label"]
    assert "owner’s browser sign" in rows[""]["label"] and "missing" not in rows
    assert "from Apps" in rows["find"]["label"] and "restart" in rows["find"]["label"]
    back, go = rows["answer"]["cells"]
    assert (back["name"], go["name"]) == ("Back", "Open in Chromium")
    s.cmd("click", 1, *middle(back))
    told = sheet(s)
    assert (told["query"], told["caret"]) == ("mail.example.com/inbox", 22) and not it.opened(), told
    s.type(1, "/new")  # (and it goes on from there)
    assert sheet(s)["site"]["address"] == "https://mail.example.com/inbox/new"
    press(s, 1)
    s.cmd("key", 1, "Escape")
    assert sheet(s) is None and not it.opened()
    search(s, "http://mail.example.com")
    press(s, 1)
    assert sheet_row(s, "site")["label"] == "http://mail.example.com"  # (which is worth knowing)
    s.cmd("click", 1, *middle(sheet_row(s, "answer")["cells"][1]))
    wait_for(it.opened, "the browser")
    assert it.opened() == [["http://mail.example.com"]] and sheet(s) is None

    # Without xdg-utils it would not get into Apps: that comes first. And another browser's
    # menu is not described in words that nobody has looked up.
    os.remove(TOOLS + "/xdg-icon-resource")
    it.browser("brave-browser", called="Brave Web Browser")
    it.default("brave-browser.desktop")
    search(s, "example.com")
    press(s, 1)
    page = sheet(s)
    assert [row["id"] for row in page["rows"]][:3] == ["site", "missing", "open"], page
    assert "xdg-utils" in sheet_row(s, "missing")["label"] and "Cast" not in sheet_row(s, "install")["label"]
    assert sheet_row(s, "answer")["cells"][1]["name"] == "Open in Brave"

    # On a phone, either way up: all of it is there, within the screen.
    kim = Own(s, "Kim", "390x750", home=True, touch=True)
    for size in ("390x750", "844x390"):
        w, h = map(int, size.split("x"))
        s.cmd("audience", kim.id, "size", size)
        told = search(s, "mail.example.com", kim.cursor)
        rows = told["first_row_y"] + 3 * told["row_height"]  # (the third is what is said below them)
        assert told["site"]["note"] and rows <= told["y"] + told["height"] <= h, told
        press(s, 1, kim.cursor)
        for now in ((w, h), (h, w)):  # (and it is turned while it is open)
            s.cmd("audience", kim.id, "size", "%dx%d" % now)
            page = sheet(s, kim.cursor)
            assert 8 <= page["x"] and page["x"] + page["width"] <= now[0] - 8 and page["y"] + page["height"] <= now[1], page
            assert abs(2 * page["x"] + page["width"] - now[0]) < 3, page
            cells = sheet_row(s, "answer", kim.cursor)["cells"]
            assert len(cells) == 2 and all(row["visible"] for row in page["rows"]), page
            assert all(c["x"] >= page["x"] and c["x"] + c["width"] <= page["x"] + page["width"] and c["height"] >= 36 for c in cells)
        s.cmd("click", kim.cursor, *middle(cells[0]))
        assert sheet(s, kim.cursor)["query"] == "mail.example.com"
    it.done()


@on_it
def test_who_may_open_a_site(s):
    """Whoever may open apps, and nobody else: it is asked again when they choose to. Whose
    browser it is stands there for everybody but an admin, and what they type is theirs."""
    it = Computer(s, "chromium")
    kim = Own(s, "Kim")
    assert search(s, "example.com")["site"]["note"] == ""
    told = search(s, "mail.example.com", kim.cursor)
    assert told["site"]["note"] == "This opens the computer owner’s browser and uses their sign-in."
    press(s, 2, kim.cursor)  # (that is not a row)
    assert sheet(s, kim.cursor)["query"] == "mail.example.com" and not it.opened()
    level(s, kim.cursor, "opens", "off")
    s.cmd("key", kim.cursor, "Return")
    assert not it.opened()
    told = search(s, "mail.example.com", kim.cursor)
    assert told["site"] is None and told["run_row"] == -1, told
    level(s, kim.cursor, "opens", "on")
    search(s, "mail.example.com", kim.cursor)
    press(s, 1, kim.cursor)
    assert sheet(s, kim.cursor)["title"] == "Add a site to Apps"
    level(s, kim.cursor, "opens", "off")
    wait_for(lambda: sheet(s, kim.cursor) is None, "the page to close")

    # An agent on loan: the same.
    share, agent = lend(s, "helper")
    who = share["cursor"]
    agent.cmd("launcher", who, "open")
    agent.cmd("type", who, text="mail.example.com")
    told = agent.cmd("launcher", who)["launcher"]
    assert told["site"]["row"] == 0 and told["site"]["note"], told
    agent.cmd("key", who, "Down")
    agent.cmd("key", who, "Return")
    page = agent.cmd("launcher", who)["launcher"]
    assert page["title"] == "Add a site to Apps" and not it.opened(), page
    agent.cmd("key", who, "Return")
    wait_for(it.opened, "the browser")
    agent.cmd("launcher", who, "open")
    agent.cmd("type", who, text="mail.example.com")
    level(s, who, "opens", "off")
    agent.cmd("key", who, "Return")
    agent.cmd("launcher", who, "close")
    agent.cmd("launcher", who, "open")
    agent.cmd("type", who, text="mail.example.com")
    told = agent.cmd("launcher", who)["launcher"]
    assert told["site"] is None and it.opened() == [["https://mail.example.com"]], told
    it.done()
