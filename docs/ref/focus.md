---
layout: default
toc: true
terms: true
title: "focus · moxie function"
---

# `focus`

<p class="specref"><a href="../reference.html#fn-focus">The alphabetical list</a> · <a href="../spec.html#s14">Pipelines and streams</a></p>

## Signature {#signature}

```
fn focus[T](xs DLList[T]) Result[T, Error]
```

## Description {#description}

The element the focus is on. An empty `DLList` has no focus, so this fails.

**Parameters**

- `xs`: a `DLList`.

**Returns** `Ok` with the focused element, or `Err` with an `Error` when the `DLList` is empty.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> when focus(DLList(1, 2, 3))
  Ok(a) -> a
  Err(e) -> e.message

```

