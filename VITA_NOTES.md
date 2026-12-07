# VITA_NOTES

Things that looked odd while building vitakv in vita. We do **not** fix vita
here; each entry is a self-contained report so it can be fixed later.

- Vita commit used for every entry unless stated: `b3689b58780bb8aa291dd86795dafab6b117c16d`
  (also pinned in [`VITA_REF`](VITA_REF)), `vitac 0.0.2`, x86-64 Linux, clang/opt 19.1.7.
- Mode: `vitac run` = interpreter; `native` = `vitac [-O0|-O2] file -o bin`.
- Exit status 70 = vita runtime failure, 2 = compile error.
- Categories: crash | wrong result | confusing error | slow.
- Entries are numbered VN-001, VN-002, ... Never renumber; add new ones at the end.
- Upstream issues were filed on [phosphorus-lab/vita](https://github.com/phosphorus-lab/vita) against this commit on 2026-12-07 (Asia/Bangkok). Links are in the index and in each entry. VN-012 was not filed: it is documented behaviour.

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
- Workaround: (optional)
```

## Index

| ID | Category | Sev | Mode | Title | Issue |
| --- | --- | --- | --- | --- | --- |
| VN-001 | crash | medium | both | Assigning a different-length array to a `T[]` struct field fails at runtime | [#1](https://github.com/phosphorus-lab/vita/issues/1) |
| VN-002 | confusing error | low | build | Multi-payload enum variant gives "expected ')'" | [#2](https://github.com/phosphorus-lab/vita/issues/2) |
| VN-003 | crash | medium | vitac run | Interpreter stack limit hit after only a few dozen recursive calls | [#3](https://github.com/phosphorus-lab/vita/issues/3) |
| VN-004 | crash | medium | native | Deep recursion segfaults silently and loses buffered stdout | [#4](https://github.com/phosphorus-lab/vita/issues/4) |
| VN-005 | confusing error | low | both | Runtime failure location has no file name | [#5](https://github.com/phosphorus-lab/vita/issues/5) |
| VN-006 | confusing error | low | build | Compile error in an imported module is labelled with the importing file | [#6](https://github.com/phosphorus-lab/vita/issues/6) |
| VN-007 | confusing error | low | build | Unknown method on `Result` says "a method receiver must be a record" | [#7](https://github.com/phosphorus-lab/vita/issues/7) |
| VN-008 | confusing error | low | build | Missing `#stdlib::string;` import reports "type `str` has no method" | [#8](https://github.com/phosphorus-lab/vita/issues/8) |
| VN-009 | confusing error | low | build | `as` casts and `a..b` loop ranges give bare "expected ';'" / "expected '{'" | [#9](https://github.com/phosphorus-lab/vita/issues/9) |
| VN-010 | slow | medium | vitac run | Default interpreter fuel runs out after ~100-300 commands; interpreter is far slower than native | [#10](https://github.com/phosphorus-lab/vita/issues/10) |
| VN-011 | wrong result | low | native vs run | stdout/stderr interleaving differs between interpreter and native | [#11](https://github.com/phosphorus-lab/vita/issues/11) |
| VN-012 | wrong result | low | both | stdlib `HashMap` mutations leak through `$snap = map` (documented, but surprising) | not filed (documented) |
| VN-013 | confusing error | low | build | Float literal defaults to f32, so `1.0e300` is "invalid f32 literal" | [#12](https://github.com/phosphorus-lab/vita/issues/12) |
| VN-014 | confusing error | low | build | README never states the minimum Rust version; Rust 1.85 fails with 70 errors | [#13](https://github.com/phosphorus-lab/vita/issues/13) |
| VN-015 | crash | medium | both | `file::write` on a bad path terminates the program (exit 1), with no way to catch it | [#14](https://github.com/phosphorus-lab/vita/issues/14) |
| VN-016 | wrong result | medium | both | `file::write` silently overwrites a read-only file | [#15](https://github.com/phosphorus-lab/vita/issues/15) |
| VN-017 | wrong result | low | both | files created by `file::write` get mode 0600, ignoring umask | [#16](https://github.com/phosphorus-lab/vita/issues/16) |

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
- Actual: `vita: array length mismatch at 6:5`, exit 70. Whole-struct reassignment (`s = S { items = ["a", "b"] };`) works. The field seems to be pinned to the length of the first initializer. If this is intended, the docs do not say so.
- Workaround: build a new struct and assign that (vitakv's store does this).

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
- Actual: `vita: t4.vita:1:18: expected ')'` (column 18 is the comma).
- Workaround: put the fields in a struct and use `B(Pair)`.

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
- Actual: with the debug-built `vitac` (`cargo build`), depth 30 works and depth 60 fails: `vita: interpreter stack limit reached at 5:57`. With the `--release` `vitac`, 200 works and 400 fails. The limit depends on how vitac itself was built. README only says the limit "depends on the stack size and the work retained by each caller". vitakv hit it with ~30 snapshots (`find_snap` at db.vita line 107).
- Workaround: loop instead of recursing (vitakv's `db.vita` does).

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
- Actual: `Segmentation fault`, rc=139 and `start` is never printed (stdout is buffered when not a tty and not flushed on SIGSEGV). Levels 1000 and 100000 are fine. Same thing with vitakv itself: 400000 `BEGIN` lines then `DEPTH` segfaults in the old recursive `depth_of`.
- Workaround: none other than avoiding deep recursion.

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
- Actual: `vita: index out of bounds at 2:7`, rc=70. In a multi-module program like vitakv, `at 107:63` could be any module. (The same applies to `array length mismatch at 6:5`, `interpreter stack limit reached at 8:37`, etc.)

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
- Actual: `vita: main2.vita:2:10: /abs/path/lib2.vita: expected an expression`. The `2:10` is the position inside `lib2.vita`, but it is prefixed with `main2.vita`, whose line 2 is `#lib2;`. Easy to misread.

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
- Actual: `vita: c5.vita:4:17: a method receiver must be a record`. Same message for `r.unwrap_or(0)`. `Result` is an enum, not a record, and `unwrap()` works on it, so the message is misleading.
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
- Actual: `vita: c6.vita:3:10: type `str` has no method `split``.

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
- Actual: 1 -> `expected ';'` at the `as`; 2 -> `expected '{'` at the `..`; 3 -> `expected i64, got usize`. There appears to be **no way at all** to convert between integer types (usize/i32/i64): `n + x` with `usize` and `i64` is also a type error. That is a missing feature rather than a bug, but the first two messages do not say so.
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
- Actual: `vita: interpreter fuel exhausted at 53:23 (execution limit, not a language failure)`. 100 SETs pass, 300 fail (release-built vitac; fuel counts steps so the build does not matter). `--fuel 100000000000` removes the limit but then 2000 SETs + snapshot + 2000 SETs take 3.4 s (release vitac) / 13.9 s (debug vitac) vs 0.45 s native -O2 (O(n^2) store, so it is a small workload).
- Workaround: always pass `--fuel` (run_tests.sh does; `FUEL=...` overrides).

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
- Actual: interpreter: `before` / `vita: integer overflow at 5:5`. Native (stdout is a pipe/file): `vita: integer overflow at 5:5` first, then `before` (stdout is block-buffered and flushed at exit). Both rc=70. Typical libc behaviour, but it makes combined-stream diffs between the two modes fail; compare stdout and stderr separately.

### VN-012: stdlib `HashMap` mutations leak through `$snap = map`
- Category: wrong result
- Severity: low (documented: "Stack, queue, map and set updates are visible through aliases")
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both (all three modes agree)
- Found by: Croissant
- Issue: not filed — documented in the README: "Stack, queue, map and set updates are visible through aliases." Reconfirmed at this commit; docs are clear.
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
- Actual: `2`, and `snap.get("a")` is `2`. So the collections do not follow shared-binding copy-on-write. That is why vitakv's store is arrays-in-a-struct instead of `HashMap`.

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
- Actual: `vita: q2.vita:25:17: invalid f32 literal`.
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
- Actual: `error[E0658]: `let` expressions in this position are unstable` (64x) and `` `if let` guards are experimental`` (6x), then `could not compile vita-codegen`. Rust 1.100.1 (stable, installed with rustup) builds fine in about 16 s. `Cargo.toml` has `edition = "2024"` but no `rust-version`.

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
- Actual: prints `before`, then `vita: cannot create a temporary file for '/nonexistent_dir/x.db': No such file or directory` on stderr and exits with status 1. Note the exit status is 1, not 70 like other runtime failures. `planets/file/src/lib.vita` has no Result-returning write, and `file::is_dir`/`exists` cannot check write permission, so there is no reliable workaround.
- Workaround: partial only: check `file::is_dir(parent)` before writing. vitakv now does this in `persist::save` (empty path, trailing `/`, directory target, or missing parent give `ERR cannot write file`); a parent without write permission still kills the process. In vitakv this means `SAVE` to a bad path kills the server and loses all unsaved data (tests/known_bugs/save_badpath).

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
- Actual: exit 0 and `ro.txt` now holds `overwritten` (mode stays 444). `file::write` writes a temp file and renames it over the target, so only the directory's permissions matter. In vitakv, `SAVE rofile` answers `OK 1` and replaces a file the user marked read-only.

### VN-017: files created by `file::write` get mode 0600, ignoring umask
- Category: wrong result
- Severity: low
- Vita commit: b3689b58780bb8aa291dd86795dafab6b117c16d
- Mode: both
- Found by: Macaron
- Issue: https://github.com/phosphorus-lab/vita/issues/16
- Repro: with `umask 0022`, run `#stdlib::file; fn main() { file::write("new.txt", "x"); }` then `ls -l new.txt`.
- Expected: `-rw-r--r--` (0666 minus umask), like other tools.
- Actual: `-rw-------`. Probably the temp file's 0600 mode is kept after rename. A vitakv `SAVE` file cannot be read by another user or a service account.

## Missing features that are not bugs (seen while building vitakv)

- No `str` concatenation operator: `"a" + "b"` -> `Add is not defined for str`. Use `str::format("{}{}", a, b)`.
- Arrays have a fixed length and no push/append; growing means allocating `[x; n + 1]` and copying (vitakv's `store.put`).
- Enum variants carry one payload (VN-002).
- No `Result` helper methods besides `unwrap()` (VN-007).
- `file::read` terminates the program on failure (documented), so check `file::is_file` first.
