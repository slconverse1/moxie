"""Core static checks: a conservative pass over the AST (no execution).

Reports, never guessing: mismatched types, undefined names, wrong argument counts,
`ref` mismatches, non-exhaustive `when`, use-after-move, and bounded-integer misuse.
Anything the checker cannot type is "unknown" and never produces an error.
"""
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
from .check_packs import PacksMixin
from .check_setup import SetupMixin
from .check_types import TypesMixin
from .check_patterns import PatternsMixin
from .check_literals import LiteralsMixin
from .check_facts import FactsMixin
from .check_operators import OperatorsMixin
from .check_fields import FieldsMixin
from .check_blocks import BlocksMixin
from .check_control import ControlMixin
from .check_match import MatchMixin
from .check_curry import CurryMixin
from .check_calls import CallsMixin
from .check_sigs import SigsMixin
from .check_methods import MethodsMixin
from .check_generics import GenericsMixin
from .check_pipes import PipesMixin
from .check_fns import FnsMixin
from .check_decls import DeclsMixin
from .check_base import *   # noqa: F401,F403  (module-level helpers, see check_base.py)


class Checker(SetupMixin, TypesMixin, PatternsMixin, LiteralsMixin, FactsMixin, OperatorsMixin, FieldsMixin, BlocksMixin, ControlMixin, MatchMixin, CurryMixin, CallsMixin, SigsMixin, MethodsMixin, GenericsMixin, PipesMixin, FnsMixin, DeclsMixin, RefineMixin, PacksMixin):
    _prelude_types = {}              # by dialect: the tuples and enums the prelude declares in moxie (Output, Key, FileInfo, ...)
    SEPARATE_ROOTS = (FnDecl, FnGroup, ImplDecl, IfaceDecl, TupleDecl, EnumDecl)
    SESSION_OPS = {"send", "recv", "finish", "pick_left", "pick_right", "offer", "send_to", "recv_from", "finish_role", "decide"}
    SCALAR_PARAMS = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64", "Float", "Double",
                     "Decimal", "String", "Bool", "Char"}
    BUILTIN_GENERICS = {"Collection": 1, "List": 1, "Array": 1, "Dict": 2, "Set": 1, "Result": 2, "Stream": 1, "Ring": 1, "Atom": 1, "Future": 1, "ChanR": 1, "ChanW": 1, "FutureR": 1, "FutureW": 1}
    SESSION_DUAL = {"Send": "Recv", "Recv": "Send", "Pick": "Offer", "Offer": "Pick"}
    BUILTIN_IFACE_SRC = (
        "interface Show\n  fn show(self) String\n"
        "interface Read\n  static fn read(text String) Result[Self, Error]\n"
        "interface Equatable\n  fn ==(self, other Self) Bool\n"
        "interface Ordered\n  fn <(self, other Self) Bool\n"
        "interface Addable\n  fn +(self, other Self) Self\n  static fn zero() Self\n"
        "interface Numeric\n  fn -(self, other Self) Self\n  fn *(self, other Self) Self\n  fn /(self, other Self) Self\n  static fn one() Self\n"
        "interface Contravariant[F[_]]\n  fn contramap[A, B](self F[A], f (B) -> A) F[B]\n"
        "interface Functor[F[_]]\n  fn fmap[A, B](self F[A], f (A) -> B) F[B]\n"
        "interface Applicative[F[_]]\n  static fn pure[A](a A) F[A]\n  fn ap[A, B](self F[(A) -> B], x F[A]) F[B]\n"
        "interface Monad[F[_]]\n  static fn pure[A](a A) F[A]\n  fn fmap[A, B](self F[A], f (A) -> B) F[B]\n  fn ap[A, B](self F[(A) -> B], x F[A]) F[B]\n  fn flat_map[A, B](self F[A], f (A) -> F[B]) F[B]\n")
    INTW = {"Int8": (True, 8), "Int16": (True, 16), "Int32": (True, 32), "Int64": (True, 64), "Int": (True, 64),
            "UInt8": (False, 8), "UInt16": (False, 16), "UInt32": (False, 32), "UInt64": (False, 64)}
    SUFFIX_TYPE = {"u8": "UInt8", "u16": "UInt16", "u32": "UInt32", "u64": "UInt64", "i8": "Int8", "i16": "Int16", "i32": "Int32", "i64": "Int64"}
    SCAL = {"Int", "Float", "String", "Bool", "Char", "Decimal", "Unit"}
    FIT = {"Int8": (-128, 127), "Int16": (-32768, 32767), "Int32": (-2**31, 2**31 - 1),
           "Int64": (-2**63, 2**63 - 1), "Int": (-2**63, 2**63 - 1), "UInt8": (0, 255),
           "UInt16": (0, 65535), "UInt32": (0, 2**32 - 1), "UInt64": (0, 2**64 - 1)}
    class _Bail(Exception):
        pass
    DYN_READS = ("field", "at", "as_bool", "as_int", "as_float", "as_text", "as_list", "from_dyn")
    UNIT_FNS = ("abs", "sqrt", "pow", "floor", "ceil", "round", "product", "magnitude")
    sig_mode = False                # True only in the checker that reads sigs.py, where `Collection` is a real type
    _sigs = {}                      # by dialect: GC[0] False (moxie) or True (moxie/gc)
    _varsigs = {}                   # by dialect: builtin name -> one flag per signature clause, True when variadic
    RES_NAMED = {"Io", "Listener", "Udp", "Child", "Terminal", "Duration", "Error", "Wire"}        # built-in types that are exactly themselves
    OPTIONS = {"retry": {"when": None}, "par_map": {"limit": "Int"}, "par_traverse": {"limit": "Int"}, "par_map_all": {"limit": "Int"}, "connect": {"timeout": None}, "accept": {"timeout": None}, "wait_child": {"timeout": None},
               "run_command": {"stdin": "String", "timeout": None, "env": ("app", "Dict", ("String", "String")), "cwd": "String"},
               "spawn": {"env": ("app", "Dict", ("String", "String")), "cwd": "String"}}
    BUILTIN_RET = {"is_subset": "Bool", "is_superset": "Bool", "is_disjoint": "Bool", "len": "Int", "trim": "String", "starts_with": "Bool", "ends_with": "Bool", "is_ok": "Bool", "is_err": "Bool",
                   "is_nan": "Bool", "is_inf": "Bool", "is_finite": "Bool", "show": "String", "sqrt": "Float",
                   "is_canceled": "Bool", "hash": "Int", "hostname": "String", "cwd": "String", "os_name": "String",
                   "temp_dir": "String", "path_join": "String", "char_count": "Int", "grapheme_count": "Int"}
    BUILTIN_VALUE_TYPES = {"Int", "Float", "Bool", "String", "Char", "Unit", "Byte"}
    _prelude_methods = None
    BUILTIN_HEADS = {"List", "Array", "Dict", "Set", "Ring", "Option", "Result", "Stream"}
    OP_NEEDS = {"==": ({"Equatable", "Hashable"}, "Equatable"), "!=": ({"Equatable", "Hashable"}, "Equatable"),
                "<": ({"Ordered"}, "Ordered"), ">": ({"Ordered"}, "Ordered"), "<=": ({"Ordered"}, "Ordered"),
                ">=": ({"Ordered"}, "Ordered"), "+": ({"Addable", "Numeric"}, "Addable"),
                "-": ({"Numeric"}, "Numeric"), "*": ({"Numeric"}, "Numeric"), "/": ({"Numeric"}, "Numeric"),
                "%": ({"Numeric"}, "Numeric")}
    SCALAR_TYPES = {"Int", "Float", "Double", "LongDouble", "Decimal", "String", "Bool", "Char", "Unit", "Self", "Secret", "Never", "Any", "BigInt",
                    "Duration", "Time", "Date", "Error", "Range", "Timer", "Cancel", "Io", "Listener", "Udp", "Child", "Terminal",
                    "Connection", "Packet", "Stream", "Ring", "Atom", "Future", "Chan", "Byte", "UInt", "Locale", "Gen", "Wire"}
    OP_NAMES = {"+", "-", "*", "/", "%"}           # the operators an `impl` can give a type with a right-hand type of its own
    BOUND_FNS = {"sort": ("Ordered", "ord"), "max": ("Ordered", "ord"), "min": ("Ordered", "ord"),
                 "contains": ("Equatable", "eq"), "distinct": ("Equatable", "eq")}


