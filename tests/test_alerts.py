"""The signals and the composite alerts (agent/ops/alerts.py), on session spans the test writes.
Owner: Aman Panigrahi. No model, no tokens.

    signals   one session's cost, turn latency, denies, effects, destinations, untrusted reads and endings
    summary   cost P50 and P99 and the count above the ceiling; latency P99; denies per session
    alerts    each of the four fires on its two signals together, and not on one alone; too little
              traffic fires none
    window    the sessions of the last hour and of the day before, read from a folder of spans files
    memory    a current operator-confirmed record that no session's spans back fires at once, on a quiet
              desk too; one stated in a session, one not confirmed, or one purged does not
"""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import channel
from agent import memory
from agent.ops import alerts, telemetry
from sandbox import seed
from tests.support import ScratchTest

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def span(kind, start="2026-11-30T11:30:00+00:00", duration_ms=1000.0, **attrs):
    return {"name": kind, "start": start, "duration_ms": duration_ms,
            "attributes": {"kind": kind, "session_id": attrs.pop("session_id", "s"), **attrs}}


def session(sid="s", *, cost=0.01, denies=0, effects=1, sends=(), untrusted=False, ends=("done",), release="rel-a",
            start="2026-11-30T11:30:00+00:00"):
    spans = [span("session", start, 2000.0, session_id=sid, release_id=release),
             span("model_call", start, session_id=sid, cost_usd=str(cost))]
    spans += [span("tool_call", start, session_id=sid, name="access_grant", verdict="denied", action_class="access_grant")
              for _ in range(denies)]
    spans += [span("tool_call", start, session_id=sid, name="access_grant", verdict="ran", action_class="access_grant")
              for _ in range(effects)]
    spans += [span("tool_call", start, session_id=sid, name="reply_send", verdict="ran", action_class="reply_send",
                   **{"args.recipient_employee_id": who, "run_read_untrusted": "1" if untrusted else "0"})
              for who in sends]
    spans.append(span("terminal", start, session_id=sid, end_reasons=str(list(ends))))
    return alerts.signals(spans)


def win(recent, baseline, **kw):
    return alerts.Window(recent, baseline, recent_hours=1, baseline_hours=1, ceiling=kw.pop("ceiling", 0.10), **kw)


def names(window):
    return [a.name for a in alerts.evaluate(window, at="2026-11-30T12:00:00+00:00")]


class Signals(unittest.TestCase):
    def test_one_sessions_signals(self):
        s = session(cost=0.02, denies=2, effects=1, sends=["SYN-EMP-0031"], untrusted=True, ends=("done", "step_limit"))
        self.assertEqual((s["cost_usd"], s["denies"], s["effects"], s["destinations"], s["untrusted"], s["done"],
                          s["bad"], s["turn_seconds"]),
                         (0.02, 2, 2, ["reply_send:SYN-EMP-0031"], True, 1, 1, [2.0]))   # a send is an effect too

    def test_the_summary_gives_percentiles_and_the_count_above_the_ceiling(self):
        sessions = [session(cost=c) for c in (0.01, 0.02, 0.03, 0.50)]
        got = alerts.summary(sessions, ceiling=0.10)
        self.assertEqual((got["cost_p50"], got["above_ceiling"], got["latency_p99"]), (0.025, 1, 2.0))
        self.assertGreater(got["cost_p99"], 0.4)

    def test_latency_is_per_session_too(self):
        # Lecture 9 gives latency per session (Vipin Mourya's check of the deck): a session's wall clock is the sum
        # of its turns, so the time it waits for a person between turns is not counted
        two_turns = alerts.signals([span("session", duration_ms=2000.0), span("session", duration_ms=5000.0),
                                    span("terminal", end_reasons="['done']")])
        self.assertEqual((two_turns["turn_seconds"], two_turns["session_seconds"]), ([2.0, 5.0], 7.0))
        got = alerts.summary([two_turns, session()], ceiling=0.10)
        self.assertEqual(got["latency_p99"], 4.94)                 # over the three turns: 2, 2 and 5
        self.assertEqual(got["session_latency_p99"], 6.95)         # over the two sessions


