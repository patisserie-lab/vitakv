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

# ---- lists (#28) ----------------------------------------------------------

def test_lists(args):
    data = tempfile.mkdtemp(prefix="vkv-types-list-")
    srv = Server(args.server, data)
    a, b = Conn(srv.port), Conn(srv.port)
    check("rpush new", a.cmd("RPUSH\tl\ta\tb"), "=2\n")
    check("lpush", a.cmd("LPUSH\tl\tx\ty"), "=4\n")
    check("lrange all", b.cmd("LRANGE\tl\t0\t-1"), "*4\n=y\n=x\n=a\n=b\n")
    check("type list", b.cmd("TYPE\tl"), "=list\n")
    check("llen", b.cmd("LLEN\tl"), "=4\n")
    check("llen missing", b.cmd("LLEN\tnope"), "=0\n")
    check("lrange 1 2", b.cmd("LRANGE\tl\t1\t2"), "*2\n=x\n=a\n")
    check("lrange -2 -1", b.cmd("LRANGE\tl\t-2\t-1"), "*2\n=a\n=b\n")
    check("lrange -100 100", b.cmd("LRANGE\tl\t-100\t100"), "*4\n=y\n=x\n=a\n=b\n")
    check("lrange start>stop", b.cmd("LRANGE\tl\t3\t1"), "*0\n")
    check("lrange start past end", b.cmd("LRANGE\tl\t9\t20"), "*0\n")
    check("lrange stop -5", b.cmd("LRANGE\tl\t0\t-5"), "*0\n")
    check("lrange missing", b.cmd("LRANGE\tnope\t0\t-1"), "*0\n")
    check("lrange bad index", b.cmd("LRANGE\tl\t0\tx"), "ERR not an integer\n")
    check("lpop", a.cmd("LPOP\tl"), "=y\n")
    check("rpop", a.cmd("RPOP\tl"), "=b\n")
    check("after pops", b.cmd("LRANGE\tl\t0\t-1"), "*2\n=x\n=a\n")
    check("pop missing", a.cmd("LPOP\tnope"), "NIL\n")
    a.cmd("LPOP\tl"); a.cmd("LPOP\tl")
    check("empty list deleted", b.cmd("TYPE\tl"), "=none\n")
    check("empty list: LLEN 0", b.cmd("LLEN\tl"), "=0\n")
    check("values with = and OK", a.cmd("RPUSH\tw\t=x\tOK\t*3\t"), "=4\n")
    check("lrange odd values", b.cmd("LRANGE\tw\t0\t-1"), "*4\n==x\n=OK\n=*3\n=\n")
    check("lowercase verb", a.cmd("rpush\tw\tz"), "=5\n")
    check("push usage", a.cmd("LPUSH\tl"), "ERR usage: LPUSH key value [value ...]\n")
    check("pop usage", a.cmd("RPOP\tl\tx"), "ERR usage: RPOP key\n")
    check("lrange usage", a.cmd("LRANGE\tl\t0"), "ERR usage: LRANGE key start stop\n")
    # Wrong type, both ways.
    a.cmd("SET\ts\tv")
    for cmd in ["LPUSH\ts\tx", "RPUSH\ts\tx", "LPOP\ts", "RPOP\ts", "LLEN\ts", "LRANGE\ts\t0\t-1"]:
        check(f"wrong type: {cmd.split(chr(9))[0]} on string", a.cmd(cmd), "ERR wrong type\n")
    check("wrong type: string unchanged", a.cmd("GET\ts"), "=v\n")
    check("wrong type: GET on list", a.cmd("GET\tw"), "ERR wrong type\n")
    check("wrong type: INCR on list", a.cmd("INCR\tw"), "ERR wrong type\n")
    check("SET replaces a list", a.cmd("SET\tw\tplain"), "OK\n")
    check("SET replaced: type", a.cmd("TYPE\tw"), "=string\n")
    a.cmd("RPUSH\td\t1"); check("DEL a list", a.cmd("DEL\td"), "OK\n")

    # Transactions: pushes are re-run at COMMIT, so both survive.
    a.cmd("RPUSH\tq\tstart")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    check("txn: A push (private)", a.cmd("RPUSH\tq\tA"), "=2\n")
    check("txn: B push (private)", b.cmd("RPUSH\tq\tB"), "=2\n")
    check("txn: A sees own push", a.cmd("LRANGE\tq\t0\t-1"), "*2\n=start\n=A\n")
    a.cmd("COMMIT"); b.cmd("COMMIT")
    check("txn: both pushes", a.cmd("LRANGE\tq\t0\t-1"), "*3\n=start\n=A\n=B\n")
    a.cmd("BEGIN"); a.cmd("LPOP\tq"); a.cmd("BEGIN"); a.cmd("RPUSH\tq\tdrop"); a.cmd("ROLLBACK"); a.cmd("COMMIT")
    check("txn: nested rollback", b.cmd("LRANGE\tq\t0\t-1"), "*2\n=A\n=B\n")
    a.cmd("BEGIN"); a.cmd("RPUSH\tq\tC")
    b.cmd("SET\tq\tnow-a-string")
    check("txn: commit onto changed type fails", a.cmd("COMMIT"), "ERR wrong type\n")
    check("txn: still open", a.cmd("DEPTH"), "=1\n")
    a.cmd("ROLLBACK")
    check("txn: string untouched", b.cmd("GET\tq"), "=now-a-string\n")
    # A bigger list, for the WAL and snapshot.
    for i in range(30):
        a.cmd(f"RPUSH\tbig\tv{i}\tw{i}")
    a.cmd("LPOP\tbig")
    a.close(); b.close()
    srv = durability("lists", args, srv, data)
    c = Conn(srv.port)
    check("lists after restart", c.cmd("LRANGE\tbig\t0\t1"), "*2\n=w0\n=v1\n")
    check("push after restart", c.cmd("RPUSH\tbig\tend"), "=60\n")
    c.close()
    srv.stop()

