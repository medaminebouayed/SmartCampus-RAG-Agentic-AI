"""
Recherche sparse BM25 Okapi (Phase 2).

Implémentation propre (aucune dépendance à `rank_bm25`) pour garder le
comportement déterministe et testable hors ligne :

    idf(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
    score(q,d) = Σ idf(t) · tf(t,d)·(k1+1) / (tf + k1·(1-b+b·|d|/avgdl))

Le corpus est reconstruit depuis les **payloads Qdrant** via `scroll_all()` :
il n'existe donc qu'une seule source de vérité (les chunks officiellement
indexés). Il est mis en cache avec un TTL (5 minutes par défaut) pour éviter
un parcours complet à chaque requête ; l'indexation invalide le cache.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Sequence

logger = logging.getLogger(__name__)

# Mots vides français : les conserver dégraderait le score des requêtes longues.
_STOPWORDS: frozenset[str] = frozenset(
    """a au aux avec ce ces cette de des du en et etre est etais etait ete etes
    ce cet ces il elle ils elles je nous vous tu on que qui quoi dont ou ou bien
    pour par plus moins ne pas ni non ou mais si sur sous dans vers chez entre
    me te se son sa ses leur leurs mon ma mes ton ta tes un une les le la l
    quel quelle quels quelles comme comment quand pourquoi combien c'est ca
    est-ce d'un d'une n'est pas il y a y en ai aieur""" .split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_K1 = 1.5
_B = 0.75


def tokenize(text: str) -> list[str]:
    """
    Tokenise en ignorant la casse et les accents.

    L'arabizi tunisien (`kifech`, `b9adeh`, `3aslema`) conserve ses chiffres :
    ils sont discriminatifs et doivent rester dans l'index BM25.
    """
    normalized = unicodedata.normalize("NFKD", str(text).lower())
    folded = "".join(char for char in normalized if not unicodedata.combining(char))
    return [token for token in _TOKEN_RE.findall(folded) if token not in _STOPWORDS and len(token) > 1]


@dataclass(slots=True)
class BM25CorpusEntry:
    """Un chunk du corpus : identifiant Qdrant + texte indexable."""

    id: str
    text: str
    payload: dict[str, Any] | None = None


@dataclass(slots=True)
class ScoredDoc:
    """Résultat d'une recherche BM25 (score non normalisé)."""

    id: str
    text: str
    score: float
    payload: dict[str, Any] | None = None


class BM25Index:
    """Index Okapi en mémoire, reconstruit à partir de Qdrant."""

    def __init__(self, k1: float = _K1, b: float = _B) -> None:
        self.k1 = k1
        self.b = b
        self._docs: list[list[str]] = []
        self._entries: list[BM25CorpusEntry] = []
        self._doc_lengths: list[int] = []
        self._avgdl = 0.0
        self._df: dict[str, int] = {}
        self._idf: dict[str, float] = {}
        self._built_at: float = 0.0

    @property
    def size(self) -> int:
        """Nombre de chunks indexés."""
        return len(self._entries)

    @property
    def built_at(self) -> float:
        """Horodatage `time.monotonic()` de la dernière construction."""
        return self._built_at

    def fit(self, entries: Sequence[BM25CorpusEntry]) -> "BM25Index":
        """Construit (ou reconstruit) l'index à partir des entrées fournies."""
        self._entries = list(entries)
        self._docs = [tokenize(entry.text) for entry in self._entries]
        self._doc_lengths = [len(tokens) for tokens in self._docs]
        self._avgdl = (
            sum(self._doc_lengths) / len(self._doc_lengths) if self._doc_lengths else 0.0
        )
        self._df = {}
        for tokens in self._docs:
            for token in set(tokens):
                self._df[token] = self._df.get(token, 0) + 1
        total = len(self._docs)
        self._idf = {
            token: math.log(1.0 + (total - freq + 0.5) / (freq + 0.5))
            for token, freq in self._df.items()
        }
        self._built_at = time.monotonic()
        return self

    def search(self, query: str, top_k: int = 10) -> list[ScoredDoc]:
        """Retourne les `top_k` chunks les plus pertinents pour la requête."""
        query_tokens = tokenize(query)
        if not query_tokens or not self._docs:
            return []
        results: list[ScoredDoc] = []
        for entry, tokens in zip(self._entries, self._docs):
            length = len(tokens)
            if not length:
                continue
            tf: dict[str, int] = {}
            for token in tokens:
                tf[token] = tf.get(token, 0) + 1
            score = 0.0
            for token in query_tokens:
                frequency = tf.get(token, 0)
                if not frequency:
                    continue
                denominator = frequency + self.k1 * (
                    1.0 - self.b + self.b * length / max(self._avgdl, 1.0)
                )
                score += self._idf.get(token, 0.0) * frequency * (self.k1 + 1.0) / denominator
            if score > 0.0:
                results.append(ScoredDoc(entry.id, entry.text, score, entry.payload))
        results.sort(key=lambda item: (-item.score, item.id))
        return results[:top_k]


class BM25Cache:
    """
    Cache TTL de l'index BM25, alimenté par `QdrantStore.scroll_all()`.

    Un verrou évite que 20 requêtes simultanées reconstruisent le corpus en
    parallèle après l'expiration du TTL.
    """

    def __init__(self, store: Any, ttl_seconds: int = 300) -> None:
        self.store = store
        self.ttl_seconds = ttl_seconds
        self._index: BM25Index | None = None
        self._lock = threading.Lock()

    def invalidate(self) -> None:
        """Force une reconstruction à la prochaine requête (après indexation)."""
        with self._lock:
            self._index = None

    def get(self, force: bool = False) -> BM25Index:
        """Retourne l'index courant, en le reconstruisant si le TTL a expiré."""
        now = time.monotonic()
        if (
            not force
            and self._index is not None
            and now - self._index.built_at < self.ttl_seconds
        ):
            return self._index
        with self._lock:
            now = time.monotonic()
            if (
                not force
                and self._index is not None
                and now - self._index.built_at < self.ttl_seconds
            ):
                return self._index
            documents = self.store.scroll_all()
            entries = [
                BM25CorpusEntry(
                    id=doc.chunk_id or doc.id,
                    text=f"{doc.etablissement} {doc.title} {doc.text}",
                    payload=doc.payload,
                )
                for doc in documents
                if doc.text.strip()
            ]
            self._index = BM25Index().fit(entries)
            logger.info(
                "Index BM25 reconstruit : %d chunks (TTL=%ds)",
                self._index.size,
                self.ttl_seconds,
            )
            return self._index


# Singleton du processus, remplaçable dans les tests.
_cache: BM25Cache | None = None
_cache_lock = threading.Lock()


def get_bm25(store: Any, ttl_seconds: int | None = None) -> BM25Cache:
    """Retourne le cache BM25 singleton, éventuellement avec un autre TTL."""
    global _cache
    from ..core.config import get_settings

    settings = get_settings()
    ttl = settings.bm25_cache_ttl_seconds if ttl_seconds is None else ttl_seconds
    if _cache is None or _cache.store is not store or _cache.ttl_seconds != ttl:
        with _cache_lock:
            if _cache is None or _cache.store is not store or _cache.ttl_seconds != ttl:
                _cache = BM25Cache(store, ttl)
    return _cache


def set_bm25(cache: BM25Cache | Any | None) -> None:
    """Injecte un cache (ou ``None``) — utile aux tests unitaires."""
    global _cache
    _cache = cache
