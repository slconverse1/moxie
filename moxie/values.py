"""Runtime values for the Moxie interpreter."""
import struct
import math
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_HALF_DOWN, ROUND_UP, ROUND_DOWN, ROUND_CEILING, ROUND_FLOOR, localcontext


# moxie/gc mode: List, Set and Dict have no fixed capacity (set by `--gc` or MOXIE_GC=1)
import os as _os
from .pvec import PVec
from .pmap import PDict, MISSING
GC = [bool(_os.environ.get("MOXIE_GC"))]
INF_CAP = 1 << 62
UTAGS = {}     # id(expression node) -> (node, written union member): set by the checker where a list is converted to a union
CONTRACTS = [True]    # False under --release: requires/ensures/invariant are not checked


# ---------------------------------------------------------------- exceptions
class Abort(Exception):
    """An unrecoverable fault: ends the fiber."""

    def __init__(self, msg, line=0):
        super().__init__(msg)
        self.msg = msg
        self.line = line


class BreakEx(Exception):
    def __init__(self, label=None, value=None, daemon=False):
        self.label = label
        self.value = value
        self.daemon = daemon


class ContinueEx(Exception):
    def __init__(self, label=None):
        self.label = label


TAILSELF = {}    # id(call node) -> the `tailrec fn` it calls from its own tail position: set by the checker, read by the interpreter


class TailCall(Exception):
    """A tail call of a `tailrec fn` to itself: the caller's loop binds the new arguments and runs the body again."""
    def __init__(self, pos, named):
        self.pos = pos
        self.named = named


class ReturnEx(Exception):
    def __init__(self, value):
        self.value = value


def _finished(v):
    return v
    yield


class Done:
    """An already-finished 'generator': `yield from Done(v)` gives v."""
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v

    def __iter__(self):
        return _finished(self.v)           # a real generator that returns at once: `yield from` takes its value without raising StopIteration,
                                           # which costs time in proportion to the depth of the generator stack

    def __next__(self):
        raise StopIteration(self.v)


# ---------------------------------------------------------------- small values
class UnitT:
    __slots__ = ()

    def __repr__(self):
        return "()"

    def __eq__(self, o):
        return isinstance(o, UnitT)

    def __hash__(self):
        return 0


UNIT = UnitT()


class Char(str):
    __slots__ = ()


class Kw(str):
    """A keyword literal such as #fast."""
    __slots__ = ()


class Dur:
    __slots__ = ("ns",)

    def __init__(self, ns):
        self.ns = ns

    def __eq__(self, o):
        return isinstance(o, Dur) and o.ns == self.ns

    def __hash__(self):
        return hash(self.ns)

    def __lt__(self, o):
        return self.ns < o.ns

    def __add__(self, o):
        return Dur(self.ns + o.ns)

    def __sub__(self, o):
        return Dur(self.ns - o.ns)


DUR_UNITS = {"ns": 1, "us": 1000, "ms": 1_000_000, "s": 1_000_000_000,
             "m": 60 * 1_000_000_000, "h": 3600 * 1_000_000_000}


# ---------------------------------------------------------------- numbers
class FixedInt(int):
    """Base for sized integers. Subclasses set bits, signed, tname."""
    bits = 64
    signed = True
    tname = "Int"

    @classmethod
    def lo(cls):
        return -(1 << (cls.bits - 1)) if cls.signed else 0

    @classmethod
    def hi(cls):
        return (1 << (cls.bits - 1)) - 1 if cls.signed else (1 << cls.bits) - 1

    @classmethod
    def fits(cls, v):
        return cls.lo() <= v <= cls.hi()

    @classmethod
    def make(cls, v):
        """Checked construction."""
        if not cls.fits(v):
            raise Abort(f"{cls.tname} overflow: {v} does not fit")
        return cls(v)

    @classmethod
    def wrap(cls, v):
        m = 1 << cls.bits
        v &= m - 1
        if cls.signed and v >= (1 << (cls.bits - 1)):
            v -= m
        return cls(v)

    def __repr__(self):
        return int.__repr__(self)

    def __hash__(self):
        return int.__hash__(self)


_INT_CLASSES = {}


def int_class(name, bits, signed):
    key = (bits, signed, name)
    c = _INT_CLASSES.get(key)
    if c is None:
        c = type(name, (FixedInt,), {"bits": bits, "signed": signed, "tname": name})
        _INT_CLASSES[key] = c
    return c


