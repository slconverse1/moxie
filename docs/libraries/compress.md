---
layout: default
toc: true
terms: false
title: "Compression: DEFLATE, zlib, gzip (unreviewed)"
---

# Compression: DEFLATE, zlib, gzip (unreviewed)

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [The system around your program](../learn/44-the-system-around-your-program.html)*

<p>compress: DEFLATE (RFC 1951) with its zlib (RFC 1950) and gzip (RFC 1952) wrappers, and the CRC-32 and Adler-32 checksums, as `import compress`. Reading takes every block kind: stored, fixed Huffman and dynamic Huffman, and checks the checksums. Writing uses LZ77 matches with the fixed Huffman code, which every inflater reads; it compresses repeated text well but does not search for the best match. Unreviewed: tested against Python&#x27;s zlib in both directions, but not checked against other implementations for malformed input.</p>

<div class="lib">
<h3 id="crc32"><code>crc32</code></h3>
<pre><code>fn crc32(bs Array[Byte]) UInt32</code></pre>
<p>The CRC-32 (IEEE) of `bs`: the checksum gzip stores.</p>

<h3 id="adler32"><code>adler32</code></h3>
<pre><code>fn adler32(bs Array[Byte]) UInt32</code></pre>
<p>The Adler-32 of `bs`: the checksum zlib stores.</p>

<h3 id="inflate"><code>inflate</code></h3>
<pre><code>fn inflate(bs Array[Byte]) Result[Array[Byte], Error]</code></pre>
<p>Reads a DEFLATE stream (RFC 1951): raw, with no header and no checksum.</p>

<h3 id="zlib_decompress"><code>zlib_decompress</code></h3>
<pre><code>fn zlib_decompress(bs Array[Byte]) Result[Array[Byte], Error]</code></pre>
<p>Reads a zlib stream (RFC 1950): a two-byte header, the DEFLATE data, and an Adler-32 checked against the result.</p>

<h3 id="gzip_decompress"><code>gzip_decompress</code></h3>
<pre><code>fn gzip_decompress(bs Array[Byte]) Result[Array[Byte], Error]</code></pre>
<p>Reads a gzip file (RFC 1952): its header fields, the DEFLATE data, and the CRC-32 and size checked against the result.</p>

<h3 id="deflate"><code>deflate</code></h3>
<pre><code>fn deflate(bs Array[Byte]) Array[Byte]</code></pre>
<p>Compresses `bs` as a raw DEFLATE stream.</p>

<h3 id="zlib_compress"><code>zlib_compress</code></h3>
<pre><code>fn zlib_compress(bs Array[Byte]) Array[Byte]</code></pre>
<p>Compresses `bs` as a zlib stream: the header, the DEFLATE data, and the Adler-32.</p>

<h3 id="gzip_compress"><code>gzip_compress</code></h3>
<pre><code>fn gzip_compress(bs Array[Byte]) Array[Byte]</code></pre>
<p>Compresses `bs` as a gzip file, with no name, time or comment.</p>

</div>
