"""Calls, argument binding, indexing and field access (mixin)."""
from .ast import *   # noqa
from .values import *   # noqa
from .core import *   # noqa
from .types_ import *   # noqa
from . import heap


class _Sentinel:
    def __init__(self, n):
        self.n = n

    def __repr__(self):
        return self.n


SLOT = _Sentinel("&")
USING = _Sentinel("using")
NOPIPE = _Sentinel("nopipe")
END = _Sentinel("END")


class LazyParam:
    """A tuple or case field seen as a parameter by `eval_args`: a lazy field takes its argument unevaluated."""
    __slots__ = ("name", "type", "mod")

    def __init__(self, name, lazy):
        self.name = name
        self.type = None             # the type is applied when the thunk is forced, so no argument is coerced early
        self.mod = "lazy" if lazy else None


class LazyV:
    __slots__ = ("expr", "env")

    def __init__(self, expr, env):
        self.expr = expr
        self.env = env


# values a plain name read must still resolve through ev_Name (lazy, pending, or an enum type name)
QUICK_SKIP = frozenset((LazyV, NeedV, TypeV))


class RecvCell:
    __slots__ = ("value", "ref")

    def __init__(self, value, ref=False):
        self.value = value
        self.ref = ref


class GenV:
    __slots__ = ("base", "targs")

    def __init__(self, base, targs):
        self.base = base
        self.targs = targs


class CaseV:
    """Enum case constructor with a payload."""
    __slots__ = ("et", "ci")

    def __init__(self, et, ci):
        self.et = et
        self.ci = ci