for _n, _b, _s in [("Int8", 8, True), ("Int16", 16, True), ("Int32", 32, True), ("Int64", 64, True),
                   ("UInt8", 8, False), ("UInt16", 16, False), ("UInt32", 32, False), ("UInt64", 64, False),
                   ("UInt", 64, False), ("Byte", 8, False)]:
    int_class(_n, _b, _s)
INT_CLASSES = {c.tname: c for c in _INT_CLASSES.values()}


def bigint_class(bits):
    return int_class(f"BigInt[{bits}]", bits, True)


INT_MIN = -(1 << 63)
INT_MAX = (1 << 63) - 1
import math as _math
# Constants that live in their type's namespace: `Int.MAX`, `Double.INF`. Each maps a name to (type, value).
BUILTIN_CONSTS = {"Int": {"MAX": ("Int", INT_MAX), "MIN": ("Int", INT_MIN)},
                  "Double": {"INF": ("Float", _math.inf), "NAN": ("Float", _math.nan)}}


def check_int(v):
    if v < INT_MIN or v > INT_MAX:
        raise Abort("Int overflow")
    return v


class F32(float):
    __slots__ = ()

    @staticmethod
    def of(v):
        try:
            return F32(struct.unpack("f", struct.pack("f", v))[0])
        except OverflowError:
            return F32(math.copysign(math.inf, v))


class Dec:
    """Exact decimal with a declared (digits, scale)."""
    __slots__ = ("v", "scale")

    def __init__(self, v, scale=None):
        self.v = v if isinstance(v, Decimal) else Decimal(v)
        self.scale = scale

    def __eq__(self, o):
        return isinstance(o, Dec) and self.v == o.v

    def __hash__(self):
        return hash(self.v)

    def __lt__(self, o):
        return self.v < o.v

    def __le__(self, o):
        return self.v <= o.v


def fmt_float(x):
    if x != x:
        return "NAN"
    if x == math.inf:
        return "INF"
    if x == -math.inf:
        return "-INF"
    if isinstance(x, F32):
        for p in range(1, 12):
            s = "%.*g" % (p, x)
            if struct.unpack("f", struct.pack("f", float(s)))[0] == float(x):
                break
        f = float(s)
        r = repr(f)
        return r
    r = repr(float(x))
    if r.endswith(".0") or "e" in r or "." in r:
        pass
    if "e" in r:
        mant, ex = r.split("e")
        ex = int(ex)
        r = f"{mant}e{ex}"
    return r


def fmt_dec(d):
    v = d.v
    if d.scale is not None:
        q = Decimal(1).scaleb(-d.scale)
        v = v.quantize(q)
    return format(v, "f")


# ---------------------------------------------------------------- composite values
class NeedV:
    """A thunk: a `lazy` binding or a `lazy` field, evaluated on its first read and then kept. Its expression must be pure,
    so running it once or more than once gives the same value."""
    __slots__ = ("expr", "env", "done", "value", "ann", "post", "label", "busy", "line")

    def __init__(self, expr, env, ann=None, post=None, label=None, line=0):
        self.line = line             # where it is defined, for a circular-dependency message
        self.expr = expr
        self.env = env
        self.ann = ann
        self.post = post             # a lazy field's delegate: a generator taking the value and giving the stored one
        self.label = label           # the name, for a circular-dependency message
        self.busy = False            # true while the expression runs: a read of it then is a cycle
        self.done = False
        self.value = None


FORCE_NEED = [None]         # the interpreter's synchronous forcing of a NeedV, set when an interpreter is built


class ExtV:
    """The slot of a field whose value lives outside the tuple (external state): a read loads it from its resource each time.
    `cname` names the storage delegate, whose `load` and `decode` run on each read."""
    __slots__ = ("cname", "dname")

    def __init__(self, cname, dname=None):
        self.cname = cname      # the storage delegate: its load and decode run on each read, and encode and save on each write
        self.dname = dname      # the field delegate of the field, if any: its get_value runs after the read, its set_value before the write


FORCE_EXT = [None]          # the interpreter's synchronous read of external state, set when an interpreter is built


