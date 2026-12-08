#!/usr/bin/env bash
# Differential fuzz: random scripts vs tests/fuzz/model.py, in native mode
# and (every 5th seed, it is slow) the interpreter.
# Each seed also checks the WAL: the script (with COMPACT lines mixed in) runs
# with --data, and a fresh process must recover exactly the state the script
# left behind once its open transactions are rolled back.
#   VITAC=... ./run_fuzz.sh [first-seed] [count] [commands-per-script]
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/debug/vitac)}"
first="${1:-1}"; count="${2:-50}"; len="${3:-300}"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
"$VITAC" "$ROOT/src/main.vita" -o "$W/vitakv" || exit 2
bad=0
for ((s=first; s<first+count; s++)); do
  python3 "$HERE/model.py" gen "$s" "$len" > "$W/in"
  python3 "$HERE/model.py" run < "$W/in" > "$W/want"
  "$W/vitakv" < "$W/in" > "$W/nat" 2>&1
  cmp -s "$W/want" "$W/nat" || { echo "seed $s: native differs from model"; diff "$W/want" "$W/nat" | head -5; bad=$((bad+1)); }
  # WAL check, once plain and once with COMPACT lines mixed in (a COMPACT
  # rewrites the whole state, which would hide a missing log record). The
  # durable state is the final state with every open transaction rolled
  # back (only the outermost COMMIT is logged).
  cp "$W/in" "$W/in.wal0"
  awk 'NR % 37 == 0 { print "COMPACT" } { print }' "$W/in" > "$W/in.wal1"
  for v in 0 1; do
    rm -rf "$W/m" "$W/d"; mkdir "$W/m" "$W/d"
    { cat "$W/in.wal$v"; for _ in $(seq 200); do echo ROLLBACK; done; echo "SAVE state"; } > "$W/in.mem"
    ( cd "$W/m" && "$W/vitakv" < "$W/in.mem" > /dev/null 2>&1 )
    ( cd "$W/d" && "$W/vitakv" --data data < "$W/in.wal$v" > /dev/null 2>&1 && echo "SAVE state" | "$W/vitakv" --data data > /dev/null 2>&1 )
    if [ ! -f "$W/m/state" ] || ! cmp -s "$W/m/state" "$W/d/state"; then
      if ! grep -q '^QUIT' "$W/in"; then
        echo "seed $s: state recovered from the WAL differs (compact=$v)"; diff "$W/m/state" "$W/d/state" | head -5; bad=$((bad+1)); fi
    fi
  done
  if (( s % 5 == 0 )); then
    "$VITAC" run "$ROOT/src/main.vita" < "$W/in" > "$W/int" 2>&1
    cmp -s "$W/want" "$W/int" || { echo "seed $s: interpreter differs from model"; diff "$W/want" "$W/int" | head -5; bad=$((bad+1)); }
  fi
done
echo "seeds $first..$((first+count-1)): $bad mismatches"
[ "$bad" -eq 0 ]
