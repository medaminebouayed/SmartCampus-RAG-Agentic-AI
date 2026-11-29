"""Erreurs standardisées du service de notifications.

Le format de réponse est **identique pour tous les services** (CONTRACTS.md §7) :

    {"error": {"code": "...", "message": "...", "details": {},
               "timestamp": "...Z", "request_id": "req_<uuid>"}}

Les codes métier utilisés ici suivent la convention du core-backend :
* `AUTH_001` / `AUTH_004` : jeton interne absent / invalide ;
* `VALIDATION_FAILED` : corps de requête invalide (Pydantic) ;
* `NOTIF_001` : template ou langue inconnu ;
* `NOTIF_002` : transport SMTP indisponible ;
* `NOTIF_003` : Redis indisponible (idempotence impossible : on échoue "closed") ;
* `NOTIF_500` : erreur interne inattendue.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from fastapi.responses import JSONResponse


class SmartCampusError(Exception):
    """Exception métier convertie automatiquement en enveloppe d'erreur standard."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        details: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details if details is not None else {}


def utc_now_iso() -> str:
    """Horodatage UTC ISO-8601 avec suffixe `Z`, conforme au contrat."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def error_payload(
    code: str,
    message: str,
    details: dict[str, Any] | list[dict[str, Any]] | None,
    request_id: str,
) -> dict[str, Any]:
    """Construit le dictionnaire d'erreur complet (utile aussi dans les tests)."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details if details is not None else {},
            "timestamp": utc_now_iso(),
            "request_id": request_id,
        }
    }


def error_response(
    code: str,
    message: str,
    status_code: int,
    request_id: str,
    details: dict[str, Any] | list[dict[str, Any]] | None = None,
) -> JSONResponse:
    """Construit une `JSONResponse` respectant le §7 du contrat."""
    return JSONResponse(
        status_code=status_code,
        content=error_payload(code, message, details, request_id),
    )


# ----------------------------------------------------------------------
# Fabriques d'erreurs métier : un seul endroit pour les codes et messages.
# ----------------------------------------------------------------------
def template_inconnu(template: str) -> SmartCampusError:
    """Template (ou alias) non présent dans le registre."""
    return SmartCampusError(
        "NOTIF_001",
        f"Template inconnu : {template}",
        status.HTTP_400_BAD_REQUEST,
        {"template": template},
    )


def langue_inconnue(language: str) -> SmartCampusError:
    """Langue non supportée (seules fr / tn / arabizi sont acceptées)."""
    return SmartCampusError(
        "NOTIF_001",
        f"Langue non supportée : {language}",
        status.HTTP_400_BAD_REQUEST,
        {"language": language},
    )


def smtp_indisponible(detail: str = "") -> SmartCampusError:
    """Le SMTP n'a pas pu être contacté après toutes les tentatives."""
    return SmartCampusError(
        "NOTIF_002",
        "Serveur SMTP indisponible",
        status.HTTP_503_SERVICE_UNAVAILABLE,
        {"detail": detail} if detail else {},
    )


def redis_indisponible(detail: str = "") -> SmartCampusError:
    """Redis injoignable : on refuse d'envoyer pour garantir l'idempotence."""
    return SmartCampusError(
        "NOTIF_003",
        "Stockage d'idempotence (Redis) indisponible",
        status.HTTP_503_SERVICE_UNAVAILABLE,
        {"detail": detail} if detail else {},
    )
