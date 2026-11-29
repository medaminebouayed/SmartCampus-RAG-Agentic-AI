"""DTOs des créneaux et rendez-vous d'entretien."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import Avis, DiplomeSouhaite, StatutRDV


class SlotResponse(BaseModel):
    """Créneau libre calculé côté serveur (pas d'invention de disponibilité)."""

    enseignant_id: int
    enseignant_nom: str
    date: date
    heure: str
    disponible: bool = True
    salle_ou_lien: str = "En ligne via Google Meet"


class AppointmentCreateRequest(BaseModel):
    """Réservation d'un créneau (409 APPOINTMENT_001 si déjà pris)."""

    model_config = ConfigDict(extra="forbid")

    enseignant_id: int = Field(..., gt=0)
    date_heure: datetime
    preinscription_id: Optional[int] = None


class AppointmentRescheduleRequest(BaseModel):
    """Report d'un rendez-vous vers un créneau disponible."""

    model_config = ConfigDict(extra="forbid")

    date_heure: datetime


class InterviewDecisionRequest(BaseModel):
    """Décision finale saisie par l'enseignant affecté."""

    model_config = ConfigDict(extra="forbid")

    decision: str = Field(..., pattern="^(admis|refuse|en_attente|complement_demande)$")
    avis: Optional[Avis] = None
    notes: Optional[str] = Field(None, max_length=2000)
    orientationFinale: Optional[DiplomeSouhaite] = None


class AppointmentResponse(BaseModel):
    """DTO rendez-vous."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    candidat_id: int
    enseignant_id: int
    dateHeure: datetime
    date_confirmee: Optional[datetime] = None
    statut: StatutRDV
    salleOuLien: Optional[str] = None
    decision_finale: Optional[str] = None
    created_at: Optional[datetime] = None


class InterviewResponse(BaseModel):
    """Bilan d'entretien (avis, notes, orientation)."""

    rendez_vous_id: int
    avisEnseignant: Optional[Avis] = None
    notes: Optional[str] = None
    orientationFinale: Optional[DiplomeSouhaite] = None
    statut: str
