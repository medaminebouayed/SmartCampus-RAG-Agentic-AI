# Résultats d'évaluation — SmartCampus AI

> Rapport de reproductibilité généré le 2026-11-29 après ingestion complète du corpus
> officiel. Les chiffres ci-dessous sont produits par `scripts/evaluate_rag.py`
> sur `tests/evaluation/golden_questions.jsonl`, sans juge LLM externe.

## 1. Environnement réel

| Composant | Version / valeur observée |
|---|---|
| Hôte GPU | NVIDIA GeForce RTX 5070 Laptop GPU |
| Mémoire GPU | 8151 MiB |
| Driver NVIDIA | 617.42 |
| CUDA (PyTorch) | 12.8 |
| PyTorch | 2.8.0+cu128 (`cuda_available=True`) |
| Transformers | 5.24.1 |
| Sentence-Transformers | 5.4.0 |
| Docker Engine | 29.5.2 (runtime `nvidia`) |
| LLM local | `qwen2.5:7b-instruct` via Ollama, CUDA |
| Embeddings | `BAAI/bge-m3`, 1024 dimensions, CUDA |
| Reranker | `BAAI/bge-reranker-v2-m3`, CUDA |
| Audio | Whisper `small`, `float16`, CUDA |

Aucun embedding de repli haché, aucun CPU fallback et aucun fine-tuning de
production ne sont utilisés. Les modèles sont chargés séquentiellement en raison
de la mémoire GPU limitée.

État des magasins vérifié le 2026-12-02 sur la pile redémarrée avec
`SKIP_CRAWL=true` (aucune ré-ingestion, uniquement relecture des volumes) :

| Magasin | État observé |
|---|---|
| Manifeste de crawl (`data/scraped/manifest.jsonl`) | 967 enregistrements, **878 documents uniques** (URL + SHA-256), 254,3 Mo |
| `data/processed/published_documents.json` | 822 identifiants — **cache local en retard** sur la base, non utilisé comme source de vérité |
| PostgreSQL | **1 116 documents** (1 116 hachages distincts, 194 `source_url` distinctes), 647 versions, 647 traitements, 34 formations, 1 tarif |
| Qdrant | **18 687 points**, 1 024 dimensions, distance Cosine, statut `green` |
| Neo4j | 125 `Formation`, 3 `Specialite`, 1 `Tarif`, 1 relation `A_TARIF` |

Le manifeste est un journal de crawl, pas une preuve d'indexation : il contient
des passages répétés (967 lignes pour 878 documents uniques) et l'indexation
réelle se vérifie dans PostgreSQL, Qdrant et Neo4j. Le fichier
`published_documents.json` a été écrit avant la fin de la dernière reprise et
n'est donc pas aligné avec la base ; l'état autoritatif est PostgreSQL.

Les 11 erreurs sources du crawl (certains PDF ISB indisponibles et l'hôte
`www.nau.tn` en TLS invalide) sont journalisées ; elles ne produisent aucune
citation. `docker compose ps` affiche le conteneur d'ingestion terminé avec le
code 1 uniquement parce que ces erreurs sources comptent dans le code de sortie,
alors que `documents_failed = 0` et `publish_failures = 0`.

## 2. Jeu de référence

60 cas uniques :

| Intention | Cas |
|---|---:|
| `STRUCTURED_SQL` | 15 |
| `GRAPH_RAG` | 13 |
| `COMPLEX_MULTI_HOP` | 11 |
| `HYBRID_VECTOR_RAG` | 21 |
| **Total** | **60** |

Langues : 47 français, 8 tunisien (derja), 5 arabizi. 10 cas sont des refus
attendus hors corpus.

## 3. Protocole

```bash
python scripts/smoke.py --host http://localhost
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1 --ablate no_reranker
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1 --ablate no_self_rag
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1 --ablate no_reranker,no_self_rag
```

`explain=true` est envoyé pour chaque cas : `branches.ablation` confirme que
l'ablation demandée a bien été appliquée à la requête courante. Une première
passe à `--workers 4` a été annulée après un redémarrage du daemon Docker qui a
interrompu tous les conteneurs ; ses mesures ne sont pas reportées. La passe
retenue exécute des blocs de 10 cas (`--offset`/`--limit`) avec **`--workers 1`**,
un contrôle `/health/ready` avant chaque bloc et une restauration automatique
de la pile si nécessaire. Les diagnostics bruts sont agrégés depuis les fichiers
`--jsonl` par `scripts/aggregate_eval.py`.

