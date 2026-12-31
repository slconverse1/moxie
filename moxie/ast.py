"""AST node definitions for Moxie."""


class ImportAs:
    """A name imported under another name, as in `import names (connect as open) from db`."""
    __slots__ = ("name", "alias")

    def __init__(self, name, alias):
        self.name = name
        self.alias = alias


def import_pair(nm):
    """An import name as (the name in its package, the name bound in this file)."""
    if isinstance(nm, ImportAs):
        return nm.name, nm.alias
    if isinstance(nm, str):
        return nm, nm
    n = getattr(nm, "name", None)
    return n, n


class N:
    __slots__ = ("line",)
    _fields = ()

    def __repr__(self):
        inner = ", ".join(f"{f}={getattr(self, f, None)!r}" for f in self._fields)
        return f"{type(self).__name__}({inner})"


def _make(name, fields):
    fields = tuple(fields.split()) if isinstance(fields, str) else tuple(fields)

    def __init__(self, *args, line=0, **kw):
        if len(args) > len(fields):
            raise TypeError(f"{name} takes {len(fields)} fields")
        for f, a in zip(fields, args):
            setattr(self, f, a)
        for f in fields[len(args):]:
            setattr(self, f, kw.pop(f, None))
        if kw:
            raise TypeError(f"{name}: unknown fields {list(kw)}")
        self.line = line
        if name == "Lambda":
            self.partial = False     # made by a call with `_` (takes the callee's effects)
            self.fiber = False       # the body of an inline `go fn (...)`
            self.free = False        # a step of an `eval impure` block: it may have effects
            self.contracts = None    # the `requires` of a parameter declared with a refined alias or a `where`, checked on entry
        if name in ("Name", "TName"):
            self.dl = False            # a `DLList` written in the source, renamed to `List` by the parser so the checker reads it as a List
        if name == "Block":
            self.unit_origin = {}      # the file's exported unit names -> the package path that exports each (set by parse_program)
            self.unit_used = set()     # the unit names the file writes in quantities and conversions
        if name == "FnDecl":
            self.label = None          # `t: fn`: the label of this function's scope
        if name == "Block":
            self.label = None          # `t: if`: the label of the block this is a branch of
        if name == "SqlE":
            self.pipe_pending = False  # its pipe syntax waits for the schema (sqlpipe.resolve_node)
            self.param_src = None      # for a rewritten pipe block: each parameter's position in the pipe text
            self.body_line = 0         # the physical line the block's first line is on

    extra = ("dl",) if name in ("Name", "TName") else ("partial", "fiber", "free", "contracts") if name == "Lambda" else ("pipe_pending", "param_src", "body_line") if name == "SqlE" \
        else ("unit_origin", "unit_used", "label") if name == "Block" else ("label", "decorators") if name == "FnDecl" else ("dec_raw",) if name == "Assign" else ()
    cls = type(name, (N,), {"__slots__": fields + extra, "_fields": fields, "__init__": __init__})
    return cls


