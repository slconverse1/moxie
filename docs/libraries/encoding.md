---
layout: default
toc: true
terms: false
title: "Encoding"
---

# Encoding

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>encoding: hex, base64 (RFC 4648, the standard and the URL-safe alphabets), and percent-encoding of text (RFC 3986), as `import encoding`. Encoders return text. Decoders return the bytes, or an `Err` for input that is not valid: a bad digit, a bad character, or a length that no encoding of any bytes could have.</p>

<div class="lib">
<h3 id="hex_encode"><code>hex_encode</code></h3>
<pre><code>fn hex_encode(bs Array[Byte]) String</code></pre>
<p>The bytes as lowercase hex: two digits for each byte.</p>

<h3 id="hex_decode"><code>hex_decode</code></h3>
<pre><code>fn hex_decode(s String) Result[Array[Byte], Error]</code></pre>
<p>The bytes of a hex string, two digits to a byte. Upper and lower case digits are both accepted.</p>

<h3 id="base64_encode"><code>base64_encode</code></h3>
<pre><code>fn base64_encode(bs Array[Byte]) String</code></pre>
<p>Standard base64 (RFC 4648 section 4), with `=` padding.</p>

<h3 id="base64url_encode"><code>base64url_encode</code></h3>
<pre><code>fn base64url_encode(bs Array[Byte]) String</code></pre>
<p>URL-safe base64 (RFC 4648 section 5), with `=` padding.</p>

<h3 id="base64_decode"><code>base64_decode</code></h3>
<pre><code>fn base64_decode(s String) Result[Array[Byte], Error]</code></pre>
<p>The bytes of standard base64 (RFC 4648 section 4).</p>

<h3 id="base64url_decode"><code>base64url_decode</code></h3>
<pre><code>fn base64url_decode(s String) Result[Array[Byte], Error]</code></pre>
<p>The bytes of URL-safe base64 (RFC 4648 section 5).</p>

<h3 id="percent_encode"><code>percent_encode</code></h3>
<pre><code>fn percent_encode(s String) String</code></pre>
<p>The text with every byte that is not an unreserved character written as `%` and two hex digits. Unreserved characters are letters, digits, `-`, `.`, `_`, and `~`.</p>

<h3 id="percent_decode"><code>percent_decode</code></h3>
<pre><code>fn percent_decode(s String) Result[String, Error]</code></pre>
<p>The text of a percent-encoded string. `%` must be followed by two hex digits, and the bytes must be valid UTF-8.</p>

</div>
