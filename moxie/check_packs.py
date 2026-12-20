"""Pack parameters (Spec: forwarding parameters).

A call to a function with a pack parameter (`...rest Ps`) is checked against a copy of that function made for the
types of the call's trailing arguments. The copy has no pack: `rest` is an ordinary parameter whose type is the
pack's tuple (or the list or array the call spreads), and forwarding `rest` as the last argument of a call becomes a
spread of it. Each copy is an ordinary function, so every check on a function applies to it, and the call is then
checked as an ordinary call to the copy."""
import copy
from .ast import *
from .check_base import tshow

_PRELUDE_PACKS = {}


def prelude_pack_decls():
    """The Moxie-source prelude's functions that take a pack, by name (the checker reads them like the program's own)."""
    from .values import GC
    if GC[0] not in _PRELUDE_PACKS:
        from .parser import parse_program
        from . import mxprelude as M
        prog = parse_program(M.SRC + (M.GC_SRC if GC[0] else ""), "<prelude>")
        M.unline(prog.stmts)
        _PRELUDE_PACKS[GC[0]] = {st.name: st for st in prog.stmts if st.__class__ is FnDecl and any(p.pack for p in st.params or [])}
    return _PRELUDE_PACKS[GC[0]]


PACK_LIMIT = 64          # expansions of one pack function before the chain is reported


