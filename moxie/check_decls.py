"""Decls checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    Diag,
    SCALAR_NAMES,
    Sc,
    Var,
    _tn,
    protocol_name,
    tshow,
)




def mentions_name(node, name, depth=0):
    """True when the type AST `node` names `name` (a one-part name) anywhere inside it."""
    if depth > 60:
        return False
    if node.__class__ is TName:
        return (len(node.path) == 1 and node.path[0] == name) or any(mentions_name(g, name, depth + 1) for g in node.groups or [])
    if node.__class__ is Name and node.name == name:          # a use of the name in an expression, such as `Length[Rest]`
        return True
    if isinstance(node, (list, tuple)):
        return any(mentions_name(x, name, depth + 1) for x in node)
    fields = getattr(node, "_fields", None)
    if fields:
        return any(mentions_name(getattr(node, f, None), name, depth + 1) for f in fields)
    return False



def _ast_text(t):
    """A type as written, for comparing two field types and for messages: `Int`, `Storage` args, `Map[String, Int]`."""
    if t.__class__ is TName:
        return ".".join(t.path) + "".join("[" + ", ".join(_ast_text(x) for x in g) + "]" for g in t.groups or [])
    return "?" if t is None else type(t).__name__


class DeclsMixin:

    def check_generatable(self, n):
        """`impl Generatable for T` needs `static fn generate(g: Gen) Self`; `fn shrink(self) List[Self]` is optional."""
        fns = {m.name: m for m in n.members or [] if m.__class__ is FnDecl}
        line = n.line
        def is_self(t):
            if t.__class__ is not TName:
                return False
            if t.path == ["Self"] and not t.groups:
                return True
            return t.path == n.target.path and t.groups == n.target.groups
        g = fns.get("generate")
        if g is None:
            self.err(line, "impl Generatable needs `static fn generate(g Gen) Self`")
        else:
            if "static" not in (g.flags or ()):
                self.err(g.line, "generate must be `static`: it makes a value, so there is no value to call it on")
            ps = g.params or []
            if len(ps) != 1 or self._tname(ps[0].type) != "Gen":
                self.err(g.line, "generate takes one parameter of type Gen: `static fn generate(g Gen) Self`")
            if g.ret is None or not is_self(g.ret):
                self.err(g.line, "generate must return Self (the type being generated)")
        sh = fns.get("shrink")
        if sh is not None:
            if "static" in (sh.flags or ()):
                self.err(sh.line, "shrink is a method on the value being shrunk, not `static`")
            if [q.name for q in sh.params or []] != ["self"]:
                self.err(sh.line, "shrink takes only `self`: `fn shrink(self) List[Self]`")
            r = sh.ret
            ok = (r.__class__ is TName and r.path == ["List"] and len(r.groups) == 1
                  and len(r.groups[0]) == 1 and is_self(r.groups[0][0]))
            if not ok:
                self.err(sh.line, "shrink must return List[Self]: smaller values to try when a property fails")
        for name in fns:
            if name not in ("generate", "shrink"):
                self.err(fns[name].line, f"Generatable has no method '{name}' (it has generate and shrink)")

    def check_prop_reqs(self, n):
        """`impl Named for T`: every property the interface lists must exist on the tuple `T` (as a field or a property),
        with the same type, and be writable when the interface asks for `set`."""
        if n.iface.__class__ is not TName or n.target.__class__ is not TName or not n.iface.path or not n.target.path:
            return
        idecl = self.iface_decls.get(n.iface.path[-1])
        td = self.tuples.get(n.target.path[-1])
        if idecl is None or td is None or idecl.__class__ is not IfaceDecl:
            return
        for m in idecl.members or []:
            if m.__class__ is not FieldDecl or not isinstance(m.name, str):
                continue
            need = m.prop.need if m.prop is not None else {"get"}
            have = next((f for f in td.fields or [] if f.name == m.name), None)
            pd = self.prop_in(td, m.name)
            if have is None and (pd is None or pd.static):
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: `{td.name}` has no field or property `{m.name}`, which `{n.iface.path[-1]}` requires")
                continue
            ty = pd.type if pd is not None and not pd.static else have.type
            if m.type.__class__ is TName and ty.__class__ is TName and not m.type.groups and not ty.groups \
                    and len(m.type.path) == 1 and len(ty.path) == 1 and m.type.path[0] != ty.path[0] \
                    and m.type.path[0] not in {tp.name for tp in idecl.tparams or []}:
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: `{m.name}` is a `{ty.path[0]}`, but `{n.iface.path[-1]}` requires a `{m.type.path[0]}`")
            if "set" in need and pd is not None and (pd.static or pd.lazy or (not pd.stored and not isinstance(pd.set, tuple))):
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: `{m.name}` is read-only, but `{n.iface.path[-1]}` requires `set`")
            if "set" in need and pd is not None and pd.priv_set:
                self.err(n.line, f"`impl {n.iface.path[-1]} for {td.name}`: the setter of `{m.name}` is private, but `{n.iface.path[-1]}` requires `set`")

    def check_prop_write(self, e, sc, line):
        """`x.name = v` (or `x.name += v`) on a property: it needs a setter, and a `priv set` is private to the tuple's own impl."""
        if e.__class__ is not Field or e.obj.__class__ is not Name:
            return
        if e.obj.name in self.tuples and sc.find(e.obj.name) is None:
            sp = self.prop_in(self.tuples[e.obj.name], e.name)          # `Account.rate = ...`
            if sp is not None and sp.static:
                self.err(line, f"`{e.name}` is a static property, which is read-only")
            return
        t = self.t(e.obj, sc)
        if not (t.__class__ is tuple and t[0] in ("named", "app") and t[1] in self.tuples):
            return
        pd = self.prop_in(self.tuples[t[1]], e.name)
        if pd is None:
            df = next((f for f in self.tuples[t[1]].fields or [] if f.name == e.name and f.delegate is not None), None)
            if df is not None and self.delegate_fails(df):
                self.err(line, f"the delegate of `{e.name}` can reject a value, so assignment can't be used: write `x = x.set_{e.name}(v)?` or handle the `Result`")
            return
        if pd.static:
            self.err(line, f"`{e.name}` is a static property, which is read-only")
        elif pd.lazy or (not pd.stored and not isinstance(pd.set, tuple)):
            self.err(line, f"`{e.name}` is read-only: it has no `set`")
        elif isinstance(pd.set, tuple) and pd.set[3] is not None:
            self.err(line, f"the setter of `{e.name}` can fail, so assignment can't be used: write `x = x.set_{e.name}(v)?` or handle the `Result`")
        elif pd.priv_set and getattr(self, "impl_ty", None) != t[1]:
            self.err(line, f"the setter of `{e.name}` is private: only `impl {t[1]}` can assign to it")

    def interface_member_names(self, d, seen=None):
        """The names an impl of interface `d` may write: its methods and properties (`__get_x` and `__set_x` for a property),
        and those of the interfaces it embeds."""
        names = set()
        for m in d.members or []:
            if m.__class__ is AliasDecl:
                continue                     # an associated type is not an override
            names.add(m.name)
            if m.__class__ is PropertyDecl or m.__class__ is FieldDecl:
                names |= {"__get_" + m.name, "__set_" + m.name}
        for e in d.embeds or []:
            sub = self.iface_decls.get(_tn(e)) or self.builtin_ifaces().get(_tn(e))
            if sub is not None and sub is not d:
                names |= self.interface_member_names(sub)
        return names

    def check_overrides(self, n):
        """Kotlin's rule (decided 2026-12-01): a member of an impl that corresponds to a member of its interface is written
        `override`, and `override` names a member the interface has. A member with no counterpart needs no keyword. An impl with
        no interface has nothing to override."""
        target = n.target.path[-1] if n.target.__class__ is TName and n.target.path else "this type"
        written = []
        for m in n.members or []:
            if "generated" in (getattr(m, "flags", None) or ()):
                continue                 # a forwarder that `proxy(...)` wrote for the impl: nobody wrote it, so it has no keyword
            if m.__class__ is FnDecl:
                written.append(m)
            elif m.__class__ is FnGroup and m.clauses:
                written.append(m.clauses[0])
        shown = lambda m: m.name[6:] if m.name.startswith("__get_") else m.name
        if n.iface.__class__ is not TName:
            for m in written:
                if getattr(m, "override", False):
                    self.err(m.line, f"`override {shown(m)}` in `impl {target}` has no interface to override: an impl with no interface has no overrides")
            return
        iname = n.iface.path[-1]             # `impl lib.Show for T` names the interface Show in package lib
        d = self.iface_decls.get(iname) or self.builtin_ifaces().get(iname)
        if d is None:
            return                           # an unknown interface is reported where it is named
        names = self.interface_member_names(d)
        for m in written:
            ov = bool(getattr(m, "override", False))
            if m.name in names and not ov:
                self.err(m.line, f"`{shown(m)}` is a member of `{iname}`, so `impl {iname} for {target}` must write `override {shown(m)}`")
            elif ov and m.name not in names:
                self.err(m.line, f"`{shown(m)}` is marked `override`, but `{iname}` has no member `{shown(m)}`")

    def iface_all_members(self, d, depth=0):
        """The member declarations of interface `d` and of every interface it embeds, or None when an embedded one is not a
        declared, non-generic interface (or the nesting is too deep)."""
        if depth > 8:
            return None
        out = list(d.members or [])
        for e in d.embeds or []:
            ed = self.iface_decls.get(_tn(e))
            if ed is None or ed.tparams:
                return None
            sub = self.iface_all_members(ed, depth + 1)
            if sub is None:
                return None
            out += sub
        return out

    def check_impl_complete(self, n):
        """`impl I for T` of an interface this program declares: every member of `I` that has no default body must be written, and a written
        result type that is a plain type name must be the one the interface says."""
        if n.iface.__class__ is not TName or len(n.iface.path) != 1 or n.proxy is not None:
            return
        if n.iface.path[0] in ("Show", "Equatable", "Ordered", "Addable", "Numeric") and n.iface.path[0] not in self.iface_decls \
                and n.target.__class__ is TName and len(n.target.path) == 1 and n.target.path[0] in self.SCAL and not n.target.groups \
                and self.implements(n.target.path[0], n.iface.path[0]) is True:
            self.err(n.line, f"`{n.target.path[0]}` already implements `{n.iface.path[0]}`: a type has one `impl` of an interface, so the built-in one can't be replaced")
        d = self.iface_decls.get(n.iface.path[0])
        if d is None:
            return
        allm = self.iface_all_members(d)
        if allm is None:
            return                           # an embedded interface that is not declared here, or is generic: not checked
        have = {}
        for m in n.members or []:
            if m.__class__ is FnDecl:
                have[m.name] = m
            elif m.__class__ is FnGroup and m.clauses:
                have[m.clauses[0].name] = m.clauses[0]
        target = n.target.path[-1] if n.target.__class__ is TName and n.target.path else "this type"
        names = {tp.name for tp in d.tparams or []} | {"Self"} | {tp.name for tp in getattr(n, "tparams", None) or []}
        for m in allm:
            if m.__class__ is not FnDecl:
                return                       # a property or an associated type: not checked here
        seen = set()
        own = {m.name for m in d.members or []}
        tname = n.target.path[-1] if n.target.__class__ is TName and n.target.path else None
        for m in allm:
            if m.name in seen:
                continue                     # the same method from two embedded parts is one requirement
            seen.add(m.name)
            got = have.get(m.name)
            if got is None:
                if m.name not in own and tname and any(_tn(e) in self.impls.get(tname, ()) for e in d.embeds or []):
                    continue                 # an embedded part the type already implements (its own impl) supplies it
                if m.body is None:
                    if m.role == "static_getter":
                        self.err(n.line, f"`impl {d.name} for {target}` is missing the static property `{m.name[6:]}`, which `{d.name}` requires")
                    else:
                        self.err(n.line, f"`impl {d.name} for {target}` is missing `{m.name}`, which `{d.name}` requires")
                continue
            p1 = [q for q in m.params or [] if q.name != "self"]
            p2 = [q for q in got.params or [] if q.name != "self"]
            if len(p1) != len(p2) and not any(q.variadic or q.default is not None for q in p1 + p2):
                self.err(getattr(got, "line", n.line) or n.line, f"`{m.name}` in `impl {d.name} for {target}` takes {len(p2)} parameter{'s' if len(p2) != 1 else ''}, "
                                                                 f"but `{d.name}` says {len(p1)}")
                continue
            for q1, q2 in zip(p1, p2):
                t1, t2 = q1.type, q2.type
                if t1.__class__ is TName and t2.__class__ is TName and not t1.groups and not t2.groups and len(t1.path) == 1 and len(t2.path) == 1 \
                        and t1.path[0] not in names and t2.path[0] not in names and t1.path[0] != t2.path[0] \
                        and t1.path[0] in self.known_type_names() and t2.path[0] in self.known_type_names():
                    self.err(getattr(got, "line", n.line) or n.line, f"parameter `{q2.name}` of `{m.name}` in `impl {d.name} for {target}` is a `{t2.path[0]}`, "
                                                                     f"but `{d.name}` says `{t1.path[0]}`")
            r1, r2 = m.ret, got.ret
            if r1.__class__ is TName and r2.__class__ is TName and not r1.groups and not r2.groups and len(r1.path) == 1 and len(r2.path) == 1 \
                    and r1.path[0] not in names and r2.path[0] not in names and r1.path[0] != r2.path[0] \
                    and r1.path[0] in self.known_type_names() and r2.path[0] in self.known_type_names():
                self.err(getattr(got, "line", n.line) or n.line, f"`{protocol_name(m)}` in `impl {d.name} for {target}` returns `{r2.path[0]}`, but `{d.name}` says it returns `{r1.path[0]}`")

    def known_type_names(self):
        return set(SCALAR_NAMES) | set(self.tuples) | set(self.enums) | {"String", "Bool", "Int", "Float", "Unit"}

    def e_ImplDecl(self, n, sc):
        if n.iface is not None and n.iface.__class__ is TName and n.iface.path == ["Generatable"]:
            self.check_generatable(n)
        self.check_overrides(n)                  # every impl, inherent ones included
        if n.iface is not None:
            self.check_iface_names([n.iface], n.line, " in this `impl`")
            self.check_prop_reqs(n)
            self.check_impl_complete(n)
        if n.target.__class__ is TName and len(n.target.path) == 1 and not n.target.groups and n.target.path[0] not in self.tuples \
                and n.target.path[0] not in self.enums and getattr(self.aliases.get(n.target.path[0]), "kind", None) == "union":
            self.diags.append(Diag(n.line, f"an `impl` for the union `{n.target.path[0]}` is never found when a method is called on one of its values: the value "
                                           "dispatches as the member it holds, so write the `impl` for each member", "warning"))
        saved_impl, self.impl_ty = getattr(self, "impl_ty", None), (n.target.path[-1] if n.target.__class__ is TName and n.target.path else None)
        saved_derived, self.in_derived = getattr(self, "in_derived", None), getattr(n, "origin", None)
        first_diag = len(self.diags)
        saved_g = (getattr(self, "impl_tps", ()), getattr(self, "impl_gadt", None))
        saved_target, self.impl_target = getattr(self, "impl_target", None), n.target
        self.impl_tps = tuple(t.name for t in (n.tparams or []))
        ed = self.enums.get(self.impl_ty) if n.target.__class__ is TName and len(n.target.path) == 1 else None
        self.impl_gadt = n.target if ed is not None and getattr(ed, "tparams", None) and any(getattr(c, "ret", None) is not None for c in ed.cases) else None
        saved_itd = getattr(self, "impl_tp_decl", {})      # the impl's type parameters, with their bounds, for its members
        self.impl_tp_decl = {t.name: t for t in (n.tparams or [])}
        try:
            return self._impl_members(n, sc)
        finally:
            self.impl_tp_decl = saved_itd
            self.impl_ty = saved_impl
            self.impl_target = saved_target
            self.impl_tps, self.impl_gadt = saved_g
            if self.in_derived is not None:
                for d in self.diags[first_diag:]:      # a generated impl reports at the blanket impl it came from
                    d.msg = f"{d.msg} (in the blanket impl at line {self.in_derived})"
                    d.line = self.in_derived
            self.in_derived = saved_derived

    def _impl_members(self, n, sc):
        if getattr(n, "exports", None) is not None:
            declared = {m.name for m in n.members or [] if m.__class__ in (FnDecl, FnGroup)}
            seen = set()
            for nm in n.exports:
                if nm in seen:
                    self.err(n.line, f"`export` lists `{nm}` twice")
                elif nm not in declared:
                    self.err(n.line, f"`export` lists `{nm}`, but this impl declares no function `{nm}`")
                seen.add(nm)
            for m in n.members or []:
                if m.__class__ not in (FnDecl, FnGroup) or m.name not in seen:
                    continue
                flags = m.flags if m.__class__ is FnDecl else m.clauses[0].flags
                if "export" in (flags or ()):
                    self.err(m.line, f"`{m.name}` is on the `export` line and also marked `export fn`: export it in one place only")
        for m in n.members or []:
            if n.iface is not None and m.__class__ is FnDecl and m.contracts:
                self.err(m.line, f"an impl of an interface may not add contracts to '{m.name}'; "
                                 "the contract belongs to the interface")
            has_self = m.__class__ is FnDecl and any(getattr(q, 'name', None) == 'self' for q in (m.params or []))
            # a property's accessors and the functions the parser generates for them have an implicit receiver: their `field`
            # is the receiver's field, and the generated helpers use `self` without declaring it
            implicit_self = m.__class__ is FnDecl and not has_self and (getattr(m, "role", None) in ("setter", "getter", "will_set", "did_set")
                                                                       or "generated" in (m.flags or ()))
            if has_self and m.__class__ is FnDecl and "static" in (m.flags or ()):
                self.err(m.line, f"`{m.name}` is `static`, so it has no `self`: a static function is called on the type, `{self.impl_ty or 'Type'}.{m.name}(...)`")
            if m.__class__ is FnDecl and m.name in (">", "<=", ">=", "~="):
                self.err(m.line, f"`{m.name}` is derived, not defined: write only `==` and `<` in an impl, and the compiler gives `~=`, `>`, `<=`, and `>=`")
            inner = Sc(sc, open_=not has_self)
            saved_ref = getattr(self, "method_ref", None)
            saved_hs = getattr(self, "method_has_self", False)
            self.method_ref = (("ref" if "ref_self" in (m.flags or ()) else "val") if m.__class__ is FnDecl and not has_self else None)
            self.method_has_self = has_self or implicit_self or (m.__class__ is FnDecl and "self_recv" in (m.flags or ()))
            try:
                self.ev(m, inner)
            finally:
                self.method_ref = saved_ref
                self.method_has_self = saved_hs
        return None, None

    def e_ForeignDecl(self, n, sc):
        from .effects import Effects
        for d in n.fns:
            if Effects.declared(d) is None:
                self.err(d.line, f"foreign fn '{d.name}' needs an effect declaration: pure, prints, parks, or impure")
            if "parks" in (d.flags or ()) and any(p.type.__class__ is TFn for p in d.params or []):
                self.err(d.line, f"foreign fn '{d.name}' takes a callback, so it cannot be declared parks: "
                                 "the callback would run on the OS helper thread")
        return None, None

    def e_IfaceDecl(self, n, sc):
        for m in n.members or []:
            if m.__class__ in (FnDecl,) and m.body is not None:
                self.e_FnDecl(m, Sc(sc, open_=True))
        return None, None

    def e_TupleDecl(self, n, sc):
        self.check_dup_fields(n.name, n.fields, n.line, "field")
        saved, self.tp_decl = self.tp_decl, {**self.tp_decl, **{t.name: t for t in (getattr(n, "tparams", None) or [])}}
        for f in n.fields or []:
            self.check_type_arity(getattr(f, "type", None), n.line)
            if getattr(f, "storage_delegate", None) is not None:
                self.check_storage_field(n, f)
        self.tp_decl = saved
        self.check_tuple_invariants(n)
        return None, None

    def check_tuple_invariants(self, n):
        """Each `where` invariant of a tuple is checked in a scope with its fields, as a Bool: its names must be fields or type
        parameters, and a condition the checker can type must be `Bool`."""
        invs = getattr(n, "invariants", None) or []
        if not invs:
            return
        sc = Sc(None)
        for tp in getattr(n, "tparams", None) or []:
            sc.vars[tp.name] = Var(None, False, 0)
        saved, self.tp_decl = self.tp_decl, {**self.tp_decl, **{t.name: t for t in (getattr(n, "tparams", None) or [])}}
        for f in n.fields or []:
            if getattr(f, "name", None):
                sc.vars[f.name] = Var(self.ty_of_type(f.type), False, 0)
        for kw, cond, ln, text in invs:
            ct = self.t(cond, sc)
            if ct is not None and ct != "Bool":
                self.err(ln, f"an invariant must be `Bool`, found `{tshow(ct)}`: `{text}`")
        self.tp_decl = saved

    def stmts_for_name(self, path):
        """(statements, name) for a type name: this file for `Name`, the imported package for `pkg.Name`, or (None, name)."""
        name = path[-1]
        if len(path) == 1:
            return getattr(self, "prog_stmts", None) or (), name
        imp = next((st for st in getattr(self, "prog_stmts", None) or () if st.__class__ is ImportDecl
                    and (st.alias == path[0] or (st.alias is None and st.pkg and st.pkg[-1] == path[0]))), None)
        if imp is None:
            return None, name
        return self.package_program(imp.pkg), name

    def check_stateful_storage_field(self, n, f):
        """A field `f T by C["k"]`: `C` is a tuple with type parameters, one per literal, whose fields are those type parameters
        in order, so each `by` field gets its own instance built from its literals. `impl Storage[T, R] for C[K]` gives the
        instance `fn encode(self, v T) R` and `fn decode(self, r R) T`."""
        where = f"field `{f.name}` of `{n.name}`"
        c = f.storage_delegate
        if len(c.groups) != 1:
            self.err(n.line, f"{where}: a stateful storage delegate takes one list of type arguments, as in `{'.'.join(c.path)}[\"dark_mode\"]`")
            return
        args = c.groups[0]
        if not args or any(a.__class__ is not TExpr or a.expr.__class__ is not StrLit or len(a.expr.parts) != 1 for a in args):
            self.err(n.line, f"{where}: a stateful storage delegate takes string literals, as in `{'.'.join(c.path)}[\"dark_mode\"]`")
            return
        stmts, cname = self.stmts_for_name(c.path)
        td = next((st for st in stmts or () if st.__class__ is TupleDecl and st.name == cname), None)
        if td is None:
            self.err(n.line, f"{where}: `{'.'.join(c.path)}` is not a storage delegate: write `tuple {cname}[K]` where it is declared")
            return
        if len(td.tparams or []) != len(args) or len(td.fields or []) != len(args):
            self.err(n.line, f"{where}: `{cname}` takes {len(args)} type argument(s), one field for each, and has {len(td.tparams or [])} type parameter(s)")
            return
        tps = [t.name for t in td.tparams or []]
        if any(fd.type.__class__ is not TName or fd.type.path != [tp] or fd.type.groups for fd, tp in zip(td.fields, tps)):
            self.err(td.line, f"the fields of the stateful storage delegate `{cname}` must be its type parameters, in order")
            return
        impl = next((st for st in stmts or ()
                     if st.__class__ is ImplDecl and st.iface.__class__ is TName and st.iface.path == ["Storage"]
                     and st.target.__class__ is TName and st.target.path == [cname]), None)
        if impl is None:
            self.err(n.line, f"{where}: `{cname}` is not a storage delegate: write `impl Storage[T, R] for {cname}[K]` where it is declared")
            return
        ia = impl.iface.groups[0] if impl.iface.groups else []
        if len(ia) != 2:
            self.err(impl.line, f"`impl Storage` takes two types, the field's type and the stored type: `impl Storage[T, R] for {cname}[K]`")
            return
        if _ast_text(ia[0]) != _ast_text(f.type):
            self.err(impl.line, f"the storage delegate `{cname}` is for `{_ast_text(ia[0])}`, but {where} has type `{_ast_text(f.type)}`")
            return
        fns = {m.name: m for m in impl.members or [] if m.__class__ is FnDecl}
        for nm in ("encode", "decode"):
            if nm not in fns or "static" in (fns[nm].flags or ()):
                self.err(impl.line, f"a stateful storage delegate's `{cname}` needs `fn encode(self, v T) R` and `fn decode(self, r R) T`, not static")
                return
        f.store = ia[1]
        if f.lazy:
            self.err(n.line, f"{where} is `lazy` and has a storage delegate (`by`), which is not supported: a lazy field is computed on first read, and a storage delegate encodes at write")
            return
        if f.delegate is not None:
            dstmts, dname = self.stmts_for_name(f.delegate.path) if f.delegate.__class__ is TName and f.delegate.path else (None, None)
            info = next((st for st in dstmts or () if st.__class__ is TupleDecl and st.name == dname), None)
            fl = getattr(info, "fields", None) or []
            if len(fl) != 1 or _ast_text(fl[0].type) != _ast_text(f.type):
                self.err(n.line, f"with `by`, the delegate `{'.'.join(f.delegate.path)}` must have one field, of the field's type, because only that value is stored")

    def check_storage_field(self, n, f):
        """A field `f T by C` (a storage delegate). `C` is a tuple of this file with `impl Storage[T, R] for C`, whose
        `static fn encode(v T) R` and `static fn decode(r R) T` are present. R is the stored type, so f.store is set to it.
        With a field delegate (`delegate as D by C`), D must hold only the value C stores: one field, of the field's type."""
        where = f"field `{f.name}` of `{n.name}`"
        if f.lazy:
            self.err(n.line, f"{where} is `lazy` and has a storage delegate (`by`), which is not supported: a lazy field is computed on first read, and a storage delegate encodes at write")
            return
        c = f.storage_delegate
        if c.__class__ is not TName or not c.path or len(c.path) > 2:
            self.err(n.line, f"{where}: `by` takes the name of a storage delegate, or `pkg.Name` for one in an imported package")
            return
        if c.groups:                                    # `by Cell["dark_mode"]`: a stateful storage delegate
            self.check_stateful_storage_field(n, f)
            return
        stmts, cname = self.stmts_for_name(c.path)
        impl = next((st for st in stmts or ()
                     if st.__class__ is ImplDecl and st.iface.__class__ is TName and st.iface.path == ["Storage"]
                     and st.target.__class__ is TName and st.target.path == [cname]), None) if stmts is not None else None
        if impl is None:
            self.err(n.line, f"{where}: `{'.'.join(c.path)}` is not a storage delegate: write `impl Storage[T, R] for {cname}` where it is declared")
            return
        args = impl.iface.groups[0] if impl.iface.groups else []
        if len(args) != 2:
            self.err(impl.line, f"`impl Storage` takes two types, the field's type and the stored type: `impl Storage[T, R] for {cname}`")
            return
        if _ast_text(args[0]) != _ast_text(f.type):
            self.err(impl.line, f"the storage delegate `{cname}` is for `{_ast_text(args[0])}`, but {where} has type `{_ast_text(f.type)}`")
            return
        fns = {m.name: m for m in impl.members or [] if m.__class__ is FnDecl}
        for nm in ("encode", "decode"):
            if nm not in fns or "static" not in (fns[nm].flags or ()):
                self.err(impl.line, f"`impl Storage` for `{cname}` needs `static fn encode(v T) R` and `static fn decode(r R) T`")
                return
        if "load" in fns or "save" in fns:             # external state: the value is kept in a resource the codec names
            ld, sv = fns.get("load"), fns.get("save")
            if ld is None or sv is None or "static" not in (ld.flags or ()) or "static" not in (sv.flags or ()) \
                    or len(ld.params or []) != 0 or len(sv.params or []) != 1:
                self.err(impl.line, f"external state for `{cname}` needs `static fn load() R` and `static fn save(r R) Unit`")
                return
        f.store = args[1]
        d = f.delegate
        if d is not None:
            dstmts, dname = self.stmts_for_name(d.path) if d.__class__ is TName and d.path else (None, None)
            info = next((st for st in dstmts or () if st.__class__ is TupleDecl and st.name == dname), None)
            fl = getattr(info, "fields", None) or []
            if len(fl) != 1 or _ast_text(fl[0].type) != _ast_text(f.type):
                self.err(n.line, f"with `by`, the delegate `{'.'.join(d.path)}` must have one field, of the field's type, because only that value is stored")

    def e_EnumDecl(self, n, sc):
        names = [c.name for c in n.cases or []]
        for i, nm in enumerate(names):
            if nm in names[:i]:
                self.err(n.line, f"`{n.name}` has the case `{nm}` twice")
        saved, self.tp_decl = self.tp_decl, {**self.tp_decl, **{t.name: t for t in (getattr(n, "tparams", None) or [])}}
        outer = self.tp_decl
        for c in n.cases or []:
            self.tp_decl = {**outer, **{t.name: t for t in (getattr(c, "tparams", None) or [])}}
            self.check_dup_fields(f"{n.name}.{c.name}", c.fields, n.line, "field")
            for f in c.fields or []:
                self.check_type_arity(getattr(f, "type", None), n.line)
            if getattr(c, "ret", None) is not None:
                self.check_type_arity(c.ret, n.line)
        self.tp_decl = saved
        return None, None

    def check_dup_fields(self, owner, fields, line, what):
        seen = set()
        for f in fields or []:
            nm = getattr(f, "name", None)
            if nm in (None, "...") or not isinstance(nm, str):
                continue
            if nm in seen:
                self.err(line, f"`{owner}` has the {what} `{nm}` twice")
            seen.add(nm)

    def e_AliasDecl(self, n, sc):
        if n.memo and not (n.type.__class__ is TMatch and any(mentions_name(res, n.name) for _p, res, _g in n.type.arms)):
            self.err(n.line, f"`memo` is for a recursive `when` type function, and `{n.name}` does not call itself in an arm: "
                     "drop `memo`, since there is nothing to cache")
        if n.type.__class__ is TName and n.type.path == [n.name]:   # `type Bad[T] = Bad[...]`: nothing guards the recursion
            self.err(n.line, f"the type alias `{n.name}` refers to itself, and nothing ends that: write it as a `when` whose arms end "
                     "the recursion, as `Length` does, or as a union whose members may refer to it")
        if n.type.__class__ is TUnion:
            seen = []
            def flat(m, depth=0):                 # a member that is itself a union contributes its members
                a = self.aliases.get(m.path[-1]) if m.__class__ is TName and len(m.path) == 1 and depth < 8 else None
                if a is not None and a.type.__class__ is TUnion and a is not n:
                    return [x for mm in a.type.members for x in flat(mm, depth + 1)]
                return [repr(m)]
            for m in n.type.members:
                items = flat(m)
                if any(i in seen for i in items) or len(set(items)) != len(items):
                    self.err(n.line, f"the union `{n.name}` lists the same member twice" + (" (after flattening the unions it lists)" if m.__class__ is TName and items != [repr(m)] else ""))
                    break
                seen.extend(items)
        self.check_type_arity(n.type, n.line)
        self.check_tfun_decl(n)
        return None, None

    def e_TestDecl(self, n, sc):
        self.ev(n.body, Sc(sc))
        return None, None

    def e_InitDecl(self, n, sc):
        self.ev(n.body, Sc(sc))
        return None, None

    def e_GenApp(self, n, sc):
        self.ev(n.base, sc)
        if n.base.__class__ is Name and sc.find(n.base.name) is not None and n.base.name not in self.tp_decl:
            # `xs[0]` parses as a type application; a variable takes no type arguments, so it is an index written wrongly
            self.err(n.line, f"`{n.base.name}[...]` indexes with parentheses in moxie: write `{n.base.name}(0)` or `{n.base.name}(1, 2)`; "
                             f"square brackets are for type arguments")
        if n.base.__class__ is Name and n.base.name == "Chan" and "Chan" not in self.fns and "Chan" not in self.tuples \
                and len(n.groups or []) == 2 and len(n.groups[1]) == 1 and n.groups[1][0].__class__ is TName and len(n.groups[1][0].path) == 1:
            cap = n.groups[1][0].path[0]
            if sc.find(cap) is not None and cap not in self.consts and cap not in self.tp_decl:
                self.err(n.line, f"a channel's capacity must be a constant, and `{cap}` is a variable")
        if n.base.__class__ is Name and n.base.name == "Chan" and "Chan" not in self.fns and "Chan" not in self.tuples \
                and len(n.groups or []) == 2 and len(n.groups[1]) == 1 and n.groups[1][0].__class__ is TExpr:
            ct, cc = self.ev(n.groups[1][0].expr, sc)
            ct = self.base(ct)
            if ct is not None and ct != "Int" and not (ct.__class__ is tuple and ct[0] == "bounded") and ct in self.SCAL:
                self.err(n.line, f"a channel's capacity is an Int, not a `{tshow(ct)}`")
            elif cc.__class__ is int and cc < 0:
                self.err(n.line, f"a channel's capacity can't be negative (`{cc}`)")
        if n.base.__class__ is Name and n.base.name in ("Set", "Dict") and n.groups and n.groups[0] \
                and not any(n.base.name in d for d in (self.fns, self.tuples, self.enums, self.aliases)):
            k = n.groups[0][0]                      # `Set[P]()`, `Dict[P, Int][8]()`: the element or key type must be Hashable
            if k.__class__ is TName and len(k.path) == 1 and not k.groups and (k.path[0] in self.tuples or k.path[0] in self.enums):
                self.need_hash(k.path[0], n.line, "a Dict key" if n.base.name == "Dict" else "a Set element")
            if k.__class__ is TName and len(k.path) == 1 and k.path[0] in BUILTIN_COLLECTIONS and k.path[0] not in self.tuples and k.path[0] not in self.enums:
                self.need_hash_collection(k.path[0], n.line, "a Dict key" if n.base.name == "Dict" else "a Set element")
        if n.base.__class__ is Name and n.groups and n.groups[0]:
            fds = self.fns.get(n.base.name)
            if fds and len(fds) == 1 and fds[0].tparams:
                self.check_ctor_targs(fds[0], n.groups[0], n.line)
            for g in n.groups:
                for x in g:
                    self.check_type_arity(x, n.line)
        return None, None

    def ctor_arity(self, t):
        """How many type arguments the constructor `t` takes, or None when the checker cannot tell."""
        c = t.__class__
        if c is TLambda:
            return len(t.params)
        if c is TName and len(t.path) == 1:
            n = t.path[0]
            if not t.groups:
                d = self.aliases.get(n) if n in self.aliases and self.aliases[n].kind == "alias" else self.tuples.get(n) or self.enums.get(n)
                if d is not None and getattr(d, "tparams", None):
                    return len(d.tparams)
                return None
            if len(t.groups) == 1 and any(x.__class__ is THole for x in t.groups[0]):
                return sum(1 for x in t.groups[0] if x.__class__ is THole)
        return None

    def check_ctor_targs(self, fd, targs, line):
        """A type lambda, alias, or constructor given for a constructor parameter `F[_]` takes as many arguments as the parameter has holes."""
        for tp, ta in zip(fd.tparams or [], targs):
            if not tp.holes:
                continue
            have = self.ctor_arity(ta)
            if have is not None and have != tp.holes:
                self.err(line, f"`{tp.name}` of `{fd.name}` is a constructor of {tp.holes} type argument{'s' if tp.holes != 1 else ''}, but this one takes {have}")

    def e_Arg(self, n, sc):
        if n.mod == "move" and n.expr.__class__ is Name:       # `f(move c)` hands c over, as `move c` does
            return self._move_name(n, n.expr, sc)
        return self.ev(n.expr, sc)

    def _move_name(self, n, e, sc):
        v = sc.find(e.name)
        if v is not None:
            self.ev(e, sc)
            if v.depth < self.loop_depth and not self.exit_ctx:
                self.err(getattr(n, "line", 0) or getattr(e, "line", 0), f"`{e.name}` is moved inside a loop; a resource may be moved only on an exiting path")
            self.moved[v] = getattr(e, "line", 0)
            return v.ty, None
        return self.ev(e, sc)

    def e_TupleE(self, n, sc):
        types, labs = [], []
        plain = True
        for it in n.items or []:
            ie = it[1] if isinstance(it, tuple) and len(it) > 1 else it
            if ie.__class__ is Name:
                rv = sc.find(ie.name)
                if rv is not None and rv.resource:
                    self.err(n.line, f"`{ie.name}` is a resource; write `move {ie.name}` to put it in a tuple")
            t = self.ev(ie, sc)[0]
            types.append(self.base(t))
            if isinstance(it, tuple) and len(it) > 1:
                labs.append(it[0])
            else:
                labs.append(None)
            if isinstance(it, tuple) and len(it) > 2 and it[2]:        # `(...user, role: "Admin")`: the fields of a tuple that names them
                fields = self.row_fields(types[-1])
                tt = types[-1]
                if fields is None and (tt.__class__ is str or (tt.__class__ is tuple and tt[0] == "app" and tt[1] in ("List", "Array"))):
                    self.err(n.line, f"a spread in a tuple takes the fields of a tuple, but this is a `{tshow(tt)}`, which has no named fields to pass on: "
                                     f"write the items out, or spread a tuple")
                if fields is None:
                    plain = False
                    types.pop()
                    labs.pop()
                else:
                    types.pop()
                    labs.pop()
                    for k, v in fields.items():
                        if k in labs:
                            types[labs.index(k)] = v
                        else:
                            types.append(v)
                            labs.append(k)
                    spread_fields = True
                continue
            if not (isinstance(it, tuple) and len(it) > 1):
                plain = False
        if plain and (len(types) >= 2 or (types and all(labs))):
            return (("tup", tuple(types), tuple(labs)) if any(labs) else ("tup", tuple(types))), None
        return None, None

    def e_PathE(self, n, sc):
        """`/User/firm/name`: a function from the root tuple to the type of the field the path ends at, `(User) -> String`.
        A path that names a field its tuple doesn't have is an error; a step the checker can't follow leaves the type open."""
        segs = n.segs or []
        td = self.tuples.get(segs[0]) if segs else None
        if td is None or getattr(td, "tparams", None):
            return None, None
        cur, ty = td, None
        for i, seg in enumerate(segs[1:], 1):
            pd = self.prop_in(cur, seg)
            fld = next((x for x in cur.fields or [] if x.name == seg), None)
            if pd is None and fld is None:
                self.err(n.line, f"the path `/{'/'.join(segs)}` names `{seg}`, but `{cur.name}` has no field or property of that name")
                return None, None
            ty = self.ty_of_type(pd.type if pd is not None else fld.type)
            if i < len(segs) - 1:
                if ty.__class__ is tuple and ty[0] == "named" and ty[1] in self.tuples and not getattr(self.tuples[ty[1]], "tparams", None):
                    cur = self.tuples[ty[1]]
                else:
                    return None, None
        if ty is None:
            return None, None
        return ("fn", (("named", td.name),), ty), None

    def check_observer_whole(self, n):
        """`on_change(atom, handler)`: the atom's value changed, and the handler takes the old and the new value of the Atom's type."""
        a0, a1 = (a.expr for a in n.args)
        at = self.base(self.arg_ty.get(id(a0)))
        if at.__class__ is not tuple or at[0] != "app" or at[1] != "Atom" or len(at[2]) != 1:
            if at is not None and at.__class__ is tuple and at[0] in ("named", "app"):
                self.err(n.line, f"`on_change` watches an Atom, not {tshow(at)}")
            return
        et = self.base(at[2][0])
        if a1.__class__ is Lambda:
            if len(a1.params or []) != 2:
                self.err(n.line, f"a handler for an Atom takes two parameters, the old and the new value, but this one takes {len(a1.params or [])}")
                return
            for prm in a1.params:
                if getattr(prm, "type", None) is not None:
                    self.compat(et, self.ty_of_type(prm.type), None, n.line)
            return
        ht = self.base(self.arg_ty.get(id(a1)))
        if ht.__class__ is tuple and ht[0] == "fn":
            if len(ht[1]) != 2:
                self.err(n.line, f"a handler for an Atom takes two parameters, the old and the new value, but this one takes {len(ht[1])}")
                return
            for q in ht[1]:
                if q is not None:
                    self.compat(et, self.base(q), None, n.line)

    def check_observer(self, n):
        """`on_change(atom, prop, handler)` (and `atom.prop +% handler`): the atom holds a tuple with that property, and the handler
        takes the old and the new value, both of the property's type."""
        a0, a1, a2 = (a.expr for a in n.args)
        pn = a1.parts[0] if a1.__class__ is StrLit and len(a1.parts) == 1 and isinstance(a1.parts[0], str) else None
        at = self.base(self.arg_ty.get(id(a0)))
        if pn is None or at.__class__ is not tuple or at[0] != "app" or at[1] != "Atom" or len(at[2]) != 1:
            return
        et = self.base(at[2][0])
        td = self.tuples.get(et[1]) if et.__class__ is tuple and et[0] == "named" else None
        if td is None or getattr(td, "spread", None):
            return
        pr = self.prop_in(td, pn)
        fld = next((f for f in td.fields or [] if getattr(f, "name", None) == pn), None)
        decl = pr if pr is not None else fld
        if decl is None:
            self.err(n.line, f"`{td.name}` has no property `{pn}` to watch")
            return
        pt = self.ty_of_type(decl.type) if decl.type is not None else None
        if pt is None:
            return
        if a2.__class__ is Lambda:
            if len(a2.params or []) != 2:
                self.err(n.line, f"a handler for `{pn}` takes two parameters, the old and the new value, but this one takes {len(a2.params or [])}")
                return
            for prm in a2.params:
                if getattr(prm, "type", None) is not None:
                    self.compat(pt, self.ty_of_type(prm.type), None, n.line)
            return
        ht = self.base(self.arg_ty.get(id(a2)))
        if ht.__class__ is tuple and ht[0] == "fn":
            ps = ht[1]
            if len(ps) != 2:
                self.err(n.line, f"a handler for `{pn}` takes two parameters, the old and the new value, but this one takes {len(ps)}")
                return
            for q in ps:
                if q is not None:
                    self.compat(pt, self.base(q), None, n.line)

    def check_path_update(self, n, which, sc):
        """`replace(v, path, new)` and `modify(v, path, f)`: `v` is the type the path starts at, and `new` (or what `f` takes and returns)
        is the type of the field it ends at."""
        a = n.args
        if len(a) != 3 or any(not hasattr(x, "expr") for x in a):
            return
        vt, pt, wt = (self.arg_ty.get(id(x.expr)) for x in a)
        if pt.__class__ is not tuple or pt[0] != "fn" or len(pt[1]) != 1:
            return
        root, leaf = pt[1][0], pt[2]
        if vt is not None:
            self.compat(root, self.base(vt), None, n.line)
        if wt is None:
            return
        if which == "replace":
            self.compat(leaf, self.base(wt), None, n.line)
        elif wt.__class__ is tuple and wt[0] == "fn" and len(wt[1]) == 1:
            self.compat(leaf, wt[1][0], None, n.line)
            if wt[2] is not None:
                self.compat(leaf, self.base(wt[2]), None, n.line)

    def e_Deref(self, n, sc):
        self.ev(n.e, sc)
        return None, None
