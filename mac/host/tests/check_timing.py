"""Deterministic resize timing checks without a desktop or a clock."""
import struct

from check_live import PictureTiming


def window(geometry, width):
    return struct.pack(">IIIIBBffff16xfH", 1, 1, geometry, 0, 0, 0, 0, 0, width, 480, 12, 0)


t = PictureTiming()
t.window(window(1, 640), 0)
t.picture(1, 1)
t.window(window(1, 640), 2)  # Title update
t.picture(1, 12)
assert t.corner == 12 and t.longest == 11 and t.changes == 0 and t.resize_gap is None

t.window(window(2, 641), 14)  # Same even pixel width, different point size
t.picture(1, 15)             # Old picture in flight
t.window(window(3, 642), 16)
t.window(window(4, 643), 17)
t.picture(4, 20)
assert t.longest == 11 and t.resize_gap == 5 and t.longest_wait == 6
assert t.changes == 3 and t.matches == 1 and t.pending is None

t.window(window(5, 644), 21)
t.picture(5, 22)
t.picture(5, 23)
t.window(window(6, 645), 24)
assert t.pending == 24 and t.changes == 5 and t.matches == 2 and t.longest_wait == 6
print("PASS static, repeated, same-pixel and unanswered resize timing")
