"""Only temporary TLS fixtures and local sockets. No system trust edits."""
import asyncio
import contextlib
from pathlib import Path
import socket
import ssl
import subprocess
from types import SimpleNamespace


def fixtures(directory):
    def openssl(*args):
        subprocess.run(["/usr/bin/openssl", *args], check=True, cwd=directory,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    (directory / "test.cnf").write_text("""[req]
distinguished_name = dn
[dn]
[ca]
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign,cRLSign
[leaf]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:127.0.0.1
[wrong]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:other.example.invalid
""")
    common = ["-new", "-newkey", "rsa:2048", "-nodes", "-sha256", "-config", "test.cnf"]
    for ca in ("trial", "other"):
        openssl("req", *common, "-x509", "-days", "1", "-subj", "/CN=" + ca, "-extensions", "ca",
                "-out", ca + ".pem", "-keyout", ca + ".key")
        openssl("x509", "-in", ca + ".pem", "-outform", "DER", "-out", ca + ".der")
    openssl("req", *common, "-subj", "/CN=Temporary server", "-out", "server.csr", "-keyout", "server.key")
    for serial, label in enumerate(["leaf", "wrong"], 1):
        openssl("x509", "-req", "-in", "server.csr", "-CA", "trial.pem", "-CAkey", "trial.key",
                "-set_serial", str(serial), "-sha256", "-days", "1", "-extfile", "test.cnf",
                "-extensions", label, "-out", label + ".pem")


def context(directory, label):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.set_alpn_protocols(["http/1.1"])
    tls.load_cert_chain(str(directory / (label + ".pem")), str(directory / "server.key"))
    return tls


@contextlib.asynccontextmanager
async def loopback(gate, site, owner, folder, *, split=False):
    # The production gate reads Linux TCP_USER_TIMEOUT. macOS lacks it.
    if not hasattr(socket, "TCP_USER_TIMEOUT"):
        gate.socket = SimpleNamespace(**vars(socket), TCP_USER_TIMEOUT=-1)

    class Accepted(socket.socket):
        def setsockopt(self, level, key, value):
            if key != -1:
                super().setsockopt(level, key, value)

    async def identity(path, host, port):
        assert host == "127.0.0.1" and path is None
        return dict(owner)

    gate.who_is = identity
    path = str(Path(folder) / "door")
    options = SimpleNamespace(door=path, tailscaled=None)
    if split:
        # Leave the ordinary socket absent. Both Mac endpoints must route
        # through the separate --macs socket for the trial to succeed.
        options.door = str(Path(folder) / "unused")
        options.macs = path
    front = gate.Gate(options)
    back = await asyncio.start_unix_server(site.meet_from_gate, path)
    active = set()
    errors = []

    def finished(task):
        active.discard(task)
        if not task.cancelled() and task.exception() is not None:
            errors.append(task.exception())

    loop = asyncio.get_running_loop()

    async def accept(server):
        while True:
            client, address = await loop.sock_accept(server)
            line = Accepted(fileno=client.detach())
            task = asyncio.create_task(front.meet(line, address))
            active.add(task)
            task.add_done_callback(finished)

    async with back:
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            server.setblocking(False)
            listener = asyncio.create_task(accept(server))
            try:
                yield front, str(server.getsockname()[1])
            finally:
                listener.cancel()
                await asyncio.gather(listener, return_exceptions=True)
                for task in active:
                    task.cancel()
                await asyncio.gather(*active, return_exceptions=True)
                await asyncio.sleep(0)  # include queued completion callbacks
            if errors:
                raise errors[0]
