"""
Graphe LangGraph SmartCampus (superviseur réel avec cycles et HITL).

Ce graphe orchestre les nœuds métier de l'ai-agent-service. Il ne remplace pas
le core-backend : toute action officielle passe par les tools core-backend.
Toute connaissance factuelle passe par le rag-service.

Flux principal :
detect_language -> profile_extractor -> intent_router -> [branche métier]
-> response_generator -> self_check -> END (ou boucle contrôlée).

HITL (Human-in-the-loop) :
- pour préinscription, validation recommandation, issue RDV, on déclenche une
  interruption LangGraph `interrupt(...)` si aucune approbation humaine n'est
  fournie. La reprise se fait avec `Command(resume=...)`.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from app.graph.agents import (
    appointment_node,
    assignment_node,
    detect_language_node,
    direct_dialogue_node,
    escalate_human_node,
    intent_router_node,
    orientation_node,
    preregistration_node,
    profile_extractor_node,
    profile_persistence_node,
    qcm_node,
    rag_retrieve_node,
    response_generator_node,
    self_check_node,
)
from app.graph.state import AgentState

logger = logging.getLogger("smartcampus.workflow")


# Nœuds métier accessibles après routage.
ROUTE_NODES = {
    "direct_dialogue": "direct_dialogue",
    "rag_retrieve": "rag_retrieve",
    "orientation": "orientation",
    # Les noms de nœuds ne doivent pas collide avec les clés de AgentState
    # (`preregistration`, `appointment`) : LangGraph les réserve depuis 0.2.76.
    "preregistration": "preregistration_node",
    "qcm": "qcm",
    "assignment": "assignment",
    "appointment": "appointment_node",
    "escalate_human": "escalate_human",
}


def _route_after_intent(state: AgentState) -> str:
    """
    Détermine la branche métier après classification d'intention.

    La valeur renvoyée est la **clé de routage** (intention), pas le nom du nœud :
    `add_conditional_edges` se charge de traduire cette clé via `ROUTE_NODES`.
    Les noms de nœuds évitent volontairement les clés réservées de AgentState.
    """
    next_step = state.get("next_step") or "direct_dialogue"
    if next_step == "await_human_approval":
        return "await_human_approval"
    return next_step if next_step in ROUTE_NODES else "direct_dialogue"


async def await_human_approval_node(state: AgentState) -> dict[str, Any]:
    """
    Nœud HITL générique.

    Utilise `interrupt` pour suspendre le graphe quand une validation humaine est
    requise. La valeur de reprise (`resume`) doit contenir au minimum
    `{"approved": bool, "reviewer": "...", "note": "..."}`.
    """
    approval = state.get("human_approval") or {}
    if not approval.get("required"):
        return {"next_step": "response_generator"}

    # Déclenche une interruption réelle LangGraph (suspend l'exécution).
    decision = interrupt(
        {
            "type": "human_approval_required",
            "action": approval.get("action"),
            "reason": approval.get("reason"),
            "payload": approval.get("payload", {}),
            "conversation_id": state.get("conversation_id"),
        }
    )

    # Reprise: normaliser la décision.
    approved = None
    reviewer = None
    note = None
    if isinstance(decision, dict):
        approved = decision.get("approved")
        reviewer = decision.get("reviewer")
        note = decision.get("note") or decision.get("decision_note")
    elif isinstance(decision, bool):
        approved = decision

    merged = {
        **approval,
        "approved": bool(approved) if approved is not None else False,
        "reviewer": reviewer,
        "decision_note": note,
    }
    # Après décision, on renvoie vers le routeur pour rejouer la branche métier.
    return {"human_approval": merged, "next_step": "intent_router"}


def _route_after_approval(state: AgentState) -> str:
    """Après HITL, repartir vers le routeur ou générer une réponse."""
    if (state.get("human_approval") or {}).get("approved") is True:
        return "intent_router"
    return "response_generator"


def _route_after_self_check(state: AgentState) -> Literal["end", "response_generator", "rag_retrieve"]:
    """
    Cycle contrôlé de self-check.

    - si réponse vide ou non grounded pour info/orientation avec RAG dispo mais
      contexte vide et pas d'erreur RAG: retenter RAG une fois.
    - sinon END.
    """
    state.setdefault("memory", {})
    loops = int((state.get("memory") or {}).get("self_check_loops", 0))
    response = (state.get("final_response") or "").strip()
    intent = state.get("intent")
    rag_context = state.get("rag_context") or ""
    errors = state.get("errors") or []
    has_rag_error = any(e.get("code") == "RAG_UNAVAILABLE" for e in errors)

    if loops >= 1:
        return "end"
    if intent in {"info_programme", "orientation"} and not response:
        state["memory"]["self_check_loops"] = loops + 1
        return "response_generator"
    if intent in {"info_programme", "orientation"} and not rag_context and not has_rag_error:
        state["memory"]["self_check_loops"] = loops + 1
        return "rag_retrieve"
    return "end"


def build_smartcampus_graph(checkpointer: Any | None = None):
    """
    Construit et compile le graphe LangGraph.

    `checkpointer` est requis pour supporter les interruptions HITL en production.
    En tests, un MemorySaver peut être injecté.
    """
    workflow = StateGraph(AgentState)

    # Nœuds principaux
    workflow.add_node("detect_language", detect_language_node)
    workflow.add_node("profile_extractor", profile_extractor_node)
    workflow.add_node("profile_persistence", profile_persistence_node)
    workflow.add_node("intent_router", intent_router_node)
    workflow.add_node("await_human_approval", await_human_approval_node)

    # Nœuds métier
    workflow.add_node("direct_dialogue", direct_dialogue_node)
    workflow.add_node("rag_retrieve", rag_retrieve_node)
    workflow.add_node("orientation", orientation_node)
    workflow.add_node("preregistration_node", preregistration_node)
    workflow.add_node("qcm", qcm_node)
    workflow.add_node("assignment", assignment_node)
    workflow.add_node("appointment_node", appointment_node)
    workflow.add_node("escalate_human", escalate_human_node)

    # Sortie
    workflow.add_node("response_generator", response_generator_node)
    workflow.add_node("self_check", self_check_node)

    # Entrée
    workflow.set_entry_point("detect_language")
    workflow.add_edge("detect_language", "profile_extractor")
    workflow.add_edge("profile_extractor", "profile_persistence")
    workflow.add_edge("profile_persistence", "intent_router")

    # Routage conditionnel après intention
    workflow.add_conditional_edges(
        "intent_router",
        _route_after_intent,
        {
            "await_human_approval": "await_human_approval",
            "direct_dialogue": "direct_dialogue",
            "rag_retrieve": "rag_retrieve",
            "orientation": "orientation",
            "preregistration": "preregistration_node",
            "qcm": "qcm",
            "assignment": "assignment",
            "appointment": "appointment_node",
            "escalate_human": "escalate_human",
        },
    )

    # HITL : reprise vers routeur ou réponse
    workflow.add_conditional_edges(
        "await_human_approval",
        _route_after_approval,
        {"intent_router": "intent_router", "response_generator": "response_generator"},
    )

    # Branches métier -> sortie/générateur
    workflow.add_edge("direct_dialogue", "self_check")
    workflow.add_edge("escalate_human", "self_check")
    workflow.add_edge("rag_retrieve", "response_generator")
    workflow.add_edge("preregistration_node", "response_generator")
    workflow.add_edge("qcm", "response_generator")
    workflow.add_edge("assignment", "response_generator")
    workflow.add_edge("appointment_node", "response_generator")

    # Orientation: si pas de contexte RAG, aller chercher RAG puis réponse; sinon réponse.
    workflow.add_conditional_edges(
        "orientation",
        lambda st: "rag_retrieve" if not (st.get("rag_context") or "") else "response_generator",
        {"rag_retrieve": "rag_retrieve", "response_generator": "response_generator"},
    )

    workflow.add_edge("response_generator", "self_check")
    workflow.add_conditional_edges(
        "self_check",
        _route_after_self_check,
        {"end": END, "response_generator": "response_generator", "rag_retrieve": "rag_retrieve"},
    )

    return workflow.compile(checkpointer=checkpointer or MemorySaver())


# Graphe global compilé avec checkpointer mémoire (support HITL interrupt/resume).
smartcampus_app = build_smartcampus_graph(checkpointer=MemorySaver())


async def invoke_agent(initial_state: AgentState, *, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Helper d'invocation avec config par défaut (thread_id pour checkpointer)."""
    cfg = config or {"configurable": {"thread_id": str(initial_state.get("conversation_id") or initial_state.get("request_id") or "default")}}
    return await smartcampus_app.ainvoke(initial_state, config=cfg)


async def resume_agent(command_payload: Any, *, config: dict[str, Any]) -> dict[str, Any]:
    """Reprend un graphe interrompu (HITL) avec Command(resume=...)."""
    return await smartcampus_app.ainvoke(Command(resume=command_payload), config=config)
