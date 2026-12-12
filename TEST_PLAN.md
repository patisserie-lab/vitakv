# vitakv Test Plan — Macaron

Coverage status (vita b3689b5): `tests/cases/unicode`, `crlf`, `nest`, `loadpath` added and pass in interpreter, native -O0 and -O2 (10/10). Bugs found: `tests/known_bugs/` and VN-015.

Goal: verify vitakv behaves correctly, and surface vita language bugs (esp. shared values / copy-on-write, interpreter vs native).
Every test runs twice: `vitac run` and native binary; outputs must be byte-identical (diff = bug, log in VITA_NOTES.md).

## 1. Basic store
- set/get/delete, overwrite, get missing key, delete missing key
- empty key, empty value, very long key/value (1 MB), unicode/emoji, whitespace, newline in value
- 100k keys insert then read all (perf + correctness)

## 2. Snapshot (COW core)
- S1: snapshot, then write to live store -> snapshot unchanged
- S2: write after snapshot to the SAME key many times -> snapshot still old value
- S3: snapshot of snapshot (chain 3-10 deep), mutate each layer, check isolation
- S4: two snapshots taken at same moment, mutate one copy only
- S5: delete key after snapshot -> key still in snapshot
- S6: drop/free snapshot then keep using live store (use-after-free / refcount)
- S7: 10k snapshots in a loop (memory growth, refcount leaks)

## 3. Transaction
- T1: begin/commit -> visible; begin/rollback -> invisible
- T2: read-your-own-writes inside tx
- T3: nested tx: inner rollback + outer commit, inner commit + outer rollback
- T4: snapshot taken inside tx, then rollback -> snapshot keeps tx-time state
- T5: commit/rollback with no open tx -> clean error, no crash
- T6: tx that set+delete same key, delete+set same key

## 4. Aliasing (where vita bugs likely hide)
- A1: value bound to two variables, mutate one -> other unchanged
- A2: nested collection (map in list in map) shared, mutate deep inner field
- A3: pass value into function, mutate inside -> caller unchanged
- A4: return internal value from store, mutate it -> store unchanged
- A5: self-assignment / swap (`a = a`, swap via temp)
- A6: mutate collection while iterating over it

## 5. CLI (stdin)
- unknown command, wrong arg count, blank lines, trailing spaces, CRLF, EOF mid-command
- quoted values with spaces, escaped quotes
- huge input piped (100k lines)

## 6. Differential / fuzz
- random command sequences (fixed seed) vs a reference model (simple Python dict impl), compare outputs
- same sequence under `vitac run` and native

## Bug report format (VITA_NOTES.md)
type (crash / wrong result / confusing error / slow), vita commit, minimal repro code, expected, actual, found by


## Notes on the fuzz model
- `tests/fuzz/model.py` splits words on any whitespace, but vitakv splits on spaces only, so `SET t<TAB>x 1` gives OK in the model and `ERR key may not contain a tab` in vitakv. Keep tabs out of fuzz keys or make the model split on spaces.
- The model has no SAVE/LOAD, so persistence stays in fixed cases only.
- `model.py` covers the stdin CLI, which only has the M1 string commands.
  Everything newer (M3 types, INCR*, TTL, M4 SCAN and snapshot isolation) is
  modelled in `tests/fuzz/proto_model.py` and fuzzed over TCP:
  - `tests/fuzz/run_proto_fuzz.sh` (#31): one connection, random script of
    every command, each reply compared with the model, then kill -9 and the
    store recovered from the WAL compared with the model's committed state.
    Env: VITAC MODE=native|run OPT ITERATIONS SEED OPS ROUND ARTIFACTS STATS.
  - `TARGET=server tests/crash/run_crash.sh`: kill -9 in the middle of a
    pipelined burst of typed writes (`tests/crash/kill9_server.py`).
  - `tests/fuzz/run_isolation_fuzz.sh` (#35): 2..5 clients on a small key
    space. Lock-step steps are checked exactly against the model's snapshot
    isolation; bursts (several clients at once) are checked with a history
    check (some interleaving must explain every reply). Then threaded
    lost-update (exact counter), bank (every read-only snapshot keeps the
    total) and write-skew (allowed without a guard key, never with one).
    Prints the max wait for one reply; MAX_WAIT_MS=N makes it a failure.
  - `tests/fuzz/run_robust_fuzz.sh` (#23): concurrent model streams (one
    key prefix and one model per client) with CRLF, empty lines and batches
    split at random byte offsets; malformed lines checked against
    PROTOCOL.md (1 MiB boundaries, invalid UTF-8, NUL, tab/space framing);
    random garbage lines (one well-formed reply each), then kill -9 and WAL
    replay; disconnects mid-line / mid-transaction / with unread replies;
    MANY connections; a 20000-command pipeline. Known issues print XFAIL.
  - No clock injection: TTLs are either >= 1 h (TTL/PTTL checked within
    +-120 s) or a few ms followed by a 250 ms barrier before the key is read
    again.
