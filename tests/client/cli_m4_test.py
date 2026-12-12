#!/usr/bin/env python3
"""vitakv-cli M4 features (#36) against a real vitakv-server:
--scan (follows SCAN cursors), --txn and --retry (retry on ERR conflict).

  cli_m4_test.py --server "<cmd that starts vitakv-server>" --cli "<cmd for vitakv-cli>"

Conflicts are forced with a small proxy that, before forwarding a client's
COMMIT, commits `INCR c` on its own connection (always, or only once).
"""
import argparse, os, shlex, socket, subprocess, sys, tempfile, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
from server_test import Server, Conn, check, fails

class Proxy:
    """Forwards one client at a time to the server. Before forwarding a line
    that is COMMIT, runs INCR c on a side connection (`times` times, -1 = always)."""
    def __init__(self, port, times):
        self.port, self.times, self.injected = port, times, 0
        self.ls = socket.socket(); self.ls.bind(("127.0.0.1", 0)); self.ls.listen(4)
        self.my_port = self.ls.getsockname()[1]
        threading.Thread(target=self.loop, daemon=True).start()
    def loop(self):
        while True:
            c, _ = self.ls.accept()
            up = socket.create_connection(("127.0.0.1", self.port))
            side = Conn(self.port)
            threading.Thread(target=self.pump, args=(up, c), daemon=True).start()
            buf = b""
            while True:
                data = c.recv(65536)
                if not data: break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.upper() == b"COMMIT" and (self.times < 0 or self.injected < self.times):
                        side.cmd("INCR\tc"); self.injected += 1
                    up.sendall(line + b"\n")
            up.shutdown(socket.SHUT_WR)
    def pump(self, src, dst):
        while True:
            d = src.recv(65536)
            if not d: break
            dst.sendall(d)
        dst.close()

