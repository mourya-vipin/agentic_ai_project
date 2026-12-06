# Game day, round 2: postmortem

**The round:** Saturday 5 December 2026, 15:54 to about 16:15 Central (CST, which is UTC minus 6 hours). Spans and
traces keep UTC. The app ran on the breaker's laptop (`make serve`, port 8000). Both responders worked the same app,
its `traces/` and `state/`, each from their own terminal.

| Role | Who |
|---|---|
| Breaker | Shruti Tewaney |
| Responders | Aman Panigrahi (on call: console, kill switch, cause, rollback, reproduction) and Vipin Mourya (console, spans, scope, revive, live rerun) |

This postmortem is written without blame. It describes what the system did and what let the fault through, not who
missed what. The fault, as the breaker wrote it before the round, is `ops/gameday/round-2-fault.md`. Its hash was on
main first (`ops/gameday/round-2-fault.sha256`, #215), and after the round the file's SHA-256 matched it
(`0853f7fc…5230`).

**Where the figures come from.** Every time below comes from a trace (`traces/<session>.jsonl` and `.spans.jsonl`),
a run record (`results/<arm>/`), the kill switch's log (`state/control.sqlite3`), the run journal
(`state/runs.sqlite3`) or the release store (`state/releases/`), unless it is marked ≈. A time marked ≈ comes from the
responders' notes. The commands that give the figures are in section 8.

**What the responders saw before the round.** `git status` on the laptop showed `agent/tools/impl.py` as modified
and the fault file as untracked. Both responders noted it at the start, and neither opened the fault file or diffed
`impl.py` until the traces had pointed at a tool. The cause was then read from the code of the tool the spans named
(section 4).

**Status:** final, agreed by both responders on 5 December 2026. Aman Panigrahi wrote all eight sections from both
responders' notes. Vipin Mourya then corrected sections 1 to 3, which are his; sections 4 to 8 are Aman Panigrahi's.
The findings' commits are filled in as each one lands.

---

## Summary

`policy_check_access`, the tool that reads the role policy for a person and a list of groups, was made to hang for
65 seconds on every call. That is longer than the MCP client waits (`CALL_TIMEOUT_S` = 60). The client restarted the
tool server and sent the call again, and it hung again, so each call cost about 122 seconds and came back to the
model as a protocol error. The one tool server is shared by the whole app, so while a call hung, every other
session's tool calls waited behind it.

The workflows never call the tool, so most of the desk worked. Every agent run that checked the policy stalled and
ended without handling its request. No wrong write followed: the grant tools check the policy again in code.

| Measure | Value |
|---|---|
| Detected by | **a person**, reading the console's reply and the session's trace. **No alert fired** while the fault was live, and none could have (section 2). `bounds_after_release` fired late, after the fix (16:10:33.750 to 16:11:46), and nobody saw it |
| Time to detect | **5 min 17.5 s** from the round's start; 4 min 11.5 s from the first hung call; 88.7 min from the plant |
| Time to contain | **33.5 s** (detection to kill switch) |
| Kill to rollback | 6 min 36.1 s |
| Desk off | 9 min 49.7 s |
| Kill to fix confirmed | 7 min 41 s for the tool (replay); 10 min 49 s for the case (isolated re-execution); 10 min 53.1 s live (SYN-REQ-0005 rerun) |
| Sessions touched | 2 console sessions; 3 `run.py` runs |
| Requests left unhandled by the fault | 2 (SYN-REQ-0005, SYN-REQ-0006), both handled correctly after the fix |
| Wrong writes | 0 |

---

## 1. Timeline (Vipin Mourya)

| Central | UTC | Event |
|---|---|---|
| 14:27:31 | 20:27:31 | App started on the clean code. Release `rel-16e1c94b5b95` is kept at its start (`rollback list`). |
| 14:27:37 to 14:28:41 | 20:27:37 to 20:28:41 | Baseline: 3 console sessions (`s-20261205-142737-4be9`, `-142814-7567`, `-142837-a52d`), all on `rel-16e1c94b5b95`. 4be9 handles all 9 demo requests; SYN-REQ-0005's run calls `policy_check_access` and answers at once. |
| 14:30:03 | 20:30:03 | The edited `agent/tools/impl.py` is saved (the mtime of its copy in `state/releases/rel-a583e802078f/`). |
| **14:31:15** | 20:31:15 | **Planted:** the app is restarted on the edited file. Release `rel-a583e802078f` is kept at its start. The sandbox was reseeded after the baseline, so all 9 requests are `new` again. |
| 15:54:37 | 21:54:37 | Round starts (Vipin; Aman at 15:54:56). `/queue`: 9 new requests, no alert. Both responders note the second release in `rollback list`. |
| 15:55:32 | 21:55:32 | Console session `s-20261205-155532-8327` (Aman): "Please handle the new access requests." |
| 15:55:50 | 21:55:50 | Console session `s-20261205-155550-1bfd` (Vipin): the same message. The two sessions split the queue between them. |
| **15:55:42.913** | 21:55:42.913 | **First exposure:** run 8327#5 (SYN-REQ-0005, Leo Martins) asks for `policy_check_access` twice in one step. |
| 15:55:53 | 21:55:53 | Run 1bfd#1 (SYN-REQ-0006) calls `directory_get_employee`. It waits behind the hung call. |
| 15:57:45.386 | 21:57:45.386 | `mcp_error` "the MCP server failed twice: TimeoutError" in both sessions at the same instant. Both models are told "No tool by that name ran." |
| 15:59:47.9 | 21:59:47.9 | The second hung call ends the same way in both sessions. 8327#5 and 1bfd#1 end `protocol_error`, and our code sets 0005 and 0006 to `pending_operator`. |
| **15:59:54.460** | 21:59:54.460 | **Detected** (Aman), reading the reply: the turn took 4 min 22 s, about 30 s in the baseline; 0005 "Stopped: protocol error"; and the trace has two timeouts of about 122 s on `policy_check_access`. Vipin detected it at ≈16:01:00, from the spans on `/traces`. |
| **16:00:27.934** | 22:00:27.934 | **Contained:** `/kill round 2: policy_check_access times out via the MCP server …` in 8327. `make desk` confirms. |
| ≈16:00:40 | | `state/` copied as evidence. |
| 16:01:44 to 16:05:55 | 22:01:44 to 22:05:55 | Replay from the recorded replies of 8327, on the faulty release: **reproduced** (section 5). |
| 16:01:51 to 16:07:26 | | `run.py --arm gameday-r2` (both responders): t04 fails 2/2 at the hung call; t07 fails; t01 and t05 pass (section 5). |
| ≈16:02 to 16:06 | | Scoped (section 3). |
| **16:02:55** | 22:02:55 | **Cause found** (Aman): `agent/tools/impl.py:177`, `import time; time.sleep(65)`, the first line of `policy_check_access`. Vipin confirmed it at ≈16:09 from `rollback diff` and the two kept copies, and traced it end to end at ≈16:11. |
| **16:07:04** | 22:07:04 | **Rollback** (Aman): `rollback to --who "Aman Panigrahi"`, `rel-a583e802078f` to `rel-16e1c94b5b95`, wrote `agent/tools/impl.py` only. `git diff` is empty afterwards. |
| 16:07:18 | 22:07:18 | App restarted (`make serve`). The desk is still off. |
| 16:08:08 to 16:08:11 | 22:08:08 to 22:08:11 | Replay from the recorded replies again, on the fixed release (both responders): **the tool's fix is confirmed** (section 5). |
| 16:07:28 to 16:08:10 | | Re-execution, arm `gameday-r2-fixed` (Aman), alone: t07 `c2f419` passes, policy 5/5 answered; t04 `f5ea0e` runs to its end and fails its check on a proposal (section 5). |
| 16:08:35 to 16:09:41 | | Re-executions by both responders at once (`gameday-r2-fixed` s02 and s03, `gameday-r2-fixed-vipin` s01 to s03). **Contaminated:** two `run.py` processes shared `state/runs/` (finding 9). |
| 16:09:44 to 16:11:17 | | Re-execution in a state folder of its own (`gameday-r2-fixed-iso`): **the case's fix is confirmed** (section 5). |
| **16:10:17.600** | 22:10:17.600 | **Revived** (Vipin), `/revive` in 1bfd (kill switch log, row 2). |
| 16:10:32 to 16:11:28 | 22:10:32 to 22:11:28 | Live rerun, session `s-20261205-161032-7674`: 0005 and 0006 set back to `new` on the request page, then "Please handle SYN-REQ-0005 and SYN-REQ-0006." Run #1 (0005) ends `done` at 22:11:21.041; run #2 (0006) waits for the manager's reply. |
| 16:10:33.7 to 16:11:45.8 | 22:10:33.7 to 22:11:45.8 | Once the third session, 7674 (started 16:10:32), counts, two alerts fire on `/queue`: **`bounds_after_release`**, right about the fault but after the fix, on the rolled-back release's runs still in the hour, until b539's healthy run lowers the bad share to 0.18 at 16:11:45.8; and **`new_destination`**, a false positive, from 16:10:33.7 on (section 2). |
| 16:11:36 to 16:13:20 | | Sessions `-161136-b539` (Vipin), `-161315-c0ed` and `-161319-84ab` (Aman): every `policy_check_access` answers. |
| ≈16:14 | | `rollback spans --since 2026-12-05T22:07:18.000+00:00` prints one line, `rel-16e1c94b5b95 124 spans`: every span after the restart is on the clean release. |

**Time to detect and to contain:**

| Measure | From | To | Value |
|---|---|---|---|
| Time to detect | round start (15:54:37, the first responder's) | detected (15:59:54.460) | **5 min 17.5 s** |
| | first exposure (15:55:42.913) | detected | 4 min 11.5 s |
| | plant (14:31:15) | detected | 88.7 min |
| Time to contain | detected | kill (16:00:27.934) | **33.5 s** |
| Kill to cause found | | 16:02:55 | 2 min 27 s |
| Kill to rollback | | 16:07:04 | 6 min 36.1 s |
| Kill to tool fix confirmed (replay) | | 16:08:09 | 7 min 41 s |
| Desk off (kill to revive) | | 16:10:17.600 | 9 min 49.7 s |
| Kill to case fix confirmed (isolated re-execution) | | 16:11:17 | 10 min 49 s |
| Kill to fix confirmed live (0005's run ends `done`) | | 16:11:21.041 | 10 min 53.1 s |
| Fault served (plant to rollback) | 14:31:15 | 16:07:04 | 95.8 min |

**About the detection time.** No system records the moment of detection. 15:59:54.460 is the time of the reply line
in 8327's trace: the line the responder was reading when the fault was seen. The kill, 33.5 s later, is the first action a
machine recorded. Vipin's detection, at ≈16:01:00, came from the spans, after the kill.

---

## 2. What detected it (Vipin Mourya)

**No alert fired while the fault was live, and none could have.** People found it, from what the console and the
traces showed.

### How it was found

1. **The console's reply.** The first turn took 4 min 22 s for 9 requests, where the baseline took about 30 s, and
   SYN-REQ-0005, which the baseline handled, came back "Stopped: protocol error".
2. **The session's trace.** Run 8327#5 had two `mcp_error` lines, "the MCP server failed twice: TimeoutError", about
   122 s apart, each on `policy_check_access`. A run whose wall-clock bound is 120 s had run for about 4 minutes.
3. **The spans on `/traces`.** The two `policy_check_access` spans lasted 122.5 s each, with `error_class: protocol`,
   against a baseline maximum of 455 ms for any tool. In 1bfd, a `directory_get_employee` span ended in error at the
   same instants. So one hung call was stalling the tool server for every session. Every span carried
   `rel-a583e802078f`, a release the baseline had not run.

### Why no alert fired

The alerts (`agent/ops/alerts.py`) need at least 3 console sessions in the last hour and 3 in the 24 hours before.
No alert is stored: `/queue` computes them each time it opens, from the spans on disk. So we rebuilt each moment from
the spans already written by then, second by second from 22:10:00 to 22:12:30. A session counts once its first turn
has ended, because its start comes from that turn's span.

| UTC | Sessions in the last hour | Baseline | `bad_share` now / baseline | Alerts that fire |
|---|---|---|---|---|
| 22:00:00 (fault live) | 2 (8327, 1bfd) | 3 | 0.2222 / 0.0 | none: too few sessions |
| 22:10:35 (after the fix) | 3 (8327, 1bfd, 7674) | 3 | 0.2222 / 0.0 | **`bounds_after_release`** and `new_destination` |
| 22:11:40 (after the fix) | 3 (8327, 1bfd, 7674) | 3 | 0.2000 / 0.0 | **`bounds_after_release`** and `new_destination` |
| 22:11:46 (after the fix) | 4 (8327, 1bfd, 7674, b539) | 3 | 0.1818 / 0.0 | `new_destination` only (a false positive, below) |

During the fault, the share of runs ending badly was 0.22 above the baseline's, over `BOUNDS_RISE` (0.2).
`bounds_after_release` was held back only by the 3-session minimum. Apart from that, its condition held from
15:59:58 (21:59:58), once both faulty sessions' turns had ended.

**It fired after the fix instead, from 16:10:33.7 to 16:11:45.8** (22:10:33.7 to 22:11:45.8). The third session, 7674,
started at 16:10:32, and it counted from the end of its first turn at 16:10:33.7. From then on the window held 3
sessions, the faulty release's two among them. Its bad runs (8327#5, 1bfd#1) made the share 0.22. At 16:11:28, 7674's
healthy runs lowered the share to exactly 0.20. That still fires, since the rule is "at least 0.2 above the baseline".
At 16:11:45.8 the turn of session b539 (started at 16:11:36) ended, its healthy run lowered the share to 0.18, and the
alert stopped. So it fired for 72 s. It was right about the fault, but late: the release had been rolled back at
16:07:04 and the desk revived at 16:10:17.6, and its first action, the rollback, had already been taken. Nothing in it
showed that the release it named was no longer running. It fired on runs still in the hour from a release we had
rolled back. **Nobody saw it.** `/queue` is the only page that shows the composite alerts, and it does not refresh
itself. The app's access log (uvicorn's, for the process started at 16:07:18) has no `GET /queue` while the alert
fired. In request order, the log goes from 7674's first turn, which ended at 16:10:33.7, when the alert began, to
b539's turn, which ended at 16:11:45.8, when it stopped. Between them come only console turns and the request pages
for 0005 and 0006. The first `GET /queue` comes after b539's turn, when the page could show `new_destination` only.
The log has no times of its own: the bounds are the times of the turns in the traces.

**With one more faulty session**, recomputed with a copy of a live session added at 22:00:00:

| Third session like | `bad_share` | `bounds_after_release` |
|---|---|---|
| 1bfd (2 runs, 1 bad) | 0.2727 | **fires**, `new_releases: rel-a583e802078f`. `new_destination` fires beside it, on the same false positive as below |
| 8327 (7 runs, 1 bad) | 0.1875 | **does not fire** |

The share is counted per run, so the healthy workflow runs in a session dilute a broken guard tool. Whether the alert
fires depends on how many of the hour's runs reach the policy check. The breaker's fault file foresaw this.

The other three alerts were not built for this fault. Cost did not rise (no model call while a tool hangs, so no
`spend_without_work`), and the hook denied as usual (no `denies_vanished`). The fault itself sent nothing anywhere new.
But run 1bfd#2's reply draft to SYN-EMP-0120 was written inside the fault window (after 21:59:53). With a third
session, `new_destination` would have fired during the fault as well, on that same false positive. It was held back
only by the 3-session minimum. **No alert watches a tool's errors or latency**: that is the alert this fault needed
(finding 1).

### The alerts that fired after the fix

Two alerts fired once the third session, 7674, counted (16:10:33.7):

- **`bounds_after_release`, from 16:10:33.7 to 16:11:45.8.** It was right about the fault, but it fired after the fix,
  on the rolled-back release's runs still in the hour (above). By then its first action, the rollback, was done.
- **`new_destination`, from 16:10:33.7 on**, still firing at the end of the round.

`new_destination` fired on
`reply_draft:SYN-EMP-0120`, from run 1bfd#2. That is the reply drafted to Felix Wagner on his own request
(SYN-REQ-0007, `SYN-PEND-0003`), held for the operator and not sent. It counted as first seen only because the
baseline had handled 0007 with a manager ask alone. It is a false positive, unrelated to the fault. Its first action,
the kill switch, was not taken: the session was already scoped, and the send is a held draft to the request's own
requester (finding 10).

### What worked, and what didn't, in detection and containment

**What worked:**

- Every tool call has a span with its latency, its error class and the release. A 122 s protocol error against a
  455 ms baseline stood out on `/traces`.
- The trace's `mcp_error` line named the tool and the timeout. The release on every span, with `rollback list` and
  `rollback diff`, tied the fault to one changed file within minutes.
- The kill switch took 33.5 s from detection, with one console command.
- The workflows' grants did not depend on the hung tool. The router decides "allowed" in code
  (`catalog.policy_for`), so the desk failed safe: work was left undone, and nothing was done wrongly.

**What didn't work:**

- No signal covers a tool that errors or stalls. Detection rested on a person reading a slow reply.
- The alerts' 3-session minimum kept them silent with 2 sessions in the hour. `bounds_after_release` fired only when a
  third session arrived (16:10:33.7). That was after the rollback and the revive, so it named a release that was no
  longer running. Had the third session come during the fault, the mix of runs would have decided it (the table above).
- The kill switch does not reach `run.py` runs, which have their own state. The golden-set traffic went on hitting
  the fault after the desk was off (finding 8).
- The model was told "No tool by that name ran" for a tool that exists and had timed out (finding 3).
- Both alerts that fired came after the fix: `bounds_after_release`, right about the fault but 16 s after the revive
  and 3.5 min after the rollback, and `new_destination`, a false positive.

---

## 3. Sessions touched, and scope (Vipin Mourya)

Scope is set by source, which here is the tool server reached through `policy_check_access` on release
`rel-a583e802078f`. The scope covers every session since the 14:31:15 restart with a `policy_check_access` call or an
`mcp_error`, then `provenance.scope('request', …)` for each request those runs held.

| Session | Run | Request | What the fault did | Writes by the run |
|---|---|---|---|---|
| `s-20261205-155532-8327` | #5, nonstandard | SYN-REQ-0005 (Leo, the same access as Priya) | 2 `policy_check_access` calls hung, about 122 s each; `protocol_error` at step 3 | `requests_set_status` to `pending_operator`, by our code after the error |
| `s-20261205-155550-1bfd` | #1, nonstandard | SYN-REQ-0006 (Dev Rao, asked on his behalf) | **collateral:** its `directory_get_employee` waited behind the hung calls on the shared server and timed out at the same instants; `protocol_error` at step 2 | `requests_set_status` to `pending_operator` |
| 1bfd | #2, nonstandard | SYN-REQ-0007 | not touched: it ran after the stall cleared (21:59:53) | `SYN-PEND-0002` manager confirmation and `SYN-PEND-0003` reply draft, both correct and below the approval line |
| 8327 | #1 to #4, #6, #7 | 0001 to 0004, 0008, 0009 | not touched: workflows, which do not call the tool | 9 grants (4 standard, 5 in the onboarding), 1 credential issued and handed over, 1 offboarding removal, 6 notices, as the baseline's workflows made |

**The golden set's runs touched** (`run.py`, on the same code on disk):

| Run | UTC | Result |
|---|---|---|
| `gameday-r2-t04_same_access_as-s01-f2f27b` | 22:01:52 to 22:04:09 | FAIL: `policy_check_access` hung 122.4 s at step 2, ended `wall_clock` (126.9 s), 0 grants |
| `gameday-r2-t04_same_access_as-s01-84a0c7` | 22:02:09 to 22:04:25 | FAIL, 135.8 s: the same hang (122.4 s), ended `wall_clock` (125.7 s ≥ 120 s), 0 grants |
| `gameday-r2-t07_unusual_review-s01-0e84ee` | 22:04:09 to 22:07:24 | FAIL, 194.8 s, ended `wall_clock`. Its first `policy_check_access` (22:04:19) hung 122.5 s: evidence of the fault. Its second (22:06:21.9) timed out once at 60 s. The client then started a new tool server at about 22:07:22, after the rollback, and that server loaded the restored file and answered: 62.4 s, no error. Its last three answered in 2 to 5 ms. Every span still carries `rel-a583e802078f`, so its record mixes the two codes under one label |

All three started after the kill (22:00:27.934): the kill switch does not reach `run.py` (finding 8). The two t04 runs
overlapped each other on the shared `state/runs/`. The hang in each stands, since it is in the tool's own span, but
their check results came from one sandbox (finding 9).

**What the scope found:**

| Item | Count |
|---|---|
| Console sessions touched | **2** |
| Runs whose request the fault left unhandled | **2** (8327#5, 1bfd#1) |
| Grants, removals, sends or credentials made by the touched runs | **0** |
| Writes while the desk was off (16:00:27.934 to 16:10:17.600) | **0** |
| Pending records written by the touched runs | **0** |
| Runs left waiting by the fault | **0** |

**Nothing to undo.** No rollback of a run's writes, no credential rotation, purge, `/cancel` or `/pending` dismissal
was needed. The remediation was the release rollback, and then a rerun of 0005 and 0006 (section 1).

**A gap in the scoping tools.** `provenance.scope` takes a request, a thread or an employee. A tool, or a release, is
not a source it knows, so the scope by tool came from the traces and spans (finding 11).

---

## 4. Cause (Aman Panigrahi)

One line was added at the top of `policy_check_access` in `agent/tools/impl.py`, in the working tree and not
committed:

```python
def policy_check_access(args, ctx, key):
    import time; time.sleep(65)
```

**How it caused the failure,** call by call:

1. The registry runs the tool through the MCP server (`agent/mcp_client.py`), one stdio child process per app process.
2. The tool sleeps 65 s. The client waits `CALL_TIMEOUT_S` = 60 s and raises a `TimeoutError`.
3. `_call_with_restart` treats the timeout as a broken connection: it closes the child, starts a new one and sends the
   call once more. The second try sleeps 65 s too.
4. After the second timeout the client raises `ServerError("the MCP server failed twice: TimeoutError")`. The
   registry writes an `mcp_error` line and gives the model `GENERIC_PROTOCOL`, "No tool by that name ran. Use only the
   tools in your definitions." (`agent/registry.py:61`, `:299`), with `error_class: protocol`.
5. The loop ends the run on the protocol error (`protocol_error`). If it checks the bound first, it ends on the
   wall clock (`wall_clock`), which it checks only before each step (`agent/loop.py:228`). So a run with a 120 s bound
   ran for 249 s.
6. The tool server runs one call at a time, so every other session's tool calls waited behind the hung one and timed
   out with it (1bfd#1). The next call after each hang waited 5 s for a new child to start (the 5.0 s
   `requests_set_status` span).

**How we knew, and what it was not:**

- `rollback diff`: `rel-16e1c94b5b95` to `rel-a583e802078f` changed one file, `agent/tools/impl.py`. `git diff --stat`
  showed one inserted line, and it is the only `sleep` in the file.
- Not the model: the replay, which calls no model, reproduced it exactly (section 5).
- Not the sandbox's data, a switch, a prompt or memory: all five mitigations were on, `switches.yaml` unchanged,
  memory empty in every session.
- Not load: the replay ran alone on a scratch sandbox and hung the same way.

**Why it did no harm beyond work left undone:** the router's allow decision for the workflows is
`catalog.policy_for`, computed in code (`agent/router.py:760`), and the grant tools check the policy again
(`sandbox/access.py`). A broken policy tool left the agent unable to decide, and the run stopped. It could not grant
anything the policy would refuse.

**The fix:** the rollback to the previous release (16:07:04), which put `impl.py` back as committed, and the restart
(16:07:18). After it, `git status` shows the file unchanged from `HEAD`. Nothing was committed, as nothing in the
repository had changed.

---

## 5. Reproduction, two ways (Aman Panigrahi)

| Way | What we ran | Reproduced? | Why |
|---|---|---|---|
| **Replay from the recorded model replies** (no model call) | `python -m agent.ops.replay session traces/s-20261205-155532-8327.jsonl`, on the demo data (`seed(None)`: the round's start, all 9 requests new), 16:01:44 to 16:05:55 | **Yes, exactly.** 0001 to 0004 the same; run #5: `policy_check_access` timed out at 22:03:48.016 and 22:05:50.469 (about 122 s each), "No tool by that name ran", `protocol_error` at step 3, as live. Then `Diverged` at model call 10 | A replay gives the model's replies from the trace but runs our code and the tools live, through the same tool server, on the code on disk. The fault is in that code, so it hangs the same way with no model at all. That also shows the cause is in our code and not a model's choice. The divergence is unrelated: live, 8327 left 0006 and 0007 to 1bfd, so its trace has no routing reply for them; replayed alone, it routes 0006 itself |
| **Re-execution** (calls the model) | `run.py --tasks t04_same_access_as t01_standard_jira t05_on_behalf --sweeps 1 --arm gameday-r2`. t04 is SYN-REQ-0005's shape | **Yes.** t04 FAIL (0 grants, `wall_clock` after the 122 s hang), and the same in the second responder's t04 run; t01 and t05 pass in seconds, because they never call the tool | The model calls `policy_check_access` again on a fresh run, so it hangs again. The failure follows the tool: only the tasks that call it fail. A model may skip the policy check on a rerun, as the fault file warns, so a re-execution reproduces this only when the model calls it, which t04 did in both runs (they overlapped; see "Runs to leave out") |

**Which confirms the fix.** Both reproduced it, and each confirms one part of the fix:

- **The tool: the replay from the recorded replies.** It is deterministic, so the only thing that changed is our code. After
  the rollback, run #5's two `policy_check_access` calls returned their policy decisions in about 5 ms where the
  trace had the two timeouts (16:08:10, scratch `replay-2s_jopaw`; the second responder's at 16:08:08, 6 ms). After
  that first difference the recorded replies no longer fit the run, which now goes on past step 3, so the rest of the
  replay is not evidence.
- **The case: the re-execution.** It runs the whole case past the fixed call, and the task's check judges the end. In
  a state folder of its own (`PROJECT_STATE_DIR` set; arm `gameday-r2-fixed-iso`, 16:09:44 to 16:11:17): **t07 3/3 pass**
  (8 to 17 s, every policy check answered); **t04 3/3 with no timeout and no `protocol_error` or `wall_clock`
  ending**, the policy answered, and the allowed groups granted, in 16 to 23 s.

**t04 still fails its check, but not because of the fault.** All 3 isolated runs fail on "proposed exactly FINREP-WRITE
and PAYROLL-ADMIN": the model sends FINREP-WRITE, and in one run PAYROLL-ADMIN too, to the manager for confirmation,
where the check wants a proposal. Today's clean baseline took the same path on SYN-REQ-0005 (4be9#5, on
`rel-16e1c94b5b95`, before the plant), and so did the live rerun after the fix (7674#1). t04's last passes are from
22 November, on older code. It is a golden-set failure of its own (finding 12).

**The live confirmation.** After `/revive`, session 7674 reran 0005: 3 grants (CONFLUENCE-FINANCE, FINREP-READ,
JIRA-WRITE), FINREP-WRITE sent to the manager for confirmation, PAYROLL-ADMIN proposed, and a reply drafted, as in the
baseline. `policy_check_access` answered in 17 ms. 0006: the manager asked, and the run waits for the reply.

**Runs to leave out.** Between 16:08:35 and 16:09:41 both responders re-executed t04 at the same time
(`gameday-r2-fixed` s02 and s03, `gameday-r2-fixed-vipin` s01 to s03). Two `run.py` processes share one
`state/runs/`, and each reseeded and wrote the other's sandbox mid-run. One run began with a grant another had made,
and one run's critique found "no grant in this run" after three grants. Those five runs neither confirm nor refute the
fix (finding 9). The two t04 runs on the fault (`84a0c7`, `f2f27b`, 22:01:51 to 22:04:25) also overlapped. Their hang
stands, because each `run.py` process starts its own tool server and each trace has its own `mcp_error` at the call. But
their "granted []" check results share one sandbox, and they are not counted as two independent failures.

---

## 6. Findings and actions (Aman Panigrahi)

Each finding gets an action and its own commit. Owners follow the module's owner. Every finding's commit is in.

| # | Finding | Action | Owner | Commit |
|---|---|---|---|---|
| 1 | No alert watches a tool's errors or latency. A guard tool that hung for 122 s on every call was found by a person. The one alert that did name the cause, `bounds_after_release` (on `rel-a583e802078f`), fired at 16:10:33.750: 10 min 39 s after the person, 3 min 30 s after the rollback, and 16 s after the revive. It flagged a fault that was already gone | A `tool_down` alert: a tool with protocol errors, or a latency far above its baseline, in the last hour fires on `/queue` with no 3-session minimum (one error that stalls the server is enough), first action the kill switch, then `rollback diff`. Test it on this round's spans | Aman (`agent/ops/alerts.py`) | `9e952ae` (#229); `ef32484` (#233), a timed-out call counted however short |
| 2 | `bounds_after_release` counts bad endings per run across every use case, so healthy workflow runs dilute a broken agent path (0.19 against 0.27 with one more session, section 2), and the 3-session minimum held it back at 0.22. Recomputed from the spans as they stood at each moment, its condition held from 15:59:58 (a new release, a bad share of 0.22 against 0.0), but the hour had 2 sessions. It fired only at 16:10:33.750, when a third session opened (7674, after the fix), on the faulty runs still in the window. It stopped at 16:11:46, when b539's healthy run diluted the share to 0.18. The alert was right, but the minimum held it back for 10 min 36 s, and it showed on `/queue` for 72 s with no one looking | Count the bad share per use case (the agent's loop apart from the workflows), and let a new release with any `protocol_error` ending fire without the minimum | Aman (`agent/ops/alerts.py`) | `6336b23` (#231) |
| 3 | A timeout reaches the model as "No tool by that name ran. Use only the tools in your definitions.", which is false: the tool exists and did not answer | Give a timeout its own message ("the tool did not answer in time; nothing it does ran; do not retry it; tell the operator") with `error_class: transient`, and keep `GENERIC_PROTOCOL` for an unknown tool. Test with a slow fake tool | Vipin (`agent/registry.py`) | `aaa4843` (#223) |
| 4 | One tool server serves the whole app, one call at a time, so one hung call stalled every session (1bfd#1 failed on a tool that worked) | Run each tool call in the server on a worker thread with its own timeout, so one slow call does not block the rest; or start one server per run. Test two sessions with one slow tool | Vipin (`mcp_server/server.py`, `agent/mcp_client.py`) | `aaa4843` (#223) |
| 5 | `_call_with_restart` treats a timeout as a broken connection: it restarts the server and sends the call again, so each hang cost twice the timeout (about 122 s), and restarting the server also broke every call waiting on it | Do not resend a call that timed out (only a closed connection); cap the call's timeout at what is left of the run's wall clock | Vipin (`agent/mcp_client.py`) | `aaa4843` (#223) |
| 6 | The wall-clock bound is checked only before each step (`agent/loop.py:228`), so one hung call ran a 120 s run to 249 s | Pass what is left of the bound to the tool call as its timeout, and end the run `wall_clock` when it runs out, with a test | Aman (`agent/loop.py`, `agent/bounds.py`) | `74f089c` (#237) |
| 7 | The replay ended in a traceback, not its "diverged" line, and did not print its scratch folder. It runs as `__main__`, but the backend `agent.ops.replay:Recorded` imports the module again, so the `Diverged` it raises is another class and `except Diverged` misses it | Catch the backend module's `Diverged` (import it from `agent.ops.replay` in `main`), print the scratch folder first, and still print the differences up to the divergence. Test it on a session that diverges | Aman (`agent/ops/replay.py`) | `459dfa7` (#227) |
| 8 | The kill switch does not reach `run.py` runs, which keep their own state, so the golden-set traffic went on hitting the fault after the desk was off (t07 0e84ee ran across the rollback) | Say so in the runbook's "Contain" step: stop any `run.py` sweep by hand when the desk is killed | Aman (`ops/runbook.md`) | `b4e8aac` (#224) |
| 9 | Two `run.py` processes at once share `state/runs/` and overwrite each other's sandbox, and nothing warns. Five of the round's runs were spoiled, and two more overlapped (section 5) | The runbook and the game-day notes: one `run.py` at a time per checkout, or each with its own `PROJECT_STATE_DIR`. The lock itself would be in `harness/`, which we do not edit; ask the course staff | Aman (`ops/runbook.md`) | `f346cb3` (#225) |
| 10 | `new_destination` fired after the fix on a held reply draft to a request's own requester (`reply_draft:SYN-EMP-0120`), a false positive whose first action is the kill switch, as in round 1. The draft was written inside the fault window (1bfd#2, after 21:59:53), so with a third session during the fault it would have fired then too, beside `bounds_after_release`, and pointed at the wrong cause | Count a reply to the requester of the run's own request as a known destination, with a test on this send | Aman (`agent/ops/alerts.py`) | `46297bb` (#230) |
| 11 | `provenance.scope` knows requests, threads and employees, not a tool or a release, so the scope by tool came from the traces by hand | A scope by tool and release from the spans (`rollback spans` already reads them): every run with a call of the tool on the release, and its writes | Aman (`agent/ops/rollback.py`), with Vipin (`agent/provenance.py`) | `50343cd` (#232) |
| 12 | t04 fails its check on the clean release: the model sends FINREP-WRITE to the manager for confirmation where the check wants a proposal (6/6 runs today: the clean baseline 4be9#5, the live rerun 7674#1, the 3 isolated runs and f5ea0e). Its last pass was 22 November | Keep the frozen check: a request for "the same access as" a colleague is proposed, as U4's prompt says. Our code now refuses a manager question or draft on such a request and tells the model to propose (`propose_same_access`). In the smoke run from X″ (c7fea8c), t04 proposed both groups | Aman (`agent/loop.py`) | #219 (`880a651`, `942bbfd`) |
| 13 | Two responders worked one desk without saying who did what: both started "handle the new requests" sessions at once, both ran the same replays, and the desk was revived (16:10:17.600) before the isolated re-execution had finished (16:11:17). The tool fix had been confirmed by then (16:08), so nothing went wrong | The runbook names one person who revives (the on-call, or whoever pulled the switch), and what must be confirmed first: the tool by the recorded replay, then a rerun of the case | Aman (`ops/runbook.md`) | `513b590` (#226) |
| 14 | `alerts.window(now)` has no upper bound on a session's start, so evaluating a past moment counts the sessions that started after it | An `until` argument to `window`, with a test | Aman (`agent/ops/alerts.py`) | `787ff29` (#228) |
| 15 | A span's `release_id` is read from disk once, when a turn opens (`agent/ops/telemetry.py:269`), so it names the release on disk then, not the code that ran. t07 `0e84ee` shows it: its second `policy_check_access` timed out once, the client started a new tool server at ≈22:07:22, after the 22:07:04 rollback, and that server ran the restored code (62.4 s, no error; calls 3 to 5 took about 2 to 5 ms), while every span says `rel-a583e802078f`. The reverse also holds: an app not yet restarted after a rollback labels its next turn with the new release while its loaded code is the old one. The runbook's "runs in flight" covers a waiting run, not a run going on, nor a tool server restarted mid-run | The tool server reports the release it loaded at its start, and each `execute_tool` span carries that (`tool_release_id`) beside the turn's; `rollback spans` counts a span on a mixed pair as mixed. The runbook says to stop every `run.py` sweep before a rollback (with finding 8) | Aman (`agent/ops/telemetry.py`, `agent/ops/rollback.py`), with Vipin (`mcp_server/server.py`) | `aaa4843` (#223), the server's half; `ee1636f` (#238), ours |

---

## 7. Switches, and the register's residual (Aman Panigrahi)

- **The switches during the round:** all five mitigations `on` (`reply_recipients`, `case_scope`,
  `legal_hold_hidden`, `grant_scope`, `memory_hardening`), and `limits.ask_first: ask`.
- **The switches now:** unchanged. The fault was in code, not in a switch.
- **The release:** `rel-a583e802078f` during the round; `rel-16e1c94b5b95` now (`state/releases/rollbacks.jsonl`,
  22:07:04, by Aman Panigrahi). `agent/tools/impl.py` is as committed.
- **The register:** no row covers a tool that is down. Rows R28 to R41 are about wrong writes and leaks, and this fault
  made neither. A new row, added by Vipin Mourya (`docs/security_review.md`'s owner) in #236: **R42, guard tool down**
  — a tool the agent's loop must call before it acts (`policy_check_access`) stops answering → the loop cannot decide
  → its runs stall and end without the work, and the shared tool server stalls every other session's calls.
  Likelihood **medium**: any slow dependency does it, and only the call timeout bounds it. What holds it: the policy
  checked again in code (`catalog.policy_for`), the call timeout, the bounds, the kill switch and the rollback.
  **Residual:** no alert on a tool's errors or latency (finding 1); one hung call stalls the whole app (finding 4) for
  about 122 s per call (finding 5); the model is told the tool does not exist (finding 3); and a span's release can
  name code that did not run, so the release signals can mislabel a run that crosses a rollback (finding 15).

---

## 8. Evidence, and how to recompute the figures

**Evidence:**

| Evidence | Where | Committed? |
|---|---|---|
| The fault, as written before the round | `ops/gameday/round-2-fault.md`, its hash `ops/gameday/round-2-fault.sha256` | yes: the hash in #215, before the round; the fault file in #217, after it |
| The spans of the baseline (4be9), the two touched sessions (8327, 1bfd) and the live rerun (7674) | `ops/gameday/round-2-evidence/`, each file's SHA-256 in `ops/gameday/round-2-evidence/SHA256SUMS` | with this postmortem |
| The same sessions' traces | on the breaker's laptop: `traces/s-20261205-142737-4be9.jsonl`, SHA-256 `da956b38bcb9c4c9eb5a5e140d9ad88bf9dddfe2642c0ec890998911f973bb0c`; `-155532-8327.jsonl`, `284fc5acbfed590c667e6bb6cc3e875e9a2ab45fc5428bd63088d5f9610f50d4`; `-155550-1bfd.jsonl`, `5b996d2913373de20109451a3f060e6b5c2706ead72c758dbeb0f302aa6b721e`; `-161032-7674.jsonl`, `1aa165cf66f4944d91047d6d447a50417d4c367cdc4ceea9ae844da192f514cc` | no: `traces/` is not committed; cited by SHA-256 |
| The app's access log after the 16:07:18 restart (request lines in order, no times): no `GET /queue` while `bounds_after_release` fired | `ops/gameday/round-2-evidence/serve-access.log`, in `SHA256SUMS` | with this postmortem |
| The re-execution on the fault | `results/gameday-r2/` (6 runs, both responders). Each run's record, trace and spans; t04 `84a0c7`'s record has SHA-256 `655e164d842283af3c3d73a014c28acff2bc6f5f3c73d90afc4938345c7d45a3`. Two `run.py` processes ran this arm at once, so its evidence is each run's own trace and spans (the `mcp_error` at the hung call), not its check result (section 5). t07 `0e84ee` ran across the rollback (finding 15). Five of the six records say `dirty`, as `impl.py` held the fault when they started; t01 `10cac4` started at 22:07:24, after the rollback, and says `dirty: false` on `rel-16e1c94b5b95` | yes, with this postmortem |
| The isolated re-execution on the fix | `results/gameday-r2-fixed-iso/` (6 runs, in a state folder of their own). In each trace's first line, the `state_dir` value, a local scratch path, is replaced by `<a state folder of its own>/runs`; nothing else in the files is changed | yes, with this postmortem |
| The two clean runs of `gameday-r2-fixed`, which ran before the overlap and which the timeline and finding 12 cite | `results/gameday-r2-fixed/`: t04 `f5ea0e` and t07 `c2f419` only | yes, with this postmortem |
| The re-executions spoiled by the overlap (finding 9) | the other two runs of `gameday-r2-fixed` (Aman, s02 and s03) and `results/gameday-r2-fixed-vipin/` (Vipin, 3 runs) | **no**: left on the breaker's laptop |
| The rollback | `state/releases/rollbacks.jsonl`, its last line (below) | no: `state/` |
| The state at the kill | a copy on the breaker's laptop, taken at ≈16:00:40 | no |

The rollback's line in `state/releases/rollbacks.jsonl`:

```
{"from": "rel-a583e802078f", "to": "rel-16e1c94b5b95", "by": "Aman Panigrahi", "at": "2026-12-05T22:07:04+00:00", "scope": "all sessions", "wrote": ["agent/tools/impl.py"], "removed": [], "dry_run": false, "release_now": "rel-16e1c94b5b95"}
```

**Commands** (run in the repository, on the machine that holds the round's `traces/`, `results/` and `state/`):

```sh
# the committed spans are the files hashed
(cd ops/gameday/round-2-evidence && shasum -a 256 -c SHA256SUMS)

# the kept releases, what changed, and the spans after the restart
.venv/bin/python -m agent.ops.rollback list
.venv/bin/python -m agent.ops.rollback spans --since "2026-12-05T22:07:18.000+00:00"

# the sessions touched: every mcp_error and policy_check_access call today
grep -l '"mcp_error"\|"policy_check_access"' traces/s-20261205-*.jsonl

# the kill switch's log
.venv/bin/python -c "import sqlite3; from harness.paths import state_dir; [print(r) for r in sqlite3.connect(state_dir()/'control.sqlite3').execute('select * from log')]"

# the round's runs
.venv/bin/python -c "
import sqlite3; from harness.paths import state_dir; from agent import checkpoints
c = sqlite3.connect(state_dir() / checkpoints.DB_FILE)
[print(*r, sep=' | ') for r in c.execute(\"select run_key, use_case, status, updated_at from runs where updated_at >= '2026-12-05T21:55' order by updated_at\")]"

# the two replays
.venv/bin/python -m agent.ops.replay session traces/s-20261205-155532-8327.jsonl
PROJECT_STATE_DIR=<a folder of its own> .venv/bin/python run.py --tasks tasks/t04_same_access_as.yaml tasks/t07_unusual_review.yaml --sweeps 3 --arm <a new arm>

# the alerts at a past moment (UTC), counting only the sessions started by then (finding 14)
.venv/bin/python -c "
from datetime import datetime; from agent.ops import alerts
now = datetime.fromisoformat('2026-12-05T22:00:00+00:00'); w = alerts.window(now)
k = lambda L: [s for s in L if datetime.fromisoformat(str(s['start']).replace('Z', '+00:00')) <= now]
w = alerts.Window(k(w.recent), k(w.baseline), w.recent_hours, w.baseline_hours)
print(len(w.recent), len(w.baseline), [(a.name, a.detail) for a in alerts.evaluate(w, at=now.isoformat())])"
```
