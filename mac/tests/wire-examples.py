#!/usr/bin/env python3
"""Writes wire.txt: an example of every message, for both sides to test with.

Each line is: who sends it, its name, the whole message in hex, and what it
says. "bad" lines have to be refused by whoever would receive them. This is
written from ../README.md and shares no code with either side.
"""
import os
import struct
import sys

MAGIC = 0x514d4143
lines = []


def message(kind, id, body=b"", flags=0, size=None):
    return struct.pack("!IHHI", len(body) if size is None else size, kind, flags, id) + body


def s(text):
    data = text.encode() if isinstance(text, str) else text
    return struct.pack("!H", len(data)) + data


def fields(**about):
    """The body, and the same in words. Each value is (format, value)."""
    body, words = b"", []
    for name, (form, value) in about.items():
        body += s(value) if form == "str" else \
            value if form == "bytes" else struct.pack("!" + form, value)
        shown = value.hex() if form == "bytes" else f'"{value}"' if form == "str" else \
            f"{value:g}" if form == "f" else str(value)
        words.append(f"{name}={shown}")
    return body, " ".join(words)


def good(side, name, kind, id, /, **about):
    body, words = fields(**about)
    lines.append(f"{side} {name} {message(kind, id, body).hex()} id={id} {words}".rstrip())


def bad(side, name, data):
    lines.append(f"bad-{side} {name} {data.hex()}")


def window(**change):
    about = dict(app=("I", 1), instance=("I", 7), geometry=("I", 3), parent=("I", 0),
                 role=("B", 0), can=("B", 7), x=("f", 0), y=("f", 0), width=("f", 500.5),
                 height=("f", 320), least_width=("f", 200), least_height=("f", 100),
                 most_width=("f", 0), most_height=("f", 0), corner=("f", 10),
                 title=("str", "Größe – 1"))
    about.update(change)
    return about


def picture(**change):
    about = dict(number=("I", 2), geometry=("I", 3), serial=("I", 1), codec=("B", 1), key=("B", 1),
                 width=("H", 1000), height=("H", 640), points_width=("f", 500), points_height=("f", 320),
                 captured=("Q", 1234567890123), data=("bytes", b"\0\0\0\1\x65\x88"))
    about.update(change)
    return about


hello = dict(magic=("I", MAGIC), major=("H", 1), minor=("H", 0), program=("str", "example 1.0"))
who = dict(cursor=("I", 2), who=("B", 1))
place = dict(x=("f", 12.5), y=("f", 40), geometry=("I", 3), held=("B", 8))

good("host", "hello", 0x001, 0, **hello)
good("host", "hello", 0x001, 0, **hello, features=("I", 1))
good("host", "hello", 0x001, 0, **hello, features=("I", 1), more=("bytes", b"\1\2"))
good("host", "bye", 0x002, 0, reason=("B", 1), text=("str", "too old"))
good("host", "status", 0x003, 0, capture=("B", 1), input=("B", 0), session=("B", 1), front=("B", 1))
good("host", "app", 0x010, 1, bundle=("str", "com.example.Notes"), name=("str", "Notes"), running=("B", 1))
good("host", "app-icon", 0x011, 1, data=("bytes", b"\x89PNG"))
good("host", "app-gone", 0x012, 2)
good("host", "window", 0x020, 11, **window())
good("host", "window", 0x020, 12, **window(parent=("I", 11), role=("B", 2), can=("B", 0), x=("f", 250),
                                          y=("f", -20.25), corner=("f", 160), title=("str", "")))
good("host", "window-gone", 0x021, 11)
good("host", "picture", 0x022, 11, **picture())
good("host", "ask", 0x023, 11, what=("B", 1), sequence=("I", 41))
good("host", "pointer", 0x024, 7, shape=("B", 9))
good("host", "pointer", 0x024, 7, shape=("B", 255), width=("H", 2), height=("H", 1), hot_x=("H", 1),
     hot_y=("H", 0), scale=("f", 2), rgba=("bytes", bytes(range(1, 9))))
good("host", "notice", 0x025, 11, what=("B", 1), text=("str", "A dialog is open on the Mac"))
good("host", "result", 0x026, 11, sequence=("I", 41), result=("B", 2))
good("host", "result", 0x026, 11, sequence=("I", 41), result=("B", 2), more=("bytes", b"\1\2"))
good("host", "pong", 0x050, 0, value=("Q", 2 ** 40 + 5))
good("host", "caret", 0x8020, 11, x=("f", 60.5), y=("f", 40), height=("f", 17), geometry=("I", 3))
good("host", "caret", 0x8020, 11, x=("f", 0), y=("f", 0), height=("f", 0), geometry=("I", 3))

