"""The spans' kind and provider, as the GenAI conventions ask (Lecture 9, slides 24 and 25; Vipin Mourya's check of
the deck against the repo). Owner: Aman Panigrahi. No model.

A model call goes out to the provider, so its span is CLIENT; every other step, and the session's turn, is
INTERNAL. A chat span carries gen_ai.provider.name, which the conventions mark Required.
"""

from unittest import mock

from agent.ops import telemetry
from harness import runtime
from harness.paths import traces_dir
from tests.support import ScratchTest


class TheKindAndTheProvider(ScratchTest):
    def turn(self, session_id="console-kind"):
        with telemetry.session_span(session_id, "console"):
            with telemetry.step("model_call", purpose="loop", model="gpt-4.1-mini"):
                pass
            with telemetry.step("tool_call", name="requests_get", args={"request_id": "SYN-REQ-0001"}):
                pass
            with telemetry.step("terminal", reason="done"):
                pass
        return {s["attributes"]["kind"]: s for s in telemetry.read(traces_dir() / f"{session_id}.spans.jsonl")}

    def test_a_model_call_is_client_and_every_other_span_internal(self):
        spans = self.turn()
        self.assertEqual(spans["model_call"]["span_kind"], "CLIENT")
        for kind in ("tool_call", "terminal", telemetry.SESSION_KIND):
            with self.subTest(kind=kind):
                self.assertEqual(spans[kind]["span_kind"], "INTERNAL")

    def test_a_chat_span_names_its_provider(self):
        with mock.patch.object(runtime, "backend_name", return_value="openai-compatible"):
            spans = self.turn("console-openai")
        self.assertEqual(spans["model_call"]["attributes"]["gen_ai.provider.name"], "openai")
        self.assertEqual(spans["model_call"]["attributes"]["gen_ai.operation.name"], "chat")
        self.assertNotIn("gen_ai.provider.name", spans["tool_call"]["attributes"])

    def test_the_provider_from_the_backend(self):
        settings = mock.Mock(base_url=None)
        cases = (("openai-compatible", None, "openai"), ("openai-compatible", "https://example.invalid/v1",
                 "openai-compatible"), ("anthropic", None, "anthropic"), ("tests.fakes:RouterFake", None,
                 "tests.fakes:RouterFake"))
        for backend, base_url, expected in cases:
            with self.subTest(backend=backend, base_url=base_url):
                settings.base_url = base_url
                with mock.patch.object(runtime, "backend_name", return_value=backend), \
                        mock.patch.object(runtime, "current_run", return_value=mock.Mock(settings=settings)):
                    self.assertEqual(telemetry.provider_name(), expected)

    def test_a_provider_that_cannot_be_read_never_stops_the_span(self):
        with mock.patch.object(runtime, "backend_name", side_effect=RuntimeError("no config")):
            self.assertEqual(telemetry.provider_name(), "unknown")
            spans = self.turn("console-unknown")
        self.assertEqual(spans["model_call"]["attributes"]["gen_ai.provider.name"], "unknown")
