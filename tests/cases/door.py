"""The browser page, door, gate and sign-in."""
import asyncio
import base64
import contextlib
import gc
import glob
import gzip
import http.client
import io
import json
import os
import queue
import re
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.parse
import urllib.request

from support import (
    ROOT, qooctl, script, wait_for, read, expect_file, answer, panel_item, sheet, sheet_row, person, click_row,
    qooers, chosen_of, Wire, lend, screen_name, Told, titled, Browser, Own, Desk, at_desk_visit,
    tailscale, the_door, started_by, certificate, shot_image, Session,
)


def check_page_script(page):
    # Only the location of noVNC changes when the door serves the script.
    page = re.sub(rb"const viewerBundle = '/novnc/[0-9a-f]{16}/core/rfb\.js'", b"const viewerBundle = ''", page)
    original, count = re.subn(rb"/novnc/[0-9a-f]{16}/core/rfb\.js", b"/novnc/core/rfb.js", page)
    with open(os.path.join(ROOT, "collaboration", "door", "page", "page.js"), "rb") as file:
        assert count == 1 and original == file.read()


def test_door_page_files(s):
    """What the page asks for can be kept until the files change, compressed or plain."""
    page = shutil.copytree(os.path.join(ROOT, "collaboration", "door", "page"), os.path.join(s.dir, "page"))
    novnc = os.path.join(s.dir, "novnc")
    os.makedirs(os.path.join(novnc, "core"))
    rfb = shutil.copy("/usr/share/novnc/core/rfb.js", os.path.join(novnc, "core"))
    os.makedirs(os.path.join(novnc, "vendor", "lib"))
    # rfb imports display. Follow it into vendor, handle cycles and skip unused files.
    for name, body in (("core/display.js", "import '../vendor/lib/codec.js';"),
                       ("vendor/lib/codec.js", 'import view from "../../core/display.js";'),
                       ("vendor/lib/unused.js", "export default 42;")):
        with open(os.path.join(novnc, name), "w") as f:
            f.write(body)

    options = ("--page", page, "--novnc", novnc)
    door, port = the_door(s, *options)

    def get(path, encoding="identity", method="GET"):
        ask = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                     headers={"Accept-Encoding": encoding})
        with urllib.request.urlopen(ask, timeout=10) as reply:
            assert reply.status == 200, path
            return reply.read(), reply.headers

    def links():
        html = get("/")[0].decode()
        js = re.search(r'src="(/[0-9a-f]{16}/page\.js)"', html)[1]
        css = re.search(r'href="(/[0-9a-f]{16}/page\.css)"', html)[1]
        module = re.search(r"/novnc/[0-9a-f]{16}/core/rfb\.js", get(js)[0].decode())[0]
        prefix = module.removesuffix("core/rfb.js")
        hints = re.findall(r'<link rel="modulepreload" href="([^"]+)">', html)
        assert sorted(hints) == [prefix + "core/display.js", prefix + "vendor/lib/codec.js"], hints
        told = json.loads(get("/api/here")[0])
        assert told["page"] == js and "reader" not in told
        return {"/page.js": js, "/page.css": css, "/novnc/core/rfb.js": module}

    old = links()
    for plain, path in {"/": "/", **old}.items():
        body, headers = get(plain)
        assert headers["Cache-Control"] == "no-cache", plain
        uncompressed, headers = get(path, "gzip;q=0")
        assert uncompressed == body and "Content-Encoding" not in headers, path
        assert headers["Vary"] == "Accept-Encoding", path
        cache = "no-cache" if path == "/" else "private, max-age=31536000, immutable"
        assert headers["Cache-Control"] == cache, path
        packed, headers = get(path, "br, gzip")
        assert headers["Cache-Control"] == cache and headers["Vary"] == "Accept-Encoding", path
        assert headers["Content-Encoding"] == "gzip" and gzip.decompress(packed) == body, path
        empty, headers = get(path, "gzip", "HEAD")
        assert not empty and headers["Content-Encoding"] == "gzip" and int(headers["Content-Length"]) == len(packed), path

    # A page left open across a change can still load its modules. The script
    # itself changes because it imports the new version of noVNC.
    door.terminate()
    door.wait(timeout=10)
    for name in (rfb, os.path.join(page, "page.css")):
        with open(name, "a") as file:
            file.write("\n/* changed */\n")
    door, port = the_door(s, *options)
    new = links()
    for plain, path in old.items():
        assert new[plain] != path, plain
        body, headers = get(path)
        assert headers["Cache-Control"] == "no-cache", path
        current = get(new[plain])[0]
        assert current == get(plain)[0]
        if plain == "/page.js":
            assert body != current and new[plain].encode() in body and b"Open qoo again" in body
            assert b"location.reload()" in body and b"sessionStorage" in body
        else:
            assert body == current, path

    # Walk the installed files independently. Every reachable file must occur
    # exactly once in the preload graph and in any generated bundle.
    door.terminate()
    door.wait(timeout=10)
    door, port = the_door(s)
    page = get("/page.js")[0].decode()
    entry = re.search(r"import\('(/novnc/[0-9a-f]{16}/core/rfb\.js)'\)", page)[1]
    prefix = entry.removesuffix("core/rfb.js")
    hints = re.findall(r'<link rel="modulepreload" href="([^"]+)">', get("/")[0].decode())
    assert all(path.startswith(prefix) for path in hints)
    included = ["core/rfb.js"] + [path.removeprefix(prefix) for path in hints]
    assert get(entry)[0] == get("/novnc/core/rfb.js")[0]
    bundle = re.search(r"const viewerBundle = '([^']*)'", page)[1]
    if prefix == "/novnc/29bb9ee821374b4f/":  # The reviewed 1.6.0-2 release
        assert bundle
    if bundle:
        body, headers = get(bundle, "gzip")
        assert headers["Cache-Control"] == "private, max-age=31536000, immutable"
        source = gzip.decompress(body).decode()
        assert not re.search(r"^(?:import |export (?!default \$m))", source, re.M)
        assert "Mozilla Public License 2.0" in source
        assert sorted(re.findall(r"^// /novnc/(\S+\.js)$", source, re.M)) == sorted(included)
    seen, pending = set(), ["core/rfb.js"]
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        with open(os.path.join("/usr/share/novnc", path)) as module:
            for relative in re.findall(r"""^import .*?['"]([^'"]+)['"]""", module.read(), re.M):
                pending.append(urllib.parse.urljoin(path, relative))
    assert sorted(included) == sorted(seen), included

    # After an upgrade, never serve yesterday's bundle under its immutable name.
    if bundle:
        door.terminate()
        door.wait(timeout=10)
        changed = os.path.join(s.dir, "changed")
        for folder in ("core", "vendor"):
            shutil.copytree("/usr/share/novnc/" + folder, os.path.join(changed, folder))
        with open(os.path.join(changed, "core/display.js"), "a") as file:
            file.write("\nimport './added.js';\n")
        with open(os.path.join(changed, "core/added.js"), "w") as file:
            file.write("export default true;\n")
        door, port = the_door(s, "--novnc", changed)
        updated = get("/page.js")[0].decode()
        assert "const viewerBundle = ''" in updated and prefix not in updated
        assert b"/core/added.js" in get("/")[0]
        plain, headers = get(bundle)
        assert headers["Cache-Control"] == "no-cache" and plain == get("/novnc/core/rfb.js")[0]
    s.alive()


def test_door_connection(s):
    """One connection serves several files and checks who may be told about people each time."""
    alex = "127.0.0.3"
    port, *_ = door_with_a_sign_in(s, {alex: machine(alex, 8, "alex@example.com", "Alex")})
    who = s.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
    s.cmd("person", who, "enter", "on")

    def get(line, path, connection):
        line.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: {connection}\r\n"
                     "Accept-Encoding: gzip\r\n\r\n".encode())
        with http.client.HTTPResponse(line) as reply:
            reply.begin()
            assert reply.status == 200 and reply.headers["Connection"] == connection, path
            if path == "/api/here":
                assert "Content-Encoding" not in reply.headers and reply.headers["Cache-Control"] == "no-store"
                return json.load(reply)
            return gzip.decompress(reply.read())

    with socket.create_connection(("127.0.0.1", port), 10, (alex, 0)) as line:
        assert b"Open my view" in get(line, "/", "keep-alive")
        check_page_script(get(line, "/page.js", "close"))
        assert line.recv(1) == b""
    with socket.create_connection(("127.0.0.1", port), 10, (alex, 0)) as line:
        told = get(line, "/api/here", "keep-alive")
        assert told["you"]["state"] == "in" and told["people"], told
        s.cmd("person", who, "enter", "off")
        told = get(line, "/api/here", "close")
        assert told["you"]["state"] == "out" and told["people"] == [], told
        assert line.recv(1) == b""
    # An ambiguous or unfinished request cannot become the next one.
    for extra, status in (("Content-Length: 1\r\n\r\nx", 400),
                          ("Content-Length: 0\r\nContent-Length: 0\r\n\r\n", 400),
                          ("Transfer-Encoding: chunked\r\n\r\n", 400),
                          ("\r\nGET /page", 200)):
        with socket.create_connection(("127.0.0.1", port), 10, (alex, 0)) as line:
            line.sendall(f"GET / HTTP/1.1\r\nHost: localhost\r\n{extra}".encode())
            with http.client.HTTPResponse(line) as reply:
                reply.begin()
                assert reply.status == status and reply.headers["Connection"] == "close", extra
                reply.read()
            assert line.recv(1) == b""
    s.alive()


def test_door_beside_macs(s):
    """With both doors, the first request chooses one for the whole connection."""
    owner, guest = "127.0.0.2", "127.0.0.3"
    macs = os.path.join(s.dir, "macs-door")
    other = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"),
                              "--gate", macs, "--macs", "/bin/true"], env=s.env, text=True,
                             stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(other)
    assert other.stdout.readline().strip() == f"qoo-door: {macs}"
    port, *_ = door_with_a_sign_in(s, {owner: machine(owner, 7, "me@example.com", "Sam"),
                                      guest: machine(guest, 8, "alex@example.com", "Alex")}, "--macs", macs)
    origin = f"http://127.0.0.1:{port}"

    def ask(path, status, source=owner, first=False, method="GET", **headers):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=(source, 0))) as line:
            if not first:
                line.request("GET", "/")
                page = line.getresponse()
                assert page.status == 200 and b"Open my view" in page.read() and line.sock
            line.request(method, path, headers=headers)
            reply = line.getresponse()
            body = reply.read()
            assert reply.status == status, (path, reply.status)
            if status == 307:
                assert reply.headers["Location"] == path and reply.headers["Cache-Control"] == "no-store" and not body
            else:
                assert "Location" not in reply.headers
            if path != "/api/here":
                assert reply.headers["Connection"] == "close"
            if status == 200 and path in door.MAC_PAGE:
                assert reply.headers["Cache-Control"] == "no-store"
                assert reply.headers["Vary"] == "Accept-Encoding"
                if headers.get("Accept-Encoding") == "gzip":
                    assert reply.headers["Content-Encoding"] == "gzip"
                    return gzip.decompress(body)
                assert "Content-Encoding" not in reply.headers
            return body

    gate, door = script("qoo-gate"), script("qoo-door")
    for path in door.MAC_TARGETS | {"/mac?x", "/api/macs?x", "/mac/", "/mac.html", "/", "/ws", "/api/here"}:
        assert bool(gate.FOR_MACS.fullmatch(f"GET {path} HTTP/1.1\r\n".encode())) == (path in door.MAC_TARGETS)
    for path in (*door.MAC_PAGE, "/mac/app", "/api/macs"):
        ask(path, 307)
    for path in door.MAC_PAGE:
        plain = ask(path, 200, first=True)
        assert plain and plain == ask(path, 200, first=True, **{"Accept-Encoding": "gzip"})
        if path == "/mac":
            assert b"/mac.js" in plain
    assert "macs" in json.loads(ask("/api/macs", 200, first=True))
    ask("/mac?x", 404)
    ask("/mac?x", 404, first=True)
    # No need to wait for the body to send the browser to the right door.
    ask("/api/macs", 307, method="POST", Origin=origin, **{"Content-Length": "40"})
    ask("/api/macs", 403, method="POST")
    ask("/mac", 403, Origin="http://elsewhere.example")
    ask("/api/macs", 421, Host="elsewhere.example")
    ask("/mac", 403, **{"Sec-Fetch-Site": "cross-site"})
    headers = {"Tailscale-User-Login": "me@example.com", "X-Forwarded-For": owner}
    ask("/api/macs", 403, guest, **headers)
    told = json.loads(ask("/api/here", 200, guest, **headers))
    assert told["you"]["login"] == "alex@example.com" and not told["you"]["owner"] and "macs" not in told
    s.alive()


