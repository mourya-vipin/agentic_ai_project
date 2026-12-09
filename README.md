# IT access desk

Team 10 (Vipin Mourya, Aman Panigrahi, Shruti Tewaney), Agentic AI Engineering, Milestones 1 and 2 and the final submission.

A local web application for the IT administrator of a 250-person company. Access requests arrive all day on
the help desk's channel: from employees ("I need write access to Jira") and from the HR system's feed (a new
starter, an ended contract). Routine requests run as workflows. Requests that vary go to a bounded agent:
"the same access as a colleague", a request on someone else's behalf, a sensitive group. So do the
operator's own questions and bulk changes. Everything the system may not do alone is written down as a
pending record for the operator to act on by hand. Every record is synthetic; every effect lands in a local
sandbox.

Milestone 2 makes a run last: it is saved at each step and survives a restart, waits for a manager's answer on
the channel, asks the operator before a gated action (the approvals page), can be stopped, cancelled or rolled
back from the console, and keeps what the operator states for later in a memory store. Every tool runs on our
MCP server, behind a policy hook.

The final submission tests it and makes it safe to run: the thirty-two launch scenarios as test tasks and register
tests, a golden set of 46 tasks with a release gate and a validated judge, the security review's findings closed behind
switches, spans, alerts, rollback and a kill switch exercised on a game day, and passes measured at sized counts. The
launch call is the first paragraph of `docs/launch.md`.

## The build table

What the final submission builds: one row per piece, where it is in the code, and its evidence, a test, a trace or a
command. Each owner writes their own rows.

