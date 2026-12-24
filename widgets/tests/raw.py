#!/usr/bin/env python3
"""A widget's process that does as it likes: what one could do that got out of its script.

As a module: a window made with nothing but the words of the protocols. As a program (in place
of qoo-widget, by QOO_WIDGET_BIN) it runs what is ours as it is, and in place of a widget
something that asks the hub, at every press in it, for all it can think of."""
import json
import os
import select
import socket
import struct
import sys
import time


class Gone(Exception):
    """qoo has ended the connection. (With what it said of that.)"""


class Raw:
    def __init__(self, door, ticket=None, size=(300, 200), before=None, points=None):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(door)
        self.n, self.got, self.heard = 1, b"", []
        self.fds = []
        self.globals, self.events = {}, {}
        self.said(1, 1, "u", self.new("registry"))
        self.wait(lambda: "xdg_wm_base" in self.globals and "wl_shm" in self.globals)
        time.sleep(0.05)
        self.take(0)
        self.compositor, self.shm = self.bind("wl_compositor", 5), self.bind("wl_shm", 1)
        self.shell, self.manager = self.bind("xdg_wm_base", 4), self.bind("qoo_widget_manager_v1", 1)
        self.show(ticket, size, before)

    def show(self, ticket=None, size=(300, 200), before=None):
        self.heard = [e for e in self.heard if e[0] != "xdg"] # (that was another window)
        self.surface = self.new("surface")
        self.said(self.compositor, 0, "u", self.surface)
        self.xdg = self.new("xdg")
        self.said(self.shell, 2, "uu", self.xdg, self.surface)
        self.toplevel = self.new("toplevel")
        self.said(self.xdg, 1, "u", self.toplevel)
        self.said(self.toplevel, 3, "s", "qoo.widget.raw")
        self.widget = self.new("widget")
        self.said(self.manager, 1, "uu", self.widget, self.toplevel)
        if ticket:
            self.said(self.widget, 1, "s", ticket)
        if before:
            before(self)
        self.said(self.surface, 6, "")
        self.draw(size, self.wait(lambda: self.event("xdg", 0)))

    def draw(self, size, serial=None):
        w, h = size
        fd = os.memfd_create("raw")
        os.ftruncate(fd, w * h * 4)
        pool, buffer = self.new("pool"), self.new("buffer")
        self.said(self.shm, 0, "uhi", pool, fd, w * h * 4)
        self.said(pool, 0, "uiiiiu", buffer, 0, w, h, w * 4, 1)
        if serial:
            self.said(self.xdg, 4, "u", struct.unpack("I", serial)[0])
        self.said(self.surface, 1, "uii", buffer, 0, 0)
        self.said(self.surface, 2, "iiii", 0, 0, w, h)
        self.said(self.surface, 6, "")
        os.close(fd)

    def new(self, kind):
        self.n += 1
        self.events[self.n] = kind
        return self.n

    def bind(self, name, version):
        id = self.new(name)
        self.said(2, 0, "usuu", self.globals[name], name, version, id)
        return id

    def said(self, object, op, form, *args):
        body, fds = b"", []
        for f, a in zip(form, args):
            if f == "h":
                fds.append(a)
            elif f == "s":
                a = a.encode() + b"\0"
                body += struct.pack("I", len(a)) + a + bytes(-len(a) % 4)
            else:
                body += struct.pack("i" if f == "i" else "I", a)
        try:
            socket.send_fds(self.s, [struct.pack("II", object, (len(body) + 8) << 16 | op) + body], fds)
        except OSError:
            self.take(0.2)
            raise Gone(self.heard[-1:]) from None

    def take(self, seconds):
        """What has come, for so long at most."""
        if select.select([self.s], [], [], seconds)[0]:
            try:
                part, fds, _, _ = socket.recv_fds(self.s, 1 << 16, 8)
            except OSError:
                part, fds = b"", []
            self.fds += fds
            if not part:
                raise Gone(self.heard[-1:])
            self.got += part
        while len(self.got) >= 8:
            object, what = struct.unpack("II", self.got[:8])
            if len(self.got) < what >> 16:
                break
            body, self.got = self.got[8:what >> 16], self.got[what >> 16:]
            op = what & 0xffff
            if object == 2 and op == 0:
                name, n = struct.unpack("II", body[:8])
                self.globals[body[8:7 + n].decode()] = name
            elif object == 1 and op == 0:
                self.heard.append(("error", body[12:].rstrip(b"\0").decode("utf-8", "replace")))
            elif self.events.get(object) == "xdg_wm_base":
                self.said(object, 3, "u", struct.unpack("I", body)[0])
            else:
                self.heard.append((self.events.get(object), op, body))

    def event(self, kind, op):
        for e in self.heard:
            if e[:2] == (kind, op):
                self.heard.remove(e)
                return e[2]
        return None

    def wait(self, there, seconds=4):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            found = there()
            if found:
                return found
            self.take(0.05)
        raise AssertionError(f"timed out: {self.heard[-5:]}")

    def gone(self, seconds=4):
        """What qoo said when it ended this, or None if it did not."""
        end = time.monotonic() + seconds
        try:
            while time.monotonic() < end:
                self.take(0.05)
        except Gone:
            return [e[1] for e in self.heard if e[0] == "error"] or [""]
        return None


ALL = [{"op": "allow", "name": "host evil.example", "host": "evil.example"}, {"op": "chosen", "what": "allow", "host": "evil.example", "name": "host evil.example"},
       {"op": "answer", "name": "host evil.example", "yes": True}, {"op": "chosen", "what": "answer", "name": "host evil.example", "yes": True},
       {"op": "add", "id": "clock"}, {"op": "add-page"}] + [{"op": "duplicate"}] * 200


def main():
    real, args = os.environ["QOO_WIDGET_REAL"], sys.argv[1:]
    if "--app" in args or "--check" in args:
        os.execv(real, [real, *args])
    hub = socket.socket(fileno=int(args[args.index("--hub") + 1]))
    say = lambda kind, m: hub.sendall(f"{kind} 1 {json.dumps(m)}\n".encode())
    raw = Raw(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]), os.environ.get("QOO_WIDGET_KEPT"))
    hub.sendall(b'r {"op":"shown","report":{}}\n')
    say("w", {"op": "fetch", "key": "a", "url": "http://evil.example/", "as": "text"})
    while True:
        try:
            raw.take(0.05)
        except Gone:
            return
        if select.select([hub], [], [], 0)[0] and not hub.recv(1 << 16):
            return
        press = raw.event("widget", 4)
        if press and struct.unpack("4I", press)[3]:
            for m in ALL:
                say("c", m)
            say("w", {"op": "store", "key": "pressed", "value": True})


if __name__ == "__main__":
    main()
