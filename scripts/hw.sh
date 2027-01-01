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
# bundle.sh swaps two directories. Wait only for that gap, never retry a
# compositor which actually started and then failed.
bundle() {
	[ -x "$D/bin/qoo" ] && return 0
	for i in $(seq 20); do
		[ -x "$D/bin/qoo" ] && return 0
		[ -d "$D.new" ] && [ -d "$D.old" ] || break
		sleep 0.05
	done
	[ -x "$D/bin/qoo" ] || { echo "no bundle yet: run ./dev bundle first"; return 1; }
}
bundle

if [ "${1:-}" = --headless ]; then
	# No screen at all: for checking the bundle itself. Drive it with qooctl.
	shift
	export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1
else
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
	export LIBSEAT_BACKEND=logind
fi

export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export WLR_RENDERER=${WLR_RENDERER:-pixman}   # software rendering: no GPU drivers needed
export FONTCONFIG_FILE=$D/etc/fonts/fonts.conf
export LIBINPUT_QUIRKS_DIR=$D/share/libinput
export PATH=$D/bin:$PATH
[ ! -d "$PWD/dist-widgets/bin" ] || PATH=$PATH:$PWD/dist-widgets/bin   # (./dev widgets bundle)
# The bundle's launcher entries (apps that run from the container) come
# before whatever is installed on the machine itself.
export XDG_DATA_DIRS=$D/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}
# How the bundle's own foot is started.
export QOO_FOOT="foot -c $D/etc/foot.ini"
unset WAYLAND_DISPLAY DISPLAY
# Programs that the session bus starts by itself (a keyring's password
# prompt, say) are not qoo's children, so they have to be told where the
# display is, and what desktop this is. Undone below. (Unless this person has
# another desktop here: then all of that is its, and so is what starts with it.)
MARK=$(mktemp "$XDG_RUNTIME_DIR/qoo-session.XXXXXX")   # which display this one is
export QOO_STARTUP="printf %s \"\$WAYLAND_DISPLAY\" > '$MARK'"
if sh scripts/session.sh other 2>/dev/null; then
	export QOO_DEFAULT_AUTOSTART_APPS=off
else
	QOO_STARTUP="$QOO_STARTUP; sh '$PWD/scripts/session.sh' begin '$MARK.was'"
fi

# Not exec: the helper containers that qoo-app started are removed afterwards.
trap : INT TERM
status=0
bundle && "$D/bin/qoo" "$@" || status=$?
# (Its own, that is: another qoo may be running on this machine.)
WD=$(cat "$MARK" 2>/dev/null || true)
rm -f "$MARK"
if [ -n "$WD" ]; then
	# (What says who comes ends when its file does, and has the port until then.)
	rm -rf "$XDG_RUNTIME_DIR/qoo-gate-$WD"-*
	# A daemon on the way down must not hold the console indefinitely.
	# One deadline for the whole cleanup, however many helpers there were.
	timeout -k 1 3 sh -c '
		WD=$1
		{
			docker ps -aq --filter "name=^qoo-apps-$WD\$" --filter "name=^qoo-share-$WD-"
			# (Those of agents, by the control socket: see qoo-apart.)
			docker ps -aq --filter "label=qoo.session=$XDG_RUNTIME_DIR/qoo-$WD.sock"
		} | sort -u | xargs -r docker rm -f
		docker network rm "qoo-share-$WD-net"
	' sh "$WD" >/dev/null 2>&1 || true
	rm -rf "$XDG_RUNTIME_DIR/qoo-apps-$WD"
	# (Without Docker, what showed the screen has ended by itself: see qoo-share.)
	rm -f "$XDG_RUNTIME_DIR/qoo-share-$WD"-*.screen "$XDG_RUNTIME_DIR/qoo-share-$WD"-*.viewer \
		"$XDG_RUNTIME_DIR/qoo-share-$WD"-*.loop
	sh scripts/session.sh end "$MARK.was" "$WD" 2>/dev/null || true
fi
rm -f "$MARK.was"
exit $status
