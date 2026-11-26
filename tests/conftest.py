from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from deltalake import DeltaTable

from cclakehouse.engines.local import LocalEngine
from cclakehouse.generator import GeneratorConfig, generate
from cclakehouse.paths import LakePaths

TEST_CONFIG = GeneratorConfig(
    seed=7, start_date=date(2026, 2, 2), days=4, conversations_per_day=250, n_agents=20
)


@dataclass
class Lake:
    root: Path
    paths: LakePaths
    manifest: dict
    row_counts: dict[str, int]

    def read(self, layer: str, name: str) -> pd.DataFrame:
        return DeltaTable(self.paths.table(layer, name)).to_pandas()


@pytest.fixture(scope="session")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    root = tmp_path_factory.mktemp("lake")
    generate(TEST_CONFIG, root)
    paths = LakePaths(str(root))
    counts = LocalEngine(paths).run()
    manifest = json.loads(Path(paths.manifest).read_text("utf-8"))
    return Lake(root=root, paths=paths, manifest=manifest, row_counts=counts)


@pytest.fixture(scope="session")
def gold(lake: Lake) -> dict[str, pd.DataFrame]:
    names = ["dim_date", "dim_queue", "dim_agent", "fact_session", "fact_conversation", "kpi_daily"]
    return {n: lake.read("gold", n) for n in names}


@pytest.fixture(scope="session")
def silver(lake: Lake) -> dict[str, pd.DataFrame]:
    names = [
        "silver_events",
        "silver_quarantine",
        "silver_sessions",
        "silver_conversations",
        "silver_queues",
        "silver_agents",
    ]
    return {n: lake.read("silver", n) for n in names}
