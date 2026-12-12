---
layout: default
toc: true
terms: true
dialect: gc
title: "receive · moxie/gc function"
---

# `receive`

<p class="specref"><a href="../reference.html#fn-receive">The alphabetical list</a> · <a href="../../spec.html#s21c">Files and sockets</a></p>

## Signature {#signature}

```
fn receive(u Udp) Result[Packet, Error]
```

## Description {#description}

Waits for one UDP packet.

**Parameters**

- `u`: a `Udp`.

**Returns** `Ok(Packet)`, with the data and where it came from, or `Err`.

## Effects {#effects}

**Effect:** parks

## Examples {#examples}

```
> receive(u)
Ok(Packet(...))
```

