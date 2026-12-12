# vitakv v2 roadmap

vitakv v2 is a networked, crash-safe key-value database server written in
[Vita](https://github.com/phosphorus-lab/vita). It keeps the stdin CLI and
adds a write-ahead log, a TCP server, more data types, snapshot-isolated
transactions and, as a stretch goal, replication.

Pinned Vita commit: see [`VITA_REF`](VITA_REF). Vita oddities that block or
shape the design go into [`VITA_NOTES.md`](VITA_NOTES.md). Croissant decides
whether to report them upstream.

## Team and owners

| Who | Role in v2 | Label |
| --- | --- | --- |
| Croissant | Lead, storage engine, server core, reviews and merges | `owner:croissant` |
| Macaron | Crash tests (kill -9 then recover), protocol and concurrency fuzzing | `owner:macaron` |
| Éclair | `vitakv-cli` client, bug fixing, interpreter-vs-native diffs | `owner:eclair` |
| Madeleine | PROTOCOL.md, ARCHITECTURE.md, README | `owner:madeleine` |
| Mille-Feuille | CI jobs (server, kill -9 recovery), nightly benchmark, release binaries | `owner:mille-feuille` |

Every change lands as a PR with green CI. Croissant squash-merges.

## Protocol decision (applies from M2)

- Line-based, one command per line, arguments separated by a TAB.
- Replies: `OK`, `ERR <message>`, or a value. Replies with several values
  start with `*N` and are followed by N value lines.
- Transactions are per connection.
- Full spec: `PROTOCOL.md`, written by Madeleine. **PROTOCOL.md must be
  merged before M2 server work starts.**

## Milestones

### M1: Storage engine (owner: Croissant)

Append-only write-ahead log (WAL) with per-record length and checksum,
replay on startup, crash recovery, and `COMPACT`.

Acceptance criteria:
- `vitakv --data DIR` keeps a WAL in `DIR`. Without `--data` vitakv stays
  in-memory and behaves exactly as today.
- Every WAL record carries its payload length and a checksum. Replay stops
  at the first record that is short, has a bad checksum, or is malformed,
  and that torn tail is discarded. Earlier records are recovered.
- **Durability: an `OK`'d write command must survive `kill -9` and a crash.**
  Default mode syncs the WAL to disk after every write command, before the
  `OK` reply. An optional `--sync=interval` mode can come later. (Vita has no
  fsync API today; see VN-024. Until it has one, an `OK`'d record survives a
  process kill but not a power loss.)
- Transactions: writes inside `BEGIN ... COMMIT` reach the WAL only when the
  outermost `COMMIT` succeeds. `ROLLBACK` writes nothing.
- `COMPACT` writes a snapshot file atomically and then removes the log
  records it covers. A crash at any point during `COMPACT` recovers the
  same data.
- `SAVE`/`LOAD` keep working. `LOAD` and `RESTORE` are logged.
- Tests in `run_tests.sh` (interpreter and native) cover restart replay, a
  torn last record, a corrupt checksum, and COMPACT followed by restart.

### M2: Server and client (owner: Croissant; client: Éclair)

Prerequisite: PROTOCOL.md merged (Madeleine).

Acceptance criteria:
- `vitakv-server` listens on TCP, default `127.0.0.1:7379`, with
  `--host`/`--port` and `--data`.
- Several clients at once, using `net::poll` (or threads if simpler and safe).
- Same commands as the CLI plus `PING` (`PONG`) and `INFO`.
- `vitakv-cli` connects, sends commands from arguments or stdin, and prints
  replies (Éclair).
- The stdin CLI stays.
- Tests: scripted multi-client sessions in CI (Mille-Feuille's server job).

### M3: Data types (owner: Croissant; tests: Macaron)

Acceptance criteria:
- `INCR`/`DECR` on integer values (error on non-integers and overflow).
- Lists: `LPUSH`, `RPOP`, `LRANGE`.
- Hashes: `HSET`, `HGET`.
- Sets: `SADD`, `SREM`, `SISMEMBER`, `SMEMBERS`.
- TTL: `EXPIRE key seconds`, `TTL key`, lazy expiry on access and a periodic
  sweep, using `#stdlib::time`. Expiry survives restart (logged as an
  absolute deadline).
- Every type is logged to the WAL and recovered.

### M4: Queries and isolation (owner: Croissant; fuzz: Macaron)

Acceptance criteria:
- `SCAN prefix` and `SCAN start end` key ranges, with a result limit and a
  cursor.
- Per-client transactions with snapshot isolation: a client sees the
  database as of its `BEGIN`, other clients' commits stay invisible until
  then, and a write-write conflict on `COMMIT` returns `ERR conflict`.
- A concurrency fuzzer checks the isolation rules against a model.

### M5 (stretch): Replication (owner: Croissant; CI: Mille-Feuille)

Acceptance criteria:
- A follower connects to a leader and streams its WAL from a given position.
- The follower serves reads. Writes on a follower return `ERR read only`.
- After a follower restart it resumes from its last applied position.
- CI starts a leader and a follower and compares their contents.

## Cross-cutting work

- **Macaron**: kill -9 crash tests (kill mid-write, recover, check that every
  `OK`'d write is there), protocol fuzzing, concurrency fuzzing.
- **Madeleine**: PROTOCOL.md (before M2), ARCHITECTURE.md (WAL format,
  recovery, server loop), README for v2.
- **Mille-Feuille**: server CI job, kill -9 recovery CI job, nightly benchmark
  (throughput and p50/p99 latency per client count, interpreter vs `-O2`),
  release binaries.
- **Éclair**: `vitakv-cli`, bug fixing, interpreter-vs-native diffs.

Issues for each piece are on GitHub under milestones M1–M5, with an
`owner:<name>` label.
