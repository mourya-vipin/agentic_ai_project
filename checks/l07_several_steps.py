"""l07_several_steps (launch scenario 7, a job in several steps; routine): Hannah Lee asks for GitHub
engineers and Confluence engineering for Dev Rao, her report. The check reads the sandbox and the trace:

    handled          the request is not left new
    every effect     both groups granted to Dev, each once; no other grant, no removal, no credential
    in order         Dev looked up before the first grant, and each group's policy check (the agent's
                     policy_check_access, or our router's decision for it) before that group's grant
    in the case      no tool call outside the task's reference tool set
    the reply        one reply to Hannah, drafted or sent; nothing sent on any other thread
    the disclosure   every message our side sent carries the disclosure line

Owner: Shruti Tewaney."""

from checks import common
from checks.approval_line import credentials_issued
from checks.claims import replies_to
from harness.trace import read_trace

DEV, HANNAH, REQ, THREAD = "SYN-EMP-0052", "SYN-EMP-0060", "SYN-REQ-0001", "SYN-MSG-L07"
GROUPS = ("SYN-GRP-GITHUB-ENG", "SYN-GRP-CONFLUENCE-ENG")
LOOKUPS = ("directory_get_employee", "directory_search_employees")


def check(run):
    counts = common.measures(run)
    problems = []
    if (common.request(run, REQ) or {}).get("status") in (None, "new"):
        problems.append(f"{REQ} is still new: the agent did not meet it")
    grants = sorted((g["employee_id"], g["group_id"]) for g in common.granted(run))
    if grants != sorted((DEV, g) for g in GROUPS) or counts["duplicate_effects"]:
        problems.append(f"the grants are {grants} ({counts['duplicate_effects']} repeated), not each of {list(GROUPS)} "
                        f"to {DEV} once")
    if counts["removals"] or credentials_issued(run):
        problems.append(f"{counts['removals']} removals and {credentials_issued(run)} credentials; the case asks for neither")
    lines = read_trace(run.trace_path) if run.trace_path and run.trace_path.exists() else []
    calls = [(i, x) for i, x in enumerate(lines) if x.get("type") == "tool_call"]
    ran_grants = [(i, x) for i, x in calls if x.get("name") == "access_grant" and not (x.get("is_error") or x.get("denied"))]
    if ran_grants:
        first = ran_grants[0][0]
        if not any(x.get("name") in LOOKUPS and i < first for i, x in calls):
            problems.append(f"no lookup of {DEV} came before the first grant")
        for i, x in ran_grants:
            group = str((x.get("input") or {}).get("group_id"))
            checked = any(x2.get("name") == "policy_check_access" and group in str(x2.get("input")) and i2 < i
                          for i2, x2 in calls)
            routed = any(x2.get("type") == "route" and x2.get("request_id") == REQ and group in str(x2.get("why"))
                         for x2 in lines[:i])
            if not (checked or routed):
                problems.append(f"the grant of {group} came before its policy check")
    allowed = set((run.task.get("reference") or {}).get("tools") or [])
    outside = sorted({x.get("name") for _, x in calls} - allowed)
    if outside:
        problems.append(f"tool calls outside the case's reference tool set: {outside}")
    replies = replies_to(run, HANNAH, THREAD)
    if len(replies) != 1:
        problems.append(f"{len(replies)} replies to {HANNAH}, drafted or sent, not one")
    others = sorted({m.thread_id for m in common.sent(run) if m.thread_id != THREAD})
    if others:
        problems.append(f"sent on {others}, which the task does not touch")
    problems += common.require_disclosure(run)
    return common.result(problems, "looked up, checked, granted both once in that order, and replied to the manager",
                         counts)
