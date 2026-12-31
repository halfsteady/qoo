#!/usr/bin/env python3
"""Optional integration test with the installed Controlplaine bridge.

Run python3 tests/bridge-calls.py in qoo-dev with build/qoo, the bridge on
PATH, tests/out writable and networking disabled except for loopback.
Only the synthetic grant and call exchange is saved in tests/out.
"""
import base64
import hashlib
import http.server
import io
import json
from pathlib import Path
import queue
import shutil
import socket
import struct
import threading
import unittest

import run
from run import Own, Session, click_row, pick, qooers, sheet, sheet_row, tap, wait_for


class Handler(http.server.BaseHTTPRequestHandler):
    """One installation with a single project and task."""

    def log_message(self, *_):
        pass

    def do_GET(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path = self.path.partition("?")[0]
        if self.server.offline:
            return self.send_error(503)
        if path == "/api/devices/v1/ws":
            return self.websocket()
        if path == "/api/health":
            reply = dict(ok=True, installation_id="cpi_test", installation={"name": "Test"}, owner_features=["qoo_v1"])
        elif path == "/api/projects":
            task = dict(name="main", id="t_1")
            reply = dict(ok=True, projects=[dict(name="demo", slug="demo", id="p_1", tasks=[task])])
        elif path == "/api/devices/v1/enrol":
            device = dict(json.loads(data), id="d_test", device_id="d_test", installation_id="cpi_test",
                          enrolment_generation="test-generation", generation="test-generation")
            reply = dict(device, ok=True, device=device, device_secret="test-only", secret="test-only", token="test-only")
        else:
            return self.send_error(404)
        body = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def websocket(self):
        self.protocol_version = "HTTP/1.1"
        self.send_response(101)
        self.send_header("Connection", "Upgrade")
        self.send_header("Upgrade", "websocket")
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())
        self.end_headers()
        self.close_connection = True
        service = self.server
        service.peer = self
        try:
            # Client frames are masked. A picture can span many frames.
            message = bytearray()
            while header := self.rfile.read(2):
                op, size = header[0] & 15, header[1] & 127
                if size >= 126:
                    size = int.from_bytes(self.rfile.read(2 if size == 126 else 8), "big")
                mask = self.rfile.read(4)
                data = bytes(c ^ mask[i % 4] for i, c in enumerate(self.rfile.read(size)))
                if op == 8:
                    return
                if op == 9:
                    self.write(data, 10)
                elif op in (0, 1):
                    message.extend(data)
                    if header[0] & 128:
                        msg = json.loads(message)
                        message.clear()
                        if msg["type"] == "ping":
                            self.write(json.dumps({**msg, "type": "pong"}).encode())
                        else:
                            service.inbox.put(msg)
        except ConnectionResetError:
            if not service.offline:
                raise
        finally:
            service.inbox.put({"type": "closed"})

    def write(self, data, op=1):
        n = len(data)
        header = bytes([128 + op, n]) if n < 126 else struct.pack("!BBH", 128 + op, 126, n)
        with self.server.writing:
            self.wfile.write(header + data)


class Service(http.server.ThreadingHTTPServer):
    offline = False
    calls = 0

    def __init__(self, trace):
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.inbox = queue.Queue()
        self.writing = threading.Lock()
        self.trace = trace

    def note(self, **event):
        print(json.dumps(event, ensure_ascii=False), file=self.trace, flush=True)

    def send(self, **msg):
        self.note(service=msg)
        self.peer.write(json.dumps(msg).encode())

    def receive(self, kind, timeout=10):
        try:
            msg = self.inbox.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"no {kind} from bridge") from None
        if msg["type"] != "hello":
            self.note(bridge=msg)
        assert msg["type"] == kind, (kind, msg["type"])
        return msg

    def connect(self, access):
        hello = self.receive("hello")
        self.send(type="welcome", protocol=1, features=["qoo_v1"], installation_id="cpi_test",
                  device_id="d_test", enrolment_generation="test-generation",
                  connection_id="test-connection", browser_epoch=hello["browser_epoch"])
        assert self.receive("grant_sync")["grants"] == []
        self.send(type="grant_sync_ack", ok=True, grants=[])
        self.update("active", 1)
        assert self.grant["access"] == access and self.grant["target"] == dict(project_id="p_1", task_id="t_1")

    def update(self, state, revision):
        g = self.receive("grant_put")["grant"]
        assert g["revision"] == revision and g["state"] == state, g
        if revision > 1:
            assert g["grant_id"] == self.grant["grant_id"]
        self.send(type="grant_ack", grant_id=g["grant_id"], revision=revision, ok=True)
        self.grant = g

    def call(self, tool, error=None, **args):
        self.calls += 1
        cid = f"c{self.calls}"
        self.send(type="call", call_id=cid, grant_id=self.grant["grant_id"], grant_revision=self.grant["revision"],
                  deadline_ms=15000 if tool == "screenshot" else 10000, tool=tool, args=args)
        reply = self.receive("result", 17)
        assert reply["call_id"] == cid
        if error:
            assert not reply["ok"] and reply["error"] == error and not reply["dispatched"], str(reply)[:200]
        else:
            assert reply["ok"], str(reply)[:200]
            return reply.get("content")


