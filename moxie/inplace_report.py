"""The in-place update report (GC off): `moxie check --report`.

For each rebinding update `x = set(x, ...)`, `x = unwrap(put(x, ...))`, `x = remove(x, ...)` or `x = x + ...`, in a function
body or at the top level of a program (including inside `if`, `for`, `when` and other blocks), the report says whether the
run time updates it in place, and when it copies, the reasons:

  - `x` is a parameter (the caller may still use the value), and no earlier top-level update of `x` has made a private copy;
  - an earlier use gave the value to another name, borrowed it as a slice, captured it in a closure, or passed it to a
    call whose parameter keeps it; or such a use sits in a loop that also holds the update (the next pass sees it);
  - the update's index or value reads the array;
  - a function body uses the name, for a top-level update.

A call that passes the name to a parameter the callee only reads (indexing, `len`, `println`, passing it on to another
such parameter) does not count as sharing. The callee table is computed over the whole program, as a fixed point, so a
recursive callee that only reads its argument is also recognised.

The analysis is conservative: when it cannot tell, it counts a use as sharing, so the report may say "copies" where the
run-time update would not copy. It never says "in place" for a value that another name may still hold.
"""
from .ast import N as _N, Name as _Name, Call as _Call, Assign as _Assign, FnDecl as _FnDecl, Block as _Block, Binary as _Binary

LOOPS = ("ForE", "WhileE", "ForM", "CompE", "ForAll")
READ_BUILTINS = {"println", "print", "len", "contains"}   # read their arguments and keep nothing
OWN_BUILTINS = {"set", "put", "remove"}                   # the first argument is read; the result is a new collection

# Which types the run time updates in place for each form, with GC off (see places.py _inplace_set). A List set writes
# in place only when no other version shares its buffer, and a shaped Array copies.
_BY_TYPE = {
    "set": ("an Array (not a shaped one), a List (unless another version shares its buffer), or a Dict",
            "a Set or a DLList"),
    "put": ("a Dict or a Set", "a List or a DLList"),
    "remove": ("a Dict or a Set", "a List, an Array or a DLList"),
}


def _fields(node):
    return getattr(node, "_fields", ())


def _update_call(st):
    """(name, kind, call) for an update statement `a = set(a, ...)`, `a = unwrap(put(a, ...))`, `a = remove(a, ...)` or
    `a = a + ...`; the call is the Binary for `+`. None for any other statement."""
    if st.__class__ is not _Assign or st.op != "=" or st.targets.__class__.__name__ != "PBind":
        return None
    c = st.value
    if c.__class__ is _Binary and c.op == "+" and c.l.__class__ is _Name and c.l.name == st.targets.name:
        return st.targets.name, "append", c
    if c.__class__ is _Call and c.fn.__class__ is _Name and c.fn.name == "unwrap" and len(c.args or []) == 1 \
            and c.args[0].expr.__class__ is _Call:
        c = c.args[0].expr
        if c.fn.__class__ is not _Name or c.fn.name != "put":
            return None
    elif c.__class__ is not _Call or c.fn.__class__ is not _Name or c.fn.name not in ("set", "remove"):
        return None
    if c.fn.__class__ is not _Name or not c.args or c.args[0].expr.__class__ is not _Name:
        return None
    if c.args[0].expr.name != st.targets.name:
        return None
    return st.targets.name, c.fn.name, c


def _mentions(node, name):
    """True when a Name for `name` occurs anywhere under `node`."""
    if isinstance(node, _N):
        if node.__class__ is _Name and node.name == name:
            return True
        return any(_mentions(getattr(node, f, None), name) for f in _fields(node))
    if isinstance(node, (list, tuple)):
        return any(_mentions(x, name) for x in node)
    return False


def _names_in(node, out):
    """Every name that occurs under `node`, into `out`."""
    if isinstance(node, _N):
        if node.__class__ is _Name:
            out.add(node.name)
        for f in _fields(node):
            _names_in(getattr(node, f, None), out)
    elif isinstance(node, (list, tuple)):
        for x in node:
            _names_in(x, out)
    return out


