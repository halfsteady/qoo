"""A terminal's close may stop work even if the person cancels the restart."""
import time

from cases.apps import entry, ONLY_OURS
from cases.gentle import FAST, note, press, status
from support import Told, click_row, read, sheet, wait_for


def test_gentle_foot(s):
    """Bundled foot, without a desktop entry. The actual job keeps writing until we commit."""
    job = s.dir + "/job"
    with open(job, "w") as f:
        f.write("""trap 'echo ended > "$0.ended"; exit' HUP
while :; do echo tick >> "$0.ticks"; sleep .05; done
""")
    w = s.spawn_window(1, f"foot -T Draft -e sh {job}")["id"]

    def running():
        before = read(job + ".ticks")
        wait_for(lambda: read(job + ".ticks") != before, "the job to go on writing", timeout=1)
        assert w in s.windows() and not read(job + ".ended")

    running()
    app = Told(s, 1, "org.example.Ink")
    app.new("foot")
    s.cmd("quit", "restart")
    press(s, "Not now")
    running()
    s.cmd("quit", "restart")
    wait_for(lambda: status(s)["state"] == "cancelled", "timeout")
    assert status(s)["reason"] == "timeout"
    running()
    s.cmd("key", 1, "alt+shift+e")
    assert "One terminal is open. What runs in it will be stopped." in [r["label"] for r in sheet(s)["rows"]]
    s.screenshot("one-terminal")
    click_row(s, "restart")
    assert status(s)["windows"] == ["Ink"]
    running()
    app.do("hide", "foot")
    assert s.proc.wait(timeout=3) == 85
    wait_for(lambda: read(job + ".ended"), "foot to hang up the job")


test_gentle_foot.env = {**FAST, **ONLY_OURS, "QOO_EXIT_TIMEOUT_MS": "850"}


def test_gentle_emulator(s):
    """Use the desktop category even with a different StartupWMClass. Terminal=true isn't that."""
    entry(s, "org.example.Console", "Terminal", "System;TerminalEmulator;Utility;", "StartupWMClass=ShellBox\n")
    entry(s, "notes", "Notes", "Utility;NotTerminalEmulator;", "Terminal=true\n")
    other = Told(s, 1, "notes")
    other.new("Terminal")
    s.cmd("key", 1, "alt+shift+e")
    assert not any("will be stopped" in r["label"] for r in sheet(s)["rows"])
    s.cmd("key", 1, "Escape")
    term = Told(s, 1, "ShellBox")
    term.new("Notes")
    s.cmd("quit", "restart")
    wait_for(lambda: other.heard("close"), "only the editor")
    note(s)
    assert not term.heard("close") and status(s)["windows"] == ["Notes"]
    other.do("hide", "Terminal")
    wait_for(lambda: term.heard("close"), "terminal last")
    assert s.proc.wait(timeout=3) == 85
    assert term.heard("close") == ["close Notes"]


test_gentle_emulator.env = {**FAST, **ONLY_OURS}


def test_gentle_terminals_only(s):
    """No second question even if neither terminal responds."""
    entry(s, "org.example.Box", "Box", "System;TerminalEmulator;")
    term = Told(s, 1, "org.example.Box")
    term.new("One")
    second = Told(s, 1, "footclient")
    second.new("Two")
    s.cmd("key", 1, "alt+shift+e")
    assert "2 terminals are open. What runs in them will be stopped." in [r["label"] for r in sheet(s)["rows"]]
    s.screenshot("two-terminals")
    click_row(s, "restart")
    wait_for(lambda: term.heard("close") and second.heard("close"), "both closes")
    time.sleep(0.12)
    assert not s.cursors()[1].get("exit_note")
    assert s.proc.wait(timeout=3) == 85


test_gentle_terminals_only.env = {**ONLY_OURS, "QOO_CAN_RESTART": "1", "QOO_EXIT_GRACE_MS": "450"}


def test_gentle_terminal_power(s):
    """A refusal from the computer must leave the terminal alone, too."""
    from cases.apps import CAN, offered, with_logind
    with with_logind("terminal-power", **{**CAN, "PowerOff": "no"}) as (q, logind):
        term = Told(q, 1, "foot")
        term.new("Shell")
        offered(q, "quit", "shut-down", "reboot", "stay")
        click_row(q, "shut-down")
        wait_for(lambda: status(q)["state"] == "cancelled", "the refusal")
        assert not term.heard("close")
        offered(q, "quit", "shut-down", "reboot", "stay")
        click_row(q, "reboot")
        wait_for(lambda: term.heard("close"), "the accepted reboot")
        assert logind.asked() == ["PowerOff plain", "Reboot plain"]
        term.do("hide", "Shell")
        assert q.proc.wait(timeout=3) == 0
