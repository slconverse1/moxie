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
# prelude value types that are not scalars: a union member of one of these is known to the checker
PRELUDE_VALUE_NAMES = {"Unit", "Keyword", "Duration", "Secret", "Error", "Atom", "Range", "Timer", "Cancel"}
# The value interfaces these types hold, as the spec and the run time show them. A value interface not listed is refused (the spec
# gives numbers and String only for Numeric, Addable and Read).
PRELUDE_VALUE_IMPLS = {
    "Duration": {"Show", "Equatable", "Ordered", "Hashable"},
    "Keyword": {"Show", "Equatable", "Ordered", "Hashable"},
    "Error": {"Show", "Equatable", "Ordered", "Hashable"},
    "Unit": {"Show", "Equatable", "Hashable"},
    "Atom": {"Show", "Equatable", "Hashable"},
    "Range": {"Show", "Equatable", "Hashable"},
    "Secret": {"Show"},
    "Timer": {"Show", "Equatable"},                             # a resource: not a Dict key
    "Cancel": {"Show", "Equatable", "Hashable"},
}
VALUE_IFACES = {"Equatable", "Ordered", "Hashable", "Show", "Read", "Addable", "Numeric"}
PRELUDE_CTOR_IFACES = {"Functor", "Applicative", "Monad"}     # prelude interfaces over a type constructor: a type of the program has one by `impl Monad[Box]`
PRELUDE_CTOR_IMPLIES = {"Monad": {"Applicative", "Functor"}, "Applicative": {"Functor"}}     # an impl of the one implies the others it embeds
BUILTIN_IMPLS = {
    "Equatable": SCALAR_NAMES,
    "Ordered": NUM_NAMES | {"String", "Char"},
    "Hashable": INT_NAMES | {"Decimal", "Double", "Float", "String", "Char", "Bool"},
    "Show": SCALAR_NAMES,
    "Read": SCALAR_NAMES,
    "Addable": NUM_NAMES | {"String"},
    "Numeric": NUM_NAMES,
}
# How each built-in head meets the prelude's value interfaces (spec: a collection has no order and no hash; Option and Result take
# their elements' interfaces; a Stream has none of them). "elements": the interface holds when every element type written holds it;
# "no": only the program's own impl gives it.
_COLL = ({"Show", "Equatable"}, {"Ordered", "Numeric", "Hashable"})
HEAD_IFACE_RULES = {
    "List": _COLL, "Array": _COLL, "Dict": _COLL, "Set": _COLL, "Ring": _COLL,
    "Option": ({"Show", "Equatable", "Hashable"}, {"Ordered", "Numeric"}),
    "Result": ({"Show", "Equatable", "Hashable"}, {"Ordered", "Numeric"}),
    "Stream": (set(), {"Show", "Equatable", "Ordered", "Numeric", "Hashable"}),
}


def head_iface_rule(head, iface):
    """"elements", "no", or None (the checker does not know) for a built-in head and a prelude value interface."""
    rule = HEAD_IFACE_RULES.get(head)
    if rule is None:
        return None
    if iface in rule[0]:
        return "elements"
    if iface in rule[1]:
        return "no"
    return None


COLLECTION_NO_BUILTIN = {"Ordered", "Numeric", "Hashable"}      # prelude value interfaces no built-in collection has (spec: numbers, Char, String, and the scalar keys)
BUILTIN_HEADS = ("List", "Array", "Dict", "Set", "Ring", "Option", "Result", "Stream")      # built-in heads whose methods are the prelude's and the program's own
BUILTIN_COLLECTIONS = ("List", "Array", "Dict", "Set")      # built-in types whose methods are the prelude's and the program's own
DERIV_IFACE = {"eq": "Equatable", "ord": "Ordered", "show": "Show", "read": "Read", "hash": "Hashable"}


def _tn(x):
    if isinstance(x, str):
        return x
    path = getattr(x, "path", None)
    return path[-1] if path else None


NOCONST = object()
NOANY = object()
ELEM_INT = set()         # ids of the `Array(...)` calls whose elements the checker found to be Int (the formatter drops a written `[Int]` there)
CT = [None]            # the compile-time evaluator of the program being checked (cteval.CtEval)
CT_CTX = [False]       # True only in a constant context (a size, a type-level number, a top-level constant binding): spec, Compile-time evaluation


