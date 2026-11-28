# Architecture (technical detail)

The plain-language overview is in the [README](../README.md). This page is the
reference: who reads and writes every table, the layer rules, and the gold data model.

## Reader / writer per hop

Every edge is labelled with who **reads (R)** and who **writes (W)**, using a real
example from the code. All lake writes go through the engine's `_materialize()`
and use **overwrite** in the default `--mode full`. The opt-in `--mode incremental`
(local engine) appends, MERGEs or replaces by predicate instead: see the
*Incremental mode* column below and [`incremental.md`](incremental.md).

```mermaid
flowchart TB
    G["generator.generate()"]
    L[("landing/<br/>events/ingest_date=*/<br/>reference/*.jsonl")]
    M[["manifest.json<br/>ground truth"]]

    subgraph LAKE["Delta Lake · lake/ (Local or Spark engine)"]
        B["🥉 Bronze<br/>bronze_events · bronze_agents<br/>bronze_queues"]
        S["🥈 Silver<br/>silver_events · silver_quarantine<br/>silver_sessions · silver_conversations<br/>silver_agents · silver_queues"]
        GD["🥇 Gold<br/>fact_session · fact_conversation<br/>dim_agent · dim_queue · dim_date"]
        K["🥇 kpi_daily"]
    end

    PBI["📊 Power BI"]
    V["✅ validate / pytest parity"]

    G -->|"W: _write_jsonl()<br/>⚙ Python json"| L
    G -->|"W: manifest.json"| M
    L -->|"R: ingest_bronze()<br/>W: bronze_events · overwrite<br/>⚙ DuckDB read_json → delta-rs<br/>⚙ Spark read.json → delta-spark"| B
    B -->|"R: silver_events.sql<br/>W: silver_events · overwrite<br/>⚙ DuckDB → delta-rs<br/>⚙ Spark SQL → delta-spark"| S
    S -->|"R: fact_session.sql<br/>W: fact_session · overwrite<br/>⚙ DuckDB → delta-rs<br/>⚙ Spark SQL → delta-spark"| GD
    GD -->|"R: kpi_daily.sql<br/>W: kpi_daily · overwrite<br/>⚙ same as above"| K
    K -->|"R: cmd_export()<br/>W: export/*.parquet<br/>⚙ delta-rs → pandas"| PBI
    K -->|"R: cmd_validate()<br/>⚙ delta-rs → pandas"| V
    S -->|"R: kpis_from_silver()"| V
    M -->|"R: parity tests"| V
```

Legend: **R** is the component that reads the upstream table or path. **W** is
the target it writes, with the write mode. **⚙** is the engine or library that
does the work (local engine first, then Spark). The table below lists every hop.

**Reader / writer per hop** (all lake writes: `LocalEngine._materialize` →
`write_deltalake(mode="overwrite", schema_mode="overwrite")`, or
`SparkEngine._materialize` → `df.write.format("delta").mode("overwrite")`):

| Hop | Reader (R) — example | Writer (W) — target · mode (full) | Incremental mode (local) | ⚙ Engine: local · spark |
|---|---|---|---|---|
| generator → landing | `generator.generate()` (in-memory simulation) | `_write_jsonl()` → `landing/events/ingest_date=YYYY-MM-DD/events.jsonl`, `landing/reference/{agents,queues}.jsonl` · file overwrite | `generate --append` adds new `batchNNN` files, never rewrites old ones | Python (`random`, `json`), same for both |
| landing → bronze | `ingest_bronze()` reads `events/*/*.jsonl` (DuckDB `read_json` / Spark `spark.read.json`) | `bronze_events` · overwrite, partitioned by `ingest_date`; `bronze_agents`, `bronze_queues` · overwrite | `bronze_events`: delete by `_source_file` then **append** (new files only); reference tables untouched (a change forces a bootstrap) | DuckDB `read_json` → Arrow → delta-rs `write_deltalake` · Spark `read.json` → delta-spark `save` |
| bronze → silver | `silver_events.sql`, `silver_quarantine.sql` read `bronze_events`; `silver_agents.sql` / `silver_queues.sql` read `bronze_agents` / `bronze_queues` | `silver_events`, `silver_quarantine`, `silver_agents`, `silver_queues` · overwrite | `silver_events` **MERGE** on `event_id` (affected conversations); `silver_quarantine` delete + append by `_source_file`; agents/queues untouched | DuckDB SQL → delta-rs · Spark SQL → delta-spark |
| silver → silver | `silver_sessions.sql` reads `silver_events` LEFT JOIN `silver_queues`; `silver_conversations.sql` reads `silver_events` + `silver_sessions` | `silver_sessions`, `silver_conversations` · overwrite | **MERGE** on `session_id` / `conversation_id` | DuckDB SQL → delta-rs · Spark SQL → delta-spark |
| silver → gold | `fact_session.sql` reads `silver_sessions` LEFT JOIN `silver_conversations`; `dim_agent.sql` reads `silver_agents` | `fact_session`, `fact_conversation`, `dim_*` · overwrite | `fact_session`, `fact_conversation`, `dim_date` **MERGE** on natural key; `dim_agent` / `dim_queue` untouched | DuckDB SQL → delta-rs · Spark SQL → delta-spark |
| gold → gold | `kpi_daily.sql` reads `fact_session` | `kpi_daily` · overwrite | `kpi_daily` overwrite **with predicate** `date_key IN (affected dates)` | DuckDB SQL → delta-rs · Spark SQL → delta-spark |
| gold → consumers | `cmd_export()` / `cmd_validate()` read gold via `deltalake.DeltaTable` | `export/*.parquet` (Power BI Desktop) | same; `validate --compare-full` also diffs every table vs a full rebuild | delta-rs `to_pandas()` → pandas (`reference.py`, `to_parquet`), same for both |

