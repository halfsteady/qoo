#!/bin/sh
# Draws each widget given (or all of the library) without a window: DIR gets a picture and a
# report of each.   ./shots.sh DIR [FILE…]      (LOOK=--light: in light colours)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"; out=$(cd "$1" && pwd); shift
[ $# -gt 0 ] || set -- "$here"/library/*.jsx
rm -rf "$out/in"; mkdir "$out/in"; cp "$@" "$out/in/"
run=${QOO_RUN:-}
${run:-docker run --rm} ${run:+widgets 700} -u "$(id -u):$(id -g)" -e HOME=/tmp -e TZ="${TZ:-America/Toronto}" -e QOO_WIDGETS_JS=/w/js \
	-v "$here:/w:ro" -v "$out:/out" qoo-widgets-dev sh -c 'cd /out/in; for f in *.jsx; do n=${f%.jsx}
		/w/build/qoo-widget --check --sample --shot /out/$n.png --scale '"${SCALE:-2} ${LOOK:-}"' "$f" > /out/$n.json 2> /out/$n.err || echo "$n: failed ($?)"; done'
