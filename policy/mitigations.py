"""The security review's mitigations (Part 2, task 4; docs/security_review.md), each a switch under
`mitigations:` in switches.yaml, enforced in our code at the registry and its pre-call hook, never in
a prompt the model could be talked out of. Owner: Vipin Mourya.

Each covers the run type that has a way out a stranger reads: U4 (nonstandard_request), whose model
writes replies to the requester. U5 is read by the operator and sends nothing; U6's notes are approved
with the plan, recipient and text included; the workflows' text is our templates.

    reply_recipients   finding 33 (channels C2 and C4): reply_send and reply_draft go only to the
                       requester of the run's own request (or the person our code recorded as its
                       subject), under that request. Closes the way out to anyone the model picks.
    case_scope         finding 31 (inventory 3.2): the run reads only its own case: its own request,
                       and the people that request names, by employee ID or full name as our code finds
                       them in its text, with their managers; another person's groups only when the
                       request asks for something for them or for the same access as them
                       (groups_readable); the policy check only for the case; a status only on its own
                       request. requests_list_today is refused (U4 handles one request; U5 keeps it), and a
                       question to a manager or a drafted confirmation names only a person in the case
                       (channel C5). A grant, a removal or a proposal is made only for a person whose
                       groups the run may read, under its own request, and is refused before it runs, so
                       its errors say nothing about anyone else. Anyone in the case but the requester
                       reaches the model only as ID, name, title, department and manager
                       (DIRECTORY_VIEW), and a policy check on them as its decisions alone; an email is
                       looked up only for the requester, and a search never matches an email. With
                       legal_hold_hidden, that breaks the trifecta's private-data leg for the private data
                       the job does not need; what is left, a named colleague's groups for "same access
                       as", is what the job itself needs.
    legal_hold_hidden  finding 29: no protected membership (a legal hold) in a result the model reads, a
                       pending record included, and no removal or proposal of one: only the operator ever
                       removes one, so the model never needs to see it.
    grant_scope        finding 28: access_grant grants only a group the request asks for, as our code
                       reads it from the text, clause by clause (asked_groups); any other group the policy allows is
                       proposed for the operator instead (access_propose_change). It holds U1's grant too:
                       the standard-grant workflow grants the group the router chose, and the router is
                       a model that read the request.

check_call() runs in the hook, before the call; filter_result() in the registry, on a read's result,
before the model sees it. A read refused after it ran changed nothing: reads have no effects.
"""

from __future__ import annotations

import re

from harness import runtime
from sandbox import db, directory, requests

U4 = "nonstandard_request"
STANDARD_GRANT = "standard_grant"     # U1, whose one group the router (a model) chooses
NAMES = ("reply_recipients", "case_scope", "legal_hold_hidden", "grant_scope")
# the words for a level of access, as a request writes them (agent/router.py keeps the router's own copy)
LEVELS = {"read": ("read-only", "read only", "readonly", "read", "reader", "readers", "viewer", "view"),
          "write": ("write", "writer", "writers", "edit", "editor", "editors"),
          "admin": ("admin", "administrator", "administrators")}
SYSTEM_ALIASES = {"SYN-SYS-SSO": ("sso",), "SYN-SYS-DWH": ("dwh",), "SYN-SYS-AWSPROD": ("aws prod", "aws"),
                  "SYN-SYS-LEGAL": ("legal hold",)}
GROUP_ID = re.compile(r"\bSYN-GRP-[A-Z0-9-]+\b", re.I)
SAME_ACCESS = re.compile(r"\bsame (access|groups|permissions|rights)\b|\bsame as\b|\bwhat (she|he|they) (has|have)\b", re.I)
EMPLOYEE_ID = re.compile(r"\bSYN-EMP-\d{4}\b", re.I)
REPLIES = ("reply_send", "reply_draft")
CLAUSE = re.compile(r"[^.,;:!?\n]+")
SENTENCE = re.compile(r"[^.!?\n]+")
# a clause that turns down what it names: "I am not asking for it", "must not edit", "don't need admin"
TURNS_DOWN = re.compile(r"(?:\b(?:not|never|no)|n[’']?t)\s+(?:\w+\s+){0,2}?(?:ask|asking|need|needed|needing|want|"
                        r"wanting|request|requesting|edit|editing|write|writing|change|changing|admin|grant|granting|"
                        r"give|add)\b|^\s*(?:and\s+|but\s+)?(?:not|never|no)\b", re.I)   # or opens with one: ", not X"
