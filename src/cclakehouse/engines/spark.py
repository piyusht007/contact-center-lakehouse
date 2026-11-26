"""Spark engine: PySpark + Delta Lake (the production target).

Runs the exact same SQL files as the local engine. Use it on Microsoft Fabric,
Databricks, Synapse or a local Spark with ``delta-spark`` installed::

    from cclakehouse.engines.spark import SparkEngine
    from cclakehouse.paths import LakePaths

    SparkEngine(LakePaths("abfss://<container>@<account>.dfs.core.windows.net/cc"), spark).run()
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from cclakehouse.engines.schemas import BRONZE_SOURCES, spark_ddl
from cclakehouse.paths import LakePaths
from cclakehouse.pipeline import STEPS, load_sql

if TYPE_CHECKING:  # pragma: no cover
    from pyspark.sql import DataFrame, SparkSession

log = logging.getLogger(__name__)


def build_spark(app_name: str = "cc-lakehouse") -> SparkSession:
    """Create a local SparkSession with Delta Lake enabled (needs Java 11/17)."""
    from delta import configure_spark_with_delta_pip
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.appName(app_name)
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"
        )
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "8")
    )
    return configure_spark_with_delta_pip(builder).getOrCreate()


class SparkEngine:
    dialect = "spark"

    def __init__(self, paths: LakePaths, spark: SparkSession | None = None) -> None:
        self.paths = paths
        self.spark = spark or build_spark()
        # Durations and dates are computed in UTC on both engines.
        self.spark.conf.set("spark.sql.session.timeZone", "UTC")

    def _materialize(
        self, layer: str, name: str, df: DataFrame, partition_by: list[str] | None = None
    ) -> int:
        target = self.paths.table(layer, name)
        writer = df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")
        if partition_by:
            writer = writer.partitionBy(*partition_by)
        writer.save(target)
        persisted = self.spark.read.format("delta").load(target)
        persisted.createOrReplaceTempView(name)
        rows = persisted.count()
        log.info("%-22s %8d rows -> %s", name, rows, target)
        return rows

    def ingest_bronze(self) -> dict[str, int]:
        from pyspark.sql import functions as F

        counts = {}
        for name, (pattern, schema) in BRONZE_SOURCES.items():
            src = f"{self.paths.landing.rstrip('/')}/{pattern}"
            df = (
                self.spark.read.schema(spark_ddl(schema))
                .json(src)
                .withColumn("_source_file", F.col("_metadata.file_path"))
                .withColumn("_loaded_at", F.current_timestamp())
            )
            partition = None
            if name == "bronze_events":
                df = df.withColumn("ingest_date", F.substring("enqueued_ts", 1, 10))
                partition = ["ingest_date"]
            counts[name] = self._materialize("bronze", name, df, partition)
        return counts

    def run_transformations(self) -> dict[str, int]:
        counts = {}
        for step in STEPS:
            df = self.spark.sql(load_sql(step, self.dialect))
            counts[step.name] = self._materialize(step.layer, step.name, df)
        return counts

    def run(self) -> dict[str, int]:
        return {**self.ingest_bronze(), **self.run_transformations()}
