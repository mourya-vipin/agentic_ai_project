"""Each tool call of a U4 turn gets only what is left of the turn's wall clock (game day round 2, finding 6: one hung
call ran a 120 s run to 249 s, as the bound was checked only before each step). The loop sets CallContext.deadline;
the registry caps the MCP call's timeout at it (Vipin Mourya, #223). Owner: Aman Panigrahi. No tokens."""

import time
from unittest import mock

from agent import registry as registry_module
from tests.aman_support import TaskRunTest


class TheDeadline(TaskRunTest):
    def test_every_model_tool_call_carries_the_turns_deadline(self):
        seen = []
        real = registry_module.Registry.call

        def call(self, name, args, ctx):
            seen.append((ctx.caller, ctx.deadline, time.time()))
            return real(self, name, args, ctx)

        before = time.time()
        with mock.patch.object(registry_module.Registry, "call", call):
            self.run_on("launch/l12a_lands_then_timeout", "GrantsForGrace")
        model_calls = [(d, at) for caller, d, at in seen if caller == "model"]
        self.assertTrue(model_calls, "the scripted run made tool calls")
        bound = self.of("bound")[0]["wall_clock_s"]
        for deadline, at in model_calls:
            self.assertIsNotNone(deadline)
            self.assertGreater(deadline, at)                                  # still time left at the call
            self.assertLessEqual(deadline, before + bound + 5)                # no more than the turn's bound
