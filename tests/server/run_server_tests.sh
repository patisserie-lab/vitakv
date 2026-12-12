#!/usr/bin/env bash
# End-to-end tests for vitakv-server with vitakv-cli (tests/server/server_test.py).
# Runs the server as a native binary (-O2, or OPT=...) and under `vitac run`.
#   VITAC=/path/to/vitac [OPT=-O2] [WALIO=1] tests/server/run_server_tests.sh
# WALIO=1 builds native/walio.c, swaps in the walio backend planet (VN-026)
# and runs the native server with --wal-backend=walio (interpreter skipped).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac || echo /workspace/vita/target/debug/vitac)}"; OPT="${OPT:-}"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
"$VITAC" $OPT "$ROOT/src/vitakv_cli.vita" -o "$WORK/vitakv-cli" || exit 2
fail=0
if [ "${WALIO:-0}" = 1 ]; then
  CC="${CC:-$(command -v clang || command -v cc)}"
  "$CC" -O2 -shared -fPIC "$ROOT/native/walio.c" -o "$WORK/libwalio.so" || exit 2
  cp -r "$ROOT/src" "$WORK/src" && cp "$ROOT/native/walback.vita" "$WORK/src/walback.vita"
  "$VITAC" $OPT --c-lib "$WORK/libwalio.so" "$WORK/src/server.vita" -o "$WORK/vitakv-server" || exit 2
  echo "== server: native ${OPT:-(default)} --wal-backend=walio"
  python3 "$HERE/server_test.py" --server "$WORK/vitakv-server --wal-backend=walio" --cli "$WORK/vitakv-cli" || fail=1
  python3 "$HERE/types_test.py" --server "$WORK/vitakv-server --wal-backend=walio" || fail=1
  python3 "$HERE/scan_test.py" --server "$WORK/vitakv-server --wal-backend=walio" || fail=1
  python3 "$HERE/isolation_test.py" --server "$WORK/vitakv-server --wal-backend=walio" || fail=1
  python3 "$HERE/fairness_test.py" --server "$WORK/vitakv-server --wal-backend=walio" || fail=1
  exit $fail
fi
"$VITAC" $OPT "$ROOT/src/server.vita" -o "$WORK/vitakv-server" || exit 2
echo "== server: pure build rejects --wal-backend=walio"
"$WORK/vitakv-server" --wal-backend=walio 2> "$WORK/err"; code=$?
if [ "$code" = 2 ] && grep -q "needs a walio build" "$WORK/err"; then echo "ok   walio rejected"; else echo "FAIL walio rejected (exit $code)"; fail=1; fi
echo "== server: native ${OPT:-(default)} --wal-backend=vita"
python3 "$HERE/server_test.py" --server "$WORK/vitakv-server --wal-backend=vita" --cli "$WORK/vitakv-cli" || fail=1
python3 "$HERE/types_test.py" --server "$WORK/vitakv-server --wal-backend=vita" || fail=1
python3 "$HERE/scan_test.py" --server "$WORK/vitakv-server --wal-backend=vita" || fail=1
python3 "$HERE/isolation_test.py" --server "$WORK/vitakv-server --wal-backend=vita" || fail=1
python3 "$HERE/fairness_test.py" --server "$WORK/vitakv-server --wal-backend=vita" || fail=1
python3 "$HERE/maxclients_test.py" --server "$WORK/vitakv-server --wal-backend=vita" || fail=1
echo "== server: interpreter"
python3 "$HERE/server_test.py" --server "$VITAC run $ROOT/src/server.vita --" --cli "$WORK/vitakv-cli" || fail=1
python3 "$HERE/types_test.py" --server "$VITAC run $ROOT/src/server.vita --" || fail=1
python3 "$HERE/scan_test.py" --server "$VITAC run $ROOT/src/server.vita --" || fail=1
python3 "$HERE/isolation_test.py" --server "$VITAC run $ROOT/src/server.vita --" || fail=1
exit $fail
