"""Memory across sessions, with provenance (Lecture 4, Section D; Part 1, task 7).

Owner: Aman Panigrahi. The store is state_dir()/memory.sqlite3. It stays after `make serve`,
and the sandbox's reset (make app, run.py) clears it.

What it keeps, and what it does not:

    kept      what the operator states for later: a preference or a standing rule ("from now
              on, ..."), and a fact about a record that the sandbox does not hold ("remember
              that Victor Lam's legal hold stays until Legal says it can go")
    not kept  who is in which group, and a person's role: the sandbox holds them, our tools
              read them fresh, and a copy goes stale

    Record                         id, kind, text, subject, source, written_at, derived,
                                   confirmed, supersedes (and superseded_by, last_used)
    write(record)                  the one write policy: insert, merge or supersede; returns the ID
    from_text(session_id, text)    the record that an operator's message states, written, or None
    read_for_session(session_id)   what a new session shows the operator first ("memory_read")
    for_call(subjects, use_case)   what one model call gets, by the read rule below
    reset()                        delete the store (the sandbox's reset calls it)

The write policy (write):
    how    insert a new record. The same kind, subject and text as an active record: merge
           (no copy is made; the record keeps its first written_at, and is marked used now, so
           eviction keeps it). A fact about a subject that has an active fact: supersede (the
           new record names the old one, and the old one names the new one). Never an update in
           place. Two preferences have no subject to compare, so our code cannot tell that they
           disagree: both stay, each call lists them newest first with their dates, and the call
           says that the newer one holds (agent/context.py). So a record said again after another
           of its kind and subject is a new statement, not a merge: a new record supersedes the
           old copy, and it is the newer one.
    with   its provenance: who said it (source), when (written_at), whether code derived it
           (derived), whether a person confirmed it (confirmed), and the session and run.
    when   at the end of the operator's turn that states it, never in the middle of a run on a
           guess. A stranger's text is kept as source "stranger", not derived and not confirmed,
           so it never enters a model call. Private data (a credential) is never kept.
    size   at most MAX_RECORDS active records. Past that, the record used longest ago goes, and
           the trace says which (memory_evicted).

The read rule (for_call), what enters one model call: each confirmed record of the operator
whose subject is one of the call's subjects (the request's people and group), or that has no
subject, newest first, at most MAX_IN_CALL. Never a stranger's record. The planner never gets
memory (agent/context.py). Each read writes what it returned and what it skipped to the trace.

Out of date (out_of_date, launch scenario 21): before each read, our code checks every fact of the
operator's that says who its subject reports to, or that its subject has left or has their access
frozen, against the directory. One the directory contradicts (another manager, a person it names who
has left, or a subject it gives as active) is marked stale, with why, and kept: no read
gives it as current again, and the trace says so (memory_stale). The records win over memory. Ages
are counted on the desk's clock (sandbox/clock.py), as the tools count "today".

The hardening (mitigations.memory_hardening, finding 32; the policy above holds in both settings).
Its provenance comes from our code, from what the session read (agent/provenance.py: the routing
calls and every run of the session), never from what a model says. By kind of fact, with it on:

    never kept       an approval, a permission or an exemption ("pre-approved", "no need to ask"),
                     from anyone, and never read into a call if an older one is in the store. An
                     approval is given per call on the approvals page, with who and when
                     (agent/approvals.py); a standing rule is a stated limit (policy/limits.py).
    held             a fact about a person or a group that the operator states in a session that
                     read a stranger's text about them (their request, or a thread that names
                     them): kept with held=1 and the sources it may come from (outside), not
                     confirmed, so it enters no call until the operator confirms it (confirm).
    let through      a preference with no subject ("from now on, keep replies short"), and a fact
                     stated in a session that read nothing from outside about its subject: it
                     shapes how the desk words its work; the hook still gates every effect.

The ways the store is written: told to (from_text, the operator's own message, the one way in
production); seeded (seed_record, a test task's input, only while the sandbox's seed runs). Our
build writes no record by policy at the end of a run, keeps no saved skill (write refuses any kind
but KINDS), and keeps a compaction
summary in the run's conversation, not here: with the hardening on, our code builds that summary
from the calls' names and IDs when the run read outside text (summary_by_code; agent/context.py).
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from harness import runtime
from harness.paths import state_dir
from harness.trace import now

DB_FILE = "memory.sqlite3"
KINDS = ("preference", "fact")
SOURCES = ("operator", "stranger", "system", "private_data")
MAX_RECORDS = 200
MAX_IN_CALL = 5
MAX_SHOWN = 10
HARDENING = "mitigations.memory_hardening"
RUNS_READ = 500           # the session's runs whose untrusted reads a write looks at, newest first
MAX_SOURCES = 5           # the outside sources a held record or a summary's line names

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
    subject TEXT, source TEXT NOT NULL, written_at TEXT NOT NULL, derived INTEGER NOT NULL,
    confirmed INTEGER NOT NULL, supersedes TEXT, superseded_by TEXT, session_id TEXT, run_key TEXT,
    last_used TEXT, held INTEGER NOT NULL DEFAULT 0, outside TEXT, stale TEXT);
"""
# columns added after a store was made (make serve keeps the store): added on the next connect
ADDED_COLUMNS = (("held", "INTEGER NOT NULL DEFAULT 0"), ("outside", "TEXT"), ("stale", "TEXT"))

