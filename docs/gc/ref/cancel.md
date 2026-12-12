---
layout: default
toc: true
terms: true
dialect: gc
title: "cancel · moxie/gc function"
---

# `cancel`

<p class="specref"><a href="../reference.html#fn-cancel">The alphabetical list</a> · <a href="../../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn cancel(c Cancel) Unit
```

## Description {#description}

Asks the work that holds a `Cancel` to stop. Work that is written to check its `Cancel` stops at the next check, and sleeping or waiting inside it is interrupted. Cancelling twice is harmless.

**Parameters**

- `c`: a `Cancel`.

**Returns** nothing.

## Effects {#effects}

**Effect:** uses a resource

## Examples {#examples}

```
> cancel(c)
the work using `c` stops at its next check
```

