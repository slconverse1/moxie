"""Types checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
from .check_base import is_choice_state, PRELUDE_VALUE_NAMES
from .check_base import const_in_ctx
from .check_base import (
    CT,
    TF_TAIL_FUEL,
    Diag,
    INTS,
    NOANY,
    TF_MAX_NODES,
    _tn,
    const_eval,
    copy,
    subst_t,
    tshow,
    tys,
    units,
)


def _Checker():
    """The Checker class, looked up when a method runs: check.py imports this module, so it can't be imported at the top."""
    from .check import Checker
    return Checker



def _has_pvar(t, seen=None):
    """True when a type still contains a pattern variable.  Walks each shared part once, so a result that shares its
    sub-results is not expanded into its full tree."""
    if seen is None:
        seen = set()
    if id(t) in seen:
        return False
    if isinstance(t, tuple):
        seen.add(id(t))
        if t and t[0] == "pvar":
            return True
        return any(_has_pvar(x, seen) for x in t)
    if isinstance(t, list):
        seen.add(id(t))
        return any(_has_pvar(x, seen) for x in t)
    return isinstance(t, str) and t.startswith("pvar")



def size_slot_params(t, out=None):
    """The type parameters that stand for an array size inside `t` (an ("app", head, args, size) node whose size is a parameter)."""
    if out is None:
        out = []
    if isinstance(t, tuple):
        if t and t[0] == "app" and len(t) > 3 and isinstance(t[3], tuple):
            terms = t[3][1:] if t[3] and t[3][0] == "shape" else (t[3],)
            for k in terms:
                if isinstance(k, tuple) and k and k[0] == "param":
                    out.append(k[1])
        for x in t:
            size_slot_params(x, out)
    elif isinstance(t, list):
        for x in t:
            size_slot_params(x, out)
    return out


def is_size_arg(a):
    """A type argument that can stand for an array size: a whole number, a size parameter or pattern variable, or a type-level number."""
    if isinstance(a, bool):
        return False
    if isinstance(a, int):
        return True
    return isinstance(a, tuple) and bool(a) and a[0] in ("lit", "param", "pvar", "tapp", "app", "shape")



def _has_tag(t, tags, seen):
    """True when a type-tuple tree holds one of the string tags, walking each shared part once (repr would expand a DAG);
    an explicit stack, so a deeply nested type does not overflow the Python stack."""
    todo = [t]
    while todo:
        x = todo.pop()
        if isinstance(x, str):
            if x in tags:
                return True
        elif isinstance(x, (tuple, list)):
            if id(x) in seen:
                continue
            seen.add(id(x))
            todo.extend(x)
    return False

def _too_deep(args, limit=120):
    """True when a type-tuple tree nests deeper than `limit` (walked with an explicit stack, so it cannot overflow)."""
    todo = [(a, 0) for a in args]
    seen = set()
    while todo:
        x, d = todo.pop()
        if d > limit:
            return True
        if isinstance(x, (tuple, list)) and id(x) not in seen:
            seen.add(id(x))
            todo.extend((y, d + 1) for y in x if isinstance(y, (tuple, list)))
    return False

def _concrete(args):
    """True when a type function's arguments are fully known: no parameter, pattern variable or rigid variable is left in them."""
    return not _has_tag(args, ("param", "pvar", "rigid"), set())

def _mentions_pvar(args):
    return any(_has_tag(a, ("pvar",), set()) for a in args)


