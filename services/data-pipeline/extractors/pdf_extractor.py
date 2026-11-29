"""Extracteur PDF basé sur :mod:`pypdf`.

Le PDF est une suite de pages : on conserve la numérotation de page dans le
résultat afin que le contrat RAG puisse renseigner ``metadata.page``. Les
tableaux ne sont pas extraits par pypdf ; on les infèreheuristiquement depuis
le texte en mode ``layout`` (colonnes séparées par au moins deux espaces).

Aucune image n'est extraite ni conservée : le pipeline ne traite que du texte.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from pypdf import PdfReader


class PDFExtractor:
    """Extrait le texte, les sections et les tableaux d'un fichier PDF."""

    @staticmethod
    def _tables_from_layout(text: str, page_number: int) -> List[Dict[str, Any]]:
        """Détecte les blocs de lignes tabulaires dans une page.

        Heuristique documentée : une ligne avec au moins deux cellules séparées
        par des espaces multiples, un pipe ou une tabulation est considérée
        comme une ligne de tableau. Les lignes consécutives sont regroupées.
        """
        rows: List[List[str]] = []
        current: List[List[str]] = []

        def flush() -> None:
            if len(current) >= 2:
                tables.append({
                    "page": page_number,
                    "rows": [list(row) for row in current],
                })
            current.clear()

        tables: List[Dict[str, Any]] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                flush()
                continue
            cells = [c.strip() for c in re.split(r"\s{2,}|\t|\|", stripped) if c.strip()]
            if len(cells) >= 2:
                current.append(cells)
            else:
                flush()
        flush()
        return tables

    @staticmethod
    def extract(file_path: str) -> Dict[str, Any]:
        """Retourne un dictionnaire normalisé, sans aucune donnée binaire."""
        reader = PdfReader(file_path)
        pages_content: List[Dict[str, Any]] = []
        full_text_parts: List[str] = []
        all_tables: List[Dict[str, Any]] = []
        sections: List[Dict[str, Any]] = []

        for page_idx, page in enumerate(reader.pages, start=1):
            # Le mode layout préserve les colonnes ; on replie sur le mode par
            # défaut pour les PDF dont l'extracteur layout échoue.
            try:
                text = page.extract_text(extraction_mode="layout") or ""
            except (TypeError, ValueError):  # version pypdf plus ancienne
                text = page.extract_text() or ""
            if not text.strip():
                text = page.extract_text() or ""
            text_clean = text.strip()
            if not text_clean:
                continue

            tables = PDFExtractor._tables_from_layout(text_clean, page_idx)
            all_tables.extend(tables)

            pages_content.append({
                "page_number": page_idx,
                "text": text_clean,
                "tables": tables,
            })
            sections.append({"heading": f"Page {page_idx}", "text": text_clean})
            full_text_parts.append(text_clean)

        return {
            "extractor": "pdf",
            "file_path": file_path,
            "mime": "application/pdf",
            "title": os.path.basename(file_path),
            "total_pages": len(reader.pages),
            "full_text": "\n\n".join(full_text_parts),
            "pages": pages_content,
            "sections": sections,
            "tables": all_tables,
        }
