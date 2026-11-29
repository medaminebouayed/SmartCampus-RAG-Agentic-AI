"""
Détection et normalisation linguistique FR / TN (Derja) / Arabizi.

Ce module est utilisé très tôt dans le graphe LangGraph pour adapter :
- le routage et les prompts,
- la normalisation avant appel RAG,
- la transcription audio post-STT.

La détection est heuristique, robuste et offline (aucune dépendance externe).
Elle gère le code-switching (mélange de langues) en retournant une langue
dominante et un score de confiance.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, Tuple


# Mapping Arabizi -> forme lisible/française ou arabe simplifiée pour la recherche.
ARABIZI_CHAR_MAP: Dict[str, str] = {
    "2": "a",  # hamza approximé
    "3": "a",  # ain approximé
    "5": "kh",
    "7": "h",
    "8": "gh",
    "9": "q",
}

ARABIZI_ARABIC_HINT_MAP: Dict[str, str] = {
    "2": "ء",
    "3": "ع",
    "5": "خ",
    "7": "ح",
    "8": "غ",
    "9": "ق",
}

TUNISIAN_KEYWORDS = {
    "3aslema", "aslema", "ahla", "mar7ba", "marhba", "bislema", "sbeh", "masa",
    "labes", "lebess", "chna7welek", "chnahwalek", "kifek", "kifech", "kifeh",
    "n7eb", "nheb", "n7ebbech", "bech", "bch", "mouch", "mech", "fama", "famach",
    "mafamach", "andi", "3andi", "aandi", "najem", "najjem", "n9ra", "na9ra",
    "nakra", "nelzem", "lezem",
    "chnowa", "chneya", "chnia", "chkoun", "wa9tech", "wa9tesh", "win", "wein",
    "b9adech", "b9adeh", "9adech", "9adeh", "kadech", "kadesh", "alech", "3lech",
    "barsha", "barcha", "yesser", "yassir", "behi", "bahi", "mlih",
    "taw", "daba", "hakka", "haka", "ghadi", "ghodwa", "brabi", "rabbi",
    "mtaa", "mta3", "mt3", "fi", "fel", "3la", "ala",
    "tadris", "dirassa", "9raya", "qraya", "jam3a", "jame3a", "kolliya", "kulliya",
    "tasjil", "tasjeel", "manich", "mich",
}

FRENCH_HINTS = {
    "bonjour", "salut", "merci", "comment", "quel", "quelle", "quels", "quelles",
    "formation", "inscription", "préinscription", "frais", "tarif", "programme",
    "diplôme", "admission", "rendez", "vous", "école", "université", "je",
    "souhaite", "voudrais", "peux", "pour", "avec", "sans", "est", "sont",
    "informatique", "gestion", "ingenieur", "ingénieur", "master", "licence",
}

ARABIZI_PHRASES = [
    "nheb na9ra", "n7eb na9ra", "b9adech", "9adech", "chneya", "chnowa",
    "kifech", "win fama", "3andi bac", "andi bac", "n7eb n3mel", "bech na9ra",
]


@dataclass(frozen=True)
class DialectDetectionResult:
    """Résultat structuré de détection dialectale."""

    language: str  # fr | tn | arabizi
    confidence: float
    scores: Dict[str, float]
    normalized: str
    code_switched: bool


class DialectDetector:
    """
    Détecteur FR/TN/Arabizi avec normalisation.

    Stratégie :
    1. Détecter script arabe -> signal TN.
    2. Détecter chiffres Arabizi dans des tokens latins -> signal Arabizi.
    3. Détecter mots-clés tunisiens / français.
    4. Gérer le code-switching via scores multi-classes.
    """

    _ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
    _LATIN_RE = re.compile(r"[A-Za-zÀ-ÿ]")
    _WORD_RE = re.compile(r"[A-Za-z0-9À-ÿ\u0600-\u06FF']+")

    @classmethod
    def detect(cls, text: str) -> DialectDetectionResult:
        """Détecte la langue dominante et retourne un résultat détaillé."""
        raw = text or ""
        normalized = cls.normalize(raw)
        lowered = normalized.lower()
        raw_lower = raw.lower()
        tokens = cls._tokenize(lowered)
        raw_tokens = cls._tokenize(raw_lower)

        scores = {"fr": 0.0, "tn": 0.0, "arabizi": 0.0}
        if not tokens and not raw_tokens:
            return DialectDetectionResult("fr", 1.0, scores, normalized, False)

        arabic_chars = len(cls._ARABIC_RE.findall(raw))
        latin_chars = len(cls._LATIN_RE.findall(raw))
        total_alpha = arabic_chars + latin_chars
        if total_alpha > 0 and arabic_chars / total_alpha >= 0.25:
            scores["tn"] += 3.5 * (arabic_chars / total_alpha)
            # Script arabe dominant = dialecte/arabe tunisien très probable.
            if arabic_chars / total_alpha >= 0.5:
                scores["tn"] += 2.0

        # Signaux sur tokens bruts (avant normalisation chiffres) et normalisés.
        digit_tokens = 0
        for tok in raw_tokens:
            has_digit = any(ch.isdigit() for ch in tok)
            has_alpha = any(ch.isalpha() for ch in tok)
            if has_digit and has_alpha:
                digit_tokens += 1
                scores["arabizi"] += 1.5
                scores["tn"] += 0.2
            if tok in TUNISIAN_KEYWORDS:
                scores["tn"] += 0.8
                scores["arabizi"] += 0.7 if has_digit else 0.25
            plain = cls._strip_accents(tok)
            if plain in FRENCH_HINTS or tok in FRENCH_HINTS:
                scores["fr"] += 0.45

        for tok in tokens:
            if tok in TUNISIAN_KEYWORDS:
                scores["tn"] += 0.4
                scores["arabizi"] += 0.2
            plain = cls._strip_accents(tok)
            if plain in FRENCH_HINTS or tok in FRENCH_HINTS:
                scores["fr"] += 0.35

        for phrase in ARABIZI_PHRASES:
            if phrase in lowered or phrase in raw_lower:
                scores["arabizi"] += 1.5
                scores["tn"] += 0.4

        if re.search(r"[àâäéèêëîïôöùûüç]", raw.lower()):
            scores["fr"] += 0.7
        if "'" in raw:
            scores["fr"] += 0.15

        if digit_tokens > 0:
            scores["arabizi"] += 1.0 + 0.2 * digit_tokens
            scores["fr"] *= 0.75

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        top_lang, top_score = ranked[0]
        second_score = ranked[1][1]
        total = sum(scores.values()) or 1.0

        if top_score == 0:
            # Aucun signal lexical : script arabe => tn, sinon fr.
            if arabic_chars > 0:
                scores["tn"] = 1.0
                top_lang, top_score, second_score, total = "tn", 1.0, 0.0, 1.0
            else:
                scores["fr"] = 1.0
                top_lang, top_score, second_score, total = "fr", 1.0, 0.0, 1.0

        confidence = min(0.99, max(0.35, top_score / total))
        margin = top_score - second_score
        if margin < 0.8:
            confidence = min(confidence, 0.72)

        code_switched = second_score > 0 and (margin / (top_score or 1.0)) < 0.45

        # Règle forte script arabe dominant.
        if arabic_chars >= 2 and arabic_chars >= latin_chars:
            top_lang = "tn"
            confidence = max(confidence, 0.85)

        return DialectDetectionResult(
            language=top_lang,
            confidence=round(float(confidence), 4),
            scores={k: round(float(v), 4) for k, v in scores.items()},
            normalized=normalized,
            code_switched=code_switched,
        )

    @classmethod
    def detect_simple(cls, text: str) -> Tuple[str, float]:
        """API simple: retourne (langue, confiance)."""
        result = cls.detect(text)
        return result.language, result.confidence

    @classmethod
    def normalize(cls, text: str, *, keep_arabic_hint: bool = False) -> str:
        """Normalise un texte utilisateur pour la recherche et les prompts."""
        if not text:
            return ""
        decomposed = unicodedata.normalize("NFKC", text)
        cleaned_chars = []
        for ch in decomposed:
            if ch.isdigit() and ch in ARABIZI_CHAR_MAP:
                cleaned_chars.append(
                    ARABIZI_ARABIC_HINT_MAP[ch] if keep_arabic_hint else ARABIZI_CHAR_MAP[ch]
                )
            else:
                cleaned_chars.append(ch)
        cleaned = "".join(cleaned_chars)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    @classmethod
    def normalize_for_rag(cls, text: str) -> str:
        """Normalisation orientée rappel RAG avec expansions Arabizi sûres."""
        base = cls.normalize(text).lower()
        replacements = {
            "bqadech": "combien tarif",
            "bqadeh": "combien tarif",
            "qadech": "combien tarif",
            "qadeh": "combien tarif",
            "nheb": "je veux",
            "n7eb": "je veux",
            "naqra": "etudier",
            "nqra": "etudier",
            "chneya": "quoi",
            "chnowa": "quoi",
            "kifech": "comment",
            "kifeh": "comment",
            "win": "ou",
            "aaslema": "bonjour",
            "aslema": "bonjour",
            "prepa": "cycle preparatoire",
            "mta3": "de",
            "mt3": "de",
            "aandi": "j ai",
            "andi": "j ai",
        }
        tokens = cls._tokenize(base)
        expanded: list[str] = []
        for tok in tokens:
            mapped = replacements.get(tok)
            if mapped:
                expanded.extend(mapped.split())
            else:
                expanded.append(tok)
        seen = set()
        out = []
        for tok in expanded:
            if tok not in seen:
                seen.add(tok)
                out.append(tok)
        return " ".join(out)

    @classmethod
    def confidence(cls, text: str) -> float:
        """Expose uniquement la confiance (API simple demandée)."""
        return cls.detect(text).confidence

    @classmethod
    def _tokenize(cls, text: str) -> list[str]:
        return [t for t in cls._WORD_RE.findall(text.lower()) if t]

    @staticmethod
    def _strip_accents(text: str) -> str:
        return "".join(
            c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn"
        )
