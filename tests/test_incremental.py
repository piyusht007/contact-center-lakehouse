"""Incremental mode: checkpoint semantics, failure scenarios and parity with full refresh.

Every scenario ends with the same assertion: the incrementally maintained lake is
row-for-row identical to a full refresh built from the same landing zone.
"""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from deltalake import DeltaTable

from cclakehouse import incremental as inc
from cclakehouse.cli import main
from cclakehouse.engines.local import ALL_TABLES, LocalEngine
from cclakehouse.generator import GeneratorConfig, generate
from cclakehouse.paths import LakePaths
from cclakehouse.pipeline import STEPS

BASE = GeneratorConfig(
    seed=11, start_date=date(2026, 3, 2), days=3, conversations_per_day=120, n_agents=12
)
BATCH = GeneratorConfig(
    seed=11, start_date=date(2026, 3, 5), days=1, conversations_per_day=120, n_agents=12
)
TABLES = [(s.layer, s.name) for s in STEPS]


class Crash(RuntimeError):
    """Simulated process crash."""


@pytest.fixture(scope="module")
def base_landing(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("base")
    generate(BASE, root)
    return root


@pytest.fixture
def root(base_landing: Path, tmp_path: Path) -> Path:
    shutil.copytree(base_landing, tmp_path / "data")
    return tmp_path / "data"


def run(root: Path, **kw) -> LocalEngine:
    engine = LocalEngine(LakePaths(str(root)))
    engine.run(mode="incremental", **kw)
    return engine


def assert_matches_full(root: Path, tmp_path: Path) -> None:
    paths = LakePaths(str(root))
    full = LakePaths(str(tmp_path / "full"), landing_root=paths.landing)
    LocalEngine(full).run()
    diff = inc.compare_lakes(paths, full, TABLES)
    assert {k: v for k, v in diff.items() if v["mismatches"]} == {}
    landing_rows = sum(
        len(f.read_text("utf-8").splitlines())
        for f in Path(paths.landing, "events").rglob("*.jsonl")
    )
    assert DeltaTable(paths.table("bronze", "bronze_events")).count() == landing_rows


def versions(root: Path) -> dict[str, int]:
    paths = LakePaths(str(root))
    return {n: DeltaTable(paths.table(layer, n)).version() for layer, n in ALL_TABLES}


def checkpoint(root: Path) -> dict:
    return json.loads(Path(LakePaths(str(root)).checkpoint).read_text("utf-8"))


# --------------------------------------------------------------------- happy path


def test_first_run_bootstraps_and_records_every_file(root: Path) -> None:
    engine = run(root)
    assert engine.report["action"] == "bootstrap"
    state = checkpoint(root)
    landed = {p.relative_to(root / "landing").as_posix() for p in root.rglob("events*.jsonl")}
    assert set(state["files"]) == landed
    assert state["last_run"]["mode"] == "incremental"


def test_incremental_batches_equal_full_refresh(root: Path, tmp_path: Path) -> None:
    run(root)
    generate(BATCH, root, append=True)
    engine = run(root)
    assert engine.report["action"] == "incremental"
    assert engine.report["affected_conversations"] > 0
    generate(GeneratorConfig(**{**BATCH.__dict__, "start_date": date(2026, 3, 6)}), root, True)
    run(root)
    assert len(checkpoint(root)["history"]) == 3
    assert_matches_full(root, tmp_path)


def test_full_mode_also_writes_checkpoint(root: Path) -> None:
    LocalEngine(LakePaths(str(root))).run()
    assert checkpoint(root)["last_run"]["mode"] == "full"
    assert run(root).report["action"] == "noop"


# ---------------------------------------------------------------- failure scenarios


def test_noop_rerun_writes_nothing(root: Path) -> None:
    run(root)
    before, state = versions(root), checkpoint(root)
    engine = run(root)
    assert engine.report["action"] == "noop"
    assert versions(root) == before
    assert checkpoint(root) == state


def test_crash_after_bronze_before_checkpoint(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(root)
    generate(BATCH, root, append=True)
    state = checkpoint(root)

    def boom(self, new_events):
        raise Crash("killed after bronze append")

    with monkeypatch.context() as m:
        m.setattr(LocalEngine, "_incremental_silver_gold", boom)
        with pytest.raises(Crash):
            run(root)
    assert checkpoint(root) == state  # the checkpoint never moved
    assert run(root).report["action"] == "incremental"  # same files are retried
    assert_matches_full(root, tmp_path)  # ...and bronze holds no duplicates


def test_crash_mid_silver(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run(root)
    generate(BATCH, root, append=True)
    original, calls = LocalEngine._merge, []

    def flaky(self, name, table):
        calls.append(name)
        if name == "silver_sessions":
            raise Crash("killed between silver_events and silver_sessions")
        return original(self, name, table)

    with monkeypatch.context() as m:
        m.setattr(LocalEngine, "_merge", flaky)
        with pytest.raises(Crash):
            run(root)
    assert calls == ["silver_events", "silver_sessions"]
    run(root)
    assert_matches_full(root, tmp_path)


def test_crash_while_committing_checkpoint(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(root)
    generate(BATCH, root, append=True)
    with monkeypatch.context() as m:
        m.setattr(inc, "save_checkpoint", lambda *a: (_ for _ in ()).throw(Crash("disk full")))
        with pytest.raises(Crash):
            run(root)
    assert run(root).report["action"] == "incremental"
    assert_matches_full(root, tmp_path)


def test_replayed_file_under_new_name(root: Path, tmp_path: Path) -> None:
    run(root)
    src = next((root / "landing" / "events").glob("*/events.jsonl"))
    replay = root / "landing" / "events" / "ingest_date=2026-03-09" / "replay-0001.jsonl"
    replay.parent.mkdir(parents=True)
    shutil.copy(src, replay)
    engine = run(root)
    assert engine.report["action"] == "incremental"
    assert_matches_full(root, tmp_path)  # silver dedups by event_id, bronze keeps both


def test_redelivered_identical_file_is_skipped(root: Path) -> None:
    run(root)
    f = next((root / "landing" / "events").glob("*/events.jsonl"))
    f.write_bytes(f.read_bytes())  # same path + same content (new mtime)
    assert run(root).report["action"] == "noop"


def test_late_events_for_an_older_date(root: Path, tmp_path: Path) -> None:
    # Hold back the closing events of some day-1 conversations, land the rest...
    day1 = root / "landing" / "events" / "ingest_date=2026-03-02" / "events.jsonl"
    rows = [json.loads(line) for line in day1.read_text("utf-8").splitlines()]
    late_types = {"session_ended", "wrapup_completed", "conversation_ended", "survey_submitted"}
    convs = sorted({r["conversation_id"] for r in rows if r["conversation_id"]})[:15]
    held = [r for r in rows if r["conversation_id"] in convs and r["event_type"] in late_types]
    kept = [r for r in rows if r not in held]
    day1.write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")
    run(root)
    kpi_before = DeltaTable(LakePaths(str(root)).table("gold", "kpi_daily")).to_pandas()

    # ...then the missing events arrive days later in a new partition.
    late = root / "landing" / "events" / "ingest_date=2026-03-09" / "late-0001.jsonl"
    late.parent.mkdir(parents=True)
    late.write_text("".join(json.dumps(r) + "\n" for r in held), encoding="utf-8")
    engine = run(root)
    assert engine.report["affected_conversations"] == 15
    assert "20260302" in engine.report["affected_dates"]
    kpi_after = DeltaTable(LakePaths(str(root)).table("gold", "kpi_daily")).to_pandas()
    day = kpi_after["date_key"] == 20260302
    assert (
        not kpi_after[day]
        .reset_index(drop=True)
        .equals(kpi_before[kpi_before["date_key"] == 20260302].reset_index(drop=True))
    )
    assert_matches_full(root, tmp_path)


# ------------------------------------------------------------- checkpoint handling


def test_corrupt_checkpoint_falls_back_to_rebuild(root: Path, tmp_path: Path) -> None:
    run(root)
    generate(BATCH, root, append=True)
    Path(LakePaths(str(root)).checkpoint).write_text("{ not json", encoding="utf-8")
    engine = run(root)
    assert engine.report["action"] == "bootstrap"
    assert "checkpoint ignored" in engine.report["reason"]
    assert_matches_full(root, tmp_path)


def test_modified_landed_file_triggers_rebuild(root: Path, tmp_path: Path) -> None:
    run(root)
    f = next((root / "landing" / "events").glob("*/events.jsonl"))
    lines = f.read_text("utf-8").splitlines(keepends=True)
    f.write_text("".join(lines[:-5]), encoding="utf-8")
    engine = run(root)
    assert engine.report["action"] == "bootstrap"
    assert "modified" in engine.report["reason"]
    assert_matches_full(root, tmp_path)


def test_reference_change_triggers_rebuild(root: Path) -> None:
    run(root)
    queues = root / "landing" / "reference" / "queues.jsonl"
    queues.write_text(queues.read_text("utf-8").replace('"sl_target": 0.8', '"sl_target": 0.7'))
    assert "reference data changed" in run(root).report["reason"]


def test_reset_forgets_checkpoint(root: Path) -> None:
    run(root)
    engine = run(root, reset=True)
    assert engine.report["action"] == "bootstrap"
    assert "no checkpoint" in engine.report["reason"]


# ------------------------------------------------------------------------- CLI


def test_cli_incremental_with_compare_full(root: Path, capsys: pytest.CaptureFixture) -> None:
    data = ["--data", str(root)]
    main([*data, "run", "--mode", "incremental"])
    main([*data, "generate", "--append", "--days", "1", "--conversations-per-day", "80"])
    main([*data, "run", "--mode", "incremental"])
    main([*data, "validate", "--compare-full"])
    out = capsys.readouterr().out
    assert "batch 1: " in out and "from 2026-03-05" in out
    assert "action=incremental" in out
    assert '"tables_with_differences": {}' in out


def test_cli_rejects_spark_incremental(root: Path) -> None:
    with pytest.raises(SystemExit, match="local engine only"):
        main(["--data", str(root), "run", "--engine", "spark", "--mode", "incremental"])


def test_generate_append_adds_new_files_only(root: Path) -> None:
    before = {p: p.read_bytes() for p in (root / "landing").rglob("*.jsonl")}
    m = generate(BATCH, root, append=True)
    assert all(p.read_bytes() == b for p, b in before.items())
    assert [b["file_name"] for b in m["batches"]] == ["events.jsonl", "events-batch001.jsonl"]
    assert m["landing_rows"] == sum(
        len(f.read_text("utf-8").splitlines())
        for f in (root / "landing" / "events").rglob("*")
        if f.is_file()
    )
