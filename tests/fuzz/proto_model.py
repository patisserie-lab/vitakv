#!/usr/bin/env python3
"""Reference model of vitakv-server (PROTOCOL.md v1, M3 types and TTL, M4 SCAN
and snapshot isolation).

Used by the protocol fuzzers (tests/fuzz/proto_fuzz.py for #31,
tests/fuzz/proto_isolation.py for #35) and the server kill -9 test.

    m = Model(data_dir="...")
    c = m.connect()
    want = m.exec(c, "SET\ta\t1", now_ms)   # -> Reply
    want.matches("OK\n")

It follows the code's documented semantics, not an idealised Redis:
  * Each connection has its own transaction (view + write-set). The
    outermost BEGIN takes the committed store and the commit counter.
    The outermost COMMIT first checks for write-write conflicts (M4,
    first committer wins): if a key in the write-set (any key, when it holds
    a CLEAR) was changed by a commit after BEGIN, or the whole store was
    replaced (RESTORE/LOAD) after BEGIN, it replies ERR conflict and the
    transaction is aborted. Otherwise it re-runs the recorded write
    operations, in order, on the committed store *at commit time*; an
    operation that fails then makes COMMIT reply its error, nothing is
    applied, the transaction stays open. A plain write outside a
    transaction is a commit of its key; so is a key expiring (#72).
    Read-only transactions always commit.
  * Only write commands that changed the view are recorded (like
    proto.vita's `write`), RESTORE/LOAD inside a transaction record CLEAR
    plus one PUT per key.
  * KEYS order is insertion order: overwrite keeps position, delete removes,
    re-insert appends (Python dicts do the same).
  * Expiry: entries keep an absolute deadline (ms). Long deadlines (the
    fuzzers use >= 1 h) never pass during a run; TTL/PTTL replies are
    checked against a range of +-slack. Short deadlines are marked
    `vol` ("volatile"): the generators never touch such a key again until a
    SLEEP barrier, where expire_volatile() drops them everywhere.
"""
import copy
import re

MAX = 9223372036854775807
MIN = -MAX - 1
WRONG = "wrong type"
SLACK_MS = 120000


class Entry:
    __slots__ = ("kind", "val", "exp", "vol")

    def __init__(self, kind, val, exp=0, vol=False):
        self.kind, self.val, self.exp, self.vol = kind, val, exp, vol

    def copy(self):
        return Entry(self.kind, copy.copy(self.val) if self.kind != "hash" else [list(p) for p in self.val],
                     self.exp, self.vol)

    def __repr__(self):
        return f"Entry({self.kind!r}, {self.val!r}, {self.exp}, {self.vol})"

    def items(self):
        """Elements as stored (hash: field, value, field, value, ...)."""
        if self.kind == "hash":
            return [x for p in self.val for x in p]
        return list(self.val)


def clone(store):
    return {k: e.copy() for k, e in store.items()}


def parse_int(t):
    """ops::parse_int: canonical decimal i64 only."""
    try:
        n = int(t, 10)
    except ValueError:
        return None
    if str(n) != t or n < MIN or n > MAX:
        return None
    return n


class Reply:
    """Expected reply: a list of lines (with '\\n'); a line may instead be
    a ("range", prefix, lo, hi) tuple for time-dependent integers."""

    def __init__(self, lines, close=False):
        self.lines, self.close = lines, close

    def nlines(self):
        return len(self.lines)

    def matches(self, got):
        g = got.split("\n")[:-1] if got else []
        if len(g) != len(self.lines):
            return False
        for want, line in zip(self.lines, g):
            if isinstance(want, tuple) and want[0] == "any":
                if not line.startswith(want[1]):
                    return False
            elif isinstance(want, tuple):
                _, pre, lo, hi = want
                if not line.startswith(pre):
                    return False
                n = parse_int(line[len(pre):])
                if n is None or not lo <= n <= hi:
                    return False
            elif want != line + "\n":
                return False
        return True

    def text(self):
        return "".join(w if isinstance(w, str) else (f"{w[1]}<any>\n" if w[0] == "any" else
                       f"{w[1]}<{w[2]}..{w[3]}>\n") for w in self.lines)

    def __repr__(self):
        return repr(self.text())