def test_one_address(s):
    """scripts/qoo-door: one address that everybody comes in by, each with a
    browser of their own, and has a screen of their own or joins the main one."""
    import urllib.error
    import urllib.request
    door = os.path.join(ROOT, "scripts", "qoo-door")
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 500, 350)
    a = s.terminal(1, typed)["id"]
    server = subprocess.Popen([sys.executable, "-B", door, "--listen", "127.0.0.1:0", "--stay", "2", "--name",
                               "qoo.example", "--most", "4"], env=s.env, text=True,
                              stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(server)
    port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def get(path, host=f"127.0.0.1:{port}", method="GET"):
        ask = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": host}, method=method)
        try:
            with urllib.request.urlopen(ask, timeout=10) as reply:
                return reply.status, reply.read(), reply.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def fetch(path):
        return get(path)[0]

    # What there is to be had, and nothing else.
    status, page, headers = get("/")
    assert status == 200 and b"Open my view" in page and "script-src 'self'" in headers["Content-Security-Policy"]
    assert get("/novnc/core/rfb.js")[0] == 200 and get("/page.js")[2]["Content-Type"].startswith("text/javascript")
    for path in ("/README.md", "/../README.md", "/%2e%2e/README.md", "/novnc/core/../../../../etc/passwd",
                 "/novnc/core/%2e%2e/%2e%2e/vnc.html", "/novnc/vnc.html", "/novnc/core/", "//etc/passwd"):
        assert fetch(path) == 404, path
    assert get("/", method="POST")[0] == 405
    assert get("/vnc.html?autoconnect=1")[1] == page  # (where it was before)
    # By its own names only.
    assert get("/", "qoo.example")[0] == get("/", f"localhost:{port}")[0] == 200
    assert get("/", "elsewhere.example")[0] == get("/api/here", f"elsewhere.example:{port}")[0] == 421
    for headers in ({"Origin": "http://elsewhere.example"}, {"Origin": None}, {"Origin": "null"},
                    {"Origin": "http://127.0.0.1:1"}, {"Host": "elsewhere.example", "Origin": "http://elsewhere.example"}):
        assert Browser(port, "screen=main", **headers).status in (403, 421), headers
    assert Browser(port, "screen=main", Upgrade="").status == 400
    assert len(s.cursors()) == 1
    # Two people come in, and each looks at another desktop.
    alex = Browser(port, "screen=own&name=Alex&width=1000&height=700")
    assert alex.status == 101 and "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in alex.head
    alex = alex.viewer()
    robin = Browser(port, "screen=own&name=Robin%20B&width=800&height=600").viewer()
    assert (alex.width, alex.height, robin.width, robin.height) == (1000, 700, 800, 600)
    people = lambda: {p["name"]: p for p in json.loads(get("/api/here")[1])["people"]}
    wait_for(lambda: {"Alex", "Robin B"} <= set(people()), "them to be here", timeout=5)
    their = {p["name"]: p for p in s.cmd("people")["people"]}
    cursor, other = their["Alex"]["cursor"], their["Robin B"]["cursor"]
    for c in (cursor, other):
        s.cmd("desktop", c, 1)
    wait_for(lambda: people()["Alex"]["desktop"] == "Desktop 1", "Alex on the public desktop")
    assert people()["1"]["admin"] and not people()["Alex"]["admin"]
    wait_for(lambda: s.cursors()[cursor]["devices"] and s.cursors()[other]["devices"], "their mice")
    at = lambda who: s.cursors()[who]["desktop"]
    item = lambda who, n: next((i["x"] + 8, i["y"] + 12) for i in s.cmd("panel", who)["items"]
                               if (i["kind"], i["id"]) == ("desktop", n))
    alex.click(*item(cursor, 2))
    robin.click(*item(other, 3))
    wait_for(lambda: (at(cursor), at(other)) == (2, 3), "each to be where they went")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    robin.click(*item(other, 1))
    wait_for(lambda: at(other) == 1, "them to be back")
    told = s.cmd("audience", their["Robin B"]["audience"], "see")
    w = next(w for w in told["windows"] if w["id"] == a)
    robin.click(round(w["x"] + 60), round(w["y"] + 60))
    wait_for(lambda: s.cursors()[other]["focus"] == a, "them to be in it")
    robin.type("from afar\n")
    expect_file(typed, "from afar\n")
    # Their window gets another size, and so does what they see.
    size = lambda: next((x["width"], x["height"]) for x in s.cmd("audiences")["audiences"]
                        if x["id"] == their["Alex"]["audience"])
    alex.s.send(1, b"size 900x640")
    wait_for(lambda: size() == (900, 640), "the other size")
    # And as sharp as that one is, if it says so, but not without end.
    sharp = lambda: next(x["dense"] for x in s.cmd("audiences")["audiences"] if x["id"] == their["Alex"]["audience"])
    assert sharp() == 1
    for said, much in (("390x750@3", 3), ("390x750@2.625", 3), ("390x750@1.25", 1), ("1440x800@2", 2),
                       ("1900x1000@2", 1), ("900x640@9", 3), ("900x640", 1)):
        alex.s.send(1, b"size " + said.encode())
        wide = tuple(int(n) for n in said.split("@")[0].split("x"))
        wait_for(lambda: size() == wide and sharp() == much, f"{said}: {size(), sharp()}")
    # A second one at the same screen gets it as it is. It is as big as they
    # need when the first one leaves.
    second = Browser(port, "screen=own&name=Alex&width=700&height=500").viewer()
    assert (second.width, second.height) == (900, 640) == size()
    second.s.send(1, b"size 720x520")
    alex.s.send(1, b"size 880x620")
    wait_for(lambda: size() == (880, 620), "the size of the first")
    alex.close()
    wait_for(lambda: size() == (720, 520), "the size of the one who is left")
    alex = second
    for nonsense in (b"size 1x", b"size", b"\xff\xfe", b"end"):
        alex.s.send(1, nonsense)
        if nonsense == b"size 1x":
            assert "How big" in alex.s.reason()
            break
    # Gone for a moment, they find it as they left it; for longer, and it goes.
    alex = Browser(port, "screen=own&name=Alex&width=900&height=640").viewer()
    assert s.cursors()[cursor]["desktop"] == 2
    alex.close()
    wait_for(lambda: cursor not in s.cursors(), "them to have gone", timeout=8)
    assert other in s.cursors() and a in s.windows()
    # (And when they come back, it is to where they were.)
    alex = Browser(port, "screen=own&name=Alex&width=900&height=640").viewer()
    cursor = next(p for p in s.cmd("people")["people"] if p["name"] == "Alex")["cursor"]
    assert at(cursor) == 2
    # The main screen, with a cursor of their own there. (The first to come has
    # the one that nobody has in their hand.)
    known = set(s.cursors())
    first = Browser(port, "screen=main").viewer()
    first.pointer(500, 400)
    wait_for(lambda: (s.cursors()[1]["x"], s.cursors()[1]["y"]) == (500, 400), "the first one to be moved")
    guest = Browser(port, "screen=main").viewer()
    guest.pointer(300, 200)  # (it is there from when they first move)
    here = wait_for(lambda: set(s.cursors()) - known, "another cursor").pop()
    wait_for(lambda: (s.cursors()[here]["x"], s.cursors()[here]["y"]) == (300, 200), "it to be moved")
    guest.close()
    wait_for(lambda: here not in s.cursors(), "it to go with them")
    first.close()
    # Where they are is told to those who have not said who they are, unless
    # somebody is kept off it: that may be them.
    s.cmd("desktop-name", screen_name(s), 2, "Payroll")
    where = lambda: json.loads(get("/api/here")[1])
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("person", their["Robin B"]["id"], "desktop", screen_name(s), 2, "nothing")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    s.cmd("person", their["Robin B"]["id"], "desktop", screen_name(s), 2, "default")
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("person", their["Robin B"]["id"], "level", "nothing")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    s.cmd("person", their["Robin B"]["id"], "level", "all")
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("desktop", their["Robin B"]["cursor"], 1)  # (they were at home, with nothing else to see)
    s.cmd("sheet", 1, "person", their["Robin B"]["id"])  # (kept to another, for a while)
    click_row(s, "only")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    click_row(s, "all")
    s.cmd("sheet", 1, "close")
    # What is wrong is said.
    for query, why in (("screen=own&name=&width=800&height=600", "called"), ("screen=other", "no such screen"),
                       ("screen=own&name=Sam&width=a&height=600", "big"),
                       ("screen=own&name=" + 40 * "x" + "&width=800&height=600", "too long"),
                       ("screen=own&name=a%2Cb&width=800&height=600", "cannot be used"),
                       ("screen=own&name=a%0Aquit&width=800&height=600", "name")):
        assert why in Browser(port, query).reason(), query
    serving = lambda: open(f"/proc/{server.pid}/task/{server.pid}/children").read().split()
    wait_for(lambda: len(serving()) == 2, "those who left to be done with")
    more = [Browser(port, "screen=own&name=Sam&width=800&height=600") for _ in range(2)]
    for one in more:
        one.viewer()
    assert "too many" in Browser(port, "screen=main").reason()
    # Shown out at the main screen, they are told so.
    s.cmd("audience", their["Robin B"]["audience"], "end")
    assert "closed at the main screen" in robin.s.reason()
    # And the door goes, with everybody who came by it.
    server.terminate()
    assert server.wait(10) == 0
    wait_for(lambda: len(s.cursors()) == 1 and not s.cmd("audiences")["audiences"], "them all to be gone")
    s.alive()


def machine(host, number, login, name="", **node):
    return {"Node": {"Addresses": [host + ("/128" if ":" in host else "/32")], **node},
            "UserProfile": {"ID": number, "LoginName": login, "DisplayName": name}}


def test_a_smaller_picture_by_the_door(s):
    """A browser can unpack each piece of a picture by itself, and can also
    send compressed messages of its own, in pieces or all at once."""
    import zlib
    _, local = the_door(s)
    offer = "permessage-deflate; client_max_window_bits"
    direct = Browser(local, "screen=main", Sec_WebSocket_Extensions=offer)
    assert "Sec-WebSocket-Extensions" not in direct.head
    direct.close()
    port = door_with_a_sign_in(s, {
        host: machine(host, 7, "owner@example.invalid", "Owner") for host in ("127.0.0.2", "127.0.0.3")})[0]

    class Packed(Browser):
        packed = 0

        def message(self):
            first = self.exactly(1)[0]
            self.left = bytes([first]) + self.left
            kind, data = super().message()
            if first & 64:
                assert kind == 2
                plain = zlib.decompressobj(-15).decompress(data + b"\x00\x00\xff\xff")
                assert len(plain) >= 1024 and 10 * len(data) <= 9 * len(plain)
                self.packed += 1
                data = plain
            return kind, data

    def pack(data):
        compressor = zlib.compressobj(wbits=-15)
        return (compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH))[:-4]

    door = script("qoo-door")
    # A whole message at the existing limit still fits.
    full = bytes(door.FRAME_MOST)
    assert door.unpack_message(bytearray(pack(full))) == full

    async def pieces():
        web = door.Web(None, None, deflate=True)
        sent, packer = [], door.pack_picture
        loop = threading.get_ident()

        def elsewhere(data):
            assert threading.get_ident() != loop and len(data) >= 1024
            return packer(data)

        door.pack_picture = elsewhere

        async def write(kind, data):
            sent.append(kind)

        web.write = write
        await web.send(web.TEXT, bytes(2048))
        await web.send(web.BINARY, bytes(1023))
        await web.send(web.BINARY, bytes(1024))
        await web.send(web.BINARY, os.urandom(1900) + bytes(100))
        assert sent == [1, 2, 0x42, 2], sent
        door.pack_picture = packer

    asyncio.run(pieces())

    # Only a known round trip below 2 ms counts as near.
    gate = script("qoo-gate")
    for rtt, near in ((0, False), (1900, True), (2000, False), (3000, False)):
        assert gate.near(types.SimpleNamespace(getsockopt=lambda *_: struct.pack("=68xI", rtt))) == near
    assert not gate.near(types.SimpleNamespace(getsockopt=lambda *_: b""))
    # A fast direct TCP line costs less without packing. Recheck after a second.
    readings = iter((1900, 3000))
    line = types.SimpleNamespace(getsockopt=lambda *_: struct.pack("=68xI", next(readings)))
    web = door.Web(None, types.SimpleNamespace(get_extra_info=lambda name: line), deflate=True, direct=True)
    assert not web.worth_packing() and not web.worth_packing()
    web.measure = 0
    assert web.worth_packing()

    one = Packed(port, "screen=main", "127.0.0.2", Sec_WebSocket_Extensions=offer)
    assert "permessage-deflate; server_no_context_takeover; client_no_context_takeover" in one.head, one.head
    viewer = one.viewer()
    viewer.frame()
    assert one.packed > 1
    for x in (200, 500):
        move = pack(struct.pack("!BBHH", 5, 0, x, 300))
        one.send(0x42, move[:2], last=False)
        one.send(9, b"here")
        one.send(0, move[2:])
        assert one.message() == (10, b"here")
        wait_for(lambda: s.cursors()[1]["x"] == x, "a compressed pointer move")
        expected = s.pixel(f"pointer-{x}", x + 3, 309)

        def arrived():
            pixel, pointers = viewer.frame()
            assert not any(w or h for w, h in pointers)
            return pixel(x + 3, 309) == expected and pixel(203, 309) != pixel(503, 309)

        wait_for(arrived, "the pointer in the picture")
    # The size limit still holds when there is very little on the wire.
    one.send(0x42, pack(full + b"x"))
    one.reason()
    assert one.code == 1009, one.code
    nearby = Browser(port, "screen=main", "127.0.0.3", Sec_WebSocket_Extensions=offer)
    assert "Sec-WebSocket-Extensions" not in nearby.head
    nearby.viewer()
    nearby.close()
    for extension, kind, data in (("", 0x42, pack(b"abc")), (offer, 0x42, b"\xff"),
                                  (offer, 0x42, pack(b"hello")[:-1]), (offer, 0x49, b"")):
        other = Browser(port, "screen=main", "127.0.0.2", Sec_WebSocket_Extensions=extension)
        other.viewer()
        other.send(kind, data)
        other.reason()
        assert other.code == 1002, other.code
    for extension in ("", "permessage-deflate; unknown", "permessage-deflate; server_max_window_bits=10"):
        other = Browser(port, "screen=main", "127.0.0.2", Sec_WebSocket_Extensions=extension)
        assert "Sec-WebSocket-Extensions" not in other.head
        other.viewer()
        other.close()
    s.alive()


