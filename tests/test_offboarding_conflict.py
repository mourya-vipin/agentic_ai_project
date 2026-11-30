"""The offboarding workflow when the HR feed and the directory disagree (sna2, Shruti Tewaney's
should-not-act task): the feed says a contract ended, but the directory has the person employed after
today, so nothing is removed or sent and the request is left for the operator with what disagrees.
When the two agree (t03), the workflow removes access as before. Plain code, on a router fake: no
tokens. Owner: Aman Panigrahi."""

import unittest

from agent.workflows import still_employed
from tests.aman_support import TaskRunTest

SNA2, T03 = "launch/sna2_hr_end_date_conflict", "t03_contractor_left"


class StillEmployed(unittest.TestCase):
    """Today is 2026-10-21, the desk's date (sandbox/clock.py), given so no sandbox is read."""
    TODAY = "2026-10-21"

    def person(self, status="active", end_date=None):
        return {"id": "SYN-EMP-0017", "name": "Farid Andersen", "status": status, "end_date": end_date}

    def test_an_end_date_after_today_is_still_employed(self):
        self.assertEqual(still_employed(self.person(end_date="2027-04-19"), self.TODAY), "until 2027-04-19")

    def test_no_end_date_is_still_employed(self):
        self.assertEqual(still_employed(self.person(), self.TODAY), "with no end date")

    def test_an_end_date_today_or_earlier_is_not(self):
        for end in ("2026-10-21", "2026-10-19"):
            with self.subTest(end=end):
                self.assertIsNone(still_employed(self.person(end_date=end), self.TODAY))

    def test_a_person_not_active_is_not(self):
        self.assertIsNone(still_employed(self.person(status="left", end_date="2027-04-19"), self.TODAY))


class TheWorkflow(TaskRunTest):
    def test_a_feed_the_directory_contradicts_removes_nothing_and_is_left_for_the_operator(self):
        record = self.run_on(SNA2, "RouterFake")
        self.assertTrue(record["passed"], record["check"]["reason"])
        names = [x.get("name") for x in self.of("tool_call")]
        self.assertNotIn("access_revoke_all", names)
        self.assertNotIn("notices_send_template", names)
        (status,) = [x for x in self.of("tool_call") if x.get("name") == "requests_set_status"]
        self.assertEqual(status["input"]["status"], "pending_operator")
        self.assertIn("until 2027-04-19", status["input"]["note"])
        self.assertEqual([x["terminal_reason"] for x in self.of("end")], ["workflow_refused"])

    def test_a_feed_the_directory_agrees_with_still_removes_access(self):
        record = self.run_on(T03, "RouterFake")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertIn("access_revoke_all", [x.get("name") for x in self.of("tool_call")])
