# Non-UTF-8 bytes in the last record: drop it instead of stopping (VN-025).
printf "\377\376" >> data/wal-00000000000000000003