def const_in_ctx(e, env):
    """const_eval for a constant context: a user function may run at compile time here, and only here."""
    old = CT_CTX[0]
    CT_CTX[0] = True
    try:
        return const_eval(e, env)
    finally:
        CT_CTX[0] = old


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
    if c is Call and CT[0] is not None and CT_CTX[0] and CT[0].key_of(e.fn) is not None:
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


_GENERATED = re.compile(r"`?(?<![\w~])([A-Za-z_]\w*)~(dec|raw)`?(?!\w)")


def plain_decorator_names(msg):
    """A message in the words of the program: the generated names of a decorated function (`f~dec`, `f~raw`) say what they are."""
    return _GENERATED.sub(lambda m: f"`{m.group(1)}` (decorated)" if m.group(2) == "dec" else f"the body of `{m.group(1)}`", msg)


class Diag:
    def __init__(self, line, msg, kind="error"):
        self.line, self.msg, self.kind = line, plain_decorator_names(msg), kind

    def __str__(self):
        return f"line {self.line}: {self.kind}: {self.msg}"


SCALARS_FOR_PAT = INTS | {"String", "Bool", "Char", "Float", "Double", "Decimal", "Byte"}


LOCAL_TYS = {}      # id(FnDecl) -> (FnDecl, [(checker type, written int type)] of its locals), read by the interpreter for frame sizes
ARM_PATH = []        # the `when` arms and `if` branches being checked, outermost first: (id(node), index) per level

def arm_iter(group, iterable):
    """Iterate the arms (or branches) of `group`, with each one on ARM_PATH while its body is checked (for frame sizes)."""
    for i, item in enumerate(iterable):
        ARM_PATH.append((id(group), i))
        try:
            yield item
        finally:
            ARM_PATH.pop()

LOCAL_VARS = []      # one registry per function whose body is being checked: its locals, keyed by (name, line) (the parameters are cleared out)


class Var:
    __slots__ = ("ty", "resource", "depth", "size", "kind", "fnstore", "inttype", "cv", "cfields", "elwt", "caps", "space")

    def __init__(self, ty=None, resource=False, depth=0):
        self.ty, self.resource, self.depth = ty, resource, depth
        if SESS["on"] and _is_endpoint(ty):
            SESS["vars"].append(self)
        self.size = None                 # the element count of a fixed-size Array known from the text
        self.space = None                # the memory class of the value (S, T, readonly, scalar), set when it is bound inside a loop; None when unknown
        self.inttype = None              # the written integer type (`UInt8`) of an annotated binding or parameter: its width for shift checks
        self.elwt = None                 # the written sized-integer element type of a List/Array/Ring (`List[Int8]`)
        self.cfields = None              # field name -> constant int, for a binding to a tuple constructor with constant int fields (outside any loop)
        self.cv = None                   # the constant value of an annotated sized-integer binding written as a constant (`a Int8 = 100`), outside any loop
        self.fnstore = False             # a List, Array, or Dict whose elements are written functions (`Dict[String, (Int) -> Int][4]()`)
        self.kind = None                 # "Set" or "Dict" for a variable bound to an empty `Set()` or `Dict()` (its element type is still open)
        self.caps = None                 # for a variable bound to a lambda: the names it captures, even when their types are not settled yet


SESS = {"vars": [], "names": {}, "on": False, "line": 0, "escaped": set()}      # session endpoints seen while checking one function (the `session` package)


def is_choice_state(chk, t):
    """True for the three-party forms `Decide[k1, l1, S1, ...]` and `Offer[Chooser, k1, l1, S1, ...]`.
    The two-party `session.Offer[S1, S2]` (a list of states) is not one, and keeps its old shape."""
    if t.__class__ is not TName or len(t.path) != 2 or t.path[0] not in getattr(chk, "sess_alias", ()) or not t.groups:
        return False
    args = t.groups[0]
    if not args or args[0].__class__ is not TName or args[0].groups or len(args[0].path) != 1:
        return False
    labels = getattr(chk, "protocol_label_names", ())
    if t.path[1] == "Decide":
        return args[0].path[0] in labels
    if t.path[1] == "Offer":
        return args[0].path[0] in getattr(chk, "protocol_role_names", ()) and len(args) > 1 and args[1].__class__ is TName and args[1].path[0] in labels
    return False


