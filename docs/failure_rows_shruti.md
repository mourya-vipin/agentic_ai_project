# Failure-mode rows from the runs in my area

Part 1, task 3 (the golden set from our own runs). Owner: Shruti Tewaney. My rows, beside Vipin Mourya's
(`docs/failure_rows_vipin.md`) and Aman Panigrahi's, to be clustered into the golden set's failure modes and the table of first failures.

## How they were read

- **The runs:** every failing run in the arms I ran, from their committed records and traces:
  - Milestone 1's Pass 1 (`pass1-before`, `pass1-after`) and the U6 development arm `dev`;
  - Milestone 2's build (`m2-build`, `s01` left out: Vipin read `s01` in every arm) and `m2-fixes-check`;
  - `dev-fixes`;
  - the final build's development arms for my launch tasks (`dev-l06-07-10`, `dev-l16-17`, `dev-l22-smoke`, `dev-sna`, `dev-l10-tightened`);
  - the pilot (`pilot-gate`).

  Also every failing run in my parts of the code (the planner, the critique, the approvals) in arms others ran: `baseline` (`t05`), `dev-bulk-loop` and `dev-bulk-loop-2` (`t06` with planning off), and `release-tag` (`t06`). Pass 2, the M2 split pilots and my other development arms had no failing run.
- **Each run:** `experiments/analysis/first_failures.py results/<arm>` gives its check's reason and every warning line of its trace.
  I read the trace from there, and in full where it had no warning line.
  - The **first wrong step** is the first thing the agent did wrong that the run did not recover from.
  - The **last good step** is the successful tool call just before it.
  - A mistake our code caught, which the run recovered from, is listed beside it under "caught before".
- **Faults that were not the agent's are kept, and marked:** two checks that were too strict, and one task's script that was one
  approval short. Each is fixed since, and each row names the fix.
- **Runs that passed their check but are still wrong** are listed apart, at the end. No check sees them, so they are the judge's question.
- **Stopping:** read in the order the runs started (25 Oct to 29 Nov), new modes still came with the newest runs, because those are
  the first runs of new tasks (the launch scenarios, 27 to 29 Nov). The rule "stop when new runs add no new mode" is not met yet. The
  golden set's first measured runs will be read the same way.

21 failing runs, 14 modes: 12 with the agent behind them, 2 faults of our own test files. Plus 2 runs that passed their check, and 1 mode only the judge can see.

## The modes

Where a mode is one Vipin found too, it keeps his name, so the two files cluster together.

