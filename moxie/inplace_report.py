"""The in-place update report (GC off), step 1.

For each function body, the report looks at the statements directly in the body (not inside `if`, `for`, `when`
or a closure) and finds each rebinding update `a = set(a, i, v)`. An update is reported as in place when nothing
else can still hold the array; otherwise the report gives the reasons it copies, as the spec lists them:

  - `a` is a parameter (the caller may still use the value), and it has not been updated yet;
  - an earlier statement gave the value to another name, passed it to a call, or borrowed it as a slice;
  - the index or the value read the array.

The analysis is conservative: when it cannot tell, it counts a use as an alias, so the report may say "copies"
where the run-time update would not copy. It never says "in place" for an array that is shared.
"""
from .ast import N, Name, Call, Assign, FnDecl, Block, Binary


def _fields(node):
    return getattr(node, "_fields", ())


def _uses(node, name):
    """How each occurrence of `name` under `node` is used: a list of 'index', 'slice', 'own' or 'alias'."""
    out = []
    _visit(node, name, out)
    return out


def _visit(node, name, out):
    if isinstance(node, N):
        cls = node.__class__.__name__
        if cls == "Name" and node.name == name:
            out.append("alias")          # a bare occurrence not handled by a parent below
            return
        if cls == "Call":
            fn = node.fn
            if fn.__class__ is Name and fn.name == name:
                ranged = any(a.expr.__class__.__name__ == "RangeE" for a in node.args or [])
                out.append("slice" if ranged else "index")
                for a in node.args or []:
                    _visit(a.expr, name, out)
                return
            if fn.__class__ is Name and fn.name == "set" and node.args and node.args[0].expr.__class__ is Name \
                    and node.args[0].expr.name == name:
                out.append("own")        # the first argument of `set(name, ...)` is the array being updated
                for a in node.args[1:]:
                    _visit(a.expr, name, out)
                return
        for f in _fields(node):
            _visit(getattr(node, f, None), name, out)
    elif isinstance(node, (list, tuple)):
        for x in node:
            _visit(x, name, out)


def _update_call(st):
    """(name, kind, call) for an update statement `a = set(a, ...)`, `a = unwrap(put(a, ...))` or `a = remove(a, ...)`."""
    if st.__class__ is not Assign or st.op != "=" or st.targets.__class__.__name__ != "PBind":
        return None
    c = st.value
    if c.__class__ is Binary and c.op == "+" and c.l.__class__ is Name and c.l.name == st.targets.name:
        return st.targets.name, "append", c
    if c.__class__ is Call and c.fn.__class__ is Name and c.fn.name == "unwrap" and len(c.args or []) == 1 \
            and c.args[0].expr.__class__ is Call:
        c = c.args[0].expr
        if c.fn.__class__ is not Name or c.fn.name != "put":
            return None
    elif c.__class__ is not Call or c.fn.__class__ is not Name or c.fn.name not in ("set", "remove"):
        return None
    if c.fn.__class__ is not Name or not c.args or c.args[0].expr.__class__ is not Name:
        return None
    if c.args[0].expr.name != st.targets.name:
        return None
    return st.targets.name, c.fn.name, c


def _rebinding(st):
    u = _update_call(st)
    return None if u is None else u[0]


def _body_reports(fd, file):
    lines = []
    body = fd.body
    stmts = body.stmts if body is not None and body.__class__ is Block else []
    params = {p.name for p in (fd.params or [])}
    updated = set()
    for k, st in enumerate(stmts):
        name = _rebinding(st)
        if name is None:
            continue
        reasons = []
        if name in params and name not in updated:
            reasons.append(f"'{name}' is a parameter, and the caller may still use the value")
        for j in range(k):
            if _rebinding(stmts[j]) == name:
                continue
            kinds = _uses(stmts[j], name)
            if "alias" in kinds or "slice" in kinds:
                reasons.append(f"'{name}' was shared earlier (line {getattr(stmts[j], 'line', 0)})")
                break
        call = _update_call(st)[2]
        operands = [call.r] if call.__class__ is Binary else [a.expr for a in call.args[1:]]
        if any(_uses(a, name) for a in operands):
            reasons.append("the index or the value reads the array")
        line = getattr(st, "line", 0)
        if reasons:
            lines.append(f"{file}:{line}: copies: " + "; ".join(reasons))
        else:
            kind = _update_call(st)[1]
            if kind == "append":
                note = " (a List appends in place only when it has room; a full one copies, unless its capacity was written, when it aborts)"
                lines.append(f"{file}:{line}: in place: {name} = {name} + x{note}")
            else:
                # the report cannot tell the types apart, so it names which ones update in place and which copy
                ins, outs = _BY_TYPE[kind]
                lines.append(f"{file}:{line}: in place for {ins}; {outs} copies: {name} = {kind}({name}, ...)")
        updated.add(name)
    return lines


# Which types the run time updates in place for each form, with GC off (see places.py _inplace_set). A List set writes
# in place only when no other version shares its buffer, and a shaped Array copies.
_BY_TYPE = {
    "set": ("an Array (not a shaped one), a List (unless another version shares its buffer), or a Dict",
            "a Set or a DLList"),
    "put": ("a Dict or a Set", "a List or a DLList"),
    "remove": ("a Dict or a Set", "a List, an Array or a DLList"),
}


def _fn_decls(stmts):
    for st in stmts:
        if st.__class__ is FnDecl:
            yield st
            if st.body is not None and st.body.__class__ is Block:
                yield from _fn_decls(st.body.stmts)


def report_lines(prog, file):
    """Report lines for every function in the program, top level and nested (GC off)."""
    out = []
    for fd in _fn_decls(prog.stmts):
        out.extend(_body_reports(fd, file))
    return out