# ---- hashes (#29) ---------------------------------------------------------

def test_hashes(args):
    data = tempfile.mkdtemp(prefix="vkv-types-hash-")
    srv = Server(args.server, data)
    a, b = Conn(srv.port), Conn(srv.port)
    check("hset new", a.cmd("HSET\th\tname\tada\tlang\tvita"), "=2\n")
    check("hset update + new", a.cmd("HSET\th\tname\tgrace\tyear\t1906"), "=1\n")
    check("hget", b.cmd("HGET\th\tname"), "=grace\n")
    check("hget missing field", b.cmd("HGET\th\tnope"), "NIL\n")
    check("hget missing key", b.cmd("HGET\tnope\tf"), "NIL\n")
    check("hgetall (insertion order)", b.cmd("HGETALL\th"), "*6\n=name\n=grace\n=lang\n=vita\n=year\n=1906\n")
    check("hgetall missing", b.cmd("HGETALL\tnope"), "*0\n")
    check("hlen", b.cmd("HLEN\th"), "=3\n")
    check("type hash", b.cmd("TYPE\th"), "=hash\n")
    check("field named like a value", a.cmd("HSET\th\tgrace\tx"), "=1\n")
    check("hget value-named field", b.cmd("HGET\th\tgrace"), "=x\n")
    check("hget name unchanged", b.cmd("HGET\th\tname"), "=grace\n")
    check("hdel", a.cmd("HDEL\th\tgrace\tlang\tnope"), "=2\n")
    check("hdel none", a.cmd("HDEL\th\tnope"), "=0\n")
    check("after hdel", b.cmd("HGETALL\th"), "*4\n=name\n=grace\n=year\n=1906\n")
    check("empty field and value", a.cmd("HSET\th\t\t"), "=1\n")
    check("hget empty field", b.cmd("HGET\th\t"), "=\n")
    a.cmd("HSET\tgone\tf\tv")
    check("hdel last field", a.cmd("HDEL\tgone\tf"), "=1\n")
    check("empty hash deleted", b.cmd("TYPE\tgone"), "=none\n")
    check("hset usage (odd)", a.cmd("HSET\th\tf"), "ERR usage: HSET key field value [field value ...]\n")
    check("hset usage (odd 2)", a.cmd("HSET\th\tf\tv\tg"), "ERR usage: HSET key field value [field value ...]\n")
    check("hdel usage", a.cmd("HDEL\th"), "ERR usage: HDEL key field [field ...]\n")
    check("hget usage", a.cmd("HGET\th"), "ERR usage: HGET key field\n")
    a.cmd("SET\ts\tv"); a.cmd("RPUSH\tl\tx")
    for cmd in ["HSET\ts\tf\tv", "HDEL\ts\tf", "HGET\ts\tf", "HGETALL\ts", "HLEN\ts", "HGET\tl\tf"]:
        check(f"wrong type: {cmd.split(chr(9))[0]} on {cmd.split(chr(9))[1]}", a.cmd(cmd), "ERR wrong type\n")
    for cmd in ["GET\th", "LPUSH\th\tx", "LRANGE\th\t0\t-1", "INCR\th"]:
        check(f"wrong type: {cmd.split(chr(9))[0]} on hash", a.cmd(cmd), "ERR wrong type\n")

    # Transactions: HSETs of different fields from two txns both survive.
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("HSET\tu\tfa\t1"); b.cmd("HSET\tu\tfb\t2")
    check("txn: A private", a.cmd("HGETALL\tu"), "*2\n=fa\n=1\n")
    a.cmd("COMMIT"); b.cmd("COMMIT")
    check("txn: both fields", a.cmd("HGETALL\tu"), "*4\n=fa\n=1\n=fb\n=2\n")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("HSET\tu\tfa\tA"); b.cmd("HSET\tu\tfa\tB")
    b.cmd("COMMIT"); a.cmd("COMMIT")
    check("txn: same field, last committer wins", b.cmd("HGET\tu\tfa"), "=A\n")
    a.cmd("BEGIN"); a.cmd("HDEL\tu\tfb"); a.cmd("BEGIN"); a.cmd("HSET\tu\tfc\t3"); a.cmd("ROLLBACK"); a.cmd("COMMIT")
    check("txn: nested rollback", b.cmd("HGETALL\tu"), "*2\n=fa\n=A\n")
    for i in range(25):
        a.cmd(f"HSET\tbig\tf{i}\tv{i}\tg{i}\tw{i}")
    a.cmd("HDEL\tbig\tf3")
    a.close(); b.close()
    srv = durability("hashes", args, srv, data)
    c = Conn(srv.port)
    check("hashes after restart", c.cmd("HLEN\tbig"), "=49\n")
    check("hset after restart", c.cmd("HSET\tbig\tf3\tback"), "=1\n")
    c.close()
    srv.stop()

