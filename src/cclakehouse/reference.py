"""Independent pandas re-implementation of the KPI definitions.

Used by parity tests and the ``validate`` CLI command. It deliberately does not
reuse the SQL or silver's derived flags/durations: everything is recomputed
from raw silver timestamps and the queue reference data, so a bug in the SQL
shows up as a parity failure instead of being copied into the check.
"""

from __future__ import annotations

import pandas as pd

KEYS = ["date_key", "queue_id", "channel"]
COUNT_COLUMNS = [
    "offered",
    "answered",
    "abandoned",
    "transferred",
    "answered_within_sl",
    "handle_seconds_total",
    "answer_wait_seconds_total",
    "csat_score_total",
    "csat_responses",
]
RATE_COLUMNS = [
    "aht_seconds",
    "asa_seconds",
    "abandon_rate",
    "transfer_rate",
    "service_level",
    "csat_avg",
]


def _seconds(later: pd.Series, earlier: pd.Series) -> pd.Series:
    return (later - earlier).dt.total_seconds()


def add_rates(df: pd.DataFrame) -> pd.DataFrame:
    """Ratio-of-sums KPI formulas (the same contract the DAX measures follow)."""
    out = df.copy()

    def ratio(num: str, den: str) -> pd.Series:
        d = out[den].astype("float64")
        return out[num].astype("float64") / d.where(d != 0)

    out["aht_seconds"] = ratio("handle_seconds_total", "answered")
    out["asa_seconds"] = ratio("answer_wait_seconds_total", "answered")
    out["abandon_rate"] = ratio("abandoned", "offered")
    out["transfer_rate"] = ratio("transferred", "answered")
    out["service_level"] = ratio("answered_within_sl", "offered")
    out["csat_avg"] = ratio("csat_score_total", "csat_responses")
    return out


def kpis_from_silver(
    sessions: pd.DataFrame, queues: pd.DataFrame, conversations: pd.DataFrame
) -> pd.DataFrame:
    s = sessions.copy()
    answered = s["answered_ts"].notna()
    wait = _seconds(s["answered_ts"].fillna(s["ended_ts"]), s["queued_ts"])
    handle = _seconds(s["wrapup_ts"].fillna(s["ended_ts"]), s["answered_ts"])

    threshold = s["queue_id"].map(queues.set_index("queue_id")["sl_threshold_seconds"])
    final_seq = s.groupby("conversation_id")["session_seq"].transform("max")
    csat = s["conversation_id"].map(conversations.set_index("conversation_id")["csat_score"])
    csat = csat.where(s["session_seq"] == final_seq)

    queued_utc = s["queued_ts"].dt.tz_convert("UTC") if s["queued_ts"].dt.tz else s["queued_ts"]
    frame = pd.DataFrame(
        {
            "date_key": queued_utc.dt.strftime("%Y%m%d").astype("int64"),
            "queue_id": s["queue_id"],
            "channel": s["channel"],
            "offered": 1,
            "answered": answered.astype("int64"),
            "abandoned": (s["end_reason"] == "abandoned").astype("int64"),
            "transferred": (s["end_reason"] == "transferred").astype("int64"),
            "answered_within_sl": (answered & (wait <= threshold)).astype("int64"),
            "handle_seconds_total": handle.where(answered, 0),
            "answer_wait_seconds_total": wait.where(answered, 0),
            "csat_score_total": csat.fillna(0),
            "csat_responses": csat.notna().astype("int64"),
        }
    )
    agg = frame.groupby(KEYS, as_index=False)[COUNT_COLUMNS].sum()
    agg[COUNT_COLUMNS] = agg[COUNT_COLUMNS].round().astype("int64")
    return add_rates(agg)


def rollup(kpi: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Re-aggregate a KPI table to a coarser grain by summing numerators/denominators."""
    agg = (
        kpi.groupby(by, as_index=False)[COUNT_COLUMNS].sum()
        if by
        else (kpi[COUNT_COLUMNS].sum().to_frame().T)
    )
    return add_rates(agg)
