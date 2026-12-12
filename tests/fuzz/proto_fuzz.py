#!/usr/bin/env python3
"""Differential fuzz of vitakv-server against tests/fuzz/proto_model.py (#31).

Each round starts a fresh server (`--port 0 --data DIR`), pipelines a
random script of every M3 command (strings, INCR*, lists, hashes, sets,
EXPIRE/PEXPIRE/TTL/PTTL/PERSIST, wrong types, DEL across types,
SCAN with every option and bad cursors, nested transactions, snapshots
(also inside a transaction), SAVE/LOAD, COMPACT, usage errors) over one
connection, and compares every reply with the model. Then it disconnects
(open transactions roll back), kill -9s the server, restarts it on the same
data dir and compares the whole store (type, contents, has-expiry) with the
model's committed state.

Time: there is no clock injection in vitakv (proto::now_ms reads the real
clock), so expiry is tested two ways that cannot flake:
  * long deadlines (EXPIRE >= 1 h, PEXPIRE >= 1 h): TTL/PTTL replies must be
    within +-SLACK (120 s) of the model; they never expire during a run;
  * short deadlines (PEXPIRE 1..40 ms) are followed, before the key is
    touched again, by a SLEEP barrier: wait for every reply, sleep 250 ms,
    then the key must be gone (GET/TYPE/TTL/KEYS/COUNT...). Until that
    barrier the generator does not read that key, KEYS, COUNT, SNAPSHOT,
    SAVE, LOAD, RESTORE or BEGIN, because the exact moment is not checked.
EXPIRE <= 0 (deletes now) and overflow (`ERR invalid expire time`) are exact.

  proto_fuzz.py --server "CMD" [--rounds 20] [--seed S] [--ops 300]
                [--only-round N] [--artifacts DIR]
Usually via tests/fuzz/run_proto_fuzz.sh (env VITAC MODE OPT ITERATIONS SEED).
"""
import argparse, os, random, shlex, shutil, signal, socket, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proto_model import Model, dump_store, cursor_of

KEYS = ["a", "b", "ключ", "l", "🙂", "h", "คีย์", "s", "n"]
# Commands of one type usually pick that type's keys, so most of them work,
# and sometimes any key, for wrong-type errors and DEL/TYPE across types.
HOME = {"string": ["a", "b", "ключ"], "list": ["l", "🙂"], "hash": ["h", "คีย์"], "set": ["s", "n"]}
KIND = {**{v: "list" for v in ("LPUSH", "RPUSH", "LPOP", "RPOP", "LLEN", "LRANGE")},
        **{v: "hash" for v in ("HSET", "HGET", "HDEL", "HGETALL", "HLEN")},
        **{v: "set" for v in ("SADD", "SREM", "SISMEMBER", "SMEMBERS", "SCARD")},
        **{v: "string" for v in ("SET", "GET", "INCR", "DECR", "INCRBY", "DECRBY")}}
ELEMS = ["x", "y", "", "ค่า", "1", "-3", "🙂", "OK", "*2", "=v", "NIL", "ERR boom", "x y"]
VALS = ["v", "hello world", "", "t\tab", "0", "1", "-7", "41", "9223372036854775807",
        "-9223372036854775808", "007", "+1", "1.5", "OK", "*3", "=x", "ค่า ไทย", "🙂🙃"]
INTS = ["1", "2", "-1", "0", "10", "-25", "9223372036854775807", "-9223372036854775808",
        "9223372036854775806", "+1", "01", "x", "", "1.0", " 1"]
IDX = ["0", "1", "2", "-1", "-2", "-100", "100", "3", "9223372036854775807",
       "-9223372036854775808", "x", "+0"]


