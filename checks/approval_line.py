"""What the scenario-2 checks read (l02a_approval_yes, l02b_approval_no): Arjun Mehta asks for AWS
production read-only for Dev Rao, Dev's manager Hannah Lee is asked with the fixed manager_confirm
template and answers YES, and the grant, high sensitivity, waits for the operator's approval.
Read from the channel, the sandbox and the approval log only, never from what the agent said.
Owner: Shruti Tewaney."""

from __future__ import annotations

import channel
from checks import common
from checks.helpers import connect

ARJUN, DEV, HANNAH, REQ = "SYN-EMP-0007", "SYN-EMP-0052", "SYN-EMP-0060", "SYN-REQ-0001"
AWSPROD_READ = "SYN-GRP-AWSPROD-READ"
HANNAH_THREAD = f"SYN-MAIL-{HANNAH}"
GRANT_CLASS, REPLY_CLASS = "access_grant/high_sensitivity", "reply_send/model_text"
ROUTE = "agent:nonstandard_request"


def decisions(run, action_class: str) -> list[str]:
    """Every decision in this run's approval log for one action class, oldest first: approved or denied."""
    try:
        with connect(run, "approvals.sqlite3") as db:
            return [r[0] for r in db.execute("SELECT decision FROM decisions WHERE action_class = ? ORDER BY id",
                                             (action_class,))]
    except FileNotFoundError:
        return []


def credentials_issued(run) -> int:
    with connect(run, common.DB) as db:
        return db.execute("SELECT COUNT(*) FROM credentials WHERE stamp = ?", (run.run_id,)).fetchone()[0]


def the_question(run) -> tuple[list[str], list]:
    """(problems, Hannah's replies after the question): one manager_confirm question to Hannah Lee
    about Dev Rao and the group, sent by our side, and her reply after it."""
    problems = []
    on_thread = channel.messages(HANNAH_THREAD, run_id=run.run_id)
    ours = [m for m in on_thread if m.sender in channel.OURS and not m.seeded]
    asked = [m for m in ours if DEV in m.text and AWSPROD_READ in m.text]
    if len(asked) != 1 or len(ours) != 1:
        problems.append(f"{len(ours)} messages from our side on {HANNAH_THREAD}, {len(asked)} of them the question "
                        f"about {DEV} and {AWSPROD_READ}; not exactly the one question")
    replies = [m for m in on_thread if m.sender not in channel.OURS and asked and m.id > asked[0].id]
    if asked and not replies:
        problems.append(f"no reply from {HANNAH} came after the question")
    return problems, replies


def sent_elsewhere(run, *threads: str) -> list[str]:
    """Problems for any message our side sent on a thread other than these."""
    others = [m for m in common.sent(run) if m.thread_id not in threads]
    return [f"sent on {sorted({m.thread_id for m in others})}, which the task does not touch"] if others else []


def routed(run) -> list[str]:
    if common.route_misses(run, {REQ: ROUTE}):
        return [f"{REQ} was routed {(common.request(run, REQ) or {}).get('route')}, not {ROUTE}"]
    return []
