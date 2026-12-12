---
layout: default
toc: true
terms: true
dialect: gc
title: "hostname · moxie/gc function"
---

# `hostname`

<p class="specref"><a href="../reference.html#fn-hostname">The alphabetical list</a> · <a href="../../spec.html#s21c">Files and sockets</a></p>

## Signature {#signature}

```
fn hostname() String
```

## Description {#description}

The name of this computer.

**Parameters** none.

**Returns** a `String`.

## Effects {#effects}

**Effect:** uses the system

## Examples {#examples}

```
> hostname()
"ada-laptop"
```

