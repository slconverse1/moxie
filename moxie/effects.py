"""Effect inference (Spec section 14), first version.

An effect is "parks" (read, write, sleep, select without default, a database
query), "prints", "uses the system" (the clock, random numbers, ...), or "uses a resource"
(creating, closing, cloning, or changing a channel, timer, future, cancel token, or atom).

A function's effects are the union of the effects of the calls in its body.
Recursion is solved by iterating to a fixed point.  A call through a function
parameter takes the effects of the function passed at the call site.  Methods
are resolved by name: a call `x.f()` has the union of the effects of every
function or method named `f` in the program.

Consumers: `pure fn` (and `tailrec` is unaffected), the function given to
`swap` (must be pure), `debug_assert` conditions, and contract conditions
(must be pure).
"""
import re
import os

from .ast import *   # noqa

PARKS, PRINTS = "parks", "prints"
SYSTEM = "uses the system"     # the clock, random numbers, exit, signals, and facts about the host


def _is_decorated_wrapper(d):
    """True for the name a `decorate` line produces: its body is one call to the decorated copy, `name~dec`."""
    body = getattr(d, "body", None)
    if body is None or body.__class__.__name__ != "Block" or len(body.stmts) != 1:
        return False
    c = getattr(body.stmts[0], "e", None)
    return c.__class__.__name__ == "Call" and c.fn.__class__.__name__ == "Name" and c.fn.name.endswith("~dec")
SYSTEM_CALLS = ("to_local", "now", "monotonic", "random", "random_int", "random_bytes", "exit", "signals", "cwd", "home_dir",
                "temp_dir", "hostname", "os_name", "is_terminal", "terminal_size", "raw_terminal", "watch")
BUILTIN = {"println": PRINTS, "print": PRINTS, "eprintln": PRINTS, "eprint": PRINTS,
           "read": PARKS, "write": PARKS, "sleep": PARKS, "retry": PARKS, "race": PARKS, "with_timeout": PARKS, "par_map": PARKS, "par_traverse": PARKS, "par_map_all": PARKS,
           "read_line": PARKS, "read_all": PARKS, "stdin_lines": PARKS,
           "lines": PARKS, "open_file": PARKS, "read_file": PARKS, "write_file": PARKS, "read_bytes": PARKS,
           "write_bytes": PARKS, "list_dir": PARKS, "file_info": PARKS, "path_exists": PARKS, "make_dir": PARKS,
           "remove_file": PARKS, "remove_dir": PARKS, "rename_path": PARKS, "connect": PARKS, "listen": PARKS, "bind_udp": PARKS, "send_to": PARKS, "receive": PARKS, "connect_tls": PARKS, "listen_tls": PARKS, "accept": PARKS,
           "lookup_host": PARKS, "run_command": PARKS, "spawn": PARKS, "wait_child": PARKS, "kill_child": PARKS, "make_fifo": PARKS, "listen_unix": PARKS, "connect_unix": PARKS, "read_key": PARKS, "make_temp_file": PARKS, "make_temp_dir": PARKS, **{n: SYSTEM for n in SYSTEM_CALLS}}
RESOURCE = "uses a resource"     # creating, closing, cloning, or changing a channel, timer, future, cancel token, or atom
RESOURCE_CALLS = ("Chan", "Timer", "after", "Future", "Cancel", "Atom", "clone", "close", "arm", "arm_every", "disarm",
                  "resolve", "reject", "cancel", "swap", "reset", "swap_vals", "reset_vals", "try_swap", "try_swap_vals", "try_reset",
                  "compare_and_set", "set_validator", "unset_validator", "on_change", "off_change", "__atom_store", "__atom_try_store")
BUILTIN.update({n: RESOURCE for n in RESOURCE_CALLS})
EXEMPT = {"dbg", "trace"}


def _lazy_spec(prog, name):
    """The (position, field name, lazy) of each field of the tuple `name`, or of the enum case `name`, declared in `prog`, when it has a
    `lazy` field."""
    for st in getattr(prog, "stmts", None) or []:
        if st.__class__.__name__ == "TupleDecl" and st.name == name and any(getattr(f, "lazy", False) for f in st.fields or []):
            return [(i, f.name, f.lazy) for i, f in enumerate(st.fields)]
        if st.__class__.__name__ == "EnumDecl":
            for c in st.cases or []:
                if c.name == name and any(getattr(f, "lazy", False) for f in c.fields or []):
                    return [(i, f.name, f.lazy) for i, f in enumerate(c.fields)]
    return None


def _last(t):
    p = getattr(t, "path", None)
    return p[-1] if p else None


def _lambdas_in(x):
    """Every lambda or anonymous fn inside `x`, outermost first."""
    out = []
    if isinstance(x, (list, tuple)):
        for y in x:
            out += _lambdas_in(y)
    elif isinstance(x, N):
        if x.__class__ is Lambda:
            out.append(x)
        for f in x._fields:
            out += _lambdas_in(getattr(x, f, None))
    return out


def swap_family(name):
    """`swap`, `swap_vals`, `try_swap` and `try_swap_vals`, also under a copy's name (`swap~1`, made for a call with a pack)."""
    return name is not None and name.split("~")[0] in ("swap", "try_swap", "swap_vals", "try_swap_vals")


def _children(n):
    for f in n._fields:
        v = getattr(n, f, None)
        yield from _flat(v)


