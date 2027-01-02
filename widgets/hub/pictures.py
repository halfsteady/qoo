"""Pictures that somebody gives to a widget. What is in such a file is looked at by a process of its
own, in its box like any widget (see Check in hub.py), and comes back from there as a small picture
that was drawn there. Here only the few numbers are read that say how large it is."""
import os
import struct

MOST = 24 << 20 # bytes of a file
LARGEST = 8192 # points to a side (what is larger is not drawn: see src/image.c)
ENDS = (".png", ".jpg", ".jpeg", ".webp")
SIZE = 720 # of what is kept
ALL_KINDS = "It takes a PNG, a JPEG or a WebP"


def size(data):
    """(width, height) as it is shown, or None: it is no picture that we know."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind = data[12:16]
            if kind == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            if kind == b"VP8L":
                bits = int.from_bytes(data[21:25], "little")
                return 1 + (bits & 0x3FFF), 1 + (bits >> 14 & 0x3FFF)
            if kind == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
        if data[:2] == b"\xff\xd8":
            at, lies = 2, False
            while data[at] == 0xFF:
                kind, n = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
                if kind == 0xFF:
                    at += 1
                    continue
                if kind == 0xE1 and data[at + 4:at + 10] == b"Exif\0\0":
                    lies = on_its_side(data[at + 10:at + 2 + n])
                if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", data[at + 5:at + 9])
                    return (h, w) if lies else (w, h)
                at += 2 + n
    except (IndexError, struct.error):
        pass
    return None


def on_its_side(exif):
    """Was the telephone held upright that took it? (It is turned where it is drawn: see src/image.c.)"""
    order = "<" if exif[:1] == b"I" else ">"
    at, = struct.unpack(order + "I", exif[4:8])
    for i in range(struct.unpack(order + "H", exif[at:at + 2])[0]):
        tag, _, _, value = struct.unpack(order + "HHIH", exif[at + 2 + 12 * i:at + 12 + 12 * i])
        if tag == 0x112:
            return value in (6, 8)
    return False


def drawn(size, most, cut=None):
    """(a widget that shows it, how large that is in points). `cut`: what it fills, and the rest of it is cut off."""
    k = min(1, most / max(size)) / 2 # (two pixels to a point)
    w, h = cut or (max(24, round(size[0] * k)), max(24, round(size[1] * k)))
    return f"""export const widget = {{ name: "A picture", size: [{w}, {h}], look: "clear" }};
export default () => <Image src="picture:" w={{{w}}} h={{{h}}} fit="{'cover' if cut else 'contain'}" />;
""", (w, h)


def newest(folders, most=24):
    """[(path, when)] of the newest pictures in there, and in the folders in those."""
    found = []
    for top in folders:
        for at, inside, files in os.walk(top):
            inside[:] = [] if at != top else sorted(d for d in inside if d[0] != ".")[:40]
            for name in files[:4000]:
                if name.lower().endswith(ENDS) and name[0] != ".":
                    try:
                        said = os.lstat(os.path.join(at, name))
                    except OSError:
                        continue
                    if 0 < said.st_size <= MOST and said.st_mode & 0o170000 == 0o100000: # (a file, and not the name of one somewhere else)
                        found.append((os.path.join(at, name), said.st_mtime))
    return sorted(found, key=lambda f: -f[1])[:most]
