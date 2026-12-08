---
layout: default
toc: true
terms: false
title: "XML: a subset for documents"
---

# XML: a subset for documents

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>xml: a practical subset of XML 1.0 as `import xml`. `parse` reads a document into a `Node` tree; `write` makes text from one. Supported: elements, attributes in double or single quotes, text, self-closing tags, comments, the XML declaration (skipped), CDATA sections (read as text), the entities `&amp;lt;` `&amp;gt;` `&amp;amp;` `&amp;quot;` `&amp;apos;`, and numeric character references `&amp;#n;` and `&amp;#xh;`. Whitespace-only text between elements is dropped. Restrictions, reported as errors: DTDs and other markup declarations; processing instructions other than the XML declaration; an encoding other than UTF-8; `&lt;` in attribute values; duplicate attributes; names that do not start with a letter, `_` or `:` (or have more than one colon); a namespace prefix that is not declared in scope; `]]&gt;` in text; any other entity; documents over 1000000 bytes; elements nested deeper than 100; and control characters below 0x20 other than tab, line feed and carriage return, as bytes or as numeric references, and U+FFFE and U+FFFF. Names are ASCII only. Unreviewed: tested against Python&#x27;s ElementTree, not a conformance suite.</p>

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
