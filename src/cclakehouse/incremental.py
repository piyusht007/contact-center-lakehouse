"""Incremental mode: checkpoint state, landing-file bookkeeping and lake comparison.

The checkpoint is a small JSON file at ``lake/_checkpoints/incremental.json`` that
records which landing files are already in the lake (path + SHA-256). The engine
decides what to do from it with :func:`plan_run`:

* ``bootstrap`` - no usable checkpoint (first run, unreadable file, lake missing,
  a landed file was changed/removed, or reference data changed): rebuild
  everything from landing (exactly the full-refresh path), then write a checkpoint.
* ``incremental`` - only *new* landing files are processed.
* ``noop`` - nothing new has landed; nothing is written.

The checkpoint is committed **after** all Delta writes succeed, so a crash at any
point simply makes the next run reprocess the same files. Every write in the
incremental path is idempotent (delete-then-append by source file, MERGE by key,
replace-where by date), so reprocessing converges to the same tables.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cclakehouse.engines.schemas import BRONZE_SOURCES
from cclakehouse.paths import LakePaths

CHECKPOINT_FORMAT = 1
MAX_HISTORY = 20


class CheckpointError(ValueError):
    """The checkpoint exists but cannot be trusted."""


@dataclass(frozen=True)
class LandingFile:
    key: str  # path relative to the landing root, e.g. events/ingest_date=.../events.jsonl
    path: str  # path handed to the engine (also stored in bronze ``_source_file``)
    sha256: str
    bytes: int


@dataclass
class RunPlan:
    action: str  # "bootstrap" | "incremental" | "noop"
    reason: str
    event_files: dict[str, LandingFile]
    reference_files: dict[str, LandingFile]
    new_files: list[LandingFile] = field(default_factory=list)
    checkpoint: dict | None = None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _scan(landing: Path, pattern: str) -> dict[str, LandingFile]:
    files = {}
    for f in sorted(landing.glob(pattern)):
        key = f.relative_to(landing).as_posix()
        files[key] = LandingFile(key, f.as_posix(), _sha256(f), f.stat().st_size)
    return files


def scan_landing(paths: LakePaths) -> tuple[dict[str, LandingFile], dict[str, LandingFile]]:
    """Return (event files, reference files) currently in the landing zone."""
    landing = Path(paths.landing)
    events_pattern = BRONZE_SOURCES["bronze_events"][0]
    reference: dict[str, LandingFile] = {}
    for name, (pattern, _) in BRONZE_SOURCES.items():
        if name != "bronze_events":
            reference.update(_scan(landing, pattern))
    return _scan(landing, events_pattern), reference


def require_local(paths: LakePaths) -> None:
    if paths.is_uri:
        raise SystemExit(
            "incremental mode keeps its checkpoint on the local file system; "
            "use a local --data path (or --mode full for URIs)"
        )


def load_checkpoint(paths: LakePaths) -> dict | None:
    """Return the checkpoint, ``None`` if there is none, or raise :class:`CheckpointError`."""
    path = Path(paths.checkpoint)
    if not path.exists():
        return None
    try:
        state = json.loads(path.read_text("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError(f"unreadable checkpoint {path}: {exc}") from exc
    if not isinstance(state, dict) or state.get("format") != CHECKPOINT_FORMAT:
        raise CheckpointError(f"unsupported checkpoint format in {path}")
    if not isinstance(state.get("files"), dict) or not isinstance(state.get("reference"), dict):
        raise CheckpointError(f"checkpoint {path} is missing 'files'/'reference'")
    return state


def save_checkpoint(paths: LakePaths, state: dict) -> None:
    """Write the checkpoint atomically (temp file + rename): it is either old or new."""
    path = Path(paths.checkpoint)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def reset_checkpoint(paths: LakePaths) -> bool:
    path = Path(paths.checkpoint)
    if path.exists():
        path.unlink()
        return True
    return False


def _lake_exists(paths: LakePaths, tables: list[tuple[str, str]]) -> bool:
    return all((Path(paths.table(layer, name)) / "_delta_log").is_dir() for layer, name in tables)


def plan_run(paths: LakePaths, tables: list[tuple[str, str]]) -> RunPlan:
    """Decide between bootstrap, incremental and no-op for the current landing zone."""
    events, reference = scan_landing(paths)

    def bootstrap(reason: str, checkpoint: dict | None = None) -> RunPlan:
        return RunPlan("bootstrap", reason, events, reference, list(events.values()), checkpoint)

    try:
        state = load_checkpoint(paths)
    except CheckpointError as exc:
        return bootstrap(f"checkpoint ignored ({exc})")
    if state is None:
        return bootstrap("no checkpoint yet (first incremental run)")
    if not _lake_exists(paths, tables):
        return bootstrap("checkpoint found but lake tables are missing", state)
    ref_now = {k: f.sha256 for k, f in reference.items()}
    if ref_now != state["reference"]:
        return bootstrap("reference data changed (queue/agent attributes affect history)", state)
    for key, seen in state["files"].items():
        current = events.get(key)
        if current is None:
            return bootstrap(f"landed file disappeared: {key} (landing is append-only)", state)
        if current.sha256 != seen.get("sha256"):
            return bootstrap(f"landed file was modified: {key} (landing is append-only)", state)
    new = [f for k, f in events.items() if k not in state["files"]]
    if not new:
        return RunPlan("noop", "no new landing files", events, reference, [], state)
    return RunPlan("incremental", f"{len(new)} new landing file(s)", events, reference, new, state)


def build_checkpoint(
    plan: RunPlan, mode: str, table_versions: dict[str, int], summary: dict
) -> dict:
    """New checkpoint state after a successful run (all files in the plan are now processed)."""
    previous = plan.checkpoint or {}
    run_id = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    files = {} if plan.action == "bootstrap" else dict(previous.get("files", {}))
    processed = plan.event_files.values() if plan.action == "bootstrap" else plan.new_files
    for f in processed:
        files[f.key] = {"sha256": f.sha256, "bytes": f.bytes, "run_id": run_id}
    run = {
        "run_id": run_id,
        "committed_at": now,
        "mode": mode,
        "action": plan.action,
        "reason": plan.reason,
        "new_files": sorted(f.key for f in processed),
        **summary,
    }
    history = (previous.get("history", []) + [run])[-MAX_HISTORY:]
    return {
        "format": CHECKPOINT_FORMAT,
        "updated_at": now,
        "files": files,
        "reference": {k: f.sha256 for k, f in plan.reference_files.items()},
        "table_versions": table_versions,
        "last_run": run,
        "history": history,
    }


def compare_lakes(a: LakePaths, b: LakePaths, tables: list[tuple[str, str]]) -> dict[str, dict]:
    """Row-level comparison of the same tables in two lakes (order-insensitive).

    Returns ``{table: {"rows_a", "rows_b", "mismatches"}}`` where ``mismatches``
    counts rows present on only one side after a full outer join on all columns.
    """
    from deltalake import DeltaTable

    result = {}
    for layer, name in tables:
        da = DeltaTable(a.table(layer, name)).to_pandas()
        db = DeltaTable(b.table(layer, name)).to_pandas()
        cols = [c for c in da.columns if c != "_loaded_at"]
        merged = da[cols].merge(db[cols], on=cols, how="outer", indicator=True)
        result[name] = {
            "rows_a": len(da),
            "rows_b": len(db),
            "mismatches": int((merged["_merge"] != "both").sum()) + abs(len(da) - len(db)),
        }
    return result
