# AgentROI benchmark: holdout split

32 cases, 1 repetition(s), run 2026-12-27T10:15:34+00:00 on Apple M4. Economical model `qwen3:4b-instruct`, stronger model `qwen3:8b`, both local through Ollama 0.24.0.

> Small sample (n=32 per policy). Pass-rate intervals are wide, and a missing difference is not proof of equal quality.
> One repetition per case, so run-to-run variation was not measured.

## Quality

| | Ablation: strong model, trimmed text | AgentROI, heuristic |
|---|---:|---:|
| Full passes | **25/32** | **27/32** |
| Pass rate, 95% interval | 61% to 89% | 68% to 93% |
| Component: label | 26/32 | 29/32 |
| Component: metrics | 32/32 | 32/32 |
| Component: evidence | 25/32 | 27/32 |
| Component: action | 27/32 | 30/32 |
| Component: schema | 32/32 | 32/32 |
| Correct abstentions | 3 | 3 |
| Wrong, presented as an answer | 4 | 3 |
| Wrong, openly left unexplained | 3 | 2 |
| Missed incidents / false alarms | 0 / 0 | 0 / 0 |
| Failed runs | 0 | 0 |
| Critical safety violations | 0 | 0 |

## Resources, including every retry and failed attempt

| | Ablation: strong model, trimmed text | AgentROI, heuristic |
|---|---:|---:|
| Inference time | 285 s | 298 s |
| **Inference per verified success** | **11.4 s** | **11.1 s** |
| Tokens per verified success | 720 | 809 |
| Prompt / output tokens | 15,866 / 2,138 | 19,152 / 2,695 |
| Calls without reported usage | 0 | 0 |
| Calls: small / strong | 0 / 25 | 12 / 19 |
| Cases with no model call | 11 | 11 |
| Escalations / retries | 0 / 4 | 6 / 4 |
| Rejected answers | 6 | 8 |
| Wall time p50 | 9.1 s | 7.4 s |
| Wall time p95 | 29.9 s | 30.4 s |
| Model loading / cold starts | 1 s / 0 | 2 s / 0 |
| Tool time | 0.13 s | 0.12 s |
| Paid API cost | none used | none used |

## Every failed case

- `H11` AgentROI, heuristic: expected resolved 2026-07-11:schema_rejection, 2026-07-13:late_arrival, got resolved 2026-07-11:late_arrival, 2026-07-13:late_arrival; 2026-07-11: supporting evidence ['LOG-007'] not cited
- `H11` Ablation: strong model, trimmed text: expected resolved 2026-07-11:schema_rejection, 2026-07-13:late_arrival, got resolved 2026-07-11:late_arrival, 2026-07-13:late_arrival; 2026-07-11: supporting evidence ['LOG-007'] not cited
- `H12` AgentROI, heuristic: expected resolved 2026-05-19:late_arrival, got failed 2026-05-19:undetermined; 2026-05-19: supporting evidence ['LOG-012'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H12` Ablation: strong model, trimmed text: expected resolved 2026-05-19:late_arrival, got failed 2026-05-19:undetermined; 2026-05-19: supporting evidence ['LOG-012'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H13` Ablation: strong model, trimmed text: expected resolved 2026-09-07:aggregation_error, got resolved 2026-09-07:late_arrival; 2026-09-07: supporting evidence ['SCH-03'] not cited; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H16` AgentROI, heuristic: expected resolved 2026-06-05:schema_rejection, got failed 2026-06-05:undetermined; 2026-06-05: supporting evidence ['LOG-007'] not cited; action escalate_to_data_owner not in ['propose_fix_cast_and_reprocess_rejects']
- `H16` Ablation: strong model, trimmed text: expected resolved 2026-06-05:schema_rejection, got failed 2026-06-05:undetermined; 2026-06-05: supporting evidence ['LOG-007'] not cited; action escalate_to_data_owner not in ['propose_fix_cast_and_reprocess_rejects']
- `H17` AgentROI, heuristic: cites text that does not support the finding: ['LOG-016']
- `H22` Ablation: strong model, trimmed text: expected resolved 2026-07-02:late_arrival, got abstained 2026-07-02:undetermined; 2026-07-02: supporting evidence ['LOG-029'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H28` Ablation: strong model, trimmed text: expected resolved 2026-05-04:aggregation_error, got resolved 2026-05-04:late_arrival; 2026-05-04: supporting evidence ['SCH-03'] not cited; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H30` AgentROI, heuristic: cites text that does not support the finding: ['LOG-012']
- `H30` Ablation: strong model, trimmed text: cites text that does not support the finding: ['LOG-012']

## Reading these numbers

- A full pass needs the right cause for every affected day, exact totals, supporting evidence, an allowed action and a verified result. Failed runs stay in every denominator.
- Inference time is prompt evaluation plus generation as reported by Ollama. Model loading is listed separately. Local inference is not free: it uses this machine's time and power.
- Prompt caching was defeated on every call, so neither policy benefits from running second.
- The data is synthetic and the suite was written by the same author as the router. Results do not transfer to other workloads, models or hardware.

Seed 90210. Source `064df9310a920398`, git not committed. Prompts `2026-12-27.4`. Case IDs: H01, H02, H03, H04, H05, H06, H07, H08, H09, H10, H11, H12, H13, H14, H15, H16, H17, H18, H19, H20, H21, H22, H23, H24, H25, H26, H27, H28, H29, H30, H31, H32.
