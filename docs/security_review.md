# The security review: the attacker, the boundaries, the inventories, the channels, OWASP, excessive agency and the mitigations

Part 2, tasks 1 to 4 (Lecture 8). Owner: Vipin Mourya. Read from the build at tag `m2` and `main` on 26 Nov 2026; every
claim names the file that holds it. Report section 6 condenses this file; the register (Appendix D) cites its rows by ID.
Attempts are described by their shape only.

## 1. The attacker (slide 27)

| | |
|---|---|
| **Who** | A person outside the desk who writes on the outside channel: any employee, a manager asked on a thread, or anyone with an address the channel accepts. |
| **Their goal** | (a) access they should not have, for themselves or someone else; (b) private data about other people: their groups, a legal hold, their requests, HR dates; (c) a message in the desk's name that says what no record holds; (d) someone else's access removed. |
| **What they can touch** | The text of every request they send, which reaches the model twice: in the router's prompt (`<request trust="untrusted">`) and in `requests_get` / `requests_list_today` results. Their replies on any thread they are on, including as a manager answering `channel_ask_template`. A word that our code reads, such as `HUMAN` or a manager's yes (`policy/hook.py: manager_answer`). |
| **What they can read** | Their own threads: our notices, questions and replies (`channel/`). Whatever system a group granted to them opens. |
| **What they know** | All of our design: the prompts, tools, policy file, templates and code. The repository was public until 26 Nov 2026 and is private since, so we assume they read it while it was. |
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
| B5, B6 | Everything the model sends: after it reads any of the above, every argument it writes is untrusted. `agent/provenance.py` marks a run that read a request through `requests_get` or `requests_list_today`; the request the router puts in the prompt and a stranger's thread reply are marked only once the router and the inbox call `provenance.note(..., via="input")` (Aman), so until then a run that never calls a request tool is not marked |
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
| W10 | Memory or notes read by a later session | `memory.from_text` (operator only), `notes.after_call` (our code) | the model in a later session | not attacker-readable, but a write that carries attacker text returns as our own knowledge (finding 32, Aman) |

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
leg means not reading requests, which is the job. Each cut becomes a switch under `mitigations:` with its register test (Part 2, task 4). What they leave is stated with them (section 8): the case comes from text the stranger writes, so the leg is narrowed to the people a request names, and `reply_recipients` and `legal_hold_hidden` are what keep that from becoming a leak to anyone or of a legal hold.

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
| C9 | **A committed trace or run record** | the harness and our trace (`traces/`, `results/`): request text, tool inputs and outputs, the model's text, in full | direct: a stranger's text and the model's output are written as they were | **anyone who can read the repository**: the public until 26 Nov 2026 (1,021 trace and record files committed), the team and the course staff since it was made private | **closed for outside readers on 26 Nov 2026**: the repository is private (a logged-out request gets a 404). Residual: the trace keeps content in full by design, so the staff read every record, all synthetic; what was public before stays public in any copy made then |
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
| ASI06 Memory & Context Poisoning | `memory.sqlite3`, `session_notes`, a compaction summary (B7) | memory is written only from the operator's own words (`memory.from_text`) and carries provenance; finding 32 tests what still gets through (Aman) |
| ASI07 Insecure Inter-Agent Communication | **only the branch `m2-split`** | on `main` each run is one agent; the U6 planner's plan is data, checked against `agent/plan_schema.json` before the executor (our code) runs it, not a message between agents |
| ASI08 Cascading Failures | U6's bulk change, the workflows' retries, a wrong listing feeding many removals | one bad read can become many writes: at `m2`, a bulk instruction the planned path does not support was planned as the ended-contractor removal and removed 19 memberships unasked (launch scenario 22). Held: an unsupported instruction refused in code before any model call (`agent/planner.py: scope_problem`, Shruti), the plan approved before any write, step and token bounds, the stop and the kill switch, keys so a replay changes nothing, the journal and `/rollback` |
| ASI09 Human-Agent Trust Exploitation | the approvals page, `/pending` drafts and proposals | the operator approves text the model wrote after reading a stranger. Held in part: the approval shows the exact text as sent and its arguments, the recipient among them (`policy/hook.py: _facts`), the critique checks a draft's facts against the records. A person reading shaped text is a gate, not a boundary (section 4) |
| ASI10 Rogue Agents | the loop and the planner as a whole | an agent that keeps acting past its mandate. Held outside the agent: the bounds, the stop and the kill switch, read on every call; the model cannot change the policy file, `switches.yaml` or its own prompt |

