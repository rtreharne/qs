#!/usr/bin/env python3
"""Copy the book sources into a new folder as the Bengaluru edition.

Both editions share the same .Rmd files. Mark differences like this:

    <!-- liverpool-only -->
    Text that only Liverpool students see.
    <!-- /liverpool-only -->

    <!-- bengaluru-only
    Text that only Bengaluru students see.
    /bengaluru-only -->

A single line ending in <!-- liverpool-line --> is also Liverpool only.

Usage: make_bengaluru.py DESTINATION
"""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Words that must never reach the Bengaluru text.
BANNED = re.compile(r"bioboost|knowledge check|drop.?in session|\bteams\b|portfolio|canvas\.liverpool", re.I)


def convert(text, name):
    state = None
    out = []
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        marker = line.strip()
        opening = {"<!-- liverpool-only -->": "liverpool", "<!-- bengaluru-only": "bengaluru"}.get(marker)
        closing = {"<!-- /liverpool-only -->": "liverpool", "/bengaluru-only -->": "bengaluru"}.get(marker)
        if opening:
            if state:
                sys.exit(f"{name}:{number}: marker opened inside another block")
            state = opening
        elif closing:
            if state != closing:
                sys.exit(f"{name}:{number}: unexpected closing marker")
            state = None
        elif state != "liverpool" and "<!-- liverpool-line -->" not in line:
            out.append(line)
    if state:
        sys.exit(f"{name}: unclosed {state}-only block")
    # This class also styles a general warning box, so rename rather than remove it.
    return "".join(out).replace("bioboost-warning", "warning-box")


def main():
    destination = Path(sys.argv[1])
    shutil.copytree(ROOT, destination, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
        ".git", ".Rproj.user", "_book", "docs", "_bookdown_files", "_main_files"))
    problems = []
    for path in [*destination.glob("*.Rmd"), destination / "styles.css"]:
        text = convert(path.read_text(encoding="utf-8"), path.name)
        path.write_text(text, encoding="utf-8")
        problems += [f"{path.name}: {line.strip()[:120]}" for line in text.splitlines() if BANNED.search(line)]
    if problems:
        sys.exit("Liverpool-only wording left in the Bengaluru edition:\n" + "\n".join(problems))


if __name__ == "__main__":
    main()
