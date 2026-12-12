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

    # Transactions (snapshot isolation): concurrent INCRs of one key are a
    # write-write conflict, so no increment is lost: the second COMMIT gets
    # ERR conflict and the client retries.
    a.cmd("SET\tc\t10")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    check("txn incr A (private)", a.cmd("INCRBY\tc\t5"), "=15\n")
    check("txn incr B (private)", b.cmd("INCRBY\tc\t100"), "=110\n")
    check("txn: others see 10", Conn(srv.port).cmd("GET\tc"), "=10\n")
    check("txn: A commits", a.cmd("COMMIT"), "OK\n")
    check("txn: B conflicts", b.cmd("COMMIT"), "ERR conflict\n")
    b.cmd("BEGIN"); b.cmd("INCRBY\tc\t100")
    check("txn: B retry commits", b.cmd("COMMIT"), "OK\n")
    check("txn: no lost increment", a.cmd("GET\tc"), "=115\n")
    # Nested rollback drops the inner increment only.
    a.cmd("BEGIN"); a.cmd("INCR\tc"); a.cmd("BEGIN"); a.cmd("INCRBY\tc\t1000"); a.cmd("ROLLBACK")
    check("nested: private after rollback", a.cmd("GET\tc"), "=116\n")
    a.cmd("COMMIT")
    check("nested: committed", b.cmd("GET\tc"), "=116\n")
    # A plain write by another client to a key the transaction writes also
    # conflicts; nothing of the transaction is applied.
    a.cmd("BEGIN"); a.cmd("INCR\tc"); a.cmd("INCR\tother")
    b.cmd("SET\tc\tnot-a-number")
    check("commit conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    check("conflict: aborted", a.cmd("DEPTH"), "=0\n")
    check("conflict: nothing applied", b.cmd("GET\tother"), "NIL\n")
    check("rollback after conflict", a.cmd("ROLLBACK"), "ERR no transaction\n")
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

    # Transactions: pushes to one list from two transactions conflict
    # (first committer wins); pushes to different lists don't.
    a.cmd("RPUSH\tq\tstart")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    check("txn: A push (private)", a.cmd("RPUSH\tq\tA"), "=2\n")
    check("txn: B push (private)", b.cmd("RPUSH\tq\tB"), "=2\n")
    check("txn: A sees own push", a.cmd("LRANGE\tq\t0\t-1"), "*2\n=start\n=A\n")
    check("txn: A commits", a.cmd("COMMIT"), "OK\n")
    check("txn: B conflicts", b.cmd("COMMIT"), "ERR conflict\n")
    check("txn: only A's push", a.cmd("LRANGE\tq\t0\t-1"), "*2\n=start\n=A\n")
    a.cmd("BEGIN"); b.cmd("BEGIN"); a.cmd("RPUSH\tq1\tx"); b.cmd("RPUSH\tq2\ty")
    check("txn: different lists A", a.cmd("COMMIT"), "OK\n")
    check("txn: different lists B", b.cmd("COMMIT"), "OK\n")
    a.cmd("BEGIN"); a.cmd("LPOP\tq"); a.cmd("BEGIN"); a.cmd("RPUSH\tq\tdrop"); a.cmd("ROLLBACK"); a.cmd("COMMIT")
    check("txn: nested rollback", b.cmd("LRANGE\tq\t0\t-1"), "*1\n=A\n")
    a.cmd("BEGIN"); a.cmd("RPUSH\tq\tC")
    b.cmd("SET\tq\tnow-a-string")
    check("txn: key changed type meanwhile: conflict", a.cmd("COMMIT"), "ERR conflict\n")
    check("txn: aborted", a.cmd("DEPTH"), "=0\n")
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

    # Transactions: conflicts are per key, so HSETs of different fields of
    # one hash from two transactions conflict too (first committer wins).
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("HSET\tu\tfa\t1"); b.cmd("HSET\tu\tfb\t2")
    check("txn: A private", a.cmd("HGETALL\tu"), "*2\n=fa\n=1\n")
    check("txn: A commits", a.cmd("COMMIT"), "OK\n")
    check("txn: B conflicts (same key)", b.cmd("COMMIT"), "ERR conflict\n")
    b.cmd("BEGIN"); b.cmd("HSET\tu\tfb\t2")
    check("txn: B retry", b.cmd("COMMIT"), "OK\n")
    check("txn: both fields after retry", a.cmd("HGETALL\tu"), "*4\n=fa\n=1\n=fb\n=2\n")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("HSET\tu\tfa\tA"); b.cmd("HSET\tu\tfa\tB")
    b.cmd("COMMIT")
    check("txn: same field, second conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    check("txn: first committer's value", b.cmd("HGET\tu\tfa"), "=B\n")
    a.cmd("BEGIN"); a.cmd("HDEL\tu\tfb"); a.cmd("BEGIN"); a.cmd("HSET\tu\tfc\t3"); a.cmd("ROLLBACK"); a.cmd("COMMIT")
    check("txn: nested rollback", b.cmd("HGETALL\tu"), "*2\n=fa\n=B\n")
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

    # Transactions: SADDs to one set from two transactions conflict.
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("SADD\tt\tA"); b.cmd("SADD\tt\tB")
    check("txn: A commits", a.cmd("COMMIT"), "OK\n")
    check("txn: B conflicts", b.cmd("COMMIT"), "ERR conflict\n")
    b.cmd("SADD\tt\tB")
    check("txn: members", a.cmd("SMEMBERS\tt"), "*2\n=A\n=B\n")
    a.cmd("BEGIN"); a.cmd("SREM\tt\tA"); a.cmd("BEGIN"); a.cmd("SADD\tt\tC"); a.cmd("ROLLBACK")
    b.cmd("SADD\tt\tD")
    check("txn: other client's write conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    check("txn: nothing of A applied", b.cmd("SMEMBERS\tt"), "*3\n=A\n=B\n=D\n")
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

# ---- TTL (#30) -------------------------------------------------------------

def pttl(c, k):
    return int(c.cmd(f"PTTL\t{k}")[1:])

def test_ttl(args):
    data = tempfile.mkdtemp(prefix="vkv-types-ttl-")
    srv = Server(args.server, data)
    a, b = Conn(srv.port), Conn(srv.port)
    a.cmd("SET\tk\tv")
    check("ttl no expiry", a.cmd("TTL\tk"), "=-1\n")
    check("pttl no expiry", a.cmd("PTTL\tk"), "=-1\n")
    check("ttl missing", a.cmd("TTL\tnope"), "=-2\n")
    check("expire", a.cmd("EXPIRE\tk\t100"), "=1\n")
    check("ttl", a.cmd("TTL\tk"), "=100\n")
    p = pttl(a, "k")
    check("pttl in range", 95000 < p <= 100000, True)
    check("expire missing", a.cmd("EXPIRE\tnope\t10"), "=0\n")
    check("persist", a.cmd("PERSIST\tk"), "=1\n")
    check("persist again", a.cmd("PERSIST\tk"), "=0\n")
    check("persist missing", a.cmd("PERSIST\tnope"), "=0\n")
    check("ttl after persist", a.cmd("TTL\tk"), "=-1\n")
    check("expire 0 deletes", a.cmd("EXPIRE\tk\t0"), "=1\n")
    check("expire 0: gone", a.cmd("GET\tk"), "NIL\n")
    a.cmd("SET\tk\tv")
    check("expire -5 deletes", a.cmd("PEXPIRE\tk\t-5"), "=1\n")
    check("negative: gone", a.cmd("TYPE\tk"), "=none\n")
    check("expire bad", a.cmd("EXPIRE\tk\tsoon"), "ERR not an integer\n")
    check("expire too far", a.cmd("SET\tk\tv") and a.cmd("EXPIRE\tk\t9223372036854775807"), "ERR invalid expire time\n")
    check("too far: unchanged", a.cmd("TTL\tk"), "=-1\n")
    check("expire usage", a.cmd("EXPIRE\tk"), "ERR usage: EXPIRE key seconds\n")
    check("pttl usage", a.cmd("PTTL"), "ERR usage: PTTL key\n")

    # Lazy expiry, every type; SET drops the expiry, INCR/pushes keep it.
    a.cmd("SET\tes\tv"); a.cmd("RPUSH\tel\tx"); a.cmd("HSET\teh\tf\tv"); a.cmd("SADD\tez\tm")
    a.cmd("SET\tkeep\t1"); a.cmd("PEXPIRE\tkeep\t300"); a.cmd("SET\tkeep\t2")
    a.cmd("SET\tcnt\t1"); a.cmd("PEXPIRE\tcnt\t300"); a.cmd("INCR\tcnt")
    a.cmd("RPUSH\tpl\ta"); a.cmd("PEXPIRE\tpl\t300"); a.cmd("RPUSH\tpl\tb")
    for k in ["es", "el", "eh", "ez"]:
        check(f"pexpire {k}", a.cmd(f"PEXPIRE\t{k}\t300"), "=1\n")
    check("before expiry: count", b.cmd("COUNT"), "=8\n")
    check("set dropped expiry", a.cmd("TTL\tkeep"), "=-1\n")
    check("incr kept expiry", 0 < pttl(a, "cnt") <= 300, True)
    check("push kept expiry", 0 < pttl(a, "pl") <= 300, True)
    time.sleep(0.6)
    for k, read in [("es", "GET\tes"), ("el", "LRANGE\tel\t0\t-1"), ("eh", "HGETALL\teh"), ("ez", "SMEMBERS\tez")]:
        check(f"expired {k}", b.cmd(read), "*0\n" if read.startswith(("L", "H", "S")) else "NIL\n")
        check(f"expired {k}: type none", b.cmd(f"TYPE\t{k}"), "=none\n")
    check("expired: count (incr/push kept the deadline)", b.cmd("COUNT"), "=2\n")
    check("expired: keys", sorted(b.cmd("KEYS").split("\n")[1:-1]), ["=k", "=keep"])
    check("expired: incr starts over", a.cmd("INCR\tcnt"), "=1\n")
    check("expired: info keys", [l for l in b.cmd("INFO").split("\n") if l.startswith("=keys")], ["=keys\t3"])

    # Transactions: the deadline is fixed when EXPIRE runs, applied at COMMIT.
    a.cmd("SET\ttx\tv")
    a.cmd("BEGIN")
    check("txn expire", a.cmd("EXPIRE\ttx\t50"), "=1\n")
    check("txn: private ttl", a.cmd("TTL\ttx"), "=50\n")
    check("txn: others see none", b.cmd("TTL\ttx"), "=-1\n")
    a.cmd("COMMIT")
    check("txn: committed ttl", b.cmd("TTL\ttx"), "=50\n")
    a.cmd("BEGIN"); a.cmd("PERSIST\ttx"); a.cmd("BEGIN"); a.cmd("EXPIRE\ttx\t1"); a.cmd("ROLLBACK"); a.cmd("COMMIT")
    check("txn: nested rollback", b.cmd("TTL\ttx"), "=-1\n")
    a.cmd("BEGIN"); a.cmd("EXPIRE\ttx\t70"); b.cmd("DEL\ttx")
    check("txn: expire on a key deleted meanwhile conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    check("txn: key stays deleted", b.cmd("TYPE\ttx"), "=none\n")

    # Durability: deadlines are absolute, so they survive a restart unchanged
    # (the clock keeps running) and keys expire while the server is down.
    a.cmd("SET\tds\tv"); a.cmd("RPUSH\tdl\tx\ty"); a.cmd("HSET\tdh\tf\tv"); a.cmd("SADD\tdz\tm\tn")
    for k in ["ds", "dl", "dh", "dz"]:
        a.cmd(f"EXPIRE\t{k}\t3600")
    a.cmd("SET\tshort\tv"); a.cmd("PEXPIRE\tshort\t1500")
    a.cmd("RPUSH\tshortl\tv"); a.cmd("PEXPIRE\tshortl\t1500")
    before = {k: pttl(a, k) for k in ["ds", "dl", "dh", "dz"]}
    a.close(); b.close()
    srv.stop(kill=True)
    srv = Server(args.server, data)
    c = Conn(srv.port)
    for k, p in before.items():
        q = pttl(c, k)
        check(f"ttl survives kill -9: {k}", p - 10000 < q <= p, True)
    check("types survive with ttl", c.cmd("LRANGE\tdl\t0\t-1"), "*2\n=x\n=y\n")
    c.cmd("COMPACT")
    c.close()
    srv.stop(kill=True)
    time.sleep(1.6)
    srv = Server(args.server, data)
    c = Conn(srv.port)
    check("short expired while down", c.cmd("GET\tshort"), "NIL\n")
    check("short list expired while down", c.cmd("TYPE\tshortl"), "=none\n")
    for k, p in before.items():
        q = pttl(c, k)
        check(f"ttl survives COMPACT + kill -9: {k}", p - 15000 < q <= p, True)
    check("set in snapshot kept", c.cmd("SMEMBERS\tdz"), "*2\n=m\n=n\n")
    c.close()
    srv = durability("ttl", args, srv, data, ttl=True)
    srv.stop()

SECTIONS = {"incr": test_incr, "lists": test_lists, "hashes": test_hashes, "sets": test_sets, "ttl": test_ttl}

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
