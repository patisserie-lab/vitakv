#!/usr/bin/env python3
"""Throughput / latency benchmark for vitakv-server (stdlib only).

  bench.py run --port P --clients N --duration S --label k=v ... --out part.json
  bench.py merge --out DIR --meta meta.json part-*.json     -> DIR/bench.json, DIR/bench.md
  bench.py combine --out DIR bench-*/bench.json ...          -> DIR/bench.json, DIR/bench.md

Each client has its own TCP connection and sends one request, then waits for
the reply (no pipelining). Mix: 50% SET / 50% GET over a bounded keyspace.
Latency is measured per request with perf_counter_ns around send+reply.
Clients are spread over a few worker processes so the Python GIL does not
dominate the 64-client numbers.
"""
import argparse, json, multiprocessing as mp, os, random, socket, sys, threading, time

KEYSPACE = 1000
VALUE = "v" * 32


def client(port, seed, start_at, end_at, warm_until, out, idx):
    rnd = random.Random(seed)
    s = socket.create_connection(("127.0.0.1", port), timeout=30)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    f = s.makefile("rb")
    lat, errors = [], 0
    while time.time() < start_at:
        time.sleep(0.001)
    perf, wall = time.perf_counter_ns, time.time
    while True:
        now = wall()
        if now >= end_at:
            break
        k = "bench:%d" % rnd.randrange(KEYSPACE)
        req = ("SET\t%s\t%s\n" % (k, VALUE) if rnd.random() < 0.5 else "GET\t%s\n" % k).encode()
        t0 = perf()
        try:
            s.sendall(req)
            r = f.readline()
            if r.startswith(b"*"):
                for _ in range(int(r[1:])):
                    f.readline()
        except OSError:
            errors += 1
            break
        dt = perf() - t0
        if not r or r.startswith(b"ERR"):
            errors += 1
            if not r:
                break
        if now >= warm_until:
            lat.append(dt)
    out[idx] = (lat, errors)
    try:
        f.close(); s.close()
    except OSError:
        pass


def worker(port, ids, start_at, end_at, warm_until, q):
    out = {}
    ts = [threading.Thread(target=client, args=(port, 1000 + i, start_at, end_at, warm_until, out, i)) for i in ids]
    for t in ts: t.start()
    for t in ts: t.join()
    lat, errors, per = [], 0, []
    for l, e in out.values():
        lat += l; errors += e; per.append(len(l))
    q.put((lat, errors, per))


def pct(sorted_lat, p):
    if not sorted_lat: return 0.0
    i = min(len(sorted_lat) - 1, max(0, int(round(p / 100 * len(sorted_lat) + 0.5)) - 1))
    return sorted_lat[i] / 1e6


def run(a):
    n = a.clients
    nproc = max(1, min(n, a.procs))
    groups = [list(range(i, n, nproc)) for i in range(nproc)]
    start_at = time.time() + 1.0 + 0.02 * n
    warm_until = start_at + a.warmup
    end_at = warm_until + a.duration
    q = mp.Queue()
    ps = [mp.Process(target=worker, args=(a.port, g, start_at, end_at, warm_until, q)) for g in groups]
    for p in ps: p.start()
    lat, errors, per = [], 0, []
    for _ in ps:
        l, e, pc = q.get(); lat += l; errors += e; per += pc
    for p in ps: p.join()
    lat.sort()
    row = dict(a.label_kv)
    row.update(clients=n, duration_s=a.duration, ops=len(lat), errors=errors,
               ops_s=round(len(lat) / a.duration, 1),
               p50_ms=round(pct(lat, 50), 3), p99_ms=round(pct(lat, 99), 3),
               max_ms=round(lat[-1] / 1e6, 3) if lat else 0.0,
               client_ops_min=min(per), client_ops_max=max(per))
    json.dump(row, open(a.out, "w"))
    print(json.dumps(row))
    return 1 if (errors or not lat) else 0


def table(rows):
    head = ("| mode | backend | clients | ops/s | p50 ms | p99 ms | max ms | ops/client min..max | errors |\n"
            "|---|---|---:|---:|---:|---:|---:|---|---:|\n")
    rows = sorted(rows, key=lambda r: (r.get("mode", ""), r.get("backend", ""), r["clients"]))
    return head + "".join("| %s | %s | %d | %s | %.3f | %.3f | %.1f | %d..%d | %d |\n" % (
        r.get("mode", "?"), r.get("backend", "?"), r["clients"], format(r["ops_s"], ",.0f"),
        r["p50_ms"], r["p99_ms"], r["max_ms"], r.get("client_ops_min", 0), r.get("client_ops_max", 0),
        r["errors"]) for r in rows)


def meta_md(metas):
    out = ""
    for m in metas:
        out += "- **%s**: %s\n" % (m.get("name", "run"), ", ".join("%s=%s" % (k, v) for k, v in m.items() if k != "name"))
    return out


def write(outdir, results, metas, title):
    os.makedirs(outdir, exist_ok=True)
    json.dump({"meta": metas, "results": results}, open(os.path.join(outdir, "bench.json"), "w"), indent=1)
    md = "### %s\n\n%s\n%s" % (title, table(results), meta_md(metas))
    open(os.path.join(outdir, "bench.md"), "w").write(md)
    print(md)


def merge(a):
    meta = json.load(open(a.meta))
    rows = [json.load(open(p)) for p in a.files]
    write(a.out, rows, [meta], "vitakv-server bench: %s / %s" % (meta.get("mode"), meta.get("backend")))
    return 1 if any(r["errors"] for r in rows) else 0


def combine(a):
    rows, metas = [], []
    for p in a.files:
        d = json.load(open(p)); rows += d["results"]; metas += d["meta"]
    first = metas[0] if metas else {}
    write(a.out, rows, metas, "vitakv-server nightly benchmark (vitakv %s, vita %s)" % (
        str(first.get("vitakv", "?"))[:10], str(first.get("vita_ref", "?"))[:10]))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--port", type=int, required=True)
    r.add_argument("--clients", type=int, required=True)
    r.add_argument("--duration", type=float, default=10)
    r.add_argument("--warmup", type=float, default=1)
    r.add_argument("--procs", type=int, default=4)
    r.add_argument("--label", action="append", default=[])
    r.add_argument("--out", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--out", required=True); m.add_argument("--meta", required=True); m.add_argument("files", nargs="+")
    c = sub.add_parser("combine")
    c.add_argument("--out", required=True); c.add_argument("files", nargs="+")
    a = ap.parse_args()
    if a.cmd == "run":
        a.label_kv = dict(kv.split("=", 1) for kv in a.label)
        return run(a)
    return merge(a) if a.cmd == "merge" else combine(a)


if __name__ == "__main__":
    sys.exit(main())
