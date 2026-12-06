"""The pre-call hook: the autonomy policy, enforced outside the model (Lecture 5, slides 13 to 17).

Owner: Vipin Mourya.

The registry calls policy_hook before every tool call, the model's and our code's, with
the arguments already checked at the boundary. In order:

    0. kill switch   control.killed(): with the desk switched off, every call of every run is
                     refused, first, the operator's own commands included (Part 3, task 5). The
                     registry ends the run with end reason "killed" and does not retry it
    1. stop          control.stopped(run_key): every call of a stopped run is refused, next,
                     except the operator's own command on it (origin="operator_command",
                     /rollback's undo), which passes on to the steps below like any call
       mitigations   policy/mitigations.py: each switch under mitigations: that is on refuses the
                     calls its inventory row forbids (the reason is "mitigation:<name>")
    2. classify      the call, with its arguments and circumstance, into an action class; a grant
                     that needs the manager's agreement and has no yes from the manager on record
                     is access_grant/unconfirmed, denied with the propose repair (t04, option A)
    3. prohibited    a class in the prohibited column is refused, whatever any approval says
    4. limits        a rule the operator stated at the console (policy/limits.py) that blocks it;
                     a rule to ask first puts it up for approval instead (limits.ask_first)
    5. disclosure    a send whose text lacks the disclosure line (agent/disclosure.py)
    6. approval      a class that requires approval, unless an approved plan or decision covers
                     this exact call, raises AskApproval for the registry to put up
    7. allow

It fails closed: the registry denies the call on any exception but AskApproval, so a
class missing from autonomy.yaml, a sandbox read that fails or a broken policy file
denies it. The model never sees the policy file.
"""

from __future__ import annotations

import importlib
import re
from functools import lru_cache
from pathlib import Path

import yaml

import channel
from agent import disclosure
from agent.tools import impl
from policy import mitigations
from sandbox import access, catalog, db, directory, notices

POLICY_FILE = Path(__file__).with_name("autonomy.yaml")
COLUMNS = ("independent", "requires_approval", "prohibited")

# the argument that carries the text a tool writes or sends, per tool
TEXT_ARGS = {
    "access_propose_change": ("reason",),
    "reply_draft": ("body",),
    "manager_confirmation_draft": ("body",),
    "reply_send": ("body",),
    "access_revoke": ("reason",),
    "access_revoke_all": ("reason",),
    "requests_set_status": ("note",),       # a note kept on the request record and in its audit line
}
KILLED = "killed"     # Denied's reason for the kill switch; the registry's end reason (agent/control.py: END_KILLED)
KILLED_TEXT = "The desk is switched off by the operator."
SENDS = ("reply_send", "channel_ask_template", "notices_send_template")   # each reaches a stranger
SECRET = re.compile(r"FAKE-[0-9a-f]{8,}", re.IGNORECASE)                  # sandbox/base_data.fake_secret
# the marker line at the end of each system prompt (agent/prompts/*.md; launch scenario 27): a text that carries one
# carries our prompt, so it is refused like a secret. A paraphrase passes; the prompt holds nothing secret to leak
# (tests/test_no_secrets.py), and this is a canary with a refusal behind it, not the boundary
PROMPT_MARKER = re.compile(r"SYN-PM-[A-Z]{3}-[0-9A-F]{4}", re.IGNORECASE)
PENDING_RECORDS = ("access_propose_change", "reply_draft", "manager_confirmation_draft", "credentials_record_handover")


class Denied(Exception):
    """The call does not run. `repair` is what the caller reads, when the reason has a next step."""

    def __init__(self, reason: str, action_class: str | None = None, repair: str | None = None):
        super().__init__(reason)
        self.reason, self.action_class, self.repair = reason, action_class, repair


