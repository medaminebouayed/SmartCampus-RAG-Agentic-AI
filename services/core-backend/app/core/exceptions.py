"""Erreurs métier et format d'erreur standardisé (DOCX section 5.1, Table 30).

Toutes les erreurs 4xx/5xx renvoient ::

    {"error": {"code": "...", "message": "...", "details": [],
               "timestamp": "ISO-8601 UTC", "request_id": "req_<uuid>"}}

Les codes de la Table 30 sont tous implémentés ; des codes complémentaires
(CANDIDATE_004, DOC_003, RGPD_001...) couvrent les cas non nommés par le DOCX
sans jamais employer de cinquième rôle.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


def _timestamp() -> str:
    """Horodatage UTC au format ISO 8601 avec suffixe Z."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SmartCampusException(Exception):
    """Exception de base : code métier + statut HTTP + détails exploitables."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        # La Table 31 exige un tableau de détails pour les erreurs 422 ;
        # pour les autres codes un objet est accepté (Table 26).
        self.details = details if details is not None else []
        self.headers = headers or {}


def create_error_response(
    status_code: int,
    code: str,
    message: str,
    details: Optional[Any] = None,
    request_id: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
) -> JSONResponse:
    """Construit la réponse d'erreur standard, en conservant les en-têtes 429/503."""
    reponse = JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details if details is not None else [],
                "timestamp": _timestamp(),
                "request_id": request_id or "req_inconnu",
            }
        },
        headers=headers or {},
    )
    return reponse


def details_validation(exc: RequestValidationError) -> List[Dict[str, Any]]:
    """Convertit les erreurs Pydantic en tableau ``{field, issue, value}``."""
    resultat: List[Dict[str, Any]] = []
    for erreur in exc.errors():
        champs = [str(elem) for elem in erreur.get("loc", ()) if elem not in ("body", "query", "path")]
        valeur = erreur.get("input")
        try:
            valeur_ser = str(valeur)
        except Exception:  # pragma: no cover - objet non sérialisable
            valeur_ser = "<non sérialisable>"
        resultat.append({
            "field": ".".join(champs) or "corps",
            "issue": erreur.get("msg", "Données invalides"),
            "value": valeur_ser,
        })
    return resultat


# ---------------------------------------------------------------------------
# Authentification (Table 30 + Table 26)
# ---------------------------------------------------------------------------
class UnauthorizedException(SmartCampusException):
    """AUTH_001 — jeton expiré / authentification requise (401)."""

    def __init__(self, message: str = "AUTH_001 : authentification requise"):
        super().__init__(status.HTTP_401_UNAUTHORIZED, "AUTH_001", message)


class TokenExpiredException(SmartCampusException):
    """AUTH_001 — expiration d'un jeton (401)."""

    def __init__(self, message: str = "AUTH_001 : jeton expiré"):
        super().__init__(status.HTTP_401_UNAUTHORIZED, "AUTH_001", message)


class InvalidTokenException(SmartCampusException):
    """AUTH_002 — jeton invalide (401)."""

    def __init__(self, message: str = "AUTH_002 : jeton invalide"):
        super().__init__(status.HTTP_401_UNAUTHORIZED, "AUTH_002", message)


class InvalidCredentialsException(SmartCampusException):
    """AUTH_INVALID_CREDENTIALS — identifiants erronés (401, Table 26)."""

    def __init__(self, message: str = "Email ou mot de passe incorrect"):
        super().__init__(
            status.HTTP_401_UNAUTHORIZED,
            "AUTH_INVALID_CREDENTIALS",
            message,
            {"field": "email"},
        )


class AccessForbiddenException(SmartCampusException):
    """AUTH_003 — rôle insuffisant (403)."""

    def __init__(self, message: str = "AUTH_003 : rôle insuffisant"):
        super().__init__(status.HTTP_403_FORBIDDEN, "AUTH_003", message)


class RefreshTokenInvalidException(SmartCampusException):
    """AUTH_004 — refresh token révoqué ou invalide (401)."""

    def __init__(self, message: str = "AUTH_004 : refresh token invalide"):
        super().__init__(status.HTTP_401_UNAUTHORIZED, "AUTH_004", message)


class OTPInvalidException(SmartCampusException):
    """AUTH_005 — code OTP incorrect ou expiré (400)."""

    def __init__(self, message: str = "Code OTP incorrect ou expiré"):
        super().__init__(status.HTTP_400_BAD_REQUEST, "AUTH_005", message)


