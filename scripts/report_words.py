"""The report's word count, per section, against our targets (contract F8). Owner: Aman Panigrahi.

The brief counts 4,000 to 6,000 words in docs/report.md, "not counting tables and appendices". This script counts the
words of each section before the first appendix, and leaves out table rows, headings, code blocks and HTML comments.
A section's target is the "<!-- words: N" line under its heading. It also lists every top heading with no "Owner:"
line, since every heading in the report names its owner.

    python scripts/report_words.py              # print the table; exit 0
    python scripts/report_words.py --final      # exit 1 if the total is outside 4,000 to 6,000, or a part has no owner
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

LOW, HIGH = 4000, 6000
REPORT = Path(__file__).resolve().parent.parent / "docs" / "report.md"

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_FENCE = re.compile(r"^```.*?^```[^\n]*$", re.S | re.M)
_TARGET = re.compile(r"<!--\s*words:\s*([\d,]+)")
_WORD = re.compile(r"[A-Za-z0-9]")
_FRONT = "(before the first section)"


@dataclass
class Section:
    heading: str
    words: int
    target: int | None
    owner: bool
    appendix: bool


def count_words(text: str) -> int:
    """Words in prose: no comments, code blocks, table rows or headings; a word holds a letter or a digit."""
    text = _FENCE.sub("", _COMMENT.sub("", text))
    words = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") or stripped.startswith("#"):
            continue
        words += sum(1 for token in stripped.split() if _WORD.search(token))
    return words


def sections(text: str) -> list[Section]:
    """The report split at its top headings ("## "); the text before the first one is its own part."""
    parts, heading, lines = [], _FRONT, []
    for line in text.splitlines():
        if line.startswith("## "):
            parts.append((heading, "\n".join(lines)))
            heading, lines = line[3:].strip(), []
        else:
            lines.append(line)
    parts.append((heading, "\n".join(lines)))
    result, in_appendix = [], False
    for heading, body in parts:
        in_appendix = in_appendix or heading.lower().startswith("appendix")
        target = _TARGET.search(body)
        result.append(Section(
            heading=heading,
            words=count_words(body),
            target=int(target.group(1).replace(",", "")) if target else None,
            owner=bool(re.search(r"^Owner:", body, re.M)) or heading == _FRONT or heading.lower().startswith("appendix a"),
            appendix=in_appendix,
        ))
    return result


def report(text: str) -> tuple[list[Section], int, list[str]]:
    """The sections, the counted total (the sections before the first appendix) and the headings with no owner."""
    found = sections(text)
    total = sum(s.words for s in found if not s.appendix)
    return found, total, [s.heading for s in found if not s.owner]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default=str(REPORT))
    parser.add_argument("--final", action="store_true", help="fail on a total outside 4,000 to 6,000, or a part with no owner")
    args = parser.parse_args(argv)
    found, total, no_owner = report(Path(args.path).read_text(encoding="utf-8"))

    width = max(len(s.heading) for s in found)
    print(f"{'Section':<{width}}  {'words':>6}  {'target':>6}")
    for s in found:
        if s.appendix or (s.heading == _FRONT and not s.words):
            continue
        target = f"{s.target:,}" if s.target else "-"
        over = "  over" if s.target and s.words > s.target else ""
        print(f"{s.heading:<{width}}  {s.words:>6,}  {target:>6}{over}")
    targets = sum(s.target or 0 for s in found if not s.appendix)
    print(f"{'Total, not counting tables and appendices':<{width}}  {total:>6,}  {targets:>6,}")
    print(f"The brief: {LOW:,} to {HIGH:,} words.")
    for heading in no_owner:
        print(f"No Owner line: {heading}")

    if args.final and (not LOW <= total <= HIGH or no_owner):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
