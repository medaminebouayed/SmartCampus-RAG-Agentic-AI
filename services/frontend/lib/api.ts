/**
 * Client HTTP typé du frontend SmartCampus.
 *
 * Conformité :
 *  - tous les appels utilisent `credentials: 'include'` (cookies httpOnly posés
 *    par core-backend : refresh token / session visiteur) ;
 *  - les visiteurs anonymes ajoutent l'en-tête `X-Session-Token` ;
 *  - chaque requête porte un `X-Request-Id` unique (traçabilité Table 26) ;
 *  - les erreurs sont normalisées dans `ErreurService` à partir de l'enveloppe
 *    `{ error: { code, message, details, timestamp, request_id } }` ;
 *  - la pagination lit `X-Total-Count` et `Link` (tables 24 et 25) ;
 *  - le streaming de l'agent consomme `response.body.getReader()` (SSE).
 *
 * Ce module est volontairement isomorphic : il fonctionne dans un composant
 * client React et ne touche à `window` que dans des gardes explicites.
 */

import type {
  CorpsConnexion,
  CorpsConversation,
  CorpsDemandeOTP,
  CorpsIssueEntretien,
  CorpsMessage,
  CorpsPreinscription,
  CorpsRejetRecommandation,
  CorpsRendezVous,
  CorpsVerificationOTP,
  Candidat,
  Creneau,
  Conversation,
  DocumentRAG,
  EnveloppeErreur,
  EvenementStream,
  Formation,
  Journal,
  Message,
  MiseAJourProfil,
  Notification,
  ParametresListe,
  Preinscription,
  QCM,
  Recommandation,
  ReponsesQCM,
  ReponseConnexion,
  ReponseMessage,
  ReponseOTP,
  ResultatPagine,
  ResultatQCM,
  Role,
  SessionVisiteur,
  StatistiquesOverview,
  StatistiqueProgramme,
  EtapeFunnel,
  EtatAgent,
  UtilisateurAuthentifie,
  ErreurAPI,
  MetadonneesPagination,
} from '@/lib/types';

/** Préfixe public de la passerelle (CONTRACTS.md §1). */
const BASE_API = (process.env.NEXT_PUBLIC_API_BASE_URL ?? '/api/v1').replace(/\/$/, '');

/** Clé de session visiteur conservée en sessionStorage (simple indicateur). */
export const CLE_SESSION_VISITEUR = 'smartcampus_session_token';

// ---------------------------------------------------------------------------
// Erreurs normalisées
// ---------------------------------------------------------------------------

/** Erreur applicative levée pour toute réponse HTTP non OK. */
export class ErreurService extends Error {
  readonly statut: number;
  readonly donnees?: ErreurAPI;

  constructor(statut: number, message: string, donnees?: ErreurAPI) {
    super(message);
    this.name = 'ErreurService';
    this.statut = statut;
    this.donnees = donnees;
  }

  /** Code métier (ex. CANDIDATE_003) ou code HTTP de repli. */
  get code(): string {
    return this.donnees?.code ?? `HTTP_${this.statut}`;
  }

  /** Identifiant de corrélation à afficher en cas d'incident. */
  get requestId(): string | undefined {
    return this.donnees?.request_id;
  }
}

/** Construit une enveloppe d'erreur locale quand le serveur n'en fournit pas. */
function enveloppeLocale(statut: number, texte: string): ErreurAPI {
  return {
    code: `HTTP_${statut}`,
    message: texte,
    timestamp: new Date().toISOString(),
    request_id: genererRequestId(),
  };
}

/** Génère un identifiant de corrélation au format `req_<uuid>`. */
export function genererRequestId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return `req_${crypto.randomUUID()}`;
  }
  // Repli pour les navigateurs anciens : identifiant pseudo-unique.
  return `req_${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`;
}

// ---------------------------------------------------------------------------
// En-têtes et paramètres
// ---------------------------------------------------------------------------

/** Lit l'indicateur de session visiteur (le cookie httpOnly reste illisible). */
export function lireSessionVisiteur(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.sessionStorage.getItem(CLE_SESSION_VISITEUR);
  } catch {
    return null;
  }
}

/** Mémorise l'indicateur de session visiteur après POST /auth/visitor. */
export function enregistrerSessionVisiteur(token: string): void {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.setItem(CLE_SESSION_VISITEUR, token);
  } catch {
    // Stockage indisponible (navigation privée) : le cookie httpOnly suffit.
  }
}

