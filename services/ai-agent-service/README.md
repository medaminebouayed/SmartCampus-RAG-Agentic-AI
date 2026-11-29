# SmartCampus - AI Agent Service

Service `ai-agent-service` (FastAPI + LangGraph) pour l'orchestration conversationnelle SmartCampus.

## Rôle

- Orchestrer le dialogue candidat/visiteur/enseignant/responsable.
- Détecter langue (`fr`, `tn`, `arabizi`) et extraire le profil.
- Router l'intention vers les nœuds métier.
- Interroger `rag-service` pour les faits officiels (RAG).
- Déléguer les actions officielles à `core-backend` via l'endpoint interne outillé.
- Exposer chat HTTP, SSE, WebSocket, STT/TTS, health et metrics.

## Contrats respectés

- `docs/CONTRACTS.md` section 4 : `POST /rag/query` vers `rag-service`.
- `docs/CONTRACTS.md` section 5 : `POST /api/v1/internal/agent/tool` vers `core-backend` avec `X-Internal-Token`.
- `docs/CONTRACTS.md` section 7 : format d'erreur standard.
- `docs/CONTRACTS.md` section 8 : `/health/live`, `/health/ready`, `/metrics`.

## Endpoints

- `POST /agent/chat` - chat LangGraph synchrone.
- `POST /agent/chat/stream` - SSE token-par-token.
- `WS /ws/chat` - WebSocket (auth à l'ouverture via token si configuré).
- `POST /audio/transcribe` - STT faster-whisper (<=10 Mo, <=2 min, MIME contrôlé).
- `POST /audio/synthesize` - TTS configurable ; tout échec Piper retourne une erreur explicite (jamais un `200 audio/mpeg` vide).
- `POST /rag/search` - proxy rétrocompatible vers `rag-service`.
- `GET /health/live`, `GET /health/ready`, `GET /metrics`.

## LangGraph

Graphe implémenté dans `app/graph/workflow.py` avec nœuds :

`detect_language -> profile_extractor -> intent_router -> [rag_retrieve | direct_dialogue | orientation | preregistration | qcm | assignment | appointment | escalate_human] -> response_generator -> self_check -> END`

Caractéristiques :
- Routage conditionnel par intention.
- Cycles contrôlés via `self_check`.
- Human-in-the-loop (interrupt/resume) pour actions officielles :
  - confirmation préinscription
  - validation recommandations
  - issue/confirmation rendez-vous

## Variables d'environnement clés

Voir `app/core/config.py`. Principales :

- `CORE_BACKEND_URL` (default `http://core-backend:8000`)
- `RAG_SERVICE_URL` (default `http://rag-service:8002`)
- `INTERNAL_SERVICE_TOKEN`
- `WHISPER_MODEL_SIZE`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE`
  (`cuda` / `float16` en production ; Compose expose le GPU à ce service)
- `TTS_PROVIDER` (`gtts` ou `none`)
- `MAX_AUDIO_BYTES` (default 10 Mo)
- `MAX_AUDIO_SECONDS` (default 120)

## Tests (offline)

```bash
cd services/ai-agent-service
pytest -q
```

Les tests mockent les appels HTTP et ne nécessitent ni `rag-service`, ni `core-backend`, ni Ollama.

## Notes de sécurité / grounding

- Aucune donnée officielle hardcodée (pas de faux tarifs/programmes).
- Les faits proviennent du `rag-service`.
- Les actions officielles passent par `core-backend`.
- Si contexte RAG insuffisant, l'agent l'indique explicitement.
