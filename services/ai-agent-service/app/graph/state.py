"""
État partagé du graphe LangGraph SmartCampus.

Ce module définit le contrat de données qui circule entre les nœuds du graphe.
L'état est volontairement explicite : chaque champ a un rôle métier précis pour
la traçabilité, le debug, les interruptions humaines (HITL) et la conformité
aux contrats inter-services.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, Optional, TypedDict


# Langues supportées par le détecteur et les prompts.
DetectedLanguage = Literal["fr", "tn", "arabizi"]

# Intentions métier routées par le superviseur LangGraph.
Intent = Literal[
    "greeting",
    "info_programme",
    "orientation",
    "preregistration",
    "qcm",
    "assignment",
    "appointment",
    "escalate_human",
    "unknown",
]

# Acteurs autorisés (CONTRACTS.md section 0). R = Responsable, pas d'Admin.
ActorRole = Literal["V", "C", "E", "R"]


class ActorContext(TypedDict, total=False):
    """Identité de l'acteur appelant, transmise aux outils core-backend."""

    role: ActorRole
    user_id: Optional[int]
    session_token: Optional[str]


class ChatMessage(TypedDict, total=False):
    """Message conversationnel normalisé."""

    role: Literal["user", "assistant", "system", "tool"]
    content: str
    name: Optional[str]
    metadata: dict[str, Any]


class SourceDocument(TypedDict, total=False):
    """Source RAG normalisée pour la traçabilité/citation côté UI."""

    document_id: str
    title: str
    url: str
    page: Optional[int]
    score: float
    chunk_id: Optional[str]


class HumanApproval(TypedDict, total=False):
    """Payload d'interruption humaine pour décisions officielles."""

    required: bool
    action: str
    reason: str
    payload: dict[str, Any]
    approved: Optional[bool]
    reviewer: Optional[str]
    decision_note: Optional[str]


class AgentState(TypedDict, total=False):
    """
    État global du graphe LangGraph.

    Notes d'implémentation :
    - `messages` utilise un reducer `operator.add` pour accumuler les messages.
    - Les champs métier sont toujours sérialisables JSON (pour logs, SSE, tests).
    - `human_approval` permet l'interruption contrôlée avant actions officielles.
    """

    # Contexte conversationnel
    conversation_id: Optional[int]
    request_id: str
    actor: ActorContext
    messages: Annotated[list[ChatMessage], operator.add]

    # NLP / routage
    detected_language: DetectedLanguage
    language_confidence: float
    normalized_message: str
    intent: Intent
    intent_confidence: float

    # Mémoire profil candidat (extraction progressive)
    candidate_profile: dict[str, Any]
    memory: dict[str, Any]

    # RAG / grounding
    rag_context: str
    sources: list[SourceDocument]
    rag_route: str
    grounded: bool

    # Sorties métier
    recommendations: list[dict[str, Any]]
    qcm_state: dict[str, Any]
    preregistration: dict[str, Any]
    appointment: dict[str, Any]
    escalation: dict[str, Any]

    # Orchestration
    next_step: str
    human_approval: HumanApproval
    errors: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    final_response: str


def initial_agent_state(
    *,
    request_id: str,
    message: str,
    conversation_id: Optional[int] = None,
    actor: Optional[ActorContext] = None,
    memory: Optional[dict[str, Any]] = None,
) -> AgentState:
    """
    Construit un état initial propre pour une requête /agent/chat.

    L'état initial ne contient aucune donnée inventée ; il prépare seulement
    les champs nécessaires au passage dans le graphe.
    """
    return {
        "conversation_id": conversation_id,
        "request_id": request_id,
        "actor": actor or {"role": "V", "user_id": None, "session_token": None},
        "messages": [{"role": "user", "content": message}],
        "detected_language": "fr",
        "language_confidence": 0.0,
        "normalized_message": message,
        "intent": "unknown",
        "intent_confidence": 0.0,
        "candidate_profile": {},
        "memory": memory or {},
        "rag_context": "",
        "sources": [],
        "rag_route": "",
        "grounded": False,
        "recommendations": [],
        "qcm_state": {},
        "preregistration": {},
        "appointment": {},
        "escalation": {},
        "next_step": "detect_language",
        "human_approval": {"required": False},
        "errors": [],
        "tool_calls": [],
        "final_response": "",
    }