/** Valide un rôle reçu de l'API : seul le domaine V/C/E/R est accepté. */
export function normaliserRole(role: Role | string | undefined): Role | undefined {
  return role === 'V' || role === 'C' || role === 'E' || role === 'R' ? role : undefined;
}

/** Construit les en-têtes communs à toutes les requêtes. */
function construireEnTetes(
  entetes: HeadersInit | undefined,
  options: { json?: boolean; streaming?: boolean; sessionVisiteur?: boolean } = {},
): Headers {
  const resultat = new Headers(entetes);
  if (!resultat.has('Accept')) {
    resultat.set('Accept', options.streaming ? 'text/event-stream' : 'application/json');
  }
  if (options.json && !resultat.has('Content-Type')) {
    resultat.set('Content-Type', 'application/json');
  }
  if (!resultat.has('X-Request-Id')) {
    resultat.set('X-Request-Id', genererRequestId());
  }
  // Pour un visiteur, le jeton de session est fourni en en-tête ; le cookie
  // httpOnly est envoyé automatiquement par le navigateur (credentials).
  if (options.sessionVisiteur) {
    const token = lireSessionVisiteur();
    if (token && !resultat.has('X-Session-Token')) {
      resultat.set('X-Session-Token', token);
    }
  }
  return resultat;
}

/** Sérialise les paramètres de pagination / filtres en query string. */
function construireQuery(parametres?: ParametresListe): string {
  if (!parametres) return '';
  const recherche = new URLSearchParams();
  Object.entries(parametres).forEach(([cle, valeur]) => {
    if (valeur !== undefined && valeur !== null && valeur !== '') {
      recherche.set(cle, String(valeur));
    }
  });
  const texte = recherche.toString();
  return texte ? `?${texte}` : '';
}

/** Interprète l'en-tête Link (RFC 5988) pour détecter les pages voisines. */
function analyserLink(link: string | null): { suivant: boolean; precedent: boolean } {
  if (!link) return { suivant: false, precedent: false };
  return {
    suivant: /rel="?next"?/.test(link),
    precedent: /rel="?prev"(?:ious)?"/.test(link),
  };
}

/** Extrait la pagination des en-têtes de réponse. */
function lirePagination(response: Response, parametres?: ParametresListe): MetadonneesPagination {
  const lien = response.headers.get('Link');
  const totalBrut = response.headers.get('X-Total-Count');
  return {
    page: Number(parametres?.page ?? 1),
    limit: Number(parametres?.limit ?? 20),
    total: totalBrut === null ? null : Number(totalBrut),
    aSuivant: analyserLink(lien).suivant,
    aPrecedent: analyserLink(lien).precedent,
  };
}

/** Convertit une réponse HTTP en erreur applicative normalisée. */
async function convertirErreur(response: Response): Promise<ErreurService> {
  let donnees: ErreurAPI | undefined;
  try {
    const corps = (await response.json()) as Partial<EnveloppeErreur>;
    if (corps?.error && typeof corps.error.message === 'string') {
      donnees = {
        code: corps.error.code ?? `HTTP_${response.status}`,
        message: corps.error.message,
        details: corps.error.details,
        timestamp: corps.error.timestamp ?? new Date().toISOString(),
        request_id: corps.error.request_id ?? genererRequestId(),
      };
    }
  } catch {
    // Réponse HTML ou vide : on construit une enveloppe locale.
  }
  return new ErreurService(
    response.status,
    donnees?.message ?? `Erreur HTTP ${response.status}`,
    donnees ?? enveloppeLocale(response.status, `Erreur HTTP ${response.status}`),
  );
}

// ---------------------------------------------------------------------------
// Requête générique
// ---------------------------------------------------------------------------

export interface OptionsRequete {
  methode?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  corps?: unknown;
  formulaire?: FormData;
  parametres?: ParametresListe;
  entetes?: HeadersInit;
  signal?: AbortSignal;
  /** Active l'en-tête X-Session-Token (visiteur anonyme). */
  sessionVisiteur?: boolean;
}

/**
 * Exécute une requête JSON et renvoie les données + métadonnées de pagination.
 * Les erreurs réseau sont converties en `ErreurService` pour un affichage uniforme.
 */
