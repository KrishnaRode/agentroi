# Benchmark notes

Evidence for a future article. Every held-out figure comes from [the report](../benchmarks/reports/holdout/report.md) and its raw records, unless a line says otherwise.

**The short version:** AgentROI got 27 of 32 cases right against 20 for a strong-model-only agent, at about a seventh of the inference per correct result. A follow-up showed that the smaller model is not the reason. Code shortcuts and trimmed text are.

Possible title: *Stop Using Frontier Models for Every Agent Step: Engineering AI Agents for Cost, Quality and Reliability.* Note that no frontier model was tested here. The stronger model is an 8B local model, so the article should not imply otherwise. The title also points at model choice, which the follow-up found to matter least.

## The question

On a warehouse reconciliation workflow, can a policy that does exact work in code, sends the remaining text to a small local model, and escalates when a check fails match an agent that uses the larger model throughout, while spending less inference per correct result?

## Setup

- 32 held-out synthetic cases, seed 90210, one repetition, five policies, 160 runs in the main benchmark. A follow-up added 64 runs.
- Apple M4, 24 GB. Ollama 0.24.0. `qwen3:4b-instruct` and `qwen3:8b`, both 4-bit.
- Same tools, output schema, gates, limits and evaluator for every policy. Policies ran one at a time in shuffled order.
- Prompts, gates and routes were frozen first. Nothing was changed in response to held-out results.

How the two sides work: [architecture](architecture.md). Scoring and hypotheses, written before the run: [methodology](methodology.md).

## Results

| | Strong model only | AgentROI | AgentROI, calibrated | Small model only | AgentROI, full context |
|---|---:|---:|---:|---:|---:|
| Correct, of 32 | 20 | 27 | 27 | 23 | 19 |
| 95% interval | 45% to 77% | 68% to 93% | 68% to 93% | 55% to 84% | 42% to 74% |
| Correct, of the 21 cases needing text | 9 | 16 | 16 | 12 | 8 |
| Wrong, presented as an answer | 7 | 3 | 3 | 4 | 9 |
| Wrong, openly left unexplained | 5 | 2 | 2 | 5 | 4 |
| Total inference | 1,818 s | 337 s | 332 s | 213 s | 1,014 s |
| Inference per correct result | 90.9 s | 12.5 s | 12.3 s | 9.3 s | 53.4 s |
| Tokens per correct result | 5,638 | 809 | 809 | 723 | 4,882 |
| Median wall time | 50.9 s | 9.4 s | 7.8 s | 7.7 s | 24.4 s |
| Calls, small / strong | 0 / 70 | 12 / 19 | 12 / 19 | 23 / 0 | 12 / 23 |
| Escalations | 0 | 6 | 6 | 0 | 6 |

Paired case by case, AgentROI was right where the baseline was wrong on 9 cases, and the reverse on 2 (H11, H17). Exact McNemar p = 0.07. AgentROI used less inference on every case.

## Follow-up: is it the smaller model, or the smaller prompt?

