"""Package de structuration des documents en entités contractuelles.

Expose les modèles Pydantic, le client Ollama, le fallback déterministe et
l'orchestrateur :func:`Structurer.structure_document`.
"""

from .fallback import extract_fallback
from .graph import build_graph
from .grounding import is_excerpt, normalize_entity, normalize_text
from .llm import OllamaClient, OllamaError
from .models import (
    MIN_CONFIDENCE,
    ChunkContract,
    Entity,
    EntityType,
    IndexPayload,
    StructuredPayload,
    validate_entity,
)
from .structurer import Structurer, StructuringResult

__all__ = [
    "MIN_CONFIDENCE", "Entity", "EntityType", "StructuredPayload", "IndexPayload",
    "ChunkContract", "Structurer", "StructuringResult", "OllamaClient", "OllamaError",
    "extract_fallback", "normalize_entity", "normalize_text", "is_excerpt",
    "build_graph", "validate_entity",
]
