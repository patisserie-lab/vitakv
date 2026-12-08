#!/usr/bin/env python3
"""Tiny in-memory stand-in for vitakv-server (PROTOCOL.md), for client tests
until #21 lands. One connection at a time; prints its port on stdout."""
import socket, sys

def handle(conn, db, snaps):
    f = conn.makefile("rb")
    depth = []
    def reply(*lines):
        conn.sendall(b"".join(l.encode() + b"\n" for l in lines))
    for raw in f:
        line = raw.decode().rstrip("\n").removesuffix("\r")
        if line == "":
            continue
        verb, *args = line.split("\t")
        verb = verb.upper()
        if verb == "SET" and len(args) >= 2: db[args[0]] = "\t".join(args[1:]); reply("OK")
        elif verb == "GET" and len(args) == 1: reply("=" + db[args[0]] if args[0] in db else "NIL")
        elif verb == "DEL" and len(args) == 1:
            reply("OK") if db.pop(args[0], None) is not None else reply("ERR not found")
        elif verb == "KEYS": reply("*%d" % len(db), *("=" + k for k in sorted(db)))
        elif verb == "COUNT": reply("=%d" % len(db))
        elif verb == "PING": reply("PONG")
        elif verb == "INFO": reply("*2", "=version\t2.0.0", "=keys\t%d" % len(db))
        elif verb == "SNAPSHOT": snaps.append(dict(db)); reply("=%d" % len(snaps))
        elif verb == "BEGIN": depth.append(dict(db)); reply("OK")
        elif verb == "ROLLBACK":
            if depth: db.clear(); db.update(depth.pop()); reply("OK")
            else: reply("ERR no transaction")
        elif verb == "QUIT": reply("OK"); return
        elif verb == "BYE": return  # test: close without replying
        elif verb in ("SET", "GET", "DEL"): reply("ERR usage: %s key%s" % (verb, " value" if verb == "SET" else ""))
        else: reply("ERR unknown command")

s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0)); s.listen(8)
print(s.getsockname()[1], flush=True)
db, snaps = {}, []
while True:
    c, _ = s.accept()
    try: handle(c, db, snaps)
    finally: c.close()
