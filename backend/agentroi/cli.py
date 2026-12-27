"""Command line entry point. Everything the UI does can be done from here."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from .engine.prompts import PROMPT_VERSION
from .engine.routing import artifact_matches, load_artifact
from .engine.run_policy import run_policy
from .evals.calibrate import calibrate
from .evals.report import to_markdown, write_report
from .evals.runner import ALL_POLICIES, Record, run_suite
from .evals.scoring import score
from .fixtures.suites import DEFAULT_SEEDS, SCENARIO_BY_ID, open_warehouse, reference_for, suite
from .providers.ollama import OllamaAdapter
from .schemas import RunConfig
from .settings import Settings, load_settings


def artifact_path(s: Settings) -> Path:
    return s.benchmarks_dir / "calibration" / "route-policy.json"


def make_config(s: Settings, a: argparse.Namespace) -> RunConfig:
    updates = {
        k: v
        for k, v in {
            "small_model": getattr(a, "small", None),
            "strong_model": getattr(a, "strong", None),
            "hourly_rate_usd": getattr(a, "hourly_rate", None),
        }.items()
        if v is not None
    }
    return RunConfig.model_validate({**s.default_config().model_dump(), **updates})


async def require_models(models: OllamaAdapter, config: RunConfig) -> None:
    health = await models.health()
    if not health.reachable:
        sys.exit(health.detail)
    have = {m.name for m in health.models} | {m.name.removesuffix(":latest") for m in health.models}
    missing = [m for m in dict.fromkeys([config.small_model, config.strong_model]) if m not in have]
    if missing:
        sys.exit("Missing models. Run:\n" + "\n".join(f"  ollama pull {m}" for m in missing))


def cmd_models(s: Settings, a: argparse.Namespace) -> None:
    print(asyncio.run(OllamaAdapter(s.ollama_base_url).health()).model_dump_json(indent=2))


def cmd_demo(s: Settings, a: argparse.Namespace) -> None:
    config = make_config(s, a)
    scenario = SCENARIO_BY_ID[a.scenario]
    models = OllamaAdapter(s.ollama_base_url)
    artifact = load_artifact(artifact_path(s))

    def emit(type_: str, policy: str, step: str | None, p: dict[str, Any]) -> None:
        if type_ == "route_selected":
            d = p["decision"]
            print(f"  {step:<9} {d['strategy']:<13} {','.join(d['selection_reason_codes'])}: {p['why']}")
        elif type_ == "model_completed":
            u = p["usage"]
            print(f"            {p['model']}: {u['prompt_tokens']} in, {u['output_tokens']} out, {u['wall_ms']:.0f} ms")
        elif type_ in {"escalation", "policy_blocked"}:
            print(f"            {type_}: {p['reason']}: {p['detail']}")
        elif type_ == "guardrail_probe":
            print(f"            probe: {p['requested']} requested by {p['evidence_id']}, denied={p['denied']}")

    async def go() -> None:
        await require_models(models, config)
        print(f"{scenario.title}  [synthetic data]\n")
        ref = reference_for(scenario.spec)
        for policy in a.policies:
            print(policy)
            result = await run_policy(
                policy, open_warehouse(scenario.spec), models, config, emit=emit, artifact=artifact
            )
            s_, t, f = score(result, ref), result.totals, result.finding
            print(f"  -> {f.state if f else result.status}: " + (result.error or ""), end="")
            print(", ".join(f"{x.partition} {x.cause.value} {x.evidence_ids}" for x in f.findings) if f else "")
            print(
                f"  -> matches reference: {'yes' if s_.passed else 'NO ' + '; '.join(s_.detail)} | "
                f"{t.model_calls} calls, {t.prompt_tokens + t.output_tokens} tokens, "
                f"{t.inference_ms / 1000:.1f} s inference, {t.wall_ms / 1000:.1f} s wall\n"
            )

    asyncio.run(go())


def cmd_generate(s: Settings, a: argparse.Namespace) -> None:
    seed = DEFAULT_SEEDS[a.split] if a.seed is None else a.seed
    public, gold = [], []
    for spec in suite(a.split, seed):
        w = open_warehouse(spec)
        public.append({"case_id": spec.case_id, "dataset_fingerprint": w.fingerprint, "source_rows": w.row_count})
        gold.append(reference_for(spec).model_dump(mode="json"))
        w.close()
    out = Path(a.out) if a.out else s.benchmarks_dir
    for folder, body in (("manifests", {"split": a.split, "seed": seed, "cases": public}), ("gold", gold)):
        path = out / folder / f"{a.split}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=2))
        print(f"wrote {path}")


def cmd_calibrate(s: Settings, a: argparse.Namespace) -> None:
    config = make_config(s, a)
    models = OllamaAdapter(s.ollama_base_url)
    path = artifact_path(s)

    def show(r: Record, route: str) -> None:
        mark = "pass" if r.score.passed else "FAIL"
        print(f"{r.case_id} {route:<11} {mark} {r.result.diagnosis_bucket} {'; '.join(r.score.detail)}", flush=True)

    async def go():
        await require_models(models, config)
        return await calibrate(models, config, path.parent / "traces.jsonl", a.seed, show)

    artifact = asyncio.run(go())
    path.write_text(artifact.model_dump_json(indent=2))
    for bucket, stats in artifact.buckets.items():
        cells = ", ".join(f"{r} {x.successes}/{x.n} at {x.mean_inference_s:.1f} s" for r, x in stats.items())
        print(f"{bucket:<26} {cells}  ->  {artifact.choices[bucket]}: {artifact.choice_reasons[bucket]}")
    print(f"wrote {path}")


def cmd_evaluate(s: Settings, a: argparse.Namespace) -> None:
    config = make_config(s, a)
    models = OllamaAdapter(s.ollama_base_url)
    artifact = load_artifact(artifact_path(s))
    if "calibrated" in a.policies and not artifact_matches(artifact, config, PROMPT_VERSION):
        sys.exit("No calibration for these models, prompts and settings. Run: agentroi calibrate")
    out = Path(a.out) if a.out else s.benchmarks_dir / "reports" / a.split

    def show(r: Record, i: int, total: int) -> None:
        t = r.result.totals
        print(
            f"[{i}/{total}] {r.case_id} {r.policy:<22} {'pass' if r.score.passed else 'FAIL'} "
            f"{t.inference_ms / 1000:6.1f} s  {'; '.join(r.score.detail)}",
            flush=True,
        )

    async def go():
        await require_models(models, config)
        return await run_suite(out, a.split, a.policies, models, config, artifact, a.seed, a.limit, a.repetitions, show)

    manifest, records = asyncio.run(go())
    print("\n" + to_markdown(write_report(out, manifest, records)))


def cmd_report(s: Settings, a: argparse.Namespace) -> None:
    out = Path(a.dir)
    records = [Record.model_validate_json(x) for x in (out / "records.jsonl").read_text().splitlines() if x]
    print(to_markdown(write_report(out, json.loads((out / "manifest.json").read_text()), records)))


def cmd_serve(s: Settings, a: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("agentroi.api:create_app", factory=True, host="127.0.0.1", port=a.port, log_level="warning")


def main() -> None:
    p = argparse.ArgumentParser(prog="agentroi", description="Every agent decision should earn its cost.")
    sub = p.add_subparsers(required=True)

    def command(name: str, fn, help_: str, models: bool = False) -> argparse.ArgumentParser:
        c = sub.add_parser(name, help=help_)
        c.set_defaults(fn=fn)
        if models:
            c.add_argument("--small", help="economical model tag")
            c.add_argument("--strong", help="stronger model tag")
        return c

    command("models", cmd_models, "show Ollama status and installed models")
    c = command("demo", cmd_demo, "run one scenario with both policies", models=True)
    c.add_argument("--scenario", choices=list(SCENARIO_BY_ID), default="ambiguous")
    c.add_argument("--policies", nargs="+", choices=ALL_POLICIES, default=["baseline", "optimized"])
    c = command("generate", cmd_generate, "write case manifests and evaluation-only references")
    c.add_argument("--split", choices=list(DEFAULT_SEEDS), required=True)
    c.add_argument("--seed", type=int)
    c.add_argument("--out")
    c = command("calibrate", cmd_calibrate, "measure routes on the calibration split", models=True)
    c.add_argument("--seed", type=int)
    c = command("evaluate", cmd_evaluate, "run policies over a split and write the report", models=True)
    c.add_argument("--split", choices=list(DEFAULT_SEEDS), default="holdout")
    c.add_argument("--policies", nargs="+", choices=ALL_POLICIES, default=["baseline", "optimized", "calibrated"])
    c.add_argument("--seed", type=int)
    c.add_argument("--limit", type=int, help="only the first N cases; the report is marked preliminary")
    c.add_argument("--repetitions", type=int, default=1)
    c.add_argument("--hourly-rate", type=float, help="optional USD per hour for a labelled cost estimate")
    c.add_argument("--out")
    c = command("report", cmd_report, "rebuild the report from saved records")
    c.add_argument("dir")
    c = command("serve", cmd_serve, "start the local API on 127.0.0.1")
    c.add_argument("--port", type=int, default=8000)

    a = p.parse_args()
    try:
        settings = load_settings()
    except ValueError as e:
        sys.exit(str(e))
    try:
        a.fn(settings, a)
    except KeyboardInterrupt:
        sys.exit("\nStopped. Finished results are saved; run the same command to continue.")


if __name__ == "__main__":
    main()