After each write the engine re-reads the persisted Delta table and registers it
under its table name, so the next SQL
step's `FROM silver_events` reads exactly what was committed. Local:
delta-rs `DeltaTable(...).to_pyarrow_table()` → DuckDB `con.register` (an Arrow
handoff, not `delta_scan`). Spark: `spark.read.format("delta").load(...)` →
`createOrReplaceTempView`.

Step-by-step **sequence diagrams** (end-to-end `all`, re-runs, DuckDB vs Spark, incremental):
[`pipeline_flows.md`](pipeline_flows.md).

## Layers

| Layer | Purpose | Key rules |
|---|---|---|
| **Landing** | Raw JSON lines as delivered by the "platform" | Partitioned by delivery date (`ingest_date=`) |
| **Bronze** | Faithful copy of the whole (append-only) landing zone + lineage (`_source_file`, `_loaded_at`); rebuilt each full run, appended per new file in incremental mode | No business logic; strings kept as strings |
| **Silver** | Clean, conformed entities | Type casting, validation → `silver_quarantine`, dedup on `event_id` (earliest delivery wins), latest-record-wins reference data, sessionization, durations |
| **Gold** | Star schema for BI | Additive 0/1 flags and second counters; `UNASSIGNED` agent member; KPI aggregate stores numerators **and** denominators |

## Data model (gold star schema)

```mermaid
erDiagram
    dim_date ||--o{ fact_session : "date_key"
    dim_queue ||--o{ fact_session : "queue_id"
    dim_agent ||--o{ fact_session : "agent_id"
    dim_date ||--o{ fact_conversation : "date_key"
    dim_queue ||--o{ fact_conversation : "final_queue_id"
    dim_agent ||--o{ fact_conversation : "final_agent_id"
    fact_conversation ||--|{ fact_session : "conversation_id (1..n legs)"
    dim_date ||--o{ kpi_daily : "date_key"
    dim_queue ||--o{ kpi_daily : "queue_id"

    fact_session {
        string session_id PK
        string conversation_id FK
        int session_seq
        int date_key FK
        string queue_id FK
        string agent_id FK
        string channel
        string end_reason
        bigint wait_seconds
        bigint talk_seconds
        bigint wrap_seconds
        bigint handle_seconds
        bigint answer_wait_seconds
        int answered_flag
        int abandoned_flag
        int transferred_flag
        int answered_within_sl_flag
        int final_session_flag
        int csat_score
    }
    fact_conversation {
        string conversation_id PK
        int date_key FK
        string channel
        string first_queue_id FK
        string final_queue_id FK
        string final_agent_id FK
        string outcome
        int session_count
        int transfer_count
        bigint total_wait_seconds
        bigint total_handle_seconds
        bigint duration_seconds
        int abandoned_flag
        int csat_score
    }
    kpi_daily {
        int date_key PK
        string queue_id PK
        string channel PK
        bigint offered
        bigint answered
        bigint abandoned
        bigint transferred
        bigint answered_within_sl
        bigint handle_seconds_total
        bigint answer_wait_seconds_total
        double aht_seconds
        double asa_seconds
        double abandon_rate
        double transfer_rate
        double service_level
        double csat_avg
    }
    dim_queue {
        string queue_id PK
        string queue_name
        string channel
        string line_of_business
        int sl_threshold_seconds
        double sl_target
    }
    dim_agent {
        string agent_id PK
        string agent_name
        string team
        string site
        int tier
        date hire_date
        string skills
    }
    dim_date {
        int date_key PK
        date calendar_date
        int year
        int quarter
        int month
        string day_name
        boolean is_weekend
    }
```

Event-level details (event types, simulation rules, injected defects) are in
[`event_model.md`](event_model.md).
