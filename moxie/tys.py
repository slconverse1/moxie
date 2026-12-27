"""The checker's types (check.py): what a program's expressions are known to be, and how they relate.

A type is `None` (not known: matches anything), a scalar name (`"Int"`, `"Float"`, `"String"`, `"Bool"`, `"Char"`, `"Unit"`,
`"Decimal"`), or a tuple tagged by its first item:

    ("bounded", lo, hi)        an integer range
    ("named", name)            a declared tuple, enum, or opaque type with no parameters
    ("secret",)                Secret
    ("app", head, args)        a generic type applied to arguments: Box[Int], List[T], Result[A, E]  (args may hold None)
    ("fn", params, ret)        a function type
    ("hid", key, member)       the hidden type of one `any` value: `a.Item` for the parameter a (key "a@line"); fits only itself
    ("tup", items[, labels])   a tuple of types; labels (a tuple of names or None, one per item) when it has field names:
                               (id: Int, name: String).  Labels do not take part in compatible/unify (a tuple is checked by position);
                               they are what a type function matches on.  In a type function's arm a label may be ("pvar", n) or ("param", n)
    ("param", name)            a type parameter of a function being called (bound by unification at the call)
    ("rigid", name)            a type parameter of the function being checked: only itself fits it
    ("lit", n)                 a number as a type (`0`, `1 + Length[Rest]`), for type functions
    ("slit", s)                a string as a type (`"id" -> Int` in a type function)
    ("cfn", name, args)        a call of a pure function of the program on type-level numbers or strings, run by the compiler once the
                               arguments are known: `big(N)` in a guard (symbolic until then)
    ("bool", b)                the result of such a call that is true or false
    ("sz", op, l, r)           arithmetic on type-level numbers (symbolic until both sides are numbers)
    ("pvar", name)             a pattern variable of a type function (`X` in `Array[X][N] -> X`)
    ("tapp", name, args)       a type function applied to arguments that do not yet decide it (symbolic; reduces once they do)
    ("spread", t)              inside ("tup", items): the items of the tuple type t, spliced in once t is known
    ("app", head, args, size)  and size is an int, ("param", n), or ("sz", op, left, right) for `N - 1`
    ("appv", name, args)       a type parameter applied to arguments: `F[A]` where `F[_]` is a constructor parameter
    ("ctor", head, fixed)      what such a parameter is bound to: `head` with `fixed` as its leading arguments (`Result[String, _]`)

Nothing here reports errors: the checker asks `compatible` and `unify` and words the message itself.  Unknown (`None`) and
parameters are wildcards in `compatible`, so a type the checker cannot work out never produces a false error.
"""

NUMERIC = {"Int", "Float", "Decimal"}


def show_dims(dims):
    """A dimension as a program writes it: `m/s^2`, `kg*m/s^2`, `1/s`."""
    num = [f"{n.lstrip(chr(39))}" + (f"^{e}" if e != 1 else "") for n, e in dims if e > 0]
    den = [f"{n.lstrip(chr(39))}" + (f"^{-e}" if e != -1 else "") for n, e in dims if e < 0]
    top = "*".join(num) if num else "1"
    return top if not den else top + "/" + ("*".join(den) if len(den) == 1 else "(" + "*".join(den) + ")")


class DLHead(str):
    """The head of a DLList type. It equals "List" in every comparison, so a DLList fits wherever a List is expected and
    every List check treats it as one; only the printer reads the mark and shows `DLList`."""


DL_HEAD = DLHead("List")


def dl_refused(exp, act):
    """A plain List where a DLList is declared: a DLList has a focus, and a List has none, so the List does not stand in."""
    return exp.__class__ is tuple and act.__class__ is tuple and exp[0] == act[0] == "app" \
        and exp[1].__class__ is DLHead and act[1].__class__ is not DLHead and act[1] == "List"


def dl_tag(t):
    """The same type as `t` with its List head marked as a DLList (`t` unchanged when it is not a List)."""
    if t.__class__ is tuple and t[0] == "app" and t[1] == "List":
        return ("app", DL_HEAD) + t[2:]
    return t


