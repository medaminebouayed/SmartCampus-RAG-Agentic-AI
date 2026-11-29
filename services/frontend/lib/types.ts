/**
 * Types partagés du frontend SmartCampus.
 *
 * Source de vérité : docs/CONTRACTS.md et `docx_full_text.txt` (tables 17 à 21,
 * 23, 26), complétés par API_DOCUMENTATION.md. Aucun champ n'est inventé :
 * les champs optionnels reflètent exactement les « optionnel » du DOCX.
 *
 * Règle de rôles (CONTRACTS.md §0) : V = visiteur, C = candidat,
 * E = enseignant, R = responsable. Le responsable remplace l'administrateur :
 * aucun libellé « Administrateur » n'est utilisé dans l'interface.
 */

// ---------------------------------------------------------------------------
// Rôles, langues et primitives
// ---------------------------------------------------------------------------

/** Code de rôle métier, conforme au diagramme de classes et à CONTRACTS.md. */
export type Role = 'V' | 'C' | 'E' | 'R';

/** Rôle tel que renvoyé par le backend historique (A = responsable unifié). */
export type RoleBackend = Role | 'A';

/** Langues prises en charge par la détection de l'agent (table 18). */
export type Langue = 'fr' | 'tn' | 'arabizi';

/** Intention détectée par l'agent (table 18). */
export type Intention =
  | 'info_programme'
  | 'orientation'
  | 'preinscription'
  | 'qcm'
  | 'rdv'
  | 'autre';

/** Horodatage ISO 8601 renvoyé par l'API. */
export type HorodatageISO = string;

// ---------------------------------------------------------------------------
// Authentification (API_DOCUMENTATION.md §3.1)
// ---------------------------------------------------------------------------

/** Utilisateur authentifié renvoyé par GET /auth/me. */
export interface UtilisateurAuthentifie {
  id: number;
  role: RoleBackend;
  nom: string;
  prenom?: string;
  email: string;
  /** Établissement de rattachement pour E et R (IIT, ISB ou les deux). */
  etablissement?: 'IIT' | 'ISB' | 'IIT & ISB';
  departement?: string;
  created_at?: HorodatageISO;
}

/** Réponse de POST /auth/visitor (session anonyme, cookie httpOnly côté API). */
export interface SessionVisiteur {
  session_token: string;
  expires_at?: HorodatageISO;
  is_anonymous: true;
}

/** Corps de POST /auth/login. */
export interface CorpsConnexion {
  email: string;
  motDePasse: string;
}

/** Réponse de POST /auth/login. Les jetons sont posés en cookie httpOnly. */
export interface ReponseConnexion {
  access_token?: string;
  refresh_token?: string;
  utilisateur?: UtilisateurAuthentifie;
  /** L'API peut exiger une vérification OTP avant d'ouvrir le tableau de bord. */
  otp_requis?: boolean;
  role?: RoleBackend;
}

/** Corps de POST /auth/otp/request. */
export interface CorpsDemandeOTP {
  email: string;
  telephone?: string;
}

/** Corps de POST /auth/otp/verify. */
export interface CorpsVerificationOTP {
  email: string;
  otp_code: string;
}

/** Réponse de vérification OTP. */
export interface ReponseOTP {
  valide: boolean;
  utilisateur?: UtilisateurAuthentifie;
  message?: string;
}

// ---------------------------------------------------------------------------
// Table 17 — Candidat
// ---------------------------------------------------------------------------

export type NiveauEtudes =
  | 'lycéen'
  | 'bac'
  | 'bac+1'
  | 'bac+2'
  | 'bac+3'
  | 'équivalence';

export type EtablissementVise = 'IIT' | 'ISB' | 'indifférent';

export type StatutDossier =
  | 'EXPLORATION'
  | 'PROFIL_ENRICHI'
  | 'PREINSCRIT'
  | 'QCM_FAIT'
  | 'ENTRETIEN_PLANIFIE'
  | 'ENTRETIEN_REALISE'
  | 'INSCRIT'
  | 'ABANDONNE';

/** Dossier candidat complet (table 17 du DOCX). */
export interface Candidat {
  id: number;
  nom: string;
  prenom: string;
  email: string;
  telephone?: string;
  niveau_etudes?: NiveauEtudes;
  etablissement_origine?: string;
  specialites?: string[];
  interets?: string[];
  matieres_preferees?: string[];
  objectif_professionnel?: string;
  contraintes?: string;
  etablissement_vise?: EtablissementVise;
  statut_dossier: StatutDossier;
  /** NULL tant que le responsable n'a pas validé l'affectation. */
  enseignant_affecte_id?: number | null;
  created_at: HorodatageISO;
  updated_at: HorodatageISO;
}

