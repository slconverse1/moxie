---
layout: default
toc: true
terms: true
title: "replace_focus · moxie function"
---

# `replace_focus`

<p class="specref"><a href="../reference.html#fn-replace_focus">The alphabetical list</a> · <a href="../spec.html#s14">Pipelines and streams</a></p>

## Signature {#signature}

```
fn replace_focus[T](xs DLList[T], v T) Result[DLList[T], Error]
```

## Description {#description}

A new `DLList` in which the focused element is replaced by `v`. The other elements stay where they are.

**Parameters**

- `xs`: a `DLList`.
- `v`: the element to put in the focus's place.

**Returns** `Ok` with the new `DLList`, or `Err` with an `Error` when the `DLList` is empty.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> when replace_focus(DLList(1, 2, 3), 9)
  Ok(a) -> a
  Err(e) -> e.message

```

