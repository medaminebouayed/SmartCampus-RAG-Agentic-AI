"""Compatibilité : anciens noms de DTO notification/email (voir ``notifications.py``)."""

from app.schemas.notifications import (
    EmailRequest as SendEmailRequest,
    NotificationMarkRequest,
    NotificationResponse,
)


class SendNotificationRequest(NotificationMarkRequest):
    """Historique : modèle de notification ciblée (destinataire + contenu)."""

    destinataire: str
    modele: str = "Confirmation"
    contenu: str


__all__ = [
    "NotificationResponse", "SendNotificationRequest", "SendEmailRequest",
    "NotificationMarkRequest",
]
