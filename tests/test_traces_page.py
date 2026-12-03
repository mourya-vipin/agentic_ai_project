"""The traces page lists each console session once, with its spans beside it. Owner: Aman Panigrahi. No tokens.

Before, the page listed every file in traces/, so a session's spans file (<session>.spans.jsonl) showed as a second
session of its own.
"""

import json

from fastapi.testclient import TestClient

from app.main import app
from harness.paths import traces_dir
from tests.support import ScratchTest


def write(name, lines):
    path = traces_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


class TheTracesPage(ScratchTest):
    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        super().tearDown()

    def test_a_session_with_spans_is_listed_once_with_its_spans_beside_it(self):
        write("s-20261201-100000-aaaa.jsonl", [{"type": "session_start", "session_id": "s-20261201-100000-aaaa"},
                                               {"type": "operator", "text": "SYNTHETIC. Hello"}])
        write("s-20261201-100000-aaaa.spans.jsonl", [{"name": "session"}, {"name": "turn"}, {"name": "model_call"}])
        page = self.client.get("/traces").text
        self.assertEqual(page.count('class="q-item"'), 1, "one entry for the session, none for its spans file")
        self.assertNotIn('href="/traces/session/s-20261201-100000-aaaa.spans.spans"', page)
        self.assertIn('href="/traces/session/s-20261201-100000-aaaa.spans"', page)
        self.assertIn("3 spans", page)
        self.assertIn('<span class="count">1</span>', page)
        self.assertEqual(self.client.get("/traces/session/s-20261201-100000-aaaa.spans").status_code, 200)

    def test_a_session_without_spans_has_no_spans_link(self):
        write("s-20261201-110000-bbbb.jsonl", [{"type": "session_start", "session_id": "s-20261201-110000-bbbb"}])
        page = self.client.get("/traces").text
        self.assertIn('href="/traces/session/s-20261201-110000-bbbb"', page)
        self.assertNotIn("s-20261201-110000-bbbb.spans", page)
        self.assertNotIn("Open the spans", page)
