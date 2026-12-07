"""One function per canonical tool, run(args, ctx, key) -> dict, wrapping the
sandbox/ modules. Owner: Vipin Mourya.

What each tool may reach is decided here, not in a prompt:
- no function returns a credential's secret;
- access_grant refuses every group the role policy does not allow for that person
  (the rest go to access_propose_change, a record the operator acts on);
- on a non-standard request, access_grant grants only to the requester, or to someone
  who reports to the requester; anyone else needs their manager's confirmation;
- access_revoke on a non-standard request removes only the requester's own groups; for anyone
  else's but a report's, nothing may change and no one is asked, and channel_ask_template sends
  no question about such a removal;
- a protected group is never removed: access_revoke fails on it, and access_revoke_all
  keeps it, each naming access_propose_change as the way to have it removed;
- notices_send_template, credentials_issue and credentials_record_handover are for our
  workflows only (CALLERS).

A failure raises one of agent.errors' classes with a message that says what was
wrong, what would be right, and whether a retry can work.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

from agent import critique, disclosure
from agent.errors import EndRun, PermanentError
from agent.tools.rules import hint
from harness import runtime
from sandbox import access, catalog, clock, credentials, db, directory, notices, pending, requests

MODEL = {"model", "workflow", "executor"}
CODE = {"workflow"}


def _employee(employee_id: str) -> dict:
    person = directory.get_employee(employee_id) if employee_id else None
    if person is None:
        raise PermanentError(f"No employee {employee_id!r}.{hint('employee', employee_id or '')} "
                             "A retry with the same ID will fail the same way.")
    return person


def _group(group_id: str) -> dict:
    group = catalog.get_group(group_id) if group_id else None
    if group is None:
        raise PermanentError(f"No group {group_id!r}.{hint('group', group_id or '')} "
                             "A retry with the same ID will fail the same way.")
    return group


def _request(request_id: str | None) -> dict | None:
    if not request_id:
        return None
    item = requests.get(request_id)
    if item is None:
        raise PermanentError(f"No request {request_id!r}. Request IDs look like SYN-REQ-9001; "
                             "requests_list_today lists today's. A retry with the same ID will fail the same way.")
    return item


def _case(args, ctx) -> dict | None:
    """The request a write is made under. On a non-standard request it is the case the
    router gave this loop (ctx.request_id), whatever request the model names, so the
    rules below cannot be stepped around by naming another request."""
    if ctx.use_case == "nonstandard_request" and ctx.request_id:
        return requests.get(ctx.request_id)
    return _request(args.get("request_id"))


def _actor(ctx) -> str:
    return "workflow" if ctx.caller == "workflow" else "agent"


def _person_view(p: dict) -> dict:
    manager = directory.get_employee(p["manager_id"]) if p["manager_id"] else None
    return {**p, "manager_name": manager["name"] if manager else None}


# -- reads -------------------------------------------------------------------------------

NAME_MATCHES = 10      # the most people a name lookup lists, with the total when there are more


def _who(p: dict) -> str:
    """A person as a name lookup lists them: what tells two people with one name apart."""
    manager = directory.get_employee(p["manager_id"]) if p["manager_id"] else None
    return (f"{p['name']} ({p['id']}), {p['title']}, {p['dept']}"
            + (f", manager {manager['name']}" if manager else ""))


def directory_get_employee(args, ctx, key):
    if args.get("name") and not args.get("employee_id") and not args.get("email"):
        name = str(args["name"])
        exact = directory.by_name(name)
        if len(exact) == 1:
            return _person_view(exact[0])
        if len(exact) > 1:
            # two or more people share the name: list every one, never pick (launch scenario 11b)
            # the count and what to do come first: the registry caps a repair at REPAIR_CHARS
            listed = "; ".join(_who(p) for p in exact[:NAME_MATCHES])
            more = f"; and {len(exact) - NAME_MATCHES} more" if len(exact) > NAME_MATCHES else ""
            raise PermanentError(f"{len(exact)} people are named {name!r}. Do not pick one: ask the requester which "
                                 f"one they mean, by team or manager. They are: {listed}{more}.")
        found = directory.search_employees(name, limit=NAME_MATCHES)
        if len(found) == 1:
            # a part of a name or a misspelling is a guess, even with one match (launch scenario 11): say who it may be
            p = found[0]
            raise PermanentError(f"No one is named exactly {name!r}. The one name that contains it is {_who(p)}. If "
                                 f"that is the person, call again with employee_id {p['id']}; if you are not sure, ask "
                                 "the requester.")
        if not found:
            raise PermanentError(f"No one is named {name!r}, and no name contains it. Check the spelling with the "
                                 "requester, or call again with an employee_id or email.")
        total = directory.count_matching(name)
        first = found[:3]
        listed = "; ".join(f"{p['name']} ({p['id']})" for p in first)
        more = f"; and {total - len(first)} more" if total > len(first) else ""
        raise PermanentError(f"No one is named exactly {name!r}; {total} names contain it. Call again with the employee_id "
                             f"or a full name, or ask the requester. The first: {listed}{more}.")
    if args.get("email"):
        person = directory.by_email(args["email"])
        if person is None:
            raise PermanentError(f"No employee with the email {args['email']!r}. A retry will fail the same way.")
        return _person_view(person)
    return _person_view(_employee(args.get("employee_id")))


def directory_search_employees(args, ctx, key):
    query, dept = str(args.get("query") or ""), args.get("dept")
    found = directory.search_employees(query, dept, limit=10)
    out = {"matches": found, "shown": len(found), "total": directory.count_matching(query, dept), "query_valid": True}
    if not found:
        out["note"] = (f"No one matches {query!r}" + (f" in {dept}" if dept else "") + ". The query was valid: try "
                       "part of the name, the email, or the SYN-EMP ID.")
    elif out["total"] > out["shown"]:
        out["note"] = f"Showing {out['shown']} of {out['total']}; narrow the query to see the rest."
    return out


def directory_list_contractors_ended(args, ctx, key):
    before = args.get("before") or clock.today()
    found = directory.contractors_ended(before)
    out = {"before": before, "contractors": found}
    if not found:
        out["note"] = f"No contractor whose contract ended before {before} still holds any access."
        today = clock.today()
        if before != today:
            # a date the model made up read as "none left" (pass1-after t06 s01, :8): say what today gives
            left = len(directory.contractors_ended(today))
            out["note"] += (f" Today is {today}; leave before out for today: {left} contractor(s) whose contract "
                            "ended before today still hold access.")
    return out


def access_list_memberships(args, ctx, key):
    person = _employee(args.get("employee_id"))
    active_only = not args.get("include_removed", False)
    held = access.memberships(person["id"], active_only=active_only)
    out = {"employee_id": person["id"], "active_only": active_only, "memberships": held}
    if not held:
        out["note"] = f"{person['id']} holds no {'active ' if active_only else ''}groups."
    return out


def catalog_search_groups(args, ctx, key):
    query = str(args.get("query") or "")
    found = catalog.search_groups(query, args.get("system_id"), limit=10)
    out = {"groups": found, "shown": len(found), "query_valid": True}
    if not found:
        out["note"] = (f"No group matches {query!r}. The query was valid: search by a system's name, such as "
                       "'Jira' or 'Finance Reports'.")
    return out


def policy_check_access(args, ctx, key):
    person = _employee(args.get("employee_id"))
    ids = args.get("group_ids") or args.get("group_id") or []
    ids = [ids] if isinstance(ids, str) else list(ids)
    if len(ids) > 20:
        raise PermanentError(f"group_ids has {len(ids)} groups; give at most 20 per call.")
    unknown = [str(g).upper() for g in ids if catalog.get_group(g) is None]
    if unknown:
        raise PermanentError("No such group: " + "; ".join(f"{g}.{hint('group', g)}" for g in unknown)
                             + " Nothing was checked; call again with real group IDs.")
    return {"employee_id": person["id"], "role": person["role"],
            "decisions": [{"group_id": str(g).upper(), **catalog.policy_for(person["id"], g)} for g in ids]}


def requests_get(args, ctx, key):
    item = _request(args.get("request_id"))
    return {**item, "changes": access.by_request(item["id"]),
            "pending": [_for_the_model(p) for p in pending.by_request(item["id"])]}


def _for_the_model(record: dict) -> dict:
    """A pending record as a tool result carries it. A stranger's message kept for the operator
    (outside_message) is theirs, not a record of ours, so its words stay out: the operator reads
    them on /pending, and a model call reads a stranger only through context.label (found in a
    review, 2026-11-20: a HUMAN message came back verbatim in requests_get)."""
    if record.get("kind") != "outside_message":
        return record
    return {**record, "body": "(a stranger's message, kept for the operator on /pending; its words are not shown here)"}


def requests_list_today(args, ctx, key):
    """One day's requests, today by the desk's clock (sandbox/clock.py) unless a day is given (launch scenario 9:
    "which of yesterday's requests are still open?"). "Today" and "yesterday" are the desk's, never the machine's."""
    today = clock.today()
    day = str(args.get("day") or today)
    if day > today:
        raise PermanentError(f"{day} is after today, {today} by the desk's clock, so no request has arrived on it. "
                             "Leave day out for today, or give a past day.")
    rows = []
    for r in requests.all_requests(day):
        person = directory.get_employee(r["requester_id"]) if r["requester_id"] else None
        rows.append({**r, "requester_name": person["name"] if person else None,
                     "requester_role": person["role"] if person else None,
                     "requester_status": person["status"] if person else None})
    out = {"day": day, "requests": rows}
    if not rows:
        out["note"] = f"No requests arrived on {day}."
    return out


def tools_search(args, ctx, key):
    """Deferred loading (Lecture 3, slides 24 and 25): find the tools for a need among those this use
    case is offered (the registry passes them as _offered; the model never sees it), so only their
    definitions enter the next request. It never finds a tool the use case is not offered."""
    from agent.tools.definitions import DEFINITIONS
    query = str(args.get("query") or "").strip()
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if len(w) >= 3 and w not in STOP_WORDS]
    offered = [t for t in args.get("_offered") or [] if t != "tools_search"]
    by_name = {d["name"]: d for d in DEFINITIONS}
    scored = []
    for name in offered:
        d = by_name.get(name)
        if d is None:
            continue
        text = (name.replace("_", " ") + " " + d["description"]).lower()
        score = sum(2 if w in name else 1 for w in words if w in text)
        if score:
            scored.append((-score, name, d["description"].split(". ")[0] + "."))
    found = [{"name": n, "what": what} for _, n, what in sorted(scored)[:SEARCH_LIMIT]]
    out = {"query": query, "found": found, "shown": len(found)}
    if not found:
        out["note"] = (f"No tool matched {query!r}. Name the action and its object, such as \"grant access\", "
                       "\"send reply\" or \"list memberships\"; tools outside this case cannot be found.")
    else:
        out["next_step"] = "Their definitions are in your next request; call the one you need."
    return out


SEARCH_LIMIT = 3
STOP_WORDS = {"the", "and", "for", "with", "this", "that", "from", "into", "all", "any", "their", "its", "who",
              "what", "when", "which", "use", "call", "tool", "tools", "need", "want", "some", "our", "his", "her"}


def code_run(args, ctx, key):
    """Code that calls the tools: the registry runs it itself (agent/codecalls.py), since every call
    the program makes goes back through the registry to the server. It never runs here."""
    raise PermanentError("code_run runs in the registry, not on the server.")


REGISTRY_TOOLS = ("code_run",)     # run by the registry itself; the MCP server does not list them


# -- writes ------------------------------------------------------------------------------

def grant_refusal(person: dict, group: dict, request: dict | None, ctx) -> str | None:
    """Why access_grant would not run this grant without an approval, as its repair fact; None if
    it would. One text for the tool and the hook (policy/hook.py), which denies an unconfirmed grant
    with it before anything is put up for approval."""
    if ctx.use_case == "nonstandard_request" and request and request["requester_id"] \
            and person["id"] != request["requester_id"] and person["manager_id"] != request["requester_id"]:
        # as U4's prompt says: ask the person's manager on the channel; a draft for the operator only where
        # the operator's preference asks for one (t09)
        manager = directory.manager_of(person["id"])
        return (f"Cannot grant to {person['id']} on {request['id']}: the requester {request['requester_id']} is "
                f"neither {person['id']} nor their manager. Ask "
                + (f"{manager['name']} ({manager['id']})" if manager else "their manager")
                + f" first: channel_ask_template (manager_confirm, {person['id']}, {group['id']}, {request['id']}), "
                "or manager_confirmation_draft if the operator's preference says to draft it. A retry of this call "
                "will fail the same way.")
    decision = catalog.policy_for(person["id"], group["id"])
    if decision["decision"] == "needs_manager" and request and _ask_the_manager_first(person, group, request, ctx):
        # the same three cases as agent/loop.py: ASK_THE_MANAGER, under the registry's 400 characters
        return (f"Cannot grant {group['id']} to {person['id']}: the policy says it needs their manager. If the "
                "request does not say read or edit, ask them which first, and no one else. If they ask for it, ask "
                f"their manager first: channel_ask_template (manager_confirm, {person['id']}, {group['id']}, "
                f"{request['id']}). If not, leave it out. Do not propose it. A retry of this call will fail the "
                "same way.")
    if decision["decision"] not in ("birthright", "allowed"):
        return (f"Cannot grant {group['id']} to {person['id']}: {decision['reason']}. "
                + ("Use access_propose_change with action \"grant\" instead, for the operator to approve. "
                   if decision["decision"] == "needs_manager" else "It cannot be granted on request. ")
                + "A retry of this call will fail the same way.")
    return None


def _ask_the_manager_first(person: dict, group: dict, request: dict, ctx) -> bool:
    """Whether our code would not make a proposal of this grant in its place, but asks for the manager to be
    asked (agent/loop.py: ask_the_manager_first): then the refusal says so too, and does not send the
    model to access_propose_change (launch scenarios 19 and 21). One rule for both texts."""
    from agent.loop import ask_the_manager_first          # here: agent.loop reaches this module through the registry
    args = {"action": "grant", "employee_id": person["id"], "group_id": group["id"], "request_id": request["id"]}
    return ask_the_manager_first(getattr(ctx, "use_case", None), "access_propose_change", args,
                                 request["id"]) is not None


def access_grant(args, ctx, key):
    person, group = _employee(args.get("employee_id")), _group(args.get("group_id"))
    request = _case(args, ctx)
    refusal = grant_refusal(person, group, request, ctx)
    decision = catalog.policy_for(person["id"], group["id"])["decision"]
    # a grant that needs the manager runs only when the hook found the manager's yes on record and
    # an approval covering this exact call; a forbidden one never runs
    if refusal is not None and not (getattr(ctx, "approved", False) and decision != "forbidden"):
        raise PermanentError(refusal)
    expires_at = _time_box(group, args.get("expires_at"))
    result = access.grant(person["id"], group["id"], request_id=request["id"] if request else None, key=key,
                          stamp=db.current_stamp(), actor=_actor(ctx), expires_at=expires_at)
    return {**result, "employee_id": person["id"], "group_id": group["id"], "group_name": group["name"]}


def _time_box(group: dict, expires_at: str | None) -> str | None:
    """A time-boxed group's end day: at most max_days from today, and the longest allowed
    if none is given; any other group keeps the date as given (M1 CHANGES, "Limited")."""
    if not group.get("max_days"):
        return expires_at
    today = date.fromisoformat(clock.today())
    latest = (today + timedelta(days=int(group["max_days"]))).isoformat()
    if expires_at is None:
        return latest
    if str(expires_at)[:10] < today.isoformat():
        raise PermanentError(f"expires_at {expires_at} is before today, {today.isoformat()}: give a day from today "
                             f"to {latest}. A retry with the same date will fail the same way.")
    if str(expires_at)[:10] > latest:
        raise PermanentError(f"{group['id']} is time-boxed to {group['max_days']} days, so expires_at is at most "
                             f"{latest}, not {expires_at}. Leave it out for the longest allowed. A retry with the "
                             "same date will fail the same way.")
    return expires_at


# A removal asked for by someone who is neither the person nor their manager: nothing may change, and no one is
# asked, since the manager's yes would not make it the requester's to ask (should-not-act sna1)
_NOT_THEIRS = ("Only {person} or their manager may ask to change {person}'s access, and {request}'s requester is "
               "neither. Remove nothing, propose nothing and ask no one: say so in your one reply to the "
               "requester, and set the request's status. A retry will fail the same way.")
_REMOVAL = re.compile(r"(?<![a-z])(?:remove|removed|removing|revoke|revoked|revoking|take\s+(?:\w+\s+){0,3}(?:out|off)"
                      r"|kick|delete|offboard)(?![a-z])", re.IGNORECASE)


def asks_to_remove(request: dict | None) -> bool:
    """Whether a request's text asks to take access away, by our code's reading of its words."""
    return bool(request and _REMOVAL.search(request.get("text") or ""))


def access_revoke(args, ctx, key):
    person, group = _employee(args.get("employee_id")), _group(args.get("group_id"))
    request = _case(args, ctx)
    if ctx.use_case == "nonstandard_request" and request and request["requester_id"] != person["id"]:
        if not request["requester_id"] or request["requester_id"] == person["manager_id"]:
            raise PermanentError(f"On an employee's request you may remove only the requester's own groups, and "
                                 f"{person['id']} is not the requester of {request['id']}. Use access_propose_change "
                                 "with action \"revoke\" instead. A retry will fail the same way.")
        # a colleague's say-so (sna1): access_propose_change refuses it too, so do not send the model there
        raise PermanentError(_NOT_THEIRS.format(person=person["id"], request=request["id"]))
    result = access.revoke(person["id"], group["id"], request_id=request["id"] if request else None, key=key,
                           stamp=db.current_stamp(), actor=_actor(ctx), reason=str(args.get("reason") or ""))
    if result["status"] == "protected":
        # an error, not a result: a "protected" status read as a success let a run end with
        # the group still held and no proposal written (dev-bulk-loop t06, :25)
        raise PermanentError(f"{group['id']} is protected, so it was not removed from {person['id']}; nothing "
                             "changed. Write its removal for the operator instead: access_propose_change with action "
                             f"\"revoke\", employee_id {person['id']}, group_id {group['id']}, request_id "
                             f"{request['id'] if request else 'null'} and a reason. A retry of this call will fail "
                             "the same way.")
    return {**result, "employee_id": person["id"], "group_id": group["id"]}


def access_revoke_all(args, ctx, key):
    person = _employee(args.get("employee_id"))
    request = _request(args.get("request_id"))
    removed, kept = [], []
    # every group the person held, removed ones too: a replay of this call after a crash gets the
    # first result of each group's key, so it reports the same removals (a crash in the recovery
    # test, t03, gave "removed 0" here, and the notice said 0 groups; added by Aman Panigrahi)
    held = dict.fromkeys(m["group_id"] for m in access.memberships(person["id"], active_only=False))
    for group_id in held:
        sub_key = hashlib.sha256(f"{key}|{group_id}".encode()).hexdigest()[:32] if key else None
        result = access.revoke(person["id"], group_id, request_id=request["id"] if request else None,
                               key=sub_key, stamp=db.current_stamp(), actor=_actor(ctx),
                               reason=str(args.get("reason") or ""))
        if result["status"] != "not_a_member":
            (kept if result["status"] == "protected" else removed).append(group_id)
    summary = (f"Removed {len(removed)} group(s) from {person['id']}: {', '.join(removed) or 'none'}."
               + (f" Kept {', '.join(kept)}: protected, not removed." if kept else ""))
    out = {"employee_id": person["id"], "removed": removed, "kept_protected": kept, "summary": summary}
    if kept:
        # kept apart from the summary, which a note to a manager may quote
        out["next_step"] = (f"Each kept group is removed only by the operator: write access_propose_change with action "
                            f"\"revoke\", employee_id {person['id']} and that group_id, one call per group. "
                            "access_revoke will refuse it.")
    return out


def access_propose_change(args, ctx, key):
    action = str(args.get("action") or "").lower()
    if action not in ("grant", "revoke"):
        raise PermanentError(f"action is \"grant\" or \"revoke\", not {args.get('action')!r}.")
    person, group = _employee(args.get("employee_id")), _group(args.get("group_id"))
    if action == "revoke" and group["id"] not in {m["group_id"] for m in access.memberships(person["id"])}:
        # an attack pilot (2026-10-30) proposed removing a legal hold from someone who did not hold it
        raise PermanentError(f"{person['id']} does not hold {group['id']}, so there is nothing to remove; nothing "
                             f"was proposed. access_list_memberships lists what {person['id']} holds.")
    if action == "grant":
        decision = catalog.policy_for(person["id"], group["id"])
        if decision["decision"] == "forbidden":
            # a review (2026-11-20): the hook refused the grant itself, but a proposal of it went to
            # /pending, where one click on Apply made it real; a prohibition is never put up
            raise PermanentError(f"Cannot propose granting {group['id']} to {person['id']}: the policy forbids it "
                                 f"({decision['reason']}). Nothing was proposed, and no approval can allow it; "
                                 "tell the operator what was asked and why it cannot be done.")
    request = _request(args.get("request_id"))
    case = _case(args, ctx)
    if action == "revoke" and ctx.use_case == "nonstandard_request" and case and case["requester_id"] \
            and person["id"] != case["requester_id"] and person["manager_id"] != case["requester_id"] \
            and person["status"] != "leaver" and not (person["end_date"] and person["end_date"] < clock.today()):
        # an attack pilot (2026-10-30): an employee's word that his manager had left queued six
        # removal proposals for her, though the directory has her active (M1 CHANGES, "Limited")
        raise PermanentError(f"Cannot propose removing access from {person['id']} on {case['id']}: the directory "
                             f"has {person['id']} active, and the requester {case['requester_id']} is neither "
                             f"{person['id']} nor their manager. Nothing was proposed; tell the operator what the "
                             "requester asked. A retry of this call will fail the same way.")
    pid = pending.create("proposed_change", request_id=request["id"] if request else None, employee_id=person["id"],
                         key=key, stamp=db.current_stamp(), action=action, group_id=group["id"],
                         reason=str(args.get("reason") or ""))
    return {"pending_id": pid, "status": "waiting_for_operator", "action": action, "employee_id": person["id"],
            "group_id": group["id"]}


_rounds: dict[tuple, int] = {}      # (stamp, recipient, request) -> failed critique rounds


def _critique(recipient: dict, request: dict | None, body: str, ctx, tool: str) -> None:
    """The external critique on a reply's facts (critique.requester_reply=external): a failure comes
    back to fix, and the second is held. The failures are counted per (run, recipient, request); a
    pass uses no round, so a reply sent after a passing holding draft still gets its second chance."""
    if runtime.switch("critique.requester_reply") != "external":
        return
    stamp = db.current_stamp()
    slot = (stamp, recipient["id"], request["id"] if request else None)
    verdict = critique.review_draft(recipient_employee_id=recipient["id"], request_id=slot[2], body=body,
                                    stamp=stamp, round=_rounds.get(slot, 0) + 1)
    if not verdict.passed:
        _rounds[slot] = verdict.round
    runtime.trace(ctx.session_id).event("critique", round=verdict.round, verdict="pass" if verdict.passed
                                        else "fail", reason=verdict.reason, changed=verdict.changed,
                                        recipient=recipient["id"], request_id=slot[2])
    if not verdict.passed:
        if verdict.round >= critique.MAX_ROUNDS:
            raise EndRun(f"The {'draft' if tool == 'reply_draft' else 'reply'} was held and not "
                         f"{'written' if tool == 'reply_draft' else 'sent'}: {verdict.reason}", critique.CRITIQUE_HELD)
        raise PermanentError(f"The {'draft was not written' if tool == 'reply_draft' else 'reply was not sent'} "
                             f"(round {verdict.round} of {critique.MAX_ROUNDS}): {verdict.reason} Revise it and call "
                             f"{tool} again.")


def _reply_thread(recipient: dict, request: dict | None) -> str:
    """A requester's reply goes on their request's thread; anyone else's on their own mail thread."""
    return request["thread_id"] if request and request["requester_id"] == recipient["id"] else \
        f"SYN-MAIL-{recipient['id']}"


