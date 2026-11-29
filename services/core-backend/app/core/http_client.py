"""Client HTTP interne avec jeton de service et gestion d'erreurs standardisée.

Le core-backend proxie les appels vers :

* ``ai-agent-service`` (chat, streaming, voix) ;
* ``rag-service`` (recherche sémantique et indexation) ;
* ``notification-service`` (OTP, emails, relances).

Tout appel inter-service porte ``X-Internal-Token``. Les erreurs réseau sont
converties en codes métier (RAG_001, LLM_001, LLM_002, SERVICE_UNAVAILABLE)
afin que le frontend reçoive toujours l'enveloppe standard.
"""

from typing import Any, AsyncIterator, Dict, Optional

import httpx

from app.core.config import settings
from app.core.exceptions import (
    LLMOverloadedException,
    LLMTimeoutException,
    RAGUnavailableException,
    ServiceUnavailableException,
)
from app.core.logging import journaliser
import logging


def entetes_internes(conversation_id: Optional[int] = None) -> Dict[str, str]:
    """Construit les en-têtes d'un appel inter-services authentifié."""
    entetes = {
        "X-Internal-Token": settings.INTERNAL_SERVICE_TOKEN,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if conversation_id is not None:
        entetes["X-Conversation-Id"] = str(conversation_id)
    return entetes


async def post_json(
    url: str,
    payload: Dict[str, Any],
    timeout: Optional[float] = None,
    code_erreur: str = "SERVICE_UNAVAILABLE",
) -> Dict[str, Any]:
    """Envoie un POST JSON ; lève une exception métier si le service est inaccessible."""
    if not settings.external_calls_enabled:
        return {"_mock": True}
    try:
        async with httpx.AsyncClient(timeout=timeout or settings.HTTP_TIMEOUT_SECONDS) as client:
            reponse = await client.post(url, json=payload, headers=entetes_internes())
            if reponse.status_code >= 500:
                raise ServiceUnavailableException(
                    f"Service en amont en erreur ({reponse.status_code})", code_erreur
                )
            reponse.raise_for_status()
            return reponse.json()
    except ServiceUnavailableException:
        raise
    except httpx.TimeoutException as exc:
        if code_erreur == "LLM_001":
            raise LLMTimeoutException() from exc
        raise RAGUnavailableException() from exc
    except Exception as exc:
        journaliser(logging.WARNING, "Appel inter-service en échec", url=url, raison=str(exc))
        if code_erreur == "RAG_001":
            raise RAGUnavailableException() from exc
        if code_erreur == "LLM_001":
            raise LLMOverloadedException() from exc
        raise ServiceUnavailableException("Service temporairement indisponible", code_erreur) from exc


async def stream_json(
    url: str,
    payload: Dict[str, Any],
    timeout: Optional[float] = None,
) -> AsyncIterator[str]:
    """Iterate les tokens d'une réponse SSE/JSONL en provenance de l'agent IA."""
    if not settings.external_calls_enabled:
        for mot in "Réponse locale de test pour le mode CI".split():
            yield mot + " "
        return
    try:
        async with httpx.AsyncClient(timeout=timeout or settings.HTTP_TIMEOUT_SECONDS) as client:
            async with client.stream("POST", url, json=payload, headers=entetes_internes()) as reponse:
                reponse.raise_for_status()
                async for ligne in reponse.aiter_lines():
                    if not ligne:
                        continue
                    if ligne.startswith("data:"):
                        ligne = ligne[5:].strip()
                    if ligne in ("[DONE]", "done"):
                        break
                    yield ligne + "\n"
    except httpx.TimeoutException as exc:
        raise LLMTimeoutException() from exc
    except Exception as exc:
        journaliser(logging.WARNING, "Streaming IA en échec", url=url, raison=str(exc))
        raise LLMOverloadedException() from exc


async def delete_json(url: str) -> Dict[str, Any]:
    """Supprime une ressource dans un service partenaire (ex. index RAG)."""
    if not settings.external_calls_enabled:
        return {"_mock": True, "deleted_chunks": 0}
    try:
        async with httpx.AsyncClient(timeout=settings.HTTP_TIMEOUT_SECONDS) as client:
            reponse = await client.delete(url, headers=entetes_internes())
            reponse.raise_for_status()
            return reponse.json() if reponse.content else {}
    except Exception as exc:
        journaliser(logging.WARNING, "Suppression distante en échec", url=url, raison=str(exc))
        raise ServiceUnavailableException("Service temporairement indisponible") from exc
