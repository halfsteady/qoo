"""From what somebody asks for, in their own words, to a widget.

The words go to a model (the `claude` program, signed in as whoever runs qoo, or with an API
key that was put in the settings), with API.md for how a widget is written. It has no tools: all it can do is answer. What it
answers is only ever run where any widget runs, in its box."""
import asyncio
import json
import os
import re
import shutil
import tempfile
import time

from . import library

# What can be chosen in the settings; any other can be said by its name (`qoo-widgets settings`).
MODELS = [("claude-sonnet-5-6", "Sonnet 5.6"), ("claude-opus-5-6", "Opus 5.6"), ("claude-fable-5-2", "Fable 5.2"), ("claude-haiku-5-5", "Haiku 5.5")]
PATIENCE = {"low": 150, "medium": 240, "high": 420, "xhigh": 600, "max": 900} # seconds, by how much it is to think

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
        said = library.read_json(self.file("making.json"), {})
        self.model = said.get("model") or os.environ.get("QOO_WIDGETS_MODEL", "claude-sonnet-5-6")
        self.effort = said.get("effort") or os.environ.get("QOO_WIDGETS_EFFORT", "low")
        self.account = said.get("account") or "claude" # or "key"
        self.program = os.environ.get("QOO_WIDGETS_MAKER") or shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        self.ready = None
        self.starting = False
        self.turn = 0 # how often something else was set
        self.since = 0
        self.dir = None
        self.before = [] # what is put before the program (see lid in hub.py)

    def there(self):
        return bool(shutil.which(self.program))

    # how it is set

    @staticmethod
    def file(name):
        return os.path.join(library.home(), name)

    def key(self):
        return (library.read(self.file("key")) or "").strip()

    def called(self):
        return dict(MODELS).get(self.model, self.model)

    def settle(self, **said):
        """What is said here holds from the next request on."""
        model, effort, account = said.get("model", self.model), said.get("effort", self.effort), said.get("account", self.account)
        if not re.fullmatch(r"[a-z0-9][a-zA-Z0-9.:@\[\]-]{1,80}", str(model)):
            raise ValueError("that is no name of a model")
        if effort not in PATIENCE:
            raise ValueError("effort is one of " + ", ".join(PATIENCE))
        if account not in ("claude", "key") or account == "key" and not self.key():
            raise ValueError("there is no API key yet")
        library.write(self.file("making.json"), json.dumps({"model": model, "effort": effort, "account": account}))
        self.model, self.effort, self.account = model, effort, account
        self.let_go()

    def set_key(self, key):
        key = str(key).strip()
        if key and not re.fullmatch(r"[\x21-\x7e]{20,400}", key):
            raise ValueError("that does not look like a key")
        if key:
            library.write(self.file("key"), key + "\n", 0o600)
        elif os.path.exists(self.file("key")):
            os.unlink(self.file("key"))
        self.settle(account="key" if key else "claude")

    def let_go(self):
        """The one that is waiting was started as things were; and so was one that is only starting."""
        self.turn += 1
        if self.ready:
            stop(self.ready)
            self.ready = None

    def environment(self):
        return {**os.environ, **({"ANTHROPIC_API_KEY": self.key()} if self.account == "key" and self.key() else {})}

    def describe(self):
        """(Of the key only its end: enough to know which one it is.)"""
        key = self.key()
        return {"model": self.model, "effort": self.effort, "account": self.account, "key": "…" + key[-4:] if key else None,
                "models": [*MODELS, *([(self.model, self.model)] if self.model not in dict(MODELS) else [])], "efforts": list(PATIENCE), "there": self.there()}

    async def signed_in(self):
        """What `claude` says of who it is signed in as: {signed, how, plan}; None if it cannot say."""
        try:
            p = await asyncio.create_subprocess_exec(*self.before, self.program, "auth", "status", stdin=asyncio.subprocess.DEVNULL,
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                said = json.loads((await asyncio.wait_for(p.communicate(), 8))[0])
            except asyncio.TimeoutError:
                p.kill()
                return None
            return {"signed": bool(said.get("loggedIn")), "how": str(said.get("authMethod") or ""), "plan": str(said.get("subscriptionType") or "")}
        except (OSError, ValueError, AttributeError):
            return None

    async def try_out(self):
        """Does it answer, as it is set now, and how soon?"""
        began = time.monotonic()
        await self.ask("This is only a test of the line. Answer with the one word: ready")
        return time.monotonic() - began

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
                "--include-partial-messages", "--verbose", cwd=os.path.join(self.dir, "empty"), limit=1 << 24, env=self.environment(),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as e:
            raise Failed(f"There is no `claude` here to make it ({e.strerror}).") from None

    async def warm(self):
        """Somebody is about to ask for something."""
        if self.ready and self.ready.returncode is None:
            self.since = time.monotonic()
            return
        if self.starting or not self.there():
            return
        self.starting, turn = True, self.turn
        try:
            process = await self.start()
        finally:
            self.starting = False
        if turn != self.turn:
            return stop(process)
        self.ready = process
        self.since = time.monotonic()

        async def cool(process):
            while process is self.ready:
                await asyncio.sleep(20)
                if process is self.ready and time.monotonic() - self.since > 180:
                    self.ready = None
                    stop(process)
        asyncio.ensure_future(cool(self.ready))

    async def ask(self, words, progress=lambda text: None, timeout=None):
        """What it answers, and what that took: {seconds, first, in, out, cost}."""
        process, self.ready = self.ready, None
        if not process or process.returncode is not None:
            process = await self.start()
        began, text, took = time.monotonic(), "", {}
        try:
            process.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": words}}).encode() + b"\n")
            await process.stdin.drain()
            async with asyncio.timeout(timeout or PATIENCE.get(self.effort, 240)):
                async for line in process.stdout:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    if j.get("type") == "stream_event":
                        d = j["event"].get("delta", {})
                        if d.get("type") == "text_delta":
                            took.setdefault("first", round(time.monotonic() - began, 1))
                            text += d["text"]
                            progress(text)
                    elif j.get("type") == "result":
                        if j.get("api_error_status") == 401:
                            if self.account == "key":
                                raise Failed("The API key in the widget settings is not accepted.")
                            raise Failed("Run claude in a terminal on this computer and sign in. Then try again.")
                        if j.get("is_error"):
                            reason = str(j.get("result") or "The model could not finish this request.")
                            if "connection error" in reason.lower():
                                raise Failed("Check your internet connection and try again.")
                            raise Failed(reason[:200])
                        used = j.get("usage") or {}
                        took.update({"in": sum(used.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
                                     "out": used.get("output_tokens") or 0, "cost": round(j.get("total_cost_usd") or 0, 5)})
                        text = j.get("result") or text
                        break
                else:
                    # Streamed fragments are for progress only. Even valid
                    # code may be missing the last part of the answer.
                    raise Failed("The reply was interrupted. Check your connection and try again.")
        except TimeoutError:
            raise Failed("The model took too long. Try again or ask for a smaller change.") from None
        except (OSError, ConnectionError):
            raise Failed("The model could not be reached.") from None
        finally:
            stop(process)
        self.log(f"model: {time.monotonic() - began:.1f} s, {len(text)} characters")
        if not text.strip():
            raise Failed("The model returned an empty reply. Try again.")
        return text, {**took, "seconds": round(time.monotonic() - began, 1)}


def stop(process):
    if process.stdin:
        process.stdin.close()
    try:
        process.terminate()
    except ProcessLookupError:
        pass
