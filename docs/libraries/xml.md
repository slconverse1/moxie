---
layout: default
toc: true
terms: false
title: "XML: a subset for documents"
---

# XML: a subset for documents

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>xml: a practical subset of XML 1.0, as `import xml`. `parse` reads a document into a `Node` tree; `write` makes text from one. Unreviewed: tested against Python&#x27;s ElementTree, not a conformance suite.</p>

<div class="lib">
<h3 id="Attribute"><code>Attribute</code></h3>
<pre><code>tuple Attribute(name String, value String) deriving eq, show</code></pre>
<p>An attribute: its name and its value, with entities read.</p>

<h3 id="Node"><code>Node</code></h3>
<pre><code>enum Node deriving eq, show</code></pre>
<p>An element or a piece of text.</p>

<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[Node, Error]</code></pre>
<p>Reads an XML document: the declaration, comments and whitespace are skipped, and the root element is returned.</p>

<h3 id="write"><code>write</code></h3>
<pre><code>fn write(n Node) String</code></pre>
<p>Makes XML text from a tree, with no added whitespace.</p>

</div>
