"""Checks the persistent Ring against a plain model: a bounded list that drops its oldest item when full.
Random adds across several capacities, old ring values kept and re-read, index and length checked."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from moxie.values import RingV

bad = 0
random.seed(5)
for cap in [1, 2, 3, 7, 32, 33, 100]:
    r = RingV([], cap)
    model = []
    snaps = []
    for step in range(3000):
        x = random.randrange(10**6)
        r = r.appended(x)
        model.append(x)
        if len(model) > cap:
            model = model[-cap:]
        if len(r) != len(model) or r.items != model:
            bad += 1
            print("FAIL cap", cap, "step", step, len(r), len(model))
            break
        if step % 211 == 0:
            snaps.append((r, list(model)))
        if model and r.get(0) != model[0]:
            bad += 1
            print("FAIL get", cap, step)
            break
    for k, (rv, m) in enumerate(snaps):
        if rv.items != m:
            bad += 1
            print("FAIL old ring", cap, k)
            break
print("ring checks bad", bad)
sys.exit(1 if bad else 0)
