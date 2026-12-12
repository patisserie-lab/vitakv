#!/usr/bin/env bash
# Protocol and concurrency fuzz of vitakv-server (#23): concurrent model
# streams with random framing, malformed lines, garbage + WAL replay,
# disconnects, many connections, a long pipeline. Exit 0 when nothing failed
# Exit 0 when nothing failed.
#
#   VITAC=/path/to/vitac  (default: vitac on PATH)
#   MODE=native|run       (default native; run = interpreter, `vitac run`)
#   OPT=-O2               (native only)
#   ITERATIONS=3          rounds of the concurrent streams and of the garbage part
#   SEED=<int>            default: random; always printed, failures reproduce with it
#   CLIENTS=6 OPS=300     concurrent streams per round, commands per stream
#   MANY=200              connections opened at once. Above 1022 (e.g. 1100)
#                         the max-clients limit (#79) is checked: the first
#                         1022 are served, later ones get ERR max clients
#                         reached and are closed. Needs ulimit -n above MANY.
#   GARBAGE=300           random garbage lines per round
#   MAX_WAIT_MS=0         fail if one reply took longer (server fairness; 0 = report only)
#   ARTIFACTS=DIR         on failure, copy the data dirs, server log and REPRO.txt here
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo vitac)}"
MODE="${MODE:-native}"; OPT="${OPT:--O2}"
ITERATIONS="${ITERATIONS:-3}"; SEED="${SEED:-$RANDOM$RANDOM}"
CLIENTS="${CLIENTS:-6}"; OPS="${OPS:-300}"; MANY="${MANY:-200}"; GARBAGE="${GARBAGE:-300}"; MAX_WAIT_MS="${MAX_WAIT_MS:-0}"
echo "run_robust_fuzz: MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS CLIENTS=$CLIENTS OPS=$OPS MANY=$MANY SEED=$SEED"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
case "$MODE" in
  # Source path must come right after `run` (VN-027).
  run) server="$VITAC run $ROOT/src/server.vita --" ;;
  native)
    "$VITAC" $OPT "$ROOT/src/server.vita" -o "$TMP/vitakv-server" || { echo "run_robust_fuzz: build failed"; exit 2; }
    server="$TMP/vitakv-server" ;;
  *) echo "run_robust_fuzz: MODE must be native or run"; exit 2 ;;
esac
args=(--server "$server" --rounds "$ITERATIONS" --seed "$SEED" --clients "$CLIENTS" --ops "$OPS" --many "$MANY"
      --garbage "$GARBAGE" --max-wait-ms "$MAX_WAIT_MS")
[ -n "${ARTIFACTS:-}" ] && { mkdir -p "$ARTIFACTS"; args+=(--artifacts "$ARTIFACTS"); }
python3 "$ROOT/tests/fuzz/proto_robust.py" "${args[@]}"
rc=$?
[ $rc -ne 0 ] && echo "run_robust_fuzz: FAIL, rerun with SEED=$SEED MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS CLIENTS=$CLIENTS OPS=$OPS"
exit $rc