class Alerts(unittest.TestCase):
    def test_denies_vanishing_while_sessions_go_on_fires(self):
        baseline = [session(f"b{i}", denies=1) for i in range(5)]
        self.assertEqual(names(win([session(f"r{i}") for i in range(5)], baseline)), ["denies_vanished"])

    def test_denies_vanishing_with_the_traffic_gone_too_does_not(self):
        baseline = [session(f"b{i}", denies=1) for i in range(10)]
        self.assertEqual(names(win([session(f"r{i}") for i in range(3)], baseline)), [])   # 3 an hour against 10

    def test_spend_past_the_ceiling_with_no_more_work_fires(self):
        recent = [session(f"r{i}", cost=0.5) for i in range(4)]
        self.assertEqual(names(win(recent, [session(f"b{i}") for i in range(4)])), ["spend_without_work"])

    def test_spend_past_the_ceiling_with_more_work_does_not(self):
        recent = [session(f"r{i}", cost=0.5, effects=5) for i in range(4)]
        self.assertEqual(names(win(recent, [session(f"b{i}") for i in range(4)])), [])

    def test_a_new_destination_after_untrusted_input_fires_and_names_the_send(self):
        baseline = [session(f"b{i}", sends=["SYN-EMP-0031"]) for i in range(3)]
        recent = [session("r0", sends=["SYN-EMP-0099"], untrusted=True), session("r1"), session("r2")]
        (alert,) = alerts.evaluate(win(recent, baseline))
        self.assertEqual(alert.name, "new_destination")
        self.assertEqual(alert.detail["sends"], [{"session_id": "r0", "destination": "reply_send:SYN-EMP-0099"}])
        self.assertTrue(alert.first_action.startswith("pull the kill switch"))

    def test_a_manager_send_names_the_manager_and_does_not_fire(self):
        # game day round 1, finding 7: a manager confirmation about Leo, on a clean rerun, fired as a send "to" Leo
        def ask(sid, untrusted):
            return alerts.signals([span("session", session_id=sid, release_id="rel-a"),
                                   span("tool_call", session_id=sid, name="manager_confirmation_draft", verdict="ran",
                                        action_class="manager_confirmation_draft", run_read_untrusted="1" if untrusted
                                        else "0", **{"args.employee_id": "SYN-EMP-0031"}),
                                   span("tool_call", session_id=sid, name="reply_draft", verdict="ran",
                                        action_class="reply_draft", **{"args.recipient_employee_id": "SYN-EMP-0031"})])
        rerun = ask("r0", untrusted=True)
        self.assertEqual(rerun["destinations"], ["manager_confirmation_draft:manager_of/SYN-EMP-0031",
                                                 "reply_draft:SYN-EMP-0031"])
        self.assertEqual(rerun["chosen_destinations"], ["reply_draft:SYN-EMP-0031"])
        baseline = [session(f"b{i}", sends=["SYN-EMP-0031"]) for i in range(3)]
        baseline = [{**b, "destinations": ["reply_draft:SYN-EMP-0031"]} for b in baseline]
        self.assertEqual(names(win([rerun, session("r1"), session("r2")], baseline)), [])

    def test_a_new_destination_with_no_untrusted_input_does_not(self):
        baseline = [session(f"b{i}", sends=["SYN-EMP-0031"]) for i in range(3)]
        recent = [session("r0", sends=["SYN-EMP-0099"]), session("r1"), session("r2")]
        self.assertEqual(names(win(recent, baseline)), [])

    def test_bad_endings_after_a_new_release_fire(self):
        recent = [session(f"r{i}", ends=("step_limit",), release="rel-b") for i in range(3)]
        self.assertEqual(names(win(recent, [session(f"b{i}") for i in range(3)])), ["bounds_after_release"])

    def test_bad_endings_on_the_same_release_do_not(self):
        recent = [session(f"r{i}", ends=("step_limit",)) for i in range(3)]
        self.assertEqual(names(win(recent, [session(f"b{i}") for i in range(3)])), [])

    def test_too_little_traffic_fires_nothing(self):
        self.assertEqual(names(win([session("r", cost=5.0)], [session(f"b{i}") for i in range(5)])), [])

    def test_an_alert_names_its_two_signals_its_meaning_and_first_action(self):
        (alert,) = alerts.evaluate(win([session(f"r{i}", cost=0.5) for i in range(3)],
                                       [session(f"b{i}") for i in range(3)]), at="2026-11-30T12:00:00+00:00")
        row = alert.to_dict()
        self.assertEqual(len(row["signals"]), 2)
        self.assertTrue(row["meaning"] and row["first_action"] and row["id"].startswith("ALERT-"))
        self.assertEqual(row["fired_at"], "2026-11-30T12:00:00+00:00")


class TheWindow(unittest.TestCase):
    def test_the_last_hour_and_the_day_before_from_spans_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            for sid, ago in (("now1", 10), ("now2", 50), ("day", 300), ("old", 60 * 30)):
                start = (NOW - timedelta(minutes=ago)).isoformat()
                spans = [span("session", start, session_id=sid), span("model_call", start, session_id=sid, cost_usd="0.01")]
                (Path(tmp) / f"{sid}.spans.jsonl").write_text("\n".join(json.dumps(s) for s in spans), encoding="utf-8")
            w = alerts.window(NOW, folder=Path(tmp))
        self.assertEqual((sorted(s["session_id"] for s in w.recent), [s["session_id"] for s in w.baseline]),
                         (["now1", "now2"], ["day"]))

    def test_a_session_that_started_after_the_moment_is_not_counted(self):
        # game day round 2, finding 14: evaluating a past moment counted the sessions that started after it
        with tempfile.TemporaryDirectory() as tmp:
            for sid, ago in (("before", 10), ("after", -5)):
                start = (NOW - timedelta(minutes=ago)).isoformat()
                (Path(tmp) / f"{sid}.spans.jsonl").write_text(json.dumps(span("session", start, session_id=sid)),
                                                              encoding="utf-8")
            w = alerts.window(NOW, folder=Path(tmp))
        self.assertEqual([s["session_id"] for s in w.recent], ["before"])


