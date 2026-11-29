"""Application FastAPI du microservice de notifications SmartCampus.

Routes publiées (CONTRACTS.md §6) :
* `POST /internal/email` — envoi d'un e-mail transactionnel ;
* `POST /internal/reminders/run` — relances des candidats inactifs ;
* `GET /health/live` — liveness, sans aucune dépendance externe ;
* `GET /health/ready` — readiness : configuration SMTP + sonde SMTP réelle +
  ping Redis (503 si indisponible) ;
* `GET /metrics` — compteurs Prometheus (requêtes, erreurs, latence, e-mails).

Toutes les routes `/internal/*` sont protégées par `X-Internal-Token` et
destinées au réseau `backend_internal_net`. Le format d'erreur est celui du
§7 pour **tous** les cas (validation, authentification, erreurs métier, 500).

Rôles : V (Visiteur), C (Candidat), E (Enseignant), R (Responsable).
Il n'existe aucun rôle « Admin » : le Responsable est l'admin unifié IIT/ISB.
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from redis.asyncio import Redis
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import metrics
from app.core.config import get_settings, settings
from app.core.errors import (
    SmartCampusError,
    error_response,
    redis_indisponible,
    smtp_indisponible,
)
from app.core.metrics import HTTP_ERRORS, HTTP_LATENCY, HTTP_REQUESTS
from app.core.security import (
    new_request_id,
    request_id_from,
    require_internal_token,
    token_valide,
)
from app.service import (
    AiosmtplibTransport,
    IdempotencyStore,
    NotificationService,
    RedisIdempotencyStore,
    ReminderRunner,
    SMTPTransport,
)

logging.basicConfig(
    level=settings.LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("smartcampus.notification.api")

# Le request_id est propagé au service (et donc à ses logs) sans avoir à le
# passer à chaque fonction : le middleware positionne cette variable de contexte.
REQUEST_ID: ContextVar[str] = ContextVar("notification_request_id", default="req_unknown")


# ----------------------------------------------------------------------
# Initialisation des dépendances (transport SMTP, Redis, service, relances)
# ----------------------------------------------------------------------
def initialiser_services(app: FastAPI) -> None:
    """Crée les objets applicatifs une seule fois, ou après un reload de test."""
    if getattr(app.state, "services_initialises", False):
        return
    config = get_settings()
    redis_client = Redis.from_url(config.redis_url, decode_responses=True)
    transport = AiosmtplibTransport(config)
    store = RedisIdempotencyStore(redis_client, config.IDEMPOTENCY_TTL_SECONDS)
    service = NotificationService(config, transport, store)

    app.state.redis = redis_client
    app.state.smtp_transport = transport
    app.state.store = store
    app.state.notification_service = service
    app.state.reminder_runner = ReminderRunner(config, service)
    app.state.services_initialises = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Démarrage : initialise les clients ; arrêt : libère les ressources."""
    logger.info("Démarrage du service de notifications SmartCampus")
    initialiser_services(app)
    yield
    # Fermeture best-effort : un échec ne doit pas empêcher l'autre nettoyage.
    try:
        await app.state.smtp_transport.close()
    finally:
        await app.state.redis.aclose()
    logger.info("Arrêt du service de notifications SmartCampus")


app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "Microservice SMTP / OTP / relances de SmartCampus AI. "
        "Langues : français, tunisien (Derja), arabizi."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


# ----------------------------------------------------------------------
# Fournisseurs de dépendances : simples lectures de `app.state`, ce qui
# permet aux tests de les surcharger avec un faux SMTP / un faux Redis.
# ----------------------------------------------------------------------
def get_transport(request: Request) -> SMTPTransport:
    """Retourne le transport SMTP courant (réel ou surchargé en test)."""
    initialiser_services(request.app)
    return request.app.state.smtp_transport


def get_store(request: Request) -> IdempotencyStore:
    """Retourne le stockage d'idempotence courant."""
    initialiser_services(request.app)
    return request.app.state.store


def get_service(request: Request) -> NotificationService:
    """Retourne le service métier d'envoi d'e-mails."""
    initialiser_services(request.app)
    return request.app.state.notification_service


def get_reminder_runner(request: Request) -> ReminderRunner:
    """Retourne l'orchestrateur de la job de relances."""
    initialiser_services(request.app)
    return request.app.state.reminder_runner


def _request_id(request: Request) -> str:
    """Lit le request_id posé par le middleware (secours : nouvel UUID)."""
    return getattr(request.state, "request_id", None) or new_request_id()


