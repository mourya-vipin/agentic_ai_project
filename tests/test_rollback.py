"""Rollback to the previous release (agent/ops/rollback.py), on a small project folder the test writes, so the
real one is never touched. Owner: Aman Panigrahi. No model, no tokens.

    keep        a snapshot keeps the release's files and manifest once, under state_dir()/releases/
    previous    the release kept before the current one
    diff        a change to prompts alone is our own files only; a code change is not; with one release
                kept, a diff says there is nothing to compare with
    rollback    the earlier files come back, the newer release's added files go, the release on disk is the
                earlier one again, the current one is kept first (to roll forward), and the rollback is logged;
                a dry run changes nothing
    share       a session's side of a share is stable, and a share takes about its fraction
"""

import io
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from agent.ops import release, rollback
from tests.support import ScratchTest


class Rollback(ScratchTest):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "project"
        self.write("agent/prompts/operator_review.md", "You answer the operator.\n")
        self.write("agent/loop.py", "STEPS = 10\n")
        self.write("switches.yaml", "plan: {setting: on}\n")

    def write(self, rel, text):
        path = Path(self.root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_a_snapshot_keeps_the_release_once(self):
        rid = rollback.snapshot(self.root, who="test")
        again = rollback.snapshot(self.root, who="later")
        self.assertEqual(rid, again)
        (kept,) = rollback.kept()
        self.assertEqual((kept["release_id"], kept["by"], kept["files"]), (rid, "test", 3))
        self.assertTrue((rollback.releases_dir() / rid / "files" / "agent/loop.py").exists())

    def test_previous_is_the_one_kept_before_the_current(self):
        old = rollback.snapshot(self.root)
        self.write("agent/prompts/operator_review.md", "You answer the operator, in one line.\n")
        new = rollback.snapshot(self.root)
        self.assertNotEqual(old, new)
        self.assertEqual(rollback.previous(new, self.root), old)

    def test_a_prompt_change_is_our_own_files_only_and_a_code_change_is_not(self):
        old = rollback.snapshot(self.root)
        self.write("agent/prompts/operator_review.md", "Changed.\n")
        prompts = rollback.snapshot(self.root)
        self.assertEqual((rollback.diff(old, prompts)["changed"], rollback.diff(old, prompts)["own_only"]),
                         (["agent/prompts/operator_review.md"], True))
        self.write("agent/loop.py", "STEPS = 99\n")
        code = rollback.snapshot(self.root)
        self.assertFalse(rollback.diff(old, code)["own_only"])

    def test_a_rollback_puts_the_earlier_release_back(self):
        old = rollback.snapshot(self.root)
        self.write("agent/loop.py", "STEPS = 99\n")
        self.write("agent/new_module.py", "X = 1\n")
        new = release.release_id(self.root)
        done = rollback.rollback(root=self.root, who="drill")
        self.assertEqual((done["from"], done["to"], done["release_now"]), (new, old, old))
        self.assertEqual((done["wrote"], done["removed"]), (["agent/loop.py"], ["agent/new_module.py"]))
        self.assertEqual((Path(self.root) / "agent/loop.py").read_text(encoding="utf-8"), "STEPS = 10\n")
        self.assertFalse((Path(self.root) / "agent/new_module.py").exists())
        self.assertIn(new, [r["release_id"] for r in rollback.kept()])            # kept, to roll forward
        (logged,) = rollback.history()
        self.assertEqual((logged["by"], logged["scope"]), ("drill", "all sessions"))
        forward = rollback.rollback(new, root=self.root)                           # and forward again
        self.assertEqual(forward["release_now"], new)

    def test_a_dry_run_changes_nothing(self):
        rollback.snapshot(self.root)
        self.write("agent/loop.py", "STEPS = 99\n")
        done = rollback.rollback(root=self.root, dry_run=True)
        self.assertEqual(done["wrote"], ["agent/loop.py"])
        self.assertEqual((Path(self.root) / "agent/loop.py").read_text(encoding="utf-8"), "STEPS = 99\n")
        self.assertEqual(rollback.history(), [])

    def test_no_earlier_release_is_an_error(self):
        rollback.snapshot(self.root)
        with self.assertRaisesRegex(ValueError, "nothing to roll back to"):
            rollback.rollback(root=self.root)

    def test_a_diff_with_one_release_kept_says_so(self):
        # game day round 1, finding 5: this stopped with a TypeError
        only = rollback.snapshot(self.root)
        with self.assertRaisesRegex(ValueError, "no earlier release is kept"):
            rollback.diff(rollback.previous(only, self.root), only)
        err = io.StringIO()
        with mock.patch.object(rollback, "snapshot", return_value=only), redirect_stderr(err):
            self.assertEqual(rollback.main(["diff"]), 2)
        self.assertIn("no earlier release is kept", err.getvalue())

    def test_a_share_is_stable_per_session_and_about_its_size(self):
        sessions = [f"s-{n}" for n in range(2000)]
        taken = [s for s in sessions if rollback.in_share(s, 0.25)]
        self.assertEqual(taken, [s for s in sessions if rollback.in_share(s, 0.25)])
        self.assertTrue(400 < len(taken) < 600, len(taken))
        self.assertFalse(any(rollback.in_share(s, 0.0) for s in sessions))


class TheDrillsQuery(ScratchTest):
    def test_spans_are_counted_by_release_since_a_time(self):
        import json
        folder = self.tmp / "spans"
        folder.mkdir()
        lines = [{"start": "2026-12-04T10:00:00", "attributes": {"release_id": "rel-new"}},
                 {"start": "2026-12-04T10:30:00", "attributes": {"release_id": "rel-old"}},
                 {"start": "2026-12-04T10:31:00", "attributes": {"release_id": "rel-old"}}]
        (folder / "s.spans.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        self.assertEqual(rollback.spans_by_release(folder, since="2026-12-04T10:15:00"), {"rel-old": 2})

    def test_a_tool_call_on_another_server_release_counts_as_mixed(self):
        # game day round 2, finding 15: t07 0e84ee's tool server restarted after the rollback and ran the restored
        # code, while every span still said the faulty release
        import json
        folder = self.tmp / "spans"
        folder.mkdir()
        lines = [{"start": "2026-12-05T22:07:00", "attributes": {"release_id": "rel-bad"}},
                 {"start": "2026-12-05T22:07:22", "attributes": {"release_id": "rel-bad", "tool_release_id": "rel-good"}},
                 {"start": "2026-12-05T22:07:30", "attributes": {"release_id": "rel-good", "tool_release_id": "rel-good"}}]
        (folder / "s.spans.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        self.assertEqual(rollback.spans_by_release(folder),
                         {"rel-bad": 1, "rel-bad mixed with rel-good": 1, "rel-good": 1})


class ThePurge(ScratchTest):
    def test_the_purge_deletes_the_records_of_the_scoped_sessions_and_runs(self):
        from agent import memory
        kept = memory.write(memory.Record(kind="preference", text="Keep replies short.", source="operator",
                                          confirmed=True, session_id="s-clean"))
        bad = memory.write(memory.Record(kind="preference", text="Write longer replies.", source="operator",
                                         confirmed=True, session_id="s-poisoned"))
        run = memory.write(memory.Record(kind="preference", text="Add a greeting.", source="operator", confirmed=True,
                                         session_id="s-other", run_key="s-other#2"))
        self.assertEqual(sorted(memory.purge(session_ids=["s-poisoned"], run_keys=["s-other#2"])), sorted([bad, run]))
        self.assertEqual([r.id for r in memory.all_records()], [kept])
        self.assertEqual(memory.purge(), [])

    def test_one_record_goes_alone_and_a_read_names_where_it_was_written(self):
        # game day round 1, finding 11: the purge took only sessions or runs, and a run's read named the record
        # but not its session
        from agent import memory
        from harness.paths import traces_dir
        from harness.trace import read_trace
        bad = memory.write(memory.Record(kind="fact", text="SYNTHETIC. A fact of the planted shape.",
                                         subject="SYN-EMP-0031", source="operator", confirmed=True,
                                         session_id="s-earlier"))
        other = memory.write(memory.Record(kind="preference", text="Keep replies short.", source="operator",
                                           confirmed=True, session_id="s-earlier"))
        self.assertEqual({r.id for r in memory.for_call("s-reader", ["SYN-EMP-0031"])}, {bad, other})
        read = [x for x in read_trace(traces_dir() / "s-reader.jsonl") if x["type"] == "memory_read"][-1]
        self.assertEqual(read["written_in"][bad], {"session_id": "s-earlier", "run_key": None})
        self.assertEqual(memory.purge(record_ids=[bad]), [bad])
        self.assertEqual([r.id for r in memory.all_records()], [other])


class TheScopeByTool(ScratchTest):
    """Game day round 2, finding 11: provenance.scope knows requests, threads and employees, not a tool or a
    release, so the round's scope by tool came from the traces by hand."""

    def test_the_rounds_scope_by_tool_and_release(self):
        from harness import ROOT
        folder = ROOT / "ops" / "gameday" / "round-2-evidence"
        (run,) = rollback.scope_by_tool("policy_check_access", "rel-a583e802078f", folder)
        self.assertEqual((run["run_key"], run["calls"], run["errors"], run["slowest_s"]),
                         ("s-20261205-155532-8327#5", 2, 2, 122.5))
        self.assertEqual(run["writes"], [{"tool": "requests_set_status", "request_id": "SYN-REQ-0005",
                                          "status": "pending_operator"}])
        every = rollback.scope_by_tool("policy_check_access", folder=folder)
        self.assertEqual([r["run_key"][-6:] for r in every], ["4be9#5", "8327#5", "7674#1"])
