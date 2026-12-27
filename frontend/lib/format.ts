import type { Policy } from "./types";

export const POLICY_LABEL: Record<Policy, string> = {
  baseline: "Strong model only",
  optimized: "AgentROI",
  calibrated: "AgentROI, calibrated",
  small_only: "Small model only",
  optimized_full_context: "AgentROI, full context",
  strong_compact: "Strong model, trimmed text",
};

export const CAUSE_LABEL: Record<string, string> = {
  no_incident: "No incident",
  duplicate_ingestion: "Duplicate ingestion",
  missing_partition: "Missing partition",
  schema_rejection: "Records rejected on load",
  aggregation_error: "Revenue calculation changed",
  late_arrival: "Late data",
  undetermined: "Not explained by evidence",
};

export const ACTION_LABEL: Record<string, string> = {
  no_action: "No action needed",
  propose_dedupe_and_rebuild: "Propose removing duplicates and rebuilding gold",
  propose_backfill_partition: "Propose backfilling the missing day",
  propose_fix_cast_and_reprocess_rejects: "Propose fixing the type cast and reprocessing rejected records",
  propose_fix_transform_and_rebuild: "Propose fixing the revenue query and rebuilding gold",
  propose_rebuild_with_late_data: "Propose rebuilding with the late data",
  escalate_to_data_owner: "Escalate to the data owner",
};

export const seconds = (ms: number | null | undefined, digits = 1) =>
  ms == null ? "not reported" : `${(ms / 1000).toFixed(digits)} s`;

export const money = (cents: number) =>
  (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });

export const int = (n: number) => n.toLocaleString("en-US");

export const when = (iso: string) =>
  new Date(iso).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
