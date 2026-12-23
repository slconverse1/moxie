---
layout: default
learn: true
title: "Dependencies · Moxie Mixer’s Guide"
---
# 83. Dependencies

In the Spec: [Packages, modules, imports, exports, linking](../spec.html#s5)
{: .specref}

A project can use code from other projects, each kept in its own git repository. You name them in the manifest, fetch them once, and the program then runs from local copies. This lesson shows how, and what happens when a copy is out of date.

## Declaring a dependency

Each dependency goes in the `[dependencies]` table of `Moxie.toml`. The name is the one the program imports, and `git` and `rev` say where it is and which version to use:

```toml
[dependencies]
mathx = { git = "https://github.com/example/mathx", rev = "v1.2.0" }
```

`rev` can be a commit, a tag or a branch. Whatever it names is pinned to a commit when you fetch, and the program uses that commit from then on. Names start with a lowercase letter and use only lowercase letters, digits and `_`.

## Fetching

The `moxie fetch` command does the only network work. Run it in the folder of the project's `Moxie.toml`:

```
moxie fetch
fetched mathx at 3f9a2c41d0b7
wrote Moxie.lock
```

It clones each dependency into `.moxie/deps/`, along with the dependencies that dependency declares in its own manifest, and writes `Moxie.lock`. The lock file records the commit each dependency resolved to and a hash of its files. Commit `Moxie.lock` with your project, so everyone gets the same versions. The `.moxie` folder is a cache that `moxie fetch` can rebuild, so leave it out of version control. Git must be installed for this command.

## Using a dependency

After fetching, you import a dependency the same way as your own files:

```moxie-nocheck
import mathx
println(mathx.twice(21))
```

A dependency can also have packages inside it. `import mathx.extra` takes the package `extra` from the `mathx` folder, and the program refers to it as `extra`:

```moxie-nocheck
import mathx.extra
println(extra.thrice(5))
```

[Packages of several files](27-packages.html) explains how a package is laid out, and the manifest lesson lists the files a package names.

## When a copy is out of date

`moxie run`, `moxie check` and `moxie test` never use the network. They read the copies that `moxie fetch` made, and they stop before the program starts when something does not match:

- No `Moxie.lock` exists, so nothing has been fetched.
- A copy in `.moxie/deps/` is missing, or its files have changed since it was fetched.
- `Moxie.toml` names a different commit or source from the one in `Moxie.lock`.

Each message ends with "run `moxie fetch`", which brings the copies and the lock into step. Running `moxie fetch` again keeps a copy that still matches, so it is quick.

## Dependencies of dependencies

A dependency can declare its own `[dependencies]`. `moxie fetch` follows them all the way down and records every one in the lock file, and your program can import any of them. A name means one source in the whole project, so if two dependencies need the same name from different places, `moxie fetch` stops and says which two.

## Where a name is found

When your program imports a name, the search goes in this order:

1. Your own files, beside the program.
2. The dependencies of the project.
3. The packages that ship with Moxie, such as `stats` and `algo`.

Because of that last step, a dependency cannot use the name of a shipped package. `moxie fetch` refuses it and asks you to rename the dependency in `[dependencies]`.

---

[← The manifest](87-the-manifest.html) · [Contents](./) · [Side effects and referential transparency →](68-side-effects-and-referential-transparency.html)
