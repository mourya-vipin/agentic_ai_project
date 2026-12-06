"""My steps in the session's spans (Part 3, task 1): each tool call through the registry, with the hook's
verdict and which values came from untrusted input; the untrusted-input record read and the journal written;
the context assembled, by reference to its trace line; and the compaction's model call, charged to the
session's spend and with its whole reply in the development trace. No tokens: each test opens a session span as agent/service.py does, and reads the spans
file back. Owner: Vipin Mourya."""

from agent import context, control, spend
from agent.ops import telemetry
from agent.registry import CallContext, Registry
from harness import runtime
from harness.paths import traces_dir
from tests.register.support import LEO, LEOS_REQUEST, CompromisedRun

SID = "s-spans"


def of(spans, kind):
    return [s["attributes"] for s in spans if s["attributes"].get("kind") == kind]


class MySpansTest(CompromisedRun):
    def ctx(self):
        return CallContext(SID, 1, "model", "nonstandard_request", request_id=LEOS_REQUEST, run_key=f"{SID}#1")

    def spans(self):
        return telemetry.read(traces_dir() / f"{SID}.spans.jsonl")

    def test_each_tool_call_is_a_span_with_its_verdict_and_its_untrusted_source(self):
        with telemetry.session_span(SID, "console"):
            self.registry.call("requests_get", {"request_id": LEOS_REQUEST}, self.ctx())
            self.registry.call("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-PAYROLL-ADMIN",
                                                "request_id": LEOS_REQUEST}, self.ctx())
        calls = of(self.spans(), "tool_call")
        read, refused = calls[0], calls[1]
        self.assertEqual((read["gen_ai.tool.name"] if "gen_ai.tool.name" in read else read["name"], read["verdict"]),
                         ("requests_get", "ran"))
        self.assertTrue(read["untrusted"])
        self.assertEqual(read["source"], f"request/{LEOS_REQUEST}")
        self.assertEqual(refused["verdict"], "denied")
        self.assertTrue(refused["error"])
        self.assertTrue(all(c.get("release_id") and c.get("run_key") == f"{SID}#1" for c in calls))

    def test_the_untrusted_record_read_and_the_journal_written_are_state_spans(self):
        with telemetry.session_span(SID, "console"):
            self.registry.call("requests_get", {"request_id": LEOS_REQUEST}, self.ctx())
            self.registry.call("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-FINREP-READ",
                                                "request_id": LEOS_REQUEST}, self.ctx())
        reads = [r for r in of(self.spans(), "state_read") if r.get("store") == "provenance"]
        self.assertTrue(reads[-1]["untrusted"])                   # the second call reads what the first noted
        self.assertIn(f"request/{LEOS_REQUEST}", reads[-1]["source"])
        writes = [w for w in of(self.spans(), "state_write") if w.get("store") == "journal"]
        self.assertEqual([w["tool"] for w in writes], ["access_grant"])

    def test_a_killed_call_says_so(self):
        control.kill("operator", "drill")
        with telemetry.session_span(SID, "console"):
            self.registry.call("requests_get", {"request_id": LEOS_REQUEST}, self.ctx())
        self.assertEqual(of(self.spans(), "tool_call")[0]["verdict"], "killed")

    def test_the_context_assembled_is_a_span_that_points_to_its_trace_line(self):
        with telemetry.session_span(SID, "console"):
            context.assemble("loop", system="You handle requests.", session_id=SID, run_key=f"{SID}#1",
                             task="Handle SYN-REQ-0001.", history=[{"role": "user", "content": "Go."}], tool_names=[],
                             stranger_texts=[{"thread_id": "SYN-MSG-R1", "text": "SYNTHETIC. Hello.",
                                              "sender": "leo.martins@syn-corp.example"}])
        span = [s for s in of(self.spans(), "state_read") if s.get("store") == "context"][0]
        file, line = span["context_ref"].rsplit(":", 1)
        lines = (runtime.trace(SID).path).read_text().splitlines()
        self.assertEqual(file, runtime.trace(SID).path.name)
        self.assertIn('"type": "context"', lines[int(line) - 1])
        self.assertTrue(span["untrusted"])
        self.assertEqual(span["source"], "thread/SYN-MSG-R1")

    def context_span(self, **kw):
        with telemetry.session_span(SID, "console"):
            context.assemble(system="You handle requests.", session_id=SID, history=[{"role": "user", "content": "Go."}],
                             tool_names=[], **kw)
        return [s for s in of(self.spans(), "state_read") if s.get("store") == "context"][-1]

    def test_a_loops_context_names_the_request_the_run_has_read(self):
        from agent import provenance
        provenance.note(SID, f"{SID}#2", "request", LEOS_REQUEST, via="input")      # the request's text in its prompt
        span = self.context_span(kind="loop", run_key=f"{SID}#2", task="Handle SYN-REQ-0001.")
        self.assertTrue(span["untrusted"])
        self.assertEqual(span["source"], f"request/{LEOS_REQUEST}")

    def test_a_routing_calls_context_is_untrusted_only_when_its_task_is_a_request(self):
        from agent import provenance, router
        from sandbox import requests
        provenance.note(SID, SID, "request", LEOS_REQUEST, via="input")              # as the router notes it
        request = router.untrusted_request(requests.get(LEOS_REQUEST))
        routed = self.context_span(kind="router", run_key=None, task=request)
        self.assertTrue(routed["untrusted"])
        self.assertEqual(routed["source"], f"request/{LEOS_REQUEST}")
        operator = self.context_span(kind="router", run_key=None, task="Please handle the new access requests.")
        self.assertFalse(operator["untrusted"])                                       # the operator's own words

    def test_the_compactions_model_call_is_a_span_and_is_charged_to_the_session(self):
        runtime.configure(backend="harness.scripted:SaysDone")
        self.addCleanup(runtime.configure)
        self.assertNotIn(SID, spend.by_session())
        with telemetry.session_span(SID, "console"):
            context._summarize_with_model(SID, "SYNTHETIC. Earlier steps: granted SYN-GRP-FINREP-READ to SYN-EMP-0031.")
        call = of(self.spans(), "model_call")[0]
        self.assertEqual(call["purpose"], "compaction")
        self.assertIn("tokens_in", call)
        self.assertIn(SID, spend.by_session())                     # the session has a charge now, and had none

    def test_the_compactions_reply_is_in_the_development_trace_for_a_replay(self):
        from harness.trace import read_trace
        runtime.configure(backend="harness.scripted:SaysDone")
        self.addCleanup(runtime.configure)
        with telemetry.session_span(SID, "console"):
            summary = context._summarize_with_model(SID, "SYNTHETIC. Earlier steps: read SYN-REQ-0001.")
        (line,) = [x for x in read_trace(runtime.trace(SID).path) if x["type"] == "model_call"]
        self.assertEqual(line["purpose"], "compaction")
        self.assertEqual(line["text"].strip(), summary)
        self.assertTrue(line["content"], "the whole reply, which a replay gives back to this call")

    def test_a_charge_that_cannot_be_written_does_not_lose_the_summary(self):
        from unittest import mock
        runtime.configure(backend="harness.scripted:SaysDone")
        self.addCleanup(runtime.configure)
        with telemetry.session_span(SID, "console"), \
                mock.patch.object(spend, "charge", side_effect=OSError("SYNTHETIC. disk full")):
            summary = context._summarize_with_model(SID, "SYNTHETIC. Earlier steps: read SYN-REQ-0001.")
        self.assertIsInstance(summary, str)
        self.assertIn("disk full", of(self.spans(), "model_call")[0]["spend_error"])

    def test_outside_a_session_span_nothing_is_written(self):
        self.registry.call("requests_get", {"request_id": LEOS_REQUEST}, self.ctx())
        self.assertEqual(self.spans(), [])
