---
layout: default
toc: true
terms: false
title: "fp.validated: errors that add up"
---

# fp.validated: errors that add up

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [`for` blocks: chaining `Result` and `Option`](../learn/38-for-comprehensions.html)*

<p>Validated: a value that is either valid or carries errors. Unlike `Result`, which stops at the first error, two independent `Validated` values combine their errors with `Semigroup`, so a `for` block with `and` generators reports every failure at once. Errors are any type with a `Semigroup` (`String` joins, `List` appends).</p>

<div class="lib">
<h3 id="Validated"><code>Validated</code></h3>
<pre><code>enum Validated[T, E]</code></pre>
<p>A `Validated` holds either a valid `value` of type `T`, or the combined `errors` of type `E`.</p>

</div>