def _defs():
    g = globals()
    spec = {
        # literals
        "IntLit": "v suffix",
        "FloatLit": "v suffix",
        "DecLit": "text",
        "StrLit": "parts",          # parts: list of str | Interp
        "Interp": "expr spec src",
        "CharLit": "c",
        "BytesLit": "b",
        "ByteChar": "v",
        "KwLit": "name",
        "DurLit": "v unit",
        "BoolLit": "b",
        "UnitLit": "",
        # names
        "Name": "name",
        "PH": "idx bare",               # _ or _1 _2 ... placeholder
        "Slot": "",                # & in a pipe call
        "Gimme": "n name",
        "Carry": "items",          # first line of a block: `total, count@1, x@lap`: local copies of outer bindings; items: list of Gimme (n is None for the nearest)
        "Dollar": "expr",          # $name : variable used as a Dict key
        # compound
        "TupleE": "items",         # items: list of (label, expr, spread)
        "MArr": "rows",
        "Call": "fn args trailing chain block ref_recv bare dispatch",  # args: list of Arg; dispatch: the `when` a union-argument overload call becomes (check.py)
        "Arg": "label expr mod",   # mod: None 'ref' 'using' 'spread' 'move'
        "GenApp": "base groups",
        "Field": "obj name",
        "Unary": "op e",
        "Binary": "op l r",
        "AndE": "l r",
        "OrE": "l r",
        "InOp": "l r neg",
        "IsOp": "e pat",
        "RangeE": "lo hi incl step",
        "Pipe": "l stage",
        "Q": "e",
        "IfE": "branches else_",       # branches: [(cond, body)]
        "WhenE": "scrut arms",         # arms: [Arm]
        "Arm": "pats guard body",
        "SeqE": "arms",                # [(pred, stage)]
        "SelectE": "arms",             # [SelArm]
        "SelArm": "kind bind expr body",   # kind: read closed canceled default expr
        "ForE": "pat iter body else_ label",
        "WhileE": "cond body else_ label",
        "ForAll": "binds body",          # binds: list of (name, type)
        "DaemonE": "body",
        "WaitE": "name body",         # wait NAME: ... (NAME is the block's Cancel token, or None)
        "DoE": "body label",
        "WithE": "enums body",        # with A, B: ... (a block with the cases of enums A and B open; rewritten before checking)
        "DoRecv": "recv kind body",    # kind: do | update
        "UpdLine": "name expr nested",
        "UpdCur": "name",         # `&` in an `update` line: the current value of the field being updated
        "ForM": "lines yield_",        # lines: [(kind, pat, expr, else_)]
        "CompE": "kind elem key pat iter cond",
        "Block": "stmts",
        "Splat": "e",                  # `...items` as a line of a collecting block
        "Lambda": "params body recv locals ret",
        "Param": "pat name type default mod variadic where wtext block pack",
        "RunE": "target limit try_",
        "TodoE": "msg",
        "PathE": "segs",
        "SqlE": "conn parts param_types row_shape",
        "Ref": "e",                    # prefix ref
        "Move": "e",
        "Deref": "e",                  # @atom
        # statements
        "Assign": "targets value ann op vis lazy",
        "ForwardBind": "name type",                  # `forward b Int` at the top level: b is defined later in the file, by `b = ...`
        "ElemCheck": "expr cond text alias",      # a value put into a `List[Alias]` (`xs(i) = v`, `set(xs, i, v)`, a constructor element): checked against the alias
        "Refine": "name cond text alias",            # after `x Pos = v`: the alias's condition on `x` (made by the parser from `type Pos = Int where self > 0`)
        "ElseLet": "pat value else_ pat2",
        "Return": "e",
        "Break": "label e daemon",
        "Continue": "label",
        "TrailIf": "stmt cond",
        "ExprStmt": "e",
        # declarations
        "FnDecl": "name tparams params ret locals body flags clauses alias guard contracts role override",   # override: an impl member written `override` (Kotlin rule)
        "FnGroup": "name clauses",
        "TupleDecl": "name tparams fields derivs positional vis invariants props",
        "FieldDecl": "name type default delegate prop lazy storage_delegate store",
        "PropertyDecl": "name type default cap get set did_set priv_set stored lazy static need will_set override",
        "EnumDecl": "name tparams header cases derivs vis",
        "CaseDecl": "name fields ret tparams payload",
        "ProtocolDecl": "name roles steps vis",       # `protocol Pay(Buyer, Seller, Bank)`: roles, a list of ProtoMsg / ProtoChoice
        "ProtoMsg": "sender receiver type",          # `Buyer -> Seller: Order`
        "ProtoChoice": "chooser branches",           # `Bank decides`: branches is a list of (label, steps, line)
        "IfaceDecl": "name tparams members embeds vis kind derived",   # kind: "interface" or "shape" (set by the parser); derived: the types that satisfy a shape (set by Checker.derive_shapes)
        "ImplDecl": "iface target tparams members bodyless proxy origin exports",   # exports: the names on the impl's `export` line, or None (no line)   # origin: the line of the blanket impl this was copied from (Checker.expand_blanket_impls)
        "AliasDecl": "kind name tparams type vis where wtext memo",
        "UnitDecl": "name text vis",
        "QtyLit": "num text scale",
        "QtyIn": "e text scale",
        "ImportDecl": "pkg alias names",
        "UsingDecl": "name expr",
        "InitDecl": "body",
        "TestDecl": "name body",
        "ForwardDecl": "fn",
        "ForeignDecl": "lib fns handles",
        "TParam": "name holes bounds where pack",
        # patterns
        "PWild": "",
        "PBind": "name",
        "PLit": "expr",
        "PRange": "lo hi incl step",
        "PTuple": "items",             # items: list of (label, pat)
        "PCon": "path args",           # args: list of (label, pat)
        "PAs": "name pat",
        "PPin": "expr",
        "PRel": "op operand",
        "PIn": "expr neg",            # `in 1..9 ->`, `in lo..hi step 2 ->`, `not in xs ->`: a membership test on any range or collection
        "PRest": "name",
        "PPlace": "expr",
        "PTyped": "pat type",
        "PStr": "parts",               # a string pattern with holes: parts are str or (name, type name | None)
        "POrN": "alts",                # `Some(1 | 2)`: alternatives nested in a pattern; expanded into whole-pattern alternatives by the parser
        "PBin": "elems",               # binary pattern: [("lit", [byte, ...]) | ("field", name|None, kind, arg)]
        # types
        "TName": "path groups",
        "TResolved": "ty",       # a type the checker has already worked out, used in a specialised copy of a pack function
        "TTuple": "items",
        "TFn": "params ret recv caps",
        "TUnion": "members",
        "TAny": "iface also",            # any Named + Aged: also lists the further interfaces (an intersection)
        "TStatic": "inner",
        "TBound": "name iface also",          # X: Show  in a type-function pattern: any type that implements Show, bound to X
        "TMatch": "scrut arms",          # when T: pattern -> type ...  (a type function; arms are (pattern, result) pairs)
        "TLambda": "params body",        # [A, M[_]] -> T: a type-level function (params are TParam)
        "TApp": "fn groups",             # ([A] -> T)[Int]: a lambda applied where it is written
        "THole": "",
        "TUnit": "",
        "TExpr": "expr",
    }
    for k, v in spec.items():
        g[k] = _make(k, v)


_defs()
