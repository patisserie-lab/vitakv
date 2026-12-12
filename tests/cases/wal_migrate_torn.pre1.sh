cp -r "$CASES/legacy/plain" data
head -c 20 data/wal-00000000000000000003 > t && mv t data/wal-00000000000000000003
