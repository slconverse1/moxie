"""Refinements in the checker (Spec 9c): `fn get(xs List[T], i Int where i >= 0 and i < len(xs)) T`.

A parameter's `where` is a condition over integer terms that the compiler proves at every call.  What it can use as facts:
the enclosing function's own `where` clauses, the branch of an `if`/`elif`/`else` it is in, what an early exit rules out,
the range of a `for i in a..b` variable, a name bound once to a linear expression, constants, and bounded integer types.
It proves with the small solver in `refine.py` (linear integer arithmetic, `and`, `or`, `not`, `len`), so an answer of "yes"
is true, "no" means the condition can never hold there (an error), and "unknown" is also an error, with advice to guard the call.
"""
from . import refine as R
from .ast import *
from .tys import *   # noqa
INTS = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"}


class _NoScope:
    """A scope with no names: a length read from a literal or a call's declared size, where a name would need a scope."""
    def find(self, name):
        return None


class _FieldAsParam:
    """A tuple field seen as a parameter, so a constructor argument maps to its size name the way a call's argument does."""
    def __init__(self, name, type_):
        self.name = name
        self.type = type_


class RefineMixin:
    # ------------------------------------------------------------ linear terms
    def rf_int_ty(self, t):
        t = self.base(t) if t is not None else None
        return t.__class__ is str and t in INTS or (t.__class__ is tuple and t[0] == "bounded")

    def rf_stable(self, name):
        return name not in self.unstable_names(False)

    def rf_path(self, e, sc, subst):
        """A stable name or field path as text, or None."""
        if e.__class__ is Name:
            if subst is not None:
                return subst.get(("path", e.name))
            v = sc.find(e.name)
            return e.name if v is not None and self.rf_stable(e.name) else None
        if e.__class__ is Field and isinstance(e.name, (str, int)) and not isinstance(e.name, bool):
            b = self.rf_path(e.obj, sc, subst)
            return None if b is None else b + "." + str(e.name)
        return None

    def rf_fresh(self):
        self._rf_n = getattr(self, "_rf_n", 0) + 1
        return R.atom(("fresh", self._rf_n))

    def rf_lin(self, e, sc, subst=None):
        c = e.__class__
        if c is IntLit:
            return R.const(e.v)
        if c is Name:
            if subst is not None:
                v = subst.get(("v", e.name))
                if v is not None:
                    return v
                k = self.consts.get(e.name)
                return R.const(k) if isinstance(k, int) and not isinstance(k, bool) else None
            v = sc.find(e.name)
            if e.name in getattr(self, "rf_size_names", ()) and (v is None or v.ty is None):
                return R.atom(e.name)                      # a declared size is an Int in the body (its type parameter has no type)
            if v is None:
                k = self.consts.get(e.name)
                return R.const(k) if isinstance(k, int) and not isinstance(k, bool) else None
            if isinstance(v.cv, int) and not isinstance(v.cv, bool):
                return R.const(v.cv)                       # a binding whose constant value is known here
            if self.rf_stable(e.name) and (self.rf_int_ty(v.ty) or id(v) in getattr(self, 'rf_intvars', ())):
                return R.atom(e.name)
            return None
        if c is Field and subst is None and e.obj.__class__ is Name:
            v = sc.find(e.obj.name)
            if v is not None and v.cfields and e.name in v.cfields:
                return R.const(v.cfields[e.name])          # a field of a binding to a constructor with a constant there
        if c is Field:
            p = self.rf_path(e, sc, subst)
            if p is None and subst is None and e.obj.__class__ is Call and isinstance(e.name, str):
                p = self.rf_call_name(e.obj) + "." + e.name       # a field of a call's result: named by its call node
            if p is not None and subst is None and self.rf_int_ty(self.quick_ty(e, sc)):
                return R.atom(p)
            return None
        if c is Unary and e.op == "-":
            x = self.rf_lin(e.e, sc, subst)
            return R.scale(x, -1) if x is not None else None
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.rf_lin(e.l, sc, subst), self.rf_lin(e.r, sc, subst)
            if a is None or b is None:
                return None
            if e.op == "+":
                return R.add(a, b)
            if e.op == "-":
                return R.sub(a, b)
            if R.is_const(a):
                return R.scale(b, a[1])
            if R.is_const(b):
                return R.scale(a, b[1])
            return None
        if c is Call and subst is None and not e.trailing:
            v = self.rf_const_call(e, sc)
            if v is not None:
                return R.const(v)                          # a pure function on constant arguments: its value is known here
        if c is Call and e.fn.__class__ is Name and e.fn.name == "len" and "len" not in self.fns and len(e.args or []) == 1 \
                and not e.args[0].label and not getattr(e.args[0], "mod", None):
            return self.rf_len(e.args[0].expr, sc, subst)
        return None

    def rf_const_call(self, e, sc):
        """The value of a call to a pure function of the program whose arguments are all constant integers here (the compile-time
        evaluator runs it), or None."""
        from .check_base import CT
        if CT[0] is None or e.fn.__class__ is not Name or sc.find(e.fn.name) is not None:
            return None
        if any(a is None or a.expr is None or a.label or getattr(a, "mod", None) for a in e.args):
            return None
        key = CT[0].key_of(e.fn)
        if key is None:
            return None
        saved = getattr(self, "_csc", None)
        self._csc = sc
        try:
            vals = [self.const_int(a.expr) for a in e.args]
        finally:
            self._csc = saved
        if any(v is None for v in vals):
            return None
        r = CT[0].call(key, vals, e.line)
        v = r[0] if r else None
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    def rf_len(self, arg, sc, subst):
        if subst is not None and arg.__class__ is Name:
            return subst.get(("len", arg.name))
        p = self.rf_path(arg, sc, subst)
        if p is not None:
            return R.atom(("len", p))
        return None

    # ------------------------------------------------------------ formulas
    CMP = ("<", ">", "<=", ">=", "==", "~=")

    def rf_call_name(self, call):
        """The name a call's result has in the facts: the call node itself, since the result is one value."""
        return "#%d" % id(call)

    def rf_call_result_facts(self, exprs, sc):
        """For each argument that reads a field of a call's result, the invariants of that result's tuple type, read over its name."""
        out = []
        for e in exprs:
            if e is not None and e.__class__ is Field and e.obj.__class__ is Call and isinstance(e.name, str):
                out.extend(self.rf_tuple_facts(self.rf_call_name(e.obj), self.quick_ty(e.obj, sc)))
        return out

    def rf_formula(self, e, sc, subst=None, weak=False):
        """The condition as a formula, or None when some part is not linear integer arithmetic.  With `weak`, an `and` keeps
        the parts it understands (right for a fact: knowing less is safe); otherwise every part must be understood."""
        c = e.__class__
        if c is BoolLit:
            return R.TRUE if e.b else R.FALSE
        if c is Unary and e.op in ("not", "!"):
            f = self.rf_formula(e.e, sc, subst, False)
            return R.neg(f) if f is not None else None
        if c is AndE or c is OrE:
            a, b = self.rf_formula(e.l, sc, subst, weak), self.rf_formula(e.r, sc, subst, weak)
            if c is AndE:
                if weak:
                    return R.conj(*[x for x in (a, b) if x is not None]) if (a is not None or b is not None) else None
                return R.conj(a, b) if a is not None and b is not None else None
            return R.disj(a, b) if a is not None and b is not None else None
        if c is Binary and e.op in self.CMP:
            a, b = self.rf_lin(e.l, sc, subst), self.rf_lin(e.r, sc, subst)
            if a is None or b is None:
                return None
            return R.compare(e.op, a, b)
        return None

    # ------------------------------------------------------------ facts
    def rf_forget(self, name):
        """A name is bound again: every fact that mentions the old one stops holding (it becomes TRUE, so the stack keeps its shape)."""
        def mentions(f):
            if f[0] in ("ge", "eq"):
                for a in f[1][0]:
                    p = a[1] if a.__class__ is tuple and a and a[0] == "len" else a
                    if p.__class__ is str and (p == name or p.startswith(name + ".")):
                        return True
                return False
            return any(mentions(g) for g in f[1])
        fs = getattr(self, "ifacts", None)
        if fs:
            for i, f in enumerate(fs):
                if mentions(f):
                    fs[i] = R.TRUE

    def rf_push(self, f):
        if f is not None:
            self.ifacts.append(f)

    def rf_enter_fn(self, fd, sc):
        """The facts a function body starts with: its parameters' `where` clauses and the ranges of bounded integers."""
        self.ifacts = []
        self.rf_size_names = {t.name for t in fd.tparams or []}      # the declared sizes: Int values in the body and in its facts
        for t in fd.tparams or []:
            if getattr(t, "where", None) is not None:
                self.rf_push(self.rf_formula(t.where, sc, None, True))      # `fn f[n where n >= 2]`: true in the body
        for p in fd.params or []:
            if p.name and p.type is not None:
                t = self.ty_of_type(p.type)
                b = t
                if b.__class__ is tuple and b[0] == "bounded" and p.mod != "ref" and self.rf_stable(p.name):
                    a = R.atom(p.name)
                    self.rf_push(R.compare(">=", a, R.const(b[1])))
                    self.rf_push(R.compare("<=", a, R.const(b[2])))
            if getattr(p, "where", None) is not None and p.mod != "ref":
                self.rf_push(self.rf_formula(p.where, sc, None, True))
            sz = self.one_dim_size_name(p)
            if sz is not None and p.name and p.mod != "ref" and self.rf_stable(p.name):
                self.rf_push(R.compare("==", R.atom(("len", p.name)), R.atom(sz)))      # `xs Array[Int][n]`: len(xs) is n
            if p.name and p.type is not None and p.mod != "ref":
                for f in self.rf_tuple_facts(p.name, self.ty_of_type(p.type)):
                    self.rf_push(f)

    def rf_tuple_facts(self, name, ty):
        """The invariants of the tuple type `ty`, read as facts about the stable name `name`: each field `f` is the atom `name.f`.
        Values never change (spec: invariants), so every value bound to `name` satisfies them."""
        if ty.__class__ is not tuple or len(ty) < 2 or ty[0] not in ("named", "app") or not isinstance(ty[1], str) \
                or ty[1] not in self.tuples or not self.rf_stable(name):
            return []
        td = self.tuples[ty[1]]
        invs = getattr(td, "invariants", None) or []
        if not invs:
            return []
        subst = {("v", fl.name): R.atom(name + "." + fl.name) for fl in td.fields or [] if fl.name}
        out = []
        for _kw, cond, _ln, _text in invs:
            f = self.rf_formula(cond, None, subst, True)
            if f is not None:
                out.append(f)
        return out

    def rf_if_branches(self, n, sc):
        """For each branch of an `if`, the formulas that hold inside it (the earlier tests false, this one true), then the `else`'s."""
        out, acc = [], []
        for cond, _body in n.branches:
            f = self.rf_formula(cond, sc, None, True)
            out.append(acc + ([f] if f is not None else []))
            g = self.rf_formula(cond, sc, None, False)
            if g is not None:
                acc = acc + [R.neg(g)]
        out.append(acc)
        return out

    def rf_pat_formula(self, p, term):
        """The formula that holds when integer `term` matches the literal or range pattern `p`, or None for any other pattern."""
        if p.__class__ is PLit and p.expr.__class__ is IntLit:
            return R.compare("==", term, R.const(p.expr.v))
        if p.__class__ is PRange and p.step is None:
            parts = []
            if p.lo is not None:
                lo = self.rf_lin(p.lo, None) if p.lo.__class__ is IntLit else None
                if lo is None:
                    return None
                parts.append(R.compare(">=", term, lo))
            if p.hi is not None:
                hi = self.rf_lin(p.hi, None) if p.hi.__class__ is IntLit else None
                if hi is None:
                    return None
                parts.append(R.compare("<=" if p.incl else "<", term, hi))
            return R.conj(*parts) if parts else R.TRUE
        return None

    def rf_arm_env(self, arm, term, sc):
        """How an arm's pattern names read in its guard: None when the pattern binds no name (the guard reads the outer scope),
        `{("v", name): term}` when the arm is one name that takes the scrutinee, and False when the names have no linear meaning."""
        names = []
        for p in arm.pats or []:
            self.pat_names(p, names)
        if not names:
            return None
        if len(arm.pats) == 1 and arm.pats[0].__class__ is PBind and term is not None:
            return {("v", names[0]): term}
        return False

    def rf_arm_facts(self, n, i, sc, inner):
        """The facts inside arm `i` of a `when`: its guard holds, and for an integer scrutinee its literal or range pattern gives
        bounds. Each earlier arm failed: its pattern did not match, or its guard was false. A name the pattern binds reads as the
        scrutinee (`k if k > 0` is `scrutinee > 0`)."""
        out = []
        term = self.rf_lin(n.scrut, sc) if n.scrut is not None else None
        a = n.arms[i]
        env = self.rf_arm_env(a, term, sc)
        if isinstance(env, dict):
            name = next(iter(env))[1]
            self.rf_forget(name)                        # the arm's name shadows any outer name, so old facts about it stop holding
            out.append(R.compare("==", R.atom(name), term))
        if a.guard is not None and env is not False:
            g = self.rf_formula(a.guard, inner, None, True)
            if g is not None:
                out.append(g)
        if term is None:
            return out
        if len(a.pats or []) == 1 and env is not False:
            f = self.rf_pat_formula(a.pats[0], term)
            if f is not None:
                out.append(f)
        for earlier in n.arms[:i]:
            if len(earlier.pats or []) != 1:
                continue
            eenv = self.rf_arm_env(earlier, term, sc)
            if eenv is False:
                continue
            if earlier.pats[0].__class__ is PBind:
                pf = R.TRUE                           # a name pattern always matches
            else:
                pf = self.rf_pat_formula(earlier.pats[0], term)
                if pf is None:
                    continue
            if earlier.guard is None:
                out.append(R.neg(pf))
                continue
            gf = self.rf_formula(earlier.guard, sc, eenv, False)
            if gf is not None:
                out.append(R.disj(R.neg(pf), R.neg(gf)))
        return out

    def rf_fall(self, st, sc):
        """The formula that holds after an early-exit statement for the rest of its block, or None."""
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
            if not leaves(st.stmt):
                return None
            g = self.rf_formula(st.cond, sc, None, False)
            return R.neg(g) if g is not None else None
        if st.__class__ is IfE:
            arms, acc = [], []
            for cond, body in st.branches:
                f = self.rf_formula(cond, sc, None, True)
                if not leaves(body):
                    arms.append(R.conj(*(acc + ([f] if f is not None else []))))
                g = self.rf_formula(cond, sc, None, False)
                if g is not None:
                    acc = acc + [R.neg(g)]
            if st.else_ is None or not leaves(st.else_):
                arms.append(R.conj(*acc))
            if arms and len(arms) < len(st.branches) + 1:
                return R.disj(*arms)
        return None

    def rf_loop_facts(self, n, sc):
        """`for i in a..<b`: i is at least a and below b (at most b for `a..b`), when both ends are linear and the range counts up."""
        it = n.iter
        if it.__class__ is not RangeE or n.pat.__class__ is not PBind or it.lo is None or it.hi is None:
            return None
        lo, hi = self.rf_lin(it.lo, sc), self.rf_lin(it.hi, sc)
        if lo is None or hi is None:
            return None
        if it.lo.__class__ is IntLit and it.hi.__class__ is IntLit and it.lo.v > it.hi.v:
            return None                               # written backwards: it counts down
        i = R.atom(n.pat.name)
        return R.conj(R.compare(">=", i, lo), R.compare("<=" if it.incl else "<", i, hi))

    def rf_bind_fact(self, n, sc):
        """`m = len(xs) - 1` binds a name once to a linear expression: the name equals it."""
        t = n.targets
        if n.op != "=" or n.ann is not None or t.__class__ is not PBind or isinstance(n.targets, list):
            return None
        if not self.rf_stable(t.name):
            return None
        parts = []
        lin = self.rf_lin(n.value, sc)
        if lin is not None and t.name not in {a for a in lin[0] if a.__class__ is str}:
            parts.append(R.compare("==", R.atom(t.name), lin))
        size = self.rf_literal_len(n.value)
        if size is not None:
            parts.append(R.compare("==", R.atom(("len", t.name)), R.const(size)))   # `nums = Array[Int][5](...)`: len(nums) is 5
        src = n.value.e if n.value.__class__ is Move else n.value
        if src.__class__ is Name and src.name != t.name and self.rf_stable(src.name):
            parts.append(R.compare("==", R.atom(("len", t.name)), R.atom(("len", src.name))))   # `b = a` (or `b = move a`): the same value, so the same length
        if src.__class__ is Call:
            parts.extend(self.rf_bound_result_facts(src, t.name, sc))
            parts.extend(self.rf_tuple_ctor_facts(src, t.name, sc))
        if src.__class__ is IfE and src.else_ is not None:
            parts.extend(self.rf_if_len_facts(src, t.name, sc))      # `b = same(a)` with `-> Array[T][n]`: b has the length of the argument for n
        if self.rf_existential_call(n.value):
            # an existential size is new at each call: a size nobody else has, equal only to itself (Spec: existential sizes)
            self.rf_skolem_count = getattr(self, "rf_skolem_count", 0) + 1
            key = ("skolem", self.rf_skolem_count)
            self.rf_skolems = {**getattr(self, "rf_skolems", {}), t.name: key}
            parts.append(R.compare("==", R.atom(("len", t.name)), R.atom(key)))
            parts.extend(self.rf_result_where_facts(n.value, t.name, sc))
        return R.conj(*parts) if parts else None

    def rf_bound_result_facts(self, call, name, sc):
        """`b = f(a, c)` where f returns `Array[T][n + m]` and n, m are the sizes of parameters: len(b) is the sum of their arguments' lengths.
        A result that is a tuple with `Array` components gives each component's length the same way: `b.0` for the first."""
        lin = self.rf_call_len_form(call, sc)
        facts = [R.compare("==", R.atom(("len", name)), lin)] if lin is not None else []
        if call.fn.__class__ is Name and call.fn.name in self.fns and len(self.fns[call.fn.name]) == 1:
            fd = self.fns[call.fn.name][0]
            ret = fd.ret
            if ret.__class__ is TTuple:
                args = self.rf_call_args(call, fd)
                if args is not None:
                    for i, (_label, ft) in enumerate(ret.items):
                        decl = self.rf_declared_size(ft) if ft is not None else None
                        form = self.rf_size_form(decl, args, sc) if decl is not None else None
                        if form is not None:
                            facts.append(R.compare("==", R.atom(("len", f"{name}.{i}")), form))
        return facts

    def rf_tuple_ctor_facts(self, call, name, sc):
        """`b = Box(Array[Int][3](...))` for `tuple Box[n]` with a field `items Array[Int][n]`: len(b.items) is the size the constructor
        argument gives n, as a call's arguments give a result's size."""
        if call.fn.__class__ is not Name or call.fn.name not in self.tuples or call.fn.name in self.fns:
            return []
        d = self.tuples[call.fn.name]
        fields = [f for f in (getattr(d, "fields", None) or []) if getattr(f, "name", None) and getattr(f, "type", None) is not None]
        args = list(call.args or [])
        if len(fields) != len(args) or any(getattr(a, "label", None) is not None or getattr(a, "mod", None) is not None for a in args):
            return []
        facts = []
        for f, a in zip(fields, args):
            if f.type.__class__ is not TName or f.type.path != ["Array"]:
                continue
            decl = self.rf_declared_size(f.type)
            if decl is None:
                continue
            pseudo = _FieldAsParam(f.name, f.type)
            form = self.rf_size_form(decl, [(pseudo, a)], sc)
            if form is not None:
                facts.append(R.compare("==", R.atom(("len", f"{name}.{f.name}")), form))
        return facts

    def rf_call_args(self, call, fd):
        """(parameter, argument) pairs of a call with plain positional arguments, or None."""
        args = []
        for p, a in zip([p for p in fd.params or [] if p.name], call.args or []):
            if getattr(a, "label", None) is not None or getattr(a, "mod", None) is not None or a.expr is None:
                return None
            args.append((p, a))
        return args

    def rf_call_len_form(self, call, sc):
        """The length of `f(a, c)` as a linear form, when f's declared result size is a literal or a sum of its parameters' sizes."""
        if call.fn.__class__ is not Name or call.fn.name not in self.fns:
            return None
        fd = self.fns[call.fn.name][0]
        decl = self.rf_declared_size(fd.ret) if fd.ret is not None else None
        if decl is None:
            return None
        args = []
        for p, a in zip([p for p in fd.params or [] if p.name], call.args or []):
            if getattr(a, "label", None) is not None or getattr(a, "mod", None) is not None or a.expr is None:
                return None
            args.append((p, a))
        return self.rf_size_form(decl, args, sc)

    def rf_value_len_form(self, e, sc):
        """The length of a value as a linear form: a stable name's length, or a call's declared size; None if unknown."""
        if e.__class__ is Move:
            e = e.e
        if e.__class__ is Name:
            return R.atom(("len", e.name)) if self.rf_stable(e.name) else None
        if e.__class__ is Call:
            return self.rf_call_len_form(e, sc)
        return None

    def rf_if_len_facts(self, e, name, sc):
        """`b = if c then x else y` where every branch has the same length (proved): len(b) is that length."""
        tails = []
        for _cond, body in e.branches or []:
            tails.append(body)
        if e.else_ is not None:
            tails.append(e.else_)
        exprs = []
        for body in tails:
            t = body.stmts[-1] if body.__class__ is Block and body.stmts else body
            if t.__class__ is ExprStmt:
                t = t.e
            exprs.append(t)
        forms = [self.rf_value_len_form(x, sc) for x in exprs]
        if not forms or any(f is None for f in forms):
            return []
        for f in forms[1:]:
            if R.proves(list(self.ifacts), R.compare("==", forms[0], f)) != "yes":
                return []
        return [R.compare("==", R.atom(("len", name)), forms[0])]

    def rf_size_form(self, e, args, sc):
        """A declared size as a linear form over the arguments' lengths: a literal, a size parameter, or a sum of them."""
        if e.__class__ is IntLit and not e.suffix:
            return R.const(e.v)
        if e.__class__ is Name:
            for p, a in args:
                if self.one_dim_size_name(p) == e.name:
                    path = self.rf_path(a.expr, sc, None)
                    if path is not None:
                        return R.atom(("len", path))
                    lit = self.rf_literal_len(a.expr)         # `pick(Array[Int][3](...))`: the literal's length
                    if lit is not None:
                        return R.const(lit)
                    return self.rf_value_len_form(a.expr, sc)   # a nested call: its own declared size
            return None
        if e.__class__ is Binary and e.op == "+":
            l, r = self.rf_size_form(e.l, args, sc), self.rf_size_form(e.r, args, sc)
            return R.add(l, r) if l is not None and r is not None else None
        return None

    def rf_result_where_facts(self, call, name, sc):
        """The `ensures` of the callee, with its parameters and `result` read at this call: `k <= n` from `where k <= n` gives `small`'s length."""
        fd = self.fns.get(call.fn.name)[0]
        subst = {("len", "result"): R.atom(("len", name))}
        for p, a in zip([p for p in fd.params or [] if p.name], call.args or []):
            if getattr(a, "label", None) is not None or getattr(a, "mod", None) is not None or a.expr is None:
                return []
            lin = self.rf_lin(a.expr, sc)
            subst[("v", p.name)] = lin if lin is not None else self.rf_fresh()
            path = self.rf_path(a.expr, sc, None)
            subst[("len", p.name)] = R.atom(("len", path)) if path is not None else self.rf_fresh()
            size = self.one_dim_size_name(p)
            if size is not None and ("len", p.name) in subst:
                subst[("v", size)] = subst[("len", p.name)]
        out = []
        for kw, cond, _ln, _text in fd.contracts or []:
            if kw != "ensures":
                continue
            f = self.rf_formula(cond, None, subst, False)
            if f is not None:
                out.append(f)
        return out

    def rf_existential_call(self, e):
        """A call of a function whose result has an existential size, `Array[Int][?k]`."""
        if e.__class__ is not Call or e.fn.__class__ is not Name:
            return False
        cl = self.fns.get(e.fn.name) or []
        if len(cl) != 1 or cl[0].ret is None:
            return False
        return any((getattr(x, "path", None) or [""])[0].startswith("?") for g in (getattr(cl[0].ret, "groups", None) or []) for x in (g if isinstance(g, list) else [g]))

    def rf_skolem_of(self, lin):
        """The existential size a length stands for, when the length is a bound name's or a fresh size itself."""
        if lin is None:
            return None
        terms, k = lin
        if k != 0 or len(terms) != 1:
            return None
        (key, c), = terms.items()
        if c != 1 or not isinstance(key, tuple):
            return None
        if key[0] == "skolem":
            return key
        if key[0] == "len" and key[1] in getattr(self, "rf_skolems", {}):
            return self.rf_skolems[key[1]]
        return None

    def rf_declared_size(self, ret):
        """The size expression of a one-dimensional `Array[T][size]` result type, or None."""
        if ret.__class__ is not TName or ret.path != ["Array"] or not ret.groups or len(ret.groups) != 2:
            return None
        sizes = ret.groups[1] if isinstance(ret.groups[1], list) else [ret.groups[1]]
        if len(sizes) != 1:
            return None
        x = sizes[0]
        if x.__class__ is TName and len(x.path) == 1 and not x.groups:
            return Name(x.path[0], line=ret.line)
        if x.__class__ is TExpr:
            return x.expr
        return None

    def rf_size_of(self, e, sizes):
        """How many elements an array expression has, as a linear form, or None when it is not known. `sizes` maps each
        array parameter's name to its size's name: a parameter's elements are its declared size."""
        c = e.__class__
        if c is Name:
            s = sizes.get(e.name)
            return R.atom(s) if s is not None and self.rf_stable(e.name) else None
        if c is Binary and e.op == "+":
            a, b = self.rf_size_of(e.l, sizes), self.rf_size_of(e.r, sizes)
            return R.add(a, b) if a is not None and b is not None else None
        if c is Call:
            k = self.rf_literal_len(e)
            return R.const(k) if k is not None else None
        return None

    def rf_check_result_size(self, fd, tail, sc):
        """The value a function returns has the size its result type declares, when the solver can tell."""
        decl = self.rf_declared_size(fd.ret) if fd.ret is not None else None
        if decl is None or tail is None:
            return
        sizes = {}
        for p in fd.params or []:
            sz = self.one_dim_size_name(p) if p.name and p.mod != "ref" else None
            if sz is not None:
                sizes[p.name] = sz
        have = self.rf_size_of(tail, sizes)
        if have is None:
            return

        class SizeNames(dict):
            def get(self, key, default=None):
                return R.atom(key[1]) if key[0] == "v" else default

        want = self.rf_lin(decl, sc, SizeNames())
        if want is None:
            return
        r = R.proves(list(self.ifacts), R.compare("==", have, want))
        line = fd.line or self.cur_line
        if r == "no":
            self.err(line, f"`{fd.name}` returns an Array whose size can never be the size its result type declares")
        elif r == "unknown":
            self.rf_unknown(line, f"can't prove that `{fd.name}` returns the size its result type declares", "make the sizes match in the body, or give the function the facts it needs")

    def rf_literal_len(self, e):
        """The length of an array literal written with its size, `Array[Int][5](...)`, or without one, `Array(...)`; else None."""
        if e.__class__ is not Call or any(getattr(a, "mod", None) or getattr(a, "spread", None) or a.expr.__class__ is CompE for a in e.args or []):
            return None
        f = e.fn
        if f.__class__ is Name and f.name == "Array" and "Array" not in self.fns:
            return len(e.args or [])
        if f.__class__ is GenApp and f.base.__class__ is Name and f.base.name == "Array" and len(f.groups or []) == 2:
            sz = f.groups[1]
            x = sz[0] if isinstance(sz, list) and sz else sz
            if x.__class__ is TExpr and x.expr.__class__ is IntLit and not x.expr.suffix and x.expr.v == len(e.args or []):
                return x.expr.v
        return None

    # ------------------------------------------------------------ values entering a refined alias
    def e_ElemCheck(self, n, sc):
        """A value put into a `List[Alias]`: a constant that can never meet the alias is an error here; any other value is checked when
        the program runs (the interpreter's `ElemCheck`)."""
        r = self.ev(n.expr, sc)
        from .check_base import const_eval, NOCONST
        v = const_eval(n.expr, {**self.consts, **self.local_consts()})
        if v is not NOCONST and const_eval(n.cond, {"item": v}) is False:
            self.err(n.line, f"an element of a `{n.alias}` list must satisfy `{n.text}`, but the value given can never satisfy it")
        return r

    def e_Refine(self, n, sc):
        """`x Pos = v`: the parser put the alias's condition after the binding.  The condition has to follow from `v` and the facts here."""
        prev = getattr(self, "rf_prev_stmt", None)
        if prev is None or prev.__class__ is not Assign or prev.targets.__class__ is not PBind or prev.targets.name != n.name:
            return None, None
        expr = prev.value
        fact = self.rf_formula(n.cond, sc, None, True)
        if expr.__class__ is Call and expr.fn.__class__ is Name and sc.find(expr.fn.name) is None:
            cl = self.fns.get(expr.fn.name) or []
            rt = cl[0].ret if len(cl) == 1 else None
            if rt.__class__ is TName and rt.path == [n.alias]:
                if fact is not None:
                    self.rf_push(fact)                    # a function that returns the alias has already promised it
                return None, None
        lin = self.rf_lin(expr, sc)
        path = self.rf_path(expr, sc, None)
        subst = {("v", n.name): lin if lin is not None else self.rf_fresh(), ("path", n.name): path,
                 ("len", n.name): R.atom(("len", path)) if path is not None else self.rf_fresh()}
        goal = self.rf_formula(n.cond, None, subst, False)
        if goal is None:
            if fact is not None:
                self.rf_push(fact)                        # the run-time check passed, so from here on the name meets the condition
            return None, None                             # not linear integer arithmetic: left to the run-time check
        r = R.proves(list(self.ifacts), goal)
        line = n.line or self.cur_line
        if r == "yes" and fact is not None:
            self.rf_push(fact)                            # from here on the name is known to meet the condition
        if r == "no":
            self.err(line, f"`{n.name}` must satisfy `{n.text}`, but the value given can never satisfy it")
        elif r == "unknown":
            self.rf_unknown(line, f"can't prove `{n.text}` for `{n.name}`", "check it first (`if ... then`), or give the enclosing function the same `where`")
            if fact is not None:
                self.rf_push(fact)                        # a failing run-time check aborts, so after the binding the name meets the condition
        return None, None

    def rf_unknown(self, line, what, ways):
        """The solver could neither prove nor refute a condition.  By default it is checked when the program runs and a note says so;
        with `[contracts] prove = true` it is an error."""
        from .check import PROVE_ALL
        if PROVE_ALL[0]:
            self.err(line, f"{what}: {ways}")
        else:
            self.warn_unverified(line, f"{what}; it is checked when the program runs ({ways}, or set `[contracts] prove = true` to make this an error)")

    # ------------------------------------------------------------ results: an `ensures` on `result`, proved where the function exits
    def rf_begin_fn(self, fd):
        """At a function: the `ensures` conditions to prove at its exits, and which expressions are exits.  Returns what to restore."""
        saved = (getattr(self, "rf_goals", None), getattr(self, "rf_tail_ids", None), getattr(self, "rf_fd", None))
        goals = [(cond, text) for kw, cond, _ln, text in (fd.contracts or []) if kw == "ensures"] if fd.body is not None else []
        self.rf_goals, self.rf_fd = goals, fd
        self.rf_tail_ids = {id(te) for te in self.tails_all(fd.body)} if goals else set()
        return saved

    def rf_end_fn(self, saved):
        self.rf_goals, self.rf_tail_ids, self.rf_fd = saved

    def rf_is_exit(self, e):
        return bool(getattr(self, "rf_goals", None)) and id(e) in self.rf_tail_ids

    def rf_param_subst(self, fd, sc):
        subst = {}
        for p in fd.params or []:
            if not p.name or p.mod == "ref" or not self.rf_stable(p.name):
                continue
            if p.type is not None and self.rf_int_ty(self.ty_of_type(p.type)):
                subst[("v", p.name)] = R.atom(p.name)
            subst[("path", p.name)] = p.name
            subst[("len", p.name)] = R.atom(("len", p.name))
        return subst

    def rf_exit(self, e, sc):
        """The expression `e` is a value the function leaves with: prove each linear `ensures` for it from the facts held here."""
        fd = getattr(self, "rf_fd", None)
        if not getattr(self, "rf_goals", None) or e is None or fd is None or self.fn_ret is None or not self.rf_int_ty(self.fn_ret):
            return
        lin = self.rf_lin(e, sc)
        if lin is None:
            return
        subst = self.rf_param_subst(fd, sc)
        subst[("v", "result")] = lin
        subst[("path", "result")] = None
        subst[("len", "result")] = self.rf_fresh()
        line = getattr(e, "line", 0) or self.cur_line
        for cond, text in self.rf_goals:
            goal = self.rf_formula(cond, None, subst, False)
            if goal is None:
                continue                                   # not linear integer arithmetic: left to the run-time check
            r = R.proves(list(self.ifacts), goal)
            if r == "no":
                self.err(line, f"`{fd.name}` promises `{text}`, but the value returned here can never satisfy it")
            elif r == "unknown":
                self.rf_unproved(line, f"can't prove `{text}` for the result of `{fd.name}`",
                                 "test the value before returning it, or loosen the promise")

    # ------------------------------------------------------------ fields: an `invariant`, proved where a tuple is built
    def rf_check_construct(self, n, sc):
        f = n.fn
        if f.__class__ is not Name or sc.find(f.name) is not None or f.name in (self.fns or {}):
            return
        td = self.tuples.get(f.name)
        if td is None or not getattr(td, "invariants", None) or n.trailing is not None:
            return
        fields = [x for x in td.fields or []]
        args = list(n.args or [])
        if any(a.expr.__class__ in (PH, Slot) for a in args) or any(getattr(a, "mod", None) not in (None, "spread") for a in args):
            return
        # a rebuild `T(p*, x: 1)` takes every field it does not name from `p`, when `p` is the same tuple type
        base = [a.expr for a in args if getattr(a, "mod", None) == "spread"]
        base_path = None
        if len(base) == 1:
            bt = self.quick_ty(base[0], sc)
            if bt.__class__ is tuple and len(bt) >= 2 and bt[1] == td.name:
                base_path = self.rf_path(base[0], sc, None)
        supplied, k = {}, 0
        for a in args:
            if getattr(a, "mod", None) == "spread":
                continue
            if a.label is not None:
                supplied[a.label] = a.expr
            elif k < len(fields):
                supplied[fields[k].name] = a.expr
                k += 1
        subst = {}
        for fl in fields:
            if not fl.name:
                continue
            if fl.name in supplied:
                expr = supplied[fl.name]
                lin = self.rf_lin(expr, sc)
                path = self.rf_path(expr, sc, None)
            elif base:
                expr = None
                lin = R.atom(base_path + "." + fl.name) if base_path is not None else None
                path = base_path + "." + fl.name if base_path is not None else None
            else:
                expr = fl.default
                lin = self.rf_lin(expr, sc) if expr is not None else None
                path = self.rf_path(expr, sc, None) if expr is not None else None
            subst[("v", fl.name)] = lin if lin is not None else self.rf_fresh()
            subst[("path", fl.name)] = path
            subst[("len", fl.name)] = R.atom(("len", path)) if path is not None else self.rf_fresh()
        facts = list(self.ifacts)
        line = getattr(n, "line", 0) or self.cur_line
        for kw, cond, _ln, text in td.invariants:
            goal = self.rf_formula(cond, None, subst, False)
            if goal is None:
                continue
            r = R.proves(facts, goal)
            if r == "no":
                self.err(line, f"`{td.name}` needs `{text}`, but the values given here can never satisfy it")
            elif r == "unknown":
                self.rf_unproved(line, f"can't prove `{text}` for `{td.name}`", "check the values first, or loosen the invariant")

    def rf_unproved(self, line, what, ways):
        """A result or a field the solver could neither prove nor refute.  Unlike a call, this says nothing by default (the run-time
        check stays, and a note on most constructions would only be noise); with `[contracts] prove = true` it is an error."""
        from .check import PROVE_ALL
        if PROVE_ALL[0]:
            self.err(line, f"{what}: {ways}")

    # ------------------------------------------------------------ calls
    def rf_has_checks(self, fd):
        """A function whose calls are checked: a parameter with a `where`, or two parameters that share a size name."""
        if any(getattr(p, "where", None) is not None for p in fd.params or []):
            return True
        if any(self.rf_fixed_param_size(p) is not None for p in fd.params or []):
            return True
        names = [self.one_dim_size_name(p) for p in fd.params or []]
        names = [x for x in names if x is not None]
        return len(names) != len(set(names))

    def rf_callee(self, n, sc, extra):
        """(FnDecl, receiver expression or None, has a receiver) for a call whose callee declares refinements."""
        f = n.fn
        if f.__class__ is Name:
            if sc.find(f.name) is not None:
                return None
            cl = self.fns.get(f.name) or []
            if len(cl) == 1 and self.rf_has_checks(cl[0]):
                return cl[0], None, bool(extra)
            return None
        if f.__class__ is Field:
            m = None
            rt = self.base(self.quick_ty(f.obj, sc))
            if rt.__class__ is tuple and rt[0] in ("named", "app"):
                m = self.methods.get((rt[1], f.name))
            if m is None:
                cl = self.fns.get(f.name) or []
                m = cl[0] if len(cl) == 1 else None
            if m is not None and self.rf_has_checks(m):
                return m, f.obj, True
        return None

    def rf_fixed_param_size(self, p):
        """The literal size k of a parameter declared `Array[T][k]`, or None."""
        t = p.type
        if t.__class__ is not TName or t.path != ["Array"] or not t.groups or len(t.groups) != 2:
            return None
        sizes = t.groups[1] if isinstance(t.groups[1], list) else [t.groups[1]]
        if len(sizes) != 1 or sizes[0].__class__ is not TExpr or sizes[0].expr.__class__ is not IntLit:
            return None
        return sizes[0].expr.v

    def one_dim_size_name(self, p):
        """The size name `n` of a parameter declared `Array[T][n]`, or None."""
        t = p.type
        if t.__class__ is not TName or t.path != ["Array"] or not t.groups or len(t.groups) != 2:
            return None
        sizes = t.groups[1] if isinstance(t.groups[1], list) else [t.groups[1]]
        if len(sizes) != 1 or sizes[0].__class__ is not TName or len(sizes[0].path) != 1 or sizes[0].groups:
            return None
        return sizes[0].path[0]

    def rf_check_call(self, n, sc, extra):
        found = self.rf_callee(n, sc, extra)
        if found is None:
            return
        fd, recv, has_recv = found
        args = list(n.args or [])
        if any(getattr(a, "mod", None) == "spread" or a.expr.__class__ in (PH, Slot) for a in args) or n.trailing is not None:
            return
        params = [p for p in fd.params or []]
        if any(p.variadic for p in params):
            return
        supplied = {}
        k = 0
        if has_recv and params:
            supplied[params[0].name] = ("recv", recv)
            k = 1
        for a in args:
            if a.label is not None:
                supplied[a.label] = ("arg", a.expr)
            else:
                if k >= len(params):
                    return
                supplied[params[k].name] = ("arg", a.expr)
                k += 1
        subst = {}
        sized_forms = {}                                   # a size name -> [(parameter, its length)] for every parameter that has it
        for p in params:
            if not p.name:
                continue
            src = supplied.get(p.name)
            expr = None
            if src is not None:
                expr = src[1]
            elif p.default is not None:
                expr = p.default
            lin = self.rf_lin(expr, sc) if expr is not None else None
            subst[("v", p.name)] = lin if lin is not None else self.rf_fresh()
            path = self.rf_path(expr, sc, None) if expr is not None else None
            subst[("path", p.name)] = path
            ln = None
            if expr is not None:
                if expr.__class__ is Call and expr.fn.__class__ is Name and expr.fn.name == "List" and "List" not in self.fns \
                        and not any(getattr(x, "mod", None) or getattr(x, "spread", None) or x.expr.__class__ is CompE for x in expr.args or []):
                    ln = R.const(len(expr.args or []))
                elif path is not None:
                    ln = R.atom(("len", path))
                else:
                    lit = self.rf_literal_len(expr)            # `f(Array[Int][3](...))`: the literal's length
                    ln = R.const(lit) if lit is not None else self.rf_value_len_form(expr, sc)   # a nested call's declared size
            subst[("len", p.name)] = ln if ln is not None else self.rf_fresh()
            size = self.one_dim_size_name(p)
            if size is not None:
                st = self.quick_ty(expr, sc) if expr is not None else None
                if st.__class__ is tuple and st[0] == "app" and st[1] == "Array" and len(st) == 4 and isinstance(st[3], int):
                    subst[("v", size)] = R.const(st[3])     # the argument's type says its size
                elif ln is not None:
                    subst[("v", size)] = ln                # `n` in `Array[T][n]` is the length of the argument
                if ("v", size) in subst:
                    sized_forms.setdefault(size, []).append((p.name, subst[("v", size)]))
        facts = list(self.ifacts) + self.rf_call_result_facts([a.expr for a in args], sc)
        for size, forms in sized_forms.items():
            # parameters that share a size name must have arguments of that size: `pair(a, b)` with `Array[T][n]` twice
            for pname, form in forms[1:]:
                line = getattr(n, "line", 0) or self.cur_line
                sa, sb = self.rf_skolem_of(forms[0][1]), self.rf_skolem_of(form)
                if sa is not None and sb is not None and sa != sb:
                    self.err(line, f"`{fd.name}` needs `{forms[0][0]}` and `{pname}` to have the same size `{size}`, but they are sizes from two different calls, and each call gives a size of its own")
                    continue
                r = R.proves(facts, R.compare("==", forms[0][1], form))
                if r == "no":
                    self.err(line, f"`{fd.name}` needs `{forms[0][0]}` and `{pname}` to have the same size `{size}`, but here they can never be the same size")
                elif r == "unknown":
                    self.rf_unknown(line, f"can't prove that `{forms[0][0]}` and `{pname}` have the same size `{size}` for the call to `{fd.name}`",
                                    f"check the sizes first, or give this function the same `where`")
        for p in params:
            # a parameter declared `Array[T][k]` with a literal k takes an argument of exactly k elements, when the argument's size is known
            k = self.rf_fixed_param_size(p)
            src = supplied.get(p.name)
            if k is None or src is None or src[0] != "arg":
                continue
            line = getattr(n, "line", 0) or self.cur_line
            st = self.quick_ty(src[1], sc)
            if st.__class__ is tuple and st[0] == "app" and st[1] == "Array" and len(st) == 4 and isinstance(st[3], int):
                if st[3] != k:
                    self.err(line, f"`{fd.name}` needs `{p.name}` to be an Array of {k} elements, but this one has {st[3]}")
                continue
            path = self.rf_path(src[1], sc, None)
            lf = R.atom(("len", path)) if path is not None else self.rf_value_len_form(src[1], sc)
            if lf is None:
                lit = self.rf_literal_len(src[1])
                lf = R.const(lit) if lit is not None else None
            if lf is not None and R.proves(facts, R.compare("==", lf, R.const(k))) == "no":
                self.err(line, f"`{fd.name}` needs `{p.name}` to have {k} elements, but here it can never have that many")
        for p in params:
            w = getattr(p, "where", None)
            if w is None:
                continue
            goal = self.rf_formula(w, None, subst, False)
            if goal is None:
                continue                                   # not linear integer arithmetic: left to the run-time check
            r = R.proves(facts, goal)
            text = getattr(p, "wtext", None) or "the condition"
            line = getattr(n, "line", 0) or self.cur_line
            if r == "no":
                self.err(line, f"`{fd.name}` needs `{text}` for `{p.name}`, but here it can never be true")
            elif r == "unknown":
                self.rf_unknown(line, f"can't prove `{text}` for the call to `{fd.name}`",
                                f"check it first (`if ... then {fd.name}(...)`), or give this function the same `where`")
