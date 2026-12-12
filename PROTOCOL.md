# vitakv wire protocol

This is the protocol `vitakv-server` speaks over TCP and `vitakv-cli` uses
to talk to it. It starts in M2 (see [ROADMAP.md](ROADMAP.md)). The commands
are the same ones the stdin CLI has, plus `PING` and `INFO`.

Status: **v1**, agreed for M2.

## Connection

- TCP. The server listens on `127.0.0.1:7379` by default (`--host`, `--port`).
- Text is UTF-8.
- The client sends one command per line. The server sends exactly one reply
  per command, in the same order the commands arrived.
- A client may send several commands without waiting for replies
  (pipelining). Replies still come back one per command, in order.
- Either side may close the connection at any time. If a client disconnects
  with a transaction open, the server rolls it back.

## Requests

A request is one line:

```text
VERB<TAB>arg1<TAB>arg2...<LF>
```

- Lines end with LF (`\n`). A CR right before the LF is ignored, so CRLF
  works too.
- Fields are separated by a single TAB. Two TABs in a row mean an empty
  field in between.
- The verb is case-insensitive: `get`, `Get` and `GET` are the same.
  Arguments are case-sensitive.
- An empty line is ignored and gets no reply.
- A request line may be at most 1 MiB (1,048,576 bytes), not counting the
  line ending. Longer lines get `ERR line too long` and the server closes
  the connection.
- Keys must be non-empty and may not contain TAB, CR or LF.
- The **last** argument of `SET` is the rest of the line after the key, so
  a value may contain TABs. No value may contain CR or LF.

Example, with `→` standing for a TAB:

```text
SET→greeting→hello world
GET→greeting
```

## Replies

Every reply line starts with a marker that says what kind it is, so a
client never has to guess.

| Starts with | Kind | Example | Meaning |
|---|---|---|---|
| `OK` | status | `OK` | The command worked and has nothing to return. |
| `PONG` | status | `PONG` | Reply to `PING`. |
| `ERR ` | error | `ERR not found` | The command failed. The text after `ERR ` explains why. |
| `=` | value | `=hello world` | One value. Everything after `=` is the value, which may be empty (`=`). |
| `NIL` | no value | `NIL` | The key (or snapshot entry) does not exist. |
| `*N` | list | `*2` | N value lines follow, each starting with `=`. `*0` is an empty list. |

Why the `=` prefix: a stored value can be any text, including the text
`OK`, `ERR boom` or `*3`. Without a prefix, `GET` on such a key would look
like a status, an error or a list header. With it, a client reads the marker
and knows exactly what it got.

A failed command never changes the database, except where its entry below
says otherwise.

## Commands

### Keys

| Command | Reply | Errors |
|---|---|---|
| `SET key value` | `OK` | `ERR usage: SET key value`, `ERR key may not contain a tab` |
| `GET key` | `=value` or `NIL` | `ERR usage: GET key`, `ERR wrong type` |
| `DEL key` | `OK` | `ERR not found` |
| `COUNT` | `=N`, the number of keys | |
| `KEYS` | `*N` then one `=key` line per key | |
| `TYPE key` | `=string`, `=list`, `=hash`, `=set`, or `=none` when absent | |
| `SCAN cursor [MATCH pattern] [PREFIX p] [START key] [END key] [COUNT n]` | `*N` then `=next-cursor` and up to `COUNT` `=key` lines (see below) | `ERR bad cursor`, `ERR COUNT must be 1..10000`, `ERR usage: ...` |

### SCAN

`SCAN` returns keys in byte order, a page at a time. Start with cursor `0`.
The first item of every reply is the cursor for the next call; it is `0`
when there are no more keys. Cursors are opaque text (today `k` plus the
last returned key in hex) and stay valid across restarts.

