---
layout: default
toc: true
terms: false
title: "fp.combinators: combinators"
---

# fp.combinators: combinators

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [88. Combinators and combinatorics](../learn/88-combinatorics-and-combinators.html)*

<p>Combinators: functions built out of other functions, with no free names of their own. They are the classic set from combinatory logic, named after the letter that Haskell and the logic literature use, plus `on` and the fixpoint `fix` that makes recursion without a name.</p>

<div class="lib">
<h3 id="I"><code>I</code></h3>
<pre><code>fn I[A](x A) A</code></pre>
<p>The identity combinator I: gives its argument back. `I(x)` is `x`.</p>

<h3 id="K"><code>K</code></h3>
<pre><code>fn K[A, B](x A) (B) -&gt; A</code></pre>
<p>The constant combinator K: `K(x)` is a function that ignores its argument and gives `x`.</p>

<h3 id="S"><code>S</code></h3>
<pre><code>fn S[A, B, C](f (A) -&gt; (B) -&gt; C) (A) -&gt; (B) -&gt; C</code></pre>
<p>The S combinator: `S(f)(g)(x)` is `f(x)(g(x))`, so it shares `x` between two functions.</p>

<h3 id="B"><code>B</code></h3>
<pre><code>fn B[A, B, C](f (B) -&gt; C) (A) -&gt; (B) -&gt; C</code></pre>
<p>The composition combinator B: `B(f)(g)(x)` is `f(g(x))`.</p>

<h3 id="C"><code>C</code></h3>
<pre><code>fn C[A, B, R](f (A) -&gt; (B) -&gt; R) (B) -&gt; (A) -&gt; R</code></pre>
<p>The flip combinator C: `C(f)(x)(y)` is `f(y)(x)`.</p>

<h3 id="on"><code>on</code></h3>
<pre><code>fn on[A, B, R](g (B, B) -&gt; R, f (A) -&gt; B) (A, A) -&gt; R</code></pre>
<p>`on(g, f)(a, b)` is `g(f(a), f(b))`: it compares two values by a key, as in `on(compare, key)`.</p>

<h3 id="fix"><code>fix</code></h3>
<pre><code>fn fix[A, B](f ((A) -&gt; B) -&gt; (A) -&gt; B) (A) -&gt; B</code></pre>
<p>The fixpoint combinator Y, in the form that delays the recursion: `fix(f)` is a function `g` with `g(x) == f(g)(x)`.</p>

</div>
