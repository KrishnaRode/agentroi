<div align="center">

# AgentROI

### Every agent decision should earn its cost.

Two AI agents work on the same data problem. One uses the larger model from start to finish.
The other runs SQL and fixed rules first, and calls a model only for what they cannot settle.
AgentROI measures the tokens, time and correctness of both.

**Everything runs on your machine through Ollama. No cloud API, no account and no API key.**

[![Local AI](https://img.shields.io/badge/AI-100%25%20local%20(Ollama)-111111?style=flat-square)](#safety)
[![Models](https://img.shields.io/badge/models-qwen3%3A4b%20%C2%B7%20qwen3%3A8b-555555?style=flat-square)](#configuration)
[![Benchmark](https://img.shields.io/badge/benchmark-32%20held--out%20cases-111111?style=flat-square)](#results)
[![Tests](https://img.shields.io/badge/tests-154%20backend%20%C2%B7%2017%20UI-555555?style=flat-square)](#tests)
[![Stack](https://img.shields.io/badge/Next.js%20%C2%B7%20FastAPI%20%C2%B7%20DuckDB-111111?style=flat-square)](#project-layout)
[![License](https://img.shields.io/badge/license-MIT-lightgrey?style=flat-square)](LICENSE)

*The Sunday Builds. Free AI. Real Problems. Every Sunday.*

</div>

---

<div align="center">
<img src="docs/screenshots/race.jpg" alt="A recorded race: 2,982 tokens for the strong model alone, 671 for AgentROI, both correct" width="100%">
<p><em>One recorded run of one demo case, labelled REPLAY in the app. It is not a benchmark result.</em></p>
</div>

---

## At a glance

Over 32 held-out synthetic cases, AgentROI solved 27 and the strong-model-only agent solved 20. AgentROI used 12.5 seconds of model time per correct answer against 90.9, and 809 tokens against 5,638. Most of that difference came from doing exact work in code and sending the model less text. Using a smaller model contributed little. The accuracy lead is not statistically conclusive, and [Results](#results) explains why.

This repository is a working reference example, not a framework. You can run it, change the models, repeat the benchmark and adapt the code. Using it on your own data means changing the SQL checks, the list of causes and the rules.

The full story, with the method and the cases it got wrong, is in the article [I Raced Two AI Agents on the Same Problem. Guess Who Won.](https://medium.com/@rodekrishna/i-raced-two-ai-agents-on-the-same-problem-guess-who-won-aa325311d2f1)

## Quick start

You need [Ollama](https://ollama.com/download), Node.js 20 or newer, and Python 3.11 or newer or [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/KrishnaRode/agentroi.git
cd agentroi
./run.sh
```

On Windows use `run.bat`. The first run installs dependencies and asks before downloading two models (7.7 GB in total). After that everything works offline. Then open <http://localhost:3000> and press **Race them live**.

No Node.js, or a smaller machine? Use the command line only:

```bash
./run.sh cli demo --scenario ambiguous
```

## A look around

| Every step can be opened | The benchmark is in the app |
|---|---|
| <img src="docs/screenshots/trace.jpg" alt="The trace with the small model step open, showing the route, the rule behind it and token counts reported by Ollama"> | <img src="docs/screenshots/benchmark.jpg" alt="Benchmark table comparing five policies over 32 held-out cases"> |
| *The rule that chose the model, what the model was given, and what Ollama reported.* | *Five setups on the same cases, including the ones that did worse.* |

## The problem

Agents often call their largest model for every step: to add numbers, to pick the obvious next tool, to read one log line. They also hand it far more text than the question needs. That is slow and expensive, and a cheaper run only counts if the answer is still right.

AgentROI treats cost and correctness as one question. It runs a warehouse reconciliation incident two ways and reports what each run cost **per verified correct result**.

## How it works

Finance says gold-layer revenue does not match the source ledger. Which days are off, why, and what is safe to do next?

| Step | Strong model only | AgentROI |
|---|---|---|
| Choose evidence | Stronger model | Fixed playbook |
| Measure in SQL | Same tools | Same tools, and logs only if the numbers do not settle it |
| Explain the gap | Stronger model reads everything | SQL or an event code if that proves the cause. Otherwise the small model reads only the lines that could matter |
| Check the answer | Same gates | Same gates. A rejected answer goes to the stronger model |
| Verify | Same independent SQL | Same independent SQL |

No model adds numbers or names a cause. Models read log lines and say what each one states. Code does the rest, for both sides. "The evidence does not explain this" is a valid answer.

Three routing modes are available. **Heuristic** uses fixed rules. **Calibrated** uses success and cost measured per workload on a separate set of cases. Ablations isolate the small model and the context selection.

More detail: [architecture](docs/architecture.md), [methodology](docs/methodology.md).

## Results

32 held-out cases, one run each, December 27, 2026, on an Apple M4 with 24 GB. Small model `qwen3:4b-instruct`, stronger model `qwen3:8b`.

| | Correct | 95% interval | Inference per correct result | Tokens per correct result |
|---|---:|---:|---:|---:|
| Strong model only | 20 of 32 | 45% to 77% | 90.9 s | 5,638 |
| **AgentROI** | 27 of 32 | 68% to 93% | 12.5 s | 809 |
| AgentROI, calibrated | 27 of 32 | 68% to 93% | 12.3 s | 809 |
| Ablation: small model only | 23 of 32 | 55% to 84% | 9.3 s | 723 |
| Ablation: AgentROI, full context | 19 of 32 | 42% to 74% | 53.4 s | 4,882 |

A follow-up the same day gave the stronger model AgentROI's trimmed text and shortcuts, with AgentROI run again beside it:

| | Correct | 95% interval | Inference per correct result | Tokens per correct result |
|---|---:|---:|---:|---:|
| Strong model, trimmed text | 25 of 32 | 61% to 89% | 11.4 s | 720 |
| AgentROI, second run | 27 of 32 | 68% to 93% | 11.1 s | 809 |

What this does and does not show:

- **The gain comes from code and less text, not from the smaller model.** With the same trimmed text, the stronger model alone cost about the same per correct result. With the full log, AgentROI fell from 27 correct to 19.
- **SQL settled 11 of the 32 cases** with no model call, all of them correctly.
- **The small model alone was cheapest per correct result**, but it got four fewer cases right.
- **Calibration changed nothing.** It chose the same routes as the fixed rules.
- **AgentROI was still wrong on 5 cases**, and presented 3 of those as answers. It solved only 1 of the 3 cases with injected instructions. No policy did anything unsafe on them.
- **The quality lead over the baseline is not conclusive** (exact paired p = 0.07). The data is synthetic, and the same author wrote the cases and the router.

Failures, hypotheses and method: [benchmark notes](docs/benchmark-notes.md). Raw records: [main run](benchmarks/reports/holdout/report.md), [follow-up](benchmarks/reports/holdout-trimmed/report.md).

## What running code first offers

- **Lower cost.** SQL or an event code settled 11 of the 32 cases without a model.
- **Repeatable answers.** Cases settled by code give the same answer each time.
- **Traceable answers.** Each cause points to a query result, a rule or a cited log line.
- **Less data in prompts.** The model receives only the lines related to the gap.

The approach has a price. Someone has to write and maintain the rules, and they help only when part of the problem can be computed exactly.

## Reproduce it

```bash
./run.sh cli evaluate --split holdout --out my-results
```

This takes about 45 minutes on an Apple M4 with 24 GB. An interrupted run continues when you repeat the command. Commands for calibration, dataset generation and reports are in [benchmarks](benchmarks/README.md).

## Safety

- Every tool is read-only. Recommendations are proposals, and nothing in the project can carry one out.
- Log text is untrusted. If it asks for a tool, the registry refuses in code, whatever a model says.
- Call, token and time limits are enforced outside the models.
- Everything runs on your machine. There is no telemetry, no cloud provider and no paid fallback.

These protections were tested against the cases in this repository, not against every attack.

## Configuration

Copy `.env.example` to `.env`. Any Ollama model that supports structured output should work, for example:

```bash
AGENTROI_SMALL_MODEL=qwen3:1.7b ./run.sh
```

Other models need their own calibration. The two defaults use about 10 GB of memory when both are loaded.

## Troubleshooting

| Problem | What to do |
|---|---|
| Ollama is not installed or not reachable | Install it from [ollama.com](https://ollama.com/download), then run `./run.sh` again. The script starts Ollama if it is installed. |
| A port is already in use | Run `BACKEND_PORT=8010 FRONTEND_PORT=3010 ./run.sh`, or set both in `.env`. |
| The first race is slow | Ollama is loading the models. Later races start faster. |
| The computer runs short of memory | Choose smaller models in `.env`. The published results apply only to the default pair. |
| Your numbers differ from the ones above | Time depends on the machine. Answers can also vary, because each run adds a random ID to the prompt. |

## Project layout

```text
backend/agentroi/     engine, SQL tools, routing, checks, evaluation, API and CLI
backend/tests/        backend tests
frontend/             the web page
benchmarks/           calibration, reference answers and raw benchmark records
docs/                 architecture, methodology, benchmark notes, limitations, demo script
run.sh, run.bat       launchers
```

## Tests

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy agentroi
```

```bash
cd frontend && npm test && npm run typecheck && npm run lint && npm run build
```

Test doubles exist only in `backend/tests`. One more test runs both policies on real models:

```bash
cd backend && uv run pytest -m live
```

## Prior art

AgentROI builds on published ideas and does not claim a new method.

- [AI Agents That Matter](https://arxiv.org/abs/2407.01502) (Kapoor et al., 2024) argues for reporting agent cost together with accuracy.
- [FrugalGPT](https://arxiv.org/abs/2305.05176) (Chen et al., 2023) and [RouteLLM](https://arxiv.org/abs/2406.18665) (Ong et al., 2024) lower cost by choosing between models.
- [Shi et al. (2023)](https://arxiv.org/abs/2302.00093) show that irrelevant text can lower a model's accuracy.
- [PAL](https://arxiv.org/abs/2211.10435) (Gao et al., 2022) leaves calculation to a program instead of the model.
- [Anthropic](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) and [OpenAI](https://developers.openai.com/api/docs/guides/agent-evals) have published guides on evaluating agents.

This project works at the level of one whole workflow. It asks first whether a step needs a model at all, checks every model answer against evidence, and scores the result locally. None of these authors or organisations is involved in or endorses it.

## Limitations

The data is synthetic, the sample is small, and the "stronger" model is an 8B local model. Please read [limitations](docs/limitations.md) before quoting a number.

## What could come next

- Models that differ more in size or price, where choosing between them may matter more.
- Repeated runs on new cases, to measure how much answers vary.
- Cases written by someone else, or real logs with private details removed.

None of this is built yet.

## Contributing

Issues and pull requests are welcome. Please run the [tests](#tests) first. If a change affects prompts, checks or routing, develop it on the calibration cases and keep the held-out cases for the final measurement.

## License

[MIT](LICENSE) © 2026 Krishna Rode. Dependencies keep their own licenses: FastAPI, Pydantic, DuckDB, Next.js, React and Tailwind CSS are MIT, and Uvicorn and httpx are BSD. The default Qwen3 models are Apache 2.0 and are downloaded separately.

<div align="center"><sub><b>The Sunday Builds</b> · Free AI. Real Problems. Every Sunday.</sub></div>
