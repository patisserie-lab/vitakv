# Non-UTF-8 bytes in a record that is not the last: refuse to start.
printf "\377" >> data/wal-00000000000000000002
