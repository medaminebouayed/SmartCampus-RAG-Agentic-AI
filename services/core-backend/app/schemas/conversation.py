"""Compatibilité : anciens noms de DTO conversation (voir ``conversations.py``)."""

from app.schemas.conversations import (
    ConversationCreateRequest as ConversationCreate,
    ConversationResponse,
    ConversationUpdateRequest as AudioPreferenceRequest,
    MessageRequest as MessageCreate,
    MessageResponse,
)

__all__ = [
    "ConversationCreate", "ConversationResponse", "AudioPreferenceRequest",
    "MessageCreate", "MessageResponse",
]
