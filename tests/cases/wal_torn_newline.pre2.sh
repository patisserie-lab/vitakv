# Only the record's final newline is missing: never acknowledged, so dropped.
head -c $(( $(stat -c%s data/wal.log) - 1 )) data/wal.log > t && mv t data/wal.log
