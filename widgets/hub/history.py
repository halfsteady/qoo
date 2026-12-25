"""What was asked for and what became of it, for whoever may see the settings: a line for each
in a file, and more lines with the same number for what is known later."""
import json
import os
import time

from . import library

MOST = 1000 # that are kept


class History:
    def __init__(self, log=lambda *a: None):
        self.log = log
        self.path = os.path.join(library.home(), "history.jsonl")
        self.all, lines, used = {}, 0, 0
        for line in (library.read(self.path) or "").splitlines():
            lines += 1
            try:
                said = json.loads(line)
                used = max(used, int(said.pop("used", 0)))
                self.all.setdefault(int(said.pop("n")), {}).update(said)
            except (ValueError, KeyError, TypeError, AttributeError):
                pass # (the last one before the power went)
        for said in self.all.values(): # (that ended with what was making it)
            if said.get("end") == "making":
                said["end"] = "stopped"
        self.next = max(self.all, default=used) + 1
        if lines > 4 * MOST:
            self.all = dict(sorted(self.all.items())[-MOST:])
            library.write(self.path, "".join(json.dumps({"n": n, **said}) + "\n" for n, said in self.all.items()), 0o600)

    def put(self, n, said):
        self.all.setdefault(n, {}).update(said)
        while len(self.all) > MOST:
            self.all.pop(min(self.all))
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a") as f:
                f.write(json.dumps({"n": n, **said}) + "\n")
        except OSError as e: # (it is only told, and not done, that goes missing)
            self.log(f"history: cannot be kept ({e})")

    def add(self, what, **said):
        n, self.next = self.next, self.next + 1
        self.put(n, {"at": int(time.time()), "what": what, **({"own": True} if said.get("id") and library.own(said["id"]) else {}), **{k: v for k, v in said.items() if v is not None}})
        return n

    def more(self, n, **said):
        if n in self.all and any(self.all[n].get(k) != v for k, v in said.items()):
            self.put(n, said)

    def last(self, most=200):
        return [{"n": n, **self.all[n]} for n in sorted(self.all, reverse=True)[:most]]

    def told(self, name):
        """For the list that `name` has open, where others may be looking too: what a widget on a
        desktop of somebody's own is called, and what was asked of it, is only for whoever that was."""
        return [a if not a.get("own") or a.get("who") == name else
                {**{k: v for k, v in a.items() if k not in ("name", "text", "why")}, "name": "A widget of their own", **({"text": "Something for their own desktop"} if "model" in a else {})} for a in self.last()]

    def sums(self):
        """Of all that a model was asked for."""
        asked = [a for a in self.all.values() if a.get("seconds") is not None]
        done = sorted(a["waited"] for a in asked if a.get("waited") and a.get("end") != "failed")
        return {"asked": len(asked), "kept": sum(a.get("end") == "kept" for a in asked), "failed": sum(a.get("end") == "failed" for a in asked),
                "seconds": done[len(done) // 2] if done else None, "cost": round(sum(a.get("cost") or 0 for a in asked), 4),
                "since": min((a["at"] for a in asked), default=None)}

    def clear(self):
        """(A number is never given twice: a widget can still be on trial that knows its own.)"""
        self.all = {}
        library.write(self.path, json.dumps({"used": self.next - 1}) + "\n", 0o600)
