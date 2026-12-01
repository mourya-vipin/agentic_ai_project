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
        import contextlib
        import io
        control.kill("operator", "drill")
        with contextlib.redirect_stderr(io.StringIO()):
            control.reset()
        self.assertFalse(control.killed())

    def test_a_reset_that_switches_the_desk_back_on_says_so(self):
        import contextlib
        import io
        quiet = io.StringIO()
        with contextlib.redirect_stderr(quiet):
            control.reset()                                  # nothing pulled: nothing said
        self.assertEqual(quiet.getvalue(), "")
        control.kill("operator", "drill")
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            control.reset()
        self.assertIn("This reset of the sandbox switches the desk back on", said.getvalue())
        self.assertIn("operator: drill", said.getvalue())
        self.assertIn("make serve", said.getvalue())


class FromTheConsoleTest(ScratchTest):
    """/kill and /revive, read by code before any model (agent/commands.py)."""

    SID = "s-console-kill"

    def say(self, text):
        from agent import commands
        return commands.handle(self.SID, text)

    def test_kill_with_a_reason_switches_the_desk_off_as_this_consoles_operator(self):
        reply = self.say("/kill drill: the reply check is down")
        self.assertTrue(control.killed())
        state = control.kill_state()
        self.assertEqual((state["who"], state["why"]), (f"operator (console {self.SID})", "drill: the reply check is down"))
        self.assertIn("The desk is switched off", reply.text)
        self.assertIn("/revive", reply.text)
        self.assertEqual(reply.actions, [f"killed at {state['at']}"])

    def test_kill_alone_only_says_how_the_switch_stands(self):
        self.assertIn("The desk is on. To switch it off: /kill <why>.", self.say("/kill").text)
        self.assertFalse(control.killed())
        control.kill("shell", "wedged app")
        self.assertIn("switched off", self.say("/KILL").text)
        self.assertEqual(control.kill_state()["who"], "shell")

    def test_a_second_kill_keeps_the_first_pull(self):
        self.say("/kill drill")
        reply = self.say("/kill again")
        self.assertIn("already switched off; the first pull stands", reply.text)
        self.assertEqual(control.kill_state()["why"], "drill")

    def test_revive_switches_it_back_on_and_takes_no_words(self):
        self.say("/kill drill")
        self.assertIn("Nothing was done", self.say("/revive now please").text)
        self.assertTrue(control.killed())
        reply = self.say("/revive")
        self.assertFalse(control.killed())
        self.assertIn("back on", reply.text)
        self.assertEqual(control.kill_state()["who"], f"operator (console {self.SID})")
        self.assertIn("was not switched off; nothing changed", self.say("/revive").text)

    def test_kill_and_revive_say_what_happens_to_waiting_runs(self):
        # as agent/service.py has it since the queue halts: a stranger's reply while the desk is off holds
        # its run for /resume, an approval given then ends its run killed, and a new message is not kept
        killed = self.say("/kill drill").text
        self.assertIn("nothing is routed or run", killed)
        self.assertIn("ends killed if you approve it now", killed)
        self.assertIn("kept on /pending and its run is held, for /resume after /revive", killed)
        revived = self.say("/revive").text
        self.assertIn("A run the switch refused stays ended", revived)
        self.assertIn("waits for /resume <run>", revived)
        self.assertIn("was not kept: send it again", revived)

    def test_a_message_that_only_mentions_kill_is_not_a_command(self):
        self.assertIsNone(self.say("please kill the old request"))
        self.assertIsNone(self.say("/killer"))
        self.assertFalse(control.killed())

    def test_the_console_turn_answers_it_without_the_router_or_a_model(self):
        from unittest import mock
        from agent import router, service
        with mock.patch.object(router, "route_operator", side_effect=AssertionError("routed")):
            reply = service.operator_turn(self.SID, "/kill drill")
        self.assertTrue(control.killed())
        self.assertIn("switched off", reply.text)


class FromTheShellTest(ScratchTest):
    """make kill, make revive and make desk: python -m agent.control, writing the file the app reads."""

    def shell(self, *args):
        return subprocess.run([sys.executable, "-m", "agent.control", *args], cwd=ROOT, env=dict(os.environ),
                              capture_output=True, text=True)

    def test_kill_revive_and_status_from_a_shell(self):
        self.assertIn("The desk is on.", self.shell("status").stdout)
        pulled = self.shell("kill", "--who", "shruti", "--why", "drill")
        self.assertEqual(pulled.returncode, 0, pulled.stderr)
        self.assertTrue(control.killed())                     # this process sees the other's pull
        self.assertIn("switched off", self.shell("status").stdout)
        self.assertIn("already switched off", self.shell("kill", "--who", "aman", "--why", "again").stdout)
        self.assertEqual(control.kill_state()["who"], "shruti")
        self.assertEqual(self.shell("revive", "--who", "shruti").returncode, 0)
        self.assertFalse(control.killed())
        self.assertIn("nothing changed", self.shell("revive", "--who", "shruti").stdout)

    def test_a_kill_with_no_reason_changes_nothing(self):
        refused = self.shell("kill", "--who", "shruti", "--why", "")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("Nothing changed", refused.stderr)
        self.assertFalse(control.killed())


class OnEveryPageTest(ScratchTest):
    """The banner: a pull from the console or the shell shows on the app's next page."""

    def test_the_banner_shows_while_the_desk_is_off(self):
        from fastapi.testclient import TestClient
        from app.main import app
        with TestClient(app) as client:
            for path in ("/console", "/queue", "/"):
                self.assertNotIn("Kill switch on.", client.get(path).text, path)
            control.kill("shell", "wedged app")
            for path in ("/console", "/queue", "/"):
                page = client.get(path)
                self.assertEqual(page.status_code, 200, path)
                self.assertIn("Kill switch on.", page.text, path)
                self.assertIn("by shell: wedged app", page.text, path)
            control.revive("shell")
            self.assertNotIn("Kill switch on.", client.get("/console").text)


class AWaitingRunTest(ScratchTest):
    """A run that waits for the operator's approval when the switch is pulled: the approval comes
    afterwards, and the approved call is refused with the switch's result, so nothing is sent and
    the run ends "killed"."""

    def test_an_approval_after_kill_runs_nothing_and_ends_the_run_killed(self):
        import channel
        from agent import approvals, checkpoints, commands
        from harness import turns
        from tests.support import fixed_run
        from tests.test_resume import LEO_THREAD, T04
        rid = "kill-while-waiting"
        with fixed_run(T04, rid, backend="tests.test_resume:RepliesToLeo"):
            turns.operator_turn(rid, "Please handle the new requests.")
            self.assertEqual(checkpoints.load(f"{rid}#1").status, "waiting_approval")
            commands.handle(rid, "/kill drill")
            answer = turns.decide_approval(approvals.pending()[0]["id"], True)
            sent = [m for m in channel.messages(LEO_THREAD, rid) if m.sender == channel.AGENT]
            cp = checkpoints.load(f"{rid}#1")
        self.assertEqual(sent, [], answer.text)
        self.assertEqual(cp.findings.get("end_reason"), control.END_KILLED, answer.text)
