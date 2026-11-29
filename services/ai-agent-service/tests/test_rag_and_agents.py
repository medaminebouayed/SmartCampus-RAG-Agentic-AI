"""
Tests offline pour ai-agent-service.

Ces tests ne dépendent d'aucun service externe (pas de Qdrant, Ollama, core, rag-service).
Les appels HTTP sont mockés.
"""

from __future__ import annotations

import pytest

from app.nlp.dialect_detector import DialectDetector
from app.nlp.prompts import (
    GROUNDED_ANSWER_PROMPT,
    PROFILE_EXTRACTION_PROMPT,
    SYSTEM_PROMPT_ARABIZI,
    SYSTEM_PROMPT_FR,
    SYSTEM_PROMPT_TN,
    get_system_prompt,
)


# ---------------------------------------------------------------------------
# Détection dialectale
# ---------------------------------------------------------------------------

def test_detect_french():
    res = DialectDetector.detect("Bonjour, je veux des informations sur les formations en informatique.")
    assert res.language == "fr"
    assert res.confidence >= 0.5


def test_detect_arabizi():
    res = DialectDetector.detect("3aslema n7eb na9ra informatique, b9adech el tarif?")
    assert res.language == "arabizi"
    assert res.confidence >= 0.6


def test_detect_tunisian_arabic_script():
    res = DialectDetector.detect("نحب نعرف شنية الفورات المتاحة في المعهد")
    assert res.language == "tn"
    assert res.confidence >= 0.7


def test_normalize_arabizi_digits():
    norm = DialectDetector.normalize("3aslema 7abib 9adech 5ouya")
    assert "3" not in norm and "7" not in norm and "9" not in norm and "5" not in norm
    assert "aaslema" in norm or "aslema" in norm


def test_normalize_for_rag_expands_common_words():
    norm = DialectDetector.normalize_for_rag("b9adech n7eb na9ra")
    assert "combien" in norm
    assert "veux" in norm or "je" in norm
    assert "etudier" in norm


# ---------------------------------------------------------------------------
# Prompts safety
# ---------------------------------------------------------------------------

def test_system_prompts_forbid_invention():
    for prompt in [SYSTEM_PROMPT_FR, SYSTEM_PROMPT_TN, SYSTEM_PROMPT_ARABIZI]:
        low = prompt.lower()
        assert "n'invente jamais" in low or "mamnou3" in low or "mamnou3 tekhdem inventi" in low


def test_grounded_prompt_contains_context_and_question():
    rendered = GROUNDED_ANSWER_PROMPT.format(
        system_prompt=get_system_prompt("fr"),
        context="CTX",
        question="Q?",
        profile={},
        language="fr",
    )
    assert "CTX" in rendered
    assert "Q?" in rendered
    assert "CONTEXTE RAG" in rendered


def test_profile_extraction_prompt_is_json_only():
    p = PROFILE_EXTRACTION_PROMPT.format(message="je veux info", current_profile={})
    assert "UNIQUEMENT un JSON valide" in p


# ---------------------------------------------------------------------------
# Nœuds / transitions (mockés)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_language_node_sets_state(monkeypatch):
    from app.graph.agents import detect_language_node

    state = {
        "messages": [{"role": "user", "content": "3aslema chneya les formations?"}],
        "memory": {},
    }
    out = await detect_language_node(state)
    assert out["detected_language"] in {"tn", "arabizi"}
    assert "normalized_message" in out


@pytest.mark.asyncio
async def test_rag_retrieve_node_uses_rag_client(monkeypatch):
    from app.graph import agents

    async def fake_query(**kwargs):
        return {
            "answer": "Réponse sourcée",
            "sources": [{"document_id": "d1", "title": "Doc", "url": "https://x", "score": 0.9}],
            "route": "HYBRID",
            "grounded": True,
        }

    monkeypatch.setattr(agents.rag_client, "query", fake_query)
    state = {
        "messages": [{"role": "user", "content": "Quelles formations IIT?"}],
        "normalized_message": "Quelles formations IIT?",
        "detected_language": "fr",
        "conversation_id": 1,
        "memory": {},
        "errors": [],
    }
    out = await agents.rag_retrieve_node(state)
    assert out["grounded"] is True
    assert out["sources"][0]["document_id"] == "d1"
    assert "Doc" in out["rag_context"] or out["rag_context"]


@pytest.mark.asyncio
async def test_rag_retrieve_node_handles_failure(monkeypatch):
    from app.graph import agents
    from app.rag.client import RagServiceError

    async def fake_query(**kwargs):
        raise RagServiceError("down")

    monkeypatch.setattr(agents.rag_client, "query", fake_query)
    state = {
        "messages": [{"role": "user", "content": "test"}],
        "normalized_message": "test",
        "detected_language": "fr",
        "conversation_id": 1,
        "memory": {},
        "errors": [],
    }
    out = await agents.rag_retrieve_node(state)
    assert out["grounded"] is False
    assert out["rag_route"] == "RAG_UNAVAILABLE"
    assert out["errors"]


@pytest.mark.asyncio
async def test_preregistration_requires_human_approval(monkeypatch):
    from app.graph.agents import preregistration_node

    state = {
        "messages": [{"role": "user", "content": "je veux me préinscrire"}],
        "intent": "preregistration",
        "candidate_profile": {"name": "Test"},
        "human_approval": {"required": False},
        "actor": {"role": "V"},
        "errors": [],
        "tool_calls": [],
    }
    out = await preregistration_node(state)
    assert out["human_approval"]["required"] is True
    assert out["human_approval"]["action"] == "confirm_preregistration"


@pytest.mark.asyncio
async def test_preregistration_calls_core_tool_when_approved(monkeypatch):
    from app.graph import agents

    async def fake_tool(tool, arguments, actor):
        assert tool == "create_preregistration"
        return {"ok": True, "result": {"id": 123, "status": "pending"}, "error": None}

    monkeypatch.setattr(agents, "call_core_tool", fake_tool)
    state = {
        "messages": [{"role": "user", "content": "je veux me préinscrire"}],
        "intent": "preregistration",
        "candidate_profile": {"name": "Test"},
        "human_approval": {"required": True, "approved": True, "action": "confirm_preregistration"},
        "actor": {"role": "V"},
        "conversation_id": 1,
        "errors": [],
        "tool_calls": [],
    }
    out = await agents.preregistration_node(state)
    assert out["preregistration"]["id"] == 123
    assert any(tc["tool"] == "create_preregistration" and tc["ok"] for tc in out["tool_calls"])


@pytest.mark.asyncio
async def test_response_generator_refuses_unverified_facts():
    from app.graph.agents import response_generator_node

    state = {
        "messages": [{"role": "user", "content": "Quels sont les frais?"}],
        "intent": "info_programme",
        "detected_language": "fr",
        "rag_context": "",
        "sources": [],
        "candidate_profile": {},
        "human_approval": {"required": False},
    }
    out = await response_generator_node(state)
    assert "ne peux pas inventer" in out["final_response"].lower() or "sourcé" in out["final_response"].lower()
    assert out["grounded"] is False
