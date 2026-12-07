#!/usr/bin/env python3
"""Reference model of vitakv, used for differential fuzzing.

    model.py gen SEED N     > cmds.in     # random command script
    model.py run < cmds.in  > expected    # what vitakv should print

Python dicts keep insertion order, matching the store's KEYS order
(overwrite keeps position, delete removes, re-insert appends).
"""
import random
import sys


def run(lines):
    cur, saved, snaps, nxt, out = {}, [], {}, 1, []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        verb, rest = parts[0].upper(), (parts[1].strip() if len(parts) > 1 else "")
        words = rest.split(None, 1)
        w1 = words[0] if words else ""
        w2 = words[1].strip() if len(words) > 1 else ""
        if verb == "SET":
            if not w1:
                out.append("ERR usage: SET key value")
            elif "\t" in w1:
                out.append("ERR key may not contain a tab")
            else:
                cur[w1] = w2
                out.append("OK")
        elif verb == "GET":
            out.append(cur.get(w1, "(nil)"))
        elif verb == "DEL":
            if w1 in cur:
                del cur[w1]
                out.append("OK")
            else:
                out.append("ERR not found")
        elif verb == "COUNT":
            out.append(str(len(cur)))
        elif verb == "KEYS":
            out.append("\n".join(cur) if cur else "(empty)")
        elif verb == "SNAPSHOT":
            snaps[nxt] = dict(cur)
            out.append(f"SNAPSHOT {nxt}")
            nxt += 1
        elif verb in ("SGET", "RESTORE"):
            try:
                sid = int(w1) if w1.isdigit() else None
            except ValueError:
                sid = None
            if sid is None:
                out.append("ERR bad snapshot id")
            elif sid not in snaps:
                out.append("ERR no such snapshot")
            elif verb == "SGET":
                k = w2.split(None, 1)[0] if w2 else ""
                out.append(snaps[sid].get(k, "(nil)"))
            else:
                cur = dict(snaps[sid])
                out.append("OK")
        elif verb == "BEGIN":
            saved.append(dict(cur))
            out.append("OK")
        elif verb == "COMMIT":
            if saved:
                saved.pop()
                out.append("OK")
            else:
                out.append("ERR no transaction")
        elif verb == "ROLLBACK":
            if saved:
                cur = saved.pop()
                out.append("OK")
            else:
                out.append("ERR no transaction")
        elif verb == "DEPTH":
            out.append(str(len(saved)))
        elif verb == "QUIT":
            break
        else:
            out.append("ERR unknown command")
    return out


def gen(seed, n):
    r = random.Random(seed)
    keys = [f"k{i}" for i in range(6)] + ["ключ", "คีย์"]
    vals = ["v", "hello world", "", "x  y", "🙂", "1", "ก ข"]
    cmds = []
    for _ in range(n):
        c = r.choices(
            ["SET", "GET", "DEL", "SNAPSHOT", "SGET", "RESTORE", "BEGIN",
             "COMMIT", "ROLLBACK", "COUNT", "KEYS", "DEPTH"],
            [30, 20, 10, 6, 8, 4, 8, 6, 6, 2, 3, 1])[0]
        k, v, sid = r.choice(keys), r.choice(vals), r.randint(1, 8)
        cmds.append({"SET": f"SET {k} {v}", "GET": f"GET {k}", "DEL": f"DEL {k}",
                     "SGET": f"SGET {sid} {k}", "RESTORE": f"RESTORE {sid}"}.get(c, c))
    return cmds


if __name__ == "__main__":
    if sys.argv[1] == "gen":
        print("\n".join(gen(int(sys.argv[2]), int(sys.argv[3]))))
    else:
        print("\n".join(run(sys.stdin.read().split("\n"))))
