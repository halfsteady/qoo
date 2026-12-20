#!/bin/sh
# Run qoo on this machine's real screen, mice and keyboards.
#
# Needs no root: your console login (the text login on the machine's own
# screen) already entitles you to the display and input devices, and qoo
# borrows them from it through logind. So: be logged in on the console, and
# have that console showing on the screen. Runs in the foreground; stop with
# Ctrl+C here, or Super+Shift+E on a keyboard plugged into the machine.
set -e
cd "$(dirname "$0")/.."
D=$PWD/dist
[ -x "$D/bin/qoo" ] || { echo "no bundle yet: run ./dev bundle first"; exit 1; }

SESSION=$(loginctl list-sessions --no-legend 2>/dev/null |
	awk -v u="$(id -un)" '$3 == u && $4 == "seat0" {print $1; exit}')
if [ -z "$SESSION" ]; then
	echo "You are not logged in on this machine's own console (seat0)."
	echo "Log in at the screen/keyboard once (text login is fine), then retry."
	exit 1
fi
if [ "$(loginctl show-session "$SESSION" -p Active --value)" != yes ]; then
	echo "Your console session ($SESSION) is not the one on screen."
	echo "Switch to it (Ctrl+Alt+F$(loginctl show-session "$SESSION" -p VTNr --value)) and retry."
	exit 1
fi

export XDG_SESSION_ID=$SESSION
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export LD_LIBRARY_PATH=$D/lib
export LIBSEAT_BACKEND=logind
export WLR_RENDERER=${WLR_RENDERER:-pixman}   # software rendering: no GPU drivers needed
export FONTCONFIG_FILE=$D/etc/fonts/fonts.conf
export LIBINPUT_QUIRKS_DIR=$D/share/libinput
export PATH=$D/bin:$PATH
export QOO_TERMINAL="${QOO_TERMINAL:-foot -c $D/etc/foot.ini}"
unset WAYLAND_DISPLAY DISPLAY
exec "$D/bin/qoo" "$@"
