"""Talking to qoo, over its control socket."""
import asyncio
import json
import os


def path():
    if os.environ.get("QOO_SOCKET"):
        return os.environ["QOO_SOCKET"]
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), f"qoo-{os.environ.get('WAYLAND_DISPLAY', 'wayland-0')}.sock")


class Qoo:
    def __init__(self):
        self.ended = False
        self.lock = asyncio.Lock()
        self.to = None

    async def cmd(self, *words, text=None):
        line = " ".join(str(w) for w in words)
        if text is not None:
            line += " " + str(text).replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "")
        if "\n" in line:
            raise ValueError("a command is one line")
        async with self.lock:
            for again in (False, True):
                if self.ended: # even closing a window by ID would be about another qoo now
                    break
                try:
                    if not self.to:
                        self.come, self.to = await asyncio.open_unix_connection(path(), limit=1 << 24)
                    self.to.write(line.encode() + b"\n")
                    reply = await asyncio.wait_for(self.come.readline(), 5)
                    if reply:
                        return json.loads(reply)
                except (OSError, ValueError, asyncio.TimeoutError):
                    pass
                if self.to:
                    self.to.close()
                self.to = None
        return {"ok": False, "error": "qoo does not answer"}

    async def copy(self, by, text):
        """Onto somebody's clipboard, in as many pieces as it takes."""
        pieces = [text[i:i + 1500] for i in range(0, len(text), 1500)] or [""]
        for piece in pieces[:-1]:
            await self.cmd("clip", by, "more", text=piece)
        return await self.cmd("clip", by, "set", text=pieces[-1])
