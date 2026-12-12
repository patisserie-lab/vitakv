# Garbage after the last good record (not even UTF-8).
printf '\377\376' >> data/wal.log
