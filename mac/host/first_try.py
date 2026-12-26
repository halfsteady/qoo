"""Print only known milestones from the latest pairing-build launch."""
import os
import pwd
import stat


# Keep this allowlist independent of the writer. Never echo arbitrary log text.
STAGES = {name.encode(): name for name in (
    "launch automaticSSH review requesting comparing saving paired setupFailed "
    "starting waiting connected picker sharing retrying ended shareFailed"
).split()}


def summary(data):
    steps = []
    for line in data.split(b"\n"):
        stamp, _, token = line.partition(b" trial=")
        stage = STAGES.get(token)
        if not stamp.isdigit() or not stage:
            continue
        if stage == "launch":
            steps = [stage]
        elif steps:
            steps.append(stage)
    return "Qoo trial: " + (" > ".join(steps[-16:]) or "no launch recorded")


def report(folder):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        directory = os.open(folder, flags | os.O_DIRECTORY)
        try:
            info = os.fstat(directory)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                return summary(b"")
            fd = os.open("windows.log", flags, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, "rb") as log:
            info = os.fstat(fd)
            if (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1):
                return summary(log.read(256 * 1024))
    except OSError:
        pass
    return summary(b"")


if __name__ == "__main__":
    try:
        print(report(os.path.join(pwd.getpwuid(os.geteuid()).pw_dir, ".qoo-share")))
    except (KeyError, OSError):
        print(summary(b""))