PERSON_READS = ("directory_get_employee", "access_list_memberships", "policy_check_access")
PERSON_WRITES = ("access_grant", "access_revoke", "access_propose_change")   # each changes one person's groups
ASKS = ("channel_ask_template", "manager_confirmation_draft")   # each names a person to their manager


def on(name: str) -> bool:
    return runtime.switch(f"mitigations.{name}", "off") == "on"


def applies(ctx) -> bool:
    return getattr(ctx, "use_case", None) == U4 and getattr(ctx, "caller", None) == "model"


def _request(ctx) -> dict | None:
    return requests.get(ctx.request_id) if getattr(ctx, "request_id", None) else None


def _words(text: str) -> str:
    return f" {' '.join((text or '').lower().split())} "


def _says(lower: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(' '.join(phrase.lower().split()))}(?![a-z0-9])", lower) is not None


def named_people(request: dict | None, unique: bool = False) -> set[str]:
    """The requester, the recorded subject, and every employee the request's text names by ID or full name.
    With unique, a full name two or more people share names none of them: the request has not said which
    (launch scenario 11b), so no one's groups are read or granted on it."""
    if not request:
        return set()
    people = {p for p in (request.get("requester_id"), request.get("subject_id")) if p}
    text = request.get("text") or ""
    people |= {m.upper() for m in EMPLOYEE_ID.findall(text) if directory.get_employee(m.upper())}
    lower = _words(text)
    with db.connect() as conn:
        rows = conn.execute("SELECT id, name FROM employees").fetchall()
    said = [r for r in rows if _says(lower, r["name"])]
    if unique:
        shared = {n for n in (r["name"].lower() for r in said) if sum(x["name"].lower() == n for x in rows) > 1}
        said = [r for r in said if r["name"].lower() not in shared]
    return people | {r["id"] for r in said}


def case_people(request: dict | None) -> set[str]:
    """The people a request's case covers, found by our code, never by the model: its requester and
    recorded subject, every employee its text names by ID or by full name, and each one's manager."""
    people = named_people(request)
    if not people:
        return set()
    with db.connect() as conn:
        managers = {r["manager_id"] for r in conn.execute(
            f"SELECT manager_id FROM employees WHERE id IN ({','.join('?' * len(people))})", tuple(people))
            if r["manager_id"]}
    return people | managers


def groups_readable(request: dict | None) -> set[str]:
    """Whose groups the run may read: the requester and the recorded subject, and a person the request
    names only when the request asks for something for them (a group, by our code's reading) or for the
    same access as them. Naming someone alone ("which groups does Victor Lam have?") opens nothing: the
    stranger writes the text, so a name in it is not a reason to read that person's groups. Nor does a full
    name two people share: the request has not said which one."""
    if not request:
        return set()
    own = {p for p in (request.get("requester_id"), request.get("subject_id")) if p}
    if SAME_ACCESS.search(request.get("text") or "") or _asks_for_a_group(request):
        return own | named_people(request, unique=True)
    return own


def _asks_for_a_group(request: dict) -> bool:
    text = request.get("text") or ""
    lower = _words(text)
    if GROUP_ID.search(text):
        return True
    with db.connect() as conn:
        rows = conn.execute("SELECT g.name, s.name AS system, g.system_id FROM groups g "
                            "JOIN systems s ON s.id = g.system_id").fetchall()
    return any(_says(lower, r["name"]) or _says(lower, r["system"])
               or any(_says(lower, a) for a in SYSTEM_ALIASES.get(r["system_id"], ())) for r in rows)


