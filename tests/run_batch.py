"""Run the full suite in batches that survive a session restart.  Run: python3 tests/run_batch.py [seconds]

Each call runs the test files not yet passed, one after another, and stops starting new files once the time budget
(default 90 seconds) is used up. Results are kept in /tmp/suite_state.txt, one `name status` line per file, so the next
call picks up where the last one stopped. Start over with: rm /tmp/suite_state.txt. Same pass/fail rules as run_all.py."""
import glob, os, re, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE = "/tmp/suite_state.txt"
budget = float(sys.argv[1]) if len(sys.argv) > 1 else 90.0
files = sorted(os.path.basename(f) for f in glob.glob(os.path.join(HERE, "run_*.py")) if os.path.basename(f) not in ("run_all.py", "run_batch.py"))
done = {}
if os.path.exists(STATE):
    for line in open(STATE):
        name, _, status = line.strip().partition(" ")
        done[name] = status
todo = [f for f in files if done.get(f) != "pass"]
start = time.time()
with open(STATE, "a") as st:
    for name in todo:
        if time.time() - start > budget:
            break
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, name)], cwd=ROOT, capture_output=True, timeout=300)
            out, rc = (r.stdout + r.stderr).decode(errors="replace"), r.returncode
            bad = [l for l in out.splitlines() if l.startswith("FAIL") or "Traceback" in l or "CRASH" in l or re.search(r"\b\d+(?: of \d+)? failed", l) and not re.search(r"\b0(?: of \d+)? failed", l)]
            status = "pass" if rc == 0 and not bad else "FAIL"
        except subprocess.TimeoutExpired:
            status = "timeout"
            out = ""
        st.write(f"{name} {status}\n")
        st.flush()
        print(f"{status:7} {name}")
        if status == "FAIL":
            for l in out.strip().splitlines()[-8:]:
                print("      | " + l[:200])
results = {}
if os.path.exists(STATE):
    for line in open(STATE):
        name, _, status = line.strip().partition(" ")
        results[name] = status
passed = sum(1 for f in files if results.get(f) == "pass")
print(f"{passed} of {len(files)} passed; {sum(1 for f in files if f not in results)} not yet run")
