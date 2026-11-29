"""Client HTTP vers Ollama (LLM local qwen2.5:7b-instruct).

Ce client est le **seul** point de génération de texte libre du service.
Il n'est jamais une source de vérité : le prompt inclut le contexte RAG et
impose de ne pas inventer. Si Ollama est indisponible, l'appel échoue
explicitement et le nœud de génération retombe sur une réponse déterministe
et prudente (jamais sur une réponse hallucinée).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger("smartcampus.ollama")


class OllamaError(RuntimeError):
    """Erreur de communication ou de génération avec Ollama."""


class OllamaClient:
    """Client minimal et asynchrone pour l'API `/api/generate` d'Ollama."""

    def __init__(self, base_url: str | None = None) -> None:
        """Initialise le client avec l'URL configurée (Docker : http://ollama:11434)."""
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")

    async def available(self, timeout: float = 3.0) -> bool:
        """Vérifie que le serveur Ollama répond (utilisé par /health/ready)."""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=1.5)) as client:
                reponse = await client.get(f"{self.base_url}/api/tags")
            return reponse.status_code < 400
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("Ollama indisponible : %s", exc)
            return False

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        fmt: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout: float | None = None,
    ) -> str:
        """Génère une réponse non streamée et la renvoie sous forme de texte.

        Args:
            prompt: prompt complet (déjà rendu avec le contexte RAG).
            system: prompt système de langue (fr / tn / arabizi).
            fmt: "json" pour forcer une sortie JSON (extraction de profil).
            max_tokens: limite de sortie, bornée par la configuration.
            temperature: température; basse par défaut pour limiter l'invention.
            timeout: délai maximal en secondes.

        Raises:
            OllamaError: si le serveur est indisponible ou renvoie une erreur.
        """
        charge: dict[str, Any] = {
            "model": settings.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": settings.OLLAMA_TEMPERATURE if temperature is None else temperature,
                "top_p": settings.OLLAMA_TOP_P,
                "num_predict": max_tokens or settings.OLLAMA_MAX_TOKENS,
            },
        }
        if system:
            charge["system"] = system
        if fmt:
            charge["format"] = fmt
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout or settings.OLLAMA_TIMEOUT_SECONDS, connect=2.0)
            ) as client:
                reponse = await client.post(f"{self.base_url}/api/generate", json=charge)
            reponse.raise_for_status()
            donnees = reponse.json()
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise OllamaError(f"Ollama indisponible: {exc}") from exc
        texte = str(donnees.get("response", "")).strip()
        if not texte:
            raise OllamaError("Ollama a renvoyé une réponse vide")
        return texte
