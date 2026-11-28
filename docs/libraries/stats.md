---
layout: default
toc: true
terms: false
title: "Statistics and prediction"
---

# Statistics and prediction

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [Statistics and prediction](../learn/32-statistics.html)*

<p>stats: statistics and prediction for learning the ideas.  Every function works on an `Array[Double][N]`. The functions that take two arrays (`covariance`, `fit_line`, `rmse`) need the same number of values in each, and a mismatch the compiler can see (arrays of known, different sizes) is a compile error; otherwise the program stops with a failed assertion. Each function is a few lines you can read. Averages and spreads need at least one value, and the spread of a single value is 0.</p>

<div class="lib">
<h3 id="total"><code>total</code></h3>
<pre><code>fn total[N](xs Array[Double][N]) Double</code></pre>
<p>The sum of the values.</p>
<pre><code>total((1.0, 2.0, 3.0, 4.0))
10.0</code></pre>

<h3 id="mean"><code>mean</code></h3>
<pre><code>fn mean[N](xs Array[Double][N]) Double</code></pre>
<p>The average: the total divided by the count.</p>
<pre><code>mean((1.0, 2.0, 3.0, 4.0))
2.5</code></pre>

<h3 id="variance"><code>variance</code></h3>
<pre><code>fn variance[N](xs Array[Double][N]) Double</code></pre>
<p>The average squared distance from the mean (divide by n: these values are the whole population).</p>
<pre><code>variance((2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0))
4.0</code></pre>

<h3 id="stddev"><code>stddev</code></h3>
<pre><code>fn stddev[N](xs Array[Double][N]) Double</code></pre>
<p>The square root of the variance, in the units of the data.</p>
<pre><code>stddev((2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0))
2.0</code></pre>

<h3 id="sample_variance"><code>sample_variance</code></h3>
<pre><code>fn sample_variance[N](xs Array[Double][N]) Double</code></pre>
<p>The same, dividing by n - 1, which is the usual estimate when the values are a sample of a larger population.</p>
<pre><code>sample_variance((1.0, 2.0, 3.0, 4.0))
1.6666666666666667</code></pre>

<h3 id="sample_stddev"><code>sample_stddev</code></h3>
<pre><code>fn sample_stddev[N](xs Array[Double][N]) Double</code></pre>
<p>The square root of the sample variance.</p>

<h3 id="median"><code>median</code></h3>
<pre><code>fn median[N](xs Array[Double][N]) Double</code></pre>
<p>The middle value, or the average of the two middle values when there is an even number.</p>
<pre><code>median((3.0, 1.0, 2.0))
median((4.0, 1.0, 3.0, 2.0))
2.0
2.5</code></pre>

<h3 id="quantile"><code>quantile</code></h3>
<pre><code>fn quantile[N](xs Array[Double][N], q Double) Result[Double, Error]</code></pre>
<p>`q` runs from 0.0 (the smallest value) to 1.0 (the largest); 0.5 is the median. Between two values it interpolates.</p>
<pre><code>quantile((1.0, 2.0, 3.0, 4.0, 5.0), 0.5)
quantile((1.0, 2.0), 1.5)
Ok(3.0)
Err(Error(code: 1, message: &quot;quantile: q must be between 0.0 and 1.0&quot;))</code></pre>

<h3 id="z_scores"><code>z_scores</code></h3>
<pre><code>fn z_scores[N](xs Array[Double][N]) Result[Array[Double][N], Error]</code></pre>
<p>Each value as a number of standard deviations from the mean. A list with no spread has no z-scores.</p>
<pre><code>z_scores((2.0, 2.0))
Err(Error(code: 1, message: &quot;z_scores: the values do not vary&quot;))</code></pre>

<h3 id="covariance"><code>covariance</code></h3>
<pre><code>fn covariance[N](xs Array[Double][N], ys Array[Double][N]) Double</code></pre>
<p>Positive when the two tend to rise together, negative when one rises as the other falls.</p>
<pre><code>covariance((1.0, 2.0, 3.0), (2.0, 4.0, 6.0))
1.3333333333333333</code></pre>

<h3 id="correlation"><code>correlation</code></h3>
<pre><code>fn correlation[N](xs Array[Double][N], ys Array[Double][N]) Result[Double, Error]</code></pre>
<p>From -1.0 (a perfect downhill line) through 0.0 (no straight-line relationship) to 1.0 (a perfect uphill line).</p>
<pre><code>correlation((1.0, 2.0, 3.0), (2.0, 4.0, 6.0))
Ok(1.0)</code></pre>

<h3 id="Line"><code>Line</code></h3>
<pre><code>tuple Line</code></pre>
<p>y is predicted as `slope * x + intercept`. `r_squared` says how much of the variation in y the line explains: 1.0 is a perfect fit, and 0.0 is no better than always guessing the mean of y.</p>

<h3 id="fit_line"><code>fit_line</code></h3>
<pre><code>fn fit_line[N](xs Array[Double][N], ys Array[Double][N]) Result[Line, Error]</code></pre>
<p>The least-squares line: the one that makes the squared errors in y as small as they can be.</p>
<pre><code>fit_line((1.0, 2.0, 3.0), (2.0, 4.0, 6.0))
Ok(Line(slope: 2.0, intercept: 0.0, r_squared: 1.0))</code></pre>

<h3 id="predict"><code>predict</code></h3>
<pre><code>fn predict(line Line, x Double) Double</code></pre>
<p>The y that the line gives for `x`.</p>
<pre><code>predict(Line(slope: 2.0, intercept: 1.0, r_squared: 1.0), 4.0)
9.0</code></pre>

<h3 id="predict_all"><code>predict_all</code></h3>
<pre><code>fn predict_all[N](line Line, xs Array[Double][N]) Array[Double][N]</code></pre>
<p>The prediction for each x.</p>
<pre><code>predict_all(Line(slope: 2.0, intercept: 1.0, r_squared: 1.0), (1.0, 2.0))
Array(3.0, 5.0)</code></pre>

<h3 id="rmse"><code>rmse</code></h3>
<pre><code>fn rmse[N](actual Array[Double][N], predicted Array[Double][N]) Double</code></pre>
<p>The typical size of the errors, in the units of y. Large mistakes count for more than small ones.</p>
<pre><code>rmse((1.0, 2.0, 3.0), (1.0, 2.0, 3.0))
0.0</code></pre>

<h3 id="mean_absolute_error"><code>mean_absolute_error</code></h3>
<pre><code>fn mean_absolute_error[N](actual Array[Double][N], predicted Array[Double][N]) Double</code></pre>
<p>The average size of the errors, with every error counting the same.</p>
<pre><code>mean_absolute_error((1.0, 2.0, 3.0), (2.0, 2.0, 5.0))
1.0</code></pre>

<h3 id="moving_average"><code>moving_average</code></h3>
<pre><code>fn moving_average[N](xs Array[Double][N], window Int) List[Double]</code></pre>
<p>The average of each `window` values in a row, which smooths out the ups and downs.</p>
<pre><code>moving_average((1.0, 2.0, 3.0, 4.0), 2)
List(1.5, 2.5, 3.5)</code></pre>

<h3 id="smooth"><code>smooth</code></h3>
<pre><code>fn smooth[N](xs Array[Double][N], alpha Double) Double</code></pre>
<p>Exponential smoothing: each new value pulls the running level toward itself by `alpha` (0.0 to 1.0). A big alpha follows the data closely, and a small one changes slowly. The level after the last value is also the forecast for the next one.</p>
<pre><code>smooth((10.0, 20.0), 0.5)
15.0</code></pre>

</div>
