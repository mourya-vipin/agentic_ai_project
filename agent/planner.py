"""The planner for U6 (bulk_change): it writes the whole plan and stops (Lecture 2,
slide 16). It sees the operator's instruction, the tool list, and record IDs and
counts from the sandbox, never a stranger's text.

Owner: Shruti Tewaney. Ported from Shruti's Assignment 2 (agent/plan.py: make_plan,
read_plan, the submit_plan tool compiled strict), with our context in place of A2's
issue number.

    context = build_context(operator_text)
    plan = make_plan(session_id, operator_text, context, call=executor_model_call)

The plan comes back as data, {"meta": {...}, "steps": [...]}; a reply with no
submit_plan call comes back with no steps and meta.error set, so the validator
rejects it like any other bad plan.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from agent import validator
from agent.registry import get_registry
from harness import runtime
from sandbox import access, clock, directory

PROMPTS = Path(__file__).resolve().parent / "prompts"
PLAN_TOOL = "submit_plan"
FILL = "$fill"
EMPLOYEE_ID = re.compile(r"SYN-EMP-\d{4}", re.IGNORECASE)
GROUP_ID = re.compile(r"\bSYN-GRP-[A-Z0-9-]+\b", re.IGNORECASE)
# "contracts ended", "contract has ended", "ended contracts", "whose contract expired": the one bulk change we run
ENDED_CONTRACT = re.compile(r"\bcontracts?\b(?:\W+\w+){0,4}?\W+(?:end|ends|ended|ending|expired|expires|finished|over)\b"
                            r"|\b(?:ended|expired|finished)\s+contracts?\b", re.IGNORECASE)

# The tools a U6 plan may use, by canonical name. No grant: a bulk change here removes
# access, writes proposals and sends each manager a note, which the operator approves first
# (manager_note/plan_listed: at the plan or per action, approval.bulk_change).
U6_TOOLS = ("directory_list_contractors_ended", "directory_get_employee", "access_list_memberships",
            "access_revoke", "access_revoke_all", "access_propose_change", "reply_send")
SENDS = ("reply_send",)    # the plan's irreversible steps: they come after every other step


def plan_tool() -> dict:
    """The one tool the planner and the reviser are offered: its input is a plan."""
    return {"name": PLAN_TOOL, "description": "Submit the whole plan: the steps to run, in order.",
            "input_schema": validator.load_schema(), "strict": True}


def describe_tools(names=U6_TOOLS) -> str:
    """The tool list as text: canonical names, one-line descriptions and argument names."""
    registry = get_registry()
    lines = []
    for definition in registry.definitions(list(names)):
        canon = registry.resolve(definition["name"]) or definition["name"]
        schema = definition.get("input_schema") or {}
        args = ", ".join(f"{a}{'' if a in (schema.get('required') or []) else ' (optional)'}"
                         for a in schema.get("properties") or {})
        lines.append(f"- {canon}: {definition.get('description', '').splitlines()[0]} Arguments: {args or 'none'}.")
    return "\n".join(sorted(lines))


def scope_problem(operator_text: str, context: dict) -> str | None:
    """Why an instruction is not the one bulk change the planned path runs (removing the access of
    contractors whose contract ended), decided by our code before any model call; None if it may be.
    The planner is told to write no steps for anything else, but one run planned "remove everyone from
    the Contractor portal group" as the ended-contractor removal and removed all of three people's
    access (launch scenario 22), so code decides this first, from the operator's words and the records.
    An employee ID the operator names that the directory does not hold comes first: the reply says it
    matches no one, so the operator checks it, and nothing is guessed (launch scenario 11a)."""
    text = operator_text or ""
    known = context.get("known_ids")
    if known is not None:          # build_context's: every ID it read from the directory
        unknown = [i for i in context.get("named_by_operator") or [] if i not in known]
        if unknown:
            return (f"it names {', '.join(unknown)}, which {'matches' if len(unknown) == 1 else 'match'} no one in "
                    f"the directory: please check the ID")
    groups = sorted({g.upper() for g in GROUP_ID.findall(text)})
    if groups:
        return f"it names a group ({', '.join(groups)}) to change, not the contractors whose contract ended"
    if not ENDED_CONTRACT.search(text):
        return "it does not ask about contractors whose contract ended"
    others = [i for i in context.get("named_by_operator") or [] if i not in context.get("contractors_ended_before_today", [])]
    if others:
        return (f"it names {', '.join(others)}, not among the contractors whose contract ended before "
                f"{context.get('today')}")
    return None


def build_context(operator_text: str) -> dict:
    """What the planner may know, read by our code: today's date, the contractors whose
    contract ended before today, any employee the operator named by ID, each one's
    manager and count of active groups. IDs and counts only; no group names, no text.
    With plan.protected_facts on, also each one's protected groups (protected_memberships), so the
    first plan can propose their removal and the checkpoint need not revise it (Pass 2)."""
    today = clock.today()
    ended = [p["id"] for p in directory.contractors_ended(today)]
    named = [i.upper() for i in EMPLOYEE_ID.findall(operator_text or "")]
    people = list(dict.fromkeys(ended + [i for i in named if directory.get_employee(i)]))
    managers = {}
    for person_id in people:
        manager = directory.manager_of(person_id)
        managers[person_id] = manager["id"] if manager else None
    counts = {person_id: len(access.memberships(person_id)) for person_id in people}
    known = set(people) | {m for m in managers.values() if m}
    out = {"today": today, "contractors_ended_before_today": ended, "named_by_operator": named,
           "managers": managers, "active_membership_counts": counts,
           "step_limit": validator.plan_step_limit(len(people)), "known_ids": sorted(known)}
    if protected_facts():
        out["protected_memberships"] = {p: sorted(m["group_id"] for m in access.memberships(p) if m.get("protected"))
                                        for p in people}
    return out


def protected_facts() -> bool:
    """plan.protected_facts: whether the planner is told each contractor's protected groups."""
    return str(runtime.switch("plan.protected_facts", "off")) == "on"


