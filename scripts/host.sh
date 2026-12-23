#!/bin/sh
# Run qoo on this machine itself, with no screen of its own, and serve it to
# web browsers and VNC viewers. Unlike the demo this is not in a container:
# it is your own session, with the apps installed on this machine in the
# launcher, and your own files.
#
#   ./dev host          start (or restart) it
#   ./dev host stop     stop it
#
# Browser port 6082, VNC port 5902 (QOO_HOST_PORT=5902 moves both; the
# browser port is 180 higher). Listens on localhost and on this machine's
# Tailscale address, where Tailscale says who somebody is: you are an admin, and
# anybody else is asked about on the main screen. (QOO_HOST_SIGNIN=off does
# without: then anyone on your tailnet who opens it has a terminal as you.)
set -e
cd "$(dirname "$0")/.."
D=$PWD/dist
RUNTIME=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
PIDFILE=$RUNTIME/qoo-host.pid
LOG=$RUNTIME/qoo-host.log
PORT=${QOO_HOST_PORT:-5902}

running() {
	[ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

display() {
	sed -n 's/.*qoo running: WAYLAND_DISPLAY=\([^ ]*\).*/\1/p' "$LOG" 2>/dev/null | tail -1
}

stop() {
	running || { rm -f "$PIDFILE"; return 1; }
	WD=$(display)
	if [ -n "$WD" ]; then
		WAYLAND_DISPLAY=$WD XDG_RUNTIME_DIR=$RUNTIME PATH=$D/bin:$PATH \
			sh scripts/qoo-share stop >/dev/null 2>&1 || true
		QOO_SOCKET=$RUNTIME/qoo-$WD.sock "$D/bin/qooctl" quit >/dev/null 2>&1 || true
	fi
	for i in $(seq 30); do
		running || break
		sleep 0.1
	done
	# It does not answer: tell it, and not only the script around it (they are
	# a process group of their own).
	if running; then
		kill -TERM "-$(cat "$PIDFILE")" 2>/dev/null || true
		for i in $(seq 30); do
			running || break
			sleep 0.1
		done
	fi
	if running; then
		echo "qoo (process $(cat "$PIDFILE")) does not stop" >&2
		exit 1
	fi
	rm -f "$PIDFILE"
}

if [ "${1:-}" = stop ]; then
	stop && echo "qoo on this machine stopped" || echo "qoo was not running on this machine"
	exit 0
fi

OUT=$(./dev bundle 2>&1) || { echo "$OUT"; exit 1; }
echo "$OUT" | tail -1
stop || true

: > "$LOG"
QOO_HEADLESS_SIZE="${QOO_HEADLESS_SIZE:-1600x900}" QOO_DEFAULT_MOD=alt \
	XDG_RUNTIME_DIR=$RUNTIME setsid sh scripts/hw.sh --headless >> "$LOG" 2>&1 < /dev/null &
echo $! > "$PIDFILE"
for i in $(seq 50); do
	[ -n "$(display)" ] && break
	running || break
	sleep 0.1
done
WD=$(display)
if [ -z "$WD" ] || ! running; then
	echo "qoo failed to start on this machine:"; tail -20 "$LOG"; rm -f "$PIDFILE"; exit 1
fi

if ! WAYLAND_DISPLAY=$WD XDG_RUNTIME_DIR=$RUNTIME PATH=$D/bin:$PATH \
		sh scripts/qoo-share --door --tailnet $([ "${QOO_HOST_SIGNIN:-on}" = on ] || echo --no-signin) \
		--port "$PORT" HEADLESS-1; then
	echo "(qoo is running, but its screen could not be served; see above)"
	exit 1
fi
cat <<MSG

This is qoo running on the machine itself: the launcher has the apps that
are installed here, and they see your real files. In a browser everybody has a
screen of their own, and an admin can join the main one. Every VNC viewer that
connects gets its own cursor on the main one. Shortcuts use Alt,
unless Settings or QOO_MOD say otherwise.

  QOO_SOCKET=$RUNTIME/qoo-$WD.sock tools/qooctl cursors    inspect / drive it
  ./dev host stop                                          stop
MSG
