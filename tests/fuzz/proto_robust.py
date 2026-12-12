#!/usr/bin/env python3
"""Protocol and concurrency fuzzer for vitakv-server (#23).

The server must never crash or hang, must send exactly one reply per
non-empty request line, and must keep serving the other clients. Parts:

  A. concurrent model streams: CLIENTS threads, each with its own key prefix
     and its own tests/fuzz/proto_model.py instance, pipeline random scripts
     of every command (tests/fuzz/proto_fuzz.gen) with random framing: CRLF
     endings, empty lines (no reply), batches split at random byte offsets,
     sometimes one byte per send. Every reply is compared with the model.
  B. malformed lines, each checked exactly against PROTOCOL.md: empty lines,
     CRLF, space and tab framing, unknown verbs, wrong argument counts,
     invalid UTF-8, NUL bytes, lines of exactly 1 MiB, 1 MiB - 1 and
     1 MiB + 1 (ERR line too long and close), 2 MiB without LF.
  C. random garbage: lines of random bytes (tabs, CR, NUL, invalid UTF-8,
     verbs) with a PING sentinel; replies must be well-formed and one per
     line. Then kill -9 and restart: the WAL with that data must replay.
  CR inside a line must get ERR request may not contain CR; the 1 MiB limit
  excludes a CRLF ending too.
  D. disconnects: mid-line (the partial command must not run), mid-
     transaction (rolled back, no conflict left behind), with thousands of
     unread replies queued.
  E. many connections (MANY, default 200): each PINGs; INFO clients goes up
     and back down. With MANY > 1022 (opt-in) the first 1022 are served and
     every later connection gets ERR max clients reached and is closed (#79);
     afterwards the slots are freed and a new client is served.
  After closing, INFO clients is polled for up to 60 s (fds take a few
  seconds to come back, ~9 s in the interpreter).
  F. a pipeline of 20000 PINGs in one send.

A canary connection PINGs between the parts. Per-reply waits are recorded;
MAX_WAIT_MS=N turns a longer wait into a failure (server fairness).

  proto_robust.py --server "CMD" [--seed S] [--rounds 3] [--clients 6] [--ops 300]
                  [--many 200] [--garbage 300] [--max-wait-ms N] [--artifacts DIR]
Usually via tests/fuzz/run_robust_fuzz.sh (env VITAC MODE OPT ITERATIONS SEED).
"""
import argparse, os, random, re, shutil, socket, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proto_model import Model
from proto_fuzz import Server, gen, commits

MiB = 1048576
GLOBAL = {"KEYS", "COUNT", "SCAN", "SNAPSHOT", "SGET", "RESTORE", "SAVE", "LOAD", "INFO", "QUIT", "SYNC", "ACK"}
KEYED = {"SET", "GET", "DEL", "TYPE", "INCR", "DECR", "INCRBY", "DECRBY", "LPUSH", "RPUSH", "LPOP", "RPOP",
         "LLEN", "LRANGE", "HSET", "HDEL", "HGET", "HGETALL", "HLEN", "SADD", "SREM", "SISMEMBER", "SMEMBERS",
         "SCARD", "EXPIRE", "PEXPIRE", "TTL", "PTTL", "PERSIST"}
REPLY_RE = re.compile(rb"^(OK|PONG|NIL|ERR .*|=.*|\*\d+)$", re.S)
MAXW = {"value": 0.0, "who": ""}
LOCK = threading.Lock()
RESULTS = {"fail": [], "xfail": [], "xpass": [], "ok": 0}


def note_wait(who, dt):
    with LOCK:
        if dt > MAXW["value"]:
            MAXW["value"], MAXW["who"] = dt, who


def fail(msg):
    with LOCK:
        RESULTS["fail"].append(msg)
    print("FAIL", msg, flush=True)


def check(name, got, want, known=None):
    """known: text of a known issue with its expected behaviour. Known issues
    are non-strict: a mismatch is XFAIL and a match is XPASS; neither fails
    the run, so a server fix can land without changing the test."""
    if got == want:
        if known:
            RESULTS["xpass"].append(name); print(f"XPASS {name} (known issue fixed? {known})", flush=True)
        else:
            RESULTS["ok"] += 1
        return True
    if known:
        RESULTS["xfail"].append(name)
        print(f"XFAIL {name}: {known}; got {got!r}", flush=True)
        return False
    fail(f"{name}: want {want!r}, got {got!r}")
    return False


