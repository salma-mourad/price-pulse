"""Étape 1 du pipeline : lecture des fichiers de collecte bruts (data/raw), toutes sources confondues."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pricepulse import config
from pricepulse.providers.snapshot import load_raw_snapshots, snapshot_files


@dataclass
class ExtractResult:
    batch_id: str
    files: list[str]
    records: list[dict[str, Any]]

    @property
    def counts_by_source(self) -> dict[str, int]:
        return dict(Counter(r["_source"] for r in self.records))


def new_batch_id() -> str:
    return datetime.now(timezone.utc).strftime("batch_%Y%m%dT%H%M%S%f")


def extract_raw(raw_dir: Optional[Path] = None) -> ExtractResult:
    files = snapshot_files(raw_dir=raw_dir or config.RAW_DIR)
    if not files:
        raise FileNotFoundError(f"aucun fichier de collecte dans {raw_dir or config.RAW_DIR}")
    return ExtractResult(new_batch_id(), [f.name for f in files], load_raw_snapshots(files))