# ----------------------------------------------------------------------
# Middleware unique : request_id, contrôle du jeton interne, métriques.
# ----------------------------------------------------------------------
@app.middleware("http")
async def observabilite_et_securite(request: Request, call_next) -> Response:
    """Besoin d'un seul middleware pour garantir l'ordre des traitements.

    1. request_id (repris ou généré) placé dans `request.state` et le ContextVar ;
    2. vérification du jeton sur `/internal/*` **avant** le routage ;
    3. appel de l'endpoint ;
    4. en-têtes de corrélation, compteurs et histogramme de latence.
    """
    chemin = request.url.path
    rid = request_id_from(request.headers)
    request.state.request_id = rid
    jeton_ctx = REQUEST_ID.set(rid)
    debut = time.perf_counter()
    code_metier: str | None = None

    try:
        if chemin.startswith("/internal/") and request.method != "OPTIONS":
            fourni = request.headers.get("X-Internal-Token")
            attendu = settings.internal_token_value
            if not fourni:
                code_metier = "AUTH_001"
            elif not token_valide(attendu, fourni):
                code_metier = "AUTH_004"
            if code_metier:
                reponse = error_response(
                    code_metier,
                    "En-tête X-Internal-Token requis" if code_metier == "AUTH_001"
                    else "Jeton interne invalide",
                    status.HTTP_401_UNAUTHORIZED if code_metier == "AUTH_001"
                    else status.HTTP_403_FORBIDDEN,
                    rid,
                )
            else:
                reponse = await call_next(request)
        else:
            reponse = await call_next(request)
    except SmartCampusError as exc:
        code_metier = exc.code
        HTTP_ERRORS.labels(exc.code, chemin).inc()
        reponse = error_response(exc.code, exc.message, exc.status_code, rid, exc.details)
    except Exception as exc:  # filet de sécurité : toujours une enveloppe §7
        code_metier = "NOTIF_500"
        HTTP_ERRORS.labels(code_metier, chemin).inc()
        logger.exception("Erreur non gérée request_id=%s : %s", rid, type(exc).__name__)
        reponse = error_response(
            code_metier, "Erreur interne du service", 500, rid
        )

    duree = time.perf_counter() - debut
    reponse.headers["X-Request-Id"] = rid
    reponse.headers["X-Response-Time-Ms"] = str(round(duree * 1000, 2))
    HTTP_REQUESTS.labels(request.method, chemin, str(reponse.status_code)).inc()
    HTTP_LATENCY.labels(request.method, chemin).observe(duree)
    REQUEST_ID.reset(jeton_ctx)
    return reponse


# ----------------------------------------------------------------------
# Gestionnaires d'erreurs : format identique pour tous les services (§7).
# ----------------------------------------------------------------------
@app.exception_handler(SmartCampusError)
async def smartcampus_error_handler(request: Request, exc: SmartCampusError) -> JSONResponse:
    """Convertit une erreur métier en enveloppe standard."""
    rid = _request_id(request)
    HTTP_ERRORS.labels(exc.code, request.url.path).inc()
    return error_response(exc.code, exc.message, exc.status_code, rid, exc.details)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Convertit les erreurs Pydantic en `VALIDATION_FAILED` (422)."""
    rid = _request_id(request)
    details: list[dict[str, Any]] = []
    for erreur in exc.errors():
        details.append(
            {
                "field": ".".join(str(part) for part in erreur.get("loc", ()) if part != "body"),
                "issue": erreur.get("msg", "Données invalides"),
            }
        )
    HTTP_ERRORS.labels("VALIDATION_FAILED", request.url.path).inc()
    return error_response(
        "VALIDATION_FAILED",
        "Données de requête invalides",
        422,  # code brut : évite les alias deprecated entre versions FastAPI
        rid,
        details,
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Standardise aussi les 404/405 et autres erreurs HTTP de Starlette."""
    rid = _request_id(request)
    code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
    HTTP_ERRORS.labels(code, request.url.path).inc()
    return error_response(code, str(exc.detail), exc.status_code, rid)


@app.exception_handler(Exception)
async def exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Dernier filet : aucune trace ni donnée sensible n'est renvoyée au client."""
    rid = _request_id(request)
    HTTP_ERRORS.labels("NOTIF_500", request.url.path).inc()
    logger.exception("Exception inattendue request_id=%s", rid)
    return error_response(
        "NOTIF_500", "Erreur interne du service", 500, rid
    )


