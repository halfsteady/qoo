"""Exercise the view-only host over pipes. No window server or network."""

import json
import struct
import subprocess


def packet(kind, target=0, body=b""):
    return struct.pack(">IHHI", len(body), kind, 0, target) + body


def session(request):
    stream = subprocess.run(
        ["build/qoo-probe", "fixture-stdio"], input=request, stdout=subprocess.PIPE,
        check=True, timeout=15,
    ).stdout
    messages = []
    while stream:
        size, kind, flags, target = struct.unpack_from(">IHHI", stream)
        if flags or len(stream) < 12 + size:
            raise ValueError("bad frame in fixture stream")
        messages.append((kind, target, stream[12:12 + size]))
        stream = stream[12 + size:]
    if not messages or messages[0][0] != 1 or messages[0][2][:6] != b"QMAC\x00\x01":
        raise ValueError("missing host HELLO")
    return messages[1:]


def main():
    hello = packet(0x101, body=struct.pack(">4sHHHfffBB", b"QMAC", 1, 0, 0, 0, 0, 1, 1, 1))
    ping = packet(0x150, body=b"01234567")
    show = packet(0x110, body=b"\x01")
    redraw = packet(0x124, 1)
    live = packet(0x125, 1, b"\x01")
    hidden = packet(0x125, 1, b"\x00")
    late = packet(0x122, 1, struct.pack(">II", 2, 17))
    key = packet(0x134, 1, struct.pack(">IBIHI3BH", 0, 0, 12, 8, 99, 1, 0, 8, 0))
    close = packet(0x121, 1)
    request = hello + show + redraw + late + hidden + redraw + ping + live + key + close + ping
    messages = session(request)
    expected = [3, 0x10, 0x20, 0x22, 0x22, 0x22, 0x50, 0x22, 0x26, 0x21, 0x50]
    if [kind for kind, _, _ in messages] != expected:
        raise ValueError("unexpected response sequence")
    pictures = []
    advertised = []
    for kind, target, body in messages:
        if kind == 0x22:
            number, geometry, serial, codec, sync, w, h, pw, ph, _ = struct.unpack_from(">IIIBBHHffQ", body)
            if (target, number, geometry, serial, codec, w, h, pw, ph) != (
                    1, len(pictures) + 1, 1, 0, 1, 320, 192, 320, 192):
                raise ValueError("bad picture metadata")
            if (number != 2 and not sync) or not body[34:].startswith(b"\x00\x00\x00\x01"):
                raise ValueError("bad access unit")
            pictures.append(body[34:])
            advertised.append((w, h, int(bool(sync))))
        if kind == 0x50 and body != b"01234567":
            raise ValueError("PONG mismatch")
        if kind == 0x26 and body != struct.pack(">IB", 12, 3):
            raise ValueError("expected unsupported input")
    video = b"".join(pictures)
    report = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "h264", "-show_entries",
         "frame=width,height,key_frame", "-of", "json", "pipe:0"],
        input=video, stdout=subprocess.PIPE, check=True, timeout=10,
    ).stdout
    decoded = [(f["width"], f["height"], f["key_frame"]) for f in json.loads(report)["frames"]]
    if decoded != advertised:
        raise ValueError(f"PICTURE headers {advertised} disagree with decoded frames {decoded}")
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "h264", "-i", "pipe:0", "-f", "rawvideo",
         "-pix_fmt", "gray", "pipe:1"], input=video,
        stdout=subprocess.PIPE, check=True, timeout=10,
    ).stdout
    if len(pixels) != 4 * 320 * 192:
        raise ValueError("decoder did not return four frames")
    print("PASS QMAC stdio, four decoded pictures, REDRAW, late SHOWN, LIVE, PING and view-only input")

    for bad, reason in [(ping, 2), (hello.replace(b"QMAC", b"FAIL"), 2),
                        (hello.replace(b"QMAC\x00\x01", b"QMAC\x00\x02"), 1),
                        (hello + packet(0x125, 1), 2), (hello + packet(0x7fff), 2),
                        (hello + packet(0x120, 1, struct.pack(">Ifff", 1, 1, 1, 0)), 2)]:
        reply = session(bad + ping)
        if reply[-1][0] != 2 or reply[-1][2][0] != reason or any(k == 0x50 for k, _, _ in reply):
            raise ValueError("expected terminal BYE")
    print("PASS protocol errors terminate with the expected BYE reason")


if __name__ == "__main__":
    main()
