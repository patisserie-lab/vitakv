# vitakv architecture

This is a tour of how vitakv works inside, for someone who is about to change
it. It describes the code on `main` (Vita pinned in [`VITA_REF`](VITA_REF)).
Everything here comes from the source; where a test shows the behavior, the
test is named. The wire protocol itself is in [`PROTOCOL.md`](PROTOCOL.md),
which stays the source of truth. This file explains the machinery behind it.
How to build, run and test is in the [README](README.md).

Vita terms used below: a source file is a **planet**, and `#name;` at the top
of a file imports the planet `name.vita` that sits next to it. Notes about
oddities in the language are numbered **VN-0NN** in
[`VITA_NOTES.md`](VITA_NOTES.md).

Contents: [Overview](#overview) ·
[Values, not objects](#values-not-objects) · [The server loop](#the-server-loop) ·
[Handling a request](#handling-a-request) ·
[The store and data types](#the-store-and-data-types) · [Expiry](#expiry-ttl) ·
[Transactions](#transactions-and-snapshot-isolation) ·
[The write-ahead log](#the-write-ahead-log) · [walio](#the-walio-backend-and-the-walback-planet) ·
[SAVE and LOAD](#save-and-load-files) · [The stdin CLI](#the-legacy-stdin-cli) ·
[Limits and known gaps](#limits-and-known-gaps) · [Tests](#how-the-tests-map-to-the-code)

## Overview

```mermaid
flowchart LR
    subgraph programs
        server["server.vita<br/>vitakv-server"]
        vcli["vitakv_cli.vita<br/>vitakv-cli"]
        main["main.vita<br/>stdin CLI vitakv"]
    end
    server --> proto
    server --> wal
    server --> walback
    server --> db
    server --> store
    proto --> ops
    proto --> scan
    proto --> db
    proto --> persist
    proto --> store
    proto --> wal
    ops --> persist
    ops --> store
    wal --> persist
    wal --> store
    wal --> walback
    persist --> store
    db --> store
    vcli --> wire
    main --> clicmd["cli.vita<br/>stdin commands"]
    main --> wal
    main --> walback
    main --> db
    clicmd --> db
    clicmd --> persist
    clicmd --> store
    clicmd --> wal
    walback -. "swapped at build time" .-> walio["native/walback.vita<br/>native/walio.c"]
```

(The arrows are the `#imports` in each file. `vitakv-cli` is separate: it
only talks to the server over TCP and shares no code with it.)

| Planet | Role |
|---|---|
| `src/server.vita` | The program `vitakv-server`: sockets, the poll loop, per-connection buffers, the 1 MiB line limit, the once-a-second expiry sweep |
| `src/proto.vita` | Everything in [`PROTOCOL.md`](PROTOCOL.md): one request line in, one reply out. Also transactions, conflict detection and expiry bookkeeping. No sockets |
| `src/ops.vita` | The write operations (`SET`, `INCRBY`, `LPUSH`, ...) on a store. Shared by plain writes, writes inside a transaction and the replay of a transaction's write-set at `COMMIT` |
| `src/store.vita` | The in-memory store: a plain value made of parallel arrays |
| `src/scan.vita` | `SCAN`: byte-order comparison, sorting, glob matching, cursors |
| `src/db.vita` | Rollback frames (transaction nesting) and snapshot lists |
| `src/persist.vita` | The text format of a store: `SAVE`/`LOAD` files, the WAL's `STATE` records and the COMPACT snapshot |
| `src/wal.vita` | The write-ahead log: framing, fsync, recovery, `COMPACT`, migration |
| `src/walback.vita` | A tiny hook between `wal.vita` and C. Pure Vita by default; replaced by `native/walback.vita` in a walio build |
| `native/walio.c` | The optional C code that writes and fsyncs the log |
| `src/main.vita`, `src/cli.vita` | The legacy stdin CLI |
| `src/vitakv_cli.vita`, `src/wire.vita` | The TCP client and its pure helper functions |

## Values, not objects

Nothing in vitakv is mutated in place from the outside. A `store::Store` is a
value: every operation takes one and returns a new one. A snapshot is a
binding to the old value (`$snap = store;`), and Vita's copy-on-write keeps that
cheap. The same style runs up the stack:

- `proto::exec(conn, shared, line, clients)` takes the connection state and the
  server-wide state and returns an `Out` with the new versions of both, plus the
  reply text and a "close the connection" flag.
- `server.vita` keeps one `proto::Shared` and one `proto::Conn` per client and
  threads them through every call.
- Because a transaction's private view is just another store value, `ROLLBACK`
  is "put the old value back", and a failed log write is "put the old value
  back" too (`publish` in `proto.vita` keeps `before` for this).

A consequence for readers: when you see `c.db = ...` or `sh.committed = ...` in
`proto.vita` you are updating a local copy that is later returned, not shared
state.

## The server loop

`src/server.vita` runs on one thread. The `main` function opens the WAL (when
`--data` is given), builds the `Shared` state from the recovered store, binds
the listener and then loops forever:

```mermaid
flowchart TD
    A["start of iteration"] --> B{"1000 ms since the last sweep?"}
    B -- yes --> C["proto::sweep: purge expired keys"]
    B -- no --> D
    C --> D{"proto::mod_count > 0?"}
    D -- yes --> E["proto::prune: forget changes older than the oldest open BEGIN"]
    D -- no --> F
    E --> F["net::poll_many over listener + every client, timeout 1000 ms"]
    F --> G{"which entry is ready?"}
    G -- "index 0: listener" --> H["accept every waiting connection, new Conn from Shared"]
    G -- "client i" --> I{"readable, error or hangup?"}
    I -- yes --> J["read_client: try_recv up to 65536 bytes, run every complete line"]
    I -- no --> K
    J --> K["flush: try_send pending output"]
    H --> L["remove_dead"]
    K --> L
    L --> A
```

Details that matter when you change it:

- **One ready socket per iteration.** `net::poll_many` returns the index and
  readiness flags of the *first* ready entry only (it returns `[-1, 0]` on
  timeout). The loop serves that one socket and polls again. Sockets that are
  watched for writing are the ones with pending output (interest 5 = readable
  and writable; interest 1 = readable only).
- **Per-connection state** is the `Client` struct: the stream, an input buffer
  and an output buffer (`bytes::Bytes`), the connection's `proto::Conn`, a
  `close_after_write` flag and a `dead` flag.
- **Buffering and framing.** Input is appended to the client's buffer, and
  `handle_lines` cuts it at every LF. A partial line stays in the buffer until
  the rest arrives. When a chunk has no LF, `read_client` only checks the length
  and does not rescan the buffer (rescanning made a 1 MiB line quadratic and
  very slow in the interpreter; see VN-028).
- **The line limit.** A line may be 1,048,576 bytes long, not counting the LF.
  One byte more, or a buffer that exceeds that size without any LF, queues
  `ERR line too long`, sets `close_after_write` and stops reading from that
  client. The connection is closed once the reply has been flushed. A line that
  is not valid UTF-8 gets `ERR request is not UTF-8` and the connection stays
  open.
- **Pipelining.** `handle_lines` runs *all* complete lines in the buffer, in
  order, and appends each reply to the output buffer, so replies come back in
  request order. Output is sent after the batch. There is no cap on the output
  buffer: a client that pipelines many commands and never reads keeps its replies
  in the server's memory.
- **Writing.** `flush` sends at most 1,000,000 bytes per `try_send` and keeps
  the rest. A `WouldBlock` means "try again next time the socket is writable".
- **Disconnect.** End of stream, a read or write error, or `QUIT` (after its
  `OK` is flushed) calls `drop_client`, which closes the socket and calls
  `proto::disconnect`. That rolls back every open transaction of the
  connection. Nothing needs undoing in shared state, because a transaction's
  writes live only in its connection's private view and write-set until
  `COMMIT`.
- **Blocking work.** Everything runs inline on the one thread, including the
  `fsync` of the log and a large `SCAN`. One slow command delays all clients.
- **Housekeeping.** About once a second the loop calls `proto::sweep` for
  expiry. When there are conflict records it computes the oldest `BEGIN` among
  the live transactions and calls `proto::prune` (see
  [Transactions](#transactions-and-snapshot-isolation)).

## Handling a request

`proto::exec` is the entry point. For each request line it does, in order:

1. Strip a trailing CR. An empty line returns an empty reply (nothing is sent).
2. **Lazy expiry**: `expire_committed` removes keys whose time has passed from
   the committed store.
3. `sync_view`: a connection outside a transaction reads the committed store, so
   its view is refreshed.
4. Split the line at TABs, upper-case the verb and dispatch to a `do_*`
   function. An unknown verb gives `ERR unknown command`.

Reads (`GET`, `LRANGE`, `SCAN`, ...) look at `view(conn, shared)`: the
connection's private view inside a transaction, the committed store otherwise.

Every write goes through one path, `write(conn, shared, op)`. An **operation**
is a text line `VERB<TAB>key<TAB>args...` that `ops::run` applies to a store
(`SET`, `DEL`, `PUT`, `INCRBY`, `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `HSET`, `HDEL`,
`SADD`, `SREM`, `PEXPIREAT`, `PERSIST`, `CLEAR`). Commands are translated into
operations first: `INCR`/`DECR`/`DECRBY` become `INCRBY` with a signed number, and
`EXPIRE`/`PEXPIRE` become `PEXPIREAT` with an absolute time. `write` then:

- returns the error reply if `ops::run` fails (nothing changes);
- returns the reply without logging anything if the store did not change;
- **inside a transaction**: stores the new private view and appends the operation
  to the connection's write-set;
- **outside a transaction**: makes the new store the committed one, appends one
  WAL record for the key's resulting entry, and only then replies. If the log
  write fails the committed store goes back to its old value and the reply is
  `ERR cannot write log`.

`RESTORE` and `LOAD` replace the whole store (`publish` with a `STATE` record, or
`CLEAR` followed by a `PUT` per key inside a transaction).

Because `ops::run` is the one place that applies writes, a plain write, a write
in a transaction and the re-run of a write-set at `COMMIT` cannot drift apart.

## The store and data types

`store::Store` is four parallel arrays, one slot per key:

```text
keys: str[]    vals: str[]    kinds: str[]    exps: i64[]
```

- Lookup is a linear scan (`index_of`). Adding a key copies the arrays with one
  more slot, and deleting one copies them without it. Overwriting a key writes
  its slot, and copy-on-write keeps old holders (snapshots) intact. The store is
  meant for small data sets.
- Entries stay in insertion order, which is the order `KEYS` returns.
  `SCAN` sorts separately (see below).
- `kind` is `string`, `list`, `hash` or `set`. `exps` is an absolute expiry
  time in Unix milliseconds, `0` for none.
- A string's value is the string itself and may contain TABs. The other kinds
  keep their elements as one text where each element is followed by a TAB
  (`a<TAB>b<TAB>`). A hash is field, value, field, value, ... in that text.
  Elements come from request fields, so they never contain a TAB or LF. An
  empty container is never stored: removing the last element deletes the key.
- `SET` stores a string and clears the expiry. `INCR`, pushes, pops, `HSET`, `SADD`
  and so on keep the key's expiry (they write through `store::put_entry` with
  the old `exp`).
- A write to a list, hash or set logs the key's whole new entry, so the size of
  a log record grows with the container.

### SCAN

`scan::step` takes all keys, keeps those that pass the filters, sorts them with
a stable bottom-up merge sort over unsigned bytes (a prefix sorts first; the
Vita stdlib has no sort, see the comment at the top of `scan.vita`) and returns
the first `COUNT`. The cursor is `k` plus the hex of the last key returned, or
`0` at the start and when nothing is left. The next call continues strictly after
that key, which is why a key that stays present for the whole scan is returned
exactly once however other clients write in between. Each call sorts all
matching keys again. `MATCH` is a glob (`*`, `?` for one UTF-8 character,
`\` to escape); `PREFIX`, `START` (inclusive) and `END` (exclusive) bound the
keys; `COUNT` is 1..10000, default 10.

## Expiry (TTL)

A key's expiry is an absolute Unix time in milliseconds, so it means the same
thing after a restart and in the log.

- **Lazy**: `exec` calls `expire_committed` before every request, which removes
  everything whose time is at or before now.
- **Periodic**: the server loop calls `proto::sweep` about once a second, so
  keys nobody asks for still go away.
- **Not logged.** Purging expired keys writes nothing to the WAL. Replay brings
  the old entries back (with their absolute times), and the first request or
  sweep after startup purges them again.
- `EXPIRE` and `PEXPIRE` compute the deadline as clock + duration (with an
  overflow check that gives `ERR invalid expire time`) and run
  `PEXPIREAT key ms`. A deadline that is not in the future deletes the key.
  `TTL` rounds up to whole seconds, and a key that is not yet expired never
  reports less than 1 ms or 1 s.
- **Inside a transaction** the clock is the time of the outermost `BEGIN`
  (`tnow` returns `begin_ms`): reads see keys that were alive at `BEGIN` until
  the transaction ends, and TTLs count from `BEGIN`. When it commits, the
  write-set is re-run with the clock at commit time, so a deadline that passed
  while the transaction was open is applied as a deletion (checked by
  running: a `PEXPIRE` of 100 ms, 400 ms of waiting and a `COMMIT` leaves the
  key gone).
- **Expiry counts as a commit for conflicts**: `expire_committed` records the
  expired keys like a commit would (`note_commit`), so a transaction that wrote a
  key that expired after its `BEGIN` gets `ERR conflict`.

## Transactions and snapshot isolation

### State

`proto.vita` keeps two kinds of state.

**`Shared`** (one for the server):

| Field | Meaning |
|---|---|
| `committed` | The committed store. What clients outside a transaction read and write |
| `snaps`, `next_id` | Server-wide snapshots for `SNAPSHOT`/`SGET`/`RESTORE` (in memory only) |
| `wal`, `data_dir` | The log state, and the `--data` path |
| `seq` | A counter, +1 for every commit (a plain write, a transaction commit, an expiry that removed keys) |
| `mod_keys`, `mod_seqs` | For each recently changed key, the `seq` of the last commit that changed it |
| `all_seq` | The `seq` of the last commit that replaced the whole store (`RESTORE`, `LOAD`, a write-set with `CLEAR`) |

**`Conn`** (one per connection):

| Field | Meaning |
|---|---|
| `db` | A `db::Db`: the private view (`cur`) and the stack of rollback frames, one frame per open `BEGIN` |
| `ops` | The write-set: the operations the transaction made, one per line |
| `marks` | The length of `ops` at each open `BEGIN` |
| `begin_seq`, `begin_ms`, `base` | At the outermost `BEGIN`: the `seq`, the clock, and the committed store |

### What happens

- **BEGIN.** The outermost `BEGIN` records `begin_seq`, `begin_ms` and `base`
  (the committed store), and the private view starts as that store. Nested
  `BEGIN`s push a rollback frame (`db::begin`) and a mark.
- **Reads** use the private view, so they see the snapshot plus the
  transaction's own writes. Commits by others never reach the view, so reads
  are repeatable and there are no dirty reads or phantoms.
- **Writes** update the private view and append the operation to `ops`.
- **Nested ROLLBACK** restores the frame's store and cuts `ops` back to the
  mark. **Nested COMMIT** drops the frame and the mark and keeps the writes. No
  conflict check happens at an inner level.
- **Outermost COMMIT**:
  1. No operations: just close, reply `OK` (a read-only transaction always
     commits and writes nothing to the log).
  2. `touched` lists the keys the write-set wrote (once each, in first-write
     order) and whether it has a `CLEAR`.
  3. `conflicts` returns true when `all_seq > begin_seq`, or, for a write-set with
     `CLEAR`, when any key changed after `begin_seq`, or when any written key has
     `last_mod > begin_seq`. Then the reply is `ERR conflict` and **the whole
     transaction is aborted** (all frames, the write-set, the view). First
     committer wins.
  4. `apply_writeset` re-runs the operations in order on the *current*
     committed store. Because none of the written keys changed since `BEGIN`,
     this gives the same result as applying them to the snapshot. If an
     operation fails, nothing is applied and the transaction stays open so the
     client can `ROLLBACK`.
  5. The result is logged as **one** WAL record (`TXN`, or `STATE` when a `CLEAR`
     was involved), then published. If the log write fails, the committed store
     goes back and the reply is `ERR cannot write log`; the transaction stays
     open.
  6. `note_commit` bumps `seq` and stamps each written key (or `all_seq`).

```mermaid
sequenceDiagram
    participant A as Client A
    participant S as Server
    participant B as Client B
    A->>S: BEGIN  (begin_seq = 5)
    B->>S: BEGIN  (begin_seq = 5)
    B->>S: INCRBY balance 50
    B->>S: COMMIT
    Note over S: no conflict, log TXN, seq becomes 6, balance is stamped 6
    S-->>B: OK
    A->>S: INCRBY balance -30
    A->>S: COMMIT
    Note over S: balance was stamped 6, which is after A began at 5, so conflict
    S-->>A: ERR conflict, A is aborted
```

**Pruning.** The conflict table would grow forever, so each loop iteration the
server finds the oldest `begin_seq` among live transactions and
`proto::prune` drops every entry at or before it (all of them when nobody is in
a transaction). No open transaction can conflict with those. `all_seq` is a
single number and is never pruned.

**Write skew is allowed.** Only written keys are checked, so reads are not
tracked. The usual fix is to write a guard key both transactions touch
(see [`PROTOCOL.md`](PROTOCOL.md#transactions)). `tests/server/isolation_test.py`
checks that this documented behavior does not change by accident.

### SNAPSHOT inside a transaction

Snapshots are server-wide, so one client can read or restore what another took.
That is why a snapshot must never contain uncommitted data. First vitakv simply
refused `SNAPSHOT` inside a transaction (`ERR snapshot in transaction`, PR #55),
because the transaction's view is private. With snapshot isolation (PR #67) the
refusal is gone: `do_snapshot` inside a transaction stores
`store::purge(conn.base, tnow)`, the committed store as of `BEGIN` with that
clock's expired keys removed, so it is committed data and never the
transaction's own writes. Outside a transaction it stores `shared.committed`.
`RESTORE` inside a transaction is just another write: the view is replaced and
`CLEAR` plus the new entries go into the write-set, so it conflicts with any
commit after `BEGIN`.

### Frames

`db.vita` is small. A `Db` holds the current store (`cur`), a linked list of
rollback `Frame`s (each remembers the store before its `BEGIN`) and a snapshot
list. The stdin CLI uses all of it; the server uses `cur` and the frames, and
keeps its own snapshot list in `Shared`. Its loops are iterative because deep
recursion hit the interpreter's stack limit (VN-003).

## The write-ahead log

`src/wal.vita`. Turned on by `--data DIR`; without it `Wal::off()` makes every
append a no-op and the server is purely in-memory.

### Files

```text
DIR/
  wal.log      all log records, appended in order
  snapshot     optional; written by COMPACT
```

Both files are plain ASCII: the payloads are hex-encoded UTF-8. That keeps a
file readable as text even after damage (VN-025 was the reason: at the time a
non-UTF-8 byte made `file::read` terminate the program). It also means the
record boundary text `\nVKW2 ` can never appear inside a payload, which
recovery relies on.

### Record framing (`wal.log`)

```text
VKW2 <seq> <len> <adler32>\n
<hex payload>\n
```

- `VKW2`: magic and version, then three decimal numbers separated by single
  spaces. The header line must end with LF within its first 96 bytes.
- `seq`: starts at 1 and goes up by 1 with every record for the life of the data
  directory. `COMPACT` does not reset it (the next record after a compaction is
  base + 1).
- `len`: the byte length of the hex text (twice the payload length).
- `adler32`: the Adler-32 checksum of the **hex text** (the second line), as a
  decimal number. The code computes `b * 65536 + a` with both sums modulo 65521,
  which is the standard value (checked against Python's `zlib.adler32`).
- The body must be followed by a LF; a missing one makes the record "short".
- The payload is lower-case hex of the UTF-8 payload text.

A real file, written by a server that ran `SET greeting hello world`, `RPUSH tasks a b`,
`EXPIRE tasks 3600` and then `BEGIN`, `SET x 1`, `INCR n`, `DEL greeting`, `COMMIT`:

```text
VKW2 1 48 72420129
534554096772656574696e670968656c6c6f09776f726c64
VKW2 2 42 3259238652
505554097461736b73096c69737409300961096209
VKW2 3 66 3608284637
505554097461736b73096c69737409313739373037323931363332370961096209
VKW2 4 66 4052225789
54584e0a534554097809310a534554096e09310a44454c096772656574696e670a
```

Decoded (`<TAB>` is a tab, `<LF>` a newline):

| seq | Payload |
|---|---|
| 1 | `SET<TAB>greeting<TAB>hello<TAB>world` |
| 2 | `PUT<TAB>tasks<TAB>list<TAB>0<TAB>a<TAB>b<TAB>` |
| 3 | `PUT<TAB>tasks<TAB>list<TAB>1797072916327<TAB>a<TAB>b<TAB>` |
| 4 | `TXN<LF>SET<TAB>x<TAB>1<LF>SET<TAB>n<TAB>1<LF>DEL<TAB>greeting<LF>` |

### Record kinds (decoded payload)

A write is logged as the **resulting entry** of the key it changed, not as the
command that changed it, so replay never depends on the clock or on what had
expired in the meantime (`key_payload`).

| Payload | Meaning |
|---|---|
| `SET<TAB>key<TAB>value` | A plain string without expiry (the value is the rest, tabs included) |
| `DEL<TAB>key` | The key is gone (also what is logged for a write that left it absent) |
| `PUT<TAB>key<TAB>kind<TAB>expiry<TAB>value` | A whole entry: kind, absolute expiry (ms, 0 = none) and stored text. Same fields as a `persist` v2 line |
| `TXN<LF>` then one `SET`/`DEL`/`PUT` per line | A whole transaction: one entry per key it wrote. Applied all or nothing |
| `STATE<LF>` then `persist` text | The whole store (v1 or v2 text, see [SAVE and LOAD](#save-and-load-files)). Written for `RESTORE`, `LOAD` and a transaction that did either. The stdin CLI also logs it at `COMMIT` |

`CLEAR` is still accepted as a line inside `TXN`, for older records. A `DEL` of a
missing key replays as a no-op, so a `TXN` can be applied to a store that
changed after the transaction began.

### The write path and its fsync points

`wal::append` is called before a client is told `OK`:

1. If an earlier failure left the file in doubt (`bad`), repair it first (below).
2. Build the frame with the next `seq`.
3. Write it and **fsync**. Pure backend: `Handle::write` then `Handle::sync` on a
   handle opened once with mode `"append"`. walio: C `wal_append` does
   `open(O_APPEND)`, `write`, `fsync`, `close` for each record.
4. On success advance `size` (bytes of good log) and `next` (the next `seq`). On
   failure, repair and return an error: the caller replies
   `ERR cannot write log` and does not apply the write.

Every other file change goes through `put`, an all-or-nothing replacement:

- Pure backend (`put_durable`): `file::try_write` (temp file and rename), then
  `file::sync` on the new file and `file::sync_dir` on the directory. If a sync
  fails the file is already visible and will be replayed, so it only logs
  `vitakv: warning: ... written but not synced (...)` and counts as written.
- walio: `wal_write` in C (see below), same sequence in a different order: fsync the
  temp file, rename, fsync the directory.

`put` is used to create an empty `wal.log` at startup (which also syncs the
directory), to write the snapshot and reset the log in
`COMPACT`, to repair, to rewrite the log after recovery and to write the new log
during migration. `SAVE` is the exception: it uses plain `file::try_write` and
no fsync.

**Repair.** If an append fails, the file may end in a partial record. `repair`
closes the handle, reads the file and, if it is longer than `size`, rewrites it to
exactly `size` bytes (atomically, since Vita has no truncate) and reopens it.
If that fails too, the log stays marked `bad` and every write gets
`ERR cannot write log` until a repair succeeds. A half-written record therefore
never ends up in the middle of the log. `tests/walio/appendfail.sh` makes the
fsync after the second `SET` fail (a shim for `LD_PRELOAD`) and checks that
exactly the acknowledged writes survive a restart.

### Startup and recovery (`wal::open`)

```mermaid
flowchart TD
    A["ensure_dir DIR"] --> B{"snapshot exists?"}
    B -- yes --> C["read_snapshot: check header, length and checksum, decode.<br/>Any problem: die, exit 1"]
    B -- no --> D
    C --> D["remove stale wal.log.walio-tmp and snapshot.walio-tmp"]
    D --> E{"old wal-NNN files present?"}
    E -- "yes, no wal.log" --> F["migrate: write wal.log, then remove old files"]
    E -- "yes, wal.log exists" --> G["remove old files"]
    E -- no --> H
    F --> H
    G --> H{"wal.log exists?"}
    H -- no --> I["create it empty, durably"]
    H -- yes --> J
    I --> J["read wal.log with file::read_bytes"]
    J --> K["replay_log: apply records with seq > base, in order"]
    K --> L["open append handle, ready"]
```

`replay_log` walks the file from byte 0:

1. Parse the record at the current offset (`parse_rec`): header present and
   well formed, body complete, LF after the body, valid UTF-8, checksum matches,
   valid hex. Otherwise the record is bad, with a reason such as `short record`,
   `bad header`, `bad checksum`, `not valid UTF-8` or `bad hex`.
2. A record with `seq <= base` is covered by the snapshot: skip it. A live record
   must have `seq` equal to the expected next number, else it is bad
   (`bad sequence`). A live record whose payload does not apply is bad
   (`bad payload`).
3. A good record is applied (`apply`) to the store and the walk continues.
4. **A bad record decides between two outcomes** (`later_record`): look for the
   marker `\nVKW2 ` after the bad record's start and try to parse a record at each
   hit. If any valid record exists later, the damage is in the middle of the
   log, so the server stops before rewriting anything:
   `vitakv: corrupt WAL record N (reason) with later records after it`, exit 1.
   Otherwise it is a **torn tail**: a record that was cut short by a crash. It was
   never acknowledged (the reply comes after the fsync), so it is dropped:
   `vitakv: warning: dropped damaged last WAL record N (reason)` on stderr.
5. If anything was skipped or dropped, the file is rewritten to the live, good
   part (an atomic `put`). `next` becomes the sequence after the last live record.

Examples checked by tests in `tests/cases/`: a record with its last byte or only
its last LF missing (`wal_torn`, `wal_torn_newline`, `wal_torn_header`), garbage
after the last record (`wal_junk_tail`), a bad checksum in the last record
(`wal_badsum`) or in the middle (`wal_corrupt_middle`), a log appended to itself
(`wal_dup_records`, bad sequence), non-UTF-8 bytes in the last record or in the
middle (`wal_nonutf8`, `wal_nonutf8_middle`).

### COMPACT

`wal::compact` (refused inside a transaction):

1. `base` = the last used `seq` (`next - 1`).
2. Write `snapshot` (`put`): `VKS1 <base> <len> <adler32>`, LF, then the
   hex of the store as `persist` text (no trailing LF). `len` and `adler32`
   describe the hex text, as in the log.
3. Reset `wal.log` to empty (`put`) and reopen the append handle.

A crash between 2 and 3 leaves a new snapshot and an old log. The next start
reads `base` from the snapshot, skips the records with `seq <= base` and removes
them (tests `wal_compact_crash`, `wal_compact_crash_empty`). If step 3 fails the
reply is still `OK` and a warning explains that the covered records go away at
the next start. If step 2 fails the reply is `ERR cannot write snapshot` and the
log is untouched. A snapshot that is damaged is not skipped: startup stops with
`vitakv: corrupt snapshot (...)`.

### Migration from the old layout

Before the single-file log, each record was its own file `DIR/wal-<20 digit seq>`
with the content `VKW1 <len> <adler32>\n<hex payload>` (no seq in the header; the
file name carries it). `open` migrates such a directory without a flag:

1. It counts as old layout if the file after the snapshot's base exists (or the
   one at the base, left by a crashed `COMPACT`).
2. `migrate` reads the old records from `base + 1` upward, re-frames each with the
   same sequence number into one `VKW2` text, and writes `wal.log` atomically.
   The old rules for damage apply: a damaged last record is dropped with the
   usual warning, damage with later files after it stops the start before
   anything changed (`wal_migrate_torn`, `wal_migrate_middle`).
3. Only after `wal.log` is written are the old files (and any `*.walio-tmp`)
   removed, and the directory is synced.
4. `vitakv: migrated N WAL records in DIR to the single-file layout (wal.log)`.

A crash after step 2 and before step 3 leaves both layouts. `open` sees that
`wal.log` exists and just removes the old files (`wal_migrate_leftover`). Files
after a gap in the numbering were never read by either layout and are left alone.

## The walio backend and the walback planet

By default `wal.vita` does all file work through Vita's `file` planet. A second
backend does the same work in C (`native/walio.c`), selected with
`--wal-backend=walio`. The two share one on-disk layout, so a directory written
by either opens with the other.

**Why it exists.** When it was written, Vita had no append, no fsync and no open
file handle (VN-024), so a log could not survive power loss. `walio` was the
opt-in answer: a few C functions called through `c::text`. Vita `26dacf2` added
`file::sync`, `sync_dir` and handles and the pure backend now uses them, so walio
is no longer needed for fsync. It stays as an independent implementation that CI
runs against the same tests.

**Why a separate planet (`walback`).** A native build links every `c::text`
symbol it sees, even in code that never runs (VN-026). If `wal.vita` called
`c::text("wal_write", ...)` directly, every build would need `libwalio.so`.
So the calls live in one tiny planet:

- `src/walback.vita` (default): `available()` is false and `append` returns false.
  `wal.vita` only calls `write` and `append` when the walio backend is on, which
  a pure build refuses. No C symbols.
- `native/walback.vita`: `available()` is true, and `write`/`append` call
  `c::text("wal_write", ...)` and `c::text("wal_append", ...)`.

A walio build copies `native/walback.vita` over `src/walback.vita` in a copy of
`src/` and passes `--c-lib libwalio.so` (README, [`native/README.md`](native/README.md)).
The same swap is done by `WALIO=1` in the test scripts. (VITA_NOTES lists VN-026
as fixed in `26dacf2`; the build has not been changed, so the swap still applies.)
Only a walio build accepts `--wal-backend=walio`; a pure build exits 2.

**The C interface.** Both functions get `"<path>\t<bytes>"` and return text
(`vita_text_wal_write`, `vita_text_wal_append` in `walio.c`):

| Reply | Meaning |
|---|---|
| `ok` | Done and synced |
| `ok nosync <what> <reason>` | (`wal_write` only) The rename worked but opening or syncing the directory failed. The new file is visible and will be replayed, so the caller **counts it as written** and prints a warning. Reporting an error here would make a restart replay a record the client was told had failed |
| `err <what> <reason>` | The file was **not** changed |

`wal_write`: write `<path>.walio-tmp`, fsync it, rename over `<path>`, fsync the
parent directory. `wal_append`: `O_APPEND` write and fsync, one call per record.
`tests/walio/dirsync.sh` uses an `LD_PRELOAD` shim (`fail_dir_fsync.c`) that makes
directory fsync fail and checks that the write is acknowledged and recovered.
A stale `wal.log.walio-tmp` or `snapshot.walio-tmp` left by a crash is removed by
`open`.

## SAVE and LOAD files

`SAVE path` and `LOAD path` use paths on the server's filesystem and the text
format in `persist.vita`. The same text is used inside `STATE` records and in the
COMPACT snapshot.

**v1**, written when every entry is a plain string without expiry:

```text
a<TAB>1<LF>
b<TAB>x<TAB>y<TAB>z<LF>
```

One entry per line; the key ends at the first TAB, so a value may contain TABs.

**v2**, written when any entry has another type or an expiry:

```text
#vitakv 2<LF>
a<TAB>string<TAB>0<TAB>1<LF>
l<TAB>list<TAB>0<TAB>p<TAB>q<TAB><LF>
b2<TAB>string<TAB>1797069473609<TAB>1<LF>
```

The first line is `#vitakv 2`. It has no TAB, so a v1 reader treats it as
corrupt instead of misreading it. Each following line is
`key<TAB>kind<TAB>expiry<TAB>value`, where `kind` is `string`, `list`, `hash` or `set`,
expiry is absolute Unix milliseconds (0 = none) and the value is the store's text
(last, so it may contain TABs). `decode` rejects (as `corrupt file`) a v2 line
with fewer than four fields, an empty key, an unknown kind or a negative or
non-numeric expiry; a v1 line without a TAB.

`SAVE` replies with the number of keys written, uses `file::try_write` (atomic,
not fsynced) and reports `ERR cannot write file` instead of stopping the
server. `LOAD` replaces the whole store (a `STATE` record, or `CLEAR` plus `PUT`s
inside a transaction) and drops keys that are already expired. `LOAD` of a
missing file gives `ERR no such file`.

## The legacy stdin CLI

`src/main.vita` and `src/cli.vita` are the original single-user program. It
keeps one `db::Db` (so rollback frames and snapshots are the `db.vita` ones, with
no isolation), reads commands separated by spaces, and uses the same WAL:
`SET` and `DEL` log their payload, `RESTORE` and `LOAD` log a `STATE` record, and the
outermost `COMMIT` logs a `STATE` record of the whole store (writes inside a
transaction log nothing). `COMPACT` is handled in `main.vita` because it needs the
log. It has none of the M3 or M4 commands. The crash harness and the fuzzer
drive this program, which is why a WAL change is tested through it as well as
through the server.

## Limits and known gaps

These describe what the code does today (`ded454c`). Some are bugs and will go
away; update this section when they do.

- **At most 1022 clients.** `net::poll_many` accepts 1..1024 entries: the
  listener, the replication link (when following) and the clients. Before
  #94 the 1024th socket made the call fail and the loop stopped serving for
  good. Now `max_clients()` in `src/server.vita` is 1022: an accepted
  connection beyond it gets `ERR max clients reached` and is closed right away
  (without reading its input, so a client that already sent data may get a
  connection reset instead of the `ERR` line),
  and freed slots are reused
  ([#79](https://github.com/patisserie-lab/vitakv/issues/79),
  `tests/server/maxclients_test.py`).
- **One ready socket per poll.** `net::poll_many` returns only the first ready
  socket (VN-032, [vita#31](https://github.com/phosphorus-lab/vita/issues/31)),
  so the loop rotates where it starts registering sockets (round-robin, #84)
  to stay fair. p99 latency still grows with the number of busy clients.
- **`LOAD` of a file that is not valid UTF-8** used to stop the server, because
  `persist::load` used `file::read`, which terminates the program (VN-025). It now
  reads with `file::read_bytes` and replies `ERR corrupt file` ([#80](https://github.com/patisserie-lab/vitakv/issues/80)).
- **`INFO` `vita_ref`** comes from `src/vita_ref.vita`, which must match the short
  form of `VITA_REF` (`tests/unit/run_unit_tests.sh` checks it).
- `INFO` `sync` is `always` with `--data` and `off` without it.
- Whole-store design: all data in memory, linear key lookup, a whole-container
  log record per write, a full sort per `SCAN` page, and the whole log is read
  into memory at startup. Nothing stops two servers from opening the same
  data directory (the code takes no lock).
- Snapshots (`SNAPSHOT`) are not saved to disk.

## How the tests map to the code

| Part of the code | Tests |
|---|---|
| `store`, `ops`, `persist` v2, WAL key records | `tests/unit/types_test.vita`, `tests/server/types_test.py` (every type, TTL, `kill -9` then compare, `COMPACT` then `kill -9` again) |
| `scan` (order, sort, glob, cursors) | `tests/unit/scan_test.vita`, `tests/server/scan_test.py` (paging, options, stability while others write, inside a transaction, after `kill -9`) |
| Conflict bookkeeping (`note_commit`, `prune`) | `tests/unit/isolation_test.vita` |
| Snapshot isolation end to end | `tests/server/isolation_test.py`: dirty and non-repeatable reads, phantoms, lost update (`ERR conflict`), write skew (allowed), conflict rules, recovery after `kill -9` |
| Server loop: framing, pipelining, partial lines, 1 MiB limit, several clients, per-connection transactions, server-wide snapshots, restart | `tests/server/server_test.py` (raw sockets and `vitakv-cli`) |
| `vitakv-cli` and `wire.vita` | `tests/client/run_client_tests.sh` against `tests/client/fake_server.py` |
| WAL format, recovery, torn tail, corruption, `COMPACT`, migration, transactions as one record | `tests/cases/wal_*` via `./run_tests.sh` (multi-phase: `NAME.in`, `.in2`, ... with `NAME.preK.sh` scripts that damage the files between runs, and `NAME.err` for the expected warnings) |
| Crash safety of acknowledged writes | `tests/crash/run_crash.sh` (`kill -9` at a random moment during a burst, then SAVE and compare); long nightly run |
| Failing fsync | `tests/walio/appendfail.sh` (pure backend, `fail_log_fsync.c`), `tests/walio/dirsync.sh` (walio, `fail_dir_fsync.c`) |
| walio backend | The same suites with `WALIO=1` |
| Speed (not a correctness test) | `tests/bench/run_bench.sh`: `SET`/`GET` throughput and latency for 1 to 64 clients, nightly in CI |
| stdin CLI behavior and the shared store semantics | `tests/cases/*` and the model in `tests/fuzz/model.py` via `tests/fuzz/run_fuzz.sh` |

Every change that touches the WAL layout should come with a `tests/cases/wal_*`
case (they run in both the interpreter and native, with and without walio) and
should be checked with the crash harness.
