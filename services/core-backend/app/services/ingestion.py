"""Ingestion structurée : écriture relationnelle tracée et sans invention.

Contrat ``POST /api/v1/internal/structured/upsert`` (voir docs/CONTRACTS.md) :

* ``match`` identifie la ligne existante ; absence ⇒ création atomique ;
* seules les valeurs **présentes dans ``evidence``** sont écrites ;
* ``confidence < 0.65`` ⇒ ligne ignorée et comptée dans ``skipped_low_confidence`` ;
* chaque écriture crée une ``VersionDocument``, un ``TraitementDocument``
  et une ligne d'audit (traçabilité complète) ;
* un identifiant de document déjà ingéré ⇒ ``DOC_002`` (409).

Les entités gérées sont formation, tarif, specialite, programme, matiere,
equivalence et faq. Le catalogue ``GET /internal/formations`` est la source
déterministe utilisée par le RAG Text-to-SQL : aucun chiffre n'est inventé.
"""

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    DuplicateDocumentException,
    SmartCampusException,
)
from app.core.http_client import post_json
from app.core.logging import journaliser
from app.db.models import (
    AuditLog,
    Devise,
    Diplome,
    Document,
    Equivalence,
    FAQ,
    Formation,
    Matiere,
    ProgrammeEtude,
    Specialite,
    stautDoc,
    Tarif,
    TraitementDocument,
    TraitementType,
    TypeTarif,
    Universite,
    VersionDocument,
    utc_now,
)

SEUIL_CONFIANCE = 0.65
TYPES_GERES = {
    "formation", "tarif", "specialite", "programme", "matiere", "equivalence", "faq"
}

# Correspondance entre les noms du contrat d'ingestion et les colonnes ORM.
CHAMPS_FORMATION = {
    "description": "description",
    "objectif": "objectif",
    "duree": "duree",
    "debouches": "debouches",
    "conditionsAdmission": "conditionsAdmission",
    "prerequis": "prerequis",
}
CHAMPS_TARIF = {"montant": "montant_9mois", "devise": "devise", "annee": "annee"}
CHAMPS_MATIERE = {
    "description": "description", "coefficient": "coefficient", "volumeHoraire": "volumeHoraire"
}


def _normaliser(texte: Any) -> str:
    """Normalise une valeur pour une comparaison textuelle insensible à la casse."""
    chaine = str(texte).strip().lower()
    return chaine[:-2] if chaine.endswith(".0") else chaine


def _present_dans_evidence(valeur: Any, evidence_norm: str) -> bool:
    """Vérifie qu'une valeur figure littéralement dans l'extrait source."""
    if isinstance(valeur, bool):
        return str(valeur).lower() in evidence_norm
    if isinstance(valeur, (int, float)):
        return _normaliser(valeur) in evidence_norm
    if isinstance(valeur, str):
        return _normaliser(valeur) in evidence_norm
    return False


def _filtrer_par_evidence(donnees: Any, evidence_norm: str) -> Any:
    """Garde récursivement uniquement les valeurs présentes dans ``evidence``."""
    if isinstance(donnees, dict):
        resultat = {}
        for cle, valeur in donnees.items():
            filtre = _filtrer_par_evidence(valeur, evidence_norm)
            if filtre not in (None, [], {}):
                resultat[cle] = filtre
        return resultat
    if isinstance(donnees, list):
        elements = []
        for valeur in donnees:
            filtre = _filtrer_par_evidence(valeur, evidence_norm)
            if filtre not in (None, [], {}):
                elements.append(filtre)
        return elements
    return donnees if _present_dans_evidence(donnees, evidence_norm) else None


def _enum_depuis(valeur: Any, enum_classe: Any) -> Optional[Any]:
    """Résout une valeur d'enum tolerant la casse et les libellés."""
    if valeur is None:
        return None
    for membre in enum_classe:
        if _normaliser(membre.value) == _normaliser(valeur) or _normaliser(membre.name) == _normaliser(valeur):
            return membre
    return None


