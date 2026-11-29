"""Endpoints internes réservés aux autres microservices.

Ces routes sont protégées par l'en-tête ``X-Internal-Token`` (voir
``docs/CONTRACTS.md`` §0 et §5). Elles ne sont jamais exposées aux navigateurs :
le WebSocket de l'agent transmet uniquement le JWT/session du visiteur dans
``actor.session_token``, puis l'agent appelle ``/internal/agent/tool`` avec le
jeton inter-services.

Rôles internes : V / C / E / R uniquement (aucun rôle distinct supplémentaire).
"""

import json
from datetime import datetime, timedelta
from typing import Any, List, Sequence
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import require_internal_token
from app.db.base import get_db
from app.db.models import (
    AuditLog,
    Candidat,
    Document,
    Formation,
    Preinscription,
    StatutPreinscription,
    Utilisateur,
)
from app.schemas.internal import (
    FormationCatalogueResponse,
    StructuredUpsertRequest,
    StructuredUpsertResponse,
    ToolCallRequest,
    ToolCallResponse,
)
from app.services.agent_tools import dispatcher_outil
from app.services.ingestion import lister_formations, traiter_upsert

router = APIRouter(prefix="/internal", tags=["Interne — services partenaires"])


_URLS_WEB = frozenset({"http", "https"})


def _url_officielle(value: Any) -> str | None:
    """N'accepte qu'une URL Web réelle et résolvable (jamais devinée)."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or any(char.isspace() for char in url):
        return None
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _URLS_WEB or not parsed.netloc:
        return None
    return url


def _document_ref_audit(detail: Any) -> str | None:
    """Lit le `document_ref` persisté dans le détail d'un AuditLog."""
    if isinstance(detail, dict):
        valeur = detail.get("document_ref")
    elif isinstance(detail, str):
        try:
            valeur = json.loads(detail).get("document_ref")
        except (ValueError, AttributeError):
            return None
    else:
        return None
    return str(valeur) if valeur else None


async def _sources_formations(
    db: AsyncSession, formation_ids: Sequence[int]
) -> dict[int, dict[str, str]]:
    """Résout les URL réellement persistées, une par formation.

    La table `formations` ne porte pas d'URL. Deux liens réels permettent
    d'en retrouver une sans invention :

    1. `Document.parcours_id` (rattachement explicite au parcours) ;
    2. les `AuditLog` d'ingestion structurée, qui relient `cible_id`
       (identifiant formation) au `document_ref` du `Document` portant
       `source_url`.

    Aucune URL n'est déduite du nom de l'établissement, du hostname ou d'une
    convention de nommage.
    """
    if not formation_ids:
        return {}
    resultats: dict[int, dict[str, str]] = {}

    def enregistrer(formation_id: int | None, document: Document) -> None:
        if formation_id is None or formation_id in resultats:
            return
        url = _url_officielle(document.source_url)
        if not url:
            return
        resultats[formation_id] = {
            "url": url,
            "document_id": str(document.document_ref or ""),
        }

    rattaches = (
        await db.execute(
            select(Document).where(Document.parcours_id.in_(list(formation_ids)))
        )
    ).scalars().all()
    for document in rattaches:
        enregistrer(document.parcours_id, document)

    cibles = [str(formation_id) for formation_id in formation_ids]
    audits = (
        await db.execute(
            select(AuditLog)
            .where(
                AuditLog.cible_type == "formation",
                AuditLog.action.like("ingestion_%"),
                AuditLog.cible_id.in_(cibles),
            )
            .order_by(AuditLog.id.desc())
        )
    ).scalars().all()
    refs: dict[str, int] = {}
    for audit in audits:
        ref = _document_ref_audit(audit.detail)
        if not ref:
            continue
        try:
            formation_id = int(audit.cible_id)
        except (TypeError, ValueError):
            continue
        refs.setdefault(ref, formation_id)
    if refs:
        documents = (
            await db.execute(
                select(Document).where(Document.document_ref.in_(list(refs)))
            )
        ).scalars().all()
        for document in documents:
            enregistrer(refs.get(str(document.document_ref)), document)
    return resultats


