"""Point d'entrée HTTP du service « core-backend ».

Ce module :

* initialise la base et l'amorçage minimal (Responsable R + enseignant E) au
  démarrage, jamais pendant les tests ;
* expose les sondes Kubernetes ``/health/live`` et ``/health/ready`` ; la
  readiness vérifie réellement PostgreSQL et Redis (ou les désactive en mode
  ``TESTING``) ;
* expose des métriques Prometheus ``/metrics`` (compteurs et latence HTTP) ;
* garantit une enveloppe d'erreur unique pour toutes les exceptions métier,
  de validation, HTTP génériques et inattendues.

Les quatre acteurs autorisés sont V / C / E / R. Le catalogue n'est jamais
semé ici : les faits officiels proviennent uniquement de l'ingestion des
documents crawlés via ``/api/v1/internal/structured/upsert``.
"""

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import (
    SmartCampusException,
    create_error_response,
    details_validation,
    http_exception_to_error,
)
from app.db.base import async_engine
from app.db.seed import seed_database

logging.basicConfig(level=settings.LOG_LEVEL)
logger = logging.getLogger("smartcampus.core")

# Métriques Prometheus : libellé « route » basé sur le gabarit FastAPI afin de
# ne pas créer une série par identifiant numérique (cardinalité maîtrisée).
REQUESTS_TOTAL = Counter(
    "smartcampus_core_http_requests_total",
    "Nombre total de requêtes HTTP reçues par le core-backend.",
    ["method", "route", "status"],
)
REQUEST_DURATION = Histogram(
    "smartcampus_core_http_request_duration_seconds",
    "Durée de traitement des requêtes HTTP du core-backend (secondes).",
    ["method", "route"],
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Démarrage et arrêt propres du service."""
    logger.info("Démarrage du core-backend SmartCampus")
    if not settings.TESTING:
        try:
            # Amorçage idempotent : responsable R + enseignant E uniquement.
            seed_database()
        except Exception as exc:  # pragma: no cover - dépend de l'environnement
            logger.warning(
                "Amorçage différé (la base sera vérifiée par /health/ready)",
                extra={"extra_fields": {"raison": str(exc)}},
            )
    else:
        logger.info("Mode test : amorçage ignoré, fixtures SQLite uniquement")
    yield
    logger.info("Arrêt du core-backend SmartCampus")


app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "Backend API REST pour SmartCampus AI — plateforme agentique "
        "d'orientation universitaire IIT & ISB (acteurs V, C, E et R)."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# Middlewares
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _libelle_route(request: Request) -> str:
    """Renvoie le gabarit de route, ou le chemin brut si non résolu."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or request.url.path


@app.middleware("http")
async def instrumenter_requete(request: Request, call_next):
    """Ajoute l'identifiant de requête, la durée et les métriques Prometheus."""
    request_id = request.headers.get("X-Request-Id") or f"req_{uuid.uuid4().hex}"
    request.state.request_id = request_id
    route = _libelle_route(request)
    debut = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        duree = time.perf_counter() - debut
        REQUESTS_TOTAL.labels(request.method, route, "500").inc()
        REQUEST_DURATION.labels(request.method, route).observe(duree)
        raise
    duree = time.perf_counter() - debut
    REQUESTS_TOTAL.labels(request.method, route, str(response.status_code)).inc()
    REQUEST_DURATION.labels(request.method, route).observe(duree)
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Response-Time-Ms"] = str(round(duree * 1000, 2))
    return response


# ---------------------------------------------------------------------------
# Gestionnaires d'erreurs : enveloppe standard (section 5.1 / Table 31)
# ---------------------------------------------------------------------------
@app.exception_handler(SmartCampusException)
async def smartcampus_exception_handler(request: Request, exc: SmartCampusException):
    """Convertit les erreurs métier en enveloppe JSON standard."""
    return create_error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        request_id=getattr(request.state, "request_id", None),
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Convertit les erreurs Pydantic en tableau ``{field, issue, value}``."""
    return create_error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        code="VALIDATION_FAILED",
        message="Données de requête invalides",
        details=details_validation(exc),
        request_id=getattr(request.state, "request_id", None),
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Mappe les 404/405... vers un code métier lisible par les clients."""
    erreur = http_exception_to_error(exc)
    return create_error_response(
        status_code=erreur.status_code,
        code=erreur.code,
        message=erreur.message,
        details=erreur.details,
        request_id=getattr(request.state, "request_id", None),
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def erreur_inattendue_handler(request: Request, exc: Exception):
    """Dernier rempart : jamais de traceback brut renvoyé au client."""
    logger.exception(
        "Erreur interne non gérée",
        extra={"extra_fields": {"request_id": getattr(request.state, "request_id", None)}},
    )
    return create_error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_ERROR",
        message="Erreur interne inattendue",
        request_id=getattr(request.state, "request_id", None),
    )


# ---------------------------------------------------------------------------
# Sondes et observabilité
# ---------------------------------------------------------------------------
async def _verifier_base() -> str:
    """Vérifie PostgreSQL, ou renvoie ``DISABLED`` en mode test/offline.

    La CI et les tests unitaires n'ont pas de base réelle : la sonde doit rester
    verte sans masquer une panne en production (où ``TESTING`` vaut ``false``).
    """
    if settings.TESTING or not settings.EXTERNAL_CALLS_ENABLED:
        return "DISABLED"
    async with async_engine.connect() as connexion:
        await connexion.execute(text("SELECT 1"))
    return "CONNECTED"


async def _verifier_cache() -> tuple[str, bool]:
    """Teste Redis avec un court délai ; désactivé en mode test."""
    if settings.TESTING or not settings.EXTERNAL_CALLS_ENABLED:
        return "DISABLED", True
    try:
        import redis.asyncio as redis

        client = redis.from_url(
            settings.redis_url,
            socket_connect_timeout=settings.READINESS_TIMEOUT_SECONDS,
            socket_timeout=settings.READINESS_TIMEOUT_SECONDS,
        )
        try:
            await asyncio.wait_for(client.ping(), timeout=settings.READINESS_TIMEOUT_SECONDS)
        finally:
            await client.aclose()
        return "CONNECTED", True
    except Exception as exc:  # pragma: no cover - dépend de l'environnement
        logger.warning(
            "Redis indisponible lors de la readiness",
            extra={"extra_fields": {"raison": str(exc)}},
        )
        return "DISCONNECTED", False


@app.get("/health/live", tags=["Observabilité"], summary="Sonde de vivacité")
async def liveness_probe():
    """Indique que le processus HTTP répond (aucune dépendance externe)."""
    return {"status": "UP", "service": "core-backend"}


@app.get("/health/ready", tags=["Observabilité"], summary="Sonde de disponibilité")
async def readiness_probe(request: Request):
    """Vérifie PostgreSQL et Redis ; renvoie 503 si une dépendance est down."""
    etat_base = "CONNECTED"
    pret = True
    try:
        etat_base = await _verifier_base()
    except Exception as exc:  # pragma: no cover - dépend de l'environnement
        etat_base = "DISCONNECTED"
        pret = False
        logger.warning(
            "Base indisponible lors de la readiness",
            extra={"extra_fields": {"raison": str(exc)}},
        )

    etat_cache, cache_ok = await _verifier_cache()
    pret = pret and cache_ok
    if not pret:
        return create_error_response(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="SERVICE_UNAVAILABLE",
            message="Le service n'est pas prêt à traiter les requêtes",
            details={"database": etat_base, "cache": etat_cache},
            request_id=getattr(request.state, "request_id", None),
            headers={"Retry-After": "5"},
        )
    return {"status": "READY", "database": etat_base, "cache": etat_cache}


@app.get("/metrics", tags=["Observabilité"], summary="Métriques Prometheus")
async def prometheus_metrics():
    """Expose les compteurs et histogrammes au format Prometheus."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ---------------------------------------------------------------------------
# API v1
# ---------------------------------------------------------------------------
app.include_router(api_router, prefix=settings.API_V1_STR)
