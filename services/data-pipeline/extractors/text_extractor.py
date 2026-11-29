"""Extracteurs pour TXT, RTF et ODT.

Ces formats sont acceptés par le crawleur : ils doivent donc être traités sans
dépendance lourde. Le RTF est décodé par un petit analyseur de mots de contrôle
(``\\par``, ``\\uN`` ...) et l'ODT est lu comme une archive ZIP contenant
``content.xml``. Dans tous les cas, les médias embarqués sont ignorés.
"""

from __future__ import annotations

import os
import re
import zipfile
from typing import Any, Dict, List

from bs4 import BeautifulSoup


class TextExtractor:
    """Extrait le texte de fichiers ``.txt``, ``.rtf`` et ``.odt``."""

    @staticmethod
    def extract_txt(file_path: str) -> Dict[str, Any]:
        """Lit un fichier texte brut en tolérant les encodages imparfaits."""
        with open(file_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        return TextExtractor._wrap(file_path, "txt", "text/plain", text)

    @staticmethod
    def rtf_to_text(raw: str) -> str:
        """Convertit un RTF en texte en interprétant les mots de contrôle utiles.

        Les groupes ``fonttbl``/``colortbl``/``pict`` sont ignorés (ils ne
        contiennent que de la mise en forme ou des images). Les séquences
        ``\\uNNNN`` sont converties en caractères Unicode.
        """
        out: List[str] = []
        ignore_stack: List[bool] = []
        i = 0
        length = len(raw)

        while i < length:
            char = raw[i]
            if char == "{":
                ignore_stack.append(ignore_stack[-1] if ignore_stack else False)
                i += 1
                continue
            if char == "}":
                if ignore_stack:
                    ignore_stack.pop()
                i += 1
                continue
            if ignore_stack and ignore_stack[-1]:
                i += 1
                continue
            if char != "\\":
                out.append(char)
                i += 1
                continue

            # Séquence Unicode : \u12345? (le ? est un caractère de repli).
            unicode_match = re.match(r"\\u(-?\d+)\s*\??", raw[i:])
            if unicode_match:
                code = int(unicode_match.group(1)) % 65536
                out.append(chr(code))
                i += unicode_match.end()
                continue

            # Caractère échappé (\{ , \} , \\).
            escaped = re.match(r"\\([\\{}])", raw[i:])
            if escaped:
                out.append(escaped.group(1))
                i += escaped.end()
                continue

            control = re.match(r"\\([a-zA-Z]+)(-?\d+)?\s?", raw[i:])
            if control:
                word = control.group(1).lower()
                if word in {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object"}:
                    if ignore_stack:
                        ignore_stack[-1] = True
                elif word in {"par", "line", "sect"}:
                    out.append("\n")
                elif word == "tab":
                    out.append("\t")
                elif word in {"u", "f", "fcharset", "ansicpg"}:
                    pass
                i += control.end()
                continue

            out.append(char)
            i += 1

        text = "".join(out)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @staticmethod
    def extract_rtf(file_path: str) -> Dict[str, Any]:
        """Lit un RTF et retourne le texte décodé."""
        with open(file_path, "r", encoding="cp1252", errors="replace") as handle:
            raw = handle.read()
        return TextExtractor._wrap(file_path, "rtf", "text/rtf", TextExtractor.rtf_to_text(raw))

    @staticmethod
    def extract_odt(file_path: str) -> Dict[str, Any]:
        """Lit ``content.xml`` d'un ODT et extrait paragraphes et tableaux."""
        with zipfile.ZipFile(file_path) as archive:
            xml_bytes = archive.read("content.xml")
        soup = BeautifulSoup(xml_bytes, "xml")

        tables: List[Dict[str, Any]] = []
        for index, table_node in enumerate(soup.find_all("table:table"), start=1):
            rows: List[List[str]] = []
            for row_node in table_node.find_all("table:table-row"):
                cells = [
                    cell.get_text(" ", strip=True)
                    for cell in row_node.find_all(["table:table-cell", "table:covered-table-cell"])
                ]
                if any(cells):
                    rows.append(cells)
            if rows:
                tables.append({"page": None, "index": index, "rows": rows})
        for table_node in soup.find_all("table:table"):
            table_node.decompose()

        blocks: List[str] = []
        sections: List[Dict[str, Any]] = []
        current_heading = "Général"
        for node in soup.find_all(["text:h", "text:p"]):
            text = node.get_text(" ", strip=True)
            if not text:
                continue
            if node.name == "text:h":
                sections.append({"heading": text, "text": ""})
                current_heading = text
            blocks.append(text)
        sections.append({"heading": current_heading, "text": "\n".join(blocks)})
        for table in tables:
            sections.append({
                "heading": f"Tableau {table['index']}",
                "text": "\n".join(" | ".join(row) for row in table["rows"]),
            })

        return TextExtractor._wrap(
            file_path, "odt", "application/vnd.oasis.opendocument.text",
            "\n\n".join(blocks + ["\n".join(" | ".join(r) for r in t["rows"]) for t in tables]),
            sections=sections,
            tables=tables,
        )

    @staticmethod
    def _wrap(
        file_path: str,
        extractor: str,
        mime: str,
        text: str,
        sections: Optional[List[Dict[str, Any]]] = None,
        tables: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Construit la structure de résultat commune à tous les extracteurs."""
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), os.path.basename(file_path))
        return {
            "extractor": extractor,
            "file_path": file_path,
            "mime": mime,
            "title": first_line,
            "full_text": text,
            "sections": sections or ([{"heading": first_line, "text": text}] if text else []),
            "tables": tables or [],
        }
