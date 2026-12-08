#!/usr/bin/env python3
"""End-to-end tests for vitakv-server (PROTOCOL.md v1).

  server_test.py --server "<cmd that starts vitakv-server>" --cli "<cmd for vitakv-cli>"

Starts the server on 127.0.0.1:0 with a temporary --data dir, then checks
replies over raw sockets and through vitakv-cli, several clients at once,
pipelining, partial lines, the 1 MiB line limit, per-connection
transactions, server-wide snapshots, and recovery from the WAL after a
restart. Exit 0 when everything passes.
"""
import argparse, os, random, shlex, socket, subprocess, sys, tempfile, time

fails = []
def check(name, got, want):
    if got != want:
        fails.append(name)
        print(f"FAIL {name}\n  got:  {got!r}\n  want: {want!r}")
    else:
        print(f"ok   {name}")

class Server:
    def __init__(self, cmd, data):
        self.p = subprocess.Popen(shlex.split(cmd) + ["--port", "0", "--data", data],
                                  stderr=subprocess.PIPE, stdout=subprocess.DEVNULL)
        line = self.p.stderr.readline().decode()
        if "listening on" not in line:
            raise SystemExit(f"server did not start: {line}")
        self.port = int(line.strip().rsplit(":", 1)[1])
    def stop(self, kill=False):
        (self.p.kill if kill else self.p.terminate)()
        self.p.wait(timeout=10)
        self.p.stderr.close()

