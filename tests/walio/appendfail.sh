#!/usr/bin/env bash
# The pure backend must not acknowledge a write whose sync failed, and must
# leave a log that recovers to exactly the acknowledged writes. A shim makes
# the 2nd fsync on wal.log fail (the sync after the 2nd SET's append).
#
#   VITAC=... [OPT=-O2] tests/walio/appendfail.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac)}"; OPT="${OPT:-}"
CC="${CC:-$(command -v clang || command -v cc)}"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
"$CC" -O2 -shared -fPIC "$HERE/fail_log_fsync.c" -o "$W/shim.so" -ldl || exit 2
"$VITAC" $OPT "$ROOT/src/main.vita" -o "$W/vk" 2> "$W/build.log" || { cat "$W/build.log"; exit 2; }

want=$'OK\nERR\nOK\n--- restart\n1\n(nil)\n3\na\nc'
fail=0
for mode in run nat; do
  if [ "$mode" = run ]; then vk=("$VITAC" run "$ROOT/src/main.vita" --); else vk=("$W/vk"); fi
  rm -rf "$W/d"; mkdir "$W/d"
  # fsync #1 is the creation of wal.log, #2 the sync after SET a, #3 after SET b
  got="$(printf 'SET a 1\nSET b 2\nSET c 3\n' | FAIL_NTH=3 LD_PRELOAD="$W/shim.so" "${vk[@]}" --data "$W/d" 2> "$W/err" | sed 's/^ERR.*/ERR/')
--- restart
$(printf 'GET a\nGET b\nGET c\nKEYS\n' | "${vk[@]}" --data "$W/d" 2>&1)"
  if [ "$got" = "$want" ]; then echo "appendfail $mode: ok"
  else echo "appendfail $mode: FAILED"; echo "$got"; cat "$W/err"; fail=1; fi
done
exit $fail
