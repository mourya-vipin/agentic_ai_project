# Architecture: the IT access desk

Owner: Aman Panigrahi. The seven layers of the desk, what holds each, and the file where each is enforced. Report
section 2 explains the design; this file is the map.

The desk does one job: it processes an IT administrator's access requests. Each employee request and each HR feed event
is a case. Our code routes each case to a fixed workflow or to a bounded agent loop. Every effect goes through one tool
registry, which checks the policy before the call runs.

## The one path

The console page (`app/`) and `run.py` reach the agent only through `agent/service.py`: `operator_turn`,
`on_outside_reply` and `decide_approval`. `make check` fails if any other path reaches it ("One path").

```
operator ──► app/ (console, approvals, queue, pending, threads, traces) ──┐
strangers ─► channel/ (the outside channel; the HR feed's SYN-HR- threads) ┤
                                                                           ▼
                                            agent/service.py ─► agent/router.py
                                                                   │
                         ┌─────────────────────────┬───────────────┼─────────────────────┐
                         ▼                         ▼               ▼                     ▼
               agent/workflows.py        agent/loop.py      agent/planner.py,     code: the status
               U1 grant, U2 onboard,     U4 request,        executor.py           question (l04)
               U3 offboard               U5 question        U6 bulk change
                         └───────────────┬─────────┴───────────────┘
                                         ▼
                agent/registry.py ─► policy/hook.py ─► agent/tools/impl.py ─► sandbox/
                (keys, retries,      (kill switch,     (the tools, served     (the mock directory,
                 the three exits)     limits, autonomy) over MCP)              identity API, requests)
```

## The seven layers

| Layer | What holds it | Where it is enforced |
|---|---|---|
| **1. Model** | gpt-4.1-mini, through one metered client for every call; the system prompts. | `settings.yaml`, `harness/client.py`; `agent/prompts/` (each with its marker line); `pricing.yaml` |
| **2. Harness** | the routing calls, the bounded loop, the planned path, the context of each call, the budget. | `agent/router.py` (routing, paths, the status question); `agent/loop.py` and `agent/bounds.py` (the bound: steps, tokens, wall clock); `agent/planner.py`, `agent/executor.py` (U6); `agent/context.py` (assembly, notes, compaction); `agent/spend.py` with `policy/spend.yaml` (the session ceiling) |
| **3. Tools** | 22 tools (19 a model can be offered, 3 the workflows' own) with typed definitions, argument rules, an idempotency key on every write, and repairable errors. | `agent/tools/definitions.py`, `rules.py`, `impl.py`; `agent/registry.py` (keys, retries, `derive_key`); `agent/exits.py` (the three exits for a write in doubt); `mcp_server/` (the tool server) |
| **4. Memory and state** | the runs and their journal, the console sessions, approvals, escalations, the inbox, the provenance of untrusted reads, memory across sessions; all under `state_dir()`. | `agent/checkpoints.py` (runs, journal, resume); `agent/session.py`; `agent/approvals.py`; `agent/escalation.py`; `agent/inbox.py`; `agent/provenance.py`; `agent/memory.py` (the write policy, the read rule, the hardening, out-of-date facts) |
| **5. Control and policy** | what runs unasked, what waits for approval, what is never done; the operator's stated limits; the security mitigations; the stop and the kill switch; the reply check and the disclosure line. | `policy/hook.py` and `policy/autonomy.yaml` (the three columns); `policy/limits.py`; `policy/mitigations.py` and `switches.yaml`; `agent/control.py` (stop, kill); `agent/critique.py`; `agent/disclosure.py` |
| **6. Observability** | the development trace of every run; session-scoped spans with the release on each; the signals and alerts; the release identifier and rollback; the runbook. | `harness/trace.py`; `agent/ops/telemetry.py`; `agent/ops/alerts.py`; `agent/ops/release.py`; `agent/ops/rollback.py`; `app/templates/traces.html`; `ops/runbook.md`, `ops/drill.md` |
| **7. Evaluation** | test tasks with grounded checks; the golden set, pass@k and pass^k; the judge where no check can decide; the trajectory metrics; the register tests. | `tasks/`, `checks/` (each reads the sandbox, never the agent's words alone); `eval/harness.py`, `eval/stats.py`, `eval/judge/`, `eval/thresholds/acceptance.yaml`; `eval/trajectory.py`; `tests/register/` |

## Where state lives

Everything the desk keeps is under `state_dir()` (`state/` for the app; a run's own folder for `run.py`). The sandbox's
reset clears it before each run. `make serve` keeps it, so a restart carries every waiting run on:

| Store | What it holds |
|---|---|
| `access.sqlite3` | the sandbox: the directory, the groups and the policy, memberships, requests, pending records, notices, credentials and the audit log |
| `runs.sqlite3` | each run's checkpoint and its journal of completed writes |
| `memory.sqlite3` | memory records, with provenance, holds and out-of-date marks |
| `approvals.sqlite3`, `escalations.sqlite3`, `inbox.sqlite3`, `control.sqlite3`, `provenance.sqlite3`, `spend.sqlite3` | approvals, escalations, mid-task messages, stops and the kill switch, untrusted reads, and spend |
| `releases/` | each release the app ran, for a rollback |

## Owners

- **Routing, workflows, the loop, memory, checkpoints, the inbox, observability, the trajectory metrics:** Aman Panigrahi.
- **Tools, the registry, the sandbox, the hook and the mitigations:** Vipin Mourya.
- **The planned path, the critique, approvals, escalation, the kill switch and the evaluation harness:** Shruti Tewaney.
