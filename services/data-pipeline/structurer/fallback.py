"""Structuration déterministe de secours (sans LLM ni réseau).

Lorsque Ollama est indisponible, on extrait tout de même les entités les plus
fiables avec des expressions rationnelles : frais/scolarité, durées et niveaux
de formation. Chaque valeur est accompagnée de l'extrait exact qui l'a produit,
ce qui permet au contrôle de grounding de la conserver ou de la rejeter.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .grounding import normalize_text

#: Niveaux reconnus, du plus spécifique au plus générique.
LEVEL_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bcycle\s+ing[eé]nieur\b", re.IGNORECASE), "Cycle ingénieur"),
    (re.compile(r"\bdoctorat\b", re.IGNORECASE), "Doctorat"),
    (re.compile(r"\bmaster\b", re.IGNORECASE), "Master"),
    (re.compile(r"\blicence\b", re.IGNORECASE), "Licence"),
    (re.compile(r"\bpr[eé]pa\b(?:\s+int[eé]gr[eé]e)?", re.IGNORECASE), "Prépa"),
    (re.compile(r"\bbts\b", re.IGNORECASE), "BTS"),
    (re.compile(r"\bdut\b", re.IGNORECASE), "DUT"),
]

#: Détection d'un intitulé de formation dans une ligne de texte.
NAME_RE = re.compile(
    r"\b(cycle\s+ing[eé]nieur|licence|master|doctorat|pr[eé]pa|bts|dut)[^\n.;:]{0,100}",
    re.IGNORECASE,
)

#: Montants accompagnés d'un mot-clé de frais.
FEE_KEYWORD_RE = re.compile(
    r"\b(frais|tarif|scolarit[eé]|cout|coût|montant)[^\d\n]{0,70}(\d[\d\s.,]{1,12})\s*(DT|TND|€|euros?)?\b",
    re.IGNORECASE,
)

#: Montants accompagnés d'une devise (cas où le mot "frais" est absent).
FEE_CURRENCY_RE = re.compile(r"\b(\d[\d\s.,]{1,12})\s*(DT|TND)\b", re.IGNORECASE)

DURATION_RE = re.compile(r"\b(\d{1,2})\s*(ans?|ann[eé]es?|semestres?|mois)\b", re.IGNORECASE)


def _amount(raw: str) -> Optional[int]:
    """Convertit ``5 400``, ``5.400`` ou ``5400,00`` en entier."""
    cleaned = re.sub(r"[\s.]", "", raw).replace(",", ".")
    try:
        number = float(cleaned)
    except ValueError:
        return None
    return int(number) if number.is_integer() else int(round(number))


def _sentence(text: str, start: int, end: int, max_length: int = 500) -> str:
    """Extrait la phrase (ou la ligne) contenant ``[start, end]``."""
    left = max(
        text.rfind(".", 0, start),
        text.rfind("\n", 0, start),
        text.rfind("!", 0, start),
        text.rfind("?", 0, start),
    )
    left = 0 if left < 0 else left + 1
    candidates = [
        pos for pos in (text.find(".", end), text.find("\n", end), text.find("!", end), text.find("?", end))
        if pos != -1
    ]
    right = min(candidates) + 1 if candidates else len(text)
    right = min(right, left + max_length)
    return text[left:right].strip()[:max_length]


def _span_evidence(text: str, first: Tuple[int, int], second: Tuple[int, int], max_length: int = 500) -> str:
    """Construit un extrait contenant deux occurrences (ex. formation + frais)."""
    start = max(0, min(first[0], second[0]) - 60)
    end = min(len(text), max(first[1], second[1]) + 160)
    if end - start > max_length:
        start = max(0, end - max_length)
    return text[start:end].strip()[:max_length]


def detect_formation(text: str, metadata_title: str = "") -> Tuple[Optional[str], Optional[Tuple[int, int]]]:
    """Trouve l'intitulé de formation et sa position dans le texte."""
    match = NAME_RE.search(text)
    if match:
        name = re.sub(r"\s+", " ", match.group(1)).strip(" .,-")
        return name, match.span(1)
    if metadata_title and normalize_text(metadata_title) in normalize_text(text):
        return metadata_title, None
    return None, None