@router.post(
    "/agent/tool",
    response_model=ToolCallResponse,
    summary="Exécuter un outil métier pour le superviseur LangGraph",
)
async def agent_tool(
    requete: ToolCallRequest,
    db: AsyncSession = Depends(get_db),
    _token_interne: str = Depends(require_internal_token),
) -> ToolCallResponse:
    """Exécute ``validate_actor`` ou un autre outil déclaré dans le contrat.

    Les erreurs métier sont renvoyées **dans le corps** avec HTTP 200,
    conformément au contrat agent → core-backend.
    """
    return await dispatcher_outil(db, requete)


@router.post(
    "/structured/upsert",
    response_model=StructuredUpsertResponse,
    summary="Ingérer des entités structurées issues de documents officiels",
)
async def structured_upsert(
    payload: StructuredUpsertRequest,
    db: AsyncSession = Depends(get_db),
    _token_interne: str = Depends(require_internal_token),
) -> StructuredUpsertResponse:
    """Écrit en base uniquement les valeurs présentes dans ``evidence``.

    Aucune valeur n'est inventée : les tarifs, durées et descriptions proviennent
    exclusivement des documents crawlés transmis par l'ingestion-worker.
    """
    rapport = await traiter_upsert(db, payload.model_dump(mode="json"))
    return StructuredUpsertResponse(**rapport)


@router.get(
    "/formations",
    response_model=FormationCatalogueResponse,
    summary="Catalogue déterministe des formations pour le Text-to-SQL du RAG",
)
async def formations_catalogue(
    db: AsyncSession = Depends(get_db),
    _token_interne: str = Depends(require_internal_token),
) -> FormationCatalogueResponse:
    """Renvoie le catalogue réellement ingéré (jamais de valeurs codées en dur)."""
    donnees = await lister_formations(db)
    items = donnees.get("items") or []
    formation_ids: list[int] = []
    for item in items:
        try:
            formation_ids.append(int(item["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    sources = await _sources_formations(db, formation_ids)
    for item in items:
        try:
            formation_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        source = sources.get(formation_id)
        if source:
            # Uniquement des valeurs lues en base : pas d'URL synthétisée.
            item["source_url"] = source["url"]
            item["document_id"] = source["document_id"]
    return FormationCatalogueResponse(**donnees)


@router.get(
    "/reminders/candidates",
    response_model=List[dict],
    summary="Candidats réellement inactifs à relancer (notification-service)",
)
async def candidats_a_relancer(
    db: AsyncSession = Depends(get_db),
    _token_interne: str = Depends(require_internal_token),
) -> List[dict]:
    """Renvoie les préinscriptions en attente sans activité depuis 7 jours."""
    seuil = datetime.utcnow() - timedelta(days=7)
    stmt = (
        select(Utilisateur, Candidat, Preinscription, Formation)
        .join(Candidat, Candidat.utilisateur_id == Utilisateur.id)
        .join(Preinscription, Preinscription.candidat_id == Candidat.id)
        .join(Formation, Formation.id == Preinscription.formation_id)
        .where(
            Utilisateur.is_active.is_(True),
            Preinscription.statut == StatutPreinscription.en_attente,
            Preinscription.date_modification < seuil,
        )
        .limit(200)
    )
    resultat = await db.execute(stmt)
    candidats: List[dict] = []
    for utilisateur, candidat, preinscription, formation in resultat.all():
        prenom = preinscription.prenom or utilisateur.prenom or ""
        nom = preinscription.nom or utilisateur.nom or ""
        email = preinscription.email or utilisateur.email
        candidats.append({
            "id": candidat.id,
            "email": email,
            "prenom": prenom,
            "nom": nom,
            "formation": formation.nom,
            "etablissement": (
                formation.universite.value
                if hasattr(formation.universite, "value")
                else str(formation.universite)
            ),
            "template": "relance",
            "attempts": 0,
            "language": "fr",
        })
    return candidats
