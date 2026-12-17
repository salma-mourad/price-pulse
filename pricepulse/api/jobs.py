"""Traitement asynchrone : une recommandation peut être lancée en tâche de fond.

Utile en mode « live », où interroger plusieurs marketplaces prend plusieurs secondes :
le client reçoit tout de suite un identifiant de tâche, puis consulte le résultat.
Stockage en mémoire (suffisant pour une démonstration ; en production : Redis + Celery).
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional

MAX_JOBS = 500


class JobStore:
    def __init__(self):
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        job_id = uuid.uuid4().hex
        with self._lock:
            if len(self._jobs) >= MAX_JOBS:  # on oublie les plus anciennes tâches
                for old in list(self._jobs)[: MAX_JOBS // 10]:
                    self._jobs.pop(old, None)
            self._jobs[job_id] = {"job_id": job_id, "status": "pending", "created_at": datetime.now(timezone.utc),
                                  "result": None, "error": None}
        return job_id

    def get(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def run(self, job_id: str, func: Callable[[], Any]) -> None:
        self._update(job_id, status="running")
        try:
            result = func()
        except Exception as exc:  # l'erreur est rendue au client via GET /jobs/{id}
            self._update(job_id, status="failed", error=f"{exc.__class__.__name__}: {exc}")
        else:
            self._update(job_id, status="done", result=result)

    def _update(self, job_id: str, **changes) -> None:
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(changes, updated_at=datetime.now(timezone.utc))
