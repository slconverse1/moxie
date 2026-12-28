---
layout: default
toc: true
terms: false
title: "JSON and data from outside"
---

# JSON and data from outside

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>json: data from outside as an ordinary closed type, with no run-time reflection, as `import json`. `Dyn` is a plain enum: null, bool, int, float, text, list, and a map kept as a `Dict` from key to value, in the order written.</p>

<div class="lib">
<h3 id="Entry"><code>Entry</code></h3>
<pre><code>tuple Entry deriving eq, show</code></pre>
<p>One entry of a `DMap`, as a list: its key and its value. `entries_of` gives a map&#x27;s entries in the order they were written.</p>

<h3 id="Dyn"><code>Dyn</code></h3>
<pre><code>enum Dyn deriving eq, show</code></pre>
<p>A JSON value: `DNull`, `DBool`, `DInt`, `DFloat`, `DText`, `DList`, or `DMap`. `parse` reads text into one, and `to_json()` writes it back. Read a value with `d.field(key)`, `d.at(i)`, `d.as_bool()`, `d.as_int()`, `d.as_float()` (an `Int` converts), `d.as_text()` and `d.as_list()`; each gives a `Result` and never aborts, and `d.is_null()` is a `Bool`. Write it with `d.to_json()`, compact, entries in order.</p>

<h3 id="entries_of"><code>entries_of</code></h3>
<pre><code>fn entries_of(fs Dict[String, Dyn]) List[Entry]</code></pre>
<p>A map&#x27;s entries as a list, in the order written.</p>

<h3 id="dict_of"><code>dict_of</code></h3>
<pre><code>fn dict_of(es List[Entry]) Dict[String, Dyn]</code></pre>
<p>A map from a list of entries: a key written twice keeps its first value and place, as `field` always found the first.</p>

<h3 id="Dynable"><code>Dynable</code></h3>
<pre><code>interface Dynable</code></pre>
<p>What a type needs to be a field of a generic type that derives `dyn`: a `Dyn` form to write and a way to read it back. `Int`, `Float`, `Bool`, `String`, `List` of such a type, and every type that derives `dyn` have it.</p>

<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[Dyn, Error]</code></pre>
<p><em>No description yet.</em></p>

</div>