class PacksMixin:
    def pack_index(self, fd):
        for i, p in enumerate(fd.params or []):
            if p.pack is not None:
                return i
        return None

    def pack_bind_index(self, fd):
        """The index of the parameter whose function type binds a pack with no `rest` parameter (`f (Ps*) -> R`), or None."""
        ptype = next((tp.name for tp in fd.tparams or [] if tp.pack), None)
        if ptype is None or self.pack_index(fd) is not None:
            return None
        for j, p in enumerate(fd.params or []):
            if self.pack_fn_type_mentions(p.type, ptype):
                return j
        return None

    def pack_fn_for_call(self, n, sc):
        f = n.fn
        if f.__class__ is not Name or sc.find(f.name) is not None:
            return None
        fd = self.pack_decl_named(f.name)
        if fd is None:
            return None
        return fd if self.pack_index(fd) is not None or self.pack_bind_index(fd) is not None else None

    def pack_decl_named(self, name):
        """The one FnDecl a name refers to: the program's own, or else the Moxie-source prelude's (as `swap` is)."""
        fds = self.fns.get(name)
        if fds:
            return fds[0] if len(fds) == 1 and fds[0].__class__ is FnDecl else None
        return prelude_pack_decls().get(name)

    def pack_fn_type_mentions(self, t, pname):
        """True when a written function type takes the pack `pname` (as `(...Ps) -> R` or `(T, ...Ps) -> R`)."""
        if t.__class__ is TFn:
            return any(lab == "..." and ty.__class__ is TName and list(ty.path) == [pname] for lab, ty in t.params or []) \
                or any(self.pack_fn_type_mentions(ty, pname) for _l, ty in t.params or [])
        return False

    def subst_pack_type(self, t, pname, types, line):
        """A written type with the pack `pname` in its function types replaced by the types in `types`."""
        if t is None or t.__class__ is not TFn:
            return t
        items = []
        for lab, ty in t.params or []:
            if lab == "..." and ty.__class__ is TName and list(ty.path) == [pname]:
                items += [(None, TResolved(x, line=line)) for x in types]
            else:
                items.append((lab, self.subst_pack_type(ty, pname, types, line)))
        return TFn(items, self.subst_pack_type(t.ret, pname, types, line), t.recv, t.caps, line=t.line)

    def check_pack_decl(self, fd):
        """The rules that hold for a pack function whatever its calls: the pack is only forwarded, and at most once on a path."""
        pi = self.pack_index(fd)
        pname = fd.params[pi].name
        names, sites = pack_uses_ok(fd.body, pname)
        if names != sites:
            self.err(fd.line, f"the pack `{pname}` of `{fd.name}` may only be forwarded: write it as the last argument of a call, as `f({pname})`")
        elif _forwards_on_path(fd.body, pname) > 1:
            self.err(fd.line, f"the pack `{pname}` of `{fd.name}` is forwarded more than once on one path through the function")

    def is_pack_name(self, f):
        """A call to a pack function passes its pack by splicing (see splice_pack), so it is not rewritten as a spread."""
        if f.__class__ is not Name:
            return False
        fds = self.fns.get(f.name)
        return bool(fds) and len(fds) == 1 and fds[0].__class__ is FnDecl and self.pack_index(fds[0]) is not None

    def forward_pack(self, x, pname, mode):
        """Rewrite each call that passes `pname` as its last argument: `drop` removes it (an empty pack), `spread` spreads it."""
        if isinstance(x, (list, tuple)):
            for y in x:
                self.forward_pack(y, pname, mode)
            return
        if not isinstance(x, N):
            return
        if x.__class__ is Call and x.args and not self.is_pack_name(x.fn):
            last = x.args[-1]
            if last.label is None and last.mod is None and last.expr.__class__ is Name and last.expr.name == pname:
                if mode == "drop":
                    x.args = x.args[:-1]
                elif mode == "spread":
                    last.mod = "spread"
        for f in x._fields:
            self.forward_pack(getattr(x, f, None), pname, mode)

    def literal_list_items(self, e):
        """The items of a `List(a, b, c)` written in a call, or None: its count is in the source."""
        if e.__class__ is Call and e.fn.__class__ is Name and e.fn.name == "List" and e.block is None and e.trailing is None \
                and all(a.label is None and a.mod is None for a in e.args):
            return [a.expr for a in e.args]
        return None

    def specialise_pack_call(self, n, sc, fd):
        """Rewrite the call `n` to call a copy of `fd` made for its trailing arguments. False when the call is wrong, and
        the error is reported. The copy is checked later, with the program's other top-level functions."""
        if self.pack_index(fd) is None:
            return self.specialise_bound_call(n, sc, fd)
        pi = self.pack_index(fd)
        pname = fd.params[pi].name                        # the pack parameter's name, as the body uses it: `rest`
        ptype = next(tp.name for tp in fd.tparams or [] if tp.pack)     # the pack type parameter, as a function type names it: `Ps`
        pk = (ptype, pname)
        fixed = fd.params[:pi]
        if n.trailing is not None or n.block is not None or any(a.label is not None or a.mod not in (None, "spread") for a in n.args):
            self.err(n.line, f"a call to `{fd.name}`, which takes a pack of arguments, passes its arguments in order: no labels, `ref`, `move`, or trailing block")
            return False
        if len(n.args) < len(fixed):
            return False                                  # the ordinary check reports the missing arguments
        head, trail = n.args[:len(fixed)], n.args[len(fixed):]
        if any(a.mod == "spread" for a in head):
            self.err(n.line, f"`{fd.name}` takes its pack last: a spread goes at the end of the arguments, after the fixed ones")
            return False
        line = n.line
        last = trail[-1].expr if trail and trail[-1].label is None and trail[-1].mod is None else None
        if last is not None and last.__class__ is Name and last.name == getattr(self, "pack_rest", None):
            return self.splice_pack(n, sc, fd, pi, pk, head, [a.expr for a in trail[:-1]], last)
        items = None
        if len(trail) == 1 and trail[0].mod == "spread":
            lit = self.literal_list_items(trail[0].expr)
            if lit is not None:                           # `...List(a, b)`: the count is in the source
                items = lit
            else:
                ct = self.ev(trail[0].expr, sc)[0]
                if ct.__class__ is tuple and ct[0] == "app" and ct[1] in ("List", "Array") and len(ct[2]) == 1:
                    return self.collection_pack(n, sc, fd, pi, pk, head, trail[0], ct)
                self.err(line, f"`...` in a call to `{fd.name}` needs a `List` or an `Array` for its pack, not `{tshow(ct)}`")
                return False
        if items is None:
            if any(a.mod == "spread" for a in trail):
                self.err(line, f"`{fd.name}` takes its pack from its trailing arguments: a spread can be the only trailing argument")
                return False
            items = [a.expr for a in trail]
        return self.tuple_pack(n, sc, fd, pi, pk, head, items)

    def specialise_bound_call(self, n, sc, fd):
        """A call to a function whose pack is bound by a function argument and has no `rest` parameter: the copy is
        made for the parameter types of that argument. False when the call can't be bound; the ordinary check reports it."""
        j = self.pack_bind_index(fd)
        ptype = next(tp.name for tp in fd.tparams or [] if tp.pack)
        if any(a.label is not None or a.mod is not None for a in n.args) or len(n.args) <= j:
            return False
        ft = self.ev(n.args[j].expr, sc)[0]
        if ft.__class__ is not tuple or ft[0] != "fn":
            return False
        types = [] if tuple(ft[1]) == ("Unit",) else list(ft[1])
        line = n.line
        key = (fd.name, "bound", repr(types))
        name = self.pack_specs.get(key)
        if name is None:
            count = self.pack_counts.get(fd.name, 0) + 1
            if count > PACK_LIMIT:
                self.err(line, f"`{fd.name}` is expanded more than {PACK_LIMIT} times: a call that makes its pack longer each time it calls itself never stops")
                return False
            self.pack_counts[fd.name] = count
            name = f"{fd.name}~{len(self.pack_specs) + 1}"
            self.pack_specs[key] = name
            spec = copy.deepcopy(fd)
            spec.name = name
            spec.tparams = [tp for tp in spec.tparams or [] if not tp.pack]
            for p in spec.params:
                p.type = self.subst_pack_type(p.type, ptype, types, line)
            spec.ret = self.subst_pack_type(spec.ret, ptype, types, line)
            self.expand_inner_packs(spec.body, ptype, types, line)
            self.fns[name] = [spec]
            self.globals.add(name)
            at = next((i for i, st in enumerate(self.prog_stmts) if st is fd), -1)
            self.prog_stmts.insert(at + 1, spec)
            self.ev(spec, self.top_scope)
        n.fn = Name(name, line=line)
        return True

    def expand_inner_packs(self, body, ptype, types, line):
        """In a copy made for `types`, an anonymous fn whose pack parameter has the pack type gets one parameter per type,
        and a call inside it that forwards that pack as its last argument passes those parameters in order."""
        found = []
        _walk_nodes(body, lambda x: found.append(x) if x.__class__ is Lambda and any(
            p.pack is not None and p.type.__class__ is TName and list(p.type.path) == [ptype] for p in x.params or []) else None)
        for lam in found:
            i = next(k for k, p in enumerate(lam.params) if p.pack is not None and p.type.__class__ is TName and list(p.type.path) == [ptype])
            pname = lam.params[i].name
            names = [f"{pname}_{k}" for k in range(len(types))]
            lam.params = lam.params[:i] + [Param(None, nm, TResolved(t, line=line), None, None, False, None, None, None, None, line=line)
                                          for nm, t in zip(names, types)] + lam.params[i + 1:]
            _expand_forwards(lam.body, pname, names, line)

    def splice_pack(self, n, sc, fd, pi, pk, head, lead, last):
        """A call inside a copy that ends with the copy's own pack (`grow(f, 1, rest)`): the new pack is the leading
        arguments followed by the values of `rest`, which are spread in."""
        line = n.line
        rt = self.ev(last, sc)[0]
        lead_types = [self.ev(e, sc)[0] for e in lead]
        if any(t is None for t in lead_types) or rt is None:
            return False
        if rt == "Unit":
            types, parts = lead_types, [(None, e, False) for e in lead]
        elif rt.__class__ is tuple and rt[0] == "tup":
            types, parts = lead_types + list(rt[1]), [(None, e, False) for e in lead] + [(None, last, True)]
        else:
            types, parts = lead_types + [rt], [(None, e, False) for e in lead] + [(None, last, False)]
        if not parts:
            return self.tuple_pack(n, sc, fd, pi, pk, head, [])
        if len(parts) == 1 and not parts[0][2]:
            return self.tuple_pack(n, sc, fd, pi, pk, head, [parts[0][1]])
        tt = ("tup", tuple(types), (None,) * len(types))
        return self.install_pack(n, fd, pi, pk, head, [Arg(None, TupleE(parts, line=line), None, line=line)],
                                 TResolved(tt, line=line), types, "spread", line, sc)

    def tuple_pack(self, n, sc, fd, pi, pk, head, items):
        """The pack is the types of `items`: one argument, or a tuple of them."""
        line = n.line
        types = [self.ev(e, sc)[0] for e in items]
        if any(t is None for t in types):
            return False
        if not items:
            rest, arg, mode = TUnit(line=line), UnitLit(line=line), "drop"
        elif len(items) == 1:
            rest, arg, mode = TResolved(types[0], line=line), items[0], "plain"
        else:
            rest = TResolved(self.ev(TupleE([(None, e, False) for e in items], line=line), sc)[0], line=line)
            arg, mode = TupleE([(None, e, False) for e in items], line=line), "spread"
        return self.install_pack(n, fd, pi, pk, head, [Arg(None, arg, None, line=line)], rest, types, mode, line, sc)

    def collection_pack(self, n, sc, fd, pi, pk, head, trail, ct):
        """A `List` or `Array` spread as the pack: an `Array` has its size in its type; a `List` takes the count of the
        function type that the pack appears in, and its count is checked when the call runs."""
        line = n.line
        elem = ct[2][0]
        if ct[1] == "Array" and len(ct) > 3 and ct[3] is not None and isinstance(ct[3], int):
            types = [elem] * ct[3]
        else:
            fn_idx = next((j for j, p in enumerate(fd.params[:pi]) if self.pack_fn_type_mentions(p.type, pk[0])), None)
            if fn_idx is None:
                self.err(line, f"`{fd.name}` cannot tell how many arguments a `{tshow(ct)}` gives: spread a list written in the call, or an `Array` of known size")
                return False
            ft = self.ev(head[fn_idx].expr, sc)[0]
            if ft.__class__ is not tuple or ft[0] != "fn":
                return False
            count = 0 if tuple(ft[1]) == ("Unit",) else len(ft[1])
            types = [elem] * count
        return self.install_pack(n, fd, pi, pk, head, [Arg(None, trail.expr, None, line=line)], TResolved(ct, line=line),
                                 types, "spread", line, sc)

    def install_pack(self, n, fd, pi, pk, head, tail_args, rest, types, mode, line, sc=None):
        ptype, pname = pk
        for j, p in enumerate(fd.params[:pi]):            # a function the pack is passed to must take exactly the pack
            if not self.pack_fn_type_mentions(p.type, ptype):
                continue
            ft = self.ev(head[j].expr, sc or self.top_scope)[0]
            if ft.__class__ is tuple and ft[0] == "fn":
                want = 0 if tuple(ft[1]) == ("Unit",) else len(ft[1])
                fixed_in = sum(1 for lab, _t in p.type.params or [] if lab != "...")     # the parameters before the pack
                if want - fixed_in != len(types):
                    after = f" after its other parameters" if fixed_in else ""
                    self.err(line, f"`{fd.name}` binds {len(types)} pack argument{'s' if len(types) != 1 else ''}, but `{tshow(ft)}` takes {want - fixed_in}{after}")
                    return False
        key = (fd.name, tshow(rest.ty) if rest.__class__ is TResolved else "()", mode)
        name = self.pack_specs.get(key)
        if name is None:
            count = self.pack_counts.get(fd.name, 0) + 1
            if count > PACK_LIMIT:
                self.err(line, f"`{fd.name}` is expanded more than {PACK_LIMIT} times: a call that makes its pack longer each time it calls itself never stops")
                return False
            self.pack_counts[fd.name] = count
            name = f"{fd.name}~{len(self.pack_specs) + 1}"
            self.pack_specs[key] = name
            spec = copy.deepcopy(fd)
            spec.name = name
            spec.tparams = [tp for tp in spec.tparams or [] if not tp.pack]
            for i, p in enumerate(spec.params):
                if i == pi:
                    p.type, p.pack = rest, None
                else:
                    p.type = self.subst_pack_type(p.type, ptype, types, line)
            spec.ret = self.subst_pack_type(spec.ret, ptype, types, line)
            self.expand_inner_packs(spec.body, ptype, types, line)
            self.forward_pack(spec.body, pname, mode)
            self.fns[name] = [spec]
            self.globals.add(name)
            at = next((i for i, st in enumerate(self.prog_stmts) if st is fd), -1)
            self.prog_stmts.insert(at + 1, spec)              # declared right after the function it copies (a prelude's, first)
            saved, self.pack_rest = getattr(self, "pack_rest", None), pname
            try:
                self.ev(spec, self.top_scope)                 # checked now, so a call that follows it can use its type
            finally:
                self.pack_rest = saved
        n.fn = Name(name, line=line)
        n.args = list(head) + tail_args
        return True


