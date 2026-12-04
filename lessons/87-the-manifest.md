# The manifest

A folder that holds a package can contain a file called `Moxie.toml`, the manifest. It names the package, lists its files in the order they are compiled, and says how the program runs. Most small programs don't need one: a single file runs without it. This lesson covers what a manifest holds and when you want one.

## Naming the files of a package

A package with several files lists them in the order they compile, so that a file can use the names declared before it:

```toml
name = "shapes"
files = ["base.mxi", "area.mxi"]
```

[Packages of several files]({{L:packages}}) shows the same manifest in use.

## Choosing the entry file

A program that starts from a folder needs to know which file to run. The manifest's `entry` names it:

```toml
entry = "main.mxi"
```

With no file named, `moxie run` uses this entry, or else `main.mxi` in the current folder. [Top-level files, the entry file, and startup]({{L:top-level-files-and-the-entry-file}}) explains what the entry file does when it starts.

## Limits

@nogc
The manifest of the entry package also sets the limits the runtime checks at startup. `[fibers]` sets how many copies of each fiber function may run at once and how much memory each fiber gets, and `[pools]` sets the resource pools. `[program]` sets the total memory budget:

```toml
entry = "main.mxi"

[fibers]
limit = 8
```

[Limits, pools, and the memory budget]({{L:limits-pools-memory}}) explains each of these.
@end

@gc
In moxie/gc the runtime manages memory, so the limits in this section don't apply: there are no pools, no memory budget, and no startup check of either. A fiber function can still cap how many copies run at once with `fiber[n]`, as [Limits, pools, and the memory budget]({{L:limits-pools-memory}}) describes.
@end

## Permissions and databases

A program can touch files and the network only when the manifest's `[permissions]` section grants it, for example `fs.read` and `net.connect`. [The system around your program]({{L:the-system-around-your-program}}) lists the permissions and what each one allows. A `[database]` section names the schema and driver for SQL, which [Databases with SQL]({{L:sql}}) describes.

## Without a manifest

A single file needs no manifest. `moxie run FILE` runs it with every permission and the default limits, and it can import other files that sit beside it.
