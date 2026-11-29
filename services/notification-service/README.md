# SmartCampus — Service de notifications (SMTP / OTP / relances)

Microservice FastAPI **production** chargé des e-mails transactionnels et des
relances agentiques de SmartCampus AI. Port interne : **8003** (voir
`docs/CONTRACTS.md` §1). Le port public est exposé par la passerelle via
`/api/v1/emails/*` (proxy du core-backend) ; les routes `/internal/*` restent
sur le réseau `backend_internal_net`.

## 1. Périmètre et contrat

### Routes internes (protégées par `X-Internal-Token`)

| Méthode | Route | Corps | Réponse |
|---|---|---|---|
| `POST` | `/internal/email` | `{"to", "template", "context", "language", "idempotency_key?"}` | `{"status", "to", "template", "language", "idempotency_key", "message_id", "previous_status"}` |
| `POST` | `/internal/reminders/run` | — | `{"sent": 12, "escalated": 2, "candidates", "duplicates", "errors"}` |

Modèles acceptés : `otp`, `confirmation`, `relance`, `rappel_rdv` (alias
public : `rdv`), `compte_cree`, `recommandation`, `refus`.

Langues acceptées : `fr`, `tn` / `derja`, `arabizi` (alias usuels : `fr-FR`,
`tun`, `arabizi_tn`). Le français est la langue par défaut.

Exemple :

```bash
curl -X POST http://localhost:8003/internal/email \
  -H 'Content-Type: application/json' \
  -H 'X-Internal-Token: ${INTERNAL_SERVICE_TOKEN}' \
  -d '{"to":"candidat@example.tn","template":"otp","context":{"code":"123456","prenom":"Amina"},"language":"fr"}'
```

### Santé et observabilité

| Route | Comportement |
|---|---|
| `GET /health/live` | `{"status":"UP","service":"notification-service"}`, sans aucun appel externe |
| `GET /health/ready` | Vérifie réellement la configuration + une connexion **SMTP** (TCP + EHLO) et fait un **PING Redis** ; `503` si l'une échoue |
| `GET /metrics` | Compteurs Prometheus : requêtes, erreurs, latence, e-mails, doublons, relances |

Toutes les réponses (y compris les erreurs) portent les en-têtes
`X-Request-Id: req_<uuid>` et `X-Response-Time-Ms`.

Le format d'erreur est identique à celui des autres services (§7) :

```json
{"error":{"code":"NOTIF_002","message":"Serveur SMTP indisponible","details":{},"timestamp":"2026-11-28T10:00:00Z","request_id":"req_<uuid>"}}
```

Codes utilisés : `AUTH_001` (jeton absent), `AUTH_004` (jeton invalide),
`VALIDATION_FAILED` (422), `NOTIF_001` (template/langue inconnu),
`NOTIF_002` (SMTP), `NOTIF_003` (Redis), `NOTIF_500` (erreur interne).

## 2. Architecture

```text
app/
├── core/
│   ├── config.py     # pydantic-settings : SMTP, FROM, langues, Redis, jeton interne
│   ├── errors.py     # enveloppe d'erreur standard §7
│   ├── metrics.py    # registre Prometheus dédié
│   └── security.py   # request_id + vérification du jeton inter-services
├── templates/
│   ├── base.py       # moteur de rendu {{variables}} avec échappement
│   ├── fr.py         # modèles français
│   ├── derja.py      # modèles tunisien / Derja
│   └── arabizi.py    # modèles arabizi
├── service.py        # SMTP asynchrone, retry/backoff, idempotence, relances
└── main.py           # FastAPI : routes, middleware, healthchecks, metrics
```

### Sécurité des messages

* Les corps sont envoyés en **`text/plain`** (`EmailMessage.set_content(...,
  subtype="plain")`) : aucun HTML n'est injecté.
* Chaque valeur du contexte est passée par `html.escape(quote=True)`, puis
  débarrassée des caractères de contrôle (CR, LF, TAB, NUL) et tronquée
  (`MAX_CONTEXT_VALUE_LENGTH`). Les injections d'en-têtes SMTP et les balises
  `<script>` sont donc impossibles, même si le contexte vient d'un utilisateur.
* Les destinataires sont validés avec `email-validator`
  (`check_deliverability=False` : aucun DNS réseau).
* Le jeton interne est comparé en temps constant (`hmac.compare_digest`).

### Idempotence

Avant chaque envoi, une clé est réservée dans Redis avec `SET key processing
EX <TTL> NX`. Deux événements identiques (même destinataire, modèle, langue et
contexte) partagent la même clé SHA-256 ; un événement peut aussi fournir une
clé explicite `idempotency_key`. Un doublon est journalisé, compté dans
`notification_idempotency_hits_total`, et **aucun second e-mail n'est envoyé**.

Choix volontaire : si Redis est indisponible, le service répond `503
NOTIF_003` plutôt que d'envoyer sans garantie de dé-duplication (*fail-closed*).
Si l'envoi SMTP échoue après les retries, la clé est libérée afin qu'une
nouvelle tentative soit possible.

### Relances agentiques (`/internal/reminders/run`)

Le service appelle :

```text
GET {CORE_BACKEND_URL}/api/v1/internal/reminders/candidates
X-Internal-Token: ${INTERNAL_SERVICE_TOKEN}
```

