# Spécification & Documentation des API — SmartCampus AI

Ce document catalogue les routes de l'API REST de **SmartCampus AI** telles qu'elles sont réellement enregistrées dans le code. Le document technique `SmartCampus-AI-Conception-des-API-et-règles-daccès.docx` sert de référence historique : lorsqu'il décrit une route absente du code, cette documentation ne la présente pas comme disponible.

---

## 1. Rôles & Matrice de Sécurité Casbin (RBAC)

Le système implémente 4 rôles utilisateurs vérifiés à chaque requête par le middleware backend via **Casbin** :

| Rôle | Code | Description | Type d'Authentification |
| :--- | :--- | :--- | :--- |
| **Visiteur** | `V` | Candidat non identifié, session de chat anonyme. | Jeton de session sliding (30 jours) |
| **Candidat** | `C` | Candidat vérifié avec compte actif. Accède à son dossier et ses résultats. | JWT access (15 min) + Refresh token (7 jours) |
| **Enseignant** | `E` | Responsable d'entretien ou académique. Accède uniquement aux dossiers affectés. | JWT access (15 min) + Refresh token (7 jours) |
| **Responsable** | `R` | Responsable unifié gérant simultanément l'IIT et l'ISB. Accès complet. | JWT access (15 min) + Refresh token (7 jours) |

> **Règle d'Affectation Enseignant (Table 33) :** Un enseignant ne peut consulter, modifier ou saisir le résultat d'un entretien que pour les candidats qui lui sont explicitement affectés. Tout accès non autorisé renvoie l'erreur **`CANDIDATE_003`** (403 Forbidden).

---

## 2. Format Standard des Réponses d'Erreur (Section 5.1)

Toutes les erreurs de l'API renvoient une structure JSON standardisée :

```json
{
  "error": {
    "code": "CANDIDATE_003",
    "message": "Cet enseignant n'est pas autorisé à accéder au dossier de ce candidat non affecté.",
    "details": [],
    "timestamp": "2026-11-22T10:00:00Z",
    "request_id": "req_1763802000000"
  }
}
```

### Table des Codes d'Erreur Principaux :
*   `AUTH_001` (401) : Authentification requise.
*   `AUTH_002` (401) : Jeton de sécurité expiré.
*   `AUTH_003` (401) : Identifiants invalides (email ou mot de passe).
*   `AUTH_004` (403) : Accès refusé par Casbin RBAC.
*   `CANDIDATE_001` (404) : Candidat introuvable.
*   `CANDIDATE_002` (409) : Un dossier existe déjà avec cet email.
*   `CANDIDATE_003` (403) : Candidat non affecté à cet enseignant.
*   `TRANSITION_001` (409) : Transition de statut du dossier interdite.
*   `DOC_001` (422) : Fichier rejeté par le scan de sécurité / antivirus.
*   `DOC_002` (409) : Document déjà indexé (hash SHA-256 identique).
*   `ASSIGN_001` (409) : Affectation déjà proposée ou en cours.
*   `ASSIGN_002` (403) : Enseignant indisponible pour ce créneau.
*   `RATE_LIMIT_EXCEEDED` (429) : Limitation de débit dépassée.

---

## 3. Catalogue des Endpoints API

Toutes les routes publiques sont préfixées par `/api/v1/` et proxifiées par Nginx.
La passerelle refuse explicitement `/internal/*`, `/api/internal/*` et
`/api/v1/internal/*` (HTTP 403) : ces routes restent également protégées par
l'en-tête `X-Internal-Token` et par le réseau interne. Le catalogue ci-dessous ne
contient que des routes réellement enregistrées dans le code.

### 3.1 Authentification & Sessions
*   `POST /api/v1/auth/visitor` — Génère une session anonyme (30 jours) stockée en cookie `httpOnly` (`V`).
*   `POST /api/v1/auth/login` — Connexion avec email et mot de passe, retournant access token et refresh token (`C, E, R`).
*   `POST /api/v1/auth/refresh` — Renouvellement du jeton d'accès de 15 minutes (`C, E, R`).
*   `POST /api/v1/auth/logout` — Suppression des cookies de session côté client (aucun rôle requis).
*   `POST /api/v1/auth/otp/request` — Envoi de code OTP pour validation email visiteur (`V, C`).
*   `POST /api/v1/auth/otp/verify` — Vérification du code OTP (`V, C`).
*   `GET /api/v1/auth/me` — Profil de l'utilisateur connecté (`V, C, E, R`).

