"""Ancrage (grounding) des valeurs dans la preuve textuelle.

 Principe : toute valeur conservée dans ``match`` ou ``data`` doit être
 vérifiable dans ``evidence`` (ou provenir des métadonnées de provenance du
 document, ex. l'établissement). Une valeur non ancrée est **supprimée**, jamais
 devinée. C'est cette fonction qui applique techniquement la règle 3 du contrat.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .models import ALLOWED_DATA_KEYS, ENTITY_REQUIREMENTS, Entity

#: Alias fréquents produits par les LLM, ramenés aux noms du contrat.
ALIASES: Dict[str, str] = {
    "name": "nom", "title": "nom", "intitule": "nom",
    "university": "universite", "establishment": "universite", "etablissement": "universite",
    "formation": "formation_nom", "formationName": "formation_nom", "formation_name": "formation_nom",
    "feeType": "type_tarif", "fee_type": "type_tarif", "type": "type_tarif",
    "amount": "montant", "price": "montant", "prix": "montant", "frais": "montant",
    "currency": "devise", "devise": "devise", "device": "devise",
    "period": "periode", "frequency": "periode",
    "duration": "duree", "duree": "duree", "duree_etudes": "duree",
    "level": "niveau", "niveau": "niveau", "degree": "niveau",
    "description": "description", "objectif": "objectif", "objective": "objectif",
    "question": "question", "answer": "reponse", "reponse": "reponse",
    "coefficient": "coefficient", "volumeHoraire": "volumeHoraire", "volume_horaire": "volumeHoraire",
    "subjects": "matieres", "subject": "matiere", "annee": "annee", "year": "annee",
    "semestre": "semestre", "semester": "semestre",
    "diplomeSource": "diplome_source", "diplome_source": "diplome_source",
    "type_entite": "entity_type", "entityType": "entity_type",
}

#: Champs dont la valeur est autorisée par la provenance et non par l'extrait.
METADATA_FIELDS = {"universite", "etablissement"}


def normalize_text(value: Any) -> str:
    """Normalise pour comparaison : NFKC, casse, accents, ponctuation, espaces.

    Les chiffres sont également dégroupés (``5 400`` devient ``5400``) afin de
    faire correspondre les montants tunisiens formatés avec des espaces.
    """
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = "".join(
        char for char in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(char)
    )
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = re.sub(r"(?<=\d)\s+(?=\d)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _numeric_forms(value: Any) -> List[str]:
    """Génère les variantes textuelles d'un nombre (5400, 5 400, 5.400, 5400,00)."""
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        number = float(value)
        integer = int(number)
        forms = {str(integer), f"{integer:,}".replace(",", " "), f"{integer:,}".replace(",", ".")}
        if number != integer:
            forms.update({str(number), str(round(number, 2))})
        return [normalize_text(form) for form in forms]
    return []


def is_grounded(value: Any, evidence: str) -> bool:
    """Vrai si ``value`` apparaît littéralement dans ``evidence``."""
    if value is None:
        return False
    if isinstance(value, (dict, list)):
        return bool(value) and all(is_grounded(item, evidence) for item in flatten_values(value))
    text = normalize_text(value)
    if not text:
        return False
    if text in normalize_text(evidence):
        return True
    return any(form and form in normalize_text(evidence) for form in _numeric_forms(value))


def flatten_values(value: Any) -> Iterable[Any]:
    """Aplatit récursivement dicts/listes pour le contrôle d'ancrage."""
    if isinstance(value, dict):
        for item in value.values():
            yield from flatten_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from flatten_values(item)
    elif isinstance(value, bool):
        return
    else:
        yield value


def is_excerpt(evidence: str, source_text: str) -> bool:
    """Vrai si la preuve est bien un extrait du texte source (espaces normalisés)."""
    excerpt = normalize_text(evidence)
    source = normalize_text(source_text)
    return bool(excerpt) and excerpt in source


def _allowed_metadata_values(metadata: Dict[str, Any]) -> List[str]:
    """Valeurs de provenance autorisées même si absentes de l'extrait."""
    values: List[str] = []
    for key in ("etablissement", "universite", "title", "source_url"):
        value = metadata.get(key)
        if value:
            values.append(str(value))
    return [normalize_text(value) for value in values if normalize_text(value)]


def _rename_keys(value: Any) -> Any:
    """Rename récursivement les alias de clés vers les noms du contrat."""
    if isinstance(value, dict):
        renamed: Dict[str, Any] = {}
        for key, item in value.items():
            canonical = ALIASES.get(str(key), str(key))
            if canonical in renamed and renamed[canonical] != item:
                # En cas de collision, on garde la valeur la plus "riche".
                renamed[canonical] = item if len(str(item)) > len(str(renamed[canonical])) else renamed[canonical]
            else:
                renamed[canonical] = _rename_keys(item)
        return renamed
    if isinstance(value, list):
        return [_rename_keys(item) for item in value]
    return value


