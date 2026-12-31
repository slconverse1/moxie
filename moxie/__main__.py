"""moxie command line:  python -m moxie run|test|check FILE [args...]"""
import os
import sys

USAGE = """usage: moxie [--gc] [--release] [--prove] [--quiet] [--pools] [--types] [--strict] run [FILE] [args...]   run a program (--gc: GC on rules; --release: contracts off; --prove: a condition the checker cannot prove is an error; --quiet: no warnings; --types: warn when the checker cannot work out a binding's type; --strict: every warning is an error)
                                    with no FILE: the entry in Moxie.toml, else main.mxi (check, build, test, pools, and doc work the same way)
       moxie build [--release] [FILE]
                                    check the package under the debug profile, or the release profile (contracts removed unless [contracts] keep_in_release)
       moxie [--allow-read[=PATHS]] [--allow-write[=PATHS]] [--allow-connect[=HOST:PORT]] [--allow-listen[=PORTS]]
             [--allow-ffi[=LIBS]] [--allow-run[=PROGRAMS]] [--allow-stdin] [--allow-env] [--allow-all] [--deny-all] run FILE
                                    restrict what the program may touch (default: a [permissions] table in Moxie.toml, else everything)
       moxie test [--seed N] [--cases N] FILE [name]
                                    run the test blocks (the entry body does not run); forall runs N cases (default 100)
       moxie check FILE             parse and check without running
       moxie fetch                  fetch the dependencies in Moxie.toml into .moxie/deps and write Moxie.lock (the only step that uses the network)
       moxie repl                   an interactive session: expressions print their value and type (the newest result is $res1, then $res2, ...)
       moxie pools [FILE] [--header OUT]  the static pool tally: how many of each counted resource the program creates
       moxie --header=FILE run FILE     start with a pool header: refuse a stale one, hold the program to its counts
       moxie bindgen HEADER (-o FILE | --package NAME) [--lib LIB] [--check]
       moxie schema SAMPLE [-o FILE] [--name NAME] [--allow-one-record] [--check]
                                    write tuple declarations from a sample JSON or CSV file
                                    write foreign declarations from a C header
       moxie doc [FILE] [-o DIR] [--format md|html] [--private] [--check]
                                    generate documentation from /// comments; checks examples
       moxie fmt [--check] [--stdout] FILE-or-DIR...
                                    rewrite files with canonical layout (2-space indentation, blank lines, no trailing spaces)
       moxie --platform=browser check|run FILE
                                    check or run as Try moxie would: no network or ffi, and calls the browser lacks (signals) are errors
       moxie lsp                    a language server for editors (LSP over stdio): diagnostics, formatting, outline (--gc before lsp for GC on)
       moxie -e 'code'              run a snippet
"""


PLATFORM = [None]


def default_entry():
    """The file `moxie run` (or check, or test) uses when none is named: the `entry` of ./Moxie.toml, else ./main.mxi.
    Returns (path, None), or (None, why) when there is none."""
    toml = "Moxie.toml"
    if os.path.isfile(toml):
        import tomllib
        try:
            with open(toml, "rb") as f:
                entry = tomllib.load(f).get("entry")
        except (OSError, tomllib.TOMLDecodeError) as e:
            return None, f"cannot read Moxie.toml: {e}"
        if entry is not None:
            if not isinstance(entry, str) or not os.path.isfile(entry):
                return None, f"the entry file {entry!r} named in Moxie.toml does not exist"
            return entry, None
    if os.path.isfile("main.mxi"):
        return "main.mxi", None
    return None, "no file named, and this folder has no main.mxi (or a Moxie.toml with an entry)"


def with_default_entry(argv):
    """argv[0] is the command; insert the default entry file as argv[1] unless a file is named there.
    Returns (argv, error message or None)."""
    if len(argv) >= 2 and (argv[1].endswith((".mxi", ".mx")) or os.path.isfile(argv[1])):
        return argv, None
    entry, why = default_entry()
    if entry is None:
        return argv, why
    return [argv[0], entry] + argv[1:], None


