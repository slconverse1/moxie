"""[pools] warn_threshold: the pool report warns at N creation sites, only without a collector.  Run: python3 tests/run_warn_threshold.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
SRC = 'a = open_file("{p}/a", Create)?\nb = open_file("{p}/b", Create)?\nclose(a)\nclose(b)\n'

def project(manifest):
    d = tempfile.mkdtemp(prefix="mxwarn")
    open(os.path.join(d, "Moxie.toml"), "w").write(manifest)
    open(os.path.join(d, "main.mxi"), "w").write(SRC.format(p=d))
    return d

def pools(d):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "pools", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, manifest, rc_want, warn):
    rc, out = pools(project(manifest))
    has = "at or above warn_threshold" in out
    ok = rc == rc_want and has == warn
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("at the threshold it warns", 'name = "app"\nmode = "gc-off"\n[pools]\nwarn_threshold = 2\n', 0, True)
chk("below the count it stays quiet", 'name = "app"\nmode = "gc-off"\n[pools]\nwarn_threshold = 3\n', 0, False)
chk("unset means no warning", 'name = "app"\n', 0, False)
chk("gc-on rejects it: a GC-off setting", 'name = "app"\nmode = "gc-on"\n[pools]\nwarn_threshold = 2\n', 2, False)
chk("zero is rejected", 'name = "app"\n[pools]\nwarn_threshold = 0\n', 2, False)
chk("a negative value is rejected", 'name = "app"\n[pools]\nwarn_threshold = -1\n', 2, False)
chk("a string is rejected", 'name = "app"\n[pools]\nwarn_threshold = "2"\n', 2, False)
chk("a boolean is rejected", 'name = "app"\n[pools]\nwarn_threshold = true\n', 2, False)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
