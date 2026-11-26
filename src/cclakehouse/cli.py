"""Command-line interface: ``python -m cclakehouse <command>``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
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


def cmd_generate(args: argparse.Namespace) -> None:
    cfg = GeneratorConfig(
        seed=args.seed,
        start_date=date.fromisoformat(args.start_date),
        days=args.days,
        conversations_per_day=args.conversations_per_day,
        n_agents=args.agents,
    )
    m = generate(cfg, args.data)
    print(
        f"generated {m['conversations']} conversations, {m['sessions']} sessions, "
        f"{m['landing_rows']} landing rows ({m['duplicate_events']} duplicates, "
        f"{m['malformed_events']} malformed) -> {Path(args.data) / 'landing'}"
    )


def cmd_run(args: argparse.Namespace) -> None:
    counts = _engine(args.engine, LakePaths(args.data)).run()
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
    if problems:
        sys.exit(1)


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
        sp.add_argument("--start-date", default="2026-01-05")
        sp.add_argument("--days", type=int, default=14)
        sp.add_argument("--conversations-per-day", type=int, default=400)
        sp.add_argument("--agents", type=int, default=30)

    def engine_arg(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--engine", choices=["local", "spark"], default="local")

    sp = sub.add_parser("generate", help="generate synthetic landing data")
    gen_args(sp)
    sp.set_defaults(func=cmd_generate)
    sp = sub.add_parser("run", help="bronze -> silver -> gold")
    engine_arg(sp)
    sp.set_defaults(func=cmd_run)
    sub.add_parser("export", help="export gold to Parquet").set_defaults(func=cmd_export)
    sub.add_parser("kpis", help="print KPI summary").set_defaults(func=cmd_kpis)
    sub.add_parser("validate", help="KPI parity check").set_defaults(func=cmd_validate)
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