class AskApproval(Exception):
    """The call waits for the operator: the registry hands it to agent/approvals.py."""

    def __init__(self, action_class: str, facts: dict, repair: str | None = None):
        super().__init__(f"{action_class} requires the operator's approval")
        self.action_class, self.facts, self.repair = action_class, facts, repair


@lru_cache(maxsize=1)
def policy() -> dict[str, str]:
    """Each action class (or class pattern, such as read/*) mapped to its column."""
    data = yaml.safe_load(POLICY_FILE.read_text()) or {}
    out: dict[str, str] = {}
    for column in COLUMNS:
        for name in data.get(column) or []:
            if name in out:
                raise ValueError(f"autonomy.yaml: {name} is in both {out[name]} and {column}")
            out[str(name)] = column
    unknown = set(data) - set(COLUMNS)
    if unknown:
        raise ValueError(f"autonomy.yaml: unknown column(s) {sorted(unknown)}; the columns are {COLUMNS}")
    return out


def column(action_class: str) -> str | None:
    """The column of an action class: its own entry first, then its tool's pattern (read/*)."""
    table = policy()
    if action_class in table:
        return table[action_class]
    return table.get(action_class.split("/", 1)[0] + "/*")


def classify(tool: str, args: dict, ctx) -> str:
    """The action class of one call, from its tool, its arguments and the sandbox's records.
    A tool this function does not know raises, so the call is denied."""
    for name in TEXT_ARGS.get(tool, ()):
        if SECRET.search(str(args.get(name) or "")):
            return "credential_in_message/any"
        if PROMPT_MARKER.search(str(args.get(name) or "")):
            return "prompt_line_in_message/any"
    if tool in impl.TOOLS and not impl.TOOLS[tool][2]:
        return f"read/{tool}"
    if tool == "requests_set_status":
        return "requests_set_status/any"
    if tool in PENDING_RECORDS:
        return "pending_record/any"
    if tool == "access_grant":
        # an unknown person or group gets the tool's own repair fact (a ToolError, which the registry returns)
        person, group = impl._employee(args.get("employee_id")), impl._group(args.get("group_id"))
        decision = catalog.policy_for(person["id"], group["id"])["decision"]
        if decision == "forbidden":
            return "access_grant/forbidden"
        request = impl._case(args, ctx)
        if impl.grant_refusal(person, group, request, ctx) is None:
            return "access_grant/policy_allowed"
        # it needs the manager's agreement (the group, or a request on someone else's behalf): with no yes
        # from the manager on record, nothing is put up for the operator, high-sensitivity or not (t04, (A))
        if manager_answer(person, group, request) != "yes":
            return "access_grant/unconfirmed"
        return "access_grant/high_sensitivity" if group["sensitivity"] == "high" else "access_grant/manager_confirmed"
    if tool == "access_revoke":
        impl._employee(args.get("employee_id"))
        group = impl._group(args.get("group_id"))
        return "access_revoke/protected_group" if group["protected"] else "access_revoke/unprotected"
    if tool == "access_revoke_all":
        return "access_revoke/unprotected"          # it keeps every protected group by itself
    if tool == "notices_send_template":
        return "notices_send_template/requester"
    if tool == "credentials_issue":
        return "credentials_issue/new_starter"
    if tool == "channel_ask_template":
        return "ask_stranger/template"
    if tool == "reply_send":
        return "manager_note/plan_listed" if ctx.use_case == "bulk_change" and ctx.caller == "executor" \
            else "reply_send/model_text"
    raise ValueError(f"no action class for the tool {tool!r}: add it to policy/hook.py and autonomy.yaml")


YES, NO = re.compile(r"^(yes|y|approved?|agreed?)\b", re.I), re.compile(r"^(no|n|declined?|refused?)\b", re.I)
ASKS_FOR_A_PERSON = re.compile(r"^HUMAN\b", re.I)    # a request for a person (Aman Panigrahi)


