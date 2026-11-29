"""Journal d'audit des accès aux données personnelles (DOCX section 6.7).

Chaque consultation d'un dossier candidat, chaque décision et chaque
opération sensible est tracée (qui, quoi, quand, depuis quelle IP, avec quel
``request_id``). Les écritures sont best-effort : un incident d'audit ne doit
jamais bloquer une requête métier, mais est journalisé en erreur.
"""

import logging
from typing import Any, Optional

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedEntity
from app.core.logging import journaliser
from app.db.models import AuditLog


async def tracer_acces(
    db: AsyncSession,
    entity: AuthenticatedEntity,
    action: str,
    cible_type: str,
    cible_id: Optional[Any] = None,
    detail: Optional[Any] = None,
    request: Optional[Request] = None,
) -> None:
    """Écrit une ligne d'audit et un log JSON structuré corrélé."""
    ip = request.client.host if request and request.client else None
    request_id = getattr(request.state, "request_id", None) if request else None
    if request_id is None:
        request_id = getattr(request, "headers", {}).get("x-request-id") if request else None
    try:
        db.add(AuditLog(
            acteur_role=getattr(entity, "role", "V"),
            acteur_utilisateur_id=getattr(entity, "user_id", None),
            action=action,
            cible_type=cible_type,
            cible_id=str(cible_id) if cible_id is not None else None,
            ip=ip,
            user_agent=request.headers.get("user-agent") if request else None,
            request_id=request_id,
            detail=detail or {},
        ))
        await db.flush()
        journaliser(
            logging.INFO,
            "audit_acces_donnees_personnelles",
            action=action,
            cible_type=cible_type,
            cible_id=cible_id,
            acteur_role=getattr(entity, "role", "V"),
            request_id=request_id,
        )
    except Exception as exc:  # pragma: no cover - dépend de la base
        journaliser(logging.ERROR, "echec_ecriture_audit", raison=str(exc))