def _valeur_typée(objet: Any, attribut: str, valeur: Any) -> Any:
    """Convertit une valeur extraite vers le type de la colonne ORM.

    Les champs numériques du diagramme (durée en années, coefficient, volume
    horaire, montant) reçoivent parfois une chaîne du LLM. Seules les formes
    non ambiguës sont converties ; une valeur comme ``"1 mois"`` est ignorée
    plutôt que d'écrire ``1`` année, ce qui serait une invention.
    """
    try:
        colonne = getattr(type(objet), attribut).property.columns[0]
        python_type = colonne.type.python_type
    except (AttributeError, IndexError, TypeError):  # pragma: no cover - garde-fou ORM
        return valeur
    if python_type is int:
        if isinstance(valeur, bool):
            return None
        if isinstance(valeur, int):
            return valeur
        if isinstance(valeur, float) and valeur.is_integer():
            return int(valeur)
        if isinstance(valeur, str):
            texte = valeur.strip()
            if re.fullmatch(r"\d+", texte):
                return int(texte)
            annees = re.fullmatch(r"(\d+)\s*(ans?|années?)", texte, flags=re.IGNORECASE)
            if annees:
                return int(annees.group(1))
        return None
    if python_type is float:
        if isinstance(valeur, bool):
            return None
        try:
            return float(valeur)
        except (TypeError, ValueError):
            return None
    return valeur


def _appliquer(objet: Any, donnees: Dict[str, Any], correspondances: Dict[str, str]) -> None:
    """N'écrit que les champs autorisés, présents dans l'extrait et typables."""
    for cle, attribut in correspondances.items():
        if cle not in donnees or donnees[cle] is None:
            continue
        valeur = _valeur_typée(objet, attribut, donnees[cle])
        if valeur is not None:
            setattr(objet, attribut, valeur)


async def _trouver_formation(db: AsyncSession, nom: Optional[str]) -> Optional[Formation]:
    """Recherche une formation par nom, sans tenant compte de la casse."""
    if not nom:
        return None
    return (
        await db.execute(
            select(Formation).where(func.lower(Formation.nom) == _normaliser(nom))
        )
    ).scalar_one_or_none()


async def _trouver_programme(
    db: AsyncSession, formation_id: int, annee: Optional[int], semestre: Optional[int]
) -> Optional[ProgrammeEtude]:
    """Recherche un programme par formation / année / semestre."""
    requete = select(ProgrammeEtude).where(ProgrammeEtude.formation_id == formation_id)
    if annee is not None:
        requete = requete.where(ProgrammeEtude.annee == annee)
    if semestre is not None:
        requete = requete.where(ProgrammeEtude.semestre == semestre)
    return (await db.execute(requete)).scalars().first()


async def _tracer_ecriture(
    db: AsyncSession,
    document: Document,
    titre: str,
    entity_type: str,
    objet: Any,
    evidence: str,
    operation: str,
) -> None:
    """Crée version + traitement + audit pour chaque écriture structurée."""
    taille = float(len(evidence.encode("utf-8")))
    chemin = f"minio://{settings.MINIO_BUCKET_DOCUMENTS}/{document.document_ref}/{entity_type}/{objet.id}"
    db.add(VersionDocument(
        document_id=document.id,
        nomFichier=titre[:255],
        cheminFichier=chemin,
        taille=taille,
    ))
    db.add(TraitementDocument(
        document_id=document.id,
        typeTraitement=TraitementType.Ajout if operation == "created" else TraitementType.Modification,
        statut=stautDoc.Termine,
    ))
    db.add(AuditLog(
        acteur_role="R",
        action=f"ingestion_{operation}_{entity_type}",
        cible_type=entity_type,
        cible_id=str(objet.id),
        detail={"document_ref": document.document_ref, "evidence": evidence[:500]},
        request_id=f"ingest_{document.document_ref}",
    ))
    await db.flush()


