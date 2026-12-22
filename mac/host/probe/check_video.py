"""Check synthetic Mac pictures with an independent H.264 decoder."""

import base64
import json
import subprocess
import sys


def run(tool, data, *args):
    return subprocess.run(
        [tool, "-v", "error", "-f", "h264", "-i", "pipe:0", *args],
        input=data, check=True, stdout=subprocess.PIPE,
    ).stdout


def main():
    units = []
    for line in sys.stdin:
        name, w, h, key, text = line.split()
        units.append((name, int(w), int(h), int(key), base64.b64decode(text, validate=True)))
    if [unit[0] for unit in units] != ["first", "delta", "redraw", "resize"]:
        raise ValueError("expected first, delta, redraw and resize")

    video = b"".join(unit[4] for unit in units)
    frames = json.loads(run("ffprobe", video, "-show_frames", "-show_entries",
                            "frame=width,height,key_frame,color_space,color_range", "-of", "json"))["frames"]
    if len(frames) != len(units):
        raise ValueError(f"expected four decoded pictures, got {len(frames)}")
    for frame, (name, width, height, key, data) in zip(frames, units):
        if (frame["width"], frame["height"], frame["key_frame"]) != (width, height, key):
            raise ValueError(f"{name} geometry or sync mismatch {frame}")
        if frame.get("color_space") != "bt709" or frame.get("color_range") != "tv":
            raise ValueError(f"{name} color mismatch {frame}")
        if name != "delta" and key != 1:
            raise ValueError(f"{name} must be independently decodable")
        # Start a fresh decoder for every recovery point. Only the delta
        # receives its preceding reference picture.
        stream = data if key else units[0][4] + data
        pixels = run("ffmpeg", stream, "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1")
        if len(pixels) != width * height * (1 if key else 2):
            raise ValueError(f"{name} missing decoded picture")
        row = pixels[-width:]
        x = 64 if name in ("delta", "redraw") else 32
        if row[x + 16] < 200 or max(row[x - 8], row[x + 40]) > 50:
            raise ValueError(f"{name} wrong bar position")
        print(f"PASS {name} {width}x{height} key={key} BT.709 video range")


if __name__ == "__main__":
    main()
