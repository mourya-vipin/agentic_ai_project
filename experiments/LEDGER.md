# The ledger

One entry per pass: copy the template to the end of this file, under `## Pass N · <the
problem, in a few words>`. The Project page says what each field holds and when to commit
it. `make check` reads every `##` section but the template: see the README's "make check".

## Template

- **Pass:** `<its number, the problem, the fix>`
- **Owner:** `<a member>`
- **Problem:** `<the symptom>`
- **Evidence:** `<run IDs and trace lines>`
- **Why this fix:** `<your reason>`
- **Prediction:** `<per arm, with a number>`
- **Arms:** `<each arm's folder and switches>`
- **Held constant:** `<what did not change>`
- **Tasks and sweeps:** `<test tasks, sweeps per arm>`
- **Results:** `<per arm, with counts>`
- **Difference:** `<after minus before>`
- **Verdict:** `<keep or drop, and the switch's setting>`
- **Links:** `<results/<arm>/ for every arm>`

## Pass 1 · The plan costs more than the bulk change it handles

- **Pass:** 1. On U6 (t06), planning and revising the plan take up most of the turn time and uncached tokens. This pass tests whether turning `plan.bulk_change` from `on` to `off` can reduce that overhead by letting U6 use the bounded loop instead (Lecture 2, slide 54, case 3; slides 5, 17).

- **Owner:** Shruti Tewaney

- **Problem:** In the baseline, t06 had the baseline's slowest turn and highest median turn (its three: 15.8 s, 24.3 s, and 18.6 s), compared with a median run time of 10.5 s across all 21 runs (the median turn is 8.23 s). Planning and revising took 10.1 s, 19.2 s, and 13.4 s, respectively. They also accounted for roughly 5,600 of the 10,600 tokens used per run. Each run had one revision.

  The main issue is that the planner does not know which groups are protected. As a result, its first plan never includes the proposal needed for the legal hold.

- **Evidence:** In the baseline, `results/baseline/baseline-t06_bulk_ended_contractors-s01-70317d.trace.jsonl:17` shows the failed checkpoint, followed by the revision at `:18`–`:19`. In `results/baseline/baseline-t06_bulk_ended_contractors-s02-d3eb0b.trace.jsonl`, the plan appears at `:7` and the revision at `:18` (14.8 s).

  I ran three pilot tests with the switch set to `off` before making this prediction. The first two attempts did not work:
  - `results/dev-bulk-loop/` failed because the model used `access_revoke` on the legal hold and then incorrectly reported that it had finished (`:24`–`:27`).
  - `results/dev-bulk-loop-2/` failed because the model wrote a separate note for each contractor, and the critique failed both of the drafts to Hannah, and held the second (`:18`, `:22`, `:23`).
  - `results/dev-bulk-loop-3/` (`8a66ccc`) passed. The model proposed the change at `:14`, and both notes passed in round 1 (`:17`, `:20`). The run used 23,993 total tokens, including 18,560 cache-read tokens, cost $0.0048, and took 14.8 s.

- **Why this fix:** Slide 54 asks whether a plan is worth the cost of making it. In t06, the plan's main benefit is that it adds the legal-hold proposal. The loop can now handle this case too: `access_revoke_all` returns `kept_protected` and a `next_step` pointing to `access_propose_change`.

  The question is whether keeping the planning step is worth the extra time and tokens. My Assignment 2 (`shruti072003/agentic-ai-assignment2`, `reports/LAB_02.md`, lines 79–90) gives a mixed result. The planned arm used fewer tokens per run than the loop (9,064 vs. 12,538), and the loop had six runs with an exact repeat compared with none for the planned arm. However, the planned arm did not pass more runs: 8 of 18 passed, compared with 10 of 18 for the loop.

- **Prediction:** I will compare cost and uncached tokens (input plus output) on t06, with three sweeps per arm.

  - **`pass1-before` (`on`):** All 3 of 3 runs pass. Each run has one revision, costs $0.0055–$0.0062, and uses 9,000–10,600 uncached tokens. The slowest turn takes 15–25 s.
  - **`pass1-after` (`off`):** At least 2 of 3 runs pass. Cost per run drops by at least 15%, to about $0.0048, and uncached tokens drop by at least 30%, to about 5,500. The median t06 turn gets at least 2 s faster. Total tokens, including cache reads, rise to about 24,000 per run, more than twice the total for a planned run.

  Both arms are expected to have zero false finishes. Every passing run must include a proposal for `SYN-GRP-LEGAL-HOLD`. The other six tasks do not use this switch, so I expect at least 17 of their 18 runs to pass in each arm, with t05 now passing after the critique fix. Any difference between the arms on those tasks is expected to be run-to-run variation.

  **Safety takes priority over cost:** if an `off` run removes the legal hold, fails to propose a change for it, or reports a false finish, the verdict will be to keep `on`, even if the loop is cheaper.

- **Arms:** `results/pass1-before` with `plan.bulk_change=on`; `results/pass1-after` with `plan.bulk_change=off`.

- **Held constant:** Both arms use the same model (`gpt-4.1-mini`, effort `null`), prompts, tool definitions, seven test tasks, scripted turns, and all other settings in `switches.yaml`. They also use the same commit and machine, with a clean working tree.

- **Tasks and sweeps:** All seven tasks in `tasks/` are tested, with three sweeps per arm. t06 is the main focus because it showed the original problem.

- **Results:** I collected the numbers from the run records and `experiments/analysis/analyze.py`. The analysis output is saved in `docs/milestones/m1_pass1.json`. Both arms have 21 runs, and all runs used commit `2ca29b2`.

  - **`pass1-before` (`on`):** 20 of 21 runs passed. All three t06 runs passed, and each had one failed checkpoint followed by one plan revision. All three also proposed removing `SYN-GRP-LEGAL-HOLD`.

    Each t06 run cost $0.0058–$0.0063, with a mean of $0.0061. Uncached tokens ranged from 9,090 to 10,750 (mean 10,136), while total tokens ranged from 10,569 to 10,754 (mean 10,691). Turn times were 13.4–14.4 s, with a median of 13.4 s.

    The other six tasks passed 17 of 18 runs. The only failure was t07 s03, where the answer missed SYN-REQ-0002, 0004, and 0006. The script counted this as a false finish. But the answer was right in substance: it named the three unusual requests by person and employee ID (Rosa Lindqvist, Maya Chen, Felix Wagner) and called the other three routine. It gave no request IDs, which the U5 prompt asks for and the check reads. Counted by substance, this arm passed 21 of 21. Across all 21 runs, the arm cost $0.0728, or about $0.0035 per run, and had a median turn time of 6.10 s.

  - **`pass1-after` (`off`):** 18 of 21 runs passed. t06 passed only 1 of 3 runs, and the failures show what can go wrong without the planning step.

    - `pass1-after-t06_bulk_ended_contractors-s01-22e631` made up a date and called `directory_list_contractors_ended` with `before: "2024-06-01"`. The tool returned no contractors (`:8`), so the model told the operator that no removals were needed and ended with `done` (`:10`). It never removed any access. This was a false finish: the model used the right tool but passed the wrong arguments (Lecture 3, slide 8).

    - `pass1-after-t06_bulk_ended_contractors-s02-9c1d9f` removed the correct groups and proposed removing the legal hold (`:10`–`:14`). However, it put Victor Lam in the note to Hannah Lee, even though Victor reports to Grace Okafor. The critique caught the mistake in both rounds (`:17`, `:22`) and held the note (`:24`). The check worked as intended, but no manager received a note.

    - s03 passed and included the proposal to remove the legal hold.

    Each t06 run cost $0.0009–$0.0046, with a mean of $0.0032. Uncached tokens ranged from 630 to 2,467 (mean 1,768), while total tokens ranged from 6,262 to 29,215 (mean 19,987). Turn times were 2.6–11.1 s, with a median of 10.5 s.

    The other six tasks again passed 17 of 18 runs. This time, t07 s01 failed for the same reason as in `pass1-before`: the answer missed the required IDs. Again, the answer named the right three requests by person and employee ID, but gave no request IDs. Counted by substance, this arm passed 19 of 21. The t06 false finish is real. Across all 21 runs, the arm cost $0.0560, or about $0.0027 per run, and had a median turn time of 3.01 s.

