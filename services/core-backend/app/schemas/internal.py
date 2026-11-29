"""DTOs des endpoints internes appelés par l'agent IA et le RAG.

Toutes ces routes exigent l'en-tête ``X-Internal-Token`` défini dans
``docs/CONTRACTS.md`` ; elles ne sont pas exposées au frontend.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import StatutPreinscription


class EvidenceDTO(BaseModel):
    """Extrait de texte source justifiant une écriture structurée."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(..., max_length=500)
    text: str = Field(..., min_length=1, max_length=10000)


class StructuredEntityDTO(BaseModel):
    """Entité extraite par le LLM, avec données filtrées par l'evidence."""

    model_config = ConfigDict(extra="forbid")

    entity_type: str = Field(..., description="formation|tarif|specialite|programme|matiere|equivalence|faq")
    confidence: float = Field(..., ge=0.0, le=1.0)
    match: Dict[str, Any] = Field(default_factory=dict)
    data: Dict[str, Any] = Field(default_factory=dict)
    evidence: str = Field(..., min_length=1)


class StructuredUpsertRequest(BaseModel):
    """Contrat ``POST /internal/structured/upsert`` (CONTRACTS.md)."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(..., min_length=1, max_length=255)
    title: Optional[str] = Field(None, max_length=500)
    source_url: Optional[str] = Field(None, max_length=1000)
    etablissement: str = Field("IIT")
    # Horodatage d'extraction produit par le pipeline (documenté dans CONTRACTS.md).
    extracted_at: Optional[datetime] = None
    entities: List[StructuredEntityDTO] = Field(default_factory=list)


class StructuredUpsertResponse(BaseModel):
    """Rapport d'ingestion structurée."""

    document_id: str
    created: Dict[str, int] = Field(default_factory=dict)
    updated: Dict[str, int] = Field(default_factory=dict)
    skipped_low_confidence: int = 0
    audit_id: Optional[int] = None
    errors: List[str] = Field(default_factory=list)


class FormationCatalogueItem(BaseModel):
    """Formation déterministe exposée à l'agent (Text-to-SQL)."""

    id: int
    nom: str
    universite: str
    description: Optional[str] = None
    objectif: Optional[str] = None
    duree: Optional[int] = None
    debouches: Optional[str] = None
    conditionsAdmission: Optional[str] = None
    prerequis: Optional[str] = None
    tarifs: List[Dict[str, Any]] = Field(default_factory=list)
    programmes: List[Dict[str, Any]] = Field(default_factory=list)
    # La table `formations` n'a AUCUNE colonne URL. Ces deux champs sont
    # résolus par l'endpoint interne depuis des `Document` réellement persistés
    # (provenance d'ingestion structurée ou rattachement `parcours_id`).
    # `None` signifie « aucune source réelle disponible » : aucune URL n'est
    # fabriquée à partir du nom de l'établissement ou d'un hostname supposé.
    source_url: Optional[str] = None
    document_id: Optional[str] = None


class FormationCatalogueResponse(BaseModel):
    """Catalogue complet ``GET /internal/formations``."""

    items: List[FormationCatalogueItem] = Field(default_factory=list)
    total: int = 0


class ToolActor(BaseModel):
    """Identité de l'agent appelant, transmise dans ``actor`` (CONTRACTS.md §5)."""

    model_config = ConfigDict(extra="forbid")

    # Le rôle transmis par l'agent n'est JAMAIS fait confiance : il est
    # redérivé côté core-backend depuis le JWT ou la session vérifiée.
    role: str = Field("V", pattern="^[VCER]$", description="V / C / E / R uniquement")
    user_id: Optional[int] = None
    session_token: Optional[str] = None


class ToolCallRequest(BaseModel):
    """Appel d'outil métier ``POST /internal/agent/tool``."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(
        ...,
        description=(
            "validate_actor|update_profile|create_preregistration|generate_qcm|"
            "recommend|assign_teacher|schedule_appointment|escalate|"
            "get_candidate|get_formations"
        ),
    )
    arguments: Dict[str, Any] = Field(default_factory=dict)
    actor: ToolActor
    conversation_id: Optional[int] = None


class ToolCallResponse(BaseModel):
    """Résultat d'un outil : format exact ``{"ok": ..., "result": ..., "error": ...}``."""

    ok: bool
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None


class InternalAuthRequest(BaseModel):
    """Validation interne d'un jeton (utilisé par les autres services)."""

    model_config = ConfigDict(extra="forbid")

    token: str


class InternalAuthResponse(BaseModel):
    """Identité résolue pour un jeton interne."""

    valid: bool
    role: Optional[str] = None
    user_id: Optional[int] = None
    session_token: Optional[str] = None
