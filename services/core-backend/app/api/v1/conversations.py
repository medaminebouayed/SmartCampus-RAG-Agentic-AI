import httpx
from typing import List
from fastapi import APIRouter, Depends, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.base import get_db
from app.db.models import Candidat, Conversation, Message
from app.schemas.conversation import (
    ConversationCreate, ConversationResponse, MessageCreate, MessageResponse
)
from app.api.deps import get_current_entity, AuthenticatedEntity
from app.core.exceptions import SmartCampusException, ServiceUnavailableException
from app.core.http_client import post_json
from app.core.config import settings

router = APIRouter(prefix="/conversations", tags=["Conversations (Texte & Audio)"])


def _message_dto(message: Message) -> MessageResponse:
    """Convertit un message ORM en DTO public (sources et métadonnées incluses)."""
    return MessageResponse(
        id=message.id,
        conversation_id=message.conversation_id,
        role=message.role,
        response=message.contenu,
        contenu=message.contenu,
        content=message.contenu,
        language_detected=message.language_detected or "fr",
        sources=message.sources or [],
        metadata=message.metadata_json or {},
        created_at=message.dateEnvoi,
        message_id=message.id,
        audio_url=message.audio_url,
        audio_duration_seconds=message.audio_duration_seconds,
        dateEnvoi=message.dateEnvoi,
    )


@router.post("", response_model=ConversationResponse, summary="Démarrer une nouvelle conversation")
async def create_conversation(
    req: ConversationCreate,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db)
):
    conv = Conversation(
        utilisateur_id=entity.user_id if not entity.is_visitor else None,
        session_id=entity.session_token if entity.is_visitor else None,
        titre=req.titre or "Nouvelle orientation"
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)

    return ConversationResponse(
        conversation_id=conv.id,
        id=conv.id,
        session_id=conv.session_id,
        titre=conv.titre,
        estFavori=conv.estFavori,
        is_anonymous=entity.is_visitor,
        language_detected=conv.language_detected,
        intent_detected=conv.intent_detected,
        messages=[],
        memory_summary=conv.memory_summary or {},
        voice_response_enabled=conv.voice_response_enabled,
        dateDernierModification=conv.dateDernierModification,
        created_at=conv.created_at,
    )

@router.get("", response_model=List[ConversationResponse], summary="Lister les conversations de l'utilisateur")
async def list_conversations(
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Conversation).options(selectinload(Conversation.messages))
    if entity.is_visitor:
        stmt = stmt.where(Conversation.session_id == entity.session_token)
    elif entity.role == "C":
        stmt = stmt.where(Conversation.utilisateur_id == entity.user_id)
    elif entity.role in ["E", "R"]:
        # Responsable ou enseignant affecté
        pass

    res = await db.execute(stmt)
    convs = res.scalars().all()

    result = []
    for c in convs:
        messages = [_message_dto(m) for m in c.messages]
        result.append(ConversationResponse(
            conversation_id=c.id,
            id=c.id,
            session_id=c.session_id,
            titre=c.titre,
            estFavori=c.estFavori,
            is_anonymous=c.utilisateur_id is None,
            language_detected=c.language_detected,
            intent_detected=c.intent_detected,
            messages=messages,
            messages_count=len(messages),
            memory_summary=c.memory_summary or {},
            voice_response_enabled=c.voice_response_enabled,
            dateDernierModification=c.dateDernierModification,
            created_at=c.created_at,
        ))
    return result


def _dto_conversation(c: Conversation) -> ConversationResponse:
    messages = [_message_dto(m) for m in c.messages]
    return ConversationResponse(
        conversation_id=c.id,
        id=c.id,
        session_id=c.session_id,
        titre=c.titre,
        estFavori=c.estFavori,
        is_anonymous=c.utilisateur_id is None,
        language_detected=c.language_detected,
        intent_detected=c.intent_detected,
        messages=messages,
        messages_count=len(messages),
        memory_summary=c.memory_summary or {},
        voice_response_enabled=c.voice_response_enabled,
        dateDernierModification=c.dateDernierModification,
        created_at=c.created_at,
    )


@router.get("/{conv_id}", response_model=ConversationResponse, summary="Détail d'une conversation (propriétaire only)")
async def get_conversation(
    conv_id: int,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db),
):
    """Renvoie une conversation uniquement si l'acteur en est propriétaire."""
    stmt = select(Conversation).options(selectinload(Conversation.messages)).where(Conversation.id == conv_id)
    if entity.is_visitor:
        stmt = stmt.where(Conversation.session_id == entity.session_token)
    elif entity.role == "C":
        stmt = stmt.where(Conversation.utilisateur_id == entity.user_id)
    elif entity.role == "E":
        stmt = stmt.join(Candidat, Candidat.utilisateur_id == Conversation.utilisateur_id).where(
            Candidat.enseignant_affecte_id == entity.user_id
        )
    # R : périmètre global IIT + ISB.
    resultat = await db.execute(stmt)
    conversation = resultat.scalar_one_or_none()
    if not conversation:
        raise SmartCampusException(404, "CONV_001", "Conversation introuvable")
    return _dto_conversation(conversation)


