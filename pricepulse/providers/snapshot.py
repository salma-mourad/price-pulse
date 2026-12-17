"""Lecture des fichiers de collecte (data/raw) et recherche hors ligne dans ces fichiers.

Chaque collecte est enregistrée dans un fichier `<source>_<outil>_<date>.json.gz` :

    {"source": "ebay", "collected_at": "...", "total_count": 123, "products": [ ...annonces brutes... ]}

Les annonces brutes restent dans le format natif de chaque marketplace : c'est le
provider de la source qui sait les convertir en PricePoint.
"""
from __future__ import annotations

import gzip
import json
import threading
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from pricepulse import config
from pricepulse.providers.search import ListingIndex


def source_of(path: Path, payload: Optional[dict] = None) -> str:
    """Source d'un fichier : champ « source » du fichier, sinon préfixe du nom (amazon_crawlbase_... -> amazon)."""
    if payload and payload.get("source"):
        return str(payload["source"]).lower()
    return path.name.split("_", 1)[0].lower()


def snapshot_files(source: Optional[str] = None, raw_dir: Optional[Path] = None) -> list[Path]:
    raw_dir = raw_dir or config.RAW_DIR
    pattern = f"{source}_*.json*" if source else "*_*.json*"
    return sorted(p for p in raw_dir.glob(pattern) if p.is_file())


def load_raw_snapshots(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Lit les fichiers de collecte (.json ou .json.gz) ; chaque annonce garde son fichier et sa source."""
    records: list[dict[str, Any]] = []
    for path in sorted(paths):
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
        source = source_of(path, payload)
        for product in payload.get("products", []):
            record = dict(product, _source_file=path.name, _source=source)
            if "collected_at" not in record and payload.get("collected_at"):
                record["collected_at"] = payload["collected_at"]
            records.append(record)
    return records


def save_snapshot(source: str, tool: str, products: list[dict[str, Any]], collected_at: str,
                  raw_dir: Optional[Path] = None) -> Path:
    raw_dir = raw_dir or config.RAW_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = collected_at[:16].replace(":", "")
    path = raw_dir / f"{source}_{tool}_{stamp}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"source": source, "tool": tool, "collected_at": collected_at, "total_count": len(products),
                   "products": products}, handle, ensure_ascii=False)
    return path


class SnapshotIndex:
    """Index de recherche partagé (construit une seule fois par ensemble de fichiers)."""

    _cache: dict[tuple, ListingIndex] = {}
    _lock = threading.Lock()

    @classmethod
    def get(cls, files: tuple[Path, ...], title: Callable[[dict], str]) -> ListingIndex:
        with cls._lock:
            if files not in cls._cache:
                cls._cache[files] = ListingIndex(load_raw_snapshots(files), title)
            return cls._cache[files]

    @classmethod
    def clear(cls) -> None:
        with cls._lock:
            cls._cache.clear()
