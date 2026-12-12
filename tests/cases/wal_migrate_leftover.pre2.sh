# Pretend the migration crashed after writing wal.log but before removing the old files.
cp "$CASES/legacy/plain"/wal-* data/
ls data