/** Mise à jour du profil (sous-ensemble modification libre du dossier). */
export interface MiseAJourProfil {
  telephone?: string;
  niveau_etudes?: NiveauEtudes;
  etablissement_origine?: string;
  specialites?: string[];
  interets?: string[];
  matieres_preferees?: string[];
  objectif_professionnel?: string;
  contraintes?: string;
  etablissement_vise?: EtablissementVise;
}

// ---------------------------------------------------------------------------
// Table 18 — Conversation / message
// ---------------------------------------------------------------------------

export type RoleMessage = 'user' | 'assistant' | 'system';

/** Source citée par l'agent (table 23 : titre, URL et page). */
export interface SourceCitation {
  document_id: number | string;
  title: string;
  url: string;
  page?: number;
  score?: number;
}

/** Métadonnées techniques d'un message (JSONB, table 18). */
export interface MetadonneesMessage {
  intent?: Intention;
  score?: number;
  latency_ms?: number;
  tokens_used?: number;
  model?: string;
}

/** Mémoire résumée de la conversation, entretenue par l'agent. */
export interface MemoireConversation {
  interets?: string[];
  niveau?: string;
  formations_envisagees?: string[];
}

/** Message d'une conversation (table 18). */
export interface Message {
  id: number;
  role: RoleMessage;
  content: string;
  audio_url?: string;
  language_detected?: Langue;
  sources?: SourceCitation[];
  metadata?: MetadonneesMessage;
  created_at: HorodatageISO;
}

/** Conversation complète (table 18). */
export interface Conversation {
  conversation_id: number;
  session_id?: string;
  is_anonymous: boolean;
  language_detected?: Langue;
  intent_detected?: Intention;
  messages: Message[];
  memory_summary?: MemoireConversation;
}

/** Réponse JSON classique de POST /conversations/{id}/messages (table 23). */
export interface ReponseMessage {
  message_id?: number;
  response: string;
  language_detected: Langue;
  intent_detected?: Intention;
  sources?: SourceCitation[];
  metadata?: MetadonneesMessage;
  created_at?: HorodatageISO;
}

/**
 * Événements du flux SSE (streaming via fetch ReadableStream).
 * Le backend émet des trames `data: {...}` dont le champ `type` distingue
 * les jetons, les sources et la fin de réponse.
 */
export type TypeEvenementStream =
  | 'token'
  | 'sources'
  | 'language'
  | 'done'
  | 'error';

export interface EvenementStream {
  type: TypeEvenementStream;
  /** Jeton de texte pour `token`, texte complet pour `done`. */
  content?: string;
  language_detected?: Langue;
  intent_detected?: Intention;
  sources?: SourceCitation[];
  message_id?: number;
  metadata?: MetadonneesMessage;
  error?: ErreurAPI;
}

/** Corps de création de conversation. */
export interface CorpsConversation {
  titre?: string;
}

/** Corps d'envoi de message texte. */
export interface CorpsMessage {
  message: string;
}

// ---------------------------------------------------------------------------
// Table 19 — Document du corpus RAG
// ---------------------------------------------------------------------------

export type TypeDocument = 'pdf_programme' | 'fiche_faq' | 'brochure' | 'page_web';
export type StatutDocument = 'UPLOADED' | 'PARSING' | 'INDEXED' | 'FAILED';

/** Document indexé dans le corpus RAG (table 19 du DOCX). */
export interface DocumentRAG {
  id: number;
  filename: string;
  type: TypeDocument;
  etablissement: 'IIT' | 'ISB';
  parcours_id?: number | null;
  size_bytes: number;
  mime_type: string;
  status: StatutDocument;
  chunks_count: number;
  hash_content: string;
  uploaded_by: number;
  created_at: HorodatageISO;
  indexed_at?: HorodatageISO | null;
}

// ---------------------------------------------------------------------------
// Table 20 — Recommandation
// ---------------------------------------------------------------------------

/** Parcours proposé dans une recommandation (table 20). */
export interface ParcoursRecommande {
  formation_id: number;
  formation_nom: string;
  score_compatibilite: number;
  justification: string;
  avantages: string[];
  prerequis: string[];
  debouches: string[];
}

