"""Calls checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    BUILTIN_COLLECTIONS,
    Diag,
    FOLD,
    INTS,
    NOANY,
    NOCONST,
    RES_TYPES,
    SESS,
    Sc,
    UTAGS,
    Var,
    _is_endpoint,
    _tn,
    const_eval,
    copy,
    extra_bad,
    names_of,
    re,
    show_const,
    tshow,
    tys,
)


def _Checker():
    """The Checker class, looked up when a method runs: check.py imports this module, so it can't be imported at the top."""
    from .check import Checker
    return Checker


def dl_callee(fn):
    """True when a call's function is the name DLList, bare or with its type arguments."""
    if fn.__class__ is GenApp:
        fn = fn.base
    return fn.__class__ is Name and getattr(fn, "dl", False)


class CallsMixin:

    def missing_export(self, obj, name, sc, line):
        """`util.g` where `util` is an imported package with no declaration `g`: an error here, not an abort when the program runs."""
        if obj.__class__ is not Name or sc.find(obj.name) is not None or obj.name in self.tuples or obj.name in self.enums:
            return False
        names = self.__dict__.get("pkg_decl_names", {}).get(obj.name)
        if names is None or name in names or f"{obj.name}.{name}" in self.pkg_calls:
            return False
        self.err(line, f"package {obj.name} has no export '{name}'")
        return True

    def e_Call(self, n, sc, *a, **k):
        r = self.e_Call_checked(n, sc, *a, **k)
        g = n.fn
        if r[0] is None and g.__class__ is UpdCur and n.trailing is None and not getattr(n, "extra", None):
            # `&(x)` on an update line: the field's old function value, so the call has its return type
            ft = getattr(self, "upd_cur", None)
            if ft.__class__ is tuple and ft[0] == "fn" and len(ft) > 2 and ft[2] is not None and self.arity_known(ft) \
                    and len(n.args or []) == len(ft[1]) and not self.has_unsettled(ft[2]):
                return ft[2], None
        if r[0] is None and id(n) in self.call_ret_at:
            return self.call_ret_at[id(n)], None
        if r[0] is None and g.__class__ is Name and n.trailing is None and not getattr(n, "extra", None) and g.name not in self.fns:
            # `h = (x Int) -> x * 2` then `h(3)`: a call of a local function value has the type its lambda returns
            v = sc.find(g.name)
            ft = getattr(v, "ty", None) if v is not None else None
            if ft.__class__ is tuple and ft[0] == "fn" and len(ft) > 2 and ft[2] is not None and self.arity_known(ft) \
                    and len(n.args or []) == len(ft[1]) and not self.has_unsettled(ft[2]):
                return ft[2], None
        if r[0] is None and g.__class__ is GenApp and g.base.__class__ is Name and g.base.name == "read" and "read" not in self.fns \
                and sc.find("read") is None and g.groups and g.groups[0] and not isinstance(g.groups[0][0], list):
            t = g.groups[0][0]
            if t.__class__ is TName and len(t.path) == 1 and not t.groups:
                want = self.ty_of_type(t)
                if want is not None and not self.has_unsettled(want):
                    # `read[T](text)` is `T.read(text)`, a `Result[T, Error]` (Spec, the `Read` interface)
                    return ("app", "Result", (want, ("named", "Error"))), r[1]
        return r

    def e_Call_checked(self, n, sc, *a, **k):
        cf = getattr(self, "cur_fn", None)
        if cf is not None and n.fn.__class__ is Name and n.fn.name == cf.name:
            # a call of the function being checked: the memory class of each argument is read here, where the names it uses are in scope
            self.self_call_spaces[id(n)] = (n, [self.space_of(getattr(x, "expr", None), sc) for x in n.args or []])
        if n.fn.__class__ is Field and self.missing_export(n.fn.obj, n.fn.name, sc, n.line):
            return None, None
        if n.fn.__class__ is Field and n.fn.obj.__class__ is Name and n.fn.obj.name in self.fn_tparams:
            self.check_tparam_name(n.line, n.fn.obj.name, n.fn.name)     # `T.make()`: make must come from T's bounds
        if n.fn.__class__ is Field and n.fn.obj.__class__ is Name and sc.find(n.fn.obj.name) is not None:
            vt = sc.find(n.fn.obj.name).ty           # `x.m()` where x is `M[Int]` and M is a type parameter: m must come from M's bounds
            if vt.__class__ is tuple and vt[0] == "appv" and vt[1] in self.tp_decl:
                self.check_tparam_name(n.line, vt[1], n.fn.name)
        pfd = self.pack_fn_for_call(n, sc)
        if pfd is not None and not self.specialise_pack_call(n, sc, pfd):
            return None, None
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
        if r.__class__ is tuple and len(r) == 2 and r[0] is not None and dl_callee(n.fn):
            return tys.dl_tag(r[0]), r[1]           # `DLList(...)` and `DLList[Int](...)` make a DLList, not a List
        return r

    def ctor_lambda_hints(self, n, sc):
        """A lambda given to a field of a non-generic tuple or case takes the field's function type (`Op(apply: (n) -> n * 2)`), so its
        parameters are known before it is checked."""
        fn, args = n.fn, n.args or []
        if not args or n.trailing is not None:
            return
        if fn.__class__ is Name and sc.find(fn.name) is None and fn.name not in self.fns:
            if fn.name in self.tuples:
                d, fields = self.tuples[fn.name], self.tuples[fn.name].fields
            elif fn.name in self.cases and len(self.cases[fn.name]) == 1:
                ed = self.enums[self.cases[fn.name][0]]
                d, fields = ed, next((c.fields for c in ed.cases if c.name == fn.name), None)
            else:
                return
        else:
            return
        if getattr(d, "tparams", None):
            return
        flds = [f for f in fields or [] if getattr(f, "name", None) not in (None, "...")]
        for i, a in enumerate(args):
            x = getattr(a, "expr", None)
            if x.__class__ is not Lambda or id(x) in self.lam_hint:
                continue
            f = next((f for f in flds if f.name == getattr(a, "label", None)), None) if getattr(a, "label", None) \
                else (flds[i] if i < len(flds) else None)
            if f is None or getattr(f, "type", None) is None:
                continue
            ft = self.ty_of_type(f.type)
            if ft.__class__ is tuple and ft[0] == "fn" and not self.has_unsettled(ft):
                self.lam_hint[id(x)] = ft

    def e_Call_main(self, n, sc, *a, **k):
        self.check_range_calls(n, sc)
        self.ctor_lambda_hints(n, sc)
        self.note_safety(n, sc, self.pipe_ty, k.get("extra", a[0] if a else 0))
        self.rf_check_call(n, sc, k.get("extra", a[0] if a else 0))
        self.rf_check_construct(n, sc)
        self.check_dict_spread(n, sc)
        self.check_set_spread(n, sc)
        self.check_dict_dupes(n, sc)
        self.check_literal_closures(n, sc)
        mark = len(self.pending_gone)
        self.gadt_lambda_hints(n, sc)
        sess_call = SESS["on"] and self.is_session_call(n, sc) and n.args and hasattr(n.args[0], "expr") and n.args[0].expr.__class__ is Name
        if SESS["on"]:
            self.check_endpoint_storage(n, sc)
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
                    self.err(n.line, f"`{n.fn.name}` takes `{tshow(pt)}` here, but `{tshow(at)}` given")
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
            bt = self.ev(body, inner)[0]
        finally:
            self.fn_ret, self.loop_depth, self.exit_ctx, self.in_fiber = saved
        new = self.diags[len(seen):]
        del self.diags[len(seen):]
        for d in new:
            if not any(o.msg == d.msg for o in seen):
                self.err(n.line, f"`{n.fn.name}` is called with an argument its body can't take: {d.msg}")
                break
        else:
            # the body takes these arguments: this call's result is the type the body gives them (`h = (x) -> x * 2`, `h(3)`)
            rt = self.base(bt) if bt is not None else None
            if rt is not None and not self.has_unsettled(rt):
                self.call_ret_at[id(n)] = rt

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
                fv = sc.find(item)
                vt = getattr(fv, "ty", None)
                lay = vt[3] if vt.__class__ is tuple and vt[0] == "fn" and len(vt) > 3 else ()
                names = [item] if lay else []
                if getattr(fv, "caps", None):                # a lambda bound to it: its captures, even while their types are open
                    names = list(fv.caps)
                    if not (vt.__class__ is tuple and vt[0] == "fn" and len(vt) > 3):
                        lay = None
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

    def check_set_spread(self, n, sc):
        """`Set(...x)`: only a Set can be spread into a Set literal; anything else would be taken as one element."""
        base = n.fn.base if n.fn.__class__ is GenApp else n.fn
        if base.__class__ is not Name or base.name != "Set" or "Set" in self.tuples or "Set" in self.enums:
            return
        for a in n.args:
            if a.mod != "spread" or a.expr is None:
                continue
            t = self.ev(a.expr, sc)[0]
            if t is not None and not (t.__class__ is tuple and t[0] == "app" and t[1] == "Set"):
                self.err(getattr(a, "line", 0) or n.line, f"`Set(...x)` spreads a `Set`, but this is a `{tshow(t)}`: only a Set's elements can go into a Set literal")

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
        from .core import fmt_parse, SPEC_RE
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
                        if spec and not SPEC_RE.match(spec):
                            self.err(line, f"bad format spec `{spec}` in this `{name}` template")
                        elif mt and t in ("String", "Bool", "Char"):
                            self.err(line, f"the format type `{mt.group(1)}` needs a number, but this is a `{t}`")
                        elif mt and mt.group(1) in "dxXob" and t in ("Float", "Double", "Decimal"):
                            self.err(line, f"the format type `{mt.group(1)}` needs an integer, but this is a `{t}`")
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
        if len(n.args or []) == 1:
            a = getattr(n.args[0], "expr", n.args[0])
            k = len(self.diags)
            at = self.ev(a, sc)[0]
            del self.diags[k:]
            if at in INTS or at in ("Int", "Float", "Bool", "Char"):
                self.err(n.line, f"`read` takes its text as a `String`, not `{tshow(at)}`")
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
        if base.__class__ is Name and sc.find(base.name) is None and base.name in self.tuples:
            self.check_tuple_alias_consts(self.tuples[base.name], n)
            return None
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
            if ta.__class__ is not THole:
                self.check_self_member_bound(fd, tp, ta, n.line)
        for tp, ta in zip(fd.tparams, g.groups[0]):
            mb = self.member_bound_text(tp)
            if mb is not None and ta.__class__ is not THole and self.type_node_text(ta).replace(" ", "") != mb.replace(" ", ""):
                self.err(n.line, f"`{fd.name}` bounds `{tp.name}` to `{mb}`, so write `{mb}` here, not `{self.type_node_text(ta)}`")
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

    def check_tuple_alias_consts(self, td, n):
        """`Box[Pos](-1)` with `tuple Box[T]` and a field of type `T`: a constant field value that can never meet the refined alias
        named as the type argument is a compile error."""
        groups = getattr(n.fn, "groups", None)
        if not groups or not groups[0]:
            return
        flat = groups[0]
        tps = [t.name for t in td.tparams or [] if getattr(t, "name", None)]
        for fd, a in zip(td.fields or [], n.args or []):
            ft = getattr(fd, "type", None)
            if ft.__class__ is not TName or len(ft.path) != 1 or ft.path[0] not in tps or getattr(a, "label", None) or not hasattr(a, "expr"):
                continue
            idx = tps.index(ft.path[0])
            if idx >= len(flat) or flat[idx].__class__ is not TName or len(flat[idx].path) != 1 or flat[idx].groups:
                continue
            aname = flat[idx].path[0]
            ad = self.aliases.get(aname)
            if ad is None or getattr(ad, "where", None) is None:
                continue
            v = const_eval(a.expr, {})
            if v is not NOCONST and const_eval(ad.where, {"self": v}) is False:
                self.err(n.line, f"`{td.name}` takes `{aname}` for `{fd.name or 'a field'}`, which needs `{ad.wtext}`, but the value given can never satisfy it")

    def check_explicit_args(self, n, fd, binds, sc):
        """`id[Int]("a")`: with the type arguments written, each argument must fit its parameter type with them put in."""
        self.check_alias_targ_consts(fd, n, n.args or [])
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

    def int_cells(self, args, sc):
        """Every argument is an Int, or a single tuple of arguments (`Array[Int][2, 3]((10, 20, ...))`) whose cells are."""
        cells = []
        for a in args:
            if getattr(a, "label", None) or getattr(a, "mod", None) or not hasattr(a, "expr"):
                return False
            if len(args) == 1 and a.expr.__class__ is TupleE:
                cells = [i[1] for i in a.expr.items if i[0] is None and not i[2]]
                if len(cells) != len(a.expr.items):
                    return False
            else:
                cells.append(a.expr)
        return bool(cells) and all(self.is_int_arg(c, sc) for c in cells)

    def is_int_arg(self, e, sc):
        """An argument whose type is Int: an unsuffixed integer literal (or its negation), or a name bound to an Int."""
        if e.__class__ is Unary and e.e.__class__ is IntLit:
            e = e.e
        if e.__class__ is IntLit:
            return not e.suffix
        if e.__class__ is Name:
            v = sc.find(e.name)
            return v is not None and v.ty == "Int"
        return self.quick_ty(e, sc) == "Int"

    def endpoint_in_value(self, e, sc):
        """The endpoint variable that `e` holds directly: a bare endpoint name, or a tuple literal holding one (nested tuples too)."""
        if e.__class__ is Name:
            v = sc.find(e.name)
            return v if v is not None and _is_endpoint(v.ty) else None
        if e.__class__ is TupleE:
            for it in e.items:
                hit = self.endpoint_in_value(it[1], sc)
                if hit is not None:
                    return hit
        return None

    def check_endpoint_storage(self, n, sc):
        """An endpoint is kept in a variable, not stored in a user tuple or enum, a collection, or `Some`, and it is not put
        in a tuple that is bound or passed on. Returning it, or wrapping it in `Ok` or `Err`, is fine."""
        f = n.fn.base if n.fn.__class__ is GenApp else n.fn
        if f.__class__ is not Name or sc.find(f.name) is not None:
            return
        nm = f.name
        stores = nm not in self.fns and (nm in self.tuples or nm in self.enums or nm in ("List", "Array", "Map", "Set", "Some"))
        for a in n.args or []:
            x = getattr(a, "expr", None)
            if x is None:
                continue
            if stores and x.__class__ is Name and self.endpoint_in_value(x, sc) is not None:
                self.err(n.line, f"a session endpoint can't be stored in `{nm}`: keep it in a variable, and hand it to a function or finish it")
            elif not stores and nm not in ("Ok", "Err") and x.__class__ is TupleE and self.endpoint_in_value(x, sc) is not None:
                self.err(n.line, f"a session endpoint can't be passed inside a tuple to `{nm}`: pass the endpoint itself, or return it")

    def is_role_type(self, t):
        return t.__class__ is tuple and len(t) == 3 and t[0] == "app" and (t[1] == "Role" or t[1].endswith(".Role")) and len(t[2]) == 3

    def role_head(self, rt, name):
        """Whether the next step of role type `rt` is `name` (`SendTo`, `RecvFrom` or `End`)."""
        s_ = rt[2][2]
        if not (isinstance(s_, tuple) and s_ and s_[0] in ("app", "named")):
            return False
        return str(s_[1]).rsplit(".", 1)[-1] == name

    def role_step(self, n, fn, args, ats):
        """`session.send_to[Peer](role, x)` and `session.recv_from[Peer](role)`: the role's next step must be that send or
        receive, to or from `Peer`, with a value of the step's type; the call gives the role with the steps left."""
        op = fn.base.name
        pt = fn.groups[0][0] if fn.groups and fn.groups[0] and len(fn.groups[0]) == 1 else None
        if pt is None or pt.__class__ is not TName or pt.groups or len(pt.path) != 1 or not args or len(args) != (2 if op == "send_to" else 1):
            return None
        rt = ats[0][0] if ats else None
        if not self.is_role_type(rt):
            return None
        want, step = ("SendTo", "send") if op == "send_to" else ("RecvFrom", "receive")
        if not self.role_head(rt, want):
            self.err(n.line, f"`session.{op}[{pt.path[0]}]` is not this role's next step: its next step is {self.role_next_text(rt)}")
            return None, None
        s_ = rt[2][2]
        peer, val, rest = s_[2][0], s_[2][1], s_[2][2]
        if peer != ("named", pt.path[0]):
            self.err(n.line, f"`session.{op}[{pt.path[0]}]` does not match this role's next step, which {step}s {'to' if want == 'SendTo' else 'from'} {peer[1] if isinstance(peer, tuple) and len(peer) > 1 else '?'}")
            return None, None
        new_rt = ("app", rt[1], (rt[2][0], rt[2][1], rest))
        if op == "send_to":
            self.compat(val, ats[1][0], ats[1][1], n.line)
            return ("app", "Result", (new_rt, ("named", "Error"))), None
        tup = self.ty_of_type(TTuple([(None, TResolved(val, line=n.line)), (None, TResolved(new_rt, line=n.line))], line=n.line))
        return ("app", "Result", (tup, ("named", "Error"))), None

    def choice_step(self, n, fn, args, ats):
        """`session.decide[label](role)`: the chooser sends the label to the other roles and goes on with that branch.
        `session.offer[Chooser](role)`: another role receives the label, and gives the generated enum of the choice with the
        branch's role. The enum is made here, with a case for each label."""
        op = fn.base.name
        pt = fn.groups[0][0] if fn.groups and fn.groups[0] else None
        if pt is None or pt.__class__ is not TName or pt.groups or len(pt.path) != 1 or len(args) != 1:
            return None
        rt = ats[0][0] if ats else None
        if not self.is_role_type(rt):
            return None
        state = rt[2][2]
        if not (isinstance(state, tuple) and len(state) == 3 and state[0] == "app"):
            return None
        head = str(state[1]).rsplit(".", 1)[-1]
        branches = list(state[2])
        if op == "decide":
            if head != "Decide":
                self.err(n.line, f"`session.decide[{pt.path[0]}]` is not this role's next step: its next step is {self.role_next_text(rt)}")
                return None, None
            labels = [branches[i][1] for i in range(1, len(branches), 2)]
            if ("named", pt.path[0]) not in [("named", l_) for l_ in labels]:
                self.err(n.line, f"`{pt.path[0]}` is not a branch of this choice: its branches are {', '.join(labels)}")
                return None, None
            pos = branches.index(("named", pt.path[0]))
            return ("app", "Result", (("app", rt[1], (rt[2][0], rt[2][1], branches[pos + 1])), ("named", "Error"))), None
        if head != "Offer":
            self.err(n.line, f"`session.offer[{pt.path[0]}]` is not this role's next step: its next step is {self.role_next_text(rt)}")
            return None, None
        if branches[0] != ("named", pt.path[0]):
            self.err(n.line, f"`session.offer[{pt.path[0]}]` does not match this role's next step, which waits for a choice made by {branches[0][1]}")
            return None, None
        key = branches[1][1]
        role = rt[2][1][1]
        pname = rt[2][0][1]
        enum_name = f"{pname}#{key}@{role}"
        if enum_name not in self.enums:
            self.make_choice_enum(enum_name, pname, role, branches[2:], n.line)
        if len(fn.groups[0]) == 1:
            fn.groups[0].append(TName([enum_name], [], line=n.line))      # the runtime finds the enum by this name
        return ("app", "Result", (("named", enum_name), ("named", "Error"))), None

    def make_choice_enum(self, enum_name, pname, role, pairs, line):
        """The enum a role is offered at a choice: one case per label, each carrying the role with the steps that label leaves."""
        cases = []
        for i in range(0, len(pairs), 2):
            label, steps = pairs[i][1], pairs[i + 1]
            role_ty = ("app", "session.Role", (("named", pname), ("named", role), steps))
            field = Param(name="r", type=TResolved(role_ty, line=line), line=line)
            cases.append(CaseDecl(label, [field], None, [], None, line=line))
        decl = EnumDecl(enum_name, [], None, cases, [], None, line=line)
        self.enums[enum_name] = decl
        self.top_prog.stmts.insert(0, decl)          # declared before the program, so every use comes after it

    def role_next_text(self, rt):
        """How a role's next step reads in an error: a send or receive with its peer, or the end of the protocol."""
        s_ = rt[2][2]
        if not (isinstance(s_, tuple) and len(s_) == 3 and s_[0] == "app"):
            return "the end of its protocol"
        peer = s_[2][0][1] if isinstance(s_[2][0], tuple) and len(s_[2][0]) > 1 else "?"
        if self.role_head(rt, "RecvFrom"):
            return f"to receive a value from {peer}"
        if self.role_head(rt, "SendTo"):
            return f"to send a value to {peer}"
        return "the end of its protocol"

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
                if f.base.name == "Array" and decl == ("Int",) and n.args and n.trailing is None and not extra \
                        and self.int_cells(n.args, sc):
                    from .check_base import ELEM_INT
                    ELEM_INT.add(id(n))                       # every element is an Int: the formatter may drop the written `[Int]`
        if f.__class__ is GenApp and f.base.__class__ is Name and f.base.name == "Array" and f.base.name not in self.fns \
                and f.base.name not in self.tuples and sc.find("Array") is None and f.groups and len(f.groups) == 2 and f.groups[1] \
                and n.trailing is None and not any(getattr(a, "mod", None) for a in n.args) \
                and isinstance(f.groups[1], list) and len(f.groups[1]) == 1 \
                and not (len(n.args) == 1 and getattr(n.args[0], "expr", n.args[0]).__class__ is TupleE):
            g = f.groups[1][0]
            asz = self.const_int(g.expr) if g.__class__ is TExpr else None
            if asz is None and g.__class__ is TExpr and g.expr.__class__ is Name and isinstance(self.const_of(g.expr.name), int):
                asz = self.const_of(g.expr.name)
            if g.__class__ is TName and len(g.path) == 1 and not g.groups and isinstance(self.const_of(g.path[0]), int):
                asz = self.const_of(g.path[0])
            if isinstance(asz, int) and len(n.args) != asz:
                self.err(n.line, f"`Array[...][{asz}]` with {len(n.args)} element{'' if len(n.args) == 1 else 's'} does not fill its size {asz}: "
                         f"an Array has exactly its elements, so write {asz} of them, or `fill(value)` for one value repeated")
        if f.__class__ is Name and f.name in self.BOUND_FNS and f.name not in self.fns and sc.find(f.name) is None:
            self.check_value_bound(n, f, sc, pipe0)
        if f.__class__ is Field and f.name == "put" and n.args and getattr(n, "trailing", None) is None:
            # `d.put(k, v)` on a Dict or Set: the key (or element) is the first argument, checked as the function form is
            ct = self.quick_ty(f.obj, sc)
            head = ct[1] if ct.__class__ is tuple and len(ct) >= 2 and ct[0] == "app" else None
            if head is None and f.obj.__class__ is Name and sc.find(f.obj.name) is not None:
                head = sc.find(f.obj.name).kind
            if head in ("Dict", "Set") and hasattr(n.args[0], "expr"):
                what = "a Dict key" if head == "Dict" else "a Set element"
                et = self.quick_ty(n.args[0].expr, sc)
                if et.__class__ is tuple and et[0] == "app" and et[1] in BUILTIN_COLLECTIONS:
                    self.need_hash_collection(et[1], n.line, what)
                elif et.__class__ is tuple and et[0] == "named" and (et[1] in self.tuples or et[1] in self.enums):
                    self.need_hash(et[1], n.line, what)
        if f.__class__ is Name and f.name == "Dict" and f.name not in self.fns and f.name not in self.tuples and sc.find(f.name) is None and n.args:
            for a in n.args:                                  # `Dict(k -> v, ...)`: each key is the first item of a pair
                pair = getattr(getattr(a, "expr", None), "items", None)
                if pair is None or len(pair) != 2:
                    continue
                kt = self.quick_ty(pair[0][1], sc)
                if kt.__class__ is tuple and kt[0] == "app" and kt[1] in BUILTIN_COLLECTIONS:
                    self.need_hash_collection(kt[1], n.line, "a Dict key")
                    break
                if kt.__class__ is tuple and kt[0] == "named" and (kt[1] in self.tuples or kt[1] in self.enums):
                    self.need_hash(kt[1], n.line, "a Dict key")
                    break
        if f.__class__ is Name and f.name in ("Set", "put") and f.name not in self.fns and f.name not in self.tuples and sc.find(f.name) is None and n.args:
            keyargs, what = ([a for a in n.args if a.mod != "spread"], "a Set element") if f.name == "Set" else ([], "")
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
                if et.__class__ is tuple and et[0] == "app" and et[1] in BUILTIN_COLLECTIONS:
                    self.need_hash_collection(et[1], n.line, what)
                    break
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
        names = [getattr(x, "name", None) for x in flds]
        for i, a in enumerate(n.args or []):
            if a not in lams:
                continue
            if getattr(a, "label", None):                       # `Op(apply: (n) -> n * 2)`: the field the label names
                slot = names.index(a.label) if a.label in names else None
            else:
                slot = i if i < len(fts) else None
            if slot is None or slot >= len(fts) or fts[slot] is None:
                continue
            ex = self.holes(fts[slot], binds)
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
            return tuple(_Checker().holes(x, binds) if x.__class__ in (tuple, list) else x for x in t)
        if t.__class__ is list:
            return [_Checker().holes(x, binds) for x in t]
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
                ft_ = fts[i]
                plain = ft_ in ("Int", "Float", "String", "Char", "Bool") or (ft_.__class__ is tuple and len(ft_) >= 2 and ft_[0] in ("named", "app", "tup"))
                if plain:
                    if report:                # a closure is never a plain value: a field of `Int` (or any declared type) can't hold it
                        self.err(getattr(a.expr, "line", 0) or n.line, f"mismatched types: expected `{tshow(ft_)}`, found a function")
                    continue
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
        decl_rank = None                                      # the type carries no rank, so read it from the variable's written `Array[T][r, c]`
        if f.__class__ is Name:
            vd_ = sc.find(f.name)
            an_ = self.var_node.get(vd_) if vd_ is not None else None
            if an_.__class__ is TName and an_.path == ["Array"] and len(an_.groups or []) == 2 and an_.groups[1]:
                decl_rank = len(an_.groups[1])
        shaped = decl_rank is not None and decl_rank >= 2 or (decl_rank is None and len(args) >= 2)
        if ct.__class__ is tuple and ct[0] == "app" and ct[1] == "Array" and len(ct[2]) == 1 and shaped:
            el = ct[2][0]
            if el is None or self.has_unsettled(el):
                return None
            whole = lambda e: e.__class__ is RangeE or (e.__class__ is Name and e.name == "..")
            if decl_rank is not None and decl_rank != len(args) and not any(a.name for a in args if getattr(a, "name", None)):
                self.err(getattr(f, "line", 0) or self.cur_line, f"`{f.name}` has {decl_rank} dimension{'s' if decl_rank != 1 else ''}, "
                         f"so it is indexed with {decl_rank} value{'s' if decl_rank != 1 else ''}, but {len(args)} given")
                return None
            for a in args:
                if not whole(a.expr):
                    ixt = self.quiet(a.expr, sc)[0]
                    if ixt is not None and (ixt in ("String", "Bool", "Float", "Char") or (ixt.__class__ is tuple and ixt[0] in ("app", "tup"))):
                        self.err(getattr(a.expr, "line", 0) or self.cur_line, f"an index must be an `Int`, found `{tshow(ixt)}`")
                        return None
            if all(whole(a.expr) or self.quiet(a.expr, sc)[0] == "Int" for a in args):
                return el if not any(whole(a.expr) for a in args) else ("app", "Array", (el,))   # a number drops a dimension, a range keeps it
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
            if el is None or (self.has_unsettled(el) and not (el.__class__ is tuple and el[0] == "rigid")):
                return None                                   # an element of type parameter T is `T`, checked against T's bounds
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

    def bare_case_type(self, n, sc):
        """The type of a bare case name used as a value (`Red`, or `Wrap` for a GADT case with no fields): the enum's type, or the
        result type the case states. None for anything else (a case with fields, a generic case with no stated result)."""
        if n.name not in self.cases or len(self.cases[n.name]) != 1 or sc.find(n.name) is not None \
                or n.name in self.fns or n.name in self.tuples:
            return None
        return self.nullary_case_type(self.enums[self.cases[n.name][0]], n.name)

    def nullary_case_type(self, ed, name):
        """The type of a case with no fields, named `name` in `ed`: the enum's own type, or the result type the case states (a GADT
        case may mention the enum's parameters, which the call that uses it settles). None when it has fields or is unknown."""
        gc = next((c for c in ed.cases if c.name == name), None)
        if gc is None or gc.fields:
            return None
        if not getattr(ed, "tparams", None):
            return ("named", ed.name)
        if getattr(gc, "ret", None) is not None and not self.case_vars(ed, gc):
            names = [tp.name for tp in ed.tparams]
            if not any(x in names for x in self.walk_names(gc.ret)):
                return self.ty_of_type(gc.ret)
            return self.holes(self.case_scheme(ed, gc)[3], {})     # `Checked` is `Overflow[T, Result[T, Error]]`: T is for the call to settle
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
            if len(sargs) + extra > top > 0 and not self.variadic_sig(fn.name):   # more arguments than any form of the function takes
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
            if pt is not None and pt.__class__ is tuple and pt[0] == "fn" and hasattr(a, "expr") and a.expr.__class__ is Name \
                    and r[0].__class__ is tuple and r[0][0] == "fn" and tys.arity_clash(pt, r[0]):
                self.err(n.line, f"mismatched types: expected `{tshow(pt)}`, found `{tshow(r[0])}`: a function of another number of parameters does not fit")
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
                        and fn.name not in self.prelude and not sc.open and fn.name[:1].islower() \
                        and fn.name not in getattr(self, "missing_import_names", ()):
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
            cv = self.int_literal(args[0].expr)          # a written constant: a variable that holds 300 aborts when it runs
            r = self.FIT.get(tn)
            if cv is not None and r and not r[0] <= cv <= r[1]:
                self.err(n.line, f"the constant {cv} does not fit `{tn}`, so this `cast` would abort: write a value that fits, or use `try_cast`")
        if fn.__class__ is GenApp and fn.base.__class__ is Field and fn.base.name == "connect3" and fn.base.obj.__class__ is Name \
                and fn.base.obj.name in getattr(self, "sess_alias", ()) and sc.find(fn.base.obj.name) is None and not args:
            # `session.connect3[Pay]()`: one `session.Role[Pay, R]` for each role R of the protocol, in the header's order
            pt = fn.groups[0][0] if fn.groups and fn.groups[0] else None
            pd = getattr(self, "protocol_decls", {}).get(".".join(pt.path)) if pt is not None and pt.__class__ is TName and not pt.groups else None
            if pd is None:
                self.err(n.line, "`session.connect3` takes a protocol: `session.connect3[Pay]()`, where `Pay` is a protocol of this program")
                return None, None
            items = []
            for r in pd.roles:
                steps = self.local_steps_type(pd, r, n.line)
                if steps is None:
                    return None, None
                items.append(TName(["session", "Role"], [[TName([pd.name], None, line=n.line), TName([r], None, line=n.line), steps]], line=n.line))
            return self.ty_of_type(TTuple([(None, t_) for t_ in items], line=n.line)), None
        if fn.__class__ is GenApp and fn.base.__class__ is Field and fn.base.name in ("decide", "offer") \
                and fn.base.obj.__class__ is Name and fn.base.obj.name in getattr(self, "sess_alias", ()) and sc.find(fn.base.obj.name) is None:
            r = self.choice_step(n, fn, args, ats)
            if r is not None:
                return r
        if fn.__class__ is GenApp and fn.base.__class__ is Field and fn.base.name in ("send_to", "recv_from") \
                and fn.base.obj.__class__ is Name and fn.base.obj.name in getattr(self, "sess_alias", ()) and sc.find(fn.base.obj.name) is None:
            r = self.role_step(n, fn, args, ats)
            if r is not None:
                return r
        if fn.__class__ is Field and fn.name == "finish_role" and fn.obj.__class__ is Name \
                and fn.obj.name in getattr(self, "sess_alias", ()) and sc.find(fn.obj.name) is None and len(args) == 1:
            rt = ats[0][0] if ats else None
            if self.is_role_type(rt):
                if not self.role_head(rt, "End"):
                    self.err(n.line, "`session.finish_role` needs a role with no steps left: this role still has steps to take")
                return "Unit", None
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name == "try_cast" and "try_cast" not in self.fns and len(args) == 1 \
                and fn.groups and len(fn.groups[0]) == 1 and fn.groups[0][0].__class__ is TName and not fn.groups[0][0].groups \
                and (fn.groups[0][0].path[-1] in INTS or fn.groups[0][0].path[-1] in self.aliases):
            self.ev(args[0].expr, sc) if hasattr(args[0], "expr") else None
            el = self.fn_param_ty(fn.groups[0][0], 0, None)      # `try_cast[T](x)` is a `Result[T, Error]`
            if el is not None:
                return ("app", "Result", (el, ("named", "Error"))), None
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name == "Atom" and (len(args) == 1 or len(args) == 2 and getattr(args[1], "label", None) == "valid") and n.trailing is None \
                and "Atom" not in self.fns and "Atom" not in self.tuples and "Atom" not in self.aliases \
                and len(fn.groups or []) == 1 and len(fn.groups[0]) == 1 and not extra_bad(args[:1]):
            self.ev(fn, sc)                             # `Atom[Int](0)` is an Atom[Int], and 0 must be an Int
            el = self.fn_param_ty(fn.groups[0][0], 0, None)      # `any I` is the checker's any type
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
            el = self.fn_param_ty(fn.groups[0][0], 0, None)      # `any I` is the checker's any type
            rd, wr = ends[fn.base.name]
            return ("tup", (("app", rd, (el,)), ("app", wr, (el,)))), None
        if fn.__class__ is GenApp and fn.base.__class__ is Name and fn.base.name in ("List", "Array", "Set") and not args \
                and n.trailing is None and len(fn.groups or []) == 1 and len(fn.groups[0]) == 1 \
                and not any(fn.base.name in d for d in (self.fns, self.tuples, self.aliases, self.enums)) and sc.find(fn.base.name) is None:
            self.ev(fn, sc)                             # `List[Int]()` is an empty `List[Int]`
            el = self.fn_param_ty(fn.groups[0][0], 0, None)      # `any I` is the checker's any type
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
                plain = lambda x: not self.has_unsettled(x) and (x.__class__ is str or x[0] in ("app", "fn"))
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
            if n is not None and el == "Int":
                from .check_base import ELEM_INT
                ELEM_INT.add(id(n))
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