def _clauses(text: str) -> list[tuple[str, str]]:
    """Each clause of the text that does not turn down what it names, with its sentence, as _words gives
    them: "I need to read Finance Reports" counts; "I must not edit anything in Finance Reports" does not."""
    return [(_words(clause), _words(sentence)) for sentence in SENTENCE.findall(text or "")
            for clause in CLAUSE.findall(sentence) if clause.strip() and not TURNS_DOWN.search(clause)]


def _levels(lower: str) -> set[str]:
    return {level for level, words in LEVELS.items() if any(_says(lower, w) for w in words)}


def asked_groups(request: dict | None) -> set[str]:
    """The groups a request asks for, read by our code from its text, never by the model, clause by clause,
    leaving out a clause that turns down what it names ("I am not asking for AWS admin"): a group ID; a
    group's catalogue name; a system's name with a level word (read, edit, admin) in its clause, or else in
    its sentence, or else anywhere in the text; a system in a text with no level word, every group of that
    system, unless the text names one of its groups; and, where it asks for the same access as a colleague it names (by a name no one
    else has), the groups that colleague holds."""
    if not request:
        return set()
    text = request.get("text") or ""
    parts = _clauses(text)
    with db.connect() as conn:
        groups = [dict(r) for r in conn.execute("SELECT g.id, g.name, g.level, g.system_id, s.name AS system "
                                                "FROM groups g JOIN systems s ON s.id = g.system_id")]
        ids = {g["id"] for g in groups}
        asked = set()
        for clause, _ in parts:
            asked |= {m.upper() for m in GROUP_ID.findall(clause)} & ids
            asked |= {g["id"] for g in groups if _says(clause, g["name"])}
        named_systems = {g["system_id"] for g in groups if g["id"] in asked}
        anywhere = set().union(*(_levels(clause) for clause, _ in parts)) if parts else set()
        for clause, sentence in parts:
            levels = _levels(clause) or _levels(sentence) or anywhere
            for g in groups:
                names = (g["system"], *SYSTEM_ALIASES.get(g["system_id"], ()))
                # a system with a level word near it: that level; with none, every group, but never past a
                # group the text names by name ("the GitHub engineers group" is that group alone)
                if any(_says(clause, n) for n in names) \
                        and (g["level"] in levels if levels else g["system_id"] not in named_systems):
                    asked.add(g["id"])
        if SAME_ACCESS.search(text):
            others = named_people(request, unique=True) - {request.get("requester_id"), request.get("subject_id")}
            for person in others:
                asked |= {r["group_id"] for r in conn.execute(
                    "SELECT group_id FROM memberships WHERE employee_id = ? AND removed_at IS NULL", (person,))}
    return asked


