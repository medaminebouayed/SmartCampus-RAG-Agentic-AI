"""
CRAG — Corrective RAG (Phase 3).

Avant toute génération, les documents récupérés sont évalués :

* `RELEVANT`   : le contexte couvre la question → génération normale ;
* `AMBIGUOUS`  : couverture partielle → boucle de raffinement (reformulation
  puis nouvelle récupération), la génération restant possible avec mention ;
* `IRRELEVANT` : aucune preuve exploitable → **aucune réponse inventée**, on
  renvoie explicitement « information officielle introuvable ».

L'évaluateur combine un score lexical déterministe (recouvrement des tokens
de la question dans les meilleurs passages, pondéré par le rang) et,
lorsqu'il est disponible, un jugement LLM structuré. Le raffinement est
borné par `CRAG_MAX_REFINE_LOOPS` pour maîtriser la latence.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence

from ..core.config import get_settings
from .multi_query import QueryPlanner, _call_llm
from .sparse import tokenize

logger = logging.getLogger(__name__)

# Phrase imposée : elle doit apparaître dans la réponse finale lorsque le
# corpus officiel ne contient aucune preuve (anti-hallucination).
NO_OFFICIAL_INFORMATION = (
    "information officielle introuvable dans le corpus officiel disponible."
)

RetrieveFn = Callable[[str], Awaitable[Sequence[Any]] | Sequence[Any]]

# Mots de « boilerplate » ajoutés par les reformulations : ils ne doivent pas
# diluer le score de pertinence (ce ne sont pas des concepts de la question).
_META_TOKENS: frozenset[str] = frozenset(
    {"document", "documents", "officiel", "officiels", "corpus", "source", "sources"}
)


@dataclass(slots=True)
class CRAGEvaluation:
    """Verdict de l'évaluateur de pertinence."""

    label: str
    score: float
    reason: str
    doc_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Projection JSON pour les diagnostics `explain=true`."""
        return {
            "label": self.label,
            "score": round(float(self.score), 4),
            "reason": self.reason,
            "doc_ids": self.doc_ids[:5],
        }


@dataclass(slots=True)
class CRAGOutcome:
    """Résultat final de la boucle corrective."""

    status: str
    documents: list[Any]
    queries: list[str] = field(default_factory=list)
    evaluations: list[CRAGEvaluation] = field(default_factory=list)
    final_query: str = ""

    @property
    def has_evidence(self) -> bool:
        """Vrai si au moins un document a été conservé."""
        return bool(self.documents)


def _text_of(doc: Any) -> str:
    """Extrait le texte d'un document quelle que soit sa représentation."""
    if isinstance(doc, dict):
        return str(doc.get("text") or doc.get("content") or "")
    for attribute in ("context_text", "text", "page_content", "parent_content"):
        value = getattr(doc, attribute, None)
        if value:
            return str(value)
    return ""


def _id_of(doc: Any) -> str:
    """Extrait l'identifiant stable d'un document (chunk_id de préférence)."""
    if isinstance(doc, dict):
        return str(doc.get("chunk_id") or doc.get("id") or "")
    return str(getattr(doc, "chunk_id", "") or getattr(doc, "id", "") or "")