> Ces sept routes sont celles enregistrées dans `services/core-backend/app/api/v1/auth.py`.
> `POST /auth/logout` supprime `access_token`, `refresh_token` et `visitor_session`
> côté client ; les JWT restant stateless, il n'y a pas de révocation serveur dans
> cette version. `POST /auth/convert`, présent dans le DOCX, n'est pas enregistré
> dans ce router. Une fonction interne `convertir_visiteur` existe dans
> `app/services/auth_service.py`, mais elle n'est appelée par aucune route ; cette
> documentation ne revendique donc aucune route publique de conversion.
>
> Les cookies sont `HttpOnly` et leurs attributs `Secure` / `SameSite` / `Domain`
> sont pilotés par `COOKIE_SECURE`, `COOKIE_SAMESITE` et `COOKIE_DOMAIN`. Voir
> [`docs/API.md`](docs/API.md#3-en-têtes-standards) pour la distinction local / production.

### 3.2 Candidats, Profils & Affectation
*   `GET /api/v1/candidates` — Liste des candidats (filtré aux seuls candidats affectés pour `E`, liste complète pour `R`).
*   `GET /api/v1/candidates/me` — Dossier du candidat connecté (`C`).
*   `GET /api/v1/candidates/me/export` — Export JSON des données personnelles déchiffrées (`C`).
*   `DELETE /api/v1/candidates/me/rgpd` — Effacement logique irréversible (`C`).
*   `GET /api/v1/candidates/{id}` — Détail d'un dossier (`C` propriétaire, `E` affecté, `R`).
*   `PATCH /api/v1/candidates/me/profile` — Mise à jour des intérêts, notes et projet d'études (`C`).
*   `POST /api/v1/candidates/{id}/auto-assign` — Proposition d'affectation automatique optimisée par LangGraph (`R`).
*   `PATCH /api/v1/candidates/{id}/assign` — Validation manuelle de l'affectation enseignant par le Responsable (`R`).

### 3.3 Conversations & Audio (Multimodal)
*   `POST /api/v1/conversations` — Démarre une nouvelle conversation (`V, C`).
*   `GET /api/v1/conversations` — Liste les conversations propres à l'utilisateur (`V, C`).
*   `GET /api/v1/conversations/{id}` — Détail d'une conversation (propriétaire ; `V, C`).
*   `POST /api/v1/conversations/{id}/messages` — Envoie un message texte et reçoit la réponse du LLM (`V, C`).
*   `POST /api/v1/conversations/{id}/audio` — Téléverse un vocal ($\le$ 10 Mo, $\le$ 2 min), transcrit via Whisper STT (`V, C`).
*   `WS /ws/chat` — Streaming WebSocket token-par-token de la réponse du modèle (`V, C`).

### 3.4 Documents & Corpus RAG
*   `POST /api/v1/documents` — Téléversement de document d'orientation avec analyse antivirus et déduplication SHA-256 (`R`).
*   `GET /api/v1/documents` — Liste des documents du corpus (`R`).
*   `GET /api/v1/documents/{id}` — Détails et statut d'indexation (`R`).
*   `DELETE /api/v1/documents/{id}` — Suppression du document et de son index vectoriel (`R`).
*   `POST /api/v1/documents/{id}/reindex` — Relance l'indexation asynchrone (`R`).
*   Aucune route `GET/POST /api/v1/rag/search` n'est exposée par le core ni par la
    passerelle. La recherche est **interne** : `POST http://rag-service:8002/rag/query`
    (réponse sourcée) et `POST http://rag-service:8002/rag/retrieve` (recherche seule) ;
    `POST http://ai-agent-service:8001/rag/search` est un simple proxy rétrocompatible
    vers ce service. Ces routes ne sont pas publiques.

### 3.5 Catalogue, préinscriptions et recommandations
*   `GET /api/v1/formations` — Catalogue persisté paginé (`V, C, E, R`).
*   `POST /api/v1/preinscriptions` — Préinscription réelle avec consentement RGPD explicite et formation existante (`V, C`).
*   `GET /api/v1/recommendations/me` — Recommandations de parcours pour le candidat connecté (`C`).
*   `PATCH /api/v1/recommendations/{id}` — Validation ou ajustement par l'enseignant ou le Responsable (`E affecté, R`).
*   `POST /api/v1/recommendations/{id}/accept` — Acceptation par le candidat (déclenche la préinscription) (`C`).
*   `POST /api/v1/recommendations/{id}/reject` — Rejet avec motif (déclenche une nouvelle orientation) (`C`).

### 3.6 QCM Adaptatif
*   `POST /api/v1/qcm` — Génération d'un QCM adapté à la filière ciblée (`V, C`).
*   `GET /api/v1/qcm/{id}` — Récupération des questions sans les bonnes réponses (`V, C`).
*   `POST /api/v1/qcm/{id}/answers` — Soumission des réponses et calcul du score (`V, C`).
*   `GET /api/v1/qcm/{id}/result` — Score seul pour `C`, synthèse complète et points d'entretien pour `E affecté, R`.

### 3.7 Rendez-vous & Entretiens
*   `GET /api/v1/appointments/slots` — Créneaux disponibles pour entretiens (`C, E`).
*   `POST /api/v1/appointments` — Réservation de rendez-vous (`C, E, R`).
*   `GET /api/v1/appointments/me` — Mon entretien planifié (`C`).
*   `GET /api/v1/appointments/teacher` — Rendez-vous réellement persistés de l'enseignant (`E`, `R`).
*   `POST /api/v1/appointments/{id}/outcome` — Saisie de la décision d'admission par l'enseignant affecté (`E affecté, R`).

### 3.8 Statistiques & Supervision
*   `GET /api/v1/stats/overview` — Nombre de conversations, préinscriptions, entretiens et inscrits (`R`).
*   `GET /api/v1/stats/programs` — Formations les plus demandées et comparaison IIT/ISB (`R`).
*   `GET /api/v1/stats/funnel` — Taux de conversion de l'entonnoir Visiteur $\to$ Inscrit (`R`).
*   `GET /api/v1/admin/logs` — Journaux techniques et d'audit (`R`).
*   `GET /api/v1/admin/agents/status` — Supervision de l'état d'Ollama, Qdrant et Whisper (`R`).
*   `GET /api/v1/admin/metrics` — Métriques CPU, RAM et temps de réponse (`R`).
