# Architecture du Moteur RAG Fusionné — SmartCampus AI

Ce document constitue la référence technique de conception du système **RAG (Retrieval-Augmented Generation)** de SmartCampus AI. Il détaille la fusion méthodique des **5 phases architecturales** au sein d'un pipeline unifié, adaptatif et auto-réflexif.

---

## 1. Vue d'Ensemble de la Fusion des 5 Phases

```mermaid
flowchart TD
    UserQ[Requête Utilisateur / Vocale] --> Detect[Détection Dialecte & Normalisation Arabizi]
    Detect --> Routeur{Phase 5 : Routeur Adaptatif}

    Routeur -->|Salutations / Conversation Directe| DirectLLM[Génération Directe Qwen 2.5]
    Routeur -->|Tarifs / Durées / Chiffres Exacts| SQLFact[Phase 4 : Text-to-SQL Déterministe]
    Routeur -->|Relations / Prérequis / Débouchés| GraphRAG[Phase 4 : Graph RAG Neo4j / Embedded]
    Routeur -->|Comparaison Complexe / Multi-Questions| MultiHop[Phase 3 : Décomposition & Multi-Hop]
    Routeur -->|Recherche Sémantique Générale| RAGFusion[Phase 3 : Multi-Query & RAG-Fusion RRF]

    MultiHop & RAGFusion --> Dense[Phase 1 : Recherche Dense Vectorielle Qdrant]
    MultiHop & RAGFusion --> Sparse[Phase 2 : Recherche Sparse BM25 Okapi]

    Dense & Sparse --> HybridScore[Phase 2 : Fusion Hybride Alpha]
    HybridScore --> Rerank[Phase 2 : Reranker Cross-Encoder]
    Rerank --> ParentFetch[Phase 2 : Récupération Chunks Parents]

    ParentFetch --> CRAGEval{Phase 3 : Évaluateur CRAG}
    CRAGEval -->|Pertinent| Generator[Phase 1 : Générateur Ollama avec Citations]
    CRAGEval -->|Ambigu / Incomplet| RefineLoop[Phase 5 : Boucle de Raffinement Itératif]
    RefineLoop --> Dense

    SQLFact & GraphRAG --> Generator

    Generator --> SelfReflect{Phase 5 : Auto-Réflexion & Anti-Hallucination}
    SelfReflect -->|Vérifié & Sourcé| FinalResp[Réponse Finale Sourcée]
    SelfReflect -->|Hallucination Détectée| Regenerate[Régénération Contrainte]
    Regenerate --> FinalResp
```

---

## 2. Détail Technique des 5 Phases

### Phase 1 — Build a Reliable Baseline (Fondation Vectorielle Fiable)
*   **Objectif** : Disposer d'un socle RAG robuste et traçable.
*   **Chunking Sémantique** : Découpage par fenêtres glissantes avec chevauchement (*overlap*) pour conserver la continuité des phrases.
*   **Modèle d'Embeddings** : Représentation vectorielle dense via `BAAI/bge-m3` ou embeddings optimisés.
*   **Vector Store** : Base de données vectorielle **Qdrant** (ou moteur vectoriel compatible) indexant les représentations sémantiques.
*   **Citations de Sources** : Chaque réponse générée annote formellement les sources officielles : `[Source: Titre du document, Page]`.

---

### Phase 2 — Improve Retrieval Quality (Qualité & Précision de Récupération)
*   **Objectif** : Extraire des preuves plus riches et éliminer les faux positifs sémantiques.
*   **Recherche Hybride (BM25 + Dense)** :
    Combine la recherche par mots-clés exacts (BM25 Okapi) et la recherche vectorielle dense :
    $$\text{Score}_{\text{Hybride}} = \alpha \cdot \text{Score}_{\text{Dense}} + (1 - \alpha) \cdot \text{Score}_{\text{BM25\_Norm}}$$
