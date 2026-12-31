"""Operators checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
import copy
import itertools
import os
import re
from .ast import *
from .pexpr import MUT_RE
from .values import UTAGS
from . import tys
from . import rxtype, units
from .refinecheck import RefineMixin
from .check_base import (
    INTS,
    NOANY,
    _tn,
    tshow,
    tys,
)


def _builtin_iface_members(name):
    """The member names of a built-in interface (`Ordered`, `Numeric`, ...), read from the source the checker compiles them from;
    None for a name that is not built in."""
    from .check import Checker as _C
    src = getattr(_C, "BUILTIN_IFACE_SRC", "")
    cur, out = None, {}
    for line in src.split("\n"):
        m = re.match(r"interface (\w+)", line)
        if m:
            cur = m.group(1)
            out[cur] = set()
            continue
        m = re.match(r"\s+(?:static )?fn (\S+?)[\(\[]", line)
        if m and cur is not None:
            out[cur].add(m.group(1))
    got = out.get(name)
    return None if got is None else set(got)


class OperatorsMixin:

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

    def op_side(self, impl, t, tn):
        """The checker type of a written type `t` in an operator impl for the tuple or enum `tn`: `Self` is `tn`.  None when it can't be told."""
        if t is None:
            return None
        if t.__class__ is TName and t.path == ["Self"] and not t.groups:
            return ("named", tn)
        try:
            return self.ty_of_type(t)
        except Exception:
            return None

    def user_op_result(self, n, op, a, b):
        """`x op y` where `x` is a tuple or enum with `impl`s of `op`: the impl whose right-hand type is `y`'s gives the result type.
        A right-hand type that no impl takes is an error, and so is a right-hand type the impls can't be told apart from."""
        cands = self.op_impls.get((a[1], op))
        if not cands or b is None or not (isinstance(b, str) or (b.__class__ is tuple and b[0] == "named")):
            return NOANY
        shown = []
        for st, rt, ret in cands:
            want = self.op_side(st, rt, a[1])
            if want is None:
                return NOANY
            if want == b:
                return self.op_side(st, ret, a[1]), None
            shown.append(tshow(want))
        art = lambda x: ("an " if x[:1] in "AEIOU" else "a ") + x
        takes = "the impl takes" if len(shown) == 1 else "the impls take"
        self.err(n.line, f"no `{op}` for `{a[1]}` taking {art(tshow(b))}: {takes} {', '.join(art(x) for x in shown)}")
        return None, None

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
            self.err(n.line, "`?` cannot be used in a `daemon` body: handle the error with `when`, so a failure is a decision and not a silent exit")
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
            return _builtin_iface_members(name)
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
        self.check_tparam_name(n.line, t[1], n.name)

    def check_tparam_name(self, line, tname, mname):
        """`T.m` or `x.m` (x of type `T`): `m` must come from the bounds of the type parameter `T`."""
        tp = self.tp_decl.get(tname)
        if tp is None or tp.where or mname in self.fns or mname in self.prelude or mname in self.globals \
                or mname in self.consumes or mname in self.load_sigs():
            return
        names = [_tn(b) for b in tp.bounds or []]
        allowed = set()
        for b in names:
            m = self.iface_members(b)
            if m is None:
                return
            allowed |= m
        if mname in allowed:
            return
        if not names:
            self.err(line, f"`{tname}` has no bound, so `{mname}` is not available on it: add a bound that provides `{mname}`")
        else:
            self.err(line, f"`{mname}` is not provided by the bound{'s' if len(names) > 1 else ''} of `{tname}` ({', '.join(names)})")