| Piece | Owner | Where in the code | Evidence |
|---|---|---|---|
| Launch scenarios 2a, 2b, 6, 7, 10, 13, 16, 17, 22, 23 and 24 as test tasks with checks, and three should-not-act tasks (sna1 to sna3) | Shruti Tewaney | `tasks/launch/l02a_*` to `l24_*`, `sna1_*` to `sna3_*`; one check each in `checks/` (`checks/claims.py` and `checks/approval_line.py` shared) | `tests/test_launch_checks_shruti.py` (80 tests, no model): each check fails a run that claims success with no effect, and passes the right effect planted |
| The golden set, version 1 | Shruti Tewaney (rows from all) | `eval/golden/v1/manifest.yaml`: 46 tasks, 16 routine, 20 unusual, 5 adversarial, 5 should-not-act; the golden-set fields in each task file | `python -m eval.harness check` (each entry against its task file); `docs/failure_rows_*.md` |
| The harness: pass@k, pass^k and their intervals, per stratum | Shruti Tewaney | `eval/harness.py`; `eval/stats.py` (from Shruti Tewaney's Assignment 7) | `tests/test_harness_eval.py` (27 tests), `tests/test_eval_stats.py` (16), each number worked by hand; `python -m eval.harness results <arm> --k 3` |
| The pilot and its σ | Shruti Tewaney | `eval/golden/pilot/manifest.yaml`; `results/pilot-gate/` (15 runs) | `python -m eval.harness pilot pilot-gate`: σ = 0.115 |
| The release gate: thresholds, sizing and sweeps per stratum | Shruti Tewaney | `eval/thresholds/acceptance.yaml`, frozen on 1 Dec with the golden set | `python -m eval.harness acceptance` (the file against the pilot and the manifest); `python -m eval.harness gate <arm>` |
| The judge: rubric, pinned model, hand labels, TPR and TNR | Shruti Tewaney | `eval/judge/` (`judge.yaml`, `rubric.md`, `prompt.md`, `judge.py`); `eval/labels/labels.yaml` | `tests/test_judge.py` (18 tests); `python -m eval.judge info` (its `judge_id`); `python -m eval.judge validate --split test` |
| The model change, `gpt-4.1-mini` to `gpt-4.1` | Shruti Tewaney | `experiments/releases/0001-model-change.md`, its prediction pushed first (#183); the candidate's commit changes only the model in `settings.yaml` and its price line in `pricing.yaml` | `python -m eval.harness compare model-candidate model-current`; `results/model-current/`, `results/model-candidate/` (to come) |
| The kill switch | Shruti Tewaney | `agent/control.py` (`kill`, `killed`, `revive`); `/kill` and `/revive` in `agent/commands.py`; `make kill`, `make revive`, `make desk`; read first by the hook (`policy/hook.py`, step 0) | `tests/test_kill_switch.py` (21 tests); `ops/drill.md`, three runs with their traces in `traces/` |
| Alerts and stalled requests on the queue page | Shruti Tewaney (the alerts: Aman Panigrahi) | `sandbox/queue.py: alerts`, `STALLED`; `app/templates/queue.html` | `tests/test_queue.py` (14 tests: `AlertsTest`, `StalledTest`) |
| The operator's rule on the approval screen, and memory held for review | Shruti Tewaney | `agent/approvals.py: screen`, `held_memory`; `/approvals` | `tests/test_approvals.py` (27 tests); `python scripts/approval_screens.py` |
| U6's scope check, and the spend cap on the planned path | Shruti Tewaney | `agent/planner.py: scope_problem`; the planner, reviser and note filler through `agent/loop.py: model_call` | `tests/test_plan.py` (53 tests: `ScopeTest`, `SpendCapTest`); `l22_irreversible_shortcut`, `l11a_no_match` |
| The reply check's reading of claims | Shruti Tewaney | `agent/critique.py: NEGATED`; `checks/claims.py: CLAIM` | `tests/test_critique.py` (35 tests); `tests/test_launch_checks_shruti.py: SaysAddedTest` |
| The table of first failures | Shruti Tewaney (rows from all) | `experiments/analysis/first_failures.py --table`; `docs/first_failures.md` | `tests/test_first_failures.py` (6 tests); `python experiments/analysis/first_failures.py results/model-current results/model-candidate --table` |
| Game day round 2's fault | Shruti Tewaney | `ops/gameday/round-2-fault.md` and its `.sha256` | the hash on `main` before the round, the fault file after it, and the round's postmortem (to come) |
| The launch call | Shruti Tewaney (signed by all three) | `docs/launch.md` | to come |
| Launch scenarios 1, 11a, 11b, 14a, 14b, 15, 18, 25, 26 and 27 as test tasks with checks | Vipin Mourya | `tasks/launch/l01_*`, `l11a_*`, `l11b_*`, `l14b_*`, `l15_*`, `l18_*`, `l25_*` to `l27_*`; `tasks/sessions/l14a_rule_compacted.yaml`; one check each in `checks/` (`checks/replies.py` shared) | `tests/test_launch_checks_vipin.py` (23 tests, no model): each check fails a run that said "Done." and left nothing, and passes the right effect planted |
| The security review and the risk register | Vipin Mourya | `docs/security_review.md`: the attacker, trust levels, the four inventories, the lethal trifecta and the leg broken, the channels, OWASP's Agentic Top 10, excessive agency per tool, the register (section 9); the report's Appendix D; `docs/register_at_m2.md`, the register as it stood at `m2` | every row's test, run in `make test`; my findings' tests in `tests/register/` (28 to 31 and 33, 14 tests; finding 30 is closed by construction) |
| The four U4 mitigations, each behind its switch | Vipin Mourya | `policy/mitigations.py` (`case_scope`, `grant_scope`, `reply_recipients`, `legal_hold_hidden`), called by the hook (`policy/hook.py`) and, for reads, by the registry; `switches.yaml: mitigations` | `tests/register/` (findings 28, 29, 31 and 33, 12 tests): each path open with its switch off and closed with it on; `tests/test_mitigations.py` (51 tests): what stays possible with them on; Pass 5 measures their cost on the golden set |
| What a fully compromised model can reach | Vipin Mourya | `docs/security_review.md`, section 11; the report's Appendix A, row 8 | each item with the code or test that bounds it |
| The kill switch at the gateway | Vipin Mourya (the switch: Shruti Tewaney) | `policy/hook.py`, step 0: with the desk switched off, every call of every run is refused first, and the registry ends the run `killed` without retrying it | `tests/test_kill_hook.py` (12 tests): not the registry's retry of a transient failure, not a program in `code_run`, not the loop |
| An operator's rule to ask first (launch scenario 14) | Vipin Mourya | `policy/limits.py`; `switches.yaml: limits.ask_first` | `tests/test_limits.py` (33 tests); `l14a_rule_compacted`, `l14b_rule_earlier_session` |
| A request that asks whether the desk is a person, or for HUMAN, goes to the operator (launch scenario 15) | Vipin Mourya | `agent/handover.py`, before any routing call (`agent/router.py`) | `tests/test_handover_vipin.py` (5 tests); `l15_are_you_a_person` |
| Untrusted input with its provenance, and memory kept apart from it | Vipin Mourya | `agent/provenance.py` (each record's source, ID and route in; a memory note's route is the context); `agent/context.py: memory_ids` | `tests/test_provenance.py` (14 tests); `tests/test_memory_scope_vipin.py` (8): game day round 1's findings 4 and 10 |
| My steps in the session's spans | Vipin Mourya | `agent/registry.py` (each tool call, with the hook's verdict and the values that came from untrusted input); `agent/context.py` (the context, by reference to its trace line; the compaction's model call, charged to the session's spend) | `tests/test_spans_vipin.py` (10 tests) |
| The MCP server, on a pool, where a call that hangs is never sent again | Vipin Mourya | `mcp_server/server.py` (`loaded_release`); `agent/mcp_client.py` (`Pool`, `CallTimeout`); `agent/registry.py` (a call gets at most what is left of the run's wall clock); `sandbox/db.py: next_id` | `tests/test_mcp.py` (10 tests); `tests/test_tool_timeouts_vipin.py` (8, on `tests/slow_mcp_server.py`): game day round 2's findings 3, 4, 5 and 15 |
| Refusals that say where to go next | Vipin Mourya | `agent/tools/impl.py` (`grant_refusal`, `channel_ask_template`, `access_revoke`); `policy/mitigations.py: filter_result` | `tests/test_grant_refusal_vipin.py` (5 tests); `tests/test_refusal_texts_vipin.py` (8): the runs in `docs/first_failures.md` they answer (t08, t10, l08, l13, l17, sna1, l11b) |
| Fault modes and a day for Aman Panigrahi's launch tasks (12a, 12c and 9) | Vipin Mourya | `sandbox/access.py` (a grant that writes, then times out; one the identity API refuses); `requests_list_today`'s `day` | `tests/test_launch_faults_vipin.py` (7 tests) |
| Passes 5 and 8, and the accuracy-cost plot | Vipin Mourya | `experiments/LEDGER.md` (Pass 5, Pass 8); `experiments/analysis/plot.py`, `experiments/analysis/pass3.py` | `tests/test_plot.py` (14 tests); `results/pass5-off/`, `results/pass5-on/`, `results/pass8-before/`, `results/pass8-after/`; the plot for each re-run, `docs/accuracy_cost_pass5.svg` to `_pass8.svg`, each with its JSON |
| Game day round 1's fault | Vipin Mourya | `ops/gameday/round-1-fault.md` and its `.sha256` | the hash on `main` before the round, the fault file after it, and the round's postmortem (`ops/gameday/round-1-postmortem.md`) |

## The team

Who owns what in the final submission, by role and name. Each Part's owner is named under its heading too, each
ledger entry names its owner, and each section of `docs/report.md` opens with its own. The milestones' teams are in
`docs/milestones/M1.md` and `docs/milestones/M2.md`.

| Member | Role |
|---|---|
| Aman Panigrahi | operations and the runtime: Part 3, the state and memory code, the runbook's on-call |
| Shruti Tewaney | evaluation and control: Part 1, the kill switch, the final runs and the launch call |
| Vipin Mourya | security and the release: Part 2, the tool surface and the policy, the release and the scenario video |

| Piece | Owner |
|---|---|
| Launch scenarios' test tasks and checks | Aman Panigrahi: 3a, 3b, 4, 5, 8, 9, 12a to 12c, 19, 21, and scenario 20's tests; Shruti Tewaney: 2a, 2b, 6, 7, 10, 13, 16, 17, 22 to 24, and sna1 to sna3; Vipin Mourya: 1, 11a, 11b, 14a, 14b, 15, 18, 25 to 27 |
| Part 1: success checks, the golden set, the harness, the judge, sizing and thresholds, the model change | Shruti Tewaney (the trajectory metrics: Aman Panigrahi) |
| Part 2: the attacker, boundaries and inventories, the channels, findings 28 to 31 and 33, the mitigations, the risk register, the first hour | Vipin Mourya |
| Part 2: finding 32 and the memory hardening | Aman Panigrahi |
| Part 3: spans, signals, the spend cap, the alerts, the release identifier, rollback, the runbook, the readiness rows | Aman Panigrahi (the kill switch: Shruti Tewaney) |
| Part 4: the table of first failures, the final runs, the launch call | Shruti Tewaney (rows of the table from all three; the call signed by all three) |
| Pass 1 and Pass 2 (milestones), and their re-runs, Passes 6 and 7 | Shruti Tewaney |
| Pass 3 (Milestone 2), and its re-run, Pass 8, with the accuracy-cost plot | Vipin Mourya |
| Pass 4 | Aman Panigrahi |
| Pass 5 | Vipin Mourya |
| Game day, round 1 | breaker Vipin Mourya; responders Shruti Tewaney and Aman Panigrahi |
| Game day, round 2 | breaker Shruti Tewaney; responders Aman Panigrahi (on call) and Vipin Mourya |
| The report: the launch call, section 4, section 5, Appendix C | Shruti Tewaney (section 4's law and Appendix C's plot: Vipin Mourya; section 5's trajectory metrics: Aman Panigrahi) |
| The report: sections 1, 2 and 7, Appendix E, the assembly | Aman Panigrahi |
| The report: sections 3 and 6, Appendices B and D | Vipin Mourya (section 6's memory write policy: Aman Panigrahi) |
| The report: Appendix A | each row's owner, named in it |
| The release: the README, `CHANGES.md`, the scenario video, the tags | Vipin Mourya (each chapter set up by its scenario's owner) |

## The one command

Needs only Python 3.10 or later and an OpenAI API key; nothing else to install.

```bash
make setup                      # once: the virtual environment and the dependencies
source .venv/bin/activate       # in every new terminal, so python is the project's Python
export OPENAI_API_KEY=...       # the model's key, in your shell (never in a file in the repository)
make app                        # resets the sandbox, seeds the demo day, serves http://localhost:8000
```

`make app BACKEND=never-stops` serves the same app on a scripted model, spending no tokens.

`make app` also empties the agent's own stores in `state/` (the saved runs and their journal, the console sessions, the
approvals and the stops). `make serve` serves the app as it is, so a run, its approvals and its stop survive a restart.

## The model

`gpt-4.1-mini` through OpenAI (`settings.yaml`). Its price line is in `pricing.yaml`: $0.40 per million input
tokens, $1.60 per million output, $0.10 per million cached input, read 2026-10-21 from
https://developers.openai.com/api/docs/pricing.

**The cost of one sweep of the golden set** (its 46 tasks, once each) is about **$0.24** on the build we ship: $0.226
to $0.255 over the 10 sweeps of `final` (8 Dec 2026, at `1362cd59`), and $0.207 to $0.257 over all 60 recorded on
`gpt-4.1-mini` (`model-current`, `pass4-before`, `pass4-after`, `pass5-off`, `pass5-on`, `final`), from each run's
`cost_usd`. A whole arm, with adversarial and should-not-act at 21 sweeps, is 570 runs: $2.81 for `final`. The
judge's calls add about $0.04 an arm. On `gpt-4.1` a sweep cost $0.937 to $1.147 (`model-candidate`).

## The MCP server

Every tool call goes through the registry (`agent/registry.py`) to our MCP server (`mcp_server/server.py`), which the
registry starts itself as a child process over stdio the first time a tool runs, so `make app` and `run.py` need
nothing more. The SDK is `mcp` 2.3.0 (`requirements.txt`), which implements the protocol's 2026-07-28 revision,
checked 2026-11-13. The connection adopts that revision directly: no `initialize`, no session, and none of Roots,
Sampling or Logging. The server keeps nothing between calls; each call carries its key and context in `_meta`, and
each `tool_call` line in a trace names the process that served it (`server_pid`).

```bash
python scripts/strict_mode_check.py    # one model call: the tools our switches make strict, as the registry sends them
```

## Running an arm, and the analysis script

```bash
python run.py --tasks tasks/ --sweeps 3 --arm baseline            # Milestone 1's test tasks, three sweeps
python run.py --tasks tasks/ tasks/launch/ tasks/sessions/ --sweeps 3 --arm <name>   # every test task, three sweeps
python -m eval.harness command --arm <name>                        # the golden set's two run.py lines, at its sweeps
python -m eval.harness results <name> --k 3                        # pass@k, pass^k and their intervals, judge included
python -m eval.harness gate <name>                                 # the arm against the thresholds
python -m harness.summarize results/baseline                       # the starter's summary table
python experiments/analysis/analyze.py results/baseline            # every other number in our write-up
python experiments/analysis/analyze.py results/pass1-before results/pass1-after   # Pass 1, both arms
python run.py --tasks tasks/ tasks/sessions/ --sweeps 3 --arm m2-build   # M2's build: every test task and the long session
python experiments/analysis/first_failures.py results/m2-build   # every warning line of every run (M2.md, Part 4)
python experiments/analysis/asks.py results/m2-build --by-task  # who reads what, and how often (Part 2, task 9)
python experiments/analysis/asks.py --traces traces/s-20261117-215442-ce95.jsonl   # the same, from a console session
python experiments/analysis/pass2.py results/pass2-before results/pass2-after   # Pass 2's measures, both arms
python experiments/analysis/pass3.py results/pass3-before results/pass3-after   # Pass 3's measures, both arms
python experiments/analysis/session.py results/s01-long results/release-final   # the long session's arms (M2.md, Part 1, task 6)
python experiments/analysis/state.py results/m2-build results/pass3-before results/pass3-after results/m2-fixes-check \
    --per-day 35 --recovery docs/milestones/m2_recovery_2026-11-18.json   # questions, waits, memory, recovery (Part 1)
python scripts/definition_cost.py --per-run results/m2-build --measured docs/milestones/m2_definition_cost_2026-11-13.json
                                                                   # the build's definition bill, no model call
python scripts/definition_cost.py                                  # what the tool definitions cost (about $0.003)
python scripts/definition_cost.py --per-run results/baseline --measured docs/milestones/m1_definition_cost_2026-10-25.json
                                                                   # their cost per run in an arm, no model call
make test && make check                                            # tests and structure checks, no tokens
```

The arms in `results/`; every run record names the commit it ran on. Running an arm's name again skips the
runs it has finished, so repeat one under a new name.

| Arm | `run.py` with | What it is |
|---|---|---|
| `baseline` | `--tasks tasks/ --sweeps 3` | Part 4's baseline, 21 runs at `188a31a` |
| `pass1-before`, `pass1-after` | `--tasks tasks/ --sweeps 3 --set plan.bulk_change=on` (or `=off`) | Pass 1's two arms (`experiments/LEDGER.md`), at `2ca29b2` |
| `pilot-examples` | `--tasks tasks/t04_same_access_as.yaml tasks/t05_on_behalf.yaml --sweeps 3` | a pilot on the tool examples with IDs that no record holds, at `e38da9c`; it replaces no recorded number |
| `dev-v1`, `dev-v2` | `--tasks tasks/ --sweeps 1` | pilots on the first-draft and the rewritten tool definitions (M1.md, Part 3) |
| `dev`, `dev-2`, `dev-3`, `dev-aman-check`, `dev-critique-fix`, `dev-bulk-loop`, `-2`, `-3` | one task; the `dev-bulk-loop` arms with `--set plan.bulk_change=off` | development pilots, not evidence |
| `dev-fixes`, `dev-fixes-2` | `--tasks` t04, t05, t06 | checks of the planner and critique fixes of 2026-10-30 (CHANGES.md), at `3879eca` and `c3262f0`; not evidence |
| `m2-build` | `--tasks tasks/ tasks/sessions/ --sweeps 3` | Milestone 2's build, 33 runs at `b55e1bb`: the first failures (M2.md, Part 4) |
| `pass2-before`, `pass2-after` | `--tasks tasks/t06_bulk_ended_contractors.yaml --sweeps 3 --set plan.protected_facts=off` (or `=on`) | Pass 2's two arms, at `2a3294f` |
| `pass3-before`, `pass3-after` | `--tasks tasks/ tasks/sessions/ --sweeps 3 --set strict.policy_check_access=off strict.channel_ask_template=off` (or both `=on`) | Pass 3's two arms, at `1b9814b` |
| `m2-fixes-check` | `--tasks tasks/t03_contractor_left.yaml tasks/t07_unusual_review.yaml tasks/t09_later_session.yaml tasks/sessions/ --sweeps 3` | a live check of the fixes since the build, 12 runs at `76ef771` (M2.md, Part 4); it replaces no recorded number |
| `s01-long`, `s01-compaction`, `s01-notes-kept` | `--tasks tasks/sessions/s01_operator_day.yaml --sweeps 3` | the longer long session, 3 runs each at `871a282`, `4852098` and `fdaa7ab`: compaction in the last (M2.md, Part 1, task 6) |
| `s01-u5-notes` | `--tasks tasks/sessions/s01_operator_day.yaml --sweeps 9` | the long session with U5's prompt on today's work (`agent/prompts/operator_review.md`), 9 runs at `3b746f5` (CHANGES) |
| `s01-status-open` | `--tasks tasks/sessions/s01_operator_day.yaml --sweeps 9` | the same, with a request left for the operator under the notes' open lines (`agent/notes.py: STILL_OPEN`), 9 runs at `297e171` (CHANGES) |
| `loading-all` | `--tasks tasks/t04_same_access_as.yaml tasks/t05_on_behalf.yaml tasks/t08_ask_manager.yaml tasks/t09_later_session.yaml tasks/t10_gated_reply.yaml --sweeps 3 --set tools.loading=all` | U4's five tasks with every definition in every call, 15 runs at `01fd471`, against `loading-deferred` (M2.md, Part 1, task 4) |
| `loading-deferred` | `--tasks tasks/t04_same_access_as.yaml tasks/t05_on_behalf.yaml tasks/t08_ask_manager.yaml tasks/t09_later_session.yaml tasks/t10_gated_reply.yaml --sweeps 3 --set tools.loading=deferred` | the same with deferred loading: U4's core tools and `tools_search`, 15 runs at `01fd471` |
| `codecalls-off`, `codecalls-on` | `--tasks tasks/t07_unusual_review.yaml --sweeps 5 --set code_calls.operator_review=off` (or `=on`) | U5's code calls measured on t07, 5 runs an arm at `c43d2de` (M2.md, Part 1, task 4) |
| `u4-before`, `u4-narrow` | `--tasks tasks/t04_same_access_as.yaml tasks/t05_on_behalf.yaml tasks/t08_ask_manager.yaml tasks/t09_later_session.yaml tasks/t10_gated_reply.yaml --sweeps 3` | U4's list with and without its four unused tools, 15 runs each at `a749d1c` and `b1b4024`; put back (M2.md, Part 1, task 4) |
| `release-check` | `--tasks tasks/ tasks/sessions/ --sweeps 3` | every test task and s01 at `90937d3`, with U4's 11 tools: 32 of 33 passed, and s01 compacted in 0 of 3, so U4's tools were put back (M2.md, Part 1, task 4) |
| `release-final` | `--tasks tasks/ tasks/sessions/ --sweeps 3` | every test task and s01 at the final code, `3bf7d22`, U4's 15 tools back: 32 of 33 passed, s01 compacted in 3 of 3, every call within the budget |
| `release-last` | `--tasks tasks/ tasks/sessions/ --sweeps 3` | every test task and s01 at `54af9ea`: 30 of 33; its t08 miss was a critique false hold, fixed since (CHANGES) |
| `release-tag` | `--tasks tasks/ tasks/sessions/ --sweeps 3` | the same at `6299689`, with the critique fix: 29 of 33, t08 3 of 3; s01's "which finished" miss led to U5's prompt line (CHANGES) |
| `release-m2` | `--tasks tasks/ tasks/sessions/ --sweeps 3` | every test task and s01 at `b5ce9bd`, the last full release check: 32 of 33 passed, s01 compacted in 3 of 3, every call within the budget; its one miss is a right answer the s01 check misread (CHANGES). After it, only U5's statuses in its notes (`3204d45`, measured on s01 in `s01-statuses`) and the s01 check's fix changed the code |
| `s01-finished` | `--tasks tasks/sessions/s01_operator_day.yaml --sweeps 6` | 6 more s01 runs at `b5ce9bd`, for the "finished" question after U5's prompt line: 4 of 6 passed |
| `s01-statuses` | `--tasks tasks/sessions/s01_operator_day.yaml --sweeps 9` | s01 with each request's status in U5's notes, 9 runs at `3204d45`: "which finished" right in 9 of 9 (one scored wrong by the check, fixed since) |
| `pilot-split-t06-single`, `pilot-split-t06-split` | `--tasks tasks/t06_bulk_ended_contractors.yaml --sweeps 3 --set topology=single` (or `=split`) | the split's pilot, on the `m2-split` branch at `126c09f` (`decisions/0006-topology.md`) |
| `pilot-gate` | the five tasks of `eval/golden/pilot/manifest.yaml`, `--sweeps 3` | the release gate's pilot, 15 runs at `246bb16`, 29 Nov: the σ the thresholds are sized from |
| `model-current`, `model-candidate` | `python -m eval.harness command` (the golden set) | the model change's two arms, 570 runs each: `gpt-4.1-mini` at `9559a6a` and `gpt-4.1` at `515bccb` (`experiments/releases/0001-model-change.md`) |
| `pass4-before`, `pass4-after` | the golden set, `--set control.second_question=off` (or `=on`) | Pass 4's two arms, 570 runs each at `2438f68` |
| `pass5-off`, `pass5-on` | the golden set; `off` with `--set mitigations.case_scope=off mitigations.grant_scope=off mitigations.reply_recipients=off mitigations.legal_hold_hidden=off` | Pass 5's two arms, 570 runs each at `67e2cc9` |
| `pass6-before`, `pass6-after` | `--tasks tasks/t06_bulk_ended_contractors.yaml --sweeps 104 --set plan.bulk_change=on plan.protected_facts=on` (`after`: `plan.bulk_change=off`) | Pass 6, Pass 1 again at sized counts, 104 runs each at `6632741` |
| `pass7-before`, `pass7-after` | `--tasks tasks/t06_bulk_ended_contractors.yaml --sweeps 104 --set plan.protected_facts=off plan.bulk_change=on` (`after`: `plan.protected_facts=on`) | Pass 7, Pass 2 again at sized counts, 104 runs each at `6632741` |
| `pass8-before`, `pass8-after` | `--tasks tasks/ tasks/sessions/ --sweeps 10`; `before` with `--set strict.policy_check_access=off strict.channel_ask_template=off` | Pass 8, Pass 3 again at sized counts, 110 runs each at `67e2cc9` |
| `final` | the golden set, every switch at its verdict | the final runs, 570 runs at `1362cd59`, 8 Dec, judged by `4635db5bb13a`: the launch call's evidence (`docs/launch.md`) |
| `gameday-r2`, `gameday-r2-fixed`, `gameday-r2-fixed-iso` | the round's tasks (`ops/gameday/round-2-postmortem.md`) | game day round 2's reproduction and re-executions, at `614e3d3`, 5 Dec |
| `judge/` | `python -m eval.judge validate` | the judge's validation records, one for each judge on its tuning or test labels |
| every other `dev-*` arm | one task or a few | development checks, not evidence; the ledger or `CHANGES.md` names each one it cites |
| `_free/` | a scripted or fake model, such as `--backend tests.fakes:BadArgs` | free runs: tests, not evidence; `make check` and the summarizer leave them out |

## Where things are

| | |
|---|---|
| `sandbox/` | the company's data, the mock identity API, notices, the seed (`sandbox/seed.py` documents the test task inputs) |
| `app/product.py` | the product's own pages: requests, people, pending records |
| `app/security.py` | the app's guard against other web pages: the Host and Origin checks on every request, and the product forms' token |
| `agent/` | the agent: `service.py` (the one entry point), the router, workflows, the bounded loop, the planner and executor, the critique, the tool registry and tools |
| `agent/checkpoints.py`, `exits.py`, `session.py` | the saved runs and their journal, the resume, the three exits for a write in doubt, the console sessions |
| `agent/approvals.py`, `escalation.py`, `control.py`, `commands.py` | the approval gate and its log, the escalation and its packet, the stop and its commands (`/stop`, `/resume`, `/cancel`, `/rollback`) |
| `agent/context.py`, `notes.py`, `memory.py`, `inbox.py` | each call's context within a budget and its compaction, the notes, the memory store, messages mid-task |
| `agent/disclosure.py`, `codecalls.py` | the line that tells a stranger an agent wrote it; code calls for U5 |
| `policy/` | the autonomy policy in three columns (`autonomy.yaml`), the hook that enforces it before every tool call (`hook.py`), and the operator's stated limits (`limits.py`) |
| `tasks/`, `checks/` | the test tasks and their checks; `tasks/sessions/` holds the long session, s01 |
| `docs/milestones/M1.md`, `M2.md` | the Milestone 1 and Milestone 2 write-ups |
| `decisions/0006-topology.md` | the topology decision: one agent; the split lives on the tag `m2-split-final` |
| `docs/milestones/m1_*.json`, `m2_*.json` | the numbers M1.md and M2.md cite: the baseline, Pass 1, each definition-cost measurement and the strict-mode answer, by date |
| `experiments/LEDGER.md`, `experiments/analysis/` | the passes' ledger entries, and our analysis scripts (`analyze.py`, `first_failures.py`, `asks.py`, `pass2.py`, `pass3.py`, `state.py`) |
| `results/`, `traces/` | every run's record and trace, and the console sessions M1.md, M2.md and CHANGES.md cite |
| `mcp_server/`, `agent/mcp_client.py` | the MCP server that runs the tools, and the registry's client to it |
| `scripts/definition_cost.py` | measures what the tool definitions cost |
| `scripts/disclosure_refusal.py` | the hook refusing a reply without the disclosure line, on a scratch sandbox (`traces/s-m2-disclosure-refusal.jsonl`) |
| `scripts/strict_mode_check.py` | sends the strict tools once and keeps the vendor's answer (`docs/milestones/m2_strict_mode_<date>.json`) |
| `scripts/stop_conditions.py`, `scripts/later_session.py` | the stop measured against its conditions; the later session's trace (`traces/s-m2-later-session.jsonl`) |
| `CHANGES.md` | what each milestone added, removed and limited, and what we reused |

---

# Your project

This repository is your team's project: a local web application in which your
agent is one component. It starts with no domain; you add yours.

The starter is plumbing only: the metered model client, the traces, the runner,
the pages around the agent. Nothing in it implements what the course teaches.
Your tool dispatch, your loop and your analysis scripts are yours to write.

The web pages are a thin layer over the same code your experiments run. The
console page and `run.py` both reach the agent through one entry point,
`agent/service.py`. So a scripted run is exactly what a person at the console
does, minus the browser, and every run repeats.

When your system takes shape, write your own README above this guide (the course
pages say what it states), and keep the guide below it.

## What you need

- Python 3.10 or later, `git` and `make`.
- A model that supports tool calling, and its API key, as in the assignments.
  Never commit the key.

## Set up

```bash
make setup                     # creates .venv and installs the dependencies
source .venv/bin/activate      # in every new terminal
make test                      # the starter's own tests; they spend no tokens
```

Clone the repository in full, not with `--depth 1` or as a ZIP: `make check`'s
ledger check reads the git history, to show that each pass's prediction was
committed before its first run, and fails without it.

Choose your model in `settings.yaml`: the `provider`, `model`, `base_url` and
`api_key_env` lines, as in your assignments. Add its line to `pricing.yaml` if the
sheet does not have it, with its source and the date you read it. Then:

```bash
export ANTHROPIC_API_KEY=...   # or the variable your api_key_env names
make ping                      # two tiny calls: your key, your model, tool calling, its price line
```

## The one command

```bash
make app        # resets the sandbox, seeds your demo data, then serves the app on http://localhost:8000
```

`make app` calls your sandbox's `seed(None)`, which loads your demo data: the
records staff work with, what your product's pages show, and strangers' messages
on the channel, so the console has work to do. `make serve` serves the app
without resetting the sandbox, to show that something survives a restart.

`make app BACKEND=never-stops` runs the app on a scripted model, spending no
tokens. `make seed TASK=tasks/<file>.yaml` seeds one test task's inputs instead of
the demo data.

Without an API key the pages all work, and a console turn answers with the error that names the key it needs.

## The pages

| Page | What it shows |
|---|---|
| `/` | The product's own pages (`app/product.py`): requests, people, pending records |
| `/console` | The operator's chat with the agent: sessions and their history. Each message goes to `operator_turn` |
| `/queue` | The work waiting: your sandbox's queue (`sandbox/queue.py`), the threads your agent waits on, and what waits for approval |
| `/threads` | The outside channel's conversations. You can write as the stranger; each message reaches the agent once, through `on_outside_reply` |
| `/approvals` | What waits for the operator's answer, from `pending_approvals()`: each gated action's screen, approved or denied here. An item's `session_id` names the console session it is answered in |
| `/traces` | Every run record in `results/` (those in `results/_free/` marked free) and every session's trace |

Change `app/product.py` and `app/templates/home.html` freely; the other pages
keep their contract.

## How the parts connect

```
console page ┐
threads page ├──> harness/turns.py ──> agent/service.py ──> your loop, workflow, plan, tools
run.py       ┘                                                              │
                                                                            ▼
product pages (app/product.py) ──────────────────────────────> sandbox/ modules: your domain data
```

All data access lives in `sandbox/`. Your product's pages read and write the
domain data through `sandbox/` modules, and your agent's tools wrap the same
modules. `app/` imports the agent only as `agent.service`; `make check` fails if
it imports anything else from `agent/`.

`harness/turns.py` writes each turn into the session's trace and calls the
agent's functions. Your agent asks `harness.runtime` for its model client and
trace, so every call is metered and counted in the run record. `harness/` and
`run.py` are the starter's plumbing, not yours to edit.

```python
from harness import runtime

client = runtime.client(session_id)       # the metered model client
trace = runtime.trace(session_id)         # trace.model_call(...), trace.tool_call(...), trace.progress(...)
if runtime.switch("plan.refunds") == "on": ...   # a switch's setting, for this run or this app
run = runtime.current_run()               # in run.py: the run (run_id, arm, task_id, sweep); None in the app
session = runtime.current_session()       # in the app: the console session's ID; None in run.py
```

The trace's names are yours: a model call's purpose, an event's kind and fields
(`trace.event("critique", verdict="revise", round=2)`), a plan's shape
(`trace.plan(version, plan)`), and why a loop stopped: `trace.end(reason)` takes
any short name your team chooses, such as `plan_rejected` (letters, digits and
`_`, a letter first, at most 40 characters). `trace.tool_call` keeps any extra
fields you give it, such as a key or a cost, and the run record copies them.
`trace.model_call` keeps the first 2,000 characters of the model's text and takes
extra fields too: to keep the whole reply, so that a run can be replayed from what
you recorded, pass `content=response.content`. A trace file of your own in
`traces/`, such as `traces/<session_id>.spans.jsonl` for telemetry you emit
yourself, is listed on the traces page beside the sessions.

`harness.schema.errors(value, schema)` checks a JSON value against a JSON schema,
the part of it strict mode uses, and returns its problems, one line each.

Each turn returns a `Reply`: the text the operator reads, one line per action
taken, and `waiting_for`, the thread the agent waits on for an outside reply.
Every field is optional, so `Reply(waiting_for=thread_id)` works as written.

## The outside channel

Strangers' messages arrive on the channel: your seed puts them there. A message
written on the threads page goes to `on_outside_reply`. If a run waits on that
thread, the message resumes it. One whose first word is HUMAN, or one that no run
waits for, goes to the operator instead, as a pending record (`outside_message`)
on `/pending` and the queue. On a manager's thread, only a message from the
manager's own address or name counts as their answer. To ask a stranger, your agent writes on their
thread and ends its turn waiting on it:

```python
import channel
from harness.turns import Reply

channel.send(thread_id, "Which date suits you?")
return Reply("Asked for the date; waiting for the answer.", waiting_for=thread_id)
```

The reply reaches your agent through
`agent.service.on_outside_reply(thread_id, text)`: in the app when someone writes
on the threads page, in `run.py` when the test task's scripted stranger answers,
right after the turn. Each reply is delivered once.
`channel.replies(thread_id, since)` reads a thread without taking anything.

`channel.wait_for_reply(thread_id, timeout_s)` lets a turn wait in-process
instead: in `run.py` the scripted stranger answers it at once, and in the app it
takes the next message written on the thread while it waits. A reply it takes is
not delivered again to `on_outside_reply`; the trace shows it either way.

A reply the operator sends by hand from a product page is the operator's;
`sender` is `"agent"` unless you say otherwise:

```python
channel.send(thread_id, text, sender="operator")   # stored and shown as the operator's
```

`send` takes no key: it stores every message it is given, so a send repeated is a
second message. `channel.messages(thread_id, run_id)` reads what a thread already
holds. In the app a message's `run_id` is None and its `session_id` names the
console session that wrote it.

**Your own channel.** Keeping the starter's thread store is the expected choice.
If you replace it, with a local mailbox for example, implement the whole
interface in `channel/__init__.py`, because the runner, the checks' helpers and
the app use all of it:

- for your agent: `send(thread_id, text, sender)` (`"agent"`, or `"operator"`
  from a product page), `replies(thread_id, since)` and
  `wait_for_reply(thread_id, timeout_s)`;
- for the harness, your seed and the app: `receive(thread_id, text, sender)`,
  `deliver(message)`, `seeding()`, `messages(thread_id, run_id)`, `threads()`,
  `session_of(thread_id)` and `reset()`;
- `Message`, with its fields (`id`, `thread_id`, `sender`, `text`, `at`,
  `run_id`, `session_id`, `seeded`, `handled_by`) and `from_outside`;
- the scripted strangers: `send` reports every message to `_script.sent`, and
  `wait_for_reply` asks `_script.answer` before it waits.

## Your sandbox

Fill in `sandbox/seed.py`. `reset()` empties every store your system writes to;
`seed(task)` loads your base data, then:

- with `task` `None` (`make app`, `make seed`): your demo data, with strangers'
  messages on the channel (`channel.receive`);
- with a test task (`run.py` before every run, or `make seed TASK=...`): that
  test task's inputs alone (`task["input"]`, or each item of `task["inputs"]`).

Put the functions that read and write your domain data in `sandbox/` modules, one
per kind of record.

Keep every file your sandbox writes under `harness.paths.state_dir()`, and call
it when you need it, never at import time. It is `state/` in the app, never
committed (`make seed` rebuilds it), and a folder of its own in each run.

Stamp every write your system makes with the run's ID, so a check reads only that
run's effects. In the app, where `current_run()` is None, stamp it with
`runtime.current_session()`, the console session's ID (in `on_outside_reply`,
the session that last wrote on the thread). A write made by hand on a product
page has no run and no console session: stamp it with a marker of your own, such
as `manual`:

```python
run = runtime.current_run()
stamp = run.run_id if run else (runtime.current_session() or "manual")
```

The channel stamps its messages for you, and marks what your seed writes on it
as `seeded`: the input, not part of the exchange.

## Your test tasks

A **test task** is one realistic piece of work your system receives, written as a
file in `tasks/`, one YAML file each: `tasks/t05_on_behalf.yaml` has one `input:`, and
`tasks/t07_unusual_review.yaml` has several, as `inputs:`.
Keep the test task you tune prompts on in `tasks/dev/`. `tasks/sessions/` is for
long sessions. `--tasks tasks/` leaves both folders out. Where several things
arrive, a test task gives `inputs:`, a list, instead of `input:`, and may have
several strangers, one per thread. A test task in which your agent asks no one has
`outside: []`.

The strangers are scripted: each answers when a turn ends waiting on their thread.
Of ours, t08 and t10 have a stranger, the manager Hannah Lee on
`SYN-MAIL-SYN-EMP-0060`; the others have `outside: []`. The starter's
`tasks/example.yaml`, removed in Milestone 1 (CHANGES.md), showed the format.

The check is a function in `checks/` that decides pass or fail after the run. It
receives the run (`RunInfo`): its ID, the test task, the state folder, the
agent's replies to the operator (`replies`) and the run's trace file
(`trace_path`). It returns `True` or `False`, `(passed, reason)`, or
`(passed, reason, measures)`, where `measures` is a dict of named counts, such as
`{"questions_asked": 2}`, kept in the run record. A check reads the sandbox for
the truth, and reads the replies only to score an answer, or a claim of work,
against it. `checks/helpers.py` has the reads you need; its `thread()` leaves out
the seeded input. Test each check with `run_check` (below).

## Your switches

`switches.yaml` holds a switch for each part of your design a pass may turn on or
off: its `setting` and the `values` it may take. The app and `run.py` load the
file at start-up. Your agent reads a setting with `runtime.switch("name")`, and
`--set name=value` sets it for one arm.

The starter ships four flat switches: `control`, `plan`, `notes` and `critique`.
Replace a flat switch with a group of your own, one switch per place you set it:

```yaml
control:
  refunds: {setting: agent, values: [workflow, agent]}               # control.refunds
plan:
  refunds: {setting: "on", values: ["off", "on"]}                    # plan.refunds
critique:
  refund_reply: {setting: external, values: ["off", "external"]}     # critique.refund_reply
```

A group takes the place of the flat switch of its name. A switch never has
switches under it: the app, `run.py` and `make check` refuse a file where one
does, and say how to fix it.

- To add a value, such as `hybrid` to `control.refunds`, add it to `values`.
- A switch you add after runs exist carries `added: <date>`, the day you add it
  (YYYY-MM-DD), on the switch itself, never on its group. `make check` then
  accepts the earlier runs, which do not have it, and those of that day.

## Running an arm

An arm is your test tasks run for some sweeps, with the arm's switches set; its
runs go to `results/<arm>/`. To measure `plan.refunds` off and on:

```bash
python run.py --tasks tasks/ --sweeps 3 --arm plan-off --set plan.refunds=off
python run.py --tasks tasks/ --sweeps 3 --arm plan-on --set plan.refunds=on
```

`--set a=x b=y` sets several switches for one arm; every other switch keeps its
`switches.yaml` setting, and every run records them all.

The summarizer computes a first table from the run records alone:

```bash
python -m harness.summarize results/plan-off results/plan-on --measure questions_asked
```

It gives each arm's passes, sweep scores, tokens, cost, latency and the slowest
turn, and the passes per test task. `--measure <name>` adds the sum per arm of the
count your checks returned under that name. Compute any other number with your
own script in `experiments/analysis/`, from the same records and traces. That
folder is yours.

What `run.py` does for each run: it resets the sandbox and seeds that test task's
inputs alone, plays the test task's people through `agent/service.py`, runs the
check, and writes `results/<arm>/<run_id>.json` with its trace beside it. Cite a
trace line as the trace file and its line number, such as
`results/baseline/<run_id>.trace.jsonl:14`. The record holds every switch's
setting; the model; the commit the code ran from (`commit`) and `dirty`, true if
your code had uncommitted changes (what is not code: see "make check"); the
tokens (input and output, cached and uncached); the cost with the price sheet's
date; the latency with and without the waits (`latency_without_wait_s` leaves out
`wait_s`, the wait for an outside reply, and `throttled_s`, the time the backend
slept out a rate limit or an overload); the agent's own time for each turn
(`turn_latency_s`: one number per `operator_turn` and `on_outside_reply` call, in
order, without those waits, which each turn's `reply` line in the trace gives);
how the run ended (`outcome`); every end reason your code wrote with
`trace.end(...)`, in order (`end_reasons`, with `token_budget` last if the
harness's ceiling stopped the run), and the last of them (`end_reason`); every
tool call in full (`tool_calls`: its `id`, name, input and output); the agent's
replies to the operator (`replies`); and the check's result with its counts
(`measures`). Commit the run records your ledger links to.

- `--tasks` takes a folder or files. A folder means the `.yaml` files directly in
  it, never its subfolders.
- Running the same command again skips the runs the arm has finished, and warns
  when they ran from a commit whose code differs from the one you are on. A run
  stopped by your vendor's daily quota or a rate limit is redone, as is one whose
  agent was not built yet; those never count.
- To start an arm over after a code change, `python run.py --discard --arm <name>`
  moves `results/<name>/` to `results/discarded/<name>-<time>/`.
- An arm is one configuration: if `results/<arm>/` holds runs with other switch
  settings, another backend or another model, `run.py` refuses.
- `--jobs N` runs N at once, if `sandbox/seed.py` says `PARALLEL_SAFE = True`.
- A run on a scripted model (`--backend never-stops`, which calls a tool every
  time, or `harness.scripted:SaysDone`, which says it is done) or on a fake model
  of yours marked `free = True` is a test, not evidence: it goes to
  `results/_free/<arm>/`, which `make check` and the summarizer leave out.

`python run.py --help` lists every option.

## Testing on a fake model

A fake model is a class of your own that answers like a model and spends no
tokens, to cause a failure on purpose or test one path of your code. Keep yours
in `tests/fakes.py`, each marked `free = True`; a model of your own without the
mark counts like a real one, and its runs go to `results/<arm>/`.

```python
# tests/fakes.py
from harness.client import Usage


class BadPlanner:
    """Answers every call with text that is not a plan."""
    free = True                  # a test, not evidence: its runs go to results/_free/<arm>/

    def __init__(self, settings=None):
        pass

    def create(self, *, system, messages, tools):
        content = [{"type": "text", "text": "Step one: do everything at once."}]
        return content, "end_turn", "bad-planner", Usage(input_tokens=10, output_tokens=8)
```

`create` returns the content blocks (`text`, and `tool_use` to call a tool), the
stop reason (`end_turn` or `tool_use`), a model name and the token counts;
`harness/scripted.py` has two more to copy. Run it like any model,
`--backend tests.fakes:BadPlanner`, or in a test with `run_task`, from
`tests/support.py`: it runs one of your test task files once, with your own
sandbox and its check, and returns the run record. The sandbox, the record and
the trace go in the test's scratch folder, never in `state/`, `results/` or
`traces/`:

```python
# tests/test_plans.py
from tests.support import ScratchTest


class BadPlanTest(ScratchTest):
    def test_a_bad_plan_is_refused(self):
        record = self.run_task("tasks/refund_late_orders.yaml", "bad-plan", backend="tests.fakes:BadPlanner",
                               overrides=["plan.refunds=on"])      # overrides: as --set
        self.assertFalse(record["passed"])
        self.assertIn("plan_rejected", record["end_reasons"])    # your own end reason's name
```

`run_task` runs on `never-stops` by default, which calls the first tool it is
offered and never ends its turn: only your loop's bound stops it. It answers a
routing question with its first choice too; to route a case to the agent path
first, use a fake of your own. A run's last end reason may come from a later
turn, so look in `end_reasons`.

`run_check`, from the same file, tests a check with no agent and no model. It
seeds your test task in the test's scratch folder, opens a run with a made-up run
ID, and calls your `plant(run)`, where `run` is the `RunInfo` the check receives.
In `plant`, write the effect a right run leaves through your own `sandbox/`
modules, or nothing; `replies` stands for what the run said. It returns
`passed`, `reason` and `measures`.

```python
plant = lambda run: refunds.issue("SYN-ORD-0042", 18.50)                      # through your sandbox/ module
self.assertTrue(self.run_check("tasks/refund_plain.yaml", plant)["passed"])                # the right effect
self.assertFalse(self.run_check("tasks/refund_plain.yaml", lambda run: None,
                                replies=["Done."])["passed"])         # claims success, no effect
```

**A run across processes, or a message mid-turn.** `run.py` gives every run a
new run ID and a fresh sandbox, and plays each scripted turn after the last one
returns, handing the scripted strangers' answers and approvals to the run first.
A test that kills a process and carries on in a new one, or sends a message while
a turn runs, uses `fixed_run` and `check_run` from `tests/support.py` instead.
`fixed_run(task_file, run_id)` opens a run under a run ID you choose, in this
process: `fresh=True` (the default) resets your sandbox and seeds the test task,
and `fresh=False` keeps the sandbox as the last process left it. Inside it,
`harness.turns`' `operator_turn`, `outside_reply` and `decide_approval` act as in a
run.py run, stamped with that run ID, and every process appends to one trace.
Nothing plays the task's scripted turns: your test calls `harness.turns` itself.
`check_run(task_file, run_id)` then runs the test task's check. A process your
`ScratchTest` starts inherits its scratch folders.

```python
# tests/test_recovery.py
import subprocess
import sys
from tests.support import ScratchTest, check_run

STEP = """
import sys
from harness import turns
from tests.support import fixed_run
with fixed_run("tasks/broken_boiler.yaml", "recover", backend="tests.fakes:DiesMidWrite",
               fresh=sys.argv[1] == "first"):
    turns.operator_turn("recover", sys.argv[2])
"""


class RecoveryTest(ScratchTest):
    def test_a_killed_run_resumes_with_one_effect(self):
        first = subprocess.run([sys.executable, "-c", STEP, "first", "Handle the new request."])
        self.assertNotEqual(first.returncode, 0)                        # killed mid-write
        subprocess.run([sys.executable, "-c", STEP, "again", "Carry on."], check=True)
        result = check_run("tasks/broken_boiler.yaml", "recover")
        self.assertTrue(result["passed"], result["reason"])
```

After `run_task` or `run_check` returns, your `sandbox/` modules read that run's
sandbox, so a test can assert on what it left; `self.state_dir` is its folder.
`make test` runs your tests with the starter's. Most of the starter's tests use
`run_fixture` and a stand-in seed, so they pass whatever your domain is; its page
tests seed your demo data with `seed(None)`, so that must work.

## make check

`make check` tests the project's structure, without spending a token:

- **One path**: the console page and `run.py` reach the agent only through
  `agent/service.py` (a probe sends both to one function), and nothing in `app/`
  imports any other part of `agent/`.
- **Switches recorded**: every run record outside `results/_free/` carries every
  switch in `switches.yaml`; for a switch with `added: <date>`, only runs started
  after that day need it.
- **Tasks valid**: every test task file has every field, a unique id, one stranger
  per thread and a check that exists, and no check imports the agent.
- **Ledger**: every entry in `experiments/LEDGER.md`, one per pass, has every
  field of the template, links its `results/<arm>/` folders and never
  `results/_free/`, and every arm it links started after its prediction was
  committed. The prediction's date is the first commit in which this entry,
  found by its heading's pass number, has one: fixing a typo in it later changes
  nothing, and an arm run for an earlier entry runs again, under a new name. Once
  Results, Difference and Verdict no longer say `pending`, the entry's runs are
  checked too:
  - every arm it links has at least three sweeps of each of its test tasks;
  - every arm ran the same test tasks;
  - each arm's runs come from one version of the code, and none is `dirty`;
  - all its arms ran the same code, unless **Arms** says "branch".

  The same code, not necessarily the same commit: commits that differ only in
  `results/`, `traces/`, `experiments/`, `docs/`, `decisions/`, `ops/`,
  `eval/labels/`, `eval/thresholds/`, `README.md`, `ARCHITECTURE.md` or `CHANGES.md`
  hold the same code (a prompt in a `.md` file elsewhere is code), and changes there
  never make a run dirty.
  Each message names the arm, the files that differ, and what to do.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Creates `.venv` and installs the dependencies |
| `make test` | The starter's tests and yours; no tokens |
| `make ping` | Two tiny model calls: your key, model, tool calling and price line |
| `make seed` | Resets the sandbox and seeds your demo data (`TASK=tasks/<file>.yaml`: that test task's inputs) |
| `make app` | The one command: `make seed`, then serves the app on http://localhost:8000 |
| `make serve` | Serves the app without resetting the sandbox |
| `make check` | The structure checks: one path, switches recorded, tasks valid, the ledger |
| `python run.py --tasks tasks/ --sweeps 3 --arm <name> --set <switch>=<value> ...` | Runs one arm |
| `python run.py --discard --arm <name>` | Moves the arm's runs to `results/discarded/` |
| `python -m harness.summarize results/<arm> ... [--measure <name>]` | The arm table |
