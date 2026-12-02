"""
Modèles Pydantic des contrats HTTP (CONTRACTS.md §3, §4 et §7).

Ils décrivent :

* le payload d'indexation `POST /internal/index` (chunks parent/enfant et
  sous-graphe éventuel) ;
* les requêtes `POST /rag/query` et `POST /rag/retrieve` ;
* les réponses de requête, avec sources, route, réflexion et branches
  diagnostiques (`explain=true`).

La validation des chunks est volontairement stricte : un chunk orphelin
(préfixe `document_id` incohérent) ou un contenu vide briserait la citabilité
des réponses et la suppression par document.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import RagError, RagErrorCode

# Identifiant produit par le pipeline de ingestion : 12 caractères hexadécimaux
# (sha256 tronqué) suivis du suffixe `:c0007`. Les variantes longues sont
# acceptées afin de rester compatibles avec d'anciens corpus indexés.
_CHUNK_ID_RE = re.compile(r"^[A-Za-z0-9_-]+:c\d{3,}$")
_PARENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]+:p\d{3,}$")
_DOCUMENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,128}$")


class ChunkIn(BaseModel):
    """Un fragment enfant et son bloc parent (retrieval « parent-document »)."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    chunk_id: str = Field(min_length=3, max_length=256)
    parent_id: str = Field(min_length=3, max_length=256)
    content: str = Field(min_length=1, max_length=8000)
    parent_content: str = Field(min_length=1, max_length=20000)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("chunk_id")
    @classmethod
    def _check_chunk_id(cls, value: str) -> str:
        """Exige le format `<document_id>:cNNNN`."""
        if not _CHUNK_ID_RE.match(value):
            raise ValueError("chunk_id doit suivre le format '<document_id>:cNNNN'")
        return value

    @field_validator("parent_id")
    @classmethod
    def _check_parent_id(cls, value: str) -> str:
        """Exige le format `<document_id>:pNNNN`."""
        if not _PARENT_ID_RE.match(value):
            raise ValueError("parent_id doit suivre le format '<document_id>:pNNNN'")
        return value


class GraphNodeIn(BaseModel):
    """Nœud du sous-graphe fourni lors de l'indexation."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(min_length=1, max_length=256)
    label: str = Field(min_length=1, max_length=64)
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphRelationshipIn(BaseModel):
    """Relation Cypher/NetworkX, avec alias pour le mot-clé réservé `from`."""

    model_config = ConfigDict(populate_by_name=True)

    source: str = Field(validation_alias="from", min_length=1, max_length=256)
    type: str = Field(min_length=1, max_length=64)
    target: str = Field(validation_alias="to", min_length=1, max_length=256)


class GraphPayload(BaseModel):
    """Sous-graphe optionnel joint au lot de chunks."""

    nodes: list[GraphNodeIn] = Field(default_factory=list)
    relationships: list[GraphRelationshipIn] = Field(default_factory=list)


class IndexRequest(BaseModel):
    """Corps de `POST /internal/index` (contrat §3)."""

    model_config = ConfigDict(populate_by_name=True)

    document_id: str = Field(min_length=6, max_length=128)
    source_url: str = Field(default="", max_length=2048)
    etablissement: str = Field(default="", max_length=64)
    title: str = Field(default="", max_length=512)
    chunks: list[ChunkIn] = Field(default_factory=list)
    graph: GraphPayload | None = None

    @field_validator("document_id")
    @classmethod
    def _check_document_id(cls, value: str) -> str:
        """L'identifiant de document ne doit pas contenir de séparateur."""
        if not _DOCUMENT_ID_RE.match(value):
            raise ValueError("document_id invalide (caractères autorisés : A-Z a-z 0-9 _ -)")
        return value


