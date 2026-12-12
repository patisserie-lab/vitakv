#!/usr/bin/env python3
"""kill -9 crash test for vitakv-server with every M3 type (#31).

Like kill9.py, but over TCP and with typed writes: SET, INCRBY/DECR,
LPUSH/RPUSH/LPOP/RPOP, HSET/HDEL, SADD/SREM, DEL across types, long EXPIRE
and PERSIST, nested BEGIN/COMMIT/ROLLBACK and COMPACT. Each round:
  1. start `vitakv-server --port 0 --data DIR` (DIR kept between rounds),
  2. pipeline a random burst on one connection,
  3. SIGKILL the server after a random delay,
  4. restart and read the whole store back over the protocol.
The recovered store must equal the model's committed state after some
prefix p of the burst with acked <= p <= sent (acked = replies read before
the kill; every write command has a one-line reply). Compared per key: type,
contents, and whether it has an expiry (deadlines are >= 1 h, so none
passes during the test).

  Usually via tests/crash/run_crash.sh with TARGET=server.
  kill9_server.py --server "CMD" [--rounds 50] [--seed 1] [--ops 400] [--max-delay 0.02]
"""
import argparse, os, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "fuzz"))
from proto_model import Model, dump_store, clone
from proto_fuzz import Server, Client, dump_server, commits

KEYS = ["a", "b", "n", "l", "h", "s", "คีย์", "🙂"]
ELEMS = ["x", "y", "", "ค่า", "1", "🙂", "OK"]


def gen_burst(r, n):
    out, depth = [], 0
    T = "\t".join
    for _ in range(n):
        c = r.choices(["SET", "INCRBY", "DECR", "LPUSH", "RPUSH", "LPOP", "RPOP", "HSET", "HDEL", "SADD",
                       "SREM", "DEL", "EXPIRE", "PERSIST", "BEGIN", "COMMIT", "ROLLBACK", "COMPACT"],
                      [12, 6, 3, 6, 6, 4, 4, 6, 4, 6, 4, 8, 3, 2, 5, 5, 3, 2 if depth == 0 else 0])[0]
        k = r.choice(KEYS)
        if c == "SET":
            out.append(T(["SET", k, r.choice(["1", "v", "t\tab", "", "hello world", "-5"])]))
        elif c == "INCRBY":
            out.append(T(["INCRBY", k, r.choice(["1", "7", "-3"])]))
        elif c in ("DECR", "LPOP", "RPOP", "DEL", "PERSIST"):
            out.append(T([c, k]))
        elif c in ("LPUSH", "RPUSH", "SADD", "SREM", "HDEL"):
            out.append(T([c, k] + [r.choice(ELEMS) for _ in range(r.randint(1, 3))]))
        elif c == "HSET":
            out.append(T(["HSET", k, r.choice(ELEMS), r.choice(ELEMS)]))
        elif c == "EXPIRE":
            out.append(T(["EXPIRE", k, r.choice(["3600", "86400"])]))
        elif c == "BEGIN":
            depth += 1; out.append(c)
        elif c in ("COMMIT", "ROLLBACK"):
            depth = max(0, depth - 1); out.append(c)
        else:
            out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--rounds", type=int, default=50)
    ap.add_argument("--ops", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-delay", type=float, default=0.02)
    ap.add_argument("--artifacts", default="")
    args = ap.parse_args()
    r = random.Random(args.seed)
    work = tempfile.mkdtemp(prefix="vkv-kill9s-")
    data = os.path.join(work, "data")
    known = {}
    mid = acked_total = 0
    for rnd in range(args.rounds):
        burst = gen_burst(r, args.ops)
        bf = os.path.join(work, f"burst-{rnd}.txt")
        open(bf, "w", encoding="utf-8").write("\n".join(burst) + "\n")
        # Model: committed state after each prefix.
        m = Model(data_dir=data)
        m.committed = clone(known)
        c = m.connect()
        now = int(time.time() * 1000)
        states = [dump_store(m.committed)]
        for line in burst:
            m.exec(c, line, now)
            states.append(dump_store(m.committed))
        srv = Server(args.server, data, os.path.join(work, "server.log"))
        cl = Client(srv.port)
        # The server answers a whole received chunk at once, so send in small
        # chunks (a thread) to get kills between acknowledged writes.
        got = bytearray()

        def sender():
            try:
                for i in range(0, len(burst), 25):
                    cl.send("".join(x + "\n" for x in burst[i:i + 25]))
                    time.sleep(0.0005)
            except OSError:
                pass

        def reader():
            try:
                while True:
                    b = cl.s.recv(1 << 16)
                    if not b:
                        break
                    got.extend(b)
            except OSError:
                pass
        cl.s.settimeout(10)
        ts = [threading.Thread(target=sender), threading.Thread(target=reader)]
        for t in ts:
            t.start()
        time.sleep(r.uniform(0, args.max_delay))
        os.killpg(srv.p.pid, signal.SIGKILL)
        for t in ts:
            t.join()
        srv.kill()
        cl.close()
        acked = got.count(b"\n")
        mid += acked < len(burst)
        acked_total += acked
        srv = Server(args.server, data, os.path.join(work, "server.log"))
        c2 = Client(srv.port)
        rec = dump_server(c2)
        depth = c2.cmd("DEPTH")
        c2.close()
        srv.kill()
        ok_p = [p for p in range(min(acked, len(burst)), len(burst) + 1) if states[p] == rec]
        if not ok_p or depth != "=0\n":
            print(f"FAIL round {rnd} (seed={args.seed}): acked={acked}/{len(burst)}, depth after restart {depth!r}")
            print(f"  recovered store matches no prefix in [acked, sent]\n--- acked state\n{states[acked]}\n--- recovered\n{rec}")
            print(f"  repro: data dir {data}, burst {bf}")
            if args.artifacts:
                dst = os.path.join(args.artifacts, f"kill9-server-seed{args.seed}-round{rnd}")
                shutil.copytree(work, dst, dirs_exist_ok=True)
                open(os.path.join(dst, "REPRO.txt"), "w").write(
                    f"SEED={args.seed}\nround={rnd}\n{commits()}argv={' '.join(sys.argv)}\n")
                print(f"artifacts: {dst}")
            sys.exit(1)
        # Carry the matched state into the next round (rebuild the model's store).
        p = ok_p[0]
        m2 = Model(data_dir=data); m2.committed = clone(known); c3 = m2.connect()
        for line in burst[:p]:
            m2.exec(c3, line, now)
        m2.disconnect(c3)
        known = m2.committed
    print(f"ok: {args.rounds} rounds, {mid} killed mid-burst, {acked_total} acked writes checked, {len(known)} keys at end")
    shutil.rmtree(work, ignore_errors=True)
    if mid == 0 or acked_total == 0:
        print(f"FAIL: nothing was tested (acked={acked_total}, killed mid-burst={mid}); adjust --max-delay/--ops. seed={args.seed}")
        sys.exit(1)


if __name__ == "__main__":
    main()
