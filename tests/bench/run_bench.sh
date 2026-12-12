#!/usr/bin/env bash
# Benchmark vitakv-server: throughput and p50/p99 latency per client count.
#   VITAC=/path/to/vitac [MODE=native|run] [BACKEND=pure|walio] [OPT=-O2]
#   [CLIENTS="1 4 16 64"] [DURATION=10] [OUT=dir] tests/bench/run_bench.sh
# MODE=native builds a binary with vitac $OPT; MODE=run uses 'vitac run' (the
# interpreter; slow, so pick a shorter DURATION). BACKEND=walio builds
# native/walio.c, swaps in native/walback.vita and runs --wal-backend=walio
# (native only, like tests/server/run_server_tests.sh WALIO=1).
# The --data dir lives under DATA_BASE (default: <repo>/.bench-data, on the
# real disk, not tmpfs) because every write fsyncs. 'df -T' goes into $OUT/env.txt.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/release/vitac)}"
MODE="${MODE:-native}"; BACKEND="${BACKEND:-pure}"; OPT="${OPT--O2}"
CLIENTS="${CLIENTS:-1 4 16 64}"
if [ -z "${DURATION:-}" ]; then [ "$MODE" = run ] && DURATION=5 || DURATION=10; fi
OUT="${OUT:-$ROOT/bench-out}"; DATA_BASE="${DATA_BASE:-$ROOT/.bench-data}"
case "$MODE" in native|run) ;; *) echo "MODE must be native or run" >&2; exit 2;; esac
case "$BACKEND" in pure|walio) ;; *) echo "BACKEND must be pure or walio" >&2; exit 2;; esac
if [ "$MODE" = run ] && [ "$BACKEND" = walio ]; then echo "walio needs a native build; MODE=run is pure only" >&2; exit 2; fi
mkdir -p "$OUT" "$DATA_BASE" || exit 2
WORK="$(mktemp -d)"; SRV_PID=""
cleanup() { [ -n "$SRV_PID" ] && kill "$SRV_PID" 2>/dev/null; rm -rf "$WORK" "$DATA_BASE"/n[0-9]*; rmdir "$DATA_BASE" 2>/dev/null; }
trap cleanup EXIT

FSTYPE="$(df -T "$DATA_BASE" | awk 'NR==2{print $2}')"
{ echo "data dir: $DATA_BASE"; df -T "$DATA_BASE"; echo; echo "cpus: $(nproc)"; uname -srm; grep -m1 'model name' /proc/cpuinfo; } | tee "$OUT/env.txt"
case "$FSTYPE" in tmpfs|ramfs) echo "warning: data dir is on $FSTYPE; fsync numbers will be flattered" >&2;; esac

if [ "$MODE" = native ]; then
  if [ "$BACKEND" = walio ]; then
    CC="${CC:-$(command -v clang || command -v cc)}"
    "$CC" -O2 -shared -fPIC "$ROOT/native/walio.c" -o "$WORK/libwalio.so" || exit 2
    cp -r "$ROOT/src" "$WORK/src" && cp "$ROOT/native/walback.vita" "$WORK/src/walback.vita"
    "$VITAC" $OPT --c-lib "$WORK/libwalio.so" "$WORK/src/server.vita" -o "$WORK/vitakv-server" || exit 2
    SERVER=("$WORK/vitakv-server" --wal-backend=walio)
  else
    "$VITAC" $OPT "$ROOT/src/server.vita" -o "$WORK/vitakv-server" || exit 2
    SERVER=("$WORK/vitakv-server" --wal-backend=vita)
  fi
else
  SERVER=("$VITAC" run "$ROOT/src/server.vita" -- --wal-backend=vita)
fi

VITAKV="${GITHUB_SHA:-$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)}"
VITA_REF="$(tr -d '[:space:]' < "$ROOT/VITA_REF" 2>/dev/null || echo unknown)"
if [ "$MODE" = run ]; then MODE_LABEL=interpreter; LABEL_OPT=""; else MODE_LABEL="native $OPT"; LABEL_OPT="$OPT"; fi
fail=0; parts=()
for n in $CLIENTS; do
  # Fresh server and empty data dir for every client count.
  D="$DATA_BASE/n$n"; rm -rf "$D"; mkdir -p "$D"
  "${SERVER[@]}" --port 0 --data "$D" 2> "$WORK/err.$n" >/dev/null &
  SRV_PID=$!
  PORT=""
  for _ in $(seq 1 600); do
    PORT="$(sed -n 's/.*listening on .*:\([0-9][0-9]*\)$/\1/p' "$WORK/err.$n" | head -1)"
    [ -n "$PORT" ] && break
    kill -0 "$SRV_PID" 2>/dev/null || break
    sleep 0.1
  done
  if [ -z "$PORT" ]; then echo "server did not start:"; cat "$WORK/err.$n"; exit 2; fi
  echo "== $MODE_LABEL / $BACKEND clients=$n duration=${DURATION}s port=$PORT"
  python3 "$HERE/bench.py" run --port "$PORT" --clients "$n" --duration "$DURATION" \
    --label "mode=$MODE_LABEL" --label "backend=$BACKEND" --out "$WORK/part-$n.json" || fail=1
  parts+=("$WORK/part-$n.json")
  kill "$SRV_PID" 2>/dev/null; wait "$SRV_PID" 2>/dev/null; SRV_PID=""
  if grep -qv 'listening on' "$WORK/err.$n"; then echo "server stderr:"; cat "$WORK/err.$n"; fi
  rm -rf "$D"
done
cat > "$WORK/meta.json" <<EOF
{"name": "$MODE_LABEL / $BACKEND", "mode": "$MODE_LABEL", "backend": "$BACKEND", "vitakv": "$VITAKV", "vita_ref": "$VITA_REF",
 "duration_s": $DURATION, "data_fs": "$FSTYPE", "cpus": $(nproc)}
EOF
python3 "$HERE/bench.py" merge --out "$OUT" --meta "$WORK/meta.json" "${parts[@]}" || fail=1
exit $fail