export type StatutRecommandation = 'genere' | 'valide' | 'ajuste' | 'refuse';

/** Recommandation générée par le système ou l'agent (table 20). */
export interface Recommandation {
  id: number;
  candidat_id: number;
  parcours: ParcoursRecommande[];
  status: StatutRecommandation;
  genere_par: 'systeme' | 'agent_ia';
  valide_par?: number | null;
  motif_rejet?: string | null;
  created_at: HorodatageISO;
}

/** Motif de rejet transmis lors du refus d'une recommandation. */
export interface CorpsRejetRecommandation {
  motif: string;
}

// ---------------------------------------------------------------------------
// Table 21 — Rendez-vous / entretien
// ---------------------------------------------------------------------------

export type StatutRendezVous = 'propose' | 'confirme' | 'annule' | 'termine';
export type DecisionFinale =
  | 'admis'
  | 'refuse'
  | 'en_attente'
  | 'complement_demande';

/** Entretien entre un candidat et un enseignant affecté (table 21). */
export interface RendezVous {
  id: number;
  preinscription_id: number;
  candidat_id: number;
  enseignant_id: number;
  date_proposee?: HorodatageISO | null;
  date_confirmee?: HorodatageISO | null;
  status: StatutRendezVous;
  /** « en ligne », « campus IIT » ou « campus ISB ». */
  lieu: string;
  observations?: string;
  decision_finale?: DecisionFinale | null;
  created_at: HorodatageISO;
}

/** Créneau disponible renvoyé par GET /appointments/slots. */
export interface Creneau {
  id: number | string;
  enseignant_id: number;
  date_heure: HorodatageISO;
  lieu: string;
  disponible: boolean;
}

/** Réservation d'un entretien. */
export interface CorpsRendezVous {
  candidat_id: number;
  enseignant_id: number;
  dateHeure: HorodatageISO;
  salleOuLien: string;
}

/** Saisie du résultat d'entretien par l'enseignant affecté. */
export interface CorpsIssueEntretien {
  decision_finale: DecisionFinale;
  observations?: string;
}

// ---------------------------------------------------------------------------
// Table 16 (domaine) — Notifications
// ---------------------------------------------------------------------------

export type TypeNotification = 'confirmation' | 'relance' | 'rappel_rdv' | 'compte_cree';

/** Notification affichée dans le tableau de bord candidat. */
export interface Notification {
  id: number;
  type: TypeNotification;
  destinataire: string;
  contenu: string;
  lu: boolean;
  date: HorodatageISO;
}

// ---------------------------------------------------------------------------
// Table 26 — Enveloppe d'erreur standard
// ---------------------------------------------------------------------------

/** Structure d'erreur identique pour tous les microservices (table 26). */
export interface ErreurAPI {
  code: string;
  message: string;
  details?: Record<string, unknown> | unknown[];
  timestamp: HorodatageISO;
  request_id: string;
}

/** Enveloppe complète renvoyée avec un statut HTTP d'erreur. */
export interface EnveloppeErreur {
  error: ErreurAPI;
}

// ---------------------------------------------------------------------------
// Pagination (tables 24 et 25)
// ---------------------------------------------------------------------------

/** Métadonnées de pagination lues dans X-Total-Count et Link. */
export interface MetadonneesPagination {
  page: number;
  limit: number;
  total: number | null;
  aSuivant: boolean;
  aPrecedent: boolean;
}

/** Paramètres de requête de liste. */
export interface ParametresListe {
  page?: number;
  limit?: number;
  sort?: string;
  [cle: string]: string | number | boolean | undefined;
}

/**
 * Résultat enrichi d'une requête paginée.
 *
 * `T` représente la charge utile complète : un tableau pour les listes
 * (`ResultatPagine<Candidat[]>`) ou un objet pour les réponses unitaires.
 * Cette convention évite les tableaux imbriqués et garde `requete<T>` générique.
 */
export interface ResultatPagine<T> {
  donnees: T;
  pagination: MetadonneesPagination;
}

// ---------------------------------------------------------------------------
// QCM adaptatif (§3.6 de API_DOCUMENTATION.md)
// ---------------------------------------------------------------------------

/** Proposition de réponse : seul l'identifiant persistant est exposé. */
export interface ReponseQCM {
  id: number;
  contenu: string;
}

export interface QuestionQCM {
  id: number;
  contenu: string;
  categorie: string;
  niveau: string;
  /** Les bonnes réponses ne sont jamais transmises au candidat. */
  reponses: ReponseQCM[];
}

