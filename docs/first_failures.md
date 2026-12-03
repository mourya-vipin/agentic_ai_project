# The table of first failures, launch week

Part 4, task 1. Owner: Shruti Tewaney (rows from all). Report section 5 gives its tally and cites this page.

## What it reads

| Source | Records | Status |
|---|---|---|
| The model change's two arms, the golden set's first measured runs | `results/model-current/`, `results/model-candidate/` | to come |
| The game day's two rounds | each round's sessions in `traces/`, and its postmortem in `ops/gameday/` | to come |

Development arms are left out: they ran on earlier code, and the failure-row files (`docs/failure_rows_*.md`) already read them.

## How each run is read

1. `python experiments/analysis/first_failures.py results/model-current results/model-candidate --table` gives one row per
   failing run: its first warning line in the trace, its check's reason and its task's owner. It also gives, per task, what was
   slow, costly or varied between sweeps.
2. The reader opens the trace at that line, and reads on to the first thing the run did wrong that it did not recover from.
   The first warning line is usually it, but not always: a refused call the run recovered from is a cost, not the failure.
3. That first wrong step goes in the empty column, in the words of the lecture that names it, with its trace line.
4. Each row says whose part of the system made the mistake: the model's judgement, our code, or the test file (its task or
   its check). A failure of the test file is kept and marked, as in the failure-row files.
5. For a game day session, which has no check, the row starts from the postmortem's first sign and the session's trace.

## The rows

*Added after the runs.*

## The tally

*Added after the runs: the rows counted by first wrong step, by stratum and by whose part made the mistake, beside what was slow,
costly or varied between sweeps.*
