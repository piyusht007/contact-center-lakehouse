"""Lake layout helpers. Works for local folders and for URIs (abfss://, s3://)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LakePaths:
    root: str

    @property
    def is_uri(self) -> bool:
        return "://" in self.root

    def _join(self, *parts: str) -> str:
        if self.is_uri:
            return "/".join([self.root.rstrip("/"), *parts])
        return str(Path(self.root, *parts))

    @property
    def landing(self) -> str:
        return self._join("landing")

    @property
    def manifest(self) -> str:
        return self._join("manifest.json")

    def table(self, layer: str, name: str) -> str:
        return self._join("lake", layer, name)

    @property
    def export(self) -> str:
        return self._join("export")
