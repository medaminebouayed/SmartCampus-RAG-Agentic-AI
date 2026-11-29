"""DTOs du QCM adaptatif (questions sans réponse correcte exposée)."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import Categorie, NiveauQSM


class QCMCreateRequest(BaseModel):
    """Génération d'un QCM après préinscription."""

    model_config = ConfigDict(extra="forbid")

    preinscription_id: int = Field(..., gt=0)
    niveau: NiveauQSM = NiveauQSM.Intermediaire
    nombre_questions: int = Field(3, ge=1, le=10)


class ReponseOption(BaseModel):
    """Option de réponse : l'indicateur ``estCorrecte`` n'est jamais sérialisé."""

    id: int
    contenu: str


class QuestionDTO(BaseModel):
    """Question posée au candidat."""

    id: int
    contenu: str
    categorie: Categorie
    niveau: NiveauQSM
    reponses: List[ReponseOption] = Field(default_factory=list)


class QCMResponse(BaseModel):
    """QCM complet tel que vu par le candidat."""

    id: int
    preinscription_id: int
    niveau: NiveauQSM
    score: float
    dateCreation: datetime
    datePassation: Optional[datetime] = None
    questions: List[QuestionDTO] = Field(default_factory=list)


class QCMEvaluationRequest(BaseModel):
    """Soumission des réponses du candidat."""

    model_config = ConfigDict(extra="forbid")

    reponses: List[dict] = Field(
        ..., description="Liste de {question_id: int, reponse_id: int}"
    )


class QCMEvaluationResponse(BaseModel):
    """Résultat : score sur 100 et synthèse pour l'entretien."""

    qcm_id: int
    score: float
    points_forts: List[str] = Field(default_factory=list)
    points_faibles: List[str] = Field(default_factory=list)
    recommandations_entretien: Optional[str] = None
    datePassation: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Alias de compatibilité avec les DTO historiques.
# ---------------------------------------------------------------------------
QCMGenerateRequest = QCMCreateRequest
QCMSubmitAnswersRequest = QCMEvaluationRequest
QCMResultResponse = QCMEvaluationResponse
ReponseDTO = ReponseOption
