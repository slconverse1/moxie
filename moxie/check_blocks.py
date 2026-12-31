"""Blocks checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    Diag,
    Var,
    RES_MAKERS,
    RES_TYPES,
    SESS,
    Sc,
    tshow,
    tys,
)


class BlocksMixin:

    def e_Block(self, n, sc, new_scope=True):
        if not SESS["on"]:
            return self._e_Block0(n, sc, new_scope)
        start = len(SESS["vars"])
        r = self._e_Block0(n, sc, new_scope)
        self.check_endpoints_in(start, n.line)
        return r

    def exits_here(self, st):
        """A statement that leaves its block at once: `return`, `break` or `continue`, as a line of its own."""
        e = st.e if st.__class__ is ExprStmt else st
        return e.__class__ in (Return, Break, Continue)

    def _e_Block0(self, n, sc, new_scope=True):
        inner = Sc(sc) if new_scope else sc
        if new_scope and getattr(n, "label", None) is not None:
            inner.label = n.label                        # `t: if`: this branch's scope is labeled `t`
        if new_scope and sc is not None and sc.fnb and sc.label is not None:
            sc.body = inner                              # `t: fn`: the function's body block is where its locals live
        if new_scope and id(n) in self.loop_bodies:
            inner.loopbody = True
            inner.label = self.loop_labels.get(id(n))
        stmts = n.stmts or []
        saved = self.exit_ctx
        self.exit_ctx = saved or self.diverges(stmts)
        last = (None, None)
        saved_paths = self.narrow_paths
        narrowed = False
        in_loop = id(n) in self.loop_bodies
        rf_mark = len(self.ifacts)
        lost = {}
        dead, dead_warned = False, False
        for k, st in enumerate(stmts):
            if k > 0 and not dead and self.exits_here(stmts[k - 1]):
                dead = True                              # the statements after a `return`, `break` or `continue` in this block never run
            if dead and not dead_warned:
                self.diags.append(Diag(getattr(st, "line", 0) or n.line, "this line can never run: it follows a `return`, `break` or `continue` in the same block", "warning"))
                dead_warned = True
            if lost:
                from .tally import names_in
                used = set(names_in(st))
                for nm in [x for x in lost if x in used]:
                    self.err(getattr(st, "line", 0) or n.line, f"`{nm}` is changed inside the loop (line {lost[nm]}) only for the loop's own condition, so here it still has "
                                                              f"its old value: write `in {nm}` on the loop's first line to start this loop's copy from the outer one, or give it back with `else {nm}`")
                    del lost[nm]
                if st.__class__ is Assign and st.targets.__class__ is PBind:
                    lost.pop(st.targets.name, None)
            self.last_loop_lost = {}
            if k == len(stmts) - 1 and st.__class__ is ExprStmt and st.e.__class__ is Name and new_scope:
                self.tail_ctx.setdefault(id(st.e), (inner, {}))          # a tail that is a name is looked up where the block bound it
            if k == len(stmts) - 1 and st.__class__ is ExprStmt and self.rf_is_exit(st.e):
                self.rf_exit(st.e, inner)
            if st.__class__ is FnDecl and st.body is not None and getattr(self, "cur_fn", None) is not None and st.name not in inner.vars:
                pts = [self.ty_of_type(q.type) if q.type is not None and not st.tparams else None for q in st.params or []]
                rty = self.ty_of_type(st.ret) if st.ret is not None and not st.tparams else None
                fty = ("fn", tuple(pts), rty) if pts and all(t in self.SCAL for t in pts) and (rty is None or rty in self.SCAL) else None
                inner.vars[st.name] = Var(fty, False, self.loop_depth)       # a named function inside a function is a local: its name is in scope from its line on, and in its own body; its scalar parameters are checked at each call
            last = self.ev(st, inner)
            if dead:
                last = (None, None)                      # a value that never runs: it has no type to check against the block's result
            if self.last_loop_lost:
                lost = {**lost, **self.last_loop_lost}
            self.last_loop_lost = {}
            self.rf_push(self.rf_fall(st, inner))
            if st.__class__ is Assign:
                self.rf_push(self.rf_bind_fact(st, inner))
                if st.op == "=" and st.targets.__class__ is PBind and not isinstance(st.targets, list):
                    bv = inner.find(st.targets.name)
                    for f in self.rf_tuple_facts(st.targets.name, bv.ty if bv is not None else None):
                        self.rf_push(f)
            if st.__class__ is ExprStmt and (k < len(stmts) - 1 or in_loop) and last[0].__class__ is tuple and last[0][0] == "app" \
                    and last[0][1] == "Result" and st.e.__class__ in (Call, Pipe, RunE):
                self.diags.append(Diag(getattr(st, "line", 0) or n.line, "this `Result` is dropped, so an `Err` would go unnoticed: "
                                       "use `?` to pass it on, `when` or `else` to handle it, or write `\\ call()` to drop it on purpose", "warning"))
            ff = self.fallthrough_facts(st, inner)
            if ff:
                _sc, paths = self.apply_facts(inner, ff, same_scope=True)
                if paths:
                    self.narrow_paths = {**self.narrow_paths, **paths}
                narrowed = True
        if narrowed:
            for te in self.tails(n):
                self.tail_ctx.setdefault(id(te), (inner, dict(self.narrow_paths)))
        elif self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn" and len(self.fn_ret) > 3:
            for te in self.tails(n):             # a returned closure variable is looked up where it was bound
                self.tail_ctx.setdefault(id(te), (inner, dict(self.narrow_paths)))
        elif self.fn_ret is not None and new_scope and any(st.__class__ is Assign for st in stmts):
            for te in self.tails(n):             # a result that is a local of this block is looked up in the block's scope
                self.tail_ctx.setdefault(id(te), (inner, dict(self.narrow_paths)))
        self.narrow_paths = saved_paths
        del self.ifacts[rf_mark:]
        self.exit_ctx = saved
        if stmts and stmts[-1].__class__ is not ExprStmt:
            return None, None
        return last

    def e_UsingDecl(self, n, sc):
        t, c = self.ev(n.expr, sc)
        if sc.usings is None:
            sc.usings = {}
        sc.usings[n.name] = t
        return None, None

    def check_using_args(self, fd, n, args):
        """A call that writes `using` for a parameter: some enclosing scope must hold a value of its type, and the nearest scope that does
        must hold exactly one."""
        ups = [p for p in fd.params or [] if p.mod == "using" and p.name]
        marks = [a for a in args if getattr(a, "mod", None) == "using" and getattr(a, "expr", 1) is None]
        if not ups or not marks:
            return
        named = {a.label for a in marks if a.label}
        free = [p for p in ups if p.name not in named]
        for a in marks:
            p = next((q for q in ups if q.name == a.label), None) if a.label else (free.pop(0) if free else None)
            if p is not None:
                self.check_using_param(p, getattr(self, "cur_sc", None), n.line)

    def check_using_param(self, p, sc, line):
        pt = self.ty_of_type(p.type) if p.type is not None else None
        if pt is None and p.type.__class__ is TName and len(p.type.path) == 1 and not p.type.groups and p.type.path[0] in self.ifaces:
            return self.check_using_iface(p, p.type.path[0], sc, line)
        if pt is None or tys.is_wild(pt):
            return
        seen = set()
        s = sc
        while s is not None:
            if s.usings:
                seen.update(s.usings)
                exact = [k for k, t in s.usings.items() if t == pt]
                if len(exact) > 1:
                    self.err(line, f"ambiguous `using` for parameter `{p.name}`: {', '.join(exact)} are in the same scope; keep one, or pass the value yourself")
                    return
                if any(t is None or tys.compatible(pt, t) for t in s.usings.values()):
                    return
            s = s.parent
        if self.top_using_names - seen:
            return                  # a top-level `using` declared later in the file may be the one
        self.err(line, f"no `using` value of type `{tshow(pt)}` in scope for parameter `{p.name}`: declare `using x = ...` in an enclosing scope, or pass one")

    def check_using_iface(self, p, iname, sc, line):
        """A `using` parameter of an interface type: some `using` value in an enclosing scope must implement it. Where the
        checker cannot tell whether a value implements the interface, it says nothing."""
        verdicts, seen = [], set()
        s = sc
        while s is not None:
            if s.usings:
                seen.update(s.usings)
                verdicts += [self.implements(t, iname) for t in s.usings.values()]
            s = s.parent
        if self.top_using_names - seen:
            return                  # a top-level `using` declared later in the file may be the one
        if any(v is None or v for v in verdicts):
            return
        self.err(line, f"no `using` value implementing `{iname}` in scope for parameter `{p.name}`: declare `using x = ...` in an enclosing scope, or pass one")

    def e_ExprStmt(self, n, sc):
        return self.ev(n.e, sc)

    def e_TrailIf(self, n, sc):
        self.ev(n.cond, sc)
        self.ev(n.stmt, sc)
        return None, None

    def e_Return(self, n, sc):
        if n.e.__class__ is Lambda and self.fn_ret.__class__ is tuple and self.fn_ret[0] == "fn":
            self.lam_hint[id(n.e)] = self.fn_ret             # `return (x) -> ...`: the closure takes its types from the result
        t, c = self.ev(n.e, sc)
        if n.e is not None:
            self.rf_exit(n.e, sc)
        if n.e is not None and getattr(self, "cur_fn", None) is not None and n.e.__class__ is not Name:
            self.tag_value(n.e, self.cur_fn.ret, t)
        if n.e is not None:
            self.settle_mixed(n.e, self.fn_ret)
        if self.fn_ret is not None and n.e is not None:
            self.compat(self.fn_ret, t, c, n.line)
        return None, None

    def e_Break(self, n, sc):
        if self.loop_depth == 0 and not getattr(n, "daemon", None) and n.label is None:
            self.err(n.line, "`break` is only for use inside a loop")
        bt = self.ev(n.e, sc)[0]
        if n.e is not None and n.label is None and self.break_tys and bt is not None:
            self.break_tys[-1].append(bt)
        self.check_label(n)
        return None, None

    def e_Continue(self, n, sc):
        if self.loop_depth == 0 and n.label is None:
            self.err(n.line, "`continue` is only for use inside a loop")
        self.check_label(n)
        return None, None

    def check_label(self, n):
        if n.label is not None and n.label not in self.labels:
            self.err(n.line, f"no loop labeled `#{n.label}`")

    def handle_ret(self, t):
        """The handle type named by `t` (H or Result[H, E]), or None."""
        if t.__class__ is not TName or not t.path:
            return None
        if t.path[-1] in self.handle_types:
            return t.path[-1]
        if t.path[-1] == "Result" and t.groups and t.groups[0]:
            g = t.groups[0][0]
            if g.__class__ is TName and g.path and g.path[-1] in self.handle_types:
                return g.path[-1]
        return None

    def holds_resource(self, t):
        """A value whose static type is a generic tuple instantiated with a resource (`Box[ChanW[Int]]`) is itself a resource."""
        if t.__class__ is not tuple or len(t) != 3 or t[0] != "app" or t[1] not in self.tuples:
            return False

        def res(x):
            if isinstance(x, str):
                return x in RES_TYPES or x in self.handle_types or x in self.res_tuples
            if x.__class__ is tuple and len(x) == 3 and x[0] == "app":
                return x[1] in RES_TYPES or x[1] in self.handle_types or (x[1] in self.tuples and any(res(y) for y in x[2]))
            if x.__class__ is tuple and len(x) == 2 and x[0] == "named":
                return x[1] in self.res_tuples
            return False
        return any(res(a) for a in t[2])

    def is_resource_expr(self, e):
        wrapped = False
        while e.__class__ in (Q, Move):
            wrapped = wrapped or e.__class__ is Q
            e = e.e
        if e.__class__ is Call:
            f = e.fn
            if f.__class__ is GenApp:
                f = f.base
            if f.__class__ is Name and (f.name in RES_MAKERS or f.name in self.handle_makers or f.name in self.res_tuples):
                return True
            if f.__class__ is Name and f.name in self.fns and len(self.fns[f.name]) == 1:
                r = self.fns[f.name][0].ret            # a function whose result is a resource
                if self.is_res_type(r):
                    return True
                if (wrapped and r.__class__ is TName and r.path and r.path[-1] == "Result"
                        and r.groups and r.groups[0] and self.is_res_type(r.groups[0][0])):
                    return True
            if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name == "Connection":
                return True
        return False

    def literal_count(self, head, v):
        """How many elements the literal `v` of the collection `head` has, or None when that is not known from the text."""
        if head == "Array" and v.__class__ is TupleE:
            if any(sp for _l, _e, sp in v.items):
                return None
            return len(v.items)
        if v.__class__ is not Call or v.fn.__class__ is not Name or v.fn.name != head or v.trailing is not None or head in self.tuples:
            return None
        if any(getattr(a, "mod", None) or getattr(a, "spread", None) or a.expr.__class__ is CompE for a in v.args):
            return None
        if head == "Dict":
            keys = [a.label for a in v.args]
            return None if any(k is None for k in keys) else len(set(keys))
        if head == "Set":
            lits = [(a.expr.__class__.__name__, getattr(a.expr, "v", None)) for a in v.args if a.expr.__class__ in (IntLit, StrLit)]
            return len(v.args) - (len(lits) - len(set(lits)))
        return len(v.args)

    def check_zero_capacity(self, n, ann):
        """An Array of capacity 0 holds nothing, so it is an error: a declared size of 0 (in either mode), and, when GC is off, an
        unsized `Array()` with no elements, whose capacity would be 0 (GC-off arrays need a size of 1 or more or a literal that has one)."""
        from .values import GC
        a = n.ann
        if a.__class__ is not TName or a.path != ["Array"] or "Array" in self.tuples or "Array" in self.fns:
            return
        v = n.value
        empty = v.__class__ is Call and v.fn.__class__ is Name and v.fn.name == "Array" and not v.args
        if len(a.groups or []) == 2:
            g = a.groups[1]
            g = g[0] if isinstance(g, list) and g else g
            size = self.const_int(g.expr) if g.__class__ is TExpr else None
            gname = g.expr.name if g.__class__ is TExpr and g.expr.__class__ is Name else (g.path[0] if g.__class__ is TName and len(g.path) == 1 and not g.groups else None)
            if size is None and gname is not None and isinstance(self.const_of(gname), int):
                size = self.const_of(gname)
            if size == 0:
                self.err(n.line, "an Array of size 0 holds nothing, so it is not allowed: write a size of 1 or more")
        elif len(a.groups or []) == 1 and empty and not GC[0]:
            self.err(n.line, "an empty `Array()` has capacity 0, which a GC-off Array may not have: write a size of 1 or more with `fill(value)`, "
                     "or bind a literal with at least one element")

    def check_literal_capacity(self, n, ann):
        """`a: Set[Int][8] = Set(1, 2)` says 8 on the left and 2 on the right; the size written on a declaration must be the literal's.
        Room is written on the constructor (`Set[Int][8](1, 2)`), and a value with no known count (a comprehension) takes the declared size."""
        from .values import GC
        a = n.ann
        if (GC[0] and a.__class__ is TName and a.path[-1] != "Array") or a.__class__ is not TName or a.path[-1] not in ("Set", "List", "Dict", "Array") or len(a.groups or []) < 2 or a.path[-1] in self.tuples:
            return
        g = a.groups[1]
        g = g[0] if isinstance(g, list) and g else g
        size = self.const_int(g.expr) if g.__class__ is TExpr else None
        gname = g.expr.name if g.__class__ is TExpr and g.expr.__class__ is Name else (g.path[0] if g.__class__ is TName and len(g.path) == 1 and not g.groups else None)
        if size is None and gname is not None and isinstance(self.const_of(gname), int):
            size = self.const_of(gname)               # `[N]` with a local or top-level constant N
        head = a.path[-1]
        k = self.literal_count(head, n.value) if size is not None else None
        if head == "Array" and size not in (None, 0) and n.value.__class__ is Call and n.value.fn.__class__ is Name \
                and n.value.fn.name == "Array" and not n.value.args and "Array" not in self.fns:
            self.err(n.line, f"an empty `Array()` has no elements, so it does not fill the declared size {size}: write `fill(value)` for "
                     f"the size and the value, as in `x Array[T][{size}] = fill(value)`")
            return
        if head == "Array" and n.value.__class__ is not TupleE:
            return                                  # an `Array(...)` call is checked as a type below
        if k is not None and k != 0 and k != size:        # an empty literal takes the declared size
            what = f"the declared size {size} does not match the {k} element{'' if k == 1 else 's'} of this {head} literal; "
            if head == "Array":
                self.err(n.line, what + f"an Array has exactly the elements it is written with, so write {k} or leave the size out")
            else:
                args = ", ".join("..." if x is None else tshow(x) for x in ann[2]) if ann.__class__ is tuple and ann[0] == "app" else "..."
                self.err(n.line, what + f"write the size you mean on the constructor to give it room (`{head}[{args}][{size}](...)`), "
                         f"or write {k}, or leave the size out")

    def check_marr(self, n):
        """`g: Array[Int][2, 3] = (1, 2 ; 3, 4)`: the literal's shape must be the declared one, and its rows equally long."""
        a, v = n.ann, n.value
        if a.__class__ is not TName or a.path != ["Array"] or len(a.groups or []) != 2:
            return
        dims = []
        for g in a.groups[1]:
            d = self.const_int(g.expr) if g.__class__ is TExpr else None
            if not isinstance(d, int):
                return
            dims.append(d)
        flat = None                                     # one row of cells, with no `;`, has the shape of a 1-d array
        if v.__class__ is TupleE:
            flat = len(v.items)
        elif v.__class__ is Call and v.fn.__class__ is Name and v.fn.name == "Array" and "Array" not in self.fns:
            flat = len(v.args)
        if flat is not None and len(dims) >= 2:
            fmt = lambda xs: "[" + ", ".join(str(x) for x in xs) + "]"
            self.err(n.line, f"the declared shape {fmt(dims)} does not match this literal, whose shape is {fmt([flat])}")
            return
        if v.__class__ is not MArr:
            return
        cols = {len(cells) for cells, _lv in v.rows}
        if len(cols) != 1:
            self.err(n.line, "the rows of this Array literal have different lengths (" + ", ".join(str(c) for c in sorted(cols)) + " cells)")
            return
        per_layer, cnt = [], 0
        for _cells, level in v.rows:
            cnt += 1
            if level >= 2:
                per_layer.append(cnt)
                cnt = 0
        if cnt:
            per_layer.append(cnt)
        shape = ([len(per_layer)] if len(per_layer) > 1 else []) + [per_layer[0], cols.pop()]
        if shape != dims:
            fmt = lambda xs: "[" + ", ".join(str(x) for x in xs) + "]"
            self.err(n.line, f"the declared shape {fmt(dims)} does not match this literal, whose shape is {fmt(shape)}")

    def unstable_names(self, counts=True):
        """Names, in the current function (or the top level), that might not keep one length: bound more than once, passed as a `ref`
        argument, the receiver of a `ref` method, or changed with `+=` and the like.  Cached per function."""
        root = getattr(self, "cur_fn", None) or self.top_prog
        cache = self.__dict__.setdefault("_unstable", {})
        r = cache.get((id(root), counts))
        if r is None:
            r, seen = set(), {}
            if root.__class__ is FnDecl:
                r |= {p.name for p in root.params or [] if p.mod == "ref" and p.name}
            ref_methods = {m.name for m in self.methods.values() if "ref_self" in (getattr(m, "flags", None) or ())}

            def walk(x):
                if isinstance(x, (list, tuple)):
                    for y in x:
                        walk(y)
                    return
                if not hasattr(x, "_fields"):
                    return
                k = x.__class__
                if k is PBind:
                    seen[x.name] = seen.get(x.name, 0) + 1
                elif k is Arg and x.mod in ("ref", "move") and x.expr.__class__ is Name:
                    r.add(x.expr.name)
                elif k is Assign and x.op != "=":
                    for t in (x.targets if isinstance(x.targets, list) else [x.targets]):
                        if t.__class__ is PBind:
                            r.add(t.name)
                elif k is Call and x.fn.__class__ is Field and x.fn.name in ref_methods and x.fn.obj.__class__ is Name:
                    r.add(x.fn.obj.name)
                for f in x._fields:
                    walk(getattr(x, f))
            walk(root)
            if counts:
                r |= {nm for nm, cnt in seen.items() if cnt > 1}
            cache[(id(root), counts)] = r
        return r

    def array_size(self, n):
        """The element count of the Array that the binding `n` creates, when the text gives it: `Array(1, 2, 3)` or `a: Array[T][3] = ...`."""
        a = n.ann
        if a.__class__ is TName and a.path == ["Array"] and "Array" not in self.tuples and len(a.groups or []) == 2:
            g = a.groups[1]
            g = g[0] if isinstance(g, list) and g else g
            sz = self.const_int(g.expr) if g.__class__ is TExpr else None
            return sz if isinstance(sz, int) else None
        if a is None and n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name == "List" \
                and "List" not in self.tuples and "List" not in self.fns and n.targets.__class__ is PBind \
                and n.targets.name not in self.unstable_names():
            return self.literal_count("List", n.value)        # a `List` bound once, never changed through `ref`: its length is the text's
        unsized = a.__class__ is TName and a.path == ["Array"] and "Array" not in self.tuples and len(a.groups or []) == 1
        if (a is None or unsized) and n.value.__class__ is Call and n.value.fn.__class__ is Name and n.value.fn.name == "Array" \
                and "Array" not in self.tuples and "Array" not in self.fns:
            return self.literal_count("Array", n.value)
        if unsized and n.value.__class__ is TupleE and n.value.items and all(i[0] is None and not i[2] for i in n.value.items):
            return len(n.value.items)          # `x: Array[Int] = (1, 2, 3)`: the value gives the size
        return None

    def warn_shadow(self, nm, sc, n):
        """Binding a name in a deeper block hides the outer one until the block ends, a warning (Spec section 1).  When the line also
        reads the outer name (`total = total + x`, `total += x`), it is an error: one name would mean the old value on the right and
        a new variable on the left."""
        s, d = sc, 0
        while s is not None:
            if nm in s.vars:
                if d > 0 and not (d == 1 and s.fnb) and not nm.startswith("_"):      # a function's parameters share its body block
                    from .tally import names_in
                    if n.op != "=" or nm in names_in(n.value):
                        form = f"{nm} {n.op} ..." if n.op != "=" else f"{nm} = ... {nm} ..."
                        self.err(n.line, f"`{form}` needs a `{nm}` to start from: write `in {nm}` on the first line of this block to start from the outer `{nm}`, "
                                         f"or `{nm} = ...` to declare a new one")
                    # a plain `=` that hides an outer name is a shadow, allowed without a warning; `in` starts from the outer value
                return
            if s.fnb:
                if n.op != "=":
                    g = s.parent
                    while g is not None and nm not in g.vars:
                        g = g.parent
                    if g is not None and g.parent is None:      # a module-level name: bound once, so `+=` needs a local first
                        self.err(n.line, f"`{nm} {n.op} ...` changes the module-level `{nm}`, which is bound once: "
                                         f"write `in {nm}` on the first line of this block to start a local from it")
                return
            s, d = s.parent, d + 1

    def warn_place_shadow(self, tgt, sc, n):
        """`a(i) = v` or `p.x = v` in a nested block, where `a` or `p` belongs to an outer block: the write changes a copy that is
        gone when the block ends, so the outer value never changes.  The same mistake as `total += x` (see `warn_shadow`), and just
        as silent, so it is an error with the same remedy."""
        root = tgt.expr
        while root.__class__ in (Field, Call) and (root.__class__ is Field or root.fn.__class__ in (Field, Name, Call)):
            root = root.obj if root.__class__ is Field else root.fn
        if root.__class__ is not Name or root.name.startswith("_"):
            return
        nm, s, d = root.name, sc, 0
        while s is not None:
            if nm in s.vars:
                if d > 0 and not (d == 1 and s.fnb):
                    self.err(n.line, f"`{nm}` is changed here, but this block works on its own copy of the outer `{nm}`, which is gone when the block ends, "
                                     f"so the outer one never changes: write `{nm}@1` for the outer one, or do the work in a `mutable` block with `in {nm}`")
                return
            if s.fnb:
                return
            s, d = s.parent, d + 1
