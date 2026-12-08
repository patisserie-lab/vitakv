#!/usr/bin/env python3
"""End-to-end tests for the M3 data types in vitakv-server.

  types_test.py --server "<cmd that starts vitakv-server>"

One section per type: commands and replies, `ERR wrong type`, transactions
(write-set re-run at COMMIT), and durability: kill -9 right after the
replies, restart, compare every key (type, contents, expiry); then COMPACT,
kill -9 again and compare again (the snapshot keeps types and expiry).
Exit 0 when everything passes.
"""
import argparse, sys, tempfile, time
from server_test import Server, Conn, check, fails

def read_key(c, k):
    """Type and contents of one key, as one comparable string."""
    t = c.cmd(f"TYPE\t{k}")
    reader = {"=string\n": "GET", "=list\n": "LRANGE", "=hash\n": "HGETALL", "=set\n": "SMEMBERS"}.get(t)
    if reader == "LRANGE":
        body = c.cmd(f"LRANGE\t{k}\t0\t-1")
    elif reader:
        body = c.cmd(f"{reader}\t{k}")
    else:
        body = ""
    return t + body

def has_ttl(c, k):
    r = c.cmd(f"PTTL\t{k}")
    return "ttl" if r.startswith("=") and not r.startswith("=-") else r.strip()

def dump(c, ttl=False):
    keys = sorted(c.cmd("KEYS").split("\n")[1:-1])
    out = []
    for k in keys:
        k = k[1:]
        out.append(f"{k}: {read_key(c, k)}" + (f" {has_ttl(c, k)}" if ttl else ""))
    return "\n".join(out)

def durability(name, args, srv, data, ttl=False):
    """kill -9 now, restart, compare; COMPACT, kill -9, restart, compare."""
    c = Conn(srv.port); before = dump(c, ttl); c.close()
    srv.stop(kill=True)
    srv = Server(args.server, data)
    c = Conn(srv.port)
    check(f"{name}: same after kill -9", dump(c, ttl), before)
    check(f"{name}: compact", c.cmd("COMPACT"), "OK\n")
    c.close()
    srv.stop(kill=True)
    srv = Server(args.server, data)
    c = Conn(srv.port)
    check(f"{name}: same after COMPACT + kill -9", dump(c, ttl), before)
    c.close()
    return srv

# ---- INCR / DECR (#27) --------------------------------------------------

def test_incr(args):
    data = tempfile.mkdtemp(prefix="vkv-types-incr-")
    srv = Server(args.server, data)
    a, b = Conn(srv.port), Conn(srv.port)
    check("incr new key", a.cmd("INCR\tn"), "=1\n")
    check("incr", a.cmd("INCR\tn"), "=2\n")
    check("incrby", a.cmd("INCRBY\tn\t40"), "=42\n")
    check("decr", a.cmd("DECR\tn"), "=41\n")
    check("decrby", a.cmd("DECRBY\tn\t-9"), "=50\n")
    check("get after incr", b.cmd("GET\tn"), "=50\n")
    check("type string", b.cmd("TYPE\tn"), "=string\n")
    check("type none", b.cmd("TYPE\tnope"), "=none\n")
    check("decr new key", a.cmd("DECR\tm"), "=-1\n")
    a.cmd("SET\ts\thello")
    check("incr non-integer value", a.cmd("INCR\ts"), "ERR value is not an integer\n")
    check("incr value unchanged", a.cmd("GET\ts"), "=hello\n")
    for bad in ["+1", "007", " 1", "1 ", "1.5", ""]:
        a.cmd(f"SET\tb\t{bad}")
        check(f"incr rejects value {bad!r}", a.cmd("INCR\tb"), "ERR value is not an integer\n")
    check("incrby bad arg", a.cmd("INCRBY\tn\tx"), "ERR not an integer\n")
    check("incrby +arg", a.cmd("INCRBY\tn\t+1"), "ERR not an integer\n")
    check("incr usage", a.cmd("INCR"), "ERR usage: INCR key\n")
    check("incrby usage", a.cmd("INCRBY\tn"), "ERR usage: INCRBY key n\n")
    a.cmd("SET\tbig\t9223372036854775806")
    check("incr to max", a.cmd("INCR\tbig"), "=9223372036854775807\n")
    check("incr overflow", a.cmd("INCR\tbig"), "ERR increment or decrement would overflow\n")
    check("overflow leaves value", a.cmd("GET\tbig"), "=9223372036854775807\n")
    a.cmd("SET\tsmall\t-9223372036854775807")
    check("decr to min", a.cmd("DECR\tsmall"), "=-9223372036854775808\n")
    check("decr underflow", a.cmd("DECR\tsmall"), "ERR increment or decrement would overflow\n")
    check("decrby min", a.cmd("DECRBY\tn\t-9223372036854775808"), "ERR increment or decrement would overflow\n")
    check("incrby min ok", a.cmd("INCRBY\tm\t-9223372036854775807"), "=-9223372036854775808\n")
    check("server alive after overflows", a.cmd("PING"), "PONG\n")

    # Transactions: increments are re-run at COMMIT, so both count.
    a.cmd("SET\tc\t10")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    check("txn incr A (private)", a.cmd("INCRBY\tc\t5"), "=15\n")
    check("txn incr B (private)", b.cmd("INCRBY\tc\t100"), "=110\n")
    check("txn: others see 10", Conn(srv.port).cmd("GET\tc"), "=10\n")
    a.cmd("COMMIT"); b.cmd("COMMIT")
    check("txn: both increments count", a.cmd("GET\tc"), "=115\n")
    # Nested rollback drops the inner increment only.
    a.cmd("BEGIN"); a.cmd("INCR\tc"); a.cmd("BEGIN"); a.cmd("INCRBY\tc\t1000"); a.cmd("ROLLBACK")
    check("nested: private after rollback", a.cmd("GET\tc"), "=116\n")
    a.cmd("COMMIT")
    check("nested: committed", b.cmd("GET\tc"), "=116\n")
    # An operation that fails at COMMIT: nothing applied, txn stays open.
    a.cmd("BEGIN"); a.cmd("INCR\tc"); a.cmd("INCR\tother")
    b.cmd("SET\tc\tnot-a-number")
    check("commit fails", a.cmd("COMMIT"), "ERR value is not an integer\n")
    check("commit fail: still open", a.cmd("DEPTH"), "=1\n")
    check("commit fail: nothing applied", b.cmd("GET\tother"), "NIL\n")
    check("rollback after failed commit", a.cmd("ROLLBACK"), "OK\n")
    a.close(); b.close()
    srv = durability("incr", args, srv, data)
    c = Conn(srv.port)
    check("incr after restart", c.cmd("INCR\tn"), "=51\n")
    c.close()
    srv.stop()

SECTIONS = {"incr": test_incr}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    for name, fn in SECTIONS.items():
        if not args.only or args.only == name:
            print(f"-- {name}")
            fn(args)
    print(f"\n{len(fails)} failures")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
