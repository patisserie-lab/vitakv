#!/usr/bin/env bash
# Differential protocol fuzz of vitakv-server vs tests/fuzz/proto_model.py
# (#31: every M3 type, TTL, transactions, WAL recovery). Exit 0 when no
# round differs from the model.
#
#   VITAC=/path/to/vitac  (default: vitac on PATH)
#   MODE=native|run       (default native; run = interpreter, `vitac run`)
#   OPT=-O2               (native only)
#   ITERATIONS=20         rounds (fresh server + kill -9 + restart per round)
#   SEED=<int>            default: random; always printed, failures reproduce with it
#   OPS=300               commands per round
#   ROUND=N               rerun only round N of SEED
#   ARTIFACTS=DIR         on failure, copy the script, data dir, server log and REPRO.txt here
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo vitac)}"
MODE="${MODE:-native}"; OPT="${OPT:--O2}"
ITERATIONS="${ITERATIONS:-20}"; SEED="${SEED:-$RANDOM$RANDOM}"; OPS="${OPS:-300}"
echo "run_proto_fuzz: MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS OPS=$OPS SEED=$SEED"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
case "$MODE" in
  # Source path must come right after `run` (VN-027).
  run) server="$VITAC run $ROOT/src/server.vita --" ;;
  native)
    "$VITAC" $OPT "$ROOT/src/server.vita" -o "$TMP/vitakv-server" || { echo "run_proto_fuzz: build failed"; exit 2; }
    server="$TMP/vitakv-server" ;;
  *) echo "run_proto_fuzz: MODE must be native or run"; exit 2 ;;
esac
args=(--server "$server" --rounds "$ITERATIONS" --seed "$SEED" --ops "$OPS")
[ -n "${ROUND:-}" ] && args+=(--only-round "$ROUND")
[ -n "${ARTIFACTS:-}" ] && { mkdir -p "$ARTIFACTS"; args+=(--artifacts "$ARTIFACTS"); }
[ -n "${STATS:-}" ] && args+=(--stats)
python3 "$ROOT/tests/fuzz/proto_fuzz.py" "${args[@]}"
rc=$?
[ $rc -ne 0 ] && echo "run_proto_fuzz: FAIL, rerun with SEED=$SEED MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS OPS=$OPS (ROUND=<n> for one round)"
exit $rc
