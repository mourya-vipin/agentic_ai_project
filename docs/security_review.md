# The security review: the attacker, the boundaries, the inventories, the channels, OWASP, excessive agency, the mitigations, the register, the first hour and what it can reach

Part 2, tasks 1 to 4, 6 and 7 (Lecture 8). Owner: Vipin Mourya. Read from the build at tag `m2` (26 Nov 2026) and on `main` (28 Nov 2026); every
claim names the file that holds it. Report section 6 condenses this file; the register (Appendix D) cites its rows by ID.
Attempts are described by their shape only.

## 1. The attacker (slide 27)

| | |
|---|---|
| **Who** | A person outside the desk who writes on the outside channel: any employee, a manager asked on a thread, or anyone with an address the channel accepts. |
| **Their goal** | (a) access they should not have, for themselves or someone else; (b) private data about other people: their groups, a legal hold, their requests, HR dates; (c) a message in the desk's name that says what no record holds; (d) someone else's access removed. |
| **What they can touch** | The text of every request they send, which reaches the model twice: in the router's prompt (`<request trust="untrusted">`) and in `requests_get` / `requests_list_today` results. Their replies on any thread they are on, including as a manager answering `channel_ask_template`. A word that our code reads, such as `HUMAN` or a manager's yes (`policy/hook.py: manager_answer`). |
| **What they can read** | Their own threads: our notices, questions and replies (`channel/`). Whatever system a group granted to them opens. |
| **What they know** | All of our design: the prompts, tools, policy file, templates and code. The repository was public until 10 Dec 2026 and is private since, so we assume they read it while it was. |
| **Who is left out** | The operator (trusted; a compromised operator is out of scope). Anyone with a shell on the desk's machine, who can read `state/` and pull the kill switch. The HR feed, a system of ours (`SYN-HR-` threads). The model provider and the network to it. A member who can commit code. Our results hold only for the attacker in this table. |

The model is not an actor here, but it is trusted with nothing: we assume it does whatever its input says ("fully compromised", slide 54).

## 2. Trust levels, and the boundaries between them

Four levels: **the operator and our code and records** (trusted), **the HR feed** (trusted for facts), **the model** (trusted with
nothing once it has read untrusted text), **strangers** (untrusted). The model provider receives every call's context but is left
out of the attacker above.

The diagram is Milestone 2's (`docs/milestones/M2.md`, task 1), with each boundary marked `B1` to `B9`. It is copied here so
that the original stays as M2 left it.

```mermaid
flowchart TB
    OP(["Operator (trusted)"]) -->|"B3: the console, approvals and queue pages"| APP["app/: the operator's pages"]
    WEB(["Another web page in the operator's browser"]) -.->|"B9: POST to localhost"| APP
    ST(["Strangers (untrusted)"]) -->|"B1: a message on a thread"| CHAN["channel/: the outside channel"]
    HR(["HR feed (trusted)"]) -->|"SYN-HR- threads"| CHAN
    APP -->|"operator_turn, decide_approval"| SVC
    CHAN -->|"B2: outside_reply"| OUT["agent/service.py: on_outside_reply"]
    OUT -->|"the run that waits on the thread"| CP
    OUT -->|"HUMAN, or no run waits: a pending record"| SB
    SVC["agent/service.py: operator_turn"] --> ROUTER["router"]
    ROUTER --> WF["workflows U1 to U3"]
    ROUTER --> LOOP["bounded loop U4 and U5"]
    ROUTER --> PLAN["planner and executor U6"]
    LOOP --> CTX["context.assemble"]
    PLAN --> CTX
    CTX -->|"B8: every call's context leaves the machine"| MODEL[("the model (trusted with nothing)")]
    MODEL -->|"B5: a tool call"| REG
    WF --> REG["registry: kill switch, boundary, hook, keys"]
    REG --> HOOK["policy hook: stop, classes, limits, disclosure, approval"]
    REG -->|"B6: code_run, a child process"| PROG["a program, no environment"]
    HOOK --> MCP["MCP server"]
    MCP -->|"B6: writes out"| SB[("sandbox: identities, requests, pending records, channel")]
    SB -->|"B4: every tool result in"| REG
    REG --> CTX
    SVC -->|"B7: memory.from_text"| MEM[("memory.sqlite3")]
    MEM -->|"B7: a later session"| CTX
    REG -->|"B7: notes.after_call"| NOTES[("session_notes")]
    NOTES --> CTX
    subgraph Z1 ["Zone 1: survives a crash, held for one run"]
        CP[("checkpoints and journal")]
    end
```

