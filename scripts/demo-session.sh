#!/bin/sh
# Runs inside the container: qoo + a VNC server + a browser gateway.
export HOME=/tmp/home XDG_RUNTIME_DIR=/tmp/run LANG=C.UTF-8
mkdir -p "$HOME/.config/foot" "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_HEADLESS_OUTPUTS=1
export PATH=/src/tools:$PATH
export XCURSOR_THEME=DMZ-White
printf '[main]\nfont=DejaVu Sans Mono:size=11\n' > "$HOME/.config/foot/foot.ini"

dbus-run-session -- /src/build/qoo -s 'foot' &
QOO=$!
for i in $(seq 50); do
	[ -S "$XDG_RUNTIME_DIR/wayland-0" ] && break
	sleep 0.1
done
export WAYLAND_DISPLAY=wayland-0

# -t: a fresh seat (and so a fresh qoo cursor) for every viewer.
wayvnc -t 0.0.0.0 5900 &
websockify --web /usr/share/novnc 6080 127.0.0.1:5900 >/dev/null 2>&1 &
wait $QOO
