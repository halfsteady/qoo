#!/bin/sh
# Run qoo headless in a container and serve its screen to web browsers and
# VNC viewers. Every viewer that connects gets a cursor of its own.
#
#   ./dev demo          start (or restart) the demo
#   ./dev demo 2        the same with two screens, each on its own address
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

SCREENS=${1:-1}
case "$SCREENS" in [1-4]) ;; *) echo "usage: ./dev demo [1-4 screens | stop]"; exit 1 ;; esac

OUT=$(./dev build 2>&1) || { echo "$OUT"; exit 1; }
echo "$OUT" | tail -1
docker rm -f $NAME >/dev/null 2>&1 || true

# Screen N is served on ports 5899+N (VNC) and 6079+N (browser).
TS=$(tailscale ip -4 2>/dev/null | head -1 || true)
PORTS=""
for n in $(seq "$SCREENS"); do
	for port in $((5899 + n)) $((6079 + n)); do
		PORTS="$PORTS -p 127.0.0.1:$port:$port"
		[ -n "$TS" ] && PORTS="$PORTS -p $TS:$port:$port"
	done
done

# The names this machine goes by in the tailnet: the page is opened at one of them.
NAMES=
[ -z "$TS" ] || NAMES=$(tailscale status --self --json 2>/dev/null | python3 -c 'import json,sys; me = json.load(sys.stdin)["Self"]; name = me.get("DNSName", "").rstrip("."); print(me["HostName"], name.split(".")[0], name)' 2>/dev/null || true)

docker run -d --name $NAME --init -u "$(id -u):$(id -g)" $PORTS \
	-v "$PWD:/src:ro" -w /tmp \
	-e QOO_HEADLESS_SIZE="${QOO_HEADLESS_SIZE:-1440x810}" \
	-e QOO_DEMO_SCREENS="$SCREENS" \
	-e QOO_DEMO_NAMES="$NAMES" \
	-e QOO_MOD="${QOO_MOD:-alt}" \
	-e TZ="$(cat /etc/timezone 2>/dev/null || true)" \
	qoo-dev sh /src/scripts/demo-session.sh >/dev/null

HOST=${TS:+$(tailscale status --self --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["HostName"])' 2>/dev/null || echo "$TS")}
HOST=${HOST:-localhost}
sleep 2
if ! docker ps --format '{{.Names}}' | grep -qx $NAME; then
	echo "the demo failed to start:"; docker logs $NAME 2>&1 | tail -20; exit 1
fi
echo "qoo demo is running."
echo
for n in $(seq "$SCREENS"); do
	[ "$SCREENS" -gt 1 ] && echo "  Screen $n"
	echo "  Browser:     http://$HOST:$((6079 + n))/vnc.html?autoconnect=1&resize=scale"
	echo "  VNC viewer:  $HOST:$((5899 + n))   (no password)"
done
cat <<MSG

Every browser tab or VNC viewer that connects gets its own cursor.
Click "Apps" in the panel (or right-click the desktop) for your launcher.
Shortcuts use Alt here; from a Mac browser that is the left Command key,
and macOS keeps several of those for itself, so the mouse is the sure way.

  ./dev agent         add a scripted cursor that works alongside you
  ./dev ctl cursors   inspect / drive it from here (./dev ctl help)
  ./dev demo stop     stop
MSG