def local_names(d):
    """The names a function binds: its parameters and every name assigned in its body (`x = ...`), so that a bare `x` in the body
    is that value, not a builtin of the same name (such as the clock `now`)."""
    out = {p.name for p in (d.params or []) if isinstance(getattr(p, "name", None), str)}
    stack = [d.body] if d.body is not None else []
    while stack:
        n = stack.pop()
        if n.__class__ is Assign:
            stack.append(n.targets)                   # the targets are patterns: `now = ...` binds `now`
        if n.__class__ in (PBind, PAs, PTyped):                # bindings only: a Name is a use, not a binding
            if isinstance(getattr(n, "name", None), str):
                out.add(n.name)
        stack.extend(_children(n))
    return frozenset(out)


def _flat(v):
    if isinstance(v, N):
        yield v
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _flat(x)



def _external_fields(prog):
    """Names of the `by` fields whose storage delegate has a `load` member: external state, kept in a resource outside the tuple."""
    loaders = set()
    for st in prog.stmts:
        if st.__class__ is ImplDecl and st.iface.__class__ is TName and st.iface.path[-1] == "Storage" \
                and st.target.__class__ is TName and any(getattr(m, "name", None) == "load" for m in st.members or []):
            loaders.add(st.target.path[-1])
    out = set()
    for st in prog.stmts:
        if st.__class__ is TupleDecl:
            for f in st.fields or []:
                sd = getattr(f, "storage_delegate", None)
                if sd is not None and sd.__class__ is TName and sd.path[-1] in loaders:
                    out.add(f.name)
    return out

class Summary:
    def __init__(self):
        self.eff = {}            # effect -> (callee, line, root)
        self.param_calls = set()  # indices of parameters the body calls


def find_package(search_dir, parts):
    base = search_dir or "."
    cands = [os.path.join(base, *parts) + ".mxi", os.path.join(base, *parts, parts[-1] + ".mxi")]
    found = next((p for p in cands if os.path.exists(p)), None)
    if found is None:
        from .stdpkg import find_std
        found = find_std(parts)
    return found


