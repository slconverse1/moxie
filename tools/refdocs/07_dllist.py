DOCS = {}
def d(name, text, ex=(), shown=()):
    DOCS[name] = (text, list(ex), list(shown))

# ---------------------------------------------------------------- DLList focus operations
d("move_left", """A new `DLList` with the focus on the element to the left. The elements do not change, only the focus moves. At the left end it fails.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with the moved `DLList`, or `Err` with an `Error` when the focus is already at the left end.""",
 ["when move_left(DLList(1, 2, 3))\n  Ok(a) -> a\n  Err(e) -> e.message"])

d("move_right", """A new `DLList` with the focus on the element to the right. The elements do not change, only the focus moves. At the right end it fails.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with the moved `DLList`, or `Err` with an `Error` when the focus is already at the right end.""",
 ["when move_right(DLList(1, 2, 3))\n  Ok(a) -> a\n  Err(e) -> e.message"])

d("focus", """The element the focus is on. An empty `DLList` has no focus, so this fails.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with the focused element, or `Err` with an `Error` when the `DLList` is empty.""",
 ["when focus(DLList(1, 2, 3))\n  Ok(a) -> a\n  Err(e) -> e.message"])

d("replace_focus", """A new `DLList` in which the focused element is replaced by `v`. The other elements stay where they are.

**Parameters**

- `xs`: a `DLList`.
- `v`: the element to put in the focus's place.

**Returns** `Ok` with the new `DLList`, or `Err` with an `Error` when the `DLList` is empty.""",
 ["when replace_focus(DLList(1, 2, 3), 9)\n  Ok(a) -> a\n  Err(e) -> e.message"])

d("insert_before", """A new `DLList` with `v` placed just to the left of the focus. The focus stays on the same element. Inserting into an empty `DLList` makes `v` its focus. A full `DLList` refuses the insert.

**Parameters**

- `xs`: a `DLList`.
- `v`: the element to add.

**Returns** `Ok` with the new `DLList`, or `Err` with an `Error` when there is no room.""",
 ["when insert_before(DLList[Int][4](1, 2), 0)\n  Ok(a) -> a\n  Err(e) -> e.message"])

d("insert_after", """A new `DLList` with `v` placed just to the right of the focus. The focus stays on the same element. Inserting into an empty `DLList` makes `v` its focus. A full `DLList` refuses the insert.

**Parameters**

- `xs`: a `DLList`.
- `v`: the element to add.

**Returns** `Ok` with the new `DLList`, or `Err` with an `Error` when there is no room.""",
 ["when insert_after(DLList[Int][4](1, 2), 5)\n  Ok(a) -> a\n  Err(e) -> e.message"])

d("remove_focus", """Removes the focused element. The focus moves to the element on its right if there is one, and otherwise to the element on its left. The removed element comes back with the new `DLList`.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with a pair of the removed element and the new `DLList`, or `Err` with an `Error` when the `DLList` is empty.""",
 ["when remove_focus(DLList(1, 2, 3))\n  Ok(t) -> t\n  Err(e) -> e.message"])
