"""A WebAssembly backend for moxie, first spike (INTERPRETER.md, Plan B). It compiles a small subset of a checked program to a
WebAssembly binary: top-level functions whose parameters and result are `Int` (64-bit), with `+ - * / %`, comparisons, `and`,
`or`, `not`, unary minus, `if ... then ... else`, calls of other such functions (recursion included), and top-level
`println(e)` of an `Int` expression. Anything else raises `Unsupported` rather than being compiled wrongly.

The binary is written here directly (no assembler is needed); `moxie/wasm/run.js` runs it under Node. Integer division and
remainder trap in WebAssembly, where moxie aborts; `Int` overflow wraps, where moxie's checked arithmetic aborts. Both are gaps
the spike does not hide: `tests/run_wasm.py` only compares programs that avoid them."""
from ..ast import (Block, ExprStmt, FnDecl, IfE, Binary, Unary, Name, IntLit, Call, AndE, OrE, TName, Arg)


class Unsupported(Exception):
    """A construct the spike does not compile yet."""


# ---------------------------------------------------------------- binary encoding

def uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n == 0:
            out.append(b)
            return bytes(out)
        out.append(b | 0x80)


def sleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        done = (n == 0 and not (b & 0x40)) or (n == -1 and (b & 0x40))
        out.append(b if done else b | 0x80)
        if done:
            return bytes(out)


def vec(items):
    return uleb(len(items)) + b"".join(items)


def name(s):
    b = s.encode("utf-8")
    return uleb(len(b)) + b


def section(sid, body):
    return bytes([sid]) + uleb(len(body)) + body


I64, I32 = 0x7E, 0x7F
FUNC_TYPE = 0x60


# ---------------------------------------------------------------- translation

def int_ty(t):
    return isinstance(t, TName) and t.path == ["Int"] and not t.groups


def stmt_expr(s):
    """The expression of a function body or branch: a Block of one ExprStmt, or an ExprStmt."""
    if isinstance(s, Block):
        if len(s.stmts) != 1 or not isinstance(s.stmts[0], ExprStmt):
            raise Unsupported("a body must be one expression")
        return s.stmts[0].e
    if isinstance(s, ExprStmt):
        return s.e
    raise Unsupported(f"{type(s).__name__} is not an expression")


class Fn:
    def __init__(self, decl, index, types):
        self.decl = decl
        self.index = index            # the function index in the module
        self.params = [p.name for p in decl.params or []]


class Emitter:
    """Emits the body of one function. `kind` of an expression is "int" (an i64) or "bool" (an i32)."""

    BIN = {"+": (0x7C, "int"), "-": (0x7D, "int"), "*": (0x7E, "int"), "/": (0x7F, "int"), "%": (0x81, "int"),
           "==": (0x51, "bool"), "~=": (0x52, "bool"), "<": (0x53, "bool"), ">": (0x55, "bool"),
           "<=": (0x57, "bool"), ">=": (0x59, "bool")}

    def __init__(self, fns, params):
        self.fns = fns
        self.params = params
        self.code = bytearray()

    def expr(self, e):
        """Emit e; return its kind."""
        c = e.__class__
        if c is IntLit:
            if e.suffix is not None:
                raise Unsupported("a suffixed integer literal")
            self.code += b"\x42" + sleb(e.v)
            return "int"
        if c is Name:
            if e.name not in self.params:
                raise Unsupported(f"the name `{e.name}` is not a parameter")
            self.code += b"\x20" + uleb(self.params.index(e.name))
            return "int"
        if c is Binary:
            if e.op not in self.BIN:
                raise Unsupported(f"the operator `{e.op}`")
            op, want = self.BIN[e.op]
            self.need_int(e.l), self.need_int(e.r)          # arithmetic and comparisons both take Ints
            self.code += bytes([op])
            return want
        if c is Unary:
            if e.op == "-":
                self.code += b"\x42\x00"
                self.need_int(e.e)
                self.code += b"\x7D"          # 0 - x
                return "int"
            if e.op == "not":
                self.need_bool(e.e)
                self.code += b"\x45"          # i32.eqz
                return "bool"
            raise Unsupported(f"the unary operator `{e.op}`")
        if c is AndE or c is OrE:
            self.need_bool(e.l), self.need_bool(e.r)
            self.code += b"\x71" if c is AndE else b"\x72"    # i32.and / i32.or
            return "bool"
        if c is IfE:
            if len(e.branches) != 1:
                raise Unsupported("an `elif` chain")
            cond, body = e.branches[0]
            self.need_bool(cond)
            then = Emitter(self.fns, self.params)
            kind = then.expr(stmt_expr(body))
            els = Emitter(self.fns, self.params)
            if els.expr(stmt_expr(e.else_)) != kind:
                raise Unsupported("the branches of an `if` have different types")
            self.code += b"\x04" + bytes([I64 if kind == "int" else I32]) + then.code + b"\x05" + els.code + b"\x0b"
            return kind
        if c is Call:
            return self.call(e)
        raise Unsupported(f"{c.__name__}")

    def call(self, e):
        if e.fn.__class__ is not Name or e.trailing is not None or e.block is not None:
            raise Unsupported("a call of something other than a named function")
        f = self.fns.get(e.fn.name)
        if f is None:
            raise Unsupported(f"the function `{e.fn.name}` is not in the subset")
        if len(e.args) != len(f.params):
            raise Unsupported("a call with the wrong number of arguments")
        for a in e.args:
            if not isinstance(a, Arg) or a.label is not None or a.mod is not None:
                raise Unsupported("a named or moded argument")
            self.need_int(a.expr)
        self.code += b"\x10" + uleb(f.index)
        return "int"

    def need_int(self, e):
        if self.expr(e) != "int":
            raise Unsupported("a Bool where an Int is needed")

    def need_bool(self, e):
        if self.expr(e) != "bool":
            raise Unsupported("an Int where a Bool is needed")