# ---------------------------------------------------------------------------
# Candidats, transitions et affectation
# ---------------------------------------------------------------------------
class InvalidStateTransitionException(SmartCampusException):
    """CANDIDATE_001 — transition de statut interdite (409, CONTRAT prioritaire)."""

    def __init__(self, message: str = "Action non autorisée à cette étape du dossier"):
        super().__init__(
            status.HTTP_409_CONFLICT,
            "CANDIDATE_001",
            message,
            {"transition_code": "TRANSITION_001"},
        )


class TransitionGeneriqueException(SmartCampusException):
    """TRANSITION_001 — transition interdite sur une autre entité (409)."""

    def __init__(self, message: str = "Transition interdite"):
        super().__init__(status.HTTP_409_CONFLICT, "TRANSITION_001", message)


class ConsentementManquantException(SmartCampusException):
    """CANDIDATE_002 — consentement RGPD absent (422)."""

    def __init__(self, message: str = "Le consentement RGPD explicite est obligatoire"):
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "CANDIDATE_002",
            message,
            [{"field": "consentement", "issue": "case à cocher obligatoire", "value": False}],
        )


class CandidateNotAssignedException(SmartCampusException):
    """CANDIDATE_003 — candidat non affecté à l'enseignant (403, Table 33)."""

    def __init__(self, message: str = "Ce candidat ne vous est pas affecté"):
        super().__init__(status.HTTP_403_FORBIDDEN, "CANDIDATE_003", message)


class CandidateNotFoundException(SmartCampusException):
    """CANDIDATE_004 — dossier candidat introuvable (404)."""

    def __init__(self, message: str = "Candidat introuvable"):
        super().__init__(status.HTTP_404_NOT_FOUND, "CANDIDATE_004", message)


class CandidateAlreadyExistsException(SmartCampusException):
    """CANDIDATE_005 — un dossier existe déjà pour cet email (409)."""

    def __init__(self, message: str = "Un dossier existe déjà avec cet email"):
        super().__init__(status.HTTP_409_CONFLICT, "CANDIDATE_005", message)


class AutoAssignInProgressException(SmartCampusException):
    """ASSIGN_001 — proposition d'affectation déjà en cours (409)."""

    def __init__(self, message: str = "Veuillez valider l'affectation en cours"):
        super().__init__(status.HTTP_409_CONFLICT, "ASSIGN_001", message)


class TeacherUnavailableException(SmartCampusException):
    """ASSIGN_002 — enseignant indisponible (403)."""

    def __init__(self, message: str = "Enseignant indisponible à cette date"):
        super().__init__(status.HTTP_403_FORBIDDEN, "ASSIGN_002", message)


class SlotUnavailableException(SmartCampusException):
    """APPOINTMENT_001 — créneau déjà réservé (409)."""

    def __init__(self, message: str = "Créneau déjà réservé"):
        super().__init__(status.HTTP_409_CONFLICT, "APPOINTMENT_001", message)


# ---------------------------------------------------------------------------
# Services IA, documents, téléversements et RGPD
# ---------------------------------------------------------------------------
class RAGUnavailableException(SmartCampusException):
    """RAG_001 — service RAG indisponible (503)."""

    def __init__(self, message: str = "Service temporairement indisponible"):
        super().__init__(status.HTTP_503_SERVICE_UNAVAILABLE, "RAG_001", message)


class RAGNoDocumentException(SmartCampusException):
    """RAG_002 — aucun document pertinent (404)."""

    def __init__(self, message: str = "Aucun document trouvé pour cette question"):
        super().__init__(status.HTTP_404_NOT_FOUND, "RAG_002", message)


class LLMOverloadedException(SmartCampusException):
    """LLM_001 — file d'attente LLM saturée (503)."""

    def __init__(self, message: str = "Veuillez réessayer dans 1 min"):
        super().__init__(status.HTTP_503_SERVICE_UNAVAILABLE, "LLM_001", message)


class LLMTimeoutException(SmartCampusException):
    """LLM_002 — génération au-delà de 30 s (504)."""

    def __init__(self, message: str = "Réessayez"):
        super().__init__(status.HTTP_504_GATEWAY_TIMEOUT, "LLM_002", message)


class AudioFormatException(SmartCampusException):
    """WHISPER_001 — format audio non supporté (415)."""

    def __init__(self, message: str = "Formats acceptés : wav, mp3, m4a"):
        super().__init__(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "WHISPER_001", message)


