# Benchmarks

| Folder | Contents |
|---|---|
| `manifests/` | Case IDs, seeds and dataset fingerprints. Safe for the runtime to see. |
| `gold/` | Reference answers for evaluation only. The engine never reads them. |
| `calibration/` | `route-policy.json`, the frozen route policy, and the traces it was computed from. |
| `reports/holdout/` | Manifest, every raw record, and the JSON, CSV and Markdown reports. |
| `reports/holdout-trimmed/` | The follow-up: the stronger model on trimmed text, with AgentROI as a control. |
| `replays/` | Real runs exported from the workbench. |

Run these from the repository root:

```bash
./run.sh cli generate --split holdout
```

```bash
./run.sh cli calibrate
```

```bash
./run.sh cli evaluate --split holdout --policies baseline optimized calibrated --out my-results
```

```bash
./run.sh cli report my-results
```

An interrupted calibration or evaluation continues where it stopped when you run the same command again. An evaluation refuses to mix results from different code, prompts or settings. A new `--seed` gives fresh cases. How it is scored: [methodology](../docs/methodology.md).
