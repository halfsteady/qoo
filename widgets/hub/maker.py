"""From what somebody asks for, in their own words, to a widget.

The words go to a model (the `claude` program, signed in as whoever runs qoo), with
API.md for how a widget is written. It has no tools: all it can do is answer. What it
answers is only ever run where any widget runs, in its box."""
import asyncio
import json
import os
import re
import shutil
import tempfile
import time

TASK = """

## Your task

You write widgets for somebody who asks in their own words, at their desk, and is waiting.
Make what they asked for, at the quality of a good designer, in as little code as that takes
(most are 40 to 120 lines). If something is unclear, choose what most people would like.

**A new one**: answer with the complete file and nothing else: no explanation, no code fence.
Begin with `export const widget`.

**A change** to one that is there (you are given its file): answer only with what changes, as one
or more of these, and nothing else:

<<<<<<< FIND
lines exactly as they are in the file, enough of them to be found only once
=======
what they become
>>>>>>>

Change what was asked for and leave the rest as it is: they like it. What is kept with useStore
must stay readable: keep its keys and its shape, or read the old shape too. Only if more than
half of it changes, answer with the complete new file instead.

**A repair**: you are told what went wrong when it ran. Answer as for a change.

**At once**: they watch while you write, and every second counts. Do not plan or think it over first:
begin the answer straight away. What does not come out right is put right afterwards.
"""


class Failed(Exception):
    pass


def system_prompt(api):
    return api + TASK


def clean(answer):
    """The file in an answer, whatever was put around it."""
    answer = answer.strip()
    fence = re.search(r"```(?:jsx|tsx|js|javascript)?\n(.*?)\n```", answer, re.S)
    if fence and "export default" in fence.group(1):
        answer = fence.group(1)
    at = answer.find("export const widget")
    return (answer[at:] if at > 0 else answer).strip() + "\n"


BLOCK = re.compile(r"^<{5,} ?FIND[^\n]*\n(.*?)\n?^={5,}\n(.*?)\n?^>{5,}[^\n]*$", re.S | re.M)


def apply(source, answer):
    """The file with the changes of an answer in it."""
    blocks = BLOCK.findall(answer)
    if not blocks:
        new = clean(answer)
        if "export default" in new:
            return new
        raise Failed("the answer had no change in it")
    for old, new in blocks:
        if source.count(old) == 1:
            source = source.replace(old, new)
            continue
        # The same but for the spaces around each line: that is what it meant.
        lines, wanted = source.split("\n"), [line.strip() for line in old.strip("\n").split("\n")]
        places = [i for i in range(len(lines) - len(wanted) + 1) if [line.strip() for line in lines[i:i + len(wanted)]] == wanted]
        if len(places) != 1:
            raise Failed("a change did not say clearly enough where it goes: " + (old.strip().split("\n")[0][:60] or "(nothing)"))
        lines[places[0]:places[0] + len(wanted)] = new.split("\n")
        source = "\n".join(lines)
    return source


class Maker:
    """One that is started before it is needed answers about a second sooner."""

    def __init__(self, api, log=lambda *a: None):
        self.prompt = system_prompt(api)
        self.log = log
        self.model = os.environ.get("QOO_WIDGETS_MODEL", "claude-sonnet-5-6")
        self.effort = os.environ.get("QOO_WIDGETS_EFFORT", "low")
        self.program = os.environ.get("QOO_WIDGETS_MAKER") or shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        self.ready = None
        self.since = 0
        self.dir = None
        self.before = [] # what is put before the program (see lid in hub.py)

    def there(self):
        return bool(shutil.which(self.program))

    async def start(self):
        if not self.dir: # (an empty place, so that nothing of anybody's is read along)
            self.work = tempfile.TemporaryDirectory(prefix="qoo-widgets-")
            self.dir = self.work.name
            with open(os.path.join(self.dir, "system.md"), "w") as f:
                f.write(self.prompt)
            os.mkdir(os.path.join(self.dir, "empty"))
        try:
            return await asyncio.create_subprocess_exec(
                *self.before, self.program, "-p", "--model", self.model, "--effort", self.effort, "--tools", "",
                "--system-prompt-file", os.path.join(self.dir, "system.md"), "--setting-sources", "", "--strict-mcp-config",
                "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose", cwd=os.path.join(self.dir, "empty"), limit=1 << 24,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as e:
            raise Failed(f"There is no `claude` here to make it ({e.strerror}).") from None

    async def warm(self):
        """Somebody is about to ask for something."""
        if self.ready and self.ready.returncode is None:
            self.since = time.monotonic()
            return
        self.ready = await self.start()
        self.since = time.monotonic()

        async def cool(process):
            while process is self.ready:
                await asyncio.sleep(20)
                if process is self.ready and time.monotonic() - self.since > 180:
                    self.ready = None
                    stop(process)
        asyncio.ensure_future(cool(self.ready))

    async def ask(self, words, progress=lambda text: None, timeout=150):
        process, self.ready = self.ready, None
        if not process or process.returncode is not None:
            process = await self.start()
        began, text = time.monotonic(), ""
        try:
            process.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": words}}).encode() + b"\n")
            await process.stdin.drain()
            async with asyncio.timeout(timeout):
                async for line in process.stdout:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    if j.get("type") == "stream_event":
                        d = j["event"].get("delta", {})
                        if d.get("type") == "text_delta":
                            text += d["text"]
                            progress(text)
                    elif j.get("type") == "result":
                        if j.get("is_error"):
                            raise Failed(str(j.get("result") or "it did not work out")[:200])
                        text = j.get("result") or text
                        break
        except TimeoutError:
            raise Failed("It took too long.") from None
        except (OSError, ConnectionError):
            raise Failed("The model could not be reached.") from None
        finally:
            stop(process)
        self.log(f"model: {time.monotonic() - began:.1f} s, {len(text)} characters")
        if not text.strip():
            raise Failed("The model could not be reached. Is `claude` signed in?")
        return text


def stop(process):
    if process.stdin:
        process.stdin.close()
    try:
        process.terminate()
    except ProcessLookupError:
        pass
