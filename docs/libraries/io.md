---
layout: default
toc: true
terms: false
title: "Byte streams"
---

# Byte streams

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [Byte streams: Reader and Writer](../learn/65-byte-streams.html)*

<p>io: byte streams. `Reader` and `Writer` are the two interfaces a program writes its I/O code against, so the same function works on a file, a socket, standard input and output, and an in-memory `Buffer`.  A reader hands back up to `n` bytes at a time and an empty array at the end. A writer takes all the bytes or gives an `Err`. Both take `ref self`, because reading moves a position and writing adds bytes, so a call names the variable it changes: `ref r.read(16)`.</p>

<div class="lib">
<h3 id="Reader"><code>Reader</code></h3>
<pre><code>interface Reader</code></pre>
<p>Something bytes can be read from.</p>

<h3 id="Writer"><code>Writer</code></h3>
<pre><code>interface Writer</code></pre>
<p>Something bytes can be written to.</p>

<h3 id="Buffer"><code>Buffer</code></h3>
<pre><code>tuple Buffer deriving show</code></pre>
<p>Bytes in memory that can be written to and then read from the front, one after the other.</p>

<h3 id="position"><code>position</code></h3>
<pre><code>fn position(b Buffer) Int = b.pos</code></pre>
<p>The read position of a buffer: how many bytes have been read.</p>

<h3 id="buffer"><code>buffer</code></h3>
<pre><code>fn buffer() Buffer = Buffer(data: List(), pos: 0)</code></pre>
<p>An empty buffer.</p>

<h3 id="buffer_of"><code>buffer_of</code></h3>
<pre><code>fn buffer_of(text String) Buffer = Buffer(data: List(...to_utf8(text)), pos: 0)</code></pre>
<p>A buffer holding `text`, ready to be read from the start.</p>

<h3 id="contents"><code>contents</code></h3>
<pre><code>fn contents(b Buffer) Array[Byte] = b.data |&gt; collect()</code></pre>
<p>Everything in the buffer, whether read yet or not.</p>

<h3 id="say"><code>say</code></h3>
<pre><code>fn say[W Writer](ref w W, text String) Result[Unit, Error]</code></pre>
<p>Write `text` as UTF-8.</p>

<h3 id="read_all"><code>read_all</code></h3>
<pre><code>fn read_all[R Reader](ref r R) Result[Array[Byte], Error]</code></pre>
<p>Read until the end.</p>

<h3 id="copy"><code>copy</code></h3>
<pre><code>fn copy[R Reader, W Writer](ref r R, ref w W) Result[Int, Error]</code></pre>
<p>Copy everything from `r` to `w`, and give the number of bytes moved.</p>

</div>
