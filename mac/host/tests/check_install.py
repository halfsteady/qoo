"""Throwaway HOME and inert files only. Do not sign or run an app."""
from contextlib import redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import install_host as installer


def refuse(action, message):
    try:
        installer.update(action)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        assert message in str(error), error
        return
    raise AssertionError(f"Accepted {action}")


def check(home):
    assert Path.home() == home and Path.cwd() == home
    built = home / "build" / installer.NAME / "Contents"
    (built / "MacOS").mkdir(parents=True)
    shutil.copy(root / "menu/Info.plist", built / "Info.plist")
    dest = home / "Applications" / installer.NAME
    first = dest / "Contents/MacOS" / installer.PROGRAMS[0]
    running = False
    valid = True
    run = subprocess.run

    def fake(args, **kwargs):
        if args[0] == "/usr/bin/pgrep":
            assert args[-2:] == ["-x", "QooMacHost"]
            return subprocess.CompletedProcess(args, 0 if running else 1)
        if args[0] == "/usr/bin/codesign":
            assert args[1:4] == ["--verify", "--deep", "--strict"] and home in args[4].parents
            if not valid:
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0)
        assert args[0] == "/usr/bin/ditto" and home in args[-1].parents
        return run(args, **kwargs)

    with patch.object(subprocess, "run", fake):
        for name in installer.PROGRAMS:
            path = built / "MacOS" / name
            path.write_bytes(name.encode())
            path.chmod(0o700)
        output = io.StringIO()
        with redirect_stdout(output):
            installer.update("install")
        for name in installer.PROGRAMS:
            digest = hashlib.sha256(name.encode()).hexdigest()
            path = dest / "Contents/MacOS" / name
            assert path.read_bytes() == name.encode()
            assert f"{digest}  {path}" in output.getvalue()
        running = True
        for action in ["install", "uninstall"]:
            refuse(action, "Quit Qoo Mac Host")
        running = False
        valid = False
        refuse("install", "codesign")
        valid = True
        relay = built / "MacOS/qoo-mac-host"
        relay.chmod(0o600)
        refuse("install", "Expected executable")
        relay.chmod(0o700)
        assert first.read_bytes() == b"QooMacHost"

        (built / "MacOS/QooMacHost").write_bytes(b"new")
        rename = Path.rename

        def fail_stage(path, target):
            if path.parent.name.startswith(".qoo-stage-"):
                raise OSError("simulated move failure")
            return rename(path, target)

        with patch.object(Path, "rename", fail_stage):
            refuse("install", "simulated move failure")
        assert first.read_bytes() == b"QooMacHost"
        installer.update("install")
        assert first.read_bytes() == b"new"
        installer.update("uninstall")
        assert not dest.exists()
        copies = dest.parent.glob(".qoo-previous-*/host.backup/Contents/MacOS/QooMacHost")
        assert sorted(p.read_bytes() for p in copies) == [b"QooMacHost", b"new"]
        dest.symlink_to(built.parent)
        refuse("install", "locally owned app")
        refuse("uninstall", "locally owned app")
        assert dest.is_symlink() and built.exists()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        home = Path(directory).resolve()
        with patch.dict(os.environ, HOME=str(home)):
            os.chdir(home)
            check(home)
    print("PASS temporary install, checksums, refusal, rollback, backups and uninstall")
