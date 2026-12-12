# Pretend COMPACT crashed after writing the snapshot but before resetting wal.log:
# records 1 and 2 (covered by the snapshot) are still in front of record 3.
cat "$CASES/fixtures/covered.log" data/wal.log > t && mv t data/wal.log
ls data
grep -c '^VKW2' data/wal.log
