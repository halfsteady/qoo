#!/bin/sh
# Runs inside the dev container. Collects qoo, a terminal and every shared
# library they need into ./dist, so qoo can run on a machine that has none of
# the Wayland libraries installed (same Ubuntu release as the container).
set -e
# Put together beside it and swapped in at the end: a qoo that is running from
# ./dist keeps what it needs, and one that cannot be built leaves the old one.
D=/src/dist.new
rm -rf "$D"
mkdir -p "$D/bin" "$D/lib" "$D/share/fonts" "$D/etc/fonts" "$D/share/libinput"

cp /src/build/qoo "$D/bin/qoo"
cp /src/tools/qooctl "$D/bin/qooctl"
cp /src/tools/qoo-mcp "$D/bin/qoo-mcp"
cp /src/scripts/qoo-app "$D/bin/qoo-app"
cp /src/scripts/qoo-share "$D/bin/qoo-share"
cp /src/scripts/qoo-at-login "$D/bin/qoo-at-login"
cp /src/scripts/qoo-apart "$D/bin/qoo-apart"
cp /src/scripts/qoo-door "$D/bin/qoo-door"
cp /src/scripts/qoo-gate "$D/bin/qoo-gate"
cp /src/scripts/qoo_log.py "$D/bin/qoo_log.py"
cp /src/scripts/qoo_origin.py "$D/bin/qoo_origin.py"
mkdir -p "$D/share/qoo/door"
for file in index.html page.css page.js mac.html mac.css mac.js; do
	cp "/src/collaboration/door/page/$file" "$D/share/qoo/door/"
done
tools="foot grim"
# (What draws the icons that are SVG files, see src/svg.c. Without it they are letters.)
! command -v rsvg-convert >/dev/null || tools="$tools rsvg-convert"
for tool in $tools; do
	cp "$(command -v $tool)" "$D/bin/$tool"
done

# Every dependency except glibc itself, which must come from the host.
for bin in qoo $tools; do
	ldd "$D/bin/$bin" | awk '/=> \// {print $3}'
done | sort -u | grep -Ev '/(libc|libm|libdl|libpthread|librt|libresolv|ld-linux[^/]*)\.so' |
	# PAM and systemd too: the machine's own match its modules and its bus.
	grep -Ev '/(libpam|libsystemd)\.so' |
while read -r lib; do
	cp -L "$lib" "$D/lib/"
done

# These programs find the bundled libraries by themselves (an rpath
# relative to where they sit), so nothing has to be put in the environment:
# whatever qoo starts, a program installed on the machine included, runs with
# the machine's own libraries and not these.
for bin in qoo $tools; do
	patchelf --force-rpath --set-rpath '$ORIGIN/../lib' "$D/bin/$bin"
done

cp /usr/share/fonts/truetype/dejavu/*.ttf "$D/share/fonts/"
cp -r /usr/share/libinput/. "$D/share/libinput/"
cp -r /src/share/. "$D/share/"
cat > "$D/etc/fonts/fonts.conf" <<'CONF'
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <!-- The machine's own fonts and settings, if it has any, and then ours. -->
  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>
  <dir prefix="relative">../../share/fonts</dir>
  <cachedir prefix="xdg">fontconfig</cachedir>
  <alias><family>monospace</family><prefer><family>DejaVu Sans Mono</family></prefer></alias>
  <alias><family>sans-serif</family><prefer><family>DejaVu Sans</family></prefer></alias>
  <alias><family>Sans</family><prefer><family>DejaVu Sans</family></prefer></alias>
  <alias><family>Monospace</family><prefer><family>DejaVu Sans Mono</family></prefer></alias>
</fontconfig>
CONF
cat > "$D/etc/foot.ini" <<'CONF'
[main]
term=xterm-256color
font=DejaVu Sans Mono:size=11
CONF
# Launcher entries for the container's graphical apps: on the real machine
# they run through qoo-app (see scripts/qoo-app).
mkdir -p "$D/share/applications" "$D/share/icons/hicolor/48x48/apps"
for desktop in /usr/share/applications/*.desktop; do
	grep -q '^Terminal=true' "$desktop" && continue
	grep -q '^NoDisplay=true' "$desktop" && continue
	exe=$(sed -n 's/^Exec=\([^ ]*\).*/\1/p' "$desktop" | head -1)
	case "$exe" in foot*|"") continue ;; esac   # the bundle has its own terminal
	sed 's/^Exec=/Exec=qoo-app /; /^TryExec=/d; /^DBusActivatable=/d' "$desktop" \
		> "$D/share/applications/$(basename "$desktop")"
	icon=$(sed -n 's/^Icon=//p' "$desktop" | head -1)
	for size in 48x48 64x64 128x128; do
		if [ -f "/usr/share/icons/hicolor/$size/apps/$icon.png" ]; then
			cp "/usr/share/icons/hicolor/$size/apps/$icon.png" \
				"$D/share/icons/hicolor/48x48/apps/"
			continue 2
		fi
	done
	if [ -f "/usr/share/icons/hicolor/scalable/apps/$icon.svg" ]; then
		mkdir -p "$D/share/icons/hicolor/scalable/apps"
		cp "/usr/share/icons/hicolor/scalable/apps/$icon.svg" "$D/share/icons/hicolor/scalable/apps/"
	fi
done

cp /usr/share/icons/hicolor/48x48/apps/foot.png "$D/share/icons/hicolor/48x48/apps/"

rm -rf /src/dist.old
[ ! -e /src/dist ] || mv /src/dist /src/dist.old
mv "$D" /src/dist
rm -rf /src/dist.old
echo "bundle: $(ls /src/dist/lib | wc -l) libraries, $(du -sh /src/dist | cut -f1) in dist/"
