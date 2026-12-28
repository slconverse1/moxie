"""moxie build: checks the package under the chosen profile.  Run: python3 tests/run_build.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def project(manifest, src):
    d = tempfile.mkdtemp(prefix="mxbuild")
    if manifest is not None:
        open(os.path.join(d, "Moxie.toml"), "w").write(manifest)
    open(os.path.join(d, "main.mxi"), "w").write(src)
    return d

def build(d, *args):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "build", *args], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, d, args, rc_want, *wants):
    rc, out = build(d, *args)
    ok = rc == rc_want and all(w in out for w in wants)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

GOOD = 'println("hi")\n'
BAD = 'x Int = "no"\n'
chk("a good package builds in the debug profile", project(None, GOOD), ["main.mxi"], 0, "built, debug (contracts checked)")
chk("--release reports the release profile", project(None, GOOD), ["--release", "main.mxi"], 0, "release (contracts removed)")
chk("keep_in_release keeps contracts in release", project('name = "app"\n[contracts]\nkeep_in_release = true\n', GOOD), ["--release", "main.mxi"], 0, "contracts kept")
chk("a bad package fails the build", project(None, BAD), ["main.mxi"], 1, "")
chk("build with no file uses main.mxi", project(None, GOOD), [], 0, "built")
chk("keep_in_release must be a boolean", project('name = "app"\n[contracts]\nkeep_in_release = "yes"\n', GOOD), ["main.mxi"], 2, "keep_in_release must be true or false")
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
