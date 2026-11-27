# Pipeline flows (sequence diagrams)

These diagrams follow the actual code paths in `cli.py`, `generator.py`,
`engines/local.py`, `engines/spark.py`, `pipeline.py` and `reference.py`.
Each lake layer is its own coloured box (🥉 Bronze, 🥈 Silver, 🥇 Gold) listing its
real tables, and every message starts with the engine or library doing the work:
Python, DuckDB, delta-rs, pandas, Spark SQL or delta-spark.
For the static view (layers plus reader/writer per hop), see the
[architecture reference](architecture.md).

> GitHub renders each diagram in a lazy-loaded frame, so a diagram can appear
> blank until you scroll to it. Static PNG copies are in [`diagrams/`](diagrams/):
> [all run](diagrams/seq-all-run.png), [re-runs](diagrams/seq-rerun.png),
> [engines](diagrams/seq-engines.png), [architecture](diagrams/architecture.png).

## 1. End-to-end: `python -m cclakehouse all`

`cmd_all()` runs `generate`, then `run`, then `validate`, then `kpis`, all in one
process. The default engine is local (DuckDB + delta-rs).

```mermaid
%%{init: {"sequence": {"actorMargin": 12, "width": 116, "boxMargin": 6, "noteMargin": 8, "messageMargin": 26, "actorFontSize": 13, "messageFontSize": 13, "noteFontSize": 13}}}%%
sequenceDiagram
    autonumber
    participant CLI as cli all
    box rgba(120,120,120,0.10) Landing
    participant GEN as Python<br/>generator
    participant LND as landing/ JSONL<br/>manifest.json
    end
    box rgba(70,130,220,0.14) Engines and libraries
    participant DDB as DuckDB
    participant DRS as delta-rs
    participant PD as pandas<br/>reference.py
    end
    box rgba(205,127,50,0.18) 🥉 Bronze
    participant BR as bronze_events<br/>bronze_agents<br/>bronze_queues
    end
    box rgba(150,150,165,0.20) 🥈 Silver
    participant SV as silver_events<br/>_quarantine<br/>_queues · _agents<br/>_sessions<br/>_conversations
    end
    box rgba(218,165,32,0.20) 🥇 Gold
    participant GD as dim_date<br/>dim_queue<br/>dim_agent<br/>fact_session<br/>fact_conversation<br/>kpi_daily
    end
    CLI->>GEN: Python:<br/>generate(cfg)
    GEN->>LND: Python json:<br/>W events.jsonl<br/>per ingest_date
    GEN->>LND: Python json:<br/>W reference/*.jsonl<br/>manifest.json
    CLI->>DDB: run() with LocalEngine
    loop ingest_bronze: 3 tables
        DDB->>LND: DuckDB:<br/>read_json<br/>(filename=true)
        DDB->>DRS: Arrow table
        DRS->>BR: delta-rs:<br/>write_deltalake overwrite
        BR-->>DDB: delta-rs:<br/>to_pyarrow_table<br/>then con.register
    end
    loop 6 silver STEPS
        DDB->>BR: DuckDB:<br/>step SQL reads views
        DDB->>DRS: Arrow result
        DRS->>SV: delta-rs:<br/>write_deltalake overwrite
        SV-->>DDB: re-read and con.register
    end
    loop 6 gold STEPS
        DDB->>SV: DuckDB:<br/>step SQL reads views
        DDB->>DRS: Arrow result
        DRS->>GD: delta-rs:<br/>write_deltalake overwrite
        GD-->>DDB: re-read and con.register
    end
    DDB-->>CLI: row counts
    CLI->>DRS: validate
    SV-->>DRS: silver_sessions, queues,<br/>conversations
    DRS->>PD: delta-rs:<br/>to_pandas()
    PD->>PD: pandas:<br/>kpis_from_silver()
    GD-->>DRS: kpi_daily
    DRS->>PD: delta-rs:<br/>to_pandas()
    PD->>PD: pandas:<br/>merge and compare (tol 1e-9)
    alt mismatches
        PD-->>CLI: exit 1
    else parity OK
        PD-->>CLI: kpis:<br/>pandas rollup, print summary
    end
```

## 2. Re-runs (full refresh, no incremental mode yet)

The code has no incremental or `MERGE` path; that is on the roadmap. A re-run
rebuilds every table from the whole landing zone. Because every write uses
overwrite plus schema overwrite, re-runs are idempotent.

