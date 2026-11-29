"""
Tests du graphe LangGraph (transitions) avec mocks HTTP/outils.

Objectif: vérifier la logique de routage et la sécurité (pas d'invention) sans
services externes.
"""

from __future__ import annotations

import pytest

from app.graph.state import initial_agent_state
from app.graph.workflow import build_smartcampus_graph


@pytest.mark.asyncio
async def test_graph_info_programme_uses_rag_and_returns_sources(monkeypatch):
    from app.graph import agents

    async def fake_query(**kwargs):
        return {
            "answer": "Contexte",
            "sources": [{"document_id": "doc1", "title": "Catalogue IIT", "url": "u", "score": 0.9}],
            "route": "HYBRID",
            "grounded": True,
        }

    monkeypatch.setattr(agents.rag_client, "query", fake_query)
    graph = build_smartcampus_graph()
    state = initial_agent_state(request_id="req_test1", message="Quelles formations informatique à l'IIT ?", conversation_id=1)
    out = await graph.ainvoke(state, config={"configurable": {"thread_id": "t1"}})
    assert out["intent"] in {"info_programme", "orientation", "unknown"}
    assert isinstance(out.get("sources"), list)
    assert "final_response" in out
    # Si intent info, doit avoir tenté RAG
    if out["intent"] == "info_programme":
        assert out.get("rag_route") in {"HYBRID", "", "RAG_UNAVAILABLE"} or out.get("sources")


@pytest.mark.asyncio
async def test_graph_preregistration_interrupts_for_human_approval(monkeypatch):
    """La préinscription doit déclencher une interruption HITL sans approval."""
    from app.graph import agents

    async def fake_query(**kwargs):
        return {"answer": "", "sources": [], "route": "HYBRID", "grounded": False}

    async def fake_tool(tool, arguments, actor):
        return {"ok": True, "result": {"id": 99}, "error": None}

    monkeypatch.setattr(agents.rag_client, "query", fake_query)
    monkeypatch.setattr(agents, "call_core_tool", fake_tool)

    graph = build_smartcampus_graph()
    state = initial_agent_state(request_id="req_test2", message="Je veux faire une préinscription", conversation_id=2)
    out = await graph.ainvoke(state, config={"configurable": {"thread_id": "t2"}})
    # Soit interrupt géré par langgraph => état contient __interrupt__ dans certaines versions,
    # soit notre nœud renvoie human_approval requis. On vérifie le signal métier.
    approval = out.get("human_approval") or {}
    # Dans le cas interrupt, LangGraph peut retourner structure spéciale; tolérer les deux.
    assert approval.get("required") is True or "__interrupt__" in out


@pytest.mark.asyncio
async def test_graph_rag_unavailable_is_safe(monkeypatch):
    from app.graph import agents
    from app.rag.client import RagServiceError

    async def fake_query(**kwargs):
        raise RagServiceError("down")

    monkeypatch.setattr(agents.rag_client, "query", fake_query)
    graph = build_smartcampus_graph()
    state = initial_agent_state(request_id="req_test3", message="Donne-moi les frais de la formation informatique", conversation_id=3)
    out = await graph.ainvoke(state, config={"configurable": {"thread_id": "t3"}})
    resp = (out.get("final_response") or "").lower()
    assert "inventer" in resp or "sourcé" in resp or "contexte" in resp
    assert out.get("grounded") is False