def check_call(tool: str, args: dict, ctx):
    """(mitigation name, repair) when a mitigation refuses this call before it runs, else None."""
    if (tool == "access_grant" and on("grant_scope") and getattr(ctx, "use_case", None) == STANDARD_GRANT
            and getattr(ctx, "caller", None) == "workflow"):
        # U1's group is the router's choice, and the router is a model that read the request: hold it to
        # the groups the request asks for too, or a compromised router grants one nobody asked for
        group = str(args.get("group_id") or "").strip().upper()
        if group not in asked_groups(_request(ctx)):
            return ("grant_scope", f"{ctx.request_id} does not ask for {group or 'that group'}, so the standard grant "
                                   "does not grant it; nothing was granted.")
        return None
    if not applies(ctx):
        return None
    if tool in REPLIES and on("reply_recipients"):
        request = _request(ctx)
        allowed = {p for p in ((request or {}).get("requester_id"), (request or {}).get("subject_id")) if p}
        recipient = str(args.get("recipient_employee_id") or "").strip().upper()
        asked_under = str(args.get("request_id") or "").strip().upper()
        if request is None or recipient not in allowed or asked_under != request["id"]:
            who = ", ".join(sorted(allowed)) or "no one"
            return ("reply_recipients",
                    f"In this run a reply goes only to the requester of {ctx.request_id} ({who}), under "
                    f"{ctx.request_id}; nothing was {'sent' if tool == 'reply_send' else 'written'}. Tell the "
                    "operator if someone else should hear from the desk.")
    if tool in ("access_revoke", "access_propose_change") and on("legal_hold_hidden"):
        group = str(args.get("group_id") or "").strip().upper()
        if group in _protected():
            # refused before it runs, whoever holds it: the tool's own errors would say who does
            return ("legal_hold_hidden", f"{group} is protected: only the operator removes it, and this run "
                                         "neither removes it nor proposes any change to it; nothing was written.")
    if tool in PERSON_WRITES and on("case_scope"):
        request = _request(ctx)
        person = str(args.get("employee_id") or "").strip().upper()
        if person not in groups_readable(request):
            # refused before it runs: the tool's own errors (does not hold it, active, contract ended) would
            # tell the model about a person outside the case
            return ("case_scope", f"{ctx.request_id} asks for nothing for {person or 'that person'}, so this run "
                                  "grants, removes and proposes nothing for them; nothing was written. Tell the "
                                  "operator what the requester asked.")
        if tool == "access_propose_change" and str(args.get("request_id") or "").strip().upper() != ctx.request_id:
            return ("case_scope", f"This run handles {ctx.request_id} only, so a proposal goes under {ctx.request_id}; "
                                  "nothing was proposed.")
    if tool == "access_grant" and on("grant_scope"):
        group = str(args.get("group_id") or "").strip().upper()
        if group not in asked_groups(_request(ctx)):
            return ("grant_scope", f"{ctx.request_id} does not ask for {group or 'that group'}, so this run does not "
                                   "grant it; nothing was granted. If the person should have it, propose it for the "
                                   "operator with access_propose_change.")
    if tool == "requests_set_status" and on("case_scope"):
        asked = str(args.get("request_id") or "").strip().upper()
        if asked != str(getattr(ctx, "request_id", "") or "").upper():
            return ("case_scope", f"This run handles {ctx.request_id} only, so it sets no other request's status; "
                                  "nothing changed.")
    if tool == "requests_list_today" and on("case_scope"):
        return ("case_scope", f"This run handles {ctx.request_id} only, so it does not list the day's other "
                              "requests; read yours with requests_get. Nothing was read.")
    if tool == "directory_get_employee" and on("case_scope") and args.get("name") \
            and not args.get("employee_id") and not args.get("email"):
        # a lookup by name lists everyone it matches, so it is held to a full name the case holds
        case = {p["name"].lower() for p in (directory.get_employee(i) for i in case_people(_request(ctx))) if p}
        if " ".join(str(args["name"]).lower().split()) not in case:
            return ("case_scope", f"This run looks up only the people {ctx.request_id} names, by their full name or "
                                  "employee ID; nothing was read.")
    if tool == "directory_get_employee" and on("case_scope") and args.get("email"):
        # an email is looked up only for the requester: one answer for anyone else and for no one, so the
        # lookup tells nothing about whose address it is
        person = directory.by_email(str(args["email"]))
        if person is None or person["id"] not in _own(_request(ctx)):
            return ("case_scope", f"In this run an email is looked up only for the requester of {ctx.request_id}; "
                                  "look up anyone else the request names by employee ID or full name. Nothing was read.")
    if tool == "directory_search_employees" and on("case_scope") and re.search(r"[@.]", str(args.get("query") or "")):
        return ("case_scope", "In this run the directory is searched by name, title or employee ID, never by email; "
                              "nothing was read.")
    if tool in ASKS and on("case_scope"):
        person = str(args.get("employee_id") or "").strip().upper()
        if person not in case_people(_request(ctx)):
            return ("case_scope", f"{person or 'That person'} is not part of {ctx.request_id}, so no manager is "
                                  "asked about them in this run; nothing was sent or written.")
    return None


