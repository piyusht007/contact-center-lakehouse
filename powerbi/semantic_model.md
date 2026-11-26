# Power BI semantic model

The semantic model sits on the **gold** layer only. No `.pbix` is committed — the
model is small enough to rebuild in a few minutes from this description, and a
text description diffs cleanly in Git.

## Connecting

| Option | When | How |
|---|---|---|
| **Direct Lake** (Microsoft Fabric) | Production | Run the Spark engine with `LakePaths` pointing at a Fabric Lakehouse `Tables/` area (or register the gold folders as Lakehouse tables), then create a semantic model on those tables. |
| **Delta connector** (Power Query `DeltaLake.Table`) | Gold in ADLS Gen2 / OneLake | `DeltaLake.Table(AzureStorage.DataLake("https://<account>.dfs.core.windows.net/<container>/cc/lake/gold/fact_session"))` |
| **Parquet import** | Local demo | `make export` → *Get Data → Parquet* on each file in `data/export/`. |

## Tables

| Table | Type | Grain | Key | Rows (default run) |
|---|---|---|---|---|
| `fact_session` | Fact | one queue leg (session) of a conversation | `session_id` | ~6.2k |
| `fact_conversation` | Fact | one customer conversation (1..n sessions) | `conversation_id` | ~5.6k |
| `kpi_daily` | Aggregate | date × queue × channel | composite | 84 |
| `dim_date` | Dimension | calendar day | `date_key` (yyyymmdd) | 14 |
| `dim_queue` | Dimension | queue | `queue_id` | 6 |
| `dim_agent` | Dimension | agent (+ `UNASSIGNED` member) | `agent_id` | 31 |
| `_Measures` | Measure table | — | — | — |

## Relationships

All single-direction, many-to-one, dimension filters fact.

| From (many) | To (one) | Active | Notes |
|---|---|---|---|
| `fact_session[date_key]` | `dim_date[date_key]` | ✅ | session date = date the session was queued |
| `fact_session[queue_id]` | `dim_queue[queue_id]` | ✅ | |
| `fact_session[agent_id]` | `dim_agent[agent_id]` | ✅ | abandoned sessions → `UNASSIGNED` |
| `fact_conversation[date_key]` | `dim_date[date_key]` | ✅ | conversation date = start date |
| `fact_conversation[final_queue_id]` | `dim_queue[queue_id]` | ✅ | |
| `fact_conversation[first_queue_id]` | `dim_queue[queue_id]` | ❌ inactive | use with `USERELATIONSHIP` for "entry queue" analysis |
| `fact_conversation[final_agent_id]` | `dim_agent[agent_id]` | ✅ | |
| `kpi_daily[date_key]` | `dim_date[date_key]` | ✅ | |
| `kpi_daily[queue_id]` | `dim_queue[queue_id]` | ✅ | |

`fact_session` → `fact_conversation` is **not** modelled as a relationship (fact-to-fact);
use `conversation_id` in drill-through instead.

## Model settings

- Mark `dim_date` as a date table on `calendar_date`; sort `month_name` by `month`,
  `day_name` by `iso_day_of_week`.
- Hide all keys, `*_flag` columns and `*_total` columns; expose measures from
  [`measures.dax`](measures.dax) instead.
- Format: rates as `0.0%`, seconds as `#,0`, CSAT as `0.00`.
- `channel` exists on both facts: put a small calculated `dim_channel`
  (`DISTINCT(UNION(VALUES(fact_session[channel]), VALUES(fact_conversation[channel])))`)
  in front if you need one slicer across both facts.

## Suggested report pages

1. **Overview** — cards: Offered, Service Level vs Target, ASA, AHT (mm:ss), Abandon Rate, CSAT Avg;
   line chart: Service Level by day with target; bar: Offered by queue.
2. **Queues** — matrix of queue × KPI with conditional formatting against `sl_target`.
3. **Agents** — AHT, Answered, Transfer Rate, CSAT Avg by agent/team/site (excl. `UNASSIGNED`).
4. **Journeys** — Sessions per Conversation, Conversation Transfer Rate, entry vs final queue.
5. **Data quality** (hidden) — `[Parity: Service Level Diff]` card (must be 0), row counts.

## Why `kpi_daily` *and* the facts?

`kpi_daily` is the contract that the parity tests validate and the table that
downstream consumers (alerts, exports, other tools) can read without DAX. The
facts give Power BI full slice-and-dice. Both store **additive numerators and
denominators**, so any roll-up is a ratio of sums and the two always agree —
the `[Parity: …]` measure makes that visible inside the report too.