# ----------------------------------------------------------------------
# Schémas de requêtes (contrat §6).
# ----------------------------------------------------------------------
class EmailRequest(BaseModel):
    """Corps de `POST /internal/email`."""

    to: EmailStr
    template: str = Field(..., min_length=1, max_length=64)
    context: dict[str, Any] = Field(default_factory=dict)
    language: str = Field(default="fr", max_length=32)
    # Clé explicite facultative : permet de dé-dupliquer un événement métier
    # (ex. : une relance journalière) indépendamment de son contenu.
    idempotency_key: str | None = Field(default=None, max_length=160)


class RemindersResponse(BaseModel):
    """Réponse de `POST /internal/reminders/run`.

    `sent` et `escalated` sont imposés par le contrat ; les autres champs
    donnent de l'observabilité sans casser les clients existants.
    """

    sent: int
    escalated: int
    candidates: int = 0
    duplicates: int = 0
    errors: int = 0


# ----------------------------------------------------------------------
# Routes internes (jeton obligatoire, voir middleware + dépendance).
# ----------------------------------------------------------------------
internal_router = APIRouter(dependencies=[Depends(require_internal_token)])
# Le routeur est volontairement créé sans prefix afin que les URLs du contrat
# restent exactement /internal/email et /internal/reminders/run.


@internal_router.post("/internal/email", tags=["Internal"], summary="Envoyer un e-mail transactionnel")
async def envoyer_email(
    payload: EmailRequest,
    request: Request,
    service: NotificationService = Depends(get_service),  # noqa: B008 (FastAPI)
) -> dict[str, Any]:
    """Envoie un e-mail OTP / confirmation / relance / RDV / etc.

    Les doublons (même clé d'idempotence) sont détectés dans Redis et ne
    déclenchent pas de second envoi SMTP.
    """
    resultat = await service.send_email(
        to=str(payload.to),
        template=payload.template,
        context=payload.context,
        language=payload.language,
        request_id=_request_id(request),
        idempotency_key=payload.idempotency_key,
    )
    return resultat.as_dict()


@internal_router.post(
    "/internal/reminders/run",
    tags=["Internal"],
    summary="Relancer les candidats inactifs (agentic relance)",
    response_model=RemindersResponse,
)
async def lancer_relances(
    request: Request,
    runner: ReminderRunner = Depends(get_reminder_runner),  # noqa: B008 (FastAPI)
) -> RemindersResponse:
    """Déclenche la job de relances auprès du core-backend.

    Une route `.../reminders/candidates` absente (404) est considérée comme
    une liste vide : le service reste disponible même si le core-backend n'a
    pas encore déployé cette API.
    """
    resultat = await runner.run(_request_id(request))
    return RemindersResponse(**resultat)


# Defense en profondeur : la dépendance est également attachée au routeur,
# au cas où une nouvelle route interne serait ajoutée sans le middleware.
app.include_router(internal_router)


# ----------------------------------------------------------------------
# Healthchecks obligatoires (CONTRACTS.md §8).
# ----------------------------------------------------------------------
@app.get("/health/live", tags=["Health"], summary="Liveness probe")
async def liveness() -> dict[str, str]:
    """Toujours UP : ne dépend d'aucun service externe."""
    return {"status": "UP", "service": settings.SERVICE_NAME}


@app.get("/health/ready", tags=["Health"], summary="Readiness probe")
async def readiness(
    transport: SMTPTransport = Depends(get_transport),  # noqa: B008 (FastAPI)
    store: IdempotencyStore = Depends(get_store),  # noqa: B008 (FastAPI)
) -> dict[str, str]:
    """Vérifie réellement SMTP (config + connexion) et Redis (PING).

    Renvoie 503 avec l'enveloppe standard si l'une des dépendances manque.
    """
    try:
        if settings.SMTP_PROBE_ON_READY:
            await transport.probe()
        else:
            transport.check_configuration()
    except SmartCampusError:
        raise
    except Exception as exc:
        raise smtp_indisponible(f"Sonde SMTP : {type(exc).__name__}") from exc

    try:
        await store.ping()
    except SmartCampusError:
        raise
    except Exception as exc:
        raise redis_indisponible(f"Ping Redis : {type(exc).__name__}") from exc

    return {
        "status": "READY",
        "service": settings.SERVICE_NAME,
        "smtp": "CONNECTED",
        "redis": "CONNECTED",
    }


@app.get("/metrics", tags=["Health"], summary="Compteurs Prometheus")
async def prometheus_metrics() -> Response:
    """Expose les compteurs définis dans `app.core.metrics`."""
    return metrics.render_metrics()
