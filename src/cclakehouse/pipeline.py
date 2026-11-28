"""Shared pipeline definition: ordered medallion steps + SQL dialect shim.

The silver and gold transformations live in ``sql/**/*.sql`` and are written
once in a portable ANSI/Spark-SQL subset. Both engines (DuckDB locally,
Spark on a cluster) execute the *same* files; only I/O differs.

A handful of functions differ between dialects. They are written in the SQL as
``cc_<name>(arg)`` pseudo-functions and expanded by :func:`translate`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class Step:
    name: str
    layer: str  # "silver" | "gold"

    @property
    def sql_path(self) -> str:
        return f"{self.layer}/{self.name}.sql"


BRONZE_TABLES = ("bronze_events", "bronze_agents", "bronze_queues")

STEPS: tuple[Step, ...] = (
    Step("silver_events", "silver"),
    Step("silver_quarantine", "silver"),
    Step("silver_queues", "silver"),
    Step("silver_agents", "silver"),
    Step("silver_sessions", "silver"),
    Step("silver_conversations", "silver"),
    Step("dim_date", "gold"),
    Step("dim_queue", "gold"),
    Step("dim_agent", "gold"),
    Step("fact_session", "gold"),
    Step("fact_conversation", "gold"),
    Step("kpi_daily", "gold"),
)

GOLD_TABLES = tuple(s.name for s in STEPS if s.layer == "gold")
SILVER_TABLES = tuple(s.name for s in STEPS if s.layer == "silver")
STEP_BY_NAME = {s.name: s for s in STEPS}

# Natural keys used by the incremental mode to MERGE (upsert) recomputed rows.
MERGE_KEYS: dict[str, tuple[str, ...]] = {
    "silver_events": ("event_id",),
    "silver_sessions": ("session_id",),
    "silver_conversations": ("conversation_id",),
    "dim_date": ("date_key",),
    "fact_session": ("session_id",),
    "fact_conversation": ("conversation_id",),
}

# Single-argument pseudo-functions -> dialect templates ({0} = argument).
MACROS: dict[str, dict[str, str]] = {
    "cc_epoch_s": {
        "duckdb": "CAST(epoch({0}) AS BIGINT)",
        "spark": "CAST(unix_timestamp({0}) AS BIGINT)",
    },
    "cc_date_key": {
        "duckdb": "CAST(year({0}) * 10000 + month({0}) * 100 + dayofmonth({0}) AS INT)",
        "spark": "CAST(year({0}) * 10000 + month({0}) * 100 + dayofmonth({0}) AS INT)",
    },
    "cc_iso_dow": {
        "duckdb": "CAST(isodow({0}) AS INT)",
        "spark": "CAST(weekday({0}) + 1 AS INT)",
    },
}

_MACRO_RE = re.compile(r"\b(" + "|".join(MACROS) + r")\s*\(")


def translate(sql: str, dialect: str) -> str:
    """Expand ``cc_*`` pseudo-functions for the target dialect (handles nesting)."""
    if dialect not in ("duckdb", "spark"):
        raise ValueError(f"unknown dialect: {dialect}")
    while True:
        m = _MACRO_RE.search(sql)
        if not m:
            return sql
        depth, i = 1, m.end()
        while depth:
            if i >= len(sql):
                raise ValueError(f"unbalanced parentheses after {m.group(1)}")
            depth += {"(": 1, ")": -1}.get(sql[i], 0)
            i += 1
        arg = translate(sql[m.end() : i - 1], dialect)
        sql = sql[: m.start()] + MACROS[m.group(1)][dialect].format(arg) + sql[i:]


def load_sql(step: Step, dialect: str) -> str:
    text = resources.files("cclakehouse").joinpath("sql", step.sql_path).read_text("utf-8")
    return translate(text, dialect)
