"""
Client HTTP vers le service RAG (rag-service).

Ce client est la seule porte d'entrée RAG pour l'ai-agent-service.
Il implémente :
- timeout explicite,
- retries bornés sur erreurs réseau/5xx,
- circuit breaker simple en mémoire,
- typage léger des réponses.

Aucune donnée officielle n'est inventée ici : le client délègue au rag-service,
qui est la source de vérité pour la recherche documentaire.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger("smartcampus.rag_client")


class RagServiceError(RuntimeError):
    """Erreur normalisée lors d'un appel au rag-service."""


@dataclass
class CircuitBreakerState:
    """État du circuit breaker en mémoire (process local)."""

    failure_count: int = 0
    opened_at: float = 0.0

    def is_open(self) -> bool:
        if self.failure_count < settings.CIRCUIT_BREAKER_FAILURE_THRESHOLD:
            return False
        return (time.monotonic() - self.opened_at) < settings.CIRCUIT_BREAKER_RECOVERY_SECONDS

    def record_success(self) -> None:
        self.failure_count = 0
        self.opened_at = 0.0

    def record_failure(self) -> None:
        self.failure_count += 1
        if self.failure_count >= settings.CIRCUIT_BREAKER_FAILURE_THRESHOLD:
            self.opened_at = time.monotonic()


class RagClient:
    """Client asynchrone vers rag-service avec résilience basique."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        retries: Optional[int] = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or settings.RAG_SERVICE_URL).rstrip("/")
        self.timeout = httpx.Timeout(
            timeout_seconds or settings.HTTP_TIMEOUT_SECONDS,
            connect=settings.HTTP_CONNECT_TIMEOUT_SECONDS,
        )
        self.retries = settings.HTTP_RETRIES if retries is None else max(0, retries)
        self._breaker = CircuitBreakerState()
        self._transport = transport

    async def query(
        self,
        *,
        query: str,
        language: str = "fr",
        top_k: int = 6,
        explain: bool = False,
        conversation_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Appelle POST /rag/query (CONTRACTS.md section 4).

        Retourne la réponse JSON du rag-service. En cas d'indisponibilité,
        lève RagServiceError ; l'appelant doit gérer la dégradation gracieuse.
        """
        payload = {
            "query": query,
            "language": language,
            "top_k": top_k,
            "explain": explain,
            "conversation_id": conversation_id,
        }
        return await self._post_json("/rag/query", payload)

    async def search_proxy(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Proxy rétrocompatible vers /rag/search du rag-service."""
        # Le rag-service peut exposer /rag/search ou /rag/query selon version.
        # On tente /rag/search puis fallback /rag/query pour compatibilité.
        try:
            return await self._post_json("/rag/search", payload)
        except RagServiceError as exc:
            if "404" in str(exc):
                q = str(payload.get("query") or payload.get("q") or "")
                return await self.query(
                    query=q,
                    language=str(payload.get("language") or "fr"),
                    top_k=int(payload.get("top_k") or 6),
                    explain=bool(payload.get("explain") or False),
                    conversation_id=payload.get("conversation_id"),
                )
            raise

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self._breaker.is_open():
            raise RagServiceError("RAG_CIRCUIT_OPEN")

        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as client:
                    resp = await client.post(url, json=payload)
                if resp.status_code >= 500:
                    raise RagServiceError(f"RAG_HTTP_{resp.status_code}")
                if resp.status_code >= 400:
                    # Erreur client: pas de retry aveugle, on remonte.
                    detail = self._safe_json(resp)
                    raise RagServiceError(f"RAG_HTTP_{resp.status_code}: {detail}")
                data = resp.json()
                if not isinstance(data, dict):
                    raise RagServiceError("RAG_INVALID_RESPONSE")
                self._breaker.record_success()
                return data
            except (httpx.TimeoutException, httpx.NetworkError, RagServiceError) as exc:
                last_exc = exc
                # Retry uniquement réseau/5xx/circuit non-ouvert.
                retriable = isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)) or str(exc).startswith("RAG_HTTP_5")
                self._breaker.record_failure()
                if attempt >= self.retries or not retriable:
                    break
                await asyncio.sleep(0.2 * (2**attempt))
        logger.warning("RAG call failed: %s", last_exc)
        raise RagServiceError(str(last_exc) if last_exc else "RAG_UNKNOWN_ERROR")

    @staticmethod
    def _safe_json(resp: httpx.Response) -> Any:
        try:
            return resp.json()
        except Exception:
            return resp.text[:500]
