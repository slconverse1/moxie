"""Facts checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
import copy
import itertools
import os
import re
from .ast import *
from .pexpr import MUT_RE, max_ph, ph_lambda
from .values import UTAGS
from . import tys
from . import rxtype, units
from .calops import CAL_OPS
from .check_base import BUILTIN_COLLECTIONS
from .refinecheck import RefineMixin
from .check_base import (
    _tn,
    Diag,
    INTS,
    NOANY,
    Sc,
    Var,
    tshow,
    tys,
)


def ph_to_names(x):
    """A copy of a placeholder body with each `_`/`_k` placeholder replaced by the name `_k`, the parameter that ph_lambda gives it."""
    if isinstance(x, PH):
        return Name(f"_{x.idx}", line=x.line)
    if isinstance(x, list):
        return [ph_to_names(i) for i in x]
    if isinstance(x, tuple):
        return tuple(ph_to_names(i) for i in x)
    if isinstance(x, N):
        for f in x._fields:
            setattr(x, f, ph_to_names(getattr(x, f)))
    return x


class FactsMixin:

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

    def impl_union_bounded(self):
        """True when every type parameter of the impl being checked is bounded by a union (`impl[E Arith]`): then `self` has the
        impl's target type, and returning a member of the union as `E` is checked."""
        tps = getattr(self, "impl_tp_decl", {}) or {}
        return bool(tps) and all(self.union_bound_name(k) is not None for k in tps)

    def union_bound_name(self, name):
        """The union a type parameter is bounded by (`U Arith`), or None."""
        tp = self.tp_decl.get(name)
        for b in (tp.bounds or []) if tp is not None else []:
            n = _tn(b)
            if n is not None and n in self.aliases and self.aliases[n].kind == "union":
                return n
        return None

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
        if members is None and v.ty.__class__ is tuple and len(v.ty) == 2 and v.ty[0] == "rigid":
            bn = self.union_bound_name(v.ty[1])          # `u U` with `U Arith`: the members of Arith are what the match can name
            if bn is not None:
                members = {self.ty_head(m) for m in self.union_member_types(bn)}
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
        if p.__class__ is PCon and len(p.path) == 1 and p.args is None and p.path[0] in self.aliases and p.path[0] not in self.cases:
            ad = self.aliases[p.path[0]]
            tn = ad.type
            if getattr(ad, "kind", None) == "alias" and not (ad.tparams or []) and getattr(ad, "where", None) is None \
                    and tn.__class__ is TName and len(tn.path) == 1 and not getattr(tn, "groups", None) and tn.path[0] not in self.aliases:
                return tn.path[0]                          # `x is Id` with `type Id = Int`: the alias is the plain type it names
            return None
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
            return p.path[0], all(ap.__class__ is PWild or ap.__class__ is PBind for _l, ap in p.args), "tuple"
        # an enum case (`Circle(r)`, or `Shape.Circle(r)`) names its enum: the test is about the enum, and never always true
        if p.__class__ is PCon and p.path[-1] not in ("Ok", "Err"):
            if len(p.path) == 2 and p.path[0] in self.enums:
                return p.path[0], False, "enum"
            if len(p.path) == 1 and p.path[0] in self.cases and len(self.cases[p.path[0]]) == 1:
                return self.cases[p.path[0]][0], False, "enum"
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
                if head[2] == "enum" and t0.__class__ is tuple and t0[0] == "named" and t0[1] in self.enums:
                    return                                # two enums: the check on the case already says it can never match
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

    def check_is_arity(self, p):
        """The field count of every case pattern inside an `is` pattern (the `when` arms get this from check_pat_names)."""
        c = p.__class__
        if c is PCon:
            self.check_pat_arity(p)
            for _, q in p.args or []:
                self.check_is_arity(q)
        elif c is PTuple:
            for _, q in p.items or []:
                self.check_is_arity(q)
        elif c is PAs:
            self.check_is_arity(p.pat)

    def e_IsOp(self, n, sc):
        et = self.ev(n.e, sc)[0]
        self.check_pat_fit(n.pat, et, n.line)
        self.check_is_arity(n.pat)
        self.check_constant_is(n, sc)
        nt = self.narrowed_type(sc.find(n.e.name), n.pat) if n.e.__class__ is Name else None
        if not getattr(self, "hide_is", False):          # under `or` or `not` the names are not bound
            for nm in self.pat_names(n.pat):
                sc.vars[nm] = Var(nt if (nt is not None and n.pat.__class__ is PAs and n.pat.name == nm) else None, False, self.loop_depth)
            self.bind_payloads(n.pat, self.decl_node(n.e, sc), sc)
        return "Bool", None


    @staticmethod
    def base(t):
        return "Int" if t.__class__ is tuple and t[0] == "bounded" else t

    def fmap_check(self, n, sc, rt):
        """`f <$> x` for an Option or Result: checked as `x` taken apart, with `f` bound to a name first, so an untyped lambda
        is rechecked against the element type (`(_ + 1) <$> Some("a")` is an error). Same as writing the `when` by hand."""
        ln = n.line
        fv = f"fmap_f{ln}"
        if rt[1] == "Option":
            arms = [Arm([PCon(["Some"], [(None, PBind("v", line=ln))], line=ln)], None,
                        Call(Name("Some", line=ln), [Arg(None, Call(Name(fv, line=ln), [Arg(None, Name("v", line=ln), None, line=ln)], None, None, None, None, None, line=ln), None, line=ln)], None, None, None, None, None, line=ln), line=ln),
                    Arm([PCon(["None"], None, line=ln)], None, Name("None", line=ln), line=ln)]
        else:
            arms = [Arm([PCon(["Ok"], [(None, PBind("v", line=ln))], line=ln)], None,
                        Call(Name("Ok", line=ln), [Arg(None, Call(Name(fv, line=ln), [Arg(None, Name("v", line=ln), None, line=ln)], None, None, None, None, None, line=ln), None, line=ln)], None, None, None, None, None, line=ln), line=ln),
                    Arm([PCon(["Err"], [(None, PBind("e", line=ln))], line=ln)], None,
                        Call(Name("Err", line=ln), [Arg(None, Name("e", line=ln), None, line=ln)], None, None, None, None, None, line=ln), line=ln)]
        lhs = copy.deepcopy(n.l)
        if lhs.__class__ is not Lambda and max_ph(lhs) >= 1:
            lhs = ph_lambda(lhs, ln)                  # `(_ + 1)` as a function, as the interpreter makes it
        if lhs.__class__ is Lambda:
            lhs.body = ph_to_names(lhs.body)          # `(_ + 1)`: its `_` is the parameter `_1`, which the recheck can type
        tree = Block([Assign(PBind(fv, line=ln), lhs, None, "=", None, line=ln),
                      ExprStmt(WhenE(copy.deepcopy(n.r), arms, line=ln), line=ln)], line=ln)
        return self.ev(tree, sc)[0], None

    def e_Binary(self, n, sc):
        lt, lc = self.ev(n.l, sc)
        rt, rc = self.ev(n.r, sc)
        a, b = self.base(lt), self.base(rt)
        op = n.op
        if op == "+" and a.__class__ is tuple and len(a) >= 2 and a[0] == "app" and a[1] == "Set" and rt is not None:
            # `s + x` adds an element: the element must be hashable, as `Set(x)` requires
            if rt.__class__ is tuple and rt[0] == "app" and rt[1] in BUILTIN_COLLECTIONS and rt[1] != "Set":
                self.need_hash_collection(rt[1], n.line, "a Set element")          # `a + b` on two Sets is their union, not an element
            elif rt.__class__ is tuple and rt[0] == "named" and (rt[1] in self.tuples or rt[1] in self.enums):
                self.need_hash(rt[1], n.line, "a Set element")
        if op == "<$>" and rt.__class__ is tuple and rt[0] == "app" and rt[1] in ("Option", "Result") \
                and rt[1] not in self.tuples and rt[1] not in self.aliases:
            return self.fmap_check(n, sc, rt)
        if op not in ("==", "~=") and not (lt.__class__ is tuple and lt[0] == "named") and not (rt.__class__ is tuple and rt[0] == "named"):
            for x, xt in ((n.l, lt), (n.r, rt)):
                if xt.__class__ is tuple and xt[0] == "unionv":
                    self.err(n.line, f"`{op}` can't take `{xt[1]}`: a value of a union is one of its members, so test it first (`if x is T` or a `when`)")
                    return None, None
        cal = lambda t: t[1] if t.__class__ is tuple and len(t) == 2 and t[0] == "named" else None
        if op in ("+", "-") and cal(a) and cal(b) and (op, cal(a), cal(b)) in CAL_OPS:
            return ("named", CAL_OPS[(op, cal(a), cal(b))]), None      # Date + Period, DateTime - DateTime, ...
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
                                     f"or `int_{'add' if op == '+' else 'sub' if op == '-' else 'mul'}(a, b, overflow: Overflow.Wrap)` if wrapping is what you want")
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
            if a.__class__ is tuple and a[0] == "named" and isinstance(a[1], str) and (a[1] in self.tuples or a[1] in self.enums) and op in self.OP_NAMES:
                r = self.user_op_result(n, op, a, b)
                if r is not NOANY:
                    return r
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
                clash = (el in self.SCAL and other in self.SCAL and el != other) \
                    or (decl(el) and other in self.SCAL) or (el in self.SCAL and decl(other)) or (decl(el) and decl(other) and el != other)
                if clash:
                    self.err(n.line, (f"cannot add a `{tshow(other)}` to a `{tshow(a)}`" if op == "+" else f"cannot apply `{op}` to a `{tshow(a)}` and a `{tshow(other)}`") + f": its elements are `{tshow(el)}`; an `Int` and a `Double` don't mix silently, so convert on purpose (`cast`)" if el in ("Int",) and other in ("Float","Double") or el in ("Float","Double") and other == "Int" else (f"cannot add a `{tshow(other)}` to a `{tshow(a)}`" if op == "+" else f"cannot apply `{op}` to a `{tshow(a)}` and a `{tshow(other)}`") + f": its elements are `{tshow(el)}`")
                    return None, None
            if op == "+" and a.__class__ is tuple and a[0] == "app" and a[1] == "List" and b.__class__ is tuple and b[0] == "app" \
                    and b[1] == "List" and len(a[2]) == 1 and len(b[2]) == 1:
                el = tys.join(a[2][0], b[2][0])       # List + List is a List of their elements; a DLList operand gives a DLList
                if el is not None and el != "conflict":
                    dl = a[1].__class__ is tys.DLHead or b[1].__class__ is tys.DLHead
                    return ("app", tys.DL_HEAD if dl else "List", (el,)), None
            if op == "+" and a.__class__ is tuple and a[0] == "app" and a[1] == "Array" and b.__class__ is tuple and b[0] == "app" \
                    and b[1] == "Array" and len(a[2]) == 1 and len(b[2]) == 1:
                el = tys.join(a[2][0], b[2][0])       # Array + Array is an Array of their elements; the length is the sum, so the result has no fixed length
                if el is not None and el != "conflict":
                    return ("app", "Array", (el,)), None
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
