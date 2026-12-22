"""Independently decode the BGRA test window after H.264 compression."""
import subprocess
import sys

w, h = 604, 506
gray = subprocess.run(["ffmpeg", "-v", "error", "-f", "h264", "-i", "pipe:0",
                       "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"],
                      input=sys.stdin.buffer.read(), stdout=subprocess.PIPE, check=True).stdout
assert len(gray) == w * h
row = gray[55*w:56*w]
assert min(row[40:560:2]) > 190 and max(row[41:560:2]) < 65
assert min(gray[120*w-2:120*w]) > 190 and gray[120*w-3] < 65
assert min(gray[-2*w+100], gray[-w+100]) > 190 and gray[-3*w+100] < 65
print("PASS 603×505 one-pixel lines and duplicate right and bottom edges in 604×506 H.264")
