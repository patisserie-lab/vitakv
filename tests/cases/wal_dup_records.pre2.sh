# A copy of the log appended to itself: sequence numbers go backwards.
cp data/wal.log t && cat t >> data/wal.log
