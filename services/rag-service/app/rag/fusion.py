"""
Fusion des classements — Reciprocal Rank Fusion et hybridation pondérée.

Deux mécanismes complémentaires sont combinés (Phases 2 et 3) :

1. **RRF** : fusion sans score, robuste aux échelles différentes. Pour chaque
   classement, un document reçoit `1 / (k + rang)` avec `k = 60` (valeur
   imposée par `RAG_ARCHITECTURE.md`). Un document présent dans plusieurs
   classements est mécaniquement favorisé.
2. **Hybridation alpha** : `alpha · dense_norm + (1-alpha) · bm25_norm`,
   après normalisation max-min par liste de scores (les scores BM25 n'ayant
   pas de borne supérieure).

`combine_scores()` mélange les deux signaux (RRF normalisé et hybride) pour
produire le score final utilisé avant le reranking.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..core.config import get_settings


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]], k: int | None = None
) -> dict[str, float]:
    """
    Calcule le RRF de plusieurs classements d'identifiants de documents.

    Les doublons internes à un même classement ne comptent qu'une fois (le
    meilleur rang est conservé). Les identifiants sont les `chunk_id` Qdrant,
    stables entre les branches dense, sparse et multi-requêtes.
    """
    if k is None:
        k = get_settings().rrf_k
    if k < 0:
        raise ValueError("k doit être positif")
    scores: dict[str, float] = {}
    for ranking in rankings:
        # On déduplique d'abord, puis on numérote les rangs : un doublon ne
        # doit pas décaler artificiellement le rang des documents suivants.
        unique: list[str] = []
        seen: set[str] = set()
        for doc_id in ranking:
            if doc_id not in seen:
                seen.add(doc_id)
                unique.append(doc_id)
        for index, doc_id in enumerate(unique, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + index)
    return dict(sorted(scores.items(), key=lambda item: (-item[1], item[0])))


def normalize_scores(scores: Mapping[str, float]) -> dict[str, float]:
    """
    Ramène des scores à ]0, 1] par division par le maximum positif.

    Un score négatif ou nul est ramené à 0.0 ; une collection vide ou toute
    nulle retourne un dictionnaire vide/à zéro sans division par zéro.
    """
    if not scores:
        return {}
    positive_max = max((float(value) for value in scores.values()), default=0.0)
    if positive_max <= 0.0:
        return {doc_id: 0.0 for doc_id in scores}
    return {
        doc_id: max(0.0, float(value)) / positive_max for doc_id, value in scores.items()
    }


def weighted_hybrid(
    dense_scores: Mapping[str, float],
    sparse_scores: Mapping[str, float],
    alpha: float | None = None,
) -> dict[str, float]:
    """
    Combine les scores dense et BM25 normalisés : `alpha·dense + (1-alpha)·sparse`.

    Un document présent dans une seule branche conserve le poids de cette
    branche ; l'union des identifiants est donc retournée.
    """
    if alpha is None:
        alpha = get_settings().hybrid_alpha
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha doit être compris entre 0 et 1")
    dense = normalize_scores(dense_scores)
    sparse = normalize_scores(sparse_scores)
    result: dict[str, float] = {}
    for doc_id in set(dense) | set(sparse):
        result[doc_id] = alpha * dense.get(doc_id, 0.0) + (1.0 - alpha) * sparse.get(
            doc_id, 0.0
        )
    return dict(sorted(result.items(), key=lambda item: (-item[1], item[0])))


def combine_scores(
    rrf_scores: Mapping[str, float],
    hybrid_scores: Mapping[str, float],
    hybrid_weight: float = 0.5,
) -> dict[str, float]:
    """
    Mélange RRF et hybridation après normalisation respective.

    `hybrid_weight=0` donne un RRF pur, `1` un score purement dense/BM25.
    """
    if not 0.0 <= hybrid_weight <= 1.0:
        raise ValueError("hybrid_weight doit être compris entre 0 et 1")
    rrf = normalize_scores(rrf_scores)
    hybrid = normalize_scores(hybrid_scores)
    result: dict[str, float] = {}
    for doc_id in set(rrf) | set(hybrid):
        result[doc_id] = (
            (1.0 - hybrid_weight) * rrf.get(doc_id, 0.0)
            + hybrid_weight * hybrid.get(doc_id, 0.0)
        )
    return dict(sorted(result.items(), key=lambda item: (-item[1], item[0])))


def fuse_retrieval_results(
    rankings: Sequence[Sequence[str]],
    dense_scores: Mapping[str, float],
    sparse_scores: Mapping[str, float],
    *,
    alpha: float | None = None,
    k: int | None = None,
    hybrid_weight: float = 0.5,
) -> dict[str, float]:
    """Raccourci orchestrateur : RRF + hybridation → score final par chunk."""
    rrf = reciprocal_rank_fusion(rankings, k)
    hybrid = weighted_hybrid(dense_scores, sparse_scores, alpha)
    return combine_scores(rrf, hybrid, hybrid_weight)


def rank_documents(
    docs_by_id: Mapping[str, Any],
    scores: Mapping[str, float],
    limit: int | None = None,
) -> list[Any]:
    """
    Applique un dictionnaire de scores à des objets (`RetrievedDoc`) et trie.

    Les documents absents de `scores` sont ignorés, ce qui garantit que
    seuls les chunks effectivement retrouvés dans une branche sont restitués.
    """
    ranked = [docs_by_id[doc_id] for doc_id in scores if doc_id in docs_by_id]
    ranked.sort(key=lambda doc: (-float(scores.get(doc.id, 0.0)), str(doc.id)))
    return ranked[:limit] if limit is not None else ranked