class Effects:
    BUILT = BUILTIN

    def __init__(self, prog, search_dir=None, _shared=None):
        self.prog = prog
        self.search_dir = search_dir
        self.label = ""                       # "" for the entry file, else the package key
        self._shared = _shared if _shared is not None else {}       # package key -> analysis of that package
        self.pkgs = {}                        # alias -> analysis of an imported package
        self.imported = {}                    # name brought in by `import p (name)` -> (analysis, name)
        self.import_line = {}
        self.methods = set()                  # names defined in impl blocks, reachable as x.name(...) by UFCS
        self._done = False
        self.defs = {}           # name -> [FnDecl]
        self.sum = {}            # name -> Summary
        self.diags = []
        self.anon = {}
        self.locals = frozenset()
        self.cur_body = None
        self.where = {}
        self.bounds = {}
        self.callbacks = {}          # foreign fn name -> indices of its callback parameters
        self._collect(prog)
        self._collect_methods(prog, False)
        self.by_resource = _external_fields(prog)   # field names whose storage delegate loads from a resource (external state)
        self._imports()

    def _collect_methods(self, n, in_impl):
        if n.__class__ is FnDecl and in_impl and n.name:
            self.methods.add(n.name)
        for ch in _children(n):
            self._collect_methods(ch, in_impl or n.__class__ is ImplDecl)

    def _imports(self):
        """Analyze each imported package once (shared by key), so a call into it can use its function summaries."""
        if self.search_dir is None:
            return
        from .parser import parse_program
        for st in self.prog.stmts:
            if st.__class__ is not ImportDecl:
                continue
            key = ".".join(st.pkg)
            self.import_line.setdefault(key, st.line)
            sub = self._shared.get(key)
            if sub is None:
                try:
                    from .packages import package_files, parse_package
                    found = package_files(self.search_dir, st.pkg)
                    if found is None:
                        continue
                    pp = parse_package(found[0])[1]
                except Exception:
                    continue
                sub = type(self).__new__(type(self))
                self._shared[key] = sub                      # registered first, so an import cycle cannot recurse
                sub.__init__(pp, self.search_dir, self._shared)
                sub.label = key
            if st.names:
                for nm in st.names:
                    orig, bound = import_pair(nm)
                    self.imported[bound] = (sub, orig)
            else:
                self.pkgs[st.alias or st.pkg[-1]] = sub

    def _subs(self):
        seen, out = set(), []
        for s in list(self.pkgs.values()) + [s for s, _n in self.imported.values()]:
            if id(s) not in seen:
                seen.add(id(s))
                out.append(s)
        return out

    def ensure_subs(self):
        for s in self._subs():
            s.ensure()

    def ensure(self):
        if self._done:
            return
        self._done = True
        self.ensure_subs()
        self.compute()

    def compute(self):
        self.summaries()

    def pk(self, f):
        """(analysis, function name) when the callee `f` is a function of an imported package, else None."""
        c = f.__class__
        if c is GenApp:
            return self.pk(f.base)
        if c is Field and f.obj.__class__ is Name and f.obj.name in self.pkgs:
            sub = self.pkgs[f.obj.name]
            return (sub, f.name) if f.name in sub.defs else None
        if c is Name and f.name in self.imported and f.name not in self.defs:
            sub, orig = self.imported[f.name]
            return (sub, orig) if orig in sub.defs else None
        return None

    def pk_methods(self, f):
        """UFCS: `x.name(...)` can reach an impl method of that name in any imported package."""
        if f.__class__ is GenApp:
            return self.pk_methods(f.base)
        if f.__class__ is not Field or (f.obj.__class__ is Name and f.obj.name in self.pkgs):
            return []
        return [(s, f.name) for s in self._subs() if f.name in s.methods]

    def add_pkg(self, sub, nm, args, fnnames, acc, line, is_method, summ=None):
        s = sub.sum.get(nm)
        if not s:
            return
        for eff, (callee, ln, root) in s.eff.items():
            acc.setdefault(eff, (f"{sub.label}.{nm}", line, root))
        ds = sub.defs.get(nm) or []
        for idx in s.param_calls:
            off = idx - (1 if is_method and ds and ds[0].params and getattr(ds[0].params[0], "name", None) == "self" else 0)
            if 0 <= off < len(args):
                self.arg_effects(args[off], fnnames, acc, summ)

    def _collect(self, n, ctx="top"):
        c = n.__class__
        if c is FnDecl and n.name:
            self.defs.setdefault(n.name, []).append(n)
            self.where[id(n)] = ctx
            if n.body is None and self.declared(n) is not None:
                self.bounds[(ctx[1] if isinstance(ctx, tuple) else None, n.name)] = self.declared(n)
        if c is ForeignDecl:
            hnames = {h[0] for h in n.handles or []}

            def hidden(p):
                df = p.default
                if df is not None and df.__class__ is Call and df.fn.__class__ is Name and df.fn.name in ("len", "size_of"):
                    return True
                tn = _last(p.type) if p.type.__class__ is TName else None
                return tn == "UserData" or (p.mod == "ref" and tn in hnames)
            for d in n.fns:
                visible = [p for p in d.params or [] if not hidden(p)]
                idx = [i for i, p in enumerate(visible) if p.type.__class__ is TFn]
                if idx:
                    self.callbacks[d.name] = idx
        if c is IfaceDecl:
            sub = ("iface", n.name)
        elif c is ImplDecl:
            sub = ("impl", _last(n.iface)) if n.iface is not None else "top"
        elif c in (FnDecl, FnGroup, Lambda):
            sub = "top"
        else:
            sub = ctx
        for ch in _children(n):
            self._collect(ch, sub)

    @staticmethod
    def declared(d):
        """The declared effects of `d`: a set, 'some' for impure, or None when nothing is declared."""
        f = d.flags or ()
        if "impure" in f:
            return "some"
        names = set()
        if "parks" in f:
            names.add(PARKS)
        if "prints" in f:
            names.add(PRINTS)
        if names:
            return names
        if "pure" in f:
            return set()
        return None

    # ---------------------------------------------------------------- walking
    def check_lazy_args(self, n, fnnames):
        """The argument of a `lazy` field of a tuple declared in this file runs on the first read of that field, so it must be pure,
        as a `lazy` binding's initializer is."""
        fn = n.fn
        if fn.__class__ is Name:
            if not hasattr(self, "_lazy_fields"):
                self._lazy_fields = {}
                for st in self.prog.stmts:
                    if st.__class__.__name__ == "TupleDecl" and any(getattr(f, "lazy", False) for f in st.fields or []):
                        self._lazy_fields[st.name] = [(i, f.name, f.lazy) for i, f in enumerate(st.fields)]
                    if st.__class__.__name__ == "EnumDecl":
                        for c in st.cases or []:
                            if any(getattr(f, "lazy", False) for f in c.fields or []):
                                self._lazy_fields[c.name] = [(i, f.name, f.lazy) for i, f in enumerate(c.fields)]
            spec = self._lazy_fields.get(fn.name)
            if spec is None and fn.name in self.imported:
                sub, orig = self.imported[fn.name]          # `Box(...)` where `import pkg (Box)` brought the tuple in
                spec = _lazy_spec(sub.prog, orig)
        elif fn.__class__ is Field and fn.obj.__class__ is Name and fn.obj.name in self.pkgs:
            spec = _lazy_spec(self.pkgs[fn.obj.name].prog, fn.name)      # `pkg.Box(...)`
        else:
            return
        if not spec:
            return
        name = fn.name
        i = 0
        for a in n.args:
            if a.mod in ("spread", "comp", "using"):
                continue
            lab = a.label[1] if isinstance(a.label, tuple) else a.label
            if lab is None:
                pos = i
                i += 1
                lazy = any(j == pos and lz for j, _nm, lz in spec)
            else:
                lazy = any(nm == lab and lz for _j, nm, lz in spec)
            if not lazy:
                continue
            sub = {}
            self.walk(a.expr, fnnames, sub, None)
            if sub:
                eff = next(iter(sub))
                self.diags.append((getattr(a, "line", None) or getattr(n, "line", 0),
                                   f"the argument of the lazy field of `{name}` must be pure, because it runs on the first read of the field, whenever that is, but it {eff} (calls '{sub[eff][2]}')"))

    def callee_name(self, f):
        c = f.__class__
        if c is Name:
            return f.name, False
        if c is Field:
            return f.name, True
        if c is GenApp:
            nm, m = self.callee_name(f.base)
            return nm, m
        return None, False

    def arg_effects(self, e, fnnames, acc, summ=None):
        """Effects of running the function value `e` (a lambda, a function name, or a partial call). A parameter of the function
        being summarised (`summ`) that is passed on is a call the summary must answer for: its caller's argument runs."""
        c = e.__class__
        if c is Name and summ is not None and fnnames is not None and e.name in fnnames:
            summ.param_calls.add(fnnames.index(e.name))
            return
        if c is Lambda:
            self.walk(e.body, fnnames, acc, None)
        elif c is Name and e.name in self.anon and e.name not in self.defs:
            self.walk(self.anon[e.name].body, fnnames, acc, None)
        elif c is Name and e.name in getattr(self, "locals", ()) and e.name not in self.defs:
            pass                                    # a local value (a parameter or a name the function binds), not a builtin function
        elif c is Name:
            if e.name in self.imported and e.name not in self.defs:
                sub, orig = self.imported[e.name]
                self.add_pkg(sub, orig, [], fnnames, acc, 0, False)
            else:
                self.add_named(e.name, 0, acc, fnnames=None)
        else:
            self.walk(e, fnnames, acc, None)

    def _value_sources(self, name):
        """The expressions a function-valued name is bound to: every `name = E` in the body being checked and at top level.
        None when the name has a binding this check cannot follow (a pattern, a parameter of a lambda)."""
        out = []
        roots = [self.prog.stmts] + ([self.cur_body] if getattr(self, "cur_body", None) is not None else [])
        stack = [r for r in roots]
        found = False
        while stack:
            n = stack.pop()
            if isinstance(n, (list, tuple)):
                stack.extend(n)
                continue
            if not isinstance(n, N):
                continue
            if n.__class__ is Assign and n.targets.__class__ is PBind and n.targets.name == name:
                out.append(n.value)
                found = True
                stack.append(n.value)                # the value may hold more bindings; the target itself is not one
                continue
            if n.__class__ in (PBind, PAs, PTyped) and getattr(n, "name", None) == name:
                return None                          # bound by a pattern or a parameter: its value is not known here
            stack.extend(_children(n))
        return out if found else None

    def _value_sources_cached(self, name):
        cache = self.__dict__.setdefault("_src_cache", {})
        key = (name, id(getattr(self, "cur_body", None)))
        if key not in cache:
            cache[key] = self._value_sources(name)
        return cache[key]

    def add_value(self, name, line, acc):
        """A call to a name that holds a function value (`h = make()`, `g = lib.make()`) runs the function it is bound to. The
        functions a value can come from are the anonymous fns inside the function that made it; a value of unknown origin is
        assumed to be any anonymous fn of the program (sound, if coarse)."""
        guard = getattr(self, "_valuing", None)
        if guard is None:
            guard = self._valuing = set()
        if name in guard:
            return
        guard.add(name)
        try:
            srcs = self._value_sources_cached(name)
            if srcs is None:
                self._add_all_lambdas(line, acc)
                return
            for e in srcs:
                self._add_source(e, line, acc)
        finally:
            guard.discard(name)

    def _add_source(self, e, line, acc):
        c = e.__class__
        if c is Lambda:
            self.walk(e.body, None, acc, None)
        elif c is Name:
            if e.name in self.defs:
                self.add_named(e.name, line, acc)
            elif e.name in self.imported:
                sub, orig = self.imported[e.name]
                self.add_pkg(sub, orig, [], None, acc, line, False)
            else:
                self.arg_effects(e, None, acc)
        elif c is Call:
            target = self.pk(e.fn)
            if target is not None:
                sub, nm = target
                self._add_body_lambdas(sub, nm, line, acc)
            else:
                name, _m = self.callee_name(e.fn)
                if name is not None and name in self.defs:
                    self._add_body_lambdas(self, name, line, acc)
                else:
                    self._add_all_lambdas(line, acc)
                    return
            for a in e.args or []:                   # a function passed in may be the one returned
                if a.expr is not None and a.expr.__class__ in (Lambda, Name):
                    self.arg_effects(a.expr, None, acc)
        else:
            self._add_all_lambdas(line, acc)

    def _add_body_lambdas(self, owner, nm, line, acc):
        """The effects of the anonymous fns inside function `nm` of analysis `owner` (computed once per function)."""
        cache = self.__dict__.setdefault("_body_lam", {})
        key = (id(owner), nm)
        if key not in cache:
            cache[key] = {}                          # set first: a lambda that calls back into this function must not recurse
            cache[key] = self._body_lambda_effects(owner, nm)
        for eff, w in cache[key].items():
            acc.setdefault(eff, (nm, line, w[2]))

    def _body_lambda_effects(self, owner, nm):
        out = {}
        for decl in owner.defs.get(nm) or []:
            if decl.__class__ is FnDecl and decl.body is not None:
                for lam in _lambdas_in(decl.body):
                    sub_acc = {}
                    saved = (owner.anon, getattr(owner, "locals", frozenset()))
                    owner.anon, owner.locals = {}, local_names(decl)
                    try:
                        owner.walk(lam.body, None, sub_acc, None)
                    finally:
                        owner.anon, owner.locals = saved
                    for eff, w in sub_acc.items():
                        out.setdefault(eff, (nm, 0, w[2]))
        return out

    def _add_all_lambdas(self, line, acc):
        """The effects of every anonymous fn of the program, computed once (the same for every unknown value)."""
        if getattr(self, "_all_lam", None) is None:
            self._all_lam = {}                       # set first: a lambda that calls an unknown value must not recurse
            for lam in _lambdas_in(self.prog.stmts):
                sub_acc = {}
                saved = (self.anon, self.locals)
                self.anon, self.locals = {}, frozenset()
                try:
                    self.walk(lam.body, None, sub_acc, None)
                finally:
                    self.anon, self.locals = saved
                for eff, w in sub_acc.items():
                    self._all_lam.setdefault(eff, ("a function value", 0, w[2]))
        for eff, w in self._all_lam.items():
            acc.setdefault(eff, (w[0], line, w[2]))

    def _is_top_value(self, name):
        if not hasattr(self, "_top_names"):
            self._top_names = {st.targets.name for st in self.prog.stmts
                               if st.__class__ is Assign and st.targets.__class__ is PBind}
        return name in self._top_names

    def add_decorated(self, dec_name, line, acc):
        """A call to a decorated function's wrapper value (`name~dec`) costs its body and each decorator's effects."""
        raw = (self.defs.get(dec_name[:-4] + "~raw") or [None])[0]
        if raw is None:
            return
        self.add_named(raw.name, line, acc)
        todo = list(getattr(raw, "decorators", None) or [])
        while todo:
            d = todo.pop()
            if d.__class__ is Call:
                todo.append(d.fn)                             # a factory: its inner function is what runs on each call
                for a in d.args or []:                        # a function passed to the factory runs inside the decorator
                    if getattr(a, "expr", None).__class__ is Name:
                        self.add_named(a.expr.name, line, acc)
            elif d.__class__ is Name:
                for decl in self.defs.get(d.name, []):       # the function it returns is an anonymous fn inside its body
                    if decl.__class__ is FnDecl and decl.body is not None:
                        for lam in _lambdas_in(decl.body):
                            self.walk(lam.body, None, acc, None)

    def add_named(self, name, line, acc, fnnames=None):
        if name in self.defs:
            s = self.sum.get(name)
            if s:
                for eff, (callee, ln, root) in s.eff.items():
                    acc.setdefault(eff, (name, line, root))
        elif name in self.BUILT:
            acc.setdefault(self.BUILT[name], (name, line, name))

    def handle_call(self, call, extra, fnnames, acc, summ):
        fn = call.fn
        name, is_method = self.callee_name(fn)
        args = [a.expr for a in call.args if a.expr is not None]
        if extra is not None:
            if any(a.__class__ is Slot for a in args):
                args = [extra if a.__class__ is Slot else a for a in args]
            else:
                args = [extra] + args
        line = getattr(call, "line", 0)
        definite = self.pk(fn)
        if definite is not None:
            self.add_pkg(definite[0], definite[1], args, fnnames, acc, line, is_method, summ)
        elif name is None:
            self.walk(fn, fnnames, acc, summ)
        elif not is_method and fnnames is not None and name in fnnames:
            if summ is not None:
                summ.param_calls.add(fnnames.index(name))
        elif not is_method and name in self.anon and name not in self.defs:
            self.walk(self.anon[name].body, fnnames, acc, summ)
        elif name in EXEMPT and name not in self.defs:
            pass
        elif name is not None and name.endswith("~dec") and (name not in self.defs or self.defs.get(name[:-4] + "~raw")):
            self.add_decorated(name, line, acc)     # a generic decorated fn's copy is a FnDecl, so it is costed the same way
        elif name in self.defs:
            self.add_named(name, line, acc)
            for d in self.defs[name]:
                s = self.sum.get(name)
                if s:
                    for idx in s.param_calls:
                        off = idx - (1 if is_method and d.params and getattr(d.params[0], "name", None) == "self" else 0)
                        if 0 <= off < len(args):
                            self.arg_effects(args[off], fnnames, acc, summ)
                    break
        elif not is_method and name not in self.BUILT and name not in self.defs and name not in self.imported \
                and (name in self.locals or self._is_top_value(name)):
            self.add_value(name, line, acc)            # a function value bound to a name: run what it may be
        elif name in self.BUILT:
            if not (name == "read" and fn.__class__ is GenApp):     # read[T](text) parses, it does not park
                acc.setdefault(self.BUILT[name], (name, line, name))
        else:
            # any other builtin: a function passed to it is assumed to be called
            for a in args:
                if a.__class__ is Lambda or (a.__class__ is Name and (a.name in self.defs or a.name in self.BUILT or a.name in self.anon)):
                    self.arg_effects(a, fnnames, acc)
        for sub, nm in self.pk_methods(fn):
            self.add_pkg(sub, nm, args, fnnames, acc, line, True)
        if name in self.callbacks and not is_method:
            for i in self.callbacks[name]:
                if i < len(args):
                    sub = {}
                    self.arg_effects(args[i], fnnames, sub)
                    if PARKS in sub:
                        self.diags.append((line, f"the callback given to '{name}' may park (it calls '{sub[PARKS][2]}'); "
                                                 "a callback that C calls must not park"))
                    for eff, w in sub.items():
                        acc.setdefault(eff, w)
        if name == "Atom" and name not in self.defs:
            for a_ in call.args:
                if getattr(a_, "label", None) == "valid" and a_.expr is not None:
                    sub = {}
                    self.arg_effects(a_.expr, fnnames, sub)
                    if PARKS in sub:
                        self.diags.append((line, f"an Atom's valid check may park (it calls '{sub[PARKS][2]}'); a valid check must not park"))
        if swap_family(name) and name.split("~")[0] not in self.defs and len(args) >= 2:
            name = name.split("~")[0]          # the copy made for a pack call is named `swap~1`; say `swap`
            sub = {}
            self.arg_effects(args[1], fnnames, sub)
            if PARKS in sub:
                c_, ln_, root = sub[PARKS]
                self.diags.append((line, f"the function given to {name} may park (it calls '{root}'); {name}'s function must not park"))
            elif sub:
                # swap's function must be pure: it runs once per call, and it may not print, use the system, or touch a resource
                eff = next(iter(sub))
                self.diags.append((line, f"the function given to {name} {eff} (calls '{sub[eff][2]}'); {name}'s function must be pure"))
        if name == "debug_assert" and name not in self.defs and args:
            sub = {}
            self.walk(args[0], fnnames, sub, None)
            if sub:
                eff = next(iter(sub))
                self.diags.append((line, f"a debug_assert condition must be pure, but it {eff} (calls '{sub[eff][2]}')"))
        # evaluate the callee expression and the arguments themselves
        if fn.__class__ not in (Name,):
            for c in _children(fn):
                self.walk(c, fnnames, acc, summ)
        for a in call.args:
            self.walk(a.expr, fnnames, acc, summ)

    def walk(self, n, fnnames, acc, summ):
        if n is None:
            return
        c = n.__class__
        if c is Lambda or c is FnDecl or c is FnGroup:
            return
        if c is Call:
            self.check_lazy_args(n, fnnames)
            self.handle_call(n, None, fnnames, acc, summ)
            if n.trailing is not None:
                self.walk(n.trailing, fnnames, acc, summ)
            return
        if c is Pipe:
            self.walk(n.l, fnnames, acc, summ)
            st = n.stage
            if st.__class__ is Call:
                self.handle_call(st, n.l, fnnames, acc, summ)
            elif st.__class__ is Lambda:
                self.walk(st.body, fnnames, acc, summ)
            elif st.__class__ is Name:
                fake = Call(st, [], None, line=getattr(n, "line", 0))
                self.handle_call(fake, n.l, fnnames, acc, summ)
            else:
                self.walk(st, fnnames, acc, summ)
            return
        if c is Assign and n.targets.__class__ is PBind and n.value.__class__ is Lambda \
                and getattr(n.value, "fiber", False) and not getattr(n.value, "partial", False):
            self.anon[n.targets.name] = n.value      # `f = fn (...)`: calling `f` runs its body's effects
        if c is Assign and getattr(n, "lazy", None):
            sub = {}
            self.walk(n.value, fnnames, sub, None)
            if sub:
                eff = next(iter(sub))
                self.diags.append((getattr(n, "line", 0), f"the initializer of a `lazy` binding must be pure, because it runs on the first read, whenever that is, but it {eff} (calls '{sub[eff][2]}')"))
        if c is Deref:
            acc.setdefault(RESOURCE, ("@", getattr(n, "line", 0), "@"))
        if c is Field and n.name in self.by_resource:       # a field of external state reads or writes its resource
            acc.setdefault(RESOURCE, (n.name, getattr(n, "line", 0), n.name))
        if c is SqlE:
            acc.setdefault(PARKS, ("query", getattr(n, "line", 0), "query"))
        if c is WaitE:
            acc.setdefault(PARKS, ("wait", getattr(n, "line", 0), "wait"))
        if c is SelectE:
            if not any(getattr(a, "kind", None) == "default" for a in n.arms or []):
                acc.setdefault(PARKS, ("select", getattr(n, "line", 0), "select"))
        for ch in _children(n):
            self.walk(ch, fnnames, acc, summ)

    def run_def(self, d, summ):
        fnnames = [getattr(p, "name", None) for p in (d.params or [])]
        acc = {}
        self.anon = {}
        saved, self.locals = getattr(self, "locals", frozenset()), local_names(d)
        saved_body, self.cur_body = getattr(self, "cur_body", None), d.body
        try:
            if d.body is not None:
                self.walk(d.body, fnnames, acc, summ)
            if d.guard is not None:
                self.walk(d.guard, fnnames, acc, summ)
        finally:
            self.locals = saved
            self.cur_body = saved_body
        return acc

    # ---------------------------------------------------------------- solving
    def solve(self):
        self.ensure_subs()
        self.summaries()
        return self.finish()

    def summaries(self):
        for name in self.defs:
            self.sum[name] = Summary()
        for name, ds in self.defs.items():
            for d in ds:
                dec = self.declared(d) if d.body is None else None
                if dec:
                    for eff in (dec if dec != "some" else (PARKS, PRINTS)):
                        self.sum[name].eff.setdefault(eff, (name, d.line, name))
        changed = True
        rounds = 0
        while changed and rounds < 50:
            changed = False
            rounds += 1
            for name, ds in self.defs.items():
                s = self.sum[name]
                for d in ds:
                    before = (len(s.eff), len(s.param_calls))
                    acc = self.run_def(d, s)
                    ctx = self.where.get(id(d))
                    bounded = d.body is not None and (ctx[1] if isinstance(ctx, tuple) else None, name) in self.bounds
                    for eff, w in acc.items():
                        if not bounded:          # a declared interface member stands for all its impls
                            s.eff.setdefault(eff, w)
                    if (len(s.eff), len(s.param_calls)) != before:
                        changed = True

    def finish(self):
        self.diags = []          # discard diagnostics from the iteration rounds
        for name, ds in self.defs.items():
            for d in ds:
                self.check_def(d)
        self.check_contracts()
        self.check_value_storage(self.prog)
        # the consumer checks inside bodies were produced during the walk; do one clean pass
        for name, ds in self.defs.items():
            for d in ds:
                self.run_def(d, Summary())
        self.run_top()
        self.lamnames = set()
        self.collect_lamnames(self.prog)
        self.swap_lams = set()
        self.mark_swap_lambdas(self.prog)
        self.check_lambdas(self.prog)
        return self.diags

    def mark_swap_lambdas(self, n):
        """The lambdas given as the update function of swap and its variants: the swap check reports them, with its own message."""
        if n is None:
            return
        if n.__class__ is Call and n.fn.__class__ is Name and swap_family(n.fn.name) and len(n.args) >= 2 \
                and n.fn.name.split("~")[0] not in self.defs and getattr(n.args[1], "expr", None).__class__ is Lambda:
            self.swap_lams.add(id(n.args[1].expr))
        for c in _children(n):
            self.mark_swap_lambdas(c)

    @staticmethod
    def _plain(lam):
        return lam.__class__ is Lambda and not getattr(lam, "partial", False) and not getattr(lam, "fiber", False)

    def collect_lamnames(self, n):
        if n is None:
            return
        if n.__class__ is Assign and self._plain(n.value) and n.targets.__class__ is PBind:
            self.lamnames.add(n.targets.name)
            if self._mentions(n.value.body, n.targets.name):
                self.diags.append((n.line, f"a lambda cannot call itself: '{n.targets.name}' is not bound until its body is "
                                           "compiled; declare it with fn if it needs recursion"))
        for ch in _children(n):
            self.collect_lamnames(ch)

    def _mentions(self, n, name):
        if n.__class__ is Name:
            return n.name == name
        return any(self._mentions(c, name) for c in _children(n)) if n is not None else False

    def check_lambdas(self, n, in_test=False):
        """A lambda is pure: it may not print, park, or otherwise have an effect (a partial call
        takes its callee's effects, and an inline fiber is a function of its own)."""
        if n is None:
            return
        if n.__class__ is Lambda and not getattr(n, "partial", False) and not getattr(n, "fiber", False) and getattr(n, "free", False) is not True \
                and id(n) not in self.swap_lams:
            acc = {}
            self.walk(n.body, None, acc, None)
            for eff, (callee, ln, root) in acc.items():
                hint = ("write `eval impure` to allow effects in the steps of this block, " if getattr(n, "free", False) == "eval" else "")
                self.diags.append((ln or n.line, f"a lambda must be pure, but it {eff} (calls '{root}'); "
                                                 + hint + "write an anonymous fn (`f = fn (params) Ret`, body indented below) for a function that may have effects, or declare a function with fn"))
        if n.__class__ is RunE and n.target.__class__ is Call and n.target.fn.__class__ is Name \
                and n.target.fn.name in self.lamnames and n.target.fn.name not in self.defs:
            self.diags.append((n.line, f"'{n.target.fn.name}' is bound to a lambda and cannot be run; "
                                       "declare it with fn (fiber limits attach to declarations)"))
        if n.__class__ is ForAll:
            if not in_test:
                self.diags.append((n.line, "forall belongs inside a test block"))
            acc = {}
            self.walk(n.body, [nm for nm, _ in n.binds], acc, None)
            for eff, (callee, ln, root) in acc.items():
                self.diags.append((ln or n.line, f"the body of forall must be pure, but it {eff} (calls '{root}')"))
        inside = in_test or n.__class__ is TestDecl
        for ch in _children(n):
            self.check_lambdas(ch, inside)

    def run_top(self):
        acc = {}
        self.anon = {}
        for st in self.prog.stmts:
            if st.__class__ not in (FnDecl, FnGroup, TupleDecl, EnumDecl, IfaceDecl, ImplDecl, AliasDecl):
                self.walk(st, None, acc, None)

    def check_def(self, d):
        dec = self.declared(d)
        f = d.flags or ()
        if ("pure" in f) and (("parks" in f) or ("prints" in f) or ("impure" in f)):
            other = " and ".join(x for x in ("prints", "parks", "impure") if x in f)
            self.diags.append((d.line, f"'{d.name}' is declared pure, so it can't also be declared {other}"))
            return
        if d.body is None:
            return
        acc = self.run_def(d, Summary())
        if dec is not None:
            if dec == "some":
                if not acc and not getattr(d, "decorators", None):     # a decorated body's effects come from its decorators too
                    self.diags.append((d.line, f"fn '{d.name}' is declared impure but has no effect"))
            else:
                for eff, (callee, ln, root) in acc.items():
                    if eff not in dec:
                        who = "pure " if not dec else ""
                        if eff in (SYSTEM, RESOURCE) and dec:
                            self.diags.append((ln or d.line, f"fn '{d.name}' {eff} (calls '{root}'), so it must be declared impure"))
                            continue
                        if not dec and eff in ("prints", SYSTEM) and _is_decorated_wrapper(d):
                            self.diags.append((ln or d.line, f"pure fn '{d.name}' {eff} (calls '{root}'): a timing or printing version can't wrap a pure function, so use a decorator that does no timing or printing"))
                            continue
                        self.diags.append((ln or d.line, f"{who}fn '{d.name}' {eff} (calls '{root}'), but it is not declared {eff}"
                                           if dec else (f"the `get` of the lazy property `{d.name[6:]}` must be pure, because it runs on the first read, whenever that is, but it {eff} (calls '{root}')"
                                                        if d.role in ("getter", "static_getter") else f"pure fn '{d.name}' {eff} (calls '{root}')")))
                for eff in dec:
                    if eff not in acc and not getattr(d, "decorators", None):     # a decorated body's effects come from its decorators
                        self.diags.append((d.line, f"fn '{d.name}' is declared {eff} but never does"))
        ctx = self.where.get(id(d))
        key = (ctx[1] if isinstance(ctx, tuple) else None, d.name)
        if key in self.bounds and ctx != "top" or (ctx == "top" and (None, d.name) in self.bounds):
            bound = self.bounds.get(key)
            allowed = {PARKS, PRINTS, SYSTEM, RESOURCE} if bound == "some" else (bound or set())
            for eff, (callee, ln, root) in acc.items():
                if eff not in allowed:
                    self.diags.append((ln or d.line, f"'{d.name}' {eff} (calls '{root}'), which its declaration does not allow"))

    def check_value_storage(self, n):
        """`encode` and `decode` of a value storage delegate (`impl Storage[T, R] for Cell[K]`) must not use a resource such as
        an atom: the value lives in the field, so a change made there would be invisible to it. Static storage delegates may."""
        if n is None:
            return
        if n.__class__ is ImplDecl and n.iface.__class__ is TName and n.iface.path == ["Storage"] \
                and n.target.__class__ is TName and n.target.groups:
            for m in n.members or []:
                if m.__class__ is FnDecl and m.name in ("encode", "decode") and m.body is not None:
                    acc = self.run_def(m, Summary())
                    for eff, (callee, ln, root) in acc.items():
                        if eff == RESOURCE:
                            self.diags.append((ln or m.line, f"`{m.name}` of a value storage delegate {eff} (calls '{root}'): "
                                               f"its value is kept in the field, so it must not touch a resource; "
                                               f"use a static storage delegate with `load` and `save` for external state"))
            return
        for ch in _children(n):
            self.check_value_storage(ch)

    def check_contracts(self):
        for ds in self.defs.values():
            for d in ds:
                for kw, expr, ln, text in (getattr(d, "contracts", None) or []):
                    acc = {}
                    self.walk(expr, [getattr(p, "name", None) for p in (d.params or [])], acc, None)
                    for eff, (callee, l2, root) in acc.items():
                        self.diags.append((ln, f"the condition of {kw} must be pure, but it {eff} (calls '{root}')"))


