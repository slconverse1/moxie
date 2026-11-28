---
layout: default
toc: true
terms: false
title: "fp.freer: the freer monad"
---

# fp.freer: the freer monad

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Available in moxie/gc (the GC-free dialect does not ship this package).*

*Learn it in the Mixer’s Guide: [Programs with effects as data: the freer monad](../learn/42-freer-monad.html)*

<p>Freer: the freer monad. A program is data built from commands of type `C[X]` (an enum or a `type union` of enums whose cases say what each command answers with), and what to do with each answer. `C` needs no `Functor`. A handler is an ordinary function that matches on the commands; one that handles some of them and passes the rest on makes handlers compose.</p>

<div class="lib">
<h3 id="Prog"><code>Prog</code></h3>
<pre><code>enum Prog[C[_], A]</code></pre>
<p>Either a finished value, or a command and the rest of the program, as a function of the command&#x27;s answer.</p>

<h3 id="done"><code>done</code></h3>
<pre><code>fn done[C[_], A](a A) Prog[C, A]</code></pre>
<p>A finished program.</p>

<h3 id="send"><code>send</code></h3>
<pre><code>fn send[C[_], X](c C[X]) Prog[C, X]</code></pre>
<p>One command as a program that returns its answer.</p>

<h3 id="bind"><code>bind</code></h3>
<pre><code>fn bind[C[_], X, A](c C[X], k (X) -&gt; Prog[C, A]) Prog[C, A]</code></pre>
<p>A command and what to do with its answer: the handler&#x27;s way to pass a command it does not handle on to the next handler.</p>

</div>
