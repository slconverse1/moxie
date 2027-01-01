"""Statement and declaration parser."""
import re
from types import SimpleNamespace
from .pexpr import ExprParser, ph_lambda
from .pbase import HARD, ASSIGN_OPS, PBase
from .lexer import MoxieSyntaxError, tokenize
from .ast import *   # noqa
from . import units as units_mod

EFFMODS = ("union", "memo", "opaque", "pure", "tailrec", "prints", "parks", "impure", "unsafe", "dynamic", "pattern")        # soft: only modifiers when a declaration follows
# the words that may follow `export` as a modifier, so `export fn` is a member and `export name` an export line
EXPORT_LINE_STOP = {"fn", "static", "override", "export", "internal", "dynamic", "inline", "fiber", "pure", "prints", "parks",
                    "impure", "unsafe", "forward", "property", "lazy", "type"}
MODS = {"opaque", "union", "memo", "unsafe", "dynamic", "export", "internal", "inline", "forward", "fiber", "static", "pure", "tailrec", "prints", "parks", "impure", "pattern"}
def dims_only_array(ann):
    """`Array[2, 3]` or `Array[3]`: the element type left out (the values give it), so the group holds only the sizes.
    It is the same type as `Array[Int][2, 3]`, written with the element group empty."""
    if ann.__class__ is TName and ann.path == ["Array"] and ann.groups and len(ann.groups) == 1 and ann.groups[0] \
            and all(g.__class__ is TExpr for g in ann.groups[0]):
        return TName(["Array"], [[], ann.groups[0]], line=ann.line)
    return ann


def array_size_name(ann):
    """The size `n` of a one-dimensional `Array[T][n]` annotation, or None."""
    if ann.__class__ is not TName or ann.path != ["Array"] or not ann.groups or len(ann.groups) != 2:
        return None
    sizes = ann.groups[1] if isinstance(ann.groups[1], list) else [ann.groups[1]]
    if len(sizes) != 1 or sizes[0].__class__ is not TName or len(sizes[0].path) != 1 or sizes[0].groups:
        return None
    return sizes[0].path[0]


def rename_names(e, env):
    """`e` with each name in `env` (name -> expression) replaced. The nodes it changes are copied, not shared."""
    import copy
    if e.__class__ is Name and e.name in env:
        return copy.copy(env[e.name])
    if isinstance(e, list):
        return [rename_names(x, env) for x in e]
    if isinstance(e, tuple):
        return tuple(rename_names(x, env) for x in e)
    if hasattr(e, "_fields"):
        c = copy.copy(e)
        for f in e._fields:
            setattr(c, f, rename_names(getattr(e, f), env))
        return c
    return e


DECL_START = {"fn", "tuple", "enum", "interface", "impl", "shape", "protocol"}


class StmtList(list):
    """The statements of a parsed file; `fwd` lists its `forward tuple` / `forward enum` signatures as (kind, name, tparam count, line, position)."""
    fwd = ()


class FwdType:
    __slots__ = ("kind", "name", "ntp", "line")

    def __init__(self, kind, name, ntp, line):
        self.kind, self.name, self.ntp, self.line = kind, name, ntp, line


SEARCH_DIR = [None]    # where local packages are found (set by the interpreter)
UNIT_SCAN = set()      # package files being read for their units, so a cycle of imports ends


# The modifier slots, from the outermost scope to the innermost behavior. A declaration's modifiers must come in this order.
MOD_SLOT = {"export": 0, "internal": 0, "override": 1, "static": 1, "dynamic": 1, "lazy": 1, "inline": 2, "tailrec": 2,
            "impure": 3, "prints": 3, "parks": 3, "pure": 4, "unsafe": 5}
MOD_ORDER_TEXT = "visibility (`export` or `internal`), then `override` and `static`, then `inline` and `tailrec`, then the effects, then `pure`, then `unsafe`, then `fn`"


