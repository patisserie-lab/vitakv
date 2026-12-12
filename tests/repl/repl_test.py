#!/usr/bin/env python3
"""End-to-end tests for leader -> follower replication (M5, #37).

  repl_test.py --server "<cmd that starts vitakv-server>" [--rounds N] [--seed S]

Starts a leader and followers (--follow) with their own --data dirs and
checks: sync from empty, write refusal and reads on the follower, ROLE and
INFO replication, catch-up after follower downtime, snapshot transfer after
a leader COMPACT, a leader restart, and kill -9 of the follower and of the
leader during write bursts. After each step the follower must converge to
the leader: same seq, same SCAN dump (every key with its type, contents and
whether it has a TTL). Exit 0 when everything passes.
"""
import argparse, os, random, shlex, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
from server_test import Conn, check, fails

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

class Srv:
    """vitakv-server on a fixed port; stderr goes to a file (a follower
    whose leader is down keeps logging, and a full pipe would block it)."""
    def __init__(self, cmd, data, follow=None, name="srv"):
        self.cmd, self.data, self.follow, self.name = cmd, data, follow, name
        self.port = free_port()
        os.makedirs(data + ".logs", exist_ok=True)
        self.log = os.path.join(data + ".logs", name)
        self.start()
    def start(self):
        extra = ["--follow", f"127.0.0.1:{self.follow}"] if self.follow else []
        self.err = open(self.log, "ab")
        self.p = subprocess.Popen(shlex.split(self.cmd) + ["--port", str(self.port), "--data", self.data] + extra,
                                  stderr=self.err, stdout=subprocess.DEVNULL)
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close(); return
            except OSError:
                if self.p.poll() is not None:
                    raise SystemExit(f"{self.name} exited: {self.logtext()[-2000:]}")
                time.sleep(0.05)
        raise SystemExit(f"{self.name} did not start")
    def stop(self, kill=False):
        (self.p.kill if kill else self.p.terminate)()
        self.p.wait(timeout=20); self.err.close()
    def restart(self):
        self.start()
    def logtext(self):
        return open(self.log, errors="replace").read()

def cmd(port, text):
    c = Conn(port)
    try: return c.cmd(text)
    finally: c.close()

def items(reply):
    return [x[1:] for x in reply.split("\n")[1:-1]]

def info(port):
    return dict(x.split("\t", 1) for x in items(cmd(port, "INFO\treplication")))

def dump(port):
    """Every key in SCAN order with its type, contents and TTL presence."""
    c = Conn(port)
    out, cur = [], "0"
    try:
        while True:
            r = items(c.cmd(f"SCAN\t{cur}\tCOUNT\t100"))
            cur, keys = r[0], r[1:]
            for k in keys:
                t = c.cmd(f"TYPE\t{k}").strip()
                if t == "=string": v = c.cmd(f"GET\t{k}")
                elif t == "=list": v = c.cmd(f"LRANGE\t{k}\t0\t-1")
                elif t == "=hash": v = "".join(sorted(c.cmd(f"HGETALL\t{k}").split("\n")))
                elif t == "=set": v = "".join(sorted(c.cmd(f"SMEMBERS\t{k}").split("\n")))
                else: v = "?"
                ttl = c.cmd(f"PTTL\t{k}").strip()
                out.append((k, t, v, "ttl" if ttl not in ("=-1", "=-2") else ttl))
            if cur == "0": return out
    finally:
        c.close()

def converge(leader, follower, name, timeout=60):
    """Waits until the follower has the leader's seq, then compares dumps."""
    deadline, last = time.time() + timeout, None
    while time.time() < deadline:
        try:
            li, fi = info(leader.port), info(follower.port)
            last = (li.get("seq"), fi.get("seq"), fi.get("link"))
            if li["seq"] == fi["seq"] and fi["link"] == "connected":
                d1, d2 = dump(leader.port), dump(follower.port)
                if d1 == d2:
                    check(f"{name}: converged at seq {li['seq']} ({len(d1)} keys)", True, True); return d1
                last = ("dumps differ", len(d1), len(d2), [x for x in d1 if x not in d2][:3], [x for x in d2 if x not in d1][:3])
        except (OSError, KeyError, ValueError) as e:
            last = repr(e)
        time.sleep(0.1)
    check(f"{name}: converged", last, "converged")
    return None

def workload(port, rng, n, tag):
    c = Conn(port)
    for i in range(n):
        k = f"{tag}:{rng.randrange(40)}"
        op = rng.randrange(9)
        if op == 0: c.cmd(f"SET\t{k}\tv{i}")
        elif op == 1: c.cmd(f"DEL\t{k}")
        elif op == 2: c.cmd(f"INCR\tn:{tag}:{rng.randrange(5)}")
        elif op == 3: c.cmd(f"RPUSH\tl:{k}\t{i}")
        elif op == 4: c.cmd(f"HSET\th:{tag}\tf{rng.randrange(6)}\t{i}")
        elif op == 5: c.cmd(f"SADD\ts:{tag}\tm{rng.randrange(8)}")
        elif op == 6: c.cmd(f"EXPIRE\t{k}\t3600")
        elif op == 7:
            c.cmd("BEGIN"); c.cmd(f"SET\t{k}\tt{i}"); c.cmd(f"SET\tt:{tag}\t{i}"); c.cmd("COMMIT")
        else: c.cmd(f"LPOP\tl:{k}")
    c.close()

