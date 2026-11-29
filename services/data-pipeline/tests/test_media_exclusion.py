"""Tests unitaires de l'exclusion stricte des médias et binaires."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from crawler.spider import EXCLUDED_EXTENSIONS, SmartCampusSpider, FORBIDDEN_MIME_PREFIXES


def test_all_media_extensions_are_excluded():
    """Images, vidéos, audios, archives et polices sont refusés par extension."""
    spider = SmartCampusSpider()
    for ext in (
        ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
        ".mp4", ".webm", ".avi", ".mov", ".mp3", ".wav", ".ogg",
        ".zip", ".exe", ".bin", ".woff2",
    ):
        assert ext in EXCLUDED_EXTENSIONS
        assert spider.is_excluded_media(f"https://iit.tn/assets/fichier{ext}") is True


def test_documents_are_not_excluded():
    """Les formats documentaires restent acceptés."""
    spider = SmartCampusSpider()
    for ext in (".pdf", ".docx", ".doc", ".txt", ".rtf", ".odt", ".html"):
        assert spider.is_excluded_media(f"https://iit.tn/docs/fichier{ext}") is False


def test_mime_prefix_guard_rejects_disguised_media(monkeypatch):
    """Même avec une extension autorisée, un MIME image/vidéo/audio est rejeté."""
    spider = SmartCampusSpider()
    monkeypatch.setattr(spider, "detect_mime", lambda data: "image/jpeg")
    kind, mime, _ = spider._classify("https://iit.tn/docs/fichier.pdf", b"fake", "application/pdf")
    assert kind is None
    assert any("image/" == prefix for prefix in FORBIDDEN_MIME_PREFIXES)


def test_mime_mismatch_rejects_document(monkeypatch):
    """Un .pdf dont le MIME réel est text/html est refusé (vérification réelle)."""
    spider = SmartCampusSpider()
    monkeypatch.setattr(spider, "detect_mime", lambda data: "text/html")
    kind, _, _ = spider._classify("https://iit.tn/docs/fichier.pdf", b"<html/>", "text/html")
    assert kind is None
