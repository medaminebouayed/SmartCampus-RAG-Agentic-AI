"""Conformité RGPD / loi tunisienne n°2004-63.

* portabilité : ``exporter_donnees`` renvoie profil, conversations, messages,
  QCM, recommandations, préinscriptions et rendez-vous ;
* effacement : ``demander_effacement`` pose un effacement logique et renvoie
  451 tant que le délai de conservation (30 jours) n'est pas écoulé ;
* ``executer_retention`` anonymise définitivement les données après 30 jours
  et supprime les conversations (job prêt à être planifié par un cron) ;
* ``anonymiser`` remplace les identifiants par des jetons non réversibles.
"""

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.crypto import dechiffrer
from app.core.logging import journaliser
from app.db.models import (
    AuditLog,
    Candidat,
    Conversation,
    DossierStatus,
    Message,
    Preinscription,
    QCM,
    RendezVous,
    Recommandation,
    Utilisateur,
)


def anonymiser(valeur: Optional[str], prefixe: str = "anonyme") -> Optional[str]:
    """Remplace une donnée personnelle par un jeton irréversible."""
    if not valeur:
        return None
    return f"{prefixe}_{hashlib.sha256(valeur.encode('utf-8')).hexdigest()[:16]}"


def _serialiser_modele(objet: Any, champs: List[str]) -> Dict[str, Any]:
    """Extrait les champs demandés d'un objet ORM en valeurs JSON sûres."""
    resultat = {}
    for champ in champs:
        valeur = getattr(objet, champ, None)
        if hasattr(valeur, "value"):
            valeur = valeur.value
        resultat[champ] = valeur
    return resultat


async def exporter_donnees(db: AsyncSession, candidat: Candidat) -> Dict[str, Any]:
    """Construit l'export JSON complet du dossier d'un candidat."""
    utilisateur: Utilisateur = candidat.utilisateur
    profil = candidat.profil
    conversations = (
        await db.execute(
            select(Conversation)
            .where(Conversation.candidat_id == candidat.id)
            .options(selectinload(Conversation.messages))
        )
    ).scalars().all()
    qcms = (await db.execute(select(QCM).where(QCM.candidat_id == candidat.id))).scalars().all()
    rdvs = (await db.execute(select(RendezVous).where(RendezVous.candidat_id == candidat.id))).scalars().all()
    preinscriptions = (
        await db.execute(select(Preinscription).where(Preinscription.candidat_id == candidat.id))
    ).scalars().all()
    recommandations = (
        await db.execute(select(Recommandation).where(Recommandation.candidat_id == candidat.id))
    ).scalars().all()
    return {
        "export_generated_at": datetime.now(timezone.utc).isoformat(),
        "candidat": {
            "id": candidat.id,
            "nom": utilisateur.nom,
            "prenom": utilisateur.prenom,
            "email": utilisateur.email,
            "telephone": dechiffrer(utilisateur.telephone),
            "CIN": dechiffrer(candidat.CIN),
            "passport": dechiffrer(candidat.passport),
            "adresse": dechiffrer(candidat.adresse),
            "dateNaissance": candidat.dateNaissance.isoformat() if candidat.dateNaissance else None,
            "statut_dossier": candidat.statut_dossier.value,
            "consent_at": candidat.consent_at.isoformat() if candidat.consent_at else None,
            "consent_ip": candidat.consent_ip,
        },
        "profil": _serialiser_modele(profil, [
            "dernierDiplomeObtenu", "anneeObtention", "diplomeSouhaite", "niveau", "cours",
            "specialites", "interets", "matieres_preferees", "objectif_professionnel", "contraintes",
        ]) if profil else {},
        "conversations": [
            {
                "id": conv.id,
                "titre": conv.titre,
                "language_detected": conv.language_detected,
                "memory_summary": conv.memory_summary or {},
                "messages": [
                    _serialiser_modele(msg, [
                        "id", "role", "contenu", "language_detected", "sources",
                        "metadata_json", "dateEnvoi",
                    ])
                    for msg in conv.messages
                ],
            }
            for conv in conversations
        ],
        "qcm": [_serialiser_modele(qcm, ["id", "score", "niveau", "datePassation"]) for qcm in qcms],
        "rendez_vous": [
            _serialiser_modele(rdv, ["id", "dateHeure", "statut", "salleOuLien", "decision_finale"])
            for rdv in rdvs
        ],
        "preinscriptions": [
            _serialiser_modele(pre, ["id", "formation_id", "statut", "dateCreation", "consent_at"])
            for pre in preinscriptions
        ],
        "recommandations": [
            _serialiser_modele(rec, ["id", "formation_id", "scoreCompatibilite", "statut", "justification"])
            for rec in recommandations
        ],
    }


async def demander_effacement(
    db: AsyncSession, candidat: Candidat, adresse_ip: Optional[str] = None
) -> datetime:
    """Demande l'effacement : conservation légale de 30 jours avant suppression."""
    maintenant = datetime.now(timezone.utc)
    candidat.date_effacement = maintenant
    candidat.utilisateur.date_effacement = maintenant
    candidat.utilisateur.is_active = False
    db.add(AuditLog(
        acteur_role="C",
        acteur_utilisateur_id=candidat.utilisateur_id,
        action="rgpd_demande_effacement",
        cible_type="candidat",
        cible_id=str(candidat.id),
        ip=adresse_ip,
        detail={"conservation_jours": settings.RGPD_RETENTION_DAYS},
    ))
    await db.flush()
    return maintenant + timedelta(days=settings.RGPD_RETENTION_DAYS)


async def executer_retention(db: AsyncSession) -> Dict[str, int]:
    """Job de rétention : anonymise après 30 jours et supprime les conversations."""
    limite = datetime.now(timezone.utc) - timedelta(days=settings.RGPD_RETENTION_DAYS)
    candidats = (
        await db.execute(
            select(Candidat).where(Candidat.date_effacement.is_not(None), Candidat.date_effacement <= limite)
        )
    ).scalars().all()
    anonymises = 0
    conversations_supprimees = 0
    for candidat in candidats:
        if candidat.anonymized_at is not None:
            continue
        utilisateur = candidat.utilisateur
        utilisateur.nom = anonymiser(utilisateur.nom, "nom")
        utilisateur.prenom = anonymiser(utilisateur.prenom, "prenom")
        utilisateur.email = f"{anonymiser(utilisateur.email, 'compte')}@anonyme.invalid"
        utilisateur.telephone = None
        candidat.CIN = None
        candidat.passport = None
        candidat.adresse = None
        candidat.anonymized_at = datetime.now(timezone.utc)
        candidat.statut_dossier = DossierStatus.ABANDONNE
        conversations = (
            await db.execute(select(Conversation).where(Conversation.candidat_id == candidat.id))
        ).scalars().all()
        for conversation in conversations:
            await db.delete(conversation)
            conversations_supprimees += 1
        db.add(AuditLog(
            acteur_role="R",
            action="rgpd_anonymisation_effective",
            cible_type="candidat",
            cible_id=str(candidat.id),
            detail={"conversations_supprimees": len(conversations)},
        ))
        anonymises += 1
    await db.flush()
    journaliser(logging.INFO, "job_retention_rgpd_termine", anonymises=anonymises,
                conversations_supprimees=conversations_supprimees)
    return {"anonymises": anonymises, "conversations_supprimees": conversations_supprimees}
