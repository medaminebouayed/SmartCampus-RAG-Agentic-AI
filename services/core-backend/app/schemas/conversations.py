"""DTOs des conversations, messages texte/audio, mémoire et streaming SSE."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreateRequest(BaseModel):
    """Création d'une conversation pour V ou C."""

    model_config = ConfigDict(extra="forbid")

    titre: Optional[str] = Field(None, max_length=255)
    session_token: Optional[str] = None
    language: str = Field("fr", pattern="^[a-z]{2}$")


class ConversationUpdateRequest(BaseModel):
    """Renommage, favori, préférence de réponse vocale et mémoire."""

    model_config = ConfigDict(extra="forbid")

    titre: Optional[str] = Field(None, max_length=255)
    estFavori: Optional[bool] = None
    voice_response_enabled: Optional[bool] = Field(
        None, description="Active la synthèse vocale des réponses (max 2 min)"
    )
    memory_summary: Optional[Dict[str, Any]] = None


class MessageResponse(BaseModel):
    """Réponse assistant incluant sources et métadonnées de génération.

    Le champ ``response`` est celui consommé par le frontend et documenté dans
    les contrats HTTP ; ``content`` / ``contenu`` sont conservés pour les
    anciennes tables de données.
    """

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    conversation_id: int
    role: str
    response: str
    language_detected: str = "fr"
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    # Compatibilité : identifiant, libellés historiques et média.
    message_id: Optional[int] = None
    contenu: Optional[str] = None
    content: Optional[str] = None
    audio_url: Optional[str] = None
    audio_duration_seconds: Optional[float] = None
    dateEnvoi: Optional[datetime] = None


class ConversationResponse(BaseModel):
    """Conversation renvoyée au frontend (Table 22).

    ``conversation_id`` est le nom de terrain utilisé par le client et les
    contrats HTTP ; ``id`` / ``titre`` restent exposés pour les anciens DTO.
    """

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    conversation_id: int
    session_id: Optional[str] = None
    is_anonymous: bool
    language_detected: str = "fr"
    intent_detected: Optional[str] = None
    messages: List[MessageResponse] = Field(default_factory=list)
    memory_summary: Dict[str, Any] = Field(default_factory=dict)
    dateDernierModification: datetime
    # Compatibilité avec les anciens consommateurs (DTO historiques).
    id: Optional[int] = None
    titre: Optional[str] = None
    estFavori: bool = False
    voice_response_enabled: bool = False
    created_at: Optional[datetime] = None
    messages_count: int = 0


class MessageRequest(BaseModel):
    """Envoi d'un message texte avec contexte optionnel.

    Le DOCX utilise indifféremment ``message`` (exemple HTTP Table 22) et
    ``content`` (DTO Table 18) : les deux noms sont acceptés.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    content: str = Field(
        ..., min_length=1, max_length=5000, alias="message",
        description="Texte du message (alias 'message' conforme à l'exemple HTTP)",
    )
    session_token: Optional[str] = None
    language: Optional[str] = Field(None, pattern="^[a-z]{2}$")
    stream: bool = Field(False, description="Réponse en Server-Sent Events")


class AudioUploadMeta(BaseModel):
    """Métadonnées déclarées lors d'un envoi vocal (vérifiées côté serveur)."""

    model_config = ConfigDict(extra="forbid")

    duration_seconds: Optional[float] = Field(None, ge=0, le=120)
    content_type: Optional[str] = Field(None, max_length=100)
    language: Optional[str] = Field(None, pattern="^[a-z]{2}$")


class MemoryResponse(BaseModel):
    """Mémoire conversationnelle structurée ``GET /conversations/{id}/memory``."""

    conversation_id: int
    summary: Dict[str, Any] = Field(default_factory=dict)
    updated_at: Optional[datetime] = None


class StreamChunk(BaseModel):
    """Format d'un chunk SSE ``data: {...}`` envoyé au frontend."""

    token: str
    finished: bool = False
    message_id: Optional[int] = None
