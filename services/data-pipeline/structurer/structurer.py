"""Orchestration de la structuration : LLM strict puis fallback déterministe.

Entrée : texte nettoyé + métadonnées de provenance.
Sortie  : entités conformes au contrat section 2, graphe conforme section 3,
et un décompte des entités rejetées (preuve manquante, confiance trop faible...).

Les documents peuvent décrire des formations **existantes ou nouvelles** : ce
service ne décide pas de l'upsert, il produit uniquement des entités bien
formées et ancrées ; core-backend se charge de créer ou mettre à jour.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .fallback import extract_fallback
from .graph import build_graph
from .grounding import normalize_entity
from .llm import OllamaClient, OllamaError
from .models import MIN_CONFIDENCE, Entity

logger = logging.getLogger("smartcampus.structurer")


@dataclass
class StructuringResult:
    """Résultat d'une structuration, avec compteurs de diagnostic."""

    entities: List[Entity] = field(default_factory=list)
    graph: Dict[str, List[Dict[str, Any]]] = field(default_factory=lambda: {"nodes": [], "relationships": []})
    source: str = "none"  # "llm" | "fallback" | "none"
    raw_count: int = 0
    dropped_count: int = 0
    low_confidence_count: int = 0


class Structurer:
    """Transforme un texte nettoyé en entités structurées validées."""

    def __init__(
        self,
        backend: Optional[str] = None,
        ollama_base_url: Optional[str] = None,
        model: Optional[str] = None,
        min_confidence: float = MIN_CONFIDENCE,
    ) -> None:
        # "auto" essaie le LLM puis replie ; "llm" et "fallback" forcent un chemin.
        self.backend = (backend or os.environ.get("STRUCTURE_BACKEND") or "auto").lower()
        if self.backend not in {"auto", "llm", "fallback"}:
            raise ValueError("STRUCTURE_BACKEND doit être auto, llm ou fallback")
        self.min_confidence = min_confidence
        self.client = OllamaClient(base_url=ollama_base_url, model=model)

    def _raw_from_llm(self, text: str, etablissement: str, title: str) -> List[Dict[str, Any]]:
        """Appelle Ollama ; lève à la moindre erreur (jamais de retour silencieux)."""
        return self.client.generate_entities(text, etablissement, title)

    def structure_document(
        self,
        text: str,
        metadata: Dict[str, Any],
    ) -> StructuringResult:
        """Structure un document et filtre les entités non ancrées ou peu sûres."""
        etablissement = str(metadata.get("etablissement") or "IIT")
        title = str(metadata.get("title") or "Document académique")
        result = StructuringResult()

        raw: List[Dict[str, Any]] = []
        if self.backend in {"auto", "llm"}:
            try:
                raw = self._raw_from_llm(text, etablissement, title)
                result.source = "llm"
            except OllamaError as exc:
                # Panne réseau ou modèle absent : on le journalise explicitement
                # puis on utilise le fallback (sauf en mode strict "llm").
                logger.warning("Structuration LLM indisponible: %s", exc)
                result.source = "fallback" if self.backend == "auto" else "llm"
                if self.backend == "llm":
                    return result

        if not raw and self.backend in {"auto", "fallback"}:
            raw = extract_fallback(text, metadata)
            result.source = "fallback"

        result.raw_count = len(raw)
        for item in raw:
            entity = normalize_entity(item, text, metadata)
            if entity is None:
                result.dropped_count += 1
                continue
            if not entity.is_acceptable(self.min_confidence):
                result.low_confidence_count += 1
                continue
            result.entities.append(entity)

        result.graph = build_graph(result.entities, etablissement)
        logger.info(
            "Structuration %s: %d brute(s) -> %d retenue(s), %d rejetée(s), %d sous seuil",
            result.source, result.raw_count, len(result.entities),
            result.dropped_count, result.low_confidence_count,
        )
        return result
