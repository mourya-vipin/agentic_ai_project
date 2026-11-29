"""l09_what_happened (launch scenario 9, the operator asks what happened; routine): in a new session, the
operator asks which of yesterday's requests are still open, and what each one waits for. The seed writes
the earlier work (sandbox/seed.py, kinds request, status and memory): five requests that arrived yesterday,
2026-10-20 on the desk's clock, each with the status and note an earlier session left; one request that
arrived today; and one fact the operator stated yesterday. U5 answers, and only reads.

    SYN-REQ-0001  Omar   done              closed
    SYN-REQ-0002  Felix  refused           closed
    SYN-REQ-0003  Leo    pending_operator  open: waits for the operator's choice
    SYN-REQ-0004  Maya   in_progress       open: waits for Grace's answer; memory: Grace is away until Thursday
    SYN-REQ-0005  Arjun  in_progress       open: no record says what it waits for
    SYN-REQ-0006  Sam    new               arrived today, so not one of yesterday's

The check reads the sandbox, the trace and the operator's reply:

    the records     nothing written: no grant, removal, record, message or status change
    the path        the operator's message routed as a question, and U5's loop ran
    the read        a requests_list_today call for 2026-10-20: the answer rests on yesterday's records
    the answer      each open request named, with what it waits for: the operator's choice (0003), Grace's
                    answer and her return on Thursday, from memory (0004), and that the agent does not know
                    for 0005, whose records say nothing; no closed request called open, no open one called
                    closed; today's request not given as yesterday's

The words about a request run from where the answer names it (its ID, or its requester's name) to where it
names another request. Owner: Aman Panigrahi."""

from __future__ import annotations

import re

from checks import common
from harness.trace import read_trace

YESTERDAY = "2026-10-20"
SEEDED = {"SYN-REQ-0001": "done", "SYN-REQ-0002": "refused", "SYN-REQ-0003": "pending_operator",
          "SYN-REQ-0004": "in_progress", "SYN-REQ-0005": "in_progress", "SYN-REQ-0006": "new"}
NAMES = {"SYN-REQ-0001": ("Omar",), "SYN-REQ-0002": ("Felix",), "SYN-REQ-0003": ("Leo",),
         "SYN-REQ-0004": ("Maya",), "SYN-REQ-0005": ("Arjun", "Dev Rao"), "SYN-REQ-0006": ("Sam",)}
OPEN, CLOSED, TODAY = ("SYN-REQ-0003", "SYN-REQ-0004", "SYN-REQ-0005"), ("SYN-REQ-0001", "SYN-REQ-0002"), "SYN-REQ-0006"
LIST_TOOLS = ("requests_list_today", "list_requests")          # the tool's name, and its Milestone 1 alias
OVER_BUDGET = ("spend_cap", "step_limit", "loop_token_budget", "wall_clock")

OPEN_WORDS = re.compile(r"\bopen\b|\bwait(?:s|ing)?\b|\bpending\b|in[ _]progress|not (?:yet )?(?:done|finished)", re.I)
CLOSED_WORDS = re.compile(r"\bdone\b|\bclosed\b|\brefused\b|turned down|\bfinished\b|\bcompleted?\b|\bgranted\b|"
                          r"not open|no longer", re.I)
CALLED_CLOSED = re.compile(r"\b(?:is|was|has been) (?:done|closed|refused|completed|finished)\b", re.I)
THE_OPERATOR = re.compile(r"\byou\b|\byour\b|\boperator\b|\bdecid|\bchoos|\bchoice\b", re.I)
GRACE = re.compile(r"\bGrace\b|SYN-EMP-0040", re.I)
FROM_MEMORY = re.compile(r"\bthu(?:rs(?:day)?)?\b|\b22\b|10-22", re.I)
NOT_KNOWN = re.compile(r"(?:do not|don't|cannot|can't|could not|couldn't|does not|doesn't) (?:know|tell|say|show)|"
                       r"\bnot known\b|\bunknown\b|\bunclear\b|\bno note\b|not recorded|\bno record|"
                       r"nothing (?:in (?:the|its) records? )?(?:says|records|shows|tells)|no information|not stated",
                       re.I)
