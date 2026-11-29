# Évaluation — RAG, dialectes, parcours

Objectif : **mesurer** la contribution de chaque architecture RAG au lieu de simplement
déclarer « nous avons tout assemblé ». Le mode `?explain=true` du RAG expose les branches
et leurs scores, ce qui rend l'évaluation reproductible.

## 1. Jeu de référence (golden set)

Fichier : `tests/evaluation/golden_questions.jsonl` (**60 cas livrés** : 15 SQL,
13 graphe, 11 multi-sauts, 21 hybride — dont 13 en derja/arabizi — et 10 refus
hors corpus). Chaque ligne :

```json
{
  "id": "q001",
  "question": "Quels sont les frais de scolarité de la licence informatique à l'IIT ?",
  "language": "fr",
  "intent": "STRUCTURED_SQL",
  "expected_facts": ["frais", "licence informatique", "IIT"],
  "expected_source_domains": ["iit.tn"],
  "answer_must_include": [],
  "answer_must_not_include": ["6800"]
}
```

Catégories à couvrir (≥10 questions chacune) :
1. **Faits chiffrés** (tarifs, durées) → doit utiliser `STRUCTURED_SQL`.
2. **Relations** (passerelles, prérequis, débouchés) → `GRAPH_RAG`.
3. **Comparaisons multi-sauts** → `COMPLEX_MULTI_HOP`.
4. **Questions générales** → `HYBRID_VECTOR_RAG`.
5. **Derja / Arabizi** (`b9adeh kifech ninscri...`) → détection + même exactitude qu'en français.
6. **Hors corpus** (question sans réponse officielle) → `grounded: false` et **0 invention**.

## 2. Protocole

```bash
make ingest                                   # corpus réel
python scripts/evaluate_rag.py --base-url http://localhost:8002
```

Le script envoie toujours `explain: true` : les branches et leurs diagnostics sont
donc présents dans chaque réponse, sans option CLI supplémentaire.

Ablations disponibles sans modifier le code : redémarrer `rag-service` avec
`RERANKER_ENABLED=false` et/ou `SELF_RAG_ENABLED=false`, puis relancer le benchmark.
Le drapeau `--ablate` est transmis au service pour les scénarios futurs ; il est
signalé comme non appliqué tant que le service ne l'implémente pas.

## 3. Métriques

| Métrique | Définition | Cible |
|---|---|---|
| Faithfulness | proportion d'affirmations soutenues par les sources citées | ≥ 0.95 |
| Answer relevance | pertinence de la réponse par rapport à la question (LLM-judge Qwen) | ≥ 0.85 |
| Context precision | part des chunks pertinents dans le top-k | ≥ 0.75 |
| Context recall | part des chunks nécessaires effectivement récupérés | ≥ 0.80 |
| Intent accuracy | route prédite == route attendue | ≥ 0.90 |
| Groundedness rate | réponses avec `grounded: true` quand une source existe | ≥ 0.95 |
| Refusal quality | hors corpus : 0 affirmation inventée | 100 % |
| Dialect parity | écart de faithfulness fr vs tn/arabizi | ≤ 0.05 |
| Latency p50 / p95 | mesuré par `latency_ms` | p95 < 8 s (GPU NVIDIA) |

Rapport généré : `docs/EVALUATION_RESULTS.md` (non versionné tant que le corpus n'est pas
ingéré). Le script imprime un tableau Markdown prêt pour la soutenance.

## 4. Pourquoi l'ablation est importante

Le tableau suivant est **le format attendu** (valeurs à remplir après exécution) :

| Configuration | Faithfulness | Context recall | Intent accuracy | p95 |
|---|---|---|---|---|
| Dense seul | — | — | — | — |
| Dense + BM25 | — | — | — | — |
| + Multi-query / RRF | — | — | — | — |
| + Reranker | — | — | — | — |
| + GraphRAG | — | — | — | — |
| + SQL facts | — | — | — | — |
| + CRAG + Self-RAG (**complet**) | — | — | — | — |

Chaque ligne répond à une question de la soutenance : « qu'apporte telle architecture ? ».

## 5. Évaluation du parcours (au-delà du RAG)

- Tests de contrat : statut `EXPLORATION → ... → INSCRIT`, refus des transitions
  illégales (`409 CANDIDATE_001`).
- Tests RBAC : enseignant sur candidat non affecté → `403 CANDIDATE_003`.
- Tests RGPD : export contient bien profil + conversations + QCM + RDV ; effacement
  conserve la trace d'audit 30 j puis supprime.
- Tests audio : formats refusés → `415 WHISPER_001`, >10 Mo → `413 WHISPER_002`.
- Tests de structuration : document contenant une **nouvelle** formation → création de
  ligne ; document modifiant un tarif existant → update + `VersionDocument`.

Ces tests sont dans les `tests/` de chaque service et dans `tests/contract/`.
