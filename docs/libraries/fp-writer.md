---
layout: default
toc: true
terms: false
title: "fp.writer: the writer monad"
---

# fp.writer: the writer monad

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Available in GC on only (the GC-free dialect does not ship this package).*

*Learn it in the Mixer’s Guide: [Reader, writer, and continuations](../learn/62-reader-writer-continuations.html)*

<p>Writer: a computation that produces a value and appends to a log. It is `WriterT` from `fp.trans` over `Identity`.</p>

<div class="lib">
<h3 id="Writer"><code>Writer</code></h3>
<pre><code>tuple Writer[W, A]</code></pre>
<p>A value and the entries logged while computing it.</p>

<h3 id="writer"><code>writer</code></h3>
<pre><code>fn writer[W, A](value A, log List[W]) Writer[W, A]</code></pre>
<p>A `Writer` from a value and its log.</p>

<h3 id="tell"><code>tell</code></h3>
<pre><code>fn tell[W](entry W) Writer[W, Unit]</code></pre>
<p>Log one entry.</p>

<h3 id="tell_all"><code>tell_all</code></h3>
<pre><code>fn tell_all[W](entries List[W]) Writer[W, Unit]</code></pre>
<p>Log several entries.</p>

<h3 id="listen"><code>listen</code></h3>
<pre><code>fn listen[W, A](m Writer[W, A]) Writer[W, (A, List[W])]</code></pre>
<p>A value with its log, as the pair `(value, log)`.</p>

<h3 id="censor"><code>censor</code></h3>
<pre><code>fn censor[W, A](f (List[W]) -&gt; List[W], m Writer[W, A]) Writer[W, A]</code></pre>
<p>Change every entry of a computation&#x27;s log.</p>

<h3 id="run_writer"><code>run_writer</code></h3>
<pre><code>fn run_writer[W, A](m Writer[W, A]) (A, List[W])</code></pre>
<p>The result and the log, as a pair.</p>

<h3 id="exec_writer"><code>exec_writer</code></h3>
<pre><code>fn exec_writer[W, A](m Writer[W, A]) List[W]</code></pre>
<p>Just the log.</p>

</div>
