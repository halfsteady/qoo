#!/bin/sh
# Builds what runs the widgets, in its image, into widgets/build. (See Dockerfile.)
set -eu
cd "$(dirname "$0")/.."
run=${QOO_RUN:-}
${run:-docker run --rm} ${run:+widgets 900} -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/src" -w /src/widgets qoo-widgets-dev sh -c \
	'[ -d build ] || meson setup build >/dev/null; ninja -C build 2>&1 | grep -v "^\[\|^ninja: Entering" || true; test -x build/qoo-widget'