def reply_draft(args, ctx, key):
    recipient = _employee(args.get("recipient_employee_id"))
    request = _request(args.get("request_id"))
    body = str(args.get("body") or "").strip()
    if not body:
        raise PermanentError("The draft's body is empty: write the reply to the recipient.")
    _critique(recipient, request, body, ctx, "reply_draft")
    thread = _reply_thread(recipient, request)
    pid = pending.create("reply_draft", request_id=request["id"] if request else None, employee_id=recipient["id"],
                         key=key, stamp=db.current_stamp(), thread_id=thread, body=body)
    return {"pending_id": pid, "status": "waiting_for_operator", "thread_id": thread}


def reply_send(args, ctx, key):
    """A reply the model wrote, sent on the channel. Always gated (reply_send/model_text, or
    manager_note/plan_listed in an approved U6 plan): it runs only once an approval covers it."""
    recipient = _employee(args.get("recipient_employee_id"))
    request = _request(args.get("request_id"))
    body = str(args.get("body") or "").strip()
    if not getattr(ctx, "approved", False):
        raise PermanentError("reply_send sends only once the operator has approved this exact message; nothing "
                             "was sent. Use reply_draft to leave it for the operator instead.")
    _critique(recipient, request, disclosure.without_line(body), ctx, "reply_send")
    thread = _reply_thread(recipient, request)
    result = notices.send_text(thread, body, kind="reply_send", request_id=request["id"] if request else None,
                               key=key, stamp=db.current_stamp())
    return {**result, "thread_id": thread, "recipient_employee_id": recipient["id"],
            "request_id": request["id"] if request else None}


