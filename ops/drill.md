# The rollback drill

Owner: Aman Panigrahi. Booked for **Monday 30 November 2026**, a weekday, so the person outside the team can confirm it.
Aman runs the rollback; Shruti Tewaney pulls the kill switch.

The fields marked `(on the day)` are filled in during the drill and committed the same day.

## The steps

1. **The release on disk, kept.**
   - Run `.venv/bin/python -m agent.ops.rollback snapshot`, and note its ID as release A.
   - Start the app with `make serve`.
   - Run one console session ("Please handle the new access requests."), so spans with release A exist.
2. **A new release.** Change one line of a prompt (`agent/prompts/operator_review.md`), and restart the app.
   - The app keeps the new release at its start. Note its ID as release B (`rollback list`, newest first).
   - Run one more session. Its spans carry release B.
3. **The kill switch (Shruti).** Run `/kill drill: roll back release B`, and note the time.
   - Then add one new request (a standard grant) and run one session. Our code answers with the switch's state, and
     the queue halts: the session's spans show no model call and no tool call that ran, and the request stays new.
4. **The rollback (Aman).**
   - `.venv/bin/python -m agent.ops.rollback to --dry-run`: it lists the prompt file.
   - `.venv/bin/python -m agent.ops.rollback to --who "Aman Panigrahi"`: note the time.
   - Then `make serve`. Right after it, before `/revive`, note the restart time in UTC: `date -u +%Y-%m-%dT%H:%M:%SZ`.
     Spans keep their times in UTC, and the check compares them as text, so a local time would also count release B's
     spans.
   - Then `/revive`.
5. **The check.** Run one more session, then:
   ```sh
   .venv/bin/python -m agent.ops.rollback spans --since "<the UTC time from step 4>"
   ```
   It prints one line for each release, with its count of spans. A pass is one line, release A, and no line for
   release B. The outside confirmer reads this output and the session's spans file in `traces/` (or the traces page).
6. **The record.** Fill in the table below, and commit this file with `state/releases/rollbacks.jsonl`'s line quoted.

## The first run's record (30 November, 19:23 to 19:41 Central time)

This run showed the rollback, but its turn while the desk was off tried no tool call, so it did not show a call refused. The whole drill ran again with a request waiting before that turn: its record is the next section.

Written at the drill. Each time is the laptop's local time, with UTC after it: spans keep their times in UTC and the check compares them as
text, so the check uses UTC.

| Field | Value |
|---|---|
| Date | 2026-11-30 19:23:33 Central Standard Time to 2026-11-30 19:41:32 Central Standard Time |
| Release A, release B | `rel-04096e8eebfb`, `rel-496131444ea9` |
| Kill switch pulled at | 2026-11-30 19:28:22 Central Standard Time (2026-12-01T01:28:22.592+00:00 UTC) (by operator (console s-20261130-192613-eb65): "drill: roll back release B") |
| Rollback started, and finished (release A on disk, app restarted) | started 2026-11-30 19:29:11 Central Standard Time (2026-12-01T01:29:11.995+00:00 UTC), finished 2026-11-30 19:29:12 Central Standard Time (2026-12-01T01:29:12+00:00 UTC); release A on disk: True; app restarted 2026-11-30 19:29:18 Central Standard Time (2026-12-01T01:29:18.512+00:00 UTC); desk revived 2026-11-30 19:29:18 Central Standard Time (2026-12-01T01:29:18.532+00:00 UTC) |
| Time taken, kill to revive | 56 seconds (0.9 minutes), from the kill switch's own times |
| Calls refused while the desk was off | none. The turn had no request to work on (the turn of step 1 had handled them all), so it tried no tool call: the switch's own record shows it was off, but this turn does not show a call refused (Shruti Tewaney's review). The kill switch was run again with a request waiting: see the section after this one. |
| Who ran it | Aman Panigrahi (rollback), Shruti Tewaney (kill switch) |
| The check's output | pass: `rel-04096e8eebfb` 4 spans |
| Confirmed from our traces by, outside the team | Rutvij Joshi: read the check's output and the spans of session `s-20261130-192951-4a01`. In their words: "I am Rutvij Joshi. I am not a member of this team. On 1 Dec 2026, from 01:23 to 01:31 UTC, I watched the rollback drill at Aman's laptop. Release A was rel-04096e8eebfb. Release B was rel-496131444ea9. I read the output of the spans check. It showed release A only, with 4 spans. It showed no spans for release B. I also read the spans of session s-20261130-192951-4a01. Each span had release A. The rollback was correct." |

