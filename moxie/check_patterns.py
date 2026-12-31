"""Patterns checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    INTS,
    Var,
    rxtype,
    tshow,
    tys,
)


class PatternsMixin:

    def layout_hint(self, exp, act):
        """Why two function types that print alike differ: one is written with a capture layout."""
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == act[0] == "fn" and len(exp) > 3 and len(act) > 3 and exp[3] != act[3]:
            if exp[3] and not act[3]:
                return f" (this function captures nothing, but the type is written `with ({', '.join(exp[3])})`)"
            if act[3] and not exp[3]:
                return f" (this closure captures ({', '.join(act[3])}), but the type has no `with`)"
        return ""

    # ------------------------------------------------------------ patterns
    def pat_names(self, p, out=None):
        out = [] if out is None else out
        if p is None:
            return out
        c = p.__class__
        if c is PBind:
            out.append(p.name)
        elif c is PAs:
            out.append(p.name)
            self.pat_names(p.pat, out)
        elif c is PRest:
            if p.name:
                out.append(p.name)
        elif c is PTuple:
            for _, q in p.items or []:
                self.pat_names(q, out)
        elif c is PCon:
            for _, q in p.args or []:
                self.pat_names(q, out)
        elif c is PBin:
            out.extend(e[1] for e in p.elems if e[0] == "field" and e[1])
        elif c is PStr:
            out.extend(x[0] for x in p.parts if not isinstance(x, str) and x[0] != "_")
        elif c is PTyped:
            self.pat_names(p.pat, out)
        return out

    def bind_pat(self, p, sc, ty=None, res=False):
        names = self.pat_names(p)
        for nm in names:
            sc.vars[nm] = Var(ty if p.__class__ is PBind else None, res, self.loop_depth)
        # `rx, tx = Chan[Int][1]()`, `Ok(x)` against a `Result`, `Circle(r)` against a `Shape`: each name gets the type of its place
        # in a value whose shape is known
        self.type_pat(p, sc, ty, res)

    def rec_decl(self, p):
        """The `pattern fn` a constructor pattern names, else None (a case or type of the same name wins)."""
        if p.__class__ is not PCon or len(p.path) != 1 or p.path[0] not in self.recs:
            return None
        nm = p.path[0]
        if nm in self.cases or nm in self.tuples or nm in self.enums or nm in self.aliases:
            return None
        return self.recs[nm]

    def has_rec(self, p):
        """True when the pattern calls a `pattern fn` anywhere: such a pattern can fail for any value, so it never covers a case."""
        c = p.__class__
        if c is PCon:
            return self.rec_decl(p) is not None or any(self.has_rec(q) for _l, q in p.args or [])
        if c is PAs or c is PTyped:
            return self.has_rec(p.pat)
        if c is PTuple:
            return any(self.has_rec(q) for _l, q in p.items or [])
        return False

    def int_wt(self, e, sc):
        """The written sized-integer type (`Int8`) an expression made of such variables and constants has, else None."""
        c = e.__class__
        if c is Name:
            v = sc.find(e.name)
            return v.inttype if v is not None and v.inttype else (tys.twt(v.ty) if v is not None else None)
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.int_wt(e.l, sc), self.int_wt(e.r, sc)
            return a or b
        if c is Unary and e.op == "-":
            return self.int_wt(e.e, sc)
        if c is IntLit and e.suffix in self.SUFFIX_TYPE:
            return self.SUFFIX_TYPE[e.suffix]
        if c is Field:
            td = self.wt_tuple_decl(e.obj, sc)
            for f in (td.fields if td is not None else None) or []:
                if f.name == e.name:
                    return self.written_int(f.type)
            return None
        if c is Call and e.fn.__class__ is Name and sc.find(e.fn.name) is None:
            ds = self.fns.get(e.fn.name)
            if ds and len(ds) == 1 and ds[0].ret is not None:
                return self.written_int(ds[0].ret)
            return None
        if c is Call and e.fn.__class__ is Name and len(e.args or []) == 1:
            v = sc.find(e.fn.name)
            return v.elwt if v is not None and v.elwt else None          # `xs(i)` of a `List[Int8]`
        return None

    def big_key(self, t):
        """The width key of a written `BigInt[n]` with a constant `n` (`BigInt[128]`), registered with its range the way `Int8` is;
        None for a `BigInt` with no width or a width that is not a constant, which the checker treats as `Int`."""
        if t.__class__ is not TName or t.path != ["BigInt"] or not t.groups or not t.groups[0]:
            return None
        x = t.groups[0][0] if isinstance(t.groups[0], list) else t.groups[0]
        if x.__class__ is not TExpr:
            return None
        bits = self.const_int(x.expr)
        if bits is None or bits <= 0 or bits % 64:
            return None
        k = "BigInt[%d]" % bits
        self.INTW.setdefault(k, (True, bits))
        self.FIT.setdefault(k, (-2 ** (bits - 1), 2 ** (bits - 1) - 1))
        return k

    def written_int(self, t):
        bk = self.big_key(t)
        if bk is not None:
            return bk
        if t.__class__ is TName and len(t.path) == 1 and not t.groups and t.path[0] in self.INTW \
                and t.path[0] not in self.tuples and t.path[0] not in self.aliases:
            return t.path[0]
        return None

    def elem_wt_of(self, t):
        """The written integer element type of `List[Int8]`, `Array[UInt8]`, `Ring[Int16]`, else None."""
        if t.__class__ is TName and len(t.path) == 1 and t.path[0] in ("List", "Array", "Ring") and t.groups and t.groups[0] \
                and len(t.groups[0]) == 1 and t.path[0] not in self.tuples and t.path[0] not in self.aliases:
            return self.written_int(t.groups[0][0])
        return None

    def wt_tuple_decl(self, e, sc):
        """The declaration of the tuple type a variable (or a field of one) has, when it is a written, non-generic tuple type."""
        if e.__class__ is Name:
            v = sc.find(e.name)
            ty = v.ty if v is not None else None
            name = ty[1] if ty.__class__ is tuple and len(ty) == 2 and ty[0] == "named" else None
        elif e.__class__ is Field:
            td = self.wt_tuple_decl(e.obj, sc)
            f = next((f for f in (td.fields if td is not None else None) or [] if f.name == e.name), None)
            name = f.type.path[0] if f is not None and f.type.__class__ is TName and len(f.type.path) == 1 and not f.type.groups else None
        else:
            return None
        td = self.tuples.get(name) if name else None
        return td if td is not None and not td.tparams else None

    # (signed, bits) of each sized integer type the checker tracks

    def int_fits(self, a, b):
        """Does every value of the integer type `a` fit in the integer type `b`?  (`Double` is the name `Double`.)"""
        if a == b:
            return True
        sa, ba = self.INTW[a]
        if b == "Double":
            return ba <= 32
        sb, bb = self.INTW[b]
        return (sa == sb and bb >= ba) or (not sa and sb and bb > ba)

    def width_assign(self, expr, sc, tnode, line, act=None):
        """A sized integer given to a place of another written width (`e Int8 = d` with `d Int16`, a `UInt8` passed as `Int8`): the same
        fits rule as arithmetic.  True when the value is settled here (fits a `Double`, or reported), so the caller skips the general check."""
        if tnode.__class__ is not TName or len(tnode.path) != 1 or tnode.path[0] in self.tuples or tnode.path[0] in self.aliases:
            return False
        w = self.int_wt(expr, sc) or tys.twt(act)
        if w is None or w not in self.INTW:
            return False
        if tnode.path[0] == "BigInt":
            want = self.big_key(tnode)
            if want is None:
                return False
        elif tnode.groups:
            return False
        else:
            want = tnode.path[0]
        if want in ("Double", "Float"):
            return want == "Double" and self.int_fits(w, "Double")
        if want not in self.INTW:
            return False
        self._csc = sc
        if self.int_fits(w, want) or self.int_literal(expr) is not None:      # a written constant that fits; a field or name with a known value is still typed by its width
            return False
        self.err(line, f"`{w}` does not convert to `{want}`: not every `{w}` fits, so write `cast[{want}](x)` (or `try_cast[{want}](x)` to check)")
        return True

    def check_num_mix(self, n, sc, lt, rt, a, b):
        """Mixed numbers: a value converts implicitly only when every value of its type fits the other side's type (Spec 3), so `Int8 + Int16`
        is an `Int16`, while `Int8 + UInt8`, `Int64 + UInt64` and `Int + Double` need a `cast`.  A literal takes the other side's type.
        Returns True after reporting an error."""
        if a not in ("Int", "Float") or b not in ("Int", "Float"):
            return False
        wl, wr = self.int_wt(n.l, sc) or tys.twt(lt), self.int_wt(n.r, sc) or tys.twt(rt)
        self._csc = sc
        lit = lambda x: x.__class__ is IntLit and not x.suffix or (x.__class__ is Unary and x.e.__class__ is IntLit and not x.e.suffix)
        if a == "Int" and b == "Int":
            if wl and wr and wl != wr and not (self.int_fits(wl, wr) or self.int_fits(wr, wl)):
                self.err(n.line, f"cannot apply `{n.op}` to `{wl}` and `{wr}`: neither type holds every value of the other, so convert one on purpose "
                                 f"with `cast` (to `{wl}`, `{wr}`, or a type that holds both)")
                return True
            return False
        if {a, b} == {"Int", "Float"}:
            ix, it, w = (n.l, lt, wl) if a == "Int" else (n.r, rt, wr)
            cv = self.const_int(ix) if ix.__class__ is not Name else None
            if lit(ix) or cv is not None:
                # a written integer that every Double holds exactly (|v| <= 2**53) widens; a larger one must be cast
                if cv is None or abs(cv) <= 2 ** 53:
                    return False
                self.err(n.line, f"cannot apply `{n.op}` to the literal {cv} and `Double`: it does not fit a `Double` exactly, "
                                 f"so convert on purpose (`cast[Double](...)`)")
                return True
            if it.__class__ is tuple and it[0] == "bounded":
                return False
            if w is not None and self.int_fits(w, "Double"):
                return False
            self.err(n.line, f"cannot apply `{n.op}` to `{tshow('Int' if w is None else w)}` and `Double`: an integer this wide does not fit a `Double` exactly, "
                             f"so convert on purpose (`cast[Double](x)`)")
            return True
        return False

    def rec_lit_check(self, q, t, line, nm):
        """A literal written where `pattern fn` `nm` finds a value of another scalar type can never match: `Matches("(?<n:Int>\\d+)", "x")`."""
        lit_ty = {IntLit: "Int", FloatLit: "Float", StrLit: "String", BoolLit: "Bool", CharLit: "Char"}
        if q.__class__ is PLit and t in self.SCAL:
            got = lit_ty.get(q.expr.__class__)
            if got is not None and got != t and not (t in ("Float", "Decimal") and got == "Int") and not (t in INTS and got == "Int"):
                self.err(line, f"the pattern `{nm}` finds a `{tshow(t)}` here, but a `{got}` is written: it can never match")
        elif q.__class__ is PTuple and t.__class__ is tuple and t[0] == "tup" and len(q.items or []) == len(t[1]):
            for (_l, x), y in zip(q.items, t[1]):
                self.rec_lit_check(x, y, line, nm)

    def rx_payload(self, fd, ps, items, line):
        """The regex package's `Matches("(?<y:Int>\\d+)-(\\w+)", (y, w))`: a regex written as a string literal is read here, so the patterns after it
        get the types its groups declare (`Int`, `Float`, `Bool`, else `String`; `Option` of that for a group that may not take part).
        Gives `(payload type, group count)`, or None when this call is not that form."""
        if fd.name not in self.rx_names:
            return None
        q = items[0] if items else None
        if q.__class__ is not PLit or q.expr.__class__ is not StrLit or any(not isinstance(x, str) for x in q.expr.parts):
            return None
        try:
            gs = rxtype.groups("".join(q.expr.parts))
        except rxtype.RxError as e:
            self.err(line, str(e))
            return (None, -1)
        ts = []
        for _name, kind, optional in gs:
            ts.append(("app", "Option", (kind,)) if optional else kind)
        names = [g[0] for g in gs]
        if not ts:
            return (None, 0)
        if len(ts) == 1:
            return (ts[0], 1)
        if all(names):
            return (("tup", tuple(ts), tuple(names)), len(ts))
        return (("tup", tuple(ts)), len(ts))

    def type_rec(self, p, sc, ty, res):
        """`Num(n)` where `Num` is a `pattern fn`: its leading arguments are values, the matched value has the type of its last parameter,
        and the patterns after the arguments match the payload of the `Option` it returns."""
        fd = self.rec_decl(p)
        ps = list(fd.params or [])
        lead = len(ps) - 1
        line = getattr(p, "line", 0) or self.cur_line
        items = [q for _l, q in (p.args or [])]
        first = min((c_.line for c_ in self.fns.get(fd.name, [fd]) if getattr(c_, "line", 0)), default=fd.line)
        if self.order_lines and line and first > line:
            self.err(line, f"the pattern `{fd.name}` is declared below this use (line {first}): a `pattern fn` must be declared above the code that uses it, "
                           f"like any function")
        if len(items) < lead:
            self.err(line, f"the pattern `{fd.name}` takes {lead} argument{'s' if lead != 1 else ''} before the patterns for what it finds "
                           f"(`{', '.join(q.name for q in ps[:lead])}`), but {len(items)} {'is' if len(items) == 1 else 'are'} written")
            return
        lit_ty = {IntLit: "Int", FloatLit: "Float", StrLit: "String", BoolLit: "Bool", CharLit: "Char"}
        for prm, q in zip(ps[:lead], items):
            if q.__class__ is PPin:
                continue
            if q.__class__ is not PLit:
                self.err(line, f"an argument of the pattern `{fd.name}` is a value: write a literal or `^name`, not a pattern for `{prm.name}`")
                continue
            want, got = self.ty_of_type(prm.type) if prm.type is not None else None, lit_ty.get(q.expr.__class__)
            if want in self.SCAL and got in self.SCAL and want != got and not (want in ("Float", "Decimal") and got == "Int"):
                self.err(line, f"the pattern `{fd.name}` takes a `{tshow(want)}` for `{prm.name}`, but `{tshow(got)}` is written")
        subject = self.ty_of_type(ps[-1].type) if ps[-1].type is not None and not fd.tparams else None
        have = self.base(ty) if ty is not None else None
        if subject in self.SCAL and have in self.SCAL and subject != have and not (subject in ("Float", "Decimal") and have == "Int"):
            self.err(line, f"the pattern `{fd.name}` matches a `{tshow(subject)}`, but the value here is a `{tshow(have)}`")
        payload = None
        rt = self.ty_of_type(fd.ret) if fd.ret is not None and not fd.tparams else None
        if rt.__class__ is tuple and rt[0] == "app" and rt[1] == "Option" and len(rt[2]) == 1:
            payload = rt[2][0]
        rx = self.rx_payload(fd, ps, items, line)
        if rx is not None:
            payload, ngroups = rx
            if ngroups == 0 and len(items) > lead:
                self.err(line, f"the regex in `{fd.name}` has no groups, so there is nothing to match: write `{fd.name}(\"...\")` with no pattern after it")
                return
            r0 = items[lead] if len(items) == lead + 1 else None
            if ngroups >= 1 and r0.__class__ is PTuple and len(r0.items or []) != ngroups and not any(q.__class__ is PRest for _l, q in r0.items or []):
                self.err(line, f"the regex in `{fd.name}` has {ngroups} group{'s' if ngroups != 1 else ''}, but the pattern after it has {len(r0.items or [])} names"
                               + (": one group is the value itself, so write the name without parentheses" if ngroups == 1 else ""))
                return
        rest = items[lead:]
        if not rest:
            return
        if len(rest) == 1:
            self.rec_lit_check(rest[0], payload, line, fd.name)
            self.type_pat(rest[0], sc, payload, res)
            return
        if payload.__class__ is tuple and payload[0] == "tup":
            for q, t in zip(rest, payload[1]):
                self.rec_lit_check(q, t, line, fd.name)
            if len(payload[1]) != len(rest):
                self.err(line, f"the pattern `{fd.name}` finds {len(payload[1])} values, but {len(rest)} patterns are written for them")
                return
            for q, t in zip(rest, payload[1]):
                self.type_pat(q, sc, t, res)
        elif payload in self.SCAL or (payload.__class__ is tuple and payload[0] == "app"):
            self.err(line, f"the pattern `{fd.name}` finds one value (`{tshow(payload)}`), but {len(rest)} patterns are written for it")

    def type_pat(self, p, sc, ty, res=False):
        c = p.__class__
        if c is PCon and self.rec_decl(p) is not None:
            self.type_rec(p, sc, ty, res)
            return
        if c is PStr:
            for x in p.parts:
                if not isinstance(x, str) and x[0] != "_":
                    sc.vars[x[0]] = Var({"Int": "Int", "Double": "Float", "Float": "Float", "Bool": "Bool"}.get(x[1], "String"), False, self.loop_depth)
            return
        if ty is None or self.has_unsettled(ty) and not (ty.__class__ is tuple and ty[0] in ("app", "tup", "named")) and not self.mentions_case_rigid(ty):
            return
        if c is PBind:
            sc.vars[p.name] = Var(ty, res, self.loop_depth)
        elif c is PAs:
            sc.vars[p.name] = Var(ty, res, self.loop_depth)
            self.type_pat(p.pat, sc, ty, res)
        elif c is PTyped:
            self.type_pat(p.pat, sc, self.ty_of_type(p.type), res)
        elif c is PTuple:
            items = p.items or []
            if any(l is not None for l, _ in items) and any(q.__class__ is PRest for _, q in items):
                self.type_field_pat(items, self.pat_fields(ty), sc, res, ty)         # `(id: i, ...rest)`
                return
            if any(q.__class__ is PRest for _, q in items):
                self.type_tuple_rest_pat(items, ty, sc, res)           # `(a, ...rest)`
                return
            comps = None
            if ty.__class__ is tuple and ty[0] == "tup" and len(ty[1]) == len(items) \
                    and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ty[1]):
                comps = list(ty[1])
            elif ty.__class__ is tuple and ty[0] == "named" and ty[1] in self.tuples and not self.tuples[ty[1]].tparams:
                fs = self.tuples[ty[1]].fields or []
                if len(fs) == len(items) and not any(getattr(x, "name", None) in (None, "...") for x in fs):
                    comps = [self.ty_of_type(x.type) for x in fs]
            for (_, q), et in zip(items, comps or []):
                self.type_pat(q, sc, et, res)
        elif c is PCon and ty.__class__ is tuple and any(q.__class__ is PRest for _l, q in p.args or []) \
                and len(p.path) == 1 and ty[0] == "named" and ty[1] == p.path[0] and ty[1] in self.tuples:
            self.type_field_pat(p.args or [], self.pat_fields(ty), sc, res, ty)        # `Item(id: i, ...rest)` on a declared tuple
        elif c is PCon and ty.__class__ is tuple and any(q.__class__ is PRest for _l, q in p.args or []) \
                and (self.con_payload(p, ty) or {"_": 0}).keys() != {"_"}:
            pl = self.con_payload(p, ty)                  # `Circle(radius: r, *more)`: the case's fields, as for a tuple
            self.type_field_pat(p.args or [], list(pl.items()), sc, res, ("named", p.path[-1]))
        elif c is PCon and ty.__class__ is tuple:
            fields = self.con_payload(p, ty)
            for i, (lab, q) in enumerate(p.args or []):
                if lab:
                    ft = fields.get(lab) if fields else None
                else:
                    ft = list(fields.values())[i] if fields and i < len(fields) else None
                self.type_pat(q, sc, ft, res)

    def type_tuple_rest_pat(self, items, ty, sc, res):
        """`(a, b, ...rest)` on a tuple of known length: `a` and `b` take the first two field types, and `rest` is the tuple
        of the others (labels kept). On any other type the names are left unbound, as before."""
        pre, rest = items[:-1], items[-1][1]
        if ty.__class__ is tuple and ty[0] == "tup" and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ty[1]) \
                and len(ty[1]) < len(pre):
            self.err(self.cur_line, f"this pattern names {len(pre)} fields before its `...rest`, but the value is a `{tshow(ty)}` with {len(ty[1])}")
            return
        if not (ty.__class__ is tuple and ty[0] == "tup" and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ty[1])):
            return
        ts = list(ty[1])
        labs = list(ty[2]) if len(ty) > 2 and ty[2] else None
        for (_l, q), t in zip(pre, ts):
            self.type_pat(q, sc, t, res)
        if rest.name:
            tl = labs[len(pre):] if labs else []
            tail = ("tup", tuple(ts[len(pre):]), tuple(tl)) if any(x is not None for x in tl) else ("tup", tuple(ts[len(pre):]))
            sc.vars[rest.name] = Var(tail, res, self.loop_depth)

    def pat_fields(self, ty):
        """[(name, type)] of a tuple type with named fields (an anonymous tuple, or a declared non-generic one), else None."""
        if ty.__class__ is tuple and ty[0] == "tup" and len(ty) > 2 and ty[2] and all(isinstance(x, str) and x != "..." for x in ty[2]) \
                and not any(x.__class__ is tuple and x and x[0] == "spread" for x in ty[1]):
            return list(zip(ty[2], ty[1]))
        if ty.__class__ is tuple and ty[0] == "named" and ty[1] in self.tuples and not self.tuples[ty[1]].tparams:
            fs = self.tuples[ty[1]].fields or []
            if fs and not any(getattr(x, "name", None) in (None, "...") for x in fs):
                return [(x.name, self.ty_of_type(x.type)) for x in fs]
        return None

    def type_field_pat(self, args, fields, sc, res, ty):
        """A pattern over named fields with a `...rest`: each label takes its field's type, a name without a label takes the next field,
        and `...rest` is a labeled tuple of the fields left out.  A label the tuple does not have can never match."""
        used, rest = set(), None
        names = [n for n, _t in fields] if fields else None
        for k, (lab, q) in enumerate(args):
            if q.__class__ is PRest:
                rest = q
                continue
            ft = None
            if lab is not None:
                if names is not None and lab not in names:
                    self.err(self.cur_line, f"`{tshow(ty)}` has no field `{lab}` (it has {', '.join('`%s`' % n for n in names)}): this pattern can never match")
                elif names is not None:
                    ft = dict(fields)[lab]
                    used.add(lab)
            elif names is not None and k < len(names):
                ft = fields[k][1]                  # a positional item takes the field at its own position
                used.add(names[k])
            self.type_pat(q, sc, ft, res)
        if rest is not None and rest.name:
            left = [(n, t) for n, t in fields if n not in used] if fields else None
            rt = ("tup", tuple(t for _n, t in left), tuple(n for n, _t in left)) if left is not None and all(t is not None for _n, t in left) else None
            sc.vars[rest.name] = Var(rt, res, self.loop_depth)

    def con_payload(self, p, ty):
        """The payload field types (name -> type) of the constructor pattern `p` against a value of type `ty`, or None when unknown."""
        case = p.path[-1] if p.path else None
        if ty[0] == "app" and ty[1] == "Result" and len(ty[2]) == 2 and case in ("Ok", "Err"):
            return {"_": ty[2][0] if case == "Ok" else ty[2][1]}
        ename = ty[1] if ty[0] in ("named", "app") else None
        ed = self.enums.get(ename) if ename else None
        if ed is None or ename in self.tuples or ename in self.aliases:
            return None
        cs = next((x for x in ed.cases if x.name == case), None)
        if cs is None:
            return None
        flds = [x for x in cs.fields or [] if getattr(x, "name", None) not in (None, "...")]
        if len(flds) != len(cs.fields or []):
            return None
        tps = list(getattr(ed, "tparams", None) or [])
        if ty[0] == "app":
            if len(tps) != len(ty[2]) or any(tp.holes for tp in tps):
                return None
            keep = {tp.name for tp in tps} | self.case_vars(ed, cs)
            bind = {tp.name: a for tp, a in zip(tps, ty[2])}
            if getattr(cs, "ret", None) is not None or self.case_vars(ed, cs):
                bind.update(self.case_env(ed, cs, ty[2]))
            out = {}
            for x in flds:
                ft = self.ty_of_type(x.type, 0, keep)
                out[x.name] = tys.subst(ft, bind) if ft is not None else None
            return out
        if tps:
            return None
        return {x.name: self.ty_of_type(x.type) for x in flds}
