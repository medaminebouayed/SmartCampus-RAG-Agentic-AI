"""DTOs des dossiers candidats, préinscriptions et automaton (DOCX §3.2/§5.2)."""

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.db.models import (
    Cours,
    Diplome,
    DiplomeSouhaite,
    DossierStatus,
    Niveau,
    Sexe,
    Source,
    StatutPreinscription,
    Universite,
)


class ProfilCreateRequest(BaseModel):
    """Enrichissement du profil (fait passer EXPLORATION → PROFIL_ENRICHI)."""

    model_config = ConfigDict(extra="forbid")

    dernierDiplomeObtenu: Optional[Diplome] = None
    anneeObtention: Optional[str] = Field(None, max_length=10)
    diplomeSouhaite: Optional[DiplomeSouhaite] = None
    niveau: Optional[Niveau] = None
    cours: Optional[Cours] = Cours.cours_de_jour
    sourceConnaissanceUniversite: Optional[Source] = None
    specialites: List[str] = Field(default_factory=list)
    interets: List[str] = Field(default_factory=list)
    matieres_preferees: List[str] = Field(default_factory=list)
    objectif_professionnel: Optional[str] = None
    contraintes: Optional[str] = None


class CandidateCreateRequest(BaseModel):
    """Création d'un dossier par le Responsable, ou conversion OTP."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    nom: str = Field(..., min_length=1, max_length=100)
    prenom: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=8, max_length=72)
    telephone: Optional[str] = Field(None, max_length=50)
    CIN: Optional[str] = Field(None, max_length=100)
    passport: Optional[str] = Field(None, max_length=100)
    adresse: Optional[str] = Field(None, max_length=300)
    pays: str = "Tunisie"
    dateNaissance: Optional[date] = None
    sexe: Optional[Sexe] = None
    universite: Universite = Universite.IIT
    consentement: bool = Field(False, description="Case RGPD obligatoire pour toute donnée sensible")


class CandidateUpdateRequest(BaseModel):
    """Mise à jour partielle ``PATCH /candidates/{id}``."""

    model_config = ConfigDict(extra="forbid")

    telephone: Optional[str] = Field(None, max_length=50)
    CIN: Optional[str] = Field(None, max_length=100)
    passport: Optional[str] = Field(None, max_length=100)
    adresse: Optional[str] = Field(None, max_length=300)
    pays: Optional[str] = Field(None, max_length=100)
    dateNaissance: Optional[date] = None
    sexe: Optional[Sexe] = None
    universite: Optional[Universite] = None


class StatusUpdateRequest(BaseModel):
    """Changement de statut contrôlé par l'automaton (409 CANDIDATE_001)."""

    model_config = ConfigDict(extra="forbid")

    statut: DossierStatus
    motif: Optional[str] = Field(None, max_length=500)


class AssignmentRequest(BaseModel):
    """Affectation d'un candidat à un enseignant (R uniquement)."""

    model_config = ConfigDict(extra="forbid")

    enseignant_utilisateur_id: int = Field(..., gt=0)


class CandidateResponse(BaseModel):
    """DTO principal du dossier candidat."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    utilisateur_id: int
    nom: str
    prenom: str
    email: EmailStr
    telephone: Optional[str] = None
    universite: Universite
    statut_dossier: DossierStatus
    enseignant_affecte_id: Optional[int] = None
    CIN: Optional[str] = None
    passport: Optional[str] = None
    pays: Optional[str] = None
    dateNaissance: Optional[date] = None
    sexe: Optional[Sexe] = None
    adresse: Optional[str] = None
    consent_ip: Optional[str] = None
    consent_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class CandidateSummaryResponse(BaseModel):
    """Synthèse affichée à l'enseignant avant l'entretien ``GET /{id}/summary``."""

    candidat_id: int
    nom: str
    prenom: str
    email: EmailStr
    statut_dossier: DossierStatus
    profil: Dict[str, Any] = Field(default_factory=dict)
    qcm: Dict[str, Any] = Field(default_factory=dict)
    recommandations: List[Dict[str, Any]] = Field(default_factory=list)
    conversation_memory: Dict[str, Any] = Field(default_factory=dict)


class AssignmentResponse(BaseModel):
    """Résultat d'une affectation ou d'une consultation ``/assignment``."""

    candidat_id: int
    enseignant_utilisateur_id: Optional[int] = None
    enseignant_nom: Optional[str] = None
    statut: str = "affecté"
    date_affectation: Optional[datetime] = None


class PreregistrationCreateRequest(BaseModel):
    """Préinscription V/C : consentement RGPD explicite obligatoire."""

    model_config = ConfigDict(extra="forbid")

    formation_id: int = Field(..., gt=0)
    nom: str = Field(..., min_length=1, max_length=100)
    prenom: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    telephone: Optional[str] = Field(None, max_length=50)
    niveau_etudes: Optional[str] = Field(None, max_length=50)
    etablissement_vise: Optional[str] = Field(None, max_length=50)
    interets: List[str] = Field(default_factory=list)
    projet_etudes: Optional[str] = None
    session_token: Optional[str] = None
    consentement: bool = Field(..., description="Case à cocher RGPD obligatoire")


class PreregistrationUpdateRequest(BaseModel):
    """Mise à jour d'une préinscription par son propriétaire."""

    model_config = ConfigDict(extra="forbid")

    nom: Optional[str] = Field(None, max_length=100)
    prenom: Optional[str] = Field(None, max_length=100)
    telephone: Optional[str] = Field(None, max_length=50)
    niveau_etudes: Optional[str] = Field(None, max_length=50)
    etablissement_vise: Optional[str] = Field(None, max_length=50)
    interets: Optional[List[str]] = None
    projet_etudes: Optional[str] = None


class PreregistrationDecisionRequest(BaseModel):
    """Décision accepté / refusé avec motif obligatoire en cas de refus."""

    model_config = ConfigDict(extra="forbid")

    statut: StatutPreinscription
    motif: Optional[str] = Field(None, max_length=1000)


class PreregistrationResponse(BaseModel):
    """DTO de préinscription (Table 21)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    candidat_id: int
    formation_id: int
    dateCreation: datetime
    statut: StatutPreinscription
    nom: Optional[str] = None
    prenom: Optional[str] = None
    email: Optional[EmailStr] = None
    telephone: Optional[str] = None
    niveau_etudes: Optional[str] = None
    etablissement_vise: Optional[str] = None
    interets: List[str] = Field(default_factory=list)
    projet_etudes: Optional[str] = None
    consentement: bool = False
    consent_at: Optional[datetime] = None
    motif_decision: Optional[str] = None
    decision_at: Optional[datetime] = None


class ExportResponse(BaseModel):
    """Export RGPD au format JSON (portabilité)."""

    export_generated_at: str
    candidat: Dict[str, Any]
    profil: Dict[str, Any] = Field(default_factory=dict)
    conversations: List[Dict[str, Any]] = Field(default_factory=list)
    qcm: List[Dict[str, Any]] = Field(default_factory=list)
    rendez_vous: List[Dict[str, Any]] = Field(default_factory=list)
    preinscriptions: List[Dict[str, Any]] = Field(default_factory=list)
    recommandations: List[Dict[str, Any]] = Field(default_factory=list)


class ErasureResponse(BaseModel):
    """Réponse à une demande d'effacement (451 pendant la conservation)."""

    candidat_id: int
    code: str = "RGPD_001"
    message: str = "Donnée supprimée pour raison légale (RGPD)"
    available_at: datetime
    conservation_jours: int = 30