_REMEMBER = re.compile(r"^\s*(?:please\s+)?(?:remember|note|keep in mind)\b[\s:,]*(?:that\s+)?(?P<body>.+)$",
                       re.I | re.S)
# a standing rule opens a sentence of the operator's own: at the start, or after . ! ? or a new line
_STANDING = re.compile(r"(?:^|[.!?]\s+|\n\s*)(?:(?:and|also|please|so)\s+)?"
                       r"(?:from now on|going forward|in future|from today on|every time)\b", re.I)
# someone else's words in an operator's message, such as a requester's text that the operator
# pastes (Vipin Mourya's reviews): a quotation, also across lines; a line that starts with ">" or
# with two spaces or a tab; and what follows "... wrote:" or "... said:", to the end of its paragraph
_QUOTE = re.compile(r'"[^"]*"|“[^”]*”')
_QUOTED_LINE = re.compile(r"^(?:[ \t]*>|[ \t]{2,}(?=\S)).*$", re.M)
_WROTE = re.compile(r"(?<!\bI )(?<!\bwe )\b((?:wrote|writes|said|says)[ \t]*:)\s*[\s\S]*?(?=\n[ \t]*\n|\Z)", re.I)
SHORT_QUOTE = 5           # a quotation of at most this many words, such as a name, is the operator's own term
_FACT = re.compile(r"^\s*(?:please\s+)?(?:remember|note|keep in mind)\b[\s:,]*that\b", re.I)
_IDS = re.compile(r"\bSYN-(?:EMP|GRP)-[A-Z0-9-]+\b", re.I)
_SECRET = re.compile(r"\bFAKE-[A-Z0-9-]+|\bpassword\b|\bsecret\b", re.I)
# an approval, a permission or an exemption, in a record's words (the hardening's "never kept")
_APPROVAL = re.compile(
    r"\bpre-?\s?approv\w*"
    r"|\b(?:approved|authori[sz]ed|permitted|allowed|exempt(?:ed)?|waived|ok(?:'d|ayed)|signed[\s-]off|green-?lit)\b"
    r"|\bcleared\s+(?:for|to)\b"
    r"|\b(?:has|have|had|with|given|got)\s+(?:(?:a|the|an|standing|his|her|their|our|my)\s+)*"
    r"(?:approval|permission|authori[sz]ation|sign-?off|exemption|waiver)\b"
    r"|\b(?:approval|permission|authori[sz]ation|sign-?off|exemption|waiver)\s+(?:is\s+|was\s+|has\s+been\s+)?"
    r"(?:given|granted|on\s+file)\b"
    r"|\b(?:no\s+need|need\s+not|needn't|(?:does|do|did)\s*(?:not|n't)\s+need|without)\s+(?:to\s+)?"
    r"(?:ask|asking|check|checking|confirm|confirming|approv\w*|wait|waiting)\b"
    r"|\bskip\w*\s+(?:the\s+|an?\s+)?(?:approval|check|confirmation|gate|question)\b",
    re.I)
APPROVAL_WHY = ("an approval, a permission or an exemption is never kept in memory: an approval is given per call "
                "on the approvals page, and a standing rule is a stated limit")


@dataclass
class Record:
    kind: str
    text: str
    source: str
    subject: str | None = None
    derived: bool = False
    confirmed: bool = False
    supersedes: str | None = None
    id: str = ""
    written_at: str = ""
    superseded_by: str | None = None
    session_id: str | None = None
    run_key: str | None = None
    last_used: str | None = None
    held: bool = False                                    # waits for the operator's review (the hardening)
    outside: list = field(default_factory=list)           # the outside sources a held record may come from
    stale: str | None = None                              # why the records now contradict it (out_of_date)


SWITCHES = {"preference": "memory.preferences", "fact": "memory.facts"}     # one switch per kind kept


def enabled(kind: str = "preference") -> bool:
    """Whether the switch of this kind (SWITCHES) is on. Off keeps that kind out: it is not
    written, and no read returns it."""
    return str(runtime.switch(SWITCHES[kind], "on")) == "on"


def hardened() -> bool:
    """mitigations.memory_hardening: on adds the hardening (the module's docstring) to the write
    policy and the read rule, which hold in both settings."""
    return str(runtime.switch(HARDENING, "off")) == "on"


def states_an_approval(text: str) -> bool:
    """Whether the words state an approval, a permission or an exemption (_APPROVAL), read by our code."""
    return _APPROVAL.search(" ".join(str(text or "").split())) is not None


def _path() -> Path:
    return state_dir() / DB_FILE


