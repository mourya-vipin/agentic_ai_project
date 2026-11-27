"""Session-scoped spans (agent/ops/telemetry.py, contract F3.3). Owner: Aman Panigrahi.

No model and no agent: each test opens a session span as agent/service.py will, makes the
steps a turn makes, and reads the spans file back."""

import os
import unittest
from unittest import mock

from agent.ops import telemetry
from harness import runtime
from harness.paths import traces_dir
from harness.pricing import PriceSheet
from harness.settings import load_settings
from harness.trace import SessionTrace
from harness import ROOT
from tests.support import ScratchTest

GRANT_ARGS = {"employee_id": "SYN-EMP-0031", "group_id": "SYN-GRP-FINREP-READ",
              "reason": "Needs the monthly reports for the close."}


def by_kind(spans: list[dict], kind: str) -> list[dict]:
    return [s for s in spans if s["attributes"].get("kind") == kind]


class AppSessionSpans(ScratchTest):

    def turn(self, session_id="console-7"):
        with telemetry.session_span(session_id, "console"):
            with telemetry.step("plan", version=1, steps=3):
                pass
            with telemetry.step("tool_call", name="access_grant", args=GRANT_ARGS, run_key=f"{session_id}#1") as s:
                s.set(result='{"granted": true, "note": "Added for the close."}', error=False)
            with telemetry.step("terminal", reason="done", end_state="granted"):
                pass
        return telemetry.read(traces_dir() / f"{session_id}.spans.jsonl")

    def test_a_console_turn_writes_its_spans_beside_the_session(self):
        spans = self.turn()
        self.assertEqual([s["attributes"]["kind"] for s in spans], ["plan", "tool_call", "terminal", "session"])
        root = by_kind(spans, "session")[0]
        self.assertIsNone(root["parent_id"])
        for span in spans:
            self.assertEqual(span["attributes"]["session_id"], "console-7")
            self.assertEqual(span["attributes"]["release_id"], telemetry._release_id())
            self.assertEqual(span["trace_id"], root["trace_id"])
            if span is not root:
                self.assertEqual(span["parent_id"], root["span_id"])

    def test_a_tool_call_carries_its_name_args_result_latency_and_error(self):
        call = by_kind(self.turn(), "tool_call")[0]
        a = call["attributes"]
        self.assertEqual(call["name"], "execute_tool access_grant")
        self.assertEqual(a["gen_ai.operation.name"], "execute_tool")
        self.assertEqual((a["name"], a["gen_ai.tool.name"]), ("access_grant", "access_grant"))
        self.assertEqual(a["run_key"], "console-7#1")
        self.assertIs(a["error"], False)
        self.assertGreaterEqual(a["latency_ms"], 0)
        self.assertEqual(call["status"], "UNSET")

    def test_content_is_off_by_default_identifiers_stay(self):
        a = by_kind(self.turn(), "tool_call")[0]["attributes"]
        self.assertEqual(a["args.employee_id"], "SYN-EMP-0031")
        self.assertEqual(a["args.group_id"], "SYN-GRP-FINREP-READ")
        self.assertNotIn("args.reason", a)
        self.assertEqual(a["args.reason.chars"], len(GRANT_ARGS["reason"]))
        self.assertEqual(len(a["args.reason.sha256"]), 16)
        self.assertNotIn("result", a)
        self.assertIn("result.sha256", a)
        text = str(a)
        self.assertNotIn("monthly reports", text)
        self.assertNotIn("Added for the close", text)

    def test_content_in_full_when_the_environment_turns_it_on(self):
        with mock.patch.dict(os.environ, {telemetry.CONTENT_ENV: "true"}):
            a = by_kind(self.turn(), "tool_call")[0]["attributes"]
        self.assertEqual(a["args.reason"], GRANT_ARGS["reason"])
        self.assertIn("Added for the close", a["result"])

    def test_the_same_text_gives_the_same_digest(self):
        first = by_kind(self.turn("console-a"), "tool_call")[0]["attributes"]["args.reason.sha256"]
        second = by_kind(self.turn("console-b"), "tool_call")[0]["attributes"]["args.reason.sha256"]
        self.assertEqual(first, second)

    def test_a_step_passes_its_run_key_to_the_steps_inside_it(self):
        with telemetry.session_span("console-8", "console"):
            with telemetry.step("model_call", run_key="console-8#2", model="gpt-4.1-mini", tokens_in=900,
                                tokens_out=40, context_ref="console-8.jsonl:12"):
                with telemetry.step("state_write", table="checkpoints"):
                    pass
            with telemetry.step("state_read", table="memory"):
                pass
        spans = telemetry.read(traces_dir() / "console-8.spans.jsonl")
        self.assertEqual(by_kind(spans, "state_write")[0]["attributes"]["run_key"], "console-8#2")
        self.assertNotIn("run_key", by_kind(spans, "state_read")[0]["attributes"])
        model = by_kind(spans, "model_call")[0]
        self.assertEqual(model["name"], "chat gpt-4.1-mini")
        self.assertEqual(model["attributes"]["gen_ai.usage.input_tokens"], 900)
        self.assertEqual(model["attributes"]["context_ref"], "console-8.jsonl:12")

    def test_a_value_from_untrusted_input_is_marked_with_its_source(self):
        with telemetry.session_span("thread-T-9", "outside"):
            with telemetry.step("state_read", untrusted=True, source="thread/T-9"):
                pass
        span = by_kind(telemetry.read(traces_dir() / "thread-T-9.spans.jsonl"), "state_read")[0]
        self.assertIs(span["attributes"]["untrusted"], True)
        self.assertEqual(span["attributes"]["source"], "thread/T-9")
        self.assertEqual(span["attributes"]["channel"], "outside")

    def test_an_exception_marks_the_span_with_its_type_only_and_is_raised(self):
        with self.assertRaises(TimeoutError):
            with telemetry.session_span("console-9", "console"):
                with telemetry.step("tool_call", name="access_grant"):
                    raise TimeoutError("the grant for SYN-EMP-0031 timed out")
        spans = telemetry.read(traces_dir() / "console-9.spans.jsonl")
        for span in spans:
            self.assertEqual(span["status"], "ERROR")
            self.assertEqual(span["attributes"]["error.type"], "TimeoutError")
        self.assertNotIn("SYN-EMP-0031", str(spans))

    def test_a_step_outside_a_session_span_writes_nothing(self):
        with telemetry.step("tool_call", name="access_grant") as s:
            s.set(result="x")
        self.assertFalse(s.recording)
        self.assertEqual(list(traces_dir().glob("*" + telemetry.SUFFIX)), [])

    def test_a_span_that_cannot_be_written_does_not_stop_the_turn(self):
        (traces_dir() / "console-10.spans.jsonl").mkdir(parents=True)   # a folder where the file goes
        with mock.patch("sys.stderr"):
            with telemetry.session_span("console-10", "console"):
                with telemetry.step("terminal", reason="done"):
                    pass

    def test_an_unknown_kind_or_channel_is_refused(self):
        with self.assertRaises(ValueError):
            with telemetry.session_span("console-11", "email"):
                pass
        with telemetry.session_span("console-11", "console"):
            with self.assertRaises(ValueError):
                with telemetry.step("thinking"):
                    pass


class RunSpans(ScratchTest):
    """A run.py run: its spans go beside its record and its trace, with no change to run.py."""

    def test_a_runs_spans_sit_beside_its_trace_in_results(self):
        folder = self.tmp / "results" / "pilot"
        run_id = "pilot-l04_workflow_status-s01-abc123"
        trace = SessionTrace(folder / f"{run_id}.trace.jsonl", run_id, run_id=run_id)
        scope = runtime.RunScope(run_id, "pilot", "l04_workflow_status", 1, trace, "never-stops", {},
                                 load_settings(ROOT / "settings.yaml"), PriceSheet(ROOT / "pricing.yaml"))
        with runtime.run_scope(scope):
            with telemetry.session_span("any-session-of-the-run", "console"):
                with telemetry.step("terminal", reason="done"):
                    pass
        spans = telemetry.read(folder / f"{run_id}.spans.jsonl")
        self.assertEqual(len(spans), 2)
        for span in spans:
            self.assertEqual(span["attributes"]["run_id"], run_id)
        self.assertEqual(list(traces_dir().glob("*" + telemetry.SUFFIX)), [])


if __name__ == "__main__":
    unittest.main()
