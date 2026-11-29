"""
Tests unitaires de la fusion de classements (RRF et hybridation alpha).

Ces tests sont purement mathématiques : aucune dépendance externe n'est
nécessaire. Ils verrouillent les formules décrites dans RAG_ARCHITECTURE.md :

    RRF(d) = Σ 1 / (60 + rang_q(d))
    Hybride(d) = alpha · dense_norm(d) + (1-alpha) · bm25_norm(d)
"""

from __future__ import annotations

import pytest

from app.rag.fusion import (
    combine_scores,
    fuse_retrieval_results,
    normalize_scores,
    reciprocal_rank_fusion,
    weighted_hybrid,
)


def test_rrf_adds_scores_and_uses_k60() -> None:
    """Un document présent dans deux classements cumule les deux contributions."""
    scores = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a", "d"]], k=60)
    assert set(scores) == {"a", "b", "c", "d"}
    assert scores["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["c"] == pytest.approx(1 / 63)
    assert scores["d"] == pytest.approx(1 / 63)
    # Égalité → ordre alphabétique déterministe.
    assert list(scores)[:2] == ["a", "b"]


def test_rrf_ignores_duplicates_within_a_single_ranking() -> None:
    """Un doublon dans un même classement ne compte qu'une fois."""
    scores = reciprocal_rank_fusion([["a", "a", "b"]], k=60)
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["b"] == pytest.approx(1 / 62)


def test_rrf_uses_default_k_from_config() -> None:
    """Sans paramètre explicite, k est lu dans la configuration (60)."""
    scores = reciprocal_rank_fusion([["a"]])
    assert scores["a"] == pytest.approx(1 / 61)


def test_normalize_scores_avoids_division_by_zero() -> None:
    """Une liste vide ou des scores nuls ne provoquent aucune exception."""
    assert normalize_scores({}) == {}
    assert normalize_scores({"a": 0.0, "b": -1.0}) == {"a": 0.0, "b": 0.0}
    assert normalize_scores({"a": 2.0, "b": 1.0})["a"] == 1.0
    assert normalize_scores({"a": 2.0, "b": 1.0})["b"] == 0.5


def test_weighted_hybrid_extremes() -> None:
    """alpha=1 ne garde que le dense, alpha=0 ne garde que le sparse."""
    dense = {"a": 10.0, "b": 5.0}
    sparse = {"a": 1.0, "c": 4.0}
    assert weighted_hybrid(dense, sparse, alpha=1.0)["b"] == pytest.approx(0.5)
    assert weighted_hybrid(dense, sparse, alpha=1.0)["c"] == 0.0
    assert weighted_hybrid(dense, sparse, alpha=0.0)["c"] == pytest.approx(1.0)
    mixed = weighted_hybrid(dense, sparse, alpha=0.5)
    # a est maximum dans dense mais seulement 0.25 dans sparse (1/4).
    assert mixed["a"] == pytest.approx(0.625)
    assert mixed["b"] == pytest.approx(0.25)
    assert mixed["c"] == pytest.approx(0.5)


def test_combine_scores_hybrid_weight_bounds() -> None:
    """hybrid_weight=0 donne un RRF pur, 1 un score purement hybride."""
    rrf = {"a": 0.02, "b": 0.01}
    hybrid = {"a": 0.4, "b": 0.8}
    assert combine_scores(rrf, hybrid, 0.0)["a"] == pytest.approx(1.0)
    assert combine_scores(rrf, hybrid, 1.0)["b"] == pytest.approx(1.0)


def test_fuse_retrieval_results_keeps_every_branch() -> None:
    """Le score final couvre l'union des identifiants de toutes les branches."""
    fused = fuse_retrieval_results(
        [["a", "b"], ["b", "c"]],
        {"a": 0.9, "b": 0.4},
        {"b": 0.2, "c": 0.7},
        alpha=0.6,
        k=60,
    )
    assert set(fused) == {"a", "b", "c"}
    assert list(fused) == sorted(fused, key=lambda key: (-fused[key], key))