@router.post("/{conv_id}/messages", response_model=MessageResponse, summary="Envoyer un message texte et recevoir une réponse de l'agent")
async def send_message(
    conv_id: int,
    req: MessageCreate,
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Conversation).where(Conversation.id == conv_id)
    if entity.is_visitor:
        stmt = stmt.where(Conversation.session_id == entity.session_token)
    elif entity.role == "C":
        stmt = stmt.where(Conversation.utilisateur_id == entity.user_id)
    elif entity.role == "E":
        stmt = stmt.join(Candidat, Candidat.utilisateur_id == Conversation.utilisateur_id).where(
            Candidat.enseignant_affecte_id == entity.user_id
        )
    res = await db.execute(stmt)
    conv = res.scalar_one_or_none()
    if not conv:
        raise SmartCampusException(404, "CONV_001", "Conversation introuvable")

    # Record User Message
    user_msg = Message(
        conversation_id=conv.id,
        role="user",
        contenu=req.content
    )
    db.add(user_msg)
    await db.flush()

    # Call AI Agent Service (LangGraph + Merged RAG). Aucune réponse inventée :
    # si l'agent est indisponible, on renvoie une erreur métier explicite.
    agent_url = f"{settings.AI_AGENT_SERVICE_URL}/agent/chat"
    data = await post_json(
        agent_url,
        {
            "conversation_id": conv_id,
            "message": req.content,
            "actor": {
                "role": entity.role,
                "user_id": entity.user_id,
                "session_token": entity.session_token,
            },
        },
        # Le RAG hybride (embeddings + cross-encoder + Ollama) peut dépasser
        # 30 s ; laisser une marge suffisante avant de déclarer l'agent HS.
        timeout=180.0,
        code_erreur="LLM_001",
    )
    if data.get("_mock"):
        raise ServiceUnavailableException("Agent IA indisponible", "LLM_001")

    ai_reply_content = str(data.get("response") or "").strip()
    if not ai_reply_content:
        raise ServiceUnavailableException("Réponse IA vide", "LLM_001")
    sources = data.get("sources") or []
    detected_lang = data.get("language_detected") or "fr"

    assistant_msg = Message(
        conversation_id=conv.id,
        role="assistant",
        contenu=ai_reply_content,
        language_detected=detected_lang,
        sources=sources
    )
    db.add(assistant_msg)
    conv.language_detected = detected_lang
    await db.commit()
    await db.refresh(assistant_msg)

    return _message_dto(assistant_msg)

@router.post("/{conv_id}/audio", summary="Envoyer un message vocal (Whisper STT)")
async def send_audio_message(
    conv_id: int,
    file: UploadFile = File(...),
    entity: AuthenticatedEntity = Depends(get_current_entity),
    db: AsyncSession = Depends(get_db)
):
    """
    Audio ≤ 10 Mo transcrit par le vrai service STT (faster-whisper) de
    l'agent, puis traité exactement comme un message texte (LangGraph + RAG).
    Aucune transcription ni réponse n'est simulée ici.
    """
    audio_bytes = await file.read()
    if len(audio_bytes) > 10 * 1024 * 1024:
        raise SmartCampusException(413, "PAYLOAD_TOO_LARGE", "Le fichier audio dépasse la limite autorisée de 10 Mo")

    stt_url = f"{settings.AI_AGENT_SERVICE_URL}/audio/transcribe"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                stt_url,
                files={"file": (file.filename or "audio.wav", audio_bytes, file.content_type or "application/octet-stream")},
                headers={"X-Internal-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
    except httpx.TimeoutException as exc:
        raise ServiceUnavailableException("Transcription audio expirée", "WHISPER_002") from exc
    except Exception as exc:
        raise ServiceUnavailableException("Service de transcription indisponible", "WHISPER_002") from exc

    try:
        payload = resp.json()
    except Exception:
        payload = {}

    if resp.status_code >= 500:
        raise ServiceUnavailableException("Service de transcription indisponible", "WHISPER_002")
    if resp.status_code >= 400:
        raise SmartCampusException(
            resp.status_code,
            payload.get("error", {}).get("code", "WHISPER_001"),
            payload.get("error", {}).get("message", "Audio invalide"),
            payload.get("error", {}).get("details"),
        )

    transcription = str(payload.get("normalized_text") or payload.get("text") or "").strip()
    if not transcription:
        raise SmartCampusException(422, "WHISPER_001", "Transcription vide")

    return await send_message(conv_id, MessageCreate(message=transcription), entity, db)

