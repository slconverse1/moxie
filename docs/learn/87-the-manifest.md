---
layout: default
learn: true
title: "The manifest · Moxie Mixer’s Guide"
---
# 82. The manifest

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

## The mode

A project runs in one mode for all of its files. `mode = "gc-off"` runs GC-off, and `mode = "gc-on"` runs GC-on. A file never picks its own mode, and `--gc` may only agree with the manifest; if they disagree, the run stops with an error. A file with no manifest runs GC-on.

```toml
mode = "gc-on"
```

## Limits

**With GC off.**

The manifest of the entry package also sets the limits the runtime checks at startup. `[fibers]` sets how many copies of each fiber function may run at once and how much memory each fiber gets, and `[pools]` sets the resource pools. `[program]` sets the total memory budget:

```toml
entry = "main.mxi"

[fibers]
limit = 8
```

[Limits, pools, and the memory budget](53-limits-pools-memory.html) explains each of these.


**With GC on.**

With GC on, the runtime manages memory, so the limits in this section don't apply: there are no pools, no memory budget, and no startup check of either. A fiber function can still cap how many copies run at once with `fiber[n]`, as [Limits, pools, and the memory budget](53-limits-pools-memory.html) describes.


## Permissions and databases

A program can touch files and the network only when the manifest's `[permissions]` section grants it, for example `fs.read` and `net.connect`. [The system around your program](44-the-system-around-your-program.html) lists the permissions and what each one allows. A `[database]` section names the schema and driver for SQLite, which [Databases with SQLite](35-sql.html) describes.

## Dependencies

The manifest can also name other projects that this one uses, in a `[dependencies]` table. [Dependencies](89-dependencies.html) explains how to declare them, fetch them, and keep them up to date.

## Without a manifest

A single file needs no manifest. `moxie run FILE` runs it GC-on with every permission, and it can import other files that sit beside it. To run a project GC-off, give its folder a manifest with `mode = "gc-off"`.

---

[← …moxie: the rest of the moxie toolbox](66-the-rest-of-moxie.html) · [Contents](./) · [Dependencies →](89-dependencies.html)
