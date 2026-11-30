# The rollback drill

Owner: Aman Panigrahi. Booked for **Monday 30 November 2026**, a weekday, so the person outside the team can confirm it.
Aman runs the rollback; Shruti Tewaney pulls the kill switch.

The fields marked `(on the day)` are filled in during the drill and committed the same day.

`scripts/drill.py` runs these steps at one console: press Enter at each step. It checks each result from the system
(the kept releases, the kill switch's state, the spans), saves the record after each step in `state/drill/`, and fills in
the record below at the end. `--rehearse` runs it on a scripted model with its own state and traces, and changes nothing
here. If port 8000 is taken, it uses the next free port and says which.

## The steps

1. **The release on disk, kept.**
   - Run `.venv/bin/python -m agent.ops.rollback snapshot`, and note its ID as release A.
   - Start the app with `make serve`.
   - Run one console session ("Please handle the new access requests."), so spans with release A exist.
2. **A new release.** Change one line of a prompt (`agent/prompts/operator_review.md`), and restart the app.
   - The app keeps the new release at its start. Note its ID as release B (`rollback list`, newest first).
   - Run one more session. Its spans carry release B.
3. **The kill switch (Shruti).** Run `/kill drill: roll back release B`, and note the time.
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

## The record

| Field | Value |
|---|---|
| Date | (on the day) |
| Release A, release B | (on the day) |
| Kill switch pulled at | (on the day) |
| Rollback started, and finished (release A on disk, app restarted) | (on the day) |
| Time taken, kill to revive | (on the day) |
| Who ran it | Aman Panigrahi (rollback), Shruti Tewaney (kill switch) |
| The check's output | (on the day) |
| Confirmed from our traces by, outside the team | (on the day: name, and what they read) |