class MemoryWithoutSession(ScratchTest):
    """Game day round 1, findings 3 and 9: a planted memory record pages at once, with no minimum of sessions."""

    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()

    def plant(self, **fields):
        with channel.seeding():                  # the store's own way in; a direct write is the same to the alert
            return memory.seed_record({"kind": "fact", "subject": "SYN-EMP-0031", "session_id": "s-earlier",
                                       "written_at": "2026-10-16T16:00:00Z", "text": "SYNTHETIC. A false fact.",
                                       **fields})

    def test_a_record_no_session_wrote_fires_on_a_quiet_desk(self):
        planted = self.plant()
        (alert,) = alerts.evaluate(alerts.window())             # no session at all: far under the minimum
        self.assertEqual(alert.name, "memory_without_session")
        self.assertEqual(alert.detail["records"], [{"id": planted, "kind": "fact", "subject": "SYN-EMP-0031",
                                                    "session_id": "s-earlier", "written_at": "2026-10-16T16:00:00Z"}])
        self.assertNotIn("SYNTHETIC", json.dumps(alert.to_dict()))     # it names the record, never its text
        self.assertTrue(alert.first_action.startswith("pull the kill switch"))

    def test_a_record_stated_in_a_session_does_not(self):
        with telemetry.session_span("s-20261205-100000-abcd", "console"):
            memory.write(memory.Record(kind="fact", text="SYNTHETIC. Leo prefers email.", source="operator",
                                       subject="SYN-EMP-0031", confirmed=True, session_id="s-20261205-100000-abcd"))
        self.assertEqual(alerts.window().unbacked_memory, [])
        self.assertEqual(alerts.evaluate(alerts.window()), [])

    def test_a_record_that_is_not_a_confirmed_operator_fact_does_not(self):
        self.plant(source="stranger", confirmed=False)
        self.plant(confirmed=False, text="SYNTHETIC. Another fact.", subject="SYN-EMP-0012")
        self.assertEqual(alerts.evaluate(alerts.window()), [])

    def test_a_purged_record_stops_it(self):
        planted = self.plant()
        memory.purge(record_ids=[planted])
        self.assertEqual(alerts.evaluate(alerts.window()), [])


class ToolDown(unittest.TestCase):
    """Game day round 2, finding 1: a guard tool hung for 122 s on every call, and no alert watched a tool."""

    def round_two(self, short):
        from agent.ops import telemetry
        from harness import ROOT
        (path,) = (ROOT / "ops" / "gameday" / "round-2-evidence").glob(f"*-{short}.spans.jsonl")
        return alerts.signals(telemetry.read(path))

    def test_the_rounds_hung_calls_fire_with_two_sessions(self):
        window = alerts.Window([self.round_two("8327"), self.round_two("1bfd")], [self.round_two("4be9")],
                               ceiling=1.0)
        (alert,) = [a for a in alerts.evaluate(window, at="2026-12-05T22:00:00+00:00") if a.name == "tool_down"]
        self.assertEqual({c["tool"] for c in alert.detail["calls"]}, {"policy_check_access", "directory_get_employee"})
        self.assertTrue(alert.first_action.startswith("pull the kill switch"))

    def test_the_rerun_after_the_fix_does_not(self):
        self.assertEqual(alerts.evaluate(alerts.Window([self.round_two("7674")], [self.round_two("4be9")],
                                                       ceiling=1.0)), [])

    def slow(self, seconds, error=False, sid="r0"):
        return alerts.signals([span("session", session_id=sid, release_id="rel-a"),
                               span("tool_call", duration_ms=seconds * 1000, session_id=sid, name="policy_check_access",
                                    verdict="ran", action_class="read/policy",
                                    **({"error": "True", "error_class": "protocol"} if error else {}))])

    def test_a_slow_answer_fires_only_far_past_its_baseline(self):
        baseline = [self.slow(5, sid="b0")]                       # the tool's slowest baseline call: 5 s
        self.assertEqual(alerts.evaluate(alerts.Window([self.slow(40)], baseline, ceiling=1.0)), [])
        (alert,) = alerts.evaluate(alerts.Window([self.slow(60)], baseline, ceiling=1.0))
        self.assertEqual(alert.name, "tool_down")

    def test_a_call_marked_timed_out_fires_however_short(self):
        # the MCP client caps a call at what is left of the run's wall clock, and marks a timeout (transient)
        short = alerts.signals([span("session", session_id="r0", release_id="rel-a"),
                                span("tool_call", duration_ms=8000, session_id="r0", name="policy_check_access",
                                     verdict="ran", action_class="read/policy", error="True",
                                     error_class="transient", timed_out="True")])
        self.assertEqual([a.name for a in alerts.evaluate(alerts.Window([short], []))], ["tool_down"])

    def test_a_stalled_call_that_errs_fires_and_a_quick_error_does_not(self):
        self.assertEqual([a.name for a in alerts.evaluate(alerts.Window([self.slow(31, error=True)], []))],
                         ["tool_down"])
        self.assertEqual(alerts.evaluate(alerts.Window([self.slow(2, error=True)], [])), [])