def compile_program(prog):
    """The WebAssembly module (bytes) of a checked program's subset, with `main` running its top-level `println`s."""
    decls = [s for s in prog.stmts if isinstance(s, FnDecl)]
    fns = {}
    for i, d in enumerate(decls):
        if d.tparams or d.clauses or d.alias is not None or d.guard is not None or d.body is None:
            raise Unsupported(f"`{d.name}` is not a plain function")
        if not int_ty(d.ret) or not all(int_ty(p.type) and p.mod is None and p.default is None and not p.variadic for p in d.params or []):
            raise Unsupported(f"`{d.name}` takes or returns something other than Int")
        fns[d.name] = Fn(d, 1 + i, None)     # index 0 is the imported print
    bodies = []
    for d in decls:
        em = Emitter(fns, [p.name for p in d.params or []])
        if em.expr(stmt_expr(d.body)) != "int":
            raise Unsupported(f"`{d.name}` does not return an Int")
        bodies.append(bytes(em.code) + b"\x0b")
    # main: the top-level println calls, in order
    main = bytearray()
    for s in prog.stmts:
        if isinstance(s, FnDecl):
            continue
        if not isinstance(s, ExprStmt) or not isinstance(s.e, Call) or s.e.fn.__class__ is not Name or s.e.fn.name != "println":
            raise Unsupported("a top-level statement other than println")
        if len(s.e.args) != 1:
            raise Unsupported("println takes one argument")
        em = Emitter(fns, [])
        em.need_int(s.e.args[0].expr)
        main += em.code + b"\x10\x00"        # call the imported print
    main += b"\x0b"
    bodies.append(bytes(main))
    # the types: one per function (all Int), then print (Int -> ()), then main (() -> ())
    types = [bytes([FUNC_TYPE]) + vec([bytes([I64])] * len(d.params or [])) + vec([bytes([I64])]) for d in decls]
    types.append(bytes([FUNC_TYPE]) + vec([bytes([I64])]) + vec([]))            # print
    types.append(bytes([FUNC_TYPE]) + vec([]) + vec([]))                         # main
    print_t, main_t = len(decls), len(decls) + 1
    imports = vec([name("env") + name("print") + b"\x00" + uleb(print_t)])
    funcs = vec([uleb(i) for i in range(len(decls))] + [uleb(main_t)])
    exports = vec([name("main") + b"\x00" + uleb(1 + len(decls) + 0)])
    codes = []
    for body in bodies:
        locs = vec([])
        codes.append(uleb(len(locs) + len(body)) + locs + body)
    code = vec(codes)
    out = b"\x00asm" + b"\x01\x00\x00\x00"
    out += section(1, vec(types)) + section(2, imports) + section(3, funcs) + section(7, exports) + section(10, code)
    return out
