"""The Moxie tree-walking evaluator (generator based, so fibers can park)."""
import os
import sys
from .ast import *   # noqa
from .values import *   # noqa
from .core import *   # noqa
from .types_ import *   # noqa
from .lexer import MoxieSyntaxError, tokenize
from .perms import PLATFORMS
from .calls import CallsMixin, LazyV, NeedV, SLOT, USING, RecvCell, END, QUICK_SKIP
from .decls import DeclsMixin
from . import heap
from .patterns import PatternsMixin
from .places import PlacesMixin
from .parser import parse_program


def declared_names(stmts):
    """The names of the types, aliases, and interfaces declared at the top level of `stmts`."""
    return {x.name for x in stmts if x.__class__.__name__ in ("TupleDecl", "EnumDecl", "AliasDecl", "IfaceDecl")}


WARN_QUIET = [False]            # `--quiet` and `--release`: `moxie run` does not print the compiler's warnings


FOR_SKIP = object()      # a failed `if` line in `for:`: the List item is skipped


def declaration_stmts():
    """The top-level statement classes that declare names and run nothing: a file made only of these has no code to run."""
    from .ast import (AliasDecl, EnumDecl, FnDecl, ForeignDecl, ForwardDecl, IfaceDecl, ImplDecl, ImportDecl,
                      PropertyDecl, ProtocolDecl, TestDecl, TupleDecl, UnitDecl, UsingDecl)
    return (AliasDecl, EnumDecl, FnDecl, ForeignDecl, ForwardDecl, IfaceDecl, ImplDecl, ImportDecl,
            PropertyDecl, ProtocolDecl, TestDecl, TupleDecl, UnitDecl, UsingDecl)     # an `init` block is code: it runs at start


MAX_ERRORS_SHOWN = 3       # a run prints at most this many errors, then says how many more there are (the whole program is still checked)


def write_errors(out, file, errs):
    """Print the first MAX_ERRORS_SHOWN errors, then how many more there are."""
    for d in errs[:MAX_ERRORS_SHOWN]:                   # in the order the checker finds them, as the guide describes
        out.write(f"{file}:{d.line}: error: {d.msg}\n")
    if len(errs) > MAX_ERRORS_SHOWN:
        out.write(f"{file}: and {len(errs) - MAX_ERRORS_SHOWN} more errors not shown\n")