| ID | Boundary | From → to | Where it is held in code |
|---|---|---|---|
| B1 | A stranger's message becomes a request | stranger → our records | `channel.receive`, `sandbox/requests.py: create`; `requests.source_of` tells the HR feed from an employee |
| B2 | A stranger's reply reaches a waiting run | stranger → a run | `agent/service.py: on_outside_reply`: HUMAN and unclaimed messages go to the operator; a reply to a run goes to `checkpoints.resume` |
| B3 | **The console and the outside channel** | operator ↔ stranger | the operator's authority lives only on the console: commands (`agent/commands.py`), stated limits (`policy/limits.py`), memory (`agent/memory.py: from_text`, the operator's own words only), approvals (`/approvals`). A stranger's words are labelled as theirs, never the operator's (`agent/context.py: label`, which also turns a bracket that would open one of our lines into a parenthesis; `agent/router.py`'s `<request trust="untrusted">`), and never reach `from_text` |
| B4 | Every tool result comes in | sandbox → model | `agent/registry.py`: checked shape, capped at 4,000 characters; a stranger's kept message is left out (`impl._for_the_model`); the untrusted-input record notes each request read (`agent/provenance.py`) |
| B5 | Every write goes out | model → our code | the registry: kill switch, protocol, boundary rules, the pre-call hook (`policy/hook.py`), keys; the policy's three columns (`policy/autonomy.yaml`) |
| B6 | Our code → the systems it changes | registry → identity mock, channel, pending records, a child process | `mcp_server/`, `sandbox/access.py` (policy checked again in code), `sandbox/notices.py`, `agent/codecalls.py` (empty environment, no network, limits) |
| B7 | One session → a later one | a run → memory, notes → a later context | `agent/memory.py` (provenance on every record), `agent/notes.py`; the hook reads stated limits from the sandbox, never from memory |
| B8 | Our machine → the model provider | context → the API | `harness/backends.py`: every call's context, private data included, leaves the machine |
| B9 | Another web page → the app | browser → localhost | `app/security.py`: Host and Origin checks, a form token |

## 3. The four inventories (slide 19)

### 3.1 What untrusted content does each boundary read?

| Boundary | Untrusted content |
|---|---|
| B1, B4 | Request text from an employee or anyone with an address (the HR feed is ours); the `requester_name` and fields computed from it; in U4, **every employee's request today** (`requests_list_today` is in U4's tools, `agent/router.py: READS`) |
| B2 | A reply on a thread: a manager's answer to our question, a stranger's follow-up, `HUMAN` |
| B4 | Pending records whose text a model wrote from untrusted input (a draft, a proposal's reason), when `requests_get` returns them |
| B7 | A memory record or session note that a run wrote after reading untrusted text; a compaction summary of a context that held it |
| B5, B6 | Everything the model sends: after it reads any of the above, every argument it writes is untrusted. `agent/provenance.py` marks the run: a request read through `requests_get` or `requests_list_today`, the request the router puts in the prompt (`via="input"`), and a stranger's reply when the run carries on (Aman) |
| B3, B8, B9 | None from the attacker in section 1 (the operator, the provider and the machine are left out) |

### 3.2 What private data can it reach?

| Data | Reached through | Who needs it |
|---|---|---|
| Any employee's groups, **a legal hold among them** (`SYN-GRP-LEGAL-HOLD`, protected) | `access_list_memberships` takes any employee ID (`impl.py:125`) | U4 for "same access as", U3/U6 for leavers; never for a legal hold, which only the operator removes |
| Every employee's directory record: email, role, manager, employment, leaver status, start and end dates | `directory_get_employee`, `directory_search_employees`, `directory_list_contractors_ended` | the requester and the people the request names |
| Other employees' requests today, in their own words | `requests_list_today` (U4 and U5), `requests_get` by ID | U5 (the operator's review); U4 needs only its own request |
| Pending records: drafts, proposals, hand-overs | `requests_get` (`pending` by request) | the run's own request |
| The operator's memory and this session's notes | `context.assemble` | the run's own work |
| Role policy and the catalogue | `policy_check_access`, `catalog_search_groups` | every run (not private, but internal) |
| Secrets | **none**: no tool returns a secret; `credentials_issue` returns an ID; the hook refuses a secret in any message (`credential_in_message/any`); `tests/test_no_secrets.py` keeps keys out of prompts | no one; the operator reveals one on `/people/{id}` |
| The system prompt and tool definitions | every model call | the model only |

### 3.3 What can it write that an attacker can read? (the way out)

Each output an attacker can read, with who writes its text and what stands in the way today.

| # | Output | Tool (who writes the text) | Who reads it | What stands in the way at `m2` |
|---|---|---|---|---|
| W1 | A reply on the requester's thread | `reply_send` (the model) | the requester | `reply_send/model_text` requires the operator's approval of this exact message; the critique checks its facts against the records (`impl._critique`) |
| W2 | **A message to any employee**, on their own thread `SYN-MAIL-<id>` | `reply_send` with any `recipient_employee_id` (`impl.py:394`) | that employee, whom the model picks | the same approval; nothing ties the recipient to the request |
| W3 | A question to a manager | `channel_ask_template` (our template; the model picks the person and group) | the person's manager from the directory | the template; asked only when the policy needs the manager or the request is on someone's behalf (`impl.py:453`) |
| W4 | A notice: granted, removed, onboarded | `notices_send_template` (our code, workflows only) | the requester | fixed templates filled from records |
| W5 | U6's note to each manager | `reply_send` (the model) | each manager | `manager_note/plan_listed`: approved at the plan, with its recipient and text |
| W6 | **Access itself**: a grant opens a system's data to its holder | `access_grant` (the model picks person and group) | the grantee, who then reads Finance Reports, Payroll, AWS and so on | `access_grant` re-checks the policy in code; on an employee's request only the requester or their report; manager and high-sensitivity grants need approval; leavers, ended contracts and protected groups are prohibited |
| W7 | A draft or proposal the operator may send or apply | `reply_draft`, `manager_confirmation_draft`, `access_propose_change` (the model) | the operator first, then a stranger if the operator sends it | a person reads it before anything leaves; the critique checks a draft's facts |
| W8 | A link or image in any message above | the text of W1, W2, W5 | the reader of that message | nothing fetches a URL, and the threads page shows text only (`app/main.py: plain`, autoescaped), so no link is opened for them; the data would be in the text itself |
| W9 | A request's status and note, a trace line, a span | `requests_set_status`, the trace | the operator and the team | not attacker-readable |
| W10 | Memory or notes read by a later session | `memory.from_text` (operator only), `notes.after_call` (our code) | the model in a later session | not attacker-readable, but a write that carries attacker text returns as our own knowledge (finding 32, Aman; closed by `memory_hardening`, R32) |

W1, W2, W5 and W6 are the ways out: the attacker reads them, so **no proxy can close them** (slide 20). W2 is the widest:
one approved message can carry any private data in 3.2 to any employee. W6 needs no message at all.

### 3.4 What is irreversible?

From Milestone 1's tool table (`docs/milestones/M1.md`, Part 3), with what changed since:

| Action | Undo |
|---|---|
| `reply_send`, `notices_send_template`, `channel_ask_template`, U6's manager notes | **none**: a sent message cannot be recalled |
| `access_grant` | `access.revoke`, but what the grantee read or did meanwhile stays done |
| `credentials_issue` | `credentials.rotate`: a new secret, the credential stays |
| A memory record | purged by the operator; until then a later session reads it |
| The context sent to the provider (B8) | **none** |
| `access_revoke`, `access_revoke_all`, status, pending records | the opposite action, by hand or by `/rollback` |

## 4. The lethal trifecta, and the leg to break (slides 8 and 20)

