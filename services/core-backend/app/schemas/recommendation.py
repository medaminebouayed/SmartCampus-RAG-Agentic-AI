"""Compatibilité : anciens noms de DTO recommandation (voir ``recommendations.py``)."""

from app.schemas.recommendations import (
    RecommendationDecisionRequest as RecommendationRejectRequest,
    RecommendationDecisionRequest as RecommendationUpdate,
    RecommendationResponse,
)

__all__ = [
    "RecommendationResponse", "RecommendationUpdate", "RecommendationRejectRequest",
]
