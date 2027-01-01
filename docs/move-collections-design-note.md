# Moving collections with GC off

Status: design only. Nothing here is implemented, and the examples are proposals.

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

1. **`move` takes a plain name when passed to a call.** `f(move a)` and `b = move a` stay as they are. A `move` of a field or a call result is not part of this design.
2. **`ref` stays as it is.** It is the way to let a callee change a caller's collection and keep the name, with copy in and copy out.
3. **The moved value comes back by return.** A callee that takes `move xs` and returns an updated collection gives the caller the new value by rebinding, as `a = bump(move a)` does now.
4. **GC on: checked, no change.** With GC on, collections are persistent and updates already share structure, so `move` is checked for the same name rules and does nothing at run time.
5. **GC off: the callee may update in place.** A moved collection has one owner, so the callee can write to it without a copy, as the in-place rule already allows for a rebinding. The caller's name is dead after the call, so nothing can observe the change.
6. **Order of collections.** Start with `Dict` and `Set`, which copy most, then `Array`, then `List`. `List` already writes in place when there is room.

## Example (proposed)

```
fn add_all(move d Dict[String, Int], items List[(String, Int)]) Dict[String, Int]
  for (k, v) in items
    d(k) = v
  d

counts = Dict[String, Int]()
counts = add_all(move counts, batch)
```

Under this proposal, `d(k) = v` writes into the moved dictionary, and `counts` is rebound to the returned dictionary. No copy is made. The parameter spelling `move d` is a proposal: the current checker no longer reads it, because the parameter form was removed in `2cd3de3c`. The syntax here needs a decision first.

## Typing rules (to settle)

- A moved name is dead after the call. A later use is a compile error, as now.
- A moved name is a plain name. `move p.items` is out of scope.
- A callee that takes a moved collection must return it, or drop it. A dropped collection is freed at the drop point, as a resource is.

## Open questions

- Should a moved parameter be spelled `move d` in the signature? It was removed once because nothing read it. Reintroducing it needs the checker and runtime to use it.
- If the callee returns the collection and the caller rebinds, should the checker require the rebinding to use the same name?
- How should a moved collection interact with `ref` in the same call? The proposal says to refuse both for one argument.

## Stages

1. Decide the signature spelling and the rebinding rule.
2. Implement for `Dict` and `Set` under GC off, with tests that check the copy count.
3. Extend to `Array`, then `List`.
4. Update the spec, and add lessons once the behaviour is settled.
