"""API REST (FastAPI) : point d'entrée unique du système.

    uvicorn pricepulse.api.app:app --reload      (ou python run_api.py)
    Documentation interactive : http://127.0.0.1:8000/docs

Endpoints :
    GET  /health              état simple (le service répond)
    GET  /health/report       rapport de santé complet (sources, format, modèle, base)
    GET  /providers           sources actives
    GET  /personas            profils vendeur disponibles
    POST /recommend-price     recommandation synchrone
    POST /jobs                recommandation en tâche de fond -> {job_id}
    GET  /jobs/{job_id}       état / résultat de la tâche
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from pricepulse import __version__, config
from pricepulse.ai.personas import PERSONAS
from pricepulse.api.jobs import JobStore
from pricepulse.domain.exceptions import InsufficientDataError, LLMResponseError, MarketUnreachableError
from pricepulse.domain.models import PriceReport, ProductQuery
from pricepulse.monitoring.health import HealthReportGenerator
from pricepulse.orchestrator.controller import PriceController

logger = logging.getLogger("pricepulse.api")


class AppState:
    controller: Optional[PriceController] = None
    jobs = JobStore()


state = AppState()


def get_controller() -> PriceController:
    if state.controller is None:
        state.controller = PriceController.from_config()
    return state.controller


def warm_up(controller: PriceController) -> None:
    """Construit les index de recherche au démarrage pour que la première requête soit rapide."""
    for provider in controller.providers.values():
        try:
            provider.fetch_listings("warm up", limit=1)
        except MarketUnreachableError as exc:
            logger.warning("source %s indisponible au démarrage : %s", provider.name, exc.reason)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if state.controller is None:
        state.controller = PriceController.from_config()
    warm_up(state.controller)
    yield


app = FastAPI(
    title="PricePulse API",
    version=__version__,
    description="Recommandation de prix de vente à partir des prix observés sur les marketplaces.",
    lifespan=lifespan,
)


@app.exception_handler(InsufficientDataError)
async def insufficient_data_handler(request: Request, exc: InsufficientDataError):
    return JSONResponse(status_code=422, content={"error": "insufficient_data", "detail": str(exc),
                                                  "found": exc.found, "required": exc.required, "stage": exc.stage})


@app.exception_handler(MarketUnreachableError)
async def unreachable_handler(request: Request, exc: MarketUnreachableError):
    return JSONResponse(status_code=503, content={"error": "market_unreachable", "detail": str(exc)})


@app.exception_handler(LLMResponseError)
async def llm_handler(request: Request, exc: LLMResponseError):
    return JSONResponse(status_code=502, content={"error": "llm_error", "detail": str(exc)})


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": __version__}


@app.get("/health/report")
def health_report(include_db: bool = False) -> dict[str, Any]:
    controller = get_controller()
    generator = HealthReportGenerator(list(controller.providers.values()), config.DB_URL if include_db else None,
                                      model_loaded=controller.price_model is not None)
    return generator.generate()


@app.get("/providers")
def providers() -> list[dict[str, Any]]:
    return [{"name": p.name, "mode": p.mode, "simulated": p.simulated} for p in get_controller().providers.values()]


@app.get("/personas")
def personas() -> list[dict[str, Any]]:
    return [{"key": p.key.value, "label": p.label, "target": p.target, "allowed_band": list(p.band)}
            for p in PERSONAS.values()]


@app.post("/recommend-price", response_model=PriceReport)
def recommend_price(query: ProductQuery) -> PriceReport:
    # fonction synchrone : FastAPI l'exécute dans un pool de threads, sans bloquer la boucle async
    return get_controller().recommend(query)


@app.post("/jobs", status_code=202)
def create_job(query: ProductQuery, background_tasks: BackgroundTasks) -> dict[str, str]:
    job_id = state.jobs.create()
    controller = get_controller()
    background_tasks.add_task(state.jobs.run, job_id, lambda: controller.recommend(query).model_dump(mode="json"))
    return {"job_id": job_id, "status_url": f"/jobs/{job_id}"}


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="tâche inconnue")
    return job
