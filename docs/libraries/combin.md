---
layout: default
toc: true
terms: false
title: "Combinatorics"
---

# Combinatorics

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [88. Combinators and combinatorics](../learn/88-combinatorics-and-combinators.html)*

<p>combin: choosing and arranging the items of a list. Every function gives a new list and leaves its argument alone. The lists are built with `+`, so these suit the sizes a program meets, not huge inputs. `factorial` and `choose` give an `Int`, so a result too big for one aborts, as any overflow does.</p>

<div class="lib">
<h3 id="choose"><code>choose</code></h3>
<pre><code>fn choose(n Int, k Int) Int</code></pre>
<p>The number of ways to choose `k` items from `n`, with no order (n choose k). Zero when `k` is out of range.</p>
<pre><code>choose(5, 2)
10</code></pre>

<h3 id="factorial"><code>factorial</code></h3>
<pre><code>fn factorial(n Int) Int</code></pre>
<p>`n` factorial, the number of orders of `n` items. `factorial(0)` is 1.</p>
<pre><code>factorial(5)
120</code></pre>

<h3 id="powerset"><code>powerset</code></h3>
<pre><code>fn powerset[T](xs List[T]) List[List[T]]</code></pre>
<p>Every subset of `xs`, including the empty one. A list of `n` items has `2^n` subsets.</p>
<pre><code>powerset(List(1, 2))
List(List(), List(2), List(1), List(1, 2))</code></pre>

<h3 id="combinations"><code>combinations</code></h3>
<pre><code>fn combinations[T](xs List[T], k Int) List[List[T]]</code></pre>
<p>Every way to choose `k` items of `xs`, keeping their order. None when `k` is larger than the list, and one empty choice when `k` is zero.</p>
<pre><code>combinations(List(1, 2, 3), 2)
List(List(1, 2), List(1, 3), List(2, 3))</code></pre>

<h3 id="permutations"><code>permutations</code></h3>
<pre><code>fn permutations[T](xs List[T]) List[List[T]]</code></pre>
<p>Every order of `xs`. A list of `n` distinct items has `n!` orders.</p>
<pre><code>permutations(List(1, 2, 3))
List(List(1, 2, 3), List(1, 3, 2), List(2, 1, 3), List(2, 3, 1), List(3, 1, 2), List(3, 2, 1))</code></pre>

</div>
