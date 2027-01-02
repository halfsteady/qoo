#!/bin/sh
# For a qoo in a virtual machine on a Mac (UTM): that Mac's own windows, in here. It asks for
# what it has to know and does the rest; once more does no harm. What stays is what setup.sh
# makes: an entry "Mac windows" in Apps, and how to get to the Mac in ~/.config/qoo.
#
#   mac/this-mac.sh [USER[@ADDRESS]]
#
# USER is who you are on the Mac. ADDRESS is only for a network in which the Mac is not the way
# out for this machine, as it is in UTM's "Shared Network" and "Emulated VLAN": with "Bridged".
set -eu
R=$(cd "$(dirname "$0")/.." && pwd)
NAME=mac # (what it is called here, and in the files)
QOO_MAC=${QOO_MAC:-$R/dist-mac/bin/qoo-mac}
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}/qoo
case "${1:-}" in -*) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;; esac
WHO=${1:-}
ADDRESS=_gateway # (the name that the system has for the way out, whatever its numbers are)
case "$WHO" in *@*) ADDRESS=${WHO##*@} WHO=${WHO%@*} ;; esac

cat <<TEXT

The windows of your Mac's apps, here in qoo.

First, at the Mac:
  1. "Qoo Mac Host" is in your Applications folder, and open.
  2. System Settings, General, Sharing: Remote Login is on, for you.

TEXT
if [ -z "$WHO" ]; then
	# (A short line to answer on: a terminal that is still finding its size breaks a long one.)
	echo "Who are you at the Mac? In Terminal there, whoami says it."
	printf 'User name: '
	read -r WHO || echo
	[ -n "$WHO" ] || { echo "Nothing was changed."; exit 1; }
fi
[ -x "$QOO_MAC" ] || sh "$R/mac/build-here.sh" --install
export QOO_MAC
PLACE=1 COMMAND=super sh "$R/mac/setup.sh" "$NAME" "$WHO@$ADDRESS"

echo
if apps=$(timeout 30 "$QOO_MAC" --list "$NAME" 2>"$CONFIG/mac.said"); then
	echo "It works. The Mac shares:"
	printf '%s\n' "${apps:-nothing yet}" | cut -f 1 | sed 's/^/  /'
	echo "They are in Apps, Mac windows."
else
	cat <<TEXT
The way to the Mac is made. Now it is for the Mac to share something: in
Qoo Mac Host add apps and switch them on. Then in its menu, at the top of the
Mac's screen: Qoo, More, Share My Apps via SSH. After that: Apps, Mac windows.

For now this came back:
TEXT
	sed 's/^/  /' "$CONFIG/mac.said"
fi
rm -f "$CONFIG/mac.said"
