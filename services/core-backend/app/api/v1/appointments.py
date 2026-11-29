"""Rendez-vous d'entretien : créneaux dérivés du planning réellement persisté.

Aucun horaire n'est généré côté serveur : seules les dates présentes dans
``rendez_vous`` (``date_proposee``, ``dateHeure``, ``date_confirmee``) sont
exposées. La disponibilité est calculée par absence de réservation confirmée
pour le même enseignant au même instant. Sans donnée persistée, la liste est
explicitement vide.
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.api.deps import AuthenticatedEntity, get_current_entity, require_roles
from app.core.casbin_enforcer import verify_teacher_assignment
from app.core.exceptions import (
    CandidateNotFoundException,
    SlotUnavailableException,
    SmartCampusException,
)
from app.db.base import get_db
from app.db.models import (
    Avis,
    Candidat,
    DossierStatus,
    Enseignant,
    Entretien,
    Preinscription,
    RendezVous,
    StatutRDV,
    satutEntretien,
)
from app.schemas.appointment import (
    AppointmentCreate,
    AppointmentOutcomeRequest,
    AppointmentResponse,
    SlotResponse,
)

router = APIRouter(prefix="/appointments", tags=["Rendez-vous & Entretiens"])


def _rendez_vous_dto(rdv: RendezVous) -> AppointmentResponse:
    """Projection d'une ligne réellement persistée de ``rendez_vous``."""
    return AppointmentResponse(
        id=rdv.id,
        candidat_id=rdv.candidat_id,
        enseignant_id=rdv.enseignant_id,
        dateHeure=rdv.dateHeure,
        date_confirmee=rdv.date_confirmee,
        statut=rdv.statut,
        salleOuLien=rdv.salleOuLien,
        decision_finale=rdv.decision_finale,
        created_at=rdv.created_at,
    )


def _cle_tri(dateheure: datetime, enseignant_id: int) -> Tuple[str, str, int]:
    """Tri déterministe supportant datetimes conscience ou non du fuseau."""
    return (dateheure.date().isoformat(), dateheure.strftime("%H:%M"), enseignant_id)


@router.get("/slots", response_model=List[SlotResponse], summary="Consulter les créneaux proposés/réservés (source : rendez_vous)")
async def get_available_slots(
    enseignant_id: Optional[int] = None,
    entity: AuthenticatedEntity = Depends(require_roles("C", "E")),
    db: AsyncSession = Depends(get_db),
):
    """Renvoie les seuls créneaux présents en base, avec leur disponibilité réelle.

    ``enseignant_id`` est l'identifiant de la table ``enseignants`` (utilisé
    aussi par ``POST /appointments``), pas l'identifiant utilisateur.
    """
    stmt = (
        select(RendezVous)
        .options(
            selectinload(RendezVous.enseignant).selectinload(Enseignant.utilisateur)
        )
        .order_by(RendezVous.dateHeure)
    )
    if enseignant_id is not None:
        stmt = stmt.where(RendezVous.enseignant_id == enseignant_id)

    rdvs = (await db.execute(stmt)).scalars().all()
    if not rdvs:
        # Aucun créneau réel : on ne fabrique pas d'horaire.
        return []

    occupes: set[Tuple[int, datetime]] = set()
    proposes: Dict[Tuple[int, datetime], RendezVous] = {}
    for rdv in rdvs:
        if rdv.statut == StatutRDV.Annule:
            continue
        if rdv.dateHeure is not None:
            occupes.add((rdv.enseignant_id, rdv.dateHeure))
        if rdv.date_confirmee is not None:
            occupes.add((rdv.enseignant_id, rdv.date_confirmee))
        if rdv.date_proposee is not None:
            proposes.setdefault((rdv.enseignant_id, rdv.date_proposee), rdv)

    slots: Dict[Tuple[int, datetime], SlotResponse] = {}
    for cle in sorted(set(occupes) | set(proposes), key=lambda k: _cle_tri(k[1], k[0])):
        teacher_id, dateheure = cle
        rdv_source = proposes.get(cle) or next(
            (r for r in rdvs if r.enseignant_id == teacher_id and r.dateHeure == dateheure),
            None,
        )
        if rdv_source is None or rdv_source.enseignant is None:
            continue
        utilisateur = rdv_source.enseignant.utilisateur
        if utilisateur is None:
            continue
        slots[cle] = SlotResponse(
            enseignant_id=teacher_id,
            enseignant_nom=f"{utilisateur.prenom} {utilisateur.nom}".strip(),
            date=dateheure.date(),
            heure=dateheure.strftime("%H:%M"),
            disponible=cle not in occupes,
            salle_ou_lien=rdv_source.salleOuLien or "",
        )
    return list(slots.values())


