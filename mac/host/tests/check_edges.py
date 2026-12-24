"""Independently decode odd edges and sRGB patches as the viewer does."""
import base64
import json
import subprocess
import sys


def decode(data, width, height):
    common = ["-v", "error", "-f", "h264", "-i", "pipe:0"]
    meta = subprocess.run(["ffprobe", *common, "-show_entries",
                           "frame=width,height,key_frame,color_space,color_range,color_primaries,color_transfer", "-of", "json"],
                          input=data, stdout=subprocess.PIPE, check=True)
    frame, = json.loads(meta.stdout)["frames"]
    assert (frame["width"], frame["height"], frame["key_frame"]) == (width, height, 1)
    assert (frame["color_space"], frame["color_range"]) == ("bt709", "tv"), frame
    assert (frame["color_primaries"], frame["color_transfer"]) == ("bt709", "iec61966-2-1"), frame
    pixels = subprocess.run(["ffmpeg", *common, "-vf", "scale=in_color_matrix=bt709:in_range=tv",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                            input=data, stdout=subprocess.PIPE, check=True).stdout
    assert len(pixels) == 3 * width * height
    return pixels


def edges(rgb, w):
    gray = rgb[::3]
    assert gray[0] < 50 and gray[10*w+10] > 190
    row = gray[55*w:56*w]
    assert min(row[40:560:2]) > 190 and max(row[41:560:2]) < 65
    assert min(gray[120*w-2:120*w]) > 190 and gray[120*w-3] < 65
    assert min(gray[-2*w+100], gray[-w+100]) > 190 and gray[-3*w+100] < 65
    print("PASS 603×505 one-pixel lines and duplicate right and bottom edges in 604×506 H.264")


def colors(rgb, w, name):
    patches = [(255, 0, 0), (0, 255, 0), (0, 0, 255),
               (255, 255, 0), (198, 134, 102), (128, 128, 128)]
    worst = 0
    for i, expected in enumerate(patches):
        x, y = 64 + (i % 3) * 128, 64 + (i // 3) * 128
        at = 3 * (y * w + x)
        actual = tuple(rgb[at:at+3])
        error = max(abs(a - b) for a, b in zip(actual, expected))
        assert error <= 4, (name, expected, actual)
        worst = max(error, worst)
    print(f"PASS {name} sRGB through video-range BT.709, largest channel error {worst}/255")


lines = sys.stdin.read().splitlines()
assert len(lines) == 4
for line, expected in zip(lines, ["edges", "colors", "padded", "nv12"]):
    name, width, height, key, text = line.split()
    w, h = int(width), int(height)
    assert name == expected and key == "1"
    assert (w, h) == ((604, 506) if name == "edges" else (384, 256))
    rgb = decode(base64.b64decode(text, validate=True), w, h)
    if name == "edges":
        edges(rgb, w)
    else:
        colors(rgb, w, name)
