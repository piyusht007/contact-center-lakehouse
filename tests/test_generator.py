"""Generator reproducibility and realism checks."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

from cclakehouse.generator import QUEUES, GeneratorConfig, generate

SMALL = GeneratorConfig(seed=123, days=2, conversations_per_day=60, n_agents=10)


def _digest(root: Path) -> str:
    h = hashlib.sha256()
    for f in sorted((root / "landing").rglob("*.jsonl")):
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def test_same_seed_is_byte_identical(tmp_path: Path) -> None:
    generate(SMALL, tmp_path / "a")
    generate(SMALL, tmp_path / "b")
    assert _digest(tmp_path / "a") == _digest(tmp_path / "b")


def test_different_seed_differs(tmp_path: Path) -> None:
    generate(SMALL, tmp_path / "a")
    generate(replace(SMALL, seed=124), tmp_path / "b")
    assert _digest(tmp_path / "a") != _digest(tmp_path / "b")


def test_manifest_accounts_for_every_landing_row(tmp_path: Path) -> None:
    m = generate(SMALL, tmp_path)
    lines = sum(
        len(f.read_text("utf-8").splitlines())
        for f in (tmp_path / "landing" / "events").rglob("*.jsonl")
    )
    assert lines == m["landing_rows"]
    assert m["landing_rows"] == (
        m["valid_unique_events"] + m["duplicate_events"] + m["malformed_events"]
    )
    assert m["malformed_events"] >= 1
    assert m["sessions"] >= m["conversations"]


def test_every_queue_is_staffed_and_used(tmp_path: Path) -> None:
    m = generate(replace(SMALL, conversations_per_day=300), tmp_path)
    used = {row["queue_id"] for row in m["truth_daily_queue"]}
    assert used == {q.queue_id for q in QUEUES}
