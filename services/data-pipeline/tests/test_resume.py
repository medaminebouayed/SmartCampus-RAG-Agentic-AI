"""Tests de reprise après incident du pipeline d'ingestion.

Les contrats structurés sont persistés avant publication et les identifiants
déjà publiés sont journalisés : un redémarrage ne doit pas rejouer Ollama.
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from pipeline_runner import DataPipelineRunner


def test_payloads_are_persisted_and_reloaded(tmp_path) -> None:
    """Les deux contrats d'un document sont rechargés depuis le disque."""
    runner = DataPipelineRunner(
        raw_data_dir=str(tmp_path / "scraped"),
        processed_output_dir=str(tmp_path / "processed"),
        skip_crawl=True,
        dry_run=True,
    )
    structured = {"document_id": "doc_1234", "entities": [{"entity_type": "formation"}]}
    index = {"document_id": "doc_1234", "chunks": [{"chunk_id": "c1"}], "graph": {}}

    assert runner._load_payloads("doc_1234") is None
    runner._write_payloads("doc_1234", structured, index)
    assert runner._load_payloads("doc_1234") == (structured, index)


def test_published_ids_survive_restart(tmp_path) -> None:
    """Le journal de publication est relu à la création d'un nouveau runner."""
    options = {
        "raw_data_dir": str(tmp_path / "scraped"),
        "processed_output_dir": str(tmp_path / "processed"),
        "skip_crawl": True,
        "dry_run": True,
    }
    premier = DataPipelineRunner(**options)
    premier._mark_published({"doc_1234", "doc_5678"})

    second = DataPipelineRunner(**options)
    assert second._load_published_ids() == {"doc_1234", "doc_5678"}
