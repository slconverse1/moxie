---
layout: default
toc: true
terms: true
dialect: gc
title: "collect · moxie/gc function"
---

# `collect`

<p class="specref"><a href="../reference.html#fn-collect">The alphabetical list</a> · <a href="../../spec.html#s14">Pipelines and streams</a></p>

## Signature {#signature}

```
fn collect[T](xs Seq[T]) List[T]
```

## Description {#description}

Gathers a stream into a `List`, which runs the pipeline. A `List`, `Array` or `Set` given to it comes back as a list of its items.

**Parameters**

- `xs`: the source to gather.

**Returns** a `List[T]`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> List(1, 2, 3, 4) |> filter((x) -> x > 2) |> collect()
List(3, 4)
```

```
> Set(3) |> collect()
List(3)
```

