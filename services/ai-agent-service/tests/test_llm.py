"""Vérifie que la génération passe bien par le LLM local Ollama.

Le client est simulé : aucun réseau n'est utilisé. Deux garanties sont testées :
1. le prompt contient le contexte RAG et le prompt système de langue ;
2. un chiffre officiel absent du contexte fait rejeter la réponse (anti-invention).
"""

from __future__ import annotations

import pytest

from app.graph import agents


@pytest.mark.asyncio
async def test_llm_grounded_answer_uses_rag_context(monkeypatch):
    """Le LLM local reçoit le contexte RAG et produit une réponse sourcée."""
    vus: dict[str, str] = {}

    async def faux_generate(prompt: str, *, system: str | None = None, **kwargs):
        vus["prompt"] = prompt
        vus["system"] = system or ""
        return "L'offre de formation est décrite dans le catalogue officiel."

    monkeypatch.setattr(agents.settings, "LLM_ENABLED", True)
    monkeypatch.setattr(agents.llm_client, "generate", faux_generate)

    etat = {
        "messages": [{"role": "user", "content": "Quelles formations ?"}],
        "detected_language": "fr",
        "rag_context": "Catalogue officiel IIT : Génie Informatique.",
        "candidate_profile": {},
    }
    resultat = await agents._llm_grounded_answer(etat)  # type: ignore[arg-type]

    assert resultat and "catalogue officiel" in resultat.lower()
    assert "Catalogue officiel IIT" in vus["prompt"]
    assert "SmartCampus AI" in vus["system"]


@pytest.mark.asyncio
async def test_llm_grounded_answer_rejects_unsourced_number(monkeypatch):
    """Un montant non sourcé est rejeté, même si le LLM l'a écrit."""

    async def faux_generate(prompt: str, **kwargs):
        return "Les frais sont de 6800 DT par an."

    monkeypatch.setattr(agents.settings, "LLM_ENABLED", True)
    monkeypatch.setattr(agents.llm_client, "generate", faux_generate)

    etat = {
        "messages": [{"role": "user", "content": "Quels sont les frais ?"}],
        "detected_language": "fr",
        "rag_context": "Document officiel : tarif non précisé dans cet extrait.",
        "candidate_profile": {},
    }
    resultat = await agents._llm_grounded_answer(etat)  # type: ignore[arg-type]

    assert resultat is None
