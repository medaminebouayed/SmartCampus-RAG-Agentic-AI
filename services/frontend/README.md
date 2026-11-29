# Frontend SmartCampus AI (Next.js 15 / React 19 / TypeScript)

Interface web de l'orientation universitaire **IIT & ISB** (Groupe NAU). Elle remplace
l'ancienne démo JavaScript vanilla par une application Next.js App Router.

> Les fichiers JSON (`package.json`) ne acceptent pas de commentaires : les notes
> de configuration sont donc documentées ici. Tous les autres fichiers du service
> (TS, TSX, CSS, Dockerfile, ce README) sont commentés en français.

## Pile et versions épinglées

| Dépendance | Version |
|---|---|
| Next.js | `15.5.29` (App Router, `output: 'standalone'`) |
| React / React DOM | `19.1.1` |
| TypeScript | `5.8.3` |
| @types/node / react / react-dom | `22.15.30` / `19.1.8` / `19.1.6` |

Node.js ≥ 20.9 (image Docker `node:22-alpine`).

## Routes

| Route | Acteur | Contenu |
|---|---|---|
| `/` | V (et tous) | Accueil, Assistant conversationnel (texte + audio + SSE), cartes de formation, CTA préinscription |
| `/connexion` | C / E / R | Connexion + vérification OTP en deux étapes |
| `/candidat` | C | Profil, recommandations (accepter/refuser), QCM, entretien, notifications, RGPD |
| `/enseignant` | E | Candidats **affectés seulement**, synthèse QCM, issue d'entretien, créneaux, test `CANDIDATE_003` |
| `/responsable` | R | Stats + entonnoir IIT/ISB, corpus RAG (upload/statut/réindexer/supprimer), formations & tarifs, agents, journaux paginés |

Le visiteur est anonyme ; **le Responsable remplace l'Administrateur** : aucun libellé
« Administrateur » n'est utilisé dans l'interface.

## Règles transverses

- **Auth** : cookies httpOnly (`credentials: 'include'`) ; aucun jeton en `localStorage`.
- **Visiteur** : `POST /auth/visitor` puis en-tête `X-Session-Token` (indicateur conservé
  en `sessionStorage`, le cookie reste opaque au navigateur).
- **Traçabilité** : `X-Request-Id` généré par requête (`req_<uuid>`) ; affiché dans les erreurs.
- **DTO** : interfaces TypeScript exhaustives dans `lib/types.ts` — tables 17 (candidat),
  18 (conversation/message), 19 (document), 20 (recommandation), 21 (rendez-vous),
  16 (notifications) et enveloppe d'erreur table 26.
- **Erreurs** : `ErreurService` normalise `{ error: { code, message, details, timestamp,
  request_id } }` et fournit des états loading / error / empty cohérents.
- **Pagination** : lecture de `X-Total-Count` et `Link` (tables 24–25), contrôles dans
  les journaux du Responsable.
- **Protection des routes** : `CoquilleTableau` vérifie `GET /auth/me` et redirige vers
  `/connexion` si le rôle ne correspond pas ; le RBAC Casbin du backend reste la
  sécurité faisant foi (notamment `CANDIDATE_003` pour l'enseignant).

## Streaming et audio

`lib/api.ts::streamerMessage` envoie `POST /conversations/{id}/messages` avec
`Accept: text/event-stream`, lit `response.body.getReader()`, assemble les trames SSE
(`token`, `sources`, `language`, `done`, `error`) et retombe en JSON classique (table 23)
si la passerelle ne diffuse pas le flux. Le bouton micro utilise `MediaRecorder` puis
`POST /conversations/{id}/audio` (limite client 10 Mo / 2 min).

## Design system

`styles/globals.css` reprend **exactement** les tokens du site 2i2s :

```
--encre:#001E4B  --nuit:#041531  --encre-clair:#123A78
--or:#E4A20D  --or-clair:#F3C351  --papier:#FBFBFA
--brume:#EEF1F7  --trait:#DCE3EF  --texte:#101E38  --doux:#5B6883
```

Polices : Archivo (display), IBM Plex Sans (corps), IBM Plex Mono (labels), chargées
par `@import` CSS **au runtime** avec replis système. Composants : `bandeau`, `entete`
collant, `nav`, `btn btn--or`, `etiquette`, `grille-2`/`grille-3`, `section--brume`,
`section--encre`, `moniteur`, `chiffres`, `appel`, `pied`, burger mobile et widget
d'assistant flottant inspiré de « Caducée ». **Aucune photo ni vidéo n'est utilisée** :
les visuels sont des SVG/CSS originaux (ligne de vie, nœuds de formation, schéma RAG).

## Build et exécution

```bash
cd services/frontend
npm ci                 # reproductible grâce à package-lock.json
npm run dev            # http://localhost:3000
npm run typecheck      # vérification stricte des types
npm run build
npm start              # serveur standalone sur le port 3000
```

Docker (depuis la racine du dépôt) :

```bash
docker compose up -d --build frontend
```

L'image multi-étapes compile puis exécute `.next/standalone/server.js` avec
`USER nextjs`, sur le port **3000**. L'API est appelée via le préfixe relatif
`/api/v1` (passerelle Nginx) ; `NEXT_PUBLIC_API_BASE_URL` n'est à modifier qu'avant
le build si nécessaire.

## Hypothèses documentées

1. Le backend n'expose que `V/C/E/R` ; `normaliserRole()` valide ce domaine et
   refuse toute autre valeur côté frontend.
2. Les routes complémentaires utilisées par les tableaux de bord
   (`/appointments/teacher`, `/notifications`, `/preinscriptions`,
   `/candidates/me/export`, `/candidates/me/rgpd`, `/formations`) suivent les
   conventions de `API_DOCUMENTATION.md`. Si une installation les nomme
   différemment, seul `lib/api.ts` est à ajuster.
3. Les jetons d'accès/refresh étant httpOnly, le frontend ne peut pas lire
   `access_token` : l'authentification est toujours validée par `/auth/me`.
4. Les données de catalogue affichées sans appel API (parcours IIT et durées)
   proviennent de l'exemple de réponse agent de la table 23 du DOCX.
5. Les éventuelles réponses SSE non documentées sont tolérées : les champs
   manquants sont ignorés et une réponse JSON est assemblée à partir des jetons.
6. La version `15.5.29` de Next.js est retenue dans la branche 15.5 pour éviter
   l'alerte de sécurité signalée sur `15.5.4` ; `package-lock.json` figée les
   dépendances transitives et `npm ci` est utilisé dans le Dockerfile.
