#!/usr/bin/env bash
# kill -9 crash test (issue #18). Exit 0 when every OK'd write survived.
#
#   VITAC=/path/to/vitac  (default: vitac on PATH)
#   MODE=native|run       (default native; run = interpreter, `vitac run`)
#   OPT=-O2               (native only)
#   ITERATIONS=100        rounds (one kill -9 per round)
#   SEED=<int>            default: random; always printed, failures reproduce with it
#   OPS=3000 MAX_DELAY=0.01|0.4   burst size and max seconds before the kill
#   WALIO=1               use the walio backend (native/walio.c, --wal-backend=walio, VN-024)
#   ARTIFACTS=DIR         on failure, copy the data dir, burst, SEED and commit here
#   TARGET=cli|server     cli (default): stdin vitakv, strings only (kill9.py);
#                         server: vitakv-server over TCP with every M3 type
#                         and long TTLs (kill9_server.py, #31; OPS=1500,
#                         MAX_DELAY 0.05 native / 0.25 interpreter)
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo vitac)}"
MODE="${MODE:-native}"; OPT="${OPT:--O2}"
ITERATIONS="${ITERATIONS:-100}"; SEED="${SEED:-$RANDOM$RANDOM}"; TARGET="${TARGET:-cli}"
# The interpreter needs ~0.1s to start, so it gets a longer window.
if [ "$TARGET" = server ]; then
  OPS="${OPS:-1500}"
  if [ "$MODE" = run ]; then MAX_DELAY="${MAX_DELAY:-0.25}"; else MAX_DELAY="${MAX_DELAY:-0.05}"; fi
else
  OPS="${OPS:-3000}"
  if [ "$MODE" = run ]; then MAX_DELAY="${MAX_DELAY:-0.4}"; else MAX_DELAY="${MAX_DELAY:-0.01}"; fi
fi
echo "run_crash: TARGET=$TARGET MODE=$MODE WALIO=${WALIO:-0} OPT=$OPT MAX_DELAY=$MAX_DELAY ITERATIONS=$ITERATIONS SEED=$SEED"
common=(--rounds "$ITERATIONS" --seed "$SEED" --ops "$OPS" --max-delay "$MAX_DELAY")
[ -n "${ARTIFACTS:-}" ] && common+=(--artifacts "$ARTIFACTS")
SRC="$ROOT/src"; TMP="$(mktemp -d)"; clib=(); extra=""
if [ "${WALIO:-0}" = 1 ]; then
  [ -f "$ROOT/native/walio.c" ] || { echo "run_crash: WALIO=1 needs native/walio.c"; exit 2; }
  CC="${CC:-$(command -v clang || command -v cc)}"
  "$CC" -O2 -shared -fPIC "$ROOT/native/walio.c" -o "$TMP/libwalio.so" || { echo "run_crash: walio build failed"; exit 2; }
  cp -r "$ROOT/src" "$TMP/src" && cp "$ROOT/native/walback.vita" "$TMP/src/walback.vita"
  SRC="$TMP/src"; clib=(--c-lib "$TMP/libwalio.so"); extra=" --wal-backend=walio"
  echo "run_crash: wal backend walio"
fi
if [ "$TARGET" = server ]; then
  case "$MODE" in
    run) server="$VITAC run $SRC/server.vita ${clib[*]:-} --$extra" ;;
    native)
      "$VITAC" $OPT "${clib[@]}" "$SRC/server.vita" -o "$TMP/vitakv-server" || { echo "run_crash: build failed"; exit 2; }
      server="$TMP/vitakv-server$extra" ;;
    *) echo "run_crash: MODE must be native or run"; exit 2 ;;
  esac
  python3 "$ROOT/tests/crash/kill9_server.py" --server "$server" "${common[@]}"
  rc=$?
  [ $rc -ne 0 ] && echo "run_crash: FAIL, rerun with TARGET=server SEED=$SEED MODE=$MODE WALIO=${WALIO:-0} OPT=$OPT ITERATIONS=$ITERATIONS"
  exit $rc
fi
case "$MODE" in
  run)
    # Source path must come right after `run` (VN-027).
    printf '#!/bin/sh\nexec "%s" run "%s" %s -- "$@"%s\n' "$VITAC" "$SRC/main.vita" "${clib[*]:-}" "$extra" > "$TMP/vitakv" ;;
  native)
    "$VITAC" $OPT "${clib[@]}" "$SRC/main.vita" -o "$TMP/vitakv.bin" || { echo "run_crash: build failed"; exit 2; }
    printf '#!/bin/sh\nexec "%s" "$@"%s\n' "$TMP/vitakv.bin" "$extra" > "$TMP/vitakv" ;;
  *) echo "run_crash: MODE must be native or run"; exit 2 ;;
esac
chmod +x "$TMP/vitakv"
python3 "$ROOT/tests/crash/kill9.py" --bin "$TMP/vitakv" "${common[@]}"
rc=$?
[ $rc -ne 0 ] && echo "run_crash: FAIL, rerun with SEED=$SEED MODE=$MODE WALIO=${WALIO:-0} OPT=$OPT ITERATIONS=$ITERATIONS"
exit $rc