def R(*lines, close=False):
    return Reply(list(lines), close)


def val(v):
    return R(f"={v}\n")


def err(m):
    return R(f"ERR {m}\n")


def lst(parts):
    return Reply([f"*{len(parts)}\n"] + [f"={p}\n" for p in parts])


class Conn:
    def __init__(self, cid):
        self.id = cid
        self.frames = []   # saved views, one per open BEGIN (outermost first)
        self.view = None   # private view while depth > 0
        self.ops = []      # write-set
        self.marks = []    # len(ops) at each BEGIN
        self.begin_seq = 0  # model.seq at the outermost BEGIN
        self.base = None    # committed store at the outermost BEGIN

    @property
    def depth(self):
        return len(self.frames)


class Res:
    __slots__ = ("store", "reply", "err", "changed")

    def __init__(self, store, reply=None, err="", changed=False):
        self.store, self.reply, self.err, self.changed = store, reply, err, changed


def run_op(s, op, now):
    """ops::run on a copy of store `s`. op is a tuple (verb, key, args...)."""
    verb = op[0]
    if verb == "CLEAR":
        return Res({}, R("OK\n"), changed=True)
    s = clone(s)
    k = op[1]
    e = s.get(k)
    if verb == "SET":
        if e is not None:
            s[k] = Entry("string", op[2])
        else:
            s[k] = Entry("string", op[2])
        return Res(s, R("OK\n"), changed=True)
    if verb == "DEL":
        if e is None:
            return Res(s, R("OK\n"))
        del s[k]
        return Res(s, R("OK\n"), changed=True)
    if verb == "PUT":
        s[k] = op[2].copy()
        return Res(s, R("OK\n"), changed=True)
    if verb == "INCRBY":
        by = parse_int(op[2])
        if by is None:
            return Res(s, err="not an integer")
        if e is not None and e.kind != "string":
            return Res(s, err=WRONG)
        cur = 0
        if e is not None:
            cur = parse_int(e.val)
            if cur is None:
                return Res(s, err="value is not an integer")
        n = cur + by
        if n > MAX or n < MIN:
            return Res(s, err="increment or decrement would overflow")
        exp, vol = (e.exp, e.vol) if e else (0, False)
        s[k] = Entry("string", str(n), exp, vol)
        return Res(s, val(n), changed=True)
    kind = {"LPUSH": "list", "RPUSH": "list", "LPOP": "list", "RPOP": "list",
            "HSET": "hash", "HDEL": "hash", "SADD": "set", "SREM": "set"}.get(verb)
    if kind:
        if e is not None and e.kind != kind:
            return Res(s, err=WRONG)
        old = e.val if e is not None else []
        if verb in ("LPUSH", "RPUSH"):
            new = list(reversed(op[2])) + old if verb == "LPUSH" else old + list(op[2])
            reply = val(len(new))
        elif verb in ("LPOP", "RPOP"):
            if not old:
                return Res(s, R("NIL\n"))
            x = old[0] if verb == "LPOP" else old[-1]
            new = old[1:] if verb == "LPOP" else old[:-1]
            reply = val(x)
        elif verb == "HSET":
            new, added, a = old, 0, op[2]
            for i in range(0, len(a), 2):
                for p in new:
                    if p[0] == a[i]:
                        p[1] = a[i + 1]
                        break
                else:
                    new = new + [[a[i], a[i + 1]]]
                    added += 1
            reply = val(added)
        elif verb == "HDEL":
            new, gone = old, 0
            for f in op[2]:
                for i, p in enumerate(new):
                    if p[0] == f:
                        new = new[:i] + new[i + 1:]
                        gone += 1
                        break
            if gone == 0:
                return Res(s, val(0))
            reply = val(gone)
        else:
            new, count = old, 0
            for m in op[2]:
                if verb == "SADD" and m not in new:
                    new = new + [m]; count += 1
                elif verb == "SREM" and m in new:
                    new = [x for x in new if x != m]; count += 1
            if count == 0:
                return Res(s, val(0))
            reply = val(count)
        if not new:
            s.pop(k, None)
        else:
            exp, vol = (e.exp, e.vol) if e else (0, False)
            s[k] = Entry(kind, new, exp, vol)
        return Res(s, reply, changed=True)
    if verb == "PEXPIREAT":
        at, vol = op[2], op[3]
        if e is None:
            return Res(s, val(0))
        if at <= now:
            del s[k]
        else:
            e.exp, e.vol = at, vol
        return Res(s, val(1), changed=True)
    if verb == "PERSIST":
        if e is None or e.exp == 0:
            return Res(s, val(0))
        e.exp, e.vol = 0, False
        return Res(s, val(1), changed=True)
    raise ValueError(op)


