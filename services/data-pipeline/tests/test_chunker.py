"""Tests unitaires du chunker hiérarchique conforme au contrat §3."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from preprocessor.chunker import HierarchicalChunker


def test_chunks_follow_contract_shape():
    """Chaque chunk porte les clés du contrat RAG et un préfixe contextuel."""
    chunker = HierarchicalChunker(parent_size=400, child_size=100)
    text = ("La licence en informatique prépare aux métiers du logiciel. " * 12)
    chunks = chunker.chunk_document(text, {
        "document_id": "abc123def456",
        "title": "Licence Informatique",
        "etablissement": "ISB",
        "language": "fr",
    })

    assert len(chunks) > 1
    first = chunks[0]
    assert set(("chunk_id", "parent_id", "content", "parent_content", "metadata")) <= set(first)
    assert first["chunk_id"].startswith("abc123def456:c")
    assert first["parent_id"].startswith("abc123def456:p")
    assert first["content"].startswith("[Établissement: ISB | Document: Licence Informatique]")
    assert first["parent_content"].startswith("[Établissement: ISB | Document: Licence Informatique]")
    assert first["metadata"]["language"] == "fr"
    assert first["metadata"]["etablissement"] == "ISB"


def test_children_are_smaller_than_parents():
    """Les enfants (~250) sont plus courts que leur parent (~1000), hors préfixe."""
    chunker = HierarchicalChunker()
    text = ("Le programme comprend algorithmique, bases de données et réseaux. " * 40)
    chunks = chunker.chunk_document(text, {
        "document_id": "sha12chars",
        "title": "Programme",
        "etablissement": "IIT",
    })
    assert chunks
    parent = chunks[0]["parent_content"]
    child = chunks[0]["content"]
    assert len(child) < len(parent)
    assert len(child.split("\n", 1)[1]) <= chunker.child_size + 20
