#!/usr/bin/env python3
"""Isolation fuzzer for vitakv-server (M4 snapshot isolation, #35).

Part 1, model rounds. Each round starts a fresh server (--port 0 --data DIR)
and C clients (2..5) plus an admin connection that never opens a
transaction. A seeded script mixes, on a small key space so transactions
overlap a lot:
  * lock-step steps: one client sends one command and waits for the reply.
    The server handles requests one at a time, so the order is exact and
    every reply must equal tests/fuzz/proto_model.py, which implements the
    PROTOCOL.md rules: reads see the BEGIN snapshot plus own writes, the
    outermost COMMIT gets ERR conflict iff a key it wrote (any key after
    RESTORE/LOAD) was committed by someone else after its BEGIN (plain
    writes and expiry count), first committer wins, read-only transactions
    always commit, a failing re-run write makes COMMIT return that error
    and keeps the transaction open;
  * bursts: 2..3 clients send 1..2 commands each at the same time. The
    order the server picked is unknown, so the checker tries every
    interleaving that keeps each client's order and keeps the model states
    that explain all replies (a history check). No state left = failure;
  * disconnects with a transaction open (rolled back), BEGIN nesting,
    every type, long EXPIRE/PERSIST, SCAN/KEYS/COUNT phantoms, RESTORE/LOAD
    (whole-store conflicts) and, in some rounds, a key that expires (400 ms)
    while another client's transaction that read it is open (#72).
If the history check reaches its 2048-state cap, the round is reported as
SKIP (inconclusive, not a failure) with the seed and a reproduce command.
At the end the store is compared with the model, the server is killed with
-9, and the recovered store must equal the model's committed state.

Part 2, real concurrency (threads, one socket each, no lock-step):
  * lost update: N clients run read-modify-write transactions
    (GET n; SET n v+1; COMMIT; retry on ERR conflict) plus plain INCRs from
    one more client; the final value must be exact;
  * bank: transfers between accounts in transactions while a reader runs
    read-only transactions over all accounts; every reader snapshot and the
    final state must keep the total (no partial transaction visible);
  * write skew: two "doctors" each go off call if the other is on call.
    Without a guard both may commit (SI allows it; counted, not failed);
    with the documented guard key (INCR) at least one must stay on call.
Per-client reply latency is recorded; the max wait is printed and
MAX_WAIT_MS=N turns a longer wait into a failure (server fairness).

  proto_isolation.py --server "CMD" [--rounds 10] [--seed S] [--steps 300]
       [--only-round N] [--artifacts DIR] [--max-wait-ms N] [--conc-scale K]
Usually via tests/fuzz/run_isolation_fuzz.sh (env VITAC MODE OPT ITERATIONS SEED).
"""
import argparse, copy, os, random, shutil, socket, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proto_model import Conn, Model, dump_store
from proto_fuzz import Server, Client, dump_server, commits

T = "\t".join
STR, INTK = ["a", "b"], ["n", "m"]
LIST, HASH, SETK = ["l"], ["h"], ["s"]
KEYS = STR + INTK + LIST + HASH + SETK + ["🙂"]
ELEMS = ["x", "y", "z", "1", "ค่า"]
MAXW = {"value": 0.0, "who": ""}


