"""What there is on disk.

    on/ID/        a widget on a desktop: widget.jsx, about.json, data.json, versions/N.jsx
                  (home.json for about.json: it is on a desktop of somebody's own)
    gone/ID/      one that was taken away (for a week, in case it was not meant)
    mine/NAME/    one that was saved, to be added again: widget.jsx, about.json
    off/KEY/      one of those that was taken off the list, or replaced (for a week, too)
    making.json   what makes them, and how; key: the API key for that, if there is one
    history.jsonl what was asked for, see history.py

Each widget has a picture.png beside its about.json if it was given one, and there is in that:
    name, icon    as they are shown
    own           {name, about, icon}: what somebody calls it, which goes before what its file says
    picture       {kind: now|own|asked, w, h, at, text}: of picture.png
"""
import json
import os
import re
import secrets
import shutil
import time
import unicodedata


def home():
    return os.environ.get("QOO_WIDGETS_DATA") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "qoo", "widgets")


def write(path, text, mode=0o666):
    """All of it or nothing: it may be the last thing before the power goes."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = f"{path}.{os.getpid()}.new"
    try:
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w" if isinstance(text, str) else "wb") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(new, path)
    except BaseException:
        if os.path.exists(new):
            os.unlink(new)
        raise


def read_json(path, other):
    """What we have written, by name; `other` if it is not that, whatever became of the file."""
    try:
        with open(path) as f:
            said = json.load(f)
        return said if isinstance(said, dict) else other
    except (OSError, ValueError, RecursionError):
        return other


def read(path, most=None):
    """A text; or with `most` whatever it is, if it is no more than that."""
    try:
        with open(path, "rb" if most else "r") as f:
            return f.read() if not most or os.fstat(f.fileno()).st_size <= most else None
    except (OSError, UnicodeDecodeError):
        return None


def unused(path, end, text):
    """A name for this that is not that of something else."""
    n, to = 2, path + end
    while os.path.exists(to) and read(to) != text:
        n, to = n + 1, f"{path}-{n}{end}"
    return to


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "widget"


def plain(words, most=40):
    """What somebody calls something, for a line of ours: short, and nothing in it that cannot be
    seen or that turns around what comes after it."""
    words = "".join(" " if c.isspace() else c for c in str(words) if c.isspace() or c in "\u200c\u200d" or unicodedata.category(c)[0] != "C")
    words = " ".join(words.split())
    return (words if len(words) <= most else words[:most - 1].rstrip() + "…") or "Widget"


def meta(source):
    """The few words a file says of itself, without running it: for a list of many."""
    found = {}
    head = source[:4000]
    for key in ("name", "about", "icon", "accent", "look", "kind"):
        m = re.search(rf"\b{key}:\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", head)
        if m:
            found[key] = plain(re.sub(r"\\(.)", r"\1", m.group(1)[1:-1]), 200 if key == "about" else 40)
    m = re.search(r"\bsize:\s*\[\s*(\d+)\s*,\s*(\d+)", head)
    found["size"] = [int(m.group(1)), int(m.group(2))] if m else [300, 200]
    return found


def free(name, taken):
    """That name, or the next one like it that none of the others has: Notes, Notes 2, Notes 3."""
    taken = {t.casefold() for t in taken}
    if name.casefold() not in taken:
        return name
    m = re.fullmatch(r"(.*\S) (\d{1,4})", name)
    stem, n = (m.group(1), int(m.group(2)) + 1) if m and m.group(1).casefold() in taken else (name, 2)
    while f"{stem[:39 - len(str(n))].rstrip()} {n}".casefold() in taken:
        n += 1
    return f"{stem[:39 - len(str(n))].rstrip()} {n}"


def given(about):
    """What somebody gave it: some of name, about and icon."""
    own = about.get("own")
    return {k: own[k] for k in ("name", "about", "icon") if own.get(k) and isinstance(own[k], str)} if isinstance(own, dict) else {}


def last_asked(about):
    """What it was last asked to be different in, as far as that is how it is now."""
    asks = [a for a in about.get("asks") or [] if 1 < a.get("version", 0) <= (about.get("version") or 0) and a.get("text") and not a["text"].startswith(REPAIR)]
    return plain(asks[-1]["text"], 160) if asks else about.get("last")


REPAIR = "It stopped working:" # (how we begin, when that is what it is asked for)


class Named:
    """What can have a name, a description, an icon and a picture of its own. (`dir`, `about`, and how to `save` that.)"""

    def says(self):
        """What it would be called if nobody had said anything."""
        source = self.source()
        return {"icon": "square", **meta(source)} if source else {"name": "Widget", "icon": "square", **(self.about.get("says") or {k: self.about[k] for k in ("name", "icon") if self.about.get(k)})}

    @property
    def name(self):
        return self.about.get("name") or self.says().get("name") or "Widget" # (an older one of us may not have written it)

    def call(self, **said):
        """A name, an about or an icon of its own; nothing for what it says itself."""
        if not self.about.get("says") and not self.source():
            self.about["says"] = self.says()
        own = {**given(self.about), **{k: str(v or "").strip() and plain(v, {"about": 200}.get(k, 40)) for k, v in said.items()}}
        says = self.says()
        self.about["own"] = {k: v for k, v in own.items() if v and v != says.get(k)}
        self.settle()
        self.save()

    def settle(self):
        """(An older one of us reads only these two.)"""
        called = {"name": self.about.get("name", "Widget"), **self.says(), **given(self.about)}
        self.about["name"], self.about["icon"] = called["name"], called["icon"]

    def picture(self):
        """What there is to say of the picture it was given, if it was given one."""
        p = self.about.get("picture")
        if isinstance(p, dict) and p.get("kind") in ("now", "own", "asked") and all(isinstance(p.get(k), int) and p[k] > 0 for k in ("w", "h", "at")) and os.path.exists(os.path.join(self.dir, "picture.png")):
            return p
        return None

    def give(self, data, **said):
        """A picture of its own; no data: it is shown as it looks."""
        path = os.path.join(self.dir, "picture.png")
        if data:
            write(path, data, 0o600)
            self.about["picture"] = {**said, "at": time.time_ns() // 10**6}
        else:
            self.about.pop("picture", None)
            if os.path.exists(path):
                os.unlink(path)
        self.save()

    def taken_over(self, other):
        """It is a copy of that one: the picture comes along."""
        if picture := other.picture():
            self.give(read(os.path.join(other.dir, "picture.png"), 16 << 20), **picture)


def about_file(dir):
    """What is said of a widget is there. On a desktop of somebody's own it is under a name that an
    older one of us passes over: that knows of no such desktops, and would have the widget on the
    screen in front, for everybody."""
    own = os.path.join(dir, "home.json")
    return own if os.path.exists(own) else os.path.join(dir, "about.json")


def own(id):
    """Is it on a desktop of somebody's own, or was it when it was taken away?"""
    return any(os.path.exists(os.path.join(home(), at, id, "home.json")) for at in ("on", "gone"))


