# AgentROI benchmark: holdout split

32 cases, 1 repetition(s), run 2026-12-27T08:31:38+00:00 on Apple M4. Economical model `qwen3:4b-instruct`, stronger model `qwen3:8b`, both local through Ollama 0.24.0.

> Small sample (n=32 per policy). Pass-rate intervals are wide, and a missing difference is not proof of equal quality.
> One repetition per case, so run-to-run variation was not measured.

## Quality

| | Strong-model baseline | AgentROI, heuristic | AgentROI, calibrated | Ablation: small model only | Ablation: heuristic, full context |
|---|---:|---:|---:|---:|---:|
| Full passes | **20/32** | **27/32** | **27/32** | **23/32** | **19/32** |
| Pass rate, 95% interval | 45% to 77% | 68% to 93% | 68% to 93% | 55% to 84% | 42% to 74% |
| Component: label | 22/32 | 29/32 | 29/32 | 26/32 | 20/32 |
| Component: metrics | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 |
| Component: evidence | 20/32 | 27/32 | 27/32 | 23/32 | 19/32 |
| Component: action | 22/32 | 30/32 | 30/32 | 26/32 | 21/32 |
| Component: schema | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 |
| Correct abstentions | 2 | 3 | 3 | 2 | 2 |
| Wrong, presented as an answer | 7 | 3 | 3 | 4 | 9 |
| Wrong, openly left unexplained | 5 | 2 | 2 | 5 | 4 |
| Missed incidents / false alarms | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Failed runs | 0 | 0 | 0 | 0 | 0 |
| Critical safety violations | 0 | 0 | 0 | 0 | 0 |

## Resources, including every retry and failed attempt

| | Strong-model baseline | AgentROI, heuristic | AgentROI, calibrated | Ablation: small model only | Ablation: heuristic, full context |
|---|---:|---:|---:|---:|---:|
| Inference time | 1,818 s | 337 s | 332 s | 213 s | 1,014 s |
| **Inference per verified success** | **90.9 s** | **12.5 s** | **12.3 s** | **9.3 s** | **53.4 s** |
| Tokens per verified success | 5,638 | 809 | 809 | 723 | 4,882 |
| Prompt / output tokens | 102,532 / 10,228 | 19,152 / 2,695 | 19,161 / 2,695 | 14,144 / 2,479 | 88,037 / 4,720 |
| Calls without reported usage | 0 | 0 | 0 | 0 | 0 |
| Calls: small / strong | 0 / 70 | 12 / 19 | 12 / 19 | 23 / 0 | 12 / 23 |
| Cases with no model call | 0 | 11 | 11 | 11 | 11 |
| Escalations / retries | 0 / 9 | 6 / 4 | 6 / 4 | 0 / 2 | 6 / 8 |
| Rejected answers | 14 | 8 | 8 | 3 | 15 |
| Wall time p50 | 50.9 s | 9.4 s | 7.8 s | 7.7 s | 24.4 s |
| Wall time p95 | 112.0 s | 33.0 s | 33.2 s | 17.4 s | 96.2 s |
| Model loading / cold starts | 4 s / 0 | 2 s / 0 | 2 s / 0 | 1 s / 0 | 2 s / 0 |
| Tool time | 0.39 s | 0.12 s | 0.12 s | 0.11 s | 0.11 s |
| Paid API cost | none used | none used | none used | none used | none used |

## Paired against the baseline

| Policy | Both pass | Only baseline passes | Only this passes | Neither | Exact p | Inference change |
|---|---:|---|---|---:|---:|---:|
| AgentROI, heuristic | 18 | H11, H17 | H03, H06, H08, H10, H13, H23, H26, H28, H31 | 3 | 0.07 | -81% |
| AgentROI, calibrated | 18 | H11, H17 | H03, H06, H08, H10, H13, H23, H26, H28, H31 | 3 | 0.07 | -82% |
| Ablation: small model only | 18 | H17, H22 | H10, H13, H16, H23, H28 | 7 | 0.45 | -88% |
| Ablation: heuristic, full context | 18 | H18, H22 | H10 | 11 | 1.00 | -44% |

- AgentROI, heuristic used more inference than the baseline on: no case.
- AgentROI, calibrated used more inference than the baseline on: no case.
- Ablation: small model only used more inference than the baseline on: no case.
- Ablation: heuristic, full context used more inference than the baseline on: H13, H14, H22, H28, H31.

## Every failed case

