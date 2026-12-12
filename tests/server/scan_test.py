#!/usr/bin/env python3
"""End-to-end tests for SCAN (M4, #33).

  scan_test.py --server "<cmd that starts vitakv-server>"

Paging, MATCH/PREFIX/START/END/COUNT, errors, stability while other
clients write between pages, SCAN inside a transaction, and the same keys
after kill -9. Exit 0 when everything passes.
"""
import argparse, random, sys, tempfile
from server_test import Server, Conn, check, fails

def scan_all(c, opts="", count=3, between=None):
    """Full scan; returns (keys in order, number of calls)."""
    cur, keys, calls = "0", [], 0
    while True:
        r = c.cmd(f"SCAN\t{cur}" + (f"\t{opts}" if opts else "") + f"\tCOUNT\t{count}").split("\n")[:-1]
        calls += 1
        assert r[0] == f"*{len(r) - 1}", r
        cur = r[1][1:]
        keys += [k[1:] for k in r[2:]]
        if between:
            between(calls)
        if cur == "0" or calls > 10000:
            return keys, calls

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    args = ap.parse_args()
    data = tempfile.mkdtemp(prefix="vkv-scan-")
    srv = Server(args.server, data)
    a, b = Conn(srv.port), Conn(srv.port)

    check("scan empty db", a.cmd("SCAN\t0"), "*1\n=0\n")
    names = [f"user:{i}" for i in range(12)] + ["post:1", "post:2", "z", "a b", "é"]
    for n in names:
        a.cmd(f"SET\t{n}\tv")
    a.cmd("RPUSH\tlist:1\tx"); a.cmd("SADD\tset:1\tm")
    everything = sorted(names + ["list:1", "set:1"], key=lambda s: s.encode())
    keys, calls = scan_all(a, count=3)
    check("full scan, byte order", keys, everything)
    check("full scan pages", calls, (len(everything) + 2) // 3)
    check("one big page", scan_all(a, count=1000)[0], everything)
    r = a.cmd("SCAN\t0\tCOUNT\t2").split("\n")
    check("first page", r[0:1] + r[2:4], ["*3", "=a b", "=list:1"])
    check("cursor is opaque k+hex", r[1].startswith("=k"), True)
    check("prefix", scan_all(a, "PREFIX\tuser:1")[0], ["user:1", "user:10", "user:11"])
    check("match", scan_all(a, "MATCH\t*:1*")[0], ["list:1", "post:1", "set:1", "user:1", "user:10", "user:11"])
    check("match ?", scan_all(a, "MATCH\tuser:?")[0], [f"user:{i}" for i in range(10)])
    check("range", scan_all(a, "START\tpost:\tEND\tset:")[0], ["post:1", "post:2"])
    check("range + prefix", scan_all(a, "PREFIX\tuser:\tSTART\tuser:2\tEND\tuser:4")[0], ["user:2", "user:3"])
    check("empty END = nothing", scan_all(a, "END\t")[0], [])
    check("lowercase options", scan_all(a, "prefix\tpost:")[0], ["post:1", "post:2"])
    check("match nothing", a.cmd("SCAN\t0\tMATCH\tnope*"), "*1\n=0\n")
    check("bad cursor", a.cmd("SCAN\tabc"), "ERR bad cursor\n")
    check("bad count", a.cmd("SCAN\t0\tCOUNT\t0"), "ERR COUNT must be 1..10000\n")
    check("bad count text", a.cmd("SCAN\t0\tCOUNT\tx"), "ERR COUNT must be 1..10000\n")
    u = "ERR usage: SCAN cursor [MATCH pattern] [PREFIX p] [START key] [END key] [COUNT n]\n"
    check("usage no cursor", a.cmd("SCAN"), u)
    check("usage odd", a.cmd("SCAN\t0\tCOUNT"), u)
    check("usage unknown option", a.cmd("SCAN\t0\tLIMIT\t3"), u)

    # Stability: another client adds and deletes keys between pages. Keys
    # that exist the whole time come back exactly once; nothing repeats.
    stable = [f"s:{i:03d}" for i in range(60)]
    for k in stable:
        a.cmd(f"SET\t{k}\tv")
    rnd = random.Random(7)
    def churn(call):
        for _ in range(5):
            b.cmd(f"SET\ttmp:{rnd.randrange(1000)}\tv")
            b.cmd(f"SET\ts:{rnd.randrange(60):03d}x\tv")   # new keys between stable ones
            b.cmd(f"DEL\ttmp:{rnd.randrange(1000)}")
        b.cmd(f"SET\ts:{rnd.randrange(60):03d}\tchanged")  # overwrite a stable key
    keys, _ = scan_all(a, "PREFIX\ts:", count=4, between=churn)
    check("under writes: no duplicates", len(keys), len(set(keys)))
    check("under writes: every stable key once", [k for k in keys if k in set(stable)], stable)
    check("under writes: still ordered", keys, sorted(keys, key=lambda s: s.encode()))
    # The cursor's own key deleted between pages.
    r = a.cmd("SCAN\t0\tPREFIX\ts:\tCOUNT\t1").split("\n")
    first, cur = r[2][1:], r[1][1:]
    b.cmd(f"DEL\t{first}")
    r2 = a.cmd(f"SCAN\t{cur}\tPREFIX\ts:\tCOUNT\t1").split("\n")
    check("cursor key deleted: continues after it", r2[2][1:] > first, True)

    # Inside a transaction, SCAN reads the transaction's view.
    a.cmd("BEGIN")
    a.cmd("SET\tpost:3\tmine")
    b.cmd("SET\tpost:0\ttheirs")
    check("txn scan: own write, not other's commit", scan_all(a, "PREFIX\tpost:")[0], ["post:1", "post:2", "post:3"])
    check("other client: committed only", scan_all(b, "PREFIX\tpost:")[0], ["post:0", "post:1", "post:2"])
    a.cmd("ROLLBACK")

    # kill -9: the same keys after restart.
    before = scan_all(a, count=50)[0]
    a.close(); b.close()
    srv.stop(kill=True)
    srv = Server(args.server, data)
    c = Conn(srv.port)
    check("same keys after kill -9", scan_all(c, count=7)[0], before)
    c.close()
    srv.stop()
    print(f"\n{len(fails)} failures")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
