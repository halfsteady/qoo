"""The gate and Mac door each have a private, seekable log (qoo-share)."""
import asyncio
import os
import sys

MOST, KEEP, LINE = 1024 * 1024, 32 * 1024, 4096


class Log:
    # One writer, no buffering. Copy the tail before shortening the file so
    # even a crash in the middle of a cut leaves the latest lines in it.
    def __init__(self, file):
        self.file = file
        self.left = LINE

    def write(self, text):
        for i, line in enumerate(text.split("\n")):
            if i:
                self.put(b"\n")
                self.left = LINE
            safe = "".join(c if c.isprintable() else "?" for c in line[:self.left])
            data = safe.encode()
            if len(data) > self.left:
                data = data[:self.left].decode(errors="ignore").encode()
                self.left = 0
            else:
                self.left -= len(data)
            if data:
                self.put(data)
        return len(text)

    def put(self, data):
        f = self.file
        if f.tell() + len(data) > MOST:
            f.seek(-KEEP, os.SEEK_END)
            tail = f.read().partition(b"\n")[2]
            f.seek(KEEP)
            end = f.read(LINE + 1).find(b"\n")
            f.seek(KEEP + end + 1)
            f.write(b"(what was here is left out)\n" + tail)
            f.truncate()
        f.write(data)

    def flush(self):
        pass


def unexpected(loop, context):
    # asyncio's default report includes exception values, request data and task arguments.
    error = context.get("exception")
    where = getattr(error, "__traceback__", None)
    while where and where.tb_next:
        where = where.tb_next
    at = f" in {where.tb_frame.f_code.co_name} at line {where.tb_lineno}" if where else ""
    print(f"{type(error).__name__ if error else 'asyncio error'}{at}", file=sys.stderr)


def start():
    # fd 1 was opened read/write by qoo-share. A replacement may already
    # have the same path, so never reopen it by name.
    sys.stdout = sys.stderr = Log(open(1, "r+b", buffering=0, closefd=False))
    asyncio.get_running_loop().set_exception_handler(unexpected)
    sys.excepthook = lambda kind, error, tb: unexpected(None, {"exception": error})
