#!/bin/sh
# Fetches Qoo Mac Host as GitHub built it from this very source (.github/workflows/mac-app.yml)
# into ./build-mac/app, where bundle.sh takes it from. Needs gh, signed in. If a signed copy of
# it is among the releases (sign-app.sh puts it there, as a draft at first), it takes that one.
#   sh mac/get-app.sh [OWNER/REPO]
#   QOO_APP=main sh mac/get-app.sh    what was built on main, not signed: for sign-app.sh
set -eu
die() { echo "get-app: $*" >&2; exit 1; }
cd "$(dirname "$0")/.."
REPO=${1:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}
[ -z "$(git status --porcelain -- mac/host)" ] || die "mac/host has changes that are not committed"
WANT=$(git rev-parse HEAD:mac/host)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
said() { sed -n "s/.*\"$1\": \"\{0,1\}\([0-9a-z]*\).*/\1/p" "$T/Qoo-Mac-Host.json"; }
sum() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d ' ' -f 1; }
again() { # COMMAND...: three tries, for a line that breaks now and then
	for pause in 2 5; do "$@" && return; echo "get-app: once more" >&2; sleep $pause; done
	"$@"
}
take() { # SIGNED
	[ "$(said tree)" = "$WANT" ] || die "that is from another mac/host"
	[ "$(said signed)" = "$1" ] || die "that should say signed: $1"
	[ "$(said sha256)" = "$(sum "$T/Qoo-Mac-Host.zip")" ] || die "the sum is not right"
	mkdir -p build-mac/app
	mv "$T/Qoo-Mac-Host.zip" "$T/Qoo-Mac-Host.json" build-mac/app/
}

TAG=mac-app-$(echo "$WANT" | cut -c 1-12)
there() { # is there a signed one? Whoever cannot tell does not hand out the other instead
	told=$(gh release view "$TAG" -R "$REPO" 2>&1) || case $told in
	*"release not found"*) told= ;;
	*) echo "$told" >&2; return 1 ;;
	esac
}
told=
[ "${QOO_APP:-}" = main ] || again there || die "GitHub does not say whether there is a signed one"
if [ -n "$told" ]; then
	again gh release download "$TAG" -R "$REPO" --clobber -p 'Qoo-Mac-Host.*' -D "$T"
	take true
	echo "get-app: build-mac/app/Qoo-Mac-Host.zip, signed ($TAG)"
	exit 0
fi
RUNS=$(again gh run list -R "$REPO" -w mac-app.yml -s success ${QOO_APP:+-b "$QOO_APP"} -L 30 --json databaseId,headSha \
	--jq '.[] | "\(.databaseId):\(.headSha)"')
for one in $RUNS; do
	COMMIT=${one#*:}
	[ "$(git rev-parse -q --verify "$COMMIT:mac/host" 2>/dev/null)" = "$WANT" ] || continue
	again gh run download "${one%:*}" -R "$REPO" -n Qoo-Mac-Host -D "$T"
	[ "$(said commit)" = "$COMMIT" ] || die "that is from another commit"
	take false
	echo "get-app: build-mac/app/Qoo-Mac-Host.zip, built from $COMMIT, not signed"
	exit 0
done
die "GitHub has not built this mac/host (or not yet)"
