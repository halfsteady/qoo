#!/bin/sh
# Runs inside the qoo-widgets-dev container. Collects the widgets, what runs them and the
# libraries it needs into ./dist-widgets, so that they run on this machine without those
# installed (same Ubuntu release as the container). Like ../scripts/bundle.sh.
set -e
# Beside it and then swapped in: one that is running keeps what it needs.
D=/src/dist-widgets.new
W=/src/widgets
rm -rf "$D"
mkdir -p "$D/bin" "$D/lib" "$D/share/qoo-widgets/hub"
cp $W/build/qoo-widget "$D/bin/qoo-widget"
ldd "$D/bin/qoo-widget" | awk '/=> \// {print $3}' | sort -u |
	grep -Ev '/(libc|libm|libdl|libpthread|librt|libresolv|ld-linux[^/]*)\.so' |
while read -r lib; do
	cp -L "$lib" "$D/lib/"
done
patchelf --force-rpath --set-rpath '$ORIGIN/../lib' "$D/bin/qoo-widget"
S=$D/share/qoo-widgets
cp $W/qoo-widgets $W/API.md "$S/"
cp $W/hub/*.py "$S/hub/"
cp -r $W/library $W/licences "$S/"
cp $W/js/*.js $W/js/*.jsx /opt/qoo-widgets/share/icons.txt /opt/qoo-widgets/share/InterVariable.ttf "$S/"
ln -s ../share/qoo-widgets/qoo-widgets "$D/bin/qoo-widgets"
rm -rf /src/dist-widgets.old
[ ! -e /src/dist-widgets ] || mv /src/dist-widgets /src/dist-widgets.old
mv "$D" /src/dist-widgets
rm -rf /src/dist-widgets.old
echo "bundle: $(ls /src/dist-widgets/lib | wc -l) libraries, $(du -sh /src/dist-widgets | cut -f1) in dist-widgets/"
