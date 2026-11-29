"""DTOs des documents du corpus RAG, statuts et recherche sémantique."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import CategorieDoc, stautDoc, Universite


class DocumentUploadMeta(BaseModel):
    """Métadonnées declarant l'origine d'un document analysé ensuite réellement."""

    model_config = ConfigDict(extra="forbid")

    nom: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    categorie: CategorieDoc = CategorieDoc.Formation
    etablissement: Universite = Universite.IIT
    parcours_id: Optional[int] = None
    source_url: Optional[str] = Field(None, max_length=1000)


class DocumentResponse(BaseModel):
    """DTO document (Table 19) — ne contient jamais de chemin disque."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nom: str
    description: Optional[str] = None
    categorie: CategorieDoc
    etablissement: Universite
    parcours_id: Optional[int] = None
    mime_type: str
    taille_octets: int
    hash_sha256: str
    status: stautDoc
    chunks_count: int
    created_at: Optional[datetime] = None
    indexed_at: Optional[datetime] = None
    document_ref: Optional[str] = None
    provenance: Optional[str] = None
    source_url: Optional[str] = None
    error_message: Optional[str] = None


class DocumentStatusResponse(BaseModel):
    """Suivi d'indexation ``GET /documents/{id}/status`` (Table 19)."""

    document_id: int
    status: stautDoc
    chunks_count: int
    indexed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    rag_indexed: bool = False


class RAGSearchRequest(BaseModel):
    """Recherche sémantique dans le corpus (via rag-service)."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(5, ge=1, le=20)
    universite: Optional[Universite] = None
    formation_id: Optional[int] = None


class RAGSearchResult(BaseModel):
    """Extrait pertinent renvoyé par le RAG, avec provenance."""

    document_id: int
    document_ref: Optional[str] = None
    nom: str
    extrait: str
    score: float
    source_url: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RAGSearchResponse(BaseModel):
    """Réponse de ``POST /rag/search``."""

    question: str
    results: List[RAGSearchResult] = Field(default_factory=list)
    model: str = "rag-service"
    latency_ms: int = 0


class ReindexResponse(BaseModel):
    """Confirmation de republication d'un document dans le RAG."""

    document_id: int
    status: str = "reindex_en_cours"
    chunks_count: int = 0
    message: str = "Indexation RAG relancée"
