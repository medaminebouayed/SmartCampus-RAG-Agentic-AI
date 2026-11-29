"""Découpage hiérarchique parent/enfant avec préfixe contextuel.

Chaque parent fait ~1000 caractères, chaque enfant ~250 caractères. Les deux
niveaux reçoivent le même préfixe ``[Établissement: … | Document: …]`` afin que
le retrieval retrouve le contexte institutionnel même sur un extrait court.

Le format de sortie respecte le contrat section 3 : ``chunk_id``, ``parent_id``,
``content``, ``parent_content`` et ``metadata.page/section/language``. La clé
supplémentaire ``full_parent_text`` est conservée pour compatibilité ascendante.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

#: Marqueurs de fin de phrase utilisés pour éviter de couper au milieu d'une idée.
_SENTENCE_END = re.compile(r"[.!?…]")


class HierarchicalChunker:
    """Produit des chunks parents et enfants bornés par des frontières naturelles."""

    def __init__(
        self,
        parent_size: int = 1000,
        child_size: int = 250,
        parent_overlap: int = 120,
        child_overlap: int = 40,
        language: str = "fr",
    ) -> None:
        if parent_size < 1 or child_size < 1:
            raise ValueError("Les tailles de chunks doivent être > 0")
        if child_size > parent_size:
            raise ValueError("child_size ne peut pas dépasser parent_size")
        self.parent_size = parent_size
        self.child_size = child_size
        self.parent_overlap = min(parent_overlap, parent_size - 1)
        self.child_overlap = min(child_overlap, child_size - 1)
        self.language = language

    @staticmethod
    def _best_cut(window: str, target: int) -> int:
        """Choisit une coupure proche de ``target`` (phrase, puis mot, puis brut)."""
        if len(window) <= target:
            return len(window)
        lower = max(1, int(target * 0.6))
        upper = min(len(window), target)

        sentence_cuts = [m.end() for m in _SENTENCE_END.finditer(window[:upper]) if m.end() >= lower]
        if sentence_cuts:
            return sentence_cuts[-1]

        segment = window[:upper]
        space_positions = [m.start() for m in re.finditer(r"\s", segment) if m.start() >= lower]
        if space_positions:
            return space_positions[-1]
        return upper

    def _windows(self, text: str, size: int, overlap: int) -> Iterator[Tuple[str, int, int]]:
        """Génère des fenêtres glissantes en respectant les frontières naturelles."""
        start = 0
        length = len(text)
        while start < length:
            end = min(length, start + size)
            if end < length:
                end = start + self._best_cut(text[start:end], size)
                end = max(start + 1, end)
            piece = text[start:end].strip()
            if piece:
                yield piece, start, end
            if end >= length:
                break
            next_start = max(end - overlap, start + 1)
            start = next_start

    def _section_for(self, offset: int, total: int, sections: Sequence[Dict[str, Any]]) -> str:
        """Retrouve le titre de section le plus proche d'une position dans le texte."""
        if not sections or total <= 0:
            return "Général"
        ratio = offset / total
        best = "Général"
        best_distance = float("inf")
        for index, section in enumerate(sections):
            heading = str(section.get("heading") or "Général")
            section_ratio = index / max(1, len(sections))
            distance = abs(section_ratio - ratio)
            if distance < best_distance:
                best_distance = distance
                best = heading
        return best

    def _page_for(
        self,
        offset: int,
        total: int,
        pages: Sequence[Dict[str, Any]],
        fallback: Optional[int],
    ) -> Optional[int]:
        """Estime la page d'après la position relative dans le document."""
        if not pages or total <= 0:
            return fallback
        ratio = min(0.999999, max(0.0, offset / total))
        index = min(len(pages) - 1, int(ratio * len(pages)))
        return int(pages[index].get("page_number") or fallback or index + 1)

    def chunk_document(
        self,
        text: str,
        document_metadata: Dict[str, Any],
        sections: Optional[Sequence[Dict[str, Any]]] = None,
        pages: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Découpe un texte nettoyé en chunks hiérarchiques contractuels."""
        if not text or not text.strip():
            return []

        doc_id = str(document_metadata.get("document_id") or "doc")
        title = str(document_metadata.get("title") or "Document académique")
        establishment = str(document_metadata.get("etablissement") or "IIT")
        language = str(document_metadata.get("language") or self.language)
        context = f"[Établissement: {establishment} | Document: {title}]\n"

        section_list = list(sections or [])
        page_list = list(pages or [])
        total = len(text)
        chunks: List[Dict[str, Any]] = []
        child_counter = 0

        for parent_index, (parent_text, p_start, p_end) in enumerate(
            self._windows(text, self.parent_size, self.parent_overlap)
        ):
            parent_id = f"{doc_id}:p{parent_index:04d}"
            parent_content = context + parent_text
            section = self._section_for(p_start, total, section_list)
            page = self._page_for(p_start, total, page_list, document_metadata.get("page"))

            for child_text, c_start, _ in self._windows(parent_text, self.child_size, self.child_overlap):
                child_counter += 1
                chunk_id = f"{doc_id}:c{child_counter:04d}"
                metadata: Dict[str, Any] = {
                    "page": page,
                    "section": section,
                    "language": language,
                    "document_id": doc_id,
                    "title": title,
                    "etablissement": establishment,
                    "parent_index": parent_index,
                    "child_index": child_counter - 1,
                    "offset": p_start + c_start,
                }
                chunks.append({
                    "chunk_id": chunk_id,
                    "parent_id": parent_id,
                    "content": context + child_text,
                    "parent_content": parent_content,
                    "full_parent_text": parent_content,  # compatibilité ascendante
                    "metadata": metadata,
                })

        return chunks
