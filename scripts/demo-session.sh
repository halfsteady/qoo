#!/bin/sh
# Runs inside the container: qoo + a VNC server + a browser gateway.
export HOME=/tmp/home XDG_RUNTIME_DIR=/tmp/run LANG=C.UTF-8
mkdir -p "$HOME/.config/foot" "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
SCREENS=${QOO_DEMO_SCREENS:-1}
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_HEADLESS_OUTPUTS=1
# Further screens are added one by one, so they line up left to right.
for n in $(seq 2 "$SCREENS"); do
	QOO_VIRTUAL_SCREENS="${QOO_VIRTUAL_SCREENS:-} ${QOO_HEADLESS_SIZE:-1440x810}"
done
export QOO_VIRTUAL_SCREENS
export PATH=/src/tools:$PATH
# The container's user has no login password; the lock screen opens with this.
export QOO_LOCK_PASSWORD="${QOO_LOCK_PASSWORD:-qoo}"
# All of this is in a container already, and there is no making another in it.
export QOO_AGENT_APART="${QOO_AGENT_APART:-door}"
printf '[main]\nfont=DejaVu Sans Mono:size=11\n' > "$HOME/.config/foot/foot.ini"

dbus-run-session -- /src/build/qoo -s 'foot' &
QOO=$!
for i in $(seq 50); do
	[ -S "$XDG_RUNTIME_DIR/wayland-0" ] && break
	sleep 0.1
done
export WAYLAND_DISPLAY=wayland-0

# One server per screen. -t: a fresh seat (and so a fresh qoo cursor) for
# every viewer; its pointer stays on the screen it is looking at.
for n in $(seq "$SCREENS"); do
	wayvnc -S "$XDG_RUNTIME_DIR/wayvnc-$n" -o "HEADLESS-$n" -f 60 -t 0.0.0.0 $((5899 + n)) &
	PYTHONPATH=/src/scripts websockify --web /usr/share/novnc --auth-plugin qoo_origin.OwnPage \
		--auth-source "${QOO_DEMO_NAMES:-}" $((6079 + n)) 127.0.0.1:$((5899 + n)) >/dev/null 2>&1 &
done
wait $QOO
