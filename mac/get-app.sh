#!/bin/sh
# Fetches Qoo Mac Host as GitHub built it from this very source (.github/workflows/mac-app.yml)
# into ./build-mac/app, where bundle.sh takes it from. Needs gh, signed in.
#   sh mac/get-app.sh [OWNER/REPO]
set -eu
die() { echo "get-app: $*" >&2; exit 1; }
cd "$(dirname "$0")/.."
REPO=${1:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}
[ -z "$(git status --porcelain -- mac/host)" ] || die "mac/host has changes that are not committed"
WANT=$(git rev-parse HEAD:mac/host)
RUNS=$(gh run list -R "$REPO" -w mac-app.yml -s success -L 30 --json databaseId,headSha \
	--jq '.[] | "\(.databaseId):\(.headSha)"')
for one in $RUNS; do
	COMMIT=${one#*:}
	[ "$(git rev-parse -q --verify "$COMMIT:mac/host" 2>/dev/null)" = "$WANT" ] || continue
	T=$(mktemp -d)
	gh run download "${one%:*}" -R "$REPO" -n Qoo-Mac-Host -D "$T"
	said() { sed -n "s/.*\"$1\": \"\([0-9a-f]*\)\".*/\1/p" "$T/Qoo-Mac-Host.json"; }
	[ "$(said commit)" = "$COMMIT" ] || die "that is from another commit"
	tree=$(said tree) # (not said by those built before December 27, 2026)
	[ -z "$tree" ] || [ "$tree" = "$WANT" ] || die "that is from another mac/host"
	[ "$(said sha256)" = "$(sha256sum "$T/Qoo-Mac-Host.zip" | cut -d ' ' -f 1)" ] || die "the sum is not right"
	mkdir -p build-mac/app
	mv "$T/Qoo-Mac-Host.zip" "$T/Qoo-Mac-Host.json" build-mac/app/
	rmdir "$T"
	echo "get-app: build-mac/app/Qoo-Mac-Host.zip, built from $COMMIT"
	exit 0
done
die "GitHub has not built this mac/host (or not yet)"