class Conn:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=30)
        self.f = self.s.makefile("rb")
    def send(self, data):
        self.s.sendall(data if isinstance(data, bytes) else data.encode())
    def line(self):
        return self.f.readline().decode()
    def reply(self):
        r = self.line()
        if r.startswith("*"):
            r += "".join(self.line() for _ in range(int(r[1:])))
        return r
    def cmd(self, text):
        self.send(text + "\n")
        return self.reply()
    def close(self):
        self.f.close(); self.s.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--cli", required=True)
    args = ap.parse_args()
    data = tempfile.mkdtemp(prefix="vkv-server-test-")
    srv = Server(args.server, data)
    port = srv.port

    a, b = Conn(port), Conn(port)
    check("ping", a.cmd("PING"), "PONG\n")
    check("ping lowercase", a.cmd("ping"), "PONG\n")
    check("set", a.cmd("SET\ta\t1"), "OK\n")
    check("get other client", b.cmd("GET\ta"), "=1\n")
    check("value looks like OK", a.cmd("SET\tnote\tOK"), "OK\n")
    check("get =OK", b.cmd("GET\tnote"), "=OK\n")
    check("tabs in value", a.cmd("SET\tt\tx\ty\tz"), "OK\n")
    check("get tabs", b.cmd("GET\tt"), "=x\ty\tz\n")
    check("empty value", a.cmd("SET\te\t"), "OK\n")
    check("get empty", b.cmd("GET\te"), "=\n")
    check("unicode", a.cmd("SET\tคีย์\t🙂"), "OK\n")
    check("get unicode", b.cmd("GET\tคีย์"), "=🙂\n")
    check("missing", b.cmd("GET\tnope"), "NIL\n")
    check("crlf", b.cmd("GET\ta\r"), "=1\n")
    check("del missing", b.cmd("DEL\tnope"), "ERR not found\n")
    check("set usage", b.cmd("SET\tk"), "ERR usage: SET key value\n")
    check("get usage", b.cmd("GET"), "ERR usage: GET key\n")
    check("unknown", b.cmd("FROB\tx"), "ERR unknown command\n")
    check("spaces are not separators", b.cmd("GET a"), "ERR unknown command\n")
    a.send("\n\n")  # empty lines: no reply
    check("count", b.cmd("COUNT"), "=5\n")
    check("keys", b.cmd("KEYS"), "*5\n=a\n=note\n=t\n=e\n=คีย์\n")

    # pipelining and partial lines
    a.send("SET\tp\t1\nGET\tp\nPING\n")
    check("pipelined", a.line() + a.line() + a.line(), "OK\n=1\nPONG\n")
    a.send("GET\t"); time.sleep(0.2); a.send("p\n")
    check("partial line", a.line(), "=1\n")

    # per-connection transactions
    check("begin", a.cmd("BEGIN"), "OK\n")
    check("txn set", a.cmd("SET\tx\t1"), "OK\n")
    check("txn sees own write", a.cmd("GET\tx"), "=1\n")
    check("other client does not see it", b.cmd("GET\tx"), "NIL\n")
    check("depth a", a.cmd("DEPTH"), "=1\n")
    check("depth b", b.cmd("DEPTH"), "=0\n")
    check("rollback", a.cmd("ROLLBACK"), "OK\n")
    check("rolled back", a.cmd("GET\tx"), "NIL\n")
    check("commit without txn", a.cmd("COMMIT"), "ERR no transaction\n")
    check("begin", a.cmd("BEGIN"), "OK\n")
    check("nested begin", a.cmd("BEGIN"), "OK\n")
    check("txn set", a.cmd("SET\ty\t2"), "OK\n")
    check("inner commit", a.cmd("COMMIT"), "OK\n")
    check("not yet visible", b.cmd("GET\ty"), "NIL\n")
    check("outer commit", a.cmd("COMMIT"), "OK\n")
    check("visible after commit", b.cmd("GET\ty"), "=2\n")

    # disconnect rolls back
    c = Conn(port)
    c.cmd("BEGIN"); c.cmd("SET\tz\t3"); c.close(); time.sleep(0.3)
    check("disconnect rolled back", b.cmd("GET\tz"), "NIL\n")

    # server-wide snapshots
    check("snapshot by b", b.cmd("SNAPSHOT"), "=1\n")
    check("a changes", a.cmd("SET\ty\t20"), "OK\n")
    check("sget snapshot from a", a.cmd("SGET\t1\ty"), "=2\n")
    check("restore from a", a.cmd("RESTORE\t1"), "OK\n")
    check("restored", b.cmd("GET\ty"), "=2\n")
    check("bad snapshot", a.cmd("SGET\tabc\ty"), "ERR bad snapshot id\n")
    check("no such snapshot", a.cmd("SGET\t9\ty"), "ERR no such snapshot\n")

    # INFO and QUIT
    info = b.cmd("INFO")
    check("info", info, f"*6\n=version\t2.0.0\n=vita_ref\t41a15b3\n=keys\t7\n=clients\t2\n=data_dir\t{data}\n=sync\talways\n")
    q = Conn(port)
    check("quit", q.cmd("QUIT"), "OK\n")
    check("quit closes", q.s.recv(10), b"")
    q.close()

    # 1 MiB line limit (not counting the LF)
    pre = b"SET\tbig\t"
    lim = Conn(port)
    lim.send(pre + b"x" * (1048576 - len(pre)) + b"\n")
    check("line of exactly 1 MiB", lim.line(), "OK\n")
    lim.send(pre + b"x" * (1048576 - len(pre) + 1) + b"\n")
    check("line over 1 MiB", lim.line(), "ERR line too long\n")
    check("closed after too long", lim.s.recv(10), b"")
    lim.close()
    check("server still up", b.cmd("PING"), "PONG\n")

    # concurrent clients
    n_clients, n_ops = 4, 200
    socks = [socket.create_connection(("127.0.0.1", port), timeout=60) for _ in range(n_clients)]
    for i, s in enumerate(socks):
        s.sendall(b"".join(f"SET\tc{i}.{j}\t{j}\n".encode() for j in range(n_ops)))
    for s in socks:
        f = s.makefile("rb")
        got = [f.readline() for _ in range(n_ops)]
        check_ok = all(g == b"OK\n" for g in got)
        if not check_ok: fails.append("concurrent"); print("FAIL concurrent clients")
        f.close(); s.close()
    base = 8  # a note t e คีย์ p y big
    check("concurrent count", b.cmd("COUNT"), f"={base + n_clients * n_ops}\n")

    # vitakv-cli end to end
    cli = shlex.split(args.cli) + ["--port", str(port)]
    r = subprocess.run(cli + ["GET", "a"], capture_output=True, text=True, timeout=60)
    check("cli GET a", (r.stdout, r.returncode), ("1\n", 0))
    r = subprocess.run(cli + ["--raw", "GET", "missing"], capture_output=True, text=True, timeout=60)
    check("cli raw missing", r.stdout, "NIL\n")
    r = subprocess.run(cli + ["DEL", "missing"], capture_output=True, text=True, timeout=60)
    check("cli ERR exit 1", (r.stdout, r.returncode), ("ERR not found\n", 1))
    r = subprocess.run(cli, input="SET k v\nBEGIN\nSET k w\nGET k\nROLLBACK\nGET k\nKEYS\nQUIT\n",
                       capture_output=True, text=True, timeout=60)
    check("cli session", r.stdout, "OK\nOK\nOK\nw\nOK\nv\na\nnote\nt\ne\nคีย์\np\ny\nbig\n" +
          "".join(f"c{i}.{j}\n" for i in range(n_clients) for j in range(n_ops)) + "k\nOK\n")

    # WAL recovery after kill -9
    a.close(); b.close()
    srv.stop(kill=True)
    srv = Server(args.server, data)
    d = Conn(srv.port)
    check("recovered after kill -9", d.cmd("GET\ty"), "=2\n")
    check("recovered count", d.cmd("COUNT"), f"={base + 1 + n_clients * n_ops}\n")
    d.close()
    srv.stop()
    print(f"\n{len(fails)} failures")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
