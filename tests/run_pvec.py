"""Checks the persistent vector against a plain Python list: random appends and sets, old versions kept."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from moxie.pvec import PVec

def check(v, model, where):
    assert len(v) == len(model), (where, len(v), len(model))
    assert v.to_list() == model, where
    if model:
        for i in random.sample(range(len(model)), min(20, len(model))):
            assert v.get(i) == model[i], (where, i)

random.seed(7)
bad = 0
versions = []
for trial in range(40):
    v = PVec()
    model = []
    for step in range(random.choice([0, 5, 40, 33, 1100, 2100, 33000])):
        if model and random.random() < 0.3:
            i = random.randrange(len(model))
            x = random.randrange(10**6)
            v = v.set(i, x)
            model = model[:i] + [x] + model[i + 1:]
        else:
            x = random.randrange(10**6)
            v = v.append(x)
            model.append(x)
        if step % 97 == 0:
            versions.append((v, list(model)))
    try:
        check(v, model, ("final", trial))
    except AssertionError as e:
        bad += 1
        print("FAIL", e)
# every old version still reads as it did when it was made
for k, (v, model) in enumerate(versions):
    try:
        check(v, model, ("old", k))
    except AssertionError as e:
        bad += 1
        print("FAIL old", e)
        break
print("pvec checks", len(versions), "bad", bad)
sys.exit(1 if bad else 0)
