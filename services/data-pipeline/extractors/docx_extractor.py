"""Extracteurs DOCX (python-docx) et DOC legacy (antiword).

On parcourt le document **dans l'ordre réel des blocs** grâce à
``Document.iter_inner_content`` (paragraphes et tableaux entrelacés). Les
titres servent de sections ; les tableaux sont convertis en lignes de cellules.
Les images éventuellement présentes dans le fichier sont totalement ignorées.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph


class DocxExtractor:
    """Extrait texte, titres et tableaux d'un document Word."""

    @staticmethod
    def _table_as_rows(table: Table) -> List[List[str]]:
        """Convertit un tableau Word en matrice de texte (sans mise en forme)."""
        rows: List[List[str]] = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                rows.append(cells)
        return rows

    @staticmethod
    def extract(file_path: str) -> Dict[str, Any]:
        """Extrait un ``.docx`` en conservant l'ordre des blocs."""
        document = docx.Document(file_path)
        sections: List[Dict[str, Any]] = []
        tables: List[Dict[str, Any]] = []
        full_text_parts: List[str] = []
        current_heading = "Général"
        current_paragraphs: List[str] = []

        def flush_section() -> None:
            if current_paragraphs:
                sections.append({
                    "heading": current_heading,
                    "text": "\n".join(current_paragraphs),
                })
                current_paragraphs.clear()

        # ``iter_inner_content`` existe depuis python-docx 1.x ; le fallback
        # garde le service importable avec une version légèrement antérieure.
        blocks: List[Any]
        if hasattr(document, "iter_inner_content"):
            blocks = list(document.iter_inner_content())
        else:  # pragma: no cover - compatibilité
            blocks = list(document.paragraphs) + list(document.tables)

        for block in blocks:
            if isinstance(block, Table):
                rows = DocxExtractor._table_as_rows(block)
                if not rows:
                    continue
                table_index = len(tables) + 1
                tables.append({"page": None, "index": table_index, "rows": rows})
                table_text = "\n".join(" | ".join(row) for row in rows)
                flush_section()
                sections.append({"heading": f"Tableau {table_index}", "text": table_text})
                full_text_parts.append(table_text)
                continue

            if not isinstance(block, Paragraph):
                continue
            text = block.text.strip()
            if not text:
                continue
            style_name = (block.style.name if block.style else "") or ""
            if "Heading" in style_name or "Titre" in style_name:
                flush_section()
                current_heading = text
                full_text_parts.append(text)
            else:
                current_paragraphs.append(text)
                full_text_parts.append(text)

        flush_section()

        return {
            "extractor": "docx",
            "file_path": file_path,
            "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "title": os.path.basename(file_path),
            "full_text": "\n\n".join(full_text_parts),
            "sections": sections,
            "tables": tables,
        }

    @staticmethod
    def extract_legacy(file_path: str) -> Dict[str, Any]:
        """Extrait un ``.doc`` (format OLE binaire) via l'utilitaire ``antiword``.

        python-docx ne lit pas le format legacy ; on délègue donc à antiword
        (installé dans l'image Docker). Si l'outil manque, l'erreur est explicite
        et remontée au pipeline : on ne retourne jamais un texte vide silencieux.
        """
        if shutil.which("antiword") is None:
            raise RuntimeError(
                "antiword est requis pour extraire les fichiers .doc legacy"
            )
        completed = subprocess.run(
            ["antiword", file_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=True,
        )
        text = completed.stdout.decode("utf-8", errors="replace").strip()
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), os.path.basename(file_path))
        return {
            "extractor": "doc-legacy",
            "file_path": file_path,
            "mime": "application/msword",
            "title": first_line,
            "full_text": text,
            "sections": [{"heading": first_line, "text": text}] if text else [],
            "tables": [],
        }
