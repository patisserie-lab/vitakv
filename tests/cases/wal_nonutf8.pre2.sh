# A non-UTF-8 byte inside the last record: drop it instead of stopping (VN-025).
LC_ALL=C sed -i '6s/^\(.\{4\}\)./\1\xff/' data/wal.log