# ---- sets (#29) -----------------------------------------------------------

def test_sets(args):
    data = tempfile.mkdtemp(prefix="vkv-types-set-")
    srv = Server(args.server, data)
    a, b = Conn(srv.port), Conn(srv.port)
    check("sadd new", a.cmd("SADD\tz\tx\ty\tx"), "=2\n")
    check("sadd some existing", a.cmd("SADD\tz\ty\tw"), "=1\n")
    check("smembers (insertion order)", b.cmd("SMEMBERS\tz"), "*3\n=x\n=y\n=w\n")
    check("smembers missing", b.cmd("SMEMBERS\tnope"), "*0\n")
    check("scard", b.cmd("SCARD\tz"), "=3\n")
    check("scard missing", b.cmd("SCARD\tnope"), "=0\n")
    check("sismember yes", b.cmd("SISMEMBER\tz\ty"), "=1\n")
    check("sismember no", b.cmd("SISMEMBER\tz\tq"), "=0\n")
    check("sismember missing key", b.cmd("SISMEMBER\tnope\tq"), "=0\n")
    check("type set", b.cmd("TYPE\tz"), "=set\n")
    check("srem", a.cmd("SREM\tz\ty\tq"), "=1\n")
    check("srem none", a.cmd("SREM\tz\tq"), "=0\n")
    check("after srem", b.cmd("SMEMBERS\tz"), "*2\n=x\n=w\n")
    check("empty member", a.cmd("SADD\tz\t"), "=1\n")
    check("sismember empty", b.cmd("SISMEMBER\tz\t"), "=1\n")
    a.cmd("SADD\tgone\tm")
    check("srem last", a.cmd("SREM\tgone\tm"), "=1\n")
    check("empty set deleted", b.cmd("TYPE\tgone"), "=none\n")
    check("sadd usage", a.cmd("SADD\tz"), "ERR usage: SADD key member [member ...]\n")
    check("sismember usage", a.cmd("SISMEMBER\tz"), "ERR usage: SISMEMBER key member\n")
    a.cmd("SET\ts\tv"); a.cmd("HSET\th\tf\tv")
    for cmd in ["SADD\ts\tm", "SREM\ts\tm", "SISMEMBER\ts\tm", "SMEMBERS\ts", "SCARD\ts", "SADD\th\tm"]:
        check(f"wrong type: {cmd.split(chr(9))[0]} on {cmd.split(chr(9))[1]}", a.cmd(cmd), "ERR wrong type\n")
    for cmd in ["GET\tz", "RPUSH\tz\tx", "HGET\tz\tx", "INCR\tz"]:
        check(f"wrong type: {cmd.split(chr(9))[0]} on set", a.cmd(cmd), "ERR wrong type\n")

    # Transactions: SADDs from two txns both survive; SREM re-runs too.
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("SADD\tt\tA"); b.cmd("SADD\tt\tB")
    a.cmd("COMMIT"); b.cmd("COMMIT")
    check("txn: both members", a.cmd("SMEMBERS\tt"), "*2\n=A\n=B\n")
    a.cmd("BEGIN"); a.cmd("SREM\tt\tA"); a.cmd("BEGIN"); a.cmd("SADD\tt\tC"); a.cmd("ROLLBACK")
    b.cmd("SADD\tt\tD")
    a.cmd("COMMIT")
    check("txn: nested rollback + other commit kept", b.cmd("SMEMBERS\tt"), "*2\n=B\n=D\n")
    for i in range(40):
        a.cmd(f"SADD\tbig\tm{i}\tm{i + 1}")
    a.cmd("SREM\tbig\tm7")
    a.close(); b.close()
    srv = durability("sets", args, srv, data)
    c = Conn(srv.port)
    check("sets after restart", c.cmd("SCARD\tbig"), "=40\n")
    check("sismember after restart", c.cmd("SISMEMBER\tbig\tm7"), "=0\n")
    c.close()
    srv.stop()

SECTIONS = {"incr": test_incr, "lists": test_lists, "hashes": test_hashes, "sets": test_sets}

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
