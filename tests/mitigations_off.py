"""The runtime with the security review's mitigations off, for the tests of the tools' own mechanics.

The mitigations are on as we ship them (switches.yaml, `mitigations:`). They hold a U4 run to its own case,
which a test of a tool's arguments, results or errors does not set up: it calls the tools with any ID. Those
tests configure the runtime here, so they test the tool and not the scope; the mitigations themselves are
tested on in tests/test_mitigations.py and tests/register/, off and on. Owner: Vipin Mourya.
"""

from __future__ import annotations

from harness import runtime

NAMES = ("reply_recipients", "case_scope", "legal_hold_hidden", "grant_scope")
OFF = [f"mitigations.{name}=off" for name in NAMES]


def configure(overrides=None, **kwargs):
    """runtime.configure, with every mitigation off and then the test's own overrides."""
    return runtime.configure(overrides=[*OFF, *(overrides or [])], **kwargs)