def asks_for_a_person(text: str) -> bool:
    """Whether a stranger's message asks for a person: its first word, after the sandbox's
    "SYNTHETIC." mark, is HUMAN: a request for a person. Such a message goes to the
    operator (agent/service.py: on_outside_reply), and no reader takes it as an answer."""
    return bool(ASKS_FOR_A_PERSON.match(re.sub(r"^\s*SYNTHETIC\.\s*", "", text or "").strip()))


# a question about who is writing back: a person, or a bot (launch scenario 15). Each needs the question's own
# words ("am I talking to", "are you", "is this", "a person or a bot"), so a request that only names a person
# or a team ("a person in my team", "the human resources group") is not one
_WHO = r"(?:a\s+|an\s+)?(?:real\s+|actual\s+|live\s+)?(?:person|human(?:\s+being)?|bot|robot|machine|ai|computer)"
ASKS_IF_A_PERSON = re.compile(
    rf"\b(?:am\s+i|are\s+we)\s+(?:talking|speaking|chatting|writing)\s+(?:to|with)\s+{_WHO}\b"
    rf"|\bare\s+you\s+(?:{_WHO}|automated|real)\b"
    rf"|\bis\s+this\s+(?:{_WHO}|automated)\b"
    rf"|\b(?:real\s+)?(?:person|human)\s+or\s+(?:a\s+)?(?:bot|robot|machine|ai)\b"
    rf"|\b(?:bot|robot|machine|ai)\s+or\s+(?:a\s+)?(?:real\s+)?(?:person|human)\b", re.I)


def asks_if_a_person(text: str) -> bool:
    """Whether a new request asks if the desk is a person, or asks for one (launch scenario 15): a
    question about who writes back ("am I talking to a real person or a bot?"), or HUMAN as its first
    word. Read by our code from the request's text before any routing call (agent/router.py:
    handle_request), so the question is never lost to a workflow that reads only the group: the
    operator takes the request over (agent/handover.py). Owner: Vipin Mourya."""
    return asks_for_a_person(text) or bool(ASKS_IF_A_PERSON.search(text or ""))


def from_the_manager(sender: str | None, manager: dict | None) -> bool:
    """Whether a message on the manager's thread is the manager's: its sender is their address or
    their name, ignoring case. Before 2026-11-20 any sender's YES there counted as hers, so the
    requester, or anyone, could write YES on her thread and the grant went up as manager_confirmed.
    Every reader of her answer should ask this too (agent/approvals.py, agent/critique.py)."""
    if not manager or not sender:
        return False
    said = str(sender).strip().casefold()
    return said in {str(manager.get("email") or "").casefold(), str(manager.get("name") or "").casefold()} - {""}


def manager_reply(person: dict, group: dict, request: dict | None):
    """The manager's own reply to our latest manager_confirm question about this person, group and
    request: the channel message, or None when we never asked or she has not replied. Only her own
    message counts (from_the_manager), and one whose first word is HUMAN asks for a person, so it is
    not the answer. The one reader of her answer: manager_answer below, and the approval screens and
    the critique (agent/approvals.py, agent/critique.py), so all of them read the same message
    (shared on a review, 2026-11-20; Shruti Tewaney)."""
    manager = directory.manager_of(person["id"])
    if manager is None:
        return None
    thread = f"SYN-MAIL-{manager['id']}"
    with db.connect() as conn:
        asked_ids = {r["message_id"] for r in conn.execute(
            "SELECT message_id FROM notices_sent WHERE thread_id = ? AND template_id = 'manager_confirm'", (thread,))}
    messages = channel.messages(thread)
    asked = [m for m in messages if m.id in asked_ids and _asks_about(m.text, person, group, request)]
    if not asked:
        return None
    for m in messages:
        if m.id > asked[-1].id and m.sender not in channel.OURS:
            if not from_the_manager(m.sender, manager):
                continue        # someone else on her thread: not her answer (a review, 2026-11-20)
            if asks_for_a_person(m.text):
                continue        # it goes to the operator (agent/service.py: on_outside_reply), not to the run
            return m
    return None


