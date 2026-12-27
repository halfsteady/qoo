"""Test the build stamp without packaging, signing or starting an app."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile

HOST = Path(__file__).resolve().parents[1]
TEMPLATE = (HOST / "menu/Info.plist").read_bytes()
TREE = "abcde12345" * 4


def check(folder, expected=None, **overrides):
    dest = folder / "result.plist"
    env = {k: v for k, v in os.environ.items() if k not in ("SOURCE", "SOURCE_TIME")}
    env.update(overrides)
    subprocess.run([sys.executable, "-B", HOST / "host_info.py", dest],
                   check=True, cwd=folder / "mac/host", env=env)
    info = plistlib.loads(dest.read_bytes())
    assert (info.pop("QooSource", None), info.pop("QooSourceTime", None)) == (expected or (None, None))
    assert info == plistlib.loads(TEMPLATE)
    dest.unlink()


def trial(folder):
    host = folder / "mac/host"
    (host / "menu").mkdir(parents=True)
    (host / "menu/Info.plist").write_bytes(TEMPLATE)
    check(folder, PATH="")
    check(folder, (TREE, 123), SOURCE=TREE.upper(), SOURCE_TIME="123", PATH="")
    check(folder, SOURCE=TREE)
    check(folder, SOURCE_TIME="123")
    check(folder, SOURCE=TREE + "0", SOURCE_TIME="123")
    check(folder, SOURCE=TREE, SOURCE_TIME="1" * 13)
    check(folder, SOURCE=TREE, SOURCE_TIME="+123")

    def git(*args, **env):
        return subprocess.check_output(["git", *args], cwd=folder, text=True,
                                       env={**os.environ, **env}).strip()

    def commit(date):
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
            "commit", "-qm", "Fixture", "--date", str(date), GIT_COMMITTER_DATE=str(date) + " +0000")

    git("init", "-q")
    git("add", "mac/host")
    commit(1700000000)
    expected = git("rev-parse", "HEAD:mac/host"), 1700000000
    check(folder, expected)
    (folder / "elsewhere").touch()
    git("add", "elsewhere")
    commit(1700000001)
    check(folder, expected)
    with tempfile.TemporaryDirectory() as shallow:
        git("clone", "-q", "--depth=1", folder.as_uri(), shallow)
        check(Path(shallow))
    (host / "new.swift").touch()
    check(folder)
    git("add", "mac/host")
    check(folder)
    check(folder, (TREE, 321), SOURCE=TREE, SOURCE_TIME="321")
    commit(1700000002)
    (host / "new.swift").write_text("edited")
    check(folder)
    print("PASS host plist, explicit source, missing or malformed fields, clean, unrelated and dirty trees")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        trial(Path(tmp))
