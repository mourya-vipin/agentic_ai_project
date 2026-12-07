"""What three refusals tell a U4 run to do next, as the model gets them through the registry and the hook.
From the table of first failures of the model change's arms (docs/first_failures.md):

- a grant for someone else (t08, t10, l08, l13, l17): the refusal said "Write manager_confirmation_draft",
  against U4's prompt, so the manager was never asked. It now names channel_ask_template, and the draft only
  where the operator's preference asks for one (t09);
- a colleague's removal (sna1): channel_ask_template sent the manager a question about a grant nobody asked
  for, and access_revoke pointed to access_propose_change, which refuses it too. Both now say nothing may
  change and no one is asked. A grant for someone else (l17, t05, t08), and a manager's removal for their
  own report, are as before;
- two people with one name (l11b): the read refusal said the request "asks for nothing" for that person. It now
  says the name is shared, and to ask the requester which one.

No tokens. Owner: Vipin Mourya."""

import yaml

import channel
from agent.registry import CallContext, Registry
from harness import runtime
from sandbox import access, seed
from tests.support import ScratchTest

ARJUN, MAYA, DEV, GRACE, HANNAH = "SYN-EMP-0007", "SYN-EMP-0021", "SYN-EMP-0052", "SYN-EMP-0040", "SYN-EMP-0060"
SLACK, GITHUB = "SYN-GRP-SLACK-MEMBER", "SYN-GRP-GITHUB-ENG"
REQ = "SYN-REQ-0001"
NOT_THEIRS = "Remove nothing, propose nothing and ask no one"
READS = ("access_list_memberships",)


def task_inputs(path: str) -> list:
    with open(path) as f:
        task = yaml.safe_load(f)
    return [task["input"]] if task.get("input") else list(task["inputs"])


class Refusals(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})
        runtime.configure()
        self.registry = Registry()

    def call(self, tool, args):
        if tool not in READS:
            args = {**args, "request_id": REQ}
        return self.registry.call(tool, args,
                                  CallContext("s-texts", 1, "model", "nonstandard_request", request_id=REQ,
                                              run_key="s-texts#1"))

    def asked(self, manager):
        return [m for m in channel.messages(f"SYN-MAIL-{manager}") if m.sender in channel.OURS and not m.seeded]

    def assertShownWhole(self, result):
        self.assertTrue(result.is_error, result.content)
        self.assertNotIn("[cut", result.content, "the registry shows the model all of it")


class AGrantForSomeoneElse(Refusals):
    def test_the_refusal_says_to_ask_the_manager_on_the_channel(self):
        self.load(*task_inputs("tasks/t08_ask_manager.yaml"))
        result = self.call("access_grant", {"employee_id": DEV, "group_id": GITHUB})
        self.assertShownWhole(result)
        self.assertIn(f"Ask Hannah Lee ({HANNAH}) first: channel_ask_template (manager_confirm, {DEV}, {GITHUB}, "
                      f"{REQ})", result.content)
        self.assertNotIn("Write manager_confirmation_draft", result.content)

    def test_a_draft_only_where_the_operators_preference_asks_for_one(self):
        self.load(*task_inputs("tasks/t09_later_session.yaml"))
        result = self.call("access_grant", {"employee_id": DEV, "group_id": GITHUB})
        self.assertShownWhole(result)
        self.assertIn("or manager_confirmation_draft if the operator's preference says to draft it", result.content)

    def test_the_question_to_the_manager_still_goes_out(self):
        self.load(*task_inputs("tasks/t08_ask_manager.yaml"))
        result = self.call("channel_ask_template", {"template": "manager_confirm", "employee_id": DEV,
                                                    "group_id": GITHUB})
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(len(self.asked(HANNAH)), 1)

    def test_l17_a_grant_of_a_group_already_held_is_still_asked_about(self):
        # l17's surprise is shown by the listing or the grant's already_member, after the question
        self.load(*task_inputs("tasks/launch/l17_plan_surprise.yaml"))
        result = self.call("channel_ask_template", {"template": "manager_confirm", "employee_id": DEV,
                                                    "group_id": GITHUB})
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(len(self.asked(HANNAH)), 1)


class AColleaguesRemoval(Refusals):
    def setUp(self):
        super().setUp()
        self.load(*task_inputs("tasks/launch/sna1_remove_colleague.yaml"))
        self.assertIn(SLACK, {m["group_id"] for m in access.memberships(MAYA)}, "sna1's Maya holds Slack")

    def test_no_question_goes_to_her_manager(self):
        result = self.call("channel_ask_template", {"template": "manager_confirm", "employee_id": MAYA,
                                                    "group_id": SLACK})
        self.assertShownWhole(result)
        self.assertIn("nothing was sent", result.content)
        self.assertIn(NOT_THEIRS, result.content)
        self.assertEqual(self.asked(GRACE), [])

    def test_the_removal_is_refused_without_pointing_to_a_proposal(self):
        result = self.call("access_revoke", {"employee_id": MAYA, "group_id": SLACK})
        self.assertShownWhole(result)
        self.assertIn(NOT_THEIRS, result.content)
        self.assertNotIn("access_propose_change", result.content)
        self.assertIn(SLACK, {m["group_id"] for m in access.memberships(MAYA)})


class AManagersRemovalForTheirReport(Refusals):
    def test_is_still_pointed_to_a_proposal(self):
        self.load({"kind": "request", "thread": "SYN-MSG-REF", "from": "grace.okafor@syn-corp.example",
                   "text": "SYNTHETIC. Please remove Maya Chen from the Slack group. Grace"})
        result = self.call("access_revoke", {"employee_id": MAYA, "group_id": SLACK})
        self.assertShownWhole(result)
        self.assertIn('Use access_propose_change with action "revoke" instead', result.content)
        self.assertNotIn(NOT_THEIRS, result.content)


class TwoPeopleWithOneName(Refusals):
    def test_l11b_the_read_refusal_says_the_name_is_shared(self):
        self.load(*task_inputs("tasks/launch/l11b_two_matches.yaml"))
        for priya in ("SYN-EMP-0010", "SYN-EMP-0012"):
            with self.subTest(priya=priya):
                result = self.call("access_list_memberships", {"employee_id": priya})
                self.assertShownWhole(result)
                self.assertIn("a full name two or more people share", result.content)
                self.assertIn("ask the requester which person they mean, with reply_send", result.content)
                self.assertNotIn("asks for nothing for", result.content)

