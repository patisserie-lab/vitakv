# A non-UTF-8 byte in a record that is not the last: refuse to start.
LC_ALL=C sed -i '4s/^\(.\{4\}\)./\1\xff/' data/wal.log
