"""Match checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    INTS,
    SCALARS_FOR_PAT,
    tshow,
)


SCALAR_MEMBERS = ("Int", "String", "Bool", "Float", "Double", "Char", "Decimal")


class MatchMixin:

    def warn_unreachable_arms(self, n):
        """An arm after an arm that matches everything, or one that repeats an earlier literal, can never run (a warning)."""
        full = None
        seen = {}
        for a in n.arms:
            line = getattr(a, "line", 0) or n.line
            if full is not None:
                self.diags.append(Diag(line, f"this arm can never run: the arm at line {full} already matches every value", "warning"))
                continue
            if a.guard is not None and n.scrut is None:
                if a.guard.__class__ is PH:
                    full = line
                continue
            if a.guard is not None:
                continue
            for p in a.pats or []:
                if p.__class__ is PCon and all(q.__class__ in (PWild, PBind) for _, q in p.args or []):
                    key = ("case", tuple(p.path), len(p.args or []))          # `Circle(r)` twice: the second can never match
                    if key in seen:
                        self.diags.append(Diag(line, f"this pattern repeats the one at line {seen[key]}, so it can never match", "warning"))
                    seen.setdefault(key, line)
                if p.__class__ in (PWild, PBind) and n.scrut is not None:
                    full = line
                elif p.__class__ is PLit and p.expr.__class__ in (StrLit, IntLit, CharLit, BoolLit) and not getattr(p.expr, "parts", None) \
                        or p.__class__ is PLit and p.expr.__class__ is StrLit:
                    key = (p.expr.__class__.__name__, getattr(p.expr, "v", None) if hasattr(p.expr, "v")
                           else getattr(p.expr, "b", None) if hasattr(p.expr, "b") else repr(getattr(p.expr, "parts", None)))
                    if key in seen:
                        self.diags.append(Diag(line, f"this pattern repeats the one at line {seen[key]}, so it can never match", "warning"))
                    seen.setdefault(key, line)

    def late_method(self, t, nm, line):
        """The error text when type `t` has its own method `nm`, declared in this file below `line` (the order rule), else None."""
        if not self.order_lines or t.__class__ is not tuple or t[0] not in ("named", "app") or not isinstance(t[1], str):
            return None
        md = self.methods.get((t[1], nm))
        if md is None or id(md) not in self.local_methods or "generated" in (md.flags or ()) or not line or md.line <= line:
            return None
        if self.fwd_methods.get((t[1], nm), 10 ** 9) <= line or self.first_line.get((t[1], nm), md.line) <= line:
            return None
        return (f"`{t[1]}.{nm}` is declared below this use (line {self.first_line.get((t[1], nm), md.line)}): a method must be declared above the code that uses it "
                f"(an operator, `println`, `for` and string interpolation use methods too), or announced with `forward fn {nm}(...)` in its `impl`")

    def refutable_pat(self, p):
        """A pattern that some value of its type does not match (a case of an enum with several cases, a literal, a range, a list shape)."""
        c = p.__class__
        if c is PAs:
            return self.refutable_pat(p.pat)
        if c is PTuple:
            return any(self.refutable_pat(q) for _l, q in p.items or [])
        if c is PCon:
            nm = p.path[-1] if p.path else None
            if self.rec_decl(p) is not None:
                return True                                    # a pattern function can fail
            if nm in ("List", "Array") and nm not in self.tuples and nm not in self.enums:
                return True
            eds = [self.enums[e] for e in self.cases.get(nm, []) if e in self.enums]
            if eds and any(len(ed.cases or []) > 1 for ed in eds):
                return True
            return any(self.refutable_pat(q) for _l, q in p.args or [])
        return c in (PLit, PIn, PRel, PPin, PStr)

    def check_pat_fit(self, p, st, line):
        """A literal or `Ok`/`Err` pattern against a value of a plain scalar type it can never match; an `Ok`/`Err` pattern against an
        `Option` and `Some`/`None` against a `Result`, and the payloads of those patterns against the types they hold."""
        if p.__class__ is PAs:
            p = p.pat
        if st.__class__ is tuple and st[0] == "app" and st[1] in ("Result", "Option") and p.__class__ is PCon and len(p.path) == 1:
            nm = p.path[0]
            res = st[1] == "Result"
            mine, other = (("Ok", "Err"), ("Some", "None")) if res else (("Some", "None"), ("Ok", "Err"))
            user = lambda x: any(self.enums.get(e) is not getattr(self, "prelude_option", None) for e in self.cases.get(x, [])) or x in self.tuples
            if nm in other and not user(nm):
                self.err(line, f"`{nm}` matches {'an `Option`' if res else 'a `Result`'}, but the value is {'a `Result`' if res else 'an `Option`'}, "
                               f"so it can never match; its cases are `{mine[0]}` and `{mine[1]}`")
                return
            if nm in mine and not user(nm) and p.args and len(p.args) == 1 and len(st[2]) > (1 if nm == "Err" else 0):
                self.check_pat_fit(p.args[0][1], st[2][1 if nm == "Err" else 0], line)
            return
        if st.__class__ is tuple and st[0] == "named" and p.__class__ is PCon and len(p.path) == 1 \
                and (st[1] in self.enums or st[1] in self.tuples):
            tn, nm = st[1], p.path[0]                       # a constructor pattern against a declared enum or tuple of another type
            mine = {c.name for c in self.enums[tn].cases or []} if tn in self.enums else {tn}
            known = nm in ("Ok", "Err", "Some", "None") or nm in self.cases or nm in self.tuples
            if nm not in mine and known:
                self.err(line, f"`{nm}(...)` is a case of another type, but the value is a `{tn}`, so it can never match")
                return
            if nm not in mine and nm not in self.recs:           # a `pattern fn` can match any value, so its name is not a case
                names = [c.name for c in self.enums[tn].cases or []] if tn in self.enums else [tn]
                self.err(line, f"`{nm}` is not a case of `{tn}`; its cases are " + ", ".join(f"`{c}`" for c in names))
                return
            if tn in self.enums and not getattr(self.enums[tn], "tparams", None):
                cd = next((c for c in self.enums[tn].cases or [] if c.name == nm), None)
                if cd is not None and cd.payload is None and p.args:
                    fields = cd.fields or []
                    for i, (lbl, q) in enumerate(p.args):      # each payload pattern against its declared field type
                        f = next((x for x in fields if x.name == lbl), None) if lbl else (fields[i] if i < len(fields) else None)
                        ft = self.ty_of_type(f.type) if f is not None and f.type is not None else None
                        if ft is not None:
                            self.check_pat_fit(q, ft, line)
            return
        if st.__class__ is str and st in SCALARS_FOR_PAT and p.__class__ is PCon and len(p.path) == 1 \
                and p.path[0] not in ("Ok", "Err", "Some", "None"):
            nm = p.path[0]
            if nm in self.aliases:                       # `type Id = Int`: the name is a type, as written
                at = self.ty_of_type(TName([nm], []))
                if at is not None and at != st:
                    self.err(line, f"`{nm}` is `{tshow(at)}`, but the value is `{tshow(st)}`, so it can never match")
                return
            if nm in self.cases or nm in self.tuples:
                self.err(line, f"`{nm}(...)` is a case of another type, but the value is a `{tshow(st)}`, so it can never match")
            elif nm in (getattr(self, "consts", None) or {}):
                pass                                    # a constant in a pattern matches by value (spec: Constants in patterns)
            elif nm not in self.local_tables()[2] and nm not in self.recs:      # a `pattern fn` matches any value; a name an import brings in (`import names (Matches) from regex`) is a case of its package
                self.err(line, f"`{nm}(...)` is not a case of any declared type")
            return
        if st.__class__ is tuple and st[0] == "app" and st[1] in ("List", "Array") and len(st[2]) == 1 and p.__class__ is PCon \
                and p.path in (["List"], ["Array"]) and "List" not in self.tuples and "Array" not in self.tuples:
            for _l, q in p.args or []:
                self.check_pat_fit(q, st[2][0], line)             # `List("a", ...)` against a `List[Int]`
            return
        if st.__class__ is tuple and st[0] == "tup" and p.__class__ is PTuple and len(p.items or []) == len(st[1]):
            for (_l, q), t in zip(p.items, st[1]):
                self.check_pat_fit(q, t, line)
            return
        if st.__class__ is not str or st not in SCALARS_FOR_PAT:
            return
        if p.__class__ is PStr and st != "String":
            self.err(line, f"this is a string pattern, but the value is a `{tshow(st)}`, so it can never match")
        if p.__class__ is PLit:
            lit = {StrLit: ("String", {"String"}), IntLit: ("Int", INTS | {"Float", "Double", "Decimal", "Byte"}),
                   CharLit: ("Char", {"Char"}), BoolLit: ("Bool", {"Bool"})}.get(p.expr.__class__)
            if lit and st not in lit[1] and not (p.expr.__class__ is IntLit and getattr(p.expr, "suffix", None)):
                self.err(line, f"this pattern is a `{lit[0]}` literal, but the value is a `{tshow(st)}`, so it can never match")
        elif p.__class__ is PCon and p.path in (["Ok"], ["Err"]) and not any(x in self.enums or x in self.tuples for x in ("Ok", "Err")):
            self.err(line, f"`{p.path[0]}(...)` matches a `Result`, but the value is a `{tshow(st)}`")

    def check_pat_names(self, p, sc):
        c = p.__class__
        if c is PPin or c is PIn:
            self.ev(p.expr, sc)
        elif c is PRel:
            if p.operand.__class__ not in (IntLit, FloatLit, StrLit, CharLit, DecLit):
                self.ev(p.operand, sc)
        elif c is PTuple:
            for _, q in p.items or []:
                self.check_pat_names(q, sc)
        elif c is PCon:
            self.check_pat_arity(p)
            for _, q in p.args or []:
                self.check_pat_names(q, sc)
        elif c is PAs:
            self.check_pat_names(p.pat, sc)

    def check_pat_arity(self, p):
        """`A(n)` for a case with two fields: a positional pattern names every field (`_` for one it does not want, `...` for the rest)."""
        if len(p.path) != 1 or not p.args or any(lbl is not None for lbl, _ in p.args):
            return
        name = p.path[0]
        ens = self.cases.get(name)
        if ens and len(ens) == 1 and name not in self.tuples:
            ed = self.enums.get(ens[0])
            cs = next((c for c in (ed.cases if ed is not None else []) if c.name == name), None)
            if cs is None or getattr(ed, "header", None) or getattr(cs, "payload", None) is not None:
                return
            fields = cs.fields or []
        elif name in self.tuples and name not in self.cases:
            td = self.tuples[name]
            if getattr(td, "spread", None) or any(getattr(f, "name", None) in (None, "...") for f in td.fields or []):
                return
            fields = td.fields or []
        else:
            return
        if any(q.__class__ is PRest or getattr(q, "name", None) == "..." for _, q in p.args):
            return
        if len(p.args) != len(fields):
            self.err(getattr(p, "line", 0) or self.cur_line, f"`{name}` has {len(fields)} field{'s' if len(fields) != 1 else ''}, but the pattern names {len(p.args)}")

    def catch_all(self, p, enum_cases):
        c = p.__class__
        if c is PWild:
            return True
        if c is PBind:
            return p.name not in enum_cases
        if c is PAs:
            return self.catch_all(p.pat, enum_cases)
        if c is PTyped:
            return False
        return False

    @staticmethod
    def heads_of(members, head):
        """The members written with type arguments whose type constructor is `head` (`List` for `List[Int]`)."""
        return [m for m in members if m.startswith(head + "[")]

    def check_ambiguous_cases(self, prog):
        """A bare case name that two of the program's enums share (`Red` in `Light` and `Signal`) is an error wherever nothing says
        which enum is meant: a declared type, a parameter, a field or a result gives that, and `do with Light:` opens one.  The
        prelude's `Option` is not counted: its `Some` and `None` give way to a program's own."""
        amb = {}
        for cn, ens in self.cases.items():
            own = [e for e in ens if self.enums.get(e) is not getattr(self, "prelude_option", None)]
            if len(own) > 1:
                amb[cn] = own
        if not amb:
            return
        callable_names = set(self.fns) | set(self.tuples) | set(self.cases)

        def say(n, name):
            a, b = amb[name][0], amb[name][1]
            self.err(n.line, f"`{name}` could be `{a}.{name}` or `{b}.{name}`: write which one, or open one with `do with {a}:`")

        def walk(x, hinted):
            if isinstance(x, (list, tuple)):
                for i in x:
                    walk(i, hinted)
                return
            if not isinstance(x, N):
                return
            c = x.__class__
            if c is Name:
                if x.name in amb and not hinted:
                    say(x, x.name)
                return
            if c is TName or c is TFn or c is TUnion:
                return
            if c is Call:
                f = x.fn
                if f.__class__ is Name and f.name in amb:
                    if not hinted:
                        say(f, f.name)
                elif f.__class__ is not Name:
                    walk(f, False)
                known = f.__class__ is not Name or f.name in callable_names or f.name not in self.builtin_names()
                for a in x.args or []:
                    walk(a.expr, known)
                walk(x.trailing, True)
                return
            if c is Assign:
                walk(x.value, x.ann is not None)
                return
            if c is FnDecl:
                for st in x.params or []:
                    walk(getattr(st, "default", None), True)
                walk(x.body, x.ret is not None)
                return
            if c is Lambda or c is Return:
                walk(getattr(x, "body", None) if c is Lambda else x.e, True)
                return
            if c is IfE:
                for cond, body in x.branches:
                    walk(cond, False)
                    walk(body, hinted)
                walk(x.else_, hinted)
                return
            if c is WhenE:
                walk(x.scrut, False)
                for a in x.arms:
                    walk(a.guard, False)
                    walk(a.body, hinted)
                return
            if c is Block:
                for i, st in enumerate(x.stmts or []):
                    walk(st, hinted if i == len(x.stmts) - 1 else False)
                return
            if c is ExprStmt:
                walk(x.e, hinted)
                return
            if c in (DoE, WaitE, DaemonE, WhileE, ForE):
                for f in x._fields:
                    walk(getattr(x, f), hinted if f == "body" else False)
                return
            for f in x._fields:
                walk(getattr(x, f), hinted)       # anything else keeps the hint of its surroundings

        for st in prog.stmts:
            walk(st, False)

    def builtin_names(self):
        """Names the prelude provides as functions: a call to one gives its arguments no declared type."""
        return {"println", "print", "show", "dbg", "assert", "assert_eq", "len", "min", "max", "ok", "fail", "swap"}

    def generic_union_cover(self, n, dn):
        """`when c` where `c` is written as a generic union type of enums and tuples (`Cmds[A] = Say[A] | Ask[A]`, the commands of a
        `freer.Prog[Cmds, A]`): every case of every member must be handled, or the value of the missing one aborts at run time."""
        if dn.__class__ is not TName or len(dn.path) != 1 or dn.groups:
            return
        a = self.aliases.get(dn.path[0])
        bases = self.union_bases(dn)
        if a is None or not getattr(a, "tparams", None) or bases is None:
            return
        required = []
        for b in sorted(bases):
            if b in self.enums:
                required += [c.name for c in self.enums[b].cases or []]
            elif b in self.tuples:
                required.append(b)
            else:
                return                                          # a member the checker does not know: do not guess
        names = set(self.cases) | {"Ok", "Err"}
        covered = set()
        for arm in n.arms:
            for p in arm.pats or []:
                if arm.guard is None and self.catch_all(p, names):
                    return
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if arm.guard is None and q.__class__ is PCon and q.path[-1] in required:
                    covered.add(q.path[-1])
                elif q.__class__ is PBind and q.name in required and arm.guard is None:
                    covered.add(q.name)
        miss = [c for c in required if c not in covered]
        if miss:
            self.err(n.line, "`when` does not cover " + ", ".join(f"`{m}`" for m in miss))

    def bind_payloads(self, p, dn, sc, depth=0):
        """A pattern taking apart a value written as `dn` (`Result[V, Error]`, `Option[V]`, a tuple or an enum): each name it binds
        is written as the matching field is, so a `when` on it knows the union it has."""
        if p is None or depth > 4:
            return
        c = p.__class__
        if c is PAs:
            v = sc.vars.get(p.name)
            if v is not None and dn is not None:
                self.var_node[v] = dn
            self.bind_payloads(p.pat, dn, sc, depth + 1)
            return
        if dn is None:
            return
        if c is PBind:
            v = sc.vars.get(p.name)
            if v is not None:
                self.var_node[v] = dn
            return
        if c is not PCon or not p.args:
            return
        types = None
        name = p.path[-1]
        if dn.__class__ is TName and dn.groups and dn.groups[0]:
            g = dn.groups[0]
            if dn.path[-1] == "Result" and name == "Ok" and len(g) >= 1:
                types = [g[0]]
            elif dn.path[-1] == "Result" and name == "Err" and len(g) >= 2:
                types = [g[1]]
            elif dn.path[-1] == "Option" and name == "Some" and len(g) == 1:
                types = [g[0]]
        if types is None and dn.__class__ is TName and (len(dn.path) == 1 or ".".join(dn.path) in self.pkg_types):
            en = ".".join(dn.path) if len(dn.path) == 2 else dn.path[0]
            decl = self.enums.get(en) or (self.tuples.get(en) if name == en else None)
            tps = [t.name for t in getattr(decl, "tparams", None) or []]
            args = dn.groups[0] if dn.groups and dn.groups[0] else []
            if decl is not None and len(args) == len(tps):
                if decl.__class__ is EnumDecl:
                    cd = next((x for x in decl.cases or [] if x.name == name), None)
                    if cd is not None:
                        fts = [q.type for q in decl.header] if decl.header and getattr(cd, "payload", None) is None else [f.type for f in cd.fields or []]   # a header's fields are every case's
                        types = fts
                elif decl.__class__ is TupleDecl:
                    types = [f.type for f in decl.fields or []]
                if types is not None and tps:                            # `Box[V]`: a field written `T` is a `V`
                    sub = dict(zip(tps, args))

                    def hkt_union(t):
                        """A field written `C[X]` where `C` is a constructor parameter given the generic union `Cmds`: it is a `Cmds`."""
                        if t.__class__ is TName and len(t.path) == 1 and t.groups and t.path[0] in sub:
                            u = sub[t.path[0]]
                            if u.__class__ is TName and len(u.path) == 1 and not u.groups and self.union_bases(u) is not None:
                                return u
                        return None
                    types = [sub.get(t.path[0], t) if t.__class__ is TName and len(t.path) == 1 and not t.groups and t.path[0] in sub else
                             (hkt_union(t) or (None if t.__class__ is TName and any(self.mentions_type(t, tps) for _ in (0,)) else t)) for t in types]
        if types is None:
            return
        for i, (lbl, sub) in enumerate(p.args):
            ft = types[i] if lbl is None and i < len(types) else None
            self.bind_payloads(sub, ft, sc, depth + 1)

    def decl_node(self, e, sc, depth=0):
        """The written type of an expression, where one was written: a parameter or annotated local, the result of a function, a
        field of a tuple, an element of a declared List or Array.  The type system does not carry union type types, so this
        is how a `when` finds the union its value has."""
        c = e.__class__
        if depth > 4:
            return None
        if c is Name:
            v = sc.find(e.name)
            return self.var_node.get(v) if v is not None else None
        if c is Pipe and e.stage.__class__ is Call:                            # `xs |> f(a)` is `f(xs, a)`
            return self.decl_node(Call(e.stage.fn, [Arg(None, e.l, None)] + list(e.stage.args or []), e.stage.trailing), sc, depth + 1)
        if c is IfE or c is WhenE:                                             # every branch is written the same
            bodies = [b for _, b in e.branches] + ([e.else_] if e.else_ is not None else []) if c is IfE else [a.body for a in e.arms]
            nodes = [self.body_node(b, sc, depth + 1) for b in bodies]
            if nodes and all(x is not None for x in nodes) and len({self.type_node_text(x) for x in nodes}) == 1:
                return nodes[0]
            return None
        if c is Call and e.fn.__class__ is Name and sc.find(e.fn.name) is None and e.fn.name not in self.fns:
            nm, args = e.fn.name, e.args or []
            if nm in ("List", "Array", "Set") and args and all(a.label is None and a.expr is not None and not a.mod for a in args):
                ns = [self.decl_node(a.expr, sc, depth + 1) for a in args]          # `List(mk(1), mk(2))`
                if all(x is not None for x in ns) and len({self.type_node_text(x) for x in ns}) == 1:
                    return TName([nm], [[ns[0]]])
            if nm == "Dict" and args and all(a.label.__class__ is tuple and a.expr is not None for a in args):
                ns = [self.decl_node(a.expr, sc, depth + 1) for a in args]
                if all(x is not None for x in ns) and len({self.type_node_text(x) for x in ns}) == 1:
                    return TName(["Dict"], [[TName(["Any"], []), ns[0]]])
            if nm == "fmap" and len(args) == 2 and args[1].expr.__class__ is Lambda:
                ln = self.body_node(args[1].expr.body, sc, depth + 1, call_only=True)      # `fmap` keeps the container: a List of what the lambda gives
                dn = self.decl_node(args[0].expr, sc, depth + 1) if args[0].expr is not None and args[0].label is None else None
                if ln is not None and (dn is None or dn.__class__ is TName and dn.path[-1] in ("List", "Array")):
                    return TName(["List"], [[ln]])
            if nm == "get" and len(args) == 2 and args[0].label is None and args[0].expr is not None:
                dn = self.decl_node(args[0].expr, sc, depth + 1)
                if dn.__class__ is TName and dn.path[-1] in ("List", "Array") and dn.groups and len(dn.groups[0]) == 1:
                    return TName(["Result"], [[dn.groups[0][0], TName(["String"], [])]])
        if c is Q:                                                              # `mk()?` of a `Result[V, E]` or an `Option[V]` is a `V`
            dn = self.decl_node(e.e, sc, depth + 1)
            if dn.__class__ is TName and dn.path[-1] in ("Result", "Option") and dn.groups and dn.groups[0]:
                return dn.groups[0][0]
            return None
        if c is Call and e.fn.__class__ is Name and sc.find(e.fn.name) is None and e.fn.name not in self.fns:
            nm = e.fn.name                                                   # a constructor: `P(a: 1)`, or a bare case `Full(1)`
            if nm in self.tuples and nm not in self.cases:
                return TName([nm], [])
            if nm in self.cases and len(self.cases[nm]) == 1:
                return TName([self.cases[nm][0]], [])
        if c is Call and e.fn.__class__ is Field and e.fn.obj.__class__ is Name and sc.find(e.fn.obj.name) is None \
                and e.fn.obj.name in self.enums and any(x.name == e.fn.name for x in self.enums[e.fn.obj.name].cases or []):
            return TName([e.fn.obj.name], [])                                # `Box.Full(1)`
        if c is Call and e.fn.__class__ is Field:                              # a method: `s.shape()`, or `Shape.make()`
            f = e.fn
            tn = None
            if f.obj.__class__ is Name and sc.find(f.obj.name) is None and (f.obj.name in self.tuples or f.obj.name in self.enums):
                tn = f.obj.name
            else:
                ot = self.node_ty.get(id(f.obj))
                if ot is None and f.obj.__class__ is Name:
                    v = sc.find(f.obj.name)
                    ot = v.ty if v is not None else None
                if ot.__class__ is tuple and len(ot) == 2 and ot[0] == "named":
                    tn = ot[1]
            m = self.methods.get((tn, f.name)) if tn is not None else None
            if m is not None and not m.tparams and m.ret is not None:
                return m.ret
            return None
        if c is Call and e.fn.__class__ is Name:
            v = sc.find(e.fn.name)
            if v is not None and v in self.lam_ret:
                return self.lam_ret[v]                                       # a lambda bound to a name
            if v is not None:
                dn = self.decl_node(e.fn, sc, depth + 1)                     # `xs(i)`: an element
                if dn.__class__ is TName and dn.path[-1] in ("List", "Array") and dn.groups and len(dn.groups[0]) == 1 and len(e.args or []) == 1:
                    return dn.groups[0][0]
                return None
            fds = self.fns.get(e.fn.name)
            if fds and len(fds) == 1 and not fds[0].tparams and fds[0].alias is None:
                return fds[0].ret
            if fds and len(fds) == 1 and fds[0].alias is None and fds[0].ret.__class__ is TName and len(fds[0].ret.path) == 1 \
                    and not fds[0].ret.groups and fds[0].ret.path[0] in [t.name for t in fds[0].tparams or []]:
                fd, tname = fds[0], fds[0].ret.path[0]             # `first[T](xs: List[T]) T` called with a `List[V]` gives a `V`

                def bind(pt, an):
                    if pt.__class__ is not TName or an.__class__ is not TName:
                        return None
                    if len(pt.path) == 1 and pt.path[0] == tname and not pt.groups:
                        return an
                    if pt.path[-1] == an.path[-1] and pt.groups and an.groups and len(pt.groups) == len(an.groups):
                        for pg, ag in zip(pt.groups, an.groups):
                            for a, b in zip(pg, ag):
                                r = bind(a, b)
                                if r is not None:
                                    return r
                    return None
                for prm, a in zip([q for q in fd.params or [] if q.name != "self"], e.args or []):
                    an = self.decl_node(a.expr, sc, depth + 1) if a.expr is not None and not a.label else None
                    r = bind(prm.type, an) if prm.type is not None and an is not None else None
                    if r is not None:
                        return r
            return None
        if c is Field and e.obj.__class__ is Name and sc.find(e.obj.name) is None and e.obj.name in self.enums \
                and any(x.name == e.name for x in self.enums[e.obj.name].cases or []):
            return TName([e.obj.name], [])                                      # `Level.Low`, a case that takes no fields
        if c is Field:
            ot = self.node_ty.get(id(e.obj))
            if ot is None and e.obj.__class__ is Name:
                v = sc.find(e.obj.name)
                ot = v.ty if v is not None else None
            if ot.__class__ is tuple and len(ot) == 2 and ot[0] == "named" and ot[1] in self.tuples and not self.tuples[ot[1]].tparams:
                for f in self.tuples[ot[1]].fields or []:
                    if f.name == e.name:
                        return f.type
        return None

    def body_node(self, b, sc, depth=0, call_only=False):
        """The written type of a branch or lambda body: the value of its last expression.  A lambda body may name its own
        parameters, so only a call is read there."""
        if b.__class__ is Block:
            b = b.stmts[-1] if b.stmts else None
        if b.__class__ is not ExprStmt:
            return None
        if call_only and b.e.__class__ not in (Call, Pipe):
            return None
        return self.decl_node(b.e, sc, depth)

    def union_cover(self, n, sc, st=None):
        """A `when` on a value typed with a union type (a parameter, a local, a call, a field, a list element) must name every
        member (or have a `_` or binding arm). A pattern this does not recognize ends the check without an error, so a union
        holding an enum may be covered by its cases."""
        members = None
        if n.scrut.__class__ is Name:
            v = sc.find(n.scrut.name)
            members = self.union_vars.get(v) if v is not None else None
        if not members:
            dn = self.decl_node(n.scrut, sc)
            members = self.union_members(dn) if dn is not None else None
        if not members and st.__class__ is tuple and len(st) == 2 and st[0] == "named":
            members = self.union_members(TName([st[1]], []))      # the static type of any other expression
        if not members:
            return
        names = set(self.cases) | {"Ok", "Err"}
        covered = set()
        for a in n.arms:
            for p in a.pats or []:
                if a.guard is None and self.catch_all(p, names):
                    return
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if a.guard is not None:
                    continue
                if q.__class__ is PTyped and q.pat.__class__ is PWild and q.type.__class__ is TName:
                    covered.add(self.type_node_text(q.type))
                elif q.__class__ is PCon and len(q.path) == 1 and q.path[0] in members \
                        and all(x.__class__ in (PWild, PBind) for _, x in q.args or []):
                    covered.add(q.path[0])
                elif q.__class__ is PCon and len(q.path) == 1 and q.path[0] in members:
                    continue                                    # `Dog("Rex")` may not match every Dog
                elif q.__class__ is PCon and len(q.path) == 1 and q.args is None and self.heads_of(members, q.path[0]):
                    hs = self.heads_of(members, q.path[0])
                    if len(hs) > 1:
                        self.err(getattr(q, "line", 0) or n.line, f"`{q.path[0]}` could be {' or '.join('`' + h + '`' for h in hs)} here: write the full type")
                        return
                    covered.add(hs[0])                          # the union has one `List[...]` member, so `List` names it
                elif q.__class__ is PCon and len(q.path) == 1 and q.args is None and q.path[0] in ("Int", "String", "Bool", "Float", "Double", "Char", "Decimal") \
                        and q.path[0] not in members and not any(m.startswith(q.path[0] + "[") for m in members) \
                        and q.path[0] not in self.tuples and q.path[0] not in self.enums and q.path[0] not in self.aliases:
                    self.err(getattr(q, "line", 0) or n.line, f"`{q.path[0]}` is not a member of this union ({' | '.join(members)}), so this arm can never match")
                    return
                else:
                    return                                      # not a plain member pattern: do not guess
        miss = [m for m in members if m not in covered]
        if miss:
            self.err(n.line, "`when` does not cover " + ", ".join(f"`{m}`" for m in miss))

    def exhaustive(self, n, st):
        arms = n.arms
        # find the enum from patterns
        enum = None
        if st.__class__ is tuple and st[0] == "named" and st[1] in self.enums:
            enum = st[1]
        pats = [(a, p) for a in arms for p in (a.pats or [])]
        names = set(self.cases)
        names |= {"Ok", "Err"}
        if enum is None:
            cand = set()
            for _, p in pats:
                if p.__class__ is PCon:
                    last = p.path[-1]
                    if len(p.path) == 2 and p.path[0] in self.enums:
                        cand.add(p.path[0])
                    elif last in self.cases and len(self.cases[last]) == 1:
                        cand.add(self.cases[last][0])
                    elif last in ("Ok", "Err"):
                        cand.add("Result")
            if len(cand) == 1:
                enum = cand.pop()
        for a, p in pats:
            if a.guard is None and self.catch_all(p, names):
                return
        if enum is None and pats and all(q.__class__ is PBin for _, q in pats):
            self.bin_cover(n, pats)
            return
        if enum is None and pats and any(self.has_rec(q) for _, q in pats) and not any(a.guard is None and self.catch_all(q, names) for a, q in pats):
            self.err(n.line, "`when` with a pattern function needs a `_` arm: a pattern function can fail for any value")
            return
        if enum is None:
            if st in ("Int", "String", "Char", "Bool") and pats:
                if st == "Bool":
                    lits = {p.expr.b for _, p in pats if p.__class__ is PLit and p.expr.__class__ is BoolLit}
                    if lits >= {True, False}:
                        return
                    miss = "true" if True not in lits else "false"
                    self.err(n.line, f"`when` does not cover `{miss}`")
                elif all(p.__class__ in (PLit, PRange, PRel, PIn, PBind, PWild, PAs, PStr) for _, p in pats):
                    guarded = any(a.guard is not None and p.__class__ in (PBind, PWild, PAs) for a, p in pats)
                    self.err(n.line, f"`when` on `{tshow(st)}` needs a `_` arm" + (" (an arm with an `if` guard does not count: the compiler can't tell that the guards cover every value)" if guarded else ""))
            elif st.__class__ is tuple and st[0] == "bounded":
                self.bounded_cover(n, st, pats)
            return
        if enum == "Result":
            required = ["Ok", "Err"]
        else:
            required = [c.name for c in self.enums[enum].cases or []]
            imp = self.gadt_impossible(enum, st)
            for a, p in pats:
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if q.__class__ is PCon and q.path[-1] in imp:
                    self.err(getattr(q, "line", 0) or n.line, f"`{q.path[-1]}` is a `{tshow(imp[q.path[-1]])}`, but the value is a `{tshow(st)}`, so this arm can never match")
            required = [c for c in required if c not in imp]
        covered = set()
        for a, p in pats:
            q = p
            while q.__class__ is PAs:
                q = q.pat
            if q.__class__ is PCon and q.path[-1] in required and a.guard is None:
                covered.add(q.path[-1])
            elif q.__class__ is PBind and q.name in required and a.guard is None:
                covered.add(q.name)
        miss = [c for c in required if c not in covered]
        if miss:
            self.err(n.line, "`when` does not cover " + ", ".join(f"`{m}`" for m in miss))

    # ---------------------------------------------------- nested exhaustiveness

    def pat_family(self, p):
        """(key, arity, family) of a pattern's head constructor, None for a wildcard; raises _Bail for anything not understood."""
        while p.__class__ is PAs:
            p = p.pat
        c = p.__class__
        if c is PWild:
            return None
        if c is PBin:
            self.bin_args(p)                                   # registers the byte domains of its literals
            return ("list",), 0, "list"
        if c is PTuple and any(q.__class__ is PRest for _l, q in p.items or []):
            raise self._Bail()                                 # a tuple rest the matrix cannot size: not checked
        if c is PBind:
            if p.name in self.cases and len(self.cases[p.name]) == 1:
                ed = self.enums[self.cases[p.name][0]]
                cs = next(x for x in ed.cases if x.name == p.name)
                if (cs.fields or []) or getattr(ed, "header", None) or getattr(cs, "ret", None) is not None:
                    raise self._Bail()
                return (ed.name, p.name), 0, ed.name
            return None
        if c is PTuple:
            return ("tuple", len(p.items or [])), len(p.items or []), "tuple"
        if c in (PLit, PRange, PRel) and id(p) in self.__dict__.get("_int_dom", {}):
            return ("int",), 0, "int"                          # an integer pattern whose field type gives its domain
        if c is PLit:
            e = p.expr
            if e.__class__ is BoolLit:
                return ("Bool", e.b), 0, "Bool"
            if e.__class__ in (IntLit, StrLit, CharLit) and not getattr(e, "parts", None):
                return ("lit", repr(getattr(e, "v", None))), 0, "lit"
            raise self._Bail()
        if c is PCon:
            nm = p.path[-1]
            um = self.__dict__.get("_union_dom", {}).get(id(p))
            if um is not None:
                if len(p.path) != 1 or p.args or nm not in um:
                    raise self._Bail()                       # a member written with fields, or one not in the union
                return ("union", nm), 0, "union:" + "|".join(um)
            if nm in ("Ok", "Err") and not any(x in self.enums or x in self.tuples for x in ("Ok", "Err")):
                return ("Result", nm), 1, "Result"
            if p.path == ["List"] and "List" not in self.tuples and "List" not in self.enums and "List" not in self.cases:
                et = self.__dict__.get("_elem_ty")
                for _l, q in p.args or []:
                    q = q
                    while q.__class__ is PAs:
                        q = q.pat
                    if q.__class__ in (PLit, PRange, PRel) and et is not None:
                        self.note_int_domain(q, et)            # the element type gives the domain of range and literal elements
                return ("list",), 0, "list"
            if len(p.path) == 2 and p.path[0] in self.enums:
                en = p.path[0]
            elif len(p.path) == 1 and nm in self.cases and len(self.cases[nm]) == 1:
                en = self.cases[nm][0]
            else:
                raise self._Bail()
            ed = self.enums[en]
            cs = next((x for x in ed.cases if x.name == nm), None)
            if cs is None or getattr(ed, "header", None) or getattr(cs, "ret", None) is not None:
                raise self._Bail()
            n_f = len([f for f in cs.fields or [] if getattr(f, "name", None) != "..."])
            if len(p.args or []) != n_f:
                raise self._Bail()
            fields_ = [f for f in cs.fields or [] if getattr(f, "name", None) != "..."]
            for fd_, (_l, sub) in zip(fields_, p.args or []):
                q = sub
                while q.__class__ is PAs:
                    q = q.pat
                mem = self.union_members(fd_.type) if getattr(fd_, "type", None) is not None else None
                if mem and all(m in SCALAR_MEMBERS for m in mem):
                    self.__dict__.setdefault("_union_dom", {})[id(q)] = list(mem)   # a union field: its members are the column's cases
                if q.__class__ in (PLit, PRange, PRel) and getattr(fd_, "type", None) is not None:
                    self.note_int_domain(q, self.ty_of_type(fd_.type))     # a field's declared type is the domain of its ranges
            return (en, nm), n_f, en
        raise self._Bail()

    def family_sig(self, fam, key):
        if fam == "Bool":
            return [(("Bool", True), 0), (("Bool", False), 0)]
        if fam == "Result":
            return [(("Result", "Ok"), 1), (("Result", "Err"), 1)]
        if fam == "tuple":
            return [(key, key[1])]
        if fam == "lit":
            return None
        if fam.startswith("union:"):
            return [(("union", m), 0) for m in fam[6:].split("|")]
        ed = self.enums[fam]
        return [((fam, c.name), len([f for f in c.fields or [] if getattr(f, "name", None) != "..."])) for c in ed.cases]

    def show_ctor(self, key, subs):
        if key[0] == "tuple":
            return "(" + ", ".join(subs) + ")"
        nm = key[1]
        if key[0] == "Bool":
            return "true" if nm else "false"
        return f"{nm}({', '.join(subs)})" if subs else str(nm)

    def cover_witness(self, rows, k):
        """A list of k pattern texts for a value no row matches, or None when the rows cover everything."""
        if k == 0:
            return [] if not rows else None
        heads = [self.pat_family(r[0]) for r in rows]
        ctors = []
        fam = None
        for h in heads:
            if h is None:
                continue
            if fam is None:
                fam = h[2]
            elif fam != h[2]:
                raise self._Bail()
            if h[0] not in [c for c, _ in ctors]:
                ctors.append((h[0], h[1]))
        def strip(p):
            while p.__class__ is PAs:
                p = p.pat
            return p
        def subs_of(p):
            p = strip(p)
            if p.__class__ is PCon:
                return [q for _, q in (p.args or [])]
            if p.__class__ is PTuple:
                return [q for _, q in (p.items or [])]
            return []
        wild = PWild()
        if not ctors:
            w = self.cover_witness([r[1:] for r in rows], k - 1)
            return None if w is None else ["_"] + w
        if fam == "int":
            return self.int_column_witness(rows, k)
        if fam == "list":
            return self.list_column_witness(rows, k)
        sig = self.family_sig(fam, ctors[0][0])
        if sig is not None and all(any(c == s for s, _ in sig) for c, _ in ctors) and all(s in [c for c, _ in ctors] for s, _ in sig):
            for key, ar in sig:
                spec = []
                for r, h in zip(rows, heads):
                    if h is None:
                        spec.append([wild] * ar + r[1:])
                    elif h[0] == key:
                        spec.append(subs_of(r[0]) + r[1:])
                w = self.cover_witness(spec, ar + k - 1)
                if w is not None:
                    return [self.show_ctor(key, w[:ar])] + w[ar:]
            return None
        dflt = [r[1:] for r, h in zip(rows, heads) if h is None]
        w = self.cover_witness(dflt, k - 1)
        if w is None:
            return None
        missing = "_"
        if sig is not None:
            for key, ar in sig:
                if key not in [c for c, _ in ctors]:
                    missing = self.show_ctor(key, ["_"] * ar)
                    break
        return [missing] + w

    def int_range_of(self, p):
        """(lo, hi) inclusive for an integer literal or a range pattern, None for an open end; _Bail for anything else."""
        while p.__class__ is PAs:
            p = p.pat
        if p.__class__ is PLit and p.expr.__class__ is IntLit:
            return (p.expr.v, p.expr.v)
        if p.__class__ is PLit and p.expr.__class__ is BoolLit:
            return (int(p.expr.b), int(p.expr.b))           # a Bool is the integers 0 and 1 here
        if p.__class__ is PRel:
            c = self.const_int(p.operand)
            if c is None:
                raise self._Bail()
            spans = {"==": (c, c), ">": (c + 1, None), ">=": (c, None), "<": (None, c - 1), "<=": (None, c)}
            if p.op not in spans:
                raise self._Bail()                       # `!=` is two pieces: not one span
            return spans[p.op]
        if p.__class__ is PRange and p.step is None:
            lo = self.const_int(p.lo) if p.lo is not None else None
            hi = self.const_int(p.hi) if p.hi is not None else None
            if (p.lo is not None and lo is None) or (p.hi is not None and hi is None):
                raise self._Bail()
            if hi is not None and not p.incl:
                hi -= 1                                  # `a..<b` leaves b out
            return (lo, hi)
        raise self._Bail()

    def note_int_domain(self, q, t):
        """Record the integer domain of a literal or range pattern from the declared type of the field it sits in."""
        dom = self.__dict__.setdefault("_int_dom", {})
        if t == "Int":
            dom[id(q)] = (None, None, False)
        elif t == "Bool":
            dom[id(q)] = (0, 1, True)
        elif t.__class__ is tuple and len(t) == 3 and t[0] == "bounded":
            dom[id(q)] = (t[1], t[2], False)

    def int_segments(self, spans, lo_dom, hi_dom):
        """The pieces of an integer domain that the spans (inclusive pairs, None for an open end) cut it into."""
        cuts = set()
        for a, b in spans:
            if a is not None and (lo_dom is None or a > lo_dom) and (hi_dom is None or a <= hi_dom):
                cuts.add(a)
            if b is not None and (lo_dom is None or b + 1 > lo_dom) and (hi_dom is None or b + 1 <= hi_dom):
                cuts.add(b + 1)
        if lo_dom is not None:
            cuts.add(lo_dom)
        cuts = sorted(cuts)
        segs, prev = [], None
        for c in cuts:
            if prev is None:
                if lo_dom is None:
                    segs.append((None, c - 1))
            else:
                segs.append((prev, c - 1))
            prev = c
        segs.append((None, None) if prev is None else (prev, hi_dom))
        return segs

    def bin_args(self, p):
        """A `Bin(...)` pattern as the element patterns of a list: a literal byte is an exact element, `_`/`name: u8` any byte,
        and a final `bytes` (no size) the rest. Any other element kind is not understood (_Bail)."""
        cache = self.__dict__.setdefault("_bin_args", {})
        if id(p) in cache:
            return cache[id(p)][1]
        out = []
        bits_acc = 0
        for e in p.elems:
            if e[0] == "lit":
                if bits_acc:
                    raise self._Bail()                       # literal bytes after bits that do not fill a byte
                for b in e[1]:
                    lit = PLit(IntLit(b, None, line=getattr(p, "line", 0)), line=getattr(p, "line", 0))
                    self.note_int_domain(lit, ("bounded", 0, 255))
                    out.append(lit)
                continue
            _t, _nm, kind, _arg = e
            if kind == "u8":
                out.append(PWild())
            elif kind == "bits" and isinstance(_arg, int):
                bits_acc += _arg                             # a field of bits is never a literal: a whole byte of them matches any byte
                while bits_acc >= 8:
                    out.append(PWild())
                    bits_acc -= 8
            elif kind == "bytes" and _arg is None:
                out.append(PRest(None, line=getattr(p, "line", 0)))
            elif kind == "bytes" and isinstance(_arg, int) and bits_acc == 0:
                out.extend(PWild() for _ in range(_arg))     # `bytes(4)` is four bytes of any value
            else:
                raise self._Bail()
        if any(x.__class__ is PRest for x in out[:-1]):
            raise self._Bail()
        cache[id(p)] = (p, out)                              # kept with the node: the id stays unique while the check runs
        return out

    def list_column_witness(self, rows, k):
        """A column of `List(...)` patterns: the value's length is tried from 0 up to one past the longest pattern. At each length
        a pattern without `rest*` must have exactly that many elements, and one with `rest*` needs at least its fixed part.
        Length one past the longest stands for every longer list. Each length's elements are checked as columns of their own."""
        def strip(q):
            while q.__class__ is PAs:
                q = q.pat
            return q
        shapes = []                                           # per row: None (wildcard) or (fixed elements, has rest)
        is_bin = False
        for r in rows:
            h = strip(r[0])
            if self.pat_family(h) is None:
                shapes.append(None)
                continue
            if h.__class__ is PBin:
                is_bin = True
                args = self.bin_args(h)
            elif h.__class__ is PCon and h.path == ["List"]:
                args = [q for _l, q in (h.args or [])]
            else:
                raise self._Bail()
            if args and args[-1].__class__ is PRest:
                shapes.append((args[:-1], True))
            else:
                shapes.append((args, False))
        top = max([len(sh[0]) for sh in shapes if sh is not None] or [0])
        for L in range(0, top + 2):
            nrows = []
            for r, sh in zip(rows, shapes):
                if sh is None:
                    nrows.append([PWild()] * L + r[1:])
                    continue
                elems, rest = sh
                if (not rest and len(elems) == L) or (rest and len(elems) <= L):
                    nrows.append(list(elems) + [PWild()] * (L - len(elems)) + r[1:])
            w = self.cover_witness(nrows, L + k - 1)
            if w is not None:
                inner = ", ".join(w[:L])
                name = "Bin" if is_bin else "List"
                text = f"{name}({inner})" if L <= top else f"{name}({inner + ', ' if L else ''}{'rest: bytes' if is_bin else 'rest*'})"
                return [text] + w[L:]
        return None

    def int_column_witness(self, rows, k):
        """A column of integer literals and ranges (the first of `rows`): cut into the pieces its ends make, each piece checked
        with the rest of its row. The domain comes from the declared field type; without one the check gives up."""
        def strip(q):
            while q.__class__ is PAs:
                q = q.pat
            return q
        dom = None
        for r in rows:
            d = self.__dict__.get("_int_dom", {}).get(id(strip(r[0])))
            if d is not None:
                dom = d
                break
        if dom is None:
            raise self._Bail()
        lo_dom, hi_dom, is_bool = dom
        spans = []
        for r in rows:
            h = strip(r[0])
            if self.pat_family(h) is None:
                continue
            if h.__class__ not in (PLit, PRange, PRel):
                raise self._Bail()
            spans.append(self.int_range_of(h))
        for a, b in self.int_segments(spans, lo_dom, hi_dom):
            nrows = []
            for r in rows:
                h = strip(r[0])
                if self.pat_family(h) is None:
                    nrows.append([PWild()] + r[1:])
                    continue
                ra, rb = self.int_range_of(h)
                if (ra is None or (a is not None and a >= ra)) and (rb is None or (b is not None and b <= rb)):
                    nrows.append([PWild()] + r[1:])
            w = self.cover_witness(nrows, k)
            if w is not None:
                w[0] = self.seg_text(a, b, is_bool)
                return w
        return None

    def split_witness(self, rows, doms, width):
        """Rows of `width` patterns, with integer ranges in some columns: the texts of a value no row matches, or None.
        Each such column is cut into the intervals its ranges make (a range covers an interval or misses it), and every interval
        is checked with the rest of the row. A column's domain comes from its type: `Int`, or a bounded `Int[lo..hi]`."""
        def wild(q):
            while q.__class__ is PAs:
                q = q.pat
            return q.__class__ is PWild or (q.__class__ is PBind and self.pat_family(q) is None)
        for col in range(width):
            live = [r[col] for r in rows if not wild(r[col])]
            if not any(q.__class__ in (PLit, PRange) for q in live):
                continue
            lo_dom, hi_dom, is_bool = doms[col]
            if any(q.__class__ not in (PLit, PRange) for q in live):
                raise self._Bail()                       # integer ranges beside other patterns in one column
            spans = [self.int_range_of(q) for q in live]
            cuts = set()
            for a, b in spans:
                if a is not None and (lo_dom is None or a > lo_dom) and (hi_dom is None or a <= hi_dom):
                    cuts.add(a)
                if b is not None and (lo_dom is None or b + 1 > lo_dom) and (hi_dom is None or b + 1 <= hi_dom):
                    cuts.add(b + 1)
            if lo_dom is not None:
                cuts.add(lo_dom)
            cuts = sorted(cuts)
            segs, prev = [], None
            for c in cuts:
                if prev is None:
                    if lo_dom is None:
                        segs.append((None, c - 1))
                else:
                    segs.append((prev, c - 1))
                prev = c
            if prev is None:
                segs.append((None, None))
            else:
                segs.append((prev, hi_dom))
            for a, b in segs:
                nrows = []
                for r in rows:
                    if wild(r[col]):
                        nrows.append(r)
                        continue
                    ra, rb = self.int_range_of(r[col])
                    inside = (ra is None or (a is not None and a >= ra)) and (rb is None or (b is not None and b <= rb))
                    if inside:
                        nr = list(r)
                        nr[col] = PWild()
                        nrows.append(nr)
                w = self.split_witness(nrows, doms, width)
                if w is not None:
                    w[col] = self.seg_text(a, b, is_bool)
                    return w
            return None
        return self.cover_witness(rows, width)

    def seg_text(self, a, b, is_bool=False):
        if is_bool:
            return "true" if a == 1 else "false"
        if a is None and b is None:
            return "_"
        if a is None:
            return f"..{b}"
        if b is None:
            return f"{a}.."
        return str(a) if a == b else f"{a}..{b}"

    def tuple_ranges(self, n, st):
        """A `when` on a tuple whose columns hold integer ranges: checked column by column (split_witness), and True when it was
        handled here. A column of another type, or a pattern in a column the check can't read, leaves it to the old check."""
        if not (st.__class__ is tuple and st[0] == "tup" and st[1].__class__ is tuple and len(st[1]) >= 1):
            return False
        width = len(st[1])
        doms = []
        for t in st[1]:
            if t == "Int":
                doms.append((None, None, False))
            elif t == "Bool":
                doms.append((0, 1, True))
            elif t.__class__ is tuple and len(t) == 3 and t[0] == "bounded":
                doms.append((t[1], t[2], False))
            else:
                doms.append(None)
        rows, ranged = [], False
        for a in n.arms:
            if a.guard is not None:
                continue
            for p in a.pats or []:
                q = p
                while q.__class__ is PAs:
                    q = q.pat
                if q.__class__ is PTuple and len(q.items or []) == width and not any(x.__class__ is PRest for _l, x in q.items or []):
                    items = [x for _l, x in q.items]
                elif q.__class__ in (PWild, PBind) and self.pat_family(q) is None:
                    items = [PWild()] * width
                else:
                    return False
                if any(x.__class__ in (PLit, PRange) for x in items):
                    ranged = True
                rows.append(items)
        if not ranged:
            return False
        for j, d in enumerate(doms):
            if d is None and any(r[j].__class__ in (PLit, PRange) for r in rows):
                return False
        try:
            w = self.split_witness(rows, [d if d is not None else (None, None, False) for d in doms], width)
        except (self._Bail, AttributeError, KeyError, StopIteration):
            return True
        if w is not None:
            self.err(n.line, "`when` does not cover `(" + ", ".join(w) + ")`")
        return True

    def nested_cover(self, n, st=None):
        """The pattern matrix check (nested_matrix). Where it gives up, because a row holds integer ranges, a tuple's columns are
        checked one by one (tuple_ranges)."""
        self._nc_gave_up = False
        self.nested_matrix(n, st)
        if self._nc_gave_up:
            self.tuple_ranges(n, st)

    def nested_matrix(self, n, st=None):
        """`Some(Circle(r))` and `Some(Sq(s))` without `Some(Tri(a))`; `(Circle(r), 1)` without the other numbers: a pattern matrix check."""
        rows = []
        self._elem_ty = st[2][0] if st.__class__ is tuple and st[0] == "app" and st[1] in ("List", "Array") and len(st[2]) == 1 else None
        width = len(st[1]) if st.__class__ is tuple and st[0] == "tup" and not any(x.__class__ is tuple and x and x[0] == "spread" for x in st[1]) else None
        for a in n.arms:
            if a.guard is not None:
                continue
            for p in a.pats or []:
                if width is not None and p.__class__ is PTuple and p.items and p.items[-1][1].__class__ is PRest and not p.items[-1][0] \
                        and len(p.items) - 1 <= width:
                    # `(a, ...rest)` on a tuple of known length: the rest stands for the fields it does not name
                    pre = [(None, q) for _l, q in p.items[:-1]]
                    p = PTuple(pre + [(None, PWild()) for _ in range(width - len(pre))], line=getattr(p, "line", 0))
                rows.append([p])
        if not rows:
            return
        try:
            w = self.cover_witness(rows, 1)
        except self._Bail:
            self._nc_gave_up = True
            return
        except (AttributeError, KeyError, StopIteration):
            return
        if w is not None:
            self.err(n.line, f"`when` does not cover `{w[0]}`")

    def bin_cover(self, n, pats):
        """A `when` of only Bin arms: the arms without literals or field-sized runs, and without a guard, cover byte lengths."""
        iv = []
        for a, p in pats:
            if a.guard is not None:
                continue
            m, open_, ok = 0, False, True
            for e in p.elems:
                if e[0] == "lit":
                    ok = False
                    break
                _t, nm, kind, arg = e
                if kind == "bits":
                    m += arg
                elif kind == "bytes":
                    if arg is None:
                        open_ = True
                    elif isinstance(arg, int):
                        m += 8 * arg
                    else:
                        ok = False
                        break
                else:
                    m += 8 * (1 if kind in ("u8", "i8") else int(kind[1:-2]) // 8)
            if ok:
                iv.append((m // 8, None if open_ else m // 8))
        pos = 0
        for lo, hi in sorted(iv, key=lambda t: t[0]):
            if lo > pos:
                break
            if hi is None:
                return
            pos = max(pos, hi + 1)
        self.err(n.line, f"`when` on bytes does not cover length {pos}: add a `_` arm")

    def bounded_cover(self, n, st, pats):
        lo, hi = st[1], st[2]
        have = set()
        for a, p in pats:
            if a.guard is not None:
                continue
            if p.__class__ is PLit and p.expr.__class__ is IntLit:
                have.add((p.expr.v, p.expr.v))
            elif p.__class__ is PRel:
                k = self.const_int(p.operand)
                if k is None:
                    return
                have.add({">=": (k, hi), ">": (k + 1, hi), "<=": (lo, k), "<": (lo, k - 1)}[p.op])
            elif p.__class__ is PRange and p.step is not None:
                continue                                  # a stepped range skips values, so it covers nothing by itself
            elif p.__class__ is PRange:
                a_, b_ = self.const_int(p.lo) if p.lo else lo, self.const_int(p.hi) if p.hi else hi
                if a_ is None or b_ is None:
                    return
                have.add((a_, b_ if p.incl else b_ - 1))
            else:
                return
        pos = lo
        for a_, b_ in sorted(have):
            if a_ > pos:
                break
            pos = max(pos, b_ + 1)
        if pos <= hi:
            self.err(n.line, f"`when` does not cover `{pos}..{hi}` of `{tshow(st)}`")
