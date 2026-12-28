#!/bin/sh
# Signs Qoo Mac Host with your Developer ID and has Apple check it, so that any Mac opens it
# like any other app and its access stays after an update.
#   sh mac/sign-app.sh [--profile NAME] [--from FOLDER] [--try]
#
# For Terminal on the Mac whose keychain has your "Developer ID Application" certificate, and
# what "xcrun notarytool store-credentials qoo" has put there (--profile: another name than qoo).
# macOS asks before codesign may use the key. Choose Allow, not Always Allow: then nothing on
# this Mac signs in your name without asking you.
#
# It takes what GitHub built on main from this very mac/host (get-app.sh), builds nothing itself,
# and leaves the signed app in build-mac/signed and as a draft among the releases on GitHub.
# Only those who may push there see a draft. On the machine with qoo get-app.sh takes it.
#   --from FOLDER   the app is there (Qoo-Mac-Host.zip and .json); no draft is made. Only for a
#                   folder you trust: nothing but the .json beside it says what the app is
#   --try           with no certificate and without Apple, to see that the rest goes well; no draft
set -eu
die() { echo "sign-app: $*" >&2; exit 1; }
PROFILE=qoo FROM='' TRY=''
while [ $# -gt 0 ]; do
	case $1 in
	--profile) PROFILE=${2:?}; shift 2 ;;
	--from) FROM=$(cd "${2:?}" && pwd); shift 2 ;;
	--try) TRY=1; shift ;;
	*) die "see the top of this file" ;;
	esac
done
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || die "this is for a Mac"
APP="Qoo Mac Host.app" JSON=Qoo-Mac-Host.json ZIP=Qoo-Mac-Host.zip
WHO=-
if [ -z "$TRY" ]; then
	# (its name is not shown: yours is in it)
	WHO=$(security find-identity -v -p codesigning |
		sed -n 's/^.*) \([0-9A-F]\{40\}\) "Developer ID Application: .*$/\1/p' | sort -u)
	case $(printf %s "$WHO" | grep -c .) in
	1) ;;
	0) die "there is no Developer ID Application certificate with its key in this keychain" ;;
	*) die "there is more than one Developer ID Application certificate in this keychain" ;;
	esac
	xcrun notarytool history --keychain-profile "$PROFILE" --output-format json >/dev/null ||
		die "Apple does not take the sign-in kept as $PROFILE (xcrun notarytool store-credentials $PROFILE)"
	echo "Your certificate is there, and Apple knows you."
fi
PUBLISH=''
if [ -z "$FROM" ]; then
	QOO_APP=main sh mac/get-app.sh
	FROM=$PWD/build-mac/app PUBLISH=1
fi

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
said() { plutil -extract "$1" raw "$FROM/$JSON"; }
[ "$(said sha256)" = "$(shasum -a 256 "$FROM/$ZIP" | cut -d ' ' -f 1)" ] || die "the sum is not right"
[ "$(said signed)" = false ] || die "that one is signed already"
ditto -x -k "$FROM/$ZIP" "$T/app"
codesign --verify --deep --strict "$T/app/$APP"
[ "$(plutil -extract QooSource raw "$T/app/$APP/Contents/Info.plist")" = "$(said tree)" ] || die "the app is from another source"

[ -n "$TRY" ] || echo "Signing it. macOS asks for the key, maybe more than once: choose Allow."
# The same two as in host/Makefile, the inner one first.
for part in "$T/app/$APP/Contents/MacOS/qoo-mac-host" "$T/app/$APP"; do
	codesign --force --options runtime "--timestamp${TRY:+=none}" --sign "$WHO" "$part"
done
codesign --verify --deep --strict "$T/app/$APP"
if [ -z "$TRY" ]; then
	# What Apple has for Developer ID Application, and nothing else.
	codesign --verify -R='anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists and certificate leaf[field.1.2.840.113635.100.6.1.13] exists' "$T/app/$APP"
	ditto -c -k --keepParent "$T/app/$APP" "$T/send.zip"
	echo "Apple checks it now. That mostly takes a few minutes."
	sent=0
	xcrun notarytool submit "$T/send.zip" --keychain-profile "$PROFILE" --wait --timeout 30m \
		--output-format json >"$T/told.json" || sent=$?
	told() { plutil -extract "$1" raw "$T/told.json" 2>/dev/null || echo "not known"; }
	case "$(told status)/$sent" in
	Accepted/0) ;;
	Invalid/*|Rejected/*)
		xcrun notarytool log "$(told id)" --keychain-profile "$PROFILE" || :
		die "Apple did not accept it. Why is above" ;;
	*) die "no answer from Apple (status: $(told status), submission: $(told id), notarytool ended with $sent).
Apple may still be at it: xcrun notarytool info $(told id) --keychain-profile $PROFILE. Or start this again later" ;;
	esac
	xcrun stapler staple -q "$T/app/$APP"
	spctl --assess --type execute "$T/app/$APP" || die "this Mac would not open it"
fi

mkdir "$T/out" "$T/again"
# (Without what this Mac notes about its files: that would come as ._ files beside them.)
ditto -c -k --norsrc --noextattr --keepParent "$T/app/$APP" "$T/out/$ZIP"
sum=$(shasum -a 256 "$T/out/$ZIP" | cut -d ' ' -f 1)
sed "s/\"sha256\": \"[0-9a-f]*\"/\"sha256\": \"$sum\"/${TRY:-; s/\"signed\": false/\"signed\": true/}" "$FROM/$JSON" >"$T/out/$JSON"
# What somebody gets who downloads it: that has to be right.
[ "$(plutil -extract sha256 raw "$T/out/$JSON")" = "$sum" ]
ditto -x -k "$T/out/$ZIP" "$T/again"
codesign --verify --deep --strict "$T/again/$APP"
if [ -n "$TRY" ]; then echo "sign-app: tried, and nothing is signed"; exit 0; fi
[ "$(plutil -extract signed raw "$T/out/$JSON")" = true ]
xcrun stapler validate -q "$T/again/$APP"
mkdir -p build-mac/signed
mv "$T/out/$ZIP" "$T/out/$JSON" build-mac/signed/
echo "Signed, and Apple has accepted it: build-mac/signed/$ZIP"
[ -n "$PUBLISH" ] || exit 0

# (get-app.sh looks for this name, too)
TAG=mac-app-$(said tree | cut -c 1-12)
draft() {
	is=$(gh release view "$TAG" --json isDraft --jq .isDraft 2>&1) || :
	case $is in
	true) gh release upload "$TAG" --clobber "build-mac/signed/$ZIP" "build-mac/signed/$JSON" ;;
	false) die "$TAG is out already, and stays as it is" ;;
	*"release not found"*)
		gh release create "$TAG" --draft --target "$(said commit)" --title "Qoo Mac Host, $(said built)" \
			--notes "For Macs with Apple silicon and macOS $(said least) or later. Open the zip and drag the app into Applications." \
			"build-mac/signed/$ZIP" "build-mac/signed/$JSON" >/dev/null ;;
	*) echo "$is" >&2; return 1 ;;
	esac
}
for pause in 3 10 0; do
	if draft; then echo "It is a draft on GitHub, for you only: $TAG"; exit 0; fi
	sleep $pause
done
die "GitHub did not take it. The signed app stays in build-mac/signed"