def show(t):
    if t is None:
        return "?"
    if isinstance(t, str):
        return {"Float": "Double"}.get(t, t)
    tag = t[0]
    if tag == "named":
        return t[1]
    if tag == "any":
        return "any " + " + ".join(t[1])
    if tag == "qty":
        return f"{'Double' if t[1] == 'Float' else 'Int'}[{show_dims(t[2])}]"
    if tag == "bounded":
        return f"Int[{t[1]}..{t[2]}]"
    if tag == "secret":
        return "Secret"
    if tag == "unionv":
        return t[1]
    if tag == "app" and t[1] == "Collection" and len(t[2]) == 1:      # the library's name for any collection; not a type a program writes
        return "{List, Array, Set, Dict, Ring, Stream, String, a range} of " + show(t[2][0])
    if tag == "app":
        head = "DLList" if t[1].__class__ is DLHead else t[1]
        return f"{head}[{', '.join(show(a) for a in t[2])}]" + (f"[{show_size(t[3])}]" if len(t) > 3 and t[3] is not None else "")
    if tag == "fn":
        ps = "" if tuple(t[1]) == ("Unit",) else ", ".join(show(p) for p in t[1])       # a function of no parameters is written `() -> T`
        cp = f" with ({', '.join(t[3])})" if len(t) > 3 and t[3] else ""
        return f"({ps}) -> {show(t[2])}{cp}"
    if tag == "tup":
        labs = t[2] if len(t) > 2 else (None,) * len(t[1])
        return "(" + ", ".join((f"{show_label(l)}: " if l is not None else "") + show(i) for l, i in zip(labs, t[1])) + ")"
    if tag == "rowtup":
        return "(" + ", ".join(f"{l} {show(i)}" for l, i in zip(t[2], t[1])) + ", *)"
    if tag == "spread":
        return show(t[1]) + "*"
    if tag == "lit":
        return str(t[1])
    if tag == "slit":
        return '"' + t[1] + '"'
    if tag == "sz":
        return f"{show(t[2])} {t[1]} {show(t[3])}"
    if tag == "cfn":
        return f"{t[1]}({', '.join(show(a) for a in t[2])})"
    if tag == "bool":
        return "true" if t[1] else "false"
    if tag == "hid":                                       # the member type of one `any` value: a.Item
        return f"{t[1].split('@')[0]}.{t[2]}"
    if tag == "tapp":
        if t[1].startswith("@"):                           # an associated type: C.Item
            return f"{show(t[2][0])}.{t[1][1:]}"
        return f"{t[1]}[{', '.join(show(a) for a in t[2])}]"
    if tag in ("param", "rigid", "pvar"):
        return t[1]
    if tag == "appv":
        return f"{t[1]}[{', '.join(show(a) for a in t[2])}]"
    if tag == "ctor":
        return f"{t[1]}[{', '.join([show(a) for a in t[2]] + ['_'])}]"
    return "?"


def show_label(l):
    return l if isinstance(l, str) else show(l)


def show_size(s):
    if s.__class__ is tuple and s[0] == "shape":
        return ", ".join(show_size(x) for x in s[1:])
    if s.__class__ is tuple and s[0] == "sz":
        return f"{show_size(s[2])} {s[1]} {show_size(s[3])}"
    if s.__class__ is tuple:
        return s[1]
    return str(s)


def size_conflict(a, b):
    """True when two sizes are both known and differ: two ints, or two shapes whose known axes differ."""
    if a.__class__ is int and b.__class__ is int:
        return a != b
    if a.__class__ is tuple and b.__class__ is tuple and a[0] == b[0] == "shape" and len(a) == len(b):
        return any(size_conflict(x, y) for x, y in zip(a[1:], b[1:]))
    return False


def size_subst(s, binds):
    if s.__class__ is not tuple:
        return s
    if s[0] == "shape":                     # one size per axis of an array with two or more dimensions
        return ("shape",) + tuple((size_subst(x, binds) if size_subst(x, binds) is not None else x) for x in s[1:])
    if s[0] == "lit":
        return s[1]
    if s[0] in ("param", "pvar"):
        v = binds.get(s[1], s)
        if v.__class__ is tuple and v[0] == "lit":
            return v[1]
        return v if v.__class__ is int or (v.__class__ is tuple and v[0] in ("param", "pvar", "sz")) else None
    if s[0] == "sz":
        a, b = size_subst(s[2], binds), size_subst(s[3], binds)
        if a.__class__ is int and b.__class__ is int:
            return {"+": a + b, "-": a - b, "*": a * b}[s[1]]
        return None if a is None or b is None else ("sz", s[1], a, b)
    return s


def is_wild(t):
    return t is None or (t.__class__ is tuple and t[0] in ("param", "appv", "ctor", "overloads"))


def _arg_compat(x, y):
    """A type argument: a `Float` where an `Int` is wanted (`Box[Float]` for `Box[Int]`) is a mismatch, though a bare number is lenient."""
    if isinstance(x, str) and isinstance(y, str) and x != y and x in NUMERIC and y in NUMERIC:
        return x == "Float" and y == "Int" or x == "Decimal" and y == "Int" or x in INT_NAMES and y in INT_NAMES
    return compatible(x, y)


# Types that a caller can both read and write through (an `Atom`) are invariant: the argument must fit both ways, so a `Cat` cell
# is not an `any Animal` cell, where a `Dog` could be stored. A type with a parameter still in it keeps the one-way binding.
INVARIANT_HEADS = ("Atom",)
# A `ChanW[T]` sends: a sender of `Cat` may use a channel that takes any `Animal`, but not the reverse (contravariant).
# A `ChanR[T]` receives: a receiver of any `Animal` may use a channel of `Cat`s (covariant), as before.
CONTRAVARIANT_HEADS = ("ChanW",)


def _invariant_arg(x, y):
    if params_in(x) or params_in(y):
        return _arg_compat(x, y)
    return _arg_compat(x, y) and _arg_compat(y, x)


