"""Pré-télécharge les modèles sentence-transformers dans le volume HF_HOME.

Ce script est exécuté par le service one-shot ``rag-model-init`` avant le
démarrage de rag-service. Il garantit que la première requête RAG n'attend pas
un téléchargement réseau et que l'échec est explicite si Hugging Face est
inaccessible (aucun embedding factice en production).
"""

from __future__ import annotations

from app.core.config import get_settings


def main() -> None:
    settings = get_settings()
    from sentence_transformers import CrossEncoder, SentenceTransformer

    SentenceTransformer(settings.embedding_model_name, device=settings.embedding_device)
    if settings.reranker_enabled:
        CrossEncoder(settings.reranker_model_name, device=settings.reranker_device)
    print("RAG_MODELS_READY")


if __name__ == "__main__":
    main()