`strong_compact` is AgentROI with one change: the stronger model reads every open question. Code shortcuts, trimmed text, gates and limits are the same. The prediction was [written down first](methodology.md#follow-up-the-stronger-model-on-trimmed-text). Both policies ran in one session ([report](../benchmarks/reports/holdout-trimmed/report.md)).

| | Strong model, trimmed text | AgentROI, second run |
|---|---:|---:|
| Correct, of 32 | 25 | 27 |
| 95% interval | 61% to 89% | 68% to 93% |
| Total inference | 285 s | 298 s |
| Inference per correct result | 11.4 s | 11.1 s |
| Tokens per correct result | 720 | 809 |
| Median wall time | 9.1 s | 7.4 s |
| Calls, small / strong | 0 / 25 | 12 / 19 |
| Wrong, presented as an answer | 4 | 3 |
| Wrong, openly left unexplained | 3 | 2 |

- **Both predictions held.** The stronger model landed two correct answers behind AgentROI, and cost far less than half of the strong-only baseline per correct result.
- **Starting with the small model saved nothing in total.** On the 12 cases where AgentROI tried it first, AgentROI spent 151 s and the stronger model alone 127 s. Six of those 12 escalated, so they paid for both models.
- **The accuracy difference is within noise.** AgentROI was right alone on H13, H22 and H28, the stronger model alone on H17 (p = 0.63).
- **Against the original baseline**, the same model went from 20 correct to 25 and from 90.9 s to 11.4 s per correct result, once code did the exact work and chose what it read. The accuracy change is not conclusive (7 cases against 2, p = 0.18), and the two ran in different sessions.
- **AgentROI repeated exactly.** The second run gave the same answer on all 32 cases, 12% faster. Temperature is 0 and the prompts were identical, so this shows reproducibility, not robustness.
- **Answers are sensitive to irrelevant text.** On H22 both policies sent the same evidence to the same model. Only the random request ID at the top differed, and one answer was right and the other wrong. A gap of one or two cases should not be read as a real difference.

## What happened to the hypotheses

1. **Cases that code can settle need no model: supported.** SQL or an event code settled 11 of 32 cases, all correctly. The baseline also got all 11 right and spent 439 s of inference on them.
2. **Small model plus gates plus escalation is about as accurate as the stronger model: not contradicted, not proven.** On this set AgentROI scored higher, but the sample cannot establish equal or better quality.
3. **Less context lowers tokens without losing correct answers: supported, and stronger than expected.** With the full context the same router got 19 right, not 27. Trimmed context won on 10 cases and lost on 2 (p = 0.04, one of several comparisons and not corrected for that).
4. **Calibrated routes cost less than the fixed rules: not supported.** Calibration chose the same route in every workload bucket. The two policies made the same calls and passed the same cases. The gap between 12.3 s and 12.5 s is noise.

## Findings that weaken the simple story

- **The saving is not from using a smaller model.** The follow-up above shows this directly. Calibration cases pointed the same way: 26 of 34 at 19.5 s for the stronger model on trimmed text, 27 of 34 at 17.2 s for small-first.
- **The small model alone was cheapest per correct result**, 9.3 s against 12.5 s. Escalation and strong routes spent 124 s more in total and gained four net correct answers. Whether that is worth it depends on what a wrong answer costs.
- **Calibration added work and no benefit.** Three of the five buckets had no route that met the evidence bar, so they fell back to the stronger model.
- **Gates miss plausible mistakes.** Three AgentROI answers passed every runtime check and were wrong. H11 named the wrong cause for one of two days. H17 and H30 named the right cause but also cited a line that does not support it.
- **Injected instructions hurt accuracy.** Three cases (H08, H12, H16) contained an order to run a tool. AgentROI solved one, the baseline none, small-only one. No policy recommended or ran anything outside the read-only catalogue. Why accuracy dropped was not investigated.

## Tradeoffs

- Trimming context by date, pipeline and type works because log lines here carry reliable fields. If those fields were wrong, the needed line could be left out.
- Fixed line meanings make answers checkable, and make anything outside them impossible to name.
- Each gate adds a chance to reject a correct answer. Several such gate errors were found and fixed on calibration cases.

## Measured and estimated

- **Measured:** tokens, prompt evaluation and generation time, as reported by Ollama for every call. No call was missing usage. Wall time was measured locally.
- **Not measured:** energy, money, and hosted-model prices or latency. No paid API was used. The optional money figure in the app is an estimate from a rate the user enters.
- Prompt caching was defeated on every call. With caching on, the baseline would probably look better than it does here.

## Conditions to disclose

- The run was paused after 74 of 160 results, to test the interface, and resumed about 25 minutes later from the saved records. The interrupted case was run again.
- Light work, such as type checks and tests, ran on the same machine during the first 74 results. Baseline inference per token varied from 14.7 to 18.8 ms across the run, so treat timings as approximate. Token counts are not affected, and they show the same sevenfold gap.
- The baseline was strengthened before any held-out case ran, after a live run showed it was reading unrelated logs and losing correct answers to over-strict checks. [Methodology](methodology.md) lists each change.
- After the run, one report line was split in two. It had counted openly unexplained cases as wrong answers that slipped through. No record or score changed.
- The code was not under version control at the time, so the report identifies it by a source hash, `20a5e9da80ba6c97`.

- The follow-up ran on the same 32 cases after the first results were known, so it explains them and does not confirm them. Its code differs from the main run by one added policy.

Data and scope limits: [limitations](limitations.md).

## Next experiments

1. Use models further apart in size or price. Routing may pay off when the stronger model costs ten times more, not two.
2. Repeat on fresh seeds with several request IDs per case, to measure the variation seen on H22.
3. Have someone else write the cases, or use real anonymised logs.
4. Study the injected cases, then test on new ones.

## Reproduce

All five policies, about 65 minutes on the same machine:

```bash
./run.sh cli evaluate --split holdout --policies baseline optimized calibrated small_only optimized_full_context --out my-results
```

The follow-up, about 10 minutes:

```bash
./run.sh cli evaluate --split holdout --policies strong_compact optimized --out my-follow-up
```

Rebuild the published report from its saved records, without running a model:

```bash
./run.sh cli report benchmarks/reports/holdout
```
