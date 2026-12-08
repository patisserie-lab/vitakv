#!/usr/bin/env bash
# Builds libwalio.so and runs walio_demo.vita in both modes; outputs and the
# resulting WAL must match.   VITAC=/path/to/vitac ./ffi/test_walio.sh
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"; VITAC="${VITAC:-vitac}"; W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
cc -O2 -shared -fPIC "$HERE/walio.c" -o "$W/libwalio.so"
"$VITAC" "$HERE/walio_demo.vita" --c-lib "$W/libwalio.so" -o "$W/demo"
mkdir "$W/r" "$W/n"
(cd "$W/r" && "$VITAC" run "$HERE/walio_demo.vita" --c-lib "$W/libwalio.so" > out)
(cd "$W/n" && "$W/demo" > out)
printf 'ok\nok\nerr No such file or directory\n' > "$W/want"
printf 'SET a 1\nSET b 2\n' > "$W/wal"
for m in r n; do diff -u "$W/want" "$W/$m/out"; diff -u "$W/wal" "$W/$m/demo.wal"; done
echo "walio: ok (interpreter and native)"
