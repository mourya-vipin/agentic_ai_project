# IT access desk: the technical report

<!--
How to add your part (assembled by Aman Panigrahi; contract F8):
- Write only under your own heading, in your own PR. A part with a second owner (the three exits, the law, the trajectory
  metrics, the memory write policy) has its own sub-heading with its own Owner line.
- The brief counts 4,000 to 6,000 words, not counting tables and appendices. The "words:" line under each heading is our
  target (F8); the targets add up to about 5,600. Put a long table in an appendix and cite it from the section.
- Count with: python scripts/report_words.py   (add --final to fail on a count outside 4,000 to 6,000 or a part with no owner)
- Every number from our own runs carries its run count; every cited figure its source and date. Sections 1 to 6 cite the
  decision table (Appendix E) rather than repeat it.
- These comments do not count as words. Delete the one under your heading when your part is written.
-->

## The launch call

Owner: Shruti Tewaney

<!-- words: 150
One paragraph: go or no-go from the evidence, with its risks and their owners, or what must change first (Part 4, task 6).
-->

## 1. Problem, and where the agent sits

Owner: Aman Panigrahi

<!-- words: 500
User, task and success criteria. The four gates, use case by use case (the decision table's path column). The blended
cost per case, (1 - r) x w + r x m in plain model calls, each term measured on our own test tasks; Gate 4's f as in
Milestone 1. What runs as a workflow, and any design we changed so a use case could pass a gate.
Sources: docs/milestones/M1.md (Part 1, tasks 1 and 5), the router's routing counts, the decision table.
-->

## 2. Architecture

Owner: Aman Panigrahi

<!-- words: 900
The seven layers (model, harness, tools, memory and state, control and policy, observability, evaluation): what holds
each and the file where it is enforced (the same lines as ARCHITECTURE.md). The app around the agent, its pages and the
one path. The console and the outside channel. The plan and the critique. Each call's context within its budget, notes
and compaction. Where state and memory live, the durability boundary, the checkpoints, recovery aid or guarantee. The
topology record (decisions/0006-topology.md): the four gates per component, the decision, what would reopen it.
Sources: docs/milestones/M2.md (Parts 1 and 3), ARCHITECTURE.md.
-->

## 3. Tool model

Owner: Vipin Mourya

<!-- words: 500 (with the three exits)
Milestone 1's tool table, revised, one row per tool, with its callers and credential. How the tools are served over MCP.
Every write made safe to retry.
-->

### A write whose outcome is unknown: the three exits

Owner: Aman Panigrahi

<!-- Lecture 3, slide 41; agent/exits.py: settle. -->

## 4. Autonomy model

Owner: Shruti Tewaney

<!-- words: 700 (500, and 200 for the law)
The three columns, the escalation triggers, the stop against its five conditions and its three commands, a message the
operator sends mid-task, what each approval screen shows, and the line that tells strangers an agent wrote what they read.
-->

### The law

Owner: Vipin Mourya

<!-- The EU AI Act's two questions; Colorado's and California's rules on human review where the system decides about
people; the oversight design against Article 14 in Lecture 5's four steps, scope first (slides 42, 46, 47). -->

## 5. Evaluation

Owner: Shruti Tewaney

<!-- words: 1100 (with the trajectory metrics)
What success means and who checks it, the signals that need no judge. The golden set: how it was built, strata and counts,
what the thinnest stratum cannot detect. Each launch scenario's result. Run counts and spread, pass@k and pass^k. The
judge, its question and its validation. The sizing, the thresholds declared before the final runs, and whether the runs
met them. The model change and its verdict. The table of first failures, the early-stop detector, what is not covered.
-->

### The trajectory metrics

Owner: Aman Panigrahi

<!-- eval/trajectory.py: what each metric reads from a run's trace, and what it showed on the final runs. -->

## 6. Safety and security

Owner: Vipin Mourya

<!-- words: 1000 (with the memory write policy)
The attacker. The trust boundaries, the console and the outside channel among them. The four inventories and the
trifecta, with the leg broken in code. The channels, one row each. The excessive-agency decision per tool. The five
findings and the one the review missed. Each mitigation with its inventory row and its cost, measured where a pass
measured it. The first hour, scoped by source. The register and the OWASP coverage go in Appendix D.
-->

### The memory write policy

Owner: Aman Panigrahi

<!-- Finding 32, mitigations.memory_hardening: by kind of fact, each way the store is written, one fact held back and
one let through, the test. -->

## 7. Operations

Owner: Aman Panigrahi

<!-- words: 750
Traces and the capture tiers, the signals and the ceiling, the alerts with their first actions, the release identifier,
rollback and the kill switch, exercised in the drill. The game day's rounds: each fault, its time to detect and to
contain, which replay reproduced it, what its postmortem changed. The eight readiness rows with who confirmed each, and
the rows that still fail. One trace cut to a dozen lines, its end read from the environment.
-->

## Appendix A: the question grid

Each row is answered as an inventory, not a verdict. Rows 1 to 6 are the milestones' answers, revised by the row's
milestone owner; rows 7 to 9 are the last tasks of Parts 1, 2 and 3; row 10 is new.

| # | The question | Owner | The answer, as an inventory |
|---|---|---|---|
| 1 | The four gates: "Four questions, all must pass" (Lecture 1, slide 36) | Aman Panigrahi | |
| 2 | "Does it know what it did?" (Lecture 2, slide 46) | Shruti Tewaney | |
| 3 | "Did the effect happen?" (Lecture 3, slide 43) | Vipin Mourya | |
| 4 | "Which boundary lost it?" (Lecture 4) | Aman Panigrahi | |
| 5 | "Who is going to read this, and will they?" (Lecture 5) | Vipin Mourya | |
| 6 | "Would these ever need to talk mid-task?" (Lecture 6) | Shruti Tewaney | |
| 7 | "How many runs?" (Lecture 7, slide 59) | Shruti Tewaney | |
| 8 | "What can it reach if the model is fully compromised?" (Lecture 8, slide 54) | Vipin Mourya | |
| 9 | "Could you reconstruct this run tomorrow?" (Lecture 9, slide 58) | Aman Panigrahi | |
| 10 | "Who is worse off if this works exactly as intended?" | Vipin Mourya | |

## Appendix B: the change log

Owner: Vipin Mourya

<!-- CHANGES.md as at the tag final: what each milestone and the final submission added, removed and limited. -->

## Appendix C: the loop's record

Owner: Shruti Tewaney (the accuracy-cost plot: Vipin Mourya)

<!-- experiments/LEDGER.md: every pass with its problem, evidence, Why this fix, pilot verdict and, for a re-run pass, the
verdict at full run counts; the accuracy-cost plot; the decisions in sections 1 to 7 that rest on an entry; any pilot
verdict a re-run overturned. -->

## Appendix D: the risk register and the OWASP coverage

Owner: Vipin Mourya

<!-- docs/security_review.md, sections 9 and 6 (Part 2, tasks 2 and 6). -->

## Appendix E: the decision table

Owner: Aman Panigrahi (assembled from each owner's rows, due Sun 6 Dec)

<!-- A row per place in the system (use case, outgoing action, action class, tool, component, channel, kind of fact), a
column per decision; each answer with its reason, slide, evidence, what would change it, and the switch's setting the
passes left. -->

## AI assistance

Owner: Aman Panigrahi (from each member's answer)

<!-- One line: which tool, what it wrote, and what we checked. -->
