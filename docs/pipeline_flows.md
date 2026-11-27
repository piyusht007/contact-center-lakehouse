# Pipeline flows (sequence diagrams)

These diagrams follow the actual code paths in `cli.py`, `generator.py`,
`engines/local.py`, `engines/spark.py`, `pipeline.py` and `reference.py`.
For the static view (layers plus reader/writer per hop), see the
[architecture section of the README](../README.md#architecture).

> GitHub renders each diagram in a lazy-loaded frame, so a diagram can appear
> blank until you scroll to it. Static PNG copies are in [`diagrams/`](diagrams/):
> [all run](diagrams/seq-all-run.png), [re-runs](diagrams/seq-rerun.png),
> [engines](diagrams/seq-engines.png), [architecture](diagrams/architecture.png).

## 1. End-to-end: `python -m cclakehouse all`

`cmd_all()` runs `generate`, then `run`, then `validate`, then `kpis`, all in one
process. The default engine is local (DuckDB + delta-rs).

```mermaid
sequenceDiagram
    autonumber
    participant CLI as cli
    participant GEN as generator
    participant FS as landing/
    participant ENG as LocalEngine
    participant DDB as DuckDB
    participant DL as Delta lake/

    CLI->>GEN: generate(cfg)
    GEN->>FS: W: events.jsonl per ingest_date<br/>reference/*.jsonl
    GEN->>FS: W: manifest.json<br/>(ground truth)

    CLI->>ENG: run()
    loop bronze_events, bronze_agents, bronze_queues
        ENG->>DDB: R: read_json(landing)
        ENG->>DL: W: bronze_* (overwrite)
        ENG->>DDB: register re-read table
    end
    loop 12 STEPS (silver, then gold)
        ENG->>ENG: load_sql(step)
        ENG->>DDB: R: run step SQL
        ENG->>DL: W: step table (overwrite)
        ENG->>DDB: register re-read table
    end
    ENG-->>CLI: row counts

    CLI->>DL: R: silver tables
    CLI->>CLI: reference.kpis_from_silver()
    CLI->>DL: R: gold kpi_daily
    CLI->>CLI: compare (tol 1e-9)
    alt mismatches
        CLI-->>CLI: exit 1
    else parity OK
        CLI-->>CLI: rollup, print KPI summary
    end
```

## 2. Re-runs (full refresh, no incremental mode yet)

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
    participant DL as Delta lake/

    U->>GEN: generate (same seed)
    GEN->>FS: W: rewrite events.jsonl
    Note over GEN,FS: Same seed, identical files.<br/>Older extra partitions stay.
    U->>ENG: run
    ENG->>FS: R: events/*/*.jsonl
    ENG->>DL: W: bronze_* (overwrite)
    loop each STEP
        ENG->>DL: R: upstream tables
        ENG->>DL: W: overwrite (new version)
    end
    Note over ENG,DL: Silver dedups on event_id.<br/>Old versions stay in _delta_log.
```

Same seed gives byte-identical landing files. `generate` does not delete
`ingest_date=` folders left by an earlier, longer run, so use a fresh `--data`
directory when you shrink `--days`. Late or duplicate events are absorbed because
silver keeps the earliest delivery per `event_id` and all logic uses event time.

## 3. Local (DuckDB) vs Spark engine

Both engines run the same `STEPS` and SQL files and write the same Delta layout.
Only the I/O calls and the dialect macros differ. `validate` always reads the
Delta tables with delta-rs, so Spark-written tables pass the same parity check
(this is what the `spark-e2e` CI job does).

```mermaid
sequenceDiagram
    autonumber
    participant CLI as cli run
    participant E as Engine
    participant P as pipeline
    participant DL as Delta lake/

    CLI->>E: run(--engine)
    alt local
        E->>E: DuckDB read_json<br/>filename as _source_file
    else spark
        E->>E: spark.read.json<br/>_metadata.file_path
    end
    E->>DL: W: bronze_* (overwrite)
    loop STEPS
        E->>P: load_sql(step, dialect)
        P-->>E: SQL with cc_* macros expanded
        alt local
            E->>DL: W: write_deltalake overwrite
            E->>E: con.register(name)
        else spark
            E->>DL: W: delta overwrite
            E->>E: createOrReplaceTempView
        end
    end
    E-->>CLI: row counts
    CLI->>DL: R: validate via delta-rs
```

| Concern | Local engine | Spark engine |
|---|---|---|
| Read landing | DuckDB `read_json(columns=..., filename=true)` | `spark.read.schema(spark_ddl).json(src)` |
| Lineage column | `filename` → `_source_file` | `_metadata.file_path` → `_source_file` |
| Dialect macros | `epoch()`, `isodow()` | `unix_timestamp()`, `weekday()+1` |
| Delta write | `write_deltalake(mode="overwrite", schema_mode="overwrite")` | `df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")` |
| Next step reads | `con.register(name, DeltaTable(...).to_pyarrow_table())` | `spark.read.format("delta").load(...).createOrReplaceTempView(name)` |
