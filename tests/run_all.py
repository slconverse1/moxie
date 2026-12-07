"""Run every tests/run_*.py and report each file that fails (nonzero exit, a FAIL line, a Traceback, or "N failed").
Run: python3 tests/run_all.py [-j N] [--fast] [pattern]   (--fast runs only the files listed in tests/fast.txt)   (exit 1 if anything failed; -j runs files in parallel, which can make the timing-sensitive
cteval tests time out, so the default is one at a time)"""
import glob, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
args = sys.argv[1:]
jobs = 1
if "-j" in args:
    i = args.index("-j"); jobs = int(args[i + 1]); del args[i:i + 2]
fast = "--fast" in args              # the quick set: the files named in tests/fast.txt (a few minutes, not the whole suite)
if fast:
    args.remove("--fast")
pat = args[0] if args else ""
files = sorted(f for f in glob.glob(os.path.join(HERE, "run_*.py")) if os.path.basename(f) != "run_all.py" and pat in f)
if fast:
    with open(os.path.join(HERE, "fast.txt")) as fh:
        quick = {l.strip() for l in fh if l.strip() and not l.startswith("#")}
    files = [f for f in files if os.path.basename(f) in quick]

def failed_count(line):
    """A summary line that reports failures: `3 failed`, or `3 of 20 failed`. `0 of 23 failed` is a pass."""
    m = re.search(r"\b(\d+)(?: of \d+)? failed", line)
    return bool(m) and int(m.group(1)) > 0

def one(f):
    try:
        r = subprocess.run([sys.executable, f], cwd=ROOT, capture_output=True, timeout=900)
        out, rc = (r.stdout + r.stderr).decode(errors="replace"), r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "timeout", 124
    bad = [l for l in out.splitlines() if l.startswith("FAIL") or "Traceback" in l or "CRASH" in l or failed_count(l)]
    gc = re.findall(r"'err': ([1-9]\d*)", out)
    tail = out.strip().splitlines()[-12:] if (rc != 0 or bad or gc) else []
    return f, rc, bad + [f"guide err {g}" for g in gc], tail

failed = []
with ThreadPoolExecutor(jobs) as ex:
    for f, rc, bad, tail in ex.map(one, files):
        name = os.path.basename(f)
        if rc != 0 or bad:
            failed.append(name)
            print(f"FAIL  {name} (exit {rc})")
            for l in bad[:6]:
                print("      " + l[:200])
            print("      -- last lines of its output:")
            for l in tail:
                print("      | " + l[:200])
        else:
            print(f"ok    {name}")
print(f"\n{len(files) - len(failed)} of {len(files)} files passed" + ("" if not failed else "; failed: " + ", ".join(failed)))
sys.exit(1 if failed else 0)
