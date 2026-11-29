from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.base import get_db
from app.db.models import (
    Recommandation, Candidat, Formation, Preinscription, StatutRecommandation,
    StatutPreinscription, DossierStatus
)
from app.schemas.recommendation import (
    RecommendationResponse, RecommendationUpdate, RecommendationRejectRequest
)
from app.api.deps import get_current_entity, require_roles, AuthenticatedEntity
from app.core.exceptions import SmartCampusException, CandidateNotFoundException

router = APIRouter(prefix="/recommendations", tags=["Recommandations de Parcours"])

@router.get("/me", response_model=List[RecommendationResponse], summary="Recommandations du candidat connecté")
async def get_my_recommendations(
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db)
):
    c_stmt = select(Candidat).where(Candidat.utilisateur_id == entity.user_id)
    c_res = await db.execute(c_stmt)
    candidat = c_res.scalar_one_or_none()
    if not candidat:
        raise CandidateNotFoundException()

    stmt = select(Recommandation).where(Recommandation.candidat_id == candidat.id).options(selectinload(Recommandation.formation))
    res = await db.execute(stmt)
    recs = res.scalars().all()

    output = []
    for r in recs:
        output.append(RecommendationResponse(
            id=r.id,
            candidat_id=r.candidat_id,
            formation_id=r.formation_id,
            formation_nom=r.formation.nom if r.formation else None,
            nom=r.nom,
            scoreCompatibilite=r.scoreCompatibilite,
            justification=r.justification,
            dateGeneration=r.dateGeneration,
            statut=r.statut
        ))
    return output

@router.patch("/{rec_id}", response_model=RecommendationResponse, summary="Valider ou ajuster une recommandation (Enseignant / Responsable)")
async def update_recommendation(
    rec_id: int,
    req: RecommendationUpdate,
    entity: AuthenticatedEntity = Depends(require_roles("E", "R")),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Recommandation).where(Recommandation.id == rec_id).options(selectinload(Recommandation.formation))
    res = await db.execute(stmt)
    rec = res.scalar_one_or_none()
    if not rec:
        raise SmartCampusException(404, "REC_001", "Recommandation introuvable")

    rec.statut = req.statut
    if req.justification:
        rec.justification = req.justification
    await db.commit()

    return RecommendationResponse(
        id=rec.id,
        candidat_id=rec.candidat_id,
        formation_id=rec.formation_id,
        formation_nom=rec.formation.nom if rec.formation else None,
        nom=rec.nom,
        scoreCompatibilite=rec.scoreCompatibilite,
        justification=rec.justification,
        dateGeneration=rec.dateGeneration,
        statut=rec.statut
    )

@router.post("/{rec_id}/accept", summary="Accepter une recommandation et déclencher la préinscription")
async def accept_recommendation(
    rec_id: int,
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db)
):
    c_stmt = select(Candidat).where(Candidat.utilisateur_id == entity.user_id)
    c_res = await db.execute(c_stmt)
    candidat = c_res.scalar_one_or_none()

    stmt = select(Recommandation).where(Recommandation.id == rec_id, Recommandation.candidat_id == candidat.id)
    res = await db.execute(stmt)
    rec = res.scalar_one_or_none()
    if not rec:
        raise SmartCampusException(404, "REC_001", "Recommandation introuvable")

    rec.statut = StatutRecommandation.validee
    
    # Auto-generate Preregistration
    preinscr = Preinscription(
        candidat_id=candidat.id,
        formation_id=rec.formation_id,
        statut=StatutPreinscription.en_attente
    )
    db.add(preinscr)
    candidat.statut_dossier = DossierStatus.PREINSCRIT

    await db.commit()
    return {"status": "success", "message": "Recommandation acceptée et préinscription initiée"}

@router.post("/{rec_id}/reject", summary="Rejeter une recommandation avec motif")
async def reject_recommendation(
    rec_id: int,
    req: RecommendationRejectRequest,
    entity: AuthenticatedEntity = Depends(require_roles("C")),
    db: AsyncSession = Depends(get_db)
):
    c_stmt = select(Candidat).where(Candidat.utilisateur_id == entity.user_id)
    c_res = await db.execute(c_stmt)
    candidat = c_res.scalar_one_or_none()

    stmt = select(Recommandation).where(Recommandation.id == rec_id, Recommandation.candidat_id == candidat.id)
    res = await db.execute(stmt)
    rec = res.scalar_one_or_none()
    if not rec:
        raise SmartCampusException(404, "REC_001", "Recommandation introuvable")

    rec.statut = StatutRecommandation.refusee
    rec.justification = f"Rejet candidat: {req.motif}"
    await db.commit()
    return {"status": "success", "message": "Recommandation rejetée. Nouvelle orientation déclenchée."}
