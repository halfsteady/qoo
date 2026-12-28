"""Host helpers shared by the gate and Mac door (qoo-share)."""
import asyncio
import contextlib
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


def notifications(paths, mask=0x004 | 0x400 | 0x800):
    """By default IN_ATTRIB | IN_DELETE_SELF | IN_MOVE_SELF. Unlink with an
    O_PATH reference sends IN_ATTRIB before IN_DELETE_SELF."""
    try:
        import ctypes
        libc = ctypes.CDLL(None)
        add = libc.inotify_add_watch
        fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    except (ImportError, AttributeError, OSError):
        return None
    if fd < 0:
        return None
    for path in paths:
        if add(fd, os.fsencode(path), mask) < 0:
            os.close(fd)
            return None
    return fd


async def opening(path):
    """Give the viewer a moment to bind its socket while the gate starts."""
    loop = asyncio.get_running_loop()
    events = notifications([os.path.dirname(path) or "."], 0x100 | 0x80)  # IN_CREATE | IN_MOVED_TO
    if events is None:
        return
    ready = asyncio.Event()

    def check():
        with contextlib.suppress(BlockingIOError):
            os.read(events, 65536)
        if os.path.exists(path):
            ready.set()

    try:
        loop.add_reader(events, check)
        check()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(ready.wait(), 3)
        return ready.is_set()
    finally:
        loop.remove_reader(events)
        os.close(events)


@contextlib.contextmanager
def watch(paths, stop):
    """Stop as soon as any --while name no longer refers to the original file."""
    loop = asyncio.get_running_loop()
    with contextlib.ExitStack() as stack:
        held = {}
        for path in paths:
            try:
                fd = os.open(path, os.O_PATH)
                stack.callback(os.close, fd)  # pin the inode against reuse
                held[path] = os.fstat(fd)
            except OSError:
                stop.set()
                break

        def running():
            try:
                if any(not os.path.samestat(was, os.stat(path)) for path, was in held.items()):
                    stop.set()
            except OSError:
                stop.set()
            return not stop.is_set()

        if held and not stop.is_set():
            events = notifications(held)
            if events is not None:
                stack.callback(os.close, events)

                def changed():
                    with contextlib.suppress(BlockingIOError):
                        os.read(events, 65536)
                    running()

                loop.add_reader(events, changed)
                stack.callback(loop.remove_reader, events)

            # Catch a replacement between open and registering the watches.
            # Both callers also poll in case an ancestor directory moves.
            running()
        yield running
