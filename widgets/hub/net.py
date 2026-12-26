"""Fetching for widgets. They cannot reach anything themselves; this does it for them, from
the addresses that were agreed to, and never by surprise from the machine or the network at
home: an address there has to be allowed by name."""
import http.client
import ipaddress
import socket
import ssl
import threading
import urllib.parse
import zlib

MOST = 6 * 1024 * 1024
AGENT = "desktop-widgets/0.1" # (one that says it is a browser, and is none, is turned away here and there)


class Refused(Exception):
    pass


class Unreachable(Refused):
    """The address could not be reached, so we cannot say what is there."""


class NotAllowed(Exception):
    """Nobody has agreed to that address yet."""

    def __init__(self, host, at_home):
        super().__init__(f"{host} has not been allowed")
        self.host, self.at_home = host, at_home


def host_of(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused("only http and https addresses can be fetched")
    return parts.hostname.lower()


def shown(host):
    """A name of one as it can be read: a letter that only looks like another one shows."""
    try:
        host = host.encode("idna").decode()
    except UnicodeError:
        pass
    return "".join(c if "!" <= c <= "~" else "?" for c in host)


def named_home(host):
    """Whether a name says by itself that it is in the network at home: without looking it up."""
    try:
        ip = ipaddress.ip_address(host.strip("[]").split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        return not ip.is_global or ip.is_multicast
    except ValueError:
        return "." not in host or host.rsplit(".", 1)[1] in ("local", "localhost", "lan", "home", "internal", "arpa")


def addresses(host, port):
    """[(family, address)], and whether any of them is not out on the internet."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Unreachable(f"{host} cannot be found") from None
    at_home = False
    for _, _, _, _, address in found:
        ip = ipaddress.ip_address(address[0].split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        at_home |= not ip.is_global or ip.is_multicast
    return [(f[0], f[4]) for f in found], at_home


class _Connection(http.client.HTTPConnection):
    """To the very address that was looked at, whatever the name means a moment later."""

    def __init__(self, host, port, found, secure, timeout, home_too):
        super().__init__(host, port, timeout=timeout)
        self.found, self.secure, self.home_too = found, secure, home_too
        self.plain, self.late = None, False

    def cut(self):
        """It has had long enough, however little it says at a time."""
        self.late = True
        if self.plain:
            try:
                self.plain.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def connect(self):
        trouble = None
        for family, address in self.found:
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            self.plain = sock
            try:
                sock.connect(address)
            except OSError as e:
                trouble = e
                sock.close()
                continue
            if self.late or not self.home_too and sock.getsockname()[0] == sock.getpeername()[0]:
                sock.close() # (this very machine, by an address that is known out there)
                raise OSError("late, or here")
            self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host) if self.secure else sock
            return
        raise trouble or OSError("no address")


def fetch(url, allowed, most=MOST, timeout=15, accept="*/*"):
    """(what came, its type). `allowed(host, at_home)` says whether that may be asked. (Before a
    name is looked up `at_home` is None: that alone can already carry words out.)"""
    for _ in range(6):
        host = host_of(url)
        parts = urllib.parse.urlsplit(url)
        secure = parts.scheme == "https"
        port = parts.port or (443 if secure else 80)
        if not allowed(host, None):
            raise NotAllowed(host, named_home(host))
        found, at_home = addresses(host, port)
        if not allowed(host, at_home):
            raise NotAllowed(host, at_home)
        c = _Connection(host, port, found, secure, timeout, at_home)
        end = threading.Timer(3 * timeout, c.cut)
        end.daemon = True
        end.start()
        try:
            path = urllib.parse.quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._") + \
                ("?" + urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=~-._?[]") if parts.query else "")
            c.request("GET", path, headers={"User-Agent": AGENT, "Accept": accept, "Accept-Encoding": "gzip, deflate"})
            r = c.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                url = urllib.parse.urljoin(url, r.headers["Location"])
                continue
            data = r.read(most + 1)
            if c.late: # (what came until then looks like all of it)
                raise TimeoutError
            if len(data) > most:
                raise Refused("that is too large")
            how = (r.headers.get("Content-Encoding") or "").lower()
            if how in ("gzip", "deflate"): # (a little can become very much)
                data = zlib.decompressobj(31 if how == "gzip" else -15 if data[:1] != b"\x78" else 15).decompress(data, most + 1)
                if len(data) > most:
                    raise Refused("that is too large")
            if r.status >= 400:
                raise Refused(f"{host} said {r.status} {r.reason}")
            return data, (r.headers.get("Content-Type") or "").lower()
        except (OSError, http.client.HTTPException, zlib.error, EOFError) as e:
            raise Unreachable(f"{host} does not answer ({type(e).__name__})") from None
        finally:
            end.cancel()
            c.close()
    raise Refused("it sends one from place to place")


def text_of(data, kind):
    name = "utf-8"
    if "charset=" in kind:
        name = kind.split("charset=")[1].split(";")[0].strip(" \"'")
    try:
        return data.decode(name)
    except (LookupError, UnicodeDecodeError):
        return data.decode("utf-8", "replace")
