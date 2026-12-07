---
layout: default
toc: true
terms: false
title: "TOML: configuration files"
---

# TOML: configuration files

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>toml: TOML configuration text (v1.0), as `import toml`.  `parse` reads text into a `json.Dyn` map, and `write` makes text from one. Supported: comments, keys (bare, quoted, and dotted), `[table]` headers, basic and literal strings, integers (with `_`), floats, booleans, arrays (which may span lines), and inline tables.  Not supported, and reported as errors: `[[array tables]]`, multi-line strings, dates and times, and hexadecimal, octal, or binary numbers.</p>

<div class="lib">
<h3 id="value"><code>value</code></h3>
<pre><code>fn value(s String) Result[json.Dyn, Error]</code></pre>
<p>Each TOML value, written in its syntax, as a `json.Dyn`.</p>

<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[json.Dyn, Error]</code></pre>
<p>Reads TOML text into a `json.Dyn` table. Errors name the first statement that is wrong.</p>

<h3 id="write"><code>write</code></h3>
<pre><code>fn write(d Dyn) Result[String, Error]</code></pre>
<p>Makes TOML text from a `json.Dyn` table. Lists of tables are written as inline arrays of inline tables.</p>

</div>
