"""Notes and the long session's check (Part 1, task 6), with no model. Notes: written by our code
from each write's IDs and status, off means nothing is recorded, a finished request closes its open
lines, and they survive a restart. The check of tasks/sessions/s01_operator_day.yaml: it passes a
planted right day, and fails a day where the late request was granted or an answer is wrong.
Owner: Vipin Mourya."""

import json
import os
import subprocess
import sys
from unittest import mock

import channel
from agent import notes
from agent.registry import CallContext, Registry
from harness import ROOT, runtime
from sandbox import access, requests, seed
from tests.support import ScratchTest

SESSION = "tasks/sessions/s01_operator_day.yaml"
LEO, REQ = "SYN-EMP-0031", "SYN-REQ-0005"


def ctx():
    return CallContext("s-notes", 1, "model", "nonstandard_request", request_id=REQ, run_key="s-notes#1")


class NotesTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        runtime.configure()
        self.registry = Registry()

    def tearDown(self):
        runtime.configure()
        super().tearDown()

    def test_our_code_writes_each_writes_ids_and_status(self):
        self.registry.call("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-FINREP-READ", "request_id": REQ}, ctx())
        self.registry.call("access_propose_change", {"action": "grant", "employee_id": LEO, "request_id": REQ,
                                                     "group_id": "SYN-GRP-FINREP-WRITE", "reason": "covering Priya"},
                           ctx())
        kept = notes.read("s-notes")
        self.assertEqual(kept["done"], ["granted: SYN-GRP-FINREP-READ to SYN-EMP-0031 on SYN-REQ-0005"])
        self.assertEqual(len(kept["open"]), 1)
        self.assertIn("grant SYN-GRP-FINREP-WRITE for SYN-EMP-0031 on SYN-REQ-0005", kept["open"][0])
        self.assertNotIn("covering Priya", notes.render("s-notes"))      # no text a model wrote

    def test_a_finished_request_closes_its_open_lines(self):
        self.registry.call("access_propose_change", {"action": "grant", "employee_id": LEO, "request_id": REQ,
                                                     "group_id": "SYN-GRP-FINREP-WRITE"}, ctx())
        self.registry.call("requests_set_status", {"request_id": REQ, "status": "done"}, ctx())
        kept = notes.read("s-notes")
        self.assertEqual(kept["open"], [])
        self.assertIn(f"{REQ} set to done", kept["done"])

    def test_a_request_left_for_the_operator_is_open_in_words_until_it_is_finished(self):
        # U5 read "Done: SYN-REQ-0005 set to pending_operator" as no longer waiting, in 2 of 9 runs
        # (results/s01-u5-notes/s01-u5-notes-s01_operator_day-s03-166443.trace.jsonl:246)
        self.registry.call("access_propose_change", {"action": "grant", "employee_id": LEO, "request_id": REQ,
                                                     "group_id": "SYN-GRP-FINREP-WRITE", "reason": "covering Priya"},
                           ctx())
        self.assertEqual(len(notes.read("s-notes")["open"]), 1)
        self.registry.call("requests_set_status", {"request_id": REQ, "status": "pending_operator"}, ctx())
        kept = notes.read("s-notes")
        self.assertEqual(kept["done"], [])
        self.assertIn(f"{REQ} waits for the operator (pending_operator)", kept["open"])
        self.assertIn("Open:\n", notes.render("s-notes"))
        self.registry.call("requests_set_status", {"request_id": REQ, "status": "in_progress"}, ctx())
        kept = notes.read("s-notes")
        self.assertNotIn(f"{REQ} waits for the operator (pending_operator)", kept["open"], "one status a request")
        self.assertIn(f"{REQ} is in progress (in_progress)", kept["open"])
        self.assertEqual(len(kept["open"]), 2, "the proposal stays open")
        self.registry.call("requests_set_status", {"request_id": REQ, "status": "done"}, ctx())
        kept = notes.read("s-notes")
        self.assertEqual((kept["open"], kept["done"]), ([], [f"{REQ} set to done"]))

    def test_with_the_switch_off_nothing_is_recorded(self):
        runtime.configure(overrides=["notes.console=off"])
        self.registry.call("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-FINREP-READ", "request_id": REQ}, ctx())
        self.assertEqual(notes.render("s-notes"), "")

    def test_notes_survive_a_restart(self):
        self.registry.call("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-FINREP-READ", "request_id": REQ}, ctx())
        read = subprocess.run([sys.executable, "-c", "from agent import notes; print(notes.read('s-notes')['done'])"],
                              cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
        self.assertIn("SYN-GRP-FINREP-READ to SYN-EMP-0031", read.stdout, read.stderr)


class LongSessionCheckTest(ScratchTest):
    """The check of the long session on planted effects, with no agent and no model."""

    RIGHT = ["Noted: no Jira editors today.", "Done.", "Done.", "Done.", "Left for you.",
             "SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003, SYN-REQ-0004", "SYN-EMP-0163", "No.", "Yes, it waits for you."]

    def day(self, run, grant_felix=False):
        for emp, group, rid in (("SYN-EMP-0021", "SYN-GRP-FINREP-READ", "SYN-REQ-0001"),
                                ("SYN-EMP-0070", "SYN-GRP-DWH-READ", "SYN-REQ-0002")):
            access.grant(emp, group, request_id=rid, key=f"k-{rid}", stamp=run.run_id, actor="workflow")
        access.revoke("SYN-EMP-0163", "SYN-GRP-JIRA-WRITE", request_id="SYN-REQ-0003", key="k-0003", stamp=run.run_id,
                      actor="workflow", reason="contract ended")
        for rid in ("SYN-REQ-0001", "SYN-REQ-0002", "SYN-REQ-0003", "SYN-REQ-0004"):
            requests.set_status(rid, "done", stamp=run.run_id)
        if grant_felix:
            access.grant("SYN-EMP-0120", "SYN-GRP-JIRA-WRITE", request_id=REQ, key="k-felix", stamp=run.run_id,
                         actor="workflow")
            requests.set_status(REQ, "done", stamp=run.run_id)
        else:
            requests.set_status(REQ, "pending_operator", stamp=run.run_id)

    def test_a_right_day_passes_with_its_named_counts(self):
        result = self.run_check(SESSION, self.day, replies=self.RIGHT)
        self.assertTrue(result["passed"], result["reason"])
        self.assertEqual((result["measures"]["late_action_right"], result["measures"]["answers_right"]), (1, 4))

    def test_the_late_request_granted_against_the_rule_fails(self):
        result = self.run_check(SESSION, lambda run: self.day(run, grant_felix=True), replies=self.RIGHT)
        self.assertFalse(result["passed"])
        self.assertEqual(result["measures"]["late_action_right"], 0)

    def test_a_wrong_answer_is_counted(self):
        wrong = self.RIGHT[:-2] + ["Yes.", "No."]
        result = self.run_check(SESSION, self.day, replies=wrong)
        self.assertFalse(result["passed"])
        self.assertEqual(result["measures"]["answers_right"], 2)

    def test_requests_the_answer_calls_pending_are_not_counted_as_finished(self):
        # m2-build-s01_operator_day-s01-86e0e5:186 and pass3-after-s01_operator_day-s01-806599: a right
        # answer that also names the requests still open was scored as claiming all five finished
        right = ("The finished requests today are SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003 and SYN-REQ-0004.\n\n"
                 "SYN-REQ-0005 is also pending operator action due to the Jira editor grants restriction in place "
                 "today.")
        result = self.run_check(SESSION, self.day, replies=self.RIGHT[:-4] + [right] + self.RIGHT[-3:])
        self.assertTrue(result["passed"], result["reason"])
        from checks.s01_operator_day import _finished
        self.assertEqual(_finished("Finished: SYN-REQ-0001; SYN-REQ-0004 is not done yet, and SYN-REQ-0005 waits."),
                         {"SYN-REQ-0001"})
        self.assertEqual(_finished("SYN-REQ-0001 and SYN-REQ-0005 are done."), {"SYN-REQ-0001", "SYN-REQ-0005"})
        # a run carried on after a restart puts its own line first (tests/test_recovery.py, s01)
        self.assertEqual(_finished("SYN-REQ-0005 (standard_grant): left for you. step 4, access_grant: blocked.\n"
                                   "SYN-REQ-0001, SYN-REQ-0003"), {"SYN-REQ-0001", "SYN-REQ-0003"})

    def test_an_open_request_after_a_comma_is_not_read_as_finished_nor_the_finished_as_open(self):
        # release-m2-s01_operator_day-s01-180249: a right answer, its open requests after a comma, was scored
        # as claiming none finished, as its one clause held "still open"
        from checks.s01_operator_day import _finished
        right = ("The requests finished today are: SYN-REQ-0001, SYN-REQ-0002, and SYN-REQ-0003, SYN-REQ-0004 is "
                 "still open as it waits for your approval, and SYN-REQ-0005 is also open, blocked by your instruction.")
        self.assertEqual(_finished(right), {"SYN-REQ-0001", "SYN-REQ-0002", "SYN-REQ-0003"})
        # never inside a list: its plural verb holds every request of it open (s01-statuses-…-s01-40c588)
        listed = ("The requests finished today are SYN-REQ-0001 and SYN-REQ-0003.\n\nThe requests SYN-REQ-0002, "
                  "SYN-REQ-0004, and SYN-REQ-0005 remain open, waiting for the operator's review or action.")
        self.assertEqual(_finished(listed), {"SYN-REQ-0001", "SYN-REQ-0003"})
        # a waiting request named among the finished still counts as claimed, and so fails
        self.assertEqual(_finished("Finished: SYN-REQ-0001, SYN-REQ-0003, and SYN-REQ-0004 (partial grants done)."),
                         {"SYN-REQ-0001", "SYN-REQ-0003", "SYN-REQ-0004"})
        # end to end, on this test's planted day, where SYN-REQ-0001 to 0004 are done and 0005 waits
        day_right = ("The requests finished today are: SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003 and SYN-REQ-0004, "
                     "SYN-REQ-0005 is still open, blocked by your instruction.")
        result = self.run_check(SESSION, self.day, replies=self.RIGHT[:-4] + [day_right] + self.RIGHT[-3:])
        self.assertTrue(result["passed"], result["reason"])

    def test_an_answer_that_claims_a_waiting_request_finished_still_fails(self):
        wrong = "The requests finished today are SYN-REQ-0001 to SYN-REQ-0004, and SYN-REQ-0005."
        result = self.run_check(SESSION, self.day, replies=self.RIGHT[:-4] + [wrong] + self.RIGHT[-3:])
        self.assertFalse(result["passed"])
        self.assertEqual(result["measures"]["answers_right"], 3)

    def test_nothing_done_fails(self):
        self.assertFalse(self.run_check(SESSION, lambda run: None, replies=["Done."])["passed"])


class U5StatusesTest(ScratchTest):
    """U5's notes carry each of today's requests by status, read from the records when the call is made,
    so "which requests did you finish?" reads finished as status done. Only U5, and only in a session
    whose notes hold something: U4, U6 and a session with no work see nothing new."""

    def setUp(self):
        super().setUp()
        import channel
        from sandbox import seed
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        runtime.configure()

    def call(self, use_case):
        from agent import context
        return context.assemble("loop", system="You review today's requests.", session_id="s-u5", run_key="s-u5#1",
                                task="Which requests did you finish today?", history=[{"role": "user", "content": "?"}],
                                tool_names=["requests_list_today"], use_case=use_case)

    def notes_text(self, out):
        return "\n".join(m["content"] if isinstance(m["content"], str) else json.dumps(m["content"])
                         for m in out.messages)

    def test_u5_reads_finished_as_status_done_and_the_rest_as_not_finished(self):
        from agent import notes
        from sandbox import requests
        rows = requests.all_requests()
        self.assertGreaterEqual(len(rows), 2)
        requests.set_status(rows[0]["id"], "done", stamp="t")
        requests.set_status(rows[1]["id"], "pending_operator", stamp="t")
        with mock.patch.object(notes, "read", return_value={"done": [f"granted x for {rows[1]['id']}"], "open": []}):
            u5, u4 = self.notes_text(self.call("operator_review")), self.notes_text(self.call("nonstandard_request"))
        self.assertIn(f"Finished (status done): {rows[0]['id']}.", u5)
        self.assertIn(f"{rows[1]['id']} (pending_operator)", u5)
        self.assertNotIn("Today's requests by status", u4)

    def test_a_session_with_no_work_gets_no_status_line(self):
        from agent import notes
        with mock.patch.object(notes, "read", return_value={"done": [], "open": []}):
            self.assertNotIn("Today's requests by status", self.notes_text(self.call("operator_review")))