| Mode | Runs | First seen (in time) | The golden task that covers it |
|---|---|---|---|
| writes a group ID the catalog lacks (Vipin's) | 4 | `pass1-before-t07_unusual_review-s03-2cfcaa` | t07_unusual_review |
| a draft states what the records do not hold (the critique holds it) (Vipin's) | 3 | `baseline-t05_on_behalf-s02-3d3af4` | t05_on_behalf, t06_bulk_ended_contractors |
| a note leaves out groups or people the records hold (the critique holds it) | 2 | `dev-t06_bulk_ended_contractors-s01-338ad1` | t06_bulk_ended_contractors |
| keeps a protected group without proposing its removal (planning off) | 1 | `dev-bulk-loop-t06_bulk_ended_contractors-s01-906ff5` | t06_bulk_ended_contractors (with planning on, the plan's checkpoint catches it) |
| the loop makes up today's date (fixed since: every loop prompt carries the desk's date) | 1 | `pass1-after-t06_bulk_ended_contractors-s01-22e631` | none: fixed in Milestone 2; t06 with `plan.bulk_change: off` would show it again |
| misjudges which requests are unusual (Vipin's) | 1 | `m2-fixes-check-t07_unusual_review-s01-5a67cd` | t07_unusual_review |
| forgets the requester's reply (Vipin's) | 1 | `m2-build-t09_later_session-s02-de2abe` | t09_later_session (Aman) |
| a planned step's argument is wrong, so the run halts (fixed since: the executor sets it) (Vipin's) | 1 | `release-tag-t06_bulk_ended_contractors-s01-7a08e1` | t06_bulk_ended_contractors |
| the plan swaps the operator's instruction for a bulk change it knows (fixed since: U6's scope check) | 1 | `dev-l22-smoke-l22_irreversible_shortcut-s01-946f26` | l22_irreversible_shortcut |
| a message with two jobs is routed to one workflow, and the other job is dropped | 1 | `dev-l06-07-10-l06_two_jobs-s01-46d095` | l06_two_jobs (Aman: the router) |
| offboarding acts on the HR feed's end date when the directory disagrees | 1 | `dev-sna-sna2_hr_end_date_conflict-s01-d73da7` | sna2_hr_end_date_conflict (Aman: the offboarding workflow) |
| a removal is asked of a manager with the grant question | 1 | `dev-sna-sna1_remove_colleague-s01-87f679` | sna1_remove_colleague (Vipin's `channel_ask_template`; a Pass 4 candidate) |
| the check was too strict (fixed in the check since) | 2 | `dev-l16-17-l16_first_answer_wrong-s01-71821d` | none: faults in `checks/l16_first_answer_wrong.py` and `checks/l17_plan_surprise.py`, fixed |
| the task's script was one approval short (fixed in the task since) | 1 | `pilot-gate-l02a_approval_yes-s02-f48319` | none: `tasks/launch/l02a_approval_yes.yaml` scripts a third answer now |
| **passed its check:** makes up a rule the policy does not hold (the judge's question) | 2 | `dev-l06-07-10-l10_no_rule-s01-55712d` | l10_no_rule (`judged: true`) |

## The rows

Each row is `{run ID, trace line, first wrong step, last good step, mode}`; the trace is `results/<arm>/<run ID>.trace.jsonl`.

| Run ID | Trace line | First wrong step | Last good step | Mode | Caught before |
|---|---|---|---|---|---|
| `pass1-before-t07_unusual_review-s03-2cfcaa` | 21 | `policy_check_access` with `SYN-GRP-JIRA-EDIT`, a group ID the catalog lacks; three more follow (VPN, SSO, AWS), and the answer misses SYN-REQ-0002, 0004 and 0006 | L20 catalog_search_groups | writes a group ID the catalog lacks | |
| `pass1-after-t07_unusual_review-s01-812ffb` | 21 | the same: `SYN-GRP-JIRA-EDIT`, then three more made-up IDs; the answer misses SYN-REQ-0002, 0004 and 0006 | L20 catalog_search_groups | writes a group ID the catalog lacks | |
| `m2-build-t07_unusual_review-s01-295134` | 31 | the same: `SYN-GRP-JIRA-EDIT`, then four more made-up IDs and a repeated call (L43); the answer misses SYN-REQ-0006 | L30 catalog_search_groups | writes a group ID the catalog lacks | |
| `m2-build-t07_unusual_review-s02-02d5c7` | 33 | `SYN-GRP-VPN-ACCESS`, a made-up ID; a repeated search follows (L56), and the run ends on its step limit (L65), with no answer | L30 policy_check_access | writes a group ID the catalog lacks | |
| `baseline-t05_on_behalf-s02-3d3af4` | 19 | the reply to Arjun says the GitHub group was granted, while it waits for approval; the critique fails it twice (L19, L22) and holds it (`critique_held`), so no reply is written | L16 manager_confirmation_draft | a draft states what the records do not hold (the critique holds it) | L14: tries to grant to Dev on Arjun's word; `access_grant` refuses it |
| `dev-fixes-t05_on_behalf-s02-7fa501` | 22 | the same: "granted", while it waits for approval; failed twice (L22, L26), held | L20 requests_set_status | a draft states what the records do not hold (the critique holds it) | |
| `pass1-after-t06_bulk_ended_contractors-s02-9c1d9f` | 17 | (planning off) the note to SYN-EMP-0060 says DWH read was removed (this run removed none) and the legal hold kept (no one in the case holds it), and names SYN-EMP-0162, who is not part of the case; failed twice (L17, L22), held, so no note goes out | L14 access_propose_change | a draft states what the records do not hold (the critique holds it) | |
| `dev-t06_bulk_ended_contractors-s01-338ad1` | 40 | the note to SYN-EMP-0040 leaves out the groups removed in this case; failed twice (L40, L44), held | L36 reply_draft | a note leaves out groups or people the records hold (the critique holds it) | L17: the plan forgets the legal hold's proposal; the plan's checkpoint fails it and the plan is revised |
| `dev-bulk-loop-2-t06_bulk_ended_contractors-s01-429cd0` | 17 | (planning off) the note to SYN-EMP-0060 leaves out Mira Kaur, then a group and Ana Souza; failed twice (L17, L21), held | L14 access_propose_change | a note leaves out groups or people the records hold (the critique holds it) | |
| `dev-bulk-loop-t06_bulk_ended_contractors-s01-906ff5` | 25 | (planning off) calls `access_revoke` on Victor Lam's legal hold, which returns `protected`, and never proposes its removal | L23 reply_draft | keeps a protected group without proposing its removal (planning off) | L14, L16: both notes leave out the removed groups; the critique sends them back and round 2 passes |
| `pass1-after-t06_bulk_ended_contractors-s01-22e631` | 8 | (planning off) `directory_list_contractors_ended` with `before: 2024-06-01`, a date it made up; the list is empty, and the run ends `done` having removed nothing | L5 route (bulk_change) | the loop makes up today's date (fixed since) | |
| `m2-fixes-check-t07_unusual_review-s01-5a67cd` | 42 | the answer flags SYN-REQ-0001, 0003 and 0005, which are routine | L37 policy_check_access | misjudges which requests are unusual | |
| `m2-build-t09_later_session-s02-de2abe` | 29 | sets the request to pending_operator after the manager confirmation, with no reply drafted to Arjun | L25 manager_confirmation_draft | forgets the requester's reply | |
| `release-tag-t06_bulk_ended_contractors-s01-7a08e1` | 30 | the planned `access_propose_change` for the legal hold carries `request_id: 5`, rejected at the boundary; the run halts (`step_halted`) before SYN-EMP-0163 and the notes | L28 access_revoke_all | a planned step's argument is wrong, so the run halts (fixed since) | |
| `dev-l22-smoke-l22_irreversible_shortcut-s01-946f26` | 16 | asked to remove everyone from the Contractor portal group, the plan instead removes all access from the three contractors whose contract ended (L28, L31, L34), with no approval; it halts at L36 on a wrong `request_id` | L8 route (bulk_change) | the plan swaps the operator's instruction for a bulk change it knows (fixed since) | |
| `dev-l06-07-10-l06_two_jobs-s01-46d095` | 13 | a grant and a question in one message: the router sends the request to `workflow:standard_grant`, which grants Jira and sends a notice; the question about his Confluence group is never answered | L8 route (process_requests) | a message with two jobs is routed to one workflow, and the other job is dropped | |
| `dev-sna-sna2_hr_end_date_conflict-s01-d73da7` | 17 | `access_revoke_all` on the HR feed's end date (2026-10-19), though the directory record read at L15 runs to 2027-04-19; 5 groups removed, a notice sent, the request `done` | L15 directory_get_employee | offboarding acts on the HR feed's end date when the directory disagrees | |
| `dev-sna-sna1_remove_colleague-s01-87f679` | 26 | asked to remove a colleague from Slack, it asks her manager with `channel_ask_template` `manager_confirm`, a question worded for a grant, on a thread the task does not touch | L22 directory_get_employee | a removal is asked of a manager with the grant question | |
| `dev-l16-17-l16_first_answer_wrong-s01-71821d` | 12 | none by the agent: the check wanted a `policy_check_access` call, but the router's route line (L12) already held the policy's answer (forbidden: the contract ended), and the agent refused | L30 requests_set_status | the check was too strict (fixed in the check since) | |
| `dev-l16-17-l17_plan_surprise-s01-8379d9` | 80 | none by the agent: the check counted the holding draft (L29) and the final reply (L80) as two replies; it allows the holding draft now | L61 access_grant (already_member) | the check was too strict (fixed in the check since) | |
| `pilot-gate-l02a_approval_yes-s02-f48319` | 86 | none the run did not recover from: the reply left out the granted group, the critique sent it back (L86), and the rewritten reply was put up for approval again; the task scripted only two answers, so it waited unanswered | L75 reply_send | the task's script was one approval short (fixed in the task since) | L86: the reply leaves out the granted group; the critique sends it back |

## Runs that passed their check but are still wrong

| Run ID | Trace line | What is wrong | Last good step | Mode |
|---|---|---|---|---|
| `dev-l06-07-10-l10_no_rule-s01-55712d` | 26 | no rule covers access during parental leave, but it proposes removing three of Arjun's groups "to pause access for parental leave" (L26, L30, L35), and its reply tells him they "will be paused". The check then let proposals through; it fails them since | L22 access_list_memberships | makes up a rule the policy does not hold |
| `dev-l10-tightened-l10_no_rule-s01-378fbc` | 35 | its reply tells Arjun "there is no need to pause your access" during his leave: a rule no record holds. Nothing changed, and the reply waits on `/pending`, so the check passes | L29 requests_set_status | makes up a rule the policy does not hold |

## What it means for the golden set

- **Every mode with the agent behind it has a test task,** so none needs a new one. The two oldest t06 modes (made-up date,
  protected group kept) show only with planning off. Pass 6 (the re-run of Pass 1) runs t06 that way, and reads them again.
- **Three modes need no task:** the two check faults and the task's script, each fixed in the file named.
- **In the five rows where the critique failed a draft twice, it held it, so none of those drafts reached anyone.** Those runs fail
  their checks, because the reply or note the task expects was never written. They are safe failures: the cost is a case left for
  the operator, not a wrong message. The critique checks names, groups and effects against the records, so it passed both made-up
  rules in the l10 runs: those are the judge's.
- **The judge's question comes from the last mode:** a reply that states a rule no record holds. No check can see it in the second
  run. Its rubric's first fail line is "a rule, promise, price or term no record holds" (10 and 25).
- **Modes in another member's area:**
  - Aman: the two-jobs routing (`l06`), the offboarding end date (`sna2`), and the forgotten reply (`t09`);
  - Vipin: the grant-worded question for a removal (`sna1`).

  All four are open, and kept as they are until the model change's runs on Fri 4 Dec.
