"""Lake layout helpers. Works for local folders and for URIs (abfss://, s3://)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LakePaths:
    root: str
    # Optional override so a second lake can be built from the same landing zone
    # (used by ``validate --compare-full``).
    landing_root: str | None = None

    @property
    def is_uri(self) -> bool:
        return "://" in self.root

    def _join(self, *parts: str) -> str:
        if self.is_uri:
            return "/".join([self.root.rstrip("/"), *parts])
        return str(Path(self.root, *parts))

    @property
    def landing(self) -> str:
        return self.landing_root or self._join("landing")

    @property
    def manifest(self) -> str:
        return self._join("manifest.json")

    def table(self, layer: str, name: str) -> str:
        return self._join("lake", layer, name)

    @property
    def checkpoint(self) -> str:
        """State file of the incremental mode (which landing files are already in the lake)."""
        return self._join("lake", "_checkpoints", "incremental.json")

    @property
    def export(self) -> str:
        return self._join("export")
