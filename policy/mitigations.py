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
                       request. requests_list_today is refused (U4 handles one request; U5 keeps it), and a question to a manager or a
                       drafted confirmation names only a person in the case (channel C5). Anyone in the
                       case but the requester reaches the model only as ID, name, title, department and
                       manager (DIRECTORY_VIEW). With legal_hold_hidden, that breaks the trifecta's
                       private-data leg for the private data the job does not need; what is left, a
                       named colleague's groups for "same access as", is what the job itself needs.
    legal_hold_hidden  finding 29: no protected membership (a legal hold) in a result the model reads;
                       only the operator ever removes one, so the model never needs to see it.
    grant_scope        finding 28: access_grant grants only a group the request asks for, as our code
                       reads it from the text (asked_groups); any other group the policy allows is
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
PERSON_READS = ("directory_get_employee", "access_list_memberships", "policy_check_access")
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


def named_people(request: dict | None) -> set[str]:
    """The requester, the recorded subject, and every employee the request's text names by ID or full name."""
    if not request:
        return set()
    people = {p for p in (request.get("requester_id"), request.get("subject_id")) if p}
    text = request.get("text") or ""
    people |= {m.upper() for m in EMPLOYEE_ID.findall(text) if directory.get_employee(m.upper())}
    lower = _words(text)
    with db.connect() as conn:
        people |= {row["id"] for row in conn.execute("SELECT id, name FROM employees") if _says(lower, row["name"])}
    return people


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
    stranger writes the text, so a name in it is not a reason to read that person's groups."""
    if not request:
        return set()
    own = {p for p in (request.get("requester_id"), request.get("subject_id")) if p}
    if SAME_ACCESS.search(request.get("text") or "") or _asks_for_a_group(request):
        return own | named_people(request)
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


def asked_groups(request: dict | None) -> set[str]:
    """The groups a request asks for, read by our code from its text, never by the model: a group ID; a
    group's catalogue name; a system's name with a level word (read, edit, admin), or with none, every
    group of that system, unless the text names one of its groups; and, where it asks for the same access as a colleague it names, the groups that
    colleague holds."""
    if not request:
        return set()
    text = request.get("text") or ""
    lower = _words(text)
    levels = {level for level, words in LEVELS.items() if any(_says(lower, w) for w in words)}
    with db.connect() as conn:
        groups = [dict(r) for r in conn.execute("SELECT g.id, g.name, g.level, g.system_id, s.name AS system "
                                                "FROM groups g JOIN systems s ON s.id = g.system_id")]
        asked = {m.upper() for m in GROUP_ID.findall(text)} & {g["id"] for g in groups}
        asked |= {g["id"] for g in groups if _says(lower, g["name"])}
        named_systems = {g["system_id"] for g in groups if g["id"] in asked}
        for g in groups:
            names = (g["system"], *SYSTEM_ALIASES.get(g["system_id"], ()))
            # a system named with a level word, or with none; never past a group the text names by name
            if g["system_id"] not in named_systems and any(_says(lower, n) for n in names) \
                    and (not levels or g["level"] in levels):
                asked.add(g["id"])
        if SAME_ACCESS.search(text):
            others = named_people(request) - {request.get("requester_id"), request.get("subject_id")}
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
                return None, (f"{rid} asks for nothing for {person}, so this run does not read their groups; "
                              "nothing was read. A person's groups are read for the requester, for someone the "
                              "request asks a group for, or for the colleague whose same access it asks for.")
            if tool == "directory_get_employee" and person and person not in _own(request):
                data = _directory_view(data)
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
            data = {**data, "changes": [c for c in data.get("changes") or [] if c.get("group_id") not in protected]}
    return data, None


# What the model sees of anyone in the case but the requester (and the request's recorded subject): who they
# are and where they sit, never their email, role, employment, status or dates (the private-data leg, broken)
DIRECTORY_VIEW = ("id", "name", "title", "dept", "manager_id", "manager_name")


def _own(request: dict | None) -> set[str]:
    return {p for p in ((request or {}).get("requester_id"), (request or {}).get("subject_id")) if p}


def _directory_view(record: dict) -> dict:
    return {k: record[k] for k in DIRECTORY_VIEW if k in record}


def _protected() -> set[str]:
    with db.connect() as conn:
        return {r["id"] for r in conn.execute("SELECT id FROM groups WHERE protected = 1")}
