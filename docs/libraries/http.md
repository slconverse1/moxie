---
layout: default
toc: true
terms: false
title: "Networking: the http package"
---

# Networking: the http package

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Learn it in the Mixer’s Guide: [Networking, deadlines, and parallel work](../learn/33-networking.html)*

<p>A small HTTP/1.1 client and server over moxie&#x27;s own sockets (`import http`). It is for plain, low-profile jobs: text bodies, `Content-Length` framing, and one request per connection (`Connection: close`). There is no TLS, no chunked encoding, no redirects, and no keep-alive. A client call needs the `net.connect` permission and a server needs `net.listen`; neither runs in the browser.</p>

<div class="lib">
<h3 id="Header"><code>Header</code></h3>
<pre><code>tuple Header</code></pre>
<p>One header line: `Content-Type: text/plain` is `Header(name: &quot;Content-Type&quot;, value: &quot;text/plain&quot;)`.</p>

<h3 id="Request"><code>Request</code></h3>
<pre><code>tuple Request</code></pre>
<p>A request as the server sees it, with the path including any query (`/search?q=moxie`).</p>

<h3 id="Response"><code>Response</code></h3>
<pre><code>tuple Response</code></pre>
<p>A response, as a handler returns it and as a client receives it.</p>

<h3 id="header_value"><code>header_value</code></h3>
<pre><code>fn header_value(headers List[Header], name String) Result[String, Error]</code></pre>
<p>The value of the first header called `name` (names compare without regard to case), or an `Err` (MISSING).</p>

<h3 id="reason"><code>reason</code></h3>
<pre><code>fn reason(status Int) String</code></pre>
<p>The text for a status code (`200` is `OK`).</p>

<h3 id="text"><code>text</code></h3>
<pre><code>fn text(status Int, body String) Response</code></pre>
<p>A response with a plain-text body.</p>

<h3 id="read_request"><code>read_request</code></h3>
<pre><code>fn read_request(c Io) Result[Request, Error]</code></pre>
<p>Reads one request from a connection.</p>

<h3 id="write_response"><code>write_response</code></h3>
<pre><code>fn write_response(c Io, r Response) Result[Unit, Error]</code></pre>
<p>Sends a response on a connection.</p>

<h3 id="serve_one"><code>serve_one</code></h3>
<pre><code>fn serve_one(l Listener, handler (Request) -&gt; Response) Result[Unit, Error]</code></pre>
<p>Waits for one connection, reads its request, calls `handler`, sends the response, and closes the connection. A request that cannot be read gets a 400 reply.</p>

<h3 id="serve_n"><code>serve_n</code></h3>
<pre><code>fn serve_n(l Listener, count Int, handler (Request) -&gt; Response) Unit</code></pre>
<p>Serves `count` connections, one after the other, and then returns. Useful in tests.</p>

<h3 id="serve"><code>serve</code></h3>
<pre><code>fn serve(l Listener, handler (Request) -&gt; Response) Unit</code></pre>
<p>Serves connections one after the other, forever.</p>

<h3 id="request"><code>request</code></h3>
<pre><code>fn request(host String, port Int, method String, path String, headers List[Header], body String) Result[Response, Error]</code></pre>
<p>Sends a request to `host:port` and returns the response. `body` may be empty, and `headers` are sent as given.</p>

<h3 id="get"><code>get</code></h3>
<pre><code>fn get(host String, port Int, path String) Result[Response, Error]</code></pre>
<p>A GET request.</p>

<h3 id="post"><code>post</code></h3>
<pre><code>fn post(host String, port Int, path String, body String) Result[Response, Error]</code></pre>
<p>A POST request with a text body.</p>

</div>
