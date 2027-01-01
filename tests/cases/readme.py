"""Check the README against the running desktop and its source."""
import os
import re

from support import ROOT, read, sheet


def test_readme_layout(s):
    layout = read(f"{ROOT}/README.md").partition("\n## Layout\n")[2].partition("\n## ")[0]
    listed = {line.split()[0] for line in layout.splitlines() if line.lstrip().startswith("src/")}
    files = {f"src/{name}" for name in os.listdir(f"{ROOT}/src") if name.endswith((".c", ".h"))}
    missing = sorted(files - listed)
    assert not missing, f"Missing from README Layout: {missing}"


def test_readme_commands(s):
    """Catch stale commands and menu labels in the user guide."""
    guide = read(f"{ROOT}/README.md")
    dev = read(f"{ROOT}/dev")
    commands = set(re.findall(r'^([a-z-]+)\)$', dev, re.M))
    for command in re.findall(r'\./dev +([\w-]+)', guide):
        assert command in commands, f"Unknown ./dev {command}"

    ipc = read(f"{ROOT}/src/ipc.c")
    verbs = set(re.findall(r'strcmp\((?:cmd|line), "([\w-]+)"', ipc))
    if '"help"' in read(f"{ROOT}/tools/qooctl"):
        verbs.add("help")
    for verb in re.findall(r'(?<!/)(?:\bqooctl|\./dev ctl) +([\w-]+)', guide):
        assert verb in verbs, f"Unknown qooctl {verb}"

    # Some entries depend on hardware, accounts, or apps installed on the host.
    labels = set()
    for name in os.listdir(f"{ROOT}/src"):
        if name.endswith(".c"):
            labels.update(re.findall(r'"([^"\n]+)"', read(f"{ROOT}/src/{name}")))
    door = read(f"{ROOT}/collaboration/door/page/index.html")
    labels.update(re.findall(r'>([^<>\n]+)<', door))
    pages = {}
    for path in re.findall(r'\*([^*]+→[^*]+)\*', guide):
        parts = [item.strip() for item in " ".join(path.split()).split("→")]
        for item in parts:
            assert item in labels, f"Missing {item!r} in {path}"
        if parts[0] != "Settings" or len(parts) != 3:
            continue
        _, page, row = parts
        if page not in pages:
            s.cmd("sheet", 1, "settings", page.lower())
            pages[page] = {r["label"] for r in sheet(s)["rows"]}
            s.cmd("sheet", 1, "close")
        if row not in {"Share the clipboard", "Start with qoo"}:
            assert row in pages[page], (path, pages[page])


# Show the browser switch, as in a bundled session.
test_readme_commands.env = {"PATH": f"{ROOT}/scripts:{os.environ['PATH']}"}
