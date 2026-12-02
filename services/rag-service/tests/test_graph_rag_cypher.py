"""Régression Cypher : ne pas doubler les accolades des requêtes non formatées.

Les constantes typées passent par ``.format(rel_type=...)`` et doivent donc
échapper les accolades ; les constantes non typées sont envoyées telles quelles à
Neo4j et doivent contenir une syntaxe Cypher valide directement.
"""

from app.rag.graph_rag import _IN_ANY, _IN_TYPED, _OUT_ANY, _OUT_TYPED


def test_requetes_non_typees_sont_du_cypher_valide() -> None:
    """Les requêtes envoyées sans formatage ne doivent pas contenir de doubles accolades."""
    assert "MATCH (n {id: $id})-[r]->(m)" in _OUT_ANY
    assert "MATCH (m)-[r]->(n {id: $id})" in _IN_ANY
    assert "{{" not in _OUT_ANY
    assert "{{" not in _IN_ANY


def test_requetes_typees_restent_echappees_avant_formatage() -> None:
    """Les requêtes typées produisent du Cypher valide après injection du type vérifié."""
    sortante = _OUT_TYPED.format(rel_type="A_TARIF")
    entrante = _IN_TYPED.format(rel_type="A_TARIF")
    assert "MATCH (n {id: $id})-[r:A_TARIF]->(m)" in sortante
    assert "MATCH (m)-[r:A_TARIF]->(n {id: $id})" in entrante