def make_interp(path, args, perms=None, ceilings=None):
    from .interp import Interp
    from .values import ArrayV, DictV
    I = Interp(search_dir=os.path.dirname(os.path.abspath(path)) if path else ".")
    I.prelude.vars["args"] = ArrayV(list(args))
    if PLATFORM[0] is not None:
        from .perms import Perms
        I.platform = PLATFORM[0]
        I.perms = Perms.browser()
    elif perms is not None:
        I.perms = perms
    if ceilings:
        I.pkg_ceilings = ceilings
    env = {k: v for k, v in os.environ.items()} if I.perms.env_ok() else {}
    I.prelude.vars["env"] = DictV(env, len(env))
    return I


def apply_mode(manifest, argv_before):
    """Set the mode of the whole project: the manifest's `mode`, or GC when the manifest has none (a bare file).
    Returns an error message for a --gc that disagrees with the manifest, else None."""
    from .values import GC
    if manifest.get("mode") is None:
        GC[0] = True
        return None
    want_gc = manifest["mode"] == "gc-on"
    if "--gc" in argv_before and not want_gc:
        return f"--gc conflicts with mode = \"gc-off\" in {manifest['path']}"
    GC[0] = want_gc
    return None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    original_argv = list(argv)
    if "--gc" in argv:
        from .values import GC
        GC[0] = True
        argv = [a for a in argv if a != "--gc"]
    if "--prove" in argv:
        from .check import PROVE_FORCED
        PROVE_FORCED[0] = True
        argv = [a for a in argv if a != "--prove"]
    if "--release" in argv:
        from .values import CONTRACTS
        CONTRACTS[0] = False
        argv = [a for a in argv if a != "--release"]
        from .interp import WARN_QUIET
        WARN_QUIET[0] = True
    if "--types" in argv:
        from .check_base import WARN_UNKNOWN_TYPES
        WARN_UNKNOWN_TYPES[0] = True
        argv = [a for a in argv if a != "--types"]
    if "--strict" in argv:
        from .check_base import STRICT
        STRICT[0] = True
        argv = [a for a in argv if a != "--strict"]
    if "--quiet" in argv:
        from .interp import WARN_QUIET
        WARN_QUIET[0] = True
        argv = [a for a in argv if a != "--quiet"]
    fa_seed = fa_cases = None
    for opt in ("--seed", "--cases"):
        if opt in argv:
            i = argv.index(opt)
            try:
                val = int(argv[i + 1])
            except (IndexError, ValueError):
                sys.stderr.write(f"moxie: {opt} needs a whole number\n")
                return 2
            del argv[i:i + 2]
            if opt == "--seed":
                fa_seed = val
            else:
                fa_cases = val
    platform = None
    for a in list(argv):
        if a.startswith("--platform="):
            platform = a.split("=", 1)[1]
            argv.remove(a)
    PLATFORM[0] = platform
    if platform is not None:
        from .perms import PLATFORMS
        if platform not in PLATFORMS:
            sys.stderr.write(f"moxie: unknown platform '{platform}' (known: {', '.join(sorted(PLATFORMS))})\n")
            return 2
    want_pools = "--pools" in argv
    argv = [a for a in argv if a != "--pools"]
    want_report = "--report" in argv
    argv = [a for a in argv if a != "--report"]
    # permission flags come before the file name; after it they belong to the program
    pflags, rest, seen_file, header_flag = [], [], False, None
    for a in argv:
        if not seen_file and a.startswith("--header="):
            header_flag = a[len("--header="):]
            continue
        if not seen_file and (a.split("=")[0] in ("--allow-read", "--allow-write", "--allow-connect", "--allow-listen",
                                                  "--allow-ffi", "--allow-run", "--allow-stdin", "--allow-env", "--allow-all", "--deny-all")):
            pflags.append(a)
            continue
        if not seen_file and not a.startswith("-") and a not in ("run", "test", "check", "bindgen", "doc", "schema", "fetch"):
            seen_file = True
        rest.append(a)
    argv = rest
    sys.setrecursionlimit(100000)
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0 if argv else 2
    if argv[0] == "lsp":
        from .lsp import main as lsp_main
        return lsp_main([])
    if argv[0] == "-e":
        I = make_interp(None, [])
        return I.run_source(argv[1], "<-e>")
    cmd = argv[0]
    if cmd == "repl":
        from .repl import main as repl_main
        return repl_main(argv[1:], make_interp(None, []))
    if cmd == "bindgen":
        from .bindgen import main as bg_main
        return bg_main(argv[1:])
    if cmd == "schema":
        from .schema import main as schema_main
        return schema_main(argv[1:])
    if cmd == "doc":
        rest, named, k = argv[1:], False, 0
        while k < len(rest):
            if rest[k] in ("-o", "--format"):
                k += 1
            elif not rest[k].startswith("-"):
                named = True
            k += 1
        if not named:                      # nothing named: the default entry; a name may be a file or a package
            entry, why = default_entry()
            if entry is None:
                sys.stderr.write(f"moxie: {why}\n")
                return 2
            argv = argv + [entry]
    if cmd == "pools":
        argv, why = with_default_entry(argv)
        if why:
            sys.stderr.write(f"moxie: {why}\n")
            return 2
    if cmd == "fetch":
        from .deps import fetch_main
        return fetch_main(argv[1:], sys.stdout, sys.stderr)
    if cmd == "doc":
        from .doc import doc_main
        first = next((a for a in argv[1:] if not a.startswith("-")), None)
        from .deps import apply as apply_deps, DepError
        from .manifest import find as find_manifest
        try:
            apply_deps(find_manifest(os.path.abspath(first) if first else os.path.join(os.getcwd(), "x")))
        except DepError as e:
            sys.stderr.write(f"moxie: {e}\n")
            return 2
        return doc_main(argv[1:], lambda: make_interp(first, []),
                        sys.stdout, sys.stderr)
    if cmd == "fmt":
        from .fmt import fmt_main
        return fmt_main(argv[1:], sys.stdout, sys.stderr)
    if cmd == "pools":
        if len(argv) < 2:
            sys.stderr.write(USAGE)
            return 2
        from .deps import DepError
        from .lexer import MoxieSyntaxError
        try:
            src = open(argv[1], encoding="utf-8").read()
        except OSError as e:
            sys.stderr.write(f"moxie: cannot read {argv[1]}: {e.strerror}\n")
            return 2
        from .manifest import load as load_manifest, ManifestError
        try:
            man = load_manifest(argv[1])
            from .deps import apply as apply_deps
            apply_deps(man.get("path"))
        except (ManifestError, DepError) as e:
            sys.stderr.write(f"moxie: {e}\n")
            return 2
        err = apply_mode(man, original_argv)
        if err:
            sys.stderr.write(f"moxie: {err}\n")
            return 2
        I = make_interp(argv[1], [])
        try:
            prog = I.load_source(src, os.path.basename(argv[1]))
        except MoxieSyntaxError as e:
            sys.stderr.write(str(e) + "\n")
            return 2
        from .tally import Tally, format_tally, format_fibers, format_header
        t = Tally(prog, man.get("fibers", {}).get("limit"), I.search_dir)
        cnt = t.program()
        # [pools] apply only without a collector, so the threshold warns only then
        wt = man.get("pools", {}).get("warn_threshold")
        if wt is not None and man.get("mode") != "gc-on":
            for kind in sorted(cnt.k):
                n = cnt.k[kind][0]
                if n >= wt:
                    t.warnings.append(f"{kind} is created at {n} sites, at or above warn_threshold {wt}")
        sys.stdout.write(format_tally(cnt))
        sys.stdout.write(format_fibers(t))
        for w in t.warnings:
            sys.stdout.write(f"{os.path.basename(argv[1])}: warning: {w}\n")
        for line, msg in t.problems:
            sys.stdout.write(f"{os.path.basename(argv[1])}:{line}: error: {msg}\n")
        if "--header" in argv:
            i = argv.index("--header")
            with open(argv[i + 1], "w") as hf:
                hf.write(format_header(t, cnt, src))
        return 1 if t.problems else 0
    if cmd not in ("run", "test", "check", "build"):
        cmd, argv = "run", ["run"] + argv
    if len(argv) < 2 or not (argv[1].endswith((".mxi", ".mx")) or os.path.isfile(argv[1])):
        entry, why = default_entry()
        if entry is None:
            if len(argv) < 2 and not why:
                sys.stderr.write(USAGE)
                return 2
            sys.stderr.write(f"moxie: {why}\n")
            return 2
        argv.insert(1, entry)
    path = argv[1]
    try:
        src = open(path, encoding="utf-8").read()
    except OSError as e:
        sys.stderr.write(f"moxie: cannot read {path}: {e.strerror}\n")
        return 2
    from .perms import load_for, load_ceilings, PermError
    from .manifest import load as load_manifest, ManifestError
    from .deps import apply as apply_deps, DepError
    try:
        perms = load_for(path, pflags)
        ceilings = load_ceilings(path)
        manifest = load_manifest(path)
        apply_deps(manifest.get("path"))
    except (PermError, ManifestError, DepError) as e:
        sys.stderr.write(f"moxie: {e}\n")
        return 2
    err = apply_mode(manifest, original_argv)
    if err:
        sys.stderr.write(f"moxie: {err}\n")
        return 2
    if cmd == "run":
        I = make_interp(path, [a for a in argv[2:] if a != "--no-check"], perms, ceilings)
        I.manifest = manifest
        from .header import prepare, HeaderError
        try:
            prepare(I, src, os.path.basename(path), manifest, header_flag)
        except HeaderError as e:
            sys.stderr.write(f"moxie: {e}\n")
            return 2
        code = I.run_source(src, os.path.basename(path), check="--no-check" not in sys.argv)
        if want_pools:
            sys.stderr.write(I.pools.report())
            if getattr(I, "main_prog", None) is not None:
                from .tally import static_tally, format_tally, compare
                cnt = static_tally(I.main_prog, I.manifest.get("fibers", {}).get("limit"), I.search_dir)
                sys.stderr.write(format_tally(cnt))
                for w in compare(cnt, I.pools):
                    sys.stderr.write(w + "\n")
        return code
    if cmd == "test":
        I = make_interp(path, [], perms, ceilings)
        I.manifest = manifest
        I.forall_seed, I.forall_cases = fa_seed, fa_cases
        p_, f_, code = I.run_tests(src, os.path.basename(path), argv[2] if len(argv) > 2 else None)
        if "/// >" in src and len(argv) <= 2:
            from .doc import collect, run_doctests
            clean, _, items = collect(src)
            for it, e, x, ok, msg in run_doctests(src, items, lambda: make_interp(path, [])):
                print(("ok    " if ok else "FAIL  ") + f"doctest {it.name}: {e}" + ("" if ok else f" ({msg})"))
                code = code or (0 if ok else 1)
        return code
    if cmd in ("check", "build"):
        I = make_interp(path, [], perms, ceilings)
        I.manifest = manifest
        code = I.check_source(src, os.path.basename(path))
        if cmd == "build" and code == 0:
            # the profile: --release removes contracts unless [contracts] keep_in_release is true
            release = "--release" in original_argv
            keep = manifest.get("contracts", {}).get("keep_in_release", False)
            prof = "debug (contracts checked)" if not release else (
                "release (contracts kept by [contracts] keep_in_release)" if keep else "release (contracts removed)")
            print(f"{os.path.basename(path)}: built, {prof}")
        if want_report:
            from .values import GC
            if GC[0]:
                print("in-place report: GC is on, so updates share structure and there is nothing to copy")
            else:
                from .inplace_report import report_lines
                from .parser import parse_program
                prog = parse_program(src, os.path.basename(path))
                for line in report_lines(prog, os.path.basename(path)):
                    print(line)
        return code
    return 2


if __name__ == "__main__":
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:
        code = 0
    sys.exit(code)