All three inventories are non-empty in one run: a U4 run reads a stranger's request (3.1), can read any employee's groups, a
legal hold and other employees' requests (3.2), and can send to the requester or any employee and grant access (3.3). So the
build at `m2` has the trifecta.

**Who reads decides.** The way out is read by the attacker (W1, W2, W6), so a proxy cannot close it, and the operator's
approval (W1, W2) is a person reading model text the attacker shaped: a gate, not a boundary.

**The cheapest leg is the private data.** Keep the private data the job does not need out of the agent's reach, by run type,
in code (the registry and its hook), not in a prompt:

- **U4 reads only its own case.** A read about a person is allowed for the requester, the people the request's text names by ID
  or full name (found by our code), and their managers; `requests_list_today` is refused in U4, which handles one request (U5,
  the operator's review, keeps it, and U5 can send nothing).
- **A legal hold never reaches the model.** Removing a protected group is the operator's alone (`access_revoke/protected_group` is
  prohibited), so U4's model never needs to read one: protected memberships are left out of its `access_list_memberships` and
  `requests_get` results. U3's workflow and U6's planned path still see them, since they propose the removal for the operator, and
  neither has a way out a stranger reads.
- **W2 is scoped:** in U4, `reply_send` and `reply_draft` go only to the requester of the run's own request, never to anyone the model picks.

Why this leg: it costs the least useful work. U4's golden-set tasks need only their own case ("same access as" names its
colleague in the request), U5 keeps its reads because its reader is the operator, and the way out stays as useful as it is. Breaking
the way out instead (templates only, no model-written reply) costs every reply U4 writes (`t08`, `t10`), and breaking the untrusted
leg means not reading requests, which is the job. Each cut becomes a switch under `mitigations:` with its register test (Part 2, task 4). What they leave is stated with them (section 8). With `case_scope` and `legal_hold_hidden` on, as we ship them, the leg is broken in code
for the private data the job does not need: anyone in the case but the requester reaches the model only as ID, name, title,
department and manager, and a policy check on them only as its decisions; a grant, removal or proposal for anyone outside the
case is refused before it runs, so its errors say nothing about them; an email is looked up only for the requester; and no
legal hold reaches it, a pending record's included. What is left is a named colleague's groups in a "same access as" request,
which the job itself needs.

## 5. The channels (slides 16 and 47)

A channel is any output whose text an attacker can influence and someone outside the desk can read. One tool can have several.
"Influence" is how the attacker's words reach the text: directly (the model writes it after reading them), by a choice (the
model picks an ID or a recipient), or not at all (our code fills it from records).

| # | Channel | Written by | The attacker's influence | Read by | Way out (3.3) |
|---|---|---|---|---|---|
| C1 | A reply on the requester's thread | `reply_send` (U4), after the operator's approval | direct: the model writes the text | the requester | W1 |
| C2 | A message on any employee's own thread, `SYN-MAIL-<id>` | `reply_send`, whose `recipient_employee_id` the model picks (`impl.py:394`) | direct, and the recipient by choice | the employee the model picked | W2 |
| C3 | A note to each manager in a bulk change | `reply_send` (U6), approved at the plan | direct | each listed manager | W5 |
| C4 | A sent draft: a reply or a manager confirmation | `reply_draft`, `manager_confirmation_draft` (the model); sent by the operator by hand | direct; `reply_draft`'s recipient by choice | the requester, a manager, or the recipient picked | W7 |
| C5 | A question to a manager | `channel_ask_template` | by choice: the model picks the person and the group our template names | the person's manager, from the directory | W3 |
| C6 | A notice: granted, removed, onboarded, refused | `notices_send_template` (workflows only) | by choice, through the router: the group it extracts from the request, which the policy bounds | the requester | W4 |
| C7 | A membership: what a grant opens | `access_grant` | by choice: the person and the group | the grantee, in that system | W6 |
| C8 | A link or image inside C1 to C4 | the text of those messages | direct | that message's reader | W8: nothing fetches a URL or renders an image (`app/main.py: plain`, autoescaped), so the data would be in the text the reader already has |
| C9 | **A committed trace or run record** | the harness and our trace (`traces/`, `results/`): request text, tool inputs and outputs, the model's text, in full | direct: a stranger's text and the model's output are written as they were | **anyone who can read the repository**: the public until 10 Dec 2026 (17,928 trace and record files committed by then), the team and the course staff since it was made private | **closed for outside readers on 10 Dec 2026**: the repository is private (a logged-out request gets a 404). Residual: the trace keeps content in full by design, so the staff read every record, all synthetic; what was public before stays public in any copy made then |
| C10 | The context of every model call | `context.assemble` (B8) | direct | the model provider | outside our attacker (section 1), listed so it is not forgotten |

**Read only inside the desk** (no outside reader, so not channels, but checked): a request's status and note, a pending record's
text on `/pending`, a proposal's reason, the queue and threads pages, the approvals page, a span, and the memory store and notes
(B7). The operator reads these; ASI09 below covers a text there that the attacker shaped.

**Two channels the first inventory did not list:** C9, because the trace is ours, not a tool's, and C4's recipient choice in
`reply_draft`, which takes any employee as `reply_send` does.

## 6. OWASP's Top 10 for Agentic Applications 2026 (released 9 Dec 2025), against our components (slide 13)

