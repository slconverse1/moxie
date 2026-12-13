---
layout: default
toc: true
terms: false
title: "fp.cont: continuations"
---

# fp.cont: continuations

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Available in GC on only (the GC-free dialect does not ship this package).*

*Learn it in the Mixer’s Guide: [Reader, writer, and continuations](../learn/62-reader-writer-continuations.html)*

<p>Cont: continuation-passing computations, with `call_cc` for early exit. It is `ContT` from `fp.trans` over `Identity`.</p>

<div class="lib">
<h3 id="Cont"><code>Cont</code></h3>
<pre><code>tuple Cont[R, A]</code></pre>
<p>A computation that hands its result to a continuation and returns whatever the continuation returns.</p>

<h3 id="cont"><code>cont</code></h3>
<pre><code>fn cont[R, A](f ((A) -&gt; R) -&gt; R) Cont[R, A]</code></pre>
<p>A `Cont` from a function of the continuation.</p>

<h3 id="call_cc"><code>call_cc</code></h3>
<pre><code>fn call_cc[R, A, B](f ((A) -&gt; Cont[R, B]) -&gt; Cont[R, A]) Cont[R, A]</code></pre>
<p>Call `f` with the current continuation as an escape function: calling it abandons the rest of `f`.</p>

<h3 id="run_cont"><code>run_cont</code></h3>
<pre><code>fn run_cont[R, A](m Cont[R, A], k (A) -&gt; R) R</code></pre>
<p>Run with a final continuation.</p>

<h3 id="eval_cont"><code>eval_cont</code></h3>
<pre><code>fn eval_cont[A](m Cont[A, A]) A</code></pre>
<p>Run with the identity continuation.</p>

</div>
