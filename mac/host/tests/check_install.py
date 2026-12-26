"""Throwaway HOME, inert menu host and isolated relay checks. No GUI or signing."""
from contextlib import redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import install_host as installer


def check_modes():
    # Recursive make inherits the dry run. Never build, sign or install here.
    def plan(*options):
        return subprocess.run(["make", "-n", *options, "install"], cwd=root,
                              env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True)

    for options in ([], ["PAIRING=1"], ["PAIRING=0"], ["PAIRNG=1"]):
        result = plan(*options)
        assert result.returncode == 0, result.stderr
        ssh_only = options == ["PAIRING=0"]
        binary = "QooMacHost" if ssh_only else "QooMacHostPairing"
        mode = "SSH only" if ssh_only else "pairing and SSH"
        assert f'cp build/{binary} "build/Qoo Mac Host.app/Contents/MacOS/QooMacHost"' in result.stdout
        assert result.stdout.strip().endswith(f'echo "Installed Qoo Mac Host ({mode})"')
    for bad in ("", "yes", "2", "0 1", "01"):
        result = plan("PAIRING=" + bad)
        assert result.returncode != 0 and "PAIRING must be" in result.stderr and not result.stdout
    print("PASS default and explicit pairing, SSH only, misspelling, invalid modes and final message")


def refuse(action, message):
    try:
        installer.update(action)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        assert message in str(error), error
        return
    raise AssertionError(f"Accepted {action}")


def shell_check(home, relay, run):
    # sshd passes the command to the account shell with -c. No sshd,
    # login files, or real sharing folder are involved in this test.
    command = 'exec "$HOME/Applications/Qoo Mac Host.app/Contents/MacOS/qoo-mac-host" --stdio'

    def invoke(stdin):
        return run(["/bin/zsh", "-c", command], cwd=home,
                   env={"HOME": str(home), "ZDOTDIR": str(home), "PATH": "/usr/bin:/bin"},
                   stdin=stdin, capture_output=True, timeout=5)

    # Production uses getpwuid, ignoring HOME. A tty proves the quoted
    # path and exact argument reached the binary before any socket lookup.
    master, slave = os.openpty()
    try:
        assert os.isatty(slave)
        result = invoke(slave)
        assert result.returncode == 2 and not result.stdout, result
        assert result.stderr == b"qoo-mac-host: Use binary pipes for --stdio\n", result
    finally:
        os.close(slave)
        os.close(master)

    # Only the test executable uses a folder relative to the isolated cwd.
    relay.unlink()
    shutil.copy2(root / "build/relay-tests", relay)
    folder = home / ".qoo-share"
    for status, reason in [(1, b"No local sharing session"), (2, b"Need a private sharing folder")]:
        result = invoke(subprocess.PIPE)
        assert result.returncode == status and result.stderr.startswith(reason), result
        data = result.stdout
        for kind in [1, 2]:
            size, tag, flags, target = struct.unpack_from(">IHHI", data)
            assert tag == kind and flags == target == 0 and len(data) >= 12 + size
            data = data[12 + size:]
        assert not data
        if status == 1:
            folder.mkdir()
            folder.chmod(0o755)
    print("PASS zsh quoted production path and --stdio, isolated test relay statuses 1 and 2")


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
        shutil.copy2(root / "build/qoo-mac-host", built / "MacOS/qoo-mac-host")
        output = io.StringIO()
        with redirect_stdout(output):
            installer.update("install")
        for name in installer.PROGRAMS:
            expected = (built / "MacOS" / name).read_bytes()
            digest = hashlib.sha256(expected).hexdigest()
            path = dest / "Contents/MacOS" / name
            assert path.read_bytes() == expected
            assert f"{digest}  {path}" in output.getvalue()
        print(output.getvalue(), end="")
        shell_check(home, dest / "Contents/MacOS/qoo-mac-host", run)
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
    check_modes()
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        home = Path(directory).resolve()
        with patch.dict(os.environ, HOME=str(home)):
            os.chdir(home)
            check(home)
    print("PASS temporary install, checksums, refusal, rollback, backups and uninstall")
