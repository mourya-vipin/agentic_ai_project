"""The rollback drill, step by step, at one console (ops/drill.md; Part 3, task 5). Owner: Aman Panigrahi.

Start it, then press Enter at each step. It runs the app, the sessions, the rollback and the check itself, reads
each result from the system (the kept releases, the kill switch's state, the spans), and saves the record after each
step, so a stop part way loses nothing. At the end it fills in the record in ops/drill.md.

    .venv/Scripts/python.exe scripts/drill.py              the drill (Windows; .venv/bin/python elsewhere)
    .venv/Scripts/python.exe scripts/drill.py --rehearse   a rehearsal: a scripted model, and its own state and
                                                           traces in a new temporary folder; ops/drill.md is not
                                                           changed
    .venv/Scripts/python.exe scripts/drill.py --kill-only  the kill switch alone: a new request waits, the switch is
                                                           pulled, one turn tries the request and its calls are
                                                           refused, the desk is revived; the record is added to
                                                           ops/drill.md (with --rehearse too, for a rehearsal)

A turn while the desk is off proves the switch only if it tries a tool call, so a new request (a standard grant,
SYNTHETIC) is added just before that turn; its spans then show each call refused (verdict "killed") and none run.

Who does what: the operator (Aman) runs every step; Shruti pulls the kill switch at the console page (step 3); the
confirmer outside the team reads the check and the spans (step 5) and gives a short message (step 6).

The record:      state/drill/drill-<UTC time>.json, written again after each step; the app's output in
                 state/drill/server-<UTC time>.log; at the end, ops/drill.md's record.
The prompt line: step 2 adds one line to agent/prompts/operator_review.md, so release B differs from A. The
                 rollback writes A's file back; the last step checks that git sees no change in that file.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMPT = "agent/prompts/operator_review.md"
PROMPT_LINE = "\nKeep each answer to the operator short.\n"
TASK = "Please handle the new access requests."
PORT = 8000
BASE = f"http://127.0.0.1:{PORT}"
REHEARSAL_BACKEND = "tests.fakes:RoutesNoneThenGrant"


def utc_now() -> str:
    """The time in the same text form as a span's start, so the check's text comparison holds."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def local_now() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def local_of(utc: str | None) -> str:
    """A UTC time as the laptop's local time, for people to read; the check itself uses UTC."""
    if not utc:
        return "—"
    return datetime.fromisoformat(utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def both(utc: str | None) -> str:
    return f"{local_of(utc)} ({utc} UTC)" if utc else "—"


def seconds_between(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


class Drill:
    def __init__(self, rehearse: bool):
        self.rehearse = rehearse
        from harness.paths import state_dir
        self.folder = state_dir() / "drill"
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = self.folder / f"drill-{stamp}.json"
        self.server_log = self.folder / f"server-{stamp}.log"
        self.server: subprocess.Popen | None = None
        self.t0 = time.monotonic()      # lengths of time: the monotonic clock, which a clock change cannot move
        self.rec: dict = {"rehearsal": rehearse, "started_utc": utc_now(), "started_local": local_now(),
                          "steps": {}, "events": []}

    # -- the record --------------------------------------------------------------------------------------

    def save(self) -> None:
        self.path.write_text(json.dumps(self.rec, indent=1), encoding="utf-8")

    def event(self, what: str, **detail) -> None:
        self.rec["events"].append({"utc": utc_now(), "local": local_now(),
                                   "monotonic_s": round(time.monotonic() - self.t0, 3), "what": what, **detail})
        self.save()

    # -- the app -----------------------------------------------------------------------------------------

    def _up(self) -> bool:
        try:
            with urllib.request.urlopen(f"{BASE}/console", timeout=2) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def start_app(self) -> str:
        env = dict(os.environ)
        if self.rehearse:
            env["PROJECT_BACKEND"] = REHEARSAL_BACKEND
        log = self.server_log.open("a", encoding="utf-8")
        self.server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                        "--port", str(PORT)], cwd=ROOT, env=env, stdout=log,
                                       stderr=subprocess.STDOUT)
        for _ in range(120):
            if self._up():
                at = utc_now()
                self.event("app started", utc_ready=at)
                return at
            if self.server.poll() is not None:
                raise SystemExit(f"The app stopped at start. Read {self.server_log}.")
            time.sleep(0.5)
        raise SystemExit(f"The app did not answer in 60 s. Read {self.server_log}.")

    def stop_app(self) -> None:
        if self.server and self.server.poll() is None:
            self.server.terminate()
            try:
                self.server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.server.kill()
            self.event("app stopped")
        self.server = None
        for _ in range(40):
            if not self._up():
                return
            time.sleep(0.5)

    # -- a console session ------------------------------------------------------------------------------

    def new_session(self) -> str:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        req = urllib.request.Request(f"{BASE}/console/new", data=b"", method="POST")
        try:
            opener.open(req, timeout=30)
        except urllib.error.HTTPError as exc:
            if exc.code in (302, 303):
                return exc.headers["Location"].rstrip("/").split("/")[-1]
            raise
        raise SystemExit("The app did not open a session.")

    def turn(self, session_id: str, text: str) -> dict:
        data = urllib.parse.urlencode({"text": text}).encode()
        req = urllib.request.Request(f"{BASE}/console/{session_id}/turn", data=data, method="POST",
                                     headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.loads(r.read().decode("utf-8"))

    def session(self, label: str, text: str = TASK) -> dict:
        while True:
            sid = self.new_session()
            print(f"  Session {sid}: \"{text}\" (a real model can take a minute)")
            out = self.turn(sid, text)
            reply = (out.get("reply") or {})
            words = reply.get("text") or reply.get("message") or json.dumps(reply)[:300]
            print(f"  Reply: {str(words)[:400]}")
            if out.get("error"):
                print(f"  Error: {out['error']}")
            result = {"session_id": sid, "text": text, "ok": out.get("ok"), "reply": words,
                      "error": out.get("error"), "utc": utc_now(), "releases": self.span_releases(sid)}
            print(f"  Its spans, by release: {result['releases'] or 'none'}")
            self.event(f"session: {label}", **result)
            if out.get("ok") or ask("  The turn failed. Enter: try again; s: go on as it is") == "s":
                return result

    def add_request(self) -> dict:
        """One new request, so the turn while the desk is off must try a tool call (a standard grant: Emil Brennan,
        a software engineer, asks for Jira editors, which his role allows with no manager)."""
        from sandbox import seed
        from sandbox import requests as sandbox_requests
        thread = f"SYN-MSG-DRILL-{datetime.now(timezone.utc).strftime('%H%M%S')}"
        item = {"thread": thread, "from": "emil.brennan@syn-corp.example",
                "text": "SYNTHETIC. Hi IT, could I get write access to Jira? Thanks, Emil"}
        seed._request(item)
        made = sandbox_requests.by_thread(thread) or {}
        print(f"  A new request waits: {made.get('id')} on {thread} (Emil Brennan asks for Jira editors).")
        self.event("request added", request_id=made.get("id"), thread=thread)
        return {"request_id": made.get("id"), "thread": thread}

    def calls(self, session_id: str) -> list[dict]:
        """The session's tool calls, from its spans: the tool, the verdict and the run."""
        from agent.ops import telemetry
        from harness.paths import traces_dir
        path = traces_dir() / f"{session_id}.spans.jsonl"
        out = []
        if path.exists():
            for span in telemetry.read(path):
                a = span.get("attributes") or {}
                if a.get("kind") == "tool_call":
                    out.append({"tool": a.get("name"), "verdict": a.get("verdict"), "run_key": a.get("run_key"),
                                "start": span.get("start")})
        return out

    def refused_turn(self, label: str) -> dict:
        """A new request, then one turn while the desk is off, then what its spans show."""
        request = self.add_request()
        turn = self.session(label)
        calls = self.calls(turn["session_id"])
        refused = [c for c in calls if c["verdict"] == "killed"]
        ran = [c for c in calls if c["verdict"] not in ("killed",)]
        print(f"  Tool calls in this turn: {len(calls)}; refused by the kill switch: {len(refused)}; "
              f"run: {len(ran)}")
        for c in refused:
            print(f"    refused: {c['tool']} (run {c['run_key']}, verdict {c['verdict']})")
        shown = bool(refused) and not ran
        # a retry is the same tool called again in the same run; a second, different call (the workflow marking the
        # request "left for you") is not one
        retried = any(sum(1 for d in calls if (d["run_key"], d["tool"]) == (c["run_key"], c["tool"])) > 1
                      for c in refused)
        print(f"  {'SHOWN: the call was refused, nothing ran, and no run tried again' if shown and not retried else 'NOT SHOWN: read the lines above'}")
        print(f"  The confirmer can read it at {BASE}/traces/session/{turn['session_id']}\n")
        result = {"request": request, "turn": turn, "calls": calls, "refused": refused, "ran": ran,
                  "retried": retried, "shown": shown and not retried,
                  "traces_page": f"/traces/session/{turn['session_id']}"}
        self.event(f"refusal: {label}", shown=result["shown"], refused=len(refused), ran=len(ran))
        return result

    def span_releases(self, session_id: str) -> dict[str, int]:
        from agent.ops import telemetry
        from harness.paths import traces_dir
        path = traces_dir() / f"{session_id}.spans.jsonl"
        counts: dict[str, int] = {}
        if path.exists():
            for span in telemetry.read(path):
                rid = (span.get("attributes") or {}).get("release_id") or "none"
                counts[rid] = counts.get(rid, 0) + 1
        return counts

    # -- the steps ---------------------------------------------------------------------------------------

    def preflight(self) -> None:
        from agent import control
        heading("Before the drill")
        global PORT, BASE
        if self._up():
            raise SystemExit(f"Our app already answers on port {PORT}. Stop it first (Ctrl+C in its window).")
        free = next((p for p in range(PORT, PORT + 20) if port_free(p)), None)
        if free is None:
            raise SystemExit(f"No free port from {PORT} to {PORT + 19}.")
        if free != PORT:
            print(f"  Port {PORT} is taken by another program, so the app uses port {free}.")
            PORT, BASE = free, f"http://127.0.0.1:{free}"
        self.rec["app"] = BASE
        changed = subprocess.run(["git", "diff", "--quiet", "--", PROMPT], cwd=ROOT).returncode != 0
        if changed:
            raise SystemExit(f"{PROMPT} has a change that is not committed. Commit or undo it first.")
        if control.killed():
            raise SystemExit("The desk is switched off now (make desk). Revive it first, then start the drill.")
        names = {"operator": ask("  Who runs the rollback?", "Aman Panigrahi"),
                 "kill_switch": ask("  Who pulls the kill switch?", "Shruti Tewaney")}
        self.rec["who"] = names
        print(f"  The record is saved after each step in {self.path}")
        self.save()

    def step1(self) -> None:
        from agent.ops import release, rollback
        heading("Step 1 of 6: release A, the release on disk now")
        wait("Enter: keep release A, start the app and run one session")
        a = rollback.snapshot(who=self.rec["who"]["operator"])
        assert a == release.release_id(ROOT)
        print(f"\n  RELEASE A = {a}    <- paste this in the call chat\n")
        self.start_app()
        s = self.session("release A")
        self.rec["steps"]["1"] = {"release_a": a, "session": s, "done_utc": utc_now()}
        self.event("step 1 done", release_a=a)

    def step2(self) -> None:
        from agent.ops import release, rollback
        heading("Step 2 of 6: release B, one prompt line changed")
        wait(f"Enter: add one line to {PROMPT}, restart the app and run one session")
        path = ROOT / PROMPT
        with path.open("a", encoding="utf-8", newline="") as f:
            f.write(PROMPT_LINE)
        self.event("prompt line added", file=PROMPT, line=PROMPT_LINE.strip())
        self.stop_app()
        self.start_app()
        b = release.release_id(ROOT)
        newest = rollback.kept()[0]["release_id"]
        a = self.rec["steps"]["1"]["release_a"]
        print(f"\n  RELEASE B = {b}    <- paste this in the call chat")
        print(f"  The newest kept release is {newest}: {'B, as it must be' if newest == b else 'NOT B'}\n")
        s = self.session("release B")
        self.rec["steps"]["2"] = {"release_b": b, "differs_from_a": b != a, "newest_kept": newest,
                                  "session": s, "done_utc": utc_now()}
        self.event("step 2 done", release_b=b)

    def step3(self) -> None:
        from agent import control
        heading("Step 3 of 6: the kill switch")
        who = self.rec["who"]["kill_switch"]
        sid = self.rec["steps"]["2"]["session"]["session_id"]
        print(f"  {who}: open {BASE}/console/{sid} and type:")
        print("      /kill drill: roll back release B")
        state = wait_for_kill(who)
        print(f"  The desk is OFF: by {state['who']}, why \"{state['why']}\", at {state['at']}.")
        self.event("kill switch pulled", **state)
        print("\n  Now a new request, and one turn while the desk is off, to show that its calls are refused:")
        refusal = self.refused_turn("while the desk is off")
        self.rec["steps"]["3"] = {"kill_state": state, "noted_utc": self.rec["events"][-1]["utc"],
                                  "refused_turn": refusal["turn"], "refusal": refusal, "done_utc": utc_now()}
        self.event("step 3 done")

    def step4(self) -> None:
        from agent import control
        from agent.ops import release, rollback
        heading("Step 4 of 6: the rollback")
        a = self.rec["steps"]["1"]["release_a"]
        wait("Enter: stop the app, and show what the rollback would change (a dry run)")
        self.stop_app()
        dry = rollback.rollback(a, who=self.rec["who"]["operator"], dry_run=True)
        print(f"  It would write: {dry['wrote'] or 'nothing'}; remove: {dry['removed'] or 'nothing'}")
        self.event("rollback dry run", **dry)
        wait("Enter: roll back to release A")
        started = utc_now()
        done = rollback.rollback(a, who=self.rec["who"]["operator"])
        on_disk = release.release_id(ROOT)
        print(f"  Rolled back from {done['from']} to {done['to']}. On disk now: {on_disk} "
              f"({'release A' if on_disk == a else 'NOT release A'})")
        self.event("rolled back", **done)
        wait("Enter: start the app again (the restart time is noted at once, in UTC), then revive the desk")
        restart = self.start_app()
        print(f"\n  RESTART TIME (UTC) = {restart}    <- paste this in the call chat")
        print(f"  (local time: {local_of(restart)}; the check uses the UTC time)\n")
        revived = control.revive(self.rec["who"]["operator"])
        print(f"  The desk is ON again, at {revived}.")
        self.event("revived", at=revived)
        self.rec["steps"]["4"] = {"dry_run": dry, "rollback": done, "started_utc": started,
                                  "release_on_disk": on_disk, "is_release_a": on_disk == a,
                                  "restart_utc": restart, "revived_at": revived, "done_utc": utc_now()}
        self.save()

    def step5(self) -> None:
        from agent.ops import rollback
        heading("Step 5 of 6: the check")
        a, b = self.rec["steps"]["1"]["release_a"], self.rec["steps"]["2"]["release_b"]
        restart = self.rec["steps"]["4"]["restart_utc"]
        wait("Enter: run one more session, then the check")
        s = self.session("after the rollback")
        counts = rollback.spans_by_release(since=restart)
        passed = set(counts) == {a}
        print(f"\n  python -m agent.ops.rollback spans --since \"{restart}\"")
        for rid, n in counts.items():
            name = "release A" if rid == a else "release B" if rid == b else "another release"
            print(f"  {rid}  {n} spans    ({name})")
        print(f"\n  RESULT: {'PASS: one line, release A, and none for B' if passed else 'FAIL: read the lines above'}")
        print(f"  The confirmer can read this session's spans at {BASE}/traces/session/{s['session_id']}\n")
        self.rec["steps"]["5"] = {"session": s, "since": restart, "spans_by_release": counts, "passed": passed,
                                  "traces_page": f"/traces/session/{s['session_id']}", "done_utc": utc_now()}
        self.event("step 5 done", passed=passed)

    def step6(self) -> None:
        heading("Step 6 of 6: the confirmer outside the team")
        name = ask("  The confirmer's full name")
        print("  Paste or type the confirmer's message. End it with an empty line.")
        lines = []
        while True:
            line = input("  > ")
            if not line.strip():
                if lines:
                    break
                continue                # an empty line before any text (a paste that starts with one) is skipped
            lines.append(line)
        self.rec["steps"]["6"] = {"confirmer": name, "message": "\n".join(lines), "done_utc": utc_now()}
        self.event("confirmation recorded", confirmer=name)

    def kill_only(self) -> None:
        """The kill switch alone, on the release on disk: a session page for the switch, a new request, the pull,
        one turn whose calls are refused, the revive, and the confirmer."""
        from agent import control
        from agent.ops import release
        heading("The kill switch, alone: 1 of 3, the pull")
        self.rec["mode"] = "kill-only"
        self.rec["release"] = release.release_id(ROOT)
        print(f"  The release on disk: {self.rec['release']}")
        wait("Enter: start the app")
        self.start_app()
        sid = self.new_session()
        who = self.rec["who"]["kill_switch"]
        print(f"  {who}: open {BASE}/console/{sid} and type:")
        print("      /kill drill: show that calls are refused")
        state = wait_for_kill(who)
        print(f"  The desk is OFF: by {state['who']}, why \"{state['why']}\", at {state['at']}.")
        self.event("kill switch pulled", **state)
        heading("The kill switch, alone: 2 of 3, a turn while the desk is off")
        wait("Enter: add a new request, and run one turn")
        refusal = self.refused_turn("while the desk is off")
        wait("Enter: revive the desk")
        revived = control.revive(self.rec["who"]["operator"])
        print(f"  The desk is ON again, at {revived}.")
        self.event("revived", at=revived)
        self.rec["steps"]["kill"] = {"kill_state": state, "refusal": refusal, "revived_at": revived}
        self.save()
        heading("The kill switch, alone: 3 of 3, the confirmer outside the team")
        self.step6()

    def kill_markdown(self) -> str:
        k = self.rec["steps"].get("kill", {})
        r, state = k.get("refusal", {}), k.get("kill_state", {})
        s6 = self.rec["steps"].get("6", {})
        refused = "; ".join(f"`{c['tool']}` (run `{c['run_key']}`)" for c in r.get("refused", [])) or "none"
        taken = (f"{seconds_between(state['at'], k['revived_at']):.0f} seconds"
                 if state.get("at") and k.get("revived_at") else "—")
        rows = [
            ("Date", f"{self.rec['started_local']} to {local_of(self.rec.get('finished_utc'))}"),
            ("Release", f"`{self.rec.get('release')}`"),
            ("Kill switch pulled at", f"{both(state.get('at'))} (by {state.get('who')}: \"{state.get('why')}\")"),
            ("The new request", f"`{r.get('request', {}).get('request_id')}` on `{r.get('request', {}).get('thread')}`: "
                                "a standard grant, Jira editors for Emil Brennan"),
            ("The turn while the desk was off", f"session `{r.get('turn', {}).get('session_id')}`; tool calls refused: "
                                                 f"{refused}; calls that ran: {len(r.get('ran', []))}; "
                                                 f"tried again: {r.get('retried')}"),
            ("Shown", "yes: each call refused with verdict `killed`, none ran, none tried again"
                      if r.get("shown") else "NO: read the session's spans"),
            ("Desk revived at", f"{both(k.get('revived_at'))}; {taken} after the kill"),
            ("Who ran it", f"{self.rec['who'].get('operator')} (the console), {self.rec['who'].get('kill_switch')} "
                           "(the kill switch)"),
            ("Confirmed from our traces by, outside the team",
             f"{s6.get('confirmer')}: read the spans of session `{r.get('turn', {}).get('session_id')}`. In their "
             f"words: \"{s6.get('message', '').replace(chr(10), ' ')}\""),
        ]
        table = "\n".join(f"| {a} | {b} |" for a, b in rows)
        return f"""
## The kill switch, run again with a request waiting

In the drill above, the turn while the desk was off had no request to work on, so it tried no tool call and nothing was
refused (Shruti Tewaney's review). This run adds one new request just before that turn, so the turn must try a call.
Written by `scripts/drill.py --kill-only`; the full record is `state/drill/{self.path.name}`.

| Field | Value |
|---|---|
{table}
"""

    def finish(self) -> None:
        self.stop_app()
        clean = subprocess.run(["git", "diff", "--quiet", "--", PROMPT], cwd=ROOT).returncode == 0
        self.rec["prompt_back_as_committed"] = clean
        self.rec["finished_utc"] = utc_now()
        self.save()
        kill_only = self.rec.get("mode") == "kill-only"
        record = self.kill_markdown() if kill_only else self.record_markdown()
        if kill_only and not self.rehearse:
            drill_md = ROOT / "ops" / "drill.md"
            text = drill_md.read_text(encoding="utf-8").rstrip("\n") + "\n"
            drill_md.write_text(text + record, encoding="utf-8", newline="")
            print("  The kill switch's record is added at the end of ops/drill.md.")
            print(f"  The JSON record: {self.path}")
            return
        if self.rehearse:
            out = self.folder / "drill-record.md"
            out.write_text(record, encoding="utf-8")
            print(f"  A rehearsal: ops/drill.md is not changed. The record it would write: {out}")
        else:
            drill_md = ROOT / "ops" / "drill.md"
            text = drill_md.read_text(encoding="utf-8")
            head = text.split("## The record")[0]
            drill_md.write_text(head + record, encoding="utf-8", newline="")
            print("  The record is written in ops/drill.md. Commit it with the drill's JSON record.")
        print(f"  {PROMPT}: {'as committed, so the rollback put it back' if clean else 'CHANGED: read git diff'}")
        print(f"  The JSON record: {self.path}")

    def record_markdown(self) -> str:
        st = self.rec["steps"]
        s1, s2, s3, s4, s5, s6 = (st.get(k, {}) for k in "123456")
        kill = s3.get("kill_state", {})
        mono = {e["what"]: e.get("monotonic_s") for e in self.rec["events"]}
        kill_at, revive_at = kill.get("at"), s4.get("revived_at")
        taken = (f"{seconds_between(kill_at, revive_at) / 60:.1f} minutes, from the kill switch's own times"
                 if kill_at and revive_at else "—")
        if mono.get("kill switch pulled") is not None and mono.get("revived") is not None:
            taken += (f"; {(mono['revived'] - mono['kill switch pulled']) / 60:.1f} minutes on the script's monotonic "
                      "clock, from when the script saw the kill")
        roll = s4.get("rollback", {})
        lines_out = "\n".join(f"{rid}  {n} spans" for rid, n in s5.get("spans_by_release", {}).items())
        who = self.rec.get("who", {})
        message = s6.get("message", "").replace("\n", " ")
        rows = [
            ("Date", f"{self.rec['started_local']} to {local_of(self.rec.get('finished_utc'))}"),
            ("Release A, release B", f"`{s1.get('release_a')}`, `{s2.get('release_b')}`"),
            ("Kill switch pulled at", f"{both(kill.get('at'))} (by {kill.get('who')}: \"{kill.get('why')}\")"),
            ("Rollback started, and finished (release A on disk, app restarted)",
             f"started {both(s4.get('started_utc'))}, finished {both(roll.get('at'))}; release A on disk: "
             f"{s4.get('is_release_a')}; app restarted {both(s4.get('restart_utc'))}; "
             f"desk revived {both(s4.get('revived_at'))}"),
            ("Time taken, kill to revive", taken),
            ("Calls refused while the desk was off",
             ("; ".join(f"`{c['tool']}` (run `{c['run_key']}`)" for c in s3.get("refusal", {}).get("refused", []))
              or "none: the turn tried no tool call") + f"; calls that ran: {len(s3.get('refusal', {}).get('ran', []))}"),
            ("Who ran it", f"{who.get('operator')} (rollback), {who.get('kill_switch')} (kill switch)"),
            ("The check's output", f"{'pass' if s5.get('passed') else 'FAIL'}: "
                                   + "; ".join(f"`{r}` {n} spans" for r, n in s5.get("spans_by_release", {}).items())),
            ("Confirmed from our traces by, outside the team",
             f"{s6.get('confirmer')}: read the check's output and the spans of session "
             f"`{s5.get('session', {}).get('session_id')}`. In their words: \"{message}\""),
        ]
        table = "\n".join(f"| {k} | {v} |" for k, v in rows)
        sessions = "\n".join(
            f"| {label} | `{s.get('session_id')}` | {both(s.get('utc'))} | "
            + ", ".join(f"`{r}` {n}" for r, n in (s.get("releases") or {}).items()) + " |"
            for label, s in (("1: release A", s1.get("session", {})), ("2: release B", s2.get("session", {})),
                             ("3: while the desk is off", s3.get("refused_turn", {})),
                             ("5: after the rollback", s5.get("session", {}))))
        return f"""## The record

Written by `scripts/drill.py`; the full record is `state/drill/{self.path.name}`. Each time is the laptop's local time, with UTC after it: spans keep their times in UTC and the check compares them as
text, so the check uses UTC. Lengths of time are also measured on the script's monotonic clock.

| Field | Value |
|---|---|
{table}

The sessions:

| Step | Session | Ended | Spans, by release |
|---|---|---|---|
{sessions}

The check (`python -m agent.ops.rollback spans --since "{s5.get('since')}"`):

```
{lines_out}
```

The rollback's line in `state/releases/rollbacks.jsonl`:

```
{json.dumps({k: roll.get(k) for k in ("from", "to", "by", "at", "scope", "wrote", "removed", "release_now")})}
```

After the drill, `{PROMPT}` is as committed: {self.rec.get('prompt_back_as_committed')}.
"""


# -- the console ------------------------------------------------------------------------------------------

def port_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def wait_for_kill(who: str) -> dict:
    """Watch the kill switch until it is pulled: no key to press, so no key pressed too early stops the drill."""
    from agent import control
    print(f"\n  Waiting for {who} to pull the kill switch. No key is needed: the drill goes on by itself.")
    print("  (Only to stop the whole drill: Ctrl+C.)")
    shown = time.monotonic()
    while True:
        state = control.kill_state()
        if state["killed"]:
            return state
        if time.monotonic() - shown >= 30:
            print("  Still waiting: the desk is on.")
            shown = time.monotonic()
        time.sleep(1)


def heading(text: str) -> None:
    print(f"\n{'=' * 78}\n {text}\n{'=' * 78}")


def ask(prompt: str, default: str | None = None) -> str:
    shown = f"{prompt} [{default}]: " if default else f"{prompt}: "
    while True:
        value = input(shown).strip()
        if value or default is not None:
            return value or default
        print("  This needs an answer.")


def wait(prompt: str) -> None:
    if input(f"\n  {prompt} (q to stop) > ").strip().lower() == "q":
        raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The rollback drill, step by step.")
    parser.add_argument("--rehearse", action="store_true",
                        help="a scripted model, and its own state and traces in a new temporary folder")
    parser.add_argument("--port", type=int, default=8000, help="the app's port (default 8000)")
    parser.add_argument("--kill-only", action="store_true", help="the kill switch alone, with a request waiting")
    args = parser.parse_args(argv)
    global PORT, BASE
    PORT, BASE = args.port, f"http://127.0.0.1:{args.port}"
    if args.rehearse:
        tmp = Path(tempfile.mkdtemp(prefix="drill-rehearsal-"))
        os.environ["PROJECT_STATE_DIR"] = str(tmp / "state")
        os.environ["PROJECT_TRACES_DIR"] = str(tmp / "traces")
        print(f"A rehearsal: state and traces in {tmp}; the model is {REHEARSAL_BACKEND}.")
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    drill = Drill(args.rehearse)
    try:
        drill.preflight()
        steps = ((drill.kill_only,) if args.kill_only else
                 (drill.step1, drill.step2, drill.step3, drill.step4, drill.step5, drill.step6))
        for step in steps:
            step()
        heading("Done")
        drill.finish()
        return 0
    except KeyboardInterrupt:
        drill.event("stopped by the operator")
        print("\n  Stopped. What was done is in the record:", drill.path)
        return 1
    finally:
        drill.stop_app()
        if (ROOT / PROMPT).read_text(encoding="utf-8").endswith(PROMPT_LINE) and not drill.rec["steps"].get("4"):
            print(f"  Note: {PROMPT} still has the drill's line, since the rollback did not run. "
                  f"`git checkout -- {PROMPT}` puts it back.")


if __name__ == "__main__":
    sys.exit(main())
