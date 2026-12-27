"""Methods checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    PRELUDE_VALUE_NAMES,
    PRELUDE_VALUE_IMPLS,
    HEAD_IFACE_RULES,
    head_iface_rule,
    BUILTIN_IMPLS,
    DERIV_IFACE,
    INTS,
    SCALAR_NAMES,
    VALUE_IFACES,
    PRELUDE_CTOR_IFACES,
    PRELUDE_CTOR_IMPLIES,
    _tn,
    re,
    tshow,
)


def _Checker():
    """The Checker class, looked up when a method runs: check.py imports this module, so it can't be imported at the top."""
    from .check import Checker
    return Checker


class MethodsMixin:


    def check_receiver_form(self, n, sc):
        """A static function is called on the type (`P.origin()`), never on a value; an instance function is called on a value; and a
        function with no `self` and no `static` is a local helper of its impl, called by its bare name there, not through the type."""
        fn = n.fn
        nm = fn.name
        obj = fn.obj
        if obj.__class__ is Name and sc.find(obj.name) is None and (obj.name in self.tuples or obj.name in self.enums):
            m = self.methods.get((obj.name, nm))
            if m.__class__ is FnDecl and m.alias is None and "static" not in (m.flags or ()) and "generated" not in (m.flags or ()) \
                    and not any(p.name == "self" for p in m.params or []):
                self.err(n.line, f"`{obj.name}.{nm}` is not static, and it has no `self`, so it is a local helper of its impl: "
                                 f"call it as `{nm}(...)` inside the impl, or write `static fn {nm}(...)` to call it on the type")
            return
        t = self.node_ty.get(id(obj))
        if t.__class__ is tuple and len(t) >= 2 and t[0] in ("named", "app") and isinstance(t[1], str):
            m = self.methods.get((t[1], nm))
            if m.__class__ is FnDecl and "static" in (m.flags or ()) and "generated" not in (m.flags or ()):
                self.err(n.line, f"`{nm}` is static, so it is called on the type, not on a value: write `{t[1]}.{nm}(...)`")

    def check_concrete_method(self, n, sc):
        """`x.name(...)` where `x` is a value of a declared tuple or enum, or a plain scalar, and nothing by that name could answer: no
        method of the type, no field or property, no interface method, no free function.  An `eval` step also needs `flat_map` itself, so
        a type without one is told so even where a free `flat_map` exists."""
        fn = n.fn
        nm = fn.name
        if not isinstance(nm, str):
            return
        self.check_receiver_form(n, sc)
        t = self.node_ty.get(id(fn.obj))
        if t is None and fn.obj.__class__.__name__ in ("IntLit", "FloatLit", "BoolLit", "StrLit", "CharLit", "UnitLit"):
            t = self.t(fn.obj, sc)
        if t.__class__ is tuple and len(t) == 2 and t[0] in self.BUILTIN_VALUE_TYPES:
            t = t[0]                                         # a literal's type carries its value
        if t is None and fn.obj.__class__ is Name and fn.obj.name == "self" and getattr(self, "impl_ty", None):
            md1 = self.methods.get((self.impl_ty, nm))       # `self.y()` inside an impl: the same order rule, for a sibling method
            if md1 is not None and self.order_lines and id(md1) in self.local_methods and "generated" not in (md1.flags or ()) and not self.in_derived \
                    and self.first_line.get((self.impl_ty, nm), md1.line) > n.line and not (self.fwd_methods.get((self.impl_ty, nm), 10 ** 9) <= n.line):
                self.err(n.line, f"`{self.impl_ty}.{nm}` is declared below this use (line {md1.line}): a method must be declared above the code that calls it, or announced with `forward fn {nm}(...)` in its `impl`")
        tn = None
        if t.__class__ is tuple and t[0] in ("named", "app") and t[1] in self.tuples:
            tn, decl = t[1], self.tuples[t[1]]
        elif t.__class__ is tuple and t[0] in ("named", "app") and t[1] in self.enums:
            tn, decl = t[1], self.enums[t[1]]
        elif t.__class__ is str and t in self.BUILTIN_VALUE_TYPES and getattr(n, "chain", False):
            self.err(n.line, f"an `eval` step needs a value with a `flat_map` method, and `{t}` has none")
            return
        if tn is None:
            self.check_builtin_method(n, sc, t)
            return
        if tn in ("Option", "Result") and (tn, nm) not in self.methods:
            self.check_builtin_method(n, sc, ("app", tn, ()))
            return
        md0 = self.methods.get((tn, nm))
        if md0 is not None and md0.__class__ is FnDecl and md0.params and md0.params[0].name == "self":
            selfref, rr = md0.params[0].mod == "ref", getattr(n, "ref_recv", None)
            if selfref and not rr:
                self.err(n.line, f"`{nm}` changes its receiver: write `ref {n.fn.obj.name if n.fn.obj.__class__ is Name else 'x'}.{nm}(...)`")
            elif rr and not selfref:
                self.err(n.line, f"`{nm}` does not take `ref self`; drop the `ref`")
        if md0 is not None and self.order_lines and id(md0) in self.local_methods and "generated" not in (md0.flags or ()) and not self.in_derived \
                and self.first_line.get((tn, nm), md0.line) > n.line and not (((tn, nm) in self.fwd_methods) and self.fwd_methods[(tn, nm)] <= n.line):
            self.err(n.line, f"`{tn}.{nm}` is declared below this use (line {md0.line}): a method must be declared above the code that calls it, or announced with `forward fn {nm}(...)` in its `impl`")
        if (tn, nm) in self.methods and "." not in tn and not getattr(decl, "tparams", None):
            self.check_method_args(n, self.methods[(tn, nm)], sc)
        if (tn, nm) in self.methods or (tn.split(".")[-1], nm) in self.methods or tn in ("Option", "Result") or "." in tn:
            return
        if tn in self.prelude_type_names():
            return                                           # prelude tuples and enums (FileInfo, ...) have methods declared in the prelude
        if getattr(n, "chain", False):
            self.err(n.line, f"an `eval` step needs a value with a `flat_map` method, and `{tn}` has none: write `impl {tn}` with `fn flat_map`")
            return
        if nm in self.fns or nm in self.prelude or nm in self.globals or nm in self.consumes or nm in self.load_sigs() \
                or any(k[1] == nm for k in self.methods if k[0] != tn and False):
            return
        if any(getattr(f, "name", None) == nm for f in getattr(decl, "fields", None) or []) or self.prop_in(decl, nm) is not None \
                or getattr(decl, "spread", None):
            return
        if any(getattr(x, "name", None) == nm for d in self.iface_decls.values() for x in d.members or []):
            return
        if nm in self.pkg_calls or any(c.name == nm for c in getattr(decl, "cases", None) or []) or sc.find(nm) is not None:
            return                                           # a local or parameter of function type is called as `x.f()`
        for st in getattr(self, "prog_stmts", None) or ():
            if st.__class__ is ImplDecl and st.target.__class__ is TName and st.target.path and st.target.path[-1] == tn \
                    and any(getattr(m, "name", None) == nm for m in st.members or []):
                return                                       # an alias method (`fn bump = incremented`) has no body of its own
        self.err(n.line, f"`{tn}` has no method `{nm}`")


    def prelude_method_names(self):
        if _Checker()._prelude_methods is None:
            from . import mxprelude
            src = getattr(mxprelude, "SRC", None) or getattr(mxprelude, "PRELUDE", None) or ""
            if not src:
                src = "\n".join(v for v in vars(mxprelude).values() if isinstance(v, str))
            from . import sigs
            src += "\n" + sigs.SRC + "\n" + sigs.SRC_MOXIE + "\n" + sigs.SRC_GC
            _Checker()._prelude_methods = set(re.findall(r"\bfn\s+([A-Za-z_]\w*)", src))
        return _Checker()._prelude_methods


    def check_builtin_method(self, n, sc, t):
        """`xs.lenght()` or `r.unwrap_or(0)` on a value of a built-in type (a list, a dictionary, an `Option`, a `String`, a number) where
        no function or method of that name exists anywhere: it would abort when run, so it is an error here."""
        nm = n.fn.name
        builtin = (t.__class__ is str and t in self.BUILTIN_VALUE_TYPES | {"Float"}) or \
                  (t.__class__ is tuple and len(t) >= 2 and t[0] == "app" and t[1] in self.BUILTIN_HEADS)
        if not builtin or not isinstance(nm, str):
            return
        if nm in ("fmt", "try_fmt") and nm not in self.fns:
            # `price.fmt()` would pass the template check as `fmt(price)` and give the result no type: a run-time abort
            self.err(n.line, f"`{nm}` is a function, not a method: call it with its template first, as in `{nm}(\"...\", value)`")
            return
        if nm in self.fns or nm in self.prelude or nm in self.globals or nm in self.consumes or nm in self.load_sigs() or nm in self.pkg_calls \
                or sc.find(nm) is not None or any(k[1] == nm and not self.scalar_only_method(k[0], t) for k in self.methods):
            return
        def may_implement(iname):
            if t.__class__ is tuple and len(t) >= 2 and t[0] == "app" and t[1] in BUILTIN_COLLECTIONS and iname in self.iface_decls:
                return iname in self.impls.get(t[1], ())          # a program's own interface: only its own impl supplies it
            return self.implements(t, iname) is not False
        if any(getattr(x, "name", None) == nm and may_implement(iname) for iname, d in self.iface_decls.items() for x in d.members or []):
            return                                           # an interface that the receiver may implement supplies the method
        if nm in self.prelude_method_names():
            return                                           # `ap`, `pure`, ... declared in the prelude's own source
        self.err(n.line, f"no method or function `{nm}` for a `{t[1] if t.__class__ is tuple and len(t) > 2 and not t[2] else tshow(t)}`")

    def scalar_only_method(self, owner, t):
        """True when method owner `owner` is a built-in scalar of another family than the receiver type `t` (a scalar): `impl S for Int`
        gives `3.a()` but not `"s".a()`."""
        fam = lambda x: "num" if x in ("Int", "Float", "Decimal", "BigInt") or (x in INTS) else x
        return t.__class__ is str and t in self.SCAL and owner in self.SCAL and fam(owner) != fam(t)

    def check_method_args(self, n, md, sc):
        """`box.add("a")` where `fn add(k Int)` is an ordinary method of a declared type: the count and the types of the arguments.  Generic
        methods, named, spread and trailing arguments, and parameters with modifiers are left to the run time."""
        if md.__class__ is not FnDecl or md.tparams or n.trailing is not None or getattr(n, "chain", False):
            return
        params = [q for q in md.params or [] if getattr(q, "name", None) != "self"]
        args = n.args or []
        if any(not hasattr(a, "expr") or getattr(a, "label", None) or getattr(a, "mod", None) for a in args) \
                or any(q.mod or q.variadic or q.pat is not None for q in params):
            return
        need = len([q for q in params if q.default is None])
        if len(args) > len(params) or len(args) < need:
            self.err(n.line, f"`{md.name}` takes {len(params)} argument{'s' if len(params) != 1 else ''}, but {len(args)} {'is' if len(args) == 1 else 'are'} given")
            return
        for q, a in zip(params, args):
            if q.type is None or a.expr.__class__ is Lambda:
                continue
            pt = self.ty_of_type(q.type)
            at, ac = self.quiet(a.expr, sc)
            if pt is None or at is None or self.has_unsettled(at):
                continue
            self.compat(pt, at, ac, getattr(a.expr, "line", 0) or n.line)

    def check_union_method(self, n, sc):
        """`e.pretty(...)` where `e` is a value of a union type: every member must have the method, or the call fails at run time for the
        member that has none."""
        fn = n.fn
        if fn.__class__ is not Field or fn.obj.__class__ is not Name:
            return
        t = self.t(fn.obj, sc)
        if t.__class__ is not tuple or t[0] != "unionv" or fn.name in self.fns or fn.name in self.prelude or fn.name in self.globals \
                or fn.name in self.consumes or fn.name in self.load_sigs():
            return
        members = [m.strip() for m in t[1].split(" | ")]
        have = [self.union_member_has(m, fn.name) for m in members]
        if not any(h is True for h in have):
            if all(h is False for h in have):          # no member has the method: it fails for every value of the union
                self.err(n.line, f"`{fn.obj.name}` is a `{' | '.join(x.split('[')[0] for x in members)}`, and none of them has a method `{fn.name}`")
            return
        for m, h in zip(members, have):
            if h is False:
                base = m.split("[")[0]
                ifc = next((d.name for d in self.iface_decls.values() if any(getattr(x, "name", None) == fn.name for x in d.members or [])), None)
                self.err(n.line, f"`{fn.obj.name}` may be a `{base}`, which has no method `{fn.name}`"
                         + (f": write `impl {ifc} ... for {base}`" if ifc else "") + f" (the union holds {', '.join(x.split('[')[0] for x in members)})")
                return

    def union_lacking(self, t, iface):
        """The first member of the union type `t` that is known not to implement `iface`, else None."""
        if t.__class__ is not tuple or t[0] != "unionv":
            return None
        for m in (x.strip() for x in t[1].split(" | ")):
            if self.union_member_has(m, None, iface) is False:
                return m
        return None

    def embedded_by(self, iface):
        """Every interface that `iface` embeds, directly or through another embedded interface."""
        out, todo = set(), [iface]
        while todo:
            d = self.iface_decls.get(todo.pop())
            for e in (d.embeds or []) if d is not None else []:
                n = _tn(e)
                if n and n not in out:
                    out.add(n)
                    todo.append(n)
        return out

    def implements(self, ty, iface):
        """True, False, or None when the checker cannot tell."""
        if ty.__class__ is tuple and ty[0] == "unionv":
            return False if self.union_lacking(ty, iface) is not None else None       # a union implements it when every member does
        if ty.__class__ is tuple and ty == ("secret",):
            ty = "Secret"                         # the checker's form of `Secret[T]`
        if ty.__class__ is tuple and len(ty) in (2, 3) and ty[0] in ("named", "app") and ty[1] in PRELUDE_VALUE_NAMES \
                and self.tuples.get(ty[1]) is None and self.enums.get(ty[1]) is None:
            ty = ty[1]                            # a prelude value type written by name, or applied (`Atom[Int]`): its string
        if iface in PRELUDE_CTOR_IFACES and iface not in self.ifaces and ty.__class__ is tuple and len(ty) == 3 and ty[0] == "app" \
                and (self.tuples.get(ty[1]) is not None or self.enums.get(ty[1]) is not None):
            return False                          # a whole type such as `Box[Int]` is not a constructor: `M Monad` wants `F[_] Monad`
        if iface in PRELUDE_CTOR_IFACES and iface not in self.ifaces and ty.__class__ is tuple and len(ty) == 2 and ty[0] == "named":
            name = ty[1]
            if self.tuples.get(name) is not None or self.enums.get(name) is not None:     # a type of the program: `impl Monad[Box]` or an embedding says it
                held = self.impls.get(name, ())
                return any(iface in self.embedded_by(i) or iface in PRELUDE_CTOR_IMPLIES.get(i, ()) or i == iface for i in held)
        if ty.__class__ is tuple and len(ty) == 3 and ty[0] == "app" and ty[1] in HEAD_IFACE_RULES and head_iface_rule(ty[1], iface):
            rule = head_iface_rule(ty[1], iface)
            if rule == "no":
                return iface in self.impls.get(ty[1], ())         # only the program's own impl gives it
            got = [self.implements(a, iface) for a in ty[2] or ()]   # "elements": each element type written holds it too
            return False if False in got else (None if None in got else True)
        if iface not in VALUE_IFACES and iface not in self.ifaces:
            return None
        if ty.__class__ is tuple and len(ty) == 2 and ty[0] == "named":
            name = ty[1]
            decl = self.tuples.get(name) or self.enums.get(name)
            if decl is None:
                return None
            if iface in self.impls.get(name, ()) or any(iface in self.embedded_by(i) for i in self.impls.get(name, ())):
                return True                       # `impl Actor for T` where Actor embeds Speaker: T implements Speaker too
            derived = {DERIV_IFACE[d] for d in (decl.derivs or []) if d in DERIV_IFACE}
            if iface in derived:
                return True
            if iface in VALUE_IFACES and not self.fn_tparams:
                return False
            return False if iface in self.ifaces else None
        if self.shape_decl(iface) is not None and not (ty.__class__ is tuple and ty[0] == "named" and (self.tuples.get(ty[1]) or self.enums.get(ty[1]))):
            return self.builtin_shape_match(ty, iface)     # a built-in type satisfies a shape only by its built-in interfaces (decision 3)
        if isinstance(ty, str) and ty in PRELUDE_VALUE_NAMES and iface in VALUE_IFACES:
            if iface in self.impls.get(ty, ()):
                return True
            if ty in PRELUDE_VALUE_IMPLS:
                return iface in PRELUDE_VALUE_IMPLS[ty]      # the interfaces the table lists for this value type
            return None
        if isinstance(ty, str) and ty in SCALAR_NAMES:
            if iface in self.impls.get(ty, ()):
                return True
            if iface in BUILTIN_IMPLS:
                return ty in BUILTIN_IMPLS[iface]
            return False
        return None

    def shape_decl(self, iface):
        """The declaration of `iface` when it is a shape, else None."""
        d = self.iface_decls.get(iface)
        return d if d is not None and d.kind == "shape" else None

    def builtin_shape_match(self, ty, iface):
        """Whether a built-in type (a scalar, `List`, `Dict`, ...) satisfies the shape `iface`. Decided 2026-12-01: each method the
        shape names must be a method of a built-in interface the type implements (`Show`, `Equatable`, ...), with the same
        signature, and the shape's embedded shapes must hold too. The prelude's functions are not methods, so `first` on a `List`
        doesn't count; a shape with type parameters or properties is not matched by a built-in type."""
        d = self.shape_decl(iface)
        if d is None:
            return None
        members = d.members or []
        if any(m.__class__ is not FnDecl for m in members) or d.tparams:
            return False
        if not members and not d.embeds:
            return False
        for e in d.embeds or []:
            if self.implements(ty, _tn(e)) is not True:
                return False
        tname = ty if isinstance(ty, str) else (ty[1] if isinstance(ty, tuple) and isinstance(ty[1], str) else None)
        if tname is None:
            return False
        for m in members:
            if m.body is not None:
                continue                     # a default the type doesn't write is filled in by the shape itself
            if not (any(self.builtin_method_matches(ty, tname, m, X) for X in self.builtin_ifaces())
                    or self.prelude_builtin_match(ty, tname, m)):
                return False
        return True

    SEQ_HEADS = ("List", "Array", "Stream")

    def prelude_builtin_match(self, ty, tname, m):
        """Item 6 (decided 2026-12-01): the prelude's functions are the built-in methods. A built-in type has the method `m` when a
        prelude function of that name takes the type as its receiver (the first or last parameter, as the prelude says) and its other
        parameters and result are exactly `m`'s. A receiver type is `Collection` for a list, array or stream, and the type itself otherwise.
        A prelude function whose type parameters appear outside the receiver (`first` gives `Result[T, E]`) doesn't match."""
        if m.ret is None:
            return False
        want = [self.ty_of_type(p.type, 0, set()) for p in m.params or [] if p.name != "self"] + [self.ty_of_type(m.ret, 0, set())]
        for tps, params, ret, pos in self.load_sigs().get(m.name, []):
            if not params:
                continue
            i = 0 if pos == "first" else len(params) - 1
            recv = params[i]
            if not (recv == tname or (recv.__class__ is tuple and recv[:2] == ("app", "Collection") and tname in self.SEQ_HEADS)
                    or (recv.__class__ is tuple and recv[:2] == ("app", tname))):      # `len(d Dict[K, V])` receives a Dict
                continue
            rest = params[:i] + params[i + 1:] + [ret]
            if tps and any(_mentions_param(t, tps) for t in rest):
                continue
            if rest == want:
                return True
        return False

    def builtin_method_matches(self, ty, tname, m, X):
        if self.implements(ty, X) is not True:
            return False
        for x in self.builtin_ifaces()[X].members or []:
            if x.__class__ is FnDecl and x.name == m.name and len(x.params or []) == len(m.params or []):
                pairs = [(q.type, p.type) for p, q in zip(x.params or [], m.params or []) if p.name != "self" and q.name != "self"]
                pairs.append((x.ret, m.ret))
                if all(self.shape_norm(a, tname) == self.shape_norm(b, tname) for a, b in pairs):
                    return True
        return False

    def check_named_tparams(self, fd, n):
        """`example()` for `fn example[R Expr]() R` whose body calls `R.lit(...)`: nothing in the arguments says which type `R` is, and the call
        gives no type arguments, so the call would stop at run time with `undefined name 'R'`.  Name it: `example[Eval]()`."""
        if n.fn.__class__ is not Name or fd.body is None:
            return
        from .effects import _children
        for tp in fd.tparams or []:
            if not tp.bounds or any(self.mentions_type(p.type, {tp.name}) for p in fd.params or [] if p.type is not None):
                continue
            seen = [False]

            def walk(x):
                if seen[0] or x is None:
                    return
                if x.__class__ is Field and x.obj.__class__ is Name and x.obj.name == tp.name:
                    seen[0] = True
                    return
                for ch in _children(x):
                    walk(ch)
            walk(fd.body)
            if seen[0]:
                self.err(n.line, f"`{fd.name}` needs its type argument `{tp.name}` named: write `{fd.name}[T]()`; nothing in the arguments says which type `{tp.name}` is, "
                                 f"and its body calls `{tp.name}.` something")
                return

    def check_iface_params(self, fd, n, args, ats):
        """A parameter written with a bare interface name (`d Drawable`) is a bounded parameter: the argument must implement the
        interface, as `[T Drawable](d T)` would require. Checked here so a non-member is a compile error, not a run-time abort."""
        if any(getattr(a, "label", None) or getattr(a, "mod", None) == "spread" for a in args):
            return
        tps = {tp.name for tp in fd.tparams or []}
        for p, a, (t, _c) in zip(fd.params or [], args, ats):
            pt = p.type
            if pt.__class__ is not TName or len(pt.path) != 1 or pt.groups or pt.path[0] in tps or pt.path[0] not in self.ifaces:
                continue
            if p.mod == "lazy" or t is None:
                continue
            iface = pt.path[0]
            if self.implements(t, iface) is False:
                lack = self.union_lacking(t, iface)
                if lack is not None:
                    self.err(n.line, f"`{lack.split('[')[0]}`, a member of the union `{t[1]}`, doesn't implement `{iface}`, which `{fd.name}` requires of `{p.name}`")
                    continue
                tyname = t if isinstance(t, str) else (t[1] if isinstance(t[1], str) else tshow(t))
                why = ""
                for bline, bounds in self.blanket_info.get(iface, []):
                    miss = [b for b in bounds if self.implements(t, b) is False]
                    if miss:
                        why = f"\n  the blanket impl at line {bline} needs `{tyname}` to implement `{miss[0]}`, and it does not"
                self.err(n.line, f"`{tyname}` doesn't implement `{iface}`, which `{fd.name}` requires of `{p.name}`{why}")


def _mentions_param(t, names):
    """True when a converted type mentions one of the type parameters `names`."""
    if t.__class__ is tuple:
        if len(t) == 2 and t[0] == "param":
            return t[1] in names
        return any(_mentions_param(x, names) for x in t)
    if t.__class__ is list:
        return any(_mentions_param(x, names) for x in t)
    return False
