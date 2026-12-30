"""Fields checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
import copy
import itertools
import os
import re
from .ast import *
from .pexpr import MUT_RE
from .values import UTAGS, BUILTIN_CONSTS
from . import tys
from . import rxtype, units
from .refinecheck import RefineMixin
from .check_base import (
    INTS,
    Sc,
    Var,
    tshow,
    tys,
)


class FieldsMixin:

    def e_Field(self, n, sc):
        o = n.obj
        if self.missing_export(o, n.name, sc, n.line):
            return None, None
        if o.__class__ is Name and sc.find(o.name) is None and n.name in BUILTIN_CONSTS.get(o.name, {}):
            return BUILTIN_CONSTS[o.name][n.name][0], None       # `Int.MAX`, `Double.INF`: a constant of its type's namespace
        if o.__class__ is Name and sc.find(o.name) is None and f"{o.name}.{n.name}" in self.pkg_calls:
            return self.fn_value_type(f"{o.name}.{n.name}"), None       # `map(stats.mean)`: a package function used as a value
        if o.__class__ is Name and o.name in self.enums and sc.find(o.name) is None and o.name not in self.fns \
                and o.name not in self.tuples and o.name not in self.aliases:
            ed = self.enums[o.name]
            if not any(c.name == n.name for c in ed.cases) and not self.has_member(ed.name, n.name) \
                    and n.name not in self.fns and n.name not in ("values", "value_of", "from_index"):
                self.err(n.line, f"`{ed.name}` has no case `{n.name}`; its cases are " + ", ".join(f"`{c.name}`" for c in ed.cases))
            cs0 = next((c for c in ed.cases if c.name == n.name), None)
            if cs0 is not None and not (cs0.fields or []) and not getattr(ed, "fields", None) and id(n) not in self.callee_fields:
                ct = self.nullary_case_type(ed, n.name)
                if ct is not None:
                    return ct, None              # `Color.Red` is a Color; `Overflow.Checked` is the result type it states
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
        if t.__class__ is tuple and t[0] == "appv" and t[1] in self.tp_decl and n.name.__class__ is str and id(n) not in self.callee_fields:
            self.check_tparam_name(n.line, t[1], n.name)       # `x.m` where x is `M[Int]` and M is a type parameter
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
        expect_ft = self.lam_expect if self.lam_expect is not None else self.lam_hint.get(id(n))
        if getattr(n, "recv", None) is not None or (expect_ft is not None and expect_ft in getattr(self, "recv_fn_types", ())):
            # a receiver lambda (`T.() -> R`, written or expected): its receiver is `self`, and its fields are bare names in the body
            saved = (getattr(self, "method_has_self", False), getattr(self, "recv_tuple", None))
            rt = n.recv.path[-1] if getattr(n, "recv", None) is not None and n.recv.__class__ is TName and n.recv.path else None
            self.method_has_self, self.recv_tuple = True, rt
            try:
                return self._e_lambda(n, sc)
            finally:
                self.method_has_self, self.recv_tuple = saved
        return self._e_lambda(n, sc)

    def ph_call_hint(self, n):
        """A placeholder lambda `fn(x) = f(_, 10)` takes each `_` parameter's type from the declared type of the parameter it fills in `f`."""
        body = n.body
        if body.__class__ is Block and len(body.stmts or []) == 1 and body.stmts[0].__class__ is ExprStmt:
            body = body.stmts[0].e
        elif body.__class__ is ExprStmt:
            body = body.e
        if body.__class__ is not Call or body.fn.__class__ is not Name:
            return None
        fds = self.fns.get(body.fn.name, ())
        if len(fds) != 1 or fds[0].tparams or len(fds[0].params or []) != len(body.args or []):
            return None
        types = {}
        for j, a in enumerate(body.args):
            e = getattr(a, "expr", None)
            fp = fds[0].params[j]
            if e.__class__ is PH and not a.label and a.mod is None and fp.type is not None:
                ft = self.base_free(self.ty_of_type(fp.type))
                if ft is not None:
                    types[getattr(e, "idx", None) or 1] = ft
        if not types:
            return None
        return [types.get(i + 1) for i in range(len(n.params or []))]

    def _e_lambda(self, n, sc):
        inner = Sc(sc, open_=not n.params)
        inner.fnb = True
        expect, self.lam_expect = self.lam_expect, None
        if expect is None:
            expect = self.lam_hint.pop(id(n), None)
        if expect and expect[0] == "fn" and n.params and self.arity_clash(expect, len(n.params)):
            self.err(n.line, f"this function takes {len(n.params)} parameter{'s' if len(n.params) != 1 else ''}, but it is used where one with {len(expect[1])} is expected")
        eps = expect[1] if expect and len(expect[1]) == len(n.params or []) else ()
        hint = self.ph_call_hint(n) if not eps else None
        ptypes = []
        for i, p in enumerate(n.params or []):
            pty = self.ty_of_type(p.type) if p.type is not None else (self.base_free(eps[i]) if eps else (hint[i] if hint else None))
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
                if ft.__class__ is tuple and ft[0] == "fn":
                    self.check_update_closure(ln, ft, sc)
            elif union_heads is not None and ln.expr is not None:
                h = vt[1] if vt.__class__ is tuple and vt[0] in ("named", "app") and isinstance(vt[1], str) else vt if isinstance(vt, str) else None
                if h is not None and str(h).split(".")[-1] not in union_heads and not any(x in union_heads for x in ("Int", "Float") if h in ("Int", "Float", "Decimal")) \
                        and not (vt.__class__ is tuple and vt[0] == "bounded"):
                    self.err(ln.line, f"`{ln.name}` of `{td.name}` holds one of {', '.join('`' + x + '`' for x in sorted(union_heads))}, not a `{tshow(vt)}`")

    def uses_field_cur(self, x):
        """Whether an expression reads `&` (the field's current value) anywhere inside it."""
        if isinstance(x, (list, tuple)):
            return any(self.uses_field_cur(y) for y in x)
        if hasattr(x, "_fields"):
            if x.__class__.__name__ == "UpdCur":
                return True
            return any(self.uses_field_cur(getattr(x, f)) for f in x._fields)
        return False

    def check_update_closure(self, ln, slot, sc):
        """A closure written on an update line into a function-typed field: the same rule as a constructor argument. `&` inside the
        closure is the old field value, so it is a capture too."""
        from .values import GC
        if GC[0]:
            return                                        # moxie/gc: a closure is a heap object, so it can be stored anywhere
        layout = slot[3] if len(slot) > 3 else None
        if ln.expr.__class__ is Lambda:
            if layout is None and self.uses_field_cur(ln.expr.body):
                self.err(ln.line, f"closure captures the field's old value `&`, and only plain functions can be stored here (a tuple field, collection element, Dict value, or channel element of a function type); "
                                  f"to store closures that capture values, write the type with a layout, `(...) -> ... with (Int)`")
                return
            self.check_stored_closure(ln.expr, sc, ln.line, slot)
        elif ln.expr.__class__ is Name and layout is None:
            v = sc.find(ln.expr.name)
            caps = getattr(v, "caps", None)
            if caps:                                      # a variable bound to a closure that captures
                self.err(ln.line, f"closure captures `{caps[0]}`, and only plain functions can be stored here (a tuple field, collection element, Dict value, or channel element of a function type); "
                                  f"to store closures that capture values, write the type with a layout, `(...) -> ... with (Int)`")

    def e_UpdCur(self, n, sc):
        return getattr(self, "upd_cur", None), None

    def e_UpdLine(self, n, sc):
        self.ev(n.expr, sc)
        self.ev(n.nested, sc)
        return None, None

    def e_SqlE(self, n, sc):
        self.ev(n.conn, sc)
        n.param_types = []
        from .sqlpipe import resolve_node
        schema0 = getattr(self, "sql_schema", None)
        if resolve_node(n, schema0 if isinstance(schema0, dict) else None):
            return None, None          # the pipe error is reported by sql_diags
        for p in n.parts or []:
            if isinstance(p, tuple):
                t, _ = self.ev(p[1], sc)
                n.param_types.append(t)
        schema = getattr(self, "sql_schema", None)
        if schema is None:
            return None, None
        from .sqltypes import analyze, block_type
        text = "".join(p if isinstance(p, str) else " ? " for p in n.parts or [])
        _, shape = analyze(text, schema, n.param_types)
        n.row_shape = shape
        return block_type(text, shape), None

    # blocks and statements
    def diverges(self, stmts):
        if not stmts:
            return False
        last = stmts[-1]
        if last.__class__ is ExprStmt:
            last = last.e
        return last.__class__ in (Return, Break, Continue, TodoE)