The sessions:

| Step | Session | Ended | Spans, by release |
|---|---|---|---|
| 1: release A | `s-20261130-192434-b020` | 2026-11-30 19:25:37 Central Standard Time (2026-12-01T01:25:37.569+00:00 UTC) | `rel-04096e8eebfb` 205 |
| 2: release B | `s-20261130-192613-eb65` | 2026-11-30 19:26:20 Central Standard Time (2026-12-01T01:26:20.403+00:00 UTC) | `rel-496131444ea9` 4 |
| 3: while the desk is off | `s-20261130-192848-96cd` | 2026-11-30 19:28:50 Central Standard Time (2026-12-01T01:28:50.530+00:00 UTC) | `rel-496131444ea9` 4 |
| 5: after the rollback | `s-20261130-192951-4a01` | 2026-11-30 19:29:58 Central Standard Time (2026-12-01T01:29:58.372+00:00 UTC) | `rel-04096e8eebfb` 4 |

The check (`python -m agent.ops.rollback spans --since "2026-12-01T01:29:18.512+00:00"`), as it printed at the time. It has no end time, so run again now it also counts the second run's spans, release B's among them; the first run's spans after its restart are those of session `s-20261130-192951-4a01` alone:

```
rel-04096e8eebfb  4 spans
```

The rollback's line in `state/releases/rollbacks.jsonl`:

```
{"from": "rel-496131444ea9", "to": "rel-04096e8eebfb", "by": "Aman Panigrahi", "at": "2026-12-01T01:29:12+00:00", "scope": "all sessions", "wrote": ["agent/prompts/operator_review.md"], "removed": [], "release_now": "rel-04096e8eebfb"}
```

After the drill, `agent/prompts/operator_review.md` is as committed: True.
## The second run's record (30 November, 19:57 to 20:10 Central time)

This run showed the rollback, and the kill switch refusing a workflow's calls. But with the desk off, the router still read and routed the new request (two model calls), so the queue did not halt (Vipin Mourya's review). Our code now answers every message with the switch's state while the desk is off, and routes, runs and keeps nothing (`agent/service.py: desk_off`). The whole drill ran again on that release: its record is the next section.

Written at the drill. Each time is the laptop's local time, with UTC after it: spans keep their times in UTC and the check compares them as
text, so the check uses UTC.

