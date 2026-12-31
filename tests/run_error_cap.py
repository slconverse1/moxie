"""Errors are capped at 3 per run, with a count of the rest; a file with no top-level code is refused by run, and checks fine.
Run: python3 tests/run_error_cap.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def project(files):
    d = tempfile.mkdtemp(prefix="mxcap")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    for name, src in files.items():
        open(os.path.join(d, name), "w").write(src)
    return d

def moxie(d, cmd, entry):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", cmd, entry], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, d, cmd, entry, rc_want, want=(), not_want=()):
    rc, out = moxie(d, cmd, entry)
    ok = rc == rc_want and all(w in out for w in want) and not any(w in out for w in not_want)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

FIVE = "".join(f'x{i} Int = "bad"\n' for i in range(5))
chk("five errors show three and a count of two more",
    project({"main.mxi": FIVE}), "check", "main.mxi", 1, want=("and 2 more errors not shown",))
chk("three errors show all three with no count",
    project({"main.mxi": "".join(f'x{i} Int = "bad"\n' for i in range(3))}), "check", "main.mxi", 1, not_want=("more errors",))
chk("an unused import counts toward the cap",
    project({"main.mxi": 'import broken\n' + FIVE}), "check", "main.mxi", 1, want=("and 3 more errors not shown",), not_want=("package 'broken'",))
chk("run refuses a file with no top-level code",
    project({"util.mxi": 'export fn double(i Int) Int\n  i * 2\n'}), "run", "util.mxi", 2, want=("this file has no top-level code to run",))
chk("check accepts a file with no top-level code",
    project({"util.mxi": 'export fn double(i Int) Int\n  i * 2\n'}), "check", "util.mxi", 0, want=("util.mxi: ok",))
chk("run still runs a file with top-level code",
    project({"main.mxi": 'println("hi")\n'}), "run", "main.mxi", 0, want=("hi",))
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
