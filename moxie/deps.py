"""Dependencies declared in Moxie.toml (`[dependencies]`), fetched by `moxie fetch` and checked before a program starts.

    [dependencies]
    stats = { git = "https://github.com/example/stats", rev = "<commit or tag>" }

`moxie fetch` clones each dependency, and each dependency's own dependencies, into `.moxie/deps/` and writes
`Moxie.lock`, which records the commit every one resolved to and a hash of its files.  It is the only step that
uses the network.  run, check and test read only those copies: they refuse to start if a copy is missing, has
changed since it was fetched, or does not match Moxie.toml and Moxie.lock.  Commit Moxie.lock; `.moxie/` is a
cache that `moxie fetch` can rebuild.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tomllib

CACHE = os.path.join(".moxie", "deps")
LOCK = "Moxie.lock"
NAME = re.compile(r"[a-z][a-z0-9_]*\Z")


class DepError(Exception):
    pass


def read_deps(manifest):
    """{name: (git, rev)} from the [dependencies] table of one Moxie.toml; {} when there is none."""
    try:
        with open(manifest, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise DepError(f"{manifest}: {e}")
    return parse_table(data.get("dependencies", {}), manifest)


def parse_table(table, where):
    if not isinstance(table, dict):
        raise DepError(f"{where}: [dependencies] must be a table")
    out = {}
    for name, spec in table.items():
        if not NAME.match(name):
            raise DepError(f"{where}: dependency name {name!r} must start with a lowercase letter and use only lowercase letters, digits and _")
        if not isinstance(spec, dict) or set(spec) != {"git", "rev"} or not all(isinstance(spec[k], str) and spec[k] for k in ("git", "rev")):
            raise DepError(f'{where}: dependency {name} must be written {name} = {{ git = "URL", rev = "COMMIT" }}')
        out[name] = (spec["git"], spec["rev"])
    return out


def cache_key(git, rev):
    return hashlib.sha256(f"{git}\n{rev}".encode()).hexdigest()[:16]


def tree_hash(root):
    """A hash of every file under root (the .git folder excluded): name and bytes, in a fixed order."""
    h = hashlib.sha256()
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d != ".git")
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            with open(p, "rb") as f:
                data = f.read()
            h.update(rel.encode() + b"\0" + str(len(data)).encode() + b"\0" + data)
    return "sha256:" + h.hexdigest()


def git(*args, cwd=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)
    except FileNotFoundError:
        raise DepError("git is needed to fetch dependencies, and was not found on PATH")
    if r.returncode:
        raise DepError(f"git {args[0]} failed: {r.stderr.strip() or 'no message'}")
    return r.stdout.strip()


def read_lock(project):
    """{name: entry} from Moxie.lock, or None when there is no lock file."""
    path = os.path.join(project, LOCK)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise DepError(f"{path}: {e}")
    return {p["name"]: p for p in data.get("package", [])}


def write_lock(project, pkgs):
    lines = ["# Moxie.lock: written by `moxie fetch`. Do not edit by hand.",
             "# Every dependency, direct or through another, with the commit it resolved to and a hash of its files.", ""]
    for name in sorted(pkgs):
        p = pkgs[name]
        lines += ["[[package]]", f"name = {json.dumps(name)}", f"git = {json.dumps(p['git'])}", f"rev = {json.dumps(p['rev'])}",
                  f"commit = {json.dumps(p['commit'])}", f"hash = {json.dumps(p['hash'])}",
                  "dependencies = [" + ", ".join(json.dumps(x) for x in p["deps"]) + "]", ""]
    with open(os.path.join(project, LOCK), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def fetch_one(project, name, git_url, rev, old):
    """Make the cached copy of one dependency.  Returns (folder, commit, hash).  A copy that the old lock
    describes and that still matches its hash is reused; anything else is cloned again."""
    folder = os.path.join(project, CACHE, cache_key(git_url, rev))
    if old and old["git"] == git_url and old["rev"] == rev and os.path.isdir(folder) and tree_hash(folder) == old["hash"]:
        return folder, old["commit"], old["hash"]
    tmp = folder + ".partial"
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    try:
        git("clone", "--quiet", "--no-checkout", git_url, tmp)
        git("checkout", "--quiet", "--detach", rev, cwd=tmp)
        commit = git("rev-parse", "HEAD", cwd=tmp)
    except DepError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise DepError(f"cannot fetch dependency {name} at {rev} from {git_url}: {e}")
    shutil.rmtree(os.path.join(tmp, ".git"), ignore_errors=True)
    os.rename(tmp, folder)
    return folder, commit, tree_hash(folder)


def check_names(name, folder, git_url):
    """A dependency's name must not be one that ships with Moxie, and its own manifest, if it names one, must agree."""
    from .stdpkg import find_std
    if find_std([name]):
        raise DepError(f"the dependency {name} has the same name as a package that ships with Moxie: rename it in [dependencies]")
    man = os.path.join(folder, "Moxie.toml")
    if os.path.isfile(man):
        try:
            with open(man, "rb") as f:
                data = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise DepError(f"dependency {name} ({git_url}): {e}")
        if "name" in data and data["name"] != name:
            raise DepError(f"dependency {name} ({git_url}) has name {data['name']!r} in its Moxie.toml: the names must match")


