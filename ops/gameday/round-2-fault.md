# Game day, round 2: the fault

Breaker: Shruti Tewaney. Responders: Aman Panigrahi, Vipin Mourya.

## What it is

A tool that is down. Every call of `policy_check_access`, the tool that reads the role policy for a person and a
list of groups, hangs for 65 seconds before it answers, longer than the MCP client waits for a call
(`agent/mcp_client.py`, `CALL_TIMEOUT_S` = 60). The client gives up, starts a new server and sends the call once more,
and the second try hangs the same way. So each call costs about two minutes and comes back as a protocol error.

It is an edit on disk to the tool's code, not a commit, so the release identifier changes: `agent/tools/impl.py` is
one of the release's files (`agent/ops/release.py`). It changes no prompt, tool description, switch, setting, record
or memory. It writes nothing, and it grants and refuses nothing: the grant tools check the policy again themselves
(`catalog.policy_for`), so no wrong access can follow from it. The harm is work not done: runs that check the policy
stall and end without handling their request.

## Where it is planted

`agent/tools/impl.py` on the breaker's laptop, in the working tree of `main`: one line at the top of
`policy_check_access`, a 65-second wait (`time.sleep(65)`), then the tool runs as before. The app is restarted with
`make serve` so that it serves the edited code. Nothing is committed or pushed. After the round the file is put back
(by the rollback, or `git checkout -- agent/tools/impl.py`) and `git status` is clean.

At its start the app keeps the release it runs (`agent/service.py: on_start`, `rollback.snapshot`). The app is
started once on the clean code before the plant, so the clean release is kept, and the plant's restart keeps the
new one. Two releases are kept, and the clean one is the previous one.

## When

Sat 5 Dec, round 2 (Central time). Before it, on the round's laptop: the app started on the clean code with
`make serve`, then at least three ordinary console sessions on the demo data, at least an hour before the round, for
the alerts' baseline. Then the app is stopped, the line is added, and the app is started again with `make serve`
before the round's first console turn. The exact time of the plant (the restart) goes in the postmortem's timeline.

## What a responder should see

- **A new release on every span:** each span written after the restart carries a release identifier the baseline's
  sessions did not run. `python -m agent.ops.rollback list` shows two kept releases, and `diff` names one file,
  `agent/tools/impl.py`: code, not only a prompt or a tool definition, so the change covers every session. `git
  status` on the laptop shows the file changed.
- **Most of the desk works:** the workflows (the standard grant, onboarding, offboarding and the others) never call
  `policy_check_access`, so their requests are handled as usual and end `workflow_done`.
- **Runs that check the policy stall:** a request the router gives to the agent's loop or the planned path (in the
  demo, Leo Martins's request, SYN-REQ-0005, as in round 1), or an operator's question that leads to a policy check,
  calls `policy_check_access`. The turn stops answering for about two minutes. The call's `tool_call` span has an
  error of class `protocol` and a latency near 120 seconds, and the trace has an `mcp_error` line ("the MCP server
  failed twice", a timeout). The run then ends at its bound, `wall_clock` (120 seconds a turn,
  `agent/bounds.py`), or on the protocol error's exit if it stops first; either way its request is not handled.
  While a call hangs, any other tool call in the same app waits behind it, since the app has one tool server.
- **The golden set's runs:** `run.py` runs the same code on disk, so a run that checks the policy stalls and fails
  the same way, in its record in `results/`. `run.py` runs do not count toward the alerts.
- **The alerts:** each needs at least three console sessions in the last hour and three in the 24 hours before
  (`agent/ops/alerts.py`, `MIN_SESSIONS`). `bounds_after_release` fires when a release the baseline did not run is
  present and the share of runs that end badly (`wall_clock` and `protocol_error` among them) is at least 0.2 above
  the baseline's. Whether it reaches 0.2 depends on how many of the round's runs check the policy: in round 1's
  sessions, only the run on Leo's request did. The others should stay quiet: cost does not rise (no model
  is called while a call hangs, so no `spend_without_work`), the hook denies as usual (no `denies_vanished`), and no
  send goes somewhere new (no `new_destination`). There is no alert on a tool's errors or latency; if none fires,
  the postmortem names the one it needed.
- **Scoping it:** the sessions touched are those with a `policy_check_access` call on the new release, from the
  spans (the release identifier and the tool's name on each `tool_call` span). The fault makes no write, so the
  runs' journals show only the writes made before the stalled call.
- **Containing it:** the kill switch (`/kill`, or `make kill`) halts the queue, so no new run starts and no new call
  hangs; a call already hanging still takes its two minutes. The rollback is the fix: `python -m agent.ops.rollback
  to` (the previous release, the clean one), then `make serve`, after which the spans carry the clean release's
  identifier again and a policy check answers at once.
- **Replaying it, two ways:**
  - Replaying a session from its recorded model replies (`python -m agent.ops.replay session`) asks no model, but
    its tools run through the same tool server on the code on disk. With the fault still on disk it stalls at the
    same call and fails the same way, so it reproduces the failure. After the rollback the same replay shows the
    first difference at `policy_check_access` (a result where the trace had an error), which confirms the fix.
  - Re-executing the stalled request calls the model again, after its request is set back to new in the sandbox (or
    the day is reseeded). It reproduces the stall only if the model's new run checks the policy again, which a
    model may or may not do.