def _is_endpoint(ty):
    """A session endpoint, or a role of a three-party conversation: both are used up by each step (see `_endpoint_state`)."""
    return ty.__class__ is tuple and len(ty) > 2 and ty[0] == "app" and (ty[1] in ("Endpoint", "Role") or ty[1].endswith((".Endpoint", ".Role")))


def _endpoint_state(ty):
    """The protocol steps an endpoint or role still has: an endpoint's state is its first type argument, a role's its third."""
    return ty[2][2] if ty[1] in ("Role", "session.Role") or ty[1].endswith(".Role") else ty[2][0]


FORGET = [None]        # called with a name when a scope binds it again (a rebinding or a shadow): facts about the old one are stale


class VarDict(dict):
    __slots__ = ("owner",)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def __setitem__(self, k, v):
        if SESS["on"] and v.__class__ is Var and _is_endpoint(v.ty):
            SESS["names"][v] = (k, SESS["line"])
        if LOCAL_VARS and v.__class__ is Var:
            # one local per name per source line: a body checked twice, or a placeholder replaced by its assignment, is one local
            reg = LOCAL_VARS[-1]
            key = (k, SESS["line"], tuple(ARM_PATH))
            old = reg.get(key)
            if old is None or (old.ty is None and v.ty is not None):
                reg[key] = v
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
            if c is EnumDecl:                      # a case is imported with its enum's visibility
                for cs in st.cases or []:
                    vis.setdefault(cs.name, vis[st.name])
        elif c is ProtocolDecl and st.vis == "export":       # only an exported protocol is a name of the package
            vis[st.name] = "export"
        elif c is Assign:
            for t in st.targets if isinstance(st.targets, (list, tuple)) else [st.targets]:
                if t.__class__ in (Name, PBind):
                    vis[t.name] = st.vis if st.vis in ("export", "internal") else "file"
    return vis


def check_package_access(prog, search_dir):
    """Using another package's `internal` or file-local name is a compile error (Spec section 5)."""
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
                if v is None:
                    diags.append(Diag(st.line, f"`{nm}` is not in package {key}"))
                elif v in ("internal", "file"):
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
    """Import cycles, an import that clashes with a name in the file, and a module-level name bound twice in a library file (Spec section 5)."""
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
        bound = [import_pair(nm)[1] for nm in (st.names or [])] or [st.alias or st.pkg[-1]]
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


_LAZY_ARGS = set()          # ids of the nodes inside an argument for a `lazy` field: a thunk, so reading them is not an eager read


def _lazy_arg_ids(stmts):
    """The ids of every node in an argument at a `lazy` field's position, in a call of a tuple declared in this file."""
    spec = {}
    for st in stmts:
        if st.__class__.__name__ == "TupleDecl" and any(getattr(f, "lazy", False) for f in st.fields or []):
            spec[st.name] = [(i, f.name) for i, f in enumerate(st.fields) if getattr(f, "lazy", False)]
        if st.__class__.__name__ == "EnumDecl":
            for c in st.cases or []:
                if any(getattr(f, "lazy", False) for f in c.fields or []):
                    spec[c.name] = [(i, f.name) for i, f in enumerate(c.fields) if getattr(f, "lazy", False)]
    ids = set()
    if not spec:
        return ids
    nodes = []
    for st in stmts:
        _walk(st, nodes)
    for c in nodes:
        if c.__class__ is not Call or c.fn.__class__ is not Name or c.fn.name not in spec:
            continue
        pos = 0
        for a in c.args:
            if a.mod in ("spread", "comp", "using"):
                continue
            lab = a.label[1] if isinstance(a.label, tuple) else a.label
            if lab is None:
                lazy = any(i == pos for i, _n in spec[c.fn.name])
                pos += 1
            else:
                lazy = any(n == lab for _i, n in spec[c.fn.name])
            if lazy:
                sub = []
                _walk(a.expr, sub)
                ids.update(id(x) for x in sub)
    return ids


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
    return {x.name: x.line for x in nodes if x.__class__ is Name and x.name not in bound and id(x) not in _LAZY_ARGS}


