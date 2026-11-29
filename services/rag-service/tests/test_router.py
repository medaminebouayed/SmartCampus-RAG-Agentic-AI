"""
Tests unitaires du routeur adaptatif et de la décomposition.

Vérifie les cinq routes de l'architecture et la prise en charge de
l'arabizi tunisien (`3aslema`, `b9adeh`, `kifech`) sans appel LLM.
"""

from __future__ import annotations

import pytest

from app.rag.multi_query import QueryPlanner
from app.rag.router import Route, classify_query, normalize_arabizi


@pytest.mark.parametrize(
    "query,expected",
    [
        ("3aslema", Route.DIRECT_LLM),
        ("Bonjour !", Route.DIRECT_LLM),
        ("Merci beaucoup", Route.DIRECT_LLM),
        ("b9adeh les frais de scolarité à l'IIT ?", Route.STRUCTURED_SQL),
        ("Quelle est la durée de la licence en informatique ?", Route.STRUCTURED_SQL),
        ("Quels sont les prérequis de la prépa IIT ?", Route.GRAPH_RAG),
        ("kifech n9der avoir une passerelle ISB ?", Route.GRAPH_RAG),
        (
            "Quelle est la différence entre la prépa IIT et la licence ISB ?",
            Route.COMPLEX_MULTI_HOP,
        ),
        ("Parle-moi de la formation en informatique", Route.HYBRID_VECTOR_RAG),
    ],
)
def test_route_classification(query: str, expected: Route) -> None:
    """Chaque famille de requêtes active la branche RAG correspondante."""
    decision = classify_query(query)
    assert decision.route == expected
    assert 0.0 < decision.confidence <= 0.99
    assert decision.signals


def test_arabizi_normalization() -> None:
    """L'arabizi est traduit vers le français pour les motifs de routage."""
    normalized = normalize_arabizi("3aslema b9adeh kifech 9bel ba3d")
    assert "bonjour" in normalized
    assert "combien" in normalized
    assert "comment" in normalized
    assert "avant" in normalized
    assert "apres" in normalized


def test_decomposition_of_comparative_question() -> None:
    """Une comparaison est découpée en deux sous-questions indépendantes."""
    parts = QueryPlanner().decompose(
        "Différence entre la prépa IIT et la licence ISB ?"
    )
    assert len(parts) == 2
    assert "prépa IIT" in parts[0]
    assert "licence ISB" in parts[1]


def test_decomposition_returns_single_query_when_not_comparative() -> None:
    """Sans marqueur de comparaison, on conserve la requête initiale."""
    assert QueryPlanner().decompose("Quels sont les tarifs IIT ?") == [
        "Quels sont les tarifs IIT ?"
    ]
