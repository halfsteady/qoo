"""A sound server that makes no sound: what qoo needs of PulseAudio's protocol, spoken by a
thread of the test, which can be asked what it was told, and told to be slow or to hang."""
import os
import socket
import struct
import threading

FULL = 0x10000
NOBODY = 0xffffffff
ERROR, REPLY, AUTH, NAME, SERVER, SINKS, SOURCES, SUBSCRIBE = 0, 2, 8, 9, 20, 22, 24, 35
SINK_VOLUME, SOURCE_VOLUME, SINK_MUTE, SOURCE_MUTE, DEFAULT_SINK, DEFAULT_SOURCE, EVENT = 36, 38, 39, 40, 44, 45, 66


def number(n):
    return b"L" + struct.pack("!I", n)


def words(text):
    return b"N" if text is None else b"t" + text.encode() + b"\0"


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        self.at += n
        assert self.at <= len(self.data), "it ends too soon"
        return self.data[self.at - n:self.at]

    def value(self):
        kind = self.take(1)
        if kind == b"L":
            return struct.unpack("!I", self.take(4))[0]
        if kind == b"N":
            return None
        if kind == b"t":
            end = self.data.index(b"\0", self.at)
            return self.take(end + 1 - self.at)[:-1].decode()
        if kind in b"10":
            return kind == b"1"
        if kind == b"x":
            return self.take(struct.unpack("!I", self.take(4))[0])
        if kind == b"v":
            n = self.take(1)[0]
            return list(struct.unpack(f"!{n}I", self.take(4 * n)))
        raise AssertionError(f"what is {kind}?")

    def rest(self):
        out = []
        while self.at < len(self.data):
            out.append(self.value())
        return out


