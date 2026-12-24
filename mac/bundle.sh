#!/bin/sh
# Runs inside the qoo-mac-dev container. Collects qoo-mac and the libraries it
# needs into ./dist-mac, so that it runs on this machine without them installed
# (same Ubuntu release as the container). Like ../scripts/bundle.sh.
set -e
# Beside it and then swapped in: one that is running keeps what it needs.
D=/src/dist-mac.new
rm -rf "$D"
mkdir -p "$D/bin" "$D/lib"
cp /src/build-mac/qoo-mac "$D/bin/qoo-mac"
# Every library except glibc's own, which must come from the machine.
ldd "$D/bin/qoo-mac" | awk '/=> \// {print $3}' | sort -u |
	grep -Ev '/(libc|libm|libdl|libpthread|librt|libresolv|ld-linux[^/]*)\.so' |
while read -r lib; do
	cp -L "$lib" "$D/lib/"
done
# (An old-style rpath, which counts for the libraries' libraries too. It is not
# passed on: ssh runs with the machine's own.)
patchelf --force-rpath --set-rpath '$ORIGIN/../lib' "$D/bin/qoo-mac"
rm -rf /src/dist-mac.old
[ ! -e /src/dist-mac ] || mv /src/dist-mac /src/dist-mac.old
mv "$D" /src/dist-mac
rm -rf /src/dist-mac.old
echo "bundle: $(ls /src/dist-mac/lib | wc -l) libraries, $(du -sh /src/dist-mac | cut -f1) in dist-mac/"
