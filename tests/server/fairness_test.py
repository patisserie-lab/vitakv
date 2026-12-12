#!/usr/bin/env python3
"""Fairness across clients: N clients each keep a window of PINGs in flight
for a few seconds; every client must get a fair share of replies.

  fairness_test.py --server "<cmd that starts vitakv-server>" [--clients N] [--secs S]

Before the fix the server served only the lowest-numbered ready socket per
poll round (net::poll_many reports one socket, VN-032), so busy low-index
clients starved the rest (0 ops for some clients in the #74 benchmark).
"""
import argparse, os, socket, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(__file__))
from server_test import Server, check, fails

WINDOW = 32

def worker(port, stop, counts, k):
    try:
        run(port, stop, counts, k)
    except OSError:
        pass  # the server is killed at the end

def run(port, stop, counts, k):
    s = socket.create_connection(("127.0.0.1", port))
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.sendall(b"PING\n" * WINDOW)
    buf = b""
    while not stop.is_set():
        d = s.recv(65536)
        if not d: break
        buf += d
        n = buf.count(b"\n")
        if n:
            buf = buf[buf.rfind(b"\n") + 1:]
            counts[k] += n
            s.sendall(b"PING\n" * n)
    s.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--clients", type=int, default=8)
    ap.add_argument("--secs", type=float, default=3.0)
    args = ap.parse_args()
    srv = Server(args.server, tempfile.mkdtemp(prefix="vkv-fair-"))
    counts = [0] * args.clients
    stop = threading.Event()
    ts = [threading.Thread(target=worker, args=(srv.port, stop, counts, k), daemon=True) for k in range(args.clients)]
    for t in ts: t.start()
    time.sleep(args.secs)
    snap = list(counts)
    stop.set()
    srv.stop(kill=True)
    lo, hi = min(snap), max(snap)
    print(f"per-client replies: {snap} (min {lo}, max {hi})")
    # Fair enough: the slowest client gets at least a quarter of the fastest.
    check("every client served", lo > 0, True)
    check("min >= max/4", lo * 4 >= hi, True)
    print("FAILED: " + ", ".join(fails) if fails else "all passed")
    sys.exit(1 if fails else 0)

main()
