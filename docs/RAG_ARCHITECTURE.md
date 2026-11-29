# Architecture RAG — SmartCampus AI

## 1. Stratégie retenue : `Adaptive Hybrid Ensemble + Verify`

Un seul pipeline RAG ne suffit pas à couvrir des questions aussi diverses que
« c'est quoi le frais de scolarité ? », « quelles passerelles de la prépa IIT vers
l'ISB ? » et « compare Licence Info / Génie Logiciel ». Nous assemblons donc **plusieurs
architectures**, avec un routeur qui choisit le bon chemin et une étape de vérification
commune. Le mode `explain=true` rend visible la contribution de chaque branche.

```
Question (+ langue)
      │
      ▼
[1] Routeur adaptatif ──┬── DIRECT_LLM        (small talk, hors corpus)
                        ├── STRUCTURED_SQL    (chiffres, tarifs, durées)
                        ├── GRAPH_RAG         (passerelles, prérequis, débouchés)
                        ├── COMPLEX_MULTI_HOP (comparaison, 2+ sauts)
                        └── HYBRID_VECTOR_RAG (par défaut)
      │
      ▼
[2] Ensemble de récupération (parallèle)
      dense Qdrant (bge-m3)  +  sparse BM25  +  multi-query (RRF k=60)
      +  expansion parent-child  +  contexte graphe  +  faits SQL
      │
      ▼
[3] Cross-encoder rerank (bge-reranker-v2-m3) → top-k
      │
      ▼
[4] CRAG : évaluateur de pertinence
      RELEVANT → continuer | AMBIGUOUS → reformuler (max 2) | IRRELEVANT →
      « information officielle introuvable » (jamais d'invention)
      │
      ▼
[5] Génération Ollama qwen2.5:7b-instruct — prompt strict, citations [Source: titre, page]
      │
      ▼
[6] Self-RAG : vérification phrase par phrase contre les preuves ;
      suppression/régénération des affirmations non soutenues
      │
      ▼
Réponse + sources + route + reflection + branches (diagnostic)
```

## 2. Rôle de chaque architecture

| Architecture | Fichier | Ce qu'elle apporte | Quand elle est utilisée |
|---|---|---|---|
| Dense retrieval | `rag/vector_store.py` | Similarité sémantique, tolère les reformulations et l'Arabizi normalisé | toujours (sauf small talk) |
| Sparse BM25 | `rag/sparse.py` | Rappel des termes exacts (noms de formations, codes, sigles) | complément systématique |
| Multi-query + RRF | `rag/multi_query.py`, `rag/fusion.py` | Récupère des documents différents selon l'angle de la question | questions ambiguës / comparaisons |
| Reranking cross-encoder | `rag/rerank.py` | Précision du top-k après le rappel large | toujours |
| Parent-child | `rag/pipeline.py` | Petit chunk pour la pertinence, grand parent pour la génération | toujours |
| Graph RAG (Neo4j) | `rag/graph_rag.py` | Relations : prérequis, passerelles, débouchés, équivalences | questions relationnelles / multi-sauts |
| Text-to-SQL | `rag/sql_facts.py` | Chiffres exacts lus dans les tables métier via API interne | tarifs, durées, effectifs |
| Agentic RAG | `ai-agent-service/app/graph/` | Outils + mémoire + boucle de décision + HITL | parcours complet (profil → RDV) |
| CRAG | `rag/crag.py` | Détecte un contexte hors-sujet et reformule ou refuse | toujours |
| Self-RAG | `rag/self_rag.py` | Vérifie chaque affirmation avant de la renvoyer | toujours |

## 3. Fusion — formule

La fusion dense + sparse + variantes utilise le **Reciprocal Rank Fusion** :

```
RRF(d) = Σ_i  w_i / (k + rank_i(d)),   k = 60
```

`w_i` pondère la branche (dense 1.0, bm25 0.8, graphe 0.7, sql 1.2 pour les chiffres).
Le reranker cross-encoder applique ensuite `score_final = 0.7 * rerank + 0.3 * RRF_norm`.

## 4. Pourquoi cette combinaison (démo / soutenance)

- **Dense seul** rate les sigles et les numéros de formation → BM25 compense.
- **BM25 seul** rate les synonymes et l'Arabizi → dense compense.
- **Multi-query** révèle des documents que la question initiale n'atteint pas ; RRF
  évite de devoir calibrer des scores incomparables entre branches.
- **Graphe** répond aux questions que le texte seul ne relie pas (« passerelle »).
- **SQL** évite qu'un LLM inventera un tarif : la valeur vient de la table, pas du texte généré.
- **CRAG + Self-RAG** transforment un RAG « qui répond toujours » en RAG **fiable** :
  il sait dire « information officielle introuvable ».

`docs/EVALUATION.md` fournit un protocole pour **mesurer** chaque contribution en
activant/désactivant une branche via configuration et en comparant les métriques.

## 5. Indexation

- Collection Qdrant `smartcampus_rag`, vecteurs bge-m3 normalisés (1024 dim).
- Payload : `document_id`, `title`, `url`, `page`, `section`, `etablissement`,
  `parent_content`, `language`.
- Chaque chunk enfant pointe vers son parent ; la génération utilise le **parent**
  pour garder le contexte, tandis que le classement utilise l'enfant.
- Neo4j : nœuds `Formation`, `Matiere`, `Tarif`, `Etablissement` ; relations
  `ACCEDE_A`, `PRE_REQUIS`, `DONNE_DEBOUCHE`, `A_TARIF`. Cypher **paramétré**.
- Suppression d'un document : `DELETE /internal/index/{document_id}` nettoie
  Qdrant et Neo4j avant réindexation.

## 6. Garanties anti-hallucination

1. Aucun chiffre codé en dur (suppression des anciennes valeurs « 6800 DT »).
2. `evidence` obligatoire lors de la structuration ; confiance < 0.65 ignorée.
3. Réponse générée uniquement à partir des chunks rendus par le retrieveur.
4. Chaque phrase vérifiée par Self-RAG ; les phrases non soutenues sont retirées.
5. Si aucune source pertinente : message explicite, `grounded: false`, sources `[]`.