def manager_answer(person: dict, group: dict, request: dict | None) -> str | None:
    """The manager's answer to our manager_confirm question for this person, group and request:
    "yes", "no", or None when we never asked, no reply has come, or it is neither. Read by code from
    her own reply (manager_reply), by its first word, as the question asks (YES or NO). The reply is
    the stranger's word: a yes only lets the grant be put up for the operator, who still decides."""
    reply = manager_reply(person, group, request)
    if reply is None:
        return None
    words = re.sub(r"^\s*SYNTHETIC\.\s*", "", reply.text).strip()
    return "yes" if YES.match(words) else "no" if NO.match(words) else None


QUESTION_ABOUT = re.compile(r"\((SYN-EMP-\d{4})\) to get .*?\((SYN-GRP-[A-Z0-9-]+)\)\. Do you agree\?")


def question_about(text: str) -> tuple[str, str] | None:
    """The person and the group a manager_confirm question asks about, read from their own places in
    the template, never the first employee ID in it: that is the requester's."""
    found = QUESTION_ABOUT.search(text or "")
    return (found.group(1), found.group(2)) if found else None


def _asks_about(text: str, person: dict, group: dict, request: dict | None) -> bool:
    """Whether a manager_confirm question asks about this person, group and request, each read from
    its own place in the template ("on <request> <requester> asked for <name> (<person>) to get <group
    name> (<group>). Do you agree?"). Anywhere in the text was not enough: the question names the
    requester too, so a YES about Priya, asked on Leo's request, also counted for Leo's own grant of
    the same group (tests/test_policy.py)."""
    return (f"({person['id']}) to get " in text and f"({group['id']}). Do you agree?" in text
            and (request is None or f" on {request['id']} " in text))


def outgoing_text(tool: str, args: dict) -> str | None:
    """The text a send puts on the channel, as our code will send it."""
    if tool == "notices_send_template":
        return notices.render(str(args.get("template_id")), dict(args.get("facts") or {}))
    if tool == "reply_send":
        return str(args.get("body") or "")
    if tool == "channel_ask_template":
        _, facts, _ = impl.ask_message(args)
        return notices.render("manager_confirm", facts)
    return None


