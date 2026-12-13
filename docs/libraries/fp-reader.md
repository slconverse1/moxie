---
layout: default
toc: true
terms: false
title: "fp.reader: the reader monad"
---

# fp.reader: the reader monad

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Available in GC on only (the GC-free dialect does not ship this package).*

*Learn it in the Mixer’s Guide: [Reader, writer, and continuations](../learn/62-reader-writer-continuations.html)*

<p>Reader: a computation that reads a shared environment `R`. It is `ReaderT` from `fp.trans` over `Identity`.</p>

<div class="lib">
<h3 id="Reader"><code>Reader</code></h3>
<pre><code>tuple Reader[R, A]</code></pre>
<p>A computation that, given an environment `R`, produces an `A`.</p>

<h3 id="reader"><code>reader</code></h3>
<pre><code>fn reader[R, A](f (R) -&gt; A) Reader[R, A]</code></pre>
<p>A `Reader` from a function of the environment.</p>

<h3 id="ask"><code>ask</code></h3>
<pre><code>fn ask[R]() Reader[R, R]</code></pre>
<p>The environment itself.</p>

<h3 id="asks"><code>asks</code></h3>
<pre><code>fn asks[R, A](f (R) -&gt; A) Reader[R, A]</code></pre>
<p>A function of the environment.</p>

<h3 id="local"><code>local</code></h3>
<pre><code>fn local[R, A](f (R) -&gt; R, m Reader[R, A]) Reader[R, A]</code></pre>
<p>Run `m` with the environment changed by `f`.</p>

<h3 id="run_reader"><code>run_reader</code></h3>
<pre><code>fn run_reader[R, A](m Reader[R, A], r R) A</code></pre>
<p>Run a Reader in an environment.</p>

</div>
