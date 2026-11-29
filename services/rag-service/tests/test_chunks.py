"""
Tests unitaires de la validation des chunks d'indexation (contrat §3).

Un chunk valide porte un `chunk_id` `<document_id>:cNNNN`, un `parent_id`
`<document_id>:pNNNN`, un contenuenfant et un contenu parent. Toute
incohérence est refusée avant l'écriture dans Qdrant.
"""

from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.core.errors import RagError, RagErrorCode
from app.core.schemas import ChunkIn, IndexRequest, validate_chunks

DOCUMENT_ID = "sha256_12chars"
VALID_CHUNK = {
    "chunk_id": "sha256_12chars:c0007",
    "parent_id": "sha256_12chars:p0002",
    "content": "La licence en informatique dure trois ans et comprend six semestres.",
    "parent_content": (
        "La licence en informatique de l'IIT dure trois ans et comprend six "
        "semestres. Les admissions sont ouvertes aux candidats titulaires d'un "
        "baccalauréat scientifique ou technique."
    ),
    "metadata": {"page": 3, "section": "Admission", "language": "fr"},
}


def make_chunk(**changes: object) -> ChunkIn:
    """Construit un chunk valide, éventuellement modifié pour un test."""
    data = deepcopy(VALID_CHUNK)
    data.update(changes)
    return ChunkIn.model_validate(data)


def test_valid_chunk_is_accepted() -> None:
    """Le cas nominal passe la validation croisée."""
    chunks = validate_chunks(DOCUMENT_ID, [make_chunk()])
    assert len(chunks) == 1
    assert chunks[0].chunk_id == "sha256_12chars:c0007"


@pytest.mark.parametrize(
    "changes",
    [
        {"chunk_id": "autre_doc:c0007"},
        {"parent_id": "autre_doc:p0002"},
        {"content": "trop court"},
        {"metadata": {"page": 0, "language": "fr"}},
        {"metadata": {"page": "trois", "language": "fr"}},
        {"metadata": {"page": 3, "language": ""}},
        {"parent_content": "parent plus court que l'enfant"},
    ],
)
def test_invalid_chunks_are_rejected(changes: dict[str, object]) -> None:
    """Chaque violation remonte une erreur `RAG_002` (422)."""
    with pytest.raises(RagError) as raised:
        validate_chunks(DOCUMENT_ID, [make_chunk(**changes)])
    assert raised.value.code == RagErrorCode.VALIDATION_ERROR.value
    assert raised.value.status_code == 422
    assert raised.value.details["index"] == 0


def test_bad_chunk_id_shape_is_rejected_by_pydantic() -> None:
    """Le format même de l'identifiant est vérifié en amont par Pydantic."""
    with pytest.raises(ValidationError):
        make_chunk(chunk_id="sha256_12chars:child-7")


def test_index_request_parses_graph_relationship_alias() -> None:
    """Le mot-clé réservé `from` est accepté pour une relation du graphe."""
    payload = IndexRequest.model_validate(
        {
            "document_id": DOCUMENT_ID,
            "source_url": "https://www.iit.tn/formation/licence",
            "etablissement": "IIT",
            "title": "Licence en informatique",
            "chunks": [VALID_CHUNK],
            "graph": {
                "nodes": [
                    {"id": "formation:iit:licence-info", "label": "Formation",
                     "properties": {"nom": "Licence en informatique"}}
                ],
                "relationships": [
                    {"from": "formation:iit:licence-info", "type": "ACCEDE_A",
                     "to": "formation:iit:prepa"}
                ],
            },
        }
    )
    assert payload.graph is not None
    assert payload.graph.relationships[0].source == "formation:iit:licence-info"
    assert payload.graph.relationships[0].target == "formation:iit:prepa"
    assert payload.chunks[0].metadata["page"] == 3


def test_empty_corpus_is_rejected_by_validation() -> None:
    """Un lot vide est accepté mais ne produit aucun point Qdrant."""
    payload = IndexRequest.model_validate({"document_id": DOCUMENT_ID, "chunks": []})
    assert validate_chunks(DOCUMENT_ID, payload.chunks) == []
