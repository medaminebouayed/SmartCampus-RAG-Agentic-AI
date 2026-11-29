"""DTOs des recommandations de parcours (Table 20)."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import StatutRecommandation


class RecommendationGenerateRequest(BaseModel):
    """Demande de génération via le pipeline agentique."""

    model_config = ConfigDict(extra="forbid")

    candidat_id: int = Field(..., gt=0)
    formation_id: Optional[int] = None
    language: str = Field("fr", pattern="^[a-z]{2}$")


class RecommendationDecisionRequest(BaseModel):
    """Validation, ajustement ou refus d'une recommandation (E ou R)."""

    model_config = ConfigDict(extra="forbid")

    statut: StatutRecommandation
    motif: Optional[str] = Field(None, max_length=1000)
    ajustements: Optional[dict] = None


class RecommendationResponse(BaseModel):
    """DTO exact des recommandations du DOCX."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    candidat_id: int
    formation_id: int
    nom: Optional[str] = None
    scoreCompatibilite: float
    justification: Optional[str] = None
    avantages: List[str] = Field(default_factory=list)
    prerequis: List[str] = Field(default_factory=list)
    debouches: List[str] = Field(default_factory=list)
    statut: StatutRecommandation
    dateGeneration: Optional[datetime] = None
    genere_par: str = "systeme"
