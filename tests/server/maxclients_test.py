#!/usr/bin/env python3
"""#79: the server takes at most 1022 clients (net::poll_many's 1024 sockets
minus the listener and a replication link). Further connections get
`ERR max clients reached` and are closed; the server keeps serving, and once
clients leave, new ones are accepted again.

  maxclients_test.py --server "<cmd that starts vitakv-server>"
"""
import argparse, os, socket, sys, tempfile, time
sys.path.insert(0, os.path.dirname(__file__))
from server_test import Server, Conn, check, fails

LIMIT = 1022

def read_all(s, timeout=5):
    s.settimeout(timeout); data = b""
    try:
        while True:
            d = s.recv(4096)
            if not d: return data, True
            data += d
    except socket.timeout:
        return data, False

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--server", required=True)
    args = ap.parse_args()
    srv = Server(args.server, tempfile.mkdtemp(prefix="vkv-maxc-"))
    conns = [Conn(srv.port) for _ in range(LIMIT)]
    check("first and last of 1022 served", (conns[0].cmd("PING"), conns[-1].cmd("PING")), ("PONG\n", "PONG\n"))
    extra = [socket.create_connection(("127.0.0.1", srv.port)) for _ in range(3)]
    for k, s in enumerate(extra):
        data, closed = read_all(s)
        check(f"extra connection {k + 1} refused", (data, closed), (b"ERR max clients reached\n", True))
        s.close()
    check("existing clients still served", conns[500].cmd("SET\tk\tv"), "OK\n")
    for c in conns[:10]: c.close()
    time.sleep(0.5)
    again = [Conn(srv.port) for _ in range(10)]
    check("accepted again after clients leave", [c.cmd("GET\tk") for c in again], ["=v\n"] * 10)
    s = socket.create_connection(("127.0.0.1", srv.port))
    check("full again", read_all(s), (b"ERR max clients reached\n", True))
    for c in conns[10:] + again: c.close()
    time.sleep(0.5)
    check("all gone: new client served", Conn(srv.port).cmd("PING"), "PONG\n")
    srv.stop()
    print("FAILED: " + ", ".join(fails) if fails else "all passed")
    sys.exit(1 if fails else 0)

main()