def check_program(prog, prelude_names, search_dir=None, key_warn=KEY_WARN_DEFAULT, type_fuel=None, eval_fuel=None, strict_safety=False, prove_all=False, sql_schema=None):
    from .cteval import CtEval
    CT[0] = CtEval(prog, search_dir, eval_fuel)
    try:
        STRICT_SAFETY[0] = strict_safety
        PROVE_ALL[0] = prove_all or PROVE_FORCED[0]
        return _check_program(prog, prelude_names, search_dir, key_warn, type_fuel, sql_schema)
    finally:
        CT[0] = None


def _check_program(prog, prelude_names, search_dir, key_warn, type_fuel, sql_schema=None):
    ck = Checker(prelude_names)
    if type_fuel:
        ck.tf_fuel = type_fuel
    ck.search_dir = search_dir
    ck.program = prog
    ck.sql_schema = sql_schema
    # an import that names what a package does not export is the root of the errors that follow it, so it is reported first
    diags = check_package_access_diags(prog, search_dir) + ck.check(prog)
    if search_dir is not None:
        diags.extend(check_package_structure(prog, search_dir))
    if key_warn:
        diags.extend(check_key_sizes(prog, key_warn))
    from .effects import check_effects
    seen = {(d.line, d.msg) for d in diags}
    for line, msg in check_effects(prog, search_dir):
        if (line, msg) not in seen:
            diags.append(Diag(line, msg))
    return diags
