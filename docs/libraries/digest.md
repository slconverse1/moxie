---
layout: default
toc: true
terms: false
title: "Digest: SHA-256 and HMAC (unreviewed)"
---

# Digest: SHA-256 and HMAC (unreviewed)

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [The system around your program](../learn/44-the-system-around-your-program.html)*

<p>digest: SHA-256 and HMAC-SHA-256 (FIPS 180-4, RFC 2104), as `import digest`. Each function takes bytes (or text, through its `_hex` form) and returns the digest as bytes; `_hex` forms return lowercase hex. A digest is a fingerprint, not a password hash: for passwords use a dedicated slow function. Unreviewed: this is tested against hashlib and hmac, but no cryptography expert has reviewed it. Use it knowingly.</p>

<div class="lib">
<h3 id="sha256"><code>sha256</code></h3>
<pre><code>fn sha256(bs Array[Byte]) Array[Byte]</code></pre>
<p>The SHA-256 digest of `bs`: 32 bytes.</p>

<h3 id="sha256_hex"><code>sha256_hex</code></h3>
<pre><code>fn sha256_hex(text String) String</code></pre>
<p>The SHA-256 digest of the UTF-8 bytes of `text`, in lowercase hex.</p>

<h3 id="hmac_sha256"><code>hmac_sha256</code></h3>
<pre><code>fn hmac_sha256(key Array[Byte], msg Array[Byte]) Array[Byte]</code></pre>
<p>HMAC-SHA-256 of `msg` under `key`: 32 bytes.</p>

<h3 id="hmac_sha256_hex"><code>hmac_sha256_hex</code></h3>
<pre><code>fn hmac_sha256_hex(key String, msg String) String</code></pre>
<p>HMAC-SHA-256 of the UTF-8 bytes of `msg` under the UTF-8 bytes of `key`, in lowercase hex.</p>

</div>
