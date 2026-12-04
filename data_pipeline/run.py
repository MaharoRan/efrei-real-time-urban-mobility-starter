"""Exécution périodique du pipeline : extraction, transformation, chargement.

Usage :
    python -m data_pipeline.run             # collecte en continu
    python -m data_pipeline.run --once      # une seule collecte
    python -m data_pipeline.run --dry-run   # sans écriture dans les bases
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd
from dotenv import load_dotenv

from data_pipeline.extract import extract_snapshot
from data_pipeline.load import load_snapshot
from data_pipeline.transform import QualityReport, transform_vehicles, transform_weather

logger = logging.getLogger(__name__)

# Le flux Dott annonce un ttl de 300 secondes : collecter plus souvent est inutile.
DEFAULT_INTERVAL_SECONDS = 300
MIN_INTERVAL_SECONDS = 60


@dataclass(frozen=True)
class Snapshot:
    """Données nettoyées d'une collecte, prêtes à être chargées."""

    snapshot_at: datetime
    vehicles: pd.DataFrame
    weather: dict[str, Any] | None
    report: QualityReport


Loader = Callable[[Snapshot], None]


def log_snapshot(snapshot: Snapshot) -> None:
    """Chargement à blanc : journalise le snapshot sans l'enregistrer."""
    logger.info(
        "Snapshot %s prêt : %d véhicules (rien n'est enregistré)",
        snapshot.snapshot_at.isoformat(timespec="seconds"),
        len(snapshot.vehicles),
    )


def run_once(load: Loader = log_snapshot) -> Snapshot:
    """Exécute une collecte complète."""
    raw = extract_snapshot()
    vehicles, report = transform_vehicles(raw.vehicles, raw.snapshot_at)
    logger.info("Qualité des données : %s", report.as_dict())
    if vehicles.empty:
        raise ValueError("Aucun véhicule exploitable dans cette collecte.")

    snapshot = Snapshot(
        snapshot_at=raw.snapshot_at,
        vehicles=vehicles,
        weather=transform_weather(raw.weather, raw.snapshot_at),
        report=report,
    )
    load(snapshot)
    return snapshot


def run_safely(load: Loader = log_snapshot) -> bool:
    """Exécute une collecte et journalise l'échec éventuel sans le propager."""
    try:
        run_once(load)
    except Exception:  # une collecte en échec ne doit pas arrêter le service
        logger.exception("Échec de la collecte.")
        return False
    return True


def run_forever(
    interval: float,
    load: Loader = log_snapshot,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Répète la collecte à intervalle régulier jusqu'à l'arrêt du processus."""
    while True:
        started = time.monotonic()
        run_safely(load)
        sleep(max(0.0, interval - (time.monotonic() - started)))


def read_interval() -> int:
    """Lit COLLECT_INTERVAL_SECONDS et impose un minimum pour respecter l'API."""
    value = os.getenv("COLLECT_INTERVAL_SECONDS", str(DEFAULT_INTERVAL_SECONDS))
    try:
        interval = int(value)
    except ValueError:
        logger.warning("COLLECT_INTERVAL_SECONDS invalide (%r).", value)
        return DEFAULT_INTERVAL_SECONDS
    return max(interval, MIN_INTERVAL_SECONDS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pipeline de mobilité urbaine")
    parser.add_argument("--once", action="store_true", help="une seule collecte")
    parser.add_argument("--dry-run", action="store_true", help="sans bases de données")
    args = parser.parse_args(argv)

    load_dotenv()
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )

    load = log_snapshot if args.dry_run else load_snapshot
    if args.once:
        return 0 if run_safely(load) else 1

    interval = read_interval()
    logger.info("Collecte toutes les %d secondes. Ctrl+C pour arrêter.", interval)
    try:
        run_forever(interval, load)
    except KeyboardInterrupt:
        logger.info("Arrêt demandé.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
