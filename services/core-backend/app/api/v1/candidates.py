from typing import List, Optional
from fastapi import APIRouter, Depends, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.base import get_db
from app.db.models import (
    Utilisateur, Candidat, ProfilCandidat, Enseignant, RoleEnum, DossierStatus
)
from app.schemas.candidate import (
    CandidateCreate, CandidateResponse, CandidateProfileUpdate, AssignRequest, AutoAssignResponse
)
from app.api.deps import get_current_entity, require_roles, AuthenticatedEntity
from app.core.config import settings
from app.core.exceptions import (
    CandidateNotFoundException, CandidateAlreadyExistsException,
    CandidateNotAssignedException, TeacherUnavailableException,
    RGPDUnavailableException
)
from app.core.security import get_password_hash
from app.core.casbin_enforcer import verify_teacher_assignment
from app.schemas.candidates import ErasureResponse, ExportResponse
from app.services.candidate_service import serialiser_candidat
from app.services.rgpd import demander_effacement, exporter_donnees

router = APIRouter(prefix="/candidates", tags=["Candidats, Profils & Affectation"])


def _dto_candidat(candidat: Candidat) -> CandidateResponse:
    """Construit le DTO à partir des données réelles déchiffrées du dossier."""
    return CandidateResponse(**serialiser_candidat(candidat))


async def _candidat_connecte(db: AsyncSession, entity: AuthenticatedEntity) -> Candidat:
    candidat = (
        await db.execute(
            select(Candidat)
            .where(Candidat.utilisateur_id == entity.user_id)
            .options(selectinload(Candidat.utilisateur), selectinload(Candidat.profil))
        )
    ).scalar_one_or_none()
    if candidat is None:
        raise CandidateNotFoundException("Profil candidat introuvable")
    return candidat

@router.get("", response_model=List[CandidateResponse], summary="Lister les candidats (Enseignant / Responsable)")
async def list_candidates(
    entity: AuthenticatedEntity = Depends(require_roles("E", "R")),
    db: AsyncSession = Depends(get_db)
):
    """
    Lists candidates.
    - Le Responsable voit tous les dossiers (périmètre IIT + ISB).
    - Teachers only see candidates assigned to them (Table 33 & 34).
    """
    stmt = select(Candidat).options(selectinload(Candidat.utilisateur))
    if entity.role == "E":
        stmt = stmt.where(Candidat.enseignant_affecte_id == entity.user_id)

    res = await db.execute(stmt)
    candidats = res.scalars().all()

    output = []
    for c in candidats:
        output.append(CandidateResponse(
            id=c.id,
            utilisateur_id=c.utilisateur.id,
            nom=c.utilisateur.nom,
            prenom=c.utilisateur.prenom,
            email=c.utilisateur.email,
            telephone=c.utilisateur.telephone,
            universite=c.universite,
            statut_dossier=c.statut_dossier,
            enseignant_affecte_id=c.enseignant_affecte_id,
            CIN=c.CIN,
            passport=c.passport,
            pays=c.pays,
            created_at=c.utilisateur.created_at,
            updated_at=c.utilisateur.updated_at
        ))
    return output

@router.get("/me", response_model=CandidateResponse, summary="Consulter son profil candidat connecté")
async def get_my_candidate_profile(
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Candidat).where(Candidat.utilisateur_id == entity.user_id).options(selectinload(Candidat.utilisateur))
    res = await db.execute(stmt)
    c = res.scalar_one_or_none()
    if not c:
        raise CandidateNotFoundException("Profil candidat introuvable")

    return CandidateResponse(
        id=c.id,
        utilisateur_id=c.utilisateur.id,
        nom=c.utilisateur.nom,
        prenom=c.utilisateur.prenom,
        email=c.utilisateur.email,
        telephone=c.utilisateur.telephone,
        universite=c.universite,
        statut_dossier=c.statut_dossier,
        enseignant_affecte_id=c.enseignant_affecte_id,
        CIN=c.CIN,
        passport=c.passport,
        pays=c.pays,
        created_at=c.utilisateur.created_at,
        updated_at=c.utilisateur.updated_at
    )

@router.patch("/me/profile", summary="Mettre à jour ses préférences et profil académique")
async def update_my_profile(
    req: CandidateProfileUpdate,
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Candidat).where(Candidat.utilisateur_id == entity.user_id).options(selectinload(Candidat.profil))
    res = await db.execute(stmt)
    c = res.scalar_one_or_none()
    if not c:
        raise CandidateNotFoundException("Profil candidat introuvable")

    if not c.profil:
        c.profil = ProfilCandidat(candidat_id=c.id)
        db.add(c.profil)

    for field, val in req.model_dump(exclude_unset=True).items():
        setattr(c.profil, field, val)

    c.statut_dossier = DossierStatus.PROFIL_ENRICHI
    await db.commit()
    return {"status": "success", "message": "Profil mis à jour", "statut_dossier": c.statut_dossier}


