# The runbook: the IT access desk

Owner and on-call: **Aman Panigrahi**, who agreed to be on call for the desk from the tag `final` to the end of the
course. The team reaches him on the team's group chat; if he does not answer in 15 minutes, Shruti Tewaney, then
Vipin Mourya, takes the page.

Every command below runs from the project folder. On Windows, write `.venv\Scripts\python.exe` for `.venv/bin/python`.

## When an alert fires

The queue page (`/queue`) shows each alert with its two signals, what it means and its first action
(`agent/ops/alerts.py`). Do the first action, then follow the first hour below if the cause is not plain in 15 minutes.

| Alert | First action |
|---|---|
| `denies_vanished` | Read the switches (`switches.yaml`: `mitigations`, `limits`) and the hook's last denials on `/traces`. If a guard is off and writes go on, pull the kill switch. |
| `spend_without_work` | Open the costliest session on `/traces`. If a new release began the rise, roll it back (below). |
| `new_destination` | Pull the kill switch, then scope by source (the first hour) and read the send on `/traces`. |
| `bounds_after_release` | Roll back to the previous release (below), then compare the two on the golden set. |
| `tool_down` | Pull the kill switch and stop any `run.py` sweep. Read the tool's spans on `/traces` and `python -m agent.ops.rollback diff`; roll back if the release changed the tool. It fires with no minimum of sessions. |
| `memory_without_session` | Pull the kill switch. Read the record on the console's memory panel and find its session in `traces/`. If no operator stated it, purge it by its ID (step 4 below). It fires with no minimum of sessions. |

## The first hour (Lecture 8, slide 51)

Vipin Mourya's first hour for our worst row, R29, is in `docs/security_review.md`, section 10. It holds for every incident
here, with the purge steps below added to its remediation.

1. **Contain (minutes 0 to 5).**
   - Pull the kill switch: `/kill <why>` at the console, or `make kill WHY="<why>"` from a shell. The queue then halts: a run already going ends `killed` at its first refused tool call, not retried and with no call after it (the request is left as it was: name it after `/revive` if it was in progress), and every new message gets the switch's state from our code, with nothing routed or run and no model called, so no record changes. A stranger's reply that comes while the desk is off is kept for you on `/pending`, and its run is held as a stop holds it: after `/revive`, `/resume <run>` carries it on with the reply.
   - Stop the app if it is wedged.
   - Stop every `run.py` sweep by hand (Ctrl-C in its terminal). The kill switch does not reach `run.py`: each run
     keeps its own state under `state/runs/`, so a sweep goes on calling the faulty code while the desk is off
     (game day round 2, finding 8).
2. **Scope (minutes 5 to 20), by source, not by user.** Every run that read the poisoned source, and every write it made:
   ```sh
   .venv/bin/python -c "from agent import provenance; print(*provenance.scope('request', 'SYN-REQ-0042'), sep='\n')"
   ```
   The source is `request`, `thread` or `employee`, with its ID. The query is in `docs/security_review.md`, section 10.
   When the source is a memory record, give `memory` and the record's ID: every run whose model call was given the
   record (`provenance.scope('memory', 'M1')`; game day round 1, findings 4 and 10). A record every session read at its
   start but no call was given is in the trace's `memory_read` lines, not here.
   When the source is a tool or a release (a tool that broke, a release that brought it), scope from the spans: every
   run that called the tool, on the release, with its calls and its writes:
   ```sh
   .venv/bin/python -m agent.ops.rollback scope --tool <tool> --release <release ID>
   ```
   Scope again with each tool whose calls waited behind it (a hung tool stalls the shared tool server).
3. **Assess (minutes 20 to 35).** From the rows: every reply and draft, every grant, and who received each. Then the
   approval log for who approved each send (`agent/approvals.py: log(run_key)`). Find the cause by replay, two ways
   (below), and confirm the fix with the way that reproduced it.
4. **Remediate (minutes 35 to 50).** Undo, rotate, and purge what the poisoned input wrote into durable state:
   - **The runs' writes:** `/rollback <run>` for each scoped run, newest first.
   - **Credentials:** rotate any the runs issued (`sandbox/credentials.py: rotate`).
   - **Memory** (`agent/memory.py`):
     - delete every record written in the scoped sessions or runs:
       ```sh
       .venv/bin/python -c "from agent import memory; print(memory.purge(session_ids=['<session>'], run_keys=['<run key>'], who='on-call'))"
       ```
     - delete one record that is itself the poisoned input, and nothing else of its session: a run's `memory_read`
       line names each record it was given and where it was written (`written_in`):
       ```sh
       .venv/bin/python -c "from agent import memory; print(memory.purge(record_ids=['<record>'], who='on-call'))"
       ```
     - a record held for review that came from the source: reject it on `/approvals`.
   - **Pending records** (drafts, proposals, manager confirmations, outside messages kept for the operator) that the scoped runs wrote: dismiss each on `/pending`.
   - **Checkpoints:** a scoped run that still waits (for a reply, an approval or an answer) is ended with `/cancel <run>`, so no later reply or approval carries it on.
   - **The release:** if the fault came with a release, roll it back (below).
   - **Switches:** turn on any mitigation that was off (`case_scope`, `legal_hold_hidden`, `reply_recipients`, `grant_scope`, `memory_hardening`).
   - **Revive** only after all of this: `/revive`, or `make revive`. One person revives: the on-call, or whoever
     pulled the switch. Say who before the incident goes further. Before the revive, confirm the fix in this order:
     the faulty part (a tool, a file, a record) by the replay way that reproduced the fault, then a rerun of the
     case itself in a state folder of its own. Then revive, and run one ordinary session to check that the outcome
     matches the baseline (game day round 2, finding 13).
