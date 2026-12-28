#!/usr/bin/env python3
"""Run qoo-app with stand-ins for Docker, the bus and qooctl."""
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

APP = Path(__file__).resolve().parents[1] / "scripts/qoo-app"
DOCKER = """#!/bin/sh
set -eu
case "$1" in
inspect)
    if [ -f running ]; then echo true; exit 0; fi
    # Pause each 'absent' answer so the second can arrive after the first app.
    : >"$APP.absent"
    while [ -d "$HOME" ] && [ ! -f "$APP.go" ]; do sleep 0.01; done
    exit 1 ;;
run)
    echo "$APP" >>starts
    [ ! -f running ] || exit 1
    : >running ;;
exec)
    if [ "$2" != -e ]; then test -S qoo-apps-test/bus; exit; fi
    : >"$APP.open"
    test -S qoo-apps-test/bus
    while [ -d "$HOME" ] && [ "$APP" = first ] && [ ! -f second.open ]; do sleep 0.01; done ;;
*) exit 2 ;;
esac
"""


class Startup(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.box = Path(directory.name)
        for tool in ("id", "mkdir", "rm", "seq"):
            (self.box / tool).symlink_to(shutil.which(tool))
        for name, script in (
            ("docker", DOCKER),
            ("qooctl", '#!/bin/sh\ntest -S "$2" && echo "$2" >>notified\n'),
            ("sleep", f'#!/bin/sh\n: >"$APP.wait"\nexec "{shutil.which("sleep")}" "$@"\n'),
            ("flock", f'#!/bin/sh\n: >"$APP.lock"\nexec "{shutil.which("flock")}" "$@"\n'),
        ):
            path = self.box / name
            path.write_text(script)
            path.chmod(0o755)
        self.bus = self.box / "qoo-apps-test/bus"

    def launch(self, app):
        env = dict(PATH=str(self.box), HOME=str(self.box), XDG_RUNTIME_DIR=str(self.box),
                   WAYLAND_DISPLAY="test", APP=app)
        process = subprocess.Popen(["/bin/sh", APP, app], cwd=self.box, env=env)
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.kill)
        self.addCleanup((self.box / (app + ".go")).touch)
        return process

    def wait_for(self, *names):
        until = time.monotonic() + 5
        while not any((self.box / name).exists() for name in names):
            if time.monotonic() >= until:
                self.fail(f"waiting for {names}")
            time.sleep(.01)

    def test_together(self):
        first = self.launch("first")
        self.wait_for("first.absent")
        second = self.launch("second")
        # Either the second waits for the lock, or it too has seen no helper.
        self.wait_for("second.lock", "second.absent")
        (self.box / "first.go").touch()
        self.wait_for("running")
        with socket.socket(socket.AF_UNIX) as bus:
            bus.bind(str(self.bus))
            self.wait_for("first.open")
            (self.box / "second.go").touch()
            self.assertEqual(second.wait(5), 0)
            self.assertEqual(first.wait(5), 0)
            self.assertTrue(self.bus.is_socket())
        self.assertEqual((self.box / "starts").read_text().splitlines(), ["first"])
        self.assertIn(str(self.bus), (self.box / "notified").read_text().splitlines())

    def test_running_before_bus(self):
        self.bus.parent.mkdir()
        (self.box / "running").touch()
        app = self.launch("late")
        self.wait_for("late.wait", "late.open")
        self.assertFalse((self.box / "late.open").exists())
        with socket.socket(socket.AF_UNIX) as bus:
            bus.bind(str(self.bus))
            self.assertEqual(app.wait(5), 0)
        self.assertTrue((self.box / "late.open").exists())
        self.assertFalse((self.box / "starts").exists())

    def test_missing_bus(self):
        # First a newly created helper, then one Docker already reports running.
        for app in ("new", "again"):
            with self.subTest(app=app):
                (self.box / (app + ".go")).touch()
                self.assertNotEqual(self.launch(app).wait(5), 0)
                self.assertFalse((self.box / (app + ".open")).exists())


if __name__ == "__main__":
    unittest.main()
