"""The kill switch (final submission, Part 3 task 5): one flag for the whole desk, beside the
stop, read on every call so that pulling it needs no restart, and pulled from outside the agent.
The hook's side (killed() first, end reason "killed", no retry) is Vipin Mourya's and is
tested with the hook. No tokens. Owner: Shruti Tewaney."""

import os
import subprocess
import sys
from pathlib import Path

from agent import control
from tests.support import ScratchTest

ROOT = Path(__file__).resolve().parents[1]


class KillSwitchTest(ScratchTest):
    def test_the_desk_is_on_until_the_switch_is_pulled(self):
        self.assertFalse(control.killed())
        self.assertEqual(control.kill_state(), {"killed": False, "who": None, "why": None, "at": None})

    def test_kill_switches_the_desk_off_and_records_who_and_why(self):
        at = control.kill("operator", "drill")
        self.assertTrue(control.killed())
        state = control.kill_state()
        self.assertEqual((state["killed"], state["who"], state["why"], state["at"]), (True, "operator", "drill", at))
        self.assertEqual([(h["run_key"], h["command"], h["detail"]) for h in control.history(control.DESK)],
                         [(control.DESK, "kill", "operator: drill")])

    def test_pulling_it_again_keeps_the_first_pull(self):
        first = control.kill("operator", "drill")
        self.assertEqual(control.kill("someone else", "again"), first)
        self.assertEqual(control.kill_state()["who"], "operator")
        self.assertEqual(len(control.history(control.DESK)), 1)

    def test_revive_switches_it_back_on_and_is_recorded(self):
        control.kill("operator", "drill")
        self.assertIsNotNone(control.revive("operator"))
        self.assertFalse(control.killed())
        self.assertEqual([h["command"] for h in control.history(control.DESK)], ["kill", "revive"])

    def test_revive_when_it_is_on_changes_nothing(self):
        self.assertIsNone(control.revive("operator"))
        self.assertEqual(control.history(control.DESK), [])

    def test_every_change_names_who_and_a_kill_names_why(self):
        for who, why in (("", "drill"), ("operator", ""), ("  ", "drill")):
            with self.assertRaises(ValueError):
                control.kill(who, why)
        self.assertFalse(control.killed())
        control.kill("operator", "drill")
        with self.assertRaises(ValueError):
            control.revive("")
        self.assertTrue(control.killed())

    def test_it_is_not_the_stop_no_run_is_flagged(self):
        control.kill("operator", "drill")
        key = control.run_key("s-kill", 1)
        self.assertFalse(control.stopped(key))
        self.assertIsNone(control.state(key))
        self.assertEqual(control.flags(), [])

    def test_a_pull_from_another_process_is_seen_without_a_restart(self):
        """As a shell command pulls it while the app runs: the running process reads it on its next call."""
        self.assertFalse(control.killed())
        subprocess.run([sys.executable, "-c", "from agent import control; control.kill('shell', 'wedged app')"],
                       cwd=ROOT, env=dict(os.environ), check=True)
        self.assertTrue(control.killed())
        self.assertEqual(control.kill_state()["who"], "shell")

    def test_a_sandbox_reset_clears_it_as_it_clears_the_stop(self):
        control.kill("operator", "drill")
        control.reset()
        self.assertFalse(control.killed())