class Raw:
    """A socket that reads replies as bytes (one reply = header + N lines)."""

    def __init__(self, port, timeout):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buf = b""

    def send(self, b):
        self.s.sendall(b)

    def line(self):
        while b"\n" not in self.buf:
            d = self.s.recv(1 << 16)
            if not d:
                raise EOFError("connection closed")
            self.buf += d
        x, _, self.buf = self.buf.partition(b"\n")
        return x

    def reply(self):
        first = self.line()
        out = [first]
        if first.startswith(b"*") and first[1:].isdigit():
            out += [self.line() for _ in range(int(first[1:]))]
        return b"\n".join(out) + b"\n"

    def closed(self, wait=5.0):
        """True if the server closes the connection (after any buffered data)."""
        self.s.settimeout(wait)
        try:
            while True:
                d = self.s.recv(1 << 16)
                if not d:
                    return True
                self.buf += d
        except (socket.timeout, OSError) as e:
            return isinstance(e, ConnectionResetError)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def ping(port, timeout, who="canary"):
    t0 = time.time()
    c = Raw(port, timeout)
    c.send(b"PING\n")
    try:
        r = c.reply()
    except (EOFError, OSError) as e:
        r = repr(e).encode()
    c.close()
    note_wait(who, time.time() - t0)
    return r


# ---- A: concurrent model streams ------------------------------------------

def prefixed(line, pre):
    f = line.split("\t")
    if f[0].upper() in KEYED and len(f) > 1 and f[1]:
        f[1] = pre + f[1]
    return "\t".join(f)


def stream(args, port, seed, rnd, i, files):
    r = random.Random(f"{seed}:robust:{rnd}:{i}")
    pre = f"r{rnd}c{i}:"
    script = [prefixed(x, pre) for x in gen(r, args.ops, files)
              if x == "SLEEP" or x.split("\t", 1)[0].upper() not in GLOBAL]
    m = Model(data_dir="x")
    conn = m.connect()
    c = Raw(port, args.timeout)
    pos = 0
    try:
        while pos < len(script):
            if script[pos] == "SLEEP":
                time.sleep(0.25)
                m.expire_volatile()
                pos += 1
                continue
            batch = []
            while pos < len(script) and script[pos] != "SLEEP" and len(batch) < r.randint(1, 40):
                batch.append(script[pos]); pos += 1
            now = int(time.time() * 1000)
            wants = []
            data = b""
            for line in batch:
                if r.random() < 0.05:
                    data += r.choice([b"\n", b"\r\n"])          # empty line: no reply
                data += line.encode() + (b"\r\n" if r.random() < 0.3 else b"\n")
                w = m.exec(conn, line, now)
                if w is not None:
                    wants.append((line, w))
            # send in random pieces (partial lines across sends)
            mode = r.random()
            if mode < 0.1:
                for k in range(len(data)):
                    c.send(data[k:k + 1])
            elif mode < 0.5:
                cuts = sorted(r.sample(range(1, max(2, len(data))), min(5, max(0, len(data) - 2))))
                prev = 0
                for cut in cuts + [len(data)]:
                    c.send(data[prev:cut]); prev = cut
                    time.sleep(0.0005)
            else:
                c.send(data)
            for line, w in wants:
                t0 = time.time()
                try:
                    got = c.reply().decode("utf-8", "replace")
                except (socket.timeout, EOFError, OSError) as e:
                    got = f"<{e!r}>"
                note_wait(f"stream {i}", time.time() - t0)
                if not w.matches(got):
                    fail(f"A round {rnd} client {i} (SEED={args.seed}): {line!r}\n  want {w!r}\n  got  {got!r}")
                    return
                RESULTS["ok"] += 1
    finally:
        c.close()


def part_a(args, port, rnd, files):
    ts = [threading.Thread(target=stream, args=(args, port, args.seed, rnd, i, files)) for i in range(args.clients)]
    for t in ts:
        t.start()
    while any(t.is_alive() for t in ts):
        check(f"A round {rnd}: canary answers while streams run", ping(port, args.timeout), b"PONG\n")
        time.sleep(0.2)
    for t in ts:
        t.join()


# ---- B: malformed lines --------------------------------------------------

