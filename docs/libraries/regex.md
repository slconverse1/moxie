---
layout: default
toc: true
terms: false
title: "Regular expressions"
---

# Regular expressions

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [Regular expressions](../learn/31-regex.html)*

<p>regex: regular expressions that run in time proportional to the text, with no backtracking.  `compile(source)` reads a pattern into a `Regex`, or an `Err` that says where it went wrong. The matcher is a Pike VM: it walks the text once, keeping every possible position in the pattern at the same time, so no pattern can take exponential time. That rules out back-references (`\1`) and look-around, which need backtracking, and the compiler says so.  Syntax: `abc` `.` `[a-z]` `[^a-z]` `\d \w \s \D \W \S` `\b \B` `^ $` `\A \z` `|` `( )` `(?: )` `(?&lt;name&gt; )` `(?&lt;name:Int&gt; )`, the repeats `* + ? {n} {n,} {n,m}` and their lazy forms `*? +? ?? {n,m}?`. `^` and `$` mean the start and end of the text. A group with a type (`Int`, `Float`, `Bool`, `String`) hands its text back already read, as a `Cap`.  In a `when`, write the regex as a string literal and the compiler reads it: `Matches(&quot;(?&lt;y:Int&gt;\\d{4})-(\\d\\d)&quot;, (y, m))` tests the whole text, `Finds(...)` the first match anywhere, and the names are typed from the groups (`y` is an `Int`, `m` a `String`; a group that may not take part, such as `(\\d+)?`, gives an `Option`). A mistake in the regex, or a wrong number of names, is a compile error. For a regex built at run time, pin it: `Matches(^re, List(CInt(y), CText(m)))` gets each capture as a `Cap`.</p>

<div class="lib">
<h3 id="Rng"><code>Rng</code></h3>
<pre><code>tuple Rng</code></pre>
<p>A range of characters from `lo` to `hi`, both included. A character class such as `[a-z_]` is a list of these.</p>

<h3 id="Group"><code>Group</code></h3>
<pre><code>tuple Group</code></pre>
<p>A capture group: its `name` (empty for an unnamed group) and its `kind`, the type a typed group reads (`String` for a plain one).</p>

<h3 id="Inst"><code>Inst</code></h3>
<pre><code>enum Inst</code></pre>
<p>One step of a compiled pattern, run by the matcher. `compile` makes these for you, so a program never builds one.</p>

<h3 id="Regex"><code>Regex</code></h3>
<pre><code>tuple Regex</code></pre>
<p>A compiled pattern, from `compile` or `must`. Give it to `find`, `full`, `is_match`, `find_all`, `replace_all`, `split`, or a `Matches` pattern.</p>

<h3 id="compile"><code>compile</code></h3>
<pre><code>fn compile(source String) Result[Regex, Error]</code></pre>
<p>Read a pattern. The `Err` says what is wrong and where.</p>
<pre><code>compile(&quot;a(b+)c&quot;).map((r) -&gt; len(r.groups))
Ok(1)</code></pre>

<h3 id="must"><code>must</code></h3>
<pre><code>fn must(source String) Regex</code></pre>
<p>A pattern known to be right: stops the program when it is not.</p>

<h3 id="Cap"><code>Cap</code></h3>
<pre><code>enum Cap deriving eq, show</code></pre>
<p>What one group captured. A group with a type (`(?&lt;n:Int&gt;\d+)`) arrives read; a plain group is `CText`; a group that did not take part in the match (the `b` in `a|(b)`) is `CNone`.</p>

<h3 id="Match"><code>Match</code></h3>
<pre><code>tuple Match deriving eq, show</code></pre>
<p>One match: `text` is what matched, `start` and `end` are its character positions, `groups` holds what each capture group took, and `names` gives the group names.</p>

<h3 id="find_from"><code>find_from</code></h3>
<pre><code>fn find_from(re Regex, s String, from Int) Option[Match]</code></pre>
<p>The first match that starts at or after character `from`.</p>

<h3 id="find"><code>find</code></h3>
<pre><code>fn find(re Regex, s String) Option[Match]</code></pre>
<p>The first match anywhere in the text.</p>
<pre><code>find(must(&quot;\\d+&quot;), &quot;ab 42 cd&quot;).map((m) -&gt; m.text)
Some(&quot;42&quot;)</code></pre>

<h3 id="full"><code>full</code></h3>
<pre><code>fn full(re Regex, s String) Option[Match]</code></pre>
<p>The match when the pattern covers the whole text, and `None` otherwise.</p>
<pre><code>full(must(&quot;\\d+&quot;), &quot;42&quot;).map((m) -&gt; m.text)
Some(&quot;42&quot;)</code></pre>

<h3 id="is_match"><code>is_match</code></h3>
<pre><code>fn is_match(re Regex, s String) Bool</code></pre>
<p>Does the pattern match anywhere in the text?</p>

<h3 id="find_all"><code>find_all</code></h3>
<pre><code>fn find_all(re Regex, s String) List[Match]</code></pre>
<p>Every match, left to right, with none overlapping. An empty match counts, and the search moves one character past it.</p>
<pre><code>find_all(must(&quot;\\d+&quot;), &quot;1 and 22 and 333&quot;).map((m) -&gt; m.text)
List(&quot;1&quot;, &quot;22&quot;, &quot;333&quot;)</code></pre>

<h3 id="replace_all"><code>replace_all</code></h3>
<pre><code>fn replace_all(re Regex, s String, f (Match) -&gt; String) String</code></pre>
<p>Replace every match with what `f` makes of it.</p>
<pre><code>replace_all(must(&quot;\\d+&quot;), &quot;a1b22&quot;, (m) -&gt; &quot;&lt;${m.text}&gt;&quot;)
&quot;a&lt;1&gt;b&lt;22&gt;&quot;</code></pre>

<h3 id="split"><code>split</code></h3>
<pre><code>fn split(re Regex, s String) List[String]</code></pre>
<p>The text between the matches.</p>
<pre><code>split(must(&quot;,\\s*&quot;), &quot;a, b,c&quot;)
List(&quot;a&quot;, &quot;b&quot;, &quot;c&quot;)</code></pre>

</div>
