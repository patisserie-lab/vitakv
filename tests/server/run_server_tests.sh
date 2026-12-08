#!/usr/bin/env bash
# End-to-end tests for vitakv-server with vitakv-cli (tests/server/server_test.py).
# Runs the server as a native binary (-O2, or OPT=...) and under `vitac run`.
#   VITAC=/path/to/vitac [OPT=-O2] tests/server/run_server_tests.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/debug/vitac)}"; OPT="${OPT:-}"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
"$VITAC" $OPT "$ROOT/src/server.vita" -o "$WORK/vitakv-server" || exit 2
"$VITAC" $OPT "$ROOT/src/vitakv_cli.vita" -o "$WORK/vitakv-cli" || exit 2
fail=0
echo "== server: native ${OPT:-(default)}"
python3 "$HERE/server_test.py" --server "$WORK/vitakv-server" --cli "$WORK/vitakv-cli" || fail=1
echo "== server: interpreter"
python3 "$HERE/server_test.py" --server "$VITAC run $ROOT/src/server.vita --" --cli "$WORK/vitakv-cli" || fail=1
exit $fail
