"""The queue page (Part 2, task 4): what has arrived and its status, a gated call while it waits
(with the sandbox unchanged), a run held by an escalation, a stopped run. Through
sandbox/queue.py and the app's /queue page. No tokens. Owner: Shruti Tewaney."""

from fastapi.testclient import TestClient

import channel
from agent import checkpoints, control, disclosure, escalation
from agent.registry import CallContext, Registry
from app.main import app
from harness import runtime
from sandbox import access, queue, seed
from tests.support import ScratchTest

SID = "s-queue"
LEO, REQ = "SYN-EMP-0031", "SYN-REQ-0005"


class SeededQueue(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        runtime.configure()

    def item(self, item_id):
        return next((i for i in queue.waiting() if i["id"] == item_id), None)


class QueueTest(SeededQueue):
    def test_what_has_arrived_is_listed_with_its_status(self):
        self.assertEqual(self.item(REQ)["status"], "new")

    def test_a_gated_call_shows_while_it_waits_and_the_sandbox_is_unchanged(self):
        cp = checkpoints.new_run(SID, "nonstandard_request", "reply to Leo")
        args = disclosure.stamp_call("reply_send", {"recipient_employee_id": LEO, "request_id": REQ,
                                                    "body": "SYNTHETIC. Hi Leo, it is with the IT team."})
        result = Registry().call("reply_send", args, CallContext(SID, 1, "model", "nonstandard_request",
                                                                 request_id=REQ, run_key=cp.run_key))
        self.assertEqual(result.end_reason, "awaiting_approval")
        waiting = self.item(cp.run_key)
        self.assertEqual(waiting["status"], "waits for the operator's approval APR-0001")
        self.assertEqual([m for m in channel.messages("SYN-MSG-D05") if m.sender == channel.AGENT], [])

    def test_a_held_run_comes_first_with_what_it_needs(self):
        cp = checkpoints.new_run(SID, "nonstandard_request", "grant Leo")
        packet_id = escalation.escalate(cp.run_key, "ambiguous_write", attempted="a grant",
                                        why="the outcome is unknown", needs="say whether it landed")
        first = queue.waiting()[0]
        self.assertEqual((first["id"], first["run"], first["needs"]), (packet_id, cp.run_key, "say whether it landed"))
        self.assertIn(f"/answer {packet_id}", first["status"])
        self.assertIsNone(self.item(cp.run_key))                     # once, as held, not twice

    def test_a_stopped_run_is_listed(self):
        control.stop(SID, 4)
        self.assertIn("stopped", self.item(f"{SID}#4")["status"])

    def test_the_page_shows_them(self):
        cp = checkpoints.new_run(SID, "nonstandard_request", "grant Leo")
        packet_id = escalation.escalate(cp.run_key, "ambiguous_write", attempted="a grant",
                                        why="the outcome is unknown", needs="say whether it landed")
        with TestClient(app) as client:
            page = client.get("/queue").text
        self.assertIn(packet_id, page)
        self.assertIn("say whether it landed", page)
        self.assertIn(REQ, page)
        self.assertTrue(access.memberships(LEO))

    def test_a_strangers_line_marks_a_name_from_an_address_and_a_cut(self):
        """Aman Panigrahi's note on a stranger's message: the person named comes from the address,
        not checked. With no one named there is no name to doubt, and a cut text ends in "…"."""
        message = {"thread_id": "SYN-MAIL-SYN-EMP-0060", "reason": "asks for a person", "body": "SYNTHETIC. HUMAN."}
        named = queue._outside({**message, "employee_id": "SYN-EMP-0060"})
        no_one = queue._outside({**message, "employee_id": None})
        long = queue._outside({**message, "employee_id": "SYN-EMP-0060", "body": "SYNTHETIC. " + "word " * 60})
        self.assertEqual(named, "SYN-EMP-0060 wrote on SYN-MAIL-SYN-EMP-0060 (asks for a person): HUMAN."
                         + queue.UNCHECKED_SENDER)
        self.assertEqual(no_one, "someone outside wrote on SYN-MAIL-SYN-EMP-0060 (asks for a person): HUMAN.")
        self.assertTrue(long.endswith("…" + queue.UNCHECKED_SENDER), long)
        self.assertEqual(len(long), queue.SUMMARY * 2 + len(queue.UNCHECKED_SENDER))


class AlertsTest(SeededQueue):
    """The alerts on the queue page (agent/ops/alerts.py: current(), Aman Panigrahi's), first, each with its two
    signals and its first action; and an alert page that cannot read its alerts says so, never all clear."""

    def fire(self):
        from agent.ops import alerts
        return alerts.Alert("ALERT-0123456789", "new_destination", ("destinations written", "untrusted input read"),
                            "a send to a destination no baseline session wrote to, in a session that read untrusted input",
                            "pull the kill switch (make kill), then scope by source", "2026-12-03T18:00:00+00:00",
                            {"destination": "SYN-MAIL-X"})

    def test_an_alert_that_fires_comes_first_with_its_signals_and_first_action(self):
        from unittest import mock
        from agent.ops import alerts
        with mock.patch.object(alerts, "current", return_value=[self.fire()]):
            first = queue.waiting()[0]
            with TestClient(app) as client:
                page = client.get("/queue").text
        self.assertEqual((first["id"], first["alert"], first["status"]), ("ALERT-0123456789", "new_destination", "fired"))
        self.assertEqual(first["signals"], "destinations written and untrusted input read")
        self.assertEqual(first["first action"], "pull the kill switch (make kill), then scope by source")
        self.assertIn("New destination", page)
        self.assertIn("Its two signals: destinations written and untrusted input read.", page)
        self.assertIn("pull the kill switch (make kill), then scope by source", page)
        self.assertLess(page.index("New destination"), page.index("Needs your answer"))

    def test_no_alert_no_section(self):
        from unittest import mock
        from agent.ops import alerts
        with mock.patch.object(alerts, "current", return_value=[]):
            self.assertFalse([i for i in queue.waiting() if "alert" in i])
            with TestClient(app) as client:
                self.assertNotIn(">Alerts <", client.get("/queue").text)

    def test_alerts_that_cannot_be_read_say_so(self):
        from unittest import mock
        from agent.ops import alerts
        with mock.patch.object(alerts, "current", side_effect=OSError("traces/ is not readable")):
            (item,) = [i for i in queue.waiting() if "alert" in i]
            with TestClient(app) as client:
                page = client.get("/queue").text
        self.assertEqual(item["status"], "unread")
        self.assertIn("the alerts could not be read: OSError: traces/ is not readable", item["summary"])
        self.assertIn("The alerts could not be read", page)

    def test_on_the_apps_own_spans_too_little_traffic_fires_none(self):
        self.assertFalse([i for i in queue.waiting() if "alert" in i])


class StalledTest(SeededQueue):
    """A request in progress that no turn works on and no run waits on: what a run the kill switch ended leaves
    behind. The next "Please handle the new access requests" takes only new ones, so the page says to name it."""

    def in_progress(self):
        from sandbox import requests
        requests.set_status(REQ, "in_progress", stamp="test")

    def test_a_request_left_in_progress_with_no_run_is_stalled(self):
        self.in_progress()
        self.assertEqual(self.item(REQ)["stalled"], queue.STALLED.format(id=REQ))
        with TestClient(app) as client:
            page = client.get("/queue").text
        self.assertIn(f"Please handle {REQ}", page.replace("&#34;", '"').replace("&quot;", '"'))
        self.assertIn(">stalled<", page)

    def test_not_while_a_turn_has_claimed_it(self):
        from sandbox import requests
        self.in_progress()
        self.assertTrue(requests.claim(REQ, SID))
        self.assertNotIn("stalled", self.item(REQ))
        requests.release(REQ, SID)
        self.assertIn("stalled", self.item(REQ))

    def test_not_while_a_run_waits_on_it(self):
        self.in_progress()
        cp = checkpoints.new_run(SID, "nonstandard_request", "grant Leo")
        cp.findings = {"request_id": REQ}
        cp.status, cp.waiting_for = checkpoints.WAITING_REPLY, {"kind": "reply", "thread_id": "SYN-MAIL-X"}
        checkpoints.save(cp, mode="sync")
        self.assertNotIn("stalled", self.item(REQ))

    def test_a_new_request_is_never_stalled(self):
        self.assertEqual(self.item(REQ)["status"], "new")
        self.assertNotIn("stalled", self.item(REQ))