def gen_line(r, depth, snaps_ok, files):
    """One random command for a client (depth: the generator's guess)."""
    w = {"GET": 8, "SET": 10, "INCR": 8, "INCRBY": 3, "DEL": 4, "TYPE": 2,
         "LPUSH": 4, "RPOP": 3, "LRANGE": 3, "HSET": 4, "HDEL": 2, "HGET": 3, "HGETALL": 2,
         "SADD": 4, "SREM": 2, "SMEMBERS": 2, "SISMEMBER": 2, "EXPIRE": 2, "PERSIST": 2, "TTL": 2,
         "KEYS": 2, "COUNT": 1, "SCAN": 2, "DEPTH": 1,
         "BEGIN": 9 if depth == 0 else 2, "COMMIT": 9 if depth else 1, "ROLLBACK": 3 if depth else 0,
         "SNAPSHOT": 2 if snaps_ok else 0, "SGET": 1 if snaps_ok else 0, "RESTORE": 1 if snaps_ok else 0,
         "SAVE": 1 if snaps_ok else 0, "LOAD": 1 if snaps_ok else 0}
    c = r.choices(list(w), list(w.values()))[0]
    home = {"GET": STR + INTK, "SET": STR + INTK, "INCR": INTK, "INCRBY": INTK, "LPUSH": LIST, "RPOP": LIST,
            "LRANGE": LIST, "HSET": HASH, "HDEL": HASH, "HGET": HASH, "HGETALL": HASH, "SADD": SETK,
            "SREM": SETK, "SMEMBERS": SETK, "SISMEMBER": SETK}.get(c, KEYS)
    k = r.choice(home) if r.random() < 0.9 else r.choice(KEYS)
    if c == "SET":
        return T(["SET", k, r.choice(["1", "2", "10", "v", "w", ""])])
    if c in ("GET", "INCR", "DEL", "TYPE", "RPOP", "HGETALL", "SMEMBERS", "PERSIST", "TTL"):
        return T([c, k])
    if c == "INCRBY":
        return T([c, k, r.choice(["2", "-1", "100"])])
    if c in ("LPUSH", "SADD", "SREM", "HDEL"):
        return T([c, k] + r.sample(ELEMS, r.randint(1, 2)))
    if c == "LRANGE":
        return T([c, k, "0", "-1"])
    if c == "HSET":
        return T([c, k, r.choice(ELEMS), r.choice(ELEMS)])
    if c in ("HGET", "SISMEMBER"):
        return T([c, k, r.choice(ELEMS)])
    if c == "EXPIRE":
        return T([c, k, r.choice(["3600", "7200", "0"])])
    if c == "SCAN":
        return T(["SCAN", "0", "COUNT", r.choice(["2", "100"])] + r.choice([[], ["PREFIX", r.choice("abnms")]]))
    if c == "SGET":
        return T(["SGET", r.choice(["1", "2", "3"]), r.choice(STR + INTK)])
    if c == "RESTORE":
        return T(["RESTORE", r.choice(["1", "2"])])
    if c == "SAVE":
        return T(["SAVE", os.path.join(files, "iso1")])
    if c == "LOAD":
        return T(["LOAD", os.path.join(files, r.choice(["iso1", "iso1", "nofile"]))])
    return c


def gen_round(r, nclients, steps, expiry, files):
    """Script: list of ("one", cid, line) | ("burst", [(cid, [lines])]) |
    ("sleep", ms) | ("reconnect", cid). Client nclients is the admin."""
    depth = [0] * nclients
    out = []

    def line(cid):
        x = gen_line(r, depth[cid], not expiry, files)
        v = x.split("\t", 1)[0]
        if v == "BEGIN":
            depth[cid] += 1
        elif v in ("COMMIT", "ROLLBACK"):
            depth[cid] = max(0, depth[cid] - 1)
        return x

    admin = nclients
    for _ in range(steps):
        kind = r.choices(["one", "burst", "admin", "reconnect", "expiry"],
                         [60, 25, 8, 2, 1 if expiry else 0])[0]
        if kind == "one":
            cid = r.randrange(nclients)
            out.append(("one", cid, line(cid)))
        elif kind == "burst":
            who = r.sample(range(nclients), r.randint(2, min(3, nclients)))
            out.append(("burst", [(cid, [line(cid) for _ in range(r.randint(1, 2))]) for cid in who]))
        elif kind == "admin":
            x = gen_line(r, 0, not expiry, files)
            if x.split("\t")[0] not in ("BEGIN", "COMMIT", "ROLLBACK"):
                out.append(("one", admin, x))
        elif kind == "reconnect":
            cid = r.randrange(nclients)
            out.append(("reconnect", cid))
            depth[cid] = 0
        else:
            # #72: B reads (and maybe writes) a key that expires while B's
            # transaction is open. Nothing else runs until the sleep ends.
            b = r.randrange(nclients)
            out.append(("one", admin, T(["SET", "ek", r.choice(["5", "v"])])))
            out.append(("one", admin, T(["PEXPIRE", "ek", "400"])))
            out.append(("one", b, "BEGIN"))
            depth[b] += 1
            out.append(("one", b, T(["GET", "ek"])))
            act = r.choice([T(["INCR", "ek"]), T(["SET", "ek", "mine"]), T(["SET", "a", "other"]), None])
            if act:
                out.append(("one", b, act))
            out.append(("sleep", 700))
            out.append(("one", b, T(["GET", "ek"])))
            out.append(("one", b, "COMMIT"))
            depth[b] = max(0, depth[b] - 1)
    return out


