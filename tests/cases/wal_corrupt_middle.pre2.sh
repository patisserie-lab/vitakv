# Damage a record that is not the last: refuse to start.
sed -i '4s/^\(.\{6\}\)./\1f/' data/wal.log
