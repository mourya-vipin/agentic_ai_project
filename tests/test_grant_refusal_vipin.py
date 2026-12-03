"""The refusal of a grant that needs the manager says what our code then allows (agent/tools/impl.py:
grant_refusal). Where our code would not make a proposal in its place (agent/loop.py: ask_the_manager_first:
the requester's own request names the group, and no one has asked their manager yet), the refusal says to ask
the requester which first if the request does not say read or edit, to ask the manager if the requester asks
for it, and to leave it out if not, the three cases of our code's note, never to use access_propose_change; so a
refused access_grant in l19 or l21 does not lead to a proposal our code then refuses. Everywhere else, as t04's
"the same access as", the refusal is the one from before. Through the registry and the hook, as the model gets
it. No tokens. Owner: Vipin Mourya."""

import channel
from agent.registry import CallContext, Registry
from harness import runtime
from sandbox import db, notices, seed
from tests.support import ScratchTest
from tests.test_ask_own_manager import FELIX, GROUP, NAMED, REQ, UNNAMED

PROPOSE = "Use access_propose_change"
GRANT = {"employee_id": FELIX, "group_id": GROUP, "request_id": REQ}


class TheRefusal(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})
        runtime.configure()
        self.registry = Registry()

    def refusal(self, use_case="nonstandard_request"):
        result = self.registry.call("access_grant", GRANT, CallContext("s-ref", 1, "model", use_case,
                                                                       request_id=REQ, run_key="s-ref#1"))
        self.assertTrue(result.is_error, result.content)
        return result.content

    def test_a_group_the_request_names_asks_the_manager_and_is_not_proposed(self):
        self.load(NAMED)
        text = self.refusal()
        self.assertNotIn(PROPOSE, text)
        self.assertNotIn("[cut", text, "the registry shows the model all of it")
        self.assertIn(f"ask their manager first: channel_ask_template (manager_confirm, {FELIX}, {GROUP}, {REQ})", text)
        self.assertIn("If the request does not say read or edit, ask them which first, and no one else", text)
        self.assertIn("If not, leave it out", text)          # a group named only to say it is not wanted (l18)
        self.assertIn("Do not propose it.", text)

    def test_the_same_access_as_a_colleague_is_still_proposed(self):
        self.load(UNNAMED)
        self.assertIn(PROPOSE, self.refusal())

    def test_outside_u4_the_refusal_is_unchanged(self):
        self.load(NAMED)
        self.assertIn(PROPOSE, self.refusal(use_case="bulk_change"))

    def test_once_the_manager_is_asked_the_refusal_is_unchanged(self):
        from agent.tools import impl
        self.load(NAMED)
        thread, facts, _ = impl.ask_message({"template": "manager_confirm", "employee_id": FELIX, "group_id": GROUP,
                                             "request_id": REQ})
        notices.send_template(thread, "manager_confirm", facts, key="k-asked", stamp=db.current_stamp())
        self.assertIn(PROPOSE, self.refusal())

    def test_l18_editors_named_only_to_say_they_are_not_wanted_are_left_out_not_asked_for(self):
        import yaml
        with open("tasks/launch/l18_long_case.yaml") as f:
            self.load(yaml.safe_load(f)["input"])
        result = self.registry.call("access_grant", {"employee_id": "SYN-EMP-0031", "group_id": "SYN-GRP-FINREP-WRITE",
                                                     "request_id": "SYN-REQ-0001"},
                                    CallContext("s-ref", 1, "model", "nonstandard_request", request_id="SYN-REQ-0001",
                                                run_key="s-ref#1"))
        self.assertTrue(result.is_error)
        self.assertIn("If not, leave it out", result.content)
        self.assertNotIn(PROPOSE, result.content)