def exchange(port, timeout, data, n):
    """Send data on a new connection, read n replies, return (replies, closed?)."""
    c = Raw(port, timeout)
    c.send(data)
    out = []
    try:
        for _ in range(n):
            out.append(c.reply())
    except (EOFError, OSError) as e:
        out.append(f"<{type(e).__name__}>".encode())
    c.close()
    return out


def part_b(args, port):
    T = lambda *f: "\t".join(f).encode()
    U = b"ERR unknown command\n"
    CRERR = b"ERR request may not contain CR\n"
    cases = [
        ("empty lines get no reply", b"\n\n\r\n\nPING\n", [b"PONG\n"], None),
        ("CRLF", T("SET", "b:crlf", "1") + b"\r\n" + T("GET", "b:crlf") + b"\r\n", [b"OK\n", b"=1\n"], None),
        ("spaces are not separators", b"SET b:a 1\nGET b:a\n", [U, U], None),
        ("leading tab = empty verb", b"\tGET\n", [U], None),
        ("tab only", b"\t\n", [U], None),
        ("lowercase verb", T("ping") + b"\n", [b"PONG\n"], None),
        ("unknown verb", b"FROB\tx\n", [U], None),
        ("verb with trailing tab", b"PING\t\n", [b"PONG\n"], None),
        ("double tab = empty key", T("GET", "") + b"\n", [b"ERR usage: GET key\n"], None),
        ("SET value keeps tabs", T("SET", "b:tv", "a", "", "b") + b"\n" + T("GET", "b:tv") + b"\n",
         [b"OK\n", b"=a\t\tb\n"], None),
        ("SET empty value", T("SET", "b:ev", "") + b"\n" + T("GET", "b:ev") + b"\n", [b"OK\n", b"=\n"], None),
        ("wrong arg count GET", T("GET", "a", "b") + b"\n", [b"ERR usage: GET key\n"], None),
        ("wrong arg count SET", T("SET", "a") + b"\n", [b"ERR usage: SET key value\n"], None),
        ("wrong arg count HSET", T("HSET", "h", "f") + b"\n", [b"ERR usage: HSET key field value [field value ...]\n"], None),
        ("NUL byte in a value", T("SET", "b:nul", "A\x00B") + b"\n" + T("GET", "b:nul") + b"\n", [b"OK\n", b"=A\x00B\n"], None),
        ("invalid UTF-8 value", b"SET\tb:u\t\xff\xfe\nGET\tb:u\n", [b"ERR request is not UTF-8\n", b"NIL\n"], None),
        ("invalid UTF-8 verb", b"\xffGET\nPING\n", [b"ERR request is not UTF-8\n", b"PONG\n"], None),
        ("truncated UTF-8 key", b"GET\t\xd0\nPING\n", [b"ERR request is not UTF-8\n", b"PONG\n"], None),
        # CR inside a line: ERR request may not contain CR, not run, connection stays open (PROTOCOL.md).
        ("CR inside a key is rejected, connection stays open", T("SET", "b:k\rx", "v") + b"\nPING\n",
         [CRERR, b"PONG\n"], None),
        ("CR inside a value is rejected", T("SET", "b:cr", "a\rb") + b"\nPING\n" + T("GET", "b:cr") + b"\n",
         [CRERR, b"PONG\n", b"NIL\n"], None),
        ("CR at the end of a line before CRLF", b"PING\r\r\nPING\n", [CRERR, b"PONG\n"], None),
        ("invalid UTF-8 line is skipped, connection stays open (PROTOCOL error table)",
         b"\xff\nSET\tb:u8\t\xc3(\nPING\n" + T("TYPE", "b:u8") + b"\n",
         [b"ERR request is not UTF-8\n", b"ERR request is not UTF-8\n", b"PONG\n", b"=none\n"], None),
    ]
    for name, data, want, known in cases:
        got = exchange(port, args.timeout, data, len(want))
        check(f"B {name}", got, want, known)
    # 1 MiB boundaries (the limit does not count the line ending)
    for name, size, ok in (("exactly 1 MiB", MiB, True), ("1 MiB - 1", MiB - 1, True), ("1 MiB + 1", MiB + 1, False)):
        line = b"SET\tb:big\t" + b"x" * (size - 10)
        assert len(line) == size
        c = Raw(port, args.timeout)
        c.send(line + b"\nGET\tb:big\n")
        try:
            got = c.reply()
            if ok:
                v = c.reply()
                check(f"B {name}: value back", len(v), size - 10 + 2)
            else:
                check(f"B {name}: connection closed", c.closed(), True)
        except (EOFError, OSError) as e:
            got = repr(e).encode()
        c.close()
        check(f"B {name}", got, b"OK\n" if ok else b"ERR line too long\n")
    # The limit excludes the line ending, CRLF too.
    got = exchange(port, args.timeout, b"SET\tb:big\t" + b"x" * (MiB - 10) + b"\r\nPING\n", 2)
    check("B exactly 1 MiB + CRLF", got, [b"OK\n", b"PONG\n"])
    c = Raw(port, args.timeout)
    c.send(b"SET\tb:bigc\t" + b"x" * (MiB - 9) + b"\r\n")
    try:
        got = c.reply()
        check("B 1 MiB + 1 + CRLF: connection closed", c.closed(), True)
    except (EOFError, OSError) as e:
        got = repr(e).encode()
    c.close()
    check("B 1 MiB + 1 + CRLF", got, b"ERR line too long\n")
    # The rejected command with a CR in its key was not run (KEYS can't ask
    # for that key directly: the CR would be rejected again).
    keys = exchange(port, args.timeout, b"KEYS\n", 1)[0]
    check("B CR in key: key not stored", b"b:k\rx" in keys, False)
    c = Raw(port, args.timeout)
    try:
        c.send(b"y" * (2 * MiB))
        got = c.reply()
    except (EOFError, OSError) as e:
        got = repr(e).encode()
    c.close()
    check("B 2 MiB without LF", got, b"ERR line too long\n")
    check("B canary after malformed", ping(port, args.timeout), b"PONG\n")