def _expand_forwards(x, pname, names, line):
    """Replace the forwarding of the pack `pname` (its last argument) by the parameters `names`, in order."""
    if isinstance(x, (list, tuple)):
        for y in x:
            _expand_forwards(y, pname, names, line)
        return
    if not isinstance(x, N):
        return
    if x.__class__ is Call and x.args and x.args[-1].label is None and x.args[-1].mod is None \
            and x.args[-1].expr.__class__ is Name and x.args[-1].expr.name == pname:
        x.args = x.args[:-1] + [Arg(None, Name(nm, line=line), None, line=line) for nm in names]
    for f in x._fields:
        _expand_forwards(getattr(x, f, None), pname, names, line)


def _is_site(x, pname):
    """A call that forwards the pack `pname` as its last argument."""
    return x.__class__ is Call and bool(x.args) and x.args[-1].label is None and x.args[-1].mod is None \
        and x.args[-1].expr.__class__ is Name and x.args[-1].expr.name == pname


def _walk_nodes(x, f):
    if isinstance(x, (list, tuple)):
        for y in x:
            _walk_nodes(y, f)
        return
    if isinstance(x, N):
        f(x)
        for name in x._fields:
            _walk_nodes(getattr(x, name, None), f)


def _forwards_on_path(x, pname):
    """The most forwardings of the pack that any one run of `x` can make: branches of an `if` or `when` take their largest."""
    if isinstance(x, (list, tuple)):
        return sum(_forwards_on_path(y, pname) for y in x)
    if not isinstance(x, N):
        return 0
    if x.__class__ is IfE:
        conds = sum(_forwards_on_path(c, pname) for c, _b in x.branches or [])
        bodies = [_forwards_on_path(b, pname) for _c, b in x.branches or []] + [_forwards_on_path(x.else_, pname)]
        return conds + max(bodies)
    if x.__class__ is WhenE:
        return _forwards_on_path(x.scrut, pname) + max([_forwards_on_path(a, pname) for a in x.arms or []] + [0])
    own = 1 if _is_site(x, pname) else 0
    return own + sum(_forwards_on_path(getattr(x, name, None), pname) for name in x._fields)


def pack_uses_ok(body, pname):
    """(names used, forwarding sites): the pack may appear only where it is forwarded."""
    names, sites = [0], [0]

    def visit(x):
        if x.__class__ is Name and x.name == pname:
            names[0] += 1
        if _is_site(x, pname):
            sites[0] += 1
    _walk_nodes(body, visit)
    return names[0], sites[0]