def gen(r, n, files):
    """Random script lines (no LF). SLEEP is a driver barrier, not sent."""
    out, depth, doomed = [], 0, set()

    def key(c=""):
        ks = [k for k in KEYS if k not in doomed]
        home = [k for k in HOME.get(KIND.get(c), []) if k not in doomed]
        return r.choice(home) if home and r.random() < 0.8 else r.choice(ks)

    def elems(lo=1, hi=3):
        return [r.choice(ELEMS) for _ in range(r.randint(lo, hi))]

    T = "\t".join
    for _ in range(n):
        free = not doomed
        cmds = {
            "SET": 14, "GET": 8, "DEL": 6, "TYPE": 3, "INCR": 4, "DECR": 2, "INCRBY": 3, "DECRBY": 2,
            "LPUSH": 4, "RPUSH": 4, "LPOP": 3, "RPOP": 3, "LLEN": 2, "LRANGE": 4,
            "HSET": 4, "HGET": 3, "HDEL": 3, "HGETALL": 2, "HLEN": 2,
            "SADD": 4, "SREM": 3, "SISMEMBER": 2, "SMEMBERS": 2, "SCARD": 2,
            "EXPIRE": 6, "PEXPIRE": 3, "TTL": 5, "PTTL": 3, "PERSIST": 4,
            "KEYS": 2 if free else 0, "SCAN": 4 if free else 0, "COUNT": 1 if free else 0, "SNAPSHOT": 3 if free and depth == 0 else 0,
            "SNAPSHOT_TX": 1 if depth else 0,
            "SGET": 2, "RESTORE": 1 if free else 0, "BEGIN": 4 if free else 0, "COMMIT": 3 if depth else 1, "ROLLBACK": 2 if depth else 1,
            "DEPTH": 1, "SAVE": 2 if free else 0, "LOAD": 2 if free else 0, "COMPACT": 1,
            "SHORT": 2 if depth == 0 and len(doomed) < 4 else 0, "SLEEP": 2 if doomed else 0, "PING": 1, "INFO": 1 if free else 0,
            "USAGE": 3, "UNKNOWN": 1, "LOWER": 2,
        }
        c = r.choices(list(cmds), list(cmds.values()))[0]
        k = key(c)
        if c == "SET":
            out.append(T(["SET", k, r.choice(VALS)]))
        elif c in ("GET", "DEL", "TYPE", "INCR", "DECR", "LPOP", "RPOP", "LLEN", "HGETALL", "HLEN",
                   "SMEMBERS", "SCARD", "TTL", "PTTL", "PERSIST"):
            out.append(T([c, k]))
        elif c in ("INCRBY", "DECRBY"):
            out.append(T([c, k, r.choice(INTS)]))
        elif c in ("LPUSH", "RPUSH", "SADD", "SREM", "HDEL"):
            out.append(T([c, k] + elems()))
        elif c == "LRANGE":
            out.append(T([c, k, r.choice(IDX), r.choice(IDX)]))
        elif c == "HSET":
            fv = []
            for _ in range(r.randint(1, 3)):
                fv += [r.choice(ELEMS[:8]), r.choice(ELEMS)]
            out.append(T([c, k] + fv))
        elif c == "HGET":
            out.append(T([c, k, r.choice(ELEMS[:8])]))
        elif c == "SISMEMBER":
            out.append(T([c, k, r.choice(ELEMS)]))
        elif c == "EXPIRE":
            out.append(T([c, k, r.choice(["3600", "86400", "100000", "0", "-5", "9223372036854775",
                                          "9223372036854775807", "x", "+3600"])]))
        elif c == "PEXPIRE":
            out.append(T([c, k, r.choice(["3600000", "7200000", "0", "-1", "9223372036854775807", "1e3"])]))
        elif c == "SHORT":
            out.append(T(["PEXPIRE", k, str(r.randint(1, 40))]))
            doomed.add(k)          # may or may not exist; either way untouched until SLEEP
        elif c == "SLEEP":
            out.append("SLEEP")
            doomed.clear()
        elif c in ("SNAPSHOT", "SNAPSHOT_TX", "KEYS", "COUNT", "DEPTH", "PING", "INFO", "COMPACT"):
            out.append("SNAPSHOT" if c == "SNAPSHOT_TX" else c)
        elif c == "SCAN":
            cur = r.choice(["0", "0", "0", cursor_of(r.choice(KEYS)), cursor_of(r.choice(["", "b", "k", "z", "к"])),
                            "x", "k", "k6", "kff", "00", "K61"])
            opts = []
            for o in r.sample(["MATCH", "PREFIX", "START", "END", "COUNT"], r.randint(0, 3)):
                v = {"MATCH": ["*", "?", "a*", "*a*", "\\*", "[", "\\", "*🙂", "к??ч", "??"],
                     "PREFIX": ["", "a", "к", "h", "🙂"], "START": ["", "a", "h", "к", "zz"],
                     "END": ["", "b", "s", "к", "\U0010ffff"],
                     "COUNT": ["1", "2", "3", "10", "10000", "0", "10001", "+1", "x"]}[o]
                opts += [o if r.random() < 0.8 else o.lower(), r.choice(v)]
            if r.random() < 0.05:
                opts += r.choice([["COUNT"], ["FROB", "1"]])
            out.append(T(["SCAN", cur] + opts))
        elif c == "SGET":
            out.append(T(["SGET", r.choice(["1", "1", "2", "2", "3", "9", "0", "x", "-1"]), k]))
        elif c == "RESTORE":
            out.append(T(["RESTORE", r.choice(["1", "2", "2", "3", "9", "x"])]))
        elif c == "BEGIN":
            depth += 1; out.append("BEGIN")
        elif c in ("COMMIT", "ROLLBACK"):
            depth = max(0, depth - 1); out.append(c)
        elif c == "SAVE":
            out.append(T(["SAVE", os.path.join(files, r.choice(["f1", "f2"]))]))
        elif c == "LOAD":
            out.append(T(["LOAD", os.path.join(files, r.choice(["f1", "f1", "f2", "missing"]))]))
        elif c == "USAGE":
            out.append(r.choice(["SET", T(["SET", k]), "GET", T(["GET", k, "x"]), T(["DEL"]), T(["LPUSH", k]),
                                 T(["LRANGE", k, "0"]), T(["HSET", k, "f"]), T(["HSET", k, "f", "v", "g"]),
                                 T(["HGET", k]), T(["SADD", k]), T(["SISMEMBER", k]), T(["INCRBY", k]),
                                 T(["INCR", k, "1"]), T(["EXPIRE", k]), T(["TTL"]), T(["PERSIST", k, "x"]),
                                 T(["TYPE"]), T(["SGET", "1"]), T(["RESTORE"]), "SAVE", T(["GET", ""]),
                                 T(["LPOP", ""]), T(["SCARD", k, k])]))
        elif c == "UNKNOWN":
            out.append(r.choice(["FROB", "GETX", T(["", k]), "SET k v", " GET", "ÉCLAIR"]))
        elif c == "LOWER":
            out.append(T([r.choice(["get", "Type", "llen", "sCard", "hlen", "ttl"]), k]))
    if doomed:
        out.append("SLEEP")
    return out


