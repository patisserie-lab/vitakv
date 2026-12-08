# Damage a record that is not the last: refuse to start.
sed -i '2s/^\(.\{6\}\)./\1f/' data/wal-00000000000000000002
