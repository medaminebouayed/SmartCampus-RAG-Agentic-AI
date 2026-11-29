"""Registre des extracteurs de contenu texte.

Le module :func:`extract_file` centralise la sélection de l'extracteur en
fonction de l'extension et du MIME réel fourni par le crawleur. Il garantit
un format de sortie unique pour la suite du pipeline.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from .docx_extractor import DocxExtractor
from .html_extractor import HTMLExtractor
from .pdf_extractor import PDFExtractor
from .text_extractor import TextExtractor

__all__ = [
    "PDFExtractor", "DocxExtractor", "HTMLExtractor", "TextExtractor", "extract_file",
]


def extract_file(file_path: str, mime: Optional[str] = None) -> Dict[str, Any]:
    """Extrait le texte d'un fichier selon son extension.

    Les exceptions des extracteurs sont volontairement laissées remonter : le
    runner les journalise et incrémente le compteur d'erreurs (aucun échec
    silencieux).
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        return PDFExtractor.extract(file_path)
    if ext == ".docx":
        return DocxExtractor.extract(file_path)
    if ext == ".doc":
        return DocxExtractor.extract_legacy(file_path)
    if ext == ".html" or ext == ".htm" or (mime and "html" in mime):
        with open(file_path, "r", encoding="utf-8", errors="replace") as handle:
            return HTMLExtractor.extract(handle.read(), source_url=file_path)
    if ext == ".txt":
        return TextExtractor.extract_txt(file_path)
    if ext == ".rtf":
        return TextExtractor.extract_rtf(file_path)
    if ext == ".odt":
        return TextExtractor.extract_odt(file_path)
    raise ValueError(f"Format non pris en charge: {ext or mime or 'inconnu'}")
