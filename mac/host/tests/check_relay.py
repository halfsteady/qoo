"""Exercise the relay over private local sockets and binary pipes. No desktop."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import fcntl
import os
import select
import socket
import struct
import subprocess
import tempfile
import time

import check_live


@contextmanager
def start(mode, folder):
    with subprocess.Popen(["build/relay-tests", mode, folder], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            yield p
        finally:
            if p.poll() is None:
                p.kill()


def expect(p, line):
    assert select.select([p.stdout], [], [], 5)[0], line
    assert p.stdout.readline() == line, p.stderr.read()


def refuse(folder, reason=b"Start qoo-mac-share", *, status=2, diagnostic=None):
    with start("relay", folder) as p:
        data, err = p.communicate(timeout=5)
        assert p.returncode == status, (folder, p.returncode, err)
        if diagnostic is not None:
            assert err.strip() == diagnostic, err
        for kind, prefix in [(1, b"QMAC"), (2, b"\x03")]:
            n, k, flags, target = struct.unpack_from(">IHHI", data)
            assert (k, flags, target) == (kind, 0, 0)
            assert data[12:12+n].startswith(prefix) and len(data) >= 12+n
            if kind == 2:
                assert reason in data[15:12+n]
            data = data[12+n:]
        assert not data


def busy(folder):
    with start("listen", folder) as p:
        out, _ = p.communicate(timeout=5)
        assert p.returncode == 1 and not out


def paths(base):
    folder = base / "share"
    refuse(folder, status=1, diagnostic=b"No local sharing session. Start qoo-mac-share or Qoo Mac Host on the Mac.")
    assert not folder.exists()
    folder.mkdir(mode=0o700)
    refuse(folder, status=1, diagnostic=b"No local sharing session")
    # Wait for the first failed exclusive attempt so process startup
    # cannot accidentally consume the whole 50 ms contention period.
    lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_SH)
        with start("retry", folder) as listener:
            expect(listener, b"contended\n")
            time.sleep(0.05)
            fcntl.flock(lock, fcntl.LOCK_UN)
            assert listener.wait(timeout=3) == 0, listener.stderr.read()
        assert not (folder / "s").exists()
        fcntl.flock(lock, fcntl.LOCK_SH)
        busy(folder)
    finally:
        os.close(lock)
    print("PASS 50 ms shared lock retries, persistent contention stays busy")
    link = base / "link"
    link.symlink_to(folder)
    busy(link)
    refuse(link)
    busy(base / ("z" * 110))
    folder.chmod(0o755)
    busy(folder)
    refuse(folder, diagnostic=b"Need a private sharing folder owned by this user with mode 0700")
    folder.chmod(0o700)
    path = folder / "s"
    path.write_bytes(b"keep")
    busy(folder)
    refuse(folder)
    assert path.read_bytes() == b"keep"
    path.unlink()
    with socket.socket(socket.AF_UNIX) as other:
        other.bind(str(base / "other"))
        other.listen()
        path.symlink_to(base / "other")
        busy(folder)
        refuse(folder)
        assert path.is_symlink() and not select.select([other], [], [], 0)[0]
        path.unlink()
    with socket.socket(socket.AF_UNIX) as existing:
        existing.bind(str(path))
        existing.listen()
        inode = path.stat().st_ino
        busy(folder)
        assert path.stat().st_ino == inode
    refuse(folder, status=1, diagnostic=b"Cannot connect to local sharer")
    assert path.stat().st_ino == inode
    # A dead listener leaves a socket. The next explicit start recovers it.
    with start("listen", folder) as share:
        expect(share, b"waiting\n")
        busy(folder)
        with start("relay", folder) as relay:
            expect(share, b"connected\n")
            assert not path.exists()
            refuse(folder, b"Only one viewer",
                   diagnostic=b"The Mac sharing session is busy. Only one viewer can connect.")
            busy(folder)
            check_live.check(relay, 3)
            assert relay.wait(timeout=5) == 0, relay.stderr.read()
            assert share.wait(timeout=5) == 0, share.stderr.read()
        refuse(folder, status=1, diagnostic=b"No local sharing session")


@contextmanager
def pair():
    with tempfile.TemporaryDirectory(dir="/tmp") as folder, socket.socket(socket.AF_UNIX) as server:
        server.settimeout(5)
        server.bind(folder + "/s")
        server.listen()
        with start("relay", folder) as p:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(5)
                yield p, conn


def duplex():
    a, b = os.urandom(2**20 + 13), os.urandom(2**20 + 29)
    with pair() as (p, conn):
        def exchange():
            with ThreadPoolExecutor(1) as sender:
                sent = sender.submit(conn.sendall, b)
                request = bytearray()
                while chunk := conn.recv(16384):
                    request.extend(chunk)
                assert request == a
                sent.result()
                conn.sendall(b"last response")
                conn.shutdown(socket.SHUT_WR)

        with ThreadPoolExecutor(1) as worker:
            done = worker.submit(exchange)
            out, err = p.communicate(a, timeout=8)
            done.result()
            assert p.returncode == 0 and out == b + b"last response", err
    # A desktop BYE must reach stdout even with stdin still open.
    with pair() as (p, conn):
        bye = struct.pack(">IHHIBH", 3, 2, 0, 0, 0, 0)
        # Leave unread viewer data in the desktop socket before closing.
        p.stdin.write(b"unread")
        p.stdin.flush()
        assert conn.recv(6, socket.MSG_PEEK) == b"unread"
        conn.sendall(bye)
        conn.close()
        assert p.wait(timeout=5) == 0 and p.stdout.read() == bye
    # A stalled reader can hide EOF behind a full buffer.
    with pair() as (p, conn):
        conn.settimeout(0.5)
        try:
            conn.sendall(b)
        except socket.timeout:
            pass
        conn.shutdown(socket.SHUT_WR)
        assert p.wait(timeout=12) == 2 and b"timed out" in p.stderr.read()
    with pair() as (p, conn):
        p.stdin.close()
        assert conn.recv(1) == b""
        assert p.wait(timeout=5) == 2 and b"timed out" in p.stderr.read()


if __name__ == "__main__":
    usage = subprocess.run(["build/qoo-mac-host"], capture_output=True, timeout=5)
    assert usage.returncode == 2 and usage.stderr == b"qoo-mac-host: usage: qoo-mac-host --stdio\n"
    duplex()
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        paths(Path(root))
    print("Relay checks passed")
