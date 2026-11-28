"""Local engine: DuckDB for compute + delta-rs (``deltalake``) for Delta tables.

No JVM required, so the full pipeline and tests run on a laptop or in CI.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
from deltalake import DeltaTable, write_deltalake

from cclakehouse import incremental as inc
from cclakehouse.engines.schemas import BRONZE_SOURCES
from cclakehouse.paths import LakePaths
from cclakehouse.pipeline import MERGE_KEYS, STEP_BY_NAME, STEPS, load_sql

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
        self.report: dict = {}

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

    def _read_bronze(self, name: str, sources: list[str]) -> pa.Table:
        schema = BRONZE_SOURCES[name][1]
        files = ", ".join("'" + f.replace("'", "''") + "'" for f in sources)
        columns = ", ".join(f"'{c}': '{t[0]}'" for c, t in schema.items())
        extra = ", substr(enqueued_ts, 1, 10) AS ingest_date" if name == "bronze_events" else ""
        sql = f"""
            SELECT * EXCLUDE (filename),
                   filename AS _source_file,
                   now()::TIMESTAMP AS _loaded_at{extra}
            FROM read_json([{files}], format = 'newline_delimited',
                           columns = {{{columns}}}, filename = true,
                           hive_partitioning = false)
        """
        return _to_arrow(self.con.sql(sql))

    def _landing_files(self, name: str) -> list[str]:
        pattern = BRONZE_SOURCES[name][0]
        files = sorted(p.as_posix() for p in Path(self.paths.landing).glob(pattern))
        if not files:
            raise FileNotFoundError(f"no landing files match {pattern} under {self.paths.landing}")
        return files

    def ingest_bronze(self) -> dict[str, int]:
        counts = {}
        for name in BRONZE_SOURCES:
            table = self._read_bronze(name, self._landing_files(name))
            partition = ["ingest_date"] if name == "bronze_events" else None
            counts[name] = self._materialize("bronze", name, table, partition)
        return counts

    def run_transformations(self) -> dict[str, int]:
        counts = {}
        for step in STEPS:
            table = _to_arrow(self.con.sql(load_sql(step, self.dialect)))
            counts[step.name] = self._materialize(step.layer, step.name, table)
        return counts

    def run(self, mode: str = "full", reset: bool = False) -> dict[str, int]:
        """Run the pipeline. ``mode="full"`` rebuilds everything (default);
        ``mode="incremental"`` only processes landing files not yet in the checkpoint."""
        if mode == "incremental":
            return self.run_incremental(reset=reset)
        if mode != "full":
            raise ValueError(f"unknown mode {mode!r}")
        if self.paths.is_uri:
            counts = {**self.ingest_bronze(), **self.run_transformations()}
            self.report = {"mode": "full", "action": "full", "reason": "full refresh"}
            return counts
        # Snapshot the landing zone first so the checkpoint lists exactly what was read.
        plan = inc.plan_run(self.paths, ALL_TABLES)
        plan.action, plan.reason = "bootstrap", "full refresh"
        counts = {**self.ingest_bronze(), **self.run_transformations()}
        self._commit(plan, "full", {})
        return counts

    # ------------------------------------------------------------------ incremental

    def run_incremental(self, reset: bool = False) -> dict[str, int]:
        inc.require_local(self.paths)
        if reset and inc.reset_checkpoint(self.paths):
            log.warning("checkpoint deleted (--reset): rebuilding from landing")
        plan = inc.plan_run(self.paths, ALL_TABLES)
        if plan.action == "noop":
            self.report = {"mode": "incremental", "action": "noop", "reason": plan.reason}
            return {}
        if plan.action == "bootstrap":
            log.warning("incremental bootstrap: %s", plan.reason)
            counts = {**self.ingest_bronze(), **self.run_transformations()}
            self._commit(plan, "incremental", {})
            return counts
        new_events = self._incremental_bronze(plan)
        counts, summary = self._incremental_silver_gold(new_events)
        counts = {"bronze_events": new_events.num_rows, **counts}
        self._commit(plan, "incremental", summary)
        return counts

    def _commit(self, plan: inc.RunPlan, mode: str, summary: dict) -> None:
        """Last step of every run: record the processed files (data is already committed)."""
        versions = {
            f"{layer}/{name}": DeltaTable(self.paths.table(layer, name)).version()
            for layer, name in ALL_TABLES
        }
        inc.save_checkpoint(self.paths, inc.build_checkpoint(plan, mode, versions, summary))
        self.report = {"mode": mode, "action": plan.action, "reason": plan.reason, **summary}
        self.report["new_files"] = len(plan.new_files)

    def _incremental_bronze(self, plan: inc.RunPlan) -> pa.Table:
        """Append the new landing files to bronze_events (idempotent per source file)."""
        sources = [f.path for f in plan.new_files]
        table = _utc_timestamps(self._read_bronze("bronze_events", sources))
        target = self.paths.table("bronze", "bronze_events")
        dt = DeltaTable(target)
        # A previous attempt may have appended these files before crashing:
        # remove those rows first so a retry never duplicates bronze.
        already = dt.to_pyarrow_dataset().count_rows(filter=pc.field("_source_file").isin(sources))
        if already:
            dt.delete(f"_source_file IN ({_sql_list(sources)})")
            log.warning("bronze_events: removed %d rows from an interrupted attempt", already)
        write_deltalake(target, table, mode="append", partition_by=["ingest_date"])
        log.info(
            "%-22s %8d rows appended (%d files)", "bronze_events", table.num_rows, len(sources)
        )
        return table

    def _incremental_silver_gold(self, new_events: pa.Table) -> tuple[dict[str, int], dict]:
        """Recompute only the conversations touched by the new bronze rows."""
        counts: dict[str, int] = {}
        con = self.con

        # Quarantine: rejects of the new files only (delete-then-append by source file).
        con.register("bronze_events", new_events)
        rejects = _to_arrow(con.sql(load_sql(STEP_BY_NAME["silver_quarantine"], self.dialect)))
        counts["silver_quarantine"] = self._replace_by_source(
            "silver_quarantine", rejects, sorted(set(new_events["_source_file"].to_pylist()))
        )

        # Every bronze row (old and new) of the affected conversations: a late event
        # can change a conversation that started in an earlier batch.
        affected = pc.unique(pc.drop_null(new_events["conversation_id"]))
        in_scope = pc.field("conversation_id").isin(affected)
        bronze = self._dataset("bronze", "bronze_events").to_table(filter=in_scope)
        con.register("bronze_events", bronze)
        for name in ("silver_queues", "silver_agents"):
            con.register(name, self._dataset("silver", name).to_table())

        old_dates = self._dataset("gold", "fact_session").to_table(
            columns=["date_key"], filter=in_scope
        )
        for name in ("silver_events", "silver_sessions", "silver_conversations", "dim_date"):
            counts[name] = self._merge(name, self._sql(name))
        for name in ("fact_session", "fact_conversation"):
            counts[name] = self._merge(name, self._sql(name))

        new_dates = _to_arrow(con.sql("SELECT DISTINCT date_key FROM fact_session"))
        dates = set(old_dates["date_key"].to_pylist()) | set(new_dates["date_key"].to_pylist())
        counts["kpi_daily"] = self._replace_kpi_dates(dates)
        summary = {
            "affected_conversations": len(affected),
            "affected_dates": sorted(str(d) for d in dates if d is not None),
        }
        return counts, summary

    def _sql(self, name: str) -> pa.Table:
        """Run a step's SQL against the currently registered (scoped) inputs."""
        table = _to_arrow(self.con.sql(load_sql(STEP_BY_NAME[name], self.dialect)))
        self.con.register(name, table)
        return table

    def _dataset(self, layer: str, name: str):
        return DeltaTable(self.paths.table(layer, name)).to_pyarrow_dataset()

    def _merge(self, name: str, table: pa.Table) -> int:
        """MERGE (upsert) recomputed rows into a Delta table on its natural key."""
        if table.num_rows == 0:
            return 0
        layer = STEP_BY_NAME[name].layer
        on = " AND ".join(f"t.{k} = s.{k}" for k in MERGE_KEYS[name])
        stats = (
            DeltaTable(self.paths.table(layer, name))
            .merge(_utc_timestamps(table), predicate=on, source_alias="s", target_alias="t")
            .when_matched_update_all()
            .when_not_matched_insert_all()
            .execute()
        )
        log.info(
            "%-22s %8d rows merged (%d inserted, %d updated)",
            name,
            table.num_rows,
            stats["num_target_rows_inserted"],
            stats["num_target_rows_updated"],
        )
        return table.num_rows

    def _replace_by_source(self, name: str, table: pa.Table, sources: list[str]) -> int:
        target = self.paths.table("silver", name)
        DeltaTable(target).delete(f"_source_file IN ({_sql_list(sources)})")
        if table.num_rows:
            write_deltalake(target, _utc_timestamps(table), mode="append")
        return table.num_rows

    def _replace_kpi_dates(self, dates: set) -> int:
        """Recompute kpi_daily for the affected dates and atomically replace just those rows."""
        if not dates:
            return 0
        keys = sorted(d for d in dates if d is not None)
        conds = [f"date_key IN ({', '.join(str(int(k)) for k in keys)})"] if keys else []
        if None in dates:
            conds.append("date_key IS NULL")
        predicate = " OR ".join(conds)
        in_dates = pc.field("date_key").isin(keys)
        if None in dates:
            in_dates = in_dates | pc.field("date_key").is_null()
        facts = self._dataset("gold", "fact_session").to_table(filter=in_dates)
        self.con.register("fact_session", facts)
        kpi = _to_arrow(self.con.sql(load_sql(STEP_BY_NAME["kpi_daily"], self.dialect)))
        write_deltalake(
            self.paths.table("gold", "kpi_daily"),
            _utc_timestamps(kpi),
            mode="overwrite",
            predicate=predicate,
        )
        log.info("%-22s %8d rows replaced for %d date(s)", "kpi_daily", kpi.num_rows, len(dates))
        return kpi.num_rows


def _sql_list(values: list[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


ALL_TABLES: list[tuple[str, str]] = [("bronze", n) for n in BRONZE_SOURCES] + [
    (s.layer, s.name) for s in STEPS
]
