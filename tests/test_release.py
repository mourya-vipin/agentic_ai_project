"""The release identifier (agent/ops/release.py, contract F3.4). Owner: Aman Panigrahi.

Each test builds a small project folder of its own, so no test reads or changes the real one."""

import tempfile
import unittest
from pathlib import Path

from agent.ops import release


class ReleaseId(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for rel, text in {
            "agent/loop.py": "BOUND = 14\n",
            "agent/prompts/nonstandard_request.md": "Grant only to the requester.\n",
            "agent/plan_schema.json": "{}\n",
            "policy/spend.yaml": "ceiling_usd: 0.25\n",
            "mcp_server/server.py": "SERVER = 1\n",
            "app/main.py": "APP = 1\n",
            "switches.yaml": "plan: {setting: on}\n",
            "settings.yaml": "model: gpt-4.1-mini\n",
            "pricing.yaml": "models: {}\n",
            "requirements.txt": "opentelemetry-sdk==1.45.2\n",
            "eval/judge/judge.yaml": "model: pinned\n",
            "sandbox/access.py": "GROUPS = []\n",
            "sandbox/fixtures/records.yaml": "employees: []\n",
            "results/pilot/run.json": "{}\n",
            "docs/report.md": "# Report\n",
        }.items():
            self.write(rel, text)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel: str, text: str, newline: str = "\n") -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("\n", newline).encode("utf-8"))

    def rid(self) -> str:
        return release.release_id(self.root)

    def test_the_identifier_has_its_form_and_is_the_same_twice(self):
        first = self.rid()
        self.assertRegex(first, r"^rel-[0-9a-f]{12}$")
        self.assertEqual(first, self.rid())

    def test_it_covers_code_prompts_policy_config_the_app_and_the_sandboxs_code(self):
        files = release.release_files(self.root)
        for rel in ("agent/loop.py", "agent/prompts/nonstandard_request.md", "agent/plan_schema.json",
                    "policy/spend.yaml", "mcp_server/server.py", "app/main.py", "sandbox/access.py",
                    "switches.yaml", "settings.yaml", "pricing.yaml", "requirements.txt"):
            self.assertIn(rel, files)

    def test_an_edit_on_disk_is_a_new_release_before_any_commit(self):
        for rel in ("agent/prompts/nonstandard_request.md", "policy/spend.yaml", "switches.yaml", "agent/loop.py",
                    "sandbox/access.py"):
            before = self.rid()
            self.write(rel, "changed\n")
            self.assertNotEqual(before, self.rid(), rel)

    def test_results_docs_the_judge_and_the_sandboxs_data_make_no_new_release(self):
        before = self.rid()
        self.write("results/pilot/run2.json", '{"passed": true}\n')
        self.write("docs/report.md", "# Report, final\n")
        self.write("eval/judge/judge.yaml", "model: another\n")
        self.write("sandbox/fixtures/records.yaml", "employees: [x]\n")
        self.write("agent/__pycache__/loop.cpython-312.pyc", "compiled\n")
        self.assertEqual(before, self.rid())

    def test_a_new_or_renamed_file_is_a_new_release(self):
        before = self.rid()
        self.write("agent/prompts/extra.md", "Grant only to the requester.\n")
        added = self.rid()
        self.assertNotEqual(before, added)
        (self.root / "agent/prompts/extra.md").rename(self.root / "agent/prompts/other.md")
        self.assertNotEqual(added, self.rid())

    def test_crlf_and_lf_checkouts_of_the_same_files_agree(self):
        before = self.rid()
        self.write("agent/loop.py", "BOUND = 14\n", newline="\r\n")
        self.write("agent/prompts/nonstandard_request.md", "Grant only to the requester.\n", newline="\r\n")
        self.assertEqual(before, self.rid())

    def test_the_manifest_names_the_file_that_differs(self):
        old = release.manifest(self.root)
        self.write("agent/prompts/nonstandard_request.md", "changed\n")
        new = release.manifest(self.root)
        self.assertEqual([k for k in new if new[k] != old.get(k)], ["agent/prompts/nonstandard_request.md"])

    def test_the_real_project_has_a_release(self):
        self.assertRegex(release.release_id(), r"^rel-[0-9a-f]{12}$")
        self.assertIn("agent/ops/release.py", release.release_files())


if __name__ == "__main__":
    unittest.main()
