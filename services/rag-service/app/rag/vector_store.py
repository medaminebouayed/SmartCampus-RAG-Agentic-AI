"""
Client Qdrant — base vectorielle du RAG (Phase 1).

Fonctions assurées :

* création idempotente de la collection avec la **dimension réelle** du
  modèle d'embeddings et une distance cosinus ;
* upsert des chunks enfants avec un payload complet et traçable :
  `document_id`, `title`, `url`, `page`, `parent_content`, `chunk_id`,
  `etablissement` (+ `content`, `parent_id`, `section`, `language`) ;
* recherche filtrée par établissement / document, avec scores ;
* suppression de **tous** les points d'un document (contract §3) ;
* parcours (`scroll`) de tous les payloads pour reconstruire le corpus BM25.

Le client `qdrant-client` est importé paresseusement afin que les tests hors
ligne puissent importer ce module sans Qdrant ni réseau.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from ..core.config import Settings, get_settings
from ..core.errors import RagError, RagErrorCode

logger = logging.getLogger(__name__)

_SCROLL_PAGE_SIZE = 256
_MAX_SCROLL_PAGES = 20_000  # garde-fou contre une boucle infinie serveur


@dataclass(slots=True)
class RetrievedDoc:
    """Document récupéré, prêt pour le reranking, la citation et la génération."""

    id: str
    text: str
    score: float
    document_id: str = ""
    title: str = ""
    url: str = ""
    page: int | None = None
    parent_content: str = ""
    chunk_id: str = ""
    etablissement: str = ""
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def context_text(self) -> str:
        """
        Texte enrichi de l'en-tête contextuel (Phase 2 — contextual retrieval).

        Un chunk isolé perd souvent son sens (« cette formation dure 3 ans ») ;
        l'en-tête `[Établissement: IIT | Document: ...]` le restaure.
        """
        header = f"[Établissement: {self.etablissement or 'IIT/ISB'} | Document: {self.title or self.document_id}]"
        return f"{header}\n{self.text}"

    @property
    def citation(self) -> str:
        """Citation normalisée `[Source: titre, page]` attendue par le contrat."""
        page = self.page if self.page is not None else "?"
        return f"[Source: {self.title or self.document_id}, page {page}]"

    def to_source(self) -> dict[str, Any]:
        """Projection vers l'objet `sources` de la réponse `/rag/query`."""
        return {
            "document_id": self.document_id,
            "title": self.title,
            "url": self.url,
            "page": self.page,
            "score": round(float(self.score), 4),
        }

    def to_dict(self, include_excerpt: bool = False) -> dict[str, Any]:
        """Projection JSON pour `/rag/retrieve` (extrait optionnel en explain)."""
        result: dict[str, Any] = {
            "chunk_id": self.chunk_id or self.id,
            "document_id": self.document_id,
            "title": self.title,
            "url": self.url,
            "page": self.page,
            "score": round(float(self.score), 4),
            "etablissement": self.etablissement,
        }
        if include_excerpt:
            result["excerpt"] = self.text[:400]
            result["parent_excerpt"] = self.parent_content[:400]
        return result

    @classmethod
    def from_point(cls, point: Any, score: float = 0.0) -> "RetrievedDoc":
        """Convertit un `ScoredPoint`/`Record` Qdrant en objet métier."""
        payload = dict(getattr(point, "payload", None) or {})
        return cls(
            id=str(getattr(point, "id", "")),
            text=str(payload.get("content") or payload.get("text") or ""),
            score=float(score),
            document_id=str(payload.get("document_id") or ""),
            title=str(payload.get("title") or ""),
            url=str(payload.get("url") or payload.get("source_url") or ""),
            page=_safe_page(payload.get("page")),
            parent_content=str(payload.get("parent_content") or ""),
            chunk_id=str(payload.get("chunk_id") or ""),
            etablissement=str(payload.get("etablissement") or ""),
            payload=payload,
        )


