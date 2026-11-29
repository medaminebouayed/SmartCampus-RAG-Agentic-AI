"""Logique métier des dossiers candidats et de l'automaton de statuts.

Chaîne imposée par le DOCX (section 3.2) ::

    EXPLORATION → PROFIL_ENRICHI → PREINSCRIT → QCM_FAIT
                → ENTRETIEN_PLANIFIE → ENTRETIEN_REALISE → INSCRIT / ABANDONNE

Une transition interdite renvoie ``CANDIDATE_001`` (409). Le contrôle
d'affectation enseignant renvoie ``CANDIDATE_003`` (403).
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.deps import AuthenticatedEntity
from app.core.casbin_enforcer import verifier_affectation
from app.core.crypto import dechiffrer, chiffrer
from app.core.exceptions import (
    AccessForbiddenException,
    CandidateNotFoundException,
    InvalidStateTransitionException,
)
from app.db.models import Candidat, DossierStatus, Utilisateur

TRANSITIONS_AUTORISEES: Dict[DossierStatus, set] = {
    DossierStatus.EXPLORATION: {DossierStatus.PROFIL_ENRICHI, DossierStatus.ABANDONNE},
    DossierStatus.PROFIL_ENRICHI: {DossierStatus.PREINSCRIT, DossierStatus.ABANDONNE},
    DossierStatus.PREINSCRIT: {DossierStatus.QCM_FAIT, DossierStatus.ABANDONNE},
    DossierStatus.QCM_FAIT: {DossierStatus.ENTRETIEN_PLANIFIE, DossierStatus.ABANDONNE},
    DossierStatus.ENTRETIEN_PLANIFIE: {DossierStatus.ENTRETIEN_REALISE, DossierStatus.ABANDONNE},
    DossierStatus.ENTRETIEN_REALISE: {DossierStatus.INSCRIT, DossierStatus.ABANDONNE},
    DossierStatus.INSCRIT: set(),
    DossierStatus.ABANDONNE: set(),
}


async def recuperer_candidat(db: AsyncSession, candidat_id: int) -> Candidat:
    """Charge un dossier avec son utilisateur, ou lève CANDIDATE_004."""
    candidat = (
        await db.execute(
            select(Candidat)
            .where(Candidat.id == candidat_id)
            .options(selectinload(Candidat.utilisateur))
        )
    ).scalar_one_or_none()
    if candidat is None:
        raise CandidateNotFoundException()
    return candidat


async def recuperer_candidat_utilisateur(db: AsyncSession, utilisateur_id: int) -> Candidat:
    """Récupère le dossier candidat attaché à un compte utilisateur."""
    candidat = (
        await db.execute(
            select(Candidat)
            .where(Candidat.utilisateur_id == utilisateur_id)
            .options(selectinload(Candidat.utilisateur))
        )
    ).scalar_one_or_none()
    if candidat is None:
        raise CandidateNotFoundException("Profil candidat introuvable")
    return candidat


def changer_statut(candidat: Candidat, nouveau: DossierStatus) -> None:
    """Valide puis applique une transition de statut (409 si interdite)."""
    actuel = candidat.statut_dossier
    if actuel == nouveau:
        return
    if nouveau not in TRANSITIONS_AUTORISEES.get(actuel, set()):
        raise InvalidStateTransitionException(
            f"CANDIDATE_001 : transition {actuel.value} → {nouveau.value} interdite"
        )
    candidat.statut_dossier = nouveau


def peut_avancer_statut(candidat: Candidat, nouveau: DossierStatus) -> bool:
    """Indique si une transition est autorisée (utilisé par les APIs internes)."""
    return candidat.statut_dossier == nouveau or nouveau in TRANSITIONS_AUTORISEES.get(
        candidat.statut_dossier, set()
    )


def verifier_acces(entity: AuthenticatedEntity, candidat: Candidat) -> None:
    """Contrôle le périmètre : proprio pour C, affecté pour E, global pour R."""
    if entity.role == "R":
        return
    if entity.role == "C":
        if candidat.utilisateur_id != entity.user_id:
            raise AccessForbiddenException("AUTH_003 : ce dossier ne vous appartient pas")
        return
    if entity.role == "E":
        verifier_affectation(entity.user_id, candidat.enseignant_affecte_id)
        return
    raise AccessForbiddenException("AUTH_003 : rôle non autorisé sur ce dossier")


def serialiser_candidat(candidat: Candidat) -> Dict[str, Any]:
    """Serialize un dossier en DTO (champs sensibles déchiffrés à la lecture)."""
    utilisateur: Utilisateur = candidat.utilisateur
    return {
        "id": candidat.id,
        "utilisateur_id": utilisateur.id,
        "nom": utilisateur.nom,
        "prenom": utilisateur.prenom,
        "email": utilisateur.email,
        "telephone": dechiffrer(utilisateur.telephone),
        "universite": candidat.universite,
        "statut_dossier": candidat.statut_dossier,
        "enseignant_affecte_id": candidat.enseignant_affecte_id,
        "CIN": dechiffrer(candidat.CIN),
        "passport": dechiffrer(candidat.passport),
        "pays": candidat.pays,
        "dateNaissance": candidat.dateNaissance,
        "sexe": candidat.sexe,
        "adresse": dechiffrer(candidat.adresse),
        "consent_ip": candidat.consent_ip,
        "consent_at": candidat.consent_at,
        "created_at": utilisateur.created_at,
        "updated_at": utilisateur.updated_at,
    }


def chiffrer_champs_sensibles(valeurs: Dict[str, Any]) -> Dict[str, Any]:
    """Chiffre les champs personnels avant écriture en base."""
    champs = ("CIN", "passport", "adresse", "telephone")
    return {
        cle: (chiffrer(valeur) if cle in champs and valeur is not None else valeur)
        for cle, valeur in valeurs.items()
    }


def enregistrer_consentement(
    candidat: Candidat, ip: Optional[str], version: str = "RGPD-2026-11"
) -> None:
    """Enregistre le consentement explicite (IP + timestamp) sur le dossier."""
    candidat.consent_ip = ip
    candidat.consent_at = datetime.now(timezone.utc)
    candidat.consent_version = version


def liste_statuts() -> List[str]:
    """Renvoie la chaîne complète des statuts (utile aux DTO d'aide)."""
    return [statut.value for statut in DossierStatus]
