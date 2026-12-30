"""Sigs checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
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
    BUILTIN_HEADS,
    head_iface_rule,
    BUILTIN_IMPLS,
    SCALAR_NAMES,
    PRELUDE_VALUE_NAMES,
    PRELUDE_VALUE_IMPLS,
    VALUE_IFACES,
    DERIV_IFACE,
    NOCONST,
    const_eval,
    extra_bad,
    names_of,
    show_const,
    tshow,
    tys,
)


def _Checker():
    """The Checker class, looked up when a method runs: check.py imports this module, so it can't be imported at the top."""
    from .check import Checker
    return Checker


class SigsMixin:

    def load_sigs(self):
        """name -> [(type-parameter names, parameter types, result type)] from sigs.SRC, read once for all checkers."""
        from .values import GC
        if _Checker()._sigs.get(GC[0]) is None:
            from .parser import parse_program
            from . import sigs as S
            from .prelude import REG
            tmp, out, var = _Checker()(()), {}, {}
            tmp.sig_mode = True
            tmp.collect_prelude_types()
            for st in parse_program(S.SRC + (S.SRC_GC if GC[0] else S.SRC_MOXIE), "<sigs>").stmts:
                for fd in (st.clauses if st.__class__ is FnGroup else [st]):
                    keep = {tp.name for tp in fd.tparams or []}
                    out.setdefault(fd.name, []).append(
                        (keep, [tmp.ty_of_type(p.type, 0, keep) for p in fd.params], tmp.ty_of_type(fd.ret, 0, keep),
                         REG[fd.name][1] if fd.name in REG else "first"))
                    var.setdefault(fd.name, []).append(bool(fd.params) and bool(fd.params[-1].variadic))
            _Checker()._sigs[GC[0]] = out
            _Checker()._varsigs[GC[0]] = var
        return _Checker()._sigs[GC[0]]

    def variadic_sig(self, name):
        """True when a builtin's signature has a clause whose last parameter is variadic (`args ...A`)."""
        from .values import GC
        self.load_sigs()
        return any(_Checker()._varsigs[GC[0]].get(name, []))

    def expand_variadic(self, sg, k):
        """A variadic clause with `k` trailing arguments as a fixed clause: each extra argument gets its own type
        parameter, and the function parameter takes them in order, so mixed types are checked per argument."""
        keep, params, ret, pos = sg
        fixed, elem = params[:-1], params[-1]
        fn_t = fixed[1]
        names = [f"{elem[1]}~{j}" for j in range(k)] if elem.__class__ is tuple and elem[0] == "param" else []
        new_fn = ("fn", (fn_t[1][0],) + tuple(("param", nm) for nm in names), fn_t[2]) + tuple(fn_t[3:])
        return (set(keep) | set(names), [fixed[0], new_fn] + [("param", nm) for nm in names], ret, pos)


    # Named options of builtins: name -> {option: type}.  A call with only these labels is checked against the signature.

    def split_options(self, n, fn, args, sc, extra, asc):
        """For `run_command("ls", stdin: "x")`: the positional arguments, and the evaluated option values after checking each
        label is one the function takes and its value fits.  Calls with any other labels are returned unchanged."""
        opts = self.OPTIONS.get(fn.name) if fn.__class__ is Name else None
        labeled = [a for a in args if getattr(a, "label", None)]
        if fn.__class__ is Name and fn.name in ("par_map", "par_traverse", "par_map_all") and extra in (0, 1) and sc.find(fn.name) is None \
                and fn.name not in self.fns and fn.name not in self.tuples and all(hasattr(a, "expr") for a in args):
            lim = next((a for a in labeled if a.label == "limit"), None)
            v = self.const_int(lim.expr) if lim is not None else None
            if v is None and lim is not None and lim.expr.__class__ is Name:
                c = self.consts.get(lim.expr.name)
                v = c if isinstance(c, int) and not isinstance(c, bool) else None
            if lim is None or v is None or v < 1:
                self.err(n.line, f"`{fn.name}` needs `limit:` with a constant number of 1 or more (the fibers are counted before the program runs)")
        if fn.__class__ is Name and fn.name == "map_all" and not extra and sc.find(fn.name) is None \
                and fn.name not in self.fns and fn.name not in self.tuples and args and all(hasattr(a, "expr") for a in args) \
                and args[0].expr.__class__ is Lambda:
            want, have = len(args) - 1, len(args[0].expr.params or [])
            if want >= 2 and have != want:
                self.err(n.line, f"`map_all` combines {want} results, so its function takes {want} parameters, but this one takes {have}")
        if opts is None or not labeled or extra or sc.find(fn.name) is not None or fn.name in self.fns or fn.name in self.tuples \
                or any(k[1] == fn.name for k in self.methods) or any(getattr(a, "mod", None) for a in args) \
                or not all(hasattr(a, "expr") for a in args):
            return args, []
        ats = []
        for a in labeled:
            if a.label not in opts:
                self.err(n.line, f"`{fn.name}` has no option `{a.label}`; it takes " + ", ".join(f"`{k}`" for k in opts))
                return args, []
            r = self.ev(a.expr, asc)
            ats.append(r)
            want, got = opts[a.label], self.base(r[0])
            if want is not None and got is not None and not self.has_unsettled(got) and not tys.compatible(want, got):
                self.err(n.line, f"option `{a.label}` of `{fn.name}` expects `{tshow(want)}`, found `{tshow(got)}`")
        return [a for a in args if not getattr(a, "label", None)], ats

    def mode_unlabeled(self, name, args):
        """The arguments of a call with the overflow mode of an integer operation (`int_add(a, b, overflow: Overflow.Wrap)`) with that
        label dropped: the mode is the third parameter, so a label on the last argument names it and changes nothing else."""
        if name in ("int_add", "int_sub", "int_mul") and args and getattr(args[-1], "label", None) == "overflow" \
                and not any(getattr(a, "label", None) for a in args[:-1]):
            last = copy.copy(args[-1])
            last.label = None
            return args[:-1] + [last]
        return args

    def sig_overloads(self, fn, args, sc, extra, ufcs=False):
        """The prelude signatures for a call of a builtin by its plain name (or as a method of a receiver of known type), or None."""
        if not ufcs and (fn.__class__ is not Name or sc.find(fn.name) is not None):
            return None
        if extra > 1:
            return None
        name = fn.name
        if name in self.overloads or name in self.fns or name in self.tuples or name in self.aliases or name in self.cases \
                or any(k[1] == name for k in self.methods) or extra_bad(self.mode_unlabeled(name, args)):
            return None
        sigs = self.load_sigs().get(name)
        if sigs is None:
            return None
        pos = sigs[0][3]
        from .values import GC
        vflags = _Checker()._varsigs[GC[0]].get(name, [])
        out = []
        for i, sg in enumerate(sigs):
            if i < len(vflags) and vflags[i]:
                k = len(args) + extra - (len(sg[1]) - 1)      # the trailing arguments the variadic clause takes
                if k >= 0:
                    out.append(self.expand_variadic(sg, k))
            elif len(sg[1]) == len(args) + extra:
                out.append(sg)
        return out, pos

    def has_unsettled(self, t):
        """True when a type holds an unknown part or a type parameter, so a failed match proves nothing."""
        if t is None:
            return True
        if t.__class__ is not tuple:
            return False
        if t[0] == "named" and t[1] in self.RES_NAMED and t[1] not in self.tuples and t[1] not in self.enums:
            return False                      # a resource type is exactly itself
        if t[0] == "named" and ((t[1] in self.tuples and not self.tuples[t[1]].tparams and t[1] not in self.enums)
                                or (t[1] in self.enums and not self.enums[t[1]].tparams and t[1] not in self.tuples)) \
                and t[1] not in self.aliases:
            return False                      # so is a declared plain tuple or enum
        if t[0] in ("param", "rigid", "appv", "ctor", "named", "overloads"):
            return True
        if t[0] == "app":
            return any(self.has_unsettled(a) for a in t[2])
        if t[0] == "fn":
            return any(self.has_unsettled(a) for a in t[1]) or self.has_unsettled(t[2])
        if t[0] == "tup":
            return any(self.has_unsettled(a) for a in t[1])
        return False

    def sig_fit(self, sg, full, strict=False):
        """The type-parameter bindings if the argument types `full` (None for unknown) fit the signature `sg`, else None."""
        if len(full) > len(sg[1]):
            return None                          # more arguments than the function has parameters
        binds = {}
        for pt, t in zip(sg[1], full):
            if not tys.match(pt, self.base(t) if t is not None else None, binds, strict):
                return None
        return binds

    def sig_pick(self, over, full):
        """The one overload that fits; when several fit by number conversion, the one that fits exactly (`abs(3)` is the Int one)."""
        cands = [sg for sg in over if self.sig_fit(sg, full) is not None]
        if len(cands) > 1 and all(t is not None for t in full):
            exact = [sg for sg in cands if self.sig_fit(sg, full, True) is not None]
            if len(exact) == 1:
                return exact
        return cands

    def note_elem(self, n, ts):
        """Record the element type of a `sum`/`product` call, so an empty stream can give that type's own zero or one."""
        from .values import SUM_ELEM
        t = self.base(ts[0]) if ts and ts[0] is not None else None
        if t.__class__ is tuple and t[0] == "app" and len(t[2]) == 1:
            t = self.base(t[2][0])
            if t in ("Bool", "Char", "Unit") and getattr(n.fn, "name", None) in ("sum", "product"):
                self.err(n.line, f"`{n.fn.name}` needs numbers (or values with `+`), found a stream of `{tshow(t)}`")
                return
            if t.__class__ is str:
                SUM_ELEM[id(n)] = t
            elif t.__class__ is tuple and t[0] == "named" and (t[1] in self.tuples or t[1] in self.enums):
                SUM_ELEM[id(n)] = t[1]

    def sig_hint(self, n):
        """Extra advice for a mistake people make often."""
        if getattr(n.fn, "name", None) in ("print", "println", "eprint", "eprintln") and len(n.args or []) == 2:
            return "; with two arguments the first is the stream to write to (`stdout`, a file, a socket), and to print several values build one string, as in `println(\"$a $b\")`"
        return ""

    def sig_args(self, n, over, pos, args, asc, sc, extra):
        """Evaluate the arguments of a call of an overloaded builtin: the ones that are not lambdas first, so the lambdas
        can be given parameter types; returns the types in argument order and the call's result type (or None)."""
        piped, self.pipe_ty = self.pipe_ty, None
        ats = [None] * len(args)
        for i, a in enumerate(args):
            if a.expr.__class__ is not Lambda:
                ats[i] = self.ev(a.expr, asc) if getattr(a, "mod", None) != "move" or a.expr.__class__ is not Name \
                    else self._move_name(a, a.expr, asc)
                if ats[i] and ats[i][0].__class__ is tuple and (ats[i][0][0] == "overloads" or (ats[i][0][0] == "fn" and tys.params_in(ats[i][0]))):
                    ats[i] = (None, None)             # a generic or overloaded function used as a value: left to its own check

        def full(lams):
            ts = [(r[0] if r else None) for r in ats]
            if extra:
                ts = ts + [piped] if pos == "last" else [piped] + ts
            return ts
        cands = self.sig_pick(over, full(None))
        if getattr(n.fn, "name", None) in ("sum", "product") and n.fn.__class__ in (Name, Field):
            self.note_elem(n, full(None))
        lam_at = [i for i, a in enumerate(args) if a.expr.__class__ is Lambda]
        for i in lam_at:
            expect = None
            if len(cands) == 1:
                sg = cands[0]
                slot = i + (1 if extra and pos == "first" else 0)
                pt = sg[1][slot]
                if pt is not None and pt[0] == "fn":
                    binds = self.sig_fit(sg, full(None)) or {}
                    expect = tys.subst(pt, binds)
            if expect is None and len(cands) > 1:
                slot = i + (1 if extra and pos == "first" else 0)
                fts = [sg[1][slot] for sg in cands if slot < len(sg[1])]
                binds0 = self.sig_fit(cands[0], full(None)) or {}
                fts = [tys.subst(f, binds0) if f is not None else f for f in fts]
                if fts and all(f is not None and f[0] == "fn" and self.arity_known(f) for f in fts) and len({len(f[1]) for f in fts}) == 1 \
                        and args[i].expr.params and self.arity_clash(fts[0], len(args[i].expr.params)):
                    self.err(n.line, f"this function takes {len(args[i].expr.params)} parameter{'s' if len(args[i].expr.params) != 1 else ''}, "
                             f"but it is used where one with {len(fts[0][1])} is expected")
            self.lam_expect = expect
            ats[i] = self.ev(args[i].expr, asc)
            self.lam_expect = None
        cands = self.sig_pick(over, full(None))
        if len(cands) > 1 and all(not tys.params_in(sg[2]) for sg in cands) and len({sg[2] for sg in cands}) == 1:
            return ats, cands[0][2]               # every overload that fits gives the same type (`contains` is a Bool)
        if not cands and over:
            ft = full(None)
            if len(over) == 1:
                for pt, t in zip(over[0][1], ft):          # a function of another arity bound to a name, passed where one of another arity is expected
                    if t is not None and t.__class__ is tuple and t[0] == "fn" and pt.__class__ is tuple and pt[0] == "fn" \
                            and tys.arity_clash(pt, t):
                        self.err(n.line, f"mismatched types: expected `{tshow(pt)}`, found `{tshow(t)}`: a function of another number of parameters does not fit")
                        return ats, None
            if getattr(n.fn, "name", None) == "len" and any(t is not None and (t[0] == "tup" or t[0] == "named" and t[1] in self.tuples)
                                                           for t in ft if t.__class__ is tuple):
                return ats, "Int"                 # `len` of a tuple counts its fields
            if getattr(n.fn, "name", None) == "map" and any(
                    t[0] in ("named", "app") and t[1] not in ("List", "Array", "Set", "Dict", "Ring", "Stream", "Result", "Option", "Range", "Atom")
                    and (((t[1], "fmap") in self.methods or (t[1], "map") in self.methods) if (t[1] in self.tuples or t[1] in self.enums) and "." not in t[1] else True)
                    for t in ft if t.__class__ is tuple):
                return ats, None                  # `map` on a type with its own `Functor` impl goes through its `fmap`
            known = [t if t is not None and t[0] != "fn" and not self.has_unsettled(t) else None for t in ft]
            alone0 = lambda sg: all(tys.match(pt, self.base(t), {}) for pt, t in zip(sg[1], known) if t is not None)
            if any(t is not None for t in known) and not any(self.sig_fit(sg, known) is not None for sg in over) \
                    and not any(alone0(sg) for sg in over):
                shown = [("a function" if (t is not None and t[0] == "fn") else tshow(t)) for t in ft]
                self.err(n.line, f"`{getattr(n.fn, 'name', '?')}` can't take ({', '.join(shown)}); it takes "
                         + " or ".join("(" + ", ".join(tshow(p) for p in sg[1]) + ")" for sg in over[:3]) + self.sig_hint(n))
                return ats, None
            alone = lambda sg: all(tys.match(pt, self.base(t), {}) for pt, t in zip(sg[1], known) if t is not None)
            if any(t is not None for t in known) and not any(self.sig_fit(sg, known) is not None for sg in over) \
                    and any(alone(sg) for sg in over):         # each argument fits its own parameter; only the shared type parameter clashes
                ft = [t for t in known if t is not None]          # the settled arguments alone already clash (a repeated type parameter)
                self.err(n.line, f"`{getattr(n.fn, 'name', '?')}` can't take these arguments: they do not agree on one type for a repeated type parameter "
                         f"({', '.join(tshow(t) for t in ft)}); it takes " + " or ".join("(" + ", ".join(tshow(p) for p in sg[1]) + ")" for sg in over[:1]))
                return ats, None
            if all(t is not None and not self.has_unsettled(t) for t in ft) or (len(over) == 1 and any(
                    t is not None and not self.has_unsettled(t) and pt is not None and t[0] != "fn" and (pt.__class__ is not tuple or pt[0] != "fn")
                    and not tys.match(pt, self.base(t), {}) for pt, t in zip(over[0][1], ft))):
                self.err(n.line, f"`{getattr(n.fn, 'name', '?')}` can't take ({', '.join(tshow(t) for t in ft)}); it takes "
                         + " or ".join("(" + ", ".join(tshow(p) for p in sg[1]) + ")" for sg in over[:3]) + self.sig_hint(n))
            return ats, None
        if len(cands) != 1:
            return ats, None
        sg = cands[0]
        binds = {}
        for pt, t in zip(sg[1], full(None)):
            if t is not None:
                tys.unify(pt, self.base(t), binds)
        ret = tys.subst(sg[2], binds)
        return ats, ret

    def arg_plan(self, fn, args, sc, extra, trailing=None, line=None):
        """The parameter types of a call to one known declared function, as (types, type-parameter names), or None."""
        if extra > 1 or fn.__class__ is not Name or sc.find(fn.name) is not None:
            return None
        fds = self.fns.get(fn.name)
        if not fds or len(fds) != 1:
            return None
        fd = fds[0]
        if fd.alias is not None or id(fd) in self.foreign_ids or any(p.variadic or p.mod for p in fd.params or []):
            return None
        if any(getattr(a, "label", None) or getattr(a, "mod", None) for a in args):
            return None
        keep = {tp.name for tp in fd.tparams or []}
        if extra:
            return self.pipe_plan(fd, args, trailing, line)
        return [self.ty_of_type(p.type, 0, keep) for p in fd.params or []], keep

    def pipe_plan(self, fd, args, trailing, line):
        """`x |> f(a)` for a plain declared function: the parameter each explicit argument fills once the piped value has taken
        its slot (the runtime's rule: the first parameter, or the last when only the last takes the value's type).
        Returns (types aligned with the explicit arguments, no type parameters, those parameters)."""
        lt = self.pipe_ty
        ps = list(fd.params or [])
        if len(ps) == 1 and not fd.tparams and lt is not None and not self.has_unsettled(lt) and ps[0].type is not None \
                and not args and not trailing:
            pt = self.ty_of_type(ps[0].type)
            if pt is not None and not self.has_unsettled(pt):
                self.compat(pt, self.base(lt), None, line)             # `5 |> f()` where `f` takes a String
            return None
        if fd.tparams and len(ps) == 1 and not args and not trailing and lt is not None and ps[0].type is not None \
                and not self.has_unsettled(lt):
            pt = self.ty_of_type(ps[0].type, 0, {tp.name for tp in fd.tparams})        # `"abc" |> mean()`: the one parameter takes the value
            if pt is not None and not tys.match(pt, self.base(lt), {}):
                self.err(line, f"mismatched types: expected `{tshow(pt)}`, found `{tshow(lt)}`")
            return None
        if fd.tparams or lt is None or self.has_unsettled(lt) or len(ps) < 2 or any(p.type is None for p in ps):
            return None
        if len(ps) != len(args) + (1 if trailing else 0) + 1 or any(a.expr.__class__ in (PH, Slot) for a in args if hasattr(a, "expr")):
            return None
        tys_ = [self.ty_of_type(p.type) for p in ps]
        if any(t is None or self.has_unsettled(t) for t in tys_):
            return None
        lt = self.base(lt)
        m_first = tys.match(tys_[0], lt, {})
        m_last = tys.match(tys_[-1], lt, {})
        if m_first and m_last and len(ps) >= 2:
            self.err(line, f"`{fd.name}` is ambiguous here: the piped value fits both the first and the last parameter. "
                     f"Write `&` where it goes, as in `{fd.name}(&, ...)` or `{fd.name}(..., &)`")
            return None
        if not m_first and m_last:
            rest, slot = ps[:-1], len(ps) - 1
        else:
            rest, slot = ps[1:], 0
        if not m_first and not m_last:
            self.compat(tys_[0], lt, None, line)            # no placement fits: the piped value is a type mismatch
            return None
        return [tys_[i] for i in range(len(ps)) if i != slot], set(), rest

    # Builtins whose result type does not depend on what they are given.  A builtin that works on several kinds of value
    # (`upper` on a String or a Char, `floor` giving an Int or a Double) is left out: the checker has no overloads yet.

    def warn_list_spread(self, fd, n, args, ats):
        """GC-free moxie: spreading a `List` into a variadic checks the count at run time, so say how to check it at compile time."""
        from .values import GC
        for a, (t, _c) in zip(args, ats):
            if getattr(a, "mod", None) == "spread" and t is not None:
                st = self.base(t)
                if st.__class__ is str and st != "Unit":          # a scalar (`Int`, `String`, ...) has no items to spread
                    self.err(getattr(a, "line", 0) or n.line, f"`...{tshow(st)}`: a spread takes a `List`, an `Array` or a tuple of arguments, "
                                                              f"but this is a `{tshow(st)}`, which has no items to pass")
        if GC[0] or not any(p.variadic for p in fd.params or []):
            return
        for a, (t, _c) in zip(args, ats):
            bt = self.base(t) if t is not None else None
            if getattr(a, "mod", None) == "spread" and bt.__class__ is tuple and bt[0] == "app" and bt[1] == "List":
                self.warn_unverified(n.line, f"spreading a `List` into `{fd.name}` checks the count at run time; spread an `Array` of known size to check this at compile time instead of runtime")

    def call_known(self, n, name, args, ats, extra, sc=None):
        if name in self.overloads and sc is not None and not extra and getattr(n, "dispatch", None) is None:
            r = self.union_dispatch(n, name, args, ats, sc)
            if r is not None:
                return r
        if name in self.overloads:
            if id(n) in self.picked:
                fd = self.picked.pop(id(n))
            else:
                fd = self.pick_overload(name, n, args, ats, piped=self.piped_ty_of.get(id(n)) if extra else None)
            if fd is None:
                return None, None
            if n.fn.__class__ is Name:
                n.fn.name = fd.name                # the call now names the chosen overload, which the interpreter runs
            name = fd.name
        if name in self.BUILTIN_RET and name not in self.fns and name not in self.tuples and name not in self.aliases \
                and name not in self.cases and not extra_bad(args) and not any(k[1] == name for k in self.methods):
            return self.BUILTIN_RET[name], None
        if name in ("Ok", "Err") and not extra and len(args) == 1 and name not in self.fns and name not in self.tuples \
                and name not in self.cases and not extra_bad(args):
            t = self.base(ats[0][0])
            return ("app", "Result", (t, None) if name == "Ok" else (None, t)), None
        if name in ("List", "Array", "Set") and not extra and name not in self.fns and name not in self.tuples \
                and name not in self.aliases and args and n.trailing is None:
            r = self.collection_ctor(name, args, ats, n)
            return (tys.dl_tag(r) if getattr(n.fn, "dl", False) else r), None
        if name == "Dict" and not extra and name not in self.fns and name not in self.tuples and name not in self.aliases \
                and args and n.trailing is None:
            return self.dict_ctor(args, ats, n), None
        if name == "Atom" and not extra and (len(args) == 1 or len(args) == 2 and getattr(args[1], "label", None) == "valid") and n.trailing is None and name not in self.fns and name not in self.tuples \
                and name not in self.aliases and not extra_bad(args[:1]) and ats[0][0] is not None:
            self.check_atom_valid(args, ats, n)
            return ("app", "Atom", (self.base(ats[0][0]),)), None        # `Atom(Meter())` holds a Meter
        if name == "secret" and name not in self.fns:
            return ("secret",), None
        if name in self.tuples:
            td = self.tuples[name]
            if not td.tparams:
                self.check_tuple_args(td, args, ats, n.line)
            elif not any(tp.holes for tp in td.tparams):
                return self.generic_tuple(td, n, args, ats), None
            return ("named", name), None
        if name == "compose" and name not in self.fns and not extra and n.trailing is None and len(args) > 1 \
                and all(hasattr(a, "expr") and not getattr(a, "label", None) and not getattr(a, "mod", None) for a in args):
            # the prelude's compose[A](fs ...(A) -> A) (A) -> A: every function in the chain takes and returns the same type
            fts = [t for t, _c in ats if t.__class__ is tuple and t and t[0] == "fn" and self.arity_known(t) and not self.has_unsettled(t)]
            if len(fts) == len(ats) and len({(tuple(tshow(x) for x in t[1]), tshow(t[2])) for t in fts}) > 1:
                self.err(n.line, "`compose` takes functions of one type, but these have different types: "
                         + ", ".join(tshow(t) for t in fts) + " (a chain of functions must each take and return the same type)")
            return None, None
        if name in self.fns and len(self.fns[name]) == 1:
            fd = self.fns[name][0]
            self.warn_list_spread(fd, n, args, ats)
            self.tag_union_args(fd, args, ats)
            self.check_iface_params(fd, n, args, ats)
            if fd.tparams or fd.alias is not None:
                if fd.tparams:
                    self.check_named_tparams(fd, n)
                    self.check_bounds(fd, n, args, ats)
                    self.check_resource_copy(fd, n, args, ats)
                    self.check_unbound_tparams(fd, n)
                    return self.generic_call(fd, n, args, ats, extra), None
                return None, None
            r = self.check_call(fd, n, args, ats, extra)
            if fd.contracts and not extra and n.trailing is None:
                self.check_const_requires(fd, n, args)
            if not extra and n.trailing is None:
                self.check_list_literal_elems(fd, n, args)
            return r
        return None, None

    def check_alias_targ_consts(self, fd, n, args):
        """`f[Pos](-1)` with `fn f[T](x T)` and `type Pos = Int where self > 0`: a constant argument that can never meet the refined
        alias named as the type argument is a compile error, as a constant that can never meet a parameter declared with it is."""
        groups = getattr(n.fn, "groups", None)
        if not groups or n.trailing is not None or not groups[0]:
            return
        flat = groups[0]
        tps = [t.name for t in fd.tparams or [] if getattr(t, "name", None)]
        for p, a in zip([q for q in fd.params or [] if q.name != "self"], args):
            if p.variadic or p.type.__class__ is not TName or len(p.type.path) != 1 or p.type.path[0] not in tps or getattr(a, "label", None):
                continue
            idx = tps.index(p.type.path[0])
            if idx >= len(flat) or flat[idx].__class__ is not TName or len(flat[idx].path) != 1 or flat[idx].groups:
                continue
            aname = flat[idx].path[0]
            ad = self.aliases.get(aname)
            if ad is None or getattr(ad, "where", None) is None or not hasattr(a, "expr"):
                continue
            v = const_eval(a.expr, {})
            if v is NOCONST:
                continue
            if const_eval(ad.where, {"self": v}) is False:
                self.err(n.line, f"`{fd.name}` takes `{aname}` for `{p.name}`, which needs `{ad.wtext}`, but the value given can never satisfy it")

    def check_list_literal_elems(self, fd, n, args):
        """`f(List(1, -2))` where a parameter is `List[Pos]` and `type Pos = Int where self > 0`: a constant element that can never
        meet the alias is a compile error, as a constant argument is."""
        params = [q for q in fd.params or [] if q.name != "self"]
        for p, a in zip(params, args):
            if p.variadic or getattr(a, "label", None) or getattr(a, "mod", None) or not hasattr(a, "expr"):
                continue
            t = p.type
            if t.__class__ is not TName or t.path != ["List"] or not t.groups or not t.groups[0]:
                continue
            el = t.groups[0][0]
            if el.__class__ is not TName or len(el.path) != 1 or el.groups:
                continue
            ad = self.aliases.get(el.path[0])
            if ad is None or getattr(ad, "where", None) is None:
                continue
            lit = a.expr
            if lit.__class__ is not Call or lit.fn.__class__ is not Name or lit.fn.name != "List" or "List" in self.fns:
                continue
            for i, e in enumerate(lit.args or []):
                if getattr(e, "mod", None) or getattr(e, "spread", None) or getattr(e, "label", None) or not hasattr(e, "expr"):
                    continue
                v = const_eval(e.expr, {})
                if v is NOCONST:
                    continue
                if const_eval(ad.where, {"self": v}) is False:
                    self.err(n.line, f"`{fd.name}` takes `List[{el.path[0]}]` for `{p.name}`, but element {i + 1} ({show_const(v)}) can never satisfy `{ad.wtext}`")
                    break

    def check_const_requires(self, fd, n, args):
        """A `requires` whose arguments are all constants and that fails is a compile error (Spec 9b)."""
        params = list(fd.params or [])
        if any(getattr(a, "mod", None) for a in args) or len(args) > len(params) or any(p.variadic for p in params):
            return
        env = {}
        for i, a in enumerate(args):
            nm = a.label if getattr(a, "label", None) else params[i].name
            v = const_eval(a.expr, {})
            if v is NOCONST:
                continue
            env[nm] = v
        for p in params:
            if p.name not in env and p.default is not None:
                v = const_eval(p.default, {})
                if v is not NOCONST:
                    env[p.name] = v
        for kw, expr, ln, text in fd.contracts:
            if kw != "requires":
                continue
            if const_eval(expr, env) is False:
                used = ", ".join(f"{k} = {show_const(env[k])}" for k in sorted(names_of(expr)) if k in env)
                self.err(n.line, f"this call to `{fd.name}` always fails its precondition `{text}` ({used})")

    def check_derivs(self, st):
        d = st.derivs or []
        if "hash" in d and "eq" not in d:
            self.err(st.line, f"`deriving hash` on `{st.name}` needs `eq` in the same header, so equal values have equal hashes")

    def union_member_has(self, member, mname=None, iface=None):
        """For one written member of a union type (`Mul[Full]`, `arith.Lit`): True or False when the checker can tell whether it has the
        method `mname` (or implements `iface`), None when the member is not a declared type or this can't be told."""
        base = member.split("[")[0].strip()
        last = base.split(".")[-1]
        if mname is not None and base in self.iface_decls:
            # an interface as a member: every value of it has the methods the interface declares, and those are the ones it can call
            d = self.iface_decls[base]
            if any(getattr(x, "name", None) == mname for x in d.members or []):
                return True
            return None
        if mname is not None and base in BUILTIN_HEADS:
            # a built-in type (a collection, Ring, Option, Result, Stream) has the prelude's methods and the ones a program writes for
            # it: a name the prelude gives is unknown here, and any other name is a method the type lacks
            if mname in self.prelude or mname in self.prelude_method_names():
                return None
            return any((k, mname) in self.methods for k in {base, last})
        known = base in self.tuples or base in self.enums or base in self.pkg_types or last in self.tuples or last in self.enums \
            or base in SCALAR_NAMES or base in PRELUDE_VALUE_NAMES   # the built-in scalars and the prelude's value types: known too
        if base in BUILTIN_HEADS and mname is None and iface in self.iface_decls:
            return any(iface in self.impls.get(k, ()) for k in {base, last})   # a program's own interface: only its impls supply it
        if base in PRELUDE_VALUE_NAMES and mname is None:
            # the prelude's value types: a program's own impl counts; otherwise the table in check_base gives the interfaces the type holds
            if any(iface in self.impls.get(k, ()) for k in {base, last}):
                return True
            if base in PRELUDE_VALUE_IMPLS and iface in VALUE_IFACES:
                return iface in PRELUDE_VALUE_IMPLS[base]
            return None
        rule = head_iface_rule(base, iface) if mname is None else None
        if rule == "no":
            return any(iface in self.impls.get(k, ()) for k in {base, last})   # only the program's own impl gives a prelude interface
        if rule == "elements":
            # a head that holds an interface when its elements do: each element written in the member is checked the same way
            i, j = member.find("["), member.rfind("]")
            if i < 0 or j < 0:
                return None
            args, depth, cur = [], 0, ""
            for ch in member[i + 1:j]:
                if ch == "," and depth == 0:
                    args.append(cur.strip()); cur = ""; continue
                depth += (ch == "[") - (ch == "]")
                cur += ch
            args.append(cur.strip())
            got = [self.union_member_has(a, None, iface) for a in args if a]
            return False if False in got else (None if None in got else True)
        if not known:
            return None
        keys = {base, last}
        if mname is not None:
            if any((k, mname) in self.methods for k in keys):
                return True
            decl = self.tuples.get(last) or self.enums.get(last)
            if decl is not None and any(getattr(f, "name", None) == mname for f in getattr(decl, "fields", None) or []):
                return True                                    # a field holding a function is called as `x.f()`
            for iname, d in self.iface_decls.items():          # a default method of an interface the member implements
                if any(getattr(x, "name", None) == mname for x in d.members or []) and any(iname in self.impls.get(k, ()) for k in keys):
                    return True
            return False
        if any(iface in self.impls.get(k, ()) for k in keys):
            return True
        if base in SCALAR_NAMES and iface in BUILTIN_IMPLS:
            return base in BUILTIN_IMPLS[iface]                  # a built-in scalar implements the prelude's interfaces by its kind
        decl = self.tuples.get(last) or self.enums.get(last)
        if decl is not None and iface in {DERIV_IFACE[d] for d in (decl.derivs or []) if d in DERIV_IFACE}:
            return True
        return False

    def prelude_type_names(self):
        from .values import GC
        sts = _Checker()._prelude_types.get(GC[0]) or ()
        return {getattr(st, "name", None) for st in sts if st.__class__ in (TupleDecl, EnumDecl)}
