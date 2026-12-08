#!/usr/bin/env bash
# kill -9 crash test (issue #18). Exit 0 when every OK'd write survived.
#
#   VITAC=/path/to/vitac  (default: vitac on PATH)
#   MODE=native|run       (default native; run = interpreter, `vitac run`)
#   OPT=-O2               (native only)
#   ITERATIONS=100        rounds (one kill -9 per round)
#   SEED=<int>            default: random; always printed, failures reproduce with it
#   OPS=3000 MAX_DELAY=0.01|0.4   burst size and max seconds before the kill
#   ARTIFACTS=DIR         on failure, copy the data dir, burst, SEED and commit here
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo vitac)}"
MODE="${MODE:-native}"; OPT="${OPT:--O2}"
ITERATIONS="${ITERATIONS:-100}"; SEED="${SEED:-$RANDOM$RANDOM}"
# The interpreter needs ~0.1s to start, so it gets a longer window.
OPS="${OPS:-3000}"
if [ "$MODE" = run ]; then MAX_DELAY="${MAX_DELAY:-0.4}"; else MAX_DELAY="${MAX_DELAY:-0.01}"; fi
echo "run_crash: MODE=$MODE OPT=$OPT MAX_DELAY=$MAX_DELAY ITERATIONS=$ITERATIONS SEED=$SEED"
common=(--rounds "$ITERATIONS" --seed "$SEED" --ops "$OPS" --max-delay "$MAX_DELAY")
[ -n "${ARTIFACTS:-}" ] && common+=(--artifacts "$ARTIFACTS")
case "$MODE" in
  run) python3 "$ROOT/tests/crash/kill9.py" --vitac "$VITAC" --src "$ROOT/src/main.vita" "${common[@]}" ;;
  native)
    BIN="$(mktemp -d)/vitakv"
    "$VITAC" $OPT "$ROOT/src/main.vita" -o "$BIN" || { echo "run_crash: build failed"; exit 2; }
    python3 "$ROOT/tests/crash/kill9.py" --bin "$BIN" "${common[@]}" ;;
  *) echo "run_crash: MODE must be native or run"; exit 2 ;;
esac
rc=$?
[ $rc -ne 0 ] && echo "run_crash: FAIL, rerun with SEED=$SEED MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS"
exit $rc
