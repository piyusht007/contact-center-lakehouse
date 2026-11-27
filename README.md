# Contact-Center Lakehouse

[![CI](https://github.com/piyusht007/contact-center-lakehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/piyusht007/contact-center-lakehouse/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12-blue)
![Delta Lake](https://img.shields.io/badge/storage-Delta%20Lake-00ADD4)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Synthetic call/chat events → Bronze / Silver / Gold Delta tables → Power BI**, with
KPI parity tests that prove the numbers on the dashboard are the numbers in the data.

> Everything here is synthetic and vendor-neutral. The event model reflects
> general contact-center domain knowledge (queues, sessions, transfers, abandons,
> service level) — no proprietary code, schemas, endpoints or customer data.

---

## Why this project

Contact-center analytics looks simple ("what's our AHT?") but is easy to get
subtly wrong:

- One customer **conversation** can span several **sessions** (every transfer is a new queue leg) — choose the wrong grain and transfer rate or AHT drift.
- Event streams are **at-least-once**, arrive **late** and contain **junk**.
- Dashboards often **average pre-computed ratios** across queues or days, which is mathematically wrong.
- Two teams computing "service level" two ways will never agree in a review.

This repo shows an end-to-end, testable answer: a medallion lakehouse with a
clear star schema, KPI definitions written down once, and automated **parity
tests** that recompute every KPI independently and fail CI if gold disagrees.

## Highlights

- 🎲 **Seeded synthetic generator** — voice + chat, 6 queues, 30 agents, transfers, abandons, wait/talk/wrap times, CSAT surveys; byte-identical output per seed. Injects duplicates, late arrivals and malformed events on purpose.
- 🥉🥈🥇 **Medallion pipeline** — the *same* SQL files run on **PySpark + Delta Lake** (production target: Fabric / Databricks / Synapse) and on a **JVM-free local engine** (DuckDB + `delta-rs`), so it runs on a laptop and in CI in seconds.
- ⭐ **Gold star schema** — `fact_session`, `fact_conversation`, `dim_agent`, `dim_queue`, `dim_date` and a daily KPI aggregate (`kpi_daily`).
- ✅ **71 pytest checks** — KPI parity against *three* independent references, plus data-quality checks (PKs, nulls, duplicates, referential integrity, domains) and SQL portability checks for Spark.
- 📊 **Power BI** — documented semantic model and a DAX measure library that follows the same ratio-of-sums contract.
- 🔁 **CI** — ruff + pytest on Linux/Windows, an end-to-end run, and a Spark job.

## Architecture

Every edge is labelled with who **reads (R)** and who **writes (W)**, using a real
example from the code. All lake writes go through the engine's `_materialize()`
and use **overwrite** (full refresh, no `MERGE` yet).

```mermaid
flowchart LR
    subgraph SRC["Synthetic source"]
        G["generator.generate()"]
        L[("landing/<br/>events/ingest_date=*/<br/>reference/*.jsonl")]
        M[["manifest.json<br/>ground truth"]]
    end

    subgraph LAKE["Delta Lake · lake/"]
        B["🥉 Bronze<br/>bronze_events<br/>bronze_agents · bronze_queues"]
        S["🥈 Silver<br/>silver_events · silver_quarantine<br/>silver_sessions · silver_conversations<br/>silver_agents · silver_queues"]
        GD["🥇 Gold<br/>fact_session · fact_conversation<br/>dim_agent · dim_queue · dim_date"]
        K["🥇 kpi_daily"]
    end

    ENG{{"Engine: Local (DuckDB + delta-rs)<br/>or Spark (PySpark + delta-spark)<br/>runs the same sql/**/*.sql"}}

    G -->|"W: _write_jsonl()<br/>one file per ingest_date"| L
    G -->|"W: manifest.json"| M
    L -->|"R: ingest_bronze() reads events/*/*.jsonl<br/>W: bronze_events · overwrite · partitionBy ingest_date"| B
    B -->|"R: silver_events.sql reads bronze_events<br/>W: silver_events · overwrite (dedup event_id)"| S
    S -->|"R: fact_session.sql reads silver_sessions LEFT JOIN silver_conversations<br/>W: fact_session · overwrite"| GD
    GD -->|"R: kpi_daily.sql reads fact_session<br/>W: kpi_daily · overwrite"| K
    ENG -.->|"executes STEPS in order"| LAKE

    K -->|"R: cmd_export() · W: export/*.parquet"| PBI["📊 Power BI"]
    K -->|"R: cmd_validate() reads kpi_daily"| V["✅ validate / pytest parity"]
    S -->|"R: reference.kpis_from_silver()"| V
    M -->|"R: test_gold_matches_generator_ground_truth"| V

    subgraph LEG["Legend"]
        direction LR
        LR1["R: reader · component + source table/path"]
        LW1["W: writer · target table/path + write mode"]
    end
```

**Reader / writer per hop** (all lake writes: `LocalEngine._materialize` →
`write_deltalake(mode="overwrite", schema_mode="overwrite")`, or
`SparkEngine._materialize` → `df.write.format("delta").mode("overwrite")`):

| Hop | Reader (R) — example | Writer (W) — target · mode |
|---|---|---|
| generator → landing | `generator.generate()` (in-memory simulation) | `_write_jsonl()` → `landing/events/ingest_date=YYYY-MM-DD/events.jsonl`, `landing/reference/{agents,queues}.jsonl` · file overwrite |
| landing → bronze | `ingest_bronze()` reads `events/*/*.jsonl` (DuckDB `read_json` / Spark `spark.read.json`) | `bronze_events` · overwrite, partitioned by `ingest_date`; `bronze_agents`, `bronze_queues` · overwrite |
| bronze → silver | `silver_events.sql`, `silver_quarantine.sql` read `bronze_events`; `silver_agents.sql` / `silver_queues.sql` read `bronze_agents` / `bronze_queues` | `silver_events`, `silver_quarantine`, `silver_agents`, `silver_queues` · overwrite |
| silver → silver | `silver_sessions.sql` reads `silver_events` LEFT JOIN `silver_queues`; `silver_conversations.sql` reads `silver_events` + `silver_sessions` | `silver_sessions`, `silver_conversations` · overwrite |
| silver → gold | `fact_session.sql` reads `silver_sessions` LEFT JOIN `silver_conversations`; `dim_agent.sql` reads `silver_agents` | `fact_session`, `fact_conversation`, `dim_*` · overwrite |
| gold → gold | `kpi_daily.sql` reads `fact_session` | `kpi_daily` · overwrite |
| gold → consumers | `cmd_export()` / `cmd_validate()` read gold via `deltalake.DeltaTable` | `export/*.parquet` (Power BI Desktop) |

After each write the engine re-reads the persisted Delta table and registers it
under its table name (DuckDB `con.register` / Spark temp view), so the next SQL
step's `FROM silver_events` reads exactly what was committed.

Step-by-step **sequence diagrams** (end-to-end `all`, re-runs, DuckDB vs Spark):
[`docs/pipeline_flows.md`](docs/pipeline_flows.md).

### Layers

| Layer | Purpose | Key rules |
|---|---|---|
| **Landing** | Raw JSON lines as delivered by the "platform" | Partitioned by delivery date (`ingest_date=`) |
| **Bronze** | Faithful copy of the whole (append-only) landing zone + lineage (`_source_file`, `_loaded_at`); rebuilt each run | No business logic; strings kept as strings |
| **Silver** | Clean, conformed entities | Type casting, validation → `silver_quarantine`, dedup on `event_id` (earliest delivery wins), latest-record-wins reference data, sessionization, durations |
| **Gold** | Star schema for BI | Additive 0/1 flags and second counters; `UNASSIGNED` agent member; KPI aggregate stores numerators **and** denominators |

## Data model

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
[`docs/event_model.md`](docs/event_model.md).

## KPI definitions

All KPIs are computed at **session** grain (one queue leg) and attributed to the
date the session was **queued**. Every KPI is a **ratio of additive sums**, so it
rolls up correctly to any level (day → week, queue → channel → total).

| KPI | Formula | Notes |
|---|---|---|
| **Offered** | count of sessions | each transfer leg is offered to its queue |
| **Answered** | sessions with `agent_answered` | |
| **Abandoned** | sessions ended with `end_reason = abandoned` | `offered = answered + abandoned` (tested) |
| **AHT** – Average Handle Time | Σ(talk + wrap) ÷ answered | seconds |
| **ASA** – Average Speed of Answer | Σ(queue wait of answered sessions) ÷ answered | seconds |
| **Abandon rate** | abandoned ÷ offered | |
| **Transfer rate** | transferred ÷ answered | only answered sessions can be transferred |
| **Service level** | answered within queue threshold ÷ offered | threshold per queue (voice 15–30 s, chat 60–90 s); abandons count against SL |
| **CSAT avg** | Σ score ÷ responses | survey attributed to the conversation's **final** session |

> Service level has several industry variants (e.g. excluding short abandons or
> using answered as the denominator). The chosen definition is documented here,
> implemented once in SQL, mirrored in DAX, and enforced by tests — that's the point.

Sample output of `python -m cclakehouse all` (seed 42, 14 days):

```text
channel  offered  answered  aht_seconds  asa_seconds  abandon_rate  transfer_rate  service_level  csat_avg
   chat     2020      1880      795.700       40.262         0.069          0.121          0.799     4.067
  voice     4204      3968      517.373       12.168         0.056          0.098          0.793     4.147
    ALL     6224      5848      606.849       21.200         0.060          0.105          0.795     4.122
```

## Quickstart

Requires Python 3.10+. No Java or Docker needed for the default (local) engine.

```bash
git clone https://github.com/piyusht007/contact-center-lakehouse.git
cd contact-center-lakehouse

python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m cclakehouse all            # generate -> bronze/silver/gold -> parity check -> KPI summary
pytest                               # 71 tests, ~10 s
```

Or use the task runners: `make install all test` (Linux/macOS) or
`.\tasks.ps1 install; .\tasks.ps1 all; .\tasks.ps1 test` (Windows).

## How to run

| Command | What it does |
|---|---|
| `python -m cclakehouse generate [--seed 42 --days 14 --conversations-per-day 400 --agents 30]` | Write synthetic landing data + `manifest.json` to `data/` |
| `python -m cclakehouse run [--engine local\|spark]` | Bronze → Silver → Gold Delta tables under `data/lake/` |
| `python -m cclakehouse validate` | Gold `kpi_daily` vs independent pandas recomputation; non-zero exit on mismatch |
| `python -m cclakehouse kpis` | Print KPI summary by channel |
| `python -m cclakehouse export` | Gold tables → `data/export/*.parquet` for Power BI Desktop |
| `python -m cclakehouse all` | generate + run + validate + kpis |

Use `--data <path-or-uri>` (before the sub-command) to change the data root.

### Running on Spark / Microsoft Fabric / Databricks

```bash
pip install -e ".[spark]"            # pyspark 3.5 + delta-spark 3.x, needs Java 11/17
python -m cclakehouse generate
python -m cclakehouse run --engine spark
python -m cclakehouse validate       # validates Spark-written Delta with the same parity check
```

In a notebook where `spark` already exists (Fabric, Databricks, Synapse):

```python
from cclakehouse.engines.spark import SparkEngine
from cclakehouse.paths import LakePaths

SparkEngine(LakePaths("abfss://<container>@<account>.dfs.core.windows.net/cc"), spark).run()
```

## Testing strategy

| Suite | What it proves |
|---|---|
| `test_kpi_parity.py` | Gold `kpi_daily` equals **(1)** a pandas re-implementation from raw silver timestamps (not silver's derived flags), **(2)** the generator's ground-truth counters in `manifest.json`, and **(3)** BI-style roll-ups from `fact_session` at several grains. Counts must match exactly; ratios within `1e-9` relative tolerance. Also guards against "average of averages". |
| `test_data_quality.py` | Unique PKs on every gold table, not-null keys, referential integrity for every FK, dedup/quarantine counts match what the generator injected, `offered = answered + abandoned`, one final session per conversation, value domains (CSAT 1–5, rates in [0,1], non-negative durations). |
| `test_generator.py` | Same seed → byte-identical landing files; different seed → different data; manifest accounts for every row. |
| `test_sql_portability.py` | Every SQL file parses as **Spark SQL** (via `sqlglot`) after dialect translation and binds in DuckDB against the real tables. |

Mutation sanity check performed during development: changing the service-level
comparison from `<=` to `<` in `silver_sessions.sql` makes three parity tests fail.

## Power BI

- [`powerbi/semantic_model.md`](powerbi/semantic_model.md) — tables, relationships, model settings, suggested pages, and connection options (Direct Lake, Delta connector, Parquet).
- [`powerbi/measures.dax`](powerbi/measures.dax) — measure library: AHT, ASA, Abandon/Transfer Rate, Service Level vs weighted target, CSAT, time intelligence and an in-report parity measure.

## Project structure

```text
contact-center-lakehouse/
├── .github/workflows/ci.yml        # ruff + pytest (Linux/Windows), e2e run, Spark job
├── docs/event_model.md             # synthetic event model & injected defects
├── docs/pipeline_flows.md          # sequence diagrams: `all`, re-runs, DuckDB vs Spark
├── powerbi/
│   ├── measures.dax                # DAX measure library
│   └── semantic_model.md           # semantic model description
├── src/cclakehouse/
│   ├── generator.py                # seeded synthetic data + ground-truth manifest
│   ├── pipeline.py                 # ordered steps + SQL dialect shim (cc_* macros)
│   ├── paths.py                    # lake layout (local paths or abfss:// URIs)
│   ├── reference.py                # independent pandas KPI implementation
│   ├── cli.py / __main__.py        # `python -m cclakehouse ...`
│   ├── engines/
│   │   ├── schemas.py              # bronze schemas shared by both engines
│   │   ├── local.py                # DuckDB + delta-rs
│   │   └── spark.py                # PySpark + Delta Lake
│   └── sql/
│       ├── silver/*.sql            # events, quarantine, sessions, conversations, agents, queues
│       └── gold/*.sql              # facts, dims, kpi_daily
├── tests/                          # parity, data quality, generator, SQL portability
├── Makefile · tasks.ps1            # task runners (bash / PowerShell)
├── pyproject.toml · requirements.txt
└── LICENSE
```

## Design decisions & trade-offs

- **SQL as the shared transformation layer.** Silver/gold logic is plain SQL in a
  portable subset that both Spark SQL and DuckDB accept. The few dialect
  differences (epoch seconds, ISO weekday) are expressed as `cc_*` pseudo-functions
  expanded by `pipeline.translate()`. *Trade-off:* no DataFrame-API niceties, but one
  source of truth, reviewable diffs, and the same logic on laptop and cluster.
- **Local engine without a JVM.** DuckDB + `delta-rs` writes real Delta tables
  (`_delta_log`), so tests exercise actual Delta I/O. *Trade-off:* Spark-specific
  behaviour (e.g. ANSI mode, shuffle) is only covered by the Spark CI job.
- **Session grain for KPIs.** Queue-level KPIs (ASA, SL, abandon) are defined per
  queue leg; conversation-level views (sessions per conversation, journey transfer
  rate) live in `fact_conversation`. Both are needed; mixing them is the classic bug.
- **Store numerators + denominators.** `kpi_daily` keeps additive totals next to
  ratios so any consumer can re-aggregate correctly; the DAX follows the same rule.
- **Earliest delivery wins** for duplicate `event_id`s, ordered by `enqueued_ts`
  then source file — deterministic and replay-safe.
- **Quarantine, don't drop.** Invalid rows go to `silver_quarantine` with a reason,
  so data-quality issues are observable.
- **`UNASSIGNED` agent member** keeps abandoned sessions joinable (no blank members in Power BI).
- **Full refresh, not incremental.** Every run overwrites silver/gold. Simple and
  correct for a demo; late events are handled because logic is event-time based.
  See roadmap for `MERGE`-based incremental processing.
- **SCD type 1 dimensions.** Latest agent record wins; historical team changes are
  not preserved yet.
- **Simplified simulation.** No agent concurrency/occupancy modelling; waits are
  sampled, not produced by a queueing simulation. Good enough to exercise the model.

## Roadmap

- [ ] Incremental bronze → silver with Delta `MERGE` and watermarking on `enqueued_ts`
- [ ] SCD type 2 `dim_agent` (team/site history) with effective dates
- [ ] Interval (15/30-min) KPI table for workforce-management style views
- [ ] Agent state events (available/busy/break) → occupancy & utilisation
- [ ] Data contracts (e.g. JSON Schema) on landing + Great Expectations-style reports
- [ ] Fabric deployment: Data Pipeline + notebook + Direct Lake semantic model as code (TMDL)
- [ ] Publish a sample Power BI report screenshot

## License

[MIT](LICENSE) © 2026 Piyush Tiwari
