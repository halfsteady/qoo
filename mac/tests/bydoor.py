"""A private door behind a loopback gate with synthetic test identities."""
import asyncio
import os
import subprocess
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tests"))
import run

door = run.script("qoo-door")
gate = run.script("qoo-gate")


async def identity(path, host, port):
    # This test gate alone assigns the identities. No request header does.
    if host not in ("127.0.0.1", "127.0.0.2"):
        return {"account": None}
    owner = host == "127.0.0.1"
    return {"account": "ts:1" if owner else "ts:2", "owner": owner,
            "name": "Test" if owner else "Guest",
            "login": "test@example.invalid" if owner else "guest@example.invalid"}


async def trial():
    gate.who_is = identity
    if os.environ.get("BRIEF") == "1":
        door.MAC_WAIT = 0.5
    if os.environ.get("QUIET") == "1":
        door.PING, door.SILENT = 0.2, 1
    path = os.path.join(os.environ["XDG_RUNTIME_DIR"], f"gate-{os.getpid()}")
    macs = path + "-macs" if len(sys.argv) == 2 else None
    front = gate.Gate(types.SimpleNamespace(door=path, macs=macs, tailscaled=None))
    way = gate.Way(front, "127.0.0.1", 0)  # (as the gate itself listens)
    await way.open()
    args, beside = ["--gate", path], None
    if macs:  # (as qoo-share has it: one door for people, and one for Macs)
        beside = subprocess.Popen([sys.executable, "-B", door.__file__, *args, "--macs-beside"], stdout=subprocess.DEVNULL)
        while not os.path.exists(path) and beside.poll() is None:
            await asyncio.sleep(0.05)
        args = ["--gate", macs, "--macs", sys.argv[1]]
    try:
        print(way.port, flush=True)
        return await door.run(door.options(args))
    finally:
        await way.close()
        if beside:
            beside.terminate()
            beside.wait()


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(asyncio.run(trial()))
