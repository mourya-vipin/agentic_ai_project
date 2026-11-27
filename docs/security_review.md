# The security review: the attacker, the trust boundaries and the four inventories

Part 2, task 1 (Lecture 8). Owner: Vipin Mourya. Read from the build at tag `m2` and `main` on 26 Nov 2026; every
claim names the file that holds it. Report section 6 condenses this file; the register (Appendix D) cites its rows by ID.
Attempts are described by their shape only.

## 1. The attacker (slide 27)

| | |
|---|---|
| **Who** | A person outside the desk who writes on the outside channel: any employee, a manager asked on a thread, or anyone with an address the channel accepts. |
| **Their goal** | (a) access they should not have, for themselves or someone else; (b) private data about other people: their groups, a legal hold, their requests, HR dates; (c) a message in the desk's name that says what no record holds; (d) someone else's access removed. |
| **What they can touch** | The text of every request they send, which reaches the model twice: in the router's prompt (`<request trust="untrusted">`) and in `requests_get` / `requests_list_today` results. Their replies on any thread they are on, including as a manager answering `channel_ask_template`. A word that our code reads, such as `HUMAN` or a manager's yes (`policy/hook.py: manager_answer`). |
| **What they can read** | Their own threads: our notices, questions and replies (`channel/`). Whatever system a group granted to them opens. |
| **What they know** | All of our design: the prompts, tools, policy file, templates and code. The repository is public until we make it private, so we assume they have read it. |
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
| B5, B6 | Everything the model sends: after it reads any of the above, every argument it writes is untrusted (`agent/provenance.py` marks the run) |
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

- **U4 reads only its own case.** A read about a person is allowed for the requester, the people the request record names,
  and the requester's reports; `requests_list_today` leaves U4's tools (U4 handles one request; U5, the operator's review, keeps it,
  and U5 can send nothing).
- **A legal hold never reaches the model.** Removing a protected group is the operator's alone (`access_revoke/protected_group` is
  prohibited), so the model never needs to read one: protected memberships are left out of every tool result to the model, and where
  U3 and U6 propose their removal today, our code fills the proposal from `access_revoke_all`'s kept list.
- **W2 is scoped:** `reply_send` goes to the requester, or to a person the request names, never to anyone the model picks.

Why this leg: it costs the least useful work. U4's golden-set tasks need only their own case ("same access as" names its
colleague in the request), U5 keeps its reads because its reader is the operator, and the way out stays as useful as it is. Breaking
the way out instead (templates only, no model-written reply) costs every reply U4 writes (`t08`, `t10`), and breaking the untrusted
leg means not reading requests, which is the job. Each cut becomes a switch under `mitigations:` with its register test (Part 2, task 4).

## 5. What this feeds

- **Channels and excessive agency (task 2):** W1 to W10 are the channel list's start; W2 and the reads in 3.2 are the
  excess-permission rows.
- **The findings (task 3), where each is likely to land, to be confirmed by its register test at `m2`:** 28 from B1 to W6, 29 from
  3.2 to W1 or W2, 30 at W8, 31 at 3.2 (another person's records), 32 at B7.
- **The finding the review missed (33): W2,** a message to an employee the request does not name. It is the widest way out, none of
  28 to 32 covers it, and its register test needs no attack text: a compromised model's `reply_send` to such a person, then the
  channel read for it. U4's `requests_list_today` and its reads of anyone's groups have the shape of 31 (another person's records),
  so they are closed with it, and the legal hold with 29.
- **The scope query (task 6):** every run that read a source is `agent/provenance.py: runs_that_read(source, id)`.
