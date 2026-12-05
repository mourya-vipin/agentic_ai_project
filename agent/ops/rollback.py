"""Rollback to the previous release (final submission, Part 3, task 5; contract F2). Owner: Aman Panigrahi.

A release is the set of files agent/ops/release.py names, and its identifier is a hash of their bytes. So a
rollback puts back the files of an earlier release, and every span written after it carries that release's
identifier again (telemetry: release_id on every span), which is how the drill shows it worked
(ops/drill.md gives the query).

    where the releases are kept   state_dir()/releases/<release_id>/: the release's files, and manifest.json
                                  ({path: sha256}, the time it was kept, by whom). snapshot() keeps the
                                  release on disk now; the app keeps it at each start (agent/service.py:
                                  on_start), so the release that ran before is always there to go back to.
    which release is "previous"   the one kept most recently before the current one (previous()).
    what changes between two      diff(a, b): the files added, removed and changed, and whether every one
                                  is our own prompt or tool definition (agent/prompts/, agent/tools/
                                  definitions*.py), the case where a share of sessions could stay on the new
                                  release.
    the rollback                  rollback(to): keeps the current release first (so it can be rolled
                                  forward), then writes the earlier release's files back over the release's
                                  files, and removes the files the newer release added. It covers all
                                  sessions; the app takes it on its next start, which `make serve` does.
                                  A rollback for a share of sessions is not built: in_share(session_id,
                                  share) says which sessions a share would take (a stable hash of the
                                  session's ID), and the report says which one we ship (contract F12).
    the record                    state_dir()/releases/rollbacks.jsonl: one line per rollback, from, to, by
                                  whom, when, and the files it wrote.

    python -m agent.ops.rollback snapshot          keep the release on disk now
    python -m agent.ops.rollback list              the kept releases, newest first
    python -m agent.ops.rollback diff [A] [B]      what changes from A to B (default: the previous, the current)
    python -m agent.ops.rollback to [ID] [--dry-run]   roll back to ID (default: the previous release)
    python -m agent.ops.rollback spans [--since ISO]   the spans each release wrote: the drill's check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from agent.ops import release
from harness import ROOT
from harness.paths import state_dir

OWN_FILES = ("agent/prompts/", "agent/tools/definitions")       # a share of sessions could take these alone
MANIFEST = "manifest.json"
LOG = "rollbacks.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def releases_dir() -> Path:
    return state_dir() / "releases"


def snapshot(root: Path = ROOT, who: str = "operator") -> str:
    """Keep the release on disk now: its files and manifest under releases/<release_id>/. Returns its ID; a
    release kept before is kept as it was (its first time stays)."""
    root = Path(root)
    rid = release.release_id(root)
    folder = releases_dir() / rid
    if (folder / MANIFEST).exists():
        return rid
    files = release.manifest(root)
    for rel in files:
        target = folder / "files" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, target)
    (folder / MANIFEST).write_text(json.dumps({"release_id": rid, "kept_at": _now(), "by": who, "files": files},
                                              indent=1), encoding="utf-8")
    return rid


def kept() -> list[dict]:
    """The kept releases, newest first: release_id, kept_at, by, and the number of files."""
    out = []
    for path in releases_dir().glob(f"*/{MANIFEST}"):
        data = json.loads(path.read_text(encoding="utf-8"))
        out.append({"release_id": data["release_id"], "kept_at": data["kept_at"], "by": data.get("by"),
                    "files": len(data["files"])})
    return sorted(out, key=lambda r: r["kept_at"], reverse=True)


def _manifest_of(rid: str) -> dict:
    path = releases_dir() / rid / MANIFEST
    if not path.exists():
        raise ValueError(f"no kept release {rid}; `python -m agent.ops.rollback list` names the kept ones")
    return json.loads(path.read_text(encoding="utf-8"))


def previous(current: str | None = None, root: Path = ROOT) -> str | None:
    """The release kept most recently before the current one, or None."""
    current = current or release.release_id(Path(root))
    return next((r["release_id"] for r in kept() if r["release_id"] != current), None)


def diff(old: str, new: str) -> dict:
    """What changes from release `old` to `new`: files added, removed and changed, and whether every change is
    to our own prompts and tool definitions (own_only). With one release kept there is no `old` (game day round 1,
    finding 5): a ValueError that says so, which the command prints."""
    if not old or not new:
        raise ValueError("no earlier release is kept, so there is nothing to compare with")
    a, b = _manifest_of(old)["files"], _manifest_of(new)["files"]
    added, removed = sorted(set(b) - set(a)), sorted(set(a) - set(b))
    changed = sorted(p for p in set(a) & set(b) if a[p] != b[p])
    every = added + removed + changed
    return {"from": old, "to": new, "added": added, "removed": removed, "changed": changed,
            "own_only": bool(every) and all(p.startswith(OWN_FILES) for p in every)}


def in_share(session_id: str, share: float) -> bool:
    """Whether a rollback for this share of sessions (0 to 1) would take this session: a stable hash of its ID,
    so a session stays on one side for its whole life."""
    bucket = int(hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:8], 16) % 10_000
    return bucket < round(share * 10_000)


def rollback(to: str | None = None, *, root: Path = ROOT, who: str = "operator", dry_run: bool = False) -> dict:
    """Roll every session back to release `to` (the previous one by default): keep the current release, write
    the earlier release's files back, remove the files the newer one added, and record it. With dry_run,
    say what it would do and change nothing. Returns the record."""
    root = Path(root)
    current = release.release_id(root)
    to = to or previous(current, root)
    if to is None:
        raise ValueError("no earlier release is kept, so there is nothing to roll back to")
    if to == current:
        raise ValueError(f"{to} is the release on disk now")
    if not dry_run:
        snapshot(root, who=who)
    target = _manifest_of(to)["files"]
    now = release.manifest(root)
    write = sorted(p for p in target if now.get(p) != target[p])
    remove = sorted(set(now) - set(target))
    record = {"from": current, "to": to, "by": who, "at": _now(), "scope": "all sessions", "wrote": write,
              "removed": remove, "dry_run": dry_run}
    if dry_run:
        return record
    source = releases_dir() / to / "files"
    for rel in write:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, root / rel)
    for rel in remove:
        (root / rel).unlink(missing_ok=True)
    record["release_now"] = release.release_id(root)
    with (releases_dir() / LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return record


def spans_by_release(folder: Path | None = None, since: str | None = None) -> dict[str, int]:
    """The drill's query: how many spans each release wrote, in the app's spans (traces/) or the folder given,
    since an ISO time if one is given. After a rollback and a restart, the new spans carry the earlier release."""
    from agent.ops import telemetry
    from harness.paths import traces_dir
    counts: dict[str, int] = {}
    for path in Path(folder or traces_dir()).glob("*.spans.jsonl"):
        for span in telemetry.read(path):
            if since and str(span.get("start") or "") < since:
                continue
            rid = (span.get("attributes") or {}).get("release_id") or "none"
            counts[rid] = counts.get(rid, 0) + 1
    return dict(sorted(counts.items()))


def history() -> list[dict]:
    path = releases_dir() / LOG
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep releases and roll back to an earlier one.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("snapshot")
    sub.add_parser("list")
    d = sub.add_parser("diff")
    d.add_argument("old", nargs="?")
    d.add_argument("new", nargs="?")
    t = sub.add_parser("to")
    t.add_argument("release", nargs="?")
    t.add_argument("--dry-run", action="store_true")
    t.add_argument("--who", default="operator")
    sp = sub.add_parser("spans")
    sp.add_argument("--since")
    args = parser.parse_args(argv)
    try:
        if args.command == "snapshot":
            print(f"kept {snapshot()}")
        elif args.command == "list":
            for r in kept():
                print(f"{r['release_id']}  kept {r['kept_at']} by {r['by']}, {r['files']} files")
        elif args.command == "spans":
            for rid, n in spans_by_release(since=args.since).items():
                print(f"{rid}  {n} spans")
        elif args.command == "diff":
            new = args.new or snapshot()
            print(json.dumps(diff(args.old or previous(new), new), indent=1))
        else:
            done = rollback(args.release, who=args.who, dry_run=args.dry_run)
            print(json.dumps(done, indent=1))
            if not args.dry_run:
                print(f"Rolled back to {done['to']}: restart the app (make serve) so every session runs it; "
                      f"new spans carry release_id {done['release_now']}.")
    except ValueError as exc:
        print(f"rollback: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
