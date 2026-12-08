#!/usr/bin/env bash
# Unit tests in vita (tests/unit/*_test.vita) against the modules in src/.
# Each test file is copied next to a copy of src/ (planets resolve relative
# to the importing file) and run in the interpreter and as a native binary.
#   VITAC=/path/to/vitac [OPT=-O2] tests/unit/run_unit_tests.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/debug/vitac)}"; OPT="${OPT:-}"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
cp "$ROOT"/src/*.vita "$WORK/"
fail=0
for t in "$HERE"/*_test.vita; do
  name="$(basename "$t" .vita)"; cp "$t" "$WORK/"
  echo "== $name: interpreter"
  "$VITAC" run "$WORK/$name.vita" || fail=1
  echo "== $name: native ${OPT:-(default)}"
  if "$VITAC" $OPT "$WORK/$name.vita" -o "$WORK/$name"; then "$WORK/$name" || fail=1; else fail=1; fi
done
[ "$fail" = 0 ] && echo "unit tests: all passed" || echo "unit tests: FAILED"
exit $fail
