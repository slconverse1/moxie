#!/usr/bin/env python3
"""Check that GC-specific claims in docs/spec.md have a GC-on (or GC-off) note.

The spec is written for the dialect with no garbage collector. Sentences that
describe memory behaviour that only holds without a collector (pools, strings stack,
temps stack, fixed capacity, and similar) must say so, or have a matching
"If GC is on" sentence in the same bullet.

The check works bullet by bullet (a line starting with "- " or "  - ", plus its
continuation lines up to the next bullet or heading):

  - a bullet that uses a GC-specific term but has no GC wording is FLAGGED;
  - a bullet that has GC wording is fine.

It is a heuristic. A flagged bullet is a candidate for review, not an error,
and a clean run does not prove the spec is complete. Terms and exemptions are
listed below so they can be tuned.

Usage:
  python3 tools/check_gc_coverage.py            # report flagged bullets
  python3 tools/check_gc_coverage.py --strict   # exit 1 if anything is flagged
  python3 tools/check_gc_coverage.py --all      # also list bullets that pass
"""
import re
import sys
from pathlib import Path

SPEC = Path(__file__).resolve().parent.parent / "docs" / "spec.md"

# Words that only make sense in the no-GC dialect (or, for the GC-only terms,
# in the GC dialect). A bullet containing one of these needs GC wording.
GC_TERMS = [
    r"\bpools?\b", r"\bpool (tally|header|report)\b",
    r"\bstrings stack\b", r"\btemps stack\b", r"\bmemory spaces\b",
    r"\bfixed[- ]capacity\b", r"\bfixed[- ]size\b",
    r"\bheap\b", r"\bfiber stacks?\b", r"\bstack size\b",
    r"\bcollector\b", r"\bgarbage\b", r"\breference-counted\b",
    r"\bsize class(es)?\b", r"\bmemory budget\b", r"\bbudget\b",
    r"\bin[- ]place update", r"\btemps stack reset\b", r"\bresets? (rewinds|releases)\b",
    r"\bshares? (its |most of its )?structure\b", r"\bpreallocat",
]
GC_TERM_RE = re.compile("|".join(GC_TERMS))

# Wording that counts as a GC note in the same bullet.
GC_NOTE_RE = re.compile(
    r"\bIf GC is (on|off)\b|\bGC off only\b|\bGC on only\b|\(GC off\)|\(GC on\)"
    r"|\bmoxie/gc\b|\bGC-free\b|\bin the GC dialect\b|\bno garbage collector\b"
)

BULLET_RE = re.compile(r"^(\s*)- ")
HEADING_RE = re.compile(r"^#{1,6} ")
SECTION_RE = re.compile(r"^## (\d+)[a-z]?\. ")


def bullets(lines):
    """Yield (start_line, section, text) for each bullet, with continuation lines."""
    section = None
    current = None
    for i, line in enumerate(lines, start=1):
        m = SECTION_RE.match(line)
        if m:
            section = int(m.group(1))
        if HEADING_RE.match(line) or line.startswith("<!--") or line.startswith("*In the"):
            if current:
                yield current
                current = None
            continue
        if BULLET_RE.match(line):
            if current:
                yield current
            current = [i, section, line.rstrip()]
        elif current and line.strip() and not line.lstrip().startswith("```"):
            current[2] += " " + line.strip()
        elif current and not line.strip():
            yield current
            current = None
    if current:
        yield current


def main(argv):
    strict = "--strict" in argv
    show_all = "--all" in argv
    lines = SPEC.read_text(encoding="utf-8").splitlines()
    flagged = []
    passed = 0
    for start, section, text in bullets(lines):
        if section is None or section < 10 or section > 29:
            continue
        terms = sorted(set(m.group(0) for m in GC_TERM_RE.finditer(text)))
        if not terms:
            continue
        if GC_NOTE_RE.search(text):
            passed += 1
            if show_all:
                print(f"ok      L{start} s{section}: {', '.join(terms)}")
            continue
        flagged.append((start, section, terms, text))

    for start, section, terms, text in flagged:
        snippet = text.strip()
        if len(snippet) > 220:
            snippet = snippet[:220] + "..."
        print(f"FLAG    L{start} s{section}: {', '.join(terms)}")
        print(f"        {snippet}")

    print()
    print(f"{len(flagged)} bullet(s) flagged for GC review, {passed} with GC wording, "
          f"sections 10-29 of {SPEC.relative_to(SPEC.parent.parent)}")
    if strict and flagged:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
