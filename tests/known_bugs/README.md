# Known bugs (not run by run_tests.sh)

Each NAME.in / NAME.out pair shows the behaviour we WANT. Today vitakv fails
these, so they live outside tests/cases to keep CI green. When a fix lands,
move the pair into tests/cases/.

(none right now: save_badpath and save_empty moved to tests/cases/ once persist::save
started rejecting bad paths up front.)

Run one by hand:
  VITAC=... ; cd $(mktemp -d) && $VITAC run /path/to/src/main.vita < tests/known_bugs/save_badpath.in