avec un timeout court. Le core-backend reste propriétaire des données : le
service de notifications ne fait qu'envoyer les messages.

* `404` → liste vide (la route peut ne pas encore exister) ;
* erreur réseau / 5xx / JSON inattendu → journalisation + 0 relance, sans
  faire échouer la job ;
* une clé `relance:{id}:{template}:{date}` empêche deux relances le même jour ;
* un candidat ayant `attempts >= REMINDER_MAX_ATTEMPTS` (ou `escalate: true`)
  est escaladé vers `REMINDER_ESCALATION_EMAIL`, c'est-à-dire un **Responsable
  (R)**. Il n'existe pas de rôle « Admin » dans SmartCampus.

## 3. Configuration (variables d'environnement)

Aucune valeur sensible n'est écrite dans l'image Docker : tout est injecté à
l'exécution. Le `.env` racine du dépôt n'est pas modifié par ce service.

| Variable | Défaut | Rôle |
|---|---|---|
| `SMTP_HOST` | `smtp.gmail.com` | Hôte SMTP |
| `SMTP_PORT` | `587` | Port SMTP |
| `SMTP_USER` / `SMTP_PASSWORD` | vides | Authentification SMTP (`SecretStr`) |
| `SMTP_TLS` | `true` | STARTTLS (mutuellement exclusif avec `SMTP_SSL`) |
| `SMTP_SSL` | `false` | TLS implicite (port 465) |
| `SMTP_TIMEOUT_SECONDS` | `10` | Timeout de connexion / envoi |
| `SMTP_MAX_RETRIES` | `3` | Nouvelles tentatives après le premier essai |
| `SMTP_RETRY_BASE_SECONDS` / `SMTP_RETRY_MAX_SECONDS` | `0.5` / `4` | Backoff exponentiel plafonné |
| `SMTP_PROBE_ON_READY` | `true` | Sonde SMTP réelle dans `/health/ready` |
| `FROM` (alias `SMTP_FROM_EMAIL`) | `no-reply@smartcampus.tn` | Expéditeur |
| `FROM_NAME` (alias `SMTP_FROM_NAME`) | `SmartCampus Admissions` | Nom affiché |
| `REDIS_URL` | `redis://…:6379/0` | Stockage d'idempotence |
| `IDEMPOTENCY_TTL_SECONDS` | `86400` | Durée de rétention des clés |
| `INTERNAL_SERVICE_TOKEN` | vide | Jeton des routes `/internal/*` |
| `CORE_BACKEND_URL` | `http://core-backend:8000` | Source des candidats à relancer |
| `REMINDERS_CANDIDATES_PATH` | `/api/v1/internal/reminders/candidates` | Route interne du core-backend |
| `REMINDER_MAX_ATTEMPTS` | `3` | Seuil d'escalade |
| `REMINDER_ESCALATION_EMAIL` | `responsable@smartcampus.tn` | Destinataire de l'escalade (rôle R) |
| `DEFAULT_LANGUAGE` / `SUPPORTED_LANGUAGES` | `fr` / `fr,tn,arabizi` | Langues |
| `LOG_LEVEL` / `APP_ENV` | `INFO` / `production` | Journalisation |

> En production, `INTERNAL_SERVICE_TOKEN`, `SMTP_USER` et `SMTP_PASSWORD`
> doivent être renseignés. La préparation du service dans
> `docker-compose.yml` est hors du périmètre de ce dossier (ce service n'a
> modifié aucun fichier racine).

## 4. Développement et tests

```bash
cd services/notification-service
python -m venv .venv && .venv/Scripts/activate   # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8003

# Tests 100 % hors-ligne (SMTP et Redis simulés)
python -m pytest -q
```

Construction de l'image :

```bash
docker build -t smartcampus/notification-service:1.0.0 .
docker run --rm -p 8003:8003 --env-file ../../.env \
  smartcampus/notification-service:1.0.0
```

L'image utilise un utilisateur non root (`appuser`, uid 1001), un venv copié
depuis le stage de build et un `HEALTHCHECK` sur `/health/live`.

## 5. Hypothèses documentées

1. `SMTP_TLS=true` signifie STARTTLS sur 587 ; `SMTP_SSL=true` signifie TLS
   implicite sur 465. Les deux ne peuvent pas être activés ensemble.
2. La route `GET /api/v1/internal/reminders/candidates` peut ne pas encore
   exister dans le core-backend : un `404` est une liste vide, pas une panne.
3. Les champs candidats tolérés sont `id`, `email`, `prenom`, `formation`,
   `language`/`langue`, `template`, `attempts`/`relance_count`, `context` et
   les champs de RDV. Les clés inconnues sont ignorées sans casser la job.
4. L'escalade cible un Responsable (rôle `R`) : il n'existe aucun rôle
   `A` / « Administrateur » dans le modèle SmartCampus.
5. Les modèles sont en texte brut ; les valeurs sont échappées même si le
   rendu n'est pas du HTML (défense en profondeur).
6. `/health/ready` ouvre une connexion SMTP sans `AUTH` afin de ne pas
   consommer de quota d'authentification à chaque sonde ; la configuration
   `SMTP_USER`/`SMTP_PASSWORD` est néanmoins vérifiée avant l'envoi.
