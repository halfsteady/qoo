#!/usr/bin/env python3
"""A scripted cursor that works alongside you.

Creates its own cursor, opens a terminal from its own launcher and types into
it for a while.
Whatever you do with your cursor in the meantime, neither of you can take the
other's focus. This is the same control socket an AI agent would use.

    ./dev agent [seconds]
"""
import importlib.machinery
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("qooctl", os.path.join(HERE, "..", "tools", "qooctl"))
qooctl = importlib.util.module_from_spec(importlib.util.spec_from_loader("qooctl", loader))
loader.exec_module(qooctl)

LINES = [
    "echo 'hello, I am a second cursor'",
    "echo 'I have my own pointer and my own keyboard focus'",
    "echo 'click anywhere you like: my typing stays in this window'",
    "ls /",
    "date",
    "echo 'and your typing never lands here unless you click here too'",
]


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    q = qooctl.Qoo()

    def cmd(*words, text=None):
        reply = q.cmd(*words, text=text)
        if not reply.get("ok"):
            sys.exit(f"{words}: {reply}")
        return reply

    cursor = cmd("cursor-new", "agent")["cursor"]["id"]
    try:
        cmd("move", cursor, 1000, 520)
        before = {w["id"] for w in cmd("windows")["windows"]}
        # Open a terminal the way a person would: from the launcher.
        cmd("launcher", cursor, "open")
        for ch in "terminal":
            cmd("type", cursor, text=ch)
            time.sleep(0.07)
        time.sleep(0.5)
        cmd("key", cursor, "Return")
        window = None
        for _ in range(100):
            new = [w for w in cmd("windows")["windows"] if w["id"] not in before]
            if new:
                window = new[0]
                break
            time.sleep(0.05)
        if not window:
            sys.exit("the agent's terminal never appeared")
        time.sleep(0.6)

        deadline = time.time() + seconds
        i = 0
        while time.time() < deadline:
            # Wander a little, the way a person's hand does.
            content = window["content"]
            cmd("move", cursor, content["x"] + 60 + (i * 53) % max(content["width"] - 120, 1),
                content["y"] + 60 + (i * 31) % max(content["height"] - 120, 1))
            for ch in LINES[i % len(LINES)]:
                cmd("type", cursor, text=ch)
                time.sleep(0.045)
            cmd("key", cursor, "Return")
            time.sleep(1.2)
            i += 1
        cmd("type", cursor, text="exit\n")
        time.sleep(0.3)
    finally:
        q.cmd("cursor-remove", cursor)


if __name__ == "__main__":
    main()
