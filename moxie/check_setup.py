"""Setup checks for the Checker (split from check.py; see CHECKER-REFACTOR.md)."""
import copy
import itertools
import os
import re
from .ast import *
from .protocol import views as protocol_views, problems as protocol_problems
from .pexpr import MUT_RE
from .values import UTAGS
from . import tys
from . import rxtype, units
from .refinecheck import RefineMixin
from .check_base import const_in_ctx
from .check_base import (
    CT,
    Diag,
    EXTRA_NAMES,
    FORGET,
    NOCONST,
    RES_TYPES,
    SCALAR_NAMES,
    SESS,
    Sc,
    TF_FUEL,
    USER_NAMES,
    _Entry,
    _is_endpoint,
    _retarget,
    _tn,
    const_eval,
    copy,
    itertools,
    os,
    re,
    shown_name,
    shown_signature,
    tshow,
    type_key,
    tys,
)


def _Checker():
    """The Checker class, looked up when a method runs: check.py imports this module, so it can't be imported at the top."""
    from .check import Checker
    return Checker


def _tp_names(st):
    """The type parameter names of an impl (or any declaration), whatever shape the parser gave them."""
    out = set()
    for x in getattr(st, "tparams", None) or []:
        out.add(x if isinstance(x, str) else x[0] if isinstance(x, tuple) else getattr(x, "name", None))
    return out

def _unifies(a, b, wa, wb):
    """Can one type written with the variables `wa` and another with `wb` stand for the same concrete type?
    Each variable is bound consistently, so `impl[E] Eval[E] for Add[E]` and `impl Eval[Int] for Add[String]` do not overlap."""
    env = {}
    def var(t, side):
        return t.__class__ is TName and not t.groups and len(t.path) == 1 and t.path[0] in (wa if side == "a" else wb)
    def res(t, side):
        while var(t, side) and (side, t.path[0]) in env:
            t, side = env[(side, t.path[0])]
        return t, side
    def go(x, xs, y, ys):
        x, xs = res(x, xs)
        y, ys = res(y, ys)
        if var(x, xs):
            if var(y, ys) and y.path[0] == x.path[0] and xs == ys:
                return True
            env[(xs, x.path[0])] = (y, ys)
            return True
        if var(y, ys):
            env[(ys, y.path[0])] = (x, xs)
            return True
        if x.__class__ is TName and y.__class__ is TName:
            if x.path != y.path or len(x.groups or []) != len(y.groups or []):
                return False
            return all(len(gx) == len(gy) and all(go(u, xs, v, ys) for u, v in zip(gx, gy))
                       for gx, gy in zip(x.groups or [], y.groups or []))
        return type_key(x) == type_key(y)
    return go(a, "a", b, "b")

