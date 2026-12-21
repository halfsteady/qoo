#!/usr/bin/env python3
"""Turn a text file into a C string: embed.py NAME INPUT OUTPUT."""
import sys

name, source, target = sys.argv[1:4]
text = open(source, encoding="utf-8").read()
out = [f"static const char {name}[] ="]
for line in text.splitlines():
    escaped = "".join(
        "\\\\" if c == "\\" else '\\"' if c == '"' else c for c in line)
    out.append(f'\t"{escaped}\\n"')
out.append("\t;")
open(target, "w", encoding="utf-8").write("\n".join(out) + "\n")
