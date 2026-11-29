"""The release identifier (contract F3.4). Owner: Aman Panigrahi.

A release is the set of files that decide what the desk does for a session: the code, the
prompts, the tool definitions, the switches, the settings, the price sheet and the policy
(policy/spend.yaml, the spend ceiling, included). release_id() is a SHA-256 over those files'
bytes, not over the commit:

    - an edit on disk is a new release, before anyone commits it;
    - committing results/, traces/ or docs/ after the final runs is not a new release;
    - the judge (eval/judge/**) is left out: it serves no session, and a change to its pinned
      file makes a new judge anyway (contract F6);
    - the sandbox's code (sandbox/**/*.py) is in: the grants check the policy again there, so a
      change to it changes what the desk does (Vipin Mourya, 2026-11-28). Its data is not: a fault
      planted in the seeded records is a change in the world the desk acts on, not a new release.

The same files give the same identifier on every machine: line ends are read as LF, so a
Windows checkout with CRLF ends and a Mac checkout agree.

    release_id()          the identifier, "rel-" and 12 hex characters
    release_files()       the files it covers, sorted, relative to the project folder
    manifest()            {path: sha256 of the file}, for a drill or a rollback to compare two releases
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from harness import ROOT

RELEASE_FILES = (
    "agent/**/*.py", "agent/prompts/**/*", "agent/**/*.json",   # code, prompts, the plan schema
    "policy/**/*",                                              # hook, limits, autonomy, spend.yaml
    "mcp_server/**/*.py",                                       # the tool server
    "sandbox/**/*.py",                                          # the systems' code: grants re-check the policy
    "app/**/*",                                                 # the app around the agent (team: proposed)
    "switches.yaml", "settings.yaml", "pricing.yaml",
    "requirements.txt",                                         # the packages it runs on (team: proposed)
)
LEFT_OUT = ("eval/judge/",)          # the judge serves no session (F3.4, F6)
SKIPPED_PARTS = {"__pycache__", ".pytest_cache"}
SKIPPED_SUFFIXES = {".pyc", ".pyo", ".log", ".sqlite3", ".db"}
PREFIX = "rel-"
DIGITS = 12


def _wanted(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    return (path.is_file()
            and not SKIPPED_PARTS.intersection(path.parts)
            and path.suffix not in SKIPPED_SUFFIXES
            and not any(rel.startswith(prefix) for prefix in LEFT_OUT))


def release_files(root: Path = ROOT) -> list[str]:
    """Every file a release can change, as sorted POSIX paths relative to root."""
    root = Path(root)
    found = {p.relative_to(root).as_posix()
             for pattern in RELEASE_FILES for p in root.glob(pattern) if _wanted(p, root)}
    return sorted(found)


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def manifest(root: Path = ROOT) -> dict[str, str]:
    """{relative path: sha256 of its bytes, LF line ends}. Two manifests show which files
    differ between two releases: rollback uses this to know if only prompts and tool
    definitions changed (a share of sessions) or code changed too (all sessions)."""
    root = Path(root)
    return {rel: _file_digest(root / rel) for rel in release_files(root)}


def release_id(root: Path = ROOT) -> str:
    """rel-<12 hex>: SHA-256 over each release file's path and bytes, in path order.
    The path is in the hash, so a file moved or renamed is a new release too."""
    whole = hashlib.sha256()
    for rel, digest in manifest(root).items():
        whole.update(rel.encode("utf-8") + b"\0" + digest.encode("ascii") + b"\n")
    return PREFIX + whole.hexdigest()[:DIGITS]