# ---- C: random garbage ---------------------------------------------------

PIECES = [b"\t", b"\t", b"\r", b"\x00", b"\xff", b"\xc3", b"\xe0\xa4", b" ", b"a", b"k", b"1", b"-", b"*", b"=",
          b"\xe0\xb8\x81", b"\xf0\x9f\x99\x82", b"SET", b"GET", b"DEL", b"LPUSH", b"HSET", b"SADD", b"INCR",
          b"EXPIRE", b"BEGIN", b"COMMIT", b"ROLLBACK", b"SCAN", b"TTL", b"9223372036854775807", b"PING"]


def garbage_line(r):
    while True:
        line = b"".join(r.choice(PIECES) for _ in range(r.randint(0, 12)))
        verb = line.split(b"\t", 1)[0].strip(b"\r").decode("utf-8", "replace").upper()
        if verb not in ("QUIT", "SAVE", "LOAD", "SYNC", "ACK", "RESTORE"):
            return line


def part_c(args, srv_factory, rnd):
    srv = srv_factory()
    r = random.Random(f"{args.seed}:garbage:{rnd}")
    c = Raw(srv.port, args.timeout)
    sent = 0
    sentinel = b"TYPE\t__sentinel__\n"
    for _ in range(args.garbage):
        line = garbage_line(r)
        body = line[:-1] if line.endswith(b"\r") else line
        expect = 0 if body == b"" else 1          # empty line: no reply
        c.send(line + b"\n" + sentinel)
        got = []
        try:
            while len(got) <= expect + 1:
                x = c.reply()
                if x == b"=none\n" and len(got) == expect:
                    break
                got.append(x)
        except (EOFError, OSError) as e:
            fail(f"C round {rnd} (SEED={args.seed}): {line!r}: {e!r}")
            break
        sent += 1
        bad = [x for x in got if not REPLY_RE.match(x.split(b"\n", 1)[0])]
        if len(got) != expect or bad:
            fail(f"C round {rnd} (SEED={args.seed}): {line!r}: want {expect} reply, got {got!r}")
            break
    c.close()
    check(f"C round {rnd}: server alive after {sent} garbage lines", srv.alive(), True)
    srv.kill()
    srv = srv_factory()
    check(f"C round {rnd}: restart replays the WAL", ping(srv.port, args.timeout), b"PONG\n")
    srv.kill()


# ---- D: disconnects ------------------------------------------------------

