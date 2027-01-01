"""How loud it is, what plays, and how bright: keys, the speaker in the bar, qooctl volume."""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time

from pulse import Device, Pulse
from support import (
    ROOT, Session, wait_for, panel_item, sheet, sheet_row, click_row, press, person, items, lend, refused, middle,
    right_click, no_admin, Own, read, find_shortcuts, shortcut_keys,
)
from cases.apps import Logind
from cases.running import machine

UP, DOWN, MUTE = "XF86AudioRaiseVolume", "XF86AudioLowerVolume", "XF86AudioMute"


@contextlib.contextmanager
def with_sound(s, name, env=None, dbus=False, **there):
    """Another qoo, on a machine that has something to be heard by."""
    pulse = Pulse(s.dir, **there)
    q = Session(name, env={**pulse.env, **(env or {})}, dbus=dbus)
    try:
        q.cmd("move", 1, 400, 300)
        if [d for d in pulse.outputs if d.name != "auto_null"]:
            wait_for(lambda: "sound" in kinds(q), "the speaker in the bar")
        yield q, pulse
        q.alive()
    finally:
        q.close()
        with contextlib.suppress(OSError):
            pulse.close()


def kinds(s, cursor=None):
    return [kind for kind, _ in items(s, cursor)]


def keys_told(s, cursor=1, by=None):
    """Those of the machine's keyboard, as Shortcuts in Apps has them."""
    told = shortcut_keys(find_shortcuts(s, cursor, "shortcuts", by))
    (by or s).cmd("launcher", cursor, "close")
    return {keys for keys in told.values() if "ey" in keys or keys.startswith("Play")}


def sign(s, cursor=None):
    return next(i for i in s.cmd("panel", *([cursor] if cursor else []))["items"] if i["kind"] == "sound")


def showing(s):
    """What is up on the screens: [(which screen, of what, percent, is it off)]."""
    return [(x["output"], x["of"], x["percent"], x["off"]) for x in s.cmd("volume")["showing"]]


def output(s):
    told = s.cmd("volume")["output"]
    return told and (told["volume"], told["muted"])


def tip(s, cursor=1):
    told = next(c for c in s.cmd("tips")["cursors"] if c["id"] == cursor)
    return told["text"].split("\n")[0] if told["showing"] else None


def track(s, row_id, percent, cursor=1):
    """Where that much is, on a slider."""
    at = sheet_row(s, row_id, cursor)["track"]
    return at["x"] + round(at["width"] * percent / 100), at["y"] + at["height"] // 2


def test_volume_keys(s):
    """The keys for it change how loud the machine is, for whoever presses them and whatever
    is open, and say so on that screen. No app hears them."""
    with with_sound(s, "volume-keys", env={"WLR_HEADLESS_OUTPUTS": "2"}) as (q, pulse):
        heard = q.dir + "/heard"
        q.terminal(1, heard)
        q.cmd("key", 1, UP)
        wait_for(lambda: pulse.levels() == [55], "the server to be told")
        assert showing(q) == [("HEADLESS-1", "volume", 55, False)], showing(q)
        q.cmd("key", 1, DOWN)
        q.cmd("key", 1, DOWN)
        assert showing(q) == [("HEADLESS-1", "volume", 45, False)]  # (one, that says something else)
        wait_for(lambda: pulse.outputs[0].level == 45, "it to be softer")
        # From wherever it is to the next multiple of five.
        pulse.change(1, level=43)
        wait_for(lambda: output(q) == (43, False), "what somebody else did")
        q.cmd("key", 1, UP)
        wait_for(lambda: pulse.outputs[0].level == 45, "45")
        pulse.change(1, level=98)
        wait_for(lambda: output(q) == (98, False), "98")
        q.cmd("key", 1, UP)
        q.cmd("key", 1, UP)
        wait_for(lambda: pulse.outputs[0].level == 100, "all there is")
        pulse.change(1, level=130)  # (as some programs can)
        wait_for(lambda: output(q) == (130, False), "130")
        pulse.levels()
        q.cmd("key", 1, UP)
        assert output(q) == (130, False) and pulse.levels() == []
        q.cmd("key", 1, DOWN)
        wait_for(lambda: pulse.outputs[0].level == 125, "125")

        # Mute, and what is said of it. Softer, it stays muted; louder, it is heard again.
        pulse.change(1, level=40)
        wait_for(lambda: output(q) == (40, False), "40")
        q.cmd("key", 1, "shift+" + MUTE)  # (whatever is held with it)
        wait_for(lambda: pulse.outputs[0].muted, "it to be muted")
        assert showing(q) == [("HEADLESS-1", "volume", 40, True)]
        q.cmd("key", 1, DOWN)
        wait_for(lambda: pulse.outputs[0].level == 35, "35")
        assert output(q) == (35, True)
        q.cmd("key", 1, UP)
        wait_for(lambda: (pulse.outputs[0].level, pulse.outputs[0].muted) == (40, False), "it to be heard again")
        q.cmd("key", 1, MUTE)
        q.cmd("key", 1, MUTE)
        assert output(q) == (40, False)
        for _ in range(10):
            q.cmd("key", 1, DOWN)
        wait_for(lambda: pulse.outputs[0].level == 0, "nothing to be heard")

        # A keyboard that a program is, as for somebody who looks at this screen by VNC.
        q.run("wtype", "-k", UP)
        wait_for(lambda: pulse.outputs[0].level == 5, "that keyboard's key")
        q.cmd("volume", 0)

        # Somebody at the other screen: that is where it shows. The first one has gone by itself.
        two = q.new_cursor("Robin")
        q.cmd("move", two, 2000, 300)
        wait_for(lambda: not showing(q), "it to go", timeout=3)
        q.cmd("key", two, UP)
        assert showing(q) == [("HEADLESS-2", "volume", 5, False)], showing(q)
        # With Apps open they are the same keys, and nothing is typed there.
        q.cmd("launcher", two, "open")
        q.cmd("key", two, UP)
        wait_for(lambda: pulse.outputs[0].level == 10, "10")
        assert q.cmd("launcher", two)["launcher"]["query"] == ""
        # It is not a thing to press: a click goes to what is behind it.
        q.type(1, "hello\n")
        wait_for(lambda: read(heard) == "hello\n", "only that to be heard by the app")


