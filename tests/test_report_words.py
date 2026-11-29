"""The report's word count (scripts/report_words.py). Owner: Aman Panigrahi.

Each test counts a small report of its own; one reads the real docs/report.md for its headings and owners."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts import report_words

SAMPLE = """# Title words are a heading

<!-- a guide for the team, not counted -->

## The launch call

Owner: Someone

<!-- words: 150 -->

Go, with two risks.

## 1. Problem

Owner: Someone Else

<!-- words: 1,000
a long list of what the brief asks, in a comment
-->

One two three four five.

| a table | is not counted |
|---|---|
| at | all |

```
code is not counted either
```

### A sub-heading is not counted

Owner: A Third

Six seven - eight.

## 2. No owner here

Nine ten.

## Appendix A: the grid

Appendix words are not counted, however many there are.

## AI assistance

Owner: Someone

Nor is anything after the first appendix.
"""


class ReportWords(unittest.TestCase):
    def test_prose_counts_and_tables_comments_code_and_headings_do_not(self):
        # "One two three" (the bar is no word), the table row, the comment and the heading left out, "four five"
        self.assertEqual(report_words.count_words("One two | three\n| a | b |\n<!-- x y -->\n# head\n- four — five"), 5)

    def test_each_section_has_its_words_and_its_target(self):
        found = {s.heading: s for s in report_words.sections(SAMPLE)}
        self.assertEqual((found["The launch call"].words, found["The launch call"].target), (6, 150))
        # "Owner: Someone Else" (3), five words, "Owner: A Third" (3), "Six seven eight" (3); the dash is no word
        self.assertEqual((found["1. Problem"].words, found["1. Problem"].target), (14, 1000))
        self.assertIsNone(found["2. No owner here"].target)

    def test_the_total_leaves_out_every_appendix_and_what_follows(self):
        _, total, _ = report_words.report(SAMPLE)
        self.assertEqual(total, 6 + 14 + 2)

    def test_a_section_with_no_owner_line_is_named(self):
        _, _, no_owner = report_words.report(SAMPLE)
        self.assertEqual(no_owner, ["2. No owner here"])

    def test_final_fails_on_a_short_report_or_a_missing_owner_and_passes_a_whole_one(self):
        with tempfile.TemporaryDirectory() as folder:
            short = Path(folder, "short.md")
            short.write_text(SAMPLE, encoding="utf-8")
            whole = Path(folder, "whole.md")
            whole.write_text("## 1. Problem\n\nOwner: Someone\n\n" + "word " * 4500 + "\n\n## Appendix A\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(report_words.main([str(short)]), 0)
                self.assertEqual(report_words.main([str(short), "--final"]), 1)
                self.assertEqual(report_words.main([str(whole), "--final"]), 0)
            self.assertIn("No Owner line: 2. No owner here", out.getvalue())

    def test_the_real_report_names_an_owner_under_every_heading_and_its_targets_add_up(self):
        found, _, no_owner = report_words.report(report_words.REPORT.read_text(encoding="utf-8"))
        self.assertEqual(no_owner, [])
        # contract F8: 150 + 500 + 900 + 500 + 700 + 1,100 + 1,000 + 750
        self.assertEqual(sum(s.target or 0 for s in found if not s.appendix), 5600)


if __name__ == "__main__":
    unittest.main()
