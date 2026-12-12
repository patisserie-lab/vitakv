# native/: optional C helpers

vitakv is pure vita by default. `native/` holds opt-in C callbacks for things
vita's stdlib cannot do yet.

## walio: fsync for the WAL (VN-024)

`walio.c` exports `vita_text_wal_write` (temp file, fsync, rename, fsync the
directory) and `vita_text_wal_append` (O_APPEND + fsync). Both return `ok` or
`err <reason>` instead of terminating.

The on-disk layout is the same as the pure backend's (the single file
`wal.log`, see README), so a data dir written with walio opens with the pure
backend and the other way round. The difference is only how bytes reach disk:
the pure backend keeps one append handle open and calls `sync()` on it, walio
opens, appends, fsyncs and closes per record (slower, kept as an independent
implementation and for the directory fsync on create/replace). Choice: walio
did not get its own layout, because two layouts would double the recovery
tests for no gain.

Because a native build links every `c::text` symbol (VN-026), walio is chosen
at build time by swapping the `walback` planet:

    cc -O2 -shared -fPIC native/walio.c -o libwalio.so
    cp -r src build-walio && cp native/walback.vita build-walio/walback.vita
    vitac --c-lib ./libwalio.so build-walio/main.vita -o vitakv
    ./vitakv --data DIR --wal-backend=walio

The server takes the same flag; build it the same way from
`build-walio/server.vita`:

    vitac --c-lib ./libwalio.so build-walio/server.vita -o vitakv-server
    ./vitakv-server --data DIR --wal-backend=walio

A pure build of either rejects `--wal-backend=walio` with exit 2.

Tests: `WALIO=1 ./run_tests.sh` does all of that and adds
`--wal-backend=walio` to every case that uses `--data`;
`WALIO=1 tests/server/run_server_tests.sh` runs the server e2e suite with it.

Replies: `err` means the file was not changed. If the rename worked but the
directory fsync failed, walio replies `ok nosync <reason>`: the record is
there (and will be replayed), so vitakv counts it as written and prints a
warning on stderr. `tests/walio/dirsync.sh` checks this with an `LD_PRELOAD`
shim that makes directory fsync fail. Startup (`wal::open`) removes stale
`wal.log.walio-tmp` and `snapshot.walio-tmp` files left by a crash before the
rename, and the old-layout files' `*.walio-tmp` when it migrates.
