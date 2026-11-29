"""Extracteur HTML basé sur BeautifulSoup.

Les éléments non textuels (``script``, ``style``, ``nav``, ``footer``, ``img``,
``svg`` ...) sont supprimés avant extraction : le pipeline n'indexe jamais
d'images, de scripts ou de balises de navigation. Les tableaux sont convertis
en lignes ``|`` afin que le structuration LLM puisse lire les programmes et
les grilles tarifaires.
"""

from __future__ import annotations

from typing import Any, Dict, List

from bs4 import BeautifulSoup

#: Balises supprimées car sans valeur documentaire pour le RAG.
BOILERPLATE_TAGS = (
    "script", "style", "nav", "footer", "header", "noscript", "iframe",
    "form", "button", "img", "svg", "picture", "video", "audio", "canvas",
    "template", "aside",
)


class HTMLExtractor:
    """Extrait titre, texte lisible et tableaux d'une page HTML."""

    @staticmethod
    def extract(html_content: str, source_url: str = "") -> Dict[str, Any]:
        """Retourne un dictionnaire normalisé ``{"title", "full_text", ...}``."""
        soup = BeautifulSoup(html_content or "", "html.parser")

        title_node = soup.find("title")
        title = title_node.get_text(" ", strip=True) if title_node else "Page Web"

        # Les tableaux sont lus avant la suppression des balises pour ne pas
        # perdre les grilles horaires / tarifaires.
        tables: List[Dict[str, Any]] = []
        for index, table_node in enumerate(soup.find_all("table"), start=1):
            rows: List[List[str]] = []
            for row in table_node.find_all("tr"):
                cells = [
                    cell.get_text(" ", strip=True)
                    for cell in row.find_all(("th", "td"))
                ]
                if any(cells):
                    rows.append(cells)
            if rows:
                tables.append({"page": None, "index": index, "rows": rows})

        for element in soup(BOILERPLATE_TAGS):
            element.decompose()
        # Le contenu des tableaux est déjà représenté dans ``tables``.
        for element in soup.find_all("table"):
            element.decompose()

        blocks: List[str] = []
        sections: List[Dict[str, Any]] = []
        current_heading = "Général"
        current_parts: List[str] = []

        for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li"]):
            text = tag.get_text(" ", strip=True)
            if len(text) < 3:  # fragments de navigation / puces vides
                continue
            # Les titres font partie du contenu indexable : ils sont ajoutés
            # au texte complet ET utilisés comme frontières de sections.
            blocks.append(text)
            if tag.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                if current_parts:
                    sections.append({"heading": current_heading, "text": "\n".join(current_parts)})
                    current_parts.clear()
                current_heading = text
                sections.append({"heading": text, "text": ""})
            else:
                current_parts.append(text)

        if current_parts:
            sections.append({"heading": current_heading, "text": "\n".join(current_parts)})

        table_text = [
            "\n".join(" | ".join(row) for row in table["rows"])
            for table in tables
        ]
        full_text_parts = blocks + table_text

        return {
            "extractor": "html",
            "source_url": source_url,
            "file_path": source_url,
            "mime": "text/html",
            "title": title,
            "full_text": "\n\n".join(full_text_parts),
            "sections": sections,
            "tables": tables,
        }