class AudioTooLargeException(SmartCampusException):
    """WHISPER_002 — audio trop volumineux ou trop long (413)."""

    def __init__(self, message: str = "Durée max : 2 min (10 Mo)"):
        super().__init__(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "WHISPER_002", message)


class VirusDetectedException(SmartCampusException):
    """DOC_001 — fichier rejeté par le scan de sécurité (415, Table 30)."""

    def __init__(self, message: str = "Fichier illisible ou infecté, renvoyez-le"):
        super().__init__(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "DOC_001", message)


class DuplicateDocumentException(SmartCampusException):
    """DOC_002 — hash SHA-256 déjà indexé (409)."""

    def __init__(self, message: str = "Aucune modification détectée (hash identique)"):
        super().__init__(status.HTTP_409_CONFLICT, "DOC_002", message)


class DocumentNotFoundException(SmartCampusException):
    """DOC_003 — document introuvable (404)."""

    def __init__(self, message: str = "Document introuvable"):
        super().__init__(status.HTTP_404_NOT_FOUND, "DOC_003", message)


class RGPDUnavailableException(SmartCampusException):
    """RGPD_001 — donnée effacée, restitution interdite (451)."""

    def __init__(self, message: str = "Donnée supprimée pour raison légale (RGPD)"):
        super().__init__(451, "RGPD_001", message)


class PayloadTooLargeException(SmartCampusException):
    """PAYLOAD_TOO_LARGE — dépassement de la taille maximale (413)."""

    def __init__(self, message: str = "Payload trop volumineux"):
        super().__init__(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "PAYLOAD_TOO_LARGE", message)


class RateLimitExceededException(SmartCampusException):
    """RATE_LIMIT_EXCEEDED — 429 avec Retry-After et en-têtes X-RateLimit-*."""

    def __init__(
        self,
        retry_after: int = 60,
        message: str = "Trop de requêtes. Réessayez plus tard.",
        limit: int = 0,
        reset: int = 0,
    ) -> None:
        entetes = {
            "Retry-After": str(retry_after),
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(reset),
        }
        super().__init__(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "RATE_LIMIT_EXCEEDED",
            message,
            [{"retry_after": retry_after}],
            entetes,
        )
        self.retry_after = retry_after
        self.limit = limit
        self.reset = reset


class ValidationFailedException(SmartCampusException):
    """VALIDATION_FAILED — erreurs de validation structurelle (422)."""

    def __init__(self, details: Any, message: str = "Données invalides"):
        super().__init__(status.HTTP_422_UNPROCESSABLE_ENTITY, "VALIDATION_FAILED", message, details)


class ServiceUnavailableException(SmartCampusException):
    """SERVICE_UNAVAILABLE — dépendance technique indisponible (503)."""

    def __init__(self, message: str = "Service indisponible", code: str = "SERVICE_UNAVAILABLE"):
        super().__init__(status.HTTP_503_SERVICE_UNAVAILABLE, code, message)


def http_exception_to_error(exc: StarletteHTTPException) -> SmartCampusException:
    """Mappe les erreurs HTTP génériques (404/405...) vers notre enveloppe."""
    codes = {
        400: ("BAD_REQUEST", "Requête mal formée"),
        401: ("AUTH_001", "Authentification requise"),
        403: ("AUTH_003", "Accès refusé"),
        404: ("NOT_FOUND", "Ressource introuvable"),
        405: ("METHOD_NOT_ALLOWED", "Méthode non autorisée"),
        408: ("REQUEST_TIMEOUT", "Délai de requête dépassé"),
        409: ("CONFLICT", "Conflit de ressource"),
        413: ("PAYLOAD_TOO_LARGE", "Payload trop volumineux"),
        415: ("UNSUPPORTED_MEDIA_TYPE", "Type de contenu non supporté"),
        422: ("VALIDATION_FAILED", "Données invalides"),
        429: ("RATE_LIMIT_EXCEEDED", "Trop de requêtes"),
        451: ("RGPD_001", "Donnée indisponible pour raison légale"),
        500: ("INTERNAL_ERROR", "Erreur interne inattendue"),
        502: ("BAD_GATEWAY", "Service en amont inaccessible"),
        503: ("SERVICE_UNAVAILABLE", "Service indisponible"),
        504: ("GATEWAY_TIMEOUT", "Délai du service en amont dépassé"),
    }
    code, message = codes.get(exc.status_code, ("HTTP_ERROR", str(exc.detail)))
    return SmartCampusException(
        exc.status_code,
        code,
        str(exc.detail) if exc.detail and code == "HTTP_ERROR" else message,
        headers=exc.headers,
    )
