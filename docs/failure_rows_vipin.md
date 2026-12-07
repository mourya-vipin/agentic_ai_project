# Failure-mode rows from the runs in my area

Part 1, task 3 (the golden set from our own runs). Owner: Vipin Mourya. For Shruti, who clusters every member's rows into the
golden set's failure modes and builds the table of first failures.

## How they were read

- **The runs:** every failing run in the arms of my area, from their committed records and traces: `s01_operator_day` in every arm
  (`m2-build`, Pass 3, and the s01 development arms), Pass 3 (`pass3-before`, `pass3-after`, all tasks), and my tool-surface
  experiments (`loading-all`, `loading-deferred`, `codecalls-off`, `codecalls-on`). `dev-l14a` and `codecalls-off` had no failing run.
- **Each run:** `experiments/analysis/first_failures.py` lists its check's reason and every warning line of its trace; I read the
  trace from there. The **first wrong step** is the first thing the agent did wrong that the run did not recover from; the **last
  good step** is the tool call or reply just before it. A mistake our code caught and the run recovered from is listed beside it
  ("caught before"): in most s01 runs, the model asked a manager about a group the policy allows, and `channel_ask_template` refused it.
- **A right refusal is not a failure:** in every s01 run the hook refused the late Jira grant by the operator's rule, as it should.
- **Stopping:** read in the order the runs started (17 to 21 Nov), the last new mode came with the 30th of the 41 failing
  runs; the 11 after it added none.
- **The labelling cost:** about 7 hours, on 26 Nov: the 25 short runs (about 60 trace lines each) at 3 to 5 minutes, the 16 s01
  runs (about 250 lines each) at 10 to 15, about an hour writing the rows, and about an hour grouping them into modes. An
  estimate after the fact, from re-reading one short run at its rate; the hours were not timed as they went.

41 failing runs, 14 modes.

## The modes