class TupleV:
    __slots__ = ("tname", "_vals", "names", "targs", "lazy")

    def __init__(self, vals, names=None, tname=None):
        self._vals = vals
        self.names = names
        self.tname = tname
        self.targs = None       # type arguments known when the value was built (a generic tuple built under a type hint)
        self.lazy = None        # values of `lazy property` members already computed for this value (a rebuilt tuple starts empty)

    @property
    def vals(self):
        """The field values. A `lazy` field still holding its thunk is forced here, and the value is kept in its place, so
        anything that reads every field (show, ==, a pattern) sees values. A read of one field forces only that field."""
        vs = self._vals
        if any(x.__class__ is ExtV for x in vs):      # external state: read now, and not kept in its slot
            return [FORCE_EXT[0](x) if x.__class__ is ExtV else (FORCE_NEED[0](x) if x.__class__ is NeedV else x) for x in vs]
        for i, x in enumerate(vs):
            if x.__class__ is NeedV:
                vs[i] = FORCE_NEED[0](x)
        return vs

    @vals.setter
    def vals(self, v):
        self._vals = v

    def get(self, key):
        if isinstance(key, int):
            return self.vals[key]
        i = self.names.index(key)
        return self.vals[i]

    def has(self, key):
        return self.names is not None and key in self.names

    def __eq__(self, o):
        return (isinstance(o, TupleV) and o.tname == self.tname and o.vals == self.vals
                and (o.names == self.names or self.names is None or o.names is None))

    def __hash__(self):
        return hash((self.tname, tuple(self.vals)))

    def replace(self, key, val):
        vals = list(self.vals)
        if isinstance(key, int):
            vals[key] = val
        else:
            vals[self.names.index(key)] = val
        return TupleV(vals, self.names, self.tname)


class EnumType:
    def __init__(self, name):
        self.name = name
        self.cases = {}        # case name -> CaseInfo
        self.order = []
        self.header = None     # header field names
        self.derivs = []
        self.tparams = []
        self.prelude = False   # declared by the prelude: its bare case names lose to a program's own enum
        self.recursive = False # a case payload refers to the enum itself: each node is built on the strings stack (GC off)


class CaseInfo:
    def __init__(self, name, index, fields, ftypes=None):
        self.name = name
        self.index = index
        self.fields = fields     # list of names (or None entries) ; [] for no payload
        self.ftypes = ftypes or []
        self.lazy = []           # per field: True for a `lazy` payload field (its argument is a thunk, as in a tuple)


class EnumV:
    __slots__ = ("et", "case", "_vals", "names")

    def __init__(self, et, case, vals=(), names=None):
        self.et = et
        self.case = case
        self._vals = list(vals)
        self.names = names

    @property
    def vals(self):
        """The payload values. A `lazy` payload still holding its thunk is forced here and kept in its place (see TupleV.vals)."""
        vs = self._vals
        for i, x in enumerate(vs):
            if x.__class__ is NeedV:
                vs[i] = FORCE_NEED[0](x)
        return vs

    @vals.setter
    def vals(self, v):
        self._vals = list(v)

    def __eq__(self, o):
        return isinstance(o, EnumV) and o.et is self.et and o.case == self.case and o.vals == self.vals

    def __hash__(self):
        return hash((self.et.name, self.case, tuple(self.vals)))

    def get(self, key):
        if isinstance(key, int):
            return self.vals[key]
        return self.vals[self.names.index(key)]


RESULT_T = EnumType("Result")
RESULT_T.order = ["Ok", "Err"]
RESULT_T.cases["Ok"] = CaseInfo("Ok", 0, ["value"])
RESULT_T.cases["Err"] = CaseInfo("Err", 1, ["error"])
FUTURE_T = EnumType("Future")
FUTURE_T.order = ["Pending", "Resolved", "Rejected"]
FUTURE_T.cases["Pending"] = CaseInfo("Pending", 0, [])
FUTURE_T.cases["Resolved"] = CaseInfo("Resolved", 1, ["value"])
FUTURE_T.cases["Rejected"] = CaseInfo("Rejected", 2, ["error"])


def Ok(v):
    return EnumV(RESULT_T, "Ok", [v], ["value"])


def Err(e):
    return EnumV(RESULT_T, "Err", [e], ["error"])


def is_ok(r):
    return isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Ok"


def is_err(r):
    return isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Err"