class Parser(ExprParser):
    def check_mod_order(self, words, line):
        """Each modifier must come in its slot: `static` before `pure`, and never `pure inline fn`."""
        ranked = [w for w in words if w in MOD_SLOT]
        for a, b in zip(ranked, ranked[1:]):
            if MOD_SLOT[a] > MOD_SLOT[b]:
                self.err_at(line, f"`{b}` must come before `{a}`: the modifiers go in the order {MOD_ORDER_TEXT}")


    # ------------------------------------------------------------ module
    def parse_module(self):
        self.skip_nl()
        self.fwd_types = []
        stmts = self.parse_stmts_until_dedent(top=True)
        if self.peek().kind != "EOF":
            self.err(f"unexpected {self.describe(self.peek())}")
        stmts = bind_constants(stmts)
        stmts = expand_decorators(stmts, self.file)
        stmts = expand_delegates(stmts, self.file)
        stmts = expand_proxies(stmts, self.file)
        stmts = expand_dyn(stmts, self.file)
        from .withs import expand_withs
        stmts = expand_withs(group_fns(stmts), self.file)
        stmts = StmtList(stmts)
        stmts.fwd = tuple(self.fwd_types)
        return Block(stmts, line=1)

    def parse_stmts_until_dedent(self, top=False):
        out = []
        while True:
            self.skip_nl()
            t = self.peek()
            if t.kind in ("DEDENT", "EOF"):
                break
            if t.kind == "INDENT":
                self.err("unexpected indent")
            if t.kind == "NAME" and t.val == "in":
                if out or top:
                    self.err("an `in` line (local copies of outer names) belongs on the first line of a block", t)
                cd = self.try_carry_decl()
                if cd is not None:
                    out.append(cd)
                    continue
            s = self.parse_stmt()
            if s.__class__ is FwdType:
                if not top:
                    self.err(f"`forward {s.kind} {s.name}` belongs at the top level of the file")
                self.fwd_types.append((s.kind, s.name, s.ntp, s.line, len(out)))
                continue
            out.append(s)
            if getattr(self, "_chain_rest", None):
                out.extend(self._chain_rest)         # x = y = z: the later bindings follow the first
                self._chain_rest = []
            if s.__class__ is TupleDecl and s.props:
                im = expand_props(s)
                if im is not None:
                    out.append(im)           # the methods behind the tuple's properties, as an impl right after it
            if s.__class__ is ImplDecl and any(m.__class__ is PropertyDecl for m in s.members or []):
                props = [m for m in s.members if m.__class__ is PropertyDecl]
                s.members = [m for m in s.members if m.__class__ is not PropertyDecl]
                tname = s.target.path[-1] if s.target.__class__ is TName and s.target.path else None
                td = next((x for x in out if x.__class__ is TupleDecl and x.name == tname), None)
                for pd in props:
                    if td is None:
                        self.err_at(pd.line, f"the static property `{pd.name}` goes in the declaration of `{tname}`, or in an impl after it")
                        continue
                    td.props = list(td.props or []) + [pd]
                    im = expand_props(SimpleNamespace(props=[pd], tparams=td.tparams, name=td.name, line=td.line))
                    if im is not None:
                        s.members = list(s.members or []) + list(im.members or [])     # its getter is a member of this impl
        return group_fns(out)

    def try_carry_decl(self):
        """The first line of a block, `in total, count@1, x@lap`: each name starts as a copy of an outer binding."""
        t0 = self.peek()
        if not (t0.kind in ("NAME", "KW", "OP") and t0.val == "in"):
            return None
        self.next()
        items = []
        while True:
            t = self.peek()
            if t.kind != "NAME" or t.val in HARD or not (t.val[:1].islower() or t.val[:1] == "_"):
                self.err("`in` is followed by the outer names to start from: `in total, count`", t)
            self.next()
            name, n = t.val, None
            a = self.peek()
            if a.kind == "OP" and a.val == "@" and not a.sp:
                b = self.peek(1)
                if not b.sp and b.kind == "INT":
                    self.err("a layer number is not allowed: write `in total@label`, or `in total@` for the module-level `total`", b)
                if not b.sp and b.kind == "NAME" and b.val[:1].islower():
                    self.next()
                    n = self.next().val
                elif b.sp or self.at_global_end(1):
                    n = "*"                                      # `in count@`: a copy of the module-level `count`
                    self.next()
                else:
                    self.err("`@` in an `in` line is followed by a label or nothing: `in total@serve`, or `in total@` for the module-level name", b)
                    self.next()
            if any(i.name == name for i in items):
                self.err(f"`{name}` is listed twice on the `in` line")
            items.append(Gimme(n, name, line=t.line))
            if self.at_op(","):
                self.next()
                continue
            break
        line = t0.line
        self.end_line()
        return Carry(items, line=line)

    def parse_stmt(self):
        s = self.parse_stmt_core(allow_decl=True)
        if s.__class__ is TrailIf and self.at_name("else"):
            self.err_at(s.line, "a guard with an `else` value takes its `if` and `else` on the lines under the action: write `action`, then the indented `if cond` and `else value` lines")
        elif s.__class__ in (ExprStmt, Return, Break, Continue) and self.wrapped_if_ahead():
            s = self.parse_wrapped_if(s)
        if self.at_op(";") and s.__class__ is ExprStmt and s.e.__class__.__name__ in ("IfE", "WhileE", "ForE"):
            self.err("unexpected ';': not accepted after a `then`, `do` or `else` body; write a block")
        if self.at_op(";"):                               # `a = 1; b = 2`: several statements on one line, in order
            rest = list(getattr(self, "_chain_rest", None) or [])
            while self.eat_op(";"):
                if self.peek().kind in ("NL", "DEDENT", "EOF"):
                    break                                 # a trailing `;` is allowed
                rest.append(self.parse_stmt_core(allow_decl=True))
            self._chain_rest = rest
        self.end_line()
        return s

    def wrapped_if_ahead(self):
        """An action line followed by an indented `if` line: a guard whose condition is on its own line."""
        t = self.peek(2)
        return self.nl_indent_at(0) and t.kind == "NAME" and t.val == "if"

    def parse_wrapped_if(self, action):
        """`action` then, indented under it, `if cond` (and optionally `else value`): the same as `action if cond`, for a
        condition too long for the line."""
        self.next()                                   # NL
        self.next()                                   # INDENT
        line = self.next().line                       # `if`
        cond = self.parse_expr()
        if self.at_block() or self.nl_then_word(("elif",)):
            self.err_at(line, "a condition under an action holds one `if cond` line (and an optional `else value`): no body and no `elif`")
        guard = None
        if self.at_name("else"):
            self.err_at(line, "the `else` of a guard goes on its own line under the action, not after the condition: write `  else value` on the line below `  if cond`")
        elif self.nl_then_word(("else",)):
            self.skip_nl()
            guard = self.parse_guard_else(action, cond, line)
            self.skip_nl()
        else:
            self.skip_nl()
        if self.at_block():
            self.err_at(line, "the `else` of a guard is a value on the same line, not a block")
        self.expect_dedent()
        return guard if guard is not None else TrailIf(action, cond, line=line)

    def parse_guard_else(self, action, cond, line):
        """`action if cond else value`: when the condition fails the action is skipped and the function returns the value,
        so it means `if cond` with the action in the branch and `return value` in the `else`."""
        self.next()                                   # else
        self.no_block_colon()
        if self.at_block() or self.peek().kind in ("NL", "DEDENT", "EOF"):
            self.err_at(line, "the `else` of a guard is a value on the same line: `action if cond else value`")
        value = self.parse_expr()
        return ExprStmt(IfE([(cond, Block([action], line=line))], Block([Return(value, line=line)], line=line), line=line), line=line)

    def nl_then_word(self, words):
        k = 0
        while self.peek(k).kind == "NL":
            k += 1
        t = self.peek(k)
        return t.kind == "NAME" and t.val in words

    def parse_inline_seq(self):
        """A one-line body: a single statement (`;` joins statements only at the start of a line)."""
        return self.parse_stmt_inline()

    def parse_stmt_inline(self):
        s = self.parse_stmt_core(allow_decl=False)
        if getattr(self, "_chain_rest", None):
            self._chain_rest = []
            self.err("a chain of bindings (`x = y = z`) goes on a line of its own, not after `then`, `do` or `->`")
        return s

    # ------------------------------------------------------------ dispatch
    # Expanded bare calls (prototype): a statement that is a plain name followed by an indented block is a call whose
    # arguments are the indented lines, and each of those may itself be a bare call with its own indented arguments.
    BARE_BLOCKED = HARD | {"type", "test", "pattern", "property", "mutable", "seq", "union", "opaque", "lazy", "arm",
                           "with", "where", "let", "tuple", "enum", "interface", "impl", "shape", "protocol", "forward",
                           "scope", "wait", "eval", "init", "daemon", "select", "do"}

    def bare_head_len(self):
        """The number of tokens in a bare call's head (`name` or `a.b.name`) when it is followed by a line break and
        an indent, else 0."""
        t = self.peek()
        if t.kind != "NAME" or t.val in self.BARE_BLOCKED:
            return 0
        i = 1
        while self.peek(i).kind == "OP" and self.peek(i).val == "." and self.peek(i + 1).kind == "NAME" \
                and not self.peek(i).sp and self.peek(i + 1).val not in ("update", "do"):   # `x.update` is a receiver block
            i += 2
        if self.peek(i).kind == "NL" and self.peek(i + 1).kind == "INDENT":
            return i
        return 0

    def at_bare_call(self):
        return self.bare_head_len() > 0

    def parse_bare_call(self):
        n = self.bare_head_len()
        t = self.peek()
        line = t.line
        head = Name(t.val, line=line)
        self.next()
        for _ in range((n - 1) // 2):
            self.next()                          # the dot
            nt = self.next()
            head = Field(head, nt.val, line=nt.line)
        self.expect_nl_indent()
        args = []
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            if self.at_op("(") and self.matching(0) is not None and self.toks[self.matching(0) + 1].kind == "OP" \
                    and self.toks[self.matching(0) + 1].val == "->":
                # a line `(params) -> body` is a function argument, written on a line of its own, wherever it sits in the call
                lt = self.peek().line
                params = self.parse_params()
                self.expect_op("->")
                args.append(Arg(None, Lambda(params, self.parse_lambda_body(), None, None, None, line=lt), None, line=lt))
                continue
            if self.at_bin_layout():                  # a `Bin` argument on its own line, its items indented under it
                args.append(Arg(None, self.parse_bin_build_free(), None, line=self.peek().line))
            elif self.at_bare_call():
                args.append(Arg(None, self.parse_bare_call(), None, line=self.peek().line))
            else:
                args.append(self.parse_arg())
                if self.peek().kind not in ("NL", "DEDENT", "EOF"):
                    raise MoxieSyntaxError("each argument of a call without brackets takes a line of its own",
                                           self.peek().line, self.peek().col, self.file)
        self.expect_dedent()
        # the same placeholder rules as a strict call: `_ + 1` becomes a function, and a bare `_` argument makes the whole call one
        call = self.finish_call(head, args, line)
        (call.body if call.__class__ is Lambda else call).bare = True
        return call

    def parse_stmt_core(self, allow_decl):
        t = self.peek()
        line = t.line
        if t.kind == "NAME" and t.val == "decorate" and self.peek(1).kind == "NAME" and not self.at_op("=", 1):
            self.next()                                         # `decorate w1, w2(3)`: the decorators of the fn on the next line
            decs = [self.parse_expr()]
            while self.eat_op(","):
                decs.append(self.parse_expr())
            self.skip_nl()
            if self.peek().kind == "NAME" and self.peek().val == "decorate":
                self.err("put all the decorators of a fn on one `decorate` line, as `decorate w1, w2`")
            s = self.parse_stmt_core(allow_decl)
            if s.__class__ is not FnDecl:
                self.err("`decorate` goes on the line above a `fn` declaration", t)
            s.decorators = decs
            return s
        if self.at_bare_call():                 # `println` then its arguments, indented under it
            return ExprStmt(self.parse_bare_call(), line=line)
        if t.kind == "NAME" and t.val[:1].islower() and self.at_op(":", 1) and not self.peek(1).sp \
                and self.peek(2).kind == "NAME" and self.peek(2).val == "fn":
            self.next()                                         # `t: fn sum(...)`: the function's scope is labeled `t`
            self.next()
            s = self.parse_stmt_core(allow_decl)
            if s.__class__ is not FnDecl:
                self.err("a label goes before a `fn` declaration here", t)
            s.label = t.val
            return s
        if getattr(self, "collecting", 0) and t.kind == "NAME" and self.at_op("*", 1) and self.star_ends_item(2):
            self.next()
            self.next()                                                   # `items*` alone on a line: a block of children
            return ExprStmt(Splat(Name(t.val, line=line), line=line), line=line)
        if t.kind == "OP" and t.val == "\\":
            self.next()
            if self._ends_stmt(self.peek()):
                self.err("`\\` discards a value, so an expression must follow it on the same line")
            value = self.parse_expr()
            return self.trail_if(Assign(PWild(line=line), value, None, "=", None, line=line))
        if t.kind == "NAME" and t.val == "forward" and self.peek(1).kind == "NAME" and self.peek(1).val[:1].islower() \
                and self.peek(1).val not in MODS and self.peek(1).val not in ("type", "property", "interface", "impl", "fn", "tuple", "enum") \
                and self.type_follows(2):
            if not allow_decl:
                self.err("`forward` for a binding goes at the top level of the file", t)
            self.next()
            nm = self.next()
            return ForwardBind(nm.val, self.parse_type(), line=line)
        if t.kind == "NAME" and t.val == "lazy" and self.peek(1).kind == "NAME" and (self.at_op("=", 2) or self.at_op(":", 2) or self.type_follows(2)):
            self.next()
            s = self.parse_stmt_core(allow_decl)
            if s.__class__ is not Assign or s.targets.__class__ is not PBind or s.op != "=":
                self.err("`lazy` goes in front of a plain binding: `lazy total = sum(data)`", t)
            s.lazy = True
            return s
        if t.kind == "NAME":
            v = t.val
            if v in MODS or v in DECL_START:
                pass
            if (v in MODS and v not in EFFMODS) or v in DECL_START or (v in EFFMODS and self.peek(1).kind == "NAME" and self.peek(1).val in MODS | {"fn", "type"}):
                d = self.try_decl()
                if d is not None:
                    return d
            if v == "foreign" and self.peek(1).kind == "STR" and self.nl_indent_at(2):
                return self.parse_foreign()
            if v == "import":
                return self.parse_import()
            if v == "type" and self.is_type_decl(0):
                return self.parse_type_decl([])
            if v == "unit" and self.peek(1).kind == "NAME" and self.is_unit_decl():
                return self.parse_unit_decl([])
            if v == "test" and self.peek(1).kind == "STR":
                return self.parse_test()
            if v == "init" and self.nl_indent_at(1):
                self.next()
                return InitDecl(self.parse_block(), line=line)
            if v == "using" and self.peek(1).kind == "NAME" and (self.at_op("=", 2) or self.at_op(":", 2) or self.type_follows(2)):
                return self.parse_using()
            if v == "forall" and self.peek(1).kind == "NAME" and (self.at_op(":", 2) or self.type_follows(2)):
                return self.parse_forall()
            if v == "return":
                self.next()
                e = None
                if not self._ends_stmt(self.peek()):
                    e = self.parse_expr()
                    if allow_decl:
                        e = self.parse_bare_tuple(e, line)
                return self.trail_if(Return(e, line=line))
            if v == "break":
                return self.trail_if(self.parse_break())
            if v == "continue":
                self.next()
                lab = None
                if self.label_follows():
                    lab = self.next().val                       # `continue t`: the loop labeled `t:`
                return self.trail_if(Continue(lab, line=line))
            if v == "end" and self.peek(1).kind == "NL" and self.p > 0 and self.toks[self.p - 1].kind == "DEDENT":
                self.next()
                return UnitLit(line=line)
        # assignment?
        a = self.try_assign()
        if a is not None:
            return a
        e = self.parse_expr()
        if allow_decl:
            e = self.parse_bare_tuple(e, line)
        if self.at_op("++") or self.at_op("--"):
            op = self.next().val
            self.err(f"`{op}` is not used: write `x {'+=' if op == '++' else '-='} 1`")
        return self.trail_if(ExprStmt(e, line=line))

    def parse_bare_tuple(self, first, line):
        """`a, b` as a whole statement or after `return` is the tuple `(a, b)`, the mirror of `lo, hi = f()`."""
        if not self.at_op(","):
            return first
        items = [(None, first, False)]
        while self.eat_op(","):
            items.append((None, self.parse_expr(), False))
        return TupleE(items, line=line)

    def _ends_stmt(self, t):
        if t.kind in ("NL", "DEDENT", "EOF"):
            return True
        if t.kind == "NAME" and t.val in ("if", "else", "elif"):
            return True
        if t.kind == "OP" and t.val in (")", ","):
            return True
        return False

    def trail_if(self, s):
        if self.at_name("if") and not (self.p > 0 and self.toks[self.p - 1].kind in ("DEDENT", "NL")):
            line = self.next().line
            c = self.parse_expr()
            if c.__class__ in (AndE, OrE):
                self.err_at(line, "a one-line `if` holds one test: put the `if` on the next indented line under the action (`action`, then `  if cond`)")
            if s.__class__ is ExprStmt and s.e.__class__ is not Call:
                self.err_at(line, "a one-line `if` follows a call, `return`, `break` or `continue`: put the `if` on the next indented line under the action")
            return TrailIf(s, c, line=line)
        return s

    def label_follows(self):
        """A lowercase name right after break or continue is a label, unless it is a keyword that starts a modifier or a value."""
        tk = self.peek()
        return (tk.kind == "NAME" and tk.val[:1].islower()
                and tk.val not in ("with", "daemon", "if", "else", "elif", "end", "unless"))

    def parse_break(self):
        line = self.next().line
        label = None
        daemon = False
        if self.at_name("daemon"):
            self.next()
            daemon = True
        elif self.label_follows():
            label = self.next().val                             # `break t` leaves the loop labeled `t:`; `break t with v` also gives it a value
        e = None
        if self.at_name("with"):
            self.next()
            e = self.parse_expr()
            return Break(label, e, daemon, line=line)
        if label is None and self.at_op("(") and not self.peek().sp:
            args = self.parse_args()
            if len(args) == 1:
                e = args[0].expr
            elif args:
                e = TupleE([(a.label, a.expr, False) for a in args], line=line)
        return Break(label, e, daemon, line=line)

    # ------------------------------------------------------------ assignment
    def try_assign(self):
        """Detect `lhs = rhs`, `lhs op= rhs`, `name: T = rhs`; returns node or None."""
        t = self.peek()
        if not (t.kind == "NAME" or (t.kind == "OP" and t.val in ("(", "^"))):
            return None
        if t.kind == "NAME" and t.val in ("if", "when", "for", "while", "fn", "do", "select", "daemon",
                                           "go", "not", "todo", "true", "false", "return"):
            return None
        # scan to find a top-level assignment operator
        depth = 0
        i = self.p
        if t.kind == "NAME" and t.val in ("export", "internal") and self.peek(1).kind == "NAME":
            i += 1
        ann_at = i + 1
        found = None
        seen_ann = False
        at = self.toks[ann_at]
        if at.sp and ((at.kind == "NAME" and at.val not in ("if", "else", "and", "or", "in", "is", "fn", "when", "not"))
                      or (at.kind == "OP" and at.val in ("(", "["))):
            seen_ann = True                   # `total Int = 0`: a name and then its type
        n = len(self.toks)
        while i < n:
            k = self.toks[i]
            if k.kind in ("NL", "EOF", "INDENT", "DEDENT", "SQL"):
                break
            if k.kind == "OP":
                v = k.val
                if v in ("(", "["):
                    depth += 1
                elif v in (")", "]"):
                    depth -= 1
                    if depth < 0:
                        break
                elif depth == 0:
                    if v in ASSIGN_OPS:
                        found = i
                        break
                    if v == ":" and i == ann_at:
                        seen_ann = True
                        i += 1
                        continue
                    if v == "->" and seen_ann:
                        i += 1
                        continue
                    if v in ("->", "|>", "?", ":", ";"):
                        break
            elif k.kind == "NAME" and depth == 0 and k.val in ("if", "else", "and", "or", "in", "is", "fn", "when"):
                break
            i += 1
        if found is None:
            return None
        return self.parse_assign(found)

    def _is_ann_colon(self, i):
        return False

    def parse_assign(self, op_idx):
        t = self.peek()
        line = t.line
        vis = None
        if t.kind == "NAME" and t.val in ("export", "internal"):
            vis = t.val
            self.next()
        # LHS
        pats = []
        ann = None
        while True:
            pats.append(self.parse_lhs_item())
            if self.at_op(":"):
                if PBase.RECORD is not None:
                    PBase.RECORD.append(("decl", self.next()))
                else:
                    self.err("a binding has no colon before its type: write `total Int = 0`")
                ann = self.parse_type()
            elif self.type_follows() and not self.at_op("=") and not self.at_op(","):
                ann = self.parse_type()
            ann = dims_only_array(ann)
            if self.eat_op(","):
                continue
            break
        pat = pats[0] if len(pats) == 1 else PTuple([(None, p) for p in pats], line=line)
        opt = self.peek()
        if not (opt.kind == "OP" and opt.val in ASSIGN_OPS):
            self.err(f"expected '=' but found {self.describe(opt)}")
        self.next()
        op = opt.val
        chain = []
        while op == "=" and pat.__class__ is PBind and not vis and self.chain_link_ahead():
            self.skip_nl()
            chain.append(self.next())
            self.next()                                # the `=`
        if op == "=" and self.at_bin_layout():                 # `r = Bin` then its items, indented under it
            value = self.parse_bin_build_free()
        elif op == "=" and self.at_keyword_rows("tuple"):      # `pair =` then `tuple`, its values two spaces under it
            self.next()
            value = self.parse_array_rows(1)
        elif (op == "=" and ann.__class__ is TName and ann.path == ["Array"] and len(ann.groups or []) == 2
              and len(ann.groups[1]) >= 2 and self.at_keyword_rows("Array")):   # `grid Array[Int][2, 3] =` then `Array`, then the rows
            self.next()
            value = self.parse_array_rows(2)
        elif op == "=" and self.at_array_rows(ann):            # `grid Array[Int][2, 3] =` then one row a line, indented under it
            value = self.parse_array_rows(len(ann.groups[1]) if ann.groups and len(ann.groups) == 2 else 1)
        elif op == "=" and self.at_bare_call():                # `r =` then the arguments, indented under the name
            value = self.parse_bare_call()
        else:
            value = self.parse_expr()
        if self.at_op(",") and op == "=":
            items = [(None, value, False)]
            while self.eat_op(","):
                items.append((None, self.parse_expr(), False))
            value = TupleE(items, line=line)
        if chain and self.at_name("else"):
            self.err("a chain of bindings (`x = y = z`) can't have an `else`")
        if self.at_name("else") and op == "=":
            self.next()
            self.no_block_colon()
            if self.at_block():
                arm = self.try_failure_arm_block()
                if arm is not None:
                    pat2, el = arm
                    return ElseLet(pat, value, el, pat2, line=line)
            pat2 = None
            save = self.p
            try:                      # `else Err(e) -> body`: the failure's own pattern, so its parts are in scope
                cand = self.parse_pattern()
                if self.at_op("->"):
                    self.next()
                    pat2 = cand
            except MoxieSyntaxError:
                pass
            if pat2 is None:
                self.p = save
            el = self.parse_block_or_inline()
            return ElseLet(pat, value, el, pat2, line=line)
        if chain:
            # x = y = z: z is evaluated once, bound to y, and then y to x
            names = [pat.name] + [t.val for t in chain]
            first = Assign(PBind(names[-1], line=line), value, None, "=", None, line=line)
            rest = []
            for i in range(len(names) - 2, -1, -1):
                rest.append(Assign(PBind(names[i], line=line), Name(names[i + 1], line=line), ann if i == 0 else None, "=", None, line=line))
            self._chain_rest = rest
            return first
        return Assign(pat, value, ann, op, vis, line=line)

    def chain_link_ahead(self):
        """`name =` next, possibly on the next line: another link of `x = y = z`."""
        k = 0
        while self.peek(k).kind == "NL":
            k += 1
        t = self.peek(k)
        return (t.kind == "NAME" and t.val not in HARD and t.val not in ("else", "if", "then", "do", "in", "is", "and", "or", "not")
                and self.at_op("=", k + 1))

    def parse_lhs_item(self):
        t = self.peek()
        if t.kind == "NAME" and t.val not in HARD or (t.kind == "NAME" and t.val == "self"):
            nt = self.peek(1)
            lower = t.val[:1].islower() or t.val[:1] == "_"
            if lower and nt.kind == "OP" and nt.val == "@" and not nt.sp and not self.peek(2).sp and (self.peek(2).kind == "INT"
                    or (self.peek(2).kind == "NAME" and self.peek(2).val[:1].islower() and not (self.peek(3).kind == "OP" and self.peek(3).val == "("))):
                e = self.parse_postfix_place()                         # `total@1 = ...`: write the outer binding
                return PPlace(e, line=t.line)
            if lower and ((nt.kind == "OP" and nt.val == "." ) or (nt.kind == "OP" and nt.val == "(" and not nt.sp)):
                e = self.parse_postfix_place()
                return PPlace(e, line=t.line)
        return self.parse_pattern()

    def parse_postfix_place(self):
        save = self.no_trailing
        self.no_trailing = True
        e = self.parse_postfix()
        self.no_trailing = save
        return e

    # ------------------------------------------------------------ import etc
    def parse_import(self):
        line = self.next().line
        if self.at_op("("):                               # `import (a, b.c)`, or `import (a, b) from lib`
            return self.parse_import_list("packages", line)
        first = self.next().val
        if first == "names" and self.at_op("("):
            return self.parse_import_list(first, line)
        if first == "packages" and self.at_op("("):
            self.err("the `packages` keyword is gone: write `import (a, b)` for independent packages, or `import (a, b) from lib` for packages of a library")
        parts = [first]
        while self.at_op("."):
            self.next()
            parts.append(self.next().val)
        alias = None
        if self.at_name("as"):
            self.next()
            alias = self.next().val
        if self.at_op("("):
            self.err("the form `import db (query)` was removed: write `import names (query) from db`, "
                     "or `import (db) from lib` for packages of a library")
        self.import_units(parts)
        return ImportDecl(parts, alias, None, line=line)

    def parse_import_list(self, kind, line):
        """`import names (a, b as c) from pkg`, `import (x, y.z as w) from lib`, or `import (x, y.z as w)`. A package list is several imports,
        and the rest of them follow the first one."""
        self.next()                                       # the "("
        items = []
        while not self.at_op(")"):
            parts = [self.next().val]
            while self.at_op("."):
                self.next()
                parts.append(self.next().val)
            alias = None
            if self.at_name("as"):
                self.next()
                alias = self.next().val
            items.append((parts, alias))
            if not self.eat_op(","):
                break
        self.expect_op(")", "to close the import list")
        if not items:
            self.err(f"`import {kind} ()` names nothing to import")
        if kind == "packages" and not self.at_name("from"):
            # independent packages: `import (a, b.c)` imports each one as if it had its own line
            decls = []
            for parts, alias in items:
                self.import_units(parts)
                decls.append(ImportDecl(parts, alias, None, line=line))
            self._chain_rest = decls[1:]
            return decls[0]
        if not self.at_name("from"):
            self.err(f"expected `from` after the import list, as in `import {kind} (a, b) from lib`")
        self.next()
        path = [self.next().val]
        while self.at_op("."):
            self.next()
            path.append(self.next().val)
        if kind == "names":
            names = []
            for parts, alias in items:
                if len(parts) != 1:
                    self.err("a name is a single identifier; a package path goes in `import (...) from lib`")
                names.append(ImportAs(parts[0], alias) if alias else parts[0])
            self.import_units(path)
            return ImportDecl(path, None, names, line=line)
        decls = []
        for parts, alias in items:
            self.import_units(path + parts)
            decls.append(ImportDecl(path + parts, alias, None, line=line))
        self._chain_rest = decls[1:]
        return decls[0]

    def import_units(self, parts):
        """The units a local package exports (`export unit m`) are in scope here, so `5.0 m` and `d in km` parse.  The scale of each
        comes from the package's own declarations, in order."""
        import os
        from .packages import package_files, unit_preset
        if self.file is None or self.file.startswith("<"):
            base = "."
        else:
            base = os.path.dirname(os.path.abspath(self.file))
        found = None
        for b in (SEARCH_DIR[0], base):
            if b is None:
                continue
            try:
                found = package_files(b, parts)
            except Exception:
                found = None
            if found:
                break
        if not found:
            return
        local = {}
        for path in found[0]:
            if path in UNIT_SCAN:
                continue
            UNIT_SCAN.add(path)
            try:
                with unit_preset(found[0]):
                    prog = parse_program(open(path, encoding="utf-8").read(), path)
            except Exception:
                continue
            finally:
                UNIT_SCAN.discard(path)
            for st in prog.stmts:
                if st.__class__ is UnitDecl:
                    local[st.name] = units_mod.decl_scale(st.text, local)
                    if st.vis == "export":
                        self.units[st.name] = local[st.name]
                        origin = tuple(parts)
                        prev = self.unit_origin.get(st.name)
                        if prev is not None and prev != origin:
                            self.err(f"the unit `{st.name}` is exported by both `{'.'.join(prev)}` and `{'.'.join(origin)}`: "
                                     f"import only one of them", self.toks[max(self.p - 1, 0)])
                        self.unit_origin[st.name] = origin

    def parse_using(self):
        line = self.next().line
        name = self.next().val
        self.no_decl_colon("a `using` binding")
        if self.type_follows():
            self.parse_type()
        self.expect_op("=")
        e = self.parse_expr()
        return UsingDecl(name, e, line=line)

    def parse_forall(self):
        line = self.next().line
        binds = []
        while True:
            name = self.expect_ident("a name").val
            self.no_decl_colon("a `forall` name")
            binds.append((name, self.parse_type()))
            if not self.eat_op(","):
                break
        self.expect_nl_indent_block()
        return ForAll(binds, self.parse_block(), line=line)

    def parse_test(self):
        line = self.next().line
        name = "".join(p for p in self.next().val if isinstance(p, str))
        self.expect_nl_indent_block()
        return TestDecl(name, self.parse_block(), line=line)

    def is_unit_decl(self):
        """`unit m`, or `unit N = kg * m / s^2` (only names, `*`, `/`, `^` and whole numbers after the `=`), so a variable that is
        itself called `unit` (`unit Shape = Circle(radius: 1.0)`) still parses as a variable."""
        if self.peek(2).kind in ("NL", "EOF"):
            return True
        if not (self.peek(2).kind == "OP" and self.peek(2).val == "="):
            return False
        i = 3
        while self.peek(i).kind not in ("NL", "EOF"):
            t = self.peek(i)
            if not (t.kind in ("NAME", "INT", "FLOAT") or t.kind == "OP" and t.val in ("*", "/", "^")):
                return False
            i += 1
        return i > 3

    def parse_unit_decl(self, mods):
        """`unit m` declares a base unit; `unit N = kg * m / s^2` a unit derived from others."""
        line = self.next().line
        name = self.expect_ident("a unit name").val
        text = None
        if self.at_op("="):
            self.next()
            text = ""
            while self.peek().kind not in ("NL", "EOF"):
                tk = self.next()
                text += str(tk.val) + (" " if tk.kind in ("INT", "FLOAT") and not (self.peek().kind == "OP" and self.peek().val == "^") else "")
            text = text.strip()
            if not text:
                self.err("a unit needs its definition after `=`, such as `unit N = kg * m / s^2` or `unit km = 1000 m`")
        self.units[name] = units_mod.decl_scale(text, self.units)
        return UnitDecl(name, text, mods[0] if mods else None, line=line)

    def is_type_decl(self, i):
        """`type Name = ...` or `type Name[T] = ...` at token `i`.  The old forms (`type alias Name`, `type opaque Name`,
        `type union Name`) are an error that says what to write."""
        a, b = self.peek(i + 1), self.peek(i + 2)
        if a.kind != "NAME":
            return False
        if a.val in ("alias", "opaque", "union") and b.kind == "NAME":
            self.err(f"`type {a.val} {b.val}` is no longer a form: write " + {
                "alias": f"`type {b.val} = ...`", "opaque": f"`opaque type {b.val} = ...`",
                "union": f"`union type {b.val} = A | B`"}[a.val])
        return b.kind == "OP" and b.val in ("=", "[")

    def parse_type_decl(self, mods):
        line = self.next().line  # type
        name = self.expect_ident("a type name").val
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        self.expect_op("=")
        if self.at_name("when"):
            typ = self.parse_type_match()
        else:
            typ = self.parse_type()
        if "opaque" in mods and "union" in mods:
            self.err("a type is either `opaque` or a `union`, not both")
        if typ.__class__ is TUnion and "union" not in mods and "opaque" not in mods:
            self.err(f"a union is declared with the word `union` before `type`: write `union type {name} = ...`")
        if "union" in mods and typ.__class__ is not TUnion and typ.__class__ is not TMatch:
            typ = TUnion([typ], line=line)               # `union type One[A] = Say[A]`: a union of one member
        kind = "opaque" if "opaque" in mods else "union" if "union" in mods else "alias"
        memo = "memo" in mods                       # `memo type Length[T] = when T ...`: cache this function's results
        mods = [m for m in mods if m not in ("opaque", "union", "memo")]
        where = wtext = None
        if kind == "alias" and self.at_name("where"):
            self.next()
            wstart = self.p
            where = self.parse_expr()                  # a refined alias: `type Pos = Int where self > 0` (Spec 9c)
            wtext = ""
            for tk in self.toks[wstart:self.p]:
                wtext += (" " if tk.sp and wtext else "") + str(tk.val)
        return AliasDecl(kind, name, tparams, typ, mods[0] if mods else None, where, wtext, memo, line=line)

    def try_failure_arm_block(self):
        """`Pattern = expr else` with an indented line `Pattern2 -> value` under it: the failure arm. Returns (pattern, value), or None
        when the indented block is an ordinary else body (statements), which is then parsed as before."""
        save = self.p
        try:
            self.next()          # NL
            self.next()          # INDENT
            pat2 = self.parse_pattern()
            if not self.at_op("->"):
                raise MoxieSyntaxError("not a failure arm", self.peek().line, 0, "")
            self.next()
            el = self.parse_stmt_inline()
            self.skip_nl()
            if self.peek().kind != "DEDENT":
                raise MoxieSyntaxError("not a failure arm", self.peek().line, 0, "")
            self.expect_dedent()
            return pat2, el
        except MoxieSyntaxError:
            self.p = save
            return None

    def parse_arm_result(self):
        """The result of an arm of a type function: a type, or arithmetic on types and numbers (`1 + Length[Rest]`)."""
        save = self.p
        try:
            t = self.parse_type()
            if self.peek().kind in ("NL", "DEDENT", "EOF"):
                return t
        except MoxieSyntaxError:
            pass
        self.p = save
        e = self.parse_expr()
        return TExpr(e, line=e.line)

    def parse_type_match(self):
        """`when T:` and then, indented, `pattern -> type` arms: a type function that looks at the shape of a type."""
        line = self.next().line
        scrut = self.parse_type()
        self.no_block_colon()
        self.expect_nl_indent()
        arms = []
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            if self.peek().kind == "INT":                # a number is a type too: `() -> 0`
                tk = self.next()
                pat = TExpr(IntLit(tk.val, tk.extra, line=tk.line), line=tk.line)
            elif self.peek().kind == "STR":              # and so is a string: `"id" -> Int`
                e = self.parse_atom()
                pat = TExpr(e, line=e.line)
            elif self.peek().kind == "NAME" and self.peek().val not in ("any", "static", "readonly") and self.peek(1).kind == "NAME" \
                    and self.peek(1).val not in ("if",) \
                    or (self.peek().kind == "NAME" and self.peek(1).kind == "OP" and self.peek(1).val == ":" and self.peek(2).kind == "NAME"):
                tk = self.next()                         # `X Show` or `X Show + Eq`, written like a bound `[T Show + Eq]`
                self.no_decl_colon("a bound")
                first = self.next().val
                also = []
                while self.at_op("+") and self.peek(1).kind == "NAME":
                    self.next()
                    also.append(self.next().val)
                pat = TBound(tk.val, first, also, line=tk.line)
            else:
                pat = self.parse_type_prim()             # no `->` inside: a function type here is written in parentheses
            guard = None
            if self.at_name("if"):
                self.next()
                save = self.no_trailing
                self.no_trailing = True
                guard = self.parse_expr()
                self.no_trailing = save
            self.expect_op("->")
            arms.append((pat, self.parse_arm_result(), guard))
            self.end_line()
        self.expect_dedent()
        return TMatch(scrut, arms, line=line)

    # ------------------------------------------------------------ declarations
    def try_decl(self):
        i = 0
        mods = []
        while self.peek(i).kind == "NAME" and self.peek(i).val in MODS and not (self.peek(i).val in EFFMODS and not (self.peek(i + 1).kind == "NAME" and self.peek(i + 1).val in MODS | {"fn", "type"})):
            v = self.peek(i).val
            if v in mods:
                self.err_at(self.peek(i).line, f"`{v}` twice: a declaration takes each modifier once")
            if (v == "export" and "internal" in mods) or (v == "internal" and "export" in mods):
                self.err_at(self.peek(i).line, "`export` and `internal` together: a declaration is visible to other packages or to this one, not both")
            mods.append(v)
            if self.peek(i).val == "fiber" and self.peek(i + 1).kind == "OP" and self.peek(i + 1).val == "[" \
                    and self.peek(i + 2).kind == "INT" and self.peek(i + 3).kind == "OP" and self.peek(i + 3).val == "]":
                mods.append("fiber:" + str(self.peek(i + 2).val))        # fiber[3] fn: at most 3 alive at once
                i += 3
            i += 1
        if mods:
            self.check_mod_order(mods, self.peek(0).line)
        t = self.peek(i)
        if t.kind != "NAME":
            return None
        if "memo" in mods and t.val != "type":
            self.err_at(t.line, "`memo` goes before `type`, on a type function: write `memo type Length[T] = when T ...`")
        if t.val == "unit" and mods and self.peek(i + 1).kind == "NAME":
            for _ in range(i):
                self.next()
            if self.is_unit_decl():
                return self.parse_unit_decl(mods)
            return None
        if t.val == "fn":
            nt = self.peek(i + 1)
            # `fn (` here is a ref receiver declaration, `fn name(ref self, ...)`; a lambda no longer starts with fn
            if nt.kind == "OP" and nt.val == "(":
                # receiver declaration: fn name(ref self, ...)
                m = self.matching(i + 1)
                after = self.toks[m + 1] if m is not None else None
                if after is not None and not (after.kind == "OP" and after.val in ("->", "(")) and after.kind != "NL":
                    pass
                else:
                    return None
            elif nt.kind == "NAME" and self.peek(i + 2).kind == "OP" and self.peek(i + 2).val == "." and self.peek(i + 3).kind == "OP" and self.peek(i + 3).val == "(":
                return None
            for _ in range(i):
                self.next()
            return self.parse_fn_decl(mods)
        if "forward" in mods and t.val in ("tuple", "enum"):
            for _ in range(i):
                self.next()
            line = self.next().line
            name = self.expect_ident(f"a {t.val} name").val
            ntp = len(self.parse_tparams_v2()) if self.at_op("[") else 0
            return FwdType(t.val, name, ntp, line)
        if t.val == "protocol" and self.peek(i + 1).kind == "NAME" and self.at_op("(", i + 2):
            for _ in range(i):
                self.next()
            return self.parse_protocol_decl(mods)
        if t.val == "shape" and self.peek(i + 1).kind == "NAME" and (self.peek(i + 2).kind == "NL" or self.at_op("[", i + 2)):
            for _ in range(i):
                self.next()
            return self.parse_shape_decl(mods)
        if t.val in ("tuple", "enum", "interface", "impl"):
            if t.val == "impl" and False:
                return None
            for _ in range(i):
                self.next()
            if t.val == "tuple":
                return self.parse_tuple_decl(mods)
            if t.val == "enum":
                return self.parse_enum_decl(mods)
            if t.val == "interface":
                return self.parse_iface_decl(mods)
            return self.parse_impl_decl(mods)
        if t.val == "type" and self.is_type_decl(i):
            for _ in range(i):
                self.next()
            return self.parse_type_decl(mods)
        if "opaque" in mods or "union" in mods:
            self.err("`opaque` and `union` go before a `type` declaration: `opaque type Id = Int`, `union type Key = Int | String`")
        return None

    # fn declaration (with optional receiver spec, operator names, aliasing)
    def parse_fn_decl(self, mods):
        line = self.next().line   # fn
        if "pure" in mods and "impure" in mods:
            self.err("`pure` and `impure` together: a function either has no effects (`pure`) or may have them (`impure`), not both")
        flags = set(mods)
        if "pattern" in flags:
            flags.add("pure")                 # a recognizer runs inside a match, so it may not have effects
        # receiver spec
        if self.at_op("("):
            # a receiver is a parameter, not a property of the function: `fn name(ref self, ...)`
            self.err("a receiver is a parameter, not part of the function: write `ref self` or `self` as the first parameter, "
                     "as in `fn notify(ref self, user_id Int) Unit`")
        t = self.peek()
        if t.kind == "NAME":
            if t.val in HARD and not getattr(self, "member_depth", 0):
                self.err(f"`{t.val}` is a keyword, so it cannot name a function (a method may be called `go`, but a function may not): pick another name (`{t.val}_it`, `start`, ...)")
            name = self.next().val
        elif t.kind == "OP":
            name = self.next().val
        else:
            self.err(f"expected a function name but found {self.describe(t)}")
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        if self.at_op("="):
            if "export" in flags:
                self.err(f"an export alias is written without `fn`: `export {name} = <target>` (the `export fn` form does not export the name)", t)
            self.next()
            target = self.parse_expr()
            return FnDecl(name, tparams, [], None, None, None, flags, None, target, line=line)
        params = self.parse_params()
        if params and params[0].name == "self":
            if params[0].mod == "ref":
                flags.add("ref_self")         # `ref self`: the method changes its receiver
            flags.add("self_recv")            # an instance function: its fields are in scope
        ret = None
        rwhere = None
        if self.peek().kind != "NL" and not self.at_op("=") and not self.at_name("if"):
            ret = self.parse_type()
            if self.at_name("where"):
                wline = self.peek().line
                tpn = {tp.name for tp in tparams or [] if getattr(tp, "name", None)}
                wt = self.peek(1)
                if wt.kind == "NAME" and wt.val in tpn and self.peek(2).kind == "NAME":
                    self.err(f"a bound goes in the brackets, not after the result type: write `[{wt.val} {self.peek(2).val}]` on the name, as in `fn f[{wt.val} {self.peek(2).val}](...)`")
                # a result with an existential size (`Array[Int][?k]`) may name the declared sizes in its condition: `where k <= n`
                existential = any((getattr(x, "path", None) or [""])[0].startswith("?") for g in (getattr(ret, "groups", None) or []) for x in (g if isinstance(g, list) else [g]))
                for tk in self.toks[self.p + 1:]:
                    if tk.kind in ("NL", "INDENT", "DEDENT", "EOF") or (tk.kind == "OP" and tk.val == "="):
                        break
                    if tk.kind == "NAME" and tk.val in tpn and not existential:
                        self.err(f"`{tk.val}` is a type parameter, so a condition on it goes in the brackets, as in `fn f[T, {tk.val} where {tk.val} > 0](...)`, not after the result type")
                wcond, wtext = self.parse_where_clause()
                if existential:
                    # `?k` names the size of the result: in the condition, `k` is `len(result)`
                    ks = {x.path[0][1:] for g in (getattr(ret, "groups", None) or []) for x in (g if isinstance(g, list) else [g])
                          if (getattr(x, "path", None) or [""])[0].startswith("?")}
                    size_of_result = {k2: Call(Name("len", line=wline), [Arg(None, Name("result", line=wline), None, line=wline)],
                                               None, None, None, line=wline) for k2 in ks}
                    wcond = rename_names(wcond, size_of_result)
                rwhere = ("ensures", wcond, wline, wtext)          # `Int where result >= 0` is an `ensures`
        locals_ = None
        if self.at_op("("):
            locals_ = [p.name for p in self.parse_params()]
        guard = None
        if self.at_name("if"):
            self.next()
            guard = self.parse_expr()
        body = None
        contracts = []
        self.no_block_colon()
        if self.at_op("="):
            self.next()
            body = self.parse_block_or_inline()
        elif self.at_block():
            bline = self.peek().line
            self.expect_nl_indent()
            contracts = self.parse_contract_lines(("requires", "ensures"))
            if self.peek().kind in ("DEDENT", "EOF"):
                self.expect_dedent()          # contracts only: a bodyless member (interface)
            else:
                stmts = self.parse_stmts_until_dedent()
                self.expect_dedent()
                body = Block(stmts, line=bline)
        own_names = {q.name for q in params if q.name}
        size_env = {}                                   # `n` in `Array[T][n]` is the length of its parameter, at run time too
        for q in params:
            sz = array_size_name(q.type) if q.name else None
            if sz is not None and sz not in own_names:
                size_env[sz] = Call(Name("len", line=q.line), [Arg(None, Name(q.name, line=q.line), None, line=q.line)],
                                    None, None, None, line=q.line)
        for prm in params:
            if getattr(prm, "where", None) is not None and prm.name and (body is not None or getattr(self, "in_iface", False)):
                cond = rename_names(prm.where, size_env)
                contracts = [("requires", cond, prm.line, prm.wtext)] + list(contracts)      # also checked on entry, for a function used as a value
        if rwhere is not None:
            contracts = list(contracts) + [rwhere]
        return FnDecl(name, tparams, params, ret, locals_, body, flags, None, None, guard, contracts, line=line)

    def parse_where_clause(self):
        """`where COND` after a result type or a field: the condition and its text as written."""
        self.next()
        wstart = self.p
        cond = self.parse_expr()
        text = ""
        for tk in self.toks[wstart:self.p]:
            text += (" " if tk.sp and text else "") + str(tk.val)
        return cond, text

    def parse_foreign(self):
        """foreign "lib": a block of body-less function declarations (Spec 19a)."""
        line = self.next().line
        lib = "".join(x for x in self.next().val if isinstance(x, str))
        self.no_block_colon()
        self.expect_nl_indent()
        fns = []
        handles = []
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            t0 = self.peek()
            if t0.kind == "NAME" and t0.val == "handle" and self.peek(1).kind == "NAME" \
                    and self.peek(2).kind == "NAME" and self.peek(2).val == "closes":
                self.next()
                hname = self.next().val
                self.next()
                closer = self.next()
                if closer.kind != "NAME":
                    self.err("expected the name of the function that closes the handle", closer)
                handles.append((hname, closer.val, t0.line))
                self.end_line()
                continue
            d = self.try_decl()
            if d is None or d.__class__ is not FnDecl:
                self.err("expected a foreign function declaration")
            if d.body is not None:
                self.err("a foreign function has no body", self.peek())
            fns.append(d)
            self.end_line()
        self.expect_dedent()
        return ForeignDecl(lib, fns, handles, line=line)

    def parse_contract_lines(self, kws):
        """Leading `requires EXPR` / `ensures EXPR` / `invariant EXPR` lines of a block."""
        out = []
        while True:
            self.skip_nl()
            t = self.peek()
            nxt = self.peek(1)
            if t.kind == "NAME" and t.val in kws and not (nxt.kind == "OP" and nxt.val in ("=", ".", ":")) \
                    and nxt.kind not in ("NL", "EOF"):
                if t.val in ("requires", "ensures"):
                    self.err("`requires` and `ensures` are not used: write `where` after a parameter (`n Int where n > 0`) "
                             "or after the result type (`Int where result >= 0`)")
                self.next()
                start = self.p
                e = self.parse_expr()
                text = ""
                for tk in self.toks[start:self.p]:
                    text += (" " if tk.sp and text else "") + str(tk.val)
                self.end_line()
                out.append((t.val, e, t.line, text))
            else:
                break
        return out

    def parse_block_or_inline_body(self):
        return self.parse_block_or_inline()

    def parse_derivs(self):
        derivs = []
        if self.at_name("deriving"):
            self.next()
            derivs.append(self.next().val)
            while self.eat_op(","):
                derivs.append(self.next().val)
        return derivs

    def parse_tuple_decl(self, mods):
        line = self.next().line
        name = self.expect_ident("a tuple name").val
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        positional = None
        head_invariants = []
        head_fields = None
        if self.at_op("(") and not self.peek().sp:
            self.next()
            if self.peek().kind == "NAME" and self.type_follows(1):
                head_fields = []              # `tuple Point(x Int, y Int)`: the fields written on the header line
                while not self.at_op(")"):
                    flazy = self.at_name("lazy") and self.peek(1).kind == "NAME" and self.type_follows(2)
                    if flazy:
                        self.next()                   # `lazy rest Stream`: a lazy field, set at construction, read on first use
                    ft = self.next()
                    if ft.kind != "NAME":
                        self.err("expected a field name", ft)
                    self.no_decl_colon("a field")
                    fty = self.parse_type()
                    if self.at_name("where"):
                        fcond, ftext = self.parse_where_clause()
                        head_invariants.append(("invariant", fcond, ft.line, ftext))
                    fdef = self.parse_expr() if self.eat_op("=") else None
                    head_fields.append(FieldDecl(ft.val, fty, fdef, None, lazy=flazy, line=ft.line))
                    if not self.eat_op(","):
                        break
                self.expect_op(")")
                if not head_fields:
                    self.err("a tuple needs at least one field")
            else:
                positional = []
                while not self.at_op(")"):
                    positional.append(self.parse_type())
                    if not self.eat_op(","):
                        break
                self.expect_op(")")
                head_fields = [FieldDecl(None, t, None, None, line=line) for t in positional]
        derivs = self.parse_derivs()
        fields = []
        invariants = head_invariants
        props = []
        self.no_block_colon()
        if self.at_block():
            self._invariants = invariants
            self._props = props
            fields = self.parse_field_decls()
        if fields and any(f.name is None for f in fields) and any(f.name is not None for f in fields):
            self.err(f"`{name}` mixes named and unnamed fields: all of a tuple's fields are named or all are unnamed")
        if head_fields is not None:
            if fields:
                self.err(f"`{name}` has its fields in the parentheses, so its indented body can hold only `invariant` lines and properties that have no stored value: write the fields in one place")
            fields = head_fields
        vis = None
        for m in mods:
            if m in ("export", "internal"):
                vis = m
        return TupleDecl(name, tparams, fields, derivs, positional, vis, invariants, props or None, line=line)

    # ------------------------------------------------------------ properties
    def property_ahead(self):
        """`property name: T`, `property[n] name: T`, `lazy property ...`, `static property ...` (a field may still be called `property`)."""
        i = 0
        while self.peek(i).kind == "NAME" and self.peek(i).val in ("static", "lazy"):
            i += 1
        t = self.peek(i)
        if not (t.kind == "NAME" and t.val == "property"):
            return False
        n = self.peek(i + 1)
        if n.kind == "NAME" and n.val in ("static", "lazy"):
            self.err_at(t.line, f"`{n.val}` must come before `property`: write `{n.val} property ...`")
        if n.kind == "OP" and n.val == "[":
            return True
        return n.kind == "NAME" and (self.type_follows(i + 2) or self.at_op(":", i + 2))

    def err_at(self, line, msg):
        raise MoxieSyntaxError(msg, line, 0, self.file)

    def parse_property(self):
        mods = set()
        while self.peek().kind == "NAME" and self.peek().val in ("static", "lazy"):
            m = self.next().val
            if m in mods:
                self.err(f"`{m}` twice")
            mods.add(m)
        line = self.next().line                      # property
        cap = None
        if self.at_op("["):
            self.next()
            ct = self.next()
            if ct.kind != "INT" or not isinstance(ct.val, int) or ct.val < 1:
                self.err("the number in `property[n]` is how many observers the property can have, a positive integer", ct)
            cap = ct.val
            self.expect_op("]")
        name = self.expect_ident("a property name").val
        self.no_decl_colon("a property")
        typ = self.parse_type()
        default = None
        if self.at_op("="):
            self.next()
            default = self.parse_expr()
        self.eat_op(",")
        get = set_ = did = will = None
        priv = False
        if self.peek().kind == "NL" and self.peek(1).kind == "INDENT" and self.peek(2).kind == "NAME" \
                and self.peek(2).val in ("get", "set", "priv", "did_set", "will_set"):
            self.expect_nl_indent()
            while True:
                self.skip_nl()
                if self.peek().kind in ("DEDENT", "EOF"):
                    break
                t = self.next()
                if t.kind != "NAME":
                    self.err("expected `get`, `set`, or `did_set` in a property", t)
                which = t.val
                if which == "priv":
                    if not self.at_name("set"):
                        self.err("`priv` goes in front of `set`: a property's getter is always public", t)
                    self.next()
                    which = "set"
                    priv = True
                if which == "get":
                    if get is not None:
                        self.err(f"`{name}` has two getters", t)
                    if self.at_block() or self.at_op("->"):
                        get = self.parse_body("->", "a getter")
                    else:
                        self.no_block_colon()
                        get = "default"
                elif which == "set":
                    if set_ is not None:
                        self.err(f"`{name}` has two setters", t)
                    pname, ptype = "value", None
                    named = False
                    if self.at_op("("):
                        self.next()
                        pname = self.expect_ident("the name of the new value").val
                        self.no_decl_colon("a setter parameter")
                        if self.type_follows():
                            ptype = self.parse_type()
                        self.expect_op(")")
                        named = True
                    rtype = None
                    if named and not (self.at_block() or self.at_op("->")):
                        rtype = self.parse_type()
                        if not (rtype.__class__ is TName and rtype.path == ["Result"]):
                            self.err(f"a setter that can fail returns a `Result`, as in `set(value) Result[Unit, Error]`", t)
                    if self.at_block() or self.at_op("->"):
                        set_ = (pname, ptype, self.parse_body("->", "a setter"), rtype)
                    elif named:
                        self.err("a setter with a parameter needs a body: `set(value)` and an indented block", t)
                    else:
                        set_ = "default"
                elif which == "will_set":
                    if will is not None:
                        self.err(f"`{name}` has two `will_set` blocks", t)
                    self.expect_op("(")
                    pname = self.expect_ident("the name of the new value").val
                    self.expect_op(")")
                    will = (pname, self.parse_body("->", "`will_set`"))
                elif which == "did_set":
                    if did is not None:
                        self.err(f"`{name}` has two `did_set` blocks", t)
                    self.expect_op("(")
                    pname = self.expect_ident("the name of the old value").val
                    self.expect_op(")")
                    did = (pname, self.parse_body("->", "`did_set`"))
                else:
                    self.err(f"expected `get`, `set`, `will_set`, or `did_set` in a property, not `{which}`", t)
                self.end_line()
            self.expect_dedent()
        bodies = [get if isinstance(get, N) else None,
                  set_[2] if isinstance(set_, tuple) else None,
                  did[1] if did is not None else None,
                  will[1] if will is not None else None]
        uses = any(b is not None and _mentions_field(b) for b in bodies)
        static, lazy = "static" in mods, "lazy" in mods
        if static and lazy:
            self.err_at(line, f"`{name}`: a static property can't also be `lazy`")
        if static:
            if set_ is not None or did is not None or will is not None or priv or cap is not None:
                self.err_at(line, f"`{name}`: a static property is read-only, so it has no `set`, `did_set`, or observer count")
            if uses:
                self.err_at(line, f"`{name}`: a static property stores nothing, so `field` has no meaning there")
            if default is not None and get is not None:
                self.err_at(line, f"`{name}`: a static property has an `= value` or a `get`, not both")
            if default is None and not isinstance(get, N):
                self.err_at(line, f"`{name}`: a static property needs a value (`= expr`) or a `get:` body")
        computed = isinstance(get, N) and not uses
        if lazy:
            if not isinstance(get, N) or uses:
                self.err_at(line, f"`{name}`: a `lazy` property is computed by its `get:` body, which stores nothing")
            if set_ is not None or did is not None or will is not None or default is not None or cap is not None:
                self.err_at(line, f"`{name}`: a `lazy` property has only a `get:` body")
        stored = not static and not lazy and not computed
        if computed and default is not None and not static:
            self.err_at(line, f"`{name}` has no storage (its `get` never uses `field`), so it can't have an `= value`")
        if isinstance(set_, tuple) and set_[3] is not None and (priv or static or lazy):
            self.err_at(line, f"`{name}`: a setter that returns a `Result` is public, so it can't be `priv set`")
        if stored and isinstance(set_, tuple) and not _mentions_field(set_[2]):
            self.err_at(line, f"the setter of `{name}` never stores into `field`, so every write would be lost")
        if (did is not None or will is not None) and not stored:
            self.err_at(line, f"`did_set` and `will_set` go on a property that stores a value, and `{name}` doesn't")
        for b in bodies:
            if b is not None:
                _subst_field(b, name)
        return PropertyDecl(name, typ, default, cap, get, set_, did, priv, stored, lazy, static, None, will, line=line)

    def parse_field_decls(self):
        fields = []
        inline = not (self.peek().kind == "NL" and self.peek(1).kind == "INDENT")
        if not inline:
            self.expect_nl_indent()
        while True:
            if not inline:
                self.skip_nl()
                if self.peek().kind in ("DEDENT", "EOF"):
                    break
            if self.property_ahead():
                if inline:
                    self.err("a property goes on its own line, inside an indented tuple body")
                p = self.parse_property()
                self._props.append(p)
                if p.stored:
                    fields.append(FieldDecl(p.name, p.type, p.default, None, p, line=p.line))
                continue
            t = self.peek()
            if t.kind == "NAME" and t.val == "invariant" and self.peek(1).kind not in ("NL", "EOF") \
                    and not (self.peek(1).kind == "OP" and self.peek(1).val == ":"):
                got = self.parse_contract_lines(("invariant",))
                self._invariants.extend(got)
                continue
            flazy = self.at_name("lazy") and self.peek(1).kind == "NAME" and self.type_follows(2)
            if flazy:
                self.next()                               # `lazy rest Stream`: a lazy field
            t0 = self.peek()
            if (t0.kind == "NAME" and not self.type_follows(1) and not self.at_op(":", 1)) or (t0.kind == "OP" and t0.val == "("):
                typ = self.parse_type()                    # `Int,` on a line of its own: a positional field
                fields.append(FieldDecl(None, typ, None, None, line=t0.line))
                self.eat_op(",")
                if inline and self.peek().kind in ("NL", "EOF"):
                    break
                continue
            t = self.next()
            if t.kind != "NAME":
                self.err("expected a field name", t)
            self.no_decl_colon("a field")
            typ = self.parse_type()
            default = None
            delegate = None
            if self.at_name("where"):
                fline = self.peek().line
                fcond, ftext = self.parse_where_clause()          # `balance Int where balance >= 0` is an `invariant`
                self._invariants.append(("invariant", fcond, fline, ftext))
            if self.at_op("="):
                self.next()
                default = self.parse_expr()
            if self.at_name("delegate"):             # `delegate as D`: a field delegate (its rule runs on each read and write)
                self.next()
                self.expect_name("as")
                delegate = self.parse_type()
            storage = None
            if self.at_name("by"):                   # `by C`: a storage delegate (how the value is stored)
                self.next()
                storage = self.parse_type()
            fields.append(FieldDecl(t.val, typ, default, delegate, lazy=flazy, line=t.line, storage_delegate=storage))
            self.eat_op(",")
            if inline and self.peek().kind in ("NL", "EOF"):
                break
        if not inline:
            self.expect_dedent()
        return fields

    def parse_case_fields(self):
        fields = []
        self.next()
        while not self.at_op(")"):
            flazy = self.at_name("lazy") and self.peek(1).kind == "NAME" and self.type_follows(2)
            if flazy:
                self.next()                                  # `Node(lazy rest Stream)`: a lazy payload field, as in a tuple
            ft = self.peek()
            colon = self.colon_label_at(0, "a case field has no colon: write `Circle(radius Float)`")
            if ft.kind == "NAME" and (colon or (ft.val not in ("any", "static", "readonly") and self.type_follows(1))):
                self.next()
                if colon:
                    self.next()
                fields.append(FieldDecl(ft.val, self.parse_type(), None, None, lazy=flazy, line=ft.line))
            else:
                if flazy:
                    self.err("a lazy case field needs a name: write `lazy rest Stream`")
                fields.append(FieldDecl(None, self.parse_type(), None, None, line=ft.line))
            if not self.eat_op(","):
                break
        self.expect_op(")")
        return fields

    def parse_case_field_lines(self, t):
        """Free style case payload: one field to an indented line, `r Int`, as `Circle(r Int)` has in strict style."""
        fields = []
        self.expect_nl_indent()
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            ft = self.peek()
            if ft.kind != "NAME":
                self.err("a case field is a name and a type on its own line, such as `r Int`", ft)
            self.next()
            self.eat_op(":")
            fields.append(FieldDecl(ft.val, self.parse_type(), None, None, line=ft.line))
            if self.peek().kind not in ("NL", "DEDENT", "EOF"):
                self.err("each field of a case takes a line of its own", self.peek())
        self.expect_dedent()
        if not fields:
            self.err(f"the case `{t.val}` has an indented block but no fields: write its fields on the lines under it, or drop the block", t)
        return fields

    def parse_case_value_lines(self):
        """Free style values of a case of an enum with a header: one `name: value` to an indented line under the case name."""
        vals = []
        self.expect_nl_indent()
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            vals.append(self.parse_arg())
            if self.peek().kind not in ("NL", "DEDENT", "EOF"):
                self.err("each value of a case takes a line of its own", self.peek())
        self.expect_dedent()
        return vals

    def parse_enum_decl(self, mods):
        line = self.next().line
        name = self.expect_ident("an enum name").val
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        header = None
        if self.at_op("(") and not self.peek().sp:
            header = self.parse_params()
        derivs = self.parse_derivs()
        self.no_block_colon()
        self.expect_nl_indent()
        cases = []
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            t = self.expect_ident("a case name")
            ctps = []
            if self.at_op("[") and not self.peek().sp:
                ctps = self.parse_tparams_v2()                 # a case's own type variables, with bounds: `Shown[A Show](v A) Item[String]`
            fields = None
            payload = None
            if self.at_op("(") and not self.peek().sp:
                if header is not None:
                    fields = self.parse_args()                       # the values of the header's fields
                    if self.at_op("(") and not self.peek().sp:
                        payload, fields = fields, self.parse_case_fields()      # then the case's own payload: `Num(line: 0)(n Int) Value[Int]`
                                                                                # (`fields` is the payload; `payload` holds the header values)
                else:
                    fields = self.parse_case_fields()
            elif self.at_block():
                # free style: the case name alone, and its fields on indented lines under it (`r Int`, or `name: value`
                # for a header's values, as in a free-style constructor)
                if header is not None:
                    fields = self.parse_case_value_lines()
                else:
                    fields = self.parse_case_field_lines(t)
            ret = None
            if tparams and self.peek().kind == "NAME" and self.peek().line == t.line:
                ret = self.parse_type()                       # a GADT case states its own result type: `Num(n Int) Value[Int]`
            if ret is not None and header is not None:
                self.err("a case of an enum with a header can't state its own result type: a header and a GADT don't mix (put the shared field in each case's payload instead)", t)
            cases.append(CaseDecl(t.val, fields, ret, ctps, payload, line=t.line))
            self.eat_op(",")
        self.expect_dedent()
        vis = None
        for m in mods:
            if m in ("export", "internal"):
                vis = m
        return EnumDecl(name, tparams, header, cases, derivs, vis, line=line)

    def parse_iface_decl(self, mods):
        line = self.next().line
        name = self.expect_ident("an interface name").val
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        self.no_block_colon()
        members, embeds = self.parse_members(iface=True)
        vis = None
        for m in mods:
            if m in ("export", "internal"):
                vis = m
        return IfaceDecl(name, tparams, members, embeds, vis, "interface", line=line)

    def parse_protocol_decl(self, mods):
        """`protocol Pay(Buyer, Seller, Bank)` with an indented list of steps: `A -> B: Type`, or `R decides` with labelled branches."""
        line = self.next().line
        name = self.expect_ident("a protocol name").val
        self.next()                                   # the `(` of the role list
        roles = [self.expect_ident("a role name").val]
        while self.at_op(","):
            self.next()
            roles.append(self.expect_ident("a role name").val)
        if not self.at_op(")"):
            self.err("the role list is closed with `)`: `protocol Pay(Buyer, Seller, Bank)`")
        self.next()
        steps = self.parse_protocol_steps()
        vis = None
        for m in mods:
            if m in ("export", "internal"):
                vis = m
        return ProtocolDecl(name, roles, steps, vis, line=line)

    def parse_protocol_steps(self):
        """An indented block of protocol steps, closed by its dedent."""
        self.expect_nl_indent()
        steps = []
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            steps.append(self.parse_protocol_step())
        self.expect_dedent()
        return steps

    def parse_protocol_step(self):
        t = self.peek()
        if t.kind == "NAME" and self.at_op("->", 1):
            line = t.line
            sender = self.next().val
            self.next()
            receiver = self.expect_ident("the receiving role").val
            if not self.at_op(":"):
                self.err("a message names its type after a colon: `Buyer -> Seller: Order`")
            self.next()
            ty = self.parse_type()
            self.end_line()
            return ProtoMsg(sender, receiver, ty, line=line)
        if t.kind == "NAME" and self.peek(1).kind == "NAME" and self.peek(1).val == "decides":
            line = t.line
            chooser = self.next().val
            self.next()
            branches = []
            self.expect_nl_indent()
            while True:
                self.skip_nl()
                if self.peek().kind in ("DEDENT", "EOF"):
                    break
                bline = self.peek().line
                label = self.expect_ident("a branch label").val
                branches.append((label, self.parse_protocol_steps(), bline))
            self.expect_dedent()
            return ProtoChoice(chooser, branches, line=line)
        self.err("a protocol step is `A -> B: Type` or `R decides` with branches under it")

    def parse_shape_decl(self, mods):
        """`shape Drawable` with indented method signatures: an interface that a type satisfies by having the methods, with no `impl`."""
        line = self.next().line
        name = self.expect_ident("a shape name").val
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        self.no_block_colon()
        members, embeds = self.parse_members(iface=True)
        vis = None
        for m in mods:
            if m in ("export", "internal"):
                vis = m
        return IfaceDecl(name, tparams, members, embeds, vis, "shape", line=line)

    def parse_impl_decl(self, mods):
        line = self.next().line
        tparams = []
        if self.at_op("["):
            tparams = self.parse_tparams_v2()
        first = self.parse_type()
        iface = None
        target = first
        if self.at_name("for"):
            self.next()
            iface = first
            target = self.parse_type()
        proxy = None
        if self.at_name("proxy") and self.at_op("(", 1):
            if iface is None:
                self.err("`proxy` hands an interface to a field, so it goes in an `impl Interface for Type` header: `impl Printer for Logger proxy(printer)`")
            self.next()
            self.next()
            proxy = self.expect_ident("the name of the field that takes the interface").val
            if not self.eat_op(")"):
                self.err("expected ')' after the field name in `proxy(...)`")
        self.no_block_colon()
        if not self.at_block():
            return ImplDecl(iface, target, tparams, [], proxy is None, proxy, line=line)
        self.impl_for, self.impl_proxy_line = iface is not None, None
        try:
            members, _ = self.parse_members(iface=False)
        finally:
            self.impl_for = False
        if self.impl_proxy_line is not None:
            if proxy is not None:
                self.err("this impl names its proxy twice: once in the header and once on its own line")
            proxy, self.impl_proxy_line = self.impl_proxy_line, None
        return ImplDecl(iface, target, tparams, members, False, proxy, line=line, exports=getattr(members, "exports", None))

    def parse_members(self, iface):
        self.member_depth = getattr(self, "member_depth", 0) + 1
        prev_iface, self.in_iface = getattr(self, "in_iface", False), iface
        try:
            return self._parse_members(iface)
        finally:
            self.member_depth -= 1
            self.in_iface = prev_iface

    def _parse_members(self, iface):
        members = _Members()
        embeds = []
        self.expect_nl_indent()
        while True:
            self.skip_nl()
            if self.peek().kind in ("DEDENT", "EOF"):
                break
            if getattr(self, "impl_for", False) and not members and getattr(self, "member_depth", 0) == 1 \
                    and self.peek().kind == "NAME" and self.peek().val == "proxy" and self.peek(1).kind == "NAME":
                self.next()
                self.impl_proxy_line = self.expect_ident("the name of the field that takes the interface").val
                self.end_line()
                continue
            if not iface and members and self.peek().kind == "NAME" and self.peek().val == "export" and self.peek(1).kind == "NAME" \
                    and self.peek(1).val not in EXPORT_LINE_STOP and getattr(self, "member_depth", 0) == 1:
                self.err("the `export` line goes first in the impl, before any member: `export origin, sum`")
            if not iface and not members and getattr(self, "member_depth", 0) == 1 and not hasattr(members, "exports") \
                    and self.peek().kind == "NAME" and self.peek().val == "export" and self.peek(1).kind == "NAME" \
                    and self.peek(1).val not in EXPORT_LINE_STOP:
                self.err("an `export` list of names is not in the language: write `export` before each `fn` it exports, or `export` over a block of them")
                self.next()
                while self.peek().kind != "NL" and self.peek().kind != "EOF":
                    self.next()
                self.end_line()
                continue
            # the modifiers of a member must be in their slot order; `override` is moved to the front afterwards, so the rule below sees it
            run = []
            while self.peek(len(run)).kind == "NAME" and self.peek(len(run)).val in ("export", "internal", "override", "static", "dynamic"):
                run.append(len(run))
            self.check_mod_order([self.peek(x).val for x in run], self.peek().line)
            if len(run) > 1 and any(self.peek(x).val == "override" for x in run):
                ms = [self.toks[self.p + x] for x in run]
                ms = [m for m in ms if m.val == "override"] + [m for m in ms if m.val != "override"]
                for x, m in zip(run, ms):
                    self.toks[self.p + x] = m
            t = self.peek()
            if t.kind == "NAME" and t.val == "override" and self.peek(1).kind == "NAME" \
                    and self.peek(1).val in ("fn", "static", "property", "lazy", "inline", "export", "internal", "fiber", "pure", "prints", "parks", "impure", "unsafe", "dynamic", "forward"):
                if iface:
                    self.err_at(t.line, "`override` goes in an impl, before the member it overrides; an interface declares the member")
                self.next()
                members.pending = True
                continue
            if members.pending and t.kind == "NAME" and t.val == "type":
                self.err_at(t.line, "`override` goes before a method or a property, not a type")
            if t.kind == "NAME" and t.val == "type" and self.peek(1).kind == "NAME":
                self.next()
                nm = self.next().val
                ty = None
                if self.eat_op("="):
                    ty = self.parse_type()
                members.append(AliasDecl("assoc", nm, [], ty, None, line=t.line))
                self.end_line()
                continue
            if t.kind == "NAME" and t.val == "static" and self.peek(1).kind == "NAME" and self.peek(1).val == "property":
                if iface:
                    # `static property max Int` in an interface: each type must give a static value `max` of that type
                    self.next()
                    self.next()
                    nm = self.expect_ident("a property name").val
                    ty = self.parse_type()
                    members.append(FnDecl("__get_" + nm, [], [], ty, None, None, {"static"}, None, None, None, [], role="static_getter", line=t.line))
                    self.end_line()
                    continue
                # `static property max = 10` in an impl: parse_program moves it onto the tuple it belongs to
                members.append(self.parse_property())
                continue
            if t.kind == "NAME" and t.val == "decorate" and not iface and self.peek(1).kind == "NAME" and not self.at_op("=", 1):
                self.next()                                     # `decorate w1, w2` above a method of an impl
                decs = [self.parse_expr()]
                while self.eat_op(","):
                    decs.append(self.parse_expr())
                self.skip_nl()
                if self.peek().kind == "NAME" and self.peek().val == "decorate":
                    self.err("put all the decorators of a method on one `decorate` line, as `decorate w1, w2`")
                d = self.try_decl()
                if d is None or d.__class__ is not FnDecl:
                    self.err("`decorate` goes on the line above a `fn` declaration", t)
                d.decorators = decs
                members.append(d)
                continue
            if t.kind == "NAME" and t.val in ("fn", "static", "inline", "export", "internal", "fiber", "pure", "prints", "parks", "impure", "unsafe", "dynamic", "forward"):
                d = self.try_decl()
                if d is None:
                    self.err("expected a method declaration")
                members.append(d)
                if self.eat_op(","):
                    continue
                self.end_line()
                continue
            if iface and t.kind == "NAME" and t.val == "property" and self.peek(1).kind == "NAME":
                self.next()
                nm = self.expect_ident("a property name").val
                self.no_decl_colon("a property")
                ty = self.parse_type()
                self.eat_op(",")
                need = set()
                if self.peek().kind == "NL" and self.peek(1).kind == "INDENT" and self.peek(2).kind == "NAME" \
                        and self.peek(2).val in ("get", "set"):
                    self.expect_nl_indent()
                    while True:
                        self.skip_nl()
                        if self.peek().kind in ("DEDENT", "EOF"):
                            break
                        w = self.next()
                        if w.kind != "NAME" or w.val not in ("get", "set"):
                            self.err("an interface lists a property's accessors bare: `get`, `set`", w)
                        need.add(w.val)
                        self.eat_op(",")
                    self.expect_dedent()
                need = need or {"get", "set"}
                pd = PropertyDecl(nm, ty, None, None, None, None, None, False, False, False, False, need, line=t.line)
                members.append(FieldDecl(nm, ty, None, None, pd, line=t.line))
                self.end_line()
                continue
            if iface and t.kind == "NAME":
                # embedded interface or property
                colon = self.colon_label_at(0, "an interface field has no colon: write the name and then its type")
                if colon or (t.val not in ("any", "static", "readonly") and self.type_follows(1)):
                    nm = self.next().val
                    if colon:
                        self.next()
                    ty = self.parse_type()
                    members.append(FieldDecl(nm, ty, None, None, line=t.line))
                else:
                    embeds.append(self.parse_type())
                if self.eat_op(","):
                    continue
                self.end_line()
                continue
            # property inside an impl:  name Type = expr  /  name = expr
            if t.kind == "NAME":
                a = self.try_assign()
                if a is not None:
                    members.append(a)
                    self.end_line()
                    continue
            self.err(f"unexpected {self.describe(t)} in a declaration block")
        self.expect_dedent()
        out = _Members(group_fns(members))
        out.exports = getattr(members, "exports", None)     # the impl's export line, if it has one
        return out, embeds


def _walk_field(node, fn):
    if isinstance(node, N):
        fn(node)
        for f in node._fields:
            _walk_field(getattr(node, f, None), fn)
    elif isinstance(node, (list, tuple)):
        for x in node:
            _walk_field(x, fn)
    elif isinstance(node, dict):
        for x in node.values():
            _walk_field(x, fn)


def _mentions_field(body):
    hit = []
    _walk_field(body, lambda n: hit.append(1) if n.__class__ in (Name, PBind) and n.name == "field" else None)
    return bool(hit)


def _subst_field(body, new):
    """Inside an accessor, `field` is the property's own stored value: rename it to the field's name."""
    def sub(n):
        if n.__class__ in (Name, PBind) and n.name == "field":
            n.name = new
    _walk_field(body, sub)


def _as_block(b, line):
    return b if b.__class__ is Block else Block([b], line=line)


def _with_setter(td, p, ln):
    """`set_NAME(value) Result[Self, Error]`: the visible function for a property whose setter can fail. It runs the setter on
    a copy and returns the changed tuple, or the setter's `Err`; the original is untouched either way."""
    import copy
    src = (f"fn set_{p.name}(value Int) Result[Int, Error]\n"
           f"  c = self\n  c.__set_{p.name}(value)?\n  Ok(c)\n")
    fn = parse_program(src, "<generated>").stmts[0]
    me = TName([td.name], [[TName([tp.name], []) for tp in td.tparams]] if td.tparams else [])
    fn.flags = set(fn.flags or ()) | {"generated"}
    fn.params[0].type = copy.deepcopy(p.set[1] or p.type)
    fn.ret = TName(["Result"], [[me, TName(["Error"], [])]])
    def lines(n):
        if isinstance(n, N):
            n.line = ln
            for f in n._fields:
                lines(getattr(n, f, None))
        elif isinstance(n, (list, tuple)):
            for x in n:
                lines(x)
    lines(fn)
    return fn


_DELEGATE_BUSY = set()
SEARCH_DIR = [None]        # where imported packages are found, set by the interpreter before it parses the entry file


def failing_delegates(stmts):
    """The names of the types in `stmts` whose `set_value` returns a `Result`."""
    failing = set()
    for s in stmts:
        if s.__class__ is ImplDecl and s.target.__class__ is TName and s.target.path:
            for m in s.members or []:
                for fn in (m.clauses if m.__class__ is FnGroup else [m]):
                    if fn.__class__ is FnDecl and fn.name == "set_value" and fn.ret.__class__ is TName and fn.ret.path == ["Result"]:
                        failing.add(s.target.path[-1])
    return failing


def imported_failing_delegates(stmts, file):
    """The same for the packages this module imports, so a delegate declared elsewhere gets its `set_NAME` too."""
    import os
    from .packages import package_files, parse_package
    from .stdpkg import find_std
    out = set()
    for s in stmts:
        if s.__class__ is not ImportDecl:
            continue
        try:
            base = SEARCH_DIR[0] if SEARCH_DIR[0] is not None else (os.path.dirname(os.path.abspath(file)) if file and not file.startswith("<") else None)
            found = package_files(base, s.pkg)
            if found is not None:
                paths = found[0]
            else:
                one = find_std(s.pkg)
                paths = [one] if one else []
            if not paths or any(p in _DELEGATE_BUSY for p in paths):
                continue
            _DELEGATE_BUSY.update(paths)
            try:
                out |= failing_delegates(parse_package(paths)[1].stmts)
            finally:
                _DELEGATE_BUSY.difference_update(paths)
        except Exception:
            continue
    return out


def _type_var_names(t, declared):
    """The bare names in a type's arguments that are type variables of the impl (`Box[T]` has `T`): not a built-in type, and not
    a type the file declares."""
    from .check_base import BASIC_TYPE_NAMES
    out = []
    for g in getattr(t, "groups", None) or []:
        for a in g:
            if a.__class__ is TName and len(a.path) == 1 and not a.groups:
                nm = a.path[0]
                if nm not in BASIC_TYPE_NAMES and nm not in declared and nm not in out:
                    out.append(nm)
            elif a.__class__ is TName:
                for nm in _type_var_names(a, declared):
                    if nm not in out:
                        out.append(nm)
    return out


def expand_decorators(stmts, file=None):
    """`decorate w1, w2` above a fn becomes declarations: `name~raw`, the body; `name~dec = w1(w2(name~raw))`, the decorated
    function, built once when the file loads; and `name`, which calls `name~dec` with its own parameters. A call to `name`
    inside the body calls the wrapper, so recursion is decorated too. A method in a concrete `impl` is the same, with
    `Type.name~raw` as the function value, so `self` and `ref self` pass through the wrapper. A generic fn keeps its type
    parameters: its decorated copy is a generic fn that applies the decorators on each call. A method of a generic `impl`
    (or a method with its own type parameters) is decorated inside its impl: the raw body, then the decorated copy as a
    method that applies the decorators to it, then the wrapper, in that order."""
    out = []
    declared = {st.name for st in stmts if st.__class__ in (TupleDecl, EnumDecl, AliasDecl, IfaceDecl) and getattr(st, "name", None)}
    for s in stmts:
        if s.__class__ is ImplDecl and any(m.__class__ is FnDecl and getattr(m, 'decorators', None) for m in s.members or []):
            if s.target.__class__ is not TName or len(s.target.path) != 1:
                _dec_fail(s.members[0], file, "only methods of a named type can be decorated")
            owner = s.target.path[0]
            generic_impl = bool(s.tparams or s.target.groups or _type_var_names(s.target, declared))
            members, extra = [], []
            for m in s.members:
                if m.__class__ is FnDecl and getattr(m, 'decorators', None):
                    if generic_impl or m.tparams:
                        if s.iface is not None:
                            _dec_fail(m, file, "a method of an interface impl can't be decorated when the impl is generic or the method is generic yet")
                        members += _generic_method_parts(m, file, owner, s.target)
                    else:
                        raw_m, dec_s, wrap_m = _decorated_parts(m, file, owner)
                        members += [raw_m, wrap_m]
                        extra.append(dec_s)
                else:
                    members.append(m)
            s.members = members
            out.append(s)
            out += extra
            continue
        if s.__class__ is not FnDecl or not getattr(s, "decorators", None):
            out.append(s)
            continue
        out += _decorated_parts(s, file, None)
    return out


def _generic_method_parts(m, file, owner, target):
    """A decorated method of a generic impl, or a method with its own type parameters: `Type~m~raw` (the body), `Type~m~dec`
    (the decorators applied to a lambda that calls the raw body, with the receiver and the parameters), and `m` (calls the
    decorated copy). They are members of the same impl, in that order, so each one is declared before its use."""
    import copy
    ln = m.line
    if m.label is not None:
        _dec_fail(m, file, "a labeled function can't be decorated")
    if not m.params or m.params[0].name != "self":
        _dec_fail(m, file, "a method that is decorated, and is generic, must take `self` as its first parameter")
    for prm in m.params[1:]:
        if prm.mod not in (None, "ref") or prm.pack is not None or prm.default is not None or prm.name is None:
            _dec_fail(m, file, f"a parameter `{prm.name}` with a default, a pack, or a modifier other than `ref` can't be passed through a decorator yet")
    prefix = f"{owner}~{m.name}"
    raw_name, dec_name = f"{prefix}~raw", f"{prefix}~dec"
    visibility = {"export", "internal"}
    flags = set(m.flags or ()) - visibility - {"override"}
    own = list(m.tparams or [])
    recv_mod = m.params[0].mod
    raw = FnDecl(raw_name, own, m.params, m.ret, m.locals, m.body, flags, None, None, m.guard, m.contracts, line=ln)
    raw.decorators = m.decorators
    rest = m.params[1:]
    # the lambda that the decorators wrap: it takes the receiver and the arguments, and calls the raw body
    lam_params = [Param(name="recv_", type=copy.deepcopy(target), mod=recv_mod, line=ln)]
    lam_args = [Arg(None, Name("recv_", line=ln), recv_mod, line=ln)]
    for i, prm in enumerate(rest):
        lam_params.append(Param(name=f"arg{i}", type=copy.deepcopy(prm.type), mod=prm.mod, line=ln))
        lam_args.append(Arg(None, Name(f"arg{i}", line=ln), prm.mod, line=ln))
    lam = Lambda(lam_params, Block([ExprStmt(Call(Field(Name(owner, line=ln), raw_name, line=ln), lam_args, None, line=ln), line=ln)], line=ln),
                 None, None, m.ret, line=ln)
    lam_name = f"{prefix}~lam"
    inner = Name(lam_name, line=ln)
    for d in reversed(m.decorators):                          # the first decorator listed is the outermost
        inner = Call(d, [Arg(None, inner, None, line=ln)], None, line=ln)
    dec_args = [Arg(None, Name("self", line=ln), recv_mod, line=ln)]
    dec_args += [Arg(None, Name(p.name, line=ln), p.mod, line=ln) for p in rest]
    dec_body = Block([Assign(PBind(lam_name, line=ln), lam, None, "=", None, line=ln),
                      ExprStmt(Call(inner, dec_args, None, line=ln), line=ln)], line=ln)
    dec_flags = {f for f in ("self_recv", "ref_self") if f in m.flags}
    dec = FnDecl(dec_name, own, m.params, m.ret, None, dec_body, dec_flags, None, None, None, [], line=ln)
    wrap_args = [Arg(None, Name("self", line=ln), recv_mod, line=ln)]
    wrap_args += [Arg(None, Name(p.name, line=ln), p.mod, line=ln) for p in rest]
    body = Block([ExprStmt(Call(Field(Name(owner, line=ln), dec_name, line=ln), wrap_args, None, line=ln), line=ln)], line=ln)
    wrapper = FnDecl(m.name, own, m.params, m.ret, None, body, set(m.flags or ()), None, None, None, m.contracts, line=ln)
    return [raw, dec, wrapper]


def _dec_fail(s, file, msg):
    raise MoxieSyntaxError(f"`decorate` on `{s.name}`: {msg}", s.line, 0, file)


def _decorated_parts(s, file, owner):
    """The raw body, the decorated binding (a top-level value), and the wrapper, for one decorated fn. For a method,
    `owner` is the impl's type; the raw body is then a method of that type and the binding is the function `Owner.raw`."""
    ln = s.line
    if s.tparams and owner:
        _dec_fail(s, file, "a generic method can't be decorated yet")
    if s.label is not None:
        _dec_fail(s, file, "a labeled function can't be decorated")
    prefix = f"{owner}~{s.name}" if owner else s.name
    raw_name, dec_name = f"{prefix}~raw", f"{prefix}~dec"
    visibility = {"export", "internal"}
    flags = set(s.flags or ()) - visibility - {"override"}
    tps = list(s.tparams or [])                               # a generic fn's decorated copy is generic too
    raw = FnDecl(raw_name, tps, s.params, s.ret, s.locals, s.body, flags, None, None, s.guard, s.contracts, line=ln)
    raw.decorators = s.decorators                             # the checker costs the wrapper as the body plus these
    target = Field(Name(owner, line=ln), raw_name, line=ln) if owner else Name(raw_name, line=ln)
    inner = target
    for d in reversed(s.decorators):                          # the first decorator listed is the outermost
        inner = Call(d, [Arg(None, inner, None, line=ln)], None, line=ln)
    args = []
    for prm in s.params or []:
        if prm.mod not in (None, "ref") or prm.pack is not None or prm.default is not None or prm.name is None:
            _dec_fail(s, file, f"a parameter `{prm.name}` with a default, a pack, or a modifier other than `ref` can't be passed through a decorator yet")
        args.append(Arg(None, Name(prm.name, line=ln), prm.mod, line=ln))
    if tps:
        # a generic copy cannot be a value of a type that mentions T, so it is a function that applies the decorators to the raw
        # body on each call; the wrapper calls it, so the decorators (and their effects) are costed as for a plain fn
        gbody = Block([ExprStmt(Call(inner, args, None, line=ln), line=ln)], line=ln)
        dec = FnDecl(dec_name, tps, s.params, s.ret, None, gbody, set(), None, None, None, [], line=ln)
    else:
        dec = Assign(PBind(dec_name, line=ln), inner, None, "=", None, line=ln)
        dec.dec_raw = raw
    body = Block([ExprStmt(Call(Name(dec_name, line=ln), args, None, line=ln), line=ln)], line=ln)
    wrapper = FnDecl(s.name, tps, s.params, s.ret, None, body, set(s.flags or ()), None, None, None, s.contracts, line=ln)
    if owner:
        return raw, dec, wrapper
    fwd_flags = (set(s.flags or ()) - {"pure", "impure", "prints", "parks", "tailrec", "inline", "fiber"}) | {"forward"}
    fwd = FnDecl(s.name, tps, s.params, s.ret, None, None, fwd_flags, None, None, None, [], line=ln)
    return [fwd, raw, dec, wrapper]        # the wrapper's name is declared first, so the body's self-calls resolve to it


def expand_delegates(stmts, file=None):
    """For a delegate field whose `set_value` returns a `Result` (declared in this module or in an imported package), a visible
    `set_NAME(v) Result[Self, Error]` in an implicit impl, like the one a property with a failing setter gets."""
    import copy
    failing = failing_delegates(stmts)
    if any(s.__class__ is TupleDecl and any(f.delegate is not None for f in s.fields or []) for s in stmts):
        failing |= imported_failing_delegates(stmts, file)
    out = []
    for s in stmts:
        out.append(s)
        if s.__class__ is not TupleDecl:
            continue
        members = []
        for f in s.fields or []:
            d = f.delegate
            if d is None or d.__class__ is not TName or d.path[-1] not in failing:
                continue
            ln = s.line
            src = f"fn set_{f.name}(value Int) Result[Int, Error]\n  __set_delegate(self, \"{f.name}\", value)\n"
            fn = parse_program(src, "<generated>").stmts[0]
            fn.flags = set(fn.flags or ()) | {"generated"}
            fn.params[0].type = copy.deepcopy(f.type)
            fn.ret = TName(["Result"], [[TName([s.name], [[TName([tp.name], []) for tp in s.tparams]] if s.tparams else []),
                                         TName(["Error"], [])]])
            members.append(fn)
        if members:
            groups = [[TName([tp.name], []) for tp in s.tparams]] if s.tparams else []
            out.append(ImplDecl(None, TName([s.name], groups), [], members, False, line=s.line))
    return out


def bind_constants(stmts):
    """`MAXN = 5` binds a value, as `maxn = 5` does: a capital letter is a habit for constants, and no language enforces habits.  It is
    read as a pattern for an enum case only when `MAXN` is a case declared in this file or `Some`/`None`/`Ok`/`Err`."""
    cases = {"Some", "None", "Ok", "Err"}

    def walk(x, find):
        if isinstance(x, list) or isinstance(x, tuple):
            for y in x:
                walk(y, find)
        elif hasattr(x, "_fields"):
            find(x)
            for f in x._fields:
                walk(getattr(x, f, None), find)

    def collect(x):
        if x.__class__.__name__ == "EnumDecl":
            cases.update(c.name for c in x.cases or [])

    def fix(x):
        if x.__class__.__name__ == "Assign":
            tg = x.targets
            if tg.__class__.__name__ == "PCon" and len(tg.path) == 1 and tg.args is None and tg.path[0] not in cases:
                x.targets = PBind(tg.path[0], line=tg.line)

    walk(list(stmts), collect)
    walk(list(stmts), fix)
    return stmts


def expand_dyn(stmts, file=None):
    """`type P(name String, age Int) deriving dyn`: an inherent `impl` with `to_dyn(self) json.Dyn` and
    `static dynamic fn from_dyn(d json.Dyn) Result[P, Error]`, written out at compile time from the field types (no reflection).
    Fields may be `Int`, `Float`, `Bool`, `String`, a `List` of those, or another tuple or enum that also derives `dyn`.
    An enum is a map with the case name under `"case"` and the case's named fields beside it: `{"case": "Rect", "w": 2.0, "h": 3.0}`."""
    out = []
    for s in stmts:
        out.append(s)
        if s.__class__ not in (TupleDecl, EnumDecl) or "dyn" not in (s.derivs or []):
            continue
        ln = s.line
        is_enum = s.__class__ is EnumDecl

        def fail(msg, s=s, ln=ln):
            raise MoxieSyntaxError(f"`deriving dyn` on `{s.name}`: {msg}", ln, 0, file)
        tps = [tp.name for tp in getattr(s, "tparams", None) or []]
        if any(tp.holes for tp in getattr(s, "tparams", None) or []):
            fail("a type parameter that takes type arguments has no `Dyn` form")
        if not is_enum and not s.fields:
            fail("it needs named fields")

        def to_(t, e, depth, fname):
            if t.__class__ is not TName or not t.path:
                fail(f"field `{fname}` has a type that has no `Dyn` form (a function, tuple type, or other unnamed type)")
            n = t.path[-1]
            if len(t.path) == 1 and n in tps and not t.groups:
                return f"{e}.to_dyn()"
            if n in ("Int", "Float", "Bool"):
                return f"json.Dyn.D{n}({e})"
            if n == "String":
                return f"json.Dyn.DText({e})"
            if n == "List" and t.groups and len(t.groups[0]) == 1:
                v = f"x{depth}"
                return f"json.Dyn.DList({e} |> map(({v}) -> {to_(t.groups[0][0], v, depth + 1, fname)}) |> collect())"
            if n in ("Dict", "Set", "Array", "Result", "Char", "Byte", "Any"):
                fail(f"field `{fname}` is a `{n}`, which has no `Dyn` form yet (use Int, Float, Bool, String, List, Option, a type parameter, or a tuple or enum that derives `dyn`)")
            return f"{e}.to_dyn()"

        def ttext(t):
            if t.__class__ is not TName:
                fail("a field type with no name has no `Dyn` form")
            return ".".join(t.path) + ("[" + ", ".join(ttext(x) for x in t.groups[0]) + "]" if t.groups else "")

        def from_(t, e, depth, fname):
            n = t.path[-1]
            conv = {"Int": "as_int", "Float": "as_float", "Bool": "as_bool", "String": "as_text"}
            if len(t.path) == 1 and n in tps and not t.groups:
                return f"{n}.from_dyn({e})"
            if n in conv:
                return f"{e}.{conv[n]}()"
            if n == "List":
                v = f"x{depth}"
                return f"json.list_of({e}, ({v}) -> {from_(t.groups[0][0], v, depth + 1, fname)})"
            return f"{ttext(t)}.from_dyn({e})"

        def entry(key, value):
            return f'json.Entry(key: "{key}", value: {value})'
        head = (f"impl[{', '.join(t + ' json.Dynable' for t in tps)}] json.Dynable for {s.name}[{', '.join(tps)}]" if tps
                else f"impl json.Dynable for {s.name}")
        self_t = f"{s.name}[{', '.join(tps)}]" if tps else s.name
        if not is_enum:
            entries, reads = [], []
            for f in s.fields:
                entries.append(entry(f.name, to_(f.type, "self." + f.name, 0, f.name)))
                ft = f.type
                if ft.__class__ is TName and ft.path[-1] == "Option" and len(ft.path) == 1 and ft.groups and len(ft.groups[0]) == 1:
                    reads.append(f'{f.name}: json.option_field[{ttext(ft.groups[0][0])}](d, "{f.name}")?')
                else:
                    reads.append(f'{f.name}: {from_(f.type, f"d.field(\"{f.name}\")?", 0, f.name)}?')
            src = (f"{head}\n"
                   f"  fn to_dyn(self) json.Dyn\n    json.Dyn.DMap(json.dict_of(List({', '.join(entries)})))\n"
                   f"  static dynamic fn from_dyn(d json.Dyn) Result[{self_t}, Error]\n    Ok({s.name}({', '.join(reads)}))\n")
        else:
            if not s.cases:
                fail("it needs at least one case")
            to_arms, from_arms = [], []
            for c in s.cases:
                flds = c.fields or []
                if any(not getattr(f, "name", None) for f in flds):
                    fail(f"case `{c.name}` has unnamed fields; name them (`{c.name}(w Float, h Float)`) so the map has a key for each")
                pat = f"{c.name}({', '.join(f.name for f in flds)})" if flds else c.name
                ents = [entry("case", f'json.Dyn.DText("{c.name}")')] + [entry(f.name, to_(f.type, f.name, 0, f.name)) for f in flds]
                to_arms.append(f"      {pat} -> json.Dyn.DMap(json.dict_of(List({', '.join(ents)})))")
                if flds:
                    args = ", ".join(f'{f.name}: {from_(f.type, f"d.field(\"{f.name}\")?", 0, f.name)}?' for f in flds)
                    from_arms.append(f'      "{c.name}" -> Ok({s.name}.{c.name}({args}))')
                else:
                    from_arms.append(f'      "{c.name}" -> Ok({s.name}.{c.name})')
            src = (f"{head}\n"
                   f"  fn to_dyn(self) json.Dyn\n    when self\n" + "\n".join(to_arms) + "\n"
                   f"  static dynamic fn from_dyn(d json.Dyn) Result[{self_t}, Error]\n"
                   f"    tag = d.field(\"case\")?.as_text()?\n    when tag\n" + "\n".join(from_arms) + "\n"
                   f"      _ -> Err(Error(code: 1, message: \"unknown case \\\"${{tag}}\\\" for {s.name}\"))\n")
        impl = parse_program(src, "<generated>").stmts[0]
        impl.line = ln
        out.append(impl)
    return out


def imported_interfaces(stmts, file):
    """The interfaces declared by the packages this module imports, for `proxy`: {name as written in the impl header: declaration}.
    `import pkg` gives `pkg.Iface` (and the package's own types in its signatures become `pkg.T`); `from pkg import Iface` gives `Iface`."""
    import copy, os
    from .packages import package_files, parse_package
    from .stdpkg import find_std
    out = {}
    for s in stmts:
        if s.__class__ is not ImportDecl:
            continue
        try:
            base = SEARCH_DIR[0] if SEARCH_DIR[0] is not None else (os.path.dirname(os.path.abspath(file)) if file and not file.startswith("<") else None)
            found = package_files(base, s.pkg)
            paths = found[0] if found is not None else ([find_std(s.pkg)] if find_std(s.pkg) else [])
            if not paths or any(p in _DELEGATE_BUSY for p in paths):
                continue
            _DELEGATE_BUSY.update(paths)
            try:
                pk = parse_package(paths)[1].stmts
            finally:
                _DELEGATE_BUSY.difference_update(paths)
        except Exception:
            continue
        alias = s.alias or s.pkg[-1]
        own = {x.name for x in pk if x.__class__ in (TupleDecl, EnumDecl, AliasDecl)}

        def qual(t):
            if isinstance(t, list):
                return [qual(x) for x in t]
            if isinstance(t, tuple):
                return tuple(qual(x) for x in t)
            if not hasattr(t, "_fields"):
                return t
            c = copy.copy(t)
            for f in t._fields:
                setattr(c, f, qual(getattr(t, f, None)))
            if c.__class__ is TName and c.path and len(c.path) == 1 and c.path[0] in own:
                c.path = [alias, c.path[0]]
            return c
        for x in pk:
            if x.__class__ is not IfaceDecl:
                continue
            if s.names is None:
                out[f"{alias}.{x.name}"] = qual(x)
            elif x.name in {import_pair(n)[0] for n in s.names}:
                out[x.name] = x
    return out


def expand_proxies(stmts, file=None):
    """`impl Printer for Logger proxy(printer)`: every method of the interface that the impl does not write forwards to the field,
    as `fn name(params) Ret` with the body `self.printer.name(params)`.  The interface must be declared in this module, with plain
    methods: a `static` member, a `ref` method, a `Self` in a signature, a property or an associated type can't be forwarded, and
    the impl says which."""
    import copy
    ifaces = {s.name: s for s in stmts if s.__class__ is IfaceDecl}
    for s in stmts:
        if s.__class__ is not ImplDecl or s.proxy is None:
            continue
        ln = s.line
        if s.iface.__class__ is TName and s.iface.path[-1] not in ifaces:       # a built-in interface (`Show`, ...) has its declaration in the checker
            from .check import Checker
            if s.iface.path[-1] in Checker.builtin_ifaces(Checker(())):
                ifaces[s.iface.path[-1]] = Checker.builtin_ifaces(Checker(()))[s.iface.path[-1]]

        def fail(msg):
            raise MoxieSyntaxError(msg, ln, 0, file)
        iname = s.iface.path[-1] if s.iface.__class__ is TName else None
        decl = ifaces.get(iname)
        if decl is None and s.iface.__class__ is TName:
            decl = imported_interfaces(stmts, file).get(".".join(s.iface.path))
        if decl is None:
            fail(f"`proxy` needs the declaration of `{iname}` in this file to know which methods to forward; "
                 "write the forwarding methods by hand if it is not declared in an imported package")
        sub = {}
        args = s.iface.groups[0] if s.iface.groups else []
        if len(args) != len(decl.tparams or []):
            fail(f"`{iname}` takes {len(decl.tparams or [])} type argument(s), but this `proxy` names {len(args)}")
        for tp, a in zip(decl.tparams or [], args):
            sub[tp.name] = a

        def subst(t):
            if t is None:
                return None
            if t.__class__ is TName:
                if len(t.path) == 1 and not t.groups and t.path[0] in sub:
                    return copy.deepcopy(sub[t.path[0]])
                return TName(list(t.path), [[subst(x) for x in g] for g in (t.groups or [])])
            return copy.deepcopy(t)

        def mentions_self(t):
            if t is None:
                return False
            if t.__class__ is TName:
                return t.path == ["Self"] or any(mentions_self(x) for g in (t.groups or []) for x in g)
            return "Self" in repr(t)
        tdecl = next((x for x in stmts if x.__class__ is TupleDecl and s.target.__class__ is TName and x.name == s.target.path[-1]), None)
        if tdecl is not None:
            fld = next((f for f in tdecl.fields or [] if f.name == s.proxy), None)
            if fld is None:
                fail(f"`proxy({s.proxy})`: `{tdecl.name}` has no field `{s.proxy}`"
                     + (f"; its fields are {', '.join('`' + f.name + '`' for f in tdecl.fields or [])}" if tdecl.fields else ""))
            ft = fld.type
            fname = ft.path[-1] if ft.__class__ is TName and len(ft.path) == 1 else None
            local = fname is not None and any(x.__class__ in (TupleDecl, EnumDecl) and x.name == fname for x in stmts)
            if local and fname != iname and not any(x.__class__ is ImplDecl and x.iface.__class__ is TName and x.iface.path[-1] == iname
                                                    and x.target.__class__ is TName and x.target.path[-1] == fname for x in stmts):
                fail(f"`proxy({s.proxy})`: the field is a `{fname}`, which has no `impl {iname} for {fname}` in this file, so there is nothing to forward to")
        have = {m.name for m in s.members if m.__class__ is FnDecl}
        if decl.embeds:
            fail(f"`proxy` can't forward `{iname}`: it embeds other interfaces ({', '.join(str(getattr(e, 'path', e)) for e in decl.embeds)}); proxy each one in its own impl")
        for m in decl.members:
            if m.__class__ is not FnDecl:
                fail(f"`proxy` can't forward `{iname}`: it has a property or an associated type, which is not a method; write the impl by hand")
            if m.name in have:
                continue
            flags = m.flags or set()
            if "static" in flags:
                fail(f"`proxy` can't forward `{iname}.{m.name}`: it is a `static` member and there is no value to forward it to; write it in the impl")
            if "ref_self" in flags:
                fail(f"`proxy` can't forward `{iname}.{m.name}`: a method that changes its receiver can't be forwarded; write it in the impl")
            if m.tparams:
                fail(f"`proxy` can't forward `{iname}.{m.name}`: it is generic; write it in the impl")
            if any(p.name is None or p.mod or p.variadic or p.default is not None for p in m.params or []):
                fail(f"`proxy` can't forward `{iname}.{m.name}`: its parameters are not all plain names; write it in the impl")
            if mentions_self(m.ret) or any(mentions_self(p.type) for p in m.params or []):
                fail(f"`proxy` can't forward `{iname}.{m.name}`: `Self` in its signature would be the held value's type, not this type; write it in the impl")
            names = ", ".join(p.name for p in m.params or [] if p.name != "self")      # an explicit `self` is the receiver, not an argument
            src = f"fn {m.name}()\n  self.{s.proxy}.{m.name}({names})\n"
            fn = parse_program(src, "<generated>").stmts[0]
            fn.params = copy.deepcopy(m.params)
            for p in fn.params:
                p.type = subst(p.type)
            fn.ret = subst(m.ret)
            fn.flags = set(fn.flags or ()) | (set(flags) - {"static"}) | {"generated"}
            fn.line = ln
            s.members.append(fn)
        s.bodyless = False
    return stmts


class _Members(list):
    """The member list of an interface or impl. `override` before a member sets `pending`, and the next member appended gets
    `override = True` (Kotlin's rule: an impl member that corresponds to an interface member is written `override`)."""
    pending = False

    def append(self, m):
        if self.pending:
            self.pending = False
            if "override" not in (getattr(m, "_fields", None) or ()):
                raise SyntaxError("`override` goes before a method or a property, in an impl")
            m.override = True
        super().append(m)


def expand_props(td):
    """The hidden methods that make a tuple's properties work, as an inherent `impl` for the tuple:
    `__get_NAME` (a computed, lazy, or custom getter, or a static property's value), `__set_NAME` (a custom setter, with a
    `ref` receiver so that `field = ...` writes the stored value), and `__did_set_NAME`."""
    import copy
    members = []
    unit = TName(["Unit"], [])
    for p in td.props:
        ln = p.line
        if p.static:
            body = p.get if isinstance(p.get, N) else Block([ExprStmt(p.default, line=ln)], line=ln)
            members.append(FnDecl("__get_" + p.name, [], [], copy.deepcopy(p.type), None, _as_block(body, ln),
                                  {"static"}, None, None, None, [], role="static_getter", line=ln))
            continue
        if isinstance(p.get, N):
            members.append(FnDecl("__get_" + p.name, [], [], copy.deepcopy(p.type), None, _as_block(p.get, ln),
                                  {"pure"} if p.lazy else set(), None, None, None, [], role="getter", line=ln))
        if isinstance(p.set, tuple):
            pname, ptype, body, rtype = p.set
            prm = Param(None, pname, ptype or copy.deepcopy(p.type), None, None, False, line=ln)
            members.append(FnDecl("__set_" + p.name, [], [prm], copy.deepcopy(rtype or unit), None, _as_block(body, ln),
                                  {"ref_self"}, None, None, None, [], role="setter", line=ln))
            if rtype is not None:
                members.append(_with_setter(td, p, ln))
        if p.will_set is not None:
            pname, body = p.will_set
            prm = Param(None, pname, copy.deepcopy(p.type), None, None, False, line=ln)
            members.append(FnDecl("__will_set_" + p.name, [], [prm], copy.deepcopy(unit), None, _as_block(body, ln),
                                  set(), None, None, None, [], role="will_set", line=ln))
        if p.did_set is not None:
            pname, body = p.did_set
            prm = Param(None, pname, copy.deepcopy(p.type), None, None, False, line=ln)
            members.append(FnDecl("__did_set_" + p.name, [], [prm], copy.deepcopy(unit), None, _as_block(body, ln),
                                  set(), None, None, None, [], role="did_set", line=ln))
    if not members:
        return None
    # `override static property max = 10`: the getter, setter and observers it generates are overrides too
    ovr = {p.name for p in td.props if getattr(p, "override", None)}
    for m in members:
        if re.sub(r"^__(?:will_set|did_set|get|set)_", "", m.name) in ovr:
            m.override = True
    groups = [[TName([tp.name], []) for tp in td.tparams]] if td.tparams else []
    return ImplDecl(None, TName([td.name], groups), [], members, False, line=td.line)


def group_fns(stmts):
    """Adjacent FnDecls sharing a name become a FnGroup."""
    out = []
    for s in stmts:
        if isinstance(s, FnDecl) and out and s.body is not None and s.alias is None:
            prev = out[-1]
            if isinstance(prev, FnGroup) and prev.name == s.name:
                prev.clauses.append(s)
                continue
            if isinstance(prev, FnDecl) and prev.name == s.name and prev.body is not None:
                out[-1] = FnGroup(s.name, [prev, s], line=prev.line)
                continue
        out.append(s)
    return out


def _has_pattern_params(fn):
    for p in fn.params:
        if p.pat is not None:
            return True
    return False


def apply_refined_aliases(prog, file=None):
    """A parameter declared with a refined alias (`type Pos = Int where self > 0`) gets the alias's condition as its own
    `where`, `self` replaced by the parameter's name, so the call-site proof and the run-time `requires` treat it like a written one."""
    import copy
    import re
    ref = {}

    def find(n):
        if isinstance(n, AliasDecl) and n.where is not None and not n.tparams:
            ref[n.name] = n
        elif isinstance(n, list):
            for x in n:
                find(x)
        elif hasattr(n, "_fields"):
            for f in n._fields:
                find(getattr(n, f, None))

    def subst(e, nm):
        if isinstance(e, Name) and e.name == "self":
            return Name(nm, line=e.line)
        if isinstance(e, list):
            return [subst(x, nm) for x in e]
        if isinstance(e, tuple):
            return tuple(subst(x, nm) for x in e)
        if hasattr(e, "_fields"):
            c = copy.copy(e)
            for f in e._fields:
                setattr(c, f, subst(getattr(e, f), nm))
            return c
        return e

    def elem_alias(t):
        """`List[Pos]`, `Array[Pos][N]`, `Set[Pos]`, `Dict[K, Pos]`: the refined alias of the elements (or values), else None."""
        if t.__class__ is not TName or len(t.path) != 1 or t.path[0] not in ("List", "Array", "Set", "Dict") or not t.groups:
            return None
        g = t.groups[0]
        if not isinstance(g, list) or not g:
            return None
        e = g[-1] if t.path[0] == "Dict" else g[0]
        if e.__class__ is TName and not e.groups and ".".join(e.path) in ref:
            return ref[".".join(e.path)], t.path[0]
        return None

    def all_cond(a, kind, nm, line):
        """`every element of nm satisfies the alias's condition`, as a call of `all`, checked when the program runs (nothing about a
        whole collection can be proved at compile time)."""
        item = "item"
        lam = Lambda([Param(None, item, None, None, None, False, None, None, line=line)], subst(a.where, item), None, None, None, line=line)
        src = nm if kind != "Dict" else f"{nm}.values()"
        target = Name(nm, line=line) if kind != "Dict" else Call(Field(Name(nm, line=line), "values", line=line), [], None, line=line)
        cond = Call(Name("all", line=line), [Arg(None, lam, None, line=line), Arg(None, target, None, line=line)], None, line=line)
        text = f"all(({item}) -> {re.sub(r'self', item, a.wtext or '')}, {src})"
        return cond, text

    def walk(n):
        if isinstance(n, FnDecl):
            extra = []
            for prm in n.params or []:
                t = prm.type
                if prm.name and prm.name != "self" and t.__class__ is TName and not t.groups and ".".join(t.path) in ref:
                    a = ref[".".join(t.path)]
                    cond = acond = subst(a.where, prm.name)
                    text = atext = re.sub(r"\bself\b", prm.name, a.wtext or "")
                    if prm.where is not None:
                        cond = AndE(prm.where, cond, line=prm.line)
                        text = f"{prm.wtext} and {text}"
                    prm.where, prm.wtext = cond, text
                    if n.body is not None:
                        extra.append(("requires", acond, prm.line, atext))
            for prm in n.params or []:
                ea = elem_alias(prm.type) if prm.name and prm.name != "self" else None
                if ea is not None and n.body is not None:
                    cond, text = all_cond(ea[0], ea[1], prm.name, prm.line)      # a run-time `requires`: no `where`, so no compile-time proof is asked for
                    extra.append(("requires", cond, prm.line, text))
            if extra:
                n.contracts = extra + list(n.contracts or [])
            ea = elem_alias(n.ret)
            if ea is not None and n.body is not None:
                cond, text = all_cond(ea[0], ea[1], "result", n.line)
                n.contracts = list(n.contracts or []) + [("ensures", cond, n.line, text)]
            rt = n.ret
            if rt.__class__ is TName and not rt.groups and ".".join(rt.path) in ref and n.body is not None:
                a = ref[".".join(rt.path)]                       # a refined result: checked on the way out, as an `ensures` on `result`
                n.contracts = list(n.contracts or []) + [("ensures", subst(a.where, "result"), n.line, re.sub(r"\bself\b", "result", a.wtext or ""))]
        if isinstance(n, Lambda):
            # a lambda's parameter declared with a refined alias, or with its own `where`, is checked on entry, as a function value's is
            extra = []
            for prm in n.params or []:
                t = getattr(prm, "type", None)
                ln = getattr(prm, "line", None) or n.line
                if getattr(prm, "name", None) and t.__class__ is TName and not t.groups and ".".join(t.path) in ref:
                    a = ref[".".join(t.path)]
                    extra.append(("requires", subst(a.where, prm.name), ln, re.sub(r"\bself\b", prm.name, a.wtext or "")))
                if getattr(prm, "where", None) is not None:
                    extra.append(("requires", prm.where, ln, prm.wtext))
            if extra:
                n.contracts = extra + list(getattr(n, "contracts", None) or [])
        if isinstance(n, TupleDecl):
            more = []
            for f in n.fields or []:
                t = f.type
                if f.name and t.__class__ is TName and not t.groups and ".".join(t.path) in ref:
                    a = ref[".".join(t.path)]             # a refined field: an `invariant` on the field, checked at every construction
                    more.append(("invariant", subst(a.where, f.name), f.line if hasattr(f, "line") else n.line, re.sub(r"\bself\b", f.name, a.wtext or "")))
            for f in n.fields or []:
                ea = elem_alias(f.type) if f.name else None
                if ea is not None:
                    cond, text = all_cond(ea[0], ea[1], f.name, f.line if hasattr(f, "line") else n.line)
                    more.append(("invariant", cond, f.line if hasattr(f, "line") else n.line, text))
            if more:
                n.invariants = list(n.invariants or []) + more
        if isinstance(n, list):
            out = []
            for x in n:
                out.append(x)
                if x.__class__ is Assign and x.op == "=" and x.targets.__class__ is PBind and x.ann.__class__ is TName \
                        and not x.ann.groups and ".".join(x.ann.path) in ref:
                    a = ref[".".join(x.ann.path)]                # `x Pos = v`: the value entering a refined alias is checked right after the binding
                    nm = x.targets.name
                    out.append(Refine(nm, subst(a.where, nm), re.sub(r"\bself\b", nm, a.wtext or ""), a.name, line=x.line))
                elif x.__class__ is Assign and x.op == "=" and x.targets.__class__ is PBind and elem_alias(x.ann) is not None:
                    ea = elem_alias(x.ann)                # `xs List[Pos] = ...`: every element is checked right after the binding, when the program runs
                    cond, text = all_cond(ea[0], ea[1], x.targets.name, x.line)
                    out.append(Refine(x.targets.name, cond, text, "", line=x.line))
            n[:] = out
            for x in list(n):
                walk(x)
        elif isinstance(n, tuple):
            for x in n:
                walk(x)
        elif hasattr(n, "_fields"):
            for f in n._fields:
                walk(getattr(n, f, None))
    def wrap_elements(root, params=()):
        """A value put into a `List[Alias]` is checked against the alias: a list constructor's elements (`xs List[Pos] = List(-1)`),
        `xs(i) = v`, `set(xs, i, v)`, and the elements of a list literal added with `+` (`xs + List(v)`). A name counts only when every
        binding of it in the scope has the alias type, so a name reused for another type is left alone. A constant that can never meet
        the alias is refused by the checker; any other value is checked when the program runs."""
        good, bad, ok_binds, plain, plain_names = {}, set(), set(), set(), set()
        for p_ in params:
            ea = elem_alias(p_.type) if p_.type is not None and p_.name else None
            if p_.name:
                if ea is not None:
                    good[p_.name] = ea
                else:
                    bad.add(p_.name)

        def collect(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    collect(y)
            elif hasattr(x, "_fields"):
                if x.__class__ is Assign and x.op == "=" and x.targets.__class__ is PBind and x.ann is not None:
                    ea = elem_alias(x.ann)
                    if ea is not None:
                        good.setdefault(x.targets.name, ea)
                        ok_binds.add(id(x.targets))
                if x.__class__ is Assign and x.op == "=" and x.targets.__class__ is PBind and x.ann is None:
                    plain.add(id(x.targets))              # a plain `xs = v`: a rebinding, which keeps the alias type of a name declared with it
                    plain_names.add(x.targets.name)
                if x.__class__ is PBind and id(x) not in ok_binds and id(x) not in plain:
                    bad.add(x.name)
                for f in x._fields:
                    collect(getattr(x, f, None))
        collect(root)
        bad |= {nm for nm in plain_names if nm not in good}
        names = {nm: ea for nm, ea in good.items() if nm not in bad}
        if not names:
            return

        def item(e, nm):
            ea = names[nm]
            a = ea[0]
            return ElemCheck(e, subst(a.where, "item"), a.wtext or "", a.name, line=getattr(e, "line", 0))

        def in_list(e, nm_):
            return e.__class__ is Name and e.name in names

        def rewrite(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    rewrite(y)
                return
            if not hasattr(x, "_fields"):
                return
            if x.__class__ is Assign and x.op == "=":
                t = x.targets
                if t.__class__ is PPlace and t.expr.__class__ is Call and t.expr.fn.__class__ is Name and t.expr.fn.name in names \
                        and x.value.__class__ is not ElemCheck:
                    x.value = item(x.value, t.expr.fn.name)           # `xs(i) = v`
                elif t.__class__ is PBind and (x.ann is None and t.name in names or x.ann is not None and elem_alias(x.ann) is not None) \
                        and x.value.__class__ is Call and x.value.fn.__class__ is Name and x.value.fn.name == "List":
                    for a in x.value.args or []:                      # `xs List[Pos] = List(v, ...)`, or `xs = List(v, ...)` after it
                        if a.expr is not None and a.mod != "spread" and a.expr.__class__ is not ElemCheck:
                            a.expr = item(a.expr, t.name)
            if x.__class__ is Call and x.fn.__class__ is Name and x.fn.name == "set" and len(x.args or []) >= 3 \
                    and in_list(x.args[0].expr, None) and x.args[2].mod != "spread" and x.args[2].expr.__class__ is not ElemCheck:
                x.args[2].expr = item(x.args[2].expr, x.args[0].expr.name)   # `set(xs, i, v)`
            if x.__class__ is Binary and x.op == "+" and in_list(x.l, None) and x.r.__class__ is Call and x.r.fn.__class__ is Name \
                    and x.r.fn.name == "List":
                for a in x.r.args or []:                              # `xs + List(v, ...)`
                    if a.expr is not None and a.mod != "spread" and a.expr.__class__ is not ElemCheck:
                        a.expr = item(a.expr, x.l.name)
            for f in x._fields:
                rewrite(getattr(x, f, None))
        rewrite(root)

    find(prog)
    ref.update(imported_refined(getattr(prog, "stmts", None) or [], file))

    def lambda_where(n):
        if isinstance(n, Lambda):
            return any(getattr(p_, "where", None) is not None for p_ in n.params or [])
        if isinstance(n, list):
            return any(lambda_where(x) for x in n)
        if isinstance(n, tuple):
            return any(lambda_where(x) for x in n)
        if hasattr(n, "_fields"):
            return any(lambda_where(getattr(n, f, None)) for f in n._fields)
        return False
    if not ref and lambda_where(prog):
        walk(prog)                      # a lambda parameter with its own `where` needs only the lambda rule
    if ref:
        walk(prog)
        fns = []

        def find_fns(x):
            if isinstance(x, list):
                for y in x:
                    find_fns(y)
            elif hasattr(x, "_fields"):
                if x.__class__ is FnDecl:
                    fns.append(x)
                for f in x._fields:
                    find_fns(getattr(x, f, None))
        find_fns(getattr(prog, "stmts", None) or [])
        for fd in fns:
            if fd.body is not None:
                wrap_elements(fd.body, fd.params or [])
        wrap_elements([x for x in getattr(prog, "stmts", None) or [] if x.__class__ is not FnDecl])
    return prog


def imported_refined(stmts, file):
    """The refined aliases of the packages this module imports: `import pkg` gives `pkg.Pos`, `from pkg import Pos` gives `Pos`.  Only an
    alias whose condition uses `self` and literals is taken, since a name from the other package would not mean the same here."""
    import os
    from .packages import package_files, parse_package
    from .stdpkg import find_std
    out = {}
    for s in stmts:
        if s.__class__ is not ImportDecl:
            continue
        try:
            base = SEARCH_DIR[0] if SEARCH_DIR[0] is not None else (os.path.dirname(os.path.abspath(file)) if file and not file.startswith("<") else None)
            found = package_files(base, s.pkg)
            paths = found[0] if found is not None else ([find_std(s.pkg)] if find_std(s.pkg) else [])
            if not paths or any(p in _DELEGATE_BUSY for p in paths):
                continue
            _DELEGATE_BUSY.update(paths)
            try:
                pk = parse_package(paths)[1].stmts
            finally:
                _DELEGATE_BUSY.difference_update(paths)
        except Exception:
            continue
        alias = s.alias or s.pkg[-1]

        def plain(e):
            if isinstance(e, Name):
                return e.name == "self"
            if isinstance(e, (list, tuple)):
                return all(plain(x) for x in e)
            if hasattr(e, "_fields"):
                return all(plain(getattr(e, f, None)) for f in e._fields)
            return True
        for x in pk:
            if x.__class__ is AliasDecl and x.where is not None and not x.tparams and x.vis == "export" and plain(x.where):
                if s.names is None:
                    out[f"{alias}.{x.name}"] = x
                elif x.name in {import_pair(n)[0] for n in s.names}:
                    out[x.name] = x
    return out


# A line of modifiers, followed by an indented block, applies to each declaration in the block:
#     static lazy
#       property w Int
#         get
#           1
# A member's modifiers and the block's are merged, deduplicated, and put in the modifier slot order
# (visibility, override and static, inline and tailrec, effects, pure, unsafe), so the written order does not matter.
BLOCK_MODS = {"static", "export", "internal", "override", "dynamic", "lazy", "inline", "tailrec", "pure", "impure", "unsafe", "prints", "parks"}
BLOCK_STARTS = {"fn", "property", "lazy", "static", "export", "internal", "override", "dynamic", "inline", "tailrec", "pure", "impure", "unsafe", "prints", "parks"}
SLOT = {"export": 0, "internal": 0, "override": 1, "static": 1, "dynamic": 1, "lazy": 1, "inline": 2, "tailrec": 2,
        "impure": 3, "prints": 3, "parks": 3, "pure": 4, "unsafe": 5}

def _merged_modifiers(own, block):
    names = list(dict.fromkeys(block + own))
    return sorted(names, key=lambda m: SLOT.get(m, 9))

def expand_modifier_blocks(toks):
    out, i, n = [], 0, len(toks)
    while i < n:
        t = toks[i]
        at_start = not out or out[-1].kind in ("NL", "INDENT", "DEDENT")
        # the header: one or more modifier words alone on a line, then NL INDENT
        k = i
        header = []
        while k < n and toks[k].kind == "NAME" and toks[k].val in BLOCK_MODS:
            header.append(toks[k].val); k += 1
        if (at_start and header and k + 1 < n and toks[k].kind == "NL" and toks[k + 1].kind == "INDENT"
                and k + 2 < n and toks[k + 2].kind == "NAME" and toks[k + 2].val in BLOCK_STARTS):
            depth, j = 0, k + 1
            while j < n:
                kind = toks[j].kind
                if kind == "INDENT": depth += 1
                elif kind == "DEDENT":
                    depth -= 1
                    if depth == 0: break
                j += 1
            if j >= n:
                out.append(t); i += 1; continue
            body = expand_modifier_blocks(toks[k + 2:j])
            lined, depth, starts, idx = [], 0, True, 0
            # each line at the block's top level: its own leading modifiers, merged with the block's
            def take_line(seq, s):
                own, q = [], s
                while q < len(seq) and seq[q].kind == "NAME" and seq[q].val in BLOCK_MODS:
                    own.append(seq[q].val); q += 1
                return own, q
            while idx < len(body):
                b = body[idx]
                if starts and depth == 0 and b.kind not in ("NL", "INDENT", "DEDENT"):
                    own, q = take_line(body, idx)
                    merged = _merged_modifiers(own, header)
                    for m in merged:
                        lined.append(type(b)("NAME", m, b.line, b.col))
                    idx = q
                    starts = False
                    continue
                if b.kind == "INDENT": depth += 1
                elif b.kind == "DEDENT": depth -= 1
                lined.append(b)
                if b.kind == "NL" and depth == 0:
                    starts = True
                idx += 1
            out.extend(lined)
            i = j + 1
            continue
        out.append(t); i += 1
    return out


def mark_dllists(root):
    """A `DLList` written in the source is a List to the checker: every Name or TName `DLList` is renamed `List` and
    flagged `dl`, so the runtime builds a DLList where the program names one."""
    from .ast import N
    seen = set()
    stack = [root]
    while stack:
        x = stack.pop()
        if isinstance(x, (list, tuple)):
            stack.extend(x)
            continue
        if not isinstance(x, N) or id(x) in seen:
            continue
        seen.add(id(x))
        if x.__class__.__name__ in ("Name", "TName"):
            if x.__class__.__name__ == "Name" and x.name == "DLList":
                x.name, x.dl = "List", True
            elif x.__class__.__name__ == "TName" and x.path == ["DLList"]:
                x.path, x.dl = ["List"], True
        for f in getattr(x, "_fields", ()):
            stack.append(getattr(x, f, None))
    return root


def parse_program(src, file="<input>"):
    from . import pexpr
    pexpr.CAST_STYLE.pop(file, None)
    toks = expand_modifier_blocks(tokenize(src, file))
    p = Parser(toks, file)
    prog = apply_refined_aliases(p.parse_module(), file)
    mark_dllists(prog)
    prog.unit_origin = p.unit_origin
    prog.unit_used = p.unit_used
    return prog
