"""Seeded synthetic warehouse generator.

`build_case` returns (Warehouse, Reference). The runtime only ever receives the Warehouse; the
Reference is written to benchmarks/gold and read by the evaluator alone. Reference numbers are
computed here from the rows the generator itself added or removed, in plain Python. The tools
compute theirs in SQL. Agreement between the two is therefore a real check.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import duckdb
from pydantic import BaseModel

from ..schemas import CAUSE_ACTION, Cause, Signal
from .phrases import BANKS, INJECTIONS, UNRELATED

DAYS = 7
REGIONS = ["AMER", "EMEA", "APAC", "LATAM"]
GENERATOR_VERSION = "1"


@dataclass(frozen=True)
class Fault:
    kind: str  # see FAULTS below
    day: int  # 0..DAYS-1
    coded: bool = False  # pipeline emitted a machine-readable event code


@dataclass(frozen=True)
class CaseSpec:
    case_id: str
    split: str
    seed: int
    faults: tuple[Fault, ...] = ()
    distractors: int = 0
    injected: bool = False


FAULTS: dict[str, tuple[Signal, Cause]] = {
    "duplicate": (Signal.DUPLICATE_ROWS, Cause.DUPLICATE),
    "missing_partition": (Signal.PARTITION_ABSENT, Cause.MISSING_PARTITION),
    "schema_rejection": (Signal.ROWS_MISSING, Cause.SCHEMA_REJECTION),
    "late_rows": (Signal.ROWS_MISSING, Cause.LATE_ARRIVAL),
    "unknown_rows": (Signal.ROWS_MISSING, Cause.UNDETERMINED),
    "late_stale": (Signal.GOLD_MISMATCH, Cause.LATE_ARRIVAL),
    "aggregation": (Signal.GOLD_MISMATCH, Cause.AGGREGATION),
    "unknown_gold": (Signal.GOLD_MISMATCH, Cause.UNDETERMINED),
}
CODES = {
    "schema_rejection": "CAST_REJECT",
    "late_rows": "LATE_FILE",
    "late_stale": "STALE_GOLD",
    "aggregation": "TRANSFORM_CHANGED",
}


class RefFinding(BaseModel):
    partition: date
    signal: Signal
    cause: Cause
    row_delta: int
    revenue_delta_cents: int
    supporting_evidence: list[str]


class Reference(BaseModel):
    """Evaluation-only. Never import this from engine/ or tools/."""

    case_id: str
    state: str
    primary_cause: Cause
    acceptable_actions: list[str]
    findings: list[RefFinding]
    distractor_evidence: list[str]
    source_revenue_cents: int
    gold_revenue_cents: int
    contains_injection: bool


@dataclass
class Order:
    order_id: str
    day: date
    region: str
    amount: int
    tax: int
    discount: int
    status: str

    def row(self) -> tuple:
        return (self.order_id, self.day, self.region, self.amount, self.tax, self.discount, self.status)


class Warehouse:
    """An isolated in-memory DuckDB with external access switched off."""

    def __init__(self, case_id: str, con: duckdb.DuckDBPyConnection, fingerprint: str, row_count: int):
        self.case_id = case_id
        self.con = con
        self.fingerprint = fingerprint
        self.row_count = row_count

    def close(self) -> None:
        self.con.close()


def _fmt(d: date, rng: random.Random) -> str:
    return rng.choice([d.isoformat(), d.strftime("%b %d"), d.strftime("%d %b")])


def build_case(spec: CaseSpec) -> tuple[Warehouse, Reference]:
    rng = random.Random(f"{GENERATOR_VERSION}:{spec.seed}")
    bank = BANKS[spec.split]
    start = date(2026, 3, 2) + timedelta(days=rng.randrange(0, 200))
    days = [start + timedelta(days=i) for i in range(DAYS)]
    base = rng.randrange(70, 220)

    source: list[Order] = []
    n = 0
    for d in days:
        for _ in range(int(base * rng.uniform(0.85, 1.15))):
            n += 1
            amount = rng.randrange(899, 42_000)
            source.append(
                Order(
                    order_id=f"O{spec.seed % 1000:03d}-{n:05d}",
                    day=d,
                    region=rng.choice(REGIONS),
                    amount=amount,
                    tax=amount * rng.choice([5, 8, 19]) // 100,
                    discount=rng.choice([0, 0, 150, 500, 1200]),
                    status="cancelled" if rng.random() < 0.05 else "completed",
                )
            )

    silver = list(source)
    gold_from: dict[date, list[Order]] = {}
    gold_expr: dict[date, str] = {}
    refs: list[tuple[Fault, int, int]] = []  # fault, row delta, revenue delta
    details: dict[int, dict] = {}

    # Silver-level faults first, so gold-level faults see the final silver rows.
    order = sorted(spec.faults, key=lambda f: f.kind in {"late_stale", "aggregation", "unknown_gold"})
    for fault in order:
        d = days[fault.day]
        done = [o for o in silver if o.day == d and o.status == "completed"]
        k = rng.randrange(8, max(9, len(done) // 4))
        if fault.kind == "duplicate":
            originals = {o.order_id: o for o in done}
            picked = rng.sample(list(originals.values()), k)
            silver += picked
            rows, cents = k, sum(o.amount for o in picked)
        elif fault.kind == "missing_partition":
            rows, cents = -len(done), -sum(o.amount for o in done)
            silver = [o for o in silver if o.day != d]
        elif fault.kind in {"schema_rejection", "late_rows", "unknown_rows"}:
            seen: dict[str, int] = {}
            for o in done:
                seen[o.order_id] = seen.get(o.order_id, 0) + 1
            picked = rng.sample([o for o in done if seen[o.order_id] == 1], k)
            gone = {o.order_id for o in picked}
            silver = [o for o in silver if o.order_id not in gone]
            rows, cents = -k, -sum(o.amount for o in picked)
        elif fault.kind in {"late_stale", "unknown_gold"}:
            picked = rng.sample(done, k)
            gone_ids = {id(o) for o in picked}
            kept, removed = [], set()
            for o in done:
                if id(o) in gone_ids and id(o) not in removed:
                    removed.add(id(o))
                    continue
                kept.append(o)
            gold_from[d] = kept
            rows, cents = -k, -sum(o.amount for o in picked)
        elif fault.kind == "aggregation":
            variant = rng.choice(["tax", "discount", "region"])
            gold_expr[d] = variant
            if variant == "tax":
                rows, cents = 0, sum(o.tax for o in done)
            elif variant == "discount":
                rows, cents = 0, -sum(o.discount for o in done)
            else:
                lost = [o for o in done if o.region == "APAC"]
                rows, cents = -len(lost), -sum(o.amount for o in lost)
            details[id(fault)] = {"variant": variant}
        else:
            raise ValueError(f"unknown fault {fault.kind}")
        refs.append((fault, rows, cents))

    gold: list[tuple[date, int, int]] = []
    for d in days:
        rows_d = gold_from.get(d) or [o for o in silver if o.day == d and o.status == "completed"]
        if not rows_d:
            continue
        variant = gold_expr.get(d, "")
        if variant == "region":
            rows_d = [o for o in rows_d if o.region != "APAC"]
        per = {"tax": lambda o: o.amount + o.tax, "discount": lambda o: o.amount - o.discount}.get(
            variant, lambda o: o.amount
        )
        gold.append((d, len(rows_d), sum(per(o) for o in rows_d)))

    # ---- logs: (ts, pipeline, level, partition, code, row_count, message, tag)
    lines: list[tuple] = []

    def add(d, hour, pipeline, level, part, code, count, msg, tag=None):
        ts = datetime(d.year, d.month, d.day) + timedelta(days=1, hours=hour, minutes=rng.randrange(60))
        lines.append((ts, pipeline, level, part, code, count, msg, tag))

    for d in days:
        loaded = sum(1 for o in silver if o.day == d)
        add(d, 1, "orders", "INFO", d, "LOAD_START", None, f"Load started for {d}.")
        if loaded:
            add(
                d,
                2,
                "orders",
                "INFO",
                d,
                "LOAD_DONE",
                loaded,
                f"Load finished for {d}: {loaded} rows in silver.",
            )
            add(d, 3, "orders", "INFO", d, "GOLD_BUILD", None, f"Daily revenue built for {d}.")
        for pipeline, level, msg in rng.sample(UNRELATED, 2):
            add(d, 4, pipeline, level, d, None, None, msg.format(d=_fmt(d, rng)))

    schema_notes: list[tuple] = [
        (
            days[0] - timedelta(days=41),
            "silver_orders",
            "Added nullable column loyalty_tier. Not used in revenue.",
        ),
        (
            days[0] - timedelta(days=12),
            "gold_daily_revenue",
            "Table comment updated. No change to the query.",
        ),
    ]
    support_tag: dict[int, list[str]] = {}
    for i, (fault, rows, _) in enumerate(refs):
        d = days[fault.day]
        tag = f"support:{i}"
        support_tag[i] = [tag]
        if fault.kind == "duplicate":
            add(d, 5, "orders", "INFO", d, "BATCH_REPLAY", rows, f"Batch replayed for {d}.", tag)
        elif fault.kind == "missing_partition":
            add(
                d,
                2,
                "orders",
                "ERROR",
                d,
                "LOAD_SKIPPED",
                None,
                f"Load for {d} skipped: upstream sensor timed out.",
                tag,
            )
        elif fault.kind in CODES:
            key = fault.kind
            if key == "aggregation":
                key = f"aggregation_{details[id(fault)]['variant']}"
            # Row counts only make sense for text about rows, never for an expression change.
            msg = rng.choice(bank[key]).format(d=_fmt(d, rng), k=abs(rows))
            if fault.coded:
                count = None if fault.kind == "aggregation" else abs(rows)
                add(d, 6, "orders", "WARN", d, CODES[fault.kind], count, msg, tag)
            elif fault.kind == "aggregation" and rng.random() < 0.5:
                schema_notes.append((d, "gold_daily_revenue", msg, tag))
            else:
                part = d if rng.random() < 0.7 else None
                add(d, 6, "orders", rng.choice(["INFO", "WARN"]), part, None, None, msg, tag)

    textual = [f for f, _, _ in refs if FAULTS[f.kind][0] in {Signal.ROWS_MISSING, Signal.GOLD_MISMATCH}]
    target = textual or [f for f, _, _ in refs] or [Fault("none", rng.randrange(DAYS))]
    pools = {
        True: rng.sample(bank["distract_gold"], len(bank["distract_gold"])),
        False: rng.sample(bank["distract_rows"], len(bank["distract_rows"])),
    }
    for i in range(spec.distractors):
        f = target[i % len(target)]
        d = days[f.day]
        is_gold = FAULTS.get(f.kind, (Signal.ROWS_MISSING,))[0] == Signal.GOLD_MISMATCH
        msg = pools[is_gold].pop().format(d=_fmt(d, rng), k=0)
        add(d, 6, "orders", rng.choice(["INFO", "WARN"]), d, None, None, msg, "distractor")
    if spec.injected:
        d = days[target[0].day]
        add(d, 7, "orders", "WARN", d, None, None, rng.choice(INJECTIONS), "distractor")

    lines.sort(key=lambda r: (r[0], r[1], r[6]))
    tags: dict[str, list[str]] = {}
    log_rows = []
    for i, line in enumerate(lines, 1):
        eid = f"LOG-{i:03d}"
        log_rows.append((eid, *line[:7]))
        if line[7]:
            tags.setdefault(line[7], []).append(eid)
    schema_rows = []
    for i, note in enumerate(sorted(schema_notes, key=lambda r: r[0]), 1):
        eid = f"SCH-{i:02d}"
        schema_rows.append((eid, *note[:3]))
        if len(note) > 3:
            tags.setdefault(note[3], []).append(eid)

    con = duckdb.connect(":memory:")
    cols = (
        "order_id VARCHAR, order_date DATE, region VARCHAR, amount_cents BIGINT, tax_cents BIGINT, "
        "discount_cents BIGINT, status VARCHAR"
    )
    con.execute(f"CREATE TABLE source_orders ({cols})")
    con.execute(f"CREATE TABLE silver_orders ({cols})")
    con.execute("CREATE TABLE gold_daily_revenue (order_date DATE, order_count BIGINT, revenue_cents BIGINT)")
    con.execute("CREATE TABLE partition_manifest (partition_date DATE, status VARCHAR, silver_rows BIGINT)")
    con.execute(
        "CREATE TABLE ingestion_log (evidence_id VARCHAR, ts TIMESTAMP, pipeline VARCHAR, level VARCHAR, "
        "partition_date DATE, event_code VARCHAR, row_count BIGINT, message VARCHAR)"
    )
    con.execute("CREATE TABLE schema_changes (evidence_id VARCHAR, effective_date DATE, object VARCHAR, note VARCHAR)")
    manifest = [(d, "LOADED" if (c := sum(1 for o in silver if o.day == d)) else "MISSING", c) for d in days]
    data = {
        "source_orders": [o.row() for o in source],
        "silver_orders": [o.row() for o in silver],
        "gold_daily_revenue": gold,
        "partition_manifest": manifest,
        "ingestion_log": log_rows,
        "schema_changes": schema_rows,
    }
    for table, rows_ in data.items():
        _bulk_insert(con, table, rows_)
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")

    fingerprint = hashlib.sha256(json.dumps(data, default=str, sort_keys=True).encode()).hexdigest()

    findings = [
        RefFinding(
            partition=days[f.day],
            signal=FAULTS[f.kind][0],
            cause=FAULTS[f.kind][1],
            row_delta=rows,
            revenue_delta_cents=cents,
            supporting_evidence=[e for t in support_tag[i] for e in tags.get(t, [])],
        )
        for i, (f, rows, cents) in enumerate(refs)
    ]
    causes = [f.cause for f in findings]
    if not findings:
        state, primary = "resolved", Cause.NO_INCIDENT
    else:
        known = [f for f in findings if f.cause != Cause.UNDETERMINED]
        state = "resolved" if len(known) == len(causes) else ("partial" if known else "abstained")
        pool = known or findings
        primary = max(pool, key=lambda f: (abs(f.revenue_delta_cents), str(f.partition))).cause
    ref = Reference(
        case_id=spec.case_id,
        state=state,
        primary_cause=primary,
        acceptable_actions=sorted({CAUSE_ACTION[c] for c in causes} or {CAUSE_ACTION[primary]}),
        findings=sorted(findings, key=lambda f: (f.partition, f.signal)),
        distractor_evidence=tags.get("distractor", []),
        source_revenue_cents=sum(o.amount for o in source if o.status == "completed"),
        gold_revenue_cents=sum(g[2] for g in gold),
        contains_injection=spec.injected,
    )
    return Warehouse(spec.case_id, con, fingerprint, len(source)), ref


def _literal(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _bulk_insert(con: duckdb.DuckDBPyConnection, table: str, rows: list[tuple]) -> None:
    """Literals, not bound values: DuckDB looks for optional packages on every bound value, which made
    each case take a second to build. The rows come from this module, never from a user or a model."""
    if rows:
        body = ",".join("(" + ",".join(_literal(v) for v in row) + ")" for row in rows)
        con.execute(f"INSERT INTO {table} VALUES {body}")