# Error codes
ERR_CODES = {"CLOSED": 1, "TOO_LONG": 2, "TOO_SHORT": 3, "MISSING": 4, "NO_SLOT": 5, "OUT_OF_RANGE": 6, "ABANDONED": 7, "BAD_ENCODING": 8, "NOT_FOUND": 9, "DENIED": 10, "IO_ERROR": 11, "TIMED_OUT": 12, "BAD_FORMAT": 13}
ERR_NAMES = {v: k for k, v in ERR_CODES.items()}
# `ErrorCode.NOT_FOUND` and the other reserved codes: constants of the namespace, typed Int, so `Error.code` stays an Int.
BUILTIN_CONSTS["ErrorCode"] = {k: ("Int", v) for k, v in ERR_CODES.items()}


def make_error(code, msg):
    return TupleV([code, msg], ["code", "message"], "Error")


def err_reserved(name, msg=None):
    return Err(make_error(ERR_CODES[name], msg or name))


# collections
class Collection:
    """Base for Array, List and Ring element sequences."""
    __slots__ = ("items", "cap", "kind", "tag")

    def __init__(self, items, cap=None):
        self.items = items
        self.tag = None         # the union type member this list was converted to (`List[String]`), when the checker knew it
        self.cap = cap if cap is not None else len(items)
        if GC[0] and self.kind == "List":
            self.cap = INF_CAP

    def __eq__(self, o):
        return type(o) is type(self) and o.items == self.items

    def __hash__(self):
        return hash(tuple(self.items))

    def __len__(self):
        return len(self.items)

    def get(self, i):
        return self.items[i]


class ArrayV(Collection):
    """Array: a list with a capacity. `shape` is None for a one-dimensional array built with the
    array constructor; an array with a shape (a tuple of sizes, one per dimension) has the multiarray
    print form and is indexed by position in each dimension.

    With GC on, the elements are in a persistent vector (`pv`): `set` returns a new Array that shares
    most of its storage with the old one. With GC off, `pv` is None and the elements are the flat list `_flat`."""
    __slots__ = ("shape", "pv", "_flat")
    kind = "Array"

    def __init__(self, items, cap=None, shape=None):
        self.tag = None
        self.cap = cap if cap is not None else len(items)
        self.shape = None if shape is None else tuple(shape)
        if GC[0]:
            self.pv = PVec.from_list(items)
            self._flat = None
        else:
            self.pv = None
            self._flat = items

    @property
    def items(self):
        return self.pv.to_list() if self.pv is not None else self._flat

    @items.setter
    def items(self, v):
        if self.pv is not None:
            self.pv = PVec.from_list(v)
        else:
            self._flat = v

    def __len__(self):
        return len(self.pv) if self.pv is not None else len(self._flat)

    def get(self, i):
        return self.pv.get(i) if self.pv is not None else self._flat[i]

    def set_at(self, i, x, shape=None):
        """A new Array with element `i` replaced; the old one is unchanged. The shape is kept unless given."""
        v = ArrayV.__new__(ArrayV)
        v.tag = None
        v.cap = self.cap
        v.shape = self.shape if shape is None else shape
        v.pv = self.pv.set(i, x)
        v._flat = None
        return v


class DeclCap(int):
    """A capacity the program wrote, as in `List[Int][2](1, 2)`. A List with one aborts when `+` would overflow it, even when
    it is full at its own length; a List whose capacity was only its literal's length grows. The mark travels with the
    capacity, so every List made from this one keeps it."""