class Model:
    def __init__(self, data_dir="", slack_ms=SLACK_MS):
        self.committed = {}
        self.snaps = {}
        self.next_id = 1
        self.files = {}          # SAVE path -> store copy (server filesystem)
        self.data_dir = data_dir
        self.slack = slack_ms
        self.conns = {}
        self.next_conn = 0
        self.seq = 0             # commits so far
        self.mod = {}            # key -> seq of the last commit that changed it
        self.all_seq = 0         # last commit that replaced the whole store

    def note(self, keys):
        """A commit changed `keys` (None: the whole store)."""
        self.seq += 1
        if keys is None:
            self.all_seq = self.seq
        else:
            for k in keys:
                self.mod[k] = self.seq

    def conflicts(self, c, keys, clear):
        b = c.begin_seq
        if self.all_seq > b:
            return True
        if clear:
            return any(q > b for q in self.mod.values())
        return any(self.mod.get(k, 0) > b for k in keys)

    def fork(self):
        """Cheap independent copy. Stores are never changed in place (every
        write builds a new dict, see run_op/clone), so they are shared."""
        m = copy.copy(self)
        m.snaps, m.files, m.mod = dict(self.snaps), dict(self.files), dict(self.mod)
        m.conns = {}
        for cid, c in self.conns.items():
            d = copy.copy(c)
            d.frames, d.ops, d.marks = list(c.frames), list(c.ops), list(c.marks)
            m.conns[cid] = d
        return m

    # ---- connections ----------------------------------------------------
    def connect(self):
        c = Conn(self.next_conn)
        self.next_conn += 1
        self.conns[c.id] = c
        return c

    def disconnect(self, c):
        """Roll back everything (client went away)."""
        self.abort(c)
        self.conns.pop(c.id, None)

    @staticmethod
    def abort(c):
        c.frames, c.view, c.ops, c.marks, c.base = [], None, [], [], None

    def expire_volatile(self):
        """Short deadlines have passed: drop those keys from the committed
        store. Open transactions keep them: they read as of BEGIN (#72)."""
        dead = [k for k, e in self.committed.items() if e.vol]
        if dead:
            self.note(dead)       # expiry counts as a commit (#72)
            self.committed = {k: e for k, e in self.committed.items() if not e.vol}

    def view(self, c):
        return c.view if c.depth else self.committed

    # ---- helpers ----------------------------------------------------------
    def write(self, c, op, now):
        r = run_op(self.view(c), op, now)
        if r.err:
            return err(r.err)
        if not r.changed:
            return r.reply
        if c.depth:
            c.view = r.store
            c.ops.append(op)
        else:
            self.committed = r.store
            self.note([op[1]])
        return r.reply

    def replace(self, c, st, reply):
        st = clone(st)
        if c.depth:
            c.view = st
            c.ops.append(("CLEAR",))
            for k, e in st.items():
                c.ops.append(("PUT", k, e.copy()))
        else:
            self.committed = st
            self.note(None)
        return reply

    def ttl_reply(self, e, now, unit):
        if e.vol:
            raise AssertionError("generator touched a volatile key")
        left = max(1, e.exp - now)
        lo, hi = max(1, left - self.slack), left + self.slack
        if unit == 1000:
            return Reply([("range", "=", -(-lo // 1000), -(-hi // 1000))])
        return Reply([("range", "=", lo, hi)])

    # ---- one request line (str, no LF; CR already allowed) -----------------
    def exec(self, c, raw, now):
        line = raw[:-1] if raw.endswith("\r") else raw
        if line == "":
            return None                       # no reply
        f = line.split("\t")
        verb = f[0].upper() if f[0].isascii() else f[0]
        n = len(f)
        key = f[1] if n > 1 else ""
        v = self.view(c)

        def usage(u):
            return err(f"usage: {u}")

        if verb == "SET":
            if n < 3 or not key:
                return usage("SET key value")
            return self.write(c, ("SET", key, line.split("\t", 2)[2]), now)
        if verb == "GET":
            if n != 2 or not key:
                return usage("GET key")
            e = v.get(key)
            if e is None:
                return R("NIL\n")
            return err(WRONG) if e.kind != "string" else val(e.val)
        if verb == "DEL":
            if n != 2 or not key:
                return usage("DEL key")
            if key not in v:
                return err("not found")
            return self.write(c, ("DEL", key), now)
        if verb == "TYPE":
            if n != 2 or not key:
                return usage("TYPE key")
            e = v.get(key)
            return val(e.kind if e else "none")
        if verb in ("INCR", "DECR", "INCRBY", "DECRBY"):
            one = verb in ("INCR", "DECR")
            if (one and n != 2) or (not one and n != 3) or not key:
                return usage(f"{verb} key" if one else f"{verb} key n")
            by = "1" if one else f[2]
            if verb in ("DECR", "DECRBY"):
                p = parse_int(by)
                if p is None:
                    return err("not an integer")
                if p == MIN:
                    return err("increment or decrement would overflow")
                by = str(-p)
            return self.write(c, ("INCRBY", key, by), now)
        if verb in ("LPUSH", "RPUSH", "LPOP", "RPOP"):
            push = verb in ("LPUSH", "RPUSH")
            if (push and n < 3) or (not push and n != 2) or not key:
                return usage(f"{verb} key value [value ...]" if push else f"{verb} key")
            return self.write(c, (verb, key, f[2:]) if push else (verb, key), now)
        if verb == "LLEN":
            if n != 2 or not key:
                return usage("LLEN key")
            e = v.get(key)
            if e and e.kind != "list":
                return err(WRONG)
            return val(len(e.val) if e else 0)
        if verb == "LRANGE":
            if n != 4 or not key:
                return usage("LRANGE key start stop")
            a, b = parse_int(f[2]), parse_int(f[3])
            if a is None or b is None:
                return err("not an integer")
            e = v.get(key)
            if e and e.kind != "list":
                return err(WRONG)
            items = e.val if e else []
            ln = len(items)

            def clamp(i):
                j = i + ln if i < 0 else i
                return 0 if j < 0 else (ln if j > ln else j)
            frm = clamp(a)
            if b < 0:
                to = ln if b + 1 == 0 else clamp(b + 1)
            else:
                to = ln if b >= ln else b + 1
            return lst(items[frm:to] if frm < to else [])
        if verb in ("HSET", "HDEL"):
            if n < 3 or not key or (verb == "HSET" and (n < 4 or n % 2 != 0)):
                return usage("HSET key field value [field value ...]" if verb == "HSET" else "HDEL key field [field ...]")
            return self.write(c, (verb, key, f[2:]), now)
        if verb == "HGET":
            if n != 3 or not key:
                return usage("HGET key field")
            e = v.get(key)
            if e and e.kind != "hash":
                return err(WRONG)
            for p in (e.val if e else []):
                if p[0] == f[2]:
                    return val(p[1])
            return R("NIL\n")
        if verb in ("HGETALL", "HLEN"):
            if n != 2 or not key:
                return usage(f"{verb} key")
            e = v.get(key)
            if e and e.kind != "hash":
                return err(WRONG)
            if verb == "HLEN":
                return val(len(e.val) if e else 0)
            return lst(e.items() if e else [])
        if verb in ("SADD", "SREM"):
            if n < 3 or not key:
                return usage(f"{verb} key member [member ...]")
            return self.write(c, (verb, key, f[2:]), now)
        if verb == "SISMEMBER":
            if n != 3 or not key:
                return usage("SISMEMBER key member")
            e = v.get(key)
            if e and e.kind != "set":
                return err(WRONG)
            return val(1 if e and f[2] in e.val else 0)
        if verb in ("SMEMBERS", "SCARD"):
            if n != 2 or not key:
                return usage(f"{verb} key")
            e = v.get(key)
            if e and e.kind != "set":
                return err(WRONG)
            if verb == "SCARD":
                return val(len(e.val) if e else 0)
            return lst(e.val if e else [])
        if verb in ("EXPIRE", "PEXPIRE"):
            if n != 3 or not key:
                return usage("EXPIRE key seconds" if verb == "EXPIRE" else "PEXPIRE key milliseconds")
            d = parse_int(f[2])
            if d is None:
                return err("not an integer")
            unit = 1000 if verb == "EXPIRE" else 1
            if d > 0 and d > (MAX - now) // unit:
                return err("invalid expire time")
            at = 0 if d <= 0 else now + d * unit
            vol = 0 < d * unit < 3600 * 1000
            return self.write(c, ("PEXPIREAT", key, at, vol), now)
        if verb in ("TTL", "PTTL"):
            if n != 2 or not key:
                return usage(f"{verb} key")
            e = v.get(key)
            if e is None:
                return val(-2)
            if e.exp == 0:
                return val(-1)
            return self.ttl_reply(e, now, 1000 if verb == "TTL" else 1)
        if verb == "PERSIST":
            if n != 2 or not key:
                return usage("PERSIST key")
            return self.write(c, ("PERSIST", key), now)
        if verb == "SCAN":
            return scan_reply(list(v), f)
        if verb == "COUNT":
            return val(len(v))
        if verb == "KEYS":
            return lst(list(v))
        if verb == "SNAPSHOT":
            sid = self.next_id
            # Inside a transaction: the committed store as of its BEGIN.
            self.snaps[sid] = clone(c.base if c.depth else self.committed)
            self.next_id += 1
            return val(sid)
        if verb in ("SGET", "RESTORE"):
            if (verb == "SGET" and n != 3) or (verb == "RESTORE" and n != 2):
                return usage("SGET id key" if verb == "SGET" else "RESTORE id")
            t = f[1]
            if not (t.isascii() and t.isdigit()):
                return err("bad snapshot id")
            sid = int(t)
            if sid not in self.snaps:
                return err("no such snapshot")
            snap = self.snaps[sid]
            if verb == "SGET":
                e = snap.get(f[2])
                if e is None:
                    return R("NIL\n")
                return err(WRONG) if e.kind != "string" else val(e.val)
            return self.replace(c, snap, R("OK\n"))
        if verb == "BEGIN":
            if c.depth == 0:
                c.view = clone(self.committed)
                c.base = clone(self.committed)
                c.begin_seq = self.seq
            c.frames.append(clone(c.view))
            c.marks.append(len(c.ops))
            return R("OK\n")
        if verb == "COMMIT":
            if c.depth == 0:
                return err("no transaction")
            if c.depth > 1 or not c.ops:
                c.frames.pop(); c.marks.pop()
                if c.depth == 0:
                    c.view = None
                return R("OK\n")
            keys, clear = [], False
            for op in c.ops:
                if op[0] == "CLEAR":
                    clear = True
                elif op[1] not in keys:
                    keys.append(op[1])
            if self.conflicts(c, keys, clear):
                self.abort(c)
                return err("conflict")
            cur = self.committed
            for op in c.ops:
                r = run_op(cur, op, now)
                if r.err:
                    return err(r.err)
                cur = r.store
            self.committed = cur
            self.note(None if clear else keys)
            self.abort(c)
            return R("OK\n")
        if verb == "ROLLBACK":
            if c.depth == 0:
                return err("no transaction")
            c.view = c.frames.pop()
            c.ops = c.ops[:c.marks.pop()]
            if c.depth == 0:
                c.view = None
            return R("OK\n")
        if verb == "DEPTH":
            return val(c.depth)
        if verb == "SAVE":
            path = line.split("\t", 1)[1] if "\t" in line else ""
            if not path:
                return usage("SAVE path")
            self.files[path] = clone(v)
            return val(len(v))
        if verb == "LOAD":
            path = line.split("\t", 1)[1] if "\t" in line else ""
            if not path:
                return usage("LOAD path")
            if path not in self.files:
                return err("no such file")
            st = self.files[path]
            return self.replace(c, st, val(len(st)))
        if verb == "COMPACT":
            if not self.data_dir:
                return err("no data dir (start with --data DIR)")
            if c.depth:
                return err("not allowed inside a transaction")
            return R("OK\n")
        if verb == "PING":
            return R("PONG\n")
        if verb == "INFO":
            # version and vita_ref are not checked: the server hard-codes them
            # (src/version.vita, src/vita_ref.vita).
            return R("*6\n", ("any", "=version\t"), ("any", "=vita_ref\t"), f"=keys\t{len(self.committed)}\n",
                     f"=clients\t{len(self.conns)}\n", f"=data_dir\t{self.data_dir}\n",
                     f"=sync\t{'always' if self.data_dir else 'off'}\n")
        if verb == "QUIT":
            return R("OK\n", close=True)
        return err("unknown command")


SCAN_USAGE = "SCAN cursor [MATCH pattern] [PREFIX p] [START key] [END key] [COUNT n]"


def cursor_of(key):
    return "k" + key.encode().hex()


def parse_cursor(t):
    """scan::parse_cursor: (True, '') for 0, (False, key), or None if bad."""
    if t == "0":
        return True, ""
    if not t.startswith("k") or len(t.encode()) < 3:
        return None
    try:
        return False, bytes.fromhex(t[1:]).decode("utf-8")
    except ValueError:
        return None


def glob_match(pat, s):
    r"""scan::glob: * any run, ? one character, \x literal x (a trailing \ is itself)."""
    i, rx = 0, ""
    while i < len(pat):
        ch = pat[i]
        if ch == "*":
            rx += ".*"
        elif ch == "?":
            rx += "."
        elif ch == "\\" and i + 1 < len(pat):
            i += 1
            rx += re.escape(pat[i])
        else:
            rx += re.escape(ch)
        i += 1
    return re.fullmatch(rx, s, re.S) is not None


def scan_reply(keys, f):
    """SCAN on the keys of a view (byte order = code point order for str)."""
    if len(f) < 2 or len(f) % 2 != 0:
        return err("usage: " + SCAN_USAGE)
    after = parse_cursor(f[1])
    if after is None:
        return err("bad cursor")
    q = {"MATCH": None, "PREFIX": "", "START": "", "END": None, "COUNT": 10}
    for i in range(2, len(f), 2):
        o = f[i].upper() if f[i].isascii() else f[i]
        if o not in q:
            return err("usage: " + SCAN_USAGE)
        if o == "COUNT":
            n = parse_int(f[i + 1])
            if n is None or not 1 <= n <= 10000:
                return err("COUNT must be 1..10000")
            q["COUNT"] = n
        else:
            q[o] = f[i + 1]
    start, akey = after
    hits = sorted(k for k in keys
                  if (start or k > akey) and k.startswith(q["PREFIX"]) and k >= q["START"]
                  and (q["END"] is None or k < q["END"])
                  and (q["MATCH"] is None or glob_match(q["MATCH"], k)))
    page = hits[:q["COUNT"]]
    cur = cursor_of(page[-1]) if len(hits) > len(page) else "0"
    return lst([cur] + page)


def reply_lines(first):
    """How many more lines follow a reply's first line."""
    return int(first[1:]) if first.startswith("*") else 0


def dump_store(st):
    """Comparable text of a store (sorted keys; expiry shown as has/none)."""
    out = []
    for k in sorted(st):
        e = st[k]
        out.append(f"{k}\t{e.kind}\t{'ttl' if e.exp else '-'}\t{e.items() if e.kind != 'string' else e.val!r}")
    return "\n".join(out)