async def _upsert_formation(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> Optional[Formation]:
    """Crée ou met à jour une formation (匹配 par nom + université)."""
    match = entite.get("match", {})
    universite = _enum_depuis(match.get("universite", "IIT"), Universite) or Universite.IIT
    formation = await _trouver_formation(db, match.get("nom"))
    if formation is None:
        if not match.get("nom"):
            return None
        formation = Formation(nom=match["nom"], universite=universite)
        db.add(formation)
        await db.flush()
        operation = "created"
    _appliquer(formation, filtre, CHAMPS_FORMATION)
    await db.flush()
    await _tracer_ecriture(db, document, titre, "formation", formation, evidence, operation)
    compteurs[operation]["formation"] = compteurs[operation].get("formation", 0) + 1
    return formation


async def _upsert_tarif(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> None:
    """Crée ou met à jour un tarif rattaché à une formation existante."""
    match = entite.get("match", {})
    formation = await _trouver_formation(db, match.get("formation_nom"))
    if formation is None:
        raise SmartCampusException(422, "INGEST_001", "Formation cible introuvable pour le tarif")
    type_tarif = _enum_depuis(match.get("type_tarif"), TypeTarif) or TypeTarif.fraisNational
    tarif = (
        await db.execute(
            select(Tarif).where(
                Tarif.formation_id == formation.id, Tarif.type == type_tarif
            )
        )
    ).scalars().first()
    if tarif is None:
        tarif = Tarif(formation_id=formation.id, type=type_tarif, montant_9mois=0.0)
        db.add(tarif)
        await db.flush()
        operation = "created"
    _appliquer(tarif, filtre, CHAMPS_TARIF)
    devise = _enum_depuis(filtre.get("devise"), Devise)
    if devise is not None:
        tarif.devise = devise
    await db.flush()
    await _tracer_ecriture(db, document, titre, "tarif", tarif, evidence, operation)
    compteurs[operation]["tarif"] = compteurs[operation].get("tarif", 0) + 1


async def _upsert_specialite(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> None:
    """Crée ou met à jour une spécialité de formation."""
    match = entite.get("match", {})
    formation = await _trouver_formation(db, match.get("formation_nom"))
    if formation is None:
        raise SmartCampusException(422, "INGEST_001", "Formation cible introuvable pour la spécialité")
    nom = match.get("nom") or filtre.get("nom")
    specialite = (
        await db.execute(
            select(Specialite).where(Specialite.formation_id == formation.id, Specialite.nom == nom)
        )
    ).scalar_one_or_none()
    if specialite is None:
        if not nom:
            return
        specialite = Specialite(formation_id=formation.id, nom=str(nom))
        db.add(specialite)
        await db.flush()
        operation = "created"
    _appliquer(specialite, filtre, {"description": "description"})
    await db.flush()
    await _tracer_ecriture(db, document, titre, "specialite", specialite, evidence, operation)
    compteurs[operation]["specialite"] = compteurs[operation].get("specialite", 0) + 1


async def _upsert_programme(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> None:
    """Crée ou met à jour un programme et ses matières imbriquées."""
    match = entite.get("match", {})
    formation = await _trouver_formation(db, match.get("formation_nom"))
    if formation is None:
        raise SmartCampusException(422, "INGEST_001", "Formation cible introuvable pour le programme")
    try:
        annee = int(match["annee"]) if match.get("annee") is not None else None
    except (TypeError, ValueError):
        annee = None
    try:
        semestre = int(match["semestre"]) if match.get("semestre") is not None else None
    except (TypeError, ValueError):
        semestre = None
    programme = await _trouver_programme(db, formation.id, annee, semestre)
    if programme is None:
        programme = ProgrammeEtude(
            formation_id=formation.id,
            nom=f"{formation.nom} — S{semestre or 1}",
            semestre=semestre or 1,
            annee=annee,
        )
        db.add(programme)
        await db.flush()
        operation = "created"
    await _tracer_ecriture(db, document, titre, "programme", programme, evidence, operation)
    compteurs[operation]["programme"] = compteurs[operation].get("programme", 0) + 1
    # Les matières du contrat sont imbriquées dans ``data.matieres``.
    for donnees_matiere in filtre.get("matieres", []) or []:
        if not isinstance(donnees_matiere, dict):
            continue
        nom_matiere = donnees_matiere.get("nom")
        if not nom_matiere:
            continue
        matiere = (
            await db.execute(
                select(Matiere).where(
                    Matiere.programme_id == programme.id, Matiere.nom == str(nom_matiere)
                )
            )
        ).scalar_one_or_none()
        operation_matiere = operation
        if matiere is None:
            matiere = Matiere(programme_id=programme.id, nom=str(nom_matiere))
            db.add(matiere)
            await db.flush()
            operation_matiere = "created"
        _appliquer(matiere, donnees_matiere, CHAMPS_MATIERE)
        await db.flush()
        await _tracer_ecriture(db, document, titre, "matiere", matiere, evidence, operation_matiere)
        compteurs[operation_matiere]["matiere"] = compteurs[operation_matiere].get("matiere", 0) + 1


async def _upsert_matiere(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> None:
    """Crée ou met à jour une matière référencée directement."""
    match = entite.get("match", {})
    formation = await _trouver_formation(db, match.get("formation_nom"))
    if formation is None:
        raise SmartCampusException(422, "INGEST_001", "Formation cible introuvable pour la matière")
    try:
        annee = int(match["annee"]) if match.get("annee") is not None else None
        semestre = int(match["semestre"]) if match.get("semestre") is not None else None
    except (TypeError, ValueError):
        annee, semestre = None, None
    programme = await _trouver_programme(db, formation.id, annee, semestre)
    if programme is None:
        programme = ProgrammeEtude(
            formation_id=formation.id,
            nom=f"{formation.nom} — S{semestre or 1}",
            semestre=semestre or 1,
            annee=annee,
        )
        db.add(programme)
        await db.flush()
    nom = match.get("nom") or filtre.get("nom")
    if not nom:
        return
    matiere = (
        await db.execute(
            select(Matiere).where(Matiere.programme_id == programme.id, Matiere.nom == str(nom))
        )
    ).scalar_one_or_none()
    if matiere is None:
        matiere = Matiere(programme_id=programme.id, nom=str(nom))
        db.add(matiere)
        await db.flush()
        operation = "created"
    _appliquer(matiere, filtre, CHAMPS_MATIERE)
    await db.flush()
    await _tracer_ecriture(db, document, titre, "matiere", matiere, evidence, operation)
    compteurs[operation]["matiere"] = compteurs[operation].get("matiere", 0) + 1


async def _upsert_equivalence(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> None:
    """Crée ou met à jour une équivalence de diplôme."""
    match = entite.get("match", {})
    formation = await _trouver_formation(db, match.get("formation_nom"))
    origine = _enum_depuis(match.get("formation_origine"), Diplome)
    if formation is None or origine is None:
        raise SmartCampusException(422, "INGEST_001", "Référence d'équivalence invalide")
    equivalence = (
        await db.execute(
            select(Equivalence).where(
                Equivalence.formation_id == formation.id,
                Equivalence.formation_origine == origine,
            )
        )
    ).scalar_one_or_none()
    if equivalence is None:
        equivalence = Equivalence(
            formation_id=formation.id, formation_origine=origine, description=""
        )
        db.add(equivalence)
        await db.flush()
        operation = "created"
    _appliquer(equivalence, filtre, {"description": "description", "conditions": "conditions"})
    await db.flush()
    await _tracer_ecriture(db, document, titre, "equivalence", equivalence, evidence, operation)
    compteurs[operation]["equivalence"] = compteurs[operation].get("equivalence", 0) + 1


async def _upsert_faq(
    db: AsyncSession, document: Document, titre: str, entite: Dict[str, Any], filtre: Dict[str, Any],
    evidence: str, operation: str, compteurs: Dict[str, Dict[str, int]]
) -> None:
    """Crée ou met à jour une entrée FAQ structurée."""
    match = entite.get("match", {})
    question = match.get("question") or match.get("nom")
    reponse = filtre.get("reponse") or filtre.get("reponse_text")
    if not question or not reponse:
        raise SmartCampusException(422, "INGEST_001", "Question/réponse FAQ incomplète")
    universite = _enum_depuis(match.get("universite"), Universite)
    faq = (
        await db.execute(select(FAQ).where(FAQ.question == str(question)))
    ).scalar_one_or_none()
    if faq is None:
        faq = FAQ(question=str(question), reponse=str(reponse), universite=universite)
        db.add(faq)
        await db.flush()
        operation = "created"
    else:
        faq.reponse = str(reponse)
    await db.flush()
    await _tracer_ecriture(db, document, titre, "faq", faq, evidence, operation)
    compteurs[operation]["faq"] = compteurs[operation].get("faq", 0) + 1


async def traiter_upsert(db: AsyncSession, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Applique l'ensemble du contrat d'ingestion et renvoie le rapport."""
    document_id = str(payload.get("document_id") or "")
    if not document_id:
        raise SmartCampusException(422, "INGEST_001", "document_id obligatoire")
    hash_document = hashlib.sha256(document_id.encode("utf-8")).hexdigest()
    if (
        await db.execute(
            select(Document).where(
                (Document.document_ref == document_id) | (Document.hash_sha256 == hash_document)
            )
        )
    ).scalar_one_or_none():
        raise DuplicateDocumentException("DOC_002 : document déjà ingéré")
    titre = str(payload.get("title") or document_id)
    etablissement = _enum_depuis(payload.get("etablissement"), Universite) or Universite.IIT
    document = Document(
        nom=titre[:255],
        description=f"Document structuré importé ({payload.get('source_url') or 'source inconnue'})",
        categorie="Formation",
        etablissement=etablissement,
        mime_type="text/plain",
        taille_octets=0,
        hash_sha256=hash_document,
        document_ref=document_id,
        provenance="ingestion_structurée",
        source_url=payload.get("source_url"),
        status=stautDoc.EnCours,
        chunks_count=0,
    )
    db.add(document)
    await db.flush()

    gestionnaires = {
        "formation": _upsert_formation,
        "tarif": _upsert_tarif,
        "specialite": _upsert_specialite,
        "programme": _upsert_programme,
        "matiere": _upsert_matiere,
        "equivalence": _upsert_equivalence,
        "faq": _upsert_faq,
    }
    compteurs: Dict[str, Dict[str, int]] = {"created": {}, "updated": {}}
    ignorés = 0
    erreurs: List[str] = []
    dernier_audit_id: Optional[int] = None

    for entite in payload.get("entities", []) or []:
        if not isinstance(entite, dict):
            erreurs.append("Entité invalide (objet attendu)")
            continue
        type_entite = str(entite.get("entity_type") or "")
        confidence = float(entite.get("confidence") or 0.0)
        if confidence < SEUIL_CONFIANCE:
            ignorés += 1
            continue
        if type_entite not in TYPES_GERES:
            erreurs.append(f"Type d'entité non pris en charge : {type_entite}")
            continue
        evidence = str(entite.get("evidence") or "")
        filtre = _filtrer_par_evidence(entite.get("data") or {}, evidence.lower())
        try:
            # Chaque gestionnaire détermine lui-même s'il s'agit d'une
            # création ou d'une mise à jour et incrémente le bon compteur.
            # Le savepoint isole une entité défectueuse : sans lui, un simple
            # type invalide rendrait toute la session SQL inutilisable.
            async with db.begin_nested():
                await gestionnaires[type_entite](
                    db, document, titre, entite, filtre, evidence, "updated", compteurs
                )
        except SmartCampusException as exc:
            erreurs.append(exc.message)
            continue
        except Exception as exc:  # pragma: no cover - robustesse d'ingestion
            erreurs.append(f"Échec {type_entite} : {exc}")
            journaliser(logging.WARNING, "ingestion_entite_echouee", type=type_entite, raison=str(exc))
        dernier = (
            await db.execute(
                select(AuditLog.id)
                .where(AuditLog.request_id == f"ingest_{document_id}")
                .order_by(AuditLog.id.desc())
            )
        ).scalars().first()
        if dernier is not None:
            dernier_audit_id = dernier

    document.status = stautDoc.Termine
    document.indexed_at = utc_now()
    await db.flush()
    return {
        "document_id": document_id,
        "created": compteurs["created"],
        "updated": compteurs["updated"],
        "skipped_low_confidence": ignorés,
        "audit_id": dernier_audit_id,
        "errors": erreurs,
    }


async def lister_formations(db: AsyncSession) -> Dict[str, Any]:
    """Renvoie le catalogue déterministe consommé par le RAG / l'agent."""
    formations = (await db.execute(select(Formation).order_by(Formation.id))).scalars().all()
    elements = []
    for formation in formations:
        tarifs = (await db.execute(select(Tarif).where(Tarif.formation_id == formation.id))).scalars().all()
        programmes = (
            await db.execute(select(ProgrammeEtude).where(ProgrammeEtude.formation_id == formation.id))
        ).scalars().all()
        programmes_dto = []
        for programme in programmes:
            matieres = (
                await db.execute(select(Matiere).where(Matiere.programme_id == programme.id))
            ).scalars().all()
            programmes_dto.append({
                "id": programme.id,
                "nom": programme.nom,
                "annee": programme.annee,
                "semestre": programme.semestre,
                "matieres": [
                    {
                        "id": matiere.id,
                        "nom": matiere.nom,
                        "coefficient": matiere.coefficient,
                        "volumeHoraire": matiere.volumeHoraire,
                    }
                    for matiere in matieres
                ],
            })
        elements.append({
            "id": formation.id,
            "nom": formation.nom,
            "universite": formation.universite.value,
            "description": formation.description,
            "objectif": formation.objectif,
            "duree": formation.duree,
            "debouches": formation.debouches,
            "conditionsAdmission": formation.conditionsAdmission,
            "prerequis": formation.prerequis,
            "tarifs": [
                {
                    "id": tarif.id,
                    "montant": tarif.montant_9mois,
                    "type_tarif": tarif.type.value,
                    "devise": tarif.devise.value,
                    "annee": tarif.annee,
                }
                for tarif in tarifs
            ],
            "programmes": programmes_dto,
        })
    return {"items": elements, "total": len(elements)}


async def enregistrer_audit_interne(
    db: AsyncSession, action: str, cible_type: str, cible_id: Any, detail: Any
) -> int:
    """Ajoute une ligne d'audit pour un appel d'outil interne."""
    audit = AuditLog(
        acteur_role="R",
        action=action,
        cible_type=cible_type,
        cible_id=str(cible_id),
        detail=detail,
        request_id=f"tool_{datetime.now(timezone.utc).timestamp()}",
    )
    db.add(audit)
    await db.flush()
    return audit.id


async def _document_refs_from_audit(db: AsyncSession, document_ref: str) -> Dict[str, List[int]]:
    """
    Récupère les identifiants d'entités créées/modifiées depuis un document_ref donné.
    Analyse les AuditLog d'ingestion pour tracer la provenance.
    """
    audits = (
        await db.execute(
            select(AuditLog)
            .where(
                AuditLog.action.like("ingestion_%"),
                AuditLog.detail.isnot(None),
            )
        )
    ).scalars().all()
    
    refs: Dict[str, List[int]] = {
        "formation": [], "tarif": [], "specialite": [],
        "programme": [], "matiere": [], "equivalence": [], "faq": []
    }
    
    for audit in audits:
        if not isinstance(audit.detail, dict):
            continue
        if audit.detail.get("document_ref") != document_ref:
            continue
        cible_type = audit.cible_type
        if cible_type in refs:
            try:
                refs[cible_type].append(int(audit.cible_id))
            except (TypeError, ValueError):
                pass
    
    # Dédupliquer
    for k in refs:
        refs[k] = list(set(refs[k]))
    
    return refs


async def nettoyer_entites_document(
    db: AsyncSession, document_ref: str, *, supprimer_si_orphelin: bool = False
) -> Dict[str, Any]:
    """
    Identifie les entités structurées liées à un document_ref.
    
    Si `supprimer_si_orphelin=True`, supprime les entités qui n'ont plus
    aucune autre source (basé sur les AuditLog).
    
    Retourne un rapport des entités concernées.
    """
    refs = await _document_refs_from_audit(db, document_ref)
    rapport = {"document_ref": document_ref, "entities": {}, "deleted": {}, "orphaned": {}}
    
    # Compter les sources par entité (combien de documents différents les ont créées)
    all_audits = (
        await db.execute(
            select(AuditLog)
            .where(
                AuditLog.action.like("ingestion_%"),
                AuditLog.detail.isnot(None),
            )
        )
    ).scalars().all()
    
    source_counts: Dict[str, Dict[int, int]] = {k: {} for k in refs}
    for audit in all_audits:
        if not isinstance(audit.detail, dict):
            continue
        cible_type = audit.cible_type
        if cible_type not in source_counts:
            continue
        try:
            cible_id = int(audit.cible_id)
        except (TypeError, ValueError):
            continue
        source_counts[cible_type][cible_id] = source_counts[cible_type].get(cible_id, 0) + 1
    
    for entity_type, ids in refs.items():
        if not ids:
            continue
        model_map = {
            "formation": Formation, "tarif": Tarif, "specialite": Specialite,
            "programme": ProgrammeEtude, "matiere": Matiere,
            "equivalence": Equivalence, "faq": FAQ,
        }
        model = model_map[entity_type]
        rapport["entities"][entity_type] = ids
        orphelins = []
        for eid in ids:
            count = source_counts[entity_type].get(eid, 0)
            if count <= 1:  # Ce document était la seule source
                orphelins.append(eid)
        rapport["orphaned"][entity_type] = orphelins
        
        if supprimer_si_orphelin and orphelins:
            deleted = 0
            for eid in orphelins:
                entity = await db.get(model, eid)
                if entity:
                    await db.delete(entity)
                    deleted += 1
            if deleted:
                await db.commit()
            rapport["deleted"][entity_type] = deleted
    
    journaliser(logging.INFO, "entites_document_analyse", **rapport)
    return rapport
