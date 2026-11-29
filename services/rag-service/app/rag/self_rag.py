"""
Self-RAG — vérification phrase par phrase et anti-hallucination (Phase 5).

Après génération, chaque phrase est confrontée aux preuves (chunks parents,
faits graphe, faits SQL) :

* une phrase **supportée** est conservée avec sa citation ;
* une phrase **non supportée** est supprimée, puis une régénération contrainte
  est tentée une fois avec la consigne explicite de ne rien inventer ;
* si aucune preuve ne soutient la réponse, `grounded=false` et la réponse de
  repli est le message « information officielle introuvable ».

Le verdict LLM est structuré (`{"supported": bool, "reason": "..."}`). Un
recouvrement lexical sert de repli hors ligne ; il est volontairement conservateur.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from ..core.config import get_settings
from .crag import no_information_answer
from .multi_query import _call_llm
from .sparse import tokenize

logger = logging.getLogger(__name__)

_CITATION_RE = re.compile(r"\[Source:[^\]]*\]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def split_sentences(answer: str) -> list[str]:
    """Découpe une réponse en phrases, en conservant les citations."""
    text = str(answer or "").strip()
    if not text:
        return []
    parts = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]
    # Un citation isolée (« [Source: titre, page 3] ») n'est pas une claim :
    # on la rattache à la phrase précédente pour ne pas la compter comme non
    # supportée (elle ne contient aucun fait après retrait de la citation).
    merged: list[str] = []
    for part in parts:
        if merged and not strip_citations(part):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged or [text]


def strip_citations(sentence: str) -> str:
    """Retire les `[Source: ...]` avant vérification (ils ne sont pas des faits)."""
    return _CITATION_RE.sub("", sentence).strip()


@dataclass(slots=True)
class SelfRAGResult:
    """Bilan de la vérification et réponse éventuellement corrigée."""

    grounded: bool = False
    verified_claims: int = 0
    dropped_claims: int = 0
    critique: str = ""
    supported_sentences: list[str] = field(default_factory=list)
    dropped_sentences: list[str] = field(default_factory=list)
    regenerated: bool = False

    @property
    def final_answer(self) -> str:
        """Reconstruit la réponse à partir des seules phrases vérifiées."""
        return " ".join(self.supported_sentences).strip()

    def to_reflection(self) -> dict[str, Any]:
        """Projection vers l'objet `reflection` du contrat §4."""
        return {
            "verified_claims": self.verified_claims,
            "dropped_claims": self.dropped_claims,
            "critique": self.critique,
            "grounded": self.grounded,
        }


RegenerateFn = Callable[[str, list[str]], Awaitable[str] | str]


class SelfRAGVerifier:
    """Vérifie les affirmations puis régénère si nécessaire."""

    SYSTEM_VERIFIER = (
        "Tu vérifies des affirmations contre des preuves issues du corpus officiel "
        "SmartCampus. Réponds uniquement par un objet JSON "
        '{"supported": true|false, "reason": "explication courte"}. '
        "Considère une affirmation comme non supportée dès qu'elle contient un fait "
        "absent des preuves (chiffre, durée, nom d'établissement)."
    )

    def __init__(self) -> None:
        self.settings = get_settings()

    def _lexical_support(self, sentence: str, evidence: str) -> bool:
        """Repli déterministe : suffisamment de tokens de la phrase sont prouvés."""
        tokens = set(tokenize(strip_citations(sentence)))
        if not tokens:
            return False  # phrase sans contenu vérifiable (ex. citation seule)
        evidence_tokens = set(tokenize(evidence))
        overlap = len(tokens & evidence_tokens) / len(tokens)
        return overlap >= self.settings.self_rag_min_overlap

    async def _llm_support(
        self, sentence: str, evidence: str, llm: Any | None
    ) -> tuple[bool | None, str]:
        """Demande un verdict LLM ; `None` signifie « indisponible »."""
        if llm is None:
            return None, ""
        prompt = (
            "Preuves officielles :\n"
            f"{evidence[:6000]}\n\n"
            f"Affirmation à vérifier : {strip_citations(sentence)}\n"
            "Cette affirmation est-elle entièrement supportée par les preuves ?"
        )
        raw = await _call_llm(llm, prompt, system=self.SYSTEM_VERIFIER, temperature=0.0)
        if not raw:
            return None, ""
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            return None, ""
        try:
            parsed = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return None, ""
        supported = parsed.get("supported")
        if not isinstance(supported, bool):
            return None, ""
        return supported, str(parsed.get("reason", ""))[:400]

    async def verify(
        self,
        answer: str,
        evidence: str,
        *,
        query: str = "",
        llm: Any | None = None,
        regenerate_fn: RegenerateFn | None = None,
    ) -> SelfRAGResult:
        """Vérifie l'answer, supprime les claims infondés et régénère au besoin."""
        result = SelfRAGResult()
        sentences = split_sentences(answer)
        critiques: list[str] = []

        for sentence in sentences:
            supported: bool
            reason: str
            llm_verdict, llm_reason = await self._llm_support(sentence, evidence, llm)
            if llm_verdict is None:
                supported = self._lexical_support(sentence, evidence)
                reason = "vérification lexicale de repli"
            else:
                supported = llm_verdict
                reason = llm_reason or "verdict LLM"
            if supported:
                result.supported_sentences.append(sentence)
            else:
                result.dropped_sentences.append(sentence)
                critiques.append(f"affirmation non supportée : {strip_citations(sentence)[:120]}")

        result.verified_claims = len(result.supported_sentences)
        result.dropped_claims = len(result.dropped_sentences)

        # Régénération contrainte : une seule tentative pour limiter la latence.
        if result.dropped_sentences and regenerate_fn is not None and evidence.strip():
            try:
                candidate = regenerate_fn(query, list(result.dropped_sentences))
                if inspect.isawaitable(candidate):
                    candidate = await candidate
                regenerated_text = str(candidate or "").strip()
            except Exception as exc:  # pragma: no cover - dépend de Ollama
                logger.warning("Régénération Self-RAG impossible : %s", exc)
                regenerated_text = ""
            if regenerated_text:
                second = SelfRAGResult()
                for sentence in split_sentences(regenerated_text):
                    verdict, reason = await self._llm_support(sentence, evidence, llm)
                    supported = self._lexical_support(sentence, evidence) if verdict is None else verdict
                    if supported:
                        second.supported_sentences.append(sentence)
                    else:
                        second.dropped_sentences.append(sentence)
                result.supported_sentences = second.supported_sentences
                result.dropped_sentences = second.dropped_sentences
                result.verified_claims = len(second.supported_sentences)
                result.dropped_claims = len(second.dropped_sentences)
                result.regenerated = True
                critiques.append("régénération contrainte effectuée")

        if not result.supported_sentences:
            result.grounded = False
            result.critique = "; ".join(critiques) or "aucune affirmation vérifiable"
            result.supported_sentences = [no_information_answer()]
        else:
            result.grounded = result.dropped_claims == 0
            result.critique = (
                "; ".join(critiques)
                if critiques
                else f"{result.verified_claims} affirmation(s) vérifiée(s) contre les preuves"
            )
        return result
