#!/bin/sh
# Build qoo-mac on this machine itself, without a container: for one that has what it takes to
# build qoo, such as the virtual machine for a Mac. It goes where ./dev mac bundle puts its own
# (dist-mac/bin), and uses the libraries that are installed here.
#
#   mac/build-here.sh [--install]
#
# --install gets what is missing of them with apt (sudo asks for your password).
set -eu
cd "$(dirname "$0")/.."
NEEDS="libavcodec-dev libavutil-dev libswscale-dev"
found() { pkg-config --exists libavcodec libavutil libswscale; }
if ! found && [ "${1:-}" = --install ]; then
	echo "For the pictures it needs three libraries of FFmpeg's. sudo installs them:"
	sudo apt-get update -q
	sudo apt-get install -y -q --no-install-recommends $NEEDS
fi
found || { echo "mac/build-here.sh: first sudo apt install $NEEDS" >&2; exit 1; }
B=build-mac-here # (one that a container made knows its folders by other names)
[ -e $B/build.ninja ] || meson setup $B mac/viewer >/dev/null
ninja -C $B
mkdir -p dist-mac/bin
cp $B/qoo-mac dist-mac/bin/qoo-mac.new # (one that is running keeps what it has)
mv dist-mac/bin/qoo-mac.new dist-mac/bin/qoo-mac
echo "build-here: dist-mac/bin/qoo-mac"
