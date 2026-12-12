#!/usr/bin/env bash
# Snapshot-isolation fuzz of vitakv-server (#35): concurrent transactional
# clients checked against tests/fuzz/proto_model.py, plus threaded
# lost-update / bank / write-skew checks. Exit 0 when everything passes.
#
#   VITAC=/path/to/vitac  (default: vitac on PATH)
#   MODE=native|run       (default native; run = interpreter, `vitac run`)
#   OPT=-O2               (native only)
#   ITERATIONS=10         model rounds (fresh server, 2..5 clients, kill -9 at the end)
#   SEED=<int>            default: random; always printed, failures reproduce with it
#   STEPS=300             script steps per round
#   ROUND=N               rerun only round N of SEED (skips the threaded part)
#   CONC_SCALE=4          size of the threaded part (0 = skip it)
#   MAX_WAIT_MS=0         fail if one reply took longer (server fairness; 0 = report only)
#   ARTIFACTS=DIR         on failure, copy the script, data dir, server log and REPRO.txt here
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo vitac)}"
MODE="${MODE:-native}"; OPT="${OPT:--O2}"
ITERATIONS="${ITERATIONS:-10}"; SEED="${SEED:-$RANDOM$RANDOM}"; STEPS="${STEPS:-300}"
CONC_SCALE="${CONC_SCALE:-4}"; MAX_WAIT_MS="${MAX_WAIT_MS:-0}"
echo "run_isolation_fuzz: MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS STEPS=$STEPS CONC_SCALE=$CONC_SCALE SEED=$SEED"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
case "$MODE" in
  # Source path must come right after `run` (VN-027).
  run) server="$VITAC run $ROOT/src/server.vita --" ;;
  native)
    "$VITAC" $OPT "$ROOT/src/server.vita" -o "$TMP/vitakv-server" || { echo "run_isolation_fuzz: build failed"; exit 2; }
    server="$TMP/vitakv-server" ;;
  *) echo "run_isolation_fuzz: MODE must be native or run"; exit 2 ;;
esac
args=(--server "$server" --rounds "$ITERATIONS" --seed "$SEED" --steps "$STEPS" --max-wait-ms "$MAX_WAIT_MS")
[ "$CONC_SCALE" = 0 ] && args+=(--no-conc) || args+=(--conc-scale "$CONC_SCALE")
[ -n "${ROUND:-}" ] && args+=(--only-round "$ROUND")
[ -n "${ARTIFACTS:-}" ] && { mkdir -p "$ARTIFACTS"; args+=(--artifacts "$ARTIFACTS"); }
python3 "$ROOT/tests/fuzz/proto_isolation.py" "${args[@]}"
rc=$?
[ $rc -ne 0 ] && echo "run_isolation_fuzz: FAIL, rerun with SEED=$SEED MODE=$MODE OPT=$OPT ITERATIONS=$ITERATIONS STEPS=$STEPS (ROUND=<n> for one round)"
exit $rc
