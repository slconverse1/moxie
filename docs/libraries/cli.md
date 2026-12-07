---
layout: default
toc: true
terms: false
title: "Command-line arguments"
---

# Command-line arguments

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [The system around your program](../learn/44-the-system-around-your-program.html)*

<p>cli: reads a program&#x27;s command-line arguments, as `import cli`.  Give `parse` the list of arguments (`args` without the program&#x27;s name, as `List(args...)`), and read them back with `option`, `has`, and `positional`. The rules: `--name=value` sets an option; a bare `--name` or a short `-x` sets a flag to &quot;true&quot;; anything else is a positional argument; `--` ends the options, and every argument after it is positional. A value that starts with a dash must be written with `=`. A repeated option keeps its last value.</p>

<div class="lib">
<h3 id="Parsed"><code>Parsed</code></h3>
<pre><code>tuple Parsed</code></pre>
<p>The parsed arguments: the positional arguments in order, and the (name, value) options in the order they were given.</p>

<h3 id="parse"><code>parse</code></h3>
<pre><code>fn parse(args List[String]) Parsed</code></pre>
<p>Reads the arguments into positional arguments and options.</p>

<h3 id="option"><code>option</code></h3>
<pre><code>fn option(p Parsed, name String) Option[String]</code></pre>
<p>The value of the last option with this name, or `None` when it was not given.</p>

<h3 id="has"><code>has</code></h3>
<pre><code>fn has(p Parsed, name String) Bool</code></pre>
<p>True when the option or flag was given.</p>

</div>