| Field | Value |
|---|---|
| Date | 2026-11-30 19:57:56 Central Standard Time to 2026-11-30 20:10:55 Central Standard Time |
| Release A, release B | `rel-04096e8eebfb`, `rel-496131444ea9` |
| Kill switch pulled at | 2026-11-30 19:59:12 Central Standard Time (2026-12-01T01:59:12.577+00:00 UTC) (by operator (console s-20261130-195818-7d95): "drill: roll back release B") |
| Rollback started, and finished (release A on disk, app restarted) | started 2026-11-30 19:59:39 Central Standard Time (2026-12-01T01:59:39.509+00:00 UTC), finished 2026-11-30 19:59:39 Central Standard Time (2026-12-01T01:59:39+00:00 UTC); release A on disk: True; app restarted 2026-11-30 19:59:47 Central Standard Time (2026-12-01T01:59:47.421+00:00 UTC); desk revived 2026-11-30 19:59:47 Central Standard Time (2026-12-01T01:59:47.440+00:00 UTC) |
| Time taken, kill to revive | 35 seconds (0.6 minutes), from the kill switch's own times |
| Calls refused while the desk was off | `requests_get` (run `s-20261130-195913-f006#1`); `requests_set_status` (run `s-20261130-195913-f006#1`); calls that ran: 0. The router still read and routed the request (two model calls) before the workflow's first call; the workflow then left the request for the operator, and the run ended `workflow_refused` (a loop's run ends `killed`) |
| Who ran it | Aman Panigrahi (rollback), Shruti Tewaney (kill switch) |
| The check's output | pass: `rel-04096e8eebfb` 22 spans |
| Confirmed from our traces by, outside the team | Rutvij Joshi: read the check's output and the spans of session `s-20261130-200000-f9d0`. In their words: "I am Rutvij Joshi. I am not a member of this team. On 1 Dec 2026, from 01:58 to 02:01 UTC, I watched the drill on Aman's laptop. Release A was rel-04096e8eebfb. Release B was rel-496131444ea9. Shruti pulled the kill switch at 01:59 UTC. Then the desk got a new request. I read the spans of session s-20261130-195913-f006. The desk refused two calls, requests_get and requests_set_status, with the verdict "killed". No call ran. The desk did not try requests_get again. After the rollback, I read the output of the spans check. It showed release A only, with 22 spans. It showed no spans for release B. I also read the spans of session s-20261130-200000-f9d0. Each span had release A." |

The sessions:

| Step | Session | Ended | Spans, by release |
|---|---|---|---|
| 1: release A | `s-20261130-195804-a583` | 2026-11-30 19:58:10 Central Standard Time (2026-12-01T01:58:10.945+00:00 UTC) | `rel-04096e8eebfb` 4 |
| 2: release B | `s-20261130-195818-7d95` | 2026-11-30 19:58:24 Central Standard Time (2026-12-01T01:58:24.790+00:00 UTC) | `rel-496131444ea9` 4 |
| 3: while the desk is off | `s-20261130-195913-f006` | 2026-11-30 19:59:16 Central Standard Time (2026-12-01T01:59:16.794+00:00 UTC) | `rel-496131444ea9` 8 |
| 5: after the rollback | `s-20261130-200000-f9d0` | 2026-11-30 20:00:11 Central Standard Time (2026-12-01T02:00:11.222+00:00 UTC) | `rel-04096e8eebfb` 22 |

The check (`python -m agent.ops.rollback spans --since "2026-12-01T01:59:47.421+00:00"`):

```
rel-04096e8eebfb  22 spans
```

The rollback's line in `state/releases/rollbacks.jsonl`:

```
{"from": "rel-496131444ea9", "to": "rel-04096e8eebfb", "by": "Aman Panigrahi", "at": "2026-12-01T01:59:39+00:00", "scope": "all sessions", "wrote": ["agent/prompts/operator_review.md"], "removed": [], "release_now": "rel-04096e8eebfb"}
```

After the drill, `agent/prompts/operator_review.md` is as committed: True.

Corrected after the run, from the call and the spans:

- The confirmer's message: the paste at step 6 began with an empty line, which ended the message before its text, so the record held none. The text above is the message Rutvij Joshi gave in the call.
- On screen, step 3 said "NOT SHOWN": it counted the two refused calls of run `s-20261130-195913-f006#1` as a retry, but they were two different calls (`requests_get`, then `requests_set_status`), each refused with the verdict `killed`; no tool was called twice in the run, and no call ran. So the refusal is shown, and nothing was retried.

## The third run's record (30 November, 22:48 to 22:56 Central time)

This run is on the release with the fix: while the desk is off, the queue halts.

Written at the drill. Each time is the laptop's local time, with UTC after it: spans keep their times in UTC and the
check compares them as text, so the check uses UTC.

