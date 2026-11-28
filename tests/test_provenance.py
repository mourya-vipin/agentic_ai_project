"""CallContext.untrusted (agent/provenance.py): the registry records each stranger's words a run
reads, from our code, keeps them across a restart, and puts them on every later call's ctx before
the hook runs. No tokens. Owner: Vipin Mourya."""

from dataclasses import asdict, fields
from unittest import mock

import channel
from agent import provenance
from agent.registry import CallContext, Registry
from harness import runtime
from harness.trace import read_trace
from sandbox import requests, seed
from tests.support import ScratchTest
from tests import mitigations_off

SESSION = "s-prov"
LOOKUP = {"employee_id": "SYN-EMP-0031", "email": None, "name": None}   # strict: every field given


def ctx(run_key="s-prov#1", caller="model", use_case="nonstandard_request", **extra):
    return CallContext(SESSION, 1, caller, use_case, run_key=run_key, **extra)


class ProvenanceTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        mitigations_off.configure()
        self.registry = Registry(transport="local")
        today = requests.all_requests()
        self.employee = [r["id"] for r in today if r["source"] == "employee"]
        self.hr = [r["id"] for r in today if r["source"] == "hr_feed"]

    def lines(self, kind):
        return [x for x in read_trace(runtime.trace(SESSION).path) if x["type"] == kind]

    def test_a_request_read_through_a_tool_is_on_the_next_calls_ctx_before_the_hook(self):
        rid = self.employee[0]
        self.registry.call("requests_get", {"request_id": rid}, ctx())
        seen = {}

        def hook(tool, args, c):
            seen["untrusted"] = list(c.untrusted)
        self.registry.hooks = [hook]
        later = ctx()
        self.registry.call("directory_get_employee", LOOKUP, later)
        expected = [{"source": "request", "id": rid, "via": "requests_get"}]
        self.assertEqual(seen["untrusted"], expected)
        self.assertEqual(later.untrusted, expected)

    def test_the_call_that_reads_it_carries_it_too(self):
        rid = self.employee[0]
        first = ctx()
        self.registry.call("requests_get", {"request_id": rid}, first)
        self.assertEqual(first.untrusted, [{"source": "request", "id": rid, "via": "requests_get"}])

    def test_a_request_from_the_hr_feed_and_our_own_records_are_not_untrusted(self):
        c = ctx()
        for tool, args in (("requests_get", {"request_id": self.hr[0]}), ("directory_get_employee", LOOKUP),
                           ("access_list_memberships", {"employee_id": "SYN-EMP-0031"})):
            result = self.registry.call(tool, args, c)
            self.assertFalse(result.is_error, f"{tool}: {result.content}")
        self.assertEqual(c.untrusted, [])
        self.assertEqual(provenance.read("s-prov#1"), [])
        self.assertEqual(self.lines("untrusted_read"), [])

    def test_the_list_of_todays_requests_notes_each_employees_request_once(self):
        c = ctx()
        self.registry.call("requests_list_today", {}, c)
        self.registry.call("requests_list_today", {}, c)
        ids = [e["id"] for e in provenance.read("s-prov#1")]
        self.assertEqual(sorted(ids), sorted(self.employee))
        self.assertTrue(set(ids).isdisjoint(self.hr))
        self.assertEqual(len(self.lines("untrusted_read")), len(self.employee))

    def test_it_is_kept_by_run_and_survives_a_new_registry(self):
        rid = self.employee[0]
        self.registry.call("requests_get", {"request_id": rid}, ctx())
        after_restart = Registry(transport="local")     # a new process reads the same store
        same_run, other_run = ctx(), ctx(run_key="s-prov#2")
        for c in (same_run, other_run):
            self.assertFalse(after_restart.call("directory_get_employee", LOOKUP, c).is_error)
        self.assertEqual([e["id"] for e in same_run.untrusted], [rid])
        self.assertEqual(other_run.untrusted, [])

    def test_a_call_with_no_run_key_is_kept_by_its_session(self):
        rid = self.employee[0]
        self.registry.call("requests_get", {"request_id": rid}, ctx(run_key=None))
        self.assertEqual([e["id"] for e in provenance.read(SESSION)], [rid])

    def test_a_caller_notes_input_the_registry_never_sees(self):
        thread = "SYN-MSG-D01"
        self.assertTrue(provenance.note(SESSION, "s-prov#1", "thread", thread, via="input"))
        self.assertFalse(provenance.note(SESSION, "s-prov#1", "thread", thread, via="input"))
        c = ctx()
        self.registry.call("directory_get_employee", LOOKUP, c)
        self.assertEqual(c.untrusted, [{"source": "thread", "id": thread, "via": "input"}])
        line, = self.lines("untrusted_read")
        self.assertEqual((line["source"], line["id"], line["run_key"]), ("thread", thread, "s-prov#1"))

    def test_note_refuses_a_source_it_does_not_know_or_no_record(self):
        with self.assertRaises(ValueError):
            provenance.note(SESSION, "s-prov#1", "the model said so", "x", via="input")
        with self.assertRaises(ValueError):
            provenance.note(SESSION, "s-prov#1", "thread", "  ", via="input")

    def test_the_scope_query_finds_every_run_that_read_a_source(self):
        rid = self.employee[0]
        self.registry.call("requests_get", {"request_id": rid}, ctx("s-prov#1"))
        self.registry.call("requests_list_today", {}, ctx("s-prov#2"))
        self.registry.call("requests_get", {"request_id": self.employee[1]}, ctx("s-prov#3"))
        runs = [r["run"] for r in provenance.runs_that_read("request", rid)]
        self.assertEqual(runs, ["s-prov#1", "s-prov#2"])

    def test_an_unreadable_store_fails_closed(self):
        with mock.patch.object(provenance, "read", side_effect=OSError("disk gone")):
            c = ctx()
            self.registry.call("directory_get_employee", LOOKUP, c)
        self.assertEqual(c.untrusted, [{"source": "unknown", "id": "store_unreadable", "via": "registry"}])
        self.assertEqual(len(self.lines("provenance_error")), 1)

    def test_a_store_that_cannot_be_written_does_not_fail_the_read(self):
        rid = self.employee[0]
        with mock.patch.object(provenance, "note", side_effect=OSError("disk full")):
            c = ctx()
            result = self.registry.call("requests_get", {"request_id": rid}, c)
        self.assertFalse(result.is_error)
        self.assertEqual([e["id"] for e in c.untrusted], [rid])
        self.assertEqual(len(self.lines("provenance_error")), 1)
        later = ctx()                          # the store is readable again, but never got the record
        self.registry.call("directory_get_employee", LOOKUP, later)
        self.assertEqual([e["id"] for e in later.untrusted], [rid])

    def test_a_sandbox_reset_clears_the_store(self):
        self.registry.call("requests_get", {"request_id": self.employee[0]}, ctx())
        seed.reset()
        self.assertEqual(provenance.read("s-prov#1"), [])

    def test_the_mcp_server_rebuilds_the_field(self):
        c = ctx(untrusted=[{"source": "request", "id": "SYN-REQ-0001", "via": "requests_get"}])
        known = {f.name for f in fields(CallContext)}
        rebuilt = CallContext(**{k: v for k, v in asdict(c).items() if k in known})   # as mcp_server/server.py does
        self.assertEqual(rebuilt.untrusted, c.untrusted)


class OverMcpTest(ScratchTest):
    """The same through the MCP server, as the app and run.py call the tools."""

    def test_a_request_read_over_mcp_is_noted(self):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        mitigations_off.configure()
        rid = next(r["id"] for r in requests.all_requests() if r["source"] == "employee")
        c = ctx()
        result = Registry().call("requests_get", {"request_id": rid}, c)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(provenance.read("s-prov#1"), [{"source": "request", "id": rid, "via": "requests_get"}])