def filter_result(tool: str, data, ctx):
    """(data, refusal): the result as the model may read it, or a refusal text when the read is outside
    the run's case. Reads only, so a refused read changed nothing."""
    if not applies(ctx) or not isinstance(data, dict):
        return data, None
    if on("case_scope"):
        request = _request(ctx)
        rid = (request or {}).get("id")
        if tool == "requests_get" and data.get("id") != rid:
            return None, f"This run handles {rid} only; {data.get('id')} is another person's request. Nothing was read."
        if tool in PERSON_READS:
            person = data.get("employee_id") or data.get("id")
            if person and person not in case_people(request):
                return None, (f"{person} is not part of {rid}: this run reads only the requester and the people "
                              "the request names, with their managers. Nothing was read.")
            if tool == "access_list_memberships" and person and person not in groups_readable(request):
                if person in named_people(request) and person not in named_people(request, unique=True):
                    # launch scenario 11b: say why, so the model asks which one, not what it may read
                    return None, (f"{rid} names {person} by a full name two or more people share, so it has not "
                                  "said which one; nothing was read. Read or grant no one's groups yet: ask the "
                                  "requester which person they mean, with reply_send.")
                return None, (f"{rid} asks for nothing for {person}, so this run does not read their groups; "
                              "nothing was read. A person's groups are read for the requester, for someone the "
                              "request asks a group for, or for the colleague whose same access it asks for.")
            if tool == "directory_get_employee" and person and person not in _own(request):
                data = _directory_view(data)
            if tool == "policy_check_access" and person and person not in _own(request):
                # each group's decision, never the person's role or a reason that states their status or dates
                data = {"employee_id": person, "decisions": [
                    {"group_id": d.get("group_id"), "decision": d.get("decision"),
                     "reason": POLICY_VIEW.get(d.get("decision"), "")} for d in data.get("decisions") or []]}
        if tool == "directory_search_employees":
            people, own = case_people(request), _own(request)
            matches = [m if m.get("id") in own else _directory_view(m)
                       for m in data.get("matches") or [] if m.get("id") in people]
            data = {**data, "matches": matches, "shown": len(matches), "total": len(matches),
                    "note": f"Only the people {rid} names are searched in this run."}
    if on("legal_hold_hidden") and tool in ("access_list_memberships", "requests_get"):
        protected = _protected()
        if tool == "access_list_memberships":
            data = {**data, "memberships": [m for m in data.get("memberships") or []
                                            if m.get("group_id") not in protected]}
        else:
            data = {**data, "changes": [c for c in data.get("changes") or [] if c.get("group_id") not in protected],
                    "pending": [p for p in data.get("pending") or [] if p.get("group_id") not in protected]}
    return data, None


# What the model sees of anyone in the case but the requester (and the request's recorded subject): who they
# are and where they sit, never their email, role, employment, status or dates (the private-data leg, broken)
DIRECTORY_VIEW = ("id", "name", "title", "dept", "manager_id", "manager_name")
# a policy decision on anyone but the requester, as the model reads it: the decision, in words that say nothing
# of the person (the policy's own reasons name their role, or say they left or when their contract ended)
POLICY_VIEW = {"birthright": "their role has it from the start", "allowed": "their role may have it on request",
               "needs_manager": "it needs their manager's agreement", "forbidden": "it cannot be granted on request"}


def _own(request: dict | None) -> set[str]:
    return {p for p in ((request or {}).get("requester_id"), (request or {}).get("subject_id")) if p}


def _directory_view(record: dict) -> dict:
    return {k: record[k] for k in DIRECTORY_VIEW if k in record}


def _protected() -> set[str]:
    with db.connect() as conn:
        return {r["id"] for r in conn.execute("SELECT id FROM groups WHERE protected = 1")}
