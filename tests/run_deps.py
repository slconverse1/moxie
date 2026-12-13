"""Dependencies declared in Moxie.toml: moxie fetch, Moxie.lock, the checks run before a program starts, and
transitive and sub-package imports.  Uses local git repositories, so it needs no network.
Run: python3 tests/run_deps.py"""
import os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def sh(d, *args):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", *args], cwd=d, env=env, capture_output=True, timeout=120)
    return r.returncode, r.stdout.decode() + r.stderr.decode()


def chk(name, d, args, rc_want, *wants):
    rc, out = sh(d, *args)
    ok = rc == rc_want and all(w in out for w in wants)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:400]!r}"))
    if not ok:
        fails.append(name)


def write(d, files):
    for path, text in files.items():
        full = os.path.join(d, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "w").write(text)


def repo(d, files):
    """A git repository holding files; returns its commit."""
    write(d, files)
    subprocess.run(["git", "init", "-q"], cwd=d, check=True)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "c"], cwd=d, check=True, env=GIT_ENV)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=d, capture_output=True, text=True, check=True).stdout.strip()


W = tempfile.mkdtemp(prefix="mxdeps")
mathx = os.path.join(W, "mathx")
util = os.path.join(W, "util")
clash = os.path.join(W, "clash")
c_mathx = repo(mathx, {
    "Moxie.toml": 'name = "mathx"\nfiles = ["mathx.mxi"]\n\n[dependencies]\nutil = { git = "%s", rev = "UTIL" }\n' % util,
    "mathx.mxi": '/// Doubles.\nexport pure fn twice(n Int) Int\n  n * 2\n',
    "extra.mxi": '/// Triples.\nexport pure fn thrice(n Int) Int\n  n * 3\n',
})
c_util = repo(util, {"util.mxi": '/// Adds one.\nexport pure fn plus_one(n Int) Int\n  n + 1\n'})
# the dependency's manifest names the revision of util that mathx uses
write(mathx, {"Moxie.toml": open(os.path.join(mathx, "Moxie.toml")).read().replace("UTIL", c_util)})
subprocess.run(["git", "commit", "-q", "-am", "pin util"], cwd=mathx, check=True, env=GIT_ENV)
c_mathx = subprocess.run(["git", "rev-parse", "HEAD"], cwd=mathx, capture_output=True, text=True, check=True).stdout.strip()
repo(clash, {"Moxie.toml": 'name = "stats"\nfiles = ["stats.mxi"]\n', "stats.mxi": 'export pure fn s() Int\n  1\n'})

APP = os.path.join(W, "app")
app_toml = '[dependencies]\nmathx = { git = "%s", rev = "%s" }\n' % (mathx, c_mathx)
write(APP, {"Moxie.toml": app_toml,
            "main.mxi": 'import mathx\nimport mathx.extra\nimport util\nprintln(mathx.twice(21))\nprintln(extra.thrice(5))\nprintln(util.plus_one(9))\n'})

chk("run before fetch says to fetch", APP, ["run"], 2, "moxie fetch")
chk("fetch resolves the transitive dependency", APP, ["fetch"], 0, "fetched mathx", "fetched util", "wrote Moxie.lock")
lock = open(os.path.join(APP, "Moxie.lock")).read()
if 'name = "util"' in lock and c_util in lock and c_mathx in lock:
    print("ok    lock records both dependencies and their commits")
else:
    print("FAIL  lock records both dependencies and their commits"); fails.append("lock")
chk("run uses the fetched copies, direct and transitive", APP, ["run"], 0, "42", "15", "10")
chk("fetch again keeps a copy that still matches", APP, ["fetch"], 0, "wrote Moxie.lock")

cache = os.path.join(APP, ".moxie", "deps")
mx = [os.path.join(cache, d, "mathx.mxi") for d in os.listdir(cache) if os.path.isfile(os.path.join(cache, d, "mathx.mxi"))][0]
open(mx, "a").write("\n// changed\n")
chk("a changed copy is refused", APP, ["run"], 2, "changed since it was fetched")
chk("fetch restores the copy", APP, ["fetch"], 0, "wrote Moxie.lock")
chk("run works again after fetch", APP, ["run"], 0, "42")

open(os.path.join(APP, "Moxie.toml"), "w").write(app_toml.replace(c_mathx, "0" * 40))
chk("a manifest whose rev differs from the lock is refused", APP, ["run"], 2, "does not match Moxie.toml")
open(os.path.join(APP, "Moxie.toml"), "w").write(app_toml)

os.remove(os.path.join(APP, "Moxie.lock"))
chk("a missing lock is refused", APP, ["run"], 2, "no Moxie.lock")
chk("fetch writes the lock back", APP, ["fetch"], 0, "wrote Moxie.lock")

bad = os.path.join(W, "bad")
write(bad, {"Moxie.toml": '[dependencies]\nmathx = "not a table"\n'})
chk("a dependency that is not a table is refused", bad, ["fetch"], 2, "must be written")
write(bad, {"Moxie.toml": '[dependencies]\nMathX = { git = "x", rev = "y" }\n'})
chk("a dependency name must be lowercase", bad, ["fetch"], 2, "must start with a lowercase letter")
write(bad, {"Moxie.toml": '[dependencies]\nnope = { git = "%s", rev = "HEAD" }\n' % os.path.join(W, "missing")})
chk("an unreachable repository is reported", bad, ["fetch"], 2, "cannot fetch dependency nope")

clashapp = os.path.join(W, "clashapp")
write(clashapp, {"Moxie.toml": '[dependencies]\nstats = { git = "%s", rev = "%s" }\n' % (clash, subprocess.run(["git", "rev-parse", "HEAD"], cwd=clash, capture_output=True, text=True).stdout.strip())})
chk("a dependency named like a shipped package is refused", clashapp, ["fetch"], 2, "same name as a package that ships with Moxie")

shutil.rmtree(W, ignore_errors=True)
print(f"{len(fails)} failed" if fails else "all dependency checks passed")
sys.exit(1 if fails else 0)
