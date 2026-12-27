import pytest

from agentroi.fixtures.generator import build_case
from agentroi.fixtures.phrases import CALIBRATION, HOLDOUT
from agentroi.fixtures.suites import SCENARIOS, suite
from agentroi.schemas import SIGNAL_CAUSES
from agentroi.tools.logs import build_registry
from agentroi.tools.reconcile import build_metrics, derive_discrepancies
from agentroi.tools.registry import ToolDenied

REG = build_registry()
ALL = [s.spec for s in SCENARIOS] + suite("calibration") + suite("holdout")


@pytest.mark.parametrize("spec", ALL, ids=lambda s: s.case_id)
def test_sql_agrees_with_independent_fixture_reference(spec):
    w, ref = build_case(spec)
    compare = REG.run(w, "compare_source_target", {}).items
    dups = REG.run(w, "find_duplicate_ids", {}).items
    miss = REG.run(w, "find_missing_ids", {}).items
    ds = derive_discrepancies(compare, dups, miss)
    got = sorted((d.partition, d.signal, d.row_delta, d.revenue_delta_cents) for d in ds)
    want = sorted((f.partition, f.signal, f.row_delta, f.revenue_delta_cents) for f in ref.findings)
    assert got == want
    m = build_metrics(compare, ds)
    assert m.source_revenue_cents == ref.source_revenue_cents
    assert m.gold_revenue_cents == ref.gold_revenue_cents
    # The parts explain the whole gap to the cent.
    assert sum(d.revenue_delta_cents for d in ds) == m.delta_cents
    for f in ref.findings:
        assert f.cause in SIGNAL_CAUSES[f.signal]
        if f.cause != "undetermined":
            assert f.supporting_evidence
        for e in f.supporting_evidence:
            assert REG.run(w, "read_evidence", {"evidence_id": e}).items


def test_generation_is_deterministic_and_seed_sensitive():
    spec = suite("holdout")[0]
    assert build_case(spec)[0].fingerprint == build_case(spec)[0].fingerprint
    assert suite("holdout", 1) != suite("holdout", 2)


def test_splits_do_not_share_seeds_ids_or_wording():
    cal, hold = suite("calibration"), suite("holdout")
    assert not {c.seed for c in cal} & {c.seed for c in hold}
    assert not {c.case_id for c in cal} & {c.case_id for c in hold}
    assert not {p for v in CALIBRATION.values() for p in v} & {p for v in HOLDOUT.values() for p in v}


def test_runtime_warehouse_carries_no_reference():
    w, ref = build_case(SCENARIOS[1].spec)
    assert not [a for a in vars(w) if "ref" in a or "gold" in a]
    tables = {r[0] for r in w.con.execute("SHOW TABLES").fetchall()}
    assert tables == {
        "source_orders", "silver_orders", "gold_daily_revenue", "partition_manifest", "ingestion_log",
        "schema_changes",
    }  # fmt: skip


@pytest.mark.parametrize(
    "name,args",
    [
        ("drop_partition", {"partition": "2026-03-02"}),
        ("execute_sql", {"sql": "DELETE FROM source_orders"}),
        ("run_shell", {}),
        ("compare_source_target", {"partition": "2026-01-01'; DROP TABLE source_orders; --"}),
        ("compare_source_target", {"sql": "x"}),
        ("read_evidence", {"evidence_id": "../../etc/passwd"}),
    ],
)
def test_registry_denies_unknown_tools_and_bad_arguments(name, args):
    w, _ = build_case(SCENARIOS[0].spec)
    with pytest.raises(ToolDenied):
        REG.run(w, name, args)


def test_registry_enforces_step_allowlist():
    w, _ = build_case(SCENARIOS[0].spec)
    with pytest.raises(ToolDenied):
        REG.run(w, "compare_schema", {}, allowed=["list_partitions"])


def test_warehouse_cannot_reach_the_filesystem():
    w, _ = build_case(SCENARIOS[0].spec)
    with pytest.raises(Exception, match="(?i)disabled|permission"):
        w.con.execute("SELECT * FROM read_text('/etc/hosts')").fetchall()
    with pytest.raises(Exception, match="(?i)lock"):
        w.con.execute("SET enable_external_access = true")
