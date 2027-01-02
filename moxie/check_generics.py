"""Generics checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
import copy
import itertools
import os
import re
from .ast import *
from .pexpr import MUT_RE
from .values import UTAGS
from . import tys
from . import refine as R
from . import rxtype, units
from .refinecheck import RefineMixin, _NoScope
from .check_base import is_choice_state
from .check_base import (
    BUILTIN_COLLECTIONS,
    INTS,
    VALUE_IFACES,
    _tn,
    const_eval,
    tshow,
    tys,
)



def open_size(s):
    """True when a size is, or contains, a size parameter that is not yet known (`("param", "N")` or `("pvar", "N")`)."""
    if s.__class__ is not tuple:
        return False
    if s[0] in ("param", "pvar"):
        return True
    return any(open_size(x) for x in s[1:] if x.__class__ is tuple)


def param_sized_by_tparams(fn, name):
    """True when `name` is a parameter of fn whose array type takes its sizes from fn's own size parameters (`g Array[Int][R, C]`)."""
    if fn is None or name is None or not getattr(fn, "tparams", None):
        return False
    tps = {tp.name for tp in fn.tparams}
    for p in fn.params or []:
        if p.name == name.name and p.type is not None and isinstance(getattr(p.type, "groups", None), list) \
                and len(p.type.groups) >= 2 and isinstance(p.type.groups[1], list):
            used = {x.path[-1] for x in p.type.groups[1] if x.__class__.__name__ == "TName"}
            used |= {x.expr.name for x in p.type.groups[1] if x.__class__.__name__ == "TExpr" and x.expr.__class__.__name__ == "Name"}
            return bool(used & tps)
    return False

