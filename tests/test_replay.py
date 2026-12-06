"""The replay from recorded model replies (agent/ops/replay.py): the game day's second way to reproduce a fault,
with no model called (Vipin Mourya's and Shruti Tewaney's point before round 1). Owner: Aman Panigrahi. No tokens.

    the replies    a trace's model replies are read back in order; a model_call line with no content cannot be
    the backend    Recorded gives them back one per call, and stops (Diverged) past the last one; a compaction
                   call gets the compaction's recorded reply, and no other call gets one
    the compare    the first tool call that differs (tool, arguments, error or result), a call only one run
                   made, and the endings; a message's row counter is not a difference
    end to end     a run on a scripted model, replayed on Recorded, makes the same calls and ends the same; the
                   same replies on a changed sandbox show the first result that differs
"""

import json
import os
from unittest import mock

from agent.ops import replay
from harness.trace import read_trace
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

L21 = "launch/l21_stale_memory"


def write_trace(path, lines):
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    return path


def call(content, **kw):
    return {"type": "model_call", "step": 1, "content": content, "stop_reason": kw.get("stop", "end_turn"),
            "model": "gpt-4.1-mini", "usage": {"input_tokens": 10, "output_tokens": 2}}


class TheBackend(ScratchTest):
    def test_the_replies_come_back_in_order_and_then_it_stops(self):
        trace = write_trace(self.tmp / "t.jsonl", [call([{"type": "text", "text": "one"}]), {"type": "tool_call"},
                                                   call([{"type": "text", "text": "two"}])])
        with mock.patch.dict(os.environ, {replay.TRACE_ENV: str(trace)}):
            backend = replay.Recorded()
        first = backend.create(system="s", messages=[], tools=[])
        second = backend.create(system="s", messages=[], tools=[])
        self.assertEqual((first[0][0]["text"], second[0][0]["text"]), ("one", "two"))
        self.assertEqual((first[2], first[3].input_tokens), ("gpt-4.1-mini", 10))
        with self.assertRaises(replay.Diverged):
            backend.create(system="s", messages=[], tools=[])

    def test_a_compaction_call_gets_the_compaction_reply_and_no_other(self):
        compaction = {**call([{"type": "text", "text": "the summary"}]), "purpose": "compaction"}
        trace = write_trace(self.tmp / "t.jsonl", [compaction, call([{"type": "text", "text": "next"}])])
        with mock.patch.dict(os.environ, {replay.TRACE_ENV: str(trace)}):
            backend = replay.Recorded()
        got = backend.create(system=replay.COMPACTION + " of an IT access desk agent's work", messages=[], tools=[])
        self.assertEqual(got[0][0]["text"], "the summary")
        with self.assertRaises(replay.Diverged) as caught:    # a second compaction, with no reply for it
            backend.create(system=replay.COMPACTION + " again", messages=[], tools=[])
        self.assertIn("no compaction reply", str(caught.exception))

    def test_a_compaction_reply_is_never_given_to_another_call(self):
        compaction = {**call([{"type": "text", "text": "the summary"}]), "purpose": "compaction"}
        trace = write_trace(self.tmp / "t.jsonl", [compaction])
        with mock.patch.dict(os.environ, {replay.TRACE_ENV: str(trace)}):
            backend = replay.Recorded()
        with self.assertRaises(replay.Diverged) as caught:
            backend.create(system="You work the IT access desk", messages=[], tools=[])
        self.assertIn("did not compact here", str(caught.exception))

    def test_a_trace_without_replies_cannot_be_replayed(self):
        trace = write_trace(self.tmp / "t.jsonl", [{"type": "model_call", "step": 0, "model": "m"}])
        with self.assertRaises(ValueError):
            replay.recorded_replies(trace)

    def test_no_trace_named(self):
        with mock.patch.dict(os.environ, {replay.TRACE_ENV: ""}), self.assertRaises(RuntimeError):
            replay.Recorded()


