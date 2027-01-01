"""Fns checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    CT,
    LOCAL_TYS,
    LOCAL_VARS,
    SESS,
    _endpoint_state,
    Sc,
    Var,
    _tn,
    re,
    shown_signature,
    tshow,
)


class FnsMixin:

    def check_contract_conditions(self, n, inner):
        """Each `requires` and `ensures` of a function is checked in its scope, as a Bool: its names must be in scope (`result` is the
        result in an `ensures`), and a condition the checker can type must be `Bool`."""
        if not n.contracts:
            return
        sc = Sc(inner)
        if n.ret is not None:
            sc.vars["result"] = Var(self.fn_ret, False, 0)
        for kw, expr, ln, text in n.contracts:
            if kw not in ("requires", "ensures"):
                continue
            ct = self.t(expr, sc)
            if ct is not None and ct != "Bool":
                self.err(ln, f"a condition must be `Bool`, found `{tshow(ct)}`: `{text}`")

    def e_FnDecl(self, n, sc):
        before = len(self.diags)
        LOCAL_VARS.append({})
        try:
            r = self.e_FnDecl_body(n, sc)
        finally:
            found = LOCAL_VARS.pop()
        # the locals of the body, each once, with the types the checker worked out for them: the interpreter sizes the frame from these (Spec section 3)
        LOCAL_TYS[id(n)] = (n, [(key[2], v.ty, v.inttype) for key, v in found.items()])
        if len(self.diags) > before and CT[0] is not None:
            CT[0].bad_names.add(n.name)     # a function whose body has an error is not run by the compiler (no cascade of run-time aborts)
        return r

    def e_FnDecl_body(self, n, sc):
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
        inner.label = getattr(n, "label", None)     # `t: fn`: `name@t` reads this function's own locals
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
        saved_decl, self.tp_decl = self.tp_decl, {**getattr(self, "impl_tp_decl", {}), **{t.name: t for t in (n.tparams or [])}}
        impl_tps = getattr(self, "impl_tps", ())
        self.fn_tparams = tuple(t.name for t in (n.tparams or [])) + tuple(x for x in impl_tps if x not in {t.name for t in (n.tparams or [])})
        self.loop_depth, self.exit_ctx, self.moved = 0, False, {}
        self.check_has_bounds(n.tparams or [], n.line)
        for tp in n.tparams or []:
            inner.vars[tp.name] = Var(None, False, 0)
        for nm in impl_tps:                       # an impl's type parameters are in scope in its members, as the function's are
            if nm not in inner.vars:
                inner.vars[nm] = Var(None, False, 0)
        for p in n.params or []:
            res = self.is_res_type(p.type)
            if p.name:
                pty = self.ty_of_type(p.type)
                if p.name == "self" and p.type is None and getattr(self, "impl_gadt", None) is not None:
                    pty = self.ty_of_type(self.impl_gadt)          # `self` of a method in `impl[T] Value[T]`: a `Value[T]` that `when self` can refine
                elif p.name == "self" and p.type is None and getattr(self, "impl_target", None) is not None and (not impl_tps or self.impl_union_bounded()):
                    pty = self.ty_of_type(self.impl_target)        # `self` of any other method: the type the `impl` is for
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
            if p.default is not None:
                dt, dc = self.ev(p.default, inner)
                pt = self.ty_of_type(p.type) if p.type is not None else None
                if pt is not None and dt is not None and not self.has_unsettled(pt):
                    self.compat(pt, dt, dc, n.line)      # a default must be a value of the parameter's type
            self.check_type_arity(p.type, n.line)
        if LOCAL_VARS:
            LOCAL_VARS[-1].clear()          # the parameters are counted by their own slots, not as locals
        before = set(LOCAL_VARS[-1]) if LOCAL_VARS else set()
        for nm in n.locals or []:
            inner.vars[nm] = Var(None, False, 0)
        if LOCAL_VARS:
            for key in set(LOCAL_VARS[-1]) - before:
                del LOCAL_VARS[-1][key]      # these placeholders are replaced by the assignments that bind the names: not locals of their own
        saved_ifacts, self.ifacts = self.ifacts, []
        self.rf_enter_fn(n, inner)
        saved_rf = self.rf_begin_fn(n)
        self.fn_ret = self.ty_of_type(n.ret) if n.ret is not None else None
        self.in_fiber = False
        self.check_contract_conditions(n, inner)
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
                if te.__class__ is Lambda and self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn":
                    self.lam_hint[id(te)] = self.fn_ret           # a closure returned as the value takes its parameter types from the result
                self.has_expect(te, n.ret)
            rb = n.body.e if n.body.__class__ is ExprStmt else n.body
            if rb.__class__ is not Block and self.rf_is_exit(rb):
                self.rf_exit(rb, inner)
            t, c = self.ev(n.body, inner)
            self.check_tail(n.body, inner)
            tail = n.body.stmts[-1] if n.body.__class__ is Block and n.body.stmts else n.body
            tail = tail.e if tail.__class__ in (ExprStmt, Return) else tail
            if n.ret is not None and tail.__class__ in (Name, Call, Binary, Unary, Field):
                self.width_assign(tail, inner, n.ret, n.line)      # the value a function returns narrows only by a `cast`, as elsewhere
            self.rf_check_result_size(n, tail, inner)              # a result's declared size, checked against the body's value where the solver can tell
            self.tag_tails(n)
            for call in self.check_tailrec(n, "tailrec" in (n.flags or ())) or []:        # any function: a self-call in tail position runs as a loop
                self.check_tail_args(call)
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
            s = _endpoint_state(v.ty) if v.ty[2] else None
            who = f"`{nm}`" if nm else "a session endpoint"
            if s.__class__ is tuple and len(s) > 1 and (s[1] == "End" or str(s[1]).endswith(".End")):
                fin = "session.finish_role" if v.ty[1] in ("Role", "session.Role") or str(v.ty[1]).endswith(".Role") else "finish"
                self.err(line, f"{who} reached the end of its protocol but is never finished: call `{fin}({nm or '...'})`")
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

    def member_bound_text(self, tp):
        """The written type a type parameter is fixed to by a member name bound (`U Lit`, `U Add[Arith]`), or None."""
        for b in tp.bounds or []:
            n = _tn(b)
            if n is not None and n != "Has" and (n in self.tuples or n in self.enums) and not self.bound_mentions(b, tp.name):
                return self.type_node_text(b)
        return None

    def bound_mentions(self, b, name):
        """True when the written bound `b` uses the type parameter `name` itself (`Add[U]` in `U Add[U]`)."""
        return re.search(r"\b" + re.escape(name) + r"\b", self.type_node_text(b)) is not None

    def self_member_bound(self, tp):
        """The bound of `tp` that names a member of its own union, `Add[U]` in `U Add[U]`: the written type, or None."""
        for b in tp.bounds or []:
            n = _tn(b)
            if n is not None and n != "Has" and (n in self.tuples or n in self.enums) and self.bound_mentions(b, tp.name):
                return b
        return None

    def check_self_member_bound(self, fd, tp, ta, line):
        """`fn add[U Add[U]]` called as `add[Arith]`: `Arith` must list `Add[Arith]` as a member, since `U` ranges over its members."""
        b = self.self_member_bound(tp)
        if b is None:
            return
        arg = _tn(ta)
        if arg is None or arg not in self.aliases or self.aliases[arg].kind != "union":
            self.err(line, f"`{fd.name}` bounds `{tp.name}` to `{self.type_node_text(b)}`: write a union name here, which lists that member (`{self.type_node_text(ta)}` is not a union)")
            return
        arg_t = self.ty_of_type(ta)
        want = tys.subst(self.ty_of_type(b, 0, {tp.name}), {tp.name: arg_t})
        if want is not None and want not in self.union_member_types(arg):
            need = re.sub(r"\b" + re.escape(tp.name) + r"\b", self.type_node_text(ta), self.type_node_text(b))
            self.err(line, f"`{self.type_node_text(ta)}` has no `{need}`, which `{fd.name}` needs of `{tp.name}` (`{tp.name} {self.type_node_text(b)}`): add it to the union")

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
        elif c is DoE or (c is DoRecv and e.kind == "do"):
            self.value_tails(e.body, out)                    # a `do` block's value is its last expression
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

    def check_tail_args(self, call):
        """With GC off, a self tail call resets the strings and temps stacks (Spec section 3), so an argument built at run time
        (a string, or a temporary collection) would be reclaimed by the call that receives it: the checker refuses that.
        The classes were read where the call was checked (e_Call), when the names it uses were in scope."""
        rec = self.self_call_spaces.get(id(call))
        for k in (rec[1] if rec is not None else []):
            if k in ("S", "T"):
                what = "a string built at run time (`$`, `+`, or a value that holds one)" if k == "S" else "a temporary collection (`collect()`, a comprehension, or `set`)"
                self.err(call.line, f"this tail call passes {what}: the call resets the strings and temps stacks, which reclaim it; pass a fixed-size value, or build the value in the call")
                return

    def check_tailrec(self, n, strict=True):
        """`tailrec fn`: every call to the function itself must be in tail position.  Any other function gets the same loop for the
        self-calls that are in tail position (the language runs a tail call in constant stack), and no error for the rest."""
        if not strict and ("fiber" in (n.flags or ()) or getattr(n, "name", None) is None):
            return []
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
        tails = [call for call in selfcalls if id(call) in ok]
        if (not bad or not strict) and not getattr(n, "contracts", None):
            from .values import TAILSELF
            for call in tails:
                TAILSELF[id(call)] = n   # the interpreter turns these calls into a loop
        return tails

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
        # a body that leaves early (`return`, `break`, `continue` on a line before its last) never reaches its last line: that line
        # is not a result (it is reported as dead code, and the early exit is checked where it is written)
        dead_tail = body.__class__ is Block and any(self.exits_here(x) for x in (body.stmts or [])[:-1])
        for e in ([] if dead_tail else self.tails(body)):
            esc, epaths = self.tail_ctx.get(id(e), (sc, {}))
            t, c = self.eval_with_paths(epaths, lambda: self.quiet(e, esc))
            if t is None and e.__class__ is Call and e.fn.__class__ is GenApp and self.ctor_callee(e.fn) and e.fn.base.__class__ is Name:
                t = self.ty_of_type(TName(path=[e.fn.base.name], groups=e.fn.groups))     # `Add[U](a, b)`: the type it is written with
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
        if c is DoE or (c is DoRecv and e.kind == "do"):
            return self.tails(e.body)                       # a `do` block's value is its last expression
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
        if c is Call and self.fn_ret.__class__ is tuple and self.fn_ret[0] == "rigid" and self.ctor_callee(e.fn):
            return [e]                       # `Add[U](a, b)` returned as `U`: checked against the union bound, so it is refused unless a member
        if c is Lambda and self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn" and len(self.fn_ret) > 3:
            return [e]                       # a closure returned where the result type is written with a capture layout
        return []

    def check_has_bounds(self, tparams, line):
        """In a bound, `Has` is always the built-in union bound (`U Has[X]`). A program that declares its own `Has` cannot use it there."""
        own = "Has" in self.iface_decls or "Has" in self.tuples or "Has" in self.enums or "Has" in self.aliases
        for tp in tparams:
            for b in tp.bounds or []:
                if own and _tn(b) == "Has":
                    self.err(line, f"`{tp.name} Has[...]` is the built-in union bound, but this program declares its own `Has`: rename that declaration, since `Has` in a bound is always the built-in")
                    return

    def ctor_callee(self, f):
        """True when `f` names a tuple or enum constructor, with or without type arguments (`Add`, `Add[U]`)."""
        if f.__class__ is GenApp:
            f = f.base
        return f.__class__ is Name and f.name not in (None,) and (f.name in self.tuples or f.name in self.enums)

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