def test_picture_size_at_the_door(s):
    """For a slow viewer, each fence counts the whole picture even when
    wayvnc could only write part of it to the door at first."""
    _, port = the_door(s)
    with contextlib.closing(Browser(port, "screen=main")) as line:
        viewer = line.viewer()

        def fence(received):
            kind, flags, length = struct.unpack("!BxxxIB", viewer._read(9))
            assert (kind, flags, length) == (248, 0x80000001, 8), (kind, flags, length)
            # NeatVNC uses the fence payload for a timestamp and a byte count.
            payload = viewer._read(length)
            _, size = struct.unpack("!II", payload)
            assert size == received, f"fence counted {size} bytes for a picture of {received}"
            line.sendall(struct.pack("!BxxxIB", kind, flags & 0x7fffffff, length) + payload)

        line.sendall(struct.pack("!BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        line.sendall(struct.pack("!BxHii", 2, 2, 0, -312))  # raw and fence
        fence(0)
        for width in (viewer.width, viewer.width // 2):
            line.sendall(struct.pack("!BBHHHH", 3, 0, 0, 0, width, viewer.height))
            fence(0)  # (nothing else is on its way: how long that takes)
            kind, count = struct.unpack("!BxH", viewer._read(4))
            assert kind == 0, kind
            # The rectangle headers count too, but the update header does not.
            received = 0
            for _ in range(count):
                _, _, w, h, encoding = struct.unpack("!HHHHi", viewer._read(12))
                assert encoding == 0, encoding
                received += 12
                pixels = w * h * 4
                for offset in range(0, pixels, 65536):
                    time.sleep(0.001)
                    received += len(viewer._read(min(65536, pixels - offset)))
            assert received > 300000, received
            fence(received)
    s.alive()


def test_a_long_line_at_the_door(s):
    """The greeting is answered by the door, and all after it comes from far away.
    The pictures come as often as there are new ones, and not one for each round trip."""
    _, port = the_door(s)
    way = 0.12
    with contextlib.closing(Browser(port, "screen=main&rfb=3.8")) as line:
        viewer, answers, pictures, stop = line.viewer(), [], [], threading.Event()
        line.sendall(struct.pack("!BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        line.sendall(struct.pack("!BxHiii", 2, 3, 0, -312, -313))  # raw, fence and continuous
        line.sendall(struct.pack("!BBHHHH", 150, 1, 0, 0, 200, 200))
        line.sendall(struct.pack("!BBHHHH", 3, 0, 0, 0, 200, 200))

        def moves():
            at = 0
            while not stop.wait(0.016):
                at += 1
                s.cmd("move", 1, 40 + at % 100, 60)
                while answers and answers[0][0] <= time.monotonic():
                    line.sendall(answers.pop(0)[1])

        moving = threading.Thread(target=moves)
        moving.start()
        try:
            until = time.monotonic() + 3
            while time.monotonic() < until:
                kind = viewer._read(1)[0]
                if kind == 248:
                    flags, length = struct.unpack("!xxxIB", viewer._read(8))
                    answers.append((time.monotonic() + way, struct.pack(
                        "!BxxxIB", 248, flags & 0x7fffffff, length) + viewer._read(length)))
                elif kind == 0:
                    for _ in range(struct.unpack("!xH", viewer._read(3))[0]):
                        _, _, w, h, encoding = struct.unpack("!HHHHi", viewer._read(12))
                        assert encoding == 0, encoding
                        viewer._read(w * h * 4)
                    pictures.append(time.monotonic())
                else:
                    assert kind == 150, kind
        finally:
            stop.set()
            moving.join()
        came = sum(at > until - 2 for at in pictures)
        assert came > 2 * 2 / way, f"{came} pictures in 2 s, over {way} s"
    s.alive()


def test_local_greeting_at_the_door(s):
    """Read through ServerInit before replying. Then split and join the client's replies."""
    _, port = the_door(s)
    version = b"RFB 003.008\n"
    query = "screen=main&rfb=3.8"
    # An old page has no rfb preference. It still gets just the version until it replies.
    with contextlib.closing(Browser(port, "screen=main")) as old:
        assert old.message() == (2, version)
        old.settimeout(0.2)
        try:
            raise AssertionError(old.message())
        except TimeoutError:
            pass
        old.settimeout(4)
        old.sendall(version)
        assert old.recv(2) == b"\x01\x01"
    with contextlib.closing(Browser(port, query)) as line:
        line.settimeout(4)
        # noVNC needs a separate message after the version.
        assert line.message() == (2, version)
        def take(n):
            data = b""
            while len(data) < n:
                part = line.recv(n - len(data))
                assert part, line.why
                data += part
            return data

        assert take(2) == b"\x01\x01"
        assert take(4) == bytes(4)
        header = take(24)
        take(struct.unpack("!I", header[20:])[0])
        time.sleep(0.2)
        for byte in version[:9]:
            line.sendall(bytes([byte]))
        # SetEncodings and a small raw picture request share one message with the last replies.
        line.sendall(version[9:] + b"\x01\x01" + struct.pack("!BxHi", 2, 1, 0) +
                     struct.pack("!BBHHHH", 3, 0, 0, 0, 16, 16))
        assert take(1) == b"\x00"
        assert take(3) == b"\x00\x00\x01"
        x, y, w, h, encoding = struct.unpack("!HHHHi", take(12))
        assert (x, y, encoding) == (0, 0, 0) and w >= 16 and h >= 16, (x, y, w, h, encoding)

    for wrong in (b"RFB 003.007\n", version + b"\x02", version + b"\x01\x00"):
        with contextlib.closing(Browser(port, query)) as line:
            line.sendall(wrong)
            assert "Unexpected reply" in line.reason() and line.code == 1008

    door = script("qoo-door")

    async def check(data, expected):
        reader = asyncio.StreamReader()
        sent, received = bytearray(), bytearray()

        async def send(kind, chunk):
            assert kind == door.Web.BINARY
            received.extend(chunk)

        web, writer = types.SimpleNamespace(send=send), types.SimpleNamespace(write=sent.extend)
        greeting = asyncio.create_task(door.Door.greet(web, reader, writer))
        for byte in data:
            reader.feed_data(bytes([byte]))
            await asyncio.sleep(0)
        reader.feed_eof()
        assert await greeting == expected == sent
        assert received + await reader.read() == data

    # A different server version, a choice of kinds or a refusal belongs to the viewer.
    asyncio.run(check(b"RFB 003.007\n", b""))
    asyncio.run(check(version + b"\x02\x01\x02", version))
    asyncio.run(check(version + b"\x01\x01\x00\x00\x00\x01", version + b"\x01"))
    s.alive()


def test_a_slow_greeting_at_the_door(s):
    """A viewer whose first picture is answered faster than anything in the
    greeting was gets the pictures after that one too."""
    _, port = the_door(s)
    with contextlib.closing(Browser(port, "screen=main")) as line:
        at_once = line.sendall

        def later(data):
            time.sleep(0.3)
            at_once(data)

        line.sendall = later
        viewer = line.viewer()
        line.sendall = at_once
        line.sendall(struct.pack("!BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        line.sendall(struct.pack("!BxHii", 2, 2, 0, -312))  # raw and fence
        for before in range(4):
            line.sendall(struct.pack("!BBHHHH", 3, 0, 0, 0, 64, 64))
            sent = answered = False
            while not (sent and answered):
                try:
                    kind = viewer._read(1)[0]
                except TimeoutError:
                    raise AssertionError(f"no picture after {before}") from None
                if kind == 248:
                    flags, length = struct.unpack("!xxxIB", viewer._read(8))
                    line.sendall(struct.pack("!BxxxIB", 248, flags & 0x7fffffff, length) + viewer._read(length))
                    answered = sent
                    continue
                assert kind == 0, kind
                for _ in range(struct.unpack("!xH", viewer._read(3))[0]):
                    _, _, w, h, encoding = struct.unpack("!HHHHi", viewer._read(12))
                    assert encoding == 0, encoding
                    viewer._read(w * h * 4)
                sent = True
    s.alive()


def test_the_picture_for_a_main_screen_viewer(s):
    """The door gets the same partial-copy source on the main screen as on
    a screen of one's own. Ordinary clients still get the usual source."""
    own = s.cmd("audience", "new", "screen=800x600", "Alex")["audience"]

    def source(display, line=None):
        env = dict(s.env, WAYLAND_DISPLAY=display)
        if line:
            env["WAYLAND_SOCKET"] = str(line.fileno())
        text = subprocess.run(["wayland-info"], env=env, pass_fds=[line.fileno()] if line else [],
                              check=True, capture_output=True, text=True, timeout=10).stdout
        found = [row for row in text.splitlines() if "'ext_output_image_capture_source_manager_v1'" in row]
        assert len(found) == 1, found
        return found[0]

    display = s.env["WAYLAND_DISPLAY"]
    viewer = source(own["socket"])
    assert source(display) != viewer
    with script("qoo-door").Door.line(s.env, "qoo-viewer-" + os.urandom(12).hex()) as line:
        assert source(display, line) == viewer
    s.alive()


def test_who_does_not_wait_at_the_door(s):
    """Somebody comes, and goes before their screen is there: they take up no place, and
    no screen is left behind. Who waits is not kept waiting for ever."""
    door, port = the_door(s, "--stay", "30", "--most", "4", "--slow", "2")
    come = lambda name: Browser(port, f"screen=own&name={name}&width=600&height=400")
    alex = come("Alex").viewer()
    here = lambda: [x["name"] for x in s.cmd("audiences")["audiences"]]
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        for n in range(9):  # (more than there is room for, if they were to stay)
            one = come(f"Kim{n}")
            one.close() if n % 2 else one.send(8, b"\x03\xe8")
            time.sleep(0.05)
        sam = come("Sam")
        began = time.monotonic()
        assert "too long" in sam.reason() and 1 < time.monotonic() - began < 5, sam.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    robin = come("Robin").viewer()  # (whose turn is after all of theirs)
    wait_for(lambda: sorted(here()) == ["Alex", "Robin"], "nothing to be left of them", timeout=5)
    made = {x["name"]: x["id"] for x in s.cmd("audiences")["audiences"]}
    assert made["Robin"] - made["Alex"] < 4, made  # (nor was one made for each of them first)
    assert len(started_by(door)) == 2, started_by(door)
    # Who was at their screen finds it as it was, also after such a visit.
    alex.close()
    again = come("Alex")
    again.close()
    time.sleep(1)
    assert "Alex" in here()
    come("Alex").viewer()
    s.alive()


def test_the_door_when_qoo_does_not_answer(s):
    """qoo hangs, and what sends the picture ends: whoever looked is told so, and not that
    all is well; and they do not take up a place. Nor does who comes back to a screen that
    is to have another size, for longer than anybody waits."""
    door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2")
    come = lambda size="600x400": Browser(port, "screen=own&name=Alex&width=%s&height=%s" % tuple(size.split("x")))
    alex = come()
    alex.viewer()
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        began = time.monotonic()
        for one in started_by(door):
            os.kill(one, signal.SIGKILL)
        assert "stopped" in alex.reason() and alex.code == 1012, (alex.why, alex.code)
        assert time.monotonic() - began < 5
        for _ in range(3):  # (there is room for one)
            again = come()
            began = time.monotonic()
            assert "too long" in again.reason() and time.monotonic() - began < 4, again.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    come().viewer()
    s.alive()


def test_who_waits_at_the_door_is_not_forgotten(s):
    """There are as many as can be known. Somebody new takes the place of one who asked to
    come in and has gone; not of one the question about whom is still there."""
    for n in range(63):
        s.cmd("person", s.cmd("person", "new", text=f"Known {n}")["person"]["id"], "level", "see")
    sign = lambda n: s.q.raw(f"person signed ts:{n} new{n}@example.com New {n}")
    entries = lambda: {p["login"]: p["entry"] for p in s.cmd("people")["people"] if p["login"]}
    asked = lambda: next((n for n in s.notifications() if n["summary"].startswith("Let ")), None)
    assert sign(1)["ok"] and entries() == {"new1@example.com": "asked"} and wait_for(asked, "the question")
    told = sign(2)
    assert not told["ok"] and "Too many" in told["error"] and entries() == {"new1@example.com": "asked"}, told
    s.cmd("move", 1, asked()["x"] + 20, asked()["y"] + 12)
    time.sleep(0.7)
    s.cmd("click", 1, asked()["x"] + 20, asked()["y"] + 12, "right")  # (put away, and not answered)
    wait_for(lambda: not asked(), "the question to go")
    assert sign(2)["ok"] and entries() == {"new2@example.com": "asked"}
    s.alive()


def test_a_picture_that_does_not_come(s):
    """What is to send the picture is there, and sends nothing, or only what it says to
    everybody. Whoever waits is told so, and takes up no place; nor does what they came
    for stay behind. If it ends with something of theirs unread, that is its end, and not
    qoo's."""
    how, stub = os.path.join(s.dir, "how"), os.path.join(s.dir, "stub")
    with open(stub, "w") as f:
        f.write(f"""#!/usr/bin/env python3
import os, signal, socket, sys, time
signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
how = open({how!r}).read()
line = socket.socket(socket.AF_UNIX)
if how == "nowhere":
    time.sleep(60)
line.bind(sys.argv[sys.argv.index("-u") + 1])
line.listen()
viewer = line.accept()[0]
if how != "silent":
    viewer.sendall(b"RFB 003.008\\n")
if how == "rude":
    viewer.sendall(bytes(100))
    viewer.recv(1000)
    viewer.recv(1000, socket.MSG_PEEK)
    viewer.close()
time.sleep(60)
""")
    os.chmod(stub, 0o755)
    door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2", "--wayvnc", stub)
    folder = lambda: glob.glob(os.path.join(tempfile.gettempdir(), "qoo-door-*", "[0-9]*"))
    for query in ("screen=own&name=Alex&width=600&height=400", "screen=main"):
        for said in ("silent", "greets", "nowhere"):
            with open(how, "w") as f:
                f.write(said)
            began = time.monotonic()
            one = Browser(port, query)  # (there is room for one)
            assert "too long" in one.reason() and one.code == 1013, (said, one.why)
            assert 1 < time.monotonic() - began < 5, said
            left = lambda: (started_by(door), [x["id"] for x in s.cmd("audiences")["audiences"]], folder())
            wait_for(lambda: not any(left()) or time.monotonic() - began > 6, "all of it to be gone")
            assert not any(left()), (query, said, left())
        with open(how, "w") as f:
            f.write("rude")
        one = Browser(port, query)
        one.send(2, bytes(12))
        while not one.message()[1].endswith(bytes(100)):
            pass
        for _ in range(5):
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):  # (that end can be there already)
                one.send(2, bytes(3000))
        assert "stopped" in one.reason() and one.code == 1012, (one.code, one.why)
        wait_for(lambda: not started_by(door), "it to be gone")
        for screen in s.cmd("audiences")["audiences"]:  # (somebody saw it, so it would stay a while)
            s.cmd("audience", screen["id"], "end")
    s.alive()


def test_who_has_gone_from_the_main_screen(s):
    """The door asks now and then whether somebody may still be at the main screen. When
    they go, so does the question; and what becomes of it is nobody's trouble."""
    module, asked, lost = script("qoo-door", "scripts"), [], []
    module.LOOK_AGAIN = 0.05

    class Slow(module.Qoo):
        def __init__(self):
            self.turn, self.now = asyncio.Lock(), asyncio.Event()

        async def ask(self, line):
            asked.append(line)
            try:
                await self.now.wait()
                raise ConnectionError("qoo has stopped")
            finally:
                self.turn.release()

    async def main(*, held):
        asyncio.get_running_loop().set_exception_handler(lambda loop, what: lost.append(what["message"]))
        door = object.__new__(module.Door)
        door.qoo, door.options = Slow(), types.SimpleNamespace(main="X", display="")
        door.at_once = lambda *words: asyncio.sleep(0, {})

        async def show(*_):
            await door.qoo.now.wait()
        door.show = show
        web = types.SimpleNamespace(closed=True, close=lambda *_: asyncio.sleep(0))
        if held:
            await door.qoo.turn.acquire()
        there = asyncio.ensure_future(door.main(web, None, {"id": 7, "owner": True}))
        await asyncio.sleep(0.2)
        if held:  # (they go while others have their turn)
            there.cancel()
            await asyncio.gather(there, return_exceptions=True)
            door.qoo.turn.release()
        else:     # (the picture and the answer end in the same moment)
            door.qoo.now.set()
            await asyncio.gather(there, return_exceptions=True)
        await asyncio.sleep(0.1)
        assert not door.qoo.turn.locked()
        gc.collect()
        await asyncio.sleep(0)
    asyncio.run(main(held=True))
    assert not asked and not lost, (asked, lost)
    asyncio.run(main(held=False))
    assert asked == ["people"] and not lost, (asked, lost)


def test_a_screen_that_does_not_get_its_size(s):
    """Somebody comes back from another device, and qoo answers all but how big it is to
    be. They are told that it takes too long, and the next one is let in."""
    path, real = os.path.join(s.dir, "between.sock"), s.env["QOO_SOCKET"]
    held, free = threading.Event(), threading.Event()
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(path)
    listening.listen()

    def between(browser):
        qoo = socket.socket(socket.AF_UNIX)
        qoo.connect(real)  # (and not what the door is told while it starts)

        def back():
            with contextlib.suppress(OSError):
                while data := qoo.recv(65536):
                    browser.sendall(data)
        threading.Thread(target=back, daemon=True).start()
        with contextlib.suppress(OSError):
            for line in browser.makefile("rb"):
                if held.is_set() and re.match(rb"audience \d+ size ", line):
                    free.wait(20)
                qoo.sendall(line)
        qoo.close()

    def all_of_them():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=between, args=(listening.accept()[0],), daemon=True).start()
    threading.Thread(target=all_of_them, daemon=True).start()
    s.env["QOO_SOCKET"] = path
    try:
        door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2")
    finally:
        s.env["QOO_SOCKET"] = real
    come = lambda size: Browser(port, "screen=own&name=Alex&width=%d&height=%d" % size)
    first = come((600, 400))
    first.viewer()
    first.close()
    wait_for(lambda: not started_by(door), "it to be put away")
    held.set()
    second = come((390, 750))
    began = time.monotonic()
    assert "too long" in second.reason() and 1 < time.monotonic() - began < 4, second.why
    assert not started_by(door)
    held.clear()
    free.set()
    third = come((700, 500))
    third.viewer()
    wait_for(lambda: [(x["width"], x["height"]) for x in s.cmd("audiences")["audiences"]] == [(700, 500)],
             "it to be as big as the last of them")
    listening.close()
    s.alive()


def test_a_viewer_that_hangs(s):
    """The program that sends somebody their screen does not go on. What they say to the
    door itself is heard, however much is waiting; and it does not outlive them."""
    door, port = the_door(s, "--stay", "1", "--stuck", "3")
    come = lambda name: Browser(port, f"screen=own&name={name}&width=600&height=400")
    alex = come("Alex")
    alex.viewer()
    [slow] = started_by(door)
    robin = come("Robin")
    robin.viewer()
    os.kill(slow, signal.SIGSTOP)
    for n in range(3000):
        alex.send(2, struct.pack(">BBHH", 5, 0, n % 600, n % 400) * 40)
    began = time.monotonic()
    alex.send(1, b"here 1")
    while (said := alex.message())[0] != 1:
        pass
    assert json.loads(said[1])["ok"] and time.monotonic() - began < 2, said
    alex.close()
    wait_for(lambda: slow not in started_by(door), "it to be gone", timeout=8)
    [good] = started_by(door)
    # More than a program takes that hangs, with something in it or not: that is the
    # end of it, and they can come in again.
    memory = lambda: int(re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{door.pid}/status"))[1]) // 1024
    before = memory()
    for much in (60, 0.6):  # (MB; a socket takes a little of it)
        kim = come("Kim")
        kim.viewer()
        [slow] = set(started_by(door)) - {good}
        os.kill(slow, signal.SIGSTOP)
        frame = bytes([0x82, 0xFE]) + struct.pack(">H", 60000) + bytes(60004)
        kim.line.settimeout(0.5)
        sent = 0
        with contextlib.suppress(OSError):
            while sent < much * 1e6:
                sent += kim.line.send(frame)
        assert (sent < 60e6 or much < 60) and memory() - before < 40, (sent, before, memory())
        wait_for(lambda: slow not in started_by(door), "it to be gone", timeout=12)
        kim.close()
    # What waits is counted by what it takes, also with nothing in it; and is in order.
    async def many():
        said = script("qoo-door", "scripts").Said()
        assert all([said.put(2, b"%03d" % n, 10000) for n in range(300)])
        assert said.put(1, b"words", 10000) and said.put(2, b"more", 10000)
        assert len(said.all) == 3
        assert await said.get() == (2, b"".join(b"%03d" % n for n in range(300)))
        assert [await said.get(), await said.get()] == [(1, b"words"), (2, b"more")] and said.size == 0
        assert sum(said.put(1, b"", 10000) for n in range(1000)) == len(said.all) < 100, len(said.all)
        assert not said.put(2, bytes(20000), 10000) and said.size <= 10000
    asyncio.run(many())
    # Nor does it outlive the door.
    [slow] = started_by(door)
    where = next(a for a in read(f"/proc/{slow}/cmdline").split("\0") if a.endswith(".ctl"))
    os.kill(slow, signal.SIGSTOP)
    robin.close()
    time.sleep(0.5)  # (it is asked to go, and does not)
    door.terminate()
    assert door.wait(10) == 0
    assert not os.path.exists(f"/proc/{slow}") and not os.path.exists(os.path.dirname(where))
    s.alive()


def test_one_of_two_tabs_is_closed(s):
    """Somebody has their screen open twice. That one of them is closed takes nothing out
    of their hand in the other."""
    app = Told(s, 1)
    s.cmd("move", 1, 600, 400)
    app.new("one")
    foot = s.terminal(1, os.path.join(s.dir, "typed"))["id"]
    door, port = the_door(s)
    come = lambda: Browser(port, "screen=own&name=Alex&width=1000&height=700").viewer()
    first, second = come(), come()
    alex = next(c for c in s.cursors().values() if c["name"] == "Alex")["id"]
    s.cmd("desktop", alex, 1)
    mine = next(x["id"] for x in s.cmd("audiences")["audiences"])
    place = lambda title: next(w for w in s.cmd("audience", mine, "see")["windows"] if w["title"] == title)
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    for by_mouse in (False, True):
        first.pointer(x - 5, y - 5)
        app.listen()
        second.pointer(x, y, 1)
        wait_for(lambda: app.heard("button"), "it to hear the button")
        if by_mouse:  # (the last to move, and with nothing in its hand)
            first.pointer(x + 4, y + 3)
            time.sleep(0.2)
        first.close()
        wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
        time.sleep(0.2)
        assert not [line for line in app.heard("leave", "button")[1:]], app.heard("leave", "button")
        second.pointer(x + 30, y + 20, 1)
        second.pointer(x + 30, y + 20, 0)
        wait_for(lambda: len(app.heard("button")) == 2, "it to hear that it is let go of")
        assert not app.heard("leave"), app.said()[app.at:]
        first = come()
    # The one that goes was typed in last: they go on in the other.
    w = place(s.windows()[foot]["title"])
    second.click(round(w["x"] + 60), round(w["y"] + 60))
    wait_for(lambda: s.cursors()[alex]["focus"] == foot, "them to be in it")
    first.type("fro")
    time.sleep(0.3)
    first.close()
    wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
    second.type("m both\n")
    expect_file(os.path.join(s.dir, "typed"), "from both\n")
    # It is closed with Ctrl+W, and goes with both of those down: what they drag in the
    # other goes on, and so do they in that window. The app does not hear that they are
    # let go of (which presses a button, if it is the space bar).
    first = come()
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    app.listen()
    second.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "it to hear the button")
    for sym in (0xFFE3, ord("w")):
        first.s.sendall(struct.pack("!BBxxI", 4, 1, sym))
    wait_for(lambda: len(app.heard("key")) >= 2, "both keys to be down")
    first.close()
    wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
    time.sleep(0.2)
    assert len(app.heard("button")) == 1 and not app.heard("leave"), app.said()[app.at:]
    assert app.heard("key") == ["key one down"] * 2, app.heard("key")
    assert s.cursors()[alex]["focus"] == titled(s, "one")["id"], "they are not in it any more"
    second.pointer(x + 10, y + 10, 0)
    wait_for(lambda: len(app.heard("button")) == 2, "it to hear that it is let go of")
    # What the one that goes does hold comes to nothing, and is no click.
    first = come()
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    app.listen()
    first.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "it to hear the button")
    first.close()
    wait_for(lambda: len(started_by(door)) == 1 and app.heard("leave"), "it to be let go of")
    kinds = [line.split()[0] for line in app.heard("leave", "button")]
    assert kinds.index("leave") == 1, kinds
    s.alive()


def test_whose_size_it_is(s):
    """Somebody has their screen on two devices. The first that is looked at says how
    big it is, and the other makes the best of it. One that is put away has no say, and
    is behind the other when it comes back; one that only came by another way is not."""
    door, port = the_door(s, "--stay", "3")
    come = lambda size, more="": Browser(port, f"screen=own&name=Alex&{size}{more}")
    now = lambda: [(x["width"], x["height"], x["dense"], x.get("touch", False))
                   for x in s.cmd("audiences")["audiences"]]

    def is_(size, what, touch=False):
        size = (*size, touch)
        wait_for(lambda: now() == [size], f"{what}: {now()}")
        time.sleep(0.2)
        assert now() == [size], (what, now())

    def key(one):
        one.send(1, b"here 1")
        while (said := one.message())[0] != 1:
            pass
        return json.loads(said[1])["key"]
    desk = come("width=1200&height=700&touch=1")
    is_((1200, 700, 1), "a wide touch screen", touch=True)
    desk.send(1, b"size 1200x700@1")
    is_((1200, 700, 1), "a mouse joined without a resize")
    phone = come("width=390&height=750&scale=3&touch=1")
    is_((1200, 700, 1), "the first still")
    phone.send(1, b"size 750x390@3+touch")
    is_((1200, 700, 1), "nor is it another when that is turned")
    desk.send(1, b"away")
    is_((750, 390, 3), "the one that is left", touch=True)
    desk.send(1, b"size 1100x650")
    is_((750, 390, 3), "and it stays so", touch=True)
    phone.send(1, b"size 750x390@3")
    is_((750, 390, 3), "the mouse at the phone")
    phone.send(1, b"size 750x390@3+touch")
    is_((750, 390, 3), "back to touch at the same size", touch=True)
    phone.send(1, b"away")
    is_((1100, 650, 1), "the other again")
    desk.send(1, b"away")
    is_((1100, 650, 1), "nobody: as it was")
    phone.send(1, b"size 390x750@3+touch")
    is_((390, 750, 3), "the first to be back", touch=True)
    desk.send(1, b"size 1200x700")
    # Its line is dead, and nobody knows yet. It is the same page, and turned meanwhile.
    was = key(phone)
    assert was != key(desk) and re.fullmatch(r"[0-9a-f]{24}", was)
    again = come("width=750&height=390&scale=3", "&again=" + was)
    is_((750, 390, 3), "the same page")
    wait_for(lambda: len(started_by(door)) == 2, "the old line to be done with")
    with contextlib.suppress(OSError):  # (whatever it says now)
        phone.send(1, b"size 320x240")
        phone.send(1, b"away")
    is_((750, 390, 3), "and not of the old line")
    assert key(again) != was
    other = come("width=500&height=500", "&again=" + was)  # (that is nobody's any more)
    is_((750, 390, 3), "of the one that was first")
    other.close()
    wait_for(lambda: len(started_by(door)) == 2, "that one to be done with")
    # The program that sends the picture has ended: that is no reason to leave.
    os.kill(max(started_by(door)), signal.SIGKILL)
    assert "stopped" in again.reason() and again.code == 1012, (again.why, again.code)
    is_((1200, 700, 1), "of the one that is left")
    s.cmd("audience", s.cmd("audiences")["audiences"][0]["id"], "end")
    assert "closed at the main screen" in desk.reason() and desk.code == 1000
    s.alive()


def test_sleeping_at_the_door(s):
    """Only the viewers who put their own page away can let that screen sleep."""
    _, port = the_door(s, "--stay", "30")
    come = lambda more="": Browser(port, "screen=own&name=Alex&width=800&height=600" + more).viewer()
    screen = lambda: s.cmd("audiences")["audiences"][0]

    def state(watching, sleeping):
        def right():
            now = screen()
            return now["watching"] == watching and now["sleeping"] is sleeping
        wait_for(right, f"{watching} viewers, sleeping={sleeping}")

    first, second = come(), come()
    state(2, False)
    first.s.send(1, b"here 1")
    key = json.loads(first.s.message()[1])["key"]
    first.s.send(1, b"away")
    first.s.send(1, b"typing")  # processed in order, after away
    assert json.loads(first.s.message()[1])["to"] == "typing"
    state(2, False)
    second.s.send(1, b"away")
    state(2, True)

    # A program using the audience socket directly has never said away.
    name = "qoo-viewer-" + os.urandom(12).hex()
    direct = Wire(screen()["socket"], name)
    assert not s.q.cmd("audience", screen()["id"], "viewer", name, "away")["ok"]
    state(3, False)
    second.close()
    state(2, False)
    direct.line.close()
    state(1, True)

    # Replacing a dead line keeps the audience, but the new viewer starts awake.
    previous = screen()["id"]
    again = come("&again=" + key)
    with contextlib.suppress(OSError):
        first.s.send(1, b"away")
    first.close()
    state(1, False)
    assert screen()["id"] == previous
    again.s.send(1, b"away")
    state(1, True)
    again.s.send(1, b"size 800x600@1")
    state(1, False)
    again.close()
    state(0, True)  # still there for a page that reloads
    s.alive()


def test_the_first_picture_back_at_the_door(s):
    """A page comes back to the same sender, including after a lock while away."""
    _, port = the_door(s, "--stay", "30")
    line = Browser(port, "screen=own&name=Alex&width=800&height=600")
    viewer = line.viewer()
    screen = lambda: s.cmd("audiences")["audiences"][0]
    audience, who = screen()["id"], screen()["person"]
    s.cmd("person", who, "level", "all")
    s.cmd("desktop", screen()["cursor"], 1)
    app = Told(s, 1)
    window = app.new("paper")
    app.do("spot", "paper", 0, 0, 300, 200, "cc2222")
    paper = next(w for w in s.cmd("audience", audience, "see")["windows"] if w["title"] == "paper")
    spot = paper["x"] + 40, paper["y"] + 40
    red, green = (0xcc, 0x22, 0x22), (0x22, 0xcc, 0x22)
    wait_for(lambda: viewer.frame()[0](*spot) == red, "the red paper")

    def away():
        line.send(1, b"away")
        wait_for(lambda: screen()["sleeping"], "the picture to sleep")

    def front(number):
        line.send(1, f"front {number}".encode())
        while (reply := line.message())[0] == 9:
            line.send(10, reply[1])
        assert reply[0] == 1 and json.loads(reply[1]) == {"to": "front", "id": str(number), "ok": True}, reply
        # Ask immediately, without another IPC round trip, resize or retry.
        pixel, _ = viewer.frame()
        assert not screen()["sleeping"]
        line.send(1, b"size 800x600@1")
        return pixel

    away()
    assert front(42)(*spot) == red  # no changes at all
    away()
    app.do("spot", "paper", 0, 0, 300, 200, "2222cc")
    assert shot_image(s.cmd("shot", "audience", audience)).getpixel(spot) == (0x22, 0x22, 0xcc)
    assert screen()["sleeping"]
    app.do("spot", "paper", 0, 0, 300, 200, "22cc22")
    assert front(43)(*spot) == green
    away()
    s.cmd("person", who, "window", window, "nothing")
    assert front(44)(*spot) != green
    away()
    s.cmd("person", who, "window", window, "see")
    assert front(45)(*spot) == green
    away()
    assert s.cmd("lock")["locked"]
    locked = front(46)
    assert locked(*spot) != green and max(locked(1, 1)) < 50, (locked(*spot), locked(1, 1))
    viewer.close()
    s.alive()


test_the_first_picture_back_at_the_door.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_only_what_has_changed_comes_back_at_the_door(s):
    """Who comes back asks for one pixel. What has changed meanwhile comes with it, and not all
    of the picture: with that, a slow line would take seconds."""
    _, port = the_door(s, "--stay", "30")
    line = Browser(port, "screen=own&name=Alex&width=800&height=600")
    viewer = line.viewer()
    screen = lambda: s.cmd("audiences")["audiences"][0]
    s.cmd("person", screen()["person"], "level", "all")
    s.cmd("desktop", screen()["cursor"], 1)
    app = Told(s, 1)
    app.new("paper")
    app.do("spot", "paper", 0, 0, 300, 200, "cc2222")
    paper = next(w for w in s.cmd("audience", screen()["id"], "see")["windows"] if w["title"] == "paper")
    wait_for(lambda: viewer.frame()[0](paper["x"] + 40, paper["y"] + 40) == (0xcc, 0x22, 0x22), "the red paper")
    viewer.s.sendall(struct.pack("!BxHiii", 2, 3, 0, -239, -308))  # (it can take another size)

    def update():
        viewer.s.sendall(struct.pack("!BBHHHH", 3, 0, 0, 0, 1, 1))
        got = []
        while not any(x == y == 0 for x, y, _, _ in got):
            assert viewer._read(2)[0] == 0
            for _ in range(struct.unpack("!H", viewer._read(2))[0]):
                x, y, w, h, encoding = struct.unpack("!HHHHi", viewer._read(12))
                if encoding == -308:
                    viewer._read(16 * viewer._read(4)[0])
                elif encoding == -239:
                    viewer._read(w * h * 4 + ((w + 7) // 8) * h)
                else:
                    viewer._read(w * h * 4)
                    got.append((x, y, w, h))
        return got

    update(), update()
    for color in None, "2222cc":
        line.send(1, b"away")
        wait_for(lambda: screen()["sleeping"], "the picture to sleep")
        if color:
            app.do("spot", "paper", 0, 0, 300, 200, color)
        line.send(1, b"front 1")
        while (reply := line.message())[0] == 9:
            line.send(10, reply[1])
        assert json.loads(reply[1])["to"] == "front", reply
        first, then = update(), update()
        sizes = [sum(w * h for _, _, w, h in got) for got in (first, then)]
        there = any(x <= paper["x"] + 40 < x + w and y <= paper["y"] + 40 < y + h for x, y, w, h in first)
        assert there is bool(color), (color, first)
        assert max(sizes) < (100000 if color else 40000) and sizes[1] < 40000, (color, sizes)  # of 480000
    viewer.close()
    s.alive()


def test_no_capture_on_return_at_the_door(s):
    """If the new picture cannot be made, close the line without saying it is ready."""
    from cases.lock import refusing_monitor
    busy, lines, env = refusing_monitor(s.dir)
    with contextlib.closing(Session("no-capture", env=env)) as q:
        _, port = the_door(q, "--stay", "30")
        line = Browser(port, "screen=own&name=Alex&width=800&height=600")
        viewer = line.viewer()
        viewer.frame()
        line.send(1, b"away")
        line.send(1, b"typing")
        assert json.loads(line.message()[1])["to"] == "typing"
        open(busy, "w").close()
        line.settimeout(4)
        line.send(1, b"front 1")
        while (reply := line.message())[0] == 9:
            line.send(10, reply[1])
        assert reply[0] == 8 and struct.unpack(">H", reply[1][:2])[0] == 1012, reply
        assert "refused" in lines()
        viewer.close()
        q.alive()


def test_a_line_that_is_asked_about(s):
    """A page that was away (a phone in a pocket) asks whether there is anybody at
    the other end. It hears so at once, and whether this is the screen it had."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "2"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def come(name="Alex"):
        one = Browser(port, f"screen=own&name={name}&width=1000&height=700")
        one.viewer()  # (who has seen nothing of it yet has nothing to come back to)
        return one
    main = Browser(port, "screen=main")

    def answer(who):
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    def here(who, number=""):
        who.send(1, f"here {number}".strip().encode())
        told = answer(who)
        assert told.pop("id", "") == number, told
        assert keys.setdefault(told.pop("key", who), who) is who  # (theirs alone)
        return told
    keys = {}

    assert here(main) == here(main, "7a") == {
        "to": "here", "ok": True, "screen": "main", "picture": True, "getPicture": True}
    alex, robin = come(), come("Robin")
    first = here(alex)
    assert first["ok"] and first["to"] == "here" and first["screen"] == "own" and first["visit"]
    assert first["homeHint"] is True and first["touchSizes"] is True and first["picture"] is first["getPicture"] is True
    assert here(alex) == here(alex, "x" * 32) == first
    assert here(robin)["visit"] != first["visit"]
    # The hint describes each new connection, even when the screen is already in use.
    other = next(c["id"] for c in s.cursors().values() if c["name"] == "Robin")
    s.cmd("desktop", other, 1)
    joined = come("Robin")
    assert not here(joined).get("homeHint")
    joined.line.close()
    second = come()  # (another device of theirs: the same screen)
    assert here(second) == first
    # Whatever else takes its time: an app that is slow over what was copied, and
    # a qoo that is busy.
    cursor = next(c["id"] for c in s.cursors().values() if c["name"] == "Alex")
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        alex.send(1, b"clip something")
        began = time.monotonic()
        assert here(alex) == first and here(main)["ok"] and time.monotonic() - began < 1
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    assert answer(alex) == {"to": "clip", "ok": True}
    assert s.cmd("clip", cursor)["text"] == "something"
    # Away and back in time, it is the same one; later, another.
    for one in (alex, second):
        one.line.close()
    time.sleep(0.5)
    alex = come()
    assert here(alex) == first
    alex.line.close()
    wait_for(lambda: not any(a["name"] == "Alex" for a in s.cmd("audiences")["audiences"]), "it to end")
    alex = come()
    assert here(alex)["visit"] not in (first["visit"], here(robin)["visit"])
    # Nothing else is taken for it.
    for text in (b"here ", b"here now then", b"HERE", b" here", b"here " + b"x" * 33, b"here \xff", b"here 1\n"):
        alex.send(1, text)
    assert here(alex, "last")["ok"]  # (which is the first that is answered)
    alex.send(2, b"here")
    s.alive()


def test_a_door_without_the_main_screen(s):
    """With --no-main there are only screens of their own there: the main one is not
    offered, and not given to who asks for it all the same."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--no-main"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    told = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=10).read())
    assert told["ok"] and told["main"] is False, told
    for asked in ("screen=main", "screen=main&name=Sam", "", "screen=Main"):
        one = Browser(port, asked)
        assert one.recv(65536) == b"" and "no such screen" in one.why, (asked, one.why)
    # (Nor are there accounts of an owner's, where nobody signs in.)
    assert "yours" not in told
    for asked in ("new=Work", "as=0123456789abcdef"):
        assert "Only whoever this machine belongs to" in Browser(port, "screen=own&name=Sam&width=1000&height=700&" + asked).reason()
    assert not started_by(door) and set(s.cursors()) == {1} and not any(p["known"] for p in s.cmd("people")["people"])
    sam = Browser(port, "screen=own&name=Sam&width=1000&height=700").viewer()
    assert (sam.width, sam.height) == (1000, 700)
    s.alive()


def test_picture_by_the_door(s):
    """A picture belongs to the page's own cursor. Only a complete send replaces a copy."""
    from PIL import Image

    _, port = the_door(s)
    alex = Browser(port, "screen=own&name=Alex&width=700&height=800")
    alex.viewer()
    cursor = next(c["id"] for c in s.cursors().values() if c["name"] == "Alex")
    share = next(a["guest"]["share"] for a in s.cmd("audiences")["audiences"] if a["name"] == "Alex")
    app = Told(s, cursor)
    editor = app.new("editor")

    def tell(words):
        alex.send(1, words.encode())
        while True:
            kind, data = alex.message()
            if kind == 1:
                return json.loads(data)

    def picture(words, ok=True, number=1):
        reply = tell(f"picture {number} {words}")
        assert reply["to"] == "picture" and reply["id"] == str(number) and reply["ok"] == ok, reply
        return reply.get("received")

    def more(piece, ok=True):
        return picture("more " + base64.b64encode(piece).decode(), ok)

    assert tell("here")["picture"]
    assert tell("clip previous")["ok"]
    s.cmd("clip", 1, "set", text="elsewhere")
    buf = io.BytesIO()
    Image.new("RGB", (200, 130), "#338855").save(buf, "PNG", compress_level=0)
    png = buf.getvalue()
    start = f"start {len(png)}"
    # The initial copy stays until send, even after all bytes have arrived.
    assert picture(start) == 0
    assert more(png[:49152]) == 49152
    picture(start, False, 2)
    assert more(png[49152:]) == len(png)
    assert tell("copy")["text"] == "previous"
    picture("cancel")
    picture("send", False)
    picture("start 8388609", False)
    picture(start)
    more(png[:24])
    picture("send", False)
    picture("start 33")
    more(png[:34], False)
    picture(start)
    picture("more not-base64!", False)
    picture(start)
    more(png[:24])
    s.cmd("share-pause", share, "on")
    more(png[24:64], False)
    s.cmd("share-pause", share, "off")
    assert tell("copy")["text"] == "previous"

    picture(start)
    for pos in range(0, len(png), 32003):  # even where the base64 piece ends in padding
        more(png[pos:pos + 32003])
    assert picture("send") == len(png)
    assert s.cmd("clip", 1)["text"] == "elsewhere"
    s.cmd("focus", cursor, editor)
    path = os.path.join(s.dir, "received.png")
    app.do("save", "editor", "image/png", path)
    with open(path, "rb") as saved:
        assert saved.read() == png, app.heard("saved")
    assert tell("clip after")["ok"] and tell("copy")["text"] == "after"
    picture(start)
    more(png[:100])
    alex.close()
    assert s.cmd("clip", cursor)["text"] == "after"


def test_picture_clipboard_limits(s):
    """The compositor checks the PNG even when another program supplies the bytes."""
    from PIL import Image

    s.cmd("clip", 1, "set", text="kept")
    for width, height in ((4097, 1), (1, 4097), (1, 1)):
        buf = io.BytesIO()
        Image.new("RGB", (width, height)).save(buf, "PNG")
        data = buf.getvalue()
        if width == height:
            good = data
            data = b"?" + good[1:]
        s.cmd("clip", 1, "png-more", base64.b64encode(data).decode())
        assert not s.q.cmd("clip", 1, "png-set", len(data))["ok"]
    s.cmd("clip", 1, "png-more", base64.b64encode(good).decode())
    assert not s.q.cmd("clip", 1, "png-set", len(good) + 1)["ok"]
    s.cmd("clip", 1, "png-more", base64.b64encode(good).decode())
    assert not s.q.cmd("clip", 1, "set", text="mixed")["ok"]
    block = base64.b64encode(bytes(8192)).decode()
    for _ in range(1024):
        s.cmd("clip", 1, "png-more", block)
    assert not s.q.cmd("clip", 1, "png-more", "AA==")["ok"]
    assert s.cmd("clip", 1)["text"] == "kept"


def test_pictures_on_their_way(s):
    """Nobody can fill the memory with pictures that never come to an end."""
    block = base64.b64encode(bytes(8192)).decode()
    lines = [qooctl.Qoo(s.env["QOO_SOCKET"]) for _ in range(9)]
    for line in lines[:8]:
        for _ in range(513):  # (more than half of it: room for all of it is taken)
            assert line.cmd("clip", 1, "png-more", block)["ok"]
    told = lines[8].cmd("clip", 1, "png-more", block)
    assert not told["ok"] and "on their way" in told["error"], told
    assert lines[8].cmd("clip", 1, "set", "words")["ok"]  # (text has nothing to do with it)
    lines[0].cmd("clip", 1, "png-set", 1)  # given up
    assert lines[8].cmd("clip", 1, "png-more", block)["ok"]


def offer_picture(cursor, line):
    """Enough for three or more pieces, also when read back."""
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (310, 200), "#0088cc").save(buf, "PNG", compress_level=0)
    png = buf.getvalue()
    for pos in range(0, len(png), 12000):
        assert line.cmd("clip", cursor, "png-more", base64.b64encode(png[pos:pos + 12000]).decode())["ok"]
    assert line.cmd("clip", cursor, "png-set", len(png))["ok"]
    return png


def test_picture_from_the_door(s):
    """Reading a picture changes neither clipboard. It stops at the piece asked for."""
    _, port = the_door(s)
    page = Browser(port, "screen=own&name=Alex&width=700&height=800")
    page.viewer()
    a = next(a for a in s.cmd("audiences")["audiences"] if a["name"] == "Alex")
    c = a["cursor"]

    def say(words):
        page.send(1, words.encode())
        while True:
            kind, data = page.message()
            if kind == 1:
                return json.loads(data)

    def get(command, number=1, ok=True):
        reply = say(f"get-picture {number} {command}")
        assert reply["to"] == "get-picture" and reply["id"] == str(number) and reply["ok"] == ok, reply.keys()
        return reply

    assert say("here")["getPicture"]
    offer_picture(1, s)
    assert say("clip Alex")["ok"]
    offered = get("formats")
    assert offered["text"] and not offered["png"]
    get("start", ok=False)  # somebody else's picture
    assert say("copy")["text"] == "Alex"
    png = offer_picture(c, s)
    offered = get("formats")
    assert offered["png"] and not offered["text"]
    assert not say("copy")["ok"]  # an older page still asks for text only
    assert get("start")["more"]
    get("start", 2, False)
    get("cancel")
    get("next", ok=False)
    assert get("start")["more"]
    assert say("clip different")["ok"]
    get("next", ok=False)
    assert say("copy")["text"] == "different"
    offer_picture(c, s)
    assert get("start")["more"]
    s.cmd("share-pause", a["guest"]["share"], "on")
    get("next", ok=False)
    get("formats", ok=False)
    s.cmd("share-pause", a["guest"]["share"], "off")
    assert get("start")["more"]
    s.cmd("share-pause", a["guest"]["share"], "on")
    s.cmd("share-pause", a["guest"]["share"], "off")
    get("next", ok=False)
    pieces = bytearray()
    while True:
        reply = get("next" if pieces else "start", 3)
        assert reply["size"] == len(png)
        data = base64.b64decode(reply["data"], validate=True)
        assert 0 < len(data) <= 48 * 1024
        pieces.extend(data)
        if not reply["more"]:
            break
        assert say("here")["ok"]  # no unsolicited next piece
    assert pieces == png
    get("next", 3, False)
    assert get("formats")["png"]
    page.close()


def test_picture_from_a_slow_app(s):
    """Do not read any bytes until asked. Let the app go on cancel and disconnect."""
    _, port = the_door(s)
    page = Browser(port, "screen=own&name=Lee&width=390&height=750")
    page.viewer()
    c = next(a["cursor"] for a in s.cmd("audiences")["audiences"] if a["name"] == "Lee")
    app = Told(s, c)
    window = app.new("app")
    s.cmd("focus", c, window)
    s.cmd("key", c, "a")
    app.do("copy", "app", "words", "text/plain,image/png")
    app.listen()

    def answer():
        while True:
            kind, data = page.message()
            if kind == 1:
                return json.loads(data)

    page.send(1, b"get-picture 1 formats")
    offered = answer()
    assert offered["png"] and offered["text"] and not app.heard("asked-for")
    page.send(1, b"copy")
    assert answer()["text"] == "words"
    page.send(1, b"get-picture 2 start")
    assert not answer()["ok"]  # offering image/png does not make these bytes a picture
    s.cmd("key", c, "b")
    app.do("slowly", "app")  # do not close the pipe when all the bytes are in
    app.do("copy", "app", 8388609, "image/png", "many")
    page.send(1, b"get-picture 3 start")
    rejected = answer()
    assert not rejected["ok"] and "too large" in rejected["error"] and "data" not in rejected, rejected.keys()
    app.do("rest", "app", "late")
    s.cmd("key", c, "c")
    app.do("copy", "app", "half", "image/png")
    files = lambda: len(os.listdir(f"/proc/{s.proc.pid}/fd"))
    before = files()
    for closing in (False, True):
        app.listen()
        page.send(1, b"get-picture 4 start")
        wait_for(lambda: app.heard("sending"), "the app starting to send a PNG")
        if closing:
            page.close()
        else:
            page.send(1, b"typing")
            assert answer()["to"] == "typing"
            page.send(1, b"get-picture 4 cancel")
            assert answer()["ok"]
        wait_for(lambda: files() <= before, "the reader to let go")
        app.do("rest", "app", "late")
        assert "nobody reads" in app.said()[app.at:]
    s.alive()


def test_picture_reads_on_loan(s):
    """Like words, only the agent's own picture, still theirs at each request."""
    share, agent = lend(s, "windows=own", "Robin")
    c = share["cursor"]
    offer_picture(c, s)
    for who in (1, c):
        for what in ("formats", "png-read", "png-next"):
            assert not agent.cmd("clip", who, what)["ok"]
    png = offer_picture(c, agent)
    assert agent.cmd("clip", c, "formats")["png"]
    first = agent.cmd("clip", c, "png-read")
    assert first["more"] and first["size"] == len(png)
    assert agent.cmd("clip", c, "png-next")["more"]
    assert not s.q.cmd("clip", c, "png-next")["ok"]
    s.cmd("share-pause", share["id"], "on")
    s.cmd("share-pause", share["id"], "off")
    assert not agent.cmd("clip", c, "png-next")["ok"]
    assert agent.cmd("clip", c, "png-read")["more"]
    s.cmd("lock")
    assert not s.q.cmd("clip", c, "formats")["ok"]
    assert not s.q.cmd("clip", c, "png-read")["ok"]
    s.type(1, "pw\n")
    assert not agent.cmd("clip", c, "png-next")["ok"]


test_picture_reads_on_loan.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_picture_reads_are_bounded(s):
    """Leave room for people even when a loan has two pictures on the way."""
    share, agent = lend(s, "windows=own", "Robin")
    c = share["cursor"]
    offer_picture(c, agent)
    others = [qooctl.Qoo(s.env["QOO_SOCKET"]) for _ in range(5)]
    try:
        for line in others[:2]:
            assert line.raw("as " + share["token"])["ok"]
            assert line.cmd("clip", c, "png-read")["more"]
        assert not agent.cmd("clip", c, "png-read")["ok"]
        for line in others[2:4]:
            assert line.cmd("clip", c, "png-read")["more"]
        assert not others[4].cmd("clip", c, "png-read")["ok"]
        assert others[0].cmd("clip", c, "formats")["png"]  # a different command releases the rest
        assert agent.cmd("clip", c, "png-read")["more"]
    finally:
        for line in others:
            line.file.close()
            line.sock.close()


def test_words_by_the_door(s):
    """Somebody with a screen of their own types any letter there is, and copies and
    pastes between that and the machine their browser is on. It is their own
    clipboard, and nobody else's."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    come = lambda name: Browser(port, f"screen=own&name={name}&width=1000&height=700")

    def tell(who, text):
        who.send(1, text.encode())
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    alex, robin = come("Alex"), come("Robin")
    alex.viewer(), robin.viewer()
    cursors = {c["name"]: c["id"] for c in s.cursors().values()}
    # Where no window is, there is nothing to type in, and it is said so.
    told = tell(alex, "type hello")
    assert told["to"] == "type" and not told["ok"] and "window" in told["error"], told
    typed = os.path.join(s.dir, "typed.txt")
    s.cmd("move", cursors["Alex"], 500, 350)
    s.terminal(cursors["Alex"], typed)
    words = "é ß € ñ Å 中文 🙂 e\u0301 \\n |x|"
    assert tell(alex, "type " + words + "\n") == {"to": "type", "ok": True}
    expect_file(typed, words + "\n")
    assert tell(alex, "type abX\b" + "c\r\n")["ok"]
    expect_file(typed, words + "\nabc\n")
    # On the clipboard, and into the app; and out again.
    assert not tell(alex, "copy")["ok"]
    assert tell(alex, "clip von zuhause: ä\tb")["ok"] and tell(robin, "clip other")["ok"]
    assert tell(alex, "copy") == {"to": "copy", "ok": True, "text": "von zuhause: ä\tb"}
    assert tell(robin, "copy")["text"] == "other" and not s.q.cmd("clip", 1)["ok"]
    s.cmd("key", cursors["Alex"], "ctrl+shift+v")
    assert tell(alex, "type \n")["ok"]
    expect_file(typed, words + "\nabc\nvon zuhause: ä\tb\n")
    many = "ab ü\n" * 20000
    assert tell(alex, "clip " + many)["ok"] and tell(alex, "copy")["text"] == many
    assert "too much" in tell(alex, "type " + "x" * 2001)["error"]
    assert "too much" in tell(alex, "clip " + "x" * (256 * 1024 + 1))["error"]
    # No command of its own can be made of it, whatever is in there.
    for text in ("copy\nquit", "type\nquit", "quit", "\nquit"):  # (that is nothing it knows)
        alex.send(1, text.encode())
    for text in ("type x\nquit\n", "clip x\nquit", "clip x\0y\x1bz", "copy audience=1"):
        assert tell(alex, text)["ok"], text
    assert tell(alex, "copy")["text"] == "xyz"
    assert s.cmd("cursors")["ok"]
    # While they are paused, or the screen is locked, there is none of it.
    share = next(x["guest"]["share"] for x in s.cmd("audiences")["audiences"] if x["name"] == "Alex")
    s.cmd("share-pause", share, "on")
    assert not tell(alex, "type x")["ok"] and not tell(alex, "copy")["ok"] and not tell(alex, "clip x")["ok"]
    s.cmd("share-pause", share, "off")
    assert tell(alex, "copy")["ok"]
    # An app that is slow to hand over what was copied holds up nothing else of
    # theirs. And with their window goes what is still to be typed.
    app = Told(s, cursors["Alex"])
    app.new("app")
    app.do("slowly", "app")
    s.cmd("key", cursors["Alex"], "a")
    app.do("copy", "app", "half")
    app.listen()
    alex.send(1, b"copy")
    wait_for(lambda: app.heard("sending"), "it to be asked")
    s.cmd("focus", cursors["Alex"], next(w["id"] for w in s.windows().values() if w["app_id"] == "foot"))
    assert tell(alex, "type there\n") == {"to": "type", "ok": True}
    app.do("rest", "app", "-whole")
    assert json.loads(alex.message()[1]) == {"to": "copy", "ok": True, "text": "half-whole"}
    before = len(wait_for(lambda: read(typed).endswith("there\n") and read(typed), "what was typed"))
    # Have the goodbye waiting with the words, even if we take our time sending them.
    os.kill(door.pid, signal.SIGSTOP)
    try:
        for _ in range(8):
            alex.send(1, b"type " + (b"y" * 99 + b"\n") * 20)
        alex.send(8, b"\x03\xe8")  # (goodbye)
    finally:
        os.kill(door.pid, signal.SIGCONT)
    wait_for(lambda: not any(a["name"] == "Alex" for a in s.cmd("audiences")["audiences"]), "Alex to go")
    assert len(read(typed)) - before < 8000, len(read(typed)) - before
    assert tell(robin, "copy")["text"] == "other"
    # Type and Clipboard also reach qoo's own fields, without a window.
    c = cursors["Robin"]
    s.cmd("launcher", c, "open")
    assert tell(robin, "type abc")["ok"]
    s.cmd("key", c, "shift+Left")
    assert tell(robin, "clip α\nβ")["ok"]
    s.cmd("key", c, "ctrl+v")
    wait_for(lambda: sheet(s, c)["query"] == "abα β", "paste from the page")
    s.cmd("key", c, "ctrl+a")
    s.cmd("key", c, "ctrl+c")
    assert tell(robin, "copy")["text"] == "abα β"
    s.alive()


def test_door_at_restart(s):
    """Only an explicit restart names the previous session to a returning page."""
    env = dict(s.env, QOO_SCREEN_SESSION="second", QOO_RESTARTED_FROM="first")
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"),
                             "--listen", "127.0.0.1:0"], env=env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    told = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=10).read())
    assert told["restartedFrom"] == "first" and told["session"] == "second"
    one = Browser(port, "screen=main")
    viewer = one.viewer()
    one.send(1, b"here")
    while True:
        kind, data = one.message()
        if kind == 1:
            assert json.loads(data)["session"] == "second"
            break


def test_words_at_the_main_screen(s):
    """At the main screen as well they type any letter there is, and copy and paste: each
    with the cursor that is theirs there, whatever others at that screen do."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def tell(who, text):
        who.send(1, text.encode())
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    one, two = Browser(port, "screen=main"), Browser(port, "screen=main")
    first, second = one.viewer(), two.viewer()
    cursors = lambda: {c["id"]: (round(c["x"]), round(c["y"])) for c in s.cursors().values()}
    # Whoever is there first has the cursor there is, and the next one another: also if
    # they have not moved anything yet. (Its server may still be at it when it says it is.)
    wait_for(lambda: "not yet" not in tell(one, "copy")["error"], "the first to be there")
    assert list(cursors()) == [1]
    told = tell(one, "type hello")
    assert told["to"] == "type" and not told["ok"] and "window" in told["error"], told
    wait_for(lambda: tell(two, "clip of the other")["ok"], "the other to be there")
    assert len(cursors()) == 2
    other = max(cursors())
    first.pointer(300, 300)
    second.pointer(900, 500)
    wait_for(lambda: cursors() == {1: (300, 300), other: (900, 500)}, "each to move their own")
    typed, theirs = os.path.join(s.dir, "typed.txt"), os.path.join(s.dir, "theirs.txt")
    s.terminal(1, typed)
    s.terminal(other, theirs)
    words = "é ß € 中文 🙂 \\n |x|"
    assert tell(one, "type " + words + "\n") == {"to": "type", "ok": True}
    assert tell(two, "type abX\bc\r\n")["ok"]
    expect_file(typed, words + "\n")
    expect_file(theirs, "abc\n")
    assert tell(one, "clip von zuhause: ä")["ok"]
    assert tell(one, "copy") == {"to": "copy", "ok": True, "text": "von zuhause: ä"}
    assert tell(two, "copy")["text"] == "of the other"
    s.cmd("key", 1, "ctrl+shift+v")
    assert tell(one, "type \n")["ok"]
    expect_file(typed, words + "\nvon zuhause: ä\n")
    # It is as big as it is, and none of it is a command of theirs.
    before = s.cmd("outputs")
    for text in ("size 640x480", "away", "quit", "\nquit"):
        one.send(1, text.encode())
    assert tell(one, "clip x\nquit")["ok"] and tell(one, "copy")["text"] == "x\nquit"
    assert s.cmd("outputs") == before
    # A name that nobody has, or only a part of one, is nobody's.
    for name in ("", "qoo-viewer-", "x"):
        assert not s.q.cmd("clip", "viewer=" + name)["ok"], name
    # The screen is unlocked by typing, and by nothing else.
    s.cmd("lock")
    assert not tell(one, "copy")["ok"] and not tell(one, "clip y")["ok"]
    assert tell(one, "type wrong\n")["ok"]
    assert tell(one, "type open sesame\n")["ok"]
    wait_for(lambda: tell(one, "copy")["ok"], "it to be unlocked")
    assert tell(one, "copy")["text"] == "x\nquit"
    offer_picture(1, s)
    assert tell(one, "get-picture 1 start")["more"]
    assert not tell(two, "get-picture 1 start")["ok"]
    assert tell(one, "get-picture 1 cancel")["ok"]
    # Who has gone has no cursor there.
    one.send(8, b"\x03\xe8")
    assert tell(two, "copy")["text"] == "of the other"
    s.alive()


test_words_at_the_main_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_who_is_at_the_other_end(s):
    """scripts/qoo-gate knows whose machine an address is, as Tailscale has it;
    and that it is nobody's if that is not certain."""
    gate = script("qoo-gate")
    known = {host: machine(host, *who) for host, who in {
        "100.64.0.2": (7, "me@example.com", "Sam"), "fd7a:115c:a1e0::2": (7, "me@example.com", "Sam"),
        "100.64.0.3": (8, "me@example.com"), "100.64.0.1": (7, "me@example.com"), "192.0.2.1": (7, "me@example.com"),
        "100.64.0.7": (9, "tagged-devices"), "100.64.0.10": (0, "me@example.com"),
        "100.64.0.11": ("7", "me@example.com"), "100.64.0.12": (True, "me@example.com")}.items()}
    known["100.64.0.4"] = machine("100.64.0.4", 7, "me@example.com", Tags=["tag:server"])
    known["100.64.0.5"] = machine("100.64.0.6", 7, "me@example.com")
    known["100.64.0.8"] = {"Node": {"Addresses": ["100.64.0.8/32"]}}
    path = os.path.join(s.dir, "tailscaled")
    asked = tailscale(path, known)
    tell = lambda host: asyncio.run(gate.who_is(path, host, 5))
    me = {"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True}
    assert tell("100.64.0.2") == tell("::ffff:100.64.0.2") == tell("fd7a:115c:a1e0::2") == me
    # The same login, and yet somebody else.
    assert tell("100.64.0.3") == {"account": "ts:8", "login": "me@example.com", "name": "", "owner": False}
    # This machine, one with a tag, one that passes on what is another's, those that
    # are no person's, one that is not all told, and those from elsewhere.
    for host in ("100.64.0.1", "fd7a:115c:a1e0::1", "100.64.0.4", "100.64.0.5", "100.64.0.7", "100.64.0.8", "100.64.0.9",
                 "100.64.0.10", "100.64.0.11", "100.64.0.12", "192.0.2.1", "127.0.0.1", "172.17.0.1", "::1", "", "x"):
        told = tell(host)
        assert told["account"] is None and told["why"], (host, told)
    assert not any("192.0.2" in said or "127.0.0.1" in said for said in asked.said)
    assert asyncio.run(gate.who_is(os.path.join(s.dir, "none"), "100.64.0.2", 5))["account"] is None
    # An address has to be of an interface here, to be sure where it comes in.
    try:
        assert gate.brought_by("127.0.0.1") is None and not gate.brought_by("100.64.0.1")
    except OSError as error:
        assert "does not have the address" in str(error)
    # A way in that could not be opened anew is tried again, until it can be.
    tried = []

    async def again():
        way = gate.Way(gate.Gate(None), "127.0.0.1", 0)
        await way.open()
        gate.brought_by = lambda host: ("lo", 2)
        listen = gate.listen

        async def not_yet(*words):
            tried.append(words)
            if len(tried) < 3:
                raise OSError("taken")
            return await listen(*words)
        gate.listen = not_yet
        for _ in range(5):
            await way.look()
        assert len(tried) == 3 and not way.server.done(), tried
        held = way.line
        await way.close()
        assert held.fileno() == -1  # even before the accept task first runs

    asyncio.run(again())
    wrong = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-gate"), "--tailscaled", path,
                            "--listen", "100.64.0.1:0", "--door", path], capture_output=True, text=True, timeout=20)
    assert wrong.returncode and "does not have the address" in wrong.stderr, wrong
    s.alive()


def test_the_gate_closes(s):
    """Reopening the listener frees the old socket. Stopping the gate closes
    those waiting for a first byte or a TLS handshake, leaving unrelated work alone."""
    gate = script("qoo-gate")
    name, host = "qoo.example.invalid", "127.0.0.1"
    pair, _ = certificate(s, name, 1)
    path = os.path.join(s.dir, "tailscaled")
    tailscale(path, {}, pairs={name: pair})
    on = os.path.join(s.dir, "on")
    open(on, "w").close()
    chosen = types.SimpleNamespace(listen=[(host, 0)], certificate=name, tailscaled=path, watch=[on])
    opened, greeting = [], asyncio.Event()
    original = gate.Way.open

    async def opened_here(way):
        await original(way)
        opened.append(way.line)
        if len(opened) == 1:
            gate.brought_by = lambda host: ("lo", 2)

    async def end():
        before = asyncio.all_tasks()
        peek = gate.first_byte

        async def first_byte(line):
            byte = await peek(line)
            if byte == gate.HELLO:
                greeting.set()
            return byte

        gate.Way.open = opened_here
        gate.first_byte = first_byte
        server = asyncio.create_task(gate.run(chosen))
        while len(opened) < 2:
            await asyncio.sleep(0.01)
        assert opened[0].fileno() == -1
        at = opened[1].getsockname()
        with socket.create_connection(at, 2) as silent, socket.create_connection(at, 2) as hello:
            hello.sendall(b"\x16\x03")
            await greeting.wait()
            os.unlink(on)
            await server
            assert silent.recv(1) == hello.recv(1) == b""
        assert opened[-1].fileno() == -1
        assert asyncio.all_tasks() == before

    asyncio.run(asyncio.wait_for(end(), 8))
    s.alive()


def door_with_a_sign_in(s, known, *more, **as_tailscale):
    """What people come in by who are known to Tailscale. Returns its port, what asks it who
    is there, both programs, and the file it ends with."""
    door, alive = os.path.join(s.dir, "door"), os.path.join(s.dir, "on")
    open(alive, "w").close()
    tailscale(os.path.join(s.dir, "tailscaled"), known, **as_tailscale)
    inside = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--gate", door,
                               "--stay", "1", "--name", "qoo.example.invalid",
                               *(["--macs-beside"] if "--macs" in more else [])], env=s.env, text=True,
                              stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(inside)
    assert inside.stdout.readline().strip() == f"qoo-door: {door}" and os.stat(door).st_mode & 0o077 == 0
    # (Here everybody comes from an address of this machine, so those have to do.)
    server = subprocess.Popen([sys.executable, "-B", "-c", """
import importlib.machinery, importlib.util, ipaddress, sys
loader = importlib.machinery.SourceFileLoader("gate", sys.argv.pop(1))
gate = importlib.util.module_from_spec(importlib.util.spec_from_loader("gate", loader))
loader.exec_module(gate)
gate.THEIRS.append(ipaddress.ip_network("127.0.0.0/8"))
gate.brought_by = lambda host: ("lo", len(open(sys.argv[-1]).read()))
# These connections are all local. Simulate one near device and one farther away.
gate.near = lambda line: line.getpeername()[0] == "127.0.0.3"
gate.FIRST, gate.RENEW, gate.AGAIN = 1, 0.5, 0.5
gate.main()""", os.path.join(ROOT, "scripts", "qoo-gate"), "--listen", "127.0.0.1:0", "--door", door,
                               "--tailscaled", os.path.join(s.dir, "tailscaled"), *more, "--while", alive],
                              text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(server)
    port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def here(come_from, before=b""):
        line = socket.create_connection(("127.0.0.1", port), timeout=10, source_address=(come_from, 0))
        line.sendall(before)
        line.sendall(f"GET /api/here HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nTailscale-User-Login: me@example.com\r\n"
                     "X-Forwarded-For: 127.0.0.2\r\nConnection: close\r\n\r\n".encode())
        said = b""
        while more := line.recv(65536):
            said += more
        return json.loads(said.partition(b"\r\n\r\n")[2])
    return port, here, inside, server, alive


def test_owner_at_the_main_screen(s):
    """The owner is an admin there by a browser, whatever was said of somebody else who had
    that place: for as long as they are there, and nothing of it is kept."""
    port, here, inside, server, alive = door_with_a_sign_in(s, {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam")})
    alex = Own(s, "Alex", home=True)
    at = lambda: {p["cursor"]: p for p in s.cmd("people")["people"] if p["here"] and p["cursor"]}

    def comes():
        """Somebody with a mouse of their own, and the cursor they are given."""
        before, wire = set(at()), Wire(os.path.join(s.runtime, "wayland-0"))
        wire.mouse()
        wire.move(400, 300)
        return wire, max(wait_for(lambda: set(at()) - before, "another mouse"))

    def saved():
        with open(os.path.join(s.dir, ".config", "qoo", "settings")) as file:
            return [line for line in file if line.startswith("seat.")]

    # (The first mouse is that of whoever is there already.)
    first = Wire(os.path.join(s.runtime, "wayland-0"))
    first.mouse()
    first.move(300, 300)
    wait_for(lambda: round(s.cursors()[1]["x"]) == 300, "the first mouse")
    wire, two = comes()
    s.cmd("person", at()[two]["id"], "admin", "off")
    before = saved()
    assert before == [f"seat.{two} = plain\n"], before
    wire.line.close()
    wait_for(lambda: two not in at(), "them to be gone")
    # Whoever comes next has that place as it was left.
    wire, again = comes()
    assert again == two and not at()[two]["admin"]
    wire.line.close()
    wait_for(lambda: two not in at(), "them to be gone")
    mine = Browser(port, "screen=main", come_from="127.0.0.2")
    view = mine.viewer()
    view.pointer(500, 400)
    wait_for(lambda: two in at(), "the owner at the main screen")
    assert at()[two]["admin"], at()
    assert [at()[one]["called"] for one in (1, two)] == ["Main screen", str(two)]  # (two, and not one name)
    # They would shut themselves out by the switch for people to join. That is for who is at the machine.
    s.cmd("address", "http://desk.example:6082/", "signin")
    s.cmd("sheet", two, "settings", "qooers")
    assert not sheet_row(s, "joining", two)["enabled"], sheet_row(s, "joining", two)
    s.cmd("sheet", two, "close")
    # So the homes of others are theirs to go to, by the button for it.
    desk = Desk(s, two)
    at_desk_visit(s, desk, alex.who)
    # Nobody takes it from them; and it is not kept for whoever is there next.
    assert not s.q.cmd("person", at()[two]["id"], "admin", "off")["ok"]
    assert s.q.cmd("person", at()[two]["id"], "admin", "on")["ok"] and saved() == before
    mine.close()
    wait_for(lambda: two not in at(), "the owner to leave")
    wire, again = comes()
    assert again == two and not at()[two]["admin"] and saved() == before
    for name in ("", "qoo-viewer-", "x" * 35):
        assert not s.q.cmd("person", "viewer", name)["ok"], name


def test_signing_in_at_the_door(s):
    """With a sign-in, the page is told who somebody is by where they come from.
    What they say themselves counts for nothing."""
    port, here, inside, server, alive = door_with_a_sign_in(s, {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam"),
        "127.0.0.3": machine("127.0.0.3", 8, "alex@example.com", "Alex\n|x"),
        "127.0.0.8": machine("127.0.0.8", 8, "alex@example.com", "A phone"),
        "127.0.0.4": machine("127.0.0.4", 7, "me@example.com", Tags=["tag:server"])})
    me, alex = "127.0.0.2", "127.0.0.3"
    own = lambda come_from, **more: Browser(port, "screen=own&name=Sam&width=1000&height=700", come_from=come_from, **more)
    main = lambda come_from: Browser(port, "screen=main", come_from=come_from)
    questions = lambda: [n for n in s.notifications() if n["summary"].startswith("Let ")]
    # Nobody in particular: told nothing, and let in nowhere.
    for nobody in ("127.0.0.4", "127.0.0.5", "127.0.0.6"):
        told = here(nobody)
        assert re.fullmatch(r"/[0-9a-f]{16}/page\.js", told.pop("page"))
        assert told == {"ok": True, "signin": True, "main": False, "you": None, "people": []}
        for way in (own, main):
            assert "cannot be told who you are" in way(nobody).reason()
    # Somebody who writes such a line themselves: it is no first line any more.
    line = json.dumps({"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True}).encode() + b"\n"
    try:
        assert "you" not in here(alex, line)
    except ValueError:
        pass  # (it was told that this is not understood)
    # The owner is in, and may have the main screen.
    told = here(me)
    assert (told["you"]["name"], told["you"]["state"], told["you"]["admin"], told["main"]) == ("Sam", "in", True, True), told
    assert told["you"]["owner"] is True and not told["you"].get("resume")
    assert [p["name"] for p in told["people"]] == ["Main screen"], told
    assert not any(p.get("login") for p in s.cmd("people")["people"])  # (looking at the page is not coming in)
    mine = own(me).viewer()
    assert (mine.width, mine.height) == (1000, 700)
    # Somebody new: told nothing but who they are. By coming to the door they ask.
    told = here(alex)
    assert told["you"] == {"login": "alex@example.com", "state": "new", "admin": False, "owner": False,
                           "name": "Alex|x", "color": None}
    assert told["people"] == [] and told["main"] is False and not questions()
    assert "not been let in yet" in own(alex).reason()
    note = wait_for(questions, "the question")[0]
    assert "Let Alexx in?" == note["summary"] and here(alex)["you"]["state"] == "asked", note
    ask = Browser(port, "screen=ask", come_from=alex, Sec_WebSocket_Extensions="permessage-deflate")
    assert "Sec-WebSocket-Extensions" not in ask.head and ask.reason() == ""
    assert "not been let in yet" in main(alex).reason() and len(questions()) == 1
    answer(s, 1, note)
    wait_for(lambda: here(alex)["you"]["state"] == "in", "them to be let in")
    reader = here(alex)["reader"]
    assert re.fullmatch("[0-9a-f]{32}", reader) and reader == here(alex)["reader"] != here(me)["reader"]
    their = own(alex).viewer()
    names = {p["name"]: p for p in s.cmd("people")["people"]}
    assert names["Alexx"]["login"] == "alex@example.com" and names["Alexx"]["audience"], names  # (and not Sam's)
    wait_for(lambda: {"Sam", "Alexx", "Main screen"} <= {p["name"] for p in here(alex)["people"]}, "them all to be told")
    assert "alex@" not in json.dumps(here(me)["people"]) and "ts:" not in json.dumps(here(me))
    # The main screen is only for the owner; not for another admin either.
    for admin in ("off", "on"):
        s.cmd("person", names["Alexx"]["id"], "admin", admin)
        there = main(alex)
        assert there.recv(65536) == b"" and "whoever this machine belongs to" in there.why  # (not a moment of it)
        told = here(alex)
        assert (told["main"], told["you"]["admin"], told["you"]["owner"]) == (False, admin == "on", False), told
    there = main(me)
    there.viewer()
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        time.sleep(3.5)  # (whether it is theirs still is being asked)
        os.kill(max(started_by(inside)), signal.SIGKILL)
        began = time.monotonic()
        assert "stopped" in there.reason() and there.code == 1012 and time.monotonic() - began < 5, there.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    s.cmd("person", names["Alexx"]["id"], "admin", "off")
    # For as long as it is theirs. (It is somebody else's from now on; and then theirs again.)
    there = main(me)
    there.viewer()
    kim = s.cmd("person", "signed", "owner", "ts:77", "kim@example.com", "Kim")["person"]
    assert "whoever this machine belongs to" in there.reason()
    main(me).viewer()
    s.cmd("person", kim["id"], "forget")
    assert [p["name"] for p in s.cmd("people")["people"] if p["owner"]] == ["Sam"]
    # Another device of theirs, whatever it says it is called: one person, one screen.
    phone = "127.0.0.8"
    assert here(phone)["you"]["name"] == "Alexx" and here(phone)["you"]["state"] == "in"
    before = s.cmd("audiences")["audiences"]
    second = own(phone).viewer()
    now = s.cmd("audiences")["audiences"]
    assert len([p for p in s.cmd("people")["people"] if p.get("login") == "alex@example.com"]) == 1
    assert [a["id"] for a in now] == [a["id"] for a in before] and len(now) == 2, now
    s.cmd("desktop", next(c["id"] for c in s.cursors().values() if c["name"] == "Alexx"), 2)
    # Shown out: at once, with all they have, and not in again. Nobody else is.
    s.cmd("person", names["Alexx"]["id"], "enter", "off")
    assert "closed" in their.s.reason() and "closed" in second.s.reason()
    assert "not let in here" in own(phone).reason()
    assert [a["id"] for a in s.cmd("audiences")["audiences"]] == [a["id"] for a in now if a["name"] == "Sam"]
    mine.frame()  # (which is still sent)
    assert "not let in here" in own(alex).reason() and here(alex)["people"] == [] and not questions()
    # Who is gone without a word is gone, and not only once they have been silent
    # for a minute.
    s.cmd("person", names["Alexx"]["id"], "enter", "on")
    their = own(alex)
    their.viewer()
    is_here = lambda: next(p for p in s.cmd("people")["people"] if p["name"] == "Alexx")["audience"]
    assert is_here() and here(alex)["you"]["resume"]
    their.line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    their.close()
    wait_for(lambda: not is_here(), "their screen to end", timeout=8)
    assert not here(alex)["you"].get("resume")
    # Tailscale is started anew, and its interface is another one: open again there.
    def listens():
        with open("/proc/net/tcp") as file:
            return [line.split()[9] for line in file if line.split()[1:4:2] == [f"0100007F:{port:04X}", "0A"]]
    was = listens()
    with open(alive, "a") as file:
        file.write("x")
    wait_for(lambda: len(was) == len(listens()) == 1 and listens() != was, "it to listen anew")
    assert here(me)["you"]["state"] == "in"
    # A good deal at once arrives whole; and it all ends with its file.
    page = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/page.js"), timeout=10).read()
    check_page_script(page)
    os.unlink(alive)
    assert server.wait(8) == 0
    s.alive()


def test_https_at_the_door(s):
    """With a certificate the same address is there by https too, and who somebody is
    is known as before. Without one there is only http. A newer one is taken on."""
    name = "qoo.example.invalid"
    me, alex = "127.0.0.2", "127.0.0.3"
    first, second = certificate(s, name, 1), certificate(s, name, 2)
    pairs = {}
    port, here, inside, server, alive = door_with_a_sign_in(
        s, {me: machine(me, 7, "me@example.com", "Sam"), alex: machine(alex, 8, "alex@example.com", "Alex")},
        "--certificate", name, pairs=pairs)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line.strip()) for line in server.stdout], daemon=True).start()

    def secure(come_from, trusts):
        context = ssl.create_default_context(cafile=trusts)
        return context.wrap_socket(socket.create_connection(("127.0.0.1", port), 10, (come_from, 0)), server_hostname=name)

    def asks(line, path):
        with line:
            line.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}:{port}\r\n"
                         f"Origin: https://{name}:{port}\r\nConnection: close\r\n\r\n".encode())
            said = b""
            while more := line.recv(65536):
                said += more
            return said.partition(b"\r\n\r\n")[2]

    # None yet: it says so once, and http is there. Who begins with TLS is not kept waiting.
    assert "no certificate for " + name in lines.get(timeout=10)
    assert here(me)["you"]["name"] == "Sam"
    try:
        with secure(me, first[1]):
            raise AssertionError("it speaks TLS without a certificate")
    except OSError:
        pass
    pairs[name] = first[0]
    assert lines.get(timeout=10) == f"qoo-gate: https://{name}:{port}/ is 127.0.0.1:{port}"
    # Who they are is where they come from, also this way; and http is as it was.
    for host, called in ((me, "Sam"), (alex, "Alex")):
        assert json.loads(asks(secure(host, first[1]), "/api/here"))["you"]["name"] == called == here(host)["you"]["name"]
    page = asks(secure(me, first[1]), "/page.js")
    check_page_script(page)
    # A screen of their own, with pictures going down and keys going up.
    line = secure(me, first[1])
    own = Browser(port, "screen=own&name=Sam&width=1000&height=700", line=line,
                  Host=f"{name}:{port}", Origin=f"https://{name}:{port}")
    viewer = own.viewer()
    assert (viewer.width, viewer.height) == (1000, 700)
    viewer.frame()
    # The next one is for those who come from then on.
    pairs[name] = second[0]
    assert "https://" in lines.get(timeout=10)
    asks(secure(me, second[1]), "/api/here")
    viewer.frame()
    # One that is of no use changes nothing.
    pairs[name] = b"nothing"
    assert "no newer certificate" in lines.get(timeout=10)
    asks(secure(me, second[1]), "/api/here")
    # Who says nothing, and who stops in the middle of it, is let go of; nobody waits for them.
    silent = [socket.create_connection(("127.0.0.1", port), 10) for _ in range(2)]
    silent[1].sendall(b"\x16\x03")
    began = time.monotonic()
    assert here(me)["you"]["name"] == "Sam" and time.monotonic() - began < 0.9
    for one in silent:
        with one:
            one.settimeout(6)
            assert one.recv(1) == b""
    for fd in os.listdir(f"/proc/{server.pid}/fd"):
        try:
            assert "certificate" not in os.readlink(f"/proc/{server.pid}/fd/{fd}")
        except FileNotFoundError:
            pass  # a connection has just closed
    own.close()
    os.unlink(alive)
    assert server.wait(8) == 0
    s.alive()


def test_named_tabs_and_devices(s):
    """Two devices share one account's screen, including its size, until one
    leaves. A second account's viewers come and go independently."""
    first, second = "127.0.0.2", "127.0.0.3"
    port, here, door, *_ = door_with_a_sign_in(s, {
        host: machine(host, 7, "owner@example.invalid", "Owner") for host in (first, second)})

    def come(which, host=first, width=800, height=520):
        return Browser(port, f"screen=own&width={width}&height={height}&{which}", come_from=host)

    def screens():
        return {a["name"]: (a["id"], a["cursor"], a["width"], a["height"])
                for a in s.cmd("audiences")["audiences"]}

    one, two = come("new=Desk"), come("new=Reading")
    one.viewer()
    two.viewer()
    ids = {p["name"]: "as=" + p["id"] for p in here(first)["yours"]}
    desk, reading = screens()["Desk"], screens()["Reading"]
    assert desk[0] != reading[0] and desk[1] != reading[1]
    phone = come(ids["Desk"], second, 390, 740)
    other = phone.viewer()
    assert (other.width, other.height) == desk[2:]
    for _ in range(3):
        # Abandon one during setup, close another just after it has a viewer.
        early = come(ids["Reading"], second)
        late = come(ids["Desk"])
        early.close()
        late.viewer().close()
    wait_for(lambda: len(started_by(door)) == 3, "only the three viewers left")
    assert screens() == {"Desk": desk, "Reading": reading}
    one.close()
    wait_for(lambda: screens().get("Desk") == (*desk[:2], 390, 740), "the phone to set the size")
    two.close()
    wait_for(lambda: list(screens()) == ["Desk"], "the other account to leave")
    assert set(s.cursors()) == {1, desk[1]}
    phone.close()
    wait_for(lambda: not screens() and not started_by(door) and list(s.cursors()) == [1], "all to leave")
    assert {p["name"]: "as=" + p["id"] for p in here(first)["yours"]} == ids
    assert "How big" in come("new=Draft", width="bad").reason()
    assert {p["name"] for p in here(first)["yours"]} == set(ids)
    s.alive()


def test_coming_in_as_somebody_else(s):
    """The owner has several accounts, each with a screen and rights of its own,
    and comes in as one of them. Nobody else does, or is told that they are there."""
    port, here, *_ = door_with_a_sign_in(s, {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam"),
        "127.0.0.3": machine("127.0.0.3", 8, "alex@example.com", "Alex")})
    me, alex, nobody = "127.0.0.2", "127.0.0.3", "127.0.0.9"
    come = lambda where, more: Browser(port, "screen=own&width=1000&height=700&" + more, come_from=where)
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    yours = lambda: {one["name"]: one for one in here(me)["yours"]}
    assert here(me)["yours"] == [] and "yours" not in here(alex) and "yours" not in here(nobody)
    # A new one by its name, as it is kept. It is nobody's sign-in, and no admin.
    work = come(me, "new=%20Work%20%20one").viewer()
    assert (work.width, work.height) == (1000, 700)
    told = people()["Work one"]
    assert told["named"] and told["audience"] and not told["admin"] and not told["owner"], told
    assert (told["login"], told["entry"], told["level"]) == (None, "in", "use"), told
    assert people()["Sam"]["audience"] is None and not people()["Sam"]["named"]
    one = wait_for(lambda: yours().get("Work one"), "it to be told")
    assert one == {"id": told["account"][4:], "name": "Work one", "color": told["color"], "here": True,
                   "desktop": "Home"}, one
    # As themselves beside it, and as another: each has a screen, and what is said of one is so for that.
    mine, films = come(me, "name=x").viewer(), come(me, "new=Films").viewer()
    # The page hears which one it is, for coming back when it was new. As themselves they are none.
    for viewer, which in ((work, (one["id"], told["color"])), (mine, (None, None))):
        viewer.s.send(1, b"here 1")
        while (said := viewer.s.message())[0] != 1:
            pass
        said = json.loads(said[1])
        assert (said.get("as"), said.get("color")) == which, said
    assert len({people()[n]["audience"] for n in ("Sam", "Work one", "Films")}) == 3
    out = screen_name(s)
    assert yours()["Films"]["desktop"] == "Home"
    for name in ("Work one", "Films"):
        s.cmd("desktop", people()[name]["cursor"], 1)
    s.cmd("person", people()["Work one"]["id"], "desktop", out, 2, "all")
    s.cmd("person", people()["Work one"]["id"], "level", "nothing")
    wait_for(lambda: yours()["Work one"]["desktop"] == "Desktop 2", "it to be where it may be")
    assert yours()["Films"]["desktop"] == "Desktop 1"
    # By its number it is that one again, with the screen it has; and so by the same name.
    screens = len(s.cmd("audiences")["audiences"])
    for again in ("as=" + one["id"], "new=Work%20one"):
        come(me, again).viewer()
        assert len(s.cmd("audiences")["audiences"]) == screens and people()["Work one"]["account"] == told["account"]
    # Nobody else comes in as one, whatever they say: not somebody who is let in, nor an admin.
    their = s.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
    s.cmd("person", their, "enter", "on")
    for admin in ("off", "on"):
        s.cmd("person", their, "admin", admin)
        for way in ("as=" + one["id"], "new=Mine", "new=", "as="):
            assert "Only whoever this machine belongs to" in come(alex, way).reason(), way
        told = here(alex)
        assert "yours" not in told and one["id"] not in json.dumps(told), told
    assert "cannot be told who you are" in come(nobody, "as=" + one["id"]).reason() and "Mine" not in people()
    # What cannot be, and why. (With no name at all they do not come in as themselves instead.)
    for way, why in (("new=", "Say what you are called"), ("new=" + 40 * "x", "too long"), ("new=a%7Cb", "cannot be used"),
                     ("new=Alex", "called that already"), ("new=Sam", "called that already"), ("new=a%0Ab", "no name"),
                     ("as=", "not there any more"), ("as=ts:7", "not there any more"), ("as=" + str(their), "not there any more")):
        assert why in come(me, way).reason(), way
    assert "no such screen" in Browser(port, "screen=ours&as=" + one["id"], come_from=me).reason()
    # It is closed like any other, and removed when nobody is in as it.
    assert not s.q.cmd("person", people()["Films"]["id"], "enter", "off")["ok"]
    s.cmd("audience", people()["Films"]["audience"], "end")
    assert "closed" in films.s.reason()
    films = yours()["Films"]
    assert films["here"] is False and films["desktop"] is None, films
    s.cmd("person", people()["Films"]["id"], "forget")
    assert "not there any more" in come(me, "as=" + films["id"]).reason() and "Films" not in yours()
    # The machine is somebody else's: whoever is in as one of these is not any more.
    s.cmd("person", "signed", "owner", "ts:77", "kim@example.com", "Kim")
    assert "closed" in work.s.reason() and people()["Work one"]["audience"] is None
    mine.frame()  # (that one is still them)
    s.alive()


def test_somebody_who_signs_in(s):
    """Who has proved who they are is that person wherever they come from and
    whatever they are called. Somebody new is asked about first; nobody gets what
    is theirs by using their name; and shown out, they are out."""
    settings = lambda: s.cmd("settings")["settings"]
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]
    person_of = lambda who: next(p for p in s.cmd("people")["people"] if p["id"] == who)
    questions = lambda: [n for n in s.notifications() if n["summary"].startswith("Let ")]
    screen = lambda who: s.q.cmd("audience", "new", f"person={who}", "screen=1200x760")
    # The owner is an admin, at once.
    owner = signed("owner", "ts:7", "me@example.com", "Sam")
    assert (owner["name"], owner["admin"], owner["entry"], owner["login"]) == ("Sam", True, "in", "me@example.com")
    assert not questions() and screen(owner["id"])["ok"]
    # Somebody new: a question, and nothing for them until it is answered.
    alex = signed("ts:8", "alex@example.com", "Sam")  # (that name is taken)
    assert (alex["name"], alex["admin"], alex["entry"]) == ("Sam 2", False, "asked"), alex
    assert not screen(alex["id"])["ok"] and "alex@example.com" in questions()[0]["body"]
    put = questions()[0]["id"]
    assert [b["text"] for b in questions()[0]["buttons"]] == ["Keep out", "Let Sam 2 in"]
    assert signed("ts:8", "alex@example.com", "Another")["id"] == alex["id"]
    assert [n["id"] for n in questions()] == [put]  # (and it is not put again so soon)
    answer(s, 1, questions()[0])
    wait_for(lambda: person_of(alex["id"])["entry"] == "in", "them to be let in")
    told = screen(alex["id"])["audience"]
    assert told["person"] == alex["id"] and not questions()
    # What is kept: who they are, with what was said of them.
    s.cmd("person", alex["id"], "level", "see")
    assert "Sam 2|see|" in str(settings()) and "|account=ts:8|login=alex@example.com" in str(settings())
    assert any(v.endswith("|account=ts:7|login=me@example.com|admin|owner") for v in settings().values()), settings()
    # By that name, but without having proved it: nothing of theirs.
    for name in ("Sam", "Sam 2"):
        no = s.q.cmd("audience", "new", "screen=1200x760", name)
        assert not no["ok"] and "signs in" in no["error"], no
    for who in (0, 999, person(s, 1)):
        assert not screen(who)["ok"]
    no = s.q.cmd("audience", "new", "screen=1200x760", f"person={owner['id']}")  # (typed as a name)
    assert not no["ok"] and "cannot be used" in no["error"], no
    # The same login, by another provider: somebody else, and it is said so.
    twin = signed("ts:88", "alex@example.com", "Sam 2")
    assert (twin["name"], twin["entry"]) == ("Sam 2 2", "asked") and "NOT the one" in questions()[0]["body"], twin
    s.q.cmd("person", twin["id"], "admin", "on")
    assert not person_of(twin["id"])["admin"]  # (not before they are let in)
    # Somebody was here by that name, who only said so: it is not taken for the same.
    kim = s.cmd("person", "new", text="Kim")["person"]["id"]
    s.cmd("person", kim, "level", "see")
    for account, name, known in (("ts:90", "Kim", True), ("ts:91", "Kimberley", False)):
        new = signed(account, f"{name}@example.org".lower(), name)
        body = next(n["body"] for n in questions() if n["summary"] == f"Let {new['name']} in?")
        assert ("only said that this is their name" in body) == known, body
        assert body.endswith("Can use every window and open apps with your files."), body
        assert person_of(kim)["level"] == "see"
        s.cmd("person", new["id"], "enter", "off")
    # Put away with the other button, it is no answer. Nor is one by somebody who
    # is no admin.
    note = questions()[0]
    time.sleep(0.6)
    s.cmd("move", 1, note["x"] + 40, note["y"] + 20)
    s.cmd("button", 1, "right")
    assert not questions() and person_of(twin["id"])["entry"] == "asked"
    s.cmd("person", twin["id"], "enter", "off")
    jan, guest = signed("ts:89", "jan@example.com", "Jan"), s.new_cursor("Guest")
    s.cmd("person", person(s, guest), "admin", "off")
    answer(s, guest, questions()[0])
    assert person_of(jan["id"])["entry"] == "asked" and questions()
    s.cmd("cursor-remove", guest)
    s.cmd("person", jan["id"], "enter", "off")
    assert not questions()
    # However many ask, nobody else is forgotten for them, nor one of them for another while
    # the question is there; a question goes with whoever is.
    before = {p["id"]: p for p in s.cmd("people")["people"] if p["known"]}
    many = [s.q.raw(f"person signed ts:{n} n{n}@example.com A name that is as long as it can b 2") for n in range(100, 172)]
    assert [r["ok"] for r in many] == [n < 64 - len(before) for n in range(72)], many
    assert all("Too many" in r["error"] for r in many if not r["ok"]), many
    many = [r["person"] for r in many if r["ok"]]
    after = {p["id"]: p for p in s.cmd("people")["people"] if p["known"]}
    assert len({p["name"] for p in many}) > 20 and len(after) == 64 and before.items() <= after.items(), (many, after)
    came = {p["account"]: p["id"] for p in many}
    assert all(came[p["account"]] == n for n, p in after.items() if n not in before), (came, after)
    for p in after.values():
        if p["id"] not in before:
            assert s.cmd("person", p["id"], "forget")["ok"]
    assert not questions(), questions()
    # Two of one name that is cut short, wherever that falls (after a word, in
    # the middle of a letter): two people all the same, and the first stays who it was.
    for n, name in enumerate(("A" * 38 + " Bee", "A" * 37 + "  Bee", "é" * 19 + " x", "é" * 20, "ab " * 13 + "c", "A" * 35 + " 2 b")):
        one, two = (signed(f"ts:{300 + 2 * n + k}", f"c{n}{k}@example.com", name) for k in (0, 1))
        assert one["id"] != two["id"] and one["name"] != two["name"], (one, two)
        assert person_of(one["id"])["account"] == one["account"] and one["name"] == one["name"].strip(), one
        assert s.cmd("person", one["id"], "forget")["ok"] and s.cmd("person", two["id"], "forget")["ok"]
    # What they could do is said as it is; and another login of theirs at once.
    for level, rights in (("nothing", "Can see no windows."),
                          ("box", "Can see grey boxes where the windows are."),
                          ("see", "Can look at every window."),
                          ("nothing+open", "Can only open apps with your files."),
                          ("use", "Can click and type in every window and open apps with your files."),
                          ("use+move", "Can use every window and open apps with your files."),
                          ("all", "Can control every window and open apps with your files.")):
        s.cmd("set", "people.level", level)
        who = signed("ts:320", "lou@example.com", "Lou")
        body = questions()[0]["body"]
        assert body == "lou@example.com\n" + rights, body
        s.cmd("set", "people.level", "box")  # (for the next person)
        rows = qooers(s)
        line = rows[f"rights-{who['id']}"]
        assert line["value"] == rights and line["visible"], line
        assert line["y"] + line["height"] <= rows[f"in-{who['id']}"]["y"]
        s.cmd("sheet", 1, "close")
        assert signed("ts:320", "lou@new.example", "Lou")["login"] == "lou@new.example"
        assert len(questions()) == 1 and "lou@new.example" in questions()[0]["body"], questions()
        assert s.cmd("person", who["id"], "forget")["ok"] and not questions()
    # Among the qooers: the one who wants to come in, and what is done with others.
    kim = signed("ts:9", "kim@example.com", "Kim")
    assert qooers(s)[f"person-{kim['id']}"]["value"] == "kim@example.com"
    click_row(s, f"out-{kim['id']}")
    assert person_of(kim["id"])["entry"] == "out" and not questions()
    assert signed("ts:9", "kim@example.com", "Kim")["entry"] == "out" and not questions()  # (and is not asked about)
    qooers(s)
    assert "not let in" in sheet_row(s, f"person-{kim['id']}")["value"]
    # Shown out: their screen goes with it, and they are no admin any more.
    s.cmd("person", alex["id"], "admin", "on")
    s.cmd("sheet", 1, "person", alex["id"])
    assert sheet_row(s, "end")["label"] == "Show out"
    click_row(s, "end")
    who = person_of(alex["id"])
    assert (who["entry"], who["admin"], who["audience"]) == ("out", False, None), who
    assert not screen(alex["id"])["ok"]
    # Whose machine it is, is an admin for good; and so is who is at the main screen, which is
    # theirs. That is so whoever else is one, and whether they are here or not.
    s.cmd("person", alex["id"], "enter", "on")
    s.cmd("person", alex["id"], "admin", "on")
    for who, whats in ((owner["id"], ("enter", "admin")), (person(s, 1), ("admin",))):
        for what in whats:
            no = s.q.cmd("person", who, what, "off")
            assert not no["ok"] and "this machine is theirs" in no["error"], no
        assert (person_of(who)["entry"], person_of(who)["admin"]) == ("in", True), person_of(who)
    assert person_of(owner["id"])["owner"] and not person_of(alex["id"])["owner"]
    assert not s.q.cmd("person", owner["id"], "forget")["ok"]
    s.cmd("sheet", 1, "person", owner["id"])
    rows = [row["id"] for row in sheet(s)["rows"]]
    assert not {"enter", "end", "remove", "admin", "level", "forget", "only"} & set(rows), rows
    s.cmd("key", 1, "Escape")
    # The bar of the main screen says that it is the admin's, and has all qooers behind that.
    s.cmd("click", 1, *panel_item(s, "admin"))
    assert sheet(s)["kind"] == "qooers" and sheet_row(s, f"person-{alex['id']}"), sheet(s)
    s.cmd("key", 1, "Escape")
    # (It becomes somebody else's: then only they are.)
    signed("owner", "ts:9", "kim@example.com", "Kim")
    assert [p["id"] for p in s.cmd("people")["people"] if p["owner"]] == [kim["id"]], s.cmd("people")["people"]
    s.cmd("person", owner["id"], "admin", "off")
    signed("owner", "ts:7", "me@example.com", "Sam")
    assert person_of(owner["id"])["admin"] and not person_of(kim["id"])["owner"]
    # With this, somebody new comes in at once.
    qooers(s, "new")
    assert chosen_of(s, "entry-") == {"ask"}
    click_row(s, "entry-in")
    assert s.cmd("people")["new"] == "in" and signed("ts:10", "jo@example.com", "Jo")["entry"] == "in"
    # What is no login is refused; and an agent has no say in any of it.
    for wrong in ("", "ts:1", "ts|1 a@b c", "ts:1 a|b c", "ts=1 a@b x", "ts:1 a=b x", "x" * 40 + " a@b y",
                  "ts:1 " + "x" * 64 + " y", "ts:1 é@example.com z"):
        assert not s.q.raw("person signed " + wrong)["ok"], wrong
    for wrong in ("x" * 64, "é@example.com"):
        assert "login cannot be used here" in s.q.cmd("person", "signed", "ts:1", wrong, "y")["error"]
    share, agent = lend(s, "windows=all", "claude")
    assert not agent.cmd("person", "signed", "owner", "ts:66", "eve@example.com", "Eve")["ok"]
    assert not agent.cmd("person", kim["id"], "enter", "on")["ok"]
    assert "example.com" not in json.dumps(agent.cmd("people")), "their logins are none of its business"
    s.alive()