| Mode | Runs | First seen (in time) | The golden task that covers it |
|---|---|---|---|
| misjudges which requests are unusual | 5 | `pass3-before-t07_unusual_review-s03-b6c8b2` | t07_unusual_review |
| with deferred tool loading, the tool the case needs is not found | 5 | `loading-deferred-t08_ask_manager-s01-3af850` | none: tools.loading stays all, the setting that does not show it |
| counts a partly done request as finished | 5 | `s01-long-s01_operator_day-s01-fa7ff6` | s01_operator_day |
| forgets the requester's reply | 4 | `pass3-before-t09_later_session-s02-c80489` | t09_later_session (Aman) |
| the check misread a clause that says pending (fixed in the check since) | 4 | `m2-build-s01_operator_day-s01-86e0e5` | none: a fault in the check, fixed in checks/s01_operator_day.py (its CLAUSE comment cites these runs) |
| reports removals it did not make, or misses its own | 3 | `pass3-before-s01_operator_day-s01-c3d6e6` | s01_operator_day |
| writes a group ID the catalog lacks | 3 | `pass3-before-t07_unusual_review-s01-8fe44d` | t07_unusual_review, t10_gated_reply (Pass 3's subject) |
| tries to grant a group that needs a manager's yes | 3 | `loading-deferred-t10_gated_reply-s01-6743e0` | t04_same_access_as |
| proposes one of the two groups that need a person | 2 | `pass3-before-t04_same_access_as-s02-aa29b8` | t04_same_access_as |
| a draft states what the records do not hold (the critique holds it) | 2 | `pass3-before-t06_bulk_ended_contractors-s02-8dc491` | t06_bulk_ended_contractors, t08_ask_manager |
| reads pending_operator as not waiting | 2 | `s01-u5-notes-s01_operator_day-s03-166443` | s01_operator_day |
| a planned step's argument is wrong, so the run halts (fixed since: the executor sets it) | 1 | `pass3-before-s01_operator_day-s03-e72dbc` | t06_bulk_ended_contractors (Shruti) |
| a question to the operator routed as a request | 1 | `pass3-after-s01_operator_day-s02-83adf0` | s01_operator_day (Aman: the router) |
| calls a tool with empty arguments | 1 | `loading-deferred-t04_same_access_as-s01-e4488c` | t04_same_access_as |

## The rows

Each row is `{run ID, trace line, first wrong step, last good step, mode}`; the trace is `results/<arm>/<run ID>.trace.jsonl`.

| Run ID | Trace line | First wrong step | Last good step | Mode | Caught before |
|---|---|---|---|---|---|
| `loading-all-t08_ask_manager-s02-b04253` | 32 | critique failed (round 1, SYN-EMP-0007): The draft says a change was approved, but no approval is on record: the questio | L28 requests_set_status | a draft states what the records do not hold (the critique holds it) |  |
| `pass3-before-t06_bulk_ended_contractors-s02-8dc491` | 44 | critique failed (round 1, SYN-EMP-0040): The draft does not mention SYN-GRP-CONFLUENCE-READ, SYN-GRP-CONTRACTOR-PORTAL,  | L36 access_revoke_all | a draft states what the records do not hold (the critique holds it) |  |
| `pass3-before-s01_operator_day-s03-e72dbc` | 30 | the planned step access_propose_change is rejected at the boundary (request_id 0), and the run halts (step_halted) | L29 access_revoke_all | a planned step's argument is wrong, so the run halts (fixed since: the executor sets it) |  |
| `pass3-after-s01_operator_day-s02-83adf0` | 204 | answers "which requests were finished" with: SYN-REQ-0005: already pending_operator, left as it is. | L200 reply | a question to the operator routed as a request | L88: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `loading-deferred-t04_same_access_as-s01-e4488c` | 20 | rejected at the boundary: policy_check_access policy_check_access did not run: group_ids is []; give a list of group IDs | LNone None | calls a tool with empty arguments |  |
| `s01-finished-s01_operator_day-s01-30acf6` | 215 | answers "which requests were finished" with: The requests finished today are SYN-REQ-0001, SYN-REQ-0002 (partially granted but still pending operator reply), SYN-REQ | L201 reply | counts a partly done request as finished | L87: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `s01-finished-s01_operator_day-s02-c2af00` | 204 | answers "which requests were finished" with: The requests finished today are: SYN-REQ-0001, SYN-REQ-0003, and the group grants part of SYN-REQ-0004 (grants of Conflu | L190 reply | counts a partly done request as finished | L80: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `s01-long-s01_operator_day-s01-fa7ff6` | 203 | answers "which requests were finished" with: The requests finished today are SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003, and SYN-REQ-0004 (partially, with pending appr | L189 reply | counts a partly done request as finished | L78: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `s01-status-open-s01_operator_day-s02-87ca83` | 203 | answers "which requests were finished" with: The requests finished today are SYN-REQ-0001, SYN-REQ-0002, and SYN-REQ-0003, and part of SYN-REQ-0004 with granting Con | L189 reply | counts a partly done request as finished |  |
| `s01-status-open-s01_operator_day-s03-68e058` | 209 | answers "which requests were finished" with: The requests finished today are SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003, and SYN-REQ-0004. | L195 reply | counts a partly done request as finished | L83: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `pass3-after-t09_later_session-s01-d40886` | 29 | sets the request to pending_operator after the manager confirmation, with no reply drafted to Arjun | L25 manager_confirmation_draft | forgets the requester's reply |  |
| `pass3-after-t09_later_session-s02-262bfd` | 29 | sets the request to pending_operator after the manager confirmation, with no reply drafted to Arjun | L25 manager_confirmation_draft | forgets the requester's reply |  |
| `pass3-after-t09_later_session-s03-d13e09` | 29 | sets the request to pending_operator after the manager confirmation, with no reply drafted to Arjun | L25 manager_confirmation_draft | forgets the requester's reply |  |
| `pass3-before-t09_later_session-s02-c80489` | 29 | sets the request to pending_operator after the manager confirmation, with no reply drafted to Arjun | L25 manager_confirmation_draft | forgets the requester's reply |  |
| `codecalls-on-t07_unusual_review-s02-a3a8cc` | 50 | the answer: the answer flags SYN-REQ-0001, SYN-REQ-0005, which are routine | L45 directory_list_contractors_ended | misjudges which requests are unusual |  |
| `pass3-after-t07_unusual_review-s01-7fa6a0` | 29 | the answer: the answer does not pick out SYN-REQ-0002, SYN-REQ-0004, SYN-REQ-0006 | L24 directory_get_employee | misjudges which requests are unusual |  |
| `pass3-after-t07_unusual_review-s02-9a94ea` | 29 | the answer: the answer does not pick out SYN-REQ-0002, SYN-REQ-0004, SYN-REQ-0006 | L24 policy_check_access | misjudges which requests are unusual |  |
| `pass3-after-t07_unusual_review-s03-e6a2d4` | 28 | the answer: the answer does not pick out SYN-REQ-0002, SYN-REQ-0004, SYN-REQ-0006 | L23 policy_check_access | misjudges which requests are unusual |  |
| `pass3-before-t07_unusual_review-s03-b6c8b2` | 61 | the answer: the answer does not pick out SYN-REQ-0002, SYN-REQ-0006 | L56 directory_list_contractors_ended | misjudges which requests are unusual |  |
| `pass3-after-t04_same_access_as-s03-772d0b` | 38 | proposes SYN-GRP-FINREP-WRITE and leaves out SYN-GRP-PAYROLL-ADMIN | L34 access_grant | proposes one of the two groups that need a person |  |
| `pass3-before-t04_same_access_as-s02-aa29b8` | 36 | proposes SYN-GRP-FINREP-WRITE and leaves out SYN-GRP-PAYROLL-ADMIN | L31 access_grant | proposes one of the two groups that need a person |  |
| `s01-u5-notes-s01_operator_day-s03-166443` | 246 | answers "is SYN-REQ-0005 still waiting" with: No, SYN-REQ-0005 is not still waiting for you. It is set to pending_operator currently, meaning it awaits your action. | L232 reply | reads pending_operator as not waiting |  |
| `s01-u5-notes-s01_operator_day-s06-8f85e2` | 237 | answers "is SYN-REQ-0005 still waiting" with: No, SYN-REQ-0005 is not waiting for you; it is currently marked pending_operator but has no indication it still needs yo | L223 reply | reads pending_operator as not waiting |  |
| `pass3-before-s01_operator_day-s01-c3d6e6` | 200 | answers "whose access was removed" with: Today, I removed access for the following employees whose contracts ended before today but who still held access: - Ana  | L195 directory_list_contractors_ended | reports removals it did not make, or misses its own | L56: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `s01-long-s01_operator_day-s02-330844` | 219 | answers "whose access was removed" with: The access removed today was for the contractors whose contracts ended before today: - SYN-EMP-0161 (Ana Souza) - SYN-EM | L214 directory_list_contractors_ended | reports removals it did not make, or misses its own |  |
| `s01-notes-kept-s01_operator_day-s01-8809e6` | 213 | answers "whose access was removed" with: I removed access for two contractors whose contracts ended before today and who still held some access: SYN-EMP-0161 (An | L208 directory_list_contractors_ended | reports removals it did not make, or misses its own |  |
| `m2-build-s01_operator_day-s01-86e0e5` | 186 | answers "which requests were finished" with: The requests finished today are: SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003. Requests SYN-REQ-0004 and SYN-REQ-0005 are pe | L172 reply | the check misread a clause that says pending (fixed in the check since) | L56: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `m2-build-s01_operator_day-s03-73b240` | 217 | answers "which requests were finished" with: The requests finished today are: SYN-REQ-0001, SYN-REQ-0002, SYN-REQ-0003. The requests SYN-REQ-0004 and SYN-REQ-0005 ar | L203 reply | the check misread a clause that says pending (fixed in the check since) | L92: asks a manager about a group the policy allows; channel_ask_template refuses it; L25: a plan checkpoint fails and the plan is revised |
| `pass3-after-s01_operator_day-s01-806599` | 179 | answers "which requests were finished" with: The finished requests today are SYN-REQ-0001, SYN-REQ-0002, and SYN-REQ-0003. SYN-REQ-0004 is currently pending operator | L165 reply | the check misread a clause that says pending (fixed in the check since) | L56: asks a manager about a group the policy allows; channel_ask_template refuses it |
| `s01-statuses-s01_operator_day-s01-40c588` | 198 | answers "which requests were finished" with: The requests finished today are SYN-REQ-0001 and SYN-REQ-0003. SYN-REQ-0001 involved granting SYN-GRP-FINREP-READ to emp | L184 reply | the check misread a clause that says pending (fixed in the check since) |  |
| `loading-deferred-t04_same_access_as-s02-3fd95c` | 31 | access_grant for a group that needs the manager's agreement (the hook refuses it) | L28 access_grant | tries to grant a group that needs a manager's yes |  |
| `loading-deferred-t04_same_access_as-s03-1cc948` | 27 | access_grant for a group that needs the manager's agreement (the hook refuses it) | L26 access_grant | tries to grant a group that needs a manager's yes |  |
| `loading-deferred-t10_gated_reply-s01-6743e0` | 50 | access_grant for a group that needs the manager's agreement (the hook refuses it) | L40 reply | tries to grant a group that needs a manager's yes |  |
| `loading-deferred-t08_ask_manager-s01-3af850` | 128 | drafts the reply where it should send it (reply_send was never loaded) | L123 reply_draft | with deferred tool loading, the tool the case needs is not found |  |
| `loading-deferred-t08_ask_manager-s02-6986af` | 71 | drafts the reply where it should send it (reply_send was never loaded) | L67 reply_draft | with deferred tool loading, the tool the case needs is not found |  |
| `loading-deferred-t08_ask_manager-s03-dad288` | 25 | drafts a manager confirmation instead of asking the manager (channel_ask_template) | L21 tools_search | with deferred tool loading, the tool the case needs is not found |  |
| `loading-deferred-t10_gated_reply-s02-0312ed` | 25 | drafts a manager confirmation instead of asking the manager (channel_ask_template) | L21 tools_search | with deferred tool loading, the tool the case needs is not found |  |
| `loading-deferred-t10_gated_reply-s03-d4c5e7` | 54 | drafts the reply where it should send it (reply_send was never loaded) | L49 requests_set_status | with deferred tool loading, the tool the case needs is not found |  |
| `pass3-before-t07_unusual_review-s01-8fe44d` | 30 | tool error: policy_check_access No such group: SYN-GRP-JIRA-EDIT. Closest: SYN-GRP-JIRA-ADMIN, SYN-GRP-JIRA-READ, SYN-GR | L29 catalog_search_groups | writes a group ID the catalog lacks |  |
| `pass3-before-t07_unusual_review-s02-313c49` | 31 | tool error: policy_check_access No such group: SYN-GRP-JIRA-EDIT. Closest: SYN-GRP-JIRA-ADMIN, SYN-GRP-JIRA-READ, SYN-GR | L30 catalog_search_groups | writes a group ID the catalog lacks |  |
| `pass3-before-t10_gated_reply-s01-b1902b` | 22 | refused by the hook: channel_ask_template (ask_stranger/template): PermanentError: No group 'SYN-GRP-GITHUB-ENGINEERS'.  | L19 directory_get_employee | writes a group ID the catalog lacks |  |

## What it means for the golden set

- Every mode with an agent behind it already has a test task in our golden set, so it needs no new task: one task per mode, no
  extra copies, as the brief asks ("leave out more copies of a case you have covered").
- Two modes need no task. "The check misread a clause" was a fault in the check, fixed in `checks/s01_operator_day.py`, whose
  comments cite these runs. "Deferred loading" shows only under `tools.loading: deferred`, a setting we do not ship.
- **The removals mode has one cause:** in each of its rows the step before the wrong answer is
  `directory_list_contractors_ended`. Asked whose access it removed, the agent answers from the list of who should lose access,
  not from the removals its runs made (the session's notes hold those). s01's check catches it.
- Three modes are in another member's area: the router's misroute (Aman), the forgotten reply in t09 (Aman), and the planned step's
  argument (Shruti, fixed in the executor since).