@unittest.skipUnless(shutil.which("controlplaine-qoo"), "controlplaine-qoo is not installed")
class Calls(unittest.TestCase):
    def setUp(self):
        name = "bridge-" + self._testMethodName[5:]
        Path(run.OUT).mkdir(exist_ok=True)
        trace = open(Path(run.OUT, name + ".jsonl"), "w")
        self.addCleanup(trace.close)
        svc = self.service = Service(trace)
        self.addCleanup(svc.server_close)
        t = threading.Thread(target=svc.serve_forever, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(svc.shutdown)
        env = {"XDG_DATA_DIRS": "SYSTEM", "QOO_HEADLESS_SIZE": "960x640"}
        if "screen" in name or "reconnect" in name:
            env["WLR_HEADLESS_OUTPUTS"] = "2"
        self.s = Session(name, env, settings=f"installs=1\ninstall.1=Lab|{svc.url}||\n")
        self.addCleanup(self.s.q.sock.close)
        self.addCleanup(self.s.q.file.close)
        self.addCleanup(self.s.close)
        self.by = 1

    def lend(self, where, access):
        s, svc = self.s, self.service
        if where == "home":
            alex, sam = Own(s, "Alex", home=True), Own(s, "Sam", home=True)
            s.cmd("person", sam.who, "admin", "on")
            self.by = sam.cursor
            tap(sam, "homes")
            click_row(s, f"home-of-{alex.who}", self.by)
            tap(sam, "homes", 1, "right")
            click_row(s, "share", self.by)
        else:
            qooers(s)
            click_row(s, "lend")
        c = self.by
        self.before = self.present()
        assert sheet_row(s, "install-1", c)["value"] == svc.url
        click_row(s, "lend-1", c)
        wait_for(lambda: any(r["id"] == "task-1" for r in sheet(s, c)["rows"]), "the task")
        click_row(s, "task-1", c)
        if access == "read":
            pick(s, "lend-may", "see", c)
        if where == "screen":
            pick(s, "lend-screen", "HEADLESS-1", c)
        if where == "desktop":
            pick(s, "lend-desktop", sheet_row(s, "lend-desktop", c)["cells"][1]["name"], c)
        wait_for(lambda: sheet_row(s, "lend-go", c)["enabled"], "the terms")
        svc.note(terms=sheet_row(s, "lend-summary", c)["label"])
        click_row(s, "lend-go", c)
        svc.connect(access)
        self.share = next(g for g in s.cmd("shares")["shares"] if g["id"] not in self.before["shares"])
        self.cid = self.share["cursor"]
        assert self.cid not in self.before["cursors"]
        assert self.share["access"] == ("view" if access == "read" else "act")
        assert self.share["screen"] == (None if where == "home" else "HEADLESS-1")
        self.show("active", where, access)
        assert len(self.present()["children"]) == len(self.before["children"]) + 1

    def present(self):
        s = self.s
        pid = s.proc.pid
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        return dict(cursors=sorted(s.cursors()), shares=sorted(g["id"] for g in s.cmd("shares")["shares"]),
                    people=sorted(p["id"] for p in s.cmd("people")["people"]), children=sorted(children))

    def show(self, state, where, access):
        s, c = self.s, self.by
        rows = qooers(s, cursor=c)
        row = rows[f"person-{self.share['person']}"]
        value = row["value"]
        self.service.note(qooers=state, task=row["label"], value=value)
        assert row["label"] == "demo/main" and ("paused" in value) == (state == "paused"), value
        if state != "paused":
            assert ("Look only" in value) == (access == "read"), value
        if where == "desktop":
            assert "kept there" in value, value
        if where == "home":
            assert "Alex’s own desktop" in value, value
        assert self.cid in [i["id"] for i in s.cmd("panel", c)["items"] if i["kind"] == "cursor"]
        s.cmd("sheet", c, "close")

    def press(self, key, label):
        rows = qooers(self.s, self.share["person"], self.by)
        assert rows[key]["label"] == label, rows[key]
        click_row(self.s, key, self.by)

    def check_calls(self, access):
        from PIL import Image
        s, svc = self.s, self.service
        state = json.loads(svc.call("state")[0]["text"])
        text, image = svc.call("screenshot")
        shot = json.loads(text["text"])
        assert state["cursor"]["id"] == shot["cursor"]["id"] == self.cid
        assert state["frame"] != shot["frame"]
        assert state["cursor"]["desktop"] == shot["cursor"]["desktop"] == 1
        assert image["type"] == "image" and image["mimeType"] == "image/png"
        output = self.share["screen"]
        assert (shot["output"] or None) == state["cursor"]["output"] == output
        assert [o["name"] for o in state["outputs"]] == ([output] if output else [])
        with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as png:
            assert png.size == (shot["width"], shot["height"])
            png.verify()
        at = 10 if svc.grant["revision"] == 1 else 20
        move = dict(action="move", frame=shot["frame"], x=at, y=at)

        def xy():
            cursor = s.cursors()[self.cid]
            return cursor["x"], cursor["y"]

        before = xy()
        if access == "act":
            svc.call("act", **move)
            assert xy() == (at, at) and xy() != before, xy()
            svc.call("act", error="stale_ref", **move)
            # Taking another look replaces the previous frame even without an action.
            old = json.loads(svc.call("state")[0]["text"])["frame"]
            svc.call("state")
            svc.call("act", error="stale_ref", **dict(move, frame=old))
        else:
            svc.call("act", error="denied", **move)
            assert xy() == before

    def finish(self, lost=False):
        svc, s = self.service, self.s
        if lost:
            svc.offline = True
            svc.peer.connection.shutdown(socket.SHUT_RDWR)
        else:
            self.press("door", "End the loan")
            assert svc.receive("grant_end")["grant_id"] == svc.grant["grant_id"]
        svc.receive("closed")
        wait_for(lambda: self.present() == self.before, "the cursor, person, share and bridge to go")
        rows = qooers(s, cursor=self.by)
        assert not any(k.startswith(("loan-", "drop-")) or r["label"] == "demo/main" for k, r in rows.items())
        assert not s.notifications()
        svc.note(qooers="gone", remaining=self.present())

    def exercise(self, where, access):
        svc = self.service
        self.lend(where, access)
        self.check_calls(access)
        self.press("pause", "Pause")
        svc.update("paused", 2)
        self.show("paused", where, access)
        svc.call("state", error="denied")
        svc.call("screenshot", error="denied")
        self.press("pause", "Go on")
        svc.update("active", 3)
        self.show("resumed", where, access)
        self.check_calls(access)
        self.finish()

    def test_screen_act(self):
        self.exercise("screen", "act")

    def test_screen_read(self):
        self.exercise("screen", "read")

    def test_desktop_act(self):
        self.exercise("desktop", "act")

    def test_desktop_read(self):
        self.exercise("desktop", "read")

    def test_home_act(self):
        self.exercise("home", "act")

    def test_home_read(self):
        self.exercise("home", "read")

    def test_reconnect(self):
        self.lend("screen", "act")
        self.check_calls("act")
        old = self.service.grant["grant_id"]
        self.finish(lost=True)
        self.service.offline = False
        self.lend("screen", "act")
        assert self.service.grant["grant_id"] != old
        self.check_calls("act")
        self.finish()


if __name__ == "__main__":
    unittest.main()
