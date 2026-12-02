"""
Graph RAG — Neo4j et repli embarqué NetworkX (Phase 4).

Deux moteurs partagent la même interface `GraphBackend` :

* `Neo4jBackend` (défaut, `GRAPH_BACKEND=neo4j`) : driver officiel `neo4j://`,
  UPSERT paramétré de nœuds/relations et Cypher de voisinage pour les
  passerelles, prérequis, équivalences et débouchés ;
* `EmbeddedBackend` (`GRAPH_BACKEND=embedded`) : graphe NetworkX en mémoire,
  démarrage instantané pour les tests et les déploiements légers.

Sécurité : les requêtes Cypher pré-construites ne contiennent **jamais** de
donnée utilisateur interpolée. Les identifiants, propriétés, nœuds et
relations sont passés comme paramètres `$id`, `$properties`, etc. Les seules
parties dynamiques sont les *labels* et *types* de relation, validés par une
whitelist syntaxe (les identifiants Cypher ne peuvent pas être paramétrés).
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from ..core.config import Settings, get_settings
from ..core.errors import RagError, RagErrorCode
from .sparse import tokenize

logger = logging.getLogger(__name__)

_LABEL_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")
_REL_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

# Cypher pré-construit : seuls les labels/types validés sont injectés.
_NODE_UPSERT = (
    "MERGE (n:{label} {{id: $id}}) "
    "SET n.label = $label, n += $properties, "
    "n.document_id = $document_id, "
    "n.document_ids = CASE "
    "  WHEN n.document_ids IS NULL THEN [$document_id] "
    "  WHEN NOT $document_id IN n.document_ids THEN n.document_ids + [$document_id] "
    "  ELSE n.document_ids END"
)
_REL_UPSERT = (
    "MATCH (a {{id: $from_id}}), (b {{id: $to_id}}) "
    "MERGE (a)-[r:{rel_type}]->(b) "
    "SET r += $properties, r.document_id = $document_id"
)
_OUT_ANY = (
    # Requête utilisée telle quelle (sans .format) : les accolades Cypher
    # doivent donc rester simples, contrairement aux variantes typées.
    "MATCH (n {id: $id})-[r]->(m) "
    "RETURN m.id AS id, labels(m) AS labels, properties(m) AS properties, "
    "type(r) AS relation, 'out' AS direction LIMIT $limit"
)
_IN_ANY = (
    "MATCH (m)-[r]->(n {id: $id}) "
    "RETURN m.id AS id, labels(m) AS labels, properties(m) AS properties, "
    "type(r) AS relation, 'in' AS direction LIMIT $limit"
)
_OUT_TYPED = (
    "MATCH (n {{id: $id}})-[r:{rel_type}]->(m) "
    "RETURN m.id AS id, labels(m) AS labels, properties(m) AS properties, "
    "type(r) AS relation, 'out' AS direction LIMIT $limit"
)
_IN_TYPED = (
    "MATCH (m)-[r:{rel_type}]->(n {{id: $id}}) "
    "RETURN m.id AS id, labels(m) AS labels, properties(m) AS properties, "
    "type(r) AS relation, 'in' AS direction LIMIT $limit"
)
_FIND_NODES = (
    "MATCH (n) "
    "WHERE any(token IN $tokens WHERE "
    "  toLower(coalesce(n.nom, '')) CONTAINS token OR "
    "  toLower(coalesce(n.id, '')) CONTAINS token OR "
    "  toLower(coalesce(n.description, '')) CONTAINS token) "
    "RETURN n.id AS id, labels(n) AS labels, properties(n) AS properties "
    "LIMIT $limit"
)


@dataclass(slots=True)
class GraphFact:
    """Relation ou nœud du graphe, converti en preuve textuelle."""

    text: str
    score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_excerpt: bool = False) -> dict[str, Any]:
        """Projection JSON pour `/rag/retrieve`."""
        result: dict[str, Any] = {
            "id": self.metadata.get("id", ""),
            "relation": self.metadata.get("relation", ""),
            "score": round(float(self.score), 4),
        }
        if include_excerpt:
            result["excerpt"] = self.text[:400]
        return result


def _validate_label(value: str) -> str:
    """Valide un label Cypher (les labels ne sont pas paramétrables)."""
    if not _LABEL_RE.match(str(value)):
        raise RagError(
            f"Label de graphe invalide : {value!r}",
            code=RagErrorCode.VALIDATION_ERROR,
            status_code=422,
        )
    return str(value)


def _validate_rel_type(value: str) -> str:
    """Valide un type de relation Cypher (non paramétrable non plus)."""
    if not _REL_TYPE_RE.match(str(value)):
        raise RagError(
            f"Type de relation invalide : {value!r}",
            code=RagErrorCode.VALIDATION_ERROR,
            status_code=422,
        )
    return str(value)


class GraphBackend:
    """Interface commune Neo4j / embarqué."""

    name = "base"

    def upsert(
        self, nodes: Iterable[Any], relationships: Iterable[Any], document_id: str = ""
    ) -> tuple[int, int]:
        """Insère ou met à jour nœuds et relations."""
        raise NotImplementedError

    def find_nodes(self, query: str, limit: int = 5) -> list[tuple[str, float, dict[str, Any]]]:
        """Trouve les nœuds dont les propriétés recouvrent la requête."""
        raise NotImplementedError

    def neighbors(
        self, node_id: str, *, relation_type: str | None = None,
        depth: int = 1, limit: int = 20,
    ) -> list[GraphFact]:
        """Parcourt le voisinage entrant/sortant jusqu'à `depth` sauts."""
        raise NotImplementedError

    def delete_document(self, document_id: str) -> int:
        """Supprime les nœuds créés par un document et leurs relations."""
        raise NotImplementedError

    def health_check(self) -> bool:
        """Vérifie la disponibilité du moteur (pour `/health/ready`)."""
        raise NotImplementedError


