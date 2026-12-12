#!/usr/bin/env bash
# Build, smoke-test and package the linux-x86_64 release tarball.
#   VITAC=/path/to/vitac TAG=v0.1.0 [OUT=dist-release] scripts/release.sh
# Produces $OUT/vitakv-<TAG>-linux-x86_64.tar.gz and $OUT/SHA256SUMS.
# Binaries: src/main.vita -> vitakv, src/server.vita -> vitakv-server,
# src/vitakv_cli.vita -> vitakv-cli, plus libwalio.so and a walio build of the
# server (vitakv-server-walio). vitac records the absolute path of --c-lib in
# the binary (NEEDED + RUNPATH), so vitakv-server-walio is patched with
# patchelf to look for libwalio.so next to itself ($ORIGIN).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/.."
VITAC="${VITAC:?set VITAC}"; TAG="${TAG:?set TAG}"; OUT="${OUT:-$ROOT/dist-release}"
OPT=-O2; NAME="vitakv-$TAG-linux-x86_64"
case "$TAG" in *[!A-Za-z0-9._+-]*) echo "bad tag: $TAG" >&2; exit 2;; esac
command -v patchelf >/dev/null || { echo "patchelf not found" >&2; exit 2; }
CC="${CC:-$(command -v clang || command -v cc)}"
rm -rf "$OUT"; mkdir -p "$OUT/$NAME"; P="$OUT/$NAME"
cd "$ROOT"

echo "== build ($OPT)"
"$VITAC" $OPT src/main.vita -o "$P/vitakv"
"$VITAC" $OPT src/server.vita -o "$P/vitakv-server"
"$VITAC" $OPT src/vitakv_cli.vita -o "$P/vitakv-cli"
"$CC" $OPT -shared -fPIC native/walio.c -o "$P/libwalio.so"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
cp -r src "$W/src" && cp native/walback.vita "$W/src/walback.vita"
# Build inside the package dir so the recorded path is the final layout.
( cd "$P" && "$VITAC" $OPT --c-lib "$P/libwalio.so" "$W/src/server.vita" -o vitakv-server-walio )
OLD="$(readelf -d "$P/vitakv-server-walio" | sed -n 's/.*NEEDED.*\[\(.*libwalio\.so\)\]/\1/p')"
[ -n "$OLD" ] || { echo "no libwalio.so dependency found" >&2; exit 1; }
patchelf --replace-needed "$OLD" libwalio.so "$P/vitakv-server-walio"
patchelf --set-rpath '$ORIGIN' "$P/vitakv-server-walio"
chmod 755 "$P"/vitakv "$P"/vitakv-server "$P"/vitakv-cli "$P"/vitakv-server-walio

echo "== docs and BUILDINFO"
cp README.md PROTOCOL.md VITA_REF LICENSE "$P/"
cp native/README.md "$P/NATIVE-README.md"
{
  echo "tag: $TAG"
  echo "vitakv commit: $(git rev-parse HEAD 2>/dev/null || echo "${GITHUB_SHA:-unknown}")"
  echo "vita (VITA_REF): $(tr -d '[:space:]' < VITA_REF)"
  echo "vitac: $("$VITAC" --version 2>&1 | head -1)"
  echo "rustc (vitac build): ${RUSTC_VERSION:-unknown}"
  echo "clang: $("$CC" --version 2>&1 | head -1)"
  echo "opt level: $OPT"
  echo "target: linux-x86_64"
  echo "built: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$P/BUILDINFO"
cat "$P/BUILDINFO"

echo "== smoke test (from a copy in another directory)"
S="$(mktemp -d)"; cp -r "$P" "$S/pkg"; cd "$S/pkg"
fail=0
chk() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got [$2] want [$3]"; fail=1; fi; }
mkdir -p data
got="$(printf 'SET a 1\nGET a\nDEL a\nGET a\nQUIT\n' | ./vitakv --data data)"
chk "vitakv stdin SET/GET" "$got" "$(printf 'OK\n1\nOK\n(nil)')"
./vitakv --wal-backend=walio </dev/null >/dev/null 2>err && rc=0 || rc=$?
chk "pure vitakv rejects --wal-backend=walio" "$rc" 2
want_ver="$(sed -n 's/.*fn number() -> str { "\([^"]*\)".*/\1/p' "$ROOT/src/version.vita")"
want_ref="$(tr -d '[:space:]' < VITA_REF)"; want_ref="${want_ref:0:7}"
for b in vitakv vitakv-server vitakv-cli vitakv-server-walio; do
  prog="${b%-walio}"
  got="$("./$b" --version 2>&1)" && rc=0 || rc=$?
  chk "$b --version" "$got rc=$rc" "$prog $want_ver (vita $want_ref) rc=0"
  "./$b" --help >/dev/null 2>&1 && rc=0 || rc=$?
  chk "$b --help exits 0" "$rc" 0
done
# A real release tag must match src/version.vita (v2.0.0 or v2.0.0-rc.N).
# PR builds use v0.0.0-prN and skip this.
case "$TAG" in
  v0.0.0-*) ;;
  *) tagv="${TAG#v}"; chk "tag $TAG matches version $want_ver" "${tagv%%-*}" "$want_ver" ;;
esac
head -1 LICENSE | grep -q "MIT License" && lic=yes || lic=no
chk "LICENSE (MIT) in package" "$lic" yes

smoke_server() { # $1 binary, $2 extra flags
  local d="$S/d-$RANDOM"; mkdir -p "$d"
  "./$1" $2 --port 0 --data "$d" 2> "$d/err" > /dev/null &
  local pid=$! port=""
  for _ in $(seq 1 100); do
    port="$(sed -n 's/.*listening on .*:\([0-9]*\)$/\1/p' "$d/err" | head -1)"; [ -n "$port" ] && break; sleep 0.1
  done
  if [ -z "$port" ]; then echo "FAIL $1 did not start"; cat "$d/err"; kill $pid 2>/dev/null; fail=1; return; fi
  local r
  r="$(./vitakv-cli --port "$port" --raw SET greeting hello world; ./vitakv-cli --port "$port" --raw GET greeting; ./vitakv-cli --port "$port" --raw INCR n; ./vitakv-cli --port "$port" --raw GET nope)"
  echo "$r" | sed "s/^/  [$1] /"
  chk "$1 + vitakv-cli" "$r" "$(printf 'OK\n=hello	world\n=1\nNIL')"
  kill $pid; wait $pid 2>/dev/null || true
  # Restart: data must survive in the WAL.
  "./$1" $2 --port 0 --data "$d" 2> "$d/err" > /dev/null &
  pid=$!; port=""
  for _ in $(seq 1 100); do
    port="$(sed -n 's/.*listening on .*:\([0-9]*\)$/\1/p' "$d/err" | head -1)"; [ -n "$port" ] && break; sleep 0.1
  done
  r="$(./vitakv-cli --port "$port" --raw GET greeting)"
  chk "$1 WAL recovery after restart" "$r" "=hello	world"
  kill $pid; wait $pid 2>/dev/null || true
}
smoke_server vitakv-server ""
ldd ./vitakv-server-walio | sed 's/^/  /'
smoke_server vitakv-server-walio "--wal-backend=walio"
[ $fail = 0 ] || { echo "smoke test failed" >&2; exit 1; }

echo "== package"
cd "$OUT"
tar --owner=0 --group=0 -czf "$NAME.tar.gz" "$NAME"
sha256sum "$NAME.tar.gz" > SHA256SUMS
tar -tzvf "$NAME.tar.gz"
cat SHA256SUMS