class CallsMixin:
    # ------------------------------------------------------------ closures
    def free_names(self, node):
        key = id(node)
        r = self.free_cache.get(key)
        if r is not None:
            return r
        out = set()
        self._walk_names(node, out)
        self.free_cache[key] = (out, node)
        return (out, node)

    def _walk_names(self, n, out):
        if isinstance(n, Name):
            out.add(n.name)
        elif isinstance(n, Gimme):
            out.add(n.name)
        if isinstance(n, N):
            for f in n._fields:
                self._walk_names(getattr(n, f, None), out)
        elif isinstance(n, (list, tuple)):
            for x in n:
                self._walk_names(x, out)

    def make_closure(self, node, env, name):
        mod = env.mod
        if env is mod:
            c = Closure(node, env, name)
            return c
        fv, _ = self.free_names(node)
        snap = Env(mod)
        snap.func = env.func
        e = env
        while e is not None and e is not mod:
            if e.vars:
                for k in fv:
                    if k in e.vars and k not in snap.vars:
                        snap.vars[k] = e.vars[k]
            if e.recv is not None and snap.recv is None:
                snap.recv = RecvCell(e.recv.value, False)
            if e.usings:
                if snap.usings is None:
                    snap.usings = {}
                for k, v in e.usings.items():
                    snap.usings.setdefault(k, v)
            e = e.parent
        c = Closure(node, snap, name)
        if name and isinstance(node, (FnDecl, FnGroup)):
            snap.vars[name] = c
        return c

    # ------------------------------------------------------------ receiver members
    @staticmethod
    def accessor_prop(func):
        """The property whose hidden accessor method (`__get_X`, `__set_X`, `__did_set_X`) is running, or None."""
        n = func.name if func is not None else ""
        if n.startswith("__set_") or n.startswith("__get_"):
            return n[6:]
        if n.startswith("__did_set_"):
            return n[10:]
        if n.startswith("__will_set_"):
            return n[11:]
        return None

    def recv_member(self, cell, name, func=None, methods=True):
        v = cell.value
        if name == "self":
            return v
        if v.__class__ is TupleV:
            if v.names and name in v.names:
                if v.tname is not None and self.accessor_prop(func) != name:
                    pd = self.prop_of(v, name)
                    if pd is not None and pd.get is not None and not isinstance(pd.get, str):
                        return self.prop_read(v, pd)         # a custom getter applies everywhere but inside the property's own accessors
                x = v.vals[v.names.index(name)]
                if v.tname and v.tname in self.tuples and name in self.tuples[v.tname].delegates:
                    return self.delegate_get_sync(x)
                return x
            pd = self.prop_of(v, name)
            if pd is not None and not pd.stored and not pd.static:
                return self.prop_read(v, pd)            # a computed or lazy property, by its bare name inside an impl
        elif v.__class__ is EnumV:
            if v.names and name in v.names:
                return v.vals[v.names.index(name)]
        if not methods:
            return MISSING                  # a bare name is a field (or a property); a method is called as `self.m()`
        ms = self.methods_of(v, name)
        if ms:
            return self.bind_method(ms[0], v)
        return MISSING

    def bind_method(self, c, selfv):
        b = Closure(c.node, c.env, c.name)
        b.bound = selfv
        b.impl = c.impl
        b.owner = c.owner
        b.iface_contracts = c.iface_contracts
        return b

    def caller_pkg(self, env):
        """The package whose code is running at `env` (`"<main>"` for the entry program), or None when no environment is given."""
        if env is None:
            return None
        return self.mod_pkg.get(id(getattr(env, "mod", None) or env), "<main>")

    def visible(self, r, env):
        """The methods of `r` that code at `env` may use: the public ones, and the private ones its own package wrote."""
        if not self.has_priv:
            return r
        pkg = self.caller_pkg(env)
        return [c for c in r if c.priv is None or c.priv == pkg]

    def methods_of(self, v, name, env=None):
        tn = type_name(v)
        d = self.impls.get(tn)
        if d is not None:
            r = d.get(name)
            if r:
                r = self.visible(r, env)
                if r:
                    return r
        r = self.shape_defaults.get(tn, {}).get(name)       # a default body from a shape the type satisfies
        if r:
            return r
        if v.__class__ is str or v.__class__ is Char:
            pass
        return None

    def find_method_for(self, v, name, env=None):
        ms = self.methods_of(v, name, env)
        if ms:
            return ms[0]
        return None

    def find_op(self, op, l, r, env=None):
        tn = type_name(l)
        d = self.impls.get(tn)
        if d is not None:
            ms = d.get(op)
            if ms:
                ms = self.visible(ms, env)
            if ms:
                return self.pick_op(ms, r)
        if l.__class__ in (int, float, bool, str) or isinstance(l, FixedInt):
            # extension on the left operand's type
            d = self.impls.get(tn)
            if d is not None:
                ms = d.get(op)
                if ms:
                    return self.pick_op(ms, r)
        return None

    def pick_op(self, ms, r):
        """The impl of an operator whose right-hand parameter takes the value `r`, or None when no impl does.
        The first parameter is `self`, so the right-hand one is the second."""
        for c in ms:
            ps = c.node.params if isinstance(c.node, FnDecl) else None
            if ps is None or len(ps) < 2 or ps[1].type is None or self.type_matches(r, ps[1].type, c.env):
                return c
        return None

    def pick_overload(self, ms, args):
        if len(ms) == 1:
            return ms[0]
        for c in ms:
            node = c.node
            ps = node.params if isinstance(node, FnDecl) else None
            if ps is None:
                continue
            ok = True
            for p, a in zip(ps, args):
                if p.type is not None and not self.type_matches(a, p.type, c.env):
                    ok = False
                    break
            if ok:
                return c
        return ms[0]

    def apply_method(self, c, selfv, args, named=None):
        if isinstance(c, Closure):
            return self.apply(self.bind_method(c, selfv), list(args), named)
        return self.apply(c, [selfv] + list(args), named)

    # ------------------------------------------------------------ enum cases
    def resolve_case(self, name, hint=None):
        if name == "Ok" or name == "Err":
            return (RESULT_T, RESULT_T.cases[name])
        lst = self.cases.get(name)
        if not lst:
            return None
        if hint is not None:
            hn = self.rtype_name(hint) if isinstance(hint, (TName,)) else None
            if hn:
                for et in lst:
                    if et.name == hn:
                        return (et, et.cases[name])
        et = next((e for e in lst if not e.prelude), lst[0])      # a program's own enum before the prelude's (`Up` is a `Dir`, not a `Key`)
        return (et, et.cases[name])

    def enum_instance(self, et, ci, vals):
        self.node_charge(et, ci)
        v = EnumV(et, ci.name, vals, list(ci.fields) if ci.fields else None)
        return v

    # ------------------------------------------------------------ call evaluation
    def ev_GenApp(self, n, env):
        b = n.base
        if b.__class__ is Name and self.alias_tps.get(b.name) and env.lookup(b.name) is MISSING:
            return self.targ_value(TName([b.name], n.groups, line=n.line), env)      # `CounterT[Result[_, E], Int]` as a type value
        base = yield from self.ev(n.base, env)
        return GenV(base, self.close_targs(n.groups, env))      # `Tree[T]` inside a generic impl names the type `T` is bound to

    def ev_Field(self, n, env):
        if n.obj.__class__ is Name and n.name in BUILTIN_CONSTS.get(n.obj.name, {}) and env.lookup(n.obj.name) is MISSING:
            return BUILTIN_CONSTS[n.obj.name][n.name][1]
        obj = yield from self.ev(n.obj, env)
        return self.field_get(obj, n.name, n.line)

    def ev_Pipe(self, n, env):
        v = yield from self.ev(n.l, env)
        st = n.stage
        c = st.__class__
        if c is SeqE:
            fired = False
            for pred, stage in st.arms:
                if pred is None:                      # `else ->`: only when no earlier arm applied
                    ok = not fired
                else:
                    pf = yield from self.ev(pred, env)
                    ok = yield from self.apply(pf, [v])
                if ok:
                    fired = True
                    if stage.__class__ is Call:
                        v = yield from self.ev_Call(stage, env, piped=v)
                    else:
                        f = yield from self.ev(stage, env)
                        v = yield from self.apply(f, [v])
            return v
        if c is Call:
            return (yield from self.ev_Call(st, env, piped=v))
        f = yield from self.ev(st, env)
        return (yield from self.apply(f, [v]))

    def comp_items(self, c, env):
        """Elements produced by a container comprehension: `elem for pat in iter if cond`."""
        from .streams import make_iter
        src = yield from self.ev(c.iter, env)
        it = make_iter(self, src)
        out = []
        while True:
            x = yield from it.nxt()
            if x is END:
                break
            e = env.child()
            b = {}
            if not self.pmatch(c.pat, x, b, e):
                continue
            e.vars.update(b)
            if c.cond is not None:
                ok = yield from self.ev(c.cond, e)
                if not ok:
                    continue
            v = yield from self.ev(c.elem, e)
            if c.key is not None:
                k = yield from self.ev(c.key, e)
                v = TupleV([k, v])
            out.append(v)
        return out

    def plain_args(self, n, env, params):
        """The argument values of a call whose arguments are all bound plain names with no label, modifier or trailing
        lambda, or None when any of them is something else (the general path then evaluates them).
        Same result as eval_args for these calls: a bound name gives its value whatever the parameter type. A callee
        with a lazy, ref or using parameter, or a lazy field, takes the general path, which passes thunks and references."""
        if n.trailing is not None or UTAGS:
            return None
        if params is not None and any(p.__class__ is not Param or p.mod for p in params):
            return None
        pos = []
        for a in n.args:
            e = a.expr
            if a.mod is not None or a.label is not None or e.__class__ is not Name or e.dl:
                return None
            v = env.lookup(e.name, self)
            if v is MISSING or v.__class__ in QUICK_SKIP:
                return None
            pos.append(v)
        return pos

    def eval_args(self, n, env, params, hint_params=None):
        pos = []
        named = {}
        refspec = {}
        spreads = []
        trailing = n.trailing
        fb = n.fn.base if n.fn.__class__ is GenApp else n.fn
        dict_lit = fb.__class__ is Name and fb.name == "Dict" and params is None      # `Dict(a -> 1, (k) -> 2)`: every entry is a pair, in the order written
        for i, a in enumerate(n.args):
            mod = a.mod
            if mod == "using" and a.expr is None:
                pos.append(USING)
                continue
            if mod == "spread":
                if a.expr is None:
                    cell = self.find_recv(env)
                    sv = cell.value if cell is not None else None
                else:
                    sv = yield from self.ev(a.expr, env)
                spreads.append((len(pos), sv))
                continue
            if mod == "comp":
                items = yield from self.comp_items(a.expr, env)
                pos.extend(items)
                continue
            lab = a.label
            if isinstance(lab, tuple):
                lab = lab[1]
            idx = len(pos)
            ptype = None
            if params is not None:
                if lab is None:
                    if idx < len(params):
                        p = params[idx]
                        ptype = p.type
                        if p.mod == "lazy":
                            pos.append(LazyV(a.expr, env))
                            continue
                else:
                    for p in params:
                        if p.name == lab:
                            ptype = p.type
                            if p.mod == "lazy":
                                named[lab] = LazyV(a.expr, env)
                            break
                    if lab in named:
                        continue
            if mod == "ref":
                if not isinstance(a.expr, Name):
                    raise Abort("the argument after 'ref' must be a name", a.line)
                v = yield from self.ev(a.expr, env)
                refspec[idx if lab is None else lab] = a.expr.name
            else:
                fx = a.expr
                fv = env.lookup(fx.name, self) if fx.__class__ is Name and not fx.dl else MISSING
                if fv is not MISSING and fv.__class__ not in QUICK_SKIP:
                    v = fv                                # a found plain value: the hint only matters for a missing name or an enum case
                elif ptype is not None:
                    v = yield from self.evh(a.expr, env, ptype)
                else:
                    v = yield from self.ev(a.expr, env)
                if UTAGS and isinstance(v, Collection):
                    tg = UTAGS.get(id(a.expr))
                    if tg is not None:
                        v.tag = tg[1]               # a list going into a union: remember which member it is
            if lab is None:
                pos.append(v)
            elif dict_lit and mod is None:
                pos.append(TupleV([lab, v], None))
            else:
                named[lab] = v
        if trailing is not None:
            lam = yield from self.ev(trailing, env)
            pos.append(lam)
        return pos, named, refspec, spreads

    def find_recv(self, env):
        e = env
        while e is not None:
            if e.recv is not None:
                return e.recv
            e = e.parent
        return None

    def ev_Call(self, n, env, piped=NOPIPE, hint=None, defer=False):
        d = getattr(n, "dispatch", None)
        if d is not None:                       # a call of an overloaded name with a union argument: the checker made it a `when`
            return (yield from self.ev(d, env))
        fnn = n.fn
        c = fnn.__class__
        selfv = None
        has_self = False
        targs = None
        callee = None
        if c is Name:
            callee = env.lookup("DLList" if fnn.dl else fnn.name, self)
            if callee is MISSING:
                cs = self.resolve_case(fnn.name, hint)
                if cs is None:
                    raise Abort(f"undefined function '{fnn.name}'", n.line)
                callee = self.case_value(*cs)
            elif callee.__class__ is LazyV:
                callee = yield from self._force_lazy(callee)
            elif callee.__class__ is TypeV and isinstance(callee.info, EnumInfo) and callee.info.et.prelude:
                cs = self.resolve_case(fnn.name, hint)             # `Key("a")` is the program's own case `Key`, not the prelude's type `Key`
                if cs is not None and not cs[0].prelude:
                    callee = self.case_value(*cs)
            elif callee.__class__ is Closure and callee.bound is not None and isinstance(callee.node, FnDecl):
                # a receiver method found by bare name: if the call has more args than it takes,
                # the name means an outer/prelude function instead
                ps = [p for p in callee.node.params if p.name != "self" and p.mod != "using"]
                if len(n.args) + (piped is not NOPIPE) > len(ps):
                    alt = env.lookup(fnn.name, None)
                    if alt is MISSING:
                        alt = self.prelude.lookup(fnn.name)
                    if alt is not MISSING:
                        callee = alt
        elif c is Field:
            obj = yield from self.ev(fnn.obj, env)
            callee, selfv, has_self = self.field_callee(obj, fnn.name, env, n.line)
        elif c is GenApp:
            gb = fnn.base
            if gb.__class__ is Field:
                obj = yield from self.ev(gb.obj, env)
                callee, selfv, has_self = self.field_callee(obj, gb.name, env, n.line)
            else:
                callee = yield from self.ev(gb, env)
            targs = self.close_targs(fnn.groups, env)       # `h2[R](n)`: a type parameter of the caller names the type it is bound to
        else:
            callee = yield from self.ev(fnn, env)
        if callee.__class__ is GenV:
            targs = callee.targs
            callee = callee.base
        k = callee.__class__
        # indexing
        if k in (ListV, ArrayV, RingV, DictV, str, SetV) or (k is TupleV and piped is NOPIPE):
            return (yield from self.index_call(callee, n, env))
        params = None
        if k is Closure and isinstance(callee.node, (FnDecl, Lambda)):
            params = callee.node.params
        if k is TypeV and isinstance(callee.info, TypeInfo) and any(f.lazy for f in callee.info.fields):
            params = [LazyParam(f.name, f.lazy) for f in callee.info.fields]     # a lazy field's argument is taken unevaluated, as `lazy` parameters are
        elif k is CaseV and any(callee.ci.lazy):
            params = [LazyParam(nm, lz) for nm, lz in zip(callee.ci.fields, callee.ci.lazy)]
        plain = self.plain_args(n, env, params)
        if plain is not None:
            pos, named, refspec, spreads = plain, {}, {}, []     # every argument is a bound plain name: no argument generator
        else:
            pos, named, refspec, spreads = yield from self.eval_args(n, env, params)
        if has_self and k is Builtin and getattr(callee, "pre", None) == "last":
            pos.append(selfv)
            has_self = False
            selfv = None
        if has_self:
            pos.insert(0, selfv)
            refspec = {(i + 1 if isinstance(i, int) else i): v for i, v in refspec.items()}
            spreads = [(i + 1, s) for i, s in spreads]
            if k is Closure and isinstance(callee.node, FnDecl) and callee.node.params and callee.node.params[0].name == "self":
                selfref = callee.node.params[0].mod == "ref"
                if selfref and not n.ref_recv:
                    raise Abort(f"the method `{callee.node.name}` changes its receiver: call it as `ref name.{callee.node.name}(...)`", n.line)
                if n.ref_recv and not selfref:
                    raise Abort(f"the method `{callee.node.name}` does not take `ref self`: drop the `ref`", n.line)
                if selfref:
                    refspec[0] = fnn.obj.name
        # pipe insertion
        if piped is not NOPIPE:
            pos = self.insert_piped(callee, pos, piped, n.trailing is not None)
        if k is Builtin and callee.name in ("sum", "product") and id(n) in SUM_ELEM:
            named = dict(named or {})
            named["_elem"] = SUM_ELEM[id(n)]
        if spreads:
            if k is TypeV or k is CaseV:
                pass
            else:
                pos, named = self.expand_spreads(pos, named, spreads)
                spreads = []
        if defer:
            return callee, pos, named
        if TAILSELF and k is Closure and TAILSELF.get(id(n)) is callee.node and not spreads and not refspec and targs is None \
                and piped is NOPIPE and not has_self:
            raise TailCall(pos, named)               # a `tailrec fn` calling itself in tail position: the caller loops
        if self.pkg_ceilings:
            self.cur_mod = env.mod
        r = yield from self.apply(callee, pos, named, refspec=refspec, env=env, targs=targs,
                                  spreads=spreads, line=n.line, hint=hint)
        # ref Self methods: rebind the receiver
        if (c is Field or (c is GenApp and fnn.base.__class__ is Field)) and k is Closure and callee.node.__class__ is FnDecl \
                and "ref_self" in callee.node.flags and (has_self or callee.bound is not None):
            newself = self._last_self
            target = fnn.obj if c is Field else fnn.base.obj
            if target.__class__ is Name:
                # a `ref` call writes the variable it names, in the scope that holds it (not a new local)
                holder = env.find_scope(target.name) or env
                holder.vars[target.name] = newself
            else:
                yield from self.assign_place_value(target, newself, env)
        if UTAGS and r.__class__ is Collection:
            tg = UTAGS.get(id(n))                    # a list whose static type is a member of some union carries that member
            if tg is not None and r.tag is None:
                r.tag = tg[1]
        return r

    def insert_piped(self, callee, pos, piped, has_trailing):
        if SLOT in pos:
            i = pos.index(SLOT)
            pos = list(pos)
            pos[i] = piped
            return pos
        k = callee.__class__
        if k is Builtin:
            if getattr(callee, "pre", None) == "last":
                return pos + [piped]
            return [piped] + pos
        if k is Closure and isinstance(callee.node, FnDecl):
            ps = [p for p in callee.node.params if p.mod != "using"]
            if len(ps) >= 2:
                first, last = ps[0], ps[-1]
                m_first = first.type is not None and self.type_matches(piped, first.type, callee.env)
                m_last = last.type is not None and self.type_matches(piped, last.type, callee.env)
                if not m_first and m_last and len(pos) == len(ps) - 1:
                    return pos + [piped]
                if m_first and m_last and len(pos) == len(ps) - 1 and not has_trailing:
                    nm = callee.node.name
                    raise Abort(f"`{nm}` is ambiguous here: the piped value fits both the first and the last parameter. "
                                f"Write `&` where it goes, as in `{nm}(&, ...)` or `{nm}(..., &)`")
        return [piped] + pos

    def expand_spreads(self, pos, named, spreads):
        pos = list(pos)
        named = dict(named)
        shift = 0
        for at, sv in spreads:
            ins = []
            if isinstance(sv, TupleV):
                if sv.names:
                    for nm, x in zip(sv.names, sv.vals):
                        named.setdefault(nm, x)
                else:
                    ins = list(sv.vals)
            elif isinstance(sv, Collection):
                ins = list(sv.items)
            elif isinstance(sv, SetV):
                ins = list(sv.items)                                        # `Set(...old, x)`: the elements come first
            elif isinstance(sv, DictV):
                ins = [TupleV([k, v], None) for k, v in sv.d.items()]       # `Dict(...old, k -> v)`: the entries come first, later ones override
            pos[at + shift:at + shift] = ins
            shift += len(ins)
        return pos, named

    # ------------------------------------------------------------ field callee resolution
    def field_callee(self, obj, name, env, line):
        """Resolve obj.name used as a callee. Returns (callee, selfv, has_self)."""
        k = obj.__class__
        if k is GenV and obj.base.__class__ is TypeV:
            obj = TypeV(obj.base.name, obj.base.info, obj.targs)      # `StateT[Box, Int, _].pure`: the arguments ride along
            k = TypeV
        if k is TypeV:
            return self.type_member(obj, name, line), None, False
        if k is PkgV:
            v = obj.env.vars.get(name, MISSING)
            if v is MISSING:
                raise Abort(pkg_missing(obj, name), line)
            return v, None, False
        if k is TupleV and obj.names and name in obj.names:
            f = obj.vals[obj.names.index(name)]
            if isinstance(f, (Closure, Builtin, PartialV, ComposeV, PathV)) or not self.methods_of(obj, name, env):
                return f, None, False          # a field, called with arguments: a function field is called; any other field is indexed, as in `cmp.contacts(1)`
        if k is EnumV and obj.names and name in obj.names:
            f = obj.vals[obj.names.index(name)]
            if isinstance(f, (Closure, Builtin, PartialV, ComposeV, PathV)):
                return f, None, False
        ms = self.methods_of(obj, name, env)
        if ms:
            c = ms[0]
            if len(ms) > 1:
                c = ms[0]
            if isinstance(c.node, FnDecl) and c.node.params and c.node.params[0].name == "self":
                return c, obj, True
            return self.bind_method(c, obj), None, False
        # generic-target impls (e.g. impl[A] Box[A])
        # UFCS: free function
        f = env.lookup(name, self)
        if f is MISSING or f.__class__ is LazyV:
            f = self.prelude.lookup(name)
        if f is MISSING:
            # field of a result-wrapped tuple etc.
            raise Abort(f"no method or function '{name}' for {shown_type_name(obj)}", line)
        return f, obj, True

    def type_member(self, t, name, line):
        if t.name == "Locale" and name in self.locales:
            return self.locales[name]
        info = t.info
        if isinstance(info, EnumInfo):
            et = info.et
            ci = et.cases.get(name)
            if ci is not None:
                return self.case_value(et, ci)
            if name == "values":
                return Builtin(lambda I, a, kw, ta: ArrayV([self.case_value(et, et.cases[x]) for x in et.order]), "values")
            if name == "value_of":
                return Builtin(lambda I, a, kw, ta: self._enum_value_of(et, a[0]), "value_of")
            if name == "from_index":
                return Builtin(lambda I, a, kw, ta: self._enum_from_index(et, a[0]), "from_index")
        if isinstance(info, TypeInfo) and info.props:
            pd = info.props.get(name)
            if pd is not None and pd.static:
                c = self.statics.get(t.name, {}).get("__get_" + name)
                return self.run_sync(self.apply(c[0], []))      # a static property is a value, read through the type
        d = self.statics.get(t.name)
        if d is not None and name in d:
            return self.bind_impl_targs(d[name][0], t)
        d = self.impls.get(t.name)
        if d is not None and name in d:
            return self.bind_impl_targs(d[name][0], t)
        if t.name == "Connection" and name in ("open", "memory"):
            from .sqlrt import open_connection
            if name == "memory":
                return Builtin(lambda I, a, kw, ta: _counted(I, open_connection(":memory:")), "memory")
            def _open_db(I, a, kw, ta):
                if a[0] != ":memory:" and not (I.perms.path_ok("fs.read", a[0]) and I.perms.path_ok("fs.write", a[0])):
                    from .prelude import denied
                    return denied(a[0], "fs.read and fs.write")
                return _counted(I, open_connection(a[0]))
            return Builtin(_open_db, "open")
        if name == "pure" and t.name in ("Result", "List", "Array", "Stream"):
            if t.name == "Result":
                return Builtin(lambda I, a, kw, ta: Ok(a[0]), "pure")
            if t.name == "List":
                return Builtin(lambda I, a, kw, ta: ListV([a[0]], 1), "pure")
            if t.name == "Array":
                return Builtin(lambda I, a, kw, ta: ArrayV([a[0]], 1), "pure")
            return Builtin(lambda I, a, kw, ta: self.stream_of(ListV([a[0]], 1)), "pure")
        if name in self.prelude.vars and t.name in ("Result",):
            return self.prelude.vars[name]
        if t.name in NUM_TYPE_NAMES or t.name == "String":
            if name == "zero":
                return Builtin(lambda I, a, kw, ta: _num_const(t.name, 0), "zero")
            if name == "one" and t.name != "String":
                return Builtin(lambda I, a, kw, ta: _num_const(t.name, 1), "one")
        if name == "read" and (t.name in NUM_TYPE_NAMES or t.name in ("String", "Bool", "Char")):
            return Builtin(lambda I, a, kw, ta: _read_scalar(t.name, a[0]), "read")
        raise Abort(f"{t.name} has no member '{name}'", line)

    def bind_impl_targs(self, c, t):
        """`StateT[Result[_, E], Int, _].pure(x)`: the type arguments of the type value name the impl's own type parameters
        (`impl[M[_], S] Monad[StateT[M, S, _]]`), so a static member can call `M.pure` or `M.get()`."""
        impl = getattr(c, "impl", None)
        if impl is None or not t.args or not impl.tparams or c.__class__ is not Closure:
            return c
        target = impl.target
        if not (isinstance(target, TName) and target.groups and t.args and t.args[0]):
            return c
        names = {tp.name for tp in impl.tparams}
        binds = {}
        for slot, arg in zip(target.groups[0], t.args[0]):
            if isinstance(slot, TName) and len(slot.path) == 1 and slot.path[0] in names and not (isinstance(arg, TName) and arg.path[-1] == "_"):
                binds[slot.path[0]] = self.targ_value(arg, c.env)
        if not binds:
            return c
        import copy
        nc = copy.copy(c)
        e = Env(c.env)
        e.vars.update(binds)
        nc.env = e
        return nc

    def bind_receiver_targs(self, c, recvenv, recv):
        """A method of a generic tuple whose value remembers its type arguments: bind the impl's type parameters from them."""
        impl = getattr(c, "impl", None)
        if impl is None or not impl.tparams:
            return
        target = impl.target
        if not (isinstance(target, TName) and target.groups):
            return
        names = {tp.name for tp in impl.tparams}
        for slot, v in zip(target.groups[0], recv.targs):
            if v is not None and isinstance(slot, TName) and len(slot.path) == 1 and slot.path[0] in names:
                recvenv.vars[slot.path[0]] = v

    def _enum_value_of(self, et, s):
        if s in et.cases and not et.cases[s].fields or (s in et.cases and et.header):
            return Ok(et.consts[s] if hasattr(et, "consts") and s in et.consts else self.enum_instance(et, et.cases[s], []))
        return err_reserved("MISSING", "no such case")

    def _enum_from_index(self, et, i):
        if 0 <= i < len(et.order):
            nm = et.order[i]
            return Ok(et.consts[nm] if hasattr(et, "consts") and nm in et.consts else self.enum_instance(et, et.cases[nm], []))
        return err_reserved("MISSING", "no such case")

    # ------------------------------------------------------------ field access
    # ------------------------------------------------------------ properties
    def prop_of(self, obj, name):
        """The PropertyDecl called `name` on a tuple value, or None."""
        if obj.tname is None or not isinstance(name, str):
            return None
        info = self.tuples.get(obj.tname)
        if info is None or not info.props:
            return None
        return info.props.get(name)

    def prop_read(self, obj, pd):
        """Read a property that has a getter body, or none stored (computed, lazy, custom `get`)."""
        if pd.lazy:
            c = obj.lazy
            if c is not None and pd.name in c:
                return c[pd.name]
            v = self._prop_get(obj, pd)
            if obj.lazy is None:
                obj.lazy = {}
            obj.lazy[pd.name] = v                  # computed once for this value; a rebuilt tuple starts empty
            return v
        if pd.stored and not (pd.get is not None and not isinstance(pd.get, str)):
            return obj.vals[obj.names.index(pd.name)]
        return self._prop_get(obj, pd)

    def _prop_get(self, obj, pd):
        ms = self.methods_of(obj, "__get_" + pd.name)
        return self.run_sync(self.apply_method(ms[0], obj, []))

    def field_get(self, obj, name, line=0):
        k = obj.__class__
        if k is TupleV:
            pd = self.prop_of(obj, name)
            if pd is not None and not pd.static and (not pd.stored or (pd.get is not None and not isinstance(pd.get, str))):
                return self.prop_read(obj, pd)
            if obj.names and name in obj.names:
                i = obj.names.index(name)
                x = obj._vals[i]
                if x.__class__ is ExtV:                  # external state: loaded on this read, and not kept
                    x = self.ext_read_sync(x)
                    if x.__class__ is TupleV and x.tname == obj._vals[i].dname:
                        return self.delegate_get_sync(x)
                    return x
                if x.__class__ is NeedV:                 # a lazy field: forced on this read only, and kept in its place
                    x = self.run_sync(self._force_need(x))
                    obj._vals[i] = x
                if obj.tname and obj.tname in self.tuples and name in self.tuples[obj.tname].delegates:
                    return self.delegate_get_sync(x)
                return x
            if isinstance(name, int):
                return obj.vals[name]
            raise Abort(f"{obj.tname or 'tuple'} has no field '{name}'", line)
        if k is EnumV:
            if obj.et is RESULT_T and not (name in ("value", "error")):
                # Result field forwarding
                if obj.case == "Err":
                    return obj
                inner = obj.vals[0]
                return Ok(self.field_get(inner, name, line))
            if obj.names and name in obj.names:
                i = obj.names.index(name)
                x = obj._vals[i]
                if x.__class__ is NeedV:                     # a lazy payload: forced on this read only
                    x = self.run_sync(self._force_need(x))
                    obj._vals[i] = x
                return x
            if isinstance(name, int):
                return obj.vals[name]
            raise Abort(f"{obj.et.name}.{obj.case} has no field '{name}'", line)
        if k is GenV and obj.base.__class__ is TypeV:
            obj = TypeV(obj.base.name, obj.base.info, obj.targs)
            k = TypeV
        if k is TypeV:
            return self.type_member(obj, name, line)
        if k is PkgV:
            v = obj.env.vars.get(name, MISSING)
            if v is MISSING:
                raise Abort(pkg_missing(obj, name), line)
            return v
        if k is RangeV:
            if name not in ("limit", "step"):
                raise Abort(f"a Range has the fields limit and step, not '{name}'; use first(r) and last(r) for the values it reaches", line)
            return {"limit": obj.limit, "step": obj.step}[name]
        if isinstance(name, int) and isinstance(obj, Collection):
            return obj.items[name]
        # zero-argument method / function used as a value
        ms = self.methods_of(obj, name)
        if ms:
            return self.run_sync(self.apply_method(ms[0], obj, []))
        raise Abort(f"{shown_type_name(obj)} has no field '{name}'", line)

    def delegate_get_sync(self, dv):
        ms = self.methods_of(dv, "get_value")
        if ms:
            return self.run_sync(self.apply_method(ms[0], dv, []))
        return dv.vals[0]

    def has_delegate(self, tname, fname):
        info = self.tuples.get(tname)
        return info is not None and fname in info.delegates

    def try_user_show(self, v):
        ms = self.methods_of(v, "show")
        if ms:
            return self.run_sync(self.apply_method(ms[0], v, []))
        return None

    # ------------------------------------------------------------ indexing
    def index_call(self, coll, n, env):
        keyed = coll.__class__ is TupleV and coll.names is not None          # a name in a tuple's parentheses is a field name; in a Dict it is a variable
        args = []
        for a in n.args:
            e = a.expr
            if keyed and e.__class__ is Name:
                args.append(e.name)
                continue
            if e.__class__ is Dollar:
                v = yield from self.ev(e.expr, env)
            else:
                v = yield from self.ev(e, env)
            args.append(v)
        if n.trailing is not None:
            raise Abort("an index cannot take a trailing lambda", n.line)
        return self.index_get(coll, args, n.line)

    def index_get(self, coll, args, line=0):
        k = coll.__class__
        if k is DictV:
            key = norm_key(args[0])
            found = coll.lookup(key)
            if found is not MISSING:
                return Ok(found)
            return err_reserved("MISSING", "no such key")
        if k is TupleV:
            key = args[0]
            if isinstance(key, int):
                if not 0 <= key < len(coll.vals):
                    raise Abort("tuple index out of range", line)
                return coll.vals[key]
            return self.field_get(coll, key, line)
        if k is ArrayV and coll.shape is not None:
            return self.multi_index(coll, args, line)
        if k is DLListV and args and isinstance(args[0], int):
            i = args[0]
            if i < 0 or i >= coll.count:
                raise Abort(f"index {i} out of range (length {coll.count})", line)
            return coll.at(i)                             # walks from the focus: no copy of the whole list
        if k is ListV or k is DLListV or k is ArrayV or k is RingV:
            i = args[0]
            if isinstance(i, RangeV):
                if i.explicit and i.step != 1:
                    return self.new_seq_like(coll, [coll.items[k] for k in i.indices(len(coll), line)])
                s, e = self.slice_bounds(i, len(coll), line)
                return self.new_seq_like(coll, coll.items[s:e])
            if not isinstance(i, int):
                raise Abort(f"cannot index with {shown_type_name(i)}", line)
            if i < 0 or i >= len(coll):
                raise Abort(f"index {i} out of range (length {len(coll)})", line)
            return coll.get(i)
        if k is str:
            i = args[0]
            b = coll.encode("utf-8")
            if isinstance(i, RangeV):
                if i.explicit and i.step != 1:
                    cut = bytes(b[k] for k in i.indices(len(b), line))
                else:
                    s, e = self.slice_bounds(i, len(b), line)
                    cut = b[s:e]
                try:
                    return cut.decode("utf-8")
                except UnicodeDecodeError:
                    raise Abort("the slice cuts a multi-byte character in half (text slices count bytes)", line)
            if i < 0 or i >= len(b):
                raise Abort(f"index {i} out of range", line)
            return INT_CLASSES["Byte"](b[i])
        if k is SetV:
            return coll.has(norm_key(args[0]))
        raise Abort(f"cannot index {shown_type_name(coll)}", line)

    def new_seq_like(self, like, items):
        if like.kind == "List":
            return ListV(items, max(like.cap, len(items)))
        return ArrayV(items, len(items))

    def slice_bounds(self, r, n, line=0):
        s = r.start if r.start is not None else 0
        if r.limit is None:
            e = n
        else:
            e = r.limit + 1 if r.incl else r.limit
        if s < 0 or e > n or s > e:
            raise Abort(f"slice {s}..<{e} out of range (length {n})", line)
        return s, e

    def multi_index(self, m, args, line=0):
        shape = m.shape
        if len(args) != len(shape):
            raise Abort("wrong number of indices for this Array", line)
        ranges = []
        keep = []
        for a, dim in zip(args, shape):
            if isinstance(a, RangeV):
                if a.explicit and a.step != 1:
                    ranges.append(a.indices(dim, line))
                    keep.append(True)
                    continue
                s, e = self.slice_bounds(a, dim, line)
                ranges.append(list(range(s, e)))
                keep.append(True)
            else:
                if not 0 <= a < dim:
                    raise Abort(f"index {a} out of range", line)
                ranges.append([a])
                keep.append(False)
        strides = []
        st = 1
        for d in reversed(shape):
            strides.insert(0, st)
            st *= d
        items = []

        def rec(dim, off):
            if dim == len(shape):
                items.append(m.items[off])
                return
            for i in ranges[dim]:
                rec(dim + 1, off + i * strides[dim])
        rec(0, 0)
        newshape = [len(r) for r, kp in zip(ranges, keep) if kp]
        if not newshape:
            return items[0]
        if len(newshape) == 1:
            return ArrayV(items, len(items))
        return ArrayV(items, len(items), shape=newshape)

    # ------------------------------------------------------------ apply
    def apply(self, f, pos, named=None, refspec=None, env=None, targs=None, spreads=None, line=0, hint=None):
        k = f.__class__
        named = named or {}
        if k is Closure:
            return self.call_closure(f, pos, named, refspec, env, targs, line)
        if k is Builtin:
            if pos and self.impls:
                k0 = pos[0].__class__
                if k0 is TupleV or k0 is EnumV:              # a type's own method of that name wins over the prelude function
                    m = self.find_method_for(pos[0], f.name, env)
                    if m is not None and m.node.params and m.node.params[0].name == "self":
                        return self.apply(m, pos, named, refspec, env, targs, spreads, line, hint)
            self.call_env = env
            return self.call_builtin(f, pos, named, targs, line)
        if k.__name__ == "ForeignFn":
            from .ffi import call_foreign
            return call_foreign(self, f, pos, named, refspec, env, line)
        if k is PartialV:
            return self.apply(f.fn, f.pre + list(pos) + f.post, named, refspec, env, targs, None, line)
        if k is ComposeV:
            return self.call_compose(f, pos, named)
        if k is TypeV:
            if targs and CONTRACTS[0] and getattr(f.info, "tparams", None):
                return self.construct_alias_targs(f, targs, pos, named, spreads or [], env, line, hint)
            return self.construct(f, pos, named, spreads or [], env, line, hint)
        if k is CaseV:
            return self.construct_case(f, pos, named, spreads or [], env, line)
        if k is GenV:
            return self.apply(f.base, pos, named, refspec, env, f.targs, spreads, line, hint)
        if k is PathV:
            return Done(self.path_get(f, pos[0]))
        if k in (ListV, DLListV, ArrayV, RingV, DictV, str, TupleV):
            return Done(self.index_get(f, pos, line))
        raise Abort(f"{shown_type_name(f)} is not callable", line)

    def call_compose(self, f, pos, named):
        v = yield from self.apply(f.fns[0], pos, named)
        for g in f.fns[1:]:
            v = yield from self.apply(g, [v])
        return v

    def call_builtin(self, f, pos, named, targs, line):
        if line:
            self.line = line
        if self.strings_limit is not None:
            if f.gen:
                return self.charged_builtin(f.fn(self, pos, named, targs), pos)
            return Done(self.charge_fresh(f.fn(self, pos, named, targs), pos))
        if f.gen:
            return f.fn(self, pos, named, targs)
        return Done(f.fn(self, pos, named, targs))

    def charge_fresh(self, r, args):
        """A string a builtin returns that is not one of its arguments was built at run time: it goes on the strings stack (GC off)."""
        if r.__class__ is str and not any(r is a for a in args):
            self.charge_space("s", len(r))
        return r

    def charged_builtin(self, gen, args):
        r = yield from gen
        return self.charge_fresh(r, args)

    def path_get(self, p, v):
        for s in p.segs:
            v = self.field_get(v, s)
        return v

    # ------------------------------------------------------------ closure calls
    def call_closure(self, c, pos, named, refspec, cenv, targs, line):
        self.using_env = cenv                 # where a `using` parameter looks first: the caller's scope
        node = c.node
        if node.__class__ is FnGroup:
            return self.call_group(c, pos, named, refspec, cenv, targs, line)
        return self.call_one(c, node, pos, named, refspec, cenv, targs, line)

    def call_group(self, c, pos, named, refspec, cenv, targs, line):
        grp = c.node
        for clause in grp.clauses:
            r = self.try_bind(c, clause, pos, named, targs)
            if r is not None:
                if getattr(clause, "guard", None) is not None:
                    ok = yield from self.ev(clause.guard, r)
                    if ok is not True:
                        continue
                return (yield from self.run_bound(c, clause, r, refspec, cenv, line))
        raise Abort(f"no clause of '{grp.name}' matches the arguments", line)

    def call_one(self, c, node, pos, named, refspec, cenv, targs, line):
        fib = self.cur_fiber
        counted = fib is not None and (self.strings_limit is not None or self.temps_limit is not None)
        ms, mt = (fib.strs, fib.tmps) if counted else (0, 0)
        while True:
            r = self.try_bind(c, node, pos, named, targs, strict=True)
            if targs and CONTRACTS[0]:
                yield from self.check_alias_targs(node, targs, r, line)
            try:
                return (yield from self.run_bound(c, node, r, refspec, cenv, line))
            except TailCall as t:
                pos, named = t.pos, t.named
                if counted:
                    fib.strs, fib.tmps = ms, mt      # a self tail call is a reset point (GC off): it rewinds to the entry position

    def construct_alias_targs(self, t, targs, pos, named, spreads, env, line, hint):
        """`Box[Pos](-1)` with `tuple Box[T]` whose field has type `T`: a field whose type is a type parameter bound to a refined alias
        is checked against the alias's condition, as the parameters of a call are."""
        tv = yield from self.construct(t, pos, named, spreads, env, line, hint)
        if tv.__class__ is not TupleV:
            return tv
        tps = [tp.name for tp in t.info.tparams or [] if getattr(tp, "name", None)]
        flat = targs[0] if targs and isinstance(targs[0], list) else targs
        for i, fd in enumerate(t.info.fields or []):
            ft = getattr(fd, "type", None)
            if ft.__class__ is not TName or len(ft.path) != 1 or ft.path[0] not in tps or i >= len(tv.vals):
                continue
            idx = tps.index(ft.path[0])
            if idx >= len(flat):
                continue
            a = flat[idx]
            aname = a.path[0] if a.__class__ is TName and len(a.path) == 1 and not a.groups else (a if isinstance(a, str) else None)
            if aname not in self.alias_conds:
                continue
            cond, text = self.alias_conds[aname]
            ienv = t.info.env.child() if getattr(t.info, "env", None) is not None else env.child()
            ienv.vars["self"] = tv.vals[i]
            ok = yield from self.ev(cond, ienv)
            if ok is not True:
                raise Abort(f"precondition failed in {t.name}: {text}, for the type argument `{aname}` (caller bug)", line)
        return tv

    def check_alias_targs(self, node, targs, r, line):
        """A parameter whose type is a type parameter bound to a refined alias (`f[Pos](x)` with `fn f[T](x T)`) is checked
        against the alias's condition, as a parameter declared with the alias is (the caller's bug)."""
        tps = [t.name for t in (node.tparams or []) if getattr(t, "name", None)]
        for p in node.params or []:
            if p.type.__class__ is not TName or len(p.type.path) != 1 or p.type.path[0] not in tps or not p.name:
                continue
            idx = tps.index(p.type.path[0])
            flat = targs[0] if targs and isinstance(targs[0], list) else targs
            if idx >= len(flat):
                continue
            a = flat[idx]
            aname = a.path[0] if a.__class__ is TName and len(a.path) == 1 and not a.groups else (a if isinstance(a, str) else None)
            if aname not in self.alias_conds:
                continue
            cond, text = self.alias_conds[aname]
            ienv = r.child() if hasattr(r, "child") else r
            ienv.vars["self"] = r.vars[p.name]
            ok = yield from self.ev(cond, ienv)
            if ok is not True:
                raise Abort(f"precondition failed in {node.name}: {text}, for the type argument `{aname}` (caller bug)", line)

    def _ref_recv(self, node):
        """Whether a method's receiver is passed by `ref`: its flag, or a `ref self` first parameter."""
        if not isinstance(node, FnDecl):
            return False
        if "ref_self" in (node.flags or ()):
            return True
        return bool(node.params) and node.params[0].name == "self" and node.params[0].mod == "ref"

    def try_bind(self, c, node, pos, named, targs, strict=False):
        """Bind arguments to parameters. Returns the call Env or None when a clause doesn't match."""
        params = node.params or []
        pos = list(pos)
        selfval = c.bound if c.bound is not None else (pos[0] if pos and params and params[0].name == "self" and c.impl is not None else None)
        base = c.env
        recvenv = None
        if c.bound is not None:
            recvenv = Env(base)
            recvenv.recv = RecvCell(c.bound, self._ref_recv(node))
            recvenv.vars["Self"] = self.type_value(type_name(c.bound))
            recvenv.vars["\0self"] = c.bound            # the receiver the call started with, for the write-back check below
            if c.bound.__class__ is TupleV and c.bound.targs is not None:
                self.bind_receiver_targs(c, recvenv, c.bound)
            base = recvenv
            if params and params[0].name == "self" and not isinstance(node, Lambda):
                pos = [c.bound] + pos
                recvenv.recv = RecvCell(c.bound, self._ref_recv(node))
        elif selfval is not None and params and params[0].name == "self" and not isinstance(node, Lambda):
            # `self` passed as an ordinary first argument: `Self` still names the receiver's type inside the body
            recvenv = Env(base)
            recvenv.recv = RecvCell(selfval, self._ref_recv(node))   # a bare field name in the body reads the receiver's field
            recvenv.vars["\0self"] = selfval                # the receiver the call started with (not a name Moxie source can write)
            recvenv.vars["Self"] = self.type_value(type_name(selfval))
            base = recvenv
        if node.__class__ is Lambda and (node.recv is not None or c.recv) and pos:
            # a receiver function: the first value is the receiver (its fields are in scope)
            rv = pos.pop(0)
            recvenv = Env(base)
            recvenv.recv = RecvCell(rv, False)
            recvenv.vars["self"] = rv
            base = recvenv
        env = Env(base)
        env.labels = getattr(node, "label", None)          # `t: fn`: the scope that `name@t` looks into
        if node.__class__ is FnDecl:
            from .owned import owned_move_params
            env.owned = owned_move_params(node) or None   # move parameters this body may update in place
        if pos and params and params[0].name == "self" and c.impl is not None and pos[0].__class__ is TupleV \
                and pos[0].targs is not None and c.bound is None:
            self.bind_receiver_targs(c, env, pos[0])
        env.func = FnCtx(getattr(node, "name", "<lambda>"), getattr(node, "ret", None), c)
        # inferred tuple unpack
        # only a single tuple argument can unpack, so the count of real parameters is taken only then
        if len(pos) == 1 and pos[0].__class__ is TupleV and not named \
                and sum(1 for p in params if p.mod != "using" and not p.variadic) >= 2:
            nreal = sum(1 for p in params if p.mod != "using" and not p.variadic)
            tv = pos[0]
            if len(tv.vals) == nreal or (len(tv.vals) >= nreal and any(p.variadic for p in params)):
                if tv.names and all(n in [p.name for p in params] for n in tv.names):
                    named = dict(zip(tv.names, tv.vals))
                    pos = []
                else:
                    pos = list(tv.vals)
        # generic parameters
        if node.__class__ is FnDecl and node.tparams:
            tp = self.infer_tparams(node, pos, env)
            if targs:
                names = [t.name for t in node.tparams]
                for nm, ta in zip(names, targs[0]):
                    if ta.__class__ is THole and nm in tp:
                        continue                  # `_` leaves a parameter to inference
                    tp[nm] = self.targ_value(ta, c.env)
            for k2, v2 in tp.items():
                env.vars[k2] = v2
            sizes = {k2: v2 for k2, v2 in tp.items() if v2.__class__ is int}     # every size this call fixed, so a `where` can name another
            for tpd in node.tparams:
                if tpd.where is not None and tpd.name in sizes:
                    from .check import const_eval
                    if const_eval(tpd.where, sizes) is False:
                        if set(sizes) == {tpd.name}:
                            raise Abort(f"`{tpd.name}` is {sizes[tpd.name]} in this call to `{node.name}`, which fails the `where` constraint on `{tpd.name}`")
                        known = ", ".join(f"{k2} is {v2}" for k2, v2 in sizes.items())
                        raise Abort(f"this call to `{node.name}` fails the `where` constraint on `{tpd.name}` ({known})")
        i = 0
        npos = len(pos)
        remaining_nonusing = len([p for p in params if p.mod != "using"])
        used_named = set()
        for pi, p in enumerate(params):
            pname = p.name
            if p.mod == "using":
                if i < npos and (pos[i] is USING or npos - i > remaining_nonusing):
                    v = pos[i]
                    i += 1
                    if v is USING:
                        v = self.find_using(c.env, env, p)
                elif pname in named:
                    v = named[pname]
                    used_named.add(pname)
                else:
                    v = self.find_using(c.env, env, p)
                if pname:
                    env.vars[pname] = v
                    if env.usings is None:
                        env.usings = {}
                    env.usings[pname] = v         # a `using` parameter is a candidate for the calls in the body
                continue
            remaining_nonusing -= 1
            if p.variadic:
                rest = pos[i:]
                i = npos
                if pname in named:
                    nv = named[pname]
                    rest = list(nv.items) if isinstance(nv, Collection) else [nv]
                    used_named.add(pname)
                arr = (ListV if GC[0] else ArrayV)([self.coerce(x, p.type, c.env) for x in rest])
                if pname:
                    env.vars[pname] = arr
                continue
            if i < npos:
                v = pos[i]
                i += 1
            elif pname is not None and pname in named:
                v = named[pname]
                used_named.add(pname)
            elif p.default is not None:
                v = self.run_sync(self.evh(p.default, c.env, p.type))
            else:
                if strict:
                    raise Abort(f"missing argument '{pname}' in call to {getattr(node, 'name', 'function')}")
                return None
            if v is USING:
                v = self.find_using(c.env, env, p)
            if p.pat is not None:
                b = {}
                if not self.pmatch(p.pat, v, b, env):
                    if strict:
                        raise Abort("argument does not match the parameter pattern")
                    return None
                env.vars.update(b)
                if p.type is not None and not strict:
                    pass
                continue
            if p.type is not None:
                if selfval is not None and p.type.__class__ is TName and p.type.path == ["Self"] and not p.type.groups \
                        and type_name(v) in self.impls and type_name(selfval) in self.impls and type_name(v) != type_name(selfval):
                    raise Abort(f"`{p.name}` must have the same type as the receiver (`{type_name(selfval)}`), but this one is a "
                                f"`{type_name(v)}`: an `any` value hides its type, so use a generic function "
                                f"`fn f[T I](a T, b T)` or a `when` on the concrete types")
                # no_convert: the value already has the declared type, so the type check and the coerce call are skipped
                plain = v.__class__ is not LazyV and self.no_convert(v, p.type)
                if not plain and p.mod == "move" and v.__class__ in (ListV, ArrayV, DictV, SetV) and v.pv is None \
                        and self.type_matches(v, p.type, c.env, self.tparam_names(node)):
                    plain = True     # a moved collection that already has its declared type is passed as it is, not rebuilt
                if not strict and v.__class__ is not LazyV and p.mod != "lazy" and not plain:
                    if not self.type_matches(v, p.type, c.env, self.tparam_names(node)):
                        return None
                if v.__class__ is not LazyV and not plain:
                    v = self.coerce(v, p.type, c.env)
                    if strict and node.__class__ is FnDecl and p.mod != "lazy" \
                            and not self.type_matches(v, p.type, c.env, self.tparam_names(node)):
                        raise Abort(f"type error in call to `{node.name}`: parameter `{p.name}` is `{self.show_type(p.type)}`, "
                                    f"but the argument is a `{type_name(v)}`")
                if p.type.__class__ is TFn and p.type.recv is not None and v.__class__ is Closure \
                        and v.node.__class__ is Lambda and not v.recv:
                    nv = Closure(v.node, v.env, v.name)
                    nv.recv = True
                    v = nv
            if pname is not None:
                env.vars[pname] = v
        if i < npos and strict:
            raise Abort(f"too many arguments in call to {getattr(node, 'name', 'function')}")
        if i < npos and not strict:
            return None
        loc = getattr(node, "locals", None)
        if loc:
            for pn, ln in zip([p.name for p in params], loc):
                if pn in env.vars and pn != ln:
                    env.vars[ln] = env.vars[pn]
        if node.__class__ is Lambda and not params:
            pass
        return env

    def tparam_names(self, node):
        if node.__class__ is FnDecl and node.tparams:
            return {t.name for t in node.tparams}
        return None

    def close_type(self, t, env, bound=()):
        """`t` with each type parameter that `env` already binds to a type value replaced by that value, so a lambda keeps what it closed over."""
        c = t.__class__
        if c is TName:
            if len(t.path) == 1 and t.path[0] not in bound and env is not None:
                v = env.lookup(t.path[0])
                if v.__class__ is TypeV and not t.groups and (not self.only_params or v.name != t.path[0]):
                    return v
            if t.groups:
                return TName(t.path, [[self.close_type(x, env, bound) for x in g] for g in t.groups], line=t.line)
            return t
        if c is TLambda:
            return TLambda(t.params, self.close_type(t.body, env, tuple(bound) + tuple(p.name for p in t.params)), line=t.line)
        if c is TApp:
            return TApp(self.close_type(t.fn, env, bound), [[self.close_type(x, env, bound) for x in g] for g in t.groups], line=t.line)
        if c is TTuple:
            return TTuple([(lab, self.close_type(x, env, bound) if x is not None else None) for lab, x in t.items], line=t.line)
        if c is TFn:
            return TFn([(lab, self.close_type(x, env, bound)) for lab, x in t.params], self.close_type(t.ret, env, bound), t.recv, [self.close_type(x, env, bound) for x in t.caps] if t.caps is not None else None, line=t.line)
        return t

    def targ_value(self, ta, env):
        if ta.__class__ is TypeV:
            return ta
        if ta.__class__ in (TLambda, TApp):
            from .typelam import as_ctor, reduce_app, TypeLambdaError
            try:
                lam = reduce_app(ta) if ta.__class__ is TApp else ta
                ctor = as_ctor(self.close_type(lam, env)) if lam.__class__ is TLambda else lam
            except TypeLambdaError as e:
                raise Abort(str(e), getattr(ta, "line", 0))
            return self.targ_value(ctor, env)
        if isinstance(ta, TName):
            if len(ta.path) == 1 and not ta.groups:
                v = env.lookup(ta.path[0]) if env is not None else MISSING
                if v.__class__ is TypeV:              # a type parameter already bound to a type value
                    return v
                al = self.aliases.get(ta.path[0])
                tps = self.alias_tps.get(ta.path[0])
                if al is not None and tps and al[0] == "alias":     # a generic alias is a type lambda with a name
                    from .typelam import alias_lambda
                    return self.targ_value(alias_lambda(tps, al[1], ta.line), env)
            if len(ta.path) == 1 and ta.groups and len(ta.groups) == 1 and self.alias_tps.get(ta.path[0]) \
                    and self.aliases[ta.path[0]][0] == "alias":     # `Fail[_]` or `Fail[Int]`: the alias applied
                from .typelam import alias_lambda, apply_ctor, TypeLambdaError
                try:
                    r = apply_ctor(alias_lambda(self.alias_tps[ta.path[0]], self.aliases[ta.path[0]][1], ta.line), list(ta.groups[0]))
                except TypeLambdaError as e:
                    raise Abort(str(e), ta.line)
                return self.targ_value(r, env)
            if len(ta.path) == 1 and ta.path[0] in self.tuples:
                return TypeV(ta.path[0], self.tuples[ta.path[0]], self.close_groups(ta.groups, env))
            return TypeV(ta.path[-1], self.type_info_for(ta.path[-1]), self.close_groups(ta.groups, env))
        if isinstance(ta, TExpr):
            return self.run_sync(self.ev(ta.expr, env))
        return TypeV("?", None)

    only_params = False

    def close_groups(self, groups, env):
        if not groups:
            return groups
        return [[self.close_type(x, env) if x.__class__ is not TExpr else x for x in g] for g in groups]

    def close_targs(self, groups, env):
        """The explicit type arguments of a call (`f[R](x)`, `Tree[T]`) with each type parameter of the enclosing generic replaced by the
        type it is bound to; a declared type (`Point`, bound under its own name) stays a name, which is what the built-ins expect."""
        self.only_params = True
        try:
            return self.close_groups(groups, env)
        finally:
            self.only_params = False

    def find_using(self, cenv, env, p):
        """The value a `using` parameter takes: the nearest enclosing scope of the CALL that has a `using` value of the parameter's
        type, then the scope the function was defined in. Two fitting values in one scope are ambiguous."""
        for start in (getattr(self, "using_env", None), env):
            e = start
            while e is not None:
                if e.usings:
                    fit = [(k, v) for k, v in e.usings.items() if p.type is None or self.type_matches(v, p.type, cenv)]
                    if len(fit) > 1 and len({id(v) for _, v in fit}) > 1:
                        raise Abort(f"ambiguous 'using' for parameter '{p.name}': {', '.join(k for k, _ in fit)} are in the same scope")
                    if fit:
                        return fit[0][1]
                e = e.parent
        raise Abort(f"no 'using' value in scope for parameter '{p.name}'")

    def run_bound(self, c, node, env, refspec, cenv, line):
        body = node.body
        if body is None:
            raise Abort(f"function '{getattr(node, 'name', '?')}' has no body", line)
        contracts = getattr(node, "contracts", None) if CONTRACTS[0] else None
        cenv0 = env
        ic = getattr(c, "iface_contracts", None) if CONTRACTS[0] else None
        if ic:
            # the interface's contract, with its parameter names mapped onto the implementation's
            cenv0 = env.child()
            for ip, np_ in zip(ic[0], node.params or []):
                if ip.name != np_.name and np_.name in env.vars:
                    cenv0.vars[ip.name] = env.vars[np_.name]
            contracts = list(contracts or []) + list(ic[1])
        if contracts:
            for kw, expr, ln, text in contracts:
                if kw == "requires":
                    ok = yield from self.ev(expr, cenv0.child())
                    if ok is not True:
                        raise Abort(f"precondition failed in {getattr(node, 'name', None) or 'a function value'}: {text} (caller bug)", line)
        if self.heap_limit is not None:
            heap.tick(self)
        fib, fs = self.cur_fiber, 0
        if self.stack_limit is not None and getattr(fib, "stack", None) is not None and node.__class__ is FnDecl:
            fs = self.frame_size(node)
            if fib.stack + fs > self.stack_limit:
                raise Abort(f"stack overflow in {node.name}: the fiber's [fibers] stack of {self.stack_limit:,} bytes is full", line)
            fib.stack += fs
        depth = self.depth = self.depth + 1          # Interp.depth is 0 until the first call
        try:
            if node.__class__ is FnDecl and node.ret is not None:
                hint = node.ret
            else:
                hint = None
            try:
                if body.__class__ is Block:
                    v = yield from self.exec_body(body.stmts, env, hint)
                else:
                    v = yield from self.exec_stmt(body, env, hint)
                    if UTAGS and isinstance(v, Collection):
                        tg = UTAGS.get(id(body.e if body.__class__ is ExprStmt else body))
                        if tg is not None:
                            v.tag = tg[1]
            except ReturnEx as r:
                v = r.value
        finally:
            self.depth = depth - 1
            if fs:
                fib.stack -= fs
        if node.__class__ is FnDecl and node.ret is not None:
            if not self.no_convert(v, node.ret):      # the result already has the declared type: no coerce call
                v = self.coerce(v, node.ret, env)     # the call's scope: a size in the result type (`Array[T][n + m]`) is bound there
        elif node.__class__ is Lambda and node.ret is not None:
            if not self.no_convert(v, node.ret):
                v = self.coerce(v, node.ret, env)
        if contracts:
            cenv2 = cenv0.child()
            cenv2.vars["result"] = v
            for kw, expr, ln, text in contracts:
                if kw == "ensures":
                    ok = yield from self.ev(expr, cenv2)
                    if ok is not True:
                        raise Abort(f"postcondition failed in {node.name}: {text} (supplier bug)", line)
        if refspec and cenv is not None:
            params = node.params or []
            for key, cname in refspec.items():
                if isinstance(key, int):
                    real = [p for p in params]
                    if c.bound is not None and not (params and params[0].name == "self"):
                        idx = key
                    else:
                        idx = key
                    pn = real[idx].name if idx < len(real) else None
                else:
                    pn = key
                if pn is not None and pn in env.vars:
                    (cenv.find_scope(cname) or cenv).vars[cname] = env.vars[pn]
        if c.bound is not None or (node.__class__ is FnDecl and node.params and node.params[0].name == "self"):
            e = env.parent
            if node.__class__ is FnDecl and node.params and node.params[0].name == "self" and "self" in env.vars:
                # an explicit `self` parameter: if the body rebound the variable, that value is the receiver; if it only wrote
                # fields, the receiver cell holds them
                var = env.vars["self"]
                re_ = env.parent
                while re_ is not None and re_.recv is None:
                    re_ = re_.parent                     # the receiver's environment may sit a few levels up
                recv0 = re_.vars.get("\0self") if re_ is not None else None
                cell = re_.recv.value if re_ is not None else var
                self._last_self = cell if var is recv0 else var
            elif e is not None and e.recv is not None:
                self._last_self = e.recv.value      # the receiver after the body ran: a `ref self` method writes it back
        return v

    def exec_body(self, stmts, env, hint):
        last = UNIT
        k = len(stmts) - 1
        for i, s in enumerate(stmts):
            if i == k:
                last = yield from self.exec_stmt(s, env, hint)
                if UTAGS and isinstance(last, Collection):
                    tg = UTAGS.get(id(s.e if s.__class__ is ExprStmt else s))
                    if tg is not None:
                        last.tag = tg[1]
            else:
                yield from self.exec_stmt(s, env)
        return last

    def type_value(self, name):
        if name in self.tuples:
            return TypeV(name, self.tuples[name])
        if name in self.enums:
            return TypeV(name, self.enums[name])
        return TypeV(name)