class _Walk:
    """Walks a body in source order. It records every use of a name as an event (read or escape), with the loops that
    contain it, and every rebinding update with the span of its own uses."""

    def __init__(self, table):
        self.table = table            # function name -> set of argument positions the callee only reads
        self.events = []              # (seq, name, kind, line, loops); kind: 'read' or 'escape'
        self.updates = []
        self.seq = 0
        self.top = 0                  # index of the top-level statement being walked

    def _tick(self):
        self.seq += 1
        return self.seq

    def _event(self, name, kind, line, loops):
        self.events.append((self._tick(), name, kind, line, loops))

    def walk(self, node, loops, escape_all):
        if isinstance(node, (list, tuple)):
            for x in node:
                self.walk(x, loops, escape_all)
            return
        if not isinstance(node, _N):
            return
        cls = node.__class__.__name__
        line = getattr(node, "line", 0)
        if cls == "Name":
            self._event(node.name, "escape", line, loops)
            return
        if cls == "Assign" and not escape_all:
            u = _update_call(node)
            if u is not None:
                start = self.seq + 1
                call = u[2]
                if call.__class__ is _Binary:
                    self.walk(call.r, loops, escape_all)
                else:
                    for a in (call.args or [])[1:]:
                        self.walk(a.expr, loops, escape_all)
                self.updates.append({"name": u[0], "kind": u[1], "line": line, "start": start, "end": self.seq,
                                     "loops": loops, "top": self.top,
                                     "direct": node is self._stmts[self.top]})
                return
        if cls == "Call" and not escape_all:
            fn = node.fn
            args = node.args or []
            if fn.__class__ is _Name:
                f = fn.name
                if f in OWN_BUILTINS and args and args[0].expr.__class__ is _Name:
                    first = args[0].expr.name
                    kind = "escape" if any(_mentions(a.expr, first) for a in args[1:]) else "read"
                    self._event(first, kind, line, loops)
                    for a in args[1:]:
                        self.walk(a.expr, loops, escape_all)
                    return
                if f in READ_BUILTINS or f in self.table:
                    positions = self.table.get(f, set())
                    for j, a in enumerate(args):
                        if a.expr.__class__ is _Name:
                            kind = "read" if (f in READ_BUILTINS or j in positions) else "escape"
                            self._event(a.expr.name, kind, line, loops)
                        else:
                            self.walk(a.expr, loops, escape_all)
                    return
                # an index read `a(i)`, or a slice `a(i..j)`, of a value named f
                ranged = any(a.expr.__class__.__name__ == "RangeE" for a in args)
                self._event(f, "escape" if ranged else "read", line, loops)
            else:
                self.walk(fn, loops, escape_all)
            for a in args:
                self.walk(a.expr, loops, escape_all)
            return
        if cls in ("Lambda", "FnDecl"):
            # a closure or a nested function captures what it names: every name it uses is shared
            self.walk(getattr(node, "body", None), loops, True)
            return
        if cls in LOOPS:
            inner = loops + (id(node),)               # the body repeats; the else clause runs once, after the loop
            for f in _fields(node):
                self.walk(getattr(node, f, None), loops if f == "else_" else inner, escape_all)
            return
        for f in _fields(node):
            self.walk(getattr(node, f, None), loops, escape_all)

    def run(self, stmts):
        self._stmts = stmts
        for idx, st in enumerate(stmts):
            self.top = idx
            self.walk(st, (), False)


def _callee_table(fds):
    """For each function with one definition: the argument positions its body only reads (a fixed point over the program).
    A parameter that is used in any other way is removed from the table."""
    count = {}
    for fd in fds:
        count[fd.name] = count.get(fd.name, 0) + 1
    table = {fd.name: set(range(len(fd.params or []))) for fd in fds if count[fd.name] == 1}
    changed = True
    while changed:
        changed = False
        for fd in fds:
            if count[fd.name] != 1 or fd.body.__class__ is not _Block:
                continue
            names = [p.name for p in (fd.params or [])]
            w = _Walk(table)
            w.run(fd.body.stmts)
            for j, p in enumerate(names):
                if j in table[fd.name] and any(kind == "escape" and nm == p for _, nm, kind, _, _ in w.events):
                    table[fd.name].discard(j)
                    changed = True
    return table


def _all_fns(stmts, out):
    for st in stmts:
        if st.__class__ is _FnDecl:
            out.append(st)
            if st.body is not None and st.body.__class__ is _Block:
                _all_fns(st.body.stmts, out)
    return out


def _report_body(stmts, params, file, table, global_names):
    w = _Walk(table)
    w.run(stmts)
    lines = []
    for u in w.updates:
        reasons = []
        if u["name"] in params and not any(
                v["direct"] and v["name"] == u["name"] and v["top"] < u["top"] for v in w.updates):
            reasons.append(f"'{u['name']}' is a parameter, and the caller may still use the value")
        if u["name"] in global_names:
            reasons.append(f"'{u['name']}' is used by a function, which may run at any time")
        outside = [(seq, line, loops) for seq, nm, kind, line, loops in w.events
                   if nm == u["name"] and kind == "escape" and not (u["start"] <= seq <= u["end"])]
        before = [line for seq, line, loops in outside if seq < u["start"]]
        in_loop = [line for seq, line, loops in outside if set(loops) & set(u["loops"])]
        if before:
            reasons.append(f"'{u['name']}' was shared earlier (line {min(before)})")
        elif in_loop:
            reasons.append(f"'{u['name']}' is shared in the loop (line {min(in_loop)})")
        if any(nm == u["name"] and u["start"] <= seq <= u["end"] for seq, nm, _, _, _ in w.events):
            reasons.append("the index or the value reads the array")
        if reasons:
            lines.append((u["line"], f"{file}:{u['line']}: copies: " + "; ".join(reasons)))
            continue
        if u["kind"] == "append":
            note = " (a List appends in place only when it has room; a full one copies, unless its capacity was written, when it aborts)"
            lines.append((u["line"], f"{file}:{u['line']}: in place: {u['name']} = {u['name']} + x{note}"))
        else:
            # the report cannot tell the types apart, so it names which ones update in place and which copy
            ins, outs = _BY_TYPE[u["kind"]]
            lines.append((u["line"], f"{file}:{u['line']}: in place for {ins}; {outs} copies: {u['name']} = {u['kind']}({u['name']}, ...)"))
    return lines


def report_lines(prog, file):
    """Report lines for the top level of the program and for every function, nested ones too (GC off), in source order."""
    fds = _all_fns(prog.stmts, [])
    table = _callee_table(fds)
    global_names = set()
    for fd in fds:
        _names_in(fd.body, global_names)
    out = _report_body(prog.stmts, set(), file, table, global_names)
    for fd in fds:
        if fd.body.__class__ is not _Block:
            continue
        params = {p.name for p in (fd.params or [])}
        out.extend(_report_body(fd.body.stmts, params, file, table, set()))
    out.sort(key=lambda item: item[0])
    return [text for _, text in out]
