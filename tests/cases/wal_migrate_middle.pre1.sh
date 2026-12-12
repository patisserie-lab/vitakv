cp -r "$CASES/legacy/plain" data
sed -i '2s/^\(.\{6\}\)./\1f/' data/wal-00000000000000000002