```mermaid
%%{init: {"sequence": {"actorMargin": 12, "width": 116, "boxMargin": 6, "noteMargin": 8, "messageMargin": 26, "actorFontSize": 13, "messageFontSize": 13, "noteFontSize": 13}}}%%
sequenceDiagram
    autonumber
    actor U as User
    box rgba(120,120,120,0.10) Landing
    participant GEN as Python<br/>generator
    participant LND as landing/ JSONL
    end
    box rgba(70,130,220,0.14) Engine, local or spark
    participant ENG as DuckDB or<br/>Spark SQL
    participant W as delta-rs or<br/>delta-spark
    end
    box rgba(205,127,50,0.18) 🥉 Bronze
    participant BR as bronze_events<br/>bronze_agents<br/>bronze_queues
    end
    box rgba(150,150,165,0.20) 🥈 Silver
    participant SV as silver_events<br/>_quarantine<br/>_queues · _agents<br/>_sessions<br/>_conversations
    end
    box rgba(218,165,32,0.20) 🥇 Gold
    participant GD as dim_date<br/>dim_queue<br/>dim_agent<br/>fact_session<br/>fact_conversation<br/>kpi_daily
    end
    U->>GEN: generate (same seed)
    GEN->>LND: Python json:<br/>rewrite events.jsonl
    Note over GEN,LND: Same seed, identical files.<br/>Older extra partitions stay.
    U->>ENG: run
    ENG->>LND: read_json or<br/>spark.read.json<br/>all ingest_date partitions
    ENG->>W: bronze rows
    W->>BR: overwrite, new Delta version
    loop 6 silver STEPS
        ENG->>BR: step SQL on re-read views
        ENG->>W: result
        W->>SV: overwrite + overwriteSchema
    end
    Note over SV: dedup on event_id,<br/>earliest delivery wins
    loop 6 gold STEPS
        ENG->>SV: step SQL on re-read views
        ENG->>W: result
        W->>GD: overwrite, new Delta version
    end
    Note over BR,GD: Old versions stay in _delta_log (time travel)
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
%%{init: {"sequence": {"actorMargin": 12, "width": 116, "boxMargin": 6, "noteMargin": 8, "messageMargin": 26, "actorFontSize": 13, "messageFontSize": 13, "noteFontSize": 13}}}%%
sequenceDiagram
    autonumber
    participant CLI as cli run
    box rgba(70,130,220,0.14) Local engine, default
    participant DDB as DuckDB
    participant DRS as delta-rs
    end
    box rgba(226,90,40,0.14) Spark engine
    participant SPK as PySpark<br/>Spark SQL
    participant DSP as delta-spark
    end
    box rgba(205,127,50,0.18) 🥉 Bronze
    participant BR as bronze_events<br/>bronze_agents<br/>bronze_queues
    end
    box rgba(150,150,165,0.20) 🥈 Silver
    participant SV as silver_events<br/>_quarantine<br/>_queues · _agents<br/>_sessions<br/>_conversations
    end
    box rgba(218,165,32,0.20) 🥇 Gold
    participant GD as dim_date<br/>dim_queue<br/>dim_agent<br/>fact_session<br/>fact_conversation<br/>kpi_daily
    end
    alt --engine local
        CLI->>DDB: LocalEngine.run()
        DDB->>DDB: DuckDB:<br/>read_json landing/<br/>filename as _source_file
        DDB->>DRS: Arrow table
        DRS->>BR: delta-rs:<br/>write_deltalake overwrite
        BR-->>DDB: to_pyarrow_table, con.register
        loop 12 STEPS
            DDB->>DDB: load_sql(step, duckdb)<br/>epoch(), isodow()
            DDB->>DRS: DuckDB:<br/>con.sql(step) to Arrow
            DRS->>SV: delta-rs:<br/>overwrite silver_*
            DRS->>GD: delta-rs:<br/>overwrite dim, fact, kpi
        end
    else --engine spark
        CLI->>SPK: SparkEngine.run()
        SPK->>SPK: Spark:<br/>read.schema(ddl).json<br/>_metadata.file_path
        SPK->>DSP: DataFrame
        DSP->>BR: delta-spark:<br/>mode(overwrite).save(path)
        BR-->>SPK: read.format(delta), temp view
        loop 12 STEPS
            SPK->>SPK: load_sql(step, spark)<br/>unix_timestamp(), weekday()+1
            SPK->>DSP: Spark SQL:<br/>spark.sql(step)
            DSP->>SV: delta-spark:<br/>overwrite silver_*
            DSP->>GD: delta-spark:<br/>overwrite dim, fact, kpi
        end
    end
    CLI->>DRS: validate always uses delta-rs
    GD-->>DRS: to_pandas() for parity
```

| Concern | Local engine | Spark engine |
|---|---|---|
| Read landing | DuckDB `read_json(columns=..., filename=true)` | `spark.read.schema(spark_ddl).json(src)` |
| Lineage column | `filename` → `_source_file` | `_metadata.file_path` → `_source_file` |
| Dialect macros | `epoch()`, `isodow()` | `unix_timestamp()`, `weekday()+1` |
| Delta write | `write_deltalake(mode="overwrite", schema_mode="overwrite")` | `df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")` |
| Next step reads | `con.register(name, DeltaTable(...).to_pyarrow_table())` | `spark.read.format("delta").load(...).createOrReplaceTempView(name)` |
