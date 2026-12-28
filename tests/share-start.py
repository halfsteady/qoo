#!/usr/bin/env python3
"""Share startup with Docker held at a known step. Run in the dev container."""
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest

from run import Serving, wait_for


class Sharing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        at = self.at = Serving(self)
        self.fake = Path(at.fake)
        self.socket = Path(at.run) / "qoo-wayland-7.sock"
        self.socket.touch()
        self.env = dict(WAYLAND_DISPLAY="wayland-7", QOO_SOCKET=str(self.socket),
                        PATH=f"{at.top}/dist/bin:{at.env['PATH']}")
        self.start = ("--port", str(at.port), "--door", "--tailnet", "HEADLESS-1")
        docker = Path(at.top) / "tools/docker"
        docker.rename(docker.with_suffix(".real"))
        docker.write_text("""#!/bin/sh
if [ "$1" = run ] && [ -f "$FAKE/hold" ]; then
    if [ -f "$FAKE/created" ]; then "$0.real" "$@" || exit 1; fi
    mv "$FAKE/hold" "$FAKE/waiting"
    while [ -f "$FAKE/waiting" ]; do sleep .01; done
    if [ -f "$FAKE/created" ]; then exit 0; fi
fi
if [ "$1" = exec ] && [ -f "$FAKE/replace" ]; then mv "$FAKE/replace" "$QOO_SOCKET"; fi
if [ "$1" = rm ] && [ -f "$FAKE/keep" ]; then exit 1; fi
if [ -f "$FAKE/offline" ]; then exit 1; fi
exec "$0.real" "$@"
""")
        docker.chmod(0o755)
        self.addCleanup(self.do, "stop")

    def do(self, *args):
        return self.at.do("qoo-share", *args, **self.env)

    def launch(self, *args):
        process = subprocess.Popen(["sh", self.at.top + "/scripts/qoo-share", *args],
                                   env={**self.at.env, **self.env}, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait, 10)
        return process

    def paused(self):
        self.at.says("hold")
        process = self.launch(*self.start)
        self.addCleanup((self.fake / "waiting").unlink, missing_ok=True)
        wait_for(lambda: (self.fake / "waiting").exists(), "docker run")
        return process

    def test_stop(self):
        first = self.paused()
        marker = Path(self.at.run) / "qoo-share-wayland-7.starting"
        marked = marker.exists()
        stop = self.launch("stop")
        wait_for(lambda: stop.poll() is not None or (marked and not marker.exists()), "stop")
        (self.fake / "waiting").unlink()
        self.assertEqual(stop.wait(10), 0)
        self.assertNotEqual(first.wait(10), 0)
        self.assertEqual(self.at.left()[:3], ([], [], []))

    def test_two(self):
        first = self.paused()
        good, said = self.do(*self.start)
        (self.fake / "waiting").unlink()
        self.assertFalse(good, said)
        self.assertEqual(first.wait(10), 0)
        self.assertTrue(self.at.left()[0])

    def test_killed(self):
        self.at.says("created")
        first = self.paused()
        first.kill()
        self.assertEqual(first.wait(5), -signal.SIGKILL)
        marker = Path(self.at.run) / "qoo-share-wayland-7.starting"
        self.assertTrue(marker.exists() and marker.with_suffix(".lock").exists())
        good, said = self.do(*self.start)
        self.assertTrue(good, said)
        self.assertFalse(marker.exists())
        self.assertEqual(len(self.at.left()[0]), 1)

    def test_replaced(self):
        self.at.says("replace")
        self.assertFalse(self.do(*self.start)[0])
        self.assertEqual(self.at.left()[:3], ([], [], []))

    def test_ended(self):
        self.assertTrue(self.do(*self.start)[0])
        (self.fake / "containers" / self.at.left()[0][0]).unlink()
        self.assertTrue(self.do("stop")[0])
        self.assertEqual(self.at.told("said").strip(), "none")

    def test_failed_stop(self):
        for reason in ("keep", "offline"):
            with self.subTest(reason=reason):
                self.assertTrue(self.do(*self.start)[0])
                stamp = subprocess.check_output(["stat", "-c", "%i.%.9Y", self.socket], text=True).strip()
                login = Path(self.at.run) / f"qoo-share-wayland-7-{stamp}.login"
                login.touch()
                self.at.says(reason)
                try:
                    self.assertFalse(self.do("stop")[0])
                    self.assertFalse(login.exists())
                    self.assertFalse(self.at.left()[2])
                    wait_for(lambda: not self.at.left()[3], "the gate to close")
                    self.assertEqual(self.at.told("said").strip(), "none")
                finally:
                    (self.fake / reason).unlink()
                self.assertTrue(self.do("stop")[0])
                self.assertEqual(self.at.left()[:3], ([], [], []))


if __name__ == "__main__":
    unittest.main()