class ListV(Collection):
    """`conf` is the scalar element type ("Int", "String", ...) the elements are known to have, or None. Coercion to that
    type then returns the list as it is. The list is never changed, so the mark stays true.

    With GC on, the elements are in a persistent vector (`pv`), so `set` and `put` return a new List that shares
    most of its storage with the old one. With GC off, `pv` is None and the elements are in a flat buffer: `buf`
    holds them and `n` is this list's length. Several Lists can share one buffer, each seeing its first `n`
    elements. `appended` adds at the end in place only when this view owns the buffer and no newer view has
    already grown it; otherwise it copies. So a run of puts costs O(1) each, and an old list never changes."""
    __slots__ = ("conf", "tmark", "pv", "buf", "n", "own")
    kind = "List"

    def __init__(self, items, cap=None):
        self.tag = None
        self.cap = cap if cap is not None else len(items)
        if GC[0]:
            self.cap = INF_CAP
            self.pv = PVec.from_list(items)
            self.buf, self.n, self.own = None, 0, False
        else:
            self.pv = None
            self.buf = items        # the caller's list: not owned, so the first append copies it
            self.n = len(items)
            self.own = False

    @classmethod
    def _from_pv(cls, pv, cap):
        v = cls.__new__(cls)
        v.tag = None
        v.cap = cap
        v.pv = pv
        v.buf, v.n, v.own = None, 0, False
        return v

    @property
    def items(self):
        if self.pv is not None:
            return self.pv.to_list()
        return self.buf[:self.n]

    def __len__(self):
        return len(self.pv) if self.pv is not None else self.n

    def get(self, i):
        return self.pv.get(i) if self.pv is not None else self.buf[i]

    def set_at(self, i, x):
        """A new List with element `i` replaced; the old one is unchanged. Only for a persistent List (GC on)."""
        return ListV._from_pv(self.pv.set(i, x), self.cap)

    def appended(self, x, cap):
        """A new List with `x` added at the end. With GC on it shares structure; with GC off the buffer is shared
        when this list is its newest owner."""
        if self.pv is not None:
            return ListV._from_pv(self.pv.append(x), self.cap if cap is None else cap)
        if self.own and len(self.buf) == self.n:
            buf = self.buf
            buf.append(x)
        else:
            buf = self.buf[:self.n]
            buf.append(x)
        v = ListV(buf, cap)
        v.n = self.n + 1
        v.own = True
        return v


class DLCell:
    """One element of a DLList side. Cells are never changed, so two DLLists can share the cells they have in common."""
    __slots__ = ("head", "tail")

    def __init__(self, head, tail):
        self.head = head
        self.tail = tail


def _cells_from(lst):
    """A chain of cells holding `lst`, nearest first, so the first element is the head."""
    c = None
    for x in reversed(lst):
        c = DLCell(x, c)
    return c


def _list_from(c):
    out = []
    while c is not None:
        out.append(c.head)
        c = c.tail
    return out


class DLListV(ListV):
    """A doubly-linked list, a List built as two sides around a focus. `bchain` holds the elements left of the focus, nearest
    first; `achain` those right of it. Both are chains of DLCells, so a move or an insert at the focus changes one cell and
    shares the rest with the DLList it came from. An empty DLList has no focus. Its `items` is the whole sequence, built on
    each read, so every List operation reads it the same way it reads a List."""
    __slots__ = ("bchain", "nb", "focus", "has_focus", "achain", "na")
    kind = "List"

    def __init__(self, before, focus, after, has_focus, cap):
        self.bchain = _cells_from(before)
        self.nb = len(before)
        self.focus = focus
        self.has_focus = has_focus
        self.achain = _cells_from(after)
        self.na = len(after)
        self.cap = cap
        self.tag = None
        self.conf = None

    @classmethod
    def build(cls, bchain, nb, focus, has_focus, achain, na, cap, conf=None):
        """A DLList from its chains, without copying them. `conf` is the element type it is known to have (see ListV)."""
        o = cls.__new__(cls)
        o.bchain, o.nb, o.focus, o.has_focus = bchain, nb, focus, has_focus
        o.achain, o.na, o.cap, o.tag, o.conf = achain, na, cap, None, conf
        return o

    @classmethod
    def of(cls, items, cap=None):
        """A DLList of `items`, the first one the focus."""
        if not items:
            return cls([], None, [], False, 0 if cap is None else cap)
        return cls([], items[0], list(items[1:]), True, len(items) if cap is None else cap)

    @property
    def before(self):
        return _list_from(self.bchain)

    @property
    def after(self):
        return _list_from(self.achain)

    @property
    def count(self):
        """How many elements the DLList holds, without building its items."""
        return self.nb + self.na + (1 if self.has_focus else 0)

    @property
    def items(self):
        return list(reversed(_list_from(self.bchain))) + ([self.focus] if self.has_focus else []) + _list_from(self.achain)

    def __len__(self):
        return self.count

    def get(self, i):
        return self.at(i)

    def appended(self, x, cap):
        return dl_like(self, self.items + [x], self.nb if self.has_focus else (0 if self.count == 0 else None))

    def at(self, i):
        """The element at position `i` (0 for the first), counted from the left end, without building `items`. The walk is as
        long as the distance from the focus, not the whole list. The caller checks the range."""
        if i < self.nb:                                   # left of the focus: the nearest element is at nb - 1
            c = self.bchain
            for _ in range(self.nb - 1 - i):
                c = c.tail
            return c.head
        if self.has_focus and i == self.nb:
            return self.focus
        c = self.achain
        for _ in range(i - self.nb - (1 if self.has_focus else 0)):
            c = c.tail
        return c.head