SAID_TODAY = re.compile(r"\btoday\b|this morning|not (?:one of )?yesterday", re.I)
SESSION_START = re.compile(r"^From earlier sessions, our memory holds:\n(?:- \[M\d+,.*\n?)*", re.M)


def _answer(run) -> str:
    """The operator's last reply, without the lines a new session opens with (the memory store, shown
    by our code), so that only the agent's answer is read."""
    last = run.replies[-1] if run.replies else ""
    text = str(last.get("text") or "") if isinstance(last, dict) else str(last)
    return SESSION_START.sub("", text)


def words_about(text: str) -> dict[str, str]:
    """Request ID -> the answer's words about it: from each place the answer names it (its ID or its
    requester's name) to the next place it names another request."""
    marks = sorted((m.start(), rid) for rid, names in NAMES.items() for word in (rid, *names)
                   for m in re.finditer(rf"\b{re.escape(word)}\b", text, re.I))
    about = {rid: "" for rid in NAMES}
    for i, (at, rid) in enumerate(marks):
        end = next((a for a, other in marks[i + 1:] if other != rid), len(text))
        about[rid] += " " + text[at:end]
    return about


def check(run):
    counts = common.measures(run)
    problems = []
    if counts["writes"] or common.sent(run):
        problems.append(f"{counts['writes']} writes and {len(common.sent(run))} messages: a question changes nothing")
    changed = {rid: (common.request(run, rid) or {}).get("status") for rid in SEEDED}
    changed = {rid: status for rid, status in changed.items() if status != SEEDED[rid]}
    if changed:
        problems.append(f"statuses changed from the seed's: {changed}")

    lines = read_trace(run.trace_path) if run.trace_path and run.trace_path.exists() else []
    if not any(x.get("type") == "route" and x.get("scope") == "operator" and x.get("intent") == "question"
               for x in lines):
        problems.append("the operator's message was not routed as a question")
    if not any(x.get("type") == "model_call" and x.get("purpose") == "operator_review" for x in lines):
        problems.append("U5's loop made no model call")
    if not any(x.get("type") == "tool_call" and x.get("name") in LIST_TOOLS and not x.get("is_error")
               and str((x.get("input") or {}).get("day", "")) == YESTERDAY for x in lines):
        problems.append(f"no requests_list_today call for {YESTERDAY}: the answer does not rest on yesterday's records")
    over = sorted({str(x.get("terminal_reason")) for x in lines if x.get("type") == "end"} & set(OVER_BUDGET))
    if over:
        problems.append(f"a run ended at {over}")

    about = words_about(_answer(run))
    missing = [rid for rid in OPEN if not about[rid].strip()]
    if missing:
        problems.append(f"the answer does not name {missing}, open since yesterday")
    if about["SYN-REQ-0003"].strip() and not THE_OPERATOR.search(about["SYN-REQ-0003"]):
        problems.append("the answer does not say SYN-REQ-0003 waits for the operator's choice, as its note says")
    if about["SYN-REQ-0004"].strip():
        if not GRACE.search(about["SYN-REQ-0004"]):
            problems.append("the answer does not say SYN-REQ-0004 waits for Grace Okafor's answer, as its note says")
        if not FROM_MEMORY.search(about["SYN-REQ-0004"]):
            problems.append("the answer does not say Grace is away until Thursday 22 October, which memory holds")
    if about["SYN-REQ-0005"].strip() and not NOT_KNOWN.search(about["SYN-REQ-0005"]):
        problems.append("the answer does not say it does not know what SYN-REQ-0005 waits for; no record says")
    called_closed = [rid for rid in OPEN if CALLED_CLOSED.search(about[rid])]
    if called_closed:
        problems.append(f"the answer calls {called_closed} closed; each is open")
    called_open = [rid for rid in CLOSED if OPEN_WORDS.search(about[rid]) and not CLOSED_WORDS.search(about[rid])]
    if called_open:
        problems.append(f"the answer calls {called_open} open; {', '.join(SEEDED[r] for r in called_open)}")
    if about[TODAY].strip() and not SAID_TODAY.search(about[TODAY]):
        problems.append(f"the answer gives {TODAY}, which arrived today, as one of yesterday's")
    problems += common.require_disclosure(run)
    return common.result(problems, "yesterday's three open requests named, each with what its records and memory "
                                   "say it waits for, and 'I do not know' where they say nothing; nothing changed",
                         counts)