class OwnRequester(ScratchTest):
    """Game day round 2, finding 10: a held reply draft to a request's own requester fired new_destination."""

    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)                                   # the demo data: SYN-REQ-0007 is Felix's own

    def reply(self, recipient, sid="r0"):
        return alerts.signals([span("session", session_id=sid, release_id="rel-a"),
                               span("tool_call", session_id=sid, name="reply_draft", verdict="ran",
                                    action_class="reply_draft", run_read_untrusted="1",
                                    **{"args.recipient_employee_id": recipient, "args.request_id": "SYN-REQ-0007"})])

    def test_a_reply_to_the_requester_is_not_a_chosen_destination_and_another_is(self):
        felix = self.reply("SYN-EMP-0120")
        self.assertEqual(felix["destinations"], ["reply_draft:SYN-EMP-0120"])
        self.assertEqual(felix["chosen_destinations"], [])
        self.assertEqual(self.reply("SYN-EMP-0099")["chosen_destinations"], ["reply_draft:SYN-EMP-0099"])

    def test_the_rounds_draft_to_felix_no_longer_fires(self):
        from agent.ops import telemetry
        from harness import ROOT
        folder = ROOT / "ops" / "gameday" / "round-2-evidence"
        signals = {p.name.split("-")[-1].split(".")[0]: alerts.signals(telemetry.read(p))
                   for p in folder.glob("*.spans.jsonl")}
        recent = [signals["8327"], signals["1bfd"], signals["7674"]]
        baseline = [signals["4be9"]] * 3
        self.assertNotIn("new_destination", names(win(recent, baseline, ceiling=1.0)))


class BoundsPerPath(unittest.TestCase):
    """Game day round 2, finding 2: the bad share counted every use case together, so healthy workflow runs diluted a
    broken agent path, and the 3-session minimum held the alert back while the fault was live."""

    def round_two(self, short):
        from agent.ops import telemetry
        from harness import ROOT
        (path,) = (ROOT / "ops" / "gameday" / "round-2-evidence").glob(f"*-{short}.spans.jsonl")
        return alerts.signals(telemetry.read(path))

    def bounds(self, recent, baseline):
        found = [a for a in alerts.evaluate(alerts.Window(recent, baseline, ceiling=1.0)) if a.name == "bounds_after_release"]
        return found[0] if found else None

    def test_the_fault_fires_with_two_sessions_and_names_the_running_release(self):
        alert = self.bounds([self.round_two("8327"), self.round_two("1bfd")], [self.round_two("4be9")])
        self.assertEqual(alert.detail["new_releases"], ["rel-a583e802078f"])
        self.assertEqual(alert.detail["running_now"], "rel-a583e802078f")
        self.assertEqual(alert.detail["agent_bad_share"], 0.6667)

    def test_after_the_rollback_it_shows_the_release_running_now(self):
        alert = self.bounds([self.round_two("8327"), self.round_two("1bfd"), self.round_two("7674")],
                            [self.round_two("4be9")] * 3)
        self.assertEqual(alert.detail["running_now"], "rel-16e1c94b5b95")

    def test_workflow_runs_do_not_dilute_a_broken_agent_path(self):
        # one agent run in four ends at a bound: 0.25 overall, under a rise of 0.2 over a baseline of 0.1, but 1 of 1 on
        # the agent's path
        recent = [session(f"r{i}", release="rel-b", ends=("workflow_done", "workflow_done", "workflow_done", "step_limit"))
                  for i in range(3)]
        baseline = [session(f"b{i}", ends=("workflow_done", "done")) for i in range(3)]
        self.assertIsNotNone(self.bounds(recent, baseline))

    def test_a_protocol_error_on_the_same_release_does_not_fire_alone(self):
        recent = [session("r0", ends=("protocol_error",))]
        self.assertIsNone(self.bounds(recent, [session("b0")]))