good("host", "handoff-state", 0x8021, 11, state=("B", 0), sequence=("I", 0))
good("host", "handoff-state", 0x8021, 11, state=("B", 1), sequence=("I", 0))
good("host", "handoff-state", 0x8021, 11, state=("B", 2), sequence=("I", 45))
good("host", "handoff-state", 0x8021, 11, state=("B", 3), sequence=("I", 45))
for result in range(5):
    good("host", "result", 0x026, 11, sequence=("I", 45), result=("B", result))
good("host", "match", 0x8022, 0, generation=("I", 1), show=("B", 1), digits=("bytes", b"004217"))
good("host", "match", 0x8022, 0, generation=("I", 1), show=("B", 0))

good("host", "unknown-optional", 0x80ff, 11, more=("bytes", b"\1\2"))

good("viewer", "hello", 0x101, 0, **hello, width=("f", 1600), height=("f", 900), scale=("f", 2),
     codecs=("B", 1), codec=("B", 1))
good("viewer", "hello", 0x101, 0, **hello, width=("f", 0), height=("f", 0), scale=("f", 1),
     codecs=("B", 1), codec=("B", 1))
good("viewer", "hello", 0x101, 0, **hello, width=("f", 0), height=("f", 0), scale=("f", 2),
     codecs=("B", 1), codec=("B", 1), features=("I", 1))
good("viewer", "bye", 0x102, 0, reason=("B", 0), text=("str", ""))
good("viewer", "show", 0x110, 0, on=("B", 1))
good("viewer", "open", 0x111, 1)
good("viewer", "icon", 0x112, 1)
good("viewer", "size", 0x120, 11, serial=("I", 1), width=("f", 794), height=("f", 834), scale=("f", 1.5))
good("viewer", "close", 0x121, 11)
good("viewer", "shown", 0x122, 11, number=("I", 2), usec=("I", 3900))
good("viewer", "dismiss", 0x123, 12)
good("viewer", "redraw", 0x124, 11)
good("viewer", "live", 0x125, 11, on=("B", 0))
good("viewer", "focus", 0x130, 11, **who, on=("B", 1))
good("viewer", "motion", 0x131, 11, **who, **place)
good("viewer", "button", 0x132, 11, **who, sequence=("I", 41), **place, button=("B", 0), down=("B", 1))
good("viewer", "scroll", 0x133, 11, **who, sequence=("I", 42), **place, dx=("f", 0), dy=("f", -7.5),
     finger=("B", 1), end=("B", 0))
good("viewer", "key", 0x134, 11, **who, sequence=("I", 43), key=("H", 0x08), letter=("I", ord("c")),
     down=("B", 1), repeat=("B", 0), held=("B", 8), text=("str", ""))
good("viewer", "key", 0x134, 11, **who, sequence=("I", 44), key=("H", 0xffff), letter=("I", 0xe9),
     down=("B", 1), repeat=("B", 1), held=("B", 0), text=("str", "é"))
good("viewer", "leave", 0x135, 11, **who)
good("viewer", "place", 0x8126, 11, revision=("I", 6), valid=("B", 1), output=("I", 1), geometry=("I", 3),
     x=("f", 430), y=("f", 210), w=("f", 500), h=("f", 320), output_w=("f", 1512), output_h=("f", 945),
     output_scale=("f", 2))
good("viewer", "place", 0x8126, 11, revision=("I", 7), valid=("B", 0))
good("viewer", "handoff", 0x8136, 11, **who, sequence=("I", 45), revision=("I", 6), geometry=("I", 3),
     number=("I", 2), x=("f", 250), y=("f", 11))
good("viewer", "handoff", 0x8136, 11, **who, sequence=("I", 46), revision=("I", 6), geometry=("I", 3),
     number=("I", 2), x=("f", 250.5), y=("f", 11.5))
good("viewer", "ping", 0x150, 0, value=("Q", 2 ** 40 + 5))

