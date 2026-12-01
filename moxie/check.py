"""Core static checks: a conservative pass over the AST (no execution).

Reports, never guessing: mismatched types, undefined names, wrong argument counts,
`ref` mismatches, non-exhaustive `when`, use-after-move, and bounded-integer misuse.
Anything the checker cannot type is "unknown" and never produces an error.
"""
import copy
import itertools
import os
import re
from .ast import *   # noqa
from .pexpr import MUT_RE
from .values import UTAGS
from . import tys
from . import rxtype, units

BASIC_TYPE_NAMES = {"Int", "Float", "Double", "Decimal", "Bool", "String", "Char", "Unit", "List", "Array", "Dict", "Set", "Option", "Result", "Duration"}
INTS = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64", "BigInt"}
RES_TYPES = {"ChanR", "ChanW", "Timer", "Connection", "Io", "Listener", "Udp", "Child", "Terminal", "Wire"}
RES_MAKERS = {"Chan", "Timer", "clone", "open_file", "connect", "listen", "accept", "connect_tls", "listen_tls", "bind_udp", "signals", "spawn", "raw_terminal", "watch", "connect_unix", "listen_unix"}
EXTRA_NAMES = {"Ok", "Err", "self", "Self", "args", "env", "Int", "Int8", "Int16", "Int32", "Int64",
               "UInt8", "UInt16", "UInt32", "UInt64", "BigInt", "Double", "Float", "String", "Bool",
               "Char", "Unit", "Decimal", "Keyword", "Duration", "Error", "Atom", "Cancel", "Secret", "ChanR", "ChanW",
               "Locale", "Connection", "true", "false", "UserData", "Events", "stdin", "stdout", "stderr", "ReadOnly", "Create", "Append", "ReadWrite", "FileMode", "Io", "Listener", "Ptr", "size_of", "Handler", "bin_build"}


INT_NAMES = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt", "UInt8", "UInt16", "UInt32", "UInt64", "Byte", "BigInt"}
FLOAT_NAMES = {"Float", "Double", "LongDouble"}
NUM_NAMES = INT_NAMES | FLOAT_NAMES | {"Decimal"}
SCALAR_NAMES = NUM_NAMES | {"String", "Char", "Bool"}
VALUE_IFACES = {"Equatable", "Ordered", "Hashable", "Show", "Read", "Addable", "Numeric"}
BUILTIN_IMPLS = {
    "Equatable": SCALAR_NAMES,
    "Ordered": NUM_NAMES | {"String", "Char"},
    "Hashable": INT_NAMES | {"Decimal", "Double", "Float", "String", "Char", "Bool"},
    "Show": SCALAR_NAMES,
    "Read": SCALAR_NAMES,
    "Addable": NUM_NAMES | {"String"},
    "Numeric": NUM_NAMES,
}
DERIV_IFACE = {"eq": "Equatable", "ord": "Ordered", "show": "Show", "read": "Read", "hash": "Hashable"}


def _tn(x):
    if isinstance(x, str):
        return x
    path = getattr(x, "path", None)
    return path[-1] if path else None


NOCONST = object()
NOANY = object()
CT = [None]            # the compile-time evaluator of the program being checked (cteval.CtEval)


def names_of(e):
    out, stack = set(), [e]
    while stack:
        x = stack.pop()
        if x.__class__ is Name:
            out.add(x.name)
        for f in getattr(x, "_fields", ()):
            v = getattr(x, f, None)
            if isinstance(v, N):
                stack.append(v)
            elif isinstance(v, (list, tuple)):
                stack.extend(y for y in v if isinstance(y, N))
    return out


def break_value_names(body):
    """The names a loop body hands out in `break(value)`: state carried through the iterations and given back that way."""
    from .tally import names_in
    out = set()

    def walk(x):
        if x.__class__ in (list, tuple):
            for y in x:
                walk(y)
            return
        if not isinstance(x, N) or x.__class__ in (Lambda, FnDecl):
            return
        if x.__class__ is Break and x.e is not None:
            out.update(names_in(x.e))
        for f in x._fields:
            walk(getattr(x, f, None))
    walk(body)
    return out


def breaks_with_value(body, label):
    """The first `break(value)` that leaves the loop whose body is `body` (and whose label is `label`, or None), or None.
    An unlabeled break belongs to the nearest loop, `do` or `select`, and a function or lambda is a boundary."""
    found = []

    def walk(x, depth):
        if found:
            return
        if x.__class__ in (list, tuple):
            for y in x:
                walk(y, depth)
            return
        if not isinstance(x, N) or x.__class__ in (Lambda, FnDecl):
            return
        if x.__class__ is Break and x.e is not None and not x.daemon:
            if (x.label is None and depth == 0) or (x.label is not None and x.label == label):
                found.append(x)
                return
        d = depth + 1 if x.__class__ in (ForE, WhileE, DoE, SelectE, DaemonE) else depth
        for f in x._fields:
            walk(getattr(x, f, None), d)
    walk(body, 0)
    return found[0] if found else None


def show_const(v):
    return ("\"%s\"" % v) if isinstance(v, str) else (("true" if v else "false") if isinstance(v, bool) else str(v))


FOLD = {"abs", "min", "max", "clamp", "pow", "len", "floor", "ceil", "sqrt"}
USER_NAMES = [None]    # the program's own functions (Checker.fns): a name the program defines is never folded as the built-in


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def fold_builtin(name, vals):
    """The value of a pure built-in on constant arguments, only where the answer is certain (same number kind, no overflow); else NOCONST."""
    import math
    n = len(vals)
    if name == "abs" and n == 1 and _num(vals[0]):
        return abs(vals[0])
    if name in ("min", "max") and n == 2 and all(_num(v) for v in vals) and type(vals[0]) is type(vals[1]):
        return (min if name == "min" else max)(vals)
    if name == "clamp" and n == 3 and all(_num(v) for v in vals) and len({type(v) for v in vals}) == 1 and vals[1] <= vals[2]:
        return max(vals[1], min(vals[0], vals[2]))
    if name == "pow" and n == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in vals) and 0 <= vals[1] <= 64:
        r = vals[0] ** vals[1]
        return r if -2**63 <= r < 2**63 else NOCONST
    if name == "len" and n == 1 and isinstance(vals[0], str):
        return len(vals[0])
    if name in ("floor", "ceil") and n == 1 and isinstance(vals[0], float) and math.isfinite(vals[0]):
        return int(math.floor(vals[0]) if name == "floor" else math.ceil(vals[0]))
    if name == "sqrt" and n == 1 and _num(vals[0]) and vals[0] >= 0:
        return math.sqrt(vals[0]) if isinstance(vals[0], float) else NOCONST
    return NOCONST


def const_eval(e, env):
    """The value of a constant expression (numbers, text, booleans, + - * / %, comparisons, and, or, not), else NOCONST."""
    c = e.__class__
    if c is IntLit:
        return e.v
    if c is FloatLit:
        return e.v
    if c is BoolLit:
        return bool(e.b)
    if c is StrLit:
        return "".join(e.parts) if all(isinstance(x, str) for x in e.parts) else NOCONST
    if c is Name:
        return env.get(e.name, NOCONST)
    if c is Call and e.fn.__class__ is Name and e.fn.name in FOLD and e.fn.name not in env and USER_NAMES[0] is not None \
            and e.fn.name not in USER_NAMES[0] and not (CT[0] is not None and CT[0].key_of(e.fn) is not None):
        if any(a.expr is None or getattr(a, "label", None) or getattr(a, "mod", None) for a in e.args or []) or e.trailing is not None:
            return NOCONST
        vals = [const_eval(a.expr, env) for a in e.args or []]
        return NOCONST if any(v is NOCONST for v in vals) else fold_builtin(e.fn.name, vals)
    if c is Call and CT[0] is not None and CT[0].key_of(e.fn) is not None:
        args = [a.expr for a in e.args or []]
        if e.trailing is not None or any(a is None or getattr(a, "label", None) or getattr(a, "mod", None) for a in e.args or []):
            return NOCONST                              # a trailing lambda is an argument the fold can't evaluate
        vals = [const_eval(a, env) for a in args]
        if any(v is NOCONST for v in vals):
            return NOCONST
        r = CT[0].call(CT[0].key_of(e.fn), vals, getattr(e, "line", 0))
        return r[0] if r else NOCONST
    if c is Unary:
        v = const_eval(e.e, env)
        if v is NOCONST:
            return NOCONST
        if e.op == "not" and isinstance(v, bool):
            return not v
        if e.op == "-" and isinstance(v, (int, float)) and not isinstance(v, bool):
            return -v
        return NOCONST
    if c is AndE or c is OrE:
        l = const_eval(e.l, env)
        r = const_eval(e.r, env)
        if isinstance(l, bool) and isinstance(r, bool):
            return (l and r) if c is AndE else (l or r)
        if c is AndE and (l is False or r is False):
            return False
        if c is OrE and (l is True or r is True):
            return True
        return NOCONST
    if c is Binary:
        l = const_eval(e.l, env)
        r = const_eval(e.r, env)
        if l is NOCONST or r is NOCONST or isinstance(l, bool) != isinstance(r, bool):
            return NOCONST
        if type(l) is str and type(r) is not str or type(r) is str and type(l) is not str:
            return NOCONST
        op = e.op
        cmp = {"==": lambda: l == r, "~=": lambda: l != r, "<": lambda: l < r, "<=": lambda: l <= r,
               ">": lambda: l > r, ">=": lambda: l >= r}
        if op in cmp:
            return cmp[op]()
        if isinstance(l, (int, float)) and isinstance(r, (int, float)) and not isinstance(l, bool):
            if op == "+":
                return l + r
            if op == "-":
                return l - r
            if op == "*":
                return l * r
            if op == "/" and r != 0:
                return int(l / r) if isinstance(l, int) and isinstance(r, int) else l / r
            if op == "%" and isinstance(l, int) and isinstance(r, int) and r > 0 and l >= 0:
                return l % r
        return NOCONST
    return NOCONST


class Diag:
    def __init__(self, line, msg, kind="error"):
        self.line, self.msg, self.kind = line, msg, kind

    def __str__(self):
        return f"line {self.line}: {self.kind}: {self.msg}"


SCALARS_FOR_PAT = INTS | {"String", "Bool", "Char", "Float", "Double", "Decimal", "Byte"}


class Var:
    __slots__ = ("ty", "resource", "depth", "size", "kind", "fnstore", "inttype", "cv", "elwt")

    def __init__(self, ty=None, resource=False, depth=0):
        self.ty, self.resource, self.depth = ty, resource, depth
        if SESS["on"] and _is_endpoint(ty):
            SESS["vars"].append(self)
        self.size = None                 # the element count of a fixed-size Array known from the text
        self.inttype = None              # the written integer type (`UInt8`) of an annotated binding or parameter: its width for shift checks
        self.elwt = None                 # the written sized-integer element type of a List/Array/Ring (`List[Int8]`)
        self.cv = None                   # the constant value of an annotated sized-integer binding written as a constant (`a Int8 = 100`), outside any loop
        self.fnstore = False             # a List, Array, or Dict whose elements are written functions (`Dict[String, (Int) -> Int][4]()`)
        self.kind = None                 # "Set" or "Dict" for a variable bound to an empty `Set()` or `Dict()` (its element type is still open)


SESS = {"vars": [], "names": {}, "on": False, "line": 0, "escaped": set()}      # session endpoints seen while checking one function (the `session` package)


def _is_endpoint(ty):
    return ty.__class__ is tuple and len(ty) > 2 and ty[0] == "app" and (ty[1] == "Endpoint" or ty[1].endswith(".Endpoint"))


FORGET = [None]        # called with a name when a scope binds it again (a rebinding or a shadow): facts about the old one are stale


class VarDict(dict):
    __slots__ = ("owner",)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def __setitem__(self, k, v):
        if SESS["on"] and v.__class__ is Var and _is_endpoint(v.ty):
            SESS["names"][v] = (k, SESS["line"])
        f = FORGET[0]
        if f is not None and (k in self or (self.owner.parent is not None and self.owner.parent.find(k) is not None)):
            f(k)
        super().__setitem__(k, v)


class Sc:
    def __init__(self, parent=None, open_=False):
        self.parent = parent
        self.vars = VarDict(self)
        self.fnb = False                 # the top scope of a function or lambda body
        self.open = open_ or (parent.open if parent else False)
        self.loopbody = False            # the block that is a loop's body
        self.label = None                # the label of the loop or `do` whose body this block is
        self.usings = None               # name -> type of each `using` value declared in this scope (or a `using` parameter)

    def find(self, name):
        s = self
        while s is not None:
            v = s.vars.get(name)
            if v is not None:
                return v
            s = s.parent
        return None


def tshow(t):
    return tys.show(t)


def _old_tshow(t):
    if t is None:
        return "?"
    if isinstance(t, str):
        return {"Float": "Double"}.get(t, t)
    if t[0] == "named":
        return t[1]
    if t[0] == "bounded":
        return f"Int[{t[1]}..{t[2]}]"
    if t[0] == "coll":
        return f"{t[1]}[{tshow(t[2])}]"
    if t[0] == "secret":
        return "Secret"
    return "?"


def extra_bad(args):
    return any(getattr(a, "label", None) or getattr(a, "mod", None) for a in args)


def subst_t(t, binds):
    return tys.subst(t, binds)


def fields_of(n):
    return n._fields


STRICT_SAFETY = [False]          # Moxie.toml `safety = "strict"`
PROVE_FORCED = [False]           # `--prove` on the command line
PROVE_ALL = [False]              # Moxie.toml `[contracts] prove = true`: a condition the solver cannot prove is an error, not a run-time check


from .refinecheck import RefineMixin



class Checker(RefineMixin):
    def __init__(self, prelude_names):
        self.diags = []
        self._case_var_reported = set()
        self.prelude = set(prelude_names) | EXTRA_NAMES
        self.tuples, self.enums, self.fns, self.aliases = {}, {}, {}, {}
        self.pkg_unchecked = {}          # `pkg.f` -> why a call of it is checked only at run time
        self.pkg_methods = {}            # (`pkg.T`, method name) -> the method's signature
        self.pkg_types = set()           # a package's types, registered as `pkg.T`
        self.pkg_calls = set()           # the functions known from an imported package's signatures
        self.callee_fields = set()
        self.tail_whens = set()
        self.callee_ty = {}
        self.mixed_lits = {}             # collection literals whose elements disagree, by call node: (line, message)
        self.cases = {}            # bare case name -> [enum names]
        self.globals = set()
        self.moved = {}            # Var -> line
        self.handle_types = {}     # handle type name -> closing fn name
        self.handle_makers = set() # foreign fns that return a handle
        self.foreign_ids = set()   # ids of foreign FnDecls
        self._later = False
        self.loop_depth = 0
        self.else_names = []              # for each enclosing loop, the names its `else:` mentions
        self.cond_names = []              # for each enclosing loop, the names its `while` condition reads (a `for` has none)
        self.break_names = []             # for each enclosing loop, the names its `break(value)` hands out
        self.break_tys = []               # for each enclosing loop, the types of the values its unlabeled `break(value)`s give
        self.loop_lost = []               # for each enclosing loop, the outer names its body rebinds only for the loop's own condition
        self.last_loop_lost = set()       # ... the set of the loop that just ended
        self.exit_ctx = False
        self.fn_ret = None
        self.fn_tparams = ()
        self.lam_expect = None
        self.lam_hint = {}
        self.sess_first = set()
        self.pipe_ty = None
        self.node_ty = {}
        self.labels = []
        self.in_daemon = 0
        self.in_fiber = False
        self.fiber_lams = set()
        self.loop_bodies = set()
        self.loop_labels = {}
        self.cur_sc = None
        self.pipe_rest = {}
        self.trail_ty = {}
        self.sigs = None
        self.tp_vars = {}          # Var of a parameter typed exactly `T` -> its TParam, inside a generic function
        self.impls = {}            # type name -> {interface names}
        self.impl_keys = {}        # type name -> {interface as written with its arguments, `Get[Int]`}
        self.impl_src = {}         # (type, interface) -> (source, origin line), see add_impl
        self.blanket_info = {}     # interface -> [(line, bounds)] of the blanket impls that provide it
        self.consumes = {}         # function name -> parameter positions it takes ownership of
        self.method_consumes = set()
        self.methods = {}
        self.local_methods = set()       # ids of the methods this file's own impls declare (the order rule applies to them)
        self.fwd_methods = {}            # (type, method) -> line of its `forward fn` signature
        self.first_line = {}             # (type, method) -> line of its first definition (a later impl may define it again)
        self.order_lines = False         # lines of this file are comparable (a one-file program)
        self.arg_ty = {}                 # the type of each call argument as it was checked (by the id of its expression)
        self.top_using_names = set()     # the `using` bindings declared at the top level (their order against a function is not known)
        self.res_tuples = set()
        self.pending_gone = []
        self.ifaces = set()
        self.iface_decls = {}
        self.tfuns = {}
        self.pv = frozenset()
        self.tf_steps = 0
        self.tf_depth = 0
        self.in_tfun = False
        self.any_params = {}             # inside a function: parameter name -> its type (an ('any', iface, key) for `any I`)
        self.any_vars = {}               # Var of a parameter typed `any I` -> ('any', iface, key)
        self.union_expect = {}           # id of an `if`/`when` whose value goes where a union type is expected -> its members
        USER_NAMES[0] = self.fns
        self.rx_names = set()           # the regex package's `Matches` / `Finds`, once imported by name
        self.recs = {}                   # `pattern fn` name -> its FnDecl
        self.unit_scale = {}             # unit name -> its factor to the base unit (`km` is 1000 `m`)
        self.unit_dims = {}              # unit name -> its dimension (a sorted tuple of (base unit, exponent))
        self.lam_node = {}               # Var -> the Lambda written in its binding, for the call-site recheck of unannotated parameters
        self.lam_ret = {}                # Var -> the written type of what a lambda bound to it returns
        self.var_node = {}               # Var -> the written type of a parameter, annotated local or loop variable over one
        self.tail_eq = {}                # id of a tail expression -> the GADT type equations its `if` branch learned
        self.tail_ctx = {}               # id of a tail expression inside a narrowed `if` branch -> (its scope, path overrides)
        self.narrow_paths = {}           # (id of a Var, field names) -> the narrowed type inside an `if p.f is T` branch
        self.union_paths = {}            # id of a `p.f` node whose field has a union type -> its members
        self.union_vars = {}             # Var of a parameter typed with a union type -> the names of its members
        self.assoc = {}                  # (type name, member) -> the written type of an associated type
        self.consts = {}                 # top-level constant bindings the compiler could evaluate
        self.tf_fuel = TF_FUEL
        self.tf_big = False
        self.tf_trail = []
        self.cur_line = 0
        self.tp_decl = {}

    # ------------------------------------------------------------ reporting
    def package_program(self, parts):
        """The parsed statements of an imported package (a local one first, then a built-in one), or None."""
        from .packages import package_files, parse_package
        from .stdpkg import find_std
        from .parser import parse_program
        try:
            found = package_files(getattr(self, "search_dir", None), parts)
            if found is not None:
                return parse_package(found[0])[1].stmts
            path = find_std(parts)
            if path is not None:
                return parse_program(open(path, encoding="utf-8").read(), path).stmts
        except Exception:
            return None
        return None

    def renamed(self, t, mp):
        """A copy of the AST node (or list) `t` in which every type name in `mp` is replaced by its mapped name."""
        import copy
        if isinstance(t, list):
            return [self.renamed(x, mp) for x in t]
        if isinstance(t, tuple):
            return tuple(self.renamed(x, mp) for x in t)
        if not hasattr(t, "_fields"):
            return t
        c = copy.copy(t)
        for f in t._fields:
            setattr(c, f, self.renamed(getattr(t, f, None), mp))
        if c.__class__ is TName and c.path and c.path[0] in mp:
            c.path = [mp[c.path[0]]] + list(c.path[1:]) if isinstance(c.path, list) else (mp[c.path[0]],) + tuple(c.path[1:])
        return c

    def mentions_type(self, t, names):
        """True when the type tree `t` names one of `names` (types the package declares)."""
        if t is None:
            return False
        if t.__class__ is TName:
            return t.path[0] in names or any(self.mentions_type(g, names) for grp in t.groups or [] for g in (grp if isinstance(grp, (list, tuple)) else [grp]))
        if isinstance(t, (list, tuple)):
            return any(self.mentions_type(x, names) for x in t)
        return any(self.mentions_type(getattr(t, f, None), names) for f in getattr(t, "_fields", ()))

    def import_signatures(self, st):
        """Make the exported functions of an imported package known to the checker as `pkg.f` (and as `f` for `from pkg import f`),
        so a call into the package is checked like a call of a function in this file.  A parameter or result that names a type the
        package declares is left unchecked (its type belongs to the package)."""
        import copy
        stmts = self.package_program(st.pkg)
        if stmts is None:
            return
        own = {x.name for x in stmts if x.__class__ in (TupleDecl, EnumDecl, AliasDecl)}
        for x in stmts:
            if x.__class__ is UnitDecl and x.name not in self.unit_dims:
                self.declare_unit(x)                    # a package's units are known here, so its signatures (`Double[m/s]`) and `5.0 m` check
        alias = st.alias or st.pkg[-1]
        mp = {nm: f"{alias}.{nm}" for nm in own}              # the package's own types, under names that cannot clash with this file's
        if st.names is None:
            for x in stmts:
                if x.__class__ in (TupleDecl, EnumDecl, AliasDecl) and mp[x.name] not in self.tuples and mp[x.name] not in self.enums \
                        and mp[x.name] not in self.aliases:
                    d = self.renamed(x, mp)
                    d.name = mp[x.name]
                    if x.__class__ is TupleDecl:
                        d.props = None
                        d.invariants = None
                        self.tuples[d.name] = d
                    elif x.__class__ is EnumDecl:
                        self.enums[d.name] = d
                    else:
                        self.aliases[d.name] = d
                    self.pkg_types.add(d.name)
                    self.globals.add(d.name)
            for x in stmts:
                if x.__class__ is ImplDecl and x.iface is not None and x.target.__class__ is TName and x.target.path[-1] in mp:
                    self.add_impl(mp[x.target.path[-1]], _tn(x.iface), "explicit")
                elif x.__class__ is ImplDecl and x.target.__class__ is TName and x.target.path[-1] in mp:
                    for m in x.members or []:
                        if getattr(m, "name", None) in ("<", "=="):
                            self.add_impl(mp[x.target.path[-1]], "Ordered" if m.name == "<" else "Equatable", "inherent")
        if st.names is not None:
            mp = {}
        wanted = None
        for x in stmts:
            if x.__class__ is ImplDecl and x.target.__class__ is TName and x.target.path:
                if x.iface is not None and x.target.path[-1] not in own:
                    continue          # a private impl of a foreign interface for a foreign type is never seen by importers
                for m in x.members or []:
                    if m.__class__ is FnDecl:
                        c = self.renamed(m, mp)
                        c.body = None
                        self.pkg_methods[(mp.get(x.target.path[-1], x.target.path[-1]), m.name)] = c
        if st.names:
            wanted = {nm if isinstance(nm, str) else getattr(nm, "name", None) for nm in st.names}
        for x in stmts:
            clauses = x.clauses if x.__class__ is FnGroup else [x] if x.__class__ is FnDecl else []
            if len(clauses) != 1 or "export" not in (clauses[0].flags or ()):
                continue
            fd = clauses[0]
            if fd.alias is not None or fd.guard is not None:
                continue
            tps = {tp.name for tp in fd.tparams or []}
            c = copy.copy(fd)
            c.body = None
            c.params = []
            for p in fd.params or []:
                q = copy.copy(p)
                if self.mentions_type(p.type, own):
                    q.type = self.renamed(p.type, {k: v for k, v in mp.items() if k not in tps}) if mp else None
                c.params.append(q)
            if self.mentions_type(fd.ret, own):
                c.ret = self.renamed(fd.ret, {k: v for k, v in mp.items() if k not in tps}) if mp else None
            if wanted is None:
                key = f"{alias}.{fd.name}"
            elif fd.name in wanted and fd.name not in self.fns:
                key = fd.name
            else:
                continue
            c.name = key
            self.fns[key] = [c]
            self.globals.add(key)
            self.pkg_calls.add(key)
            if "pattern" in (fd.flags or ()) and key == fd.name:        # `import pkg(Name)`: its pattern fn is used like a local one
                c.line = 0
                if st.pkg == ["regex"] and fd.name in ("Matches", "Finds"):
                    self.rx_names.add(key)
                self.recs[key] = c

    def pkg_redirect(self, n, sc):
        """A call `pkg.f(...)` into an imported package is checked as a call of the function `pkg.f` known from its signature."""
        f = n.fn
        if f.__class__ is Field and f.obj.__class__ is Name and sc.find(f.obj.name) is None \
                and f"{f.obj.name}.{f.name}" in self.pkg_unchecked:
            self.warn_unverified(n.line, f"`{f.obj.name}.{f.name}` {self.pkg_unchecked[f'{f.obj.name}.{f.name}']}, so its arguments can't be checked at compile time; "
                                         f"a mismatch is found at run time instead.")
        if f.__class__ is Field and f.obj.__class__ is Name and sc.find(f.obj.name) is None:
            key = f"{f.obj.name}.{f.name}"
            if key in self.pkg_calls and key in self.fns:
                import copy
                m = copy.copy(n)
                m.fn = copy.copy(f.obj)
                m.fn.name = key
                return m
        return n

    def has_local_pkg(self, parts):
        base = getattr(self, "search_dir", None) or "."
        return any(os.path.exists(p) for p in (os.path.join(base, *parts) + ".mxi", os.path.join(base, *parts, parts[-1] + ".mxi")))

    def warn_unverified(self, line, msg):
        """A spot where compile-time type safety can't be guaranteed: the check happens at run time instead."""
        if any(d.line == line and d.msg == msg for d in self.diags):
            return
        d = Diag(line, msg, "warning")
        d.unverified = True
        self.diags.append(d)

    def err(self, line, msg):
        if any(d.line == line and d.msg == msg for d in self.diags):
            return
        self.diags.append(Diag(line, msg))

    # ------------------------------------------------------------ entry
    def check(self, prog):
        self.top_prog = prog
        self.ifacts = []
        FORGET[0] = self.rf_forget
        tys.REDUCER = self.reduce_tapp
        tys.SOURCE_ELEM = self.source_elem
        tys.ROW_FIT = self.row_fit
        tys.UNFOLD = self.unfold
        tys.CALLER = self.type_call
        tys.IMPLEMENTS = self.implements
        self.collect_prelude_types()
        from .withs import expand_withs
        from .lexer import MoxieSyntaxError
        try:
            expand_withs(prog.stmts, getattr(prog, "file", "<input>"), strict=True)       # a `with` naming an enum that is declared nowhere
        except MoxieSyntaxError as e:
            self.err(e.line, e.msg)
            return self.diags
        self.overloads = {}
        self.in_derived = None            # the origin line of the generated impl being checked, if any
        self.picked = {}                  # a call of an overloaded name whose method is chosen before its trailing function is checked
        self.piped_ty_of = {}
        self.split_overloads(prog)
        blankets = self.blanket_impls(prog.stmts)
        for st in prog.stmts:
            if not any(st is b for b in blankets):
                self.collect(st)
        prog.stmts[:] = self.expand_blanket_impls(prog.stmts, blankets)
        self.fill_impl_sigs(prog.stmts)
        self.check_ambiguous_cases(prog)
        self.find_consumers(prog)
        self.derive_shapes(prog.stmts)          # after find_consumers, which fills self.methods
        self.check_kinds_not_mixed(prog.stmts)
        top = Sc()
        self.top = top                    # the top scope, which the REPL reads to show the type of a binding
        self.prog_stmts = prog.stmts
        self.top_writes = self.write_counts(prog.stmts)[0]    # a top-level name bound more than once is not a constant
        for st in prog.stmts:
            self.fold_binding(st)
            self.ev(st, top)
        if CT[0] is not None:
            seen = {(d.line, d.msg) for d in self.diags}
            for line, msg in CT[0].errors:
                if (line, msg) not in seen:
                    self.diags.append(Diag(line, msg))
            for line, msg in CT[0].warnings:
                if (line, msg) not in seen:
                    self.diags.append(Diag(line, msg, "warning"))
        return self.diags

    _prelude_types = {}              # by dialect: the tuples and enums the prelude declares in moxie (Output, Key, FileInfo, ...)

    def collect_prelude_types(self):
        """Make the prelude's own tuple and enum types known (a program's declaration of the same name replaces it), so
        `run_command(...)?.stdout` is a String.  Only the types: their case names stay out of the program's name space."""
        from .values import GC
        if GC[0] not in Checker._prelude_types:
            from .parser import parse_program
            from . import mxprelude as M
            prog = parse_program(M.SRC + (M.GC_SRC if GC[0] else ""), "<prelude>")
            Checker._prelude_types[GC[0]] = [st for st in prog.stmts if st.__class__ in (TupleDecl, EnumDecl, IfaceDecl, ImplDecl, AliasDecl)]
        mark = len(self.diags)
        for st in Checker._prelude_types[GC[0]]:
            if st.__class__ in (TupleDecl, EnumDecl):
                (self.tuples if st.__class__ is TupleDecl else self.enums)[st.name] = st
                if st.__class__ is EnumDecl and st.name == "Option":
                    self.prelude_option = st
                    for cs in st.cases or []:                     # `Some` and `None` are bare names, as `Ok` and `Err` are
                        self.cases.setdefault(cs.name, []).append(st.name)
                        self.globals.add(cs.name)
            else:
                self.collect(st)                  # interfaces and impls, so a bound like `T: Monoid` is checked
        del self.diags[mark:]

    def fold_binding(self, st):
        if st.__class__ is Assign and st.value.__class__ is Call:
            self.prep_bare(st.value, None)
        """`N = fib(10)`: a top-level binding whose value the compiler can work out is a constant (a size may use it, and a call that
        aborts is a compile error)."""
        if st.__class__ is not Assign or st.op not in (None, "", "="):
            return
        tg = st.targets
        if isinstance(tg, list):
            tg = tg[0] if len(tg) == 1 else None
        if tg.__class__.__name__ == "PBind":
            name = tg.name
        elif tg.__class__.__name__ == "PCon" and len(tg.path) == 1 and tg.args is None:
            name = tg.path[0]
        else:
            return
        if getattr(self, "top_writes", {}).get(name, 1) > 1:
            return
        v = const_eval(st.value, self.consts)
        if v is not NOCONST:
            self.consts[name] = v

    SEPARATE_ROOTS = (FnDecl, FnGroup, ImplDecl, IfaceDecl, TupleDecl, EnumDecl)

    def write_counts(self, nodes):
        """How many times each name is bound in `nodes` (a binding, a pattern, a parameter, a rebinding, `+=`, a `ref` argument, an
        `in` line), and the simple `name = value` bindings in order. Nested declarations are separate roots and are not entered."""
        counts, simple = {}, []
        def bump(nm):
            counts[nm] = counts.get(nm, 0) + 1
        def walk(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
                return
            if not hasattr(x, "_fields") or x.__class__ in self.SEPARATE_ROOTS:
                return
            c = x.__class__
            if c is PBind:
                bump(x.name)
            elif c is Param and getattr(x, "name", None):
                bump(x.name)
            elif c is Gimme and getattr(x, "name", None):
                bump(x.name)
            elif c is Arg and x.mod in ("ref", "move") and x.expr.__class__ is Name:
                bump(x.expr.name)
            elif c is Assign and x.op in (None, "", "=") and x.targets.__class__ is PBind:
                simple.append((x.targets.name, x.value))
            for f in x._fields:
                walk(getattr(x, f))
        walk(nodes)
        return counts, simple

    def local_consts(self):
        """The names of the enclosing function (or of the entry file's top level) that are bound once, to a value the compiler can work
        out: a lambda that uses one captures nothing, since the value can be folded in where the lambda is made."""
        fn = getattr(self, "cur_fn", None)
        if fn is not None:
            key, nodes = id(fn), [fn.params, fn.body]
        else:
            key, nodes = 0, getattr(self, "prog_stmts", [])
        cache = self.__dict__.setdefault("_lc_cache", {})
        if key in cache and cache[key][0] is (fn if fn is not None else None):
            return cache[key][1]
        counts, simple = self.write_counts(nodes)
        env, out = dict(self.consts), {}
        for nm, val in simple:
            if counts.get(nm, 0) == 1 and nm not in env:
                v = const_eval(val, env)
                if v is not NOCONST:
                    env[nm] = v
                    out[nm] = v
        cache[key] = (fn, out)
        return out

    # ------------------------------------------------------------ ownership
    def is_res_type(self, t):
        """A resource type: a built-in resource, a foreign handle, or a tuple that holds one."""
        if t.__class__ is TName and t.path and t.path[-1] in self.tuples and t.groups \
                and any(self.is_res_type(g) for grp in t.groups for g in (grp if isinstance(grp, (list, tuple)) else [grp])):
            return True                      # `Box[ChanW[Int]]`: a generic tuple holds a resource through its type argument
        return t.__class__ is TName and bool(t.path) and (t.path[-1] in RES_TYPES or t.path[-1] in self.handle_types
                                                          or t.path[-1] in self.res_tuples)

    def find_consumers(self, prog):
        """consumes[name] = {parameter positions} that a function takes ownership of: its body closes the parameter
        (or a field of it), moves it, or returns it.  A caller must hand such a resource over with `move`.
        method_consumes holds (Type, name) for the methods that take over `self`.  A tuple with a resource field is a
        resource too (res_tuples)."""
        from .effects import _children
        self.consumes, self.method_consumes, self.methods, self.res_tuples = {}, set(), {}, set()
        self.sess_alias, self.sess_names = set(), set()
        for st in prog.stmts:
            if st.__class__ is ImportDecl and st.pkg == ["session"]:
                if st.names:
                    self.sess_names |= {x if isinstance(x, str) else getattr(x, "name", None) for x in st.names}
                else:
                    self.sess_alias.add(st.alias or "session")
        SESS["on"] = bool(self.sess_alias or self.sess_names)
        changed = True
        while changed:
            changed = False
            for tn, td in self.tuples.items():
                if tn not in self.res_tuples and any(self.is_res_type(f.type) for f in td.fields or [] if f.type is not None):
                    self.res_tuples.add(tn)
                    changed = True
        closers = set(self.handle_types.values())

        def root(e):
            while e.__class__ is Field:
                e = e.obj
            return e.name if e.__class__ is Name else None

        def bare(e, p):
            return e.__class__ is Name and e.name == p

        fnparams = [set()]          # names of the enclosing function's function-typed parameters: callees the checker cannot see into

        def eats(n, p):
            c = n.__class__
            if c is Move and root(n.e) == p:
                return True
            if c is Call and self.is_session_call(n, None) and n.args and hasattr(n.args[0], "expr") and root(n.args[0].expr) == p:
                return True               # a session step uses up its endpoint
            if c is Call and n.fn.__class__ is Name and n.fn.name in fnparams[0]:
                for a in n.args:                    # `f(self.value)`: an unknown function is assumed to keep what it is given
                    if a.expr.__class__ in (Name, Field) and root(a.expr) == p:
                        return True
            if c is Return and n.e is not None and bare(n.e, p):
                return True
            if c is Call:
                f = n.fn
                first = n.args[0].expr if n.args and hasattr(n.args[0], "expr") else None
                if f.__class__ is Name and (f.name == "close" or f.name in closers) and first is not None and root(first) == p:
                    return True
                if f.__class__ is Field and f.name == "close" and root(f.obj) == p:
                    return True
                for a in n.args:
                    if getattr(a, "mod", None) == "move" and root(a.expr) == p:
                        return True
            return any(eats(ch, p) for ch in _children(n))

        def keeps(fd, p):
            fnparams[0] = {q.name for q in fd.params or [] if q.name and q.type.__class__ is TFn}
            body = fd.body
            tail = body.stmts[-1] if body.__class__ is Block and body.stmts else body
            if tail.__class__ is ExprStmt:
                tail = tail.e
            return eats(body, p) or bare(tail, p)

        for name, clauses in self.fns.items():
            for fd in clauses:
                if fd.body is None or fd.alias is not None or id(fd) in self.foreign_ids:
                    continue
                for i, prm in enumerate(fd.params or []):
                    if prm.name and (self.is_res_type(prm.type) or self.is_endpoint_tname(prm.type)) and keeps(fd, prm.name):
                        self.consumes.setdefault(name, set()).add(i)
        self.order_lines = not getattr(prog.stmts, "multi", False)
        for st in prog.stmts:
            if st.__class__ is ImplDecl and st.target.__class__ is TName and st.target.path:
                tn = st.target.path[-1]
                if st.iface is None and tn not in self.tuples and tn not in self.enums and st.target.groups and st.target.groups[0] \
                        and st.target.groups[0][0].__class__ is TName and st.target.groups[0][0].path \
                        and (st.target.groups[0][0].path[-1] in self.tuples or st.target.groups[0][0].path[-1] in self.enums):
                    tn = st.target.groups[0][0].path[-1]            # `impl Functor[Box]:` is an impl for the constructor `Box`
                for m in st.members or []:
                    if m.__class__ is FnDecl and m.body is None and "forward" in (m.flags or ()):
                        self.fwd_methods.setdefault((tn, m.name), m.line)
                    if m.__class__ is not FnDecl or m.body is None:
                        continue
                    self.local_methods.add(id(m))
                    self.first_line[(tn, m.name)] = min(m.line, self.first_line.get((tn, m.name), m.line))
                    old = self.methods.get((tn, m.name))
                    if old is not None and old is not m and (("generated" in (old.flags or ())) or ("generated" in (m.flags or ()))):
                        mine = m if "generated" not in (m.flags or ()) else old
                        self.err(mine.line, f"`{m.name}` is generated for a property or delegate of `{tn}` whose setter returns a `Result`, so it can't also be written by hand; drop yours, or drop the `Result` from the setter")
                    self.methods[(tn, m.name)] = m
                    ps = m.params or []
                    generic_target = tn in self.tuples and bool(getattr(self.tuples[tn], "tparams", None))
                    if ps and ps[0].name == "self" and (ps[0].type is None or generic_target) and (self.is_res_type(st.target) or generic_target) and keeps(m, "self"):
                        self.method_consumes.add((tn, m.name))
        self.add_pkg_methods()
    def blanket_impls(self, stmts):
        """The `impl[T Bound] Iface for T` declarations: an impl whose target is one of its own type parameters."""
        return [st for st in stmts if st.__class__ is ImplDecl and st.tparams and st.target.__class__ is TName
                and not st.target.groups and len(st.target.path) == 1 and st.target.path[0] in {t.name for t in st.tparams}]

    def expand_blanket_impls(self, stmts, blankets):
        """`impl[T Drawable] Renderable for T` gives `Renderable` to every tuple or enum that implements `Drawable`. Each match is
        written out as an ordinary `impl Renderable for Card`, with the blanket's members copied and `T` replaced by the type, so the
        rest of the checker and the run see only plain impls. The copies go after the declarations, before the first statement
        that runs. An explicit impl of the interface wins over the blanket one. Bounds are checked against explicit impls and
        deriving, not shapes, which are found later."""
        import copy
        made = []
        for st in stmts:
            if not any(st is b for b in blankets):
                continue
            tvar = st.target.path[0]
            tp = next(t for t in st.tparams if t.name == tvar)
            bounds = [_tn(b) for b in tp.bounds or []]
            iname = _tn(st.iface)
            if not bounds or not iname:
                self.err(st.line, f"a blanket impl names its bound: write `impl[{tvar} Drawable] {iname or 'Interface'} for {tvar}`")
                continue
            self.blanket_info.setdefault(iname, []).append((st.line, bounds))
            for tn in list(self.tuples) + list(self.enums):
                decl = self.tuples.get(tn) or self.enums.get(tn)
                if getattr(decl, "tparams", None):
                    continue                  # generic types are not expanded
                held = self.impl_src.get((tn, iname))
                if held is not None and held[0] != "blanket":
                    continue                  # an explicit impl (or a derived one) is never overridden by a blanket impl
                if not all(self.implements(("named", tn), b) is True for b in bounds):
                    continue
                inst = copy.deepcopy(st)
                inst.tparams = None
                inst.origin = st.line
                inst.target = TName(path=[tn], groups=[], line=st.line)
                inst.members = _retarget(inst.members, tvar, tn)
                inst.iface = _retarget(inst.iface, tvar, tn)
                self.collect(inst)
                made.append(inst)
        rest = [st for st in stmts if not any(st is b for b in blankets)]
        DECLS = (TupleDecl, EnumDecl, IfaceDecl, ImplDecl, AliasDecl, FnDecl, FnGroup, ImportDecl)
        at = next((i for i, st in enumerate(rest) if st.__class__ not in DECLS), len(rest))
        return rest[:at] + made + rest[at:]     # after every declaration, so the run registers them before any code runs

    def derive_shapes(self, stmts):
        """A `shape` is structural: each tuple or enum that has what the shape names implements it, as if it had an `impl`.
        It names method signatures, associated types (`type Item`), readable properties and embedded interfaces, as an interface
        does. A shape type parameter is found from the method that uses it, `fn get(self) T` against `fn get(self) Int` gives
        `T = Int`, and the type then implements `Shape[Int]`. The check runs once, here, from what the program declares, so the
        rest of the checker sees an ordinary implementation: bounds, `any` values and overloads work unchanged."""
        for st in stmts:
            if st.__class__ is not IfaceDecl or st.kind != "shape":
                continue
            members = st.members or []
            if not members and not st.embeds:
                self.err(st.line, f"`shape {st.name}` names nothing, so every type would satisfy it: give it a method, a type or a property")
                continue
            tps = [tp.name for tp in st.tparams or []]
            reqs = [m for m in members if m.__class__ is FnDecl and m.body is None]
            defaults = [m for m in members if m.__class__ is FnDecl and m.body is not None]
            assocs = [m.name for m in members if m.__class__ is AliasDecl]
            props = [m for m in members if m.__class__ is FieldDecl]
            found = []
            for tn in list(self.tuples) + list(self.enums):
                decl = self.tuples.get(tn) or self.enums.get(tn)
                if getattr(decl, "tparams", None):
                    continue
                bind = {}
                if all(self.has_shape_method(tn, m, tps, assocs, bind) for m in reqs) \
                        and all((tn, a) in self.assoc for a in assocs) \
                        and all(self.has_shape_prop(tn, m) for m in props) \
                        and all(self.implements(("named", tn), _tn(e)) is True for e in st.embeds or []):
                    if any(tp not in bind for tp in tps):
                        continue                  # a type parameter no method fixes: the shape can't say which instance it is
                    key = st.name + (f"[{', '.join(bind[tp] for tp in tps)}]" if tps else "")
                    self.add_impl(tn, st.name, "shape", key)
                    for d in defaults:                 # a default the type doesn't write is its own method now (the run gives it the body)
                        self.methods.setdefault((tn, d.name), d)
                    found.append(tn)
            st.derived = found            # the run registers the same types (decls.ev_IfaceDecl)

    def add_impl(self, tn, iname, source, key=None, origin=None):
        """Record that the type `tn` implements `iname`. `source` says how: "explicit" (an `impl`), "deriving", "shape",
        "blanket", or "inherent" (an operator method that makes it Ordered or Equatable). Every route calls this, so the
        answer to "does T implement I?" has one place to be read from (`implements`), and an error can say how it came about."""
        self.impls.setdefault(tn, set()).add(iname)
        if key is not None:
            self.impl_keys.setdefault(tn, set()).add(key)
        self.impl_src.setdefault((tn, iname), (source, origin))

    def check_kinds_not_mixed(self, stmts):
        """Shapes and interfaces are not mixed in one declaration: a `+` bound or `any` intersection names only shapes or only
        interfaces, a shape embeds only shapes, and an interface embeds only interfaces."""
        def is_shape(name):
            d = self.iface_decls.get(name)
            return d is not None and d.kind == "shape"

        def mixed(names, what, line):
            kinds = {is_shape(n) for n in names}
            if len(kinds) > 1:
                shapes = [n for n in names if is_shape(n)]
                ifaces = [n for n in names if not is_shape(n)]
                self.err(line, f"{what} joins the shape `{shapes[0]}` and the interface `{ifaces[0]}`: a `+` joins shapes or interfaces, not both")
        for st in stmts:
            if st.__class__ is IfaceDecl and st.embeds:
                names = [_tn(e) for e in st.embeds]
                if st.kind == "shape":
                    for n in names:
                        if n in self.iface_decls and not is_shape(n):
                            self.err(st.line, f"`shape {st.name}` embeds the interface `{n}`: a shape embeds only shapes")
                else:
                    for n in names:
                        if is_shape(n):
                            self.err(st.line, f"`interface {st.name}` embeds the shape `{n}`: an interface embeds only interfaces")
                mixed(names, f"`{st.name}`", st.line)
            fns = [st] if st.__class__ is FnDecl else [c for c in st.clauses] if st.__class__ is FnGroup else []
            for fd in fns:
                for tp in fd.tparams or []:
                    names = [_tn(b) for b in tp.bounds or [] if b.__class__ is TName]
                    if names:
                        mixed(names, f"the bound of `{tp.name}` in `{fd.name}`", fd.line)
                for prm in fd.params or []:
                    t = prm.type
                    if t.__class__ is TAny:
                        names = [_tn(t.iface)] + [_tn(x) for x in t.also or []]
                        mixed(names, f"`any` in `{fd.name}`", fd.line)

    def shape_norm(self, t, tn, assocs=(), tps=()):
        """A written type as text, with `Self` and `Self.Item` (or `Item`) replaced by the type's own names."""
        if t is None:
            return "()"
        text = type_key(t)
        text = re.sub(r"\bSelf\b", tn, text)
        for a in assocs:
            at = self.assoc.get((tn, a))
            if at is not None:
                text = re.sub(rf"\b{a}\b", type_key(at), text)
        return text

    def has_shape_method(self, tn, req, tps=(), assocs=(), bind=None):
        """Whether type `tn` has the method `req` names, with the same parameter and result types. A bare type parameter of the
        shape matches any type and is recorded in `bind`."""
        impl = self.methods.get((tn, req.name))
        if impl is None or len(impl.params or []) != len(req.params or []):
            return False
        bind = {} if bind is None else bind

        def match(written, actual):
            if written is not None and written.__class__ is TName and len(written.path) == 1 and not written.groups \
                    and written.path[0] in tps:
                prev = bind.get(written.path[0])
                txt = self.shape_norm(actual, tn, assocs, tps)
                if prev is not None and prev != txt:
                    return False
                bind[written.path[0]] = txt
                return True
            return self.shape_norm(written, tn, assocs, tps) == self.shape_norm(actual, tn, assocs, tps)
        for p, q in zip(impl.params or [], req.params or []):
            if (p.name == "self") != (q.name == "self"):
                return False
            if p.name != "self" and not match(q.type, p.type):
                return False
        if req.ret is None or impl.ret is None:
            return req.ret is impl.ret
        return match(req.ret, impl.ret)

    def has_shape_prop(self, tn, req):
        """Whether the tuple `tn` has a field named as the shape's property, with the same type."""
        decl = self.tuples.get(tn)
        if decl is None:
            return False
        return any(f.name == req.name and self.shape_norm(f.type, tn) == self.shape_norm(req.type, tn) for f in decl.fields or [])

    def add_pkg_methods(self):
        for k, m in self.pkg_methods.items():
            self.methods.setdefault(k, m)

    SESSION_OPS = {"send", "recv", "finish", "pick_left", "pick_right", "offer"}

    def is_endpoint_tname(self, t):
        """A written type `session.Endpoint[...]` (or `Endpoint[...]` after `import session(Endpoint)`)."""
        if t.__class__ is not TName or not t.path or t.path[-1] != "Endpoint":
            return False
        return (len(t.path) == 2 and t.path[0] in getattr(self, "sess_alias", ())) or (len(t.path) == 1 and "Endpoint" in getattr(self, "sess_names", ()))

    def is_session_call(self, n, sc):
        """A call of one of the `session` package's operations (`session.send(c, 1)`, or `send(c, 1)` after `import session(send)`)."""
        f = n.fn
        if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name in getattr(self, "sess_alias", ()) and f.name in self.SESSION_OPS:
            return sc is None or sc.find(f.obj.name) is None
        if f.__class__ is Name and f.name in getattr(self, "sess_names", ()) and f.name in self.SESSION_OPS:
            return sc is None or sc.find(f.name) is None
        return False

    def mark_gone(self, n, sc, x, what):
        """The name `x` no longer owns its resource (it was closed or handed to a function that keeps it)."""
        v = sc.find(x)
        if v is None or not (v.resource or _is_endpoint(v.ty)):
            return
        if v.depth < self.loop_depth and not self.exit_ctx:
            self.err(n.line, f"`{x}` is {what} inside a loop, so the next time round it is already gone; "
                             "do it after the loop, or leave the loop right after")
        self.moved[v] = n.line

    def check_hand_over(self, n, sc, name, args):
        """`f(c)` where f takes ownership of its resource parameter must be written `f(move c)`."""
        idx = self.consumes.get(name)
        if not idx:
            return
        clauses = self.fns.get(name) or []
        for i, a in enumerate(args):
            pos = i
            if getattr(a, "label", None):
                pos = next((k for k, pr in enumerate(clauses[0].params or []) if pr.name == a.label), None) if clauses else None
            if pos is None or pos not in idx or getattr(a, "mod", None) == "move":
                continue
            x = a.expr if hasattr(a, "expr") else None
            if x.__class__ is Name:
                v = sc.find(x.name)
                if v is not None and v.resource:
                    self.err(n.line, f"`{name}` takes ownership of `{x.name}` (it closes it, moves it, or returns it), so write `{name}(move {x.name})`; "
                                     "after that call, `%s` is gone" % x.name)

    def check_receiver(self, n, sc, fn):
        """`c.close()`, `c.f()` where f takes over its first parameter, and `j.m()` where m takes over `self`."""
        if fn.obj.__class__ is not Name:
            return
        if self.receiver_gone(sc, fn):
            self.pending_gone.append((n, sc, fn.obj.name, "closed or handed over"))

    def receiver_gone(self, sc, fn):
        """True when the call `x.m(...)` ends the use of `x`: it closes it, or m takes over its first parameter or `self`."""
        x, m = fn.obj.name, fn.name
        v = sc.find(x)
        if v is None or not v.resource:
            return False
        ty = v.ty[1] if v.ty.__class__ is tuple and len(v.ty) == 2 and v.ty[0] == "named" else (
            v.ty[1] if v.ty.__class__ is tuple and len(v.ty) == 3 and v.ty[0] == "app" and v.ty[1] in self.tuples else None)
        if m == "close" or (m in self.consumes and 0 in self.consumes[m]):
            return True
        if ty is not None:
            return (ty, m) in self.method_consumes
        # the receiver's type is not known: it is handed over when every type that has a method `m` hands over `self`
        owners = [k for k in self.methods if k[1] == m]
        return bool(owners) and all(k in self.method_consumes for k in owners)

    def check_stored(self, n, sc, name, args):
        """A resource put into a tuple must be moved in: `Conn(io: move f)`."""
        for a in args:
            x = a.expr if hasattr(a, "expr") else None
            if x.__class__ is Name and getattr(a, "mod", None) != "move":
                v = sc.find(x.name)
                if v is not None and v.resource:
                    self.err(n.line, f"`{x.name}` is a resource; write `move {x.name}` to put it in a `{name}`")

    def split_overloads(self, prog):
        """Top-level functions that share a name, with every parameter typed and the parameter types different, are overloads
        (multiple dispatch, MULTIPLE-DISPATCH.md). Each one becomes its own declaration, named by its parameter types, as in
        `collide(Ball, Ball)`, and `call_known` picks one per call. Clauses of a multi-definition function (untyped or literal
        parameters, or type parameters) stay as they are."""
        from .ast import FnGroup
        flat = []
        for st in prog.stmts:
            if st.__class__ is FnGroup:
                flat.extend(st.clauses or [])
            else:
                flat.append(st)
        by_name = {}
        for st in flat:
            if st.__class__ is FnDecl and st.name:
                by_name.setdefault(st.name, []).append(st)
        chosen = set()
        for name, sts in by_name.items():
            def is_fwd(st):
                return st.body is None and "forward" in (st.flags or ())    # `forward fn collide(a Ball, w Wall) Bool`: a method declared early
            if len(sts) < 2 or any((st.body is None and not is_fwd(st)) or st.alias is not None or st.tparams for st in sts):
                continue
            if any(p.type is None or not isinstance(p.name, str) or p.variadic for st in sts for p in st.params or []):
                continue
            keys = [tuple((f"{p.mod} " if p.mod else "") + type_key(p.type) for p in st.params or []) for st in sts]
            defs = [k for st, k in zip(sts, keys) if not is_fwd(st)]
            if defs:
                for st, key in zip(sts, keys):
                    if is_fwd(st) and key not in defs:           # a forward signature must have a definition with the same parameter types
                        self.err(st.line, f"`forward fn {shown_signature(st)}` is never defined: write the function with these parameter types, "
                                          "with its body later in the file")
            if len(defs) < 2 or len(set(defs)) < len(defs):
                continue                           # one definition is an ordinary function (with its forward line, if any); the same parameter types twice is an ordinary duplicate
            for st, key in zip(sts, keys):
                st.name = f"{name}<{', '.join(key)}>"       # a forward signature gets the name of its definition, so the two are one method
                if not is_fwd(st):
                    self.overloads.setdefault(name, []).append(st)
                chosen.add(id(st))
            for st, key in zip(sts, keys):
                if is_fwd(st) and key in defs:
                    d = next(x for x, k in zip(sts, keys) if k == key and not is_fwd(x))
                    if tshow(self.ty_of_type(st.ret)) != tshow(self.ty_of_type(d.ret)):
                        self.err(d.line, f"`{name}({', '.join(key)})` is declared `{type_key(st.ret) if st.ret is not None else '()'}` by its `forward fn` (line {st.line}), but defined here as `{type_key(d.ret) if d.ret is not None else '()'}`")
        if self.overloads:
            out = []
            for st in prog.stmts:
                if st.__class__ is FnGroup and st.clauses and all(id(c) in chosen for c in st.clauses):
                    out.extend(st.clauses)          # the overloads of a group: each clause is its own declaration now
                else:
                    out.append(st)
            prog.stmts[:] = out

    SCALAR_PARAMS = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64", "Float", "Double",
                     "Decimal", "String", "Bool", "Char"}

    def param_fits(self, ptype, t):
        """Whether an argument of type `t` is exactly a parameter's type. A scalar is compared by its name and width, since the
        checker's type of an `Int8` parameter is plain `Int`; anything else by the checker's own type."""
        key = type_key(ptype)
        if key in self.SCALAR_PARAMS:
            arg = t.wt if isinstance(t, tys.Sized) else t if isinstance(t, str) else None
            return arg == key or (key == "Float" and arg == "Double")
        pt = self.ty_of_type(ptype)
        return pt is None or tshow(pt) == tshow(t)

    def literal_type(self, a):
        """The type of a literal argument whose type the checker does not know: its default type (`1` is an `Int`)."""
        x = a.expr if hasattr(a, "expr") else None
        for cls, t in ((IntLit, "Int"), (FloatLit, "Float"), (StrLit, "String"), (CharLit, "Char"), (BoolLit, "Bool")):
            if x.__class__ is cls:
                return t
        return None

    def member_type(self, m):
        """The checker's type of a union member, given by its name."""
        return ("named", m) if (m in self.tuples or m in self.enums) else m

    def is_union_t(self, t):
        return t.__class__ is tuple and len(t) > 1 and t[0] == "unionv"

    def any_keys(self, t):
        """The interfaces of an `any A[X] + B` type as written, with their arguments (`Get[Int]`), or None."""
        names = self.any_names(t)
        if names is None:
            return None
        return tuple(type_key(x) for x in [t.iface] + list(t.also or []))

    def any_members(self, t):
        """The program's types that implement every interface of an `any A + B` type, sorted; None when t is not such a type."""
        if not (t.__class__ is tuple and len(t) > 1 and t[0] == "any" and t[1]):
            return None
        keys = t[3] if len(t) > 3 else t[1]
        types = set(self.impls) | set(self.impl_keys)
        return sorted(tn for tn in types if self.implements_all(tn, keys))

    def arg_members(self, t):
        """The types an argument of this type can hold, one per method it can reach: a union's members, an `any I`'s implementing
        types; None when the argument has one type."""
        if self.is_union_t(t):
            return t[1].split(" | ")
        return self.any_members(t)

    def implements_all(self, t, names):
        """Whether the concrete type t (a name, or ("named", name)) implements every interface in names, each written with its
        arguments where it has them (`Get[Int]`)."""
        nm = t[1] if t.__class__ is tuple else t
        if not isinstance(nm, str):
            return False
        return all(i in self.impls.get(nm, ()) or i in self.impl_keys.get(nm, ()) for i in names)

    def has_union(self, ats):
        return any(self.arg_members(t) is not None for t, _c in ats)

    def call_entries(self, args, types, piped=None, trailing=None):
        """The entries of one overloaded call, in argument order: a piped value first (or at a `&` placeholder), then each
        argument with its label and mode, then the trailing function. `types` is each argument's type, None when unknown."""
        ph = [i for i, a in enumerate(args) if a.expr.__class__ in (PH, Slot)] if piped is not None else []
        ents = []
        if piped is not None and not ph:
            ents.append(_Entry(None, None, piped))
        for i, a in enumerate(args):
            t = piped if (ph and i == ph[0]) else types[i]
            ents.append(_Entry(a.label, a.mod, t if t is not None else self.literal_type(a)))
        if trailing is not None:
            ents.append(_Entry(None, None, None, len(trailing.params or []) if trailing.__class__ is Lambda else -1, True))
        return ents

    def bind_args(self, fd, ents):
        """The parameter index each entry fills in `fd`, or None when the entries do not fill its parameters exactly. Positional
        entries fill the leading parameters in order, a labeled entry the parameter of its name, and the trailing function the one
        parameter left over. A `ref` or `move` argument must meet a parameter with the same mode."""
        ps = fd.params or []
        if len(ps) != len(ents):
            return None
        idx = [None] * len(ents)
        k = 0
        for i, e in enumerate(ents):
            if e.label is None and not e.trail:
                idx[i] = k
                k += 1
        taken = {j for j in idx if j is not None}
        for i, e in enumerate(ents):
            if e.label is not None:
                js = [j for j, p in enumerate(ps) if p.name == e.label]
                if len(js) != 1 or js[0] in taken:
                    return None
                idx[i] = js[0]
                taken.add(js[0])
        for i, e in enumerate(ents):
            if e.trail:
                rest = [j for j in range(len(ps)) if j not in taken]
                if len(rest) != 1:
                    return None
                idx[i] = rest[0]
                taken.add(rest[0])
        if len(taken) != len(ents):
            return None
        for e, j in zip(ents, idx):
            if (e.mod or None) != (ps[j].mod or None):
                return None
        return idx

    def entry_fits(self, p, e):
        if e.trail:
            pt = self.ty_of_type(p.type)
            return pt.__class__ is tuple and len(pt) > 1 and pt[0] == "fn" and (e.arity == -1 or len(pt[1]) == e.arity)
        if e.t is None:
            return True
        keys = self.any_keys(p.type) if p.type.__class__ is TAny else None
        if keys is not None:
            return self.implements_all(e.t, keys)           # an `any I` parameter takes every type that implements I
        return self.param_fits(p.type, e.t)

    def most_specific(self, fits):
        def pos_narrower(x, y):
            if tshow(self.ty_of_type(x.type)) == tshow(self.ty_of_type(y.type)):
                return True
            keys = self.any_keys(y.type) if y.type.__class__ is TAny else None
            if keys is not None and x.type.__class__ is not TAny:
                return self.implements_all(type_key(x.type), keys)      # a concrete type is narrower than an `any I` it implements
            if x.type.__class__ is TAny and y.type.__class__ is not TAny:
                return False                                            # and an `any I` is never narrower than a concrete type
            return tys.compatible(self.ty_of_type(y.type), self.ty_of_type(x.type))

        def narrower(a, b):
            return all(pos_narrower(x, y) for x, y in zip(a.params, b.params))
        best = [fd for fd in fits if all(fd is o or narrower(fd, o) for o in fits)]
        return best[0] if len(best) == 1 else None

    def fitting(self, name, ents):
        """(the methods of `name` that take these entries, the most specific of them or None). No error is reported here."""
        fits = []
        for fd in self.overloads[name]:
            idx = self.bind_args(fd, ents)
            if idx is not None and all(self.entry_fits(fd.params[j], e) for e, j in zip(ents, idx)):
                fits.append(fd)
        return fits, (self.most_specific(fits) if fits else None)

    def shown_arg(self, t):
        """An argument's type as the program writes it: a union's members, an `any I`, or the checker's own name."""
        if self.is_union_t(t):
            return t[1]
        if t.__class__ is tuple and len(t) > 1 and t[0] == "any" and t[1]:
            return "any " + " + ".join(t[3] if len(t) > 3 else t[1])
        return tshow(t) if t is not None else "?"

    def shown_entry(self, e):
        if e.trail:
            return "function"
        s = tshow(e.t) if e.t is not None else "?"
        return f"{e.label}: {s}" if e.label is not None else s

    def union_dispatch(self, n, name, args, ats, sc):
        """A call of an overloaded name with a union-typed argument: every combination of the union's members must have a method.
        The call becomes nested `when`s, one per union argument, narrowing each to its member, and each leaf calls the method for
        that combination, with the same labels, modes and trailing function. Returns the call's type, or None when no argument is a union."""
        opts = [self.arg_members(t) for t, _c in ats]
        if not any(o is not None for o in opts) or len(opts) != len(args):
            return None
        upos = [i for i, o in enumerate(opts) if o is not None]
        missing = None
        for combo in itertools.product(*[opts[i] if opts[i] is not None else [None] for i in range(len(args))]):
            types = [(self.member_type(m) if m is not None else ats[i][0]) for i, m in enumerate(combo)]
            _fits, best = self.fitting(name, self.call_entries(args, types, None, n.trailing))
            if best is None:
                missing = (combo, types)
                break
        if missing is not None:
            combo, types = missing
            shown = ", ".join(tshow(t) if t is not None else "?" for t in types)
            who = ", ".join(f"argument {i + 1} is {self.shown_arg(ats[i][0])}" for i in range(len(args)))
            self.err(n.line, f"`{name}(...)` at this line can reach ({shown}), which has no method: " + who
                     + f"\n  add a method for ({shown}), or narrow the union argument with `when` first")
            return None, None
        bind = {i: f"dispatch_u{i}" for i in upos}

        def build(k, chosen):
            if k == len(upos):
                types = [(self.member_type(chosen[i]) if i in chosen else ats[i][0]) for i in range(len(args))]
                _fits, fd = self.fitting(name, self.call_entries(args, types, None, n.trailing))
                leaf_args = [Arg(args[i].label, Name(bind[i], line=n.line) if i in bind else copy.deepcopy(args[i].expr),
                                 args[i].mod, line=n.line) for i in range(len(args))]
                trail = copy.deepcopy(n.trailing) if n.trailing is not None else None
                return Call(Name(fd.name, line=n.line), leaf_args, trail, None, None, None, None, line=n.line)
            i = upos[k]
            arms = []
            for m in opts[i]:
                arms.append(Arm([PAs(bind[i], PCon([m], []), line=n.line)], None, build(k + 1, {**chosen, i: m}), line=n.line))
            if self.any_members(ats[i][0]) is not None:
                arms.append(Arm([PWild(line=n.line)], None, TodoE(None, line=n.line), line=n.line))     # every type that can be held has an arm above
            return WhenE(args[i].expr, arms, line=n.line)
        tree = build(0, {})
        n.dispatch = tree                       # the interpreter runs this instead of the call
        return self.ev(tree, sc)[0], None

    def pick_overload(self, name, n, args, ats, piped=None, trailing=None):
        """The overload of `name` that a call runs, or None (an error is reported). A piped value goes to a `&` placeholder, or in
        front; labeled arguments go to the parameters of those names; `ref`/`move` must match the parameter's mode; a trailing
        function is the last argument. An argument fits a parameter of the same type (exactly: a literal `Int` does not fit an
        `Int8` parameter, so `f(1, 2)` is not ambiguous between `Int` and `Int8`)."""
        ents = self.call_entries(args, [t for t, _c in ats], piped, trailing)
        fits, best = self.fitting(name, ents)
        shown = ", ".join(self.shown_entry(e) for e in ents)
        if not fits:
            lines = "".join(f"\n    {shown_name(fd.name)}   line {fd.line}" for fd in self.overloads[name])
            self.err(n.line, f"no method of `{name}` takes ({shown})\n  methods of `{name}`:{lines}\n  add a method for ({shown}), or pass a different type")
            return None
        if best is None:
            lines = "".join(f"\n    {shown_name(fd.name)}   line {fd.line}" for fd in fits[:2])
            self.err(n.line, f"`{name}` is ambiguous for ({shown}): these methods fit equally well:{lines}\n  add a method for the exact types to settle it, or narrow one of them")
            return None
        return best

    def collect(self, st):
        c = st.__class__
        if c is TupleDecl:
            self.tuples[st.name] = st
            self.globals.add(st.name)
            self.check_derivs(st)
        elif c is EnumDecl:
            if st.name == "Option" and self.enums.get("Option") is getattr(self, "prelude_option", None):
                for cn in ("Some", "None"):                       # a program's own `Option` replaces the prelude's, cases and all
                    self.cases.pop(cn, None)
            self.enums[st.name] = st
            self.globals.add(st.name)
            self.check_derivs(st)
            if getattr(st, "tparams", None):
                for cs in st.cases or []:
                    self.case_vars(st, cs)                          # reports a one-letter variable the case doesn't declare
            for cs in st.cases or []:
                self.cases.setdefault(cs.name, []).append(st.name)
                self.globals.add(cs.name)
        elif c is FnDecl:
            self.fns[st.name] = [st]
            self.globals.add(st.name)
            if "pattern" in (st.flags or ()):
                self.recs[st.name] = st
        elif c is FnGroup:
            self.fns[st.name] = list(st.clauses or [])
            self.globals.add(st.name)
        elif c is ForeignDecl:
            for hname, closer, _ln in st.handles or []:
                self.handle_types[hname] = closer
                self.globals.add(hname)
            for d in st.fns:
                self.fns[d.name] = [d]
                self.globals.add(d.name)
                self.foreign_ids.add(id(d))
            for d in st.fns:
                if self.handle_ret(d.ret):
                    self.handle_makers.add(d.name)
        elif c is AliasDecl:
            self.aliases[st.name] = st
            self.globals.add(st.name)
        elif c is UnitDecl:
            self.declare_unit(st)
        elif c is IfaceDecl:
            self.globals.add(st.name)
            self.ifaces.add(st.name)
            self.iface_decls[st.name] = st
        elif c is ImplDecl:
            iname, tname = _tn(st.iface), _tn(st.target)
            if iname == "Hashable":
                self.err(st.line, "`Hashable` can only be derived: write `deriving eq, hash` in the header of `%s`" % tname)
            for m in st.members or []:
                if m.__class__ is AliasDecl and tname:
                    self.assoc[(tname, m.name)] = m.type          # `type Item = String` in an impl
            if iname and tname:
                if not st.tparams and st.iface.__class__ is TName and st.target.__class__ is TName:
                    full = ".".join(st.target.path)
                    key = (".".join(st.iface.path), full)
                    seen = self.__dict__.setdefault("impl_seen", set())
                    if key in seen or iname in self.impls.get(full, ()) and "." in full:
                        self.err(st.line, f"`{key[1]}` already implements `{key[0]}`; a second impl would change what existing code means, "
                                          "so delete this one")
                    seen.add(key)
                if getattr(st, "origin", None) is not None:
                    self.add_impl(tname, iname, "blanket", origin=st.origin)
                else:
                    self.add_impl(tname, iname, "explicit", type_key(st.iface) if st.iface.__class__ is TName else None)
            elif tname:
                g0 = st.target.groups[0][0] if st.target.__class__ is TName and st.target.groups and st.target.groups[0] else None
                if g0.__class__ is TName and g0.path and (g0.path[-1] in self.enums or g0.path[-1] in self.tuples):
                    self.add_impl(g0.path[-1], tname, "explicit")      # `impl Monad[Option]:` is an impl of the constructor `Option`
                # an inherent impl that defines `<` or `==` makes the type Ordered or Equatable
                for m in st.members or []:
                    nm = getattr(m, "name", None)
                    if nm == "<":
                        self.add_impl(tname, "Ordered", "inherent")
                    elif nm == "==":
                        self.add_impl(tname, "Equatable", "inherent")
        elif c is ImportDecl:
            self.globals.add(st.alias or st.pkg[-1])
            from .stdpkg import find_std, gc_only, refusal
            from .values import GC
            if not GC[0] and gc_only(find_std(st.pkg), st.pkg) and not self.has_local_pkg(st.pkg):
                self.err(st.line, refusal(st.pkg))
            for nm in st.names or []:
                self.globals.add(nm)
            self.import_signatures(st)
        elif c is UsingDecl:
            if st.name:
                self.globals.add(st.name)
                self.top_using_names.add(st.name)
        elif c is Assign:
            for nm in self.pat_names(st.targets):
                self.globals.add(nm)

    # ------------------------------------------------------------ types
    def const_int(self, e):
        c = e.__class__
        if c is Name:
            v = getattr(self, "_csc", None)
            v = v.find(e.name) if v is not None else None
            return v.cv if v is not None else None
        if c is IntLit and not e.suffix:
            return e.v
        if c is IntLit:
            return e.v
        if c is Unary and e.op == "-":
            v = self.const_int(e.e)
            return -v if v is not None else None
        if c is Call:
            v = const_eval(e, {})
            return v if isinstance(v, int) and not isinstance(v, bool) else None
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.const_int(e.l), self.const_int(e.r)
            if a is None or b is None:
                return None
            return a + b if e.op == "+" else a - b if e.op == "-" else a * b
        return None

    BUILTIN_GENERICS = {"Seq": 1, "MultiArray": 1, "List": 1, "Array": 1, "Dict": 2, "Set": 1, "Result": 2, "Stream": 1, "Ring": 1, "Atom": 1, "Future": 1, "ChanR": 1, "ChanW": 1, "FutureR": 1, "FutureW": 1}

    SESSION_DUAL = {"Send": "Recv", "Recv": "Send", "Pick": "Offer", "Offer": "Pick"}

    def dual_ty(self, t):
        """The type of the other end of a conversation: `Send` and `Recv` swap, `Pick` and `Offer` swap, and what follows is dualled too
        (`End` is its own dual).  A part not yet known stays unknown."""
        if t.__class__ is not tuple or len(t) < 2:
            return t
        head = str(t[1]).rsplit(".", 1)
        base, pre = head[-1], (head[0] + ".") if len(head) == 2 else ""
        if t[0] == "app" and base in self.SESSION_DUAL:
            return ("app", pre + self.SESSION_DUAL[base], tuple(self.dual_ty(x) if i == len(t[2]) - 1 or base in ("Pick", "Offer") else x
                                                              for i, x in enumerate(t[2])))
        return t

    def ty_of_type(self, t, depth=0, keep=None, top=True):
        r = self._ty_of_type0(t, depth, keep, top)
        if r.__class__ is tuple and len(r) == 3 and r[0] == "app" and str(r[1]).rsplit(".", 1)[-1] == "Peer" and len(r[2]) == 1 \
                and r[2][0].__class__ is tuple and r[2][0][0] == "app":
            return self.dual_ty(r[2][0])               # `session.Peer[Client]` is the type of the other end of `Client`
        return r

    def _ty_of_type0(self, t, depth=0, keep=None, top=True):
        """The checker's type for a written type.  `keep` names type parameters to return as ("param", n) (a callee's own);
        the enclosing function's parameters show only inside an application, so a bare `T` stays unknown."""
        if t is None or depth > 8:
            return None
        c = t.__class__
        if c is TUnit:
            return "Unit"
        if c is TStatic:
            return self.ty_of_type(t.inner, depth + 1, keep, top)
        if c is TExpr:
            return self.type_num(t.expr, depth, keep)
        if c is TBound:
            return ("bound", ("pvar", t.name), (t.iface,) + tuple(t.also or []))
        if c is TFn:
            ps = tuple(self.ty_of_type(p[1] if isinstance(p, tuple) else p, depth + 1, keep, False) for p in (t.params or []))
            ft = ("fn", ps, self.ty_of_type(t.ret, depth + 1, keep, False) if t.ret is not None else "Unit")
            if t.caps is not None:           # `(Int) -> Int with (Int)`: a closure type, by the types it captures
                ft += (tuple(sorted(tys.show(self.ty_of_type(x, depth + 1, keep, False)) for x in t.caps)),)
            return ft
        if c is TTuple and any(lab == "..." and ft is None for lab, ft in t.items):
            fields = [(lab, ft) for lab, ft in t.items if not (lab == "..." and ft is None)]
            if any(lab is None or lab == "..." for lab, _ft in fields):
                return None                       # `(String, ...)`: an open tuple type names its fields; reported where it is declared
            return ("rowtup", tuple(self.ty_of_type(ft, depth + 1, keep, False) for _l, ft in fields),
                    tuple(self.tuple_label(lab, keep) for lab, _ft in fields))
        if c is TTuple:
            items = tuple(("spread", self.ty_of_type(ft, depth + 1, keep, False)) if lab == "..." else
                          self.ty_of_type(ft, depth + 1, keep, False) for lab, ft in t.items)
            labs = tuple(None if lab == "..." else self.tuple_label(lab, keep) for lab, ft in t.items)
            return ("tup", items, labs) if any(l is not None for l in labs) else ("tup", items)
        if c is TApp:
            from .typelam import reduce_app, TypeLambdaError
            try:
                return self.ty_of_type(reduce_app(t), depth + 1, keep, top)
            except TypeLambdaError:
                return None
        if c is TName and len(t.path) == 2 and ".".join(t.path) in self.pkg_types:
            return self.ty_of_type(TName([".".join(t.path)], t.groups, line=getattr(t, "line", 0)), depth, keep, top)
        if c is TName and len(t.path) == 2 and not t.groups:
            return self.assoc_type(t.path[0], t.path[1], keep)
        if c is TName and len(t.path) == 2 and not t.groups:
            dn = ".".join(t.path)                        # `pkg.Meters`: an opaque type another package exports keeps its name
            al = self.aliases.get(dn)
            if al is not None and al.kind == "opaque" and not al.tparams:
                return ("named", dn)
            return None
        if c is not TName or len(t.path) != 1:
            return None
        n = t.path[0]
        if n in self.pv and not t.groups:
            return ("pvar", n)
        if keep and n in keep:
            if not t.groups:
                return ("param", n)
            g0 = t.groups[0] if isinstance(t.groups[0], list) else [t.groups[0]]
            return ("appv", n, tuple(self.ty_of_type(x, depth + 1, keep, False) for x in g0))
        if n in self.fn_tparams:
            return None if t.groups else ("rigid", n)
        if n == "Seq" and not self.sig_mode and n not in self.tuples and n not in self.enums and n not in self.aliases \
                and n not in self.iface_decls:
            return None                                 # written in a program it is already an error, so leave it unknown
        app = self.app_type(t, n, depth, keep)
        if app is not None:
            return app
        if n in INTS or n in ("Double", "Float"):
            q = self.qty_from_groups(t, n, keep)
            if q is not None:
                return q
        if n in INTS:
            g = t.groups
            if g and g[0] and n != "BigInt":
                x = g[0][0] if isinstance(g[0], list) else g[0]
                if x.__class__ is TExpr and x.expr.__class__ is RangeE:
                    lo, hi = self.const_int(x.expr.lo), self.const_int(x.expr.hi)
                    if lo is not None and hi is not None:
                        return ("bounded", lo, hi if x.expr.incl else hi - 1)
            if n == "BigInt":
                bk = self.big_key(t)
                return tys.Sized(bk) if bk else "Int"
            return tys.Sized(n) if n in self.INTW and n != "Int" else "Int"
        if n in ("Double", "Float"):
            return "Float"
        if n in ("String", "Bool", "Char", "Unit", "Decimal"):
            return n
        if n in self.RES_NAMED and not t.groups and n not in self.tuples \
                and n not in self.enums and n not in self.aliases:
            return ("named", n)
        if n == "Secret" and n not in self.tuples and n not in self.enums and n not in self.aliases:
            return ("secret",)
        if n in self.aliases:
            a = self.aliases[n]
            if a.kind == "alias" and not a.tparams:
                return self.ty_of_type(a.type, depth + 1)
            if a.kind == "opaque" and not a.tparams:
                return ("named", n)
            return None
        if n in self.tuples and not self.tuples[n].tparams:
            return ("named", n)
        if n in self.enums and not self.enums[n].tparams:
            return ("named", n)
        return None

    def qty_from_groups(self, t, n, keep=None):
        """`Double[m/s]` or `Int[m]`: a number with a unit, when the argument spells declared units."""
        g = t.groups
        if not (g and g[0]) or n == "BigInt" or (not self.unit_dims and n not in ("Double", "Float")):
            return None
        x = g[0][0] if isinstance(g[0], list) else g[0]
        if x.__class__ is TName and len(x.path) == 1 and not x.groups:
            pairs = [(x.path[0], 1)]
        elif x.__class__ is not TExpr or x.expr.__class__ is RangeE:
            return None
        else:
            pairs = units.from_expr(x.expr)
        if not pairs:
            return None
        uvar = lambda nm: nm not in self.unit_dims and (nm in self.fn_tparams or bool(keep and nm in keep))
        if n in ("Double", "Float") and any(uvar(nm) for nm, _e in pairs) and all(nm in self.unit_dims or uvar(nm) for nm, _e in pairs):
            d = ()                                  # `Double[U]` in a generic function: `U` stands for a unit, written `'U` inside the dimension
            for nm, e in pairs:
                d = units.mul(d, units.power(self.unit_dims[nm] if nm in self.unit_dims else (("'" + nm, 1),), e))
            return self.qty_type("Float", d)
        if not all(nm in self.unit_dims for nm, _e in pairs):
            if n in ("Double", "Float") and not self.sig_mode:
                bad = next(nm for nm, _e in pairs if nm not in self.unit_dims)
                self.err(getattr(t, "line", 0) or self.cur_line, f"`{bad}` is not a unit: declare it with `unit {bad}` before writing `{n}[{bad}]`")
            return None
        if n not in ("Double", "Float") and self.whole_scale_error(pairs, "/".join(nm if e == 1 else f"{nm}^{e}" for nm, e in pairs), getattr(t, "line", 0) or self.cur_line):
            return None
        return self.qty_type("Float" if n in ("Double", "Float") else "Int", self.dims_of(pairs, 0))

    def any_names(self, t):
        """The interfaces of an `any A + B` as a tuple of names, when every one is declared in this program; else None."""
        names = tuple(_tn(x) for x in [t.iface] + list(t.also or []))
        return names if all(nm in self.iface_decls for nm in names) else None

    def check_any_args(self, n, fn, args, ats):
        """A call to a function whose parameter is `any A + B` (or `any A`): a known argument type must implement every interface."""
        decls = self.fns.get(fn.name)
        if not decls or len(decls) != 1:
            return
        d = decls[0]
        for p, a, (t, _c) in zip(d.params or [], args, ats):
            if p.type.__class__ is not TAny or t is None:
                continue
            t = self.base(t)
            if t.__class__ is tuple and t[0] == "any":
                missing = [i for i in [_tn(p.type.iface)] + [_tn(x) for x in p.type.also or []] if i not in t[1]]
            else:
                missing = [i for i in [_tn(p.type.iface)] + [_tn(x) for x in p.type.also or []] if self.implements(t, i) is False]
            if missing:
                want = " + ".join([_tn(p.type.iface)] + [_tn(x) for x in p.type.also or []])
                self.err(n.line, f"`{tshow(t)}` doesn't implement `{missing[0]}`, which `any {want}` needs for `{p.name}`")

    BUILTIN_IFACE_SRC = (
        "interface Show\n  fn show(self) String\n"
        "interface Read\n  static fn read(text String) Result[Self, Error]\n"
        "interface Equatable\n  fn ==(self, other Self) Bool\n"
        "interface Ordered\n  fn <(self, other Self) Bool\n"
        "interface Addable\n  fn +(self, other Self) Self\n  static fn zero() Self\n"
        "interface Numeric\n  fn -(self, other Self) Self\n  fn *(self, other Self) Self\n  fn /(self, other Self) Self\n  static fn one() Self\n")

    def interface_known(self, name):
        """True when `name` (written without a package) is an interface the program, the prelude or the checker knows."""
        from .decls import PRELUDE_IFACES
        if name in self.iface_decls or name in PRELUDE_IFACES or name in self.builtin_ifaces() or name in ("Has", "Monoid", "Semigroup", "Dynable", "MonadCont", "MonadError", "MonadReader", "MonadState",
                                                                                       "MonadTrans", "MonadWriter"):
            return True
        return name in self.aliases or name in self.tuples or name in self.enums          # a bound may also name a type alias

    def check_iface_names(self, ifaces, line, where):
        if any(st.__class__ is ImportDecl for st in getattr(self, "prog_stmts", None) or ()):
            return                                               # an imported name may be an interface this file does not declare
        for t in ifaces:
            if t.__class__ is TName and len(t.path) == 1 and t.path[0] not in self.pv and not self.interface_known(t.path[0]):
                self.err(getattr(t, "line", 0) or line, f"unknown interface `{t.path[0]}`{where}")

    def builtin_ifaces(self):
        """The built-in interfaces that no source declares, as parsed declarations, so an `impl` of one can leave its types out."""
        t = Checker.__dict__.get("_builtin_ifaces")
        if t is None:
            from .parser import parse_program
            t = {d.name: d for d in parse_program(self.BUILTIN_IFACE_SRC).stmts if d.__class__ is IfaceDecl}
            Checker._builtin_ifaces = t
        return t

    def fill_impl_sigs(self, stmts):
        """An `impl` member may leave out the parameter types and the result type its interface already fixes: `fn info(self, msg)`.
        They are copied from the interface's member, with `Self` and the interface's own type parameters replaced."""
        import copy

        def sub(t, mp):
            if t.__class__ is TName and not t.groups and len(t.path) == 1 and t.path[0] in mp:
                return copy.deepcopy(mp[t.path[0]])
            if isinstance(t, list):
                return [sub(x, mp) for x in t]
            if isinstance(t, tuple):
                return tuple(sub(x, mp) for x in t)
            if hasattr(t, "_fields"):
                n = copy.copy(t)
                for f in t._fields:
                    setattr(n, f, sub(getattr(t, f), mp))
                return n
            return t
        for st in stmts:
            if st.__class__ is not ImplDecl or st.iface is None or st.iface.__class__ is not TName or not st.iface.path:
                continue
            for m in st.members or []:
                if m.__class__ is not FnDecl or m.body is None:
                    continue
                untyped = [p for p in m.params or [] if p.name and p.name != "self" and p.type is None and not p.variadic]
                found = self.iface_member(st.iface.path[-1], m.name)
                user_iface = found is not None
                d = self.iface_decls.get(st.iface.path[-1])
                if found is None:
                    d = self.builtin_ifaces().get(st.iface.path[-1])
                    found = next(((x, set()) for x in (d.members if d else []) if x.__class__ is FnDecl and x.name == m.name), None)
                if found is None:
                    continue
                im = found[0]
                if not untyped and m.ret is not None and not user_iface:
                    continue
                mp = {"Self": st.target}
                args = st.iface.groups[0] if st.iface.groups else []
                for tp, a in zip(getattr(d, "tparams", None) or [], args):
                    mp[tp.name] = a
                ips, mps = list(im.params or []), list(m.params or [])
                if ips and ips[0].name == "self":
                    ips = ips[1:]
                if mps and mps[0].name == "self":
                    mps = mps[1:]
                if len(ips) != len(mps):
                    continue                                   # the arity check reports it
                if user_iface:
                    for ip, mpm in zip(ips, mps):
                        if ip.name and mpm.name and ip.name != mpm.name and ip.name != "self":
                            self.err(m.line, f"parameter `{mpm.name}` of `{m.name}` is called `{ip.name}` in interface `{st.iface.path[-1]}`: an impl keeps the interface's parameter names, so that a call is labeled the same way through the interface and on the type")
                for ip, mpm in zip(ips, mps):
                    if mpm.name and mpm.name != "self" and mpm.type is None and ip.type is not None:
                        mpm.type = sub(ip.type, mp)
                        if mpm.mod is None:
                            mpm.mod = ip.mod
                if m.ret is None and im.ret is not None:
                    m.ret = sub(im.ret, mp)

    def iface_member(self, iname, name, seen=None):
        """(the member's FnDecl, the associated-type names of its interface) for `name` in the interface or those it embeds."""
        seen = set() if seen is None else seen
        d = self.iface_decls.get(iname)
        if d is None or iname in seen:
            return None
        seen.add(iname)
        assoc = {m.name for m in d.members or [] if m.__class__ is AliasDecl}
        for m in d.members or []:
            if m.__class__ is FnDecl and m.name == name:
                return m, assoc
        for e in d.embeds or []:
            r = self.iface_member(_tn(e), name, seen)
            if r is not None:
                return r
        return None

    def any_fn_result(self, n, sc, fn, args):
        """`first_of(a)` where `fn first_of(c: any Container) c.Item` and a is itself a parameter typed `any`: the result is `a.Item`."""
        d = self.fns[fn.name][0]
        r = d.ret
        if r.__class__ is not TName or len(r.path) != 2 or r.groups or len(args) != len(d.params or []):
            return None
        for p, a in zip(d.params, args):
            if p.name == r.path[0] and p.type.__class__ is TAny and getattr(a, "expr", None).__class__ is Name:
                at = self.any_vars.get(sc.find(a.expr.name))
                if at is not None and at[1] == self.any_names(p.type):
                    return ("hid", at[2], r.path[1])
        return None

    def any_member_call(self, n, sc, fn, ats):
        """`a.m(args)` where a is a parameter typed `any I`: a member whose result or parameter is an associated type of I has the type
        `a.Item`, which belongs to this one value."""
        v = sc.find(fn.obj.name)
        at = self.any_vars.get(v) if v is not None else None
        if at is None:
            return NOANY
        found = next((f for f in (self.iface_member(i, fn.name) for i in at[1]) if f is not None), None)
        if found is None:
            return NOANY
        d, assoc = found
        if d.name not in ("==", "<"):
            for p in d.params or []:
                if p.type.__class__ is TName and p.type.path == ["Self"] and not p.type.groups:
                    msg = (f"`{fn.name}` takes a `Self`, so it can't be called on `{fn.obj.name}`, an `any {'`, `'.join(at[1])}` "
                           f"(its type is hidden, so the other value might not have the same type): write a generic function, "
                           f"`fn f[T {at[1][0]}](a T, b T)`, or branch on the concrete types with `when`")
                    if not any(x.line == n.line and x.msg == msg for x in self.diags):
                        self.err(n.line, msg)
                    break

        def mentions(t):
            if t.__class__ is not TName:
                return False
            if (len(t.path) == 1 and t.path[0] in assoc and not t.groups) or (len(t.path) == 2 and t.path[0] == "Self" and t.path[1] in assoc):
                return True
            return any(mentions(g) for grp in t.groups or [] for g in (grp if isinstance(grp, (list, tuple)) else [grp]))

        def own(t):
            if t.__class__ is TName and len(t.path) == 1 and t.path[0] in assoc and not t.groups:
                return ("hid", at[2], t.path[0])
            if t.__class__ is TName and len(t.path) == 2 and t.path[0] == "Self" and t.path[1] in assoc:
                return ("hid", at[2], t.path[1])
            if t.__class__ is TName and t.groups and mentions(t):
                # `Result[Item, Error]`, `Option[Item]`, `List[Item]`: the type with the hidden part put back in
                args = []
                for grp in t.groups:
                    for g in (grp if isinstance(grp, (list, tuple)) else [grp]):
                        args.append(own(g) if mentions(g) else self.ty_of_type(g))
                if any(x is None for x in args):
                    return None
                return ("app", t.path[-1], tuple(args))
            return None
        for p, (act, const) in zip(d.params or [], ats):
            exp = own(p.type) if p.type is not None else None
            if exp is not None and act is not None:
                self.compat(exp, self.base(act), const, n.line, "argument")
        r = own(d.ret) if d.ret is not None else None
        return r if r is not None else (None if d.ret is not None else NOANY)

    def assoc_type(self, base, member, keep):
        """`Names.Item` (a concrete type) is what its impl says; `C.Item` for a parameter stays symbolic until C is known."""
        if base in self.any_params:                        # a.Item for a parameter a: its own hidden type, or its concrete type's
            at = self.any_params[base]
            if at.__class__ is tuple and at[0] == "any":
                return ("hid", at[2], member)
            return self.assoc_of(at[1], member) if at.__class__ is tuple and at[0] in ("named", "app") else None
        if keep and base in keep:
            return ("tapp", "@" + member, (("param", base),))
        if base in self.fn_tparams:
            return ("tapp", "@" + member, (("rigid", base),))
        if base in self.pv:
            return ("tapp", "@" + member, (("pvar", base),))
        return self.assoc_of(base, member)

    def assoc_of(self, name, member):
        ast = self.assoc.get((name, member))
        if ast is None:
            return None
        saved, self.fn_tparams = self.fn_tparams, ()
        try:
            return self.ty_of_type(ast, 1, None, False)
        finally:
            self.fn_tparams = saved

    def tuple_label(self, lab, keep):
        """A field name in a tuple type.  Inside a type function's arms a name that is a parameter of the function or a variable of
        the pattern stands for a name (a string type), so `(K: T, ...Rest)` finds the field called by the type given for K."""
        if lab is None or lab == "_":
            return None
        if self.in_tfun:
            if keep and lab in keep:
                return ("param", lab)
            if lab in self.pv:
                return ("pvar", lab)
        return lab

    def unfold(self, t):
        """A declared tuple type as the labeled tuple of its fields (a generic one with its arguments filled in)."""
        td = self.tuples.get(t[1])
        if td is None or td.__class__ is not TupleDecl:
            return None
        keep = {tp.name for tp in td.tparams or []}
        binds = dict(zip([tp.name for tp in td.tparams or []], t[2])) if t[0] == "app" else {}
        if keep and t[0] != "app":
            return None
        saved, self.fn_tparams, self.in_tfun = self.fn_tparams, (), False
        try:
            items = [self.ty_of_type(f.type, 0, keep or None, False) for f in td.fields or []]
        finally:
            self.fn_tparams = saved
        r = ("tup", tuple(tys.subst_partial(i, binds) if i is not None and keep else i for i in items),
             tuple(f.name for f in td.fields or []))
        return r

    # ------------------------------------------------------------ type functions (`type F[T] = when T: ...`)
    def tfun(self, name):
        """(parameter names, scrutinee type, [(pattern, result)]) for a type function, built once from its declaration."""
        tf = self.tfuns.get(name)
        if tf is not None:
            return tf
        a = self.aliases[name]
        params = [tp.name for tp in a.tparams]
        self.tfuns[name] = tf = (params, None, [])         # entered first, so an arm that names the function itself finds it
        saved_pv, saved_tp, saved_tf = self.pv, self.fn_tparams, self.in_tfun
        self.fn_tparams = ()
        self.in_tfun = True
        try:
            keep = set(params)
            scrut = self.ty_of_type(a.type.scrut, 0, keep, False)
            arms = []
            for pat, res, guard in a.type.arms:
                self.pv = frozenset(self.pattern_vars(pat, keep))
                p = self.ty_of_type(pat, 0, keep, False)
                r = self.ty_of_type(res, 0, keep, False)
                arms.append((p, r, (guard, self.pv, keep) if guard is not None else None))
            self.tfuns[name] = tf = (params, scrut, arms)
        finally:
            self.pv, self.fn_tparams, self.in_tfun = saved_pv, saved_tp, saved_tf
        return tf

    def pattern_vars(self, pat, params):
        """The names a pattern binds: a bare name that is not a known type and not a parameter of the type function."""
        out = []

        def walk(x):
            c = x.__class__
            if c is TName:
                if len(x.path) == 1 and not x.groups:
                    nm = x.path[0]
                    if nm not in params and not self.known_type_name(nm) and nm not in out:
                        out.append(nm)
                for g in x.groups or []:
                    for y in g if isinstance(g, list) else [g]:
                        walk(y)
            elif c is TBound:
                if x.name not in params and x.name not in out:
                    out.append(x.name)
            elif c is TTuple:
                for lab, y in x.items:
                    if lab and lab not in ("...", "_") and lab not in params and lab not in out:
                        out.append(lab)
                    walk(y)
            elif c is TFn:
                for lab, y in x.params:
                    walk(y)
                walk(x.ret)
            elif c is TExpr and x.expr.__class__ is Name:
                nm = x.expr.name
                if nm not in params and nm not in out:
                    out.append(nm)
        walk(pat)
        return out

    def known_type_name(self, nm):
        return (nm in INTS or nm in ("Double", "Float", "String", "Bool", "Char", "Unit", "Decimal", "Secret") or nm in self.BUILTIN_GENERICS
                or nm in self.tuples or nm in self.enums or nm in self.aliases or nm in self.ifaces)

    def apply_tfun(self, name, args):
        return self.reduce_tapp(name, tuple(args))

    def reduce_tapp(self, name, args):
        """Apply the type function `name` to `args`: the first arm whose pattern matches gives the result.  When the argument is not
        known well enough to choose an arm the application stays symbolic (a type parameter) or unknown (None).  Each reduction costs
        one unit of fuel; a use that spends `tf_fuel` units is an error, so a type function that never ends cannot hang the checker."""
        if name.startswith("@"):
            base = args[0]
            if base is None:
                return None
            if tys._stuck(base) or any("pvar" in str(a) for a in args):
                return ("tapp", name, args)
            key = base if isinstance(base, str) else base[1] if base[0] in ("named", "app") else None
            return self.assoc_of(key, name[1:]) if key is not None else None
        if name not in self.aliases or self.aliases[name].type.__class__ is not TMatch:
            return None
        if any("pvar" in str(a) for a in args):
            return ("tapp", name, args)            # the arm is still being written down: leave the call as it is
        self.tf_depth += 1
        if self.tf_depth == 1:
            self.tf_steps = 0
            self.tf_trail = []
            self.tf_big = False
        try:
            self.tf_steps += 1
            self.tf_trail.append((name, args))
            big = sum(tys.tree_size(a) for a in args) > TF_MAX_NODES
            if self.tf_steps > self.tf_fuel or big:
                if self.tf_steps == self.tf_fuel + 1 or big and not self.tf_big:
                    self.tf_big = big
                    tail = "; ".join(f"{nm}[{', '.join(tys.show(a)[:40] for a in ar)}]" for nm, ar in self.tf_trail[-3:])
                    why = "grew past the size limit" if big else f"did not finish in {self.tf_fuel} reductions"
                    self.err(self.cur_line, f"type function `{name}` {why} (last: {tail}); "
                             f"it may call itself on a type that never gets smaller")
                return None
            params, scrut, arms = self.tfun(name)
            if len(args) != len(params):
                return None
            binds0 = dict(zip(params, args))
            sc = tys.subst(scrut, binds0)
            for pat, res, guard in arms:
                pb = {}
                r = tys.tmatch(tys.subst_partial(pat, binds0), sc, pb)
                if r == "yes" and guard is not None:
                    g = self.eval_guard(guard[0], {**binds0, **pb}, guard[1], guard[2])
                    if g is False:
                        continue
                    if g == "sym":
                        return ("tapp", name, args)
                    if g == "unk":
                        return None
                if r == "yes":
                    return tys.subst(res, {**binds0, **pb})
                if r == "unk":
                    return None
                if r == "sym":
                    return ("tapp", name, args)
            first = self.tf_trail[0] if self.tf_trail else (name, args)
            top = f"{first[0]}[{', '.join(tys.show(a) for a in first[1])}]"
            here = f"{name}[{', '.join(tys.show(a) for a in args)}]"
            if name == "Without" and len(args) == 2 and args[1].__class__ is tuple and args[1][0] == "slit":
                self.err(self.cur_line, f"`Without[..., \"{args[1][1]}\"]`: the tuple has no field `{args[1][1]}` to leave out"
                         + (f" (while working out `{top}`)" if top != here else ""))
                return None
            self.err(self.cur_line, f"no arm of `{name}` matches `{tys.show(sc)}`" + (f" (while working out `{top}`)" if top != here else ""))
            return None
        finally:
            self.tf_depth -= 1

    def type_call(self, name, vals):
        """A pure function of the program run on type-level numbers or strings (a guard such as `big(N)`)."""
        if CT[0] is None:
            return None
        r = CT[0].call(name, list(vals), self.cur_line)
        if not r:
            return None
        v = r[0]
        if isinstance(v, bool):
            return ("bool", v)
        return ("lit", v) if isinstance(v, int) else ("slit", v) if isinstance(v, str) else None

    def eval_guard(self, e, env, pv, keep):
        """The guard of an arm (`if N > 3`) under the arm's bindings: True, False, or "sym"/"unk" when a type it needs is not known yet."""
        c = e.__class__
        if c is AndE or c is OrE:
            a = self.eval_guard(e.l, env, pv, keep)
            if (c is AndE and a is False) or (c is OrE and a is True):
                return a
            b = self.eval_guard(e.r, env, pv, keep)
            if (c is AndE and b is False) or (c is OrE and b is True):
                return b
            for r in ("unk", "sym"):
                if r in (a, b):
                    return r
            return c is AndE
        if c is Call:
            t = self.guard_value(e, env, pv, keep)
            if t.__class__ is tuple and t[0] == "bool":
                return t[1]
            return tys._stuck(t) or "unk"
        if c is Unary and e.op == "not":
            a = self.eval_guard(e.e, env, pv, keep)
            return (not a) if a in (True, False) else a
        if c is Binary and e.op in ("==", "~=", "<", ">", "<=", ">="):
            a, b = self.guard_value(e.l, env, pv, keep), self.guard_value(e.r, env, pv, keep)
            if a is None or b is None:
                return "unk"
            sa, sb = tys._stuck(a), tys._stuck(b)
            if sa or sb:
                return "unk" if "unk" in (sa, sb) else "sym"
            if e.op in ("==", "~="):
                return (a == b) == (e.op == "==")
            if a.__class__ is tuple and b.__class__ is tuple and a[0] == b[0] == "lit":
                x, y = a[1], b[1]
                return {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[e.op]
            return "unk"
        self.err(self.cur_line, "a guard in a type function compares numbers or types with == ~= < > <= >=, and joins them with and, or, not")
        return "unk"

    def guard_value(self, e, env, pv, keep):
        saved, self.pv = self.pv, pv
        try:
            t = self.type_num(e, 0, keep)
        finally:
            self.pv = saved
        return tys.subst(t, env) if t is not None else None

    def check_tfun_decl(self, n):
        """A type function is built when it is declared (so its arms are read once); one that calls itself on a type that is not a piece
        of what it matched gets a warning, since only the fuel limit would stop it."""
        if n.type.__class__ is not TMatch or not n.tparams:
            return
        self.tfun(n.name)
        params, scrut, arms = self.tfuns[n.name]
        for pat, res, _g in arms:
            inside = set()
            self.collect_pvars(pat, inside, top=True)
            for call in self.self_calls(res, n.name):
                used = set()
                for a in call[2]:
                    self.collect_pvars(a, used, top=False)
                if not (used & inside) and not any(self.has_size_step(a) for a in call[2]):
                    self.diags.append(Diag(n.line, f"`{n.name}` calls itself on `{', '.join(tys.show(a) for a in call[2])}`, which is not a piece "
                                                   f"of what its arm matched, so it may not end (the checker stops it after {self.tf_fuel} reductions)", "warning"))
                    break

    def collect_pvars(self, t, out, top):
        if t.__class__ is not tuple:
            return
        if t[0] == "pvar":
            if not top:
                out.add(t[1])
            return
        if t[0] == "app":
            for a in t[2]:
                self.collect_pvars(a, out, False)
            if len(t) > 3 and t[3].__class__ is tuple:
                self.collect_pvars(t[3], out, False)
        elif t[0] in ("tup",):
            for a in t[1]:
                self.collect_pvars(a, out, False)
        elif t[0] == "spread":
            self.collect_pvars(t[1], out, False)
        elif t[0] == "fn":
            for a in t[1]:
                self.collect_pvars(a, out, False)
            self.collect_pvars(t[2], out, False)
        elif t[0] == "tapp":
            for a in t[2]:
                self.collect_pvars(a, out, False)
        elif t[0] == "sz":
            self.collect_pvars(t[2], out, False)
            self.collect_pvars(t[3], out, False)

    def self_calls(self, t, name, out=None):
        out = [] if out is None else out
        if t.__class__ is tuple:
            if t[0] == "tapp" and t[1] == name:
                out.append(t)
            if t[0] in ("app", "tapp"):
                for a in t[2]:
                    self.self_calls(a, name, out)
            elif t[0] == "tup":
                for a in t[1]:
                    self.self_calls(a, name, out)
            elif t[0] == "spread":
                self.self_calls(t[1], name, out)
            elif t[0] == "fn":
                for a in t[1]:
                    self.self_calls(a, name, out)
                self.self_calls(t[2], name, out)
        return out

    def has_size_step(self, t):
        return t.__class__ is tuple and t[0] == "app" and len(t) > 3 and t[3].__class__ is tuple and t[3][0] == "sz"

    def app_type(self, t, n, depth, keep):
        """("app", head, args) for `Box[Int]`, `List[T]`, a generic alias, or None when `t` is not an application the checker models."""
        g = t.groups or []
        if not g or not g[0]:
            return None
        first = g[0] if isinstance(g[0], list) else [g[0]]
        if n in self.aliases and getattr(self.aliases[n], "tparams", None):
            a = self.aliases[n]
            if a.type.__class__ is TMatch:
                if len(a.tparams) != len(first):
                    return None
                return self.apply_tfun(n, tuple(self.ty_of_type(x, depth + 1, keep, False) for x in first))
            if a.kind != "alias" or any(tp.holes for tp in a.tparams) or len(a.tparams) != len(first):
                return None
            binds = {tp.name: self.ty_of_type(x, depth + 1, keep, False) for tp, x in zip(a.tparams, first)}
            body = self.ty_of_type(a.type, depth + 1, {tp.name for tp in a.tparams}, False)
            return subst_t(body, binds)
        d = self.tuples.get(n) or self.enums.get(n)
        if d is not None:
            if not getattr(d, "tparams", None) or any(tp.holes for tp in d.tparams) or len(d.tparams) != len(first):
                return None
        elif n in self.BUILTIN_GENERICS and n not in self.aliases:
            if self.BUILTIN_GENERICS[n] != len(first):
                return None
        else:
            return None
        args = tuple(self.ty_of_type(x, depth + 1, keep, False) for x in first)
        if n == "Array" and len(g) > 1 and g[1]:
            x = g[1][0] if isinstance(g[1], list) else g[1]
            k = self.size_term(x, keep)
            if k is not None:
                return ("app", n, args, k)
        return ("app", n, args)

    def type_num(self, e, depth, keep):
        """A number written where a type goes: ("lit", n), or arithmetic on such numbers and on type functions (`1 + Length[Rest]`)."""
        c = e.__class__
        if c is IntLit:
            return ("lit", e.v)
        if c is StrLit and all(isinstance(p, str) for p in e.parts or []):
            return ("slit", "".join(e.parts or []))
        if c is Call:
            if CT[0] is None or CT[0].key_of(e.fn) is None \
                    or any(a.expr is None or getattr(a, "label", None) or getattr(a, "mod", None) for a in e.args or []):
                return None
            args = tuple(self.type_num(a.expr, depth, keep) for a in e.args or [])
            if any(a is None for a in args):
                return None
            return tys.subst_partial(("cfn", CT[0].key_of(e.fn), args), {})
        if c is Name:
            return self.ty_of_type(TName([e.name], [], line=0), depth + 1, keep, False)
        if c is GenApp and e.base.__class__ is Name:
            return self.ty_of_type(TName([e.base.name], list(e.groups), line=0), depth + 1, keep, False)
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.type_num(e.l, depth, keep), self.type_num(e.r, depth, keep)
            if a is None or b is None:
                return None
            if a[0] == "slit" and b[0] == "slit" and e.op == "+":
                return ("slit", a[1] + b[1])
            if a[0] == "lit" and b[0] == "lit":
                return ("lit", a[1] + b[1] if e.op == "+" else a[1] - b[1] if e.op == "-" else a[1] * b[1])
            return ("sz", e.op, a, b)
        return None

    def size_term(self, x, keep):
        """A size written in a type: an int, a size variable (a pattern variable, or a parameter of the type function or callee), or
        `N - 1` and the like; None when it is not worked out."""
        if x.__class__ is TName:
            if len(x.path) == 1 and not x.groups:
                nm = x.path[0]
                if nm in self.pv:
                    return ("pvar", nm)
                if keep and nm in keep:
                    return ("param", nm)
                v = self.consts.get(nm)
                if isinstance(v, int) and not isinstance(v, bool):
                    return v                       # a constant binding such as `N = fib(10)` used as a size
            elif len(x.path) == 1 and x.path[0] in self.aliases and getattr(self.aliases[x.path[0]], "type", None).__class__ is TMatch:
                r = self.ty_of_type(x, 0, keep, False)          # a type function that computes a number: Array[Int][Length[T]]
                return r[1] if r.__class__ is tuple and r[0] == "lit" else None
            return None
        if x.__class__ is not TExpr:
            return None
        k = self.const_int(x.expr)
        if k is not None:
            return k
        return self.size_expr(x.expr, keep)

    def size_expr(self, e, keep):
        c = e.__class__
        if c is Name:
            return self.size_term(TName([e.name], [], line=0), keep)
        if c is IntLit:
            return e.v
        if c is Call:
            return self.const_int(e)
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.size_expr(e.l, keep), self.size_expr(e.r, keep)
            if a is None or b is None:
                return None
            if a.__class__ is int and b.__class__ is int:
                return a + b if e.op == "+" else a - b if e.op == "-" else a * b
            return ("sz", e.op, a, b)
        return None

    @staticmethod
    def mentions_case_rigid(t):
        """True when `t` holds a type variable a GADT case introduced for the current arm (`A'`)."""
        if t.__class__ is tuple:
            if len(t) == 2 and t[0] == "rigid":
                return t[1].endswith("'")
            return any(Checker.mentions_case_rigid(x) for x in t)
        if t.__class__ is list:
            return any(Checker.mentions_case_rigid(x) for x in t)
        return False

    def apply_eq(self, t):
        """Inside a GADT arm a type parameter is known to be a particular type (`T` is `Int` in the `Num` arm)."""
        if t.__class__ is tuple and len(t) == 2 and t[0] in ("rigid", "param") and t[1] in self.tp_eq:
            return self.tp_eq[t[1]]
        return t

    @staticmethod
    def apart(x, y):
        """True when no choice of the type variables in `x` can make it the type `y`: their outer shapes differ (`(A, B)` against `String`)."""
        def head(t):
            if t.__class__ is str:
                return t
            if t.__class__ is tuple and t and t[0] in ("tup", "fn", "list"):
                return t[0]
            if t.__class__ is tuple and len(t) == 3 and t[0] == "app":
                return ("app", t[1])
            return None
        hx, hy = head(x), head(y)
        if hx is None or hy is None:
            return False
        if hx != hy:
            return True
        if hx in ("tup", "fn") or hx.__class__ is tuple:
            xs, ys = (x[1], y[1]) if hx != "fn" else (x[1], y[1])
            if hx.__class__ is tuple:
                xs, ys = x[2], y[2]
            return len(xs) == len(ys) and any(Checker.apart(a, b) for a, b in zip(xs, ys)) or len(xs) != len(ys)
        return False

    def gadt_impossible(self, enum, st):
        """The cases of a GADT whose result type cannot be the scrutinee's type (`Flag` for a `Value[Int]`), with their result types."""
        ed = self.enums.get(enum)
        out = {}
        if ed is None or not getattr(ed, "tparams", None) or st.__class__ is not tuple or st[0] != "app" or st[1] != enum:
            return out
        for c in ed.cases:
            if getattr(c, "ret", None) is None:
                continue
            ct = self.case_scheme(ed, c)[3]
            if ct.__class__ is not tuple or ct[0] != "app" or len(ct[2]) != len(st[2]):
                continue
            for x, y in zip(ct[2], st[2]):
                ok = lambda t: t is not None and not self.has_unsettled(t)
                if ok(y) and ((ok(x) and x != y) or (not ok(x) and self.apart(x, y))):
                    out[c.name] = ct             # a result type with variables of its own (`(A, B)`) is impossible too when no choice of them can match
                    break
        return out

    def case_bounds(self, p, st):
        """The bounds of a case's own type variables, under the arm's fresh names: in `Shown(v)` the `v` is an `A'` that is `Show`."""
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is not PCon or st.__class__ is not tuple or st[0] != "app" or st[1] not in self.enums:
            return {}
        cs = next((c for c in self.enums[st[1]].cases if c.name == p.path[-1]), None)
        return {tp.name + "'": tp for tp in (getattr(cs, "tparams", None) or []) if tp.bounds}

    def gadt_facts(self, p, st):
        """The type equations a pattern on a GADT value teaches: `Num(n)` on a `Value[T]` makes `T` an `Int`, and `Pair(a, b)` makes
        it `(A', B')` for the arm's own `A'` and `B'`."""
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is not PCon or st.__class__ is not tuple or st[0] != "app" or st[1] not in self.enums:
            return {}
        ed = self.enums[st[1]]
        tps = getattr(ed, "tparams", None)
        cs = next((c for c in ed.cases if c.name == p.path[-1]), None)
        if not tps or cs is None or getattr(cs, "ret", None) is None:
            return {}
        binds = self.case_env(ed, cs, st[2])
        rt = self.case_scheme(ed, cs)[3]
        out = {}
        if rt.__class__ is not tuple or len(rt[2]) != len(st[2]):
            return out
        for want, have in zip(rt[2], st[2]):
            if have.__class__ is tuple and len(have) == 2 and have[0] in ("rigid", "param"):
                wt = self.holes(want, binds)
                if wt is not None and not (wt.__class__ is tuple and wt[0] in ("rigid", "param") and wt[1] == have[1]):
                    out[have[1]] = wt
        return out

    def has_bound(self, name, act):
        """True when the type parameter `name` is bounded by `Has[X]` and `act` is `X` (written out: `Lit`, `Add[U]`)."""
        tp = self.tp_decl.get(name)
        if tp is None or act is None:
            return False
        text = tshow(act)
        for b in tp.bounds or []:
            if _tn(b) == "Has" and b.groups and b.groups[0]:
                if any(self.type_node_text(x).replace(" ", "") == text.replace(" ", "") for x in b.groups[0]):
                    return True
        return False

    def compat(self, exp, act, const, line, what="value"):
        """Report a mismatch between an expected and an actual type."""
        if getattr(self, "tp_eq", None):
            exp, act = self.apply_eq(exp), self.apply_eq(act)
        if exp is None or act is None or exp == act:
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and self.has_bound(exp[1], act):
            return                      # `U Has[Lit]`: a `Lit` is a `U`, since every language holding `U` holds `Lit`
        if exp.__class__ is tuple and exp[0] == "bounded":
            if act == "Int" or (act.__class__ is tuple and act[0] == "bounded"):
                if const is not None:
                    if not exp[1] <= const <= exp[2]:
                        self.err(line, f"`{const}` is out of range for `{tshow(exp)}`")
                elif act == "Int":
                    self.err(line, f"`Int` does not convert to `{tshow(exp)}`; use `cast[...]` or `try_cast[...]`")
                return
            if act in ("String", "Bool", "Char", "Float", "Decimal", "Unit") or (act.__class__ is tuple and act[0] in ("app", "tup", "fn")):
                hint = ": `try_cast` gives a `Result`, so handle it with `when`, `?` or `unwrap_or`" if act.__class__ is tuple and act[1:2] == ("Result",) else ""
                self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`{hint}")
                return
        if exp == "Int" and act.__class__ is tuple and act[0] == "bounded":
            return
        if exp == "Float" and act == "Int" and const is None:
            self.err(line, "`Int` does not convert to `Double` without loss (above 2^53 it rounds); write `cast[Double](x)`, or use a literal")
            return
        if exp == "Float" and act == "Decimal":
            self.err(line, "mismatched types: expected `Double`, found `Decimal`: a Decimal is exact and a Double is not, so convert on purpose (`cast[Double](d)`)")
            return
        if exp == "Float" and act == "Int":
            return
        if exp == "Decimal" and act == "Int":
            return
        if exp == "Decimal" and act == "Float":
            self.err(line, "mismatched types: expected `Decimal`, found `Double`: a Double is not exact, so convert on purpose (`cast[Decimal](x)`)")
            return
        if exp == "Int" and act == "Decimal":
            self.err(line, "mismatched types: expected `Int`, found `Decimal`: a Decimal is exact but has a scale, so convert on purpose (`cast[Int](d)`)")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == "coll" and act[0] == "coll":
            return
        if act.__class__ is tuple and act[0] == "overloads":
            if exp.__class__ is tuple and exp[0] == "fn" and not tys.params_in(exp) \
                    and not any(len(f[1]) == len(exp[1]) and (tys.match(f, exp, {}) if tys.params_in(f) else tys.compatible(exp, f)) for f in act[2]) \
                    and all(len(f[1]) == len(exp[1]) for f in act[2]):
                self.err(line, f"mismatched types: expected `{tshow(exp)}`, but no form of `{act[1]}` has that type")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == "fn" and act[0] == "fn" and tys.params_in(act) \
                and len(exp[1]) == len(act[1]) and not tys.params_in(exp):
            if tys.match(act, exp, {}):               # a generic function: its type parameters must stand for one type each
                return
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`")
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and act.__class__ is tuple and act[0] == "tup" \
                and not self.has_unsettled(act):
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`: a `{exp[1]}` is whatever type the caller passes, "
                           f"so a new tuple is not one (build it from the argument: `u.update ...` or `(...u, field: v)`)")
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and act.__class__ is tuple and act[0] in ("app", "named") \
                and (act[1] in self.tuples or act[1] in self.enums) and any(_tn(b) == "Has" for b in getattr(self.tp_decl.get(exp[1]), "bounds", None) or []):
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`: `{exp[1]}` is only known to hold what its `Has` bounds name, so add `Has[{tshow(act)}]`")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == act[0] == "tup" and len(exp) > 2 and len(act) > 2 \
                and all(l is not None for l in exp[2]) and all(l is not None for l in act[2]) and set(exp[2]) != set(act[2]) \
                and not any(x.__class__ is tuple and x and x[0] == "spread" for x in exp[1] + act[1]):
            extra, lack = [l for l in act[2] if l not in exp[2]], [l for l in exp[2] if l not in act[2]]
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`" + (f": it has the extra field{'s' if len(extra) > 1 else ''} "
                     f"`{'`, `'.join(extra)}`" if extra else "") + (f" and no `{'`, `'.join(lack)}`" if lack and extra else f": it has no `{'`, `'.join(lack)}`" if lack else "")
                     + ("; to accept any tuple with these fields, write the parameter as `(" + ", ".join(f"{l} {tshow(t)}" for l, t in zip(exp[2], exp[1])) + ", ...)`" if extra and not lack else ""))
            return
        if exp.__class__ is tuple and exp[0] == "rowtup":
            msg = self.row_fit(exp, act)
            if msg is None:
                return
            self.err(line, msg)
            return
        if exp.__class__ is tuple and exp[0] == "app" and exp[1] == "Stream" and len(exp[2]) == 1 and self.collection_elem(act) is not None:
            if tys.compatible(exp[2][0], self.collection_elem(act)[0]):
                return                  # every collection is a pipeline source, so it can be passed where a `Stream[T]` is declared
        if exp.__class__ is tuple and exp[0] in ("app", "fn", "tup", "param", "rigid") or act.__class__ is tuple and act[0] in ("app", "fn", "tup", "param", "rigid"):
            if tys.compatible(exp, act):
                return
        self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`" + self.layout_hint(exp, act))

    def collection_elem(self, act):
        """The element type, in a one-item tuple, when `act` is a plain collection (a `List`, `Array`, `Set`, `Ring`, `Dict` of pairs, `Option`, or `String` of characters)."""
        if act == "String":
            return ("Char",)
        if act.__class__ is tuple and act[0] == "app":
            if act[1] in tys.SEQ_HEADS and act[1] != "Stream" and len(act[2]) == 1:
                return (act[2][0],)
            if act[1] == "Option" and len(act[2]) == 1:
                return (act[2][0],)
            if act[1] == "Dict" and len(act[2]) == 2:
                return (("tup", (act[2][0], act[2][1])),)
        return None

    def row_fields(self, t):
        """{name: type} of a tuple type that names its fields: a labeled tuple type, an open one, or a declared (non-generic) tuple; else None."""
        if t.__class__ is not tuple:
            return None
        if t[0] in ("tup", "rowtup") and len(t) > 2 and t[2] and all(l is not None for l in t[2]) and not any(
                x.__class__ is tuple and x and x[0] == "spread" for x in t[1]):
            return dict(zip(t[2], t[1]))
        if t[0] == "named" and t[1] in self.tuples and not self.tuples[t[1]].tparams:
            fs = [f for f in self.tuples[t[1]].fields or [] if getattr(f, "name", None) not in (None, "...")]
            if len(fs) == len(self.tuples[t[1]].fields or []):
                return {f.name: self.ty_of_type(f.type) for f in fs}
        return None

    def type_without(self, n, t, key):
        """`without(r, "field")`: the tuple type of `r` with that field left out (`Without[R, "field"]` while `R` is a type parameter)."""
        if t is None:
            return None
        if t.__class__ is tuple and t[0] in ("rigid", "param", "rowtup"):
            if t[0] == "rowtup" and key not in t[2]:
                self.err(n.line, f"`without`: the tuple has no field `{key}`")
                return None
            return ("tapp", "Without", (t, ("slit", key)))
        have = self.row_fields(t)
        if have is None and t.__class__ is tuple and t[0] == "app" and t[1] in self.tuples and self.tuples[t[1]].tparams \
                and len(t[2]) == len(self.tuples[t[1]].tparams):
            td = self.tuples[t[1]]
            keep = {tp.name for tp in td.tparams}
            binds = {tp.name: a for tp, a in zip(td.tparams, t[2])}
            fs = [f for f in td.fields or [] if getattr(f, "name", None) not in (None, "...")]
            if len(fs) == len(td.fields or []):
                have = {f.name: tys.subst(self.ty_of_type(f.type, 0, keep), binds) for f in fs}      # a generic tuple, with its type arguments put in
        if have is None:
            if t.__class__ is str or (t.__class__ is tuple and t[0] in ("app", "fn")):
                self.err(n.line, f"`without` takes a tuple with named fields, found `{tshow(t)}`")
            return None
        if key not in have:
            self.err(n.line, f"`without`: `{tshow(t)}` has no field `{key}` (it has {', '.join('`' + k + '`' for k in have)})")
            return None
        labs = [k for k in have if k != key]
        return ("tup", tuple(have[k] for k in labs), tuple(labs))

    def row_fit(self, exp, act):
        """The error text when `act` has no place where the open tuple type `exp` (`(name String, ...)`) is expected, else None: the value
        must be a tuple (declared or not) that has every named field, with a type that fits."""
        if act is None or (act.__class__ is tuple and act[0] in ("param", "rigid", "unionv", "hid")):
            return None
        have = self.row_fields(act)
        if have is None:
            if act.__class__ is str or (act.__class__ is tuple and act[0] in ("app", "fn")):
                return f"mismatched types: expected a tuple with the fields `{self.row_show(exp)}`, found `{tshow(act)}`"
            return None
        for lab, ft in zip(exp[2], exp[1]):
            if lab not in have:
                return f"`{tshow(act)}` has no field `{lab}`, which `{self.row_show(exp)}` needs"
            if ft is not None and have[lab] is not None and not tys._arg_compat(ft, have[lab]):
                return f"the field `{lab}` is a `{tshow(have[lab])}`, but `{self.row_show(exp)}` needs a `{tshow(ft)}`"
        return None

    def row_show(self, t):
        return "(" + ", ".join(f"{l} {tshow(x)}" for l, x in zip(t[2], t[1])) + ", ...)"

    def layout_hint(self, exp, act):
        """Why two function types that print alike differ: one is written with a capture layout."""
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == act[0] == "fn" and len(exp) > 3 and len(act) > 3 and exp[3] != act[3]:
            if exp[3] and not act[3]:
                return f" (this function captures nothing, but the type is written `with ({', '.join(exp[3])})`)"
            if act[3] and not exp[3]:
                return f" (this closure captures ({', '.join(act[3])}), but the type has no `with`)"
        return ""

    # ------------------------------------------------------------ patterns
    def pat_names(self, p, out=None):
        out = [] if out is None else out
        if p is None:
            return out
        c = p.__class__
        if c is PBind:
            out.append(p.name)
        elif c is PAs:
            out.append(p.name)
            self.pat_names(p.pat, out)
        elif c is PRest:
            if p.name:
                out.append(p.name)
        elif c is PTuple:
            for _, q in p.items or []:
                self.pat_names(q, out)
        elif c is PCon:
            for _, q in p.args or []:
                self.pat_names(q, out)
        elif c is PBin:
            out.extend(e[1] for e in p.elems if e[0] == "field" and e[1])
        elif c is PStr:
            out.extend(x[0] for x in p.parts if not isinstance(x, str) and x[0] != "_")
        elif c is PTyped:
            self.pat_names(p.pat, out)
        return out

    def bind_pat(self, p, sc, ty=None, res=False):
        names = self.pat_names(p)
        for nm in names:
            sc.vars[nm] = Var(ty if p.__class__ is PBind else None, res, self.loop_depth)
        # `rx, tx = Chan[Int][1]()`, `Ok(x)` against a `Result`, `Circle(r)` against a `Shape`: each name gets the type of its place
        # in a value whose shape is known
        self.type_pat(p, sc, ty, res)

    def rec_decl(self, p):
        """The `pattern fn` a constructor pattern names, else None (a case or type of the same name wins)."""
        if p.__class__ is not PCon or len(p.path) != 1 or p.path[0] not in self.recs:
            return None
        nm = p.path[0]
        if nm in self.cases or nm in self.tuples or nm in self.enums or nm in self.aliases:
            return None
        return self.recs[nm]

    def has_rec(self, p):
        """True when the pattern calls a `pattern fn` anywhere: such a pattern can fail for any value, so it never covers a case."""
        c = p.__class__
        if c is PCon:
            return self.rec_decl(p) is not None or any(self.has_rec(q) for _l, q in p.args or [])
        if c is PAs or c is PTyped:
            return self.has_rec(p.pat)
        if c is PTuple:
            return any(self.has_rec(q) for _l, q in p.items or [])
        return False

    def int_wt(self, e, sc):
        """The written sized-integer type (`Int8`) an expression made of such variables and constants has, else None."""
        c = e.__class__
        if c is Name:
            v = sc.find(e.name)
            return v.inttype if v is not None and v.inttype else (tys.twt(v.ty) if v is not None else None)
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.int_wt(e.l, sc), self.int_wt(e.r, sc)
            return a or b
        if c is Unary and e.op == "-":
            return self.int_wt(e.e, sc)
        if c is IntLit and e.suffix in self.SUFFIX_TYPE:
            return self.SUFFIX_TYPE[e.suffix]
        if c is Field:
            td = self.wt_tuple_decl(e.obj, sc)
            for f in (td.fields if td is not None else None) or []:
                if f.name == e.name:
                    return self.written_int(f.type)
            return None
        if c is Call and e.fn.__class__ is Name and sc.find(e.fn.name) is None:
            ds = self.fns.get(e.fn.name)
            if ds and len(ds) == 1 and ds[0].ret is not None:
                return self.written_int(ds[0].ret)
            return None
        if c is Call and e.fn.__class__ is Name and len(e.args or []) == 1:
            v = sc.find(e.fn.name)
            return v.elwt if v is not None and v.elwt else None          # `xs(i)` of a `List[Int8]`
        return None

    def big_key(self, t):
        """The width key of a written `BigInt[n]` with a constant `n` (`BigInt[128]`), registered with its range the way `Int8` is;
        None for a `BigInt` with no width or a width that is not a constant, which the checker treats as `Int`."""
        if t.__class__ is not TName or t.path != ["BigInt"] or not t.groups or not t.groups[0]:
            return None
        x = t.groups[0][0] if isinstance(t.groups[0], list) else t.groups[0]
        if x.__class__ is not TExpr:
            return None
        bits = self.const_int(x.expr)
        if bits is None or bits <= 0 or bits % 64:
            return None
        k = "BigInt[%d]" % bits
        self.INTW.setdefault(k, (True, bits))
        self.FIT.setdefault(k, (-2 ** (bits - 1), 2 ** (bits - 1) - 1))
        return k

    def written_int(self, t):
        bk = self.big_key(t)
        if bk is not None:
            return bk
        if t.__class__ is TName and len(t.path) == 1 and not t.groups and t.path[0] in self.INTW \
                and t.path[0] not in self.tuples and t.path[0] not in self.aliases:
            return t.path[0]
        return None

    def elem_wt_of(self, t):
        """The written integer element type of `List[Int8]`, `Array[UInt8]`, `Ring[Int16]`, else None."""
        if t.__class__ is TName and len(t.path) == 1 and t.path[0] in ("List", "Array", "Ring") and t.groups and t.groups[0] \
                and len(t.groups[0]) == 1 and t.path[0] not in self.tuples and t.path[0] not in self.aliases:
            return self.written_int(t.groups[0][0])
        return None

    def wt_tuple_decl(self, e, sc):
        """The declaration of the tuple type a variable (or a field of one) has, when it is a written, non-generic tuple type."""
        if e.__class__ is Name:
            v = sc.find(e.name)
            ty = v.ty if v is not None else None
            name = ty[1] if ty.__class__ is tuple and len(ty) == 2 and ty[0] == "named" else None
        elif e.__class__ is Field:
            td = self.wt_tuple_decl(e.obj, sc)
            f = next((f for f in (td.fields if td is not None else None) or [] if f.name == e.name), None)
            name = f.type.path[0] if f is not None and f.type.__class__ is TName and len(f.type.path) == 1 and not f.type.groups else None
        else:
            return None
        td = self.tuples.get(name) if name else None
        return td if td is not None and not td.tparams else None

    # (signed, bits) of each sized integer type the checker tracks
    INTW = {"Int8": (True, 8), "Int16": (True, 16), "Int32": (True, 32), "Int64": (True, 64), "Int": (True, 64),
            "UInt8": (False, 8), "UInt16": (False, 16), "UInt32": (False, 32), "UInt64": (False, 64)}

    def int_fits(self, a, b):
        """Does every value of the integer type `a` fit in the integer type `b`?  (`Double` is the name `Double`.)"""
        if a == b:
            return True
        sa, ba = self.INTW[a]
        if b == "Double":
            return ba <= 32
        sb, bb = self.INTW[b]
        return (sa == sb and bb >= ba) or (not sa and sb and bb > ba)

    def width_assign(self, expr, sc, tnode, line, act=None):
        """A sized integer given to a place of another written width (`e Int8 = d` with `d Int16`, a `UInt8` passed as `Int8`): the same
        fits rule as arithmetic.  True when the value is settled here (fits a `Double`, or reported), so the caller skips the general check."""
        if tnode.__class__ is not TName or len(tnode.path) != 1 or tnode.path[0] in self.tuples or tnode.path[0] in self.aliases:
            return False
        w = self.int_wt(expr, sc) or tys.twt(act)
        if w is None or w not in self.INTW:
            return False
        if tnode.path[0] == "BigInt":
            want = self.big_key(tnode)
            if want is None:
                return False
        elif tnode.groups:
            return False
        else:
            want = tnode.path[0]
        if want in ("Double", "Float"):
            return want == "Double" and self.int_fits(w, "Double")
        if want not in self.INTW:
            return False
        self._csc = sc
        if self.int_fits(w, want) or self.const_int(expr) is not None and expr.__class__ is not Name:
            return False
        self.err(line, f"`{w}` does not convert to `{want}`: not every `{w}` fits, so write `cast[{want}](x)` (or `try_cast[{want}](x)` to check)")
        return True

    def check_num_mix(self, n, sc, lt, rt, a, b):
        """Mixed numbers: a value converts implicitly only when every value of its type fits the other side's type (Spec 3), so `Int8 + Int16`
        is an `Int16`, while `Int8 + UInt8`, `Int64 + UInt64` and `Int + Double` need a `cast`.  A literal takes the other side's type.
        Returns True after reporting an error."""
        if a not in ("Int", "Float") or b not in ("Int", "Float"):
            return False
        wl, wr = self.int_wt(n.l, sc) or tys.twt(lt), self.int_wt(n.r, sc) or tys.twt(rt)
        self._csc = sc
        lit = lambda x: x.__class__ is IntLit and not x.suffix or (x.__class__ is Unary and x.e.__class__ is IntLit and not x.e.suffix)
        if a == "Int" and b == "Int":
            if wl and wr and wl != wr and not (self.int_fits(wl, wr) or self.int_fits(wr, wl)):
                self.err(n.line, f"cannot apply `{n.op}` to `{wl}` and `{wr}`: neither type holds every value of the other, so convert one on purpose "
                                 f"with `cast` (to `{wl}`, `{wr}`, or a type that holds both)")
                return True
            return False
        if {a, b} == {"Int", "Float"}:
            ix, it, w = (n.l, lt, wl) if a == "Int" else (n.r, rt, wr)
            cv = self.const_int(ix) if ix.__class__ is not Name else None
            if lit(ix) or cv is not None:
                # a written integer that every Double holds exactly (|v| <= 2**53) widens; a larger one must be cast
                if cv is None or abs(cv) <= 2 ** 53:
                    return False
                self.err(n.line, f"cannot apply `{n.op}` to the literal {cv} and `Double`: it does not fit a `Double` exactly, "
                                 f"so convert on purpose (`cast[Double](...)`)")
                return True
            if it.__class__ is tuple and it[0] == "bounded":
                return False
            if w is not None and self.int_fits(w, "Double"):
                return False
            self.err(n.line, f"cannot apply `{n.op}` to `{tshow('Int' if w is None else w)}` and `Double`: an integer this wide does not fit a `Double` exactly, "
                             f"so convert on purpose (`cast[Double](x)`)")
            return True
        return False

    def rec_lit_check(self, q, t, line, nm):
        """A literal written where `pattern fn` `nm` finds a value of another scalar type can never match: `Matches("(?<n:Int>\\d+)", "x")`."""
        lit_ty = {IntLit: "Int", FloatLit: "Float", StrLit: "String", BoolLit: "Bool", CharLit: "Char"}
        if q.__class__ is PLit and t in self.SCAL:
            got = lit_ty.get(q.expr.__class__)
            if got is not None and got != t and not (t in ("Float", "Decimal") and got == "Int") and not (t in INTS and got == "Int"):
                self.err(line, f"the pattern `{nm}` finds a `{tshow(t)}` here, but a `{got}` is written: it can never match")
        elif q.__class__ is PTuple and t.__class__ is tuple and t[0] == "tup" and len(q.items or []) == len(t[1]):
            for (_l, x), y in zip(q.items, t[1]):
                self.rec_lit_check(x, y, line, nm)

    def rx_payload(self, fd, ps, items, line):
        """The regex package's `Matches("(?<y:Int>\\d+)-(\\w+)", (y, w))`: a regex written as a string literal is read here, so the patterns after it
        get the types its groups declare (`Int`, `Float`, `Bool`, else `String`; `Option` of that for a group that may not take part).
        Gives `(payload type, group count)`, or None when this call is not that form."""
        if fd.name not in self.rx_names:
            return None
        q = items[0] if items else None
        if q.__class__ is not PLit or q.expr.__class__ is not StrLit or any(not isinstance(x, str) for x in q.expr.parts):
            return None
        try:
            gs = rxtype.groups("".join(q.expr.parts))
        except rxtype.RxError as e:
            self.err(line, str(e))
            return (None, -1)
        ts = []
        for _name, kind, optional in gs:
            ts.append(("app", "Option", (kind,)) if optional else kind)
        names = [g[0] for g in gs]
        if not ts:
            return (None, 0)
        if len(ts) == 1:
            return (ts[0], 1)
        if all(names):
            return (("tup", tuple(ts), tuple(names)), len(ts))
        return (("tup", tuple(ts)), len(ts))

    def type_rec(self, p, sc, ty, res):
        """`Num(n)` where `Num` is a `pattern fn`: its leading arguments are values, the matched value has the type of its last parameter,
        and the patterns after the arguments match the payload of the `Option` it returns."""
        fd = self.rec_decl(p)
        ps = list(fd.params or [])
        lead = len(ps) - 1
        line = getattr(p, "line", 0) or self.cur_line
        items = [q for _l, q in (p.args or [])]
        first = min((c_.line for c_ in self.fns.get(fd.name, [fd]) if getattr(c_, "line", 0)), default=fd.line)
        if self.order_lines and line and first > line:
            self.err(line, f"the pattern `{fd.name}` is declared below this use (line {first}): a `pattern fn` must be declared above the code that uses it, "
                           f"like any function")
        if len(items) < lead:
            self.err(line, f"the pattern `{fd.name}` takes {lead} argument{'s' if lead != 1 else ''} before the patterns for what it finds "
                           f"(`{', '.join(q.name for q in ps[:lead])}`), but {len(items)} {'is' if len(items) == 1 else 'are'} written")
            return
        lit_ty = {IntLit: "Int", FloatLit: "Float", StrLit: "String", BoolLit: "Bool", CharLit: "Char"}
        for prm, q in zip(ps[:lead], items):
            if q.__class__ is PPin:
                continue
            if q.__class__ is not PLit:
                self.err(line, f"an argument of the pattern `{fd.name}` is a value: write a literal or `^name`, not a pattern for `{prm.name}`")
                continue
            want, got = self.ty_of_type(prm.type) if prm.type is not None else None, lit_ty.get(q.expr.__class__)
            if want in self.SCAL and got in self.SCAL and want != got and not (want in ("Float", "Decimal") and got == "Int"):
                self.err(line, f"the pattern `{fd.name}` takes a `{tshow(want)}` for `{prm.name}`, but `{tshow(got)}` is written")
        subject = self.ty_of_type(ps[-1].type) if ps[-1].type is not None and not fd.tparams else None
        have = self.base(ty) if ty is not None else None
        if subject in self.SCAL and have in self.SCAL and subject != have and not (subject in ("Float", "Decimal") and have == "Int"):
            self.err(line, f"the pattern `{fd.name}` matches a `{tshow(subject)}`, but the value here is a `{tshow(have)}`")
        payload = None
        rt = self.ty_of_type(fd.ret) if fd.ret is not None and not fd.tparams else None
        if rt.__class__ is tuple and rt[0] == "app" and rt[1] == "Option" and len(rt[2]) == 1:
            payload = rt[2][0]
        rx = self.rx_payload(fd, ps, items, line)
        if rx is not None:
            payload, ngroups = rx
            if ngroups == 0 and len(items) > lead:
                self.err(line, f"the regex in `{fd.name}` has no groups, so there is nothing to match: write `{fd.name}(\"...\")` with no pattern after it")
                return
            r0 = items[lead] if len(items) == lead + 1 else None
            if ngroups >= 1 and r0.__class__ is PTuple and len(r0.items or []) != ngroups and not any(q.__class__ is PRest for _l, q in r0.items or []):
                self.err(line, f"the regex in `{fd.name}` has {ngroups} group{'s' if ngroups != 1 else ''}, but the pattern after it has {len(r0.items or [])} names"
                               + (": one group is the value itself, so write the name without parentheses" if ngroups == 1 else ""))
                return
        rest = items[lead:]
        if not rest:
            return
        if len(rest) == 1:
            self.rec_lit_check(rest[0], payload, line, fd.name)
            self.type_pat(rest[0], sc, payload, res)
            return
        if payload.__class__ is tuple and payload[0] == "tup":
            for q, t in zip(rest, payload[1]):
                self.rec_lit_check(q, t, line, fd.name)
            if len(payload[1]) != len(rest):
                self.err(line, f"the pattern `{fd.name}` finds {len(payload[1])} values, but {len(rest)} patterns are written for them")
                return
            for q, t in zip(rest, payload[1]):
                self.type_pat(q, sc, t, res)
        elif payload in self.SCAL or (payload.__class__ is tuple and payload[0] == "app"):
            self.err(line, f"the pattern `{fd.name}` finds one value (`{tshow(payload)}`), but {len(rest)} patterns are written for it")

    def type_pat(self, p, sc, ty, res=False):
        c = p.__class__
        if c is PCon and self.rec_decl(p) is not None:
            self.type_rec(p, sc, ty, res)
            return
        if c is PStr:
            for x in p.parts:
                if not isinstance(x, str) and x[0] != "_":
                    sc.vars[x[0]] = Var({"Int": "Int", "Double": "Float", "Float": "Float", "Bool": "Bool"}.get(x[1], "String"), False, self.loop_depth)
            return
        if ty is None or self.has_unsettled(ty) and not (ty.__class__ is tuple and ty[0] in ("app", "tup", "named")) and not self.mentions_case_rigid(ty):
            return
        if c is PBind:
            sc.vars[p.name] = Var(ty, res, self.loop_depth)
        elif c is PAs:
            sc.vars[p.name] = Var(ty, res, self.loop_depth)
            self.type_pat(p.pat, sc, ty, res)
        elif c is PTyped:
            self.type_pat(p.pat, sc, self.ty_of_type(p.type), res)
        elif c is PTuple:
            items = p.items or []
            if any(l is not None for l, _ in items) and any(q.__class__ is PRest for _, q in items):
                self.type_field_pat(items, self.pat_fields(ty), sc, res, ty)         # `(id: i, ...rest)`
                return
            if any(q.__class__ is PRest for _, q in items):
                return
            comps = None
            if ty.__class__ is tuple and ty[0] == "tup" and len(ty[1]) == len(items) \
                    and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ty[1]):
                comps = list(ty[1])
            elif ty.__class__ is tuple and ty[0] == "named" and ty[1] in self.tuples and not self.tuples[ty[1]].tparams:
                fs = self.tuples[ty[1]].fields or []
                if len(fs) == len(items) and not any(getattr(x, "name", None) in (None, "...") for x in fs):
                    comps = [self.ty_of_type(x.type) for x in fs]
            for (_, q), et in zip(items, comps or []):
                self.type_pat(q, sc, et, res)
        elif c is PCon and ty.__class__ is tuple and any(q.__class__ is PRest for _l, q in p.args or []) \
                and len(p.path) == 1 and ty[0] == "named" and ty[1] == p.path[0] and ty[1] in self.tuples:
            self.type_field_pat(p.args or [], self.pat_fields(ty), sc, res, ty)        # `Item(id: i, ...rest)` on a declared tuple
        elif c is PCon and ty.__class__ is tuple and any(q.__class__ is PRest for _l, q in p.args or []) \
                and (self.con_payload(p, ty) or {"_": 0}).keys() != {"_"}:
            pl = self.con_payload(p, ty)                  # `Circle(radius: r, *more)`: the case's fields, as for a tuple
            self.type_field_pat(p.args or [], list(pl.items()), sc, res, ("named", p.path[-1]))
        elif c is PCon and ty.__class__ is tuple:
            fields = self.con_payload(p, ty)
            for i, (lab, q) in enumerate(p.args or []):
                if lab:
                    ft = fields.get(lab) if fields else None
                else:
                    ft = list(fields.values())[i] if fields and i < len(fields) else None
                self.type_pat(q, sc, ft, res)

    def pat_fields(self, ty):
        """[(name, type)] of a tuple type with named fields (an anonymous tuple, or a declared non-generic one), else None."""
        if ty.__class__ is tuple and ty[0] == "tup" and len(ty) > 2 and ty[2] and all(isinstance(x, str) and x != "..." for x in ty[2]) \
                and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ty[1]):
            return list(zip(ty[2], ty[1]))
        if ty.__class__ is tuple and ty[0] == "named" and ty[1] in self.tuples and not self.tuples[ty[1]].tparams:
            fs = self.tuples[ty[1]].fields or []
            if fs and not any(getattr(x, "name", None) in (None, "...") for x in fs):
                return [(x.name, self.ty_of_type(x.type)) for x in fs]
        return None

    def type_field_pat(self, args, fields, sc, res, ty):
        """A pattern over named fields with a `...rest`: each label takes its field's type, a name without a label takes the next field,
        and `...rest` is a labeled tuple of the fields left out.  A label the tuple does not have can never match."""
        used, pos, rest = set(), 0, None
        names = [n for n, _t in fields] if fields else None
        for lab, q in args:
            if q.__class__ is PRest:
                rest = q
                continue
            ft = None
            if lab is not None:
                if names is not None and lab not in names:
                    self.err(self.cur_line, f"`{tshow(ty)}` has no field `{lab}` (it has {', '.join('`%s`' % n for n in names)}): this pattern can never match")
                elif names is not None:
                    ft = dict(fields)[lab]
                    used.add(lab)
            elif names is not None and pos < len(names):
                ft = fields[pos][1]
                used.add(names[pos])
                pos += 1
            self.type_pat(q, sc, ft, res)
        if rest is not None and rest.name:
            left = [(n, t) for n, t in fields if n not in used] if fields else None
            rt = ("tup", tuple(t for _n, t in left), tuple(n for n, _t in left)) if left is not None and all(t is not None for _n, t in left) else None
            sc.vars[rest.name] = Var(rt, res, self.loop_depth)

    def con_payload(self, p, ty):
        """The payload field types (name -> type) of the constructor pattern `p` against a value of type `ty`, or None when unknown."""
        case = p.path[-1] if p.path else None
        if ty[0] == "app" and ty[1] == "Result" and len(ty[2]) == 2 and case in ("Ok", "Err"):
            return {"_": ty[2][0] if case == "Ok" else ty[2][1]}
        ename = ty[1] if ty[0] in ("named", "app") else None
        ed = self.enums.get(ename) if ename else None
        if ed is None or ename in self.tuples or ename in self.aliases:
            return None
        cs = next((x for x in ed.cases if x.name == case), None)
        if cs is None:
            return None
        flds = [x for x in cs.fields or [] if getattr(x, "name", None) not in (None, "...")]
        if len(flds) != len(cs.fields or []):
            return None
        tps = list(getattr(ed, "tparams", None) or [])
        if ty[0] == "app":
            if len(tps) != len(ty[2]) or any(tp.holes for tp in tps):
                return None
            keep = {tp.name for tp in tps} | self.case_vars(ed, cs)
            bind = {tp.name: a for tp, a in zip(tps, ty[2])}
            if getattr(cs, "ret", None) is not None or self.case_vars(ed, cs):
                bind.update(self.case_env(ed, cs, ty[2]))
            out = {}
            for x in flds:
                ft = self.ty_of_type(x.type, 0, keep)
                out[x.name] = tys.subst(ft, bind) if ft is not None else None
            return out
        if tps:
            return None
        return {x.name: self.ty_of_type(x.type) for x in flds}

    # ------------------------------------------------------------ walking
    def ev(self, n, sc):
        """Evaluate a node for checking. Returns (type, const) for expressions."""
        if n is None:
            return None, None
        if isinstance(n, (list, tuple)):
            for x in n:
                self.ev(x, sc)
            return None, None
        if not hasattr(n, "_fields"):
            return None, None
        m = getattr(self, "e_" + n.__class__.__name__, None)
        if getattr(n, "line", 0):
            self.cur_line = n.line
            SESS["line"] = n.line
        if m is not None:
            r = m(n, sc)
            if n.__class__ is Pipe or n.__class__ is Call or n.__class__ is Name or n.__class__ is Lambda:
                self.node_ty[id(n)] = r[0] if r else None
                if n.__class__ is Call and r and r[0] is not None and r[0].__class__ is tuple and r[0][0] == "app":
                    self.tag_creation(n, r[0])
            return r if r is not None else (None, None)
        for f in n._fields:
            self.ev(getattr(n, f), sc)
        return None, None

    def t(self, n, sc):
        return self.ev(n, sc)[0]

    # literals
    SUFFIX_TYPE = {"u8": "UInt8", "u16": "UInt16", "u32": "UInt32", "u64": "UInt64", "i8": "Int8", "i16": "Int16", "i32": "Int32", "i64": "Int64"}

    def e_IntLit(self, n, sc):
        tn = self.SUFFIX_TYPE.get(n.suffix)
        if tn is not None:
            lo, hi = self.FIT[tn]
            if not (n.v <= hi + (1 if lo < 0 else 0)):          # `-128i8` is the literal 128 negated
                self.err(getattr(n, "line", 0) or self.cur_line, f"literal {n.v} does not fit `{tn}`")
        if not n.suffix and n.v > 2**64 - 1:
            self.err(getattr(n, "line", 0) or self.cur_line, f"literal {n.v} does not fit any integer type")
        return ("Float", None) if n.suffix == "f" else ("Int", n.v)

    def e_DurLit(self, n, sc):
        return ("named", "Duration") if "Duration" not in self.tuples and "Duration" not in self.aliases else None, None

    def e_FloatLit(self, n, sc):
        return "Float", None

    def e_DecLit(self, n, sc):
        return "Decimal", None

    def e_StrLit(self, n, sc):
        text = []
        for p in n.parts or []:
            if hasattr(p, "_fields"):
                self.ev(p, sc)
                text = None
            elif text is not None and isinstance(p, str):
                text.append(p)
            else:
                text = None
        return "String", ("".join(text) if text is not None else None)

    def no_show(self, t, depth=0):
        """The name of a declared tuple or enum inside type `t` that cannot be printed (no `deriving show`, no `impl Show`, no method `show`), else None.
        A type the checker cannot work out is never reported."""
        if depth > 6 or t.__class__ is not tuple or not t:
            return None
        if t[0] in ("named", "app") and len(t) > 1 and isinstance(t[1], str):
            nm = t[1]
            decl = self.tuples.get(nm) or self.enums.get(nm)
            if decl is not None and "." not in nm and nm not in self.prelude_type_names() and getattr(decl, "kind", None) != "opaque":
                if "show" in (decl.derivs or []) or "Show" in self.impls.get(nm, ()) or (nm, "show") in self.methods:
                    return None
                return nm
            if t[0] == "app" and len(t) > 2 and t[2].__class__ is tuple and nm in ("List", "Array", "Option", "Result", "Dict", "Set", "Ring"):
                for a in t[2]:
                    r = self.no_show(self.base(a) if a is not None else None, depth + 1)
                    if r:
                        return r
            return None
        if t[0] == "tup" and len(t) > 1 and t[1].__class__ is tuple:
            for a in t[1]:
                r = self.no_show(self.base(a) if a is not None else None, depth + 1)
                if r:
                    return r
        return None

    def check_showable(self, t, line):
        nm = self.no_show(t)
        if nm:
            self.err(line, f"`{nm}` has no text form: add `deriving show` to its declaration (or write `impl Show for {nm}`) to print it")

    def e_Interp(self, n, sc):
        t = self.ev(n.expr, sc)[0]
        self.check_showable(t, n.line if getattr(n, "line", 0) else self.cur_line)
        msg = self.late_method(t, "show", n.line if getattr(n, "line", 0) else self.cur_line)
        if msg:
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, msg)
        mt = re.search(r"([dxXobfeE%n])$", n.spec or "") if isinstance(n.spec, str) else None
        if mt and t in ("String", "Bool", "Char"):
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, f"the format type `{mt.group(1)}` needs a number, but this is a `{t}`")
        if t.__class__ is tuple and t[0] in ("fn", "overloads"):
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, "a function has no text form: call it, or print its result")
        elif t.__class__ is tuple and t[0] == "app" and t[1] == "Stream":
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, "a Stream has no text form: `collect()` it first")
        return None, None

    def e_CharLit(self, n, sc):
        return "Char", None

    def e_BoolLit(self, n, sc):
        return "Bool", None

    def e_UnitLit(self, n, sc):
        return "Unit", None

    # ------------------------------------------------------------ units of measure
    def declare_unit(self, st):
        if st.name in self.unit_dims:
            self.err(st.line, f"the unit `{st.name}` is declared twice")
            return
        if st.text is None:
            self.unit_dims[st.name] = ((st.name, 1),)
            self.unit_scale[st.name] = 1
            return
        lead, rest = units.split_scale(st.text)
        pairs = units.parse_text(rest)
        d = self.dims_of(pairs, st.line) if pairs else None
        if d is None:
            if not pairs:
                self.err(st.line, f"`unit {st.name} = {st.text}` is not a unit expression: write units joined by `*` and `/`, with `^2` for a power (`kg * m / s^2`), "
                                  f"or a number and a unit for a scaled unit (`km = 1000 m`)")
            return
        if lead is not None and not d:
            self.err(st.line, f"`unit {st.name} = {st.text}` has no unit after the number: write what it is a multiple of, such as `1000 m`")
            return
        self.unit_dims[st.name] = d
        self.unit_scale[st.name] = units.decl_scale(st.text, self.unit_scale)

    def dims_of(self, pairs, line):
        """The dimension of [(unit, exp)] written in a program, or None (with an error) when a unit is not declared."""
        d = ()
        for nm, e in pairs:
            if nm not in self.unit_dims:
                self.err(line, f"`{nm}` is not a unit: declare it first with `unit {nm}`")
                return None
            d = units.mul(d, units.power(self.unit_dims[nm], e))
        return d

    def qty_type(self, base, dims):
        return (base if not dims else ("qty", base, dims))

    def e_QtyLit(self, n, sc):
        t = self.ev(n.num, sc)[0]
        pairs = units.parse_text(n.text)
        d = self.dims_of(pairs, n.line) if pairs else None
        if d is None or t is None:
            return None, None
        if t == "Int" and self.whole_scale_error(pairs, n.text, n.line):
            return None, None
        return self.qty_type(t, d), None

    def e_QtyIn(self, n, sc):
        t = self.ev(n.e, sc)[0]
        pairs = units.parse_text(n.text)
        d = self.dims_of(pairs, n.line) if pairs else None
        if d is None or t is None:
            return None, None
        if not (t.__class__ is tuple and t[0] == "qty"):
            self.err(n.line, f"`in {n.text}` needs a quantity on its left, found `{tshow(t)}`" + ("" if t not in ("Int", "Float") else ": give it a unit first, such as `2.0 m`"))
            return None, None
        if t[2] != d:
            self.err(n.line, f"cannot write `{tshow(t)}` in `{n.text}`: they are not the same kind of quantity (`{tshow(t)}` and `{tshow(self.qty_type(t[1], d))}`)")
            return None, None
        return ("Int" if t[1] == "Int" and n.scale == 1 else "Float"), None

    def whole_scale_error(self, pairs, text, line):
        """An integer amount of a unit that is not a whole number of base units (`3 mile`, `Int[mile]`) cannot be stored exactly."""
        sc = units.scale_of(pairs, self.unit_scale)
        if isinstance(sc, float) and sc != int(sc) or isinstance(sc, float) and sc < 1 and sc != 1:
            self.err(line, f"`{text}` is not a whole number of its base unit, so an `Int` amount of it can't be stored exactly: write the amount as a `Double` (`3.0 {text}`)")
            return True
        return False

    def qty_parts(self, t):
        """(base, dims) of a type that is a quantity, a plain number (dims ()), or None for anything else."""
        t = self.base(t)
        if t.__class__ is tuple and t and t[0] == "qty":
            return t[1], t[2]
        if t in ("Int", "Float"):
            return t, ()
        return None

    def unit_op(self, n, a, b):
        """Arithmetic and comparison where a side is a quantity.  NOANY when neither side is."""
        qa = a.__class__ is tuple and a[0] == "qty"
        qb = b.__class__ is tuple and b[0] == "qty"
        if not (qa or qb):
            return NOANY
        op = n.op
        pa, pb = self.qty_parts(a), self.qty_parts(b)
        if pa is None or pb is None:
            self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`")
            return None, None
        (ba, da), (bb, db) = pa, pb
        base = "Float" if "Float" in (ba, bb) else "Int"
        sd = lambda d: tys.show_dims(d) if d else "no unit"
        if op in ("==", "!=", "<", ">", "<=", ">="):
            if da != db:
                self.err(n.line, f"cannot compare `{tshow(a)}` and `{tshow(b)}`: one is in {sd(da)} and the other in {sd(db)}")
            return "Bool", None
        if op in ("+", "-", "%"):
            if da != db:
                word = {"+": "add", "-": "subtract", "%": "take the remainder of"}[op]
                self.err(n.line, f"cannot {word} `{tshow(a)}` and `{tshow(b)}`: the units differ ({sd(da)} and {sd(db)})"
                         + ("; give a plain number its unit first, such as `2.0 m`" if not da or not db else ""))
                return None, None
            return self.qty_type(base, da), None
        if op == "*":
            return self.qty_type(base, units.mul(da, db)), None
        if op == "/":
            return self.qty_type(base, units.div(da, db)), None
        self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`")
        return None, None

    def e_KwLit(self, n, sc):
        return None, None

    def e_Name(self, n, sc):
        v = sc.find(n.name)
        if v is not None:
            if SESS["on"] and _is_endpoint(v.ty) and id(n) not in self.sess_first:
                SESS["escaped"].add(v)            # used other than as the first argument of a session step: handed on, so not reported as dropped
            if v in self.moved:
                self.err(n.line, f"use of moved value `{n.name}` (moved at line {self.moved[v]})")
            if v in self.union_vars:
                return ("unionv", " | ".join(self.union_vars[v])), None
            return v.ty, None
        if n.name in self.overloads:
            return self.overload_value(n), None
        ft = self.fn_value_type(n.name)
        if ft is not None:
            return ft + ((),), None            # a function name captures nothing: the empty layout
        bt = self.builtin_value_type(n.name)
        if bt is not None:
            return bt, None
        if n.name in self.globals or n.name in self.prelude or sc.open:
            return None, None
        self.err(n.line, f"undefined name `{n.name}`")
        return None, None

    def builtin_value_type(self, name):
        """A builtin used as a value (`apply(abs, 3)`): its function type, or ("overloads", types) when it has several forms; else None."""
        if name in self.fns or name in self.tuples or name in self.enums or name in self.aliases or name in self.globals \
                or name not in self.load_sigs() or self.sig_mode:
            return None
        forms = []
        for keep, ps, ret in ((sg[0], sg[1], sg[2]) for sg in self.load_sigs()[name]):
            if ret is None or any(p is None for p in ps):
                return None
            forms.append(("fn", tuple(ps) or ("Unit",), ret))
        if not forms:
            return None
        return forms[0] if len(forms) == 1 else ("overloads", name, tuple(forms))

    def overload_value(self, n):
        """An overloaded name used as a value: the one method whose parameter and result types are those of the function type it is
        used at (passed where a function is expected). Anything else is an error that names the methods."""
        exp = self.lam_expect
        self.lam_expect = None
        decls = self.overloads[n.name]
        lines = "".join(f"\n    {shown_name(fd.name)}   line {fd.line}" for fd in decls)
        if exp is None or exp[0] != "fn":
            self.err(n.line, f"`{n.name}` has {len(decls)} methods, and as a value it is picked by the function type it is used at: "
                             f"pass it where a function is expected, or call it\n  methods of `{n.name}`:{lines}")
            return None, None
        want = [tshow(t) for t in exp[1]]
        fits = [fd for fd in decls if len(fd.params or []) == len(want)
                and all(tshow(self.ty_of_type(p.type)) == w for p, w in zip(fd.params or [], want))
                and tshow(self.ty_of_type(fd.ret)) == tshow(exp[2])]
        if len(fits) != 1:
            self.err(n.line, f"no method of `{n.name}` has the function type it is used at ({', '.join(want)}) -> {tshow(exp[2])}"
                             f"\n  methods of `{n.name}`:{lines}")
            return None, None
        n.name = fits[0].name
        ft = self.fn_value_type(n.name)
        return (ft + ((),)) if ft is not None else None

    def fn_value_type(self, name):
        """The function type of a declared function used as a value (`traverse(half, xs)`): only a plain one, with one declaration,
        no type parameters, and ordinary parameters; anything else stays unknown."""
        decls = self.fns.get(name)
        if not decls or len(decls) != 1:
            return None
        d = decls[0]
        if d.__class__ is not FnDecl or d.ret is None or name in self.tuples or name in self.enums \
                or any(tp.holes for tp in d.tparams or []):
            return None
        ps = d.params or []
        if any(getattr(p, "mod", None) or getattr(p, "variadic", None) or getattr(p, "default", None) is not None
               or getattr(p, "type", None) is None for p in ps):
            return None
        keep = {tp.name for tp in d.tparams or []} or None          # a generic function's own type parameters stay parameters
        pts = tuple(self.ty_of_type(p.type, 0, keep, False) for p in ps) or ("Unit",)      # `() -> T` is written with one Unit parameter, as in the signature table
        ret = self.ty_of_type(d.ret, 0, keep, False)
        if ret is None:
            return None
        return ("fn", pts, ret)

    def gimme_var(self, n, sc, write):
        """`name@N`: the N-th enclosing block that binds `name`, counting from the current block and skipping its own binding.
        `name@label`: the nearest binding of `name` outside the loop or `do` labeled `#label`; it becomes the number it stands for."""
        s_ = sc
        first = True
        count = 0
        found = None
        by_label = isinstance(n.n, str)
        passed = False
        while s_ is not None:
            v = s_.vars.get(n.name)
            if v is not None:
                if first and s_ is sc:
                    pass                                # the current block's own binding is skipped
                else:
                    count += 1
                    if by_label and passed:
                        found = v
                        n.n = count                     # the interpreter counts layers, so it gets the number
                        break
                    if not by_label and count == n.n:
                        found = v
                        break
            if by_label and s_.label == n.n:
                passed = True
            first = False
            if s_.fnb:
                break                                   # a function or closure is a boundary: `name@N` does not reach out of it
            s_ = s_.parent
        if found is None:
            if by_label and not passed:
                self.err(n.line, f"`{n.name}@{n.n}`: no enclosing loop or `do` is labeled `#{n.n}`")
                return None
            if (n.name in self.globals or n.name in self.consts) and getattr(self, "cur_fn", None) is None and not by_label:
                return None                             # a module-level name is an outer binding too, but a function is a boundary
            self.err(n.line, f"`{n.name}@{n.n}`: no enclosing block binds `{n.name}`" + (" that far out" if count else "" if not by_label else " outside `#" + str(n.n) + "`"))
            return None
        return found

    def e_Carry(self, n, sc):
        """`in total, count` as a block's first line: each name becomes a local that starts as the outer binding's value."""
        import copy
        for it in n.items:
            if it.n is None:
                v = sc.parent.find(it.name) if sc.parent is not None else None
                if v is None and not (it.name in self.globals or it.name in self.consts):
                    self.err(it.line, f"no outer `{it.name}` to start from: `{it.name}` has to be bound before this block (or drop it from the first line)")
                    continue
            else:
                probe = Gimme(it.n, it.name, line=it.line)
                v = self.gimme_var(probe, Sc(sc), False)
                if v is None and not (it.name in self.globals or it.name in self.consts):
                    continue                              # the error is already reported
                if isinstance(it.n, str):
                    it.n = probe.n                        # a label becomes the layer count it stands for
            sc.vars[it.name] = copy.copy(v) if v is not None else Var(None)
        return None, None

    def e_Gimme(self, n, sc):
        self.gimme_var(n, sc, False)
        return None, None

    def e_Unary(self, n, sc):
        t, c = self.ev(n.e, sc)
        if n.op == "-" and t.__class__ is tuple and t[0] == "unionv":
            self.err(n.line, f"`-` can't take `{t[1]}`: test which member it is first (`if x is T` or a `when`)")
            return None, None
        if n.op == "-" and t is not None and t not in INTS and t not in ("Float", "Decimal") \
                and not (t.__class__ is tuple and t[0] in ("bounded", "lit", "param", "rigid", "named", "pvar", "bound", "app", "tup", "qty")) \
                and t.__class__ is str:
            self.err(n.line, f"`-` needs a number, found `{tshow(t)}`")
            return None, None
        if n.op == "-" and t.__class__ is tuple and t[0] == "qty":
            return t, None
        if n.op == "-" and c is not None and isinstance(c, (int, float)) and not isinstance(c, bool):
            return t, -c
        if n.op == "~" and t is not None and ((t.__class__ is str and t not in INTS) or (t.__class__ is tuple and t[0] in ("fn", "tup"))):
            self.err(n.line, f"`~` needs an integer, found `{tshow(t)}` (`~` is bitwise not; function composition is `~>`)")
            return None, None
        if n.op == "not":
            if t is not None and t != "Bool":
                self.err(n.line, f"`not` needs a `Bool`, found `{tshow(t)}`")
            return "Bool", None
        return t if t in ("Int", "Float") else None, None

    def e_AndE(self, n, sc):
        return self.bool_op(n, sc, "and", True)

    def e_OrE(self, n, sc):
        return self.bool_op(n, sc, "or", False)

    def bool_op(self, n, sc, word, truth):
        """`a and b`: `b` runs only when `a` is true, so `a is T and b` narrows `b`; `a or b`: `b` runs only when `a` is false."""
        for x in (n.l, n.r):
            if x is n.r:
                rsc, paths = self.apply_facts(sc, self.fact_set(n.l, sc, truth))
                t = self.eval_with_paths(paths, lambda: self.t(x, rsc))
            else:
                t = self.t(x, sc)
            if t is not None and t != "Bool":
                self.err(n.line, f"`{word}` needs `Bool` operands, found `{tshow(t)}`")
        return "Bool", None

    def e_InOp(self, n, sc):
        self.ev(n.l, sc)
        self.ev(n.r, sc)
        return "Bool", None

    def union_members(self, t, depth=0):
        """The names of the members of a written type that is a union type (a nested union flattened), else None."""
        if depth > 6:
            return None
        if t.__class__ is TUnion:
            members = t.members                          # an inline union: `x Int | ()`
        else:
            if t.__class__ is not TName or len(t.path) != 1 or t.groups:
                return None
            a = self.aliases.get(t.path[0])
            if a is None or a.kind != "union" or a.tparams or a.type.__class__ is not TUnion:
                return None
            members = a.type.members
        out = []
        for m in members:
            if m.__class__ is TUnit:
                out.append("()")                          # the empty value is a member like any other
                continue
            if m.__class__ is not TName or not 1 <= len(m.path) <= 2 or (len(m.path) == 2 and ".".join(m.path) not in self.pkg_types):
                return None
            if m.groups:
                out.append(self.type_node_text(m))          # `List[Int]`: a member is named by its written type
                continue
            if len(m.path) == 2:
                out.append(".".join(m.path))                # `arith.Lit`: a type of an imported package
                continue
            sub = self.union_members(m, depth + 1)
            out.extend(sub if sub is not None else [m.path[0]])
        return out

    def member_ty(self, members, p):
        """The static type of the member of a union (`members` are the written member names) that pattern `p` names, else None."""
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is PTyped and p.pat.__class__ is PWild and p.type.__class__ is TName:
            return self.ty_of_type(p.type) if self.type_node_text(p.type) in members else None
        if p.__class__ is PCon and len(p.path) == 1 and p.path[0] in members:
            return self.ty_of_type(TName([p.path[0]], []))
        return None

    def path_key(self, e, sc):
        """`p.a.b`, `xs(0)` or `xs(i)` rooted at a local name: (id of its Var, parts...), else None.  Tuples and collections are
        immutable, so what `p.a` or `xs(0)` was tested to be stays true in the branch; a new binding of `p` or `i` is a new Var and
        so a new key.  An index is a literal or a local name."""
        parts = []
        while True:
            if e.__class__ is Field and isinstance(e.name, str):
                parts.append(e.name)
                e = e.obj
            elif e.__class__ is Call and e.trailing is None and len(e.args or []) == 1 and hasattr(e.args[0], "expr") \
                    and not getattr(e.args[0], "label", None) and not getattr(e.args[0], "mod", None) and e.fn.__class__ in (Name, Field):
                ix = e.args[0].expr
                if ix.__class__ is IntLit:
                    parts.append(("lit", ix.v))
                elif ix.__class__ is Name and sc.find(ix.name) is not None:
                    parts.append(("var", id(sc.find(ix.name))))
                else:
                    return None
                e = e.fn
            else:
                break
        if e.__class__ is not Name or not parts:
            return None
        v = sc.find(e.name)
        return None if v is None else (id(v), *reversed(parts))

    def member_of(self, full, p):
        """The name of the member of `full` that pattern `p` names, else None."""
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is PTyped and p.pat.__class__ is PWild and p.type.__class__ is TName:
            m = self.type_node_text(p.type)
            return m if m in full else None
        if p.__class__ is PCon and len(p.path) == 1 and p.path[0] in full:
            return p.path[0]
        return None

    def fact_set(self, cond, sc, truth):
        """What `cond` having the value `truth` says about union names and field paths: {key: (kind, target, full, possible, type)}.
        `possible` are the members the value may still be (a union holds what is left after tests), `type` a single type to give
        it (for `any`).  `not`, `and`, `or` combine the facts of their parts."""
        c = cond.__class__
        if c is Unary and cond.op == "not":
            return self.fact_set(cond.e, sc, not truth)
        if c is AndE or c is OrE:
            fa, fb = self.fact_set(cond.l, sc, truth), self.fact_set(cond.r, sc, truth)
            if (c is AndE) == truth:                       # `a and b` true, `a or b` false: both parts hold
                out = dict(fa)
                for k, f in fb.items():
                    if k in out and out[k][3] is not None and f[3] is not None:
                        f = f[:3] + ([m for m in out[k][3] if m in f[3]],) + f[4:]
                    out[k] = f
                return out
            out = {}                                       # only one part need hold: what both parts say, joined
            for k, f in fa.items():
                g = fb.get(k)
                if g is not None and f[3] is not None and g[3] is not None:
                    out[k] = f[:3] + ([m for m in f[2] if m in f[3] or m in g[3]],) + (None,)
            return out
        if c is not IsOp:
            return {}
        e = cond.e
        want = self.pattern_type_text(cond.pat)
        if e.__class__ is Name:
            v = sc.find(e.name)
            if v is None:
                return {}
            full = self.union_vars.get(v)
            kind, target, key = "name", e.name, ("name", e.name, id(v))
            if full is None:
                nt = self.narrowed_type(v, cond.pat) if truth else None        # an `any` value
                return {key: (kind, target, None, None, nt)} if nt is not None else {}
        else:
            pk = self.path_key(e, sc)
            full = self.union_paths.get(id(e)) if pk is not None else None
            if full is None:
                return {}
            kind, target, key = "path", pk, ("path", pk)
        if truth:
            m = self.member_of(full, cond.pat)
            if m is None:
                return {}
            nt = self.member_ty(full, cond.pat)
            return {key: (kind, target, full, [m], nt)}
        if want is not None and want in full:
            return {key: (kind, target, full, [m for m in full if m != want], None)}
        return {}

    def apply_facts(self, sc, facts, same_scope=False):
        """A scope in which each name in `facts` has what the facts say, and the path overrides to switch on while it is used."""
        if not facts:
            return sc, {}
        inner = sc if same_scope else Sc(sc)
        paths = {}
        for kind, target, full, poss, nt in facts.values():
            if nt is None and poss is not None and full is not None and 0 < len(poss) < len(full):
                if len(poss) == 1:
                    nt = None if "[" in poss[0] else self.ty_of_type(TName([poss[0]], []))
                else:
                    nt = ("unionv", " | ".join(poss))
            elif nt is None:
                continue
            if poss is not None and full is not None and not (0 < len(poss) < len(full)):
                continue
            if kind == "name":
                v0 = sc.find(target)
                nv = Var(None if nt.__class__ is tuple and nt[0] == "unionv" else nt, v0.resource, v0.depth)
                if nt.__class__ is tuple and nt[0] == "unionv":
                    self.union_vars[nv] = poss
                inner.vars[target] = nv
            else:
                paths[target] = nt
        return inner, paths

    def merge_facts(self, a, b):
        """The facts that hold when both `a` and `b` do."""
        out = dict(a)
        for k, f in b.items():
            if k in out and out[k][3] is not None and f[3] is not None:
                f = f[:3] + ([m for m in out[k][3] if m in f[3]],) + f[4:]
            out[k] = f
        return out

    def join_facts(self, alts):
        """What holds when at least one of the alternatives `alts` does: for a name or path every alternative speaks about, the
        members any of them allows."""
        out = {}
        first = alts[0]
        for k, f in first.items():
            if f[3] is None or f[2] is None:
                continue
            others = [g.get(k) for g in alts[1:]]
            if any(g is None or g[3] is None for g in others):
                continue
            allowed = set(f[3])
            for g in others:
                allowed |= set(g[3])
            out[k] = f[:3] + ([m for m in f[2] if m in allowed],) + (None,)
        return out

    def fallthrough_facts(self, st, sc):
        """What is known after statement `st` when it is an early exit: `if c` whose body leaves (return, break, continue) gives not-`c`
        for the rest of the block, an `if c ... else <leaves>` gives `c`, and `return x if c` gives not-`c`."""
        if st.__class__ is ExprStmt:
            st = st.e
        def leaves(x):
            if x is None:
                return False
            if x.__class__ is Block:
                return self.diverges(x.stmts or [])
            if x.__class__ is ExprStmt:
                x = x.e
            return x.__class__ in (Return, Break, Continue, TodoE)
        if st.__class__ is TrailIf:
            return self.fact_set(st.cond, sc, False) if leaves(st.stmt) else {}
        if st.__class__ is IfE:
            arms, acc = [], {}                     # what holds at the end of each arm that does not leave
            for cond, body in st.branches:
                if not leaves(body):
                    arms.append(self.merge_facts(acc, self.fact_set(cond, sc, True)))
                acc = self.merge_facts(acc, self.fact_set(cond, sc, False))
            if st.else_ is None:
                arms.append(acc)                   # no `else`: falling through every test is also a way out
            elif not leaves(st.else_):
                arms.append(acc)
            if arms and len(arms) < len(st.branches) + 1:
                return self.join_facts(arms)
        return {}

    def eval_with_paths(self, paths, fn):
        saved = dict(self.narrow_paths)
        self.narrow_paths.update(paths)
        try:
            return fn()
        finally:
            self.narrow_paths = saved

    def narrowed_type(self, v, p):
        """The type a variable `v` has inside a branch taken by the pattern `p`: for a union, the member the pattern names; for an
        `any I`, the concrete type it names.  None when there is nothing to narrow."""
        if v is None:
            return None
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is PTyped and p.pat.__class__ is PWild and p.type.__class__ is TName:
            members = self.union_vars.get(v)
            if members is not None and self.type_node_text(p.type) in members:
                return self.ty_of_type(p.type)
            return None
        if p.__class__ is not PCon or len(p.path) != 1:
            return None
        nm = p.path[0]
        members = self.union_vars.get(v)
        if members is not None and nm in members:
            return self.ty_of_type(TName([nm], []))
        at = self.any_vars.get(v)
        if at is not None and (nm in self.tuples or nm in self.enums) and not (self.tuples.get(nm) or self.enums.get(nm)).tparams:
            return ("named", nm)
        return None

    def concrete_ty(self, t, depth=0):
        """True for a static type with no type parameter, hole or unsettled part in it."""
        if depth > 6 or t is None:
            return False
        if isinstance(t, str):
            return t in self.SCAL or t in INTS
        if t.__class__ is tuple and len(t) == 2 and t[0] == "named":
            d = self.tuples.get(t[1]) or self.enums.get(t[1])
            return d is not None and not getattr(d, "tparams", None) and t[1] not in self.aliases
        if t.__class__ is tuple and len(t) == 3 and t[0] == "app" and t[1] in ("List", "Array", "Set"):
            return all(self.concrete_ty(x, depth + 1) for x in t[2])
        return False

    def pattern_type_text(self, p):
        """The type a pattern names and nothing more (`Int`, `Dog`, `List[Int]`, `x@Int`), else None."""
        while p.__class__ is PAs:
            p = p.pat
        if p.__class__ is PTyped and p.pat.__class__ is PWild and p.type.__class__ is TName:
            return self.type_node_text(p.type)
        if p.__class__ is PCon and len(p.path) == 1 and p.args is None and p.path[0] not in self.cases \
                and (p.path[0] in self.tuples or p.path[0] in self.enums or p.path[0] in self.SCAL or p.path[0] in INTS) \
                and p.path[0] not in self.aliases:
            return p.path[0]
        if p.__class__ is PCon and len(p.path) == 1 and p.args is not None and p.path[0] in self.tuples and p.path[0] not in self.cases \
                and p.path[0] not in self.enums and p.path[0] not in self.aliases \
                and all(ap.__class__ is PWild or ap.__class__ is PBind for _l, ap in p.args):
            return p.path[0]               # `Dog(name)`: a tuple pattern whose parts take any value says only that the value is a `Dog`
        return None

    def pattern_head(self, p):
        """(name, takes_any) for a tuple pattern `Dog(...)`, or `Box(...)` for a generic tuple: the type it names, and whether its parts
        match every value (so the pattern says only that the value is one).  None for anything else."""
        while p.__class__ is PAs:
            p = p.pat
        if p.__class__ is PCon and len(p.path) == 1 and p.args is not None and p.path[0] in self.tuples and p.path[0] not in self.cases \
                and p.path[0] not in self.enums and p.path[0] not in self.aliases:
            return p.path[0], all(ap.__class__ is PWild or ap.__class__ is PBind for _l, ap in p.args)
        return None

    def check_constant_is(self, n, sc):
        """`x is T` where the static type of `x` already settles it is a test that cannot vary: a warning."""
        if n.e.__class__ is not Name:
            return
        v = sc.find(n.e.name)
        if v is None or v in self.any_vars:
            return
        want = self.pattern_type_text(n.pat)
        head = self.pattern_head(n.pat)
        if head is not None and v not in self.union_vars and v.ty is not None:
            t0 = self.base(v.ty)
            if t0 is not None and (t0.__class__ is str or (t0.__class__ is tuple and t0[0] in ("named", "app"))):
                have = tshow(t0).replace(" ", "")
                hh = have.split("[")[0]
                art = "an" if head[0][:1] in "AEIOU" else "a"
                if hh != head[0]:
                    self.diags.append(Diag(n.line, f"`{n.e.name}` is {'an' if have[:1] in 'AEIOU' else 'a'} `{have}`, never {art} `{head[0]}`, so this `is` test is always false", "warning"))
                elif head[1]:
                    self.diags.append(Diag(n.line, f"`{n.e.name}` is always {art} `{head[0]}`, so this `is` test is always true", "warning"))
                return
        if v in self.union_vars:
            p0 = n.pat
            while p0.__class__ is PAs:
                p0 = p0.pat
            if p0.__class__ is PCon and len(p0.path) == 1 and p0.args is None:
                hs = self.heads_of(self.union_vars[v], p0.path[0])
                if len(hs) > 1:
                    self.err(n.line, f"`{p0.path[0]}` could be {' or '.join('`' + h + '`' for h in hs)} here: write the full type")
                    return
            ms = {m.replace(" ", "") for m in self.union_vars[v]}
            if want is None and head is not None and not any(m.split("[")[0] == head[0] for m in ms):
                want = head[0]
            if want is not None and want.replace(" ", "") not in ms and not any(m.split("[")[0] == want for m in ms if "[" in m):
                art = "an" if want[:1] in "AEIOU" else "a"
                self.diags.append(Diag(n.line, f"`{n.e.name}` is never {art} `{want}` (its members are {', '.join('`' + m + '`' for m in self.union_vars[v])}), so this `is` test is always false", "warning"))
            return
        if v.ty is None:
            return
        t = self.base(v.ty)
        if want is None or not self.concrete_ty(t):
            return
        have = tshow(t).replace(" ", "")
        if have == want.replace(" ", ""):
            art = "an" if want[:1] in "AEIOU" else "a"
            self.diags.append(Diag(n.line, f"`{n.e.name}` is always {art} `{want}`, so this `is` test is always true", "warning"))
        else:
            art = "an" if want[:1] in "AEIOU" else "a"
            self.diags.append(Diag(n.line, f"`{n.e.name}` is {'an' if have[:1] in 'AEIOU' else 'a'} `{have}`, never {art} `{want}`, so this `is` test is always false", "warning"))

    def is_eqs(self, cond, sc):
        """The GADT type equations a true `cond` teaches: `v is Num(n)` on a `Value[T]` makes `T` an `Int` (also under `and`)."""
        if cond.__class__ is AndE:
            return {**self.is_eqs(cond.l, sc), **self.is_eqs(cond.r, sc)}
        if cond.__class__ is not IsOp:
            return {}
        st = self.quiet(cond.e, sc)[0]
        return self.gadt_facts(cond.pat, st)

    def e_IsOp(self, n, sc):
        et = self.ev(n.e, sc)[0]
        self.check_pat_fit(n.pat, et, n.line)
        self.check_constant_is(n, sc)
        nt = self.narrowed_type(sc.find(n.e.name), n.pat) if n.e.__class__ is Name else None
        for nm in self.pat_names(n.pat):
            sc.vars[nm] = Var(nt if (nt is not None and n.pat.__class__ is PAs and n.pat.name == nm) else None, False, self.loop_depth)
        self.bind_payloads(n.pat, self.decl_node(n.e, sc), sc)
        return "Bool", None

    SCAL = {"Int", "Float", "String", "Bool", "Char", "Decimal", "Unit"}

    @staticmethod
    def base(t):
        return "Int" if t.__class__ is tuple and t[0] == "bounded" else t

    def e_Binary(self, n, sc):
        lt, lc = self.ev(n.l, sc)
        rt, rc = self.ev(n.r, sc)
        a, b = self.base(lt), self.base(rt)
        op = n.op
        if op not in ("==", "~=") and not (lt.__class__ is tuple and lt[0] == "named") and not (rt.__class__ is tuple and rt[0] == "named"):
            for x, xt in ((n.l, lt), (n.r, rt)):
                if xt.__class__ is tuple and xt[0] == "unionv":
                    self.err(n.line, f"`{op}` can't take `{xt[1]}`: a value of a union is one of its members, so test it first (`if x is T` or a `when`)")
                    return None, None
        self.check_op_bound(n, sc)
        if op in ("+", "-", "*", "/", "%", "==", "!=", "<", ">", "<=", ">=") and self.check_num_mix(n, sc, lt, rt, a, b):
            return ("Bool" if op in ("==", "!=", "<", ">", "<=", ">=") else None), None
        if op in ("+", "-", "*") and not (n.l.__class__ is IntLit and n.r.__class__ is IntLit):
            self._csc = sc
            lv, rv = self.const_int(n.l), self.const_int(n.r)
            wts = {w for w in (self.int_wt(n.l, sc), self.int_wt(n.r, sc)) if w}
            if lv is not None and rv is not None and len(wts) == 1:
                wt = next(iter(wts))
                r = lv + rv if op == "+" else lv - rv if op == "-" else lv * rv
                lo, hi = self.FIT[wt]
                if not lo <= r <= hi:
                    self.err(n.line, f"this is {lv} {op} {rv} = {r}, which does not fit `{wt}` ({lo} to {hi}): use a wider type, "
                                     f"or `wrapping_{'add' if op == '+' else 'sub' if op == '-' else 'mul'}` if wrapping is what you want")
        if n.op in ("==", "~=", "<", ">", "<=", ">=") and a is not None and a == b and a.__class__ is tuple and a[0] == "named" \
                and (a[1] in self.tuples or a[1] in self.enums):
            ordering = n.op in ("<", ">", "<=", ">=")
            iface, word = ("Ordered", "ord") if ordering else ("Equatable", "eq")
            if self.implements(a, iface) is False:
                self.err(n.line, f"`{n.op}` on `{a[1]}` needs `{word}`: write `deriving {word}` on its declaration (or an `impl {iface}`)")
        if n.op in ("<<", ">>") and n.r.__class__ is IntLit and not n.r.suffix:
            lv = sc.find(n.l.name) if n.l.__class__ is Name else None
            wt = lv.inttype if lv is not None and lv.inttype else (a if a in self.FIT else ("Int" if n.l.__class__ is IntLit else None))
            width = {"Int8": 8, "UInt8": 8, "Int16": 16, "UInt16": 16, "Int32": 32, "UInt32": 32}.get(wt, 64 if wt in self.FIT else None)
            if width is not None and n.r.v >= width:
                self.err(n.line, f"a shift by {n.r.v} is at or above the {width}-bit width of `{wt}`")
        for ot in (a, b):
            for mname in ({"!=": ["=="], ">": ["<"], "<=": ["<"], ">=": ["<"]}.get(op, [op])):
                msg = self.late_method(ot, mname, n.line)
                if msg:
                    self.err(n.line, msg)
                    break
        if self.unit_dims:
            r = self.unit_op(n, a, b)
            if r is not NOANY:
                return r
        dur = ("named", "Duration")
        if (a == dur or b == dur) and "Duration" not in self.tuples and "Duration" not in self.aliases:
            r = self.duration_op(n, a, b, dur)
            if r is not NOANY:
                return r
        if op in ("==", "!=", "<", ">", "<=", ">="):
            if a == ("secret",) or b == ("secret",):
                self.err(n.line, "a Secret can't be compared with " + op + "; use secret_eq(a, b), or compare what reveal gives")
                return "Bool", None
            if {a, b} == {"Float", "Decimal"}:
                self.err(n.line, f"cannot compare `{tshow(a)}` and `{tshow(b)}`: convert one side on purpose (`cast[Decimal](x)` or `cast[Double](d)`)")
            if op in ("<", ">", "<=", ">="):
                for u in (a, b):
                    if u.__class__ is tuple and u[0] == "app" and u[1] in ("Option", "Result", "List", "Array", "Set", "Dict", "Ring", "Stream") \
                            and u[1] not in self.tuples and (u[1] in ("Option", "Result") or u[1] not in self.enums) and u[1] not in self.aliases \
                            and not any(k[0] == u[1] and k[1] in ("<", "<=", ">", ">=") for k in self.methods):
                        self.err(n.line, f"`{op}` on `{tshow(u)}`: a {u[1]} has no order; compare the values inside it (`when`, `get_or`, or `sort` the items)")
                        return "Bool", None
            if a in self.SCAL and b in self.SCAL and a != b and {a, b} - {"Int", "Float", "Decimal"}:
                self.err(n.line, f"cannot compare `{tshow(a)}` and `{tshow(b)}`")
            for x, y in ((a, b), (b, a)):               # `Some(1) == 1`: an Option is never equal to the value inside it
                if x.__class__ is tuple and x[0] == "app" and x[1] in ("Option", "Result") and x[1] not in self.tuples \
                        and y in self.SCAL and op in ("==", "!="):
                    self.err(n.line, f"cannot compare `{tshow(x)}` and `{tshow(y)}`: an `{x[1]}` is not the value inside it; compare with `Some(..)`, or take the value out first")
                    break
            return "Bool", None
        if op in ("<<", ">>") and a in self.SCAL and b in self.SCAL and (a in ("String", "Float", "Decimal", "Bool", "Char") or b in ("String", "Float", "Decimal", "Bool", "Char")):
            self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`: a shift takes integers")
            return None, None
        if op in ("+", "-", "*", "/", "%"):
            for u in (a, b):
                if u.__class__ is tuple and u[0] == "named" and isinstance(u[1], str) and "." in u[1] and u[1] in self.aliases \
                        and self.aliases[u[1]].kind == "opaque":
                    self.err(n.line, f"cannot apply `{op}` to `{tshow(u)}`: an opaque type hides its number, so arithmetic is for the package that declares it (it exports a function for the operation)")
                    return None, None
            for u in (a, b):
                if u.__class__ is tuple and u and u[0] == "hid":
                    self.err(n.line, f"cannot apply `{op}` to `{tshow(u)}`: its type is hidden (it belongs to an `any` value), so the interface does not say it can do arithmetic")
                    return None, None
            if a in self.SCAL and b in self.SCAL:
                num = {"Int", "Float", "Decimal"}
                if {a, b} == {"Float", "Decimal"}:
                    self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`: a Decimal is exact and a Float is not, so one side must be converted on purpose (`cast[Decimal](x)` or `cast[Double](d)`)")
                    return None, None
                if not (a in num and b in num) and not (op == "+" and a == b == "String"):
                    self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`")
                    return None, None
                if op in ("/", "%") and a == "Int" and b == "Int" and rc == 0:
                    self.err(n.line, "division by a constant zero")
                if a == "Int" and b == "Int":
                    c = None
                    if lc is not None and rc is not None and op in ("+", "-", "*"):
                        c = lc + rc if op == "+" else lc - rc if op == "-" else lc * rc
                        if not -2**63 <= c <= 2**64 - 1:
                            self.err(n.line, f"the constant `{c}` overflows: it does not fit any integer type")
                    wl, wr = self.int_wt(n.l, sc) or tys.twt(lt), self.int_wt(n.r, sc) or tys.twt(rt)
                    w = wl if wl and (not wr or self.int_fits(wr, wl)) else wr
                    return (tys.Sized(w) if w and w != "Int" and op in ("+", "-", "*", "/", "%") else "Int"), c
                if "Float" in (a, b):
                    return "Float", None
                return (a if a == b else None), None
            for u, v in ((a, b), (b, a)):
                if u is a and u.__class__ is tuple and u[0] == "tup":
                    self.err(n.line, f"cannot apply `{op}` to a tuple: a tuple has no arithmetic; apply it to the parts, or declare a tuple type with an `impl` that has `fn {op}`")
                    return None, None
                if u.__class__ is tuple and u[0] == "named" and isinstance(u[1], str) and (u[1] in self.tuples or u[1] in self.enums) \
                        and (u is a or a in self.SCAL) and (u[1], op) not in self.methods and u[1] not in self.aliases \
                        and u[1] not in ("Duration",):
                    self.err(n.line, f"cannot apply `{op}` to `{u[1]}`: it has no `{op}` method (write `impl` with `fn {op}(self, other {u[1]}) {u[1]}`)")
                    return None, None
            if (op == "+" or op in ("-", "&", "^") and a.__class__ is tuple and a[1:2] == ("Set",)) and a.__class__ is tuple and a[0] == "app" and a[1] in ("List", "Array", "Set", "Ring") and len(a[2]) == 1 \
                    and a[1] not in self.tuples and a[1] not in self.enums and a[1] not in self.aliases:
                el, num = a[2][0], {"Int", "Float", "Decimal"}
                other = b[2][0] if b.__class__ is tuple and b[0] == "app" and b[1] in ("List", "Array", "Set", "Ring", "Stream") and len(b[2]) == 1 else b
                decl = lambda t: t.__class__ is tuple and t[0] == "named" and t[1] in self.tuples and t[1] not in self.aliases
                clash = (el in self.SCAL and other in self.SCAL and el != other and not (el in num and other in num and "Decimal" not in (el, other))) \
                    or (decl(el) and other in self.SCAL) or (el in self.SCAL and decl(other)) or (decl(el) and decl(other) and el != other)
                if clash:
                    self.err(n.line, (f"cannot add a `{tshow(other)}` to a `{tshow(a)}`" if op == "+" else f"cannot apply `{op}` to a `{tshow(a)}` and a `{tshow(other)}`") + f": its elements are `{tshow(el)}`")
                    return None, None
            for u, v in ((a, b), (b, a)):
                un = n.l if u is a else n.r
                if u.__class__ is tuple and u[0] in ("fn", "overloads") and not sc.open and un.__class__ is Name and sc.find(un.name) is None \
                        and un.name in self.fns and (v in self.SCAL or v.__class__ is tuple and v[0] in ("fn", "overloads")):
                    self.err(n.line, f"cannot apply `{op}` to a function: call it first")
                    return None, None
                if u.__class__ is tuple and u[0] == "app" and (u[1] in ("Result", "Atom", "ChanR", "ChanW", "FutureR", "FutureW") and u[1] not in self.enums
                                                               or u[1] == "Option" and not any(k[1] == op for k in self.methods if k[0] == "Option")) \
                        and u[1] not in self.tuples and u[1] not in self.aliases:
                    self.err(n.line, f"cannot apply `{op}` to `{tshow(u)}`" + (" and a number" if v in ("Int", "Float", "Decimal") else "")
                             + ("; take the value out first (`?`, `get_or`, `when`)" if u[1] == "Result" else "; take the value out first (`get_or`, `when`)" if u[1] == "Option" else ""))
                    return None, None
            return None, None
        return None, None

    def duration_op(self, n, a, b, dur):
        """Arithmetic and comparison with a Duration: `+` and `-` take two Durations, `*` a Duration and an Int, `/` a Duration and
        an Int (a Duration divided by a Duration is a compile error: divide the counts, `nanos(a) / nanos(b)`).  NOANY: not decided."""
        op = n.op
        known = lambda t: t in self.SCAL or (t.__class__ is tuple and t[0] == "bounded")
        asint = lambda t: "Int" if t.__class__ is tuple and t[0] == "bounded" else t
        other = b if a == dur else a
        if other is None or (other != dur and not known(other)):
            return NOANY
        other = asint(other)
        if op in ("==", "!=", "<", ">", "<=", ">="):
            if other != dur:
                self.err(n.line, f"cannot compare `{tshow(dur)}` and `{tshow(other)}`: write the other side as a Duration such as `2s`, or compare `nanos(d)`")
            return "Bool", None
        if op in ("+", "-"):
            if a == dur and b == dur:
                return dur, None
            self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`: a Duration combines only with a Duration (`2s`, `500ms`), so the unit is never a guess")
            return None, None
        if op == "*":
            if (a == dur and b == "Int") or (a == "Int" and b == dur):
                return dur, None
            self.err(n.line, f"cannot apply `*` to `{tshow(a)}` and `{tshow(b)}`: a Duration is multiplied by an Int")
            return None, None
        if op == "/":
            if a == dur and b == "Int":
                return dur, None
            self.err(n.line, f"cannot apply `/` to `{tshow(a)}` and `{tshow(b)}`: a Duration is divided by an Int; for a ratio of two Durations, divide the counts, `nanos(a) / nanos(b)`")
            return None, None
        return NOANY

    def e_Q(self, n, sc):
        t = self.base(self.ev(n.e, sc)[0])
        self.check_question(n, t)
        if t.__class__ is tuple and t[0] == "app" and t[1] == "Result" and len(t[2]) == 2 and t[2][0] is not None \
                and not tys.params_in(t[2][0]):
            return t[2][0], None                  # `spawn("cat")?` is the Child
        if t.__class__ is tuple and t[0] == "app" and t[1] == "Option" and len(t[2]) == 1 and t[2][0] is not None \
                and not tys.params_in(t[2][0]):
            return t[2][0], None
        return None, None

    def check_question(self, n, t):
        """`x?` follows a Result, and the enclosing function returns a Result whose error is the same or has a `From` impl."""
        plain = lambda u: u is not None and (u.__class__ is str or (u.__class__ is tuple and u[0] in ("app", "tup")
                                                                     and not (u[0] == "app" and u[1] == "Result")))
        is_opt = lambda u: u.__class__ is tuple and u[0] == "app" and u[1] == "Option"
        if t is not None and plain(t) and not is_opt(t) and t not in ("Unit",) or t == "Unit":
            self.err(n.line, f"`?` follows a `Result` or an `Option`, found `{tshow(t)}`")
            return
        if self.in_fiber and self.fn_ret is None and not self.in_daemon:
            self.err(n.line, "`?` cannot be used in an inline fiber (`go fn`): it has no return type to carry the error; handle it with `when`, or write a `fiber fn` that returns a `Result`")
            return
        if self.in_daemon and self.fn_ret is None:
            self.err(n.line, "`?` cannot be used in a `daemon:` body: handle the error with `when`, so a failure is a decision and not a silent exit")
            return
        fr = self.base(self.fn_ret) if self.fn_ret is not None else None
        if is_opt(t):                                               # `o?` gives the value, or returns `None` from the function
            if fr is not None and not self.has_unsettled(fr) and not is_opt(fr):
                self.err(n.line, f"`?` on an `Option` returns `None` early, but this function returns `{tshow(fr)}`, not an `Option`")
            return
        if is_opt(fr) and not self.has_unsettled(fr):
            self.err(n.line, f"`?` on a `Result` returns the error early, but this function returns `{tshow(fr)}`, not a `Result`")
            return
        if fr is None or not (t.__class__ is tuple and t[0] == "app" and t[1] == "Result" and len(t[2]) == 2):
            if fr is not None and plain(fr) and not self.has_unsettled(fr):
                self.err(n.line, f"`?` returns the error early, but this function returns `{tshow(fr)}`, not a `Result`")
            return
        if not (fr.__class__ is tuple and fr[0] == "app" and fr[1] == "Result" and len(fr[2]) == 2):
            if plain(fr) and not self.has_unsettled(fr):
                self.err(n.line, f"`?` returns the error early, but this function returns `{tshow(fr)}`, not a `Result`")
            return
        e, f = t[2][1], fr[2][1]
        if e is None or f is None or self.has_unsettled(e) or self.has_unsettled(f) or e == f:
            return
        fname = f[1] if f.__class__ is tuple and f[0] == "named" else None
        if fname is not None and "From" in self.impls.get(fname, ()):
            return                                                  # a `From` impl converts the error
        if f.__class__ is tuple and f[0] == "named" and f[1] == "Error" or e.__class__ is tuple and e[0] == "named" and e[1] == "Error":
            if e != f:
                self.err(n.line, f"`?` would return an error of type `{tshow(e)}`, but this function's error type is `{tshow(f)}`; add a `From` impl or use `map_err`")
            return
        if e.__class__ is str and f.__class__ is str and e in INTS and f in INTS:
            return
        self.err(n.line, f"`?` would return an error of type `{tshow(e)}`, but this function's error type is `{tshow(f)}`; add a `From` impl or use `map_err`")

    def e_Move(self, n, sc):
        e = n.e
        if e.__class__ is Name:
            v = sc.find(e.name)
            if v is not None:
                self.ev(e, sc)
                if v.depth < self.loop_depth and not self.exit_ctx:
                    self.err(n.line, f"`{e.name}` is moved inside a loop; a resource may be moved only on an exiting path")
                self.moved[v] = n.line
                return v.ty, None
        return self.ev(e, sc)

    def e_Ref(self, n, sc):
        return self.ev(n.e, sc)

    def iface_members(self, name, seen=None):
        """The member names an interface of this program provides, with those of the interfaces it embeds; None when that can't be told
        (a built-in interface such as `Numeric`, or one from another package)."""
        seen = set() if seen is None else seen
        d = self.iface_decls.get(name)
        if d is None:
            return None
        if name in seen:
            return set()
        seen.add(name)
        out = {m.name for m in d.members or [] if getattr(m, "name", None)}
        for e in d.embeds or []:
            sub = self.iface_members(_tn(e), seen)
            if sub is None:
                return None
            out |= sub
        return out

    def tparam_static_call(self, n, sc):
        """`R.lit(1)` where `R` is a type parameter of the function being checked, bounded by an interface of this program that declares
        `static fn lit(n Int) Self`: the arguments are checked against the member's signature with `Self` (and the interface's own type
        parameter, for a constructor class) replaced by `R`, and the call has the member's result type (`R`, or `R[Int]`).
        Returns the result type, or None when the call isn't this kind or can't be told."""
        fn = n.fn
        if fn.__class__ is not Field or fn.obj.__class__ is not Name:
            return None
        nm = fn.obj.name
        tp = self.tp_decl.get(nm)
        if tp is None or tp.where or nm not in self.fn_tparams or not tp.bounds:
            return None
        args = n.args or []
        if n.trailing is not None or any(getattr(a, "label", None) or not hasattr(a, "expr") or getattr(a, "mod", None) for a in args):
            return None
        found = None
        for b in tp.bounds:
            d = self.iface_decls.get(_tn(b))
            if d is None or getattr(b, "groups", None):
                continue
            if len(d.tparams or []) > 1 or (d.embeds and any(e for e in d.embeds)):
                return None
            for m in d.members or []:
                if m.__class__ is FnDecl and m.name == fn.name:
                    found = (d, m)
        if found is None:
            return None
        d, m = found
        if "static" not in (m.flags or set()) or any(p.name == "self" or p.mod or p.variadic or p.default is not None for p in m.params or []) \
                or len(m.params or []) != len(args):
            return None
        mp = {"Self": nm}
        for tpd in d.tparams or []:
            mp[tpd.name] = nm
        mtps = {t.name for t in m.tparams or []} - set(mp)
        keep = {nm} | mtps

        def conv(t):
            r = self.ty_of_type(self.renamed(t, mp), 0, keep)
            return fix(r)

        def fix(t):
            if t.__class__ is tuple and t and t[0] == "param" and t[1] == nm:
                return ("rigid", nm)
            if t.__class__ is tuple:
                return tuple(fix(x) if x.__class__ in (tuple, list) else x for x in t)
            if t.__class__ is list:
                return [fix(x) if x.__class__ in (tuple, list) else x for x in t]
            return t

        binds = {}

        def fit(pt, at):
            if pt is None or at is None:
                return True
            if pt.__class__ is tuple and pt[0] == "param":
                if pt[1] in binds:
                    return fit(binds[pt[1]], at)
                binds[pt[1]] = at
                return True
            if pt.__class__ is tuple and at.__class__ is tuple and pt[0] == "appv" and at[0] == "appv":
                return pt[1] == at[1] and len(pt[2]) == len(at[2]) and all(fit(x, y) for x, y in zip(pt[2], at[2]))
            if (pt.__class__ is tuple and pt[0] in ("appv", "ctor")) or (at.__class__ is tuple and at[0] in ("appv", "ctor")):
                return True
            return tys.compatible(pt, at)
        for a, p in zip(args, m.params or []):
            pt = conv(p.type)
            at = self.arg_ty.get(id(a.expr))
            if at is None:
                at = self.node_ty.get(id(a.expr))
            if not fit(pt, at):
                self.err(n.line, f"mismatched types: expected `{tshow(pt)}`, found `{tshow(at)}` (in the argument for `{p.name}` of `{d.name}.{m.name}`)")
                break
        rt = conv(m.ret) if m.ret is not None else None
        return tys.subst(rt, binds) if rt is not None and mtps else rt

    def source_elem(self, t):
        """A user type with `fn to_stream(self) Stream[T]` is a pipeline source of `T` (the type's own type arguments are not tracked)."""
        m = self.methods.get((t[1], "to_stream"))
        if m is None or m.tparams or m.ret is None or t[0] == "app":
            return None
        r = self.ty_of_type(m.ret)
        if r.__class__ is tuple and r[0] == "app" and r[1] in ("Stream", "List", "Array") and len(r[2]) == 1 and not self.has_unsettled(r[2][0]):
            return r[2][0]
        return None

    def check_tparam_member(self, n, t):
        """`x.m` where x has the type parameter `T`: m must come from T's bounds, or be a function that takes x (`x.m()` is `m(x)`)."""
        tp = self.tp_decl.get(t[1])
        if tp is None or tp.where or n.name in self.fns or n.name in self.prelude or n.name in self.globals \
                or n.name in self.consumes or n.name in self.load_sigs():
            return
        names = [_tn(b) for b in tp.bounds or []]
        allowed = set()
        for b in names:
            m = self.iface_members(b)
            if m is None:
                return
            allowed |= m
        if n.name in allowed:
            return
        if not names:
            self.err(n.line, f"`{t[1]}` has no bound, so `{n.name}` is not available on it: add a bound that provides `{n.name}`")
        else:
            self.err(n.line, f"`{n.name}` is not provided by the bound{'s' if len(names) > 1 else ''} of `{t[1]}` ({', '.join(names)})")

    def e_Field(self, n, sc):
        o = n.obj
        if o.__class__ is Name and sc.find(o.name) is None and f"{o.name}.{n.name}" in self.pkg_calls:
            return self.fn_value_type(f"{o.name}.{n.name}"), None       # `map(stats.mean)`: a package function used as a value
        if o.__class__ is Name and o.name in self.enums and sc.find(o.name) is None and o.name not in self.fns \
                and o.name not in self.tuples and o.name not in self.aliases:
            ed = self.enums[o.name]
            if not any(c.name == n.name for c in ed.cases) and not self.has_member(ed.name, n.name) \
                    and n.name not in self.fns and n.name not in ("values", "value_of", "from_index"):
                self.err(n.line, f"`{ed.name}` has no case `{n.name}`; its cases are " + ", ".join(f"`{c.name}`" for c in ed.cases))
            cs0 = next((c for c in ed.cases if c.name == n.name), None)
            if cs0 is not None and not (cs0.fields or []) and not getattr(ed, "tparams", None) and not getattr(ed, "fields", None) \
                    and id(n) not in self.callee_fields:
                return ("named", ed.name), None              # `Color.Red` is a Color
        if o.__class__ is Name and o.name in self.tuples and sc.find(o.name) is None and o.name not in self.fns:
            sp = self.prop_in(self.tuples[o.name], n.name)       # `Account.rate`: a static property, read through the type
            if sp is not None and sp.static:
                return self.ty_of_type(sp.type), None
        if o.__class__ is Name and self.any_vars:
            av = self.any_vars.get(sc.find(o.name)) if sc.find(o.name) is not None else None
            if av is not None:
                mem = [self.iface_members(i) for i in av[1]]
                if mem and all(m is not None for m in mem) and not any(n.name in m for m in mem) and n.name not in self.fns \
                        and n.name not in self.load_sigs() and n.name not in self.prelude_method_names() \
                        and not any(k[1] == n.name for k in self.methods):
                    self.err(n.line, f"`{o.name}` is an `any {'`, `'.join(av[1])}`: it shows only what the interface declares, and `{n.name}` is not one of its members")
        t = self.t(n.obj, sc)
        if t.__class__ is tuple and t[0] == "rowtup" and n.name.__class__ is str:
            if n.name in t[2]:
                return t[1][t[2].index(n.name)], None
            self.err(n.line, f"`{n.name}` is not one of the fields this parameter promises (`{self.row_show(t)}`): only those can be used; "
                             f"add `{n.name}` to the type, or take a declared tuple type")
            return None, None
        if t.__class__ is tuple and t[0] == "tup" and n.name.__class__ is int and not any(
                x.__class__ is tuple and x and x[0] == "spread" for x in t[1]):
            if n.name >= len(t[1]):
                self.err(n.line, f"tuple index {n.name} is out of range: the tuple has {len(t[1])} fields")
                return None, None
            return t[1][n.name], None                    # `.1` of `(Int, String)` is the String
        if t.__class__ is tuple and t[0] == "tup" and n.name.__class__ is str and id(n) not in self.callee_fields and len(t) > 2 and t[2] \
                and all(l is not None for l in t[2]) and not any(x.__class__ is tuple and x and x[0] == "spread" for x in t[1]):
            if n.name in t[2]:
                return t[1][t[2].index(n.name)], None
            if n.name not in self.fns and n.name not in self.load_sigs() and n.name not in self.prelude_method_names() \
                    and not any(k[1] == n.name for k in self.methods):
                self.err(n.line, f"`{tshow(t)}` has no field `{n.name}` (it has {', '.join('`' + str(l) + '`' for l in t[2])})")
            return None, None
        if t.__class__ is tuple and t[0] == "rigid":
            tpd = self.tp_decl.get(t[1])
            rbs = [self.ty_of_type(b) for b in (tpd.bounds if tpd is not None else []) if b.__class__ is TTuple]
            rbs = [b for b in rbs if b.__class__ is tuple and b[0] == "rowtup"]
            if rbs and n.name.__class__ is str and id(n) not in self.callee_fields:
                for rb in rbs:
                    if n.name in rb[2]:
                        return rb[1][rb[2].index(n.name)], None           # a field the bound promises
                if n.name not in self.fns and n.name not in self.load_sigs() and n.name not in ("update", "replace", "modify"):
                    self.err(n.line, f"`{n.name}` is not one of the fields the bound of `{t[1]}` promises (`{self.row_show(rbs[0])}`): "
                                     f"add `{n.name}` to the bound")
                return None, None
            self.check_tparam_member(n, t)
            return None, None
        if t.__class__ is tuple and t[0] == "named" and t[1] in self.tuples:
            for f in self.tuples[t[1]].fields or []:
                if f.name == n.name:
                    fum = self.union_members(f.type)
                    if fum is not None:
                        self.union_paths[id(n)] = fum
                        pk = self.path_key(n, sc)
                        if pk is not None and pk in self.narrow_paths:
                            return self.narrow_paths[pk], None
                        return ("unionv", " | ".join(fum)), None
                    return self.ty_of_type(f.type), None
            pd = self.prop_in(self.tuples[t[1]], n.name)
            if pd is not None:
                if pd.static:
                    self.err(n.line, f"`{n.name}` is a static property of `{t[1]}`: write `{t[1]}.{n.name}`")
                return self.ty_of_type(pd.type), None
            self.no_such_field(n, t[1], self.tuples[t[1]])
        if t.__class__ is tuple and t[0] == "app" and t[1] in self.tuples:
            td = self.tuples[t[1]]
            if len(td.tparams or []) == len(t[2]):
                for f in td.fields or []:
                    if f.name == n.name:
                        ft = self.ty_of_type(f.type, 0, {tp.name for tp in td.tparams})
                        return tys.subst(ft, {tp.name: a for tp, a in zip(td.tparams, t[2])}), None
                pd = self.prop_in(td, n.name)
                if pd is not None and not pd.static:
                    ft = self.ty_of_type(pd.type, 0, {tp.name for tp in td.tparams})
                    return tys.subst(ft, {tp.name: a for tp, a in zip(td.tparams, t[2])}), None
                self.no_such_field(n, t[1], td)
        if t.__class__ is tuple and t[0] == "tup" and str(n.name).isdigit() and id(n) not in self.callee_fields \
                and not any(i.__class__ is tuple and i[0] == "spread" for i in t[1]) and int(n.name) >= len(t[1]):
            self.err(n.line, f"a tuple of {len(t[1])} has no item `.{n.name}` (items count from 0)")
        if t.__class__ is tuple and t[0] == "app" and t[1] in ("Option", "Result") and t[1] not in self.tuples and t[2] \
                and t[2][0] not in self.SCAL and not (t[2][0].__class__ is tuple and t[2][0][0] == "app" and t[2][0][1] in ("List", "Array", "Set", "Dict")):
            return None, None                            # an Option or Result of a tuple forwards field access to the tuple
        if t.__class__ is tuple and t[0] == "app" and t[1] in ("List", "Array", "Set", "Dict", "Ring", "Stream", "Option", "Result") and t[1] not in self.tuples \
                and id(n) not in self.callee_fields and isinstance(n.name, str) and not n.name.isdigit():
            hint = f"; it is a function, so call it: `.{n.name}()`" if (n.name in self.load_sigs() or n.name in self.fns) else ""
            self.err(n.line, f"a `{t[1]}` has no field `{n.name}`{hint}")
        if (t in INTS or t in ("String", "Bool", "Float", "Char", "Decimal")) and id(n) not in self.callee_fields \
                and isinstance(n.name, str) and not n.name.isdigit() and n.name not in self.fns and n.name not in self.globals \
                and not any(k[1] == n.name for k in self.methods) and n.name not in self.load_sigs() and n.name not in ("len",):
            self.err(n.line, f"a `{t}` has no field `{n.name}`")             # `x.foo` on a number or string
        return None, None

    def prop_in(self, td, name):
        """The PropertyDecl called `name` in a tuple declaration (stored or not), or None."""
        for p in getattr(td, "props", None) or []:
            if p.name == name:
                return p
        return None

    def no_such_field(self, n, tname, td):
        """`p.nope` on a tuple with no such field (a method or function of that name is not a field, so it is left alone)."""
        nm = n.name
        if id(n) in self.callee_fields or not isinstance(nm, str) or nm.isdigit() or nm in self.fns or nm in self.globals \
                or any(k[1] == nm for k in self.methods) or nm in self.load_sigs() or getattr(td, "spread", None):
            return
        names = [f.name for f in td.fields or []]
        if any(getattr(f, "name", None) in (None, "...") for f in td.fields or []):
            return
        self.err(n.line, f"`{tname}` has no field `{nm}`" + (f"; its fields are {', '.join('`'+x+'`' for x in names)}" if names else ""))

    def settle_mixed(self, node, expected):
        """A collection literal whose elements disagree is an error unless the type expected where it is used names a union
        (`List[Int | String]`), a type parameter, or anything else the elements might convert into.  `expected` None means
        nothing is expected (a binding without an annotation, an argument of a library function)."""
        m = self.mixed_lits.pop(id(node), None)
        if m is None:
            return
        def plain(x):                                    # a type with no union, type parameter, or unknown part anywhere in it
            return x is not None and (x.__class__ is str or (x[0] == "app" and all(plain(a) for a in x[2])))
        if expected is None or plain(expected):
            hint = "d Dict[String, Int | Bool] = ..." if "Dict(" in m[1] else "xs List[Int | String] = ..."
            self.err(m[0], m[1] + f"; to mix them, declare a union, as in `{hint}`")

    def arity_clash(self, ft, count):
        """True when a lambda of `count` parameters cannot be used where the function type `ft` is expected.  A lambda with
        several parameters may also take apart a single tuple argument (`(k, v): ...` over the entries of a Dict), so that
        is allowed when the one parameter is a tuple of that many fields, or is not known well enough to say."""
        if not self.arity_known(ft) or len(ft[1]) == count:
            return False
        if len(ft[1]) == 1 and count > 1:
            p = self.base(ft[1][0])
            if p is None or self.has_unsettled(p) and not (p.__class__ is tuple and p[0] == "tup"):
                return False
            if p.__class__ is tuple and p[0] == "tup":
                return len(p[1]) != count
            if p.__class__ is tuple and p[0] == "named" and p[1] in self.tuples:
                return len(self.tuples[p[1]].fields or []) != count
            return True
        return True

    def arity_known(self, ft):
        """True when a function type states its parameter count (no parameter standing for a whole argument list)."""
        return all(not (p.__class__ is tuple and p[0] in ("param", "rigid", "appv", "ctor", "tapp")) for p in ft[1])

    def e_Lambda(self, n, sc):
        inner = Sc(sc, open_=not n.params)
        inner.fnb = True
        expect, self.lam_expect = self.lam_expect, None
        if expect is None:
            expect = self.lam_hint.pop(id(n), None)
        if expect and expect[0] == "fn" and n.params and self.arity_clash(expect, len(n.params)):
            self.err(n.line, f"this function takes {len(n.params)} parameter{'s' if len(n.params) != 1 else ''}, but it is used where one with {len(expect[1])} is expected")
        eps = expect[1] if expect and len(expect[1]) == len(n.params or []) else ()
        ptypes = []
        for i, p in enumerate(n.params or []):
            pty = self.ty_of_type(p.type) if p.type is not None else (self.base_free(eps[i]) if eps else None)
            ptypes.append(pty)
            if p.name:
                inner.vars[p.name] = Var(pty, False, self.loop_depth)
                if p.type is not None:
                    self.var_node[inner.vars[p.name]] = p.type
            if p.pat is not None:
                self.bind_pat(p.pat, inner)
        for nm in n.locals or []:
            inner.vars[nm] = Var(None, False, self.loop_depth)
        saved = (self.fn_ret, self.loop_depth, self.exit_ctx, self.in_fiber)
        self.fn_ret = None
        self.in_fiber = id(n) in self.fiber_lams
        self.exit_ctx = False
        body = n.body
        if body.__class__ is Block and len(body.stmts or []) == 1 and body.stmts[0].__class__ is ExprStmt:
            body = body.stmts[0].e
        elif body.__class__ is ExprStmt:
            body = body.e
        bt = self.ev(body, inner)[0]
        self.fn_ret, self.loop_depth, self.exit_ctx, self.in_fiber = saved
        if n.partial or (body.__class__ is Block and self.leaves_early(body)):
            bt = None                     # a block that returns or uses `?` has more than one way out
        ft = ("fn", tuple(ptypes) or ("Unit",), self.base(bt))       # `() -> T` is written with one Unit parameter, as in sigs.py
        lay = self.lam_layout(n, sc)
        return (ft + (lay,) if lay is not None else ft), None

    def lam_layout(self, lam, sc):
        """The capture layout of a closure: the types of the outer values it uses (sorted, so the order of use does not matter), or None
        for a plain function or when a captured type is not known yet."""
        if lam.partial:
            return None
        names = self.lambda_captures(lam, sc)
        if not names:
            return ()
        shown = []
        for nm in names:
            v = sc.find(nm)
            t = getattr(v, "ty", None)
            if t is None or self.has_unsettled(t):
                return None
            shown.append(tys.show(self.base(t)))
        return tuple(sorted(shown))

    def layout_text(self, lay):
        return "with (" + ", ".join(lay) + ")" if lay else "with no captures"

    @staticmethod
    def leaves_early(e):
        """True when `e` holds a `return` or `?` outside any nested lambda or function."""
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, N):
                if x.__class__ in (Return, Q):
                    return True
                if x.__class__ is Lambda:
                    continue
                stack.extend(getattr(x, f, None) for f in x._fields)
            elif isinstance(x, (list, tuple)):
                stack.extend(x)
        return False

    @staticmethod
    def base_free(t):
        """An expected parameter type, or None when it still holds a type parameter that nothing has fixed."""
        return None if t is None or tys.params_in(t) else t

    def e_PH(self, n, sc):
        """A placeholder (`_`, `_2`, or the missing side of an operator section) has the type of the lambda parameter it stands for."""
        v = sc.find(f"_{getattr(n, 'idx', None) or 1}")
        t = getattr(v, "ty", None) if v is not None else None
        return (t, None) if t is not None else (None, None)

    def e_DoRecv(self, n, sc):
        t = self.t(n.recv, sc)
        inner = Sc(sc, open_=True)
        if n.kind == "update":
            self.check_update(t, n.body, inner)
            return (t if t.__class__ is tuple and t[0] in ("named", "app") and self.tuple_decl_of(t) is not None else None), None
        self.ev(n.body, inner)
        return None, None

    def tuple_decl_of(self, t):
        """The declaration of the tuple type `t` (`("named", P)` or `("app", Box, args)`), else None."""
        if t.__class__ is tuple and t[0] in ("named", "app") and isinstance(t[1], str):
            return self.tuples.get(t[1])
        return None

    def check_update(self, t, lines, sc):
        """`p.update` lines: each name is a field of the tuple (or one of its properties), and the new value has the field's type.
        A nested block updates a tuple-typed field the same way; `&` is the field's current value."""
        td = self.tuple_decl_of(t)
        known = td is not None and not getattr(td, "spread", None) \
            and not any(getattr(f, "name", None) in (None, "...") for f in td.fields or [])
        keep = {tp.name for tp in getattr(td, "tparams", None) or []} if td is not None else set()
        binds = {}
        if td is not None and t[0] == "app" and len(t[2]) == len(td.tparams or []):
            binds = {tp.name: a for tp, a in zip(td.tparams, t[2])}
        have = self.row_fields(t) if td is None and t.__class__ is tuple and t[0] in ("tup", "rowtup") else None
        if have is None and td is None and t.__class__ is tuple and t[0] == "rigid":
            tpd = self.tp_decl.get(t[1])
            rbs = [self.ty_of_type(b) for b in (tpd.bounds if tpd is not None else []) if b.__class__ is TTuple]
            rbs = [b for b in rbs if b.__class__ is tuple and b[0] == "rowtup"]
            if rbs:
                have = {}
                for rb in rbs:
                    have.update(self.row_fields(rb) or {})
        for ln in lines or []:
            ft = None
            union_heads = None
            if have is not None:                      # a labeled or open tuple type: the fields it names
                if ln.name in have:
                    ft = have[ln.name]
                elif ln.name not in self.fns:
                    self.err(ln.line, f"`{tshow(t)}` has no field `{ln.name}` to update (it has {', '.join('`' + str(k) + '`' for k in have)})")
            if known:
                f = next((f for f in td.fields or [] if f.name == ln.name), None)
                if f is not None:
                    um = self.union_members(f.type)
                    if um is None and isinstance(f.type, TUnion):
                        um = self.union_members(f.type)
                    union_heads = {x.split("[")[0].split(".")[-1] for x in um} if um is not None else None
                    ft = None if um is not None or isinstance(f.type, TUnion) else self.ty_of_type(f.type, 0, keep)
                    if ft is not None and binds:
                        ft = tys.subst(ft, binds)
                elif self.prop_in(td, ln.name) is None and ln.name not in self.fns:
                    names = [x.name for x in td.fields or []]
                    self.err(ln.line, f"`{td.name}` has no field `{ln.name}` to update" + (f"; its fields are {', '.join('`' + x + '`' for x in names)}" if names else ""))
            if ln.nested is not None:
                self.check_update(ft, ln.nested, sc)
                continue
            saved, self.upd_cur = getattr(self, "upd_cur", None), ft
            try:
                vt, c = self.ev(ln.expr, sc)
            finally:
                self.upd_cur = saved
            if ft is not None and vt is not None:
                self.compat(ft, vt, c, ln.line)
            elif union_heads is not None and ln.expr is not None:
                h = vt[1] if vt.__class__ is tuple and vt[0] in ("named", "app") and isinstance(vt[1], str) else vt if isinstance(vt, str) else None
                if h is not None and str(h).split(".")[-1] not in union_heads and not any(x in union_heads for x in ("Int", "Float") if h in ("Int", "Float", "Decimal")) \
                        and not (vt.__class__ is tuple and vt[0] == "bounded"):
                    self.err(ln.line, f"`{ln.name}` of `{td.name}` holds one of {', '.join('`' + x + '`' for x in sorted(union_heads))}, not a `{tshow(vt)}`")

    def e_UpdCur(self, n, sc):
        return getattr(self, "upd_cur", None), None

    def e_UpdLine(self, n, sc):
        self.ev(n.expr, sc)
        self.ev(n.nested, sc)
        return None, None

    def e_SqlE(self, n, sc):
        self.ev(n.conn, sc)
        for p in n.parts or []:
            if isinstance(p, tuple):
                self.ev(p[1], sc)
        return None, None

    # blocks and statements
    def diverges(self, stmts):
        if not stmts:
            return False
        last = stmts[-1]
        if last.__class__ is ExprStmt:
            last = last.e
        return last.__class__ in (Return, Break, Continue, TodoE)

    def e_Block(self, n, sc, new_scope=True):
        if not SESS["on"]:
            return self._e_Block0(n, sc, new_scope)
        start = len(SESS["vars"])
        r = self._e_Block0(n, sc, new_scope)
        self.check_endpoints_in(start, n.line)
        return r

    def _e_Block0(self, n, sc, new_scope=True):
        inner = Sc(sc) if new_scope else sc
        if new_scope and id(n) in self.loop_bodies:
            inner.loopbody = True
            inner.label = self.loop_labels.get(id(n))
        stmts = n.stmts or []
        saved = self.exit_ctx
        self.exit_ctx = saved or self.diverges(stmts)
        last = (None, None)
        saved_paths = self.narrow_paths
        narrowed = False
        in_loop = id(n) in self.loop_bodies
        rf_mark = len(self.ifacts)
        lost = {}
        for k, st in enumerate(stmts):
            if lost:
                from .tally import names_in
                used = set(names_in(st))
                for nm in [x for x in lost if x in used]:
                    self.err(getattr(st, "line", 0) or n.line, f"`{nm}` is changed inside the loop (line {lost[nm]}) only for the loop's own condition, so here it still has "
                                                              f"its old value: write `{nm}@1` in the loop to change this one, or give it back with `else {nm}`")
                    del lost[nm]
                if st.__class__ is Assign and st.targets.__class__ is PBind:
                    lost.pop(st.targets.name, None)
            self.last_loop_lost = {}
            if k == len(stmts) - 1 and st.__class__ is ExprStmt and st.e.__class__ is Name and new_scope:
                self.tail_ctx.setdefault(id(st.e), (inner, {}))          # a tail that is a name is looked up where the block bound it
            if k == len(stmts) - 1 and st.__class__ is ExprStmt and self.rf_is_exit(st.e):
                self.rf_exit(st.e, inner)
            last = self.ev(st, inner)
            if self.last_loop_lost:
                lost = {**lost, **self.last_loop_lost}
            self.last_loop_lost = {}
            self.rf_push(self.rf_fall(st, inner))
            if st.__class__ is Assign:
                self.rf_push(self.rf_bind_fact(st, inner))
            if st.__class__ is ExprStmt and (k < len(stmts) - 1 or in_loop) and last[0].__class__ is tuple and last[0][0] == "app" \
                    and last[0][1] == "Result" and st.e.__class__ in (Call, Pipe, RunE):
                self.diags.append(Diag(getattr(st, "line", 0) or n.line, "this `Result` is dropped, so an `Err` would go unnoticed: "
                                       "use `?` to pass it on, `when` or `else` to handle it, or write `\\ call()` to drop it on purpose", "warning"))
            ff = self.fallthrough_facts(st, inner)
            if ff:
                _sc, paths = self.apply_facts(inner, ff, same_scope=True)
                if paths:
                    self.narrow_paths = {**self.narrow_paths, **paths}
                narrowed = True
        if narrowed:
            for te in self.tails(n):
                self.tail_ctx.setdefault(id(te), (inner, dict(self.narrow_paths)))
        elif self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn" and len(self.fn_ret) > 3:
            for te in self.tails(n):             # a returned closure variable is looked up where it was bound
                self.tail_ctx.setdefault(id(te), (inner, dict(self.narrow_paths)))
        elif self.fn_ret is not None and new_scope and any(st.__class__ is Assign for st in stmts):
            for te in self.tails(n):             # a result that is a local of this block is looked up in the block's scope
                self.tail_ctx.setdefault(id(te), (inner, dict(self.narrow_paths)))
        self.narrow_paths = saved_paths
        del self.ifacts[rf_mark:]
        self.exit_ctx = saved
        if stmts and stmts[-1].__class__ is not ExprStmt:
            return None, None
        return last

    def e_UsingDecl(self, n, sc):
        t, c = self.ev(n.expr, sc)
        if sc.usings is None:
            sc.usings = {}
        sc.usings[n.name] = t
        return None, None

    def check_using_args(self, fd, n, args):
        """A call that writes `using` for a parameter: some enclosing scope must hold a value of its type, and the nearest scope that does
        must hold exactly one."""
        ups = [p for p in fd.params or [] if p.mod == "using" and p.name]
        marks = [a for a in args if getattr(a, "mod", None) == "using" and getattr(a, "expr", 1) is None]
        if not ups or not marks:
            return
        named = {a.label for a in marks if a.label}
        free = [p for p in ups if p.name not in named]
        for a in marks:
            p = next((q for q in ups if q.name == a.label), None) if a.label else (free.pop(0) if free else None)
            if p is not None:
                self.check_using_param(p, getattr(self, "cur_sc", None), n.line)

    def check_using_param(self, p, sc, line):
        pt = self.ty_of_type(p.type) if p.type is not None else None
        if pt is None or tys.is_wild(pt):
            return
        seen = set()
        s = sc
        while s is not None:
            if s.usings:
                seen.update(s.usings)
                exact = [k for k, t in s.usings.items() if t == pt]
                if len(exact) > 1:
                    self.err(line, f"ambiguous `using` for parameter `{p.name}`: {', '.join(exact)} are in the same scope; keep one, or pass the value yourself")
                    return
                if any(t is None or tys.compatible(pt, t) for t in s.usings.values()):
                    return
            s = s.parent
        if self.top_using_names - seen:
            return                  # a top-level `using` declared later in the file may be the one
        self.err(line, f"no `using` value of type `{tshow(pt)}` in scope for parameter `{p.name}`: declare `using x = ...` in an enclosing scope, or pass one")

    def e_ExprStmt(self, n, sc):
        return self.ev(n.e, sc)

    def e_TrailIf(self, n, sc):
        self.ev(n.cond, sc)
        self.ev(n.stmt, sc)
        return None, None

    def e_Return(self, n, sc):
        t, c = self.ev(n.e, sc)
        if n.e is not None:
            self.rf_exit(n.e, sc)
        if n.e is not None and getattr(self, "cur_fn", None) is not None and n.e.__class__ is not Name:
            self.tag_value(n.e, self.cur_fn.ret, t)
        if n.e is not None:
            self.settle_mixed(n.e, self.fn_ret)
        if self.fn_ret is not None and n.e is not None:
            self.compat(self.fn_ret, t, c, n.line)
        return None, None

    def e_Break(self, n, sc):
        if self.loop_depth == 0 and not getattr(n, "daemon", None) and n.label is None:
            self.err(n.line, "`break` is only for use inside a loop")
        bt = self.ev(n.e, sc)[0]
        if n.e is not None and n.label is None and self.break_tys and bt is not None:
            self.break_tys[-1].append(bt)
        self.check_label(n)
        return None, None

    def e_Continue(self, n, sc):
        if self.loop_depth == 0 and n.label is None:
            self.err(n.line, "`continue` is only for use inside a loop")
        self.check_label(n)
        return None, None

    def check_label(self, n):
        if n.label is not None and n.label not in self.labels:
            self.err(n.line, f"no loop labeled `#{n.label}`")

    def handle_ret(self, t):
        """The handle type named by `t` (H or Result[H, E]), or None."""
        if t.__class__ is not TName or not t.path:
            return None
        if t.path[-1] in self.handle_types:
            return t.path[-1]
        if t.path[-1] == "Result" and t.groups and t.groups[0]:
            g = t.groups[0][0]
            if g.__class__ is TName and g.path and g.path[-1] in self.handle_types:
                return g.path[-1]
        return None

    def holds_resource(self, t):
        """A value whose static type is a generic tuple instantiated with a resource (`Box[ChanW[Int]]`) is itself a resource."""
        if t.__class__ is not tuple or len(t) != 3 or t[0] != "app" or t[1] not in self.tuples:
            return False

        def res(x):
            if isinstance(x, str):
                return x in RES_TYPES or x in self.handle_types or x in self.res_tuples
            if x.__class__ is tuple and len(x) == 3 and x[0] == "app":
                return x[1] in RES_TYPES or x[1] in self.handle_types or (x[1] in self.tuples and any(res(y) for y in x[2]))
            if x.__class__ is tuple and len(x) == 2 and x[0] == "named":
                return x[1] in self.res_tuples
            return False
        return any(res(a) for a in t[2])

    def is_resource_expr(self, e):
        wrapped = False
        while e.__class__ in (Q, Move):
            wrapped = wrapped or e.__class__ is Q
            e = e.e
        if e.__class__ is Call:
            f = e.fn
            if f.__class__ is GenApp:
                f = f.base
            if f.__class__ is Name and (f.name in RES_MAKERS or f.name in self.handle_makers or f.name in self.res_tuples):
                return True
            if f.__class__ is Name and f.name in self.fns and len(self.fns[f.name]) == 1:
                r = self.fns[f.name][0].ret            # a function whose result is a resource
                if self.is_res_type(r):
                    return True
                if (wrapped and r.__class__ is TName and r.path and r.path[-1] == "Result"
                        and r.groups and r.groups[0] and self.is_res_type(r.groups[0][0])):
                    return True
            if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name == "Connection":
                return True
        return False

    def literal_count(self, head, v):
        """How many elements the literal `v` of the collection `head` has, or None when that is not known from the text."""
        if head == "Array" and v.__class__ is TupleE:
            if any(sp for _l, _e, sp in v.items):
                return None
            return len(v.items)
        if v.__class__ is not Call or v.fn.__class__ is not Name or v.fn.name != head or v.trailing is not None or head in self.tuples:
            return None
        if any(getattr(a, "mod", None) or getattr(a, "spread", None) or a.expr.__class__ is CompE for a in v.args):
            return None
        if head == "Dict":
            keys = [a.label for a in v.args]
            return None if any(k is None for k in keys) else len(set(keys))
        if head == "Set":
            lits = [(a.expr.__class__.__name__, getattr(a.expr, "v", None)) for a in v.args if a.expr.__class__ in (IntLit, StrLit)]
            return len(v.args) - (len(lits) - len(set(lits)))
        return len(v.args)

    def check_literal_capacity(self, n, ann):
        """`a: Set[Int][8] = Set(1, 2)` says 8 on the left and 2 on the right; the size written on a declaration must be the literal's.
        Room is written on the constructor (`Set[Int][8](1, 2)`), and a value with no known count (a comprehension) takes the declared size."""
        from .values import GC
        a = n.ann
        if (GC[0] and a.__class__ is TName and a.path[-1] != "Array") or a.__class__ is not TName or a.path[-1] not in ("Set", "List", "Dict", "Array") or len(a.groups or []) < 2 or a.path[-1] in self.tuples:
            return
        g = a.groups[1]
        g = g[0] if isinstance(g, list) and g else g
        size = self.const_int(g.expr) if g.__class__ is TExpr else None
        if size is None and g.__class__ is TExpr and g.expr.__class__ is Name and isinstance(self.consts.get(g.expr.name), int):
            size = self.consts[g.expr.name]
        head = a.path[-1]
        k = self.literal_count(head, n.value) if size is not None else None
        if head == "Array" and n.value.__class__ is not TupleE:
            return                                  # an `Array(...)` call is checked as a type below
        if k is not None and k != 0 and k != size:        # an empty literal takes the declared size
            what = f"the declared size {size} does not match the {k} element{'' if k == 1 else 's'} of this {head} literal; "
            if head == "Array":
                self.err(n.line, what + f"an Array has exactly the elements it is written with, so write {k} or leave the size out")
            else:
                args = ", ".join("..." if x is None else tshow(x) for x in ann[2]) if ann.__class__ is tuple and ann[0] == "app" else "..."
                self.err(n.line, what + f"write the size you mean on the constructor to give it room (`{head}[{args}][{size}](...)`), "
                         f"or write {k}, or leave the size out")

    def check_marr(self, n):
        """`g: MultiArray[Int][2, 3] = (1, 2 ; 3, 4)`: the literal's shape must be the declared one, and its rows equally long."""
        a, v = n.ann, n.value
        if v.__class__ is not MArr or a.__class__ is not TName or a.path != ["MultiArray"] or len(a.groups or []) != 2:
            return
        dims = []
        for g in a.groups[1]:
            d = self.const_int(g.expr) if g.__class__ is TExpr else None
            if not isinstance(d, int):
                return
            dims.append(d)
        cols = {len(cells) for cells, _lv in v.rows}
        if len(cols) != 1:
            self.err(n.line, "the rows of this MultiArray literal have different lengths (" + ", ".join(str(c) for c in sorted(cols)) + " cells)")
            return
        per_layer, cnt = [], 0
        for _cells, level in v.rows:
            cnt += 1
            if level >= 2:
                per_layer.append(cnt)
                cnt = 0
        if cnt:
            per_layer.append(cnt)
        shape = ([len(per_layer)] if len(per_layer) > 1 else []) + [per_layer[0], cols.pop()]
        if shape != dims:
            fmt = lambda xs: "[" + ", ".join(str(x) for x in xs) + "]"
            self.err(n.line, f"the declared shape {fmt(dims)} does not match this literal, whose shape is {fmt(shape)}")

    def unstable_names(self, counts=True):
        """Names, in the current function (or the top level), that might not keep one length: bound more than once, passed as a `ref`
        argument, the receiver of a `ref` method, or changed with `+=` and the like.  Cached per function."""
        root = getattr(self, "cur_fn", None) or self.top_prog
        cache = self.__dict__.setdefault("_unstable", {})
        r = cache.get((id(root), counts))
        if r is None:
            r, seen = set(), {}
            if root.__class__ is FnDecl:
                r |= {p.name for p in root.params or [] if p.mod == "ref" and p.name}
            ref_methods = {m.name for m in self.methods.values() if "ref_self" in (getattr(m, "flags", None) or ())}

            def walk(x):
                if isinstance(x, (list, tuple)):
                    for y in x:
                        walk(y)
                    return
                if not hasattr(x, "_fields"):
                    return
                k = x.__class__
                if k is PBind:
                    seen[x.name] = seen.get(x.name, 0) + 1
                elif k is Arg and x.mod in ("ref", "move") and x.expr.__class__ is Name:
                    r.add(x.expr.name)
                elif k is Assign and x.op != "=":
                    for t in (x.targets if isinstance(x.targets, list) else [x.targets]):
                        if t.__class__ is PBind:
                            r.add(t.name)
                elif k is Call and x.fn.__class__ is Field and x.fn.name in ref_methods and x.fn.obj.__class__ is Name:
                    r.add(x.fn.obj.name)
                for f in x._fields:
                    walk(getattr(x, f))
            walk(root)
            if counts:
                r |= {nm for nm, cnt in seen.items() if cnt > 1}
            cache[(id(root), counts)] = r
        return r

    def array_size(self, n):
        """The element count of the Array that the binding `n` creates, when the text gives it: `Array(1, 2, 3)` or `a: Array[T][3] = ...`."""
        a = n.ann
        if a.__class__ is TName and a.path == ["Array"] and "Array" not in self.tuples and len(a.groups or []) == 2:
            g = a.groups[1]
            g = g[0] if isinstance(g, list) and g else g
            sz = self.const_int(g.expr) if g.__class__ is TExpr else None
            return sz if isinstance(sz, int) else None
        if a is None and n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name == "List" \
                and "List" not in self.tuples and "List" not in self.fns and n.targets.__class__ is PBind \
                and n.targets.name not in self.unstable_names():
            return self.literal_count("List", n.value)        # a `List` bound once, never changed through `ref`: its length is the text's
        unsized = a.__class__ is TName and a.path == ["Array"] and "Array" not in self.tuples and len(a.groups or []) == 1
        if (a is None or unsized) and n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name == "Array" \
                and "Array" not in self.tuples and "Array" not in self.fns:
            return self.literal_count("Array", n.value)
        if unsized and n.value.__class__ is TupleE and n.value.items and all(i[0] is None and not i[2] for i in n.value.items):
            return len(n.value.items)          # `x: Array[Int] = (1, 2, 3)`: the value gives the size
        return None

    def warn_shadow(self, nm, sc, n):
        """Binding a name in a deeper block hides the outer one until the block ends, a warning (Spec section 1).  When the line also
        reads the outer name (`total = total + x`, `total += x`), it is an error: one name would mean the old value on the right and
        a new variable on the left."""
        s, d = sc, 0
        while s is not None:
            if nm in s.vars:
                if d > 0 and not (d == 1 and s.fnb) and not nm.startswith("_"):      # a function's parameters share its body block
                    from .tally import names_in
                    if n.op != "=" or nm in names_in(n.value):
                        form = f"{nm} {n.op} ..." if n.op != "=" else f"{nm} = ... {nm} ..."
                        self.err(n.line, f"`{form}` reads the outer `{nm}` but defines a new `{nm}` that disappears when this block ends, so the outer one never changes: "
                                         f"write `{nm}@1 {n.op} ...` to change the outer one (or `reduce` to fold a stream)")
                    else:
                        self.diags.append(Diag(n.line, f"`{nm}` here is a new `{nm}` that hides the outer one until this block ends; "
                                                       f"write `{nm}@1` to change the outer one", "warning"))
                return
            if s.fnb:
                return
            s, d = s.parent, d + 1

    def warn_place_shadow(self, tgt, sc, n):
        """`a(i) = v` or `p.x = v` in a nested block, where `a` or `p` belongs to an outer block: the write changes a copy that is
        gone when the block ends, so the outer value never changes.  The same mistake as `total += x` (see `warn_shadow`), and just
        as silent, so it is an error with the same remedy."""
        root = tgt.expr
        while root.__class__ in (Field, Call) and (root.__class__ is Field or root.fn.__class__ in (Field, Name, Call)):
            root = root.obj if root.__class__ is Field else root.fn
        if root.__class__ is not Name or root.name.startswith("_"):
            return
        nm, s, d = root.name, sc, 0
        while s is not None:
            if nm in s.vars:
                if d > 0 and not (d == 1 and s.fnb):
                    self.err(n.line, f"`{nm}` is changed here, but this block works on its own copy of the outer `{nm}`, which is gone when the block ends, "
                                     f"so the outer one never changes: write `{nm}@1` for the outer one, or do the work in a `mutable` block with `in {nm}`")
                return
            if s.fnb:
                return
            s, d = s.parent, d + 1

    def e_Assign(self, n, sc):
        for tg_ in (n.targets if isinstance(n.targets, list) else [n.targets]):
            if tg_.__class__ is PBind:
                ov_ = sc.find(tg_.name)
                if ov_ is not None:
                    ov_.cv = None
        self.rf_prev_stmt = n                              # the `Refine` the parser put after `x Pos = v` reads it
        if n.ann is not None and n.op == "=":
            if n.value.__class__ is Call:
                self.__dict__.setdefault('slot_anns', {})[id(n.value)] = n.ann                   # a collection literal reads its written element type (`with (...)` layouts)
            self.expect_union(n.value, n.ann)
        if n.op in ("+=", "-=", "*=", "/=", "%=") and n.targets.__class__ is PBind:
            t, c = self.ev(Binary(n.op[:-1], Name(n.targets.name, line=n.line), n.value, line=n.line), sc)
        elif n.op in ("+=", "-=", "*=", "/=", "%=") and n.targets.__class__ is PPlace and n.targets.expr.__class__ is Gimme:
            gv_ = self.gimme_var(Gimme(n.targets.expr.n, n.targets.expr.name, line=n.line), Sc(sc), False)       # `count@1 += v` reads the carried copy
            if gv_ is not None and gv_.ty is not None:
                tmp_ = Sc(sc)
                tmp_.vars["__carried"] = Var(gv_.ty)
                t, c = self.ev(Binary(n.op[:-1], Name("__carried", line=n.line), n.value, line=n.line), tmp_)
            else:
                t, c = self.ev(n.value, sc)       # `x += v` is `x = x + v`: the operands are checked as in the sum
        else:
            t, c = self.ev(n.value, sc)
        if id(n) in MUT_RE and t.__class__ is str:
            tg = n.targets if not isinstance(n.targets, list) else n.targets[0]
            if tg.__class__ is PPlace and tg.expr.__class__ is Gimme:
                ov = self.gimme_var(Gimme(tg.expr.n, tg.expr.name, line=n.line), Sc(sc), False)
                nm = tg.expr.name
            elif tg.__class__ is PBind:
                ov, nm = sc.find(tg.name), tg.name
            else:
                ov = nm = None
            if ov is not None and ov.ty.__class__ is str and ov.ty != t and not (ov.ty in INTS and t in INTS):
                self.err(n.line, f"`{nm}` is a mutable `{tshow(ov.ty)}` here and can't be assigned a `{tshow(t)}`: "
                                 f"a variable in a `mutable` block keeps its type")
        ann = self.ty_of_type(n.ann) if n.ann is not None else None
        if n.ann.__class__ is TFn and n.value.__class__ is Lambda and n.value.params and ann.__class__ is tuple and ann[0] == "fn" \
                and self.arity_known(ann) and self.arity_clash(ann, len(n.value.params)):
            self.err(n.line, f"this function takes {len(n.value.params)} parameter{'s' if len(n.value.params) != 1 else ''}, "
                     f"but its declared type has {len(ann[1])}")
        self.note_expected(n.value, ann)
        self.has_expect(n.value, n.ann)
        self.settle_mixed(n.value, ann)
        if n.ann is not None:
            self.check_type_arity(n.ann, n.line)
        if n.ann.__class__ is TAny and n.op == "=" and t is not None:
            bt = self.base(t)
            names = [_tn(n.ann.iface)] + [_tn(x) for x in n.ann.also or []]
            if bt.__class__ is tuple and bt[0] == "any":
                missing = [i for i in names if i not in bt[1]]
            elif all(i in self.iface_decls for i in names):
                missing = [i for i in names if self.implements(bt, i) is False]
            else:
                missing = []
            if missing:
                self.err(n.line, f"`{tshow(bt)}` doesn't implement `{missing[0]}`, so it can't be stored as `any {' + '.join(names)}`")
        if n.ann is not None and n.op == "=":
            if not self.width_assign(n.value, sc, n.ann, n.line, t):
                self.compat(ann, t, c, n.line)
            self.check_union_member(n.ann, t, n.line)
            m = self.union_member_tag(n.ann, t)
            if m is not None:
                UTAGS[id(n.value)] = (n.value, m)
            self.tag_lambda(n.value, n.ann)
            self.tag_declared(n.value, n.ann)
            if n.ann.__class__ is TName and n.ann.path[-1] in ("List", "Array") and n.ann.groups and n.ann.groups[0] \
                    and n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name == n.ann.path[-1]:
                self.tag_ctor_args(n.ann.groups[0][0], n.value)
            self.check_literal_capacity(n, ann)
            self.check_marr(n)
        if n.ann is not None and n.ann.__class__ is TName and n.ann.path[-1] in INTS and n.value.__class__ is Binary \
                and n.value.op in ("<<", ">>") and n.value.r.__class__ is IntLit and not n.value.r.suffix:
            w = {"Int8": 8, "UInt8": 8, "Int16": 16, "UInt16": 16, "Int32": 32, "UInt32": 32}.get(n.ann.path[-1], 64)
            if n.value.r.v >= w:
                self.err(n.line, f"a shift by {n.value.r.v} is at or above the {w}-bit width of `{n.ann.path[-1]}`")
        if n.ann is not None and n.ann.__class__ in (TName, TTuple) and n.value.__class__ in (Call, TupleE):
            self.lit_fit(n.value, n.ann, n.line, False)
        if n.ann is not None and n.ann.__class__ is TName and n.ann.path[-1] in INTS and n.value.__class__ is IntLit:
            self.check_fit(n.ann.path[-1], n.value.v, n.line)
        elif n.ann is not None and n.ann.__class__ is TName and n.ann.path[-1] in INTS and n.value.__class__ in (Binary, Unary):
            cv = self.const_int(n.value)                  # `x: Int8 = 100 + 100`: the constant is worked out and must fit
            r = self.FIT.get(n.ann.path[-1])
            if cv is not None and r and not r[0] <= cv <= r[1]:
                self.err(n.line, f"the constant {cv} does not fit `{n.ann.path[-1]}`")
        elif n.ann is None and n.op == "=" and not isinstance(n.targets, list) and n.targets.__class__ is PBind \
                and n.value.__class__ in (IntLit, Binary, Unary):
            cv = self.const_int(n.value)                  # an unannotated binding is an `Int`
            sfx = n.value.__class__ is IntLit and n.value.suffix
            if cv is not None and not sfx and not -2**63 <= cv <= 2**63 - 1 and -2**63 <= cv <= 2**64 - 1:
                self.err(n.line, f"the constant {cv} does not fit `Int`; give the binding a type such as `UInt64`")
        res = self.is_resource_expr(n.value) or self.holds_resource(t)
        if n.value.__class__ is Name:
            v = sc.find(n.value.name)
            if v is not None and v.resource and n.op == "=":
                self.err(n.line, f"`{n.value.name}` is a resource; write `move {n.value.name}` to move it")
        if n.value.__class__ is Move:
            res = True
        for tgt in (n.targets if isinstance(n.targets, list) else [n.targets]):
            if tgt.__class__ is PPlace:
                self.warn_place_shadow(tgt, sc, n)
                self.check_prop_write(tgt.expr, sc, n.line)
                if tgt.expr.__class__ is Field and n.op == "=" and not isinstance(n.targets, list):
                    ot = self.quiet(tgt.expr.obj, sc)[0]                  # `p.x = "a"`: the field's declared type
                    if ot.__class__ is tuple and ot[0] in ("named", "app") and ot[1] in self.tuples:
                        uf = self.unfold(ot)
                        if uf is not None and tgt.expr.name in uf[2]:
                            ft = uf[1][uf[2].index(tgt.expr.name)]
                            if ft is not None and t is not None and not self.has_unsettled(ft) and not self.has_unsettled(t):
                                self.compat(ft, t, c, n.line)
                root = tgt.expr
                while root.__class__ in (Field, Call) and (root.__class__ is Field or root.fn.__class__ in (Field, Name, Call)):
                    root = root.obj if root.__class__ is Field else root.fn
                if root.__class__ is Name and root.name == "self" and getattr(self, "method_ref", None) == "val" and sc.find("self") is None:
                    self.err(n.line, "this assignment changes only a local copy of `self`, because the method isn't `fn (ref Self)`: declare it that way to change the receiver")
            elif tgt.__class__ is PCon and len(tgt.path or []) == 2 and tgt.path[0] in self.tuples and not tgt.args:
                sp = self.prop_in(self.tuples[tgt.path[0]], tgt.path[1])      # `Account.rate = ...` reads as a pattern
                if sp is not None and sp.static:
                    self.err(n.line, f"`{tgt.path[1]}` is a static property, which is read-only")
            if tgt.__class__ is PBind and n.op == "=" and not isinstance(n.targets, list) and getattr(self, "method_ref", None) == "ref" \
                    and getattr(self, "impl_ty", None) in self.tuples and sc.find(tgt.name) is None and t is not None:
                td_ = self.tuples[self.impl_ty]                  # in a `ref` method (a setter's `field = v`), a bare field name writes that field
                fd_ = next((f for f in td_.fields or [] if f.name == tgt.name), None)
                if fd_ is not None and not getattr(td_, "tparams", None):
                    ft_ = self.ty_of_type(fd_.type)
                    if ft_ is not None and not self.has_unsettled(ft_) and not self.has_unsettled(t):
                        self.compat(ft_, t, c, n.line)
            if tgt.__class__ is PBind:
                carried = sc.loopbody and tgt.name not in sc.vars and self.else_names and sc.parent is not None \
                    and sc.parent.find(tgt.name) is not None \
                    and ((n.op == "=" and tgt.name in self.else_names[-1]) or tgt.name in self.cond_names[-1])
                if carried and self.loop_lost and not (n.op == "=" and tgt.name in self.else_names[-1]) and tgt.name not in self.break_names[-1]:
                    self.loop_lost[-1].setdefault(tgt.name, n.line)      # carried for the condition only: the loop does not hand it back
                if self.in_daemon and sc.parent is not None and sc.parent.find(tgt.name) is not None:
                    carried = True                # a daemon never ends: rebinding at its body level is how its state advances
                if not carried:                  # the loop's `else:` reads the name, so the rebinding is meant to be carried forward
                    self.warn_shadow(tgt.name, sc, n)
                if n.op == "=" and sc.loopbody and tgt.name not in sc.vars and not isinstance(n.targets, list):
                    ov = sc.parent.find(tgt.name) if sc.parent is not None else None      # a name that was bound when the loop began
                    nt = ann or t
                    shape = lambda x: x.__class__ is tuple and x[0] in ("named", "app") and not self.has_unsettled(x)
                    if ov is not None and ov.depth < self.loop_depth and ov.ty != "Unit" and nt != "Unit" and (
                            (ov.ty in self.SCAL and nt in self.SCAL and ov.ty != nt)
                            or (shape(ov.ty) and shape(nt) and ov.ty[1] != nt[1])        # another tuple, enum, or kind of collection
                            or (shape(ov.ty) and nt in self.SCAL) or (ov.ty in self.SCAL and shape(nt))):
                        self.err(n.line, f"`{tgt.name}` is {'an' if str(tshow(ov.ty))[0] in 'AEIOU' else 'a'} `{tshow(ov.ty)}` when the loop begins, so the loop body can't make it {'an' if str(tshow(nt))[0] in 'AEIOU' else 'a'} `{tshow(nt)}`: a name that enters a loop keeps its type")
        if n.op != "=":
            if n.targets.__class__ is PPlace and n.targets.expr.__class__ is Gimme:
                self.gimme_var(n.targets.expr, sc, True)          # `total@serve += x`: the label becomes a layer number
            return None, None
        for tgt in (n.targets if isinstance(n.targets, list) else [n.targets]):
            if tgt.__class__ is PBind:
                sc.vars[tgt.name] = Var(ann or t, res, self.loop_depth)
                if n.ann is not None:
                    self.var_node[sc.vars[tgt.name]] = n.ann
                else:
                    dn = self.decl_node(n.value, sc)           # `x = mk()` is written as `mk` says
                    if dn is not None:
                        self.var_node[sc.vars[tgt.name]] = dn
                    elif n.value.__class__ is Lambda:
                        self.lam_node[sc.vars[tgt.name]] = n.value
                        ln = self.body_node(n.value.body, sc, call_only=True)
                        if ln is not None:
                            self.lam_ret[sc.vars[tgt.name]] = ln
                um = self.union_members(n.ann) if n.ann is not None else (
                    self.union_members(TName([t[1]], [])) if t.__class__ is tuple and len(t) == 2 and t[0] == "named" and t[1] in self.aliases else None)
                if not um and t.__class__ is tuple and len(t) == 2 and t[0] == "unionv":
                    um = t[1].split(" | ")                           # `w = v` where `v` is a union keeps the union
                if um and not res:
                    self.union_vars[sc.vars[tgt.name]] = um          # a local of a union type is tracked like a parameter
                if self.big_key(n.ann):
                    sc.vars[tgt.name].inttype = self.big_key(n.ann)
                elif n.ann.__class__ is TName and len(n.ann.path) == 1 and n.ann.path[0] in self.FIT and n.ann.path[0] not in self.tuples \
                        and n.ann.path[0] not in self.aliases:
                    sc.vars[tgt.name].inttype = n.ann.path[0]
                    if not isinstance(n.targets, list) and self.loop_depth == 0:
                        self._csc = sc
                        sc.vars[tgt.name].cv = self.const_int(n.value)
                sc.vars[tgt.name].elwt = self.elem_wt_of(n.ann)
                if n.ann is None and n.op == "=" and not isinstance(n.targets, list) and sc.vars[tgt.name].inttype is None:
                    sc.vars[tgt.name].inttype = self.int_wt(n.value, sc)          # `d = wide()` keeps the written width of its value
                if not isinstance(n.targets, list):
                    gv = n.value.fn if n.value.__class__ is Call else None
                    if gv.__class__ is GenApp and gv.base.__class__ is Name and gv.base.name in ("Dict", "List", "Array", "Ring") and gv.groups \
                            and any(x.__class__ is TFn and not self.type_mentions_param(x) for x in gv.groups[0]):
                        sc.vars[tgt.name].fnstore = True
                    sc.vars[tgt.name].size = self.array_size(n)
                    vv = sc.vars[tgt.name]
                    if vv.size.__class__ is int and vv.ty.__class__ is tuple and len(vv.ty) == 3 and vv.ty[0] == "app" and vv.ty[1] == "Array":
                        vv.ty = vv.ty + (vv.size,)           # `x: Array[Int] = (1, 2, 3)` has the size its value gives, so two arguments can be compared
                    if n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name in ("Set", "Dict") \
                            and n.value.fn.name not in self.fns and n.value.fn.name not in self.tuples:
                        sc.vars[tgt.name].kind = n.value.fn.name
                    elif n.value.__class__ is Call and n.value.fn.__class__ is GenApp and n.value.fn.base.__class__ is Name \
                            and n.value.fn.base.name in ("Set", "Dict") and n.value.fn.base.name not in self.fns \
                            and n.value.fn.base.name not in self.tuples:
                        sc.vars[tgt.name].kind = n.value.fn.base.name
                self.bind_any_local(n, sc, tgt.name)
            elif tgt.__class__ is PPlace:
                if tgt.expr.__class__ is Gimme:
                    self.gimme_var(tgt.expr, sc, True)
                else:
                    self.ev(tgt.expr, sc)
                    pc = tgt.expr                  # `ops(key) = (n): ...` into a collection of functions
                    pv = sc.find(pc.fn.name) if pc.__class__ is Call and pc.fn.__class__ is Name else None
                    if n.value.__class__ is Lambda and pv is not None and (pv.fnstore or pv.ty.__class__ is tuple and pv.ty[0] == "app"
                            and any(a.__class__ is tuple and a[0] == "fn" and not tys.params_in(a) for a in pv.ty[2])):
                        self.check_stored_closure(n.value, sc, n.line, next((a for a in (pv.ty[2] if pv.ty.__class__ is tuple and pv.ty[0] == "app" else ())
                                                                          if a.__class__ is tuple and a[0] == "fn"), None))
            else:
                vt = ann or t
                if tgt.__class__ is PTuple and vt.__class__ is tuple and vt[0] == "tup" and not any(q.__class__ is PRest for _, q in tgt.items or []) \
                        and not any(x.__class__ is tuple and x and x[0] == "spread" for x in vt[1]) and len(vt[1]) != len(tgt.items or []):
                    self.err(n.line, f"this pattern has {len(tgt.items or [])} names, but the value has {len(vt[1])} fields")
                self.bind_pat(tgt, sc, vt, res)
                if tgt.__class__ is PCon and "'hid'" not in repr(vt):          # a payload of an `any` value's hidden type keeps that type
                    self.bind_payloads(tgt, self.var_node_of(n, sc), sc)       # `P(a) = p`: `a` is written as `P`'s field is
        return None, None

    def var_node_of(self, n, sc):
        """The written type of an assignment's value: its annotation, else what the value was written as."""
        return n.ann if n.ann is not None else self.decl_node(n.value, sc)

    def bind_any_local(self, n, sc, name):
        """`x: any Container = make()` gets a hidden type of its own, as a parameter does; `x = a` (or `x: any I = a`) for an `any` parameter or
        local `a` is the same value, so it shares a's."""
        src = self.any_vars.get(sc.find(n.value.name)) if n.value.__class__ is Name and n.value.name != name else None
        if src is not None:
            at = src
        elif n.ann.__class__ is TAny and self.any_names(n.ann):
            at = ("any", self.any_names(n.ann), f"{name}@{n.line}", self.any_keys(n.ann))
        else:
            self.any_params.pop(name, None)             # a new binding of the name that is not an `any`
            return
        self.any_params[name] = at
        self.any_vars[sc.vars[name]] = at

    FIT = {"Int8": (-128, 127), "Int16": (-32768, 32767), "Int32": (-2**31, 2**31 - 1),
           "Int64": (-2**63, 2**63 - 1), "Int": (-2**63, 2**63 - 1), "UInt8": (0, 255),
           "UInt16": (0, 65535), "UInt32": (0, 2**32 - 1), "UInt64": (0, 2**64 - 1)}

    def lit_fit(self, e, tn, line, top=True):
        """Integer constants written inside a collection, `Some`/`Ok`/`Err`, tuple or `Dict` literal must fit the sized integer type the
        written type `tn` gives them: `xs List[Int8] = List(1, 500)` is a compile error, not a run-time abort."""
        if e is None or tn is None:
            return
        if tn.__class__ is TName and tn.path[-1] in self.FIT and tn.path[-1] not in self.tuples and tn.path[-1] not in self.aliases and not tn.groups:
            if top and e.__class__ in (IntLit, Binary, Unary):
                cv = self.const_int(e)
                r = self.FIT[tn.path[-1]]
                if cv is not None and not (e.__class__ is IntLit and e.suffix) and not r[0] <= cv <= r[1]:
                    self.err(getattr(e, "line", 0) or line, f"the constant {cv} does not fit `{tn.path[-1]}`")
            return
        if tn.__class__ is TName and tn.groups and tn.groups[0] and e.__class__ is Call and e.fn.__class__ is Name \
                and tn.path[-1] not in self.tuples and tn.path[-1] not in self.aliases and e.fn.name not in self.fns:
            g = tn.groups[0]
            h, f = tn.path[-1], e.fn.name
            if h == f and h in ("List", "Array", "Set", "Ring"):
                for a in e.args or []:
                    if a.expr is not None and not getattr(a, "mod", None) and not getattr(a, "label", None):
                        self.lit_fit(a.expr, g[0], line)
            elif h == "Dict" and f == "Dict" and len(g) == 2:
                for a in e.args or []:
                    if a.expr is not None and getattr(a, "label", None) and not getattr(a, "mod", None):
                        self.lit_fit(a.expr, g[1], line)
            elif h == "Option" and f == "Some" and len(e.args or []) == 1 and e.args[0].expr is not None:
                self.lit_fit(e.args[0].expr, g[0], line)
            elif h == "Result" and f in ("Ok", "Err") and len(e.args or []) == 1 and e.args[0].expr is not None:
                self.lit_fit(e.args[0].expr, g[0 if f == "Ok" else 1] if len(g) > 1 or f == "Ok" else None, line)
            return
        if tn.__class__ is TTuple and e.__class__ is TupleE and len(tn.items) == len(e.items) and not any(sp for _l, _x, sp in e.items):
            for (tl, tt), (el, x, _sp) in zip(tn.items, e.items):
                if tt is not None:
                    self.lit_fit(x, tt, line)

    def check_lits_in_call(self, n, sc):
        """Constants nested in an argument (`f(List(1, 500))`, `P(x: 500)`) against the written parameter or field type."""
        f = n.fn
        if f.__class__ is not Name or sc.find(f.name) is not None:
            return
        pairs = []
        if f.name in self.tuples and f.name not in self.fns:
            td = self.tuples[f.name]
            if td.tparams or getattr(td, "spread", None):
                return
            fs = [x for x in td.fields or [] if getattr(x, "name", None) not in (None, "...")]
            for i, a in enumerate(n.args or []):
                if a.expr is None or getattr(a, "mod", None):
                    continue
                fld = next((x for x in fs if x.name == a.label), None) if getattr(a, "label", None) and isinstance(a.label, str) else (fs[i] if i < len(fs) else None)
                if fld is not None and getattr(fld, "type", None) is not None:
                    pairs.append((a.expr, fld.type, True))
        elif len(self.fns.get(f.name, ())) == 1 and self.fns[f.name][0].__class__ is FnDecl:
            fd = self.fns[f.name][0]
            if fd.tparams:
                return
            ps = list(fd.params or [])
            for i, a in enumerate(n.args or []):
                if a.expr is None or getattr(a, "mod", None):
                    continue
                p = next((x for x in ps if x.name == a.label), None) if getattr(a, "label", None) and isinstance(a.label, str) else (ps[i] if i < len(ps) else None)
                if p is not None and p.type is not None:
                    pairs.append((a.expr, p.type, False))
        for x, tn, top in pairs:
            self.lit_fit(x, tn, n.line, top)

    def check_fit(self, tn, v, line):
        r = self.FIT.get(tn)
        if r and not r[0] <= v <= r[1]:
            self.err(line, f"literal {v} does not fit `{tn}`")

    def e_ElseLet(self, n, sc):
        if self.fn_ret is None and (self.in_daemon or self.in_fiber):
            self.err(n.line, "a let-else leaves the whole function, and " + ("a `daemon:` body" if self.in_daemon else "an inline fiber (`run fn`)")
                     + " has no function to leave: handle the other shape with `when`")
        vt = self.ev(n.value, sc)[0]
        self.check_pat_fit(n.pat, vt, getattr(n, "line", 0))
        if n.pat2 is not None:
            inner = Sc(sc)
            self.bind_pat(n.pat2, inner, vt)
            self.bind_payloads(n.pat2, self.decl_node(n.value, sc), inner)
            self.check_pat_names(n.pat2, inner)
            self.check_pat_fit(n.pat2, vt, getattr(n, "line", 0))
            arms = [Arm([n.pat], None, n.else_, line=n.line), Arm([n.pat2], None, n.else_, line=n.line)]
            self.exhaustive(WhenE(n.value, arms, line=n.line), vt)        # the two patterns together must cover every shape
            self.ev(n.else_, inner)
        else:
            self.ev(n.else_, sc)
        self.bind_pat(n.pat, sc, vt)
        return None, None

    # control flow with move-state merging
    def branches(self, bodies, sc, with_else):
        base = dict(self.moved)
        results = []
        for b in bodies:
            self.moved = dict(base)
            self.ev(b, sc)
            diverged = b.__class__ is Block and self.diverges(b.stmts or [])
            results.append(None if diverged else dict(self.moved))
        live = [r for r in results if r is not None]
        merged = dict(base)
        if with_else and live:
            common = set(live[0])
            for r in live[1:]:
                common &= set(r)
            for k in common:
                merged[k] = live[0][k]
        self.moved = merged

    def e_IfE(self, n, sc):
        types = []
        scopes = []                  # the scope and path overrides each body is evaluated in
        eqs = []                     # the type equations each branch's `is` test teaches (GADTs)
        acc = {}                     # what the tests before this branch being false say
        for cond, body in n.branches:
            ct = self.t(cond, sc)
            if ct is not None and ct != "Bool":
                self.err(n.line, f"`if` condition must be `Bool`, found `{tshow(ct)}`")
            scopes.append(self.apply_facts(sc, self.merge_facts(acc, self.fact_set(cond, sc, True))))
            eqs.append(self.is_eqs(cond, sc))
            acc = self.merge_facts(acc, self.fact_set(cond, sc, False))
        cur = self.apply_facts(sc, acc)        # the scope of the `else`: what every test before it ruled out
        if n.else_ is not None:
            scopes.append(cur)
        bodies = [b for _, b in n.branches] + ([n.else_] if n.else_ is not None else [])
        # evaluate for types separately from move-merging
        base = dict(self.moved)
        rf_sets = self.rf_if_branches(n, sc)
        for bi, (b, (bsc, bpaths), rf) in enumerate(zip(bodies, scopes, rf_sets)):
            self.moved = dict(base)
            old_eq = getattr(self, "tp_eq", {})
            if bi < len(eqs) and eqs[bi]:
                self.tp_eq = {**old_eq, **eqs[bi]}
            if bpaths or bsc is not sc:
                for te in self.tails(b):
                    self.tail_ctx[id(te)] = (bsc, {**self.narrow_paths, **bpaths})
            if bi < len(eqs) and eqs[bi]:
                for te in self.tails(b):
                    self.tail_eq[id(te)] = eqs[bi]
            mark = len(self.ifacts)
            self.ifacts.extend(rf)
            if b.__class__ is Block:
                types.append(self.eval_with_paths(bpaths, lambda: self.e_Block(b, bsc)))
            else:
                if self.rf_is_exit(b):
                    self.rf_exit(b, bsc)
                types.append(self.eval_with_paths(bpaths, lambda: self.ev(b, bsc)))
            del self.ifacts[mark:]
            self.tp_eq = old_eq
        self.moved = base
        self.branches_moves(bodies, sc, n.else_ is not None)
        ts = [t for t, _ in types]
        if n.else_ is None:
            odd = next((t for t in ts if t is not None and t != "Unit" and not (t.__class__ is tuple and t[0] in ("param", "rigid", "pvar", "appv", "ctor", "overloads"))), None)
            if odd is not None and (odd.__class__ is str or odd[0] in ("app", "tup", "named")):
                self.err(n.line, f"an `if` without `else` must give `Unit`, but a branch gives `{tshow(odd)}`")
        if n.else_ is not None:
            self.check_branch_types(ts, n.line, "`if`", n)
        if n.else_ is not None and ts and all(t == ts[0] for t in ts) and ts[0] is not None:
            return ts[0], None
        return None, None

    def expect_union(self, body, ut):
        """The `if`/`when` expressions whose value `body` gives back are expected to be a member of union type `ut`: their branches
        may differ, each being one of its members."""
        ms = self.union_members(ut) if ut is not None else None
        if not ms or body is None:
            return
        stack = [body]
        while stack:
            x = stack.pop()
            c = x.__class__
            if c is ExprStmt:
                stack.append(x.e)
            elif c is Block:
                if x.stmts:
                    stack.append(x.stmts[-1])
            elif c is IfE:
                self.union_expect[id(x)] = ms
                stack.extend(b for _c, b in x.branches)
                if x.else_ is not None:
                    stack.append(x.else_)
            elif c is WhenE:
                self.union_expect[id(x)] = ms
                stack.extend(a.body for a in x.arms)

    def check_branch_types(self, ts, line, what, node=None):
        """The branches of an `if` or `when` have one type: two plain, different types (`Int` and `String`) are an error, unless the
        value goes where a union is expected and each branch is one of its members."""
        ms = self.union_expect.get(id(node)) if node is not None else None
        if ms and all(t is None or tshow(t) in ms for t in ts):
            return
        plain = [t for t in ts if t is not None and t.__class__ is str and (t in INTS or t in ("Float", "Decimal", "String", "Bool", "Char", "Unit"))]
        if len(plain) != len([t for t in ts if t is not None]) or len(plain) < 2:
            return
        num = {"Int", "Float", "Decimal"}
        first = plain[0]
        for t in plain[1:]:
            if t != first and not ({t, first} <= num or (t in INTS and first in INTS)):
                self.err(line, f"the branches of this {what} have different types: `{tshow(first)}` and `{tshow(t)}`")
                return

    def branches_moves(self, bodies, sc, with_else):
        """Merge move state after a branching construct (bodies were already walked)."""
        # Re-walking would double-report; approximate: keep only moves common to all non-diverging bodies.
        # Moves were recorded during the walk in self.moved of the last branch; recompute quietly.
        saved_diags = len(self.diags)
        base = dict(self.moved)
        results = []
        for b in bodies:
            self.moved = dict(base)
            self.collect_moves(b, sc)
            diverged = b.__class__ is Block and self.diverges(b.stmts or [])
            results.append(None if diverged else dict(self.moved))
        del self.diags[saved_diags:]
        live = [r for r in results if r is not None]
        merged = dict(base)
        if with_else and live:
            common = set(live[0])
            for r in live[1:]:
                common &= set(r)
            for k in common:
                merged[k] = live[0][k]
        self.moved = merged

    def collect_moves(self, b, sc):
        # find top-level `move name` in the body (shallow) and mark them
        stmts = b.stmts if b.__class__ is Block else [b]
        for st in stmts:
            e = st.e if st.__class__ is ExprStmt else st
            for node in self.iter_nodes(e):
                name = None
                if node.__class__ is Move and node.e.__class__ is Name:
                    name = node.e.name
                elif node.__class__ is Arg and getattr(node, "mod", None) == "move" and node.expr.__class__ is Name:
                    name = node.expr.name
                elif node.__class__ is Call and SESS["on"] and self.is_session_call(node, sc) and node.args and hasattr(node.args[0], "expr") \
                        and node.args[0].expr.__class__ is Name:
                    name = node.args[0].expr.name           # a session step uses up its endpoint
                elif node.__class__ is Call:
                    f = node.fn
                    first = node.args[0].expr if node.args and hasattr(node.args[0], "expr") else None
                    if f.__class__ is Name and f.name == "close" and first.__class__ is Name:
                        name = first.name
                    elif f.__class__ is Field and f.obj.__class__ is Name and self.receiver_gone(sc, f):
                        name = f.obj.name
                if name is not None:
                    v = sc.find(name)
                    if v is not None:
                        self.moved[v] = node.line

    def iter_nodes(self, n):
        if isinstance(n, (list, tuple)):
            for x in n:
                yield from self.iter_nodes(x)
        elif hasattr(n, "_fields"):
            if n.__class__ in (Lambda, FnDecl):
                return
            yield n
            for f in n._fields:
                yield from self.iter_nodes(getattr(n, f))

    def loop(self, body_nodes, sc, label=None):
        saved = (self.loop_depth, self.exit_ctx)
        self.loop_depth += 1
        self.exit_ctx = False
        if label is not None and label in self.labels:
            self.err(getattr(body_nodes[0], "line", 0) if body_nodes else self.cur_line, f"the label `#{label}` is already used by an enclosing construct")
        self.labels.append(label)
        for b in body_nodes:
            if b.__class__ is Block:
                self.loop_bodies.add(id(b))
                self.loop_labels[id(b)] = label
            self.ev(b, sc)
        self.labels.pop()
        self.loop_depth, self.exit_ctx = saved

    def e_ForE(self, n, sc):
        it = self.ev(n.iter, sc)[0]
        if n.iter.__class__ is RangeE:
            for b in (n.iter.lo, n.iter.hi):
                if b is not None and self.ev(b, sc)[0] == "String":
                    self.err(n.line, "a range of strings cannot be walked: it only tests membership with `in`")
                    break
        inner = Sc(sc)
        el = None
        msg = self.late_method(it, "to_stream", n.line)
        if msg:
            self.err(n.line, msg)
        if it.__class__ is tuple and it[0] == "app" and it[1] in ("List", "Array", "Ring", "Set", "Stream", "ChanR") and len(it[2]) == 1 \
                and it[2][0] is not None and not self.has_unsettled(it[2][0]):
            el = it[2][0]                                   # the loop variable has the collection's element type
        elif n.iter.__class__ is RangeE and n.pat.__class__ is PBind and all(
                b is None or self.quiet(b, sc)[0] == "Int" for b in (n.iter.lo, n.iter.hi)) and (n.iter.lo is not None or n.iter.hi is not None):
            el = "Int"                                      # `for n in 1..6`: the variable is an Int
        elif it.__class__ is tuple and it[0] == "app" and it[1] == "Dict" and len(it[2]) == 2 and None not in it[2] \
                and not any(self.has_unsettled(x) for x in it[2]):
            el = ("tup", (it[2][0], it[2][1]))               # a Dict gives (key, value) pairs
        elif it.__class__ is tuple and it[0] in ("tup", "rowtup") and not any(x.__class__ is tuple and x and x[0] == "spread" for x in it[1]):
            self.err(n.line, f"`for` needs a collection, a range, or a stream, found the tuple `{tshow(it)}`: a tuple holds a fixed set of fields, not a sequence "
                             f"(put the items in a `List` or an `Array` to loop over them)")
        elif it is not None and (it in INTS or it in ("Bool", "Float", "Decimal", "Char")):
            self.err(n.line, f"`for` needs a collection, a range, or a stream, found `{tshow(it)}`")
        if n.pat.__class__ is PTuple and el is not None and not any(getattr(ip, "name", None) == "..." or ip.__class__ is PRest for _l, ip in n.pat.items):
            if el in INTS or el in ("String", "Bool", "Float", "Decimal", "Char"):
                self.err(n.line, f"this `for` takes each element apart into {len(n.pat.items)} names, but the elements are `{tshow(el)}`, not tuples")
            elif el.__class__ is tuple and el[0] == "tup" and len(el[1]) != len(n.pat.items):
                self.err(n.line, f"this `for` takes each element apart into {len(n.pat.items)} names, but the elements are tuples of {len(el[1])}")
        if self.refutable_pat(n.pat):
            self.err(n.line, "this `for` pattern does not fit every element, so the loop would abort at the first one that doesn't match: "
                             "bind the element and test it inside (`for o in os`, then `if o is Some(x)`), or use a `for:` comprehension, "
                             "which skips the elements that don't match")
        if n.pat.__class__ is PBind and n.pat.name[:1].islower() and not n.pat.name.startswith("_") and sc.find(n.pat.name) is not None:
            nm = n.pat.name                                 # `for n in allowed` walks `allowed` with a new `n`; it does not test the `n` that exists
            self.diags.append(Diag(n.line, f"`for {nm} in ...` binds a new `{nm}` for each element and hides the existing `{nm}`: "
                                           f"to test whether `{nm}` is in the collection, write the condition in brackets, `for ({nm} in ...)`", "warning"))
        self.bind_pat(n.pat, inner, el)
        dn = self.decl_node(n.iter, sc)
        if n.pat.__class__ is PBind and dn.__class__ is TName and dn.path[-1] in ("List", "Array", "Ring", "Set") and dn.groups \
                and len(dn.groups[0]) == 1 and n.pat.name in inner.vars:
            self.var_node[inner.vars[n.pat.name]] = dn.groups[0][0]      # the loop variable is written as the elements are
            lum = self.union_members(dn.groups[0][0])
            if lum is not None:
                self.union_vars[inner.vars[n.pat.name]] = lum           # over a list of a union, the variable is one of its members
        if n.pat.__class__ is PTuple and len(n.pat.items) == 2 and dn.__class__ is TName and dn.path[-1] == "Dict" and dn.groups \
                and len(dn.groups[0]) == 2:
            for (_l, ip), vt in zip(n.pat.items, dn.groups[0]):                # `for k, v in d`: each is written as the Dict says
                if ip.__class__ is PBind and ip.name in inner.vars:
                    self.var_node[inner.vars[ip.name]] = vt
                    vum = self.union_members(vt)
                    if vum is not None:
                        self.union_vars[inner.vars[ip.name]] = vum
        self.need_loop_else(n)
        self.else_names.append(names_of(n.else_) if n.else_ is not None else set())
        self.break_names.append(break_value_names(n.body))
        self.break_tys.append([])
        self.cond_names.append(self.break_names[-1])
        self.loop_lost.append({})
        rf_mark = len(self.ifacts)
        lf = self.rf_loop_facts(n, sc)
        if lf is not None and n.pat.name in inner.vars:
            self.__dict__.setdefault("rf_intvars", set()).add(id(inner.vars[n.pat.name]))
            lf = self.rf_loop_facts(n, sc)
            self.rf_push(lf)
        self.loop([n.body], inner, n.label)
        del self.ifacts[rf_mark:]
        self.else_names.pop()
        self.cond_names.pop()
        self.break_names.pop()
        self.last_loop_lost = self.loop_lost.pop()
        self.check_loop_else_type(n, sc, self.break_tys.pop())
        return None, None

    def check_loop_else_type(self, n, sc, bts):
        et = self.ev(n.else_, sc)[0]
        sc_ = lambda t: t.__class__ is str and (t in INTS or t in ("Float", "Decimal", "String", "Bool", "Char", "Unit"))
        if n.else_ is None or et is None or not sc_(et):
            return
        for bt in bts:
            if sc_(bt) and bt != et and not (bt in INTS and et in INTS) and not ({bt, et} <= {"Int", "Float", "Decimal"}):
                self.err(n.line, f"this loop's `break` gives a `{tshow(bt)}` but its `else` gives a `{tshow(et)}`: the loop has one result type")
                return

    def need_loop_else(self, n):
        if n.else_ is None:
            b = breaks_with_value(n.body, n.label)
            if b is not None:
                self.err(b.line, "this loop uses `break(value)`, so it needs an `else` that gives the value when the loop ends without a `break` "
                                 "(the `else` lines up with the loop, not with an `if` inside it)")

    def e_WhileE(self, n, sc):
        ct = self.t(n.cond, sc)
        if ct is not None and ct != "Bool":
            self.err(n.line, f"`while` condition must be `Bool`, found `{tshow(ct)}`")
        self.need_loop_else(n)
        self.else_names.append(names_of(n.else_) if n.else_ is not None else set())
        self.break_names.append(break_value_names(n.body))
        self.break_tys.append([])
        self.cond_names.append(names_of(n.cond) | self.break_names[-1])
        self.loop_lost.append({})
        self.loop([n.body], sc, n.label)
        self.else_names.pop()
        self.cond_names.pop()
        self.break_names.pop()
        self.last_loop_lost = self.loop_lost.pop()
        self.check_loop_else_type(n, sc, self.break_tys.pop())
        return None, None

    def e_ForAll(self, n, sc):
        inner = Sc(sc)
        for nm, ty in n.binds:
            inner.vars[nm] = Var(self.ty_of_type(ty), False, self.loop_depth)
        self.ev(n.body, inner)
        return None, None

    def e_DaemonE(self, n, sc):
        self.in_daemon += 1
        self.loop([n.body], sc)
        self.in_daemon -= 1
        return None, None

    def e_WaitE(self, n, sc):
        inner = Sc(sc)
        if n.name:
            inner.vars[n.name] = Var(None, False, self.loop_depth)
        self.ev(n.body, inner)
        return None, None

    def e_DoE(self, n, sc):
        from .withs import UNUSED
        u = UNUSED.get(id(n))
        if u is not None:                                  # a `do with A, B:` that never writes a case of one of them
            line, unused, listed = u
            if len(listed) == 1:
                what = f"this `do with {listed[0]}:` block uses none of its cases"
            else:
                what = f"`do with {', '.join(listed)}:` never uses a case of " + ", ".join(f"`{x}`" for x in unused)
            self.diags.append(Diag(line, what + "; the block can do without it", "warning"))
        self.loop([n.body], sc, n.label)
        return None, None

    def e_RangeE(self, n, sc):
        for x in (n.lo, n.hi):
            t = self.ev(x, sc)[0] if x is not None else None
            if t is not None and (t == "Bool" or (t.__class__ is tuple and t[0] in ("app", "tup", "fn"))):
                self.err(n.line, f"a range runs over numbers, characters and other ordered types such as `String`, found `{tshow(t)}`")
            if t == "String" and n.step is not None:
                self.err(n.line, "a range of strings has no `step`: it only tests `in`")
        if n.lo is not None and n.hi is not None:
            lt0, ht0 = self.ev(n.lo, sc)[0], self.ev(n.hi, sc)[0]
            if lt0 in self.SCAL and ht0 in self.SCAL and lt0 != ht0 and ({lt0, ht0} & {"String", "Char"}):
                self.err(n.line, f"a range's two ends must have the same type, found `{tshow(lt0)}` and `{tshow(ht0)}`")
        if n.step is not None:
            st = self.ev(n.step, sc)[0]
            if st is not None and not (st in INTS or (st.__class__ is tuple and st[0] in ("lit", "bounded", "param", "rigid"))):
                self.err(n.line, f"a range step is a whole number, found `{tshow(st)}`")
            sv = self.const_int(n.step)
            if sv == 0:
                self.err(n.line, "a range step can't be 0")
            elif sv is not None and n.lo is not None and n.hi is not None:
                lo, hi = self.const_int(n.lo), self.const_int(n.hi)
                if lo is not None and hi is not None:
                    if sv > 0 and lo > hi:
                        self.err(n.line, f"this range starts at {lo}, above its limit {hi}, but its step {sv} counts up, so it is empty: write `step -{sv}` to count down")
                    elif sv < 0 and lo < hi:
                        self.err(n.line, f"this range starts at {lo}, below its limit {hi}, but its step {sv} counts down, so it is empty: write `step {-sv}` to count up")
        return None, None

    def e_SelectE(self, n, sc):
        for a in n.arms or []:
            inner = Sc(sc)
            et = self.ev(a.expr, sc)[0]
            if a.kind == "read" and et is not None and (et in INTS or et in ("String", "Bool", "Float", "Char", "Decimal", "Unit")
                                                          or (et.__class__ is tuple and et[0] == "app" and et[1] in ("ChanW", "FutureW", "List", "Array", "Dict", "Set"))):
                self.err(n.line, f"`select` waits on a channel or future to read, found `{tshow(et)}`")
            if a.bind:
                if isinstance(a.bind, str):
                    inner.vars[a.bind] = Var(None, False, self.loop_depth)
                else:
                    self.bind_pat(a.bind, inner)
            self.ev(a.body, inner)
        return None, None

    def e_ForM(self, n, sc):
        inner = Sc(sc)
        for line in n.lines or []:
            kind, pat, expr, else_ = line
            self.ev(expr, inner)
            if pat is not None:
                self.bind_pat(pat, inner)
            self.ev(else_, inner)
        self.ev(n.yield_, inner)
        return None, None

    def e_CompE(self, n, sc):
        inner = Sc(sc)
        self.ev(n.iter, sc)
        if n.pat is not None:
            self.bind_pat(n.pat, inner)
        self.ev(n.cond, inner)
        self.ev(n.elem, inner)
        self.ev(n.key, inner)
        return None, None

    def e_SeqE(self, n, sc):
        for pr, st in n.arms or []:
            self.ev(pr, Sc(sc, open_=True))
            if st.__class__ is Call:
                self.e_Call(st, sc, extra=1)
            else:
                self.ev(st, sc)
        return None, None

    def e_RunE(self, n, sc):
        if n.target.__class__ is Lambda:
            self.fiber_lams.add(id(n.target))
        rt = n.target
        if rt.__class__ is Call and rt.fn.__class__ is Name and sc.find(rt.fn.name) is None and self.fns.get(rt.fn.name):
            fds = self.fns[rt.fn.name]
            if not any(f == "fiber" or (isinstance(f, str) and f.startswith("fiber:")) for fd in fds for f in (fd.flags or ())):
                self.err(n.line, f"`{rt.fn.name}` is started with `go`, so declare it a fiber function: `fiber fn {rt.fn.name}(...)` (or `fiber[n] fn` to limit how many run at once)")
        self.ev(n.target, sc)
        self.ev(n.limit, sc)
        # a resource handed to `go f(x)` belongs to the new fiber, which closes it when it ends
        names = []
        t = n.target
        if t.__class__ is Call:
            names = [a.expr.name for a in (t.args or []) if getattr(a, "expr", None).__class__ is Name]
        elif t.__class__ is Lambda:
            names = [p.name for p in (t.params or [])]
        for x in names:
            self.mark_gone(n, sc, x, "handed to the new fiber")
        if getattr(n, "try_", False):
            return ("app", "Result", ("Unit", "Error")), None          # `try_go` says at once whether a slot was free
        return "Unit", None

    # ------------------------------------------------------------ when
    def e_WhenE(self, n, sc):
        st = None
        if n.scrut is not None:
            st = self.t(n.scrut, sc)
        base = dict(self.moved)
        arm_ts = []
        tail = id(n) in self.tail_whens and self.fn_ret is not None
        self.warn_unreachable_arms(n)
        sdn = self.decl_node(n.scrut, sc) if n.scrut is not None else None
        gadt = False
        for a in n.arms:
            inner = Sc(sc)
            self.moved = dict(base)
            sess_a = len(SESS["vars"])
            old_eq = getattr(self, "tp_eq", {})
            self.tp_eq = dict(old_eq)
            old_decl = self.tp_decl
            for p in a.pats or []:
                fx = self.gadt_facts(p, st)
                gadt = gadt or bool(fx)
                self.tp_eq.update(fx)
                self.tp_decl = {**self.tp_decl, **self.case_bounds(p, st)}
            if len(a.pats or []) > 1:
                sets = [frozenset(x for x in self.pat_names(p) if x[:1].islower()) for p in a.pats]
                if len(set(sets)) > 1:
                    every = frozenset().union(*sets)
                    odd = sorted(every - frozenset.intersection(*sets))
                    self.err(getattr(a, "line", 0) or n.line, "the alternatives of an arm must bind the same names, but " + ", ".join(f"`{x}`" for x in odd)
                             + (" is" if len(odd) == 1 else " are") + " not bound by every one")
            for p in a.pats or []:
                self.bind_pat(p, inner, st if n.scrut is not None else None)
                self.bind_payloads(p, sdn, inner)
                self.check_pat_names(p, inner)
            if n.scrut.__class__ is Name and len(a.pats or []) == 1:
                v0 = sc.find(n.scrut.name)
                nt = self.narrowed_type(v0, a.pats[0])
                if nt is not None:
                    inner.vars[n.scrut.name] = Var(nt, v0.resource, v0.depth)      # inside this arm the value has the narrowed type
                    if a.pats[0].__class__ is PAs:
                        inner.vars[a.pats[0].name] = Var(nt, v0.resource, v0.depth)
            for p in a.pats or []:
                if n.scrut is not None:
                    self.check_pat_fit(p, st, getattr(p, "line", 0) or n.line)
            if a.guard is not None:
                self.ev(a.guard, inner)
            at, ac = self.ev(a.body, inner)
            if SESS["on"]:
                self.check_endpoints_in(sess_a, getattr(a.body, "line", 0) or n.line)
            arm_ts.append(at)
            if tail and at is not None and (not self.has_unsettled(at) or self.mentions_case_rigid(at)) and not (a.body.__class__ is WhenE or a.body.__class__ is IfE):
                self.settle_mixed(a.body, self.fn_ret)
                self.compat(self.fn_ret, at, ac, getattr(a.body, "line", 0) or n.line)       # an arm's value is the function's result
            self.tp_eq = old_eq
            self.tp_decl = old_decl
        self.moved = base
        self.branches_moves([a.body for a in n.arms], sc, True)
        if n.scrut is not None:
            self.union_cover(n, sc, st)
            self.generic_union_cover(n, sdn)
            nd = len(self.diags)
            self.exhaustive(n, st)
            if len(self.diags) == nd and not gadt:
                self.nested_cover(n)
        if n.scrut is not None and not gadt:
            self.check_branch_types(arm_ts, n.line, "`when`", n)
        if n.scrut is not None and arm_ts and arm_ts[0] is not None and all(t == arm_ts[0] for t in arm_ts):
            return arm_ts[0], None              # every arm gives one type, so the `when` does
        return None, None

    def warn_unreachable_arms(self, n):
        """An arm after an arm that matches everything, or one that repeats an earlier literal, can never run (a warning)."""
        full = None
        seen = {}
        for a in n.arms:
            line = getattr(a, "line", 0) or n.line
            if full is not None:
                self.diags.append(Diag(line, f"this arm can never run: the arm at line {full} already matches every value", "warning"))
                continue
            if a.guard is not None and n.scrut is None:
                if a.guard.__class__ is PH:
                    full = line
                continue
            if a.guard is not None:
                continue
            for p in a.pats or []:
                if p.__class__ is PCon and all(q.__class__ in (PWild, PBind) for _, q in p.args or []):
                    key = ("case", tuple(p.path), len(p.args or []))          # `Circle(r)` twice: the second can never match
                    if key in seen:
                        self.diags.append(Diag(line, f"this pattern repeats the one at line {seen[key]}, so it can never match", "warning"))
                    seen.setdefault(key, line)
                if p.__class__ in (PWild, PBind) and n.scrut is not None:
                    full = line
                elif p.__class__ is PLit and p.expr.__class__ in (StrLit, IntLit, CharLit, BoolLit) and not getattr(p.expr, "parts", None) \
                        or p.__class__ is PLit and p.expr.__class__ is StrLit:
                    key = (p.expr.__class__.__name__, getattr(p.expr, "v", None) if hasattr(p.expr, "v")
                           else getattr(p.expr, "b", None) if hasattr(p.expr, "b") else repr(getattr(p.expr, "parts", None)))
                    if key in seen:
                        self.diags.append(Diag(line, f"this pattern repeats the one at line {seen[key]}, so it can never match", "warning"))
                    seen.setdefault(key, line)

    def late_method(self, t, nm, line):
        """The error text when type `t` has its own method `nm`, declared in this file below `line` (the order rule), else None."""
        if not self.order_lines or t.__class__ is not tuple or t[0] not in ("named", "app") or not isinstance(t[1], str):
            return None
        md = self.methods.get((t[1], nm))
        if md is None or id(md) not in self.local_methods or "generated" in (md.flags or ()) or not line or md.line <= line:
            return None
        if self.fwd_methods.get((t[1], nm), 10 ** 9) <= line or self.first_line.get((t[1], nm), md.line) <= line:
            return None
        return (f"`{t[1]}.{nm}` is declared below this use (line {self.first_line.get((t[1], nm), md.line)}): a method must be declared above the code that uses it "
                f"(an operator, `println`, `for` and string interpolation use methods too), or announced with `forward fn {nm}(...)` in its `impl`")

    def refutable_pat(self, p):
        """A pattern that some value of its type does not match (a case of an enum with several cases, a literal, a range, a list shape)."""
        c = p.__class__
        if c is PAs:
            return self.refutable_pat(p.pat)
        if c is PTuple:
            return any(self.refutable_pat(q) for _l, q in p.items or [])
        if c is PCon:
            nm = p.path[-1] if p.path else None
            if self.rec_decl(p) is not None:
                return True                                    # a pattern function can fail
            if nm in ("List", "Array") and nm not in self.tuples and nm not in self.enums:
                return True
            eds = [self.enums[e] for e in self.cases.get(nm, []) if e in self.enums]
            if eds and any(len(ed.cases or []) > 1 for ed in eds):
                return True
            return any(self.refutable_pat(q) for _l, q in p.args or [])
        return c in (PLit, PIn, PRel, PPin, PStr)

    def check_pat_fit(self, p, st, line):
        """A literal or `Ok`/`Err` pattern against a value of a plain scalar type it can never match; an `Ok`/`Err` pattern against an
        `Option` and `Some`/`None` against a `Result`, and the payloads of those patterns against the types they hold."""
        if p.__class__ is PAs:
            p = p.pat
        if st.__class__ is tuple and st[0] == "app" and st[1] in ("Result", "Option") and p.__class__ is PCon and len(p.path) == 1:
            nm = p.path[0]
            res = st[1] == "Result"
            mine, other = (("Ok", "Err"), ("Some", "None")) if res else (("Some", "None"), ("Ok", "Err"))
            user = lambda x: any(self.enums.get(e) is not getattr(self, "prelude_option", None) for e in self.cases.get(x, [])) or x in self.tuples
            if nm in other and not user(nm):
                self.err(line, f"`{nm}` matches {'an `Option`' if res else 'a `Result`'}, but the value is {'a `Result`' if res else 'an `Option`'}, "
                               f"so it can never match; its cases are `{mine[0]}` and `{mine[1]}`")
                return
            if nm in mine and not user(nm) and p.args and len(p.args) == 1 and len(st[2]) > (1 if nm == "Err" else 0):
                self.check_pat_fit(p.args[0][1], st[2][1 if nm == "Err" else 0], line)
            return
        if st.__class__ is tuple and st[0] == "app" and st[1] in ("List", "Array") and len(st[2]) == 1 and p.__class__ is PCon \
                and p.path in (["List"], ["Array"]) and "List" not in self.tuples and "Array" not in self.tuples:
            for _l, q in p.args or []:
                self.check_pat_fit(q, st[2][0], line)             # `List("a", ...)` against a `List[Int]`
            return
        if st.__class__ is tuple and st[0] == "tup" and p.__class__ is PTuple and len(p.items or []) == len(st[1]):
            for (_l, q), t in zip(p.items, st[1]):
                self.check_pat_fit(q, t, line)
            return
        if st.__class__ is not str or st not in SCALARS_FOR_PAT:
            return
        if p.__class__ is PStr and st != "String":
            self.err(line, f"this is a string pattern, but the value is a `{tshow(st)}`, so it can never match")
        if p.__class__ is PLit:
            lit = {StrLit: ("String", {"String"}), IntLit: ("Int", INTS | {"Float", "Double", "Decimal", "Byte"}),
                   CharLit: ("Char", {"Char"}), BoolLit: ("Bool", {"Bool"})}.get(p.expr.__class__)
            if lit and st not in lit[1] and not (p.expr.__class__ is IntLit and getattr(p.expr, "suffix", None)):
                self.err(line, f"this pattern is a `{lit[0]}` literal, but the value is a `{tshow(st)}`, so it can never match")
        elif p.__class__ is PCon and p.path in (["Ok"], ["Err"]) and not any(x in self.enums or x in self.tuples for x in ("Ok", "Err")):
            self.err(line, f"`{p.path[0]}(...)` matches a `Result`, but the value is a `{tshow(st)}`")

    def check_pat_names(self, p, sc):
        c = p.__class__
        if c is PPin or c is PIn:
            self.ev(p.expr, sc)
        elif c is PRel:
            if p.operand.__class__ not in (IntLit, FloatLit, StrLit, CharLit, DecLit):
                self.ev(p.operand, sc)
        elif c is PTuple:
            for _, q in p.items or []:
                self.check_pat_names(q, sc)
        elif c is PCon:
            self.check_pat_arity(p)
            for _, q in p.args or []:
                self.check_pat_names(q, sc)
        elif c is PAs:
            self.check_pat_names(p.pat, sc)

    def check_pat_arity(self, p):
        """`A(n)` for a case with two fields: a positional pattern names every field (`_` for one it does not want, `...` for the rest)."""
        if len(p.path) != 1 or not p.args or any(lbl is not None for lbl, _ in p.args):
            return
        name = p.path[0]
        ens = self.cases.get(name)
        if ens and len(ens) == 1 and name not in self.tuples:
            ed = self.enums.get(ens[0])
            cs = next((c for c in (ed.cases if ed is not None else []) if c.name == name), None)
            if cs is None or getattr(ed, "header", None) or getattr(cs, "payload", None) is not None:
                return
            fields = cs.fields or []
        elif name in self.tuples and name not in self.cases:
            td = self.tuples[name]
            if getattr(td, "spread", None) or any(getattr(f, "name", None) in (None, "...") for f in td.fields or []):
                return
            fields = td.fields or []
        else:
            return
        if any(q.__class__ is PRest or getattr(q, "name", None) == "..." for _, q in p.args):
            return
        if len(p.args) != len(fields):
            self.err(getattr(p, "line", 0) or self.cur_line, f"`{name}` has {len(fields)} field{'s' if len(fields) != 1 else ''}, but the pattern names {len(p.args)}")

    def catch_all(self, p, enum_cases):
        c = p.__class__
        if c is PWild:
            return True
        if c is PBind:
            return p.name not in enum_cases
        if c is PAs:
            return self.catch_all(p.pat, enum_cases)
        if c is PTyped:
            return False
        return False

    @staticmethod
    def heads_of(members, head):
        """The members written with type arguments whose type constructor is `head` (`List` for `List[Int]`)."""
        return [m for m in members if m.startswith(head + "[")]

    def check_ambiguous_cases(self, prog):
        """A bare case name that two of the program's enums share (`Red` in `Light` and `Signal`) is an error wherever nothing says
        which enum is meant: a declared type, a parameter, a field or a result gives that, and `do with Light:` opens one.  The
        prelude's `Option` is not counted: its `Some` and `None` give way to a program's own."""
        amb = {}
        for cn, ens in self.cases.items():
            own = [e for e in ens if self.enums.get(e) is not getattr(self, "prelude_option", None)]
            if len(own) > 1:
                amb[cn] = own
        if not amb:
            return
        callable_names = set(self.fns) | set(self.tuples) | set(self.cases)

        def say(n, name):
            a, b = amb[name][0], amb[name][1]
            self.err(n.line, f"`{name}` could be `{a}.{name}` or `{b}.{name}`: write which one, or open one with `do with {a}:`")

        def walk(x, hinted):
            if isinstance(x, (list, tuple)):
                for i in x:
                    walk(i, hinted)
                return
            if not isinstance(x, N):
                return
            c = x.__class__
            if c is Name:
                if x.name in amb and not hinted:
                    say(x, x.name)
                return
            if c is TName or c is TFn or c is TUnion:
                return
            if c is Call:
                f = x.fn
                if f.__class__ is Name and f.name in amb:
                    if not hinted:
                        say(f, f.name)
                elif f.__class__ is not Name:
                    walk(f, False)
                known = f.__class__ is not Name or f.name in callable_names or f.name not in self.builtin_names()
                for a in x.args or []:
                    walk(a.expr, known)
                walk(x.trailing, True)
                return
            if c is Assign:
                walk(x.value, x.ann is not None)
                return
            if c is FnDecl:
                for st in x.params or []:
                    walk(getattr(st, "default", None), True)
                walk(x.body, x.ret is not None)
                return
            if c is Lambda or c is Return:
                walk(getattr(x, "body", None) if c is Lambda else x.e, True)
                return
            if c is IfE:
                for cond, body in x.branches:
                    walk(cond, False)
                    walk(body, hinted)
                walk(x.else_, hinted)
                return
            if c is WhenE:
                walk(x.scrut, False)
                for a in x.arms:
                    walk(a.guard, False)
                    walk(a.body, hinted)
                return
            if c is Block:
                for i, st in enumerate(x.stmts or []):
                    walk(st, hinted if i == len(x.stmts) - 1 else False)
                return
            if c is ExprStmt:
                walk(x.e, hinted)
                return
            if c in (DoE, WaitE, DaemonE, WhileE, ForE):
                for f in x._fields:
                    walk(getattr(x, f), hinted if f == "body" else False)
                return
            for f in x._fields:
                walk(getattr(x, f), hinted)       # anything else keeps the hint of its surroundings

        for st in prog.stmts:
            walk(st, False)

    def builtin_names(self):
        """Names the prelude provides as functions: a call to one gives its arguments no declared type."""
        return {"println", "print", "show", "dbg", "assert", "assert_eq", "len", "min", "max", "ok", "fail", "swap"}

    def generic_union_cover(self, n, dn):
        """`when c` where `c` is written as a generic union type of enums and tuples (`Cmds[A] = Say[A] | Ask[A]`, the commands of a
        `freer.Prog[Cmds, A]`): every case of every member must be handled, or the value of the missing one aborts at run time."""
        if dn.__class__ is not TName or len(dn.path) != 1 or dn.groups:
            return
        a = self.aliases.get(dn.path[0])
        bases = self.union_bases(dn)
        if a is None or not getattr(a, "tparams", None) or bases is None:
            return
        required = []
        for b in sorted(bases):
            if b in self.enums:
                required += [c.name for c in self.enums[b].cases or []]
            elif b in self.tuples:
                required.append(b)
            else:
                return                                          # a member the checker does not know: do not guess
        names = set(self.cases) | {"Ok", "Err"}
        covered = set()
        for arm in n.arms:
            for p in arm.pats or []:
                if arm.guard is None and self.catch_all(p, names):
                    return
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if arm.guard is None and q.__class__ is PCon and q.path[-1] in required:
                    covered.add(q.path[-1])
                elif q.__class__ is PBind and q.name in required and arm.guard is None:
                    covered.add(q.name)
        miss = [c for c in required if c not in covered]
        if miss:
            self.err(n.line, "`when` does not cover " + ", ".join(f"`{m}`" for m in miss))

    def bind_payloads(self, p, dn, sc, depth=0):
        """A pattern taking apart a value written as `dn` (`Result[V, Error]`, `Option[V]`, a tuple or an enum): each name it binds
        is written as the matching field is, so a `when` on it knows the union it has."""
        if p is None or depth > 4:
            return
        c = p.__class__
        if c is PAs:
            v = sc.vars.get(p.name)
            if v is not None and dn is not None:
                self.var_node[v] = dn
            self.bind_payloads(p.pat, dn, sc, depth + 1)
            return
        if dn is None:
            return
        if c is PBind:
            v = sc.vars.get(p.name)
            if v is not None:
                self.var_node[v] = dn
            return
        if c is not PCon or not p.args:
            return
        types = None
        name = p.path[-1]
        if dn.__class__ is TName and dn.groups and dn.groups[0]:
            g = dn.groups[0]
            if dn.path[-1] == "Result" and name == "Ok" and len(g) >= 1:
                types = [g[0]]
            elif dn.path[-1] == "Result" and name == "Err" and len(g) >= 2:
                types = [g[1]]
            elif dn.path[-1] == "Option" and name == "Some" and len(g) == 1:
                types = [g[0]]
        if types is None and dn.__class__ is TName and (len(dn.path) == 1 or ".".join(dn.path) in self.pkg_types):
            en = ".".join(dn.path) if len(dn.path) == 2 else dn.path[0]
            decl = self.enums.get(en) or (self.tuples.get(en) if name == en else None)
            tps = [t.name for t in getattr(decl, "tparams", None) or []]
            args = dn.groups[0] if dn.groups and dn.groups[0] else []
            if decl is not None and len(args) == len(tps):
                if decl.__class__ is EnumDecl:
                    cd = next((x for x in decl.cases or [] if x.name == name), None)
                    if cd is not None:
                        fts = [q.type for q in decl.header] if decl.header and getattr(cd, "payload", None) is None else [f.type for f in cd.fields or []]   # a header's fields are every case's
                        types = fts
                elif decl.__class__ is TupleDecl:
                    types = [f.type for f in decl.fields or []]
                if types is not None and tps:                            # `Box[V]`: a field written `T` is a `V`
                    sub = dict(zip(tps, args))

                    def hkt_union(t):
                        """A field written `C[X]` where `C` is a constructor parameter given the generic union `Cmds`: it is a `Cmds`."""
                        if t.__class__ is TName and len(t.path) == 1 and t.groups and t.path[0] in sub:
                            u = sub[t.path[0]]
                            if u.__class__ is TName and len(u.path) == 1 and not u.groups and self.union_bases(u) is not None:
                                return u
                        return None
                    types = [sub.get(t.path[0], t) if t.__class__ is TName and len(t.path) == 1 and not t.groups and t.path[0] in sub else
                             (hkt_union(t) or (None if t.__class__ is TName and any(self.mentions_type(t, tps) for _ in (0,)) else t)) for t in types]
        if types is None:
            return
        for i, (lbl, sub) in enumerate(p.args):
            ft = types[i] if lbl is None and i < len(types) else None
            self.bind_payloads(sub, ft, sc, depth + 1)

    def decl_node(self, e, sc, depth=0):
        """The written type of an expression, where one was written: a parameter or annotated local, the result of a function, a
        field of a tuple, an element of a declared List or Array.  The type system does not carry union type types, so this
        is how a `when` finds the union its value has."""
        c = e.__class__
        if depth > 4:
            return None
        if c is Name:
            v = sc.find(e.name)
            return self.var_node.get(v) if v is not None else None
        if c is Pipe and e.stage.__class__ is Call:                            # `xs |> f(a)` is `f(xs, a)`
            return self.decl_node(Call(e.stage.fn, [Arg(None, e.l, None)] + list(e.stage.args or []), e.stage.trailing), sc, depth + 1)
        if c is IfE or c is WhenE:                                             # every branch is written the same
            bodies = [b for _, b in e.branches] + ([e.else_] if e.else_ is not None else []) if c is IfE else [a.body for a in e.arms]
            nodes = [self.body_node(b, sc, depth + 1) for b in bodies]
            if nodes and all(x is not None for x in nodes) and len({self.type_node_text(x) for x in nodes}) == 1:
                return nodes[0]
            return None
        if c is Call and e.fn.__class__ is Name and sc.find(e.fn.name) is None and e.fn.name not in self.fns:
            nm, args = e.fn.name, e.args or []
            if nm in ("List", "Array", "Set") and args and all(a.label is None and a.expr is not None and not a.mod for a in args):
                ns = [self.decl_node(a.expr, sc, depth + 1) for a in args]          # `List(mk(1), mk(2))`
                if all(x is not None for x in ns) and len({self.type_node_text(x) for x in ns}) == 1:
                    return TName([nm], [[ns[0]]])
            if nm == "Dict" and args and all(a.label.__class__ is tuple and a.expr is not None for a in args):
                ns = [self.decl_node(a.expr, sc, depth + 1) for a in args]
                if all(x is not None for x in ns) and len({self.type_node_text(x) for x in ns}) == 1:
                    return TName(["Dict"], [[TName(["Any"], []), ns[0]]])
            if nm == "fmap" and len(args) == 2 and args[1].expr.__class__ is Lambda:
                ln = self.body_node(args[1].expr.body, sc, depth + 1, call_only=True)      # `fmap` keeps the container: a List of what the lambda gives
                dn = self.decl_node(args[0].expr, sc, depth + 1) if args[0].expr is not None and args[0].label is None else None
                if ln is not None and (dn is None or dn.__class__ is TName and dn.path[-1] in ("List", "Array")):
                    return TName(["List"], [[ln]])
            if nm == "get" and len(args) == 2 and args[0].label is None and args[0].expr is not None:
                dn = self.decl_node(args[0].expr, sc, depth + 1)
                if dn.__class__ is TName and dn.path[-1] in ("List", "Array") and dn.groups and len(dn.groups[0]) == 1:
                    return TName(["Result"], [[dn.groups[0][0], TName(["String"], [])]])
        if c is Q:                                                              # `mk()?` of a `Result[V, E]` or an `Option[V]` is a `V`
            dn = self.decl_node(e.e, sc, depth + 1)
            if dn.__class__ is TName and dn.path[-1] in ("Result", "Option") and dn.groups and dn.groups[0]:
                return dn.groups[0][0]
            return None
        if c is Call and e.fn.__class__ is Name and sc.find(e.fn.name) is None and e.fn.name not in self.fns:
            nm = e.fn.name                                                   # a constructor: `P(a: 1)`, or a bare case `Full(1)`
            if nm in self.tuples and nm not in self.cases:
                return TName([nm], [])
            if nm in self.cases and len(self.cases[nm]) == 1:
                return TName([self.cases[nm][0]], [])
        if c is Call and e.fn.__class__ is Field and e.fn.obj.__class__ is Name and sc.find(e.fn.obj.name) is None \
                and e.fn.obj.name in self.enums and any(x.name == e.fn.name for x in self.enums[e.fn.obj.name].cases or []):
            return TName([e.fn.obj.name], [])                                # `Box.Full(1)`
        if c is Call and e.fn.__class__ is Field:                              # a method: `s.shape()`, or `Shape.make()`
            f = e.fn
            tn = None
            if f.obj.__class__ is Name and sc.find(f.obj.name) is None and (f.obj.name in self.tuples or f.obj.name in self.enums):
                tn = f.obj.name
            else:
                ot = self.node_ty.get(id(f.obj))
                if ot is None and f.obj.__class__ is Name:
                    v = sc.find(f.obj.name)
                    ot = v.ty if v is not None else None
                if ot.__class__ is tuple and len(ot) == 2 and ot[0] == "named":
                    tn = ot[1]
            m = self.methods.get((tn, f.name)) if tn is not None else None
            if m is not None and not m.tparams and m.ret is not None:
                return m.ret
            return None
        if c is Call and e.fn.__class__ is Name:
            v = sc.find(e.fn.name)
            if v is not None and v in self.lam_ret:
                return self.lam_ret[v]                                       # a lambda bound to a name
            if v is not None:
                dn = self.decl_node(e.fn, sc, depth + 1)                     # `xs(i)`: an element
                if dn.__class__ is TName and dn.path[-1] in ("List", "Array") and dn.groups and len(dn.groups[0]) == 1 and len(e.args or []) == 1:
                    return dn.groups[0][0]
                return None
            fds = self.fns.get(e.fn.name)
            if fds and len(fds) == 1 and not fds[0].tparams and fds[0].alias is None:
                return fds[0].ret
            if fds and len(fds) == 1 and fds[0].alias is None and fds[0].ret.__class__ is TName and len(fds[0].ret.path) == 1 \
                    and not fds[0].ret.groups and fds[0].ret.path[0] in [t.name for t in fds[0].tparams or []]:
                fd, tname = fds[0], fds[0].ret.path[0]             # `first[T](xs: List[T]) T` called with a `List[V]` gives a `V`

                def bind(pt, an):
                    if pt.__class__ is not TName or an.__class__ is not TName:
                        return None
                    if len(pt.path) == 1 and pt.path[0] == tname and not pt.groups:
                        return an
                    if pt.path[-1] == an.path[-1] and pt.groups and an.groups and len(pt.groups) == len(an.groups):
                        for pg, ag in zip(pt.groups, an.groups):
                            for a, b in zip(pg, ag):
                                r = bind(a, b)
                                if r is not None:
                                    return r
                    return None
                for prm, a in zip([q for q in fd.params or [] if q.name != "self"], e.args or []):
                    an = self.decl_node(a.expr, sc, depth + 1) if a.expr is not None and not a.label else None
                    r = bind(prm.type, an) if prm.type is not None and an is not None else None
                    if r is not None:
                        return r
            return None
        if c is Field and e.obj.__class__ is Name and sc.find(e.obj.name) is None and e.obj.name in self.enums \
                and any(x.name == e.name for x in self.enums[e.obj.name].cases or []):
            return TName([e.obj.name], [])                                      # `Level.Low`, a case that takes no fields
        if c is Field:
            ot = self.node_ty.get(id(e.obj))
            if ot is None and e.obj.__class__ is Name:
                v = sc.find(e.obj.name)
                ot = v.ty if v is not None else None
            if ot.__class__ is tuple and len(ot) == 2 and ot[0] == "named" and ot[1] in self.tuples and not self.tuples[ot[1]].tparams:
                for f in self.tuples[ot[1]].fields or []:
                    if f.name == e.name:
                        return f.type
        return None

    def body_node(self, b, sc, depth=0, call_only=False):
        """The written type of a branch or lambda body: the value of its last expression.  A lambda body may name its own
        parameters, so only a call is read there."""
        if b.__class__ is Block:
            b = b.stmts[-1] if b.stmts else None
        if b.__class__ is not ExprStmt:
            return None
        if call_only and b.e.__class__ not in (Call, Pipe):
            return None
        return self.decl_node(b.e, sc, depth)

    def union_cover(self, n, sc, st=None):
        """A `when` on a value typed with a union type (a parameter, a local, a call, a field, a list element) must name every
        member (or have a `_` or binding arm). A pattern this does not recognize ends the check without an error, so a union
        holding an enum may be covered by its cases."""
        members = None
        if n.scrut.__class__ is Name:
            v = sc.find(n.scrut.name)
            members = self.union_vars.get(v) if v is not None else None
        if not members:
            dn = self.decl_node(n.scrut, sc)
            members = self.union_members(dn) if dn is not None else None
        if not members and st.__class__ is tuple and len(st) == 2 and st[0] == "named":
            members = self.union_members(TName([st[1]], []))      # the static type of any other expression
        if not members:
            return
        names = set(self.cases) | {"Ok", "Err"}
        covered = set()
        for a in n.arms:
            for p in a.pats or []:
                if a.guard is None and self.catch_all(p, names):
                    return
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if a.guard is not None:
                    continue
                if q.__class__ is PTyped and q.pat.__class__ is PWild and q.type.__class__ is TName:
                    covered.add(self.type_node_text(q.type))
                elif q.__class__ is PCon and len(q.path) == 1 and q.path[0] in members \
                        and all(x.__class__ in (PWild, PBind) for _, x in q.args or []):
                    covered.add(q.path[0])
                elif q.__class__ is PCon and len(q.path) == 1 and q.path[0] in members:
                    continue                                    # `Dog("Rex")` may not match every Dog
                elif q.__class__ is PCon and len(q.path) == 1 and q.args is None and self.heads_of(members, q.path[0]):
                    hs = self.heads_of(members, q.path[0])
                    if len(hs) > 1:
                        self.err(getattr(q, "line", 0) or n.line, f"`{q.path[0]}` could be {' or '.join('`' + h + '`' for h in hs)} here: write the full type")
                        return
                    covered.add(hs[0])                          # the union has one `List[...]` member, so `List` names it
                elif q.__class__ is PCon and len(q.path) == 1 and q.args is None and q.path[0] in ("Int", "String", "Bool", "Float", "Double", "Char", "Decimal") \
                        and q.path[0] not in members and not any(m.startswith(q.path[0] + "[") for m in members) \
                        and q.path[0] not in self.tuples and q.path[0] not in self.enums and q.path[0] not in self.aliases:
                    self.err(getattr(q, "line", 0) or n.line, f"`{q.path[0]}` is not a member of this union ({' | '.join(members)}), so this arm can never match")
                    return
                else:
                    return                                      # not a plain member pattern: do not guess
        miss = [m for m in members if m not in covered]
        if miss:
            self.err(n.line, "`when` does not cover " + ", ".join(f"`{m}`" for m in miss))

    def exhaustive(self, n, st):
        arms = n.arms
        # find the enum from patterns
        enum = None
        if st.__class__ is tuple and st[0] == "named" and st[1] in self.enums:
            enum = st[1]
        pats = [(a, p) for a in arms for p in (a.pats or [])]
        names = set(self.cases)
        names |= {"Ok", "Err"}
        if enum is None:
            cand = set()
            for _, p in pats:
                if p.__class__ is PCon:
                    last = p.path[-1]
                    if len(p.path) == 2 and p.path[0] in self.enums:
                        cand.add(p.path[0])
                    elif last in self.cases and len(self.cases[last]) == 1:
                        cand.add(self.cases[last][0])
                    elif last in ("Ok", "Err"):
                        cand.add("Result")
            if len(cand) == 1:
                enum = cand.pop()
        for a, p in pats:
            if a.guard is None and self.catch_all(p, names):
                return
        if enum is None and pats and all(q.__class__ is PBin for _, q in pats):
            self.bin_cover(n, pats)
            return
        if enum is None and pats and any(self.has_rec(q) for _, q in pats) and not any(a.guard is None and self.catch_all(q, names) for a, q in pats):
            self.err(n.line, "`when` with a pattern function needs a `_` arm: a pattern function can fail for any value")
            return
        if enum is None:
            if st in ("Int", "String", "Char", "Bool") and pats:
                if st == "Bool":
                    lits = {p.expr.b for _, p in pats if p.__class__ is PLit and p.expr.__class__ is BoolLit}
                    if lits >= {True, False}:
                        return
                    miss = "true" if True not in lits else "false"
                    self.err(n.line, f"`when` does not cover `{miss}`")
                elif all(p.__class__ in (PLit, PRange, PRel, PIn, PBind, PWild, PAs, PStr) for _, p in pats):
                    guarded = any(a.guard is not None and p.__class__ in (PBind, PWild, PAs) for a, p in pats)
                    self.err(n.line, f"`when` on `{tshow(st)}` needs a `_` arm" + (" (an arm with an `if` guard does not count: the compiler can't tell that the guards cover every value)" if guarded else ""))
            elif st.__class__ is tuple and st[0] == "bounded":
                self.bounded_cover(n, st, pats)
            return
        if enum == "Result":
            required = ["Ok", "Err"]
        else:
            required = [c.name for c in self.enums[enum].cases or []]
            imp = self.gadt_impossible(enum, st)
            for a, p in pats:
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if q.__class__ is PCon and q.path[-1] in imp:
                    self.err(getattr(q, "line", 0) or n.line, f"`{q.path[-1]}` is a `{tshow(imp[q.path[-1]])}`, but the value is a `{tshow(st)}`, so this arm can never match")
            required = [c for c in required if c not in imp]
        covered = set()
        for a, p in pats:
            q = p
            while q.__class__ is PAs:
                q = q.pat
            if q.__class__ is PCon and q.path[-1] in required and a.guard is None:
                covered.add(q.path[-1])
            elif q.__class__ is PBind and q.name in required and a.guard is None:
                covered.add(q.name)
        miss = [c for c in required if c not in covered]
        if miss:
            self.err(n.line, "`when` does not cover " + ", ".join(f"`{m}`" for m in miss))

    # ---------------------------------------------------- nested exhaustiveness
    class _Bail(Exception):
        pass

    def pat_family(self, p):
        """(key, arity, family) of a pattern's head constructor, None for a wildcard; raises _Bail for anything not understood."""
        while p.__class__ is PAs:
            p = p.pat
        c = p.__class__
        if c is PWild:
            return None
        if c is PBind:
            if p.name in self.cases and len(self.cases[p.name]) == 1:
                ed = self.enums[self.cases[p.name][0]]
                cs = next(x for x in ed.cases if x.name == p.name)
                if (cs.fields or []) or getattr(ed, "header", None) or getattr(cs, "ret", None) is not None:
                    raise self._Bail()
                return (ed.name, p.name), 0, ed.name
            return None
        if c is PTuple:
            return ("tuple", len(p.items or [])), len(p.items or []), "tuple"
        if c is PLit:
            e = p.expr
            if e.__class__ is BoolLit:
                return ("Bool", e.b), 0, "Bool"
            if e.__class__ in (IntLit, StrLit, CharLit) and not getattr(e, "parts", None):
                return ("lit", repr(getattr(e, "v", None))), 0, "lit"
            raise self._Bail()
        if c is PCon:
            nm = p.path[-1]
            if nm in ("Ok", "Err") and not any(x in self.enums or x in self.tuples for x in ("Ok", "Err")):
                return ("Result", nm), 1, "Result"
            if len(p.path) == 2 and p.path[0] in self.enums:
                en = p.path[0]
            elif len(p.path) == 1 and nm in self.cases and len(self.cases[nm]) == 1:
                en = self.cases[nm][0]
            else:
                raise self._Bail()
            ed = self.enums[en]
            cs = next((x for x in ed.cases if x.name == nm), None)
            if cs is None or getattr(ed, "header", None) or getattr(cs, "ret", None) is not None:
                raise self._Bail()
            n_f = len([f for f in cs.fields or [] if getattr(f, "name", None) != "..."])
            if len(p.args or []) != n_f:
                raise self._Bail()
            return (en, nm), n_f, en
        raise self._Bail()

    def family_sig(self, fam, key):
        if fam == "Bool":
            return [(("Bool", True), 0), (("Bool", False), 0)]
        if fam == "Result":
            return [(("Result", "Ok"), 1), (("Result", "Err"), 1)]
        if fam == "tuple":
            return [(key, key[1])]
        if fam == "lit":
            return None
        ed = self.enums[fam]
        return [((fam, c.name), len([f for f in c.fields or [] if getattr(f, "name", None) != "..."])) for c in ed.cases]

    def show_ctor(self, key, subs):
        if key[0] == "tuple":
            return "(" + ", ".join(subs) + ")"
        nm = key[1]
        if key[0] == "Bool":
            return "true" if nm else "false"
        return f"{nm}({', '.join(subs)})" if subs else str(nm)

    def cover_witness(self, rows, k):
        """A list of k pattern texts for a value no row matches, or None when the rows cover everything."""
        if k == 0:
            return [] if not rows else None
        heads = [self.pat_family(r[0]) for r in rows]
        ctors = []
        fam = None
        for h in heads:
            if h is None:
                continue
            if fam is None:
                fam = h[2]
            elif fam != h[2]:
                raise self._Bail()
            if h[0] not in [c for c, _ in ctors]:
                ctors.append((h[0], h[1]))
        def strip(p):
            while p.__class__ is PAs:
                p = p.pat
            return p
        def subs_of(p):
            p = strip(p)
            if p.__class__ is PCon:
                return [q for _, q in (p.args or [])]
            if p.__class__ is PTuple:
                return [q for _, q in (p.items or [])]
            return []
        wild = PWild()
        if not ctors:
            w = self.cover_witness([r[1:] for r in rows], k - 1)
            return None if w is None else ["_"] + w
        sig = self.family_sig(fam, ctors[0][0])
        if sig is not None and all(any(c == s for s, _ in sig) for c, _ in ctors) and all(s in [c for c, _ in ctors] for s, _ in sig):
            for key, ar in sig:
                spec = []
                for r, h in zip(rows, heads):
                    if h is None:
                        spec.append([wild] * ar + r[1:])
                    elif h[0] == key:
                        spec.append(subs_of(r[0]) + r[1:])
                w = self.cover_witness(spec, ar + k - 1)
                if w is not None:
                    return [self.show_ctor(key, w[:ar])] + w[ar:]
            return None
        dflt = [r[1:] for r, h in zip(rows, heads) if h is None]
        w = self.cover_witness(dflt, k - 1)
        if w is None:
            return None
        missing = "_"
        if sig is not None:
            for key, ar in sig:
                if key not in [c for c, _ in ctors]:
                    missing = self.show_ctor(key, ["_"] * ar)
                    break
        return [missing] + w

    def nested_cover(self, n):
        """`Some(Circle(r))` and `Some(Sq(s))` without `Some(Tri(a))`; `(Circle(r), 1)` without the other numbers: a pattern matrix check."""
        rows = []
        for a in n.arms:
            if a.guard is not None:
                continue
            for p in a.pats or []:
                rows.append([p])
        if not rows:
            return
        try:
            w = self.cover_witness(rows, 1)
        except self._Bail:
            return
        except (AttributeError, KeyError, StopIteration):
            return
        if w is not None:
            self.err(n.line, f"`when` does not cover `{w[0]}`")

    def bin_cover(self, n, pats):
        """A `when` of only Bin arms: the arms without literals or field-sized runs, and without a guard, cover byte lengths."""
        iv = []
        for a, p in pats:
            if a.guard is not None:
                continue
            m, open_, ok = 0, False, True
            for e in p.elems:
                if e[0] == "lit":
                    ok = False
                    break
                _t, nm, kind, arg = e
                if kind == "bits":
                    m += arg
                elif kind == "bytes":
                    if arg is None:
                        open_ = True
                    elif isinstance(arg, int):
                        m += 8 * arg
                    else:
                        ok = False
                        break
                else:
                    m += 8 * (1 if kind in ("u8", "i8") else int(kind[1:-2]) // 8)
            if ok:
                iv.append((m // 8, None if open_ else m // 8))
        pos = 0
        for lo, hi in sorted(iv, key=lambda t: t[0]):
            if lo > pos:
                break
            if hi is None:
                return
            pos = max(pos, hi + 1)
        self.err(n.line, f"`when` on bytes does not cover length {pos}: add a `_` arm")

    def bounded_cover(self, n, st, pats):
        lo, hi = st[1], st[2]
        have = set()
        for a, p in pats:
            if a.guard is not None:
                continue
            if p.__class__ is PLit and p.expr.__class__ is IntLit:
                have.add((p.expr.v, p.expr.v))
            elif p.__class__ is PRel:
                k = self.const_int(p.operand)
                if k is None:
                    return
                have.add({">=": (k, hi), ">": (k + 1, hi), "<=": (lo, k), "<": (lo, k - 1)}[p.op])
            elif p.__class__ is PRange and p.step is not None:
                continue                                  # a stepped range skips values, so it covers nothing by itself
            elif p.__class__ is PRange:
                a_, b_ = self.const_int(p.lo) if p.lo else lo, self.const_int(p.hi) if p.hi else hi
                if a_ is None or b_ is None:
                    return
                have.add((a_, b_ if p.incl else b_ - 1))
            else:
                return
        pos = lo
        for a_, b_ in sorted(have):
            if a_ > pos:
                break
            pos = max(pos, b_ + 1)
        if pos <= hi:
            self.err(n.line, f"`when` does not cover `{pos}..{hi}` of `{tshow(st)}`")

    # ------------------------------------------------------------ calls
    # ---------------------------------------------------------------- curry and uncurry (Spec 11)
    def fn_params(self, e, sc):
        """The declared parameters of a function value that is a lambda or a plain named function, else None."""
        if e.__class__ is Lambda:
            return list(e.params or [])
        if e.__class__ is Name and sc.find(e.name) is None and e.name in self.fns and len(self.fns[e.name]) == 1:
            fd = self.fns[e.name][0]
            if fd.tparams or fd.alias is not None:
                return None
            return list(fd.params or [])
        return None

    def curry_name(self, fn, sc):
        if fn.__class__ is Name and fn.name == "curry" \
                and sc.find(fn.name) is None and fn.name not in self.fns:
            return fn.name
        return None

    def uncurry_count(self, fn, sc):
        """For `uncurry[n]`, the constant n (or False when it is not a constant of 2 or more); None when fn is not uncurry."""
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name == "uncurry" \
                and sc.find("uncurry") is None and "uncurry" not in self.fns:
            g = fn.groups[0][0] if fn.groups and fn.groups[0] else None
            v = const_eval(g.expr, {}) if g.__class__ is TExpr else NOCONST
            return v if isinstance(v, int) and not isinstance(v, bool) and v >= 2 else False
        return None

    def curry_shape(self, e, sc):
        """("curried", k): k one-argument calls remain.  ("uncurried", n): takes n arguments at once.  Else None."""
        if e.__class__ is not Call:
            return None
        cn = self.curry_name(e.fn, sc)
        if cn is not None and len(e.args or []) == 1:
            ps = self.fn_params(e.args[0].expr, sc)
            if ps is None:
                return None
            return ("curried", len(ps)) if len(ps) >= 2 else None
        un = self.uncurry_count(e.fn, sc)
        if un:
            return ("uncurried", un)
        inner = self.curry_shape(e.fn, sc)
        if inner and inner[0] == "curried" and len(e.args or []) == 1 and inner[1] > 1:
            return ("curried", inner[1] - 1) if inner[1] - 1 > 0 else None
        return None

    def check_atom_valid(self, args, ats, n):
        """The `valid:` argument of `Atom[T](v, valid: f)` must be a function that returns a Bool."""
        if len(args) != 2 or getattr(args[1], "label", None) != "valid" or len(ats) < 2 or ats[1] is None:
            return
        t = ats[1][0]
        if t is None:
            return
        if t.__class__ is not tuple or t[0] != "fn":
            self.err(n.line, f"`valid:` must be a function from the Atom's type to Bool, not {tshow(t)}")
        elif t[2] is not None and self.base(t[2]) not in ("Bool", ("named", "Bool")) and not self.has_unsettled(t[2]):
            self.err(n.line, f"`valid:` must return a Bool, but this function returns {tshow(t[2])}")

    def check_curry_call(self, n, sc):
        """Typing rules for `curry(f)`, `curryN(f)`, and `uncurry[n](g)` themselves."""
        fn, args = n.fn, n.args or []
        cn = self.curry_name(fn, sc)
        if cn is not None:
            if len(args) != 1:
                self.err(n.line, f"`{cn}` takes one function")
                return
            ps = self.fn_params(args[0].expr, sc)
            if ps is None:
                return
            bad = [p.name for p in ps if p.mod in ("ref", "lazy", "using") or p.variadic]
            if bad:
                self.err(n.line, f"`{cn}` cannot take a function with a ref, lazy, using, or variadic parameter (`{bad[0]}`)")
            want = int(cn[5:]) if len(cn) > 5 else None
            if len(ps) < 2:
                self.err(n.line, f"`{cn}` needs a function of two or more parameters, but this one has {len(ps)}")
            elif want is not None and len(ps) != want:
                self.err(n.line, f"`{cn}` is for functions of {want} parameters, but this one has {len(ps)}")
            return
        un = self.uncurry_count(fn, sc)
        if un is False:
            self.err(n.line, "`uncurry[n]` needs a constant n of 2 or more, as in `uncurry[2](g)`")
            return
        if un:
            if len(args) != 1:
                self.err(n.line, "`uncurry[n]` takes one function")
                return
            ps = self.fn_params(args[0].expr, sc)
            if ps is not None and len(ps) != 1:
                self.err(n.line, f"`uncurry[{un}]` takes a function of one parameter that returns a function, but this one has {len(ps)} parameters")

    def check_curried_application(self, n, sc):
        shape = self.curry_shape(n.fn, sc)
        args = n.args or []
        if shape is None or any(getattr(a, "mod", None) for a in args) or any(self.has_ph(a.expr) for a in args):
            return
        if shape[0] == "curried" and len(args) != 1:
            self.err(n.line, f"a curried function takes one argument at a time ({shape[1]} to go), but this call gives {len(args)}; "
                             "write f(a)(b), or use the function itself for f(a, b)")
        elif shape[0] == "uncurried" and len(args) != shape[1] and not any(a.expr.__class__ is TupleE for a in args):
            self.err(n.line, f"`uncurry[{shape[1]}]` makes a function of {shape[1]} arguments, but this call gives {len(args)}")

    DYN_READS = ("field", "at", "as_bool", "as_int", "as_float", "as_text", "as_list", "from_dyn")

    def tag_table(self):
        """Names of functions and methods declared `unsafe` or `dynamic` (or, for foreign functions, taking a raw pointer)."""
        t = getattr(self, "_tags", None)
        if t is None:
            t = self._tags = {}
            decls = [c for cl in self.fns.values() for c in cl] + list(self.methods.values())
            for d in decls:
                fl = set(getattr(d, "flags", None) or ()) & {"unsafe", "dynamic"}
                if id(d) in self.foreign_ids and self.mentions_ptr(d.params):
                    fl.add("unsafe")
                if fl:
                    t.setdefault(d.name, set()).update(fl)
        return t

    def mentions_ptr(self, x):
        if isinstance(x, (list, tuple)):
            return any(self.mentions_ptr(y) for y in x)
        if x.__class__ is TName and x.path and x.path[-1] == "Ptr":
            return True
        return hasattr(x, "_fields") and any(self.mentions_ptr(getattr(x, f)) for f in x._fields)

    def is_dyn_ty(self, t):
        t = self.base(t) if t is not None else None
        return t.__class__ is tuple and t[0] == "named" and str(t[1]).split(".")[-1] == "Dyn"

    def note_safety(self, n, sc, pipe0, extra):
        """A call that reads a `Dyn`, or reaches a function that is `unsafe` or `dynamic`, must sit in a function tagged the same way."""
        fd = getattr(self, "cur_fn", None)
        if fd is None:
            return
        f = n.fn
        name = f.name if f.__class__ in (Name, Field) else None
        if name is None:
            return
        have = set(fd.flags or ()) & {"unsafe", "dynamic"}
        need = {}
        if name in self.DYN_READS:
            if f.__class__ is Field:
                recv = self.quick_ty(f.obj, sc)
            elif extra:
                recv = pipe0
            elif n.args:
                recv = self.quick_ty(n.args[0].expr, sc)
            else:
                recv = None
            if name == "from_dyn" or self.is_dyn_ty(recv):
                need["dynamic"] = f"reads a `Dyn` with `{name}`"
        shadow = f.__class__ is Name and sc.find(name) is not None
        for tag in (() if shadow else self.tag_table().get(name, ())):
            need.setdefault(tag, f"calls `{name}`, which is `{tag}`")
        for tag, why in need.items():
            direct = (tag == "dynamic" and why.startswith("reads")) or (tag == "unsafe" and self.foreign_call(name))
            if tag in have or fd.name == name:
                continue
            if direct:
                self.err(n.line, f"`{fd.name}` {why}, so it must be declared `{tag} fn`")
            elif STRICT_SAFETY[0]:
                self.err(n.line, f"`{fd.name}` {why}; with `safety = \"strict\"` it must be declared `{tag} fn` too")

    def foreign_call(self, name):
        return any(id(c) in self.foreign_ids for c in self.fns.get(name) or [])

    def check_range_calls(self, n, sc):
        """The retired spellings: `Range(a..b, s)` (the step is written inside the range) and `random_int(lo, hi)` (it takes a range)."""
        f = n.fn
        if f.__class__ is not Name or f.name in self.fns or sc.find(f.name) is not None:
            return
        na = len(n.args or [])
        if f.name == "Range" and "Range" not in self.tuples and na == 2:
            self.err(n.line, "`Range(a..b, s)` is gone: write the step inside the range, `a..b step s` (a negative step counts down: `10..1 step -3`)")
        if f.name == "random_int" and na == 2:
            self.err(n.line, "`random_int` takes a range: write `random_int(lo..hi)` (for example `random_int(1..6)`)")

    UNIT_FNS = ("abs", "sqrt", "pow", "floor", "ceil", "round", "product", "magnitude")

    def unit_call(self, n, sc):
        """A built-in math function applied to a quantity: `abs` keeps the unit, `sqrt` halves it, `pow(x, 2)` multiplies it, `floor`
        `ceil` `round` keep it on an Int, `magnitude` drops it, and `product` is refused (the unit would depend on the length).
        NOANY when no argument is a quantity."""
        name = n.fn.name
        args = [a.expr for a in (n.args or []) if getattr(a, "expr", None) is not None]
        if not args:
            return NOANY
        ts = [self.ev(x, sc)[0] for x in args]
        q = ts[0]
        if name == "product":
            el = q[2][0] if q.__class__ is tuple and q[0] == "app" and len(q[2]) == 1 else None
            if el.__class__ is tuple and el[0] == "qty":
                self.err(n.line, f"`product` of `{tshow(el)}` values has no single unit (it depends on how many there are): multiply them one by one, or take `magnitude` of each first")
                return None, None
            return NOANY
        if not (q.__class__ is tuple and q[0] == "qty"):
            return NOANY
        base, dims = q[1], q[2]
        if name == "abs":
            return q, None
        if name == "magnitude":
            return base, None
        if name in ("floor", "ceil", "round"):
            return self.qty_type("Int", dims), None
        if name == "sqrt":
            if any(e % 2 for _n, e in dims):
                self.err(n.line, f"`sqrt` of `{tshow(q)}` has no whole unit: every unit power must be even (`sqrt` of `Double[m^2]` is `Double[m]`)")
                return None, None
            return self.qty_type("Float", tuple((nm, e // 2) for nm, e in dims)), None
        if name == "pow":
            k = self.const_int(args[1]) if len(args) > 1 else None
            if k is None or ts[1] != "Int" and not (ts[1].__class__ is tuple and ts[1][0] == "bounded"):
                self.err(n.line, f"the exponent of `pow` on `{tshow(q)}` must be a constant whole number (`pow(x, 2)`), so the unit of the result is known")
                return None, None
            return self.qty_type(base, units.power(dims, k)), None
        return NOANY

    def attach_block(self, n, sc):
        """`ul(class: "menu")` and an indented block of children: the block (already one list expression) is passed as the argument for the
        callee's `block` parameter, which must be a `List`."""
        fd = None
        f = n.fn
        if f.__class__ is Name and sc.find(f.name) is None and len(self.fns.get(f.name, ())) == 1:
            fd = self.fns[f.name][0]
        elif f.__class__ is Field and f.obj.__class__ is Name and sc.find(f.obj.name) is None and f"{f.obj.name}.{f.name}" in self.fns:
            fd = self.fns[f"{f.obj.name}.{f.name}"][0]
        who = f.name if f.__class__ in (Name, Field) else "this function"
        bp = next((i for i, p in enumerate(fd.params or []) if getattr(p, "block", None)), None) if fd is not None else None
        if bp is None:
            self.err(n.line, f"`{who}` has no `block` parameter, so it can't take an indented block of children (declare one: `fn {who}(.., block items List[T])`)")
            n.block = None
            return
        p = fd.params[bp]
        if p.type.__class__ is not TName or p.type.path[-1] != "List":
            self.err(n.line, f"the `block` parameter `{p.name}` of `{who}` must be a `List` of the children (`block {p.name} List[T]`)")
        if any(a.label == p.name for a in n.args) or sum(1 for a in n.args if not a.label) > bp:
            self.err(n.line, f"`{who}` is given its `{p.name}` twice: once in the parentheses and once as an indented block")
            n.block = None
            return
        n.args = list(n.args) + [Arg(p.name, n.block, None)]
        n.block = None

    def prep_bare(self, n, sc):
        """An expanded bare call whose callee has a `block` parameter: its indented lines are the block's children."""
        if n.block is None and getattr(n, "bare", None) and n.fn.__class__ is Name and (sc is None or sc.find(n.fn.name) is None) \
                and len(self.fns.get(n.fn.name, ())) == 1 and any(getattr(p, "block", None) for p in self.fns[n.fn.name][0].params or []) \
                and n.args and all(a.label is None and a.mod is None for a in n.args):
            params = self.fns[n.fn.name][0].params or []
            if any(not getattr(p, "block", None) for p in params):
                # every indented line is a block item, so the other arguments must go on the call's own line
                self.err(n.line, f"`{n.fn.name}` takes arguments before its block: write them on the call's line, "
                                 f"and only the block's items below it")
                return
            n.block = Call(Name("List", line=n.line), [Arg(None, a.expr, None, line=n.line) for a in n.args], None, None, None, None, line=n.line)
            n.args = []

    def e_Call(self, n, sc, *a, **k):
        self.prep_bare(n, sc)
        if n.block is not None:
            self.attach_block(n, sc)
        if self.unit_dims and n.fn.__class__ is Name and n.fn.name in self.UNIT_FNS and n.fn.name not in self.fns \
                and sc.find(n.fn.name) is None:
            r = self.unit_call(n, sc)
            if r is not NOANY:
                return r
        r = self.e_Call_main(n, sc, *a, **k)
        if n.fn.__class__ is Name and n.fn.name in FOLD and sc.find(n.fn.name) is None and r.__class__ is tuple and len(r) == 2 and r[1] is None \
                and r[0] in ("Int", "Float"):
            v = const_eval(n, {})
            if v is not NOCONST and isinstance(v, int) == (r[0] == "Int"):
                return r[0], v          # `6 / abs(0)` is a division by a constant zero
        return r

    def e_Call_main(self, n, sc, *a, **k):
        self.check_range_calls(n, sc)
        self.note_safety(n, sc, self.pipe_ty, k.get("extra", a[0] if a else 0))
        self.rf_check_call(n, sc, k.get("extra", a[0] if a else 0))
        self.rf_check_construct(n, sc)
        self.check_dict_spread(n, sc)
        self.check_dict_dupes(n, sc)
        self.check_literal_closures(n, sc)
        mark = len(self.pending_gone)
        self.gadt_lambda_hints(n, sc)
        sess_call = SESS["on"] and self.is_session_call(n, sc) and n.args and hasattr(n.args[0], "expr") and n.args[0].expr.__class__ is Name
        if sess_call:
            self.sess_first.add(id(n.args[0].expr))
        self.check_local_fn_arity(n, sc)
        self.check_lits_in_call(n, sc)
        self.check_nullary_called(n, sc)
        r = self._e_Call(n, sc, *a, **k)
        if n.fn.__class__ is Name and n.fn.name not in self.fns and sc.find(n.fn.name) is None:
            al = self.aliases.get(n.fn.name)
            if al is not None and al.kind == "opaque" and not al.tparams and r.__class__ is tuple:
                r = (("named", n.fn.name),) + tuple(r[1:])      # `Feet(1.0)` is a Feet, not a bare Double
        if n.fn.__class__ is Name and n.fn.name in ("println", "print", "dbg") and n.fn.name not in self.fns and sc.find(n.fn.name) is None:
            for a_ in n.args or []:
                msg = self.late_method(self.arg_ty.get(id(getattr(a_, "expr", None))), "show", n.line)
                if msg:
                    self.err(n.line, msg)
                    break
        if SESS["on"] and not sess_call and n.fn.__class__ is Name and n.fn.name in self.consumes and sc.find(n.fn.name) is None:
            for i in self.consumes[n.fn.name]:               # a function that takes over an endpoint uses it up, with or without `move`
                a_ = n.args[i] if i < len(n.args or []) else None
                x = getattr(a_, "expr", None)
                v = sc.find(x.name) if x.__class__ is Name else None
                if v is not None and _is_endpoint(v.ty):
                    self.pending_gone.append((n, sc, x.name, "handed to `%s`, which finishes the conversation" % n.fn.name))
        if sess_call:
            self.pending_gone.append((n, sc, n.args[0].expr.name, "used up by this step of its protocol"))
            for extra_arg in n.args[1:]:
                x = getattr(extra_arg, "expr", None)
                v = sc.find(x.name) if x.__class__ is Name else None
                if v is not None and _is_endpoint(v.ty):
                    self.pending_gone.append((n, sc, x.name, "sent to the other side"))      # delegation: an endpoint sent over a session is gone here
        if n.fn.__class__ is Field:
            self.check_union_method(n, sc)
            self.check_concrete_method(n, sc)
        elif n.fn.__class__ is Name and len(self.fns.get(n.fn.name, ())) == 1:
            fdc = self.fns[n.fn.name][0]
            fa = n.args or []
            if fdc.__class__ is FnDecl and fdc.tparams and n.trailing is None and not getattr(n, "extra", None) \
                    and all(hasattr(a, "expr") and not a.label and not getattr(a, "mod", None) and a.expr.__class__ not in (PH, Slot) for a in fa) \
                    and not any(q.variadic or q.mod or q.default is not None or q.pat is not None for q in fdc.params or []) \
                    and sc.find(n.fn.name) is None and len(fa) != len(fdc.params or []) and fa:
                self.err(n.line, f"`{fdc.name}` takes {len(fdc.params or [])} argument{'s' if len(fdc.params or []) != 1 else ''}, but {len(fa)} given")
            for prm, a in zip([q for q in fdc.params or [] if getattr(q, "name", None) != "self"], n.args or []):
                if hasattr(a, "expr") and prm.type is not None and self.union_name_of(prm.type) is not None:
                    self.has_expect(a.expr, prm.type)          # `show_arith(mul(lit(1), lit(2)))`: the union the argument builds into
        tr = self.tparam_static_call(n, sc) if n.fn.__class__ is Field else None
        if tr is not None:
            r = (tr, r[1] if r.__class__ is tuple and len(r) > 1 else None)
        if n.fn.__class__ is Name and n.fn.name == "write" and "write" not in self.fns and len(n.args or []) == 2:
            ct = self.node_ty.get(id(n.args[0].expr))      # `write(tx, closure)`: the channel's element type is the slot
            if ct.__class__ is tuple and ct[0] == "app" and ct[1] in ("ChanW", "ChanR") and ct[2]:
                self.check_stored_type(self.node_ty.get(id(n.args[1].expr)), ct[2][0], n.line)
        for item in self.pending_gone[mark:]:
            self.mark_gone(*item)          # the receiver is gone once the call has been checked
        del self.pending_gone[mark:]
        return r

    def check_local_fn_arity(self, n, sc):
        """`f = (x) -> x + 1` then `f(1, 2)`: a local function value is called with as many arguments as its type has parameters."""
        if n.fn.__class__ is not Name or n.trailing is not None or getattr(n, "extra", None):
            return
        v = sc.find(n.fn.name)
        ft = getattr(v, "ty", None) if v is not None else None
        if ft.__class__ is not tuple or ft[0] != "fn" or not self.arity_known(ft):
            return
        args = n.args or []
        if any(not hasattr(a, "expr") or a.label or getattr(a, "mod", None) or a.expr.__class__ in (PH, Slot) for a in args):
            return
        if args and len(args) != len(ft[1]):            # (`h()` of a lambda written `() -> 5` is left alone: its type counts a hidden parameter)
            self.err(n.line, f"`{n.fn.name}` takes {len(ft[1])} argument{'s' if len(ft[1]) != 1 else ''}, but {len(args)} given")
            return
        for i, a in enumerate(args):                    # `f = (a Int) -> a` then `f("x")`: a scalar argument of the wrong type
            pt = ft[1][i] if i < len(ft[1]) else None
            if pt in self.SCAL:
                at = self.ev(a.expr, sc)[0]
                if at in self.SCAL and at != pt and not ({at, pt} <= {"Int", "Float", "Decimal"} and at == "Int"):
                    self.err(n.line, f"`{n.fn.name}` takes a `{tshow(pt)}` here, but `{tshow(at)}` given")
        lam = self.lam_node.get(v)
        if lam is not None and lam.params and len(lam.params) == len(args) and any(p.type is None and p.name for p in lam.params):
            self.recheck_lambda(n, sc, lam, args)

    def recheck_lambda(self, n, sc, lam, args):
        """`f = (a) -> a + 1` then `f("s")`: the body is checked again with the unannotated parameters given the scalar types of this
        call's arguments, and what it reports is reported at the call."""
        inner = Sc(sc, open_=False)
        inner.fnb = True
        bound = False
        for p, a in zip(lam.params, args):
            if p.type is None and p.name:
                at = self.base(self.ev(a.expr, sc)[0])
                if at in self.SCAL or (at.__class__ is tuple and at[0] in ("tup", "named", "app") and not self.has_unsettled(at)):
                    inner.vars[p.name] = Var(at, False, self.loop_depth)
                    bound = True
                    continue
            if p.name:
                inner.vars[p.name] = Var(self.ty_of_type(p.type) if p.type is not None else None, False, self.loop_depth)
        if not bound:
            return
        body = lam.body
        if body.__class__ is Block and len(body.stmts or []) == 1 and body.stmts[0].__class__ is ExprStmt:
            body = body.stmts[0].e
        elif body.__class__ is ExprStmt:
            body = body.e
        if body.__class__ is Block:
            return
        seen = list(self.diags)
        saved = (self.fn_ret, self.loop_depth, self.exit_ctx, self.in_fiber)
        self.fn_ret = None
        try:
            self.ev(body, inner)
        finally:
            self.fn_ret, self.loop_depth, self.exit_ctx, self.in_fiber = saved
        new = self.diags[len(seen):]
        del self.diags[len(seen):]
        for d in new:
            if not any(o.msg == d.msg for o in seen):
                self.err(n.line, f"`{n.fn.name}` is called with an argument its body can't take: {d.msg}")
                break

    def check_nullary_called(self, n, sc):
        """`None()`: a case without fields is written without parentheses."""
        f = n.fn
        if f.__class__ is not Name or n.args or n.trailing is not None or sc.find(f.name) is not None \
                or f.name in self.fns or f.name in self.tuples or f.name not in self.cases:
            return
        eds = [self.enums[e] for e in self.cases[f.name] if e in self.enums]
        if eds and all(not (next((c for c in ed.cases if c.name == f.name), None) or type("X", (), {"fields": [1]})).fields for ed in eds):
            self.err(n.line, f"`{f.name}` has no fields, so write `{f.name}`, not `{f.name}()`")

    def check_literal_closures(self, n, sc):
        """Capturing closures written inside a `Dict(...)`, `List(...)`, `Set(...)` or `Array(...)` literal (moxie only; in moxie/gc a closure
        is a heap object). They need one capture layout: the one the annotation writes (`(Int) -> Int with (Int)`), else the layout of the
        first closure, and every closure after it must capture the same kinds of values."""
        from .values import GC
        base = n.fn.base if n.fn.__class__ is GenApp else n.fn
        if GC[0] or base.__class__ is not Name or base.name not in ("Dict", "List", "Set", "Array") \
                or base.name in self.tuples or base.name in self.enums:
            return
        def lams(e):
            if e.__class__ is Lambda:
                yield e
            elif e.__class__ is TupleE:
                for it in e.items:
                    yield from lams(it[1])
        def names_of(e):
            if e.__class__ is Name:
                yield e.name
            elif e.__class__ is TupleE:
                for it in e.items:
                    yield from names_of(it[1])
        found = []
        for a in n.args or []:
            ex = getattr(a, "expr", None)
            for lam in lams(ex):
                found.append((lam, getattr(a, "line", 0) or n.line))
            for nm in names_of(ex):
                found.append((nm, getattr(a, "line", 0) or n.line))
        if not found:
            return
        want, written = None, False
        ann = self.__dict__.get("slot_anns", {}).get(id(n))
        slots = []
        if ann is not None and ann.__class__ is TName and ann.groups:
            slots = [x for g in ann.groups for x in (g if isinstance(g, list) else [g]) if x.__class__ is TFn]
        gen = n.fn.groups if n.fn.__class__ is GenApp and getattr(n.fn, "groups", None) else None
        if not slots and gen:
            slots = [x for g in gen for x in (g if isinstance(g, list) else [g]) if x.__class__ is TFn]
        slots = [x for x in slots if not self.type_mentions_param(x)]
        if slots:
            written = True
            ft = self.ty_of_type(slots[-1])
            want = ft[3] if len(ft) > 3 else None
        for item, line in found:
            if item.__class__ is Lambda:
                names = self.lambda_captures(item, sc)
                lay = self.lam_layout(item, sc) if names else ()
            else:                                         # a variable that holds a closure: its type carries the layout
                vt = getattr(sc.find(item), "ty", None)
                lay = vt[3] if vt.__class__ is tuple and vt[0] == "fn" and len(vt) > 3 else ()
                names = [item] if lay else []
            if not names:
                continue
            if lay is None and not (written and want is None):
                continue                                  # a captured type is not known yet
            if written:
                if want is None:
                    self.err(line, f"closure captures `{names[0]}`, and only plain functions can be stored here (a tuple field, collection element, Dict value, or channel element of a function type); "
                                   f"to store closures that capture values, write the type with a layout, `(...) -> ... with (Int)`")
                elif lay != want:
                    self.err(line, f"this closure captures {self.layout_text(lay)[5:]}, but the closures stored here capture {self.layout_text(want)[5:]}: every closure stored together has to capture the same kinds of values")
            elif want is None:
                want = lay
            elif lay != want:
                self.err(line, f"this closure captures {self.layout_text(lay)[5:]}, but an earlier one captures {self.layout_text(want)[5:]}: closures stored together have to capture the same kinds of values (or none of them may capture)")

    def check_dict_dupes(self, n, sc):
        """`Dict(1 -> a, 2 - 1 -> b)`: two entries whose constant keys are equal, with no `...spread` between them, so the later one silently
        replaces the earlier one.  A warning, since the program still runs."""
        base = n.fn.base if n.fn.__class__ is GenApp else n.fn
        if base.__class__ is not Name or base.name != "Dict" or "Dict" in self.tuples or "Dict" in self.enums or "Dict" in self.fns:
            return
        seen = {}
        for a in n.args or []:
            if a.mod == "spread":
                seen = {}                  # an entry after a spread may mean to replace one the spread brought in
                continue
            key = NOCONST
            if a.label is not None:
                key = ("String", a.label[1]) if a.label.__class__ is tuple else (("Int", int(a.label)) if str(a.label).isdigit() else ("String", a.label))
            elif a.expr.__class__ is TupleE and len(a.expr.items) == 2:
                v = const_eval(a.expr.items[0][1], {})
                if v is not NOCONST and not isinstance(v, bool):
                    key = ("Int" if isinstance(v, int) else "Float" if isinstance(v, float) else "String", v)
            if key is NOCONST:
                continue
            if key in seen:
                self.diags.append(Diag(getattr(a, "line", 0) or n.line, f"this key ({show_const(key[1])}) is the same as an earlier key in this `Dict(...)`, so it replaces that entry: "
                                       f"the earlier value is never used", "warning"))
            seen[key] = True

    def check_dict_spread(self, n, sc):
        """`Dict(...x)`: only a Dict can be spread into a Dict literal; anything else used to be dropped without a word."""
        base = n.fn.base if n.fn.__class__ is GenApp else n.fn
        if base.__class__ is not Name or base.name != "Dict" or "Dict" in self.tuples or "Dict" in self.enums:
            return
        for a in n.args:
            if a.mod != "spread" or a.expr is None:
                continue
            t = self.ev(a.expr, sc)[0]
            if t is not None and not (t.__class__ is tuple and t[0] == "app" and t[1] == "Dict"):
                self.err(getattr(a, "line", 0) or n.line, f"`Dict(...x)` spreads a `Dict`, but this is a `{tshow(t)}`: only a Dict's entries can go into a Dict literal")

    def delegate_fails(self, f):
        d = f.delegate
        m = self.methods.get((d.path[-1], "set_value")) if d.__class__ is TName and d.path else None
        r = getattr(m, "ret", None)
        return r.__class__ is TName and r.path == ["Result"]

    def fallible_ctor(self, td):
        if any(f.delegate is not None and self.delegate_fails(f) for f in td.fields or []):
            return True
        return any(getattr(p, "set", None).__class__ is tuple and p.set[3] is not None for p in (getattr(td, "props", None) or []))

    def check_fmt(self, n, sc):
        """`fmt(template, args...)` (a `String`) and `try_fmt(template, args...)` (a `Result[String, Error]`).  With a literal
        template the field count and each spec are checked against the arguments at compile time.  `fmt` needs a literal
        template, because it can't fail; `try_fmt` takes any template and reports a bad one at run time."""
        from .core import fmt_parse
        name = n.fn.name
        line = getattr(n, "line", 0) or self.cur_line
        tys = [self.ev(a.expr, sc)[0] for a in n.args]
        first = n.args[0].expr
        literal = first.__class__ is StrLit and all(isinstance(p, str) for p in first.parts or [])
        spread = any(a.mod == "spread" for a in n.args[1:])
        if name == "fmt" and not literal:
            self.err(line, "`fmt` needs a string-literal template so the compiler can check it; "
                           "use `try_fmt(template, ...)` for a template that comes from data (it returns a `Result`)")
        elif name == "fmt" and spread:
            self.err(line, "`fmt` can't check spread arguments at compile time; use `try_fmt(template, ...)`, which returns a `Result`")
        elif literal and not spread:
            try:
                fields = [x for x in fmt_parse("".join(first.parts)) if x.__class__ is tuple]
            except ValueError as e:
                self.err(line, f"bad `{name}` template: {e}")
                fields = None
            if fields is not None:
                if len(fields) != len(n.args) - 1:
                    self.err(line, f"this `{name}` template has {len(fields)} field{'' if len(fields) == 1 else 's'}, "
                                   f"but {len(n.args) - 1} argument{'' if len(n.args) == 2 else 's'} {'is' if len(n.args) == 2 else 'are'} given")
                else:
                    for (_, spec), t in zip(fields, tys[1:]):
                        mt = re.search(r"([dxXobfeE%n])$", spec or "")
                        if mt and t in ("String", "Bool", "Char"):
                            self.err(line, f"the format type `{mt.group(1)}` needs a number, but this is a `{t}`")
        if name == "fmt":
            return "String", None
        return ("app", "Result", ("String", ("named", "Error"))), set()

    def type_node_text(self, t):
        if t.__class__ is not TName:
            return "…"
        gs = [x for grp in t.groups or [] for x in (grp if isinstance(grp, (list, tuple)) else [grp])]
        return ".".join(t.path) + (f"[{', '.join(self.type_node_text(x) for x in gs)}]" if gs else "")

    def check_read_target(self, n, sc):
        """`read[T](text)` needs `T` to be a `Read` type: a scalar, or a tuple that says `deriving read` (or has its own impl)."""
        g = n.fn
        if g.__class__ is not GenApp or g.base.__class__ is not Name or g.base.name != "read" or "read" in self.fns \
                or sc.find("read") is not None or not g.groups or not g.groups[0]:
            return
        t = g.groups[0][0]
        if t.__class__ is not TName or len(t.path) != 1 or t.groups:
            return
        name = t.path[0]
        if name in self.tuples or name in self.enums:
            if self.implements(("named", name), "Read") is False:
                self.err(n.line, f"`{name}` doesn't implement `Read`, which `read` requires: add `deriving read` to `{name}`")

    def check_union_member(self, ut, st, line):
        """`x IS = true` where `IS` is `Int | String`: a plain value that is none of the union's members."""
        members = self.union_members(ut) if ut is not None else None
        if not members or st.__class__ is not str or not (st in INTS or st in ("Float", "Decimal", "String", "Bool", "Char", "Unit")):
            return
        ms = {m.replace(" ", "") for m in members}
        ok = st in ms or (st in INTS and ms & (INTS | {"Int"})) or (st == "Float" and "Double" in ms)
        if not ok:
            self.err(line, f"`{tshow(st)}` is not a member of `{self.type_node_text(ut)}` ({' | '.join(members)})")

    def union_member_tag(self, ut, st):
        """The written member of union type `ut` that the static type `st` is, when the union has members with type
        arguments (`List[Int] | List[String]`): the member to tag a list with, else None."""
        members = self.union_members(ut) if ut is not None else None
        if not members or not any("[" in m for m in members) or st is None:
            return None
        key = tshow(st).replace(" ", "")
        for m in members:
            if m.replace(" ", "") == key:
                return m
        return None

    def generic_members(self):
        """The written members with type arguments (`List[Int]`) of every union type, by their text without spaces."""
        if getattr(self, "_gm_n", -1) != len(self.aliases):
            self._gm = {}
            for a in self.aliases.values():
                if a.kind == "union" and not a.tparams and a.type.__class__ is TUnion:
                    for m in a.type.members:
                        if m.__class__ is TName and m.groups:
                            self._gm[self.type_node_text(m).replace(" ", "")] = self.type_node_text(m)
            self._gm_n = len(self.aliases)
        return self._gm

    def tag_creation(self, n, st):
        """A call whose static type is a member of some union (`List[String]` in `List[Int] | List[String]`) tags the list it makes
        with that member, wherever the list goes afterwards: a field, a channel, a collection (see `tag_union_args`)."""
        gm = self.generic_members()
        if gm and not self.has_unsettled(st):
            m = gm.get(tshow(st).replace(" ", ""))
            if m is not None:
                UTAGS[id(n)] = (n, m)

    def tag_declared(self, e, tn, depth=0):
        """Expression `e` goes where the written type `tn` is expected, and `tn` is itself a member of some union
        (`xs: List[String] = List()`): tag the list with it, as `tag_creation` does for a call of known type.  A list
        written out (`List(List(), List())` for `List[List[String]]`) passes the element type down to its elements."""
        if e is None or tn.__class__ is not TName or not tn.groups or e.__class__ is Lambda or depth > 4:
            return
        gm = self.generic_members()
        m = gm.get(self.type_node_text(tn).replace(" ", "")) if gm else None
        if m is not None:
            UTAGS.setdefault(id(e), (e, m))
        if gm and e.__class__ is Call and e.fn.__class__ is Name and e.fn.name in ("List", "Array") and tn.path[-1] == e.fn.name \
                and tn.groups[0]:
            for a in e.args or []:
                if a.expr is not None and not getattr(a, "label", None) and not getattr(a, "mod", None):
                    self.tag_declared(a.expr, tn.groups[0][0], depth + 1)

    def tag_value(self, e, ut, st):
        """Mark expression `e` (static type `st`) to be tagged with its member of union type `ut`, when it has one to name."""
        if e is None or ut is None:
            return
        m = self.union_member_tag(ut, st)
        if m is not None:
            UTAGS[id(e)] = (e, m)

    def tail_nodes(self, x, out):
        """The expressions whose value a body produces: the last statement of a block, through `if` and `when` branches."""
        c = x.__class__
        if c is ExprStmt:
            self.tail_nodes(x.e, out)
        elif c is Block:
            if x.stmts:
                self.tail_nodes(x.stmts[-1], out)
        elif c is IfE:
            for _cond, body in x.branches:
                self.tail_nodes(body, out)
            if x.else_ is not None:
                self.tail_nodes(x.else_, out)
        elif c is WhenE:
            for a in x.arms:
                self.tail_nodes(a.body, out)
        elif x is not None:
            out.append(x)

    def tag_tails(self, fd):
        """The values a function with a union return type gives back are tagged with their member (see `tag_union_args`)."""
        if fd.ret is not None and fd.body is not None and not self.union_members(fd.ret):
            out = []
            self.tail_nodes(fd.body, out)
            for e in out:
                self.tag_declared(e, fd.ret)
        if fd.ret is None or fd.body is None or not self.union_members(fd.ret) \
                or not any("[" in m for m in self.union_members(fd.ret)):
            return
        out = []
        self.tail_nodes(fd.body, out)
        for e in out:
            if e.__class__ is not Name:
                self.tag_value(e, fd.ret, self.node_ty.get(id(e)))

    def tag_ctor_args(self, elem, call):
        """`List[Data](a, b)` or `xs: List[Data] = List(a, b)`: each element is tagged with its member of the union `elem`."""
        if call.__class__ is not Call or not self.union_members(elem):
            return
        for a in call.args or []:
            if a.expr is not None and not getattr(a, "label", None) and not getattr(a, "mod", None):
                self.tag_value(a.expr, elem, self.node_ty.get(id(a.expr)))

    def tag_lambda(self, lam, fty):
        """A lambda given where a function type with a union result is expected: the values its body gives back are tagged
        with their member, as a named function's are (see `tag_tails`)."""
        if lam.__class__ is not Lambda or fty.__class__ is not TFn or fty.ret is None or lam.body is None:
            return
        ms = self.union_members(fty.ret)
        if not ms or not any("[" in m for m in ms):
            return
        out = []
        self.tail_nodes(lam.body, out)
        for e in out:
            if e.__class__ is not Name:
                self.tag_value(e, fty.ret, self.node_ty.get(id(e)))

    def ty_node(self, t):
        """A written type node for an internal type, for the types a resource argument can have."""
        if isinstance(t, str):
            return TName([t], [])
        if t.__class__ is tuple and len(t) == 3 and t[0] == "app":
            return TName([t[1]], [[self.ty_node(x) for x in t[2]]])
        if t.__class__ is tuple and len(t) == 2 and t[0] == "named":
            return TName([t[1]], [])
        return None

    def check_resource_copy(self, fd, n, args, ats):
        """A generic function called with a resource for a type parameter is checked as written for that type, as it will be
        compiled: `dup(move tx)` for `fn dup[A](x: A) (A, A)` is a copy of a resource, which the one-owner rule rejects."""
        if getattr(self, "in_spec", False) or fd.body is None or not fd.tparams:
            return
        bound = {}
        for q, (t, _c) in zip([q for q in fd.params or [] if getattr(q, "name", None) != "self"], ats):
            if t is None or q.type.__class__ is not TName:
                continue
            tp = self.bare_tparam(fd, q.type)
            if tp is not None:
                bound.setdefault(tp.name, t)
            elif q.type.groups and q.type.path[-1] in {x.name for x in fd.tparams} and t.__class__ is tuple and len(t) == 3 and t[0] == "app":
                bound.setdefault(q.type.path[-1], ("head", t[1]))              # `F[A]` against `Box[...]`: F is Box
                for g, x in zip([g for grp in q.type.groups for g in grp], t[2]):
                    if g.__class__ is TName and len(g.path) == 1 and not g.groups and g.path[0] in {x2.name for x2 in fd.tparams}:
                        bound.setdefault(g.path[0], x)
        def is_res(t):
            if t.__class__ is tuple and t and t[0] == "head":
                return False
            return self.holds_resource(("app", "Box", (t,))) if False else (
                (isinstance(t, str) and (t in RES_TYPES or t in self.handle_types or t in self.res_tuples))
                or (t.__class__ is tuple and len(t) == 3 and t[0] == "app" and (t[1] in RES_TYPES or t[1] in self.handle_types or self.holds_resource(t)))
                or (t.__class__ is tuple and len(t) == 2 and t[0] == "named" and t[1] in self.res_tuples))
        if not any(is_res(t) for t in bound.values()):
            return
        import copy
        names = {}
        for k, t in bound.items():
            nd = TName([t[1]], []) if t.__class__ is tuple and t and t[0] == "head" else self.ty_node(t)
            if nd is None:
                return
            names[k] = nd

        def sub(x):
            if x.__class__ is TName and x.path and x.path[0] in names and len(x.path) == 1:
                r = names[x.path[0]]
                if x.groups:
                    return TName(list(r.path), [[sub(g) for g in grp] for grp in x.groups], line=x.line) if not r.groups else r
                return r
            if isinstance(x, list):
                return [sub(y) for y in x]
            if isinstance(x, tuple):
                return tuple(sub(y) for y in x)
            if hasattr(x, "_fields"):
                for f in x._fields:
                    v = getattr(x, f, None)
                    if v is not None and not isinstance(v, (str, int, float, bool)):
                        setattr(x, f, sub(v))
            return x
        key = (id(fd), tuple(sorted((k, repr(v)) for k, v in bound.items())))
        seen = self.__dict__.setdefault("spec_seen", {})
        if key in seen:
            msg = seen[key]
        else:
            fd2 = copy.deepcopy(fd)
            fd2.tparams = [t for t in fd.tparams if t.name not in names]
            sub(fd2.params)
            sub(fd2.ret)
            sub(fd2.body)
            before = {(d.line, d.msg) for d in self.diags}
            mark = len(self.diags)
            self.in_spec = True
            try:
                self.e_FnDecl(fd2, Sc(self.top))
            finally:
                self.in_spec = False
            new = [d for d in self.diags[mark:] if (d.line, d.msg) not in before and d.kind == "error"]
            del self.diags[mark:]
            msg = new[0].msg if new else None
            seen[key] = msg
        if msg:
            shown = ", ".join(f"`{k}` = `{tshow(v) if not (v.__class__ is tuple and v and v[0] == 'head') else v[1]}`" for k, v in bound.items() if is_res(v))
            self.err(n.line, f"`{fd.name}` is checked for {shown}, and a resource has one owner: {msg}")

    def tag_union_args(self, fd, args, ats):
        """A list passed where a union is expected is tagged with the member its static type names, so an empty list is still
        told apart from another member at run time (the interpreter keeps no other type on a value)."""
        params = [q for q in fd.params or [] if getattr(q, "name", None) != "self"]
        for q, a, (t, _c) in zip(params, args, ats):
            if getattr(a, "label", None) or getattr(a, "mod", None) or a.expr is None:
                continue
            m = self.union_member_tag(q.type, t)
            if m is not None:
                UTAGS[id(a.expr)] = (a.expr, m)
            self.tag_declared(a.expr, q.type)
            self.tag_lambda(a.expr, q.type)

    def norm_peer(self, t):
        """`Peer[X]` inside a type, worked out wherever X is known."""
        if t.__class__ is tuple:
            t = tuple(self.norm_peer(x) if x.__class__ in (tuple, list) else x for x in t)
            if len(t) == 3 and t[0] == "app" and str(t[1]).rsplit(".", 1)[-1] == "Peer" and len(t[2]) == 1 \
                    and t[2][0].__class__ is tuple and t[2][0][0] == "app":
                return self.dual_ty(t[2][0])
            return t
        if t.__class__ is list:
            return [self.norm_peer(x) for x in t]
        return t

    def explicit_targs_result(self, n, sc):
        """The result type of `f[A, B](...)` / `pkg.f[A](...)` for a declared generic function: its result type with the written type
        arguments put in.  None when the function is not a single plain declaration or an argument is not a plain type."""
        g = n.fn
        base = g.base
        if base.__class__ is Name and sc.find(base.name) is None:
            key = base.name
        elif base.__class__ is Field and base.obj.__class__ is Name and sc.find(base.obj.name) is None:
            key = f"{base.obj.name}.{base.name}"
            if key not in self.pkg_calls:
                return None
        else:
            return None
        fds = self.fns.get(key)
        if not fds or len(fds) != 1 or not g.groups or len(g.groups) != 1:
            return None
        fd = fds[0]
        if fd.tparams and len(g.groups[0]) > len(fd.tparams) and not any(getattr(tp, "holes", None) for tp in fd.tparams):
            self.err(n.line, f"`{fd.name}` takes {len(fd.tparams)} type argument{'s' if len(fd.tparams) != 1 else ''}, but {len(g.groups[0])} are written")
            return None
        if fd.ret is None or len(fd.tparams or []) != len(g.groups[0]) or any(getattr(tp, "holes", None) for tp in fd.tparams):
            return None
        binds = {}
        for tp, ta in zip(fd.tparams, g.groups[0]):
            nm = self.union_name_of(ta)
            if nm is not None and tp.name in self.has_wants(fd):
                self.check_has(fd, nm, n.line)
        for tp, ta in zip(fd.tparams, g.groups[0]):
            if ta.__class__ is THole:
                return None
            t = self.ty_of_type(ta)
            if t is None:
                return None
            binds[tp.name] = t
        ret = self.ty_of_type(fd.ret, 0, set(binds))
        self.check_explicit_args(n, fd, binds, sc)
        if ret is None:
            return None
        return self.norm_peer(self.holes(ret, binds)), None

    def check_explicit_args(self, n, fd, binds, sc):
        """`id[Int]("a")`: with the type arguments written, each argument must fit its parameter type with them put in."""
        params = [q for q in fd.params or [] if getattr(q, "name", None) != "self"]
        for prm, a in zip(params, n.args or []):
            if not hasattr(a, "expr") or a.expr is None or getattr(a, "label", None) or prm.type is None:
                continue
            pt = self.ty_of_type(prm.type, 0, set(binds))
            at, ac = self.quiet(a.expr, sc)
            if pt is None or at is None:
                continue
            pt = self.holes(pt, binds)
            if pt.__class__ is tuple and pt and pt[0] in ("param", "pvar", "appv"):
                continue
            self.compat(pt, at, ac, n.line)

    def check_poly_rec(self, n, sc):
        """Polymorphic recursion: a generic function that calls itself with a type argument that is not its own parameter
        (`nest[Pair, Pair[A]](...)` inside `nest[F[_], A]`). One copy is made per type, so the copies would never end."""
        fd, g = getattr(self, "cur_fn", None), n.fn
        if fd is None or not fd.tparams or g.__class__ is not GenApp or g.base.__class__ is not Name or g.base.name != fd.name \
                or sc.find(fd.name) is not None and sc.find(fd.name).kind is not None:
            return
        names = [t.name for t in fd.tparams]
        for i, t in enumerate((g.groups or [[]])[0]):
            same = t.__class__ is TName and len(t.path) == 1 and not t.groups and i < len(names) and t.path[0] == names[i]
            if not same and self.mentions_type(t, names):
                shown = self.type_node_text(t)
                self.err(n.line, f"`{fd.name}` calls itself with a different type each time (`{shown}` for `{names[i] if i < len(names) else '?'}`): "
                                 "a copy is compiled for each type, so this could never finish. Use a recursive data type instead")
                return

    def _e_Call(self, n, sc, extra=0):
        if extra:
            self.piped_ty_of[id(n)] = self.pipe_ty          # the piped argument's type, kept for an overloaded name (call_known)
        if n.fn.__class__ is Name and n.fn.name in ("fmt", "try_fmt") and n.fn.name not in self.fns and sc.find(n.fn.name) is None and n.args:
            return self.check_fmt(n, sc)
        self.check_poly_rec(n, sc)
        g0 = n.fn
        if g0.__class__ is GenApp and g0.base.__class__ is Name and g0.base.name in ("List", "Array") and g0.groups and g0.groups[0] \
                and g0.base.name not in self.fns:
            pass
        self.check_read_target(n, sc)
        n = self.pkg_redirect(n, sc)
        pipe0 = self.pipe_ty
        self.cur_sc = sc
        r = self._e_Call0(n, sc, extra)
        if g0.__class__ is GenApp and g0.base.__class__ is Name and g0.base.name in ("List", "Array") and g0.groups and g0.groups[0] \
                and g0.base.name not in self.fns:
            self.tag_ctor_args(g0.groups[0][0], n)         # `List[Data](a, b)`
        f = n.fn
        if f.__class__ is GenApp and (r is None or r[0] is None):
            r = self.explicit_targs_result(n, sc) or r         # `connect[Client]()`: the result follows from the written type arguments
        if f.__class__ is Name and f.name in self.tuples and f.name not in self.fns and sc.find(f.name) is None \
                and self.fallible_ctor(self.tuples[f.name]) and r is not None and r[0] is not None:
            r = (("app", "Result", (r[0], ("named", "Error"))), r[1])          # a setter that can fail makes construction fallible
        if f.__class__ is Name and f.name in ("replace", "modify") and f.name not in self.fns and sc.find(f.name) is None \
                and len(n.args or []) == 3 and not extra:
            self.check_path_update(n, f.name, sc)
        if f.__class__ is Name and f.name == "on_change" and f.name not in self.fns and sc.find(f.name) is None \
                and len(n.args or []) == 3 and not extra:
            self.check_observer(n)
        if f.__class__ is Name and f.name == "on_change" and f.name not in self.fns and sc.find(f.name) is None \
                and len(n.args or []) == 2 and not extra:
            self.check_observer_whole(n)
        if f.__class__ is Name and f.name in ("print", "println", "eprint", "eprintln") \
                and f.name not in self.fns and sc.find(f.name) is None:
            if len(n.args or []) == 1 and not extra:
                at = self.node_ty.get(id(n.args[0].expr))
            elif not n.args and extra:
                at = pipe0
            else:
                at = None
            if at.__class__ is tuple and at[0] == "app" and at[1] == "Stream":
                self.err(n.line, "a Stream has no text form: `collect()` it first")
            elif at is not None:
                self.check_showable(at, n.line)
            if len(n.args or []) == 1 and not extra and n.args[0].expr.__class__ in (Binary, Unary):
                cv = self.const_int(n.args[0].expr)          # printing a constant: it is an `Int`
                if cv is not None and not -2**63 <= cv <= 2**63 - 1 and -2**63 <= cv <= 2**64 - 1:
                    self.err(n.line, f"the constant {cv} does not fit `Int`")
        if f.__class__ is Name and f.name in ("Set", "Dict") and not n.args and n.trailing is None and (r is None or r[0] is None) \
                and f.name not in self.fns and f.name not in self.tuples and f.name not in self.enums and f.name not in self.aliases \
                and sc.find(f.name) is None and not extra:
            r = (("app", f.name, (None,) * (1 if f.name == "Set" else 2)), None)         # an empty collection: its kind is known, its elements are not yet
        if f.__class__ is GenApp and f.base.__class__ is Name and f.base.name in ("Dict", "List", "Set", "Array") and (r is None or r[0] is None) \
                and f.groups and f.groups[0] and f.base.name not in self.fns and f.base.name not in self.tuples and f.base.name not in self.enums \
                and f.base.name not in self.aliases and sc.find(f.base.name) is None and not extra \
                and len(f.groups[0]) == (2 if f.base.name == "Dict" else 1) and not any(g.__class__ is THole for g in f.groups[0]):
            decl = tuple(self.ty_of_type(g) for g in f.groups[0])             # `Dict[String, Int][10](...)`: the written types are the type
            if None not in decl:
                r = (("app", f.base.name, decl), None)
        if f.__class__ is Name and f.name in self.BOUND_FNS and f.name not in self.fns and sc.find(f.name) is None:
            self.check_value_bound(n, f, sc, pipe0)
        if f.__class__ is Name and f.name in ("Set", "put") and f.name not in self.fns and f.name not in self.tuples and sc.find(f.name) is None and n.args:
            keyargs, what = (n.args, "a Set element") if f.name == "Set" else ([], "")
            if f.name == "put" and len(n.args) >= 2:
                ct = self.quick_ty(getattr(n.args[0], "expr", None), sc)
                head = ct[1] if ct.__class__ is tuple and ct[0] == "app" else None
                a0 = getattr(n.args[0], "expr", None)
                if head is None and a0.__class__ is Name and sc.find(a0.name) is not None:
                    head = sc.find(a0.name).kind
                if head is None and len(n.args) == 3:
                    head = "Dict"
                if head == "Set" or (head is None and len(n.args) == 2 and ct is None and False):
                    keyargs, what = n.args[1:2], "a Set element"
                elif head == "Dict":
                    keyargs, what = n.args[1:2], "a Dict key"
            for a in keyargs:
                et = self.quick_ty(getattr(a, "expr", None), sc)
                if et.__class__ is tuple and et[0] == "named" and (et[1] in self.tuples or et[1] in self.enums):
                    self.need_hash(et[1], n.line, what)
                    break
        if f.__class__ is Name and f.name == "close" and len(n.args or []) == 1 and n.args[0].expr.__class__ is Name \
                and n.args[0].expr.name in ("stdin", "stdout", "stderr") and sc.find(n.args[0].expr.name) is None and "close" not in self.fns:
            self.err(n.line, f"`{n.args[0].expr.name}` belongs to the runtime and cannot be closed")
        if f.__class__ is Name and f.name == "Error" and (r is None or r[0] is None) \
                and not any(f.name in d for d in (self.fns, self.tuples, self.aliases, self.enums)) and sc.find("Error") is None:
            return ("named", "Error"), None            # `Error(code, message)` is an Error
        if (r is None or r[0] is None) and f.__class__ is Field and f.name in self.fns and n.trailing is None and not extra \
                and not any(getattr(a, "label", None) or getattr(a, "mod", None) for a in n.args or []) \
                and not any(k[1] == f.name for k in self.methods) and f.name not in self.tuples and f.name not in self.cases:
            ft = self.fn_value_type(f.name)
            rt = self.quiet(f.obj, sc)[0] if f.obj.__class__ is not Name or sc.find(f.obj.name) is not None else None
            if ft is not None and rt is not None and len(ft[1]) == len(n.args or []) + 1 and ft[1][0] is not None \
                    and (rt.__class__ is str or rt[0] in ("app", "tup")):
                if len(ft[1]) == 1 and not self.has_unsettled(ft[1][0]) and not self.has_unsettled(rt):
                    self.compat(ft[1][0], self.base(rt), None, n.line)       # `5.size()` where `size` takes a String
                return ft[2], None                         # `s.size()` is `size(s)`: the result of a plain declared function
        if f.__class__ is Name and not extra:
            fv = sc.find(f.name)
            if fv is not None and fv.ty is not None and (fv.ty in INTS or fv.ty in ("String", "Bool", "Float", "Char", "Decimal")) \
                    and not (fv.ty == "String" and n.args):
                self.err(n.line, f"`{f.name}` is {tshow(fv.ty)}, not a function")
            elif fv is not None and fv.ty.__class__ is tuple and fv.ty[0] == "app" and fv.ty[1] in ("Result", "Atom", "ChanR", "ChanW", "FutureR", "FutureW") \
                    and fv.ty[1] not in self.tuples and fv.ty[1] not in self.enums and fv.ty[1] not in self.aliases:
                self.err(n.line, f"`{f.name}` is a `{tshow(fv.ty)}`, not a function" + ("; take the value out of the Result first" if fv.ty[1] == "Result" else ""))
            elif fv is not None and fv.ty.__class__ is tuple and (fv.ty[0] == "tup" or (fv.ty[0] == "named" and fv.ty[1] in self.tuples)) \
                    and (len(n.args or []) != 1 or (hasattr(n.args[0], "expr") and n.args[0].expr.__class__ is StrLit)) and n.trailing is None:
                self.err(n.line, f"`{f.name}` is a tuple: it is read with one position or field name, as in `{f.name}(0)` or `{f.name}(field)`, not with "
                         + ("a String" if n.args else "no argument"))
        if f.__class__ is Field and not extra and f.name not in self.fns and f.name not in self.prelude \
                and not any(k[1] == f.name for k in self.methods):
            if f.obj.__class__ is Name:
                ov = sc.find(f.obj.name)
                ot = ov.ty if ov is not None else None
            else:
                ot = self.quiet(f.obj, sc)[0]                  # `P(x: 1).x(2)`, `mk().x(2)`: the value's type, when it is known
            if ot.__class__ is tuple and ot[0] == "named" and ot[1] in self.tuples and not self.tuples[ot[1]].tparams:
                fld = next((x for x in self.tuples[ot[1]].fields or [] if x.name == f.name), None)
                fty = self.ty_of_type(fld.type) if fld is not None and fld.type is not None else None
                if fty is not None and (fty in INTS or fty in ("String", "Bool", "Float", "Char", "Decimal")):
                    self.err(n.line, (f"`{f.obj.name}.{f.name}` is {tshow(fty)}, not a function" if f.obj.__class__ is Name else f"the field `{f.name}` is {tshow(fty)}, not a function"))
        if (r is None or r[0] is None) and n.trailing is None and not n.args and not extra and f.__class__ is Name:
            ft0 = self.quiet(f, sc)[0]
            if ft0 == "String" or (ft0.__class__ is tuple and ft0[0] == "app" and ft0[1] in ("List", "Array", "Ring", "Dict", "Set")):
                self.err(n.line, f"`{f.name}` is a `{tshow(ft0)}`, which is indexed with exactly one value, but none given")
        if (r is None or r[0] is None) and n.trailing is None and n.args and not extra:
            it = self.index_type(f, n.args, sc, n)
            if it is not None:
                return it, None                        # `xs(0)` is an element of the List, Array, or Ring `xs`
        if r is None or r[0] is None:
            self.check_enum_call(f, n, sc)
            et = self.enum_case_type(f, sc, n)
            if et is not None:
                return et, None                        # `Shape.Circle(1)` and `Circle(1)` are a Shape
        return r

    def resolve_case(self, f, sc):
        """(enum declaration, case) when `f` names an enum case (`Shape.Circle` or an unambiguous `Circle`), else (None, None)."""
        if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name in self.enums and sc.find(f.obj.name) is None \
                and f.obj.name not in self.fns and f.obj.name not in self.tuples and f.obj.name not in self.aliases:
            ed = self.enums[f.obj.name]
            return ed, next((c for c in ed.cases if c.name == f.name), None)
        if f.__class__ is Name and sc.find(f.name) is None and f.name not in self.fns and f.name not in self.tuples \
                and f.name in self.cases and len(self.cases[f.name]) == 1:
            ed = self.enums[self.cases[f.name][0]]
            return ed, next((c for c in ed.cases if c.name == f.name), None)
        return None, None

    def gadt_lambda_hints(self, n, sc):
        """`Packed(Num(1), (b) -> ...)`: a lambda whose parameters are not written gets the function type its field gives once the case's
        variables are bound from the other payloads (`A` is `Int` here, so `b` is an `Int`)."""
        lams = [a for a in n.args or [] if hasattr(a, "expr") and a.expr.__class__ is Lambda and any(q.type is None for q in a.expr.params or [])]
        if not lams or n.trailing is not None:
            return
        ed, cs = self.resolve_case(n.fn, sc)
        if cs is None or not getattr(ed, "tparams", None) or (getattr(cs, "ret", None) is None and not self.case_vars(ed, cs)):
            return
        vs, flds, fts, rt = self.case_scheme(ed, cs)
        binds = {}
        for i, a in enumerate(n.args or []):
            if not hasattr(a, "expr") or getattr(a, "label", None) or i >= len(fts) or fts[i] is None or a.expr.__class__ is Lambda:
                continue
            at = self.quiet(a.expr, sc)[0]
            if at is not None:
                tys.unify(fts[i], at, binds)
        for i, a in enumerate(n.args or []):
            if a in lams and not getattr(a, "label", None) and i < len(fts) and fts[i] is not None:
                ex = self.holes(fts[i], binds)
                if ex.__class__ is tuple and ex[0] == "fn" and all(x is not None and not self.has_unsettled(x) for x in ex[1]):
                    self.lam_hint[id(a.expr)] = ex

    def has_member(self, tn, name):
        """Does the type `tn` have a method `name` (its own, or from an impl)?  A type with impls we cannot list is given the benefit of the doubt."""
        if (tn, name) in self.methods:
            return True
        if name in self.load_sigs():
            return True                      # `Option.map`: a prelude function written through the type
        if name in ("pure", "ap", "fmap", "flat_map", "empty", "zero", "one") or any(k[1] == name for k in self.methods):
            return True                      # interface members such as `Option.pure`
        if tn in ("Option", "Result", "Ordering"):           # prelude enums: their members are the cases and the listed functions
            return False
        return bool(self.impls.get(tn))

    def check_enum_call(self, f, n, sc):
        """`Shape.Tri(1)` when Shape has no such case, and a payload of the wrong type or the wrong count."""
        cs = ed = None
        if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name in self.enums and sc.find(f.obj.name) is None \
                and f.obj.name not in self.fns and f.obj.name not in self.tuples and f.obj.name not in self.aliases:
            ed = self.enums[f.obj.name]
            cs = next((c for c in ed.cases if c.name == f.name), None)
            if cs is None:
                if not self.has_member(ed.name, f.name) and f.name not in self.fns \
                        and f.name not in ("values", "value_of", "from_index"):
                    self.err(n.line, f"`{ed.name}` has no case `{f.name}`; its cases are " + ", ".join(f"`{c.name}`" for c in ed.cases))
                return
        elif f.__class__ is Name and sc.find(f.name) is None and f.name not in self.fns and f.name not in self.tuples \
                and f.name in self.cases and len(self.cases[f.name]) == 1:
            ed = self.enums[self.cases[f.name][0]]
            cs = next((c for c in ed.cases if c.name == f.name), None)
        if cs is not None and getattr(ed, "tparams", None) and (getattr(cs, "ret", None) is not None or self.case_vars(ed, cs)) and n.trailing is None:
            self.check_gadt_args(ed, cs, n, sc)
            return
        if cs is not None and getattr(ed, "tparams", None) and n.trailing is None and getattr(cs, "ret", None) is None:
            nf, ng = len(cs.fields or []), len(n.args or [])          # a generic enum's payload types are not checked here, but its count is
            if ng != nf and all(hasattr(a, "expr") and not a.label for a in (n.args or [])) and not any(getattr(a, "mod", None) for a in (n.args or [])):
                self.err(n.line, f"`{cs.name}` has {nf} field{'s' if nf != 1 else ''}, but {ng} value{'s' if ng != 1 else ''} {'is' if ng == 1 else 'are'} given")
            return
        if cs is None or getattr(ed, "tparams", None) or n.trailing is not None:
            return
        args = n.args or []
        if not all(hasattr(a, "expr") for a in args):
            return
        ats = [self.quiet(a.expr, sc) for a in args]
        shim = type("CaseShim", (), {"name": cs.name, "fields": cs.fields or [], "spread": None})()
        self.check_tuple_args(shim, args, ats, n.line)

    def case_vars(self, ed, cs):
        """The type variables a case introduces itself: one-letter names in its fields or result type that are not the enum's own
        parameters (`A` and `B` in `Pair(a Value[A], b Value[B]) Value[(A, B)]`)."""
        names = {tp.name for tp in ed.tparams}
        known = self.known_type_names() | set(self.aliases)
        src = [f.type for f in cs.fields or [] if getattr(f, "type", None) is not None] + [getattr(cs, "ret", None)]
        own = {t.name for t in (getattr(cs, "tparams", None) or [])}
        extra = sorted({x for x in self.walk_names(src) if re.fullmatch(r"[A-Z][0-9]?", x) and x not in names and x not in known and x not in own})
        if extra and id(cs) not in self._case_var_reported:
            self._case_var_reported.add(id(cs))
            lst = ", ".join(extra)
            self.err(getattr(cs, "line", 0) or self.cur_line, f"unknown type `{extra[0]}` in case `{cs.name}`: declare a case's own type variables in brackets after its name, as in `{cs.name}[{lst}](...)`")
        return own

    def case_scheme(self, ed, cs):
        """(variables, field types, result type) of a case, with the enum's parameters and the case's own variables as ("param", n)."""
        vs = self.case_vars(ed, cs)
        keep = {tp.name for tp in ed.tparams} | vs
        flds = [x for x in cs.fields or [] if getattr(x, "name", None) not in (None, "...")]
        fts = [self.ty_of_type(x.type, 0, keep) for x in flds]
        if getattr(cs, "ret", None) is not None:
            rt = self.ty_of_type(cs.ret, 0, keep)
        else:
            rt = ("app", ed.name, tuple(("param", tp.name) for tp in ed.tparams))
        return vs, flds, fts, rt

    @staticmethod
    def holes(t, binds):
        """`t` with its parameters replaced by what `binds` holds, and by an unknown (None) where nothing is bound."""
        if t.__class__ is tuple:
            if len(t) == 2 and t[0] == "param":
                return binds.get(t[1])
            return tuple(Checker.holes(x, binds) if x.__class__ in (tuple, list) else x for x in t)
        if t.__class__ is list:
            return [Checker.holes(x, binds) for x in t]
        return t

    def case_env(self, ed, cs, targs):
        """Bindings for a pattern on a case of a value of type `ed[targs]`: what the result type fixes, and a fresh rigid type for
        every case variable it leaves open (`A'`, known only inside the arm)."""
        vs, flds, fts, rt = self.case_scheme(ed, cs)
        binds = {}
        if targs is not None and rt.__class__ is tuple and len(rt[2]) == len(targs):
            tys.unify(rt, ("app", ed.name, tuple(targs)), binds)
        for v in vs:
            binds.setdefault(v, ("rigid", v + "'"))
        return binds

    def gadt_call(self, ed, cs, n, sc, report=True):
        """The type of a call of a case that has a result type or variables of its own: each payload is checked against its field
        (`Add(Num(1), Flag(true))` is an error) and the case's variables are bound from the payloads, so `Pair(Num(1), Flag(true))`
        is a `Value[(Int, Bool)]`.  A variable no payload fixes is left unknown."""
        vs, flds, fts, rt = self.case_scheme(ed, cs)
        binds = {}
        for i, a in enumerate(n.args or []):
            if not hasattr(a, "expr") or getattr(a, "label", None) or i >= len(fts) or fts[i] is None:
                continue
            lam = a.expr.__class__ is Lambda
            if lam:
                ps = a.expr.params or []
                if not ps or any(q.type is None for q in ps):
                    continue                  # an untyped lambda takes its parameter types from the case (gadt_lambda_hints)
                at, ac = ("fn", tuple(self.ty_of_type(q.type) for q in ps), None), None
            else:
                at, ac = self.quiet(a.expr, sc)
            if at is None:
                continue
            exp = self.holes(fts[i], binds)
            before = len(self.diags)
            if report and not self.has_unsettled(at):
                self.compat(exp, at, ac, getattr(a.expr, "line", 0) or n.line)
            clash = tys.unify(fts[i], at, binds)
            if clash and report and len(self.diags) == before:
                if lam:
                    self.err(getattr(a.expr, "line", 0) or n.line, f"mismatched types: expected `{tshow(self.holes(fts[i], binds))}`, found a function taking `{tshow(clash[1])}`")
                else:
                    self.err(getattr(a.expr, "line", 0) or n.line, f"mismatched types: expected `{tshow(clash[0])}`, found `{tshow(clash[1])}`")
        if report:
            for tp in getattr(cs, "tparams", None) or []:
                t = binds.get(tp.name)
                for b in tp.bounds or []:
                    if t is not None and not self.has_unsettled(t) and self.implements(self.base(t), _tn(b)) is False:
                        self.err(n.line, f"`{tshow(t)}` doesn't implement `{_tn(b)}`, which `{cs.name}` requires of `{tp.name}`")
        return self.holes(rt, binds)

    def check_gadt_args(self, ed, cs, n, sc):
        self.gadt_call(ed, cs, n, sc)

    @staticmethod
    def walk_names(t):
        """Every name in a written type, wherever it sits (type arguments, function types, tuple types)."""
        out = []
        stack = [t]
        while stack:
            x = stack.pop()
            if x is None or x.__class__ is str:
                continue
            if x.__class__ is TName:
                out.extend(x.path)
                stack.extend(x.groups or [])
            elif isinstance(x, (list, tuple)):
                stack.extend(x)
            elif hasattr(x, "_fields"):
                stack.extend(getattr(x, f, None) for f in x._fields)
        return out

    def _unused_enum(self):
        return None

    @staticmethod
    def pure_path(e):
        """A name, or fields of fields of a name: evaluating it again has no effect."""
        while e.__class__ is Field:
            e = e.obj
        return e.__class__ is Name

    def index_type(self, f, args, sc, call=None):
        """The type of `xs(i)` (or a slice, a Dict lookup, a Set test) when the indexed value's type is known; else None."""
        if any(not hasattr(a, "expr") or getattr(a, "label", None) or getattr(a, "mod", None) for a in args):
            return None
        arg = args[0]
        if f.__class__ is StrLit and all(isinstance(q, str) for q in f.parts) and args[0].expr.__class__ is RangeE:
            bs = "".join(f.parts).encode("utf-8")                  # a cut in a literal must fall between characters too
            for b_ in (args[0].expr.lo, args[0].expr.hi):
                if b_.__class__ is IntLit and 0 < b_.v < len(bs) and (bs[b_.v] & 0xC0) == 0x80:
                    self.err(getattr(b_, "line", 0) or self.cur_line, f"the cut at byte {b_.v} falls inside a multi-byte character of this text")
        if f.__class__ is Name:
            v = sc.find(f.name)
            ct = v.ty if v is not None else None
            ex0 = args[0].expr
            cs = self.consts.get(f.name) if v is None or f.name in self.consts else None
            if isinstance(cs, str) and ex0.__class__ is RangeE:
                bs = cs.encode("utf-8")                    # a constant cut must fall between characters
                for b_ in (ex0.lo, ex0.hi):
                    if b_.__class__ is IntLit and 0 < b_.v < len(bs) and (bs[b_.v] & 0xC0) == 0x80:
                        self.err(getattr(b_, "line", 0) or self.cur_line, f"the cut at byte {b_.v} falls inside a multi-byte character of `{f.name}`")
            if v is not None and ct is not None and self.base(ct).__class__ is tuple and self.base(ct)[0] == "app" and self.base(ct)[1] in ("List", "Array") \
                    and ex0.__class__ is IntLit and ex0.v < 0:
                self.err(getattr(ex0, "line", 0) or self.cur_line, f"index {ex0.v} is before the start of `{f.name}`: the first index is 0")
            if v is not None and v.size is not None and ex0.__class__ is IntLit and ex0.v >= v.size:
                self.err(getattr(ex0, "line", 0) or self.cur_line, f"index {ex0.v} is past the end of `{f.name}`, which has {v.size} element{'' if v.size == 1 else 's'} (the last index is {v.size - 1})")
        elif f.__class__ is Field and f.name not in self.fns and f.name not in self.load_sigs() and self.pure_path(f):
            k = len(self.diags)
            ct = self.ev(f, sc)[0]                       # `h.outs(0)`: a field holding a collection
            del self.diags[k:]
        elif f.__class__ is Call and call is not None:
            ct = self.callee_ty.get(id(call))
        else:
            return None
        ex = arg.expr
        if ct is None:
            return None
        if ct.__class__ is tuple and ct[0] == "app" and ct[1] == "MultiArray" and len(ct[2]) == 1:
            el = ct[2][0]
            if el is None or self.has_unsettled(el):
                return None
            whole = lambda e: e.__class__ is RangeE or (e.__class__ is Name and e.name == "..")
            if f.__class__ is Name:                           # the type carries no rank, so read it from the variable's written `MultiArray[T][r, c]`
                vd_ = sc.find(f.name)
                an_ = self.var_node.get(vd_) if vd_ is not None else None
                if an_.__class__ is TName and an_.path == ["MultiArray"] and len(an_.groups or []) == 2 and len(an_.groups[1]) != len(args) \
                        and not any(a.name for a in args if getattr(a, "name", None)):
                    self.err(getattr(f, "line", 0) or self.cur_line, f"`{f.name}` has {len(an_.groups[1])} dimension{'s' if len(an_.groups[1]) != 1 else ''}, "
                             f"so it is indexed with {len(an_.groups[1])} value{'s' if len(an_.groups[1]) != 1 else ''}, but {len(args)} given")
                    return None
            whole = lambda e: e.__class__ is RangeE or (e.__class__ is Name and e.name == "..")
            for a in args:
                if not whole(a.expr):
                    ixt = self.quiet(a.expr, sc)[0]
                    if ixt is not None and (ixt in ("String", "Bool", "Float", "Char") or (ixt.__class__ is tuple and ixt[0] in ("app", "tup"))):
                        self.err(getattr(a.expr, "line", 0) or self.cur_line, f"an index must be an `Int`, found `{tshow(ixt)}`")
                        return None
            if all(whole(a.expr) or self.quiet(a.expr, sc)[0] == "Int" for a in args):
                return el if not any(whole(a.expr) for a in args) else ("app", "MultiArray", (el,))   # a number drops a dimension, a range keeps it
            return None
        if len(args) != 1 and (ct == "String" or (ct.__class__ is tuple and ct[0] == "app" and ct[1] in ("List", "Array", "Ring", "Dict", "Set"))):
            self.err(getattr(f, "line", 0) or self.cur_line, f"`{f.name if f.__class__ is Name else 'this value'}` is a `{tshow(ct)}`, which is indexed with exactly one value, but {len(args)} given")
            return None
        if len(args) != 1:
            return None
        if ct == "String":
            if ex.__class__ is RangeE:
                return "String"
            ixt = self.quiet(ex, sc)[0]
            if ixt is not None and (ixt in ("String", "Bool", "Float", "Char") or (ixt.__class__ is tuple and ixt[0] in ("app", "tup"))):
                self.err(getattr(ex, "line", 0) or self.cur_line, f"an index must be an `Int`, found `{tshow(ixt)}`")
                return None
            return "Byte" if ixt == "Int" else None
        if ct.__class__ is not tuple:
            return None
        if ct[0] == "app" and ct[1] in ("List", "Array", "Ring") and len(ct[2]) == 1:
            el = ct[2][0]
            if el is None and f.__class__ is Name and call is not None and ex.__class__ is not RangeE:
                dn = self.var_node.get(v) if v is not None else None
                um = self.union_members(dn.groups[0][0]) if dn.__class__ is TName and dn.path[-1] in ("List", "Array", "Ring") \
                    and dn.groups and len(dn.groups[0]) == 1 else None
                if um is not None and self.quiet(ex, sc)[0] == "Int":
                    self.union_paths[id(call)] = um               # an element of a list of a union: one of its members
                    pk = self.path_key(call, sc)
                    if pk is not None and pk in self.narrow_paths:
                        return self.narrow_paths[pk]
                    return ("unionv", " | ".join(um))
            if el is None or self.has_unsettled(el):
                return None
            if ex.__class__ is RangeE:
                return ("app", "List" if ct[1] == "List" else "Array", (el,))        # a slice of a List is a List, of anything else an Array
            ixt = self.quiet(ex, sc)[0]
            if ixt is not None and (ixt in ("String", "Bool", "Float", "Char") or (ixt.__class__ is tuple and ixt[0] in ("app", "tup"))):
                self.err(getattr(ex, "line", 0) or self.cur_line, f"an index must be an `Int`, found `{tshow(ixt)}`")
                return None
            return el if ixt == "Int" else None
        if ct[0] == "app" and ct[1] == "Dict" and len(ct[2]) == 2:
            kt, vt = ct[2]
            if vt is None or self.has_unsettled(vt):
                return None
            key = ex.expr if ex.__class__ is Dollar else ex
            if kt is not None and not self.has_unsettled(kt):
                at = self.quiet(key, sc)[0]
                if at is not None and not self.has_unsettled(at):
                    self.compat(kt, at, None, ex.line if getattr(ex, "line", 0) else self.cur_line)
            return ("app", "Result", (vt, ("named", "Error")))                       # a lookup gives a Result (MISSING)
        if ct[0] == "app" and ct[1] == "Set" and len(ct[2]) == 1:
            return "Bool"
        if ct[0] == "tup" and ex.__class__ is IntLit and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ct[1]):
            i = ex.v
            if isinstance(i, int) and i >= len(ct[1]):
                self.err(getattr(ex, "line", 0) or self.cur_line, f"tuple index {i} is out of range: the tuple has {len(ct[1])} fields")
                return None
            if isinstance(i, int) and 0 <= i < len(ct[1]) and ct[1][i] is not None:
                return ct[1][i]
        if ct[0] == "app" and ct[1] in self.tuples and len(self.tuples[ct[1]].tparams or []) == len(ct[2]) \
                and not any(tp.holes for tp in self.tuples[ct[1]].tparams) and not getattr(self.tuples[ct[1]], "spread", None):
            td = self.tuples[ct[1]]
            fs = td.fields or []
            if any(getattr(x, "name", None) in (None, "...") for x in fs):
                return None
            keep = {tp.name for tp in td.tparams}
            bind = {tp.name: a for tp, a in zip(td.tparams, ct[2])}
            pick = None
            if ex.__class__ is IntLit and isinstance(ex.v, int) and 0 <= ex.v < len(fs):
                pick = fs[ex.v]
            elif ex.__class__ is Name:
                pick = next((x for x in fs if x.name == ex.name), None)
            if pick is not None:
                ft = self.ty_of_type(pick.type, 0, keep)
                return tys.subst(ft, bind) if ft is not None else None      # `b(0)` on a `Box[Int]` is an Int
        if ct[0] == "named" and ct[1] in self.tuples and not self.tuples[ct[1]].tparams and not getattr(self.tuples[ct[1]], "spread", None):
            fs = self.tuples[ct[1]].fields or []
            if any(getattr(x, "name", None) in (None, "...") for x in fs):
                return None
            if ex.__class__ is IntLit and isinstance(ex.v, int) and 0 <= ex.v < len(fs):
                return self.ty_of_type(fs[ex.v].type)                # `p(0)` is the first field
            if ex.__class__ is Name:
                for x in fs:
                    if x.name == ex.name:
                        return self.ty_of_type(x.type)               # `p(name)` is the field called `name`
        return None

    def enum_case_type(self, f, sc, call=None):
        """The type of a call of an enum case (`Shape.Circle(1)`, or `Circle(1)` when the name is unambiguous) for a plain enum;
        None for anything else, a generic enum included."""
        ed = None
        if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name in self.enums and sc.find(f.obj.name) is None \
                and f.obj.name not in self.fns and f.obj.name not in self.tuples:
            ed, case = self.enums[f.obj.name], f.name
        elif f.__class__ is Name and sc.find(f.name) is None and f.name not in self.fns and f.name not in self.tuples \
                and f.name in self.cases and len(self.cases[f.name]) == 1:
            ed, case = self.enums[self.cases[f.name][0]], f.name
        if ed is None or not any(c.name == case for c in ed.cases):
            return None
        tps = getattr(ed, "tparams", None)
        if tps:
            if any(tp.holes for tp in tps):
                return None
            names = [tp.name for tp in tps]
            gc = next(c for c in ed.cases if c.name == case)
            if getattr(gc, "ret", None) is not None or self.case_vars(ed, gc):
                if getattr(gc, "ret", None) is not None and not self.case_vars(ed, gc) and not any(x in names for x in self.walk_names(gc.ret)):
                    return self.ty_of_type(gc.ret)           # `Num(1)` is a `Value[Int]`, as the case says
                return self.gadt_call(ed, gc, call, sc, report=False)
            binds = {}                                        # a type argument is known when a payload of exactly that type is given
            cs = next(c for c in ed.cases if c.name == case)
            flds = [x for x in cs.fields or [] if getattr(x, "name", None) not in (None, "...")]
            for i, a in enumerate(getattr(call, "args", None) or []):
                x = getattr(a, "expr", None)
                fd = next((q for q in flds if q.name == getattr(a, "label", None)), None) if getattr(a, "label", None) \
                    else (flds[i] if i < len(flds) else None)
                ft = getattr(fd, "type", None)
                if x is None or ft.__class__ is not TName or len(ft.path) != 1 or ft.groups or ft.path[0] not in names \
                        or x.__class__ not in (Name, StrLit, BoolLit, CharLit) or getattr(a, "mod", None):
                    continue
                t = self.quiet(x, sc)[0]
                if t is not None and not self.has_unsettled(t):
                    binds.setdefault(ft.path[0], self.base(t))
            return ("app", ed.name, tuple(binds.get(nm) for nm in names))
        return ("named", ed.name)

    def _e_Call0(self, n, sc, extra=0):
        fn = n.fn
        if fn.__class__ is Field:
            self.callee_fields.add(id(fn))
        args = n.args or []
        if fn.__class__ is Name and fn.name == "Err" and len(args) == 1 and hasattr(args[0], "expr") \
                and args[0].expr.__class__ is Call and args[0].expr.fn.__class__ is Name and args[0].expr.fn.name == "fail" \
                and all(x not in self.fns and x not in self.tuples and sc.find(x) is None for x in ("Err", "fail")):
            self.err(n.line, "`Err(fail(...))` wraps an `Err` in an `Err`: `fail(...)` already returns the whole `Err`, so write `fail(code, msg)` alone (or `Err(Error(code, msg))`)")
        args = n.args or []
        if fn.__class__ is Call or fn.__class__ is Name:
            if fn.__class__ is Call:
                self.check_curried_application(n, sc)
            else:
                self.check_curry_call(n, sc)
        elif fn.__class__ is GenApp:
            self.check_curry_call(n, sc)
        # evaluate arguments
        ats = []
        indexing = fn.__class__ is not Name or sc.find(fn.name) is not None
        asc = Sc(sc, open_=True) if indexing else sc
        plan = self.arg_plan(fn, args, sc, extra, n.trailing, n.line)       # (parameter types, type parameters) when the callee's signature is known
        binds = {}
        sigres = None
        ufcs = False
        if plan and len(plan) > 2:
            self.pipe_rest[id(n)] = plan[2]
        if fn.__class__ is Field and n.trailing is None and not extra and fn.name in self.load_sigs() \
                and not any(getattr(a, "label", None) for a in args):
            rt = self.ev(fn.obj, sc)[0]                 # `xs.map(f)` is `xs |> map(f)`; the receiver is evaluated here, once
            ufcs = True
            if rt is not None:
                self.pipe_ty = rt
                extra = 1
            else:
                ufcs = "skip"
        pipe_keep = self.pipe_ty                           # the piped or receiver type, still needed to type a trailing function
        sargs, opt_ats = self.split_options(n, fn, args, sc, extra, asc)
        ov = self.sig_overloads(fn, sargs, sc, extra, ufcs=ufcs is True) if n.trailing is None and plan is None and ufcs != "skip" else None
        if ov is not None and not ov[0] and n.trailing is None and all(hasattr(a, "expr") for a in sargs):
            sg_all = self.load_sigs().get(fn.name) or []
            top = max((len(sg[1]) for sg in sg_all), default=0)
            if len(sargs) + extra > top > 0:                # more arguments than any form of the function takes
                self.err(n.line, f"`{fn.name}` takes at most {top} argument{'s' if top != 1 else ''}, but {len(sargs) + extra} given")
        if ov is not None and not ov[0] and n.trailing is None and all(hasattr(a, "expr") for a in sargs):
            sg_all = self.load_sigs().get(fn.name) or []
            low = min((len(sg[1]) for sg in sg_all), default=0)
            if 0 <= len(sargs) + extra < low and fn.__class__ in (Name, Field) and (fn.name not in ("min", "max") or len(sargs) + extra == 0):
                self.err(n.line, f"`{fn.name}` takes at least {low} argument{'s' if low != 1 else ''}, but {len(sargs) + extra} given")
        if n.trailing is not None and plan is None and ufcs != "skip" and fn.__class__ in (Name, Field) and all(hasattr(a, "expr") for a in sargs):
            ovt = self.sig_overloads(fn, sargs, sc, extra, ufcs=ufcs is True)        # the same builtin lookup, for a call that ends in a trailing function
            sg_t = self.load_sigs().get(fn.name) if ovt is not None else None
            if sg_t and n.trailing.__class__ is Lambda and not any(len(sg[1]) == len(sargs) + extra + 1 for sg in sg_t) and fn.name not in ("min", "max"):
                lens = sorted({len(sg[1]) for sg in sg_t})
                self.err(n.line, f"`{fn.name}` takes {' or '.join(str(k) for k in lens)} argument{'' if lens == [1] else 's'}, but {len(sargs) + extra + 1} given "
                         f"(the function written after the call counts as the last one)")
        if ov is not None and ov[0] and all(hasattr(a, "expr") for a in sargs):
            ats, sigres = self.sig_args(n, ov[0], ov[1], sargs, asc, sc, extra)
            for a_, r_ in zip(sargs, ats):
                if hasattr(a_, "expr") and r_.__class__ is tuple:
                    self.arg_ty[id(a_.expr)] = r_[0]
            if sargs is not args:
                ats = ats + opt_ats
            args_iter = ()
        else:
            self.pipe_ty = None
            args_iter = enumerate(args)
        for i, a in args_iter:
            if hasattr(a, "expr") and getattr(a, "mod", None) == "move" and a.expr.__class__ is Name:
                ats.append(self._move_name(a, a.expr, asc))         # `f(move c)` hands c over
                self.arg_ty[id(a.expr)] = ats[-1][0]
                pt_m = plan[0][i] if plan and i < len(plan[0]) else None
                if pt_m is not None and ats[-1][0] is not None:
                    tys.unify(pt_m, self.base(ats[-1][0]), binds)
                continue
            pt = plan[0][i] if plan and i < len(plan[0]) else None
            if pt is not None and hasattr(a, "expr") and (a.expr.__class__ is Lambda or a.expr.__class__ is Name and a.expr.name in self.overloads):
                self.lam_expect = tys.subst(pt, binds) if pt[0] == "fn" else None          # an overloaded name takes its method from it
            r = self.ev(a.expr, asc) if hasattr(a, "expr") else (None, None)
            self.lam_expect = None
            if r[0] is None and hasattr(a, "expr") and a.expr.__class__ is Name and fn.__class__ is Name and fn.name in self.overloads \
                    and asc.find(a.expr.name) in self.any_vars:
                r = (self.any_vars[asc.find(a.expr.name)], r[1])      # a parameter of type `any I` passed to an overloaded name: its members decide
            ats.append(r)
            if hasattr(a, "expr"):
                self.arg_ty[id(a.expr)] = r[0]
            if pt is not None and r[0] is not None:
                tys.unify(pt, self.base(r[0]), binds)           # what this argument tells the later ones (a lambda's parameters)
        if n.trailing is not None and fn.__class__ is Name and fn.name in self.overloads and sc.find(fn.name) is None \
                and not extra and n.trailing.__class__ is Lambda and not self.has_union(ats):
            fd = self.pick_overload(fn.name, n, args, ats, trailing=n.trailing)
            if fd is None:
                return None, None
            self.picked[id(n)] = fd
            j = self.bind_args(fd, self.call_entries(args, [t for t, _c in ats], None, n.trailing))[-1]
            self.lam_expect = self.ty_of_type(fd.params[j].type)          # the trailing function is checked against the chosen method
        if n.trailing is not None:
            if plan is None and n.trailing.__class__ is Lambda and ufcs != "skip" and fn.__class__ in (Name, Field) and extra == 1 \
                    and pipe_keep is not None and all(hasattr(a, "expr") for a in sargs) and len(ats) == len(sargs):
                ovl = self.sig_overloads(fn, [], sc, extra, ufcs=ufcs is True)           # a builtin stage: its signature types the trailing function's parameters
                sgs_ = [sg for sg in (self.load_sigs().get(fn.name) or []) if len(sg[1]) == len(sargs) + 2] if ovl is not None else []
                ts_ = [(r[0] if r else None) for r in ats]
                fits_ = []
                for sg_ in sgs_:
                    full_ = ts_ + [None, pipe_keep] if sg_[3] == "last" else [pipe_keep] + ts_ + [None]
                    bd_ = self.sig_fit(sg_, full_)
                    if bd_ is not None:
                        fits_.append((sg_, bd_))
                if len(fits_) == 1:
                    sg_, bd_ = fits_[0]
                    slot_ = len(sargs) if sg_[3] == "last" else len(sargs) + 1
                    if sg_[1][slot_] is not None and sg_[1][slot_][0] == "fn":
                        self.lam_expect = tys.subst(sg_[1][slot_], bd_)
            ti_ = len(args) + (extra or 0)                   # a piped or method receiver already fills the first parameter
            if plan and n.trailing.__class__ is Lambda and ti_ < len(plan[0]) and plan[0][ti_] is not None \
                    and plan[0][ti_][0] == "fn":
                self.lam_expect = tys.subst(plan[0][ti_], binds)
            self.trail_ty[id(n)] = self.ev(n.trailing, sc)
            self.lam_expect = None
        if fn.__class__ is Name and sc.find(fn.name) is None and fn.name not in self.fns and fn.name not in self.tuples \
                and (fn.name in ("Ok", "Err", "List", "Set", "Array", "Dict")):
            for a in args:                                # a mixed literal inside `Ok(...)` or a collection: whatever holds it decides
                x = getattr(a, "expr", None)
                if x is not None and id(x) in self.mixed_lits:
                    m = self.mixed_lits.pop(id(x))
                    self.mixed_lits.setdefault(id(n), m)
        decl = None                                       # the tuple or enum case a constructor call builds
        if fn.__class__ is Name and sc.find(fn.name) is None and fn.name not in self.fns:
            if fn.name in self.tuples:
                decl = (self.tuples[fn.name], self.tuples[fn.name].fields)
            elif fn.name in self.cases and len(self.cases[fn.name]) == 1:
                ed = self.enums[self.cases[fn.name][0]]
                decl = (ed, next((c.fields for c in ed.cases if c.name == fn.name), None))
        elif fn.__class__ is Field and fn.obj.__class__ is Name and fn.obj.name in self.enums and sc.find(fn.obj.name) is None:
            ed = self.enums[fn.obj.name]
            decl = (ed, next((c.fields for c in ed.cases if c.name == fn.name), None))
        if decl is not None and any(id(getattr(a, "expr", None)) in self.mixed_lits for a in args):
            d, fields = decl
            flds = [f for f in fields or [] if getattr(f, "name", None) not in (None, "...")]
            for i, a in enumerate(args):
                x = getattr(a, "expr", None)
                if x is None or id(x) not in self.mixed_lits:
                    continue
                if getattr(d, "tparams", None):               # generic: the type arguments decide, so the holder of the whole value does
                    self.mixed_lits.setdefault(id(n), self.mixed_lits.pop(id(x)))
                    continue
                f = next((f for f in flds if f.name == getattr(a, "label", None)), None) if getattr(a, "label", None) \
                    else (flds[i] if i < len(flds) else None)
                self.settle_mixed(x, self.ty_of_type(f.type) if f is not None and getattr(f, "type", None) is not None else ("param", "?"))
        for i, a in enumerate(args):                      # a mixed literal given to a call: the parameter's type says if it may mix
            x = getattr(a, "expr", None)
            if x is not None and id(x) in self.mixed_lits:
                if plan is not None and i < len(plan[0]):
                    self.settle_mixed(x, plan[0][i])
                elif ov is not None and ov[0]:
                    self.settle_mixed(x, None)            # a library function takes no union
        if fn.__class__ is Field and id(fn.obj) in self.mixed_lits:
            self.settle_mixed(fn.obj, None)               # `List(1, "a").map(...)`
        if fn.__class__ is Name and sc.find(fn.name) is None:
            self.check_hand_over(n, sc, fn.name, args)
            if fn.name in self.tuples:
                self.check_stored(n, sc, fn.name, args)
            if fn.name == "close" and "close" not in self.fns and len(args) == 1 and hasattr(args[0], "expr") \
                    and self.base(self.ev(args[0].expr, sc)[0]) in self.SCAL:
                self.err(n.line, f"cannot `close` a `{tshow(self.base(self.ev(args[0].expr, sc)[0]))}`: only a channel, file, socket or other resource is closed")
            if fn.name == "close" and args and args[0].__class__ is not None and hasattr(args[0], "expr") and args[0].expr.__class__ is Name:
                self.mark_gone(n, sc, args[0].expr.name, "closed")
        if fn.__class__ is Field:
            self.check_receiver(n, sc, fn)
            if fn.obj.__class__ is Name and self.any_vars:
                r = self.any_member_call(n, sc, fn, ats)
                if r is not NOANY:
                    return r, None
        if fn.__class__ is Name and sc.find(fn.name) is None and len(self.fns.get(fn.name, ())) == 1:
            self.check_any_args(n, fn, args, ats)
        if fn.__class__ is Name and self.any_vars and sc.find(fn.name) is None and len(self.fns.get(fn.name, ())) == 1:
            r = self.any_fn_result(n, sc, fn, args)
            if r is not None:
                return r, None
        if fn.__class__ is Name and fn.name in self.handle_types.values():
            for a in args:        # the function that closes a handle consumes it
                x = a.expr if hasattr(a, "expr") else None
                if x.__class__ is Name:
                    hv = sc.find(x.name)
                    if hv is not None:
                        self.moved[hv] = n.line
        if fn.__class__ is Name and fn.name == "without" and "without" not in self.fns and sc.find("without") is None and len(args) == 2 \
                and all(hasattr(a, "expr") and not getattr(a, "label", None) for a in args) and args[1].expr.__class__ is StrLit \
                and all(isinstance(x, str) for x in args[1].expr.parts):
            return self.type_without(n, ats[0][0], "".join(args[1].expr.parts)), None
        if fn.__class__ is Name and fn.name == "without" and "without" not in self.fns and sc.find("without") is None and len(args) == 2 \
                and all(hasattr(a, "expr") and not getattr(a, "label", None) for a in args):
            self.err(n.line, "`without` needs the field name as a string literal (`without(user, \"password\")`), so the compiler can work out which field the result lacks")
            return None, None
        if fn.__class__ is Name:
            v = sc.find(fn.name)
            if v is None:
                if fn.name in ("Int", "Float", "String", "Bool", "Char", "Decimal") and fn.name not in self.globals \
                        and fn.name not in self.tuples and fn.name not in self.enums and fn.name not in self.aliases and not sc.open:
                    self.err(n.line, f"`{fn.name}` is a type, not a function: convert with `cast[{fn.name}](x)` or a parsing function such as `parse_int`")
                    return None, None
                if fn.name not in self.globals and fn.name not in self.prelude and fn.name not in self.overloads and not sc.open:
                    self.err(n.line, f"undefined function `{fn.name}`")
                    return None, None
                if fn.name in self.globals and fn.name not in self.fns and fn.name not in self.tuples and fn.name not in self.cases \
                        and fn.name not in self.prelude and not sc.open and fn.name[:1].islower():
                    x, infn = sc, False
                    while x is not None:
                        if getattr(x, "fnb", False):
                            infn = True
                            break
                        x = x.parent
                    if not infn:
                        self.err(n.line, f"`{fn.name}` is used before it is defined: top-level bindings run in order, so write it above this line")
                        return None, None
                if sigres is not None:
                    return sigres, None
                return self.call_known(n, fn.name, args, ats, extra, sc=sc)
            elif v in self.moved:
                self.err(n.line, f"use of moved value `{fn.name}`")
            return None, None
        if fn.__class__ is Field and ufcs:
            return sigres, None                         # the receiver was evaluated above
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name == "cast" and "cast" not in self.fns and len(args) == 1 \
                and fn.groups and len(fn.groups[0]) == 1 and fn.groups[0][0].__class__ is TName and fn.groups[0][0].path[-1] in INTS \
                and hasattr(args[0], "expr") and not getattr(args[0], "label", None):
            tn = fn.groups[0][0].path[-1]
            cv = self.const_int(args[0].expr)
            r = self.FIT.get(tn)
            if cv is not None and r and not r[0] <= cv <= r[1]:
                self.err(n.line, f"the constant {cv} does not fit `{tn}`, so this `cast` would abort: write a value that fits, or use `try_cast`")
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name == "try_cast" and "try_cast" not in self.fns and len(args) == 1 \
                and fn.groups and len(fn.groups[0]) == 1 and fn.groups[0][0].__class__ is TName and not fn.groups[0][0].groups \
                and (fn.groups[0][0].path[-1] in INTS or fn.groups[0][0].path[-1] in self.aliases):
            self.ev(args[0].expr, sc) if hasattr(args[0], "expr") else None
            el = self.ty_of_type(fn.groups[0][0], 0, None, False)      # `try_cast[T](x)` is a `Result[T, Error]`
            if el is not None:
                return ("app", "Result", (el, ("named", "Error"))), None
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name == "Atom" and (len(args) == 1 or len(args) == 2 and getattr(args[1], "label", None) == "valid") and n.trailing is None \
                and "Atom" not in self.fns and "Atom" not in self.tuples and "Atom" not in self.aliases \
                and len(fn.groups or []) == 1 and len(fn.groups[0]) == 1 and not extra_bad(args[:1]):
            self.ev(fn, sc)                             # `Atom[Int](0)` is an Atom[Int], and 0 must be an Int
            el = self.ty_of_type(fn.groups[0][0], 0, None, False)
            self.compat(el, ats[0][0], ats[0][1], n.line)
            self.check_atom_valid(args, ats, n)
            return ("app", "Atom", (el,)), None
        ends = {"Chan": ("ChanR", "ChanW"), "Future": ("FutureR", "FutureW")}
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name in ends and args and "Chan" not in self.fns \
                and fn.base.name not in self.tuples and fn.base.name not in self.aliases:
            self.err(n.line, f"`{fn.base.name}[..]()` takes no arguments: it makes both ends of a new {'channel' if fn.base.name == 'Chan' else 'future'}")
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name in ends and not args and n.trailing is None \
                and not any(x in self.fns or x in self.tuples or x in self.aliases or x in self.enums for x in (fn.base.name,) + ends[fn.base.name]) \
                and 1 <= len(fn.groups or []) <= 2 and len(fn.groups[0]) == 1:
            self.ev(fn, sc)                             # `Chan[Int][4]()` is (ChanR[Int], ChanW[Int]); `Future[Int]()` is (FutureR[Int], FutureW[Int])
            el = self.ty_of_type(fn.groups[0][0], 0, None, False)
            rd, wr = ends[fn.base.name]
            return ("tup", (("app", rd, (el,)), ("app", wr, (el,)))), None
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name in ("List", "Array", "Set") and not args \
                and n.trailing is None and len(fn.groups or []) == 1 and len(fn.groups[0]) == 1 \
                and not any(fn.base.name in d for d in (self.fns, self.tuples, self.aliases, self.enums)) and sc.find(fn.base.name) is None:
            self.ev(fn, sc)                             # `List[Int]()` is an empty `List[Int]`
            el = self.ty_of_type(fn.groups[0][0], 0, None, False)
            if el is not None and not self.has_unsettled(el):
                return ("app", fn.base.name, (el,)), None
            return None, None
        ft = self.ev(fn, sc)[0]
        if fn.__class__ is Call:
            self.callee_ty[id(n)] = ft                   # `mk()(0)`: what the indexed call gave
        if fn.__class__ is Field and not extra and n.trailing is None:
            r = self.check_method_call(n, fn, args, ats, sc)
            if r is not None:
                return r, None
        return None, None

    def check_method_call(self, n, fn, args, ats, sc):
        """`b.plus(1)` where `b` is a plain tuple or enum with a method `plus`: the arguments are checked against its parameters
        (after `self`), and the result has its declared type.  Anything not settled (type parameters, `Self`) is left alone."""
        rt = self.base(self.quick_ty(fn.obj, sc))
        if rt.__class__ is tuple and rt[0] == "app" and isinstance(rt[1], str) and rt[1] not in self.aliases:
            gd = self.tuples.get(rt[1]) or self.enums.get(rt[1])
            gm = self.methods.get((rt[1], fn.name))
            if gd is not None and gm is not None and getattr(gd, "tparams", None) and len(gd.tparams) == len(rt[2]) \
                    and not gm.tparams and gm.alias is None and gm.ret is not None \
                    and gm.params and gm.params[0].name == "self":
                names = {tp.name for tp in gd.tparams}
                ret = self.ty_of_type(gm.ret, 0, names)          # `b.get()` on a `Box[Int8]` is an `Int8`: the type arguments go in
                if ret is not None and "Self" not in tshow(ret):
                    ret = tys.subst(ret, {tp.name: a for tp, a in zip(gd.tparams, rt[2])})
                    if not self.has_unsettled(ret):
                        return ret
            return None
        if rt.__class__ is not tuple or rt[0] != "named":
            return None
        decl = self.tuples.get(rt[1]) or self.enums.get(rt[1])
        m = self.methods.get((rt[1], fn.name))
        if decl is None or m is None or getattr(decl, "tparams", None) or m.tparams or m.alias is not None:
            return None
        ps = list(m.params or [])
        if ps and ps[0].name == "self" and not any(p.variadic for p in ps):
            known = {p.name for p in ps[1:]}
            for a in args:
                if isinstance(a.label, str) and a.label not in known:
                    self.err(n.line, f"`{fn.name}` has no parameter named `{a.label}`" + (f" (its parameters are {', '.join('`'+p.name+'`' for p in ps[1:])})" if ps[1:] else ""))
                    return None
        if not ps or ps[0].name != "self" or any(p.variadic or p.mod for p in ps) or any(a.label or getattr(a, "mod", None) for a in args):
            return None
        ps = ps[1:]
        if any(a.expr.__class__ in (PH, Slot) for a in args):
            return None
        need = [p for p in ps if p.default is None]
        if len(args) > len(ps) or len(args) < len(need):
            self.err(n.line, f"`{fn.name}` takes {len(ps)} argument{'s' if len(ps) != 1 else ''}, but {len(args)} given")
            return None
        for p, (t, c) in zip(ps, ats):
            if p.type is None or t is None:
                continue
            pt = self.ty_of_type(p.type)
            if pt is None or self.has_unsettled(pt) or "Self" in tshow(pt):
                continue
            self.compat(pt, self.base(t), c, n.line)
        if m.ret is None:
            return None
        ret = self.ty_of_type(m.ret)
        if ret is None or self.has_unsettled(ret) or "Self" in tshow(ret):
            return None
        return ret

    def collection_ctor(self, name, args, ats, n=None):
        """`List(1, 2)` is `List[Int]`: the elements share one type; an unknown element leaves it unknown.  Two settled
        elements of different plain types (`Int` and `String`, or `Result[Int, String]` and `Result[Int, Int]`) are an error."""
        if extra_bad(args):
            return None
        el = None
        for (t, _c) in ats:
            t = self.base(t)
            if t is None:
                return ("app", name, (None,))
            prev = el
            el = tys.join(el, t)
            if el == "conflict":
                plain = lambda x: not self.has_unsettled(x) and (x.__class__ is str or x[0] == "app")
                if n is not None and plain(prev) and plain(t):
                    self.mixed_lits[id(n)] = (n.line, f"the elements of `{name}(...)` must share one type, but found `{tshow(prev)}` and `{tshow(t)}`")
                return ("app", name, (None,))
        if el in ("Double", "Float") and name in ("List", "Array", "Set") and n is not None and not any(
                getattr(a, "mod", None) for a in args):
            bad = self.widen_list_error(name, el, args, ats)
            if bad is not None:
                self.mixed_lits[id(n)] = (n.line, bad)
                return ("app", name, (None,))
        if name == "Array":
            return ("app", name, (el,), len(ats))
        return ("app", name, (el,))

    def widen_list_error(self, name, el, args, ats):
        """Numbers widen to one decimal type in a collection literal only where every element holds its value exactly, as in
        arithmetic: a written integer (a literal or constant expression) with an absolute value of at most 2^53, or an integer whose
        every value fits a `Double` (32 bits or fewer). A variable of type `Int` (or a 64-bit integer) does not. Returns the message, or None."""
        limit = 2 ** 53
        sc = getattr(self, "_csc", None)
        for arg, (t, _c) in zip(args, ats):
            a = arg.expr if arg.__class__ is Arg else arg
            tb = self.base(t)
            if tb != "Int" and tb not in self.INTW:
                continue
            w = (self.int_wt(a, sc) if sc is not None else None) or tys.twt(t)
            if w is not None and w in self.INTW and self.int_fits(w, "Double"):
                continue
            literal = a.__class__ is IntLit and not a.suffix or (a.__class__ is Unary and a.e.__class__ is IntLit and not a.e.suffix)
            cv = self.const_int(a) if a.__class__ is not Name else None
            if (literal or cv is not None) and (cv is None or abs(cv) <= limit):
                continue
            return (f"the elements of `{name}(...)` mix `{tb if isinstance(tb, str) else tshow(tb)}` and a decimal: an integer does not fit a `Double` exactly, "
                    f"so convert on purpose (`cast[Double](x)`)")
        return None

    def dict_ctor(self, args, ats, n=None):
        """`Dict(1: 2)` is `Dict[Int, Int]`: a number key is an Int, and a string or a bare name is a String key; `Dict((k, v), ...)`
        takes both from the pairs.  Anything not known leaves that part unknown."""
        if any(getattr(a, "mod", None) not in (None, "spread") for a in args):
            return None
        kt = vt = None
        for a, (t, _c) in zip(args, ats):
            t = self.base(t)
            if getattr(a, "mod", None) == "spread":                  # `Dict(...old, k -> v)`: the old Dict's key and value types count too
                if t is None or t.__class__ is not tuple or t[0] != "app" or t[1] != "Dict" or None in t[2]:
                    return ("app", "Dict", (None, None))
                k, v = t[2]
            elif getattr(a, "label", None) is not None:
                lb = a.label
                k = "Int" if isinstance(lb, int) and not isinstance(lb, bool) else "String" if isinstance(lb, (str, tuple)) else None
                v = t
            elif t is not None and t.__class__ is tuple and t[0] == "tup" and len(t[1]) == 2:
                k, v = t[1]
            else:
                return ("app", "Dict", (None, None))
            if k is None or v is None:
                return ("app", "Dict", (None, None))
            pk, pv = kt, vt
            kt, vt = tys.join(kt, k), tys.join(vt, v)
            if "conflict" in (kt, vt):
                plain = lambda x: x is not None and not self.has_unsettled(x) and (x.__class__ is str or x[0] == "app")
                for what, pr, cur, new in (("keys", pk, kt, k), ("values", pv, vt, v)):
                    if cur == "conflict" and n is not None and plain(pr) and plain(new):
                        self.mixed_lits[id(n)] = (n.line, f"the {what} of `Dict(...)` must share one type, but found `{tshow(pr)}` and `{tshow(new)}`")
                return ("app", "Dict", (None, None))
        return ("app", "Dict", (kt, vt))

    def load_sigs(self):
        """name -> [(type-parameter names, parameter types, result type)] from sigs.SRC, read once for all checkers."""
        from .values import GC
        if Checker._sigs.get(GC[0]) is None:
            from .parser import parse_program
            from . import sigs as S
            from .prelude import REG
            tmp, out = Checker(()), {}
            tmp.sig_mode = True
            tmp.collect_prelude_types()
            for st in parse_program(S.SRC + (S.SRC_GC if GC[0] else S.SRC_MOXIE), "<sigs>").stmts:
                for fd in (st.clauses if st.__class__ is FnGroup else [st]):
                    keep = {tp.name for tp in fd.tparams or []}
                    out.setdefault(fd.name, []).append(
                        (keep, [tmp.ty_of_type(p.type, 0, keep) for p in fd.params], tmp.ty_of_type(fd.ret, 0, keep),
                         REG[fd.name][1] if fd.name in REG else "first"))
            Checker._sigs[GC[0]] = out
        return Checker._sigs[GC[0]]

    sig_mode = False                # True only in the checker that reads sigs.py, where `Seq` is a real type
    _sigs = {}                      # by dialect: GC[0] False (moxie) or True (moxie/gc)

    # Named options of builtins: name -> {option: type}.  A call with only these labels is checked against the signature.
    RES_NAMED = {"Io", "Listener", "Udp", "Child", "Terminal", "Duration", "Error", "Wire"}        # built-in types that are exactly themselves
    OPTIONS = {"retry": {"when": None}, "par_map": {"limit": "Int"}, "par_traverse": {"limit": "Int"}, "par_map_all": {"limit": "Int"}, "connect": {"timeout": None}, "accept": {"timeout": None}, "wait_child": {"timeout": None},
               "run_command": {"stdin": "String", "timeout": None, "env": ("app", "Dict", ("String", "String")), "cwd": "String"},
               "spawn": {"env": ("app", "Dict", ("String", "String")), "cwd": "String"}}

    def split_options(self, n, fn, args, sc, extra, asc):
        """For `run_command("ls", stdin: "x")`: the positional arguments, and the evaluated option values after checking each
        label is one the function takes and its value fits.  Calls with any other labels are returned unchanged."""
        opts = self.OPTIONS.get(fn.name) if fn.__class__ is Name else None
        labeled = [a for a in args if getattr(a, "label", None)]
        if fn.__class__ is Name and fn.name in ("par_map", "par_traverse", "par_map_all") and extra in (0, 1) and sc.find(fn.name) is None \
                and fn.name not in self.fns and fn.name not in self.tuples and all(hasattr(a, "expr") for a in args):
            lim = next((a for a in labeled if a.label == "limit"), None)
            v = self.const_int(lim.expr) if lim is not None else None
            if v is None and lim is not None and lim.expr.__class__ is Name:
                c = self.consts.get(lim.expr.name)
                v = c if isinstance(c, int) and not isinstance(c, bool) else None
            if lim is None or v is None or v < 1:
                self.err(n.line, f"`{fn.name}` needs `limit:` with a constant number of 1 or more (the fibers are counted before the program runs)")
        if fn.__class__ is Name and fn.name == "map_all" and not extra and sc.find(fn.name) is None \
                and fn.name not in self.fns and fn.name not in self.tuples and args and all(hasattr(a, "expr") for a in args) \
                and args[0].expr.__class__ is Lambda:
            want, have = len(args) - 1, len(args[0].expr.params or [])
            if want >= 2 and have != want:
                self.err(n.line, f"`map_all` combines {want} results, so its function takes {want} parameters, but this one takes {have}")
        if opts is None or not labeled or extra or sc.find(fn.name) is not None or fn.name in self.fns or fn.name in self.tuples \
                or any(k[1] == fn.name for k in self.methods) or any(getattr(a, "mod", None) for a in args) \
                or not all(hasattr(a, "expr") for a in args):
            return args, []
        ats = []
        for a in labeled:
            if a.label not in opts:
                self.err(n.line, f"`{fn.name}` has no option `{a.label}`; it takes " + ", ".join(f"`{k}`" for k in opts))
                return args, []
            r = self.ev(a.expr, asc)
            ats.append(r)
            want, got = opts[a.label], self.base(r[0])
            if want is not None and got is not None and not self.has_unsettled(got) and not tys.compatible(want, got):
                self.err(n.line, f"option `{a.label}` of `{fn.name}` expects `{tshow(want)}`, found `{tshow(got)}`")
        return [a for a in args if not getattr(a, "label", None)], ats

    def sig_overloads(self, fn, args, sc, extra, ufcs=False):
        """The prelude signatures for a call of a builtin by its plain name (or as a method of a receiver of known type), or None."""
        if not ufcs and (fn.__class__ is not Name or sc.find(fn.name) is not None):
            return None
        if extra > 1:
            return None
        name = fn.name
        if name in self.overloads or name in self.fns or name in self.tuples or name in self.aliases or name in self.cases \
                or any(k[1] == name for k in self.methods) or extra_bad(args):
            return None
        sigs = self.load_sigs().get(name)
        if sigs is None:
            return None
        pos = sigs[0][3]
        return [sg for sg in sigs if len(sg[1]) == len(args) + extra], pos

    def has_unsettled(self, t):
        """True when a type holds an unknown part or a type parameter, so a failed match proves nothing."""
        if t is None:
            return True
        if t.__class__ is not tuple:
            return False
        if t[0] == "named" and t[1] in self.RES_NAMED and t[1] not in self.tuples and t[1] not in self.enums:
            return False                      # a resource type is exactly itself
        if t[0] == "named" and ((t[1] in self.tuples and not self.tuples[t[1]].tparams and t[1] not in self.enums)
                                or (t[1] in self.enums and not self.enums[t[1]].tparams and t[1] not in self.tuples)) \
                and t[1] not in self.aliases:
            return False                      # so is a declared plain tuple or enum
        if t[0] in ("param", "rigid", "appv", "ctor", "named", "overloads"):
            return True
        if t[0] == "app":
            return any(self.has_unsettled(a) for a in t[2])
        if t[0] == "fn":
            return any(self.has_unsettled(a) for a in t[1]) or self.has_unsettled(t[2])
        if t[0] == "tup":
            return any(self.has_unsettled(a) for a in t[1])
        return False

    def sig_fit(self, sg, full, strict=False):
        """The type-parameter bindings if the argument types `full` (None for unknown) fit the signature `sg`, else None."""
        if len(full) > len(sg[1]):
            return None                          # more arguments than the function has parameters
        binds = {}
        for pt, t in zip(sg[1], full):
            if not tys.match(pt, self.base(t) if t is not None else None, binds, strict):
                return None
        return binds

    def sig_pick(self, over, full):
        """The one overload that fits; when several fit by number conversion, the one that fits exactly (`abs(3)` is the Int one)."""
        cands = [sg for sg in over if self.sig_fit(sg, full) is not None]
        if len(cands) > 1 and all(t is not None for t in full):
            exact = [sg for sg in cands if self.sig_fit(sg, full, True) is not None]
            if len(exact) == 1:
                return exact
        return cands

    def note_elem(self, n, ts):
        """Record the element type of a `sum`/`product` call, so an empty stream can give that type's own zero or one."""
        from .values import SUM_ELEM
        t = self.base(ts[0]) if ts and ts[0] is not None else None
        if t.__class__ is tuple and t[0] == "app" and len(t[2]) == 1:
            t = self.base(t[2][0])
            if t in ("Bool", "Char", "Unit") and getattr(n.fn, "name", None) in ("sum", "product"):
                self.err(n.line, f"`{n.fn.name}` needs numbers (or values with `+`), found a stream of `{tshow(t)}`")
                return
            if t.__class__ is str:
                SUM_ELEM[id(n)] = t
            elif t.__class__ is tuple and t[0] == "named" and (t[1] in self.tuples or t[1] in self.enums):
                SUM_ELEM[id(n)] = t[1]

    def sig_hint(self, n):
        """Extra advice for a mistake people make often."""
        if getattr(n.fn, "name", None) in ("print", "println", "eprint", "eprintln") and len(n.args or []) == 2:
            return "; with two arguments the first is the stream to write to (`stdout`, a file, a socket), and to print several values build one string, as in `println(\"$a $b\")`"
        return ""

    def sig_args(self, n, over, pos, args, asc, sc, extra):
        """Evaluate the arguments of a call of an overloaded builtin: the ones that are not lambdas first, so the lambdas
        can be given parameter types; returns the types in argument order and the call's result type (or None)."""
        piped, self.pipe_ty = self.pipe_ty, None
        ats = [None] * len(args)
        for i, a in enumerate(args):
            if a.expr.__class__ is not Lambda:
                ats[i] = self.ev(a.expr, asc) if getattr(a, "mod", None) != "move" or a.expr.__class__ is not Name \
                    else self._move_name(a, a.expr, asc)
                if ats[i] and ats[i][0].__class__ is tuple and (ats[i][0][0] == "overloads" or (ats[i][0][0] == "fn" and tys.params_in(ats[i][0]))):
                    ats[i] = (None, None)             # a generic or overloaded function used as a value: left to its own check

        def full(lams):
            ts = [(r[0] if r else None) for r in ats]
            if extra:
                ts = ts + [piped] if pos == "last" else [piped] + ts
            return ts
        cands = self.sig_pick(over, full(None))
        if getattr(n.fn, "name", None) in ("sum", "product") and n.fn.__class__ in (Name, Field):
            self.note_elem(n, full(None))
        lam_at = [i for i, a in enumerate(args) if a.expr.__class__ is Lambda]
        for i in lam_at:
            expect = None
            if len(cands) == 1:
                sg = cands[0]
                slot = i + (1 if extra and pos == "first" else 0)
                pt = sg[1][slot]
                if pt is not None and pt[0] == "fn":
                    binds = self.sig_fit(sg, full(None)) or {}
                    expect = tys.subst(pt, binds)
            if expect is None and len(cands) > 1:
                slot = i + (1 if extra and pos == "first" else 0)
                fts = [sg[1][slot] for sg in cands if slot < len(sg[1])]
                binds0 = self.sig_fit(cands[0], full(None)) or {}
                fts = [tys.subst(f, binds0) if f is not None else f for f in fts]
                if fts and all(f is not None and f[0] == "fn" and self.arity_known(f) for f in fts) and len({len(f[1]) for f in fts}) == 1 \
                        and args[i].expr.params and self.arity_clash(fts[0], len(args[i].expr.params)):
                    self.err(n.line, f"this function takes {len(args[i].expr.params)} parameter{'s' if len(args[i].expr.params) != 1 else ''}, "
                             f"but it is used where one with {len(fts[0][1])} is expected")
            self.lam_expect = expect
            ats[i] = self.ev(args[i].expr, asc)
            self.lam_expect = None
        cands = self.sig_pick(over, full(None))
        if len(cands) > 1 and all(not tys.params_in(sg[2]) for sg in cands) and len({sg[2] for sg in cands}) == 1:
            return ats, cands[0][2]               # every overload that fits gives the same type (`contains` is a Bool)
        if not cands and over:
            ft = full(None)
            if getattr(n.fn, "name", None) == "len" and any(t is not None and (t[0] == "tup" or t[0] == "named" and t[1] in self.tuples)
                                                           for t in ft if t.__class__ is tuple):
                return ats, "Int"                 # `len` of a tuple counts its fields
            if getattr(n.fn, "name", None) == "map" and any(
                    t[0] in ("named", "app") and t[1] not in ("List", "Array", "Set", "Dict", "Ring", "Stream", "MultiArray", "Result", "Option", "Range", "Atom")
                    and (((t[1], "fmap") in self.methods or (t[1], "map") in self.methods) if (t[1] in self.tuples or t[1] in self.enums) and "." not in t[1] else True)
                    for t in ft if t.__class__ is tuple):
                return ats, None                  # `map` on a type with its own `Functor` impl goes through its `fmap`
            known = [t if t is not None and t[0] != "fn" and not self.has_unsettled(t) else None for t in ft]
            alone0 = lambda sg: all(tys.match(pt, self.base(t), {}) for pt, t in zip(sg[1], known) if t is not None)
            if any(t is not None for t in known) and not any(self.sig_fit(sg, known) is not None for sg in over) \
                    and not any(alone0(sg) for sg in over):
                shown = [("a function" if (t is not None and t[0] == "fn") else tshow(t)) for t in ft]
                self.err(n.line, f"`{getattr(n.fn, 'name', '?')}` can't take ({', '.join(shown)}); it takes "
                         + " or ".join("(" + ", ".join(tshow(p) for p in sg[1]) + ")" for sg in over[:3]) + self.sig_hint(n))
                return ats, None
            alone = lambda sg: all(tys.match(pt, self.base(t), {}) for pt, t in zip(sg[1], known) if t is not None)
            if any(t is not None for t in known) and not any(self.sig_fit(sg, known) is not None for sg in over) \
                    and any(alone(sg) for sg in over):         # each argument fits its own parameter; only the shared type parameter clashes
                ft = [t for t in known if t is not None]          # the settled arguments alone already clash (a repeated type parameter)
                self.err(n.line, f"`{getattr(n.fn, 'name', '?')}` can't take these arguments: they do not agree on one type for a repeated type parameter "
                         f"({', '.join(tshow(t) for t in ft)}); it takes " + " or ".join("(" + ", ".join(tshow(p) for p in sg[1]) + ")" for sg in over[:1]))
                return ats, None
            if all(t is not None and not self.has_unsettled(t) for t in ft) or (len(over) == 1 and any(
                    t is not None and not self.has_unsettled(t) and pt is not None and t[0] != "fn" and (pt.__class__ is not tuple or pt[0] != "fn")
                    and not tys.match(pt, self.base(t), {}) for pt, t in zip(over[0][1], ft))):
                self.err(n.line, f"`{getattr(n.fn, 'name', '?')}` can't take ({', '.join(tshow(t) for t in ft)}); it takes "
                         + " or ".join("(" + ", ".join(tshow(p) for p in sg[1]) + ")" for sg in over[:3]) + self.sig_hint(n))
            return ats, None
        if len(cands) != 1:
            return ats, None
        sg = cands[0]
        binds = {}
        for pt, t in zip(sg[1], full(None)):
            if t is not None:
                tys.unify(pt, self.base(t), binds)
        ret = tys.subst(sg[2], binds)
        return ats, ret

    def arg_plan(self, fn, args, sc, extra, trailing=None, line=None):
        """The parameter types of a call to one known declared function, as (types, type-parameter names), or None."""
        if extra > 1 or fn.__class__ is not Name or sc.find(fn.name) is not None:
            return None
        fds = self.fns.get(fn.name)
        if not fds or len(fds) != 1:
            return None
        fd = fds[0]
        if fd.alias is not None or id(fd) in self.foreign_ids or any(p.variadic or p.mod for p in fd.params or []):
            return None
        if any(getattr(a, "label", None) or getattr(a, "mod", None) for a in args):
            return None
        keep = {tp.name for tp in fd.tparams or []}
        if extra:
            return self.pipe_plan(fd, args, trailing, line)
        return [self.ty_of_type(p.type, 0, keep) for p in fd.params or []], keep

    def pipe_plan(self, fd, args, trailing, line):
        """`x |> f(a)` for a plain declared function: the parameter each explicit argument fills once the piped value has taken
        its slot (the runtime's rule: the first parameter, or the last when only the last takes the value's type).
        Returns (types aligned with the explicit arguments, no type parameters, those parameters)."""
        lt = self.pipe_ty
        ps = list(fd.params or [])
        if len(ps) == 1 and not fd.tparams and lt is not None and not self.has_unsettled(lt) and ps[0].type is not None \
                and not args and not trailing:
            pt = self.ty_of_type(ps[0].type)
            if pt is not None and not self.has_unsettled(pt):
                self.compat(pt, self.base(lt), None, line)             # `5 |> f()` where `f` takes a String
            return None
        if fd.tparams and len(ps) == 1 and not args and not trailing and lt is not None and ps[0].type is not None \
                and not self.has_unsettled(lt):
            pt = self.ty_of_type(ps[0].type, 0, {tp.name for tp in fd.tparams})        # `"abc" |> mean()`: the one parameter takes the value
            if pt is not None and not tys.match(pt, self.base(lt), {}):
                self.err(line, f"mismatched types: expected `{tshow(pt)}`, found `{tshow(lt)}`")
            return None
        if fd.tparams or lt is None or self.has_unsettled(lt) or len(ps) < 2 or any(p.type is None for p in ps):
            return None
        if len(ps) != len(args) + (1 if trailing else 0) + 1 or any(a.expr.__class__ in (PH, Slot) for a in args if hasattr(a, "expr")):
            return None
        tys_ = [self.ty_of_type(p.type) for p in ps]
        if any(t is None or self.has_unsettled(t) for t in tys_):
            return None
        lt = self.base(lt)
        m_first = tys.match(tys_[0], lt, {})
        m_last = tys.match(tys_[-1], lt, {})
        if m_first and m_last and len(ps) >= 2:
            self.err(line, f"`{fd.name}` is ambiguous here: the piped value fits both the first and the last parameter. "
                     f"Write `&` where it goes, as in `{fd.name}(&, ...)` or `{fd.name}(..., &)`")
            return None
        if not m_first and m_last:
            rest, slot = ps[:-1], len(ps) - 1
        else:
            rest, slot = ps[1:], 0
        if not m_first and not m_last:
            self.compat(tys_[0], lt, None, line)            # no placement fits: the piped value is a type mismatch
            return None
        return [tys_[i] for i in range(len(ps)) if i != slot], set(), rest

    # Builtins whose result type does not depend on what they are given.  A builtin that works on several kinds of value
    # (`upper` on a String or a Char, `floor` giving an Int or a Double) is left out: the checker has no overloads yet.
    BUILTIN_RET = {"is_subset": "Bool", "is_superset": "Bool", "is_disjoint": "Bool", "len": "Int", "trim": "String", "starts_with": "Bool", "ends_with": "Bool", "is_ok": "Bool", "is_err": "Bool",
                   "is_nan": "Bool", "is_inf": "Bool", "is_finite": "Bool", "show": "String", "sqrt": "Float",
                   "is_canceled": "Bool", "hash": "Int", "hostname": "String", "cwd": "String", "os_name": "String",
                   "temp_dir": "String", "path_join": "String", "char_count": "Int", "grapheme_count": "Int"}

    def warn_list_spread(self, fd, n, args, ats):
        """GC-free moxie: spreading a `List` into a variadic checks the count at run time, so say how to check it at compile time."""
        from .values import GC
        if GC[0] or not any(p.variadic for p in fd.params or []):
            return
        for a, (t, _c) in zip(args, ats):
            bt = self.base(t) if t is not None else None
            if getattr(a, "mod", None) == "spread" and bt.__class__ is tuple and bt[0] == "app" and bt[1] == "List":
                self.warn_unverified(n.line, f"spreading a `List` into `{fd.name}` checks the count at run time; spread an `Array` of known size to check this at compile time instead of runtime")

    def call_known(self, n, name, args, ats, extra, sc=None):
        if name in self.overloads and sc is not None and not extra and getattr(n, "dispatch", None) is None:
            r = self.union_dispatch(n, name, args, ats, sc)
            if r is not None:
                return r
        if name in self.overloads:
            if id(n) in self.picked:
                fd = self.picked.pop(id(n))
            else:
                fd = self.pick_overload(name, n, args, ats, piped=self.piped_ty_of.get(id(n)) if extra else None)
            if fd is None:
                return None, None
            if n.fn.__class__ is Name:
                n.fn.name = fd.name                # the call now names the chosen overload, which the interpreter runs
            name = fd.name
        if name in self.BUILTIN_RET and name not in self.fns and name not in self.tuples and name not in self.aliases \
                and name not in self.cases and not extra_bad(args) and not any(k[1] == name for k in self.methods):
            return self.BUILTIN_RET[name], None
        if name in ("Ok", "Err") and not extra and len(args) == 1 and name not in self.fns and name not in self.tuples \
                and name not in self.cases and not extra_bad(args):
            t = self.base(ats[0][0])
            return ("app", "Result", (t, None) if name == "Ok" else (None, t)), None
        if name in ("List", "Array", "Set") and not extra and name not in self.fns and name not in self.tuples \
                and name not in self.aliases and args and n.trailing is None:
            return self.collection_ctor(name, args, ats, n), None
        if name == "Dict" and not extra and name not in self.fns and name not in self.tuples and name not in self.aliases \
                and args and n.trailing is None:
            return self.dict_ctor(args, ats, n), None
        if name == "Atom" and not extra and (len(args) == 1 or len(args) == 2 and getattr(args[1], "label", None) == "valid") and n.trailing is None and name not in self.fns and name not in self.tuples \
                and name not in self.aliases and not extra_bad(args[:1]) and ats[0][0] is not None:
            self.check_atom_valid(args, ats, n)
            return ("app", "Atom", (self.base(ats[0][0]),)), None        # `Atom(Meter())` holds a Meter
        if name == "secret" and name not in self.fns:
            return ("secret",), None
        if name in self.tuples:
            td = self.tuples[name]
            if not td.tparams:
                self.check_tuple_args(td, args, ats, n.line)
            elif not any(tp.holes for tp in td.tparams):
                return self.generic_tuple(td, n, args, ats), None
            return ("named", name), None
        if name == "compose" and name not in self.fns and not extra and n.trailing is None and len(args) > 1 \
                and all(hasattr(a, "expr") and not getattr(a, "label", None) and not getattr(a, "mod", None) for a in args):
            # the prelude's compose[A](fs ...(A) -> A) (A) -> A: every function in the chain takes and returns the same type
            fts = [t for t, _c in ats if t.__class__ is tuple and t and t[0] == "fn" and self.arity_known(t) and not self.has_unsettled(t)]
            if len(fts) == len(ats) and len({(tuple(tshow(x) for x in t[1]), tshow(t[2])) for t in fts}) > 1:
                self.err(n.line, "`compose` takes functions of one type, but these have different types: "
                         + ", ".join(tshow(t) for t in fts) + " (a chain of functions must each take and return the same type)")
            return None, None
        if name in self.fns and len(self.fns[name]) == 1:
            fd = self.fns[name][0]
            self.warn_list_spread(fd, n, args, ats)
            self.tag_union_args(fd, args, ats)
            self.check_iface_params(fd, n, args, ats)
            if fd.tparams or fd.alias is not None:
                if fd.tparams:
                    self.check_named_tparams(fd, n)
                    self.check_bounds(fd, n, args, ats)
                    self.check_resource_copy(fd, n, args, ats)
                    return self.generic_call(fd, n, args, ats, extra), None
                return None, None
            r = self.check_call(fd, n, args, ats, extra)
            if fd.contracts and not extra and n.trailing is None:
                self.check_const_requires(fd, n, args)
            return r
        return None, None

    def check_const_requires(self, fd, n, args):
        """A `requires` whose arguments are all constants and that fails is a compile error (Spec 9b)."""
        params = list(fd.params or [])
        if any(getattr(a, "mod", None) for a in args) or len(args) > len(params) or any(p.variadic for p in params):
            return
        env = {}
        for i, a in enumerate(args):
            nm = a.label if getattr(a, "label", None) else params[i].name
            v = const_eval(a.expr, {})
            if v is NOCONST:
                continue
            env[nm] = v
        for p in params:
            if p.name not in env and p.default is not None:
                v = const_eval(p.default, {})
                if v is not NOCONST:
                    env[p.name] = v
        for kw, expr, ln, text in fd.contracts:
            if kw != "requires":
                continue
            if const_eval(expr, env) is False:
                used = ", ".join(f"{k} = {show_const(env[k])}" for k in sorted(names_of(expr)) if k in env)
                self.err(n.line, f"this call to `{fd.name}` always fails its precondition `{text}` ({used})")

    def check_derivs(self, st):
        d = st.derivs or []
        if "hash" in d and "eq" not in d:
            self.err(st.line, f"`deriving hash` on `{st.name}` needs `eq` in the same header, so equal values have equal hashes")

    def union_member_has(self, member, mname=None, iface=None):
        """For one written member of a union type (`Mul[Full]`, `arith.Lit`): True or False when the checker can tell whether it has the
        method `mname` (or implements `iface`), None when the member is not a declared type or this can't be told."""
        base = member.split("[")[0].strip()
        last = base.split(".")[-1]
        known = base in self.tuples or base in self.enums or base in self.pkg_types or last in self.tuples or last in self.enums
        if not known:
            return None
        keys = {base, last}
        if mname is not None:
            return any((k, mname) in self.methods for k in keys)
        if any(iface in self.impls.get(k, ()) for k in keys):
            return True
        decl = self.tuples.get(last) or self.enums.get(last)
        if decl is not None and iface in {DERIV_IFACE[d] for d in (decl.derivs or []) if d in DERIV_IFACE}:
            return True
        return False

    def prelude_type_names(self):
        from .values import GC
        sts = Checker._prelude_types.get(GC[0]) or ()
        return {getattr(st, "name", None) for st in sts if st.__class__ in (TupleDecl, EnumDecl)}

    BUILTIN_VALUE_TYPES = {"Int", "Float", "Bool", "String", "Char", "Unit", "Byte"}

    def check_concrete_method(self, n, sc):
        """`x.name(...)` where `x` is a value of a declared tuple or enum, or a plain scalar, and nothing by that name could answer: no
        method of the type, no field or property, no interface method, no free function.  An `eval` step also needs `flat_map` itself, so
        a type without one is told so even where a free `flat_map` exists."""
        fn = n.fn
        nm = fn.name
        if not isinstance(nm, str):
            return
        t = self.node_ty.get(id(fn.obj))
        if t is None and fn.obj.__class__.__name__ in ("IntLit", "FloatLit", "BoolLit", "StrLit", "CharLit", "UnitLit"):
            t = self.t(fn.obj, sc)
        if t.__class__ is tuple and len(t) == 2 and t[0] in self.BUILTIN_VALUE_TYPES:
            t = t[0]                                         # a literal's type carries its value
        if t is None and fn.obj.__class__ is Name and fn.obj.name == "self" and getattr(self, "impl_ty", None):
            md1 = self.methods.get((self.impl_ty, nm))       # `self.y()` inside an impl: the same order rule, for a sibling method
            if md1 is not None and self.order_lines and id(md1) in self.local_methods and "generated" not in (md1.flags or ()) and not self.in_derived \
                    and self.first_line.get((self.impl_ty, nm), md1.line) > n.line and not (self.fwd_methods.get((self.impl_ty, nm), 10 ** 9) <= n.line):
                self.err(n.line, f"`{self.impl_ty}.{nm}` is declared below this use (line {md1.line}): a method must be declared above the code that calls it, or announced with `forward fn {nm}(...)` in its `impl`")
        tn = None
        if t.__class__ is tuple and t[0] in ("named", "app") and t[1] in self.tuples:
            tn, decl = t[1], self.tuples[t[1]]
        elif t.__class__ is tuple and t[0] in ("named", "app") and t[1] in self.enums:
            tn, decl = t[1], self.enums[t[1]]
        elif t.__class__ is str and t in self.BUILTIN_VALUE_TYPES and getattr(n, "chain", False):
            self.err(n.line, f"an `eval` step needs a value with a `flat_map` method, and `{t}` has none")
            return
        if tn is None:
            self.check_builtin_method(n, sc, t)
            return
        if tn in ("Option", "Result") and (tn, nm) not in self.methods:
            self.check_builtin_method(n, sc, ("app", tn, ()))
            return
        md0 = self.methods.get((tn, nm))
        if md0 is not None and md0.__class__ is FnDecl and md0.params and md0.params[0].name == "self":
            selfref, rr = md0.params[0].mod == "ref", getattr(n, "ref_recv", None)
            if selfref and not rr:
                self.err(n.line, f"`{nm}` changes its receiver: write `ref {n.fn.obj.name if n.fn.obj.__class__ is Name else 'x'}.{nm}(...)`")
            elif rr and not selfref:
                self.err(n.line, f"`{nm}` does not take `ref self`; drop the `ref`")
        if md0 is not None and self.order_lines and id(md0) in self.local_methods and "generated" not in (md0.flags or ()) and not self.in_derived \
                and self.first_line.get((tn, nm), md0.line) > n.line and not (((tn, nm) in self.fwd_methods) and self.fwd_methods[(tn, nm)] <= n.line):
            self.err(n.line, f"`{tn}.{nm}` is declared below this use (line {md0.line}): a method must be declared above the code that calls it, or announced with `forward fn {nm}(...)` in its `impl`")
        if (tn, nm) in self.methods and "." not in tn and not getattr(decl, "tparams", None):
            self.check_method_args(n, self.methods[(tn, nm)], sc)
        if (tn, nm) in self.methods or (tn.split(".")[-1], nm) in self.methods or tn in ("Option", "Result") or "." in tn:
            return
        if tn in self.prelude_type_names():
            return                                           # prelude tuples and enums (FileInfo, ...) have methods declared in the prelude
        if getattr(n, "chain", False):
            self.err(n.line, f"an `eval` step needs a value with a `flat_map` method, and `{tn}` has none: write `impl {tn}` with `fn flat_map`")
            return
        if nm in self.fns or nm in self.prelude or nm in self.globals or nm in self.consumes or nm in self.load_sigs() \
                or any(k[1] == nm for k in self.methods if k[0] != tn and False):
            return
        if any(getattr(f, "name", None) == nm for f in getattr(decl, "fields", None) or []) or self.prop_in(decl, nm) is not None \
                or getattr(decl, "spread", None):
            return
        if any(getattr(x, "name", None) == nm for d in self.iface_decls.values() for x in d.members or []):
            return
        if nm in self.pkg_calls or any(c.name == nm for c in getattr(decl, "cases", None) or []) or sc.find(nm) is not None:
            return                                           # a local or parameter of function type is called as `x.f()`
        for st in getattr(self, "prog_stmts", None) or ():
            if st.__class__ is ImplDecl and st.target.__class__ is TName and st.target.path and st.target.path[-1] == tn \
                    and any(getattr(m, "name", None) == nm for m in st.members or []):
                return                                       # an alias method (`fn bump = incremented`) has no body of its own
        self.err(n.line, f"`{tn}` has no method `{nm}`")

    _prelude_methods = None

    def prelude_method_names(self):
        if Checker._prelude_methods is None:
            from . import mxprelude
            src = getattr(mxprelude, "SRC", None) or getattr(mxprelude, "PRELUDE", None) or ""
            if not src:
                src = "\n".join(v for v in vars(mxprelude).values() if isinstance(v, str))
            Checker._prelude_methods = set(re.findall(r"\bfn\s+([A-Za-z_]\w*)", src))
        return Checker._prelude_methods

    BUILTIN_HEADS = {"List", "Array", "Dict", "Set", "Ring", "Option", "Result", "Stream"}

    def check_builtin_method(self, n, sc, t):
        """`xs.lenght()` or `r.unwrap_or(0)` on a value of a built-in type (a list, a dictionary, an `Option`, a `String`, a number) where
        no function or method of that name exists anywhere: it would abort when run, so it is an error here."""
        nm = n.fn.name
        builtin = (t.__class__ is str and t in self.BUILTIN_VALUE_TYPES | {"Float"}) or \
                  (t.__class__ is tuple and len(t) >= 2 and t[0] == "app" and t[1] in self.BUILTIN_HEADS)
        if not builtin or not isinstance(nm, str):
            return
        if nm in self.fns or nm in self.prelude or nm in self.globals or nm in self.consumes or nm in self.load_sigs() or nm in self.pkg_calls \
                or sc.find(nm) is not None or any(k[1] == nm and not self.scalar_only_method(k[0], t) for k in self.methods):
            return
        if any(getattr(x, "name", None) == nm and not (t.__class__ is str and t in self.SCAL and self.implements(t, iname) is False)
               for iname, d in self.iface_decls.items() for x in d.members or []):
            return
        if any(getattr(f, "name", None) == nm for td in self.tuples.values() for f in td.fields or []):
            return
        if nm in self.prelude_method_names():
            return                                           # `ap`, `pure`, ... declared in the prelude's own source
        self.err(n.line, f"no method or function `{nm}` for a `{t[1] if t.__class__ is tuple and len(t) > 2 and not t[2] else tshow(t)}`")

    def scalar_only_method(self, owner, t):
        """True when method owner `owner` is a built-in scalar of another family than the receiver type `t` (a scalar): `impl S for Int`
        gives `3.a()` but not `"s".a()`."""
        fam = lambda x: "num" if x in ("Int", "Float", "Decimal", "BigInt") or (x in INTS) else x
        return t.__class__ is str and t in self.SCAL and owner in self.SCAL and fam(owner) != fam(t)

    def check_method_args(self, n, md, sc):
        """`box.add("a")` where `fn add(k Int)` is an ordinary method of a declared type: the count and the types of the arguments.  Generic
        methods, named, spread and trailing arguments, and parameters with modifiers are left to the run time."""
        if md.__class__ is not FnDecl or md.tparams or n.trailing is not None or getattr(n, "chain", False):
            return
        params = [q for q in md.params or [] if getattr(q, "name", None) != "self"]
        args = n.args or []
        if any(not hasattr(a, "expr") or getattr(a, "label", None) or getattr(a, "mod", None) for a in args) \
                or any(q.mod or q.variadic or q.pat is not None for q in params):
            return
        need = len([q for q in params if q.default is None])
        if len(args) > len(params) or len(args) < need:
            self.err(n.line, f"`{md.name}` takes {len(params)} argument{'s' if len(params) != 1 else ''}, but {len(args)} {'is' if len(args) == 1 else 'are'} given")
            return
        for q, a in zip(params, args):
            if q.type is None or a.expr.__class__ is Lambda:
                continue
            pt = self.ty_of_type(q.type)
            at, ac = self.quiet(a.expr, sc)
            if pt is None or at is None or self.has_unsettled(at):
                continue
            self.compat(pt, at, ac, getattr(a.expr, "line", 0) or n.line)

    def check_union_method(self, n, sc):
        """`e.pretty(...)` where `e` is a value of a union type: every member must have the method, or the call fails at run time for the
        member that has none."""
        fn = n.fn
        if fn.__class__ is not Field or fn.obj.__class__ is not Name:
            return
        t = self.t(fn.obj, sc)
        if t.__class__ is not tuple or t[0] != "unionv" or fn.name in self.fns or fn.name in self.prelude or fn.name in self.globals \
                or fn.name in self.consumes or fn.name in self.load_sigs():
            return
        members = [m.strip() for m in t[1].split(" | ")]
        have = [self.union_member_has(m, fn.name) for m in members]
        if not any(h is True for h in have):
            return
        for m, h in zip(members, have):
            if h is False:
                base = m.split("[")[0]
                ifc = next((d.name for d in self.iface_decls.values() if any(getattr(x, "name", None) == fn.name for x in d.members or [])), None)
                self.err(n.line, f"`{fn.obj.name}` may be a `{base}`, which has no method `{fn.name}`"
                         + (f": write `impl {ifc} ... for {base}`" if ifc else "") + f" (the union holds {', '.join(x.split('[')[0] for x in members)})")
                return

    def union_lacking(self, t, iface):
        """The first member of the union type `t` that is known not to implement `iface`, else None."""
        if t.__class__ is not tuple or t[0] != "unionv":
            return None
        for m in (x.strip() for x in t[1].split(" | ")):
            if self.union_member_has(m, None, iface) is False:
                return m
        return None

    def embedded_by(self, iface):
        """Every interface that `iface` embeds, directly or through another embedded interface."""
        out, todo = set(), [iface]
        while todo:
            d = self.iface_decls.get(todo.pop())
            for e in (d.embeds or []) if d is not None else []:
                n = _tn(e)
                if n and n not in out:
                    out.add(n)
                    todo.append(n)
        return out

    def implements(self, ty, iface):
        """True, False, or None when the checker cannot tell."""
        if ty.__class__ is tuple and ty[0] == "unionv":
            return False if self.union_lacking(ty, iface) is not None else None       # a union implements it when every member does
        if iface not in VALUE_IFACES and iface not in self.ifaces:
            return None
        if ty.__class__ is tuple and len(ty) == 2 and ty[0] == "named":
            name = ty[1]
            decl = self.tuples.get(name) or self.enums.get(name)
            if decl is None:
                return None
            if iface in self.impls.get(name, ()) or any(iface in self.embedded_by(i) for i in self.impls.get(name, ())):
                return True                       # `impl Actor for T` where Actor embeds Speaker: T implements Speaker too
            derived = {DERIV_IFACE[d] for d in (decl.derivs or []) if d in DERIV_IFACE}
            if iface in derived:
                return True
            if iface in VALUE_IFACES and not self.fn_tparams:
                return False
            return False if iface in self.ifaces else None
        if isinstance(ty, str) and ty in SCALAR_NAMES:
            if iface in self.impls.get(ty, ()):
                return True
            if iface in BUILTIN_IMPLS:
                return ty in BUILTIN_IMPLS[iface]
            return False
        return None

    def check_named_tparams(self, fd, n):
        """`example()` for `fn example[R Expr]() R` whose body calls `R.lit(...)`: nothing in the arguments says which type `R` is, and the call
        gives no type arguments, so the call would stop at run time with `undefined name 'R'`.  Name it: `example[Eval]()`."""
        if n.fn.__class__ is not Name or fd.body is None:
            return
        from .effects import _children
        for tp in fd.tparams or []:
            if not tp.bounds or any(self.mentions_type(p.type, {tp.name}) for p in fd.params or [] if p.type is not None):
                continue
            seen = [False]

            def walk(x):
                if seen[0] or x is None:
                    return
                if x.__class__ is Field and x.obj.__class__ is Name and x.obj.name == tp.name:
                    seen[0] = True
                    return
                for ch in _children(x):
                    walk(ch)
            walk(fd.body)
            if seen[0]:
                self.err(n.line, f"`{fd.name}` needs its type argument `{tp.name}` named: write `{fd.name}[T]()`; nothing in the arguments says which type `{tp.name}` is, "
                                 f"and its body calls `{tp.name}.` something")
                return

    def check_iface_params(self, fd, n, args, ats):
        """A parameter written with a bare interface name (`d Drawable`) is a bounded parameter: the argument must implement the
        interface, as `[T Drawable](d T)` would require. Checked here so a non-member is a compile error, not a run-time abort."""
        if any(getattr(a, "label", None) or getattr(a, "mod", None) == "spread" for a in args):
            return
        tps = {tp.name for tp in fd.tparams or []}
        for p, a, (t, _c) in zip(fd.params or [], args, ats):
            pt = p.type
            if pt.__class__ is not TName or len(pt.path) != 1 or pt.groups or pt.path[0] in tps or pt.path[0] not in self.ifaces:
                continue
            if p.mod == "lazy" or t is None:
                continue
            iface = pt.path[0]
            if self.implements(t, iface) is False:
                lack = self.union_lacking(t, iface)
                if lack is not None:
                    self.err(n.line, f"`{lack.split('[')[0]}`, a member of the union `{t[1]}`, doesn't implement `{iface}`, which `{fd.name}` requires of `{p.name}`")
                    continue
                tyname = t if isinstance(t, str) else (t[1] if isinstance(t[1], str) else tshow(t))
                why = ""
                for bline, bounds in self.blanket_info.get(iface, []):
                    miss = [b for b in bounds if self.implements(t, b) is False]
                    if miss:
                        why = f"\n  the blanket impl at line {bline} needs `{tyname}` to implement `{miss[0]}`, and it does not"
                self.err(n.line, f"`{tyname}` doesn't implement `{iface}`, which `{fd.name}` requires of `{p.name}`{why}")

    def check_bounds(self, fd, n, args, ats):
        """A call to a generic function: each argument bound to a bounded type parameter must implement the bound."""
        if any(getattr(a, "label", None) or getattr(a, "mod", None) == "spread" for a in args):
            return
        params = list(fd.params or [])
        for tp in fd.tparams or []:
            if not getattr(tp, "bounds", None):
                continue
            for p, a, (t, _c) in zip(params, args, ats):
                pt = p.type
                if pt is None:
                    continue
                found = []
                self.tparam_types(pt, self.base(t), tp.name, found)     # `T` itself, or the T inside `List[T]`, `Seq[T]`, `Dict[K, T]`
                for t in found:
                    for b in tp.bounds:
                        if b.__class__ is TTuple:
                            rb = self.ty_of_type(b)
                            msg = self.row_fit(rb, t) if rb.__class__ is tuple and rb[0] == "rowtup" else None
                            if msg:
                                self.err(n.line, f"`{fd.name}` needs `{tp.name}` to be a tuple with the fields `{self.row_show(rb)}`: " + msg)
                            continue
                        iface = _tn(b)
                        if self.implements(t, iface) is False:
                            lack = self.union_lacking(t, iface)
                            if lack is not None:
                                self.err(n.line, f"`{lack.split('[')[0]}`, a member of the union `{t[1]}`, doesn't implement `{iface}`, which `{fd.name}` requires of `{tp.name}`")
                                continue
                            tyname = t if isinstance(t, str) else (t[1] if isinstance(t[1], str) else tshow(t))
                            self.err(n.line, f"`{tyname}` doesn't implement `{iface}`, which `{fd.name}` requires of `{tp.name}`")

    def tparam_types(self, pt, t, name, out):
        """The argument types that stand for the type parameter `name`, found by walking the declared parameter type `pt`
        alongside the type `t` of the argument; filled into `out`."""
        if pt is None or t is None or pt.__class__ is not TName:
            return
        if len(pt.path) == 1 and pt.path[0] == name and not pt.groups:
            out.append(t)
            return
        if pt.groups and pt.groups[0] and t.__class__ is tuple and t[0] == "app" and len(pt.groups[0]) == len(t[2]) \
                and (pt.path[-1] == t[1] or (pt.path[-1] == "Seq" and t[1] in tys.SEQ_HEADS)):
            for sub, st in zip(pt.groups[0], t[2]):
                self.tparam_types(sub, self.base(st) if st is not None else None, name, out)

    # ------------------------------------------------------------ generics (Spec section 8: bounds)
    def bare_tparam(self, fd, t):
        """The TParam of `fd` that the type `t` names on its own (`T`, no arguments), else None."""
        if t.__class__ is TName and len(t.path) == 1 and not t.groups:
            for tp in fd.tparams or []:
                if tp.name == t.path[0]:
                    return tp
        return None

    OP_NEEDS = {"==": ({"Equatable", "Hashable"}, "Equatable"), "!=": ({"Equatable", "Hashable"}, "Equatable"),
                "<": ({"Ordered"}, "Ordered"), ">": ({"Ordered"}, "Ordered"), "<=": ({"Ordered"}, "Ordered"),
                ">=": ({"Ordered"}, "Ordered"), "+": ({"Addable", "Numeric"}, "Addable"),
                "-": ({"Numeric"}, "Numeric"), "*": ({"Numeric"}, "Numeric"), "/": ({"Numeric"}, "Numeric"),
                "%": ({"Numeric"}, "Numeric")}

    def check_op_bound(self, n, sc):
        """`a < b` on values of an unbounded (or wrongly bounded) type parameter is an error: the body may use only what the bound provides."""
        need = self.OP_NEEDS.get("!=" if n.op == "~=" else n.op)
        if need is None:
            return
        self.check_any_op(n, sc, need)
        if not self.tp_vars:
            return
        for side in (n.l, n.r):
            if side.__class__ is not Name:
                continue
            v = sc.find(side.name)
            tp = self.tp_vars.get(v) if v is not None else None
            if tp is None or tp.where:
                continue
            names = [_tn(b) for b in tp.bounds or []]
            if any(b not in VALUE_IFACES for b in names):
                continue          # a user interface may embed what is needed; the checker cannot tell
            if not set(names) & need[0]:
                self.err(n.line, f"`{n.op}` on a `{tp.name}` needs {'an' if need[1][0] in 'AEIOU' else 'a'} `{need[1]}` bound: write `[{tp.name} {need[1]}]` in the function's type parameters")
                return

    def embedded_names(self, names):
        """Every interface name in `names`, with those they embed (built-in names such as `Equatable` included)."""
        out, todo = set(), list(names)
        while todo:
            nm = todo.pop()
            if nm in out:
                continue
            out.add(nm)
            d = self.iface_decls.get(nm)
            todo += [_tn(e) for e in (d.embeds or []) if d is not None] if d is not None else []
        return out

    def check_any_op(self, n, sc, need):
        """`a == b` or `a < b` on an `any I` value: allowed when `I` embeds `Equatable` (or `Hashable`) or `Ordered`."""
        for side in (n.l, n.r):
            if side.__class__ is not Name:
                continue
            at = self.any_vars.get(sc.find(side.name))
            if at is None:
                continue
            if not self.embedded_names(at[1]) & need[0]:
                self.err(n.line, f"`{n.op}` on an `any {' + '.join(at[1])}` needs the interface to embed `{need[1]}`: list `{need[1]}` inside `{at[1][0]}`")
                return

    SCALAR_TYPES = {"Int", "Float", "Double", "LongDouble", "Decimal", "String", "Bool", "Char", "Unit", "Self", "Secret", "Never", "Any", "BigInt",
                    "Duration", "Instant", "Time", "Date", "Error", "Range", "Timer", "Cancel", "Io", "Listener", "Udp", "Child", "Terminal",
                    "Connection", "Packet", "Stream", "Ring", "MultiArray", "Atom", "Future", "Chan", "Byte", "UInt", "Locale", "Gen", "Wire"}

    def unknown_type_name(self, nm):
        """A type name nothing declares: not a type of this program, a built-in, a type parameter in scope, or a name from a package."""
        if nm in self.SCALAR_TYPES or nm in INTS or nm in self.BUILTIN_GENERICS or nm in self.tuples or nm in self.enums \
                or nm in self.aliases or nm in self.iface_decls or nm in self.ifaces or nm in self.fn_tparams or nm in self.tp_decl \
                or nm in self.pv or nm in self.handle_types.values() or nm in self.handle_types or nm in self.prelude or nm in self.globals \
                or nm in self.unit_dims:
            return False
        if len(nm) <= 2 or nm.isupper():
            return False                                   # a type parameter of an enclosing declaration (`T`, `M`, `E`, `S`)
        return True

    def quick_ty(self, e, sc):
        """The type of a simple argument expression (a variable, an enum case, a call or pipe already checked), or None."""
        if e.__class__ is Name:
            v = sc.find(e.name)
            return v.ty if v is not None else None
        if e.__class__ in (Call, Pipe):
            return self.node_ty.get(id(e))
        if e.__class__ is Field:
            k = len(self.diags)
            t = self.ev(e, sc)[0]
            del self.diags[k:]
            return t
        return None

    def lambda_captures(self, lam, sc):
        """The local variables a lambda uses from the scope around it (module-level constants and functions are not captures)."""
        own = {q.name for q in lam.params or []}
        assigned, used = set(), []
        def walk(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
            elif hasattr(x, "_fields"):
                if x.__class__ is Assign:
                    for tg in (x.targets if isinstance(x.targets, list) else [x.targets]):
                        if tg.__class__ is PBind:
                            assigned.add(tg.name)
                if x.__class__ is Lambda:
                    own.update(q.name for q in x.params or [])
                if x.__class__ is Name:
                    used.append(x.name)
                for f in x._fields:
                    walk(getattr(x, f))
        walk(lam.body)
        out = []
        lc = self.local_consts()
        for nm in used:
            if nm in own or nm in assigned or nm in out or nm in self.consts or nm in self.fns or nm in self.globals_nonvar() \
                    or nm in lc:
                continue
            if sc.find(nm) is not None:
                out.append(nm)
        return out

    def globals_nonvar(self):
        return set(self.tuples) | set(self.enums) | set(self.aliases) | set(self.cases)

    def check_stored_type(self, act, slot, line):
        """A value whose type says it captures (`... with (Int)`) stored in a slot written as a plain function type: not in moxie."""
        from .values import GC
        if GC[0] or act.__class__ is not tuple or slot.__class__ is not tuple or act[0] != "fn" or slot[0] != "fn":
            return
        if len(act) > 3 and act[3] and len(slot) == 3:
            self.err(line, f"a closure that captures {self.layout_text(act[3])[5:]} can't be stored in a slot of plain functions: write the type with its layout, `(...) -> ... {self.layout_text(act[3])}`")

    def check_stored_closure(self, lam, sc, line, slot=None):
        """A closure stored in a slot of a written function type. `slot` is that type; one written with `with (...)` takes closures of exactly that
        capture layout, and any other takes plain functions only."""
        from .values import GC
        if GC[0]:
            return                    # moxie/gc: a closure is a heap object, so it can be stored anywhere
        names = self.lambda_captures(lam, sc)
        if not names:
            return
        want = slot[3] if slot is not None and len(slot) > 3 else None
        if want is not None:
            lay = self.lam_layout(lam, sc)
            if lay is not None and lay != want:
                self.err(line, f"this closure captures {self.layout_text(lay)[5:]}, but the closures stored here capture {self.layout_text(want)[5:]}: every closure stored together has to capture the same kinds of values")
            return
        self.err(line, f"closure captures `{names[0]}`, and only plain functions can be stored here (a tuple field, collection element, Dict value, or channel element of a function type); "
                       "to store closures that capture values, write the type with a layout, `(...) -> ... with (Int)`")

    def check_lambda_slots(self, n, ann, sc):
        """`m: Dict[String, (Int) -> Int] = Dict("a": (x): x * k)`: a capturing closure in a concrete function-typed slot."""
        a = n.ann
        if a.__class__ is not TName or not a.groups or n.value.__class__ is not Call:
            return
        slots = [x for g in a.groups for x in (g if isinstance(g, list) else [g]) if x.__class__ is TFn]
        if not slots or any(self.type_mentions_param(x) for x in slots):
            return
        for arg in n.value.args or []:
            if getattr(arg, "expr", None).__class__ is Lambda:
                self.check_stored_closure(arg.expr, sc, n.line)

    def type_mentions_param(self, t):
        return any(nm in self.tp_decl for nm in self.type_names(t))

    def type_names(self, t):
        out = []
        def walk(x):
            if x.__class__ is TName:
                out.append(x.path[0])
                for g in x.groups or []:
                    for y in g if isinstance(g, list) else [g]:
                        walk(y)
            elif x.__class__ is TFn:
                for _l, y in x.params or []:
                    walk(y)
                walk(x.ret)
        walk(t)
        return out

    def need_hash(self, name, line, what):
        al = self.aliases.get(name)
        if al is not None and getattr(al, "kind", None) == "union" and al.type.__class__ is TUnion:
            # a union type is hashable when every member is: there is nothing to derive on it
            for m in al.type.members:
                mn = m.path[0] if m.__class__ is TName and len(m.path) == 1 else None
                if mn in ("Double", "Float", "LongDouble"):
                    self.err(line, f"`{name}` is used as {what}, but its member `{mn}` is not hashable (a floating-point number is never a key)")
                elif mn is not None and (mn in self.tuples or mn in self.enums) and mn != name:
                    self.need_hash(mn, line, what)
            return
        if self.implements(("named", name), "Hashable") is False:
            self.err(line, f"`{name}` is used as {what}, so it needs `deriving eq, hash`")

    BOUND_FNS = {"sort": ("Ordered", "ord"), "max": ("Ordered", "ord"), "min": ("Ordered", "ord"),
                 "contains": ("Equatable", "eq"), "distinct": ("Equatable", "eq")}

    def check_value_bound(self, n, f, sc, pipe0):
        """`sort`, `max`, `min` need `ord`, and `contains`, `distinct` need `eq`, on a declared tuple or enum (the same rule as `<` and `==`)."""
        need = self.BOUND_FNS[f.name]
        cands = [pipe0] if pipe0 is not None else []
        for a in n.args or []:
            e = getattr(a, "expr", None)
            if e.__class__ is Name:
                v = sc.find(e.name)
                cands.append(v.ty if v is not None else None)
            elif e.__class__ in (Call, Pipe):
                cands.append(self.node_ty.get(id(e)))
            elif e.__class__ is Field:
                k = len(self.diags)
                cands.append(self.ev(e, sc)[0])
                del self.diags[k:]
        for t in cands:
            t = self.base(t) if t is not None else None
            if t.__class__ is tuple and t[0] == "app" and t[1] in ("Stream", "List", "Array", "Set", "Ring") and len(t[2]) == 1:
                t = t[2][0]
            if t.__class__ is tuple and t[0] == "named" and (t[1] in self.tuples or t[1] in self.enums) \
                    and self.implements(t, need[0]) is False:
                self.err(n.line, f"`{f.name}` on `{t[1]}` needs `{need[1]}`: write `deriving {need[1]}` on its declaration (or an `impl {need[0]}`)")
                return

    def check_type_arity(self, t, line, depth=0):
        """A declared generic type is written with as many type arguments as it has parameters: `Pair[Int]` for a two-parameter `Pair` is an error."""
        if t is None or depth > 8:
            return
        c = t.__class__
        if c is TStatic:
            self.check_type_arity(t.inner, line, depth + 1)
            return
        if c is TLambda:
            names = [p.name for p in t.params]
            if len(set(names)) != len(names):
                self.err(line, "a type lambda names the same parameter twice")
            self.check_type_arity(t.body, line, depth + 1)
            return
        if c is TApp:
            from .typelam import reduce_app, TypeLambdaError
            self.check_type_arity(t.fn, line, depth + 1)
            try:
                reduce_app(t)
            except TypeLambdaError as e:
                self.err(line, str(e))
            return
        if c is not TName:
            if c is TTuple:
                for _, ft in t.items:
                    self.check_type_arity(ft, line, depth + 1)
            elif c is TUnion:
                for m in t.members:
                    self.check_type_arity(m, line, depth + 1)
            return
        for g in t.groups or []:
            for x in g if isinstance(g, list) else [g]:
                self.check_type_arity(x, line, depth + 1)
        if t.path in (["Dict"], ["Set"]) and t.path[0] not in self.tuples and t.path[0] not in self.enums and t.groups:
            k = t.groups[0][0] if isinstance(t.groups[0], list) and t.groups[0] else None
            tp = self.tp_decl.get(k.path[0]) if k.__class__ is TName and len(k.path) == 1 and not k.groups else None
            if tp is not None and not getattr(tp, "where", None):
                bn = [_tn(x) for x in getattr(tp, "bounds", None) or []]
                if "Hashable" not in bn and all(x in VALUE_IFACES for x in bn):
                    self.err(line, f"`{tp.name}` is used as {'a Dict key' if t.path == ['Dict'] else 'a Set element'}, so it needs a `Hashable` bound: write `[{tp.name} Hashable]` in the function's type parameters")
            if k.__class__ is TAny and self.any_names(k) and "Hashable" not in self.embedded_names(self.any_names(k)):
                self.err(line, f"`any {' + '.join(self.any_names(k))}` is used as {'a Dict key' if t.path == ['Dict'] else 'a Set element'}, so the interface must embed `Hashable`")
            if k.__class__ is TName and len(k.path) == 1 and (k.path[0] in self.tuples or k.path[0] in self.enums) and not k.groups:
                self.need_hash(k.path[0], line, "a Dict key" if t.path == ["Dict"] else "a Set element")
        if t.path == ["Seq"] and "Seq" not in self.tuples and "Seq" not in self.enums and "Seq" not in self.aliases \
                and "Seq" not in self.iface_decls:
            self.err(line, "`Seq` is not a type you can write: name the collection (`List[T]`, `Array[T]`, `Set[T]`, `Stream[T]`)")
            return
        if len(t.path) == 1 and not self.sig_mode:
            nm = t.path[0]
            if self.unknown_type_name(nm):
                self.err(line, f"unknown type `{nm}`")
                return
        if len(t.path) == 1 and t.path[0] in self.BUILTIN_GENERICS and t.path[0] != "Seq" and t.groups and t.groups[0] \
                and not any(t.path[0] in d for d in (self.tuples, self.enums, self.aliases, self.iface_decls)):
            want, got = self.BUILTIN_GENERICS[t.path[0]], len(t.groups[0])
            if want != got:
                self.err(line, f"`{t.path[0]}` takes {want} type argument{'s' if want != 1 else ''}, but {got} given")
                return
        if len(t.path) != 1 or len(t.groups or []) != 1 or not t.groups[0]:
            return
        al = self.aliases.get(t.path[0])
        if al is not None and al.kind == "alias" and getattr(al, "tparams", None) and not any(tp.holes for tp in al.tparams):
            want, got = len(al.tparams), len(t.groups[0])
            if want != got:
                self.err(line, f"`{t.path[0]}` takes {want} type argument{'s' if want != 1 else ''}, but {got} given")
            return
        d = self.tuples.get(t.path[0]) or self.enums.get(t.path[0])
        if d is None or not getattr(d, "tparams", None) or any(tp.holes for tp in d.tparams):
            return
        want, got = len(d.tparams), len(t.groups[0])
        if want != got:
            self.err(line, f"`{t.path[0]}` takes {want} type argument{'s' if want != 1 else ''}, but {got} given")

    def generic_call(self, fd, n, args, ats, extra):
        """The result type of a call to a generic function when it follows from the arguments: every argument for the same `T` has one type."""
        if extra or any(getattr(a, "label", None) or getattr(a, "mod", None) not in (None, "move") for a in args):
            return None
        bound, widths = {}, {}
        params = list(fd.params or [])
        vp = next((i for i, q in enumerate(params) if q.variadic), None)
        if vp is not None and vp == len(params) - 1 and params[vp].type.__class__ is TFn:     # `fs ...(A) -> A`: one type for all
            fts = [t for t, _c in ats[vp:] if t.__class__ is tuple and t and t[0] == "fn" and self.arity_known(t) and not self.has_unsettled(t)]
            if len(fts) == len(ats[vp:]) and len({(tuple(tshow(x) for x in t[1]), tshow(t[2])) for t in fts}) > 1:
                self.err(n.line, f"`{fd.name}` takes functions of one type, but these have different types: "
                         + ", ".join(tshow(t) for t in fts) + " (a chain of functions must each take and return the same type)")
                return None
        for p, a, (t, _c) in zip(params, args, ats):
            tp = self.bare_tparam(fd, p.type)
            if tp is None or t is None or t == ("secret",) and False:
                continue
            t = self.base(t)
            if t.__class__ is tuple and t[0] != "named":
                continue
            aw = tys.twt(t) or (self.int_wt(a.expr, self.cur_sc) if self.cur_sc is not None and getattr(a, "expr", None) is not None else None)
            if tp.name in bound:
                u = bound[tp.name]
                if u != t and not ({u, t} <= {"Int", "Float", "Decimal"}):
                    self.err(n.line, f"`{fd.name}` needs one type for `{tp.name}`, but it is given `{tshow(u)}` and `{tshow(t)}`")
                    return None
                if aw and widths.get(tp.name) and aw != widths[tp.name]:
                    self.err(n.line, f"`{fd.name}` needs one type for `{tp.name}`, but it is given `{widths[tp.name]}` and `{aw}`: convert one on purpose (`cast[{aw}](x)`)")
                    return None
            else:
                bound[tp.name] = t
                if aw:
                    widths[tp.name] = aw
        r = self.bare_tparam(fd, fd.ret)
        if r is not None and r.name in bound and not (bound[r.name] in ("Int", "Float", "Decimal")):
            nd = len(self.diags)
            self.structured_call(fd, n, args, ats, dict(bound))   # a `List[T]` or function parameter must agree with what `T` was fixed to
            if len(self.diags) > nd:
                return None
            return bound[r.name]
        return self.structured_call(fd, n, args, ats, dict(bound))

    def structured_call(self, fd, n, args, ats, seed=None):
        """Unify parameter types that mention a type parameter inside an application (`List[T]`, `Box[T]`, `(T) -> U`) with the
        arguments; report a clash, and give the return type with the parameters filled in."""
        keep = {tp.name for tp in fd.tparams or []}
        params = list(fd.params or [])
        if len(args) > len(params) or any(p.variadic for p in params):
            return None
        binds = dict(seed or {})          # what the bare `T` arguments fixed, so `List[T]` must agree with them
        singles = set()                 # a parameter used inside a type function keeps a literal argument's own type ("name", 3)
        for p in params:
            self.tapp_params(self.ty_of_type(p.type, 0, keep), singles, False)
        if fd.ret is not None:
            self.tapp_params(self.ty_of_type(fd.ret, 0, keep), singles, False)
        for p, a, (t, _c) in zip(params, args, ats):
            pt = self.ty_of_type(p.type, 0, keep)
            if pt.__class__ is not tuple or t is None:
                continue
            if pt[0] == "param":
                bt = self.base(t)
                if pt[1] in singles and bt in ("String", "Int") and _c is not None and bt != "Bool":
                    binds[pt[1]] = ("slit", _c) if bt == "String" else ("lit", _c)
                elif bt.__class__ is not tuple or bt[0] in ("app", "fn", "tup", "named"):
                    j = tys.join(binds.get(pt[1]), bt)
                    if j != "conflict":
                        binds[pt[1]] = j
                    elif bt.__class__ is str and binds.get(pt[1]).__class__ is str and not getattr(fd, "tparams", None) is None \
                            and not any(getattr(tp, "holes", None) for tp in fd.tparams or []):
                        self.err(n.line, f"`{fd.name}` needs one type for `{pt[1]}`, but `{p.name}` is a `{tshow(bt)}` where `{tshow(binds[pt[1]])}` was fixed by another argument")
                        return None
                continue
            bt0 = self.base(t)
            if bt0.__class__ is str and bt0 in self.SCAL and pt[0] in ("appv", "fn"):
                shown = tshow(pt) if pt[0] == "fn" else f"{pt[1]}[...]"
                self.err(n.line, f"mismatched types: `{p.name}` of `{fd.name}` is {'a function' if pt[0] == 'fn' else 'a type that takes a type argument'} (`{shown}`), found `{tshow(bt0)}`")
                return None
            if pt[0] == "app" and pt[1] == "Array" and len(pt) > 3 and bt0.__class__ is tuple and bt0[0] == "tup" and len(bt0) == 2 and bt0[1]:
                el = None
                for it in bt0[1]:
                    el = tys.join(el, self.base(it)) if it is not None else "conflict"
                    if el == "conflict":
                        break
                bt0 = ("app", "Array", (None if el == "conflict" else el,), len(bt0[1]))        # a literal `(1, 2)` is an array of size 2
                t = bt0
            hc = self.nominal_clash(pt, self.base(t))
            if hc is not None and not any(getattr(tp, "holes", None) for tp in fd.tparams or []):
                self.err(n.line, f"mismatched types: expected `{tshow(hc[0])}`, found `{tshow(hc[1])}` (in the argument for `{p.name}` of `{fd.name}`)")
                return None
            clash = tys.unify(pt, self.base(t), binds)
            if clash and any(getattr(tp, "holes", None) for tp in fd.tparams or []):
                return None                  # a partly applied type constructor (`Result[_, E]` for `M[_]`) isn't compared yet
            if clash and clash[0].__class__ is tuple and clash[0][0] == "app" and clash[1].__class__ is str:
                self.err(n.line, f"mismatched types: expected `{tshow(clash[0])}`, found `{tshow(clash[1])}` (in the argument for `{p.name}` of `{fd.name}`)")
                return None
            if clash:
                self.err(n.line, f"`{fd.name}` needs one type for its type parameters, but `{p.name}` gets `{tshow(t)}` where `{tshow(clash[0])}` was fixed by another argument"
                         if clash[0] is not None else f"mismatched types in call to `{fd.name}`")
                return None
            if not tys.compatible(tys.subst(pt, binds), t) and not (tys.params_in(pt) - set(binds)):
                self.err(n.line, f"mismatched types: expected `{tshow(tys.subst(pt, binds))}`, found `{tshow(t)}`")
                return None
        for tp in fd.tparams or []:                 # `where N > 0` on a size parameter whose size this call fixes
            sz = binds.get("#" + tp.name)
            if tp.where is not None and not sz.__class__ is int:
                sized = next((a.expr for p, a in zip(params, args) if p.type is not None and self.mentions_type(p.type, {"Array"})
                              and a.expr.__class__ is Name), None)
                who = f"the size of `{sized.name}`" if sized is not None else "the size"
                hint = f"give `{sized.name}` a sized type such as `{sized.name}: Array[Int][3]`" if sized is not None else "give the argument a sized type such as `Array[Int][3]`"
                self.warn_unverified(n.line, f"`{fd.name}` needs `{tp.name}` to satisfy its `where` constraint, but {who} is not known here; "
                                             f"{hint} to check this at compile time instead of runtime.")
            if tp.where is not None and sz.__class__ is int:
                if const_eval(tp.where, {tp.name: sz}) is False:
                    self.err(n.line, f"this call to `{fd.name}` gives `{tp.name}` the size {sz}, which fails its `where` constraint")
        ret = self.ty_of_type(fd.ret, 0, keep) if fd.ret is not None else None
        if ret is None:
            return None
        if ret.__class__ is tuple and ret[0] == "param":
            return binds.get(ret[1])
        if ret.__class__ is tuple and ret[0] in ("app", "fn", "tup", "appv", "tapp", "qty"):
            return tys.subst(ret, binds)
        return ret if not tys.params_in(ret) else None

    def nominal_clash(self, pt, act):
        """(expected, found) for the first place two applications of the program's own types name different types
        (`Ep[Send[T, S]]` against `Ep[End]`), even when type parameters are still unbound; None when nothing clashes."""
        own = lambda h: h in self.tuples or h in self.enums
        head = lambda t: t[1] if t.__class__ is tuple and t[0] in ("app", "named") and len(t) > 1 else None
        hp, ha = head(pt), head(act)
        if hp is None or ha is None:
            return None
        if hp != ha:
            return (pt, act) if own(hp) and own(ha) else None
        if pt[0] != "app" or act[0] != "app" or len(pt[2]) != len(act[2]):
            return None
        for x, y in zip(pt[2], act[2]):
            if self.nominal_clash(x, y) is not None:
                return (pt, act)
        return None

    def tapp_params(self, t, out, inside):
        """Collect the type parameters that appear inside a type-function application."""
        if t.__class__ is not tuple:
            return
        if t[0] == "param" and inside:
            out.add(t[1])
        for x in t[1:]:
            if x.__class__ is tuple:
                if x and x[0].__class__ is str and x[0] in ("param", "app", "tapp", "tup", "fn", "spread", "appv"):
                    self.tapp_params(x, out, inside or t[0] == "tapp")
                else:
                    for y in x:
                        self.tapp_params(y, out, inside or t[0] == "tapp")

    def generic_tuple(self, td, n, args, ats):
        """`Box(v: 1)`: unify the field types with the arguments, giving `Box[Int]`; a field that clashes is an error."""
        keep = {tp.name for tp in td.tparams}
        fields = list(td.fields or [])
        binds, i = {}, 0
        for a, (t, c) in zip(args, ats):
            if getattr(a, "mod", None) == "spread":
                return None
            if a.label is not None:
                f = next((f for f in fields if f.name == a.label), None)
            else:
                f = fields[i] if i < len(fields) else None
                i += 1
            if f is None:
                continue
            ft = self.ty_of_type(f.type, 0, keep)
            clash = tys.unify(ft, self.base(t), binds)
            if clash:
                grown = self.union_of_children(td, [self.base(x[0]) for x in ats])
                if grown is not None:
                    return grown if grown != "many" else None
                self.err(n.line, f"mismatched types in `{td.name}(...)`: field `{f.name}` expects `{tshow(clash[0])}`, found `{tshow(clash[1])}`")
                return None
        return ("app", td.name, tuple(binds.get(tp.name) for tp in td.tparams))

    def union_of_children(self, td, arg_types):
        """`Mul(Lit(3), Add(...))` where the children are different types: a tuple with one type parameter whose children are the members of
        a union type that lists `Mul[Union]` (an open data type, Guide 24n) is a `Mul[Union]`.  The union that fits every argument; "many"
        when several unions fit (the expected type decides, and the checker leaves the call unchecked); None when none does."""
        if len(td.tparams or []) != 1:
            return None
        found = []
        for name, al in self.aliases.items():
            if al.kind != "union" or al.tparams or al.type.__class__ is not TUnion:
                continue
            mem = [m for m in al.type.members if m.__class__ is TName and m.path[-1] == td.name and m.groups and len(m.groups[0]) == 1
                   and m.groups[0][0].__class__ is TName and m.groups[0][0].path == [name]]
            if not mem:
                continue
            heads = {x.split("[")[0].split(".")[-1] for x in (self.union_members(TName([name], [])) or [])}
            ok = True
            for t in arg_types:
                h = t[1] if t.__class__ is tuple and t[0] in ("named", "app") else t if isinstance(t, str) else None
                if h is None or str(h).split(".")[-1] not in heads:
                    ok = False
            if ok:
                found.append(name)
        if not found:
            return None
        if len(found) > 1:
            return "many"
        return ("app", td.name, (self.ty_of_type(TName([found[0]], [])),))

    def check_tuple_args(self, td, args, ats, line):
        fields = {f.name: f for f in td.fields or []}
        pos = [f for f in td.fields or []]
        if not getattr(td, "spread", None) and not any(getattr(f, "name", None) in (None, "...") for f in pos) \
                and not any(getattr(a, "mod", None) for a in args) and not any(x.__class__ in (PH, Slot) for x in (getattr(a, "expr", None) for a in args)) \
                and not (len(args) == 1 and args[0].label is None
                         and not (ats and (ats[0][0] in INTS or ats[0][0] in ("String", "Bool", "Float", "Char", "Decimal")))):   # one bare argument may be a tuple to unpack, but a plain number or string cannot
            unlabeled = [a for a in args if a.label is None]
            covered = {a.label for a in args if a.label is not None} | {f.name for f in pos[:len(unlabeled)]}
            need = [f.name for f in pos if getattr(f, "default", None) is None and f.name not in covered]
            if need:
                self.err(line, f"`{td.name}` needs a value for " + ", ".join(f"`{x}`" for x in need))
            elif len(unlabeled) > len(pos):
                self.err(line, f"`{td.name}` has {len(pos)} field{'s' if len(pos) != 1 else ''}, but {len(unlabeled)} values are given")
        if pos and all(getattr(f, "name", 0) is None for f in pos) and not any(getattr(a, "mod", None) or a.label is not None for a in args) \
                and not any(x.__class__ in (PH, Slot) for x in (getattr(a, "expr", None) for a in args)) and len(args) != len(pos):
            one = ats[0][0] if len(args) == 1 and ats else None
            if not (one.__class__ is tuple and one[0] in ("tup", "named")):         # one bare tuple may be unpacked into the fields
                self.err(line, f"`{td.name}` has {len(pos)} field{'s' if len(pos) != 1 else ''}, but {len(args)} value{'s' if len(args) != 1 else ''} {'are' if len(args) != 1 else 'is'} given")
        i = 0
        spread = False
        for a, (t, c) in zip(args, ats):
            if getattr(a, "mod", None) == "spread":
                spread = True                      # `P(...p, age: 31)`: the names after the spread must still be fields
                continue
            if a.label is not None:
                f = fields.get(a.label)
                if f is None:
                    self.err(line, f"`{td.name}` has no field `{a.label}`")
                    continue
            else:
                if spread or i >= len(pos):
                    return
                f = pos[i]
                i += 1
            self.compat(self.ty_of_type(f.type), t, c, line)
            if f.type.__class__ is TFn and not getattr(td, "tparams", None):
                self.check_stored_type(t, self.ty_of_type(f.type), line)
            if getattr(a, "expr", None) is not None and not getattr(td, "tparams", None):
                self.tag_value(a.expr, f.type, t)
                self.tag_declared(a.expr, f.type)
            if getattr(a, "expr", None).__class__ is Lambda and f.type.__class__ is TFn and not getattr(td, "tparams", None) \
                    and self.cur_sc is not None and not self.type_mentions_param(f.type):
                self.check_stored_closure(a.expr, self.cur_sc, line, self.ty_of_type(f.type))

    def hidden_foreign_param(self, p):
        """A foreign parameter the caller does not supply: a length filled in by the call, or an out-handle."""
        d = p.default
        if d is not None and d.__class__ is Call and d.fn.__class__ is Name and d.fn.name in ("len", "size_of"):
            return True
        if p.type.__class__ is TName and p.type.path[-1] == "UserData":
            return True
        return p.mod == "ref" and p.type.__class__ is TName and p.type.path[-1] in self.handle_types

    def check_call(self, fd, n, args, ats, extra):
        params = list(fd.params or [])
        if any(p.variadic for p in params) and not extra and n.trailing is None and len(args) > 1 and all(hasattr(a, "expr") for a in args):
            fts_ = [t for t, _c in ats if t.__class__ is tuple and t and t[0] == "fn" and self.arity_known(t) and not self.has_unsettled(t)]
            if len(fts_) == len(ats) and len({(tuple(tshow(x) for x in t[1]), tshow(t[2])) for t in fts_}) > 1:
                self.err(n.line, f"`{fd.name}` takes functions of one type, but these have different types: "
                         + ", ".join(tshow(t) for t in fts_) + " (a chain of functions must each take and return the same type)")
        if extra and params and params[0].name == "self" and n.fn.__class__ is Field:
            rr = getattr(n, "ref_recv", None)
            if params[0].mod == "ref" and not rr:
                self.err(n.line, f"`{fd.name}` changes its receiver: write `ref {self.arg_name(n.fn.obj) if hasattr(self, 'arg_name') else 'x'}.{fd.name}(...)`")
            elif rr and params[0].mod != "ref":
                self.err(n.line, f"`{fd.name}` does not take `ref self`; drop the `ref`")
        if id(fd) in self.foreign_ids:
            params = [p for p in params if not self.hidden_foreign_param(p)]
        if any(p.mod == "using" for p in params):
            self.check_using_args(fd, n, args)
            if not getattr(fd, "tparams", None) and not extra and n.trailing is None and len(args) <= len(params) \
                    and not any(p.variadic for p in params) and not any(getattr(a, "label", None) or getattr(a, "mod", None) in ("ref", "move", "spread") or (a.expr is not None and (
                    a.expr.__class__ in (PH, Slot) or self.has_ph(a.expr))) for a in args):
                for q, a, (t, c) in zip(params, args, ats):           # the written arguments still fit their parameters (`retry("x", using)`)
                    if q.mod is None and a.expr is not None and getattr(a, "mod", None) is None and q.type is not None and t is not None:
                        qt = self.ty_of_type(q.type)
                        if qt is not None and not self.has_unsettled(qt) and not self.has_unsettled(t):
                            self.compat(qt, t, c, n.line)
            if not any(a.mod == "spread" or a.expr.__class__ in (PH, Slot) for a in args if hasattr(a, "expr")) \
                    and not any(p.variadic for p in params):
                k = sum(1 for a in args if not a.label) + extra         # positional arguments fill the leading parameters
                named = {a.label for a in args if a.label}
                for q in params[k:]:
                    if q.mod == "using" and q.name and q.name not in named and q.default is None:
                        self.check_using_param(q, getattr(self, "cur_sc", None), n.line)     # left out: the value comes from the scope
            return self.ret_of(fd), None
        if any(a.mod == "spread" or a.expr.__class__ in (PH, Slot) for a in args if hasattr(a, "expr")):
            return self.ret_of(fd), None
        if any(p.variadic for p in params) or any(self.has_ph(a.expr) for a in args):
            vi = next((j for j, q in enumerate(params) if q.variadic), None)
            if vi is not None and vi == len(params) - 1 and not extra and n.trailing is None \
                    and not any(a.label or a.mod for a in args) and all(q.mod is None for q in params):
                for i, (a, (t, c)) in enumerate(zip(args, ats)):          # each argument must fit its parameter, or the variadic's element type
                    q = params[min(i, vi)]
                    if q.type is not None and not self.has_ph(a.expr):
                        self.compat(self.ty_of_type(q.type), t, c, n.line)
            return self.ret_of(fd), None
        given = len(args) + extra + (1 if n.trailing is not None else 0)
        required = [p for p in params if p.default is None]
        if given == 1 and len(params) > 1 and not (len(ats) == 1 and ats[0][0] in self.SCAL and not extra):
            return self.ret_of(fd), None        # may be an inferred tuple unpack
        if given > len(params) or (given < len(required) and not any(a.label for a in args)):
            self.err(n.line, f"`{fd.name}` takes {len(params)} argument{'s' if len(params) != 1 else ''}, but {given} given")
            return self.ret_of(fd), None
        byname = {p.name: p for p in params}
        for a in args:
            if a.label and a.label not in byname and not any(q.name == "self" for q in params):
                self.err(n.line, f"`{fd.name}` has no parameter named `{a.label}`" + (f" (its parameters are {', '.join('`'+q.name+'`' for q in params)})" if params else ""))
        if any(a.label for a in args) and n.trailing is None:
            npos = sum(1 for a in args if not a.label) + extra
            covered = {a.label for a in args if a.label} | {q.name for q in params[:npos]}
            miss = [q.name for q in params if q.default is None and q.name not in covered]
            if miss and all(a.label in byname for a in args if a.label):
                self.err(n.line, f"`{fd.name}` needs a value for " + ", ".join(f"`{x}`" for x in miss))
        seen_label = False
        refs = []
        for i, a in enumerate(args):
            if a.label:
                seen_label = True
                k = next((j for j, q in enumerate(params) if q.name == a.label), None)
                if k is not None and k < sum(1 for b in args[:i] if not b.label) and not extra:
                    self.err(n.line, f"parameter `{a.label}` of `{fd.name}` is given twice: once by position and once by name")
            elif seen_label:
                self.err(n.line, "a positional argument cannot follow a named one")
            if a.mod == "ref":
                if a.expr.__class__ is not Name:
                    self.err(n.line, "the argument after `ref` must be a bare name, not an expression")
                elif a.expr.name in refs:
                    self.err(n.line, f"`{a.expr.name}` is passed by `ref` twice in one call")
                else:
                    refs.append(a.expr.name)
        for i, (a, (t, c)) in enumerate(zip(args, ats)):
            rest = self.pipe_rest.get(id(n)) if extra else None
            p = byname.get(a.label) if a.label else (params[i + (0)] if i < len(params) and not extra else (rest[i] if rest and i < len(rest) else None))
            if p is None:
                continue
            if p.mod == "ref" and a.mod != "ref":
                self.err(n.line, f"parameter `{p.name}` is `ref`; write `ref {self.arg_name(a)}`")
            elif a.mod == "ref" and p.mod != "ref":
                self.err(n.line, f"parameter `{p.name}` is not `ref`; drop the `ref`")
            if id(fd) in self.foreign_ids and p.type.__class__ is TName and p.type.path[-1] == "Events" \
                    and a.expr.__class__ is not Move and a.mod != "move":
                self.err(n.line, f"parameter `{p.name}` is kept by the library; write `move {self.arg_name(a)}`")
            if p.type is not None:
                if not (self.cur_sc is not None and self.width_assign(a.expr, self.cur_sc, p.type, n.line, t)):
                    self.compat(self.ty_of_type(p.type), t, c, n.line)
                if p.type.__class__ is TName and p.type.path[-1] in self.FIT and isinstance(c, int) and not isinstance(c, bool) \
                        and p.type.path[-1] not in self.tuples and p.type.path[-1] not in self.aliases:
                    r = self.FIT[p.type.path[-1]]
                    if not r[0] <= c <= r[1]:
                        self.err(n.line, f"the constant {c} does not fit `{p.type.path[-1]}`, the type of parameter `{p.name}`")
        tr = self.trail_ty.get(id(n)) if n.trailing is not None else None
        if tr is not None and tr[0] is not None:
            rest = self.pipe_rest.get(id(n)) if extra else (params if len(params) == len(args) + 1 else None)
            k = len(args)
            if rest and k < len(rest) and rest[k].type is not None and not any(a.label for a in args):
                self.compat(self.ty_of_type(rest[k].type), tr[0], tr[1], n.line)       # a trailing lambda fills the last parameter left
        return self.ret_of(fd), None

    def arg_name(self, a):
        e = a.expr
        return e.name if e.__class__ is Name else "x"

    def has_ph(self, e):
        return any(x.__class__ in (PH, Slot) for x in self.iter_nodes(e))

    def ret_of(self, fd):
        return self.ty_of_type(fd.ret)

    def e_Pipe(self, n, sc):
        lt = self.ev(n.l, sc)[0]
        st = n.stage
        if id(n.l) in self.mixed_lits and not (st.__class__ is Call and st.fn.__class__ is Name and (st.fn.name in self.fns or sc.find(st.fn.name) is not None)) \
                and not (st.__class__ is Name and st.name in self.fns):
            self.settle_mixed(n.l, None)                    # `List(1, "x") |> map(f)`: a library stage takes no union, so the elements must agree
        if st.__class__ is Call:
            self.pipe_ty = lt
            r = self.e_Call(st, sc, extra=1)
            self.pipe_ty = None
            return r
        if st.__class__ is Name and sc.find(st.name) is None and st.name not in self.tuples and st.name not in self.cases \
                and not any(k[1] == st.name for k in self.methods):
            ft = self.fn_value_type(st.name)             # `s |> size`: a plain declared function called with the piped value
            if ft is not None and len(ft[1]) == 1:
                if lt is not None and ft[1][0] is not None:
                    self.compat(ft[1][0], lt, None, n.line)
                return ft[2], None
        from .pexpr import contains_ph
        if st.__class__ not in (Name, Lambda, Field) and contains_ph(st):
            self.err(n.line, "`_` only builds a function inside a call's argument list, so it can't stand alone after `|>`: "
                     "write the function out, `x |> ((v) -> v + 1)()`")
            return None, None
        stt = self.ev(st, sc)[0]
        if stt is not None and (stt in INTS or stt in ("String", "Bool", "Float", "Char", "Decimal", "Unit")
                                or (stt.__class__ is tuple and stt[0] in ("app", "tup", "bounded") and stt[0] != "fn")):
            self.err(n.line, f"`|>` pipes into a function, and this is a `{tshow(stt)}`")
        return None, None

    # ------------------------------------------------------------ declarations
    def has_open_tuple(self, t):
        if t.__class__ is TTuple:
            return any(lab == "..." and ft is None for lab, ft in t.items) or any(ft is not None and self.has_open_tuple(ft) for _l, ft in t.items)
        if t.__class__ is TName:
            return any(self.has_open_tuple(x) for g in t.groups or [] for x in (g if isinstance(g, (list, tuple)) else [g]))
        return False

    def check_open_tuple(self, t, line, what):
        """`(name String, ...)` as a parameter: every field is named, and the `...` is last."""
        if t.__class__ is not TTuple or not self.has_open_tuple(t):
            return
        fields = [(lab, ft) for lab, ft in t.items if not (lab == "..." and ft is None)]
        if any(lab is None for lab, _ft in fields) or not t.items or not (t.items[-1][0] == "..." and t.items[-1][1] is None):
            self.err(line, "an open tuple type names its fields and ends with `...`: `(name String, age Int, ...)`")
        if not fields:
            self.err(line, "an open tuple type needs at least one field: `(name String, ...)`")

    def check_pattern_fn(self, n):
        """`pattern fn Name(.., value T) Option[U]`: a capitalized name that is not a type or a case, at least one parameter (the value
        matched is the last), and an `Option` result: `Some(payload)` is a match, `None` is not."""
        nm = n.name
        if not nm[:1].isupper():
            self.err(n.line, f"a `pattern fn` is written like a constructor in a pattern, so its name starts with a capital letter: `{nm[:1].upper() + nm[1:]}`")
        elif nm in self.cases or nm in self.tuples or nm in self.enums or nm in self.aliases or nm in BASIC_TYPE_NAMES:
            self.err(n.line, f"`{nm}` is already the name of a type or a case, so a pattern could not tell them apart: pick another name for the `pattern fn`")
        if not n.params:
            self.err(n.line, f"`pattern fn {nm}` needs a parameter: the value being matched (the last one)")
        if n.ret is None or not (n.ret.__class__ is TName and n.ret.path == ["Option"] and n.ret.groups and len(n.ret.groups[0]) == 1):
            self.err(n.line, f"`pattern fn {nm}` must return an `Option`: `Some(payload)` when the value fits, `None` when it does not")
        if any(q.variadic or q.mod for q in n.params or []):
            self.err(n.line, f"the parameters of `pattern fn {nm}` are plain values (no `ref`, `move` or `...`)")

    def e_FnDecl(self, n, sc):
        later, self._later = self._later, False         # a later clause of a function takes the first clause's return type
        if n.body is None and "forward" in (n.flags or ()) and self.fns.get(n.name) and self.fns[n.name][0] is n:
            self.err(n.line, f"`forward fn {shown_signature(n)}` is never defined: write the function with its body later in the file")
        if "pattern" in (n.flags or ()):
            self.check_pattern_fn(n)
        for q_ in n.params or []:
            self.check_open_tuple(q_.type, n.line, "parameter")
        if n.ret is not None and self.has_open_tuple(n.ret):
            self.err(n.line, "an open tuple type (`(name String, ...)`) can only be the type of a parameter: a result has to say exactly which fields it has")
        inner = Sc(sc)
        inner.fnb = True
        sess_start = len(SESS["vars"])
        for tp_ in n.tparams or []:
            self.check_iface_names(tp_.bounds or [], n.line, f" in the bound of `{tp_.name}`")
        seen_params = set()
        for p_ in n.params or []:
            if p_.name and p_.name != "_" and p_.name in seen_params:
                self.err(n.line, f"`{n.name}` has two parameters called `{p_.name}`")
            seen_params.add(p_.name)
        for p_ in n.params or []:
            if p_.mod == "using" and p_.type is not None and self.is_res_type(p_.type):
                self.err(n.line, f"parameter `{p_.name}` of `{n.name}` is a resource type, and a resource can't be injected with `using` (it has one owner: pass it, or `move` it)")
        saved_fn, self.cur_fn = getattr(self, "cur_fn", None), n
        saved = (self.fn_ret, self.fn_tparams, self.loop_depth, self.exit_ctx, self.moved, self.tp_vars)
        self.tp_vars = {}
        saved_any, self.any_params = self.any_params, {}
        saved_decl, self.tp_decl = self.tp_decl, {t.name: t for t in (n.tparams or [])}
        impl_tps = getattr(self, "impl_tps", ())
        self.fn_tparams = tuple(t.name for t in (n.tparams or [])) + tuple(x for x in impl_tps if x not in {t.name for t in (n.tparams or [])})
        self.loop_depth, self.exit_ctx, self.moved = 0, False, {}
        for tp in n.tparams or []:
            inner.vars[tp.name] = Var(None, False, 0)
        for p in n.params or []:
            res = self.is_res_type(p.type)
            if p.name:
                pty = self.ty_of_type(p.type)
                if p.name == "self" and p.type is None and getattr(self, "impl_gadt", None) is not None:
                    pty = self.ty_of_type(self.impl_gadt)          # `self` of a method in `impl[T] Value[T]`: a `Value[T]` that `when self` can refine
                if p.type.__class__ is TAny and self.any_names(p.type) and not p.variadic:
                    self.any_params[p.name] = ("any", self.any_names(p.type), f"{p.name}@{n.line}", self.any_keys(p.type))
                elif pty.__class__ is tuple and pty[0] in ("named", "app"):
                    self.any_params[p.name] = pty
                if p.variadic:
                    from .values import GC
                    pty = ("app", "List" if GC[0] else "Array", (pty,))       # inside the body, `...T` is an Array of T (a List in moxie/gc)
                inner.vars[p.name] = Var(pty, res, 0)
                if p.mod == "using":
                    if inner.usings is None:
                        inner.usings = {}
                    inner.usings[p.name] = pty
                if self.big_key(p.type):
                    inner.vars[p.name].inttype = self.big_key(p.type)
                elif p.type.__class__ is TName and len(p.type.path) == 1 and p.type.path[0] in self.FIT and p.type.path[0] not in self.tuples \
                        and p.type.path[0] not in self.aliases:
                    inner.vars[p.name].inttype = p.type.path[0]
                inner.vars[p.name].elwt = self.elem_wt_of(p.type)
                if self.any_params.get(p.name, (None,))[0] == "any":
                    self.any_vars[inner.vars[p.name]] = self.any_params[p.name]
                if p.type is not None:
                    self.var_node[inner.vars[p.name]] = p.type
                um = self.union_members(p.type)
                if um is not None and not res:
                    self.union_vars[inner.vars[p.name]] = um
                tp = self.bare_tparam(n, p.type)
                if tp is not None:
                    self.tp_vars[inner.vars[p.name]] = tp
            if p.pat is not None:
                self.bind_pat(p.pat, inner)
            self.ev(p.default, inner)
            self.check_type_arity(p.type, n.line)
        for nm in n.locals or []:
            inner.vars[nm] = Var(None, False, 0)
        saved_ifacts, self.ifacts = self.ifacts, []
        self.rf_enter_fn(n, inner)
        saved_rf = self.rf_begin_fn(n)
        self.fn_ret = self.ty_of_type(n.ret) if n.ret is not None else None
        self.in_fiber = False
        self.check_type_arity(n.ret, n.line)
        if n.ret is None and not later and n.body is not None and n.alias is None and id(n) not in self.foreign_ids:
            self.err(n.line, f"function '{n.name}' has no return type: write it after the parameters, and write Unit if it returns nothing")
        if not later and n.body is not None and n.alias is None and id(n) not in self.foreign_ids:
            for p in n.params or []:
                if p.name and p.type is None and p.name != "self":
                    self.err(n.line, f"parameter '{p.name}' of function '{n.name}' has no type: write it after the name, as in `{p.name}: Int`")
        if n.alias is not None:
            self.ev(n.alias, inner)
        elif n.body is not None:
            if n.guard is not None:
                self.ev(n.guard, inner)
            self.tail_whens = self.when_tails(n.body)
            self.expect_union(n.body, n.ret)
            for te in self.tails_all(n.body):
                if n.ret is not None and te.__class__ in (Call, TupleE):
                    self.lit_fit(te, n.ret, n.line, False)
            for te in self.value_tails(n.body):
                self.note_expected(te, self.fn_ret)
                self.has_expect(te, n.ret)
            rb = n.body.e if n.body.__class__ is ExprStmt else n.body
            if rb.__class__ is not Block and self.rf_is_exit(rb):
                self.rf_exit(rb, inner)
            t, c = self.ev(n.body, inner)
            self.check_tail(n.body, inner)
            tail = n.body.stmts[-1] if n.body.__class__ is Block and n.body.stmts else n.body
            tail = tail.e if tail.__class__ in (ExprStmt, Return) else tail
            if n.ret is not None and tail.__class__ in (Name, Call, Binary, Unary):
                self.width_assign(tail, inner, n.ret, n.line)      # the value a function returns narrows only by a `cast`, as elsewhere
            self.tag_tails(n)
            self.check_tailrec(n, "tailrec" in (n.flags or ()))        # any function: a self-call in tail position runs as a loop
        if SESS["on"]:
            self.check_endpoints_finished(n, sess_start)
        self.fn_ret, self.fn_tparams, self.loop_depth, self.exit_ctx, self.moved, self.tp_vars = saved
        self.ifacts = saved_ifacts
        self.rf_end_fn(saved_rf)
        self.any_params = saved_any
        self.cur_fn = saved_fn
        self.tp_decl = saved_decl
        return None, None

    def check_endpoints_finished(self, n, start):
        self.check_endpoints_in(start, n.line)

    def check_endpoints_in(self, start, fline):
        """Session endpoints still held where their scope ends: the conversation was dropped before `End` (or `End` was reached and
        never `finish`ed).  An endpoint that was passed on, or used up by a step, is gone and is not reported."""
        vs = SESS["vars"][start:]
        del SESS["vars"][start:]
        seen = set()
        for v in vs:
            if v in self.moved or v in seen or v in SESS["escaped"]:
                continue
            seen.add(v)
            nm, line = SESS["names"].get(v, (None, fline))
            s = v.ty[2][0] if v.ty[2] else None
            who = f"`{nm}`" if nm else "a session endpoint"
            if s.__class__ is tuple and len(s) > 1 and (s[1] == "End" or str(s[1]).endswith(".End")):
                self.err(line, f"{who} reached the end of its protocol but is never finished: call `finish({nm or '...'})`")
            else:
                self.err(line, f"{who} is dropped before its protocol is finished: it still has {tshow(s)} to go (every step must be taken, or the endpoint handed on)")

    def has_wants(self, fd):
        """The `Has[X]` bounds of a generic function's type parameters: {param name: [X written as text]}."""
        out = {}
        for tp in fd.tparams or []:
            for b in tp.bounds or []:
                if _tn(b) == "Has" and b.groups and b.groups[0]:
                    out.setdefault(tp.name, []).extend(self.type_node_text(x) for x in b.groups[0])
        return out

    def union_name_of(self, ty):
        if ty.__class__ is TName and len(ty.path) == 1 and not ty.groups and self.union_members(ty) is not None:
            return ty.path[0]
        if ty.__class__ is tuple and len(ty) >= 2 and isinstance(ty[1], str) and ty[0] in ("named", "unionv"):
            return ty[1]
        return None

    def check_has(self, fd, name, line, who=None):
        """`U Has[X]` bound to the union `name`: the union must list every `X` (with `U` read as `name`)."""
        ms = self.union_members(TName([name], []))
        if ms is None:
            return
        norm = lambda t: t.replace(" ", "")
        have = {norm(m) for m in ms}
        for u, xs in self.has_wants(fd).items():
            for x in xs:
                want = re.sub(r"\b%s\b" % re.escape(u), name, x)
                if norm(want) not in have:
                    self.err(line, f"`{name}` has no `{want}`, which `{fd.name}` needs of `{u}` (`{u} Has[{x}]`): add it to the union")

    def union_bases(self, tx):
        """The base names of the members of a declared union type, generic or not (`Say[A] | Ask[A]` gives {Say, Ask}), else None."""
        a = self.aliases.get(tx.path[0])
        if a is None or a.kind != "union":
            return None
        ms = a.type.members if a.type.__class__ is TUnion else [a.type]          # a union of one member is that member
        return {m.path[-1] for m in ms if m.__class__ is TName}

    def has_expect_ctor(self, e, ty):
        """`p freer.Prog[OnlyAsk, Unit] = say("hi")` where `fn say[C[_] Has[Say]](t String) freer.Prog[C, Unit]`: the union written where
        the callee has the constructor parameter `C` must list `Say`.  True when `ty` was of this shape (checked or not)."""
        if ty.__class__ is not TName or not ty.groups or e.__class__ is not Call or e.fn.__class__ is not Name \
                or len(self.fns.get(e.fn.name, ())) != 1:
            return False
        fd = self.fns[e.fn.name][0]
        rt = fd.ret
        if rt.__class__ is not TName or not rt.groups or rt.path[-1] != ty.path[-1] or len(rt.groups) != len(ty.groups):
            return False
        wants = self.has_wants(fd)
        done = False
        for rg, tg in zip(rt.groups, ty.groups):
            for rx, tx in zip(rg, tg):
                if rx.__class__ is TName and len(rx.path) == 1 and not rx.groups and rx.path[0] in wants \
                        and tx.__class__ is TName and len(tx.path) == 1 and not tx.groups and self.union_bases(tx) is not None:
                    done = True
                    have = self.union_bases(tx)
                    for x in wants[rx.path[0]]:
                        if x.split("[")[0].strip() not in have:
                            self.err(e.line, f"`{tx.path[0]}` has no `{x}`, which `{fd.name}` needs of `{rx.path[0]}` (`{rx.path[0]} Has[{x}]`): add it to the union")
        return done

    def has_expect(self, e, ty, depth=0):
        """`x Full = add(lit(1), lit(2))`: a call of a generic function whose result is a bare `U Has[...]`, wanted as the union `Full`
        by a binding or a result type, needs `Full` to hold what the bounds name; so do the arguments that are `U` themselves."""
        if self.has_expect_ctor(e, ty):
            return
        name = self.union_name_of(ty)
        outer = ty.path[0] if ty.__class__ is TName and len(ty.path) == 1 and not ty.groups and ty.path[0] in getattr(self, "fn_tparams", ()) else None
        if (name is None and outer is None) or depth > 8:
            return
        if e.__class__ is Pipe:
            return
        if outer is not None and e.__class__ is Call and e.fn.__class__ is GenApp and e.fn.base.__class__ is Name \
                and (e.fn.base.name in self.tuples or e.fn.base.name in self.enums) and e.fn.groups and e.fn.groups[0] \
                and getattr(self, "cur_fn", None) is not None and self.has_wants(self.cur_fn).get(outer):
            text = f"{e.fn.base.name}[{', '.join(self.type_node_text(g) for g in e.fn.groups[0])}]"
            held = {x.replace(" ", "") for x in self.has_wants(self.cur_fn)[outer]}
            if text.replace(" ", "") not in held:
                self.err(e.line, f"`{outer}` is only known to hold what its `Has` bounds name, but this is a `{text}`: write `{outer} Has[{text}]`")
            return
        if e.__class__ is not Call or e.fn.__class__ is not Name or e.fn.name not in self.fns or len(self.fns[e.fn.name]) != 1:
            return
        fd = self.fns[e.fn.name][0]
        rt = fd.ret
        if not fd.tparams or rt.__class__ is not TName or len(rt.path) != 1 or rt.groups or rt.path[0] not in self.has_wants(fd):
            return
        u = rt.path[0]
        if outer is not None:
            held = {x.replace(" ", "") for x in self.has_wants(self.cur_fn).get(outer, [])}
            for x in self.has_wants(fd)[u]:
                want = re.sub(r"\b%s\b" % re.escape(u), outer, x)
                if want.replace(" ", "") not in held:
                    self.err(e.line, f"`{outer}` is not known to have `{want}`, which `{fd.name}` needs: write `{outer} Has[{want}]`")
        else:
            self.check_has(fd, name, e.line)
        for prm, a in zip([q for q in fd.params or [] if getattr(q, "name", None) != "self"], e.args or []):
            if hasattr(a, "expr") and prm.type.__class__ is TName and prm.type.path == [u] and not prm.type.groups:
                self.has_expect(a.expr, ty, depth + 1)

    def note_expected(self, e, ty):
        """`xs |> sum()` where the result is wanted as `Float`: if the element type was not seen, an empty stream still sums to
        that type's zero."""
        from .values import SUM_ELEM
        t = self.base(ty) if ty is not None else None
        name = t if t.__class__ is str and t in ("Int", "Float", "Decimal", "String") else \
            (t[1] if t.__class__ is tuple and t[0] == "named" and (t[1] in self.tuples or t[1] in self.enums) else None)
        if name is None:
            return
        if e.__class__ is Pipe:
            e = e.stage
        if e.__class__ is Call and (e.fn.__class__ is Name or e.fn.__class__ is Field) and e.fn.name in ("sum", "product") \
                and id(e) not in SUM_ELEM:
            SUM_ELEM[id(e)] = name

    def value_tails(self, e, out=None):
        """The expressions whose value is the value of `e`: the last expression of a block, every branch of an `if` or `when`."""
        out = [] if out is None else out
        c = e.__class__
        if c is ExprStmt:
            self.value_tails(e.e, out)
        elif c is Block:
            s = e.stmts or []
            if s and s[-1].__class__ is ExprStmt:
                self.value_tails(s[-1].e, out)
        elif c is IfE and e.else_ is not None:
            for _, b in e.branches:
                self.value_tails(b, out)
            self.value_tails(e.else_, out)
        elif c is WhenE:
            for a in e.arms or []:
                self.value_tails(a.body, out)
        else:
            out.append(e)
        return out

    def when_tails(self, e, out=None):
        """The ids of the `when` expressions in tail position of a function body: their arms' values are the function's result."""
        out = set() if out is None else out
        c = e.__class__
        if c is ExprStmt:
            self.when_tails(e.e, out)
        elif c is Block:
            s = e.stmts or []
            if s and s[-1].__class__ is ExprStmt:
                self.when_tails(s[-1].e, out)
        elif c is IfE and e.else_ is not None:
            for _, b in e.branches:
                self.when_tails(b, out)
            self.when_tails(e.else_, out)
        elif c is WhenE and e.scrut is not None:
            out.add(id(e))
            for a in e.arms or []:
                self.when_tails(a.body, out)
        return out

    def check_tailrec(self, n, strict=True):
        """`tailrec fn`: every call to the function itself must be in tail position.  Any other function gets the same loop for the
        self-calls that are in tail position (the language runs a tail call in constant stack), and no error for the rest."""
        if not strict and ("fiber" in (n.flags or ()) or getattr(n, "name", None) is None):
            return
        ok = set()

        def mark(e):
            c = e.__class__
            if c is ExprStmt:
                mark(e.e)
            elif c is Block:
                s = e.stmts or []
                if s:
                    last = s[-1]
                    if last.__class__ is ExprStmt:
                        mark(last.e)
                    elif last.__class__ is Return and last.e is not None:
                        mark(last.e)
                    elif last.__class__ is ElseLet:
                        pass
                for st in s:
                    if st.__class__ is Return and st.e is not None:
                        mark(st.e)
                    elif st.__class__ is ElseLet and st.else_ is not None:
                        mark(st.else_)
            elif c is IfE:
                for _, b in e.branches:
                    mark(b)
                if e.else_ is not None:
                    mark(e.else_)
            elif c is WhenE:
                for a in e.arms or []:
                    mark(a.body)
            elif c is Call:
                ok.add(id(e))
        mark(n.body)
        bad = []
        selfcalls = []

        def walk(x):
            if isinstance(x, N):
                if x.__class__ is Call and x.fn.__class__ is Name and x.fn.name == n.name:
                    selfcalls.append(x)
                if x.__class__ is Call and x.fn.__class__ is Name and x.fn.name == n.name and id(x) not in ok:
                    bad.append(x)
                for f in x._fields:
                    walk(getattr(x, f, None))
            elif isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
        walk(n.body)
        if strict:
            for b in bad:
                self.err(b.line or n.line, f"`{n.name}` is marked `tailrec`, but this recursive call is not in tail position")
        if (not bad or not strict) and not getattr(n, "contracts", None):
            from .values import TAILSELF
            for call in selfcalls:
                if id(call) in ok:
                    TAILSELF[id(call)] = n   # the interpreter turns these calls into a loop

    def loop_yields(self, loop):
        """True when `break(value)` appears in the loop's body (any depth, so a nested loop's break counts too: the answer errs toward not reporting)."""
        from .effects import _children
        found = [False]

        def walk(x):
            if found[0] or x is None:
                return
            if x.__class__ is Break and x.e is not None:
                found[0] = True
                return
            for ch in _children(x):
                walk(ch)
        walk(loop.body)
        return found[0]

    def check_tail(self, body, sc):
        if self.fn_ret is None:
            return
        last = body.stmts[-1] if body.__class__ is Block and body.stmts else None
        if self.fn_ret not in ("Unit",) and not (self.fn_ret.__class__ is tuple and self.fn_ret[0] in ("param", "rigid", "pvar", "appv", "tapp", "ctor", "overloads")):
            what = None
            if last.__class__ is Assign:
                what = "ends with a binding, which has no value"
            elif last.__class__ is ExprStmt and last.e.__class__ in (ForE, WhileE) and last.e.else_ is None and not self.loop_yields(last.e) \
                    and not (last.e.__class__ is WhileE and last.e.cond.__class__ is BoolLit and last.e.cond.b is True):
                what = "ends with a loop that gives no value (a loop has a value only with `else` or `break(value)`)"
            if what:
                self.err(getattr(last, "line", 0) or getattr(body, "line", 0), f"this function {what}, but it returns `{tshow(self.fn_ret)}`: end it with the value")
        if last.__class__ is ExprStmt and last.e.__class__ is IfE and last.e.else_ is None and self.fn_ret not in ("Unit",) \
                and not (self.fn_ret.__class__ is tuple and self.fn_ret[0] in ("param", "rigid", "pvar", "appv", "tapp", "ctor", "overloads")):
            self.err(getattr(last.e, "line", 0) or last.line, f"this `if` has no `else`, so the function can reach its end without a value of type `{tshow(self.fn_ret)}`: "
                                                               "add an `else`, or end the function with the value")
        self.check_extend_tail(body, sc)
        for e in self.tails(body):
            esc, epaths = self.tail_ctx.get(id(e), (sc, {}))
            t, c = self.eval_with_paths(epaths, lambda: self.quiet(e, esc))
            self.settle_mixed(e, self.fn_ret)
            old_eq = getattr(self, "tp_eq", {})
            if id(e) in self.tail_eq:
                self.tp_eq = {**old_eq, **self.tail_eq[id(e)]}
            self.compat(self.fn_ret, t, c, e.line)
            self.tp_eq = old_eq

    def check_extend_tail(self, body, sc):
        """The result is `Extend[R, (f T, ...)]` and the body ends in `(...r, f: v)`: each new field must be there with its type."""
        fr = self.fn_ret
        if not (fr.__class__ is tuple and fr[0] == "tapp" and fr[1] == "Extend" and len(fr[2]) == 2):
            return
        for e in self.tails_all(body):
            if e.__class__ is not TupleE or not e.items or not e.items[0][2] or e.items[0][1].__class__ is not Name:
                continue
            want = fr[2][1]
            if want.__class__ is not tuple or want[0] != "tup" or not want[2] or any(l is None for l in want[2]):
                continue
            given = {}
            for lab, x, sp in e.items[1:]:
                if sp or lab is None:
                    given = None
                    break
                given[lab] = x
            if given is None:
                continue
            for lab in given:
                if lab not in want[2]:
                    self.err(e.line, f"the result is `{tshow(fr)}`, which does not promise `{lab}`: add it to the second type of `Extend`, or leave it out")
            for lab, ft in zip(want[2], want[1]):
                if lab not in given:
                    self.err(e.line, f"the result is `{tshow(fr)}`, so the new tuple must set `{lab}`")
                    continue
                n0 = len(self.diags)
                gt, gc = self.ev(given[lab], sc)
                del self.diags[n0:]                        # its own errors were reported when the body was checked
                self.compat(ft, gt, gc, e.line)

    def tails_all(self, e):
        """The last expression of the body, looking through a block's final statement."""
        if e.__class__ is ExprStmt:
            return self.tails_all(e.e)
        if e.__class__ is Block:
            s = e.stmts or []
            return self.tails_all(s[-1]) if s else []
        if e.__class__ is IfE and e.else_ is not None:
            out = []
            for _c, b in e.branches:
                out += self.tails_all(b)
            return out + self.tails_all(e.else_)
        return [e]

    def tails(self, e):
        c = e.__class__
        if c is ExprStmt:
            return self.tails(e.e)
        if c is Block:
            s = e.stmts or []
            if s and s[-1].__class__ is ExprStmt:
                return self.tails(s[-1].e)
            return []
        if c is IfE and e.else_ is not None:
            out = []
            for _, b in e.branches:
                out += self.tails(b)
            return out + self.tails(e.else_)
        if c in (IntLit, FloatLit, StrLit, BoolLit, CharLit) or self.simple_tail(e):
            return [e]
        if self.plain_tuple(e):
            return [e]                       # a new tuple where a type parameter is the result
        if c is Lambda and self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn" and len(self.fn_ret) > 3:
            return [e]                       # a closure returned where the result type is written with a capture layout
        return []

    def simple_tail(self, e):
        """A name, or a call whose arguments are literals and names: checked again for the function's result type without side effects."""
        if e.__class__ is Name:
            return True
        lit = (IntLit, FloatLit, StrLit, BoolLit, CharLit)
        if e.__class__ is Binary and e.op in ("+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "~=", "and", "or") \
                and all(x.__class__ in lit or x.__class__ is Name or self.simple_tail(x) for x in (e.l, e.r)):
            return True                  # `x + 1`, `a * b`, `n <= 0`: arithmetic and comparisons of names and literals
        if e.__class__ is Call and e.fn.__class__ is Field and e.fn.obj.__class__ is Name and e.trailing is None \
                and e.fn.obj.name in self.fn_tparams and e.fn.obj.name in self.tp_decl:
            return all(hasattr(a, "expr") and not getattr(a, "mod", None) and not getattr(a, "label", None) and
                       (a.expr.__class__ in (IntLit, FloatLit, StrLit, BoolLit, CharLit, Name) or self.simple_tail(a.expr))
                       for a in e.args or [])           # `R.lit(1)` on a bounded type parameter has the member's type (tparam_static_call)
        if e.__class__ is Call and e.fn.__class__ is Field and e.fn.obj.__class__ is Name and e.trailing is None \
                and self.any_params.get(e.fn.obj.name, (None,))[0] == "any":
            return all(hasattr(a, "expr") and not getattr(a, "mod", None) and
                       (a.expr.__class__ in (IntLit, FloatLit, StrLit, BoolLit, CharLit, Name) or self.simple_tail(a.expr))
                       for a in e.args or [])           # a member call on an `any` parameter has a type of its own
        if e.__class__ is Call and e.fn.__class__ is Field and e.fn.obj.__class__ is Name and e.trailing is None \
                and e.fn.obj.name in self.enums and e.fn.obj.name not in self.fns and e.fn.obj.name not in self.tuples \
                and any(c.name == e.fn.name for c in self.enums[e.fn.obj.name].cases):
            return all(hasattr(a, "expr") and not getattr(a, "mod", None) and
                       (a.expr.__class__ in (IntLit, FloatLit, StrLit, BoolLit, CharLit, Name) or self.simple_tail(a.expr))
                       for a in e.args or [])           # `Shape.Circle(r)`: a constructor call with plain arguments
        if e.__class__ is not Call or e.fn.__class__ is not Name or e.trailing is not None:
            return False
        return all(hasattr(a, "expr") and not getattr(a, "mod", None) and
                   (a.expr.__class__ in (IntLit, FloatLit, StrLit, BoolLit, CharLit, Name) or self.simple_tail(a.expr))
                   for a in e.args or [])

    def plain_tuple(self, e):
        """A tuple literal with no spread whose parts are literals or names: safe to type again for the result."""
        return e.__class__ is TupleE and self.fn_ret.__class__ is tuple and self.fn_ret[0] == "rigid" \
            and all(not sp and (x.__class__ in (IntLit, FloatLit, StrLit, BoolLit, CharLit) or self.simple_tail(x)) for _l, x, sp in e.items)

    def quiet(self, e, sc):
        n = len(self.diags)
        anyc = (self.any_vars and e.__class__ is Call and e.fn.__class__ is Field and e.fn.obj.__class__ is Name
                and sc.find(e.fn.obj.name) in self.any_vars)          # a member call on an `any` parameter has a known type
        fnret = self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn" and len(self.fn_ret) > 3      # a function that returns a closure of a written capture layout
        r = self.ev(e, sc) if e.__class__ in (IntLit, FloatLit, StrLit, BoolLit, CharLit) or anyc or self.simple_tail(e) \
            or (fnret and e.__class__ in (Lambda, Name)) or self.plain_tuple(e) else (None, None)
        del self.diags[n:]
        return r

    def e_FnGroup(self, n, sc):
        for k, c in enumerate(n.clauses or []):
            self._later = k > 0
            if k > 0 and any(self.takes_everything(e, c) for e in n.clauses[:k]):
                self.err(c.line, f"this clause of `{c.name}` is never reached: an earlier clause already takes every call")
            self.e_FnDecl(c, sc)
        self.group_cover(n)
        return None, None

    @staticmethod
    def takes_everything(a, b):
        """Clause `a` has no guard and only plain parameters, with as many as clause `b`: it matches whatever `b` would."""
        return a.guard is None and len(a.params or []) == len(b.params or []) \
            and all(p.pat is None or p.pat.__class__ in (PBind, PWild) for p in a.params or [])

    def group_cover(self, n):
        """A multi-clause function ends with a catch-all clause or covers every enum case."""
        cl = n.clauses or []
        if len(cl) < 2:
            return
        names = set(self.cases) | {"Ok", "Err"}

        def ca(pm):
            return pm.pat is None or self.catch_all(pm.pat, names)
        last = cl[-1]
        if all(ca(pm) for pm in last.params or []):
            return
        if len(cl[0].params or []) != 1:
            return
        pats = [c.params[0].pat for c in cl if c.params and c.params[0].pat is not None]
        enum = None
        cand = set()
        for q in pats:
            while q.__class__ is PAs:
                q = q.pat
            if q.__class__ is PCon:
                if len(q.path) == 2 and q.path[0] in self.enums:
                    cand.add(q.path[0])
                elif q.path[-1] in self.cases and len(self.cases[q.path[-1]]) == 1:
                    cand.add(self.cases[q.path[-1]][0])
        if len(cand) == 1:
            enum = cand.pop()
        line = getattr(last, "line", 0)
        if enum is not None:
            required = [c.name for c in self.enums[enum].cases or []]
            covered = set()
            for q in pats:
                while q.__class__ is PAs:
                    q = q.pat
                if q.__class__ is PCon:
                    covered.add(q.path[-1])
            miss = [c for c in required if c not in covered]
            if miss:
                self.err(line, f"`{n.name}` does not cover " + ", ".join(f"`{m}`" for m in miss))
        elif pats and all(q.__class__ in (PLit, PRange, PRel, PIn) for q in pats):
            self.err(line, f"`{n.name}` needs a final `_` clause")

    def _tname(self, t):
        return t.path[-1] if t.__class__ is TName and len(t.path) == 1 and not t.groups else None

    def check_generatable(self, n):
        """`impl Generatable for T` needs `static fn generate(g: Gen) Self`; `fn shrink() List[Self]` is optional."""
        fns = {m.name: m for m in n.members or [] if m.__class__ is FnDecl}
        line = n.line
        def is_self(t):
            if t.__class__ is not TName:
                return False
            if t.path == ["Self"] and not t.groups:
                return True
            return t.path == n.target.path and t.groups == n.target.groups
        g = fns.get("generate")
        if g is None:
            self.err(line, "impl Generatable needs `static fn generate(g Gen) Self`")
        else:
            if "static" not in (g.flags or ()):
                self.err(g.line, "generate must be `static`: it makes a value, so there is no value to call it on")
            ps = g.params or []
            if len(ps) != 1 or self._tname(ps[0].type) != "Gen":
                self.err(g.line, "generate takes one parameter of type Gen: `static fn generate(g Gen) Self`")
            if g.ret is None or not is_self(g.ret):
                self.err(g.line, "generate must return Self (the type being generated)")
        sh = fns.get("shrink")
        if sh is not None:
            if "static" in (sh.flags or ()):
                self.err(sh.line, "shrink is a method on the value being shrunk, not `static`")
            if sh.params:
                self.err(sh.line, "shrink takes no parameters: `fn shrink() List[Self]`")
            r = sh.ret
            ok = (r.__class__ is TName and r.path == ["List"] and len(r.groups) == 1
                  and len(r.groups[0]) == 1 and is_self(r.groups[0][0]))
            if not ok:
                self.err(sh.line, "shrink must return List[Self]: smaller values to try when a property fails")
        for name in fns:
            if name not in ("generate", "shrink"):
                self.err(fns[name].line, f"Generatable has no method '{name}' (it has generate and shrink)")

    def check_prop_reqs(self, n):
        """`impl Named for T`: every property the interface lists must exist on the tuple `T` (as a field or a property),
        with the same type, and be writable when the interface asks for `set`."""
        if n.iface.__class__ is not TName or n.target.__class__ is not TName or not n.iface.path or not n.target.path:
            return
        idecl = self.iface_decls.get(n.iface.path[-1])
        td = self.tuples.get(n.target.path[-1])
        if idecl is None or td is None or idecl.__class__ is not IfaceDecl:
            return
        for m in idecl.members or []:
            if m.__class__ is not FieldDecl or not isinstance(m.name, str):
                continue
            need = m.prop.need if m.prop is not None else {"get"}
            have = next((f for f in td.fields or [] if f.name == m.name), None)
            pd = self.prop_in(td, m.name)
            if have is None and (pd is None or pd.static):
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: `{td.name}` has no field or property `{m.name}`, which `{n.iface.path[-1]}` requires")
                continue
            ty = pd.type if pd is not None and not pd.static else have.type
            if m.type.__class__ is TName and ty.__class__ is TName and not m.type.groups and not ty.groups \
                    and len(m.type.path) == 1 and len(ty.path) == 1 and m.type.path[0] != ty.path[0] \
                    and m.type.path[0] not in {tp.name for tp in idecl.tparams or []}:
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: `{m.name}` is a `{ty.path[0]}`, but `{n.iface.path[-1]}` requires a `{m.type.path[0]}`")
            if "set" in need and pd is not None and (pd.static or pd.lazy or (not pd.stored and not isinstance(pd.set, tuple))):
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: `{m.name}` is read-only, but `{n.iface.path[-1]}` requires `set`")
            if "set" in need and pd is not None and pd.priv_set:
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: the setter of `{m.name}` is private, but `{n.iface.path[-1]}` requires `set`")

    def check_prop_write(self, e, sc, line):
        """`x.name = v` (or `x.name += v`) on a property: it needs a setter, and a `priv set` is private to the tuple's own impl."""
        if e.__class__ is not Field or e.obj.__class__ is not Name:
            return
        if e.obj.name in self.tuples and sc.find(e.obj.name) is None:
            sp = self.prop_in(self.tuples[e.obj.name], e.name)          # `Account.rate = ...`
            if sp is not None and sp.static:
                self.err(line, f"`{e.name}` is a static property, which is read-only")
            return
        t = self.t(e.obj, sc)
        if not (t.__class__ is tuple and t[0] in ("named", "app") and t[1] in self.tuples):
            return
        pd = self.prop_in(self.tuples[t[1]], e.name)
        if pd is None:
            df = next((f for f in self.tuples[t[1]].fields or [] if f.name == e.name and f.delegate is not None), None)
            if df is not None and self.delegate_fails(df):
                self.err(line, f"the delegate of `{e.name}` can reject a value, so assignment can't be used: write `x = x.set_{e.name}(v)?` or handle the `Result`")
            return
        if pd.static:
            self.err(line, f"`{e.name}` is a static property, which is read-only")
        elif pd.lazy or (not pd.stored and not isinstance(pd.set, tuple)):
            self.err(line, f"`{e.name}` is read-only: it has no `set`")
        elif isinstance(pd.set, tuple) and pd.set[3] is not None:
            self.err(line, f"the setter of `{e.name}` can fail, so assignment can't be used: write `x = x.set_{e.name}(v)?` or handle the `Result`")
        elif pd.priv_set and getattr(self, "impl_ty", None) != t[1]:
            self.err(line, f"the setter of `{e.name}` is private: only `impl {t[1]}` can assign to it")

    def check_impl_complete(self, n):
        """`impl I for T` of an interface this program declares: every member of `I` that has no default body must be written, and a written
        result type that is a plain type name must be the one the interface says."""
        if n.iface.__class__ is not TName or len(n.iface.path) != 1 or n.proxy is not None:
            return
        if n.iface.path[0] in ("Show", "Equatable", "Ordered", "Addable", "Numeric") and n.iface.path[0] not in self.iface_decls \
                and n.target.__class__ is TName and len(n.target.path) == 1 and n.target.path[0] in self.SCAL and not n.target.groups \
                and self.implements(n.target.path[0], n.iface.path[0]) is True:
            self.err(n.line, f"`{n.target.path[0]}` already implements `{n.iface.path[0]}`: a type has one `impl` of an interface, so the built-in one can't be replaced")
        d = self.iface_decls.get(n.iface.path[0])
        if d is None or d.embeds:
            return
        have = {}
        for m in n.members or []:
            if m.__class__ is FnDecl:
                have[m.name] = m
            elif m.__class__ is FnGroup and m.clauses:
                have[m.clauses[0].name] = m.clauses[0]
        target = n.target.path[-1] if n.target.__class__ is TName and n.target.path else "this type"
        names = {tp.name for tp in d.tparams or []} | {"Self"} | {tp.name for tp in getattr(n, "tparams", None) or []}
        for m in d.members or []:
            if m.__class__ is not FnDecl:
                return                       # a property or an associated type: not checked here
        for m in d.members or []:
            got = have.get(m.name)
            if got is None:
                if m.body is None:
                    if m.role == "static_getter":
                        self.err(n.line, f"`impl {d.name} for {target}` is missing the static property `{m.name[6:]}`, which `{d.name}` requires")
                    else:
                        self.err(n.line, f"`impl {d.name} for {target}` is missing `{m.name}`, which `{d.name}` requires")
                continue
            p1 = [q for q in m.params or [] if q.name != "self"]
            p2 = [q for q in got.params or [] if q.name != "self"]
            if len(p1) != len(p2) and not any(q.variadic or q.default is not None for q in p1 + p2):
                self.err(getattr(got, "line", n.line) or n.line, f"`{m.name}` in `impl {d.name} for {target}` takes {len(p2)} parameter{'s' if len(p2) != 1 else ''}, "
                                                                 f"but `{d.name}` says {len(p1)}")
                continue
            for q1, q2 in zip(p1, p2):
                t1, t2 = q1.type, q2.type
                if t1.__class__ is TName and t2.__class__ is TName and not t1.groups and not t2.groups and len(t1.path) == 1 and len(t2.path) == 1 \
                        and t1.path[0] not in names and t2.path[0] not in names and t1.path[0] != t2.path[0] \
                        and t1.path[0] in self.known_type_names() and t2.path[0] in self.known_type_names():
                    self.err(getattr(got, "line", n.line) or n.line, f"parameter `{q2.name}` of `{m.name}` in `impl {d.name} for {target}` is a `{t2.path[0]}`, "
                                                                     f"but `{d.name}` says `{t1.path[0]}`")
            r1, r2 = m.ret, got.ret
            if r1.__class__ is TName and r2.__class__ is TName and not r1.groups and not r2.groups and len(r1.path) == 1 and len(r2.path) == 1 \
                    and r1.path[0] not in names and r2.path[0] not in names and r1.path[0] != r2.path[0] \
                    and r1.path[0] in self.known_type_names() and r2.path[0] in self.known_type_names():
                self.err(getattr(got, "line", n.line) or n.line, f"`{protocol_name(m)}` in `impl {d.name} for {target}` returns `{r2.path[0]}`, but `{d.name}` says it returns `{r1.path[0]}`")

    def known_type_names(self):
        return set(SCALAR_NAMES) | set(self.tuples) | set(self.enums) | {"String", "Bool", "Int", "Float", "Unit"}

    def e_ImplDecl(self, n, sc):
        if n.iface is not None and n.iface.__class__ is TName and n.iface.path == ["Generatable"]:
            self.check_generatable(n)
        if n.iface is not None:
            self.check_iface_names([n.iface], n.line, " in this `impl`")
            self.check_prop_reqs(n)
            self.check_impl_complete(n)
        if n.target.__class__ is TName and len(n.target.path) == 1 and not n.target.groups and n.target.path[0] not in self.tuples \
                and n.target.path[0] not in self.enums and getattr(self.aliases.get(n.target.path[0]), "kind", None) == "union":
            self.diags.append(Diag(n.line, f"an `impl` for the union `{n.target.path[0]}` is never found when a method is called on one of its values: the value "
                                           "dispatches as the member it holds, so write the `impl` for each member", "warning"))
        saved_impl, self.impl_ty = getattr(self, "impl_ty", None), (n.target.path[-1] if n.target.__class__ is TName and n.target.path else None)
        saved_derived, self.in_derived = getattr(self, "in_derived", None), getattr(n, "origin", None)
        first_diag = len(self.diags)
        saved_g = (getattr(self, "impl_tps", ()), getattr(self, "impl_gadt", None))
        self.impl_tps = tuple(t.name for t in (n.tparams or []))
        ed = self.enums.get(self.impl_ty) if n.target.__class__ is TName and len(n.target.path) == 1 else None
        self.impl_gadt = n.target if ed is not None and getattr(ed, "tparams", None) and any(getattr(c, "ret", None) is not None for c in ed.cases) else None
        try:
            return self._impl_members(n, sc)
        finally:
            self.impl_ty = saved_impl
            self.impl_tps, self.impl_gadt = saved_g
            if self.in_derived is not None:
                for d in self.diags[first_diag:]:      # a generated impl reports at the blanket impl it came from
                    d.msg = f"{d.msg} (in the blanket impl at line {self.in_derived})"
                    d.line = self.in_derived
            self.in_derived = saved_derived

    def _impl_members(self, n, sc):
        for m in n.members or []:
            if n.iface is not None and m.__class__ is FnDecl and m.contracts:
                self.err(m.line, f"an impl of an interface may not add contracts to '{m.name}'; "
                                 "the contract belongs to the interface")
            has_self = m.__class__ is FnDecl and any(getattr(q, 'name', None) == 'self' for q in (m.params or []))
            if m.__class__ is FnDecl and m.name in (">", "<=", ">=", "~="):
                self.err(m.line, f"`{m.name}` is derived, not defined: write only `==` and `<` in an impl, and the compiler gives `~=`, `>`, `<=`, and `>=`")
            inner = Sc(sc, open_=not has_self)
            saved_ref = getattr(self, "method_ref", None)
            self.method_ref = (("ref" if "ref_self" in (m.flags or ()) else "val") if m.__class__ is FnDecl and not has_self else None)
            try:
                self.ev(m, inner)
            finally:
                self.method_ref = saved_ref
        return None, None

    def e_ForeignDecl(self, n, sc):
        from .effects import Effects
        for d in n.fns:
            if Effects.declared(d) is None:
                self.err(d.line, f"foreign fn '{d.name}' needs an effect declaration: pure, prints, parks, or impure")
            if "parks" in (d.flags or ()) and any(p.type.__class__ is TFn for p in d.params or []):
                self.err(d.line, f"foreign fn '{d.name}' takes a callback, so it cannot be declared parks: "
                                 "the callback would run on the OS helper thread")
        return None, None

    def e_IfaceDecl(self, n, sc):
        for m in n.members or []:
            if m.__class__ in (FnDecl,) and m.body is not None:
                self.e_FnDecl(m, Sc(sc, open_=True))
        return None, None

    def e_TupleDecl(self, n, sc):
        self.check_dup_fields(n.name, n.fields, n.line, "field")
        saved, self.tp_decl = self.tp_decl, {**self.tp_decl, **{t.name: t for t in (getattr(n, "tparams", None) or [])}}
        for f in n.fields or []:
            self.check_type_arity(getattr(f, "type", None), n.line)
        self.tp_decl = saved
        return None, None

    def e_EnumDecl(self, n, sc):
        names = [c.name for c in n.cases or []]
        for i, nm in enumerate(names):
            if nm in names[:i]:
                self.err(n.line, f"`{n.name}` has the case `{nm}` twice")
        saved, self.tp_decl = self.tp_decl, {**self.tp_decl, **{t.name: t for t in (getattr(n, "tparams", None) or [])}}
        outer = self.tp_decl
        for c in n.cases or []:
            self.tp_decl = {**outer, **{t.name: t for t in (getattr(c, "tparams", None) or [])}}
            self.check_dup_fields(f"{n.name}.{c.name}", c.fields, n.line, "field")
            for f in c.fields or []:
                self.check_type_arity(getattr(f, "type", None), n.line)
            if getattr(c, "ret", None) is not None:
                self.check_type_arity(c.ret, n.line)
        self.tp_decl = saved
        return None, None

    def check_dup_fields(self, owner, fields, line, what):
        seen = set()
        for f in fields or []:
            nm = getattr(f, "name", None)
            if nm in (None, "...") or not isinstance(nm, str):
                continue
            if nm in seen:
                self.err(line, f"`{owner}` has the {what} `{nm}` twice")
            seen.add(nm)

    def e_AliasDecl(self, n, sc):
        if n.type.__class__ is TUnion:
            seen = []
            def flat(m, depth=0):                 # a member that is itself a union contributes its members
                a = self.aliases.get(m.path[-1]) if m.__class__ is TName and len(m.path) == 1 and depth < 8 else None
                if a is not None and a.type.__class__ is TUnion and a is not n:
                    return [x for mm in a.type.members for x in flat(mm, depth + 1)]
                return [repr(m)]
            for m in n.type.members:
                items = flat(m)
                if any(i in seen for i in items) or len(set(items)) != len(items):
                    self.err(n.line, f"the union `{n.name}` lists the same member twice" + (" (after flattening the unions it lists)" if m.__class__ is TName and items != [repr(m)] else ""))
                    break
                seen.extend(items)
        self.check_type_arity(n.type, n.line)
        self.check_tfun_decl(n)
        return None, None

    def e_TestDecl(self, n, sc):
        self.ev(n.body, Sc(sc))
        return None, None

    def e_InitDecl(self, n, sc):
        self.ev(n.body, Sc(sc))
        return None, None

    def e_GenApp(self, n, sc):
        self.ev(n.base, sc)
        if n.base.__class__ is Name and n.base.name == "Chan" and "Chan" not in self.fns and "Chan" not in self.tuples \
                and len(n.groups or []) == 2 and len(n.groups[1]) == 1 and n.groups[1][0].__class__ is TName and len(n.groups[1][0].path) == 1:
            cap = n.groups[1][0].path[0]
            if sc.find(cap) is not None and cap not in self.consts and cap not in self.tp_decl:
                self.err(n.line, f"a channel's capacity must be a constant, and `{cap}` is a variable")
        if n.base.__class__ is Name and n.base.name == "Chan" and "Chan" not in self.fns and "Chan" not in self.tuples \
                and len(n.groups or []) == 2 and len(n.groups[1]) == 1 and n.groups[1][0].__class__ is TExpr:
            ct, cc = self.ev(n.groups[1][0].expr, sc)
            ct = self.base(ct)
            if ct is not None and ct != "Int" and not (ct.__class__ is tuple and ct[0] == "bounded") and ct in self.SCAL:
                self.err(n.line, f"a channel's capacity is an Int, not a `{tshow(ct)}`")
            elif cc.__class__ is int and cc < 0:
                self.err(n.line, f"a channel's capacity can't be negative (`{cc}`)")
        if n.base.__class__ is Name and n.base.name in ("Set", "Dict") and n.groups and n.groups[0] \
                and not any(n.base.name in d for d in (self.fns, self.tuples, self.enums, self.aliases)):
            k = n.groups[0][0]                      # `Set[P]()`, `Dict[P, Int][8]()`: the element or key type must be Hashable
            if k.__class__ is TName and len(k.path) == 1 and not k.groups and (k.path[0] in self.tuples or k.path[0] in self.enums):
                self.need_hash(k.path[0], n.line, "a Dict key" if n.base.name == "Dict" else "a Set element")
        if n.base.__class__ is Name and n.groups and n.groups[0]:
            fds = self.fns.get(n.base.name)
            if fds and len(fds) == 1 and fds[0].tparams:
                self.check_ctor_targs(fds[0], n.groups[0], n.line)
            for g in n.groups:
                for x in g:
                    self.check_type_arity(x, n.line)
        return None, None

    def ctor_arity(self, t):
        """How many type arguments the constructor `t` takes, or None when the checker cannot tell."""
        c = t.__class__
        if c is TLambda:
            return len(t.params)
        if c is TName and len(t.path) == 1:
            n = t.path[0]
            if not t.groups:
                d = self.aliases.get(n) if n in self.aliases and self.aliases[n].kind == "alias" else self.tuples.get(n) or self.enums.get(n)
                if d is not None and getattr(d, "tparams", None):
                    return len(d.tparams)
                return None
            if len(t.groups) == 1 and any(x.__class__ is THole for x in t.groups[0]):
                return sum(1 for x in t.groups[0] if x.__class__ is THole)
        return None

    def check_ctor_targs(self, fd, targs, line):
        """A type lambda, alias, or constructor given for a constructor parameter `F[_]` takes as many arguments as the parameter has holes."""
        for tp, ta in zip(fd.tparams or [], targs):
            if not tp.holes:
                continue
            have = self.ctor_arity(ta)
            if have is not None and have != tp.holes:
                self.err(line, f"`{tp.name}` of `{fd.name}` is a constructor of {tp.holes} type argument{'s' if tp.holes != 1 else ''}, but this one takes {have}")

    def e_Arg(self, n, sc):
        if n.mod == "move" and n.expr.__class__ is Name:       # `f(move c)` hands c over, as `move c` does
            return self._move_name(n, n.expr, sc)
        return self.ev(n.expr, sc)

    def _move_name(self, n, e, sc):
        v = sc.find(e.name)
        if v is not None:
            self.ev(e, sc)
            if v.depth < self.loop_depth and not self.exit_ctx:
                self.err(getattr(n, "line", 0) or getattr(e, "line", 0), f"`{e.name}` is moved inside a loop; a resource may be moved only on an exiting path")
            self.moved[v] = getattr(e, "line", 0)
            return v.ty, None
        return self.ev(e, sc)

    def e_TupleE(self, n, sc):
        types, labs = [], []
        plain = True
        for it in n.items or []:
            ie = it[1] if isinstance(it, tuple) and len(it) > 1 else it
            if ie.__class__ is Name:
                rv = sc.find(ie.name)
                if rv is not None and rv.resource:
                    self.err(n.line, f"`{ie.name}` is a resource; write `move {ie.name}` to put it in a tuple")
            t = self.ev(ie, sc)[0]
            types.append(self.base(t))
            if isinstance(it, tuple) and len(it) > 1:
                labs.append(it[0])
            else:
                labs.append(None)
            if isinstance(it, tuple) and len(it) > 2 and it[2]:        # `(...user, role: "Admin")`: the fields of a tuple that names them
                fields = self.row_fields(types[-1])
                if fields is None:
                    plain = False
                    types.pop()
                    labs.pop()
                else:
                    types.pop()
                    labs.pop()
                    for k, v in fields.items():
                        if k in labs:
                            types[labs.index(k)] = v
                        else:
                            types.append(v)
                            labs.append(k)
                    spread_fields = True
                continue
            if not (isinstance(it, tuple) and len(it) > 1):
                plain = False
        if plain and (len(types) >= 2 or (types and all(labs))):
            return (("tup", tuple(types), tuple(labs)) if any(labs) else ("tup", tuple(types))), None
        return None, None

    def e_PathE(self, n, sc):
        """`/User/firm/name`: a function from the root tuple to the type of the field the path ends at, `(User) -> String`.
        A path that names a field its tuple doesn't have is an error; a step the checker can't follow leaves the type open."""
        segs = n.segs or []
        td = self.tuples.get(segs[0]) if segs else None
        if td is None or getattr(td, "tparams", None):
            return None, None
        cur, ty = td, None
        for i, seg in enumerate(segs[1:], 1):
            pd = self.prop_in(cur, seg)
            fld = next((x for x in cur.fields or [] if x.name == seg), None)
            if pd is None and fld is None:
                self.err(n.line, f"the path `/{'/'.join(segs)}` names `{seg}`, but `{cur.name}` has no field or property of that name")
                return None, None
            ty = self.ty_of_type(pd.type if pd is not None else fld.type)
            if i < len(segs) - 1:
                if ty.__class__ is tuple and ty[0] == "named" and ty[1] in self.tuples and not getattr(self.tuples[ty[1]], "tparams", None):
                    cur = self.tuples[ty[1]]
                else:
                    return None, None
        if ty is None:
            return None, None
        return ("fn", (("named", td.name),), ty), None

    def check_observer_whole(self, n):
        """`on_change(atom, handler)`: the atom's value changed, and the handler takes the old and the new value of the Atom's type."""
        a0, a1 = (a.expr for a in n.args)
        at = self.base(self.arg_ty.get(id(a0)))
        if at.__class__ is not tuple or at[0] != "app" or at[1] != "Atom" or len(at[2]) != 1:
            if at is not None and at.__class__ is tuple and at[0] in ("named", "app"):
                self.err(n.line, f"`on_change` watches an Atom, not {tshow(at)}")
            return
        et = self.base(at[2][0])
        if a1.__class__ is Lambda:
            if len(a1.params or []) != 2:
                self.err(n.line, f"a handler for an Atom takes two parameters, the old and the new value, but this one takes {len(a1.params or [])}")
                return
            for prm in a1.params:
                if getattr(prm, "type", None) is not None:
                    self.compat(et, self.ty_of_type(prm.type), None, n.line)
            return
        ht = self.base(self.arg_ty.get(id(a1)))
        if ht.__class__ is tuple and ht[0] == "fn":
            if len(ht[1]) != 2:
                self.err(n.line, f"a handler for an Atom takes two parameters, the old and the new value, but this one takes {len(ht[1])}")
                return
            for q in ht[1]:
                if q is not None:
                    self.compat(et, self.base(q), None, n.line)

    def check_observer(self, n):
        """`on_change(atom, prop, handler)` (and `atom.prop +% handler`): the atom holds a tuple with that property, and the handler
        takes the old and the new value, both of the property's type."""
        a0, a1, a2 = (a.expr for a in n.args)
        pn = a1.parts[0] if a1.__class__ is StrLit and len(a1.parts) == 1 and isinstance(a1.parts[0], str) else None
        at = self.base(self.arg_ty.get(id(a0)))
        if pn is None or at.__class__ is not tuple or at[0] != "app" or at[1] != "Atom" or len(at[2]) != 1:
            return
        et = self.base(at[2][0])
        td = self.tuples.get(et[1]) if et.__class__ is tuple and et[0] == "named" else None
        if td is None or getattr(td, "spread", None):
            return
        pr = self.prop_in(td, pn)
        fld = next((f for f in td.fields or [] if getattr(f, "name", None) == pn), None)
        decl = pr if pr is not None else fld
        if decl is None:
            self.err(n.line, f"`{td.name}` has no property `{pn}` to watch")
            return
        pt = self.ty_of_type(decl.type) if decl.type is not None else None
        if pt is None:
            return
        if a2.__class__ is Lambda:
            if len(a2.params or []) != 2:
                self.err(n.line, f"a handler for `{pn}` takes two parameters, the old and the new value, but this one takes {len(a2.params or [])}")
                return
            for prm in a2.params:
                if getattr(prm, "type", None) is not None:
                    self.compat(pt, self.ty_of_type(prm.type), None, n.line)
            return
        ht = self.base(self.arg_ty.get(id(a2)))
        if ht.__class__ is tuple and ht[0] == "fn":
            ps = ht[1]
            if len(ps) != 2:
                self.err(n.line, f"a handler for `{pn}` takes two parameters, the old and the new value, but this one takes {len(ps)}")
                return
            for q in ps:
                if q is not None:
                    self.compat(pt, self.base(q), None, n.line)

    def check_path_update(self, n, which, sc):
        """`replace(v, path, new)` and `modify(v, path, f)`: `v` is the type the path starts at, and `new` (or what `f` takes and returns)
        is the type of the field it ends at."""
        a = n.args
        if len(a) != 3 or any(not hasattr(x, "expr") for x in a):
            return
        vt, pt, wt = (self.arg_ty.get(id(x.expr)) for x in a)
        if pt.__class__ is not tuple or pt[0] != "fn" or len(pt[1]) != 1:
            return
        root, leaf = pt[1][0], pt[2]
        if vt is not None:
            self.compat(root, self.base(vt), None, n.line)
        if wt is None:
            return
        if which == "replace":
            self.compat(leaf, self.base(wt), None, n.line)
        elif wt.__class__ is tuple and wt[0] == "fn" and len(wt[1]) == 1:
            self.compat(leaf, wt[1][0], None, n.line)
            if wt[2] is not None:
                self.compat(leaf, self.base(wt[2]), None, n.line)

    def e_Deref(self, n, sc):
        self.ev(n.e, sc)
        return None, None


def package_visibility(search_dir, parts):
    """({name: "export" | "internal" | "file"}) for a package's top-level declarations, or None when it can't be read."""
    from .packages import package_files, parse_package
    try:
        found = package_files(search_dir, parts)
        if found is None:
            return None
        prog = parse_package(found[0])[1]
    except Exception:
        return None
    vis = {}
    for st in prog.stmts:
        c = st.__class__
        if c is FnDecl or c is FnGroup:
            flags = (st.flags if c is FnDecl else st.clauses[0].flags) or ()
            v = "export" if "export" in flags else "internal" if "internal" in flags else "file"
            vis[st.name] = v
        elif c in (TupleDecl, EnumDecl, IfaceDecl, AliasDecl):
            vis[st.name] = st.vis if st.vis in ("export", "internal") else "file"
        elif c is Assign:
            for t in st.targets if isinstance(st.targets, (list, tuple)) else [st.targets]:
                if t.__class__ in (Name, PBind):
                    vis[t.name] = st.vis if st.vis in ("export", "internal") else "file"
    return vis


def check_package_access(prog, search_dir):
    """Using another package's `internal` or file-local name is a compile error (Spec section 4)."""
    from .effects import _children
    diags, pkgs = [], {}
    for st in prog.stmts:
        if st.__class__ is not ImportDecl:
            continue
        vis = package_visibility(search_dir, st.pkg)
        if vis is None:
            continue
        key = ".".join(st.pkg)
        if st.names:
            for nm in st.names:
                nm = nm if isinstance(nm, str) else getattr(nm, "name", None)
                v = vis.get(nm)
                if v in ("internal", "file"):
                    diags.append(Diag(st.line, hidden_msg(key, nm, v)))
        else:
            pkgs[st.alias or st.pkg[-1]] = (key, vis)
    if pkgs:
        todo = [(prog, 0)]
        while todo:
            n, line = todo.pop()
            line = getattr(n, "line", None) or line
            member = None
            if n.__class__ is Field and n.obj.__class__ is Name and n.obj.name in pkgs:
                member = (n.obj.name, n.name)
            elif n.__class__ is TName and len(n.path) >= 2 and n.path[0] in pkgs:
                member = (n.path[0], n.path[1])
            if member is not None:
                key, vis = pkgs[member[0]]
                v = vis.get(member[1])
                if v in ("internal", "file"):
                    diags.append(Diag(line, hidden_msg(key, member[1], v)))
            todo.extend((c, line) for c in _children(n))
    return diags


def hidden_msg(pkg, name, v):
    if v == "internal":
        return f"'{name}' is internal to package {pkg} and cannot be used from outside it"
    return f"'{name}' in package {pkg} is not exported (add `export` to its declaration to use it from another package)"


def check_package_structure(prog, search_dir):
    """Import cycles, an import that clashes with a name in the file, and a module-level name bound twice in a library file (Spec section 4)."""
    from .packages import package_files, parse_package
    diags = []
    def load(parts):
        try:
            found = package_files(search_dir, parts)
            return parse_package(found[0])[1] if found is not None else None
        except Exception:
            return None
    def imports_of(p):
        return [st for st in p.stmts if st.__class__ is ImportDecl]
    def own_names(p):
        out = {}
        for st in p.stmts:
            c = st.__class__
            if c in (FnDecl, FnGroup, TupleDecl, EnumDecl, IfaceDecl, AliasDecl):
                out.setdefault(st.name, st.line)
            elif c is Assign:
                for t in st.targets if isinstance(st.targets, (list, tuple)) else [st.targets]:
                    if t.__class__ in (Name, PBind):
                        out.setdefault(t.name, st.line)
        return out
    mine = own_names(prog)
    for st in imports_of(prog):
        key = ".".join(st.pkg)
        bound = [nm if isinstance(nm, str) else getattr(nm, "name", None) for nm in (st.names or [])] or [st.alias or st.pkg[-1]]
        for nm in bound:
            if nm in mine and mine[nm] != st.line:
                diags.append(Diag(st.line, f"the import of `{nm}` clashes with a name already in this file (line {mine[nm]}); rename one, or import the package under another name with `as`"))
        # a cycle: walk the packages this one reaches
        stack = [(st.pkg, [key])]
        seen = set()
        while stack:
            parts, path = stack.pop()
            sub = load(parts)
            if sub is None:
                continue
            for imp in imports_of(sub):
                k2 = ".".join(imp.pkg)
                if k2 in path:
                    diags.append(Diag(st.line, "import cycle: " + " -> ".join(path + [k2])))
                    stack = []
                    break
                if k2 not in seen:
                    seen.add(k2)
                    stack.append((imp.pkg, path + [k2]))
        # a library file may not bind a module-level name twice
        sub = load(st.pkg)
        if sub is not None:
            for dg in toplevel_fn_order(sub.stmts, f"package '{key}': ") + toplevel_type_order(sub.stmts, f"package '{key}': "):
                diags.append(Diag(st.line, dg.msg + f" (line {dg.line})"))
            first = {}
            for s2 in sub.stmts:
                if s2.__class__ is Assign:
                    for t in s2.targets if isinstance(s2.targets, (list, tuple)) else [s2.targets]:
                        if t.__class__ in (Name, PBind):
                            if t.name in first:
                                diags.append(Diag(st.line, f"package '{key}' (line {s2.line}): `{t.name}` is bound at the top level twice (line {first[t.name]}); a library file may not rebind a module-level name"))
                            first.setdefault(t.name, s2.line)
    return diags


def protocol_name(m):
    """The property a generated accessor belongs to (`max` for `__get_max`), as the user wrote it; the method's own name otherwise."""
    if m.role is None:
        return m.name
    for pre in ("__get_", "__set_", "__will_set_", "__did_set_"):
        if m.name.startswith(pre):
            return m.name[len(pre):]
    return m.name


def _retarget(n, tvar, tn):
    """A copy of the type or member `n` with every bare type name `tvar` replaced by `tn`."""
    if isinstance(n, list):
        return [_retarget(x, tvar, tn) for x in n]
    if isinstance(n, tuple):
        return tuple(_retarget(x, tvar, tn) for x in n)
    if n.__class__ is TName and n.path == [tvar] and not n.groups:
        return TName(path=[tn], groups=[], line=getattr(n, "line", 0))
    if hasattr(n, "_fields"):
        for f in n._fields:
            setattr(n, f, _retarget(getattr(n, f, None), tvar, tn))
    return n


def _walk(n, out):
    """Every AST node under `n` (nodes, lists and tuples), in no particular order."""
    if isinstance(n, (list, tuple)):
        for x in n:
            _walk(x, out)
    elif hasattr(n, "_fields"):
        out.append(n)
        for f in n._fields:
            _walk(getattr(n, f, None), out)


def _fn_free_names(fd):
    """Names a top-level function reads that it does not bind itself (parameters, locals, pattern variables, nested functions
    all count as bound, so this can miss a read but never invents one)."""
    return _free_names([fd.body, getattr(fd, "guard", None), getattr(fd, "contracts", None), getattr(fd, "clauses", None)],
                       {p.name for p in fd.params or [] if getattr(p, "name", None)} | set(fd.locals or []))


def _free_names(root, bound):
    nodes = []
    _walk(root, nodes)
    bound = set(bound)
    for x in nodes:
        c = x.__class__.__name__
        if c in ("PBind", "Param", "PRest") and getattr(x, "name", None):
            bound.add(x.name)
        elif c in ("FnDecl", "Lambda") and getattr(x, "name", None):
            bound.add(x.name)
            bound |= {p.name for p in x.params or [] if getattr(p, "name", None)}
        elif c == "Assign":
            for t in x.targets if isinstance(x.targets, (list, tuple)) else [x.targets]:
                if t.__class__ in (Name, PBind):
                    bound.add(t.name)
    return {x.name: x.line for x in nodes if x.__class__ is Name and x.name not in bound}


def toplevel_order_diags(prog):
    """The entry file's top level, read in order. A function sees only the names bound above it, and the name it saw stays
    what it saw: a top-level name that is bound below a function that reads it, or rebound after one that reads it, is an error."""
    stmts = getattr(prog, "stmts", None) or []
    def targets(st):
        return [t for t in (st.targets if isinstance(st.targets, (list, tuple)) else [st.targets]) if t.__class__ in (Name, PBind) and t.name != "_"]
    top = {}
    for st in stmts:
        if st.__class__ is Assign:
            for t in targets(st):
                top.setdefault(t.name, st.line)
    out, bound, reads = toplevel_fn_order(stmts) + toplevel_type_order(stmts), {}, {}
    for st in stmts:                                   # a `forward fn` inside an impl is defined later in that impl
        if st.__class__.__name__ == "ImplDecl":
            ms = list(getattr(st, "members", None) or [])
            for k, m in enumerate(ms):
                if m.__class__.__name__ == "FnDecl" and m.body is None and "forward" in (m.flags or ()):
                    if not any(x.__class__.__name__ == "FnDecl" and x.body is not None and x.name == m.name for x in ms[k + 1:]):
                        out.append(Diag(m.line, f"`forward fn {m.name}` is never defined: write the method with its body later in the same `impl`"))
    for st in stmts:
        fds = st.clauses if st.__class__.__name__ == "FnGroup" else [st] if st.__class__.__name__ == "FnDecl" else []
        for fd in fds:
            for nm, ln in _fn_free_names(fd).items():
                if nm in top:
                    if nm not in bound:
                        out.append(Diag(fd.line, f"`{fd.name}` reads `{nm}`, which is bound below it (line {top[nm]}): a function sees only the names bound above it"))
                    else:
                        reads.setdefault(nm, fd)
        if not fds and not st.__class__.__name__.endswith("Decl"):    # a top-level statement reads only names bound above it (a declaration's methods see fields, so it is left alone)
            for nm, ln in _free_names(st, set()).items():
                if nm in top and nm not in bound and not (st.__class__ is Assign and nm in [t.name for t in targets(st)]):
                    out.append(Diag(ln or getattr(st, "line", 0), f"`{nm}` is used before it is bound (line {top[nm]}): a name must be bound above where it is used"))
        if st.__class__ is Assign:
            for t in targets(st):
                if t.name in bound:
                    fd = reads.get(t.name)
                    if fd is not None:
                        out.append(Diag(st.line, f"`{t.name}` is read by function `{fd.name}` (line {fd.line}), so this later binding would not be the one it sees: give it a new name"))
                else:
                    bound[t.name] = st.line
    return out


def toplevel_fn_order(stmts, who=""):
    """A function is declared before it is used: a call (or mention) of a top-level function above its declaration is an error unless
    a `forward fn` signature came first (spec section 4, Order)."""
    def fns_of(st):
        return st.clauses if st.__class__.__name__ == "FnGroup" else [st] if st.__class__.__name__ == "FnDecl" else []
    decl, fwd, fwd_tp = {}, set(), {}
    for i, st in enumerate(stmts):
        for fd in fns_of(st):
            if fd.body is None or "forward" in (fd.flags or ()):
                fwd.add(fd.name)
                fwd_tp.setdefault(fd.name, (len(fd.tparams or []), fd.line))
            else:
                decl.setdefault(fd.name, (i, fd.line, len(fd.tparams or [])))
    out, seen = [], set()
    for nm, (ntp, fl) in fwd_tp.items():                  # the definition has the signature's number of type parameters
        if nm in decl and decl[nm][2] != ntp:
            out.append(Diag(decl[nm][1], f"{who}`{nm}` has {decl[nm][2]} type parameter{'s' if decl[nm][2] != 1 else ''}, but its `forward fn` (line {fl}) has {ntp}: the definition must match the signature"))
    for i, st in enumerate(stmts):
        cl = fns_of(st)
        reads = {}
        for fd in cl:
            for nm, ln in _fn_free_names(fd).items():
                reads.setdefault(nm, fd.line)
        if not cl:
            for nm, ln in _free_names(st, set()).items():
                reads.setdefault(nm, ln or getattr(st, "line", 0))
        for nm, ln in reads.items():
            # a `forward` line lets a function body reach a later function (mutual recursion); top-level code must follow the order
            if nm in decl and decl[nm][0] > i and (nm not in fwd or not cl) and (nm, ln) not in seen:
                seen.add((nm, ln))
                if "<" in nm or not cl:            # an overload, or top-level code: only the move is offered
                    out.append(Diag(ln or 0, f"{who}`{shown_name(nm)}` is used before its declaration (line {decl[nm][1]}): move it up"))
                    continue
                out.append(Diag(ln or 0, f"{who}`{nm}` is used before its declaration (line {decl[nm][1]}): move it up, or write `forward fn {nm}(...)` first"))
    return out


def toplevel_type_order(stmts, who=""):
    """A type is declared before it is used, like a function: a `tuple`, `enum`, `interface` or `type alias` named above its declaration
    is an error unless a `forward tuple X` / `forward enum X` signature came first (mutually recursive types). A `forward` must be
    defined later, as the same kind with the same number of type parameters."""
    fwd = {f[1]: f for f in getattr(stmts, "fwd", ())}
    kinds = {"TupleDecl": "tuple", "EnumDecl": "enum", "IfaceDecl": "interface", "AliasDecl": "alias"}
    decl = {}
    for i, st in enumerate(stmts):
        k = kinds.get(st.__class__.__name__)
        if k:
            decl.setdefault(st.name, (i, st.line, k, len(getattr(st, "tparams", None) or [])))
    out = []
    for nm, (kind, _n, ntp, line, pos) in ((f[1], f) for f in fwd.values()):
        d = decl.get(nm)
        if d is None or d[2] != kind:
            out.append(Diag(line, f"{who}`forward {kind} {nm}` is never defined: write the {kind} with its fields or cases later in the file"))
        elif d[3] != ntp:
            out.append(Diag(line, f"{who}`forward {kind} {nm}` has {ntp} type parameter{'s' if ntp != 1 else ''}, but the declaration at line {d[1]} has {d[3]}"))
    seen = set()
    for i, st in enumerate(stmts):
        nodes = []
        _walk(st, nodes)
        tps = {x.name for x in nodes if x.__class__.__name__ == "TParam"}
        for x in nodes:
            if x.__class__.__name__ != "TName":
                continue
            p = x.path
            if not (isinstance(p, (list, tuple)) and len(p) == 1 and isinstance(p[0], str)):
                continue
            nm = p[0]
            if nm in decl and nm not in tps and decl[nm][0] > i and not (nm in fwd and fwd[nm][4] <= i) and (nm, st.line) not in seen:
                seen.add((nm, st.line))
                out.append(Diag(getattr(x, "line", None) or st.line, f"{who}the type `{nm}` is used before its declaration (line {decl[nm][1]}): move it up, or write `forward {decl[nm][2]} {nm}` first"))
    out.extend(tuple_cycle_diags(stmts, who))
    return out


def _inline_refs(n, kinds, tps, inline, out):
    """Declared tuples and enums that `n` holds by value. A type argument of a library container (`List[Dyn]`, `Dict[...]`)
    is stored behind a handle, so it does not make the holder bigger and is not counted."""
    if isinstance(n, (list, tuple)):
        for x in n:
            _inline_refs(x, kinds, tps, inline, out)
        return
    if not hasattr(n, "_fields"):
        return
    if n.__class__.__name__ == "TName":
        p = n.path
        nm = p[0] if isinstance(p, (list, tuple)) and len(p) == 1 and isinstance(p[0], str) else None
        if nm is not None and nm in kinds and nm not in tps and inline:
            out.add(nm)
        _inline_refs(n.groups, kinds, tps, inline and (nm is None or nm in kinds or nm in tps), out)
        return
    for f in n._fields:
        _inline_refs(getattr(n, f, None), kinds, tps, inline, out)


def tuple_cycle_diags(stmts, who=""):
    """Recursion may not pass through a tuple: a tuple has a fixed size, so no cycle of declared types may contain one, whether
    the cycle runs through other tuples or through enums. A cycle made only of enums is fine (`enum Tree` whose cases hold `Tree`)."""
    kinds = {}
    for st in stmts:
        if st.__class__.__name__ in ("TupleDecl", "EnumDecl"):
            kinds[st.name] = st
    edges = {}
    for name, st in kinds.items():
        nodes = []
        _walk(st, nodes)
        tps = {x.name for x in nodes if x.__class__.__name__ == "TParam"}
        refs = set()
        _inline_refs(st, kinds, tps, True, refs)
        edges[name] = refs
    out = []
    for name, st in kinds.items():
        if st.__class__.__name__ != "TupleDecl":
            continue
        seen, todo = set(), list(edges[name])
        while todo:
            t = todo.pop()
            if t == name:
                out.append(Diag(st.line, f"{who}`tuple {name}` refers to itself through a cycle of types: recursion may not pass through a tuple, because a tuple has a fixed size"))
                break
            if t not in seen:
                seen.add(t)
                todo.extend(edges.get(t, ()))
    return out


def check_package_access_diags(prog, search_dir):
    return check_package_access(prog, search_dir) if search_dir is not None else []


TF_MAX_NODES = 4000       # a type function's argument larger than this (counted as a tree) stops the reduction too
TF_FUEL = 64               # reductions of type functions allowed in one use before the checker gives up (see apply_tfun)
KEY_WARN_DEFAULT = 64        # bytes: a Dict key or Set element above this gets a warning (Spec section 6)


def check_key_sizes(prog, threshold):
    """Warn about a Dict key or Set element type whose fixed size is above the threshold."""
    from .effects import _children
    from .layout import layout, type_decls
    decls = type_decls(prog)
    diags, todo = [], [(prog, 0)]
    while todo:
        n, line = todo.pop()
        line = getattr(n, "line", None) or line
        if n.__class__ is TName and len(n.path) == 1 and n.path[0] in ("Dict", "Set") and n.groups and len(n.groups[0]) >= 1:
            kt = n.groups[0][0]
            r = layout(kt, decls)
            if r is not None and r[0] > threshold:
                what = "key" if n.path[0] == "Dict" else "element"
                diags.append(Diag(line, f"a {n.path[0]} {what} of {r[0]} bytes is above the {threshold}-byte warning size: "
                                        f"keys are copied and hashed whole, so key on a small id or a Keyword instead", "warning"))
        todo.extend((c, line) for c in _children(n))
    return diags


def check_program(prog, prelude_names, search_dir=None, key_warn=KEY_WARN_DEFAULT, type_fuel=None, eval_fuel=None, strict_safety=False, prove_all=False):
    from .cteval import CtEval
    CT[0] = CtEval(prog, search_dir, eval_fuel)
    try:
        STRICT_SAFETY[0] = strict_safety
        PROVE_ALL[0] = prove_all or PROVE_FORCED[0]
        return _check_program(prog, prelude_names, search_dir, key_warn, type_fuel)
    finally:
        CT[0] = None


class _Entry:
    """One argument of an overloaded call, for matching it against a method: its label, its `ref`/`move` mode, its type (None when
    unknown), and for a trailing function (`trail`) the number of its parameters (-1: any number)."""
    __slots__ = ("label", "mod", "t", "arity", "trail")

    def __init__(self, label, mod, t, arity=None, trail=False):
        self.label, self.mod, self.t, self.arity, self.trail = label, mod, t, arity, trail


def shown_signature(fd):
    """A declaration's signature as the program writes it (`collide(a Ball, w Wall) Bool`), for a message about an overload."""
    base = fd.name.split("<")[0]
    ps = ", ".join(f"{p.name} {type_key(p.type)}" for p in fd.params or [] if p.type is not None)
    return f"{base}({ps})" + (f" {type_key(fd.ret)}" if fd.ret is not None else "")


def shown_name(name):
    """An overload's name as written: `collide<Ball, Ball>` is shown as `collide(Ball, Ball)`."""
    i = name.find("<")
    return name if i < 0 else name[:i] + "(" + name[i + 1:-1] + ")"


def type_key(t):
    """The text of a parameter's type as written, for naming an overload (`Ball`, `List[Int]`, `(Int, String)`, `(Int) -> Int`)."""
    c = t.__class__
    if c is TFn:
        ps = ", ".join(type_key(pt) for _l, pt in (t.params or []))
        return f"({ps}) -> {type_key(t.ret) if t.ret is not None else '()'}"
    if c is TName:
        g = "".join(f"[{', '.join(type_key(x) for x in grp)}]" for grp in t.groups or [])
        return ".".join(t.path) + g
    if c is TTuple:
        return "(" + ", ".join(type_key(i[1]) if isinstance(i, tuple) else type_key(i) for i in t.items) + ")"
    if c is TUnion:
        return " | ".join(type_key(m) for m in t.members)
    if c is TAny:
        return "any " + " + ".join(type_key(x) for x in [t.iface] + list(t.also or []))
    return repr(t)


def _check_program(prog, prelude_names, search_dir, key_warn, type_fuel):
    ck = Checker(prelude_names)
    if type_fuel:
        ck.tf_fuel = type_fuel
    ck.search_dir = search_dir
    diags = ck.check(prog)
    diags.extend(check_package_access_diags(prog, search_dir))
    if search_dir is not None:
        diags.extend(check_package_structure(prog, search_dir))
    if key_warn:
        diags.extend(check_key_sizes(prog, key_warn))
    from .effects import check_effects
    seen = {(d.line, d.msg) for d in diags}
    for line, msg in check_effects(prog, search_dir):
        if (line, msg) not in seen:
            diags.append(Diag(line, msg))
    return diags
