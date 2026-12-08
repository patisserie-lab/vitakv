#!/usr/bin/env bash
# Runs every tests/cases/NAME.in through vitakv twice (interpreter, native)
# and checks both outputs against NAME.out and against each other.
#
#   VITAC=/path/to/vitac ./run_tests.sh [case-name ...]
#
# Exit status is 0 only when every case passes in both modes.
set -u

ROOT="$(cd "$(dirname "$0")" && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/debug/vitac)}"
OPT="${OPT:-}"          # e.g. OPT=-O2 to build the native binary optimised
# Optional interpreter step budget. Default `vitac run` has no practical limit
# (VN-010, fixed in 751d908). Set FUEL=N to pass --fuel N.
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [ ! -x "$VITAC" ]; then echo "vitac not found (set VITAC=...)" >&2; exit 2; fi

echo "vitac: $VITAC ($("$VITAC" --version 2>&1 | head -1))"
echo "vita ref: $(cat "$ROOT/VITA_REF")"

NATIVE="$WORK/vitakv"
if ! "$VITAC" $OPT "$ROOT/src/main.vita" -o "$NATIVE" 2> "$WORK/build.log"; then
  echo "native build FAILED:"; cat "$WORK/build.log"; exit 2
fi

if [ "$#" -gt 0 ]; then names=("$@"); else
  names=(); for f in "$ROOT"/tests/cases/*.in; do names+=("$(basename "$f" .in)"); done
fi

pass=0; fail=0
for name in "${names[@]}"; do
  in="$ROOT/tests/cases/$name.in"; want="$ROOT/tests/cases/$name.out"
  # Each mode runs in its own scratch dir so SAVE/LOAD files do not collide.
  mkdir -p "$WORK/run" "$WORK/nat"
  fuel_args=()
  if [ -n "${FUEL:-}" ]; then fuel_args=(--fuel "$FUEL"); fi
  ( cd "$WORK/run" && "$VITAC" run "$ROOT/src/main.vita" "${fuel_args[@]}" < "$in" > "$WORK/run.out" 2> "$WORK/run.err"; echo $? > "$WORK/run.rc" )
  ( cd "$WORK/nat" && "$NATIVE" < "$in" > "$WORK/nat.out" 2> "$WORK/nat.err"; echo $? > "$WORK/nat.rc" )
  rm -rf "$WORK/run" "$WORK/nat"

  ok=1
  if ! diff -u "$want" "$WORK/run.out" > "$WORK/d1"; then
    echo "FAIL $name: interpreter output differs from expected"; sed 's/^/    /' "$WORK/d1"; ok=0; fi
  if ! diff -u "$want" "$WORK/nat.out" > "$WORK/d2"; then
    echo "FAIL $name: native output differs from expected"; sed 's/^/    /' "$WORK/d2"; ok=0; fi
  if ! diff -q "$WORK/run.out" "$WORK/nat.out" > /dev/null; then
    echo "FAIL $name: interpreter and native outputs differ (MISMATCH)"; ok=0; fi
  # stderr is compared on its own, so a runtime error must read the same in
  # both modes. (Comparing merged streams also used to reorder lines, VN-011.)
  if ! diff -u "$WORK/run.err" "$WORK/nat.err" > "$WORK/d3"; then
    echo "FAIL $name: interpreter and native stderr differ (MISMATCH)"; sed 's/^/    /' "$WORK/d3"; ok=0; fi
  if [ "$(cat "$WORK/run.rc")" != "$(cat "$WORK/nat.rc")" ]; then
    echo "FAIL $name: exit codes differ (run=$(cat "$WORK/run.rc") native=$(cat "$WORK/nat.rc"))"; ok=0; fi
  if [ "$ok" = 1 ]; then echo "ok   $name"; pass=$((pass+1)); else fail=$((fail+1)); fi
done

echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