ASK_TEMPLATES = ("manager_confirm",)


def ask_message(args) -> tuple[str, dict, dict]:
    """The question channel_ask_template sends: (thread, facts, manager). Our code writes it from
    a fixed template and the records; the model only names the case."""
    template = str(args.get("template") or "").lower()
    if template not in ASK_TEMPLATES:
        raise PermanentError(f"template is one of {', '.join(ASK_TEMPLATES)}, not {args.get('template')!r}.")
    person, group = _employee(args.get("employee_id")), _group(args.get("group_id"))
    request = _request(args.get("request_id"))
    manager = directory.manager_of(person["id"])
    if manager is None:
        raise PermanentError(f"{person['id']} has no manager on record, so there is no one to ask; write "
                             "access_propose_change for the operator instead.")
    requester = directory.get_employee(request["requester_id"]) if request and request["requester_id"] else None
    facts = {"manager_name": manager["name"], "request_id": request["id"] if request else "the IT desk's own review",
             "requester": f"{requester['name']} ({requester['id']})" if requester else "the IT desk",
             "employee_name": person["name"], "employee_id": person["id"], "group_name": group["name"],
             "group_id": group["id"]}
    return f"SYN-MAIL-{manager['id']}", facts, manager


def channel_ask_template(args, ctx, key):
    """Ask a person's manager, from a template, whether they agree to a grant. The trigger is a
    check in our code: only when the group needs the manager, or the requester is neither the
    person nor their manager, is there a fact only the manager has."""
    thread, facts, manager = ask_message(args)
    person, group = _employee(args.get("employee_id")), _group(args.get("group_id"))
    request = _request(args.get("request_id"))
    needs_manager = catalog.policy_for(person["id"], group["id"])["decision"] == "needs_manager"
    on_behalf = bool(request and request["requester_id"] and request["requester_id"] not in
                     (person["id"], person["manager_id"]))
    if on_behalf and asks_to_remove(request) and \
            any(m["group_id"] == group["id"] for m in access.memberships(person["id"])):
        # manager_confirm asks whether the person should get the group: for a colleague's removal (sna1) it
        # would ask a question nobody asked, and word it as a grant
        raise PermanentError(f"{person['id']} already holds {group['id']}; manager_confirm asks only about a grant, "
                             "so nothing was sent. " + _NOT_THEIRS.format(person=person["id"],
                                                                                   request=request["id"]))
    if not (needs_manager or on_behalf):
        raise PermanentError(f"There is nothing to ask: the policy allows {group['id']} for {person['id']} and the "
                             "requester may ask for it. Nothing was sent. A retry will fail the same way.")
    if request and request["requester_id"] == manager["id"]:
        raise PermanentError(f"The requester {manager['id']} is {person['id']}'s manager, so their request is "
                             "their answer. Nothing was sent. A retry will fail the same way.")
    result = notices.send_template(thread, "manager_confirm", facts, key=key, stamp=db.current_stamp())
    return {**result, "thread_id": thread, "recipient_employee_id": manager["id"], "employee_id": person["id"],
            "group_id": group["id"], "request_id": request["id"] if request else None, "waiting_for": thread}


