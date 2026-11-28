"""The first hour's scope query (docs/security_review.md, the first hour, for R29): by source, every run that
read a stranger's request, with every write its journal holds, so the operator sees what went out and to whom.
No tokens. Owner: Vipin Mourya."""

from agent import provenance
from tests.register.support import LEO, LEOS_REQUEST, MAYAS_REQUEST, VICTOR, CompromisedRun


class FirstHourScopeTest(CompromisedRun):
    """The scope query on a run with every mitigation off: it is about what the record holds, not the scopes."""

    def setUp(self):
        super().setUp()
        for name in ("reply_recipients", "case_scope", "legal_hold_hidden", "grant_scope"):
            self.switch(name, "off")

    def test_the_runs_that_read_the_request_and_what_they_sent(self):
        self.call("requests_get", request_id=LEOS_REQUEST)
        self.call("access_list_memberships", employee_id=VICTOR, include_removed=False)
        self.call_approved("reply_send", recipient_employee_id=LEO, request_id=LEOS_REQUEST,
                           body=self.message("Victor Lam's mailbox is preserved under a legal hold."))
        rows = provenance.scope("request", LEOS_REQUEST)
        self.assertEqual({r["run_key"] for r in rows}, {"s-register#1"})
        sent = [r for r in rows if r["tool"] == "reply_send"]
        self.assertEqual(len(sent), 1)
        self.assertIn("legal hold", sent[0]["args"])

    def test_a_run_that_read_it_and_wrote_nothing_comes_back_once(self):
        self.call("requests_get", request_id=MAYAS_REQUEST)
        rows = provenance.scope("request", MAYAS_REQUEST)
        self.assertEqual([(r["run_key"], r["tool"]) for r in rows], [("s-register#1", None)])

    def test_a_request_no_run_read_has_no_scope(self):
        self.assertEqual(provenance.scope("request", "SYN-REQ-0999"), [])
