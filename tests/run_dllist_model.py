"""DLList edits (set, remove_at, append) against a plain model: a Python list and a focus position. Random sequences
of edits must give the same items, focus and counts, and the same focus after removing the focus. Run: python3 tests/run_dllist_model.py"""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from moxie.values import DLListV, dl_set_at, dl_remove_at, dl_append

def check(d, items, fi):
    got = d.items
    ok = got == items and d.count == len(items)
    if fi is None:
        ok = ok and not d.has_focus
    else:
        ok = ok and d.has_focus and d.nb == fi and d.focus == items[fi]
    return ok

def model_remove(items, fi, i):
    items = items[:i] + items[i + 1:]
    if fi is None:
        return items, None
    if i < fi:
        return items, fi - 1
    if i == fi:
        if fi < len(items):
            return items, fi
        return items, (fi - 1 if fi > 0 else None)
    return items, fi

rng = random.Random(7)
bad = 0
runs = 300
for run in range(runs):
    n = rng.randint(0, 8)
    items = [rng.randint(0, 99) for _ in range(n)]
    fi = rng.randrange(n) if n else None
    d = DLListV.of(items, None) if items else DLListV([], None, [], False, 0)
    if fi is not None and fi != 0:
        d = DLListV(list(reversed(items[:fi])), items[fi], items[fi + 1:], True, None)
    for step in range(12):
        op = rng.choice(["set", "remove", "append"])
        if op == "set" and items:
            i = rng.randrange(len(items)); v = rng.randint(100, 199)
            d = dl_set_at(d, i, v); items = items[:i] + [v] + items[i + 1:]
        elif op == "remove" and items:
            i = rng.randrange(len(items))
            d = dl_remove_at(d, i); items, fi = model_remove(items, fi, i)
        elif op == "append":
            extra = [rng.randint(200, 299) for _ in range(rng.randint(1, 2))]
            d = dl_append(d, extra, 10**6)
            if fi is None and extra:
                fi = 0
            items = items + extra
        if not check(d, items, fi):
            bad += 1
            print("FAIL run", run, "step", step, op, "model", items, fi, "got", d.items)
            break
print("dllist model checks bad", bad, "of", runs, "runs")
sys.exit(1 if bad else 0)
