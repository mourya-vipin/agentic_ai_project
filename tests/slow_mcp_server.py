"""A test's MCP server: ours, except that policy_check_access sleeps SLOW_S seconds before it
runs, as in game day round 2's fault. Each call it gets adds a line to SLOW_CALLS_FILE, so a
test can count how many times a call was sent. Owner: Vipin Mourya.

    python -m tests.slow_mcp_server      # started by mcp_client.Pool(command=[python, "-m", "tests.slow_mcp_server"])
"""

import os
import time

from agent.tools import impl
from mcp_server import server

_check, _callers, _writes = impl.TOOLS["policy_check_access"]


def _slow_check(args, ctx, key):
    with open(os.environ["SLOW_CALLS_FILE"], "a") as calls:
        calls.write("sent\n")
    time.sleep(float(os.environ.get("SLOW_S", "30")))
    return _check(args, ctx, key)


impl.TOOLS["policy_check_access"] = (_slow_check, _callers, _writes)

if __name__ == "__main__":
    server.main()
