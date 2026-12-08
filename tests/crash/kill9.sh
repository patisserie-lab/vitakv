#!/usr/bin/env bash
# kill -9 crash test (issue #18). Builds native vitakv, then runs kill9.py.
#   VITAC=/path/to/vitac tests/crash/kill9.sh [--rounds N] [--seed S] ...
#   MODE=run ... to test the interpreter (slower; use fewer rounds)
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/release/vitac)}"
OPT="${OPT:--O2}"
if [ "${MODE:-native}" = run ]; then
  exec python3 "$ROOT/tests/crash/kill9.py" --vitac "$VITAC" --src "$ROOT/src/main.vita" "$@"
fi
BIN="$(mktemp -d)/vitakv"
"$VITAC" $OPT "$ROOT/src/main.vita" -o "$BIN"
exec python3 "$ROOT/tests/crash/kill9.py" --bin "$BIN" "$@"
