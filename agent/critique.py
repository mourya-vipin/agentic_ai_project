"""The critique loop on reply_draft: a check on an outside signal, the sandbox's
records, before a drafted reply is written (Lecture 2, slide 43).

Owner: Shruti Tewaney. reply_draft's implementation calls review_draft() when
critique.requester_reply is "external". On a fail while a round remains, the tool
writes nothing and returns the reason to the author; at MAX_ROUNDS it writes nothing
and ends the run with critique_held.

The check is a verification, not an opinion: it reads what this run (or console
session) actually did, from the identity store and the pending records, never a
test task's check or its expected answer, and fails a draft that

    1. says a group was granted that no membership of this case's shows granted;
    2. says a group was removed that this case did not remove;
    3. says a group is waiting for approval with no open proposal or confirmation;
       (and, for a group it says was kept, one no one in the case still holds)
    4. leaves out a group the case granted, removed or proposed, or, on an
       operator's bulk change, a person whose access changed;
    5. names a request other than the one it answers, or a person outside the case;
    6. says a manager, the operator or a named person approved a change, when no
       proposal or confirmation of the case has been approved; or asks the recipient
       to approve, when nothing in the case waits for the recipient's approval (a
       proposal waits for the operator; only a manager confirmation waits for that
       employee's manager).

Rule 6 reads a whole clause and lets a hedged one pass ("once your manager has
approved", "no group is waiting for your approval"). "Sent" is no claim here: for an
action below the approval line, the brief counts "sent" as written as its pending
record.

A group is recognised by its ID (SYN-GRP-...) or its full catalog name; the claim
about it is the nearest claim word in its sentence (granted, removed, waiting, kept),
unless negated. Ported in spirit from Shruti's Assignment 2 (agent/critique.py:
verify), which checked a draft's file against what the run had seen.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from sandbox import access, catalog, directory, pending, requests

MAX_ROUNDS = 2
CRITIQUE_HELD = "critique_held"
MAX_REASONS = 3            # the reason names at most this many facts, most important first

GROUP_ID = re.compile(r"SYN-GRP-[A-Z0-9]+(?:-[A-Z0-9]+)*", re.IGNORECASE)
REQUEST_ID = re.compile(r"SYN-REQ-\d{4}", re.IGNORECASE)
EMPLOYEE_ID = re.compile(r"SYN-EMP-\d{4}", re.IGNORECASE)
CLAUSE_END = re.compile(r"[.;!?\n]")
CLAIMS = (
    ("granted", re.compile(r"\b(granted|added|given|gave you|provisioned|now ha(?:ve|s) access)\b", re.I)),
    ("removed", re.compile(r"\b(removed|revoked|taken away|took away|deprovisioned|no longer ha(?:ve|s))\b", re.I)),
    ("waiting", re.compile(r"\b(waiting|pending|awaits?|awaiting|approval|proposed|proposal|"
                           r"needs? (?:the |your )?(?:manager|operator)|confirm(?:ation)?)\b", re.I)),
    ("kept", re.compile(r"\b(kept|keeps?|remains?|retained|still ha(?:ve|s)|stays?|left in place)\b", re.I)),
)
# A claim word right after a negation ("not", "cannot", "can't", "never", "no") is no
# claim: "cannot be granted" says it was not. "cannot" is one word, so \bnot alone
# missed it (baseline-t05_on_behalf-s02-3d3af4, trace lines 19 and 22); an adverb between
# them ("cannot be directly granted") is no claim either (a dev run, 2026-10-30). A negative
# subject says it too: "so nothing was added", "none of them was granted" (found by Aman Panigrahi).
NEGATED = re.compile(r"(\b(?:can)?not|n't|\bnever|\bno|\bnothing(?:\s+else)?|\bnone(?:\s+of\s+(?:them|it|these|those))?)\s+"
                     r"(?:(?:yet|then|only|be|been|have|has|had|was|were|is|are|once|\w+ly)\s+)*$", re.I)
# After a modal or future ("will be", "can only be", "to be"), "granted" or "removed" is
# a promise: a claim that the change is waiting, so it passes only when an open proposal
# or confirmation backs it (rule 3), and a promise nothing backs fails.
# "should" is a modal too: "asked his manager whether he should be added" says the grant waits, not that
# it was made (seven holding replies of the model change were held on it, docs/first_failures.md).
PROMISED = re.compile(r"(\bcan|\bcould|\bwill|\bwould|\bmay|\bmight|\bshould|\bshall|\bmust|\bto)"
                      r"\s+(?:(?:yet|then|only|be|been|have|once|\w+ly)\s+)*$", re.I)
# "approval" or "confirmation" as the way a change was made ("granted following approval from your
# manager", "added with his manager's approval") is the backing of the clause's claim, not a claim
# that the group waits: the clause's other claim word is read instead, and only a clause with none
# is read as waiting, as before. Said not to be needed ("without manager approval", "does not need
# manager approval"), it is no claim at all. Eleven right replies of the model change were held on
# these (l02a, t04, t08, l12b; docs/first_failures.md).
APPROVAL_WORD = re.compile(r"approval|confirm(?:ation)?", re.I)
BY_WAY_OF = re.compile(r"\b(?:following|with|after|upon)\s+(?:[\w'’-]+\s+){0,3}$", re.I)
NOT_NEEDED = re.compile(r"(?:\bwithout|(?:\bno|\bnot|n't)\s+(?:need(?:s|ed)?|requir(?:e|es|ed|ing))"
                        r"|\bno\s+need\s+(?:for|of))\s+(?:[\w'’-]+\s+){0,3}$", re.I)
# A promise word that is the object of a request describes what was asked, not what will happen:
# "your request for Dev Rao to be added to …", "you asked for it to be granted". A review (2026-11-22)
# saw a right reply held for it ("… to be added to … has been approved by his manager and the group has
# been granted to him" read as waiting), which cost a second approval and failed t08's run
ASKED_FOR = re.compile(r"\b(?:request(?:ed|s)?|ask(?:ed|s)?|want(?:ed|s)?)\b(?:\s+for)?(?:\s+[\w()'-]+){0,6}?\s+to\s+(?:be\s+)?$",
                       re.I)
WAITING_KINDS = ("proposed_change", "manager_confirmation")
# Rule 6. An approval said to have happened, by someone the clause names; and a request
# that the recipient approve. A clause is hedged when a condition or a negation comes
# before the claim, or a modal right before it ("will be approved").
APPROVED = re.compile(r"(?<!-)\b(approved|signed off|okayed|authori[sz]ed|gave (?:the |their |his |her )?"
                      r"(?:approval|go-ahead))\b", re.I)
APPROVER = re.compile(r"\b(manager|operator|approver|administrator|admin|it team|security team)\b", re.I)
YOUR_APPROVAL = re.compile(r"\b(?:your|you to) (?:approval|approve|confirmation|confirm|sign-off|go-ahead)\b", re.I)
HEDGED = re.compile(r"\b(once|when|whenever|if|after|until|unless|before|no|not|never|nothing|none|cannot)\b|n't\b",
                    re.I)


@dataclass
class Verdict:
    passed: bool
    reason: str       # the outside fact that failed, in one sentence
    round: int
    changed: int = 0  # characters changed since this case's last draft


_last: dict[tuple, str] = {}     # (stamp, recipient, request) -> the last draft reviewed


def review_draft(*, recipient_employee_id: str, request_id: str | None, body: str,
                 stamp: str, round: int) -> Verdict:
    slot = (stamp, recipient_employee_id, request_id)
    changed = _changed(_last.get(slot), body)
    _last[slot] = body
    failures = check_draft(recipient_employee_id=recipient_employee_id, request_id=request_id, body=body,
                           stamp=stamp)
    if failures:
        return Verdict(False, " ".join(failures[:MAX_REASONS]), round, changed)
    return Verdict(True, "Every group and person the draft names matches the records.", round, changed)


def _changed(before: str | None, after: str) -> int:
    if before is None:
        return 0
    ops = difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")


# -- the case: what the records say this run did ------------------------------------------

def _case(recipient: str, request_id: str | None, stamp: str) -> dict:
    changes = access.changes_by_stamp(stamp)
    if request_id:
        req = requests.get(request_id) or {}
        changes = [c for c in changes if c["under_request"] == request_id]
        waiting = [p for p in pending.by_request(request_id)
                   if p["stamp"] == stamp and p["kind"] in WAITING_KINDS and p["status"] == "open"]
        people = {recipient, req.get("requester_id"), req.get("subject_id")}
        people |= {(directory.manager_of(p) or {}).get("id") for p in list(people) if p}
        affected = sorted({c["employee_id"] for c in changes} | {p["employee_id"] for p in waiting})
        text = req.get("text") or ""
        approved = [p["id"] for p in pending.by_request(request_id)
                    if p["stamp"] == stamp and p["kind"] in WAITING_KINDS and p["status"] == "done"]
        approved += _confirmed(request_id, stamp)              # the manager's YES to our question
        asked = _asked_unanswered(request_id, stamp)          # a manager_confirm question still open
        people |= {q["manager"] for q in asked} | {q["employee_id"] for q in asked}
    else:
        # An operator's bulk change: what this run did to the recipient's own reports.
        def reports(employee_id):
            return (directory.get_employee(employee_id) or {}).get("manager_id") == recipient
        changes = [c for c in changes if c["under_request"] is None and reports(c["employee_id"])]
        waiting = [p for kind in WAITING_KINDS for p in pending.open_items(kind)
                   if p["stamp"] == stamp and p["request_id"] is None and reports(p["employee_id"])]
        affected = sorted({c["employee_id"] for c in changes} | {p["employee_id"] for p in waiting})
        people, text = {recipient}, ""
        approved = []                      # a bulk change's proposals are approved after its run
        asked = []
    people = {p for p in people | set(affected) if p}
    active = {m["group_id"] for person in affected or [recipient] for m in access.memberships(person)}
    # Who may approve what waits: a manager confirmation waits for that employee's manager.
    approvers = {(directory.manager_of(p["employee_id"]) or {}).get("id") for p in waiting + asked
                 if p["kind"] in ("manager_confirmation", "manager_question") and p["employee_id"]}
    return {"granted": {c["group_id"] for c in changes if c["change"] == "granted"},
            "removed": {c["group_id"] for c in changes if c["change"] == "removed"},
            "waiting": {p["group_id"]: p["id"] for p in waiting if p["group_id"]},
            "waits_for": [(p["id"], _approver(p)) for p in sorted(waiting, key=lambda p: p["id"]) + asked],
            # an open question to the manager: a draft may call its group waiting, and need not name it
            "asked": {q["group_id"]: q["id"] for q in asked},
            "approved": approved, "approvers": approvers,
            "active": active, "affected": affected, "people": people, "request_text": text.lower(),
            "bulk": request_id is None}


def _questions(request_id: str, stamp: str) -> list[dict]:
    """The manager_confirm questions this run sent under the request (channel_ask_template), the latest
    per person and group, each with the person it asks about and the manager's answer: "yes", "no",
    "" (neither) or None (none yet). The answer is the hook's own reading (policy/hook.py:
    manager_reply): her own message after the latest question about this person and group, a HUMAN
    message skipped, so the critique and the gate never disagree."""
    import channel
    from policy import hook
    from sandbox import db
    with db.connect() as conn:
        rows = conn.execute("SELECT thread_id, message_id FROM notices_sent WHERE template_id = 'manager_confirm' "
                            "AND stamp = ? ORDER BY message_id", (stamp,)).fetchall()
    latest = {}
    for row in rows:
        question = next((m for m in channel.messages(row["thread_id"]) if m.id == row["message_id"]), None)
        about = hook.question_about(question.text) if question is not None else None
        if about is None or f" on {request_id} " not in question.text:
            continue
        latest[about] = {"question": question, "thread_id": row["thread_id"], "employee_id": about[0],
                         "group_id": about[1]}
    out = []
    for (person, group), q in latest.items():
        reply = hook.manager_reply({"id": person}, {"id": group}, {"id": request_id})
        said = re.sub(r"^\s*SYNTHETIC\.\s*", "", reply.text).strip() if reply else None
        q["answer"] = None if said is None else "yes" if hook.YES.match(said) else "no" if hook.NO.match(said) else ""
        out.append(q)
    return out


def _confirmed(request_id: str, stamp: str) -> list[str]:
    """The questions under this request that the manager answered YES: an approval on record."""
    return [f"the YES of {q['thread_id'].removeprefix('SYN-MAIL-')} (message {q['question'].id})"
            for q in _questions(request_id, stamp) if q["answer"] == "yes"]


def _asked_unanswered(request_id: str, stamp: str) -> list[dict]:
    """The questions under this request that no reply has followed yet, each as a record that waits for
    that manager: what a holding reply may truly call waiting. Once the manager answers, it waits no more."""
    out = []
    for q in _questions(request_id, stamp):
        if q["answer"] is not None:
            continue                                                   # answered: it waits no more
        question = q["question"]
        manager = q["thread_id"].removeprefix("SYN-MAIL-")
        # the person the question asks about, not its first employee ID (the requester's; a review, 2026-11-20)
        out.append({"id": f"the question to {manager} (message {question.id})", "kind": "manager_question",
                    "group_id": q["group_id"], "employee_id": q["employee_id"], "status": "open", "manager": manager})
    return out


def _approver(record: dict) -> str:
    """Who approves an open record: the operator a proposal, the manager a confirmation."""
    if record["kind"] == "manager_question":
        who = directory.get_employee(record["manager"]) or {}
        return who.get("name") or record["manager"]
    if record["kind"] == "manager_confirmation":
        manager = directory.manager_of(record["employee_id"]) if record["employee_id"] else None
        return manager["name"] if manager else "the manager"
    return "the operator"


# -- the draft: which groups it names, and what it says about each ---------------------------

def _mentions(body: str, groups: dict[str, dict]) -> list[tuple[str, int, int]]:
    found = [(m.group(0).upper(), m.start(), m.end()) for m in GROUP_ID.finditer(body)]
    lower = body.lower()
    for gid, group in groups.items():
        name = (group.get("name") or "").lower()
        start = lower.find(name) if name else -1
        while start >= 0:
            found.append((gid, start, start + len(name)))
            start = lower.find(name, start + 1)
    return found


def _claim(body: str, start: int, end: int) -> str | None:
    """The claim word nearest the mention in its sentence, or None."""
    left = max((m.end() for m in CLAUSE_END.finditer(body, 0, start)), default=0)
    right = next((m.start() for m in CLAUSE_END.finditer(body, end)), len(body))
    best, distance, backing = None, None, False
    for kind, pattern in CLAIMS:
        for m in pattern.finditer(body, left, right):
            before = body[max(left, m.start() - 40):m.start()]
            if NEGATED.search(before) or ASKED_FOR.search(body[left:m.start()]):
                continue
            if kind == "waiting" and APPROVAL_WORD.fullmatch(m.group(0)):
                if NOT_NEEDED.search(before):
                    continue
                if BY_WAY_OF.search(before):
                    backing = True
                    continue
            said = "waiting" if kind in ("granted", "removed") and PROMISED.search(before) else kind
            d = m.start() - end if m.start() >= end else start - m.end()
            if distance is None or d < distance:
                best, distance = said, d
    return best or ("waiting" if backing else None)


def check_draft(*, recipient_employee_id: str, request_id: str | None, body: str, stamp: str) -> list[str]:
    """Every fact the draft gets wrong, one sentence each, in rule order; [] when it fits."""
    case = _case(recipient_employee_id, request_id, stamp)
    groups = {g["id"]: g for g in catalog.search_groups("", limit=1000)}
    under = f" under {request_id}" if request_id else ""
    wrong: list[str] = []
    mentioned: set[str] = set()
    for gid, start, end in sorted(_mentions(body, groups), key=lambda x: x[1]):
        if gid not in groups:
            wrong.append(f"The draft names {gid}, which is not a group in the catalog.")
            continue
        mentioned.add(gid)
        claim = _claim(body, start, end)
        pend = case["waiting"].get(gid) or case["asked"].get(gid)
        if claim == "granted" and gid not in case["granted"]:
            wrong.append(f"The draft says {gid} was granted, but "
                         + (f"it is waiting for approval ({pend})." if pend
                            else f"no membership of it was granted{under} in this run."))
        elif claim == "removed" and gid not in case["removed"]:
            wrong.append(f"The draft says {gid} was removed, but "
                         + (f"its removal is waiting for approval ({pend})." if pend
                            else "it is still active." if gid in case["active"]
                            else f"this run removed no membership of it{under}."))
        elif claim == "waiting" and pend is None:
            wrong.append(f"The draft says {gid} is waiting for approval, but "
                         + ("it was granted." if gid in case["granted"] else "it was removed."
                            if gid in case["removed"] else "no proposal or confirmation for it was written in this run."))
        elif claim == "kept" and gid not in case["active"]:
            wrong.append(f"The draft says {gid} was kept, but no one in this case still holds it.")
    for kind, ids in (("granted", case["granted"]), ("removed", case["removed"]),
                      ("waiting for approval", set(case["waiting"]))):
        left_out = sorted(ids - mentioned)
        if left_out:     # one sentence for them all, so the reason's cap never hides one
            wrong.append(f"The draft does not mention {', '.join(left_out)}, which {'is' if len(left_out) == 1 else 'are'} "
                         f"{kind} in this case; name {'it' if len(left_out) == 1 else 'each'} by its ID.")
    lower = body.lower()
    if case["bulk"]:
        for person_id in case["affected"]:
            person = directory.get_employee(person_id) or {}
            if person_id.lower() not in lower and (person.get("name") or "").lower() not in lower:
                wrong.append(f"The draft does not name {person.get('name')} ({person_id}), whose access changed.")
    for rid in sorted({m.upper() for m in REQUEST_ID.findall(body)} - ({request_id} if request_id else set())):
        wrong.append(f"The draft names {rid}, but it answers "
                     + (f"{request_id}." if request_id else "no request: leave request IDs out."))
    for pid in sorted({m.upper() for m in EMPLOYEE_ID.findall(body)} - case["people"]):
        person = directory.get_employee(pid)
        if person and person["name"].lower() in case["request_text"]:
            continue                       # named in the request itself: the requester knows them
        wrong.append(f"The draft names {pid}, who is not part of this case; leave them out.")
    wrong += _approval_claims(body, recipient_employee_id, case)
    return wrong


def _approval_claims(body: str, recipient: str, case: dict) -> list[str]:
    """Rule 6: an approval no record shows, and a request to approve aimed at the wrong
    person. One sentence for each kind, however many clauses make it."""
    names = [(directory.get_employee(p) or {}).get("name", "").lower() for p in case["people"]]
    waits = ("; ".join(f"{pid} still waits for {who}" for pid, who in case["waits_for"])
             or "nothing in this case waits for approval")
    approved_said = asked_wrongly = False
    start = 0
    for end in [m.start() for m in CLAUSE_END.finditer(body)] + [len(body)]:
        clause, start = body[start:end], end + 1
        lower = clause.lower()
        said = APPROVED.search(clause)
        if (said and not HEDGED.search(clause[:said.start()]) and not PROMISED.search(clause[:said.start()])
                and (APPROVER.search(clause) or any(n and n in lower for n in names))):
            approved_said = True
        asked = YOUR_APPROVAL.search(clause)
        if asked and not HEDGED.search(clause[:asked.start()]) and recipient not in case["approvers"]:
            asked_wrongly = True
    wrong = []
    if approved_said and not case["approved"]:
        wrong.append(f"The draft says a change was approved, but no approval is on record: {waits}. Say it is "
                     "waiting, and keep the rest of the draft as it was.")
    if asked_wrongly:
        person = directory.get_employee(recipient) or {}
        wrong.append(f"The draft asks {person.get('name') or recipient} to approve, but nothing waits for their "
                     f"approval: {waits}. Say who it waits for, and keep the rest of the draft as it was.")
    return wrong
