"""Checks the persistent map and ordered dict against Python's dict and list: random sets and removals,
old versions kept, insertion order kept, and a replaced key keeps its position."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from moxie.pmap import PMap, PDict, MISSING

bad = 0

def fail(*a):
    global bad
    bad += 1
    if bad <= 10:
        print("FAIL", *a)

random.seed(11)
# PMap against dict, with keys chosen to collide often (small range, and some big ints)
keys_pool = list(range(300)) + [k * (1 << 40) for k in range(50)] + ["s%d" % i for i in range(50)]
snaps = []
for trial in range(30):
    m = PMap()
    model = {}
    for step in range(random.choice([10, 200, 1500])):
        k = random.choice(keys_pool)
        if model and random.random() < 0.35:
            m2 = m.remove(k)
            model.pop(k, None)
            m = m2
        else:
            v = random.randrange(10**6)
            m = m.set(k, v)
            model[k] = v
        if len(m) != len(model):
            fail("len", trial, step, len(m), len(model))
            break
        if step % 53 == 0:
            snaps.append((m, dict(model)))
    for k in keys_pool:
        got = m.get(k)
        want = model.get(k, MISSING)
        if got != want:
            fail("get", trial, k, got, want)
            break
for k, (m, model) in enumerate(snaps):
    for kk in keys_pool[:80]:
        if m.get(kk) != model.get(kk, MISSING):
            fail("old snapshot", k, kk)
            break

# PDict: order of first insertion, replaced key keeps its place, removed keys vanish, reinserted keys go last
for trial in range(30):
    d = PDict()
    order = []
    model = {}
    for step in range(random.choice([5, 60, 400])):
        k = random.choice(keys_pool[:120])
        if model and random.random() < 0.3:
            d = d.remove(k)
            if k in model:
                del model[k]
                order.remove(k)
        else:
            v = random.randrange(10**6)
            d = d.set(k, v)
            if k not in model:
                order.append(k)
            model[k] = v
        if len(d) != len(model):
            fail("pdict len", trial, step)
            break
    got = [k for k, _ in d.items()]
    if got != order:
        fail("pdict order", trial, got[:8], order[:8])
    if any(d.get(k) != model[k] for k in model) or any(d.get(k) is not MISSING for k in keys_pool[:120] if k not in model):
        fail("pdict values", trial)

# a replaced key keeps its position; a removed then re-added key goes to the end
d = PDict().set("a", 1).set("b", 2).set("c", 3).set("a", 9)
if [k for k, _ in d.items()] != ["a", "b", "c"] or d.get("a") != 9:
    fail("replace keeps position", d.items())
d2 = d.remove("a").set("a", 5)
if [k for k, _ in d2.items()] != ["b", "c", "a"]:
    fail("re-added goes last", d2.items())
if [k for k, _ in d.items()] != ["a", "b", "c"]:
    fail("old dict changed")

# a long run of removals rebuilds without losing entries
d = PDict()
for i in range(500):
    d = d.set(i, i)
for i in range(0, 500, 2):
    d = d.remove(i)
if [k for k, _ in d.items()] != list(range(1, 500, 2)) or len(d) != 250:
    fail("after removals")

print("pmap checks bad", bad)
sys.exit(1 if bad else 0)
