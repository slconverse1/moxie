"""Bindings, assignment to places, and updates (mixin)."""
import sys
from .ast import *   # noqa
from .values import *   # noqa
from .core import *   # noqa
from .types_ import *   # noqa
from .calls import LazyV, NeedV, RecvCell


BUF_BASE = 2        # references to a List's buffer: the List's own attribute, getrefcount's argument
DICT_INPLACE_BASE = 4     # GC off: the dict is held by its name, the update's locals and the getrefcount argument (measured)
INPLACE_BASE = 3     # references to an array held by its variable: the scope's dict, a local of _inplace_set, getrefcount's argument


def _mentions(node, name):
    """True when the name `name` occurs anywhere in `node` (conservative: any occurrence counts)."""
    if isinstance(node, N):
        if node.__class__.__name__ == "Name" and node.name == name:
            return True
        return any(_mentions(getattr(node, f, None), name) for f in node._fields)
    if isinstance(node, (list, tuple)):
        return any(_mentions(x, name) for x in node)
    return False


class PlacesMixin:
    def ev_Assign(self, n, env):
        pat = n.targets
        op = n.op
        if n.lazy:
            env.vars[pat.name] = NeedV(n.value, env, n.ann, label=pat.name, line=getattr(n, 'line', 0))          # `lazy x = expr`: computed on first read
            return Done(UNIT) if False else UNIT
        if op != "=":
            cur = yield from self.read_place(pat, env)
            rhs = yield from self.ev(n.value, env)
            value = yield from self.binop(op[:-1], cur, rhs, n.line)
        else:
            if n.ann is None and not n.vis and ((yield from self._inplace_set(pat, n, env)) or (yield from self._inplace_set_add(pat, n, env))):
                return UNIT
            if n.ann is not None:
                value = yield from self.evh(n.value, env, n.ann)
                if UTAGS and isinstance(value, Collection):
                    tg = UTAGS.get(id(n.value))
                    if tg is not None:
                        value.tag = tg[1]
                value = self.coerce(value, n.ann, env)
            else:
                value = yield from self.ev(n.value, env)
        yield from self.bind_pattern(pat, value, env, n)
        if n.vis:
            self.note_export(env, pat.name if isinstance(pat, PBind) else "", n.vis)
        return UNIT

    def _inplace_set(self, pat, n, env):
        """`a = set(a, i, v)` on a flat Array, List or Dict, and `a = remove(a, k)` on a flat Dict or Set (GC off). When no other reference to the collection exists, the old
        value is dead after this statement, so it is changed in place. Otherwise the update is done as the builtin
        does it, which copies. Returns False when the statement is not of one of these forms."""
        if pat.__class__ is not PBind or n.value.__class__ is not Call:
            return False
        name = pat.name
        c = n.value
        if c.fn.__class__ is not Name or c.trailing or c.block or c.chain or any(a.label is not None or a.mod is not None for a in c.args):
            return False
        kind = c.fn.name
        args = c.args or []
        if kind == "set" and len(args) == 3:
            pass
        elif kind == "remove" and len(args) == 2:
            pass
        else:
            return False
        if args[0].expr.__class__ is not Name or args[0].expr.name != name:
            return False
        if any(_mentions(a.expr, name) for a in args[1:]):
            return False
        e = env
        while e is not None and name not in e.vars:
            e = e.parent
        if e is None:
            return False
        arr = e.vars[name]
        if arr.__class__ not in (ArrayV, DictV, SetV, ListV) or arr.pv is not None:
            return False
        owned = (not GC[0]) and e.owned is not None and name in e.owned          # a move parameter the body only writes (owned.py)
        if arr.__class__ is ListV and kind != "set":
            return False
        if arr.__class__ is ArrayV and (kind != "set" or arr.shape is not None):
            return False
        if arr.__class__ is SetV and kind == "set":
            return False
        fv = yield from self.ev(c.fn, env)
        if fv.__class__ is not Builtin or getattr(fv, "name", None) != kind:
            return False
        vals = []
        for a in args[1:]:
            vals.append((yield from self.ev(a.expr, env)))
        if e.vars.get(name) is not arr:
            new = yield from self._update_copy(arr, kind, fv, vals, n)
        elif (owned or sys.getrefcount(arr) == INPLACE_BASE) and self._update_in_place(arr, kind, vals):
            return True
        else:
            new = yield from self._update_copy(arr, kind, fv, vals, n)
        yield from self.bind_pattern(pat, new, env, n)
        return True

    def _inplace_set_add(self, pat, n, env):
        """`s = s + x` on a Set that the body owns (owned.py, GC off): the element is added in place when it fits. Only a name
        or a literal is added, so a refusal leaves nothing evaluated twice that matters and the ordinary path runs."""
        v = n.value
        if pat.__class__ is not PBind or v.__class__ is not Binary or v.op != "+" or v.l.__class__ is not Name \
                or v.l.name != pat.name:
            return False
        x = v.r
        if x.__class__ is not Name and not x.__class__.__name__.endswith("Lit"):
            return False
        name = pat.name
        e = env
        while e is not None and name not in e.vars:
            e = e.parent
        if e is None or GC[0] or e.owned is None or name not in e.owned:
            return False
        arr = e.vars[name]
        if arr.__class__ is not SetV or arr.pv is not None:
            return False
        k = yield from self.ev(x, env)
        if k.__class__ is SetV or not self._update_in_place(arr, "add", [k]):
            return False
        return True

    def _update_in_place(self, arr, kind, vals):
        """Change `arr` in place if the update fits its capacity and bounds. Returns False to copy instead."""
        if arr.__class__ is ListV:
            # the buffer may be shared with other views of the same List (see ListV.appended), so it is written only when
            # no other reference to it exists; a view that is still held keeps the count above BUF_BASE
            i = vals[0]
            if i.__class__ is not int or not 0 <= i < arr.n or sys.getrefcount(arr.buf) != BUF_BASE:
                return False
            arr.buf[i] = vals[1]
            arr.conf = None
            return True
        if arr.__class__ is ArrayV:
            i = vals[0]
            if i.__class__ is not int or not 0 <= i < len(arr):
                return False
            arr._flat[i] = vals[1]
            return True
        if kind == "remove":
            if arr.__class__ is DictV:
                arr._d.pop(vals[0], None)
            else:
                arr._items.pop(vals[0], None)
            return True
        if arr.__class__ is DictV:
            k, v = vals[0], vals[1]
            if k not in arr._d and len(arr._d) >= arr.cap:
                return False
            arr._d[k] = v
            return True
        k = vals[0]
        if k not in arr._items and len(arr._items) >= arr.cap:
            return False
        arr._items[k] = True
        return True

    def _update_copy(self, arr, kind, fv, vals, n):
        """The update the builtin would make: a new collection."""
        if kind == "set":
            return self.set_index(arr, [vals[0]], vals[1])
        return fv.fn(self, [arr] + vals, {}, None)
        yield  # pragma: no cover

    def read_place(self, pat, env):
        c = pat.__class__
        if c is PBind:
            v = env.lookup(pat.name, self)
            if v is MISSING:
                raise Abort(f"undefined name '{pat.name}'")
            return v
        if c is PPlace:
            e = pat.expr
            if e.__class__ is Gimme:
                return env_scope_val(self.gimme_scope(e, env), e.name)
            if e.__class__ is Call:
                coll = yield from self.ev(e.fn, env)
                if coll.__class__ is DictV:
                    keys = yield from self.index_keys(coll, e, env)
                    k = keys[0]
                    found = coll.lookup(k)
                    if found is MISSING:
                        raise Abort(f"no such key {show(k)}")
                    return found
            return (yield from self.ev(e, env))
        raise Abort("cannot update this kind of target")

    def index_keys(self, coll, call, env):
        keyed = coll.__class__ is TupleV and coll.names is not None
        out = []
        for a in call.args:
            e = a.expr
            if keyed and e.__class__ is Name:
                out.append(e.name)
            elif e.__class__ is Dollar:
                out.append((yield from self.ev(e.expr, env)))
            else:
                out.append((yield from self.ev(e, env)))
        return out

    def bind_pattern(self, pat, value, env, node=None):
        c = pat.__class__
        if c is PBind:
            yield from self.rebind(env, pat.name, value)
            return
        if c is PWild:
            return
        if c is PPlace:
            yield from self.assign_place_value(pat.expr, value, env)
            return
        b = {}
        if not self.pmatch(pat, value, b, env):
            raise Abort("destructuring pattern did not match", getattr(node, "line", 0))
        for k, v in b.items():
            yield from self.rebind(env, k, v)

    def rebind(self, env, name, value):
        e = env
        if name == "self":
            # `self.n = v` in a `ref Self` method rebuilds the receiver itself, as a bare `n = v` does
            while e is not None and "self" not in e.vars:
                r = e.recv
                if r is not None:
                    if r.ref:
                        r.value = value
                        return
                    break
                e = e.parent
            e = env
        while e is not None:
            if name in e.vars:
                break
            r = e.recv
            if r is not None and r.ref and self._has_field(r.value, name):
                # inside a property's own accessors its bare name is the stored value; elsewhere a write goes through the property
                r.value = yield from self.field_set(r.value, name, value, raw=(self.accessor_prop(env.func) == name))
                return
            e = e.parent
        env.vars[name] = value

    def _has_field(self, v, name):
        if v.__class__ is TupleV:
            return bool(v.names) and name in v.names
        if v.__class__ is EnumV:
            return bool(v.names) and name in v.names
        return False

    def ev_ElseLet(self, n, env):
        value = yield from self.ev(n.value, env)
        b = {}
        if self.pmatch(n.pat, value, b, env):
            for k, v in b.items():
                yield from self.rebind(env, k, v)
            return UNIT
        hint = env.func.ret if env.func is not None else None
        scope = env
        if n.pat2 is not None:
            b2 = {}
            if not self.pmatch(n.pat2, value, b2, env):
                raise Abort("let-else: the value matched neither pattern", n.line)
            scope = Env(env)
            scope.vars.update(b2)
        r = yield from self.ev_body(n.else_, scope, hint)
        raise ReturnEx(r)

    # ------------------------------------------------------------ places
    def assign_place_value(self, expr, value, env):
        c = expr.__class__
        if c is Name:
            yield from self.rebind(env, expr.name, value)
            return
        if c is Gimme:
            self.gimme_scope(expr, env).vars[expr.name] = value
            return
        if c is Field:
            cur = yield from self.ev(expr.obj, env)
            new = yield from self.field_set(cur, expr.name, value)
            yield from self.assign_place_value(expr.obj, new, env)
            return
        if c is Call:
            coll = yield from self.ev(expr.fn, env)
            keys = yield from self.index_keys(coll, expr, env)
            if not GC[0] and expr.fn.__class__ is Name and coll.__class__ in (DictV, ArrayV, ListV) and coll.pv is None and len(keys) == 1:
                scope = env.find_scope(expr.fn.name)
                if scope is not None and scope.owned and expr.fn.name in scope.owned and scope.vars.get(expr.fn.name) is coll:
                    # a move parameter the body only writes (owned.py): no other holder exists, so the write is in place
                    if self._update_in_place(coll, "set", [keys[0], value]):
                        return
            if (not GC[0] and expr.fn.__class__ is Name and coll.__class__ is DictV and coll.pv is None and len(keys) == 1
                    and self._dict_unshared(expr.fn.name, env, coll)):
                # `d(k) = v` with GC off: nothing else holds the dict, so the update writes into it (the count is checked as in _inplace_set)
                if self._update_in_place(coll, "set", [keys[0], value]):
                    return
            new = self.set_index(coll, keys, value)
            yield from self.assign_place_value(expr.fn, new, env)
            return
        if c is Ref:
            yield from self.assign_place_value(expr.e, value, env)
            return
        raise Abort("cannot assign to this expression")

    def _dict_unshared(self, name, env, coll):
        """True when the only references to `coll` are the variable `name` and this update's locals (measured: 3 for an unshared dict)."""
        scope = env.find_scope(name)
        return scope is not None and scope.vars.get(name) is coll and sys.getrefcount(coll) == DICT_INPLACE_BASE

    def field_set(self, cur, name, value, raw=False):
        k = cur.__class__
        if k is TupleV:
            pd = None if raw else self.prop_of(cur, name)
            if pd is not None and not pd.static:
                return (yield from self.prop_set(cur, pd, value))
            if not (cur.names and name in cur.names) and not isinstance(name, int):
                raise Abort(f"{cur.tname or 'tuple'} has no field '{name}'")
            info = self.tuples.get(cur.tname) if cur.tname else None
            if info is not None and not isinstance(name, int):
                f = next(f for f in info.fields if f.name == name)
                if f.type is not None:
                    value = self.coerce(value, f.type, info.env)
                if f.delegate is not None:
                    value, err = yield from self.delegate_put(cur, name, value)
                    if err is not None:
                        raise Abort(f"the delegate of '{name}' rejected the value; it can fail, so write it with set_{name} and handle the Result")
                    if f.storage_delegate is not None and self.is_external(f.storage_delegate):
                        cn = self.rtype_name(f.storage_delegate)     # the setter ran; now the value goes to its resource
                        yield from self.ext_write(cn, value.vals[0])
                        value = ExtV(cn, value.tname)
                    elif f.storage_delegate is not None:
                        value = TupleV([(yield from self.storage_round(f, value.vals[0]))], value.names, value.tname)
                elif f.storage_delegate is not None and self.is_external(f.storage_delegate):
                    cn = self.rtype_name(f.storage_delegate)
                    yield from self.ext_write(cn, value)         # external state: the value goes to its resource
                    value = ExtV(cn)
                elif f.storage_delegate is not None:
                    value = yield from self.storage_round(f, value)
            return cur.replace(name, value)
        if k is EnumV:
            vals = list(cur.vals)
            vals[cur.names.index(name)] = value
            self.node_charge(cur.et, cur.et.cases[cur.case])     # an updated node is a new node (GC off)
            return EnumV(cur.et, cur.case, vals, cur.names)
        raise Abort(f"cannot set a field of {type_name(cur)}")

    def delegate_put(self, cur, name, value):
        """Run a write through a delegate field: returns the new delegate value and the `Err` the delegate's setter returned, if any."""
        raw = cur._vals[cur.names.index(name)]
        if raw.__class__ is ExtV:                     # external state: the current value is loaded, and wrapped for the setter
            dinfo = self.tuples.get(raw.dname)
            dv = TupleV([(yield from self.ext_read(raw.cname))], dinfo.names if dinfo else ["value"], raw.dname)
        else:
            dv = cur.get(name)
        ms = self.methods_of(dv, "set_value")
        if not ms:
            return TupleV([value], dv.names, dv.tname), None
        r = yield from self.apply_method(ms[0], dv, [value])
        nd = self._last_self
        if isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Err":
            return nd, r
        return nd, None

    def fire_watchers(self, at, old, new):
        """After a write through an Atom: call each `on_change` handler whose property now has a different value."""
        for tok, prop, h in list(at.watchers):
            if prop is None:                                   # a whole-value observer
                if not self.values_eq(old, new):
                    yield from self.apply(h, [old, new])
                continue
            if old.__class__ is not TupleV or new.__class__ is not TupleV:
                continue
            if self.prop_of(new, prop) is None:
                continue
            ov = self.field_get(old, prop)
            nv = self.field_get(new, prop)
            if not self.values_eq(ov, nv):
                yield from self.apply(h, [ov, nv])

    def prop_set(self, cur, pd, value):
        """`x.name = v` on a property: run its setter (or store the value), then `did_set` if the stored value changed."""
        name = pd.name
        info = self.tuples[cur.tname]
        if pd.lazy or (not pd.stored and not isinstance(pd.set, tuple)):
            raise Abort(f"the property '{name}' of {cur.tname} is read-only")
        value = self.coerce(value, pd.type, info.env)
        old = cur.get(name) if pd.stored else None
        if pd.will_set is not None and not self.values_eq(value, old):
            ms = self.methods_of(cur, "__will_set_" + name)
            yield from self.apply_method(ms[0], cur, [value])      # the value on offer; the stored one is still the old value
        if isinstance(pd.set, tuple):
            ms = self.methods_of(cur, "__set_" + name)
            r = yield from self.apply_method(ms[0], cur, [value])
            new = self._last_self
            if pd.set[3] is not None and isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Err":
                raise Abort(f"the setter of '{name}' rejected the value; it can fail, so write it with set_{name} and handle the Result")
        else:
            new = cur.replace(name, value)
        if pd.did_set is not None and new.get(name) != old:
            ms = self.methods_of(new, "__did_set_" + name)
            yield from self.apply_method(ms[0], new, [old])
        return new

    def set_index(self, coll, keys, value):
        k = coll.__class__
        key = keys[0]
        if k is ArrayV and coll.shape is not None:
            idx = self.multi_flat(coll, keys)
            if coll.pv is not None:
                return coll.set_at(idx, value)
            items = list(coll.items)
            items[idx] = value
            return ArrayV(items, coll.cap, shape=coll.shape)
        if k is DLListV:
            if not isinstance(key, int) or key < 0 or key >= len(coll):
                raise Abort(f"index {key} out of range (length {len(coll)})")
            return dl_set_at(coll, key, value)
        if k is ListV or k is ArrayV:
            if not isinstance(key, int) or key < 0 or key >= len(coll):
                raise Abort(f"index {key} out of range (length {len(coll)})")
            if (k is ArrayV or k is ListV) and coll.pv is not None:
                return coll.set_at(key, value)
            items = list(coll.items)
            items[key] = value
            return k(items, coll.cap)
        if k is DictV and coll.pv is not None:
            if not coll.has(key) and len(coll) >= coll.cap:
                raise Abort(f"Dict is full (capacity {coll.cap})")
            return coll.with_entry(key, value)
        if k is DictV:
            d = dict(coll.d)
            if key not in d and len(d) >= coll.cap:
                raise Abort(f"Dict is full (capacity {coll.cap})")
            d[key] = value
            return DictV(d, coll.cap)
        if k is TupleV:
            return coll.replace(key, value)
        raise Abort(f"cannot assign into {type_name(coll)}")

    def multi_flat(self, m, keys):
        off = 0
        for k, d in zip(keys, m.shape):
            if not 0 <= k < d:
                raise Abort(f"index {k} out of range")
            off = off * d + k
        return off


def env_scope_val(scope, name):
    return scope.vars[name]
