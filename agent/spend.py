"""The spend cap: one cap per session, over every model call made for it (contract F3.5).
Owner: Aman Panigrahi.

Every model call made for a session is charged here, a second agent's (the planner, the
executor, a split) included, and an approved resume is charged to the same session, since
each pending approval carries its session_id. The charges live in our own state,
state_dir()/spend.sqlite3, so a restart does not give a session a new budget.

    charge(session_id, tokens_in=, tokens_out=, cost=, who=)   after each model call
    left(session_id)       USD the session may still spend (never below 0)
    spent(session_id)      USD charged so far
    ensure(session_id)     before each model call: raises SpendCapTripped when nothing is left
    ceiling()              USD per session, from policy/spend.yaml

SpendCapTripped is caught by the loop and the executor: the run ends with the end reason
"spend_cap" (contract F7), a result for the operator, not a crash. The session token
ceiling in settings.yaml (session_token_ceiling) stays the harness's backstop.

The ceiling sits in policy/spend.yaml, so release_id() covers it (contract F3.4).
"""

from __future__ import annotations

import contextlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import yaml

from harness import ROOT
from harness.paths import state_dir

DB_FILE = "spend.sqlite3"
POLICY_FILE = ROOT / "policy" / "spend.yaml"
END_REASON = "spend_cap"

SCHEMA = """
CREATE TABLE IF NOT EXISTS charges (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, at TEXT NOT NULL,
    who TEXT NOT NULL, tokens_in INTEGER NOT NULL, tokens_out INTEGER NOT NULL, cost REAL NOT NULL);
CREATE INDEX IF NOT EXISTS charges_by_session ON charges (session_id);
"""


class SpendCapTripped(Exception):
    """The session has spent its ceiling. Caught by the loop and the executor: end reason
    spend_cap, with the operator told."""

    def __init__(self, session_id: str, spent: float, ceiling: float):
        self.session_id, self.spent, self.ceiling = session_id, spent, ceiling
        super().__init__(f"session {session_id} spent ${spent:.4f} of its ${ceiling:.4f} ceiling")

    def operator_text(self) -> str:
        return (f"I stopped: this session reached its spend cap (${self.spent:.2f} of ${self.ceiling:.2f}). "
                "Nothing more was done for it. Start a new session to go on, or ask the owner of "
                "policy/spend.yaml to raise the ceiling.")


@contextlib.contextmanager
def _connect():
    conn = sqlite3.connect(state_dir() / DB_FILE, timeout=10)
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def reset() -> None:
    """Delete the spend file. The sandbox's reset calls it (sandbox/seed.py: AGENT_STORES), so
    make app and each run.py run start every session with its whole ceiling."""
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(state_dir() / DB_FILE) + suffix).unlink(missing_ok=True)


def ceiling(path: Path = POLICY_FILE) -> float:
    """USD per session, from policy/spend.yaml. Read on each call, so an edit on disk takes
    effect at once (and is a new release)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    value = float(data["session_ceiling_usd"])
    if value <= 0:
        raise ValueError(f"{path}: session_ceiling_usd must be above 0, not {value}")
    return value


def charge(session_id: str, *, tokens_in: int, tokens_out: int, cost: float | None, who: str) -> None:
    """Charge one model call to its session. `who` names the caller (router, loop, planner,
    executor, a split's name). An unpriced call (cost None) is charged $0 and its tokens kept.
    Never raises for the cap: the call is already made; ensure() stops the next one."""
    if not session_id:
        raise ValueError("a charge needs the session_id it was made for")
    with _connect() as conn:
        conn.execute("INSERT INTO charges (session_id, at, who, tokens_in, tokens_out, cost) VALUES (?, ?, ?, ?, ?, ?)",
                     (session_id, datetime.now(timezone.utc).isoformat(timespec="seconds"), who,
                      int(tokens_in), int(tokens_out), float(cost or 0.0)))


def spent(session_id: str) -> float:
    with _connect() as conn:
        (total,) = conn.execute("SELECT COALESCE(SUM(cost), 0) FROM charges WHERE session_id = ?",
                                (session_id,)).fetchone()
    return float(total)


def left(session_id: str) -> float:
    return max(0.0, ceiling() - spent(session_id))


def ensure(session_id: str) -> None:
    """Before a model call: raise SpendCapTripped if the session has nothing left."""
    used, cap = spent(session_id), ceiling()
    if used >= cap:
        raise SpendCapTripped(session_id, used, cap)


def by_session() -> dict[str, float]:
    """{session_id: USD spent}, for the cost signals (P50, P99, the count above the ceiling)."""
    with _connect() as conn:
        rows = conn.execute("SELECT session_id, SUM(cost) FROM charges GROUP BY session_id").fetchall()
    return {sid: float(total) for sid, total in rows}
