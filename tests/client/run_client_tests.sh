#!/usr/bin/env bash
# vitakv-cli tests against tests/client/fake_server.py (a stand-in for
# vitakv-server until #21 lands). Runs every case under `vitac run` and as a
# native binary and compares stdout and exit codes with expected.txt.
#
#   VITAC=/path/to/vitac [OPT=-O2] tests/client/run_client_tests.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
VITAC="${VITAC:-$(command -v vitac)}"; OPT="${OPT:-}"
WORK="$(mktemp -d)"; SRV=""
trap '[ -n "$SRV" ] && kill "$SRV" 2>/dev/null; rm -rf "$WORK"' EXIT
"$VITAC" $OPT "$ROOT/src/vitakv_cli.vita" -o "$WORK/cli" 2> "$WORK/build.log" || { cat "$WORK/build.log"; exit 2; }

session() {  # $1 = how to run the client ("run" or "nat")
  local cli
  if [ "$1" = run ]; then cli=("$VITAC" run "$ROOT/src/vitakv_cli.vita" --); else cli=("$WORK/cli"); fi
  python3 "$HERE/fake_server.py" > "$WORK/port" & SRV=$!
  for _ in $(seq 50); do [ -s "$WORK/port" ] && break; sleep 0.1; done
  local p; p="$(cat "$WORK/port")"
  c() { "${cli[@]}" --port "$p" "$@"; echo "rc=$?"; }
  c PING
  c SET note OK
  c GET note
  c GET missing
  c SET tab "a	b"
  c --raw GET tab
  c DEL missing
  c KEYS
  c --raw KEYS
  c INFO
  c SET empty ""
  c GET empty
  c --raw GET empty
  printf 'SET a hello world\nget a\n\nBEGIN\nDEL\ta\nROLLBACK\nGET a\nFROB x\nQUIT\nGET a\n' | c
  printf 'BYE\n' | c 2>&1
  c --port abc PING 2>&1
  kill "$SRV"; wait "$SRV" 2>/dev/null; SRV=""
  c PING 2>&1 | sed -E 's/:[0-9]+: .*/:PORT: <reason>/'
}

fail=0
for mode in run nat; do
  session "$mode" > "$WORK/$mode.out"
  if diff -u "$HERE/expected.txt" "$WORK/$mode.out"; then echo "client $mode: ok"; else echo "client $mode: FAILED"; fail=1; fi
done

# M4 features (#36) against the real server: --scan, --txn, --retry.
SRV_BIN="$WORK/server"
if "$VITAC" $OPT "$ROOT/src/server.vita" -o "$SRV_BIN" 2> "$WORK/build-srv.log"; then
  for mode in nat run; do
    if [ "$mode" = run ]; then m4cli="$VITAC run $ROOT/src/vitakv_cli.vita --"; else m4cli="$WORK/cli"; fi
    if python3 "$HERE/cli_m4_test.py" --server "$SRV_BIN" --cli "$m4cli" > "$WORK/m4-$mode.out"; then echo "client m4 $mode: ok"; else cat "$WORK/m4-$mode.out"; echo "client m4 $mode: FAILED"; fail=1; fi
  done
else cat "$WORK/build-srv.log"; echo "client m4: server build FAILED"; fail=1; fi
exit $fail
