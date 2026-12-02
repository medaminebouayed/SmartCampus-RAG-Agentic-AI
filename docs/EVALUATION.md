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
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1
```

Le script envoie toujours `explain: true` : les branches et leurs diagnostics sont
donc présents dans chaque réponse, sans option CLI supplémentaire. `--workers`
parallélise uniquement les appels HTTP (le service garde un état de requête
isolé). Sur la machine de référence (un seul GPU de 8 Go), la valeur retenue est
**`1`** : Ollama est borné à `OLLAMA_NUM_PARALLEL=1`, et lancer plusieurs
requêtes simultanées ne fait que saturer la VRAM partagée sans gain de débit.
`--limit 2` permet un contrôle rapide, `--offset 20 --limit 10` relance
uniquement un bloc après un incident Docker, et `--jsonl` écrit les diagnostics
bruts pour agréger les blocs.

Ablations disponibles sans modifier le code ni redémarrer le service :

```bash
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1 --ablate no_reranker
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1 --ablate no_self_rag
python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1 --ablate no_reranker,no_self_rag
```

`POST /rag/query` accepte `ablate` ; le pipeline applique l'option **uniquement à la
requête courante** et la trace dans `branches.ablation` (quand `explain=true`) ainsi que
dans `branches.reranker.mode` / `reflection.critique`. La configuration globale
`RERANKER_ENABLED` / `SELF_RAG_ENABLED` reste disponible pour une ablation permanente
en environnement de test.

Les blocs JSONL sont agrégés sans dépendance externe :

```bash
python scripts/aggregate_eval.py <dossier_jsonl> <resume.json>
```

Le script vérifie aussi que les chaînes de `answer_must_not_include` (valeur
inventée, secret) n'apparaissent pas dans la réponse ; la couverture est
indiquée séparément car les blocs produits avant l'ajout de ce contrôle ne
contiennent pas le champ. Il imprime enfin une ventilation par langue
(français / derja / arabizi) et la matrice de confusion du routeur : ces deux
vues rendent explicites les écarts de parité multilingue au lieu de les moyenner.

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
| Latency p50 / p95 | mesuré par `latency_ms` | p95 < 8 s sur GPU dédié ; **non atteint** sur le GPU portable de 8 Go (voir résultats) |

Les cibles de faithfulness, answer relevance et context precision/recall supposent
un juge LLM externe. `scripts/evaluate_rag.py` ne calcule **pas** ces métriques :
il produit l'intent accuracy, le grounded rate, le refus hors corpus, le domain
recall et les latences. Les valeurs de faithfulness ne sont donc pas annoncées
ici tant qu'un juge n'a pas été exécuté.

Rapport généré : `docs/EVALUATION_RESULTS.md`, qui conserve les valeurs mesurées
et signale explicitement tout protocole incomplet.

## 4. Pourquoi l'ablation est importante

Le script expose deux ablations réellement appliquées par requête : le reranker
et Self-RAG. Les autres briques (dense, BM25, multi-query, graphe, SQL) ne sont
pas désactivables via l'API ; elles ne font donc pas l'objet d'une ligne
d'ablation mesurée et ne sont pas présentées comme telles.

| Configuration | Intent accuracy | Grounded rate | Refus | p95 |
|---|---|---|---|---|
| Complet (dense + BM25 + graphe + SQL + CRAG + Self-RAG + reranker) | mesuré | mesuré | mesuré | mesuré |
| Sans reranker | mesuré | mesuré | mesuré | mesuré |
| Sans Self-RAG | mesuré | mesuré | mesuré | mesuré |
| Sans reranker ni Self-RAG | mesuré | mesuré | mesuré | mesuré |

Chaque ligne répond à une question de la soutenance : « qu'apporte telle brique ? ».
Les valeurs sont reportées dans `docs/EVALUATION_RESULTS.md`.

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