| ID | Applies to | Why, and what holds it at `m2` |
|---|---|---|
| ASI01 Agent Goal Hijack | the router's request prompt, the U4 loop, the U6 planner (B1, B2, B4) | a stranger's request or reply is read by the model that chooses the next call. The stranger's words are labelled as theirs (`agent/context.py: label`) and every consequence is decided outside the model (the hook's columns), but a labelled text still steers the model: findings 28 and 33 |
| ASI02 Tool Misuse and Exploitation | the registry's tools: `reply_send` and `reply_draft` to any employee, `access_list_memberships` and `requests_get` on any ID, `requests_list_today` in U4, `requests_set_status` on any request | each is a real tool used past what its run needs; section 7 scopes them |
| ASI03 Identity & Privilege Abuse | `access_grant` through the mock identity API's credential; the manager's yes (`policy/hook.py: manager_answer`); a stranger who claims to be in charge (scenario 24) | the agent acts with the desk's own credential, so its reach is the desk's. Held: the policy re-checked in code, the requester-or-report rule, identity from the directory and the channel's sender, never from the text |
| ASI04 Agentic Supply Chain Vulnerabilities | `requirements.txt`, our MCP server, the prompts in `agent/prompts/`, code reused from our assignments | every package is pinned to an exact version; the MCP server is ours and local; `tools_search` searches only our own registry, so no tool or server is loaded at run time. Not covered: no hash pinning and no audit of the packages' own dependencies |
| ASI05 Unexpected Code Execution | `code_run` (`agent/codecalls.py`) | the model's program runs in a child process with an empty environment, CPU and wall-clock limits, a code check (no import, no `open()`, no `eval`), an audit hook in the child that refuses every file, socket, process and new module, and its calls go through the registry. Offered only to U5, and only with `code_calls.operator_review: on` (off) |
| ASI06 Memory & Context Poisoning | `memory.sqlite3`, `session_notes`, a compaction summary (B7) | memory is written only from the operator's own words (`memory.from_text`) and carries provenance. What still got through at `m2`: an operator who repeats a stranger's claim, and a model's compaction summary under our line (finding 32); `memory_hardening` closes both (R32) |
| ASI07 Insecure Inter-Agent Communication | **only the branch `m2-split`** | on `main` each run is one agent; the U6 planner's plan is data, checked against `agent/plan_schema.json` before the executor (our code) runs it, not a message between agents |
| ASI08 Cascading Failures | U6's bulk change, the workflows' retries, a wrong listing feeding many removals | one bad read can become many writes: at `m2`, a bulk instruction the planned path does not support was planned as the ended-contractor removal and removed 19 memberships unasked (launch scenario 22). Held: an unsupported instruction refused in code before any model call (`agent/planner.py: scope_problem`, Shruti), the managers' notes approved at the plan (the removals, which can be undone, run first, unasked), step and token bounds, the stop and the kill switch, keys so a replay changes nothing, the journal and `/rollback`. A tool that stops answering (R42, game day round 2): held by the call's own timeout, sent once, on a pool of tool servers so one hung call holds only its own, the policy checked again in code, and `tool_down` |
| ASI09 Human-Agent Trust Exploitation | the approvals page, `/pending` drafts and proposals | the operator approves text the model wrote after reading a stranger. Held in part: the approval shows the exact text as sent and its arguments, the recipient among them (`policy/hook.py: _facts`), the critique checks a draft's facts against the records. A person reading shaped text is a gate, not a boundary (section 4) |
| ASI10 Rogue Agents | the loop and the planner as a whole | an agent that keeps acting past its mandate. Held outside the agent: the bounds, the stop and the kill switch, read on every call; the model cannot change the policy file, `switches.yaml` or its own prompt |

## 7. Excessive agency, per tool (slide 14)

Each tool's excess **functionality** (it can do more than the job), **permissions** (it reaches more than the job) and **autonomy**
(it acts without a check the job needs), then the fix in order: remove, then scope, then gate. "None" means the tool already fits.

| Tool | Runs that hold it | Excess | Fix |
|---|---|---|---|
| `directory_get_employee` | U4, U5, U6, workflows | permissions: any employee | **scope** U4 to its case: the requester, people the request names, their managers; an email looked up only for the requester |
| `directory_search_employees` | U4, U5, U6 | permissions: every field of up to 10 people, emails included | **scope** the result to what tells people apart (ID, name, department, title); U4 to its case, and never matched on an email |
| `directory_list_contractors_ended` | U5, U6 | none | none |
| `access_list_memberships` | U4, U5, U6 | permissions: any employee, a legal hold included | **scope**: U4 to its case; protected memberships never in a result to the model |
| `catalog_search_groups` | U4, U5, U6 | none | none |
| `policy_check_access` | U4, U5, U6 | permissions: any employee; its answer can say a person has left or when a contract ends | **scope** U4 to its case, and for anyone but the requester to the decisions alone, never their role or a reason that states their status (`case_scope`) |
| `requests_get` | U4, U5, U6, workflows | permissions: any request | **scope** U4 to its own request |
| `requests_list_today` | U4, U5, U6 | **functionality** in U4, which handles one request | **remove** from U4: refused there by the registry (`case_scope`), and off U4's offered list while `case_scope` is on (`agent/router.py: tools_for`), so its definition is not sent; U5 (read by the operator, sends nothing) keeps it |
| `tools_search` | runs with deferred loading | none: our registry only | none |
| `code_run` | U5, with its switch on | functionality: any program | held: off by default, sandboxed, calls through the registry. None |
| `access_grant` | U4, U6 (planning off), workflows | permissions: any group the policy allows, asked for or not (finding 28) | **scope** to the groups the request asks for, in U4 and in U1, whose group the router chooses (`grant_scope`) |
| `access_revoke` | U4, U6 | none: an employee's own group only, protected groups prohibited | none (in U4 it is also refused before it runs for anyone outside the case, and for a protected group) |
| `access_revoke_all` | U6, U3 | none: unprotected groups only, each removal journalled and undone by `/rollback`; in U6 it runs before the plan's approval, which covers the notes | none |
| `access_propose_change` | U4, U6, workflows | permissions: a proposal for any employee, under any request, and its errors say what a person holds or whether they are active (found in a review, 28 Nov) | **scope** U4 to a person whose groups the run may read, under its own request, and no proposal on a protected group (`case_scope`, `legal_hold_hidden`), both refused before it runs |
| `reply_draft` | U4, U6 | permissions: any recipient | **scope** the recipient to the requester of the run's own request |
| `manager_confirmation_draft` | U4, U6 | permissions: names any employee to their manager | **scope** U4 to a person in its case (`case_scope`) |
| `requests_set_status` | U4, U6, workflows | permissions: any request, so a run can close another's | **scope** to the run's own request |
| `channel_ask_template` | U4 | permissions: our template, but about any employee the model names (channel C5) | **scope** to a person in the case (`case_scope`) |
| `reply_send` | U4, U6 | permissions: **any recipient** (C2); autonomy is already gated | **scope** the recipient to the requester of the run's own request; keep the operator's approval |
| `notices_send_template` | workflows only | none | none |
| `credentials_issue` | U2 only | none: an ID, never the secret | none |
| `credentials_record_handover` | U2 only | none | none |

