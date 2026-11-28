---
layout: default
toc: true
terms: false
title: "JSON and data from outside"
---

# JSON and data from outside

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>json: data from outside as an ordinary closed type, with no run-time reflection.  `Dyn` is a plain enum: null, bool, int, float, text, list, and a map kept as a list of `Entry` in the order written. `parse(text)` reads JSON into it, and `to_json()` writes it back. Reading from a `Dyn` is a lookup that gives a `Result` (`d.field(&quot;name&quot;)`, `d.at(0)`, `d.as_int()`), so a missing key or a value of the wrong kind is an `Err`, never an abort. A map is a list of entries, not a `Dict`, because a `Dict` has a fixed capacity and a document&#x27;s size is not known.</p>

<div class="lib">
<h3 id="Entry"><code>Entry</code></h3>
<pre><code>tuple Entry deriving eq, show</code></pre>
<p>One entry of a `DMap`: its key and its value. A map keeps its entries in the order they were written.</p>

<h3 id="Dyn"><code>Dyn</code></h3>
<pre><code>enum Dyn deriving eq, show</code></pre>
<p>A JSON value: `DNull`, `DBool`, `DInt`, `DFloat`, `DText`, `DList`, or `DMap`. `parse` reads text into one, and `to_json()` writes it back.</p>

<h3 id="Dynable"><code>Dynable</code></h3>
<pre><code>interface Dynable</code></pre>
<p>What a type needs to be a field of a generic type that derives `dyn`: a `Dyn` form to write and a way to read it back. `Int`, `Float`, `Bool`, `String`, `List` of such a type, and every type that derives `dyn` have it.</p>

<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[Dyn, Error]</code></pre>
<p>Read JSON text into a `Dyn`.</p>
<pre><code>parse(&quot;[1, true]&quot;)
Ok(DList(List(DInt(1), DBool(true))))</code></pre>

</div>