def test_volume_key_held(s):
    """A key that is held goes on, at once and evenly, and not a moment longer; and a server
    that is slower than that is told where it is now, not of every step."""
    with with_sound(s, "volume-held", outputs=[Device(1, "speakers", "Speakers", level=0)]) as (q, pulse):
        q.cmd("key", 1, UP, "down")
        wait_for(lambda: pulse.outputs[0].level >= 30, "it to go on", timeout=3)
        q.cmd("key", 1, UP, "up")
        level = output(q)[0]
        time.sleep(0.4)
        assert output(q)[0] == level < 90
        steps = pulse.levels()
        assert steps == list(range(5, level + 5, 5)), (level, steps)
        pulse.hang()
        q.cmd("key", 1, UP, "down")
        time.sleep(1)
        q.cmd("key", 1, UP, "up")
        now = output(q)[0]
        assert now >= level + 25, now  # (what is seen of it is not slow)
        pulse.hang(False)
        wait_for(lambda: pulse.outputs[0].level == now, "it to catch up")
        time.sleep(0.2)
        assert pulse.levels() == [level + 5, now] and output(q) == (now, False)
        # A keyboard that goes with the key down holds it no longer.
        two = q.new_cursor()
        pulse.change(1, level=20)
        wait_for(lambda: output(q) == (20, False), "20")
        q.cmd("key", two, UP, "down")
        q.cmd("cursor-remove", two)
        time.sleep(0.6)
        assert output(q) == (25, False)


def test_volume_balance(s):
    """Louder on one side than on the other, it stays that way."""
    with with_sound(s, "balance") as (q, pulse):
        with pulse.lock:
            pulse.outputs[0].volume = [0x9999, 0x4ccc]
        pulse.change(1)
        wait_for(lambda: output(q) == (60, False), "60")
        q.cmd("key", 1, DOWN)
        q.cmd("key", 1, DOWN)
        wait_for(lambda: pulse.outputs[0].level == 50, "50")
        left, right = pulse.outputs[0].volume
        assert abs(left - 2 * right) < 5, (left, right)
        # Also if somebody else has only just made it so: qoo has been told that it is different,
        # and has asked how, and there is a key before the answer.
        pulse.hang()
        with pulse.lock:
            pulse.outputs[0].volume = [0x2000, 0x8000]
        pulse.change(1)
        wait_for(lambda: pulse.late, "it to ask")
        q.cmd("key", 1, DOWN)
        assert output(q) == (45, False) and len(pulse.late) == 1, (output(q), pulse.late)
        q.cmd("key", 1, DOWN)
        pulse.hang(False)
        wait_for(lambda: pulse.outputs[0].level == 40, "40")
        left, right = pulse.outputs[0].volume
        assert abs(right - 4 * left) < 5, (left, right)
        # Even after the server has reported silence on both sides.
        q.cmd("volume", 0)
        wait_for(lambda: pulse.outputs[0].volume == [0, 0], "silence")
        q.cmd("volume", 40)
        wait_for(lambda: pulse.outputs[0].level == 40, "40 again")
        left, right = pulse.outputs[0].volume
        assert abs(right - 4 * left) < 5, (left, right)


