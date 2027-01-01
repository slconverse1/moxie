"""Which `move` parameters a function may update in place (GC off).

A `move` parameter is unshared: the caller gave it up. Its body may write it in place only if the body uses the name
for nothing else: index writes `a(k) = v` (with the key and value not mentioning `a`), and the final value `a`. Any
other use (a read, a rebinding, a capture in a closure, a call that passes it on) makes the body copy instead."""
from .ast import N as _N, Name as _Name, Call as _Call, Assign as _Assign, PBind as _PBind, PPlace as _PPlace, ExprStmt as _ExprStmt, Block as _Block

_CACHE = {}


def _fields(node):
    return getattr(node, "_fields", ())


def _count(node, name):
    """How many Name nodes for `name` occur under `node`."""
    if isinstance(node, _N):
        n = 1 if node.__class__ is _Name and node.name == name else 0
        return n + sum(_count(getattr(node, f, None), name) for f in _fields(node))
    if isinstance(node, (list, tuple)):
        return sum(_count(x, name) for x in node)
    return 0


def _walk_assigns(node, out):
    if isinstance(node, _N):
        if node.__class__ is _Assign:
            out.append(node)
        for f in _fields(node):
            _walk_assigns(getattr(node, f, None), out)
    elif isinstance(node, (list, tuple)):
        for x in node:
            _walk_assigns(x, out)
    return out


def _owned_ok(body, name):
    total = _count(body, name)
    allowed = 0
    for a in _walk_assigns(body, []):
        targets = a.targets if isinstance(a.targets, list) else [a.targets]
        for t in targets:
            if t.__class__ is _PPlace:
                t = t.expr
            if t.__class__ is _PBind and t.name == name:
                return False                                     # rebinding the parameter
            if t.__class__ is _Call and t.fn.__class__ is _Name and t.fn.name == name:
                # the write: its key and value must not read the collection
                if _count(t.args, name) or _count(a.value, name):
                    return False
                allowed += 1
    stmts = body.stmts if body.__class__ is _Block else []
    if stmts and stmts[-1].__class__ is _ExprStmt and stmts[-1].e.__class__ is _Name and stmts[-1].e.name == name:
        allowed += 1
    return total == allowed


def owned_move_params(fd):
    """The names of `fd`'s `move` parameters whose bodies only write them in place (cached per function)."""
    key = id(fd)
    if key not in _CACHE:
        names = [p.name for p in fd.params or [] if p.mod == "move" and p.name]
        _CACHE[key] = frozenset(n for n in names if _owned_ok(fd.body, n))
    return _CACHE[key]
