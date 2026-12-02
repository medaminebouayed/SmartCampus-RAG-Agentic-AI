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

> **Statut : passe baseline complète, ablations en cours.** Les chiffres de la
> passe complète portent sur les **60/60 cas sans aucune erreur de transport**.
> Les trois passes d'ablation sont exécutées à la suite sur la même pile ; leurs
> tableaux sont remplis au fur et à mesure, jamais extrapolés. Les anciennes
> mesures de la passe interrompue (`exit 137`) ne sont pas reportées.

| Passe | Réponses exploitables | Erreurs de transport | Statut |
|---|---:|---:|---|
| Configuration complète | 60 / 60 | 0 | **terminée** |
| Sans reranker | — | — | en cours |
| Sans Self-RAG | — | — | non démarrée |
| Sans reranker ni Self-RAG | — | — | non démarrée |

Sur la passe complète, la vérification des chaînes interdites
(`answer_must_not_include`) couvre **30/60** cas : les blocs 0–20 ont été
produits avant l'ajout de ce contrôle au script. Elle est donc reportée comme
partielle, pas comme un 100 % sur 60 cas.

### 4.1 Configuration complète

| Métrique | Résultat |
|---|---:|
| Intent accuracy | 56,7 % (34/60) |
| Grounded rate | 26,0 % (13/50 cas avec source attendue) |
| Refus strict (aucune source citée) | 50,0 % (5/10 refus attendus) |
| Refus explicite (texte d'abstention, aucun fait interdit) | 88,9 % (8/9 cas audités) |
| Domain recall | 72,0 % (36/50 cas avec domaine attendu) |
| Latence p50 / p95 | 24 065 / 43 882 ms |
| Erreurs de transport | 0 / 60 |
| Chaînes interdites absentes | 100 % sur 30/60 cas vérifiés |

Deux mesures de refus sont publiées parce qu'elles ne répondent pas à la même
question. Le **refus strict** exige qu'aucune source ne soit citée ; il pénalise
les réponses qui affichent des extraits puis concluent « information
introuvable ». Le **refus explicite** vérifie que la réponse s'abstient sans
affirmer de fait interdit ; c'est la métrique qui correspond à la cible
« 0 affirmation inventée ». Les deux sont conservées, aucune n'est présentée
comme un sans-faute.

Lecture honnête : le routage est meilleur que le hasard mais reste sous la cible
de 90 % ; la groundedness (26 %) est **insuffisante** pour une revendication de
production. Les causes observées sont détaillées en §5.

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
- Les relations du graphe restent dépendantes de la qualité de l'extraction LLM.
  Vérifié le 2026-12-02 : Neo4j contient 125 nœuds `Formation`, 3 `Specialite`,
  1 `Tarif` et **une seule** relation `A_TARIF`. Ces 125 nœuds ne correspondent
  qu'à 36 noms distincts (par exemple 19 « Licence » ISB, 15 « Master » ISB) :
  l'identifiant inclut un suffixe dérivé du document, donc le même intitulé est
  créé plusieurs fois. Une déduplication par `(université, nom normalisé)` reste
  à faire ; elle n'est pas simulée ici. Aucune relation n'est fabriquée pour
  combler les trous : cela violerait la règle d'ancrage et interdirait toute
  citation vérifiable.
- PostgreSQL et Neo4j ne portent pas le même grain : 34 lignes `formations`
  (entités métier consolidées) contre 125 nœuds `Formation` (entités de graphe
  par document). Cet écart est assumé et documenté, pas présenté comme une
  correspondance exacte.

### 5.1 Lecture des métriques (passe complète, 60 cas)

**Routage.** Le routeur est déterministe (`services/rag-service/app/rag/router.py`) :
il combine des motifs français et arabizi. La matrice de confusion montre que
l'essentiel de l'erreur vient de `COMPLEX_MULTI_HOP`, reconnu 1 fois sur 11 et
envoyé vers `STRUCTURED_SQL` (5 cas) ou `GRAPH_RAG` (4 cas). À l'inverse,
`STRUCTURED_SQL` est bien reconnu (13/15). Deux causes distinctes expliquent
plusieurs erreurs. D'abord, la route est choisie par **ordre de priorité**
(multi-sauts > SQL > graphe > hybride) et non par score maximal : un signal
faible de graphe l'emporte sur un score hybride plus élevé (q010, q045, q048).
Ensuite, le mot arabizi `b9adeh` est normalisé en `combien`, ce qui déclenche
SQL même quand la question ne porte pas sur un prix (q050, q055). Corriger cela
demanderait de changer la politique de routage et de rejouer le benchmark : ce
n'est pas revendiqué ici, et le score de 56,7 % est publié tel quel.

**Parité multilingue.** La ventilation par langue (produite par
`scripts/aggregate_eval.py`) est nettement défavorable aux variantes tunisiennes :

| Langue | Cas | Intent | Grounded | Refus strict |
|---|---:|---:|---:|---:|
| Français | 47 | 61,7 % (29/47) | 30,0 % (12/40) | 57,1 % (4/7) |
| Derja (tn) | 8 | 62,5 % (5/8) | 0,0 % (0/6) | 50,0 % (1/2) |
| Arabizi | 5 | 0,0 % (0/5) | 25,0 % (1/4) | 0,0 % (0/2) |

Les échantillons tn/arabizi sont petits (13 cas) : les pourcentages sont
indicatifs, mais l'écart de groundedness (0 % en derja) est réel et interdit de
présenter la parité multilingue comme acquise.

**Groundedness stricte.** `grounded=false` ne signifie pas « réponse sans
source » : le Self-RAG est en tout-ou-rien (`self_rag.py`), une seule phrase non
soutenue suffit à invalider la réponse, même si le reste est correctement cité.
Plusieurs réponses notées non sourcées contiennent ainsi du contenu officiel
(q032, q033, q035). Cette sévérité explique une partie du 26 %, sans l'excuser :
la cible de production reste 95 %.

**Refus.** Les cinq échecs du refus strict se répartissent en trois cas qui
affichent « information introuvable » tout en listant des extraits (q052, q055,
q059), un cas sans réponse textuelle auditable (q015) et une vraie réponse
substantielle sur une question hors corpus (q058). C'est ce dernier que la
métrique « refus explicite » isole ; elle atteint 88,9 % (8/9 audités), pas
100 %.
