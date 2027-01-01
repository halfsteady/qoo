#!/usr/bin/env python3
"""Prepare About by section so opening it only lays out the part in view."""
import json
from pathlib import Path
import sys

source, target = sys.argv[1:]
sections = []
earlier = None
for line in Path(source).read_text(encoding="utf-8").splitlines():
    line = line.replace("*", "").replace("`", "").rstrip()
    if line.startswith("##"):
        if line.startswith("## ") and sections and earlier is None:
            earlier = len(sections)
        title = line.lstrip("# ")
        rows = []
        part = 0
        sections.append((title, part, rows))
    elif line and sections:
        if line.startswith("- "):
            line = "•  " + line[2:]
        elif line.startswith("  - "):
            line = "    ◦  " + line[4:]
        # Each entry is a paragraph. The sheet wraps it to the actual screen.
        if len(rows) >= 20:
            rows = []
            part += 1
            sections.append((title, part, rows))
        rows.append(line)


def quoted(text):
    return json.dumps(text, ensure_ascii=False)


out = ["static const struct { const char *title; int part; const char *const *rows; } news[] = {"]
for title, part, rows in sections:
    out.append("\t{%s, %d, (const char *const []){" % (quoted(title), part))
    out.extend("\t\t" + quoted(row) + "," for row in rows)
    out.append("\t\tNULL}},")
out.append("};")
out.append(f"enum {{ NEWS_CURRENT = {earlier or len(sections)}, NEWS_TOTAL = {len(sections)} }};")
Path(target).write_text("\n".join(out) + "\n", encoding="utf-8")