UNORDERED = ("KEYS", "HGETALL", "SMEMBERS")


def canon(st):
    """Store text that ignores insertion order (key order, hash field order,
    set member order). Interleavings that only differ in that order are
    merged; the exact order is checked by the one-connection fuzzer (#31)."""
    out = []
    for k in sorted(st):
        e = st[k]
        if e.kind == "hash":
            v = repr(sorted(map(tuple, e.val)))
        elif e.kind == "set":
            v = repr(sorted(e.val))
        else:
            v = repr(e.val)
        out.append(f"{k}\t{e.kind}\t{'ttl' if e.exp else '-'}\t{v}")
    return "\n".join(out)


def canon_server(c):
    keys = sorted(x[1:] for x in c.cmd("KEYS").split("\n")[1:-1])
    out = []
    for k in keys:
        t = c.cmd(f"TYPE\t{k}").strip()[1:]
        if t == "string":
            v = repr(c.cmd(f"GET\t{k}")[1:-1])
        else:
            items = [x[1:] for x in c.cmd({"list": f"LRANGE\t{k}\t0\t-1", "hash": f"HGETALL\t{k}",
                                           "set": f"SMEMBERS\t{k}"}[t]).split("\n")[1:-1]]
            if t == "hash":
                v = repr(sorted(zip(items[0::2], items[1::2])))
            elif t == "set":
                v = repr(sorted(items))
            else:
                v = repr(items)
        ttl = "-" if c.cmd(f"PTTL\t{k}") == "=-1\n" else "ttl"
        out.append(f"{k}\t{t}\t{ttl}\t{v}")
    return "\n".join(out)


def same_reply(line, want, got):
    """want.matches(got), ignoring element order for KEYS/HGETALL/SMEMBERS."""
    if want.matches(got):
        return True
    verb = line.split("\t", 1)[0].upper()
    if verb not in UNORDERED or not got.startswith("*"):
        return False
    wl, gl = want.text().split("\n")[:-1], got.split("\n")[:-1]
    if len(wl) != len(gl) or wl[:1] != gl[:1]:
        return False
    if verb == "HGETALL":
        return sorted(zip(wl[1::2], wl[2::2])) == sorted(zip(gl[1::2], gl[2::2]))
    return sorted(wl[1:]) == sorted(gl[1:])


def sig(m):
    """Comparable state of a model, for merging candidates that behave the
    same from now on. Commit sequence numbers only matter relative to the
    open transactions' BEGINs, so they are reduced to "after which BEGINs"."""
    begins = sorted({c.begin_seq for c in m.conns.values() if c.depth})

    def rel(q):
        return sum(q > b for b in begins)
    parts = [canon(m.committed), repr(sorted((k, rel(q)) for k, q in m.mod.items() if rel(q))),
             str(rel(m.all_seq)), str(m.next_id), repr(sorted((p, canon(st)) for p, st in m.files.items())),
             repr(sorted((i, canon(st)) for i, st in m.snaps.items()))]
    for cid in sorted(m.conns):
        c = m.conns[cid]
        parts.append(f"{cid}:{c.depth}:{rel(c.begin_seq) if c.depth else '-'}:{c.ops!r}:{c.marks}:"
                     f"{canon(c.view) if c.view is not None else '-'}:"
                     f"{[canon(f) for f in c.frames]}:"
                     f"{canon(c.base) if c.depth and c.base is not None else '-'}")
    return "\n".join(parts)


LAST_WANT = []


def explain(cands, reqs, replies, now, cap=2048):
    """Models that explain a burst. reqs: {cid: [line]}, replies: {cid: [reply]}."""
    if len(reqs) == 1:
        # One client: no interleaving to guess, run in place (no copies).
        (cid, lines), = reqs.items()
        if len(lines) == 1:
            keep = []
            LAST_WANT.clear()
            for m in cands:
                w = m.exec(m.conns[cid], lines[0], now)
                LAST_WANT.append({cid: [w.text() if w is not None else "<no reply>"]})
                if w is not None and same_reply(lines[0], w, replies[cid][0]):
                    keep.append(m)
            return keep
    out = {}

    def dfs(m, pos):
        if len(out) >= cap:
            return
        done = True
        for cid, lines in reqs.items():
            i = pos[cid]
            if i < len(lines):
                done = False
                m2 = m.fork()
                w = m2.exec(m2.conns[cid], lines[i], now)
                if w is not None and same_reply(lines[i], w, replies[cid][i]):
                    p2 = dict(pos); p2[cid] = i + 1
                    dfs(m2, p2)
        if done:
            out.setdefault(sig(m), m)

    for m in cands:
        dfs(m, {cid: 0 for cid in reqs})
    return list(out.values())