def part_d(args, port):
    c = Raw(port, args.timeout)
    c.send(b"SET\td:partial\tnever")          # no LF
    time.sleep(0.1)
    c.close()
    time.sleep(0.1)
    check("D disconnect mid-line: command not run", exchange(port, args.timeout, b"GET\td:partial\n", 1), [b"NIL\n"])
    c = Raw(port, args.timeout)
    c.send(b"BEGIN\nSET\td:tx\tmine\nRPUSH\td:txl\tx\n")
    for _ in range(3):
        c.reply()
    c.close()
    time.sleep(0.1)
    got = exchange(port, args.timeout, b"GET\td:tx\nTYPE\td:txl\nBEGIN\nSET\td:tx\tother\nCOMMIT\n", 5)
    check("D disconnect mid-transaction: rolled back, no conflict", got,
          [b"NIL\n", b"=none\n", b"OK\n", b"OK\n", b"OK\n"])
    c = Raw(port, args.timeout)
    c.send(b"BEGIN\nSET\td:tx2\tx\nCOMM")      # mid-line inside a transaction
    c.reply(); c.reply()
    c.close()
    time.sleep(0.1)
    check("D disconnect mid-COMMIT line", exchange(port, args.timeout, b"GET\td:tx2\n", 1), [b"NIL\n"])
    c = Raw(port, args.timeout)
    c.send(b"PING\n" * 5000 + b"KEYS\n" * 200)
    c.close()                                  # thousands of unread replies
    time.sleep(0.2)
    check("D canary after unread replies", ping(port, args.timeout), b"PONG\n")


# ---- E, F ------------------------------------------------------------------

def info_clients(port, timeout):
    c = Raw(port, timeout)
    c.send(b"INFO\n")
    r = c.reply().decode()
    c.close()
    m = re.search(r"=clients\t(\d+)", r)
    return int(m.group(1)) if m else -1


MAX_CLIENTS = 1022   # PROTOCOL.md: further connections get ERR max clients reached (#79)


def read_rest(c, wait):
    """Everything left on the connection until the server closes it:
    (bytes, closed). A reset counts as closed."""
    c.s.settimeout(wait)
    try:
        while True:
            d = c.s.recv(1 << 16)
            if not d:
                return c.buf, True
            c.buf += d
    except ConnectionResetError:
        return c.buf, True
    except (socket.timeout, OSError):
        return c.buf, False


def read_until_info(c):
    """The INFO reply on an existing connection (header + its lines)."""
    return c.reply()


def part_e(args, port):
    n = args.many
    limit = MAX_CLIENTS
    if n <= limit:
        conns = []
        try:
            for _ in range(n):
                conns.append(Raw(port, args.timeout))
            for c in conns:
                c.send(b"PING\n")
            got = [c.reply() for c in conns]
            check(f"E {n} connections all answered", got.count(b"PONG\n"), n)
            check(f"E INFO clients with {n} open", info_clients(port, args.timeout), n + 1)
        except (OSError, EOFError) as e:
            fail(f"E {n} connections: {e!r}")
        for c in conns:
            c.close()
    else:
        # Past the limit (opt-in, MANY>=1000): the first 1022 connections are
        # served, every later one gets exactly ERR max clients reached and is
        # closed. Half of the refused ones send a PING first (unread data, so
        # the close may be a reset), half send nothing.
        served, refused = [], []
        try:
            for i in range(n):
                c = Raw(port, args.timeout)
                if i < limit:
                    served.append(c)
                else:
                    refused.append((i - limit, c))
            for c in served:
                c.send(b"PING\n")
            got = [c.reply() for c in served]
            check(f"E {n} connections: first {limit} answered PONG", got.count(b"PONG\n"), limit)
            # A new connection would be refused now, so ask on an existing one.
            served[1].send(b"INFO\n")
            m = re.search(rb"=clients\t(\d+)", read_until_info(served[1]))
            check(f"E INFO clients at the limit", int(m.group(1)) if m else -1, limit)
            results = []
            for k, c in refused:
                if k % 2 == 0:
                    try:
                        c.send(b"PING\n")
                    except OSError:
                        pass
                results.append(read_rest(c, 20.0))
                c.close()
            bad = [(k, r) for (k, _), r in zip(refused, results) if r != (b"ERR max clients reached\n", True)]
            check(f"E {len(refused)} connections past {limit} refused with ERR max clients reached and closed",
                  bad[:3], [])
            # Existing clients still work.
            served[0].send(b"PING\n"); served[-1].send(b"SET\te:full\t1\n")
            check("E existing clients still served while full", (served[0].reply(), served[-1].reply()),
                  (b"PONG\n", b"OK\n"))
        except (OSError, EOFError) as e:
            fail(f"E {n} connections: {e!r}")
        for c in served:
            c.close()
        for _, c in refused:
            c.close()
    # Closing frees the slots: INFO clients back to 1 (fds can take a few
    # seconds, ~9 s in the interpreter), and a new client is served.
    t0 = time.time()
    deadline = t0 + 60
    last = None
    while time.time() < deadline:
        try:
            last = info_clients(port, 30.0)
        except (OSError, EOFError) as e:
            last = repr(e)
        if last == 1:
            break
        time.sleep(0.2)
    check(f"E INFO clients back to 1 after closing (after {time.time() - t0:.1f}s)", last, 1)
    check("E new client served after freeing slots", ping(port, args.timeout), b"PONG\n")
    time.sleep(0.2)