w = lambda **c: message(0x20, 11, fields(**window(**c))[0])
p = lambda **c: message(0x22, 11, fields(**picture(**c))[0])
nan, inf = float("nan"), float("inf")
bad("host", "body-too-large", message(0x20, 11, size=(1 << 20) + 1))
bad("host", "unknown-kind", message(0x77, 1))
bad("host", "hello-magic", message(0x01, 0, fields(**{**hello, "magic": ("I", 7)})[0]))
bad("host", "status-input", message(0x03, 0, bytes([1, 3, 0, 0])))
bad("host", "status-session", message(0x03, 0, bytes([1, 1, 3, 0])))
bad("host", "window-id-0", message(0x20, 0, fields(**window())[0]))
bad("host", "window-short", message(0x20, 11, fields(**window())[0][:-1]))
bad("host", "window-instance-0", w(instance=("I", 0)))
bad("host", "window-geometry-0", w(geometry=("I", 0)))
bad("host", "window-own-parent", w(parent=("I", 11)))
bad("host", "window-role", w(role=("B", 6)))
bad("host", "window-width-0", w(width=("f", 0)))
bad("host", "window-width-negative", w(width=("f", -5)))
bad("host", "window-width-nan", w(width=("f", nan)))
bad("host", "window-x-infinite", w(x=("f", inf)))
bad("host", "window-corner-too-round", w(corner=("f", 161)))
bad("host", "window-title-lies", message(0x20, 11, fields(**window())[0][:-13] + b"\x40\0abc"))
bad("host", "picture-number-0", p(number=("I", 0)))
bad("host", "picture-geometry-0", p(geometry=("I", 0)))
bad("host", "picture-no-pixels", p(width=("H", 0)))
bad("host", "picture-too-wide", p(width=("H", 16386)))
bad("host", "picture-too-many-pixels", p(width=("H", 8000), height=("H", 8000)))
bad("host", "picture-no-data", p(data=("bytes", b"")))
bad("host", "caret-short", message(0x8020, 11, struct.pack("!fff", 60, 40, 17)))
bad("host", "caret-height-nan", message(0x8020, 11, struct.pack("!fffI", 60, 40, nan, 3)))
bad("host", "caret-height-negative", message(0x8020, 11, struct.pack("!fffI", 60, 40, -17, 3)))
bad("host", "hello-features-short", message(0x01, 0, fields(**hello)[0] + bytes(3)))
bad("host", "handoff-state-4", message(0x8021, 11, struct.pack("!BI", 4, 0)))
bad("host", "handoff-state-short", message(0x8021, 11, bytes([1, 0, 0])))
bad("host", "handoff-state-id-0", message(0x8021, 0, struct.pack("!BI", 1, 0)))
bad("host", "handoff-state-longer", message(0x8021, 11, struct.pack("!BIB", 1, 0, 0)))
bad("host", "handoff-state-off-longer", message(0x8021, 11, struct.pack("!BIB", 0, 0, 0)))
bad("host", "match-generation-0", message(0x8022, 0, struct.pack("!IB", 0, 1) + b"004217"))
bad("host", "match-show-2", message(0x8022, 0, struct.pack("!IB", 1, 2) + b"004217"))
bad("host", "match-five-digits", message(0x8022, 0, struct.pack("!IB", 1, 1) + b"00421"))
bad("host", "match-letter", message(0x8022, 0, struct.pack("!IB", 1, 1) + b"00421a"))
bad("host", "match-window", message(0x8022, 11, struct.pack("!IB", 1, 1) + b"004217"))
bad("host", "match-seven-digits", message(0x8022, 0, struct.pack("!IB", 1, 1) + b"0042170"))
bad("host", "match-ended-by-0", message(0x8022, 0, struct.pack("!IB", 1, 1) + b"004217\0"))
bad("host", "match-clear-longer", message(0x8022, 0, struct.pack("!IBB", 1, 0, 0)))
bad("host", "match-clear-with-digits", message(0x8022, 0, struct.pack("!IB", 1, 0) + b"004217"))
bad("host", "pointer-short", message(0x24, 7, struct.pack("!BHHHHf", 255, 2, 2, 0, 0, 1) + bytes(15)))
bad("host", "pointer-hot-outside", message(0x24, 7, struct.pack("!BHHHHf", 255, 2, 1, 2, 0, 1) + bytes(8)))

