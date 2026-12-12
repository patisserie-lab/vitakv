# Changelog

All notable changes to vitakv are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- CI: every `apt-get` in the workflows now runs with `-o Acquire::Retries=3`,
  so transient mirror errors are retried (#106).

### Documentation

- PROTOCOL.md, README and ARCHITECTURE: over the 1022-client limit, a refused
  client may get `ERR max clients reached` and then the close, or only a
  connection reset; both mean the server is full.

## [2.0.0-rc.2] - 2026-12-12

Second release candidate of vitakv v2.

### Added

- `vitakv-cli` options for SCAN and transactions (#95):
  - `--scan [MATCH p] [PREFIX p] [START k] [END k] [COUNT n]` runs a whole
    `SCAN`, follows the cursors until `0` and prints every key once;
  - `--txn` wraps the command, or all of stdin, in `BEGIN`/`COMMIT` and
    retries on `ERR conflict` (5 times by default);
  - `--retry N` (N is 0..1000) sets the number of retries, also for
    transaction blocks written out in stdin mode.
  - Exit status: with `--txn`, any command that gets `ERR` exits 1, from
    arguments or stdin. `BEGIN`, `COMMIT` or `ROLLBACK` inside `--txn` exits 2
    and nothing is sent. `ERR max clients reached` is printed, the CLI stops
    and exits 1, in plain stdin mode too.
  - An empty value prints as an empty line again.

- `--help` (`-h`) and `--version` for `vitakv`, `vitakv-server` and
  `vitakv-cli` (#100). Both print to stdout and exit 0. `--version` prints
  `<program> 2.0.0-rc.2 (vita 26dacf2)`; `--help` prints the usage line, the
  version line and a pointer to the docs. Other unknown options still exit 2.
- The version lives in `src/version.vita` (`number()`). The release smoke
  test checks `--version` and `--help` of all four packaged binaries, and
  requires a release tag to be exactly `v` plus that version, `-rc.N`
  included (#100).

### Changed

- The protocol fuzzer checks the 1022-client limit (#79) instead of marking it
  as a known failure (#97).
- `INFO` `version` now reports the full release version from
  `src/version.vita`, including `-rc.N` (`2.0.0-rc.2` now; it was `2.0.0`)
  (#100).

### Testing and CI

- Nightly fuzz workflow (`.github/workflows/nightly-fuzz.yml`): runs the protocol (#31),
  isolation (#35) and robustness (#23) server fuzzers at 03:00 (Asia/Bangkok).
  A failed scheduled or manual run opens or updates an issue labelled
  `nightly-fuzz` (#101).
- Isolation fuzzer: a round whose history check hits the 2048-state cap is
  reported as SKIP instead of FAIL. Every FAIL or SKIP prints a `reproduce:`
  line with the seed, round and mode, and `REPRO.txt` in the artifacts gets
  the same line (#102).

### Documentation

- VITA_NOTES: VN-031, reassigning an unannotated `$` array variable to an
  array of a different length passes `vitac check` but stops at runtime (#95).
- `CHANGELOG.md` added (#98).
- README: 14 required CI checks instead of `10 required CI jobs` (#99);
  `vitakv-cli` `--scan`, `--txn` and `--retry` documented (#104); `--help` and
  `--version` documented (#105).

## [2.0.0-rc.1] - 2026-12-12

First release candidate of vitakv v2: the milestones M1–M5 from
[`ROADMAP.md`](ROADMAP.md). Built with Vita `26dacf2`.

### Added

**Storage (M1)**

- Write-ahead log (WAL) with `--data DIR`, crash recovery on startup and
  `COMPACT` (#39).
- `kill -9` crash harness for the WAL (#43).
- Optional `walio` WAL backend: durable WAL writes through a C callback
  (#41), chosen with `--wal-backend=vita|walio` on the server (#56).

**Server and client (M2)**

- [`PROTOCOL.md`](PROTOCOL.md), the wire protocol spec, draft v1 (#40), with
  the line limit and shared snapshot ids settled in #46.
- `vitakv-server`, a TCP server speaking PROTOCOL.md v1 that serves many
  clients from one poll loop, default `127.0.0.1:7379` (#49).
- `vitakv-cli`, a TCP client for `vitakv-server` (#48).

**Data types (M3)**

- Typed store with `INCR`/`DECR`/`INCRBY`/`DECRBY` and `TYPE` (#57).
- Lists: `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `LLEN`, `LRANGE` (#58).
- Hashes: `HSET`, `HGET`, `HDEL`, `HGETALL`, `HLEN` (#61).
- Sets: `SADD`, `SREM`, `SISMEMBER`, `SMEMBERS`, `SCARD` (#62).
- Expiry: `EXPIRE`, `PEXPIRE`, `TTL`, `PTTL`, `PERSIST`, with lazy and
  periodic expiry; expiry survives restarts (#63).

**Queries and isolation (M4)**

- `SCAN` with a cursor and `MATCH`, `PREFIX`, `START`, `END`, `COUNT` (#66).
- Snapshot isolation for transactions: a transaction reads the committed
  state as of its `BEGIN`, and a write-write conflict makes the outermost
  `COMMIT` reply `ERR conflict` (#67).

**Replication (M5)**

- Leader to follower WAL streaming: `vitakv-server --follow HOST:PORT
  --data DIR` runs a read-only follower (writes get `ERR read only`), plus
  `ROLE` and `INFO replication` (#77).

**Docs, license and release**

- v2 roadmap, [`ROADMAP.md`](ROADMAP.md) (#12).
- README for v2 (#75).
- [`ARCHITECTURE.md`](ARCHITECTURE.md) (#78).
- MIT `LICENSE` (#89), also shipped in the release tarball (#91).
- Release binaries for tags: `vitakv-<tag>-linux-x86_64.tar.gz` and
  `SHA256SUMS` (#85).

### Changed

- Transactions apply a write-set to the current store at the outermost
  `COMMIT`, logged as one WAL record (#51).
- `SNAPSHOT` inside a transaction was first refused with
  `ERR snapshot in transaction` (#55). With snapshot isolation it is allowed
  again and captures the committed state as of `BEGIN` (#67).
- Expiry inside a transaction is read as of `BEGIN`, and an expiry counts as
  a commit for conflict detection (#72).
- The pure-Vita WAL backend fsyncs each record and the data directory before
  replying `OK` (#69).
- The WAL is one append-only file, `wal.log`. Data directories in the old
  one-file-per-record layout are migrated on the first start (#73).
- Clients are polled round-robin, so busy clients can't starve others (#84).
- `VITA_REF` moved to `26dacf2` (#68), after earlier bumps to `751d908` (#9)
  and `41a15b3` (#11).

### Fixed

- `SAVE` to a bad path is rejected instead of crashing (VN-015) (#5).
- A long partial request line is no longer rescanned after every chunk (#59).
- WAL records and the snapshot are read as bytes, so non-UTF-8 damage is
  reported instead of misread (VN-025) (#70).
- `INCR` overflow is detected with checked addition (VN-029) (#71).
- Connections beyond 1022 clients get `ERR max clients reached` and are
  closed, instead of the server hanging for everyone (#79, #94).
- Protocol conformance (#90):
  - a CR inside a request gets `ERR request may not contain CR`;
  - the 1 MiB request-line limit no longer counts the CRLF ending;
  - `LOAD` of a non-UTF-8 file replies `ERR corrupt file` instead of exiting
    (#80);
  - `INFO` `vita_ref` reports the Vita commit from `src/vita_ref.vita`
    instead of a hard-coded `41a15b3`.

### Documentation

- README expanded with commands, examples and the test guide (#2).
- `SAVE` errors documented (#7).
- PROTOCOL.md reviewed after #51 (#53), and `ERR request is not UTF-8`
  added (#88).
- Doc/code mismatches fixed, including VN-030 (#82).
- README and ARCHITECTURE known limits updated for rc.1 (#96).
- `VITA_NOTES.md` added and extended with entries found while building
  vitakv (#6, #8, #10, #44, #47, #60, #64, #86).

### Testing and CI

- CI builds `vitac` from `VITA_REF` and runs tests at `-O0` and `-O2` (#1).
- Edge-case tests and `TEST_PLAN.md` (#3); `run_tests.sh` compares stderr
  separately (#4).
- CI jobs: `kill -9` recovery and a nightly long run (#45), server e2e (#50),
  walio backend (#42), client tests in the server job (#65), replication
  e2e (#81). Main push runs are never cancelled (#54).
- Nightly server benchmark (#74).
- Fuzzers: protocol fuzz model for every type, TTL, SCAN and snapshot
  isolation (#76), snapshot-isolation fuzzer (#83), protocol and concurrency
  fuzzer (#87), updated for the #90 fixes (#93).
- `kill -9` interpreter server `MAX_DELAY` lowered to 0.25 (#92).

## v1 (before v2)

v1 was the original stdin CLI `vitakv`: an in-memory string store with
snapshots, nested transactions and `SAVE`/`LOAD`. It was never tagged, so
there is no v1 release. Its changes are in the commit history before the v2
roadmap (#12).

[Unreleased]: https://github.com/patisserie-lab/vitakv/compare/v2.0.0-rc.2...HEAD
[2.0.0-rc.2]: https://github.com/patisserie-lab/vitakv/compare/v2.0.0-rc.1...v2.0.0-rc.2
[2.0.0-rc.1]: https://github.com/patisserie-lab/vitakv/releases/tag/v2.0.0-rc.1
