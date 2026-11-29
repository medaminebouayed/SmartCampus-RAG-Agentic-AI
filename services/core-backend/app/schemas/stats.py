"""DTOs des tableaux de bord statistiques du Responsable et des enseignants."""

from typing import Any, Dict, List

from pydantic import BaseModel, Field


class StatsResponse(BaseModel):
    """Statistiques agrégées (aucune donnée personnelle exposée)."""

    total_candidats: int = 0
    candidats_par_statut: Dict[str, int] = Field(default_factory=dict)
    candidats_par_universite: Dict[str, int] = Field(default_factory=dict)
    total_preinscriptions: int = 0
    total_recommandations: int = 0
    total_documents: int = 0
    documents_par_statut: Dict[str, int] = Field(default_factory=dict)
    score_qcm_moyen: float = 0.0
    taux_conversion: float = 0.0


class QCMStatsResponse(BaseModel):
    """Statistiques QCM affichées à l'enseignant (Table 39)."""

    total_qcms: int = 0
    score_moyen: float = 0.0
    score_max: float = 0.0
    score_min: float = 0.0
    distribution: Dict[str, int] = Field(default_factory=dict)
    points_faibles_frequents: List[str] = Field(default_factory=list)


class DashboardResponse(BaseModel):
    """Vue d'ensemble ``GET /admin/dashboard`` (R uniquement)."""

    periode: str
    statistiques: StatsResponse
    activite_recente: list = Field(default_factory=list)
    alertes: list = Field(default_factory=list)


# ---------------------------------------------------------------------------
# DTO historiques conservés pour les routeurs existants (mêmes noms JSON).
# ---------------------------------------------------------------------------
class StatsOverviewResponse(BaseModel):
    """Comptages globaux de l'entonnoir d'admission."""

    total_conversations: int = 0
    total_candidats: int = 0
    total_preinscriptions: int = 0
    total_entretiens_planifies: int = 0
    total_entretiens_realises: int = 0
    total_inscrits: int = 0


class StatsProgramsResponse(BaseModel):
    """Formations les plus demandées et répartition IIT / ISB."""

    formations_demandees: List[Dict[str, Any]] = Field(default_factory=list)
    repartition_iit_isb: Dict[str, int] = Field(default_factory=dict)


class FunnelStep(BaseModel):
    """Une étape du tunnel de conversion."""

    step: str
    count: int
    taux_conversion: float


class StatsFunnelResponse(BaseModel):
    """Tunnel visiteur → inscrit complet."""

    funnel: List[FunnelStep] = Field(default_factory=list)


class AdminAgentStatusResponse(BaseModel):
    """Supervision des agents IA (accès réservé au Responsable, rôle R)."""

    status: str
    llm_connected: bool
    rag_qdrant_connected: bool
    whisper_available: bool
    latency_ms: float
