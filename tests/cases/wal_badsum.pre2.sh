# Same length, one payload byte changed: only the checksum can tell.
sed -i '6s/^\(.\{6\}\)./\1f/' data/wal.log
