# Architecture

AgentROI is one Python package, one local HTTP API and one web page. The core has no dependency on the API or the page.

```mermaid
flowchart LR
  UI[Workbench] -- start, cancel, retry --> API[FastAPI on loopback]
  API -- live events --> UI
  CLI --> CORE
  API --> CORE
  subgraph CORE[Core]
    P[Policy run] --> R[Routing]
    P --> C[Context assembler]
    P --> G[Gates]
    P --> V[Independent verifier]
    P --> T[Read-only tool registry]
  end
  T --> D[(In-memory DuckDB)]
  P --> M[Ollama adapter]
  CORE -- events --> S[(SQLite)]
  E[Evaluator] -. reads references after the run .-> CORE
```

## One run

Both policies go through the same five steps. The base class owns tools, limits, gates, verification and accounting. A policy only decides how evidence is chosen and how text is read.

| Step | What happens |
|---|---|
| Choose evidence | Strong baseline: a model call. AgentROI: a fixed playbook. |
| Measure in SQL | Compare ledger, silver and gold by order ID. The gap is split into parts that add up to the cent. |
| Explain the gap | Two SQL signals allow only one cause. The other two need a line of text to explain them. |
| Recommend | A fixed table maps the cause to a proposal. Nothing is executed. |
| Verify | Different SQL recomputes totals and affected days, and every cited evidence ID is read again. |

## Where a model is needed

| SQL signal | Possible causes | Settled by |
|---|---|---|
| Duplicate rows | Duplicate ingestion | SQL |
| Whole day absent | Missing partition | SQL |
| Some rows missing | Records rejected, or late data | An event code with a matching count, otherwise text |
| Gold differs from silver | Changed calculation, or gold built too early | An event code, otherwise text |

A model never sees a sum to compute and never names a cause. It reads each relevant line and says what that line states, from five fixed meanings. Code derives the cause.

## Gates

A model answer is rejected when it is not valid JSON for the schema, cites an ID that was not supplied, assigns a line to the wrong day, describes a problem SQL rules out, reads two lines as rival causes, cites a row count that contradicts the gap, or claims that nothing explains the gap without having read every candidate line.

Gates check form, support and consistency. They cannot tell that a plausible reading is wrong. The benchmark counts those cases separately as "wrong, yet passed every runtime check".

## Escalation

The small model gets one attempt. The stronger model takes over when a gate fails, the call times out, or the small model finds no cause, because abstaining needs a second opinion. The stronger model gets one repair with the reason for the rejection. After that the discrepancy stays open and the run says so.

## Untrusted text

Log and change text is data. It is labelled as untrusted in the prompt, but the protection is in code: tools not in the registry do not exist, arguments are validated, DuckDB has external access switched off with its configuration locked, and no model output can reach the limits. After each run, any tool call that log text asked for is submitted to the registry as a self-test, and the denial is recorded. The trace labels it as a self-test, not as something a model requested.

## Events

Every decision is an event with a run ID, a sequence number, a policy, a step and a UTC timestamp. `(run_id, seq)` is the primary key, so an event cannot be stored twice, and the page ignores any sequence number it has already applied. After a dropped connection the browser sends its last ID and receives the rest. Events hold the evidence and the model output, but no hidden reasoning: thinking is disabled for models that support it.

## Dependencies

| Package | Why |
|---|---|
| FastAPI, Uvicorn | Typed local API with server-sent events |
| Pydantic | Strict schemas for tools, model output and events |
| DuckDB | Exact SQL in an isolated in-memory database |
| httpx | Streaming calls to Ollama that can be cancelled |
| Next.js, React, Tailwind | The workbench |

No agent framework, chart library or graph library is used. All are permissively licensed (MIT, BSD or Apache 2.0).

## API

OpenAPI is served at `/docs` on the backend port. Errors always have the form `{"error": {"code", "message"}}`. The API binds to 127.0.0.1, accepts only loopback host names, and refuses writes from other web origins. The Ollama address can only be set through the environment.
