"""
Routeur adaptatif des requêtes (Phase 5 — Adaptive RAG).

Cinq routes sont possibles, telles que définies dans `RAG_ARCHITECTURE.md` :

* `DIRECT_LLM`          : salutations / conversation sans fait métier ;
* `STRUCTURED_SQL`      : chiffres exacts (tarifs, durées, semestres) ;
* `GRAPH_RAG`           : relations (passerelles, prérequis, débouchés) ;
* `COMPLEX_MULTI_HOP`   : comparaisons et questions à plusieurs sauts ;
* `HYBRID_VECTOR_RAG`   : recherche documentaire générale (défaut).

Le routeur est déterministe et fonctionne hors ligne : il combine des
motifs français et tunisiens (arabizi : `3aslema`, `b9adeh`, `kifech`, ...).
L'arabizi est d'abord normalisé vers le français pour que les motifs restent
lisibles ; les deux formes sont ensuite fouillées, afin de ne rien perdre.

Rappel des rôles (CONTRACTS.md §0) : Candidat/Enseignant/Responsable/Visiteur.
Il n'existe aucun rôle « Admin » : le code `R` signifie `Responsable`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Route(str, Enum):
    """Catégories de routage du pipeline."""

    DIRECT_LLM = "DIRECT_LLM"
    STRUCTURED_SQL = "STRUCTURED_SQL"
    GRAPH_RAG = "GRAPH_RAG"
    COMPLEX_MULTI_HOP = "COMPLEX_MULTI_HOP"
    HYBRID_VECTOR_RAG = "HYBRID_VECTOR_RAG"


# Traduction minimaliste de l'arabizi tunisien vers des tokens français.
# Les chiffres « 3 », « 9 » sont des consonnes de l'arabe transcrit : ils sont
# significatifs et doivent être conservés dans les variantes BM25.
_ARABIZI_MAP: dict[str, str] = {
    "3aslema": "bonjour",
    "3aslama": "bonjour",
    "salam": "bonjour",
    "b9adeh": "combien",
    "b9dah": "combien",
    "bch7al": "combien",
    "ch9al": "combien",
    "ch7al": "combien",
    "kifech": "comment",
    "kifach": "comment",
    "9bel": "avant",
    "ba3d": "apres",
    "b3d": "apres",
    "3la": "sur",
    "m3a": "avec",
    "9der": "peux",
    "n9der": "peux",
    "kifech n9der": "comment peux",
    "wa": "oui",
    "hnaya": "ici",
}

# Motifs pondérés par route. Chaque correspondance ajoute son poids au score
# de la route et son libellé dans `signals` (exposé en `explain=true`).
_SIGNALS: dict[Route, list[tuple[re.Pattern[str], float, str]]] = {
    Route.DIRECT_LLM: [
        (re.compile(r"^\s*(bonjour|salut|hello|hi|hey|salam|3aslema)\b", re.I), 1.5, "salutation"),
        (re.compile(r"\b(merci|thx|thanks|au revoir|bye)\b", re.I), 1.2, "politesse"),
        (re.compile(r"\b(qui es[- ]?tu|ton nom|comment ça va|comment ca va)\b", re.I), 1.2, "meta"),
    ],
    Route.STRUCTURED_SQL: [
        (re.compile(r"\b(tarif|tarifs|frais|prix|cout|coût| inscription)\b", re.I), 1.4, "tarif"),
        (re.compile(r"\b(combien|b9adeh|b9dah|ch9al|ch7al)\b", re.I), 1.3, "combien"),
        (re.compile(r"\b(durée|duree|durées|années|annees|ans|semestre|semestres)\b", re.I), 1.0, "duree"),
        (re.compile(r"\b(montant|paye|payer|inscription)\b", re.I), 0.8, "paiement"),
    ],
    Route.GRAPH_RAG: [
        (re.compile(r"\b(prérequis|prerequis|pré-requis|passerelle|passerelles)\b", re.I), 1.6, "prerequis"),
        (re.compile(r"\b(équivalence|equivalence|équivalences|equivalences)\b", re.I), 1.5, "equivalence"),
        (re.compile(r"\b(débouché|debouche|débouchés|debouches|débouchement)\b", re.I), 1.4, "debouche"),
        (re.compile(r"\b(accede|accède|accès|acces|avant|apres|après)\b", re.I), 0.9, "relation"),
        (re.compile(r"\b(comment (s'inscrire|acceder|avoir|obtenir|aller|faire)|kifech)\b", re.I), 0.7, "parcours"),
    ],
    Route.COMPLEX_MULTI_HOP: [
        (re.compile(r"\b(différence|difference|différent|different|comparer|comparaison)\b", re.I), 1.7, "comparaison"),
        (re.compile(r"\b(vs|versus|par rapport à|par rapport a)\b", re.I), 1.5, "versus"),
        (re.compile(r"\bentre\s+.+\s+\bet\b", re.I | re.S), 1.2, "entre_et"),
        (re.compile(r"\b(en même temps|en meme temps|ainsi que|et aussi)\b", re.I), 0.8, "multi"),
    ],
    Route.HYBRID_VECTOR_RAG: [
        (re.compile(r"\b(formation|programme|licence|master|prépa|prepa|bachelor)\b", re.I), 0.8, "formation"),
        (re.compile(r"\b(iit|isb|2i2s|nau|isa)\b", re.I), 0.5, "etablissement"),
        (re.compile(r"\b(admission|inscription|condition|matière|matiere|enseignant)\b", re.I), 0.6, "documentation"),
        (re.compile(r"\b(comment|kifech|pourquoi|quand|quel|quelle|quels|quelles)\b", re.I), 0.4, "question"),
    ],
}

# Une salutation isolée ne doit jamais déclencher de recherche documentaire.
_DIRECT_ONLY_RE = re.compile(
    r"^\s*(bonjour|salut|hello|hi|hey|salam|3aslema|merci|thx|thanks|bye|au revoir|"
    r"qui es[- ]?tu|c'est quoi ton nom|comment ça va|comment ca va|kifech l'hal)\s*[.!?]*\s*$",
    re.I,
)


def normalize_arabizi(query: str) -> str:
    """Remplace les tokens arabizi connus par leurs équivalents français."""
    normalized = str(query)
    # Les expressions multi-mots d'abord, pour éviter une substitution partielle.
    for source, target in sorted(_ARABIZI_MAP.items(), key=lambda item: -len(item[0])):
        normalized = re.sub(
            rf"(?<!\w){re.escape(source)}(?!\w)", target, normalized, flags=re.I
        )
    return normalized


@dataclass(slots=True)
class RouteDecision:
    """Décision du routeur, avec confiance et signaux explicables."""

    route: Route
    confidence: float
    signals: list[str] = field(default_factory=list)
    normalized_query: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Projection JSON pour la section `branches` de `/rag/query`."""
        return {
            "route": self.route.value if isinstance(self.route, Route) else str(self.route),
            "confidence": round(float(self.confidence), 3),
            "signals": self.signals,
        }


