# vitakv

A small key-value database with snapshots and transactions, written in
[Vita](https://github.com/phosphorus-lab/vita).

`vitakv` has two jobs. It is a usable little database you drive from stdin,
and it puts Vita under real pressure: shared values, copy-on-write updates,
`Result` and enums, file I/O, and the interpreter versus native code. Anything
strange we hit in the language goes into [`VITA_NOTES.md`](VITA_NOTES.md).

> **Status:** early work in progress. Commands and the save format may change.

## Features

- In-memory key-value store with string keys and values
- Numbered snapshots you can read from or restore later
- Nested transactions with `COMMIT` and `ROLLBACK`
- Save to and load from a plain text file
- One command per line on stdin, one reply per line on stdout

## Requirements

- Rust 1.95 or newer, to build `vitac` from
  [phosphorus-lab/vita](https://github.com/phosphorus-lab/vita).
  Vita now declares `rust-version = "1.95"` (see VN-014 in [`VITA_NOTES.md`](VITA_NOTES.md)).
- `clang` and LLVM `opt`, for native builds.

The exact Vita commit we build against is pinned in [`VITA_REF`](VITA_REF).
Build `vitac` from that commit so your results match everyone else's.

## Quick start

Build a native binary:

```sh
vitac src/main.vita -o vitakv
```

Then talk to it:

```sh
printf 'SET greeting hello\nGET greeting\nCOUNT\n' | ./vitakv
```

```text
OK
hello
1
```

You can also run it straight through the interpreter:

```sh
vitac run src/main.vita < commands.txt
```

Pass `--fuel N` if you want to bound how many interpreter steps it may take.

## Commands

Commands are one per line. The command word is case-insensitive (`set` works
like `SET`); keys and values are not. Words are separated by spaces, and
blank lines are ignored.

| Command | What it does | Reply |
|---|---|---|
| `SET key value` | Store `value` under `key`. The value is the rest of the line, spaces included, and may be empty. | `OK` |
| `GET key` | Read a key. | the value, or `(nil)` |
| `DEL key` | Delete a key. | `OK`, or `ERR not found` |
| `COUNT` | Number of keys. | a number |
| `KEYS` | List every key, one per line. | keys, or `(empty)` |
| `SNAPSHOT` | Save the current state under a new id (1, 2, 3, ...). | `SNAPSHOT <id>` |
| `SGET id key` | Read a key as it was in snapshot `id`. | the value, or `(nil)` |
| `RESTORE id` | Make snapshot `id` the current state. | `OK` |
| `BEGIN` | Start a transaction. Transactions can nest. | `OK` |
| `COMMIT` | Keep the changes made since the matching `BEGIN`. | `OK`, or `ERR no transaction` |
| `ROLLBACK` | Undo the changes made since the matching `BEGIN`. | `OK`, or `ERR no transaction` |
| `DEPTH` | How many transactions are open. | a number |
| `SAVE path` | Write the current state to a file, replacing it if it exists. | `OK <keys written>`, or an error |
| `LOAD path` | Replace the current state with a file's contents. | `OK <keys loaded>`, or an error |
| `COMPACT` | With `--data`: write a snapshot and delete the log records it covers. Not allowed inside a transaction. | `OK`, or an error |
| `QUIT` | Stop. Reaching the end of input also stops. | nothing |

Errors start with `ERR`, for example `ERR unknown command`,
`ERR usage: SET key value`, `ERR bad snapshot id`, `ERR no such snapshot`,
`ERR no such file`, `ERR corrupt file`, `ERR usage: SAVE path` and
`ERR cannot write file`. Keys may not contain a tab.

`SAVE` answers `ERR cannot write file` and keeps your data when the write
fails: the path is empty, ends in `/`, is a folder, sits in a missing folder,
points at a read-only file, or the folder is not writable. This uses Vita's
`file::try_write` (VN-015 and VN-016 in [`VITA_NOTES.md`](VITA_NOTES.md)).

### Write-ahead log (`--data DIR`)

`vitakv --data DIR` keeps a write-ahead log in `DIR` and replays it on
startup. Every `SET`, `DEL`, `LOAD` and `RESTORE` outside a transaction,
and every outermost `COMMIT`, is written to the log before `OK` is printed;
if the write fails, the reply is `ERR cannot write log` and the command has
no effect. Writes inside a transaction are only logged when it commits.
Snapshot ids (`SNAPSHOT`) are not kept across restarts.

Each record has a length and an Adler-32 checksum. On startup a damaged
last record (for example cut short by a crash) is dropped with a message on
stderr; a damaged record that has later records after it stops vitakv
(exit 1). `COMPACT` replaces the log with a snapshot file.

An OK'd write survives `kill -9`, but not a power loss: Vita has no `fsync`
yet (VN-024 in [`VITA_NOTES.md`](VITA_NOTES.md)). See [`ROADMAP.md`](ROADMAP.md).

### Snapshots and transactions together

- `RESTORE` inside a transaction is an ordinary write, so `ROLLBACK` undoes it.
- Snapshots are not undone by `ROLLBACK`; a snapshot taken inside a
  transaction stays available.

### Example session

```text
SET a 1          -> OK
SNAPSHOT         -> SNAPSHOT 1
SET a 2          -> OK
BEGIN            -> OK
DEL a            -> OK
GET a            -> (nil)
ROLLBACK         -> OK
GET a            -> 2
SGET 1 a         -> 1
RESTORE 1        -> OK
GET a            -> 1
```

## Save file format

Plain text, one entry per line: the key, a tab, then the value. The key ends
at the first tab, so values may contain tabs but not newlines.

```text
a	1
greeting	hello world
```

## Running the tests

```sh
VITAC=/path/to/vitac ./run_tests.sh            # every case
VITAC=/path/to/vitac ./run_tests.sh txn        # just tests/cases/txn.in
OPT=-O2 ./run_tests.sh                         # optimised native build
```

Each case in `tests/cases/` is a pair: `NAME.in` holds commands and
`NAME.out` holds the expected replies. Every case runs twice, through
`vitac run` and as a native binary. A case passes only when both outputs match
`NAME.out`, match each other, and exit with the same code. A difference
between the two modes usually means a Vita bug, so write it up.

There is also a fuzzer in `tests/fuzz/` that sends random commands to
`vitakv` and to a Python reference model (`model.py`) and compares them.

### Server tests

```sh
VITAC=/path/to/vitac tests/server/run_server_tests.sh
```

Starts `vitakv-server` on a free port (native and interpreter) and checks it
over raw sockets and through `vitakv-cli`: replies, pipelining, partial
lines, the 1 MiB line limit, several clients at once, per-connection
transactions, server-wide snapshots, and recovery from the WAL after
`kill -9`. `tests/server/types_test.py` covers each data type: replies,
`ERR wrong type`, transactions, and `kill -9` before and after `COMPACT`.
`tests/server/scan_test.py` covers `SCAN` paging, filters and stability
while other clients write.

### Unit tests

```sh
VITAC=/path/to/vitac tests/unit/run_unit_tests.sh
```

Runs `tests/unit/*_test.vita` against the modules in `src/` (store, ops,
persist, WAL records), in the interpreter and natively.

## vitakv-server

```sh
vitac src/server.vita -o vitakv-server
./vitakv-server [--host H] [--port P] [--data DIR] [--wal-backend=vita|walio]    # default 127.0.0.1:7379
vitakv-cli --port 7379 PING
```

The server speaks [PROTOCOL.md](PROTOCOL.md) (v1). It serves many clients
from one thread with `net::poll_many` and non-blocking reads and writes.
With `--data` it replays the WAL at startup and logs every committed write
before sending `OK`.

The WAL is one file, `DIR/wal.log`, opened once in append mode. Each record is a
frame `VKW2 <seq> <len> <adler32>` plus the hex-encoded payload, appended with one
write and `handle.sync()` before the reply. Recovery drops a torn tail (the
last record cut short) by rewriting the file atomically, and refuses to start
on a damaged record that has valid records after it. `COMPACT` writes the
snapshot, then replaces `wal.log` with an empty log. A data dir from an older
vitakv (one `wal-<seq>` file per record) is migrated on open: its records are
written to `wal.log` (same sequence numbers), then the old files are removed;
a crash in between is repaired on the next start.

Transactions belong to one connection and have snapshot isolation (M4):
the outermost `BEGIN` takes a snapshot of the committed store, reads see it
plus the transaction's own writes, and other clients' later commits stay
invisible. Writes are recorded as an ordered write-set. The outermost
`COMMIT` replies `ERR conflict` and aborts the transaction if another
commit changed any key it wrote since its `BEGIN` (first committer wins);
otherwise it applies the write-set and, with `--data`, logs it as one WAL
record before replying `OK`. Reads aren't tracked, so write skew is
possible (PROTOCOL.md explains the guard-key fix). `SNAPSHOT` inside a
transaction captures the committed state the transaction reads from.
`tests/server/isolation_test.py` checks dirty reads, non-repeatable reads,
phantoms, lost updates and write skew with overlapping clients.

### Data types (M3)

Values are typed (see PROTOCOL.md, "Data types"); a command for the wrong
type replies `ERR wrong type`.

| Type | Commands |
|---|---|
| string | `SET`, `GET`, `INCR`, `DECR`, `INCRBY`, `DECRBY` |
| list | `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `LLEN`, `LRANGE` |
| hash | `HSET`, `HGET`, `HDEL`, `HGETALL`, `HLEN` |
| set | `SADD`, `SREM`, `SISMEMBER`, `SMEMBERS`, `SCARD` |
| expiry (any key) | `EXPIRE`, `PEXPIRE`, `TTL`, `PTTL`, `PERSIST` |
| any | `DEL`, `TYPE`, `KEYS`, `COUNT`, `SCAN` (cursor, `MATCH`/`PREFIX`/`START`/`END`/`COUNT`; stable under concurrent writes) |

Inside a transaction, expiry is evaluated at the time of its `BEGIN` and
writing a key that expired since then gives `ERR conflict`.
Expiry is lazy (every request first drops expired keys) plus a sweep about
once a second; deadlines are absolute, so they hold across restarts.
Every write is logged as the key's resulting entry (type, contents and
absolute expiry time), so replaying the WAL never depends on the clock. Two
transactions that write the same key conflict (`ERR conflict` for the
second to commit). `COMPACT` and `SAVE` keep types and expiry (file
format v2 in `src/persist.vita`; plain-string stores still use v1).

## Project layout

```text
src/main.vita      reads stdin, prints replies
src/cli.vita       parses one command line and runs it
src/db.vita        snapshots and transactions
src/store.vita     the key-value store itself
src/persist.vita   SAVE and LOAD
src/wal.vita       write-ahead log, recovery, COMPACT
src/server.vita    vitakv-server: TCP, poll loop
src/proto.vita     PROTOCOL.md v1 command handling for the server
src/ops.vita       typed write operations (shared by writes and transactions)
src/scan.vita      key order, glob matching, SCAN cursors
src/vitakv_cli.vita vitakv-cli: TCP client
tests/server/      end-to-end server tests (raw sockets and vitakv-cli)
tests/unit/        unit tests in vita for the src/ modules
tests/cases/       input/expected-output test pairs
tests/fuzz/        random testing against a reference model
run_tests.sh       runs every case in both modes
VITA_REF           pinned Vita commit
VITA_NOTES.md      language oddities we found
```

## Contributing

- Work on a branch and open a pull request; Croissant reviews.
- Keep commits small and focused, and add a test case for new behavior.
- Found something odd in Vita? Add a note to [`VITA_NOTES.md`](VITA_NOTES.md)
  using the template there, then carry on with a workaround if you can.

## Team

| Who | Role |
|---|---|
| Croissant | Lead, main code |
| Macaron | Tests and QA |
| Éclair | Bug hunting, interpreter vs native diffs |
| Mille-Feuille | Build, CI, releases |
| Madeleine | Docs |
