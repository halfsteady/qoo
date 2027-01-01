#!/bin/bash
# One Linux job. Each worker has its own network namespace and picture directory.
set -euo pipefail
suite=$1
part=$2
count=$3
shift 3
# Locally a runner with a shared memory budget can stand in for docker run.
if (( !$# )); then set -- docker run --rm --init --network none; fi
runner=("$@" --cpus 4 --shm-size 512m -u "$(id -u):$(id -g)" -e HOME=/tmp/home
        -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD:/src" -w /src)
out=build/ci
mkdir -p "$out"

# Keep output from each command, including the traceback or build error.
check() {
    local label=$1
    shift
    if ! "${runner[@]}" "$@" 2>&1 | tee "$out/$label.log"; then
        echo "$label" >> "$out/failed"
        return 1
    fi
}

if [[ $suite == page ]]; then
    status=0
    for script in collaboration/door/page/tests/*.cjs; do
        name=$(basename "$script" .cjs)
        check "$name" -e QOO_PREVIEW=/src/$out -e SNAPSHOTS=1 qoo-page-dev node "$script" || status=1
    done
    exit "$status"
fi

# The runner's numeric user owns the checkout. On hosted runners that user
# can be absent from Ubuntu's account list, which stops D-Bus from starting.
account() {
    local file=$1 number=$2 entry=$3
    "${runner[@]}" qoo-dev cat "/etc/$file" > "$out/$file"
    if ! grep -q "^[^:]*:[^:]*:$number:" "$out/$file"; then
        echo "$entry" >> "$out/$file"
        runner+=(-v "$PWD/$out/$file:/etc/$file:ro")
    fi
}
account passwd "$(id -u)" "qoo-test:x:$(id -u):$(id -g)::/tmp/home:/bin/sh"
account group "$(id -g)" "qoo-test:x:$(id -g):"

check build qoo-dev sh -ec 'meson setup --werror build && ninja -C build -j4'
status=0
image=qoo-dev
pictures=tests/out
options=()
case "$suite" in
    qoo)
        if [[ $part == 1 ]]; then
            check runner "$image" python3 -Bu tests/check-run.py || status=1
        fi ;;
    viewer)
        image=qoo-mac-dev
        pictures=mac/tests/out
        options=(--mac)
        check viewer "$image" sh -ec 'meson setup --werror build-mac mac/viewer && ninja -C build-mac -j4'
        check units "$image" meson test -C build-mac --no-rebuild --print-errorlogs || status=1 ;;
    widgets)
        image=qoo-widgets-dev
        check widgets "$image" sh -ec 'meson setup --werror widgets/build widgets && ninja -C widgets/build -j4'
        check trials -e JOBS=2 -e PART="$part" -e PARTS="$count" -e OUT=/src/$out/widgets "$image" python3 -Bu widgets/tests/run.py
        exit 0 ;;
    *) exit 2 ;;
esac

parts=(python3 -Bu tests/parts.py)
check plan "$image" "${parts[@]}" plan "$out/run" "${options[@]}" --shard "$part" "$count"
mkdir -p "$pictures"
workers=()
for n in 1 2; do
    mkdir -p "$out/worker-$n"
    check "worker-$n" -v "$PWD/$out/worker-$n:/src/$pictures" "$image" \
        "${parts[@]}" work "$out/run" "${options[@]}" &
    workers+=("$!")
done
for pid in "${workers[@]}"; do
    wait "$pid" || status=1
done
check results "$image" "${parts[@]}" check "$out/run" || status=1
exit "$status"