class SetupMixin:
    def __init__(self, prelude_names):
        self.diags = []
        self._case_var_reported = set()
        self.prelude = set(prelude_names) | EXTRA_NAMES
        self.tuples, self.enums, self.fns, self.aliases = {}, {}, {}, {}
        self.pkg_unchecked = {}          # `pkg.f` -> why a call of it is checked only at run time
        self.pkg_methods = {}            # (`pkg.T`, method name) -> the method's signature
        self.pkg_types = set()           # a package's types, registered as `pkg.T`
        self.pkg_calls = set()           # the functions known from an imported package's signatures
        self.callee_fields = set()
        self.tail_whens = set()
        self.callee_ty = {}
        self.mixed_lits = {}             # collection literals whose elements disagree, by call node: (line, message)
        self.cases = {}            # bare case name -> [enum names]
        self.globals = set()
        self.moved = {}            # Var -> line
        self.handle_types = {}     # handle type name -> closing fn name
        self.handle_makers = set() # foreign fns that return a handle
        self.foreign_ids = set()   # ids of foreign FnDecls
        self._later = False
        self.loop_depth = 0
        self.else_names = []              # for each enclosing loop, the names its `else:` mentions
        self.cond_names = []              # for each enclosing loop, the names its `while` condition reads (a `for` has none)
        self.break_names = []             # for each enclosing loop, the names its `break(value)` hands out
        self.break_tys = []               # for each enclosing loop, the types of the values its unlabeled `break(value)`s give
        self.loop_lost = []               # for each enclosing loop, the outer names its body rebinds only for the loop's own condition
        self.last_loop_lost = set()       # ... the set of the loop that just ended
        self.exit_ctx = False
        self.fn_ret = None
        self.fn_tparams = ()
        self.lam_expect = None
        self.lam_hint = {}
        self.sess_first = set()
        self.pipe_ty = None
        self.node_ty = {}
        self.labels = []
        self.in_daemon = 0
        self.in_fiber = False
        self.fiber_lams = set()
        self.loop_bodies = set()
        self.loop_labels = {}
        self.cur_sc = None
        self.pipe_rest = {}
        self.trail_ty = {}
        self.sigs = None
        self.tp_vars = {}          # Var of a parameter typed exactly `T` -> its TParam, inside a generic function
        self.impls = {}            # type name -> {interface names}
        self.impl_keys = {}        # type name -> {interface as written with its arguments, `Get[Int]`}
        self.impl_src = {}         # (type, interface) -> (source, origin line), see add_impl
        self.blanket_info = {}     # interface -> [(line, bounds)] of the blanket impls that provide it
        self.consumes = {}         # function name -> parameter positions it takes ownership of
        self.method_consumes = set()
        self.methods = {}
        self.op_impls = {}              # (type, operator) -> [(impl node, right-hand type, result type)], one per `impl` of that operator
        self.local_methods = set()       # ids of the methods this file's own impls declare (the order rule applies to them)
        self.fwd_methods = {}            # (type, method) -> line of its `forward fn` signature
        self.first_line = {}             # (type, method) -> line of its first definition (a later impl may define it again)
        self.order_lines = False         # lines of this file are comparable (a one-file program)
        self.arg_ty = {}                 # the type of each call argument as it was checked (by the id of its expression)
        self.top_using_names = set()     # the `using` bindings declared at the top level (their order against a function is not known)
        self.res_tuples = set()
        self.pending_gone = []
        self.ifaces = set()
        self.iface_decls = {}
        self.tfuns = {}
        self.pv = frozenset()
        self.tf_steps = 0
        self.tf_depth = 0
        self.in_tfun = False
        self.any_params = {}             # inside a function: parameter name -> its type (an ('any', iface, key) for `any I`)
        self.any_vars = {}               # Var of a parameter typed `any I` -> ('any', iface, key)
        self.union_expect = {}           # id of an `if`/`when` whose value goes where a union type is expected -> its members
        USER_NAMES[0] = self.fns
        self.rx_names = set()           # the regex package's `Matches` / `Finds`, once imported by name
        self.recs = {}                   # `pattern fn` name -> its FnDecl
        self.unit_scale = {}             # unit name -> its factor to the base unit (`km` is 1000 `m`)
        self.unit_dims = {}              # unit name -> its dimension (a sorted tuple of (base unit, exponent))
        self.call_ret_at = {}            # id(Call) -> the type its untyped lambda's body gives those arguments
        self.lam_node = {}               # Var -> the Lambda written in its binding, for the call-site recheck of unannotated parameters
        self.lam_ret = {}                # Var -> the written type of what a lambda bound to it returns
        self.var_node = {}               # Var -> the written type of a parameter, annotated local or loop variable over one
        self.tail_eq = {}                # id of a tail expression -> the GADT type equations its `if` branch learned
        self.tail_ctx = {}               # id of a tail expression inside a narrowed `if` branch -> (its scope, path overrides)
        self.narrow_paths = {}           # (id of a Var, field names) -> the narrowed type inside an `if p.f is T` branch
        self.union_paths = {}            # id of a `p.f` node whose field has a union type -> its members
        self.union_vars = {}             # Var of a parameter typed with a union type -> the names of its members
        self.self_call_spaces = {}       # id(call) -> (call, memory classes of its arguments), for calls of the function being checked
        self.assoc = {}                  # (type name, member) -> the written type of an associated type
        self.consts = {}                 # top-level constant bindings the compiler could evaluate
        self.tf_fuel = TF_FUEL
        self.tf_memo = {}          # (type function, args) -> finished result (see reduce_tapp)
        self.tf_stack = []         # the (type function, args) calls being reduced right now
        self.tf_big = False
        self.tf_trail = []
        self.cur_line = 0
        self.tp_decl = {}

    # ------------------------------------------------------------ reporting
    def package_program(self, parts):
        """The parsed statements of an imported package (a local one first, then a built-in one), or None."""
        from .packages import package_files, parse_package
        from .stdpkg import find_std
        from .parser import parse_program
        try:
            found = package_files(getattr(self, "search_dir", None), parts)
            if found is not None:
                return parse_package(found[0])[1].stmts
            path = find_std(parts)
            if path is not None:
                return parse_program(open(path, encoding="utf-8").read(), path).stmts
        except Exception:
            return None
        return None

    def renamed(self, t, mp):
        """A copy of the AST node (or list) `t` in which every type name in `mp` is replaced by its mapped name."""
        import copy
        if isinstance(t, list):
            return [self.renamed(x, mp) for x in t]
        if isinstance(t, tuple):
            return tuple(self.renamed(x, mp) for x in t)
        if not hasattr(t, "_fields"):
            return t
        c = copy.copy(t)
        for f in t._fields:
            setattr(c, f, self.renamed(getattr(t, f, None), mp))
        if c.__class__ is TName and c.path and c.path[0] in mp:
            c.path = [mp[c.path[0]]] + list(c.path[1:]) if isinstance(c.path, list) else (mp[c.path[0]],) + tuple(c.path[1:])
        return c

    def mentions_type(self, t, names):
        """True when the type tree `t` names one of `names` (types the package declares)."""
        if t is None:
            return False
        if t.__class__ is TName:
            return t.path[0] in names or any(self.mentions_type(g, names) for grp in t.groups or [] for g in (grp if isinstance(grp, (list, tuple)) else [grp]))
        if isinstance(t, (list, tuple)):
            return any(self.mentions_type(x, names) for x in t)
        return any(self.mentions_type(getattr(t, f, None), names) for f in getattr(t, "_fields", ()))

    def import_signatures(self, st):
        """Make the exported functions of an imported package known to the checker as `pkg.f` (and as `f` for `from pkg import f`),
        so a call into the package is checked like a call of a function in this file.  A parameter or result that names a type the
        package declares is left unchecked (its type belongs to the package)."""
        import copy
        stmts = self.package_program(st.pkg)
        if stmts is None:
            return
        own = {x.name for x in stmts if x.__class__ in (TupleDecl, EnumDecl, AliasDecl)}
        for x in stmts:
            if x.__class__ is UnitDecl and x.name not in self.unit_dims:
                self.declare_unit(x)                    # a package's units are known here, so its signatures (`Double[m/s]`) and `5.0 m` check
        alias = st.alias or st.pkg[-1]
        mp = {nm: f"{alias}.{nm}" for nm in own}              # the package's own types, under names that cannot clash with this file's
        if st.names is None:
            for x in stmts:
                if x.__class__ in (TupleDecl, EnumDecl, AliasDecl) and mp[x.name] not in self.tuples and mp[x.name] not in self.enums \
                        and mp[x.name] not in self.aliases:
                    d = self.renamed(x, mp)
                    d.name = mp[x.name]
                    if x.__class__ is TupleDecl:
                        d.props = None
                        d.invariants = None
                        self.tuples[d.name] = d
                    elif x.__class__ is EnumDecl:
                        self.enums[d.name] = d
                    else:
                        self.aliases[d.name] = d
                    self.pkg_types.add(d.name)
                    self.globals.add(d.name)
            for x in stmts:
                if x.__class__ is ImplDecl and x.iface is not None and x.target.__class__ is TName and x.target.path[-1] in mp:
                    self.add_impl(mp[x.target.path[-1]], _tn(x.iface), "explicit", origin=x.line)
                elif x.__class__ is ImplDecl and x.target.__class__ is TName and x.target.path[-1] in mp:
                    for m in x.members or []:
                        if getattr(m, "name", None) in ("<", "=="):
                            self.add_impl(mp[x.target.path[-1]], "Ordered" if m.name == "<" else "Equatable", "inherent")
        names_map = {import_pair(nm)[0]: import_pair(nm)[1] for nm in st.names} if st.names else None
        from .protocol import choice_keys
        for x in stmts:                                          # an exported protocol: its roles, labels and steps are known here
            if x.__class__ is not ProtocolDecl or x.vis != "export":
                continue
            if names_map is None:
                bind = f"{alias}.{x.name}"
            elif x.name in names_map:
                bind = names_map[x.name]
            else:
                continue
            d = self.renamed(x, mp)
            d.name = bind
            if not hasattr(self, "protocol_decls"):
                self.protocol_decls, self.protocol_role_names, self.protocol_label_names = {}, set(), set()
            self.protocol_decls[bind] = d
            self.protocol_role_names.update(d.roles)
            for key, labels in choice_keys(d.steps).items():
                self.protocol_label_names.add("k" + "_".join(str(i) for i in key))
                self.protocol_label_names.update(labels)
        if st.names is not None:
            mp = {}
        wanted = None
        for x in stmts:
            if x.__class__ is ImplDecl and x.target.__class__ is TName and x.target.path:
                if x.iface is not None and x.target.path[-1] not in own:
                    continue          # a private impl of a foreign interface for a foreign type is never seen by importers
                for m in x.members or []:
                    if m.__class__ is FnDecl:
                        c = self.renamed(m, mp)
                        c.body = None
                        self.pkg_methods[(mp.get(x.target.path[-1], x.target.path[-1]), m.name)] = c
        bound_as = {}                                            # the name in the package -> the name this file binds it to
        if st.names:
            bound_as = {import_pair(nm)[0]: import_pair(nm)[1] for nm in st.names}
            wanted = set(bound_as)
        for x in stmts:
            clauses = x.clauses if x.__class__ is FnGroup else [x] if x.__class__ is FnDecl else []
            if len(clauses) != 1 or "export" not in (clauses[0].flags or ()):
                continue
            fd = clauses[0]
            if fd.alias is not None or fd.guard is not None:
                continue
            tps = {tp.name for tp in fd.tparams or []}
            c = copy.copy(fd)
            c.body = None
            c.params = []
            for p in fd.params or []:
                q = copy.copy(p)
                if self.mentions_type(p.type, own):
                    q.type = self.renamed(p.type, {k: v for k, v in mp.items() if k not in tps}) if mp else None
                c.params.append(q)
            if self.mentions_type(fd.ret, own):
                c.ret = self.renamed(fd.ret, {k: v for k, v in mp.items() if k not in tps}) if mp else None
            if wanted is None:
                key = f"{alias}.{fd.name}"
            elif fd.name in wanted and bound_as[fd.name] not in self.fns:
                key = bound_as[fd.name]
            else:
                continue
            c.name = key
            self.fns[key] = [c]
            self.globals.add(key)
            self.pkg_calls.add(key)
            if "pattern" in (fd.flags or ()) and key == fd.name:        # `import pkg(Name)`: its pattern fn is used like a local one
                c.line = 0
                if st.pkg == ["regex"] and fd.name in ("Matches", "Finds"):
                    self.rx_names.add(key)
                self.recs[key] = c

    def pkg_redirect(self, n, sc):
        """A call `pkg.f(...)` into an imported package is checked as a call of the function `pkg.f` known from its signature."""
        f = n.fn
        if f.__class__ is Field and f.obj.__class__ is Name and sc.find(f.obj.name) is None \
                and f"{f.obj.name}.{f.name}" in self.pkg_unchecked:
            self.warn_unverified(n.line, f"`{f.obj.name}.{f.name}` {self.pkg_unchecked[f'{f.obj.name}.{f.name}']}, so its arguments can't be checked at compile time; "
                                         f"a mismatch is found at run time instead.")
        if f.__class__ is Field and f.obj.__class__ is Name and sc.find(f.obj.name) is None:
            key = f"{f.obj.name}.{f.name}"
            if key in self.pkg_calls and key in self.fns:
                import copy
                m = copy.copy(n)
                m.fn = copy.copy(f.obj)
                m.fn.name = key
                return m
        return n

    def has_local_pkg(self, parts):
        base = getattr(self, "search_dir", None) or "."
        return any(os.path.exists(p) for p in (os.path.join(base, *parts) + ".mxi", os.path.join(base, *parts, parts[-1] + ".mxi")))

    def warn_unverified(self, line, msg):
        """A spot where compile-time type safety can't be guaranteed: the check happens at run time instead."""
        if any(d.line == line and d.msg == msg for d in self.diags):
            return
        d = Diag(line, msg, "warning")
        d.unverified = True
        self.diags.append(d)

    def err(self, line, msg):
        if any(d.line == line and d.msg == msg for d in self.diags):
            return
        self.diags.append(Diag(line, msg))

    # ------------------------------------------------------------ entry
    def check_protocol(self, pd):
        """A three-party protocol: exactly three distinct roles; every step names roles from the header, with sender and
        receiver different; a choice is made by a header role and has distinct labels, each branch with at least one step;
        message types are known and are not endpoints."""
        before = len(self.diags)
        if len(pd.roles) != 3:
            self.err(pd.line, f"a protocol has exactly three roles, and `{pd.name}` has {len(pd.roles)}: write `protocol {pd.name}(A, B, C)`")
        seen = set()
        for r in pd.roles:
            if r in seen:
                self.err(pd.line, f"the role `{r}` is named twice in `{pd.name}`")
            seen.add(r)
        if not pd.steps:
            self.err(pd.line, f"the protocol `{pd.name}` has no steps")
        self.check_protocol_steps(pd, pd.steps, set(pd.roles))
        if len(self.diags) == before:
            self.protocol_views = getattr(self, "protocol_views", {})
            self.protocol_views[pd.name] = protocol_views(pd)
            for msg in protocol_problems(self.protocol_views[pd.name], pd.roles):
                self.err(pd.line, f"`{pd.name}` can get stuck or lose a message: {msg}")

    def local_steps_type(self, pd, role, line):
        """The steps `role` has in protocol `pd`, as a written type: `SendTo[R, T, S]`, `RecvFrom[R, T, S]`, `Decide[K, l1, S1, ...]`
        (the chooser of a choice), `Offer[C, K, l1, S1, ...]` (the others, with the chooser `C`) and `End`. `K` names the choice
        and each `l` is a label; each `S` is the steps that follow the label, including the steps after the choice."""
        view = protocol_views(pd)[role]
        return self.view_state_type(pd, view, line)

    def view_state_type(self, pd, acts, line):
        if not acts:
            return TName(["session", "End"], [], line=line)
        a, tail = acts[0], acts[1:]
        if a[0] == "send":
            return TName(["session", "SendTo"], [[TName([a[1]], [], line=line), a[2], self.view_state_type(pd, tail, line)]], line=line)
        if a[0] == "recv":
            return TName(["session", "RecvFrom"], [[TName([a[1]], [], line=line), a[2], self.view_state_type(pd, tail, line)]], line=line)
        key = "k" + "_".join(str(i) for i in a[3])
        self.protocol_label_names.add(key)
        args = [] if a[0] == "select" else [TName([a[1]], [], line=line)]
        args.append(TName([key], [], line=line))
        for label, body in a[2]:
            self.protocol_label_names.add(label)
            args.append(TName([label], [], line=line))
            args.append(self.view_state_type(pd, body + tail, line))
        return TName(["session", "Decide" if a[0] == "select" else "Offer"], [args], line=line)

    def check_protocol_steps(self, pd, steps, roles):
        for st in steps:
            if st.__class__ is ProtoMsg:
                for r in (st.sender, st.receiver):
                    if r not in roles:
                        self.err(st.line, f"`{r}` is not a role of `{pd.name}`: its roles are {', '.join(pd.roles)}")
                if st.sender == st.receiver:
                    self.err(st.line, f"`{st.sender}` sends to itself: a message goes from one role to another")
                self.check_type_arity(st.type, st.line)
                if self.is_endpoint_tname(st.type):
                    self.err(st.line, "a session endpoint can't be sent in a protocol: pass endpoints between two-party sessions only")
            elif st.__class__ is ProtoChoice:
                if st.chooser not in roles:
                    self.err(st.line, f"`{st.chooser}` is not a role of `{pd.name}`, so it can't decide")
                labels = set()
                for label, branch, bline in st.branches:
                    if label in labels:
                        self.err(bline, f"the branch `{label}` is written twice under `{st.chooser} decides`")
                    labels.add(label)
                    if not branch:
                        self.err(bline, f"the branch `{label}` has no steps")
                    self.check_protocol_steps(pd, branch, roles)
                if not st.branches:
                    self.err(st.line, f"`{st.chooser} decides` needs at least one branch")

    def check(self, prog):
        tys.HOLE_FIRST.clear()          # the constructors whose `impl` writes the hole first, for this program (see tys.HOLE_FIRST)
        self.top_prog = prog
        self.ifacts = []
        FORGET[0] = self.rf_forget
        tys.REDUCER = self.reduce_tapp
        tys.SOURCE_ELEM = self.source_elem
        tys.ROW_FIT = self.row_fit
        tys.ANY_FIT = lambda exp, act: self.implements_all(act, exp[3] if len(exp) > 3 else exp[1])
        tys.UNFOLD = self.unfold
        tys.CALLER = self.type_call
        tys.IMPLEMENTS = self.implements
        self.collect_prelude_types()
        from .withs import expand_withs
        from .lexer import MoxieSyntaxError
        try:
            expand_withs(prog.stmts, getattr(prog, "file", "<input>"), strict=True)       # a `with` naming an enum that is declared nowhere
        except MoxieSyntaxError as e:
            self.err(e.line, e.msg)
            return self.diags
        self.overloads = {}
        self.in_derived = None            # the origin line of the generated impl being checked, if any
        self.picked = {}                  # a call of an overloaded name whose method is chosen before its trailing function is checked
        self.piped_ty_of = {}
        self.split_overloads(prog)
        blankets = self.blanket_impls(prog.stmts)
        self.collected_types = set()       # the type names this program declares, for the duplicate check in declare_once
        for st in prog.stmts:
            if not any(st is b for b in blankets):
                self.collect(st)
        prog.stmts[:] = self.expand_blanket_impls(prog.stmts, blankets)
        self.fill_impl_sigs(prog.stmts)
        self.check_ambiguous_cases(prog)
        self.find_consumers(prog)
        self.derive_shapes(prog.stmts)          # after find_consumers, which fills self.methods
        self.check_kinds_not_mixed(prog.stmts)
        top = Sc()
        self.top = top                    # the top scope, which the REPL reads to show the type of a binding
        self.prog_stmts = prog.stmts
        self.pack_specs, self.pack_counts = {}, {}           # specialised copies of pack functions, and how many each has
        self.top_scope = top
        self.top_writes = self.write_counts(prog.stmts)[0]    # a top-level name bound more than once is not a constant
        top_facts = []
        for st in list(prog.stmts):                         # a copy made for a pack call is inserted, and checked when it is made
            if st.__class__ is FnDecl and self.pack_index(st) is not None:
                self.check_pack_decl(st)                    # its body is checked through each copy made for a call
                continue
            self.fold_binding(st)
            self.ifacts = list(top_facts)               # each function body resets the facts, so the top level's own are put back
            self.ev(st, top)
            if st.__class__ is Assign:
                self.rf_push(self.rf_bind_fact(st, top))     # `nums = Array[Int][4](...)` at top level: its length is a fact for what follows
            top_facts = list(self.ifacts) if st.__class__ is not FnDecl else top_facts
        if CT[0] is not None:
            seen = {(d.line, d.msg) for d in self.diags}
            failed = {d.line for d in self.diags if d.kind == "error"}
            for line, msg in CT[0].errors:
                # an evaluation that aborts on a line where a checker error already stands is a consequence of that error: not reported again
                if (line, msg) not in seen and line not in failed:
                    self.diags.append(Diag(line, msg))
            for line, msg in CT[0].warnings:
                if (line, msg) not in seen:
                    self.diags.append(Diag(line, msg, "warning"))
        return self.diags


    def collect_prelude_types(self):
        """Make the prelude's own tuple and enum types known (a program's declaration of the same name replaces it), so
        `run_command(...)?.stdout` is a String.  Only the types: their case names stay out of the program's name space."""
        from .values import GC
        if GC[0] not in _Checker()._prelude_types:
            from .parser import parse_program
            from . import mxprelude as M
            prog = parse_program(M.SRC + (M.GC_SRC if GC[0] else ""), "<prelude>")
            _Checker()._prelude_types[GC[0]] = [st for st in prog.stmts if st.__class__ in (TupleDecl, EnumDecl, IfaceDecl, ImplDecl, AliasDecl)]
        mark = len(self.diags)
        for st in _Checker()._prelude_types[GC[0]]:
            if st.__class__ in (TupleDecl, EnumDecl):
                (self.tuples if st.__class__ is TupleDecl else self.enums)[st.name] = st
                if st.__class__ is EnumDecl and st.name == "Option":
                    self.prelude_option = st
                    for cs in st.cases or []:                     # `Some` and `None` are bare names, as `Ok` and `Err` are
                        self.cases.setdefault(cs.name, []).append(st.name)
                        self.globals.add(cs.name)
            else:
                self.collect(st)                  # interfaces and impls, so a bound like `T: Monoid` is checked
        del self.diags[mark:]

    def fold_binding(self, st):
        if st.__class__ is Assign and st.value.__class__ is Call:
            self.prep_bare(st.value, None)
        """`N = fib(10)`: a top-level binding whose value the compiler can work out is a constant (a size may use it, and a call that
        aborts is a compile error)."""
        if st.__class__ is not Assign or st.op not in (None, "", "="):
            return
        tg = st.targets
        if isinstance(tg, list):
            tg = tg[0] if len(tg) == 1 else None
        if tg.__class__.__name__ == "PBind":
            name = tg.name
        elif tg.__class__.__name__ == "PCon" and len(tg.path) == 1 and tg.args is None:
            name = tg.path[0]
        else:
            return
        if getattr(self, "top_writes", {}).get(name, 1) > 1:
            return
        v = const_in_ctx(st.value, self.consts)
        if v is not NOCONST:
            self.consts[name] = v


    def write_counts(self, nodes):
        """How many times each name is bound in `nodes` (a binding, a pattern, a parameter, a rebinding, `+=`, a `ref` argument, an
        `in` line), and the simple `name = value` bindings in order. Nested declarations are separate roots and are not entered."""
        counts, simple = {}, []
        def bump(nm):
            counts[nm] = counts.get(nm, 0) + 1
        def walk(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
                return
            if not hasattr(x, "_fields") or x.__class__ in self.SEPARATE_ROOTS:
                return
            c = x.__class__
            if c is PBind:
                bump(x.name)
            elif c is Param and getattr(x, "name", None):
                bump(x.name)
            elif c is Gimme and getattr(x, "name", None):
                bump(x.name)
            elif c is Arg and x.mod in ("ref", "move") and x.expr.__class__ is Name:
                bump(x.expr.name)
            elif c is Assign and x.op in (None, "", "=") and x.targets.__class__ is PBind:
                simple.append((x.targets.name, x.value))
            for f in x._fields:
                walk(getattr(x, f))
        walk(nodes)
        return counts, simple

    def const_of(self, nm):
        """The value of a constant name a size or a type argument may use: a top-level constant, or else a local constant of the
        enclosing function, such as `N = fib(5)` (see local_consts). None when neither is known."""
        lc = self.local_consts()
        if nm in lc:
            return lc[nm]
        fn = getattr(self, "cur_fn", None)
        if fn is not None and any(getattr(p, "name", None) == nm for p in fn.params or []):
            return None                       # a parameter of the function hides a top-level constant of the same name
        if fn is not None:
            counts, _ = self.write_counts([fn.params, fn.body])
            if counts.get(nm, 0):
                return None                   # a local bound in the function hides it too, unless it is a constant (above)
        return self.consts.get(nm)

    def local_consts(self):
        """The names of the enclosing function (or of the entry file's top level) that are bound once, to a value the compiler can work
        out: a lambda that uses one captures nothing, since the value can be folded in where the lambda is made."""
        fn = getattr(self, "cur_fn", None)
        if fn is not None:
            key, nodes = id(fn), [fn.params, fn.body]
        else:
            key, nodes = 0, getattr(self, "prog_stmts", [])
        cache = self.__dict__.setdefault("_lc_cache", {})
        if key in cache and cache[key][0] is (fn if fn is not None else None):
            return cache[key][1]
        counts, simple = self.write_counts(nodes)
        env, out = dict(self.consts), {}
        for nm, val in simple:
            if counts.get(nm, 0) == 1:          # a local bound once is the constant, even when a top-level name has the same spelling
                v = const_in_ctx(val, env)          # a constant binding: a constant context (spec, Compile-time evaluation)
                if v is not NOCONST:
                    env[nm] = v
                    out[nm] = v
        cache[key] = (fn, out)
        return out

    # ------------------------------------------------------------ ownership
    def is_res_type(self, t):
        """A resource type: a built-in resource, a foreign handle, or a tuple that holds one."""
        if t.__class__ is TName and t.path and t.path[-1] in self.tuples and t.groups \
                and any(self.is_res_type(g) for grp in t.groups for g in (grp if isinstance(grp, (list, tuple)) else [grp])):
            return True                      # `Box[ChanW[Int]]`: a generic tuple holds a resource through its type argument
        return t.__class__ is TName and bool(t.path) and (t.path[-1] in RES_TYPES or t.path[-1] in self.handle_types
                                                          or t.path[-1] in self.res_tuples)

    def find_consumers(self, prog):
        """consumes[name] = {parameter positions} that a function takes ownership of: its body closes the parameter
        (or a field of it), moves it, or returns it.  A caller must hand such a resource over with `move`.
        method_consumes holds (Type, name) for the methods that take over `self`.  A tuple with a resource field is a
        resource too (res_tuples)."""
        from .effects import _children
        self.consumes, self.method_consumes, self.methods, self.res_tuples = {}, set(), {}, set()
        self.sess_alias, self.sess_names = set(), set()
        for st in prog.stmts:
            if st.__class__ is ImportDecl and st.pkg == ["session"]:
                if st.names:
                    self.sess_names |= {import_pair(x)[1] for x in st.names}
                else:
                    self.sess_alias.add(st.alias or "session")
        self.protocol_decls = {**getattr(self, "protocol_decls", {}), **{st.name: st for st in prog.stmts if st.__class__ is ProtocolDecl}}   # an import may have come first
        self.protocol_role_names = getattr(self, "protocol_role_names", set()) | {r for st in prog.stmts if st.__class__ is ProtocolDecl for r in st.roles}
        self.protocol_label_names = getattr(self, "protocol_label_names", set())        # the labels and choice names of the protocols: type names in `Decide` and `Offer`
        from .protocol import choice_keys
        for st in prog.stmts:
            if st.__class__ is ProtocolDecl:
                for key, labels in choice_keys(st.steps).items():
                    self.protocol_label_names.add("k" + "_".join(str(i) for i in key))
                    self.protocol_label_names.update(labels)
        for st in prog.stmts:
            if st.__class__ is ProtocolDecl:
                self.check_protocol(st)
        SESS["on"] = bool(self.sess_alias or self.sess_names)
        changed = True
        while changed:
            changed = False
            for tn, td in self.tuples.items():
                if tn not in self.res_tuples and any(self.is_res_type(f.type) for f in td.fields or [] if f.type is not None):
                    self.res_tuples.add(tn)
                    changed = True
        closers = set(self.handle_types.values())

        def root(e):
            while e.__class__ is Field:
                e = e.obj
            return e.name if e.__class__ is Name else None

        def bare(e, p):
            return e.__class__ is Name and e.name == p

        fnparams = [set()]          # names of the enclosing function's function-typed parameters: callees the checker cannot see into

        def eats(n, p):
            c = n.__class__
            if c is Move and root(n.e) == p:
                return True
            if c is Call and self.is_session_call(n, None) and n.args and hasattr(n.args[0], "expr") and root(n.args[0].expr) == p:
                return True               # a session step uses up its endpoint
            if c is Call and n.fn.__class__ is Name and n.fn.name in fnparams[0]:
                for a in n.args:                    # `f(self.value)`: an unknown function is assumed to keep what it is given
                    if a.expr.__class__ in (Name, Field) and root(a.expr) == p:
                        return True
            if c is Return and n.e is not None and bare(n.e, p):
                return True
            if c is Call:
                f = n.fn
                first = n.args[0].expr if n.args and hasattr(n.args[0], "expr") else None
                if f.__class__ is Name and (f.name == "close" or f.name in closers) and first is not None and root(first) == p:
                    return True
                if f.__class__ is Field and f.name == "close" and root(f.obj) == p:
                    return True
                for a in n.args:
                    if getattr(a, "mod", None) == "move" and root(a.expr) == p:
                        return True
            return any(eats(ch, p) for ch in _children(n))

        def keeps(fd, p):
            fnparams[0] = {q.name for q in fd.params or [] if q.name and q.type.__class__ is TFn}
            body = fd.body
            tail = body.stmts[-1] if body.__class__ is Block and body.stmts else body
            if tail.__class__ is ExprStmt:
                tail = tail.e
            return eats(body, p) or bare(tail, p)

        for name, clauses in self.fns.items():
            for fd in clauses:
                if fd.body is None or fd.alias is not None or id(fd) in self.foreign_ids:
                    continue
                for i, prm in enumerate(fd.params or []):
                    if prm.name and (self.is_res_type(prm.type) or self.is_endpoint_tname(prm.type)) and keeps(fd, prm.name):
                        self.consumes.setdefault(name, set()).add(i)
        self.order_lines = not getattr(prog.stmts, "multi", False)
        for st in prog.stmts:
            if st.__class__ is ImplDecl and st.target.__class__ is TName and st.target.path:
                tn = st.target.path[-1]
                inner = st.target.groups[0][0] if st.iface is None and st.target.groups and st.target.groups[0] else None
                if inner.__class__ is TName and inner.groups and inner.groups[0] and len(inner.groups[0]) >= 2 \
                        and inner.groups[0][0].__class__ is THole:
                    tys.HOLE_FIRST.add(inner.path[-1])              # `impl Monad[Pair[_, String]]`: the hole is the first argument
                if st.iface is None and tn not in self.tuples and tn not in self.enums and st.target.groups and st.target.groups[0] \
                        and st.target.groups[0][0].__class__ is TName and st.target.groups[0][0].path \
                        and (st.target.groups[0][0].path[-1] in self.tuples or st.target.groups[0][0].path[-1] in self.enums):
                    tn = st.target.groups[0][0].path[-1]            # `impl Functor[Box]:` is an impl for the constructor `Box`
                for m in st.members or []:
                    if m.__class__ is FnDecl and m.body is None and "forward" in (m.flags or ()):
                        self.fwd_methods.setdefault((tn, m.name), m.line)
                    if m.__class__ is not FnDecl or m.body is None:
                        continue
                    self.local_methods.add(id(m))
                    self.first_line[(tn, m.name)] = min(m.line, self.first_line.get((tn, m.name), m.line))
                    old = self.methods.get((tn, m.name))
                    if old is not None and old is not m and (("generated" in (old.flags or ())) or ("generated" in (m.flags or ()))):
                        mine = m if "generated" not in (m.flags or ()) else old
                        self.err(mine.line, f"`{m.name}` is generated for a property or delegate of `{tn}` whose setter returns a `Result`, so it can't also be written by hand; drop yours, or drop the `Result` from the setter")
                    self.methods[(tn, m.name)] = m
                    if m.name in self.OP_NAMES and len(m.params or []) == 2:
                        # every impl of an operator is kept, one per right-hand type (`impl Add[Feet] for Meters` next to `impl Add[Int] for Meters`)
                        prior = self.op_impls.get((tn, m.name), [])
                        for ost, orty, _ in prior:
                            if ost is not st and m.params[1].type is not None and orty is not None and \
                                    _unifies(m.params[1].type, orty, _tp_names(st), _tp_names(ost)):
                                self.err(st.line, f"`{m.name}` for `{tn}` already takes `{type_key(orty)}` (line {ost.line}), so a `{m.name}` taking `{type_key(m.params[1].type)}` would be ambiguous: change one of the right-hand types")
                        self.op_impls.setdefault((tn, m.name), []).append((st, m.params[1].type, m.ret))
                    ps = m.params or []
                    generic_target = tn in self.tuples and bool(getattr(self.tuples[tn], "tparams", None))
                    if ps and ps[0].name == "self" and (ps[0].type is None or generic_target) and (self.is_res_type(st.target) or generic_target) and keeps(m, "self"):
                        self.method_consumes.add((tn, m.name))
        self.add_pkg_methods()
    def blanket_impls(self, stmts):
        """The `impl[T Bound] Iface for T` declarations: an impl whose target is one of its own type parameters."""
        return [st for st in stmts if st.__class__ is ImplDecl and st.tparams and st.target.__class__ is TName
                and not st.target.groups and len(st.target.path) == 1 and st.target.path[0] in {t.name for t in st.tparams}]

    def expand_blanket_impls(self, stmts, blankets):
        """`impl[T Drawable] Renderable for T` gives `Renderable` to every tuple or enum that implements `Drawable`. Each match is
        written out as an ordinary `impl Renderable for Card`, with the blanket's members copied and `T` replaced by the type, so the
        rest of the checker and the run see only plain impls. The copies go after the declarations, before the first statement
        that runs. A type that has an explicit impl of the interface and also meets the bounds is an error, as with a shape. Bounds are checked against explicit impls and
        deriving, not shapes, which are found later."""
        import copy
        made = []
        for st in stmts:
            if not any(st is b for b in blankets):
                continue
            tvar = st.target.path[0]
            tp = next(t for t in st.tparams if t.name == tvar)
            bounds = [_tn(b) for b in tp.bounds or []]
            iname = _tn(st.iface)
            if not bounds or not iname:
                self.err(st.line, f"a blanket impl names its bound: write `impl[{tvar} Drawable] {iname or 'Interface'} for {tvar}`")
                continue
            self.blanket_info.setdefault(iname, []).append((st.line, bounds))
            for tn in list(self.tuples) + list(self.enums):
                decl = self.tuples.get(tn) or self.enums.get(tn)
                if getattr(decl, "tparams", None):
                    continue                  # generic types are not expanded
                held = self.impl_src.get((tn, iname))
                if not all(self.implements(("named", tn), b) is True for b in bounds):
                    continue                  # the blanket doesn't reach this type, so its own impl (if any) is the only one
                if held is not None and held[0] != "blanket":
                    # two sources for one fact, as with a shape: one of them would be silently ignored
                    where = f" (line {held[1]})" if held[1] else ""
                    self.err(st.line, f"`{tn}` has its own `{iname}`{where} and also satisfies the blanket impl at line {st.line}, "
                                      "so one would be silently ignored: delete one of them")
                    continue
                inst = copy.deepcopy(st)
                inst.tparams = None
                inst.origin = st.line
                inst.target = TName(path=[tn], groups=[], line=st.line)
                inst.members = _retarget(inst.members, tvar, tn)
                inst.iface = _retarget(inst.iface, tvar, tn)
                self.collect(inst)
                made.append(inst)
        rest = [st for st in stmts if not any(st is b for b in blankets)]
        DECLS = (TupleDecl, EnumDecl, IfaceDecl, ImplDecl, AliasDecl, FnDecl, FnGroup, ImportDecl)
        at = next((i for i, st in enumerate(rest) if st.__class__ not in DECLS), len(rest))
        return rest[:at] + made + rest[at:]     # after every declaration, so the run registers them before any code runs

    def derive_shapes(self, stmts):
        """A `shape` is structural: each tuple or enum that has what the shape names implements it, as if it had an `impl`.
        It names method signatures, associated types (`type Item`), readable properties and embedded interfaces, as an interface
        does. A shape type parameter is found from the method that uses it, `fn get(self) T` against `fn get(self) Int` gives
        `T = Int`, and the type then implements `Shape[Int]`. The check runs once, here, from what the program declares, so the
        rest of the checker sees an ordinary implementation: bounds, `any` values and overloads work unchanged."""
        for st in stmts:
            if st.__class__ is not IfaceDecl or st.kind != "shape":
                continue
            members = st.members or []
            if not members and not st.embeds:
                self.err(st.line, f"`shape {st.name}` names nothing, so every type would satisfy it: give it a method, a type or a property")
                continue
            tps = [tp.name for tp in st.tparams or []]
            reqs = [m for m in members if m.__class__ is FnDecl and m.body is None]
            defaults = [m for m in members if m.__class__ is FnDecl and m.body is not None]
            assocs = [m.name for m in members if m.__class__ is AliasDecl]
            props = [m for m in members if m.__class__ is FieldDecl]
            found = []
            for tn in list(self.tuples) + list(self.enums):
                decl = self.tuples.get(tn) or self.enums.get(tn)
                if getattr(decl, "tparams", None):
                    continue
                bind = {}
                if all(self.has_shape_method(tn, m, tps, assocs, bind) for m in reqs) \
                        and all((tn, a) in self.assoc for a in assocs) \
                        and all(self.has_shape_prop(tn, m) for m in props) \
                        and all(self.implements(("named", tn), _tn(e)) is True for e in st.embeds or []):
                    if any(tp not in bind for tp in tps):
                        continue                  # a type parameter no method fixes: the shape can't say which instance it is
                    key = st.name + (f"[{', '.join(bind[tp] for tp in tps)}]" if tps else "")
                    prior = self.impl_src.get((tn, st.name))
                    if prior is not None and prior[0] == "explicit":
                        # two sources for one fact: the impl's methods would be ignored, silently (see tests/run_shapes.py)
                        self.err(prior[1] or st.line, f"`{tn}` already satisfies `{st.name}` by its own methods, so this `impl {st.name} for {tn}` "
                                                      "is redundant and would be ignored: delete it, or change the methods so that "
                                                      f"`{tn}` doesn't match the shape")
                        continue
                    self.add_impl(tn, st.name, "shape", key)
                    for d in defaults:                 # a default the type doesn't write is its own method now (the run gives it the body)
                        self.methods.setdefault((tn, d.name), d)
                    found.append(tn)
            for tn in sorted(SCALAR_NAMES) + ["List", "Array", "Dict", "Set"]:      # a built-in type matches by its built-in interfaces (decision 3)
                if not tps and self.builtin_shape_match(tn, st.name) is True:
                    self.add_impl(tn, st.name, "shape", st.name)
                    found.append(tn)
            st.derived = found            # the run registers the same types (decls.ev_IfaceDecl)

    def add_impl(self, tn, iname, source, key=None, origin=None):
        """Record that the type `tn` implements `iname`. `source` says how: "explicit" (an `impl`), "deriving", "shape",
        "blanket", or "inherent" (an operator method that makes it Ordered or Equatable). Every route calls this, so the
        answer to "does T implement I?" has one place to be read from (`implements`), and an error can say how it came about."""
        self.impls.setdefault(tn, set()).add(iname)
        if key is not None:
            self.impl_keys.setdefault(tn, set()).add(key)
        self.impl_src.setdefault((tn, iname), (source, origin))

    def check_kinds_not_mixed(self, stmts):
        """Shapes and interfaces are not mixed in one declaration: a `+` bound or `any` intersection names only shapes or only
        interfaces, a shape embeds only shapes, and an interface embeds only interfaces."""
        def is_shape(name):
            d = self.iface_decls.get(name)
            return d is not None and d.kind == "shape"

        def mixed(names, what, line):
            kinds = {is_shape(n) for n in names}
            if len(kinds) > 1:
                shapes = [n for n in names if is_shape(n)]
                ifaces = [n for n in names if not is_shape(n)]
                self.err(line, f"{what} joins the shape `{shapes[0]}` and the interface `{ifaces[0]}`: a `+` joins shapes or interfaces, not both")
        for st in stmts:
            if st.__class__ is IfaceDecl and st.embeds:
                names = [_tn(e) for e in st.embeds]
                if st.kind == "shape":
                    for n in names:
                        if n in self.iface_decls and not is_shape(n):
                            self.err(st.line, f"`shape {st.name}` embeds the interface `{n}`: a shape embeds only shapes")
                else:
                    for n in names:
                        if is_shape(n):
                            self.err(st.line, f"`interface {st.name}` embeds the shape `{n}`: an interface embeds only interfaces")
                mixed(names, f"`{st.name}`", st.line)
            fns = [st] if st.__class__ is FnDecl else [c for c in st.clauses] if st.__class__ is FnGroup else []
            for fd in fns:
                for tp in fd.tparams or []:
                    names = [_tn(b) for b in tp.bounds or [] if b.__class__ is TName]
                    if names:
                        mixed(names, f"the bound of `{tp.name}` in `{fd.name}`", fd.line)
                for prm in fd.params or []:
                    t = prm.type
                    if t.__class__ is TAny:
                        names = [_tn(t.iface)] + [_tn(x) for x in t.also or []]
                        mixed(names, f"`any` in `{fd.name}`", fd.line)

    def shape_norm(self, t, tn, assocs=(), tps=()):
        """A written type as text, with `Self` and `Self.Item` (or `Item`) replaced by the type's own names."""
        if t is None:
            return "()"
        text = type_key(t)
        text = re.sub(r"\bSelf\b", tn, text)
        for a in assocs:
            at = self.assoc.get((tn, a))
            if at is not None:
                text = re.sub(rf"\b{a}\b", type_key(at), text)
        return text

    def has_shape_method(self, tn, req, tps=(), assocs=(), bind=None):
        """Whether type `tn` has the method `req` names, with the same parameter and result types. A bare type parameter of the
        shape matches any type and is recorded in `bind`."""
        impl = self.methods.get((tn, req.name))
        if impl is None or len(impl.params or []) != len(req.params or []):
            return False
        bind = {} if bind is None else bind

        def match(written, actual):
            if written is not None and written.__class__ is TName and len(written.path) == 1 and not written.groups \
                    and written.path[0] in tps:
                prev = bind.get(written.path[0])
                txt = self.shape_norm(actual, tn, assocs, tps)
                if prev is not None and prev != txt:
                    return False
                bind[written.path[0]] = txt
                return True
            return self.shape_norm(written, tn, assocs, tps) == self.shape_norm(actual, tn, assocs, tps)
        for p, q in zip(impl.params or [], req.params or []):
            if (p.name == "self") != (q.name == "self"):
                return False
            if p.name != "self" and not match(q.type, p.type):
                return False
        if req.ret is None or impl.ret is None:
            return req.ret is impl.ret
        return match(req.ret, impl.ret)

    def has_shape_prop(self, tn, req):
        """Whether the tuple `tn` has a field named as the shape's property, with the same type."""
        decl = self.tuples.get(tn)
        if decl is None:
            return False
        return any(f.name == req.name and self.shape_norm(f.type, tn) == self.shape_norm(req.type, tn) for f in decl.fields or [])

    def add_pkg_methods(self):
        for k, m in self.pkg_methods.items():
            self.methods.setdefault(k, m)


    def is_endpoint_tname(self, t):
        """A written type `session.Endpoint[...]` or `session.Role[...]` (or the bare name after `import session(Endpoint)`)."""
        if t.__class__ is not TName or not t.path or t.path[-1] not in ("Endpoint", "Role"):
            return False
        return (len(t.path) == 2 and t.path[0] in getattr(self, "sess_alias", ())) or (len(t.path) == 1 and "Endpoint" in getattr(self, "sess_names", ()))

    def is_session_call(self, n, sc):
        """A call of one of the `session` package's operations (`session.send(c, 1)`, or `send(c, 1)` after `import session(send)`).
        A role step with its peer, `session.send_to[Peer](r, x)`, is a call of the operation `send_to`."""
        f = n.fn.base if n.fn.__class__ is GenApp else n.fn
        if f.__class__ is Field and f.obj.__class__ is Name and f.obj.name in getattr(self, "sess_alias", ()) and f.name in self.SESSION_OPS:
            return sc is None or sc.find(f.obj.name) is None
        if f.__class__ is Name and f.name in getattr(self, "sess_names", ()) and f.name in self.SESSION_OPS:
            return sc is None or sc.find(f.name) is None
        return False

    def mark_gone(self, n, sc, x, what):
        """The name `x` no longer owns its resource (it was closed or handed to a function that keeps it)."""
        v = sc.find(x)
        if v is None or not (v.resource or _is_endpoint(v.ty)):
            return
        if v.depth < self.loop_depth and not self.exit_ctx:
            self.err(n.line, f"`{x}` is {what} inside a loop, so the next time round it is already gone; "
                             "do it after the loop, or leave the loop right after")
        self.moved[v] = n.line

    def check_hand_over(self, n, sc, name, args):
        """`f(c)` where f takes ownership of its resource parameter must be written `f(move c)`."""
        idx = self.consumes.get(name)
        if not idx:
            return
        clauses = self.fns.get(name) or []
        for i, a in enumerate(args):
            pos = i
            if getattr(a, "label", None):
                pos = next((k for k, pr in enumerate(clauses[0].params or []) if pr.name == a.label), None) if clauses else None
            if pos is None or pos not in idx or getattr(a, "mod", None) == "move":
                continue
            x = a.expr if hasattr(a, "expr") else None
            if x.__class__ is Name:
                v = sc.find(x.name)
                if v is not None and v.resource:
                    self.err(n.line, f"`{name}` takes ownership of `{x.name}` (it closes it, moves it, or returns it), so write `{name}(move {x.name})`; "
                                     "after that call, `%s` is gone" % x.name)

    def check_receiver(self, n, sc, fn):
        """`c.close()`, `c.f()` where f takes over its first parameter, and `j.m()` where m takes over `self`."""
        if fn.obj.__class__ is not Name:
            return
        if self.receiver_gone(sc, fn):
            self.pending_gone.append((n, sc, fn.obj.name, "closed or handed over"))

    def receiver_gone(self, sc, fn):
        """True when the call `x.m(...)` ends the use of `x`: it closes it, or m takes over its first parameter or `self`."""
        x, m = fn.obj.name, fn.name
        v = sc.find(x)
        if v is None or not v.resource:
            return False
        ty = v.ty[1] if v.ty.__class__ is tuple and len(v.ty) == 2 and v.ty[0] == "named" else (
            v.ty[1] if v.ty.__class__ is tuple and len(v.ty) == 3 and v.ty[0] == "app" and v.ty[1] in self.tuples else None)
        if m == "close" or (m in self.consumes and 0 in self.consumes[m]):
            return True
        if ty is not None:
            return (ty, m) in self.method_consumes
        # the receiver's type is not known: it is handed over when every type that has a method `m` hands over `self`
        owners = [k for k in self.methods if k[1] == m]
        return bool(owners) and all(k in self.method_consumes for k in owners)

    def check_stored(self, n, sc, name, args):
        """A resource put into a tuple must be moved in: `Conn(io: move f)`."""
        for a in args:
            x = a.expr if hasattr(a, "expr") else None
            if x.__class__ is Name and getattr(a, "mod", None) != "move":
                v = sc.find(x.name)
                if v is not None and v.resource:
                    self.err(n.line, f"`{x.name}` is a resource; write `move {x.name}` to put it in a `{name}`")

    def split_overloads(self, prog):
        """Top-level functions that share a name, with every parameter typed and the parameter types different, are overloads
        (multiple dispatch, MULTIPLE-DISPATCH.md). Each one becomes its own declaration, named by its parameter types, as in
        `collide(Ball, Ball)`, and `call_known` picks one per call. Clauses of a multi-definition function (untyped or literal
        parameters, or type parameters) stay as they are."""
        from .ast import FnGroup
        flat = []
        for st in prog.stmts:
            if st.__class__ is FnGroup:
                flat.extend(st.clauses or [])
            else:
                flat.append(st)
        by_name = {}
        for st in flat:
            if st.__class__ is FnDecl and st.name:
                by_name.setdefault(st.name, []).append(st)
        chosen = set()
        for name, sts in by_name.items():
            def is_fwd(st):
                return st.body is None and "forward" in (st.flags or ())    # `forward fn collide(a Ball, w Wall) Bool`: a method declared early
            if len(sts) < 2 or any((st.body is None and not is_fwd(st)) or st.alias is not None or st.tparams for st in sts):
                continue
            if any(p.type is None or not isinstance(p.name, str) or p.variadic for st in sts for p in st.params or []):
                continue
            keys = [tuple((f"{p.mod} " if p.mod else "") + type_key(p.type) for p in st.params or []) for st in sts]
            defs = [k for st, k in zip(sts, keys) if not is_fwd(st)]
            if defs:
                for st, key in zip(sts, keys):
                    if is_fwd(st) and key not in defs:           # a forward signature must have a definition with the same parameter types
                        self.err(st.line, f"`forward fn {shown_signature(st)}` is never defined: write the function with these parameter types, "
                                          "with its body later in the file")
            if len(defs) < 2 or len(set(defs)) < len(defs):
                continue                           # one definition is an ordinary function (with its forward line, if any); the same parameter types twice is an ordinary duplicate
            for st, key in zip(sts, keys):
                st.name = f"{name}<{', '.join(key)}>"       # a forward signature gets the name of its definition, so the two are one method
                if not is_fwd(st):
                    self.overloads.setdefault(name, []).append(st)
                chosen.add(id(st))
            for st, key in zip(sts, keys):
                if is_fwd(st) and key in defs:
                    d = next(x for x, k in zip(sts, keys) if k == key and not is_fwd(x))
                    if tshow(self.ty_of_type(st.ret)) != tshow(self.ty_of_type(d.ret)):
                        self.err(d.line, f"`{name}({', '.join(key)})` is declared `{type_key(st.ret) if st.ret is not None else '()'}` by its `forward fn` (line {st.line}), but defined here as `{type_key(d.ret) if d.ret is not None else '()'}`")
        if self.overloads:
            out = []
            for st in prog.stmts:
                if st.__class__ is FnGroup and st.clauses and all(id(c) in chosen for c in st.clauses):
                    out.extend(st.clauses)          # the overloads of a group: each clause is its own declaration now
                else:
                    out.append(st)
            prog.stmts[:] = out


    def param_fits(self, ptype, t):
        """Whether an argument of type `t` is exactly a parameter's type. A scalar is compared by its name and width, since the
        checker's type of an `Int8` parameter is plain `Int`; anything else by the checker's own type."""
        key = type_key(ptype)
        if key in self.SCALAR_PARAMS:
            arg = t.wt if isinstance(t, tys.Sized) else t if isinstance(t, str) else None
            return arg == key or (key == "Float" and arg == "Double")
        pt = self.ty_of_type(ptype)
        return pt is None or tshow(pt) == tshow(t)

    def literal_type(self, a):
        """The type of a literal argument whose type the checker does not know: its default type (`1` is an `Int`)."""
        x = a.expr if hasattr(a, "expr") else None
        for cls, t in ((IntLit, "Int"), (FloatLit, "Float"), (StrLit, "String"), (CharLit, "Char"), (BoolLit, "Bool")):
            if x.__class__ is cls:
                return t
        return None

    def member_type(self, m):
        """The checker's type of a union member, given by its name."""
        return ("named", m) if (m in self.tuples or m in self.enums) else m

    def is_union_t(self, t):
        return t.__class__ is tuple and len(t) > 1 and t[0] == "unionv"

    def any_keys(self, t):
        """The interfaces of an `any A[X] + B` type as written, with their arguments (`Get[Int]`), or None."""
        names = self.any_names(t)
        if names is None:
            return None
        return tuple(type_key(x) for x in [t.iface] + list(t.also or []))

    def any_members(self, t):
        """The program's types that implement every interface of an `any A + B` type, sorted; None when t is not such a type."""
        if not (t.__class__ is tuple and len(t) > 1 and t[0] == "any" and t[1]):
            return None
        keys = t[3] if len(t) > 3 else t[1]
        types = set(self.impls) | set(self.impl_keys)
        return sorted(tn for tn in types if self.implements_all(tn, keys))

    def arg_members(self, t):
        """The types an argument of this type can hold, one per method it can reach: a union's members, an `any I`'s implementing
        types; None when the argument has one type."""
        if self.is_union_t(t):
            return t[1].split(" | ")
        return self.any_members(t)

    def implements_all(self, t, names):
        """Whether the concrete type t (a name, or ("named", name)) implements every interface in names, each written with its
        arguments where it has them (`Get[Int]`)."""
        nm = t[1] if t.__class__ is tuple else t
        if not isinstance(nm, str):
            return False
        return all(i in self.impls.get(nm, ()) or i in self.impl_keys.get(nm, ()) for i in names)

    def has_union(self, ats):
        return any(self.arg_members(t) is not None for t, _c in ats)

    def call_entries(self, args, types, piped=None, trailing=None):
        """The entries of one overloaded call, in argument order: a piped value first (or at a `&` placeholder), then each
        argument with its label and mode, then the trailing function. `types` is each argument's type, None when unknown."""
        ph = [i for i, a in enumerate(args) if a.expr.__class__ in (PH, Slot)] if piped is not None else []
        ents = []
        if piped is not None and not ph:
            ents.append(_Entry(None, None, piped))
        for i, a in enumerate(args):
            t = piped if (ph and i == ph[0]) else types[i]
            ents.append(_Entry(a.label, a.mod, t if t is not None else self.literal_type(a)))
        if trailing is not None:
            ents.append(_Entry(None, None, None, len(trailing.params or []) if trailing.__class__ is Lambda else -1, True))
        return ents

    def bind_args(self, fd, ents):
        """The parameter index each entry fills in `fd`, or None when the entries do not fill its parameters exactly. Positional
        entries fill the leading parameters in order, a labeled entry the parameter of its name, and the trailing function the one
        parameter left over. A `ref` or `move` argument must meet a parameter with the same mode."""
        ps = fd.params or []
        if len(ps) != len(ents):
            return None
        idx = [None] * len(ents)
        k = 0
        for i, e in enumerate(ents):
            if e.label is None and not e.trail:
                idx[i] = k
                k += 1
        taken = {j for j in idx if j is not None}
        for i, e in enumerate(ents):
            if e.label is not None:
                js = [j for j, p in enumerate(ps) if p.name == e.label]
                if len(js) != 1 or js[0] in taken:
                    return None
                idx[i] = js[0]
                taken.add(js[0])
        for i, e in enumerate(ents):
            if e.trail:
                rest = [j for j in range(len(ps)) if j not in taken]
                if len(rest) != 1:
                    return None
                idx[i] = rest[0]
                taken.add(rest[0])
        if len(taken) != len(ents):
            return None
        for e, j in zip(ents, idx):
            if (e.mod or None) != (ps[j].mod or None):
                return None
        return idx

    def entry_fits(self, p, e):
        if e.trail:
            pt = self.ty_of_type(p.type)
            return pt.__class__ is tuple and len(pt) > 1 and pt[0] == "fn" and (e.arity == -1 or len(pt[1]) == e.arity)
        if e.t is None:
            return True
        keys = self.any_keys(p.type) if p.type.__class__ is TAny else None
        if keys is not None:
            return self.implements_all(e.t, keys)           # an `any I` parameter takes every type that implements I
        return self.param_fits(p.type, e.t)

    def most_specific(self, fits):
        def pos_narrower(x, y):
            if tshow(self.ty_of_type(x.type)) == tshow(self.ty_of_type(y.type)):
                return True
            keys = self.any_keys(y.type) if y.type.__class__ is TAny else None
            if keys is not None and x.type.__class__ is not TAny:
                return self.implements_all(type_key(x.type), keys)      # a concrete type is narrower than an `any I` it implements
            if x.type.__class__ is TAny and y.type.__class__ is not TAny:
                return False                                            # and an `any I` is never narrower than a concrete type
            return tys.compatible(self.ty_of_type(y.type), self.ty_of_type(x.type))

        def narrower(a, b):
            return all(pos_narrower(x, y) for x, y in zip(a.params, b.params))
        best = [fd for fd in fits if all(fd is o or narrower(fd, o) for o in fits)]
        return best[0] if len(best) == 1 else None

    def fitting(self, name, ents):
        """(the methods of `name` that take these entries, the most specific of them or None). No error is reported here."""
        fits = []
        for fd in self.overloads[name]:
            idx = self.bind_args(fd, ents)
            if idx is not None and all(self.entry_fits(fd.params[j], e) for e, j in zip(ents, idx)):
                fits.append(fd)
        return fits, (self.most_specific(fits) if fits else None)

    def shown_arg(self, t):
        """An argument's type as the program writes it: a union's members, an `any I`, or the checker's own name."""
        if self.is_union_t(t):
            return t[1]
        if t.__class__ is tuple and len(t) > 1 and t[0] == "any" and t[1]:
            return "any " + " + ".join(t[3] if len(t) > 3 else t[1])
        return tshow(t) if t is not None else "?"

    def shown_entry(self, e):
        if e.trail:
            return "function"
        s = tshow(e.t) if e.t is not None else "?"
        return f"{e.label}: {s}" if e.label is not None else s

    def union_dispatch(self, n, name, args, ats, sc):
        """A call of an overloaded name with a union-typed argument: every combination of the union's members must have a method.
        The call becomes nested `when`s, one per union argument, narrowing each to its member, and each leaf calls the method for
        that combination, with the same labels, modes and trailing function. Returns the call's type, or None when no argument is a union."""
        opts = [self.arg_members(t) for t, _c in ats]
        if not any(o is not None for o in opts) or len(opts) != len(args):
            return None
        upos = [i for i, o in enumerate(opts) if o is not None]
        missing = None
        for combo in itertools.product(*[opts[i] if opts[i] is not None else [None] for i in range(len(args))]):
            types = [(self.member_type(m) if m is not None else ats[i][0]) for i, m in enumerate(combo)]
            _fits, best = self.fitting(name, self.call_entries(args, types, None, n.trailing))
            if best is None:
                missing = (combo, types)
                break
        if missing is not None:
            combo, types = missing
            shown = ", ".join(tshow(t) if t is not None else "?" for t in types)
            who = ", ".join(f"argument {i + 1} is {self.shown_arg(ats[i][0])}" for i in range(len(args)))
            self.err(n.line, f"`{name}(...)` at this line can reach ({shown}), which has no method: " + who
                     + f"\n  add a method for ({shown}), or narrow the union argument with `when` first")
            return None, None
        bind = {i: f"dispatch_u{i}" for i in upos}

        def build(k, chosen):
            if k == len(upos):
                types = [(self.member_type(chosen[i]) if i in chosen else ats[i][0]) for i in range(len(args))]
                _fits, fd = self.fitting(name, self.call_entries(args, types, None, n.trailing))
                leaf_args = [Arg(args[i].label, Name(bind[i], line=n.line) if i in bind else copy.deepcopy(args[i].expr),
                                 args[i].mod, line=n.line) for i in range(len(args))]
                trail = copy.deepcopy(n.trailing) if n.trailing is not None else None
                return Call(Name(fd.name, line=n.line), leaf_args, trail, None, None, None, None, line=n.line)
            i = upos[k]
            arms = []
            for m in opts[i]:
                arms.append(Arm([PAs(bind[i], PCon([m], []), line=n.line)], None, build(k + 1, {**chosen, i: m}), line=n.line))
            if self.any_members(ats[i][0]) is not None:
                arms.append(Arm([PWild(line=n.line)], None, TodoE(None, line=n.line), line=n.line))     # every type that can be held has an arm above
            return WhenE(Name(tmps[i], line=n.line), arms, line=n.line)
        # Each union argument is copied to a temporary first, so narrowing one (`when` arms) cannot change the type another
        # `when` sees when the same variable is passed twice, as in `collide(s, s)`.
        tmps = {i: f"dispatch_src{i}" for i in upos}
        tree = build(0, {})
        pre = [Assign(PBind(tmps[i], line=n.line), copy.deepcopy(args[i].expr), None, "=", None, line=n.line) for i in upos]
        tree = Block(pre + [ExprStmt(tree, line=n.line)], line=n.line)
        n.dispatch = tree                       # the interpreter runs this instead of the call
        return self.ev(tree, sc)[0], None

    def pick_overload(self, name, n, args, ats, piped=None, trailing=None):
        """The overload of `name` that a call runs, or None (an error is reported). A piped value goes to a `&` placeholder, or in
        front; labeled arguments go to the parameters of those names; `ref`/`move` must match the parameter's mode; a trailing
        function is the last argument. An argument fits a parameter of the same type (exactly: a literal `Int` does not fit an
        `Int8` parameter, so `f(1, 2)` is not ambiguous between `Int` and `Int8`)."""
        ents = self.call_entries(args, [t for t, _c in ats], piped, trailing)
        fits, best = self.fitting(name, ents)
        shown = ", ".join(self.shown_entry(e) for e in ents)
        if not fits:
            lines = "".join(f"\n    {shown_name(fd.name)}   line {fd.line}" for fd in self.overloads[name])
            self.err(n.line, f"no method of `{name}` takes ({shown})\n  methods of `{name}`:{lines}\n  add a method for ({shown}), or pass a different type")
            return None
        if best is None:
            lines = "".join(f"\n    {shown_name(fd.name)}   line {fd.line}" for fd in fits[:2])
            self.err(n.line, f"`{name}` is ambiguous for ({shown}): these methods fit equally well:{lines}\n  add a method for the exact types to settle it, or narrow one of them")
            return None
        return best

    def declare_once(self, st):
        """A type name may be declared once in a program, whether as a tuple, an enum or an alias."""
        seen = self.__dict__.setdefault("collected_types", set())
        if st.name in seen:
            self.err(st.line, f"the type `{st.name}` is declared twice: give one of them another name")
        seen.add(st.name)

    def collect(self, st):
        c = st.__class__
        if c is TupleDecl:
            self.declare_once(st)
            self.tuples[st.name] = st
            self.globals.add(st.name)
            self.check_derivs(st)
        elif c is EnumDecl:
            if st.name == "Option" and self.enums.get("Option") is getattr(self, "prelude_option", None):
                for cn in ("Some", "None"):                       # a program's own `Option` replaces the prelude's, cases and all
                    self.cases.pop(cn, None)
            elif st.name != "Option":
                self.declare_once(st)
            self.enums[st.name] = st
            self.globals.add(st.name)
            self.check_derivs(st)
            if getattr(st, "tparams", None):
                for cs in st.cases or []:
                    self.case_vars(st, cs)                          # reports a one-letter variable the case doesn't declare
            for cs in st.cases or []:
                self.cases.setdefault(cs.name, []).append(st.name)
                self.globals.add(cs.name)
        elif c is FnDecl:
            self.fns[st.name] = [st]
            self.globals.add(st.name)
            if "pattern" in (st.flags or ()):
                self.recs[st.name] = st
        elif c is FnGroup:
            self.fns[st.name] = list(st.clauses or [])
            self.globals.add(st.name)
        elif c is ForeignDecl:
            for hname, closer, _ln in st.handles or []:
                self.handle_types[hname] = closer
                self.globals.add(hname)
            for d in st.fns:
                self.fns[d.name] = [d]
                self.globals.add(d.name)
                self.foreign_ids.add(id(d))
            for d in st.fns:
                if self.handle_ret(d.ret):
                    self.handle_makers.add(d.name)
        elif c is AliasDecl:
            self.declare_once(st)
            self.aliases[st.name] = st
            self.globals.add(st.name)
        elif c is UnitDecl:
            self.declare_unit(st)
        elif c is IfaceDecl:
            self.globals.add(st.name)
            self.ifaces.add(st.name)
            self.iface_decls[st.name] = st
        elif c is ImplDecl:
            iname, tname = _tn(st.iface), _tn(st.target)
            if iname == "Hashable":
                self.err(st.line, "`Hashable` can only be derived: write `deriving eq, hash` in the header of `%s`" % tname)
            for m in st.members or []:
                if m.__class__ is AliasDecl and tname:
                    self.assoc[(tname, m.name)] = m.type          # `type Item = String` in an impl
            if iname and tname:
                if not st.tparams and st.iface.__class__ is TName and st.target.__class__ is TName:
                    full = ".".join(st.target.path)
                    # an interface with type arguments (`Sub[Stamp, Gap]`) may be implemented once for each set of arguments
                    key = (type_key(st.iface), full)
                    seen = self.__dict__.setdefault("impl_seen", set())
                    if key in seen or not st.iface.groups and iname in self.impls.get(full, ()) and "." in full:
                        self.err(st.line, f"`{key[1]}` already implements `{key[0]}`; a second impl would change what existing code means, "
                                          "so delete this one")
                    seen.add(key)
                if getattr(st, "origin", None) is None and st.iface.__class__ is TName and st.target.__class__ is TName:
                    heads = self.__dict__.setdefault("impl_heads", [])
                    mine = (type_key(st.iface), type_key(st.target))
                    for hname, hst in heads:
                        if hname != iname or hst is st:
                            continue
                        if (type_key(hst.iface), type_key(hst.target)) == mine:
                            # the same text: the duplicate check above reports impls without type parameters; a generic one is reported here
                            if st.tparams or hst.tparams:
                                self.err(st.line, f"`{type_key(st.target)}` already implements `{type_key(st.iface)}` (line {hst.line}); a second impl would change what existing code means, so delete this one")
                            continue
                        # the interface and the target share one set of bindings: `impl[E] Eval[E] for Add[E]` vs `impl Eval[Int] for Add[String]` do not overlap
                        if _unifies(TName(["pair"], [[st.iface, st.target]]), TName(["pair"], [[hst.iface, hst.target]]), _tp_names(st), _tp_names(hst)):
                            self.err(st.line, f"`{type_key(st.target)}` implements `{type_key(st.iface)}` here and on line {hst.line}: the two impls overlap, so one of them could never be used; keep one, or make the types different")
                    heads.append((iname, st))
                if getattr(st, "origin", None) is not None:
                    self.add_impl(tname, iname, "blanket", origin=st.origin)
                else:
                    self.add_impl(tname, iname, "explicit", type_key(st.iface) if st.iface.__class__ is TName else None, origin=st.line)
            elif tname:
                g0 = st.target.groups[0][0] if st.target.__class__ is TName and st.target.groups and st.target.groups[0] else None
                if g0.__class__ is TName and g0.path and (g0.path[-1] in self.enums or g0.path[-1] in self.tuples):
                    self.add_impl(g0.path[-1], tname, "explicit")      # `impl Monad[Option]:` is an impl of the constructor `Option`
                # an inherent impl that defines `<` or `==` makes the type Ordered or Equatable
                for m in st.members or []:
                    nm = getattr(m, "name", None)
                    if nm == "<":
                        self.add_impl(tname, "Ordered", "inherent")
                    elif nm == "==":
                        self.add_impl(tname, "Equatable", "inherent")
        elif c is ImportDecl:
            self.globals.add(st.alias or st.pkg[-1])
            from .stdpkg import find_std, gc_only, refusal
            from .values import GC
            if not GC[0] and gc_only(find_std(st.pkg), st.pkg) and not self.has_local_pkg(st.pkg):
                self.err(st.line, refusal(st.pkg))
            for nm in st.names or []:
                self.globals.add(import_pair(nm)[1])
            if st.pkg != ["session"] and self.package_program(st.pkg) is None:
                # the package is missing (reported at the import line): its names are unknown, not "used before defined"
                self.missing_import_names = getattr(self, "missing_import_names", set()) | {import_pair(nm)[1] for nm in st.names or []}
            if st.names is None and st.pkg != ["session"]:
                pkg_stmts = self.package_program(st.pkg)
                if pkg_stmts is not None:
                    decl = set()

                    def bound(pat):                       # the names a pattern binds: `a`, `(a, b)`
                        if pat is None:
                            return
                        if pat.__class__ is PBind:
                            decl.add(pat.name)
                        for item in getattr(pat, "items", None) or []:
                            bound(item[1] if isinstance(item, tuple) and len(item) == 3 else item)
                    for x in pkg_stmts:
                        if getattr(x, "name", None):
                            decl.add(x.name)
                        for c in getattr(x, "cases", None) or []:
                            decl.add(c.name)              # an enum's cases are names the package exports too
                        if x.__class__ is Assign:         # `export greeting = "hi"`, `export times2 = util.twice`
                            for t in (x.targets if isinstance(x.targets, list) else [x.targets]):
                                bound(t)
                    self.__dict__.setdefault("pkg_decl_names", {})[st.alias or st.pkg[-1]] = decl
            self.import_signatures(st)
        elif c is UsingDecl:
            if st.name:
                self.globals.add(st.name)
                self.top_using_names.add(st.name)
        elif c is Assign:
            for nm in self.pat_names(st.targets):
                self.globals.add(nm)