def _safe_page(value: Any) -> int | None:
    """Normalise une page éventuellement absente ou invalide."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        page = int(value)
    except (TypeError, ValueError):
        return None
    return page if page > 0 else None


class QdrantStore:
    """Façade thread-safe sur `QdrantClient`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client: Any | None = None
        self._lock = threading.Lock()

    @property
    def client(self) -> Any:
        """Crée le client à la première utilisation (connexion paresseuse)."""
        if self._client is None:
            with self._lock:
                if self._client is None:
                    try:
                        from qdrant_client import QdrantClient
                    except ImportError as exc:  # pragma: no cover - dépend de l'image
                        raise RagError(
                            "qdrant-client n'est pas installé dans l'image",
                            code=RagErrorCode.VECTOR_STORE_ERROR,
                            status_code=500,
                        ) from exc
                    kwargs: dict[str, Any] = {
                        "host": self.settings.qdrant_host,
                        "port": self.settings.qdrant_port,
                        "timeout": self.settings.qdrant_timeout,
                    }
                    if self.settings.qdrant_api_key:
                        kwargs["api_key"] = self.settings.qdrant_api_key
                    self._client = QdrantClient(**kwargs)
        return self._client

    @property
    def collection(self) -> str:
        """Nom de la collection issu de la configuration centralisée."""
        return self.settings.qdrant_collection_name

    def _exists(self) -> bool:
        """Teste l'existence de la collection (compatible anciennes versions)."""
        try:
            return bool(self.client.collection_exists(self.collection))
        except AttributeError:  # pragma: no cover - qdrant-client < 1.7
            names = [item.name for item in self.client.get_collections().collections]
            return self.collection in names

    def ensure_collection(self, vector_size: int) -> None:
        """Crée la collection si nécessaire, avec la taille vectorielle du modèle."""
        if vector_size <= 0:
            raise RagError(
                "La dimension des embeddings doit être positive",
                code=RagErrorCode.VECTOR_STORE_ERROR,
                status_code=500,
            )
        if self._exists():
            return
        from qdrant_client.models import Distance, VectorParams

        logger.info(
            "Création de la collection Qdrant %s (dim=%d, distance=cosinus)",
            self.collection,
            vector_size,
        )
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )

    @staticmethod
    def _point_id(chunk_id: str) -> str:
        """Qdrant exige un UUID : on dérive un UUIDv5 stable du `chunk_id`."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"smartcampus::{chunk_id}"))

    def upsert_chunks(
        self,
        *,
        document_id: str,
        source_url: str,
        etablissement: str,
        title: str,
        chunks: Sequence[Any],
        vectors: Sequence[Sequence[float]],
    ) -> int:
        """
        Indexe un lot de chunks et retourne le nombre de points écrits.

        `chunks` sont des `ChunkIn` (voir `app.core.schemas`) ; `vectors` doit
        avoir exactement la même longueur et la même dimension que le modèle.
        """
        if len(chunks) != len(vectors):
            raise RagError(
                "Le nombre de vecteurs ne correspond pas au nombre de chunks",
                code=RagErrorCode.VECTOR_STORE_ERROR,
                details={"chunks": len(chunks), "vectors": len(vectors)},
                status_code=422,
            )
        if not chunks:
            return 0
        dimension = len(vectors[0])
        self.ensure_collection(dimension)
        from qdrant_client.models import PointStruct

        points: list[Any] = []
        for chunk, vector in zip(chunks, vectors):
            if len(vector) != dimension:
                raise RagError(
                    "Dimensions vectorielles hétérogènes dans le lot",
                    code=RagErrorCode.VECTOR_STORE_ERROR,
                    status_code=422,
                )
            metadata = dict(chunk.metadata or {})
            payload: dict[str, Any] = {
                # ---- champs obligatoires du contrat §3 ----
                "document_id": document_id,
                "title": title,
                "url": source_url,
                "page": metadata.get("page"),
                "parent_content": chunk.parent_content,
                "chunk_id": chunk.chunk_id,
                "etablissement": etablissement,
                # ---- champs utiles au retrieval ----
                "content": chunk.content,
                "parent_id": chunk.parent_id,
                "section": metadata.get("section", ""),
                "language": metadata.get("language", "fr"),
            }
            points.append(
                PointStruct(
                    id=self._point_id(chunk.chunk_id),
                    vector=[float(value) for value in vector],
                    payload=payload,
                )
            )
        self.client.upsert(collection_name=self.collection, points=points, wait=True)
        logger.info("%d points Qdrant écrits pour le document %s", len(points), document_id)
        return len(points)

    def _filters(
        self,
        document_ids: Sequence[str] | None = None,
        etablissement: str | None = None,
    ) -> Any | None:
        """Construit un filtre Qdrant paramétré (aucune concaténation de texte)."""
        if not document_ids and not etablissement:
            return None
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        conditions: list[Any] = []
        if document_ids:
            conditions.append(
                FieldCondition(
                    key="document_id", match=MatchValue(any=list(document_ids))
                )
            )
        if etablissement:
            conditions.append(
                FieldCondition(key="etablissement", match=MatchValue(value=etablissement))
            )
        return Filter(must=conditions)

    def search(
        self,
        query_vector: Sequence[float],
        top_k: int = 10,
        *,
        document_ids: Sequence[str] | None = None,
        etablissement: str | None = None,
    ) -> list[RetrievedDoc]:
        """Recherche vectorielle filtrée ; renvoie les documents les plus proches."""
        if not self._exists():
            return []
        try:
            response = self.client.query_points(
                collection_name=self.collection,
                query=list(query_vector),
                limit=top_k,
                query_filter=self._filters(document_ids, etablissement),
                with_payload=True,
            )
            points = getattr(response, "points", response)
        except AttributeError:  # pragma: no cover - anciennes versions du client
            points = self.client.search(
                collection_name=self.collection,
                query=list(query_vector),
                limit=top_k,
                query_filter=self._filters(document_ids, etablissement),
                with_payload=True,
            )
        except Exception as exc:  # pragma: no cover - erreur réseau Qdrant
            logger.exception("Échec de la recherche Qdrant")
            raise RagError(
                f"Recherche vectorielle impossible : {exc}",
                code=RagErrorCode.VECTOR_STORE_ERROR,
                status_code=503,
            ) from exc
        return [RetrievedDoc.from_point(point, point.score) for point in points]

    def count(self, document_id: str | None = None) -> int:
        """Compte les points (éventuellement limités à un document)."""
        if not self._exists():
            return 0
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        count_filter = None
        if document_id:
            count_filter = Filter(
                must=[
                    FieldCondition(key="document_id", match=MatchValue(value=document_id))
                ]
            )
        result = self.client.count(
            collection_name=self.collection, count_filter=count_filter, exact=True
        )
        return int(getattr(result, "count", 0))

    def delete_document(self, document_id: str) -> int:
        """Supprime tous les chunks d'un document et renvoie leur nombre."""
        if not self._exists():
            return 0
        deleted = self.count(document_id)
        if deleted == 0:
            return 0
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        self.client.delete(
            collection_name=self.collection,
            points_selector=Filter(
                must=[
                    FieldCondition(key="document_id", match=MatchValue(value=document_id))
                ]
            ),
            wait=True,
        )
        logger.info("%d points Qdrant supprimés pour %s", deleted, document_id)
        return deleted

    def scroll_all(self) -> list[RetrievedDoc]:
        """
        Parcourt toute la collection pour alimenter le corpus BM25.

        On ne récupère que les payloads (pas les vecteurs), ce qui évite de
        transférer des centaines de milliers de flottants inutiles.
        """
        if not self._exists():
            return []
        documents: list[RetrievedDoc] = []
        offset: Any = None
        for _ in range(_MAX_SCROLL_PAGES):
            records, next_offset = self.client.scroll(
                collection_name=self.collection,
                scroll_filter=None,
                limit=_SCROLL_PAGE_SIZE,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            documents.extend(RetrievedDoc.from_point(record, 0.0) for record in records)
            if next_offset is None or not records:
                break
            offset = next_offset
        return documents

    def health_check(self) -> bool:
        """Vérifie réellement la connexion Qdrant (utilisé par `/health/ready`)."""
        self.client.get_collections()
        return True

    def close(self) -> None:
        """Ferme proprement la connexion (appelé à l'arrêt du service)."""
        if self._client is not None:
            self.client.close()
            self._client = None


# Singleton du processus, remplaçable dans les tests.
_store: QdrantStore | None = None
_store_lock = threading.Lock()


def get_store(settings: Settings | None = None) -> QdrantStore:
    """Retourne le `QdrantStore` singleton."""
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = QdrantStore(settings)
    return _store


def set_store(store: QdrantStore | Any | None) -> None:
    """Injecte un faux store pour les tests, ou réinitialise le singleton."""
    global _store
    _store = store
