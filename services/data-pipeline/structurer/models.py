"""Modèles Pydantic du contrat section 2 (ingestion → base relationnelle).

Un entity est **toujours** accompagnée d'un ``evidence`` : extrait exact (≤ 500
caractères) du document. Le backend core-backend n'écrit que les valeurs
présentes dans cet extrait, ce qui interdit toute invention. Les modèles ci-dessous
appliquent cette règle structurellement (aucune entité sans preuve, aucun type
hors liste, confiance bornée).
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Seuil contractuel : en dessous, core-backend ignore l'entité.
MIN_CONFIDENCE = 0.65


class EntityType(str, Enum):
    """Les sept types d'entités autorisés par le contrat."""

    formation = "formation"
    tarif = "tarif"
    specialite = "specialite"
    programme = "programme"
    matiere = "matiere"
    equivalence = "equivalence"
    faq = "faq"


#: Champs minimaux requis par type dans ``match`` et ``data``.
#: Ils permettent de rejeter une entité inexploitable pour l'upsert relationnel.
ENTITY_REQUIREMENTS: Dict[str, Dict[str, set[str]]] = {
    "formation": {"match": {"nom"}, "data": set()},
    "tarif": {"match": {"formation_nom", "type_tarif"}, "data": {"montant"}},
    "specialite": {"match": {"nom"}, "data": set()},
    "programme": {"match": {"formation_nom"}, "data": {"matieres"}},
    "matiere": {"match": {"nom"}, "data": set()},
    "equivalence": {"match": {"formation_nom"}, "data": set()},
    "faq": {"match": {"question"}, "data": {"reponse"}},
}

#: Champs autorisés dans ``data`` (utilisés pour le nettoyage des valeurs).
ALLOWED_DATA_KEYS: Dict[str, set[str]] = {
    "formation": {"description", "objectif", "duree", "niveau", "prerequis", "debouche"},
    "tarif": {"montant", "devise", "periode", "public"},
    "specialite": {"description", "domaine", "niveau"},
    "programme": {"matieres", "annee", "semestre", "description"},
    "matiere": {"nom", "coefficient", "volumeHoraire", "description", "semestre"},
    "equivalence": {"diplome_source", "details", "condition", "description"},
    "faq": {"reponse", "categorie"},
}


class Entity(BaseModel):
    """Une entité structurée, strictement conforme au contrat."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, use_enum_values=True)

    entity_type: EntityType
    match: Dict[str, Any] = Field(min_length=1)
    data: Dict[str, Any] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(min_length=1, max_length=500)

    @field_validator("match", "data")
    @classmethod
    def _no_empty_keys(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        """Supprime les clés vides qui rendraient l'upsert ambigu."""
        return {key: val for key, val in value.items() if str(key).strip()}

    @field_validator("evidence", mode="before")
    @classmethod
    def _clean_evidence(cls, value: Any) -> str:
        """Normalise les espaces de la preuve sans en changer les mots."""
        if value is None:
            return ""
        return re.sub(r"\s+", " ", str(value)).strip()[:500]

    @model_validator(mode="after")
    def _shape_is_usable(self) -> "Entity":
        """Vérifie que ``match`` contient au moins un identifiant métier."""
        entity_type = str(self.entity_type)
        requirements = ENTITY_REQUIREMENTS.get(entity_type)
        if requirements is None:
            raise ValueError(f"entity_type inconnu: {entity_type}")
        if not any(key in self.match for key in requirements["match"]):
            raise ValueError(
                f"{entity_type}: match doit contenir au moins {sorted(requirements['match'])}"
            )
        if requirements["data"] and not any(key in self.data for key in requirements["data"]):
            raise ValueError(
                f"{entity_type}: data doit contenir au moins {sorted(requirements['data'])}"
            )
        return self

    def is_acceptable(self, threshold: float = MIN_CONFIDENCE) -> bool:
        """Vrai si la confiance atteint le seuil contractuel."""
        return self.confidence >= threshold

    def to_contract(self) -> Dict[str, Any]:
        """Sérialise l'entité au format JSON attendu par core-backend."""
        return self.model_dump(mode="json", exclude_none=True)


class StructuredPayload(BaseModel):
    """Corps complet de ``POST /api/v1/internal/structured/upsert``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_id: str = Field(min_length=8, max_length=64)
    source_url: str = Field(min_length=1)
    etablissement: str = Field(min_length=1)
    title: str = Field(min_length=1)
    extracted_at: str
    entities: List[Entity] = Field(default_factory=list)

    @field_validator("extracted_at")
    @classmethod
    def _iso_utc(cls, value: str) -> str:
        """Exige un horodatage ISO-8601 avec suffixe ``Z`` (contrat)."""
        if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$", value):
            raise ValueError("extracted_at doit être un timestamp ISO-8601 UTC (suffixe Z)")
        return value

    def to_contract(self) -> Dict[str, Any]:
        """Sérialise le payload complet pour HTTP."""
        return {
            "document_id": self.document_id,
            "source_url": self.source_url,
            "etablissement": self.etablissement,
            "title": self.title,
            "extracted_at": self.extracted_at,
            "entities": [entity.to_contract() for entity in self.entities],
        }


class ChunkContract(BaseModel):
    """Un chunk au format exact du contrat section 3."""

    model_config = ConfigDict(extra="allow")

    chunk_id: str
    parent_id: str
    content: str
    parent_content: str
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_chunker(cls, chunk: Dict[str, Any]) -> "ChunkContract":
        """Convertit un chunk du préprocesseur en chunk contractuel."""
        return cls(
            chunk_id=str(chunk["chunk_id"]),
            parent_id=str(chunk["parent_id"]),
            content=str(chunk.get("content") or ""),
            parent_content=str(chunk.get("parent_content") or chunk.get("full_parent_text") or ""),
            metadata={
                "page": chunk.get("metadata", {}).get("page"),
                "section": chunk.get("metadata", {}).get("section", "Général"),
                "language": chunk.get("metadata", {}).get("language", "fr"),
            },
        )


class IndexPayload(BaseModel):
    """Corps complet de ``POST /internal/index`` (Qdrant + Neo4j)."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    source_url: str
    etablissement: str
    title: str
    chunks: List[ChunkContract]
    graph: Dict[str, List[Dict[str, Any]]]

    def to_contract(self) -> Dict[str, Any]:
        """Sérialise le payload d'indexation pour HTTP."""
        return {
            "document_id": self.document_id,
            "source_url": self.source_url,
            "etablissement": self.etablissement,
            "title": self.title,
            "chunks": [chunk.model_dump(exclude_none=True) for chunk in self.chunks],
            "graph": self.graph,
        }


def validate_entity(raw: Any) -> Entity:
    """Valide une entité brute et lève une erreur Pydantic explicite."""
    return Entity.model_validate(raw)


def confidence_ok(value: float, threshold: float = MIN_CONFIDENCE) -> bool:
    """Centralise le seuil de confiance pour éviter les divergences de seuil."""
    return value >= threshold and value <= 1.0


def optional_text(value: Any) -> Optional[str]:
    """Normalise un texte optionnel (``""`` devient ``None``)."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None
