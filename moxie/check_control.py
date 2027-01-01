"""Control checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
import copy
import itertools
import os
import re
from .ast import *
from .pexpr import MUT_RE
from .values import UTAGS, GC
from . import tys
from . import rxtype, units
from .refinecheck import RefineMixin
from .check_base import (
    Diag,
    arm_iter,
    const_eval,
    INTS,
    WARN_UNKNOWN_TYPES,
    MUT_RE,
    SESS,
    Sc,
    UTAGS,
    Var,
    _tn,
    break_value_names,
    breaks_with_value,
    names_of,
    tshow,
    tys,
)


class ControlMixin:
    @classmethod
    def int_literal(cls, e):
        """The value of a constant written in the text: a whole number, or arithmetic on them (`5`, `-5`, `100 + 100`), else None.
        A name is never a constant here, even one bound to a constant value: a variable that holds 300 is a value at run time."""
        if e.__class__ is IntLit:
            return e.v
        if e.__class__ is Unary and e.op == "-":
            v = cls.int_literal(e.e)
            return None if v is None else -v
        if e.__class__ is Binary and e.op in ("+", "-", "*"):
            a, b = cls.int_literal(e.l), cls.int_literal(e.r)
            if a is None or b is None:
                return None
            return a + b if e.op == "+" else a - b if e.op == "-" else a * b
        return None


    def e_Assign(self, n, sc):
        caps = None
        if SESS["on"] and n.value.__class__ is TupleE and self.endpoint_in_value(n.value, sc) is not None:
            self.err(n.line, "a session endpoint can't be bound inside a tuple: bind the endpoint itself, or return the tuple from the function")
        if n.targets.__class__ is PBind and n.op == "=" and n.value.__class__ is Lambda:
            caps = self.lambda_captures(n.value, sc)      # read before the name is bound, so it names the outer values
        r = self.e_Assign_inner(n, sc)
        if n.targets.__class__ is PBind and n.op == "=":
            v_ = sc.find(n.targets.name)
            if v_ is not None:
                v_.caps = caps                            # a later assignment of another value clears it
                if WARN_UNKNOWN_TYPES[0] and v_.ty is None and n.value.__class__ is not Lambda:
                    self.diags.append(Diag(n.line, f"the checker can't work out the type of `{n.targets.name}`", "warning"))
        return r

    def e_Assign_inner(self, n, sc):
        if n.op == "=" and n.targets.__class__ is PBind and not isinstance(n.targets, list):
            ov = sc.find(n.targets.name)
            if ov is not None and ov.size.__class__ is int:
                nv = None                        # the element count the new value has, when the text gives it
                if n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name == "Array" and "Array" not in self.fns:
                    nv = self.literal_count("Array", n.value)
                elif n.value.__class__ is TupleE and n.value.items and all(i[0] is None and not i[2] for i in n.value.items):
                    nv = len(n.value.items)
                if nv is not None and nv != ov.size:
                    self.err(n.line, f"`{n.targets.name}` is an array of size {ov.size}, so it cannot be rebound to an array of size {nv}: "
                                     f"bind a new name for the new array")
        for tg_ in (n.targets if isinstance(n.targets, list) else [n.targets]):
            if tg_.__class__ is PPlace and tg_.expr.__class__ is Gimme and isinstance(tg_.expr.n, str):
                at = "@" if tg_.expr.n == "*" else f"@{tg_.expr.n}"
                self.err(n.line, f"`{tg_.expr.name}{at} {n.op} ...` writes a binding in an enclosing scope: labels are read-only; "
                                 f"read it with `{tg_.expr.name}{at}`, or start a local with `in {tg_.expr.name}` and hand the value back")
            if tg_.__class__ is PBind:
                ov_ = sc.find(tg_.name)
                if ov_ is not None:
                    ov_.cv = None
                    ov_.cfields = None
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
            self.check_zero_capacity(n, ann)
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
            inner = n.value.e.e if n.value.e.__class__ is Q else n.value.e
            if inner.__class__ is Call:
                self.err(n.line, "`move` on a call does nothing: the result is already owned by the name it is bound to; drop `move`")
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
                            if ft is not None and n.value.__class__ is Lambda and (ft in ("Int", "Float", "String", "Char", "Bool")
                                    or (ft.__class__ is tuple and len(ft) >= 2 and ft[0] in ("named", "app", "tup"))):
                                self.err(n.line, f"mismatched types: expected `{tshow(ft)}`, found a function")      # a closure can't be a field of a declared value type
                            elif ft is not None and t is not None and not self.has_unsettled(ft) and not self.has_unsettled(t):
                                self.compat(ft, t, c, n.line)
                root = tgt.expr
                while root.__class__ in (Field, Call) and (root.__class__ is Field or root.fn.__class__ in (Field, Name, Call)):
                    root = root.obj if root.__class__ is Field else root.fn
                if root.__class__ is Name and root.name == "self" and getattr(self, "method_ref", None) == "val" and sc.find("self") is None:
                    self.err(n.line, "this assignment changes only a local copy of `self`, because the method's first parameter isn't `ref self`: declare it that way to change the receiver")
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
            if sc.loopbody and n.op in ("=", "+=") and tgt.__class__ is PBind and tgt.name in getattr(sc, "carried", ()):
                self.check_grow(n, tgt, sc.vars[tgt.name])      # C3: a name copied in by an `in` line, grown by rebinding each iteration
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
                    handed_out = bool(self.break_names) and tgt.name in self.break_names[-1]     # break(value) leaves without a reset: exempt
                    cls = self.space_of(n.value, sc)
                    if ov is not None and ov.depth < self.loop_depth and not GC[0] and not handed_out and cls in ("S", "T"):
                        what = ("a string built at run time (`$`, `+`, or a value that holds one), which lives on the `strings` stack" if cls == "S"
                                else "a collection built in the body (`collect()`, a comprehension), which lives on the `temps` stack")
                        self.err(n.line, f"`{tgt.name}` was bound before the loop, so the loop can't carry it on: {what}, and the reset at the end of each iteration reclaims it. Build it before the loop, or carry a fixed-size value")
                    if self.in_daemon and ov is not None:
                        self.check_grow(n, tgt, ov)          # a daemon body grows an outer name by rebinding: C3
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
                space = self.space_of(n.value, sc) if n.op == "=" and not isinstance(n.targets, list) else None
                sc.vars[tgt.name] = Var(ann or t, res, self.loop_depth)
                sc.vars[tgt.name].space = space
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
                if not isinstance(n.targets, list) and self.loop_depth == 0 and n.value.__class__ is Call and n.value.fn.__class__ is Name \
                        and n.value.fn.name in self.tuples and sc.find(n.value.fn.name) is None:
                    self._csc = sc
                    cf = {}
                    tfs = [f.name for f in self.tuples[n.value.fn.name].fields or []]
                    for k, a in enumerate(n.value.args or []):
                        if a is None or a.expr is None or getattr(a, "mod", None):
                            continue
                        nm = a.label if getattr(a, "label", None) else (tfs[k] if k < len(tfs) else None)
                        v = self.const_int(a.expr) if nm is not None else None
                        if v is not None:
                            cf[nm] = v
                    sc.vars[tgt.name].cfields = cf or None
                if not isinstance(n.targets, list) and self.loop_depth == 0 and n.value.__class__ is Call and n.value.fn.__class__ is Name \
                        and n.value.fn.name not in self.tuples and sc.vars.get(tgt.name) is not None:
                    self._csc = sc
                    sc.vars[tgt.name].cv = self.rf_const_call(n.value, sc)     # `y = g()` where g is pure and its arguments are constant
                if not isinstance(n.targets, list) and self.loop_depth == 0 and n.ann is None and n.op == "=" and sc.vars.get(tgt.name) is not None \
                        and not (n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name in self.tuples):
                    self._csc = sc
                    cvv = self.const_int(n.value)
                    if cvv is None and n.value.__class__ is Call:
                        cvv = self.rf_const_call(n.value, sc)
                    if cvv is None and n.value.__class__ is ForE:
                        lr = getattr(self, "loop_results", {}).get(id(n.value))
                        if lr is not None:
                            cvv = const_eval(lr[1], lr[0])          # `r = for ... else x`: the value the loop leaves with
                    sc.vars[tgt.name].cv = cvv                                   # `x = 3`: the constant value of an unannotated binding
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
                elif tgt.__class__ is PTuple and vt is not None and (vt in INTS or vt in ("String", "Bool", "Float", "Decimal", "Char")) \
                        and not any(q.__class__ is PRest for _, q in tgt.items or []):
                    self.err(n.line, f"this pattern takes the value apart into {len(tgt.items or [])} names, but the value is `{tshow(vt)}`, not a tuple")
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
            self.err(n.line, "a let-else leaves the whole function, and " + ("a `daemon` body" if self.in_daemon else "an inline fiber (`run fn`)")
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
            csc = Sc(sc)                     # names an `is` test binds stay in this test: not after the `if`
            ct = self.t(cond, csc)
            if ct is not None and ct != "Bool":
                self.err(n.line, f"`if` condition must be `Bool`, found `{tshow(ct)}`")
            scopes.append(self.apply_facts(csc, self.merge_facts(acc, self.fact_set(cond, sc, True))))
            eqs.append(self.is_eqs(cond, sc))
            acc = self.merge_facts(acc, self.fact_set(cond, sc, False))
        cur = self.apply_facts(sc, acc)        # the scope of the `else`: what every test before it ruled out
        if n.else_ is not None:
            scopes.append(cur)
        bodies = [b for _, b in n.branches] + ([n.else_] if n.else_ is not None else [])
        # evaluate for types separately from move-merging
        base = dict(self.moved)
        rf_sets = self.rf_if_branches(n, sc)
        for bi, (b, (bsc, bpaths), rf) in enumerate(arm_iter(n, zip(bodies, scopes, rf_sets))):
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

    def is_builtin_set(self, fn, tables):
        """A call of the builtin `set`, which copies onto the temps stack, not a function the program or a package defines."""
        return fn.__class__ is Name and fn.name == "set" and "set" not in tables[0] and "set" not in tables[2]

    def space_of(self, v, sc):
        """The memory class of an expression: "S" (built at run time on the strings stack), "T" (a temporary on the temps stack), "readonly", "scalar", or None when not known.
        A name bound before the innermost loop has no class here: it passes through the loop untouched (docs/memory-spaces-design.md)."""
        if GC[0] or v is None:
            return None
        c = v.__class__
        if c is StrLit:
            return "S" if any(p.__class__ is Interp for p in v.parts) else "readonly"
        if c is IntLit or c is FloatLit or c is BoolLit:
            return "scalar"
        if c is Name:
            var = sc.find(v.name)
            if var is None or var.depth < self.loop_depth:
                return None
            return var.space
        if c is Binary and v.op == "+":
            a, b = self.space_of(v.l, sc), self.space_of(v.r, sc)
            if "S" in (a, b):
                return "S"
            return "readonly" if a == b == "readonly" else None
        if c is Binary and v.op == "|" and v.r.__class__ is Name and v.r.name == "collect":
            return "T"
        if c is Call:
            if v.fn.__class__ is Field and v.fn.name == "collect":
                return "T"
            if any(getattr(a, "expr", None).__class__ is CompE for a in (v.args or [])):
                return "T"
            if self.is_builtin_set(v.fn, self.local_tables()):
                return "T"
            return self.call_class(v)
        return None

    def call_class(self, v, tables=None):
        """The class of a call's result: the class of what the callee returns, when the callee can be resolved (see resolve_call)."""
        decl, dtables = self.resolve_call(v.fn, tables or self.local_tables())
        return None if decl is None else self.return_class(decl, dtables)

    def local_tables(self):
        """(functions by name, import aliases, imported names) of this program: an alias or name maps to a package key."""
        if "_local_tables" not in self.__dict__:
            _, aliases, names = self.tables_of(getattr(self, "program", None) and self.program.stmts or [])
            self._local_tables = (self.fns, aliases, names)
        return self._local_tables

    def tables_of(self, stmts):
        """The function declarations, import aliases and imported names of a list of top-level statements."""
        fns, aliases, names = {}, {}, {}
        for st in stmts:
            if st.__class__ is FnDecl:
                fns.setdefault(st.name, []).append(st)
            elif st.__class__ is ImportDecl:
                key = tuple(st.pkg)
                aliases[st.alias or st.pkg[-1]] = key
                for nm in (st.names or []):
                    orig, local = import_pair(nm)
                    names[local] = (key, orig)
        return fns, aliases, names

    def foreign_tables(self, key):
        """The tables of an imported package, read once (the package is parsed by package_program)."""
        cache = self.__dict__.setdefault("_foreign_tables", {})
        if key not in cache:
            stmts = self.package_program(list(key))
            cache[key] = self.tables_of(stmts) if stmts else ({}, {}, {})
        return cache[key]

    def resolve_call(self, fn, tables):
        """The one declaration a call's callee names, and the tables it is read in, or (None, None) when it is not known: a
        function value, a name with more than one declaration, or a package this checker cannot read."""
        fns, aliases, names = tables
        if fn.__class__ is Name:
            if fn.name in names:                 # an imported name is also registered here as a stub without a body: read the package
                key, orig = names[fn.name]
                return self.resolve_in(key, orig)
            if fn.name in fns:
                return (fns[fn.name][0], tables) if len(fns[fn.name]) == 1 else (None, None)
        if fn.__class__ is Field and fn.obj.__class__ is Name and fn.obj.name in aliases and fn.obj.name not in fns:
            return self.resolve_in(aliases[fn.obj.name], fn.name)
        return (None, None)

    def resolve_in(self, key, name):
        t = self.foreign_tables(key)
        lst = t[0].get(name)
        return (lst[0], t) if lst and len(lst) == 1 else (None, None)

    def return_class(self, decl, tables=None):
        """The class a function returns: the join of its `return` values and its final expression, where a name is classed by
        the assignments in its body. S wins over T, T over readonly; a parameter or an unknown call makes it unknown."""
        tables = tables or self.local_tables()
        cache = self.__dict__.setdefault("_ret_cache", {})
        busy = self.__dict__.setdefault("_ret_busy", set())
        if id(decl) in cache:
            return cache[id(decl)]
        if id(decl) in busy or decl.body is None:
            return None                              # recursion: unknown, so the answer does not depend on the order of the check
        busy.add(id(decl))
        try:
            env = {}
            for x in self.iter_nodes(decl.body):
                if x.__class__ is Assign and x.op == "=" and x.targets.__class__ is PBind:
                    k = self.static_class(x.value, env, tables)
                    if k is not None:
                        env[x.targets.name] = k if env.get(x.targets.name) not in ("S", "T") else env[x.targets.name]
            kinds = []
            for x in self.iter_nodes(decl.body):
                if x.__class__ is Return and x.e is not None:
                    kinds.append(self.static_class(x.e, env, tables))
            stmts = decl.body.stmts if decl.body.__class__ is Block else []
            if stmts and stmts[-1].__class__ is ExprStmt:
                kinds.append(self.static_class(stmts[-1].e, env, tables))
            if not kinds or any(k is None for k in kinds):
                res = None
            elif "S" in kinds:
                res = "S"
            elif "T" in kinds:
                res = "T"
            else:
                res = "readonly"
        finally:
            busy.discard(id(decl))
        cache[id(decl)] = res
        return res

    def static_class(self, e, env, tables):
        """The class of an expression inside a function body, with names classed from `env` (no scope needed)."""
        c = e.__class__
        if c is StrLit:
            return "S" if any(p.__class__ is Interp for p in e.parts) else "readonly"
        if c is IntLit or c is FloatLit or c is BoolLit:
            return "scalar"
        if c is Name:
            return env.get(e.name)
        if c is Binary and e.op == "+":
            a, b = self.static_class(e.l, env, tables), self.static_class(e.r, env, tables)
            if "S" in (a, b):
                return "S"
            return "readonly" if a in ("readonly", "scalar") and b in ("readonly", "scalar") else None
        if c is Binary and e.op == "|" and e.r.__class__ is Name and e.r.name == "collect":
            return "T"
        if c is Call:
            if e.fn.__class__ is Field and e.fn.name == "collect":
                return "T"
            if any(getattr(a, "expr", None).__class__ is CompE for a in (e.args or [])):
                return "T"
            if self.is_builtin_set(e.fn, tables):
                return "T"
            return self.call_class(e, tables)
        return None

    def grows_kind(self, t):
        """A String or a List: the values that a `+` grows by rebinding (C3 of docs/memory-spaces-design.md)."""
        return t == "String" or (t.__class__ is tuple and len(t) > 1 and t[0] == "app" and t[1] == "List")

    def check_grow(self, n, tgt, ov):
        """C3 for a loop: a `String` or `List` copied in by `in` and grown by rebinding (`acc = acc + e` or `acc += e`) is carried to the
        next iteration, and the reset at the end of each iteration reclaims it, unless the loop hands it out (`break(acc)` or an `else`
        that gives `acc`). A daemon hands nothing out."""
        if GC[0] or ov.depth >= self.loop_depth or not self.grows_kind(ov.ty):
            return
        grows = n.op == "+=" or self.grows_string(n.value, tgt.name)
        if not grows:
            return
        handed = not self.in_daemon and (bool(self.break_names) and tgt.name in self.break_names[-1]
                                         or bool(self.else_names) and tgt.name in self.else_names[-1])
        if handed:
            return
        where = "a `daemon` body" if self.in_daemon else "a loop"
        self.err(n.line, f"{where} can't grow `{tgt.name}` by rebinding it: the rebinding is carried to the next iteration, and the reset at the end of each iteration reclaims the grown value (C3 of docs/memory-spaces-design.md). Use an Atom holding fixed-size data, build the value before the loop, or hand it out with `break({tgt.name})` or an `else` that gives `{tgt.name}`")

    def grows_string(self, v, name):
        """True for `name + e` (a string concatenation with the name first): the shape that grows a string by rebinding (C3)."""
        return v.__class__ is Binary and v.op == "+" and v.l.__class__ is Name and v.l.name == name

    def s_space_text(self, v):
        """True for a string built at run time on the strings stack: an interpolated string with a variable in it (C1 of docs/memory-spaces-design.md)."""
        return v.__class__ is StrLit and any(p.__class__ is Interp for p in v.parts)

    def e_ForE(self, n, sc):
        r = self._e_ForE_checked(n, sc)
        self.loop_const_after(n, sc)
        return r

    def loop_const_after(self, n, sc):
        """A `for` over a constant range whose body only assigns constant integers to names outside it: run the loop on constants
        and give those names their final values (`cv`), so a later `return x` is checked against its real value (`in x` starts from
        the outer `x`). Anything else in the body, or a name without a constant value, leaves the names unknown."""
        from .ast import Assign as _Asg
        if n.else_ is None or n.iter.__class__ is not RangeE or n.iter.step is not None or n.pat.__class__ is not PBind:
            return
        body = n.body.stmts if n.body.__class__ is Block else None
        if not body:
            return
        self._csc = sc
        lo, hi = self.const_int(n.iter.lo) if n.iter.lo is not None else None, self.const_int(n.iter.hi) if n.iter.hi is not None else None
        if lo is None or hi is None:
            return
        names = []
        body = [st for st in body if st.__class__.__name__ != "Carry"]
        for st in body:
            if st.__class__ is not _Asg or st.targets.__class__ is list or st.targets.__class__ is not PBind or st.ann is not None or st.value is None:
                return
            if st.op not in ("=", "+=", "-=", "*="):
                return
            if st.targets.name not in names:
                names.append(st.targets.name)
        outer = {}
        for nm in names:
            v = sc.find(nm)
            if v is None or not isinstance(v.cv, int) or isinstance(v.cv, bool) or v.depth > self.loop_depth:
                return
            outer[nm] = v
        env = dict(((nm, v.cv) for nm, v in outer.items()))
        env[n.pat.name] = None
        last = hi if n.iter.incl else hi - 1
        if last - lo > 10000:
            return
        for i in range(lo, last + 1):
            env[n.pat.name] = i
            for st in body:
                val = const_eval(st.value, env)
                if not isinstance(val, int) or isinstance(val, bool):
                    return
                tgt = st.targets.name
                if st.op == "=":
                    env[tgt] = val
                else:
                    cur = env.get(tgt)
                    if not isinstance(cur, int):
                        return
                    env[tgt] = cur + val if st.op == "+=" else cur - val if st.op == "-=" else cur * val
        ee = n.else_
        if ee.__class__ is Block:
            ee = ee.stmts[0].e if ee.stmts and len(ee.stmts) == 1 and ee.stmts[0].__class__ is ExprStmt else None
        if ee is not None:
            self.loop_results = getattr(self, "loop_results", {})
            self.loop_results[id(n)] = (dict(env), ee)      # the value a loop leaves by its `else` arm, read on the final state

    def _e_ForE_checked(self, n, sc):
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
                and it[2][0] is not None and (not self.has_unsettled(it[2][0]) or (it[2][0].__class__ is tuple and it[2][0][0] == "rigid")):
            el = it[2][0]                                   # the loop variable has the collection's element type (a type parameter `T` too)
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
            elif sv is not None and n.lo is not None and n.hi is not None and self.int_literal(n.lo) is not None and self.int_literal(n.hi) is not None:
                # only written literals decide the direction at compile time: a variable bound is an empty range at run time (spec: Default step)
                lo, hi = self.int_literal(n.lo), self.int_literal(n.hi)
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

    def iter_elem(self, it, iter_node):
        """The type a loop variable gets when it walks `it` (the type of its iterable), or None when it is not known: the same
        rule as `for`: a collection's element, an Int for a range, and a (key, value) pair for a Dict."""
        if it.__class__ is tuple and it[0] == "app" and it[1] in ("List", "Array", "Ring", "Set", "Stream", "ChanR") and len(it[2]) == 1 \
                and it[2][0] is not None and (not self.has_unsettled(it[2][0]) or (it[2][0].__class__ is tuple and it[2][0][0] == "rigid")):
            return it[2][0]
        if iter_node.__class__ is RangeE and it is not None and it in ("Int",):
            return "Int"
        if it.__class__ is tuple and it[0] == "app" and it[1] == "Dict" and len(it[2]) == 2 and None not in it[2] \
                and not any(self.has_unsettled(x) for x in it[2]):
            return ("tup", (it[2][0], it[2][1]))
        return None

    def e_ForM(self, n, sc):
        inner = Sc(sc)
        for line in n.lines or []:
            kind, pat, expr, else_ = line
            et = self.ev(expr, inner)[0]
            if pat is not None:
                self.bind_pat(pat, inner, self.iter_elem(et, expr))
            self.ev(else_, inner)
        self.ev(n.yield_, inner)
        return None, None

    def e_CompE(self, n, sc):
        inner = Sc(sc)
        it = self.ev(n.iter, sc)[0]
        if n.pat is not None:
            self.bind_pat(n.pat, inner, self.iter_elem(it, n.iter))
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
        t = n.target
        # an inline fiber's parameters take their types from what it is given: the arguments of `go fn (args)(params)`,
        # or, for the short form `go fn (tx)`, the outer names it is handed; a wrong type is then a compile-time error
        saved_moved = dict(self.moved)
        if t.__class__ is Call and t.fn.__class__ is Lambda and getattr(t.fn, "fiber", False):
            self.lam_hint[id(t.fn)] = ("fn", tuple(self.t(a.expr, sc) for a in t.args or [] if getattr(a, "expr", None) is not None), "Unit")
        elif t.__class__ is Lambda and t.params and all(p.name for p in t.params):
            self.lam_hint[id(t)] = ("fn", tuple(self.t(Name(p.name, line=n.line), sc) for p in t.params), "Unit")
        self.moved = saved_moved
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
        scrut_failed = False
        if n.scrut is not None:
            nd0 = len(self.diags)
            st = self.t(n.scrut, sc)
            scrut_failed = len(self.diags) > nd0      # a subject that failed to check: no coverage error follows from it
        base = dict(self.moved)
        arm_ts = []
        tail = id(n) in self.tail_whens and self.fn_ret is not None
        self.warn_unreachable_arms(n)
        sdn = self.decl_node(n.scrut, sc) if n.scrut is not None else None
        gadt = False
        if not hasattr(self, "ifacts"):
            self.ifacts = []
        for ai, a in enumerate(arm_iter(n, n.arms)):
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
            ufacts_mark = None
            if n.scrut.__class__ is Name and len(a.pats or []) == 1:
                v0 = sc.find(n.scrut.name)
                nt = self.narrowed_type(v0, a.pats[0])
                if nt is not None:
                    inner.vars[n.scrut.name] = Var(nt, v0.resource, v0.depth)      # inside this arm the value has the narrowed type
                    if v0.ty.__class__ is tuple and len(v0.ty) == 2 and v0.ty[0] == "rigid" and self.ty_head(nt) is not None:
                        ufacts_mark = len(getattr(self, "u_facts", []))
                        self.u_facts = getattr(self, "u_facts", []) + [(v0.ty[1], self.ty_head(nt))]   # this arm: `U` admits that member
                    if a.pats[0].__class__ is PAs:
                        inner.vars[a.pats[0].name] = Var(nt, v0.resource, v0.depth)
            for p in a.pats or []:
                if n.scrut is not None:
                    self.check_pat_fit(p, st, getattr(p, "line", 0) or n.line)
            rf_mark = len(self.ifacts)
            self.ifacts.extend(self.rf_arm_facts(n, ai, sc, inner))     # the arm's guard and pattern, and what earlier arms ruled out
            if a.guard is not None:
                self.ev(a.guard, inner)
            at, ac = self.ev(a.body, inner)
            del self.ifacts[rf_mark:]
            if SESS["on"]:
                self.check_endpoints_in(sess_a, getattr(a.body, "line", 0) or n.line)
            arm_ts.append(at)
            if tail and at is not None and (not self.has_unsettled(at) or self.mentions_case_rigid(at)) and not (a.body.__class__ is WhenE or a.body.__class__ is IfE):
                self.settle_mixed(a.body, self.fn_ret)
                self.compat(self.fn_ret, at, ac, getattr(a.body, "line", 0) or n.line)       # an arm's value is the function's result
            if ufacts_mark is not None:                    # the arm's `U` facts hold while its value is checked, and no longer
                self.u_facts = self.u_facts[:ufacts_mark]
            self.tp_eq = old_eq
            self.tp_decl = old_decl
        self.moved = base
        self.branches_moves([a.body for a in n.arms], sc, True)
        if n.scrut is not None:
            self.union_cover(n, sc, st)
            self.generic_union_cover(n, sdn)
            nd = len(self.diags)
            if not scrut_failed:
                self.exhaustive(n, st)
            if len(self.diags) == nd and not gadt and not scrut_failed:
                self.nested_cover(n, st)
        if n.scrut is not None and not gadt:
            self.check_branch_types(arm_ts, n.line, "`when`", n)
        if n.scrut is not None and arm_ts and arm_ts[0] is not None and all(t == arm_ts[0] for t in arm_ts):
            return arm_ts[0], None              # every arm gives one type, so the `when` does
        return None, None
