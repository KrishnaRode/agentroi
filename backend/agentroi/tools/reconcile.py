"""Exact reconciliation. Money is integer cents throughout; no model is involved."""

from __future__ import annotations

from datetime import date
from typing import Any

from ..fixtures.generator import Warehouse
from ..schemas import Discrepancy, PartitionMetrics, ReconciliationMetrics, Signal
from .registry import NoArgs, PartitionArgs, rows_as_dicts


def list_partitions(w: Warehouse, _: NoArgs) -> list[dict[str, Any]]:
    return rows_as_dicts(
        w,
        "SELECT 'PART-' || partition_date AS evidence_id, partition_date AS partition, status, silver_rows "
        "FROM partition_manifest ORDER BY partition_date",
    )


def compare_source_target(w: Warehouse, a: PartitionArgs) -> list[dict[str, Any]]:
    return rows_as_dicts(
        w,
        """
        WITH s AS (SELECT order_date d, count(*) n, sum(amount_cents)::BIGINT r FROM source_orders
                   WHERE status = 'completed' GROUP BY 1),
             v AS (SELECT order_date d, count(*) n, sum(amount_cents)::BIGINT r FROM silver_orders
                   WHERE status = 'completed' GROUP BY 1)
        SELECT 'CMP-' || s.d AS evidence_id, s.d AS partition,
               s.n AS source_rows, coalesce(v.n, 0) AS silver_rows, coalesce(g.order_count, 0) AS gold_rows,
               s.r AS source_revenue_cents, coalesce(v.r, 0) AS silver_revenue_cents,
               coalesce(g.revenue_cents, 0) AS gold_revenue_cents
        FROM s LEFT JOIN v ON v.d = s.d LEFT JOIN gold_daily_revenue g ON g.order_date = s.d
        WHERE ?::DATE IS NULL OR s.d = ?::DATE
        ORDER BY s.d
        """,
        [a.partition, a.partition],
    )


def find_duplicate_ids(w: Warehouse, a: PartitionArgs) -> list[dict[str, Any]]:
    return rows_as_dicts(
        w,
        """
        WITH d AS (SELECT order_id, order_date, count(*) - 1 AS extra, any_value(amount_cents) AS amt
                   FROM silver_orders WHERE status = 'completed' AND (?::DATE IS NULL OR order_date = ?::DATE)
                   GROUP BY 1, 2 HAVING count(*) > 1)
        SELECT 'DUP-' || order_date AS evidence_id, order_date AS partition, sum(extra)::BIGINT AS extra_rows,
               sum(extra * amt)::BIGINT AS extra_revenue_cents,
               list_slice(list(order_id ORDER BY order_id), 1, 3) AS sample_ids
        FROM d GROUP BY order_date ORDER BY order_date
        """,
        [a.partition, a.partition],
    )


def find_missing_ids(w: Warehouse, a: PartitionArgs) -> list[dict[str, Any]]:
    return rows_as_dicts(
        w,
        """
        SELECT 'MISS-' || s.order_date AS evidence_id, s.order_date AS partition, count(*) AS missing_rows,
               sum(s.amount_cents)::BIGINT AS missing_revenue_cents,
               list_slice(list(s.order_id ORDER BY s.order_id), 1, 3) AS sample_ids
        FROM source_orders s ANTI JOIN silver_orders v ON v.order_id = s.order_id
        WHERE s.status = 'completed' AND (?::DATE IS NULL OR s.order_date = ?::DATE)
        GROUP BY s.order_date ORDER BY s.order_date
        """,
        [a.partition, a.partition],
    )


def derive_discrepancies(
    compare: list[dict[str, Any]], duplicates: list[dict[str, Any]], missing: list[dict[str, Any]]
) -> list[Discrepancy]:
    """Split each day's gap into parts that add up exactly. Counts can match while rows are wrong, so
    this works from order IDs, not totals."""
    dup = {r["partition"]: r for r in duplicates}
    miss = {r["partition"]: r for r in missing}
    found: list[tuple[date, Signal, int, int, list[str]]] = []
    for c in compare:
        d = c["partition"]
        if d in dup:
            r = dup[d]
            found.append((d, Signal.DUPLICATE_ROWS, r["extra_rows"], r["extra_revenue_cents"], [r["evidence_id"]]))
        if d in miss:
            r = miss[d]
            absent = c["silver_rows"] == 0
            ids = [r["evidence_id"]] + ([f"PART-{d}"] if absent else [])
            sig = Signal.PARTITION_ABSENT if absent else Signal.ROWS_MISSING
            found.append((d, sig, -r["missing_rows"], -r["missing_revenue_cents"], ids))
        rows = c["gold_rows"] - c["silver_rows"]
        cents = c["gold_revenue_cents"] - c["silver_revenue_cents"]
        if rows or cents:
            found.append((d, Signal.GOLD_MISMATCH, rows, cents, [c["evidence_id"]]))
    return [
        Discrepancy(id=f"D{i}", partition=d, signal=s, row_delta=r, revenue_delta_cents=v, evidence_ids=e)
        for i, (d, s, r, v, e) in enumerate(found, 1)
    ]


def build_metrics(compare: list[dict[str, Any]], discrepancies: list[Discrepancy]) -> ReconciliationMetrics:
    bad = {d.partition for d in discrepancies}
    keys = ("source_rows", "gold_rows", "source_revenue_cents", "gold_revenue_cents")
    total = {k: sum(r[k] for r in compare) for k in keys}
    return ReconciliationMetrics(
        **total,
        delta_cents=total["gold_revenue_cents"] - total["source_revenue_cents"],
        affected=[
            PartitionMetrics(partition=r["partition"], **{k: r[k] for k in keys})
            for r in compare
            if r["partition"] in bad
        ],
    )