export async function requete<T>(
  chemin: string,
  options: OptionsRequete = {},
): Promise<ResultatPagine<T>> {
  const methode = options.methode ?? 'GET';
  const enTetes = construireEnTetes(options.entetes, {
    json: Boolean(options.corps) && !options.formulaire,
    sessionVisiteur: options.sessionVisiteur ?? true,
  });

  let corps: BodyInit | undefined;
  if (options.formulaire) {
    corps = options.formulaire;
  } else if (options.corps !== undefined) {
    corps = JSON.stringify(options.corps);
  }

  let response: Response;
  try {
    response = await fetch(`${BASE_API}${chemin}${construireQuery(options.parametres)}`, {
      method: methode,
      headers: enTetes,
      body: corps,
      credentials: 'include',
      signal: options.signal,
      cache: 'no-store',
    });
  } catch (erreur) {
    if (erreur instanceof DOMException && erreur.name === 'AbortError') throw erreur;
    throw new ErreurService(
      0,
      'Le service SmartCampus est momentanément injoignable.',
      enveloppeLocale(0, 'Le service SmartCampus est momentanément injoignable.'),
    );
  }

  if (!response.ok) throw await convertirErreur(response);
  if (response.status === 204) {
    return { donnees: [] as unknown as T, pagination: lirePagination(response, options.parametres) };
  }

  const texte = await response.text();
  let donnees: T;
  try {
    donnees = (texte ? JSON.parse(texte) : {}) as T;
  } catch {
    throw await convertirErreur(new Response(texte, { status: 502 }));
  }
  return { donnees, pagination: lirePagination(response, options.parametres) };
}

/** Raccourci : renvoie uniquement les données d'une requête. */
async function donnees<T>(chemin: string, options?: OptionsRequete): Promise<T> {
  const resultat = await requete<T>(chemin, options);
  return resultat.donnees;
}

// ---------------------------------------------------------------------------
// Streaming SSE de l'assistant (fetch ReadableStream)
// ---------------------------------------------------------------------------

export interface OptionsStream {
  signal?: AbortSignal;
  /** Callback appelé pour chaque événement parsé (jeton, source, fin...). */
  evenement?: (evenement: EvenementStream) => void;
}

/**
 * Envoie un message et consomme la réponse token par token.
 *
 * Le service peut répondre soit en SSE (`text/event-stream`, trames `data:`),
 * soit en JSON classique (table 23) : les deux formats sont gérés afin que
 * l'interface reste fonctionnelle si le streaming est désactivé côté passerelle.
 */
