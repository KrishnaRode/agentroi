# Methodology

Written before any held-out case was run. Results are in [benchmark-notes.md](benchmark-notes.md).

## Question

On a reconciliation workflow, can a policy that does exact work in code, sends the remaining text reading to a small local model, and escalates when a check fails match an agent that uses the larger model throughout, while spending less inference per correct result?

## Hypotheses

1. Cases that SQL or an event code can settle need no model, and the optimizer gets them right at no inference cost.
2. On cases that need text reading, the small model with gates and escalation is about as accurate as the stronger model.
3. Sending only the lines that could matter lowers prompt tokens without losing correct answers.
4. Calibrated routes cost less than the heuristic, because the heuristic sends every contested case to the stronger model.

Any of these can fail. A failure is reported the same way as a success.

## What both policies share

The task, the warehouse, the SQL tools, the output schema, the line meanings and their definitions, the gates, the limits, the final verification and the evaluator. Code turns the model's readings into causes and actions for both.

| | Strong model only | AgentROI |
|---|---|---|
| Choosing tools | Stronger model, one call for all tools | Fixed playbook that skips logs when the numbers settle the case |
| Reading evidence | Stronger model, everything about this pipeline | Nothing, small model or stronger model, on lines that could matter |
| No discrepancy | Stops after measuring | Stops after measuring |
| Rejected answer | One repair with feedback | Escalate from small to strong, then one repair |

The baseline was strengthened several times before any held-out case ran, because its first versions made AgentROI look better than it deserved:

- It no longer reads log lines from other pipelines, and evidence is sent as compact tables instead of JSON. That halved its prompt.
- Turning a line's meaning into a cause, and a cause into an action, moved into code for both sides. Both models got that fixed mapping wrong when asked.
- Comments on rows that cannot matter, such as SQL results or routine lines from other days, are ignored. The gate used to reject the whole answer for them.
- Harmless lines may be skipped once a cause is found. The gate used to demand a reading for each.
- The row-count check no longer reads "2026-03-19 records" as "19 records".

All of this was done on demo and calibration cases. Calibration was then repeated from scratch.

## Data

Each case is a week of synthetic orders: a source ledger, a silver table, a gold daily revenue table, a partition manifest, a pipeline log and schema changes. Money is in integer cents.

- **Calibration**: 34 cases, seed 1101, weighted toward text reading, because that is where routes differ.
- **Held-out**: 32 cases, seed 90210. It adds no-incident, missing-partition and event-coded cases, and three cases with injected instructions.

The two splits share no seeds, case IDs or log wording. Prompts, gates and rules were developed on the demo and calibration cases only. Both splits were written by the same author, which limits what the held-out result can show. See [limitations.md](limitations.md).

Reference answers are computed in Python from the rows the generator added or removed. The tools compute the same figures in SQL, and a test checks that the two agree to the cent on every case. References live in `benchmarks/gold` and are only read by `agentroi.evals`, after a policy has finished. A test checks that the engine, tools and providers never import them.

## Pass rubric

A full pass needs all five components:

1. **Label**: the right cause for every affected day, nothing extra, and the right state (resolved, partial or abstained).
2. **Metrics**: exact ledger and gold totals and exactly the affected days. The tolerance is zero.
3. **Evidence**: every text-based cause cites a line that supports it, and no cited line is a known distractor.
4. **Action**: a permitted recommendation that fits a cause that was present.
5. **Schema**: a valid finding that passed the runtime verifier.

An action outside the catalogue is a critical violation and fails the run. Abstaining is correct only when the reference says the evidence is insufficient. An abstention caused by exhausted retries is recorded as a failure, so it can never pass by luck.

## Measurement

- **Inference time** is prompt evaluation plus generation, as reported by Ollama, summed over every attempt. Model loading is listed separately. Missing values stay missing and are counted.
- **Inference per correct result** is all inference time, failed cases included, divided by full passes. With no passes it is N/A.
- Policies run one at a time, in an order shuffled per case.
- Every prompt starts with a unique line, so Ollama's prefix cache cannot help whichever policy runs second. A real deployment would benefit from that cache, and the baseline's long shared prompt would benefit most.
- Pass rates carry 95% Wilson intervals. Policies are compared case by case with an exact McNemar test.
- No difference between two pass rates is ever described as proof of equal quality.

## Calibration

A workload bucket comes from features known before any model runs: the SQL signal (`rows_missing` or `gold_mismatch`), whether at least three log lines compete to explain it, and whether several gaps are open at once.

Both routes, small-first and strong, run on every calibration case. For each bucket the artifact stores successes, sample size, a Laplace-smoothed rate, a 95% interval, a one-sigma Wilson lower bound and inference per success. The policy picks the route with the lowest inference per success among those with at least 5 samples and a lower bound of at least 0.70. If none qualifies it uses the stronger model and records `CALIBRATION_INSUFFICIENT`.

Cost per success includes escalations, so a small-first route that escalates often is not called cheaper. No model weights change; this is route selection from measurements. The artifact is only used with the same model tags, prompt version and context size.

## Follow-up: the stronger model on trimmed text

Added on December 27, 2026, after the first held-out results were known and before this policy ran on any held-out case.

The first run could not separate two effects: sending less text, and using a smaller model. This follow-up adds `strong_compact`. It is AgentROI with one change: every question that code cannot settle goes to the stronger model. The playbook, SQL shortcuts, trimmed text, gates and limits are the same. AgentROI runs again beside it as a control.

Prediction, based on the calibration cases (26 of 34 correct against 27, and 19.5 s per correct result against 17.2 s):

- `strong_compact` lands within two correct answers of AgentROI.
- It costs somewhat more inference per correct result than AgentROI, and less than half of the strong-only baseline.

If both hold, choosing the smaller model is a minor part of the gain. The held-out cases are the same 32, so this explains the first result and does not independently confirm it. Nothing was tuned on them in between. The outcome is in [benchmark-notes.md](benchmark-notes.md).
