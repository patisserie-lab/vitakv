# VITA_NOTES

Things that looked odd while building vitakv in vita. We do **not** fix vita
here; each entry is a self-contained report so it can be fixed later.

- Originally recorded against Vita commit `b3689b58780bb8aa291dd86795dafab6b117c16d`.
- Re-checked on 2026-12-08 (Asia/Bangkok) against `41a15b36db27ffeec5bbe2d185a69c14036a0f76`
  (also pinned in [`VITA_REF`](VITA_REF)), `vitac 0.0.2`, x86-64 Linux, clang/opt 19.1.7.
  That commit ("Support Vita collection snapshots, numeric loops, and richer enums")
  says it fixes #17, #18, #20, #21, #22 and #23. `d8ec2a6` before it ("Reduce
  interpreter allocation...") references #19, which is still open. The closing
  issues have no comments. Spot-checks of the older #1–#16 fixes still hold on 41a15b3. Status is in the index and on each entry.
- Re-checked on 2026-12-12 (Asia/Bangkok) against `26dacf2dccf0dc1798f81f93997b68d3d92c9357` (pinned in [`VITA_REF`](VITA_REF)), `vitac 0.0.2`, x86-64 Linux. That commit ("Extend file services and fix Vita CLI and runtime issues") closed #24–#30. The full vitakv suite passes on it unchanged: cases 24/24 (also `WALIO=1`), unit tests, server e2e (native default/-O2, interpreter, walio), kill -9 harness (100 rounds native, also walio), client tests and `dirsync.sh`.
- Mode: `vitac run` = interpreter; `native` = `vitac [-O0|-O2] file -o bin`.
- Exit status 70 = vita runtime failure, 2 = compile error.
- Categories: crash | wrong result | confusing error | slow.
- Entries are numbered VN-001, VN-002, ... Never renumber; add new ones at the end.
- Upstream issues were filed on [phosphorus-lab/vita](https://github.com/phosphorus-lab/vita) against `b3689b5` on 2026-12-07 (Asia/Bangkok). Links are in the index and in each entry. On 2026-12-08 (Asia/Bangkok), after those issues were closed, we filed follow-ups #17–#23 on 751d908: VN-012 (value semantics for maps), the debug-vs-release interpreter stack difference (VN-018), the interpreter speed gap (VN-019), and four feature requests (VN-020–VN-023).

## Template (copy for a new entry)

```
### VN-0NN: short title
- Category: crash | wrong result | confusing error | slow
- Severity: low | medium | high
- Vita commit: <hash>
- Mode: vitac run | native (-O0/-O2) | both | build
- Found by: <name>
- Repro: (code or shell steps; as small as possible)
- Expected:
- Actual:
- Status: fixed in <sha> | still reproduces on <sha>: <actual> | ...
- Workaround: (optional)
```

## Index

| ID | Category | Sev | Mode | Title | Issue | Status |
| --- | --- | --- | --- | --- | --- | --- |
| VN-001 | crash | medium | both | Assigning a different-length array to a `T[]` struct field fails at runtime | [#1](https://github.com/phosphorus-lab/vita/issues/1) | fixed in 751d908 |
| VN-002 | confusing error | low | build | Multi-payload enum variant gives "expected ')'" | [#2](https://github.com/phosphorus-lab/vita/issues/2) | fixed; multi-payload variants work in 41a15b3 (VN-023) |
| VN-003 | crash | medium | vitac run | Interpreter stack limit hit after only a few dozen recursive calls | [#3](https://github.com/phosphorus-lab/vita/issues/3) | fixed in 751d908 (see entry for debug-vitac note) |
| VN-004 | crash | medium | native | Deep recursion segfaults silently and loses buffered stdout | [#4](https://github.com/phosphorus-lab/vita/issues/4) | fixed in 751d908 |
| VN-005 | confusing error | low | both | Runtime failure location has no file name | [#5](https://github.com/phosphorus-lab/vita/issues/5) | fixed in 751d908 |
| VN-006 | confusing error | low | build | Compile error in an imported module is labelled with the importing file | [#6](https://github.com/phosphorus-lab/vita/issues/6) | fixed in 751d908 |
| VN-007 | confusing error | low | build | Unknown method on `Result` says "a method receiver must be a record" | [#7](https://github.com/phosphorus-lab/vita/issues/7) | fixed in 751d908 (clearer diagnostic; still no `is_ok`) |
| VN-008 | confusing error | low | build | Missing `#stdlib::string;` import reports "type `str` has no method" | [#8](https://github.com/phosphorus-lab/vita/issues/8) | fixed in 751d908 |
| VN-009 | confusing error | low | build | `as` casts and `a..b` loop ranges give bare "expected ';'" / "expected '{'" | [#9](https://github.com/phosphorus-lab/vita/issues/9) | fixed in 751d908 (clearer diagnostic; still unsupported) |
| VN-010 | slow | medium | vitac run | Default interpreter fuel runs out after ~100-300 commands; interpreter is far slower than native | [#10](https://github.com/phosphorus-lab/vita/issues/10) | fixed in 751d908 (no practical default fuel limit) |
| VN-011 | wrong result | low | native vs run | stdout/stderr interleaving differs between interpreter and native | [#11](https://github.com/phosphorus-lab/vita/issues/11) | fixed in 751d908 |
| VN-012 | wrong result | low | both | stdlib `HashMap` mutations leak through `$snap = map` (documented, but surprising) | [#17](https://github.com/phosphorus-lab/vita/issues/17) | fixed in 41a15b3 for method calls; module-level mutators still alias (documented) |
| VN-013 | confusing error | low | build | Float literal defaults to f32, so `1.0e300` is "invalid f32 literal" | [#12](https://github.com/phosphorus-lab/vita/issues/12) | fixed in 751d908 (clearer diagnostic; still defaults to f32) |
| VN-014 | confusing error | low | build | README never states the minimum Rust version; Rust 1.85 fails with 70 errors | [#13](https://github.com/phosphorus-lab/vita/issues/13) | fixed in 751d908 |
| VN-015 | crash | medium | both | `file::write` on a bad path terminates the program (exit 1), with no way to catch it | [#14](https://github.com/phosphorus-lab/vita/issues/14) | fixed in 751d908 (`file::try_write`) |
| VN-016 | wrong result | medium | both | `file::write` silently overwrites a read-only file | [#15](https://github.com/phosphorus-lab/vita/issues/15) | fixed in 751d908 |
| VN-017 | wrong result | low | both | files created by `file::write` get mode 0600, ignoring umask | [#16](https://github.com/phosphorus-lab/vita/issues/16) | fixed in 751d908 |
| VN-018 | crash | low | vitac run | Debug-built `vitac` hits the interpreter stack limit much earlier than release-built `vitac` | [#18](https://github.com/phosphorus-lab/vita/issues/18) (closed) | partly fixed in 41a15b3: `--stack-mib` flag added; default limits still differ |
| VN-019 | slow | low | vitac run | Interpreter is about 5x slower than native `-O2` (VN-010 follow-up) | [#19](https://github.com/phosphorus-lab/vita/issues/19) (open) | improved in 41a15b3, still ~4.3x slower |
| VN-020 | missing feature | low | build | No `Result.is_ok` / `is_err` / `unwrap_or` | [#20](https://github.com/phosphorus-lab/vita/issues/20) | fixed in 41a15b3 |
| VN-021 | missing feature | low | build | No numeric conversion between integer types (`as` casts) | [#21](https://github.com/phosphorus-lab/vita/issues/21) | fixed in 41a15b3 (`T::from`, checked) |
| VN-022 | missing feature | low | build | No range iteration (`0..n`) | [#22](https://github.com/phosphorus-lab/vita/issues/22) | fixed in 41a15b3 (`* i: a..b`) |
| VN-023 | missing feature | low | build | Enum variants carry only one payload | [#23](https://github.com/phosphorus-lab/vita/issues/23) | fixed in 41a15b3 |
| VN-024 | missing feature | high | both | No file append, open handle, readdir or fsync, so a WAL cannot be durable against power loss | [#24](https://github.com/phosphorus-lab/vita/issues/24) (fsync), [#25](https://github.com/phosphorus-lab/vita/issues/25) (append, handles, listing) | fixed in 26dacf2 (`file::sync`, `sync_dir`, `try_append`/`append`, handles, `list_dir`) |
| VN-025 | missing feature | medium | both | `file::read` terminates on non-UTF-8 content; no byte-level or fallible read | [#26](https://github.com/phosphorus-lab/vita/issues/26) | fixed in 26dacf2 (`try_read`, `read_bytes`); `file::read` itself still exits 1 |
| VN-026 | surprising behavior | low | native | Native build links every `c::text` symbol, even unreachable ones; interpreter needs no `--c-lib` | [#27](https://github.com/phosphorus-lab/vita/issues/27) | fixed in 26dacf2 |
| VN-027 | confusing error | low | CLI | `vitac run/check` options before the source path are misread; the error names the option's value | [#28](https://github.com/phosphorus-lab/vita/issues/28) | partly fixed in 26dacf2: `run` accepts options first; `check` still rejects them |
| VN-028 | slow | low | both | `bytes::Bytes::find` is a byte-by-byte vita loop: 1 MiB scan ~1.4 s interpreted, ~40 ms native (`str` search is instant) | [#29](https://github.com/phosphorus-lab/vita/issues/29) | fixed in 26dacf2 |
| VN-029 | missing feature | low | both | No checked/overflowing integer arithmetic API: overflow always terminates (exit 70), so callers must pre-check bounds | [#30](https://github.com/phosphorus-lab/vita/issues/30) | fixed in 26dacf2 (`T::checked_add` etc.) |
| VN-030 | missing feature | low | both | No ordering comparison for strings (`<`) and no sort in the stdlib; `scan.vita` compares bytes and sorts itself | not filed yet | open |
| VN-031 | surprising behavior | low | both | Assigning an array of a different length (longer or shorter) to an unannotated `$` array variable passes `vitac check` but stops at runtime with `array length mismatch` (exit 70); wrapping the array in a struct works | not filed (Croissant files) | open |
| VN-032 | surprising behavior | medium | both | `net::poll_many` reports only the first ready socket (lowest index), so a loop that serves one socket per poll starves later sockets | [#31](https://github.com/phosphorus-lab/vita/issues/31) | worked around in vitakv |
| VN-033 | surprising behavior | medium | native | `--c-lib PATH` records the absolute library path (NEEDED and RUNPATH), so a moved binary cannot find its C library | [#32](https://github.com/phosphorus-lab/vita/issues/32) | open; release workaround uses `patchelf` and `$ORIGIN` |

## Entries

### VN-001: Assigning a different-length array to a `T[]` struct field fails at runtime
- Category: crash
- Severity: medium
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both (interpreter, native -O0, native -O2 all fail the same way)
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/1
- Repro:
  ```vita
  #stdlib::io;
  struct S { items: str[] }
  fn main() {
      $s = S { items = ["a"] };
      s.items = ["a", "b"];
      io::writeln(s.items.len());
  }
  ```
- Expected: `2`. README says a binding declared `T[]` "can be rebound to another array of a different length", and the field is declared `str[]`, so the length should be taken from each assigned value. (A plain `$t: i32[] = [1]; t = [1, 2];` works.)
- Actual (on b3689b5): `vita: array length mismatch at 6:5`, exit 70. Whole-struct reassignment (`s = S { items = ["a", "b"] };`) works. The field seems to be pinned to the length of the first initializer. If this is intended, the docs do not say so.
- Status: fixed in 751d908. The repro prints `2` and exits 0 in the interpreter and native `-O0`/`-O2`.
- Workaround: no longer needed. vitakv's store still builds a new `Store { keys, vals }` when growing or shrinking, which is the natural way to return a new value.

### VN-002: Multi-payload enum variant gives "expected ')'"
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build (`vitac run`, `vitac check` and native all report it)
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/2
- Repro:
  ```vita
  enum E { A, B(i32, i32) }
  fn main() { $e = E::A; }
  ```
- Expected: either it works or the error says variants carry a single payload.
- Actual (on b3689b5): `vita: t4.vita:1:18: expected ')'` (column 18 is the comma).
- Status: fixed in 751d908 as a diagnostic. On 41a15b3 the repro compiles (exit 0): enum variants can carry several values (see VN-023, #23).
- Workaround: put the fields in a struct and use `B(Pair)` (vitakv still does this for transaction frames and snapshots).

### VN-003: Interpreter stack limit hit after only a few dozen recursive calls
- Category: crash
- Severity: medium
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: vitac run (native is fine to 100000+ levels)
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/3
- Repro: `vitac run r.vita` with
  ```vita
  #stdlib::io;
  enum Chain { End, Link(Node) }
  struct Node { next: Chain }
  fn depth(c: Chain) -> usize {
      c => { Chain::End => 0, Chain::Link(n) => 1 + depth(n.next), }
  }
  fn build(n: usize) -> Chain {
      $c = Chain::End; $i: usize = 0;
      * i < n { c = Chain::Link(Node { next = c }); i += 1; }
      c
  }
  fn main() {
      io::writeln(depth(build(20)));
      io::writeln(depth(build(1000)));
  }
  ```
- Expected: `20` then `1000`, like native (native -O2 handles 100000).
- Actual (on b3689b5): with the debug-built `vitac` (`cargo build`), depth 30 works and depth 60 fails: `vita: interpreter stack limit reached at 5:57`. With the `--release` `vitac`, 200 works and 400 fails. The limit depends on how vitac itself was built. README only says the limit "depends on the stack size and the work retained by each caller". vitakv hit it with ~30 snapshots (`find_snap` at db.vita line 107).
- Status: fixed in 751d908 for a release-built `vitac`: the original repro prints `20` then `1000`, and the README now says the CLI interpreter reserves 128 MiB of stack. A debug-built `vitac` handles depth 400 (was failing at 60) but still stops at depth 1000 with `vita: interpreter stack limit reached at r.vita:5:57` (exit 2).
- Workaround: still useful: loop instead of recursing (vitakv's `db.vita` does), so a long snapshot or transaction chain cannot depend on the debug-vs-release stack difference.
- Follow-up: the debug-vs-release difference is tracked in VN-018 and [#18](https://github.com/phosphorus-lab/vita/issues/18).

### VN-004: Deep recursion segfaults silently and loses buffered stdout
- Category: crash
- Severity: medium
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: native (-O0 and -O2); the interpreter reports VN-003's diagnostic instead
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/4
- Repro: the VN-003 program with `main` changed to
  ```vita
  fn main() {
      io::writeln("start");
      io::writeln(depth(build(1000000)));
  }
  ```
  then `vitac -O2 r.vita -o r && ./r; echo rc=$?`
- Expected: a vita diagnostic (like the interpreter's stack-limit message) and previously written output still visible.
- Actual (on b3689b5): `Segmentation fault`, rc=139 and `start` is never printed (stdout is buffered when not a tty and not flushed on SIGSEGV). Levels 1000 and 100000 are fine. Same thing with vitakv itself: 400000 `BEGIN` lines then `DEPTH` segfaults in the old recursive `depth_of`.
- Status: fixed in 751d908. Native `-O0` and `-O2` print `start` then `vita: native stack limit reached in depth` on stderr and exit 70 (no segfault). The interpreter on the same 1_000_000-deep case prints `start` then `vita: interpreter stack limit reached at ...` and exits 2.
- Workaround: still avoid unbounded recursion; vitakv keeps the iterative `depth_of` / `find_snap`.

### VN-005: Runtime failure location has no file name
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/5
- Repro: two files in one directory.
  `lib.vita`:
  ```vita
  @fn first(a: i32[]) -> i32 {
      a[5]
  }
  ```
  `main.vita`:
  ```vita
  #stdlib::io;
  #lib;
  fn main() {
      io::writeln(lib::first([1, 2, 3]));
  }
  ```
  `vitac run main.vita` (or build and run).
- Expected: `index out of bounds at lib.vita:2:7` (or a hint which module).
- Actual (on b3689b5): `vita: index out of bounds at 2:7`, rc=70. In a multi-module program like vitakv, `at 107:63` could be any module. (The same applies to `array length mismatch at 6:5`, `interpreter stack limit reached at 8:37`, etc.)
- Status: fixed in 751d908. Interpreter and native `-O0`/`-O2` all report `vita: index out of bounds at .../lib.vita:2:7` (exit 70).

### VN-006: Compile error in an imported module is labelled with the importing file
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build (`vitac check`, `run`, native)
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/6
- Repro: `lib2.vita`:
  ```vita
  @fn first(a: i32[]) -> i32 {
      a[0 +]
  }
  ```
  `main2.vita`:
  ```vita
  #stdlib::io;
  #lib2;
  fn main() {
      io::writeln(lib2::first([1, 2, 3]));
  }
  ```
  `vitac check main2.vita`
- Expected: `lib2.vita:2:10: expected an expression`.
- Actual (on b3689b5): `vita: main2.vita:2:10: /abs/path/lib2.vita: expected an expression`. The `2:10` is the position inside `lib2.vita`, but it is prefixed with `main2.vita`, whose line 2 is `#lib2;`. Easy to misread.
- Status: fixed in 751d908. `vitac check` now reports `vita: /abs/path/lib2.vita:2:10: expected an expression` (exit 2) and no longer prefixes the importing file.

### VN-007: Unknown method on `Result` says "a method receiver must be a record"
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/7
- Repro:
  ```vita
  #stdlib::io;
  fn main() {
      $r: Result<i32, str> = Result::Ok(1);
      io::writeln(r.is_ok());
  }
  ```
- Expected: something like "Result has no method `is_ok` (use a match, or `unwrap()`)".
- Actual (on b3689b5): `vita: c5.vita:4:17: a method receiver must be a record`. Same message for `r.unwrap_or(0)`. `Result` is an enum, not a record, and `unwrap()` works on it, so the message is misleading.
- Status: fixed in 751d908 as a diagnostic. `vitac check` now reports: type `Result<i32, str>` has no method `is_ok` (exit 2). There is still no `is_ok` / `unwrap_or` helper.
- Workaround: `r => { Result::Ok(v) => ..., Result::Err(e) => ..., }`.

### VN-008: Missing `#stdlib::string;` import reports "type `str` has no method"
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/8
- Repro:
  ```vita
  #stdlib::io;
  fn main() {
      $p = "a,b".split(",");
      io::writeln(p.len());
  }
  ```
- Expected: a hint that `split` lives in `#stdlib::string;`. Note `str::replace`, `trim`, `upper` need no import, so it is inconsistent which `str` methods need one (`before`, `after`, `split`, `starts`, `ends` do).
- Actual (on b3689b5): `vita: c6.vita:3:10: type `str` has no method `split``.
- Status: fixed in 751d908. `vitac check` now reports: type `str` has no method `split` in scope; import `#stdlib::string;` (exit 2).

### VN-009: `as` casts and `a..b` loop ranges give bare "expected ';'" / "expected '{'"
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/9
- Repro (three separate programs):
  ```vita
  $n: usize = 5; $x = n as i64;     // 1
  $a = [1, 2]; * i:0..2 { ... }     // 2
  $n: usize = 5; $x: i64 = n;       // 3
  ```
- Expected: 1 and 2 say the construct does not exist; 3 is a type error, which it is.
- Actual (on b3689b5): 1 -> `expected ';'` at the `as`; 2 -> `expected '{'` at the `..`; 3 -> `expected i64, got usize`. There appears to be **no way at all** to convert between integer types (usize/i32/i64): `n + x` with `usize` and `i64` is also a type error. That is a missing feature rather than a bug, but the first two messages do not say so.
- Status: fixed in 751d908 as a diagnostic. (1) Vita does not support `as` casts; (2) range iteration is unsupported; use a conditional loop or iterate an array; (3) still `expected i64, got usize`. Integer conversions are still missing.
- Workaround: keep everything `usize`; use `while`-style loops (`* i < n { ... i += 1; }`).

### VN-010: Default interpreter fuel runs out after ~100-300 commands; interpreter is far slower than native
- Category: slow
- Severity: medium
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: vitac run
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/10
- Repro: from the repo root, with `vitac` on PATH:
  ```sh
  python3 -c "
  for i in range(300): print(f'SET key{i} v')" > /tmp/s.in
  vitac run src/main.vita < /tmp/s.in | tail -1
  ```
- Expected: `OK` (native handles 4000 SETs in about 0.45 s).
- Actual (on b3689b5): `vita: interpreter fuel exhausted at 53:23 (execution limit, not a language failure)`. 100 SETs pass, 300 fail (release-built vitac; fuel counts steps so the build does not matter). `--fuel 100000000000` removes the limit but then 2000 SETs + snapshot + 2000 SETs take 3.4 s (release vitac) / 13.9 s (debug vitac) vs 0.45 s native -O2 (O(n^2) store, so it is a small workload).
- Status: fixed in 751d908. Default `vitac run` has no practical step limit (`fuel = u64::MAX`; `--fuel N` is opt-in). 300 SETs succeed without `--fuel` (release vitac ~0.08 s, debug ~0.29 s). 2000 SETs + snapshot + 2000 SETs also succeed without `--fuel` (release ~9.6 s vs native `-O2` ~2.0 s on this machine). The interpreter is still slower than native; that is no longer caused by a default fuel cap.
- Workaround: no longer required for ordinary runs. `--fuel N` still bounds execution if you want a limit (`FUEL=...` in the test runner).
- Follow-up: the interpreter speed gap is tracked in VN-019 and [#19](https://github.com/phosphorus-lab/vita/issues/19).

### VN-011: stdout/stderr interleaving differs between interpreter and native
- Category: wrong result
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: native vs vitac run
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/11
- Repro:
  ```vita
  #stdlib::io;
  fn main() {
      $a: usize = 0;
      io::writeln("before");
      a -= 1;
      io::writeln(a);
  }
  ```
  `vitac run p.vita 2>&1` vs `vitac p.vita -o p && ./p 2>&1`
- Expected: both print `before` then the failure line.
- Actual (on b3689b5): interpreter: `before` / `vita: integer overflow at 5:5`. Native (stdout is a pipe/file): `vita: integer overflow at 5:5` first, then `before` (stdout is block-buffered and flushed at exit). Both rc=70. Typical libc behaviour, but it makes combined-stream diffs between the two modes fail; compare stdout and stderr separately.
- Status: fixed in 751d908. Interpreter and native `-O0`/`-O2` all print `before` then `vita: integer overflow at p.vita:5:5` on a combined stream, and exit 70. The diagnostic also includes the file name (VN-005).

### VN-012: stdlib `HashMap` mutations leak through `$snap = map`
- Category: wrong result
- Severity: low (documented: "Stack, queue, map and set updates are visible through aliases")
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both (all three modes agree)
- Found by: Croissant
- Issue: [#17](https://github.com/phosphorus-lab/vita/issues/17) (filed 2026-12-08 as a request for copy-on-write value semantics). Earlier not filed, because the README documents it: "Stack, queue, map and set updates are visible through aliases."
- Repro:
  ```vita
  #stdlib::io;
  #stdlib::collections;
  fn main() {
      $m = collections::hash_map([""], [""], |k: str| k.byte_len() + 0);
      m.put("a", "1");
      $snap = m;
      m.put("a", "2");
      m.put("b", "3");
      io::writeln(snap.len());
  }
  ```
- Expected (from the language's `$b = a; b += 1;` rule): `1`; `snap` should not change.
- Actual (on b3689b5): `2`, and `snap.get("a")` is `2`. So the collections do not follow shared-binding copy-on-write. That is why vitakv's store is arrays-in-a-struct instead of `HashMap`.
- Status: fixed in 41a15b3 for method calls. The repro (which uses `m.put`) now prints `snap.len()` = `1` and `snap.get("a")` = `1`, and `m.len()` = `2`, in the interpreter and native `-O0`/`-O2`. The README now says normal method calls on stacks, queues, maps and sets preserve snapshots. Still shared, and documented as such: the module-level wrappers (`collections::hash_map_put`) and a shared receiver (`(&m).put(...)`). Checked `Set.insert`, `Stack.push` and `Queue.push` methods too: snapshots are preserved there as well.

### VN-013: Float literal defaults to f32, so `1.0e300` is "invalid f32 literal"
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/12
- Repro:
  ```vita
  #stdlib::io;
  fn main() { io::writeln(1.0e300 * 1.0e10); }
  ```
- Expected: a hint that unannotated float literals are f32 (documented in LANGUAGE.md) or a context-driven f64.
- Actual (on b3689b5): `vita: q2.vita:25:17: invalid f32 literal`.
- Status: fixed in 751d908 as a diagnostic. `vitac check` now reports `vita: m.vita:2:25: invalid f32 literal; unsuffixed floats default to f32. Use an f64 suffix or type annotation for a wider range` (exit 2). The default is still f32.
- Workaround: `$h: f64 = 1.0e300;`.

### VN-014: README never states the minimum Rust version; Rust 1.85 fails with 70 errors
- Category: confusing error
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: build (compiling vitac)
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/13
- Repro: with the distro `rustc 1.85.1`: `cargo build --offline -p vitac`
- Expected: README lists the required Rust version.
- Actual (on b3689b5): `error[E0658]: `let` expressions in this position are unstable` (64x) and `` `if let` guards are experimental`` (6x), then `could not compile vita-codegen`. Rust 1.100.1 (stable, installed with rustup) builds fine in about 16 s. `Cargo.toml` has `edition = "2024"` but no `rust-version`.
- Status: fixed in 751d908. The vita README now says "You need Rust and Cargo 1.95 or newer", and the workspace `Cargo.toml` files set `rust-version = "1.95"`. Not re-run on Rust 1.85.

### VN-015: `file::write` on a bad path terminates the program (exit 1), with no way to catch it
- Category: crash
- Severity: medium
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both (vitac run, native -O0 and -O2 identical)
- Found by: Macaron
- Issue: https://github.com/phosphorus-lab/vita/issues/14
- Repro:
  ```
  #stdlib::file;
  #stdlib::io;
  fn main() {
      io::writeln("before");
      file::write("/nonexistent_dir/x.db", "data");
      io::writeln("after");
  }
  ```
  Also `file::write("", "x")` -> `vita: cannot replace '': No such file or directory`.
- Expected: a fallible form (e.g. `file::write` returning `Result<(), str>`, or a `try_write`) so a program can report the error and keep running.
- Actual (on b3689b5): prints `before`, then `vita: cannot create a temporary file for '/nonexistent_dir/x.db': No such file or directory` on stderr and exits with status 1. Note the exit status is 1, not 70 like other runtime failures. `planets/file/src/lib.vita` has no Result-returning write, and `file::is_dir`/`exists` cannot check write permission, so there is no reliable workaround.
- Status: fixed in 751d908. `file::try_write(path, data)` returns `Result<bool, str>` and keeps running: a missing parent yields `Err("cannot write '...' (errno 2)")`, an empty path `Err("empty path")`, and a directory without write permission `Err("cannot write '...' (errno 13)")`. `file::write` still terminates the program (exit 1) on those paths; that is now documented.
- Workaround: use `file::try_write`. vitakv's `persist::save` does this and maps any error to `ERR cannot write file`, so an unwritable folder or a read-only file no longer kills the process.

### VN-016: `file::write` silently overwrites a read-only file
- Category: wrong result
- Severity: medium
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both
- Found by: Macaron
- Issue: https://github.com/phosphorus-lab/vita/issues/15
- Repro:
  ```
  echo hi > ro.txt && chmod 444 ro.txt
  # m.vita
  #stdlib::file;
  fn main() { file::write("ro.txt", "overwritten"); }
  vitac run m.vita; cat ro.txt
  ```
- Expected: the write fails (like `open(O_WRONLY)` would) because the file is read-only.
- Actual (on b3689b5): exit 0 and `ro.txt` now holds `overwritten` (mode stays 444). `file::write` writes a temp file and renames it over the target, so only the directory's permissions matter. In vitakv, `SAVE rofile` answers `OK 1` and replaces a file the user marked read-only.
- Status: fixed in 751d908. `file::write("ro.txt", ...)` now exits 1 with `vita: cannot prepare replacement for 'ro.txt': Permission denied` and leaves the file as `hi` (mode 444). `file::try_write` returns `Err("cannot write 'ro.txt' (errno 13)")` and also leaves the file untouched. Both check write access on an existing regular file and preserve its mode.

### VN-017: files created by `file::write` get mode 0600, ignoring umask
- Category: wrong result
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both
- Found by: Macaron
- Issue: https://github.com/phosphorus-lab/vita/issues/16
- Repro: with `umask 0022`, run `#stdlib::file; fn main() { file::write("new.txt", "x"); }` then `ls -l new.txt`.
- Expected: `-rw-r--r--` (0666 minus umask), like other tools.
- Actual (on b3689b5): `-rw-------`. Probably the temp file's 0600 mode is kept after rename. A vitakv `SAVE` file cannot be read by another user or a service account.
- Status: fixed in 751d908. With `umask 0022`, new files are mode `644`; with `umask 0027`, mode `640`. Same in the interpreter and native `-O0`/`-O2`.

### VN-018: Debug-built `vitac` hits the interpreter stack limit much earlier than release-built `vitac`
- Category: crash
- Severity: low
- Vita commit: 751d90853d8e10c308247ac5c4a56dcc907f890d
- Mode: vitac run
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/18 (follow-up to #3 / VN-003)
- Repro: the VN-003 chain program, with `main` printing `depth(build(N))` for different `N`.
  ```sh
  cargo build -p vitac            # debug
  cargo build -p vitac --release
  ./target/debug/vitac run r.vita
  ./target/release/vitac run r.vita
  ```
- Expected: the same recursion depth on both builds, or a flag to set the interpreter stack size.
- Actual (on 751d908, `ulimit -s` 8192 KiB): debug-built `vitac` succeeds at depth 545 and fails at 550 with `vita: interpreter stack limit reached at r.vita:5:57` (exit 2). Release-built `vitac` succeeds at depth 4000 and fails between 4000 and 4300. The CLI reserves a 128 MiB interpreter stack, but the usable depth still depends on how `vitac` was built.
- Status: partly fixed in 41a15b3. There is now `vitac run <file> --stack-mib N`. With `--stack-mib 512`, debug-built `vitac` handles depth 1000 (default debug fails there) but still fails at 4000, while release-built `vitac` handles 4000 and 8000. With `--stack-mib 1024`, both builds handle depth 4000. The default is still 128 MiB and still differs by build: debug succeeds at depth 520 and fails at 530; release succeeds at 3960 and fails at 3980 (on 751d908 release still succeeded at 4000). `--stack-mib 0` is rejected: `interpreter stack size must be a positive number of MiB`.
- Workaround: loops instead of recursion (`db.vita`), or pass a larger `--stack-mib`.

### VN-019: Interpreter is about 5x slower than native `-O2` (VN-010 follow-up)
- Category: slow
- Severity: low
- Vita commit: 751d90853d8e10c308247ac5c4a56dcc907f890d
- Mode: vitac run
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/19 (enhancement; follow-up to #10 / VN-010)
- Repro: from the vitakv repo root, 2000 `SET`s, one `SNAPSHOT`, 2000 more `SET`s, then `QUIT`, timed with `vitac run` and with a native `-O2` binary.
- Expected: no specific number; the interpreter closer to native.
- Actual (on 751d908, 8-core x86-64): release-built interpreter 8.4–8.6 s, debug-built interpreter 31.5 s, native `-O0` 4.6 s, native `-O2` 1.6–1.7 s. Interpreter and native outputs are identical. The default fuel limit from VN-010 is gone; this is only the speed gap.
- Status: still open (#19). On 41a15b3, same workload and machine: release-built interpreter 6.55–6.93 s, debug-built interpreter 32.5 s, native `-O0` 4.5 s, native `-O2` 1.54–1.60 s. Release interpreter vs native `-O2` is about 4.3x (was about 5x). Outputs still identical.

### VN-020: No `Result.is_ok` / `is_err` / `unwrap_or`
- Category: missing feature
- Severity: low
- Vita commit: 751d90853d8e10c308247ac5c4a56dcc907f890d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/20 (enhancement; follow-up to #7 / VN-007)
- Repro: `$r: Result<i32, str> = Result::Ok(1);` then `r.is_ok()`, `r.is_err()` or `r.unwrap_or(0)`.
- Expected: `is_ok` / `is_err` return `bool`; `unwrap_or(default)` returns the `Ok` value or the default.
- Actual (on 751d908): type `Result<i32, str>` has no method `is_ok` (same for `is_err` and `unwrap_or`), exit 2. Workaround: a match on `Result::Ok` / `Result::Err`.
- Status: fixed in 41a15b3. `Ok(1)` gives `is_ok` true and `is_err` false; `Err("x")` gives `is_ok` false and `is_err` true; `Err("x").unwrap_or(7)` is 7 and `Ok(1).unwrap_or(7)` is 1. Same in the interpreter and native `-O0`/`-O2`. The README says the `unwrap_or` argument is evaluated before the variant is tested: `Ok(5).unwrap_or(boom())` where `boom` overflows exits 70 in all three modes.

### VN-021: No numeric conversion between integer types
- Category: missing feature
- Severity: low
- Vita commit: 751d90853d8e10c308247ac5c4a56dcc907f890d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/21 (enhancement; follow-up to #9 / VN-009)
- Repro: `$n: usize = 5; $x = n as i64;`
- Expected: an explicit conversion such as `n as i64`.
- Actual (on 751d908): `Vita does not support `as` casts`, exit 2. Assigning a `usize` to an `i64` is `expected i64, got usize`. Workaround: keep everything `usize`.
- Status: fixed in 41a15b3 via `T::from(value)`. `i64::from(n)` for `$n: usize = 5` prints `5` in the interpreter and native `-O0`/`-O2`. The `as` syntax is still rejected; the message is now: Vita does not support `as` casts. Use `T::from(value)` for checked integer conversion. A conversion that does not fit (`usize::from(-1i64)`) is a runtime `integer overflow`, exit 70.

### VN-022: No range iteration
- Category: missing feature
- Severity: low
- Vita commit: 751d90853d8e10c308247ac5c4a56dcc907f890d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/22 (enhancement; follow-up to #9 / VN-009)
- Repro: `* i:0..2 { }` (also `0..=2`).
- Expected: the loop binds `i` to each value in the range.
- Actual (on 751d908): `range iteration is unsupported; use a conditional loop or iterate an array`, exit 2. Workaround: `* i < n { ... i += 1; }`.
- Status: fixed in 41a15b3. `* i: 0..3 { io::writeln(i); }` prints `0`, `1`, `2`, and `* i: 0..=2` prints `0`, `1`, `2`. A descending range `* i: 3..0` runs zero times. Caveat: an unsuffixed range literal is `i32`, so `* i: 0..3 { s += i; }` with `$s: usize` is `expected usize, got i32`. `0usize..3usize` works.

### VN-023: Enum variants carry only one payload
- Category: missing feature
- Severity: low
- Vita commit: 751d90853d8e10c308247ac5c4a56dcc907f890d
- Mode: build
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/23 (enhancement; follow-up to #2 / VN-002)
- Repro: `enum E { A, B(i32, i32) }`
- Expected: a variant can carry more than one value.
- Actual (on 751d908): `an enum variant takes one payload; put multiple fields in a struct`, exit 2. Workaround: wrap the fields in a struct. vitakv does this for transaction frames and snapshot entries.
- Status: fixed in 41a15b3. `enum E { A, B(i32, i32) }` compiles, `E::B(2, 3)` constructs it, and `E::B(x, y) => x + y` prints `5` in the interpreter and native `-O0`/`-O2`.

### VN-024: No file append, open handle, readdir or fsync
- Category: missing feature
- Severity: high (blocks real crash safety for vitakv v2 M1)
- Vita commit: 41a15b36db27ffeec5bbe2d185a69c14036a0f76
- Mode: both
- Found by: Croissant
- Issue: fsync: https://github.com/phosphorus-lab/vita/issues/24; append, open handles and directory listing: https://github.com/phosphorus-lab/vita/issues/25 (both enhancement, filed 2026-12-08)
- Repro: look for any of these in `#stdlib::file` (planets/file/src/lib.vita) and the host services (runtime/bootstrap/host_services.vita). The only writers are `create` (O_EXCL), `write` and `try_write` (temp file + rename). There is no `append`, no way to open a file and keep writing to it, no directory listing, and no `fsync`/`fdatasync`. `replace_impl` writes the temp file and renames it without syncing the file or its directory.
- Expected: an append-mode handle, `fsync` on a file (and its directory), and a way to list a directory. A write-ahead log needs all three.
- Actual: none exist. `#stdlib::net`, `sync` and `thread` are fine, so this is only file I/O.
- Status: still missing on 41a15b3.
- Status (2026-12-12): fixed in 26dacf2. `#stdlib::file` now has `sync(path)` and `sync_dir(path)` (`Result<bool, str>`), `try_append`/`append` (O_APPEND, creates the file), `open(path, mode)` with `Handle` (`read`, `read_to_end`, `write`, `seek`, `sync`, `close`) and `list_dir(path) -> Result<str[], str>`. Checked in the interpreter and native: append twice gives `xy`, `sync` and `sync_dir` return Ok. `try_write` still writes through a temp file and rename without syncing, so durability needs an explicit `sync` + `sync_dir` (vitakv #16).
- Workaround (vitakv M1-M4, replaced in the single-file WAL PR; kept for the record): the log is segmented, one file per record (`DIR/wal-<20-digit seq>`), each written with `file::try_write`. Recovery probes names in sequence order instead of listing the directory. Because rename is atomic, a record is never half-visible after `kill -9`, and an OK'd write survives a process crash (the page cache survives). **It does not survive power loss or a kernel crash**: nothing is synced, so the ROADMAP rule "sync the WAL before replying OK" cannot be met until Vita has `fsync`. Other costs: one file plus one temporary directory create/rename per write, so writes are slow and the data dir fills with files until `COMPACT`. A process killed mid-write can leave a `.vita-XXXXXX` staging directory in the data dir.
- Opt-in workaround (Éclair, PR #41, merged as 425c1ac): `native/walio.c` is a C callback that writes a temp file, fsyncs it, renames it and fsyncs the directory. It is selected at build time and with `--wal-backend=walio`. See VN-026 for why it is build-time. Review found that a failure of the directory fsync after the rename was reported as an error although the record was already on disk; that is now reported as `ok nosync <reason>`, which vitakv counts as written (`tests/walio/dirsync.sh`).
- In vitakv since #69 and #73: the pure backend syncs too. It keeps `wal.log` open in append mode, and every record is written and synced through the handle (`Handle::sync`) before `OK`; whole-file replacements use `file::try_write` followed by `file::sync` and `file::sync_dir`. So the durability gap described above is closed for both backends.

### VN-025: `file::read` terminates on non-UTF-8 content
- Category: missing feature
- Severity: medium
- Vita commit: 41a15b36db27ffeec5bbe2d185a69c14036a0f76
- Mode: both
- Found by: Croissant
- Issue: https://github.com/phosphorus-lab/vita/issues/26 (enhancement, filed 2026-12-08)
- Repro:
  ```sh
  printf 'ok\xff' > bad
  cat > r.vita <<'V'
  #stdlib::file;
  #stdlib::io;
  fn main() { io::writeln(file::read("bad")); io::writeln("after"); }
  V
  vitac run r.vita; echo $?
  ```
- Expected: a fallible read (`try_read -> Result<str, str>`) or a byte read (`read_bytes -> bytes::Buffer`), so a program can reject a damaged file itself.
- Actual: `vita: file is not valid UTF-8 'bad': Invalid or incomplete multibyte or wide character`, exit 1, in the interpreter and native `-O0`/`-O2`. `after` is never printed.
- Status: still reproduces on 41a15b3.
- Status (2026-12-12): fixed in 26dacf2. `file::try_read` and `file::read_bytes` return `Result`. On a file `ok\xff`, `read_bytes` returns a 3-byte buffer and `try_read` returns `Err("file data or directory name is not valid UTF-8")`. Plain `file::read` still prints `file is not valid UTF-8` and exits 1.
- Workaround (vitakv M1): WAL records and the snapshot store their payload hex-encoded, so the files are plain ASCII and a truncated record still reads as UTF-8. A disk error that writes a byte >= 0x80 into a log file still stops vitakv at startup with the message above instead of dropping the damaged record.

### VN-026: Native build links every `c::text` symbol, even unreachable ones
- Category: tooling / FFI
- Severity: low (forces build-time selection of C backends)
- Vita commit: 41a15b36db27ffeec5bbe2d185a69c14036a0f76
- Mode: native only
- Found by: Éclair
- Issue: [phosphorus-lab/vita#27](https://github.com/phosphorus-lab/vita/issues/27)
- Repro: a program with `c::text("wal_write", x)` behind a runtime flag that is false. `vitac run prog.vita` works without `--c-lib`; `vitac prog.vita -o p` fails at link: `undefined reference to 'vita_text_wal_write'` (`clang failed with exit status: 1`).
- Expected: either both modes need `--c-lib`, or the native symbol is weak (codegen already emits `extern_weak` for other promises) and fails only when called.
- Actual: interpreter and native disagree; a runtime-optional C backend cannot be linked out.
- Workaround (vitakv): the C call lives in its own planet. `src/walback.vita` is pure vita; a walio build copies `native/walback.vita` over it and passes `--c-lib` (`WALIO=1 ./run_tests.sh`).
- Status (2026-12-12): fixed in 26dacf2. A native build of a program with `c::text("never_defined_symbol", ...)` behind a false flag links and runs (`ok`); the walio jobs pass too.

### VN-027: `vitac run` options before the source path are misread, and the error names the wrong word
- Category: confusing error
- Severity: low
- Vita commit: 41a15b36db27ffeec5bbe2d185a69c14036a0f76
- Mode: CLI (`vitac run`, also `check`/`ir`/`proofs`, which share the parser)
- Found by: Macaron (while running the kill -9 harness on the walio backend, PR #41)
- Issue: https://github.com/phosphorus-lab/vita/issues/28 (filed 2026-12-08)
- Repro:
  ```sh
  echo 'fn main() {}' > e.vita
  vitac run --c-lib ./libwalio.so e.vita; echo $?   # vita: unsupported option `./libwalio.so`, 2
  vitac run --fuel 100 e.vita; echo $?               # vita: unsupported option `100`, 2
  vitac run e.vita --c-lib ./libwalio.so; echo $?    # 0
  vitac run e.vita --fuel 100; echo $?               # 0
  vitac --c-lib ./libwalio.so e.vita -o e; echo $?   # 0 (the build form accepts options first)
  ```
- Expected: options accepted before or after the source path, like the native build form (`vitac [options] <file.vita>`) and most compilers. If the order is fixed on purpose, an error such as `expected the source path after 'run', got option --c-lib`.
- Actual: `execute_hosted_cli` (src/driver.rs) always takes `arguments[1]`, the word right after the command, as the source path, so `--c-lib` becomes the "file" and its value is reported as an unknown option. The message points at the library path, which looks fine, so the real cause (order) is hard to guess. Exit 2.
- Status: reproduces on 41a15b3.
- Status (2026-12-12): partly fixed in 26dacf2. `vitac run --fuel 100 e.vita` now runs (exit 0). `vitac check --fuel 100 e.vita` and `vitac check e.vita --fuel 100` both fail with `vita: unsupported option \`--fuel\``, exit 2, so `check` accepts no options in either position. vitakv does not use `check`, so this does not block us.
- Workaround: always write the source path right after `run`: `vitac run file.vita [--fuel N] [--c-lib LIB] -- args`. `run_tests.sh` and `tests/crash/run_crash.sh` already do.


### VN-028: `bytes::Bytes::find` is a byte-by-byte vita loop
- Category: slow
- Severity: low
- Vita commit: 41a15b36db27ffeec5bbe2d185a69c14036a0f76
- Mode: both (much worse under `vitac run`)
- Found by: Croissant (vitakv-server's 1 MiB line test timing out in CI under the interpreter)
- Issue: [phosphorus-lab/vita#29](https://github.com/phosphorus-lab/vita/issues/29) (filed 2026-12-08)
- Repro:
  ```vita
  #stdlib::bytes;
  #stdlib::io;
  #stdlib::string;
  #stdlib::time;
  fn main() {
      $s = "x";
      * s.byte_len() < 1048576 { s = str::format("{}{}", s, s); }
      $b = bytes::Bytes::from_utf8(s);
      $t = time::monotonic_ns();
      $miss = b.find(bytes::Bytes::from_utf8("\n")).is_err();
      $t2 = time::monotonic_ns();
      $c = s.contains("\n");
      $t3 = time::monotonic_ns();
      io::writeln(str::format("find {} ms ({}), contains {} ms ({})", (t2 - t) / 1000000i64, miss, (t3 - t2) / 1000000i64, c));
  }
  ```
- Expected: about as fast as `str` search, which uses the runtime's `find_text`.
- Actual: `vitac run`: `find 1402 ms`; native `-O2`: `find 41 ms`; `contains 0 ms` in both. `planets/bytes/src/search.vita` calls `compare` (one `octets::read` per byte) at every position.
- Workaround (vitakv, #59): the server only searches a newly received chunk for a newline, not the whole buffered line, so a 1 MiB request costs one scan instead of one per chunk (19 s → 3.7 s under `vitac run`).
- Status (2026-12-12): fixed in 26dacf2. The same 1 MiB repro takes `find 0 ms` under `vitac run` and `find 1 ms` native `-O2`.

### VN-029: No checked or overflowing integer arithmetic API
- Category: missing feature
- Severity: low
- Vita commit: 41a15b36db27ffeec5bbe2d185a69c14036a0f76
- Mode: both
- Found by: Croissant (M3 `INCR`, #27)
- Issue: [phosphorus-lab/vita#30](https://github.com/phosphorus-lab/vita/issues/30) (filed 2026-12-08)
- Repro: `$a = 9223372036854775807i64; $b = a + 1i64;` stops with `vita: integer overflow at ...`, exit 70. There is no `checked_add`/`overflowing_add`-style function returning a `Result` (searched `runtime/` and `planets/`).
- Expected: a way to detect overflow without terminating, for code that must turn it into an error reply (Redis-style `INCR` overflow).
- Actual: arithmetic is always checked-and-fatal (as LANGUAGE.md documents), so a server that adds untrusted numbers dies on overflow unless it pre-checks.
- Workaround (vitakv): `ops::add_checked` compares against `max_i64() - b` / `min_i64() - b` before adding; `EXPIRE` checks `d > (max - now) / 1000` before multiplying.
- Status (2026-12-12): fixed in 26dacf2. `i64::checked_add/sub/mul/div/rem(a, b)` and `i64::checked_neg(a)` return `Result<i64, str>`: `checked_add(MAX, 1)` and `checked_div(MIN, -1)` give `Err("integer overflow")`, `checked_mul(5, 3)` gives `Ok(15)`. The result cannot be passed straight into `str::format` (`expected a scalar value`); match on it first.

### VN-030: No ordering comparison for strings and no sort in the stdlib
- Category: missing feature
- Severity: low
- Vita commit: 26dacf2
- Mode: both
- Found by: Croissant (M4 `SCAN`, #33)
- Issue: not filed yet
- Repro:
  ```
  fn main() { $a = "a"; $b = "b"; ? a < b { } }
  ```
  `#stdlib::sort;` has no file either: there is no sort planet in `planets/`.
- Expected: comparison operators (`<`, `>`, `<=`, `>=`) on `str`, and a way to sort an array.
- Actual: `"a" < "b"` fails to compile with `this comparison is not defined for these operands`, exit 2. Checked on 26dacf2, interpreter.
- Workaround (vitakv): `src/scan.vita` compares keys byte by byte (`key_cmp`, unsigned byte order, a prefix sorts first) and sorts with its own stable bottom-up merge sort.
- Status (2026-12-12): open.

### VN-031: Reassigning an unannotated `$` array variable to a different length passes check, then stops at runtime
- Category: surprising behavior
- Severity: low
- Vita commit: 26dacf2dccf0dc1798f81f93997b68d3d92c9357
- Mode: both
- Found by: Éclair (vitakv-cli `--retry`, #36)
- Issue: not filed yet
- Repro:
  ```
  fn grow(a: str[]) -> str[] { $b = [""; a.len() + 1]; * i: 0..a.len() { b[i] = a[i]; } b }
  @fn main() { $a = [""; 0]; a = grow(a); io::writeln("grew"); }
  ```
- Expected: either `vitac check` rejects the assignment (it already rejects `a = [""; 2]` with `expected cell<str>[0], got cell<str>[2]`), or the variable takes the new array, since a `str[]` return type has no fixed length.
- Actual: `vitac check` exits 0; `vitac run` and native `-O2` both print `vita: array length mismatch` at the `a = grow(a)` line and exit 70. Shrinking (assigning a shorter array) fails the same way. It only happens without a type annotation: `$a: str[] = [""; 0]; a = grow(a);` works (found by Croissant in the #95 review).
- Workaround: annotate the variable as `T[]`, or keep the array in a struct (`@struct List { a: str[] }`) and replace the whole struct, as `vitakv_cli.vita` does (#36); `store.vita` already works this way by returning a new `Store`.
- Status (2026-12-12): open.

### VN-032: `net::poll_many` reports only the first ready socket
- Category: surprising behavior
- Severity: medium
- Vita commit: 26dacf2dccf0dc1798f81f93997b68d3d92c9357
- Mode: both
- Found by: Mille-Feuille (nightly benchmark, #74); root cause by Éclair
- Issue: [phosphorus-lab/vita#31](https://github.com/phosphorus-lab/vita/issues/31) (filed 2026-12-12)
- Repro: register several sockets that are all readable and call `net::poll_many(socks, ints, 1000)`; it returns `[index, events]` for the lowest ready index only. `runtime/bootstrap/network.vita` `poll_many` loops over the pollfd array after `poll()` and returns at the first entry with `events != 0`.
- Expected: a way to learn every ready socket from one poll (like `poll(2)` itself), or at least documentation that only the first is reported.
- Actual: a server that handles the reported socket and polls again always prefers low indices. In the #74 benchmark some of 64 clients got 0 ops for the whole run (others got 51,620) and max latency reached several seconds.
- Workaround (vitakv, #25 follow-up): `server.vita` registers clients in round-robin order, starting after the client served last, so every ready client is reached within one pass. `tests/server/fairness_test.py` checks it: before, 8 pipelining clients got `[416, 497056, 0, 0, 496832, 0, 0, 0]` replies in 3 s; after, each got about 129,500.
- Status (2026-12-12): open.

### VN-033: `--c-lib` bakes the absolute library path into native binaries
- Category: surprising behavior / tooling
- Severity: medium (binaries that use the FFI cannot be shipped as built)
- Vita commit: 26dacf2
- Mode: native only
- Found by: Mille-Feuille (release packaging, #38, PR #85)
- Issue: [phosphorus-lab/vita#32](https://github.com/phosphorus-lab/vita/issues/32)
- Repro: `cc -O2 -shared -fPIC native/walio.c -o /tmp/w/libwalio.so`, build a walio server with `vitac -O2 --c-lib /tmp/w/libwalio.so src/server.vita -o vk`, then move `vk` and `libwalio.so` together to another directory and delete `/tmp/w`. `readelf -d vk` shows the full `/tmp/w/libwalio.so` in NEEDED and `/tmp/w` in RUNPATH.
- Expected: the binary records only the library name (soname), or `vitac` offers a way to set the rpath (for example `$ORIGIN`).
- Actual: the moved binary fails to start with `error while loading shared libraries: /tmp/w/libwalio.so: cannot open shared object file`. `vitac` has no option to change this.
- Workaround (vitakv): `scripts/release.sh` builds inside the package directory, then runs `patchelf --replace-needed <abs path> libwalio.so` and `patchelf --set-rpath '$ORIGIN'` so `vitakv-server-walio` loads the `libwalio.so` shipped next to it.
- Status (2026-12-12): open.

## Missing features that are not bugs (seen while building vitakv)

- No `str` concatenation operator: `"a" + "b"` -> `Add is not defined for str`. Use `str::format("{}{}", a, b)`.
- Arrays have a fixed length and no push/append; growing means allocating `[x; n + 1]` and copying (vitakv's `store.put`).
- Enum variants can carry several values since 41a15b3 (VN-002, VN-023, [#23](https://github.com/phosphorus-lab/vita/issues/23)).
- `Result` has `unwrap()`, and since 41a15b3 `is_ok()`, `is_err()` and `unwrap_or()` (VN-007, VN-020, [#20](https://github.com/phosphorus-lab/vita/issues/20)). `unwrap_or` evaluates its default eagerly.
- No file append, open handle, readdir or fsync (VN-024; optional fsync via native/walio.c, VN-026), and `file::read` cannot read non-UTF-8 files without terminating (VN-025).
- `file::read` and `file::write` still terminate the program on failure (documented). Use `file::is_file` before `read`, and `file::try_write` when a failed write should be recoverable.
- No `as` casts, but checked `T::from(value)` conversions exist since 41a15b3 (VN-009, VN-021, [#21](https://github.com/phosphorus-lab/vita/issues/21)). Numeric range loops `* i: a..b` exist since 41a15b3 (VN-022, [#22](https://github.com/phosphorus-lab/vita/issues/22)).
- Unsuffixed float literals are f32 (VN-013).
- Stdlib collection methods preserve snapshots since 41a15b3. Module-level mutators and shared receivers `(&map).put(...)` still update through aliases, and the README documents that (VN-012, [#17](https://github.com/phosphorus-lab/vita/issues/17)).
