# Torn last record: its hex body is cut short.
head -c $(( $(stat -c%s data/wal.log) - 10 )) data/wal.log > t && mv t data/wal.log
