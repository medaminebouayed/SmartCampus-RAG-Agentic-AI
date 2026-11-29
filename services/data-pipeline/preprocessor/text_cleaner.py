"""Nettoyage de texte pour l'indexation RAG.

Étapes : normalisation Unicode NFKC, suppression des caractères invisibles,
dé-hyphenation des retours à la ligne, retrait du boilerplate (pagination,
bandeaux de navigation, mentions de téléchargement), puis normalisation des
espaces. Les accents sont **conservés** : NFKC compose les formes décomposées
sans appauvrir le français.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, List

#: Lignes purement navigationnelles ou promotionnelles, ignorées.
BOILERPLATE_PATTERNS: Iterable[str] = (
    r"^\s*page\s+\d+\s*(?:/|sur|of)\s*\d+\s*$",
    r"^\s*page\s+\d+\s*$",
    r"^\s*(www\.|https?://)\S+\s*$",
    r"^\s*(télécharger|telecharger|download|partager|share|imprimer|print)\s*$",
    r"^\s*(cookie|confidentialité|mentions légales|conditions d'utilisation)\b.*$",
    r"^\s*(université|universite)\s+nord[- ]?américaine\s+privée\s*$",
    r"^\s*all rights reserved\b.*$",
    r"^\s*[·•\-–—]{2,}\s*$",
)

_COMPILED_BOILERPLATE = tuple(re.compile(pattern, re.IGNORECASE) for pattern in BOILERPLATE_PATTERNS)


class TextCleaner:
    """Nettoie un texte brut issu d'un extracteur sans en modifier le sens."""

    @staticmethod
    def clean(text: str) -> str:
        """Retourne un texte normalisé et débarrassé du boilerplate."""
        if not text:
            return ""

        # NFKC : formes de compatibilité (ex. ligatures) puis suppression des
        # marqueurs d'ordre bidirectionnel et espaces insécables invisibles.
        normalized = unicodedata.normalize("NFKC", text)
        normalized = normalized.replace("\u200b", "").replace("\ufeff", "")
        normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
        normalized = normalized.replace("\u00a0", " ").replace("\u202f", " ")

        # Un mot coupé en fin de ligne ("ingénie-\nr") est recollé.
        normalized = re.sub(r"(\w)-\n(\w)", r"\1\2", normalized)

        lines: List[str] = []
        for raw_line in normalized.split("\n"):
            line = re.sub(r"[ \t]+", " ", raw_line).strip()
            if not line:
                continue
            if any(pattern.match(line) for pattern in _COMPILED_BOILERPLATE):
                continue
            # Pagination inline ("Page 1 / 4") également retirée.
            line = re.sub(r"(?i)\bpage\s+\d+\s*(?:/|sur|of)\s*\d+\b", "", line)
            line = re.sub(r"(?i)\buniversité\s+nord[- ]?américaine\s+privée\b", "", line, flags=re.IGNORECASE)
            line = line.strip()
            if line:
                lines.append(line)

        cleaned = "\n".join(lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned.strip()

    @staticmethod
    def clean_many(texts: Iterable[str]) -> List[str]:
        """Applique :meth:`clean` à une collection de textes."""
        return [TextCleaner.clean(item) for item in texts]
