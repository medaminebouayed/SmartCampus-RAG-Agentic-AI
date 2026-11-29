"""
Paquet du moteur RAG — phases 1 à 5 de `RAG_ARCHITECTURE.md`.

Organisation :

* `embeddings` : embeddings denses réels (`BAAI/bge-m3`) ;
* `vector_store` : Qdrant (upsert, recherche filtrée, scroll, suppression) ;
* `sparse` : BM25 Okapi reconstruit depuis les payloads Qdrant ;
* `rerank` : cross-encodeur `BAAI/bge-reranker-v2-m3` ;
* `fusion` : RRF (k=60) et hybridation pondérée alpha ;
* `multi_query` : variantes, décomposition et recherche à 2 sauts ;
* `router` : routage adaptatif (français + arabizi tunisien) ;
* `crag` / `self_rag` : évaluation corrective et vérification des affirmations ;
* `graph_rag` : Neo4j ou NetworkX embarqué ;
* `sql_facts` : faits déterministes via `core-backend` (jamais de chiffres en dur) ;
* `generator` : Ollama + citations `[Source: titre, page]` ;
* `pipeline` : orchestration complète et branches d'explication.

Les imports lourds (sentence-transformers, qdrant-client, neo4j, networkx)
sont toujours *paresseux* : importer ce paquet ne télécharge aucun modèle et
ne nécessite aucune infrastructure externe.
"""