class TypesMixin:

    # ------------------------------------------------------------ types
    def const_int(self, e):
        c = e.__class__
        if c is Name:
            v = getattr(self, "_csc", None)
            v = v.find(e.name) if v is not None else None
            return v.cv if v is not None else None
        if c is IntLit and not e.suffix:
            return e.v
        if c is IntLit:
            return e.v
        if c is Unary and e.op == "-":
            v = self.const_int(e.e)
            return -v if v is not None else None
        if c is Call:
            v = const_in_ctx(e, {})
            return v if isinstance(v, int) and not isinstance(v, bool) else None
        if c is Field and e.obj.__class__ is Name:
            v = getattr(self, "_csc", None)
            v = v.find(e.obj.name) if v is not None else None
            return v.cfields.get(e.name) if v is not None and v.cfields else None
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.const_int(e.l), self.const_int(e.r)
            if a is None or b is None:
                return None
            return a + b if e.op == "+" else a - b if e.op == "-" else a * b
        return None



    def dual_ty(self, t):
        """The type of the other end of a conversation: `Send` and `Recv` swap, `Pick` and `Offer` swap, and what follows is dualled too
        (`End` is its own dual).  A part not yet known stays unknown."""
        if t.__class__ is not tuple or len(t) < 2:
            return t
        head = str(t[1]).rsplit(".", 1)
        base, pre = head[-1], (head[0] + ".") if len(head) == 2 else ""
        if t[0] == "app" and base in self.SESSION_DUAL:
            return ("app", pre + self.SESSION_DUAL[base], tuple(self.dual_ty(x) if i == len(t[2]) - 1 or base in ("Pick", "Offer") else x
                                                              for i, x in enumerate(t[2])))
        return t

    def ty_of_type(self, t, depth=0, keep=None, top=True):
        r = self._ty_of_type0(t, depth, keep, top)
        if r.__class__ is tuple and len(r) == 3 and r[0] == "app" and str(r[1]).rsplit(".", 1)[-1] == "Peer" and len(r[2]) == 1 \
                and r[2][0].__class__ is tuple and r[2][0][0] == "app":
            return self.dual_ty(r[2][0])               # `session.Peer[Client]` is the type of the other end of `Client`
        return r

    def unknown_qualified(self, t, keep=None):
        """True when the qualified name `t` (`pkg.T`, `Names.Item`) names no package, type, interface, alias or type parameter."""
        base = t.path[0]
        if (keep and base in keep) or base in self.fn_tparams or base in self.pv or base in self.any_params:
            return False
        if base in self.tuples or base in self.enums or base in self.aliases:
            return False
        dn = ".".join(t.path)
        if dn in self.pkg_types or dn in self.aliases or dn in self.iface_decls or dn in self.tuples or dn in self.enums:
            return False                                      # a package's own type, interface, alias or enum or tuple
        known = {n.split(".")[0] for n in set(self.pkg_types) | set(self.iface_decls) | set(self.pkg_calls)
                 | set(self.tuples) | set(self.enums) | set(self.aliases) if "." in n}
        from .stdpkg import find_std
        if find_std([base]) is not None:
            return False                                      # a package that ships with Moxie: its types load when it is used
        return base not in known

    def fn_param_ty(self, t, depth, keep):
        """A parameter of a written function type: an `any I` parameter is the checker's `any` type, so an argument of a concrete
        type that implements I fits it, and a function that takes only a concrete type does not fit it."""
        if t.__class__ is TAny:
            self.check_iface_names([t.iface] + list(t.also or []), t.line, "")
            return ("any", tuple(_tn(x) for x in [t.iface] + list(t.also or [])), "", tuple(self.any_keys(t) or ()))
        return self.ty_of_type(t, depth + 1, keep, False)

    def _ty_of_type0(self, t, depth=0, keep=None, top=True):
        """The checker's type for a written type.  `keep` names type parameters to return as ("param", n) (a callee's own);
        the enclosing function's parameters show only inside an application, so a bare `T` stays unknown."""
        if t is None or depth > 8:
            return None
        c = t.__class__
        if c is TUnit:
            return "Unit"
        if c is TAny:                                         # the `any` type itself is not converted here, but its interfaces must exist
            self.check_iface_names([t.iface] + list(t.also or []), t.line, "")
            return None
        if c is TResolved:                                 # a type the checker has already worked out (a specialised pack function)
            return t.ty
        if c is TName and is_choice_state(self, t):
            # a choice's state takes any number of branches, so it is not a declared tuple: its arguments are converted one by one
            return ("app", "session." + t.path[1], tuple(self.ty_of_type(a, depth + 1, keep, False) for a in t.groups[0]))
        if c is TName and not t.groups and (".".join(t.path) in getattr(self, "protocol_decls", {})
                                            or len(t.path) == 1 and (t.path[0] in getattr(self, "protocol_role_names", ())
                                                                     or t.path[0] in getattr(self, "protocol_label_names", ()))):
            return ("named", ".".join(t.path))             # a protocol (`Pay`, or `shop.Pay` from an import), or one of its roles, as a type argument of `session.Role`
        if c is TStatic:
            return self.ty_of_type(t.inner, depth + 1, keep, top)
        if c is TExpr:
            return self.type_num(t.expr, depth, keep)
        if c is TBound:
            return ("bound", ("pvar", t.name), (t.iface,) + tuple(t.also or []))
        if c is TFn:
            ps = tuple(self.fn_param_ty(p[1] if isinstance(p, tuple) else p, depth, keep) for p in (t.params or []))
            ft = ("fn", ps, self.ty_of_type(t.ret, depth + 1, keep, False) if t.ret is not None else "Unit")
            if t.caps is not None:           # `(Int) -> Int with (Int)`: a closure type, by the types it captures
                ft += (tuple(sorted(tys.show(self.ty_of_type(x, depth + 1, keep, False)) for x in t.caps)),)
            if getattr(t, "recv", None) is not None:
                # a receiver function type (`Config.() -> Config`): a lambda checked against it has `self` as its receiver
                self.recv_fn_types = getattr(self, "recv_fn_types", set()) | {ft}
            return ft
        if c is TTuple and any(lab == "..." and ft is None for lab, ft in t.items):
            fields = [(lab, ft) for lab, ft in t.items if not (lab == "..." and ft is None)]
            if any(lab is None or lab == "..." for lab, _ft in fields):
                return None                       # `(String, ...)`: an open tuple type names its fields; reported where it is declared
            return ("rowtup", tuple(self.ty_of_type(ft, depth + 1, keep, False) for _l, ft in fields),
                    tuple(self.tuple_label(lab, keep) for lab, _ft in fields))
        if c is TTuple:
            items = tuple(("spread", self.ty_of_type(ft, depth + 1, keep, False)) if lab == "..." else
                          self.ty_of_type(ft, depth + 1, keep, False) for lab, ft in t.items)
            labs = tuple(None if lab == "..." else self.tuple_label(lab, keep) for lab, ft in t.items)
            return ("tup", items, labs) if any(l is not None for l in labs) else ("tup", items)
        if c is TApp:
            from .typelam import reduce_app, TypeLambdaError
            try:
                return self.ty_of_type(reduce_app(t), depth + 1, keep, top)
            except TypeLambdaError:
                return None
        if c is TName and len(t.path) == 2 and ".".join(t.path) in self.pkg_types:
            return self.ty_of_type(TName([".".join(t.path)], t.groups, line=getattr(t, "line", 0)), depth, keep, top)
        if c is TName and len(t.path) == 2 and not t.groups:
            r = self.assoc_type(t.path[0], t.path[1], keep)
            if r is None and self.unknown_qualified(t, keep):
                self.err(getattr(t, "line", 0) or self.cur_line, f"unknown type `{'.'.join(t.path)}`")
            return r
        if c is TName and len(t.path) == 2 and not t.groups:
            dn = ".".join(t.path)                        # `pkg.Meters`: an opaque type another package exports keeps its name
            al = self.aliases.get(dn)
            if al is not None and al.kind == "opaque" and not al.tparams:
                return ("named", dn)
            return None
        if c is not TName or len(t.path) != 1:
            return None
        n = t.path[0]
        if n in self.pv and not t.groups:
            return ("pvar", n)
        if keep and n in keep:
            if not t.groups:
                return ("param", n)
            g0 = t.groups[0] if isinstance(t.groups[0], list) else [t.groups[0]]
            return ("appv", n, tuple(self.ty_of_type(x, depth + 1, keep, False) for x in g0))
        if n in self.fn_tparams:
            if not t.groups:
                return ("rigid", n)
            g0 = t.groups[0] if isinstance(t.groups[0], list) else [t.groups[0]]
            return ("appv", n, tuple(self.ty_of_type(x, depth + 1, keep, False) for x in g0))
        if n == "Collection" and not self.sig_mode and n not in self.tuples and n not in self.enums and n not in self.aliases \
                and n not in self.iface_decls:
            return None                                 # written in a program it is already an error, so leave it unknown
        app = self.app_type(t, n, depth, keep)
        if app is not None:
            return tys.dl_tag(app) if getattr(t, "dl", False) else app
        if n in INTS or n in ("Double", "Float"):
            q = self.qty_from_groups(t, n, keep)
            if q is not None:
                return q
        if n in INTS:
            g = t.groups
            if g and g[0] and n != "BigInt":
                x = g[0][0] if isinstance(g[0], list) else g[0]
                if x.__class__ is TExpr and x.expr.__class__ is RangeE:
                    lo, hi = self.const_int(x.expr.lo), self.const_int(x.expr.hi)
                    if lo is not None and hi is not None:
                        return ("bounded", lo, hi if x.expr.incl else hi - 1)
            if n == "BigInt":
                bk = self.big_key(t)
                return tys.Sized(bk) if bk else "Int"
            return tys.Sized(n) if n in self.INTW and n != "Int" else "Int"
        if n in ("Double", "Float"):
            return "Float"
        if n in ("String", "Bool", "Char", "Unit", "Decimal"):
            return n
        if n in self.RES_NAMED and not t.groups and n not in self.tuples \
                and n not in self.enums and n not in self.aliases:
            return ("named", n)
        if n in PRELUDE_VALUE_NAMES and n != "Secret" and not t.groups and n not in self.tuples \
                and n not in self.enums and n not in self.aliases:
            return ("named", n)                   # a prelude value type: its interfaces are in PRELUDE_VALUE_IMPLS
        if n == "Secret" and n not in self.tuples and n not in self.enums and n not in self.aliases:
            return ("secret",)
        if n in self.aliases:
            a = self.aliases[n]
            if a.kind == "alias" and not a.tparams:
                return self.ty_of_type(a.type, depth + 1)
            if a.kind == "opaque" and not a.tparams:
                return ("named", n)
            return None
        if n in self.tuples and not self.tuples[n].tparams:
            return ("named", n)
        if n in self.enums and not self.enums[n].tparams:
            return ("named", n)
        if n in self.consts and not t.groups and not self.sig_mode:
            self.err(self.cur_line, f"`{n}` is a value, not a type: a type argument is a type or a literal such as `\"name\"` or `3`")
        return None

    def qty_from_groups(self, t, n, keep=None):
        """`Double[m/s]` or `Int[m]`: a number with a unit, when the argument spells declared units."""
        g = t.groups
        if not (g and g[0]) or n == "BigInt" or (not self.unit_dims and n not in ("Double", "Float")):
            return None
        x = g[0][0] if isinstance(g[0], list) else g[0]
        if x.__class__ is TName and len(x.path) == 1 and not x.groups:
            pairs = [(x.path[0], 1)]
        elif x.__class__ is not TExpr or x.expr.__class__ is RangeE:
            return None
        else:
            pairs = units.from_expr(x.expr)
        if not pairs:
            return None
        uvar = lambda nm: nm not in self.unit_dims and (nm in self.fn_tparams or bool(keep and nm in keep))
        if n in ("Double", "Float") and any(uvar(nm) for nm, _e in pairs) and all(nm in self.unit_dims or uvar(nm) for nm, _e in pairs):
            d = ()                                  # `Double[U]` in a generic function: `U` stands for a unit, written `'U` inside the dimension
            for nm, e in pairs:
                d = units.mul(d, units.power(self.unit_dims[nm] if nm in self.unit_dims else (("'" + nm, 1),), e))
            return self.qty_type("Float", d)
        if not all(nm in self.unit_dims for nm, _e in pairs):
            if n in ("Double", "Float") and not self.sig_mode:
                bad = next(nm for nm, _e in pairs if nm not in self.unit_dims)
                self.err(getattr(t, "line", 0) or self.cur_line, f"`{bad}` is not a unit: declare it with `unit {bad}` before writing `{n}[{bad}]`")
            return None
        if n not in ("Double", "Float") and self.whole_scale_error(pairs, "/".join(nm if e == 1 else f"{nm}^{e}" for nm, e in pairs), getattr(t, "line", 0) or self.cur_line):
            return None
        return self.qty_type("Float" if n in ("Double", "Float") else "Int", self.dims_of(pairs, 0))

    def any_names(self, t):
        """The interfaces of an `any A + B` as a tuple of names, when every one is declared in this program; else None."""
        names = tuple(_tn(x) for x in [t.iface] + list(t.also or []))
        return names if all(nm in self.iface_decls for nm in names) else None

    def check_any_args(self, n, fn, args, ats):
        """A call to a function whose parameter is `any A + B` (or `any A`): a known argument type must implement every interface."""
        decls = self.fns.get(fn.name)
        if not decls or len(decls) != 1:
            return
        d = decls[0]
        for p, a, (t, _c) in zip(d.params or [], args, ats):
            if p.type.__class__ is not TAny or t is None:
                continue
            t = self.base(t)
            if t.__class__ is tuple and t[0] == "any":
                missing = [i for i in [_tn(p.type.iface)] + [_tn(x) for x in p.type.also or []] if i not in t[1]]
            else:
                missing = [i for i in [_tn(p.type.iface)] + [_tn(x) for x in p.type.also or []] if self.implements(t, i) is False]
            if missing:
                want = " + ".join([_tn(p.type.iface)] + [_tn(x) for x in p.type.also or []])
                self.err(n.line, f"`{tshow(t)}` doesn't implement `{missing[0]}`, which `any {want}` needs for `{p.name}`")


    def interface_known(self, name):
        """True when `name` (written without a package) is an interface the program, the prelude or the checker knows."""
        from .decls import PRELUDE_IFACES
        if name in self.iface_decls or name in PRELUDE_IFACES or name in self.builtin_ifaces() or name in ("Has", "Monoid", "Semigroup", "Dynable", "MonadCont", "MonadError", "MonadReader", "MonadState",
                                                                                       "MonadTrans", "MonadWriter"):
            return True
        return name in self.aliases or name in self.tuples or name in self.enums          # a bound may also name a type alias

    def check_iface_names(self, ifaces, line, where):
        if any(st.__class__ is ImportDecl for st in getattr(self, "prog_stmts", None) or ()):
            return                                               # an imported name may be an interface this file does not declare
        for t in ifaces:
            if t.__class__ is TName and len(t.path) == 1 and t.path[0] not in self.pv and not self.interface_known(t.path[0]):
                self.err(getattr(t, "line", 0) or line, f"unknown interface `{t.path[0]}`{where}")

    def builtin_ifaces(self):
        """The built-in interfaces that no source declares, as parsed declarations, so an `impl` of one can leave its types out."""
        t = type(self).__dict__.get("_builtin_ifaces")
        if t is None:
            from .parser import parse_program
            t = {d.name: d for d in parse_program(self.BUILTIN_IFACE_SRC).stmts if d.__class__ is IfaceDecl}
            type(self)._builtin_ifaces = t
        return t

    def fill_impl_sigs(self, stmts):
        """An `impl` member may leave out the parameter types and the result type its interface already fixes: `fn info(self, msg)`.
        They are copied from the interface's member, with `Self` and the interface's own type parameters replaced."""
        import copy

        def sub(t, mp):
            if t.__class__ is TName and not t.groups and len(t.path) == 1 and t.path[0] in mp:
                return copy.deepcopy(mp[t.path[0]])
            if isinstance(t, list):
                return [sub(x, mp) for x in t]
            if isinstance(t, tuple):
                return tuple(sub(x, mp) for x in t)
            if hasattr(t, "_fields"):
                n = copy.copy(t)
                for f in t._fields:
                    setattr(n, f, sub(getattr(t, f), mp))
                return n
            return t
        for st in stmts:
            if st.__class__ is not ImplDecl or st.iface is None or st.iface.__class__ is not TName or not st.iface.path:
                continue
            for m in st.members or []:
                if m.__class__ is not FnDecl or m.body is None:
                    continue
                untyped = [p for p in m.params or [] if p.name and p.name != "self" and p.type is None and not p.variadic]
                found = self.iface_member(st.iface.path[-1], m.name)
                user_iface = found is not None
                d = self.iface_decls.get(st.iface.path[-1])
                if found is None:
                    d = self.builtin_ifaces().get(st.iface.path[-1])
                    found = next(((x, set()) for x in (d.members if d else []) if x.__class__ is FnDecl and x.name == m.name), None)
                if found is None:
                    continue
                im = found[0]
                if not untyped and m.ret is not None and not user_iface:
                    continue
                mp = {"Self": st.target}
                args = st.iface.groups[0] if st.iface.groups else []
                for tp, a in zip(getattr(d, "tparams", None) or [], args):
                    mp[tp.name] = a
                ips, mps = list(im.params or []), list(m.params or [])
                if ips and ips[0].name == "self":
                    ips = ips[1:]
                if mps and mps[0].name == "self":
                    mps = mps[1:]
                if len(ips) != len(mps):
                    continue                                   # the arity check reports it
                if user_iface:
                    for ip, mpm in zip(ips, mps):
                        if ip.name and mpm.name and ip.name != mpm.name and ip.name != "self":
                            self.err(m.line, f"parameter `{mpm.name}` of `{m.name}` is called `{ip.name}` in interface `{st.iface.path[-1]}`: an impl keeps the interface's parameter names, so that a call is labeled the same way through the interface and on the type")
                for ip, mpm in zip(ips, mps):
                    if mpm.name and mpm.name != "self" and mpm.type is None and ip.type is not None:
                        mpm.type = sub(ip.type, mp)
                        if mpm.mod is None:
                            mpm.mod = ip.mod
                if m.ret is None and im.ret is not None:
                    m.ret = sub(im.ret, mp)

    def iface_member(self, iname, name, seen=None):
        """(the member's FnDecl, the associated-type names of its interface) for `name` in the interface or those it embeds."""
        seen = set() if seen is None else seen
        d = self.iface_decls.get(iname)
        if d is None or iname in seen:
            return None
        seen.add(iname)
        assoc = {m.name for m in d.members or [] if m.__class__ is AliasDecl}
        for m in d.members or []:
            if m.__class__ is FnDecl and m.name == name:
                return m, assoc
        for e in d.embeds or []:
            r = self.iface_member(_tn(e), name, seen)
            if r is not None:
                return r
        return None

    def any_fn_result(self, n, sc, fn, args):
        """`first_of(a)` where `fn first_of(c: any Container) c.Item` and a is itself a parameter typed `any`: the result is `a.Item`."""
        d = self.fns[fn.name][0]
        r = d.ret
        if r.__class__ is not TName or len(r.path) != 2 or r.groups or len(args) != len(d.params or []):
            return None
        for p, a in zip(d.params, args):
            if p.name == r.path[0] and p.type.__class__ is TAny and getattr(a, "expr", None).__class__ is Name:
                at = self.any_vars.get(sc.find(a.expr.name))
                if at is not None and at[1] == self.any_names(p.type):
                    return ("hid", at[2], r.path[1])
        return None

    def any_member_call(self, n, sc, fn, ats):
        """`a.m(args)` where a is a parameter typed `any I`: a member whose result or parameter is an associated type of I has the type
        `a.Item`, which belongs to this one value."""
        v = sc.find(fn.obj.name)
        at = self.any_vars.get(v) if v is not None else None
        if at is None:
            return NOANY
        found = next((f for f in (self.iface_member(i, fn.name) for i in at[1]) if f is not None), None)
        if found is None:
            return NOANY
        d, assoc = found
        if d.name not in ("==", "<"):
            for p in d.params or []:
                if p.type.__class__ is TName and p.type.path == ["Self"] and not p.type.groups:
                    msg = (f"`{fn.name}` takes a `Self`, so it can't be called on `{fn.obj.name}`, an `any {'`, `'.join(at[1])}` "
                           f"(its type is hidden, so the other value might not have the same type): write a generic function, "
                           f"`fn f[T {at[1][0]}](a T, b T)`, or branch on the concrete types with `when`")
                    if not any(x.line == n.line and x.msg == msg for x in self.diags):
                        self.err(n.line, msg)
                    break

        def mentions(t):
            if t.__class__ is not TName:
                return False
            if (len(t.path) == 1 and t.path[0] in assoc and not t.groups) or (len(t.path) == 2 and t.path[0] == "Self" and t.path[1] in assoc):
                return True
            return any(mentions(g) for grp in t.groups or [] for g in (grp if isinstance(grp, (list, tuple)) else [grp]))

        def own(t):
            if t.__class__ is TName and len(t.path) == 1 and t.path[0] in assoc and not t.groups:
                return ("hid", at[2], t.path[0])
            if t.__class__ is TName and len(t.path) == 2 and t.path[0] == "Self" and t.path[1] in assoc:
                return ("hid", at[2], t.path[1])
            if t.__class__ is TName and t.groups and mentions(t):
                # `Result[Item, Error]`, `Option[Item]`, `List[Item]`: the type with the hidden part put back in
                args = []
                for grp in t.groups:
                    for g in (grp if isinstance(grp, (list, tuple)) else [grp]):
                        args.append(own(g) if mentions(g) else self.ty_of_type(g))
                if any(x is None for x in args):
                    return None
                return ("app", t.path[-1], tuple(args))
            return None
        # the arguments pair with the parameters after the receiver `self`, which is not passed in `ats`
        for p, (act, const) in zip([q for q in d.params or [] if q.name != "self"], ats):
            exp = own(p.type) if p.type is not None else None
            if exp is not None and act is not None:
                self.compat(exp, self.base(act), const, n.line, "argument")
        r = own(d.ret) if d.ret is not None else None
        return r if r is not None else (None if d.ret is not None else NOANY)

    def assoc_type(self, base, member, keep):
        """`Names.Item` (a concrete type) is what its impl says; `C.Item` for a parameter stays symbolic until C is known."""
        if base in self.any_params:                        # a.Item for a parameter a: its own hidden type, or its concrete type's
            at = self.any_params[base]
            if at.__class__ is tuple and at[0] == "any":
                return ("hid", at[2], member)
            return self.assoc_of(at[1], member) if at.__class__ is tuple and at[0] in ("named", "app") else None
        if keep and base in keep:
            return ("tapp", "@" + member, (("param", base),))
        if base in self.fn_tparams:
            return ("tapp", "@" + member, (("rigid", base),))
        if base in self.pv:
            return ("tapp", "@" + member, (("pvar", base),))
        return self.assoc_of(base, member)

    def assoc_of(self, name, member):
        ast = self.assoc.get((name, member))
        if ast is None:
            return None
        saved, self.fn_tparams = self.fn_tparams, ()
        try:
            return self.ty_of_type(ast, 1, None, False)
        finally:
            self.fn_tparams = saved

    def tuple_label(self, lab, keep):
        """A field name in a tuple type.  Inside a type function's arms a name that is a parameter of the function or a variable of
        the pattern stands for a name (a string type), so `(K: T, ...Rest)` finds the field called by the type given for K."""
        if lab is None or lab == "_":
            return None
        if self.in_tfun:
            if keep and lab in keep:
                return ("param", lab)
            if lab in self.pv:
                return ("pvar", lab)
        return lab

    def unfold(self, t):
        """A declared tuple type as the labeled tuple of its fields (a generic one with its arguments filled in)."""
        td = self.tuples.get(t[1])
        if td is None or td.__class__ is not TupleDecl:
            return None
        keep = {tp.name for tp in td.tparams or []}
        binds = dict(zip([tp.name for tp in td.tparams or []], t[2])) if t[0] == "app" else {}
        if keep and t[0] != "app":
            return None
        saved, self.fn_tparams, self.in_tfun = self.fn_tparams, (), False
        try:
            items = [self.ty_of_type(f.type, 0, keep or None, False) for f in td.fields or []]
        finally:
            self.fn_tparams = saved
        r = ("tup", tuple(tys.subst_partial(i, binds) if i is not None and keep else i for i in items),
             tuple(f.name for f in td.fields or []))
        return r

    # ------------------------------------------------------------ type functions (`type F[T] = when T: ...`)
    def tfun(self, name):
        """(parameter names, scrutinee type, [(pattern, result)]) for a type function, built once from its declaration."""
        tf = self.tfuns.get(name)
        if tf is not None:
            return tf
        a = self.aliases[name]
        params = [tp.name for tp in a.tparams]
        self.tfuns[name] = tf = (params, None, [])         # entered first, so an arm that names the function itself finds it
        saved_pv, saved_tp, saved_tf = self.pv, self.fn_tparams, self.in_tfun
        self.fn_tparams = ()
        self.in_tfun = True
        try:
            keep = set(params)
            scrut = self.ty_of_type(a.type.scrut, 0, keep, False)
            arms = []
            for pat, res, guard in a.type.arms:
                self.pv = frozenset(self.pattern_vars(pat, keep))
                p = self.ty_of_type(pat, 0, keep, False)
                r = self.ty_of_type(res, 0, keep, False)
                arms.append((p, r, (guard, self.pv, keep) if guard is not None else None))
            self.tfuns[name] = tf = (params, scrut, arms)
        finally:
            self.pv, self.fn_tparams, self.in_tfun = saved_pv, saved_tp, saved_tf
        return tf

    def pattern_vars(self, pat, params):
        """The names a pattern binds: a bare name that is not a known type and not a parameter of the type function."""
        out = []

        def walk(x):
            c = x.__class__
            if c is TName:
                if len(x.path) == 1 and not x.groups:
                    nm = x.path[0]
                    if nm not in params and not self.known_type_name(nm) and nm not in out:
                        out.append(nm)
                for g in x.groups or []:
                    for y in g if isinstance(g, list) else [g]:
                        walk(y)
            elif c is TBound:
                if x.name not in params and x.name not in out:
                    out.append(x.name)
            elif c is TTuple:
                for lab, y in x.items:
                    if lab and lab not in ("...", "_") and lab not in params and lab not in out:
                        out.append(lab)
                    walk(y)
            elif c is TFn:
                for lab, y in x.params:
                    walk(y)
                walk(x.ret)
            elif c is TExpr and x.expr.__class__ is Name:
                nm = x.expr.name
                if nm not in params and nm not in out:
                    out.append(nm)
        walk(pat)
        return out

    def known_type_name(self, nm):
        return (nm in INTS or nm in ("Double", "Float", "String", "Bool", "Char", "Unit", "Decimal", "Secret") or nm in self.BUILTIN_GENERICS
                or nm in self.tuples or nm in self.enums or nm in self.aliases or nm in self.ifaces)

    def apply_tfun(self, name, args):
        return self.reduce_tapp(name, tuple(args))

    def reduce_tapp(self, name, args):
        """Apply the type function `name` to `args`.  A result that is the same function applied again is reduced here in a loop, so
        an accumulator-style type function does not nest one level per step.  A `memo` type function remembers finished reductions,
        so the same call costs nothing the second time.  A call that is already being reduced further up is a cycle, reported at once
        rather than after the fuel runs out, whether or not the function is `memo`."""
        if name.startswith("@") or name not in self.aliases:
            return self._reduce_tapp(name, args)
        memo = getattr(self.aliases[name], "memo", None)       # only a `memo type` keeps its results
        key = (name, repr(args))
        if memo and key in self.tf_memo:
            return self.tf_memo[key]
        if key in self.tf_stack:
            if any(a is None for a in args):               # an unknown argument was reported where it was written
                return None
            self.err(self.cur_line, f"type function `{name}` is applied to the same types inside its own arm "
                     f"(`{name}[{', '.join(tys.show(a) for a in args)}]`), so it never reaches an arm that ends")
            return None
        seen = [key]
        self.tf_stack.append(key)
        self.tf_depth += 1                     # the whole loop is one use, so its steps share one fuel budget
        if self.tf_depth == 1:
            self.tf_steps = 0
            self.tf_tail = 0
            self.tf_trail = []
            self.tf_big = False
        try:
            r = self._reduce_tapp(name, args)
            while r.__class__ is tuple and len(r) >= 3 and r[0] == "tapp" and r[1] == name and _concrete(r[2]):
                self.tf_steps -= 1                 # a tail step is not a nested reduction: it has its own, larger budget
                self.tf_tail += 1
                grew = _too_deep(r[2]) or sum(tys.tree_size(a) for a in r[2]) > TF_MAX_NODES
                if self.tf_tail > TF_TAIL_FUEL or grew:
                    self.err(self.cur_line, f"type function `{name}` did not finish in {TF_TAIL_FUEL} steps of a loop" + (" (its argument grew too large)" if grew else "")
                             + f" (last: `{name}[{', '.join(tys.show(a)[:60] for a in r[2])}]`); it may never reach an arm that ends")
                    r = None
                    break
                k2 = (name, repr(r[2]))
                if memo and k2 in self.tf_memo:
                    r = self.tf_memo[k2]
                    break
                if k2 in self.tf_stack:
                    self.err(self.cur_line, f"type function `{name}` is applied to the same types inside its own arm "
                             f"(`{name}[{', '.join(tys.show(a) for a in r[2])}]`), so it never reaches an arm that ends")
                    r = None
                    break
                seen.append(k2)
                self.tf_stack.append(k2)
                r = self._reduce_tapp(name, r[2])
            if r.__class__ is tuple and len(r) == 3 and r[0] == "tapp" and r[1] != name and not r[1].startswith("@"):
                r = self.reduce_tapp(r[1], r[2])     # another function's application, reduced as tys.subst would have
        finally:
            self.tf_depth -= 1
            for _ in seen:
                self.tf_stack.pop()
        if memo and r is not None and not _has_pvar(r):
            for k in seen:
                self.tf_memo[k] = r
        return r

    def _reduce_tapp(self, name, args):
        """One reduction: the first arm whose pattern matches gives the result.  When the argument is not known well enough to choose
        an arm the application stays symbolic (a type parameter) or unknown (None).  Each reduction costs one unit of fuel; a use that
        spends `tf_fuel` units is an error, so a type function that never ends cannot hang the checker."""
        if name.startswith("@"):
            base = args[0]
            if base is None:
                return None
            if tys._stuck(base) or _mentions_pvar(args):
                return ("tapp", name, args)
            key = base if isinstance(base, str) else base[1] if base[0] in ("named", "app") else None
            return self.assoc_of(key, name[1:]) if key is not None else None
        if name not in self.aliases or self.aliases[name].type.__class__ is not TMatch:
            return None
        if _mentions_pvar(args):
            return ("tapp", name, args)            # the arm is still being written down: leave the call as it is
        self.tf_depth += 1
        if self.tf_depth == 1:
            self.tf_steps = 0
            self.tf_trail = []
            self.tf_big = False
        try:
            self.tf_steps += 1
            self.tf_trail.append((name, args))
            big = sum(tys.tree_size(a) for a in args) > TF_MAX_NODES
            if self.tf_steps > self.tf_fuel or big:
                if self.tf_steps == self.tf_fuel + 1 or big and not self.tf_big:
                    self.tf_big = big
                    tail = "; ".join(f"{nm}[{', '.join(tys.show(a)[:40] for a in ar)}]" for nm, ar in self.tf_trail[-3:])
                    why = "grew past the size limit" if big else f"did not finish in {self.tf_fuel} reductions"
                    self.err(self.cur_line, f"type function `{name}` {why} (last: {tail}); "
                             f"it may call itself on a type that never gets smaller")
                return None
            params, scrut, arms = self.tfun(name)
            if scrut is None:                      # the declaration is still being built: an arm that names the function keeps the call
                return ("tapp", name, args)
            if len(args) != len(params):
                return None
            binds0 = dict(zip(params, args))
            sc = tys.subst(scrut, binds0)
            for pat, res, guard in arms:
                pb = {}
                r = tys.tmatch(tys.subst_partial(pat, binds0), sc, pb)
                if r == "yes" and guard is not None:
                    g = self.eval_guard(guard[0], {**binds0, **pb}, guard[1], guard[2])
                    if g is False:
                        continue
                    if g == "sym":
                        return ("tapp", name, args)
                    if g == "unk":
                        return None
                if r == "yes":
                    allb = {**binds0, **pb}
                    if res.__class__ is tuple and len(res) == 3 and res[0] == "tapp":
                        # the whole result is another application: its arguments are filled in here, and the application is
                        # left for reduce_tapp's loop, so a tail call does not nest one level per step
                        return ("tapp", res[1], tuple(tys.subst(a, allb) for a in res[2]))
                    return tys.subst(res, allb)
                if r == "unk":
                    return None
                if r == "sym":
                    return ("tapp", name, args)
            first = self.tf_trail[0] if self.tf_trail else (name, args)
            top = f"{first[0]}[{', '.join(tys.show(a) for a in first[1])}]"
            here = f"{name}[{', '.join(tys.show(a) for a in args)}]"
            if name == "Without" and len(args) == 2 and args[1].__class__ is tuple and args[1][0] == "slit":
                self.err(self.cur_line, f"`Without[..., \"{args[1][1]}\"]`: the tuple has no field `{args[1][1]}` to leave out"
                         + (f" (while working out `{top}`)" if top != here else ""))
                return None
            self.err(self.cur_line, f"no arm of `{name}` matches `{tys.show(sc)}`" + (f" (while working out `{top}`)" if top != here else ""))
            return None
        finally:
            self.tf_depth -= 1

    def type_call(self, name, vals):
        """A pure function of the program run on type-level numbers or strings (a guard such as `big(N)`)."""
        if CT[0] is None:
            return None
        r = CT[0].call(name, list(vals), self.cur_line)
        if not r:
            return None
        v = r[0]
        if isinstance(v, bool):
            return ("bool", v)
        return ("lit", v) if isinstance(v, int) else ("slit", v) if isinstance(v, str) else None

    def eval_guard(self, e, env, pv, keep):
        """The guard of an arm (`if N > 3`) under the arm's bindings: True, False, or "sym"/"unk" when a type it needs is not known yet."""
        c = e.__class__
        if c is AndE or c is OrE:
            a = self.eval_guard(e.l, env, pv, keep)
            if (c is AndE and a is False) or (c is OrE and a is True):
                return a
            b = self.eval_guard(e.r, env, pv, keep)
            if (c is AndE and b is False) or (c is OrE and b is True):
                return b
            for r in ("unk", "sym"):
                if r in (a, b):
                    return r
            return c is AndE
        if c is Call:
            t = self.guard_value(e, env, pv, keep)
            if t.__class__ is tuple and t[0] == "bool":
                return t[1]
            return tys._stuck(t) or "unk"
        if c is Unary and e.op == "not":
            a = self.eval_guard(e.e, env, pv, keep)
            return (not a) if a in (True, False) else a
        if c is Binary and e.op in ("==", "~=", "<", ">", "<=", ">="):
            a, b = self.guard_value(e.l, env, pv, keep), self.guard_value(e.r, env, pv, keep)
            if a is None or b is None:
                return "unk"
            sa, sb = tys._stuck(a), tys._stuck(b)
            if sa or sb:
                return "unk" if "unk" in (sa, sb) else "sym"
            if e.op in ("==", "~="):
                return (a == b) == (e.op == "==")
            if a.__class__ is tuple and b.__class__ is tuple and a[0] == b[0] == "lit":
                x, y = a[1], b[1]
                return {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[e.op]
            return "unk"
        self.err(self.cur_line, "a guard in a type function compares numbers or types with == ~= < > <= >=, and joins them with and, or, not")
        return "unk"

    def guard_value(self, e, env, pv, keep):
        saved, self.pv = self.pv, pv
        try:
            t = self.type_num(e, 0, keep)
        finally:
            self.pv = saved
        return tys.subst(t, env) if t is not None else None

    def check_tfun_decl(self, n):
        """A type function is built when it is declared (so its arms are read once); one that calls itself on a type that is not a piece
        of what it matched gets a warning, since only the fuel limit would stop it."""
        if n.type.__class__ is not TMatch or not n.tparams:
            return
        self.tfun(n.name)
        params, scrut, arms = self.tfuns[n.name]
        for pat, res, _g in arms:
            inside = set()
            self.collect_pvars(pat, inside, top=True)
            for call in self.self_calls(res, n.name):
                used = set()
                for a in call[2]:
                    self.collect_pvars(a, used, top=False)
                if not (used & inside) and not any(self.has_size_step(a) or (a.__class__ is tuple and a and a[0] == "sz") for a in call[2]):
                    self.diags.append(Diag(n.line, f"`{n.name}` calls itself on `{', '.join(tys.show(a) for a in call[2])}`, which is not a piece "
                                                   f"of what its arm matched, so it may not end (the checker stops it after {self.tf_fuel} reductions)", "warning"))
                    break

    def collect_pvars(self, t, out, top):
        if t.__class__ is not tuple:
            return
        if t[0] == "pvar":
            if not top:
                out.add(t[1])
            return
        if t[0] == "app":
            for a in t[2]:
                self.collect_pvars(a, out, False)
            if len(t) > 3 and t[3].__class__ is tuple:
                self.collect_pvars(t[3], out, False)
        elif t[0] in ("tup",):
            for a in t[1]:
                self.collect_pvars(a, out, False)
        elif t[0] == "spread":
            self.collect_pvars(t[1], out, False)
        elif t[0] == "fn":
            for a in t[1]:
                self.collect_pvars(a, out, False)
            self.collect_pvars(t[2], out, False)
        elif t[0] == "tapp":
            for a in t[2]:
                self.collect_pvars(a, out, False)
        elif t[0] == "sz":
            self.collect_pvars(t[2], out, False)
            self.collect_pvars(t[3], out, False)
        elif t[0] == "shape":
            for x in t[1:]:
                if x.__class__ is tuple:
                    self.collect_pvars(x, out, False)

    def self_calls(self, t, name, out=None):
        out = [] if out is None else out
        if t.__class__ is tuple:
            if t[0] == "tapp" and t[1] == name:
                out.append(t)
            if t[0] in ("app", "tapp"):
                for a in t[2]:
                    self.self_calls(a, name, out)
            elif t[0] == "tup":
                for a in t[1]:
                    self.self_calls(a, name, out)
            elif t[0] == "spread":
                self.self_calls(t[1], name, out)
            elif t[0] == "fn":
                for a in t[1]:
                    self.self_calls(a, name, out)
                self.self_calls(t[2], name, out)
        return out

    def has_size_step(self, t):
        return t.__class__ is tuple and t[0] == "app" and len(t) > 3 and t[3].__class__ is tuple and t[3][0] == "sz"

    def app_type(self, t, n, depth, keep):
        """("app", head, args) for `Box[Int]`, `List[T]`, a generic alias, or None when `t` is not an application the checker models."""
        g = t.groups or []
        if not g or not g[0]:
            return None
        first = g[0] if isinstance(g[0], list) else [g[0]]
        if n in self.aliases and getattr(self.aliases[n], "tparams", None):
            a = self.aliases[n]
            if a.type.__class__ is TMatch:
                if len(a.tparams) != len(first):
                    return None
                return self.apply_tfun(n, tuple(self.ty_of_type(x, depth + 1, keep, False) for x in first))
            if a.kind != "alias" or any(tp.holes for tp in a.tparams) or len(a.tparams) != len(first):
                return None
            binds = {tp.name: self.ty_of_type(x, depth + 1, keep, False) for tp, x in zip(a.tparams, first)}
            body = self.ty_of_type(a.type, depth + 1, {tp.name for tp in a.tparams}, False)
            for nm in size_slot_params(body):
                if not is_size_arg(binds.get(nm)):
                    x = next((x for tp, x in zip(a.tparams, first) if tp.name == nm), None)
                    if binds.get(nm) is None and not (x.__class__ is TName and len(x.path) == 1 and (x.path[0] in self.consts or x.path[0] in self.globals)):
                        return None                 # an unknown name is reported where it is written
                    text = ".".join(x.path) if x.__class__ is TName else tys.show(binds[nm])
                    kind = "a value" if x.__class__ is TName and len(x.path) == 1 and (x.path[0] in self.consts or x.path[0] in self.globals) else "a type"
                    self.err(self.cur_line, f"`{text}` is {kind}, not a size for `{n}`: an array's size is a whole number, a size parameter, or arithmetic on them")
                    return None
            return subst_t(body, binds)
        d = self.tuples.get(n) or self.enums.get(n)
        if d is not None:
            if not getattr(d, "tparams", None) or any(tp.holes for tp in d.tparams) or len(d.tparams) != len(first):
                return None
        elif n in self.BUILTIN_GENERICS and n not in self.aliases:
            if self.BUILTIN_GENERICS[n] != len(first):
                return None
        else:
            return None
        # an `any I` argument, as in `Atom[any Animal]`, is the checker's `any` type; a plain `any` local or parameter is handled elsewhere
        args = tuple(self.fn_param_ty(x, depth, keep) if x.__class__ is TAny else self.ty_of_type(x, depth + 1, keep, False) for x in first)
        if n == "Array" and len(g) > 1 and g[1]:
            axes = g[1] if isinstance(g[1], list) else [g[1]]
            if len(axes) >= 2:                     # every axis keeps its size, so each can bind its own parameter
                terms = [self.size_term(x, keep) for x in axes]
                if all(t is not None for t in terms):
                    return ("app", n, args, ("shape",) + tuple(terms))
            else:
                k = self.size_term(axes[0], keep)
                if k is not None:
                    return ("app", n, args, k)
                self.not_a_size(axes[0], keep)
        return ("app", n, args)

    PRIM_TYPES = ("Int", "Float", "Bool", "String", "Decimal", "Byte", "Unit", "Char")

    def not_a_size(self, x, keep):
        """An array's size that is a type or a plain value is an error: the size would otherwise be dropped and the array left unsized."""
        if x.__class__ is not TName or len(x.path) != 1 or x.groups:
            return
        nm = x.path[0]
        if nm in self.pv or (keep and nm in keep):
            return
        if nm in self.PRIM_TYPES or nm in self.tuples or nm in self.enums or nm in self.aliases or nm in self.BUILTIN_GENERICS:
            self.err(self.cur_line, f"`{nm}` is a type, not a size: an array's size is a whole number, a size parameter, or arithmetic on them")
        elif nm in self.consts or nm in self.globals:
            self.err(self.cur_line, f"`{nm}` is a value, not a size: an array's size must be known when the program is checked, as a whole number or a constant")

    def type_num(self, e, depth, keep):
        """A number written where a type goes: ("lit", n), or arithmetic on such numbers and on type functions (`1 + Length[Rest]`)."""
        c = e.__class__
        if c is IntLit:
            return ("lit", e.v)
        if c is StrLit and all(isinstance(p, str) for p in e.parts or []):
            return ("slit", "".join(e.parts or []))
        if c is Call:
            if CT[0] is None or CT[0].key_of(e.fn) is None \
                    or any(a.expr is None or getattr(a, "label", None) or getattr(a, "mod", None) for a in e.args or []):
                return None
            args = tuple(self.type_num(a.expr, depth, keep) for a in e.args or [])
            if any(a is None for a in args):
                return None
            return tys.subst_partial(("cfn", CT[0].key_of(e.fn), args), {})
        if c is Name:
            return self.ty_of_type(TName([e.name], [], line=0), depth + 1, keep, False)
        if c is GenApp and e.base.__class__ is Name:
            return self.ty_of_type(TName([e.base.name], list(e.groups), line=0), depth + 1, keep, False)
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.type_num(e.l, depth, keep), self.type_num(e.r, depth, keep)
            if a is None or b is None:
                return None
            if a[0] == "slit" and b[0] == "slit" and e.op == "+":
                return ("slit", a[1] + b[1])
            if a[0] == "lit" and b[0] == "lit":
                return ("lit", a[1] + b[1] if e.op == "+" else a[1] - b[1] if e.op == "-" else a[1] * b[1])
            return ("sz", e.op, a, b)
        return None

    def size_term(self, x, keep):
        """A size written in a type: an int, a size variable (a pattern variable, or a parameter of the type function or callee), or
        `N - 1` and the like; None when it is not worked out."""
        if x.__class__ is TName:
            if len(x.path) == 1 and not x.groups:
                nm = x.path[0]
                if nm in self.pv:
                    return ("pvar", nm)
                if keep and nm in keep:
                    return ("param", nm)
                v = self.const_of(nm)
                if isinstance(v, int) and not isinstance(v, bool):
                    return v                       # a constant binding such as `N = fib(10)` used as a size
            elif len(x.path) == 1 and x.path[0] in self.aliases and getattr(self.aliases[x.path[0]], "type", None).__class__ is TMatch:
                r = self.ty_of_type(x, 0, keep, False)          # a type function that computes a number: Array[Int][Length[T]]
                return r[1] if r.__class__ is tuple and r[0] == "lit" else None
            return None
        if x.__class__ is not TExpr:
            return None
        k = self.const_int(x.expr)
        if k is not None:
            return k
        return self.size_expr(x.expr, keep)

    def size_expr(self, e, keep):
        c = e.__class__
        if c is Name:
            return self.size_term(TName([e.name], [], line=0), keep)
        if c is IntLit:
            return e.v
        if c is Call:
            return self.const_int(e)
        if c is Binary and e.op in ("+", "-", "*"):
            a, b = self.size_expr(e.l, keep), self.size_expr(e.r, keep)
            if a is None or b is None:
                return None
            if a.__class__ is int and b.__class__ is int:
                return a + b if e.op == "+" else a - b if e.op == "-" else a * b
            return ("sz", e.op, a, b)
        return None

    @staticmethod
    def mentions_case_rigid(t):
        """True when `t` holds a type variable a GADT case introduced for the current arm (`A'`)."""
        if t.__class__ is tuple:
            if len(t) == 2 and t[0] == "rigid":
                return t[1].endswith("'")
            return any(_Checker().mentions_case_rigid(x) for x in t)
        if t.__class__ is list:
            return any(_Checker().mentions_case_rigid(x) for x in t)
        return False

    def apply_eq(self, t):
        """Inside a GADT arm a type parameter is known to be a particular type (`T` is `Int` in the `Num` arm)."""
        if t.__class__ is tuple and len(t) == 2 and t[0] in ("rigid", "param") and t[1] in self.tp_eq:
            return self.tp_eq[t[1]]
        return t

    @staticmethod
    def apart(x, y):
        """True when no choice of the type variables in `x` can make it the type `y`: their outer shapes differ (`(A, B)` against `String`)."""
        def head(t):
            if t.__class__ is str:
                return t
            if t.__class__ is tuple and t and t[0] in ("tup", "fn", "list"):
                return t[0]
            if t.__class__ is tuple and len(t) == 3 and t[0] == "app":
                return ("app", t[1])
            return None
        hx, hy = head(x), head(y)
        if hx is None or hy is None:
            return False
        if hx != hy:
            return True
        if hx in ("tup", "fn") or hx.__class__ is tuple:
            xs, ys = (x[1], y[1]) if hx != "fn" else (x[1], y[1])
            if hx.__class__ is tuple:
                xs, ys = x[2], y[2]
            return len(xs) == len(ys) and any(_Checker().apart(a, b) for a, b in zip(xs, ys)) or len(xs) != len(ys)
        return False

    def gadt_impossible(self, enum, st):
        """The cases of a GADT whose result type cannot be the scrutinee's type (`Flag` for a `Value[Int]`), with their result types."""
        ed = self.enums.get(enum)
        out = {}
        if ed is None or not getattr(ed, "tparams", None) or st.__class__ is not tuple or st[0] != "app" or st[1] != enum:
            return out
        for c in ed.cases:
            if getattr(c, "ret", None) is None:
                continue
            ct = self.case_scheme(ed, c)[3]
            if ct.__class__ is not tuple or ct[0] != "app" or len(ct[2]) != len(st[2]):
                continue
            for x, y in zip(ct[2], st[2]):
                ok = lambda t: t is not None and not self.has_unsettled(t)
                if ok(y) and ((ok(x) and x != y) or (not ok(x) and self.apart(x, y))):
                    out[c.name] = ct             # a result type with variables of its own (`(A, B)`) is impossible too when no choice of them can match
                    break
        return out

    def case_bounds(self, p, st):
        """The bounds of a case's own type variables, under the arm's fresh names: in `Shown(v)` the `v` is an `A'` that is `Show`."""
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is not PCon or st.__class__ is not tuple or st[0] != "app" or st[1] not in self.enums:
            return {}
        cs = next((c for c in self.enums[st[1]].cases if c.name == p.path[-1]), None)
        return {tp.name + "'": tp for tp in (getattr(cs, "tparams", None) or []) if tp.bounds}

    def gadt_facts(self, p, st):
        """The type equations a pattern on a GADT value teaches: `Num(n)` on a `Value[T]` makes `T` an `Int`, and `Pair(a, b)` makes
        it `(A', B')` for the arm's own `A'` and `B'`."""
        if p.__class__ is PAs:
            p = p.pat
        if p.__class__ is not PCon or st.__class__ is not tuple or st[0] != "app" or st[1] not in self.enums:
            return {}
        ed = self.enums[st[1]]
        tps = getattr(ed, "tparams", None)
        cs = next((c for c in ed.cases if c.name == p.path[-1]), None)
        if not tps or cs is None or getattr(cs, "ret", None) is None:
            return {}
        binds = self.case_env(ed, cs, st[2])
        rt = self.case_scheme(ed, cs)[3]
        out = {}
        if rt.__class__ is not tuple or len(rt[2]) != len(st[2]):
            return out
        for want, have in zip(rt[2], st[2]):
            if have.__class__ is tuple and len(have) == 2 and have[0] in ("rigid", "param"):
                wt = self.holes(want, binds)
                if wt is not None and not (wt.__class__ is tuple and wt[0] in ("rigid", "param") and wt[1] == have[1]):
                    out[have[1]] = wt
        return out

    def has_bound(self, name, act):
        """True when the type parameter `name` is bounded by `Has[X]` and `act` is `X` (written out: `Lit`, `Add[U]`)."""
        tp = self.tp_decl.get(name)
        if tp is None or act is None:
            return False
        text = tshow(act)
        for b in tp.bounds or []:
            if _tn(b) == "Has" and b.groups and b.groups[0]:
                if any(self.type_node_text(x).replace(" ", "") == text.replace(" ", "") for x in b.groups[0]):
                    return True
        return False

    @staticmethod
    def ty_head(t):
        """The name a type is written with (`Lit`, `Add` for `Add[Arith]`), or None."""
        if t.__class__ is str:
            return t
        if t.__class__ is tuple and len(t) >= 2 and t[0] in ("named", "app") and isinstance(t[1], str):
            return t[1].rsplit(".", 1)[-1]
        return None

    def union_bounded(self, name):
        """True when the type parameter `name` is bounded by a union name (`U Arith`)."""
        tp = self.tp_decl.get(name)
        return any(_tn(b) in self.aliases and self.aliases[_tn(b)].kind == "union" for b in (getattr(tp, "bounds", None) or []))

    def name_bound(self, name, act):
        """True when the type parameter `name` is bounded by a name (spec: name bounds): a union name `U Arith` accepts any member of
        that union, a member name `U Lit` or `U Add[Arith]` accepts exactly that type."""
        tp = self.tp_decl.get(name)
        if tp is None or act is None:
            return False
        for b in tp.bounds or []:
            n = _tn(b)
            if n is None or n == "Has":
                continue
            if n in self.aliases and self.aliases[n].kind == "union":
                # a member is a `U` only where a `when` on a `U` value has shown that the member is one of `U`'s
                # members (the arm's narrowing): a body cannot build a member and return it as `U`
                head = self.ty_head(act)
                if head is not None and (name, head) in getattr(self, "u_facts", []) and any(self.ty_head(m) == head for m in self.union_member_types(n)):
                    return True
            elif (n in self.tuples or n in self.enums) and self.ty_of_type(b) == act:
                return True
        return False

    def compat(self, exp, act, const, line, what="value"):
        """Report a mismatch between an expected and an actual type."""
        if getattr(self, "tp_eq", None):
            exp, act = self.apply_eq(exp), self.apply_eq(act)
        if exp is None or act is None or (exp == act and not tys.dl_refused(exp, act)):
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and (self.has_bound(exp[1], act) or self.name_bound(exp[1], act)):
            return                      # `U Has[Lit]`: a `Lit` is a `U`, since every language holding `U` holds `Lit`
        if exp.__class__ is tuple and exp[0] == "bounded":
            if act == "Int" or (act.__class__ is tuple and act[0] == "bounded"):
                if const is not None:
                    if not exp[1] <= const <= exp[2]:
                        self.err(line, f"`{const}` is out of range for `{tshow(exp)}`")
                elif act == "Int":
                    self.err(line, f"`Int` does not convert to `{tshow(exp)}`; use `cast[...]` or `try_cast[...]`")
                return
            if act in ("String", "Bool", "Char", "Float", "Decimal", "Unit") or (act.__class__ is tuple and act[0] in ("app", "tup", "fn")):
                hint = ": `try_cast` gives a `Result`, so handle it with `when`, `?` or `unwrap_or`" if act.__class__ is tuple and act[1:2] == ("Result",) else ""
                self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`{hint}")
                return
        if exp == "Int" and act.__class__ is tuple and act[0] == "bounded":
            return
        if exp == "Float" and act == "Int" and const is None:
            self.err(line, "`Int` does not convert to `Double` without loss (above 2^53 it rounds); write `cast[Double](x)`, or use a literal")
            return
        if exp == "Float" and act == "Decimal":
            self.err(line, "mismatched types: expected `Double`, found `Decimal`: a Decimal is exact and a Double is not, so convert on purpose (`cast[Double](d)`)")
            return
        if exp == "Float" and act == "Int":
            return
        if exp == "Decimal" and act == "Int":
            return
        if exp == "Decimal" and act == "Float":
            self.err(line, "mismatched types: expected `Decimal`, found `Double`: a Double is not exact, so convert on purpose (`cast[Decimal](x)`)")
            return
        if exp == "Int" and act == "Decimal":
            self.err(line, "mismatched types: expected `Int`, found `Decimal`: a Decimal is exact but has a scale, so convert on purpose (`cast[Int](d)`)")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == "coll" and act[0] == "coll":
            return
        if act.__class__ is tuple and act[0] == "overloads":
            if exp.__class__ is tuple and exp[0] == "fn" and not tys.params_in(exp) \
                    and not any(len(f[1]) == len(exp[1]) and (tys.match(f, exp, {}) if tys.params_in(f) else tys.compatible(exp, f)) for f in act[2]) \
                    and all(len(f[1]) == len(exp[1]) for f in act[2]):
                self.err(line, f"mismatched types: expected `{tshow(exp)}`, but no form of `{act[1]}` has that type")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == "fn" and act[0] == "fn" and tys.arity_clash(exp, act):
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`: a function of another number of parameters does not fit")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == "fn" and act[0] == "fn" and tys.params_in(act) \
                and len(exp[1]) == len(act[1]) and not tys.params_in(exp):
            if tys.match(act, exp, {}):               # a generic function: its type parameters must stand for one type each
                return
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`")
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and act.__class__ is tuple and act[0] == "tup" \
                and not self.has_unsettled(act):
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`: a `{exp[1]}` is whatever type the caller passes, "
                           f"so a new tuple is not one (build it from the argument: `u.update ...` or `(...u, field: v)`)")
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and act.__class__ is tuple and act[0] in ("app", "named") \
                and (act[1] in self.tuples or act[1] in self.enums) and self.union_bounded(exp[1]):
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`: `{exp[1]}` ranges over the members of its union, "
                           f"and `{tshow(act)}` is not one of them (write the member as it is listed, or bound `{exp[1]}` with `Has[{tshow(act)}]`)")
            return
        if exp.__class__ is tuple and len(exp) == 2 and exp[0] == "rigid" and act.__class__ is tuple and act[0] in ("app", "named") \
                and (act[1] in self.tuples or act[1] in self.enums) and any(_tn(b) == "Has" for b in getattr(self.tp_decl.get(exp[1]), "bounds", None) or []):
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`: `{exp[1]}` is only known to hold what its `Has` bounds name, so add `Has[{tshow(act)}]`")
            return
        if exp.__class__ is tuple and act.__class__ is tuple and exp[0] == act[0] == "tup" and len(exp) > 2 and len(act) > 2 \
                and all(l is not None for l in exp[2]) and all(l is not None for l in act[2]) and set(exp[2]) != set(act[2]) \
                and not any(x.__class__ is tuple and x and x[0] == "spread" for x in exp[1] + act[1]):
            extra, lack = [l for l in act[2] if l not in exp[2]], [l for l in exp[2] if l not in act[2]]
            self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`" + (f": it has the extra field{'s' if len(extra) > 1 else ''} "
                     f"`{'`, `'.join(extra)}`" if extra else "") + (f" and no `{'`, `'.join(lack)}`" if lack and extra else f": it has no `{'`, `'.join(lack)}`" if lack else "")
                     + ("; to accept any tuple with these fields, write the parameter as `(" + ", ".join(f"{l} {tshow(t)}" for l, t in zip(exp[2], exp[1])) + ", ...)`" if extra and not lack else ""))
            return
        if exp.__class__ is tuple and exp[0] == "named" and act.__class__ is tuple and act[0] == "tup" and len(act) > 2:
            msg = self.anon_problem(exp, act)
            if msg is not None:
                self.err(line, msg)
            return
        if exp.__class__ is tuple and exp[0] == "rowtup":
            msg = self.row_fit(exp, act)
            if msg is None:
                return
            self.err(line, msg)
            return
        if exp.__class__ is tuple and exp[0] == "app" and exp[1] == "Stream" and len(exp[2]) == 1 and self.collection_elem(act) is not None:
            if tys.compatible(exp[2][0], self.collection_elem(act)[0]):
                return                  # every collection is a pipeline source, so it can be passed where a `Stream[T]` is declared
        if exp.__class__ is tuple and exp[0] in ("app", "fn", "tup", "param", "rigid", "any") or act.__class__ is tuple and act[0] in ("app", "fn", "tup", "param", "rigid", "any"):
            if tys.compatible(exp, act):
                return
        self.err(line, f"mismatched types: expected `{tshow(exp)}`, found `{tshow(act)}`" + self.layout_hint(exp, act))

    def collection_elem(self, act):
        """The element type, in a one-item tuple, when `act` is a plain collection (a `List`, `Array`, `Set`, `Ring`, `Dict` of pairs, `Option`, or `String` of characters)."""
        if act == "String":
            return ("Char",)
        if act.__class__ is tuple and act[0] == "app":
            if act[1] in tys.SEQ_HEADS and act[1] != "Stream" and len(act[2]) == 1:
                return (act[2][0],)
            if act[1] == "Option" and len(act[2]) == 1:
                return (act[2][0],)
            if act[1] == "Dict" and len(act[2]) == 2:
                return (("tup", (act[2][0], act[2][1])),)
        return None

    def row_fields(self, t):
        """{name: type} of a tuple type that names its fields: a labeled tuple type, an open one, or a declared (non-generic) tuple; else None."""
        if t.__class__ is not tuple:
            return None
        if t[0] in ("tup", "rowtup") and len(t) > 2 and t[2] and all(l is not None for l in t[2]) and not any(
                x.__class__ is tuple and x and x[0] == "spread" for x in t[1]):
            return dict(zip(t[2], t[1]))
        if t[0] == "named" and t[1] in self.tuples and not self.tuples[t[1]].tparams:
            fs = [f for f in self.tuples[t[1]].fields or [] if getattr(f, "name", None) not in (None, "...")]
            if len(fs) == len(self.tuples[t[1]].fields or []):
                return {f.name: self.ty_of_type(f.type) for f in fs}
        return None

    def type_without(self, n, t, key):
        """`without(r, "field")`: the tuple type of `r` with that field left out (`Without[R, "field"]` while `R` is a type parameter)."""
        if t is None:
            return None
        if t.__class__ is tuple and t[0] in ("rigid", "param", "rowtup"):
            if t[0] == "rowtup" and key not in t[2]:
                self.err(n.line, f"`without`: the tuple has no field `{key}`")
                return None
            return ("tapp", "Without", (t, ("slit", key)))
        have = self.row_fields(t)
        if have is None and t.__class__ is tuple and t[0] == "app" and t[1] in self.tuples and self.tuples[t[1]].tparams \
                and len(t[2]) == len(self.tuples[t[1]].tparams):
            td = self.tuples[t[1]]
            keep = {tp.name for tp in td.tparams}
            binds = {tp.name: a for tp, a in zip(td.tparams, t[2])}
            fs = [f for f in td.fields or [] if getattr(f, "name", None) not in (None, "...")]
            if len(fs) == len(td.fields or []):
                have = {f.name: tys.subst(self.ty_of_type(f.type, 0, keep), binds) for f in fs}      # a generic tuple, with its type arguments put in
        if have is None:
            if t.__class__ is str or (t.__class__ is tuple and t[0] in ("app", "fn")):
                self.err(n.line, f"`without` takes a tuple with named fields, found `{tshow(t)}`")
            return None
        if key not in have:
            self.err(n.line, f"`without`: `{tshow(t)}` has no field `{key}` (it has {', '.join('`' + k + '`' for k in have)})")
            return None
        labs = [k for k in have if k != key]
        return ("tup", tuple(have[k] for k in labs), tuple(labs))

    def row_fit(self, exp, act):
        """The error text when `act` has no place where the open tuple type `exp` (`(name String, ...)`) is expected, else None: the value
        must be a tuple (declared or not) that has every named field, with a type that fits."""
        if act is None or (act.__class__ is tuple and act[0] in ("param", "rigid", "unionv", "hid")):
            return None
        have = self.row_fields(act)
        if have is None:
            if act.__class__ is str or (act.__class__ is tuple and act[0] in ("app", "fn")):
                return f"mismatched types: expected a tuple with the fields `{self.row_show(exp)}`, found `{tshow(act)}`"
            return None
        for lab, ft in zip(exp[2], exp[1]):
            if lab not in have:
                return f"`{tshow(act)}` has no field `{lab}`, which `{self.row_show(exp)}` needs"
            if ft is not None and have[lab] is not None and not tys._arg_compat(ft, have[lab]):
                return f"the field `{lab}` is a `{tshow(have[lab])}`, but `{self.row_show(exp)}` needs a `{tshow(ft)}`"
        return None

    def anon_fields_of(self, t):
        """(name, [(label, type)]) of a declared non-generic tuple with named fields, or of an anonymous tuple type with labels;
        None when the fields are not known (a generic tuple, or a positional one)."""
        if t.__class__ is not tuple:
            return None
        if t[0] == "named" and t[1] in self.tuples and not self.tuples[t[1]].tparams:
            fs = self.tuples[t[1]].fields or []
            if not all(getattr(f, "name", None) for f in fs):
                return None
            return t[1], [(f.name, self.ty_of_type(f.type)) for f in fs]
        if t[0] == "tup" and len(t) > 2 and t[2] and all(l is not None for l in t[2]):
            return tshow(t), list(zip(t[2], t[1]))
        return None

    def union_member_types(self, name, seen=()):
        """The member types of union alias `name`, as the checker's types, nested unions flattened; [] when `name` isn't a union."""
        if name not in self.aliases or name in seen:
            return []
        d = self.aliases[name]
        if d.kind != "union":
            return []
        inner = d.type
        out = []

        def walk(x):
            if isinstance(x, TUnion):
                for m in x.members:
                    walk(m)
            elif isinstance(x, TName) and len(x.path) == 1 and x.path[0] in self.aliases and not x.groups \
                    and self.aliases[x.path[0]].kind == "union":
                out.extend(self.union_member_types(x.path[0], seen + (name,)))
            else:
                t = self.ty_of_type(x)
                if t is not None:
                    out.append(t)
        walk(inner)
        return out

    def fit_problem(self, decl, act):
        """Why the anonymous tuple `act` does not fit the fields `decl` ([(label, type)]), or None when it fits exactly: the same
        labels and no others, and each field's type fits.  Decided 2026-12-01: a tuple of the wrong fields is never converted."""
        have = dict(zip(act[2], act[1]))
        extra = [l for l in act[2] if l not in dict(decl)]
        lack = [l for l, _t in decl if l not in have]
        if extra:
            return f"it has the extra field{'s' if len(extra) > 1 else ''} `{'`, `'.join(extra)}`"
        if lack:
            return f"it has no field `{'`, `'.join(lack)}`"
        for l, dt in decl:
            at = have[l]
            if dt is not None and at is not None and not tys._arg_compat(dt, at):
                return f"the field `{l}` is a `{tshow(at)}`, but it needs a `{tshow(dt)}`"
        return None

    def anon_problem(self, exp, act):
        """The error for an anonymous tuple `act` at a parameter of declared type `exp` (a declared tuple, or a union of tuples; each
        union member is judged on its own). None when it fits exactly one, or when the fields aren't known."""
        if exp.__class__ is not tuple or exp[0] != "named":
            return None
        if exp[1] in self.aliases:
            a = self.aliases[exp[1]]
            if a.kind != "union":
                # a plain alias is judged through the type it names: an anonymous tuple must have exactly its labelled fields
                if a.kind != "alias" or getattr(a, "tparams", None):
                    return None
                target = self.ty_of_type(a.type)
                f = self.anon_fields_of(target) if target.__class__ is tuple else None
                if f is None:
                    return None
                why = self.fit_problem(f[1], act)
                if why is None:
                    return None
                return f"mismatched types: expected `{exp[1]}`, found `{tshow(act)}`: {why}"
            members = self.union_member_types(exp[1])
            fits, notes = [], []
            for m in members:
                f = self.anon_fields_of(m)
                if f is None:
                    continue
                why = self.fit_problem(f[1], act)
                if why is None:
                    fits.append(f[0])
                else:
                    notes.append(f"{f[0]}: {why}")
            if len(fits) == 1:
                return None
            if len(fits) > 1:
                return (f"`{tshow(act)}` fits more than one member of `{exp[1]}`: {', '.join(fits)}, so the call is ambiguous: "
                        f"write the constructor, as in `{fits[0]}(...)`")
            return f"mismatched types: expected `{exp[1]}`, found `{tshow(act)}`" + ("" if not notes else ": " + "; ".join(notes))
        f = self.anon_fields_of(exp)
        if f is None:
            return None
        why = self.fit_problem(f[1], act)
        if why is None:
            return None
        return f"mismatched types: expected `{f[0]}`, found `{tshow(act)}`: {why}"

    def row_show(self, t):
        return "(" + ", ".join(f"{l} {tshow(x)}" for l, x in zip(t[2], t[1])) + ", ...)"
