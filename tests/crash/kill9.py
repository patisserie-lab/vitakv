#!/usr/bin/env python3
"""kill -9 crash test for vitakv's WAL (issue #18).

Each round:
  1. start `vitakv --data DIR` (keeps DIR from earlier rounds),
  2. pipe a random burst of writes (SET/DEL/BEGIN/COMMIT/ROLLBACK/COMPACT),
  3. SIGKILL it after a random delay, while it is still working,
  4. restart, dump the store with SAVE, and check it.

Check: vitakv prints OK only after the write is in the log, so the recovered
store must equal the committed state after some prefix p of the burst, with
  acked <= p <= sent
where `acked` = replies we read before the kill. Fewer than `acked` means an
OK'd write was lost; a state matching no prefix means a half-applied or
invented write. Writes inside an open transaction are never durable, so the
committed state only changes at depth 0.

  Usually run via tests/crash/run_crash.sh (env: VITAC MODE OPT ITERATIONS SEED).
  kill9.py --bin ./vitakv [--rounds 200] [--seed 1] [--ops 300]
  kill9.py --vitac vitac --src src/main.vita   # interpreter mode (vitac run)

Exit 0 when every round passes. A failing round keeps its data dir and
prints a repro (seed, round, the burst file).
"""
import argparse, os, random, shutil, signal, subprocess, sys, tempfile, time

KEYS = ["a", "b", "c", "k1", "k2", "คีย์", "🙂", "long" + "x" * 40]
VALS = ["1", "v", "hello world", "x  y", "ค่า ไทย", "🙂🙃", "t\tab", "", "z" * 200]


def gen_burst(r, n):
    """Random write commands. Returns lines (str, no newline)."""
    out, depth = [], 0
    for _ in range(n):
        c = r.choices(["SET", "DEL", "BEGIN", "COMMIT", "ROLLBACK", "COMPACT"],
                      [55, 15, 8, 8, 6, 3 if depth == 0 else 0])[0]
        if c == "SET":
            v = r.choice(VALS)
            out.append(f"SET {r.choice(KEYS)} {v}".rstrip())
        elif c == "DEL":
            out.append(f"DEL {r.choice(KEYS)}")
        elif c == "BEGIN":
            depth += 1; out.append(c)
        elif c in ("COMMIT", "ROLLBACK"):
            depth = max(0, depth - 1); out.append(c)
        else:
            out.append(c)
    return out


def model_prefixes(start, burst):
    """committed[p] = durable store after the first p commands (dict)."""
    cur, stack = dict(start), []
    committed = [dict(cur)]
    for line in burst:
        verb, _, rest = line.partition(" ")
        rest = rest.strip()
        if verb == "SET":
            k, _, v = rest.partition(" ")
            cur[k] = v.strip()
        elif verb == "DEL":
            cur.pop(rest, None)
        elif verb == "BEGIN":
            stack.append(dict(cur))
        elif verb == "COMMIT":
            if stack: stack.pop()
        elif verb == "ROLLBACK":
            if stack: cur = stack.pop()
        committed.append(dict(cur) if not stack else dict(committed[-1]))
    return committed


def run_cmd(args):
    if args.bin:
        return [args.bin]
    return [args.vitac, "run", args.src, "--"]


def dump(args, data, work):
    """Restart on `data`, SAVE to a file, return (dict, rc, stderr)."""
    out = os.path.join(work, "dump.txt")
    if os.path.exists(out): os.remove(out)
    p = subprocess.run(run_cmd(args) + ["--data", data], input=f"DEPTH\nSAVE {out}\nQUIT\n",
                       capture_output=True, text=True, timeout=120)
    store = {}
    if os.path.exists(out):
        for line in open(out, encoding="utf-8").read().split("\n"):
            if line:
                k, _, v = line.partition("\t")
                store[k] = v
    return store, p.returncode, p.stderr, p.stdout


def one_round(args, r, data, work, known, rnd):
    burst = gen_burst(r, args.ops)
    burst_file = os.path.join(work, f"burst-{rnd}.in")
    open(burst_file, "w", encoding="utf-8").write("\n".join(burst) + "\n")
    p = subprocess.Popen(run_cmd(args) + ["--data", data], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    os.set_blocking(p.stdout.fileno(), False)
    payload = ("\n".join(burst) + "\n").encode()
    try:
        p.stdin.write(payload); p.stdin.flush()
    except BrokenPipeError:
        pass
    time.sleep(r.uniform(0, args.max_delay))
    got = b""
    try:
        got = p.stdout.read() or b""
    except Exception:
        pass
    p.send_signal(signal.SIGKILL)
    p.wait()
    try:
        got += p.stdout.read() or b""
    except Exception:
        pass
    acked = got.count(b"\n")  # one reply line per write command
    finished = acked >= len(burst)

    committed = model_prefixes(known, burst)
    store, rc, err, out = dump(args, data, work)
    ok_p = [i for i in range(acked, len(burst) + 1) if committed[i] == store]
    problems = []
    if rc != 0: problems.append(f"restart exit {rc}: {err.strip()}")
    if not out.startswith("0\n"): problems.append(f"DEPTH after restart: {out.splitlines()[:1]}")
    if not ok_p: problems.append("recovered store matches no prefix in [acked, sent]")
    if problems:
        print(f"FAIL round {rnd}: acked={acked}/{len(burst)}")
        for x in problems: print("   ", x)
        lost = {k: v for k, v in committed[acked].items() if store.get(k) != v}
        print("    differs from acked state on keys:", sorted(lost)[:10])
        print(f"    repro: data dir {data}, burst {burst_file}")
        return None, acked, finished
    return committed[ok_p[0]], acked, finished


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin"); ap.add_argument("--vitac"); ap.add_argument("--src")
    ap.add_argument("--rounds", type=int, default=200)
    ap.add_argument("--ops", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-delay", type=float, default=0.05)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--artifacts", help="on failure, copy the work dir + SEED + commit here")
    args = ap.parse_args()
    if not args.bin and not (args.vitac and args.src):
        ap.error("need --bin, or --vitac and --src")
    r = random.Random(args.seed)
    work = tempfile.mkdtemp(prefix="vkv-kill9-")
    data = os.path.join(work, "data")
    known, kills, mid, total_acked = {}, 0, 0, 0
    for rnd in range(args.rounds):
        known2, acked, finished = one_round(args, r, data, work, known, rnd)
        if known2 is None:
            print(f"seed={args.seed} failed at round {rnd}; work dir kept: {work}")
            if args.artifacts:
                dst = os.path.join(args.artifacts, f"kill9-seed{args.seed}-round{rnd}")
                shutil.copytree(work, dst, dirs_exist_ok=True)
                root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                commit = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
                open(os.path.join(dst, "REPRO.txt"), "w").write(
                    f"SEED={args.seed}\nround={rnd}\nvitakv commit={commit}\nargv={' '.join(sys.argv)}\n")
                print(f"artifacts: {dst}")
            sys.exit(1)
        known, kills = known2, kills + 1
        mid += not finished
        total_acked += acked
    print(f"ok: {args.rounds} rounds, {mid} killed mid-burst, {total_acked} acked writes checked, "
          f"{len(known)} keys at end, {len([f for f in os.listdir(data) if f.startswith('wal-')])} legacy wal files")
    if total_acked == 0 or mid == 0:
        print(f"FAIL: nothing was tested (acked={total_acked}, killed mid-burst={mid}); "
              f"adjust --max-delay/--ops. seed={args.seed}")
        sys.exit(1)
    if not args.keep: shutil.rmtree(work)


if __name__ == "__main__":
    main()