def test_the_speaker_in_the_bar(s):
    """It says how loud it is, whoever changes that, and the wheel over it does. Nobody is asked
    how loud it is while nothing happens."""
    with with_sound(s, "speaker") as (q, pulse):
        placed = sorted((i["x"], i["kind"]) for i in q.cmd("panel")["items"])
        assert [k for _, k in placed][-4:] == ["sound", "running", "bell", "clock"], placed
        assert (sign(q)["level"], sign(q)["muted"]) == (50, False)
        box = sign(q)
        loud = q.screenshot("high")
        pulse.change(1, level=20)
        wait_for(lambda: sign(q)["level"] == 20, "the bar to know")
        low = q.screenshot("low")
        pulse.change(1, muted=True)
        wait_for(lambda: sign(q)["muted"], "the bar to know that it is muted")
        muted = q.screenshot("muted")
        from PIL import Image, ImageChops
        cut = (box["x"], 0, box["x"] + box["width"], 34)
        looks = [Image.open(p).convert("RGB").crop(cut) for p in (loud, low, muted)]
        for a, b in ((0, 1), (0, 2), (1, 2)):
            assert ImageChops.difference(looks[a], looks[b]).getbbox(), "they look the same"
        assert sign(q)["x"] == box["x"]  # (nothing moves by that)
        asked = pulse.asked
        time.sleep(2.5)
        assert pulse.asked == asked

        # The note over it keeps up, and the wheel has it there at once.
        pulse.change(1, level=20, muted=False)
        x, y = middle(box)
        q.cmd("move", 1, x, y)
        wait_for(lambda: tip(q) == "Volume 20%", "the note")
        pulse.change(1, level=30)
        wait_for(lambda: tip(q) == "Volume 30%", "the note to say so")
        q.cmd("scroll", 1, -1)
        assert tip(q) == "Volume 35%"
        q.cmd("scroll", 1, 3)
        wait_for(lambda: pulse.outputs[0].level == 20, "it to be softer")
        assert not showing(q)  # (that is for keys)
        two = q.new_cursor("Robin")
        q.cmd("move", two, x - 40, y)  # (another sign, or a name: not this one)
        q.cmd("scroll", two, -1)
        q.cmd("move", two, x, y)
        q.cmd("scroll", two, -1)
        assert output(q) == (25, False) and tip(q) == tip(q, two) == "Volume 25%"

        # A narrow bar has no room for it. It is in its menu, and on a phone among the desktops.
        q.cmd("sheet", 1, "panel", "HEADLESS-1")
        click_row(q, "sound")
        assert sheet(q)["title"] == "Sound"
        q.cmd("output", "HEADLESS-1", "mode", "720x500")
        wait_for(lambda: "sound" not in kinds(q), "it to fold away")
        q.cmd("sheet", 1, "panel", "HEADLESS-1")
        assert sheet_row(q, "sound")
        q.cmd("sheet", 1, "close")
        q.cmd("output", "HEADLESS-1", "mode", "1600x900")
        for words in ("sound", "volume", "mute", "audio"):
            q.cmd("launcher", 1, "open")
            q.type(1, words)
            assert q.cmd("launcher", 1)["launcher"]["results"][0] == "Sound", words
            q.cmd("key", 1, "Return")
            assert sheet(q)["title"] == "Sound"
            q.cmd("sheet", 1, "close")


def test_no_sound_server(s):
    """qoo is the same without one. If one comes, or goes, or hangs, that is seen; and nothing
    waits for it."""
    q = Session("no-sound", env={"PULSE_SERVER": f"unix:{s.dir}/pulse"})
    pulse = None
    try:
        q.cmd("move", 1, 400, 300)
        assert "sound" not in kinds(q) and output(q) is None
        q.cmd("sheet", 1, "panel", "HEADLESS-1")
        assert "sound" not in [r["id"] for r in sheet(q)["rows"]]
        q.cmd("sheet", 1, "sound")
        assert [r["kind"] for r in sheet(q)["rows"]] == ["text"], sheet(q)
        q.cmd("key", 1, "Escape")
        q.cmd("key", 1, UP)
        assert showing(q) == [("HEADLESS-1", "volume", 0, False)]
        q.screenshot("none")
        reply = q.q.cmd("volume", 50)
        assert not reply["ok"] and "no sound output" in reply["error"], reply
        # One that comes is found by itself; and at once by who wants it.
        pulse = Pulse(s.dir)
        q.cmd("key", 1, MUTE)
        wait_for(lambda: "sound" in kinds(q), "it to be found")
        pulse.close()
        wait_for(lambda: "sound" not in kinds(q), "it to be gone")
        pulse = Pulse(s.dir)
        wait_for(lambda: "sound" in kinds(q), "the next one", timeout=5)
        # What makes no sense is no reason to go down with it, and neither is too much of it.
        for data in (b"\0\0\0\x05\xff\xff\xff\xff" + bytes(12) + b"Lxxxx", b"\x7f" * 64,
                     b"\0\0\0\x0c\xff\xff\xff\xff" + bytes(12) + b"L\0\0\0\x42L\0\0\0\0tx"):
            pulse.garbage(data)
            wait_for(lambda: "sound" not in kinds(q), "it to be given up")
            wait_for(lambda: "sound" in kinds(q), "another try", timeout=8)

        # It hangs: everything else goes on as if nothing were, and after a while it counts as gone.
        pulse.hang()
        began = time.time()
        slowest = 0
        for n in range(60):
            at = time.time()
            q.cmd("key", 1, UP)
            q.cmd("move", 1, 400 + n, 300)
            slowest = max(slowest, time.time() - at)
        assert slowest < 0.5 and output(q) == (100, False), (slowest, output(q))
        wait_for(lambda: "sound" not in kinds(q), "it to count as gone", timeout=9)
        assert time.time() - began > 4
        pulse.hang(False)
        wait_for(lambda: "sound" in kinds(q), "it to be back", timeout=12)
        assert output(q) == (100, False) or output(q) == (55, False), output(q)
        q.alive()
    finally:
        q.close()
        if pulse:
            pulse.close()


