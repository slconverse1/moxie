---
layout: default
toc: true
terms: false
title: "YAML: a subset for configuration files"
---

# YAML: a subset for configuration files

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>yaml: a practical subset of YAML (YAML 1.2, core types) as `import yaml`. `parse` reads text into a `json.Dyn`; `write` makes text from one. Supported: block mappings and sequences by indentation, plain, single-quoted and double-quoted scalars, flow sequences `[a, b]` and flow mappings `{a: 1}` (which may span lines), block scalars `|` and `&gt;` with `-` and `+` chomping (indentation found from the first line), comments, and `---` and `...` markers (ignored). This is a practical subset: it leaves out what is hard to make safe. Restrictions, reported as errors: explicit indentation digits (`|2`), more-indented lines in a folded block, anchors and aliases (`&amp;`, `*`), tags (`!`), and the reserved indicators `%` `@` and backtick at the start of a plain value or key; a second document, or a `---` or `...` marker with content on its line, or content after `...`; any tab character outside quoted text; duplicate keys in a flow mapping; and documents over 1000000 bytes or lines indented more than 200 spaces (so block nesting stops at 100 levels). Major items left out: multi-line plain and quoted scalars (a value continuing on the next line is an error), and explicit keys (`? k`). Hexadecimal and octal integers (`0x`, `0o`), `.inf` and `.nan` are numbers, and a malformed `0x` or `0o` is an error. Flow collections may span lines, up to 100 levels deep. Keys are always strings: `1: a` has the key &quot;1&quot;. Unreviewed: tested against round trips and examples, not against the full YAML test suite.</p>

<div class="lib">
<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[Dyn, Error]</code></pre>
<p>Reads YAML text into a `json.Dyn`. Errors name the line that is wrong.</p>

<h3 id="write"><code>write</code></h3>
<pre><code>fn write(d Dyn) String</code></pre>
<p>Writes a `json.Dyn` as YAML block text, two spaces per level. Strings are quoted when a plain scalar would read back as something else.</p>

</div>
