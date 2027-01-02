#!/bin/sh
# Once for each Mac: how qoo gets there, and "Mac windows" in the Apps menu.
#
#   mac/setup.sh NAME USER@ADDRESS
#
# NAME is what it is called here (letters, digits, - and _). The way there is kept
# with qoo's own settings, in ~/.config/qoo: nothing in ~/.ssh is changed, but for a
# key of its own that is made there if it is missing. In the environment, if need be:
#   KEY          that key (~/.ssh/qoo-mac-window), an ed25519 one
#   FINGERPRINT  SHA256:… of the Mac, if you know it: then nothing is asked
#   QOO_MAC      the qoo-mac to start (dist-mac/bin/qoo-mac here, ./dev mac bundle)
#   HOST_PROGRAM where qoo-mac-host is on the Mac, from / or from $HOME there, for the
#                line that is printed (make -C mac/host install puts it in the usual place)
#   COMMAND      which key is Command: alt (if not said), super or ctrl
#   PLACE=1      put that line there at once: your password for the Mac is asked for, by ssh
# For the Mac that this machine runs on, as a virtual one: mac/this-mac.sh asks for all of it.
# To undo it: qoo-mac --no-launcher NAME, and delete ~/.config/qoo/mac.*
set -eu
WAS=$(umask)
umask 077 # (for what is about the way there)
die() { echo "mac/setup.sh: $*" >&2; exit 1; }
[ $# = 2 ] || { sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
NAME=$1 USER_THERE=${2%@*} ADDRESS=${2##*@}
case "$NAME" in ''|-*|*[!A-Za-z0-9_-]*) die "NAME: letters, digits, - and _ only" ;; esac
case "$2" in *@*) ;; *) die "say who logs in there: USER@ADDRESS" ;; esac
case "$USER_THERE" in ''|-*|*[!A-Za-z0-9._-]*) die "that is no user name for ssh" ;; esac
case "$ADDRESS" in ''|-*|*[!A-Za-z0-9.:_-]*) die "that is no address" ;; esac
KEY=${KEY:-$HOME/.ssh/qoo-mac-window}
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}/qoo
QOO_MAC=${QOO_MAC:-$(cd "$(dirname "$0")/.." && pwd)/dist-mac/bin/qoo-mac}
[ -x "$QOO_MAC" ] || die "there is no $QOO_MAC: ./dev mac bundle makes it"
COMMAND=${COMMAND:-alt}
case "$COMMAND" in alt|super|ctrl) ;; *) die "COMMAND: alt, super or ctrl" ;; esac
case "$KEY$CONFIG" in *[\"\\%]*|*'
'*) die "a folder with such a name cannot be written down for ssh" ;; esac
APP='/Applications/Qoo Mac Host.app/Contents/MacOS/qoo-mac-host'
ELSE=$APP # (where it may be as well, for all users of the Mac)
[ -z "${HOST_PROGRAM:-}" ] || ELSE=
HOST_PROGRAM=${HOST_PROGRAM:-'$HOME'$APP}
case "$HOST_PROGRAM" in *[\"\\\`]*|*'
'*) die "HOST_PROGRAM: no quotes, backslashes or backticks" ;; '$HOME/'*|/*) ;; *) die "HOST_PROGRAM: from / or from \$HOME" ;; esac
case "${HOST_PROGRAM#\$HOME}" in *'$'*) die "HOST_PROGRAM: \$HOME at the start, and no other \$" ;; esac
# What is taken away at the Mac goes by this key. So it has to be one, all of it, and of the one
# kind that there is a line for. (What it is called may be anything, and so may be in other lines.)
its_key() {
	[ -r "$KEY.pub" ] || die "there is no $KEY.pub. This makes it: ssh-keygen -y -f '$KEY' >'$KEY.pub'"
	KIND='' PUBLIC='' CALLED=''
	read -r KIND PUBLIC CALLED <"$KEY.pub" || :
	case "$PUBLIC" in *[!A-Za-z0-9+/]*) KIND= ;; AAAAC3NzaC1lZDI1NTE5AAAAI*) ;; *) KIND= ;; esac
	[ "$KIND ${#PUBLIC}" = "ssh-ed25519 68" ] ||
		die "$KEY.pub is no ed25519 key. KEY can be a file that is not there yet: then one is made"
}
if [ -e "$KEY" ]; then
	its_key
elif [ -e "$KEY.pub" ]; then
	die "there is a $KEY.pub, but not the $KEY that goes with it"
fi
mkdir -p "$CONFIG"

# Is it that Mac? Its key says so, once somebody has compared it.
FOUND=$(mktemp "$CONFIG/mac.new.XXXXXX")
trap 'rm -f "$FOUND"' EXIT
ssh-keyscan -T 5 -t ed25519 "$ADDRESS" 2>/dev/null >"$FOUND" || true
[ -s "$FOUND" ] || die "$ADDRESS does not answer. At the Mac: System Settings, General, Sharing, Remote Login"
SEEN=$(ssh-keygen -lf "$FOUND" | awk '{ print $2; exit }')
if [ -n "${FINGERPRINT:-}" ]; then
	[ "$SEEN" = "$FINGERPRINT" ] || die "that is not the Mac you mean: its key is $SEEN. Nothing was changed"
else
	echo "What answers there has this key:"
	echo "  $SEEN"
	echo "In Terminal at the Mac, this has to say the same:"
	echo "  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub"
	printf 'Does it? Then type yes: '
	read -r answer || echo
	[ "${answer:-}" = yes ] || die "nothing was changed"
fi

[ -e "$KEY" ] || { mkdir -p "$(dirname "$KEY")"; ssh-keygen -q -t ed25519 -N '' -C "qoo Mac windows" -f "$KEY"; }
its_key

