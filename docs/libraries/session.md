---
layout: default
toc: true
terms: false
title: "Session types"
---

# Session types

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [Session types: a channel that remembers the conversation](../learn/52-session-types.html)*

<p>Session types: a channel pair whose type says what is sent and received, in order (`import session`).</p>

<div class="lib">
<h3 id="End"><code>End</code></h3>
<pre><code>tuple End()</code></pre>
<p><em>No description yet.</em></p>

<h3 id="Send"><code>Send</code></h3>
<pre><code>tuple Send[T, S]()</code></pre>
<p><em>No description yet.</em></p>

<h3 id="Recv"><code>Recv</code></h3>
<pre><code>tuple Recv[T, S]()</code></pre>
<p><em>No description yet.</em></p>

<h3 id="Pick"><code>Pick</code></h3>
<pre><code>tuple Pick[A, B]()</code></pre>
<p><em>No description yet.</em></p>

<h3 id="Offer"><code>Offer</code></h3>
<pre><code>tuple Offer[A, B]()</code></pre>
<p><em>No description yet.</em></p>

<h3 id="Endpoint"><code>Endpoint</code></h3>
<pre><code>tuple Endpoint[S]</code></pre>
<p><em>No description yet.</em></p>

<h3 id="send"><code>send</code></h3>
<pre><code>fn send[T, S](e Endpoint[Send[T, S]], x T) Result[Endpoint[S], Error]</code></pre>
<p><em>No description yet.</em></p>

<h3 id="recv"><code>recv</code></h3>
<pre><code>fn recv[T, S](e Endpoint[Recv[T, S]]) Result[(T, Endpoint[S]), Error]</code></pre>
<p><em>No description yet.</em></p>

<h3 id="finish"><code>finish</code></h3>
<pre><code>fn finish(e Endpoint[End]) Unit</code></pre>
<p><em>No description yet.</em></p>

<h3 id="Peer"><code>Peer</code></h3>
<pre><code>tuple Peer[S]()</code></pre>
<p>The type of the other end of a conversation: `Peer[Send[Int, End]]` is `Recv[Int, End]`.  The checker works the dual out.</p>

<h3 id="connect"><code>connect</code></h3>
<pre><code>fn connect[S]() (Endpoint[S], Endpoint[Peer[S]])</code></pre>
<p>Makes a conversation: your end has the type `S`, and the other end has the dual type `Peer[S]`.</p>

<h3 id="Branch"><code>Branch</code></h3>
<pre><code>enum Branch[A, B]</code></pre>
<p>What the other side chose, when it was your turn to listen: `Left` or `Right`, each carrying the endpoint for that branch.</p>

<h3 id="pick_left"><code>pick_left</code></h3>
<pre><code>fn pick_left[A, B](e Endpoint[Pick[A, B]]) Result[Endpoint[A], Error]</code></pre>
<p><em>No description yet.</em></p>

<h3 id="pick_right"><code>pick_right</code></h3>
<pre><code>fn pick_right[A, B](e Endpoint[Pick[A, B]]) Result[Endpoint[B], Error]</code></pre>
<p><em>No description yet.</em></p>

<h3 id="offer"><code>offer</code></h3>
<pre><code>fn offer[A, B](e Endpoint[Offer[A, B]]) Result[Branch[Endpoint[A], Endpoint[B]], Error]</code></pre>
<p><em>No description yet.</em></p>

</div>