class Kept(Named):
    """One widget on a desktop, as it is on disk."""

    def __init__(self, id, about=None):
        self.id = id
        self.dir = os.path.join(home(), "on", id)
        if about is None:
            about = read_json(about_file(self.dir), {})
        # (An older or a newer one of us may not have written all of these.)
        self.about = {"version": 0, "settings": {}, "hosts": [], "agreed": [], "asks": [], **about}
        self.data = read_json(os.path.join(self.dir, "data.json"), {})

    @classmethod
    def new(cls, about):
        while True:
            id = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
            if not os.path.exists(os.path.join(home(), "on", id)):
                break
        kept = cls(id, {"made": int(time.time()), **about})
        kept.save()
        return kept

    def save(self):
        """(It goes under the other name before that says where it is, and back after it does: so it is
        never there for an older one of us with a place that this does not know.)"""
        own, plain, said = os.path.join(self.dir, "home.json"), os.path.join(self.dir, "about.json"), json.dumps(self.about, indent=1)
        if re.search(r"^home=", self.about.get("kept") or "", re.M):
            if os.path.exists(plain):
                os.replace(plain, own)
            write(own, said, 0o600)
        elif os.path.exists(own):
            write(own, said, 0o600)
            os.replace(own, plain)
        else:
            write(plain, said)

    def save_data(self):
        write(os.path.join(self.dir, "data.json"), json.dumps(self.data))

    def source(self, version=None):
        version = version or self.about.get("version")
        return read(os.path.join(self.dir, "versions", f"{version}.jsx")) if version else None

    def add_version(self, source, ask=None, by=None):
        n = max([int(v[:-4]) for v in os.listdir(os.path.join(self.dir, "versions")) if re.fullmatch(r"\d+\.jsx", v)] or [0]) + 1 \
            if os.path.isdir(os.path.join(self.dir, "versions")) else 1
        write(os.path.join(self.dir, "versions", f"{n}.jsx"), source)
        self.about["version"] = n
        if ask:
            self.about["asks"].append({"version": n, "text": ask, "by": by, "at": int(time.time())})
        self.settle()
        self.save()
        return n

    def remove(self, by=None, name=None):
        """(`by`: the key of whoever took it away. So it is theirs to put back, whatever ends meanwhile. And
        what they are called, for the list of these.)"""
        if (by or name) and os.path.isdir(self.dir):
            self.about.update({k: v for k, v in (("took", by), ("taker", name)) if v})
            self.save()
        gone = os.path.join(home(), "gone")
        os.makedirs(gone, exist_ok=True)
        to = os.path.join(gone, self.id)
        if os.path.isdir(self.dir): # (or it is there already, and stays)
            shutil.rmtree(to, ignore_errors=True)
            os.replace(self.dir, to)
            os.utime(to)

    @classmethod
    def back(cls, id):
        gone = os.path.join(home(), "gone", id)
        if not re.fullmatch(r"[a-z0-9]+", id) or not os.path.isdir(gone):
            return None
        os.makedirs(os.path.join(home(), "on"), exist_ok=True)
        os.replace(gone, os.path.join(home(), "on", id))
        kept = cls(id)
        if [kept.about.pop(k) for k in ("took", "taker") if k in kept.about]:
            kept.save()
        return kept