class GenericsMixin:

    def check_bounds(self, fd, n, args, ats):
        """A call to a generic function: each argument bound to a bounded type parameter must implement the bound."""
        if any(getattr(a, "label", None) or getattr(a, "mod", None) == "spread" for a in args):
            return
        params = list(fd.params or [])
        for tp in fd.tparams or []:
            if not getattr(tp, "bounds", None):
                continue
            for p, a, (t, _c) in zip(params, args, ats):
                pt = p.type
                if pt is None:
                    continue
                found = []
                self.tparam_types(pt, self.base(t), tp.name, found)     # `T` itself, or the T inside `List[T]`, `Collection[T]`, `Dict[K, T]`
                for t in found:
                    for b in tp.bounds:
                        if b.__class__ is TTuple:
                            rb = self.ty_of_type(b)
                            msg = self.row_fit(rb, t) if rb.__class__ is tuple and rb[0] == "rowtup" else None
                            if msg:
                                self.err(n.line, f"`{fd.name}` needs `{tp.name}` to be a tuple with the fields `{self.row_show(rb)}`: " + msg)
                            continue
                        iface = _tn(b)
                        if self.implements(t, iface) is False:
                            lack = self.union_lacking(t, iface)
                            if lack is not None:
                                self.err(n.line, f"`{lack.split('[')[0]}`, a member of the union `{t[1]}`, doesn't implement `{iface}`, which `{fd.name}` requires of `{tp.name}`")
                                continue
                            tyname = t if isinstance(t, str) else (t[1] if len(t) > 1 and isinstance(t[1], str) else tshow(t))
                            note = ""
                            sd = self.shape_decl(iface)
                            if sd is not None and tyname not in self.tuples and tyname not in self.enums:
                                hit = next((m.name for m in sd.members or [] if m.__class__ is FnDecl and m.name in self.prelude_method_names()), None)
                                if hit is not None:       # recommendation 4: a prelude function of that name is not the shape's method
                                    note = f"; the prelude has a `{hit}` function, but `{tyname}` doesn't have a method `{hit}` of the shape's type"
                            self.err(n.line, f"`{tyname}` doesn't implement `{iface}`, which `{fd.name}` requires of `{tp.name}`{note}")

    def tparam_types(self, pt, t, name, out):
        """The argument types that stand for the type parameter `name`, found by walking the declared parameter type `pt`
        alongside the type `t` of the argument; filled into `out`."""
        if pt is None or t is None or pt.__class__ is not TName:
            return
        if len(pt.path) == 1 and pt.path[0] == name and not pt.groups:
            out.append(t)
            return
        if len(pt.path) == 1 and pt.path[0] == name and pt.groups and t.__class__ is tuple and t[0] == "app":
            out.append(("named", t[1]) if (t[1] in self.tuples or t[1] in self.enums) else t[1])     # `F[A]` with `F` a constructor parameter: the head of the argument
            return
        if pt.groups and pt.groups[0] and t.__class__ is tuple and t[0] == "app" and len(pt.groups[0]) == len(t[2]) \
                and (pt.path[-1] == t[1] or (pt.path[-1] == "Collection" and t[1] in tys.SEQ_HEADS)):
            for sub, st in zip(pt.groups[0], t[2]):
                self.tparam_types(sub, self.base(st) if st is not None else None, name, out)

    # ------------------------------------------------------------ generics (Spec section 8: bounds)
    def bare_tparam(self, fd, t):
        """The TParam of `fd` that the type `t` names on its own (`T`, no arguments), else None."""
        if t.__class__ is TName and len(t.path) == 1 and not t.groups:
            for tp in fd.tparams or []:
                if tp.name == t.path[0]:
                    return tp
        return None


    def check_op_bound(self, n, sc):
        """`a < b` on values of an unbounded (or wrongly bounded) type parameter is an error: the body may use only what the bound provides."""
        need = self.OP_NEEDS.get("!=" if n.op == "~=" else n.op)
        if need is None:
            return
        self.check_any_op(n, sc, need)
        if not self.tp_vars:
            return
        for side in (n.l, n.r):
            if side.__class__ is not Name:
                continue
            v = sc.find(side.name)
            tp = self.tp_vars.get(v) if v is not None else None
            if tp is None or tp.where:
                continue
            names = [_tn(b) for b in tp.bounds or []]
            if any(b not in VALUE_IFACES for b in names):
                continue          # a user interface may embed what is needed; the checker cannot tell
            if not set(names) & need[0]:
                self.err(n.line, f"`{n.op}` on a `{tp.name}` needs {'an' if need[1][0] in 'AEIOU' else 'a'} `{need[1]}` bound: write `[{tp.name} {need[1]}]` in the function's type parameters")
                return

    def embedded_names(self, names):
        """Every interface name in `names`, with those they embed (built-in names such as `Equatable` included)."""
        out, todo = set(), list(names)
        while todo:
            nm = todo.pop()
            if nm in out:
                continue
            out.add(nm)
            d = self.iface_decls.get(nm)
            todo += [_tn(e) for e in (d.embeds or []) if d is not None] if d is not None else []
        return out

    def check_any_op(self, n, sc, need):
        """`a == b` or `a < b` on an `any I` value: allowed when `I` embeds `Equatable` (or `Hashable`) or `Ordered`."""
        for side in (n.l, n.r):
            if side.__class__ is not Name:
                continue
            at = self.any_vars.get(sc.find(side.name))
            if at is None:
                continue
            if not self.embedded_names(at[1]) & need[0]:
                self.err(n.line, f"`{n.op}` on an `any {' + '.join(at[1])}` needs the interface to embed `{need[1]}`: list `{need[1]}` inside `{at[1][0]}`")
                return


    def unknown_type_name(self, nm):
        """A type name nothing declares: not a type of this program, a built-in, a type parameter in scope, or a name from a package."""
        if nm in self.SCALAR_TYPES or nm in INTS or nm in self.BUILTIN_GENERICS or nm in self.tuples or nm in self.enums \
                or nm in getattr(self, "protocol_decls", {}) \
                or nm in self.aliases or nm in self.iface_decls or nm in self.ifaces or nm in self.fn_tparams or nm in self.tp_decl \
                or nm in self.pv or nm in self.handle_types.values() or nm in self.handle_types or nm in self.prelude or nm in self.globals \
                or nm in self.unit_dims:
            return False
        if len(nm) <= 2 or nm.isupper():
            return False                                   # a type parameter of an enclosing declaration (`T`, `M`, `E`, `S`)
        return True

    def quick_ty(self, e, sc):
        """The type of a simple argument expression (a variable, an enum case, a call or pipe already checked), or None."""
        if e.__class__ is Name:
            v = sc.find(e.name)
            return v.ty if v is not None else None
        if e.__class__ in (Call, Pipe):
            return self.node_ty.get(id(e))
        if e.__class__ is Field:
            k = len(self.diags)
            t = self.ev(e, sc)[0]
            del self.diags[k:]
            return t
        return None

    def lambda_captures(self, lam, sc):
        """The local variables a lambda uses from the scope around it (module-level constants and functions are not captures)."""
        own = {q.name for q in lam.params or []}
        assigned, used = set(), []
        def walk(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
            elif hasattr(x, "_fields"):
                if x.__class__ is Assign:
                    for tg in (x.targets if isinstance(x.targets, list) else [x.targets]):
                        if tg.__class__ is PBind:
                            assigned.add(tg.name)
                if x.__class__ is Lambda:
                    own.update(q.name for q in x.params or [])
                if x.__class__ is Name:
                    used.append(x.name)
                for f in x._fields:
                    walk(getattr(x, f))
        walk(lam.body)
        out = []
        lc = self.local_consts()
        for nm in used:
            if nm in own or nm in assigned or nm in out or nm in self.consts or nm in self.fns or nm in self.globals_nonvar() \
                    or nm in lc:
                continue
            if sc.find(nm) is not None:
                out.append(nm)
        return out

    def globals_nonvar(self):
        return set(self.tuples) | set(self.enums) | set(self.aliases) | set(self.cases)

    def check_stored_type(self, act, slot, line):
        """A value whose type says it captures (`... with (Int)`) stored in a slot written as a plain function type: not in moxie."""
        from .values import GC
        if GC[0] or act.__class__ is not tuple or slot.__class__ is not tuple or act[0] != "fn" or slot[0] != "fn":
            return
        if len(act) > 3 and act[3] and len(slot) == 3:
            self.err(line, f"a closure that captures {self.layout_text(act[3])[5:]} can't be stored in a slot of plain functions: write the type with its layout, `(...) -> ... {self.layout_text(act[3])}`")

    def check_stored_closure(self, lam, sc, line, slot=None):
        """A closure stored in a slot of a written function type. `slot` is that type; one written with `with (...)` takes closures of exactly that
        capture layout, and any other takes plain functions only."""
        from .values import GC
        if GC[0]:
            return                    # moxie/gc: a closure is a heap object, so it can be stored anywhere
        names = self.lambda_captures(lam, sc)
        if not names:
            return
        want = slot[3] if slot is not None and len(slot) > 3 else None
        if want is not None:
            lay = self.lam_layout(lam, sc)
            if lay is not None and lay != want:
                self.err(line, f"this closure captures {self.layout_text(lay)[5:]}, but the closures stored here capture {self.layout_text(want)[5:]}: every closure stored together has to capture the same kinds of values")
            return
        self.err(line, f"closure captures `{names[0]}`, and only plain functions can be stored here (a tuple field, collection element, Dict value, or channel element of a function type); "
                       "to store closures that capture values, write the type with a layout, `(...) -> ... with (Int)`")

    def check_lambda_slots(self, n, ann, sc):
        """`m: Dict[String, (Int) -> Int] = Dict("a": (x): x * k)`: a capturing closure in a concrete function-typed slot."""
        a = n.ann
        if a.__class__ is not TName or not a.groups or n.value.__class__ is not Call:
            return
        slots = [x for g in a.groups for x in (g if isinstance(g, list) else [g]) if x.__class__ is TFn]
        if not slots or any(self.type_mentions_param(x) for x in slots):
            return
        for arg in n.value.args or []:
            if getattr(arg, "expr", None).__class__ is Lambda:
                self.check_stored_closure(arg.expr, sc, n.line)

    def type_mentions_param(self, t):
        return any(nm in self.tp_decl for nm in self.type_names(t))

    def type_names(self, t):
        out = []
        def walk(x):
            if x.__class__ is TName:
                out.append(x.path[0])
                for g in x.groups or []:
                    for y in g if isinstance(g, list) else [g]:
                        walk(y)
            elif x.__class__ is TFn:
                for _l, y in x.params or []:
                    walk(y)
                walk(x.ret)
        walk(t)
        return out

    def need_hash_collection(self, head, line, what):
        """A collection has no hash, so it can't be a Dict key or a Set element (spec: keys are numbers, strings, and types that derive hash)."""
        self.err(line, f"a `{head}` is used as {what}, but a {head} has no hash: a key is a number, a `String`, or a type that derives `hash`")

    def need_hash(self, name, line, what):
        al = self.aliases.get(name)
        if al is not None and getattr(al, "kind", None) == "union" and al.type.__class__ is TUnion:
            # a union type is hashable when every member is: there is nothing to derive on it
            for m in al.type.members:
                mn = m.path[0] if m.__class__ is TName and len(m.path) == 1 else None
                if mn in ("Double", "Float", "LongDouble"):
                    self.err(line, f"`{name}` is used as {what}, but its member `{mn}` is not hashable (a floating-point number is never a key)")
                elif mn is not None and (mn in self.tuples or mn in self.enums) and mn != name:
                    self.need_hash(mn, line, what)
            return
        if self.implements(("named", name), "Hashable") is False:
            self.err(line, f"`{name}` is used as {what}, so it needs `deriving eq, hash`")


    def check_value_bound(self, n, f, sc, pipe0):
        """`sort`, `max`, `min` need `ord`, and `contains`, `distinct` need `eq`, on a declared tuple or enum (the same rule as `<` and `==`)."""
        need = self.BOUND_FNS[f.name]
        cands = [pipe0] if pipe0 is not None else []
        for a in n.args or []:
            e = getattr(a, "expr", None)
            if e.__class__ is Name:
                v = sc.find(e.name)
                cands.append(v.ty if v is not None else None)
            elif e.__class__ in (Call, Pipe):
                cands.append(self.node_ty.get(id(e)))
            elif e.__class__ is Field:
                k = len(self.diags)
                cands.append(self.ev(e, sc)[0])
                del self.diags[k:]
        for t in cands:
            t = self.base(t) if t is not None else None
            if t.__class__ is tuple and t[0] == "app" and t[1] in ("Stream", "List", "Array", "Set", "Ring") and len(t[2]) == 1:
                t = t[2][0]
            if t.__class__ is tuple and t[0] == "named" and (t[1] in self.tuples or t[1] in self.enums) \
                    and self.implements(t, need[0]) is False:
                self.err(n.line, f"`{f.name}` on `{t[1]}` needs `{need[1]}`: write `deriving {need[1]}` on its declaration (or an `impl {need[0]}`)")
                return

    def check_role_type(self, t, line):
        """`session.Role[P, R]`: P is a protocol of the program and R one of its roles."""
        args = t.groups[0] if t.groups else []
        if len(args) != 3 or any(a.__class__ is not TName or a.groups for a in args[:2]):
            self.err(line, "`session.Role` takes a protocol, a role and the steps left: `session.Role[Pay, Buyer, session.End]`")
            return
        pname, rname = ".".join(args[0].path), args[1].path[-1]
        self.check_type_arity(args[2], line, 1)
        pd = getattr(self, "protocol_decls", {}).get(pname)
        if pd is None:
            self.err(line, f"`{pname}` is not a protocol of this program, so it has no roles")
        elif rname not in pd.roles:
            self.err(line, f"`{rname}` is not a role of `{pname}`: its roles are {', '.join(pd.roles)}")

    def check_type_arity(self, t, line, depth=0):
        """A declared generic type is written with as many type arguments as it has parameters: `Pair[Int]` for a two-parameter `Pair` is an error."""
        if t is None or depth > 8:
            return
        if t.__class__ is TName and len(t.path) == 2 and t.path[1] == "Role" and t.path[0] in getattr(self, "sess_alias", ()):
            self.check_role_type(t, line)             # `session.Role[Pay, Buyer]`: a protocol and one of its roles
            return
        if is_choice_state(self, t):
            args = t.groups[0] if t.groups else []         # `Decide[K, l1, S1, ...]`, `Offer[C, K, l1, S1, ...]`: a choice's name and its branches
            lead = 1 if t.path[1] == "Decide" else 2
            if len(args) < lead + 2 or (len(args) - lead) % 2 or any(a.__class__ is not TName for a in args[:lead]):
                self.err(line, f"`session.{t.path[1]}` takes {'a choice name' if lead == 1 else 'the chooser, a choice name'} and then a label and steps for each branch")
                return
            for k in range(lead + 1, len(args), 2):
                self.check_type_arity(args[k], line, depth + 1)
            return
        if t.__class__ is TName and len(t.path) == 2 and t.path[1] in ("SendTo", "RecvFrom") and t.path[0] in getattr(self, "sess_alias", ()):
            args = t.groups[0] if t.groups else []         # `session.SendTo[Seller, Int, S]`: a role of some protocol, a type, the steps left
            if len(args) != 3 or args[0].__class__ is not TName or args[0].groups or len(args[0].path) != 1:
                self.err(line, f"`session.{t.path[1]}` takes a role, a type and the steps left: `session.{t.path[1]}[Seller, Int, session.End]`")
                return
            if args[0].path[0] not in getattr(self, "protocol_role_names", ()):
                self.err(line, f"`{args[0].path[0]}` is not a role of any protocol of this program")
            self.check_type_arity(args[1], line, depth + 1)
            self.check_type_arity(args[2], line, depth + 1)
            return
        c = t.__class__
        if c is TStatic:
            self.check_type_arity(t.inner, line, depth + 1)
            return
        if c is TLambda:
            names = [p.name for p in t.params]
            if len(set(names)) != len(names):
                self.err(line, "a type lambda names the same parameter twice")
            self.check_type_arity(t.body, line, depth + 1)
            return
        if c is TApp:
            from .typelam import reduce_app, TypeLambdaError
            self.check_type_arity(t.fn, line, depth + 1)
            try:
                reduce_app(t)
            except TypeLambdaError as e:
                self.err(line, str(e))
            return
        if c is not TName:
            if c is TTuple:
                for _, ft in t.items:
                    self.check_type_arity(ft, line, depth + 1)
            elif c is TUnion:
                for m in t.members:
                    self.check_type_arity(m, line, depth + 1)
            return
        for g in t.groups or []:
            for x in g if isinstance(g, list) else [g]:
                self.check_type_arity(x, line, depth + 1)
        if t.path in (["Dict"], ["Set"]) and t.path[0] not in self.tuples and t.path[0] not in self.enums and t.groups:
            k = t.groups[0][0] if isinstance(t.groups[0], list) and t.groups[0] else None
            tp = self.tp_decl.get(k.path[0]) if k.__class__ is TName and len(k.path) == 1 and not k.groups else None
            if tp is not None and not getattr(tp, "where", None):
                bn = [_tn(x) for x in getattr(tp, "bounds", None) or []]
                if "Hashable" not in bn and all(x in VALUE_IFACES for x in bn):
                    self.err(line, f"`{tp.name}` is used as {'a Dict key' if t.path == ['Dict'] else 'a Set element'}, so it needs a `Hashable` bound: write `[{tp.name} Hashable]` in the function's type parameters")
            if k.__class__ is TAny and self.any_names(k) and "Hashable" not in self.embedded_names(self.any_names(k)):
                self.err(line, f"`any {' + '.join(self.any_names(k))}` is used as {'a Dict key' if t.path == ['Dict'] else 'a Set element'}, so the interface must embed `Hashable`")
            if k.__class__ is TName and len(k.path) == 1 and (k.path[0] in self.tuples or k.path[0] in self.enums) and not k.groups:
                self.need_hash(k.path[0], line, "a Dict key" if t.path == ["Dict"] else "a Set element")
            if k.__class__ is TName and len(k.path) == 1 and k.path[0] in BUILTIN_COLLECTIONS and k.path[0] not in self.tuples and k.path[0] not in self.enums:
                self.need_hash_collection(k.path[0], line, "a Dict key" if t.path == ["Dict"] else "a Set element")
        if t.path == ["Collection"] and "Collection" not in self.tuples and "Collection" not in self.enums and "Collection" not in self.aliases \
                and "Collection" not in self.iface_decls:
            self.err(line, "`Collection` is not a type you can write: name the collection (`List[T]`, `Array[T]`, `Set[T]`, `Stream[T]`)")
            return
        if len(t.path) == 1 and not self.sig_mode:
            nm = t.path[0]
            if self.unknown_type_name(nm):
                self.err(line, f"unknown type `{nm}`")
                return
        if len(t.path) == 2 and not t.groups and not self.sig_mode and self.unknown_qualified(t):
            self.err(line, f"unknown type `{'.'.join(t.path)}`")
            return
        if len(t.path) == 1 and t.path[0] in self.BUILTIN_GENERICS and t.path[0] != "Collection" and t.groups and t.groups[0] \
                and not any(t.path[0] in d for d in (self.tuples, self.enums, self.aliases, self.iface_decls)):
            want, got = self.BUILTIN_GENERICS[t.path[0]], len(t.groups[0])
            if want != got:
                self.err(line, f"`{t.path[0]}` takes {want} type argument{'s' if want != 1 else ''}, but {got} given")
                return
        if len(t.path) != 1 or len(t.groups or []) != 1 or not t.groups[0]:
            return
        al = self.aliases.get(t.path[0])
        if al is not None and al.kind == "alias" and getattr(al, "tparams", None) and not any(tp.holes for tp in al.tparams):
            want, got = len(al.tparams), len(t.groups[0])
            if want != got:
                self.err(line, f"`{t.path[0]}` takes {want} type argument{'s' if want != 1 else ''}, but {got} given")
            return
        d = self.tuples.get(t.path[0]) or self.enums.get(t.path[0])
        if d is None or not getattr(d, "tparams", None) or any(tp.holes for tp in d.tparams):
            return
        want, got = len(d.tparams), len(t.groups[0])
        if want != got:
            self.err(line, f"`{t.path[0]}` takes {want} type argument{'s' if want != 1 else ''}, but {got} given")

    def check_unbound_tparams(self, fd, n):
        """A type parameter that no parameter and no result type mentions can never be worked out from a call: the caller must
        write it, as `h[3]()`, or the layout of whatever uses it is not known."""
        from .check_decls import mentions_name
        for tp in fd.tparams or []:
            if any(mentions_name(p.type, tp.name) for p in fd.params or [] if p.type is not None) \
                    or (fd.ret is not None and mentions_name(fd.ret, tp.name)):
                continue
            self.err(n.line, f"`{fd.name}` cannot work out `{tp.name}` from this call: no argument or result type fixes it; "
                     f"write the type argument, as `{fd.name}[...]()`")

    def generic_call(self, fd, n, args, ats, extra):
        """The result type of a call to a generic function when it follows from the arguments: every argument for the same `T` has one type."""
        if extra or any(getattr(a, "label", None) or getattr(a, "mod", None) not in (None, "move") for a in args):
            return None
        bound, widths = {}, {}
        params = list(fd.params or [])
        vp = next((i for i, q in enumerate(params) if q.variadic), None)
        if vp is not None and vp == len(params) - 1 and params[vp].type.__class__ is TFn:     # `fs ...(A) -> A`: one type for all
            fts = [t for t, _c in ats[vp:] if t.__class__ is tuple and t and t[0] == "fn" and self.arity_known(t) and not self.has_unsettled(t)]
            if len(fts) == len(ats[vp:]) and len({(tuple(tshow(x) for x in t[1]), tshow(t[2])) for t in fts}) > 1:
                self.err(n.line, f"`{fd.name}` takes functions of one type, but these have different types: "
                         + ", ".join(tshow(t) for t in fts) + " (a chain of functions must each take and return the same type)")
                return None
        for p, a, (t, _c) in zip(params, args, ats):
            tp = self.bare_tparam(fd, p.type)
            if tp is None or t is None or t == ("secret",) and False:
                continue
            t = self.base(t)
            if t.__class__ is tuple and t[0] != "named":
                continue
            aw = tys.twt(t) or (self.int_wt(a.expr, self.cur_sc) if self.cur_sc is not None and getattr(a, "expr", None) is not None else None)
            if tp.name in bound:
                u = bound[tp.name]
                if u != t and not ({u, t} <= {"Int", "Float", "Decimal"}):
                    self.err(n.line, f"`{fd.name}` needs one type for `{tp.name}`, but it is given `{tshow(u)}` and `{tshow(t)}`")
                    return None
                if aw and widths.get(tp.name) and aw != widths[tp.name]:
                    self.err(n.line, f"`{fd.name}` needs one type for `{tp.name}`, but it is given `{widths[tp.name]}` and `{aw}`: convert one on purpose (`cast[{aw}](x)`)")
                    return None
            else:
                bound[tp.name] = t
                if aw:
                    widths[tp.name] = aw
        r = self.bare_tparam(fd, fd.ret)
        if r is not None and r.name in bound and not (bound[r.name] in ("Int", "Float", "Decimal")):
            nd = len(self.diags)
            self.structured_call(fd, n, args, ats, dict(bound))   # a `List[T]` or function parameter must agree with what `T` was fixed to
            if len(self.diags) > nd:
                return None
            return bound[r.name]
        return self.structured_call(fd, n, args, ats, dict(bound))

    def runtime_bound_calls(self):
        """The names of the enclosing function bound once to a call of a function of the program that the compiler does not
        fold (an impure call, or one it cannot run at compile time): their values are known only when the program runs."""
        fn = getattr(self, "cur_fn", None)
        nodes = [fn.params, fn.body] if fn is not None else getattr(self, "prog_stmts", [])
        counts, simple = self.write_counts(nodes)
        consts = self.local_consts()
        out = {}
        for nm, val in simple:
            if counts.get(nm, 0) == 1 and nm not in consts and val.__class__ is Call and val.fn.__class__ is Name and val.fn.name in self.fns:
                out[nm] = val
        return out

    def refuse_runtime_sizes(self, fd, params, args, line):
        """A size parameter of a generic function needs a size the compiler knows, as in `size_of[N](a Array[Int][N])`. An
        argument whose array size is a local name bound to a call the compiler cannot run is refused, and the message names
        that call. Variadic parameters are not checked: their size is the number of arguments."""
        tps = {tp.name for tp in fd.tparams or []}
        sc = getattr(self, "cur_sc", None)
        if not tps or sc is None:
            return
        rt = None
        for p, a in zip(params, args):
            e = getattr(a, "expr", None)
            if p.type is None or e.__class__ is not Name or p.variadic:
                continue
            pg = p.type.groups if p.type.__class__ is TName and isinstance(p.type.groups, list) and len(p.type.groups) >= 2 else None
            if not pg or not any(getattr(x, "expr", None).__class__ is Name and x.expr.name in tps or x.__class__ is TName and x.path and x.path[0] in tps
                                 for x in pg[1] if isinstance(pg[1], list)):
                continue                               # the parameter's size is not a size parameter of this function
            v = sc.find(e.name)
            vn = self.var_node.get(v) if v is not None else None
            if vn.__class__ is not TName or not isinstance(vn.groups, list) or len(vn.groups) < 2 or not isinstance(vn.groups[1], list):
                continue
            if rt is None:
                rt = self.runtime_bound_calls()
            for x in vn.groups[1]:
                nm = x.expr.name if getattr(x, "expr", None).__class__ is Name else (x.path[0] if x.__class__ is TName and len(x.path) == 1 else None)
                if nm in rt:
                    call = rt[nm].fn.name
                    self.err(line, f"`{fd.name}` needs a size it can know when the program is compiled, but the size of `{e.name}` comes from `{nm}`, "
                                   f"which is bound to the call `{call}(...)`: the compiler cannot run that call, so give `{nm}` a value it can work out "
                                   f"(a literal, or a pure function of the program)")
                    return

    def structured_call(self, fd, n, args, ats, seed=None):
        """Unify parameter types that mention a type parameter inside an application (`List[T]`, `Box[T]`, `(T) -> U`) with the
        arguments; report a clash, and give the return type with the parameters filled in."""
        keep = {tp.name for tp in fd.tparams or []}
        params = list(fd.params or [])
        if len(args) > len(params) or any(p.variadic for p in params):
            return None
        binds = dict(seed or {})          # what the bare `T` arguments fixed, so `List[T]` must agree with them
        singles = set()                 # a parameter used inside a type function keeps a literal argument's own type ("name", 3)
        for p in params:
            self.tapp_params(self.ty_of_type(p.type, 0, keep), singles, False)
        if fd.ret is not None:
            self.tapp_params(self.ty_of_type(fd.ret, 0, keep), singles, False)
        for p, a, (t, _c) in zip(params, args, ats):
            pt = self.ty_of_type(p.type, 0, keep)
            if pt.__class__ is not tuple or t is None:
                continue
            if pt[0] == "param":
                bt = self.base(t)
                if pt[1] in singles and bt in ("String", "Int") and _c is not None and bt != "Bool":
                    binds[pt[1]] = ("slit", _c) if bt == "String" else ("lit", _c)
                elif bt.__class__ is not tuple or bt[0] in ("app", "fn", "tup", "named"):
                    j = tys.join(binds.get(pt[1]), bt)
                    if j != "conflict":
                        binds[pt[1]] = j
                    elif bt.__class__ is str and binds.get(pt[1]).__class__ is str and not getattr(fd, "tparams", None) is None \
                            and not any(getattr(tp, "holes", None) for tp in fd.tparams or []):
                        self.err(n.line, f"`{fd.name}` needs one type for `{pt[1]}`, but `{p.name}` is a `{tshow(bt)}` where `{tshow(binds[pt[1]])}` was fixed by another argument")
                        return None
                continue
            bt0 = self.base(t)
            if bt0.__class__ is str and bt0 in self.SCAL and pt[0] in ("appv", "fn"):
                shown = tshow(pt) if pt[0] == "fn" else f"{pt[1]}[...]"
                self.err(n.line, f"mismatched types: `{p.name}` of `{fd.name}` is {'a function' if pt[0] == 'fn' else 'a type that takes a type argument'} (`{shown}`), found `{tshow(bt0)}`")
                return None
            if pt[0] == "app" and pt[1] == "Array" and len(pt) > 3 and bt0.__class__ is tuple and bt0[0] == "tup" and len(bt0) == 2 and bt0[1]:
                el = None
                for it in bt0[1]:
                    el = tys.join(el, self.base(it)) if it is not None else "conflict"
                    if el == "conflict":
                        break
                bt0 = ("app", "Array", (None if el == "conflict" else el,), len(bt0[1]))        # a literal `(1, 2)` is an array of size 2
                t = bt0
            hc = self.nominal_clash(pt, self.base(t))
            if hc is not None and not any(getattr(tp, "holes", None) for tp in fd.tparams or []):
                self.err(n.line, f"mismatched types: expected `{tshow(hc[0])}`, found `{tshow(hc[1])}` (in the argument for `{p.name}` of `{fd.name}`)")
                return None
            clash = tys.unify(pt, self.base(t), binds)
            if clash and any(getattr(tp, "holes", None) for tp in fd.tparams or []):
                return None                  # a partly applied type constructor (`Result[_, E]` for `M[_]`) isn't compared yet
            if clash and clash[0].__class__ is tuple and clash[0][0] == "app" and clash[1].__class__ is str:
                self.err(n.line, f"mismatched types: expected `{tshow(clash[0])}`, found `{tshow(clash[1])}` (in the argument for `{p.name}` of `{fd.name}`)")
                return None
            if clash:
                self.err(n.line, f"`{fd.name}` needs one type for its type parameters, but `{p.name}` gets `{tshow(t)}` where `{tshow(clash[0])}` was fixed by another argument"
                         if clash[0] is not None else f"mismatched types in call to `{fd.name}`")
                return None
            if not tys.compatible(tys.subst(pt, binds), t) and not (tys.params_in(pt) - set(binds)):
                self.err(n.line, f"mismatched types: expected `{tshow(tys.subst(pt, binds))}`, found `{tshow(t)}`")
                return None
        self.refuse_runtime_sizes(fd, params, args, n.line)
        for tp in fd.tparams or []:                 # `where N > 0` on a size parameter whose size this call fixes
            sz = binds.get("#" + tp.name)
            if tp.where is not None and not sz.__class__ is int:
                def arg_len(e):
                    lit_n = self.rf_literal_len(e)
                    return R.const(lit_n) if lit_n is not None else self.rf_value_len_form(e, _NoScope())
                sized_i = next((i for i, (p, a) in enumerate(zip(params, args)) if p.type is not None and self.mentions_type(p.type, {"Array"})
                                and (a.expr.__class__ is Name or arg_len(a.expr) is not None)), None)
                sized = args[sized_i].expr if sized_i is not None and args[sized_i].expr.__class__ is Name else None
                lit = arg_len(args[sized_i].expr) if sized_i is not None and sized is None else None
                who = f"the size of `{sized.name}`" if sized is not None else ("the size of the argument" if lit is not None else "the size")
                at_ = ats[sized_i][0] if sized_i is not None else None
                lf0 = arg_len(args[sized_i].expr) if sized_i is not None else None
                if lf0 is not None:
                    # the length is known as a form over the enclosing function's sizes: its `where` and parameters may settle it
                    g0 = self.rf_formula(tp.where, None, {("v", tp.name): lf0}, False)
                    r0 = R.proves(list(self.ifacts), g0) if g0 is not None else "unknown"
                    if r0 == "yes":
                        continue
                    if r0 == "no":
                        self.err(n.line, f"`{fd.name}` needs `{tp.name}` to satisfy its `where` constraint, but {who} here can never satisfy it")
                        continue
                if (at_.__class__ is tuple and at_[0] == "app" and len(at_) > 3 and open_size(at_[3])) or param_sized_by_tparams(getattr(self, "cur_fn", None), sized):
                    # the argument's size is a size parameter of the enclosing function, known only when the program runs
                    self.warn_unverified(n.line, f"`{fd.name}` needs `{tp.name}` to satisfy its `where` constraint, but {who} comes from a size "
                                                 f"parameter of the enclosing function, so this is checked when the program runs.")
                    continue
                if sized is None and lit is not None:
                    # a literal argument of known length, `f(Array[Int][3](...))`: the solver proves the condition on that length
                    goal = self.rf_formula(tp.where, None, {("v", tp.name): lit}, False)
                    r = R.proves(list(self.ifacts), goal) if goal is not None else "unknown"
                    if r == "yes":
                        continue
                    if r == "no":
                        self.err(n.line, f"`{fd.name}` needs `{tp.name}` to satisfy its `where` constraint, but {who} here can never satisfy it")
                        continue
                if sized is not None:
                    # the argument's length is a size the solver knows (a caller's facts, or a result's where): prove the condition there
                    goal = self.rf_formula(tp.where, None, {("v", tp.name): R.atom(("len", sized.name))}, False)
                    r = R.proves(list(self.ifacts), goal) if goal is not None else "unknown"
                    if r == "yes":
                        continue
                    if r == "no":
                        self.err(n.line, f"`{fd.name}` needs `{tp.name}` to satisfy its `where` constraint, but {who} here can never satisfy it")
                        continue
                axes = 1
                for p_, a_ in zip(params, args):
                    if sized is not None and a_.expr is sized and p_.type is not None and isinstance(getattr(p_.type, "groups", None), list) \
                            and len(p_.type.groups) >= 2 and isinstance(p_.type.groups[1], list) and p_.type.groups[1]:
                        axes = len(p_.type.groups[1])
                dims = "3" if axes == 1 else ", ".join(str(i + 2) for i in range(axes))
                hint = (f"give `{sized.name}` a declared shape, such as `{sized.name} Array[Int][{dims}] = ...`" if sized is not None
                        else f"give the argument a declared shape, such as `Array[Int][{dims}]`")
                self.warn_unverified(n.line, f"`{fd.name}` needs `{tp.name}` to satisfy its `where` constraint, but {who} is not known here; "
                                             f"{hint} to check this at compile time instead of runtime.")
            if tp.where is not None and sz.__class__ is int:
                sizes = {q.name: binds["#" + q.name] for q in fd.tparams or [] if binds.get("#" + q.name).__class__ is int}
                if const_eval(tp.where, sizes) is False:
                    if set(sizes) == {tp.name}:
                        self.err(n.line, f"this call to `{fd.name}` gives `{tp.name}` the size {sz}, which fails its `where` constraint")
                    else:
                        known = ", ".join(f"{k2} is {v2}" for k2, v2 in sizes.items())
                        self.err(n.line, f"this call to `{fd.name}` fails the `where` constraint on `{tp.name}` ({known})")
        ret = self.ty_of_type(fd.ret, 0, keep) if fd.ret is not None else None
        if ret is None:
            return None
        if ret.__class__ is tuple and ret[0] == "param":
            return binds.get(ret[1])
        if ret.__class__ is tuple and ret[0] in ("app", "fn", "tup", "appv", "tapp", "qty"):
            return tys.subst(ret, binds)
        return ret if not tys.params_in(ret) else None

    def nominal_clash(self, pt, act):
        """(expected, found) for the first place two applications of the program's own types name different types
        (`Ep[Send[T, S]]` against `Ep[End]`), even when type parameters are still unbound; None when nothing clashes."""
        own = lambda h: h in self.tuples or h in self.enums
        head = lambda t: t[1] if t.__class__ is tuple and t[0] in ("app", "named") and len(t) > 1 else None
        hp, ha = head(pt), head(act)
        if hp is None or ha is None:
            return None
        if hp != ha:
            return (pt, act) if own(hp) and own(ha) else None
        if pt[0] != "app" or act[0] != "app" or len(pt[2]) != len(act[2]):
            return None
        for x, y in zip(pt[2], act[2]):
            if self.nominal_clash(x, y) is not None:
                return (pt, act)
        return None

    def tapp_params(self, t, out, inside):
        """Collect the type parameters that appear inside a type-function application."""
        if t.__class__ is not tuple:
            return
        if t[0] == "param" and inside:
            out.add(t[1])
        for x in t[1:]:
            if x.__class__ is tuple:
                if x and x[0].__class__ is str and x[0] in ("param", "app", "tapp", "tup", "fn", "spread", "appv"):
                    self.tapp_params(x, out, inside or t[0] == "tapp")
                else:
                    for y in x:
                        self.tapp_params(y, out, inside or t[0] == "tapp")

    def generic_tuple(self, td, n, args, ats):
        """`Box(v: 1)`: unify the field types with the arguments, giving `Box[Int]`; a field that clashes is an error."""
        keep = {tp.name for tp in td.tparams}
        fields = list(td.fields or [])
        binds, i = {}, 0
        for a, (t, c) in zip(args, ats):
            if getattr(a, "mod", None) == "spread":
                return None
            if a.label is not None:
                f = next((f for f in fields if f.name == a.label), None)
            else:
                f = fields[i] if i < len(fields) else None
                i += 1
            if f is None:
                continue
            ft = self.ty_of_type(f.type, 0, keep)
            clash = tys.unify(ft, self.base(t), binds)
            if clash:
                grown = self.union_of_children(td, [self.base(x[0]) for x in ats])
                if grown is not None:
                    return grown if grown != "many" else None
                self.err(n.line, f"mismatched types in `{td.name}(...)`: field `{f.name}` expects `{tshow(clash[0])}`, found `{tshow(clash[1])}`")
                return None
        return ("app", td.name, tuple(binds.get(tp.name) for tp in td.tparams))

    def union_of_children(self, td, arg_types):
        """`Mul(Lit(3), Add(...))` where the children are different types: a tuple with one type parameter whose children are the members of
        a union type that lists `Mul[Union]` (an open data type, Guide 24n) is a `Mul[Union]`.  The union that fits every argument; "many"
        when several unions fit (the expected type decides, and the checker leaves the call unchecked); None when none does."""
        if len(td.tparams or []) != 1:
            return None
        found = []
        for name, al in self.aliases.items():
            if al.kind != "union" or al.tparams or al.type.__class__ is not TUnion:
                continue
            mem = [m for m in al.type.members if m.__class__ is TName and m.path[-1] == td.name and m.groups and len(m.groups[0]) == 1
                   and m.groups[0][0].__class__ is TName and m.groups[0][0].path == [name]]
            if not mem:
                continue
            heads = {x.split("[")[0].split(".")[-1] for x in (self.union_members(TName([name], [])) or [])}
            ok = True
            for t in arg_types:
                h = t[1] if t.__class__ is tuple and t[0] in ("named", "app") else t if isinstance(t, str) else None
                if h is None or str(h).split(".")[-1] not in heads:
                    ok = False
            if ok:
                found.append(name)
        if not found:
            return None
        if len(found) > 1:
            return "many"
        return ("app", td.name, (self.ty_of_type(TName([found[0]], [])),))

    def check_tuple_args(self, td, args, ats, line):
        fields = {f.name: f for f in td.fields or []}
        pos = [f for f in td.fields or []]
        if not getattr(td, "spread", None) and not any(getattr(f, "name", None) in (None, "...") for f in pos) \
                and not any(getattr(a, "mod", None) for a in args) and not any(x.__class__ in (PH, Slot) for x in (getattr(a, "expr", None) for a in args)) \
                and not (len(args) == 1 and args[0].label is None
                         and not (ats and (ats[0][0] in INTS or ats[0][0] in ("String", "Bool", "Float", "Char", "Decimal")))):   # one bare argument may be a tuple to unpack, but a plain number or string cannot
            unlabeled = [a for a in args if a.label is None]
            covered = {a.label for a in args if a.label is not None} | {f.name for f in pos[:len(unlabeled)]}
            need = [f.name for f in pos if getattr(f, "default", None) is None and f.name not in covered]
            if need:
                self.err(line, f"`{td.name}` needs a value for " + ", ".join(f"`{x}`" for x in need))
            elif len(unlabeled) > len(pos):
                self.err(line, f"`{td.name}` has {len(pos)} field{'s' if len(pos) != 1 else ''}, but {len(unlabeled)} values are given")
        if pos and all(getattr(f, "name", 0) is None for f in pos) and not any(getattr(a, "mod", None) or a.label is not None for a in args) \
                and not any(x.__class__ in (PH, Slot) for x in (getattr(a, "expr", None) for a in args)) and len(args) != len(pos):
            one = ats[0][0] if len(args) == 1 and ats else None
            if not (one.__class__ is tuple and one[0] in ("tup", "named")):         # one bare tuple may be unpacked into the fields
                self.err(line, f"`{td.name}` has {len(pos)} field{'s' if len(pos) != 1 else ''}, but {len(args)} value{'s' if len(args) != 1 else ''} {'are' if len(args) != 1 else 'is'} given")
        i = 0
        spread = False
        for a, (t, c) in zip(args, ats):
            if getattr(a, "mod", None) == "spread":
                spread = True                      # `P(...p, age: 31)`: the names after the spread must still be fields
                continue
            if a.label is not None:
                f = fields.get(a.label)
                if f is None:
                    self.err(line, f"`{td.name}` has no field `{a.label}`")
                    continue
            else:
                if spread or i >= len(pos):
                    return
                f = pos[i]
                i += 1
            self.compat(self.ty_of_type(f.type), t, c, line)
            if f.type.__class__ is TFn and not getattr(td, "tparams", None):
                self.check_stored_type(t, self.ty_of_type(f.type), line)
            if getattr(a, "expr", None) is not None and not getattr(td, "tparams", None):
                self.tag_value(a.expr, f.type, t)
                self.tag_declared(a.expr, f.type)
            if getattr(a, "expr", None).__class__ is Lambda and f.type.__class__ is TFn and not getattr(td, "tparams", None) \
                    and self.cur_sc is not None and not self.type_mentions_param(f.type):
                self.check_stored_closure(a.expr, self.cur_sc, line, self.ty_of_type(f.type))

    def hidden_foreign_param(self, p):
        """A foreign parameter the caller does not supply: a length filled in by the call, or an out-handle."""
        d = p.default
        if d is not None and d.__class__ is Call and d.fn.__class__ is Name and d.fn.name in ("len", "size_of"):
            return True
        if p.type.__class__ is TName and p.type.path[-1] == "UserData":
            return True
        return p.mod == "ref" and p.type.__class__ is TName and p.type.path[-1] in self.handle_types
