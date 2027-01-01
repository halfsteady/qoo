"""The guide to the source files in the README."""
import os

from support import ROOT, read


def test_readme_layout(s):
    layout = read(f"{ROOT}/README.md").partition("\n## Layout\n")[2].partition("\n## ")[0]
    listed = {line.split()[0] for line in layout.splitlines() if line.lstrip().startswith("src/")}
    files = {f"src/{name}" for name in os.listdir(f"{ROOT}/src") if name.endswith((".c", ".h"))}
    missing = sorted(files - listed)
    assert not missing, f"Missing from README Layout: {missing}"
