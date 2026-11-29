"""Tests unitaires du publisher en mode dry-run (aucun HTTP)."""

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from publisher import StructuredPublisher
from structurer.models import ChunkContract, IndexPayload, StructuredPayload


def _payloads():
    """Construit des charges utiles minimales mais contractuelles."""
    structured = StructuredPayload(
        document_id="sha12chars",
        source_url="https://www.iit.tn/formation",
        etablissement="IIT",
        title="Licence en informatique",
        extracted_at="2026-11-28T10:00:00Z",
        entities=[{
            "entity_type": "formation",
            "match": {"nom": "Licence en informatique", "universite": "IIT"},
            "data": {"duree": "3 ans"},
            "confidence": 0.9,
            "evidence": "Licence en informatique — 3 ans",
        }],
    )
    index = IndexPayload(
        document_id="sha12chars",
        source_url="https://www.iit.tn/formation",
        etablissement="IIT",
        title="Licence en informatique",
        chunks=[ChunkContract.from_chunker({
            "chunk_id": "sha12chars:c0000",
            "parent_id": "sha12chars:p0000",
            "content": "Licence en informatique",
            "parent_content": "Licence en informatique — 3 ans",
            "metadata": {"page": 1, "section": "Général", "language": "fr"},
        })],
        graph={"nodes": [], "relationships": []},
    )
    return structured, index


def test_dry_run_writes_both_jsonl_files(tmp_path):
    """Le dry-run écrit exactement les payloads qui seraient envoyés en HTTP."""
    publisher = StructuredPublisher(dry_run=True, output_dir=str(tmp_path), token="")
    structured, index = _payloads()
    results = publisher.publish_document(structured, index)

    assert results["structured"]["entities"] == 1
    assert results["index"]["chunks"] == 1
    assert publisher.structured_path.exists()
    assert publisher.index_path.exists()

    structured_lines = [
        json.loads(line) for line in publisher.structured_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    index_lines = [
        json.loads(line) for line in publisher.index_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert structured_lines[0]["entities"][0]["entity_type"] == "formation"
    assert index_lines[0]["chunks"][0]["chunk_id"] == "sha12chars:c0000"
    assert index_lines[0]["graph"] == {"nodes": [], "relationships": []}


def test_missing_token_fails_loudly_in_http_mode(tmp_path):
    """Sans jeton interne, la publication HTTP échoue explicitement."""
    from publisher import PublishError

    try:
        StructuredPublisher(dry_run=False, output_dir=str(tmp_path), token="")
    except PublishError as exc:
        assert "INTERNAL_SERVICE_TOKEN" in str(exc)
    else:
        raise AssertionError("Une erreur aurait dû être levée sans jeton interne")