class Server:
    def __init__(self, cmd, data, log):
        self.log = open(log, "ab")
        self.p = subprocess.Popen(shlex.split(cmd) + ["--port", "0", "--data", data],
                                  stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, start_new_session=True)
        line = self.p.stderr.readline().decode()
        if "listening on" not in line:
            raise RuntimeError(f"server did not start: {line!r} rc={self.p.poll()}")
        self.port = int(line.strip().rsplit(":", 1)[1])

    def alive(self):
        return self.p.poll() is None

    def kill(self):
        if self.p.poll() is None:
            os.killpg(self.p.pid, signal.SIGKILL)
        self.p.wait(timeout=10)
        rest = self.p.stderr.read()
        self.log.write(rest); self.log.close()
        return self.p.returncode, rest.decode(errors="replace")


class Client:
    def __init__(self, port, timeout=60):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.f = self.s.makefile("rb")

    def send(self, data):
        self.s.sendall(data if isinstance(data, bytes) else data.encode())

    def reply(self):
        """One reply ('' on EOF)."""
        first = self.f.readline().decode()
        if first.startswith("*") and first[1:-1].isdigit():
            first += "".join(self.f.readline().decode() for _ in range(int(first[1:-1])))
        return first

    def cmd(self, text):
        self.send(text + "\n")
        return self.reply()

    def close(self):
        try:
            self.f.close(); self.s.close()
        except OSError:
            pass


def dump_server(c):
    """Same format as proto_model.dump_store, read over the protocol."""
    keys = c.cmd("KEYS").split("\n")[1:-1]
    out = []
    for k in sorted(x[1:] for x in keys):
        t = c.cmd(f"TYPE\t{k}").strip()[1:]
        if t == "string":
            body = repr(c.cmd(f"GET\t{k}")[1:-1])
        else:
            cmd = {"list": f"LRANGE\t{k}\t0\t-1", "hash": f"HGETALL\t{k}", "set": f"SMEMBERS\t{k}"}[t]
            body = str([x[1:] for x in c.cmd(cmd).split("\n")[1:-1]])
        p = c.cmd(f"PTTL\t{k}").strip()
        out.append(f"{k}\t{t}\t{'-' if p == '=-1' else 'ttl'}\t{body}")
    return "\n".join(out)


STATS = {}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def commits():
    """'vitakv commit=...\nvita commit=...' for REPRO.txt files."""
    vk = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    try:
        ref = open(os.path.join(ROOT, "VITA_REF")).read().strip()
    except OSError:
        ref = "?"
    return f"vitakv commit={vk}\nvita commit={ref} (VITA_REF; VITAC={os.environ.get('VITAC', '')})\n"