@router.post("", response_model=AppointmentResponse, summary="Réserver un rendez-vous d'entretien")
async def create_appointment(
    req: AppointmentCreate,
    entity: AuthenticatedEntity = Depends(require_roles("C", "E", "R")),
    db: AsyncSession = Depends(get_db),
):
    """Crée un rendez-vous réel et refuse un créneau déjà occupé."""
    if entity.role == "C":
        candidat = (
            await db.execute(select(Candidat).where(Candidat.utilisateur_id == entity.user_id))
        ).scalar_one_or_none()
    else:
        if not req.preinscription_id:
            raise SmartCampusException(
                422,
                "RDV_001",
                "preinscription_id est requis pour un enseignant ou un responsable",
                [{"field": "preinscription_id"}],
            )
        preinscription = (
            await db.execute(
                select(Preinscription).where(Preinscription.id == req.preinscription_id)
            )
        ).scalar_one_or_none()
        if preinscription is None:
            raise SmartCampusException(404, "PREINSCRIPTION_001", "Préinscription introuvable")
        candidat = (
            await db.execute(select(Candidat).where(Candidat.id == preinscription.candidat_id))
        ).scalar_one_or_none()
    if candidat is None:
        raise CandidateNotFoundException()

    enseignant = (
        await db.execute(select(Enseignant).where(Enseignant.id == req.enseignant_id))
    ).scalar_one_or_none()
    if enseignant is None:
        raise SmartCampusException(404, "RDV_002", "Enseignant introuvable")

    if entity.role == "E":
        verify_teacher_assignment(entity.user_id, candidat.enseignant_affecte_id)
        if enseignant.utilisateur_id != entity.user_id:
            raise SmartCampusException(403, "RDV_003", "Un enseignant ne peut réserver que son propre créneau")

    conflit = (
        await db.execute(
            select(RendezVous).where(
                RendezVous.dateHeure == req.date_heure,
                RendezVous.statut != StatutRDV.Annule,
            )
        )
    ).scalars().all()
    if any(
        r.enseignant_id == req.enseignant_id or r.candidat_id == candidat.id for r in conflit
    ):
        raise SlotUnavailableException()

    rdv = RendezVous(
        candidat_id=candidat.id,
        enseignant_id=req.enseignant_id,
        preinscription_id=req.preinscription_id,
        dateHeure=req.date_heure,
        date_confirmee=req.date_heure,
        statut=StatutRDV.confirme,
    )
    db.add(rdv)
    candidat.statut_dossier = DossierStatus.ENTRETIEN_PLANIFIE

    await db.commit()
    await db.refresh(rdv)
    return AppointmentResponse(
        id=rdv.id,
        candidat_id=rdv.candidat_id,
        enseignant_id=rdv.enseignant_id,
        dateHeure=rdv.dateHeure,
        date_confirmee=rdv.date_confirmee,
        statut=rdv.statut,
        salleOuLien=rdv.salleOuLien,
        decision_finale=rdv.decision_finale,
        created_at=rdv.created_at,
    )


@router.get("/me", response_model=List[AppointmentResponse], summary="Mes rendez-vous (Candidat connecté)")
async def get_my_appointments(
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db),
):
    candidat = (
        await db.execute(select(Candidat).where(Candidat.utilisateur_id == entity.user_id))
    ).scalar_one_or_none()
    if candidat is None:
        raise CandidateNotFoundException()

    stmt = (
        select(RendezVous)
        .where(RendezVous.candidat_id == candidat.id)
        .options(selectinload(RendezVous.entretien))
        .order_by(RendezVous.dateHeure)
    )
    rdvs = (await db.execute(stmt)).scalars().all()
    return [_rendez_vous_dto(rdv) for rdv in rdvs]


@router.get("/teacher", response_model=List[AppointmentResponse], summary="Rendez-vous persistés de l'enseignant connecté")
async def get_teacher_appointments(
    entity: AuthenticatedEntity = Depends(require_roles("E", "R")),
    db: AsyncSession = Depends(get_db),
):
    """Renvoie les seules lignes ``rendez_vous`` de l'enseignant authentifié.

    Le responsable dispose du périmètre global. Aucun créneau n'est généré et
    aucune ligne n'est fabriquée : une liste vide signifie l'absence de RDV
    persisté.
    """
    stmt = select(RendezVous).options(selectinload(RendezVous.entretien)).order_by(RendezVous.dateHeure)
    if entity.role == "E":
        enseignant = (
            await db.execute(
                select(Enseignant).where(Enseignant.utilisateur_id == entity.user_id)
            )
        ).scalar_one_or_none()
        if enseignant is None:
            return []
        stmt = stmt.where(RendezVous.enseignant_id == enseignant.id)

    rdvs = (await db.execute(stmt)).scalars().all()
    return [_rendez_vous_dto(rdv) for rdv in rdvs]


@router.post("/{rdv_id}/outcome", summary="Saisir le résultat de l'entretien (Enseignant affecté)")
async def submit_interview_outcome(
    rdv_id: int,
    req: AppointmentOutcomeRequest,
    entity: AuthenticatedEntity = Depends(require_roles("E", "R")),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(RendezVous)
        .where(RendezVous.id == rdv_id)
        .options(
            selectinload(RendezVous.candidat),
            selectinload(RendezVous.entretien),
        )
    )
    rdv = (await db.execute(stmt)).scalar_one_or_none()
    if rdv is None:
        raise SmartCampusException(404, "APPOINTMENT_002", "Rendez-vous introuvable")

    if entity.role == "E":
        verify_teacher_assignment(entity.user_id, rdv.candidat.enseignant_affecte_id)

    if rdv.entretien is None:
        rdv.entretien = Entretien(rendez_vous_id=rdv.id)
        db.add(rdv.entretien)

    avis = req.avis
    if avis is None and req.decision == "admis":
        avis = Avis.Favorable
    elif avis is None and req.decision == "refuse":
        avis = Avis.Defavorable

    rdv.entretien.avisEnseignant = avis
    rdv.entretien.notes = req.notes
    rdv.entretien.orientationFinale = req.orientationFinale
    rdv.entretien.statut = satutEntretien.Termine
    rdv.decision_finale = req.decision

    if req.decision == "admis":
        rdv.candidat.statut_dossier = DossierStatus.INSCRIT
    elif req.decision == "refuse":
        rdv.candidat.statut_dossier = DossierStatus.ABANDONNE
    else:
        rdv.candidat.statut_dossier = DossierStatus.ENTRETIEN_REALISE

    await db.commit()
    return {
        "status": "success",
        "message": "Résultat de l'entretien enregistré avec succès",
        "nouveau_statut_candidat": rdv.candidat.statut_dossier,
    }