class Neo4jBackend(GraphBackend):
    """Backend Neo4j natif (`neo4j://`)."""

    name = "neo4j"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._driver: Any | None = None
        self._lock = threading.Lock()

    @property
    def driver(self) -> Any:
        """Ouvre le driver paresseusement et le met en cache."""
        if self._driver is None:
            with self._lock:
                if self._driver is None:
                    try:
                        from neo4j import GraphDatabase
                    except ImportError as exc:  # pragma: no cover - dépend de l'image
                        raise RagError(
                            "Le driver neo4j n'est pas installé",
                            code=RagErrorCode.GRAPH_ERROR,
                            status_code=500,
                        ) from exc
                    self._driver = GraphDatabase.driver(
                        self.settings.neo4j_uri,
                        auth=(self.settings.neo4j_user, self.settings.neo4j_password),
                    )
        return self._driver

    def upsert(
        self, nodes: Iterable[Any], relationships: Iterable[Any], document_id: str = ""
    ) -> tuple[int, int]:
        node_list = list(nodes)
        rel_list = list(relationships)
        if not node_list and not rel_list:
            return 0, 0
        with self.driver.session() as session:
            for node in node_list:
                label = _validate_label(node.label)
                properties = dict(node.properties or {})
                properties.pop("document_id", None)
                session.run(
                    _NODE_UPSERT.format(label=label),
                    id=str(node.id),
                    label=label,
                    properties=properties,
                    document_id=document_id,
                )
            for rel in rel_list:
                rel_type = _validate_rel_type(rel.type)
                session.run(
                    _REL_UPSERT.format(rel_type=rel_type),
                    from_id=str(rel.source),
                    to_id=str(rel.target),
                    rel_type=rel_type,
                    properties={},
                    document_id=document_id,
                )
        return len(node_list), len(rel_list)

    def find_nodes(self, query: str, limit: int = 5) -> list[tuple[str, float, dict[str, Any]]]:
        tokens = tokenize(query)
        if not tokens:
            return []
        with self.driver.session() as session:
            result = session.run(_FIND_NODES, tokens=tokens, limit=max(limit * 10, 50))
            candidates: list[tuple[str, float, dict[str, Any]]] = []
            for record in result:
                properties = dict(record.get("properties") or {})
                haystack = " ".join(str(value) for value in properties.values()).lower()
                matched = sum(1 for token in tokens if token in haystack or token in str(record.get("id", "")).lower())
                score = matched / len(tokens)
                candidates.append((str(record.get("id", "")), score, properties))
        candidates.sort(key=lambda item: (-item[1], item[0]))
        return candidates[:limit]

    def neighbors(
        self, node_id: str, *, relation_type: str | None = None,
        depth: int = 1, limit: int = 20,
    ) -> list[GraphFact]:
        if relation_type:
            out_query = _OUT_TYPED.format(rel_type=_validate_rel_type(relation_type))
            in_query = _IN_TYPED.format(rel_type=_validate_rel_type(relation_type))
        else:
            out_query, in_query = _OUT_ANY, _IN_ANY
        facts: list[GraphFact] = []
        visited: set[str] = {node_id}
        frontier: list[str] = [node_id]
        for hop in range(1, max(1, depth) + 1):
            next_frontier: list[str] = []
            with self.driver.session() as session:
                for current in frontier:
                    for query in (out_query, in_query):
                        result = session.run(query, id=current, limit=limit)
                        for record in result:
                            target = str(record.get("id", ""))
                            if not target or target in visited:
                                continue
                            visited.add(target)
                            next_frontier.append(target)
                            properties = dict(record.get("properties") or {})
                            label = ", ".join(record.get("labels") or []) or "Noeud"
                            relation = str(record.get("relation", ""))
                            name = properties.get("nom") or properties.get("name") or target
                            text = (
                                f"{current} — [{relation}] → {label}: {name} "
                                f"({properties.get('universite', '')})"
                            )
                            facts.append(
                                GraphFact(
                                    text=text,
                                    score=1.0 / hop,
                                    metadata={
                                        "id": target,
                                        "relation": relation,
                                        "direction": record.get("direction"),
                                        "properties": properties,
                                        "hop": hop,
                                    },
                                )
                            )
                            if len(facts) >= limit:
                                return facts[:limit]
            frontier = next_frontier
            if not frontier:
                break
        return facts[:limit]

    def delete_document(self, document_id: str) -> int:
        with self.driver.session() as session:
            counted = session.run(
                "MATCH (n) WHERE $document_id IN coalesce(n.document_ids, []) "
                "OR n.document_id = $document_id RETURN count(n) AS total",
                document_id=document_id,
            ).single()
            total = int(counted["total"]) if counted else 0
            if total:
                session.run(
                    "MATCH (n) WHERE $document_id IN coalesce(n.document_ids, []) "
                    "OR n.document_id = $document_id DETACH DELETE n",
                    document_id=document_id,
                )
        return total

    def health_check(self) -> bool:
        """`verify_connectivity` est une vraie connexion réseau à Neo4j."""
        self.driver.verify_connectivity()
        return True

    def close(self) -> None:
        """Ferme le driver à l'arrêt du service."""
        if self._driver is not None:
            self.driver.close()
            self._driver = None