NUM_TYPE_NAMES = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt", "UInt8", "UInt16", "UInt32", "UInt64",
                  "Byte", "BigInt", "Float", "Double", "LongDouble", "Decimal"}


def _num_const(name, k):
    if name == "String":
        return ""
    if name in ("Float", "Double", "LongDouble"):
        return float(k)
    if name == "Decimal":
        from decimal import Decimal
        return Dec(Decimal(k))
    return k


def _read_scalar(name, text):
    s = text.strip()
    try:
        if name == "String":
            return Ok(text)
        if name == "Bool":
            if s in ("true", "false"):
                return Ok(s == "true")
            raise ValueError
        if name == "Char":
            if len(s) == 1:
                return Ok(s)
            raise ValueError
        if name in ("Float", "Double", "LongDouble"):
            return Ok(float(s))
        if name == "Decimal":
            from decimal import Decimal
            return Ok(Dec(Decimal(s)))
        return Ok(int(s))
    except ValueError:
        return err_reserved("MISSING", "cannot read " + name)


def _counted(I, r):
    """Count an opened Connection in the observed pool report."""
    if getattr(r, "case", None) == "Ok":
        r.vals[0].pools = I.pools
        I.pools.acquire("Connection")
    return r


def pkg_missing(pkg, name):
    if name in getattr(pkg, "internal", ()):
        return f"'{name}' is internal to package {pkg.name} and cannot be used from outside it"
    return f"package {pkg.name} has no export '{name}'"