Le passage à `--workers 1` et la borne `OLLAMA_NUM_PARALLEL=1` /
`OLLAMA_CONTEXT_LENGTH=4096` font suite à un incident réel : avec cinq slots KV
simultanés, `qwen2.5:7b`, bge-m3 et le reranker ne cohabitent pas dans les 8 Go
de VRAM. Les conteneurs `ollama` et `rag-service` se sont arrêtés (`exit 137`)
et les blocs suivants ont renvoyé des erreurs de transport. La configuration
actuelle a été validée par deux passes courtes (3 cas complets, 2 cas avec
ablation) avant la relance complète.

Un défaut Cypher a également été corrigé avant la passe retenue : les requêtes
voisinage non typées utilisaient `{{id: $id}}` au lieu de `{id: $id}`, ce qui
rendait la branche Graph RAG indisponible (`50N42`). La régression est couverte
par `services/rag-service/tests/test_graph_rag_cypher.py`.

## 4. Résultats

> **Statut : évaluation incomplète.** La passe complète n'a pas abouti. Les
> conteneurs `ollama` et `rag-service` se sont arrêtés pendant la première
> ablation (`exit 137`, sans `OOMKilled` cgroup), puis un redémarrage du serveur
> a supprimé la pile. Les chiffres ci-dessous proviennent uniquement des
> diagnostics JSONL réellement produits ; aucune valeur n'est extrapolée.

| Passe | Réponses exploitables | Erreurs de transport | Statut |
|---|---:|---:|---|
| Configuration complète | 53 / 60 | 7 | partiel, non recompté comme passe finale |
| Sans reranker | 10 / 60 | 50 | interrompu (service indisponible dès le 2e bloc) |
| Sans Self-RAG | 0 / 60 | 60 | non exécuté (serveur redémarré) |
| Sans reranker ni Self-RAG | 0 / 60 | 60 | non exécuté (serveur redémarré) |

La métrique d'ablation n'est donc validée que sur les 10 réponses de la
deuxième passe (`10/60` assertions `branches.ablation` conformes). Les tableaux
ci-dessous restent à compléter après une réexécution complète sur une pile
stable.

### 4.1 Configuration complète

| Métrique | Résultat |
|---|---:|
| Intent accuracy | — |
| Grounded rate | — |
| Refus hors corpus | — |
| Domain recall | — |
| Latence p50 / p95 | — |

### 4.2 Ablation — sans reranker

| Métrique | Résultat |
|---|---:|
| Intent accuracy | — |
| Grounded rate | — |
| Refus hors corpus | — |
| Domain recall | — |
| Latence p50 / p95 | — |

### 4.3 Ablation — sans Self-RAG

| Métrique | Résultat |
|---|---:|
| Intent accuracy | — |
| Grounded rate | — |
| Refus hors corpus | — |
| Domain recall | — |
| Latence p50 / p95 | — |

### 4.4 Ablation — sans reranker ni Self-RAG

| Métrique | Résultat |
|---|---:|
| Intent accuracy | — |
| Grounded rate | — |
| Refus hors corpus | — |
| Domain recall | — |
| Latence p50 / p95 | — |

## 5. Limites connues

- Le corpus est limité aux cinq domaines officiels autorisés ; les médias
  (images/vidéos) sont exclus par le crawler.
- Le certificat de `www.nau.tn` est invalide : la racine canonique `https://nau.tn`
  est utilisée et la vérification TLS n'est jamais désactivée.
- Quelques PDF ISB échouent définitivement au téléchargement ; ils sont
  journalisés comme erreurs sources et ne produisent aucune citation inventée.
- Les relations du graphe restent dépendantes de la qualité de l'extraction LLM :
  les entités de faible confiance sont rejetées plutôt qu'écrites. Sur le corpus
  final, 400 des 1 113 charges utiles structurées contiennent au moins une
  entité (643 `formation`, 9 `specialite`, 1 `tarif`) ; seules 10 entités non
  formation portent un `formation_nom` réellement ancré dans leur preuve, d'où
  une seule relation `A_TARIF` dans Neo4j. Aucune relation n'est fabriquée pour
  combler ce vide : cela violerait la règle d'ancrage et interdirait toute
  citation vérifiable.
