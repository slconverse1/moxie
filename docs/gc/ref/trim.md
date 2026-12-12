---
layout: default
toc: true
terms: true
dialect: gc
title: "trim · moxie/gc function"
---

# `trim`

<p class="specref"><a href="../reference.html#fn-trim">The alphabetical list</a> · <a href="../../spec.html#s6">Scalars, numbers, text, ranges, and units of measure</a></p>

## Signature {#signature}

```
fn trim(s String) String
```

## Description {#description}

Removes white space (spaces, tabs and line ends) from both ends of a `String`. White space inside is kept.

**Parameters**

- `s`: a `String`.

**Returns** the trimmed `String`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> trim("  a b  ")
"a b"
```

