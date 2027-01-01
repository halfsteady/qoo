"""A real web page on the desktop.

A widget is drawn by our own small engine, which is no browser. Where a page itself is
wanted, a browser shows it, in a window without anything around it that qoo lays on the
desktop as a widget. The browser has a profile of its own for this: it is signed in only
where somebody signed in on such a page."""
import asyncio
import json
import os
import re
import shlex
import shutil
import socket
import urllib.parse

FOUND = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "brave-browser", "brave", "microsoft-edge", "vivaldi", "lmnop", "/opt/lmnop/chrome")


def browser():
    """The words that start one, or None."""
    said = os.environ.get("QOO_WIDGETS_BROWSER")
    if said:
        return shlex.split(said) if shutil.which(shlex.split(said)[0]) else None
    return next(([p] for p in FOUND if shutil.which(p) and not is_stub(shutil.which(p))), None)


def is_stub(path):
    """Ubuntu has a program of that name that only says how to install one."""
    with open(path, "rb") as f:
        head = f.read(4096)
    return head.startswith(b"#!") and b"/snap/bin/chromium" in head and not os.path.exists("/snap/bin/chromium")


def _target(place):
    """The host and port the browser can reach, if the address makes sense."""
    ports = {"http": 80, "ws": 80, "https": 443, "wss": 443}
    try:
        p = urllib.parse.urlsplit(place)
        if p.hostname and p.scheme in ports:
            return f"{p.hostname}:{p.port if p.port is not None else ports[p.scheme]}"
    except ValueError: # (for instance a port above 65535)
        return None


def named(html):
    """The places that a page reads from by itself, as it names them: `https://host`, each once.
    (Not those it only has links to.)"""
    html = re.sub(r"<a\b[^>]*>", "", html, flags=re.I)
    found = {}
    for m in re.finditer(r"\b((?:https?|wss?)://[a-z0-9._-]+(?::\d{1,5})?)(?=[/?#\s\"'<>()\\;,]|$)", html, re.I):
        place = m.group(1).lower()
        if not place.endswith("://www.w3.org") and _target(place): # (that is what a kind of drawing is called)
            found[place] = True
    return list(found)[:40]


def wrap(html, places=()):
    """What somebody pasted, as a file that a browser may open: in a frame that belongs to
    nobody, so that it can neither read files nor be taken for a page of somebody's. It is a real
    browser, with the whole network before it, that at home too: of that the page has only the
    places it was allowed. (What is said here of the page around it goes for the frame as well.)"""
    to = " ".join(places)
    policy = (f"default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob: {to}; style-src 'unsafe-inline' {to}; img-src data: blob: {to}; "
              f"font-src data: {to}; media-src data: blob: {to}; connect-src data: blob: {to}; worker-src blob:; frame-src {to or chr(39) + 'none' + chr(39)}; "
              f"form-action {to or chr(39) + 'none' + chr(39)}; base-uri {to or chr(39) + 'none' + chr(39)}")
    return (f"<!doctype html><meta charset=utf-8><meta http-equiv=\"Content-Security-Policy\" content=\"{policy}\">"
            "<title>Page</title><style>html,body,iframe{margin:0;border:0;width:100%;height:100%;display:block;"
            "background:#fff}</style><iframe sandbox=\"allow-scripts allow-forms allow-modals\" srcdoc=\"" # (another window would not be held to that)
            + html.replace("&", "&amp;").replace('"', "&quot;") + "\"></iframe>")


def address(what):
    """What somebody typed, as an address, or None."""
    what = what.strip()
    if not what or any(c.isspace() for c in what):
        return None
    if "://" not in what and "." in what.split("/")[0]:
        what = "https://" + what
    parts = urllib.parse.urlsplit(what)
    return what if parts.scheme in ("http", "https") and parts.hostname else None


def unlock(profile):
    """One that did not end well, or ran when this machine had another name, leaves a lock behind
    that a browser asks about, in a window of its own, and then ends."""
    lock = os.path.join(profile, "SingletonLock")
    try:
        host, _, pid = os.readlink(lock).rpartition("-")
        if host == socket.gethostname() and os.path.exists(f"/proc/{int(pid)}"):
            return
        os.unlink(lock)
    except (OSError, ValueError): # (there is none)
        pass


def only(places):
    """What keeps a browser to these places. The policy in the page (see wrap) is not enough: it says
    nothing of connections made ahead, of names looked up for them, nor of WebRTC, which are ways
    to tell somebody something as good as any. So all goes by way of a proxy that is not there."""
    to = [target for place in places if (target := _target(place))] # including pages already on disk
    return ["--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=" + ";".join(["<-loopback>", *to])]


ONLY = {"net": {"network_prediction_options": 2}, "webrtc": {"ip_handling_policy": "disable_non_proxied_udp", "multiple_routes_enabled": False, "nonproxied_udp_enabled": False}}


async def start(url, size, profile, env, places=None, before=()):
    """(`places`: it is to reach these, and nothing else.)"""
    os.makedirs(os.path.join(profile, "Default"), mode=0o700, exist_ok=True)
    unlock(profile)
    first = os.path.join(profile, "Default", "Preferences")
    if places is not None or not os.path.exists(first): # (qoo draws what is around a window)
        with open(first, "w") as f:
            json.dump({"browser": {"custom_chrome_frame": False}, **(ONLY if places is not None else {})}, f)
    return await asyncio.create_subprocess_exec(
        *before, *browser(), f"--app={url}", *(only(places) if places is not None else ()), f"--user-data-dir={profile}", "--ozone-platform=wayland", f"--window-size={size[0]},{size[1]}",
        "--no-first-run", "--no-default-browser-check", "--disable-session-crashed-bubble", "--hide-crash-restore-bubble", "--password-store=basic",
        env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
