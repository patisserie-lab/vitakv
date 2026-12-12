#!/usr/bin/env python3
"""End-to-end tests for snapshot isolation (M4, #34).

  isolation_test.py --server "<cmd that starts vitakv-server>"

Each anomaly is checked with real overlapping clients: dirty read,
non-repeatable read, phantoms (KEYS/SCAN), lost update (prevented with
ERR conflict), write skew (allowed under snapshot isolation; checked so
the documented behaviour can't change silently), plus conflict rules and
recovery after kill -9. Exit 0 when everything passes.
"""
import argparse, sys, tempfile, time
from server_test import Server, Conn, check, fails

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    args = ap.parse_args()
    data = tempfile.mkdtemp(prefix="vkv-iso-")
    srv = Server(args.server, data)
    a, b, c = Conn(srv.port), Conn(srv.port), Conn(srv.port)

    # Dirty read: never see another transaction's uncommitted write.
    a.cmd("SET\tx\t1")
    a.cmd("BEGIN"); a.cmd("SET\tx\tdirty")
    check("dirty read: plain read", b.cmd("GET\tx"), "=1\n")
    b.cmd("BEGIN")
    check("dirty read: in a transaction", b.cmd("GET\tx"), "=1\n")
    a.cmd("ROLLBACK"); b.cmd("COMMIT")
    check("dirty read: after rollback", b.cmd("GET\tx"), "=1\n")

    # Non-repeatable read: a transaction keeps reading its BEGIN snapshot.
    b.cmd("BEGIN")
    check("repeatable: first read", b.cmd("GET\tx"), "=1\n")
    a.cmd("SET\tx\t2")
    a.cmd("BEGIN"); a.cmd("SET\tx\t3"); a.cmd("COMMIT")
    check("repeatable: second read", b.cmd("GET\tx"), "=1\n")
    check("repeatable: read-only commit never conflicts", b.cmd("COMMIT"), "OK\n")
    check("repeatable: new value after commit", b.cmd("GET\tx"), "=3\n")

    # Phantoms: KEYS, COUNT and SCAN in a transaction don't change either.
    a.cmd("SET\tp:1\tv")
    b.cmd("BEGIN")
    keys1, count1, scan1 = b.cmd("KEYS"), b.cmd("COUNT"), b.cmd("SCAN\t0\tPREFIX\tp:")
    a.cmd("SET\tp:2\tv"); a.cmd("DEL\tp:1")
    check("phantom: KEYS", b.cmd("KEYS"), keys1)
    check("phantom: COUNT", b.cmd("COUNT"), count1)
    check("phantom: SCAN", b.cmd("SCAN\t0\tPREFIX\tp:"), scan1)
    check("phantom: TYPE of deleted key", b.cmd("TYPE\tp:1"), "=string\n")
    b.cmd("ROLLBACK")

    # Lost update: read-modify-write in two transactions; the second
    # COMMIT gets ERR conflict, so neither update is silently lost.
    a.cmd("SET\tbal\t100")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    va = int(a.cmd("GET\tbal")[1:]); vb = int(b.cmd("GET\tbal")[1:])
    a.cmd(f"SET\tbal\t{va + 10}"); b.cmd(f"SET\tbal\t{vb + 20}")
    check("lost update: first commit", a.cmd("COMMIT"), "OK\n")
    check("lost update: second conflicts", b.cmd("COMMIT"), "ERR conflict\n")
    check("lost update: aborted", b.cmd("DEPTH"), "=0\n")
    b.cmd("BEGIN"); vb = int(b.cmd("GET\tbal")[1:]); b.cmd(f"SET\tbal\t{vb + 20}")
    check("lost update: retry commits", b.cmd("COMMIT"), "OK\n")
    check("lost update: both applied", c.cmd("GET\tbal"), "=130\n")
    # Same with INCR (re-run at commit) and three clients.
    for x in (a, b, c):
        x.cmd("BEGIN"); x.cmd("INCR\tn")
    results = [x.cmd("COMMIT") for x in (b, c, a)]
    check("three-way: first committer wins", results, ["OK\n", "ERR conflict\n", "ERR conflict\n"])
    check("three-way: one increment", a.cmd("GET\tn"), "=1\n")

    # Write skew: allowed under snapshot isolation (no read-set tracking).
    # Two on-call doctors; each checks the other is on call, then leaves.
    a.cmd("SET\tdoc:alice\ton"); a.cmd("SET\tdoc:bob\ton")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    check("write skew: A sees bob on", a.cmd("GET\tdoc:bob"), "=on\n")
    check("write skew: B sees alice on", b.cmd("GET\tdoc:alice"), "=on\n")
    a.cmd("SET\tdoc:alice\toff"); b.cmd("SET\tdoc:bob\toff")
    check("write skew: A commits", a.cmd("COMMIT"), "OK\n")
    check("write skew: B commits too (allowed)", b.cmd("COMMIT"), "OK\n")
    check("write skew: nobody on call", [c.cmd("GET\tdoc:alice"), c.cmd("GET\tdoc:bob")], ["=off\n", "=off\n"])
    # The documented fix: also write the key you read (here, a guard key).
    a.cmd("SET\tdoc:alice\ton"); a.cmd("SET\tdoc:bob\ton")
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("SET\tdoc:alice\toff"); a.cmd("INCR\toncall:guard")
    b.cmd("SET\tdoc:bob\toff"); b.cmd("INCR\toncall:guard")
    check("write skew fix: A commits", a.cmd("COMMIT"), "OK\n")
    check("write skew fix: B conflicts", b.cmd("COMMIT"), "ERR conflict\n")

    # Conflict rules.
    a.cmd("SET\tw\t1")
    b.cmd("BEGIN"); b.cmd("SET\tw\t2"); b.cmd("COMMIT")   # committed before A's BEGIN
    a.cmd("BEGIN"); a.cmd("SET\tw\t3")
    check("write before BEGIN: no conflict", a.cmd("COMMIT"), "OK\n")
    a.cmd("BEGIN"); a.cmd("SET\tw\t4"); b.cmd("DEL\tw")
    check("DEL by another client conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    a.cmd("BEGIN"); a.cmd("DEL\tgone1"); a.cmd("SET\tgone1\tx") ; b.cmd("SET\tgone1\ty")
    check("key created by another client conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    a.cmd("BEGIN"); a.cmd("SET\tmine\t1"); b.cmd("SET\tother\t1")
    check("disjoint keys: no conflict", a.cmd("COMMIT"), "OK\n")
    a.cmd("BEGIN"); a.cmd("SET\tro\t1"); a.cmd("GET\tw"); b.cmd("SET\tw\tread-only-for-A")
    check("read key changed: no conflict (reads aren't tracked)", a.cmd("COMMIT"), "OK\n")
    a.cmd("BEGIN"); a.cmd("BEGIN"); a.cmd("SET\tnest\t1"); a.cmd("COMMIT")
    b.cmd("SET\tnest\t2")
    check("nested: inner COMMIT doesn't check", a.cmd("DEPTH"), "=1\n")
    check("nested: outer COMMIT conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    check("nested: all levels aborted", a.cmd("DEPTH"), "=0\n")
    check("nested: nothing applied", c.cmd("GET\tnest"), "=2\n")
    a.cmd("BEGIN"); a.cmd("SET\tt1\tv"); a.cmd("BEGIN"); a.cmd("SET\tw\tinner"); a.cmd("ROLLBACK")
    b.cmd("SET\tw\tother")
    check("rolled-back inner write is not in the write-set", a.cmd("COMMIT"), "OK\n")
    check("expiry: EXPIRE is a write", (a.cmd("BEGIN"), a.cmd("EXPIRE\tmine\t100"), b.cmd("SET\tmine\t9"), a.cmd("COMMIT"))[3], "ERR conflict\n")
    # Whole-store replacements.
    check("snapshot", c.cmd("SNAPSHOT"), "=1\n")
    a.cmd("BEGIN"); a.cmd("RESTORE\t1"); b.cmd("SET\tunrelated\t1")
    check("RESTORE in txn conflicts with any commit", a.cmd("COMMIT"), "ERR conflict\n")
    a.cmd("BEGIN"); a.cmd("SET\tanything\t1"); b.cmd("RESTORE\t1")
    check("RESTORE outside txn conflicts with every writer", a.cmd("COMMIT"), "ERR conflict\n")
    a.cmd("BEGIN"); a.cmd("RESTORE\t1")
    check("RESTORE in txn, nothing else: commits", a.cmd("COMMIT"), "OK\n")

    # SNAPSHOT inside a transaction = the committed state it reads from.
    a.cmd("SET\tsx\told")
    b.cmd("BEGIN"); b.cmd("SET\tsx\tmine")
    a.cmd("SET\tsx\tnew")
    sid = b.cmd("SNAPSHOT")[1:-1]
    check("snapshot in txn: BEGIN-time committed value", c.cmd(f"SGET\t{sid}\tsx"), "=old\n")
    b.cmd("ROLLBACK")

    # Expiry inside a transaction: reads use the BEGIN-time view.
    # A key that was alive at BEGIN stays visible (with a stable TTL) until
    # the transaction ends, although other clients already see it expired.
    a.cmd("SET\tex1\tv"); a.cmd("PEXPIRE\tex1\t300")
    a.cmd("BEGIN")
    check("expiry: alive at BEGIN", a.cmd("GET\tex1"), "=v\n")
    pttl1 = int(a.cmd("PTTL\tex1")[1:])
    time.sleep(0.5)
    check("expiry: other client sees it expired", b.cmd("GET\tex1"), "NIL\n")
    check("expiry: still visible in the txn", a.cmd("GET\tex1"), "=v\n")
    check("expiry: still listed in the txn", "ex1" in a.cmd("KEYS"), True)
    check("expiry: TTL is relative to BEGIN", abs(int(a.cmd("PTTL\tex1")[1:]) - pttl1) < 100, True)
    check("expiry: read-only commit", a.cmd("COMMIT"), "OK\n")
    check("expiry: gone after the txn", a.cmd("GET\tex1"), "NIL\n")
    # A key that expired before BEGIN is invisible from the start.
    a.cmd("SET\tex2\tv"); a.cmd("PEXPIRE\tex2\t100"); time.sleep(0.3)
    a.cmd("BEGIN"); check("expiry: dead before BEGIN", a.cmd("GET\tex2"), "NIL\n"); a.cmd("ROLLBACK")
    # Writing a key that expired after BEGIN is a conflict (the txn read it alive).
    a.cmd("SET\tex3\t5"); a.cmd("PEXPIRE\tex3\t300")
    a.cmd("BEGIN"); check("expiry: INCR on live key", a.cmd("INCR\tex3"), "=6\n")
    time.sleep(0.5)
    check("expiry: write to a key that expired meanwhile conflicts", a.cmd("COMMIT"), "ERR conflict\n")
    check("expiry: nothing applied", c.cmd("GET\tex3"), "NIL\n")
    a.cmd("BEGIN"); a.cmd("INCR\tex3")
    check("expiry: retry commits", a.cmd("COMMIT"), "OK\n")
    check("expiry: retry result", c.cmd("GET\tex3"), "=1\n")
    # Other writes of the same txn don't conflict with an unrelated expiry.
    a.cmd("SET\tex4\tv"); a.cmd("PEXPIRE\tex4\t300")
    a.cmd("BEGIN"); a.cmd("SET\tex5\tmine"); time.sleep(0.5)
    check("expiry: unrelated key expired, no conflict", a.cmd("COMMIT"), "OK\n")
    # EXPIRE inside a txn still fixes its deadline when it runs.
    a.cmd("SET\tex6\tv")
    a.cmd("BEGIN"); a.cmd("PEXPIRE\tex6\t300")
    check("expiry: own EXPIRE visible", int(a.cmd("PTTL\tex6")[1:]) > 0, True)
    check("expiry: EXPIRE commits", a.cmd("COMMIT"), "OK\n")
    time.sleep(0.5)
    check("expiry: deadline held", c.cmd("GET\tex6"), "NIL\n")
    # A snapshot taken inside a txn is the BEGIN-time state, expiring keys included.
    a.cmd("SET\tex7\tv"); a.cmd("PEXPIRE\tex7\t300")
    b.cmd("BEGIN"); time.sleep(0.5)
    sid = b.cmd("SNAPSHOT")[1:-1]
    check("expiry: snapshot in txn, read in the txn", b.cmd(f"SGET\t{sid}\tex7"), "=v\n")
    check("expiry: snapshot read outside, key expired by now", c.cmd(f"SGET\t{sid}\tex7"), "NIL\n")
    b.cmd("ROLLBACK")

    # kill -9: committed transactions survive, aborted ones leave no trace.
    a.cmd("BEGIN"); b.cmd("BEGIN")
    a.cmd("SET\tdur\tA"); a.cmd("RPUSH\tdurl\tA"); b.cmd("SET\tdur\tB"); b.cmd("SADD\tdurs\tB")
    check("kill9: A commits", a.cmd("COMMIT"), "OK\n")
    check("kill9: B conflicts", b.cmd("COMMIT"), "ERR conflict\n")
    a.cmd("BEGIN"); a.cmd("SET\tpending\tx")   # open when the server dies
    before = c.cmd("KEYS")
    for x in (a, b, c):
        x.close()
    srv.stop(kill=True)
    srv = Server(args.server, data)
    d = Conn(srv.port)
    check("kill9: same keys", d.cmd("KEYS"), before)
    check("kill9: winner's write", d.cmd("GET\tdur"), "=A\n")
    check("kill9: winner's list", d.cmd("LRANGE\tdurl\t0\t-1"), "*1\n=A\n")
    check("kill9: loser's set absent", d.cmd("TYPE\tdurs"), "=none\n")
    check("kill9: open txn absent", d.cmd("GET\tpending"), "NIL\n")
    # Conflict detection works after a restart too.
    e = Conn(srv.port)
    d.cmd("BEGIN"); e.cmd("BEGIN"); d.cmd("INCR\tdur2"); e.cmd("INCR\tdur2")
    check("after restart: first commit", d.cmd("COMMIT"), "OK\n")
    check("after restart: conflict", e.cmd("COMMIT"), "ERR conflict\n")
    d.close(); e.close()
    srv.stop()
    print(f"\n{len(fails)} failures")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