# Its lines, in place of those it had. (Those of other Macs stay.)
touch "$CONFIG/mac.ssh" "$CONFIG/mac.known_hosts"
OTHERS=$(awk -v name="$NAME" '$1 == "Host" { ours = $2 == name } !ours' "$CONFIG/mac.ssh")
KNOWN=$(awk -v name="$NAME" '$1 != name' "$CONFIG/mac.known_hosts")
put() { # all of it or nothing
	cat >"$1.new" && mv "$1.new" "$1"
}
{
	[ -z "$KNOWN" ] || printf '%s\n' "$KNOWN"
	awk -v name="$NAME" '!/^#/ && NF >= 3 { print name, $2, $3; exit }' "$FOUND"
} | put "$CONFIG/mac.known_hosts"
{
	[ -z "$OTHERS" ] || printf '%s\n' "$OTHERS"
	cat <<EOF
Host $NAME
	HostName $ADDRESS
	User $USER_THERE
	HostKeyAlias $NAME
	UserKnownHostsFile "$CONFIG/mac.known_hosts"
	GlobalKnownHostsFile /dev/null
	StrictHostKeyChecking yes
	HostKeyAlgorithms ssh-ed25519
	IdentityFile "$KEY"
	IdentitiesOnly yes
	BatchMode yes
	ForwardAgent no
EOF
} | put "$CONFIG/mac.ssh"
entry() { (umask "$WAS"; exec "$QOO_MAC" --command "$COMMAND" --menu "$NAME"); }
START='restrict,command="exec \"' # (then the program)
END="\\\" --stdio\" ssh-ed25519 $PUBLIC"
line() { printf '%s\n' "$START$1$END${CALLED:+ $CALLED}"; }

# What is done at the Mac, for a plain sh, whatever shell they have there; and it begins once all of
# it has arrived. A line is taken away only if it is one of these for this very key. Nothing else in
# that file is touched, and if nothing is to be taken away it is only added to.
give() { printf 'IFS= read -r %s <<\\THAT\n%s\nTHAT\n' "$1" "$2"; }
at_the_mac() {
	give line "$(line "$HOST_PROGRAM")"
	give other "$(line "${ELSE:-$HOST_PROGRAM}")"
	give start "$START"
	give end "$END"
	give key "ssh-ed25519 $PUBLIC"
	give app "$APP"
	cat <<'THERE'
ours() {
	rest=${was#"$start"}
	[ "$rest" != "$was" ] || return 1
	program=${rest%%"$quote"*} # (there is no quote in it, see HOST_PROGRAM)
	rest=${rest#"$program"}
	case "$rest" in "$end"|"$end "*) return 0 ;; esac
	return 1
}
others() {
	while IFS= read -r was || [ -n "$was" ]; do
		ours || printf '%s\n' "$was" || return 1
	done <$file
}
place() {
	umask 077
	LC_ALL=C quote='\"' file=.ssh/authorized_keys had=0 same=
	export LC_ALL
	cd && mkdir -p .ssh || return 1
	[ -x "$HOME$app" ] || [ ! -x "$app" ] || line=$other
	if [ -e $file ]; then
		while IFS= read -r was || [ -n "$was" ]; do
			if ours; then
				had=$((had + 1))
				[ "$was" != "$line" ] || same=yes
				continue
			fi
			case "$was" in '#'*) ;; *"$key"*) return 3 ;; esac
		done <$file || return 1
	fi
	if [ $had = 0 ]; then
		# (What has no end of line gets one.)
		[ ! -s $file ] || [ -z "$(tail -c 1 $file)" ] || echo >>$file || return 1
		printf '%s\n' "$line" >>$file
	elif [ $had != 1 ] || [ -z "$same" ]; then
		new=$file.qoo.$$
		{ others && printf '%s\n' "$line"; } >$new || { rm -f $new; return 1; }
		cat $new >$file && rm -f $new # (if this fails, all of it is in there)
	fi
}
place
THERE
}
if [ -n "${PLACE:-}" ]; then
	# (Is it there from before, and does it start something? 255 is ssh's own word, 126 and 127
	# are the shell's: the app is not where the line says.)
	came=0
	timeout 20 ssh -F "$CONFIG/mac.ssh" -- "$NAME" </dev/null >/dev/null 2>&1 || came=$?
	case $came in 126|127|255)
		echo
		echo "Now ssh asks for the password of $USER_THERE on the Mac: once, and it is not kept."
		echo "It puts a line there that lets this machine start Qoo Mac Host, and nothing else."
		echo "(To see that line and put it there yourself, leave the password empty.)"
		# (Of the two lines, the one for where the app is.)
		came=0
		at_the_mac | ssh -F "$CONFIG/mac.ssh" -o BatchMode=no -o PubkeyAuthentication=no -- "$NAME" \
			"exec sh" || came=$?
		case $came in
		0) ;;
		3) die "~/.ssh/authorized_keys at the Mac has a line of another kind for this same key,
$KEY.pub. The first line for a key is the one that counts, so nothing was changed there.
Take that line away, or use another key for this. (KEY can be a file that is not there yet:
then one is made.)" ;;
		*) die "the line is not at the Mac. In Terminal there, put it into ~/.ssh/authorized_keys:

$(line "$HOST_PROGRAM")

Then start this once more: it finds the line, and asks for no password." ;;
		esac
	esac
	entry >/dev/null # (not before: it would be there, and get nowhere)
	exit 0
fi
entry
[ "${QUIET:-}" ] || cat <<EOF

At the Mac, this one line in ~/.ssh/authorized_keys lets this key start the host
and nothing else:

$(line "$HOST_PROGRAM")
EOF
