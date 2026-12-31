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
# Where `claude` is once it is installed, by one way or another, if it is not in the PATH that qoo was started with.
PLACES = ("~/.local/bin", "~/.claude/local", "~/.npm-global/bin", "/usr/local/bin")
REMEMBERED = 900 # seconds, that it was not let in: then that may be tried once more
UNREACHED = "The model could not be reached. Check the internet connection, then try again."
STOPPED = "Claude Code stopped before it said anything. An admin can run “claude” in a terminal in qoo to see why."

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
    """What went wrong, for whoever waits for a widget (and `detail` for the log). It may well come
    right the next time."""

    def __init__(self, why, detail=""):
        super().__init__(why)
        self.detail = detail


class Unset(Failed):
    """...and this does not, however often it is asked: something has to be set up first (see `told`)."""


def plainly(reason, status=None, kind=None):
    """What `claude` said of what went wrong, so that somebody who only wanted a widget knows what to do.
    (`status`: what the API answered; `kind`: the word that `claude` has for it.)"""
    if re.search(r"connection (error|closed|reset)|can.t reach|unable to connect|fetch failed|internet or dns|\bE(NOTFOUND|AI_AGAIN|CONN\w+|TIMEDOUT)\b", reason, re.I):
        return UNREACHED
    if kind == "billing_error" or re.search(r"credit balance|usage credits", reason, re.I):
        return "The account that makes widgets has no credit left. An admin can see to that."
    if kind == "rate_limit" or status == 429 or re.search(r"hit your .*limit", reason, re.I):
        resets = re.search(r"\bresets?\s+(?:at\s+)?([^·\n]{2,50})", reason)
        return "The account that makes widgets is at its limit. " + (f"It resets {resets.group(1).strip()}." if resets else "Try again later.")
    if kind == "model_not_found" or status == 404 or "selected model" in reason:
        return "The model that is chosen in the settings of Widgets is not there for this account. An admin can choose another."
    if kind == "max_output_tokens":
        return "That became too long to write in one go. Ask for something smaller."
    if kind in ("overloaded", "server_error") or (status or 0) >= 500 or "overloaded" in reason.lower():
        return "The model is very busy just now. Try again in a moment."
    said = re.search(r'"message":\s*("(?:[^"\\]|\\.)*")', reason) # (there can be a whole answer of the API in it)
    said = json.loads(said.group(1), strict=False) if said else re.sub(r"^API Error:\s*(\d+\s*)?", "", reason)
    return f"The model could not do that: {said[:200]}" if said.strip() else "The model could not do that. Try again."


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
        raise Failed("The model answered without changing anything. Try again, or say it another way.")
    for old, new in blocks:
        if source.count(old) == 1:
            source = source.replace(old, new)
            continue
        # The same but for the spaces around each line: that is what it meant.
        lines, wanted = source.split("\n"), [line.strip() for line in old.strip("\n").split("\n")]
        places = [i for i in range(len(lines) - len(wanted) + 1) if [line.strip() for line in lines[i:i + len(wanted)]] == wanted]
        if len(places) != 1:
            raise Failed("The model’s change does not fit this widget. Try again.", f"{len(places)} places for {old[:200]!r}")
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
        self.program = os.environ.get("QOO_WIDGETS_MAKER") # None: `claude`, wherever that is
        self.ready = None
        self.starting = False
        self.turn = 0 # how often something else was set
        self.since = 0
        self.dir = None
        self.before = [] # what is put before the program (see lid in hub.py)
        self.lacking = None # what is in the way of asking it for anything, as far as is known (see `look`)
        self.changed = lambda: None # (is called when that is something else)
        self.signed = None # what `claude` last said of its sign-in: {signed, how, plan}
        self.looked = self.looking = None # when that was; and one that is under way
        self.refused = None # it was asked and not let in: (a word for that, how things were, when)

    def found(self):
        """Where the program is now: it can be installed while this runs."""
        return shutil.which(self.program or "claude", path=os.pathsep.join([os.environ.get("PATH", os.defpath), *map(os.path.expanduser, PLACES)]))

    def there(self):
        return bool(self.found())

    # can it be asked at all? (Before anybody writes down what they want.)

    async def look(self, fresh=False, patience=2):
        """What is in the way, as a word for it (see `told`), or None. This asks the model nothing: only
        whether the program is there and what that says of its sign-in, which takes it a tenth of a
        second. That a sign-in does not hold any more only shows when something is asked (see `refuse`).
        It is looked at when somebody is about to ask, and not all the time."""
        if fresh or self.looked is None or time.monotonic() - self.looked > (2 if self.lacking else 60):
            self.looking = self.looking or asyncio.ensure_future(self.look_now(fresh))
            await asyncio.wait({self.looking}, timeout=patience) # (if it takes longer, `changed` says what came of it)
        return self.lacking

    async def look_now(self, fresh):
        try:
            said = await self.status() if self.there() else None
            if self.refused and self.is_over(said, fresh):
                self.refused = None
            self.conclude(said)
        finally:
            self.looking = None

    def conclude(self, said):
        self.signed = said and {"signed": bool(said.get("loggedIn")), "how": str(said.get("authMethod") or ""), "plan": str(said.get("subscriptionType") or "")}
        self.looked = time.monotonic()
        self.weigh()

    def weigh(self):
        was, self.lacking = self.lacking, ("missing" if not self.there() else "signed-out" if self.account == "claude" and self.signed and not self.signed["signed"]
                                           else self.refused[0] if self.refused else None)
        if self.lacking != was:
            self.changed()

    def standing(self, said):
        """How things are, to tell whether somebody has signed in again since: what `claude` says of that
        (with when it ends), and when it was last written down."""
        if self.account == "key":
            return self.key()
        folder = (said or {}).get("configDirectory") or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
        try:
            at = os.stat(os.path.join(folder, ".credentials.json")).st_mtime_ns
        except (OSError, TypeError):
            at = None
        return self.found(), said, at

    def is_over(self, said, fresh):
        """It was not let in. Is there any reason to think that it would be now?"""
        _, stood, at = self.refused
        if self.account == "claude" and said is None: # (it cannot say: then whoever wants to know is taken at their word)
            return fresh or time.monotonic() - at > REMEMBERED
        return self.standing(said) != stood or time.monotonic() - at > REMEMBERED

    async def refuse(self, turn):
        """It was asked, and not let in. That is remembered, so that nobody has to find it out again."""
        if turn != self.turn:
            return Failed("How widgets are made was changed meanwhile. Try again.")
        said = await self.status()
        self.refused = ("key" if self.account == "key" else "variable" if said and said.get("authMethod") == "api_key" else "refused"), self.standing(said), time.monotonic()
        self.conclude(said)
        return self.unset()

    def unset(self):
        return Unset((self.told("Making widgets", True) or {"text": "It is only just there. Try again."})["text"])

    def told(self, what, admin=None, again=False):
        """What it takes first, for somebody who wants `what` (None: nothing): the text, and what they can do
        about it from there. Only an admin is told how: nobody else can. (`admin` None: it is for whoever
        comes by. `again`: they have just looked, and it is still so.) They do it in qoo, and not on
        "this computer": whoever is on a screen of their own has another one before them."""
        if not self.lacking:
            return None
        there = "Run “claude” in a terminal in qoo and sign in"
        if admin is None:
            text = f"{what} needs Claude Code, which is not ready here."
        elif not admin:
            text = f"{what} is not set up here. An admin can do that."
        elif self.lacking == "missing" and self.program:
            text = f"{what} needs {os.path.basename(self.program)}, which is not there. (QOO_WIDGETS_MAKER names it.)"
        else:
            text = {
                "missing": f"{what} needs Claude Code, which is not installed. Get it from claude.com/claude-code" + (
                    ": the API key for it is here already." if self.account == "key" else ", then run “claude” in a terminal in qoo and sign in."),
                "signed-out": f"{what} needs Claude Code, which is not signed in. {there}, or put an API key in the settings of Widgets.",
                "refused": f"Claude Code is signed in, but that is not accepted any more. {there} again with /login.",
                "key": "The API key in the settings of Widgets is not accepted. Put in another one there, or use the account that is signed in.",
                "variable": "The API key that qoo was started with (ANTHROPIC_API_KEY) is not accepted. Put another one in the settings of Widgets.",
            }[self.lacking]
        return {"text": ("Not yet. " if again else "") + text, "look": self.lacking in ("missing", "signed-out", "refused"), "settings": bool(admin) and self.lacking != "missing",
                "try": self.lacking in ("refused", "key", "variable")}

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
        if "account" in said: # (and with another model it would be let in no more than with this one)
            self.refused = None
        self.weigh()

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

    async def status(self):
        """What `claude` says of its sign-in, in its own words; None if it cannot say."""
        try:
            p = await asyncio.create_subprocess_exec(*self.before, self.found() or "claude", "auth", "status", stdin=asyncio.subprocess.DEVNULL,
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                said = json.loads((await asyncio.wait_for(p.communicate(), 8))[0])
            except asyncio.TimeoutError:
                p.kill()
                return None
            return said if isinstance(said, dict) and "loggedIn" in said else None
        except (OSError, ValueError):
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
        program = self.found()
        if not program:
            self.weigh()
            raise self.unset()
        try:
            return await asyncio.create_subprocess_exec(
                *self.before, program, "-p", "--model", self.model, "--effort", self.effort, "--tools", "",
                "--system-prompt-file", os.path.join(self.dir, "system.md"), "--setting-sources", "", "--strict-mcp-config",
                "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose", cwd=os.path.join(self.dir, "empty"), limit=1 << 24, env=self.environment(),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as e:
            raise Failed(f"Claude Code did not start: {e.strerror}.") from None

    async def warm(self):
        """Somebody is about to ask for something."""
        if self.ready and self.ready.returncode is None:
            self.since = time.monotonic()
            return
        if self.starting or self.lacking or not self.there():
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
        process, self.ready, turn = self.ready, None, self.turn
        if not process or process.returncode is not None:
            process = await self.start()
        began, text, took, heard, kind = time.monotonic(), "", {}, False, None
        try:
            process.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": words}}).encode() + b"\n")
            await process.stdin.drain()
            async with asyncio.timeout(timeout or PATIENCE.get(self.effort, 240)):
                async for line in process.stdout:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    heard = True
                    if j.get("type") == "stream_event":
                        d = j["event"].get("delta", {})
                        if d.get("type") == "text_delta":
                            took.setdefault("first", round(time.monotonic() - began, 1))
                            text += d["text"]
                            progress(text)
                    elif j.get("type") == "assistant":
                        kind = j.get("error") or kind
                    elif j.get("subtype") == "api_retry": # (it goes on trying for minutes; without an answer from there it is the line)
                        if j.get("error_status") is None and j.get("error") in (None, "unknown", "server_error") and (j.get("attempt") or 0) >= 4:
                            raise Failed(UNREACHED)
                    elif j.get("type") == "result":
                        reason, status = str(j.get("result") or ""), j.get("api_error_status")
                        if status == 401 or j.get("is_error") and (kind in ("authentication_failed", "oauth_org_not_allowed") or re.search(r"not logged in|/login\b", reason, re.I)):
                            self.log(f"model: not let in ({status or kind}): {reason[:200]}")
                            raise await self.refuse(turn)
                        if j.get("is_error"):
                            raise Failed(plainly(reason, status, kind), f"{status or kind}: {reason[:300]}")
                        used = j.get("usage") or {}
                        took.update({"in": sum(used.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
                                     "out": used.get("output_tokens") or 0, "cost": round(j.get("total_cost_usd") or 0, 5)})
                        text = j.get("result") or text
                        break
                else:
                    # Streamed fragments are for progress only. Even valid
                    # code may be missing the last part of the answer.
                    raise Failed("The reply was interrupted. Check the internet connection, then try again." if heard else STOPPED)
        except TimeoutError:
            raise Failed("The model took too long. Try again, or ask for something smaller.") from None
        except (OSError, ConnectionError):
            raise Failed(UNREACHED if heard else STOPPED) from None
        finally:
            stop(process)
        self.log(f"model: {time.monotonic() - began:.1f} s, {len(text)} characters")
        if not text.strip():
            raise Failed("The model answered with nothing. Try again.")
        if self.refused and turn == self.turn: # (it was let in)
            self.refused = None
            self.weigh()
        return text, {**took, "seconds": round(time.monotonic() - began, 1)}


def stop(process):
    if process.stdin:
        process.stdin.close()
    try:
        process.terminate()
    except ProcessLookupError:
        pass