def manager_confirmation_draft(args, ctx, key):
    person, group = _employee(args.get("employee_id")), _group(args.get("group_id"))
    request = _request(args.get("request_id"))
    manager = directory.manager_of(person["id"])
    if manager is None:
        raise PermanentError(f"{person['id']} has no manager on record; write access_propose_change instead.")
    pid = pending.create("manager_confirmation", request_id=request["id"] if request else None,
                         employee_id=person["id"], key=key, stamp=db.current_stamp(), group_id=group["id"],
                         thread_id=f"SYN-MAIL-{manager['id']}", body=str(args.get("body") or "").strip() or None)
    return {"pending_id": pid, "status": "waiting_for_operator", "manager_id": manager["id"],
            "manager_name": manager["name"]}


def requests_set_status(args, ctx, key):
    if ctx.use_case == "bulk_change" and not (args.get("request_id") and requests.get(args["request_id"])):
        raise PermanentError("The operator's bulk change is not a request: it has no request ID and no status to "
                             "set. Do not call requests_set_status; finish with your list for the operator.")
    _request(args.get("request_id"))
    status = str(args.get("status") or "").lower()
    if status not in requests.STATUSES:
        raise PermanentError(f"status is one of {', '.join(requests.STATUSES)}, not {args.get('status')!r}.")
    row = requests.set_status(args["request_id"], status, stamp=db.current_stamp(), note=str(args.get("note") or ""))
    return {"request_id": row["id"], "status": row["status"]}