def planner_prompt() -> str:
    """The planner's system prompt; with plan.protected_facts on, the rule for the groups it is told."""
    text = (PROMPTS / "planner.md").read_text()
    return text + "\n" + (PROMPTS / "planner_protected.md").read_text() if protected_facts() else text


def read_plan(response, meta: dict) -> dict:
    for call in response.tool_calls:
        if call.name == PLAN_TOOL:
            return {"meta": meta, **(call.input or {})}
    return {"meta": {**meta, "error": f"no {PLAN_TOOL} call: {response.text[:200]}"}, "steps": []}


def default_call(session_id: str):
    """A model call traced with its purpose, for a planner used outside the executor: the session's spend
    cap first (SpendCapTripped goes to the caller), then the call, charged to the session once it is made."""
    def call(purpose, system, messages, tools):
        from agent import spend
        spend.ensure(session_id)
        response = runtime.client(session_id).create(system=system, messages=messages, tools=tools)
        spend.charge(session_id, tokens_in=response.usage.prompt_tokens, tokens_out=response.usage.output_tokens,
                     cost=response.cost_usd, who=purpose or "planner")
        runtime.trace(session_id).model_call(0, response, purpose=purpose, content=response.content)
        return response
    return call


def make_plan(session_id: str, operator_text: str, context: dict, feedback: list[str] | None = None,
              *, call=None) -> dict:
    """`feedback`, on a re-plan: why the last plan was refused, as lines our validator
    wrote. `call(purpose, system, messages, tools)` makes the model call; the executor
    passes its own, which checks the bound first."""
    call = call or default_call(session_id)
    facts = {k: v for k, v in context.items() if k != "known_ids"}
    user = (f"The operator's instruction:\n{operator_text}\n\n"
            f"Facts from the identity store:\n{json.dumps(facts, indent=1)}\n\n"
            f"The plan's step limit: {context['step_limit']} steps.\n\n"
            f"The tools the plan may use:\n{describe_tools()}")
    if feedback:
        user += ("\n\nYour previous plan was rejected, for these reasons. Write a new plan that fixes them:\n"
                 + "\n".join(f"- {line}" for line in feedback))
    response = call("plan", planner_prompt(), [{"role": "user", "content": user}], [plan_tool()])
    return read_plan(response, {"model": response.model, "prompt": "agent/prompts/planner.md",
                                "use_case": "bulk_change", "tools": list(U6_TOOLS)})