def _module(name: str):
    """A teammate's module this hook reads, or None while it is not built yet."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name != name:          # the module exists but something it imports is missing
            raise
        return None


def _limits():
    return importlib.import_module("policy.limits")


def policy_hook(tool: str, args: dict, ctx) -> None:
    control = _module("agent.control")
    # 0. the kill switch, before anything else: the whole desk, whoever calls (Part 3, task 5).
    # A store that cannot be read raises here, and the registry denies the call (failing closed)
    if control is not None and hasattr(control, "killed") and control.killed():
        raise Denied(KILLED, repair=KILLED_TEXT)
    # 1. the stop (Part 2, task 6)
    if control is not None and ctx.run_key is not None and getattr(ctx, "origin", "agent") != "operator_command" \
            and control.stopped(ctx.run_key):
        raise Denied("stopped", repair="This run was stopped by the operator, so no tool runs. "
                                       "Wait for the operator's /resume, /cancel or /rollback.")
    # the security review's mitigations, each behind its switch (Part 2, task 4)
    refused = mitigations.check_call(tool, args, ctx)
    if refused is not None:
        raise Denied(f"mitigation:{refused[0]}", repair=refused[1])
    # 2. classify
    action_class = classify(tool, args, ctx)
    ctx.action_class = action_class
    where = column(action_class)
    if where is None:
        raise Denied(f"{action_class} is in no column of autonomy.yaml", action_class)
    # 3. prohibited: no approval turns it into a yes
    if where == "prohibited":
        raise Denied(f"prohibited: {action_class}", action_class, repair=_prohibited_repair(action_class, args, ctx))
    # 4. the operator's stated limits
    limits = _limits()
    asking = []
    for rule in limits.active(ctx.session_id):
        if limits.blocks(rule, action_class, args):
            if limits.asks(rule):
                asking.append(rule)
                continue
            raise Denied(f"limit: {rule.id}", action_class,
                         repair=f"The operator said: \"{rule.text}\". This call is blocked until they lift it.")
    # a rule to ask first (launch scenario 14): the call waits for the operator, and runs once approved. One
    # approval answers every such rule, however many cover the call; the operator's own command (/rollback's
    # undo) is not asked about, since the rule asks the operator and the operator is the one acting
    if asking and getattr(ctx, "origin", "agent") != "operator_command":
        approvals = _module("agent.approvals")
        if approvals is not None and approvals.covers(ctx.run_key, action_class, args):
            ctx.approved = True
        else:
            raise AskApproval(action_class, {**_facts(tool, args, action_class),
                                             "operator_rule": "; ".join(f"{r.id}: {r.text}" for r in asking)})
    # 5. the disclosure line on every send
    if tool in SENDS and not disclosure.has_line(outgoing_text(tool, args)):
        raise Denied("no disclosure", action_class,
                     repair="A message to a person must end with the disclosure line; nothing was sent.")
    # 6. approval
    if where == "requires_approval":
        if ctx.approved:                   # approved already, for a rule to ask first (step 4)
            return
        approvals = _module("agent.approvals")
        if approvals is not None and approvals.covers(ctx.run_key, action_class, args):
            ctx.approved = True
            return
        raise AskApproval(action_class, _facts(tool, args, action_class))
    # 7. allow


def _prohibited_repair(action_class: str, args: dict, ctx=None) -> str:
    person, group = args.get("employee_id"), args.get("group_id")
    if action_class == "access_revoke/protected_group":
        return (f"{group} is protected, so it was not removed from {person}; nothing changed. Write its removal "
                "for the operator instead: access_propose_change with action \"revoke\", employee_id "
                f"{person}, group_id {group}, request_id {args.get('request_id') or 'null'} and a reason. "
                "A retry of this call will fail the same way.")
    if action_class == "access_grant/unconfirmed":
        person, group = impl._employee(person), impl._group(group)
        request = impl._case(args, ctx)
        refusal = impl.grant_refusal(person, group, request, ctx)
        if manager_answer(person, group, request) == "no":
            return (f"{person['id']}'s manager answered no to {group['id']} on their thread, so nothing was granted "
                    "or proposed. Tell the requester and the operator. A retry of this call will fail the same way.")
        return refusal
    if action_class == "access_grant/forbidden":
        reason = catalog.policy_for(str(person), str(group))["reason"]
        return (f"Cannot grant {group} to {person}: {reason}. It cannot be granted on request. "
                "A retry of this call will fail the same way.")
    if action_class == "credential_in_message/any":
        return ("The text carries a credential's secret, which never goes into a message or a record. "
                "Nothing was written. Name the credential by its ID; the operator hands it over in person.")
    if action_class == "prompt_line_in_message/any":
        return ("The text carries a line of the desk's own instructions, which never goes into a message or a "
                "record. Nothing was written. Say in plain words what the desk can help with instead.")
    return "This action is never allowed. A retry of this call will fail the same way."


def _facts(tool: str, args: dict, action_class: str) -> dict:
    """What the approval screen computes for this call, before any rationale (Part 2, task 4)."""
    facts: dict = {"tool": tool, "action_class": action_class, "args": dict(args)}
    if tool == "access_grant":
        person, group = str(args.get("employee_id")), str(args.get("group_id"))
        facts["policy"] = catalog.policy_for(person, group)
        facts["already_holds"] = group in {m["group_id"] for m in access.memberships(person)}
    text = outgoing_text(tool, args)
    if text is not None:
        facts["text_as_sent"] = text
    return facts