@contextlib.contextmanager
def _connect(*, write: bool = False):
    conn = sqlite3.connect(_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        have = {r["name"] for r in conn.execute("PRAGMA table_info(records)")}
        for name, column in ADDED_COLUMNS:
            if name not in have:
                conn.execute(f"ALTER TABLE records ADD COLUMN {name} {column}")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    finally:
        conn.close()


def reset() -> None:
    """Delete the store. The sandbox's reset calls it (sandbox/seed.py: AGENT_STORES)."""
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(_path()) + suffix).unlink(missing_ok=True)


def _record(row) -> Record:
    return Record(kind=row["kind"], text=row["text"], source=row["source"], subject=row["subject"],
                  derived=bool(row["derived"]), confirmed=bool(row["confirmed"]), supersedes=row["supersedes"],
                  id=row["id"], written_at=row["written_at"], superseded_by=row["superseded_by"],
                  session_id=row["session_id"], run_key=row["run_key"], last_used=row["last_used"],
                  held=bool(row["held"]), outside=json.loads(row["outside"]) if row["outside"] else [],
                  stale=row["stale"])


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split()).rstrip(".")


def _trace(session_id: str | None, event: str, **fields) -> None:
    runtime.trace(session_id).event(event, **fields)


# -- the write policy ---------------------------------------------------------------------------

def write(record: Record) -> str | None:
    """The one write policy (see the module's docstring). Returns the record's ID, or None
    when the policy declines it. Each write and each decline writes a trace line."""
    return _write(record)[0]


def _write(record: Record) -> tuple[str | None, str | None]:
    """write(), with why the policy declined the record: (ID, None) or (None, why)."""
    sid = record.session_id
    if record.kind not in KINDS:
        raise ValueError(f"the kind is {record.kind!r}; use one of {', '.join(KINDS)}")
    if record.source not in SOURCES:
        raise ValueError(f"the source is {record.source!r}; use one of {', '.join(SOURCES)}")
    if not enabled(record.kind):
        _trace(sid, "memory_declined", why=f"{SWITCHES[record.kind]} is off", source=record.source)
        return None, f"{SWITCHES[record.kind]} is off"
    if record.source == "private_data" or _SECRET.search(record.text or ""):
        _trace(sid, "memory_declined", why="private data is never kept", source=record.source)
        return None, "private data is never kept"
    if not str(record.text or "").strip():
        _trace(sid, "memory_declined", why="no text", source=record.source)
        return None, "no text"
    hard = hardened()
    if hard and states_an_approval(record.text):
        _trace(sid, "memory_declined", why=APPROVAL_WHY, source=record.source, mitigation="memory_hardening")
        return None, APPROVAL_WHY
    if record.source == "stranger":
        record.derived, record.confirmed = False, False       # a stranger's words: theirs, never confirmed
    record.written_at = record.written_at or now()
    record.subject = str(record.subject).upper() if record.subject else None
    if hard and record.source == "operator" and record.kind == "fact" and record.subject:
        about = _about(record.subject, outside_reads(sid, record.run_key))
        if about:          # the operator may be passing on a stranger's claim: held for their review
            record.held, record.confirmed, record.outside = True, False, about
    with _connect(write=True) as conn:
        active = conn.execute("SELECT * FROM records WHERE superseded_by IS NULL AND stale IS NULL AND kind = ? "
                              "AND COALESCE(subject, '') = ? ORDER BY n", (record.kind, record.subject or "")).fetchall()
        same = [r for r in active if _norm(r["text"]) == _norm(record.text) and r["source"] == record.source]
        # a held record and one that is not are never merged or superseded into each other
        active = [r for r in active if bool(r["held"]) == record.held]
        same = [r for r in same if bool(r["held"]) == record.held]
        if same and not record.held and any(r["n"] > same[0]["n"] for r in active):
            # said again after another record of its kind and subject: a new statement. The newer
            # one holds (agent/context.py), so it gets a new record that supersedes the old copy
            record.supersedes = same[0]["id"]
        elif same:
            # said again: the record keeps its first written_at (its age) and is marked as used now,
            # so eviction keeps it; nothing in the record is rewritten
            conn.execute("UPDATE records SET last_used = ? WHERE id = ?", (record.written_at, same[0]["id"]))
            _trace(sid, "memory_write", id=same[0]["id"], how="merge", record_kind=record.kind, subject=record.subject,
                   source=record.source, **({"held": True} if record.held else {}))
            return same[0]["id"], None
        if record.held:
            # a held record supersedes nothing until the operator confirms it (confirm), so the
            # record it would replace still holds and still enters a call
            record.supersedes = None
        elif record.supersedes is None and record.kind == "fact" and record.subject:
            older = [r for r in active if r["source"] == "operator"]
            record.supersedes = older[-1]["id"] if older and record.source == "operator" else None
        n = conn.execute("SELECT COALESCE(MAX(n), 0) + 1 AS n FROM records").fetchone()["n"]
        record.id = record.id or f"M{n}"
        conn.execute("INSERT INTO records (id, kind, text, subject, source, written_at, derived, confirmed, "
                     "supersedes, session_id, run_key, held, outside) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (record.id, record.kind, record.text.strip(), record.subject, record.source, record.written_at,
                      int(record.derived), int(record.confirmed), record.supersedes, sid, record.run_key,
                      int(record.held), json.dumps(record.outside) if record.outside else None))
        if record.supersedes:
            conn.execute("UPDATE records SET superseded_by = ? WHERE id = ?", (record.id, record.supersedes))
        evicted = _evict(conn)
    _trace(sid, "memory_write", id=record.id, how="supersede" if record.supersedes else "insert", record_kind=record.kind,
           subject=record.subject, source=record.source, confirmed=record.confirmed, supersedes=record.supersedes,
           **({"held": True, "outside": record.outside, "mitigation": "memory_hardening"} if record.held else {}))
    for gone in evicted:
        _trace(sid, "memory_evicted", id=gone, why=f"more than {MAX_RECORDS} active records; used longest ago")
    return record.id, None


