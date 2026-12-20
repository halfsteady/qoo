#!/bin/sh
# Run qoo headless in a container and serve its screen to web browsers and
# VNC viewers. Every viewer that connects gets a cursor of its own.
#
#   ./dev demo          start (or restart) the demo
#   ./dev demo stop     stop it
#
# Listens on localhost and on this machine's Tailscale address only.
# There is no password: anyone on your tailnet can open it.
set -e
cd "$(dirname "$0")/.."
NAME=qoo-demo

if [ "${1:-}" = stop ]; then
	docker rm -f $NAME >/dev/null 2>&1 && echo "qoo demo stopped" || echo "qoo demo was not running"
	exit 0
fi

./dev build | tail -1
docker rm -f $NAME >/dev/null 2>&1 || true

PORTS="-p 127.0.0.1:5900:5900 -p 127.0.0.1:6080:6080"
TS=$(tailscale ip -4 2>/dev/null | head -1 || true)
if [ -n "$TS" ]; then
	PORTS="$PORTS -p $TS:5900:5900 -p $TS:6080:6080"
fi

docker run -d --name $NAME --init -u "$(id -u):$(id -g)" $PORTS \
	-v "$PWD:/src:ro" -w /tmp \
	-e QOO_HEADLESS_SIZE="${QOO_HEADLESS_SIZE:-1440x810}" \
	-e QOO_MOD="${QOO_MOD:-alt}" \
	-e TZ="$(cat /etc/timezone 2>/dev/null || true)" \
	qoo-dev sh /src/scripts/demo-session.sh >/dev/null

HOST=${TS:+$(tailscale status --self --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["HostName"])' 2>/dev/null || echo "$TS")}
HOST=${HOST:-localhost}
sleep 2
if ! docker ps --format '{{.Names}}' | grep -qx $NAME; then
	echo "the demo failed to start:"; docker logs $NAME 2>&1 | tail -20; exit 1
fi
cat <<MSG
qoo demo is running.

  Browser:     http://$HOST:6080/vnc.html?autoconnect=1&resize=scale
  VNC viewer:  $HOST:5900   (no password)

Every browser tab or VNC viewer that connects gets its own cursor.
Click "Apps" in the panel (or right-click the desktop) for your launcher.
Shortcuts use Alt here; from a Mac browser that is the left Command key,
and macOS keeps several of those for itself, so the mouse is the sure way.

  ./dev agent         add a scripted cursor that works alongside you
  ./dev ctl cursors   inspect / drive it from here (./dev ctl help)
  ./dev demo stop     stop
MSG
