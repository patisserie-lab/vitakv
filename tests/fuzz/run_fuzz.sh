#!/usr/bin/env bash
# Differential fuzz: random scripts vs tests/fuzz/model.py, in native mode
# and (every 5th seed, it is slow) the interpreter.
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
  if (( s % 5 == 0 )); then
    "$VITAC" run "$ROOT/src/main.vita" --fuel 100000000000 < "$W/in" > "$W/int" 2>&1
    cmp -s "$W/want" "$W/int" || { echo "seed $s: interpreter differs from model"; diff "$W/want" "$W/int" | head -5; bad=$((bad+1)); }
  fi
done
echo "seeds $first..$((first+count-1)): $bad mismatches"
[ "$bad" -eq 0 ]
