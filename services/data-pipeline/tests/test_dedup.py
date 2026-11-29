"""Tests unitaires de la déduplication SHA-256 et du manifeste de provenance."""

import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from crawler.spider import SmartCampusSpider


def test_same_content_two_urls_is_deduplicated(tmp_path):
    """Deux URL différentes pointant le même octet ne produisent qu'une seule entrée."""
    spider = SmartCampusSpider(output_dir=str(tmp_path), max_depth=0)
    payload = b"Programme officiel -Licence informatique- 2026"

    first = spider.ingest_bytes(
        "https://iit.tn/docs/programme.pdf", payload, "application/pdf", title="Programme 2026"
    )
    second = spider.ingest_bytes(
        "https://iit.tn/autre-copie.pdf", payload, "application/pdf", title="Copie"
    )

    assert first is not None
    assert second is None
    assert len(spider.documents) == 1

    lines = [line for line in spider.manifest_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["sha256"] == hashlib.sha256(payload).hexdigest()
    assert record["document_id"] == record["sha256"][:12]
    assert record["url"] == "https://iit.tn/docs/programme.pdf"
    assert record["institution"] == "IIT"
    assert record["bytes"] == len(payload)
    assert record["crawled_at"].endswith("Z")
    assert {"url", "title", "institution", "crawled_at", "sha256", "mime", "bytes"} <= set(record)
    assert os.path.exists(record["file_path"])