export async function streamerMessage(
  conversationId: number,
  message: string,
  options: OptionsStream = {},
): Promise<ReponseMessage> {
  const enTetes = construireEnTetes(undefined, {
    json: true,
    streaming: true,
    sessionVisiteur: true,
  });
  enTetes.set('Accept', 'text/event-stream, application/json');

  let response: Response;
  try {
    response = await fetch(
      `${BASE_API}/conversations/${conversationId}/messages`,
      {
        method: 'POST',
        headers: enTetes,
        body: JSON.stringify({ message } satisfies CorpsMessage),
        credentials: 'include',
        signal: options.signal,
        cache: 'no-store',
      },
    );
  } catch (erreur) {
    if (erreur instanceof DOMException && erreur.name === 'AbortError') throw erreur;
    throw new ErreurService(0, 'Assistant momentanément indisponible.');
  }
  if (!response.ok) throw await convertirErreur(response);

  const typeContenu = response.headers.get('content-type') ?? '';
  if (!typeContenu.includes('event-stream')) {
    const reponse = await response.json() as ReponseMessage;
    options.evenement?.({ type: 'done', content: reponse.response });
    return reponse;
  }

  if (!response.body) {
    throw new ErreurService(502, 'Flux de réponse vide.');
  }

  const lecteur = response.body.getReader();
  const decodeur = new TextDecoder('utf-8');
  let tampon = '';
  let texte = '';
  let langage: ReponseMessage['language_detected'] = 'fr';
  let sources: ReponseMessage['sources'] = [];
  let intention: ReponseMessage['intent_detected'];
  let messageId: number | undefined;
  let metadonnees: ReponseMessage['metadata'];

  /** Traite une trame SSE complète (lignes `event:` / `data:`). */
  const traiterTrame = (trame: string): void => {
    const lignes = trame.split('\n');
    const donneesLignes: string[] = [];
    let nomEvenement = '';
    lignes.forEach((ligne) => {
      if (ligne.startsWith('event:')) nomEvenement = ligne.slice(6).trim();
      if (ligne.startsWith('data:')) donneesLignes.push(ligne.slice(5).trim());
    });
    if (donneesLignes.length === 0) return;
    const contenuBrut = donneesLignes.join('\n');
    if (contenuBrut === '[DONE]') return;
    let evenement: EvenementStream;
    try {
      evenement = JSON.parse(contenuBrut) as EvenementStream;
    } catch {
      // Certains proxies envoient le jeton en clair, sans enveloppe JSON.
      evenement = { type: 'token', content: contenuBrut };
    }
    if (!evenement.type && nomEvenement) evenement.type = nomEvenement as EvenementStream['type'];
    if (evenement.type === 'error') {
      throw new ErreurService(
        502,
        evenement.error?.message ?? 'Erreur durant la génération de la réponse.',
        evenement.error,
      );
    }
    options.evenement?.(evenement);
    if (evenement.type === 'token' && evenement.content) texte += evenement.content;
    if (evenement.type === 'done' && evenement.content) texte = evenement.content;
    if (evenement.language_detected) langage = evenement.language_detected;
    if (evenement.intent_detected) intention = evenement.intent_detected;
    if (evenement.sources) sources = evenement.sources;
    if (evenement.message_id !== undefined) messageId = evenement.message_id;
    if (evenement.metadata) metadonnees = evenement.metadata;
  };

  // Lecture incrémentale : on découpe sur les double-retours à la ligne qui
  // séparent les trames SSE, même lorsqu'une trame est fractionnée en chunks.
  for (;;) {
    const { value, done } = await lecteur.read();
    if (done) break;
    tampon += decodeur.decode(value, { stream: true });
    let index = tampon.indexOf('\n\n');
    while (index !== -1) {
      traiterTrame(tampon.slice(0, index));
      tampon = tampon.slice(index + 2);
      index = tampon.indexOf('\n\n');
    }
  }
  if (tampon.trim()) traiterTrame(tampon);

  const reponseFinale: ReponseMessage = {
    message_id: messageId,
    response: texte,
    language_detected: langage,
    intent_detected: intention,
    sources,
    metadata: metadonnees,
    created_at: new Date().toISOString(),
  };
  options.evenement?.({ type: 'done', content: texte });
  return reponseFinale;
}

// ---------------------------------------------------------------------------
// Catalogue d'API — authentification
// ---------------------------------------------------------------------------

/** Version du texte RGPD en vigueur (identique à celle du core-backend). */
export const VERSION_CONSENTEMENT_RGPD = 'RGPD-2026-11';