class Sized(str):
    """The checker type of a sized integer (`Int8`, `UInt16`, ...).  It compares and hashes as `Int`, so every rule that treats integers alike
    still does, while `.wt` keeps the written width through generics, collections, results and inference; the width rules (Spec 3) read it."""
    __slots__ = ("wt",)

    def __new__(cls, wt):
        o = str.__new__(cls, "Int")
        o.wt = wt
        return o

    def __reduce__(self):
        return (Sized, (self.wt,))


def twt(t):
    """The sized-integer width a checker type carries (`Int8`), else None."""
    return getattr(t, "wt", None) if t.__class__ is Sized else None


INT_NAMES = {"Int", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"}


UNKNOWN_TAGS = ("rigid", "param", "pvar", "appv", "tapp", "hid", "bounded", "lit", "slit")


def _has_unknown(t):
    """Whether a type has a part the checker does not know (None), or a type variable or a literal, anywhere in it."""
    if t is None:
        return True
    if isinstance(t, tuple):
        if t and isinstance(t[0], str) and t[0] in UNKNOWN_TAGS:
            return True
        return any(_has_unknown(x) for x in t)
    return False


def _bare_unknown(p):
    """A parameter type the checker cannot see: unknown (None), or a type variable on its own (a tuple unpacked into `A`)."""
    return p is None or (isinstance(p, tuple) and bool(p) and p[0] in ("rigid", "param", "pvar"))


def arity_clash(exp, act):
    """Whether two function types have different numbers of parameters that the checker can be sure of. A callback's `UserData`
    (unknown) and a bare type variable that takes a tuple (`(A) -> R` with `A` a pair) are not a clash; a compound type such as
    `Box[T]` has a known shape, so a function of another arity is one."""
    if fn_arity(exp) == fn_arity(act):
        return False
    return not any(_bare_unknown(p) for p in tuple(exp[1]) + tuple(act[1]))


def fn_arity(f):
    """The number of parameters of a function type. A function with no parameters is typed with one `Unit` parameter."""
    ps = f[1]
    return 0 if tuple(ps) == ("Unit",) else len(ps)


def compatible(exp, act):
    """Could a value of type `act` be used where `exp` is expected?  Lenient on numbers (the checker's top-level rules own the
    strict integer checks) and on anything unknown."""
    if dl_refused(exp, act):
        return False
    if is_wild(exp) or is_wild(act) or exp == act:
        return True
    if (exp.__class__ is tuple and exp[0] in ("rigid", "tapp", "hid")) or (act.__class__ is tuple and act[0] in ("rigid", "tapp", "hid")):
        return False                      # a type parameter of the function being checked fits only itself
    if isinstance(exp, str) and isinstance(act, str):
        return exp in NUMERIC and act in NUMERIC
    et = exp[0] if exp.__class__ is tuple else None
    at = act[0] if act.__class__ is tuple else None
    if (et == "lit" and act == "Int") or (act.__class__ is tuple and at == "lit" and exp == "Int"):
        return True
    if (et == "slit" and act == "String") or (at == "slit" and exp == "String"):
        return True
    if et == "bounded":
        return act == "Int" or at == "bounded"
    if at == "bounded":
        return exp == "Int" or exp in NUMERIC
    if et == "app" and at == "app":
        if len(exp) > 3 and len(act) > 3 and size_conflict(exp[3], act[3]):
            return False
        if exp[1] == act[1] and exp[1] in CONTRAVARIANT_HEADS:
            return len(exp[2]) == len(act[2]) and all(_arg_compat(y, x) for x, y in zip(exp[2], act[2]))
        if exp[1] == act[1] and exp[1] in INVARIANT_HEADS:
            return len(exp[2]) == len(act[2]) and all(_invariant_arg(x, y) for x, y in zip(exp[2], act[2]))
        return exp[1] == act[1] and len(exp[2]) == len(act[2]) and all(_arg_compat(x, y) for x, y in zip(exp[2], act[2]))
    if et == "rowtup" and ROW_FIT is not None and at in ("tup", "named", "app"):
        return ROW_FIT(exp, act) is None            # an open tuple type takes any tuple that has its fields
    if at == "rowtup" and ROW_FIT is not None and et in ("tup", "named", "app"):
        return ROW_FIT(act, exp) is None
    if et == "any" or at == "any":
        # an `any I` type in a function's parameter: a value of any type that implements I fits it; a value of an `any` type fits
        # it when it implements at least the interfaces it needs
        if et == "any" and at == "any":
            need = set(exp[3] if len(exp) > 3 else exp[1])
            return need <= set(act[3] if len(act) > 3 else act[1])
        if et == "any":
            return bool(ANY_FIT(exp, act)) if ANY_FIT is not None else False
        return False
    if et == "fn" and at == "fn":
        if fn_arity(exp) != fn_arity(act):
            return not arity_clash(exp, act)     # a function of another arity does not fit: a call would pass or miss an argument
        if len(exp) > 3 and len(act) > 3 and exp[3] is not None and act[3] is not None and exp[3] != act[3]:
            return False     # closures that capture different kinds of values are different types
        # parameters go the other way: the expected parameter must fit the given function's parameter (contravariance)
        return all(compatible(y, x) for x, y in zip(exp[1], act[1])) and compatible(exp[2], act[2])
    if (et == "tup" and at in ("named", "app")) or (at == "tup" and et in ("named", "app")):
        return True          # a tuple literal may stand for a declared tuple: its fields are checked where it is built
    if et == "tup" and at == "tup":
        return len(exp[1]) == len(act[1]) and all(compatible(x, y) for x, y in zip(exp[1], act[1]))
    return False



HOLE_FIRST = set()     # constructors whose `impl` writes the hole first, `impl Monad[Pair[_, String]]`; the others take the hole last

def ctor_split(act, n):
    """(the constructor an `F[...]` stands for, the arguments `F` is applied to) when `F` applied to `n` arguments is `act`.
    The hole is where the constructor's `impl` writes `_`: the first argument for `Result[_, E]` and for a constructor in
    HOLE_FIRST, else the last, as in `State[S, _]`."""
    if n == 1 and len(act[2]) >= 2 and (act[1] == "Result" or act[1] in HOLE_FIRST):
        return ("ctor", act[1], tuple(act[2][1:]), "first"), act[2][:1]
    keep = len(act[2]) - n
    return ("ctor", act[1], tuple(act[2][:keep])), act[2][keep:]

def subst(t, binds):
    """`t` with each ("param", n) replaced by `binds[n]`, or by None (unknown) when `n` has no binding."""
    if t.__class__ is not tuple:
        return t
    tag = t[0]
    if tag == "qty" and any(n[:1] == "'" for n, _e in t[2]):
        from . import units
        d = ()
        for n, e in t[2]:
            if n[:1] != "'":
                d = units.mul(d, ((n, e),))
            elif n in binds:
                d = units.mul(d, units.power(binds[n], e))
            elif _PARTIAL[0]:
                d = units.mul(d, ((n, e),))
            else:
                return None
        return ("qty", t[1], d) if d else t[1]
    if tag in ("param", "pvar"):
        v = binds.get(t[1], t) if _PARTIAL[0] else binds.get(t[1])
        return ("lit", v) if v.__class__ is int and not isinstance(v, bool) else v
    if tag == "cfn":
        args = tuple(subst(a, binds) for a in t[2])
        if any(a is None for a in args):
            return None
        if all(a.__class__ is tuple and a[0] in ("lit", "slit") for a in args):
            return CALLER(t[1], tuple(a[1] for a in args)) if CALLER is not None else None
        return ("cfn", t[1], args)
    if tag == "sz":
        a, b = subst(t[2], binds), subst(t[3], binds)
        if a.__class__ is tuple and b.__class__ is tuple and a[0] == "lit" and b[0] == "lit":
            return ("lit", {"+": a[1] + b[1], "-": a[1] - b[1], "*": a[1] * b[1]}[t[1]])
        if a.__class__ is tuple and b.__class__ is tuple and a[0] == "slit" and b[0] == "slit" and t[1] == "+":
            return ("slit", a[1] + b[1])
        if a is None or b is None:
            return None
        return ("sz", t[1], a, b)
    if tag == "appv":
        c = binds.get(t[1])
        args = tuple(subst(a, binds) for a in t[2])
        if c.__class__ is tuple and c[0] == "ctor":
            if len(c) > 3 and c[3] == "first":          # `Result[_, E]`: the hole is the first argument
                return ("app", c[1], args + tuple(c[2]))
            return ("app", c[1], tuple(c[2]) + args)
        return None
    if tag == "app":
        return ("app", t[1], tuple(subst(a, binds) for a in t[2])) + ((size_subst(t[3], binds),) if len(t) > 3 else ())
    if tag == "tapp":
        args = tuple(subst(a, binds) for a in t[2])
        if REDUCER is not None:
            return REDUCER(t[1], args)
        return ("tapp", t[1], args)
    if tag == "fn":
        return ("fn", tuple(subst(p, binds) for p in t[1]), subst(t[2], binds)) + tuple(t[3:])
    if tag == "tup":
        out, labs = [], []
        tl = t[2] if len(t) > 2 else (None,) * len(t[1])
        for i, lab in zip(t[1], tl):
            if i.__class__ is tuple and i[0] == "spread":
                r = subst(i[1], binds)
                if r.__class__ is tuple and r[0] == "tup":
                    out.extend(r[1])
                    labs.extend(r[2] if len(r) > 2 else (None,) * len(r[1]))
                elif r == "Unit":
                    pass
                elif r is None:
                    return None                    # the rest of the tuple is unknown, so the tuple is
                else:
                    out.append(("spread", r))
                    labs.append(None)
            else:
                out.append(subst(i, binds))
                labs.append(_label_subst(lab, binds))
        return ("tup", tuple(out), tuple(labs)) if any(l is not None for l in labs) else ("tup", tuple(out))
    if tag == "spread":
        return ("spread", subst(t[1], binds))
    return t


_PARTIAL = [False]


def _label_subst(lab, binds):
    """A label that is a variable becomes the name its binding (a string type) gives; one that is not bound yet stays."""
    if lab.__class__ is not tuple:
        return lab
    v = binds.get(lab[1])
    if v.__class__ is tuple and v[0] == "slit":
        return v[1]
    if v is None and not _PARTIAL[0]:
        return None
    return lab


def subst_partial(t, binds):
    """`subst` that leaves the parameters `binds` does not name alone (the pattern variables of a type function's arms)."""
    _PARTIAL[0] = True
    try:
        return subst(t, binds)
    finally:
        _PARTIAL[0] = False


IMPLEMENTS = None        # set by the checker: (type, interface name) -> True / False / None
CALLER = None            # set by the checker: (function name, argument values) -> ("lit", n) / ("slit", s) / ("bool", b), or None
UNFOLD = None           # set by the checker: a declared tuple type -> the same as a labeled ("tup", ...), or None
ANY_FIT = None         # set by the checker: does a concrete type implement an `any` type's interfaces (True/False)
ROW_FIT = None         # set by the checker: the error text when a tuple does not fit an open tuple type, else None
SOURCE_ELEM = None      # set by the checker: a user type with `to_stream()` -> its element type, or None
REDUCER = None          # set by the checker: (name, args) -> the reduced type, or a symbolic ("tapp", name, args)


def params_in(t, out=None):
    out = set() if out is None else out
    if t.__class__ is tuple:
        if t[0] == "param":
            out.add(t[1])
        elif t[0] == "qty":
            out.update(n for n, _e in t[2] if n[:1] == "'")
        elif t[0] == "appv":
            out.add(t[1])
            for a in t[2]:
                params_in(a, out)
        elif t[0] == "app":
            for a in t[2]:
                params_in(a, out)
        elif t[0] == "fn":
            for p in t[1]:
                params_in(p, out)
            params_in(t[2], out)
        elif t[0] == "tup":
            for i in t[1]:
                params_in(i, out)
        elif t[0] == "spread":
            params_in(t[1], out)
        elif t[0] == "tapp":
            for a in t[2]:
                params_in(a, out)
    return out


def join(a, b):
    """The one type two values for the same parameter share, or the string "conflict"; unknown gives way."""
    if a is None:
        return b
    if twt(a) and twt(b) and twt(a) != twt(b):
        return "conflict"                         # `Int8` and `Int64` are two types, even though both compare as `Int`
    if b is None or a == b:
        return a
    # an `any I` and a type that implements I share the `any I`: `write(ChanW[any Animal], Cat)` has T = any Animal
    if a.__class__ is tuple and a[0] == "any" and compatible(a, b):
        return a
    if b.__class__ is tuple and b[0] == "any" and compatible(b, a):
        return b
    if isinstance(a, str) and isinstance(b, str) and a in NUMERIC and b in NUMERIC:
        rank = {"Int": 0, "Float": 1, "Decimal": 2}
        return a if rank[a] >= rank[b] else b      # 1 and 2.5 for one T: the wider number
    if a.__class__ is tuple and b.__class__ is tuple and "rowtup" in (a[0], b[0]) and (a[0] != b[0] or a[0] == "rowtup"):
        if a[0] == b[0]:
            return a
        row, other = (a, b) if a[0] == "rowtup" else (b, a)
        if ROW_FIT is not None and ROW_FIT(row, other):
            return "conflict"                                          # the tuple lacks a field the open type needs
        return other                                                   # an open tuple type fits the closed tuple it is used with
    ab = ("Int" if a.__class__ is tuple and a[0] == "bounded" else a)
    bb = ("Int" if b.__class__ is tuple and b[0] == "bounded" else b)
    if ab == bb and not (ab.__class__ is tuple and ab[0] in ("app", "fn", "tup", "param")):
        return ab
    if a.__class__ is tuple and b.__class__ is tuple and a[0] == b[0] == "app" and a[1] == b[1] and len(a[2]) == len(b[2]):
        parts = [join(x, y) for x, y in zip(a[2], b[2])]
        return "conflict" if "conflict" in parts else ("app", a[1], tuple(parts)) + (a[3:] if a[3:] == b[3:] else ())
    if a.__class__ is tuple and b.__class__ is tuple and a[0] == b[0] == "tup" and len(a[1]) == len(b[1]):
        parts = [join(x, y) for x, y in zip(a[1], b[1])]
        if "conflict" in parts:
            return "conflict"
        la, lb = (a[2] if len(a) > 2 else None), (b[2] if len(b) > 2 else None)
        return ("tup", tuple(parts)) + ((la,) if la is not None and la == lb else ())
    if a.__class__ is tuple and b.__class__ is tuple and a[0] == b[0] == "fn" and len(a[1]) == len(b[1]):
        parts = [join(x, y) for x, y in zip(a[1], b[1])] + [join(a[2], b[2])]
        if len(a) > 3 and len(b) > 3 and a[3] != b[3]:
            return "conflict"
        return "conflict" if "conflict" in parts else ("fn", tuple(parts[:-1]), parts[-1]) + (a[3:] if a[3:] == b[3:] else ())
    return "conflict"


def _unify_qty(pat, act, binds):
    """`Double[U]` against `Double[m/s]` binds the unit variable `'U` to `m/s`; `Double[U/B]` solves for what is left once the others are known."""
    from . import units
    vs = [(n, e) for n, e in pat[2] if n[:1] == "'"]
    if not vs:
        return None
    adims = act[2] if act.__class__ is tuple and act[0] == "qty" else (() if act in ("Int", "Float") else None)
    if adims is None:
        return None
    rem = adims
    for n, e in pat[2]:
        if n[:1] != "'":
            rem = units.div(rem, ((n, e),))
        elif n in binds:
            rem = units.div(rem, units.power(binds[n], e))
    open_ = [(n, e) for n, e in vs if n not in binds]
    if not open_:
        return None if not rem else (pat, act)
    if len(open_) > 1:
        return None
    n, e = open_[0]
    if any(x % e for _u, x in rem):
        return (pat, act)
    binds[n] = tuple((u, x // e) for u, x in rem)
    return None


def unify(pat, act, binds):
    """Bind the parameters in `pat` from the type `act`.  Returns None when it fits, else a pair (expected, found) naming the
    clash.  A parameter bound twice must agree (`join`)."""
    if pat is None or act is None:
        return None
    if dl_refused(pat, act):
        return (pat, act)
    if pat.__class__ is tuple and pat[0] == "qty":
        return _unify_qty(pat, act, binds)
    if pat.__class__ is tuple and pat[0] == "param":
        if act.__class__ is tuple and act[0] == "param":
            return None
        cur = binds.get(pat[1])
        j = join(cur, act)
        if j == "conflict":
            return (cur, act)
        binds[pat[1]] = j
        return None
    if pat.__class__ is tuple and pat[0] == "app" and pat[1] in ("List", "Array", "Set", "Dict", "Result", "Ring") \
            and act.__class__ is str and act in ("Int", "Float", "String", "Bool", "Char", "Decimal", "Unit"):
        return (pat, act)                # a plain value where a collection or a Result is wanted
    if pat.__class__ is not tuple or act.__class__ is not tuple:
        return None
    if pat[0] == "appv":
        n = len(pat[2])
        if act[0] == "app" and len(act[2]) >= n:
            c, rest = ctor_split(act, n)
            cur = binds.get(pat[1])
            if cur is not None and cur != c:
                return (cur, c)
            binds[pat[1]] = c
            for x, y in zip(pat[2], rest):
                r = unify(x, y, binds)
                if r:
                    return r
        elif act[0] == "appv" and act[1] == pat[1] and len(act[2]) == n:
            for x, y in zip(pat[2], act[2]):
                r = unify(x, y, binds)
                if r:
                    return r
        return None
    if pat[0] == "app" and pat[1] == "Collection" and act == "String":                 # a String is a source of its Chars
        return unify(pat[2][0], "Char", binds)
    if pat[0] == "app" and pat[1] == "Collection" and act[0] == "app" and act[1] == "Dict" and len(act[2]) == 2:
        return unify(pat[2][0], ("tup", (act[2][0], act[2][1])), binds)
    if pat[0] == "app" and pat[1] == "Collection" and act.__class__ is tuple and act[0] == "app" and act[1] == "Option" and len(act[2]) == 1:
        return unify(pat[2][0], act[2][0], binds)
    if pat[0] == "app" and pat[1] == "Collection" and act.__class__ is tuple and act[0] in ("named", "app") and act[1] not in SEQ_HEADS and SOURCE_ELEM is not None:
        el = SOURCE_ELEM(act)
        if el is not None:
            return unify(pat[2][0], el, binds)
    if pat[0] == act[0] == "app" and (pat[1] == act[1] or (pat[1] == "Collection" and act[1] in SEQ_HEADS)) and len(pat[2]) == len(act[2]):
        for x, y in zip(pat[2], act[2]):
            r = unify(x, y, binds)
            if r:
                return r
        ps = pat[3] if len(pat) > 3 else None
        if ps.__class__ is tuple and ps[0] == "shape" and len(act) > 3 and act[3].__class__ is tuple and act[3][0] == "shape" and len(act[3]) == len(ps):
            for px, ax in zip(ps[1:], act[3][1:]):          # each axis binds its own size parameter
                if px.__class__ is tuple and px[0] in ("param", "pvar") and ax.__class__ is int:
                    key = "#" + str(px[1])
                    cur = binds.get(key)
                    if cur is None:
                        binds[key] = ax
                    elif cur != ax:
                        return (act[:3] + (cur,), act)
        elif ps.__class__ is tuple and ps[0] in ("param", "pvar") and len(act) > 3 and act[3].__class__ is int:
            key = "#" + str(ps[1])         # a size parameter used twice (`Array[T][N]` and `Array[U][N]`) stands for one size
            cur = binds.get(key)
            if cur is None:
                binds[key] = act[3]
            elif cur != act[3]:
                return (act[:3] + (cur,), act)
    elif pat[0] == act[0] == "fn" and len(pat[1]) == len(act[1]):
        for x, y in zip(pat[1], act[1]):
            r = unify(x, y, binds)
            if r:
                return r
        return unify(pat[2], act[2], binds)
    elif pat[0] == act[0] == "tup" and len(pat[1]) == len(act[1]):
        for x, y in zip(pat[1], act[1]):
            r = unify(x, y, binds)
            if r:
                return r
    return None


SEQ_HEADS = {"List", "Array", "Set", "Ring", "Stream"}


def match(pat, act, binds, strict=False):
    """Strict version of `unify` for choosing an overload: False when `act` cannot be what `pat` describes.  Unknown matches.
    `Collection[T]` in a pattern is any source of T."""
    if pat is None or act is None:
        return True
    if dl_refused(pat, act):
        return False
    pt = pat[0] if pat.__class__ is tuple else None
    at = act[0] if act.__class__ is tuple else None
    if pt == "param":
        if at == "param":
            return True
        j = join(binds.get(pat[1]), act)
        if j == "conflict":
            return False
        binds[pat[1]] = j
        return True
    if at in ("param", "appv", "ctor", "tapp", "overloads") or pt in ("appv", "ctor", "tapp"):
        return True
    if pt == "app" and pat[1] == "Collection" and act == "String":
        return match(pat[2][0], "Char", binds, strict)
    if pt == "app":
        if at == "app" and pat[1] == "Collection" and act[1] == "Option" and len(act[2]) == 1:
            return match(pat[2][0], act[2][0], binds, strict)
        if at == "named" and pat[1] == "Collection" and SOURCE_ELEM is not None and act[1] not in SEQ_HEADS:
            el = SOURCE_ELEM(act)
            return el is not None and match(pat[2][0], el, binds, strict)
        if at != "app":
            return False
        if pat[1] == "Collection":
            if act[1] not in SEQ_HEADS and act[1] != "Dict" and SOURCE_ELEM is not None:
                el = SOURCE_ELEM(act)
                if el is not None:
                    return match(pat[2][0], el, binds, strict)
            if act[1] == "Dict" and len(act[2]) == 2:       # a Dict is read as a sequence of (key, value) entries
                return match(pat[2][0], ("tup", (act[2][0], act[2][1])), binds, strict)
            return act[1] in SEQ_HEADS and len(act[2]) == 1 and match(pat[2][0], act[2][0], binds, strict)
        if pat[1] == act[1] and pat[1] == "ChanR" and len(pat[2]) == len(act[2]):
            return all(match(x, y, binds, strict) and (params_in(x) or compatible(x, y)) for x, y in zip(pat[2], act[2]))
        if pat[1] == act[1] and pat[1] in CONTRAVARIANT_HEADS and len(pat[2]) == len(act[2]):
            return all(match(x, y, binds, strict) and (params_in(x) or compatible(y, x)) for x, y in zip(pat[2], act[2]))
        if pat[1] == act[1] and pat[1] in INVARIANT_HEADS and len(pat[2]) == len(act[2]):
            return all(match(x, y, binds, strict) and (params_in(x) or match(y, x, {}, strict)) for x, y in zip(pat[2], act[2]))
        return pat[1] == act[1] and len(pat[2]) == len(act[2]) and all(match(x, y, binds, strict) for x, y in zip(pat[2], act[2]))
    if pt == "fn":
        if at != "fn":
            return False
        if len(pat[1]) != len(act[1]):
            return False
        # parameters go the other way (contravariance): the given function's parameter must accept the expected one. A pattern
        # parameter that is a type variable binds from the argument as before.
        params_ok = all(match(x, y, binds, strict) if params_in(x) else match(y, x, {}, strict) for x, y in zip(pat[1], act[1]))
        return params_ok and match(pat[2], act[2], binds, strict)
    if pt == "tup":
        return at == "tup" and len(pat[1]) == len(act[1]) and all(match(x, y, binds, strict) for x, y in zip(pat[1], act[1]))
    if strict and isinstance(pat, str) and isinstance(act, str):
        return pat == act
    if strict and isinstance(pat, str) and at == "bounded":
        return pat == "Int"
    return compatible(pat, act)


def _stuck(a):
    """"unk" when a type is not known, "sym" when it is a parameter or an unreduced function (it will be known later), else None."""
    if a is None:
        return "unk"
    if a.__class__ is tuple and a[0] in ("rigid", "param", "tapp", "appv", "ctor", "sz", "cfn"):
        return "sym"
    return None


def _combine(rs):
    if "no" in rs:
        return "no"
    for r in ("unk", "sym"):
        if r in rs:
            return r
    return "yes"


def tmatch(pat, act, binds):
    """Match the type `act` against the pattern `pat` of a type function.  Pattern variables are ("param", n); None matches anything.
    Returns "yes" (binds filled in), "no", or "unk"/"sym" when `act` is not known well enough to say."""
    if pat is None:
        return "yes"
    if pat.__class__ is tuple and pat[0] == "tup" and not pat[1]:
        pat = "Unit"                                   # the empty tuple type is Unit
    if act.__class__ is tuple and act[0] == "tup" and not act[1]:
        act = "Unit"
    pt = pat[0] if pat.__class__ is tuple else None
    if pt == "bound":                                   # X: Iface  matches any type that implements Iface
        st = _stuck(act)
        if st:
            return st
        oks = [IMPLEMENTS(act, i) if IMPLEMENTS is not None else None for i in pat[2]]
        if False in oks:
            return "no"
        if None in oks:
            return "unk"
        return tmatch(pat[1], act, binds)
    if pt == "pvar":
        if pat[1] in binds:
            cur = binds[pat[1]]
            if cur == act:
                return "yes"
            return _stuck(cur) or _stuck(act) or "no"
        binds[pat[1]] = act
        return "yes"
    st = _stuck(act)
    if st:
        return st
    if pt == "tup":
        items = list(pat[1])
        if act == "Unit":
            act = ("tup", ())
        if act.__class__ is tuple and act[0] in ("named", "app") and UNFOLD is not None:
            act = UNFOLD(act) or act                    # a declared tuple is its fields, named
        if act.__class__ is not tuple or act[0] != "tup":
            return "no"
        pl = list(pat[2]) if len(pat) > 2 else [None] * len(items)
        al = list(act[2]) if len(act) > 2 else [None] * len(act[1])
        return _tup_match(items, list(act[1]), binds, pl, al)
    if pt == "app":
        if act.__class__ is not tuple or act[0] != "app" or act[1] != pat[1] or len(act[2]) != len(pat[2]):
            return "no"
        rs = [tmatch(x, y, binds) for x, y in zip(pat[2], act[2])]
        if len(pat) > 3 and pat[3] is not None:
            ps, as_ = pat[3], (act[3] if len(act) > 3 else None)
            if ps.__class__ is tuple and ps[0] == "pvar":
                binds[ps[1]] = as_
            elif ps.__class__ is tuple and ps[0] == "shape" and as_.__class__ is tuple and as_[0] == "shape" and len(ps) == len(as_):
                for px, ax in zip(ps[1:], as_[1:]):
                    if px.__class__ is tuple and px[0] == "pvar":
                        binds[px[1]] = ax
                    elif ax.__class__ is int and px != ax:
                        rs.append("no")
            elif as_.__class__ is int and ps != as_:
                rs.append("no")
        return _combine(rs)
    if pt == "appv":
        if act.__class__ is tuple and act[0] == "app" and len(act[2]) >= len(pat[2]):
            c, rest = ctor_split(act, len(pat[2]))
            binds[pat[1]] = c
            return _combine([tmatch(x, y, binds) for x, y in zip(pat[2], rest)])
        return "no"
    if pt == "fn":
        if act.__class__ is not tuple or act[0] != "fn" or len(act[1]) != len(pat[1]):
            return "no"
        return _combine([tmatch(x, y, binds) for x, y in zip(pat[1], act[1])] + [tmatch(pat[2], act[2], binds)])
    if pat.__class__ is tuple and act.__class__ is tuple:
        return "yes" if pat == act else "no"
    if act.__class__ is tuple and act[0] == "bounded":
        act = "Int"
    return "yes" if pat == act else "no"


def _label_match(pl, al, binds):
    """A pattern's label against the item's: None matches anything; a variable binds the name as a string type; a string type
    (a parameter already filled in) must be that name."""
    if pl is None:
        return "yes"
    if al is None:
        return "no"
    if pl.__class__ is tuple:
        if pl[0] == "pvar":
            return tmatch(pl, ("slit", al), binds)
        if pl[0] == "slit":
            return "yes" if pl[1] == al else "no"
        return _stuck(pl) or "no"
    return "yes" if pl == al else "no"


def _tup_match(items, acts, binds, pl, al):
    spread = [i for i, x in enumerate(items) if x.__class__ is tuple and x[0] == "spread"]
    if not spread:
        if len(items) != len(acts):
            return "no"
        return _combine([_combine([_label_match(a, b, binds), tmatch(x, y, binds)]) for a, b, x, y in zip(pl, al, items, acts)])
    k = spread[0]
    before, after = items[:k], items[k + 1:]
    if len(acts) < len(before) + len(after):
        return "no"
    nb, na = len(before), len(after)
    mid = acts[nb:len(acts) - na]
    midl = al[nb:len(acts) - na]
    rs = []
    for lab, alab, x, y in zip(pl[:nb], al[:nb], before, acts[:nb]):
        rs += [_label_match(lab, alab, binds), tmatch(x, y, binds)]
    for lab, alab, x, y in zip(pl[k + 1:], al[len(acts) - na:], after, acts[len(acts) - na:]):
        rs += [_label_match(lab, alab, binds), tmatch(x, y, binds)]
    inner = items[k][1]
    rest = ("tup", tuple(mid), tuple(midl)) if any(l is not None for l in midl) else ("tup", tuple(mid))
    rs.append(tmatch(inner, rest, binds))
    return _combine(rs)


def tree_size(t, memo=None):
    """The number of nodes in a type written out as a tree (a type that holds the same part twice counts it twice); cheap even when
    the parts are shared, so a type that is doubling in size at every step is seen before it is walked."""
    memo = {} if memo is None else memo
    if t.__class__ is not tuple:
        return 1
    k = id(t)
    if k in memo:
        return memo[k]
    n = 1
    for x in t[1:]:
        if x.__class__ is tuple:
            if x and x[0].__class__ is str:
                n += tree_size(x, memo)
            else:
                n += sum(tree_size(y, memo) for y in x)
    memo[k] = n
    return n
