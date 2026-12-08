# Same length, one payload byte changed: only the checksum can tell.
sed -i '2s/^\(.\{6\}\)./\1f/' data/wal-00000000000000000003
