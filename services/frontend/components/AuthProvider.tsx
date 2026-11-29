/**
 * Contexte d'authentification partagé par toute l'application.
 *
 * Principes :
 *  - les jetons ne sont JAMAIS lus depuis localStorage : ils sont conservés
 *    dans des cookies httpOnly par core-backend (credentials: 'include') ;
 *  - un visiteur anonyme obtient une session via POST /auth/visitor, puis
 *    l'indicateur de session est envoyé dans l'en-tête X-Session-Token ;
 *  - GET /auth/me est la seule source de vérité pour le rôle courant ;
 *  - le rôle historique « A » est normalisé en « R » (Responsable), sans
 *    aucun libellé « Administrateur » dans l'interface.
 */
'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { api, normaliserRole } from '@/lib/api';
import type {
  CorpsConnexion,
  CorpsDemandeOTP,
  CorpsVerificationOTP,
  ReponseConnexion,
  ReponseOTP,
  Role,
  SessionVisiteur,
  UtilisateurAuthentifie,
} from '@/lib/types';

/** États du cycle d'authentification. */
export type StatutAuth = 'chargement' | 'authentifie' | 'visiteur';

/** Valeurs exposées aux composants clients. */
interface ContexteAuth {
  utilisateur: UtilisateurAuthentifie | null;
  role: Role | null;
  statut: StatutAuth;
  sessionVisiteur: SessionVisiteur | null;
  rafraichir: () => Promise<void>;
  /** Renvoie la réponse brute (utile pour détecter `otp_requis`). */
  connecter: (corps: CorpsConnexion) => Promise<ReponseConnexion>;
  demanderOTP: (corps: CorpsDemandeOTP) => Promise<void>;
  verifierOTP: (corps: CorpsVerificationOTP) => Promise<ReponseOTP>;
  deconnecter: () => Promise<void>;
}

const Contexte = createContext<ContexteAuth | null>(null);

/** Fournisseur à placer dans le layout racine, autour de toute l'application. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [utilisateur, setUtilisateur] = useState<UtilisateurAuthentifie | null>(null);
  const [statut, setStatut] = useState<StatutAuth>('chargement');
  const [sessionVisiteur, setSessionVisiteur] = useState<SessionVisiteur | null>(null);

  /** Crée (ou réutilise) la session anonyme du visiteur. */
  const assurerSessionVisiteur = useCallback(async (): Promise<void> => {
    try {
      const session = await api.creerSessionVisiteur();
      setSessionVisiteur(session);
    } catch {
      // Mode dégradé : l'assistant affichera une erreur explicite à l'envoi.
      setSessionVisiteur(null);
    }
  }, []);

  /** Interroge /auth/me ; en cas d'absence de cookie, bascule en mode visiteur. */
  const rafraichir = useCallback(async (): Promise<void> => {
    setStatut('chargement');
    try {
      const moi = await api.moi();
      setUtilisateur(moi);
      setStatut('authentifie');
    } catch (erreur) {
      setUtilisateur(null);
      setStatut('visiteur');
      // 401 (pas de cookie) ou erreur réseau : dans les deux cas on tente de
      // fournir une session visiteur pour que l'assistant reste utilisable.
      await assurerSessionVisiteur();
    }
  }, [assurerSessionVisiteur]);

  useEffect(() => {
    void rafraichir();
  }, [rafraichir]);

  /** Connexion C/E/R puis relecture du profil pour récupérer le rôle normalisé. */
  const connecter = useCallback(async (corps: CorpsConnexion): Promise<ReponseConnexion> => {
    const reponse = await api.connexion(corps);
    // La relecture de /auth/me fournit le rôle normalisé pour la redirection.
    await rafraichir();
    return reponse;
  }, [rafraichir]);

  const demanderOTP = useCallback(async (corps: CorpsDemandeOTP): Promise<void> => {
    await api.demanderOTP(corps);
  }, []);

  const verifierOTP = useCallback(async (corps: CorpsVerificationOTP): Promise<ReponseOTP> => {
    const resultat = await api.verifierOTP(corps);
    await rafraichir();
    return resultat;
  }, [rafraichir]);

  const deconnecter = useCallback(async (): Promise<void> => {
    try {
      await api.deconnexion();
    } catch {
      // Une déconnexion réseau est considérée comme réussie côté interface.
    }
    setUtilisateur(null);
    setStatut('visiteur');
    await assurerSessionVisiteur();
  }, [assurerSessionVisiteur]);

  const valeur = useMemo<ContexteAuth>(() => ({
    utilisateur,
    role: utilisateur ? normaliserRole(utilisateur.role) ?? null : null,
    statut,
    sessionVisiteur,
    rafraichir,
    connecter,
    demanderOTP,
    verifierOTP,
    deconnecter,
  }), [utilisateur, statut, sessionVisiteur, rafraichir, connecter, demanderOTP, verifierOTP, deconnecter]);

  return <Contexte.Provider value={valeur}>{children}</Contexte.Provider>;
}

/** Accès au contexte ; lance une erreur explicite si le provider est absent. */
export function utiliserAuth(): ContexteAuth {
  const contexte = useContext(Contexte);
  if (!contexte) throw new Error('AuthProvider doit envelopper l\'application SmartCampus.');
  return contexte;
}