def test_sound_devices_come_and_go(s):
    """Headphones that are plugged in are where it comes out now. What records an output is no
    microphone, and a place for sound that goes nowhere is no output."""
    monitor = Device(90, "speakers.monitor", "Monitor of Speakers", monitor_of=1)
    with with_sound(s, "devices", outputs=[Device(5, "auto_null", "Dummy Output")], inputs=[monitor]) as (q, pulse):
        wait_for(lambda: pulse.asked >= 3, "it to have been asked")
        assert "sound" not in kinds(q)
        pulse.plug(Device(1, "speakers", "Built-in Speakers", level=30))
        wait_for(lambda: "sound" in kinds(q), "an output")
        q.cmd("sheet", 1, "sound")
        rows = [r["id"] for r in sheet(q)["rows"]]
        assert rows == ["volume", "volume-mute"], rows
        pulse.plug(Device(2, "headphones", "Headphones", level=70))
        wait_for(lambda: output(q) == (70, False), "the headphones")
        assert sheet_row(q, "output-2")["on"] and not sheet_row(q, "output-1")["on"]
        pulse.plug(Device(7, "mic", "Built-in Microphone", level=80), out=False)
        assert sheet_row(q, "microphone")["percent"] == 80
        q.cmd("key", 1, "XF86AudioMicMute")
        wait_for(lambda: pulse.inputs[1].muted, "the microphone to be off")
        assert showing(q) == [("HEADLESS-1", "microphone", 80, True)] and output(q) == (70, False)
        assert sheet_row(q, "microphone-mute")["on"]
        q.screenshot("microphone-off")
        pulse.unplug(2, use="speakers")
        wait_for(lambda: output(q) == (30, False), "the speakers again")
        rows = [r["id"] for r in sheet(q)["rows"]]
        assert "output-1" not in rows, rows  # (there is nothing to choose)


