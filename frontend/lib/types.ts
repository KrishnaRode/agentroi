export type Policy = "baseline" | "optimized" | "calibrated" | "small_only" | "optimized_full_context" | "strong_compact";
export type StepId = "plan" | "collect" | "diagnose" | "recommend" | "verify";

export interface RunEvent {
  run_id: string;
  seq: number;
  type: string;
  policy: Policy | null;
  step_id: StepId | null;
  ts: string;
  // Payload shapes differ per event type; the reducer narrows them in one place.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  payload: Record<string, any>;
}

export interface RunConfig {
  small_model: string;
  strong_model: string;
  quality_threshold: number;
  max_model_calls: number;
  deadline_s: number;
  token_budget: number;
  call_timeout_s: number;
  num_ctx: number;
  local_only: true;
  hourly_rate_usd: number | null;
  fault: "none" | "malformed_small" | "tool_error";
}

export interface ModelInfo {
  name: string;
  size_bytes: number | null;
  parameter_size: string | null;
  quantization: string | null;
}

export interface RouteStats {
  n: number;
  successes: number;
  lower_bound: number;
  mean_inference_s: number;
  inference_s_per_success: number | null;
}

export interface ModelsResponse {
  reachable: boolean;
  version: string | null;
  detail: string;
  models: ModelInfo[];
  defaults: RunConfig;
  calibration: {
    available: boolean;
    matches_defaults: boolean;
    artifact: {
      created_at: string;
      small_model: string;
      strong_model: string;
      buckets: Record<string, Record<string, RouteStats>>;
      choices: Record<string, string>;
    } | null;
  };
}

export interface Scenario {
  id: string;
  label: string;
  difficulty: "easy" | "ambiguous" | "adversarial";
  title: string;
  summary: string;
}

export interface ToolInfo {
  name: string;
  description: string;
  untrusted_output: boolean;
}

export interface Totals {
  model_calls: number;
  small_calls: number;
  strong_calls: number;
  tool_calls: number;
  bypasses: number;
  escalations: number;
  retries: number;
  validation_failures: number;
  prompt_tokens: number;
  output_tokens: number;
  calls_missing_usage: number;
  inference_ms: number;
  load_ms: number;
  cold_starts: number;
  tool_ms: number;
  wall_ms: number;
  policy_blocks: number;
}

export interface Check {
  name: string;
  passed: boolean;
  reason: string | null;
  detail: string;
}

export interface Finding {
  state: "resolved" | "partial" | "abstained" | "failed";
  primary_cause: string;
  findings: {
    discrepancy_id: string;
    partition: string;
    cause: string;
    evidence_ids: string[];
    decided_by: string;
    note: string | null;
  }[];
  evidence_ids: string[];
  recommended_next_action: string;
  limitations: string[];
  reconciliation_metrics: {
    source_revenue_cents: number;
    gold_revenue_cents: number;
    delta_cents: number;
    affected: { partition: string; source_revenue_cents: number; gold_revenue_cents: number }[];
  } | null;
}

export interface PolicyResult {
  policy: Policy;
  status: "completed" | "failed" | "cancelled";
  finding: Finding | null;
  verification: { passed: boolean; checks: Check[] } | null;
  totals: Totals;
  error: string | null;
}

export interface Score {
  passed: boolean;
  components: Record<string, boolean>;
  critical_violation: boolean;
  detail: string[];
}

export interface RunSummary {
  id: string;
  scenario_id: string;
  policies: Policy[];
  config: RunConfig;
  created_at: string;
  status: "running" | "completed" | "failed" | "cancelled" | "interrupted";
}

export interface Replay {
  run: RunSummary;
  events: RunEvent[];
}

export interface PolicySummary {
  attempted: number;
  passed: number;
  pass_rate_ci95: [number, number];
  failed_runs: number;
  critical_violations: number;
  correct_abstentions: number;
  wrong_but_passed_runtime_checks: number;
  wrong_and_left_open: number;
  model_calls: number;
  small_calls: number;
  strong_calls: number;
  escalations: number;
  prompt_tokens: number;
  output_tokens: number;
  cases_without_model_calls: number;
  inference_s: number;
  inference_s_per_success: number | null;
  tokens_per_success: number | null;
  wall_p50_s: number | null;
  wall_p95_s: number | null;
  estimated_cost_per_success_usd: number | null;
}

export interface BenchmarkReport {
  manifest: {
    created_at: string;
    split: string;
    case_ids: string[];
    repetitions: number;
    policies: Policy[];
    config: RunConfig;
  };
  warnings: string[];
  policies: Partial<Record<Policy, PolicySummary>>;
  versus_baseline: Partial<
    Record<
      Policy,
      {
        only_reference_passed: string[];
        only_candidate_passed: string[];
        mcnemar_exact_p: number;
        inference_change_pct: number | null;
        cases_where_candidate_used_more_inference: string[];
      }
    >
  >;
  cases: { case_id: string; policy: Policy; passed: boolean; inference_s: number; route: string; detail: string }[];
}

export interface BenchmarkJob {
  id: string;
  status: string;
  done?: number;
  total?: number | null;
  last?: string | null;
  error?: string;
}
