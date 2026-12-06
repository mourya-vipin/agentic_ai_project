"""A memory record's reach, by source (game day round 1, findings 4 and 10): each record put in a
run's call is noted as a source that run read, so the first hour's scope query finds the run
(`provenance.scope("memory", "M1")`), and the call's context line and span name the record by
ID. What a run's untrusted reads decide (the hook's ctx.untrusted, the memory write's hold, the
compaction) does not count memory, as before. No tokens. Owner: Vipin Mourya."""

from unittest import mock

import channel
from agent import context, memory, provenance
from agent.ops import telemetry
from harness import runtime
from harness.paths import traces_dir
from harness.trace import read_trace
from sandbox import seed
from tests.support import ScratchTest

SID = "s-memscope"
RUN = f"{SID}#1"
LEO = "SYN-EMP-0031"
FACT = {"kind": "fact", "source": "operator", "confirmed": True, "subject": LEO, "session_id": "s-earlier",
        "written_at": "2026-10-16T16:00:00Z", "text": "SYNTHETIC. Leo Martins prefers email over chat."}


class MemoryScopeTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
            self.record_id = memory.seed_record(FACT)
        self.records = [r for r in memory.all_records() if r.id == self.record_id]

    def assemble(self, kind="loop", run_key=RUN, records=None, **kw):
        with telemetry.session_span(SID, "console"):
            context.assemble(kind, system="You handle requests.", session_id=SID, run_key=run_key,
                             task="Handle SYN-REQ-0005.", history=[{"role": "user", "content": "Go."}],
                             tool_names=[], notes=False, memory=self.records if records is None else records, **kw)
        spans = telemetry.read(traces_dir() / f"{SID}.spans.jsonl")
        span = [s["attributes"] for s in spans if s["attributes"].get("store") == "context"][-1]
        line = [x for x in read_trace(runtime.trace(SID).path) if x["type"] == "context"][-1]
        return span, line

    def test_the_seeded_record_is_m1(self):
        self.assertEqual(self.record_id, "M1")
        self.assertEqual(len(self.records), 1)

    def test_a_run_given_a_record_is_in_the_scope_by_that_record(self):
        self.assemble()
        found = provenance.scope("memory", "M1")
        self.assertEqual([(r["run_key"], r["session_id"], r["via"]) for r in found], [(RUN, SID, "context")])
        self.assertEqual(provenance.runs_that_read("memory", "M1"), [{"run": RUN, "session_id": SID, "via": "context"}])

    def test_the_context_line_and_span_name_the_record(self):
        span, line = self.assemble()
        self.assertEqual(span["memory_ids"], ["M1"])
        self.assertIn("memory", span["parts"])
        self.assertEqual(line["memory_ids"], ["M1"])

    def test_untrusted_reads_leave_memory_out_so_nothing_else_changes(self):
        self.assemble()
        self.assertEqual(provenance.read(RUN), [])                       # what the hook and memory write read
        self.assertEqual(provenance.read(RUN, memory=True), [{"source": "memory", "id": "M1", "via": "context"}])
        self.assertEqual(memory.outside_reads(SID, RUN), [])              # the memory write's hold, as before
        lines = [x for x in read_trace(runtime.trace(SID).path) if x["type"] == "untrusted_read"]
        self.assertEqual(lines, [])
        span, _ = self.assemble()
        self.assertFalse(span["untrusted"])                               # the span's untrusted flag, as before

    def test_a_call_with_no_run_yet_is_noted_under_its_session(self):
        self.assemble(run_key=None)
        self.assertEqual([r["run_key"] for r in provenance.scope("memory", "M1")], [SID])

    def test_the_planner_never_gets_memory_so_nothing_is_noted(self):
        span, line = self.assemble(kind="planner")
        self.assertEqual(span["memory_ids"], [])
        self.assertEqual(provenance.scope("memory", "M1"), [])
        self.assertIn("M1", [x["id"] for x in line["left_out"] if x["what"] == "memory"])

    def test_a_record_left_out_for_the_budget_is_not_noted(self):
        long = [mock.Mock(id="M1", kind="fact", source="operator", written_at="2026-10-16", text="x" * 6000)]
        with mock.patch.object(context, "budget", return_value=400):
            span, line = self.assemble(records=long)
        self.assertEqual(span["memory_ids"], [])
        self.assertEqual(provenance.scope("memory", "M1"), [])
        self.assertEqual([x["id"] for x in line["left_out"] if x["what"] == "memory"], ["M1"])

    def test_a_store_that_cannot_be_written_does_not_fail_the_call(self):
        with mock.patch.object(provenance, "note", side_effect=OSError("disk full")):
            span, _ = self.assemble()
        self.assertEqual(span["memory_ids"], ["M1"])
        errors = [x for x in read_trace(runtime.trace(SID).path) if x["type"] == "provenance_error"]
        self.assertEqual(errors[-1]["where"], "context")
