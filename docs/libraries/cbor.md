---
layout: default
toc: true
terms: false
title: "CBOR: the binary form of JSON data"
---

# CBOR: the binary form of JSON data

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>cbor: the CBOR binary format (RFC 8949) for `json.Dyn` values, as `encode` and `decode` (`import cbor`).  The data model is the one `json.Dyn` already has: null, booleans, integers, text, lists, and maps with text keys. Integers use the shortest form the standard allows. Not yet supported, and reported as errors: floats (the language has no bit-level access to a `Float`), byte strings (a `Dyn` has no bytes case), and tags.</p>

<div class="lib">
<h3 id="encode"><code>encode</code></h3>
<pre><code>fn encode(d json.Dyn) Result[Array[Byte], Error]</code></pre>
<p>Write a value as CBOR bytes.</p>

<h3 id="decode"><code>decode</code></h3>
<pre><code>fn decode(bs Array[Byte]) Result[json.Dyn, Error]</code></pre>
<p>Read the CBOR bytes of one value into a `Dyn`. The bytes must hold exactly that value.</p>

</div>
