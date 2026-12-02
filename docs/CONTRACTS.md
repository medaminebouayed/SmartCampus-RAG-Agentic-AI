# SmartCampus AI — Contrats inter-services (source de vérité)

Ce document est la **source de vérité** pour les formats échangés entre microservices.
Tout service qui modifie un contrat doit modifier ce fichier en premier.

## 0. Rôles (3 acteurs + visiteur, conforme au diagramme de classes)

| Acteur | Code | Table | Droits |
|---|---|---|---|
| Visiteur | `V` | `visiteurs` | chat anonyme, OTP, préinscription, QCM, RDV (ses propres données) |
| Candidat | `C` | `candidats` (hérite `utilisateurs`) | son dossier, ses recommandations, ses QCM, ses RDV |
| Enseignant | `E` | `enseignants` (hérite `utilisateurs`) | candidats **affectés** seulement (`CANDIDATE_003` sinon) |
| Responsable | `R` | `responsables` (hérite `utilisateurs`) | périmètre global IIT **et** ISB (ex-admin unifié, Direction incluse) |

> Il n'existe **aucun** rôle `A` / « Administrateur » distinct. Le `Responsable` remplace l'administrateur unifié du DOCX.

## 1. Ports et routes de la passerelle

| Service | Port interne | Préfixe public via Nginx | Remarque |
|---|---|---|---|
| `core-backend` | 8000 | `/api/v1/*` (métier) | propriétaire PostgreSQL + Redis |
| `ai-agent-service` | 8001 | `/ws/chat` uniquement | `/agent/chat`, `/agent/chat/stream`, `/audio/*` et `/rag/search` restent internes à `backend_internal_net` |
| `rag-service` | 8002 | **aucun** | `/internal/index`, `/rag/query`, `/rag/retrieve` : appel inter-services uniquement (Qdrant, Neo4j) |
| `notification-service` | 8003 | aucun (appelé par le core via `/api/v1/emails/*`) | SMTP, OTP, relances ; ses `/internal/*` ne sont pas publics |
| `frontend` (Next.js) | 3000 | `/` | SSR + SPA |
| `ingestion-worker` | — | — | job one-shot (crawl → structuration → indexation) |

Les routes `/internal/*` ne sont **jamais exposées par la passerelle** : Nginx
renvoie HTTP 403 pour `/internal/*`, `/api/internal/*` et `/api/v1/internal/*`.
Elles ne sont joignables que depuis `backend_internal_net` et sont protégées par
l'en-tête `X-Internal-Token: ${INTERNAL_SERVICE_TOKEN}`.

## 2. Contrat : ingestion documentaire → base relationnelle

`POST http://core-backend:8000/api/v1/internal/structured/upsert`

```json
{
  "document_id": "sha256_12chars",
  "source_url": "https://www.iit.tn/formation/...",
  "etablissement": "IIT",
  "title": "Licence en informatique — Génie Logiciel",
  "extracted_at": "2026-11-28T10:00:00Z",
  "entities": [
    {
      "entity_type": "formation",
      "match": {"nom": "Licence en informatique", "universite": "IIT"},
      "data": {"description": "...", "objectif": "...", "duree": "3 ans"},
      "confidence": 0.91,
      "evidence": "extrait exact du document (≤ 500 chars)"
    },
    {
      "entity_type": "tarif",
      "match": {"formation_nom": "Licence en informatique", "type_tarif": "fraisNational"},
      "data": {"montant": "<valeur extraite du document>", "devise": "DT", "periode": "an"},
      "confidence": 0.88,
      "evidence": "..."
    },
    {
      "entity_type": "programme",
      "match": {"formation_nom": "Licence en informatique", "annee": 1, "semestre": 1},
      "data": {"matieres": [{"nom": "Algorithmique", "coefficient": 4, "volumeHoraire": 48}]},
      "confidence": 0.82,
      "evidence": "..."
    }
  ]
}
```

Réponse `200` :

```json
{
  "document_id": "sha256_12chars",
  "created": {"formation": 1, "tarif": 1, "matiere": 6},
  "updated": {"formation": 0},
  "skipped_low_confidence": 2,
  "audit_id": 991,
  "errors": []
}
```

Règles :
1. `entity_type ∈ {formation, tarif, specialite, programme, matiere, equivalence, faq}`.
2. `match` identifie la ligne existante ; si aucune ligne ne correspond, **créer** la ligne (`created`).
3. Seules les valeurs **présentes dans `evidence`** sont écrites ; aucune valeur inventée.
4. `confidence < 0.65` → `skipped_low_confidence`, aucune écriture.
5. Chaque écriture crée une `VersionDocument` + un `TraitementDocument` (traçabilité).
6. Update = `UPDATE ... WHERE id = ...` avec `updated_at`; insert = `INSERT` atomique.
7. Conflit de hash de document identique → `409 DOC_002`.

## 3. Contrat : chunks → RAG / Qdrant / Neo4j

`POST http://rag-service:8002/internal/index`

