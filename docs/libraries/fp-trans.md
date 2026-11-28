---
layout: default
toc: true
terms: false
title: "fp.trans: monad transformers"
---

# fp.trans: monad transformers

Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.

*Available in moxie/gc (the GC-free dialect does not ship this package).*

*Learn it in the Mixer’s Guide: [Transformers and the mtl classes](../learn/63-transformers.html)*

<p>Monad transformers and the mtl-style classes that let code say what it needs.  Write a program once as `fn prog[M[_]: Monad + MonadState[Int] + MonadError[String]]() M[Int]`, using `M.get()`, `M.put(n)`, `M.throw_error(e)` and `flat_map`, then choose the stack when you call it: `prog[StateT[ExceptT[Identity, String, _], Int, _]]()`. Return-type polymorphism needs the type written out, so write the stack at the call and `M.` inside.</p>

<div class="lib">
<h3 id="Identity"><code>Identity</code></h3>
<pre><code>tuple Identity[A]</code></pre>
<p>The monad that does nothing: the bottom of a stack.</p>

<h3 id="run_identity"><code>run_identity</code></h3>
<pre><code>fn run_identity[A](m Identity[A]) A</code></pre>
<p>The value inside an `Identity`.</p>

<h3 id="MonadState"><code>MonadState</code></h3>
<pre><code>interface MonadState[M[_], S]</code></pre>
<p>A monad with a state `S`.</p>

<h3 id="MonadReader"><code>MonadReader</code></h3>
<pre><code>interface MonadReader[M[_], R]</code></pre>
<p>A monad with a read-only environment `R`.</p>

<h3 id="MonadWriter"><code>MonadWriter</code></h3>
<pre><code>interface MonadWriter[M[_], W]</code></pre>
<p>A monad with an append-only log of `W` entries.</p>

<h3 id="MonadError"><code>MonadError</code></h3>
<pre><code>interface MonadError[M[_], E]</code></pre>
<p>A monad that can fail with an error `E` and recover.</p>

<h3 id="StateT"><code>StateT</code></h3>
<pre><code>tuple StateT[M[_], S, A]</code></pre>
<p>State `S` threaded through computations in the monad `M`.</p>

<h3 id="lift_state_t"><code>lift_state_t</code></h3>
<pre><code>fn lift_state_t[M[_] Monad, S, A](m M[A]) StateT[M, S, A]</code></pre>
<p>Run an action of the inner monad `m` inside a `StateT`.</p>

<h3 id="run_state_t"><code>run_state_t</code></h3>
<pre><code>fn run_state_t[M[_] Monad, S, A](m StateT[M, S, A], s S) M[(A, S)]</code></pre>
<p>Run with a starting state: the inner monad&#x27;s `(result, final state)`.</p>

<h3 id="eval_state_t"><code>eval_state_t</code></h3>
<pre><code>fn eval_state_t[M[_] Monad, S, A](m StateT[M, S, A], s S) M[A]</code></pre>
<p>Run and keep only the result.</p>

<h3 id="exec_state_t"><code>exec_state_t</code></h3>
<pre><code>fn exec_state_t[M[_] Monad, S, A](m StateT[M, S, A], s S) M[S]</code></pre>
<p>Run and keep only the final state.</p>

<h3 id="ReaderT"><code>ReaderT</code></h3>
<pre><code>tuple ReaderT[M[_], R, A]</code></pre>
<p>An environment `R` read by computations in the monad `M`.</p>

<h3 id="lift_reader_t"><code>lift_reader_t</code></h3>
<pre><code>fn lift_reader_t[M[_] Monad, R, A](m M[A]) ReaderT[M, R, A]</code></pre>
<p>Run an action of the inner monad `m` inside a `ReaderT`.</p>

<h3 id="run_reader_t"><code>run_reader_t</code></h3>
<pre><code>fn run_reader_t[M[_] Monad, R, A](m ReaderT[M, R, A], r R) M[A]</code></pre>
<p>Run in an environment.</p>

<h3 id="WriterT"><code>WriterT</code></h3>
<pre><code>tuple WriterT[M[_], W, A]</code></pre>
<p>A log of `W` entries kept alongside computations in the monad `M`.</p>

<h3 id="lift_writer_t"><code>lift_writer_t</code></h3>
<pre><code>fn lift_writer_t[M[_] Monad, W, A](m M[A]) WriterT[M, W, A]</code></pre>
<p>Run an action of the inner monad `m` inside a `WriterT`.</p>

<h3 id="run_writer_t"><code>run_writer_t</code></h3>
<pre><code>fn run_writer_t[M[_] Monad, W, A](m WriterT[M, W, A]) M[(A, List[W])]</code></pre>
<p>Run: the inner monad&#x27;s `(result, log)`.</p>

<h3 id="ExceptT"><code>ExceptT</code></h3>
<pre><code>tuple ExceptT[M[_], E, A]</code></pre>
<p>Computations in the monad `M` that can fail with an `E`. A failure with no detail is `ExceptT[M, Unit, _]`.</p>

<h3 id="lift_except_t"><code>lift_except_t</code></h3>
<pre><code>fn lift_except_t[M[_] Monad, E, A](m M[A]) ExceptT[M, E, A]</code></pre>
<p>Run an action of the inner monad `m` inside an `ExceptT`.</p>

<h3 id="run_except_t"><code>run_except_t</code></h3>
<pre><code>fn run_except_t[M[_] Monad, E, A](m ExceptT[M, E, A]) M[Result[A, E]]</code></pre>
<p>Run: the inner monad&#x27;s `Result`.</p>

<h3 id="ContT"><code>ContT</code></h3>
<pre><code>tuple ContT[M[_], R, A]</code></pre>
<p>A computation in the monad `M` that hands its result to a continuation producing an `R`.</p>

<h3 id="MonadCont"><code>MonadCont</code></h3>
<pre><code>interface MonadCont[M[_]]</code></pre>
<p>A monad with `call_cc`: `f` receives an escape that abandons the rest of `f`.</p>

<h3 id="lift_cont_t"><code>lift_cont_t</code></h3>
<pre><code>fn lift_cont_t[M[_] Monad, R, A](m M[A]) ContT[M, R, A]</code></pre>
<p>Run an action of the inner monad `m` inside a `ContT`.</p>

<h3 id="run_cont_t"><code>run_cont_t</code></h3>
<pre><code>fn run_cont_t[M[_] Monad, R, A](m ContT[M, R, A], k (A) -&gt; M[R]) M[R]</code></pre>
<p>Run with a final continuation.</p>

<h3 id="MonadTrans"><code>MonadTrans</code></h3>
<pre><code>interface MonadTrans[T[_[_], _]]</code></pre>
<p>A transformer `T`: a constructor that takes a monad and gives a monad, with `lift` to bring an inner action in. `T[_[_], _]` is a constructor of constructors, written as a type lambda: `[M[_], A] -&gt; StateT[M, Int, A]`.</p>

<h3 id="lift"><code>lift</code></h3>
<pre><code>fn lift[T[_[_], _] MonadTrans, M[_] Monad, A](m M[A]) T[M, A]</code></pre>
<p>Lift an action of `M` through the transformer `T`: `lift[[M[_], A] -&gt; StateT[M, Int, A], _, _](Ok(1))`.</p>

</div>
