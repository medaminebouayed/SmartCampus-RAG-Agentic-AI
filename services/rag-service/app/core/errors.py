"""
Erreurs applicatives et format d'erreur standardisé (CONTRACTS.md §7).

Toutes les erreurs du service — validation de chunks, indisponibilité Qdrant,
échec d'authentification interne, échec Ollama — passent par `RagError` afin
de produire exactement :

    {
      "error": {
        "code": "RAG_001",
        "message": "...",
        "details": {},
        "timestamp": "2026-11-28T10:00:00Z",
        "request_id": "req_<uuid>"
      }
    }

Le handler global est installé dans `app/main.py`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from .context import get_request_id


class RagErrorCode(str, Enum):
    """Codes d'erreur stables, partagés avec la passerelle et l'agent."""

    INTERNAL_ERROR = "RAG_001"
    VALIDATION_ERROR = "RAG_002"
    NOT_FOUND = "RAG_003"
    UNAVAILABLE = "RAG_004"
    UNAUTHORIZED = "RAG_005"
    EMBEDDING_ERROR = "RAG_006"
    VECTOR_STORE_ERROR = "RAG_007"
    GRAPH_ERROR = "RAG_008"
    GENERATION_ERROR = "RAG_009"


class RagError(Exception):
    """Exception métier transportant code, détails et statut HTTP."""

    def __init__(
        self,
        message: str,
        *,
        code: RagErrorCode | str = RagErrorCode.INTERNAL_ERROR,
        details: dict[str, Any] | None = None,
        status_code: int = 500,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code.value if isinstance(code, RagErrorCode) else code
        self.details = details or {}
        self.status_code = status_code

    def to_payload(self) -> dict[str, Any]:
        """Construit le corps d'erreur conforme au contrat inter-services."""
        return error_payload(
            code=self.code,
            message=self.message,
            details=self.details,
        )


def utc_now_iso() -> str:
    """Horodatage UTC ISO-8601 avec suffixe `Z` (format du contrat)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def error_payload(
    *,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Retourne l'enveloppe d'erreur standard des microservices SmartCampus."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "timestamp": utc_now_iso(),
            "request_id": request_id or get_request_id(),
        }
    }
