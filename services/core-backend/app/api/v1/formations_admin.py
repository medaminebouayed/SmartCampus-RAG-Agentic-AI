"""Administration du catalogue des formations (Responsable).

CRUD complet sur Formation, Tarif, Specialite, ProgrammeEtude, Matiere,
Equivalence, FAQ avec réindexation automatique dans le RAG.

Toute modification déclenche une réindexation des documents liés à la formation
via rag-service (`POST /internal/index` pour les chunks, upsert graphe Neo4j).
"""

from __future__ import annotations

import logging
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_roles
from app.core.config import settings
from app.core.http_client import post_json, delete_json
from app.core.logging import journaliser
from app.db.base import get_db
from app.db.models import (
    Devise,
    Diplome,
    Equivalence,
    FAQ,
    Formation,
    Matiere,
    ProgrammeEtude,
    Specialite,
    Tarif,
    TypeTarif,
    Universite,
)

router = APIRouter(prefix="/admin/formations", tags=["Administration — Catalogue formations (Responsable)"])


# =============================================================================
# Schémas Pydantic (alignés sur le diagramme de classes)
# =============================================================================

class TarifCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    montant_9mois: float = Field(gt=0)
    type_tarif: str = Field(default="fraisNational")
    annee: str = Field(default="2026-2027")
    devise: str = Field(default="DT")


class TarifUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    montant_9mois: Optional[float] = Field(default=None, gt=0)
    type_tarif: Optional[str] = None
    annee: Optional[str] = None
    devise: Optional[str] = None


class TarifResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    formation_id: int
    montant_9mois: float
    type_tarif: str
    annee: str
    devise: str


class SpecialiteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=150)
    description: Optional[str] = None


class SpecialiteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = None


class SpecialiteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    formation_id: int
    nom: str
    description: Optional[str] = None


class MatiereCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=150)
    description: Optional[str] = None
    coefficient: int = Field(default=1, ge=1)
    volumeHoraire: int = Field(default=30, ge=1)


class MatiereUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = None
    coefficient: Optional[int] = Field(default=None, ge=1)
    volumeHoraire: Optional[int] = Field(default=None, ge=1)


class MatiereResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    programme_id: int
    nom: str
    description: Optional[str] = None
    coefficient: int
    volumeHoraire: int


class ProgrammeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=150)
    description: Optional[str] = None
    semestre: int = Field(default=1, ge=1, le=10)
    annee: Optional[int] = None
    matieres: List[MatiereCreate] = Field(default_factory=list)


class ProgrammeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = None
    semestre: Optional[int] = Field(default=None, ge=1, le=10)
    annee: Optional[int] = None
    matieres: Optional[List[MatiereCreate]] = None


class ProgrammeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    formation_id: int
    nom: str
    description: Optional[str] = None
    semestre: int
    annee: Optional[int] = None
    matieres: List[MatiereResponse] = Field(default_factory=list)


class EquivalenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formation_origine: str
    description: Optional[str] = None
    conditions: Optional[str] = None


class EquivalenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formation_origine: Optional[str] = None
    description: Optional[str] = None
    conditions: Optional[str] = None


class EquivalenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    formation_id: int
    formation_origine: str
    description: Optional[str] = None
    conditions: Optional[str] = None


class FAQCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1)
    reponse: str = Field(min_length=1)
    universite: Optional[str] = None


class FAQUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Optional[str] = Field(default=None, min_length=1)
    reponse: Optional[str] = Field(default=None, min_length=1)
    universite: Optional[str] = None


class FAQResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    question: str
    reponse: str
    universite: Optional[str] = None
    formation_id: Optional[int] = None


class FormationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=200)
    universite: str = Field(default="IIT")
    description: Optional[str] = None
    objectif: Optional[str] = None
    duree: int = Field(default=3, ge=1, le=10)
    debouches: Optional[str] = None
    conditionsAdmission: Optional[str] = None
    prerequis: Optional[str] = None
    tarifs: List[TarifCreate] = Field(default_factory=list)
    specialites: List[SpecialiteCreate] = Field(default_factory=list)
    programmes: List[ProgrammeCreate] = Field(default_factory=list)
    equivalences: List[EquivalenceCreate] = Field(default_factory=list)
    faqs: List[FAQCreate] = Field(default_factory=list)


class FormationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: Optional[str] = Field(default=None, min_length=1, max_length=200)
    universite: Optional[str] = None
    description: Optional[str] = None
    objectif: Optional[str] = None
    duree: Optional[int] = Field(default=None, ge=1, le=10)
    debouches: Optional[str] = None
    conditionsAdmission: Optional[str] = None
    prerequis: Optional[str] = None


class FormationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    nom: str
    universite: str
    description: Optional[str] = None
    objectif: Optional[str] = None
    duree: int
    debouches: Optional[str] = None
    conditionsAdmission: Optional[str] = None
    prerequis: Optional[str] = None
    tarifs: List[TarifResponse] = Field(default_factory=list)
    specialites: List[SpecialiteResponse] = Field(default_factory=list)
    programmes: List[ProgrammeResponse] = Field(default_factory=list)
    equivalences: List[EquivalenceResponse] = Field(default_factory=list)
    faqs: List[FAQResponse] = Field(default_factory=list)


# =============================================================================
# Helpers
# =============================================================================

async def _enum_or_none(valeur: Optional[str], enum_cls: Any) -> Any:
    if valeur is None:
        return None
    for membre in enum_cls:
        if valeur == membre.value or valeur == membre.name:
            return membre
    raise HTTPException(status_code=422, detail=f"Valeur invalide pour {enum_cls.__name__}: {valeur}")


async def _reindex_formation_in_rag(formation_id: int, db: AsyncSession) -> None:
    """
    Réindexe tous les documents liés à une formation dans le RAG.
    
    Récupère les documents (Document.parcours_id == formation_id), reconstruit
    les chunks et les réinjecte dans rag-service via POST /internal/index.
    """
    from app.db.models import Document
    
    documents = (
        await db.execute(
            select(Document).where(Document.parcours_id == formation_id)
        )
    ).scalars().all()
    
    if not documents:
        journaliser(logging.INFO, "rag_reindex_skip", formation_id=formation_id, reason="aucun document lié")
        return
    
    # Récupérer la formation complète pour le titre
    formation = await db.get(Formation, formation_id)
    if not formation:
        return
    
    for doc in documents:
        # Récupérer la version la plus récente
        from app.db.models import VersionDocument
        version = (
            await db.execute(
                select(VersionDocument)
                .where(VersionDocument.document_id == doc.id)
                .order_by(VersionDocument.id.desc())
            )
        ).scalars().first()
        
        if not version:
            continue
        
        # Récupérer le contenu depuis MinIO
        from app.services.storage import get_object, uri_vers_cle
        try:
            contenu = get_object(
                settings.MINIO_BUCKET_DOCUMENTS,
                uri_vers_cle(version.cheminFichier, settings.MINIO_BUCKET_DOCUMENTS),
            )
            if not contenu:
                continue
            
            # Extraire le texte et créer les chunks
            from app.api.v1.documents import _extraire_texte, _construire_chunks
            texte = _extraire_texte(contenu, doc.mime_type)
            chunks = _construire_chunks(doc.hash_sha256, texte, doc.nom, formation.universite.value)
            
            # Indexer dans rag-service
            etablissement = formation.universite.value if hasattr(formation.universite, "value") else str(formation.universite)
            await post_json(
                f"{settings.RAG_SERVICE_URL}/internal/index",
                {
                    "document_id": doc.hash_sha256,
                    "source_url": f"minio://{settings.MINIO_BUCKET_DOCUMENTS}/{doc.hash_sha256}",
                    "etablissement": etablissement,
                    "title": doc.nom,
                    "chunks": chunks,
                },
                timeout=180.0,
                code_erreur="RAG_001",
            )
            journaliser(logging.INFO, "rag_reindex_success", formation_id=formation_id, document_id=doc.id)
        except Exception as exc:
            journaliser(logging.ERROR, "rag_reindex_failed", formation_id=formation_id, document_id=doc.id, erreur=str(exc))