class QueryRequest(BaseModel):
    """Corps de `POST /rag/query` (contrat §4)."""

    query: str = Field(min_length=1, max_length=4000)
    language: str = Field(default="fr", max_length=16)
    top_k: int = Field(default=6, ge=1, le=50)
    explain: bool = False
    conversation_id: int | None = None
    # Ablation de benchmark : `no_reranker`, `no_self_rag` ou les deux
    # séparés par une virgule. Ce champ n'affaiblit jamais la configuration
    # de production : il ne s'applique qu'à la requête courante et est
    # explicitement reporté dans `branches` quand `explain=true`.
    ablate: str | None = None


class RetrieveRequest(BaseModel):
    """Corps de `POST /rag/retrieve` (recherche sans génération)."""

    query: str = Field(min_length=1, max_length=4000)
    language: str = Field(default="fr", max_length=16)
    top_k: int = Field(default=10, ge=1, le=50)
    explain: bool = False


class SourceItem(BaseModel):
    """Citation d'une source officielle dans la réponse."""

    document_id: str
    title: str
    url: str = ""
    page: int | None = None
    score: float = 0.0


class ReflectionInfo(BaseModel):
    """Résultat de la phase Self-RAG / anti-hallucination."""

    verified_claims: int = 0
    dropped_claims: int = 0
    critique: str = ""
    grounded: bool = True


class QueryResponse(BaseModel):
    """Réponse contractuelle de `POST /rag/query`."""

    answer: str
    sources: list[SourceItem] = Field(default_factory=list)
    route: str
    grounded: bool
    reflection: ReflectionInfo = Field(default_factory=ReflectionInfo)
    branches: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int = 0


class RetrieveResponse(BaseModel):
    """Réponse contractuelle de `POST /rag/retrieve`."""

    query: str
    route: str
    documents: list[dict[str, Any]] = Field(default_factory=list)
    branches: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int = 0


class IndexResponse(BaseModel):
    """Réponse contractuelle de `POST /internal/index`."""

    indexed_chunks: int
    graph_nodes: int = 0
    graph_relations: int = 0
    qdrant_points: int


class DeleteResponse(BaseModel):
    """Réponse contractuelle de `DELETE /internal/index/{document_id}`."""

    deleted_chunks: int


def validate_chunks(document_id: str, chunks: list[ChunkIn]) -> list[ChunkIn]:
    """
    Vérifie la cohérence transversale d'un lot de chunks.

    Contrôles complémentaires aux validateurs Pydantic :

    * le préfixe de `chunk_id` / `parent_id` doit être le `document_id` ;
    * le contenu enfant ne doit pas dépasser la limite configurable (la
      taille cible est d'environ 250 caractères, 1000 pour le parent) ;
    * la page, si fournie, doit être un entier positif ;
    * la langue, si fournie, est free-form mais non vide.

    Une violation lève `RagError` (code `RAG_002`, statut 422) pour être
    transformée par le handler global en enveloppe d'erreur standard.
    """
    from .config import get_settings

    settings = get_settings()
    validated: list[ChunkIn] = []
    for index, chunk in enumerate(chunks):
        prefix = f"{document_id}:"
        details: dict[str, Any] = {"index": index, "chunk_id": chunk.chunk_id}
        if not chunk.chunk_id.startswith(prefix):
            details["raison"] = "chunk_id ne correspond pas au document_id"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        if not chunk.parent_id.startswith(prefix):
            details["raison"] = "parent_id ne correspond pas au document_id"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        if len(chunk.content) > settings.chunk_max_chars:
            details["raison"] = f"contenu > {settings.chunk_max_chars} caractères"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        if len(chunk.content) < settings.chunk_min_chars:
            details["raison"] = f"contenu < {settings.chunk_min_chars} caractères"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        if len(chunk.parent_content) < len(chunk.content):
            details["raison"] = "parent_content plus court que content"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        page = chunk.metadata.get("page")
        if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
            details["raison"] = "metadata.page doit être un entier positif"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        language = chunk.metadata.get("language")
        if language is not None and (not isinstance(language, str) or not language.strip()):
            details["raison"] = "metadata.language doit être une chaîne non vide"
            raise RagError(
                "Chunks invalides", code=RagErrorCode.VALIDATION_ERROR,
                details=details, status_code=422,
            )
        validated.append(chunk)
    return validated