class EmbeddedBackend(GraphBackend):
    """Backend NetworkX en mémoire (`GRAPH_BACKEND=embedded`)."""

    name = "embedded"

    def __init__(self) -> None:
        self._graph: Any | None = None
        self._lock = threading.Lock()

    @property
    def graph(self) -> Any:
        """Crée le `DiGraph` à la première utilisation."""
        if self._graph is None:
            with self._lock:
                if self._graph is None:
                    try:
                        import networkx as nx
                    except ImportError as exc:  # pragma: no cover - dépend de l'image
                        raise RagError(
                            "networkx n'est pas installé",
                            code=RagErrorCode.GRAPH_ERROR,
                            status_code=500,
                        ) from exc
                    self._graph = nx.DiGraph()
        return self._graph

    def upsert(
        self, nodes: Iterable[Any], relationships: Iterable[Any], document_id: str = ""
    ) -> tuple[int, int]:
        node_list, rel_list = list(nodes), list(relationships)
        for node in node_list:
            node_id = str(node.id)
            existing = self.graph.nodes[node_id] if self.graph.has_node(node_id) else {}
            doc_ids = set(existing.get("document_ids", ()))
            if document_id:
                doc_ids.add(document_id)
            self.graph.add_node(
                node_id,
                label=str(node.label),
                document_ids=tuple(doc_ids),
                document_id=document_id or existing.get("document_id", ""),
                **(dict(node.properties or {})),
            )
        for rel in rel_list:
            self.graph.add_edge(
                str(rel.source),
                str(rel.target),
                relation=str(rel.type),
                document_id=document_id,
            )
        return len(node_list), len(rel_list)

    def find_nodes(self, query: str, limit: int = 5) -> list[tuple[str, float, dict[str, Any]]]:
        tokens = tokenize(query)
        if not tokens:
            return []
        candidates: list[tuple[str, float, dict[str, Any]]] = []
        for node_id, properties in self.graph.nodes(data=True):
            haystack = " ".join(str(value) for value in properties.values()).lower()
            matched = sum(1 for token in tokens if token in haystack or token in node_id.lower())
            if matched:
                candidates.append((str(node_id), matched / len(tokens), dict(properties)))
        candidates.sort(key=lambda item: (-item[1], item[0]))
        return candidates[:limit]

    def neighbors(
        self, node_id: str, *, relation_type: str | None = None,
        depth: int = 1, limit: int = 20,
    ) -> list[GraphFact]:
        if relation_type:
            relation_type = _validate_rel_type(relation_type)
        facts: list[GraphFact] = []
        visited: set[str] = {node_id}
        frontier: list[str] = [node_id]
        for hop in range(1, max(1, depth) + 1):
            following: list[str] = []
            for current in frontier:
                if not self.graph.has_node(current):
                    continue
                for target, attributes in list(self.graph.successors(current, data=True)) + list(
                    self.graph.predecessors(current, data=True)
                ):
                    relation = str(attributes.get("relation", ""))
                    if relation_type and relation != relation_type:
                        continue
                    if target in visited:
                        continue
                    visited.add(target)
                    following.append(target)
                    properties = dict(self.graph.nodes[target])
                    name = properties.get("nom") or properties.get("name") or target
                    facts.append(
                        GraphFact(
                            text=(
                                f"{current} — [{relation}] → {properties.get('label', 'Noeud')}: "
                                f"{name} ({properties.get('universite', '')})"
                            ),
                            score=1.0 / hop,
                            metadata={
                                "id": target,
                                "relation": relation,
                                "properties": properties,
                                "hop": hop,
                            },
                        )
                    )
                    if len(facts) >= limit:
                        return facts[:limit]
            frontier = following
            if not frontier:
                break
        return facts[:limit]

    def delete_document(self, document_id: str) -> int:
        victims = [
            node_id
            for node_id, properties in self.graph.nodes(data=True)
            if document_id in set(properties.get("document_ids", ()))
            or properties.get("document_id") == document_id
        ]
        if victims:
            self.graph.remove_nodes_from(victims)
        return len(victims)

    def health_check(self) -> bool:
        """Le graphe embarqué est toujours disponible après import de networkx."""
        self.graph  # noqa: B018 - force la création paresseuse
        return True