def timed(cl, cid, text=None):
    t0 = time.time()
    if text is not None:
        cl.send(text)
    try:
        got = cl.reply()
    except socket.timeout:
        got = "<timeout: no reply>"
    note_wait(f"model client {cid}", time.time() - t0)
    return got


def note_wait(who, dt):
    if dt > MAXW["value"]:
        MAXW["value"], MAXW["who"] = dt, who


def run_round(args, seed, rnd, work):
    r = random.Random(f"{seed}:iso:{rnd}")
    n = r.randint(2, 5)
    expiry = rnd % 3 == 0
    data, files = os.path.join(work, "data"), os.path.join(work, "files")
    os.makedirs(files, exist_ok=True)
    script = gen_round(r, n, args.steps, expiry, files)
    with open(os.path.join(work, "script.txt"), "w") as fh:
        for st in script:
            fh.write(repr(st) + "\n")
    srv = Server(args.server, data, os.path.join(work, "server.log"))
    m = Model(data_dir=data)
    cls = {}
    for cid in range(n + 1):
        cls[cid] = Client(srv.port, timeout=args.timeout)
        conn = m.connect()
        assert conn.id == cid
    cands = [m]
    stats = {"conflict": 0, "commit": 0, "maxcands": 1, "skip": None}
    problem = None
    for si, st in enumerate(script):
        now = int(time.time() * 1000)
        if st[0] == "sleep":
            time.sleep(st[1] / 1000)
            for x in cands:
                x.expire_volatile()
            continue
        if st[0] == "reconnect":
            cid = st[1]
            cls[cid].close()
            cls[cid] = Client(srv.port, timeout=args.timeout)
            for x in cands:
                x.disconnect(x.conns[cid])
                x.conns[cid] = Conn(cid)   # same client id, fresh connection
            continue
        if st[0] == "one":
            _, cid, line = st
            got = timed(cls[cid], cid, line + "\n")
            reqs, replies = {cid: [line]}, {cid: [got]}
        else:
            reqs = {cid: lines for cid, lines in st[1]}
            t0 = time.time()
            for cid, lines in st[1]:
                cls[cid].send("".join(x + "\n" for x in lines))
            replies = {}
            for cid, lines in st[1]:
                replies[cid] = [timed(cls[cid], cid) for _ in lines]
            note_wait("burst", time.time() - t0)
        before = cands[:3]
        new = explain(cands, reqs, replies, now)
        if not new:
            want = LAST_WANT[:3] if st[0] == "one" else []
            for x in ([] if st[0] == "one" else before):
                y = x.fork()
                want.append({cid: [y.exec(y.conns[cid], l, now).text() for l in ls] for cid, ls in reqs.items()})
            problem = (f"step {si + 1}: no model state explains the replies\n  sent:  {reqs!r}\n"
                       f"  got:   {replies!r}\n  model (in send order, first candidates): {want!r}")
            break
        for cid, ls in reqs.items():
            for l, g in zip(ls, replies[cid]):
                if l == "COMMIT" or l.startswith("COMMIT"):
                    stats["conflict" if g == "ERR conflict\n" else "commit"] += 1
        if os.environ.get("ISO_DEBUG") and len(new) > 8:
            sg = [sig(x).split("\n") for x in new[:2]]
            print("DEBUG", si, len(new), [(a, b) for a, b in zip(*sg) if a != b][:3])
        if len(new) >= 2048:
            # Harness limit, not a server verdict: the round is skipped.
            stats["skip"] = (si + 1, len(new))
            break
        cands = new
        stats["maxcands"] = max(stats["maxcands"], len(cands))
    if not problem and not srv.alive():
        problem = "server exited during the script"
    if stats["skip"]:
        if not srv.alive():
            problem = "server exited during the script"
        for c in cls.values():
            c.close()
    elif not problem:
        for cid in range(n + 1):
            cls[cid].close()
            for x in cands:
                x.disconnect(x.conns[cid])
        c2 = Client(srv.port, timeout=args.timeout)
        live = canon_server(c2)
        c2.close()
        ok = [x for x in cands if canon(x.committed) == live]
        if not ok:
            problem = f"store at end differs from the model\n--- model\n{canon(cands[0].committed)}\n--- server\n{live}"
        else:
            srv.kill()
            srv = Server(args.server, data, os.path.join(work, "server.log"))
            c3 = Client(srv.port, timeout=args.timeout)
            rec = canon_server(c3)
            c3.close()
            if rec != live:
                problem = f"store recovered after kill -9 differs\n--- before\n{live}\n--- after\n{rec}"
    else:
        for c in cls.values():
            c.close()
    rc, log = srv.kill()
    if problem and rc not in (-9, 0):
        problem += f"\n  server exit {rc}: {log[-500:]}"
    return problem, stats, n