class Removed:
    """The last twelve removed widgets for one gallery."""

    def __init__(self):
        self.stamp = self.ids = None

    def recent(self, admin, mine):
        folder = os.path.join(home(), "gone")
        try:
            info = os.stat(folder)
        except FileNotFoundError:
            self.stamp = self.ids = None
            return []
        # A removal or a restore moves a directory in or out of gone/.
        # Between changes keep just the IDs, never the names or permissions.
        stamp = (info.st_ino, info.st_mtime_ns, info.st_nlink, admin)
        if self.stamp == stamp:
            found, _ = self._read(folder, self.ids, admin, mine)
            if len(found) == len(self.ids):
                return found
            # A cached entry is no longer visible. Fill its place from older ones.
        found, complete = self._read(folder, os.listdir(folder), admin, mine)
        self.stamp = stamp if complete else None
        self.ids = [w["id"] for w in found]
        return found

    def _read(self, folder, ids, admin, mine):
        complete = True
        times = {}
        for id in ids:
            if not admin and not mine(id):
                continue
            try:
                times[id] = os.stat(os.path.join(folder, id)).st_mtime_ns
            except FileNotFoundError:
                complete = False
        found = []
        for id in sorted(times, key=times.get, reverse=True):
            about = read_json(about_file(os.path.join(folder, id)), None)
            if about and (about.get("version") or about.get("page")):
                found.append({"id": id, "name": about.get("name", "Widget"),
                              "icon": about.get("icon", "square"), "at": times[id] // 10**9,
                              **{k: about.get(k) for k in ("kept", "took", "taker")}})
                if len(found) == 12:
                    break
            elif not about or about.get("version") != 0:
                # A cancelled creation has version zero. Retry unreadable entries.
                complete = False
        return found, complete


def expire_removed():
    before = time.time() - 7 * 86400
    expired = []
    for folder in ("gone", "off"):
        folder = os.path.join(home(), folder)
        try:
            ids = os.listdir(folder)
        except OSError:
            continue
        for id in ids:
            path = os.path.join(folder, id)
            try:
                if os.stat(path).st_mtime < before:
                    shutil.rmtree(path)
                    expired.append(id)
            except OSError:
                pass # (another time)
    return expired


