#!/usr/bin/env bash
# Regression test for the #41 review: when walio's rename succeeds but the
# directory fsync fails, the write must still count (OK, sequence advances),
# so a restart replays exactly what the client was told succeeded.
#
#   VITAC=... [OPT=-O2] tests/walio/dirsync.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac)}"; OPT="${OPT:-}"
CC="${CC:-$(command -v clang || command -v cc)}"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
"$CC" -O2 -shared -fPIC "$ROOT/native/walio.c" -o "$W/libwalio.so" || exit 2
"$CC" -O2 -shared -fPIC "$HERE/fail_dir_fsync.c" -o "$W/shim.so" -ldl || exit 2
cp -r "$ROOT/src" "$W/src" && cp "$ROOT/native/walback.vita" "$W/src/walback.vita"
"$VITAC" $OPT --c-lib "$W/libwalio.so" "$W/src/main.vita" -o "$W/vk" 2> "$W/build.log" || { cat "$W/build.log"; exit 2; }

want=$'OK\nOK\n2\n--- restart\n1\n2\na\nb'
fail=0
for mode in run nat; do
  if [ "$mode" = run ]; then vk=("$VITAC" run "$W/src/main.vita" --c-lib "$W/libwalio.so" --); else vk=("$W/vk"); fi
  rm -rf "$W/d"; mkdir "$W/d"
  got="$(printf 'SET a 1\nSET b 2\nGET b\n' | LD_PRELOAD="$W/shim.so" "${vk[@]}" --data "$W/d" --wal-backend=walio 2> "$W/err")
--- restart
$(printf 'GET a\nGET b\nKEYS\n' | "${vk[@]}" --data "$W/d" --wal-backend=walio)"
  if [ "$got" = "$want" ] && grep -q "written but not synced" "$W/err"; then echo "dirsync $mode: ok"
  else echo "dirsync $mode: FAILED"; echo "$got"; cat "$W/err"; fail=1; fi
done
exit $fail
