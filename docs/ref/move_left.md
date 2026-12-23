---
layout: default
toc: true
terms: true
title: "move_left · moxie function"
---

# `move_left`

<p class="specref"><a href="../reference.html#fn-move_left">The alphabetical list</a> · <a href="../spec.html#s14">Pipelines and streams</a></p>

## Signature {#signature}

```
fn move_left[T](xs DLList[T]) Result[DLList[T], Error]
```

## Description {#description}

A new `DLList` with the focus on the element to the left. The elements do not change, only the focus moves. At the left end it fails.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with the moved `DLList`, or `Err` with an `Error` when the focus is already at the left end.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> when move_left(DLList(1, 2, 3))
  Ok(a) -> a
  Err(e) -> e.message

```