v = lambda kind, body: message(kind, 11, struct.pack("!IB", 0, 0) + body)
bad("viewer", "body-too-large", message(0x134, 11, size=(1 << 20) + 1))
bad("viewer", "unknown-kind", message(0x177, 1))
bad("viewer", "size-0", message(0x120, 11, struct.pack("!Ifff", 1, 0, 100, 1)))
bad("viewer", "size-nan", message(0x120, 11, struct.pack("!Ifff", 1, nan, 100, 1)))
bad("viewer", "size-scale", message(0x120, 11, struct.pack("!Ifff", 1, 100, 100, 0)))
bad("viewer", "who", message(0x130, 11, struct.pack("!IBB", 0, 3, 1)))
bad("viewer", "motion-nan", v(0x131, struct.pack("!ffIB", nan, 0, 3, 0)))
bad("viewer", "button-which", v(0x132, struct.pack("!IffIBBB", 1, 5, 5, 3, 0, 3, 1)))
bad("viewer", "button-sequence-0", v(0x132, struct.pack("!IffIBBB", 0, 5, 5, 3, 0, 0, 1)))
bad("viewer", "key-short", v(0x134, struct.pack("!IHIBBB", 1, 8, 99, 1, 0, 8)))
bad("viewer", "key-text-not-utf8", v(0x134, struct.pack("!IHIBBB", 1, 0xffff, 0, 1, 0, 0) + s(b"\xff")))
bad("viewer", "key-text-with-command", v(0x134, struct.pack("!IHIBBB", 1, 8, 99, 1, 0, 8) + s("c")))

where = (1, 3, 430, 210, 500, 320, 1512, 945, 2)
bad("viewer", "place-short", message(0x8126, 11, struct.pack("!IBII6f", 6, 1, *where[:-1])))
bad("viewer", "place-valid-2", message(0x8126, 11, struct.pack("!IBII7f", 6, 2, *where)))
bad("viewer", "place-output-0", message(0x8126, 11, struct.pack("!IBII7f", 6, 1, 0, *where[1:])))
bad("viewer", "place-nan", message(0x8126, 11, struct.pack("!IBII7f", 6, 1, 1, 3, nan, *where[3:])))
bad("viewer", "place-outside", message(0x8126, 11, struct.pack("!IBII7f", 6, 1, 1, 3, 1400, *where[3:])))
bad("viewer", "place-longer", message(0x8126, 11, struct.pack("!IBII7fB", 6, 1, *where, 0)))
bad("viewer", "place-withdrawn-longer", message(0x8126, 11, struct.pack("!IBB", 7, 0, 0)))
bad("viewer", "place-withdrawn-with-a-place", message(0x8126, 11, struct.pack("!IBII7f", 7, 0, *where)))
bad("viewer", "place-revision-0", message(0x8126, 11, struct.pack("!IBII7f", 0, 1, *where)))
bad("viewer", "place-id-0", message(0x8126, 0, struct.pack("!IBII7f", 6, 1, *where)))
asks = lambda *v: message(0x8136, 11, struct.pack("!IBIIIIff", *v))
bad("viewer", "handoff-short", message(0x8136, 11, struct.pack("!IBIIII", 2, 1, 45, 6, 3, 2)))
bad("viewer", "handoff-cursor-0", asks(0, 1, 45, 6, 3, 2, 250, 11))
bad("viewer", "handoff-who-2", asks(2, 2, 45, 6, 3, 2, 250, 11))
bad("viewer", "handoff-sequence-0", asks(2, 1, 0, 6, 3, 2, 250, 11))
bad("viewer", "handoff-picture-0", asks(2, 1, 45, 6, 3, 0, 250, 11))
bad("viewer", "handoff-revision-0", asks(2, 1, 45, 0, 3, 2, 250, 11))
bad("viewer", "handoff-geometry-0", asks(2, 1, 45, 6, 0, 2, 250, 11))
bad("viewer", "handoff-nan", asks(2, 1, 45, 6, 3, 2, nan, 11))
bad("viewer", "handoff-infinite", asks(2, 1, 45, 6, 3, 2, 250, inf))
bad("viewer", "handoff-outside", asks(2, 1, 45, 6, 3, 2, -1, 11))
bad("viewer", "handoff-longer", message(0x8136, 11, struct.pack("!IBIIIIffB", 2, 1, 45, 6, 3, 2, 250, 11, 0)))
bad("viewer", "handoff-id-0", message(0x8136, 0, struct.pack("!IBIIIIff", 2, 1, 45, 6, 3, 2, 250, 11)))

text = "\n".join(["# Made by wire-examples.py from ../README.md: do not edit.", *lines]) + "\n"
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wire.txt")
if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        with open(path) as f:
            sys.exit(f.read() != text and "wire.txt is not what wire-examples.py makes")
    with open(path, "w") as f:
        f.write(text)
