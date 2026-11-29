"""
Reranking par cross-encodeur (Phase 2).

Après la fusion hybride, les 10 à 50 meilleurs candidats sont réévalués par
`BAAI/bge-reranker-v2-m3` avec une attention croisée requête ↔ passage. Le
score brut (logit) est converti en probabilité par sigmoïde pour être
comparable aux scores dense/BM25.

Mode dégradé : si `RERANKER_ENABLED=false` (ou si le modèle ne peut pas être
chargé et que `STRICT_RERANKER=false`), un reranker passe-plat conserve
l'ordre d'entrée. Le pipeline reste donc fonctionnel et l'explication
`branches` indique clairement le mode utilisé.
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import replace
from typing import Any, Sequence

from ..core.config import get_settings
from ..core.errors import RagError, RagErrorCode
from .vector_store import RetrievedDoc

logger = logging.getLogger(__name__)


def _sigmoid(value: float) -> float:
    """Sigmoïde numériquement stable pour convertir un logit en [0, 1]."""
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1.0 + exp)


class BaseReranker:
    """Interface commune (facile à remplacer par un faux dans les tests)."""

    name = "base"

    def rerank(
        self, query: str, docs: Sequence[RetrievedDoc], top_k: int | None = None
    ) -> list[RetrievedDoc]:
        """Réordonne `docs` par pertinence décroissante."""
        raise NotImplementedError


class DisabledReranker(BaseReranker):
    """Mode dégradé : tri par score existant, sans modèle neuronal."""

    name = "disabled"

    def rerank(
        self, query: str, docs: Sequence[RetrievedDoc], top_k: int | None = None
    ) -> list[RetrievedDoc]:
        ordered = sorted(docs, key=lambda doc: (-doc.score, doc.id))
        return ordered[:top_k] if top_k is not None else ordered


class CrossEncoderReranker(BaseReranker):
    """Reranker neuronal paresseux (modèle chargé au premier appel)."""

    name = "cross-encoder"

    def __init__(self, model_name: str | None = None, device: str | None = None) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.reranker_model_name
        self.device = device or settings.reranker_device
        self._model: Any | None = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        """Charge le CrossEncoder une seule fois."""
        if self._model is None:
            with self._lock:
                if self._model is None:
                    logger.info(
                        "Chargement paresseux du reranker %s (device=%s)",
                        self.model_name,
                        self.device,
                    )
                    try:
                        from sentence_transformers import CrossEncoder

                        self._model = CrossEncoder(self.model_name, device=self.device)
                    except Exception as exc:  # pragma: no cover - téléchargement
                        logger.exception("Impossible de charger le reranker")
                        raise RagError(
                            f"Chargement du reranker impossible : {exc}",
                            code=RagErrorCode.EMBEDDING_ERROR,
                            details={"model": self.model_name},
                            status_code=503,
                        ) from exc
        return self._model

    def rerank(
        self, query: str, docs: Sequence[RetrievedDoc], top_k: int | None = None
    ) -> list[RetrievedDoc]:
        """Réévalue les candidats et retourne les meilleurs."""
        if not docs:
            return []
        try:
            model = self._load()
            raw_scores = model.predict(
                [(query, doc.context_text) for doc in docs],
                batch_size=16,
                show_progress_bar=False,
            )
        except Exception as exc:  # pragma: no cover - erreur d'inférence
            settings = get_settings()
            if settings.strict_reranker:
                raise RagError(
                    f"Inférence du reranker impossible : {exc}",
                    code=RagErrorCode.EMBEDDING_ERROR,
                    status_code=503,
                ) from exc
            logger.error("Reranker indisponible, repli sur l'ordre de fusion : %s", exc)
            return DisabledReranker().rerank(query, docs, top_k)

        reranked: list[RetrievedDoc] = []
        for doc, raw in zip(docs, raw_scores):
            probability = _sigmoid(float(raw))
            reranked.append(replace(doc, score=probability))
        reranked.sort(key=lambda item: (-item.score, item.id))
        return reranked[:top_k] if top_k is not None else reranked


# Singleton du processus.
_reranker: BaseReranker | None = None
_reranker_lock = threading.Lock()


def get_reranker() -> BaseReranker:
    """Retourne le reranker configuré (ou le mode dégradé désactivé)."""
    global _reranker
    if _reranker is None:
        with _reranker_lock:
            if _reranker is None:
                settings = get_settings()
                _reranker = (
                    CrossEncoderReranker()
                    if settings.reranker_enabled
                    else DisabledReranker()
                )
    return _reranker


def set_reranker(reranker: BaseReranker | Any | None) -> None:
    """Injecte un reranker (tests) ou réinitialise le singleton."""
    global _reranker
    _reranker = reranker
