"""The shared SQL must stay portable: valid for both DuckDB and Spark SQL."""

from __future__ import annotations

import duckdb
import pytest
import sqlglot
from deltalake import DeltaTable

from cclakehouse.pipeline import MACROS, STEPS, load_sql, translate


def test_translate_expands_nested_macros() -> None:
    sql = "SELECT cc_epoch_s(COALESCE(a, b)) - cc_epoch_s(c) FROM t"
    spark = translate(sql, "spark")
    duck = translate(sql, "duckdb")
    assert "cc_" not in spark and "cc_" not in duck
    assert "unix_timestamp(COALESCE(a, b))" in spark
    assert "epoch(COALESCE(a, b))" in duck


def test_translate_rejects_unknown_dialect() -> None:
    with pytest.raises(ValueError):
        translate("SELECT 1", "oracle")


@pytest.mark.parametrize("step", STEPS, ids=lambda s: s.name)
def test_sql_parses_as_spark(step) -> None:
    sql = load_sql(step, "spark")
    assert not any(m in sql for m in MACROS)
    sqlglot.parse_one(sql, read="spark")


@pytest.mark.parametrize("step", STEPS, ids=lambda s: s.name)
def test_sql_binds_in_duckdb(step, lake) -> None:
    """EXPLAIN against the materialized tables: catches unknown columns/functions."""
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    for layer, names in {
        "bronze": ["bronze_events", "bronze_agents", "bronze_queues"],
        "silver": [s.name for s in STEPS if s.layer == "silver"],
        "gold": [s.name for s in STEPS if s.layer == "gold"],
    }.items():
        for n in names:
            con.register(n, DeltaTable(lake.paths.table(layer, n)).to_pyarrow_table())
    con.execute("EXPLAIN " + load_sql(step, "duckdb"))