def run_round(args, seed, rnd, work):
    r = random.Random(f"{seed}:{rnd}")
    data, files = os.path.join(work, "data"), os.path.join(work, "files")
    os.makedirs(files, exist_ok=True)
    script = gen(r, args.ops, files)
    with open(os.path.join(work, "script.txt"), "w") as fh:
        fh.write("\n".join(script) + "\n")
    m = Model(data_dir=data)
    srv = Server(args.server, data, os.path.join(work, "server.log"))
    cl = Client(srv.port)
    conn = m.connect()
    ops = 0
    problem = None
    i = 0
    closed = False
    while i < len(script) and not problem and not closed:
        if script[i] == "SLEEP":
            time.sleep(0.25)
            m.expire_volatile()
            i += 1
            continue
        j = i
        while j < len(script) and j - i < args.batch and script[j] != "SLEEP":
            j += 1
        now = int(time.time() * 1000)
        wants = []
        for idx in range(i, j):
            w = m.exec(conn, script[idx], now)
            if w is not None:
                wants.append((idx, w))
                if w.close:
                    j = idx + 1
                    break
        cl.send("".join(s + "\n" for s in script[i:j]))
        for idx, w in wants:
            try:
                got = cl.reply()
            except socket.timeout:
                got = "<timeout: no reply>"
            ops += 1
            v = script[idx].split("\t", 1)[0].upper()
            kind = "err" if got.startswith("ERR") else "ok"
            STATS[(v, kind)] = STATS.get((v, kind), 0) + 1
            if not w.matches(got):
                problem = f"line {idx + 1}: {script[idx]!r}\n  want: {w!r}\n  got:  {got!r}"
                break
            if w.close:
                closed = True
        i = j
    if not problem and not srv.alive():
        problem = "server exited during the script"
    m.disconnect(conn)
    cl.close()
    if not problem:
        rc, _ = srv.kill()
        srv = Server(args.server, data, os.path.join(work, "server.log"))
        c2 = Client(srv.port)
        want, got = dump_store(m.committed), dump_server(c2)
        c2.close()
        if want != got:
            problem = f"state recovered after kill -9 differs from the model\n--- model\n{want}\n--- server\n{got}"
    rc, log = srv.kill()
    if problem and rc not in (-9, 0):
        problem += f"\n  server exit {rc}: {log[-500:]}"
    return problem, ops


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True, help="command that starts vitakv-server")
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--ops", type=int, default=300)
    ap.add_argument("--batch", type=int, default=40, help="lines per pipelined send")
    ap.add_argument("--only-round", type=int, default=None)
    ap.add_argument("--artifacts", default="")
    ap.add_argument("--stats", action="store_true", help="print replies per verb (ok/err)")
    args = ap.parse_args()
    seed = args.seed if args.seed is not None else random.randrange(1 << 31)
    print(f"proto_fuzz: SEED={seed} rounds={args.rounds} ops={args.ops}", flush=True)
    rounds = [args.only_round] if args.only_round is not None else range(1, args.rounds + 1)
    total, bad = 0, 0
    t0 = time.time()
    for rnd in rounds:
        work = tempfile.mkdtemp(prefix="vkv-pfuzz-")
        try:
            problem, ops = run_round(args, seed, rnd, work)
        except Exception as e:  # server failed to start, socket error ...
            problem, ops = f"harness error: {e!r}", 0
        total += ops
        if problem:
            bad += 1
            print(f"FAIL round {rnd} (SEED={seed}): {problem}", flush=True)
            if args.artifacts:
                dst = os.path.join(args.artifacts, f"proto-fuzz-seed{seed}-round{rnd}")
                shutil.copytree(work, dst, dirs_exist_ok=True)
                with open(os.path.join(dst, "REPRO.txt"), "w") as fh:
                    fh.write(f"SEED={seed}\nround={rnd}\n{commits()}argv={' '.join(sys.argv)}\n{problem}\n")
                print(f"  artifacts: {dst}")
        shutil.rmtree(work, ignore_errors=True)
    print(f"proto_fuzz: {len(rounds)} rounds, {total} replies checked, {bad} failing, "
          f"{time.time() - t0:.1f}s (SEED={seed})", flush=True)
    if args.stats:
        verbs = sorted({v for v, _ in STATS})
        print("  " + ", ".join(f"{v} {STATS.get((v, 'ok'), 0)}/{STATS.get((v, 'err'), 0)}" for v in verbs))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
