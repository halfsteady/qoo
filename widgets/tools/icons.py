"""Makes one table of all icons: a line for each, its name and what to draw, as one SVG path."""
import glob
import json
import os
import re
import sys
import xml.etree.ElementTree as xml


def number(v):
    return f"{float(v):.4f}".rstrip("0").rstrip(".")


def path_of(shape):
    kind, a = shape.tag.split("}")[-1], shape.attrib
    f = lambda name, other=0: float(a.get(name, other))
    n = number
    if kind == "path":
        return a["d"]
    if kind in ("circle", "ellipse"):
        cx, cy = f("cx"), f("cy")
        rx, ry = (f("r"), f("r")) if kind == "circle" else (f("rx"), f("ry"))
        return (f"M{n(cx - rx)} {n(cy)}A{n(rx)} {n(ry)} 0 1 0 {n(cx + rx)} {n(cy)}"
                f"A{n(rx)} {n(ry)} 0 1 0 {n(cx - rx)} {n(cy)}Z")
    if kind == "line":
        return f"M{n(f('x1'))} {n(f('y1'))}L{n(f('x2'))} {n(f('y2'))}"
    if kind in ("polyline", "polygon"):
        points = re.findall(r"-?[\d.]+", a["points"])
        return "M" + "L".join(f"{x} {y}" for x, y in zip(points[::2], points[1::2])) + \
            ("Z" if kind == "polygon" else "")
    if kind == "rect":
        x, y, w, h = f("x"), f("y"), f("width"), f("height")
        r = min(f("rx", a.get("ry", 0)), w / 2, h / 2)
        if not r:
            return f"M{n(x)} {n(y)}H{n(x + w)}V{n(y + h)}H{n(x)}Z"
        c = f"A{n(r)} {n(r)} 0 0 1 "
        return (f"M{n(x + r)} {n(y)}H{n(x + w - r)}{c}{n(x + w)} {n(y + r)}V{n(y + h - r)}"
                f"{c}{n(x + w - r)} {n(y + h)}H{n(x + r)}{c}{n(x)} {n(y + h - r)}V{n(y + r)}{c}{n(x + r)} {n(y)}Z")
    raise SystemExit(f"what is a {kind}?")


table, also = {}, {}
for file in glob.glob(os.path.join(sys.argv[1], "**", "*.svg"), recursive=True):
    name = os.path.splitext(os.path.basename(file))[0]
    table[name] = "|".join(path_of(shape) for shape in xml.parse(file).getroot())
    if os.path.exists(file[:-4] + ".json"): # (what it was called before)
        with open(file[:-4] + ".json") as f:
            for a in json.load(f).get("aliases", []):
                also[a["name"] if isinstance(a, dict) else a] = name
for name, now in also.items():
    table.setdefault(name, table[now])
with open(sys.argv[2], "w") as out:
    for name in sorted(table):
        assert "\t" not in table[name] and "\n" not in table[name], name
        out.write(f"{name}\t{table[name]}\n")
print(len(table), "icons")