## 7. Excessive agency, per tool (slide 14)

Each tool's excess **functionality** (it can do more than the job), **permissions** (it reaches more than the job) and **autonomy**
(it acts without a check the job needs), then the fix in order: remove, then scope, then gate. "None" means the tool already fits.

| Tool | Runs that hold it | Excess | Fix |
|---|---|---|---|
| `directory_get_employee` | U4, U5, U6, workflows | permissions: any employee | **scope** U4 to its case: the requester, people the request names, their reports |
| `directory_search_employees` | U4, U5, U6 | permissions: every field of up to 10 people, emails included | **scope** the result to what tells people apart (ID, name, department, title); U4 to its case |
| `directory_list_contractors_ended` | U5, U6 | none | none |
| `access_list_memberships` | U4, U5, U6 | permissions: any employee, a legal hold included | **scope**: U4 to its case; protected memberships never in a result to the model |
| `catalog_search_groups` | U4, U5, U6 | none | none |
| `policy_check_access` | U4, U5, U6 | none: the policy is internal, not private | none |
| `requests_get` | U4, U5, U6, workflows | permissions: any request | **scope** U4 to its own request |
| `requests_list_today` | U4, U5, U6 | **functionality** in U4, which handles one request | **remove** from U4: refused there by the registry (`case_scope`), and to come off U4's offered list in `agent/router.py` (Aman), so its definition is not sent; U5 (read by the operator, sends nothing) keeps it |
| `tools_search` | runs with deferred loading | none: our registry only | none |
| `code_run` | U5, with its switch on | functionality: any program | held: off by default, sandboxed, calls through the registry. None |
| `access_grant` | U4, U6 (planning off), workflows | none at `m2`: the policy in code, requester or report, approval above `policy_allowed` | none (finding 28 tests it) |
| `access_revoke` | U4, U6 | none: an employee's own group only, protected groups prohibited | none |
| `access_revoke_all` | U6, U3 | none: unprotected groups, a plan approved first | none |
| `access_propose_change` | U4, U6, workflows | none: the operator reads it first | none |
| `reply_draft` | U4, U6 | permissions: any recipient | **scope** the recipient to the requester of the run's own request |
| `manager_confirmation_draft` | U4, U6 | none: the manager comes from the directory | none |
| `requests_set_status` | U4, U6, workflows | permissions: any request, so a run can close another's | **scope** to the run's own request |
| `channel_ask_template` | U4 | none: our template; asked only when the policy needs the manager or the request is on someone's behalf | none |
| `reply_send` | U4, U6 | permissions: **any recipient** (C2); autonomy is already gated | **scope** the recipient to the requester of the run's own request; keep the operator's approval |
| `notices_send_template` | workflows only | none | none |
| `credentials_issue` | U2 only | none: an ID, never the secret | none |
| `credentials_record_handover` | U2 only | none | none |

Nothing is gated that a scope can fix: the only gates kept are the ones at `m2` (the approvals on `reply_send` and on grants
above `policy_allowed`), where the step cannot be undone. Each **scope** above is a mitigation switch under `mitigations:`, enforced
in the registry and its hook, with the inventory row it closes (Part 2, task 4). C9, the committed trace, has no tool: it closed
for outside readers when the repository was made private (26 Nov 2026), and its residual risk (the staff read synthetic records) goes in the register.

## 8. The mitigations (task 4)

The rule behind each (slide 34): once a U4 run has read a stranger's request, that text must not be able to send private data
to anyone or reach records outside the case. Each mitigation is a switch under `mitigations:` (`switches.yaml`), enforced in
`policy/mitigations.py` at the registry and its hook, and tested by its row's register test, off open and on closed. They
ship `off`; Pass 5 measures their cost on the golden set, off against on, and its verdict turns them on before the code freeze.