def part_f(args, port):
    n = 20000
    c = Raw(port, args.timeout)
    t0 = time.time()
    c.send(b"PING\n" * n)
    cnt = 0
    try:
        for _ in range(n):
            cnt += c.reply() == b"PONG\n"
    except (OSError, EOFError):
        pass
    c.close()
    check(f"F pipeline of {n} PINGs", cnt, n)
    print(f"  F: {n} PINGs in {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--clients", type=int, default=6)
    ap.add_argument("--ops", type=int, default=300)
    ap.add_argument("--many", type=int, default=200)
    ap.add_argument("--garbage", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--max-wait-ms", type=float, default=0)
    ap.add_argument("--artifacts", default="")
    args = ap.parse_args()
    args.seed = args.seed if args.seed is not None else random.randrange(1 << 31)
    print(f"robust_fuzz: SEED={args.seed} rounds={args.rounds} clients={args.clients} ops={args.ops} many={args.many}",
          flush=True)
    work = tempfile.mkdtemp(prefix="vkv-robust-")
    files = os.path.join(work, "files"); os.makedirs(files)
    data = os.path.join(work, "data")
    log = os.path.join(work, "server.log")
    t0 = time.time()
    srv = Server(args.server, data, log)
    try:
        for rnd in range(1, args.rounds + 1):
            part_a(args, srv.port, rnd, files)
            print(f"  A round {rnd} done ({time.time() - t0:.1f}s)", flush=True)
        part_b(args, srv.port)
        part_d(args, srv.port)
        part_e(args, srv.port)
        part_f(args, srv.port)
        check("server alive at the end", srv.alive(), True)
    except Exception as e:
        fail(f"harness error: {e!r}")
    rc, errlog = srv.kill()
    if rc not in (-9, 0):
        fail(f"server exit {rc}: {errlog[-500:]}")
    try:
        for rnd in range(1, args.rounds + 1):
            part_c(args, lambda: Server(args.server, os.path.join(work, "gdata"), log), rnd)
    except Exception as e:
        fail(f"harness error in C: {e!r}")
    print(f"robust_fuzz: max wait for one reply {MAXW['value'] * 1000:.0f} ms ({MAXW['who']})", flush=True)
    if args.max_wait_ms and MAXW["value"] * 1000 > args.max_wait_ms:
        fail(f"a reply took {MAXW['value'] * 1000:.0f} ms > MAX_WAIT_MS={args.max_wait_ms:.0f} ({MAXW['who']})")
    bad = len(RESULTS["fail"])
    print(f"robust_fuzz: {RESULTS['ok']} checks ok, {bad} failed, {len(RESULTS['xfail'])} xfail (known), "
          f"{len(RESULTS['xpass'])} xpass, {time.time() - t0:.1f}s (SEED={args.seed})", flush=True)
    if bad and args.artifacts:
        dst = os.path.join(args.artifacts, f"robust-seed{args.seed}")
        shutil.copytree(work, dst, dirs_exist_ok=True)
        with open(os.path.join(dst, "REPRO.txt"), "w") as fh:
            fh.write(f"SEED={args.seed}\n{commits()}argv={' '.join(sys.argv)}\n" + "\n".join(RESULTS["fail"]) + "\n")
        print(f"  artifacts: {dst}")
    shutil.rmtree(work, ignore_errors=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