def burst(port, tag, stop, acked):
    """Writes until the connection breaks or stop is set; records OK'd keys."""
    try:
        c = Conn(port); i = 0
        while not stop.is_set():
            if c.cmd(f"SET\t{tag}:{i}\t{i}") == "OK\n": acked.append(i)
            i += 1
    except (OSError, ValueError):
        pass

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--seed", type=int, default=random.randrange(1 << 30))
    args = ap.parse_args()
    print(f"repl_test: seed {args.seed}")
    rng = random.Random(args.seed)
    root = tempfile.mkdtemp(prefix="vkv-repl-")
    L = Srv(args.server, os.path.join(root, "leader"), name="leader")
    workload(L.port, rng, 150, "a")

    # 1. Sync from empty, then live records.
    F = Srv(args.server, os.path.join(root, "f1"), follow=L.port, name="f1")
    converge(L, F, "sync from empty")
    workload(L.port, rng, 50, "b")
    converge(L, F, "live records")

    # 2. Follower: reads yes, writes no.
    for w in ["SET\tx\t1", "DEL\ta:1", "INCR\tn", "RPUSH\tl\t1", "HSET\th\tf\tv", "SADD\ts\tm",
              "EXPIRE\ta:1\t5", "PERSIST\ta:1", "LPOP\tl", "RESTORE\t1", "LOAD\t/tmp/nope"]:
        check(f"follower refuses {w.split(chr(9))[0]}", cmd(F.port, w), "ERR read only\n")
    c = Conn(F.port)
    check("follower: BEGIN", c.cmd("BEGIN"), "OK\n")
    check("follower: write in txn refused", c.cmd("SET\tx\t1"), "ERR read only\n")
    check("follower: COMMIT empty txn", c.cmd("COMMIT"), "OK\n")
    c.close()
    check("follower: SYNC refused", cmd(F.port, "SYNC\t0"), "ERR not a leader\n")
    cmd(L.port, "SET\tro\tleader-value")
    time.sleep(0.5)
    check("follower: GET replicated key", cmd(F.port, "GET\tro"), "=leader-value\n")

    # 3. ROLE / INFO replication.
    seq = info(L.port)["seq"]
    check("leader ROLE", cmd(L.port, "ROLE"), f"*3\n=leader\n={seq}\n=1\n")
    check("follower ROLE", cmd(F.port, "ROLE"), f"*5\n=follower\n=127.0.0.1:{L.port}\n=connected\n={seq}\n={seq}\n")
    fi = info(F.port)
    check("follower INFO replication", (fi["role"], fi["lag"], fi["seq"]), ("follower", "0", seq))
    time.sleep(0.3)
    li = info(L.port)
    check("leader INFO replication", (li["role"], li["followers"], li.get("follower_0")), ("leader", "1", f"ack {seq} lag 0"))
    check("INFO bad section", cmd(L.port, "INFO\tnope"), "ERR usage: INFO [replication]\n")
    check("SYNC usage", cmd(L.port, "SYNC"), "ERR usage: SYNC seq\n")
    check("ACK without SYNC", cmd(L.port, "ACK\t1"), "ERR ACK without SYNC\n")

    # 4. Catch-up after follower downtime (from its own WAL, no snapshot).
    F.stop()
    workload(L.port, rng, 80, "c")
    F.restart()
    converge(L, F, "catch-up after downtime")
    check("follower resumed from its applied seq", f"from seq {seq}" in F.logtext(), True)

    # 5. Snapshot transfer after leader COMPACT.
    F.stop()
    workload(L.port, rng, 60, "d")
    check("leader COMPACT", cmd(L.port, "COMPACT"), "OK\n")
    workload(L.port, rng, 20, "e")
    F.restart()
    converge(L, F, "snapshot after COMPACT")
    check("follower wrote a snapshot", os.path.exists(os.path.join(F.data, "snapshot")), True)
    F2 = Srv(args.server, os.path.join(root, "f2"), follow=L.port, name="f2")
    converge(L, F2, "fresh follower after COMPACT")
    F2.stop()

    # 6. Leader down: the follower still serves reads; then the leader restarts.
    L.stop()
    check("follower serves reads with leader down", cmd(F.port, "GET\tro"), "=leader-value\n")
    time.sleep(0.3)
    check("follower link down", info(F.port)["link"], "connecting")
    L.restart()
    converge(L, F, "leader restart")

    # 7. kill -9 of the follower during a burst.
    for r in range(args.rounds):
        stop, acked = threading.Event(), []
        t = threading.Thread(target=burst, args=(L.port, f"kf{r}", stop, acked)); t.start()
        time.sleep(rng.uniform(0.05, 0.4))
        F.stop(kill=True)
        time.sleep(rng.uniform(0.0, 0.3))
        stop.set(); t.join()
        F.restart()
        converge(L, F, f"kill -9 follower round {r} ({len(acked)} acked)")

    # 8. kill -9 of the leader during a burst: every OK'd write survives on
    # the leader, and the follower converges to it.
    for r in range(args.rounds):
        stop, acked = threading.Event(), []
        t = threading.Thread(target=burst, args=(L.port, f"kl{r}", stop, acked)); t.start()
        time.sleep(rng.uniform(0.05, 0.4))
        L.stop(kill=True)
        stop.set(); t.join()
        L.restart()
        d = converge(L, F, f"kill -9 leader round {r} ({len(acked)} acked)")
        if d is not None:
            have = {k for (k, _, _, _) in d}
            missing = [i for i in acked if f"kl{r}:{i}" not in have]
            check(f"kill -9 leader round {r}: acked writes on leader", missing, [])

    F.stop(); L.stop()
    print(f"repl_test: {len(fails)} failures (seed {args.seed})")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
