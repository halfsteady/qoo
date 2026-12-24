"""Supervised local QMAC check. Never write captured data or titles to disk."""

import argparse
import os
import select
import struct
import subprocess
import sys
import time


def send(process, kind, target=0, body=b""):
    process.stdin.write(struct.pack(">IHHI", len(body), kind, 0, target) + body)
    process.stdin.flush()


def messages(process, deadline):
    pending = bytearray()
    parts = {}
    ping = 0
    now = time.monotonic()
    next_ping = last_pong = now
    while now < deadline():
        if now - last_pong >= 8:
            raise RuntimeError("No heartbeat from host")
        if now >= next_ping:
            ping += 1
            send(process, 0x150, body=struct.pack(">Q", ping))
            next_ping = now + 1
        if select.select([process.stdout], [], [], max(0, min(deadline(), next_ping) - now))[0]:
            data = os.read(process.stdout.fileno(), 65536)
            if not data:
                raise RuntimeError("Host ended the session")
            pending.extend(data)
            while len(pending) >= 12:
                size, kind, flags, target = struct.unpack_from(">IHHI", pending)
                if size > 1024 * 1024:
                    raise RuntimeError("Invalid QMAC part")
                if len(pending) < 12 + size:
                    break
                key = kind, target
                body = parts.setdefault(key, bytearray())
                body.extend(pending[12:12 + size])
                del pending[:12 + size]
                if len(body) > 32 * 1024 * 1024:
                    raise RuntimeError("Invalid QMAC message")
                if flags & 1:
                    continue
                del parts[key]
                if kind == 0x50:
                    last_pong = time.monotonic()
                yield kind, target, body
        now = time.monotonic()


def bye_message(body):
    if len(body) < 3:
        raise RuntimeError("Incomplete BYE header")
    code, length = struct.unpack_from(">BH", body)
    if length > len(body) - 3:
        raise RuntimeError("Incomplete BYE text")
    text = body[3:3 + length].decode("utf-8", errors="replace")
    reason = {0: "done", 1: "wrong version", 2: "bad message",
              3: "not allowed", 4: "replaced"}.get(code, "unknown")
    return f"Host BYE {code} ({reason})" + (f" {text!r}" if text else "")


def duration(seconds):
    return "n/a" if seconds is None else f"{seconds * 1000:.0f} ms"


class PictureTiming:
    """Arrival times at the checker. A static window may have long gaps."""

    def __init__(self):
        self.points = self.geometry = self.corner = None
        self.previous = self.longest = self.resize_gap = None
        self.resized = False
        self.pending = self.longest_wait = None
        self.changes = self.matches = 0

    def window(self, body, now):
        if len(body) < 54:
            raise RuntimeError("Incomplete WINDOW")
        self.geometry, width, height, self.corner = struct.unpack_from(">8xI14xff16xf", body)
        if self.points is not None and self.points != (width, height):
            self.changes += 1
            self.resized = True
            if self.pending is None:
                self.pending = now
        self.points = width, height

    def picture(self, geometry, now):
        if self.previous is not None:
            gap = now - self.previous
            self.longest = max(self.longest or 0, gap)
            if self.resized:
                self.resize_gap = max(self.resize_gap or 0, gap)
        self.resized = False
        self.previous = now
        # A picture for the old size can arrive after the resize. Keep
        # waiting through successive changes until a current picture comes.
        if self.pending is not None and geometry == self.geometry:
            self.longest_wait = max(self.longest_wait or 0, now - self.pending)
            self.matches += 1
            self.pending = None

    def report(self, now):
        print(f"Longest picture gap {duration(self.longest)}, "
              f"across a resize {duration(self.resize_gap)}.")
        if self.changes:
            print(f"{self.changes} size changes, {self.matches} answered before the next change. "
                  f"Longest wait from resize to current picture {duration(self.longest_wait)}.")
        if self.pending is not None:
            print(f"Still waiting for a current picture after {duration(now - self.pending)}.")


def check(process, seconds):
    until = time.monotonic() + 120
    hello = struct.pack(">4sHHHfffBB", b"QMAC", 1, 0, 0, 0, 0, 1, 1, 1)
    send(process, 0x101, body=hello)
    send(process, 0x110, body=b"\x01")
    window = started = previous = None
    timing = PictureTiming()
    count = keys = 0
    redraw = recovered = False
    stopping = False
    for kind, target, body in messages(process, lambda: until):
        if kind == 2:
            raise RuntimeError(bye_message(body))
        if stopping:
            continue
        if kind == 3:
            if body[:3] != bytes([1, 2, 0]):
                if body[:3] == bytes([1, 2, 1]):
                    stopping = True
                    until = time.monotonic() + 1
                    continue
                raise RuntimeError("Expected an active view-only session")
        elif kind == 0x20:
            if window is None:
                window = target
                until = time.monotonic() + 10
                print("Window selected. Waiting for a keyframe.", flush=True)
            if target == window:
                timing.window(body, time.monotonic())
        elif kind == 0x21:
            # WINDOW_GONE may be followed by a diagnostic BYE in the same read.
            stopping = True
            until = time.monotonic() + 1
            continue
        elif kind == 0x22:
            if target != window or len(body) <= 34:
                raise RuntimeError("Unexpected picture")
            number, geometry, _, codec, key, w, h, pw, ph, _ = struct.unpack_from(">IIIBBHHffQ", body)
            if codec != 1 or body[34:38] != b"\0\0\0\1":
                raise RuntimeError("Expected Annex B H.264")
            timing.picture(geometry, time.monotonic())
            size = (w, h)
            if size != previous:
                if key != 1:
                    raise RuntimeError("Size change without a keyframe")
                previous = size
                actual = ""
                if timing.geometry == geometry:
                    width, height = timing.points
                    actual = f"window {width:g}×{height:g} pt, corner {timing.corner:g} pt, "
                print(f"Geometry {geometry}, {actual}picture {pw:g}×{ph:g} pt, {w}×{h} pixels", flush=True)
            if started is None:
                started = time.monotonic()
                until = started + seconds
            count += 1
            keys += int(key == 1)
            if redraw and key:
                recovered = True
            send(process, 0x122, target, struct.pack(">II", number, 0))
        if started and not redraw and time.monotonic() - started >= 1:
            send(process, 0x124, window)
            redraw = True
    if stopping:
        raise RuntimeError("Sharing stopped without a BYE")
    timing.report(time.monotonic())
    if not count or not recovered:
        raise RuntimeError("Missing initial picture or keyframe after REDRAW")
    send(process, 0x102, body=b"\0\0\0")
    print(f"PASS {seconds}s, {count} pictures, {keys} keyframes, REDRAW answered. No images saved.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--relay", action="store_true", help="connect to a waiting qoo-mac-share")
    source.add_argument("--synthetic", action="store_true", help="only use the generated bar pattern")
    args = parser.parse_args()
    if args.synthetic:
        command = ["build/qoo-probe", "fixture-stdio"]
    else:
        command = (["build/qoo-mac-host", "--stdio"] if args.relay else
                   ["build/qoo-mac-share", "--local-stdio"])
        print("Choose one disposable window on this Mac. Leave it open for 20 seconds.", flush=True)
    # Keep stderr visible for macOS and host diagnostics. Only stdout is QMAC.
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            check(process, 3 if args.synthetic else 20)
        finally:
            # Drain any last complete picture so the writer can exit.
            try:
                process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as error:
        sys.exit(f"Live check failed — {error}")