class Interp(TypesMixin, CallsMixin, DeclsMixin, PatternsMixin, PlacesMixin):
    depth = 0                                       # nesting of user function calls; set per call in run_bound
    def __init__(self, out=None, err=None, search_dir=None, test_mode=False, inp=None):
        self.inp = inp if inp is not None else sys.stdin
        self.out = out if out is not None else sys.stdout
        self.err = err if err is not None else sys.stderr
        self.search_dir = search_dir
        from . import parser as _parser
        _parser.SEARCH_DIR[0] = search_dir          # the parser finds a package's exported units here
        self.test_mode = test_mode
        from .pools import Pools
        from .perms import Perms
        self.pools = Pools()
        self._perms = Perms.open()
        self.pkg_ceilings = {}        # package name -> Perms (Spec 19d, per-package ceilings)
        self.internals = {}           # id(module env) -> names declared `internal` (hidden from importers)
        self.mod_pkg = {}             # id(module env) -> package name
        self.mod_decls = {}           # id(module env) -> the names of the types and interfaces the module declares
        self.has_priv = False         # True once any private impl is registered
        self.pkg_native = {}          # package name -> (has a Moxie.toml, its [native] table or None)
        self.native_dirs = []         # [native] paths of the package whose foreign block is being loaded
        self.cur_mod = None
        self.manifest = {}
        self.heap_limit = None        # moxie/gc: [memory] heap, in bytes (heap.py)
        self.stack_limit = None       # [fibers] stack in bytes, GC off only: a fiber whose call frames exceed it aborts
        self.strings_limit = None     # [fibers] strings in bytes, GC off only: a fiber whose strings stack exceeds it aborts
        self.temps_limit = None       # [fibers] temps in bytes, GC off only: a fiber whose temps stack exceeds it aborts
        self.progs = []               # parsed programs, for the type declarations that frame sizes need
        self.frame_cache = {}
        self.heap_count = 0
        self.heap_gap = heap.EVERY
        self.tuples = {}
        self.enums = {}
        self.ifaces = {}
        self.iface_impls = {}
        self.shape_defaults = {}          # type name -> {method: [Closure]}: default bodies of the shapes the type satisfies
        self.aliases = {}
        self.protocols_by_pkg = {}          # the protocols of each package, by package key, until an import names them
        self.protocols = {}                 # the `protocol` declarations of the program, by name (see protocol.py)
        self.impls = {}        # type name -> {method -> [Closure]}
        self.statics = {}      # type name -> {name -> [Closure]}
        self.alias_tps = {}    # generic alias name -> its TParam list
        self.alias_conds = {}  # refined alias name -> (condition, text)
        self.froms = {}        # error type -> [(source type name, Closure)]
        self.recognizers = {}  # `pattern fn` name -> number of leading parameters (those before the matched value)
        self.cases = {}        # bare case name -> [EnumType]
        self.packages = {}
        self.tests = []
        self.free_cache = {}
        self.sched = None
        self.cur_fiber = None
        self.line = 0
        self.file = "<input>"
        self.disp = {}
        for name in dir(self):
            if name.startswith("ev_"):
                cls = globals().get(name[3:])
                if cls is not None:
                    self.disp[cls] = getattr(self, name)
        from .prelude import install_prelude
        self.prelude = Env()
        self.prelude.mod = self.prelude
        install_prelude(self)
        self.module_env = None
        from .mxprelude import install as _install_mx
        _install_mx(self)

    # ------------------------------------------------------------ driving
    def run_sync(self, gen):
        try:
            r = next(iter(gen)) if False else None
        except Exception:
            raise
        it = iter(gen)
        try:
            while True:
                req = next(it)
                raise Abort("this expression cannot park or wait here")
        except StopIteration as s:
            return s.value

    def ev(self, n, env):
        return self.disp[n.__class__](n, env)

    def evh(self, n, env, hint):
        """Evaluate with an expected type (for bare enum case names)."""
        c = n.__class__
        if hint is not None:
            if c is Name:
                return self.ev_Name(n, env, hint)
            if c is Call:
                return self.ev_Call(n, env, hint=hint)
            if c is IfE:
                return self.ev_IfE(n, env, hint)
            if c is WhenE:
                return self.ev_WhenE(n, env, hint)
            if c is Block:
                return self.ev_Block(n, env, hint=hint)
            if c is DoE:
                return self.ev_DoE(n, env, hint)
        return self.disp[c](n, env)

    @property
    def perms(self):
        if self.pkg_ceilings:
            key = self.mod_pkg.get(id(self.cur_mod))
            ceil = self.pkg_ceilings.get(key)
            if ceil is not None:
                from .perms import Combined
                return Combined(self._perms, ceil, key)
        return self._perms

    @perms.setter
    def perms(self, pm):
        self._perms = pm

    def new_module_env(self):
        env = Env(self.prelude)
        env.mod = env
        env.func = FnCtx("<main>")
        env.func.is_entry = True
        return env

    def run_source(self, src, file="<input>", check=True):
        """Run a program. Returns the exit code. Core static checks run first (compile errors stop the run)."""
        try:
            prog = self.load_source(src, file)
        except MoxieSyntaxError as e:
            self.err.write(str(e) + "\n")
            return 2
        if check:
            diags = self.static_check(prog)
            from .check_base import STRICT
            if STRICT[0]:
                for d in diags:
                    if d.kind == "warning":
                        d.kind = "error"
            errs = [d for d in diags if d.kind == "error"]
            for d in diags:
                if d.kind == "warning" and (getattr(d, "unverified", False) or not WARN_QUIET[0]):   # warnings print before the program runs
                    self.err.write(f"{file}:{d.line}: warning: {d.msg}\n")
            if errs:
                write_errors(self.err, file, errs)
                return 2
            if self.stack_limit is not None:
                from .stackbound import static_stack_errors
                serrs = static_stack_errors(self, prog)
                for line, msg in serrs:
                    self.err.write(f"{file}:{line}: error: {msg}\n")
                if serrs:
                    return 2
        if not any(st.__class__ not in declaration_stmts() for st in prog.stmts):
            self.err.write(f"{file}: this file has no top-level code to run. Check it with `moxie check`, or add an entry file\n")
            return 2
        env = self.new_module_env()
        self.module_env = env
        self.main_prog = prog

        def body():
            last = UNIT
            for s in prog.stmts:
                last = yield from self.exec_stmt(s, env)
                if s.__class__ is Assign or s.__class__ is InitDecl:
                    self.startup_rewind()      # a module-level value or init block is done: both stacks rewind (GC off, Spec section 3)
            return last
        try:
            try:
                self.sched.run_main(body())
            finally:
                for sk in self.__dict__.get("event_sinks", []):
                    if sk.dropped:
                        self.err.write(f"warning: {sk.dropped} event(s) from {sk.name} were dropped because the channel was full\n")
                for ch in list(self.__dict__.get("live_children", ())):
                    ch.drop()
                if self.__dict__.get("live_io"):
                    from .prelude import close_live_io
                    close_live_io(self)
                if self.__dict__.get("live_handles"):
                    from .ffi import drop_live_handles
                    drop_live_handles(self)
        except ProgramExit as e:
            if e.msg and not getattr(e, "printed", False):
                self.err.write(e.msg + "\n")
            return e.code
        except Abort as a:
            self.err.write(f"abort (line {a.line or self.line}): {a.msg}\n")
            return 1
        except MoxieSyntaxError as e:                  # a package that was only read when the import ran (check skipped)
            self.err.write(str(e) + "\n")
            return 2
        return 0

    DECL_NODES = ("FnDecl", "FnGroup", "TupleDecl", "EnumDecl", "IfaceDecl", "ImplDecl", "AliasDecl",
                  "ImportDecl", "UsingDecl", "TestDecl", "Assign", "ForeignDecl", "UnitDecl", "ProtocolDecl")

    EFFECTS = {"println", "print", "dbg", "sql", "read", "write", "sleep", "go", "transaction"}

    def _has_effect(self, node):
        if isinstance(node, (list, tuple)):
            return any(self._has_effect(x) for x in node)
        if not hasattr(node, "_fields"):
            return False
        if node.__class__.__name__ in ("SqlE", "Run"):
            return True
        if node.__class__.__name__ == "Call" and node.fn.__class__.__name__ == "Name" and node.fn.name in self.EFFECTS:
            return True
        return any(self._has_effect(getattr(node, f, None)) for f in node._fields)

    def run_tests(self, src, file="<input>", only=None):
        """`moxie test`: define everything, skip the entry body, run each test block in its own fiber.
        Returns (passed, failed, exit code)."""
        try:
            prog = self.load_source(src, file)
        except MoxieSyntaxError as e:
            self.err.write(str(e) + "\n")
            return 0, 0, 2
        env = self.new_module_env()
        self.module_env = env
        self.main_prog = prog
        decls = [st for st in prog.stmts if st.__class__.__name__ in self.DECL_NODES
                 and not (st.__class__.__name__ == "Assign" and self._has_effect(st.value))]

        def setup():
            r = yield from self.exec_stmts(decls, env)
            self.startup_rewind()
            return r
        try:
            self.sched.run_main(setup())
        except (Abort, ProgramExit) as e:
            self.err.write(f"cannot set up {file}: {getattr(e, 'msg', e)}\n")
            return 0, 0, 1
        passed = failed = 0
        for name, body, tenv in list(self.tests):
            if only and only not in name:
                continue

            def one(body=body, tenv=tenv):
                return (yield from self.ev(body, tenv.child()))
            saved_err = self.err
            import io as _io
            self.err = _io.StringIO()
            try:
                self.sched.run_main(one())
                passed += 1
                self.out.write(f"ok    {name}\n")
            except Abort as a:
                failed += 1
                self.out.write(f"FAIL  {name}: {a.msg}" + (f" (line {a.line})" if a.line else "") + "\n")
            except ProgramExit as e:
                failed += 1
                msg = self.err.getvalue().strip().replace("abort in fiber main ", "") or e.msg or f"exit {e.code}"
                self.out.write(f"FAIL  {name}: {msg}\n")
            finally:
                self.err = saved_err
        self.out.write(f"{passed} passed, {failed} failed\n")
        return passed, failed, (1 if failed else 0)

    def static_check(self, prog):
        from .check import check_program, Diag
        from .manifest import parse_size
        kw = (getattr(self, "manifest", None) or {}).get("program", {}).get("key_warning")
        tf = (getattr(self, "manifest", None) or {}).get("program", {}).get("type_fuel")
        ef = (getattr(self, "manifest", None) or {}).get("program", {}).get("eval_fuel")
        strict = (getattr(self, "manifest", None) or {}).get("program", {}).get("safety") == "strict"
        prove = bool((getattr(self, "manifest", None) or {}).get("contracts", {}).get("prove"))
        from .sqlcheck import load_schema
        sql_schema = load_schema(getattr(self, "manifest", None))
        if not isinstance(sql_schema, dict):
            sql_schema = None          # no [database] schema, or it could not be read (reported by sql_diags)
        diags = check_program(prog, set(self.prelude.vars), self.search_dir,
                              parse_size(kw) if kw is not None else 64, type_fuel=tf, eval_fuel=ef, strict_safety=strict, prove_all=prove,
                              sql_schema=sql_schema)
        from .check import toplevel_order_diags
        diags.extend(toplevel_order_diags(prog))
        from .values import GC
        if not GC[0]:
            from .tally import tally_problems
            for line, msg in tally_problems(prog, self.search_dir):
                diags.append(Diag(line, msg))
        pm = self._perms
        plat = PLATFORMS.get(getattr(self, "platform", None))
        if plat is not None:
            from .effects import permission_needs
            for kind, (line, name) in sorted(permission_needs(prog, self.search_dir).items(), key=lambda kv: kv[1][0]):
                if kind in plat["missing"]:
                    diags.append(Diag(line, f"'{name}' is not available in {plat['label']}"))
        if pm.restricted:
            for line, name, want in self.unmet_needs(pm, prog):
                diags.append(Diag(line, f"'{name}' needs {want}, which is not granted ({pm.source})"))
        from .sqlcheck import sql_diags
        for line, msg in sql_diags(prog, getattr(self, "manifest", None)):
            diags.append(Diag(line, msg))
        diags.extend(self.package_syntax_diags(prog, Diag))
        diags.extend(self.package_check_diags(prog, Diag))
        if self.pkg_ceilings:
            diags.extend(self.package_diags(prog, Diag))
        diags.extend(self.native_diags(prog, Diag))
        # a call into a package that has an error is not evaluated at compile time: its abort is a consequence of that error
        import re
        bad = {m.group(1) for d in diags if d.kind == "error" for m in [re.match(r"package '([^']+)': ", d.msg)] if m}
        if bad:
            # a name imported by name from such a package (`import names (f) from util`) is also a call into it
            bare = {nm for st in prog.stmts if st.__class__ is ImportDecl and ".".join(st.pkg) in bad for nm in (st.names or [])}
            from .check_base import import_pair
            bare = {import_pair(x)[1] for x in bare}
            diags = [d for d in diags if not (d.kind == "error" and (
                any(d.msg.startswith(f"evaluating `{k}.") for k in bad) or any(d.msg.startswith(f"evaluating `{f}(") for f in bare)))]
        return diags

    def package_syntax_diags(self, prog, Diag):
        """A syntax error in an imported package is reported before anything runs, with the package's file, line and column; the
        line given is the import in the file being checked."""
        from .packages import parse_package
        diags, seen, queue = [], set(), [(prog, 0)]
        while queue:
            cur, via = queue.pop(0)
            for st in cur.stmts:
                if st.__class__ is not ImportDecl:
                    continue
                k = ".".join(st.pkg)
                if k in seen:
                    continue
                seen.add(k)
                found = self.find_package(st.pkg)
                if found is None:
                    continue
                try:
                    pp = parse_package(found[0])[1]
                except MoxieSyntaxError as e:
                    diags.append(Diag(via or st.line, f"package '{k}' has a syntax error: {e}"))
                    continue
                except OSError:
                    continue
                queue.append((pp, via or st.line))
        return diags

    def package_check_diags(self, prog, Diag):
        """Each imported package's own code is type-checked before anything runs, as `moxie check` checks it: its
        statements are checked together (its files share names), and an error is reported at the import line."""
        from .check import check_program
        from .packages import parse_package
        checked = self.__dict__.setdefault("checked_pkgs", {})    # the checked program of each package, which the loader runs
        diags, seen, queue = [], set(), [(prog, 0)]
        from .check_base import unused_imports
        from .sqlcheck import load_schema, sql_diags
        sql_schema = load_schema(getattr(self, "manifest", None))
        if not isinstance(sql_schema, dict):
            sql_schema = None                 # no [database] schema: the packages' queries are not typed, as for the entry
        while queue:
            cur, via = queue.pop(0)
            unused = {id(x) for x in unused_imports(cur)}
            for st in cur.stmts:
                if st.__class__ is not ImportDecl:
                    continue
                k = ".".join(st.pkg)
                if k in seen:
                    continue
                seen.add(k)
                if id(st) in unused:
                    continue                      # an unused import's package is not checked, compiled or loaded
                from .packages import package_files, PackageError
                try:
                    found = package_files(self.search_dir, st.pkg)
                except PackageError:
                    continue                      # reported by package_syntax_diags
                if found is None:
                    if st.pkg != ["session"]:
                        diags.append(Diag(st.line, f"cannot find package '{k}'"))   # reported here, not only when the program runs
                    continue
                try:
                    pp = parse_package(found[0])[1]
                except (OSError, MoxieSyntaxError):
                    continue                      # reported by package_syntax_diags
                for d in check_program(pp, set(self.prelude.vars), self.search_dir, sql_schema=sql_schema):
                    if d.kind != "error":
                        continue                  # warnings are for `moxie check` on the package itself
                    diags.append(Diag(via or st.line, f"package '{k}': line {d.line}: {d.msg}"))
                for line, msg in sql_diags(pp, getattr(self, "manifest", None)):
                    diags.append(Diag(via or st.line, f"package '{k}': line {line}: {msg}"))
                checked[k] = pp                   # rewritten by the check (pack calls), so the loader runs this program
                queue.append((pp, via or st.line))
        return diags

    def native_diags(self, prog, Diag):
        """[native] (Spec 19a): a package may declare foreign functions only when its manifest has a [native] section,
        and may name only the libraries in its `libs`.  Reported before anything runs."""
        from .manifest import package_native, ManifestError
        diags, seen, queue = [], set(), [(prog, 0, None)]
        while queue:
            cur, via, key = queue.pop(0)
            if key is None:
                man = self.manifest or {}
                has, nat, where = ("path" in man), man.get("native"), "the entry package"
            else:
                found = self.find_package(key.split("."))
                has, nat = False, None
                if found is not None and found[1] is not None:
                    try:
                        has, nat = package_native(found[1])
                    except ManifestError as e:
                        diags.append(Diag(via, str(e)))
                where = f"package '{key}'"
            for st in cur.stmts:
                if st.__class__ is ForeignDecl:
                    at = (via or st.line)
                    here = f" (line {st.line})" if via else ""
                    if has and nat is None:
                        diags.append(Diag(at, f"{where} declares foreign functions{here}, but its Moxie.toml has no [native] section; "
                                              f"add one with libs = [\"{st.lib}\"]"))
                    elif nat is not None and nat["libs"] is not None and st.lib not in nat["libs"]:
                        diags.append(Diag(at, f"{where} names the native library '{st.lib}'{here}, which is not in its [native] libs "
                                              f"({', '.join(nat['libs']) or 'none'})"))
                elif st.__class__ is ImportDecl:
                    k = ".".join(st.pkg)
                    if k in seen:
                        continue
                    seen.add(k)
                    found = self.find_package(st.pkg)
                    if found is None:
                        continue
                    try:
                        from .packages import parse_package
                        pp = parse_package(found[0])[1]
                    except (OSError, MoxieSyntaxError):
                        continue
                    queue.append((pp, via or st.line, k))
        return diags

    @staticmethod
    def kind_unmet(pm, kind):
        """The description of what `kind` needs if `pm` grants nothing that satisfies it, else None."""
        if kind.startswith("platform:"):
            return None                       # decided by the platform, not by a grant (static_check)
        if kind == "fs":
            ok, want = pm.allows_kind("fs.read") or pm.allows_kind("fs.write"), "fs.read or fs.write"
        elif kind == "net":
            ok, want = pm.allows_kind("net.connect") or pm.allows_kind("net.listen"), "net.connect or net.listen"
        elif kind.startswith("ffi:"):
            ok, want = pm.ffi_ok(kind[4:]), f"ffi for '{kind[4:]}'"
        else:
            ok, want = pm.allows_kind(kind), kind
        return None if ok else want

    def unmet_needs(self, pm, prog):
        from .effects import permission_needs
        out = []
        for kind, (line, name) in sorted(permission_needs(prog, self.search_dir).items(), key=lambda kv: kv[1][0]):
            want = self.kind_unmet(pm, kind)
            if want:
                out.append((line, name, want))
        return out

    def find_package(self, parts):
        """([files in compile order], folder or None), or None; see packages.py."""
        from .packages import package_files, PackageError
        try:
            return package_files(self.search_dir, parts)
        except PackageError:
            return None

    def package_diags(self, prog, Diag):
        """Per-package ceilings (Spec 19d): everything a package's code can reach must fit its own table and the program's."""
        from .effects import Needs
        from .perms import Combined
        diags, seen, queue = [], set(), [(prog, 0)]
        while queue:
            cur, via = queue.pop(0)
            for st in cur.stmts:
                if st.__class__ is not ImportDecl:
                    continue
                key = ".".join(st.pkg)
                if key in seen:
                    continue
                seen.add(key)
                found = self.find_package(st.pkg)
                if found is None:
                    continue
                try:
                    from .packages import parse_package
                    pp = parse_package(found[0])[1]
                    path = found[0][0]
                except (OSError, MoxieSyntaxError):
                    continue
                queue.append((pp, via or st.line))
                ceil = self.pkg_ceilings.get(key)
                if ceil is None:
                    continue
                pm = Combined(self._perms, ceil, key)
                nd = Needs(pp)          # a package is held to what its own code does; a called package has its own ceiling
                acc = dict(nd.solve())
                for s in nd.sum.values():
                    for eff, w in s.eff.items():
                        acc.setdefault(eff, w)
                for kind, w in sorted(acc.items(), key=lambda kv: kv[1][1]):
                    want = self.kind_unmet(pm, kind)
                    if want:
                        diags.append(Diag(via or st.line, f"package '{key}' ({os.path.basename(path)}:{w[1]}): '{w[2]}' needs {want}, "
                                                       f"which is not granted to it ({ceil.source})"))
        for key, ceil in self.pkg_ceilings.items():
            if key not in seen:
                diags.append(Diag(1, f"no imported package is named '{key}' ({ceil.source})", "warning"))
        return diags

    def check_source(self, src, file="<input>"):
        """`moxie check`: parse and run the core static checks. Returns an exit code."""
        try:
            prog = self.load_source(src, file)
        except MoxieSyntaxError as e:
            self.err.write(str(e) + "\n")
            return 2
        diags = self.static_check(prog)
        from .check_base import STRICT
        if STRICT[0]:
            for d in diags:
                if d.kind == "warning":
                    d.kind = "error"
        for d in diags:
            if d.kind != "error":
                self.err.write(f"{file}:{d.line}: {d.kind}: {d.msg}\n")
        errs = [d for d in diags if d.kind == "error"]
        write_errors(self.err, file, errs)
        if not errs:
            self.out.write(f"{file}: ok\n")
        return 1 if errs else 0

    def load_source(self, src, file="<input>"):
        self.file = file
        from . import parser as _parser
        _parser.SEARCH_DIR[0] = self.search_dir
        try:
            prog = parse_program(src, file)
            self.progs.append(prog)
            return prog
        finally:
            _parser.SEARCH_DIR[0] = None

    def decls_all(self):
        """The tuple and enum declarations of every loaded program, by name (layout.type_decls)."""
        from .layout import type_decls
        decls = {}
        for pr in self.progs:
            decls.update(type_decls(pr))
        return decls

    def frame_size(self, node):
        """Bytes of a user function's call frame: parameters, locals and result (layout.frame_total), cached per declaration."""
        v = self.frame_cache.get(id(node))
        if v is None:
            from .layout import frame_total
            v = self.frame_cache[id(node)] = frame_total(node, self.decls_all())
        return v

    def startup_rewind(self):
        """Both stacks of the current fiber rewind to empty (GC off): after a file's module-level values and init blocks."""
        fib = self.cur_fiber
        if fib is not None and (self.strings_limit is not None or self.temps_limit is not None):
            fib.strs = fib.tmps = 0

    def node_charge(self, et, ci):
        """A node of a recursive enum built with GC off: its bytes go on the strings stack (Spec section 3, Tuples, enums, aliases, unions)."""
        if self.strings_limit is None or not et.recursive or not ci.fields:
            return
        nb = getattr(ci, "node_bytes", None)
        if nb is None:
            from .layout import layout, REF, WORD
            decls = self.decls_all()
            nb = 2 * WORD                  # a node's header: its case tag and its link
            for ft in ci.ftypes or []:
                r = layout(ft, decls) if ft is not None else None
                nb += r[0] if r is not None else REF
            ci.node_bytes = nb
        self.charge_space("s", nb)

    # ------------------------------------------------------------ literals / names
    def ev_IntLit(self, n, env):
        v = n.v
        s = n.suffix
        if s:
            cls = INT_CLASSES.get({"i8": "Int8", "i16": "Int16", "i32": "Int32", "i64": "Int64",
                                   "u8": "UInt8", "u16": "UInt16", "u32": "UInt32", "u64": "UInt64"}.get(s, ""))
            if cls is not None:
                if not cls.fits(v):
                    raise Abort(f"literal {v} does not fit {cls.tname}")
                return Done(cls(v))
            if s == "f":
                return Done(F32.of(float(v)))
        return Done(v)

    def ev_QtyLit(self, n, env):
        r = getattr(self, "ev_" + n.num.__class__.__name__)(n.num, env)         # units are erased: `5.0 m` is 5.0
        if n.scale is not None and n.scale != 1:
            v = r.v if hasattr(r, "v") else r              # a scaled unit is stored in its base unit: `5.0 km` is 5000.0
            if isinstance(v, int) and not isinstance(v, bool) and float(n.scale).is_integer():
                return Done(v * int(n.scale))              # an Int quantity stays an Int: `3 km` is 3000
            return Done(float(f"{v * n.scale:.12g}"))   # 12 digits: `2.01 km` is 2010.0, not 2009.9999999999998
        return r

    def ev_QtyIn(self, n, env):
        v = yield from self.ev(n.e, env)
        return v if n.scale == 1 else float(f"{v / n.scale:.12g}")          # a quantity is stored in its base unit; `d in km` divides by the factor

    def ev_UnitDecl(self, n, env):
        return Done(UNIT)

    def ev_FloatLit(self, n, env):
        if n.suffix == "f":
            return Done(F32.of(n.v))
        return Done(n.v)

    def ev_DecLit(self, n, env):
        t = n.text
        sc = len(t.split(".")[1]) if "." in t else 0
        return Done(Dec(Decimal(t), sc))

    def ev_CharLit(self, n, env):
        return Done(Char(n.c))

    def ev_BytesLit(self, n, env):
        return Done(ArrayV([Byte_(b) for b in n.b]))

    def ev_ByteChar(self, n, env):
        return Done(Byte_(n.v))

    def ev_KwLit(self, n, env):
        return Done(Kw(n.name))

    def ev_DurLit(self, n, env):
        return Done(Dur(int(n.v * DUR_UNITS[n.unit])) if not isinstance(n.v, float) else Dur(int(n.v * DUR_UNITS[n.unit])))

    def ev_BoolLit(self, n, env):
        return Done(n.b)

    def ev_UnitLit(self, n, env):
        return Done(UNIT)

    def ev_StrLit(self, n, env):
        parts = n.parts
        if len(parts) == 1 and parts[0].__class__ is str:
            return Done(parts[0])
        if not parts:
            return Done("")
        return self._str_interp(n, env)

    def _str_interp(self, n, env):
        out = []
        for p in n.parts:
            if p.__class__ is str:
                out.append(p)
            else:
                v = yield from self.ev(p.expr, env)
                if p.spec:
                    out.append(apply_spec(v, p.spec, self, self.find_locale(env)))
                else:
                    out.append(display(v, self))
        s = "".join(out)
        if self.strings_limit is not None:
            self.charge_space("s", len(s), n.line)
        return s

    def find_locale(self, env):
        e = env
        while e is not None:
            if e.usings:
                for v in e.usings.values():
                    if isinstance(v, TupleV) and v.tname == "Locale":
                        return {n: x for n, x in zip(v.names, v.vals)}
            e = e.parent
        return None

    def ev_Name(self, n, env, hint=None):
        name = n.name
        v = env.lookup("DLList" if n.dl else name, self)
        if v is MISSING:
            return self._name_missing(n, env, hint)
        if v.__class__ is LazyV:
            return self._force_lazy(v)
        if v.__class__ is NeedV:
            return self._force_need(v)
        if v.__class__ is TypeV and isinstance(v.info, EnumInfo) and v.info.et.prelude:       # the program's own case `Option` beats the prelude type
            c = self.resolve_case(name, hint)
            if c is not None and not c[0].prelude:
                return Done(self.case_value(c[0], c[1]))
        return Done(v)

    def _force_need(self, nv):
        if not nv.done:
            if nv.busy:
                raise Abort(f"circular dependency: `{nv.label or 'a lazy value'}` reads itself while it is being computed, so it has no value yet", nv.line)
            nv.busy = True
            try:
                if nv.ann is not None:
                    r = yield from self.evh(nv.expr, nv.env, nv.ann)
                    r = self.coerce(r, nv.ann, nv.env)
                else:
                    r = yield from self.ev(nv.expr, nv.env)
                if nv.post is not None:
                    r = yield from nv.post(r)
            finally:
                nv.busy = False
            nv.value = r
            nv.done = True
        return nv.value

    def is_external(self, c):
        """True when the storage delegate `c` keeps its value in a resource: it has a static `load`."""
        return "load" in self.statics.get(self.rtype_name(c), {})

    def ext_read(self, cname):
        """A read of external state: `load` gets the stored form from its resource, and `decode` gives the value."""
        ms = self.statics.get(cname, {})
        r = yield from self.apply(ms["load"][0], [])
        return (yield from self.apply(ms["decode"][0], [r]))

    def ext_read_sync(self, x):
        """The slot's value for an external field: the loaded value, wrapped in its field delegate when it has one, as a
        stored delegate field's slot holds it. A field read then runs the delegate's getter, as for any delegate field."""
        v = self.run_sync(self.ext_read(x.cname))
        if x.dname is None:
            return v
        dinfo = self.tuples.get(x.dname)
        return TupleV([v], dinfo.names if dinfo else ["value"], x.dname)

    def ext_write(self, cname, v):
        """A write to external state: `encode` gives the stored form, which `save` puts in its resource."""
        ms = self.statics.get(cname, {})
        r = yield from self.apply(ms["encode"][0], [v])
        yield from self.apply(ms["save"][0], [r])

    def storage_round(self, f, v):
        """A value of a storage delegate field as the field keeps it: encoded to the stored form, then decoded. The stored
        form is what the layout sizes; decoding it gives back the value the field will read as."""
        c = f.storage_delegate
        cname = self.rtype_name(c)
        if c.groups:                                  # a stateful storage delegate: its instance, built from the literals
            info = self.tuples[cname]
            inst = TupleV([a.expr.parts[0] for g in c.groups for a in g], info.names, cname)
            r = yield from self.apply_method(self.methods_of(inst, "encode")[0], inst, [v])
            return (yield from self.apply_method(self.methods_of(inst, "decode")[0], inst, [r]))
        ms = self.statics.get(cname, {})
        r = yield from self.apply(ms["encode"][0], [v])
        return (yield from self.apply(ms["decode"][0], [r]))

    def force_need_sync(self, nv):
        """Forces a thunk (a `lazy` field read from outside a generator), on the interpreter that is running."""
        return self.run_sync(self._force_need(nv))

    def _force_lazy(self, lz):
        r = yield from self.ev(lz.expr, lz.env)
        return r

    def _name_missing(self, n, env, hint):
        c = self.resolve_case(n.name, hint)
        if c is not None:
            et, ci = c
            return Done(self.case_value(et, ci))
        raise Abort(f"undefined name '{n.name}'", n.line)

    def ev_PH(self, n, env):
        v = env.lookup(f"_{n.idx}", self)
        if v is MISSING:
            raise Abort("placeholder used outside a function literal", n.line)
        return Done(v)

    def ev_UpdCur(self, n, env):
        cell = self.find_recv(env)
        return Done(self.field_get(cell.value, n.name, n.line))

    def ev_Slot(self, n, env):
        return Done(SLOT)

    def ev_Dollar(self, n, env):
        return self.ev(n.expr, env)

    def ev_ForwardBind(self, n, env):
        if False:
            yield                              # a forward declaration does nothing when it runs: its definition does
        return UNIT

    def ev_Refine(self, n, env):
        ok = yield from self.ev(n.cond, env)
        if ok is not True and CONTRACTS[0]:
            raise Abort(f"`{n.name}` must satisfy `{n.text}`", n.line)
        return UNIT

    def ev_ElemCheck(self, n, env):
        """A value put into a `List[Alias]` (see the parser's refined-element rewrite): checked against the alias when the program runs,
        and removed by --release, as any contract is."""
        v = yield from self.ev(n.expr, env)
        if CONTRACTS[0]:
            inner = Env(env)
            inner.vars["item"] = v
            ok = yield from self.ev(n.cond, inner)
            if ok is not True:
                raise Abort(f"an element of a `{n.alias}` list must satisfy `{n.text}`", n.line)
        return v

    def ev_Gimme(self, n, env):
        e = self.gimme_scope(n, env)
        return Done(e.vars[n.name])

    def ev_Carry(self, n, env):
        """A block's first line `total, count`: each name starts as a copy of the outer one.  In a loop only the first pass copies; later
        passes already have the carried value."""
        par = env.parent
        for it in n.items:
            if par is not None and par.hidden and it.name in par.vars:
                continue
            if it.n is None:
                v = env.lookup(it.name, None)
                if v is MISSING:
                    raise Abort(f"no outer '{it.name}' to start from", n.line)
            else:
                v = self.gimme_scope(it, env).vars[it.name]
            env.vars[it.name] = v
        return Done(UNIT)

    def gimme_scope(self, n, env):
        if n.n == "*":
            return env.mod                                 # `name@`: the module-level scope
        if isinstance(n.n, str):
            e = env
            while e is not None:
                if e.labels == n.n:
                    return e                               # `name@label`: the nearest scope labeled `label`, looked up downward
                e = e.parent
            raise Abort(f"no enclosing scope is labeled `{n.n}:`", n.line)
        layers = []
        e = env
        while e is not None:
            if not e.hidden:
                layers.append(e)
            if e.parent is None or e is e.mod:
                break
            e = e.parent
        if isinstance(n.n, str):
            raise Abort(f"`{n.name}@{n.n}` needs the program to be checked first", n.line)
        count = 0
        for e in layers[1:]:
            if n.name in e.vars:
                count += 1
                if count == n.n:
                    return e
        raise Abort(f"no enclosing block binds '{n.name}' at {n.name}@{n.n}", n.line)

    # ------------------------------------------------------------ compound literals
    def ev_TupleE(self, n, env):
        vals = []
        names = []
        any_name = False
        for label, e, spread in n.items:
            if spread:
                sv = yield from self.ev(e, env)
                if isinstance(sv, TupleV):
                    for i, x in enumerate(sv.vals):
                        nm = sv.names[i] if sv.names else None
                        if nm is not None and nm in names:
                            vals[names.index(nm)] = x
                        else:
                            vals.append(x)
                            names.append(nm)
                            any_name = any_name or nm is not None
                continue
            v = yield from self.ev(e, env)
            if label is not None and not isinstance(label, int):
                if label in names:
                    vals[names.index(label)] = v
                    continue
                any_name = True
            elif isinstance(label, int):
                label = None
            vals.append(v)
            names.append(label)
        return TupleV(vals, names if any_name else None)

    def ev_MArr(self, n, env):
        rows = []
        cur_dims = []
        flat = []
        # rows: list of (cells, sepLevel) ; level 1 = ';' , 2 = ';;'
        counts = []
        for cells, level in n.rows:
            vs = []
            for label, e, spread in cells:
                v = yield from self.ev(e, env)
                vs.append(v)
            rows.append((vs, level))
        cols = len(rows[0][0])
        nrows_per_layer = []
        cnt = 0
        layers = 1
        for vs, level in rows:
            flat.extend(vs)
            cnt += 1
            if level >= 2:
                nrows_per_layer.append(cnt)
                cnt = 0
        if cnt:
            nrows_per_layer.append(cnt)
        r = nrows_per_layer[0]
        if len(nrows_per_layer) > 1:
            shape = (len(nrows_per_layer), r, cols)
        else:
            shape = (r, cols)
        return ArrayV(flat, len(flat), shape=shape)

    def ev_PathE(self, n, env):
        return Done(PathV(n.segs[0], n.segs[1:]))

    def ev_RangeE(self, n, env):
        lo = hi = None
        if n.lo is not None:
            lo = yield from self.ev(n.lo, env)
        if n.hi is not None:
            hi = yield from self.ev(n.hi, env)
        if n.step is not None:
            st = yield from self.ev(n.step, env)
            if not isinstance(st, int) or isinstance(st, bool):
                raise Abort("a range step is a whole number", n.line)
            if st == 0:
                raise Abort("a range step can't be 0", n.line)
            return RangeV(lo, hi, int(st), n.incl, True)
        step = 1
        if (isinstance(n.lo, IntLit) or (isinstance(n.lo, Unary))) and n.hi is not None and lo is not None and hi is not None:
            if isinstance(lo, int) and isinstance(hi, int) and lo > hi and self._is_lit(n.lo) and self._is_lit(n.hi):
                step = -1
        return RangeV(lo, hi, step, n.incl)

    def _is_lit(self, e):
        return isinstance(e, (IntLit,)) or (isinstance(e, Unary) and isinstance(e.e, IntLit))

    # ------------------------------------------------------------ operators
    def ev_Unary(self, n, env):
        v = yield from self.ev(n.e, env)
        op = n.op
        if op == "not":
            return not v
        if op == "-":
            u = self.user_unary(v, "-")
            if u is not None:
                return (yield from self.apply(u, [v]))
            return negate(v)
        if op == "~":
            return bit_not(v)
        raise Abort(f"bad unary {op}")

    def user_unary(self, v, op):
        return None

    def ev_AndE(self, n, env):
        l = yield from self.ev(n.l, env)
        if not l:
            return False
        return (yield from self.ev(n.r, env))

    def ev_OrE(self, n, env):
        l = yield from self.ev(n.l, env)
        if l:
            return True
        return (yield from self.ev(n.r, env))

    def ev_Binary(self, n, env):
        # simple operands (a plain name, an unsuffixed integer literal) are read here, without a generator per operand;
        # anything else (lazy or pending values, enum type names, suffixed literals, DLList names) takes the full path
        a = n.l
        c = a.__class__
        if c is Name and not a.dl:
            l = env.lookup(a.name, self)
            if l is MISSING or l.__class__ in QUICK_SKIP:
                l = yield from self.ev(a, env)
        elif c is IntLit and not a.suffix:
            l = a.v
        else:
            l = yield from self.ev(a, env)
        a = n.r
        c = a.__class__
        if c is Name and not a.dl:
            r = env.lookup(a.name, self)
            if r is MISSING or r.__class__ in QUICK_SKIP:
                r = yield from self.ev(a, env)
        elif c is IntLit and not a.suffix:
            r = a.v
        else:
            r = yield from self.ev(a, env)
        if l.__class__ is int and r.__class__ is int:
            # two plain Ints: the common case, done here without the general binop path. An overflow, or a
            # division, takes the general path, which raises or computes as before.
            op = n.op
            if op == "+":
                v = l + r
            elif op == "-":
                v = l - r
            elif op == "*":
                v = l * r
            elif op == "<":
                return l < r
            elif op == "<=":
                return l <= r
            elif op == ">":
                return l > r
            elif op == ">=":
                return l >= r
            elif op == "==":
                return l == r
            elif op == "~=":
                return l != r
            else:
                v = None
            if v is not None and INT_MIN <= v <= INT_MAX:
                return v
        return (yield from self.binop(n.op, l, r, n.line, env))

    def binop(self, op, l, r, line=0, env=None):
        tl = l.__class__
        tr = r.__class__
        # primitives fast paths
        if (tl is int or tl is float) and tl is tr:
            if op in ("+", "-", "*", "/", "%"):
                return Done(arith(op, l, r))
            if op == "<":
                return Done(l < r)
            if op == ">":
                return Done(l > r)
            if op == "<=":
                return Done(l <= r)
            if op == ">=":
                return Done(l >= r)
            if op == "==":
                return Done(l == r)
            if op == "~=":
                return Done(l != r)
        return self._binop_slow(op, l, r, line, env)

    def _binop_slow(self, op, l, r, line, env=None):
        # user-defined operator?
        u = self.find_op(op, l, r, env)
        if u is not None:
            return (yield from self.apply_method(u, l, [r]))
        if op in ("+", "-"):
            from .system import cal_binop        # lazy: system imports the interpreter's own modules
            v = cal_binop(op, l, r)
            if v is not None:
                return v
        if op == "~=":
            u = self.find_op("==", l, r, env)
            if u is not None:
                v = yield from self.apply_method(u, l, [r])
                return not v
            return not self.values_eq(l, r)
        if op == "==":
            return self.values_eq(l, r)
        if op in ("<", ">", "<=", ">="):
            ul = self.find_op("<", l, r, env)
            if ul is not None:
                if op == "<":
                    return (yield from self.apply_method(ul, l, [r]))
                if op == ">":
                    return (yield from self.apply_method(ul, r, [l]))
                lt_ = yield from self.apply_method(ul, l, [r])
                gt_ = yield from self.apply_method(ul, r, [l])
                if op == "<=":
                    return not gt_
                return not lt_
            if op == "<":
                return lt(l, r)
            if op == ">":
                return lt(r, l)
            if op == "<=":
                return not lt(r, l)
            return not lt(l, r)
        if op in ("|>>", "<$>", "<*>", "~>"):
            return (yield from self.functor_op(op, l, r))
        if op == "+":
            if isinstance(l, str) and isinstance(r, str):
                if self.strings_limit is not None:
                    self.charge_space("s", len(l) + len(r), line)
                return l + r
            if isinstance(l, Collection):
                if l.__class__ is DLListV and l.has_focus:
                    # a DLList takes the new elements at its right end; only that side is copied
                    extra = list(r.items) if isinstance(r, Collection) and r.kind == l.kind else [r]
                    return dl_append(l, extra, self.dl_cap(l, l.count + len(extra)))
                if isinstance(r, Collection) and l.kind == r.kind:
                    return self.new_seq(l, l.items + r.items)
                if l.kind == "Ring":
                    return l.appended(r)          # `r + x` drops the oldest item when full, without copying the ring
                if l.__class__ is ListV and l.pv is None and len(l) < l.cap:
                    return l.appended(r, l.cap)   # GC off: a List with room takes `x` at its end without copying the list
                return self.new_seq(l, l.items + [r])
            if isinstance(l, DictV) and isinstance(r, TupleV) and l.pv is not None:
                return l.with_entry(r.vals[0], r.vals[1])
            if isinstance(l, DictV) and isinstance(r, TupleV):
                d = dict(l.d)
                d[r.vals[0]] = r.vals[1]
                return DictV(d, l.cap)
            if isinstance(l, SetV):
                d = dict(l.items)
                if isinstance(r, SetV):
                    d.update(r.items)
                else:
                    d[r] = True
                return SetV(d, l.cap)
        if op in ("-", "&", "^") and isinstance(l, SetV):          # Set algebra: difference (or one element removed), intersection, symmetric difference
            rs = r.items if isinstance(r, SetV) else {r: True}
            if op == "-":
                return SetV({k: True for k in l.items if k not in rs}, l.cap)
            if op == "&":
                return SetV({k: True for k in l.items if k in rs}, l.cap)
            d = {k: True for k in l.items if k not in rs}
            d.update({k: True for k in rs if k not in l.items})
            return SetV(d, l.cap)
        if op == "*":
            if isinstance(l, Collection) and isinstance(r, int):
                return self.new_seq(l, l.items * r)
            if isinstance(l, str) and isinstance(r, int):
                return l * r
        return arith(op, l, r)

    def dl_cap(self, like, n):
        """The capacity a DLList needs to hold `n` elements: its own, or, for a literal-sized DLList that is full, `n`."""
        if n <= like.cap:
            return like.cap
        if like.count != like.cap or isinstance(like.cap, DeclCap):
            raise Abort(f"DLList capacity {like.cap} exceeded")
        return n                                   # a literal-sized DLList grows to fit, as a literal-sized List does

    def new_seq(self, like, items):
        if like.__class__ is DLListV:
            # a DLList stays a DLList: the focus keeps its position, and a new focus goes to the first element if there was none
            cap = self.dl_cap(like, len(items))
            fi = like.nb if like.has_focus else (0 if items else None)
            return dl_like(like, items, fi, cap)
        if like.kind == "Ring":
            return RingV(items[-like.cap:] if len(items) > like.cap else items, like.cap)
        if like.kind == "List":
            if len(items) > like.cap:
                # a list whose capacity is only its literal's length grows to fit a concatenation;
                # a list with a capacity the program wrote does not, even when it is full
                if len(like) != like.cap or isinstance(like.cap, DeclCap):
                    raise Abort(f"List capacity {like.cap} exceeded")
                return ListV(items, len(items))
            return ListV(items, like.cap)
        return ArrayV(items, len(items))

    def values_eq(self, a, b):
        return eq(a, b)

    def functor_op(self, op, l, r):
        if op == "|>>":
            m = self.find_method_for(l, "flat_map")
            if m is not None:
                return (yield from self.apply_method(m, l, [r]))
            if isinstance(l, EnumV) and l.et is RESULT_T:
                if l.case == "Ok":
                    return (yield from self.apply(r, [l.vals[0]]))
                return l
            if isinstance(l, (ListV, ArrayV)):
                out = []
                for x in l.items:
                    y = yield from self.apply(r, [x])
                    out.extend(y.items if isinstance(y, Collection) else [y])
                return ListV(out, len(out)) if isinstance(l, ListV) else ArrayV(out, len(out))
            raise Abort("'|>>' needs a Monad on the left")
        if op == "<$>":
            m = self.find_method_for(r, "fmap")
            if m is not None:
                return (yield from self.apply_method(m, r, [l]))
            if isinstance(r, EnumV) and r.et is RESULT_T:
                if r.case == "Ok":
                    return Ok((yield from self.apply(l, [r.vals[0]])))
                return r
            if isinstance(r, (ListV, ArrayV)):
                out = []
                for x in r.items:
                    out.append((yield from self.apply(l, [x])))
                return ListV(out, len(out)) if isinstance(r, ListV) else ArrayV(out, len(out))
            raise Abort("'<$>' needs a Functor on the right")
        if op == "<*>":
            m = self.find_method_for(l, "ap")
            if m is not None:
                return (yield from self.apply_method(m, l, [r]))
            if isinstance(l, EnumV) and l.et is RESULT_T:
                if l.case == "Err":
                    return l
                if r.case == "Err":
                    return r
                return Ok((yield from self.apply(l.vals[0], [r.vals[0]])))
            raise Abort("'<*>' needs an Applicative on the left")
        if op == "~>":
            return ComposeV([l, r])
        raise Abort(f"bad operator {op}")

    def ev_InOp(self, n, env):
        l = yield from self.ev(n.l, env)
        r = yield from self.ev(n.r, env)
        res = self.contains(r, l)
        return (not res) if n.neg else res

    def contains(self, coll, x):
        if isinstance(coll, RangeV):
            lo, hi, st = coll.start, coll.limit, coll.step
            if st < 0:
                if lo is not None and x > lo:
                    return False
                if hi is not None and not (x >= hi if coll.incl else x > hi):
                    return False
                return lo is None or (lo - x) % -st == 0
            if lo is not None and x < lo:
                return False
            if hi is not None and not (x <= hi if coll.incl else x < hi):
                return False
            return st == 1 or lo is None or (x - lo) % st == 0
        if isinstance(coll, Collection):
            return x in coll.items
        if isinstance(coll, SetV):
            return coll.has(x)
        if isinstance(coll, DictV):
            return coll.has(x)
        if isinstance(coll, str):
            return x in coll
        raise Abort(f"'in' does not work on {type_name(coll)}")

    def ev_IsOp(self, n, env):
        v = yield from self.ev(n.e, env)
        b = {}
        if self.pmatch(n.pat, v, b, env):
            env.vars.update(b)
            return True
        return False

    def ev_Q(self, n, env):
        v = yield from self.ev(n.e, env)
        if isinstance(v, EnumV) and v.et is RESULT_T:
            if v.case == "Ok":
                return v.vals[0]
            err = v.vals[0]
            err = self.convert_error(err, env)
            func = env.func
            if func is not None and func.is_entry and not func.closure:
                raise ProgramExit(1, "error: " + self.describe_error(err))
            raise ReturnEx(Err(err))
        if isinstance(v, EnumV) and v.et.name == "Option" and v.case in ("Some", "None"):
            if v.case == "Some":
                return v.vals[0]
            func = env.func
            if func is not None and func.is_entry and not func.closure:
                raise ProgramExit(1, "error: `?` met `None`")
            raise ReturnEx(v)
        raise Abort("'?' needs a Result or an Option", n.line)

    def describe_error(self, e):
        if isinstance(e, TupleV) and e.tname == "Error":
            code = e.vals[0]
            nm = ERR_NAMES.get(code, str(code))
            return f"{nm}: {e.vals[1]}"
        return display(e, self)

    def convert_error(self, err, env):
        func = env.func
        if func is None or func.ret is None:
            return err
        r = func.ret
        if isinstance(r, TName) and r.path[-1] == "Result" and r.groups and len(r.groups[0]) >= 2:
            et = r.groups[0][1]
            en = self.rtype_name(et)
            if en and type_name(err) != en and en in self.froms:
                src = type_name(err)
                for sn, clo in self.froms[en]:
                    if sn == src:
                        return self.run_sync(self.apply(clo, [err]))
        return err

    # ------------------------------------------------------------ control flow expressions
    def ev_IfE(self, n, env, hint=None):
        for cond, body in n.branches:
            c = yield from self.ev(cond, env)
            if c:
                return (yield from self.ev_body(body, env, hint))
        if n.else_ is not None:
            return (yield from self.ev_body(n.else_, env, hint))
        return UNIT

    def ev_body(self, body, env, hint=None):
        if body.__class__ is Block:
            return self.ev_Block(body, env, hint=hint)
        if UTAGS and id(body.e if body.__class__ is ExprStmt else body) in UTAGS:
            return self._tagged_body(body, env, hint)
        return self.exec_stmt(body, env, hint)

    def _tagged_body(self, body, env, hint):
        v = yield from self.exec_stmt(body, env, hint)
        if isinstance(v, Collection):
            v.tag = UTAGS[id(body.e if body.__class__ is ExprStmt else body)][1]
        return v

    def ev_WhenE(self, n, env, hint=None):
        if n.scrut is None:
            for arm in n.arms:
                g = arm.guard
                if isinstance(g, PH) or (isinstance(g, Name) and g.name == "_"):
                    return (yield from self.ev_body(arm.body, env, hint))
                c = yield from self.ev(g, env)
                if c:
                    return (yield from self.ev_body(arm.body, env, hint))
            raise Abort("no arm of 'when:' matched", n.line)
        v = yield from self.ev(n.scrut, env)
        for arm in n.arms:
            for p in arm.pats:
                b = {}
                if self.pmatch(p, v, b, env):
                    scope = Env(env)
                    scope.vars.update(b)
                    if arm.guard is not None:
                        g = yield from self.ev(arm.guard, scope)
                        if not g:
                            continue
                    return (yield from self.ev_body(arm.body, scope, hint))
        raise Abort(f"no arm of 'when' matched {show(v, self)}", n.line)

    def ev_DoE(self, n, env, hint=None):
        try:
            return (yield from self.ev_body(n.body, env, hint))
        except BreakEx as b:
            if n.label is not None and b.label == n.label:
                return b.value if b.value is not None else UNIT
            raise

    def ev_Block(self, n, env, hint=None, scope=True):
        e = Env(env) if scope else env
        if scope and getattr(n, "label", None) is not None:
            e.labels = n.label                           # `t: if`: this branch's scope is labeled `t`
        last = UNIT
        stmts = n.stmts
        k = len(stmts) - 1
        for i, s in enumerate(stmts):
            if i == k:
                last = yield from self.exec_stmt(s, e, hint)
                if UTAGS and isinstance(last, Collection):
                    tg = UTAGS.get(id(s.e if s.__class__ is ExprStmt else s))
                    if tg is not None:
                        last.tag = tg[1]
            else:
                yield from self.exec_stmt(s, e)
        return last

    def exec_stmts(self, stmts, e):
        if getattr(e, "mod", None) is e:
            self.mod_decls.setdefault(id(e), set()).update(declared_names(stmts))
        last = UNIT
        for s in stmts:
            last = yield from self.exec_stmt(s, e)
        return last

    def exec_stmt(self, s, env, hint=None):
        c = s.__class__
        if hint is not None and c in (Name, Call, IfE, WhenE, Block, DoE):
            return self.evh(s, env, hint)
        if c is ExprStmt:
            return self.evh(s.e, env, hint) if hint is not None else self.ev(s.e, env)
        return self.disp[c](s, env)

    def ev_ExprStmt(self, n, env):
        return self.ev(n.e, env)

    def ev_TrailIf(self, n, env):
        c = yield from self.ev(n.cond, env)
        if c:
            yield from self.exec_stmt(n.stmt, env)
        return UNIT

    def ev_Return(self, n, env):
        v = UNIT
        if n.e is not None:
            hint = env.func.ret if env.func is not None else None
            v = yield from self.evh(n.e, env, hint)
            if UTAGS and isinstance(v, Collection):
                tg = UTAGS.get(id(n.e))
                if tg is not None:
                    v.tag = tg[1]
        raise ReturnEx(v)

    def ev_Break(self, n, env):
        v = None
        if n.e is not None:
            v = yield from self.ev(n.e, env)
        raise BreakEx(n.label, v, n.daemon)
        yield

    def ev_Continue(self, n, env):
        raise ContinueEx(n.label)
        yield

    def ev_TodoE(self, n, env):
        msg = "todo"
        if n.msg is not None:
            msg = yield from self.ev(n.msg, env)
        raise Abort(f"todo: {msg}", n.line)
        yield

    # ------------------------------------------------------------ loops
    def loop_body(self, body, I):
        if self.strings_limit is None and self.temps_limit is None:
            if body.__class__ is Block:
                return self.exec_stmts(body.stmts, I)
            return self.exec_stmt(body, I)
        return self.counted_body(body, I)

    def counted_body(self, body, I):
        """One iteration with the strings and temps stacks counted (GC off). The iteration rewinds both stacks to where it began,
        at its end and at `continue`; a `break` keeps them, since its value may live in the enclosing scope (Spec section 3)."""
        fib = self.cur_fiber
        if fib is None:
            return (yield from (self.exec_stmts(body.stmts, I) if body.__class__ is Block else self.exec_stmt(body, I)))
        ms, mt = fib.strs, fib.tmps
        if body.__class__ is Block:
            gen = self.exec_stmts(body.stmts, I)
        else:
            gen = self.exec_stmt(body, I)
        try:
            r = yield from gen
        except ContinueEx:
            fib.strs, fib.tmps = ms, mt
            raise
        fib.strs, fib.tmps = ms, mt
        return r

    def charge_space(self, kind, n, line=0):
        """Count n bytes on the current fiber's strings (kind "s") or temps (kind "t") stack; abort when it is over the [fibers] limit."""
        fib = self.cur_fiber
        if fib is None:
            return
        if kind == "s":
            fib.strs += n
            if self.strings_limit is not None and fib.strs > self.strings_limit:
                raise Abort(f"strings stack overflow: the fiber's [fibers] strings of {self.strings_limit:,} bytes is full", line)
        else:
            fib.tmps += n
            if self.temps_limit is not None and fib.tmps > self.temps_limit:
                raise Abort(f"temps stack overflow: the fiber's [fibers] temps of {self.temps_limit:,} bytes is full", line)

    def carry(self, I, L, env, skip=()):
        for k, v in I.vars.items():
            if k in skip:
                continue
            if env.lookup(k, None) is not MISSING or k in L.vars:
                L.vars[k] = v

    def ev_ForE(self, n, env):
        src = yield from self.ev(n.iter, env)
        it = self.make_iter(src)
        L = Env(env, hidden=True)
        pnames = self.pattern_names(n.pat)
        result = None
        broke = False
        while True:
            x = yield from self.iter_next(it)
            if x is END:
                break
            if self.heap_limit is not None:
                heap.tick(self)
            I = Env(L)
            I.labels = getattr(n, "label", None)     # `t: for`: `name@t` looks into this loop
            b = {}
            if not self.pmatch(n.pat, x, b, env):
                raise Abort("for pattern did not match", n.line)
            I.vars.update(b)
            try:
                yield from self.loop_body(n.body, I)
            except ContinueEx as c:
                if c.label is not None and c.label != n.label:
                    raise
                self.carry(I, L, env, pnames)
                continue
            except BreakEx as br:
                if br.daemon or (br.label is not None and br.label != n.label):
                    raise
                broke = True
                result = br.value if br.value is not None else UNIT
                break
            self.carry(I, L, env, pnames)
        if broke:
            return result
        if n.else_ is not None:
            return (yield from self.ev_body(n.else_, L))
        return UNIT

    def ev_ForAll(self, n, env):
        """Property test: run the body for generated values; on failure shrink, then abort with the report."""
        import random
        from . import forall as F
        seed = getattr(self, "forall_seed", None)
        seed = F.DEFAULT_SEED if seed is None else seed
        cases = getattr(self, "forall_cases", None) or F.DEFAULT_CASES
        rng = random.Random(f"{seed}:{n.line}")
        types = [t for _, t in n.binds]
        names = [nm for nm, _ in n.binds]

        def trial(vals):
            L = Env(env)
            for nm, v in zip(names, vals):
                L.bind(nm, v)
            try:
                yield from self.ev(n.body, L)
            except Abort as a:
                return a
            return None

        def shown(vals):
            return ", ".join(f"{nm} = {show(v, self)}" for nm, v in zip(names, vals))
        for k in range(cases):
            size = 2 + (k * 30) // cases
            try:
                vals = []
                for t in types:
                    vals.append((yield from F.gen(self, t, rng, size)))
            except F.NoGen as e:
                raise Abort(f"forall cannot generate {e}", n.line)
            fail = yield from trial(vals)
            if fail is None:
                continue
            first = shown(vals)
            steps, progress = 0, True
            while progress and steps < 500:
                progress = False
                for i, t in enumerate(types):
                    for cand in (yield from F.shrink_list(self, t, vals[i])):
                        trial_vals = vals[:i] + [cand] + vals[i + 1:]
                        f2 = yield from trial(trial_vals)
                        steps += 1
                        if f2 is not None:
                            vals, fail, progress = trial_vals, f2, True
                            break
                    if progress:
                        break
            msg = f"property failed on case {k + 1} of {cases} (seed {seed}): {shown(vals)}: {fail.msg}"
            if shown(vals) != first:
                msg += f" [first failure: {first}]"
            raise Abort(msg, n.line)
        return UNIT

    def ev_WhileE(self, n, env):
        L = Env(env, hidden=True)
        broke = False
        result = None
        while True:
            if n.cond is not None:
                c = yield from self.ev(n.cond, L)
                if not c:
                    break
            if self.heap_limit is not None:
                heap.tick(self)
            I = Env(L)
            I.labels = getattr(n, "label", None)     # `t: for`: `name@t` looks into this loop
            try:
                yield from self.loop_body(n.body, I)
            except ContinueEx as c:
                if c.label is not None and c.label != n.label:
                    raise
                self.carry(I, L, env)
                continue
            except BreakEx as br:
                if br.daemon or (br.label is not None and br.label != n.label):
                    raise
                broke = True
                result = br.value if br.value is not None else UNIT
                break
            self.carry(I, L, env)
        if broke:
            return result
        if n.else_ is not None:
            return (yield from self.ev_body(n.else_, L))
        return UNIT

    def ev_DaemonE(self, n, env):
        L = Env(env, hidden=True)
        while True:
            I = Env(L)
            I.labels = getattr(n, "label", None)     # `t: for`: `name@t` looks into this loop
            try:
                yield from self.loop_body(n.body, I)
            except ContinueEx as c:
                self.carry(I, L, env)
                continue
            except BreakEx as br:
                if br.daemon or br.label is None:
                    return br.value if br.value is not None else UNIT
                raise
            self.carry(I, L, env)
            yield ("tick",)

    def pattern_names(self, p):
        out = set()
        self._pnames(p, out)
        return out

    def _pnames(self, p, out):
        c = p.__class__
        if c is PBind:
            out.add(p.name)
        elif c is PAs:
            out.add(p.name)
            self._pnames(p.pat, out)
        elif c is PTuple:
            for _, q in p.items:
                self._pnames(q, out)
        elif c is PCon:
            for _, q in (p.args or []):
                self._pnames(q, out)
        elif c is PBin:
            out.update(e[1] for e in p.elems if e[0] == "field" and e[1])
        elif c is PStr:
            out.update(x[0] for x in p.parts if not isinstance(x, str) and x[0] != "_")
        elif c is PRest:
            if p.name:
                out.add(p.name)

    def ev_WaitE(self, n, env):
        from .sched import scope_op
        return (yield from scope_op(self, n, env))

    def ev_SelectE(self, n, env):
        from .sched import select_op
        try:
            return (yield from select_op(self, n, env))
        except BreakEx as br:
            if br.label is None and not br.daemon:
                return br.value if br.value is not None else UNIT
            raise

    def ev_SeqE(self, n, env):
        raise Abort("'seq:' is only valid after '|>'", n.line)
        yield

    # ------------------------------------------------------------ for: comprehension
    def ev_ForM(self, n, env):
        if any(l[0] == "and" for l in n.lines):
            return (yield from self.for_ap(n, env))
        r = yield from self.for_m(n, 0, Env(env))
        return UNIT if r is FOR_SKIP else r

    def for_ap(self, n, env):
        """A block with a leading `and`: the first generator and the `and` generators are independent, so they combine with
        `fmap` and `ap`, and the block needs only an Applicative.  The results are gathered in order, then the yield runs on them."""
        lines = n.lines
        if any(l[0] != "and" or l[3] is not None for l in lines[1:]):
            raise Abort("`and` joins independent generators: a block starts with one generator, then only `and` generators", n.line)
        def call(recv, name, args):
            if isinstance(recv, EnumV) and recv.et is RESULT_T:      # a Result: its first error wins, as for `<*>`
                if name == "fmap":
                    return Ok((yield from self.apply(args[0], [recv.vals[0]]))) if recv.case == "Ok" else recv
                if recv.case == "Err":
                    return recv
                if args[0].case == "Err":
                    return args[0]
                return Ok((yield from self.apply(recv.vals[0], [args[0].vals[0]])))
            f = self.find_method_for(recv, name)
            if f is not None:
                return (yield from self.apply_method(f, recv, args))
            return (yield from self.apply(self.prelude.lookup(name), [recv] + args))
        m = yield from self.ev(lines[0][2], env)
        pats = [l[1] for l in lines]
        rest = []
        for l in lines[1:]:
            rest.append((yield from self.ev(l[2], env)))
        def start(I, pos, named, targs=None):
            return ListV([pos[0]], 1)
        acc = yield from call(m, "fmap", [Builtin(start, "<for>")])
        for v in rest:
            def make(xs):
                def add(I, p2, n2, targs=None):
                    return xs.appended(p2[0], len(xs) + 1)
                return Builtin(add, "<for>")
            def keep(I, pos, named, targs=None):
                return make(pos[0])
            g = yield from call(acc, "fmap", [Builtin(keep, "<for>")])
            acc = yield from call(g, "ap", [v])
        def body(I, pos, named, targs=None):
            xs = pos[0]
            env2 = Env(env)
            for pat, x in zip(pats, xs.items):
                b = {}
                if not self.pmatch(pat, x, b, env2):
                    raise Abort("pattern did not match in for:", n.line)
                env2.vars.update(b)
            r = (yield from self.ev_body(n.yield_, env2)) if n.yield_ is not None else UNIT
            return r
        return (yield from call(acc, "fmap", [Builtin(body, "<for>", gen=True)]))

    def for_m(self, n, i, env):
        lines = n.lines
        # find next generator
        while i < len(lines) and lines[i][0] in ("=", "if"):
            kind, pat, ex, el = lines[i]
            if kind == "=":
                v = yield from self.ev(ex, env)
                b = {}
                if not self.pmatch(pat, v, b, env):
                    if el is not None:
                        return (yield from self.ev_body(el, env))
                    raise Abort("pattern did not match in for:", n.line)
                env.vars.update(b)
            else:
                c = yield from self.ev(ex, env)
                if not c:
                    return FOR_SKIP
            i += 1
        if i >= len(lines):
            return (yield from self.ev_body(n.yield_, env))
        kind, pat, ex, el = lines[i]
        m = yield from self.ev(ex, env)
        last = not any(l[0] == "in" for l in lines[i + 1:])
        if isinstance(m, EnumV) and m.et is RESULT_T:
            if m.case == "Err":
                return m
            x = m.vals[0]
            env2 = Env(env)
            b = {}
            if not self.pmatch(pat, x, b, env2):
                if el is not None:
                    return (yield from self.ev_body(el, env2))
                raise Abort("pattern did not match in for:", n.line)
            env2.vars.update(b)
            r = yield from self.for_m(n, i + 1, env2)
            if r is FOR_SKIP:
                raise Abort("an `if` line in `for:` can only skip items of a List", n.line)
            if last:
                return Ok(r)
            return r

        def k(I, args, kw, targs=None):
            x = args[0]
            env2 = Env(env)
            b = {}
            if not self.pmatch(pat, x, b, env2):
                if isinstance(m, (ListV, ArrayV)):
                    return FOR_SKIP                 # over a List, an item the pattern does not fit is skipped
                raise Abort("pattern did not match in for:", n.line)
            env2.vars.update(b)
            r = yield from self.for_m(n, i + 1, env2)
            if r is FOR_SKIP and not isinstance(m, (ListV, ArrayV)):
                raise Abort("an `if` line in `for:` can only skip items of a List", n.line)
            return r
        kb = Builtin(k, "<for>", gen=True)
        if isinstance(m, (ListV, ArrayV)):
            # a List is not a Monad; `for:` over one acts as if each List were wrapped in ListM and the result unwrapped
            out = []
            for x in list(m.items):
                r = yield from k(self, [x], {})
                if r is FOR_SKIP:
                    continue
                if last:
                    out.append(r)
                elif isinstance(r, (ListV, ArrayV)):
                    out.extend(r.items)
            return ListV(out)
        meth = "fmap" if last else "flat_map"
        f = self.find_method_for(m, meth)
        if f is not None:
            return (yield from self.apply_method(f, m, [kb]))
        bf = self.prelude.lookup(meth)
        return (yield from self.apply(bf, [m, kb]))

    # ------------------------------------------------------------ receiver blocks
    def ev_DoRecv(self, n, env):
        recv = yield from self.ev(n.recv, env)
        if n.kind == "do":
            renv = Env(env)
            renv.recv = RecvCell(recv, False)
            renv.vars["self"] = recv
            return (yield from self.ev_body(n.body, renv))
        return (yield from self.update_value(recv, n.body, env))

    def update_value(self, recv, lines, env):
        renv = Env(env)
        renv.recv = RecvCell(recv, False)
        cur = recv
        for ln in lines:
            if ln.nested is not None:
                sub = self.field_get(recv, ln.name)
                nv = yield from self.update_value(sub, ln.nested, renv)
            else:
                nv = yield from self.ev(ln.expr, renv)
            cur = yield from self.field_set(cur, ln.name, nv)
        return cur

    # ------------------------------------------------------------ misc
    def ev_RunE(self, n, env):
        from .sched import run_op
        return (yield from run_op(self, n, env))

    def ev_Ref(self, n, env):
        return self.ev(n.e, env)

    def ev_Move(self, n, env):
        if n.e.__class__ is Name and not n.e.dl:
            scope = env.find_scope(n.e.name)
            if scope is not None:
                v = scope.vars.get(n.e.name)
                if v.__class__ in (DictV, SetV, ArrayV, ListV):
                    # the moved name is dead: drop its reference, so the receiver is the only holder and may update in place
                    scope.vars[n.e.name] = MovedV(n.e.name)
                    return Done(v)
        return self.ev(n.e, env)

    def ev_Deref(self, n, env):
        v = yield from self.ev(n.e, env)
        if hasattr(v, "atom_value"):
            r = v.atom_value
        elif hasattr(v, "snapshot"):
            r = v.snapshot()
        else:
            raise Abort("'@' needs an Atom", n.line)
        if self.strings_limit is not None and isinstance(r, str):
            self.charge_space("s", len(r), n.line)      # a string copied out of an atom lives on the strings stack (GC off)
        return r

    def ev_Lambda(self, n, env):
        return Done(self.make_closure(n, env, None))

    def ev_SqlE(self, n, env):
        from .sqlrt import sql_op
        return (yield from sql_op(self, n, env))


def Byte_(v):
    return INT_CLASSES["Byte"](v)