class QueryRouter:
    """Classifie une requête selon les motifs ci-dessus."""

    def classify(self, query: str, language: str = "fr") -> RouteDecision:
        """Retourne la route retenue pour `query`."""
        text = str(query or "").strip()
        normalized = normalize_arabizi(text)
        haystacks = (text, normalized)
        scores: dict[Route, float] = {route: 0.0 for route in Route}
        signals: dict[Route, list[str]] = {route: [] for route in Route}

        for route, patterns in _SIGNALS.items():
            for pattern, weight, label in patterns:
                if any(pattern.search(text) for text in haystacks):
                    scores[route] += weight
                    if label not in signals[route]:
                        signals[route].append(label)

        # Priorité : conversation pure > comparaison > faits chiffrés >
        # relations de graphe > recherche hybride. La priorité est décidée
        # après compilation des scores pour ne pas ignorer un signal faible.
        other_routes = (Route.STRUCTURED_SQL, Route.GRAPH_RAG,
                        Route.COMPLEX_MULTI_HOP, Route.HYBRID_VECTOR_RAG)
        only_direct = scores[Route.DIRECT_LLM] > 0 and all(
            scores[other] == 0 for other in other_routes
        )
        if (
            _DIRECT_ONLY_RE.match(text)
            or _DIRECT_ONLY_RE.match(normalized)
            or only_direct
        ):
            route = Route.DIRECT_LLM
            matched = signals[route] or ["salutation"]
        elif scores[Route.COMPLEX_MULTI_HOP] > 0:
            route = Route.COMPLEX_MULTI_HOP
            matched = signals[route]
        elif scores[Route.STRUCTURED_SQL] > 0:
            route = Route.STRUCTURED_SQL
            matched = signals[route]
        elif scores[Route.GRAPH_RAG] > 0:
            route = Route.GRAPH_RAG
            matched = signals[route]
        else:
            route = Route.HYBRID_VECTOR_RAG
            matched = signals[route] or ["defaut"]

        confidence = min(0.99, 0.5 + 0.11 * scores[route])
        return RouteDecision(
            route=route,
            confidence=confidence,
            signals=matched,
            normalized_query=normalized,
        )

    # Alias pratique utilisé par le pipeline.
    def route(self, query: str, language: str = "fr") -> RouteDecision:
        """Alias de `classify`."""
        return self.classify(query, language)


def classify_query(query: str, language: str = "fr") -> RouteDecision:
    """Fonction de convenance : route sans instancier `QueryRouter`."""
    return QueryRouter().classify(query, language)