```json
{
  "document_id": "sha256_12chars",
  "source_url": "https://www.iit.tn/...",
  "etablissement": "IIT",
  "title": "...",
  "chunks": [
    {
      "chunk_id": "sha256_12chars:c0007",
      "parent_id": "sha256_12chars:p0002",
      "content": "texte du chunk enfant (≈250 chars)",
      "parent_content": "texte du parent (≈1000 chars)",
      "metadata": {"page": 3, "section": "Admission", "language": "fr"}
    }
  ],
  "graph": {
    "nodes": [{"id": "formation:iit:licence-info", "label": "Formation", "properties": {"nom": "..."}}],
    "relationships": [{"from": "formation:iit:licence-info", "type": "ACCEDE_A", "to": "formation:iit:prepa"}]
  }
}
```

Réponse : `{"indexed_chunks": 42, "graph_nodes": 12, "graph_relations": 9, "qdrant_points": 42}`.

Le RAG doit pouvoir **supprimer** un document :
`DELETE http://rag-service:8002/internal/index/{document_id}` → `{"deleted_chunks": 42}`.

## 4. Contrat : requête RAG (utilisée par l'agent)

`POST http://rag-service:8002/rag/query`

```json
{
  "query": "Quelle est la différence entre la prépa IIT et la licence ISB ?",
  "language": "fr",
  "top_k": 6,
  "explain": false,
  "conversation_id": 42,
  "ablate": null
}
```

Réponse :

```json
{
  "answer": "Réponse sourcée en français / tunisien / arabizi",
  "sources": [{"document_id": "sha...", "title": "...", "url": "...", "page": 3, "score": 0.87}],
  "route": "COMPLEX_MULTI_HOP",
  "grounded": true,
  "reflection": {"verified_claims": 4, "dropped_claims": 0, "critique": "..."},
  "branches": {
    "vector": {"docs": 4, "score": 0.81},
    "bm25": {"docs": 3, "score": 0.72},
    "graph": {"docs": 2, "score": 0.68},
    "sql": {"rows": 0},
    "fused_top": ["sha...:c0007"]
  },
  "latency_ms": 1240
}
```

`explain=true` force `branches` détaillé avec les extraits de chaque architecture
(utile pour la démo « assemblage de RAG » et l'évaluation). `ablate` est un champ
optionnel de benchmark (`no_reranker`, `no_self_rag`, ou les deux séparés par une
virgule) : il ne s'applique qu'à la requête courante et est tracé dans `branches`.

## 5. Contrat : agent → core-backend (outils)

`GET http://core-backend:8000/api/v1/internal/formations`
→ `{"items":[{"id":1,"nom":"...","universite":"IIT","description":"...","tarifs":[...],"programmes":[...]}]}`
(source déterministe pour le Text-to-SQL du RAG ; jamais de chiffres inventés).

`POST http://core-backend:8000/api/v1/internal/agent/tool`

```json
{"tool": "validate_actor|update_profile|create_preregistration|generate_qcm|recommend|assign_teacher|schedule_appointment|escalate|get_candidate|get_formations", "arguments": {...}, "actor": {"role": "V|C|E|R", "user_id": 12, "session_token": "..."}}
```

Réponse : `{"ok": true, "result": {...}, "error": null}` (erreurs métier en HTTP 200
avec `ok:false`). L'agent **n'écrit jamais** directement dans PostgreSQL : il passe
par le core-backend. `actor.role` est **ignoré** : le rôle est toujours redérivé
depuis le jeton vérifié et la base. Les effets de bord exigent des confirmations
explicites : `create_preregistration` demande `consentement:true` +
`consent_version`, `schedule_appointment` demande `confirmed:true` (HITL).

Outil obligatoire `validate_actor` : le core-backend vérifie le `session_token`
(session visiteur) ou le JWT fourni dans `actor.session_token` et renvoie
`{"ok": true, "result": {"role": "V|C|E|R", "user_id": ...}}`, sinon
`{"ok": false, "error": {"code": "AUTH_002"}}`. Cet outil est utilisé par le
WebSocket `/ws/chat` de l'agent pour l'authentification à l'ouverture : les clients
navigateurs envoient `?token=<JWT ou session>`, jamais `X-Internal-Token`.

## 6. Contrat : notifications

`POST http://notification-service:8003/internal/email`

```json
{"to": "candidat@example.tn", "template": "otp|confirmation|relance|rdv|compte_cree", "context": {"code": "<code aléatoire à 6 chiffres>"}, "language": "fr"}
```

`POST http://notification-service:8003/internal/reminders/run` → `{"sent": 12, "escalated": 2}`.

## 7. Format d'erreur standard (identique pour tous les services)

```json
{"error": {"code": "RAG_001", "message": "...", "details": {}, "timestamp": "2026-11-28T10:00:00Z", "request_id": "req_<uuid>"}}
```

## 8. Health checks (obligatoires pour tous les services)

- `GET /health/live` → `{"status":"UP","service":"<name>"}` (jamais de dépendance externe).
- `GET /health/ready` → vérifie **réellement** les dépendances ; `503` si indisponible.
- `GET /metrics` → compteurs Prometheus (au minimum requêtes, erreurs, latence).
