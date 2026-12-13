---
layout: default
toc: true
terms: false
title: "fp.state: the state monad"
---

# fp.state: the state monad

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Available in GC on only (the GC-free dialect does not ship this package).*

*Learn it in the Mixer’s Guide: [State, lenses, lazy sequences, and monoids](../learn/39-state-lenses-monoids.html)*

<p>State: a computation that carries a state. It is `StateT` from `fp.trans` over `Identity`, with the names and the plain `(result, state)` pair that a program wants when there is no other monad underneath.</p>

<div class="lib">
<h3 id="State"><code>State</code></h3>
<pre><code>tuple State[S, A]</code></pre>
<p>A computation that carries a state of type `S` and produces an `A`: `run` takes the state and returns the result with the new state.</p>

<h3 id="state"><code>state</code></h3>
<pre><code>fn state[S, A](f (S) -&gt; (A, S)) State[S, A]</code></pre>
<p>A `State` from a function of the state that returns the result and the new state.</p>

<h3 id="get"><code>get</code></h3>
<pre><code>fn get[S]() State[S, S]</code></pre>
<p>The computation that returns the current state and leaves it unchanged.</p>

<h3 id="put"><code>put</code></h3>
<pre><code>fn put[S](new S) State[S, Unit]</code></pre>
<p>Replaces the state with `new`.</p>

<h3 id="modify"><code>modify</code></h3>
<pre><code>fn modify[S](f (S) -&gt; S) State[S, Unit]</code></pre>
<p>Replaces the state with `f` applied to it.</p>

<h3 id="gets"><code>gets</code></h3>
<pre><code>fn gets[S, A](f (S) -&gt; A) State[S, A]</code></pre>
<p>Reads a value computed from the state, leaving the state unchanged.</p>

<h3 id="eval"><code>eval</code></h3>
<pre><code>fn eval[S, A](m State[S, A], s S) A</code></pre>
<p>Runs the computation from the starting state `s` and returns only the result.</p>

<h3 id="exec"><code>exec</code></h3>
<pre><code>fn exec[S, A](m State[S, A], s S) S</code></pre>
<p>Runs the computation from the starting state `s` and returns only the final state.</p>

<h3 id="traverse"><code>traverse</code></h3>
<pre><code>fn traverse[S, A, B](xs List[A], f (A) -&gt; State[S, B]) State[S, List[B]]</code></pre>
<p>Runs `f` on each element in order, threading the state through, and collects the results.</p>

</div>