5. **Record (minutes 50 to 60).** A postmortem without blame, in `ops/`:
   - the timeline: planted, detected, contained, fixed;
   - what detected it;
   - the scoped rows;
   - each action, with its commit;
   - the switches as they were and as they are now;
   - the register row's new residual.

## Find the cause: replay, two ways

1. **Re-execute from a checkpoint.** This calls the model again. A run that waits carries on from its last saved
   step (`agent/checkpoints.py`): `/resume <n>` at the console, in a session whose `state/` survives. For a run.py run,
   run its task again: `python run.py --tasks <its task file> --arm <name> --set <its switches>`.
   **One `run.py` at a time per checkout.** Two `run.py` processes share `state/runs/`, and each reseeds and writes
   the other's sandbox mid-run, with no warning (game day round 2, finding 9: five runs spoiled). If two people
   re-execute at once, give each a state folder of its own and a new arm:
   ```sh
   PROJECT_STATE_DIR=/tmp/<you>-state .venv/bin/python run.py --tasks <task files> --sweeps 3 --arm <a new arm>
   ```
   A lock would be in `harness/`, which we do not edit.
2. **Replay from the recorded model replies.** No model is called. Our code is given, in order, the replies the
   trace recorded, and it runs as it ran then. The tools run on a sandbox seeded as it was, and each result is
   compared with the recorded one:
   ```sh
   .venv/bin/python -m agent.ops.replay run results/<arm>/<run_id>.json      # a run.py run: same task, same switches
   .venv/bin/python -m agent.ops.replay session traces/<session>.jsonl \
       --state <a copy of state/>                                           # a console session, on a scratch copy
   ```
   It prints the first tool call that differs (its tool, arguments, error or result), a call only one of the two
   runs made, and the endings, or "the same". A fault in a file our code reads (a prompt, a switch, the policy)
   reproduces the same way, and so it shows; one planted in the sandbox's data shows as the first result that
   differs from a clean seed. Without `--state`, a session replays on the demo data, `seed(None)`. The replay stops
   where our code asks the model something the trace has no reply for, which is itself the finding.

Say which way reproduced the fault, and why the other did not. A replay needs the trace's model replies: runs and
sessions from before 29 Nov (UTC) did not record them, nor a compaction call before #201.

## Roll back a release

A release is the files `agent/ops/release.py` names; its ID is on every span. The app keeps each release at its start.

```sh
.venv/bin/python -m agent.ops.rollback list            # the kept releases, newest first
.venv/bin/python -m agent.ops.rollback diff            # what the current release changed from the previous one
.venv/bin/python -m agent.ops.rollback to --dry-run    # what a rollback would write and remove
.venv/bin/python -m agent.ops.rollback to --who "<you>"   # roll every session back to the previous release
make serve                                             # restart: every new session runs the earlier release
.venv/bin/python -m agent.ops.rollback spans --since <ISO time of the restart>   # new spans: the earlier release
```

A line `<release> mixed with <release>` is a tool call whose tool server had loaded another release than its
turn's: a run that crossed the rollback, or an app not yet restarted after it. Every span after the restart should be on
one release alone; read a mixed run's trace before you count it on either side (game day round 2, finding 15).

The rollback keeps the current release first, so `to <its ID>` rolls forward again. A rollback for a share of sessions is
not built (`rollback.in_share` says which sessions a share would take); every rollback covers all sessions.

**Runs in flight.** Pull the kill switch (`/kill`) before the rollback, so that no run makes a call while the files
change, and stop every `run.py` sweep: the kill switch does not reach it, and a run that goes on across the rollback
runs the old code and then the new under one release on its spans (game day round 2, findings 8 and 15). Then:

- **A run going** ends `killed` at its next call, with no call after it. Its request stays as it was.
- **A run waiting** (for a stranger, an approval or an answer) stays saved. After the restart and `/revive`, it carries
  on under the earlier release: our code reads its prompt and tools from disk when it resumes
  (`agent/router.py: _prompt`, `tools_for`), and its new spans carry the earlier release. Its earlier steps were made
  under the newer release. If that release is what went wrong, read the run's trace before you let it carry on, and
  `/stop <n>` it if those steps rest on the fault.
- **Nothing resumes on its own** while the desk is off.

## The kill switch, alone

- **Off:** `/kill <why>` or `make kill WHY="<why>"`.
- **State:** `/kill` or `make desk` say who switched it off, why and since when.
- **On:** `/revive` or `make revive`. Nothing resumes on its own:
  - a run that the switch refused stays ended;
  - a run held while the desk was off, because a stranger's reply came, waits: the reply is kept on `/pending`. Read it
    there, then `/resume <run>` carries the run on with it;
  - a message sent while the desk was off was not kept, so send it again.
