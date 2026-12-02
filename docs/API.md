# API — SmartCampus AI (`/api/v1`)

Source : routes réellement enregistrées dans `services/core-backend/app/api/v1/`.
Le document `SmartCampus-AI-Conception-des-API-et-règles-daccès.docx` et le
diagramme de classes servent de référence historique. **Toutes les occurrences du
rôle `A` (Administrateur) du DOCX sont remplacées par `R` (Responsable)**,
conformément au diagramme de classes. Il n'existe aucun rôle distinct
« Administrateur ».

## 1. Rôles et portée

| Rôle | Code | Portée |
|---|---|---|
| Visiteur | `V` | Session anonyme (30 j glissants) ; ses propres conversations, QCM, préinscription |
| Candidat | `C` | Son dossier, ses recommandations, ses QCM, ses RDV |
| Enseignant | `E` | Uniquement les candidats **affectés** ; sinon `CANDIDATE_003` (403) |
| Responsable | `R` | Global IIT **et** ISB ; documents, stats, logs, affectations |

`Interne` = appel de service à service, jamais exposé par la passerelle, protégé
par `X-Internal-Token`. La passerelle Nginx refuse explicitement (HTTP 403)
`/internal/*`, `/api/internal/*` et `/api/v1/internal/*` avant le proxy générique
`/api/` ; ces routes ne sont joignables que depuis `backend_internal_net`.

> Le catalogue ci-dessous ne contient que des routes réellement enregistrées dans
> le code au moment de la vérification. Les routes du DOCX qui ne le sont pas encore
> sont listées séparément en §2.8 et ne doivent pas être considérées comme disponibles.

## 2. Catalogue des routes

### 2.1 Authentification & comptes

| Méthode | Route | Rôles | Description |
|---|---|---|---|
| POST | `/auth/visitor` | Public | Crée une session visiteur (30 j), cookie `visitor_session` |
| POST | `/auth/otp/request` | V | Envoie un code OTP (3/h) |
| POST | `/auth/otp/verify` | V | Vérifie l'OTP et ouvre la session C/E/R |
| POST | `/auth/login` | Public | Login C/E/R (5 essais/min) |
| POST | `/auth/refresh` | C, E, R | Renouvelle l'access token (15 min) |
| POST | `/auth/logout` | Public | Supprime les cookies de session (JWT stateless : aucune révocation serveur) |
| GET | `/auth/me` | V, C, E, R | Profil de l'entité connectée |

### 2.2 Candidats, profils, affectation

| Méthode | Route | Rôles |
|---|---|---|
| GET | `/candidates` | E, R (liste filtrée aux candidats affectés pour `E`) |
| GET | `/candidates/me` | C |
| GET | `/candidates/me/export` | C (export JSON des données personnelles) |
| DELETE | `/candidates/me/rgpd` | C (effacement logique ; irréversible) |
| GET | `/candidates/{id}` | C (soi), E (affecté), R |
| PATCH | `/candidates/me/profile` | C |
| POST | `/candidates/{id}/auto-assign` | R (proposition LangGraph) |
| PATCH | `/candidates/{id}/assign` | R (validation manuelle) |

**Automaton d'état** : `EXPLORATION → PROFIL_ENRICHI → PREINSCRIT → QCM_FAIT →
ENTRETIEN_PLANIFIE → ENTRETIEN_REALISE → INSCRIT | ABANDONNE`. Toute transition illégale
renvoie `409 CANDIDATE_001`.

### 2.3 Conversations (texte / audio / streaming)

| Méthode | Route | Rôles |
|---|---|---|
| POST | `/conversations` | V, C (détection fr/tn/arabizi) |
| GET | `/conversations` | V, C |
| GET | `/conversations/{id}` | V, C (propriétaire) |
| POST | `/conversations/{id}/messages` | V, C |
| POST | `/conversations/{id}/audio` | V, C (≤10 Mo, ≤2 min) |
| WS | `/ws/chat` | V, C (auth à l'ouverture ; event `error` avant fermeture) |

Les routes `/agent/chat`, `/agent/chat/stream`, `/audio/transcribe`,
`/audio/synthesize` et `/rag/search` appartiennent à l'agent interne et ne sont
pas exposées par la passerelle.

### 2.4 Documents, corpus RAG, recherche

| Méthode | Route | Rôles |
|---|---|---|
| POST | `/documents` | R (MIME + antivirus + SHA-256 + MinIO) |
| GET | `/documents` | R |
| GET | `/documents/{id}` | R (inclut l'état d'indexation) |
| DELETE | `/documents/{id}` | R (supprime aussi l'index) |
| POST | `/documents/{id}/reindex` | R |

Aucune route `/rag/search` n'est exposée par le core-backend ni par la passerelle.
La recherche est **interne** :

- `POST http://rag-service:8002/rag/query` — réponse sourcée (champ optionnel
  `ablate` : `no_reranker`, `no_self_rag` ou les deux, pour le benchmark) ;
