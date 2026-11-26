"""Data-quality checks: keys, nulls, duplicates, referential integrity, domains."""

from __future__ import annotations

import pandas as pd
import pytest

PRIMARY_KEYS = {
    "dim_date": ["date_key"],
    "dim_queue": ["queue_id"],
    "dim_agent": ["agent_id"],
    "fact_session": ["session_id"],
    "fact_conversation": ["conversation_id"],
    "kpi_daily": ["date_key", "queue_id", "channel"],
}

NOT_NULL = {
    "fact_session": [
        "session_id",
        "conversation_id",
        "date_key",
        "queue_id",
        "agent_id",
        "channel",
        "queued_ts",
        "ended_ts",
        "wait_seconds",
        "end_reason",
    ],
    "fact_conversation": [
        "conversation_id",
        "date_key",
        "channel",
        "started_ts",
        "ended_ts",
        "outcome",
        "session_count",
        "first_queue_id",
        "final_queue_id",
    ],
    "dim_queue": ["queue_id", "channel", "sl_threshold_seconds", "sl_target"],
    "dim_agent": ["agent_id", "agent_name"],
    "dim_date": ["date_key", "calendar_date", "day_name"],
}

FOREIGN_KEYS = [
    ("fact_session", "date_key", "dim_date", "date_key"),
    ("fact_session", "queue_id", "dim_queue", "queue_id"),
    ("fact_session", "agent_id", "dim_agent", "agent_id"),
    ("fact_conversation", "date_key", "dim_date", "date_key"),
    ("fact_conversation", "first_queue_id", "dim_queue", "queue_id"),
    ("fact_conversation", "final_queue_id", "dim_queue", "queue_id"),
    ("fact_conversation", "final_agent_id", "dim_agent", "agent_id"),
    ("fact_session", "conversation_id", "fact_conversation", "conversation_id"),
    ("kpi_daily", "date_key", "dim_date", "date_key"),
    ("kpi_daily", "queue_id", "dim_queue", "queue_id"),
]


@pytest.mark.parametrize("table,keys", PRIMARY_KEYS.items())
def test_primary_keys_unique(gold: dict[str, pd.DataFrame], table: str, keys: list[str]) -> None:
    df = gold[table]
    assert len(df) > 0
    assert not df.duplicated(keys).any(), f"duplicate keys in {table}"


@pytest.mark.parametrize("table,cols", NOT_NULL.items())
def test_not_null(gold: dict[str, pd.DataFrame], table: str, cols: list[str]) -> None:
    nulls = gold[table][cols].isna().sum()
    assert nulls.sum() == 0, f"nulls in {table}: {nulls[nulls > 0].to_dict()}"


@pytest.mark.parametrize("child,fk,parent,pk", FOREIGN_KEYS)
def test_referential_integrity(
    gold: dict[str, pd.DataFrame], child: str, fk: str, parent: str, pk: str
) -> None:
    orphans = set(gold[child][fk].dropna()) - set(gold[parent][pk])
    assert not orphans, f"{child}.{fk} -> {parent}.{pk} orphans: {sorted(orphans)[:5]}"


def test_silver_dedup_matches_manifest(lake, silver) -> None:
    m = lake.manifest
    assert lake.row_counts["bronze_events"] == m["landing_rows"]
    assert len(silver["silver_events"]) == m["valid_unique_events"]
    assert silver["silver_events"]["event_id"].is_unique
    assert len(silver["silver_quarantine"]) == m["malformed_events"]
    assert set(silver["silver_quarantine"]["reject_reason"]) <= {
        "missing_conversation_id",
        "unknown_event_type",
    }


def test_grain_counts_match_manifest(lake, gold) -> None:
    assert len(gold["fact_session"]) == lake.manifest["sessions"]
    assert len(gold["fact_conversation"]) == lake.manifest["conversations"]
    assert len(gold["dim_queue"]) == lake.manifest["queues"]
    assert len(gold["dim_agent"]) == lake.manifest["agents"] + 1  # + UNASSIGNED


def test_latest_reference_record_wins(silver) -> None:
    agents = silver["silver_agents"]
    assert agents["agent_id"].is_unique


def test_session_domains(gold) -> None:
    fs = gold["fact_session"]
    assert (fs["wait_seconds"] >= 0).all()
    answered = fs[fs["answered_flag"] == 1]
    assert (answered[["talk_seconds", "wrap_seconds", "handle_seconds"]] >= 0).all().all()
    assert (fs["answered_flag"] + fs["abandoned_flag"] == 1).all(), (
        "each session answered xor abandoned"
    )
    assert (fs.loc[fs["abandoned_flag"] == 1, "agent_id"] == "UNASSIGNED").all()
    assert set(fs["end_reason"]) <= {"completed", "transferred", "abandoned"}
    assert set(fs["channel"]) <= {"voice", "chat"}
    csat = fs["csat_score"].dropna()
    assert csat.between(1, 5).all()
    assert (fs.loc[fs["csat_score"].notna(), "final_session_flag"] == 1).all()


def test_one_final_session_per_conversation(gold) -> None:
    finals = gold["fact_session"].groupby("conversation_id")["final_session_flag"].sum()
    assert (finals == 1).all()


def test_conversation_rollups_consistent(gold) -> None:
    fs, fc = gold["fact_session"], gold["fact_conversation"]
    per_conv = fs.groupby("conversation_id").agg(
        sessions=("session_id", "count"), transfers=("transferred_flag", "sum")
    )
    joined = fc.set_index("conversation_id").join(per_conv)
    assert (joined["session_count"] == joined["sessions"]).all()
    assert (joined["transfer_count"] == joined["transfers"]).all()
    assert (joined["session_count"] == joined["transfer_count"] + 1).all()


def test_kpi_rates_in_range(gold) -> None:
    k = gold["kpi_daily"]
    for col in ["abandon_rate", "transfer_rate", "service_level"]:
        assert k[col].dropna().between(0, 1).all(), col
    assert (k["offered"] == k["answered"] + k["abandoned"]).all()
    assert (k["answered_within_sl"] <= k["answered"]).all()
