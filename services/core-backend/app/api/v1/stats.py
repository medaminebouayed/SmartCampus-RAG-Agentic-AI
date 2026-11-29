"""Statistiques réelles calculées depuis PostgreSQL (aucune valeur fabriquée)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import case, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import AuthenticatedEntity, require_roles
from app.db.base import get_db
from app.db.models import (
    Candidat,
    Conversation,
    DossierStatus,
    Entretien,
    Formation,
    Preinscription,
    ProfilCandidat,
    QCM,
    RendezVous,
    Universite,
    Visiteur,
    satutEntretien,
)
from app.schemas.stats import (
    FunnelStep,
    StatsFunnelResponse,
    StatsOverviewResponse,
    StatsProgramsResponse,
)

router = APIRouter(prefix="/stats", tags=["Statistiques & Aide à la Décision"])


def _valeur(valeur: Any) -> str:
    return valeur.value if hasattr(valeur, "value") else str(valeur)


@router.get(
    "/overview",
    response_model=StatsOverviewResponse,
    summary="Vue d'ensemble globale de l'entonnoir (Responsable)",
)
async def get_stats_overview(
    entity: AuthenticatedEntity = Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    async def compte(stmt) -> int:
        return (await db.execute(stmt)).scalar() or 0

    return StatsOverviewResponse(
        total_conversations=await compte(select(func.count(Conversation.id))),
        total_candidats=await compte(select(func.count(Candidat.id))),
        total_preinscriptions=await compte(select(func.count(Preinscription.id))),
        total_entretiens_planifies=await compte(select(func.count(RendezVous.id))),
        total_entretiens_realises=await compte(
            select(func.count(Entretien.id)).where(
                Entretien.statut == satutEntretien.Termine
            )
        ),
        total_inscrits=await compte(
            select(func.count(Candidat.id)).where(
                Candidat.statut_dossier == DossierStatus.INSCRIT
            )
        ),
    )


@router.get(
    "/programs",
    response_model=StatsProgramsResponse,
    summary="Formations réellement demandées et comparaison IIT/ISB (Responsable)",
)
async def get_stats_programs(
    entity: AuthenticatedEntity = Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    demandes = await db.execute(
        select(Formation.nom, Formation.universite, func.count(Preinscription.id))
        .join(Preinscription, Preinscription.formation_id == Formation.id)
        .group_by(Formation.id, Formation.nom, Formation.universite)
        .order_by(func.count(Preinscription.id).desc())
    )
    formations = [
        {"formation": nom, "universite": _valeur(universite), "demandes": total}
        for nom, universite, total in demandes.all()
    ]

    repartition = {_valeur(u): 0 for u in Universite}
    for nom, universite, total in demandes.all():
        cle = _valeur(universite)
        repartition[cle] = repartition.get(cle, 0) + total

    return StatsProgramsResponse(
        formations_demandees=formations,
        repartition_iit_isb=repartition,
    )


@router.get(
    "/funnel",
    response_model=StatsFunnelResponse,
    summary="Taux de transformation Visiteur -> Inscrit calculé en base (Responsable)",
)
async def get_stats_funnel(
    entity: AuthenticatedEntity = Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    async def compte(stmt) -> int:
        return (await db.execute(stmt)).scalar() or 0

    total_visiteurs = await compte(select(func.count(Visiteur.id)))
    apres_profil = await compte(
        select(func.count(Candidat.id)).where(
            Candidat.statut_dossier.in_((
                DossierStatus.PROFIL_ENRICHI,
                DossierStatus.PREINSCRIT,
                DossierStatus.QCM_FAIT,
                DossierStatus.ENTRETIEN_PLANIFIE,
                DossierStatus.ENTRETIEN_REALISE,
                DossierStatus.INSCRIT,
            ))
        )
    )
    total_pre = await compte(select(func.count(Preinscription.id)))
    total_qcm = await compte(
        select(func.count(QCM.id)).where(QCM.datePassation.is_not(None))
    )
    total_entretiens = await compte(
        select(func.count(Entretien.id)).where(Entretien.statut == satutEntretien.Termine)
    )
    total_inscrits = await compte(
        select(func.count(Candidat.id)).where(
            Candidat.statut_dossier == DossierStatus.INSCRIT
        )
    )

    def etape(nom: str, valeur: int) -> FunnelStep:
        taux = round((valeur / total_visiteurs) * 100, 2) if total_visiteurs else 0.0
        return FunnelStep(step=nom, count=valeur, taux_conversion=taux)

    return StatsFunnelResponse(funnel=[
        etape("Visiteurs", total_visiteurs),
        etape("Profils Enrichis", apres_profil),
        etape("Préinscriptions", total_pre),
        etape("QCM Passés", total_qcm),
        etape("Entretiens Réalisés", total_entretiens),
        etape("Inscrits Définitivement", total_inscrits),
    ])


@router.get(
    "/qcm",
    summary="Résultats agrégés réels des QCM (Enseignant / Responsable)",
)
async def get_stats_qcm(
    entity: AuthenticatedEntity = Depends(require_roles("E", "R")),
    db: AsyncSession = Depends(get_db),
):
    global_stats = (
        await db.execute(
            select(func.count(QCM.id), func.avg(QCM.score))
            .where(QCM.datePassation.is_not(None))
        )
    ).one()
    total = int(global_stats[0] or 0)
    moyenne = round(float(global_stats[1] or 0.0), 2)

    parcours_rows = (
        await db.execute(
            select(
                Formation.nom,
                func.count(QCM.id),
                func.avg(QCM.score),
                func.avg(
                    case((QCM.score >= 50, 1.0), else_=0.0)
                ),
            )
            .join(Preinscription, Preinscription.id == QCM.preinscription_id)
            .join(Formation, Formation.id == Preinscription.formation_id)
            .where(QCM.datePassation.is_not(None))
            .group_by(Formation.id, Formation.nom)
            .order_by(func.avg(QCM.score).desc())
        )
    ).all()

    return {
        "score_moyen_global": moyenne,
        "total_qcms": total,
        "parcours": [
            {
                "formation": nom,
                "total": int(count),
                "score_moyen": round(float(score or 0.0), 2),
                "taux_reussite": round(float(reussite or 0.0) * 100, 2),
            }
            for nom, count, score, reussite in parcours_rows
        ],
    }
