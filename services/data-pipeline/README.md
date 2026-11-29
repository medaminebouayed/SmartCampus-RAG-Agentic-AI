# SmartCampus — Data Pipeline / Ingestion Worker

Worker **one-shot** qui crawl les cinq sites institutionnels, extrait le texte
et les tableaux, strukture les informations en entités contractuelles, puis
publie vers `core-backend` et `rag-service`.

## Cible de crawling

Uniquement (same-domain strict, `www.` ou nu) :

- `https://www.iit.tn`
- `https://www.isb.tn`
- `https://www.2i2s.tn`
- `https://nau.tn` (apex canonique ; `www.nau.tn` présente un certificat invalide)
- `https://www.isa.tn`

Le spider suit `sitemap.xml` (y compris les index) et les `<a href>` découvertes,
respecte `robots.txt` et son `Crawl-delay`, vérifie le TLS, limite la concurrence,
respecte un timeout de 15 s et une taille maximale de 50 Mo, et vérifie le MIME
réel avec `libmagic`. Images, vidéos, audios, archives et binaires sont exclus.

## Chaîne de traitement

```
crawl → extract → clean → chunk → structure → publish
```

1. **Crawl** : `crawler/spider.py` → documents + `manifest.jsonl` (provenance).
2. **Extract** : `extractors/` → texte, sections et tableaux (PDF via pypdf,
   DOCX via python-docx, DOC via antiword, HTML via BeautifulSoup, TXT/RTF/ODT).
3. **Clean** : `preprocessor/text_cleaner.py` → NFKC, boilerplate, espaces.
4. **Chunk** : `preprocessor/chunker.py` → parents ~1000 / enfants ~250,
   préfixe contextuel établissement + titre, IDs `{sha12}:c0007` / `:p0002`.
5. **Structure** : `structurer/` → Ollama `qwen2.5:7b-instruct` en mode JSON,
   prompt strict anti-invention, validation Pydantic, ancrage de chaque valeur
   dans `evidence`, seuil de confiance 0.65, fallback regex si Ollama est absent.
6. **Publish** : `publisher.py` → contrats §2 et §3 de `docs/CONTRACTS.md`,
   retries/backoff, en-tête `X-Internal-Token`, logs JSON structurés.

## Utilisation

### Dans Docker (recommandé)

```bash
# Pipeline complet (crawl + structuration + publication)
docker compose run --rm crawler-service

# Re-traitement des fichiers déjà téléchargés, sans réseau externe
docker compose run --rm -e SKIP_CRAWL=true -e DRY_RUN=true crawler-service
```

### En local

```bash
cd services/data-pipeline
python -m pip install -r requirements.txt
python pipeline_runner.py --dry-run --output-dir ./data/processed
```

### Mode « healthcheck » (CLI, sans dépendance externe)

```bash
python pipeline_runner.py --healthcheck
# {"status": "UP", "service": "data-pipeline"}
```

## Variables d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `SKIP_CRAWL` | `false` | Ignore le crawl et traite les fichiers présents |
| `DRY_RUN` | `false` | Écrit des JSONL locaux au lieu d'appeler les services |
| `OUTPUT_DIR` | `./data/processed` | Dossier des sorties et du résumé |
| `SCRAPE_DIR` | `./data/scraped` | Dossier des documents bruts et du manifeste |
| `MAX_DEPTH` | `6` | Profondeur maximale du crawl |
| `MAX_DOCUMENTS` | illimité | Nombre maximum de documents à ingérer |
| `MAX_CONCURRENCY` | `5` | Concurrence globale du crawleur |
| `STRUCTURE_BACKEND` | `auto` | `auto`, `llm` (strict) ou `fallback` (hors-ligne) |
| `OLLAMA_BASE_URL` | `http://ollama:11434` | Base HTTP d'Ollama (`/api/generate`) |
| `OLLAMA_MODEL` | `qwen2.5:7b-instruct` | Modèle de structuration |
| `INTERNAL_SERVICE_TOKEN` | — | Valeur de `X-Internal-Token` (obligatoire hors dry-run) |
| `CORE_BACKEND_URL` | `http://core-backend:8000` | Base de core-backend |
| `RAG_SERVICE_URL` | `http://rag-service:8002` | Base de rag-service |
| `LOG_LEVEL` | `INFO` | Niveau de journalisation Python |

## Sorties

Dans `OUTPUT_DIR` :

- `manifest.jsonl` (dans `SCRAPE_DIR`) : `url`, `title`, `institution`,
  `crawled_at`, `sha256`, `mime`, `bytes` — **provenance des citations** ;
- `rag_chunks.jsonl` : chunks compatibles contrat §3 ;
- `processed_documents.jsonl` : audit par document (provenance + compteurs) ;
- `structured_entities.jsonl`, `rag_index.jsonl` : en `--dry-run`, charges
  utiles exactes qui auraient été envoyées en HTTP ;
- `pipeline_summary.json` : compteurs et erreurs de l'exécution.

## Contrats respectés

- §2 `POST /api/v1/internal/structured/upsert` : types d'entités
  `formation`, `tarif`, `specialite`, `programme`, `matiere`, `equivalence`,
  `faq` ; `evidence` obligatoire ; confiance < 0.65 filtrée.
- §3 `POST /internal/index` : chunks parent/enfant + graphe
  `{nodes, relationships}`.
- Rôles : Candidat (`C`), Enseignant (`E`), Responsable (`R`), Visiteur (`V`).
  Aucun rôle supplémentaire n'est utilisé par ce service.

> Les documents peuvent décrire des formations déjà existantes **ou** nouvelles :
> ce worker produit uniquement des entités bien formées ; l'upsert (création ou
> mise à jour) est entièrement géré par `core-backend`.

## Tests (hors-ligne, aucune connexion réseau)

```bash
cd services/data-pipeline
python -m pytest tests/ -v
```

Les tests couvrent le filtrage d'URL, l'exclusion des médias, le dédup SHA-256,
le chunker hiérarchique, la validation/ancrage des entités et le dry-run du
publisher.
