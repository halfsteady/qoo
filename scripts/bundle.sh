#!/bin/sh
# Runs inside the dev container. Collects qoo, a terminal and every shared
# library they need into ./dist, so qoo can run on a machine that has none of
# the Wayland libraries installed (same Ubuntu release as the container).
set -e
D=/src/dist
rm -rf "$D"
mkdir -p "$D/bin" "$D/lib" "$D/share/fonts" "$D/etc/fonts" "$D/share/libinput"

cp /src/build/qoo "$D/bin/qoo"
cp /src/tools/qooctl "$D/bin/qooctl"
for tool in foot grim; do
	cp "$(command -v $tool)" "$D/bin/$tool"
done

# Every dependency except glibc itself, which must come from the host.
for bin in "$D"/bin/qoo "$D"/bin/foot "$D"/bin/grim; do
	ldd "$bin" | awk '/=> \// {print $3}'
done | sort -u | grep -Ev '/(libc|libm|libdl|libpthread|librt|libresolv|ld-linux[^/]*)\.so' |
while read -r lib; do
	cp -L "$lib" "$D/lib/"
done

cp /usr/share/fonts/truetype/dejavu/*.ttf "$D/share/fonts/"
cp -r /usr/share/libinput/. "$D/share/libinput/"
cat > "$D/etc/fonts/fonts.conf" <<'CONF'
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <dir prefix="relative">../../share/fonts</dir>
  <cachedir prefix="xdg">fontconfig</cachedir>
  <alias><family>monospace</family><prefer><family>DejaVu Sans Mono</family></prefer></alias>
  <alias><family>sans-serif</family><prefer><family>DejaVu Sans</family></prefer></alias>
</fontconfig>
CONF
cat > "$D/etc/foot.ini" <<'CONF'
[main]
term=xterm-256color
font=DejaVu Sans Mono:size=11
CONF
echo "bundle: $(ls "$D/lib" | wc -l) libraries, $(du -sh "$D" | cut -f1) in dist/"
