"""For websockify, where there is no door (qoo-share by itself, ./dev demo): only our own page
may open a connection here.

Any page in a browser can open a WebSocket to any address, this machine's own too, and the
browser says which page it was. Ours came from the address that it connects to. And that has
to be a number or one of our names: somebody else can have a name of theirs lead here. It is
what qoo-door asks for as well."""
import ipaddress
from urllib.parse import urlsplit

from websockify.auth_plugins import AuthenticationError


class OwnPage:
    def __init__(self, names=None):
        self.names = {"localhost", *(names or "").lower().split()}

    def ours(self, host, origin):
        try:
            page, name = urlsplit(origin), (urlsplit("//" + host).hostname or "").rstrip(".")
        except ValueError:
            return False
        if page.scheme not in ("http", "https") or page.netloc != host:
            return False
        try:
            return bool(ipaddress.ip_address(name))
        except ValueError:
            return name in self.names

    def authenticate(self, headers, target_host, target_port):
        if not self.ours(headers.get("Host", "").lower(), headers.get("Origin", "").lower()):
            raise AuthenticationError(response_msg="not from another page")