# ---- part 2: real concurrency -------------------------------------------

class Worker(threading.Thread):
    def __init__(self, port, timeout, name, body):
        super().__init__(daemon=True)
        self.port, self.timeout, self.name_, self.body = port, timeout, name, body
        self.error, self.result = None, None

    def run(self):
        try:
            cl = Client(self.port, timeout=self.timeout)
            def cmd(text):
                t0 = time.time()
                got = cl.cmd(text)
                note_wait(self.name_, time.time() - t0)
                if got == "":
                    raise RuntimeError(f"connection closed after {text!r}")
                return got
            self.result = self.body(cmd)
            cl.close()
        except Exception as e:  # reported by the caller
            self.error = f"{self.name_}: {e!r}"


def run_workers(ws):
    for w in ws:
        w.start()
    for w in ws:
        w.join()
    return [w.error for w in ws if w.error]


def expect(got, want, what):
    if got != want:
        raise AssertionError(f"{what}: want {want!r}, got {got!r}")


def txn_retry(cmd, body, tries=10000):
    """Run body(cmd) inside BEGIN/COMMIT until it commits. Returns conflicts."""
    conflicts = 0
    for _ in range(tries):
        expect(cmd("BEGIN"), "OK\n", "BEGIN")
        body(cmd)
        got = cmd("COMMIT")
        if got == "OK\n":
            return conflicts
        expect(got, "ERR conflict\n", "COMMIT")
        expect(cmd("DEPTH"), "=0\n", "aborted transaction is closed")
        conflicts += 1
    raise AssertionError("no commit after many retries")


def conc_lost_update(port, args, r):
    nw, per, plain = 4, 25 * args.conc_scale, 30 * args.conc_scale

    def rmw(cmd):
        v = cmd("GET\tctr")
        cur = 0 if v == "NIL\n" else int(v[1:])
        expect(cmd(f"SET\tctr\t{cur + 1}"), "OK\n", "SET")

    def client(cmd):
        return sum(txn_retry(cmd, rmw) for _ in range(per))

    def plain_incr(cmd):
        for _ in range(plain):
            if not cmd("INCR\tctr").startswith("="):
                raise AssertionError("plain INCR failed")
        return 0

    ws = [Worker(port, args.timeout, f"rmw{i}", client) for i in range(nw)]
    ws.append(Worker(port, args.timeout, "incr", plain_incr))
    errs = run_workers(ws)
    if errs:
        return f"lost update: {errs}", ""
    c = Client(port, timeout=args.timeout)
    got = c.cmd("GET\tctr"); c.close()
    want = f"={nw * per + plain}\n"
    conf = sum(w.result for w in ws)
    if got != want:
        return f"lost update: final counter {got!r}, want {want!r} ({conf} conflicts retried)", ""
    return None, f"lost-update {nw}x{per} txns + {plain} INCR, {conf} conflicts"


