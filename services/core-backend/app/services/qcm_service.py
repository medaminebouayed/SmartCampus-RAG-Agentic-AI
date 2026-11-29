"""Ancien générateur QCM — supprimé (aucune question fabriquée).

La génération et l'évaluation réelles sont implémentées dans
``app/api/v1/qcm.py`` et utilisent exclusivement des questions/réponses
persistées (banque issue des documents ingérés, ou QCM déjà enregistrés).
Ce module ne conserve que deux fonctions de compatibilité qui refusent
explicitement toute génération afin qu'un appel oublié ne puisse pas
réintroduire des questions ou une synthèse inventées en production.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import SmartCampusException
from app.db.models import QCM


async def generer_qcm_db(*args, **kwargs) -> QCM:
    """Refuse la génération : utiliser ``POST /api/v1/qcm/generate``."""
    raise SmartCampusException(
        501,
        "QCM_NOT_IMPLEMENTED_HERE",
        "La génération QCM doit passer par POST /api/v1/qcm/generate "
        "(banque de questions persistée)",
    )


async def evaluer_qcm(db: AsyncSession, qcm: QCM, reponses: list) -> float:
    """Refuse l'évaluation : utiliser ``POST /api/v1/qcm/{id}/submit``."""
    raise SmartCampusException(
        501,
        "QCM_NOT_IMPLEMENTED_HERE",
        "L'évaluation QCM doit passer par POST /api/v1/qcm/{id}/submit "
        "(synthèse calculée depuis les réponses persistées)",
    )
