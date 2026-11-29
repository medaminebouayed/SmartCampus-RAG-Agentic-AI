"""Catalogue public des formations réellement ingérées.

Les routes ``/internal/*`` restent réservées aux autres microservices : ce
routeur n'expose que ``GET /formations``, en lecture seule, avec les données
persistées par l'ingestion structurée (aucune valeur codée en dur).
"""

from typing import List

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.pagination import Pagination, poser_entetes_pagination
from app.db.base import get_db
from app.services.ingestion import lister_formations

router = APIRouter(prefix="/formations", tags=["Formations"])


class FormationTarifPublic(BaseModel):
    """Tarif persisté, exposé sans valeur calculée côté serveur."""

    model_config = ConfigDict(extra="allow")

    id: int
    montant: float
    type_tarif: str
    devise: str
    annee: str


class FormationMatierePublic(BaseModel):
    """Matière persistée dans un programme."""

    model_config = ConfigDict(extra="allow")

    id: int
    nom: str
    coefficient: int | None = None
    volumeHoraire: int | None = None


class FormationProgrammePublic(BaseModel):
    """Programme d'études persisté."""

    model_config = ConfigDict(extra="allow")

    id: int
    nom: str
    annee: int | None = None
    semestre: int | None = None
    matieres: List[FormationMatierePublic] = Field(default_factory=list)


class FormationPublic(BaseModel):
    """Projection publique du catalogue interne (données exclusivement DB)."""

    model_config = ConfigDict(extra="allow")

    id: int
    nom: str
    universite: str
    description: str | None = None
    objectif: str | None = None
    duree: int | None = None
    debouches: str | None = None
    conditionsAdmission: str | None = None
    prerequis: str | None = None
    tarifs: List[FormationTarifPublic] = Field(default_factory=list)
    programmes: List[FormationProgrammePublic] = Field(default_factory=list)


@router.get("", response_model=List[FormationPublic], summary="Catalogue des formations persistées (V/C/E/R)")
async def lister_formations_publiques(
    response: Response,
    request: Request,
    page: int = Query(1, ge=1, description="Numéro de page (1-indexé)"),
    limit: int = Query(20, ge=1, le=200, description="Éléments par page (max 200)"),
    entity=Depends(require_roles("V", "C", "E", "R")),
    db: AsyncSession = Depends(get_db),
):
    """Renvoie une page du catalogue déterministe déjà consommé par le RAG.

    Aucune donnée n'est générée : la source est la table ``formations`` (avec
    ses tarifs et programmes) via :func:`app.services.ingestion.lister_formations`.
    """
    donnees = await lister_formations(db)
    elements: List[dict] = list(donnees.get("items", []))
    elements.sort(key=lambda element: element.get("id", 0))

    pagination = Pagination(page=page, limit=limit, sort="id:asc")
    poser_entetes_pagination(response, request, len(elements), pagination)
    debut = (page - 1) * limit
    return [FormationPublic.model_validate(element) for element in elements[debut:debut + limit]]
