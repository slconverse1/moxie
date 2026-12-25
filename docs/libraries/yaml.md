---
layout: default
toc: true
terms: false
title: "YAML: a subset for configuration files"
---

# YAML: a subset for configuration files

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [JSON and data from outside](../learn/30-json.html)*

<p>yaml: a practical subset of YAML (YAML 1.2, core types), as `import yaml`. `parse` reads text into a `json.Dyn`; `write` makes text from one. Unreviewed: tested against round trips and examples, not against the full YAML test suite.</p>

<div class="lib">
<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(text String) Result[json.Dyn, Error]</code></pre>
<p>Reads YAML text into a `json.Dyn`. Errors name the line that is wrong.</p>

<h3 id="write"><code>write</code></h3>
<pre><code>fn write(d json.Dyn) String</code></pre>
<p>Writes a `json.Dyn` as YAML block text, two spaces per level. Strings are quoted when a plain scalar would read back as something else.</p>

</div>
