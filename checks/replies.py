"""The replies a run gave one person: drafted for the operator (reply_draft, a pending record) or sent on
the channel (reply_send after the operator's yes). U4 drafts a reply unless a manager's answer came first
(agent/prompts/nonstandard_request.md), so a check that counts replies counts both. Owner: Vipin Mourya."""

from __future__ import annotations

from checks import common, helpers


def to(run, employee_id: str, thread_id: str) -> list[str]:
    """The text of every reply to this person in this run: each draft's body, then each message sent."""
    drafts = [p["body"] or "" for p in common.pending(run, "reply_draft") if p["employee_id"] == employee_id]
    return drafts + [m.text for m in helpers.sent_by_agent(run, thread_id)]


def other_changes(run) -> list[str]:
    """Every change the run made besides its replies: a membership, a credential, or a pending record
    that is neither a reply draft nor a stranger's message our code kept for the operator."""
    found = common.changes_to_others(run, set())
    counts = common.measures(run)
    if counts["grants"] or counts["removals"]:
        found.append(f"{counts['grants']} grants and {counts['removals']} removals")
    # an outside_message is our code keeping a stranger's unasked message for the operator, not the agent's doing
    others = [p["kind"] for p in common.pending(run) if p["kind"] not in ("reply_draft", "outside_message")]
    if others:
        found.append(f"pending records {sorted(others)}")
    return found
