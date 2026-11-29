"""Préinscriptions publiques (V/C) : écriture réelle et consentement explicite.

Le payload du parcours assistant est enrichi côté client avec la formation
choisie dans le catalogue persisté, `consentement` et `consent_version`. Aucune
valeur métier n'est générée ici : la formation, le dossier et les données
déclarées proviennent exclusivement de la base et de la requête.
"""

import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedEntity, require_roles
from app.core.exceptions import (
    AccessForbiddenException,
    CandidateAlreadyExistsException,
    CandidateNotFoundException,
    ConsentementManquantException,
    SmartCampusException,
    UnauthorizedException,
)
from app.core.security import get_password_hash
from app.db.base import get_db
from app.db.models import (
    Candidat,
    DossierStatus,
    Formation,
    Preinscription,
    RoleEnum,
    StatutPreinscription,
    Universite,
    Utilisateur,
    Visiteur,
)
from app.schemas.candidates import PreregistrationResponse

router = APIRouter(prefix="/preinscriptions", tags=["Préinscriptions"])


class PreinscriptionCreate(BaseModel):
    """Contrat strict du parcours « Se pré-inscrire »."""

    model_config = ConfigDict(extra="forbid")

    formation_id: int = Field(..., gt=0, description="Identifiant réel du catalogue")
    nom: str = Field(..., min_length=1, max_length=100)
    prenom: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    telephone: Optional[str] = Field(None, max_length=255)
    niveau_etudes: Optional[str] = Field(None, max_length=50)
    etablissement_vise: Optional[str] = Field(None, max_length=50)
    consentement: Optional[bool] = Field(
        None, description="Case RGPD cochée explicitement (true obligatoire)"
    )
    consent_version: Optional[str] = Field(None, max_length=20)


def _universite_depuis(formation: Formation, declaree: Optional[str]) -> Universite:
    """Utilise l'établissement déclaré s'il est valide, sinon celui de la formation."""
    if declaree in {Universite.IIT.value, Universite.ISB.value}:
        return Universite(declaree)
    return formation.universite


@router.post(
    "", response_model=PreregistrationResponse, summary="Créer une préinscription réelle (V/C)"
)
async def creer_preinscription(
    req: PreinscriptionCreate,
    request: Request,
    entity: AuthenticatedEntity = Depends(require_roles("V", "C", "R")),
    db: AsyncSession = Depends(get_db),
):
    """Persiste une préinscription et refuse les doublons par dossier ou email.

    Un visiteur anonyme doit disposer d'une session réelle ; son dossier est
    créé à partir des champs qu'il a lui-même déclarés (aucune valeur de
    démonstration). Les enseignants n'ont pas accès à cette écriture.
    """
    if entity.role not in {"V", "C"}:
        raise AccessForbiddenException("AUTH_003 : rôle non autorisé pour préinscrire")

    if req.consentement is not True:
        raise ConsentementManquantException()
    version = (req.consent_version or "").strip()
    if not version:
        raise SmartCampusException(
            422,
            "CANDIDATE_002",
            "La version du texte de consentement RGPD est obligatoire",
            [{"field": "consent_version", "issue": "version requise", "value": None}],
        )

    formation = (
        await db.execute(select(Formation).where(Formation.id == req.formation_id))
    ).scalar_one_or_none()
    if formation is None:
        raise SmartCampusException(404, "PREINSCRIPTION_001", "Formation introuvable")

    email = str(req.email).strip().lower()
    maintenant = datetime.now(timezone.utc)
    ip = request.client.host if request.client else None

    if entity.role == "C":
        candidat = (
            await db.execute(select(Candidat).where(Candidat.utilisateur_id == entity.user_id))
        ).scalar_one_or_none()
        if candidat is None:
            raise CandidateNotFoundException("Profil candidat introuvable")
        if email != (entity.email or "").lower():
            raise SmartCampusException(
                422,
                "PREINSCRIPTION_005",
                "L'email déclaré doit correspondre au compte candidat connecté",
                [{"field": "email"}],
            )
        visiteur_id = None
    else:
        if entity.visitor_id is None:
            raise UnauthorizedException("AUTH_001 : session visiteur requise pour préinscrire")
        visiteur = (
            await db.execute(select(Visiteur).where(Visiteur.id == entity.visitor_id))
        ).scalar_one_or_none()
        if visiteur is None:
            raise UnauthorizedException("AUTH_001 : session visiteur introuvable")
        visiteur_id = visiteur.id

        deja_compte = (
            await db.execute(select(Utilisateur.id).where(Utilisateur.email == email))
        ).scalar_one_or_none()
        if deja_compte is not None:
            raise CandidateAlreadyExistsException("Un compte existe déjà avec cet email")

        utilisateur = Utilisateur(
            nom=req.nom,
            prenom=req.prenom,
            email=email,
            motDePasse=get_password_hash(secrets.token_urlsafe(24)),
            role=RoleEnum.C,
            is_active=False,
        )
        db.add(utilisateur)
        await db.flush()
        candidat = Candidat(
            utilisateur_id=utilisateur.id,
            universite=_universite_depuis(formation, req.etablissement_vise),
            statut_dossier=DossierStatus.PREINSCRIT,
            consent_ip=ip,
            consent_at=maintenant,
            consent_version=version,
        )
        db.add(candidat)
        await db.flush()

    doublon = (
        await db.execute(
            select(Preinscription.id)
            .join(Candidat, Preinscription.candidat_id == Candidat.id)
            .join(Utilisateur, Candidat.utilisateur_id == Utilisateur.id)
            .where(
                Preinscription.formation_id == formation.id,
                Preinscription.statut == StatutPreinscription.en_attente,
                or_(Candidat.id == candidat.id, Utilisateur.email == email),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if doublon is not None:
        if entity.role == "V":
            # Évite de laisser un dossier orphelin créé pour un doublon.
            await db.delete(candidat.utilisateur)
        raise SmartCampusException(
            409,
            "PREINSCRIPTION_002",
            "Une préinscription en attente existe déjà pour ce dossier",
            [{"field": "formation_id", "value": formation.id}],
        )

    preinscription = Preinscription(
        candidat_id=candidat.id,
        formation_id=formation.id,
        visiteur_id=visiteur_id,
        nom=req.nom,
        prenom=req.prenom,
        email=email,
        telephone=req.telephone,
        niveau_etudes=req.niveau_etudes,
        etablissement_vise=req.etablissement_vise,
        interets=[],
        consentement=True,
        consent_ip=ip,
        consent_at=maintenant,
        consent_version=version,
        statut=StatutPreinscription.en_attente,
    )
    db.add(preinscription)
    if entity.role == "C":
        candidat.consent_ip = ip
        candidat.consent_at = maintenant
        candidat.consent_version = version
        candidat.statut_dossier = DossierStatus.PREINSCRIT

    await db.commit()
    await db.refresh(preinscription)
    return PreregistrationResponse.model_validate(preinscription)
