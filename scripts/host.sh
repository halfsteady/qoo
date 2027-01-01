#!/bin/sh
# Run qoo on this machine itself, with no screen of its own, and serve it to
# web browsers and VNC viewers. Unlike the demo this is not in a container:
# it is your own session, with the apps installed on this machine in the
# launcher, and your own files.
#
#   ./dev host          start it. (Again: a new one, and what was open closes.)
#   ./dev host stop     stop it
#
# Browser port 6082, VNC port 5902 (QOO_HOST_PORT=5902 moves both; the
# browser port is 180 higher). Listens on localhost and on this machine's
# Tailscale address, where Tailscale says who somebody is: you are an admin, and
# anybody else is asked about on the main screen. The VNC port is for this machine
# only. (QOO_HOST_SIGNIN=off does without a sign-in: then both are for everybody on
# your tailnet, and whoever opens one has a terminal as you.)
set -e
cd "$(dirname "$0")/.."
D=$PWD/dist
RUNTIME=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
PIDFILE=$RUNTIME/qoo-host.pid
LOG=$RUNTIME/qoo-host.log
PORT=${QOO_HOST_PORT:-5902}

running() {
	# The number can belong to another process by now. Check the whole command.
	PID=$(cat "$PIDFILE" 2>/dev/null) || return 1
	case $PID in ''|0*|1|*[!0-9]*) return 1 ;; esac
	printf 'sh\0scripts/hw.sh\0--headless\0' | cmp -s - "/proc/$PID/cmdline"
}

display() {
	sed -n 's/.*qoo running: WAYLAND_DISPLAY=\([^ ]*\).*/\1/p' "$LOG" 2>/dev/null | tail -1
}

# (Of the session at that display, and not of one that this was started in.)
share() {
	at=$1; shift
	WAYLAND_DISPLAY=$at QOO_SOCKET=$RUNTIME/qoo-$at.sock XDG_RUNTIME_DIR=$RUNTIME \
		PATH=$D/bin:$PATH $LIMIT sh scripts/qoo-share "$@"
}
LIMIT=

answers() {
	QOO_SOCKET=$RUNTIME/qoo-$1.sock timeout 5 "$D/bin/qooctl" outputs >/dev/null 2>&1
}

stop() {
	running || { rm -f "$PIDFILE"; return 1; }
	WD=$(display)
	if [ -n "$WD" ]; then
		(LIMIT="timeout 60"; share "$WD" stop) >/dev/null 2>&1 || true
		QOO_SOCKET=$RUNTIME/qoo-$WD.sock timeout 5 "$D/bin/qooctl" quit now >/dev/null 2>&1 || true
		for i in $(seq 30); do
			running || break
			sleep 0.1
		done
	fi
	# It does not answer, or has not come that far: tell it, and not only the
	# script around it (they are a process group of their own).
	if running; then
		kill -TERM "-$PID" 2>/dev/null || true
		for i in $(seq 30); do
			running || break
			sleep 0.1
		done
	fi
	if running; then
		echo "qoo (process $PID) does not stop" >&2
		exit 1
	fi
	rm -f "$PIDFILE"
}

if [ "${1:-}" = stop ]; then
	stop && echo "qoo on this machine stopped" || echo "qoo was not running on this machine"
	exit 0
fi

case "${QOO_HOST_SIGNIN:-on}" in
on|ON|On|yes|1|true) SIGNIN= ;;
off|OFF|Off|no|0|false) SIGNIN=--no-signin ;;
*) echo "QOO_HOST_SIGNIN is on or off, and not \"$QOO_HOST_SIGNIN\": nothing was done" >&2; exit 1 ;;
esac

OUT=$(./dev bundle 2>&1) || { echo "$OUT"; exit 1; }
echo "$OUT" | tail -1
# What would be in the way is said while the one that is there still runs.
WD=$(running && display || true)
if ! share "${WD:-none}" --check --door --tailnet $SIGNIN --port "$PORT"; then
	running && echo "Nothing was started. The qoo that runs goes on as it was." ||
		echo "Nothing was started. (QOO_HOST_PORT=5912 takes other ports, for one.)"
	exit 1
fi
BEFORE=
stop && BEFORE=" (the one that ran before is stopped)"

: > "$LOG"
# (The log is in memory, and has all that the apps say: it is not to grow for ever.)
QOO_HEADLESS_SIZE="${QOO_HEADLESS_SIZE:-1600x900}" QOO_DEFAULT_MOD=alt \
	QOO_LOG_MOST="${QOO_LOG_MOST:-16777216}" \
	XDG_RUNTIME_DIR=$RUNTIME setsid sh scripts/hw.sh --headless >> "$LOG" 2>&1 < /dev/null &
child=$!
echo "$child" > "$PIDFILE"
# (By the clock, and not by how often: one that hangs takes a while to be asked.)
UP=
UNTIL=$(($(date +%s) + ${QOO_HOST_WAIT:-20}))
# Our own child can still be setsid until it has started the shell.
while [ -z "$UP" ] && kill -0 "$child" 2>/dev/null; do
	WD=$(display)
	if [ -n "$WD" ] && answers "$WD"; then
		UP=1
	elif [ "$(date +%s)" -ge "$UNTIL" ]; then
		break
	else
		sleep 0.1
	fi
done
if [ -z "$UP" ] || ! running; then
	echo "qoo failed to start on this machine$BEFORE:"; tail -20 "$LOG"
	stop || true # (or it might still come, with nothing that knows of it)
	exit 1
fi

if ! share "$WD" --door --tailnet $SIGNIN --port "$PORT" HEADLESS-1; then
	cat <<MSG

qoo is running, but nobody can come to it; what is in the way is above. Then:

  WAYLAND_DISPLAY=$WD QOO_SOCKET=$RUNTIME/qoo-$WD.sock PATH=$D/bin:\$PATH \\
    qoo-share --door --tailnet $SIGNIN --port $PORT HEADLESS-1    try that again
  ./dev host stop    stop it
MSG
	exit 1
fi
cat <<MSG

This is qoo running on the machine itself: the launcher has the apps that
are installed here, and they see your real files. In a browser everybody has a
screen of their own, and you can join the main one, the admin screen. Every VNC viewer that
connects gets its own cursor on the main one. Shortcuts use Alt,
unless Settings or QOO_MOD say otherwise.
$([ -z "$SIGNIN" ] && echo "
You are an admin when you open it from a machine of yours. Anybody else is
asked about on the main screen, and in Qooers (behind Admin in its bar)." || echo "
THERE IS NO SIGN-IN: whoever on your tailnet opens it can do all that you can.")

  QOO_SOCKET=$RUNTIME/qoo-$WD.sock tools/qooctl cursors    inspect / drive it
  ./dev host stop                                          stop
MSG