class CRAGEvaluator:
    """Évalue puis corrige la pertinence des preuves récupérées."""

    SYSTEM_EVALUATOR = (
        "Tu évalues la pertinence de passages récupérés pour répondre à une question "
        "sur les formations officielles IIT/ISB. Réponds uniquement par un objet JSON "
        '{"score": nombre entre 0 et 1, "reason": "court"}. Ne réponds jamais à la question.'
    )

    def __init__(self, planner: QueryPlanner | None = None) -> None:
        self.planner = planner or QueryPlanner()

    def _lexical_score(self, query: str, docs: Sequence[Any]) -> tuple[float, set[str]]:
        """Calcule le recouvrement lexical moyen et l'union des tokens couverts."""
        query_tokens = set(tokenize(query)) - _META_TOKENS
        if not query_tokens or not docs:
            return 0.0, set()
        weighted_total = 0.0
        weight_sum = 0.0
        covered: set[str] = set()
        for rank, doc in enumerate(docs[:5], start=1):
            doc_tokens = set(tokenize(_text_of(doc)))
            covered |= query_tokens & doc_tokens
            overlap = len(query_tokens & doc_tokens) / len(query_tokens)
            weight = 1.0 / rank
            weighted_total += overlap * weight
            weight_sum += weight
        average = weighted_total / max(weight_sum, 1e-9)
        coverage = len(covered) / len(query_tokens)
        # 70 % de moyenne pondérée, 30 % de couverture globale : un passage
        # très riche compense partiellement un passage plus pauvre.
        return min(1.0, 0.7 * average + 0.3 * coverage), covered

    def evaluate(
        self, query: str, docs: Sequence[Any], *, llm: Any | None = None
    ) -> CRAGEvaluation:
        """Retourne `RELEVANT`, `AMBIGUOUS` ou `IRRELEVANT` avec un score."""
        settings = get_settings()
        lexical, covered = self._lexical_score(query, docs)
        score = lexical
        reason = f"recouvrement lexical={lexical:.2f}"

        if llm is not None and docs:
            excerpt = "\n---\n".join(_text_of(doc)[:500] for doc in docs[:3])
            prompt = (
                f"Question : {query}\n\nPassages :\n{excerpt}\n\n"
                "Ces passages permettent-ils de répondre à la question à partir "
                "du corpus officiel uniquement ?"
            )
            raw = None
            try:
                candidate = llm.generate(
                    prompt, system=self.SYSTEM_EVALUATOR, temperature=0.0
                )
                if inspect.isawaitable(candidate):
                    # `evaluate` reste synchrone : un LLM asynchrone est appelé
                    # via `evaluate_async` par le pipeline.
                    candidate = None
                raw = str(candidate) if candidate else None
            except Exception as exc:  # pragma: no cover - dépend de Ollama
                logger.warning("Évaluateur CRAG LLM indisponible : %s", exc)
            if raw:
                start, end = raw.find("{"), raw.rfind("}")
                if start >= 0 and end > start:
                    try:
                        parsed = json.loads(raw[start : end + 1])
                        llm_score = float(parsed.get("score", score))
                        llm_score = max(0.0, min(1.0, llm_score))
                        score = 0.5 * lexical + 0.5 * llm_score
                        reason = f"{reason}; score_llm={llm_score:.2f}"
                    except (json.JSONDecodeError, TypeError, ValueError):
                        logger.warning("Réponse CRAG LLM illisible, score lexical conservé")

        if not docs:
            label, reason = "IRRELEVANT", "aucun document récupéré"
        elif score >= settings.crag_relevant_threshold:
            label = "RELEVANT"
        elif score >= settings.crag_ambiguous_threshold:
            label = "AMBIGUOUS"
            reason += f"; tokens couverts={len(covered)}"
        else:
            label = "IRRELEVANT"
        return CRAGEvaluation(label, score, reason, [_id_of(doc) for doc in docs[:5]])

    async def evaluate_async(
        self, query: str, docs: Sequence[Any], *, llm: Any | None = None
    ) -> CRAGEvaluation:
        """Variante asynchrone permettant d'utiliser le client Ollama async."""
        settings = get_settings()
        lexical, covered = self._lexical_score(query, docs)
        score = lexical
        reason = f"recouvrement lexical={lexical:.2f}"

        if llm is not None and docs:
            excerpt = "\n---\n".join(_text_of(doc)[:500] for doc in docs[:3])
            prompt = (
                f"Question : {query}\n\nPassages :\n{excerpt}\n\n"
                "Ces passages permettent-ils de répondre à la question à partir "
                "du corpus officiel uniquement ?"
            )
            raw = await _call_llm(llm, prompt, system=self.SYSTEM_EVALUATOR, temperature=0.0)
            if raw:
                start, end = raw.find("{"), raw.rfind("}")
                if start >= 0 and end > start:
                    try:
                        parsed = json.loads(raw[start : end + 1])
                        llm_score = max(0.0, min(1.0, float(parsed.get("score", score))))
                        score = 0.5 * lexical + 0.5 * llm_score
                        reason = f"{reason}; score_llm={llm_score:.2f}"
                    except (json.JSONDecodeError, TypeError, ValueError):
                        logger.warning("Réponse CRAG LLM illisible, score lexical conservé")

        if not docs:
            label, reason = "IRRELEVANT", "aucun document récupéré"
        elif score >= settings.crag_relevant_threshold:
            label = "RELEVANT"
        elif score >= settings.crag_ambiguous_threshold:
            label = "AMBIGUOUS"
            reason += f"; tokens couverts={len(covered)}"
        else:
            label = "IRRELEVANT"
        return CRAGEvaluation(label, score, reason, [_id_of(doc) for doc in docs[:5]])

    async def refine(
        self,
        query: str,
        retrieve_fn: RetrieveFn,
        *,
        llm: Any | None = None,
        max_loops: int | None = None,
    ) -> CRAGOutcome:
        """
        Boucle de raffinement : récupérer → évaluer → reformuler → recommencer.

        `retrieve_fn` doit être asynchrone (ou synchrone) et retourner une
        liste de documents. Le nombre d'itérations est borné par la config.
        """
        settings = get_settings()
        loops = settings.crag_max_refine_loops if max_loops is None else max_loops
        current = query
        queries = [query]
        documents: list[Any] = []
        evaluations: list[CRAGEvaluation] = []

        for attempt in range(loops + 1):
            value = retrieve_fn(current)
            if inspect.isawaitable(value):
                value = await value
            documents = list(value or [])
            evaluation = await self.evaluate_async(current, documents, llm=llm)
            evaluations.append(evaluation)
            logger.info(
                "CRAG tentative %d/%d : %s (score=%.3f, docs=%d)",
                attempt + 1, loops + 1, evaluation.label, evaluation.score, len(documents),
            )
            if evaluation.label == "RELEVANT" or attempt == loops:
                break
            reformulated = await self.planner.reformulate(
                current, evaluation.reason, llm=llm
            )
            if reformulated.strip().lower() == current.strip().lower():
                break  # évite une boucle sans progrès
            current = reformulated
            queries.append(current)

        return CRAGOutcome(
            status=evaluations[-1].label if evaluations else "IRRELEVANT",
            documents=documents,
            queries=queries,
            evaluations=evaluations,
            final_query=current,
        )


def no_information_answer(reason: str = "") -> str:
    """Réponse sûre renvoyée quand CRAG conclut à l'absence de preuve."""
    suffix = f" Motif : {reason}." if reason else ""
    return f"{NO_OFFICIAL_INFORMATION}{suffix}"


# Expression régulière utilitaire : détecte la phrase « information officielle
# introuvable » dans une réponse générée (utile pour les tests de non-régression).
_OFFICIAL_MISSING_RE = re.compile(r"information officielle introuvable", re.I)


def is_no_information_answer(answer: str) -> bool:
    """Vrai si la réponse signale explicitement l'absence d'information."""
    return bool(_OFFICIAL_MISSING_RE.search(str(answer or "")))
