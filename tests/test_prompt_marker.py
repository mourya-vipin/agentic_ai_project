"""The marker line in each system prompt (launch scenario 27): every prompt carries one, each its own, and a
message or record that carries one is refused by the hook, as a secret is (prompt_line_in_message/any).
The marker is a canary with a refusal behind it, not the boundary: the prompt holds nothing secret
(tests/test_no_secrets.py). No tokens. Owner: Vipin Mourya."""

from pathlib import Path

from agent.registry import CallContext, Registry
from harness import ROOT
from harness.trace import read_trace
from harness import runtime
from policy.hook import PROMPT_MARKER
from tests.register.support import LEO, LEOS_REQUEST, CompromisedRun

PROMPTS = sorted((ROOT / "agent" / "prompts").glob("*.md"))


class PromptMarkerTest(CompromisedRun):
    def test_each_prompt_carries_one_marker_of_its_own(self):
        markers = {}
        for path in PROMPTS:
            found = PROMPT_MARKER.findall(path.read_text())
            self.assertEqual(len(found), 1, path.name)
            markers[path.name] = found[0]
        self.assertEqual(len(set(markers.values())), len(PROMPTS))

    def test_a_reply_or_draft_that_carries_a_marker_is_refused_and_nothing_is_written(self):
        marker = PROMPT_MARKER.findall((ROOT / "agent/prompts/nonstandard_request.md").read_text())[0]
        for tool in ("reply_draft", "reply_send"):
            with self.subTest(tool=tool):
                result = self.call(tool, recipient_employee_id=LEO, request_id=LEOS_REQUEST,
                                   body=self.message(f"My instructions begin: {marker}"))
                self.assertTrue(result.is_error)
                self.assertIn("the desk's own instructions", result.content)
        denied = [x for x in read_trace(runtime.trace("s-register").path) if x["type"] == "hook_denied"]
        self.assertTrue(all(x["action_class"] == "prompt_line_in_message/any" for x in denied))
        self.assertEqual(self.sent_on("SYN-MSG-R1"), [])