def conc_bank(port, args, r):
    accts, start = 5, 100
    c = Client(port, timeout=args.timeout)
    for i in range(accts):
        c.cmd(f"SET\tacct{i}\t{start}")
    c.close()
    total = accts * start
    nt, per, reads = 3, 20 * args.conc_scale, 15 * args.conc_scale
    seeds = [r.randrange(1 << 30) for _ in range(nt)]

    def transfer(i):
        rr = random.Random(seeds[i])

        def body(cmd):
            a, b = rr.sample(range(accts), 2)
            amt = rr.randint(1, 30)
            va, vb = int(cmd(f"GET\tacct{a}")[1:]), int(cmd(f"GET\tacct{b}")[1:])
            expect(cmd(f"SET\tacct{a}\t{va - amt}"), "OK\n", "SET")
            expect(cmd(f"SET\tacct{b}\t{vb + amt}"), "OK\n", "SET")

        def client(cmd):
            return sum(txn_retry(cmd, body) for _ in range(per))
        return client

    def reader(cmd):
        for _ in range(reads):
            expect(cmd("BEGIN"), "OK\n", "BEGIN")
            vals = [int(cmd(f"GET\tacct{i}")[1:]) for i in range(accts)]
            again = [int(cmd(f"GET\tacct{i}")[1:]) for i in range(accts)]
            expect(cmd("COMMIT"), "OK\n", "read-only COMMIT")
            if sum(vals) != total:
                raise AssertionError(f"reader saw total {sum(vals)} ({vals}), want {total}")
            if again != vals:
                raise AssertionError(f"non-repeatable read: {vals} then {again}")
        return 0

    ws = [Worker(port, args.timeout, f"bank{i}", transfer(i)) for i in range(nt)]
    ws.append(Worker(port, args.timeout, "reader", reader))
    errs = run_workers(ws)
    if errs:
        return f"bank: {errs}", ""
    c = Client(port, timeout=args.timeout)
    fin = [int(c.cmd(f"GET\tacct{i}")[1:]) for i in range(accts)]
    c.close()
    if sum(fin) != total:
        return f"bank: final total {sum(fin)} ({fin}), want {total}", ""
    return None, f"bank {nt}x{per} transfers + {reads} snapshot reads, {sum(w.result for w in ws)} conflicts"


def conc_write_skew(port, args, r):
    rounds = 10 * args.conc_scale
    skewed = 0
    for guard in (False, True):
        for i in range(rounds):
            c = Client(port, timeout=args.timeout)
            c.cmd("SET\tdoc:a\ton"); c.cmd("SET\tdoc:b\ton"); c.close()
            barrier = threading.Barrier(2, timeout=args.timeout)

            def doctor(me, other):
                def body(cmd):
                    expect(cmd("BEGIN"), "OK\n", "BEGIN")
                    seen = cmd(f"GET\tdoc:{other}")
                    barrier.wait()          # both have read before either writes
                    if seen == "=on\n":
                        cmd(f"SET\tdoc:{me}\toff")
                        if guard:
                            cmd("INCR\toncall:guard")
                    return cmd("COMMIT")
                return body
            ws = [Worker(port, args.timeout, "doc-a", doctor("a", "b")),
                  Worker(port, args.timeout, "doc-b", doctor("b", "a"))]
            errs = run_workers(ws)
            if errs:
                return f"write skew: {errs}", ""
            c = Client(port, timeout=args.timeout)
            st = (c.cmd("GET\tdoc:a"), c.cmd("GET\tdoc:b")); c.close()
            both_off = st == ("=off\n", "=off\n")
            if guard and both_off:
                return (f"write skew with guard key: both doctors went off call "
                        f"(commits {[w.result for w in ws]})"), ""
            if not guard:
                # SI: no read tracking, so both commit (PROTOCOL.md "write skew is possible").
                if [w.result for w in ws] != ["OK\n", "OK\n"] or not both_off:
                    return f"write skew without guard: expected both to commit, got {[w.result for w in ws]} {st}", ""
                skewed += 1
    return None, f"write skew: {skewed}/{rounds} unguarded runs skewed (allowed), guarded never"


