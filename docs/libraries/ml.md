---
layout: default
toc: true
terms: false
title: "Machine learning, lite"
---

# Machine learning, lite

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [Machine learning, lite](../learn/76-machine-learning-lite.html)*

<p>ml: machine learning for learning the ideas, in plain moxie. Three small methods on one number per example: a logistic model trained by gradient descent, a nearest-neighbour rule and two-group clustering. Each is a few lines you can read, and a bad input is an `Err`, never a surprise.</p>

<div class="lib">
<h3 id="Model"><code>Model</code></h3>
<pre><code>tuple Model</code></pre>
<p>A logistic model of one number: the weight and the bias of the line that is passed through the sigmoid.</p>

<h3 id="sigmoid"><code>sigmoid</code></h3>
<pre><code>fn sigmoid(z Double) Double</code></pre>
<p>The S-shaped squashing function: any number in, a number between 0 and 1 out.</p>
<pre><code>sigmoid(0.0)
0.5</code></pre>

<h3 id="probability"><code>probability</code></h3>
<pre><code>fn probability(m Model, x Double) Double</code></pre>
<p>The probability that `x` belongs to class 1.</p>

<h3 id="classify"><code>classify</code></h3>
<pre><code>fn classify(m Model, x Double) Double</code></pre>
<p>The class for `x`: 1.0 when the probability is at least one half, otherwise 0.0.</p>

<h3 id="fit"><code>fit</code></h3>
<pre><code>fn fit[N](xs Array[Double][N], labels Array[Double][N], rate Double, steps Int) Result[Model, Error]</code></pre>
<p>Trains the model by gradient descent: each step moves the weight and the bias a little way downhill on the average error, `steps` times, by `rate` of the slope. Labels must be 0.0 or 1.0, there must be one label per example and at least one example, and the number of steps must not be negative.</p>

<h3 id="nearest_label"><code>nearest_label</code></h3>
<pre><code>fn nearest_label[N](xs Array[Double][N], labels Array[Double][N], query Double) Result[Double, Error]</code></pre>
<p>The label of the example whose value is closest to `query`; the first one wins a tie.</p>

<h3 id="two_means"><code>two_means</code></h3>
<pre><code>fn two_means[N](xs Array[Double][N], steps Int) Result[(Double, Double), Error]</code></pre>
<p>Splits the numbers into two groups. The two centres start at the smallest and the largest value; each step gives every number to its nearer centre and then moves each centre to the average of its group.</p>

</div>
