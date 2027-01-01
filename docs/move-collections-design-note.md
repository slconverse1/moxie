# Moving collections with GC off

Status: stages 1 to 3 are implemented on `dev`. The examples were run. See the stages at the end.

## The problem

With GC off, `Dict`, `Set` and `Array` have fixed capacity and flat storage. An update copies the whole collection, so a loop of updates costs O(n) each step. The spec's in-place rule avoids that copy only when nothing else holds the value, and a value parameter's caller may still use it, so the callee must copy.

Today, passing a collection by `ref` copies it in and out at its fixed capacity. Passing it by value, `f(a)`, copies it for the callee when `a` can still be used. Neither lets a callee update a collection in place and hand it back without copying.

## What exists now

Checked on `dev`:

- `keep(move a)` ends `a`. A later use is a compile error, `use of moved value 'a'`. The callee keeps the array.
- `a = bump(move a)` rebinds the same name to the returned array. This is how the caller gets ownership back.
- `f(a)` with no `move` passes a copy, and `a` stays usable.
- `f(ref a)` copies in and out, and the name stays usable.
- `move` on a call result bound to a name is a compile error. On a field, a call argument or a constructor field, it is accepted.

## Proposal

1. **`move` is a parameter modifier, and it is part of the signature.** `fn f(move d Dict[String, Int])` says the callee takes ownership of `d`. A caller that passes a name must write `move` on that argument, or the checker refuses the call. A fresh value (a call result or a literal) needs no `move`, since nothing else holds it.
2. **`move` at a call site takes a plain name.** `f(move a)` and `b = move a` as they are now. A `move` of a field or a call result is not part of this design.
3. **`ref` stays as it is.** It lets a callee change the caller's collection and keep the name, with copy in and copy out.
4. **The moved value comes back by return.** The caller may rebind any name to it, not only the one it moved: `a = add_all(move b, xs)` or `c = add_all(move b, xs)`. The old name is dead either way, so no extra rule is needed.
5. **GC on: checked, no change.** With GC on, collections are persistent and updates already share structure, so the parameter modifier is checked and does nothing at run time.
6. **GC off: the callee may update in place.** A parameter marked `move` is unshared, so the callee writes into it without a copy. A parameter without `move` is still copied, as now.
7. **Order of collections.** Start with `Dict` and `Set`, which copy most, then `Array`, then `List`. `List` already writes in place when there is room.

## Example (proposed)

```
fn add_all(move d Dict[String, Int], items List[(String, Int)]) Dict[String, Int]
  for (k, v) in items
    d(k) = v
  d

counts = Dict[String, Int]()
counts = add_all(counts, batch)        // error: d takes ownership, so write `move counts`
counts = add_all(move counts, batch)   // writes in place; counts is rebound to the result
```

## Typing rules

- A moved name is dead after the call. A later use is a compile error, as now.
- A parameter marked `move` must be passed `move` on a name, or a fresh value.
- A callee that takes a `move` parameter must return it or drop it. A dropped collection is freed at the drop point, as a resource is. The checker already enforces this: the callee may return the parameter, pass it on with `move`, or let it go out of scope; passing it on without `move`, or using it after a move, is a compile error (`tests/run_move_rules.py`).

## Open questions

- None of the decisions above is open. The remaining questions are about the implementation: how the checker records a `move` parameter, and how the runtime decides whether to copy.

## Stages

1. Done. The `move` parameter modifier and the call-site rule, then the in-place update, for `Dict` and `Set` under GC off (`tests/run_move_inplace.py`). The update is in place only when the body writes the parameter by index or adds to it and returns it (`moxie/owned.py`).
2. Done. `Array` was covered by the same rule. `List` writes in place when its buffer is not shared with another version of the list. A moved collection that already has its declared type is no longer rebuilt at the call, so the buffer the callee writes is the caller's.
3. Done. The spec's ownership and in-place text is updated (`docs/spec.md`, "By ownership" and "In-place updates"). Lesson 16b, "Moving collections", covers the rules with examples that were run with GC on and off.
