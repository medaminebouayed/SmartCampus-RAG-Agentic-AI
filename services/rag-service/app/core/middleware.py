"""
Middleware HTTP : identifiant de requête, métriques et journalisation.

Responsabilités :

1. accepter l'en-tête `X-Request-ID` fourni par la passerelle ou en générer
   un (`req_<uuid>`) ;
2. le rendre disponible via `app.core.context` pour le format d'erreur §7 ;
3. le renvoyer dans la réponse (traçabilité bout en bout) ;
4. mesurer la latence et alimenter le registre Prometheus §8 ;
5. journaliser chaque requête terminée avec son statut.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from .context import reset_request_id, set_request_id
from .metrics import metrics

logger = logging.getLogger(__name__)


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attache un request-id et collecte les métriques de chaque requête."""

    async def dispatch(self, request: Request, call_next: object) -> Response:
        # L'identifiant peut être propagé par ai-agent-service ou core-backend.
        request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4()}"
        request.state.request_id = request_id
        token = set_request_id(request_id)
        started = time.perf_counter()
        response: Response | None = None
        try:
            response = await call_next(request)  # type: ignore[operator]
        finally:
            # Même en cas d'exception non gérée, on restaure le contexte et on
            # comptabilise la latence (le statut sera alors 500).
            duration = time.perf_counter() - started
            status = response.status_code if response is not None else 500
            path = request.url.path
            metrics.observe_request(request.method, path, status, duration)
            logger.info(
                "requête terminée",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": path,
                    "status": status,
                    "latency_ms": round(duration * 1000, 2),
                },
            )
            reset_request_id(token)
        # Ce point n'est atteint que si `call_next` a correctement répondu.
        assert response is not None
        response.headers["X-Request-ID"] = request_id
        return response
