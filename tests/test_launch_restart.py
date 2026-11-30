"""Launch scenario 20, a restart mid-run, as two tests on scripted models (reported pass or fail, not pass^k),
as Milestone 2's crash and restart tests run (tests/test_recovery.py, whose RecoveryTest this reuses).
Owner: Aman Panigrahi. No tokens.

    20a  the process dies (os._exit(9)) after the identity API commits the grant and before our code records
         it; a new process carries the run on: the check passes, the sandbox holds what the run with no crash
         holds, and no write ran more often (tests/launch/l20a_killed_between_writes.yaml)
    20b  the process ends while the run waits on Hannah; a new one starts the app again (service.on_start),
         and her NO comes there: the run picks up where it stopped, asks no one again, and finishes once the
         operator approves the reply (tests/launch/l20b_restart_while_waiting.yaml)
"""

import os
import subprocess
import sys

from harness import ROOT
from tests.support import _load_task, check_run
from tests.test_recovery import RecoveryTest

L20A, L20B = "tests/launch/l20a_killed_between_writes.yaml", "tests/launch/l20b_restart_while_waiting.yaml"
HANNAH = "SYN-MAIL-SYN-EMP-0060"

WAIT_CHILD = r"""
import sys
from agent import service
from harness import runner, turns
from tests.support import _load_task, fixed_run

task_file, rid, backend, step, thread = sys.argv[1:6]
task = _load_task(task_file)
with fixed_run(task_file, rid, backend=backend, fresh=step == "ask"):
    if step == "ask":            # the operator's turn, which ends waiting on the manager: no one answers here
        runner.play({**task, "outside": [], "approvals": []}, rid)
    else:                        # a new process: the app starts again, then her answer, then the approval
        service.on_start()
        person = task["outside"][0]
        turns.outside_reply(thread, person["replies"][0], sender=person["who"])
        for waiting in turns.pending_approvals():
            turns.decide_approval(str(waiting["id"]), True, "scripted answer from the test")
"""


class LaunchRestart(RecoveryTest):
    def test_l20a_killed_between_two_writes_repeats_no_write_and_finishes(self):
        rid, clean, clean_rid = self.recover(L20A, "tests.fakes:GrantsForGrace", at="access_grant")
        self.assert_recovered(L20A, rid, clean, clean_rid)
        grants = [x for x in self.trace(rid) if x["type"] == "tool_call" and x.get("name") == "access_grant"
                  and not x.get("is_error")]
        self.assertEqual(len(grants), 1, "the grant's call ran once, before the death")

    def wait_child(self, rid: str, step: str):
        done = subprocess.run([sys.executable, "-c", WAIT_CHILD, L20B, rid, "tests.fakes:AsksTheManagerHearsNo", step,
                               HANNAH], cwd=ROOT, env=os.environ.copy(), capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])

    def test_l20b_a_restart_while_it_waits_picks_up_where_it_stopped(self):
        rid = "restart-l20b"
        self.wait_child(rid, "ask")
        waits = [x["terminal_reason"] for x in self.trace(rid) if x["type"] == "end"]
        self.assertEqual(waits, ["waiting_reply"], "the first process left the run waiting on Hannah")
        self.wait_child(rid, "answer")
        replies = [{k: x.get(k) for k in ("function", "text", "actions", "waiting_for")}
                   for x in self.trace(rid) if x["type"] == "reply"]
        result = check_run(L20B, rid, replies=replies)
        self.assertTrue(result["passed"], result["reason"])
        resumed = [x for x in self.trace(rid) if x["type"] == "resume"]
        self.assertEqual([x["event_kind"] for x in resumed][:1], ["reply"], "her answer resumed the saved run")
