"""Pipes checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    BASIC_TYPE_NAMES,
    INTS,
    tshow,
)


class PipesMixin:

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
            if p.mod == "move" and a.mod != "move" and a.expr.__class__ is not Move and a.expr.__class__ is Name:
                self.err(n.line, f"parameter `{p.name}` takes ownership; write `move {self.arg_name(a)}`")
            if id(fd) in self.foreign_ids and p.type.__class__ is TName and p.type.path[-1] == "Events" \
                    and a.expr.__class__ is not Move and a.mod != "move":
                self.err(n.line, f"parameter `{p.name}` is kept by the library; write `move {self.arg_name(a)}`")
            if p.type is not None:
                if a.expr.__class__ is TupleE and p.type.__class__ is TName and len(p.type.path) == 1 and not p.type.groups \
                        and (p.type.path[0] in self.tuples or (p.type.path[0] in self.aliases and self.aliases[p.type.path[0]].kind == "union")):
                    bad = [str(l) for l, x, _sp in a.expr.items if x.__class__ is Lambda and any(q.type is None for q in x.params or [])]
                    if bad:
                        self.err(n.line, f"the field{'s' if len(bad) > 1 else ''} `{'`, `'.join(bad)}` of this tuple is an untyped lambda, and a conversion "
                                 f"needs its type first: give its parameter types (`(x Int) -> ...`), or write the value as `{p.type.path[0]}(...)`")
                        continue
                if t.__class__ is tuple and t[:1] == ("tup",) and len(t) > 2 and p.type.__class__ is TName and len(p.type.path) == 1 \
                        and not p.type.groups and p.type.path[0] in self.aliases:
                    msg = self.anon_problem(("named", p.type.path[0]), t)          # a union parameter: each member judged on its own
                    if msg is not None:
                        self.err(n.line, msg)
                    continue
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