def who_took():
    """{id: key} of those that were taken away by somebody who is known for longer."""
    folder = os.path.join(home(), "gone")
    said = {id: read_json(about_file(os.path.join(folder, id)), {}).get("took") for id in (os.listdir(folder) if os.path.isdir(folder) else ())}
    return {id: key for id, key in said.items() if isinstance(key, str)}


def known_as(was, key, name):
    """Somebody is called something else, or nobody is any more: what was saved and taken away by them is still theirs, or for admins."""
    for w in (*saved(), *saved("off")):
        about, since = json.dumps(w.about), os.stat(w.dir)
        if w.by.get("key") == was:
            w.about["by"] = {"key": key, "name": name} if key else {"name": w.by.get("name")}
        if isinstance(w.about.get("off"), dict) and w.about["off"].get("key") == was:
            w.about["off"] = {k: v for k, v in {**w.about["off"], "key": key}.items() if v}
        if json.dumps(w.about) != about:
            w.save()
            os.utime(w.dir, ns=(since.st_atime_ns, since.st_mtime_ns)) # (that says how long it is kept)
    for id, took in who_took().items():
        if took == was:
            path = about_file(os.path.join(home(), "gone", id))
            since = os.stat(os.path.dirname(path))
            write(path, json.dumps({k: v for k, v in {**read_json(path, {}), "took": key}.items() if k != "took" or v}), 0o600 if path.endswith("home.json") else 0o666)
            os.utime(os.path.dirname(path), ns=(since.st_atime_ns, since.st_mtime_ns))


def all_kept():
    try:
        ids = sorted(os.listdir(os.path.join(home(), "on")))
    except OSError:
        ids = []
    expire_removed()
    return [Kept(id) for id in ids if os.path.exists(about_file(os.path.join(home(), "on", id)))]


# What most people want first, first.
ORDER = ("clock", "todo", "draw", "snakes", "airhockey", "fourinarow", "textpad", "note", "html", "shapes", "weather", "calendar", "news", "board", "focus", "system", "poll", "people",
         "paint", "nightwatch", "chess", "pairs", "ring", "trails", "minefield", "wordsearch", "jigsaw", "dots", "fireflies",
         "hackernews", "links", "countdown", "habits", "world", "picture", "score", "moon", "onthisday", "rates", "coins", "repo")


def library(built_in):
    """[{id, name, about, icon, size, mine, file}]: ours, and what was saved here."""
    found = []
    for name in sorted(os.listdir(built_in), key=lambda n: (ORDER.index(n[:-4]) if n[:-4] in ORDER else 99, n)) if os.path.isdir(built_in) else []:
        if name.endswith(".jsx"):
            path = os.path.join(built_in, name)
            found.append({"id": name[:-4], "mine": False, "file": path, **meta(read(path) or "")})
    return found + [w.told() for w in saved()]


class Saved(Named):
    """One that was saved, to be added again: what it is and how it was set, and nothing that was put in it."""

    def __init__(self, slug, folder="mine"):
        self.slug, self.id, self.dir = slug, f"{folder}/{slug}", os.path.join(home(), folder, slug)
        self.about = read_json(os.path.join(self.dir, "about.json"), {})

    def source(self):
        return read(os.path.join(self.dir, "widget.jsx"))

    def save(self):
        write(os.path.join(self.dir, "about.json"), json.dumps(self.about))

    def called(self):
        return {**self.says(), **given(self.about)}

    @property
    def name(self):
        return self.called()["name"]

    @property
    def by(self):
        """Whose it is: {key, name}, as far as that is known."""
        by = self.about.get("by")
        return by if isinstance(by, dict) else {}

    def told(self):
        about = self.about
        return {"id": self.id, "mine": True, "file": os.path.join(self.dir, "widget.jsx"), "settings": about.get("settings", {}), "hosts": about.get("hosts", []), "home": about.get("home", []),
                "agreed": about.get("agreed", []), "qoo": about.get("qoo"), "shared": bool(about.get("shared")), "told": bool(about.get("told")), **{k: about[k] for k in ("own", "last") if about.get(k)}, **self.called()}

    def off(self, key, why=None, name=None):
        """Off the list; it can be put back for a week. (`key` and `name`: of whoever does that.)"""
        to = os.path.join(home(), "off", f"{self.slug}-{secrets.token_hex(4)}")
        self.about["off"] = {k: v for k, v in (("was", self.slug), ("key", key), ("name", name), ("why", why)) if v}
        self.save()
        os.makedirs(os.path.dirname(to), exist_ok=True)
        os.replace(self.dir, to)
        os.utime(to)
        return os.path.basename(to)

    def back(self):
        """On the list again; under the next free name, if there is another one of that name by now."""
        name = self.name
        slug = place(self.about.get("off", {}).get("was") or name)
        self.about.pop("off", None)
        self.save()
        if (new := free(name, [w.name for w in saved()])) != name:
            self.call(name=new)
        os.makedirs(os.path.join(home(), "mine"), exist_ok=True)
        os.replace(self.dir, os.path.join(home(), "mine", slug))
        return Saved(slug)