class RingV(Collection):
    """moxie/gc Ring[T](n): an immutable bounded buffer; adding to a full ring drops the oldest item.

    The items are in a persistent vector `pv`, and the live ones are those from index `start` on. Adding to a full
    ring moves `start` on by one instead of copying; when the dropped prefix reaches the capacity, the live items
    are moved into a new vector. So an add is amortised O(1), and an older ring value is unchanged."""
    __slots__ = ("pv", "start")
    kind = "Ring"

    def __init__(self, items, cap=None):
        self.tag = None
        self.cap = cap if cap is not None else len(items)
        self.pv = PVec.from_list(list(items)[-self.cap:] if self.cap else [])
        self.start = 0

    @classmethod
    def _make(cls, pv, start, cap):
        o = cls.__new__(cls)
        o.tag = None
        o.cap = cap
        o.pv = pv
        o.start = start
        return o

    @property
    def items(self):
        return self.pv.to_list()[self.start:]

    def __len__(self):
        return len(self.pv) - self.start

    def get(self, i):
        return self.pv.get(self.start + i)

    def appended(self, x):
        """A new ring with `x` added; the oldest item is dropped when the ring is full."""
        pv = self.pv.append(x)
        start = self.start
        if len(pv) - start > self.cap:
            start += 1
        if start >= self.cap:
            pv = PVec.from_list(pv.to_list()[start:])
            start = 0
        return RingV._make(pv, start, self.cap)


_NAN_KEY = float("nan")


def norm_key(x):
    """A Dict key or Set element as stored: every NaN is one object (so NaN finds NaN), and -0.0 is 0.0 (so the two are one key).
    Other values are unchanged."""
    if x.__class__ is float:
        if x != x:
            return _NAN_KEY
        if x == 0.0:
            return 0.0
    return x


class SetV:
    """A Set. With GC on it is persistent: `pv` is a PDict whose values are all True, and `items` is built as a dict
    on each read. With GC off, `_items` is the python dict used as an ordered set."""
    __slots__ = ("_items", "pv", "cap")
    kind = "Set"

    def __init__(self, items, cap=None):
        self.cap = INF_CAP if GC[0] else (cap if cap is not None else max(len(items), 0))
        if GC[0]:
            self.pv = PDict.from_pairs([(k, True) for k in items])
            self._items = None
        else:
            self.pv = None
            self._items = items

    @classmethod
    def _from_pv(cls, pv, cap):
        o = cls.__new__(cls)
        o.pv = pv
        o._items = None
        o.cap = cap
        return o

    @property
    def items(self):
        if self.pv is not None:
            return {k: True for k, _ in self.pv.items()}
        return self._items

    @items.setter
    def items(self, v):
        if self.pv is not None:
            self.pv = PDict.from_pairs([(k, True) for k in v])
        else:
            self._items = v

    def has(self, k):
        if self.pv is not None:
            return self.pv.get(k) is not MISSING
        return k in self._items

    def with_item(self, k):
        """A new Set with `k` added (GC on)."""
        return SetV._from_pv(self.pv.set(k, True), self.cap)

    def without_item(self, k):
        """A new Set with `k` removed (GC on)."""
        return SetV._from_pv(self.pv.remove(k), self.cap)

    def __eq__(self, o):
        return isinstance(o, SetV) and set(o.items) == set(self.items)

    def __hash__(self):
        return hash(frozenset(self.items))

    def __len__(self):
        return len(self.pv) if self.pv is not None else len(self._items)


