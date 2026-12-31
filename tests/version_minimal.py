"""First minutes after the upgrade, with only the terminal in the bundle."""
from contextlib import ExitStack
from pathlib import Path
import shutil
import subprocess
import time

from support import (Image_open, click_row, find_rows, middle, panel_item, plugged, press,
                     screen_name, sheet, sheet_row, wait_for)


def share(s):
    """The first request a browser makes on the private bus. Without a portal,
    the request never gets as far as qoo's screen chooser."""
    address = s.env["DBUS_SESSION_BUS_ADDRESS"]
    assert address.startswith("unix:path=" + s.runtime + "/")
    name, door = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
    interface = "org.freedesktop.portal.ScreenCast"
    call = ["/usr/bin/gdbus", "call", "--address", address, "--dest", name, "--object-path", door,
            "--method", interface + ".CreateSession", "{}"]
    reply = subprocess.run(call, env=s.env, capture_output=True, text=True, timeout=5)
    assert reply.returncode and ("ServiceUnknown" in reply.stderr or "not provided by any" in reply.stderr), reply
    print("ScreenCast.CreateSession reached the bus. It has no portal.")


def desktop(s):
    s.cmd("move", 1, 400, 300)
    assert "sound" not in [i["kind"] for i in s.cmd("panel")["items"]]
    s.cmd("sheet", 1, "panel", screen_name(s))
    assert "sound" not in [r["id"] for r in sheet(s)["rows"]]
    click_row(s, "settings")
    general = sheet(s)
    assert general["page"] == "general" and "terminal_app" not in [r["id"] for r in general["rows"]], general
    for name in ("terminal", "screenshot"):
        assert sheet_row(s, name)["enabled"]
    mod = sheet_row(s, "mod")["value"].split(",")[0]
    mac = sheet_row(s, "shortcuts")["pick"] == "Mac"
    click_row(s, "look")
    assert sheet(s)["page"] == "appearance"
    mouse = lambda: next(d for d in s.cmd("devices")["devices"] if d["called"].endswith("Desk Mouse"))
    s.cmd("sheet", 1, "settings", "input")
    click_row(s, f"mouse-{mouse()['id']}")
    if not sheet_row(s, "natural")["on"]:
        click_row(s, "natural")
    press(s, "speed", "Fast")
    settings = mouse()["settings"]
    assert settings["natural"] and settings["speed"] == 0.5, settings
    assert "Sound" not in find_rows(s, 1, "sound")["results"]
    s.cmd("sheet", 1, "sound")
    row, = sheet(s)["rows"]
    assert row["kind"] == "text" and "sound" in row["label"], row
    print("Sound:", row["label"])
    s.cmd("key", 1, "Escape")
    reply = s.q.cmd("volume", 50)
    assert not reply["ok"] and "no sound output" in reply["error"], reply

    before = set(s.windows())
    s.cmd("key", 1, "Ctrl+Cmd+Return" if mac else mod + "+Return")
    win, = wait_for(lambda: set(s.windows()) - before, "the bundled terminal")
    assert s.windows()[win]["app_id"] == "foot"
    s.cmd("minimize", win)
    s.cmd("click", 1, *panel_item(s, "running"))
    assert sheet(s)["title"] == "Running" and "Memory" in sheet_row(s, "machine")["value"]
    click_row(s, f"window-{win}")
    assert s.cursors()[1]["focus"] == win and not s.windows()[win]["minimized"]
    s.cmd("close", win)
    wait_for(lambda: win not in s.windows(), "the terminal to close")

    pictures = Path(s.env["HOME"]) / "Pictures"
    assert not pictures.exists() and not shutil.which("xdg-open", path=s.env["PATH"])
    s.cmd("key", 1, "Cmd+Shift+3" if mac else "shift+Print")
    note = wait_for(lambda: next((n for n in s.notifications() if n["summary"] == "Screenshot saved and copied"), None),
                    "a screenshot and a copy")
    path, = pictures.glob("*.png")
    assert path.name in note["body"] and Image_open(path).width > 0, note
    print("Screenshot", note["body"])
    s.screenshot("saved")
    s.cmd("click", 1, *middle(note))
    wait_for(lambda: all(n["id"] != note["id"] for n in s.notifications()), "the screenshot banner to go")


def check(s, wait):
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    with ExitStack() as stack:
        one = plugged(s, "Desk Mouse", 1)
        stack.callback(one.line.close)
        two = plugged(s, "Spare Mouse", 2)
        stack.callback(two.line.close)
        one.nudge(-10, 0)
        assert one.sync() and not questions(), questions()
        two.nudge(10, 0)
        assert two.sync()
        card, = questions()
        assert card["visible"] and "is it yours" in card["summary"] and "Spare Mouse" in card["body"], card
        assert [b["text"] for b in card["buttons"]] == ["Somebody else’s", "It is mine"], card
        print(card["summary"], card["body"])

        s.screenshot("mouse")
        share(s)
        assert [n["id"] for n in questions()] == [card["id"]]
        desktop(s)
        # Leave it unanswered, including through retries by the sound client.
        if wait:
            wait_for(lambda: not questions(), "the mouse question to time out", timeout=130, interval=1)
        else:
            time.sleep(3.2)
        for hand in (one, two):
            before = s.cursors()
            hand.nudge(8, 0)
            assert hand.sync()
            moved, = [i for i, c in s.cursors().items() if c["x"] != before[i]["x"]]
            assert (moved == 1) == (hand is one)
        assert [n["id"] for n in questions()] == ([] if wait else [card["id"]]), questions()
        assert not sheet(s)
    s.alive()
    return [line for line in Path(s.log.name).read_text(errors="replace").splitlines() if "not found" in line]