class Device:
    def __init__(self, id, name, label, level=50, muted=False, channels=2, monitor_of=NOBODY):
        self.id, self.name, self.label, self.muted = id, name, label, muted
        self.volume, self.monitor_of = [level * FULL // 100] * channels, monitor_of

    @property
    def level(self):
        return round(max(self.volume) * 100 / FULL)

    def says(self, sink):
        n = len(self.volume)
        return (number(self.id) + words(self.name) + words(self.label) + b"a" + struct.pack("!BBI", 3, n, 48000) +
                b"m" + bytes([n, *range(1, n + 1)]) + number(NOBODY) +
                b"v" + bytes([n]) + struct.pack(f"!{n}I", *self.volume) + (b"1" if self.muted else b"0") +
                number(1000 + self.id if sink else self.monitor_of) +
                words(self.name + ".monitor" if sink else None) + b"U" + bytes(8) + words("test") + number(0))


class Pulse:
    """`said` is what it was told to change, in order: ("level", device id, percent)..."""

    def __init__(self, folder, outputs=None, inputs=None):
        self.path = os.path.join(folder, "pulse")
        self.outputs = [Device(1, "speakers", "Built-in Speakers")] if outputs is None else outputs
        self.inputs = inputs or []
        self.output = self.outputs[0].name if self.outputs else None
        self.input = self.inputs[0].name if self.inputs else None
        self.lock = threading.RLock()
        self.said, self.asked, self.clients, self.late, self.hangs = [], 0, [], [], False
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(self.path)
        self.listener.listen()
        threading.Thread(target=self.serve, daemon=True).start()

    @property
    def env(self):
        return {"PULSE_SERVER": f"unix:{self.path}"}

    def serve(self):
        while True:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            with self.lock:
                self.clients.append(client)
            threading.Thread(target=self.hear, args=(client,), daemon=True).start()

    def hear(self, client):
        data = b""
        while True:
            try:
                more = client.recv(65536)
            except OSError:
                more = b""
            if not more:
                break
            data += more
            while len(data) >= 20 and len(data) >= 20 + struct.unpack("!I", data[:4])[0]:
                size, channel = struct.unpack("!II", data[:8])
                assert channel == NOBODY and data[8:20] == bytes(12), data[:20]
                message, data = data[20:20 + size], data[20 + size:]
                with self.lock:
                    self.late.append((client, message))
                    if not self.hangs:
                        self.go_on()
        with self.lock:
            if client in self.clients:
                self.clients.remove(client)

    def hang(self, on=True):
        """What it is told from now on it does not hear, until it goes on."""
        with self.lock:
            self.hangs = on
            if not on:
                self.go_on()

    def go_on(self):
        while self.late:
            client, message = self.late.pop(0)
            answer, about = self.answer(Reader(message))
            self.send(client, answer)
            if about is not None:
                self.tell(about)

    def send(self, client, message):
        try:
            client.sendall(struct.pack("!IIIII", len(message), NOBODY, 0, 0, 0) + message)
        except OSError:
            pass  # (it has gone)

    def tell(self, about, how=0x10):
        for client in list(self.clients):
            self.send(client, number(EVENT) + number(NOBODY) + number(about | how) + number(0))

    def answer(self, r):
        what, tag = r.value(), r.value()
        yes = number(REPLY) + number(tag)
        if what == AUTH:
            version, cookie = r.rest()
            assert version == 12 and len(cookie) == 256
            return yes + number(35), None
        if what in (NAME, SUBSCRIBE):
            r.rest()
            return yes, None
        if what == SERVER:
            self.asked += 1
            return yes + words("a test") + words("1") + words("nobody") + words("nowhere") + \
                b"a" + struct.pack("!BBI", 3, 2, 48000) + words(self.output) + words(self.input) + number(7), None
        if what in (SINKS, SOURCES):
            self.asked += 1
            return yes + b"".join(d.says(what == SINKS) for d in
                                  (self.outputs if what == SINKS else self.inputs)), None
        if what in (DEFAULT_SINK, DEFAULT_SOURCE):
            name = r.value()
            self.said.append(("use", name))
            if what == DEFAULT_SINK:
                self.output = name
            else:
                self.input = name
            return yes, 7
        sink = what in (SINK_VOLUME, SINK_MUTE)
        id, name, value = r.rest()
        device = next((d for d in (self.outputs if sink else self.inputs) if d.id == id and name is None), None)
        if not device:
            return number(ERROR) + number(tag) + number(5), None
        if what in (SINK_VOLUME, SOURCE_VOLUME):
            assert len(value) == len(device.volume), value
            device.volume = value
            self.said.append(("level", id, device.level))
        else:
            device.muted = value
            self.said.append(("muted", id, value))
        return yes, 0 if sink else 1

    def change(self, id, level=None, muted=None):
        """Somebody else does."""
        with self.lock:
            device = next(d for d in self.outputs + self.inputs if d.id == id)
            if level is not None:
                device.volume = [level * FULL // 100] * len(device.volume)
            if muted is not None:
                device.muted = muted
            self.tell(0 if device in self.outputs else 1)

    def plug(self, device, use=True, out=True):
        with self.lock:
            (self.outputs if out else self.inputs).append(device)
            self.tell(0 if out else 1, 0)
            if use:
                if out:
                    self.output = device.name
                else:
                    self.input = device.name
                self.tell(7)

    def unplug(self, id, use=None):
        with self.lock:
            out = any(d.id == id for d in self.outputs)
            self.outputs = [d for d in self.outputs if d.id != id]
            self.inputs = [d for d in self.inputs if d.id != id]
            self.tell(0 if out else 1, 0x20)
            if use:
                self.output = use
                self.tell(7)

    def levels(self, id=1):
        """All the levels it was set to since this was last asked."""
        with self.lock:
            out = [x[2] for x in self.said if x[:2] == ("level", id)]
            self.said = [x for x in self.said if x[:2] != ("level", id)]
            return out

    def garbage(self, data):
        with self.lock:
            for client in self.clients:
                client.sendall(data)

    def close(self):
        """It goes, as when it crashes. (Another one can come to the same place.)"""
        self.listener.close()
        os.unlink(self.path)
        with self.lock:
            for client in self.clients:
                client.shutdown(socket.SHUT_RDWR)
