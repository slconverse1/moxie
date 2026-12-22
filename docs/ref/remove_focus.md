---
layout: default
toc: true
terms: true
title: "remove_focus · moxie function"
---

# `remove_focus`

<p class="specref"><a href="../reference.html#fn-remove_focus">The alphabetical list</a> · <a href="../spec.html#s14">Pipelines and streams</a></p>

## Signature {#signature}

```
fn remove_focus[T](xs DLList[T]) Result[(T, DLList[T]), Error]
```

## Description {#description}

Removes the focused element. The focus moves to the element on its right if there is one, and otherwise to the element on its left. The removed element comes back with the new `DLList`.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with a pair of the removed element and the new `DLList`, or `Err` with an `Error` when the `DLList` is empty.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> when remove_focus(DLList(1, 2, 3))
  Ok(t) -> t
  Err(e) -> e.message

```