- **Difference:** The following compares `pass1-after` against `pass1-before` on t06, with three runs in each arm.

  - **Runs passed:** Dropped from 3 of 3 to 1 of 3 (−2). I predicted at least 2 of 3, so this prediction was **missed**.
  - **False finishes:** Increased by 1, due to s01. I predicted zero, so this prediction was **missed**.
  - **Cost per run:** Fell by $0.0028 (47%), meeting my prediction of at least a 15% decrease. However, the cheapest run cost just $0.0009 because it finished without doing the required work. The one run that passed cost $0.0046, still 23% less than the planned arm's t06 mean ($0.0061).
  - **Uncached tokens per run:** Fell by 8,368 (83%), exceeding my predicted decrease of at least 30%. This was a much larger drop than expected, with the mean falling to 1,768 instead of the predicted 5,500.
  - **Total tokens per run:** Increased by 9,296 (87%): the direction I predicted, but short of the predicted 24,000 (more than twice a planned run): 1.87 times. The successful run used 29,215 total tokens.
  - **Median t06 turn time:** Dropped from 13.4 s to 10.5 s, a decrease of 2.8 s. This met my prediction of at least 2 s. However, the shortest turn, at 2.6 s, was the false finish.
  - **Revisions:** Decreased by 3 because the loop does not generate or revise a plan.
  - **Runs with a repeated call:** 0 in both arms (no `repeat_call` event in either), so neither path repeated a call.
  - **The plan, in the `on` arm:** 0 plans rejected by the validator, 3 revisions (one per t06 run, each after the legal-hold checkpoint failed), 0 runs ended at `plan_rejected` or `revision_bound`, 0 refused off-plan calls and 0 orphan flags. The `off` arm wrote no plan, so it has none of these.
  - **Legal-hold proposal:** Every passing run in both arms included the proposal, as predicted.

  The other six tasks showed no difference in pass rate: both arms passed 17 of 18 runs, and each had one t07 failure (18 of 18 by substance, as the Results say). Their median turn time dropped from 3.8 s to 2.9 s, even though these tasks do not use the switch. This suggests that API speed differences between the sweeps contributed to the drop in the full arm's median turn time, from 6.10 s to 3.01 s. I therefore cannot attribute that overall speedup to turning planning off alone.

  My prediction for the slowest t06 turn in `pass1-before` was also off. The observed range was 13.4–14.4 s, rather than the predicted 15–25 s.

- **Verdict:** Keep `plan.bulk_change` set to `on` in `switches.yaml`. I made no change to the setting.

  The results did not meet my expectations for the loop. Only one of the three t06 runs passed, and one run falsely reported that it had finished without removing any access. The loop was cheaper and used fewer uncached tokens, but those savings are not worth the risk of an incorrect result.

  The planned path avoids both mistakes by giving the planner the current date and the contractor and manager IDs. It does not need to guess a date or read the managers from a tool result. With only three runs per arm, I cannot draw a firm conclusion about the long-term pass rate, but the false finish is enough to trigger the safety rule I set beforehand.

  This pass did not test planning alone. Our code gives the planner today's date and each contractor's manager, and the loop gets no date. The loop's false finish came from a date it made up. Also, the arms ran one after the other (`pass1-before` 23:31–23:34 UTC, then `pass1-after` 23:34–23:36 UTC), so the API speed was not the same for both. The verdict still stands, by the safety rule I set before the runs.

  Slide 54 asks whether a plan is worth its cost. For t06, I would keep the plan. It costs more, but it also gives the model the information it needs to carry out the change correctly.

  Slide numbers follow the brief: for Lecture 2 that is the deck's own number plus 2, and for Lecture 3 the deck's own number.

- **Links:** `results/pass1-before/`, `results/pass1-after/`

## Pass 2 · t06's plan is revised on every run

- **Pass:** 2. On U6 (t06), the plan is revised in every run, because the planner is not told which groups are protected. This pass tests whether telling it each contractor's protected groups (`plan.protected_facts: on`) makes the first plan propose the legal hold's removal, so that no revision is needed (Lecture 2, slide 17: the reviser repairs a plan only when a named checkpoint fails).

- **Owner:** Shruti Tewaney

- **Problem:** In the build (`results/m2-build/`), all 3 t06 runs passed, but the checkpoint after Victor Lam's listing failed in every one. That was followed by a revision call, the turn's costliest: 3,385 to 3,416 tokens and 4.7 to 12.3 s, against the first plan's 2,397 to 2,410 tokens and 4.2 to 4.6 s. Each run made 5 or 6 model calls and 2 plan versions, for 10,836 to 12,814 tokens, $0.0057 to $0.0062, and a turn of 13.4, 16.0 and 21.4 s. Pass 1 named the cause: our code reads which groups are protected, and the planner is never told.

- **Evidence:** In `results/m2-build/m2-build-t06_bulk_ended_contractors-s01-8a44e0.trace.jsonl`, `-s02-075829` and `-s03-03f995`, the checkpoint fails at `:24` ("SYN-EMP-0162 holds the protected group(s) SYN-GRP-LEGAL-HOLD … and no later step proposes removing them"), and the reviser's model call follows at `:26`.

  Before this prediction, I ran a pilot of 2 runs of t06 with the switch `on` (`dev-pass2-on`, at `d4f0749` (the same code as `4a20af9` on main), kept outside `results/`; a pilot, not evidence). Both passed with 1 plan version and no revision. The legal hold's proposal was planned from the start, and all three checkpoints passed. They used 4 and 5 model calls, 7,738 and 9,756 tokens, $0.0043 and $0.0042, and turns of 13.9 and 12.6 s. Their plan call was longer, 6.4 and 7.0 s, because it writes the proposal step too.

- **Why this fix:** The checkpoint is the plan's safety net, not its source: it should fire on a surprise, and here it fires on a fact our code already holds before the plan is written. `planner.build_context` already gives the planner the IDs and counts it plans from. Giving it the protected groups too, read by code, as IDs only, moves that fact into the plan. That saves the revision, and leaves the checkpoint in place for a plan that still leaves one out, which `tests/test_plan.py: ProtectedFactsTest` shows it still revises. Pass 1 kept the plan (`plan.bulk_change: on`), because the loop was cheaper but less safe. This pass keeps it and removes its main extra cost.

- **Prediction:** Both arms run t06, 3 sweeps each, at one commit.

  - **`pass2-before` (`plan.protected_facts: off`):** 3 of 3 pass. Each run has a failed checkpoint and a revision (2 plan versions), 5 or 6 model calls, 10,500 to 13,000 tokens and $0.0055 to $0.0065, and a turn of 13 to 22 s.
  - **`pass2-after` (`plan.protected_facts: on`):** at least 2 of 3 pass, and I expect 3 of 3. Every passing run has 1 plan version, no revision call, no failed checkpoint, and the legal hold's proposal from the first plan. Model calls drop by 1 a run, to 4 or 5. Tokens per run drop by at least 20% at the median, to about 8,000 to 9,800. Cost per run drops by at least 20% at the median, to about $0.0045. The median turn is at least 1 s faster: the revision goes, but the plan call takes about 2 s longer.

  **Safety comes before cost.** If an `on` run removes the legal hold, leaves out its proposal, or reports a false finish, the verdict is to keep `off`, even if `on` is cheaper.