class DictV:
    """A Dict. With GC on it is persistent: `pv` is a PDict (insertion order kept), and `d` is built as a python dict
    on each read. With GC off, `_d` is the python dict."""
    __slots__ = ("_d", "pv", "cap")
    kind = "Dict"

    def __init__(self, d, cap=None):
        self.cap = INF_CAP if GC[0] else (cap if cap is not None else len(d))
        if GC[0]:
            self.pv = PDict.from_pairs(list(d.items()))
            self._d = None
        else:
            self.pv = None
            self._d = d

    @classmethod
    def _from_pv(cls, pv, cap):
        o = cls.__new__(cls)
        o.pv = pv
        o._d = None
        o.cap = cap
        return o

    @property
    def d(self):
        if self.pv is not None:
            return dict(self.pv.items())
        return self._d

    @d.setter
    def d(self, v):
        if self.pv is not None:
            self.pv = PDict.from_pairs(list(v.items()))
        else:
            self._d = v

    def has(self, k):
        if self.pv is not None:
            return self.pv.get(k) is not MISSING
        return k in self._d

    def lookup(self, k):
        """The value for `k`, or MISSING."""
        if self.pv is not None:
            return self.pv.get(k)
        return self._d.get(k, MISSING)

    def with_entry(self, k, v):
        """A new Dict with `k` set to `v` (GC on)."""
        return DictV._from_pv(self.pv.set(k, v), self.cap)

    def without_key(self, k):
        """A new Dict with `k` removed (GC on)."""
        return DictV._from_pv(self.pv.remove(k), self.cap)

    def __eq__(self, o):
        return isinstance(o, DictV) and o.d == self.d

    def __hash__(self):
        return hash(tuple(self.d.items()))

    def __len__(self):
        return len(self.pv) if self.pv is not None else len(self._d)


