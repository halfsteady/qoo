#!/usr/bin/env python3
"""Share startup with Docker held at a known step. Run in the dev container."""
import os
from pathlib import Path
import shutil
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

    def launch(self, *args, log=os.devnull, **env):
        with open(log, "w") as out:
            process = subprocess.Popen(["sh", self.at.top + "/scripts/qoo-share", *args],
                                       env={**self.at.env, **self.env, **env}, stdout=out, stderr=out)
        self.addCleanup(process.wait, 10)
        return process

    def login(self):
        """The note of qoo-at-login that it shares this session, and which session that is."""
        stamp = subprocess.check_output(["stat", "-c", "%i.%.9Y", self.socket], text=True).strip()
        note = Path(self.at.run) / f"qoo-share-wayland-7-{stamp}.login"
        note.write_text(f"{self.at.port}\n")
        return note, stamp

    def paused(self, **env):
        self.at.says("hold")
        process = self.launch(*self.start, **env)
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

    def behind(self, **env):
        """Share another screen at another port, while the first is being started."""
        log = Path(self.dir) / "behind"
        port = next(p for p in range(28000, 29000, 7) if all(self.at.free(p + n) for n in (0, 180)))
        process = self.launch("--port", str(port), "HEADLESS-2", log=log, **env)
        wait_for(lambda: process.poll() is not None or "waiting for another share" in log.read_text(), "it to wait")
        return process, log, port

    def test_two(self):
        """What qoo-at-login starts unasked does not make somebody's own share fail."""
        _, session = self.login()
        first = self.paused(QOO_LOGIN_SESSION=session)
        second, log, port = self.behind()
        self.assertIsNone(second.poll(), log.read_text())
        self.assertEqual(self.at.left()[0], [])
        (self.fake / "waiting").unlink()
        self.assertEqual(first.wait(10), 0)
        self.assertEqual(second.wait(10), 0, log.read_text())
        self.assertEqual(self.at.left()[0], sorted(f"qoo-share-wayland-7-{p}" for p in (self.at.port, port)))

    def test_stop_before_its_turn(self):
        """A stop is meant for who waits, too: nothing is shared after it."""
        first = self.paused()
        second, log, _ = self.behind()
        self.assertIsNone(second.poll(), log.read_text())
        marker = Path(self.at.run) / "qoo-share-wayland-7.starting"
        stop = self.launch("stop")
        wait_for(lambda: not marker.exists(), "stop")
        (self.fake / "waiting").unlink()
        self.assertNotEqual(first.wait(10), 0)
        self.assertNotEqual(second.wait(10), 0)
        self.assertIn("sharing stopped", log.read_text())
        self.assertEqual(stop.wait(10), 0)
        self.assertEqual(self.at.left(), ([], [], [], []))
        # One that is begun after it shares.
        good, said = self.do(*self.start)
        self.assertTrue(good, said)

    def test_no_turn(self):
        """It does not wait for ever. (Here for half a second.) A check waits for nobody."""
        flock = Path(self.at.top) / "tools/flock"
        flock.write_text(f"""#!/bin/sh
[ "$1" != -w ] || {{ shift 2; set -- -w .5 "$@"; }}
exec "{shutil.which("flock")}" "$@"
""")
        flock.chmod(0o755)
        first = self.paused()
        second, log, port = self.behind()
        self.assertNotEqual(second.wait(10), 0)
        self.assertIn("another share is starting or stopping", log.read_text())
        good, said = self.do("--check", "--port", str(port), "HEADLESS-2")
        self.assertTrue(good, said)
        (self.fake / "waiting").unlink()
        self.assertEqual(first.wait(10), 0)
        self.assertEqual(self.at.left()[0], [f"qoo-share-wayland-7-{self.at.port}"])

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
                login, _ = self.login()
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
