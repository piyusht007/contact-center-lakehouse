# Incremental mode

The plain-language overview is in the [README](../README.md#two-modes-full-refresh-vs-incremental).
This page explains how `--mode incremental` decides what to do, what it writes, how
it recovers from crashes and bad input, and what it does not do (yet).

**Contents:** [In one minute](#in-one-minute) ·
[One run, step by step](#one-run-step-by-step) · [Files on disk](#files-on-disk) ·
[Worked example](#worked-example-3-batches-and-a-re-run) ·
[Failures and recovery](#failures-and-recovery) · [Why it is safe to repeat](#why-every-step-is-safe-to-repeat) ·
[Proof: same result as full refresh](#proof-same-result-as-a-full-refresh) ·
[Limitations](#limitations) · [Commands](#commands)

## In one minute

- **Full refresh** (the default, `--mode full`) reads every landing file and
  overwrites every table. It is simple and always correct, but its cost grows with
  history.
- **Incremental** (`--mode incremental`) remembers which landing files it has already
  processed, in a small JSON **checkpoint**. Each run:
  1. appends only the new files to bronze,
  2. recomputes only the conversations those files touch and MERGEs them into
     silver and gold,
  3. rewrites `kpi_daily` only for the dates those conversations belong to,
  4. saves the checkpoint **last**.
- If anything looks off (no checkpoint, a corrupt one, edited history, changed
  reference data) it falls back to a full rebuild by itself. That fallback is
  called a **bootstrap**.
- Incremental runs give **exactly** the same tables as a full refresh over the same
  files. CI checks this on every push with `validate --compare-full`.

Incremental mode is implemented for the **local engine** (DuckDB + delta-rs).
The Spark engine supports full refresh only; see [Limitations](#limitations).

## One run, step by step

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="diagrams/incremental-lifecycle-dark.svg">
  <img src="diagrams/incremental-lifecycle.svg" alt="plan_run compares landing with the checkpoint and picks noop, bootstrap or incremental; incremental runs bronze append, silver and gold MERGE, kpi date replace, then commits the checkpoint" width="100%">
</picture>

`incremental.plan_run()` hashes every landing file (sha256) and compares the result
with the checkpoint. The checks run in this order, and the first one that matches wins:

| # | Check | Action | Reason printed |
|---|---|---|---|
| 1 | Checkpoint unreadable, wrong format, or missing keys | **bootstrap** | `checkpoint ignored (...)` |
| 2 | No checkpoint file (or `--reset` deleted it) | **bootstrap** | `no checkpoint yet (first incremental run)` |
| 3 | Any lake table missing (no `_delta_log`) | **bootstrap** | `checkpoint found but lake tables are missing` |
| 4 | `reference/agents.jsonl` or `queues.jsonl` hash changed | **bootstrap** | `reference data changed ...` |
| 5 | A file in the checkpoint vanished or its hash changed | **bootstrap** | `landed file disappeared / was modified ...` |
| 6 | No new files | **noop** | `no new landing files` |
| 7 | Otherwise | **incremental** | `N new landing file(s)` |

Why bootstrap in cases 4 and 5? Reference data (queue targets, agent teams) feeds
every historical row, and landing is meant to be **append-only**. If history changed,
the only honest answer is to rebuild it.

What an **incremental** action does (all in `LocalEngine`, `engines/local.py`):

| Step | Function | Reads | Writes · how | Engine |
|---|---|---|---|---|
| ① Bronze | `_incremental_bronze()` | only the new landing files | `bronze_events` · delete rows whose `_source_file` is in the batch (left by an earlier crashed attempt), then **append**, partitioned by `ingest_date` | DuckDB `read_json` → Arrow → delta-rs `delete` + `write_deltalake(mode="append")` |
| ② Silver | `_incremental_silver_gold()` | the new bronze rows (for quarantine); **all** bronze rows of the affected conversations (old and new) | `silver_quarantine` · delete-then-append by `_source_file`; `silver_events`, `silver_sessions`, `silver_conversations` · **MERGE** on natural keys | same SQL files as full mode, DuckDB → delta-rs `DeltaTable.merge()` |
| ③ Gold | `_merge()` | the freshly recomputed silver rows | `dim_date`, `fact_session`, `fact_conversation` · **MERGE** | DuckDB SQL → delta-rs `merge` |
| ④ KPIs | `_replace_kpi_dates()` | `fact_session` rows for the affected dates (old dates ∪ new dates) | `kpi_daily` · **overwrite with a predicate** (`date_key IN (...)`, `OR date_key IS NULL` for open sessions) | DuckDB SQL → delta-rs `write_deltalake(mode="overwrite", predicate=...)` |
| ⑤ Commit | `_commit()` → `save_checkpoint()` | Delta versions of every table | `lake/_checkpoints/incremental.json` · temp file + `os.replace` (atomic) | Python |

MERGE keys (`pipeline.MERGE_KEYS`): `silver_events.event_id`,
`silver_sessions.session_id`, `silver_conversations.conversation_id`,
`dim_date.date_key`, `fact_session.session_id`, `fact_conversation.conversation_id`.
`bronze_agents`/`bronze_queues`, `silver_agents`/`silver_queues` and
`dim_agent`/`dim_queue` are not touched: reference data is unchanged, otherwise
check 4 would have triggered a bootstrap.

The sequence diagram for this flow is in
[`pipeline_flows.md`](pipeline_flows.md#4-incremental-run---mode-incremental).

## Files on disk

```text
data/
├── landing/                                   # append-only input
│   ├── events/ingest_date=2026-01-05/events.jsonl            # batch 0 (generate)
│   ├── events/ingest_date=2026-01-10/events-batch001.jsonl   # batch 1 (generate --append)
│   ├── events/ingest_date=2026-01-06/events-batch002.jsonl   # batch 2: late data for an old date
│   ├── reference/{agents,queues}.jsonl        # hashed; a change forces a rebuild
│   └── manifest.json                          # ground truth, summed over all batches
└── lake/
    ├── bronze/ silver/ gold/                  # the same Delta tables as full mode
    └── _checkpoints/
        └── incremental.json                   # written last, atomically
```

The checkpoint (shortened; real one from the CI sequence below):

```json
{
  "format": 1,
  "updated_at": "2026-…T…+00:00",
  "files": {
    "events/ingest_date=2026-01-05/events.jsonl":
      { "sha256": "048aa730…", "bytes": 727177, "run_id": "257615d827d4" },
    "events/ingest_date=2026-01-06/events-batch002.jsonl":
      { "sha256": "9c199747…", "bytes": 137555, "run_id": "d2b3fb4a3e95" }
  },
  "reference": {
    "reference/agents.jsonl": "35ddd7c8…",
    "reference/queues.jsonl": "0ffa880e…"
  },
  "table_versions": { "bronze/bronze_events": 2, "gold/kpi_daily": 2, "…": 0 },
  "last_run": {
    "run_id": "b7febc7a49c2", "mode": "incremental", "action": "incremental",
    "reason": "2 new landing file(s)",
    "new_files": ["events/ingest_date=2026-01-06/events-batch002.jsonl",
                  "events/ingest_date=2026-01-07/events-batch002.jsonl"],
    "affected_conversations": 51, "affected_dates": ["20260106"]
  },
  "history": ["… the last 20 last_run entries …"]
}
```

- **`files`** is the source of truth for "already processed". It stores one sha256
  per file. There is no timestamp watermark, so late files for old dates are never
  skipped.
- **`table_versions`** records the Delta version of each table at commit time. This
  is useful for auditing or time travel (`DeltaTable(path, version=…)`).
- **`run_id`** tells you which run picked up a file.
- **Full mode writes the checkpoint too** (local paths), so you can switch from full
  to incremental at any time without a bootstrap.

## Worked example: 3 batches and a re-run

These are the exact commands of the CI job, with real output (seed 42).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="diagrams/incremental-batches-dark.svg">
  <img src="diagrams/incremental-batches.svg" alt="Four runs with checkpoint before and after: bootstrap 6 files, +3 files for two new days, +2 files of late data for Jan 6, then a no-op" width="100%">
</picture>

```bash
D=data-inc
python -m cclakehouse --data $D generate --days 5 --conversations-per-day 300
python -m cclakehouse --data $D run --mode incremental     # 1: bootstrap (no checkpoint yet)
python -m cclakehouse --data $D generate --append --days 2 --conversations-per-day 300
python -m cclakehouse --data $D run --mode incremental     # 2: 3 new files
python -m cclakehouse --data $D generate --append --start-date 2026-01-06 --days 1 \
                                         --conversations-per-day 50
python -m cclakehouse --data $D run --mode incremental     # 3: 2 new files, OLD date
python -m cclakehouse --data $D run --mode incremental     # 4: noop
python -m cclakehouse --data $D validate --compare-full    # 0 differences in 12 tables
```

| Run | Checkpoint before | Plan | Work done | Checkpoint after |
|---|---|---|---|---|
| 1 | none | **bootstrap**: no checkpoint yet | Full rebuild: 10,379 bronze rows, 1,551 conversations, 30 `kpi_daily` rows (5 dates × 6 queue/channel rows). | 6 files (Jan 5–9, plus a Jan 10 file with late deliveries) |
| 2 | 6 files | **incremental**: 3 new landing files | +4,032 bronze rows; MERGE of 604 conversations and 672 sessions; `kpi_daily` replaced for Jan 10–11 (12 rows). | 9 files |
| 3 | 9 files | **incremental**: 2 new landing files | +340 bronze rows; MERGE of 51 conversations; `kpi_daily` replaced **only for Jan 6** (6 rows). Every other date is untouched. | 11 files |
| 4 | 11 files | **noop**: no new landing files | Nothing is written; Delta versions and checkpoint are unchanged. | 11 files |

Run 3 is the interesting one. `generate --append --start-date 2026-01-06` lands new
conversations for a date that was processed two runs ago. The checkpoint tracks
files, not dates, so those files are new. Their conversations belong to Jan 6, so
only that day's KPI rows are recomputed, from **all** of Jan 6's sessions (old and
new).

## Failures and recovery

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="diagrams/incremental-failures-dark.svg">
  <img src="diagrams/incremental-failures.svg" alt="Ten failure and input scenarios, where each one stops, and what the next run does: retry, incremental, noop or bootstrap" width="100%">
</picture>

Every scenario is a test in [`tests/test_incremental.py`](../tests/test_incremental.py).
Each one simulates the problem, runs again, and ends with `assert_matches_full()`.
That check builds a full-refresh lake from the same landing files and asserts that
all 12 tables are identical, and that `bronze_events` has exactly one row per
landing line.

| Scenario | What is on disk after it happens | What the next run does | Test |
|---|---|---|---|
| **Crash after the bronze append** (before silver) | New rows in `bronze_events`; old checkpoint | Same files are still "new". Their bronze rows are deleted by `_source_file` and re-appended, then silver and gold are processed. | `test_crash_after_bronze_before_checkpoint` |
| **Crash in the middle of silver** (e.g. after `silver_events`) | Bronze appended; `silver_events` merged; the rest untouched; old checkpoint | Repeats ①–④. The bronze rows are replaced, and MERGE by key overwrites the half-done rows with the same values. | `test_crash_mid_silver` |
| **Crash while saving the checkpoint** | All data committed; checkpoint temp file maybe half-written; old checkpoint intact (`os.replace` is atomic) | Repeats ①–④ once more: same result, then commits. | `test_crash_while_committing_checkpoint` |
| **Same file replayed under a new name** | A new file with old content | Processed as new. Bronze keeps both copies, as a full refresh would; silver dedups on `event_id` (earliest delivery wins), so the KPIs don't change. | `test_replayed_file_under_new_name` |
| **Same file re-delivered with the same name and content** | Same path, same sha256 (new mtime) | **noop**. Hashes, not timestamps, decide what is new. | `test_redelivered_identical_file_is_skipped` |
| **Late events for an older date** | A new file whose closing events belong to conversations from an earlier day | Re-reads **all** bronze rows of those conversations, MERGEs them, and replaces that old date in `kpi_daily`. | `test_late_events_for_an_older_date` |
| **Re-run with no new data** | Nothing new | **noop**: no Delta commits, checkpoint byte-identical. | `test_noop_rerun_writes_nothing` |
| **Checkpoint corrupt or unknown format** | Unreadable JSON | Warns `checkpoint ignored (...)` and **bootstraps**. | `test_corrupt_checkpoint_falls_back_to_rebuild` |
| **A landed file was edited or deleted** | Hash mismatch or missing file | **bootstrap**: history changed. | `test_modified_landed_file_triggers_rebuild` |
| **Reference data changed** | New hash for `agents.jsonl`/`queues.jsonl` | **bootstrap**: dims and session SLA targets affect every date. | `test_reference_change_triggers_rebuild` |
| **Operator wants a clean slate** | Anything | `run --mode incremental --reset` deletes the checkpoint and bootstraps. | `test_reset_forgets_checkpoint` |

The crash tests use `monkeypatch` to raise inside the real code path, e.g. on the
`_merge("silver_sessions", …)` call. They were checked against a deliberately broken
build: disabling the "delete rows of an interrupted attempt" line makes
`test_crash_after_bronze_before_checkpoint` fail with duplicate bronze rows.

## Why every step is safe to repeat

A retry re-runs ①–④ for the same files. That is only safe if running a step twice
gives the same result as running it once:

| Step | Write | Why a repeat is harmless |
|---|---|---|
| ① Bronze | delete rows `WHERE _source_file IN (batch)`, then append | Removes anything a crashed attempt wrote for these files before adding them again. |
| ② Quarantine | the same delete-then-append by `_source_file` | Same reasoning. |
| ②③ Silver / gold | MERGE on the natural key; matched rows are updated, the rest inserted | The recomputed rows depend only on bronze, which is the same on every attempt. Updating a row to the same values changes nothing. |
| ④ KPIs | overwrite `kpi_daily` where `date_key IN (dates)` | Delta replaces exactly those rows in one commit, recomputed from the whole of `fact_session` for those dates. |
| ⑤ Checkpoint | temp file + atomic rename | The file is either the old or the new version, never half of each. |

Three more facts keep incremental equal to full refresh:

- **Conversation scope, not file scope.** A new file can contain one late event for
  a conversation that started days ago. Silver is recomputed from *every* bronze row
  of each affected conversation, so dedup ("earliest delivery wins"),
  sessionisation and durations see the same input as a full refresh.
- **No deletes needed.** Bronze is append-only, so a key that existed before still
  exists. MERGE (update + insert) is therefore enough.
- **Old ∪ new dates.** `kpi_daily` is replaced for the dates the affected sessions had
  *before* the run and the dates they have *after* it, so a session can't leave
  behind a stale KPI row. NULL (`date_key IS NULL`, sessions still open) is covered
  too.

## Proof: same result as a full refresh

`python -m cclakehouse --data D validate --compare-full` first runs the normal KPI
parity check. It then builds a temporary **full-refresh** lake from the same landing
folder (`LakePaths(landing_root=...)`) and compares all 12 data tables with
`incremental.compare_lakes()`: an outer join on every column except `_loaded_at`. It
prints

```json
{"compare_full": {"tables": 12, "tables_with_differences": {}}}
```

and exits non-zero on any difference. CI runs the 4-run sequence above on Linux
(Python 3.10, 3.12) and Windows, and `test_incremental_batches_equal_full_refresh`
does the same in pytest.

## Limitations

These are deliberate, so the design stays small and honest:

- **Local engine only.** `run --engine spark --mode incremental` exits with a clear
  error. The same design maps directly onto Spark: delta-spark `MERGE INTO`,
  `replaceWhere` for `kpi_daily`, and a checkpoint on ABFS or DBFS. It is not shipped
  because there is no JVM in the local test loop to prove it.
- **Local `--data` paths only** for incremental: the checkpoint lives on the local
  file system. URIs (`abfss://`) work with full mode.
- **Use the same `--data` spelling every time.** `_source_file` stores the path as
  read, and the bronze retry deletes by it.
- **Landing is append-only.** Editing or deleting a landed file is detected and
  triggers a full rebuild instead of a partial fix.
- **Reference changes rebuild everything.** SCD-2 dimensions would allow a narrower
  update, but they are on the roadmap.
- **Affected-conversation scan.** Silver scope is found by filtering `bronze_events`
  on `conversation_id`. That is cheap here. At scale you'd cluster or Z-order bronze
  by `conversation_id`, or keep a small conversation → ingest_date index.
- **No Delta Change Data Feed.** The checkpoint already knows exactly which files are
  new, so CDF would add a dependency without adding information here.
- **One writer at a time.** There is no lock file. Run one pipeline per lake, as
  you would with a scheduler.

## Commands

| Command | What it does |
|---|---|
| `python -m cclakehouse run --mode incremental` | Plan, then noop, bootstrap or incremental |
| `python -m cclakehouse run --mode incremental --reset` | Forget the checkpoint and rebuild |
| `python -m cclakehouse all --mode incremental` | generate + incremental run + validate + kpis |
| `python -m cclakehouse generate --append [--days 2] [--start-date YYYY-MM-DD]` | Land one more batch (new seed per batch; default start is the day after the last batch) |
| `python -m cclakehouse validate --compare-full` | KPI parity check plus a table-by-table comparison with a full refresh |
| `make incremental` / `make append` / `make compare-full` | Same, via the Makefile (`.\tasks.ps1 <target>` on Windows) |
