"""
Multi-Query, décomposition et recherche à deux sauts (Phase 3).

Trois capacités :

1. `generate_variants` : 3 à 4 reformulations LLM de la question, enrichies
   de synonymes métier et de la normalisation arabizi → français. Elles
   alimentent le RAG-Fusion (RRF sur chaque variante).
2. `decompose` : coupe une question comparative (« différence entre X et Y »)
   en sous-questions indépendantes.
3. `two_hop` : pour chaque sous-question, récupère d'abord les documents
   les documents initiaux puis suit une relation (prérequis / passerelle /
   débouché) afin de retrouver les informations non mentionnées dans la
   question initiale.

Le LLM est optionnel : en son absence (tests hors ligne, panne Ollama), des
règles déterministes produisent des variantes exploitables et la décomposition
reste identique.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence

from .router import normalize_arabizi

logger = logging.getLogger(__name__)

RetrieveFn = Callable[[str], Awaitable[Sequence[Any]] | Sequence[Any]]

# Synonymes métier utilisés comme repli et comme complément des variantes LLM.
_SYNONYMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bformation\b", re.I), "programme d'études"),
    (re.compile(r"\bprépa\b|\bprepa\b", re.I), "classe préparatoire"),
    (re.compile(r"\btarif\b|\bfrais\b", re.I), "frais de scolarité"),
    (re.compile(r"\badmission\b", re.I), "conditions d'admission"),
    (re.compile(r"\bdébouché\b|\bdebouche\b", re.I), "débouchés professionnels"),
    (re.compile(r"\bprérequis\b|\bprerequis\b", re.I), "conditions d'accès"),
)

_RELATION_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(prérequis|prerequis|accès|acces)\b", re.I), "prérequis"),
    (re.compile(r"\b(passerelle|équivalence|equivalence)\b", re.I), "passerelles"),
    (re.compile(r"\b(débouché|debouche|débouchés|debouches)\b", re.I), "débouchés"),
)


async def _call_llm(
    llm: Any | None, prompt: str, *, system: str, temperature: float = 0.3
) -> str | None:
    """Appelle un client LLM synchrone ou asynchrone, sans jamais propager l'erreur."""
    if llm is None:
        return None
    try:
        result = llm.generate(prompt, system=system, temperature=temperature)
        if inspect.isawaitable(result):
            result = await result
        return str(result) if result is not None else None
    except Exception as exc:  # pragma: no cover - dépend de Ollama
        logger.warning("Génération de variantes indisponible, repli déterministe : %s", exc)
        return None


def _extract_json_array(raw: str) -> list[str] | None:
    """Extrait un tableau JSON d'une réponse LLM éventuellement bavarde."""
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, list):
        return None
    return [str(item).strip() for item in parsed if str(item).strip()]


def _heuristic_variants(query: str, count: int) -> list[str]:
    """Produit des variantes sans LLM (normalisation + synonymes métier)."""
    candidates = [normalize_arabizi(query)]
    for pattern, replacement in _SYNONYMS:
        variant = pattern.sub(replacement, candidates[0])
        if variant.lower() != candidates[0].lower():
            candidates.append(variant)
    # Une formulation générique aide le retrieval quand la question est très courte.
    candidates.append(f"{candidates[0]} (documentation officielle IIT / ISB)")
    return candidates[:count]


@dataclass(slots=True)
class TwoHopResult:
    """Résultat d'un parcours à deux sauts (documents + requêtes générées)."""

    documents: list[Any] = field(default_factory=list)
    hop_queries: list[str] = field(default_factory=list)