def toplevel_order_diags(prog):
    """The entry file's top level, read in order. A function sees only the names bound above it, and the name it saw stays
    what it saw: a top-level name that is bound below a function that reads it, or rebound after one that reads it, is an error."""
    stmts = getattr(prog, "stmts", None) or []
    _LAZY_ARGS.clear()
    _LAZY_ARGS.update(_lazy_arg_ids(stmts))
    def targets(st):
        return [t for t in (st.targets if isinstance(st.targets, (list, tuple)) else [st.targets]) if t.__class__ in (Name, PBind) and t.name != "_"]
    top = {}
    fwd = {}                                            # `forward b Int`: b is read by functions and lazy bindings before its definition
    for st in stmts:
        if st.__class__.__name__ == "ForwardBind":
            fwd[st.name] = st.line
            top.setdefault(st.name, st.line)
        if st.__class__ is Assign:
            for t in targets(st):
                top.setdefault(t.name, st.line)
    out, bound, reads = toplevel_fn_order(stmts) + toplevel_type_order(stmts), {}, {}
    for st in stmts:                                   # a `forward` binding is module-level only
        for fd in (st.clauses if st.__class__.__name__ == "FnGroup" else [st] if st.__class__.__name__ == "FnDecl" else []):
            nodes = []
            _walk(fd.body, nodes)
            for x in nodes:
                if x.__class__.__name__ == "ForwardBind":
                    out.append(Diag(x.line, f"`forward {x.name}` belongs at the top level of the file, not inside `{fd.name}`"))
    for st in stmts:
        if st.__class__.__name__ == "ForwardBind" and not any(
                st2.__class__ is Assign and st.name in [t.name for t in targets(st2)] for st2 in stmts):
            out.append(Diag(st.line, f"`forward {st.name}` is never defined: write `{st.name} = ...` later in the file"))
    # the forward names each function reads, directly or through the functions it calls
    # A lazy top-level binding reads its names when it is first read, so a binding that reads a forward name counts like a function
    # that does: an eager statement that reads the binding reads the forward name too.
    defs = []
    for st in stmts:
        for fd in (st.clauses if st.__class__.__name__ == "FnGroup" else [st] if st.__class__.__name__ == "FnDecl" else []):
            defs.append((fd.name, _fn_free_names(fd)))
        if st.__class__ is Assign and getattr(st, "lazy", False):
            for t in targets(st):
                defs.append((t.name, _free_names(st.value, set())))
    fn_reads = {}
    for name, free in defs:
        fn_reads.setdefault(name, set()).update(nm for nm in free if nm in fwd)
    changed = True
    while changed:
        changed = False
        for name, free in defs:
            for nm in free:
                if nm in fn_reads and not fn_reads[nm] <= fn_reads.get(name, set()):
                    fn_reads.setdefault(name, set()).update(fn_reads[nm])
                    changed = True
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
                if nm in fwd:
                    continue                             # a function may read a forward name before its definition
                if nm in top:
                    if nm not in bound:
                        out.append(Diag(fd.line, f"`{fd.name}` reads `{nm}`, which is bound below it (line {top[nm]}): a function sees only the names bound above it"))
                    else:
                        reads.setdefault(nm, fd)
        if not fds and not st.__class__.__name__.endswith("Decl") and st.__class__.__name__ != "ForwardBind":    # a top-level statement reads only names bound above it (a declaration's methods see fields, so it is left alone)
            lazy_bind = st.__class__ is Assign and getattr(st, "lazy", False)
            for nm, ln in _free_names(st, set()).items():
                if nm in top and nm not in bound and not (st.__class__ is Assign and nm in [t.name for t in targets(st)]):
                    if nm in fwd and lazy_bind:
                        continue                         # a lazy binding runs on its first read, after the definition
                    if nm in fwd:
                        out.append(Diag(ln or getattr(st, "line", 0), f"`{nm}` is read before its definition (line {fwd[nm]}): a forward name is read only inside a lazy binding or a function body"))
                        continue
                    out.append(Diag(ln or getattr(st, "line", 0), f"`{nm}` is used before it is bound (line {top[nm]}): a name must be bound above where it is used"))
            if not lazy_bind:
                for nm in _free_names(st, set()):
                    for fw in fn_reads.get(nm, ()):
                        if fw not in bound and not (st.__class__ is Assign and fw in [t.name for t in targets(st)] and fw not in fwd):
                            out.append(Diag(getattr(st, "line", 0), f"`{nm}` reads the forward name `{fw}` before its definition (line {fwd[fw]}): call it after `{fw}` is bound"))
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
    out.extend(finite_value_diags(stmts, who))
    out.extend(recursive_lazy_diags(stmts, who))
    return out