Options, in any order, each followed by its value: `MATCH` keeps keys that
match a glob (`*` any run of characters, `?` one character, `\` makes the
next character literal), `PREFIX` keeps keys that start with the value,
`START` (inclusive) and `END` (exclusive) bound the key range, and `COUNT`
is the most keys one reply returns (default 10). Use the same options for
every call of one scan.

Each call continues strictly after the previous page's last key. So while
other clients write, a key that exists for the whole scan is returned
exactly once, no key is returned twice, and keys added or deleted during
the scan may or may not appear. Inside a transaction `SCAN` reads the
transaction's view.

### Data types

Every key holds one type of value: a string (what `SET` stores), a list, a
hash or a set. A command for one type on a key of another type replies
`ERR wrong type` and changes nothing. `SET` replaces a value of any type
(and drops its expiry); `DEL`, `KEYS`, `COUNT` and `TYPE` work on every
type. A list, hash or set that loses its last element is deleted.
Elements, fields and members are single request fields, so unlike a `SET`
value they cannot contain a TAB.

Inside a transaction, a write command replies from the transaction's own
view. Two transactions that both write a key (for example both `INCR` it)
conflict, and the second `COMMIT` gets `ERR conflict` (see Transactions).

### Integers

A string that is a canonical decimal 64-bit signed integer (`-12`, `0`,
`42`; not `+1`, `007` or ` 1`) can be incremented. A missing key counts as
`0`. The result is stored as a string and the key keeps its expiry.

| Command | Reply | Errors |
|---|---|---|
| `INCR key` | `=N`, the new value | `ERR wrong type`, `ERR value is not an integer`, `ERR increment or decrement would overflow` |
| `DECR key` | `=N` | same as `INCR` |
| `INCRBY key n` | `=N` | same as `INCR`, and `ERR not an integer` for a bad `n` |
| `DECRBY key n` | `=N` | same as `INCRBY` |

### Lists

A list is a sequence of elements. Indexes start at 0; a negative index
counts from the end (`-1` is the last element). Out-of-range indexes are
clamped, so they never give an error.

| Command | Reply | Errors |
|---|---|---|
| `LPUSH key value [value ...]` | `=N`, the new length. Each value is added at the head in turn, so `LPUSH k a b` gives `b`, `a`. | `ERR wrong type` |
| `RPUSH key value [value ...]` | `=N`. Values are added at the tail in order. | `ERR wrong type` |
| `LPOP key` | `=value` (removed from the head) or `NIL` when the list is missing | `ERR wrong type` |
| `RPOP key` | `=value` (removed from the tail) or `NIL` | `ERR wrong type` |
| `LLEN key` | `=N` (`=0` when missing) | `ERR wrong type` |
| `LRANGE key start stop` | `*N` then the elements `start..stop`, both inclusive (`*0` when missing or empty) | `ERR wrong type`, `ERR not an integer` |

### Hashes

A hash maps fields to values. `HGETALL` lists fields in the order they were
first set.

| Command | Reply | Errors |
|---|---|---|
| `HSET key field value [field value ...]` | `=N`, the number of fields that were new | `ERR wrong type`, `ERR usage: ...` for an odd number of arguments |
| `HGET key field` | `=value` or `NIL` | `ERR wrong type` |
| `HDEL key field [field ...]` | `=N`, the number of fields removed | `ERR wrong type` |
| `HGETALL key` | `*2N` then field, value, field, value, ... (`*0` when missing) | `ERR wrong type` |
| `HLEN key` | `=N`, the number of fields (`=0` when missing) | `ERR wrong type` |

### Sets

A set holds distinct members. `SMEMBERS` lists them in the order they were
first added.

| Command | Reply | Errors |
|---|---|---|
| `SADD key member [member ...]` | `=N`, the number of members that were new | `ERR wrong type` |
| `SREM key member [member ...]` | `=N`, the number of members removed | `ERR wrong type` |
| `SISMEMBER key member` | `=1` or `=0` | `ERR wrong type` |
| `SMEMBERS key` | `*N` then one `=member` line per member (`*0` when missing) | `ERR wrong type` |
| `SCARD key` | `=N`, the number of members (`=0` when missing) | `ERR wrong type` |

### Expiry

Any key can get an expiry time. The server stores it as an absolute time,
so it is the same after a restart, and a key whose time passed while the
server was down is gone when it comes back. An expired key is treated as
missing by every command and removed (when a request touches the server,
and by a sweep about once a second). `SET` drops a key's expiry; the other
write commands (`INCR`, pushes and pops, `HSET`, `SADD`, ...) keep it.
Inside a transaction, `EXPIRE` fixes the deadline when it runs, not at
`COMMIT`. A transaction runs on the clock of its outermost `BEGIN`: its deadlines
count from that time, and so does everything it reads. A key that was alive
at `BEGIN` stays visible inside the transaction until it ends, even after
its time has passed (other clients already see it as missing), and `TTL`/
`PTTL` are measured from `BEGIN`. A key that was already expired at
`BEGIN` is missing throughout. Expiry counts as a commit for conflict
detection: if the transaction writes a key that expired after its
`BEGIN`, `COMMIT` replies `ERR conflict` (it would otherwise apply, for example,
an `INCR` to a value that no longer exists).

| Command | Reply | Errors |
|---|---|---|
| `EXPIRE key seconds` | `=1` if the key exists (it now expires after `seconds`), `=0` if not. `0` or less deletes the key. | `ERR not an integer`, `ERR invalid expire time` |
| `PEXPIRE key milliseconds` | same as `EXPIRE`, in milliseconds | same as `EXPIRE` |
| `TTL key` | `=N` seconds left (rounded up), `=-1` without expiry, `=-2` when missing | |
| `PTTL key` | same as `TTL`, in milliseconds | |
| `PERSIST key` | `=1` if an expiry was removed, else `=0` | |

### Snapshots

Snapshot ids are server-wide: a snapshot taken by one client can be read or
restored by any other.

| Command | Reply | Errors |
|---|---|---|
| `SNAPSHOT` | `=id` (1, 2, 3, ...). Inside a transaction it captures the committed state the transaction reads from (as of its `BEGIN`), never the transaction's own writes. | |
| `SGET id key` | `=value` or `NIL` | `ERR bad snapshot id`, `ERR no such snapshot` |
| `RESTORE id` | `OK` | `ERR bad snapshot id`, `ERR no such snapshot` |

### Transactions

Transactions belong to one connection. Other clients never see another
connection's open transaction.

Transactions have **snapshot isolation**. The outermost `BEGIN` takes a
snapshot of the committed database. Until the transaction ends, its reads
(`GET`, `KEYS`, `SCAN`, `TYPE`, ...) see that snapshot plus the
transaction's own writes; commits by other clients after its `BEGIN` stay
invisible, so reads are repeatable and there are no dirty reads or
phantoms.

The outermost `COMMIT` checks for **write-write conflicts**: if any key the
transaction wrote was changed by another commit after its `BEGIN` (a plain
write outside a transaction counts as a commit), `COMMIT` replies
`ERR conflict` and the whole transaction is aborted, nested levels
included; the client can retry it. The first committer wins, so no update is
lost. Conflicts are per key: writes to different fields of one hash, or
members of one set, conflict. `DEL`, `EXPIRE` and `PERSIST` are writes.
`RESTORE` and `LOAD` replace the whole store, so inside a transaction they
conflict with any commit after its `BEGIN`, and outside one they conflict
with every open transaction that writes.

Reads are not tracked, so **write skew** is possible: two transactions that
each read both of keys `a` and `b` and then write one of them can both
commit. To prevent it, also write a key both transactions read (for
example `INCR` a guard key); then the second `COMMIT` gets `ERR conflict`.

A nested `ROLLBACK` discards only the writes made since its `BEGIN`; a
nested `COMMIT` keeps them in the enclosing transaction and does not check
for conflicts. A client that disconnects rolls back all open transactions.
A read-only transaction always commits.

| Command | Reply | Errors |
|---|---|---|
| `BEGIN` | `OK`. Transactions can nest. | |
| `COMMIT` | `OK` | `ERR no transaction`; `ERR conflict` (the transaction is aborted); `ERR cannot write log` (with `--data`; the transaction stays open) |
| `ROLLBACK` | `OK` | `ERR no transaction` |
| `DEPTH` | `=N`, open transactions on this connection | |

With `--data`, writes inside a transaction reach the write-ahead log only
when the outermost `COMMIT` succeeds, as one record written before `OK`:
after a crash the transaction is recovered entirely or not at all.

### Persistence

`SAVE` and `LOAD` paths are on the **server's** filesystem, not the client's.
A file with only plain strings uses the v1 format (`key<TAB>value` lines).
Otherwise `SAVE` writes v2, which keeps types and expiry times (see
`src/persist.vita`); `LOAD` reads both.

| Command | Reply | Errors |
|---|---|---|
| `SAVE path` | `=N`, keys written | `ERR usage: SAVE path`, `ERR cannot write file` |
| `LOAD path` | `=N`, keys loaded | `ERR no such file`, `ERR corrupt file` |
| `COMPACT` | `OK` | `ERR no data dir (start with --data DIR)`, `ERR not allowed inside a transaction`, `ERR cannot write snapshot` |

### Server

| Command | Reply |
|---|---|
| `PING` | `PONG` |
| `INFO` | `*N` then one `=field<TAB>value` line per field (below) |
| `QUIT` | `OK`, then the server closes the connection |

`INFO` always includes these fields, in this order. The server may add more
after them, so clients should ignore fields they don't know.

| Field | Example | Meaning |
|---|---|---|
| `version` | `2.0.0` | vitakv version |
| `vita_ref` | `41a15b3` | Vita commit the server was built with |
| `keys` | `42` | Same as `COUNT` |
| `clients` | `3` | Open connections, including this one |
| `data_dir` | `/var/lib/vitakv` | `--data` directory, or empty when in-memory |
| `sync` | `always` | WAL sync mode: `always`, `interval`, or `off` when in-memory |

### Errors any command can get

| Error | When |
|---|---|
| `ERR unknown command` | The verb is not one of the above. |
| `ERR usage: ...` | Wrong number of arguments. The text shows the right form. |
| `ERR line too long` | The request line is over 1 MiB. The server replies and then closes the connection. |
| `ERR cannot write log` | The write-ahead log could not be written. The write did not happen. |

## Example session

`C:` is the client, `S:` the server, and `→` a TAB.

```text
C: PING
S: PONG
C: SET→a→1
S: OK
C: SNAPSHOT
S: =1
C: SET→a→2
S: OK
C: BEGIN
S: OK
C: DEL→a
S: OK
C: GET→a
S: NIL
C: ROLLBACK
S: OK
C: GET→a
S: =2
C: SGET→1→a
S: =1
C: SET→note→OK
S: OK
C: GET→note
S: =OK
C: KEYS
S: *2
S: =a
S: =note
C: FROB
S: ERR unknown command
C: QUIT
S: OK
```

## Differences from the stdin CLI

The stdin CLI keeps its current format. The network protocol differs in a
few places so replies are never ambiguous:

| | stdin CLI | Protocol |
|---|---|---|
| Argument separator | spaces | TAB |
| A value | `hello` | `=hello` |
| Missing key | `(nil)` | `NIL` |
| `SNAPSHOT` | `SNAPSHOT 1` | `=1` |
| `SAVE` / `LOAD` | `OK 3` | `=3` |
| `KEYS` | one key per line, or `(empty)` | `*N` then `=key` lines |
| `QUIT` | no reply | `OK` |
