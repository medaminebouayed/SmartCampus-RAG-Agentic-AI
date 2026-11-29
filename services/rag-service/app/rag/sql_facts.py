"""
Faits structurés déterministes via `core-backend` (Phase 4 — Text-to-SQL).

Le RAG n'écrit jamais directement dans PostgreSQL : il appelle :

    GET {CORE_BACKEND_URL}/api/v1/internal/formations
    X-Internal-Token: {INTERNAL_SERVICE_TOKEN}

et formate **uniquement** les valeurs renvoyées par le backend. Aucun montant
de scolarité, aucune durée et aucun nom de formation n'est codé en dur ici :
c'est la règle anti-hallucination du contrat §5.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..core.config import Settings, get_settings
from ..core.errors import RagError, RagErrorCode
from .sparse import tokenize

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class SqlFact:
    """Fait tabulaire sourcé, converti en preuve pour le générateur."""

    text: str
    score: float
    data: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_excerpt: bool = False) -> dict[str, Any]:
        """Projection JSON pour `/rag/retrieve`."""
        result: dict[str, Any] = {
            "id": self.metadata.get("id", ""),
            "nom": self.data.get("nom", ""),
            "score": round(float(self.score), 4),
        }
        if include_excerpt:
            result["excerpt"] = self.text[:400]
        return result


class SqlFactsClient:
    """Client HTTP des faits déterministes exposés par `core-backend`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def endpoint(self) -> str:
        """URL absolue de l'endpoint interne (contrat §5)."""
        return f"{self.settings.core_backend_url.rstrip('/')}/api/v1/internal/formations"

    @property
    def headers(self) -> dict[str, str]:
        """En-tête d'authentification inter-services."""
        return {self.settings.internal_token_header: self.settings.internal_service_token}

    async def fetch_formations(self) -> list[dict[str, Any]]:
        """Récupère la liste des formations depuis la source de vérité SQL."""
        try:
            async with httpx.AsyncClient(timeout=self.settings.sql_timeout) as client:
                response = await client.get(self.endpoint, headers=self.headers)
                if response.status_code in (401, 403):
                    raise RagError(
                        "Jeton interne refusé par core-backend",
                        code=RagErrorCode.UNAUTHORIZED,
                        status_code=502,
                    )
                response.raise_for_status()
                payload = response.json()
        except RagError:
            raise
        except Exception as exc:  # pragma: no cover - dépend de core-backend
            logger.exception("Impossible de récupérer les formations structurées")
            raise RagError(
                f"Source SQL indisponible : {exc}",
                code=RagErrorCode.UNAVAILABLE,
                details={"endpoint": self.endpoint},
                status_code=503,
            ) from exc
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if not isinstance(items, list):  # pragma: no cover - contrat malformé
            raise RagError(
                "Réponse formations invalide (items doit être une liste)",
                code=RagErrorCode.UNAVAILABLE,
                status_code=502,
            )
        return [item for item in items if isinstance(item, dict)]

    @staticmethod
    def _format_fact(item: dict[str, Any]) -> str:
        """Construit un texte lisible à partir des seules données reçues."""
        nom = str(item.get("nom") or "formation")
        universite = str(item.get("universite") or "")
        parts = [f"Formation : {nom}" + (f" ({universite})" if universite else "")]
        description = item.get("description")
        if description:
            parts.append(f"Description : {str(description)[:500]}")

        # Tarifs : chaque valeur est lue dans la réponse du backend.
        for tarif in item.get("tarifs") or []:
            if not isinstance(tarif, dict):
                continue
            montant = tarif.get("montant")
            if montant is None:
                continue
            devise = tarif.get("devise") or ""
            periode = tarif.get("periode") or ""
            type_tarif = tarif.get("type_tarif") or "tarif"
            parts.append(
                f"Tarif {type_tarif} : {montant} {devise}".strip()
                + (f" / {periode}" if periode else "")
            )

        # Durées : là encore aucune valeur n'est supposée.
        duree = item.get("duree")
        if duree:
            parts.append(f"Durée : {duree}")
        for programme in (item.get("programmes") or [])[:4]:
            if not isinstance(programme, dict):
                continue
            annee = programme.get("annee")
            semestre = programme.get("semestre")
            duree_programme = programme.get("duree")
            if duree_programme or annee or semestre:
                label = "Programme"
                if annee is not None:
                    label += f" année {annee}"
                if semestre is not None:
                    label += f" semestre {semestre}"
                if duree_programme:
                    label += f" : {duree_programme}"
                parts.append(label)
        return ". ".join(parts) + "."

    async def fetch(self, query: str, top_k: int = 5) -> list[SqlFact]:
        """Filtre les formations par recouvrement lexical avec la question."""
        items = await self.fetch_formations()
        query_tokens = set(tokenize(query))
        facts: list[SqlFact] = []
        for item in items:
            name = str(item.get("nom") or "")
            university = str(item.get("universite") or "")
            description = str(item.get("description") or "")
            haystack = set(tokenize(f"{name} {university} {description}"))
            matched = query_tokens & haystack
            if not matched:
                continue
            score = len(matched) / max(len(query_tokens), 1)
            facts.append(
                SqlFact(
                    text=self._format_fact(item),
                    score=score,
                    data=dict(item),
                    metadata={
                        "id": item.get("id"),
                        # Identifiant du Document réellement persisté, fourni
                        # par le DTO core-backend (jamais reconstruit ici).
                        "document_id": str(item.get("document_id") or ""),
                        # `source_url` est résolu côté core depuis un Document
                        # persisté ; aucune URL n'est déduite d'un hostname ou
                        # du nom de l'université. Vide ⇒ fait non citable.
                        "url": str(item.get("url") or item.get("source_url") or "").strip(),
                        "nom": name,
                    },
                )
            )
        facts.sort(key=lambda fact: (-fact.score, str(fact.metadata.get("id", ""))))
        return facts[:top_k]

    async def health_check(self) -> bool:
        """Vérifie réellement l'endpoint interne et le jeton (pour `/health/ready`)."""
        await self.fetch_formations()
        return True
