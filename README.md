# AgentROI

### Every agent decision should earn its cost.

**Code first, less text.** AgentROI lets code do the exact work, sends a model only the text that could matter, and checks every answer. It then races an agent that uses the stronger model throughout, on the same task.

**The Sunday Builds. Free AI. Real Problems. Every Sunday.**

![A recorded race: 2,982 tokens for the strong model alone, 671 for AgentROI, both correct](docs/workbench.jpg)

*One recorded run of one demo case, labelled REPLAY in the app. It is not a benchmark result.*

## Quick start

You need [Ollama](https://ollama.com/download), Node.js 20 or newer, and Python 3.11 or newer or [uv](https://docs.astral.sh/uv/).

```bash
./run.sh
```

On Windows use `run.bat`. The first run installs dependencies and asks before downloading two models (7.7 GB in total). After that everything works offline. Then open <http://localhost:3000> and press **Race them live**.

No Node.js, or a smaller machine? Use the command line only:

```bash
./run.sh cli demo --scenario ambiguous
```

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

AgentROI is not the first model router or evaluation harness. [RouteLLM](https://github.com/lm-sys/RouteLLM) learns to route single prompts between a strong and a weak model. [Anthropic](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) and [OpenAI](https://developers.openai.com/api/docs/guides/agent-evals) have published guides on evaluating agents. This project works at the level of a whole workflow: it first asks whether a step needs a model at all, gates every model answer on evidence, and scores the result locally.

None of these organisations is involved in or endorses this project.

## Limitations

The data is synthetic, the sample is small, and the "stronger" model is an 8B local model. Please read [limitations](docs/limitations.md) before quoting a number.

## License

MIT. Dependencies keep their own licenses: FastAPI, Pydantic, DuckDB, Next.js, React and Tailwind CSS are MIT, and Uvicorn and httpx are BSD. The default Qwen3 models are Apache 2.0 and are downloaded separately.