async def _trigger_rag_reindex_for_formation(formation_id: int, db: AsyncSession) -> None:
    """Déclenche la réindexation RAG en arrière-plan (non-bloquant)."""
    import asyncio
    asyncio.create_task(_reindex_formation_in_rag(formation_id, db))


# =============================================================================
# FORMATION CRUD
# =============================================================================

@router.post("", response_model=FormationResponse, status_code=status.HTTP_201_CREATED, summary="Créer une formation complète")
async def create_formation(
    payload: FormationCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    """Crée une formation avec ses tarifs, spécialités, programmes, équivalences et FAQ."""
    universite = await _enum_or_none(payload.universite, Universite)
    if universite is None:
        universite = Universite.IIT
    
    formation = Formation(
        nom=payload.nom,
        universite=universite,
        description=payload.description,
        objectif=payload.objectif,
        duree=payload.duree,
        debouches=payload.debouches,
        conditionsAdmission=payload.conditionsAdmission,
        prerequis=payload.prerequis,
    )
    db.add(formation)
    await db.flush()
    
    # Tarifs
    for tarif_data in payload.tarifs:
        type_tarif = await _enum_or_none(tarif_data.type_tarif, TypeTarif)
        devise = await _enum_or_none(tarif_data.devise, Devise)
        tarif = Tarif(
            formation_id=formation.id,
            montant_9mois=tarif_data.montant_9mois,
            type=type_tarif or TypeTarif.fraisNational,
            annee=tarif_data.annee,
            devise=devise or Devise.DT,
        )
        db.add(tarif)
    
    # Spécialités
    for spec_data in payload.specialites:
        specialite = Specialite(
            formation_id=formation.id,
            nom=spec_data.nom,
            description=spec_data.description,
        )
        db.add(specialite)
    
    # Programmes et matières
    for prog_data in payload.programmes:
        programme = ProgrammeEtude(
            formation_id=formation.id,
            nom=prog_data.nom,
            description=prog_data.description,
            semestre=prog_data.semestre,
            annee=prog_data.annee,
        )
        db.add(programme)
        await db.flush()
        
        for mat_data in prog_data.matieres:
            matiere = Matiere(
                programme_id=programme.id,
                nom=mat_data.nom,
                description=mat_data.description,
                coefficient=mat_data.coefficient,
                volumeHoraire=mat_data.volumeHoraire,
            )
            db.add(matiere)
    
    # Équivalences
    for eq_data in payload.equivalences:
        origine = await _enum_or_none(eq_data.formation_origine, Diplome)
        if origine is None:
            continue
        equivalence = Equivalence(
            formation_id=formation.id,
            formation_origine=origine,
            description=eq_data.description,
            conditions=eq_data.conditions,
        )
        db.add(equivalence)
    
    # FAQs
    for faq_data in payload.faqs:
        faq_universite = await _enum_or_none(faq_data.universite, Universite)
        faq = FAQ(
            question=faq_data.question,
            reponse=faq_data.reponse,
            universite=faq_universite,
            formation_id=formation.id,
        )
        db.add(faq)
    
    await db.commit()
    await db.refresh(formation)
    
    # Déclencher réindexation RAG
    await _trigger_rag_reindex_for_formation(formation.id, db)
    
    journaliser(logging.INFO, "formation_created", formation_id=formation.id, nom=formation.nom)
    return await _load_formation_full(db, formation.id)


@router.get("", response_model=List[FormationResponse], summary="Lister toutes les formations (admin)")
async def list_formations_admin(
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    """Liste complète avec toutes les relations pour l'administration."""
    formations = (
        await db.execute(
            select(Formation)
            .options(
                selectinload(Formation.tarifs),
                selectinload(Formation.specialites),
                selectinload(Formation.programmes).selectinload(ProgrammeEtude.matieres),
                selectinload(Formation.equivalences),
                selectinload(Formation.faqs),
            )
            .order_by(Formation.id)
        )
    ).scalars().all()
    return [FormationResponse.model_validate(f) for f in formations]


@router.get("/{formation_id}", response_model=FormationResponse, summary="Détails d'une formation (admin)")
async def get_formation_admin(
    formation_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await _load_formation_full(db, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    return formation


@router.patch("/{formation_id}", response_model=FormationResponse, summary="Mettre à jour une formation")
async def update_formation(
    formation_id: int,
    payload: FormationUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    update_data = payload.model_dump(exclude_unset=True)
    if "universite" in update_data:
        universite = await _enum_or_none(update_data.pop("universite"), Universite)
        if universite:
            formation.universite = universite
    
    for key, value in update_data.items():
        setattr(formation, key, value)
    
    await db.commit()
    await db.refresh(formation)
    
    # Déclencher réindexation RAG
    await _trigger_rag_reindex_for_formation(formation.id, db)
    
    journaliser(logging.INFO, "formation_updated", formation_id=formation.id)
    return await _load_formation_full(db, formation.id)


@router.delete("/{formation_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une formation")
async def delete_formation(
    formation_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    # Supprimer aussi les documents liés dans le RAG
    from app.db.models import Document
    documents = (
        await db.execute(
            select(Document).where(Document.parcours_id == formation_id)
        )
    ).scalars().all()
    
    for doc in documents:
        try:
            await delete_json(
                f"{settings.RAG_SERVICE_URL}/internal/index/{doc.hash_sha256}",
            )
        except Exception as exc:
            journaliser(logging.WARNING, "rag_delete_failed", document_id=doc.id, erreur=str(exc))
    
    await db.delete(formation)
    await db.commit()
    
    journaliser(logging.INFO, "formation_deleted", formation_id=formation_id)


# =============================================================================
# TARIF CRUD
# =============================================================================

@router.post("/{formation_id}/tarifs", response_model=TarifResponse, status_code=status.HTTP_201_CREATED, summary="Ajouter un tarif")
async def create_tarif(
    formation_id: int,
    payload: TarifCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    type_tarif = await _enum_or_none(payload.type_tarif, TypeTarif)
    devise = await _enum_or_none(payload.devise, Devise)
    
    tarif = Tarif(
        formation_id=formation_id,
        montant_9mois=payload.montant_9mois,
        type=type_tarif or TypeTarif.fraisNational,
        annee=payload.annee,
        devise=devise or Devise.DT,
    )
    db.add(tarif)
    await db.commit()
    await db.refresh(tarif)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "tarif_created", formation_id=formation_id, tarif_id=tarif.id)
    return TarifResponse.model_validate(tarif)


@router.patch("/{formation_id}/tarifs/{tarif_id}", response_model=TarifResponse, summary="Mettre à jour un tarif")
async def update_tarif(
    formation_id: int,
    tarif_id: int,
    payload: TarifUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    tarif = await db.get(Tarif, tarif_id)
    if not tarif or tarif.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Tarif introuvable")
    
    update_data = payload.model_dump(exclude_unset=True)
    if "type_tarif" in update_data:
        type_tarif = await _enum_or_none(update_data.pop("type_tarif"), TypeTarif)
        if type_tarif:
            tarif.type = type_tarif
    if "devise" in update_data:
        devise = await _enum_or_none(update_data.pop("devise"), Devise)
        if devise:
            tarif.devise = devise
    
    for key, value in update_data.items():
        setattr(tarif, key, value)
    
    await db.commit()
    await db.refresh(tarif)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "tarif_updated", formation_id=formation_id, tarif_id=tarif.id)
    return TarifResponse.model_validate(tarif)


@router.delete("/{formation_id}/tarifs/{tarif_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer un tarif")
async def delete_tarif(
    formation_id: int,
    tarif_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    tarif = await db.get(Tarif, tarif_id)
    if not tarif or tarif.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Tarif introuvable")
    
    await db.delete(tarif)
    await db.commit()
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "tarif_deleted", formation_id=formation_id, tarif_id=tarif_id)


# =============================================================================
# SPECIALITE CRUD
# =============================================================================

@router.post("/{formation_id}/specialites", response_model=SpecialiteResponse, status_code=status.HTTP_201_CREATED, summary="Ajouter une spécialité")
async def create_specialite(
    formation_id: int,
    payload: SpecialiteCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    specialite = Specialite(formation_id=formation_id, nom=payload.nom, description=payload.description)
    db.add(specialite)
    await db.commit()
    await db.refresh(specialite)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "specialite_created", formation_id=formation_id, specialite_id=specialite.id)
    return SpecialiteResponse.model_validate(specialite)


@router.patch("/{formation_id}/specialites/{specialite_id}", response_model=SpecialiteResponse, summary="Mettre à jour une spécialité")
async def update_specialite(
    formation_id: int,
    specialite_id: int,
    payload: SpecialiteUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    specialite = await db.get(Specialite, specialite_id)
    if not specialite or specialite.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Spécialité introuvable")
    
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(specialite, key, value)
    
    await db.commit()
    await db.refresh(specialite)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "specialite_updated", formation_id=formation_id, specialite_id=specialite_id)
    return SpecialiteResponse.model_validate(specialite)


@router.delete("/{formation_id}/specialites/{specialite_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une spécialité")
async def delete_specialite(
    formation_id: int,
    specialite_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    specialite = await db.get(Specialite, specialite_id)
    if not specialite or specialite.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Spécialité introuvable")
    
    await db.delete(specialite)
    await db.commit()
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "specialite_deleted", formation_id=formation_id, specialite_id=specialite_id)


# =============================================================================
# PROGRAMME & MATIERE CRUD
# =============================================================================

@router.post("/{formation_id}/programmes", response_model=ProgrammeResponse, status_code=status.HTTP_201_CREATED, summary="Ajouter un programme avec ses matières")
async def create_programme(
    formation_id: int,
    payload: ProgrammeCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    programme = ProgrammeEtude(
        formation_id=formation_id,
        nom=payload.nom,
        description=payload.description,
        semestre=payload.semestre,
        annee=payload.annee,
    )
    db.add(programme)
    await db.flush()
    
    for mat_data in payload.matieres:
        matiere = Matiere(
            programme_id=programme.id,
            nom=mat_data.nom,
            description=mat_data.description,
            coefficient=mat_data.coefficient,
            volumeHoraire=mat_data.volumeHoraire,
        )
        db.add(matiere)
    
    await db.commit()
    await db.refresh(programme)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "programme_created", formation_id=formation_id, programme_id=programme.id)
    return await _load_programme_full(db, programme.id)


@router.patch("/{formation_id}/programmes/{programme_id}", response_model=ProgrammeResponse, summary="Mettre à jour un programme")
async def update_programme(
    formation_id: int,
    programme_id: int,
    payload: ProgrammeUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    programme = await db.get(ProgrammeEtude, programme_id)
    if not programme or programme.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Programme introuvable")
    
    update_data = payload.model_dump(exclude_unset=True)
    matieres_data = update_data.pop("matieres", None)
    
    for key, value in update_data.items():
        setattr(programme, key, value)
    
    if matieres_data is not None:
        # Remplacer toutes les matières
        from app.db.models import Matiere
        await db.execute(
            select(Matiere).where(Matiere.programme_id == programme_id)
        )
        # Supprimer les anciennes
        for matiere in programme.matieres:
            await db.delete(matiere)
        # Ajouter les nouvelles
        for mat_data in matieres_data:
            matiere = Matiere(
                programme_id=programme.id,
                nom=mat_data.nom,
                description=mat_data.description,
                coefficient=mat_data.coefficient,
                volumeHoraire=mat_data.volumeHoraire,
            )
            db.add(matiere)
    
    await db.commit()
    await db.refresh(programme)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "programme_updated", formation_id=formation_id, programme_id=programme_id)
    return await _load_programme_full(db, programme_id)


@router.delete("/{formation_id}/programmes/{programme_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer un programme")
async def delete_programme(
    formation_id: int,
    programme_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    programme = await db.get(ProgrammeEtude, programme_id)
    if not programme or programme.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Programme introuvable")
    
    await db.delete(programme)
    await db.commit()
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "programme_deleted", formation_id=formation_id, programme_id=programme_id)


@router.post("/{formation_id}/programmes/{programme_id}/matieres", response_model=MatiereResponse, status_code=status.HTTP_201_CREATED, summary="Ajouter une matière à un programme")
async def create_matiere(
    formation_id: int,
    programme_id: int,
    payload: MatiereCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    programme = await db.get(ProgrammeEtude, programme_id)
    if not programme or programme.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Programme introuvable")
    
    matiere = Matiere(
        programme_id=programme_id,
        nom=payload.nom,
        description=payload.description,
        coefficient=payload.coefficient,
        volumeHoraire=payload.volumeHoraire,
    )
    db.add(matiere)
    await db.commit()
    await db.refresh(matiere)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "matiere_created", formation_id=formation_id, matiere_id=matiere.id)
    return MatiereResponse.model_validate(matiere)


@router.patch("/{formation_id}/programmes/{programme_id}/matieres/{matiere_id}", response_model=MatiereResponse, summary="Mettre à jour une matière")
async def update_matiere(
    formation_id: int,
    programme_id: int,
    matiere_id: int,
    payload: MatiereUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    matiere = await db.get(Matiere, matiere_id)
    if not matiere or matiere.programme_id != programme_id:
        raise HTTPException(status_code=404, detail="Matière introuvable")
    
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(matiere, key, value)
    
    await db.commit()
    await db.refresh(matiere)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "matiere_updated", formation_id=formation_id, matiere_id=matiere_id)
    return MatiereResponse.model_validate(matiere)


@router.delete("/{formation_id}/programmes/{programme_id}/matieres/{matiere_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une matière")
async def delete_matiere(
    formation_id: int,
    programme_id: int,
    matiere_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    matiere = await db.get(Matiere, matiere_id)
    if not matiere or matiere.programme_id != programme_id:
        raise HTTPException(status_code=404, detail="Matière introuvable")
    
    await db.delete(matiere)
    await db.commit()
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "matiere_deleted", formation_id=formation_id, matiere_id=matiere_id)


# =============================================================================
# EQUIVALENCE CRUD
# =============================================================================

@router.post("/{formation_id}/equivalences", response_model=EquivalenceResponse, status_code=status.HTTP_201_CREATED, summary="Ajouter une équivalence")
async def create_equivalence(
    formation_id: int,
    payload: EquivalenceCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    origine = await _enum_or_none(payload.formation_origine, Diplome)
    if not origine:
        raise HTTPException(status_code=422, detail="formation_origine invalide")
    
    equivalence = Equivalence(
        formation_id=formation_id,
        formation_origine=origine,
        description=payload.description,
        conditions=payload.conditions,
    )
    db.add(equivalence)
    await db.commit()
    await db.refresh(equivalence)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "equivalence_created", formation_id=formation_id, equivalence_id=equivalence.id)
    return EquivalenceResponse.model_validate(equivalence)


@router.patch("/{formation_id}/equivalences/{equivalence_id}", response_model=EquivalenceResponse, summary="Mettre à jour une équivalence")
async def update_equivalence(
    formation_id: int,
    equivalence_id: int,
    payload: EquivalenceUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    equivalence = await db.get(Equivalence, equivalence_id)
    if not equivalence or equivalence.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Équivalence introuvable")
    
    update_data = payload.model_dump(exclude_unset=True)
    if "formation_origine" in update_data:
        origine = await _enum_or_none(update_data.pop("formation_origine"), Diplome)
        if origine:
            equivalence.formation_origine = origine
    
    for key, value in update_data.items():
        setattr(equivalence, key, value)
    
    await db.commit()
    await db.refresh(equivalence)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "equivalence_updated", formation_id=formation_id, equivalence_id=equivalence_id)
    return EquivalenceResponse.model_validate(equivalence)


@router.delete("/{formation_id}/equivalences/{equivalence_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une équivalence")
async def delete_equivalence(
    formation_id: int,
    equivalence_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    equivalence = await db.get(Equivalence, equivalence_id)
    if not equivalence or equivalence.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="Équivalence introuvable")
    
    await db.delete(equivalence)
    await db.commit()
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "equivalence_deleted", formation_id=formation_id, equivalence_id=equivalence_id)


# =============================================================================
# FAQ CRUD
# =============================================================================

@router.post("/{formation_id}/faqs", response_model=FAQResponse, status_code=status.HTTP_201_CREATED, summary="Ajouter une FAQ")
async def create_faq(
    formation_id: int,
    payload: FAQCreate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    formation = await db.get(Formation, formation_id)
    if not formation:
        raise HTTPException(status_code=404, detail="Formation introuvable")
    
    faq_universite = await _enum_or_none(payload.universite, Universite)
    faq = FAQ(
        question=payload.question,
        reponse=payload.reponse,
        universite=faq_universite,
        formation_id=formation_id,
    )
    db.add(faq)
    await db.commit()
    await db.refresh(faq)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "faq_created", formation_id=formation_id, faq_id=faq.id)
    return FAQResponse.model_validate(faq)


@router.patch("/{formation_id}/faqs/{faq_id}", response_model=FAQResponse, summary="Mettre à jour une FAQ")
async def update_faq(
    formation_id: int,
    faq_id: int,
    payload: FAQUpdate,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    faq = await db.get(FAQ, faq_id)
    if not faq or faq.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="FAQ introuvable")
    
    update_data = payload.model_dump(exclude_unset=True)
    if "universite" in update_data:
        faq_universite = await _enum_or_none(update_data.pop("universite"), Universite)
        if faq_universite:
            faq.universite = faq_universite
    
    for key, value in update_data.items():
        setattr(faq, key, value)
    
    await db.commit()
    await db.refresh(faq)
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "faq_updated", formation_id=formation_id, faq_id=faq_id)
    return FAQResponse.model_validate(faq)


@router.delete("/{formation_id}/faqs/{faq_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une FAQ")
async def delete_faq(
    formation_id: int,
    faq_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    faq = await db.get(FAQ, faq_id)
    if not faq or faq.formation_id != formation_id:
        raise HTTPException(status_code=404, detail="FAQ introuvable")
    
    await db.delete(faq)
    await db.commit()
    
    await _trigger_rag_reindex_for_formation(formation_id, db)
    journaliser(logging.INFO, "faq_deleted", formation_id=formation_id, faq_id=faq_id)


# =============================================================================
# Helpers de chargement complet
# =============================================================================

async def _load_formation_full(db: AsyncSession, formation_id: int) -> FormationResponse:
    formation = (
        await db.execute(
            select(Formation)
            .options(
                selectinload(Formation.tarifs),
                selectinload(Formation.specialites),
                selectinload(Formation.programmes).selectinload(ProgrammeEtude.matieres),
                selectinload(Formation.equivalences),
                selectinload(Formation.faqs),
            )
            .where(Formation.id == formation_id)
        )
    ).scalar_one_or_none()
    if not formation:
        return None
    return FormationResponse.model_validate(formation)


async def _load_programme_full(db: AsyncSession, programme_id: int) -> ProgrammeResponse:
    programme = (
        await db.execute(
            select(ProgrammeEtude)
            .options(selectinload(ProgrammeEtude.matieres))
            .where(ProgrammeEtude.id == programme_id)
        )
    ).scalar_one_or_none()
    if not programme:
        return None
    return ProgrammeResponse.model_validate(programme)