export const api = {
  /** Crée une session visiteur anonyme (cookie httpOnly posé par l'API). */
  async creerSessionVisiteur(): Promise<SessionVisiteur> {
    const session = await donnees<SessionVisiteur>('/auth/visitor', {
      methode: 'POST',
      sessionVisiteur: false,
    });
    if (session?.session_token) enregistrerSessionVisiteur(session.session_token);
    return session;
  },

  /** Connecte C / E / R ; les jetons sont stockés côté serveur en httpOnly. */
  async connexion(corps: CorpsConnexion): Promise<ReponseConnexion> {
    return donnees<ReponseConnexion>('/auth/login', {
      methode: 'POST',
      corps,
      sessionVisiteur: false,
    });
  },

  /** Demande un code OTP par e-mail. */
  async demanderOTP(corps: CorpsDemandeOTP): Promise<{ message?: string }> {
    return donnees('/auth/otp/request', { methode: 'POST', corps, sessionVisiteur: false });
  },

  /** Vérifie le code OTP reçu par e-mail. */
  async verifierOTP(corps: CorpsVerificationOTP): Promise<ReponseOTP> {
    return donnees<ReponseOTP>('/auth/otp/verify', {
      methode: 'POST',
      corps,
      sessionVisiteur: false,
    });
  },

  /** Récupère l'utilisateur courant (401 si aucun cookie valide). */
  async moi(): Promise<UtilisateurAuthentifie> {
    const utilisateur = await donnees<UtilisateurAuthentifie>('/auth/me');
    const role = normaliserRole(utilisateur.role);
    if (!role) {
      throw new ErreurService(500, 'Rôle inattendu renvoyé par l’API.');
    }
    return { ...utilisateur, role };
  },

  /** Déconnexion : invalide les cookies httpOnly côté API. */
  async deconnexion(): Promise<void> {
    await requete('/auth/logout', { methode: 'POST', sessionVisiteur: false });
  },

  // -------------------------------------------------------------------------
  // Conversations et assistant
  // -------------------------------------------------------------------------

  /** Démarre une nouvelle conversation. */
  async creerConversation(titre = 'Orientation SmartCampus'): Promise<Conversation> {
    const corps: CorpsConversation = { titre };
    return donnees<Conversation>('/conversations', { methode: 'POST', corps });
  },

  /** Liste les conversations de l'utilisateur courant. */
  async listConversations(parametres?: ParametresListe): Promise<ResultatPagine<Conversation[]>> {
    // L'API renvoie un tableau : le générique est donc un tableau de conversations.
    return requete<Conversation[]>('/conversations', { parametres });
  },

  /** Envoie un message en flux SSE (ou JSON de repli). */
  streamerMessage,

  /** Envoie un vocal (≤ 10 Mo, ≤ 2 min) transcrit via Whisper STT. */
  async envoyerAudio(conversationId: number, fichier: File): Promise<ReponseMessage> {
    const formulaire = new FormData();
    formulaire.append('audio', fichier);
    return donnees<ReponseMessage>(`/conversations/${conversationId}/audio`, {
      methode: 'POST',
      formulaire,
    });
  },

  /** Récupère les messages d'une conversation existante. */
  async obtenirConversation(conversationId: number): Promise<Conversation> {
    return donnees<Conversation>(`/conversations/${conversationId}`);
  },

  // -------------------------------------------------------------------------
  // Candidats et recommandations
  // -------------------------------------------------------------------------

  /** Liste paginée des candidats (filtrée aux candidats affectés pour E). */
  async listerCandidats(parametres?: ParametresListe): Promise<ResultatPagine<Candidat[]>> {
    return requete<Candidat[]>('/candidates', { parametres });
  },

  /** Dossier du candidat connecté. */
  async monDossier(): Promise<Candidat> {
    return donnees<Candidat>('/candidates/me');
  },

  /** Dossier d'un candidat (soumis à la règle d'affectation enseignant). */
  async candidatParId(id: number): Promise<Candidat> {
    return donnees<Candidat>(`/candidates/${id}`);
  },

  /** Met à jour le profil du candidat connecté. */
  async modifierProfil(corps: MiseAJourProfil): Promise<Candidat> {
    return donnees<Candidat>('/candidates/me/profile', { methode: 'PATCH', corps });
  },

  /** Proposition d'affectation automatique (responsable uniquement). */
  async autoAffecter(id: number): Promise<Candidat> {
    return donnees<Candidat>(`/candidates/${id}/auto-assign`, { methode: 'POST' });
  },

  /** Validation manuelle de l'affectation (responsable uniquement). */
  async affecter(id: number, enseignantId: number): Promise<Candidat> {
    return donnees<Candidat>(`/candidates/${id}/assign`, {
      methode: 'PATCH',
      corps: { enseignant_id: enseignantId },
    });
  },

  /** Recommandations du candidat connecté. */
  async mesRecommandations(): Promise<ResultatPagine<Recommandation[]>> {
    return requete<Recommandation[]>('/recommendations/me');
  },

  /** Accepte une recommandation (déclenche la préinscription). */
  async accepterRecommandation(id: number): Promise<Recommandation> {
    return donnees<Recommandation>(`/recommendations/${id}/accept`, { methode: 'POST' });
  },

  /** Refuse une recommandation avec motif. */
  async refuserRecommandation(
    id: number,
    corps: CorpsRejetRecommandation,
  ): Promise<Recommandation> {
    return donnees<Recommandation>(`/recommendations/${id}/reject`, { methode: 'POST', corps });
  },

  /** Ajuste une recommandation (enseignant affecté / responsable). */
  async modifierRecommandation(id: number, corps: Partial<Recommandation>): Promise<Recommandation> {
    return donnees<Recommandation>(`/recommendations/${id}`, { methode: 'PATCH', corps });
  },

  // -------------------------------------------------------------------------
  // QCM adaptatif
  // -------------------------------------------------------------------------

  /** Génère un QCM : le backend résout la préinscription persistée de la formation. */
  async genererQCM(formationId: number, niveau = 'Intermédiaire'): Promise<QCM> {
    return donnees<QCM>('/qcm', {
      methode: 'POST',
      corps: { formation_id: formationId, niveau },
    });
  },

  /** Récupère les questions (sans les bonnes réponses). */
  async obtenirQCM(id: number): Promise<QCM> {
    return donnees<QCM>(`/qcm/${id}`);
  },

  /** Normalise le mapping question→réponse vers le contrat backend, puis lit le résultat persisté. */
  async soumettreQCM(id: number, reponses: ReponsesQCM): Promise<ResultatQCM> {
    const lignes = Object.entries(reponses).map(([questionId, reponseId]) => ({
      question_id: Number(questionId),
      reponse_id: reponseId,
    }));
    await donnees<{ score: number }>(`/qcm/${id}/answers`, {
      methode: 'POST',
      corps: { reponses: lignes },
    });
    return this.resultatQCM(id);
  },

  /** Score du candidat ou synthèse complète (enseignant / responsable). */
  async resultatQCM(id: number): Promise<ResultatQCM> {
    const brut = await donnees<{
      qcm_id: number;
      score: number;
      points_forts?: string[] | null;
      points_faibles?: string[] | null;
      recommandations_entretien?: string | null;
      datePassation?: string | null;
    }>(`/qcm/${id}/result`);
    const points_forts = brut.points_forts ?? [];
    const points_faibles = brut.points_faibles ?? [];
    const recommandations_entretien = brut.recommandations_entretien ?? null;
    return {
      qcm_id: brut.qcm_id,
      score: brut.score,
      points_forts,
      points_faibles,
      recommandations_entretien,
      datePassation: brut.datePassation ?? null,
      // Alias de présentation : aucune valeur n'est inventée ici.
      synthese: {
        points_forts,
        points_faibles,
        points_entretien: recommandations_entretien ? [recommandations_entretien] : [],
      },
    };
  },

  // -------------------------------------------------------------------------
  // Rendez-vous et entretiens
  // -------------------------------------------------------------------------

  /** Créneaux disponibles, éventuellement filtrés par enseignant. */
  async creneaux(enseignantId?: number): Promise<ResultatPagine<Creneau[]>> {
    return requete<Creneau[]>('/appointments/slots', {
      parametres: enseignantId ? { enseignant_id: enseignantId } : undefined,
    });
  },

  /** Réserve un entretien. */
  async reserverRendezVous(corps: CorpsRendezVous): Promise<import('@/lib/types').RendezVous> {
    return donnees('/appointments', { methode: 'POST', corps });
  },

  /** Entretien planifié du candidat connecté. */
  async mesRendezVous(): Promise<ResultatPagine<import('@/lib/types').RendezVous[]>> {
    return requete<import('@/lib/types').RendezVous[]>('/appointments/me');
  },

  /** Entretiens de l'enseignant affecté (filtrage côté API). */
  async rendezVousEnseignant(): Promise<ResultatPagine<import('@/lib/types').RendezVous[]>> {
    return requete<import('@/lib/types').RendezVous[]>('/appointments/teacher');
  },

  /** Saisie de la décision finale d'admission. */
  async saisirIssue(rendezVousId: number, corps: CorpsIssueEntretien): Promise<unknown> {
    return donnees(`/appointments/${rendezVousId}/outcome`, { methode: 'POST', corps });
  },

  // -------------------------------------------------------------------------
  // Notifications et préinscription
  // -------------------------------------------------------------------------

  /** Notifications du candidat connecté. */
  async notifications(): Promise<ResultatPagine<Notification[]>> {
    return requete<Notification[]>('/notifications');
  },

  /** Crée une préinscription réelle : formation cataloguée + consentement explicite. */
  async preinscrire(corps: CorpsPreinscription): Promise<Preinscription> {
    let formationId = corps.formation_id;
    if (formationId === undefined) {
      const catalogue = await requete<Formation[]>('/formations', { parametres: { limit: 200 } });
      const formations = Array.isArray(catalogue.donnees) ? catalogue.donnees : [];
      if (formations.length === 0) {
        throw new ErreurService(422, 'Aucune formation réelle n’est disponible pour la préinscription.');
      }
      if (typeof window === 'undefined') {
        throw new ErreurService(422, 'formation_id est requis pour la préinscription.');
      }
      const choix = window.prompt(
        `Choisissez la formation visée par son numéro :\n${formations
          .map((formation) => `${formation.id} — ${formation.nom} (${formation.universite})`)
          .join('\n')}`,
        String(formations[0].id),
      );
      if (choix === null) {
        throw new ErreurService(422, 'La sélection de la formation est requise.');
      }
      formationId = Number(choix.trim());
      if (!formations.some((formation) => formation.id === formationId)) {
        throw new ErreurService(422, 'Formation sélectionnée introuvable dans le catalogue.');
      }
    }
    const consentement = typeof window !== 'undefined' && window.confirm(
      `J’accepte explicitement le traitement de mes données personnelles (nom, prénom, email, niveau d’études) pour cette préinscription SmartCampus, conformément au texte RGPD version ${VERSION_CONSENTEMENT_RGPD}.`,
    );
    if (!consentement) {
      throw new ErreurService(422, 'Consentement RGPD explicite requis.');
    }
    return donnees<Preinscription>('/preinscriptions', {
      methode: 'POST',
      corps: {
        ...corps,
        formation_id: formationId,
        consentement: true,
        consent_version: VERSION_CONSENTEMENT_RGPD,
      },
    });
  },

  // -------------------------------------------------------------------------
  // Corpus RAG (responsable)
  // -------------------------------------------------------------------------

  /** Liste paginée des documents du corpus. */
  async documents(parametres?: ParametresListe): Promise<ResultatPagine<DocumentRAG[]>> {
    return requete<DocumentRAG[]>('/documents', { parametres });
  },

  /** Téléverse un document (50 Mo maximum, contrôle antivirus côté API). */
  async televerserDocument(fichier: File, etablissement: 'IIT' | 'ISB'): Promise<DocumentRAG> {
    const formulaire = new FormData();
    formulaire.append('file', fichier);
    formulaire.append('etablissement', etablissement);
    return donnees<DocumentRAG>('/documents', { methode: 'POST', formulaire });
  },

  /** Supprime un document et ses vecteurs. */
  async supprimerDocument(id: number): Promise<void> {
    await requete(`/documents/${id}`, { methode: 'DELETE' });
  },

  /** Relance l'indexation asynchrone d'un document. */
  async reindexerDocument(id: number): Promise<DocumentRAG> {
    return donnees<DocumentRAG>(`/documents/${id}/reindex`, { methode: 'POST' });
  },

  /** Formations et tarifs synchronisés depuis les documents structurés. */
  async formations(): Promise<ResultatPagine<Formation[]>> {
    return requete<Formation[]>('/formations', { parametres: { limit: 100 } });
  },

  // -------------------------------------------------------------------------
  // Statistiques et supervision (responsable)
  // -------------------------------------------------------------------------

  async statistiquesOverview(): Promise<StatistiquesOverview> {
    return donnees<StatistiquesOverview>('/stats/overview');
  },

  async statistiquesProgrammes(): Promise<ResultatPagine<StatistiqueProgramme[]>> {
    return requete<StatistiqueProgramme[]>('/stats/programs');
  },

  async funnel(): Promise<ResultatPagine<EtapeFunnel[]>> {
    return requete<EtapeFunnel[]>('/stats/funnel');
  },

  async etatAgents(): Promise<ResultatPagine<EtatAgent[]>> {
    return requete<EtatAgent[]>('/admin/agents/status');
  },

  async journaux(parametres?: ParametresListe): Promise<ResultatPagine<Journal[]>> {
    return requete<Journal[]>('/admin/logs', { parametres });
  },

  // -------------------------------------------------------------------------
  // RGPD : export et effacement des données du candidat
  // -------------------------------------------------------------------------

  /** Télécharge l'export complet des données personnelles (RGPD). */
  async exporterDonnees(): Promise<Blob> {
    const enTetes = construireEnTetes(undefined, { sessionVisiteur: false });
    const response = await fetch(`${BASE_API}/candidates/me/export`, {
      headers: enTetes,
      credentials: 'include',
      cache: 'no-store',
    });
    if (!response.ok) throw await convertirErreur(response);
    return response.blob();
  },

  /** Demande l'effacement des données personnelles (451 si déjà appliqué). */
  async effacerDonnees(): Promise<void> {
    await requete('/candidates/me/rgpd', { methode: 'DELETE', sessionVisiteur: false });
  },

  /** Notifications envoyées via notification-service (responsable). */
  async envoyerNotification(destinataire: string, template: string): Promise<unknown> {
    return donnees('/emails/send', {
      methode: 'POST',
      corps: { destinataire, template },
    });
  },
};

/** Type d'usage courant : message brut d'une conversation. */
export type { Message };
