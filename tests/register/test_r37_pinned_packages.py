"""Register test for row 37, "package turns hostile". Owner: Vipin Mourya.

The mitigation is `requirements.txt`'s pins: every package we install is named at one exact version, from the
default index, so a new release of a package (a hostile one among them) is never installed by `make setup`
until someone changes its line. The residual stays as the register says: no hash pinning, and the packages' own
dependencies are not audited, so this test checks only the lines we write.
"""

import re
import unittest
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parents[2] / "requirements.txt"
PINNED = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?==[0-9][A-Za-z0-9.+!-]*(\s*;\s*.+)?$")


def requirement_lines() -> list[str]:
    return [line.split(" #")[0].strip() for line in REQUIREMENTS.read_text().splitlines()
            if line.strip() and not line.strip().startswith("#")]


class R37PinnedPackagesTest(unittest.TestCase):
    def test_every_package_is_pinned_to_one_exact_version(self):
        lines = requirement_lines()
        self.assertTrue(lines)
        for line in lines:
            with self.subTest(line=line):
                self.assertRegex(line, PINNED)                   # name==version, an environment marker at most

    def test_no_line_installs_from_outside_the_default_index(self):
        for line in requirement_lines():
            with self.subTest(line=line):
                self.assertFalse(line.startswith("-"), "no -e, -r, --index-url or --extra-index-url")
                self.assertNotRegex(line, r"(://|@|\.whl|\.tar\.gz|^\.|^/)", "no URL, VCS, file or path")


if __name__ == "__main__":
    unittest.main()
