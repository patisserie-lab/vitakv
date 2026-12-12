#!/usr/bin/env bash
# Runs every tests/cases/NAME.in through vitakv twice (interpreter, native)
# and checks both outputs against NAME.out and against each other.
#
# Multi-phase cases (restart tests for the WAL): NAME.in2, NAME.in3, ... run
# after NAME.in as separate processes in the same scratch dir, and their
# stdout is concatenated before comparing with NAME.out.
#   NAME.args     arguments for every phase (e.g. `--data data`)
#   NAME.preK.sh  shell script run in the scratch dir before phase K
#                 (e.g. to truncate or corrupt a log file)
#   NAME.err      optional expected stderr (all phases concatenated)
#   NAME.rc       optional expected exit codes, e.g. ` 0 1` for two phases
# A preK.sh script's stdout is added to the output (e.g. `ls data`).
#
#   VITAC=/path/to/vitac ./run_tests.sh [case-name ...]
#   WALIO=1 also builds native/walio.c, passes --c-lib to both modes and
#   adds --wal-backend=walio to every case that uses --data (VN-024).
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

SRC="$ROOT/src"
clib=()
if [ "${WALIO:-0}" = 1 ]; then
  CC="${CC:-$(command -v clang || command -v cc)}"
  if ! "$CC" -O2 -shared -fPIC "$ROOT/native/walio.c" -o "$WORK/libwalio.so" 2> "$WORK/walio.log"; then
    echo "walio build FAILED:"; cat "$WORK/walio.log"; exit 2
  fi
  clib=(--c-lib "$WORK/libwalio.so")
  # Build from a copy of src/ with the walio backend planet swapped in (VN-026).
  cp -r "$ROOT/src" "$WORK/src" && cp "$ROOT/native/walback.vita" "$WORK/src/walback.vita"
  SRC="$WORK/src"
  echo "wal backend: walio"
fi

NATIVE="$WORK/vitakv"
if ! "$VITAC" $OPT "${clib[@]}" "$SRC/main.vita" -o "$NATIVE" 2> "$WORK/build.log"; then
  echo "native build FAILED:"; cat "$WORK/build.log"; exit 2
fi

if [ "$#" -gt 0 ]; then names=("$@"); else
  names=(); for f in "$ROOT"/tests/cases/*.in; do names+=("$(basename "$f" .in)"); done
fi

pass=0; fail=0
for name in "${names[@]}"; do
  in="$ROOT/tests/cases/$name.in"; want="$ROOT/tests/cases/$name.out"
  # Each mode runs in its own scratch dir so SAVE/LOAD files do not collide.
  args=()
  if [ -f "$ROOT/tests/cases/$name.args" ]; then read -r -a args < "$ROOT/tests/cases/$name.args"; fi
  if [ ${#clib[@]} -gt 0 ] && [[ " ${args[*]:-} " == *" --data "* ]]; then args+=(--wal-backend=walio); fi
  fuel_args=()
  if [ -n "${FUEL:-}" ]; then fuel_args=(--fuel "$FUEL"); fi
  for mode in run nat; do
    rm -rf "$WORK/$mode"; mkdir -p "$WORK/$mode"
    : > "$WORK/$mode.out"; : > "$WORK/$mode.err"; rcs=""
    phase=1; pin="$in"
    while [ -f "$pin" ]; do
      pre="$ROOT/tests/cases/$name.pre$phase.sh"
      if [ -f "$pre" ]; then ( cd "$WORK/$mode" && CASES="$ROOT/tests/cases" bash "$pre" >> "$WORK/$mode.out" ); fi
      if [ "$mode" = run ]; then
        ( cd "$WORK/run" && "$VITAC" run "$SRC/main.vita" "${fuel_args[@]}" "${clib[@]}" -- "${args[@]}" < "$pin" >> "$WORK/run.out" 2>> "$WORK/run.err" ); rc=$?
      else
        ( cd "$WORK/nat" && "$NATIVE" "${args[@]}" < "$pin" >> "$WORK/nat.out" 2>> "$WORK/nat.err" ); rc=$?
      fi
      rcs="$rcs $rc"
      phase=$((phase+1)); pin="$ROOT/tests/cases/$name.in$phase"
    done
    echo "$rcs" > "$WORK/$mode.rc"
    rm -rf "$WORK/$mode"
  done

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
  if [ -f "$ROOT/tests/cases/$name.err" ] && ! diff -u "$ROOT/tests/cases/$name.err" "$WORK/run.err" > "$WORK/d4"; then
    echo "FAIL $name: stderr differs from expected"; sed 's/^/    /' "$WORK/d4"; ok=0; fi
  if [ -f "$ROOT/tests/cases/$name.rc" ] && [ "$(cat "$ROOT/tests/cases/$name.rc")" != "$(cat "$WORK/run.rc")" ]; then
    echo "FAIL $name: exit codes '$(cat "$WORK/run.rc")', expected '$(cat "$ROOT/tests/cases/$name.rc")'"; ok=0; fi
  if [ "$(cat "$WORK/run.rc")" != "$(cat "$WORK/nat.rc")" ]; then
    echo "FAIL $name: exit codes differ (run=$(cat "$WORK/run.rc") native=$(cat "$WORK/nat.rc"))"; ok=0; fi
  if [ "$ok" = 1 ]; then echo "ok   $name"; pass=$((pass+1)); else fail=$((fail+1)); fi
done

echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
