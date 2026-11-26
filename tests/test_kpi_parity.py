"""KPI parity: gold aggregates must match independent recomputations.

Three independent sources of truth are compared against gold ``kpi_daily``:

1. a pandas re-implementation over silver timestamps (``cclakehouse.reference``),
2. the generator's ground-truth counters written to ``manifest.json``,
3. the gold session fact re-aggregated the way a BI tool would (ratio of sums).
"""

from __future__ import annotations

import pandas as pd
import pytest

from cclakehouse.reference import COUNT_COLUMNS, KEYS, RATE_COLUMNS, kpis_from_silver, rollup

REL_TOL = 1e-9


@pytest.fixture(scope="module")
def reference(silver) -> pd.DataFrame:
    return kpis_from_silver(
        silver["silver_sessions"], silver["silver_queues"], silver["silver_conversations"]
    )


def _merge(expected: pd.DataFrame, actual: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    merged = expected.merge(actual, on=keys, how="outer", suffixes=("_exp", "_act"), indicator=True)
    missing = merged[merged["_merge"] != "both"]
    assert missing.empty, f"grain mismatch:\n{missing[keys + ['_merge']]}"
    return merged


def test_gold_counts_equal_silver_recomputation(gold, reference) -> None:
    merged = _merge(reference, gold["kpi_daily"], KEYS)
    for col in COUNT_COLUMNS:
        bad = merged[merged[f"{col}_exp"] != merged[f"{col}_act"]]
        assert bad.empty, f"{col} mismatch:\n{bad[KEYS + [f'{col}_exp', f'{col}_act']]}"


@pytest.mark.parametrize("col", RATE_COLUMNS)
def test_gold_rates_equal_silver_recomputation(gold, reference, col: str) -> None:
    merged = _merge(reference, gold["kpi_daily"], KEYS)
    exp, act = merged[f"{col}_exp"], merged[f"{col}_act"]
    assert (exp.isna() == act.isna()).all(), f"{col}: null pattern differs"
    pd.testing.assert_series_equal(
        exp.dropna().reset_index(drop=True),
        act.dropna().reset_index(drop=True),
        check_names=False,
        rtol=REL_TOL,
        atol=1e-12,
    )


def test_gold_matches_generator_ground_truth(lake, gold) -> None:
    truth = pd.DataFrame(lake.manifest["truth_daily_queue"])
    truth["date_key"] = truth["date"].str.replace("-", "").astype("int64")
    truth = truth.drop(columns="date")
    gold_dq = (
        gold["kpi_daily"].groupby(["date_key", "queue_id"], as_index=False)[COUNT_COLUMNS].sum()
    )
    merged = _merge(truth, gold_dq, ["date_key", "queue_id"])
    for col in COUNT_COLUMNS:
        assert (merged[f"{col}_exp"] == merged[f"{col}_act"]).all(), col


@pytest.mark.parametrize("by", [[], ["channel"], ["queue_id"], ["date_key"]])
def test_rollups_from_fact_equal_rollups_from_kpi_daily(gold, by: list[str]) -> None:
    """What a BI tool computes from the fact must equal re-aggregated kpi_daily."""
    fs = gold["fact_session"].copy()
    fs["offered"] = 1
    fs["handle_seconds_total"] = fs["handle_seconds"].fillna(0)
    fs["answer_wait_seconds_total"] = fs["answer_wait_seconds"].fillna(0)
    fs["csat_score_total"] = fs["csat_score"].fillna(0)
    fs["csat_responses"] = fs["csat_score"].notna().astype(int)
    fs = fs.rename(
        columns={
            "answered_flag": "answered",
            "abandoned_flag": "abandoned",
            "transferred_flag": "transferred",
            "answered_within_sl_flag": "answered_within_sl",
        }
    )
    from_fact = rollup(fs, by)
    from_kpi = rollup(gold["kpi_daily"], by)
    if by:
        from_fact, from_kpi = (
            d.sort_values(by).reset_index(drop=True) for d in (from_fact, from_kpi)
        )
    pd.testing.assert_frame_equal(
        from_fact[by + COUNT_COLUMNS + RATE_COLUMNS].astype({c: "float64" for c in COUNT_COLUMNS}),
        from_kpi[by + COUNT_COLUMNS + RATE_COLUMNS].astype({c: "float64" for c in COUNT_COLUMNS}),
        rtol=REL_TOL,
        check_dtype=False,
    )


def test_average_of_averages_is_not_the_kpi(gold) -> None:
    """Guards the modelling rule: never average a daily ratio column across rows."""
    k = gold["kpi_daily"]
    correct = rollup(k, [])["aht_seconds"].iloc[0]
    naive = k["aht_seconds"].mean()
    assert correct == pytest.approx(
        k["handle_seconds_total"].sum() / k["answered"].sum(), rel=REL_TOL
    )
    assert abs(correct - naive) > 1e-6
