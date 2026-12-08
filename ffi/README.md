# ffi/walio: optional durable append (not the default)

Vita's `file` planet has no append and no fsync (VITA_NOTES VN-024), so a WAL
written with `file::write` survives `kill -9` but not power loss.
`walio.c` exports one `c::text` callback:

    c::text("wal_append", "<path>\t<bytes>")  ->  "ok" | "err <reason>"

It opens `<path>` with `O_APPEND|O_CREAT` (mode 0644), writes all bytes,
calls `fsync`, and closes. Errors come back as text, so a bad path does not
terminate the program (unlike VN-015).

Build and pass the library in BOTH modes:

    cc -O2 -shared -fPIC ffi/walio.c -o libwalio.so
    vitac run prog.vita --c-lib ./libwalio.so
    vitac prog.vita --c-lib ./libwalio.so -o prog

`./ffi/test_walio.sh` checks both modes give the same replies and WAL bytes.
Opens and fsyncs on every call: simple, not fast.
