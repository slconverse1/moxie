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
<p>The end of a conversation: nothing more is sent or received. A finished endpoint is closed with `finish`.</p>

<h3 id="Send"><code>Send</code></h3>
<pre><code>tuple Send[T, S]()</code></pre>
<p>This end sends a `T`, then continues as `S`. The other end receives it.</p>

<h3 id="Recv"><code>Recv</code></h3>
<pre><code>tuple Recv[T, S]()</code></pre>
<p>This end receives a `T`, then continues as `S`. The other end sends it.</p>

<h3 id="Pick"><code>Pick</code></h3>
<pre><code>tuple Pick[A, B]()</code></pre>
<p>This end chooses between two continuations, `A` or `B`, and tells the other end which with `pick_left` or `pick_right`.</p>

<h3 id="Offer"><code>Offer</code></h3>
<pre><code>tuple Offer[A, B]()</code></pre>
<p>This end waits for the other end to choose, then continues as `A` or `B`, read with `offer`.</p>

<h3 id="Endpoint"><code>Endpoint</code></h3>
<pre><code>tuple Endpoint[S]</code></pre>
<p>One end of a conversation whose remaining protocol is `S`. Each step (`send`, `recv`, `pick_left`, and so on) consumes this endpoint and returns the next one, so an endpoint can&#x27;t be used twice.</p>

<h3 id="send"><code>send</code></h3>
<pre><code>fn send[T, S](e Endpoint[Send[T, S]], x T) Result[Endpoint[S], Error]</code></pre>
<p>Sends `x` and returns the endpoint for the rest of the conversation.</p>

<h3 id="recv"><code>recv</code></h3>
<pre><code>fn recv[T, S](e Endpoint[Recv[T, S]]) Result[(T, Endpoint[S]), Error]</code></pre>
<p>Receives a value and returns it with the endpoint for the rest of the conversation.</p>

<h3 id="finish"><code>finish</code></h3>
<pre><code>fn finish(e Endpoint[End]) Unit</code></pre>
<p>Closes a finished conversation. Its type must be `End`, so a conversation cannot be closed early.</p>

<h3 id="Role"><code>Role</code></h3>
<pre><code>tuple Role[P, R, S]</code></pre>
<p>One role&#x27;s part in a three-party conversation (`connect3`): its wire to each of the other two roles, `a` to the first of them in the protocol&#x27;s header and `b` to the second. `P` is the protocol, `R` the role, and `S` the steps the role has left: `Role[Pay, Buyer, SendTo[Seller, Order, End]]` is Buyer before it sends its order to Seller.</p>

<h3 id="SendTo"><code>SendTo</code></h3>
<pre><code>tuple SendTo[R, T, S]()</code></pre>
<p>A role&#x27;s next step sends a `T` to the role `R`, then continues as `S`.</p>

<h3 id="RecvFrom"><code>RecvFrom</code></h3>
<pre><code>tuple RecvFrom[R, T, S]()</code></pre>
<p>A role&#x27;s next step receives a `T` from the role `R`, then continues as `S`.</p>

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
<p>Tells the other end that this side takes the `A` branch, and returns the endpoint for it.</p>

<h3 id="pick_right"><code>pick_right</code></h3>
<pre><code>fn pick_right[A, B](e Endpoint[Pick[A, B]]) Result[Endpoint[B], Error]</code></pre>
<p>Tells the other end that this side takes the `B` branch, and returns the endpoint for it.</p>

<h3 id="offer"><code>offer</code></h3>
<pre><code>fn offer[A, B](e Endpoint[Offer[A, B]]) Result[Branch[Endpoint[A], Endpoint[B]], Error]</code></pre>
<p>Waits for the other end to choose a branch, and returns `Left` or `Right` with the endpoint for that branch.</p>

<h3 id="connect3"><code>connect3</code></h3>
<pre><code>fn connect3[P]() (Role[P, R1, S1], Role[P, R2, S2], Role[P, R3, S3])</code></pre>
<p>Makes a three-party conversation for the protocol `P`: one `Role` for each role of the protocol, in the header&#x27;s order. Each role holds its wire to each other role: `a` to the first other role in the header, `b` to the second.</p>

<h3 id="send_to"><code>send_to</code></h3>
<pre><code>fn send_to[Peer](r Role[P, R, SendTo[Peer, T, S]], x T) Result[Role[P, R, S], Error]</code></pre>
<p>The role&#x27;s next step: it sends `x` to the role `Peer`, and gets back the role with its steps left. The next step must be this one.</p>

<h3 id="recv_from"><code>recv_from</code></h3>
<pre><code>fn recv_from[Peer](r Role[P, R, RecvFrom[Peer, T, S]]) Result[(T, Role[P, R, S]), Error]</code></pre>
<p>The role&#x27;s next step: it receives a value from the role `Peer`, and gets back the value with the role&#x27;s steps left.</p>

<h3 id="finish_role"><code>finish_role</code></h3>
<pre><code>fn finish_role(r Role[P, R, End]) Unit</code></pre>
<p>Closes a role once none of its steps are left. A role that still has steps to take is an error.</p>

<h3 id="decide"><code>decide</code></h3>
<pre><code>fn decide[label](r Role[P, R, Decide[K, label, S, ...]]) Result[Role[P, R, S], Error]</code></pre>
<p>The chooser of a choice makes it: it sends the label to each other role, and gets back its role with the steps of that branch left. The label must be a branch of the choice.</p>

<h3 id="offer-role"><code>offer</code></h3>
<pre><code>fn offer[Chooser](r Role[P, R, Offer[Chooser, K, label, S, ...]]) Result[Enum, Error]</code></pre>
<p>A role that is not the chooser reads the chooser&#x27;s label. It gets back a value of the choice&#x27;s enum, with one case per label, and each case holds the role with that branch&#x27;s steps left. A `when` on it must cover every label.</p>

</div>