*   **Reranking (Cross-Encoder)** :
    Un modèle de reranking réévalue les 10 meilleurs candidats en calculant l'attention croisée entre la requête et le document afin d'isoler les 2 ou 3 passages les plus pertinents.
*   **Contextual Retrieval** :
    Chaque chunk est préfixé par un en-tête contextuel global lors de l'indexation (`[Établissement: IIT | Document: Brochure Génie Info]`), évitant que le chunk perde son sens s'il est extrait isolément.
*   **Parent-Document Retrieval** :
    Indexation de petits fragments enfants (250 caractères) pour maximiser la précision de la recherche vectorielle, tout en restituant le bloc parent complet (1000 caractères) au LLM pour fournir un contexte narratif exhaustif.

---

### Phase 3 — Improve Reasoning (Raisonnement & Questions Complexes)
*   **Objectif** : Gérer l'ambiguïté, le code-switching et les questions comparatives complexes.
*   **Multi-Query Generation** : L'agent génère 3 à 4 formulations alternatives de la question afin de capturer synonymes et nuances dialectales.
*   **RAG-Fusion (Reciprocal Rank Fusion - RRF)** :
    Fusionne les classements obtenus par les multiples variantes de requêtes :
    $$\text{RRF\_Score}(d) = \sum_{q \in Q} \frac{1}{k + \text{rank}_q(d)} \quad (k = 60)$$
*   **Décomposition de Requêtes** : Découpe les questions comparatives (ex: *"Différence entre Prépa IIT et Licence ISB"*) en deux sous-requêtes indépendantes.
*   **Multi-Hop Retrieval** : Parcours itératif en 2 sauts pour récupérer les dépendances et prérequis non mentionnés dans la question initiale.
*   **Évaluateur CRAG (Corrective RAG)** : Évalue si les documents récupérés sont `RELEVANT`, `AMBIGUOUS` ou `IRRELEVANT` avant de lancer la génération, déclenchant une reformulation si nécessaire.

---

### Phase 4 — Introduce Structured Knowledge (Graphe de Connaissances & SQL)
*   **Objectif** : Traiter les relations complexes et les données tabulaires chiffrées sans hallucination.
*   **Graphe de Connaissances Multi-Moteur (Neo4j & Embedded)** :
    *   **Neo4j** : Support de requêtes Cypher complètes avec driver natif (`MATCH (f:Formation)-[:ACCEDE_A]->(p:Formation)...`), visualisable via Neo4j Browser (`http://localhost:7474`).
    *   **Graphe Embarqué Haute Performance (NetworkX)** : Moteur in-memory ultra-léger (10 Mo RAM, 5ms de démarrage), idéal pour les environnements de test et microservices légers.
    *   **Graph RAG** : Extraction des sous-graphes de voisinage (diplômes, passerelles, conditions d'équivalence, débouchés professionnels).
*   **Text-to-SQL Structuré** :
    Interrogation déterministe des tables relationnelles pour les requêtes précises portant sur les frais de scolarité, la durée des cycles et les semestres.

---

### Phase 5 — Introduce Intelligent Orchestration (Orchestration & Auto-Réflexion)
*   **Objectif** : Remplacer un pipeline rigide par un système agentique autonome capable de décider et d'auto-corriger ses sorties.
*   **Adaptive RAG** :
    Classification dynamique de la complexité de la requête dès l'entrée afin d'activer la stratégie optimale (`DIRECT_LLM`, `STRUCTURED_SQL`, `GRAPH_RAG`, `COMPLEX_MULTI_HOP`, `HYBRID_VECTOR_RAG`).
*   **Agentic RAG avec LangGraph** :
    Machine à états cyclique avec mémoire de conversation, routage conditionnel et points d'arrêt pour décision humaine (*Human-in-the-Loop*).
*   **Auto-Réflexion (Self-Reflection)** :
    Contrôle post-génération vérifiant que chaque affirmation produite est supportée par le contexte source, avec détection automatique d'hallucinations et régénération contrainte si nécessaire.
