"""Finding a package's files (Spec section 4).

`import a.b` looks, from the importing program's folder, for
  1. a/b.mxi                         one file
  2. a/b/Moxie.toml with `files`     several files, compiled in that order
  3. a/b/b.mxi                       one file in a folder
and then in the packages that ship with the interpreter (stdpkg.py).  A program's own files win.
"""
import os


class PackageError(Exception):
    pass


DEP_ROOTS = {}          # name -> folder of each dependency of the entry project (set by set_dep_roots, see deps.py)


def set_dep_roots(roots):
    DEP_ROOTS.clear()
    DEP_ROOTS.update(roots)


def dep_files(name, root, rest):
    """The files of a dependency: `import name` is the files listed in its Moxie.toml (or name.mxi); `import name.x`
    is a package inside its folder."""
    if rest:
        return package_files(root, rest, nested=True)
    man = os.path.join(root, "Moxie.toml")
    files = None
    if os.path.isfile(man):
        import tomllib
        try:
            with open(man, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise PackageError(f"{man}: {e}")
        files = data.get("files")
        if files is not None and (not isinstance(files, list) or not files or not all(isinstance(x, str) for x in files)):
            raise PackageError(f"{man}: files must be a list of file names")
    if files is not None:
        paths = [os.path.join(root, x) for x in files]
    else:
        paths = [os.path.join(root, name + ".mxi")]
    for p in paths:
        if not os.path.isfile(p):
            raise PackageError(f"dependency {name!r} has no file {os.path.basename(p)!r}: list its files in its Moxie.toml, or give it a {name}.mxi")
    return paths, root


def package_files(search_dir, parts, nested=False):
    """([paths in compile order], folder or None) for the package, or None when there is none.
    A program's own files come first, then the dependencies, then the packages that ship with Moxie.
    nested: a package inside a dependency, which sees neither the other dependencies nor the shipped packages."""
    base = search_dir or "."
    d = os.path.join(base, *parts)
    one = d + ".mxi"
    if os.path.isfile(one):
        return [one], None
    man = os.path.join(d, "Moxie.toml")
    if os.path.isfile(man):
        import tomllib
        try:
            with open(man, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise PackageError(f"{man}: {e}")
        files = data.get("files")
        if files is not None:
            if not isinstance(files, list) or not files or not all(isinstance(x, str) for x in files):
                raise PackageError(f"{man}: files must be a list of file names")
            paths = [os.path.join(d, x) for x in files]
            for p in paths:
                if not os.path.isfile(p):
                    raise PackageError(f"{man}: the file {os.path.basename(p)!r} is listed in files but does not exist")
            return paths, d
    folder_one = os.path.join(d, parts[-1] + ".mxi")
    if os.path.isfile(folder_one):
        return [folder_one], d
    if nested:
        return None
    if parts and parts[0] in DEP_ROOTS:
        return dep_files(parts[0], DEP_ROOTS[parts[0]], parts[1:])
    from .stdpkg import find_std
    s = find_std(parts)
    return ([s], None) if s else None


def parse_package(paths):
    """(source text, one program) for a package's files, joined in order."""
    from .parser import parse_program
    from .ast import Block
    from .parser import StmtList
    srcs, stmts, fwd = [], StmtList(), []
    for p in paths:
        src = open(p, encoding="utf-8").read()
        srcs.append(src)
        with unit_preset(paths):
            one = parse_program(src, p).stmts
        for f in getattr(one, "fwd", ()):
            fwd.append(f[:4] + (f[4] + len(stmts),))          # a `forward` signature's position moves by the files before it
        stmts.extend(one)
    from .withs import expand_withs
    expand_withs(stmts, paths[0] if paths else "<package>")            # a `with` that names an enum of another file of the package
    stmts.fwd = tuple(fwd)
    stmts.multi = len(paths) > 1                      # lines of different files are not comparable
    return "\n".join(srcs), Block(stmts, line=1)


import contextlib
import re as _re
_UNIT_LINE = _re.compile(r"^[ \t]*(?:(?:export|internal)[ \t]+)?unit[ \t]+([A-Za-z_][A-Za-z_0-9]*)(?:[ \t]*=[ \t]*(.+?))?[ \t]*$", _re.M)


def package_unit_scales(paths):
    """{unit: factor} for every `unit` declared in the files of one package, in order, so that each file knows the units of the others
    (a quick scan of the text; the real declarations are parsed with the file)."""
    from . import units as units_mod
    out = {}
    for path in paths:
        try:
            src = open(path, encoding="utf-8").read()
        except OSError:
            continue
        for m in _UNIT_LINE.finditer(src):
            try:
                out[m.group(1)] = units_mod.decl_scale(m.group(2), out)
            except Exception:
                pass
    return out


@contextlib.contextmanager
def unit_preset(paths):
    """While the files of a package are parsed, they all see the package's units."""
    from . import pbase
    saved = pbase.PRESET_UNITS[0]
    pbase.PRESET_UNITS[0] = package_unit_scales(paths) if len(paths) > 1 else None
    try:
        yield
    finally:
        pbase.PRESET_UNITS[0] = saved
