# DLList: design note

Status: implemented on `dev` (2026-12-22). The design below is what the code does. Tests: `tests/run_dllist.py`. The List lesson ([Lists](learn/15-lists.html)) teaches it, and the reference has an entry for each focus operation.

## The idea

A `DLList` is a `List` with a focus: the element the list is standing on. Moxie has two constructors that build a list: `List(...)` and `DLList(...)`. They take the same arguments in the same forms. A `DLList` is a `List` everywhere, so a function that takes a `List` takes a `DLList`, and every List operation works on it. The focus is what sets it apart.

## Representation

A `DLList` keeps the elements left of the focus and the elements right of it. Each side is a chain of immutable cells, nearest element first. Cells are never changed, so two DLLists share the cells they have in common.

- A move, an insert or a removal at the focus builds one or two new cells and shares the rest. Each is O(1).
- The focus is a field of its own, and an empty DLList has no focus.
- `items`, the whole sequence, is computed on each read as the left side reversed, then the focus, then the right side, so reading the whole list is O(n). `len` of a DLList reads the stored count (O(1)), and indexing walks the chain from the focus to the position (O(distance from the focus)), without building `items`.
- A plain `List` is unchanged.

## Constructors and the focus

- `DLList(...)` makes the first element the focus. `DLList(1, 2, 3)` has focus `1` and the rest on the right.
- `DLList[Int][n](...)` sets a capacity, as for `List`.
- `DLList()` is empty: no focus, and not the same as an empty `List`.

## The focus operations

Each one returns a new DLList and leaves the old one as it was.

| Operation | Result |
|---|---|
| `move_left(xs)`, `move_right(xs)` | `Ok` with the focus moved one element, or `Err` (code 6) at that end |
| `focus(xs)` | `Ok` with the focused element, or `Err` (code 4) when empty |
| `replace_focus(xs, v)` | `Ok` with `v` in the focus's place, or `Err` (code 4) when empty |
| `insert_before(xs, v)`, `insert_after(xs, v)` | `Ok` with `v` just left or right of the focus, or `Err` (code 5) when full. Into an empty DLList, `v` becomes the focus |
| `remove_focus(xs)` | `Ok` with a pair: the removed element and the DLList without it. The focus moves to the right neighbour if there is one, otherwise the left. `Err` (code 4) when empty |

A `DLList` stays a `DLList` through every List operation that makes a new list: `+`, `*`, `put`, `set(xs, i, v)`, `remove(xs, v)` and `remove_at(xs, i)`. The focus keeps its position. `set` on the focus replaces it. `remove` or `remove_at` of the focus moves the focus as `remove_focus` does: to the right neighbour, or to the left one at the right end. `+` and `*` keep the focus where it is, and an empty DLList gets its first added element as its focus. The stream operations (`reverse`, `sort`, `take`, `drop`) return a stream, not a DLList. Streams are a separate case, and `collect()` gives a `List`.

`replace_focus` is the name for replacing the focus. `put` appends at the right end and gives a DLList, with the focus kept. With GC off it returns `Ok` of the DLList, or `NO_SLOT` when full, as for a List.

## Capacity

A DLList built from a literal is full at its own length, as a `List` literal is. An insert fails with `NO_SLOT` ("DLList is full") until the capacity is raised with `DLList[T][n](...)`. The capacity is counted over both sides and the focus.

## Types

- **Checker:** a `DLList` has the type of a `List`, with its head marked so that messages say `DLList[Int]`. A DLList fits wherever a `List` is expected, so every List check applies to it.
- **One way only:** a plain `List` does not fit where a `DLList` is declared or passed. A DLList has a focus, and a `List` has none. The checker refuses it in declarations, in parameters, and in generic matching.
- **Operations:** `move_left`, `move_right`, `focus`, `replace_focus`, `insert_before`, `insert_after` and `remove_focus` take a `DLList`. Passing a plain `List` is a compile error.
- **`List + List`:** the checker types it as a `List` of the joined element type. A `DLList` operand gives a `DLList`, as at run time. Mixed element types are an error. Arrays are not typed this way yet.

## Runtime

- **Dispatch:** a DLList takes the methods and interface implementations of its List type. Dispatch uses the List name.
- **Messages:** runtime errors name a DLList as `DLList`, through `shown_type_name`.
- **Parameters:** passing a DLList to a `List`-typed parameter keeps it a DLList, with the focus. Elements are coerced to the declared type only when they need it.
- **Known element type:** a `List` or `DLList` remembers the scalar element type it was last coerced to (`Int`, `Float`, `String`, `Bool`, `Char`), in `conf`. Coercion to that same type returns the value unchanged. Moves and removals keep the mark. Inserts and replacements coerce the new value to that type first, so the mark stays true. Other List operations that build a new list recompute it.

## Cost

| Operation | Cost |
|---|---|
| move, focus, insert, replace, remove at the focus | O(1) |
| reading the whole list (`items`) | O(n) |
| `len` of a DLList | O(1) |
| indexing a DLList | O(distance from the focus) |
| `set`, `remove_at` or `remove` at a position | O(distance from the focus), plus the search for `remove` by value (O(n)) |
| `+` (adds at the right end) | O(number of elements on the right side); the left side is shared |
| passing to a typed parameter, when the element-type mark is missing | O(n) |

Binding skips `coerce` when `Interp.no_convert` says the value already has the declared type: exact `int` for `Int`, `F32` for `Float`, `str`, `bool`, and a scalar-element List or DLList whose mark matches. `coerce` itself returns an `F32` unchanged. `tests/run_coerce_fast.py` checks that every skipped case comes back as the same object.

`ref` does not change any of this. It lets a callee rebind the caller's variable, and lists are already passed without copying.

## Formatter

A free-style `DLList` literal is laid out like a `List`: `xs =` on one line, `DLList` under it, the items under that. A strict `DLList(...)` call stays in strict form, as all strict calls do.

## Decisions

1. An empty DLList has no focus, and it is not an empty List. Focus operations on it return `Err`.
2. The first element is the focus after `DLList(...)`.
3. `remove_focus` moves the focus right if it can, otherwise left, and returns the removed element with the rest.
4. A DLList prints as a List, the whole sequence, with no focus marked.
5. There is no stored `items` field. `items` is computed on each read.
6. The focus replacement is `replace_focus`. `put` is the List operation.
7. A DLList is taught in the List lesson. The separate lesson on doubly-linked lists and zippers was removed.

## Open

- Coercion still runs for every typed parameter. A predicate that skips it when the value already has the declared type would help every typed call, not only lists.
- The mark is scalar-only. Lists of lists, or of tuples, are coerced in full on each typed call.
- `+` is typed for Lists. The same typing for Arrays is not done.
- The full test suite has not been rerun since the element-type mark was added.