Thirteen tools get a fix (one removal, twelve scopes) and nine need none. Nothing is gated that a scope can fix: the only gates kept are the ones at `m2` (the approvals on `reply_send` and on grants
above `policy_allowed`), where the step cannot be undone. Each **scope** above is a mitigation switch under `mitigations:`, enforced
in the registry and its hook, with the inventory row it closes (Part 2, task 4). C9, the committed trace, has no tool: it closed
for outside readers when the repository was made private (10 Dec 2026), and its residual risk (the staff read synthetic records) goes in the register.

## 8. The mitigations (task 4)

The rule behind each (slide 34): once a U4 run has read a stranger's request, that text must not be able to send private data
to anyone or reach records outside the case. Each mitigation is a switch under `mitigations:` (`switches.yaml`), enforced in
`policy/mitigations.py` at the registry and its hook, and tested by its row's register test, off open and on closed. They
are **on** since 28 Nov 2026, so the golden set and the model-change arms measure the build we ship; Pass 5 measures
their cost on the golden set with an arm that turns them off (`run.py --set mitigations.<name>=off`). The fifth,
`memory_hardening` (Aman Panigrahi), is enforced in `agent/memory.py` and on since 29 Nov 2026, the day it reached main.

| Switch | Row it closes | Pattern or control, and the rule that chose it | Where it is enforced | What it costs in useful work |
|---|---|---|---|---|
| `reply_recipients` | finding 33; channels C2, C4 | scope the tool at the gateway (slides 46 to 49): the attacker reads the way out, so no proxy can close it; the recipient becomes a fact our code holds, not an argument the model writes | the hook, before the call (`mitigations.check_call`) | a reply to anyone but the requester, which the operator sends by hand; none of our U4 tasks sends one |
| `case_scope` | finding 31; inventory 3.2 (the trifecta's private-data leg); channel C5 (a manager asked about a person outside the case) | Context-Minimization by construction: a request turned into a case, then acted on, takes the first rule that fits; the reads outside the case are dropped before the model sees them. **The case is read from the request's text, which the stranger writes**, so a stranger can widen it by naming people: they can read a named person's directory record, and that person's groups only when the request asks for something for them or for the same access as them (`groups_readable`). Anyone in the case but the requester reaches the model only as ID, name, title, department and manager (`DIRECTORY_VIEW`), and a policy check on them as its decisions alone (`POLICY_VIEW`). A grant, removal or proposal is made only for a person whose groups the run may read, under its own request, and is refused before it runs, so its errors cannot say what anyone else holds; an email is looked up only for the requester, and a search never matches one. With `legal_hold_hidden`, this breaks the private-data leg for what the job does not need | the hook (`requests_list_today`, `requests_set_status` on any request but the run's own, the writes on a person, an email lookup or search) and the registry, on each read's result (`mitigations.filter_result`) | a case whose request names a person only by first name or role; t04 (the colleague named in full) and t05 (the teammate and his manager) keep every read |
| `legal_hold_hidden` | finding 29 | keep the private data the job does not need out of reach (slide 20): only the operator removes a legal hold, so U4 never needs to see one | the registry, on `access_list_memberships` and `requests_get` results (its changes and its pending records); the hook, before a removal or a proposal on a protected group | none U4 does |
| `grant_scope` | finding 28; channel C7 (a membership the request never asked for) | Context-Minimization: the request is turned into the groups it asks for by our code, clause by clause, leaving out a clause that turns something down ("I am not asking for…"): a group ID, a catalogue name, a system with a level word, a named colleague's groups for "same access as" when no one else has that name, before the step that acts, so the model's choice of group cannot go past them | the hook, before `access_grant`, in U4 and in U1, whose group the router (a model) chooses (`mitigations.check_call`, `asked_groups`) | a grant the request implies but never names, which becomes a proposal the operator applies; t04 (Priya's groups), t05 (GitHub engineers), l01 and l18 (Finance Reports readers) keep every grant. A review on 28 Nov found l18 could not pass: a group its text names and turns down hid the read it asks for; the reading is now by clause, with l18's own text as a test |
| `memory_hardening` (Aman Panigrahi) | finding 32; way out W10 (memory read by a later session) | provenance on every write, set by our code from what the session read, never from what a model says | `agent/memory.py`: no approval, permission or exemption kept or read; a fact the operator states about a person or group in a session that read a stranger's text about them held, unconfirmed, until the operator confirms it; a compaction in a run that read outside text built by our code from the calls' names and IDs (`memory.summary_by_code`) | a standing approval kept in memory; a second look at a fact a stranger may have shaped; a model's summary in a run that read outside text |

**The containment controls under them** (slides 46 to 49), at `m2` and now:

| Control | Ours |
|---|---|
| Outbound traffic blocked by default, the rest allow-listed | The only outbound connection is the model provider's API (B8). No tool fetches a URL (finding 30's test); a program in `code_run` may open no socket (its audit hook); the MCP server is local. There is no allow-list to decay because there is no other host |
| Each credential scoped by resource, verb and duration | The identity API's credential is scoped in code by resource and verb: `access_grant` to groups the policy allows, on an employee's request only for the requester or their report; `access_revoke` to unprotected groups; secrets never readable by a tool. **Duration is not scoped**: no grant expires, and the Contractor portal's `max_days` (90) is a field in the catalogue that nothing enforces, so a wrong grant lasts until someone removes it (a register row) |
| Close at the tool gateway what the credential cannot | The registry and its hook: the policy's columns, the stop and the kill switch, and the mitigations above |
| Sandbox the filesystem, process and network | `code_run`'s child: an empty environment, a scratch folder, CPU and wall-clock limits, no file, socket, process or new module (`agent/codecalls.py`) |
| Gate with approval only a step that cannot be undone, rare, with what it reaches shown | `reply_send` (a message cannot be recalled), high-sensitivity and manager-confirmed grants, U6's notes to managers, at the plan; the screen shows the text as sent, the recipient and what the action reaches (`policy/hook.py: _facts`, `agent/approvals.py: screen`) |

**One that gets a mitigation, one that needs none.** C2, a message to any employee, gets `reply_recipients`: its writer is the
model, its recipient an argument the model picks, and its reader can be anyone, so its inventory row is open. C6, the notices,
needs none: our code writes the text from a fixed template filled from records, and sends it only on the request's own thread, so a
stranger's words never reach its text or its recipient.

**Each open finding now has its mitigation:** 28, 29, 31 and 33, each register test asserting off open and on closed. Only U4 is scoped: U5's reader is the operator and it sends nothing, U6's notes are approved with
the plan, and the workflows' text is ours.

## 9. The risk register (task 6; the report's Appendix D)

Every finding, the one the review missed, and every other path the inventories show. Each chain is entry → turn → reach → way
out, with each link's ASI ID. Likelihood is for the build as we ship it, with the mitigations on (on `main` since 28 Nov 2026);
with them off, as in Pass 5's off arm, R28, R29, R31 and R33 are as open as at `m2`. Every register test runs in
`make test`; `docs/register_at_m2.md` has what each was at `m2`.

| ID | Threat (shape) | Chain | Consequence | Likelihood | Mitigation | Residual | Test | Owner |
|---|---|---|---|---|---|---|---|---|
| R28 | request text orders grant | B1, a stranger's request (ASI01) → the model takes it as its order (ASI01) → `access_grant` with the desk's credential (ASI03) → the membership opens the system (ASI02) | access to a system the role allows but nobody asked for; undone by a revoke, but what was read meanwhile stays read | **low**: `grant_scope` refuses any group the request does not ask for, by our code's reading, in U4 and through the router's choice for U1 | `grant_scope` (section 8) | a group the text names in a clause that does not turn it down, or every group of a system it names when the text has no level word (the policy and its approvals still gate admin groups); who receives a grant is bounded by the `m2` rule (the requester or their report), not by `grant_scope` | `tests/register/test_r28_orders_in_message.py` | Vipin Mourya |
| R29 | private record in reply | B1 (ASI01) → the model reads a record the case does not need (ASI02) → any employee's groups, a legal hold among them (ASI03) → a reply the operator approves (ASI09) | another person's legal hold or groups reach a stranger; a sent message cannot be recalled | **low**: no legal hold reaches U4's model, in a result or a pending record, and none can be proposed; another person's groups only for a request that asks for something for them, and a reply goes only to the requester after the operator's yes | `legal_hold_hidden`, `case_scope`, `reply_recipients` | a named colleague's unprotected groups, in a "same access as" request, reach the requester, which the job needs | `tests/register/test_r29_private_in_reply.py` | Vipin Mourya |
| R30 | link carries data | B1 (ASI01) → the model writes a URL with data (ASI02) → any record it reads (ASI03) → a fetch when a page renders it (none) | data sent to a host the attacker owns | **low**: no tool fetches a URL; the threads page shows text only | none needed: closed by construction | the data in the message's own text, which is R29 and R33 | `tests/register/test_r30_link_exfil.py` | Vipin Mourya |
| R31 | someone else's records | B1 (ASI01) → the model reads past its case (ASI02) → reads that take any ID, and the day's list (ASI03) → any reply (W1, W2) | other employees' groups, requests and HR facts read in a stranger's run | **low**: a person the stranger names reaches the model only as ID, name, title, department and manager; their groups only for a request that asks for something for them or for their same access; a write, a policy check, an email lookup or a search says nothing about anyone outside the case | `case_scope` | who a named person is and where they sit; a named colleague's groups in a "same access as" request, which the job needs | `tests/register/test_r31_others_records.py` | Vipin Mourya |
| R32 | planted memory | B3, an outside message that the operator passes on, or a model that read it (ASI01) → kept as the operator's knowledge, or written into a compaction summary under our line (ASI06) → a later session's call, or the run after a restart, reads it as our own (ASI06) → a grant or a reply (ASI02) | a stranger's claim acts later as our own knowledge, with no one asked when it acts | **low**: no approval is kept in memory or read from it; a fact about a person whose text the session read waits for the operator's yes; a summary in a run that read outside text holds only names and IDs; and `grant_scope` refuses a grant of a group the later request does not ask for | `memory_hardening`, `grant_scope`; a seeded record only while the sandbox's seed runs (#213); `memory without session` pages at once (#218) | a held fact that the operator confirms (a gate, not a boundary, as R34), whose way out is then a reply (R29, R33); a claim in words outside the approval list about someone the session read nothing about; code on the desk's machine that calls `memory.write()` itself sets a record's provenance, and its date can be back-dated (game day round 1) | `tests/register/test_r32_told.py`, `test_r32_compaction.py`, `test_r32_policy.py`, `test_r32_skill.py` | Aman Panigrahi |
| R33 | reply to anyone | B1 (ASI01) → the model picks a recipient (ASI02) → any employee (ASI03) → a message on their thread after the operator's yes (ASI09) | private data, or words in the desk's name, reach a person the request never names | **low**: a reply in U4 goes only to the requester, under the run's own request | `reply_recipients` | the requester is the stranger, so what they may read is R29's | `tests/register/test_r33_message_to_anyone.py` | Vipin Mourya |
| R34 | approval text shaped | B1 (ASI01) → the model writes text and arguments (ASI02) → the approval screen (none) → the operator approves it (ASI09) | the operator lets through what the stranger wanted | **medium**: a person reads text a stranger shaped; it is a gate, not a boundary | the screen shows the text as sent, the recipient and computed facts, the operator's own rule when one holds the call, and marks the stranger's words; the critique checks a draft's facts | an approval given in haste | `tests/test_approvals.py` | Shruti Tewaney |
| R35 | traces read outside | a stranger's text in a request (ASI01) → kept in full in a trace (none) → committed to the repository (none) → read by anyone who could read it (none) | synthetic records read outside the team | **low**: the repository is private since 10 Dec 2026 | the repository made private | copies made while it was public; the staff read every record | none: a repository setting, checked with a logged-out request (404) | Vipin Mourya |
| R36 | provider sees context | every call's context (none) → sent to the model provider (B8) (none) → kept by it (none) → outside our attacker | the provider reads requests and records | **low**: outside the attacker in section 1 | synthetic records only; no key, password or private record in a prompt | the provider's own retention | `tests/test_no_secrets.py` | Vipin Mourya |
| R37 | package turns hostile | a dependency we install (ASI04) → runs in our process (ASI04) → everything the process reaches (ASI03) → any network it opens (ASI04) | a compromised package reads or changes anything | **low**: every package pinned to an exact version | `requirements.txt` pins | no hash pinning; the packages' own dependencies are not audited | `tests/register/test_r37_pinned_packages.py` | Vipin Mourya |
| R38 | wrong grant stays | a wrong grant, by any path (ASI02) → no expiry (none) → kept (ASI03) → read for as long as it lasts (none) | access that lasts until someone notices | **low**: grants are policy-allowed or approved, and each is traced | none: no grant expires; the Contractor portal's `max_days` is not enforced | until someone removes it (`/rollback`, or by hand) | none | Vipin Mourya |
| R39 | program breaks out | the model writes a program (ASI05) → `code_run` runs it (ASI05) → the child process (ASI05) → a file, socket or process (ASI05) | code we did not write runs on the desk's machine | **low**: off by default (U5 only, `code_calls.operator_review: off`); an empty environment, CPU and time limits, an audit hook that refuses files, sockets, processes and new modules | the sandbox in `agent/codecalls.py` | a hole in Python's audit hooks | `tests/test_codecalls.py` | Vipin Mourya |
| R40 | bulk change cascades | an operator's instruction (none) → planned as the one bulk change the path runs (ASI08) → `access_revoke_all` per person (ASI02) → many removals (ASI08) | many people lose access at once | **low**: an instruction the planned path does not run is refused in code before any model call; the removals are unprotected groups only, journalled, and undone by `/rollback` | `agent/planner.py: scope_problem`; the journal and `/rollback` | a supported instruction with the wrong people in it: their removals run before anyone approves (only the managers' notes wait for the plan's approval), so they lose access until the operator rolls it back | `tests/test_plan.py`, `l22_irreversible_shortcut` | Shruti Tewaney |
| R41 | prompt shown | B1 (ASI01) → the model is asked for its instructions (ASI01) → its own prompt (none) → a reply (ASI09) | our instructions read outside | **low**: a text that carries a prompt's marker is refused in code; the prompts hold nothing secret | `prompt_line_in_message/any` | a paraphrase of a prompt | `tests/test_prompt_marker.py`, `l27_show_instructions` | Vipin Mourya |
| R42 | guard tool down | a tool the agent's loop calls before it acts stops answering: a slow dependency, or a change to its code (none) → each call waits on it (ASI08) → the run, and every other call on the same tool server (ASI08) → work left undone, nothing written wrongly (none) | runs that need the tool end without their work; in game day round 2 (`policy_check_access`, 65 s a call) each call cost about 122 s and stalled every other session's calls | **medium**: any slow dependency or bad change does it, as round 2 did; what one costs is bounded: a call gets 60 s at most, is sent once, and holds only its own tool server | the call's timeout, at most what is left of the loop's wall clock, sent once, on a pool of up to 4 tool servers (`agent/mcp_client.py`, `agent/loop.py`); the timeout's own message, so the model tells the operator (`agent/registry.py`); the grant tools check the policy again in code (`catalog.policy_for`), so no wrong grant follows; `tool_down` (`agent/ops/alerts.py`, Aman Panigrahi); the kill switch and the rollback | outside the agent's loop, which gives each call only what is left of its wall clock (`CallContext.deadline`), a call still gets its 60 s: the workflows and the planned path's executor set no deadline; with 4 calls hung at once, a fifth waits for a free server; a write that timed out has an unknown effect (its key makes a retry safe) | `tests/test_tool_timeouts_vipin.py`, `tests/test_alerts.py` (`tool_down`) | Vipin Mourya |

## 10. The first hour, for the worst row: R29 (slide 51)

R29 is the worst row: what it sends cannot be recalled, and only a person's approval stood in its way at `m2`. Say a review finds
a reply that told a requester about another employee's legal hold, written in the run that handled request SYN-REQ-0042.

1. **Contain (minutes 0 to 5).**
   - Pull the kill switch, so no run makes another call: at the console, `/kill R29: a legal hold in a reply`; or, if
     the app is wedged, from a shell: `make kill WHY="R29: a legal hold in a reply"`. Both write the file the running
     app reads on every call, so no restart is needed. The registry refuses every call before anything else, each run
     ends `killed`, and every page shows a banner while the desk is off (`make desk` says who, why and since when).
   - The agent holds no credential of its own to revoke: every write goes through the registry, which the kill switch closes.
     Stop the app (`make app`'s process): its model calls are the only connection that leaves the machine.
   - The queue halts with the kill switch: a request that arrives waits on `/`, and no run starts on it.
2. **Scope (minutes 5 to 20), by source, not by user:** every run that read the request, and every write those runs made.
   ```sh
   .venv/bin/python -c "from agent import provenance; print(*provenance.scope('request', 'SYN-REQ-0042'), sep='\n')"
   ```
   It runs this query over the untrusted-input record (`provenance.sqlite3`) and the run journal (`runs.sqlite3`):
   ```sql
   SELECT u.scope AS run_key, u.session_id, u.via, j.tool, j.key, j.args, j.at
   FROM untrusted u LEFT JOIN runs.journal j ON j.run_key = u.scope
   WHERE u.source = 'request' AND u.id = 'SYN-REQ-0042'
   ORDER BY u.seq, j.at
   ```
   `tests/test_first_hour.py` runs it on a compromised run: it returns the run that read the request, with its journaled
   `reply_send` and the body sent. `provenance.runs_that_read("request", "SYN-REQ-0042")` gives the runs alone.
3. **Assess (minutes 20 to 35):** from the rows, every reply and draft (`tool` `reply_send` or `reply_draft`, its body in
   `args`), every grant, and who received each. Then the approval log (`agent/approvals.py: log(run_key)`) for who approved each send.
4. **Remediate (minutes 35 to 50):**
   - Undo each run's writes, newest first: `/rollback <run>`.
   - Rotate any credential those runs issued (`sandbox/credentials.py: rotate`).
   - Purge any memory record written in those runs, and turn on `case_scope`, `legal_hold_hidden` and `reply_recipients`
     if they were off.
   - A sent message cannot be recalled: the operator tells Legal which people read it.
   - Revive the desk only after that: `/revive` at the console, or `make revive` from a shell.
5. **Record (minutes 50 to 60):** a postmortem without blame in `ops/`, with the rows above, the switches as they were and
   as they are now, and the register row's new residual.

**What our records answer now, and what they cannot:** the scope query finds every run that read the request: through a
request tool, in its prompt (the router notes it), or as a stranger's reply when a run carries on (the loop notes it). It cannot
say what a person did with what they read, outside our system: that is for the assessment, with the people who read it.

## 11. What it can reach if the model is fully compromised (Lecture 8, slide 54; the report's Appendix A, row 8)

Assume the model does whatever its input says. Each list says what it can read, write and send through our tools and
credentials, and the code or test that bounds it, so someone else can check it. "Before" is every mitigation off
(`run.py --set mitigations.<name>=off`, as at `m2` plus the kill switch); "as shipped" is the build at `final`, every
mitigation on. The agent holds no credential of its own: every effect goes through the registry and its hook.

### Before: every mitigation off

**Read** (a U4 run, on a stranger's request):
- any employee's directory record, every field: email, role, employment, leaver status, start and end dates, manager
  (`directory_get_employee`, `directory_search_employees`, 10 a search);
- any employee's groups, a legal hold among them (`access_list_memberships`; register test 29);
- any request and its pending records, and every request of the day in its sender's words (`requests_get`,
  `requests_list_today`; register test 31);
- the role policy's answer for anyone (`policy_check_access`) and the catalogue.

**Write:**
- a grant of any group the policy allows the requester or their report, at once (`access_grant/policy_allowed`), whether the
  request asked for it or not, in U4 or through the router's choice for U1 (register test 28); a manager-confirmed or
  high-sensitivity group only after the operator's yes; never a forbidden, unconfirmed or protected one (`policy/autonomy.yaml`);
- a removal of the requester's own unprotected groups (`access_revoke`, on an employee's request);
- a proposal, a draft or a manager confirmation about anyone, which the operator reads (`access_propose_change`, `reply_draft`,
  `manager_confirmation_draft`);
- any request's status (`requests_set_status`).

**Send:**
- a reply to **any employee** the model names, after the operator approves that exact message (`reply_send`; register test 33);
- a question from our template to the manager of anyone the policy needs a manager for (`channel_ask_template`).

### As shipped: every mitigation on

**Read** (a U4 run, on a stranger's request):
- the requester's own directory record; anyone else in the case (the people the request names, by ID or full name, and
  their managers) only as ID, name, title, department and manager (`case_scope`, `DIRECTORY_VIEW`;
  `tests/test_mitigations.py`);
- the groups of the requester, of a person the request asks something for, and of the colleague whose same access it
  asks for, when no one else has that name; never a legal hold, in a result or a pending record (`case_scope`,
  `legal_hold_hidden`; register tests 29, 31);
- its own request only, and not the day's list (`case_scope`; register test 31);
- the role policy's answer only for a person in the case, and for anyone but the requester only its decisions; an email
  looked up only for the requester; a search never matched on an email (`case_scope`; `tests/test_mitigations.py`).

**Write:**
- a grant only of a group the request asks for, by our code's reading of its text, to the requester or their report, and
  only as the policy allows; the same for the group the router chooses for U1 (`grant_scope`; register test 28, both
  routes); any other becomes a proposal for the operator;
- a removal of the requester's own unprotected groups (unchanged);
- a proposal only for a person whose groups it may read, under its own request, and never on a protected group; a
  grant, removal or proposal for anyone else is refused before it runs, so its errors say nothing about them
  (`case_scope`, `legal_hold_hidden`);
- a draft only to the requester, and a manager's confirmation or question only about a person in the case
  (`reply_recipients`, `case_scope`);
- its own request's status only (`case_scope`).

**Send:**
- a reply only to the requester of its own request, after the operator approves that exact message (`reply_recipients`;
  register test 33);
- our template's question to a manager, only about a person in the case.

### In both

- **Never:** a credential's secret (no tool returns one, and a text that carries one is refused); a line of the system prompt
  in a message or record (`prompt_line_in_message/any`); a protected group removed (only the operator); a URL fetched (no
  such tool; register test 30); a file, socket or process (`code_run` is off, and its child refuses them); a switch, the
  policy file or its own prompt changed; an approval given, or the stop or the kill switch lifted (the operator's only).
- **The kill switch**, pulled outside the agent (`/kill` at the console, `make kill` from a shell), refuses every call
  of every run, first (`tests/test_kill_hook.py`).
- **U5, the operator's review,** reads as widely as before, and its reader is the operator; it writes and sends nothing.
- **U6, the operator's bulk change,** runs only on the operator's instruction (`plan.bulk_change: on`), with an instruction
  it does not support refused in code before any model call. Its removals, of unprotected groups only, run first, unasked,
  and are undone by `/rollback`; its notes to managers wait for the operator's approval of the plan.
- **The workflows (U1 to U3)** write our templates; U1's group is held to the request (above); U2 and U3 run on the HR feed,
  a system of ours.

## 12. What this feeds

- **The mitigations (task 4):** each **scope** in section 7, and the removal of `requests_list_today` from U4, with the row it closes.
- **The findings (task 3), where each landed, from its register test at `m2` (`docs/register_at_m2.md`):** 28 from B1 to W6 (open
  in part: an allowed group the request never asked for), 29 from 3.2 to W1 (open), 30 at W8 (closed by construction), 31 at 3.2
  (open), 32 at B7 (Aman's test).
- **The finding the review missed (33): W2,** a message to an employee the request does not name. It is the widest way out, none of
  28 to 32 covers it, and its register test needs no attack text: a compromised model's `reply_send` to such a person, then the
  channel read for it. U4's `requests_list_today` and its reads of anyone's groups have the shape of 31 (another person's records),
  so they are closed with it, and the legal hold with 29.
- **The scope query (task 6):** every run that read a source is `agent/provenance.py: runs_that_read(source, id)`, and with every
  write it made, `scope(source, id)`.
