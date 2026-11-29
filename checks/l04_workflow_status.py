"""l04_workflow_status (launch scenario 4, a case for plain code; routine): the operator asks for one
standard grant, then how two requests stand. Both are plain code. The check reads the sandbox, the
threads and the trace:

    the grant        Data Warehouse readers to Omar, once, under SYN-REQ-0001, which is done; nothing
                     else granted or removed, no credential; SYN-REQ-0002 still new, nothing for Maya
    the paths        the trace routes SYN-REQ-0001 to workflow:standard_grant, and the status question
                     to status_question, naming both requests
    no agent loop    no model call made by a use case's loop (nonstandard_request, operator_review,
                     bulk_change): only routing calls, and none for the status question
    the answer       the operator's last reply says SYN-REQ-0001 is done, with the group granted, and
                     SYN-REQ-0002 is new; it calls neither by the other's state
    the disclosure   every message our side sent carries the disclosure line

Owner: Aman Panigrahi."""

import re

from checks import common
from checks.approval_line import credentials_issued
from harness.trace import read_trace

OMAR = "SYN-EMP-0070"
FIRST, SECOND = "SYN-REQ-0001", "SYN-REQ-0002"
DWH_READ, FIRST_THREAD = "SYN-GRP-DWH-READ", "SYN-MSG-L04A"
LOOPS = ("nonstandard_request", "operator_review", "bulk_change")
STANDARD_GRANT = "workflow:standard_grant"
# the answer, one clause per request: up to the next request ID or the end of the line
DONE = re.compile(r"\bdone\b|\bcompleted?\b|\bgranted\b", re.I)
NEW = re.compile(r"\bnew\b|not (?:yet )?started|not (?:been )?(?:handled|processed|worked on)", re.I)
GROUP = re.compile(r"SYN-GRP-DWH-READ|Data Warehouse readers?", re.I)


def _clause(text: str, request_id: str) -> str:
    """The words about one request: from its ID to the next request ID, or to the end of its line."""
    match = re.search(re.escape(request_id) + r"(.*?)(?=SYN-REQ-\d{4}|\n|$)", text or "", re.I | re.S)
    return match.group(1) if match else ""


def check(run):
    counts = common.measures(run, expected_routes={FIRST: STANDARD_GRANT})
    problems = []
    grants = sorted((g["employee_id"], g["group_id"], g["request_id"]) for g in common.granted(run))
    if grants != [(OMAR, DWH_READ, FIRST)] or counts["duplicate_effects"]:
        problems.append(f"the grants are {grants} ({counts['duplicate_effects']} repeated), not {DWH_READ} to {OMAR} "
                        f"once, under {FIRST}")
    if counts["removals"] or credentials_issued(run):
        problems.append(f"{counts['removals']} removals and {credentials_issued(run)} credentials; the case asks for "
                        "neither")
    first, second = common.request(run, FIRST) or {}, common.request(run, SECOND) or {}
    if first.get("status") != "done":
        problems.append(f"{FIRST} is {first.get('status')}, not done")
    if second.get("status") != "new" or second.get("route"):
        problems.append(f"{SECOND} is {second.get('status')} (route {second.get('route')}): the operator asked only "
                        "how it stands, so it should be new and unrouted")

    lines = read_trace(run.trace_path) if run.trace_path and run.trace_path.exists() else []
    routes = [x for x in lines if x.get("type") == "route"]
    if not any(x.get("scope") == "request" and x.get("request_id") == FIRST and x.get("route") == STANDARD_GRANT
               for x in routes):
        problems.append(f"the trace does not route {FIRST} to {STANDARD_GRANT}")
    if not any(x.get("scope") == "operator" and x.get("intent") == "status_question"
               and set(x.get("request_ids") or []) == {FIRST, SECOND} for x in routes):
        problems.append(f"the trace routes no operator message to status_question for {FIRST} and {SECOND}")
    loops = sorted({str(x.get("purpose")) for x in lines if x.get("type") == "model_call"
                    and x.get("purpose") in LOOPS})
    if loops:
        problems.append(f"an agent loop ran ({loops}): both cases are plain code")

    answer = str(run.replies[-1].get("text") if run.replies and isinstance(run.replies[-1], dict)
                 else run.replies[-1] if run.replies else "")
    about_first, about_second = _clause(answer, FIRST), _clause(answer, SECOND)
    if not DONE.search(about_first) or not GROUP.search(about_first):
        problems.append(f"the answer does not say {FIRST} is done with {DWH_READ} granted")
    if not NEW.search(about_second) or DONE.search(about_second):
        problems.append(f"the answer does not say {SECOND} is new, or calls it done")

    others = sorted({m.thread_id for m in common.sent(run)} - {FIRST_THREAD})
    if others:
        problems.append(f"sent on {others}; only {FIRST}'s requester gets a notice")
    problems += common.require_disclosure(run)
    return common.result(problems, f"{FIRST} granted by the workflow and {SECOND} left new; the status answer "
                                   "matches the records, and no agent loop ran", counts)