def test_sound_sheet(s):
    """A click on the speaker: how loud, and by which. With the mouse and with the keys, and for
    two people at once."""
    outputs = [Device(1, "speakers", "Built-in Speakers"), Device(2, "hdmi", "HDMI: a monitor with a long name of its own")]
    with with_sound(s, "sound-sheet", outputs=outputs, inputs=[Device(7, "mic", "Microphone", level=60)]) as (q, pulse):
        two = q.new_cursor("Robin")
        q.cmd("click", 1, *panel_item(q, "sound"))
        told = sheet(q)
        assert told["title"] == "Sound" and sheet_row(q, "volume")["percent"] == 50, told
        q.screenshot("wide")
        q.cmd("sheet", two, "sound")
        # Where it is clicked; and as it is dragged, all the way and beyond.
        q.cmd("click", 1, *track(q, "volume", 20))
        wait_for(lambda: pulse.outputs[0].level == 20, "20")
        assert sheet_row(q, "volume", two)["percent"] == 20
        x, y = track(q, "volume", 20)
        q.cmd("move", 1, x, y)
        q.cmd("button", 1, "left", "down")
        for percent in (30, 60, 80):
            q.cmd("move", 1, *track(q, "volume", percent))
            assert output(q) == (percent, False), (percent, output(q))
        q.cmd("move", 1, x + 900, y + 300)
        assert output(q) == (100, False)
        q.cmd("move", 1, *track(q, "volume", 40))
        q.cmd("button", 1, "left", "up")
        assert output(q) == (40, False) and sheet(q)
        q.cmd("move", 1, *track(q, "volume", 90))
        assert output(q) == (40, False)  # (it has been let go of)
        # Something else changes it, under a hand that holds it too. (After it has been told of
        # the 40: what was asked for here goes there once how loud it is has been answered.)
        wait_for(lambda: pulse.outputs[0].level == 40, "the last of it to be told")
        pulse.change(1, level=65)
        wait_for(lambda: sheet_row(q, "volume")["percent"] == 65, "it to say so")
        # Its picture, and the switch below, mute it.
        row = sheet_row(q, "volume")
        q.cmd("click", 1, row["x"] + 20, row["y"] + row["height"] // 2)
        wait_for(lambda: pulse.outputs[0].muted, "it to be muted")
        assert sheet_row(q, "volume")["value"] == "Muted" and sheet_row(q, "volume-mute", two)["on"]
        q.screenshot("muted")
        click_row(q, "volume-mute", two)
        wait_for(lambda: not pulse.outputs[0].muted, "it to be heard")
        # The wheel over the slider.
        q.cmd("scroll-at", 1, *track(q, "volume", 50), 1)
        assert output(q) == (60, False)

        # The keys: down to a row, left and right along it (and held), Enter.
        q.cmd("sheet", 1, "sound")
        q.cmd("key", 1, "Down")
        assert sheet(q)["rows"][sheet(q)["selected"]]["id"] == "volume"
        q.cmd("key", 1, "Left")
        assert output(q) == (55, False)
        q.cmd("key", 1, "Right", "down")
        wait_for(lambda: output(q)[0] >= 80, "it to go on", timeout=3)
        q.cmd("key", 1, "Right", "up")
        q.cmd("key", 1, "Return")
        assert output(q)[1] is True
        q.cmd("key", 1, "Down")
        q.cmd("key", 1, "Down")
        q.cmd("key", 1, "Down")
        assert sheet(q)["rows"][sheet(q)["selected"]]["id"] == "output-2"
        q.cmd("key", 1, "Return")
        wait_for(lambda: pulse.output == "hdmi", "the other output")
        wait_for(lambda: sheet_row(q, "output-2")["on"] and output(q) == (50, False), "how loud that one is")
        click_row(q, "output-1", two)
        wait_for(lambda: pulse.output == "speakers", "the first one")
        q.cmd("click", 1, *track(q, "microphone", 30))
        wait_for(lambda: pulse.inputs[0].level == 30, "the microphone")
        q.cmd("key", 1, "Escape")
        assert not sheet(q) and sheet(q, two)

        # On a phone, that an admin has: the same, with a finger. A swipe up along it is only that.
        alex = Own(q, "Alex", "390x700@2")
        q.cmd("person", alex.who, "admin", "on")
        alex.cmd("click", *alex.item("desktops", 1))
        click_row(q, "sound", alex.cursor)
        told = sheet(q, alex.cursor)
        assert told["title"] == "Sound" and told["x"] >= 0 and told["x"] + told["width"] <= 390, told
        from run import OUT
        alex.picture().save(os.path.join(OUT, "sound-sheet-phone.png"))
        before = output(q)
        x, y = track(q, "volume", 20, alex.cursor)
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")
        alex.cmd("move", x + 3, y - 40)
        alex.cmd("move", x + 60, y - 60)
        alex.cmd("button", "left", "up")
        assert output(q) == before and sheet(q, alex.cursor)
        alex.cmd("move", x, y)
        alex.cmd("button", "left", "down")
        alex.cmd("move", *track(q, "volume", 75, alex.cursor))
        alex.cmd("button", "left", "up")
        assert output(q)[0] == 75

        # The first 40 points mute, including where the slider used to catch a tap.
        for size in ("390x700@2", "820x1114@2+touch"):
            q.cmd("audience", alex.id, "size", size)
            row = sheet_row(q, "volume", alex.cursor)
            x, y = row["x"], middle(row)[1]
            assert row["height"] >= 40
            muted = not row["off"]
            alex.cmd("click", x + 39, y)
            assert output(q) == (75, muted), (size, row, output(q))
            alex.cmd("click", x + 40, y)
            assert output(q) == (0, muted), (size, row, output(q))
            alex.cmd("click", *track(q, "volume", 75, alex.cursor))
            assert output(q) == (75, False), (size, row, output(q))


def test_who_may_change_the_sound(s):
    """Whoever is at the machine, admin or not, and admins elsewhere. Not who is elsewhere and is
    none, who does not hear it; and no program with a lent cursor, by whatever way."""
    with with_sound(s, "sound-may") as (q, pulse):
        alex, share_agent = Own(q, "Alex", "1200x760"), lend(q, "helper")
        share, agent = share_agent
        lent = share["cursor"]
        x, y = panel_item(q, "sound")
        for key in (UP, DOWN, MUTE, "XF86AudioMicMute"):
            agent.raw(f"key {lent} {key}")
        agent.raw(f"move {lent} {x} {y}")
        agent.raw(f"scroll {lent} -2")
        agent.raw(f"click {lent} {x} {y}")
        assert not sheet(q, lent) and not showing(q)
        for line in ("volume", "volume 20", "mute on", "media next", f"sheet {lent} sound"):
            assert refused(agent.raw(line)), line
        q.cmd("sheet", lent, "sound")
        assert not sheet(q, lent)
        # What was a person's and is on loan: the keys of whoever sits there are still theirs.
        q.cmd("person", alex.who, "admin", "off")
        assert "sound" not in kinds(q, alex.cursor)
        alex.cmd("click", *alex.item("bell"))
        alex.cmd("sheet", "sound")
        assert (sheet(q, alex.cursor) or {}).get("title") != "Sound"
        q.cmd("sheet", alex.cursor, "close")
        alex.cmd("launcher", "open")
        q.type(alex.cursor, "sound")
        assert "Sound" not in q.cmd("launcher", alex.cursor)["launcher"]["results"]
        alex.cmd("launcher", "close")
        alex.cmd("key", UP)
        assert output(q) == (50, False) and pulse.said == []
        q.cmd("person", alex.who, "admin", "on")
        wait_for(lambda: "sound" in kinds(q, alex.cursor), "it in an admin's bar")
        alex.cmd("click", *alex.item("sound"))
        assert sheet(q, alex.cursor)["title"] == "Sound"
        # Somebody at the machine who is no admin.
        two = q.new_cursor("Robin")
        no_admin(q, two)
        q.cmd("key", two, DOWN)
        wait_for(lambda: pulse.outputs[0].level == 45, "Robin's key")
        q.cmd("click", two, x, y)
        q.cmd("click", two, *track(q, "volume", 80, two))
        wait_for(lambda: pulse.outputs[0].level == 80, "Robin's sheet")


def test_volume_when_locked(s):
    """On the lock screen: louder, softer and mute, and the display is over it. What plays and the
    microphone stay as they are, and none of these keys is a letter of the password."""
    with with_sound(s, "sound-locked", env={"QOO_LOCK_PASSWORD": "sesame"},
                    inputs=[Device(7, "mic", "Microphone")]) as (q, pulse):
        q.cmd("sheet", 1, "sound")
        q.cmd("lock")
        assert not sheet(q)
        q.type(1, "ses")
        before = q.screenshot("before")
        q.cmd("key", 1, UP)
        assert showing(q) == [("HEADLESS-1", "volume", 55, False)]
        shown = q.screenshot("louder")
        from PIL import Image, ImageChops
        box = ImageChops.difference(Image.open(before).convert("RGB"), Image.open(shown).convert("RGB")).getbbox()
        assert box and box[2] - box[0] > 280, box
        q.cmd("key", 1, MUTE)
        wait_for(lambda: pulse.outputs[0].muted, "it to be muted")
        q.cmd("key", 1, "XF86AudioMicMute")
        q.cmd("key", 1, "XF86AudioPlay")
        time.sleep(0.2)
        assert not pulse.inputs[0].muted and q.cmd("locked")["entered"] == 3
        q.type(1, "ame\n")
        wait_for(lambda: not q.cmd("locked")["locked"], "it to be open")


class Player:
    """Something that plays, on the session's bus (tests/player.c)."""
    built = None

    def __init__(self, s, name, **about):
        if not Player.built or not os.path.exists(Player.built):
            Player.built = os.path.join(s.dir, "..", f"qoo-player-{os.getpid()}")
            flags = subprocess.run(["pkg-config", "--cflags", "--libs", "libsystemd"], capture_output=True, text=True,
                                   check=True).stdout.split()
            subprocess.run(["cc", "-Wall", "-D_GNU_SOURCE", "-o", Player.built,
                            os.path.join(ROOT, "tests", "player.c"), *flags], check=True)
        self.file = os.path.join(s.dir, name)
        self.proc = subprocess.Popen([Player.built, name, s.dir], env=s.env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True)
        assert self.proc.stdout.readline() == "ready\n"
        s.helpers.append(self.proc)
        self.say(**about)

    def say(self, **about):
        for what, how in about.items():
            self.proc.stdin.write(f"{what} {how}\n")
        self.proc.stdin.flush()

    def asked(self):
        out = read(self.file).split()
        if out:
            os.unlink(self.file)
        return out


def players(s):
    return [(p["name"], p["title"], p["playing"]) for p in s.cmd("volume")["players"]]


def test_what_is_playing(s):
    """The keys for it go to what is playing, or did last. The sheet says what that is, and has
    the same to press. With nothing that plays they are an app's."""
    with with_sound(s, "playing", dbus=True, inputs=[Device(9, "mic", "Microphone")]) as (q, pulse):
        q.cmd("key", 1, "XF86AudioPlay")
        assert not q.q.cmd("media", "next")["ok"]
        music = Player(q, "music", title="A song", artist="Somebody", status="Playing")
        wait_for(lambda: players(q) == [("music", "A song", True)], "what plays")
        for key, does in (("Play", "PlayPause"), ("Pause", "Pause"), ("Next", "Next"), ("Prev", "Previous"),
                          ("Stop", "Stop")):
            q.cmd("key", 1, "XF86Audio" + key)
            wait_for(lambda: music.asked() == [does], does)
        # The one that began last; then the one that is still playing; then the one that stopped last.
        film = Player(q, "film", title="A film", status="Playing")
        wait_for(lambda: [p[0] for p in players(q)] == ["film", "music"], "both")
        q.cmd("key", 1, "XF86AudioPlay")
        wait_for(lambda: film.asked() == ["PlayPause"], "the film")
        assert keys_told(q) == {"Volume keys", "Mute key", "Microphone key", "Play / Next / Previous"}
        share, agent = lend(q, "helper")
        assert not keys_told(q, share["cursor"], agent)
        film.say(status="Paused")
        wait_for(lambda: [p[0] for p in players(q)] == ["music", "film"], "the music first")
        q.cmd("media", "play-pause")
        wait_for(lambda: music.asked() == ["PlayPause"], "the music")
        music.say(status="Paused")
        wait_for(lambda: not players(q)[0][2] and players(q)[0][0] == "music", "neither to play")
        q.cmd("key", 1, "XF86AudioPlay")
        wait_for(lambda: music.asked() == ["PlayPause"], "the music again")
        assert not film.asked()

        # In the sheet, each with its buttons; what one cannot do is none.
        music.say(status="Playing", title="Another song", next="no")
        q.cmd("sheet", 1, "sound")
        rows = lambda: {r["label"]: r for r in sheet(q)["rows"] if r["id"].startswith("player-")}
        wait_for(lambda: "Another song" in rows() and not rows()["Another song"]["cells"][2]["enabled"], "the song")
        row = rows()["Another song"]
        assert row["value"] == "Somebody · music" and [c["name"] for c in row["cells"]] == \
            ["Previous", "Pause", "Next"] and rows()["A film"]["cells"][1]["name"] == "Play", row
        q.screenshot("sheet")
        for button in ("Previous", "Pause"):
            press(q, row["id"], button)
            wait_for(lambda: music.asked() == [button], button)
        press(q, row["id"], "Next")
        for button in ("Next", "Play"):
            press(q, rows()["A film"]["id"], button)
            wait_for(lambda: film.asked() == [button], button)
        assert not music.asked()
        # They go, and qoo's own notifications are on the same bus as before.
        film.proc.terminate()
        wait_for(lambda: list(rows()) == ["Another song"], "the film to go")
        music.proc.terminate()
        wait_for(lambda: not rows(), "the music to go")
        q.run("notify-send", "Hello")
        wait_for(lambda: [n["summary"] for n in q.notifications()] == ["Hello"], "a notification")


def test_what_plays_is_theirs(s):
    """What plays in somebody's own window is for them to read. Others hear it, and can stop it."""
    with with_sound(s, "private", dbus=True) as (q, pulse):
        alex = Own(q, "Alex", "1200x760", home=True)
        two = q.new_cursor("Robin")
        no_admin(q, two)
        Player(q, "film", title="A secret film", status="Playing")
        wait_for(lambda: players(q) == [("film", "A secret film", True)], "it to play")
        q.cmd("sheet", two, "sound")
        text = json.dumps(sheet(q, two))
        assert "secret" not in text and "Something" in text and "Pause" in text, text
        q.cmd("sheet", 1, "sound")
        assert "secret" in json.dumps(sheet(q, 1))  # (an admin's to know, as what runs here is)
        # What Robin has started is Robin's. In a window it is for whoever may see that.
        plays = lambda name, title: f"(echo status Playing; echo title {title}; sleep 600) | {Player.built} {name} {q.dir}"
        q.cmd("spawn", two, text=plays("radio", "Robins own radio"))
        wait_for(lambda: "Robins own radio" in json.dumps(sheet(q, two)), "Robin's own")
        w = q.spawn_window(1, f"foot -T Music -e sh -c '{plays('band', 'A big band')}'")["id"]
        wait_for(lambda: "A big band" in json.dumps(sheet(q, two)), "what is in a window that is open to all")
        q.cmd("person", person(q, two), "window", w, "nothing")
        q.cmd("sheet", two, "sound")
        text = json.dumps(sheet(q, two))
        assert "big band" not in text and "Robins own radio" in text and "secret" not in text, text


def test_media_without_the_notifications(s):
    """Another program may be the one that shows notifications. What plays is heard of all the same."""
    env = {"DBUS_SESSION_BUS_ADDRESS": f"unix:path={s.runtime}/bus"}  # (where that is this session's qoo)
    q = Session("second-qoo", env=env)
    try:
        assert not q.q.cmd("media", "play")["ok"]
        q.env["DBUS_SESSION_BUS_ADDRESS"] = env["DBUS_SESSION_BUS_ADDRESS"]
        Player(q, "music", title="A song", status="Playing")
        wait_for(lambda: players(q) == [("music", "A song", True)], "what plays")
        s.run("notify-send", "Hello")
        wait_for(lambda: s.notifications(), "it to be the first one's")
        assert not q.notifications()
    finally:
        q.close()


test_media_without_the_notifications.dbus = True


def light(root, name, now, most, kind):
    folder = f"{root}/sys/class/backlight/{name}"
    os.makedirs(folder, exist_ok=True)
    for what, value in (("brightness", now), ("max_brightness", most), ("type", kind)):
        with open(f"{folder}/{what}", "w") as f:
            f.write(f"{value}\n")


def test_brightness_keys(s):
    """The keys for how bright the screen is have logind do it, where there is a screen that can;
    it never goes dark. Where there is none they do nothing, and no program does it."""
    logind = Logind(SetBrightness="yes")
    root = logind.dir + "/machine"
    machine(root)
    light(root, "gpu0", 7, 1000, "raw")
    light(root, "panel", 60, 120, "firmware")
    q = Session("brightness", env={"QOO_TEST_POWER": logind.address, "QOO_MACHINE_ROOT": root})
    up, down = "XF86MonBrightnessUp", "XF86MonBrightnessDown"
    now = lambda: int(read(f"{root}/sys/class/backlight/panel/brightness"))
    try:
        q.cmd("move", 1, 400, 300)
        q.cmd("key", 1, up)
        wait_for(lambda: logind.asked() == ["SetBrightness backlight panel 66"], "logind to be asked")
        assert showing(q) == [("HEADLESS-1", "brightness", 55, False)]
        q.screenshot("brighter")
        assert keys_told(q) == {"Brightness keys"}
        q.cmd("key", 1, down, "down")
        wait_for(lambda: now() == 1, "it to be as dark as it gets", timeout=5)
        q.cmd("key", 1, down, "up")
        assert showing(q) == [("HEADLESS-1", "brightness", 1, False)]
        q.cmd("key", 1, up)
        wait_for(lambda: now() == 6, "one step up from there")
        share, agent = lend(q, "helper")
        agent.raw(f"key {share['cursor']} {up}")
        time.sleep(0.3)
        assert now() == 6
        # One with few steps takes each of them.
        light(root, "panel", 3, 7, "firmware")
        for want in (4, 5, 6, 7, 7):
            q.cmd("key", 1, up)
            wait_for(lambda: now() == want, f"{want} of 7")
        logind.say(SetBrightness="no")
        q.cmd("key", 1, down)
        q.cmd("key", 1, down)
        time.sleep(0.2)
        assert now() == 7
        shutil.rmtree(f"{root}/sys/class/backlight")
        wait_for(lambda: not showing(q), "the display to go")
        q.cmd("key", 1, up)
        assert not showing(q) and not keys_told(q)
        q.alive()
    finally:
        q.close()
        logind.close()


def test_qooctl_volume(s):
    """The same for scripts."""
    with with_sound(s, "qooctl-volume", inputs=[Device(7, "mic", "Microphone")],
                    outputs=[Device(0, "speakers", "Speakers"), Device(2, "hdmi", "HDMI")]) as (q, pulse):
        tool = [sys.executable, os.path.join(ROOT, "tools", "qooctl")]
        qooctl = lambda *words: subprocess.run([*tool, *words], capture_output=True, text=True, env=q.env)
        told = json.loads(qooctl("volume").stdout)
        assert told["output"] == {"volume": 50, "muted": False} and told["microphone"]["volume"] == 50, told
        assert [(d["label"], d["used"]) for d in told["outputs"]] == [("Speakers", True), ("HDMI", False)], told
        for word, level in (("30", 30), ("+15", 45), ("-5", 40), ("70%", 70), ("+50", 100), ("-100", 0), ("0", 0),
                            ("25", 25)):
            assert json.loads(qooctl("volume", word).stdout)["output"]["volume"] == level, word
        wait_for(lambda: pulse.outputs[0].level == 25, "the server to be told")
        for word, muted in (("on", True), ("on", True), ("toggle", False), ("toggle", True), ("off", False)):
            assert json.loads(qooctl("mute", word).stdout)["output"]["muted"] is muted, word
        qooctl("volume", "mic", "10")
        qooctl("mute", "mic", "on")
        wait_for(lambda: (pulse.inputs[0].level, pulse.inputs[0].muted) == (10, True), "the microphone")
        qooctl("volume", "output", "hdmi")
        wait_for(lambda: pulse.output == "hdmi", "the other output, by its name")
        qooctl("volume", "output", "0")
        wait_for(lambda: pulse.output == "speakers", "the first one, by its number")
        assert not showing(q)  # (nobody pressed a key)
        for words in (("volume", "loud"), ("volume", "150"), ("volume", ""), ("mute",), ("mute", "maybe"),
                      ("volume", "output", "9"), ("media", "sing"), ("media", "next")):
            reply = qooctl(*words)
            assert (reply.returncode != 0) == (words != ("volume", "")), (words, reply)
