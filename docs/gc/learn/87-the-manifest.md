---
layout: default
dialect: gc
learn: true
title: "The manifest · Moxie/gc Mixer’s Guide"
---
# 79. The manifest

In the Spec: [Packages, modules, imports, exports, linking](../spec.html#s5), [Tooling, tests, and checks](../spec.html#s24)
{: .specref}

A folder that holds a package can contain a file called `Moxie.toml`, the manifest. It names the package, lists its files in the order they are compiled, and says how the program runs. Most small programs don't need one: a single file runs without it. This lesson covers what a manifest holds and when you want one.

## Naming the files of a package

A package with several files lists them in the order they compile, so that a file can use the names declared before it:

```toml
name = "shapes"
files = ["base.mxi", "area.mxi"]
```

[Packages of several files](27-packages.html) shows the same manifest in use.

## Choosing the entry file

A program that starts from a folder needs to know which file to run. The manifest's `entry` names it:

```toml
entry = "main.mxi"
```

With no file named, `moxie run` uses this entry, or else `main.mxi` in the current folder. [Top-level files, the entry file, and startup](85-top-level-files-and-the-entry-file.html) explains what the entry file does when it starts.

## Limits

The manifest of the entry package also sets the limits the runtime checks at startup. `[fibers]` sets how many copies of each fiber function may run at once and how much memory each fiber gets, and `[pools]` sets the resource pools. `[program]` sets the total memory budget:

```toml
entry = "main.mxi"

[fibers]
limit = 8
```

[Limits, pools, and the memory budget](53-limits-pools-memory.html) explains each of these.

## Permissions and databases

A program can say what it may touch, such as files, network connections, and the environment, and a manifest can grant those permissions instead of passing flags on the command line. [The system around your program](44-the-system-around-your-program.html) explains the permissions. A `[database]` section names the schema and driver for SQL, which [Databases with SQL](35-sql.html) describes.

## Without a manifest

A single file needs no manifest. `moxie run FILE` runs it with every permission and the default limits, and it can import other files that sit beside it.

---

[← …moxie: the rest of the moxie toolbox](66-the-rest-of-moxie.html) · [Contents](./) · [Side effects and referential transparency →](68-side-effects-and-referential-transparency.html)
