"""DTOs des notifications internes et de l'historique des emails."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import typeNotif


class NotificationResponse(BaseModel):
    """DTO notification."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    utilisateur_id: int
    type: typeNotif
    contenu: str
    dateEnvoi: datetime
    estLue: bool
    envoyee: bool


class NotificationMarkRequest(BaseModel):
    """Marquage lu / non lu ``PATCH /notifications/{id}``."""

    model_config = ConfigDict(extra="forbid")

    estLue: bool = True


class EmailRequest(BaseModel):
    """Envoi d'un email transactionnel via notification-service."""

    model_config = ConfigDict(extra="forbid")

    to: str = Field(..., min_length=3, max_length=255)
    template: str = Field(..., min_length=1, max_length=100)
    context: Dict[str, Any] = Field(default_factory=dict)
    language: str = Field("fr", pattern="^[a-z]{2}$")


class EmailResponse(BaseModel):
    """Accusé d'envoi d'email."""

    message_id: str
    status: str = "sent"
    to: str
    template: str
