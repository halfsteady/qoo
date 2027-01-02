"""What there is on disk.

    on/ID/        a widget on a desktop: widget.jsx, about.json, data.json, versions/N.jsx
                  (home.json for about.json: it is on a desktop of somebody's own)
    gone/ID/      one that was taken away (for a week, in case it was not meant)
    mine/NAME/    one that was saved, to be added again: widget.jsx, about.json, preview.png
    making.json   what makes them, and how; key: the API key for that, if there is one
    history.jsonl what was asked for, see history.py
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


def about_file(dir):
    """What is said of a widget is there. On a desktop of somebody's own it is under a name that an
    older one of us passes over: that knows of no such desktops, and would have the widget on the
    screen in front, for everybody."""
    own = os.path.join(dir, "home.json")
    return own if os.path.exists(own) else os.path.join(dir, "about.json")


def own(id):
    """Is it on a desktop of somebody's own, or was it when it was taken away?"""
    return any(os.path.exists(os.path.join(home(), at, id, "home.json")) for at in ("on", "gone"))


class Kept:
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
        m = meta(source)
        self.about["name"] = m.get("name", self.about.get("name", "Widget"))
        self.about["icon"] = m.get("icon", "square")
        self.save()
        return n

    def remove(self):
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
        return cls(id)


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
                              "icon": about.get("icon", "square"), "at": times[id] // 10**9})
                if len(found) == 12:
                    break
            elif not about or about.get("version") != 0:
                # A cancelled creation has version zero. Retry unreadable entries.
                complete = False
        return found, complete


def expire_removed():
    gone = os.path.join(home(), "gone")
    before = time.time() - 7 * 86400
    expired = []
    try:
        ids = os.listdir(gone)
    except OSError:
        return []
    for id in ids:
        path = os.path.join(gone, id)
        try:
            if os.stat(path).st_mtime < before:
                shutil.rmtree(path)
                expired.append(id)
        except OSError:
            pass # (another time)
    return expired


def all_kept():
    try:
        ids = sorted(os.listdir(os.path.join(home(), "on")))
    except OSError:
        ids = []
    expire_removed()
    return [Kept(id) for id in ids if os.path.exists(about_file(os.path.join(home(), "on", id)))]


# What most people want first, first.
ORDER = ("clock", "todo", "draw", "nightwatch", "pairs", "minefield", "wordsearch", "textpad", "note", "html", "shapes", "weather", "calendar", "news", "board", "focus", "system", "poll", "people",
         "hackernews", "links", "countdown", "habits", "world", "picture", "score", "moon", "onthisday", "rates", "coins", "repo")


def library(built_in):
    """[{id, name, about, icon, size, mine, file}]: ours, and what was saved here."""
    found = []
    for name in sorted(os.listdir(built_in), key=lambda n: (ORDER.index(n[:-4]) if n[:-4] in ORDER else 99, n)) if os.path.isdir(built_in) else []:
        if name.endswith(".jsx"):
            path = os.path.join(built_in, name)
            found.append({"id": name[:-4], "mine": False, "file": path, **meta(read(path) or "")})
    mine = os.path.join(home(), "mine")
    for name in sorted(os.listdir(mine)) if os.path.isdir(mine) else []:
        source = read(os.path.join(mine, name, "widget.jsx"))
        if source:
            about = read_json(os.path.join(mine, name, "about.json"), {})
            found.append({"id": "mine/" + name, "mine": True, "file": os.path.join(mine, name, "widget.jsx"),
                          "settings": about.get("settings", {}), "hosts": about.get("hosts", []), "home": about.get("home", []), "agreed": about.get("agreed", []),
                          "qoo": about.get("qoo"), "shared": bool(about.get("shared")), "told": bool(about.get("told")), **meta(source)})
    return found


def save_mine(source, about):
    """Kept to be added again: what it is and how it was set, and nothing that was put in it."""
    name = meta(source).get("name", "Widget")
    at, n = slug(name), 2
    while os.path.exists(os.path.join(home(), "mine", at)) and read(os.path.join(home(), "mine", at, "widget.jsx")) != source:
        at, n = f"{slug(name)}-{n}", n + 1
    folder = os.path.join(home(), "mine", at)
    write(os.path.join(folder, "widget.jsx"), source)
    write(os.path.join(folder, "about.json"), json.dumps({**{k: about[k] for k in ("settings", "hosts", "home", "agreed", "qoo", "shared", "told", "link") if about.get(k)}, "saved": int(time.time())}))
    return "mine/" + at
