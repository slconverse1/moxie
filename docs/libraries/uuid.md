---
layout: default
toc: true
terms: false
title: "UUIDs: random version 4 identifiers"
---

# UUIDs: random version 4 identifiers

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [The system around your program](../learn/44-the-system-around-your-program.html)*

<p>uuid: UUIDs (RFC 9562): random version 4 identifiers, the canonical text form, validation and parsing, as `import uuid`. Random identifiers come from the system&#x27;s random source, so they are unpredictable. The text form is lowercase, 8-4-4-4-12 hex digits.</p>

<div class="lib">
<h3 id="format"><code>format</code></h3>
<pre><code>fn format(bs Array[Byte]) String</code></pre>
<p>The canonical text of 16 bytes: `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`.</p>

<h3 id="v4"><code>v4</code></h3>
<pre><code>fn v4() String</code></pre>
<p>A random version 4 UUID: 122 random bits, with the version and variant bits set.</p>

<h3 id="nil"><code>nil</code></h3>
<pre><code>fn nil() String</code></pre>
<p>The nil UUID, all zeros.</p>

<h3 id="is_valid"><code>is_valid</code></h3>
<pre><code>fn is_valid(s String) Bool</code></pre>
<p>True when `s` is a UUID in the 8-4-4-4-12 form, with hex digits in either case.</p>

<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(s String) Result[Array[Byte], Error]</code></pre>
<p>The 16 bytes of a UUID in its text form, or an error when the text is not a UUID.</p>

</div>