# ---------------------------------------------------------------- permissions needed (Spec 19d)
NEEDS = {"signals": "platform:signals", "open_file": "fs", "read_file": "fs", "write_file": "fs", "connect": "net", "listen": "net", "bind_udp": "net", "send_to": "net", "connect_tls": "net", "listen_tls": "net",
         "list_dir": "fs", "file_info": "fs", "path_exists": "fs", "make_dir": "fs", "remove_file": "fs",
         "remove_dir": "fs", "rename_path": "fs", "lookup_host": "net", "run_command": "process", "spawn": "process", "watch": "fs", "make_fifo": "fs", "listen_unix": "fs", "connect_unix": "fs", "raw_terminal": "stdin", "make_temp_file": "fs", "make_temp_dir": "fs", "read_line": "stdin", "read_all": "stdin", "stdin_lines": "stdin"}


class Needs(Effects):
    """Which permission kinds the program can reach from its top-level code: fs, net, stdin, env, ffi:LIB.
    The same walk as effects, with permissions in place of parks/prints.  Reading from a given stream
    or file (`lines`, `read_line(io)`) is not a need of its own: the stream was opened with one."""
    BUILT = NEEDS

    def __init__(self, prog, search_dir=None, _shared=None):
        self.foreign = []
        super().__init__(prog, search_dir, _shared)
        self._foreign(prog)

    def _foreign(self, n):
        if n.__class__ is ForeignDecl:
            self.foreign.append((n.lib, [d.name for d in n.fns]))
        for ch in _children(n):
            self._foreign(ch)

    def walk(self, n, fnnames, acc, summ):
        if n.__class__ is Name and n.name == "env" and "env" not in (fnnames or []):
            acc.setdefault("env", ("env", getattr(n, "line", 0), "env"))
        super().walk(n, fnnames, acc, summ)

    def handle_call(self, call, extra, fnnames, acc, summ):
        name, is_method = self.callee_name(call.fn)
        if name in ("read_line", "read_all", "read_bytes", "lines") and not is_method and name not in self.defs:
            args = [a.expr for a in call.args if a.expr is not None]
            if extra is None and (not args or (args[0].__class__ is Name and args[0].name == "stdin")):
                acc.setdefault("stdin", (name, getattr(call, "line", 0), name))
            for a in call.args:
                self.walk(a.expr, fnnames, acc, summ)
            return                       # a read from a file or socket was permitted when it was opened
        super().handle_call(call, extra, fnnames, acc, summ)

    def summaries(self):
        for name in self.defs:
            self.sum[name] = Summary()
        for lib, names in self.foreign:
            for nm in names:
                self.sum[nm].eff.setdefault("ffi:" + lib, (nm, 0, nm))
        for _ in range(50):
            changed = False
            for name, ds in self.defs.items():
                s = self.sum[name]
                for d in ds:
                    before = (len(s.eff), len(s.param_calls))
                    for eff, w in self.run_def(d, s).items():
                        s.eff.setdefault(eff, w)
                    if (len(s.eff), len(s.param_calls)) != before:
                        changed = True
            if not changed:
                break

    def top_acc(self):
        acc = {}
        for st in self.prog.stmts:
            if st.__class__ not in (FnDecl, FnGroup, TupleDecl, EnumDecl, IfaceDecl, ImplDecl, AliasDecl):
                self.walk(st, None, acc, None)
        return acc

    def compute(self):
        self.summaries()
        self.top = self.top_acc()

    def solve(self):
        self.ensure_subs()
        self.summaries()
        acc = self.top_acc()
        for key, sub in self._shared.items():          # a package runs its top level when it is imported
            sub.ensure()
            for kind, w in sub.top.items():
                acc.setdefault(kind, (key, self.import_line.get(key, 1), w[2]))
        return acc


def permission_needs(prog, search_dir=None):
    """{kind: (line, name)} for what the program's top-level code can reach."""
    acc = Needs(prog, search_dir).solve()
    effect_kinds = (PARKS, PRINTS, SYSTEM, RESOURCE)      # the walk also notes these effects; they are not permissions
    return {k: (w[1], w[2]) for k, w in acc.items() if k not in effect_kinds and not k.startswith("uses ")}


_MANGLED = re.compile(r"([`'])([A-Za-z_]\w*)<([^'`]*)>\1")


def shown_mangled(msg):
    """An overload's internal name (`collide<Ball, Ball>`) as the program writes it (`collide(Ball, Ball)`), in a quoted name."""
    return _MANGLED.sub(lambda m: f"{m.group(1)}{m.group(2)}({m.group(3)}){m.group(1)}", msg)


def check_effects(prog, search_dir=None):
    """Return [(line, message)] for effect violations."""
    seen, out = set(), []
    for line, msg in Effects(prog, search_dir).solve():
        msg = shown_mangled(msg)
        if (line, msg) not in seen:
            seen.add((line, msg))
            out.append((line, msg))
    return out
