---
layout: default
toc: true
terms: false
title: "CSV: comma-separated values"
---

# CSV: comma-separated values

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>csv: comma-separated values (RFC 4180), as `import csv`.  `parse` reads text into rows of fields, and `write` makes text from rows. A field may be quoted; inside quotes a comma or a line break is part of the field, and `&quot;&quot;` stands for one quote.  Both `\n` and `\r\n` end a row, and blank lines are skipped.  `write` quotes any field that needs it and ends each row with `\n`.</p>

<div class="lib">
<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[List[List[String]], Error]</code></pre>
<p>The rows of CSV text, each a list of fields. An unclosed quote is an `Err`.</p>

<h3 id="write"><code>write</code></h3>
<pre><code>fn write(rows List[List[String]]) String</code></pre>
<p>The text of rows of fields, as CSV: each row on its own line, and each field quoted when it needs it.</p>

<h3 id="records"><code>records</code></h3>
<pre><code>fn records(text String) Result[List[List[(String, String)]], Error]</code></pre>
<p>The rows after the first, each as a list of (header name, field) pairs. Every row must have as many fields as the header; a row that does not is an `Err`, and empty text gives no records. Use `field` to read one value by its name.</p>

<h3 id="field"><code>field</code></h3>
<pre><code>fn field(rec List[(String, String)], name String) Result[String, Error]</code></pre>
<p>The field of a record with this name. An unknown name is an `Err`.</p>

</div>
