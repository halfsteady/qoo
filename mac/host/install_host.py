"""Install the menu host and its relay together. Never launch either."""
import fcntl
import hashlib
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile

NAME = "Qoo Mac Host.app"
PROGRAMS = ("QooMacHost", "qoo-mac-host")


def stopped():
    status = subprocess.run(["/usr/bin/pgrep", "-u", str(os.getuid()), "-x", PROGRAMS[0]],
                            stdout=subprocess.DEVNULL).returncode
    if status == 0:
        raise RuntimeError("Quit Qoo Mac Host before installing or uninstalling.")
    if status != 1:
        raise RuntimeError("Cannot check whether Qoo Mac Host is running.")


def validate(app):
    if app.is_symlink() or not app.is_dir() or app.stat().st_uid != os.getuid():
        raise RuntimeError(f"Expected a locally owned app at {app}")
    with (app / "Contents/Info.plist").open("rb") as f:
        info = plistlib.load(f)
    if (info.get("CFBundleIdentifier") != "com.halfsteady.qoo.mac-host" or
            info.get("CFBundleExecutable") != PROGRAMS[0]):
        raise RuntimeError(f"Unexpected app at {app}")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
    sums = []
    for name in PROGRAMS:
        path = app / "Contents/MacOS" / name
        if path.is_symlink() or not path.is_file() or not os.access(path, os.X_OK):
            raise RuntimeError(f"Expected executable at {path}")
        sums.append(hashlib.sha256(path.read_bytes()).hexdigest())
    return sums


def update(action):
    stopped()
    if action == "check":
        return
    home = Path.home()
    if not home.is_absolute() or home == Path("/"):
        raise RuntimeError("Expected an absolute home directory.")
    folder = home / "Applications"
    if action == "install":
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid():
        raise RuntimeError("Expected a locally owned Applications directory.")
    dest = folder / NAME
    # Serialize replacements. Stage on the same volume, verify before
    # moving the current copy, and never overwrite an earlier backup.
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        existing = os.path.lexists(dest)
        if existing:
            validate(dest)
        elif action == "uninstall":
            raise RuntimeError(f"No installation at {dest}")
        with tempfile.TemporaryDirectory(prefix=".qoo-stage-", dir=folder) as stage:
            staged = Path(stage) / NAME
            if action == "install":
                subprocess.run(["/usr/bin/ditto", Path("build") / NAME, staged], check=True)
                sums = validate(staged)
            stopped()
            backup = None
            if existing:
                backup = Path(tempfile.mkdtemp(prefix=".qoo-previous-", dir=folder)) / "host.backup"
                dest.rename(backup)
            if action == "uninstall":
                print(f"Previous copy saved at {backup}")
                print(f"Removed {dest}")
                return
            try:
                staged.rename(dest)
            except OSError:
                if backup and not os.path.lexists(dest):
                    backup.rename(dest)
                raise
            if backup:
                print(f"Previous copy saved at {backup}")
            print(f"Installed {dest}")
            for name, digest in zip(PROGRAMS, sums):
                print(f"SHA-256 {digest}  {dest / 'Contents/MacOS' / name}")
    finally:
        os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("check", "install", "uninstall"):
        sys.exit("usage: install_host.py check|install|uninstall")
    try:
        update(sys.argv[1])
    except (OSError, RuntimeError, subprocess.CalledProcessError, plistlib.InvalidFileException) as error:
        sys.exit(str(error))
