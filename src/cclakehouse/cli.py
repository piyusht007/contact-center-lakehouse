"""Command-line interface: ``python -m cclakehouse <command>``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

from cclakehouse.generator import GeneratorConfig, generate
from cclakehouse.paths import LakePaths
from cclakehouse.pipeline import GOLD_TABLES

DEFAULT_DATA = "data"


def _engine(name: str, paths: LakePaths):
    if name == "local":
        from cclakehouse.engines.local import LocalEngine

        return LocalEngine(paths)
    if name == "spark":
        from cclakehouse.engines.spark import SparkEngine

        return SparkEngine(paths)
    raise SystemExit(f"unknown engine {name!r}")


def _next_start_date(data: str) -> str:
    """Day after the last generated day (``generate --append`` without --start-date)."""
    manifest = json.loads(Path(LakePaths(data).manifest).read_text("utf-8"))
    batches = manifest.get("batches") or [
        {"start_date": manifest["config"]["start_date"], "days": manifest["config"]["days"]}
    ]
    last = max(date.fromisoformat(b["start_date"]) + timedelta(days=b["days"]) for b in batches)
    return last.isoformat()


def cmd_generate(args: argparse.Namespace) -> None:
    append = getattr(args, "append", False)
    start = args.start_date or (_next_start_date(args.data) if append else "2026-01-05")
    cfg = GeneratorConfig(
        seed=args.seed,
        start_date=date.fromisoformat(start),
        days=args.days,
        conversations_per_day=args.conversations_per_day,
        n_agents=args.agents,
    )
    m = generate(cfg, args.data, append=append)
    b = m["batches"][-1]
    print(
        f"batch {b['batch']}: {b['conversations']} conversations from {b['start_date']} "
        f"for {b['days']} day(s), {b['landing_rows']} landing rows in {b['file_name']} files "
        f"(landing total: {m['landing_rows']} rows, {m['duplicate_events']} duplicates, "
        f"{m['malformed_events']} malformed) -> {Path(args.data) / 'landing'}"
    )


def cmd_run(args: argparse.Namespace) -> None:
    mode = getattr(args, "mode", "full")
    reset = getattr(args, "reset", False)
    if args.engine == "spark" and mode == "incremental":
        raise SystemExit(
            "--mode incremental is implemented for the local engine only "
            "(see docs/incremental.md, 'Spark'); use --mode full with --engine spark"
        )
    if reset and mode != "incremental":
        raise SystemExit("--reset only applies to --mode incremental")
    engine = _engine(args.engine, LakePaths(args.data))
    counts = engine.run(mode=mode, reset=reset) if args.engine == "local" else engine.run()
    report = getattr(engine, "report", {})
    if report:
        print(f"mode={report['mode']} action={report['action']}: {report['reason']}")
        if report["action"] == "incremental":
            print(
                f"  new files: {report['new_files']}, affected conversations: "
                f"{report['affected_conversations']}, affected dates: "
                f"{len(report['affected_dates'])}  (rows written this run below)"
            )
    if not counts:
        print("  nothing to do")
        return
    width = max(len(k) for k in counts)
    for name, rows in counts.items():
        print(f"  {name:<{width}}  {rows:>8,d}")


def _read_gold(paths: LakePaths, name: str):
    from deltalake import DeltaTable

    return DeltaTable(paths.table("gold", name)).to_pandas()


def cmd_export(args: argparse.Namespace) -> None:
    """Write gold tables as Parquet for Power BI Desktop (Get Data -> Parquet)."""
    paths = LakePaths(args.data)
    out = Path(paths.export)
    out.mkdir(parents=True, exist_ok=True)
    for name in GOLD_TABLES:
        df = _read_gold(paths, name)
        df.to_parquet(out / f"{name}.parquet", index=False)
        print(f"  {name:<18} {len(df):>8,d} rows -> {out / (name + '.parquet')}")


def cmd_kpis(args: argparse.Namespace) -> None:
    from cclakehouse.reference import rollup

    kpi = _read_gold(LakePaths(args.data), "kpi_daily")
    by = ["channel"]
    table = rollup(kpi, by)
    total = rollup(kpi, [])
    total.insert(0, "channel", "ALL")
    import pandas as pd

    view = pd.concat([table, total], ignore_index=True)[
        [
            "channel",
            "offered",
            "answered",
            "aht_seconds",
            "asa_seconds",
            "abandon_rate",
            "transfer_rate",
            "service_level",
            "csat_avg",
        ]
    ]
    print(view.to_string(index=False, float_format=lambda v: f"{v:,.3f}"))


def cmd_validate(args: argparse.Namespace) -> None:
    """Compare gold kpi_daily with the independent pandas recomputation from silver."""
    import pandas as pd
    from deltalake import DeltaTable

    from cclakehouse.reference import COUNT_COLUMNS, KEYS, RATE_COLUMNS, kpis_from_silver

    paths = LakePaths(args.data)

    def silver(n: str) -> pd.DataFrame:
        return DeltaTable(paths.table("silver", n)).to_pandas()

    expected = kpis_from_silver(
        silver("silver_sessions"), silver("silver_queues"), silver("silver_conversations")
    )
    actual = _read_gold(paths, "kpi_daily")
    merged = expected.merge(
        actual, on=KEYS, how="outer", suffixes=("_ref", "_gold"), indicator=True
    )
    problems = int((merged["_merge"] != "both").sum())
    for c in COUNT_COLUMNS + RATE_COLUMNS:
        diff = (merged[f"{c}_ref"].astype(float) - merged[f"{c}_gold"].astype(float)).abs()
        problems += int((diff > 1e-9).sum())
    print(json.dumps({"rows_compared": len(merged), "mismatches": problems}))
    if getattr(args, "compare_full", False):
        problems += _compare_with_full(paths)
    if problems:
        sys.exit(1)


def _compare_with_full(paths: LakePaths) -> int:
    """Rebuild a full-refresh lake from the same landing zone and diff every silver/gold table.

    This is the incremental mode's correctness proof: after any sequence of incremental
    runs, the lake must be row-for-row identical to a from-scratch rebuild.
    """
    import tempfile

    from cclakehouse.engines.local import LocalEngine
    from cclakehouse.incremental import compare_lakes
    from cclakehouse.pipeline import STEPS

    tables = [(s.layer, s.name) for s in STEPS]
    with tempfile.TemporaryDirectory(prefix="cclakehouse-full-") as tmp:
        full = LakePaths(tmp, landing_root=paths.landing)
        engine = LocalEngine(full)
        engine.ingest_bronze()
        engine.run_transformations()
        diff = compare_lakes(paths, full, tables)
    bad = {k: v for k, v in diff.items() if v["mismatches"]}
    print(json.dumps({"compare_full": {"tables": len(diff), "tables_with_differences": bad}}))
    return sum(v["mismatches"] for v in bad.values())


def cmd_all(args: argparse.Namespace) -> None:
    cmd_generate(args)
    cmd_run(args)
    cmd_validate(args)
    cmd_kpis(args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cclakehouse", description=__doc__)
    p.add_argument("--data", default=DEFAULT_DATA, help="data root (local path or URI)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    def gen_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--seed", type=int, default=42)
        sp.add_argument(
            "--start-date",
            default=None,
            help="first day (default 2026-01-05, or the day after the last batch with --append)",
        )
        sp.add_argument("--days", type=int, default=14)
        sp.add_argument("--conversations-per-day", type=int, default=400)
        sp.add_argument("--agents", type=int, default=30)

    def engine_arg(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--engine", choices=["local", "spark"], default="local")
        sp.add_argument(
            "--mode",
            choices=["full", "incremental"],
            default="full",
            help="full: rebuild every table (default); incremental: only new landing files",
        )
        sp.add_argument(
            "--reset",
            action="store_true",
            help="incremental only: forget the checkpoint and rebuild from landing",
        )

    sp = sub.add_parser("generate", help="generate synthetic landing data")
    gen_args(sp)
    sp.add_argument(
        "--append",
        action="store_true",
        help="add a new batch of files next to the existing landing zone (for incremental runs)",
    )
    sp.set_defaults(func=cmd_generate)
    sp = sub.add_parser("run", help="bronze -> silver -> gold")
    engine_arg(sp)
    sp.set_defaults(func=cmd_run)
    sub.add_parser("export", help="export gold to Parquet").set_defaults(func=cmd_export)
    sub.add_parser("kpis", help="print KPI summary").set_defaults(func=cmd_kpis)
    sp = sub.add_parser("validate", help="KPI parity check")
    sp.add_argument(
        "--compare-full",
        action="store_true",
        help="also rebuild a full-refresh lake from the same landing and diff every table",
    )
    sp.set_defaults(func=cmd_validate)
    sp = sub.add_parser("all", help="generate + run + validate + kpis")
    gen_args(sp)
    engine_arg(sp)
    sp.set_defaults(func=cmd_all)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    args.func(args)


if __name__ == "__main__":
    main()
