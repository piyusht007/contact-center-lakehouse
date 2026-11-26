"""Local engine: DuckDB for compute + delta-rs (``deltalake``) for Delta tables.

No JVM required, so the full pipeline and tests run on a laptop or in CI.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake

from cclakehouse.engines.schemas import BRONZE_SOURCES
from cclakehouse.paths import LakePaths
from cclakehouse.pipeline import STEPS, load_sql

log = logging.getLogger(__name__)


def _utc_timestamps(table: pa.Table) -> pa.Table:
    """Store all timestamps as UTC-aware (Delta ``timestamp``) for Spark interop."""
    fields = []
    for f in table.schema:
        if pa.types.is_timestamp(f.type) and f.type.tz is None:
            f = f.with_type(pa.timestamp("us", tz="UTC"))
        fields.append(f)
    return table.cast(pa.schema(fields))


def _to_arrow(rel: duckdb.DuckDBPyRelation) -> pa.Table:
    # duckdb>=1.4 renamed fetch_arrow_table() -> to_arrow_table()
    fn = getattr(rel, "to_arrow_table", None) or rel.fetch_arrow_table
    return fn()


class LocalEngine:
    dialect = "duckdb"

    def __init__(self, paths: LakePaths) -> None:
        self.paths = paths
        self.con = duckdb.connect()
        self.con.execute("SET TimeZone = 'UTC'")

    def _materialize(
        self, layer: str, name: str, table: pa.Table, partition_by: list[str] | None = None
    ) -> int:
        table = _utc_timestamps(table)
        target = self.paths.table(layer, name)
        Path(target).mkdir(parents=True, exist_ok=True)
        write_deltalake(
            target, table, mode="overwrite", schema_mode="overwrite", partition_by=partition_by
        )
        # Re-read through Delta so downstream steps consume exactly what was persisted.
        persisted = DeltaTable(target).to_pyarrow_table()
        self.con.register(name, persisted)
        log.info("%-22s %8d rows -> %s", name, persisted.num_rows, target)
        return persisted.num_rows

    def ingest_bronze(self) -> dict[str, int]:
        counts = {}
        for name, (pattern, schema) in BRONZE_SOURCES.items():
            src = (Path(self.paths.landing) / pattern).as_posix()
            columns = ", ".join(f"'{c}': '{t[0]}'" for c, t in schema.items())
            extra = ", substr(enqueued_ts, 1, 10) AS ingest_date" if name == "bronze_events" else ""
            sql = f"""
                SELECT * EXCLUDE (filename),
                       filename AS _source_file,
                       now()::TIMESTAMP AS _loaded_at{extra}
                FROM read_json('{src}', format = 'newline_delimited',
                               columns = {{{columns}}}, filename = true,
                               hive_partitioning = false)
            """
            table = _to_arrow(self.con.sql(sql))
            partition = ["ingest_date"] if name == "bronze_events" else None
            counts[name] = self._materialize("bronze", name, table, partition)
        return counts

    def run_transformations(self) -> dict[str, int]:
        counts = {}
        for step in STEPS:
            table = _to_arrow(self.con.sql(load_sql(step, self.dialect)))
            counts[step.name] = self._materialize(step.layer, step.name, table)
        return counts

    def run(self) -> dict[str, int]:
        return {**self.ingest_bronze(), **self.run_transformations()}