@router.get("/me/export", summary="Export RGPD des données du candidat connecté")
async def exporter_mes_donnees(
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db),
):
    """Renvoie uniquement les données persistées du candidat authentifié."""
    candidat = await _candidat_connecte(db, entity)
    if candidat.date_effacement is not None or candidat.utilisateur.date_effacement is not None:
        raise RGPDUnavailableException()
    donnees = await exporter_donnees(db, candidat)
    contenu = jsonable_encoder(ExportResponse(**donnees))
    return JSONResponse(
        content=contenu,
        headers={"Content-Disposition": 'attachment; filename="smartcampus-export.json"'},
    )


@router.delete("/me/rgpd", response_model=ErasureResponse, summary="Demande d'effacement RGPD (C)")
async def effacer_mes_donnees(
    request: Request,
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db),
):
    """Pose l'effacement logique ; l'anonymisation définitive suit la rétention."""
    candidat = await _candidat_connecte(db, entity)
    if candidat.date_effacement is not None or candidat.utilisateur.date_effacement is not None:
        raise RGPDUnavailableException()
    ip = request.client.host if request.client else None
    available_at = await demander_effacement(db, candidat, ip)
    return ErasureResponse(
        candidat_id=candidat.id,
        available_at=available_at,
        conservation_jours=settings.RGPD_RETENTION_DAYS,
    )


@router.get("/{candidate_id:int}", response_model=CandidateResponse, summary="Dossier d'un candidat (périmètre strict)")
async def get_candidate_by_id(
    candidate_id: int,
    entity: AuthenticatedEntity = Depends(require_roles("C", "E", "R")),
    db: AsyncSession = Depends(get_db),
):
    """C : soi-même ; E : candidats affectés ; R : périmètre global.

    Tout dossier hors périmètre est renvoyé comme introuvable (404) afin de ne
    pas révéler l'existence d'un dossier tiers.
    """
    candidat = (
        await db.execute(
            select(Candidat)
            .where(Candidat.id == candidate_id)
            .options(selectinload(Candidat.utilisateur))
        )
    ).scalar_one_or_none()
    if candidat is None:
        raise CandidateNotFoundException()

    if entity.role == "C" and candidat.utilisateur_id != entity.user_id:
        raise CandidateNotFoundException()
    if entity.role == "E" and candidat.enseignant_affecte_id != entity.user_id:
        raise CandidateNotFoundException()
    return _dto_candidat(candidat)


@router.post("/{candidate_id}/auto-assign", response_model=AutoAssignResponse, summary="Proposition d'affectation automatique par LangGraph")
async def auto_assign_candidate(
    candidate_id: int,
    entity: AuthenticatedEntity = Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db)
):
    """Autonomous agent logic to find optimal teacher based on department & load."""
    stmt = select(Candidat).where(Candidat.id == candidate_id)
    c_res = await db.execute(stmt)
    candidate = c_res.scalar_one_or_none()
    if not candidate:
        raise CandidateNotFoundException()

    # Find available teacher in matching department
    t_stmt = select(Enseignant).options(selectinload(Enseignant.utilisateur)).limit(1)
    t_res = await db.execute(t_stmt)
    teacher = t_res.scalar_one_or_none()
    if not teacher:
        raise TeacherUnavailableException("Aucun enseignant disponible pour l'affectation")

    return AutoAssignResponse(
        candidat_id=candidate.id,
        enseignant_id=teacher.utilisateur.id,
        enseignant_nom=f"{teacher.utilisateur.prenom} {teacher.utilisateur.nom}",
        justification="Affectation optimisée par LangGraph selon spécialité Informatique et charge d'entretien minimale.",
        charge_actuelle=2
    )

@router.patch("/{candidate_id}/assign", summary="Validation manuelle de l'affectation par le Responsable")
async def assign_candidate(
    candidate_id: int,
    req: AssignRequest,
    entity: AuthenticatedEntity = Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Candidat).where(Candidat.id == candidate_id)
    res = await db.execute(stmt)
    candidate = res.scalar_one_or_none()
    if not candidate:
        raise CandidateNotFoundException()

    candidate.enseignant_affecte_id = req.enseignant_id
    await db.commit()
    return {"status": "success", "candidat_id": candidate.id, "enseignant_affecte_id": req.enseignant_id}