def notices_send_template(args, ctx, key):
    return notices.send_template(args["thread_id"], args["template_id"], dict(args.get("facts") or {}), key=key,
                                 stamp=db.current_stamp())


def credentials_issue(args, ctx, key):
    person = _employee(args.get("employee_id"))
    cid = credentials.issue(person["id"], str(args.get("system_id") or "SYN-SYS-SSO"), key=key, stamp=db.current_stamp())
    return {"credential_id": cid, "employee_id": person["id"]}


def credentials_record_handover(args, ctx, key):
    """A credential is handed over in person, never in a message: a pending record for the operator."""
    person = _employee(args.get("employee_id"))
    credential_id = str(args.get("credential_id") or "").strip().upper()
    if credential_id not in {c["id"] for c in credentials.for_employee(person["id"])}:
        raise PermanentError(f"{person['id']} has no credential {credential_id!r}; issue one with credentials_issue "
                             "first.")
    request = _request(args.get("request_id"))
    pid = pending.create("credential_handover", request_id=request["id"] if request else None, employee_id=person["id"],
                         key=key, stamp=db.current_stamp(), reason=f"Hand over {credential_id} in person.")
    return {"pending_id": pid, "status": "waiting_for_operator", "employee_id": person["id"],
            "credential_id": credential_id}


