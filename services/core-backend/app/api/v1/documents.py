"""Téléversement de documents : scan réel, stockage MinIO et indexation RAG.

Aucune écriture « metadata-only » : le fichier est réellement stocké, puis
indexé dans Qdrant/Neo4j via rag-service. Un échec quelconque renvoie une
erreur explicite et laisse le document en état ``Erreur``.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import require_roles
from app.core.config import settings
from app.core.exceptions import SmartCampusException, DuplicateDocumentException
from app.core.http_client import delete_json, post_json
from app.core.logging import journaliser
from app.db.base import get_db
from app.db.models import (
    CategorieDoc,
    Document,
    TraitementDocument,
    TraitementType,
    Universite,
    VersionDocument,
    stautDoc,
)
from app.schemas.document import DocumentResponse
from app.services.security_scan import scan_antivirus, verifier_document
from app.services.ingestion import nettoyer_entites_document
from app.services.storage import delete_object, get_object, put_object, uri_vers_cle

router = APIRouter(prefix="/documents", tags=["Documents, Corpus RAG & Recherche"])


def _extraire_texte(contenu: bytes, mime: str) -> str:
    """Extrait le texte réellement indexable du document téléversé."""
    if mime.startswith("text/"):
        return contenu.decode("utf-8", errors="replace")
    if mime == "application/pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - dépendance manquante
            raise SmartCampusException(503, "DOC_004", "Extracteur PDF indisponible") from exc
        try:
            lecteur = PdfReader(io.BytesIO(contenu))
            return "\n".join(page.extract_text() or "" for page in lecteur.pages)
        except Exception as exc:
            raise SmartCampusException(415, "DOC_001", "PDF illisible") from exc
    raise SmartCampusException(415, "DOC_001", f"Type non indexable : {mime}")


def _construire_chunks(document_id: str, texte: str, titre: str, etablissement: str) -> list[dict]:
    """Découpe le texte en chunks parents/enfants conformes au contrat RAG."""
    normalise = re.sub(r"\s+", " ", texte).strip()
    if len(normalise) < 20:
        raise SmartCampusException(422, "DOC_005", "Aucun texte extractible : indexation impossible")
    chunks: list[dict] = []
    pas = 1000
    for position in range(0, len(normalise), pas):
        enfant = normalise[position:position + 1200]
        parent = normalise[max(0, position - 400):position + 1600][:20000]
        if len(parent) < len(enfant):
            parent = enfant
        index = len(chunks)
        chunks.append({
            "chunk_id": f"{document_id}:c{index:04d}",
            "parent_id": f"{document_id}:p{index:04d}",
            "content": enfant,
            "parent_content": parent,
            "metadata": {
                "title": titre,
                "etablissement": etablissement,
                "source_url": f"minio://{settings.MINIO_BUCKET_DOCUMENTS}/{document_id}",
            },
        })
    return chunks


async def _indexer(document_id: str, contenu: bytes, mime: str, titre: str, etablissement: str) -> dict:
    texte = _extraire_texte(contenu, mime)
    chunks = _construire_chunks(document_id, texte, titre, etablissement)
    resultat = await post_json(
        f"{settings.RAG_SERVICE_URL}/internal/index",
        {
            "document_id": document_id,
            "source_url": f"minio://{settings.MINIO_BUCKET_DOCUMENTS}/{document_id}",
            "etablissement": etablissement,
            "title": titre,
            "chunks": chunks,
        },
        timeout=180.0,
        code_erreur="RAG_001",
    )
    if resultat.get("_mock"):
        raise SmartCampusException(503, "RAG_001", "Service RAG indisponible")
    return resultat


@router.post("", response_model=DocumentResponse, summary="Téléverser un document dans le corpus RAG (Responsable)")
async def upload_document(
    file: UploadFile = File(...),
    categorie: CategorieDoc = Form(CategorieDoc.Formation),
    etablissement: Universite = Form(Universite.IIT),
    parcours_id: Optional[int] = Form(None),
    description: Optional[str] = Form(None),
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    """Scan ClamAV, stockage MinIO et indexation RAG réels (aucune simulation)."""
    contenu = await file.read()
    mime = verifier_document(contenu, file.filename or "document")
    sha256_hash = hashlib.sha256(contenu).hexdigest()

    deja = await db.execute(select(Document).where(Document.hash_sha256 == sha256_hash))
    if deja.scalar_one_or_none():
        raise DuplicateDocumentException("DOC_002: Document déjà indexé (hash identique)")

    await scan_antivirus(contenu)

    titre = file.filename or sha256_hash
    uri = put_object(
        settings.MINIO_BUCKET_DOCUMENTS,
        f"{sha256_hash}_{titre}",
        contenu,
        content_type=mime,
    )

    doc = Document(
        nom=titre,
        description=description,
        categorie=categorie,
        etablissement=etablissement,
        parcours_id=parcours_id,
        mime_type=mime,
        taille_octets=len(contenu),
        hash_sha256=sha256_hash,
        status=stautDoc.EnCours,
        chunks_count=0,
    )
    db.add(doc)
    await db.flush()
    db.add(VersionDocument(
        document_id=doc.id,
        nomFichier=titre,
        cheminFichier=uri,
        taille=len(contenu) / (1024 * 1024),
    ))
    db.add(TraitementDocument(
        document_id=doc.id,
        typeTraitement=TraitementType.Ajout,
        statut=stautDoc.EnCours,
    ))
    await db.commit()

    try:
        resultat = await _indexer(
            sha256_hash, contenu, mime, titre, etablissement.value if hasattr(etablissement, "value") else str(etablissement)
        )
        doc.chunks_count = int(resultat.get("indexed_chunks") or 0)
        doc.status = stautDoc.Termine
    except Exception as exc:
        doc.status = stautDoc.Erreur
        journaliser(logging.ERROR, "indexation_document_echec", document_id=sha256_hash, raison=str(exc))
        await db.commit()
        raise
    await db.commit()
    await db.refresh(doc)
    return doc


@router.get("", response_model=List[DocumentResponse], summary="Lister les documents du corpus (Responsable)")
async def list_documents(
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    resultat = await db.execute(select(Document).order_by(Document.created_at.desc()))
    return resultat.scalars().all()


@router.get("/{doc_id}", response_model=DocumentResponse, summary="Détails d'un document (Responsable)")
async def get_document(
    doc_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    resultat = await db.execute(select(Document).where(Document.id == doc_id))
    doc = resultat.scalar_one_or_none()
    if not doc:
        raise SmartCampusException(404, "DOC_003", "Document introuvable")
    return doc


@router.delete("/{doc_id}", summary="Supprimer un document et son index (Responsable)")
async def delete_document(
    doc_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    resultat = await db.execute(select(Document).where(Document.id == doc_id))
    doc = resultat.scalar_one_or_none()
    if not doc:
        raise SmartCampusException(404, "DOC_003", "Document introuvable")

    versions = (await db.execute(
        select(VersionDocument).where(VersionDocument.document_id == doc.id)
    )).scalars().all()
    await delete_json(f"{settings.RAG_SERVICE_URL}/internal/index/{doc.hash_sha256}")
    for version in versions:
        delete_object(
            settings.MINIO_BUCKET_DOCUMENTS,
            uri_vers_cle(version.cheminFichier, settings.MINIO_BUCKET_DOCUMENTS),
        )
    
    # Nettoyer les entités structurées créées uniquement par ce document
    rapport = await nettoyer_entites_document(db, doc.document_ref or doc.hash_sha256, supprimer_si_orphelin=True)
    
    await db.delete(doc)
    await db.commit()
    return {
        "status": "success",
        "message": f"Document {doc_id} et index supprimés",
        "entites_nettoyees": rapport.get("deleted", {}),
        "entites_orphelines_conservees": rapport.get("orphaned", {}),
    }


@router.post("/{doc_id}/reindex", summary="Réindexer un document depuis MinIO (Responsable)")
async def reindex_document(
    doc_id: int,
    entity=Depends(require_roles("R")),
    db: AsyncSession = Depends(get_db),
):
    resultat = await db.execute(select(Document).where(Document.id == doc_id))
    doc = resultat.scalar_one_or_none()
    if not doc:
        raise SmartCampusException(404, "DOC_003", "Document introuvable")
    version = (await db.execute(
        select(VersionDocument).where(VersionDocument.document_id == doc.id)
    )).scalars().first()
    if not version:
        raise SmartCampusException(404, "DOC_006", "Version stockée introuvable")
    contenu = get_object(
        settings.MINIO_BUCKET_DOCUMENTS,
        uri_vers_cle(version.cheminFichier, settings.MINIO_BUCKET_DOCUMENTS),
    )
    if contenu is None:
        raise SmartCampusException(404, "DOC_006", "Fichier MinIO introuvable")

    doc.status = stautDoc.EnCours
    await db.commit()
    try:
        indexation = await _indexer(
            doc.hash_sha256, contenu, doc.mime_type, doc.nom,
            doc.etablissement.value if hasattr(doc.etablissement, "value") else str(doc.etablissement),
        )
        doc.chunks_count = int(indexation.get("indexed_chunks") or 0)
        doc.status = stautDoc.Termine
    except Exception:
        doc.status = stautDoc.Erreur
        await db.commit()
        raise
    await db.commit()
    return {"status": "success", "chunks_indexes": doc.chunks_count}
