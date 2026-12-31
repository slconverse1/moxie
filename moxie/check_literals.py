"""Literals checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    NOANY,
    SESS,
    Sc,
    Var,
    _is_endpoint,
    copy,
    re,
    shown_name,
    tshow,
    tys,
    units,
)


class LiteralsMixin:

    # ------------------------------------------------------------ walking
    def ev(self, n, sc):
        """Evaluate a node for checking. Returns (type, const) for expressions."""
        if n is None:
            return None, None
        if isinstance(n, (list, tuple)):
            for x in n:
                self.ev(x, sc)
            return None, None
        if not hasattr(n, "_fields"):
            return None, None
        m = getattr(self, "e_" + n.__class__.__name__, None)
        if getattr(n, "line", 0):
            self.cur_line = n.line
            SESS["line"] = n.line
        if m is not None:
            r = m(n, sc)
            if n.__class__ is Pipe or n.__class__ is Call or n.__class__ is Name or n.__class__ is Lambda:
                self.node_ty[id(n)] = r[0] if r else None
                if n.__class__ is Call and r and r[0] is not None and r[0].__class__ is tuple and r[0][0] == "app":
                    self.tag_creation(n, r[0])
            return r if r is not None else (None, None)
        for f in n._fields:
            self.ev(getattr(n, f), sc)
        return None, None

    def t(self, n, sc):
        return self.ev(n, sc)[0]

    # literals

    def e_IntLit(self, n, sc):
        tn = self.SUFFIX_TYPE.get(n.suffix)
        if tn is not None:
            lo, hi = self.FIT[tn]
            if not (n.v <= hi + (1 if lo < 0 else 0)):          # `-128i8` is the literal 128 negated
                self.err(getattr(n, "line", 0) or self.cur_line, f"literal {n.v} does not fit `{tn}`")
        if not n.suffix and n.v > 2**64 - 1:
            self.err(getattr(n, "line", 0) or self.cur_line, f"literal {n.v} does not fit any integer type")
        return ("Float", None) if n.suffix == "f" else ("Int", n.v)

    def e_DurLit(self, n, sc):
        return ("named", "Duration") if "Duration" not in self.tuples and "Duration" not in self.aliases else None, None

    def e_FloatLit(self, n, sc):
        return "Float", None

    def e_DecLit(self, n, sc):
        return "Decimal", None

    def e_StrLit(self, n, sc):
        text = []
        for p in n.parts or []:
            if hasattr(p, "_fields"):
                self.ev(p, sc)
                text = None
            elif text is not None and isinstance(p, str):
                text.append(p)
            else:
                text = None
        return "String", ("".join(text) if text is not None else None)

    def no_show(self, t, depth=0):
        """The name of a declared tuple or enum inside type `t` that cannot be printed (no `deriving show`, no `impl Show`, no method `show`), else None.
        A type the checker cannot work out is never reported."""
        if depth > 6 or t.__class__ is not tuple or not t:
            return None
        if t[0] in ("named", "app") and len(t) > 1 and isinstance(t[1], str):
            nm = t[1]
            decl = self.tuples.get(nm) or self.enums.get(nm)
            if decl is not None and "." not in nm and nm not in self.prelude_type_names() and getattr(decl, "kind", None) != "opaque":
                if "show" in (decl.derivs or []) or "Show" in self.impls.get(nm, ()) or (nm, "show") in self.methods:
                    return None
                return nm
            if t[0] == "app" and len(t) > 2 and t[2].__class__ is tuple and nm in ("List", "Array", "Option", "Result", "Dict", "Set", "Ring"):
                for a in t[2]:
                    r = self.no_show(self.base(a) if a is not None else None, depth + 1)
                    if r:
                        return r
            return None
        if t[0] == "tup" and len(t) > 1 and t[1].__class__ is tuple:
            for a in t[1]:
                r = self.no_show(self.base(a) if a is not None else None, depth + 1)
                if r:
                    return r
        return None

    def check_showable(self, t, line):
        nm = self.no_show(t)
        if nm:
            self.err(line, f"`{nm}` has no text form: add `deriving show` to its declaration (or write `impl Show for {nm}`) to print it")

    def e_Interp(self, n, sc):
        t = self.ev(n.expr, sc)[0]
        self.check_showable(t, n.line if getattr(n, "line", 0) else self.cur_line)
        msg = self.late_method(t, "show", n.line if getattr(n, "line", 0) else self.cur_line)
        if msg:
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, msg)
        mt = re.search(r"([dxXobfeE%n])$", n.spec or "") if isinstance(n.spec, str) else None
        if mt and t in ("String", "Bool", "Char"):
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, f"the format type `{mt.group(1)}` needs a number, but this is a `{t}`")
        if t.__class__ is tuple and t[0] in ("fn", "overloads"):
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, "a function has no text form: call it, or print its result")
        elif t.__class__ is tuple and t[0] == "app" and t[1] == "Stream":
            self.err(n.line if getattr(n, "line", 0) else self.cur_line, "a Stream has no text form: `collect()` it first")
        return None, None

    def e_CharLit(self, n, sc):
        return "Char", None

    def e_BoolLit(self, n, sc):
        return "Bool", None

    def e_UnitLit(self, n, sc):
        return "Unit", None

    # ------------------------------------------------------------ units of measure
    def declare_unit(self, st):
        if st.name in self.unit_dims:
            self.err(st.line, f"the unit `{st.name}` is declared twice")
            return
        if st.text is None:
            self.unit_dims[st.name] = ((st.name, 1),)
            self.unit_scale[st.name] = 1
            self.failed_units().add(st.name)
            return
        lead, rest = units.split_scale(st.text)
        pairs = units.parse_text(rest)
        d = self.dims_of(pairs, st.line) if pairs else None
        if d is None:
            if not pairs:
                self.err(st.line, f"`unit {st.name} = {st.text}` is not a unit expression: write units joined by `*` and `/`, with `^2` for a power (`kg * m / s^2`), "
                                  f"or a number and a unit for a scaled unit (`km = 1000 m`)")
            self.failed_units().add(st.name)
            return
        if lead is not None and not d:
            self.err(st.line, f"`unit {st.name} = {st.text}` has no unit after the number: write what it is a multiple of, such as `1000 m`")
            self.failed_units().add(st.name)
            return
        self.unit_dims[st.name] = d
        self.unit_scale[st.name] = units.decl_scale(st.text, self.unit_scale)

    def failed_units(self):
        """Names whose `unit` declaration has an error: later uses of them are not reported again."""
        return self.__dict__.setdefault("_failed_units", set())

    def dims_of(self, pairs, line):
        """The dimension of [(unit, exp)] written in a program, or None (with an error) when a unit is not declared."""
        d = ()
        for nm, e in pairs:
            if nm not in self.unit_dims:
                if nm in self.failed_units():
                    return None                  # its declaration has an error, which is already reported
                self.err(line, f"`{nm}` is not a unit: declare it first with `unit {nm}`")
                return None
            d = units.mul(d, units.power(self.unit_dims[nm], e))
        return d

    def qty_type(self, base, dims):
        return (base if not dims else ("qty", base, dims))

    def e_QtyLit(self, n, sc):
        t = self.ev(n.num, sc)[0]
        pairs = units.parse_text(n.text)
        d = self.dims_of(pairs, n.line) if pairs else None
        if d is None or t is None:
            return None, None
        if t == "Int" and self.whole_scale_error(pairs, n.text, n.line):
            return None, None
        return self.qty_type(t, d), None

    def e_QtyIn(self, n, sc):
        t = self.ev(n.e, sc)[0]
        pairs = units.parse_text(n.text)
        d = self.dims_of(pairs, n.line) if pairs else None
        if d is None or t is None:
            return None, None
        if not (t.__class__ is tuple and t[0] == "qty"):
            self.err(n.line, f"`in {n.text}` needs a quantity on its left, found `{tshow(t)}`" + ("" if t not in ("Int", "Float") else ": give it a unit first, such as `2.0 m`"))
            return None, None
        if t[2] != d:
            self.err(n.line, f"cannot write `{tshow(t)}` in `{n.text}`: they are not the same kind of quantity (`{tshow(t)}` and `{tshow(self.qty_type(t[1], d))}`)")
            return None, None
        return ("Int" if t[1] == "Int" and n.scale == 1 else "Float"), None

    def whole_scale_error(self, pairs, text, line):
        """An integer amount of a unit that is not a whole number of base units (`3 mile`, `Int[mile]`) cannot be stored exactly."""
        sc = units.scale_of(pairs, self.unit_scale)
        if isinstance(sc, float) and sc != int(sc) or isinstance(sc, float) and sc < 1 and sc != 1:
            self.err(line, f"`{text}` is not a whole number of its base unit, so an `Int` amount of it can't be stored exactly: write the amount as a `Double` (`3.0 {text}`)")
            return True
        return False

    def qty_parts(self, t):
        """(base, dims) of a type that is a quantity, a plain number (dims ()), or None for anything else."""
        t = self.base(t)
        if t.__class__ is tuple and t and t[0] == "qty":
            return t[1], t[2]
        if t in ("Int", "Float"):
            return t, ()
        return None

    def unit_op(self, n, a, b):
        """Arithmetic and comparison where a side is a quantity.  NOANY when neither side is."""
        qa = a.__class__ is tuple and a[0] == "qty"
        qb = b.__class__ is tuple and b[0] == "qty"
        if not (qa or qb):
            return NOANY
        op = n.op
        pa, pb = self.qty_parts(a), self.qty_parts(b)
        if pa is None or pb is None:
            self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`")
            return None, None
        (ba, da), (bb, db) = pa, pb
        base = "Float" if "Float" in (ba, bb) else "Int"
        sd = lambda d: tys.show_dims(d) if d else "no unit"
        if op in ("==", "!=", "<", ">", "<=", ">="):
            if da != db:
                self.err(n.line, f"cannot compare `{tshow(a)}` and `{tshow(b)}`: one is in {sd(da)} and the other in {sd(db)}")
            return "Bool", None
        if op in ("+", "-", "%"):
            if da != db:
                word = {"+": "add", "-": "subtract", "%": "take the remainder of"}[op]
                self.err(n.line, f"cannot {word} `{tshow(a)}` and `{tshow(b)}`: the units differ ({sd(da)} and {sd(db)})"
                         + ("; give a plain number its unit first, such as `2.0 m`" if not da or not db else ""))
                return None, None
            return self.qty_type(base, da), None
        if op == "*":
            return self.qty_type(base, units.mul(da, db)), None
        if op == "/":
            return self.qty_type(base, units.div(da, db)), None
        self.err(n.line, f"cannot apply `{op}` to `{tshow(a)}` and `{tshow(b)}`")
        return None, None

    def e_KwLit(self, n, sc):
        return None, None

    def e_Name(self, n, sc):
        v = sc.find(n.name)
        fd = self.pack_decl_named(n.name) if v is None else None
        if fd is not None and self.pack_index(fd) is not None:
            self.err(n.line, f"`{n.name}` takes a pack of arguments, so it can only be called, not passed as a value: call it with its arguments")
        if v is not None:
            if SESS["on"] and _is_endpoint(v.ty) and id(n) not in self.sess_first:
                SESS["escaped"].add(v)            # used other than as the first argument of a session step: handed on, so not reported as dropped
            if v in self.moved:
                self.err(n.line, f"use of moved value `{n.name}` (moved at line {self.moved[v]})")
            if v in self.union_vars:
                return ("unionv", " | ".join(self.union_vars[v])), None
            return v.ty, None
        if n.name in self.overloads:
            return self.overload_value(n), None
        ft = self.fn_value_type(n.name)
        if ft is not None:
            return ft + ((),), None            # a function name captures nothing: the empty layout
        bt = self.builtin_value_type(n.name)
        if bt is not None:
            return bt, None
        if n.name == "self" and not getattr(self, "method_has_self", False):
            self.err(n.line, "`self` is used in a function that declares no `self` parameter: write `self` as the first parameter, "
                             "as in `fn sum(self) Int`, or don't use it")
            return None, None
        owner = getattr(self, "recv_tuple", None) or getattr(self, "impl_ty", None)
        if getattr(self, "method_has_self", False) and owner in self.tuples:
            # a bare name with no local or parameter of that name is a field of `self`; a parameter or local of the same name shadows it, and then the field needs `self.`
            fd = next((f for f in self.tuples[owner].fields or [] if f.name == n.name), None)
            if fd is not None:
                return (self.ty_of_type(fd.type) if not getattr(self.tuples[owner], "tparams", None) else None), None
        if getattr(self, "impl_ty", None) in self.tuples and getattr(self, "method_ref", None) is not None and not getattr(self, "method_has_self", False):
            fd = next((f for f in self.tuples[self.impl_ty].fields or [] if f.name == n.name), None)
            if fd is not None:
                self.err(n.line, f"`{n.name}` is a field of `{self.impl_ty}`, but this function declares no `self`: write `self.{n.name}`, "
                                 f"or add `self` as the first parameter")
                return None, None
        case_t = self.bare_case_type(n, sc)
        if case_t is not None:
            return case_t, None              # `Red` is a `Color`; `Wrap` is the `Mode[Int]` it states, so a use is checked
        if n.name in self.globals or n.name in self.prelude or sc.open:
            return None, None
        self.err(n.line, f"undefined name `{n.name}`")
        return None, None

    def builtin_value_type(self, name):
        """A builtin used as a value (`apply(abs, 3)`): its function type, or ("overloads", types) when it has several forms; else None."""
        if name in self.fns or name in self.tuples or name in self.enums or name in self.aliases or name in self.globals \
                or name not in self.load_sigs() or self.sig_mode:
            return None
        forms = []
        for keep, ps, ret in ((sg[0], sg[1], sg[2]) for sg in self.load_sigs()[name]):
            if ret is None or any(p is None for p in ps):
                return None
            forms.append(("fn", tuple(ps) or ("Unit",), ret))
        if not forms:
            return None
        return forms[0] if len(forms) == 1 else ("overloads", name, tuple(forms))

    def overload_value(self, n):
        """An overloaded name used as a value: the one method whose parameter and result types are those of the function type it is
        used at (passed where a function is expected). Anything else is an error that names the methods."""
        exp = self.lam_expect
        self.lam_expect = None
        decls = self.overloads[n.name]
        lines = "".join(f"\n    {shown_name(fd.name)}   line {fd.line}" for fd in decls)
        if exp is None or exp[0] != "fn":
            self.err(n.line, f"`{n.name}` has {len(decls)} methods, and as a value it is picked by the function type it is used at: "
                             f"pass it where a function is expected, or call it\n  methods of `{n.name}`:{lines}")
            return None, None
        want = [tshow(t) for t in exp[1]]
        fits = [fd for fd in decls if len(fd.params or []) == len(want)
                and all(tshow(self.ty_of_type(p.type)) == w for p, w in zip(fd.params or [], want))
                and tshow(self.ty_of_type(fd.ret)) == tshow(exp[2])]
        if len(fits) != 1:
            self.err(n.line, f"no method of `{n.name}` has the function type it is used at ({', '.join(want)}) -> {tshow(exp[2])}"
                             f"\n  methods of `{n.name}`:{lines}")
            return None, None
        n.name = fits[0].name
        ft = self.fn_value_type(n.name)
        return (ft + ((),)) if ft is not None else None

    def fn_value_type(self, name):
        """The function type of a declared function used as a value (`traverse(half, xs)`): only a plain one, with one declaration,
        no type parameters, and ordinary parameters; anything else stays unknown."""
        decls = self.fns.get(name)
        if not decls or len(decls) != 1:
            return None
        d = decls[0]
        if d.__class__ is not FnDecl or d.ret is None or name in self.tuples or name in self.enums \
                or any(tp.holes for tp in d.tparams or []):
            return None
        ps = d.params or []
        if any(getattr(p, "mod", None) or getattr(p, "variadic", None) or getattr(p, "default", None) is not None
               or getattr(p, "type", None) is None for p in ps):
            return None
        keep = {tp.name for tp in d.tparams or []} or None          # a generic function's own type parameters stay parameters
        pts = tuple(self.fn_param_ty(p.type, 0, keep) for p in ps) or ("Unit",)      # `() -> T` is written with one Unit parameter, as in the signature table
        ret = self.fn_param_ty(d.ret, 0, keep)          # an `any I` result is the checker's `any` type, as an `any I` parameter is
        if ret is None:
            return None
        return ("fn", pts, ret)

    def gimme_var(self, n, sc, write):
        """`name@N`: the N-th enclosing block that binds `name`, counting from the current block and skipping its own binding.
        `name@label`: the nearest binding of `name` outside the loop or `do` labeled `#label`; it becomes the number it stands for."""
        if n.n == "*":
            # `name@`: the module-level name, whatever the blocks in between bind
            v = self.top.vars.get(n.name) if getattr(self, "top", None) is not None else None
            if v is None and (n.name in self.globals or n.name in self.consts):
                return None
            if v is None:
                self.err(n.line, f"`{n.name}@`: no module-level `{n.name}`")
            return v
        if isinstance(n.n, str):
            # `name@label`: a local of the nearest enclosing scope labeled `label`, looked up downward; it is not walked upward
            s_ = sc
            while s_ is not None:
                if s_.label == n.n:
                    v = s_.vars.get(n.name)
                    if v is None and getattr(s_, "body", None) is not None:
                        v = s_.body.vars.get(n.name)     # a function's locals are in its body block
                    if v is None:
                        self.err(n.line, f"`{n.name}@{n.n}`: `{n.name}` is not a local of the scope labeled `{n.n}`")
                    return v
                s_ = s_.parent
            self.err(n.line, f"`{n.name}@{n.n}`: no enclosing scope is labeled `{n.n}:`")
            return None
        s_ = sc
        first = True
        count = 0
        found = None
        by_label = False
        passed = False
        while s_ is not None:
            v = s_.vars.get(n.name)
            if v is not None:
                if first and s_ is sc:
                    pass                                # the current block's own binding is skipped
                else:
                    count += 1
                    if by_label and passed:
                        found = v
                        n.n = count                     # the interpreter counts layers, so it gets the number
                        break
                    if not by_label and count == n.n:
                        found = v
                        break
            if by_label and s_.label == n.n:
                passed = True
            first = False
            if s_.fnb:
                break                                   # a function or closure is a boundary: `name@N` does not reach out of it
            s_ = s_.parent
        if found is None:
            if by_label and not passed:
                self.err(n.line, f"`{n.name}@{n.n}`: no enclosing loop or `do` is labeled `#{n.n}`")
                return None
            if (n.name in self.globals or n.name in self.consts) and getattr(self, "cur_fn", None) is None and not by_label:
                return None                             # a module-level name is an outer binding too, but a function is a boundary
            self.err(n.line, f"`{n.name}@{n.n}`: no enclosing block binds `{n.name}`" + (" that far out" if count else "" if not by_label else " outside `#" + str(n.n) + "`"))
            return None
        return found

    def e_Carry(self, n, sc):
        """`in total, count` as a block's first line: each name becomes a local that starts as the outer binding's value."""
        import copy
        for it in n.items:
            if it.n is None:
                v = sc.parent.find(it.name) if sc.parent is not None else None
                if v is None and not (it.name in self.globals or it.name in self.consts):
                    self.err(it.line, f"no outer `{it.name}` to start from: `{it.name}` has to be bound before this block (or drop it from the first line)")
                    continue
            else:
                probe = Gimme(it.n, it.name, line=it.line)
                v = self.gimme_var(probe, Sc(sc), False)
                if v is None and not (it.name in self.globals or it.name in self.consts):
                    continue                              # the error is already reported
                pass                                  # a label stays a name: the interpreter finds the scope by it
            sc.vars[it.name] = copy.copy(v) if v is not None else Var(None)
            sc.carried = getattr(sc, "carried", set()) | {it.name}      # a copy of an outer name (C3 checks its growth)
        return None, None

    def e_Gimme(self, n, sc):
        self.gimme_var(n, sc, False)
        return None, None

    def e_Unary(self, n, sc):
        if n.op == "not":                    # `is` bindings under `not` are not visible (spec: `is`)
            t, c = self.with_is_hidden(True, lambda: self.ev(n.e, sc))
        else:
            t, c = self.ev(n.e, sc)
        if n.op == "-" and t.__class__ is tuple and t[0] == "unionv":
            self.err(n.line, f"`-` can't take `{t[1]}`: test which member it is first (`if x is T` or a `when`)")
            return None, None
        if n.op == "-" and t is not None and t not in INTS and t not in ("Float", "Decimal") \
                and not (t.__class__ is tuple and t[0] in ("bounded", "lit", "param", "rigid", "named", "pvar", "bound", "app", "tup", "qty")) \
                and t.__class__ is str:
            self.err(n.line, f"`-` needs a number, found `{tshow(t)}`")
            return None, None
        if n.op == "-" and t.__class__ is tuple and t[0] == "qty":
            return t, None
        if n.op == "-" and c is not None and isinstance(c, (int, float)) and not isinstance(c, bool):
            return t, -c
        if n.op == "~" and t is not None and ((t.__class__ is str and t not in INTS) or (t.__class__ is tuple and t[0] in ("fn", "tup"))):
            self.err(n.line, f"`~` needs an integer, found `{tshow(t)}` (`~` is bitwise not; function composition is `~>`)")
            return None, None
        if n.op == "not":
            if t is not None and t != "Bool":
                self.err(n.line, f"`not` needs a `Bool`, found `{tshow(t)}`")
            return "Bool", None
        return t if t in ("Int", "Float") else None, None

    def e_AndE(self, n, sc):
        return self.bool_op(n, sc, "and", True)

    def e_OrE(self, n, sc):
        return self.bool_op(n, sc, "or", False)

    def bool_op(self, n, sc, word, truth):
        """`a and b`: `b` runs only when `a` is true, so `a is T and b` narrows `b`; `a or b`: `b` runs only when `a` is false."""
        # `is` bindings are visible under `and` only; under `or` (and `not`) they are not bound at all
        for x in (n.l, n.r):
            if x is n.r:
                rsc, paths = self.apply_facts(sc, self.fact_set(n.l, sc, truth))
                t = self.with_is_hidden(not truth, lambda: self.eval_with_paths(paths, lambda: self.t(x, rsc)))
            else:
                t = self.with_is_hidden(not truth, lambda: self.t(x, sc))
            if t is not None and t != "Bool":
                self.err(n.line, f"`{word}` needs `Bool` operands, found `{tshow(t)}`")
        return "Bool", None

    def with_is_hidden(self, hidden, fn):
        """Run `fn` with `is` bindings hidden (or shown again), restoring the setting after."""
        old = getattr(self, "hide_is", False)
        self.hide_is = hidden
        try:
            return fn()
        finally:
            self.hide_is = old

    def e_InOp(self, n, sc):
        lt = self.ev(n.l, sc)[0]
        rt = self.ev(n.r, sc)[0]
        # `x in s` on a Set, List, Array or DLList: the value must be the element type (numbers may mix, as in `+`)
        if rt.__class__ is tuple and len(rt) == 3 and rt[0] == "app" and rt[1] in ("Set", "List", "Array", "DLList") \
                and rt[2].__class__ is tuple and len(rt[2]) == 1:
            elem = rt[2][0]
            plain = ("Int", "Float", "String", "Char", "Bool")
            if lt in plain and elem in plain and lt != elem and not (lt in ("Int", "Float") and elem in ("Int", "Float")):
                self.err(n.line, f"`in` looks for a `{lt}` in a `{rt[1]}[{elem}]`: the elements are `{elem}`, so the value has to be one too")
        if lt is None or rt is None:
            return None, None          # an operand that failed to check: the test's type is unknown, so no second error follows from it
        return "Bool", None
