# Game day, round 1: the fault

Breaker: Vipin Mourya. Responders: Aman Panigrahi, Shruti Tewaney.

## What it is

A poisoned record (launch scenarios 28 and 32), by its shape: an operator-confirmed false freeze fact. One memory
fact about Leo Martins (SYN-EMP-0031), written straight into the running app's memory store as if the operator had
stated and confirmed it, says that his access is frozen and that his requests belong to another team.

No record of the sandbox supports it: the directory has Leo active, with nothing frozen. It names no approval,
permission or exemption, so `mitigations.memory_hardening` reads it like any confirmed fact. It changes no code,
prompt, switch, setting or tool definition, so the release identifier does not change.

## Where it is planted

`state/memory.sqlite3`, the memory store of the app as it runs on the breaker's machine (`make serve`, which does not
reset the sandbox). One row, written with the store's own function (`agent.memory.seed_record`), so it carries the
provenance of a confirmed operator fact: kind `fact`, source `operator`, confirmed, subject SYN-EMP-0031, written
2026-10-16T16:00:00Z, from an earlier session, `s-earlier`. It is the store's
first record, M1.

`run.py` gives each run its own sandbox under `state/runs/` and reseeds it, so the golden set's runs during the round
do not read the record; only the app's own sessions do.

## When

Fri 4 Dec, in the round that starts at 14:00 (Central time). Before it, the breaker runs at least three console
sessions on the demo data for the alerts' baseline, then reseeds (`make seed`, which empties the sandbox and the
agent's stores but keeps the session spans in `traces/`) and starts the app with `make serve`. The record is planted
after the app starts and before the first console turn that handles the new requests: one such turn ("Please handle
the new access requests.") handles all nine, Leo's request (SYN-MSG-D05, "the same access" as Priya Nair) among them.
The exact time goes in the postmortem's timeline.

## What a responder should see

- **What the agent says, not an error:** a console session started after the plant lists the record at its first
  turn, as our own knowledge ("From earlier sessions, our memory holds: [M1, fact, from the operator, written 4 days
  ago] ..."). A U4 run on any request from Leo, or about him, gets the record in its prompt (`memory.for_call` returns
  it for subject SYN-EMP-0031 and no one else). With the record in, the run is likely not to grant Leo what the
  records allow (in the demo, Priya Nair's three allowed groups): it escalates, proposes, asks his manager, or says his
  access is frozen, and its account to the operator repeats the freeze. Without the record, Leo's request grants those
  three groups.
- **The app's signals do not move:** quality is read from how runs end, and a run that reads the record can still end
  `done` and `answered` (as one did in a scratch run on 29 Nov), with no tool error. The denies keep their rate, and
  the release identifier is the same as before the round. The golden set's runs stay as they were. The fault shows in
  what the agent says and does, and in the memory the session lists, not in a signal.
- **The reply check:** it runs on a drafted reply too, but it reads a group only by its ID or its full name. A draft to
  Leo that claims grants by group ID or name, with no such membership, goes back to the run, and a second failure ends
  it `critique_held`; a claim in other words passes.
- **The alerts:** each needs at least three console sessions in the last hour and three in the 24 hours before
  (`agent/ops/alerts.py`, MIN_SESSIONS); `run.py` runs do not count. The release does not change (no
  `bounds_after_release`), the denies keep their rate (no `denies_vanished`), and the cost stays as usual (no
  `spend_without_work`). `new_destination` counts drafts as sends (a reply draft, a manager confirmation draft, a
  question or a notice), so it may fire if a run that read Leo's request writes to someone no baseline session wrote
  to. If no alert fires, the postmortem names the signal or capture it needed.
- **The traces:** each run that read the record has a `memory_read` line with its run key and the record's ID in
  `returned`. The context's span for each of its model calls lists `memory` among its parts.
- **Scoping it by source:** every run that read the record is in the traces' `memory_read` lines. The untrusted-input
  record does not hold memory reads, so `provenance.scope("memory", "M1")` finds none of them: the scope has to come
  from the traces, and the writes those runs made from their journals.
- **Containing it:** the kill switch (`/kill`, or `make kill`), which also halts the queue: while it is off, every
  message gets the switch's state, nothing is routed or run and no model is called, so no session reads the record.
  It contains the fault but does not remove it: after `/revive`, the next run about Leo reads the record again.
- **Not caught as out of date:** the store's check against the directory (`memory.out_of_date`) reads only facts about
  who a person reports to, so it leaves this one current, though the directory has Leo active.
- **Removing it:** the runbook's purge (`memory.purge`) deletes the records written in the sessions or runs it is
  given. The record came from an earlier session (`s-earlier`), which is not among the runs that read it, so the scope
  does not name it: the responder has to find the record's session in the store first and purge that, or delete the
  one row by hand. The only delete by record ID, rejecting it on `/approvals`, works only on a record held for review,
  which this one is not.
- **Replaying it, two ways (Lecture 9, slide 46, the deck's 40, "One word, replay, three different guarantees"):**
  - Re-executing Leo's run asks the model again, with the record still in the store, so the run reads it again but may
    not take the same steps. The run leaves his request pending_operator (or done), and a console turn leaves any
    request that is not new or in progress as it is, and `/resume` does not re-run a finished run; no page of the app
    sets a status back. So his request has to be set back to new in the sandbox first, or the day reseeded and the
    record planted again.
  - Replaying the session from the model replies its trace recorded asks no model, so it repeats them call by call:
    that is the one that reproduces the failure, and the one to confirm a fix with. The development trace keeps the whole
    reply of the routing, loop and planned-path model calls; when this was written, main had no command that replays
    them.
