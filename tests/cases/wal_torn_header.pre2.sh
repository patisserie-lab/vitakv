# Torn inside the header line of the last record.
head -c $(( $(head -n 4 data/wal.log | wc -c) + 8 )) data/wal.log > t && mv t data/wal.log