- `POST http://rag-service:8002/rag/retrieve` — recherche seule ;
- `POST http://ai-agent-service:8001/rag/search` — proxy interne rétrocompatible.

Ces routes ne sont pas publiques. L'état du corpus et ses limites sont décrits
dans [`DATA_SOURCES.md`](DATA_SOURCES.md) et
[`EVALUATION_RESULTS.md`](EVALUATION_RESULTS.md) ; les réponses sourcées
proviennent uniquement des documents officiels indexés.

### 2.5 Catalogue, préinscriptions, recommandations, QCM, RDV, notifications

| Méthode | Route | Rôles |
|---|---|---|
| GET | `/formations` | V, C, E, R (catalogue persisté, paginé) |
| POST | `/preinscriptions` | V, C (consentement RGPD + formation réelle obligatoires) |
| GET | `/recommendations/me` | C |
| PATCH | `/recommendations/{id}` | E (affecté), R |
| POST | `/recommendations/{id}/accept` | C (proprio) → préinscription |
| POST | `/recommendations/{id}/reject` | C (proprio, motif) |
| POST | `/qcm` | V, C |
| GET | `/qcm/{id}` | V, C (proprio) — **sans bonnes réponses** |
| POST | `/qcm/{id}/answers` | V, C (proprio) |
| GET | `/qcm/{id}/result` | C (score seul), E (affecté), R (détail) |
| GET | `/appointments/slots` | C, E |
| POST | `/appointments` | C, E, R |
| GET | `/appointments/me` | C |
| GET | `/appointments/teacher` | E (ses RDV), R |
| POST | `/appointments/{id}/outcome` | E (affecté), R |
| GET | `/notifications` | C, E, R (non lues, paginées) |
| PATCH | `/notifications/{id}/read` | C, E, R |
| POST | `/notifications/send` | R |
| POST | `/emails/send` | R |

### 2.6 Statistiques & supervision

| Méthode | Route | Rôles |
|---|---|---|
| GET | `/stats/overview` | R |
| GET | `/stats/programs` | R |
| GET | `/stats/funnel` | R |
| GET | `/stats/qcm` | E, R |
| GET | `/admin/logs` | R |
| GET | `/admin/agents/status` | R |
| GET | `/admin/metrics` | R |

### 2.7 Observabilité & routes internes

| Méthode | Route | Rôles | Description |
|---|---|---|---|
| GET | `/health/live`, `/health/ready`, `/metrics` | — | exposés par chaque service ; `/metrics` est bloqué par la passerelle |
| POST | `/api/v1/internal/agent/tool` | Interne | Outils de l'agent (`X-Internal-Token`) |
| POST | `/api/v1/internal/structured/upsert` | Interne | Upsert des entités extraites des documents |
| GET | `/api/v1/internal/formations` | Interne | Faits déterministes (SQL facts) |
| GET | `/api/v1/internal/reminders/candidates` | Interne | Candidats inactifs à relancer |

Ces routes internes sont enregistrées avec le préfixe `/api/v1` dans le
core-backend, mais la passerelle les refuse : elles ne doivent jamais être
appelées depuis un navigateur.

