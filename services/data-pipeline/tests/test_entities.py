"""Tests unitaires de validation, d'ancrage et de fallback des entités.

Aucun appel réseau : le client Ollama n'est jamais instancié ici.
"""

import os
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from structurer.fallback import extract_fallback
from structurer.grounding import is_excerpt, normalize_entity, normalize_text
from structurer.models import Entity, StructuredPayload, validate_entity
from structurer.structurer import Structurer


def test_valid_entity_is_contract_shaped():
    """Une entité conforme conserve exactement les cinq clés du contrat §2."""
    raw = {
        "entity_type": "formation",
        "match": {"nom": "Licence en informatique", "universite": "IIT"},
        "data": {"duree": "3 ans", "niveau": "Licence"},
        "confidence": 0.91,
        "evidence": "Licence en informatique — durée 3 ans à l'IIT.",
    }
    source = raw["evidence"]
    entity = normalize_entity(raw, source, {"etablissement": "IIT", "title": "Licence en informatique"})
    assert entity is not None
    assert entity.entity_type == "formation"
    assert set(entity.to_contract()) == {"entity_type", "match", "data", "confidence", "evidence"}
    assert entity.is_acceptable()


def test_entity_type_is_strict():
    """Un type hors liste doit être refusé par Pydantic."""
    with pytest.raises(ValidationError):
        validate_entity({
            "entity_type": "admin",  # type interdit : seuls les 7 types du contrat sont valides
            "match": {"nom": "X"},
            "data": {"description": "X"},
            "confidence": 0.9,
            "evidence": "X",
        })


def test_evidence_is_mandatory_and_must_come_from_document():
    """Une preuve absente du texte source entraîne le rejet de l'entité."""
    raw = {
        "entity_type": "formation",
        "match": {"nom": "Master fictif"},
        "data": {"description": "Formation inexistante"},
        "confidence": 0.95,
        "evidence": "Texte inventé qui n'est pas dans le document.",
    }
    assert normalize_entity(raw, "Licence en informatique à l'IIT.") is None
    assert is_excerpt(raw["evidence"], "Licence en informatique à l'IIT.") is False


def test_ungrounded_value_is_dropped():
    """Un montant absent de la preuve est supprimé ; le tarif devient invalide."""
    raw = {
        "entity_type": "tarif",
        "match": {"formation_nom": "Licence en informatique", "type_tarif": "fraisScolaire"},
        "data": {"montant": 9999, "devise": "DT"},
        "confidence": 0.9,
        "evidence": "Licence en informatique — frais de scolarité 5 400 DT par an.",
    }
    assert normalize_entity(raw, raw["evidence"]) is None


def test_confidence_threshold():
    """Le seuil contractuel 0.65 est appliqué par la méthode dédiée."""
    entity = Entity(
        entity_type="faq",
        match={"question": "Quel est le prix ?"},
        data={"reponse": "5 400 DT"},
        confidence=0.5,
        evidence="Quel est le prix ? 5 400 DT",
    )
    assert entity.is_acceptable() is False


def test_tarif_from_llm_is_grounded():
    """Les montants formatés avec espaces sont reconnus comme ancrés."""
    source = "Licence en informatique — frais de scolarité 5 400 DT par an."
    raw = {
        "entity_type": "tarif",
        "match": {"formation_nom": "Licence en informatique", "type_tarif": "fraisScolaire"},
        "data": {"montant": 5400, "devise": "DT", "periode": "an"},
        "confidence": 0.88,
        "evidence": source,
    }
    entity = normalize_entity(raw, source, {"etablissement": "IIT"})
    assert entity is not None
    assert entity.data["montant"] == 5400
    assert entity.data["devise"] == "DT"


def test_deterministic_fallback_without_network():
    """Le fallback regex produit frais, durée et niveau sans Ollama."""
    text = (
        "Cycle ingénieur informatique — Durée 3 ans. "
        "Les frais de scolarité sont de 5 400 DT par an."
    )
    raw_entities = extract_fallback(text, {"title": "Cycle ingénieur informatique", "etablissement": "IIT"})
    types = {item["entity_type"] for item in raw_entities}
    assert "tarif" in types
    assert "formation" in types

    validated = [
        entity for entity in (
            normalize_entity(item, text, {"title": "Cycle ingénieur informatique", "etablissement": "IIT"})
            for item in raw_entities
        ) if entity is not None
    ]
    assert any(entity.data.get("duree") == "3 ans" for entity in validated)
    assert any(entity.data.get("montant") == 5400 for entity in validated)


def test_programme_keeps_nested_matieres():
    """Les champs imbriqués d'un programme (coefficient, volume) sont ancrés et conservés."""
    source = (
        "Licence en informatique — Programme semestre 1 : "
        "Algorithmique coefficient 4 volume horaire 48."
    )
    raw = {
        "entity_type": "programme",
        "match": {"formation_nom": "Licence en informatique", "annee": 1, "semestre": 1},
        "data": {"matieres": [{"nom": "Algorithmique", "coefficient": 4, "volumeHoraire": 48}]},
        "confidence": 0.85,
        "evidence": source,
    }
    entity = normalize_entity(raw, source, {"etablissement": "IIT"})
    assert entity is not None
    matiere = entity.data["matieres"][0]
    assert matiere["coefficient"] == 4
    assert matiere["volumeHoraire"] == 48


def test_structurer_force_fallback(monkeypatch):
    """STRUCTURE_BACKEND=fallback garantit aucun appel HTTP."""
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    structurer = Structurer(backend="fallback")
    text = "Licence en informatique — Durée 3 ans. Frais de scolarité 5 400 DT."
    result = structurer.structure_document(text, {"title": "Licence", "etablissement": "IIT"})
    assert result.source == "fallback"
    assert result.entities
    assert result.graph["nodes"]


def test_structured_payload_serialization():
    """Le payload global respecte la structure du contrat §2."""
    payload = StructuredPayload(
        document_id="sha12chars",
        source_url="https://www.iit.tn/formation",
        etablissement="IIT",
        title="Licence",
        extracted_at="2026-11-28T10:00:00Z",
        entities=[],
    )
    body = payload.to_contract()
    assert set(body) == {"document_id", "source_url", "etablissement", "title", "extracted_at", "entities"}
    assert normalize_text("Établissement") == "etablissement"
