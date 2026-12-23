---
layout: default
toc: true
terms: true
title: "insert_before · moxie function"
---

# `insert_before`

<p class="specref"><a href="../reference.html#fn-insert_before">The alphabetical list</a> · <a href="../spec.html#s14">Pipelines and streams</a></p>

## Signature {#signature}

```
fn insert_before[T](xs DLList[T], v T) Result[DLList[T], Error]
```

## Description {#description}

A new `DLList` with `v` placed just to the left of the focus. The focus stays on the same element. Inserting into an empty `DLList` makes `v` its focus. A full `DLList` refuses the insert.

**Parameters**

- `xs`: a `DLList`.
- `v`: the element to add.

**Returns** `Ok` with the new `DLList`, or `Err` with an `Error` when there is no room.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> when insert_before(DLList[Int][4](1, 2), 0)
  Ok(a) -> a
  Err(e) -> e.message

```

