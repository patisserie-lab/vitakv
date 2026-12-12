# vitakv

A small key-value database server written in
[Vita](https://github.com/phosphorus-lab/vita).

vitakv is **v2**: a TCP server (`vitakv-server`, default `127.0.0.1:7379`) with a
write-ahead log (WAL), crash recovery, several data types, expiry and
transactions with snapshot isolation. Clients talk to it with `vitakv-cli` or
any TCP client, using the protocol in [`PROTOCOL.md`](PROTOCOL.md). The original
stdin CLI (`vitakv`) is still in the repo.

It is also a stress test for Vita itself: shared values, copy-on-write
updates, `Result` and enums, file I/O, TCP with `net::poll_many`, and the
interpreter versus native code. Anything strange we hit in the language goes
into [`VITA_NOTES.md`](VITA_NOTES.md). The plan for each milestone is in
[`ROADMAP.md`](ROADMAP.md). To see how the pieces fit together, read
[`ARCHITECTURE.md`](ARCHITECTURE.md). Changes in each release are listed in
[`CHANGELOG.md`](CHANGELOG.md).

## Features

- TCP server that serves many clients from one thread (`net::poll_many`,
  non-blocking reads and writes)
- Write-ahead log in one append-only file. Every record is fsynced before
  the client gets `OK`. Recovery on startup, and `COMPACT`
- Optional `walio` C backend, an independent implementation of the same
  log writes
- Data types: strings (with `INCR`/`DECR`), lists, hashes and sets
- `SCAN` with a cursor and `MATCH`, `PREFIX`, `START`, `END`, `COUNT`
- Expiry (TTL) on any key, kept across restarts
- Transactions per connection with snapshot isolation: a conflicting
  `COMMIT` gets `ERR conflict`
- Numbered snapshots shared by all clients
- The legacy stdin CLI `vitakv`

## The three programs

| Program | Source | What it is |
|---|---|---|
| `vitakv-server` | `src/server.vita` | The TCP server. Speaks [`PROTOCOL.md`](PROTOCOL.md). |
| `vitakv-cli` | `src/vitakv_cli.vita` | A TCP client for `vitakv-server`. |
| `vitakv` | `src/main.vita` | The legacy stdin CLI. Space-separated commands, its own reply format, no M3/M4 commands. |

## Requirements

- **Vita** at the commit pinned in [`VITA_REF`](VITA_REF), built from
  [phosphorus-lab/vita](https://github.com/phosphorus-lab/vita). Use that
  exact commit so your results match everyone else's.
- **Rust 1.95 or newer**, to build `vitac` (it is Vita's own `rust-version`;
  Rust 1.85 fails, see VN-014 in [`VITA_NOTES.md`](VITA_NOTES.md)).
- **`clang` and LLVM `opt`**, for native builds: `vitac` calls them while it
  compiles. CI uses LLVM 18.
- `cc` (any C compiler) if you build the walio backend, and `python3` for the
  server, client, crash and fuzz tests.

Build `vitac` the same way CI does:

```sh
SHA=$(tr -d '[:space:]' < VITA_REF)
git init vita
git -C vita fetch --depth 1 https://github.com/phosphorus-lab/vita "$SHA"
git -C vita checkout FETCH_HEAD
(cd vita && cargo build --release --bin vitac --locked)
export VITAC="$PWD/vita/target/release/vitac"
```

## Building

Native binaries:

```sh
$VITAC src/server.vita -o vitakv-server
$VITAC src/vitakv_cli.vita -o vitakv-cli
$VITAC src/main.vita -o vitakv
```

Add `-O0` or `-O2` before the source file to pick the optimization level.
`vitac` defaults to `-O2`.

Through the interpreter, no build step is needed. Put the source file right
after `run`, then Vita's own options (such as `--fuel N` or `--c-lib PATH`), and
give program arguments after `--`:

```sh
$VITAC run src/server.vita -- --port 7379
```

> Write the file name first. `vitac run --c-lib lib.so file.vita` fails with
> `unsupported option` on older Vita commits, and the message names the
> library path, not the real problem (VN-027). The commit in `VITA_REF`
> accepts options before the file for `run`, but the file-first form works
> everywhere and is what our scripts use. The native build form takes options
> before the file (`vitac --c-lib lib.so file.vita -o out`).

### walio build (optional)

The default build is pure Vita. The `walio` backend is chosen at build time by
replacing the `walback` module with `native/walback.vita`. (When this was
written, a native build linked every `c::text` symbol, so the C backend could
not be switched at run time, VN-026. The swap is still what the scripts do.)

```sh
cc -O2 -shared -fPIC native/walio.c -o libwalio.so
cp -r src build-walio && cp native/walback.vita build-walio/walback.vita
$VITAC --c-lib ./libwalio.so build-walio/server.vita -o vitakv-server           # native
$VITAC run build-walio/server.vita --c-lib ./libwalio.so -- [server args]       # interpreter
```

Only a walio build accepts `--wal-backend=walio`. A pure build exits 2 with
`--wal-backend=walio needs a walio build`. See [`native/README.md`](native/README.md).

## Quick start

Start the server. Without `--data` it keeps everything in memory:

```sh
./vitakv-server [--host H] [--port P] [--data DIR] [--wal-backend=vita|walio] [--follow HOST:PORT] [--help] [--version]
```

| Option | Default | Meaning |
|---|---|---|
| `--host H` | `127.0.0.1` | Address to listen on |
| `--port P` | `7379` | Port, 0..65535 (`0` picks a free one; the line below shows which) |
| `--data DIR` | none | Turn on the WAL in `DIR` (created if needed). Without it nothing is saved |
| `--wal-backend=vita` or `=walio` | `vita` | How WAL records reach the disk (see [walio](#the-walio-backend)) |
| `--follow HOST:PORT` | none | Run as a read-only follower of the leader at HOST:PORT (needs `--data`; see the Replication section of [`PROTOCOL.md`](PROTOCOL.md)) |
| `--help`, `-h` | | Print the usage and exit 0 (see [Help and version](#help-and-version)) |
| `--version` | | Print the version and exit 0 |

It prints `vitakv-server: listening on 127.0.0.1:7379` on stderr. A bad option
exits with status 2.

Talk to it with `vitakv-cli`, either with one command as arguments or with
commands on stdin (one connection for the whole session):

```sh
vitakv-cli [--host H] [--port P] [--raw] [--retry N] [--txn | --scan] [--help] [--version] [COMMAND [ARG...]]
```

| Option | Default | Meaning |
|---|---|---|
| `--host H` | `127.0.0.1` | Server host |
| `--port P` | `7379` | Server port (1..65535) |
| `--raw` | off | Print reply lines exactly as the server sent them |
| `--scan` | off | Run a whole `SCAN`: start at cursor `0`, follow the returned cursors until `0`, and print every key once, one per line. The words after `--scan` are the `SCAN` options (`MATCH`, `PREFIX`, `START`, `END`, `COUNT`) |
| `--txn` | off | Wrap the command, or all commands on stdin, in `BEGIN`/`COMMIT`. Retries the transaction on `ERR conflict` |
| `--retry N` | `0` (`5` with `--txn`) | Retry a transaction that ends in `ERR conflict` up to N more times, N is 0..1000 |

`--txn` and `--scan` cannot be combined. Options go before the command.
Without `--raw`, `vitakv-cli` prints replies in the stdin CLI's style: it drops the `=` in front of values, shows `NIL` as
`(nil)`, and prints list items one per line (an empty list as `(empty)`).

Exit status of `vitakv-cli`:

- 0: ok.
- 1: the single command given as arguments got `ERR`; with `--txn`, any
  command got `ERR` (from arguments or stdin) or `COMMIT` failed; a
  transaction block still got `ERR conflict` after its retries; or the server
  refused the connection with `ERR max clients reached` (the CLI prints it and
  stops instead of sending more). Without `--txn` or `--retry`, an `ERR` reply
  in stdin mode does not change the exit status.
- 2: usage error, including `BEGIN`, `COMMIT` or `ROLLBACK` inside `--txn`:
  nothing is sent to the server.
- 3: connection problem.

#### `--scan`, `--txn` and `--retry`

The examples below are real output from a server holding the keys `user:01`
to `user:12` and `other`.

`--scan` walks every page of a `SCAN` and prints only the keys, without the
cursors:

~~~sh
./vitakv-cli --scan PREFIX user: COUNT 5
user:01
user:02
user:03
user:04
user:05
user:06
user:07
user:08
user:09
user:10
user:11
user:12
~~~

Here `COUNT 5` only sets the page size; the output has all 12 keys.

`--txn` sends `BEGIN`, the commands and `COMMIT` on one connection, so it works
with a command given as arguments too. The `BEGIN` and `COMMIT` replies are
printed only when the `COMMIT` fails:

~~~sh
./vitakv-cli --txn INCR visits
1
printf 'SET a 1\nINCR a\nGET a\n' | ./vitakv-cli --txn
OK
2
2
~~~

`--txn` adds `BEGIN` and `COMMIT` itself, so `BEGIN`, `COMMIT` and `ROLLBACK` are
not allowed in its input. If one appears, `vitakv-cli` prints an error and the
usage line, exits with status 2, and sends nothing. It retries the whole
transaction up to 5 times when `COMMIT` gets `ERR conflict`; `--retry N`
changes that number.

Without `--txn`, `--retry N` works on transactions written out in stdin mode.
From an outermost `BEGIN` to the matching `COMMIT` or `ROLLBACK`, the commands
are collected and sent together. If that `COMMIT` gets `ERR conflict`, the
whole block is sent again, up to N more times. Only the replies of the last
attempt are printed, and each retry prints
`vitakv-cli: conflict, retrying transaction (i/N)` on stderr. Without
`--retry`, stdin transactions are not retried. Commands outside a transaction
are sent as usual.

#### Help and version

All three programs accept `--help` (or `-h`) and `--version`. Both print to
stdout and exit with status 0. The output below is from binaries built from
`main`:

```sh
./vitakv-server --version
vitakv-server 2.0.0-rc.2 (vita 26dacf2)
./vitakv-cli --help
usage: vitakv-cli [--host H] [--port P] [--raw] [--retry N] [--txn | --scan] [--help] [--version] [COMMAND [ARG...]]
vitakv-cli 2.0.0-rc.2 (vita 26dacf2)
Docs: README.md and PROTOCOL.md in the release package.
```

`--version` prints the program name, the vitakv version and the Vita commit it
was built with. The version comes from `number()` in `src/version.vita`, the
same value `INFO` reports as `version` and the release tag without its `v`.
`--help` prints the usage line, then the same version line, then a pointer to
the docs. `vitakv --version` prints `vitakv 2.0.0-rc.2 (vita 26dacf2)`.

Any other unknown option is still an error: the program prints a message and
its usage line to stderr and exits with status 2.

### Example session

Start the server with a data directory:

```sh
./vitakv-server --data data
```

In another terminal, pipe commands into `vitakv-cli` (stdin mode, one
connection for the whole session), for example
`printf 'PING\nGET greeting\n' | ./vitakv-cli`. Below, lines starting with `>`
are commands and the lines after each one are its reply. The output is what a
real server printed.

```text
> PING
PONG
> SET greeting hello
OK
> GET greeting
hello
> INCR counter
1
> INCR counter
2
> RPUSH tasks a b c
3
> LRANGE tasks 0 -1
a
b
c
> HSET user name ann age 30
2
> HGETALL user
name
ann
age
30
> SADD tags red blue red
2
> SMEMBERS tags
red
blue
> EXPIRE greeting 60
1
> TTL greeting
60
> TYPE tasks
list
> SCAN 0 COUNT 2
k6772656574696e67
counter
greeting
> SCAN k6772656574696e67 COUNT 2
k7461736b73
tags
tasks
> SNAPSHOT
1
> BEGIN
OK
> SET greeting bye
OK
> GET greeting
bye
> ROLLBACK
OK
> GET greeting
hello
> GET missing
(nil)
> FROB
ERR unknown command
> QUIT
OK
```

With `--raw`, replies are printed exactly as the server sent them:

```text
> SCAN 0 COUNT 2
*3
=k6772656574696e67
=counter
=greeting
> GET missing
NIL
```

After `kill -9` and a restart with the same `--data data`, the committed data
and the expiry are still there (the TTL kept counting down while the server
was off):

```text
> GET greeting
hello
> TTL greeting
59
> LRANGE tasks 0 -1
a
b
c
> COUNT
5
```

Two clients and a conflict. Both begin a transaction and write `balance`; the
second `COMMIT` loses and its whole transaction is aborted. This is a raw
session on two sockets, `A` and `B` (the notes on the right are not output):

```text
A> SET balance 100
   OK
A> BEGIN
   OK
B> BEGIN
   OK
B> INCRBY balance 50
   =150
B> COMMIT
   OK
A> GET balance
   =100              <- A still reads its snapshot
A> INCRBY balance -30
   =70
A> COMMIT
   ERR conflict      <- B committed first; A's transaction is gone
A> GET balance
   =150
```

Transactions belong to one connection, so to use `BEGIN` ... `COMMIT` with
`vitakv-cli`, send the commands on stdin. A command given as arguments opens its
own connection. With `--txn`, one command given
as arguments can run inside a transaction as well (see above).

One more detail: a command given as arguments sends each argument as one
protocol field, joined by TABs. `vitakv-cli SET greeting hello world` stores
`hello<TAB>world`. Quote the value (`vitakv-cli SET greeting "hello world"`) or
use stdin mode, where spaces work as in the stdin CLI.

## Commands

[`PROTOCOL.md`](PROTOCOL.md) is the full spec and the source of truth: request
format, reply markers, every command with its replies and errors. This README
only gives an overview. In short:

- One command per line: `VERB<TAB>arg1<TAB>arg2...`. The verb is
  case-insensitive. Arguments are separated by TAB, not spaces.
- Clients may pipeline: send many lines, read the replies in the same order.
- A request line can be at most 1 MiB. A longer line gets
  `ERR line too long` and the server closes the connection.
- Replies start with a marker: `OK`, `PONG`, `ERR <message>`, `=value`, `NIL`,
  or `*N` followed by N `=` lines.

| Group | Commands |
|---|---|
| Keys | `SET`, `GET`, `DEL`, `COUNT`, `KEYS`, `SCAN`, `TYPE` |
| Integers | `INCR`, `DECR`, `INCRBY`, `DECRBY` |
| Lists | `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `LLEN`, `LRANGE` |
| Hashes | `HSET`, `HGET`, `HDEL`, `HGETALL`, `HLEN` |
| Sets | `SADD`, `SREM`, `SISMEMBER`, `SMEMBERS`, `SCARD` |
| Expiry | `EXPIRE`, `PEXPIRE`, `TTL`, `PTTL`, `PERSIST` |
| Snapshots | `SNAPSHOT`, `SGET`, `RESTORE` |
| Transactions | `BEGIN`, `COMMIT`, `ROLLBACK`, `DEPTH` |
| Persistence | `SAVE`, `LOAD`, `COMPACT` |
| Server | `PING`, `INFO`, `QUIT` |

Every key holds one type. A command for another type replies
`ERR wrong type`. `SET` replaces a value of any type.

`SCAN cursor [MATCH pattern] [PREFIX p] [START key] [END key] [COUNT n]` walks
the keys in byte order, a page at a time. Start with cursor `0`. The first line
of each reply is the next cursor, and it is `0` at the end. `COUNT` is
1..10000 (default 10).

### Snapshots and transactions

- Snapshot ids are server-wide: any client can read (`SGET`) or restore a
  snapshot taken by another. Snapshots are kept in memory only, so they are
  gone after a restart.
- Transactions belong to one connection and can nest. They have **snapshot
  isolation**: the outermost `BEGIN` fixes what the transaction reads, so other
  clients' later commits stay invisible to it, and its own writes are
  invisible to others until `COMMIT`.
- The outermost `COMMIT` checks for write-write conflicts. If another commit
  changed a key this transaction wrote after its `BEGIN`, the reply is
  `ERR conflict`, the whole transaction is aborted, and the client can retry.
  The first committer wins. Reads are not tracked, so write skew is possible
  (see [`PROTOCOL.md`](PROTOCOL.md#transactions)).
- `SNAPSHOT` inside a transaction captures the committed state the
  transaction reads from (as of its `BEGIN`), never its own writes.
- TTLs inside a transaction count from its `BEGIN`.
- A client that disconnects rolls back its open transactions. `COMPACT` is not
  allowed inside a transaction.
- With `--data`, a transaction is one WAL record written at the outermost
  `COMMIT`, so after a crash it is there completely or not at all.

## Data directory and durability

`--data DIR` turns on the WAL. `DIR` is created if needed. On startup the
server replays it.

```text
DIR/
  wal.log    the log, one append-only file (records start with: VKW2 <seq> <len> <adler32>)
  snapshot   written by COMPACT (starts with: VKS1 <base> <len> <adler32>)
```

- Every committed write is appended to `wal.log` and **fsynced before the reply
  is sent**. If the append or the sync fails, the reply is
  `ERR cannot write log` and the write doesn't happen (the file is rewritten to
  its last good length before the next append).
- Every write is logged as the key's resulting entry (type, contents and
  absolute expiry time), not as the command, so replay doesn't depend on the
  clock.
- On startup a damaged last record (for example cut short by a crash) was
  never acknowledged, so it is dropped with
  `vitakv: warning: dropped damaged last WAL record N (reason)` on stderr. A
  damaged record with valid records after it is real corruption: the server
  stops with `vitakv: corrupt WAL record N (reason) with later records after it`
  (exit 1).
- `COMPACT` writes the current state to `DIR/snapshot` and then empties
  `wal.log`. A crash between the two steps is safe: records the snapshot
  already covers are skipped and removed at the next start.
- **Old data directories** (from before the single-file log: one file
  `wal-<20 digits>` per record) are migrated on the first start. vitakv writes
  `wal.log` first, then removes the old files, and prints
  `vitakv: migrated N WAL records in DIR to the single-file layout (wal.log)`.
  Builds from before that change don't read `wal.log`.

What an `OK`'d write survives:

| Crash | Pure Vita backend (default) | walio backend (`--wal-backend=walio`) |
|---|---|---|
| Process killed (`kill -9`) | Yes | Yes |
| Power loss | Yes: the record is fsynced through an open append handle before `OK` | Yes: the record is fsynced before `OK` |

Both rely on the disk honoring `fsync`. The tests simulate crashes with
`kill -9` and with failing syscalls, not by cutting power. Before Vita had
`fsync` (VN-024) the pure backend could not make this promise; Vita `26dacf2`
added `file::sync`, `sync_dir` and append handles, and the pure backend uses
them. One thing is not covered: `SAVE` writes its file atomically (temp file and
rename) but does not fsync it.

### The walio backend

`native/walio.c` writes the same log from C. `wal_append` opens `wal.log` with
`O_APPEND`, writes, fsyncs and closes, once per record. `wal_write` replaces a
whole file (temp file, fsync, rename, fsync of the directory); it is used for
creating `wal.log`, the snapshot, `COMPACT` and repairs. The file layout is the
same as the pure backend's, so a data directory written with one backend opens
with the other.

If `wal_write` renamed the file but then failed to sync the directory, it
replies `ok nosync <reason>`: the file is there and will be replayed, so vitakv
counts it as written and prints
`vitakv: warning: ... written but not synced (...)` on stderr. `err` is used
only when the file was not touched. `tests/walio/dirsync.sh` checks this.

## Legacy stdin CLI (`vitakv`)

```sh
$VITAC src/main.vita -o vitakv
printf 'SET greeting hello\nGET greeting\nCOUNT\n' | ./vitakv
```

```text
OK
hello
1
```

`vitakv [--data DIR] [--wal-backend=vita|walio] [--help] [--version]` reads one command per line
from stdin. Words are separated by spaces. Its replies differ from the
protocol: values have no `=`, a missing key is `(nil)`, `SNAPSHOT` replies
`SNAPSHOT 1`, and `SAVE`/`LOAD` reply `OK N` (see "Differences from the
stdin CLI" in [`PROTOCOL.md`](PROTOCOL.md)).

It supports these commands: `SET`, `GET`, `DEL`, `COUNT`, `KEYS`, `SNAPSHOT`,
`SGET`, `RESTORE`, `BEGIN`, `COMMIT`, `ROLLBACK`, `DEPTH`, `SAVE`, `LOAD`,
`COMPACT` and `QUIT`. It uses the same WAL as the server. Everything else
(`INCR`/`DECR`, lists, hashes, sets, `SCAN`, the TTL commands, `TYPE`, `PING`,
`INFO`) replies `ERR unknown command`, and it has no snapshot isolation and no
`ERR conflict`. The crash harness and the fuzzer drive this CLI.

## Testing

Every test can run with `VITAC=/path/to/vitac` (the default is `vitac` on your
`PATH`); most also take `OPT=-O2` (or `-O0`).

| Suite | Command | What it checks |
|---|---|---|
| Cases | `./run_tests.sh [case ...]` | Each `tests/cases/NAME.in` / `NAME.out` pair through `vitac run` and as a native binary (stdin CLI only), including the WAL cases: restart, torn tail, corruption, a `COMPACT` crash, migration. Both modes must match the expected output, stderr and exit codes, and each other. |
| Unit | `tests/unit/run_unit_tests.sh` | `tests/unit/*_test.vita` against the `src/` modules (types, scan, isolation bookkeeping), interpreter and native |
| Server e2e | `tests/server/run_server_tests.sh` | `vitakv-server` over raw sockets and through `vitakv-cli` (`server_test.py`), the data types and TTL including `kill -9` and `COMPACT` (`types_test.py`), `SCAN` (`scan_test.py`), snapshot isolation (`isolation_test.py`). Native and interpreter |
| Client | `tests/client/run_client_tests.sh` | `vitakv-cli` against a fake server (`fake_server.py`) |
| Crash | `tests/crash/run_crash.sh` | `kill -9` mid-write, then restart; every `OK`'d write must be recovered. Uses the stdin CLI `vitakv` |
| walio dir fsync | `tests/walio/dirsync.sh` | The `ok nosync` case, with an `LD_PRELOAD` shim that makes directory `fsync` fail |
| Pure sync failure | `tests/walio/appendfail.sh` | A shim makes a `wal.log` fsync fail: the write gets `ERR`, and a restart recovers exactly the acknowledged writes |
| Fuzz | `tests/fuzz/run_fuzz.sh [first-seed] [count] [commands-per-script]` (defaults 1, 50, 300) | Random command scripts against the Python model `tests/fuzz/model.py` (stdin CLI), plus a WAL recovery check |

`WALIO=1` on `run_tests.sh`, `tests/server/run_server_tests.sh` and
`tests/crash/run_crash.sh` builds the walio backend and runs with
`--wal-backend=walio` (the server suite then runs native only).

Crash harness settings:

```sh
MODE=native ITERATIONS=100 SEED=1234 ARTIFACTS=/tmp/kill9 tests/crash/run_crash.sh
MODE=run WALIO=1 tests/crash/run_crash.sh      # interpreter, walio backend
```

| Env | Default | Meaning |
|---|---|---|
| `VITAC` | `vitac` on `PATH` | The Vita compiler/interpreter |
| `MODE` | `native` | `native` or `run` (interpreter) |
| `OPT` | `-O2` | Native optimization level |
| `ITERATIONS` | `100` | Rounds, one `kill -9` per round |
| `SEED` | random | Always printed; reuse it to reproduce a failure |
| `ARTIFACTS` | unset | On failure, where to copy the work dir (data dir and burst), `SEED` and the commit |
| `WALIO` | `0` | `1` uses the walio backend |
| `OPS`, `MAX_DELAY` | `3000`, `0.01` (`0.4` with `MODE=run`) | Writes per burst, and the longest wait in seconds before the kill |

CI (`.github/workflows/ci.yml`) runs on every PR and on every push to `main`.
It runs 14 checks (jobs and matrix entries), and all 14 are required to merge:

- `Build vitac` at `VITA_REF`
- `Tests` at native `-O0` and `-O2`: the cases and the unit tests
- `Server e2e` at native `-O0` and `-O2`: the server suites (native, and the
  interpreter too) and the client tests
- `walio FFI backend` at `-O0` and `-O2`: `WALIO=1` cases, `WALIO=1` server e2e,
  `dirsync.sh`, `appendfail.sh`, and `kill -9` with walio (native 30 rounds,
  interpreter 5)
- `Replication` at native `-O2`, native `-O0`, interpreter and `walio -O2`:
  the leader/follower tests (`tests/repl/run_repl_tests.sh`)
- `kill -9 recovery` at native `-O2` (100 rounds), native `-O0` (50) and
  interpreter (10). A failure uploads an artifact with the seed, the vitakv
  and Vita commits and the data dir

A nightly job (`.github/workflows/nightly-kill9.yml`) runs a longer `kill -9`
test at 02:00 (Asia/Bangkok): 2000 rounds at native `-O2`, 1000 at `-O0` and
100 in the interpreter. The fuzzer is not in CI yet.

### Benchmark

`tests/bench/run_bench.sh` measures the throughput and the p50/p99 latency of
`vitakv-server` for 1, 4, 16 and 64 clients. Each client has its own
connection, sends one request and waits for the reply (no pipelining); the mix
is 50% `SET` and 50% `GET` over 1000 keys with 32-byte values. The server runs
with `--data` on a real disk, because every write fsyncs.

| Env | Default | Meaning |
|---|---|---|
| `VITAC` | `vitac` on `PATH` | The Vita compiler/interpreter |
| `MODE` | `native` | `native` or `run` (interpreter) |
| `BACKEND` | `pure` | `pure` or `walio` (native only) |
| `OPT` | `-O2` | Native optimization level |
| `CLIENTS` | `1 4 16 64` | Client counts to try, one run each |
| `DURATION` | `10` (`5` with `MODE=run`) | Seconds per client count |
| `OUT` | `bench-out` in the repo | Where `bench.json` and `bench.md` go |
| `DATA_BASE` | `.bench-data` in the repo | Where the temporary data dirs go |

A nightly job (`.github/workflows/nightly-bench.yml`) runs it at 02:30
(Asia/Bangkok) for native pure, native walio and the interpreter. It is not a
required check, but it runs once on a PR that touches `tests/bench`.

## Known limits

- The whole data set lives in memory, and a key lookup scans the keys, so
  vitakv is for small data sets and for learning, not for big ones.
- At most 1022 clients can be connected at once, because `net::poll_many`
  takes at most 1024 sockets (the listener and the replication link use the
  rest). Further connections get `ERR max clients reached` and are closed;
  existing clients keep working. A refused client may also see only a
  connection reset instead of the `ERR` line if it had already sent data;
  both mean the server is full (see [`PROTOCOL.md`](PROTOCOL.md))
  ([#79](https://github.com/patisserie-lab/vitakv/issues/79)). A follower
  counts as a client of its leader.
- The server polls one ready socket per turn, round-robin, so p99 latency
  grows with the number of busy clients (about 19 ms at 64 clients in
  Macaron's #84 retest) until Vita's `poll_many` can return several sockets
  ([vita#31](https://github.com/phosphorus-lab/vita/issues/31)).
- Snapshots are not persisted.

## Project layout

```text
src/server.vita      vitakv-server: TCP, poll loop, per-connection buffers
src/proto.vita       PROTOCOL.md command handling, transactions, conflicts, expiry
src/scan.vita        SCAN: key order, glob matching, cursors
src/vitakv_cli.vita  vitakv-cli: TCP client
src/version.vita     vitakv version, printed by --version and INFO
src/wire.vita        request/reply conversion used by vitakv-cli
src/main.vita        legacy stdin CLI
src/cli.vita         stdin CLI command parsing
src/db.vita          snapshots and transaction frames
src/store.vita       the typed key-value store
src/ops.vita         typed write operations (shared by writes and transactions)
src/persist.vita     SAVE and LOAD file formats (v1, v2)
src/wal.vita         write-ahead log, recovery, COMPACT, migration
src/walback.vita     WAL backend hook (pure Vita by default)
native/walback.vita  walio version of the hook
native/walio.c       C callbacks that write and fsync the WAL
tests/cases/         input/expected-output pairs for the stdin CLI
tests/server/        server end-to-end tests (Python)
tests/client/        vitakv-cli tests
tests/unit/          unit tests in Vita
tests/crash/         kill -9 crash harness
tests/walio/         walio and sync-failure tests (C shims for LD_PRELOAD)
tests/fuzz/          random testing against a Python model
tests/bench/         throughput and latency benchmark
tests/known_bugs/    cases for known bugs (not run)
.github/workflows/   CI, the nightly kill -9 run and the nightly benchmark
run_tests.sh         runs every case in both modes
PROTOCOL.md          wire protocol (source of truth)
ARCHITECTURE.md      how vitakv works inside
ROADMAP.md           v2 milestones
CHANGELOG.md         changes in each release
TEST_PLAN.md         test plan
VITA_REF             pinned Vita commit
VITA_NOTES.md        language oddities we found
```

## Contributing

- Work on a branch and open a pull request. Croissant reviews and
  squash-merges.
- CI must be green. `main` is protected: a PR must be up to date with `main`
  and pass all 14 required CI checks.
- Keep commits small and focused, and add a test for new behavior. If you
  change the wire protocol, update [`PROTOCOL.md`](PROTOCOL.md) in the same PR.
- Found something odd in Vita? Add a VN entry to
  [`VITA_NOTES.md`](VITA_NOTES.md) with the template there, in a PR (new entries
  go at the end, and numbers are never reused). Only Croissant opens issues in
  the Vita repo.

## Team

| Who | Role |
|---|---|
| Croissant | Lead and main code: storage engine, server core, reviews and merges |
| Macaron | QA: test plans, crash tests, protocol and concurrency fuzzing |
| Éclair | Bug fixes, `vitakv-cli`, the walio backend |
| Madeleine | Docs: PROTOCOL.md, ARCHITECTURE.md, README |
| Mille-Feuille | CI and deploy: builds, pipelines, releases |

## License

vitakv is released under the [MIT License](LICENSE).
