# Pretend COMPACT crashed before removing its segments.
echo junk > data/wal-00000000000000000001
echo junk > data/wal-00000000000000000002
ls data
