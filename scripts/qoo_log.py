"""The gate and Mac door each have a private, seekable log (qoo-share)."""
import asyncio
import os
import sys
import traceback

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
        try:
            if f.seek(0, os.SEEK_END) + len(data) > MOST:
                f.seek(-KEEP, os.SEEK_END)
                tail = f.read().partition(b"\n")[2]
                f.seek(KEEP)
                end = f.read(LINE + 1).find(b"\n")
                f.seek(KEEP + end + 1)
                write_all(f, b"(what was here is left out)\n" + tail)
                f.truncate()
            write_all(f, data)
        except OSError:
            pass  # Logging must not stop sharing, even on a full runtime filesystem.

    def report(self, error):
        # No exception values, source text, task arguments or request data.
        for frame in traceback.extract_tb(getattr(error, "__traceback__", None)):
            self.write(f"{frame.filename}:{frame.lineno} {frame.name}\n")
        self.write((type(error).__name__ if error else "asyncio error") + "\n")

    def flush(self):
        pass


def write_all(file, data):
    left = memoryview(data)
    while left:
        n = file.write(left)
        if not n:
            raise OSError("log write stalled")
        left = left[n:]


def start():
    # fd 1 was opened read/write by qoo-share. A replacement may already
    # have the same path, so never reopen it by name.
    sys.stdout = sys.stderr = log = Log(open(1, "r+b", buffering=0, closefd=False))
    asyncio.get_running_loop().set_exception_handler(lambda loop, context: log.report(context.get("exception")))
    sys.excepthook = lambda kind, error, tb: log.report(error)
