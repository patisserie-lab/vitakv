# Known bugs (not run by run_tests.sh)

Each NAME.in / NAME.out pair shows the behaviour we WANT. Today vitakv fails
these, so they live outside tests/cases to keep CI green. When a fix lands,
move the pair into tests/cases/.

- save_badpath: `SAVE /nonexistent_dir/x.db` kills the whole process (exit 1,
  stderr `vita: cannot create a temporary file ...`) and every unsaved key is
  lost. Cause: `file::write` has no fallible form (VITA_NOTES VN-015) and
  `persist::save` always returns Ok. Wanted: `ERR cannot write file`, store unchanged.
- save_empty: `SAVE` with no path also exits 1 (`vita: cannot replace ''`).
  Wanted: `ERR usage: SAVE path`.

Run one by hand:
  VITAC=... ; cd $(mktemp -d) && $VITAC run /path/to/src/main.vita < tests/known_bugs/save_badpath.in