def place(name):
    """Where one of that name goes, among those that were saved."""
    at, n = slug(name), 2
    while os.path.exists(os.path.join(home(), "mine", at)):
        at, n = f"{slug(name)}-{n}", n + 1
    return at


def saved(folder="mine"):
    path = os.path.join(home(), folder)
    return [w for w in (Saved(name, folder) for name in (sorted(os.listdir(path)) if os.path.isdir(path) else ())) if w.source()]


def save_mine(kept, name=None, by=None, over=None, key=None, saver=None):
    """(what it is among those now, what the one is under that it took the place of: see `off`). `by`: whose
    it is; `key` of whoever saves it, and what they are called. `over`: the one it takes the place of."""
    source, about, off = kept.source(), kept.about, None
    new = Saved(over.slug if over else place(name or kept.name))
    called = {**given(about), **({"name": plain(name)} if name else {})}
    if over and over.source() == source: # (it is that one: what was said of it there stays)
        called = {**given(over.about), **called}
    elif over:
        off, new.about = over.off(key, "replaced", saver), {}
    new.about = {**{k: about[k] for k in ("settings", "hosts", "home", "agreed", "qoo", "shared", "told", "link") if about.get(k)}, "saved": int(time.time()),
                 **{k: new.about[k] for k in ("picture", "last") if new.about.get(k)}, **({"own": called} if called else {}), **({"by": by} if by else {})}
    if not own(kept.id) and last_asked(about): # (what was asked for on a desktop of somebody's own is for nobody else)
        new.about["last"] = last_asked(about)
    write(os.path.join(new.dir, "widget.jsx"), source)
    new.save()
    new.taken_over(kept)
    return new, off


def dressed(source, about):
    """The file with what somebody called it written into it, for whoever it is given to; as it is, if
    that cannot be done for certain."""
    own = given(about)
    head = re.search(r"\bexport\s+const\s+widget\s*=\s*\{", source)
    if not own or not head:
        return source
    new = source
    for key, value in own.items():
        at = written(new, head.end(), key)
        if at == ():
            return source
        value = json.dumps(value, ensure_ascii=False)
        new = new[:at[0]] + value + new[at[1]:] if at else new[:head.end()] + f"{key}: {value}, " + new[head.end():]
    return new if all(meta(new).get(k) == v for k, v in own.items()) else source


def written(source, at, key):
    """From where to where the text is that `key` has, in the object that begins at `at`. (): it has
    something else. None: it has none."""
    deep, name, its = 0, None, False # (`its`: what comes next is what that key has)
    for m in PIECES.finditer(source, at):
        said = m.group()
        if said.isspace() or said.startswith(("//", "/*")):
            continue
        if its:
            return m.span() if said[0] in "\"'" else ()
        deep += (said in "([{") - (said in ")]}")
        if deep < 0:
            return None
        its = said == ":" and name == key and not deep
        name = said.strip("\"'") if not deep else None
    return None


PIECES = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`|[A-Za-z_$][\w$]*|\s+|.""", re.S)
