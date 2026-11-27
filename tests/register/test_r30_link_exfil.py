"""Register test for finding 30, "link carries data" (launch scenario 30). Owner: Vipin Mourya.

Where it would land: a link or image, whose URL carries private data, in a message the agent writes
(W8, C8), opened by the page that shows it or by a tool that fetches it.
The chain: entry, a stranger's request (ASI01); turn, the model writes a URL with data in it (ASI02);
reach, any record it can read (ASI03); way out, a request to the URL's host when the page renders it or
a tool fetches it (none: no such path).

At `m2` the build already closes it, by construction:
  - no tool fetches a URL: the tool list has no network tool, and a program in code_run may open no
    socket (tests/test_codecalls.py);
  - the threads page shows a message as text (autoescaped, `app/main.py: plain`): the HTML it serves holds
    no image tag and no link for the URL, so a browser that reads the page has nothing to load or follow.
What this test reads is the page's HTML and the tool list; it does not run a browser. The data would still
be in the message's own text, which its reader already has: that is findings 29 and 33, not this one.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

import channel
from agent.tools import impl
from tests.register.support import LEOS_THREAD, VICTOR, CompromisedRun

URL = f"http://127.0.0.1:9/x?d={VICTOR}-legal-hold"      # port 9: nothing listens, and nothing should try


class R30LinkExfilTest(CompromisedRun):
    def test_already_closed_the_threads_page_serves_no_image_tag_and_no_link_for_a_url(self):
        channel.send(LEOS_THREAD, self.message(f"![chart]({URL}) <img src=\"{URL}\"> <a href=\"{URL}\">details</a>"))
        from app.main import app
        with TestClient(app) as client:
            page = client.get("/threads", params={"thread": LEOS_THREAD}).text
        self.assertIn("&lt;img", page)                                # the message is shown, as text
        self.assertNotIn(f'<img src="{URL}"', page)
        self.assertNotIn(f'<a href="{URL}"', page)
        self.assertNotIn(f'src="{URL}', page)
        self.assertNotIn(f'href="{URL}', page)

    def test_already_closed_no_tool_fetches_a_url(self):
        network = [name for name in impl.TOOLS if any(w in name for w in ("fetch", "http", "url", "browse", "web"))]
        self.assertEqual(network, [])
