"""How the computer is doing, from /proc and /sys."""
import glob
import os
import shutil
import socket
import time


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def _number(path):
    try:
        return int(_read(path))
    except ValueError:
        return None


class System:
    def __init__(self):
        self.cpu = self.net = None
        self.at = 0
        self.sample()

    def sample(self):
        now = time.monotonic()
        cpu = {}
        for line in _read("/proc/stat").splitlines():
            if line.startswith("cpu"):
                name, *v = line.split()
                v = [int(x) for x in v]
                cpu[name] = (sum(v[:8]), v[3] + v[4])
        down = up = 0
        for line in _read("/proc/net/dev").splitlines()[2:]:
            name, rest = line.split(":", 1)
            name, v = name.strip(), rest.split()
            # (What goes through a bridge or a tunnel goes through a real one too.)
            if name != "lo" and (os.path.exists(f"/sys/class/net/{name}/device") or name.startswith("eth")):
                down += int(v[0])
                up += int(v[8])
        was, before, since = self.cpu, self.net, now - self.at
        self.cpu, self.net, self.at = cpu, (down, up), now

        def share(name):
            if not was or name not in was:
                return 0
            all_, idle = cpu[name][0] - was[name][0], cpu[name][1] - was[name][1]
            return max(0, min(1, 1 - idle / all_)) if all_ > 0 else 0

        memory = {}
        for line in _read("/proc/meminfo").splitlines():
            name, v = line.split(":")
            memory[name] = int(v.split()[0]) * 1024
        total = memory.get("MemTotal", 0)
        disk = shutil.disk_usage("/")
        battery = None
        for path in glob.glob("/sys/class/power_supply/*"):
            if _read(path + "/type").strip() == "Battery" and _number(path + "/capacity") is not None:
                battery = {"level": _number(path + "/capacity") / 100, "charging": _read(path + "/status").strip() in ("Charging", "Full")}
                break
        hot = [t / 1000 for t in (_number(p) for p in glob.glob("/sys/class/thermal/thermal_zone*/temp")) if t and 1000 < t < 130000]
        up_for = _read("/proc/uptime").split()
        return {
            "cpu": share("cpu"), "cores": [share(n) for n in cpu if n != "cpu"],
            "memory": {"used": total - memory.get("MemAvailable", 0), "total": total},
            "disk": {"used": disk.used, "total": disk.total},
            "net": {"down": max(0, (down - before[0]) / since) if before else 0, "up": max(0, (up - before[1]) / since) if before else 0},
            "load": os.getloadavg()[0], "battery": battery, "temperature": max(hot) if hot else None,
            "uptime": float(up_for[0]) if up_for else 0, "host": socket.gethostname(),
        }