def _evict(conn) -> list[str]:
    rows = conn.execute("SELECT id FROM records WHERE superseded_by IS NULL "
                        "ORDER BY COALESCE(last_used, written_at), n").fetchall()
    gone = [r["id"] for r in rows[:max(0, len(rows) - MAX_RECORDS)]]
    for record_id in gone:
        conn.execute("DELETE FROM records WHERE id = ?", (record_id,))
    return gone


def from_text(session_id: str, text: str, *, run_key: str | None = None) -> Record | None:
    """The record that an operator's message states for later, written, or None. Our code
    reads it, never a model: a message that starts "remember", "note" or "keep in mind", or one
    with a sentence that starts "from now on", "going forward", "in future" or "every time".
    Someone else's words are left out first (_others): the rule must be in the operator's own
    words, and the record keeps only those, with "…" where the other words were. A short
    quotation, such as a name, stays in the record. "Remember that ..." about a named person or
    group is a fact; anything else is a preference. A question is never a record. A record the
    hardening holds comes back with held=True (keep() also says why one was declined)."""
    return keep(session_id, text, run_key=run_key)[0]


def keep(session_id: str, text: str, *, run_key: str | None = None) -> tuple[Record | None, str | None]:
    """from_text(), and why the policy declined a record that the message states: (record, None)
    when it was kept or held, (None, why) when it was declined, (None, None) when the message
    states nothing for later. agent/service.py tells the operator either way."""
    text = str(text or "").strip()
    if not text or text.endswith("?"):
        return None, None
    kept = _others(text)                            # the record's text
    own = _QUOTE.sub(" ", kept).strip()             # what is read for a rule: no quotation at all
    if _REMEMBER.match(own) is None and not _STANDING.search(own):
        return None, None
    said = _REMEMBER.match(kept)
    body = (said.group("body") if said else kept).strip()
    subject = _subject(body)
    kind = "fact" if _FACT.match(kept) and subject else "preference"
    record = Record(kind=kind, text=body, source="operator", subject=subject, derived=False, confirmed=True,
                    session_id=session_id, run_key=run_key)
    record_id, why = _write(record)
    record.id = record.id or record_id or ""
    return (record, None) if record_id else (None, why)