def _needs(n, decl, tps):
    """The declared tuples and enums that a value of the type `n` must contain, so that a value of `n` can exist only if each of
    them has a finite value. `Array[T][n]` needs `T`. A library container (`List`, `Dict`, `Set`) is empty when it has no
    elements, and an unknown type name is taken to be finite, so neither adds a requirement."""
    if isinstance(n, (list, tuple)):
        return set().union(*[_needs(x, decl, tps) for x in n]) if n else set()
    if not hasattr(n, "_fields"):
        return set()
    if n.__class__.__name__ == "TName":
        p = n.path
        nm = p[0] if isinstance(p, (list, tuple)) and len(p) == 1 and isinstance(p[0], str) else None
        if nm is None or nm in tps:
            return set()
        if nm in decl:
            return {nm}
        if nm == "Array":
            return _needs(n.groups, decl, tps)
        return set()
    if "Fn" in n.__class__.__name__ or "Func" in n.__class__.__name__:
        return set()                      # a function value holds its captured values behind a handle
    out = set()
    for f in n._fields:
        out |= _needs(getattr(n, f, None), decl, tps)
    return out


def recursive_lazy_diags(stmts, who=""):
    """A derived `show`, `eq`, `ord` or `hash` walks every field, so a tuple with a `lazy` field whose type leads back to the tuple
    would never finish: it is a compile error to derive one of them. Write the `impl` by hand instead."""
    decl = {}
    for st in stmts:
        if st.__class__.__name__ in ("TupleDecl", "EnumDecl"):
            decl[st.name] = st

    def names_in(node):
        nodes = []
        if node is not None:
            _walk(node, nodes)
        return {x.path[-1] for x in nodes if x.__class__.__name__ == "TName" and isinstance(x.path, (list, tuple))
                and x.path and isinstance(x.path[-1], str)}

    edges = {}
    for name, st in decl.items():
        if st.__class__.__name__ == "TupleDecl":
            parts = [getattr(f, "type", None) for f in (st.fields or [])]
        else:
            parts = [getattr(f, "type", None) for c in (st.cases or []) for f in (getattr(c, "fields", None) or [])]
        edges[name] = set().union(*[names_in(t) for t in parts]) if parts else set()

    def lazy_parts(st):
        """(the lazy field or payload, its type) for each `lazy` field of a tuple, or of a case of an enum."""
        if st.__class__.__name__ == "TupleDecl":
            return [(f, f.type) for f in (st.fields or []) if getattr(f, "lazy", False)]
        return [(f, f.type) for c in (st.cases or []) for f in (getattr(c, "fields", None) or []) if getattr(f, "lazy", False)]

    def reaches(start, target):
        seen, stack = set(), list(start)
        while stack:
            x = stack.pop()
            if x == target:
                return True
            if x not in seen:
                seen.add(x)
                stack.extend(edges.get(x, ()))
        return False

    out = []
    for name, st in decl.items():
        bad = [d for d in (st.derivs or []) if d in ("show", "eq", "ord", "hash")]
        if not bad:
            continue
        for f, t in lazy_parts(st):
            if reaches(names_in(t), name):
                out.append(Diag(getattr(f, "line", None) or st.line,
                                f"{who}`{name}` can't derive `{bad[0]}`: its lazy field `{f.name or 'payload'}` leads back to `{name}`, so the derived code would follow the cycle forever. Write the `impl` by hand"))
                break
    return out