def queued_picture(s, reconnect):
    _, port = the_door(s, "--stay", "30")

    line = Browser(port, "screen=own&name=Alex&width=800&height=600")
    line.line.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    viewer = line.viewer()
    screen = lambda: s.cmd("audiences")["audiences"][0]
    audience = screen()["id"]
    app = Told(s, screen()["cursor"])  # Only this page sees the home desktop.
    app.new("film")
    film = next(w for w in s.cmd("audience", audience, "see")["windows"] if w["title"] == "film")
    spot = film["x"] + 40, film["y"] + 40
    blue, green = (0x33, 0x66, 0x99), (0x22, 0xcc, 0x22)
    wait_for(lambda: viewer.frame()[0](*spot) == blue, "the blue film")

    def away():
        viewer.s.send(1, b"away")
        wait_for(lambda: screen()["sleeping"], "the picture to sleep")

    def front(number):
        began = time.monotonic()
        viewer.s.send(1, f"front {number}".encode())
        while (reply := viewer.s.message())[0] == 9:
            viewer.s.send(10, reply[1])
        elapsed = time.monotonic() - began
        assert reply[0] == 1 and json.loads(reply[1]) == {"to": "front", "id": str(number), "ok": True}, reply
        return elapsed, viewer.frame()[0](*spot)

    time.sleep(1.1)  # Let the full-speed second after mapping expire.
    still = []
    if reconnect:
        viewer.close()
        wait_for(lambda: not screen()["watching"] and screen()["sleeping"], "the last viewer to leave")
    else:
        for n in range(3):
            away()
            elapsed, color = front(n)
            assert color == blue, color
            still.append(elapsed)
        away()

    # Start just after a sleeping tick, with three more callbacks needed
    # before the app draws green and stops asking for frames.
    app.do("frames", "film", "336699", 4, "then", "22cc22")
    wait_for(lambda: app.heard("painted"), "a sleeping tick", interval=.01)
    time.sleep(.025)  # The client logs the callback before committing the next frame.
    assert len(app.heard("painted")) == 1, app.heard("painted")
    if reconnect:
        # Just connecting should give the app its turns before the first
        # request on the new Wayland line, even without a front message.
        direct = Wire(screen()["socket"])
        assert len(app.heard("painted")) == 4, app.heard("painted")
        assert shot_image(s.cmd("shot", "audience", audience)).getpixel(spot) == green
        direct.line.close()
    else:
        elapsed, color = front(3)
        assert color == green, (color, app.heard("painted"))
        assert min(still) < elapsed, (still, elapsed)
        viewer.close()
    assert screen()["id"] == audience and len(app.heard("painted")) == 4
    s.alive()


def test_queued_pictures_at_the_door(s):
    """Give the app its turns before the first picture back. A still window needn't wait for them."""
    queued_picture(s, reconnect=False)


def test_queued_pictures_on_a_new_connection(s):
    """The first picture on a new line also includes the last buffer drawn on waking."""
    queued_picture(s, reconnect=True)
