# Lesson sources

These files are the source of the Mixer's Guide. `tools/make_learn.py` builds them into `docs/learn/`, and `tests/run_learn.py` runs every example in the built pages in both modes (GC off and GC on).

Each lesson is one page. In a lesson:

- Shared text has no marker and appears in both modes.
- `@gc ... @end` is shown only with GC on, labelled "With GC on."
- `@nogc ... @end` is shown only with GC off, labelled "With GC off."

Lesson order and part titles come from `_toc.txt`. Links to other lessons and to the Spec are resolved from `_links.txt`, `_spec.txt`, and `_intro.md`.

To change the guide, edit the lesson here, then run:

    python3 tools/make_learn.py
    python3 tests/run_learn.py