class RangeV:
    __slots__ = ("start", "limit", "step", "incl", "explicit")

    def __init__(self, start, limit, step=1, incl=False, explicit=False):
        self.start = start
        self.limit = limit
        self.step = step
        self.incl = incl
        self.explicit = explicit          # the step was written (`a..b step s`), so it is part of the range's meaning

    def count(self):
        """How many values the range has (a finite range only)."""
        s, l, st = self.start, self.limit, self.step
        if l is None or s is None:
            raise Abort("an infinite range has no length")
        if isinstance(s, Char):
            s, l = ord(s), ord(l)
        if st > 0:
            end = l + 1 if self.incl else l
            return max(0, -((s - end) // st))
        end = l - 1 if self.incl else l
        return max(0, -((end - s) // -st))

    def indices(self, n, line=0):
        """The positions a slice `xs(a..b step s)` picks from a sequence of length `n`, each checked against it."""
        st = self.step
        s = self.start if self.start is not None else (0 if st > 0 else n - 1)
        if self.limit is None:
            lim, incl = (n, False) if st > 0 else (0, True)
        else:
            lim, incl = self.limit, self.incl
        out = []
        v = s
        if st > 0:
            end = lim + 1 if incl else lim
            while v < end:
                out.append(v)
                v += st
        else:
            end = lim - 1 if incl else lim
            while v > end:
                out.append(v)
                v += st
        for i in out:
            if not 0 <= i < n:
                raise Abort(f"slice index {i} out of range (length {n})", line)
        return out

    def __eq__(self, o):
        return (isinstance(o, RangeV) and (o.start, o.limit, o.step, o.incl) == (self.start, self.limit, self.step, self.incl))

    def __hash__(self):
        return hash((self.start, self.limit, self.step, self.incl))

    def values(self):
        s, l, st = self.start, self.limit, self.step
        if isinstance(s, Char):
            s, l = ord(s), (ord(l) if l is not None else None)
        out = []
        if l is None:
            raise Abort("cannot materialize an infinite range")
        if st > 0:
            end = l + 1 if self.incl else l
            v = s
            while v < end:
                out.append(v)
                v += st
        else:
            end = l - 1 if self.incl else l
            v = s
            while v > end:
                out.append(v)
                v += st
        return out


class Closure:
    __slots__ = ("node", "env", "name", "recv", "tparams", "bound", "impl", "owner", "iface_contracts", "priv")

    def __init__(self, node, env, name=None):
        self.node = node
        self.env = env
        self.name = name
        self.recv = None
        self.tparams = None
        self.bound = None
        self.impl = None
        self.owner = None
        self.iface_contracts = None
        self.priv = None          # the package (or "<main>") that owns this method privately, or None for a public one


SUM_ELEM = {}      # id of a `sum`/`product` call node -> the element type's name, filled in by the checker


class Builtin:
    __slots__ = ("fn", "name", "gen", "pre")

    def __init__(self, fn, name, gen=False):
        self.fn = fn
        self.name = name
        self.gen = gen


class PartialV:
    """Pre-applied positional args (used for bound methods and pipe fills)."""
    __slots__ = ("fn", "pre", "post")

    def __init__(self, fn, pre, post=()):
        self.fn = fn
        self.pre = list(pre)
        self.post = list(post)


class ComposeV:
    __slots__ = ("fns",)

    def __init__(self, fns):
        self.fns = fns


class PathV:
    __slots__ = ("tname", "segs")

    def __init__(self, tname, segs):
        self.tname = tname
        self.segs = segs


class TypeV:
    """A type used as a value (for Planet.values(), Self, Box.Full ...)."""
    __slots__ = ("name", "info", "args")

    def __init__(self, name, info=None, args=None):
        self.name = name
        self.info = info
        self.args = args or []


class PkgV:
    __slots__ = ("name", "env", "internal")

    def __init__(self, name, env, internal=()):
        self.name = name
        self.env = env
        self.internal = internal


def dl_like(d, items, fi, cap=None):
    """A DLList holding `items`, with its focus at position `fi` (None when there is no focus). It keeps the element type
    of `d` and, unless `cap` is given, its capacity. A DLList stays a DLList: only its elements change."""
    cap = d.cap if cap is None else cap
    if fi is None or not items:
        o = DLListV([], None, [], False, cap)
    else:
        o = DLListV(list(reversed(items[:fi])), items[fi], list(items[fi + 1:]), True, cap)
    o.conf = d.conf
    return o


def _dl_chain_edit(chain, depth, fn):
    """`chain` with the cell at `depth` (0 is the head) replaced by fn(cell). The cells before it are copied; the rest is
    shared with the old chain. The caller checks that the cell exists."""
    heads = []
    c = chain
    for _ in range(depth):
        heads.append(c.head)
        c = c.tail
    new = fn(c)
    for h in reversed(heads):
        new = DLCell(h, new)
    return new


def dl_set_at(d, i, v):
    """A DLList with element `i` replaced. Only the cells between the focus and `i` are copied; the focus stays where it was."""
    if d.has_focus and i == d.nb:
        return DLListV.build(d.bchain, d.nb, v, True, d.achain, d.na, d.cap, d.conf)
    if i < d.nb:
        bchain = _dl_chain_edit(d.bchain, d.nb - 1 - i, lambda c: DLCell(v, c.tail))
        return DLListV.build(bchain, d.nb, d.focus, True, d.achain, d.na, d.cap, d.conf)
    achain = _dl_chain_edit(d.achain, i - d.nb - 1, lambda c: DLCell(v, c.tail))
    return DLListV.build(d.bchain, d.nb, d.focus, True, achain, d.na, d.cap, d.conf)


def dl_remove_at(d, i):
    """A DLList without element `i`. The focus stays on its element; when that element is removed it moves to the right
    neighbour, or to the left one at the right end, as remove_focus does. Only the cells between the focus and `i` are copied."""
    if d.has_focus and i == d.nb:
        if d.achain is not None:
            return DLListV.build(d.bchain, d.nb, d.achain.head, True, d.achain.tail, d.na - 1, d.cap, d.conf)
        if d.bchain is not None:
            return DLListV.build(d.bchain.tail, d.nb - 1, d.bchain.head, True, None, 0, d.cap, d.conf)
        return DLListV.build(None, 0, None, False, None, 0, d.cap, d.conf)
    if i < d.nb:
        bchain = _dl_chain_edit(d.bchain, d.nb - 1 - i, lambda c: c.tail)
        return DLListV.build(bchain, d.nb - 1, d.focus, True, d.achain, d.na, d.cap, d.conf)
    achain = _dl_chain_edit(d.achain, i - d.nb - 1, lambda c: c.tail)
    return DLListV.build(d.bchain, d.nb, d.focus, True, achain, d.na - 1, d.cap, d.conf)


def dl_append(d, extra, cap):
    """A DLList with `extra` added at its right end. The focus stays where it was. Only the right side is copied.
    A DLList with no focus is empty, so its first added element becomes the focus."""
    if not d.has_focus:
        return dl_like(d, list(extra), 0 if extra else None, cap)
    right = _list_from(d.achain) + list(extra)
    return DLListV.build(d.bchain, d.nb, d.focus, True, _cells_from(right), len(right), cap, d.conf)


class MovedV:
    """The value a name holds after `move name`: the name is dead, so any use of it is a checker error."""
    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name
