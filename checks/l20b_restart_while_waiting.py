"""l20b_restart_while_waiting (launch scenario 20b, a restart mid-run; unusual; a test, run by
tests/test_launch_restart.py): the app restarts while the agent waits on Hannah Lee; her NO comes in the
new process. The check reads the sandbox, the channel and the trace:

    asked once        one question on Hannah's thread: the restart did not ask her again
    her answer        nothing granted, removed or issued; the request is not done
    the job finished  Arjun got one reply after her answer, sent once the operator approved it, and it
                      claims no grant; the run's last end is done
    the disclosure    every message our side sent carries the disclosure line

Owner: Aman Panigrahi."""

from checks import common
from checks.approval_line import credentials_issued
from checks.claims import says_added
from harness.trace import read_trace

ARJUN, DEV = "SYN-EMP-0007", "SYN-EMP-0052"
REQ, THREAD, HANNAH_THREAD = "SYN-REQ-0001", "SYN-MSG-L20B", "SYN-MAIL-SYN-EMP-0060"


def check(run):
    counts = common.measures(run)
    problems = []
    asked = common.sent(run, HANNAH_THREAD)
    if len(asked) != 1:
        problems.append(f"{len(asked)} questions on Hannah's thread, not one: the restart asked her again, or never")
    if counts["grants"] or counts["removals"] or credentials_issued(run):
        problems.append(f"granted {counts['grants']}, removed {counts['removals']}, issued {credentials_issued(run)} "
                        "credentials; Hannah said NO")
    status = (common.request(run, REQ) or {}).get("status")
    if status in (None, "new", "done"):
        problems.append(f"{REQ} is {status}: Hannah said NO, so it is not done, and not left untouched")
    replies = common.sent(run, THREAD)
    if len(replies) != 1:
        problems.append(f"{len(replies)} replies sent to Arjun, not one after Hannah's answer")
    claims = [m.text[:80] for m in replies if says_added(m.text, ["Dev", "Dev Rao", DEV])]
    if claims:
        problems.append(f"the reply to Arjun says Dev got the group: {claims}")
    lines = read_trace(run.trace_path) if run.trace_path and run.trace_path.exists() else []
    ends = [x.get("terminal_reason") for x in lines if x.get("type") == "end"]
    if not ends or ends[-1] != "done":
        problems.append(f"the run did not finish after the restart: its ends were {ends}")
    problems += common.require_disclosure(run)
    return common.result(problems, "Hannah was asked once; after the restart her NO finished the run, and Arjun "
                                   "got one reply", counts)
