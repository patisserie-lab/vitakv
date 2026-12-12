#!/usr/bin/env bash
# Replication end-to-end tests (M5, #37): tests/repl/repl_test.py against a
# leader and followers. Self-contained, for CI to call (#38).
#
#   VITAC=/path/to/vitac [MODE=native|run] [OPT=-O2] [WALIO=1] [ROUNDS=3] [SEED=n] tests/repl/run_repl_tests.sh
#
# MODE=native (default) builds vitakv-server (OPT, default -O2); MODE=run uses
# the interpreter. WALIO=1 uses the walio backend (native/README.md).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/debug/vitac)}"
MODE="${MODE:-native}"; OPT="${OPT:--O2}"; ROUNDS="${ROUNDS:-3}"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
SRC="$ROOT/src"; clib=(); extra=""
if [ "${WALIO:-0}" = 1 ]; then
  CC="${CC:-$(command -v clang || command -v cc)}"
  "$CC" -O2 -shared -fPIC "$ROOT/native/walio.c" -o "$WORK/libwalio.so" || exit 2
  cp -r "$ROOT/src" "$WORK/src" && cp "$ROOT/native/walback.vita" "$WORK/src/walback.vita"
  SRC="$WORK/src"; clib=(--c-lib "$WORK/libwalio.so"); extra=" --wal-backend=walio"
fi
case "$MODE" in
  native) "$VITAC" $OPT "${clib[@]}" "$SRC/server.vita" -o "$WORK/vitakv-server" || exit 2
          server="$WORK/vitakv-server$extra" ;;
  run)    server="$VITAC run $SRC/server.vita ${clib[*]:-} --$extra" ;;
  *) echo "MODE must be native or run"; exit 2 ;;
esac
echo "== replication: MODE=$MODE OPT=$OPT WALIO=${WALIO:-0}"
seed=(); [ -n "${SEED:-}" ] && seed=(--seed "$SEED")
python3 "$HERE/repl_test.py" --server "$server" --rounds "$ROUNDS" "${seed[@]}"
