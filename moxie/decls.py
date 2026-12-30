"""Declarations: functions, tuples, enums, interfaces, impls, imports, tests (mixin)."""
import os
from .ast import *   # noqa
from .values import *   # noqa
from .core import *   # noqa
from .types_ import *   # noqa
from .calls import LazyV, CaseV, RecvCell, USING


PRELUDE_IFACES = {"Storage", "Functor", "Contravariant", "Applicative", "Monad", "Equatable", "Ordered", "FieldHandler", "From", "Show", "Read", "Hashable", "Addable", "Numeric", "Generatable"}


class DeclsMixin:
    # ------------------------------------------------------------ functions
    def note_export(self, env, name, vis):
        if vis == "export":
            self.exports.setdefault(id(env.mod), set()).add(name)
        elif vis == "internal":
            self.internals.setdefault(id(env.mod), set()).add(name)

    def ev_FnDecl(self, n, env):
        if n.alias is not None:
            v = yield from self.ev(n.alias, env)
            env.vars[n.name] = v
            return UNIT
        if n.body is None:
            return UNIT      # forward declaration
        env.vars[n.name] = self.make_closure(n, env, n.name)
        if "pattern" in (n.flags or ()):
            self.recognizers[n.name] = len(n.params or []) - 1
        for f in n.flags or ():
            if f in ("export", "internal"):
                self.note_export(env, n.name, f)
        return UNIT

    def ev_FnGroup(self, n, env):
        env.vars[n.name] = self.make_closure(n, env, n.name)
        for f in n.clauses[0].flags or ():
            if f in ("export", "internal"):
                self.note_export(env, n.name, f)
        return UNIT
        yield

    def native_rights(self, env):
        """(has_manifest, native table or None, where) for the package whose code is being run."""
        key = self.mod_pkg.get(id(getattr(env, "mod", None) or env))
        if key is None:
            man = self.manifest or {}
            return ("path" in man), man.get("native"), "the entry package"
        return self.pkg_native.get(key, (False, None)) + (f"package '{key}'",)

    def ev_ForeignDecl(self, n, env):
        from .ffi import make_foreign
        has, nat, where = self.native_rights(env)
        if has and nat is None:
            raise Abort(f"{where} declares foreign functions (line {n.line}), but its Moxie.toml has no [native] section; "
                        f"add one with libs = [\"{n.lib}\"]")
        if nat is not None and nat["libs"] is not None and n.lib not in nat["libs"]:
            raise Abort(f"{where} names the native library '{n.lib}' (line {n.line}), which is not in its [native] libs "
                        f"({', '.join(nat['libs']) or 'none'})")
        self.native_dirs = list(nat["paths"]) if nat is not None else []
        ht = self.__dict__.setdefault("handle_types", {})
        hc = self.__dict__.setdefault("handle_closers", {})
        for hname, closer, _ln in n.handles or []:
            ht[hname] = closer
        for d in n.fns:
            env.vars[d.name] = make_foreign(self, n.lib, d)
        for hname, closer, _ln in n.handles or []:
            fobj = env.vars.get(closer)
            if fobj is None:
                raise Abort(f"handle {hname}: the closing function '{closer}' is not declared in this foreign block")
            fobj.closes = hname
            hc[hname] = fobj
            for f in d.flags or ():
                if f in ("export", "internal"):
                    self.note_export(env, d.name, f)
        return Done(UNIT)

    def ev_ForwardDecl(self, n, env):
        return Done(UNIT)

    # ------------------------------------------------------------ tuples
    def ev_TupleDecl(self, n, env):
        fields = n.fields
        if n.positional is not None and not fields:
            fields = [FieldDecl(None, t, None, None) for t in n.positional]
        info = TypeInfo(n.name, n.tparams, fields, n.derivs, n.positional)
        info.env = env
        info.invariants = n.invariants or []
        info.props = {p.name: p for p in (n.props or [])}
        self.tuples[n.name] = info
        env.vars[n.name] = TypeV(n.name, info)
        self.note_export(env, n.name, n.vis)
        return Done(UNIT)

    def construct(self, t, pos, named, spreads, env, line, hint):
        info = t.info
        if info is None:
            raise Abort(f"cannot construct {t.name}", line)
        if isinstance(info, EnumInfo):
            raise Abort(f"{t.name} is an enum; use one of its cases", line)
        if hint is not None and info.tparams and hint.__class__ is TName and hint.groups and hint.groups[0] \
                and hint.path[-1] == t.name:
            return self._construct_hinted(info, pos, named, spreads, env, line, hint)
        return self.construct_tuple(info, pos, named, spreads, line)

    def _construct_hinted(self, info, pos, named, spreads, env, line, hint):
        """A generic tuple built where the expected type is written out (`StateT[M, S, B]`, `M` known here) remembers
        those type arguments, so its methods can use the impl's own type parameters (`M.pure`)."""
        tv = yield from self.construct_tuple(info, pos, named, spreads, line)
        if tv.__class__ is TupleV:
            args = []
            for a in hint.groups[0]:
                v = None
                if a.__class__ is TName and not (len(a.path) == 1 and a.path[0] == "_"):
                    v = self.targ_value(a, env)
                args.append(v)
            if any(v is not None for v in args):
                tv.targs = args
        return tv

    def lazy_delegate_post(self, f):
        """A lazy field with a delegate: the thunk's value goes through the delegate's `set_value` when it is read, as an eager
        field's value does at construction. A delegate that rejects the value can't be reported at that read, so it aborts."""
        def post(v):
            dname = self.rtype_name(f.delegate)
            dinfo = self.tuples.get(dname)
            dv = TupleV([v], dinfo.names if dinfo else ["value"], dname)
            ms = self.methods_of(dv, "set_value")
            if ms:
                r = yield from self.apply_method(ms[0], dv, [v])
                if isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Err":
                    raise Abort(f"the delegate of the lazy field `{f.name}` rejected its value (a lazy field's delegate can't fail)")
                dv = self._last_self
            return dv
        return post

    def delegate_can_fail(self, f):
        dinfo = self.tuples.get(self.rtype_name(f.delegate))
        ms = self.methods_of(TupleV([None], dinfo.names if dinfo else ["value"], dinfo.name if dinfo else None), "set_value") if dinfo else []
        node = getattr(ms[0], "node", None) if ms else None
        r = getattr(node, "ret", None)
        return r.__class__ is TName and r.path == ["Result"]

    def construct_tuple(self, info, pos, named, spreads, line):
        fields = info.fields
        nf = len(fields)
        vals = [None] * nf
        have = [False] * nf
        raw = [False] * nf          # True when the value is already a wrapped delegate
        for at, sv in spreads:
            if isinstance(sv, TupleV):
                for i, x in enumerate(sv._vals):             # a spread copies stored values as they are, a lazy field's thunk included
                    nm = sv.names[i] if sv.names else None
                    j = i
                    if nm is not None and info.names and nm in info.names:
                        j = info.names.index(nm)
                    elif nm is not None:
                        raise Abort(f"{info.name} has no field '{nm}'", line)
                    if j < nf:
                        vals[j] = x
                        have[j] = True
                        raw[j] = True
        if len(pos) > nf:
            raise Abort(f"{info.name} takes {nf} fields but {len(pos)} were given", line)
        for i, x in enumerate(pos):
            vals[i] = x
            have[i] = True
            raw[i] = False
        names = info.names
        for k, x in named.items():
            if k not in names:
                raise Abort(f"{info.name} has no field '{k}'", line)
            j = names.index(k)
            vals[j] = x
            have[j] = True
            raw[j] = False
        setters = []
        # A default may name the fields before it (an eager default sees those; a lazy default sees every field, when it is read).
        denv = info.env.child()

        def bind(j):
            if names and names[j] is not None and vals[j] is not None:
                denv.vars[names[j]] = vals[j]
        for j in range(nf):
            if have[j]:
                bind(j)
        for j, f in enumerate(fields):
            post = self.lazy_delegate_post(f) if f.lazy and f.delegate is not None else None
            if not have[j]:
                if f.default is not None and f.lazy:
                    vals[j] = NeedV(f.default, denv, f.type, post, label=f'{info.name}.{f.name}', line=line)       # a lazy field's default is a thunk too
                    have[j] = True
                elif f.default is not None:
                    vals[j] = yield from self.evh(f.default, denv, f.type)
                    have[j] = True
                else:
                    raise Abort(f"missing field '{f.name}' for {info.name}", line)
            if f.lazy:
                if vals[j].__class__ is LazyV:
                    vals[j] = NeedV(vals[j].expr, vals[j].env, f.type, post, label=f'{info.name}.{f.name}', line=line)   # the argument stays unevaluated until the field is read
                if vals[j].__class__ is NeedV:
                    bind(j)
                    continue
            if not raw[j]:
                v = vals[j]
                if f.type is not None:
                    v = self.coerce(v, f.type, info.env)
                if f.delegate is not None:
                    dname = self.rtype_name(f.delegate)
                    dinfo = self.tuples.get(dname)
                    dv = TupleV([v], dinfo.names if dinfo else ["value"], dname)
                    ms = self.methods_of(dv, "set_value")
                    if ms:
                        r = yield from self.apply_method(ms[0], dv, [v])
                        nd = self._last_self
                        if isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Err":
                            return r
                        dv = nd
                    if f.storage_delegate is not None and self.is_external(f.storage_delegate):
                        cn = self.rtype_name(f.storage_delegate)     # the setter ran; now the value goes to its resource
                        yield from self.ext_write(cn, dv.vals[0])
                        dv = ExtV(cn, dname)
                    elif f.storage_delegate is not None:             # the setter runs first, then the value is stored
                        dv = TupleV([(yield from self.storage_round(f, dv.vals[0]))], dv.names, dv.tname)
                    v = dv
                else:
                    if f.storage_delegate is not None and self.is_external(f.storage_delegate):
                        cn = self.rtype_name(f.storage_delegate)
                        yield from self.ext_write(cn, v)          # external state: the value goes to its resource
                        v = ExtV(cn)
                    elif f.storage_delegate is not None:
                        v = yield from self.storage_round(f, v)
                    if f.prop is not None and isinstance(f.prop.set, tuple):
                        setters.append((f.name, v))   # a custom setter runs on a value passed at construction
                vals[j] = v
            bind(j)
        for j in range(nf):                           # a lazy default that names a later field sees its final value
            bind(j)
        tv = TupleV(vals, list(names) if names and names[0] is not None else None, info.name)
        for sname, sv in setters:
            ms = self.methods_of(tv, "__set_" + sname)
            r = yield from self.apply_method(ms[0], tv, [sv])
            if isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Err":
                return r
            tv = self._last_self
        invs = getattr(info, "invariants", None)
        if invs and CONTRACTS[0]:
            ienv = info.env.child()
            for nm, x in zip(names or [], tv.vals):          # an invariant reads every field, so each lazy field is forced here
                if nm is not None:
                    ienv.vars[nm] = x
            for kw, expr, ln, text in invs:
                ok = yield from self.ev(expr, ienv)
                if ok is not True:
                    raise Abort(f"invariant of {info.name} failed: {text} (supplier bug)", line)
        if any(f.prop is not None and isinstance(f.prop.set, tuple) and f.prop.set[3] is not None for f in fields) \
                or any(f.delegate is not None and self.delegate_can_fail(f) for f in fields):
            return self.enum_instance(RESULT_T, RESULT_T.cases["Ok"], [tv])
        return tv

    # ------------------------------------------------------------ enums
    def ev_EnumDecl(self, n, env):
        et = EnumType(n.name)
        et.consts = {}
        et.prelude = env is self.prelude
        et.header = [p.name for p in n.header] if n.header else None
        et.derivs = n.derivs
        from .layout import mentions_type
        et.recursive = any(mentions_type(getattr(f, "type", None), n.name) for cd in n.cases for f in (cd.fields or []))   # a header's case gives values, not types
        info = EnumInfo(et, n)
        self.enums[n.name] = info
        header_types = [p.type for p in n.header] if n.header else []
        for i, cd in enumerate(n.cases):
            if n.header and getattr(cd, "payload", None) is not None:
                ci = CaseInfo(cd.name, i, [f.name for f in cd.fields], [f.type for f in cd.fields])
                ci.hdrnames, ci.hdrtypes = list(et.header), header_types       # the header's values are the case's own, fixed at its declaration
            elif n.header:
                ci = CaseInfo(cd.name, i, list(et.header), header_types)
            elif cd.fields:
                ci = CaseInfo(cd.name, i, [f.name for f in cd.fields], [f.type for f in cd.fields])
            else:
                ci = CaseInfo(cd.name, i, [])
            if ci.fields and cd.fields and len(cd.fields) == len(ci.fields):
                ci.lazy = [bool(getattr(f, "lazy", False)) for f in cd.fields]
            et.cases[cd.name] = ci
            et.order.append(cd.name)
            self.cases.setdefault(cd.name, []).append(et)
        env.vars[n.name] = TypeV(n.name, info)
        self.note_export(env, n.name, n.vis)
        if n.header:
            for cd in n.cases:
                ci = et.cases[cd.name]
                pos, named, _, _ = yield from self.eval_case_args((cd.payload if cd.payload is not None else cd.fields) or [], env)
                if getattr(ci, "hdrnames", None) is not None:
                    hi = CaseInfo(cd.name, ci.index, list(ci.hdrnames), ci.hdrtypes)
                    ci.hdrvals = self.build_enum(et, hi, pos, named, 0).vals     # a case with a payload is built per call, so no constant
                    continue
                v = self.build_enum(et, ci, pos, named, 0)
                et.consts[cd.name] = v
        return UNIT

    def eval_case_args(self, args, env):
        pos = []
        named = {}
        for a in args:
            v = yield from self.ev(a.expr, env)
            if a.label is None:
                pos.append(v)
            else:
                named[a.label] = v
        return pos, named, {}, []

    def case_value(self, et, ci):
        consts = getattr(et, "consts", None)
        if consts and ci.name in consts:
            return consts[ci.name]
        if ci.fields:
            return CaseV(et, ci)
        return self.enum_instance(et, ci, [])

    def construct_case(self, f, pos, named, spreads, env, line):
        return Done(self.build_enum(f.et, f.ci, pos, named, line))

    def build_enum(self, et, ci, pos, named, line):
        fields = ci.fields
        nf = len(fields)
        if len(pos) > nf:
            raise Abort(f"{et.name}.{ci.name} takes {nf} fields but {len(pos)} were given", line)
        vals = [None] * nf
        for i, x in enumerate(pos):
            vals[i] = x
        for k, x in named.items():
            if k not in fields:
                raise Abort(f"{et.name}.{ci.name} has no field '{k}'", line)
            vals[fields.index(k)] = x
        for j in range(nf):
            if vals[j] is None:
                raise Abort(f"missing field '{fields[j]}' for {et.name}.{ci.name}", line)
            if j < len(ci.lazy) and ci.lazy[j]:
                if vals[j].__class__ is LazyV:
                    vals[j] = NeedV(vals[j].expr, vals[j].env, ci.ftypes[j] if j < len(ci.ftypes) else None, label=f'{et.name}.{ci.name}')   # a lazy payload: a thunk
                    continue
                if vals[j].__class__ is NeedV:
                    continue
            if j < len(ci.ftypes) and ci.ftypes[j] is not None:
                vals[j] = self.coerce(vals[j], ci.ftypes[j], self.module_env)
        self.node_charge(et, ci)
        if getattr(ci, "hdrvals", None) is not None:
            return EnumV(et, ci.name, list(ci.hdrvals) + vals, list(ci.hdrnames) + list(fields))
        return EnumV(et, ci.name, vals, list(fields))

    # ------------------------------------------------------------ aliases
    def ev_AliasDecl(self, n, env):
        kind = n.kind
        self.aliases[n.name] = (kind, n.type, [t.name for t in (n.tparams or [])])
        self.alias_tps[n.name] = list(n.tparams or [])
        if getattr(n, "where", None) is not None and kind != "opaque":
            self.alias_conds[n.name] = (n.where, n.wtext)      # a refined alias: its condition, checked where a type argument is one
        if kind == "opaque":
            inner = n.type

            def ctor(I, a, kw, ta, inner=inner):
                return I.coerce(a[0], inner, I.module_env)
            env.vars[n.name] = Builtin(ctor, n.name)
        self.note_export(env, n.name, n.vis)
        return Done(UNIT)

    def ev_ProtocolDecl(self, n, env):
        """A protocol is checked at compile time; at run time `connect3` reads its roles from here."""
        pk = self.mod_pkg.get(id(env.mod))          # a package's protocol is kept with its package until an import names it
        if pk is None:
            self.protocols[n.name] = n
        else:
            self.protocols_by_pkg.setdefault(pk, {})[n.name] = n
        self.note_export(env, n.name, n.vis)
        return Done(UNIT)

    # ------------------------------------------------------------ interfaces and impls
    def ev_IfaceDecl(self, n, env):
        self.ifaces[n.name] = n
        if n.kind == "shape":                     # a shape: the types the checker found to have its members
            for tname in n.derived or []:
                self.iface_impls.setdefault(tname, set()).add(n.name)
                self._add_embeds(tname, n.name)
                for m in n.members or []:         # defaults are kept apart from the impls, so an impl's own method always wins
                    if m.__class__ is FnDecl and m.body is not None:
                        c = Closure(m, env, m.name)
                        c.owner = tname
                        self.shape_defaults.setdefault(tname, {}).setdefault(m.name, []).append(c)
        return Done(UNIT)

    def ev_ImplDecl(self, n, env):
        target = n.target
        ifn = n.iface
        if ifn is None and isinstance(target, TName) and (target.path[-1] in self.ifaces or target.path[-1] in PRELUDE_IFACES) and target.groups and target.groups[0]:
            n = ImplDecl(target, target.groups[0][0], n.tparams, n.members, n.bodyless, line=n.line)
            target = n.target
        if target.__class__ is TLambda:       # impl[S] MonadTrans[[M[_], A] -> StateT[M, S, A]]: an impl for the lambda's head type
            n = ImplDecl(n.iface, target.body, n.tparams, n.members, n.bodyless, line=n.line)
            target = n.target
        tname = self.rtype_name(target)
        if tname is None:
            raise Abort("bad impl target", n.line)
        priv = self.impl_private(n, env)
        if priv is not None:
            self.has_priv = True
        # Self inside the block
        table = self.impls.setdefault(tname, {})
        stat = self.statics.setdefault(tname, {})
        iface_name = None
        if n.iface is not None:
            iface_name = self.rtype_name(n.iface)
            self.iface_impls.setdefault(tname, set()).add(iface_name)
            self._add_embeds(tname, iface_name)
        elif isinstance(target, TName) and target.path[-1] in self.ifaces:
            pass
        members = [m for m in n.members or [] if not (m.__class__ is FnDecl and m.body is None and "forward" in (m.flags or ()))]   # a `forward fn` is a signature for the checker only
        for m in members:
            if m.__class__ is AliasDecl:
                continue
            if m.__class__ is FnDecl or m.__class__ is FnGroup:
                node = m
                name = m.name
                flags = m.flags if m.__class__ is FnDecl else m.clauses[0].flags
                if m.__class__ is FnDecl and m.alias is not None:
                    tgt = m.alias
                    if isinstance(tgt, Name) and tgt.name in table:
                        table.setdefault(name, []).extend(table[tgt.name][:1])
                    else:
                        v = yield from self.ev(tgt, env)
                        c = Closure(FnDecl(name, [], [], None, None, None, set(), None, None), env, name)
                        cc = v if isinstance(v, Closure) else c
                        cc.priv = priv
                        table.setdefault(name, []).append(cc)
                    continue
                c = Closure(node, env, name)
                c.priv = self.member_private(n, name, env, priv, flags)
                if c.priv is not None:
                    self.has_priv = True
                c.impl = n
                c.owner = tname
                idecl = self.ifaces.get(iface_name) if iface_name else None
                if idecl is not None:
                    for im in idecl.members or []:
                        if getattr(im, "name", None) == name and getattr(im, "contracts", None):
                            c.iface_contracts = (im.params or [], im.contracts)
                if "static" in (flags or ()):
                    stat.setdefault(name, []).append(c)
                    table.setdefault(name, []).append(c) if False else None
                else:
                    lst = table.setdefault(name, [])
                    lst.append(c)
                if iface_name == "From" and name == "from":
                    st = self.rtype_name(n.iface.groups[0][0]) if n.iface.groups else None
                    self.froms.setdefault(tname, []).append((st, c))
            elif m.__class__ is Assign:
                pass
        # interface defaults
        if iface_name:
            self._install_defaults(tname, iface_name, env, priv)
        return UNIT

    def member_private(self, n, name, env, priv, flags=None):
        """The package that owns a member privately, or None when everyone may call it.  An inherent impl in a package lists the
        functions other packages may call on its `export` line; an unlisted function is private to its package (the spec says
        file-local, which the interpreter does not track yet).  Interface impls and the main program are unchanged."""
        if priv is not None or n.iface is not None:
            return priv
        if flags and "export" in flags:          # `export fn` on the member's own line also makes it callable from other packages
            return None
        mod = getattr(env, "mod", None)
        if mod is None or mod is self.prelude or env is self.prelude or self.mod_decls.get(id(mod)) is None:
            return None
        pkg = self.mod_pkg.get(id(mod), "<main>")
        if pkg == "<main>":
            return None
        if n.exports is not None and name in n.exports:
            return None
        return pkg

    def impl_private(self, n, env):
        """The package (or `"<main>"`) that owns this impl privately, or None when it is public.  An impl of an interface is
        private when neither the interface nor the type is declared in the package that writes it (Spec 12, local impls)."""
        if n.iface is None:
            return None
        mod = getattr(env, "mod", None)
        if mod is self.prelude or env is self.prelude:
            return None             # the prelude's own impls are public
        decls = self.mod_decls.get(id(mod))
        if decls is None:
            return None             # the built-in prelude and anything not loaded as a module: public

        def local(t):
            return t.__class__ is TName and len(t.path) == 1 and t.path[0] in decls
        if local(n.iface) or local(n.target):
            return None
        return self.mod_pkg.get(id(mod), "<main>")

    def _add_embeds(self, tname, iface_name):
        d = self.ifaces.get(iface_name)
        if d is None:
            return
        for e in d.embeds or []:
            en = self.rtype_name(e)
            self.iface_impls.setdefault(tname, set()).add(en)
            self._add_embeds(tname, en)

    def _install_defaults(self, tname, iface_name, env, priv=None):
        d = self.ifaces.get(iface_name)
        if d is None:
            return
        table = self.impls.setdefault(tname, {})
        for m in d.members or []:
            if m.__class__ in (FnDecl, FnGroup):
                node = m
                if m.__class__ is FnDecl and m.body is None:
                    continue
                if m.name not in table:
                    c = Closure(node, env, m.name)
                    c.owner = tname
                    c.priv = priv
                    table[m.name] = [c]
        for e in d.embeds or []:
            self._install_defaults(tname, self.rtype_name(e), env, priv)

    # ------------------------------------------------------------ misc declarations
    def ev_UsingDecl(self, n, env):
        v = yield from self.ev(n.expr, env)
        env.vars[n.name] = v
        if env.usings is None:
            env.usings = {}
        env.usings[n.name] = v
        return UNIT

    def ev_InitDecl(self, n, env):
        yield from self.ev_body(n.body, env)
        return UNIT

    def ev_TestDecl(self, n, env):
        self.tests.append((n.name, n.body, env))
        return Done(UNIT)

    def ev_ImportDecl(self, n, env):
        name = n.pkg[-1]
        pkg = self.load_package(n.pkg)
        for pname, decl in self.protocols_by_pkg.get(".".join(n.pkg), {}).items():   # exported protocols, under the names this file uses
            if n.names:
                for nm in n.names:
                    if import_pair(nm)[0] == pname and decl.vis == "export":
                        self.protocols[import_pair(nm)[1]] = decl
            elif decl.vis == "export":
                self.protocols[f"{n.alias or name}.{pname}"] = decl
        if n.names:
            for nm in n.names:
                orig, bound = import_pair(nm)
                if orig in pkg.env.vars:
                    env.vars[bound] = pkg.env.vars[orig]
        else:
            env.vars[n.alias or name] = pkg
        return Done(UNIT)

    def load_package(self, parts):
        key = ".".join(parts)
        if key in self.packages:
            return self.packages[key]
        from .packages import package_files, PackageError
        try:
            found = package_files(self.search_dir, parts)
        except PackageError as e:
            raise Abort(str(e))
        if found is None:
            raise Abort(f"cannot find package '{key}'")
        paths, folder = found
        from .stdpkg import gc_only, refusal
        from .values import GC
        if gc_only(paths[0], parts) and not GC[0]:
            raise Abort(refusal(parts))
        menv = self.new_module_env()
        self.mod_pkg[id(menv)] = key
        if folder is not None:                 # a package folder may carry its own Moxie.toml
            from .manifest import package_native
            self.pkg_native[key] = package_native(folder)
        from .packages import unit_preset
        progs = []
        for path in paths:
            with unit_preset(paths):
                progs.append(self.load_source(open(path, encoding="utf-8").read(), path))
        from .withs import expand_withs
        every = [s for prog in progs for s in prog.stmts]
        for prog, path in zip(progs, paths):   # a `with` may name an enum declared in another file of the package
            expand_withs(prog.stmts, path, scope=every)
        from .interp import declared_names
        for prog in progs:                     # every file's declarations are known before any file runs
            self.mod_decls.setdefault(id(menv), set()).update(declared_names(prog.stmts))
        checked = self.__dict__.get("checked_pkgs", {}).get(key)
        if checked is not None:                # checked before the program ran: run that program, with its pack copies
            self.run_sync(self.exec_stmts(checked.stmts, menv))
        else:                                  # not checked (`--no-check`): the files run as written
            for prog in progs:                 # the files share the package's names, in the manifest's order
                self.run_sync(self.exec_stmts(prog.stmts, menv))
        exp = self.exports.get(id(menv), set())
        pe = Env(None)
        pe.mod = pe
        for k in exp:
            if k in menv.vars:
                pe.vars[k] = menv.vars[k]
        if key == "session":                   # built-ins exported from the session package: `session.connect3`, `session.send_to`, ...
            self.session_offer_fallback = pe.vars.get("offer")   # the two-party `offer` written in session.mxi
            for pub in ("connect3", "send_to", "recv_from", "finish_role", "decide", "offer"):
                pe.vars[pub] = self.prelude.vars["session_" + pub]
        pkg = PkgV(key, pe)
        pkg.internal = self.internals.get(id(menv), set())
        self.packages[key] = pkg
        return pkg