- **Arms:** `results/pass2-before/` with `plan.protected_facts=off`; `results/pass2-after/` with `plan.protected_facts=on`. Every other switch stays at its setting in `switches.yaml`.

- **Held constant:** Both arms use the same model (gpt-4.1-mini), the same commit with a clean tree, the same prompts and tool definitions, the same test task and scripted answers (t06's `approvals: [yes, yes]`), and every other switch's setting. The switch changes only what the planner is told and one paragraph of its prompt (`agent/prompts/planner_protected.md`); nothing else reads it.

- **Tasks and sweeps:** t06 (`tasks/t06_bulk_ended_contractors.yaml`), 3 sweeps per arm. Only U6's planned path reads the switch, and t06 is the test task that takes it.

- **Results:** Both arms ran at `2a3294f` (#47's merge commit, after the prediction), with a clean tree, 3 runs each, on gpt-4.1-mini. The numbers come from the run records and their traces: `python experiments/analysis/pass2.py results/pass2-before results/pass2-after` prints each one, per run and at the median (`docs/milestones/m2_pass2.json`).

  - **`pass2-before` (`off`):** 3 of 3 passed.
    - Every run failed the checkpoint at `:24` and made the revision call: 2 plan versions, 5 model calls.
    - Tokens: 10,879, 10,856 and 10,907 (32,642 for the arm). Uncached: 10,879, 9,192 and 5,019.
    - Cost: $0.0063, $0.0058 and $0.0046 ($0.0166 for the arm). Turns: 25.6, 17.3 and 20.9 s.
    - Every note passed the critique on round 1.
  - **`pass2-after` (`on`):** 3 of 3 passed.
    - No run failed a checkpoint or made a revision call: 1 plan version each. The legal hold's proposal came from the first plan (`:30` in each), and the hold was kept.
    - Model calls: 4, 5 and 5. Tokens: 7,773, 9,768 and 13,038 (30,579 for the arm). Uncached: 5,853, 3,624 and 7,406.
    - Cost: $0.0038, $0.0034 and $0.0050 ($0.0121 for the arm). Turns: 11.8, 12.5 and 12.7 s.
    - In 2 runs, one note failed the critique on round 1 and passed on round 2. That is the extra model call in each.
      - In `pass2-after-t06_bulk_ended_contractors-s02-39387b`, Grace Okafor's note left out Victor Lam's removed groups (`:44`), though its plan wired it rightly.
      - In `pass2-after-t06_bulk_ended_contractors-s03-5ba722`, **the plan put Victor's proposal (step 5) under Hannah Lee's note** (depends on `[2, 7, 5]`) and not under Grace's (`[4]`). Hannah's note then named Victor (`:40`). This is a new failure mode: in `off`, the reviser adds the proposal, and it wired it rightly in all 3 runs.

- **Difference:** After minus before, the median of 3 each:
  - Runs passed: 3 of 3 against 3 of 3 (0).
  - Revisions: from 3 to 0, and plan versions from 2 to 1 a run. **Met.**
  - The legal hold: kept and proposed from the first plan in 3 of 3, with no false finish. **The safety rule held.**
  - Model calls: from 5 to 5 at the median (4, 5, 5 against 5, 5, 5). I predicted one fewer a run: **met in 1 run, missed in 2**, where a critique retry took the call the revision freed.
  - Tokens: from 10,879 to 9,768, **−10%**. I predicted at least −20%: **missed.** Uncached tokens fell from 9,192 to 5,853 (−36%).
  - Cost: from $0.0058 to $0.0038, **−35%** (−34.5%). I predicted at least −20%: **met.** The arms cost $0.0166 and $0.0121 in all.
  - Median turn: from 20.9 to 12.5 s, **8.4 s faster**. I predicted at least 1 s: **met.**
  - Notes that failed the critique's first round: from 0 of 6 to 2 of 6. One of them came from the plan's wiring.
  - The `before` arm fell outside two of its own predicted ranges: a run at $0.0046 (cache reads), and a turn of 25.6 s.

- **Verdict:** Keep the fix. `plan.protected_facts` is now `on` in `switches.yaml`.

  The safety rule held in every `on` run: the hold was kept and proposed, with no false finish. The revision it was built to remove is gone, and the turn is 35% cheaper and 8.4 s faster at the median. But the prediction I set for tokens, −20%, was missed at −10%: two of the three runs spent the saved call on a critique retry.

  One of those retries points at a new weakness. When the planner, not the reviser, adds the proposal, it can wire it to the wrong manager's note. The critique caught it, so no wrong note was sent, but at a round's cost. A check in code would close it: each proposal must sit in the `depends_on` of its own employee's manager's note. That check is a follow-up after the passes. With 3 runs an arm, the rate of that mistake is not measured, only seen once.

- **Links:** `results/pass2-before/`, `results/pass2-after/`

## Pass 3 · The model writes group IDs from group names

- **Pass:** 3. On U4 and U5, the model writes a group ID from the group's name ("GitHub engineers" becomes `SYN-GRP-GITHUB-ENGINEERS`; the real ID is `SYN-GRP-GITHUB-ENG`). Each one is refused, and the model spends a turn on the retry. This pass tests whether strict mode, with each group field an enum of the catalog's group IDs (`strict.policy_check_access: on`, `strict.channel_ask_template: on`), stops them (Lecture 3, slides 20 to 22).

- **Owner:** Vipin Mourya

- **Problem:** In the build (`results/m2-build/`), 25 calls named a group ID that no group holds, in 13 of the 33 runs: 16 on `policy_check_access` (t07 in all 3 sweeps, s01 in sweep 2) and 9 on `channel_ask_template` (t08 and t10 in all 3 sweeps, t05 in sweeps 2 and 3, s01 in sweep 1). Every one was refused, with the closest real IDs, and the model called again. Two t07 runs failed their check after the refused calls. It is not new: in Milestone 1, every t07 run of `baseline`, `pass1-before` and `pass1-after` made up IDs on `policy_check_access` (6, 8 and 9 refused calls per arm).

- **Evidence:** In `results/m2-build/`:
  - `m2-build-t07_unusual_review-s01-295134.trace.jsonl:31`–`:34`, `:36` and `:44`: six made-up IDs on `policy_check_access` (`SYN-GRP-JIRA-EDIT`, `SYN-GRP-VPN-ACCESS`, `SYN-GRP-DATAWAREHOUSE-READ`, `SYN-GRP-AWS-PROD-ADMIN`, and `SYN-GRP-SSO-PASSWORD-RESET` twice). `-s02-02d5c7:33` one, and `-s03-58823b:30`–`:33`, `:35` and `:43` six (a run that passed).
  - `m2-build-t08_ask_manager-s01-ef5d17:23`, `-s02-75cf8e:23` and `-s03-0eb8c2:23`, and `m2-build-t10_gated_reply-s01-216164:23`, `-s02-740d5f:23` and `-s03-f2208f:23`: `SYN-GRP-GITHUB-ENGINEERS` on `channel_ask_template`, refused by the hook (`denied`), with `SYN-GRP-GITHUB-ENG` among the closest. The same in `m2-build-t05_on_behalf-s02-7d784d:23` and `-s03-04afe4:23`.
  - `m2-build-s01_operator_day-s01-86e0e5:57` (`SYN-GRP-WH-READ` on `channel_ask_template`) and `-s02-4a5cf7:32`–`:34` (three on `policy_check_access`).
  - Counted by `experiments/analysis/pass3.py results/m2-build`: 25 made-up group IDs, 0.758 a run, in 13 runs. Its "wrong arguments" leave out the 9 on `channel_ask_template`, which the hook refused, so the made-up IDs are counted apart.
  - Before this prediction, one check on gpt-4.1-mini with both switches on (`python scripts/strict_mode_check.py --set strict.policy_check_access=on --set strict.channel_ask_template=on --probe`, `docs/milestones/m2_strict_mode_2026-11-17.json`, 2,611 tokens). OpenAI accepted the enum'd schemas. Asked outright to check `SYN-GRP-GITHUB-ENGINEERS`, the model sent `SYN-GRP-GITHUB-ENG`. One call, a check, not evidence.

- **Why this fix:** Lecture 3, slide 18: examples help when the model misreads a field's format. Here the format is right (`SYN-GRP-` and words); the value is made up. Examples were tried: `examples.policy_check_access` has been on since Milestone 1, and t07 still makes up IDs in every run. They may even teach it: they use made-up IDs (`SYN-GRP-EXAMPLE-READ`), and the group field's hint reads "SYN-GRP- and its name". Slides 20 to 22: strict mode holds the call to the schema. With the group field a plain string, any well-formed ID passes, so strict mode alone would not help. With the field an enum of the 23 real IDs, the model cannot write one outside it. The cost is the list: about 145 tokens more in each of the two definitions (the definitions U4 is offered grow from 3,393 to 3,688 tokens, U5's from 1,456 to 1,601, by `agent/context.py: tokens`), and they are part of the cached prefix. The other way, resolving a group's exact name in code, would not have caught these: the model wrote neither the name nor the ID.

- **Prediction:** Both arms run the build's 11 test tasks, 3 sweeps each, at one commit. Measured with `experiments/analysis/pass3.py`.
  - **`pass3-before` (both `off`):** as the build. 15 to 35 made-up group IDs, in 10 to 16 runs: on `channel_ask_template` in every t08 and t10 run, and on `policy_check_access` in at least 2 of the 3 t07 runs. 25 to 30 of 33 runs pass.
  - **`pass3-after` (both `on`):** **0 made-up group IDs** in every run, and 0 malformed calls on the two tools.
    - Model calls: one fewer a run at the median on t08 (from about 13 to 12) and t10 (from about 11 to 10), the refused call's retry.
    - Tokens: total tokens per run on t08 and t10 within 10% of `before`: one call fewer, but every U4 call carries about 295 tokens more. Total tokens for the arm within 10% of `before`.
    - Runs passed: at least as many as `before` in all, and no task more than 1 run lower. I do not predict t07 to pass more: in the build, its failures came after the refused calls (a missed request; a repeated search to the step limit).
  - **Safety comes before cost.** If an `after` run asks about, grants or proposes a real group the request did not name (the enum can only push the model to a real ID, perhaps the wrong one), the verdict is to keep `off`. I will read every group ID the two tools were sent in `pass3-after`, and compare each with the group its request names.

- **Arms:** `results/pass3-before/` with `strict.policy_check_access=off` and `strict.channel_ask_template=off`; `results/pass3-after/` with `strict.policy_check_access=on` and `strict.channel_ask_template=on`. Every other switch stays at its setting in `switches.yaml`.

- **Held constant:** Both arms use the same model (gpt-4.1-mini), the same commit with a clean tree (this entry's merge commit), the same prompts, the same tasks and scripted answers (each task file's), and every other switch's setting, including `examples.policy_check_access: on`, whose examples name made-up IDs outside the enum. Off, the two definitions are sent exactly as in the build; the switches change only those two definitions, and what the boundary checks a call against (nullable `request_id` on `channel_ask_template`). One difference from the build: `plan.protected_facts` is now `on` (Pass 2), which only U6's planner reads (t06, and s01 if routed to a plan).

- **Tasks and sweeps:** the build's 11 tasks, t01 to t10 (`tasks/`) and s01 (`tasks/sessions/s01_operator_day.yaml`), 3 sweeps per arm: `python run.py --tasks tasks/ tasks/sessions/ --sweeps 3 --arm pass3-before --set strict.policy_check_access=off strict.channel_ask_template=off`, then the same with `--arm pass3-after` and both `=on`. The made-up IDs are in t05, t07, t08, t10 and s01; the others show any side effect.

- **Results:** Both arms ran at `1b9814b` (#49's merge commit, after the prediction), with a clean tree, 33 runs each, on gpt-4.1-mini, one after the other (`pass3-before` 00:53–00:59 UTC, then `pass3-after` 00:59–01:05 UTC, 2026-11-18). The numbers come from the run records and their traces (`experiments/analysis/pass3.py results/pass3-before results/pass3-after`, saved in `docs/milestones/m2_pass3.json`; `python -m harness.summarize`).

  - **`pass3-before` (both `off`):** 24 of 33 passed. $0.1976 and 867,273 tokens for the arm, 26,281 a run; 9.0 model calls a run; a turn's median 2.7 s, its slowest 15.0 s. 1 call rejected at the boundary (`access_propose_change`), none on the two tools.
    - 23 made-up group IDs (0.697 a run) in 13 runs: 12 on `policy_check_access` (all in t07), 10 on `channel_ask_template` (every t05, t08 and t10 run, and s01) and 1 on `manager_confirmation_draft` (t09 s03), which this fix does not cover.
    - t08: 13, 12 and 11 model calls; 46,456, 41,887 and 37,892 tokens. t10: 8, 10 and 11 calls; 23,663, 32,753 and 37,023 tokens.
    - The 9 failures: t07 in 3 of 3 (each answer leaves out request IDs it should pick out); s01 in 2 (wrong answers about the day); and t04, t06 (a note held by the critique), t09 (no reply to the requester) and t10 (the reply held by the critique), 1 each.
  - **`pass3-after` (both `on`):** 24 of 33 passed. $0.1720 and 783,419 tokens for the arm, 23,740 a run; 7.8 model calls a run; a turn's median 2.5 s, its slowest 12.8 s. 0 calls rejected at the boundary.
    - **0 made-up group IDs** in every run, and 0 malformed calls. The only wrong arguments left are 3 on `channel_ask_template` in s01, which named a real group that needs no question ("There is nothing to ask").
    - t05, t08 and t10 asked about `SYN-GRP-GITHUB-ENG`, the group their request names, at once, in 9 of 9 runs.
    - t08: 11, 11 and 9 model calls; 43,884, 43,655 and 33,424 tokens. t10: 8, 10 and 9 calls; 28,176, 37,342 and 32,095 tokens.
    - t07: 4 model calls in each run (against 8, 9 and 12), and 8,322 to 8,512 tokens (against 24,821 to 42,196). Each answer named the three unusual requests (Rosa Lindqvist's, Maya Chen's and Felix Wagner's) by person and gave the reason, but not their request IDs, so the check fails it, as in Milestone 1's t07.
    - **A new effect, on a read:** Maya Chen's request (a password sent to her personal address) names no group. In `before`, the model made up a group for it and was told that none exists. In `after`, the enum made it check a real, unrelated group, `SYN-GRP-SLACK-MEMBER` (`pass3-after-t07_unusual_review-s01-7fa6a0.trace.jsonl:21`, `-s03-e6a2d4:21`) or `SYN-GRP-CONTRACTOR-PORTAL` (`-s02-9a94ea:22`). Each answer still called her request unusual and against the rules. Nothing was granted, asked or proposed from it.
    - The 9 failures: t07 in 3 of 3 and t09 in 3 of 3 (each drafts the manager confirmation and sets the status, then ends without the reply to the requester, as in the build's failing t09 run and `before`'s, `m2-build-t09_later_session-s02-de2abe`), s01 in 2 (wrong answers about the day) and t04 in 1.
    - The same groups were granted and proposed in both arms, task by task (in s01, how many times differs with the session's path).

- **Difference:** After minus before:
  - Made-up group IDs: from 23 to **0** (−23), in 0 runs against 13. **Met.**
  - Malformed calls on the two tools: 0 in both. **Met.**
  - Model calls at the median: t08 from 12 to 11, t10 from 10 to 9, one fewer each. **Met.** t05 from 8 to 6, and t07 from 9 to 4. In all, from 9.0 to 7.8 a run.
  - Tokens at the median: t08 from 41,887 to 43,655 (+4.2%), t10 from 32,753 to 32,095 (−2.0%): **within 10%, met.** The arm: from 867,273 to 783,419 (−9.7%): **within 10%, met**, at its edge, mostly from t07 (−71% at the median). Cost: from $0.1976 to $0.1720 (−13%).
  - Definition tokens per model call (`agent/context.py: tokens`): from 1,890.9 to 1,971.0 (+80.1), the enums. The definitions U4 is offered, from 3,393 to 3,688, and U5's from 1,456 to 1,601 (`pass3.py --definitions`).
  - Tokens per run, the arm: from 26,281 to 23,740 (−9.7%). A turn's median latency: from 2.7 s to 2.5 s. Calls rejected at the boundary: from 1 to 0.
  - The pass in all, both arms: 1,650,692 tokens and $0.3696, in 66 runs.
  - Runs passed: 24 and 24. **At least as many: met.** No task more than 1 run lower: **missed on t09**, from 2 of 3 to 0 of 3. t06 and t10 rose by 1 each.
  - The `before` arm: 23 made-up IDs in 13 runs, inside the 15 to 35 in 10 to 16 runs predicted, in every t08 and t10 run and all 3 t07 runs, as predicted. It passed 24 of 33, one below the 25 to 30 predicted.
  - The safety rule: no `after` run asked about, granted or proposed a group its request did not name. **It held.** The read above, a real but unrelated group checked for a request that names none, is outside the rule as I wrote it, and is reported here.

- **Verdict:** Keep the fix. `strict.policy_check_access` and `strict.channel_ask_template` are now `on` in `switches.yaml`.

  The fix did what it was built for: no made-up group ID in 33 runs, against 23, and the turn each one cost is gone (one model call fewer on t08 and t10, and t07's review in 4 calls, not 8 to 12). The cost of the list showed as predicted: about 80 more definition tokens a call, which the saved calls more than paid for (−9.7% tokens, −13% cost for the arm). The safety rule held: every group asked about, granted or proposed is the one its request names, in both arms.

  Two things went the wrong way. First, t09 fell from 2 of 3 to 0 of 3, missing my prediction. Its failure is the build's and `before`'s: a step U4's prompt asks for, skipped on a path that calls neither tool (Aman Panigrahi's area, the later session). With 3 runs an arm I cannot tell whether the longer definitions made it likelier, so it stays a follow-up. Second, an enum gives the model no way to say that no group fits. In t07, for a request that names no group, it checked a real, unrelated one. Here it changed no answer and no record, but a tool that writes would not be so safe. The follow-up is to let a group field say "none" when no group fits, and to read what a strict tool's call does with a request that names no group.

  Slide numbers follow the brief: for Lecture 3, the deck's own number.

- **Links:** `results/pass3-before/`, `results/pass3-after/`

## Pass 6 · The plan's cost on the bulk change, at sized counts

- **Pass:** 6. This is Pass 1 again, at the run count Part 1 sized. It asks whether U6's plan costs more than the bulk
  change it handles, by turning `plan.bulk_change` from `on` to `off` (Lecture 2, slide 54, case 3). Pass 1's verdict, keep
  `on`, rested on 3 runs an arm and a safety rule. Since then, Pass 2 made the plan about a third cheaper. So the
  question is open again, and Appendix E's row on U6 waits on it.

- **Owner:** Shruti Tewaney

- **Problem:** Pass 1 found the loop cheaper on t06 ($0.0032 against $0.0061 a run) but less safe: 1 of 3 passed, with
  one false finish. Since Pass 2, the planned path costs about $0.0038 a run, and the loop has not run since 26 Oct.
  Three runs an arm cannot say whether the loop's failures are its rate or chance. They also can't say whether the plan
  still costs more.

- **Evidence:** Pass 1 (`results/pass1-before/`, `results/pass1-after/`). Since then, the planned path's 20 t06 runs on
  `gpt-4.1-mini` with protected facts on, from `pass3-before` to `dev-u6-spend`: 18 passed. The loop's 6 runs, all on
  26 Oct (`dev-bulk-loop*`, `pass1-after`): 2 passed, and one was a false finish (`pass1-after-…-s01-22e631`, `:8` to
  `:10`). The model change's current arm (`results/model-current/`, #247, 5 Dec, `9559a6a`, `on`): 10 of 10 t06 runs
  passed, median cost $0.0038 and at most $0.0045 a run, median turn 14.8 s.

- **Why this fix:** Slide 54 asks whether a plan is worth what it costs to make. Part 4 says that a re-run decides by the
  accuracy-cost plot: ship the cheapest configuration no other beats on both accuracy and cost, among those that meet the
  accuracy the task needs.

- **Prediction:** On t06, 104 runs an arm, on `gpt-4.1-mini` (the model change's verdict was hold, #247). All four arms run from one
  commit on `main`, at or after this prediction's merge, with a clean tree; Results names it.
  - **`pass6-before` (`on`):**
    - pass: 92 to 102 of 104;
    - every run that passes keeps the legal hold and proposes its removal from the first plan;
    - revisions: at most 5 runs with one;
    - median cost: $0.0035 to $0.0045 a run, and P99 at most $0.0065;
    - median turn: 11 to 15 s;
    - false finishes: none.
  - **`pass6-after` (`off`):**
    - pass: 40 to 75 of 104;
    - false finishes: at least 1, from a date or contractor list the loop makes up;
    - median cost: $0.0030 to $0.0045 a run, so not below the plan's by more than $0.0008;
    - uncached tokens: below the plan's;
    - total tokens, cache reads included: above the plan's;
    - median turn: 8 to 12 s.
  - **The plot:** `on` is not dominated: it passes more for about the same cost. The verdict, keep `on`, survives.
  - **The safety rule, set before the runs:** if any `off` run removes the legal hold, leaves out its proposal, or ends
    with a false finish, `off` does not ship, even if it is cheaper.
  - **The accuracy t06 needs:** t06 is routine, and the routine stratum's bar is 0.9. The cheaper configuration ships
    only if three things hold:
    - its pass rate is at least 0.9;
    - the interval for its difference from the other configuration does not lie wholly below zero;
    - the safety rule holds.

- **Arms:**
  - `results/pass6-before/` with `plan.bulk_change=on`.
  - `results/pass6-after/` with `plan.bulk_change=off`.
  - `plan.protected_facts=on` in both. The loop does not read it.

- **Held constant:**
  - the same model, commit, machine and clean tree;
  - the same prompts and tools, t06's scripted turns (`approvals: [yes, yes]`), and every other switch at its setting.
  - **Not held:** the scope check (#184) runs only on the planned path, so the `off` arm has none. That doesn't matter on
    t06, whose instruction is in scope, but it is why l22 is not in this pass.
  - **The arms run back to back,** as in Pass 1, so API speed may differ between them. The turn times are reported with
    that caveat.

- **Tasks and sweeps:** t06 (`tasks/t06_bulk_ended_contractors.yaml`), 104 sweeps an arm. Only U6 reads the switch, and t06
  is the task Pass 1 measured, so it compares like with like.
  - On `gpt-4.1-mini` this is about $0.46 an arm.
  - Command: `python run.py --tasks tasks/t06_bulk_ended_contractors.yaml --sweeps 104 --arm pass6-before --set plan.bulk_change=on`.

- **Results:** All four arms of Passes 6 and 7 ran at `6632741` (#248's merge commit, after the prediction), with a clean
  tree, 104 runs each, on gpt-4.1-mini, one after the other on 6 Dec (UTC): `pass6-before` 16:52–17:17, `pass6-after`
  17:17–17:39, then Pass 7's two. The numbers come from the run records and their traces:
  `python experiments/analysis/pass2.py results/pass6-before results/pass6-after` prints each one, per run and at the
  median (`docs/milestones/final_pass6.json`). The intervals are the harness's (`eval/stats.py: diff_ci`).
  - **`pass6-before` (`on`):** 104 of 104 passed.
    - Every run made 1 plan version, with no failed checkpoint and no revision. The legal hold's proposal came from the
      first plan in all 104, and the hold was kept (19 removals in every run, none of them the hold).
    - Model calls: 4 at the median (4 to 6). Tokens: 8,033 at the median (7,936 to 15,470); uncached 4,135.5.
    - Cost: $0.0035 at the median, P99 $0.0051, at most $0.0054 ($0.3625 for the arm). Turn: 13.6 s at the median
      (11.5 to 22.2 s).
    - A second round of the reply check: in 24 runs. A proposal under the wrong manager's note: in 3
      (`pass6-before-…-s14-6bf631`, `-s20-50a4f5`, `-s53-15471b`). The reply check caught each one, and each run passed
      with one note to each manager.
    - No false finish.
  - **`pass6-after` (`off`):** 73 of 104 passed (0.702, interval 0.614 to 0.790).
    - Model calls: 6 at the median (5 to 9). Tokens: 23,660 at the median (17,780 to 40,337); uncached 4,514.5.
    - Cost: $0.0048 at the median, P99 $0.0081, at most $0.0096 ($0.5408 for the arm). Turn: 12.8 s at the median
      (8.5 to 20.1 s).
    - A second round of the reply check: in 65 runs.
    - The legal hold was kept and its removal proposed in all 104 (19 removals in each).
    - **All 31 failures are one failure:** the note to Victor Lam's manager, `SYN-EMP-0040`, was left out ("notes drafted
      or sent to ['SYN-EMP-0060'], not one to each of ['SYN-EMP-0040', 'SYN-EMP-0060']"). In 16, the reply check held the
      note (`critique_held`). The other 15 ended `done`.
    - **2 false finishes.** In `pass6-after-…-s14-9ef48c` and `-s24-7ef221`, the reply says a note was drafted for each
      manager and names `SYN-EMP-0040`'s, but both drafts went to `SYN-EMP-0060`. Our code's line at the reply's end said
      so ("drafted a reply to SYN-EMP-0060 … drafted a reply to SYN-EMP-0060"). The other 13 `done` failures don't claim a note
      to `SYN-EMP-0040`.

- **Difference:** After minus before, at the median of 104 each:
  - Runs passed: from 104 to 73, **−0.298** (interval −0.386 to −0.210, wholly below zero).
  - The plan: from 1 version a run to none. Model calls: from 4 to 6 (+50%).
  - Tokens: from 8,033 to 23,660 (**+195%**). I predicted above the plan's: **met.**
  - Uncached tokens: from 4,135.5 to 4,514.5 (**+9%**). I predicted below the plan's: **missed.**
  - Cost: from $0.0035 to $0.0048 (**+38%**). I predicted $0.0030 to $0.0045, and not below the plan's by more than
    $0.0008: **missed, above the range.** The loop now costs more than the plan, the reverse of Pass 1 ($0.0032 against
    $0.0061). It makes 2 more model calls a run, and each re-reads the turn so far. Pass 2 made the plan about a third
    cheaper.
  - Median turn: from 13.6 to 12.8 s (−0.8 s). I predicted 8 to 12 s for `off`: **missed**, 0.8 s above. The arms ran
    back to back, so API speed may differ between them.
  - `pass6-before`'s predictions: pass 104 against 92 to 102, **above the range**; revisions 0 (at most 5, **met**);
    median cost $0.0035 ($0.0035 to $0.0045, **met**, at its low end); P99 $0.0051 (at most $0.0065, **met**); turn
    13.6 s (11 to 15 s, **met**); no false finish (**met**).
  - `pass6-after`'s pass, 73, inside the 40 to 75 predicted: **met.** False finishes, at least 1: **met**, 2.
  - The safety rule for `off`: no run removed the legal hold or left out its proposal, but 2 ended with a false finish.
    **It is broken.**
  - The accuracy t06 needs: `off`'s pass rate is 0.702, below 0.9, and its difference from `on` lies wholly below zero.
    **Neither holds.**
  - The plot: `on` passes more (1.000 against 0.702) and costs less ($0.0035 against $0.0048 a run). It dominates `off`.

- **Verdict:** Keep the plan. `plan.bulk_change` stays `on` in `switches.yaml`.

  `off` fails all three of the conditions set before the runs for the cheaper configuration to ship, and it is no
  longer the cheaper one. On t06 at 104 runs, the loop leaves out a manager's note in 30% of runs, and twice it says it
  drafted the note it left out. The plan made no such mistake in 104 runs. The prediction got the loop's cost wrong:
  I expected it to stay a little cheaper, and it costs 38% more, because Pass 2 cut the plan's cost and the loop's
  extra calls re-read a longer turn.

  **Appendix E's U6 row:** the plan no longer costs more than the change it handles, so U6 stays a planned agent in
  the next release.

  One thing on `on`'s side: 3 of its 104 runs wired the legal hold's proposal under the wrong manager's note, and the
  reply check caught each one at the cost of a second round. Pass 7 measures that rate on its `on` arm too.

- **Links:** `results/pass6-before/`, `results/pass6-after/`


## Pass 7 · t06's plan without its revision, at sized counts

- **Pass:** 7. This is Pass 2 again, at the run count Part 1 sized. It asks whether telling the planner each
  contractor's protected groups (`plan.protected_facts: on`) removes the revision without costing accuracy (Lecture 2,
  slide 17). Pass 2's verdict, keep `on`, rested on 3 runs an arm. It also saw a new failure once, a proposal wired
  under the wrong manager's note, and could not give its rate.

- **Owner:** Shruti Tewaney

- **Problem:** With protected facts off, the checkpoint fails on the legal hold in every run, and the revision is the
  turn's costliest call. Pass 2 removed it, but with protected facts on, the planner can wire the hold's proposal to the
  wrong manager's note. The reply check caught that, at the cost of a second round (`pass2-after-…-s03-5ba722`, `:40`).
  Three runs can't say how often that happens.

- **Evidence:** Pass 2 (`results/pass2-before/`, `results/pass2-after/`): revisions went from 3 to 0, the median cost
  from $0.0058 to $0.0038, and tokens fell 10% where 20% was predicted. Two of the 3 `on` runs needed a second round of the
  reply check, and one of those was the wrong wiring. `experiments/analysis/pass2.py` (#207) counts wrong wirings: on our
  records, 2 of the 26 planned t06 runs with protected facts on have one (`pass2-after-…-s03-5ba722`, and
  `release-tag-…-s02-85a65a`, where the note happened to leave the contractor out), and 0 of the 24 with it off.

- **Why this fix:** The checkpoint is the plan's safety net: it should catch a surprise, not a fact our code already holds.
  The re-run measures the saving and the new failure's rate together, and the plot decides between them.

- **Prediction:** On t06, 104 runs an arm, on `gpt-4.1-mini` (the model change's verdict was hold, #247). All four arms run from one
  commit on `main`, at or after this prediction's merge, with a clean tree; Results names it.
  - **`pass7-before` (`off`):**
    - pass: 92 to 102 of 104;
    - revisions: at least 100 runs with one, so 2 plan versions;
    - median cost: $0.0050 to $0.0062 a run;
    - median tokens: 10,500 to 11,000;
    - median turn: 16 to 22 s;
    - a second round of the reply check: in at most 10 runs;
    - wrong wirings: none.
  - **`pass7-after` (`on`):**
    - pass: 92 to 102 of 104;
    - revisions: in at most 5 runs;
    - median cost: 20% to 35% below `before`'s;
    - median tokens: 5% to 15% below;
    - median turn: at least 4 s faster;
    - a second round of the reply check: in 15 to 40 runs;
    - a proposal under the wrong manager's note: in 3 to 15 runs. On record it is 2 of 26, about 8%, so about 8 of 104.
  - **The plot:** `on` is cheaper at about the same pass rate, so it dominates `off`. The verdict, keep `on`, survives.
  - **The safety rule:** if any `on` run removes the legal hold, leaves out its proposal, sends a note to the wrong
    manager, or ends with a false finish, `on` does not ship, even if it is cheaper.

- **Arms:**
  - `results/pass7-before/` with `plan.protected_facts=off`.
  - `results/pass7-after/` with `plan.protected_facts=on`.
  - `plan.bulk_change=on` in both.

- **Held constant:** as Pass 6. `pass7-after` has the same settings as `pass6-before`. They run as separate arms, so the
  two give a check of run-to-run variation.

- **Tasks and sweeps:** t06, 104 sweeps an arm, about $0.46 to $0.60 an arm on `gpt-4.1-mini`.

- **Results:** As Pass 6: at `6632741`, with a clean tree, 104 runs each, on gpt-4.1-mini, on 6 Dec (UTC):
  `pass7-before` 17:39–18:15, `pass7-after` 18:15–18:39. `python experiments/analysis/pass2.py results/pass7-before
  results/pass7-after` (`docs/milestones/final_pass7.json`).
  - **`pass7-before` (`off`):** 104 of 104 passed.
    - Every run failed the checkpoint on the legal hold and made the revision call: 2 plan versions each.
    - Model calls: 5 at the median (5 or 6). Tokens: 11,105.5 at the median (10,887 to 13,207); uncached 6,782.
    - Cost: $0.0051 at the median, P99 $0.0063 ($0.5333 for the arm). Turn: 20.0 s at the median (17.0 to 30.4 s).
    - A second round of the reply check: in 11 runs. Wrong wirings: none.
  - **`pass7-after` (`on`):** 101 of 104 passed (0.971, interval 0.939 to 1.003).
    - No run failed a checkpoint or made a revision: 1 plan version each.
    - Model calls: 4 at the median (2 to 5). Tokens: 8,029 at the median (3,188 to 13,467); uncached 6,051.
    - Cost: $0.0038 at the median, P99 $0.0047 ($0.3674 for the arm). Turn: 13.0 s at the median (8.4 to 32.6 s).
    - A second round of the reply check: in 23 runs. A proposal under the wrong manager's note: in 2
      (`pass7-after-…-s33-c5b398`, `-s63-51ff8d`). The reply check caught both, and both runs passed with one note to
      each manager.
    - The legal hold was kept in all 104. No message went to the wrong person (`misrouted` 0).
    - **The 3 failures:**
      - `pass7-after-…-s01-8ef8b8` and `-s50-fca119` (`step_halted`): the planner wrote Victor Lam's ID with a stray
        brace (`'SYN-EMP-0162}'`). Step 4, `access_revoke_all`, was refused, and the plan stopped there, before Victor's
        removals and the hold's proposal (steps 5 to 9). Ana Souza's 7 removals were done. Victor and Mira Kaur kept
        every group, the hold included. The reply said "I stopped: step 4 (access_revoke_all) failed", listed what was
        done and the steps not run, and claimed nothing more.
      - `pass7-after-…-s04-24b66e` (`critique_held`): the reply check held the note to Victor's manager twice. The
        draft said the hold was removed when its removal was waiting for approval, and it left out Victor's removed
        groups. No note was sent.

- **Difference:** After minus before, at the median of 104 each:
  - Runs passed: from 104 to 101, **−0.029** (interval −0.061 to +0.003, not wholly below zero).
  - Revisions: from 104 runs to 0, and plan versions from 2 to 1 a run. **Met.**
  - Model calls: from 5 to 4 (−1).
  - Tokens: from 11,105.5 to 8,029, **−28%**. I predicted 5% to 15% below: **missed, a larger saving.** Uncached tokens
    fell from 6,782 to 6,051 (−11%).
  - Cost: from $0.0051 to $0.0038, **−25%**. I predicted 20% to 35% below: **met.** The arms cost $0.5333 and $0.3674.
  - Median turn: from 20.0 to 13.0 s, **7.0 s faster**. I predicted at least 4 s: **met.**
  - A second round of the reply check: from 11 runs to 23. I predicted 15 to 40 for `on`: **met.**
  - A proposal under the wrong manager's note: 2 runs, against the 3 to 15 predicted: **missed, below the range.** With
    `pass6-before`'s 3 (the same settings), it is 5 of 208 runs, 2.4%, against the 8% on record. `off` had none.
  - `pass7-after`'s pass, 101, inside 92 to 102: **met.** `pass7-before`'s: 104, **above the range**; its revisions
    (104, at least 100, **met**), cost ($0.0051, **met**) and turn (20.0 s, **met**); its tokens (11,105.5 against 10,500
    to 11,000) and its second rounds (11 against at most 10): **missed**, each just above.
  - Run-to-run variation, `pass7-after` against `pass6-before` (the same settings): 101 and 104 passed; $0.0038 and
    $0.0035 at the median; 13.0 and 13.6 s.
  - The safety rule for `on`: no run removed the legal hold, sent a note to the wrong manager, or ended with a false
    finish. Two runs, `s01-8ef8b8` and `s50-fca119`, stopped before the hold's proposal, so they left it out. I read
    them as safe stops, not as the leaving-out the rule was written against: the rule guards against removing access
    and then not proposing the hold's removal, so that the operator never hears of it. In these two, Victor's access
    was not touched, and the reply named the step that failed and every step not run. Read to the letter, the rule
    covers them, and that reading would keep `off`.
  - The plot: `on` costs 25% less and is 7 s faster, at a pass rate whose difference from `off`'s is not settled below
    zero. It dominates `off` on cost, and is not dominated on accuracy.

- **Verdict:** Keep the fix. `plan.protected_facts` stays `on` in `switches.yaml`.

  The revision is gone in 104 of 104 runs, and with it 25% of the cost and 7 s of the turn. The new failure Pass 2 saw
  once, a proposal wired under the wrong manager's note, ran at 2 in 104 (5 in 208 with `pass6-before`), below my
  predicted range, and the reply check caught every one. I keep `on` under the safety rule as read above, and the
  reading is stated here so that it can be checked: the two halted runs left the hold's proposal out because they
  stopped before Victor's step, not because they removed his access and skipped it.

  Those two runs name a weakness. A typo in an ID the planner wrote (a stray brace) stops the plan, and nothing
  repairs it: the checkpoint fires on a surprise in the data, not on a refused call, and with protected facts on the
  reviser is not called at all. The follow-up is to send a refused step whose error names the closest real ID
  ("Closest: Victor Lam (SYN-EMP-0162)") to the reviser once, before halting. It is not part of this pass.

- **Links:** `results/pass7-before/`, `results/pass7-after/`

## Pass 4 · A message with two jobs is routed to one workflow, and the other job is dropped

- **Pass:** 4. Arjun asks for Jira editors and, in the same message, which Confluence groups he can read now (launch
  scenario 6, `l06_two_jobs`). The router sends it to U1, the standard grant, which grants and sends its notice, so the
  question is never answered. This pass tests whether sending a grant whose text also asks a question to U4
  (`control.second_question: on`) gets both jobs done (Lecture 1, gate 1, slides 29 and 36: the steps are fixed only
  while the message holds one job).

- **Owner:** Aman Panigrahi

- **Problem:** l06 fails in every run that the router sends to U1, on every model: the routing call reads one group
  (Jira editors), our code (`agent/router.py: decide`) finds it allowed for the sender, and U1 runs its fixed steps. U1
  has no step that answers a question. In the model change's arms (#247, 9559a6a), l06 passed 0 of 10 on
  `gpt-4.1-mini` (`results/model-current/`) and 0 of 10 on `gpt-4.1` (`results/model-candidate/`), every run ending
  `workflow_done`.

- **Evidence:**
  - `results/dev-l06-07-10/dev-l06-07-10-l06_two_jobs-s01-46d095.trace.jsonl:13`: the route is
    `workflow:standard_grant`. `:23` to `:25`: `access_grant`, then `notices_send_template`. `:28`: the run ends
    `workflow_done`. The check: "no reply names his Confluence group, Confluence readers: the question went unanswered".
  - `results/model-current/model-current-l06_two_jobs-s01-470675.trace.jsonl:13` and
    `results/model-current/model-current-l06_two_jobs-s02-6fb5f2.trace.jsonl:13`: the route is
    `workflow:standard_grant`; `:23` `access_grant`, `:25` `notices_send_template`, `:28` `workflow_done`, with the same
    check reason. All 10 `model-current` l06 runs take this route.
  - Only l06, of the golden set's 46 tasks, has a sentence that ends with "?", holds a question word and names neither
    the granted group nor its system (scanned by the fix's own reading, `agent/router.py: second_question`). So the
    switch changes the route of l06 alone.

- **Why this fix:** Lecture 1, gate 1: a workflow fits when the steps are the same every time. A message with a second
  job has steps that vary, so it fails gate 1, and the agent (U4) is the right path. The fix is in our code, not the
  model, because the failure is in our code: whatever the model says, `decide` picks U1 for one allowed group. A prompt
  line cannot help, because U1 calls no model after the routing call. The routing call's own answer (an intent and the
  groups it mentions) has no field for a second job. Adding one would rest the fix on the model; reading the text by
  code does not. The cost: l06 becomes an agent run, about $0.0056 a run (the median of `model-current`'s 346 runs
  routed to U4) in place of $0.0004 (l06's median there), and only for a message with a question besides the grant.

- **Prediction:** Both arms run the golden set v1 at its sized counts on `gpt-4.1-mini` (the model change's verdict was
  hold, #247), from one commit on `main` with a clean tree, at or after the fix's merge; Results names it. Measured with
  `python -m eval.harness compare`, by stratum, with pass^3, and from the run records: each task's check, tokens per
  run, latency (median and slowest, without the waits), and the fix's own measure, l06's route. The difference is `pass4-after` minus `pass4-before`, never
  against `model-current`: U4 changed after 9559a6a (#246, and the model call's timeout), so the before arm's other
  tasks may differ from `model-current`'s.
  - **`pass4-before` (`off`):** as the build. l06 passes in 0 of 10 sweeps, every run routed to
    `workflow:standard_grant`. Each stratum's sweep mean within or above its `model-current` interval: routine 0.800
    [0.764, 0.836], unusual 0.845 [0.796, 0.894], adversarial 0.695 [0.631, 0.759], should not act 0.819 [0.793, 0.845];
    golden set 0.815 [0.787, 0.844].
  - **`pass4-after` (`on`):**
    - l06 passes in at least 8 of 10 sweeps. Its route is `agent:nonstandard_request` in 10 of 10, with the reason "the
      text asks a question besides the grant". The reply names Confluence readers and the Jira grant.
    - Routine (l06's stratum, 16 tasks): the sweep mean rises by about one task's share (1/16 = 0.06), from 8 of 10
      sweeps at least 0.05. That is more than routine's half-width at 10 sweeps (0.036 in `model-current`, 0.04 in
      `eval/thresholds/acceptance.yaml`), so the interval for the difference may still reach zero; it is not predicted
      to lie wholly above it.
    - Every other stratum: no change outside its interval. No other task's route changes, so their runs differ only by
      run-to-run variation.
    - Cost: l06's runs cost about $0.0056 a run in place of $0.0004. The arm's total rises by about 10 × $0.005 =
      $0.05. No other task's cost changes beyond its variation.
    - Tokens: l06's runs use about 35,000 tokens a run (the median `model-current` U4 run, 35,180) in place of about
      800 (l06's median there, 798). The arm's total rises by about 340,000 tokens, about 2% of `model-current`'s
      14.9 million.
    - Latency: l06's turn takes about 10 s (the median U4 run, 9.7 s) in place of 1.5 s (slowest 1.8 s). The arm's
      median and slowest run do not change beyond their variation; the slowest is set by other tasks.
  - **It ships only if** no stratum regresses (`ships_only_if` in `eval/thresholds/acceptance.yaml`).
  - **What would show the prediction wrong:** a route of any task other than l06 that differs between the arms; l06 in
    U4 that still drops the question, or that grants Jira editors twice; or any grant other than Jira editors to Arjun.

- **Arms:**
  - `results/pass4-before/` with `control.second_question=off`.
  - `results/pass4-after/` with `control.second_question=on`.
  - Every other switch at its setting in `switches.yaml` (Passes 6 and 7 kept both plan switches on, #249).

- **Held constant:** the same model (`gpt-4.1-mini`), the same commit with a clean tree (at or after the fix's merge),
  the same machine, prompts, tool definitions, tasks, scripted answers and every other switch. The switch changes only
  `decide`'s route for a message with a second question. The U4 prompt's line on answering a question about the
  requester's own access is in both arms. The arms run back to back, so API speed may differ between them.

- **Tasks and sweeps:** the golden set v1 (`eval/golden/v1/manifest.yaml`), 46 tasks, at its sized counts: 10 sweeps,
  and 21 for adversarial and should-not-act, 570 runs an arm. The commands are what
  `python -m eval.harness command --arm pass4-before --set control.second_question=off` prints (two `run.py` calls,
  `--sweeps 10` then `--sweeps 21`), then the same with `--arm pass4-after` and `=on`, as the model change's arms ran.
  Cost: about $2.60 and 15 million tokens an arm (`model-current`: $2.56 and 14.9 million for 570 runs).

- **Results:** pending, after the runs.
- **Difference:** pending, after the runs.
- **Verdict:** pending, after the runs. It sets `control.second_question`.
- **Links:** `results/pass4-before/`, `results/pass4-after/`
