"""Talking to qoo, over its control socket."""
import asyncio
import json
import os
import re


def path():
    if os.environ.get("QOO_SOCKET"):
        return os.environ["QOO_SOCKET"]
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), f"qoo-{os.environ.get('WAYLAND_DISPLAY', 'wayland-0')}.sock")


class Qoo:
    def __init__(self):
        self.ended = False
        self.lock = asyncio.Lock()
        self.to = None

    async def connect(self):
        self.come, self.to = await asyncio.open_unix_connection(path(), limit=1 << 24)

    async def cmd(self, *words, text=None, patience=5):
        line = " ".join(str(w) for w in words)
        if text is not None:
            line += " " + str(text).replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "")
        if "\n" in line:
            raise ValueError("a command is one line")
        # To its end, also if whoever wanted it has gone by then: of half a question the next one
        # would get the answer.
        task = asyncio.ensure_future(self.asked(line, patience))
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        return await asyncio.shield(task)

    async def asked(self, line, patience=5):
        async with self.lock:
            for again in (False, True):
                if self.ended: # even closing a window by ID would be about another qoo now
                    break
                try:
                    if not self.to:
                        await self.connect()
                    self.to.write(line.encode() + b"\n")
                    reply = await asyncio.wait_for(self.come.readline(), patience)
                    if reply:
                        return json.loads(reply)
                except asyncio.TimeoutError: # (it may still do it: not twice)
                    self.drop()
                    break
                except (OSError, ValueError):
                    pass
                self.drop()
        return {"ok": False, "error": "qoo does not answer"}

    def drop(self):
        if self.to:
            self.to.close()
        self.to = None

    async def copy(self, by, text):
        """Onto somebody's clipboard, in as many pieces as it takes."""
        pieces = [text[i:i + 1500] for i in range(0, len(text), 1500)] or [""]
        for piece in pieces[:-1]:
            await self.cmd("clip", by, "more", text=piece)
        return await self.cmd("clip", by, "set", text=pieces[-1])


class Refused(Exception):
    """That is no share, or not any more."""


class Lent(Qoo):
    """qoo, as it is for an agent that was lent a cursor: it can ask what that agent can, and no
    more. (Also if the connection has to be made again: there is none that is not the agent's.)"""

    def __init__(self, secret):
        super().__init__()
        self.secret = secret if isinstance(secret, str) and re.fullmatch(r"[0-9a-f]{40}", secret) else "none"
        self.share = None

    async def connect(self):
        come, to = await asyncio.open_unix_connection(path(), limit=1 << 24)
        try:
            to.write(f"as {self.secret}\n".encode())
            said = json.loads(await asyncio.wait_for(come.readline(), 5) or b"{}")
            if not said.get("ok"):
                raise Refused(said.get("error") or "no such share")
        except BaseException:
            to.close()
            raise
        self.share, self.come, self.to = said["share"], come, to

    def close(self):
        self.ended = True
        if self.to:
            self.to.close()
        self.to = None