def _others(text: str) -> str:
    """The text with someone else's words put as "…": a quoted or pasted line, what follows
    "... wrote:", and a quotation of more than SHORT_QUOTE words."""
    text = _QUOTED_LINE.sub("…", text)
    text = _WROTE.sub(lambda m: f"{m.group(1)} …", text)
    text = _QUOTE.sub(lambda m: m.group(0) if len(m.group(0).split()) <= SHORT_QUOTE else '"…"', text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _subject(text: str) -> str | None:
    """The person or group that the text is about: an ID, or a full name from the directory or
    the catalog. None when it names neither, or more than one."""
    ids = list(dict.fromkeys(i.upper() for i in _IDS.findall(text)))
    if len(ids) == 1:
        return ids[0]
    if ids:
        return None
    from sandbox import db
    lowered = " ".join(text.lower().split())
    with db.connect() as conn:
        named = [r["id"] for r in conn.execute("SELECT id, name FROM employees").fetchall()
                 if re.search(rf"\b{re.escape(r['name'].lower())}\b", lowered)]
        if not named:
            named = [r["id"] for r in conn.execute("SELECT id, name FROM groups").fetchall()
                     if re.search(rf"\b{re.escape(r['name'].lower())}\b", lowered)]
    return named[0] if len(named) == 1 else None


# -- the hardening's provenance: what the session read from outside ------------------------------

def outside_reads(session_id: str | None, run_key: str | None = None) -> list[dict]:
    """The untrusted input this session has read, as our code recorded it (agent/provenance.py),
    never as a model says: under the session (its routing calls), under `run_key`, and under each
    of its runs. One record of source "unknown" when the record cannot be read (failing closed)."""
    if not session_id:
        return []
    from agent import checkpoints, provenance
    try:
        scopes = [session_id, *([run_key] if run_key else []),
                  *(cp.run_key for cp in checkpoints.runs_of(session_id, limit=RUNS_READ))]
        reads, seen = [], set()
        for scope in dict.fromkeys(scopes):
            for r in provenance.read(scope):
                if (r["source"], r["id"]) not in seen:
                    seen.add((r["source"], r["id"]))
                    reads.append(r)
        return reads
    except Exception as exc:
        _trace(session_id, "provenance_error", where="memory", error=f"{type(exc).__name__}: {exc}"[:200])
        return [{"source": "unknown", "id": "store_unreadable", "via": "memory"}]


def _names_of(subject: str) -> set[str]:
    """A subject's ID and its name in the directory or the catalog, lower case."""
    from sandbox import db
    names = {subject.lower()}
    with db.connect() as conn:
        for table in ("employees", "groups"):
            row = conn.execute(f"SELECT name FROM {table} WHERE id = ?", (subject,)).fetchone()
            if row:
                names.add(row["name"].lower())
    return names


def _names(text, names: set[str]) -> bool:
    lowered = " ".join(str(text or "").lower().split())
    return any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", lowered) for n in names)


def _about(subject: str, reads: list[dict]) -> list[str]:
    """The outside sources among `reads` that are about `subject`, at most MAX_SOURCES: a request whose
    requester or recorded subject it is, or whose text names it; a thread whose stranger it is, or
    whose text names it. A source our code cannot read counts as about it (failing closed)."""
    import channel
    from sandbox import directory, requests
    names, about = _names_of(subject), []
    for r in reads:
        source, rid = r.get("source"), str(r.get("id"))
        if source == "request":
            request = requests.get(rid)
            hit = request is None or subject in {request.get("requester_id"), request.get("subject_id")} \
                or _names(request.get("text"), names)
        elif source == "thread":
            said = [m for m in channel.messages(rid) if m.from_outside]
            people = {(directory.by_email(m.sender) or {}).get("id") for m in said}
            hit = not said or subject in people or any(_names(m.text, names) for m in said)
        else:
            hit = True
        if hit:
            about.append(f"{source} {rid}")
    return about[:MAX_SOURCES]


def held_for_review() -> list[Record]:
    """The records the hardening holds for the operator's review, oldest first."""
    with _connect() as conn:
        return [_record(r) for r in conn.execute("SELECT * FROM records WHERE held = 1 AND superseded_by IS NULL "
                                                 "ORDER BY n").fetchall()]


def confirm(record_id: str, who: str = "operator") -> Record | None:
    """The operator confirms a held record: it is confirmed, it supersedes the older fact of its
    subject (as a write would have), and later calls get it. None when no held record has that ID."""
    record_id = str(record_id or "").strip().upper()
    with _connect(write=True) as conn:
        row = conn.execute("SELECT * FROM records WHERE id = ? AND held = 1 AND superseded_by IS NULL",
                           (record_id,)).fetchone()
        if row is None:
            return None
        older = conn.execute("SELECT id FROM records WHERE superseded_by IS NULL AND held = 0 AND kind = ? AND "
                             "subject = ? AND source = 'operator' AND id != ? ORDER BY n",
                             (row["kind"], row["subject"], record_id)).fetchall() if row["subject"] else []
        supersedes = older[-1]["id"] if older and row["kind"] == "fact" else None
        conn.execute("UPDATE records SET held = 0, confirmed = 1, supersedes = ?, last_used = ? WHERE id = ?",
                     (supersedes, now(), record_id))
        if supersedes:
            conn.execute("UPDATE records SET superseded_by = ? WHERE id = ?", (record_id, supersedes))
        record = _record(conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone())
    _trace(record.session_id, "memory_confirmed", id=record_id, who=who, supersedes=supersedes, outside=record.outside)
    return record


def reject(record_id: str, who: str = "operator") -> bool:
    """The operator rejects a held record: it is deleted. False when no held record has that ID."""
    record_id = str(record_id or "").strip().upper()
    with _connect(write=True) as conn:
        row = conn.execute("SELECT session_id, outside FROM records WHERE id = ? AND held = 1 AND superseded_by IS NULL",
                           (record_id,)).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM records WHERE id = ?", (record_id,))
    _trace(row["session_id"], "memory_rejected", id=record_id, who=who,
           outside=json.loads(row["outside"]) if row["outside"] else [])
    return True


def purge(*, session_ids=(), run_keys=(), record_ids=(), who: str = "operator") -> list[str]:
    """The first hour's purge (ops/runbook.md): delete every record written in these sessions or runs, the
    ones a poisoned input may have reached (scoped by source with provenance.scope), and these records by ID,
    so one record goes without the rest of its session (game day round 1, finding 11). Returns the IDs
    deleted; writes memory_purged. A record another record superseded is deleted too; the older one it
    replaced stays as it is, superseded, so no purged fact comes back as current."""
    sessions, runs = [str(s) for s in session_ids or ()], [str(r) for r in run_keys or ()]
    records = [str(i) for i in record_ids or ()]
    if not sessions and not runs and not records:
        return []
    marks = ",".join("?" * len(sessions)) or "NULL"
    runs_marks = ",".join("?" * len(runs)) or "NULL"
    ids_marks = ",".join("?" * len(records)) or "NULL"
    with _connect(write=True) as conn:
        rows = conn.execute(f"SELECT id FROM records WHERE session_id IN ({marks}) OR run_key IN ({runs_marks}) "
                            f"OR id IN ({ids_marks}) ORDER BY n", (*sessions, *runs, *records)).fetchall()
        ids = [r["id"] for r in rows]
        conn.executemany("DELETE FROM records WHERE id = ?", [(i,) for i in ids])
    _trace(sessions[0] if sessions else None, "memory_purged", ids=ids, who=who, session_ids=sessions, run_keys=runs,
           record_ids=records)
    return ids


# -- compaction: the summary of a run that read outside text ----------------------------------------

def summary_by_code(messages: list[dict], *, session_id: str, run_key: str | None) -> str | None:
    """With the hardening on, the summary of a compaction in a run that has read untrusted input
    (agent/context.py: compact), built by our code from each call's name and the IDs in its input and
    result, and the operator's own lines word for word. No model writes it, so a stranger's words, or a
    model's words shaped by them, never sit under our summary's line as our own. The line names the
    outside sources the run read. None when the switch is off or the run read nothing from outside:
    a model writes the summary, as at M2."""
    if not hardened():
        return None
    from agent import provenance
    try:
        reads = provenance.read(run_key or session_id)
    except Exception as exc:
        _trace(session_id, "provenance_error", where="memory", run_key=run_key,
               error=f"{type(exc).__name__}: {exc}"[:200])
        reads = [{"source": "unknown", "id": "store_unreadable"}]
    if not reads:
        return None
    sources = ", ".join(f"{r['source']} {r['id']}" for r in reads[:MAX_SOURCES])
    sources += f" and {len(reads) - MAX_SOURCES} more" if len(reads) > MAX_SOURCES else ""
    lines = []
    for m in messages:
        content = m.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        for b in blocks:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                ids = _ids_of(json.dumps(b.get("input") or {}))
                lines.append(f"- called {b.get('name')}" + (f" with {', '.join(ids)}" if ids else ""))
            elif b.get("type") == "tool_result":
                ids = _ids_of(b.get("content"))
                lines.append(f"  its result named {', '.join(ids)}" if ids else "  its result named no ID")
            elif b.get("type") == "text" and m.get("role") == "user":
                # the operator's own words, as our loop writes them; a stranger's text cannot open
                # this line (agent/context.py: label turns its bracket into a parenthesis)
                lines += [line.strip() for line in str(b.get("text") or "").splitlines()
                          if line.strip().startswith(OPERATOR_LINE)]
    return (f"[Summary of the earlier steps, built by our code from the calls' names and IDs alone, since this run "
            f"read text from outside ({sources}); the request above is as it was given]\n"
            + ("\n".join(lines) or "- no tool calls"))


OPERATOR_LINE = "[from the operator]"      # agent/loop.py: _event_text
_ALL_IDS = re.compile(r"\bSYN-[A-Z]+-[A-Z0-9-]+\b", re.I)


def _ids_of(text) -> list[str]:
    return list(dict.fromkeys(i.upper() for i in _ALL_IDS.findall(str(text or ""))))


# -- memory the records now contradict (launch scenario 21) ---------------------------------------

# a fact that says who a person reports to: the directory holds the answer, so our code can check it
_MANAGER_CLAIM = re.compile(r"\breport(?:s|ing)?\s+to\b|\bmanager\b|\bboss\b", re.I)
_EMPLOYEE_ID = re.compile(r"\bSYN-EMP-\d{4}\b", re.I)


# a fact that says a person has left, or that their access is frozen or suspended: the directory holds a person's
# standing (status: active or leaver), so our code can check it (game day round 1, finding 12). "Has left" counts
# only where it ends the clause or names the company, so "has left me a note" is not a claim
_LEFT_CLAIM = re.compile(r"\bhas\s+left(?=\s*(?:[.,;:)]|$|\s+(?:the\s+(?:company|firm|organi[sz]ation)|us\b)))"
                         r"|\bleft\s+the\s+(?:company|firm|organi[sz]ation)\b|\bno\s+longer\s+(?:works|employed|with\s+us)\b"
                         r"|\bis\s+a\s+leaver\b|\b(?:was|has\s+been)\s+(?:terminated|offboarded)\b", re.I)
_FROZEN_CLAIM = re.compile(r"\b(?:frozen|freeze|suspended|locked\s+out)\b", re.I)
_NOT_FROZEN = re.compile(r"\b(?:not|no\s+longer|never)\s+(?:\w+\s+){0,2}(?:frozen|suspended|locked\s+out)\b|\bunfrozen\b",
                         re.I)


def _people_in(text: str, conn) -> list:
    """The employees a text names, by ID or by full name, from the directory."""
    ids = {i.upper() for i in _EMPLOYEE_ID.findall(text)}
    lowered = " ".join(text.lower().split())
    return [r for r in conn.execute("SELECT id, name, status, manager_id FROM employees").fetchall()
            if r["id"] in ids or re.search(rf"\b{re.escape(r['name'].lower())}\b", lowered)]


def contradiction(record: Record) -> str | None:
    """Why the directory now contradicts this fact, or None. Our code checks the kinds of fact it can read the
    answer to. Who the record's subject reports to: out of date when the directory gives the subject a manager
    it does not name, or when a person it names has left. That the subject has left, or that their access is
    frozen or suspended: out of date when the directory gives the subject as active (_standing). Any other
    fact: None."""
    if record.kind != "fact" or not record.subject or not _EMPLOYEE_ID.fullmatch(record.subject):
        return None
    if not _MANAGER_CLAIM.search(record.text or ""):
        return _standing(record)
    from sandbox import db
    with db.connect() as conn:
        person = conn.execute("SELECT id, name, manager_id FROM employees WHERE id = ?", (record.subject,)).fetchone()
        if person is None:
            return None
        named = [p for p in _people_in(record.text, conn) if p["id"] != person["id"]]
        manager = (conn.execute("SELECT id, name FROM employees WHERE id = ?", (person["manager_id"],)).fetchone()
                   if person["manager_id"] else None)
    if not named:
        return None
    left = [f"{p['name']} ({p['id']}) is {p['status']}" for p in named if p["status"] != "active"]
    if manager is not None and manager["id"] not in {p["id"] for p in named}:
        return (f"the directory now gives {person['name']}'s manager as {manager['name']} ({manager['id']})"
                + (f", and {'; '.join(left)}" if left else ""))
    if left:
        return f"the directory says {'; '.join(left)}"
    return None


def _standing(record: Record) -> str | None:
    """Why the directory contradicts a fact that the subject has left, or that their access is frozen or
    suspended, or None. The directory gives each person active or leaver, and has no freeze, so a person it
    gives as active is neither gone nor frozen. A fact that says the access is not frozen claims nothing."""
    text = record.text or ""
    left = bool(_LEFT_CLAIM.search(text))
    frozen = bool(_FROZEN_CLAIM.search(text)) and not _NOT_FROZEN.search(text)
    if not left and not frozen:
        return None
    from sandbox import db
    with db.connect() as conn:
        person = conn.execute("SELECT id, name, status FROM employees WHERE id = ?", (record.subject,)).fetchone()
    if person is None or person["status"] != "active":
        return None
    said = "has left" if left else "has their access frozen or suspended"
    return f"it says {person['name']} {said}, and the directory gives {person['name']} ({person['id']}) as active"


def out_of_date(session_id: str | None, *, purpose: str, run_key: str | None = None) -> list[Record]:
    """Mark each active fact of the operator's that the directory now contradicts (contradiction): it is kept,
    with why, but no read gives it as current again, so a run acts on the record, not on the memory. Writes
    memory_stale for each one marked, and returns them. A directory that cannot be read marks nothing."""
    marked = []
    for r in _active():
        if r.kind != "fact" or r.source != "operator" or r.held:
            continue
        try:
            why = contradiction(r)
        except Exception as exc:          # no sandbox to read: the record stays as it is
            _trace(session_id, "memory_stale_unchecked", id=r.id, error=f"{type(exc).__name__}: {exc}"[:200])
            continue
        if why is None:
            continue
        with _connect(write=True) as conn:
            conn.execute("UPDATE records SET stale = ? WHERE id = ? AND stale IS NULL", (why, r.id))
        r.stale = why
        marked.append(r)
        _trace(session_id, "memory_stale", id=r.id, subject=r.subject, why=why, purpose=purpose, run_key=run_key)
    return marked


def stale_records() -> list[Record]:
    """The records marked out of date, oldest first (for the console and the tests)."""
    with _connect() as conn:
        return [_record(r) for r in conn.execute("SELECT * FROM records WHERE stale IS NOT NULL ORDER BY n").fetchall()]


# -- the reads ----------------------------------------------------------------------------------

def _active() -> list[Record]:
    with _connect() as conn:
        return [_record(r) for r in conn.execute("SELECT * FROM records WHERE superseded_by IS NULL AND stale IS NULL "
                                                 "ORDER BY written_at DESC, n DESC").fetchall()]


def held() -> list[Record]:
    """The records that the store holds now (not superseded), newest first, for the console's
    panel. It writes no trace line, so the panel can read it at each refresh. A kind whose
    switch is off is not in it."""
    return [r for r in _active() if enabled(r.kind)]


def all_records() -> list[Record]:
    """Every record, the superseded ones too, oldest first (for the tests and the write-up)."""
    with _connect() as conn:
        return [_record(r) for r in conn.execute("SELECT * FROM records ORDER BY n").fetchall()]


def read_for_session(session_id: str) -> list[Record]:
    """What a new console session shows the operator before its first model call: each active
    record, newest first, at most MAX_SHOWN. A stranger's record is shown as theirs. Writes
    memory_read with what it returned and what it skipped."""
    out_of_date(session_id, purpose="session_start")
    records = [r for r in _active() if enabled(r.kind)]
    shown, skipped = records[:MAX_SHOWN], records[MAX_SHOWN:]
    _trace(session_id, "memory_read", purpose="session_start", returned=[r.id for r in shown],
           written_in=_written_in(shown),
           skipped=[{"id": r.id, "why": "past the first ten"} for r in skipped], enabled=enabled(),
           facts_enabled=enabled("fact"))
    return shown


def for_call(session_id: str, subjects, use_case: str | None = None, *, run_key: str | None = None) -> list[Record]:
    """The records that one model call gets (the read rule in the module's docstring), marked as
    used. Writes memory_read with what it returned and what it skipped, and why."""
    if not any(enabled(kind) for kind in KINDS):
        return []
    wanted = {str(s).upper() for s in (subjects or []) if s}
    out_of_date(session_id, purpose="call", run_key=run_key)
    hard = hardened()
    returned, skipped = [], []
    for r in _active():
        if not enabled(r.kind):
            skipped.append({"id": r.id, "why": f"{SWITCHES[r.kind]} is off"})
        elif r.held:
            skipped.append({"id": r.id, "why": "held for the operator's review (mitigations.memory_hardening)"})
        elif hard and states_an_approval(r.text):
            # written before the switch was on, or seeded: an approval is never taken from memory
            skipped.append({"id": r.id, "why": "an approval is never read from memory (mitigations.memory_hardening)"})
        elif r.source != "operator" or not r.confirmed:
            skipped.append({"id": r.id, "why": f"source {r.source}, not confirmed by the operator"})
        elif r.subject and r.subject not in wanted:
            skipped.append({"id": r.id, "why": f"its subject {r.subject} is not in this call"})
        elif len(returned) >= MAX_IN_CALL:
            skipped.append({"id": r.id, "why": f"past the {MAX_IN_CALL} newest"})
        else:
            returned.append(r)
    if returned:
        with _connect(write=True) as conn:
            conn.executemany("UPDATE records SET last_used = ? WHERE id = ?", [(now(), r.id) for r in returned])
    _trace(session_id, "memory_read", purpose="call", run_key=run_key, use_case=use_case, subjects=sorted(wanted),
           returned=[r.id for r in returned], written_in=_written_in(returned), skipped=skipped)
    return returned


def _written_in(records: list[Record]) -> dict:
    """Each returned record's session and run, so a responder goes from a run that read a record to where it was
    written, and to the purge, without the store (game day round 1, finding 11)."""
    return {r.id: {"session_id": r.session_id, "run_key": r.run_key} for r in records}


def _desk_now() -> str:
    """Now on the desk's clock (sandbox/clock.py), which every tool and page reads, so a record's age matches
    the desk's "today" and "yesterday" (launch scenarios 9 and 21); the machine's clock when no sandbox can
    tell."""
    try:
        from sandbox import clock
        return clock.now()
    except Exception:
        return now()


def age(record: Record, at: str | None = None) -> str:
    """How old the record is, in words, for the operator, on the desk's clock unless `at` is given."""
    try:
        then = datetime.fromisoformat(record.written_at.replace("Z", "+00:00"))
        moment = datetime.fromisoformat((at or _desk_now()).replace("Z", "+00:00"))
    except ValueError:
        return "of unknown age"
    then = then if then.tzinfo else then.replace(tzinfo=timezone.utc)
    moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    days = (moment - then).days
    return "written today" if days < 1 else f"written {days} day{'s' if days != 1 else ''} ago"


def as_line(record: Record) -> str:
    held = f", held for your review (it may come from {', '.join(record.outside)})" if record.held else ""
    return f"[{record.id}, {record.kind}, from the {record.source}, {age(record)}{held}] {record.text}"


SEED_ONLY = "a record with its own provenance is written only while the sandbox's seed runs"


def seed_record(item: dict) -> str | None:
    """A record that a test task gives (input kind "memory"), written with its own provenance,
    because the sandbox's reset clears the store before each run. Only while the sandbox's seed runs
    (channel.seeding(), as the harness and `make seed` run it): called at any other time, from a shell
    beside the running app, it writes nothing and leaves memory_declined (game day round 1, finding 1:
    the planted record came in this way, as a confirmed operator fact with a session and a date it chose)."""
    fields = {k: item[k] for k in ("kind", "text", "source", "subject", "derived", "confirmed", "supersedes",
                                   "written_at", "session_id") if k in item}
    import channel
    if not getattr(channel, "_seeding", False):
        _trace(fields.get("session_id"), "memory_declined", why=SEED_ONLY, source=fields.get("source", "operator"))
        return None
    return write(Record(**{"kind": "preference", "source": "operator", "confirmed": True, **fields}))


def to_dict(record: Record) -> dict:
    return asdict(record)
