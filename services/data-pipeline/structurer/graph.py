"""Construction du graphe de connaissances du contrat section 3.

Les nœuds et relations sont dérivés **uniquement** des entités validées. Les
identifiants sont déterministes (type + établissement + nom + empreinte de la
preuve) afin qu'un même document produit toujours le même graphe.
"""

from __future__ import annotations

import hashlib
import unicodedata
from typing import Any, Dict, List

from .models import Entity

#: Libellés Neo4j par type d'entité.
NODE_LABELS: Dict[str, str] = {
    "formation": "Formation",
    "tarif": "Tarif",
    "specialite": "Specialite",
    "programme": "Programme",
    "matiere": "Matiere",
    "equivalence": "Equivalence",
    "faq": "FAQ",
}

#: Relations simples, toujours orientées depuis l'entitésource vers la cible.
RELATION_TYPES: Dict[str, str] = {
    "tarif": "A_TARIF",
    "specialite": "A_SPECIALITE",
    "programme": "A_PROGRAMME",
    "equivalence": "EQUIVAUT_A",
}


def slugify(value: str, max_length: int = 40) -> str:
    """Transforme un libellé en slug ASCII stable pour les identifiants."""
    text = unicodedata.normalize("NFKD", value or "")
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    slug = "".join(char if char.isalnum() else "-" for char in text)
    slug = "-".join(part for part in slug.split("-") if part)
    return (slug or "element")[:max_length]


def entity_id(entity: Entity, etablissement: str) -> str:
    """Identifiant unique et reproductible d'une entité."""
    match = entity.match
    name = (
        match.get("nom") or match.get("formation_nom") or match.get("question")
        or match.get("type_tarif") or entity.entity_type
    )
    fingerprint = hashlib.sha256(entity.evidence.encode("utf-8")).hexdigest()[:6]
    return f"{entity.entity_type}:{slugify(etablissement)}:{slugify(str(name))}-{fingerprint}"


def build_graph(entities: List[Entity], etablissement: str) -> Dict[str, List[Dict[str, Any]]]:
    """Construit ``{"nodes": [...], "relationships": [...]}`` pour le contrat.

    Les relations relient les formations aux tarifs/spécialités/programmes
    lorsqu'une entité porte ``formation_nom``. Les équivalences sont reliées à
    leur formation cible. Les FAQ restent des nœuds isolés mais consultables.
    """
    nodes: Dict[str, Dict[str, Any]] = {}
    relationships: List[Dict[str, Any]] = []
    formation_ids: Dict[str, str] = {}

    for entity in entities:
        node_id = entity_id(entity, etablissement)
        properties = {key: value for key, value in entity.match.items() if isinstance(value, (str, int, float))}
        nodes[node_id] = {
            "id": node_id,
            "label": NODE_LABELS.get(str(entity.entity_type), "Entity"),
            "properties": properties,
        }
        if str(entity.entity_type) == "formation" and entity.match.get("nom"):
            formation_ids[slugify(str(entity.match["nom"]))] = node_id

    for entity in entities:
        source = entity_id(entity, etablissement)
        formation_name = entity.match.get("formation_nom")
        target = formation_ids.get(slugify(str(formation_name))) if formation_name else None
        if not target or source == target:
            continue
        relation_type = RELATION_TYPES.get(str(entity.entity_type))
        if relation_type:
            relationships.append({"from": source, "type": relation_type, "to": target})

    return {"nodes": list(nodes.values()), "relationships": relationships}