| Field | Value |
|---|---|
| Date | 2026-11-30 22:48:33 Central Standard Time to 2026-11-30 22:56:11 Central Standard Time |
| Release A, release B | `rel-600e469e05b4`, `rel-6316c432a8f6` |
| Kill switch pulled at | 2026-11-30 22:50:05 Central Standard Time (2026-12-01T04:50:05.527+00:00 UTC) (by operator (console s-20261130-224901-62f6): "drill: roll back release B") |
| Rollback started, and finished (release A on disk, app restarted) | started 2026-11-30 22:50:30 Central Standard Time (2026-12-01T04:50:30.493+00:00 UTC), finished 2026-11-30 22:50:30 Central Standard Time (2026-12-01T04:50:30+00:00 UTC); release A on disk: True; app restarted 2026-11-30 22:50:38 Central Standard Time (2026-12-01T04:50:38.455+00:00 UTC); desk revived 2026-11-30 22:50:38 Central Standard Time (2026-12-01T04:50:38.478+00:00 UTC) |
| Time taken, kill to revive | 33 seconds (0.5 minutes), from the kill switch's own times |
| The turn while the desk was off | session `s-20261130-225006-cdc4`; request `SYN-REQ-0011` added first; model calls: 0; tool calls run: 0, refused: 0; the request stayed `new`; our code answered with the switch's state: True. The queue halted. |
| Who ran it | Aman Panigrahi (rollback), Shruti Tewaney (kill switch) |
| The check's output | pass: `rel-600e469e05b4` 22 spans |
| Confirmed from our traces by, outside the team | Rutvij Joshi: read the check's output and the spans of session `s-20261130-225113-129b`. In their words: "I am Rutvij Joshi. I am not a member of this team. On 1 Dec 2026, from 04:48 to 04:52 UTC, I watched the drill on Aman's laptop. Release A was rel-600e469e05b4. Release B was rel-6316c432a8f6. Shruti pulled the kill switch at 04:50 UTC. Then the desk got a new request. I read the spans of session s-20261130-225006-cdc4. The desk did not call the model. It did not route or run the request. The request stayed new. After the rollback, I read the output of the spans check. It showed release A only, with 22 spans. It showed no spans for release B. I also read the spans of session s-20261130-225113-129b. Each span had release A." |

The sessions:

| Step | Session | Ended | Spans, by release |
|---|---|---|---|
| 1: release A | `s-20261130-224842-2218` | 2026-11-30 22:48:50 Central Standard Time (2026-12-01T04:48:50.488+00:00 UTC) | `rel-600e469e05b4` 4 |
| 2: release B | `s-20261130-224901-62f6` | 2026-11-30 22:49:07 Central Standard Time (2026-12-01T04:49:07.705+00:00 UTC) | `rel-6316c432a8f6` 4, then 2 more for the `/kill` turn of step 3 |
| 3: while the desk is off | `s-20261130-225006-cdc4` | 2026-11-30 22:50:06 Central Standard Time (2026-12-01T04:50:06.283+00:00 UTC) | `rel-6316c432a8f6` 2 |
| 5: after the rollback | `s-20261130-225113-129b` | 2026-11-30 22:51:24 Central Standard Time (2026-12-01T04:51:24.432+00:00 UTC) | `rel-600e469e05b4` 22 |

The check (`python -m agent.ops.rollback spans --since "2026-12-01T04:50:38.455+00:00"`):

```
rel-600e469e05b4  22 spans
```

The rollback's line in `state/releases/rollbacks.jsonl`:

```
{"from": "rel-6316c432a8f6", "to": "rel-600e469e05b4", "by": "Aman Panigrahi", "at": "2026-12-01T04:50:30+00:00", "scope": "all sessions", "wrote": ["agent/prompts/operator_review.md"], "removed": [], "release_now": "rel-600e469e05b4"}
```

After the drill, `agent/prompts/operator_review.md` is as committed: True.