class QueryPlanner:
    """Génère variantes, décompose et effectue les sauts de raisonnement."""

    SYSTEM_VARIANTS = (
        "Tu es un spécialiste du corpus officiel SmartCampus (IIT, ISB, 2i2s, NAU, ISA). "
        "Réformule la question en français standard, sans répondre, sans inventer de faits. "
        "Réponds uniquement par un tableau JSON de chaînes."
    )
    SYSTEM_REFORMULATION = (
        "Tu reformules une question de recherche documentaire sur les formations "
        "officielles IIT/ISB. Réponds uniquement par un objet JSON "
        '{"reformulation": "..."} sans commentaire.'
    )

    async def generate_variants(
        self, query: str, *, count: int = 4, llm: Any | None = None
    ) -> list[str]:
        """Retourne `count` formulations (la requête originale incluse)."""
        prompt = (
            f"Question : {query}\n"
            f"Propose {max(0, count - 1)} reformulations alternatives, concises, "
            "en utilisant des synonymes et en corrigeant l'arabizi si besoin."
        )
        raw = await _call_llm(llm, prompt, system=self.SYSTEM_VARIANTS)
        parsed = _extract_json_array(raw) if raw else None
        candidates = [query]
        if parsed:
            candidates.extend(parsed)
        candidates.extend(_heuristic_variants(query, count * 2))

        unique: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            key = candidate.strip().lower()
            if key and key not in seen:
                seen.add(key)
                unique.append(candidate.strip())
            if len(unique) >= count:
                break
        return unique

    def decompose(self, query: str) -> list[str]:
        """
        Découpe une comparaison en deux sous-questions indépendantes.

        Exemple : « Différence entre la prépa IIT et la licence ISB ? »
        donne « Qu'est-ce que la prépa IIT ? » et « Qu'est-ce que la licence ISB ? ».
        """
        text = str(query or "").strip()
        pattern = re.compile(
            r"(?:différence|difference|différent|different|comparer|comparaison|compare)"
            r"(?:\s+(?:entre|de|between))?\s+(.+?)\s+(?:et|vs|versus)\s+(.+?)\s*[?\.]*$",
            re.I,
        )
        match = pattern.search(text)
        if not match:
            # Forme courte : « X vs Y ».
            short = re.search(r"^(.+?)\s+(?:vs|versus)\s+(.+?)\s*[?\.]*$", text, re.I)
            if not short:
                return [text]
            match = short
        left, right = match.group(1).strip(" ?.!"), match.group(2).strip(" ?.!")

        def as_question(entity: str) -> str:
            entity = entity.strip()
            if entity.lower().startswith(("qu'est", "comment", "quel", "quels")):
                return entity + " ?"
            return f"Qu'est-ce que {entity} ?"

        return [as_question(left), as_question(right)]

    async def reformulate(
        self, query: str, reason: str = "", *, llm: Any | None = None
    ) -> str:
        """Reformule une requête jugée ambiguë par l'évaluateur CRAG."""
        prompt = (
            f"Question initiale : {query}\n"
            f"Problème détecté : {reason or 'documents peu pertinents'}.\n"
            "Propose une seule reformulation plus précise, en français, "
            "en conservant le nom des formations et établissements."
        )
        raw = await _call_llm(llm, prompt, system=self.SYSTEM_REFORMULATION, temperature=0.4)
        if raw:
            start, end = raw.find("{"), raw.rfind("}")
            if start >= 0 and end > start:
                try:
                    value = json.loads(raw[start : end + 1]).get("reformulation")
                    if isinstance(value, str) and value.strip():
                        return value.strip()
                except json.JSONDecodeError:
                    pass
        # Repli déterministe : normalisation + ajout du contexte documentaire.
        return f"{normalize_arabizi(query)} — documents officiels IIT/ISB"

    async def two_hop(
        self,
        query: str,
        retrieve_fn: RetrieveFn,
        *,
        top_k: int = 4,
        max_seeds: int = 2,
    ) -> TwoHopResult:
        """
        Recherche en 2 sauts : sous-questions, puis voisins relationnels.

        `retrieve_fn` est injecté (recherche dense du pipeline) : ce module
        reste indépendant de Qdrant et testable avec une fonction factice.
        """
        subqueries = self.decompose(query)
        result = TwoHopResult(hop_queries=list(subqueries))
        seen_ids: set[str] = set()
        relation = next(
            (label for pattern, label in _RELATION_HINTS if pattern.search(query)), None
        )

        async def _retrieve(text: str) -> Sequence[Any]:
            value = retrieve_fn(text)
            if inspect.isawaitable(value):
                value = await value
            return list(value or [])

        for subquery in subqueries:
            try:
                first_hop = await _retrieve(subquery)
            except Exception as exc:  # pragma: no cover - dépend du store
                logger.warning("Échec du premier saut pour %r : %s", subquery, exc)
                continue
            for doc in first_hop:
                if getattr(doc, "id", "") not in seen_ids:
                    seen_ids.add(getattr(doc, "id", ""))
                    result.documents.append(doc)
            if relation is None:
                continue
            for seed in first_hop[:max_seeds]:
                title = getattr(seed, "title", "") or getattr(seed, "chunk_id", "") or "formation"
                follow_up = f"Quels sont les {relation} de {title} ?"
                result.hop_queries.append(follow_up)
                try:
                    second_hop = await _retrieve(follow_up)
                except Exception as exc:  # pragma: no cover - dépend du store
                    logger.warning("Échec du deuxième saut pour %r : %s", follow_up, exc)
                    continue
                for doc in second_hop:
                    doc_id = getattr(doc, "id", "")
                    if doc_id not in seen_ids:
                        seen_ids.add(doc_id)
                        result.documents.append(doc)
        return result