Le contrat JSON complet de `/internal/structured/upsert` est dans
[`CONTRACTS.md`](CONTRACTS.md#2-contrat--ingestion-documentaire--base-relationnelle).

### 2.8 Routes du DOCX non encore enregistrées

Ces routes sont décrites dans le DOCX ou attendues par certains clients, mais
**ne sont pas enregistrées dans le code** à ce jour. Elles sont listées ici pour
traçabilité, pas comme des endpoints disponibles.

| Méthode | Route | État |
|---|---|---|
| POST | `/auth/sessions/anonymous` | remplacée par `POST /auth/visitor` |
| POST | `/auth/convert` | non enregistrée (fonction interne `convertir_visiteur` sans route) |
| POST / PATCH | `/users`, `/users/{id}` | non enregistrées |
| GET | `/candidates/{id}/summary`, `/candidates/{id}/assignment` | non enregistrées (`GET /candidates/{id}` existe, voir §2.2) |
| POST / GET / PATCH | `/preregistrations…` (DOCX) | non enregistrées ; `POST /preinscriptions` existe (§2.5) |
| GET / PATCH | `/appointments`, `/appointments/{id}` | non enregistrées ; `GET /appointments/teacher` existe (§2.5) |
| GET / DELETE | `/candidates/me` (autre que GET) | non enregistrées ; export/RGPD existent (§2.2) |
| GET | `/documents/{id}/status` | non enregistré ; état inclus dans `GET /documents/{id}` |
| GET / POST | `/rag/search` (public) | non enregistré ; voir §2.4 |

## 3. En-têtes standards

| En-tête | Rôle |
|---|---|
| `Authorization: Bearer <jwt>` | access token 15 min |
| `X-Session-Token` | session visiteur |
| `X-Request-Id` | traçage de bout en bout (réponse incluse) |
| `X-Internal-Token` | appels inter-services |
| `Accept-Language` | `fr`, `tn`, `arabizi` |
| `X-Total-Count`, `Link` | pagination offset (`?page&limit&sort`) |
| `Retry-After`, `X-RateLimit-Limit/Remaining/Reset` | 429 |

Cookies d'authentification : `HttpOnly` dans tous les cas. Les attributs
`Secure`, `SameSite` et `Domain` sont pilotés par `COOKIE_SECURE`,
`COOKIE_SAMESITE` et `COOKIE_DOMAIN` (voir `services/core-backend/app/core/config.py`).
Le `.env` local positionne `COOKIE_SECURE=false` car la passerelle est en HTTP sur
`localhost`. **En production, la terminaison TLS est obligatoire et
`COOKIE_SECURE=true` doit être utilisé** : avec `false`, les cookies seraient
transmis en clair. `COOKIE_SAMESITE` vaut `strict` par défaut.

## 4. Format d'erreur

```json
{
  "error": {
    "code": "CANDIDATE_001",
    "message": "Action non autorisée à cette étape",
    "details": {},
    "timestamp": "2026-11-28T10:00:00Z",
    "request_id": "req_abc123"
  }
}
```

Pour 422, `details` est un tableau `[{"field","issue","value"}]`.

| Code | HTTP | Signification |
|---|---|---|
| AUTH_001 | 401 | Token expiré |
| AUTH_002 | 401 | Token invalide |
| AUTH_003 | 403 | Rôle insuffisant |
| AUTH_004 | 401 | Refresh invalide |
| CANDIDATE_001 | 409 | Transition interdite |
| CANDIDATE_002 | 422 | Consentement RGPD manquant |
| CANDIDATE_003 | 403 | Candidat non affecté |
| RAG_001 | 503 | RAG indisponible |
| RAG_002 | 404 | Aucun document pertinent |
| LLM_001 | 503 | LLM en surcharge |
| LLM_002 | 504 | Timeout LLM (>30 s) |
| WHISPER_001 | 415 | Format audio non supporté |
| WHISPER_002 | 413 | Audio trop long / volumineux |
| DOC_001 | 415 | PDF corrompu |
| DOC_002 | 409 | Hash déjà indexé |
| ASSIGN_001 | 409 | Affectation déjà proposée |
| ASSIGN_002 | 403 | Enseignant indisponible |
| VALIDATION_FAILED | 422 | Erreurs de validation |
| RATE_LIMIT_EXCEEDED | 429 | Quota dépassé |
| 451 | 451 | Données effacées / indisponibles pour raison légale |

## 5. Rate limits

| Route | Limite | Clé |
|---|---|---|
| `/auth/login` | 5/min | IP + email |
| `/auth/otp/request` | 3/h | IP + email |
| `/conversations/{id}/messages` | 30/min | utilisateur + conversation |
| `/conversations/{id}/audio` | 10/min | utilisateur + conversation |
| Global API (Nginx) | 20 req/s (burst 40) | IP |
| WebSocket / chat | 5 req/s (burst 10) | IP |

## 6. DTO TypeScript

Les interfaces correspondantes sont dans
`services/frontend/lib/types.ts` : `Candidat`, `ProfilCandidat`, `Conversation`,
`Message`, `DocumentRAG`, `Recommandation`, `RendezVous`, `Notification`,
`ErrorEnvelope`, `PaginatedResponse`.
