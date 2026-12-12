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
# INFO's vita_ref (src/vita_ref.vita) must be the short form of VITA_REF.
want_ref="$(tr -d '[:space:]' < "$ROOT/VITA_REF")"; want_ref="${want_ref:0:7}"
got_ref="$(sed -n 's/.*"\([0-9a-f][0-9a-f]*\)".*/\1/p' "$ROOT/src/vita_ref.vita" | head -1)"
if [ "$got_ref" = "$want_ref" ]; then echo "ok   vita_ref $got_ref matches VITA_REF"
else echo "FAIL vita_ref: src/vita_ref.vita has '$got_ref', VITA_REF starts with '$want_ref'"; fail=1; fi
for t in "$HERE"/*_test.vita; do
  name="$(basename "$t" .vita)"; cp "$t" "$WORK/"
  echo "== $name: interpreter"
  "$VITAC" run "$WORK/$name.vita" || fail=1
  echo "== $name: native ${OPT:-(default)}"
  if "$VITAC" $OPT "$WORK/$name.vita" -o "$WORK/$name"; then "$WORK/$name" || fail=1; else fail=1; fi
done
[ "$fail" = 0 ] && echo "unit tests: all passed" || echo "unit tests: FAILED"
exit $fail