class FullServer:
    """Acts like a server at its client limit (#79): reads the first request
    line, answers ERR max clients reached and closes the connection."""
    def __init__(self):
        self.ls = socket.socket(); self.ls.bind(("127.0.0.1", 0)); self.ls.listen(8)
        self.my_port = self.ls.getsockname()[1]
        threading.Thread(target=self.loop, daemon=True).start()
    def loop(self):
        while True:
            c, _ = self.ls.accept()
            buf = b""
            while b"\n" not in buf:
                d = c.recv(65536)
                if not d: break
                buf += d
            try: c.sendall(b"ERR max clients reached\r\n")
            except OSError: pass
            c.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True); ap.add_argument("--cli", required=True)
    args = ap.parse_args()
    srv = Server(args.server, tempfile.mkdtemp(prefix="vkv-cli-m4-"))
    a = Conn(srv.port)
    cli = shlex.split(args.cli)
    def run(port, *argv, stdin=None):
        r = subprocess.run(cli + ["--port", str(port), *argv], input=stdin, capture_output=True, text=True, timeout=120)
        return r.stdout, r.stderr, r.returncode

    # --scan
    keys = sorted(f"k{i:02d}" for i in range(23)) + ["other"]
    for k in keys: a.cmd(f"SET\t{k}\tv")
    out, _, rc = run(srv.port, "--scan", "COUNT", "4")
    check("scan all keys once, in order", (out, rc), ("".join(k + "\n" for k in sorted(keys)), 0))
    out, _, rc = run(srv.port, "--scan", "PREFIX", "k1", "COUNT", "3")
    check("scan prefix", (out, rc), ("".join(f"k1{i}\n" for i in range(10)), 0))
    out, _, rc = run(srv.port, "--scan", "MATCH", "nope*")
    check("scan no match", (out, rc), ("", 0))
    out, _, rc = run(srv.port, "--scan", "COUNT", "0")
    check("scan error", (out, rc), ("ERR COUNT must be 1..10000\n", 1))
    out, _, rc = run(srv.port, "SCAN", "0", "PREFIX", "other")
    check("plain SCAN page (cursor first)", (out, rc), ("0\nother\n", 0))

    # --txn without conflicts
    out, _, rc = run(srv.port, "--txn", "INCR", "n")
    check("txn single command", (out, rc), ("1\n", 0))
    out, _, rc = run(srv.port, "--txn", stdin="INCR n\nINCR n\nGET n\n")
    check("txn stdin", (out, rc), ("2\n3\n3\n", 0))
    out, _, rc = run(srv.port, "--txn", "LPUSH", "n", "x")
    check("txn command error", (out, rc), ("ERR wrong type\n", 1))
    out, _, rc = run(srv.port, "--txn", stdin="LPUSH n x\n")
    check("txn stdin command error exits 1", (out, rc), ("ERR wrong type\n", 1))
    out, _, rc = run(srv.port, "--txn", stdin="INCR n\nLPUSH n x\n")
    check("txn stdin later command error exits 1", (out, rc), ("4\nERR wrong type\n", 1))
    a.cmd("SET\tn\t3")
    for inner in ("BEGIN", "COMMIT", "ROLLBACK"):
        out, err, rc = run(srv.port, "--txn", stdin=f"INCR m\n{inner}\nINCR m\n")
        check(f"txn rejects {inner} in stdin", (out, rc, "not allowed" in err), ("", 2, True))
    out, err, rc = run(srv.port, "--txn", "COMMIT")
    check("txn rejects COMMIT argument", (out, rc, "not allowed" in err), ("", 2, True))
    check("rejected txn sent nothing", a.cmd("GET\tm"), "NIL\n")

    # server at its client limit (#79)
    full = FullServer()
    want = ("ERR max clients reached\n", 1, "")
    out, err, rc = run(full.my_port, "--txn", "GET", "a")
    check("full: txn shows refusal", (out, rc, err), want)
    out, err, rc = run(full.my_port, "--txn", stdin="GET a\nGET b\n")
    check("full: txn stdin shows refusal", (out, rc, err), want)
    out, err, rc = run(full.my_port, "--retry", "2", stdin="BEGIN\nGET a\nCOMMIT\n")
    check("full: retry block shows refusal", (out, rc, err), want)
    out, err, rc = run(full.my_port, stdin="GET a\nGET b\n")
    check("full: stdin stops at refusal", (out, rc, err), want)
    out, err, rc = run(full.my_port, "GET", "a")
    check("full: single command", (out, rc, err), want)

    # forced conflicts
    a.cmd("SET\tc\t0")
    p = Proxy(srv.port, 1)
    out, err, rc = run(p.my_port, "--txn", "INCR", "c")
    check("txn retried once", (out, rc, err.count("retrying")), ("2\n", 0, 1))
    check("txn retry result", a.cmd("GET\tc"), "=2\n")

    p = Proxy(srv.port, -1)
    out, err, rc = run(p.my_port, "--txn", "--retry", "2", "INCR", "c")
    check("txn gives up", (rc, err.count("retrying"), out.splitlines()[-1]), (1, 2, "ERR conflict"))

    p = Proxy(srv.port, 1)
    out, err, rc = run(p.my_port, "--retry", "3", stdin="GET c\nBEGIN\nINCR c\nGET c\nCOMMIT\nGET c\n")
    c0 = int(a.cmd("GET\tc")[1:]) - 2
    check("stdin block retried", (out, rc, err.count("retrying")),
          (f"{c0}\nOK\n{c0 + 2}\n{c0 + 2}\nOK\n{c0 + 2}\n", 0, 1))

    p = Proxy(srv.port, 1)
    out, err, rc = run(p.my_port, stdin="BEGIN\nINCR c\nCOMMIT\nDEPTH\n")
    check("no retry by default", (out.splitlines()[-2:], rc, err), (["ERR conflict", "0"], 0, ""))

    a.close(); srv.stop()
    print("FAILED: " + ", ".join(fails) if fails else "all passed")
    sys.exit(1 if fails else 0)

main()