class TheCompare(ScratchTest):
    def tool(self, name, output="{}", **kw):
        return {"type": "tool_call", "name": name, "input": kw.get("input", {}), "is_error": kw.get("error", False),
                "output": output}

    def test_the_same(self):
        lines = [self.tool("requests_get"), {"type": "end", "terminal_reason": "done"}]
        self.assertEqual(replay.compare(lines, lines), [])

    def test_the_first_result_that_differs(self):
        a = [self.tool("requests_get", '{"status": "new"}'), self.tool("access_grant")]
        b = [self.tool("requests_get", '{"status": "refused"}'), self.tool("access_revoke")]
        (found,) = replay.compare(a, b)
        self.assertIn("tool call 1 (requests_get): differs in output", found)

    def test_a_counter_is_not_a_difference_and_any_other_value_is(self):
        # game day round 1, finding 6: 4a4a replayed alone differed only in a notice's message_id (11 against 10)
        a = [self.tool("notice_send", '{"status": "sent", "message_id": 10}')]
        self.assertEqual(replay.compare(a, [self.tool("notice_send", '{"message_id": 11, "status": "sent"}')]), [])
        (found,) = replay.compare(a, [self.tool("notice_send", '{"status": "failed", "message_id": 11}')])
        self.assertIn("tool call 1 (notice_send): differs in output", found)
        self.assertEqual(replay.compare([self.tool("x", "not json")], [self.tool("x", "not json")]), [])

    def test_a_call_only_one_run_made_and_the_endings(self):
        a = [self.tool("requests_get"), self.tool("access_grant"), {"type": "end", "terminal_reason": "done"}]
        b = [self.tool("requests_get"), {"type": "end", "terminal_reason": "step_limit"}]
        found = replay.compare(a, b)
        self.assertIn("tool call 2 (access_grant): only in the recorded run", found[0])
        self.assertIn("the endings differ", found[1])


class EndToEnd(TaskRunTest):
    def replayed(self, recorded_trace, **seed):
        with mock.patch.dict(os.environ, {replay.TRACE_ENV: str(recorded_trace)}):
            self.run_on(L21, replay.BACKEND, **seed)
        return self.lines

    def test_a_run_replayed_on_its_recorded_replies_makes_the_same_calls(self):
        self.run_on(L21, "AsksTheDirectorysManager")
        recorded = list((self.tmp / "results").rglob(f"{self.record['run_id']}.trace.jsonl"))[0]
        first = read_trace(recorded)
        self.assertTrue(any(x["type"] == "tool_call" for x in first))
        again = self.replayed(recorded)
        self.assertEqual(replay.compare(first, again), [])
        self.assertTrue(self.record["passed"], self.record["check"]["reason"])

    def test_a_changed_environment_shows_as_the_first_result_that_differs(self):
        self.run_on(L21, "AsksTheDirectorysManager")
        recorded = list((self.tmp / "results").rglob(f"{self.record['run_id']}.trace.jsonl"))[0]
        first = read_trace(recorded)
        from sandbox import db, seed
        real = seed.seed

        def planted(*args, **kwargs):    # a planted fault in the sandbox's data, by its shape: a changed manager
            out = real(*args, **kwargs)
            with db.connect() as conn:
                conn.execute("UPDATE employees SET manager_id = 'SYN-EMP-0040' WHERE id = 'SYN-EMP-0120'")
            return out

        with mock.patch.object(seed, "seed", side_effect=planted):
            again = self.replayed(recorded)
        found = replay.compare(first, again)
        self.assertTrue(found, "the fault shows")
        self.assertIn("differs in output", found[0])


class TheDivergence(ScratchTest):
    """Game day round 2, finding 7: run as `python -m agent.ops.replay`, the module is __main__, and the backend's
    Diverged (agent.ops.replay's) is another class, so the replay ended in a traceback."""

    def test_run_as_main_it_stops_with_its_line_and_names_its_folder(self):
        import contextlib
        import importlib.util
        import io
        spec = importlib.util.spec_from_file_location("replay_as_main", replay.__file__)
        as_main = importlib.util.module_from_spec(spec)
        import sys
        sys.modules["replay_as_main"] = as_main              # dataclasses look their module up while it loads
        self.addCleanup(sys.modules.pop, "replay_as_main", None)
        spec.loader.exec_module(as_main)                     # a second copy, as python -m makes
        self.assertIsNot(as_main.Diverged, replay.Diverged)
        trace = write_trace(self.tmp / "s-diverges.jsonl", [
            {"type": "session_start", "session_id": "s-diverges"},
            {"type": "operator", "text": "Please handle the new access requests."}])
        out = io.StringIO()
        with mock.patch("agent.service.operator_turn",
                        side_effect=replay.Diverged("model call 10: the recorded trace has 9 replies")), \
                contextlib.redirect_stdout(out):
            code = as_main.main(["session", str(trace)])
        printed = out.getvalue()
        self.assertEqual(code, 1)
        self.assertTrue(printed.startswith("replaying in "), printed)
        self.assertIn("diverged: model call 10: the recorded trace has 9 replies", printed)
        self.assertIn("the lines above come before it", printed)