def _coerce_scalars(value: Any) -> Any:
    """Convertit les nombres écrits en chaîne (ex. ``"5400 DT"`` -> ``5400``)."""
    if isinstance(value, str):
        stripped = value.strip()
        match = re.fullmatch(r"(\d[\d\s.,]*)\s*(?:DT|TND|€|euros?)?", stripped, re.IGNORECASE)
        if match:
            digits = re.sub(r"[\s.]", "", match.group(1)).replace(",", ".")
            try:
                number = float(digits)
                return int(number) if number.is_integer() else number
            except ValueError:
                return stripped
        return stripped
    if isinstance(value, dict):
        return {key: _coerce_scalars(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_coerce_scalars(item) for item in value]
    return value


def _filter_grounded(
    mapping: Dict[str, Any],
    evidence: str,
    metadata_values: List[str],
    allowed_keys: Optional[set[str]],
    metadata_fields: set[str],
) -> Tuple[Dict[str, Any], int]:
    """Garde uniquement les champs ancrés ; retourne ``(champs, nb_supprimés)``."""
    kept: Dict[str, Any] = {}
    dropped = 0
    for key, value in mapping.items():
        if value is None or value == "" or value == []:
            continue
        if allowed_keys is not None and key not in allowed_keys and key not in metadata_fields:
            dropped += 1
            continue
        if key in metadata_fields and any(normalize_text(value) in meta for meta in metadata_values):
            kept[key] = value
            continue
        if isinstance(value, (dict, list)):
            # Les clés imbriquées (ex. les champs d'une matière dans un
            # programme) ne sont pas les mêmes que celles de l'entité parente :
            # on ne filtre donc que sur l'ancrage, pas sur `allowed_keys`.
            nested = _filter_grounded(
                value, evidence, metadata_values, None, metadata_fields
            ) if isinstance(value, dict) else None
            if nested is not None:
                kept[key], nested_dropped = nested
                dropped += nested_dropped
            else:
                list_kept = []
                for item in value:
                    if isinstance(item, dict):
                        sub, sub_dropped = _filter_grounded(
                            item, evidence, metadata_values, None, metadata_fields
                        )
                        dropped += sub_dropped
                        if sub:
                            list_kept.append(sub)
                    elif is_grounded(item, evidence):
                        list_kept.append(item)
                    else:
                        dropped += 1
                if list_kept:
                    kept[key] = list_kept
            continue
        if is_grounded(value, evidence):
            kept[key] = value
        else:
            dropped += 1
    return kept, dropped


def normalize_entity(
    raw: Any,
    source_text: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[Entity]:
    """Valide, renormalise et ancre une entité produite par le LLM ou le fallback.

    Retourne ``None`` lorsque l'entité n'est pas exploitable : preuve absente du
    document, champs obligatoires non ancrés ou type invalide. Le appelant
    compte ces rejets dans son résumé d'exécution.
    """
    if not isinstance(raw, dict):
        return None
    metadata = metadata or {}
    renamed = _rename_keys(raw)
    if not isinstance(renamed, dict):
        return None

    evidence_raw = renamed.pop("evidence", "") or ""
    evidence = re.sub(r"\s+", " ", str(evidence_raw)).strip()[:500]
    if not evidence or not is_excerpt(evidence, source_text):
        return None

    try:
        confidence = float(renamed.pop("confidence", 0.7))
    except (TypeError, ValueError):
        confidence = 0.7
    confidence = min(1.0, max(0.0, confidence))
    entity_type = str(renamed.pop("entity_type", "")).strip().lower()
    if entity_type not in ENTITY_REQUIREMENTS:
        return None

    match_raw = _coerce_scalars(renamed.get("match") or {})
    data_raw = _coerce_scalars(renamed.get("data") or {})
    if not isinstance(match_raw, dict) or not isinstance(data_raw, dict):
        return None

    metadata_values = _allowed_metadata_values(metadata)
    match, dropped_match = _filter_grounded(
        match_raw, evidence, metadata_values, None, METADATA_FIELDS
    )
    data, dropped_data = _filter_grounded(
        data_raw, evidence, metadata_values, ALLOWED_DATA_KEYS.get(entity_type), set()
    )

    requirements = ENTITY_REQUIREMENTS[entity_type]
    if not any(key in match for key in requirements["match"]):
        return None
    if requirements["data"] and not any(key in data for key in requirements["data"]):
        return None
    if not data:
        return None

    # Une valeur supprimée diminue la confiance : l'entité reste traçable mais
    # elle est pénalisée et pourra tomber sous le seuil de 0.65.
    confidence = max(0.0, confidence - 0.03 * (dropped_match + dropped_data))

    try:
        return Entity.model_validate({
            "entity_type": entity_type,
            "match": match,
            "data": data,
            "confidence": round(confidence, 3),
            "evidence": evidence,
        })
    except Exception:
        return None
