---
layout: default
learn: true
title: "Transformers and the mtl classes · Moxie Mixer’s Guide"
---
# 56. Transformers and the mtl classes

In the Spec: [Functional programming support](../spec.html#s23)
{: .specref}

[Monad transformers](../fp.html#monad-transformer) need [closures](../fp.html#closure) of one type per signature, so they ship only with moxie/gc. In GC-free moxie, handle several effects at once with the tools in earlier lessons: `Result` and `?` for failure, a tuple threaded through a `reduce` for state, and a `mutable` block (see [In-place algorithms: `mutable` blocks](56-mutable-blocks.html)) for the places where in-place updates are the clearest code.

The reference page for this library, with every function and its description, is [fp.trans](../libraries/fp-trans.html).

---

[← Reader, writer, and continuations](62-reader-writer-continuations.html) · [Contents](./) · [Receiver blocks, interface composition, and mocks →](45-receiver-blocks-and-mocks.html)