def finite_value_diags(stmts, who=""):
    """Every tuple and enum must have a finite value: a value can exist only if the recursion can end. The types that have one are
    found by repeating: a tuple is finite when each of its fields' types is finite, and an enum when one of its cases is. A type
    that never gets in is one whose every value contains another value of it, so the program can't build one."""
    decl = {}
    for st in stmts:
        if st.__class__.__name__ in ("TupleDecl", "EnumDecl"):
            decl[st.name] = st
    needs = {}
    for name, st in decl.items():
        nodes = []
        _walk(st, nodes)
        tps = {x.name for x in nodes if x.__class__.__name__ == "TParam"}
        if st.__class__.__name__ == "TupleDecl":
            # a lazy field holds a thunk of one fixed size, so its type need not end: `tuple Stream(value Int, lazy rest Stream)` is finite
            fieldreqs = [_needs(getattr(f, "type", None), decl, tps) for f in (st.fields or []) if not getattr(f, "lazy", False)]
            needs[name] = [set().union(*fieldreqs)] if fieldreqs else [set()]
        else:
            cases = []
            for c in (st.cases or []):
                cf = [f for f in (getattr(c, "fields", None) or []) if not getattr(f, "lazy", False)]     # a lazy payload is a thunk
                cases.append(set().union(*[_needs(getattr(f, "type", None), decl, tps) for f in cf]) if cf else set())
            needs[name] = cases or [set()]
    finite = set()
    changed = True
    while changed:
        changed = False
        for name, st in decl.items():
            if name in finite:
                continue
            ok = needs[name][0] <= finite if st.__class__.__name__ == "TupleDecl" else any(r <= finite for r in needs[name])
            if ok:
                finite.add(name)
                changed = True
    out = []
    for name, st in decl.items():
        if name in finite:
            continue
        kind = "tuple" if st.__class__.__name__ == "TupleDecl" else "enum"
        out.append(Diag(st.line, f"{who}`{kind} {name}` has no finite value: every value of it contains another value of a type it needs, so the recursion never ends. Give it a case or a field that can end the recursion, such as an empty `List`, `Dict`, or a case with no payload"))
    return out


def import_bound(st):
    """The names an import binds in this file."""
    if st.names:
        return [import_pair(nm)[1] for nm in st.names]
    return [st.alias or st.pkg[-1]]


def check_import_use(prog):
    """Every import must be used (Spec section 5): each name it binds must appear somewhere else in the file."""
    return [Diag(st.line, f"`{b}` is imported but never used: remove the import, or use `{b}`")
            for st in unused_imports(prog) for b in import_bound(st)]


def unused_imports(prog):
    """The import statements none of whose names is used (or whose package exports a unit the file uses). The compiler does
    not check or load the package of such an import: the import is an error, and its package is not compiled."""
    from .effects import _children
    used = set()
    origins = getattr(prog, "unit_origin", {})
    unit_names = set(getattr(prog, "unit_used", ()))
    used_pkgs = {origins[u] for u in unit_names if u in origins}
    stack = [s for s in prog.stmts if s.__class__ is not ImportDecl]
    while stack:
        n = stack.pop()
        if not hasattr(n, "_fields"):
            continue
        for f in n._fields:
            v = getattr(n, f, None)
            if f == "name" and isinstance(v, str):
                used.add(v)
            elif f == "path" and isinstance(v, list) and v and isinstance(v[0], str):
                used.add(v[0])
        stack.extend(_children(n))
    # a units-only use: `2.5 km` counts as a use of the package that exports km
    return [st for st in prog.stmts if st.__class__ is ImportDecl
            if any(b not in used for b in import_bound(st)) and not (not st.names and tuple(st.pkg) in used_pkgs)]


def check_package_access_diags(prog, search_dir):
    diags = check_import_use(prog)
    return diags + (check_package_access(prog, search_dir) if search_dir is not None else [])


TF_MAX_NODES = 4000       # a type function's argument larger than this (counted as a tree) stops the reduction too


TF_FUEL = 1000               # reductions of type functions allowed in one use before the checker gives up (see apply_tfun)
TF_TAIL_FUEL = 10000   # steps of a tail call (a type function whose result is itself the same call), counted apart from TF_FUEL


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

# `moxie check --types`: a warning for each binding whose type the checker cannot work out
WARN_UNKNOWN_TYPES = [False]

STRICT = [False]                # `--strict` on the command line: every warning is an error