export interface QCM {
  id: number;
  preinscription_id: number;
  niveau: string;
  /** Score déjà exprimé sur 100 par le backend (0–100). */
  score: number;
  dateCreation: HorodatageISO;
  datePassation?: HorodatageISO | null;
  questions: QuestionQCM[];
}

/** Réponses envoyées : mapping identifiant de question → identifiant de réponse persistée. */
export type ReponsesQCM = Record<number, number>;

/** Résultat persisté : la synthèse est calculée côté backend à partir des réponses. */
export interface ResultatQCM {
  qcm_id: number;
  /** Déjà exprimé sur 100 par le backend (aucune multiplication côté UI). */
  score: number;
  points_forts: string[];
  points_faibles: string[];
  recommandations_entretien?: string | null;
  datePassation?: HorodatageISO | null;
  /** Alias de présentation, construit dans api.ts depuis les champs persistés. */
  synthese?: {
    points_forts: string[];
    points_faibles: string[];
    points_entretien: string[];
  };
}

// ---------------------------------------------------------------------------
// Catalogue, formations et tarifs (sources déterministes du §5 de CONTRACTS.md)
// ---------------------------------------------------------------------------

export interface Tarif {
  id?: number;
  formation_id?: number;
  type_tarif: string;
  montant: number;
  devise: string;
  periode: string;
}

export interface Programme {
  id?: number;
  formation_id?: number;
  annee: number;
  semestre: number;
  matieres: Array<{ nom: string; coefficient?: number; volumeHoraire?: number }>;
}

/** Formation telle que fournie par GET /api/v1/internal/formations (contrat §5). */
export interface Formation {
  id: number;
  nom: string;
  universite: 'IIT' | 'ISB';
  description?: string;
  duree?: string;
  tarifs?: Tarif[];
  programmes?: Programme[];
}

/** Carte allégée utilisée par les suggestions de l'assistant. */
export interface FormationSuggestion {
  id: number;
  nom: string;
  universite: 'IIT' | 'ISB';
  duree?: string;
  description?: string;
}

// ---------------------------------------------------------------------------
// Statistiques, agents et journaux (tables 12 et 13)
// ---------------------------------------------------------------------------

export interface StatistiquesOverview {
  conversations: number;
  preinscriptions: number;
  entretiens: number;
  inscriptions: number;
  candidats?: number;
}

export interface StatistiqueProgramme {
  formation: string;
  universite: 'IIT' | 'ISB';
  demandes: number;
}

export interface EtapeFunnel {
  etape: string;
  valeur: number;
  taux?: number;
}

export interface EtatAgent {
  nom: string;
  disponible: boolean;
  latence_ms?: number;
  file_attente?: number;
}

export interface Journal {
  id: number | string;
  niveau: 'INFO' | 'WARN' | 'ERROR' | string;
  service: string;
  message: string;
  date: HorodatageISO;
  request_id?: string;
}

// ---------------------------------------------------------------------------
// Préinscription (parcours « Se pré-inscrire » de l'assistant)
// ---------------------------------------------------------------------------

export interface CorpsPreinscription {
  nom: string;
  prenom: string;
  email: string;
  telephone?: string;
  niveau_etudes: NiveauEtudes;
  etablissement_vise: EtablissementVise;
  formation_id?: number;
}

export interface Preinscription {
  id: number;
  candidat_id?: number;
  statut: string;
  created_at: HorodatageISO;
}

// ---------------------------------------------------------------------------
// Helpers de présentation (aucune donnée métier inventée)
// ---------------------------------------------------------------------------

/** Libellés français des StatutDossier, utilisés dans les pastilles. */
export const LIBELLES_STATUT_DOSSIER: Record<StatutDossier, string> = {
  EXPLORATION: 'Exploration',
  PROFIL_ENRICHI: 'Profil enrichi',
  PREINSCRIT: 'Pré-inscrit',
  QCM_FAIT: 'QCM réalisé',
  ENTRETIEN_PLANIFIE: 'Entretien planifié',
  ENTRETIEN_REALISE: 'Entretien réalisé',
  INSCRIT: 'Inscrit',
  ABANDONNE: 'Abandonné',
};

/** Libellés français des langues détectées, affichés dans le badge du chat. */
export const LIBELLES_LANGUE: Record<Langue, string> = {
  fr: 'Français',
  tn: 'Tunisien (derja)',
  arabizi: 'Arabizi',
};
