---
layout: default
toc: true
terms: false
title: "Logging"
---

# Logging

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [The system around your program](../learn/44-the-system-around-your-program.html)*

<p>logging: levelled messages to standard error, as `import logging`.  A `Logger` has a name and a threshold; a message below the threshold is dropped.  Each line reads `LEVEL name: message key=value ...`, so a program can tell its own output from a library&#x27;s by the name. Lines carry no timestamp, which keeps the output the same from run to run; write `now()` into a field when you want one.</p>

<div class="lib">
<h3 id="Level"><code>Level</code></h3>
<pre><code>enum Level</code></pre>
<p>How serious a message is. Ordered from least to most serious.</p>

<h3 id="Logger"><code>Logger</code></h3>
<pre><code>tuple Logger</code></pre>
<p>A named logger that drops messages below its threshold.</p>

<h3 id="logger"><code>logger</code></h3>
<pre><code>fn logger(name String, threshold Level) Logger</code></pre>
<p>A logger with this name that writes messages at `threshold` and above.</p>

<h3 id="enabled"><code>enabled</code></h3>
<pre><code>fn enabled(lg Logger, level Level) Bool</code></pre>
<p>True when a message of this level would be written.</p>

<h3 id="emit"><code>emit</code></h3>
<pre><code>fn emit(lg Logger, level Level, msg String, fields List[(String, String)])</code></pre>
<p>Writes one message with its fields, when the level is at or above the threshold. Fields are (name, value) pairs, written in order.</p>

<h3 id="debug"><code>debug</code></h3>
<pre><code>fn debug(lg Logger, msg String)</code></pre>
<p>Writes a `Debug` message.</p>

<h3 id="info"><code>info</code></h3>
<pre><code>fn info(lg Logger, msg String)</code></pre>
<p>Writes an `Info` message.</p>

<h3 id="warn"><code>warn</code></h3>
<pre><code>fn warn(lg Logger, msg String)</code></pre>
<p>Writes a `Warn` message.</p>

<h3 id="severe"><code>severe</code></h3>
<pre><code>fn severe(lg Logger, msg String)</code></pre>
<p>Writes a `Severe` message.</p>

</div>
