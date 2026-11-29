"""
Embeddings denses réels via sentence-transformers (Phase 1).

Le modèle `BAAI/bge-m3` est chargé **paresseusement** et mis en cache sous
forme de singleton : le premier appel `embed_texts()` déclenche le chargement,
les suivants réutilisent le même objet. Les vecteurs sont normalisés (L2),
condition nécessaire à l'utilisation de la distance cosinus dans Qdrant.

Aucun vecteur de substitution n'est utilisé en production. Un bouchon
déterministe n'existe que pour le développement (`DEV_FAKE_EMBEDDINGS=true`)
et émet un avertissement bruyant ; il est formellement interdit lorsque
`APP_ENV=production`, afin d'empêcher toute dérive silencieuse de la qualité.
"""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import warnings
from typing import Any, Sequence

from ..core.config import get_settings
from ..core.errors import RagError, RagErrorCode

logger = logging.getLogger(__name__)

# Singleton et son verrou : sentence-transformers n'est pas garanti
# thread-safe lors de l'initialisation, mais l'inférence l'est après coup.
_model: Any | None = None
_model_lock = threading.Lock()
_fake_warning_emitted = False


def _fake_vector(text: str, dimension: int) -> list[float]:
    """
    Bouchon DE DÉVELOPPEMENT UNIQUEMENT.

    La graine SHA-256 garantit la reproductibilité des tests hors ligne ; ce
    n'est **pas** une représentation sémantique et elle ne doit jamais être
    indexée en production.
    """
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values: list[float] = []
    for offset in range(dimension):
        byte = digest[offset % len(digest)]
        values.append((byte / 255.0) * 2.0 - 1.0)
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return [value / norm for value in values]


def _warn_dev_fake() -> None:
    """Avertissement explicite, répété une seule fois par processus."""
    global _fake_warning_emitted
    settings = get_settings()
    if settings.app_env.lower() in {"prod", "production"}:
        raise RagError(
            "DEV_FAKE_EMBEDDINGS est interdit en production : aucun vecteur factice "
            "ne peut être indexé dans le corpus officiel.",
            code=RagErrorCode.EMBEDDING_ERROR,
            status_code=500,
        )
    if not _fake_warning_emitted:
        message = (
            "ATTENTION : DEV_FAKE_EMBEDDINGS=true — embeddings FACTICES (SHA-256). "
            "La recherche sémantique est INOPÉRANTE. Ne jamais utiliser en production."
        )
        warnings.warn(message, RuntimeWarning, stacklevel=3)
        logger.error("=" * 90)
        logger.error(message)
        logger.error("=" * 90)
        _fake_warning_emitted = True


def get_embedding_model() -> Any:
    """Retourne le `SentenceTransformer` chargé (ou lève une erreur métier)."""
    global _model
    if _model is not None:
        return _model
    settings = get_settings()
    if settings.dev_fake_embeddings:
        _warn_dev_fake()
        return None  # signal : les fonctions ci-dessous utilisent le bouchon
    with _model_lock:
        if _model is None:
            logger.info(
                "Chargement paresseux du modèle d'embeddings %s (device=%s)",
                settings.embedding_model_name,
                settings.embedding_device,
            )
            try:
                # Import paresseux : garde les tests unitaires hors ligne légers.
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(
                    settings.embedding_model_name, device=settings.embedding_device
                )
            except Exception as exc:  # pragma: no cover - dépend du téléchargement
                logger.exception("Impossible de charger le modèle d'embeddings")
                raise RagError(
                    f"Chargement du modèle d'embeddings impossible : {exc}",
                    code=RagErrorCode.EMBEDDING_ERROR,
                    details={"model": settings.embedding_model_name},
                    status_code=503,
                ) from exc
    return _model


def set_embedding_model(model: Any | None) -> None:
    """Injecte un modèle (tests) ou réinitialise le singleton (``None``)."""
    global _model
    with _model_lock:
        _model = model


def get_embedding_dimension() -> int:
    """Retourne la dimension réelle du modèle (utilisée pour créer Qdrant)."""
    settings = get_settings()
    if settings.dev_fake_embeddings:
        _warn_dev_fake()
        return settings.embedding_fake_dim
    model = get_embedding_model()
    dimension = model.get_sentence_embedding_dimension() if model is not None else None
    if not dimension:  # pragma: no cover - modèles exotiques sans métadonnées
        dimension = len(embed_texts(["dimension"])[0])
    return int(dimension)


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    """
    Encode une liste de textes en vecteurs L2-normalisés.

    L'ordre de sortie correspond strictement à l'ordre d'entrée : Qdrant
    associe chaque vecteur au `chunk_id` du même index.
    """
    items = [str(text) for text in texts]
    if not items:
        return []
    settings = get_settings()
    if settings.dev_fake_embeddings:
        _warn_dev_fake()
        return [_fake_vector(item, settings.embedding_fake_dim) for item in items]

    model = get_embedding_model()
    try:
        raw = model.encode(
            items,
            batch_size=32,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
    except Exception as exc:  # pragma: no cover - dépend du modèle
        logger.exception("Échec de l'inférence d'embeddings")
        raise RagError(
            f"Inférence d'embeddings impossible : {exc}",
            code=RagErrorCode.EMBEDDING_ERROR,
            status_code=503,
        ) from exc

    vectors: list[list[float]] = []
    for vector in raw:
        values = [float(value) for value in vector]
        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        vectors.append([value / norm for value in values])
    return vectors


def embed_query(query: str) -> list[float]:
    """Encode la requête utilisateur (même espace vectoriel que les chunks)."""
    return embed_texts([query])[0]
