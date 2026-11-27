# Pipeline flows (sequence diagrams)

These diagrams follow the actual code paths in `cli.py`, `generator.py`,
`engines/local.py`, `engines/spark.py`, `pipeline.py` and `reference.py`.
For the static view (layers plus reader/writer per hop), see the
[architecture section of the README](../README.md#architecture).

## 1. End-to-end: `python -m cclakehouse all`

`cmd_all()` runs `generate`, then `run`, then `validate`, then `kpis`, all in one process.
The default engine is local (DuckDB + delta-rs).

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant CLI as cli.cmd_all
    participant GEN as generator
    participant FS as landing/ + manifest.json
    participant ENG as LocalEngine
    participant DDB as DuckDB
    participant DL as Delta tables (lake/)
    participant REF as reference.py

    U->>CLI: all --days 7 --conversations-per-day 300
    CLI->>GEN: generate(cfg, data)
    GEN->>GEN: simulate conversations, inject dupes / malformed
    GEN->>FS: W: events/ingest_date=*/events.jsonl, reference/*.jsonl
    GEN->>FS: W: manifest.json (ground-truth KPIs)

    CLI->>ENG: run()
    loop BRONZE_SOURCES (events, agents, queues)
        ENG->>DDB: R: read_json(landing/...) + _source_file, _loaded_at
        ENG->>DL: W: bronze_* (overwrite, events partitioned by ingest_date)
        DL-->>ENG: re-read persisted table
        ENG->>DDB: con.register("bronze_*")
    end
    loop STEPS: 6 silver then 6 gold SQL files
        ENG->>ENG: load_sql(step, "duckdb") expands cc_* macros
        ENG->>DDB: R: execute SQL (FROM registered tables)
        ENG->>DL: W: silver_* / fact_* / dim_* / kpi_daily (overwrite)
        DL-->>ENG: re-read, con.register(step.name)
    end
    ENG-->>CLI: row counts per table

    CLI->>DL: validate: R silver_sessions, silver_queues, silver_conversations
    CLI->>REF: kpis_from_silver(...)
    REF-->>CLI: expected kpi_daily
    CLI->>DL: R: gold kpi_daily
    CLI->>CLI: outer-merge on keys, compare counts and rates (tol 1e-9)
    alt mismatches > 0
        CLI-->>U: {"mismatches": n}, exit 1
    else parity OK
        CLI-->>U: {"rows_compared": n, "mismatches": 0}
        CLI->>DL: kpis: R kpi_daily
        CLI->>REF: rollup(kpi, ["channel"]) + total
        CLI-->>U: KPI summary table
    end
```

## 2. Re-runs (full refresh; no incremental mode yet)

The code has no incremental or `MERGE` path; that is on the roadmap. A re-run
rebuilds every table from the whole landing zone. Because every write uses
overwrite plus schema overwrite, re-runs are idempotent.

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant GEN as generator
    participant FS as landing/
    participant ENG as Engine
    participant DL as Delta tables

    Note over FS,DL: State left by a previous run
    U->>GEN: generate --seed 42 (same config)
    GEN->>FS: W: rewrite each events.jsonl ("w" mode)
    Note right of FS: Same seed gives byte-identical files.<br/>Partitions from an earlier, longer run are NOT<br/>deleted, so use a fresh --data dir when shrinking --days.
    U->>ENG: run
    ENG->>FS: R: glob events/*/*.jsonl (all partitions, every run)
    ENG->>DL: W: bronze_* overwrite (new Delta version)
    loop each STEP
        ENG->>DL: R: upstream tables at latest version
        ENG->>DL: W: overwrite and overwriteSchema (new version)
    end
    Note over DL: Late or duplicate events are absorbed because<br/>silver dedups on event_id (earliest delivery wins)<br/>and all logic is event-time based.<br/>Older versions stay in _delta_log for time travel.
```

## 3. Local (DuckDB) vs Spark engine

Both engines run the same `STEPS` and the same SQL files and write the same
Delta layout. Only the I/O calls and the dialect macros differ. `validate`
always reads the Delta tables with delta-rs, so Spark-written tables pass the
same parity check (this is what the `spark-e2e` CI job does).

```mermaid
sequenceDiagram
    autonumber
    participant CLI as cli.cmd_run
    participant P as pipeline.py
    participant E as Engine
    participant C as Compute
    participant DL as Delta tables

    CLI->>E: _engine(--engine).run()
    alt --engine local
        E->>C: DuckDB read_json(columns=schema, filename=true)
        Note right of C: lineage: filename to _source_file
    else --engine spark
        E->>C: spark.read.schema(spark_ddl).json(src)
        Note right of C: lineage: _metadata.file_path to _source_file
    end
    E->>DL: W: bronze_* (overwrite, partition ingest_date)
    loop STEPS
        E->>P: load_sql(step, dialect)
        P-->>E: SQL with cc_epoch_s / cc_iso_dow expanded<br/>(epoch / isodow vs unix_timestamp / weekday+1)
        E->>C: R: con.sql(sql) or spark.sql(sql)
        alt local
            E->>DL: W: write_deltalake(mode="overwrite", schema_mode="overwrite")
            E->>C: con.register(name, DeltaTable(...).to_pyarrow_table())
        else spark
            E->>DL: W: df.write.format("delta").mode("overwrite").option("overwriteSchema")
            E->>C: spark.read.format("delta").load(...).createOrReplaceTempView(name)
        end
    end
    E-->>CLI: row counts
    CLI->>DL: validate / kpis read via deltalake.DeltaTable (engine-independent)
```