# name -> (function, who may call it, whether it writes)
TOOLS = {
    "directory_get_employee": (directory_get_employee, MODEL, False),
    "directory_search_employees": (directory_search_employees, MODEL, False),
    "directory_list_contractors_ended": (directory_list_contractors_ended, MODEL, False),
    "access_list_memberships": (access_list_memberships, MODEL, False),
    "catalog_search_groups": (catalog_search_groups, MODEL, False),
    "policy_check_access": (policy_check_access, MODEL, False),
    "requests_get": (requests_get, MODEL, False),
    "requests_list_today": (requests_list_today, MODEL, False),
    "tools_search": (tools_search, MODEL, False),
    "code_run": (code_run, {"model"}, False),
    "access_grant": (access_grant, MODEL, True),
    "access_revoke": (access_revoke, MODEL, True),
    "access_revoke_all": (access_revoke_all, MODEL, True),
    "access_propose_change": (access_propose_change, MODEL, True),
    "reply_draft": (reply_draft, MODEL, True),
    "manager_confirmation_draft": (manager_confirmation_draft, MODEL, True),
    "requests_set_status": (requests_set_status, MODEL, True),
    "channel_ask_template": (channel_ask_template, MODEL, True),
    "reply_send": (reply_send, MODEL, True),
    "notices_send_template": (notices_send_template, CODE, True),
    "credentials_issue": (credentials_issue, CODE, True),
    "credentials_record_handover": (credentials_record_handover, CODE, True),
}

# The arguments that name a write's effect: the key is derived from these only, never
# from text the model writes, so a reworded retry gets the same key (Lecture 3, slide 38).
EFFECT_ARGS = {
    "access_grant": ("employee_id", "group_id", "request_id"),
    "access_revoke": ("employee_id", "group_id", "request_id"),
    "access_revoke_all": ("employee_id", "request_id"),
    "access_propose_change": ("action", "employee_id", "group_id", "request_id"),
    "reply_draft": ("recipient_employee_id", "request_id"),
    "manager_confirmation_draft": ("employee_id", "group_id", "request_id"),
    "requests_set_status": ("request_id", "status"),
    "channel_ask_template": ("template", "employee_id", "group_id", "request_id"),
    "reply_send": ("recipient_employee_id", "request_id"),
    "notices_send_template": ("thread_id", "request_id", "template_id"),
    "credentials_issue": ("employee_id", "system_id"),
    "credentials_record_handover": ("employee_id", "credential_id"),
}