class GraphRAGRetriever:
    """Convertit les nœuds/voisins du graphe en preuves textuelles sourcées."""

    def __init__(self, backend: GraphBackend | None = None) -> None:
        self.settings = get_settings()
        self.backend = backend or get_graph_backend()

    def retrieve(self, query: str, top_k: int | None = None, depth: int | None = None) -> list[GraphFact]:
        """Recherche les entités de la question puis leur voisinage relationnel."""
        limit = top_k or self.settings.graph_max_facts
        hops = depth or self.settings.graph_traversal_depth
        nodes = self.backend.find_nodes(query, limit=max(2, limit))
        if not nodes:
            return []
        facts: list[GraphFact] = []
        seen: set[str] = set()
        for node_id, node_score, properties in nodes[: max(2, limit // 2)]:
            name = properties.get("nom") or properties.get("name") or node_id
            label = properties.get("label") or "Formation"
            key = f"node::{node_id}"
            if key not in seen:
                seen.add(key)
                facts.append(
                    GraphFact(
                        text=f"{label} : {name} ({properties.get('universite', '')})",
                        score=max(0.01, node_score),
                        metadata={"id": node_id, "properties": properties, "relation": "NOEUD"},
                    )
                )
            for fact in self.backend.neighbors(node_id, depth=hops, limit=limit):
                fact.score = max(0.01, node_score * fact.score)
                dedupe_key = fact.text
                if dedupe_key not in seen:
                    seen.add(dedupe_key)
                    facts.append(fact)
        facts.sort(key=lambda item: (-item.score, item.text))
        return facts[:limit]


# Singleton du backend, remplaçable dans les tests.
_backend: GraphBackend | None = None
_backend_lock = threading.Lock()


def get_graph_backend(settings: Settings | None = None) -> GraphBackend:
    """Retourne le backend sélectionné par `GRAPH_BACKEND`."""
    global _backend
    if _backend is None:
        with _backend_lock:
            if _backend is None:
                params = settings or get_settings()
                _backend = (
                    Neo4jBackend(params)
                    if params.graph_backend == "neo4j"
                    else EmbeddedBackend()
                )
                logger.info("Backend de graphe sélectionné : %s", _backend.name)
    return _backend


def set_graph_backend(backend: GraphBackend | Any | None) -> None:
    """Injecte un backend (tests) ou réinitialise le singleton."""
    global _backend
    _backend = backend
