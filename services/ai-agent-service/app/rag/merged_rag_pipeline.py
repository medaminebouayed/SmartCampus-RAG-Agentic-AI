"""
Compatibilité legacy : ancien point d'entrée RAG fusionné.

IMPORTANT :
- Ce module ne contient plus de corpus seedé, plus de faux tarifs, plus de
  retrieval in-process inventé.
- Toute la connaissance officielle provient exclusivement du `rag-service`
  via `RagClient` (CONTRACTS.md section 4).

Le nom `MergedRAGPipeline` est conservé pour compatibilité avec les anciens imports,
mais l'implémentation délègue désormais au service RAG.
"""

from __future__ import annotations

from typing import Any, Optional

from app.rag.client import RagClient, RagServiceError


class MergedRAGPipeline:
    """Adaptateur legacy déléguant au rag-service."""

    def __init__(self, rag_client: Optional[RagClient] = None) -> None:
        self.rag_client = rag_client or RagClient()

    async def execute_query(self, query: str, *, language: str = "fr", top_k: int = 6, explain: bool = False, conversation_id: int | None = None) -> dict[str, Any]:
        """Exécute une requête RAG via le rag-service."""
        try:
            data = await self.rag_client.query(
                query=query,
                language=language,
                top_k=top_k,
                explain=explain,
                conversation_id=conversation_id,
            )
            # Normalisation minimale pour anciens appelants.
            return {
                "response": data.get("answer", ""),
                "sources": data.get("sources", []),
                "route_taken": data.get("route", ""),
                "language_detected": language,
                "grounded": bool(data.get("grounded", False)),
                "raw": data,
            }
        except RagServiceError as exc:
            # Dégradation sûre : pas d'invention, message explicite.
            return {
                "response": (
                    "Je ne peux pas accéder au service de recherche documentaire pour le moment. "
                    "Je ne peux pas fournir de faits officiels non vérifiés. "
                    "Veuillez réessayer ou contacter l'administration IIT/ISB."
                ),
                "sources": [],
                "route_taken": "RAG_UNAVAILABLE",
                "language_detected": language,
                "grounded": False,
                "error": str(exc),
                "raw": {},
            }


# Alias explicite pour nouveaux usages.
RagPipeline = MergedRAGPipeline
