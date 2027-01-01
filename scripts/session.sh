#!/bin/sh
# Tell the rest of this login about qoo, and take that back when qoo ends.
#
# The session bus and systemd start programs by themselves: the keyring's password
# prompt, and the portals, which apps ask for a file, a picture of the screen or a
# browser. Those are no children of qoo, so they have to be told where the screen is,
# which desktop this is and where the programs are. (hw.sh runs this.)
#
#   session.sh other               is another desktop of this person's running here?
#                                  (Then leave its bus and systemd alone.)
#   session.sh begin STATE         from inside qoo, save what changes in STATE
#   session.sh end STATE DISPLAY   once qoo has ended, with its WAYLAND_DISPLAY
set -u
RUNTIME=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
UNITS=$RUNTIME/systemd/user
PORTAL=$RUNTIME/qoo-portal-wlr.conf
NAMES="WAYLAND_DISPLAY XDG_CURRENT_DESKTOP XDG_SESSION_TYPE XDG_SESSION_DESKTOP XDG_DATA_DIRS PATH"

# (Nothing here may hold up the start or the end of qoo.)
ctl() { timeout -k 1 5 systemctl --user "$@" 2>/dev/null; }
bus() { timeout -k 1 5 dbus-update-activation-environment "$@" >/dev/null 2>&1; }
value() { sed -n "s/^$1=//p" "$2" | head -n 1; }

begin() {
	command -v dbus-update-activation-environment >/dev/null 2>&1 || exit 0
	if ! ctl show-environment > "$STATE"; then
		bus $NAMES   # (no systemd here)
		exit 0
	fi
	bus --systemd $NAMES
	mkdir -p "$UNITS" || exit 0
	# Portals start only in a "graphical session", and stop with it. The two that talk to the
	# screen start here, and not when they are first asked for: they die with the screen, and
	# whoever still wants something of them then (an app that goes, too, has the portal close
	# what it had open) makes the bus wait two minutes for one that cannot start. All who ask
	# in that time wait as well, an app that opens in the next qoo too, unless one comes by
	# itself. (Where they are not installed this does nothing.)
	cat > "$UNITS/qoo-session.target" <<-'UNIT'
		[Unit]
		Description=qoo
		BindsTo=graphical-session.target
		Wants=graphical-session-pre.target
		Wants=xdg-desktop-portal-gtk.service xdg-desktop-portal-wlr.service
		After=graphical-session-pre.target
	UNIT
	# That starts this too, where it is installed. It makes a pointer of its own, which
	# in qoo is one more person.
	mkdir -p "$UNITS/spice-vdagent.service.d"
	cat > "$UNITS/spice-vdagent.service.d/qoo.conf" <<-'UNIT'
		[Unit]
		ConditionEnvironment=!XDG_SESSION_DESKTOP=qoo
	UNIT
	# A program that wants to see the screen: qoo asks whoever is here. (Unless they
	# have a file of their own for it.)
	WLR=/usr/libexec/xdg-desktop-portal-wlr OWN=${XDG_CONFIG_HOME:-$HOME/.config}/xdg-desktop-portal-wlr
	if [ -x "$WLR" ] && [ ! -e "$OWN/config" ] && [ ! -e "$OWN/qoo" ] && [ ! -e "$OWN/wlroots" ]; then
		cat > "$PORTAL" <<-CONF
			[screencast]
			chooser_type=simple
			chooser_cmd=QOO_SOCKET='${QOO_SOCKET:-}' '$(command -v qooctl)' ask-share
		CONF
		mkdir -p "$UNITS/xdg-desktop-portal-wlr.service.d"
		cat > "$UNITS/xdg-desktop-portal-wlr.service.d/qoo.conf" <<-UNIT
			[Service]
			ExecStart=
			ExecStart=$WLR -c $PORTAL
		UNIT
	fi
	ctl daemon-reload
	ctl stop qoo-session.target   # (what is left of one that was cut short)
	ctl start qoo-session.target
	# (Asked for while there was no qoo, it does not know which desktop this is.)
	ctl try-restart xdg-desktop-portal.service
}

end() {
	[ -s "$STATE" ] || exit 0
	# (Its own, that is: another qoo may have come after it.)
	NOW=$(mktemp "$STATE.XXXXXX") || exit 0
	ctl show-environment > "$NOW"
	if [ "$(value WAYLAND_DISPLAY "$NOW")" = "$1" ]; then
		ctl unset-environment $NAMES
		ctl show-environment > "$NOW"
		bus WAYLAND_DISPLAY=
		gone=WAYLAND_DISPLAY
		for name in ${NAMES#* }; do
			was=$(value "$name" "$STATE") now=$(value "$name" "$NOW")
			# What was there before; but not if that was only an earlier qoo's. (A value
			# with odd characters is written as the shell would: that one is let be.)
			case "$(value XDG_SESSION_DESKTOP "$STATE"),$was" in qoo,*|*,|*,\$\'*) was=$now ;; esac
			if [ "$was" = "$now" ]; then gone="$gone $name"; else ctl set-environment "$name=$was"; fi
			[ "$name,$was" != PATH, ] || was=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
			bus "$name=$was"
		done
		# (The bus tells systemd what it is told, and cannot forget a name: an empty screen
		# would be one that nothing can be opened on.)
		ctl unset-environment $gone
		ctl stop qoo-session.target
		rm -f "$UNITS/qoo-session.target" "$UNITS/spice-vdagent.service.d/qoo.conf" \
			"$UNITS/xdg-desktop-portal-wlr.service.d/qoo.conf" "$PORTAL"
		rmdir "$UNITS/spice-vdagent.service.d" "$UNITS/xdg-desktop-portal-wlr.service.d" 2>/dev/null
		ctl daemon-reload
	fi
	rm -f "$NOW"
}

case "${1:-}" in
other) ctl is-active -q graphical-session.target && ! ctl is-active -q qoo-session.target ;;
begin) STATE=$2; begin ;;
end) STATE=$2; end "$3" ;;
*) echo "usage: session.sh other | begin STATE | end STATE DISPLAY" >&2; exit 2 ;;
esac
