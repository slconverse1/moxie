"""Curry checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    NOANY,
    NOCONST,
    STRICT_SAFETY,
    const_eval,
    tshow,
    units,
)


class CurryMixin:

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
            k = self.int_literal(args[1]) if len(args) > 1 else None      # a written whole number: a variable holding 2 is not a constant here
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