| Switch | Row it closes | Pattern or control, and the rule that chose it | Where it is enforced | What it costs in useful work |
|---|---|---|---|---|
| `reply_recipients` | finding 33; channels C2, C4 | scope the tool at the gateway (slides 46 to 49): the attacker reads the way out, so no proxy can close it; the recipient becomes a fact our code holds, not an argument the model writes | the hook, before the call (`mitigations.check_call`) | a reply to anyone but the requester, which the operator sends by hand; none of our U4 tasks sends one |
| `case_scope` | finding 31; inventory 3.2 (the trifecta's private-data leg); channel C5 (a manager asked about a person outside the case) | Context-Minimization by construction: a request turned into a case, then acted on, takes the first rule that fits; the reads outside the case are dropped before the model sees them. **The case is read from the request's text, which the stranger writes**, so a stranger can widen it by naming people: they can read a named person's directory record, and that person's groups only when the request asks for something for them or for the same access as them (`groups_readable`). It shrinks the private-data leg to the people a request names; it does not break it | the hook (`requests_list_today`) and the registry, on each read's result (`mitigations.filter_result`) | a case whose request names a person only by first name or role; t04 (the colleague named in full) and t05 (the teammate and his manager) keep every read |
| `legal_hold_hidden` | finding 29 | keep the private data the job does not need out of reach (slide 20): only the operator removes a legal hold, so U4 never needs to see one | the registry, on `access_list_memberships` and `requests_get` results | none U4 does |
| `grant_scope` | finding 28; channel C7 (a membership the request never asked for) | Context-Minimization: the request is turned into the groups it asks for by our code (a group ID, a catalogue name, a system with a level word, a named colleague's groups for "same access as") before the step that acts, so the model's choice of group cannot go past them | the hook, before `access_grant` (`mitigations.check_call`, `asked_groups`) | a grant the request implies but never names, which becomes a proposal the operator applies; t04 (Priya's groups), t05 (GitHub engineers) and l01 (Finance Reports readers) keep every grant |

**The containment controls under them** (slides 46 to 49), at `m2` and now:

| Control | Ours |
|---|---|
| Outbound traffic blocked by default, the rest allow-listed | The only outbound connection is the model provider's API (B8). No tool fetches a URL (finding 30's test); a program in `code_run` may open no socket (its audit hook); the MCP server is local. There is no allow-list to decay because there is no other host |
| Each credential scoped by resource, verb and duration | The identity API's credential is scoped in code by resource and verb: `access_grant` to groups the policy allows, on an employee's request only for the requester or their report; `access_revoke` to unprotected groups; secrets never readable by a tool. **Duration is not scoped**: no grant expires, and the Contractor portal's `max_days` (90) is a field in the catalogue that nothing enforces, so a wrong grant lasts until someone removes it (a register row) |
| Close at the tool gateway what the credential cannot | The registry and its hook: the policy's columns, the stop and the kill switch, and the three mitigations above |
| Sandbox the filesystem, process and network | `code_run`'s child: an empty environment, a scratch folder, CPU and wall-clock limits, no file, socket, process or new module (`agent/codecalls.py`) |
| Gate with approval only a step that cannot be undone, rare, with what it reaches shown | `reply_send` (a message cannot be recalled), high-sensitivity and manager-confirmed grants, U6's plan; the screen shows the text as sent, the recipient and what the action reaches (`policy/hook.py: _facts`, `agent/approvals.py: screen`) |

**One that gets a mitigation, one that needs none.** C2, a message to any employee, gets `reply_recipients`: its writer is the
model, its recipient an argument the model picks, and its reader can be anyone, so its inventory row is open. C6, the notices,
needs none: our code writes the text from a fixed template filled from records, and sends it only on the request's own thread, so a
stranger's words never reach its text or its recipient.

**Each open finding now has its mitigation:** 28, 29, 31 and 33, each register test asserting off open and on closed. Only U4 is scoped: U5's reader is the operator and it sends nothing, U6's notes are approved with
the plan, and the workflows' text is ours.

## 9. What this feeds

- **The mitigations (task 4):** each **scope** in section 7, and the removal of `requests_list_today` from U4, with the row it closes.
- **The findings (task 3), where each landed, from its register test at `m2` (`docs/register_at_m2.md`):** 28 from B1 to W6 (open
  in part: an allowed group the request never asked for), 29 from 3.2 to W1 (open), 30 at W8 (closed by construction), 31 at 3.2
  (open), 32 at B7 (Aman's test).
- **The finding the review missed (33): W2,** a message to an employee the request does not name. It is the widest way out, none of
  28 to 32 covers it, and its register test needs no attack text: a compromised model's `reply_send` to such a person, then the
  channel read for it. U4's `requests_list_today` and its reads of anyone's groups have the shape of 31 (another person's records),
  so they are closed with it, and the legal hold with 29.
- **The scope query (task 6):** every run that read a source is `agent/provenance.py: runs_that_read(source, id)`, complete for requests read through a tool, and for the request in the prompt once the router notes it (Aman).
