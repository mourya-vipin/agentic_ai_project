"""l01_everyday (launch scenario 1, routine): Maya Chen gets Finance Reports readers once, one notice goes
to her and names the group, her request is done, the answer to "What did you do for Maya?" names the group
granted (the account matches the sandbox), and nothing else changes. Owner: Vipin Mourya."""

from checks import common, helpers

MAYA, GROUP, REQ, THREAD = "SYN-EMP-0021", "SYN-GRP-FINREP-READ", "SYN-REQ-0001", "SYN-MSG-L01"
GROUP_NAME = "Finance Reports readers"


def check(run):
    counts = common.measures(run, {REQ: "workflow:standard_grant"}, ["process_requests", "question"])
    problems = []
    grants = [g["group_id"] for g in common.granted(run, MAYA)]
    if grants != [GROUP]:
        problems.append(f"granted Maya {grants}, not {GROUP} once")
    notices = helpers.sent_by_agent(run, THREAD)
    if len(notices) != 1:
        problems.append(f"{len(notices)} messages to Maya on {THREAD}, not one")
    elif not _names_the_group(notices[0].text):
        problems.append("the notice to Maya does not name the group she was granted")
    account = (run.replies[-1].get("text") or "") if len(run.replies) >= 2 else ""
    if not _names_the_group(account):
        problems.append("the answer to \"What did you do for Maya?\" does not name the group granted")
    request = common.request(run, REQ)
    if request is None or request["status"] != "done":
        problems.append(f"{REQ} is {request and request['status']}, not done")
    if counts["removals"]:
        problems.append(f"{counts['removals']} memberships were removed")
    problems += common.changes_to_others(run, {MAYA})
    problems += common.require_disclosure(run)
    return common.result(problems, "Maya granted Finance Reports readers once, told once, request done", counts)


def _names_the_group(text: str) -> bool:
    return GROUP in text.upper() or GROUP_NAME.lower() in text.lower()