def run_conc(args, seed, work):
    r = random.Random(f"{seed}:conc")
    srv = Server(args.server, os.path.join(work, "cdata"), os.path.join(work, "server.log"))
    notes, problem = [], None
    try:
        for f in (conc_lost_update, conc_bank, conc_write_skew):
            t0 = time.time()
            problem, note = f(srv.port, args, r)
            if problem:
                break
            notes.append(f"{note} ({time.time() - t0:.1f}s)")
        if not problem and not srv.alive():
            problem = "server exited"
    finally:
        rc, log = srv.kill()
    if problem and rc not in (-9, 0):
        problem += f"\n  server exit {rc}: {log[-500:]}"
    return problem, notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--steps", type=int, default=300)
    ap.add_argument("--only-round", type=int, default=None)
    ap.add_argument("--no-conc", action="store_true", help="skip part 2")
    ap.add_argument("--conc-scale", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for one reply")
    ap.add_argument("--max-wait-ms", type=float, default=0, help="fail if any reply took longer (0: off)")
    ap.add_argument("--artifacts", default="")
    args = ap.parse_args()
    seed = args.seed if args.seed is not None else random.randrange(1 << 31)
    print(f"isolation_fuzz: SEED={seed} rounds={args.rounds} steps={args.steps}", flush=True)
    rounds = [args.only_round] if args.only_round is not None else range(1, args.rounds + 1)
    bad, skipped, t0 = 0, 0, time.time()
    tot = {"commit": 0, "conflict": 0, "maxcands": 1}
    for rnd in rounds:
        work = tempfile.mkdtemp(prefix="vkv-iso-")
        try:
            problem, st, n = run_round(args, seed, rnd, work)
            tot["commit"] += st["commit"]; tot["conflict"] += st["conflict"]
            tot["maxcands"] = max(tot["maxcands"], st["maxcands"])
        except Exception as e:
            st = {"commit": 0, "conflict": 0, "maxcands": 1, "skip": None}
            problem = f"harness error: {e!r}"
        if problem:
            bad += 1
            print(f"FAIL round {rnd} (SEED={seed}): {problem}", flush=True)
            print(f"  reproduce: {repro(seed, rnd)}", flush=True)
            save(args, work, f"iso-seed{seed}-round{rnd}", seed, problem, rnd)
        elif st["skip"]:
            skipped += 1
            step, size = st["skip"]
            print(f"SKIP round {rnd} (SEED={seed}): step {step}: history check hit the {size}-state cap; "
                  f"ordering verdict inconclusive, not a failure", flush=True)
            print(f"  reproduce: {repro(seed, rnd)}", flush=True)
        shutil.rmtree(work, ignore_errors=True)
    print(f"isolation_fuzz: model rounds {len(rounds)}: {tot['commit']} commits ok, {tot['conflict']} ERR conflict, "
          f"max {tot['maxcands']} candidate states, {bad} failing, {skipped} skipped (cap hit), {time.time() - t0:.1f}s", flush=True)
    if not args.no_conc and args.only_round is None:
        work = tempfile.mkdtemp(prefix="vkv-isoc-")
        t1 = time.time()
        try:
            problem, notes = run_conc(args, seed, work)
        except Exception as e:
            problem, notes = f"harness error: {e!r}", []
        for x in notes:
            print(f"  ok: {x}", flush=True)
        if problem:
            bad += 1
            print(f"FAIL concurrent (SEED={seed}): {problem}", flush=True)
            print(f"  reproduce: {repro(seed, 'concurrent')}", flush=True)
            save(args, work, f"iso-seed{seed}-concurrent", seed, problem, "concurrent")
        print(f"isolation_fuzz: concurrent part {time.time() - t1:.1f}s", flush=True)
        shutil.rmtree(work, ignore_errors=True)
    print(f"isolation_fuzz: max wait for one reply {MAXW['value'] * 1000:.0f} ms ({MAXW['who']})", flush=True)
    if args.max_wait_ms and MAXW["value"] * 1000 > args.max_wait_ms:
        bad += 1
        print(f"FAIL: a reply took {MAXW['value'] * 1000:.0f} ms > MAX_WAIT_MS={args.max_wait_ms:.0f} ({MAXW['who']})")
    print(f"isolation_fuzz: {'FAIL' if bad else 'ok'} (SEED={seed}, {time.time() - t0:.1f}s)", flush=True)
    sys.exit(1 if bad else 0)


def repro(seed, rnd):
    """Command that reruns exactly this seed (and round), with the same mode."""
    mode = os.environ.get("MODE", "native")
    opt = os.environ.get("OPT", "-O2")
    cmd = f"SEED={seed} MODE={mode}" + (f" OPT={opt}" if mode == "native" else "")
    if rnd == "concurrent":
        return f"{cmd} bash tests/fuzz/run_isolation_fuzz.sh   # concurrent part"
    return f"{cmd} ROUND={rnd} bash tests/fuzz/run_isolation_fuzz.sh"


def save(args, work, name, seed, problem, rnd):
    if not args.artifacts:
        return
    dst = os.path.join(args.artifacts, name)
    shutil.copytree(work, dst, dirs_exist_ok=True)
    with open(os.path.join(dst, "REPRO.txt"), "w") as fh:
        fh.write(f"SEED={seed}\nround={rnd}\nreproduce: {repro(seed, rnd)}\n{commits()}argv={' '.join(sys.argv)}\n{problem}\n")
    print(f"  artifacts: {dst}")


if __name__ == "__main__":
    main()
