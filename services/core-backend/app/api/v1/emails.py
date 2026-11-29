"""Proxy des emails transactionnels vers notification-service (SMTP réel)."""

from typing import Any, Dict
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import require_roles
from app.core.config import settings
from app.core.exceptions import ServiceUnavailableException
from app.core.http_client import post_json


class SendEmailCompatRequest(BaseModel):
    """Accepte `to` (contrat interne) et `destinataire` (client frontend).

    Les deux alias désignent le même champ ; tout champ supplémentaire est
    refusé. Aucune valeur par défaut n'est inventée pour le destinataire.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    to: str = Field(..., alias="destinataire", min_length=3, max_length=255)
    template: str = Field(..., min_length=1, max_length=100)
    context: Dict[str, Any] = Field(default_factory=dict)
    language: str = Field("fr", pattern="^[a-z]{2}$")

    @model_validator(mode="before")
    @classmethod
    def normaliser_destinataire(cls, valeurs: Any) -> Any:
        if not isinstance(valeurs, dict):
            return valeurs
        if "destinataire" not in valeurs:
            return valeurs
        if "to" in valeurs and valeurs["to"] != valeurs["destinataire"]:
            raise ValueError("Les champs 'to' et 'destinataire' désignent des destinataires différents")
        normalisees = {cle: valeur for cle, valeur in valeurs.items() if cle != "destinataire"}
        normalisees["to"] = valeurs["destinataire"]
        return normalisees


router = APIRouter(prefix="/emails", tags=["Emails"])


@router.post("/send", summary="Envoyer un email transactionnel via notification-service (Responsable)")
async def send_email(
    req: SendEmailCompatRequest,
    entity=Depends(require_roles("R")),
):
    """Aucun succès simulé : le SMTP est appelé, sinon 503 explicite."""
    resultat = await post_json(
        f"{settings.NOTIFICATION_SERVICE_URL}/internal/email",
        {
            "to": req.to,
            "template": req.template,
            "context": req.context,
            "language": req.language,
            "idempotency_key": f"core-email-{uuid4().hex}",
        },
        timeout=20.0,
        code_erreur="SERVICE_UNAVAILABLE",
    )
    if resultat.get("_mock") or resultat.get("status") in {"failed", "error"}:
        raise ServiceUnavailableException("Service d'email indisponible", "SERVICE_UNAVAILABLE")
    return resultat
