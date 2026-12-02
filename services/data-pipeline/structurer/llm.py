"""Client HTTP Ollama (qwen2.5:7b-instruct) pour la structuration.

Le modèle reçoit un prompt strict : il ne doit produire que du JSON, ne jamais
inventer de valeur et citer un extrait exact pour chaque champ. La generation
est synchrone (``requests``) car la structuration est appelée une fois par
document dans le runner asynchrone, hors de la boucle d'événements.

Aucune erreur HTTP n'est avalée : :class:`OllamaError` remonte à l'orchestrateur
qui journalise la panne et bascule sur le fallback déterministe.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger("smartcampus.structurer.llm")

DEFAULT_MODEL = "qwen2.5:7b-instruct"
DEFAULT_BASE_URL = "http://ollama:11434"

#: Prompt unique, volontairement conservateur sur l'ancrage des valeurs.
STRICT_PROMPT = """Tu es un extracteur d'informations académiques pour SmartCampus.
Tu reçois un document prose et tu dois retourner UNIQUEMENT un tableau JSON d'entités.

RÈGLES ABSOLUES :
1. N'invente AUCUNE valeur. Chaque valeur doit apparaître littéralement dans le document.
2. Pour chaque entité, le champ "evidence" doit être un extrait EXACT (≤500 caractères) du document, contenant les valeurs de "match" et de "data".
3. Si une information n'est pas dans le document, omets le champ ou l'entité entière.
4. entity_type doit être l'un de : formation, tarif, specialite, programme, matiere, equivalence, faq.
5. "confidence" est un nombre entre 0 et 1 ; utilise 0.90 pour une citation directe, 0.70 pour une inférence simple.
6. Le document peut décrire une formation existante OU une toute nouvelle formation : produis des entités bien formées dans les deux cas.
7. Ne mets aucun commentaire, aucun markdown, aucun texte autour du JSON.

FORMAT de chaque élément :
{"entity_type":"formation","match":{"nom":"...","universite":"..."},"data":{"description":"...","duree":"3 ans"},"confidence":0.91,"evidence":"extrait exact ≤500 chars"}
{"entity_type":"tarif","match":{"formation_nom":"...","type_tarif":"fraisNational"},"data":{"montant":5400,"devise":"DT","periode":"an"},"confidence":0.88,"evidence":"extrait exact ≤500 chars"}
{"entity_type":"programme","match":{"formation_nom":"...","annee":1,"semestre":1},"data":{"matieres":[{"nom":"Algorithmique","coefficient":4,"volumeHoraire":48}]},"confidence":0.82,"evidence":"extrait exact ≤500 chars"}

Établissement: {etablissement}
Titre: {title}

DOCUMENT :
{text}

TABLEAU JSON :"""


class OllamaError(RuntimeError):
    """Erreur de communication ou de parsing avec Ollama."""


class OllamaClient:
    """Client minimal de ``POST /api/generate`` avec mode JSON."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> None:
        base = (base_url or os.environ.get("OLLAMA_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        if base.endswith("/api"):
            base = base[:-4]
        self.base_url = base
        self.model = model or os.environ.get("OLLAMA_MODEL") or DEFAULT_MODEL
        try:
            env_timeout = int(os.environ.get("OLLAMA_TIMEOUT", "180"))
        except (TypeError, ValueError):
            env_timeout = 180
        self.timeout = timeout if timeout is not None else env_timeout
        self.endpoint = f"{self.base_url}/api/generate"

    @staticmethod
    def _extract_array(content: str) -> List[Dict[str, Any]]:
        """Isole le tableau JSON, même si le modèle ajoute des balises markdown."""
        text = (content or "").strip()
        if text.startswith("```"):
            text = re_strip_fences(text)
        start = text.find("[")
        end = text.rfind("]")
        if start >= 0 and end > start:
            brut = text[start:end + 1]
        else:
            # Certains modèles répondent avec un objet unique au lieu d'un
            # tableau : on l'accepte plutôt que de basculer inutilement sur le
            # fallback déterministe.
            brut = text
        try:
            parsed = json.loads(brut)
        except json.JSONDecodeError as exc:
            raise OllamaError(f"JSON invalide retourné par Ollama: {exc}") from exc
        if isinstance(parsed, dict):
            parsed = parsed.get("entities") or [parsed]
        if not isinstance(parsed, list):
            raise OllamaError("Format de réponse Ollama inattendu")
        return [item for item in parsed if isinstance(item, dict)]

    def generate_entities(
        self,
        text: str,
        etablissement: str,
        title: str,
        max_chars: int = 12000,
    ) -> List[Dict[str, Any]]:
        """Appelle le LLM et retourne une liste d'entités brutes à valider."""
        # Remplacement explicite plutôt que str.format : le prompt contient des
        # objets JSON littéraux dont les accolades ne doivent pas être
        # interprétées comme des champs de formatage.
        prompt = (
            STRICT_PROMPT
            .replace("{etablissement}", str(etablissement))
            .replace("{title}", str(title)[:200])
            .replace("{text}", str(text)[:max_chars])
        )
        payload: Dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "format": "json",  # mode JSON natif d'Ollama
            "options": {"temperature": 0.0, "num_predict": 2048},
        }
        try:
            response = requests.post(self.endpoint, json=payload, timeout=self.timeout)
            response.raise_for_status()
        except requests.RequestException as exc:
            raise OllamaError(f"Ollama indisponible ({self.endpoint}): {exc}") from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise OllamaError("Réponse Ollama non-JSON") from exc
        content = body.get("response")
        if content is None:
            content = (body.get("message") or {}).get("content", "")
        entities = self._extract_array(str(content))
        logger.info("Ollama a retourné %d entité(s) brute(s)", len(entities))
        return entities


def re_strip_fences(text: str) -> str:
    """Retire les balises ```json ... ``` ajoutées par certains modèles."""
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines)
