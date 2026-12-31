"""Static bound on the call frames a fiber can use: the compile-time half of the [fibers] stack limit.

The run-time check adds each frame to the fiber's `stack` counter as the call happens. This module bounds the same
total before the program runs, for the calls it can see: a function's bound is its own frame (layout.frame_total,
the same number the run-time check uses) plus the largest bound of anything it calls, one call at a time.

It stays sound by refusing to guess. A function with a call it cannot resolve (a function value in a local or
parameter, a method, a nested function, a recursive cycle) has no bound, and the run-time check covers it.
A bound is never an underestimate, so a refusal is always a real overflow on some path.
Go targets run on their own fiber, so they are roots rather than callees of the function that starts them.
"""
from .ast import Name, GenApp, Field, FnDecl, RunE, Call, Lambda


def _walk(node):
    """Every node under `node`, depth first, without entering a `go` target (it is walked as a root instead)."""
    if isinstance(node, (list, tuple)):
        for x in node:
            yield from _walk(x)
        return
    if not hasattr(node, "_fields"):
        return
    yield node
    if node.__class__ is RunE:
        return
    for f in node._fields:
        yield from _walk(getattr(node, f, None))


def _run_targets(node):
    """The `go` targets under `node`, found anywhere, including nested ones."""
    out = []
    for n in _walk(node):
        if n.__class__ is RunE:
            out.append(n.target)
    return out


class _Graph:
    def __init__(self, I, prog):
        self.I = I
        self.uniq = {}
        self.all_names = set()
        counts = {}
        for n in _walk(prog.stmts):
            if n.__class__ is FnDecl:
                self.all_names.add(n.name)
        for st in prog.stmts:
            if st.__class__ is FnDecl:
                counts[st.name] = counts.get(st.name, 0) + 1
                self.uniq[st.name] = st
        self.uniq = {k: v for k, v in self.uniq.items() if counts[k] == 1 and not v.tparams}
        # a call of a function value can reach any function of its arity: each top-level one, unless a lambda or a
        # method of that arity could be the value, which the bound does not follow (so the call stays unknown)
        self.lam_arities = set()
        self.other_arities = set()
        top_ids = {id(v) for v in self.uniq.values()}
        for n in _walk(prog.stmts):
            if n.__class__ is Lambda:
                self.lam_arities.add(len(n.params or []))
            elif n.__class__ is FnDecl and id(n) not in top_ids:
                self.other_arities.add(len(n.params or []))
        self.value_fns = {}
        for name, fd in self.uniq.items():
            if any(getattr(p, "variadic", False) or getattr(p, "default", None) is not None for p in fd.params or []):
                continue
            self.value_fns.setdefault(len(fd.params or []), set()).add(name)
        self.edges = {}            # name -> (callee names, unknown?)
        self.roots = set()
        self.memo = {}
        self.visiting = set()

    def scan_body(self, fd):
        """Callees of one function, and whether it has a call the bound cannot follow."""
        local = {p.name for p in fd.params or [] if getattr(p, "name", None)} | set(fd.locals or [])
        callees, unknown = set(), False
        stack = [fd.body]
        while stack:
            node = stack.pop()
            if isinstance(node, (list, tuple)):
                stack.extend(node)
                continue
            if not hasattr(node, "_fields"):
                continue
            if node.__class__ is RunE:
                self.roots.update(self.names_in(node.target))
                continue
            if node.__class__ is FnDecl:
                unknown = True                      # a nested function: its calls are not followed here
            elif node.__class__ is Name:
                if node.name in self.uniq and node.name not in local:
                    callees.add(node.name)          # a call, or a reference that a builtin may call later
            elif node.__class__ is Field and node.name in self.all_names:
                unknown = True                      # a method or field that might be a function
            elif node.__class__ is GenApp and node.base.__class__ is Name and node.base.name in local:
                unknown = True
            elif node.__class__ is Call and node.fn.__class__ is Name and node.fn.name in local:
                n_args = len(node.args or [])       # a call of a function value: any function of its arity may run
                if n_args in self.lam_arities or n_args in self.other_arities:
                    unknown = True
                else:
                    callees |= self.value_fns.get(n_args, set())
            stack.extend(getattr(node, f, None) for f in node._fields)
        return callees, unknown

    def names_in(self, node):
        """Top-level function names a root expression refers to (the `go` target)."""
        out = set()
        for n in _walk(node):
            if n.__class__ is Name and n.name in self.uniq:
                out.add(n.name)
        return out

    def edge(self, name):
        if name not in self.edges:
            self.edges[name] = self.scan_body(self.uniq[name])
        return self.edges[name]

    def bound(self, name):
        """Bytes of call frames one call of `name` can use, or None when that is not known."""
        if name in self.memo:
            return self.memo[name]
        if name in self.visiting:
            return None                             # a recursive cycle: no static bound
        self.visiting.add(name)
        try:
            callees, unknown = self.edge(name)
            b = self.I.frame_size(self.uniq[name])
            if unknown:
                result = None
            else:
                best = 0
                result = b
                for c in sorted(callees):
                    cb = self.bound(c)
                    if cb is None:
                        result = None
                        break
                    best = max(best, cb)
                if result is not None:
                    result = b + best
            self.memo[name] = result
            return result
        finally:
            self.visiting.discard(name)

    def reach(self, starts):
        seen, todo = set(), list(starts)
        while todo:
            nm = todo.pop()
            if nm in seen or nm not in self.uniq:
                continue
            seen.add(nm)
            callees, _ = self.edge(nm)
            todo.extend(callees)
        return seen


def static_stack_errors(I, prog):
    """(line, message) for each function that a fiber can reach with a bound over the [fibers] stack limit."""
    limit = I.stack_limit
    if limit is None:
        return []
    g = _Graph(I, prog)
    # roots: the top-level code, and every `go` target anywhere
    top = [st for st in prog.stmts if st.__class__ is not FnDecl]
    starts = set()
    for st in top:
        starts |= g.names_in(st)
    for n in _walk(prog.stmts):
        if n.__class__ is RunE:
            starts |= g.names_in(n.target)
    starts |= g.roots
    errs = []
    for nm in sorted(g.reach(starts)):
        b = g.bound(nm)
        if b is not None and b > limit:
            fd = g.uniq[nm]
            errs.append((fd.line, f"`{nm}` can use up to {b:,} bytes of call frames on one fiber, "
                                  f"but the [fibers] stack is {limit:,} bytes"))
    return errs
