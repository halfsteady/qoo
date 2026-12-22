"""The smallest H.264 encoder that a real decoder accepts.

Every picture is a key frame of raw ("I_PCM") blocks: big, but exact, so a
test can say which colour a pixel has to be. No dependency but Pillow.
"""
from PIL import Image


class _Bits:
    def __init__(self):
        self.value, self.count = 0, 0

    def u(self, bits, value):
        self.value, self.count = self.value << bits | value, self.count + bits

    def ue(self, value):
        self.u(2 * (value + 1).bit_length() - 1, value + 1)

    def align(self):
        self.u(-self.count % 8, 0)

    def end(self):
        self.u(1, 1)
        self.align()

    def bytes(self):
        return self.value.to_bytes(self.count // 8, "big")


def _nal(kind, payload):
    """One unit, with the escapes that keep start codes out of it."""
    out, zeros = bytearray(), 0
    for b in payload:
        if zeros >= 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return b"\0\0\0\1" + bytes([kind]) + bytes(out)


def headers(width, height):
    """What a decoder has to know before the first picture."""
    mbw, mbh = (width + 15) // 16, (height + 15) // 16
    s = _Bits()
    s.u(8, 66), s.u(8, 0xC0), s.u(8, 51)  # constrained baseline, level 5.1
    s.ue(0), s.ue(0), s.ue(2), s.ue(0), s.u(1, 0)
    s.ue(mbw - 1), s.ue(mbh - 1), s.u(1, 1), s.u(1, 1)
    right, bottom = (mbw * 16 - width) // 2, (mbh * 16 - height) // 2
    s.u(1, 1), s.ue(0), s.ue(right), s.ue(0), s.ue(bottom)
    s.u(1, 1)  # colours: BT.709, video range
    s.u(1, 0), s.u(1, 0), s.u(1, 1), s.u(3, 5), s.u(1, 0), s.u(1, 1)
    s.u(8, 1), s.u(8, 1), s.u(8, 1)
    s.u(1, 0), s.u(1, 0), s.u(1, 0), s.u(1, 0), s.u(1, 0), s.u(1, 0)
    s.end()
    p = _Bits()
    p.ue(0), p.ue(0), p.u(1, 0), p.u(1, 0), p.ue(0), p.ue(0), p.ue(0)
    p.u(1, 0), p.u(2, 0), p.ue(0), p.ue(0), p.ue(0), p.u(1, 1), p.u(1, 0), p.u(1, 0)
    p.end()
    return _nal(0x67, s.bytes()) + _nal(0x68, p.bytes())


# BT.709, video range, as Pillow matrices from RGB.
_Y = (0.1826, 0.6142, 0.0620, 16)
_U = (-0.1006, -0.3386, 0.4392, 128)
_V = (0.4392, -0.3989, -0.0403, 128)


def picture(image, number=0):
    """One whole RGB picture (even width and height), as Annex B."""
    width, height = image.size
    mbw, mbh = (width + 15) // 16, (height + 15) // 16
    if (width, height) != (mbw * 16, mbh * 16):
        padded = Image.new("RGB", (mbw * 16, mbh * 16))
        padded.paste(image, (0, 0))
        image = padded
    half = image.reduce(2)
    y = image.convert("L", _Y).tobytes()
    u, v = half.convert("L", _U).tobytes(), half.convert("L", _V).tobytes()

    s = _Bits()
    s.ue(0), s.ue(7), s.ue(0), s.u(4, 0), s.ue(number & 1), s.u(1, 0), s.u(1, 0)
    s.ue(0), s.ue(1)  # quality offset 0, no smoothing between blocks
    s.ue(25), s.align()
    # (No sample is below 16, so nothing in here needs an escape.)
    out = [b"\0\0\0\1\x65", s.bytes()]
    yw, cw = mbw * 16, mbw * 8
    first = True
    for my in range(mbh):
        for mx in range(mbw):
            if not first:
                out.append(b"\x0d\0")
            first = False
            at = my * 16 * yw + mx * 16
            out.extend(y[at + r * yw:at + r * yw + 16] for r in range(16))
            at = my * 8 * cw + mx * 8
            out.extend(u[at + r * cw:at + r * cw + 8] for r in range(8))
            out.extend(v[at + r * cw:at + r * cw + 8] for r in range(8))
    out.append(b"\x80")
    return headers(width, height) + b"".join(out)
