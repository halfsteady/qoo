"""Generate the host's Info.plist before signing. Never modify the template."""
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys


def source():
    tree, stamp = os.environ.get("SOURCE"), os.environ.get("SOURCE_TIME")
    if tree is None and stamp is None:
        def git(*args):
            return subprocess.check_output(["git", *args], text=True, stderr=subprocess.DEVNULL).strip()

        try:
            # A shallow checkout may date the tree at an unrelated commit.
            if (git("rev-parse", "--show-prefix") != "mac/host/"
                    or git("rev-parse", "--is-shallow-repository") != "false"
                    or git("status", "--porcelain", "--untracked-files=normal", "--", ".")):
                return None
            commit = git("rev-parse", "HEAD")
            tree = git("rev-parse", commit + ":mac/host")
            stamp = git("log", "-1", "--format=%ct", commit, "--", ".")
        except (OSError, subprocess.CalledProcessError):
            return None
    if re.fullmatch("[0-9a-fA-F]{40}", tree or "") and re.fullmatch("[0-9]{1,12}", stamp or ""):
        return tree.lower(), int(stamp)
    return None


def main(destination):
    info = plistlib.loads(Path("menu/Info.plist").read_bytes())
    version = source()
    if version:
        info["QooSource"], info["QooSourceTime"] = version
    destination.write_bytes(plistlib.dumps(info, sort_keys=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