def _type_tarif(evidence: str) -> str:
    """Déduit le type de frais du libellé, sans jamais inventer de montant."""
    lowered = normalize_text(evidence)
    if "etranger" in lowered or "international" in lowered:
        return "fraisEtrangers"
    if "national" in lowered:
        return "fraisNational"
    return "fraisScolaire"


def _periode(evidence: str) -> Optional[str]:
    """Déduit la période de facturation à partir de mots présents dans la preuve."""
    lowered = normalize_text(evidence)
    if "mois" in lowered:
        return "mois"
    if "semestre" in lowered:
        return "semestre"
    if "an" in lowered or "ann" in lowered:
        return "an"
    return None


def extract_fallback(
    text: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Produit des entités brutes (non encore validées) à partir de regex.

    Le résultat est volontairement au format LLM : ``normalize_entity``
    appliquera ensuite les mêmes règles d'ancrage et de confiance.
    """
    metadata = metadata or {}
    title = str(metadata.get("title") or "")
    etablissement = str(metadata.get("etablissement") or "IIT")
    formation_name, name_span = detect_formation(text, title)
    raw_entities: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str, str]] = set()

    def add(entity_type: str, match: Dict[str, Any], data: Dict[str, Any], evidence: str, confidence: float) -> None:
        key = (entity_type, str(match), str(data))
        if key in seen or not evidence:
            return
        seen.add(key)
        raw_entities.append({
            "entity_type": entity_type,
            "match": match,
            "data": data,
            "confidence": confidence,
            "evidence": evidence,
        })

    # 1) Frais / tarifs -------------------------------------------------
    fee_matches: List[Tuple[Tuple[int, int], int, str]] = []
    for match in FEE_KEYWORD_RE.finditer(text):
        amount = _amount(match.group(2))
        if amount is not None and amount > 0:
            fee_matches.append((match.span(2), amount, match.group(3) or "DT"))
    for match in FEE_CURRENCY_RE.finditer(text):
        amount = _amount(match.group(1))
        if amount is not None and amount > 0:
            fee_matches.append((match.span(1), amount, match.group(2) or "DT"))

    for amount_span, amount, devise in fee_matches:
        evidence = _sentence(text, amount_span[0], amount_span[1])
        if name_span is not None:
            evidence = _span_evidence(text, name_span, amount_span)
        tarif_match: Dict[str, Any] = {"type_tarif": _type_tarif(evidence)}
        if formation_name and normalize_text(formation_name) in normalize_text(evidence):
            tarif_match["formation_nom"] = formation_name
        tarif_data: Dict[str, Any] = {
            "montant": amount,
            "devise": "DT" if normalize_text(devise) in {"dt", "tnd"} else devise,
        }
        periode = _periode(evidence)
        if periode:
            tarif_data["periode"] = periode
        add("tarif", tarif_match, tarif_data, evidence, 0.82)

    # 2) Durées ---------------------------------------------------------
    for match in DURATION_RE.finditer(text):
        duration = re.sub(r"\s+", " ", match.group(0)).strip()
        evidence = _sentence(text, match.start(), match.end())
        if name_span is not None:
            evidence = _span_evidence(text, name_span, match.span())
        formation_match: Dict[str, Any] = {}
        if formation_name and normalize_text(formation_name) in normalize_text(evidence):
            formation_match["nom"] = formation_name
        formation_match["universite"] = etablissement
        add("formation", formation_match, {"duree": duration}, evidence, 0.78)

    # 3) Niveaux --------------------------------------------------------
    for pattern, level in LEVEL_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        evidence = _sentence(text, match.start(), match.end())
        formation_match = {"universite": etablissement}
        if formation_name and normalize_text(formation_name) in normalize_text(evidence):
            formation_match["nom"] = formation_name
        else:
            # Le niveau lui-même peut servir d'identifiant métier tant qu'il est
            # présent dans la preuve (extrait exact du document).
            formation_match["nom"] = match.group(0)
        add("formation", formation_match, {"niveau": level}, evidence, 0.80)

    return raw_entities