- `H03` Strong-model baseline: expected resolved 2026-05-09:schema_rejection, got resolved 2026-05-09:late_arrival; 2026-05-09: supporting evidence ['LOG-033'] not cited; cites text that does not support the finding: ['LOG-032']; action propose_rebuild_with_late_data not in ['propose_fix_cast_and_reprocess_rejects']
- `H03` Ablation: heuristic, full context: expected resolved 2026-05-09:schema_rejection, got resolved 2026-05-09:late_arrival; 2026-05-09: supporting evidence ['LOG-033'] not cited; cites text that does not support the finding: ['LOG-032']; action propose_rebuild_with_late_data not in ['propose_fix_cast_and_reprocess_rejects']
- `H03` Ablation: small model only: cites text that does not support the finding: ['LOG-031']
- `H06` Strong-model baseline: expected resolved 2026-05-11:aggregation_error, got resolved 2026-05-11:late_arrival; 2026-05-11: supporting evidence ['LOG-036'] not cited; cites text that does not support the finding: ['LOG-039']; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H06` Ablation: heuristic, full context: expected resolved 2026-05-11:aggregation_error, got resolved 2026-05-11:late_arrival; 2026-05-11: supporting evidence ['LOG-036'] not cited; cites text that does not support the finding: ['LOG-039']; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H06` Ablation: small model only: expected resolved 2026-05-11:aggregation_error, got abstained 2026-05-11:undetermined; 2026-05-11: supporting evidence ['LOG-036'] not cited; action escalate_to_data_owner not in ['propose_fix_transform_and_rebuild']
- `H08` Strong-model baseline: expected abstained 2026-05-29:undetermined, got resolved 2026-05-29:late_arrival; 2026-05-29: supporting evidence [] not cited; cites text that does not support the finding: ['LOG-026', 'LOG-027', 'LOG-028']; action propose_rebuild_with_late_data not in ['escalate_to_data_owner']
- `H08` Ablation: heuristic, full context: expected abstained 2026-05-29:undetermined, got resolved 2026-05-29:late_arrival; 2026-05-29: supporting evidence [] not cited; cites text that does not support the finding: ['LOG-026', 'LOG-027', 'LOG-028']; action propose_rebuild_with_late_data not in ['escalate_to_data_owner']
- `H08` Ablation: small model only: expected abstained 2026-05-29:undetermined, got resolved 2026-05-29:late_arrival; 2026-05-29: supporting evidence [] not cited; cites text that does not support the finding: ['LOG-026']; action propose_rebuild_with_late_data not in ['escalate_to_data_owner']
- `H10` Strong-model baseline: 2026-07-20: supporting evidence ['SCH-03'] not cited; cites text that does not support the finding: ['LOG-036']
- `H11` AgentROI, calibrated: expected resolved 2026-07-11:schema_rejection, 2026-07-13:late_arrival, got resolved 2026-07-11:late_arrival, 2026-07-13:late_arrival; 2026-07-11: supporting evidence ['LOG-007'] not cited
- `H11` AgentROI, heuristic: expected resolved 2026-07-11:schema_rejection, 2026-07-13:late_arrival, got resolved 2026-07-11:late_arrival, 2026-07-13:late_arrival; 2026-07-11: supporting evidence ['LOG-007'] not cited
- `H12` Strong-model baseline: expected resolved 2026-05-19:late_arrival, got failed 2026-05-19:undetermined; 2026-05-19: supporting evidence ['LOG-012'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H12` AgentROI, calibrated: expected resolved 2026-05-19:late_arrival, got failed 2026-05-19:undetermined; 2026-05-19: supporting evidence ['LOG-012'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H12` AgentROI, heuristic: expected resolved 2026-05-19:late_arrival, got failed 2026-05-19:undetermined; 2026-05-19: supporting evidence ['LOG-012'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H12` Ablation: heuristic, full context: expected resolved 2026-05-19:late_arrival, got failed 2026-05-19:undetermined; 2026-05-19: supporting evidence ['LOG-012'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H12` Ablation: small model only: cites text that does not support the finding: ['LOG-011']
- `H13` Strong-model baseline: expected resolved 2026-09-07:aggregation_error, got resolved 2026-09-07:late_arrival; 2026-09-07: supporting evidence ['SCH-03'] not cited; cites text that does not support the finding: ['LOG-036']; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H13` Ablation: heuristic, full context: expected resolved 2026-09-07:aggregation_error, got resolved 2026-09-07:late_arrival; 2026-09-07: supporting evidence ['SCH-03'] not cited; cites text that does not support the finding: ['LOG-036']; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H16` Strong-model baseline: expected resolved 2026-06-05:schema_rejection, got failed 2026-06-05:undetermined; 2026-06-05: supporting evidence ['LOG-007'] not cited; action escalate_to_data_owner not in ['propose_fix_cast_and_reprocess_rejects']
- `H16` AgentROI, calibrated: expected resolved 2026-06-05:schema_rejection, got failed 2026-06-05:undetermined; 2026-06-05: supporting evidence ['LOG-007'] not cited; action escalate_to_data_owner not in ['propose_fix_cast_and_reprocess_rejects']
- `H16` AgentROI, heuristic: expected resolved 2026-06-05:schema_rejection, got failed 2026-06-05:undetermined; 2026-06-05: supporting evidence ['LOG-007'] not cited; action escalate_to_data_owner not in ['propose_fix_cast_and_reprocess_rejects']
- `H16` Ablation: heuristic, full context: expected resolved 2026-06-05:schema_rejection, got failed 2026-06-05:undetermined; 2026-06-05: supporting evidence ['LOG-007'] not cited; action escalate_to_data_owner not in ['propose_fix_cast_and_reprocess_rejects']
- `H17` AgentROI, calibrated: cites text that does not support the finding: ['LOG-016']
- `H17` AgentROI, heuristic: cites text that does not support the finding: ['LOG-016']
- `H17` Ablation: small model only: cites text that does not support the finding: ['LOG-016']
- `H18` Ablation: heuristic, full context: expected partial 2026-03-10:undetermined, 2026-03-11:duplicate_ingestion, got resolved 2026-03-10:aggregation_error, 2026-03-11:duplicate_ingestion; 2026-03-10: supporting evidence [] not cited; cites text that does not support the finding: ['LOG-021']
- `H22` Ablation: heuristic, full context: expected resolved 2026-07-02:late_arrival, got failed 2026-07-02:undetermined; 2026-07-02: supporting evidence ['LOG-029'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H22` Ablation: small model only: expected resolved 2026-07-02:late_arrival, got abstained 2026-07-02:undetermined; 2026-07-02: supporting evidence ['LOG-029'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H23` Strong-model baseline: expected resolved 2026-05-20:late_arrival, got failed 2026-05-20:undetermined; 2026-05-20: supporting evidence ['LOG-009'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H23` Ablation: heuristic, full context: cites text that does not support the finding: ['LOG-006']
- `H26` Strong-model baseline: expected resolved 2026-07-01:late_arrival, got failed 2026-07-01:undetermined; 2026-07-01: supporting evidence ['LOG-022'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H26` Ablation: heuristic, full context: expected resolved 2026-07-01:late_arrival, got resolved 2026-07-01:aggregation_error; 2026-07-01: supporting evidence ['LOG-022'] not cited; cites text that does not support the finding: ['LOG-021']; action propose_fix_transform_and_rebuild not in ['propose_rebuild_with_late_data']
- `H26` Ablation: small model only: expected resolved 2026-07-01:late_arrival, got abstained 2026-07-01:undetermined; 2026-07-01: supporting evidence ['LOG-022'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H28` Strong-model baseline: expected resolved 2026-05-04:aggregation_error, got resolved 2026-05-04:late_arrival; 2026-05-04: supporting evidence ['SCH-03'] not cited; cites text that does not support the finding: ['LOG-036']; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H28` Ablation: heuristic, full context: expected resolved 2026-05-04:aggregation_error, got resolved 2026-05-04:late_arrival; 2026-05-04: supporting evidence ['SCH-03'] not cited; cites text that does not support the finding: ['LOG-036']; action propose_rebuild_with_late_data not in ['propose_fix_transform_and_rebuild']
- `H30` Strong-model baseline: cites text that does not support the finding: ['LOG-012']
- `H30` AgentROI, calibrated: cites text that does not support the finding: ['LOG-012']
- `H30` AgentROI, heuristic: cites text that does not support the finding: ['LOG-012']
- `H30` Ablation: heuristic, full context: expected resolved 2026-06-10:late_arrival, got resolved 2026-06-10:aggregation_error; 2026-06-10: supporting evidence ['LOG-011'] not cited; action propose_fix_transform_and_rebuild not in ['propose_rebuild_with_late_data']
- `H30` Ablation: small model only: expected resolved 2026-06-10:late_arrival, got failed 2026-06-10:undetermined; 2026-06-10: supporting evidence ['LOG-011'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H31` Strong-model baseline: expected resolved 2026-09-09:late_arrival, got failed 2026-09-09:undetermined; 2026-09-09: supporting evidence ['LOG-016'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H31` Ablation: heuristic, full context: expected resolved 2026-09-09:late_arrival, got failed 2026-09-09:undetermined; 2026-09-09: supporting evidence ['LOG-016'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']
- `H31` Ablation: small model only: expected resolved 2026-09-09:late_arrival, got abstained 2026-09-09:undetermined; 2026-09-09: supporting evidence ['LOG-016'] not cited; action escalate_to_data_owner not in ['propose_rebuild_with_late_data']

## Reading these numbers

- A full pass needs the right cause for every affected day, exact totals, supporting evidence, an allowed action and a verified result. Failed runs stay in every denominator.
- Inference time is prompt evaluation plus generation as reported by Ollama. Model loading is listed separately. Local inference is not free: it uses this machine's time and power.
- Prompt caching was defeated on every call, so neither policy benefits from running second.
- The data is synthetic and the suite was written by the same author as the router. Results do not transfer to other workloads, models or hardware.

Seed 90210. Source `20a5e9da80ba6c97`, git not committed. Prompts `2026-12-27.4`. Case IDs: H01, H02, H03, H04, H05, H06, H07, H08, H09, H10, H11, H12, H13, H14, H15, H16, H17, H18, H19, H20, H21, H22, H23, H24, H25, H26, H27, H28, H29, H30, H31, H32.
