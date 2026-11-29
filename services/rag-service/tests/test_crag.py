"""
Tests unitaires de l'évaluateur CRAG et de sa boucle de raffinement.

Aucun LLM n'est utilisé : l'évaluateur repose sur son score lexical
déterministe. Les documents sont de simples objets, ce qui prouve que le
module est indépendant de Qdrant et de sentence-transformers.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Sequence

import pytest

from app.rag.crag import (
    CRAGEvaluator,
    NO_OFFICIAL_INFORMATION,
    is_no_information_answer,
    no_information_answer,
)


def fake_doc(text: str, doc_id: str = "sha12:c0001") -> SimpleNamespace:
    """Construit un document minimal au format attendu par CRAG."""
    return SimpleNamespace(context_text=text, text=text, chunk_id=doc_id, id=doc_id)


def test_relevant_documents_are_accepted() -> None:
    """Un passage qui couvre les tokens de la question est RELEVANT."""
    docs = [
        fake_doc(
            "La licence en informatique dure trois ans à l'IIT. "
            "La prépa IIT est une classe préparatoire."
        )
    ]
    evaluation = CRAGEvaluator().evaluate(
        "Quelle est la durée de la licence en informatique ?", docs
    )
    assert evaluation.label == "RELEVANT"
    assert evaluation.score >= 0.55
    assert evaluation.doc_ids == ["sha12:c0001"]


def test_irrelevant_documents_are_rejected() -> None:
    """Un passage sans recouvrement est IRRELEVANT."""
    docs = [fake_doc("Le stade municipal organise un tournoi de rugby.")]
    evaluation = CRAGEvaluator().evaluate(
        "Quelle est la durée de la licence en informatique ?", docs
    )
    assert evaluation.label == "IRRELEVANT"


def test_no_documents_is_irrelevant() -> None:
    """Sans aucune preuve, la réponse de repli est obligatoire."""
    evaluation = CRAGEvaluator().evaluate("Quels sont les tarifs IIT ?", [])
    assert evaluation.label == "IRRELEVANT"
    assert evaluation.score == 0.0
    answer = no_information_answer(evaluation.reason)
    assert NO_OFFICIAL_INFORMATION in answer
    assert is_no_information_answer(answer)


@pytest.mark.asyncio
async def test_refine_loop_retries_and_recovers() -> None:
    """La boucle reformule après un échec puis accepte de meilleurs documents."""
    calls: list[str] = []
    good_docs = [
        fake_doc("La licence en informatique dure trois ans à l'IIT.")
    ]

    async def retrieve(query: str) -> Sequence[SimpleNamespace]:
        calls.append(query)
        return [] if len(calls) == 1 else good_docs

    outcome = await CRAGEvaluator().refine(
        "Quelle est la durée de la licence en informatique ?", retrieve
    )
    assert len(calls) >= 2
    assert outcome.status == "RELEVANT"
    assert outcome.documents == good_docs
    assert len(outcome.evaluations) >= 2
    assert len(outcome.queries) >= 2


@pytest.mark.asyncio
async def test_refine_loop_stops_on_persistent_irrelevance() -> None:
    """Après épuisement des tentatives, le verdict reste IRRELEVANT."""

    async def retrieve(_: str) -> Sequence[SimpleNamespace]:
        return []

    outcome = await CRAGEvaluator().refine(
        "Quelle est la durée de la licence en informatique ?",
        retrieve,
        max_loops=1,
    )
    assert outcome.status == "IRRELEVANT"
    assert len(outcome.evaluations) == 2  # tentative initiale + 1 raffinement
    assert not outcome.has_evidence
