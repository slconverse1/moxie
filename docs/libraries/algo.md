---
layout: default
toc: true
terms: false
title: "Algorithms"
---

# Algorithms

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [In-place algorithms: `mutable` blocks](../learn/56-mutable-blocks.html)*

<p>algo: well-known algorithms that are fastest with in-place writes, each a `mutable` block.  Every function takes an array and gives back a new one: the array is copied in, the algorithm writes into the copy in place, and the caller gets an ordinary immutable value, so none of these functions is visible from outside as anything but a pure function. The sizes are compile-time sizes (`Array[T][N]`), so `N` is the same for the argument and the result.</p>

<div class="lib">
<h3 id="quicksort"><code>quicksort</code></h3>
<pre><code>fn quicksort[T Ordered, N](xs Array[T][N]) Array[T][N]</code></pre>
<p>The values in ascending order (an in-place quicksort with an explicit stack, so a long sorted input cannot overflow the call stack).</p>
<pre><code>quicksort((5, 2, 9, 1, 5, 6))
Array(1, 2, 5, 5, 6, 9)</code></pre>

<h3 id="heapsort"><code>heapsort</code></h3>
<pre><code>fn heapsort[T Ordered, N](xs Array[T][N]) Array[T][N]</code></pre>
<p>The values in ascending order (an in-place heapsort: no stack, and the same speed whatever the input).</p>
<pre><code>heapsort((5, 2, 9, 1, 5, 6))
Array(1, 2, 5, 5, 6, 9)</code></pre>

<h3 id="sieve"><code>sieve</code></h3>
<pre><code>fn sieve[N](flags Array[Bool][N]) Array[Bool][N]</code></pre>
<p>The sieve of Eratosthenes: pass an array of `true`, and `flags(i)` comes back `true` exactly when `i` is a prime (0 and 1 are not).</p>
<p>``` flags Array[Bool][10] = fill(true) sieve(flags)   // false, false, true, true, false, true, false, true, false, false ```</p>

<h3 id="components"><code>components</code></h3>
<pre><code>fn components[N](parent Array[Int][N], edges List[(Int, Int)]) Array[Int][N]</code></pre>
<p>Union-find with path halving and union by index: pass `Array(0, 1, 2, ...)` (each item its own root) and a list of edges, and every item comes back labeled with the smallest item connected to it, so two items are connected exactly when their labels are equal.</p>
<pre><code>components((0, 1, 2, 3, 4), List((0, 1), (3, 4), (1, 0)))
Array(0, 0, 2, 3, 3)</code></pre>

<h3 id="merge_sort"><code>merge_sort</code></h3>
<pre><code>fn merge_sort[T Ordered, N](xs Array[T][N]) Array[T][N]</code></pre>
<p>The values in ascending order, keeping equal values in their original order (a bottom-up merge sort that merges runs of 1, 2, 4, ... items between the array and one scratch copy).</p>
<pre><code>merge_sort((5, 2, 9, 1, 5, 6))
Array(1, 2, 5, 5, 6, 9)</code></pre>

<h3 id="counting_sort"><code>counting_sort</code></h3>
<pre><code>fn counting_sort[N](xs Array[Int][N], limit Int) Array[Int][N]</code></pre>
<p>The values in ascending order, for integers known to lie in `0..&lt;limit`: count each value, then write them back (linear time). A value outside the range aborts.</p>
<pre><code>counting_sort((3, 1, 2, 3, 0), 4)
Array(0, 1, 2, 3, 3)</code></pre>

<h3 id="binary_search"><code>binary_search</code></h3>
<pre><code>fn binary_search[T Ordered, N](xs Array[T][N], key T) Result[Int, Error]</code></pre>
<p>The index of `key` in an array that is already in ascending order, or an error when it is not there.</p>
<pre><code>binary_search((1, 3, 5, 7), 5)
Ok(2)</code></pre>

<h3 id="prefix_sums"><code>prefix_sums</code></h3>
<pre><code>fn prefix_sums[N](xs Array[Int][N]) Array[Int][N]</code></pre>
<p>Running totals: item `i` of the result is the sum of items `0` to `i`.</p>
<pre><code>prefix_sums((1, 2, 3, 4))
Array(1, 3, 6, 10)</code></pre>

<h3 id="rotate"><code>rotate</code></h3>
<pre><code>fn rotate[T, N](xs Array[T][N], k Int) Array[T][N]</code></pre>
<p>The items moved left by `k` places, the ones pushed off the front coming back at the end (`k` may be larger than the array, and negative to rotate the other way). Done by three reversals, in place.</p>
<pre><code>rotate((1, 2, 3, 4, 5), 2)
Array(3, 4, 5, 1, 2)</code></pre>

<h3 id="shuffle"><code>shuffle</code></h3>
<pre><code>fn shuffle[T, N](xs Array[T][N], seed Int) Array[T][N]</code></pre>
<p>A shuffle (Fisher-Yates) driven by a seed, so the same seed gives the same order: a function stays pure, and a different seed gives a different order.</p>
<pre><code>shuffle((1, 2, 3, 4, 5), 42)
Array(1, 4, 3, 5, 2)</code></pre>

<h3 id="next_permutation"><code>next_permutation</code></h3>
<pre><code>fn next_permutation[T Ordered, N](xs Array[T][N]) Result[Array[T][N], Error]</code></pre>
<p>The next arrangement in dictionary order, or an error when the array is already the last one (descending). Calling it again and again from the sorted array walks through every distinct permutation once.</p>
<pre><code>next_permutation((1, 2, 3))
Ok(Array(1, 3, 2))</code></pre>

<h3 id="knapsack"><code>knapsack</code></h3>
<pre><code>fn knapsack(weights List[Int], values List[Int], capacity Int) Int</code></pre>
<p>The 0/1 knapsack: the best total value of items (given by their weights and values) that fit in `capacity`, each item used at most once (a dynamic-programming table written in place).</p>
<pre><code>knapsack(List(1, 3, 4, 5), List(1, 4, 5, 7), 7)
9</code></pre>

</div>