def fetch(project, manifest):
    """Resolve every dependency, direct and transitive, into the project's cache and write Moxie.lock."""
    direct = read_deps(manifest)
    if not direct:
        if os.path.isfile(os.path.join(project, LOCK)):
            os.remove(os.path.join(project, LOCK))
        return {}
    old = read_lock(project) or {}
    pkgs, queue = {}, list(direct.items())
    while queue:
        name, (git_url, rev) = queue.pop(0)
        if name in pkgs:
            if (pkgs[name]["git"], pkgs[name]["rev"]) != (git_url, rev):
                raise DepError(f"the dependency {name} is needed twice with different sources: {pkgs[name]['git']} at {pkgs[name]['rev']}, and {git_url} at {rev}")
            continue
        folder, commit, h = fetch_one(project, name, git_url, rev, old.get(name))
        check_names(name, folder, git_url)
        sub = read_deps(os.path.join(folder, "Moxie.toml")) if os.path.isfile(os.path.join(folder, "Moxie.toml")) else {}
        pkgs[name] = {"git": git_url, "rev": rev, "commit": commit, "hash": h, "deps": list(sub)}
        queue.extend(sub.items())
    write_lock(project, pkgs)
    return pkgs


def verify(project, manifest):
    """Check the cached copies against Moxie.toml and Moxie.lock, without the network.  Returns {name: folder}.
    Raises DepError with the step to take when they do not agree."""
    direct = read_deps(manifest)
    if not direct:
        return {}
    lock = read_lock(project)
    if lock is None:
        raise DepError("Moxie.toml declares dependencies, but there is no Moxie.lock: run `moxie fetch`")
    for name, (git_url, rev) in direct.items():
        p = lock.get(name)
        if p is None or (p["git"], p["rev"]) != (git_url, rev):
            raise DepError(f"Moxie.lock does not match Moxie.toml for the dependency {name}: run `moxie fetch`")
    reached, todo = set(), list(direct)
    while todo:
        n = todo.pop()
        if n in reached:
            continue
        if n not in lock:
            raise DepError(f"Moxie.lock is missing the dependency {n}: run `moxie fetch`")
        reached.add(n)
        todo.extend(lock[n]["dependencies"])
    if reached != set(lock):
        raise DepError("Moxie.lock lists a dependency that Moxie.toml no longer needs: run `moxie fetch`")
    roots = {}
    for name, p in lock.items():
        folder = os.path.join(project, CACHE, cache_key(p["git"], p["rev"]))
        if not os.path.isdir(folder):
            raise DepError(f"the dependency {name} has not been fetched: run `moxie fetch`")
        if tree_hash(folder) != p["hash"]:
            raise DepError(f"the dependency {name} has changed since it was fetched: run `moxie fetch`")
        roots[name] = folder
    return roots


def apply(manifest_path):
    """Verify the dependencies of the manifest at manifest_path, and make their folders visible to imports.
    Raises DepError; a manifest without dependencies does nothing."""
    from .packages import set_dep_roots
    if manifest_path is None:
        set_dep_roots({})
        return
    project = os.path.dirname(os.path.abspath(manifest_path))
    set_dep_roots(verify(project, manifest_path))


def fetch_main(argv, out, err):
    """`moxie fetch`: fetch the dependencies of the Moxie.toml in this folder or above it."""
    from .manifest import find
    if argv:
        err.write("usage: moxie fetch          (run in the folder of the project's Moxie.toml)\n")
        return 2
    manifest = find(os.path.join(os.getcwd(), "x"))
    if manifest is None:
        err.write("moxie: no Moxie.toml in this folder or above it\n")
        return 2
    try:
        pkgs = fetch(os.path.dirname(manifest), manifest)
    except DepError as e:
        err.write(f"moxie: {e}\n")
        return 2
    if not pkgs:
        out.write("no dependencies in Moxie.toml\n")
        return 0
    for name in sorted(pkgs):
        out.write(f"fetched {name} at {pkgs[name]['commit'][:12]}\n")
    out.write(f"wrote {LOCK}\n")
    return 0
